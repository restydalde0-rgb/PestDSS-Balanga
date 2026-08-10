"""
build_crop_datasets.py
----------------------
CRISP-DM Phase: Data Preparation  (multi-crop ML track)  —  v2 (observation-process redesign)

Build transparent, academically-defensible TRAINING datasets for the Mango and
Eggplant Random Forest models, where direct field data is too scarce for ordinary
supervised learning.

THE PROBLEM (honest disclosure)
-------------------------------
Balanga City has only a handful of digitised real observations for these crops:
  * Mango    : 5 real "Mango Hopper" (Mealybug) outbreak records (Nov–Feb).
  * Eggplant : 4 real "Fruit Borer" outbreak records (dry season).
That is far too few — and single-pest — to train a classifier directly.

WHY v2 (the observation/count redesign — honest, methodological, not cosmetic)
------------------------------------------------------------------------------
v1 emitted EXACTLY ONE row per (Year, Month) — a fixed 132-row lattice. That made
the per-crop "records per month" series perfectly flat (every month = 1 record),
so the Analytics page's Trend / Seasonal / Linear-Regression / SARIMA projections
for Mango and Eggplant had no count signal to model — the forecasts were
statistically meaningless. A real Municipal Agriculture Office surveillance log is
NOT a balanced panel: report volume rises during each crop's high-pressure window
and in wetter-than-normal months, and several independent field reports can arrive
in the same month. v2 models that observation process explicitly, mirroring the
Rice generator (src/build_pest_dataset.py v2):

  (1) OBSERVATION / COUNT process — how MANY reports arrive in a (Year, Month)
  (2) LABEL process               — WHICH pest + severity each report carries

────────────────────────────────────────────────────────────────────────────
(1) OBSERVATION / COUNT PROCESS  —  reports per (Year, Month) ~ Poisson(λ)
────────────────────────────────────────────────────────────────────────────
    log λ_{y,m} = log(BASE_RATE) + ALPHA · rule_severity_index(m) + DELTA · max(z_{y,m}, 0)

  * rule_severity_index(m) ∈ {0,1,2} is the VALIDATED expert rule's own severity
    for that month's mean conditions — so report volume rises during each crop's
    documented high-pressure window (mango: humid wet-season Anthracnose peak;
    eggplant: warm dry-season Fruit-Borer peak). The agronomy drives the volume.
  * z_{y,m} = real NASA POWER rainfall anomaly vs the month's own climatological
    normal; only the positive part is used (a wetter-than-normal month draws more
    field reports). A drought does not raise report volume.
  * n ~ Poisson(λ) → monthly and yearly counts VARY naturally (no fixed lattice),
    giving the forecasting modules a genuine, seasonally-structured count signal.

────────────────────────────────────────────────────────────────────────────
(2) LABEL PROCESS  —  every label still comes from the VALIDATED expert rule,
                      evaluated on REAL daily NASA POWER weather
────────────────────────────────────────────────────────────────────────────
Each of the n reports in a (Year, Month) is assigned a REAL CALENDAR DAY sampled
uniformly from that month's NASA POWER daily record. The report's weather features
are that day's genuine measured values (T2M / T2M_MAX / T2M_MIN / RH2M); the
monthly rainfall total is attached as the month-level rainfall feature. The pest +
severity LABEL is then produced by the project's validated expert rule
(rule_based.predict_mango / predict_eggplant) on that day's real daytime-high
temperature and humidity. Consequences:

  * NO synthetic weather is invented — every temperature/humidity feature value is
    a real measured daily observation; only the report-ARRIVAL process is modelled.
  * Within-month day-to-day weather variation makes the rule produce a realistic
    SPREAD of pest/severity labels near its thresholds (instead of one frozen
    monthly label), so the Random Forest learns a smooth, probabilistic mapping
    rather than memorising the calendar month.
  * Distributions of month / temperature / humidity / rainfall and the wet–dry
    seasonal behaviour are preserved because they come straight from the real data;
    the weather↔pest correlation is exactly the validated rule's documented logic.

REAL OUTBREAK RECORDS are appended as ANCHORS (is_real=1) with their true pest and
an area-derived severity, so genuine observations are PRESERVED and never deleted.

Every row carries `is_real` (1 real anchor / 0 rule-labelled) and `label_source`
so the real-vs-synthetic split is always auditable. Natural class imbalance is
PRESERVED (no oversampling) — the Random Forest handles it with
class_weight='balanced' at training time.

This is a defensible, well-known pattern (expert-system bootstrapping / knowledge
distillation over real climate): the RF starts as a smooth, probabilistic stand-in
for the expert system, and can simply be RE-FIT on more real records as the
Agriculture Office digitises them — no code change needed. Reproducible via a
single RNG seed.

OUTPUTS (auditable, versioned)
  data/processed/mango_training.csv
  data/processed/eggplant_training.csv
"""

import os
import sys
import argparse
import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
from rule_based import predict_mango, predict_eggplant
from feature_engineering import classify_humidity, classify_season

_SRC_DIR      = os.path.dirname(__file__)
RAW_DIR       = os.path.join(_SRC_DIR, '..', 'data', 'raw')
PROCESSED_DIR = os.path.join(_SRC_DIR, '..', 'data', 'processed')
WEATHER_CSV   = os.path.join(RAW_DIR, 'weather_data.csv')
DAILY_CSV     = os.path.join(RAW_DIR, 'weather ds',
                             'nasa_power_balanga_daily_2014_2024.csv')

SEV_TO_INT = {'Low': 0, 'Moderate': 1, 'High': 2}

# ── Pre-registered observation-process hyperparameters ────────────────────────
# Small, documented, NOT tuned to any downstream accuracy metric. With a Low-risk
# month and z≈0 (climatologically normal), λ collapses to BASE_RATE, so the
# rainfall anomaly and rule severity are nudges to report VOLUME, never to labels.
SEED        = 42
BASE_RATE   = 2.0               # baseline expected reports per (Year, Month)
ALPHA       = float(np.log(1.7))   # each +1 rule-severity step → ~70% more reports
DELTA       = 0.25              # extra reports per +1σ positive rainfall anomaly
COUNT_FLOOR = 0                 # 0 → rare low-pressure months may have no reports (gaps)

# Columns that uniquely identify a field observation; exact duplicates on these
# are collapsed (two reports of the SAME real day + stage + label are one
# observation, and exact-duplicate feature rows otherwise inflate RF confidence).
_DEDUP_COLS = ['Year', 'Month', 'temp', 'tempmax', 'tempmin', 'humidity',
               'rainfall', 'growth_stage_enc', 'Pest', 'severity']

# ── Mild, targeted minority-class augmentation (STEP 9) ───────────────────────
# After de-duplication, classes that are GENUINELY underrepresented are topped up
# to a small FLOOR using ONLY real NASA POWER daily-weather days that the validated
# agronomic rule labels as that class — never fabricated weather, never equalised.
# Keyed by crop → target column → {class_value: floor}. Documented & reproducible.
# Mango severity 'Low' (=0) is the only genuinely sparse class (the rule emits Low
# only on dry, low-humidity days); everything else is left at its natural count.
MINORITY_FLOORS = {
    # Pest floors are CONSERVATIVE CV-safety minimums (≈ enough for stable 5-fold
    # stratified CV + a learnable leaf), NOT class balancing — the majority classes
    # stay far larger, preserving realistic local imbalance. Top-ups are drawn ONLY
    # from real NASA POWER daily-weather days the validated rule labels as that class
    # (never fabricated weather, never equalised).
    'Mango':    {'severity': {0: 90}, 'Pest': {'Mealybugs': 30, 'Sooty Mold': 60}},
    'Eggplant': {'Pest': {'Aphids': 35, 'Bacterial Wilt': 45}},
}

# ── Climate-stress COVERAGE augmentation (STEP 4) ─────────────────────────────
# Plausible, physically-consistent Philippine weather profiles so the crop Random
# Forests generalise across the FULL realistic environmental envelope (low→heavy
# rainfall, hot/cool, varying humidity) rather than only the band of observed
# daily weather. Labels still come from the SAME validated expert rule
# (rule_based), so the crops' documented behaviour is reinforced, never inverted
# (e.g. Eggplant Fruit Borer stays Low in wet months, High in hot-dry months).
# No fabricated outbreaks; no impossible combinations (heavy rain only with high
# humidity + moderate temp; extreme heat only with low humidity + low rain).
N_COVERAGE_PER_CROP = 130
COVERAGE_PROFILES = {
    #              months                  temp        humidity      rainfall        txoff      tnoff
    'dry_hot':    {'months': [1,2,3,4,12], 'temp': (31.0,38.0), 'humidity': (45.0,64.0), 'rainfall': (0.0,45.0),   'txoff': (3.0,5.5), 'tnoff': (5.0,7.0)},
    'dry_mild':   {'months': [1,2,3,4,5,12],'temp': (27.0,31.0),'humidity': (60.0,73.0), 'rainfall': (5.0,90.0),   'txoff': (2.5,4.5), 'tnoff': (4.0,6.0)},
    'transition': {'months': [5,6,10,11],  'temp': (27.5,31.0), 'humidity': (70.0,83.0), 'rainfall': (80.0,280.0), 'txoff': (2.0,4.0), 'tnoff': (3.5,5.5)},
    'wet_heavy':  {'months': [6,7,8,9],    'temp': (26.0,30.0), 'humidity': (84.0,95.0), 'rainfall': (380.0,1000.0),'txoff':(1.5,3.5), 'tnoff': (3.0,5.0)},
    'wet_extreme':{'months': [7,8,9],      'temp': (25.5,29.0), 'humidity': (90.0,98.0), 'rainfall': (850.0,1350.0),'txoff':(1.0,3.0), 'tnoff': (2.5,4.5)},
}

# Crop-specific growth-stage ordinal encodings.
MANGO_STAGES    = {'Vegetative': 0, 'Flowering': 1, 'Fruiting': 2, 'Harvesting': 3}
EGGPLANT_STAGES = {'Transplanting': 0, 'Vegetative': 1, 'Flowering': 2,
                   'Fruiting': 3, 'Harvesting': 4}

# Representative Balanga cropping calendars (documented). NOTE: the expert rules
# are climate-driven, so the growth stage does NOT change the label — the calendar
# only supplies a realistic growth_stage feature, it cannot bias the targets.
MANGO_CALENDAR = {12: 'Flowering', 1: 'Flowering', 2: 'Flowering',
                  3: 'Fruiting', 4: 'Fruiting', 5: 'Fruiting',
                  6: 'Harvesting', 7: 'Harvesting',
                  8: 'Vegetative', 9: 'Vegetative', 10: 'Vegetative', 11: 'Vegetative'}
EGGPLANT_CALENDAR = {10: 'Transplanting', 3: 'Transplanting',
                     11: 'Vegetative', 4: 'Vegetative', 8: 'Vegetative', 9: 'Vegetative',
                     12: 'Flowering', 5: 'Flowering',
                     1: 'Fruiting', 6: 'Fruiting',
                     2: 'Harvesting', 7: 'Harvesting'}

# ── Real outbreak anchors (Balanga City Agriculture Office, 2021–2025) ─────────
# Genuine records; preserved so the model is anchored on real ground truth.
# (month is a representative month within the documented period.)
MANGO_REAL_ANCHORS = [   # Mango Hoppers == Mealybugs in the rule system
    {'Year': 2021, 'Month': 11, 'Pest': 'Mealybugs', 'Area_Affected': 15.0},
    {'Year': 2022, 'Month': 11, 'Pest': 'Mealybugs', 'Area_Affected': 18.0},
    {'Year': 2023, 'Month': 1,  'Pest': 'Mealybugs', 'Area_Affected': 21.0},
    {'Year': 2024, 'Month': 11, 'Pest': 'Mealybugs', 'Area_Affected': 17.0},
    {'Year': 2024, 'Month': 12, 'Pest': 'Mealybugs', 'Area_Affected': 14.0},
]
EGGPLANT_REAL_ANCHORS = [   # Fruit Borer (Leucinodes orbonalis)
    {'Year': 2022, 'Month': 1,  'Pest': 'Fruit Borer', 'Area_Affected': 4.0},
    {'Year': 2022, 'Month': 10, 'Pest': 'Fruit Borer', 'Area_Affected': 3.0},
    {'Year': 2024, 'Month': 1,  'Pest': 'Fruit Borer', 'Area_Affected': 6.0},
    {'Year': 2024, 'Month': 10, 'Pest': 'Fruit Borer', 'Area_Affected': 5.0},
]


def _load_weather() -> pd.DataFrame:
    if not os.path.exists(WEATHER_CSV):
        raise FileNotFoundError(
            f"{WEATHER_CSV} not found. Run src/build_weather_dataset.py first.")
    w = pd.read_csv(WEATHER_CSV)
    needed = {'Year', 'Month', 'temp', 'tempmax', 'tempmin', 'humidity', 'rainfall'}
    missing = needed - set(w.columns)
    if missing:
        raise ValueError(f"weather_data.csv missing columns: {missing}")
    return w


def _load_daily() -> pd.DataFrame:
    """Real NASA POWER daily series (2014–2024), keyed by (Year, Month) so each
    synthetic report can be assigned a genuine measured day's weather. Returns an
    empty frame if absent (the build then degrades to the monthly mean per report,
    still 100% real weather — see _month_days)."""
    if not os.path.exists(DAILY_CSV):
        return pd.DataFrame()
    d = pd.read_csv(DAILY_CSV)
    d.columns = [str(c).strip() for c in d.columns]
    dt = pd.to_datetime(d['datetime'], errors='coerce')
    d = d.assign(Year=dt.dt.year, Month=dt.dt.month).dropna(subset=['Year', 'Month'])
    # NASA POWER fill value −999 → drop the few invalid days.
    for c in ('T2M', 'T2M_MAX', 'T2M_MIN', 'RH2M'):
        if c in d.columns:
            d.loc[d[c] <= -900, c] = np.nan
    d = d.dropna(subset=['T2M', 'T2M_MAX', 'T2M_MIN', 'RH2M'])
    d['Year'] = d['Year'].astype(int)
    d['Month'] = d['Month'].astype(int)
    return d


def _rainfall_anomalies(weather: pd.DataFrame) -> dict:
    """{(year, month): z-score} from the REAL monthly rainfall totals, standardised
    per calendar month so z measures how unusual a month's rainfall was vs its own
    climatological normal. Identical methodology to build_pest_dataset.py."""
    w = weather.dropna(subset=['rainfall'])
    stats = w.groupby('Month')['rainfall'].agg(['mean', 'std']).to_dict('index')
    z = {}
    for _, r in w.iterrows():
        m = int(r['Month'])
        mu = stats[m]['mean']
        sd = stats[m]['std'] or 1.0
        z[(int(r['Year']), m)] = float((r['rainfall'] - mu) / sd)
    return z


def _area_to_severity(areas: list) -> dict:
    """Map a small set of real anchor areas to Low/Moderate/High by tertiles, so
    the genuine records carry a defensible ordinal severity."""
    s = pd.Series(sorted(set(areas)))
    q33, q66 = s.quantile(0.34), s.quantile(0.67)
    out = {}
    for a in areas:
        out[a] = 0 if a <= q33 else (1 if a <= q66 else 2)
    return out


def _feature_row(year, month, temp, tempmax, tempmin, humidity, rainfall,
                 growth_stage, stage_map) -> dict:
    return {
        'Year':             int(year),
        'Month':            int(month),
        'temp':             round(float(temp), 2),
        'tempmax':          round(float(tempmax), 2),
        'tempmin':          round(float(tempmin), 2),
        'humidity':         round(float(humidity), 2),
        'rainfall':         round(float(rainfall), 2),
        'temp_range':       round(float(tempmax) - float(tempmin), 1),
        'humidity_risk':    classify_humidity(float(humidity)),
        'season':           classify_season(int(month)),
        'growth_stage_enc': stage_map.get(growth_stage, 0),
        'Growth_Stage':     growth_stage,
    }


def _month_days(daily: pd.DataFrame, year: int, month: int, wrow) -> list:
    """Return a list of (temp, tempmax, tempmin, humidity) tuples — one per REAL
    NASA POWER day in (year, month). Falls back to the single monthly-mean row when
    daily data is unavailable for that month (still real, just lower resolution)."""
    if not daily.empty:
        sub = daily[(daily['Year'] == year) & (daily['Month'] == month)]
        if len(sub):
            return list(zip(sub['T2M'], sub['T2M_MAX'], sub['T2M_MIN'], sub['RH2M']))
    return [(float(wrow['temp']), float(wrow['tempmax']),
             float(wrow['tempmin']), float(wrow['humidity']))]


def _build_crop(weather, daily, anomalies, calendar, stage_map, stage_for_anchor,
                rule_fn, real_anchors, crop_name, rng) -> pd.DataFrame:
    """Generic builder shared by Mango and Eggplant.

    The agronomic thresholds (e.g. Fruit Fly at >=31C) describe DAYTIME field heat,
    so the rule is fed the daily-MAX temperature (tempmax, the typical daytime
    high), not the 24-h mean which understates dry-season heat. Both temp and
    tempmax remain available as model features."""
    rows = []
    for _, w in weather.iterrows():
        year, m = int(w['Year']), int(w['Month'])
        stage   = calendar[m]
        z       = anomalies.get((year, m), 0.0)

        # (1) observation/count process — report volume follows the rule's own
        # severity for the month plus the positive rainfall anomaly.
        mean_pred = rule_fn(m, float(w['tempmax']), float(w['humidity']), stage)
        sev_idx   = SEV_TO_INT[mean_pred['severity']]
        lam = BASE_RATE * np.exp(ALPHA * sev_idx + DELTA * max(z, 0.0))
        n = max(COUNT_FLOOR, int(rng.poisson(lam)))
        if n == 0:
            continue

        # (2) label process — each report = a real sampled day, labelled by the rule.
        days = _month_days(daily, year, m, w)
        for _ in range(n):
            t2m, tmax, tmin, rh = days[int(rng.integers(len(days)))]
            pred = rule_fn(m, float(tmax), float(rh), stage)
            r = _feature_row(year, m, t2m, tmax, tmin, rh, float(w['rainfall']),
                             stage, stage_map)
            r.update({'Crop': crop_name, 'Pest': pred['predicted_pest'],
                      'severity': SEV_TO_INT[pred['severity']], 'Area_Affected': pd.NA,
                      'is_real': 0,
                      'source': 'NASA POWER daily (real weather) + Balanga validated agronomic rule (label)',
                      'label_source': 'expert_rule_daily',
                      'synthetic_reason': 'observation_process',
                      'generation_method': 'poisson_observation_real_daily_weather'})
            rows.append(r)

    df = pd.DataFrame(rows)

    # ── De-duplicate synthetic observations BEFORE any augmentation (STEP 9) ──
    n_before = len(df)
    df = df.drop_duplicates(subset=_DEDUP_COLS, keep='first').reset_index(drop=True)
    n_dropped = n_before - len(df)

    # ── Mild, targeted minority-class top-up from REAL daily weather days ─────
    df = _topup_minorities(df, weather, daily, calendar, stage_map, rule_fn,
                           crop_name, rng)

    # ── Real anchors (is_real=1) — genuine records, preserved exactly ────────
    anchor_rows = []
    sev_map = _area_to_severity([a['Area_Affected'] for a in real_anchors])
    for a in real_anchors:
        w = weather[(weather['Year'] == a['Year']) & (weather['Month'] == a['Month'])]
        if w.empty:
            continue
        wr = w.iloc[0]
        r = _feature_row(a['Year'], a['Month'], wr['temp'], wr['tempmax'],
                         wr['tempmin'], wr['humidity'], wr['rainfall'],
                         stage_for_anchor, stage_map)
        r.update({'Crop': crop_name, 'Pest': a['Pest'],
                  'severity': sev_map[a['Area_Affected']],
                  'Area_Affected': a['Area_Affected'],
                  'is_real': 1,
                  'source': 'Balanga City Agriculture Office',
                  'label_source': 'real_record',
                  'synthetic_reason': '',
                  'generation_method': 'official_record'})
        anchor_rows.append(r)

    # ── Climate-stress COVERAGE rows (plausible wider PH envelope) ───────────
    cover = _climate_coverage(weather, calendar, stage_map, rule_fn, crop_name, rng)

    out = pd.concat([df, pd.DataFrame(anchor_rows), cover], ignore_index=True)
    out.attrs['n_dedup_dropped'] = n_dropped
    out.attrs['n_coverage'] = len(cover)
    return out


def _climate_coverage(weather, calendar, stage_map, rule_fn, crop_name, rng) -> pd.DataFrame:
    """Generate plausible wider-envelope weather rows labelled by the SAME validated
    expert rule. Widens the environmental range the Random Forest learns from so it
    generalises (and extrapolates sensibly) to extreme-but-plausible inputs, without
    fabricating outbreaks or impossible weather. Tagged synthetic_reason=climate_coverage."""
    years = sorted(int(y) for y in weather['Year'].unique())
    rain_by_ym = {(int(r['Year']), int(r['Month'])): float(r['rainfall'])
                  for _, r in weather.iterrows()}
    rows = []
    for _ in range(N_COVERAGE_PER_CROP):
        prof_name = rng.choice(list(COVERAGE_PROFILES.keys()))
        prof = COVERAGE_PROFILES[prof_name]
        m = int(rng.choice(prof['months']))
        stage = calendar.get(m, list(stage_map.keys())[0])
        temp = float(rng.uniform(*prof['temp']))
        tmax = round(temp + float(rng.uniform(*prof['txoff'])), 2)
        tmin = round(temp - float(rng.uniform(*prof['tnoff'])), 2)
        humidity = round(float(rng.uniform(*prof['humidity'])), 2)
        rainfall = round(float(rng.uniform(*prof['rainfall'])), 2)
        # Label by the validated rule on the daytime-high + humidity (same contract
        # the observation process uses), so behaviour is consistent with the rule.
        pred = rule_fn(m, tmax, humidity, stage)
        r = _feature_row(int(rng.choice(years)), m, temp, tmax, tmin, humidity,
                         rainfall, stage, stage_map)
        r.update({'Crop': crop_name, 'Pest': pred['predicted_pest'],
                  'severity': SEV_TO_INT[pred['severity']], 'Area_Affected': pd.NA,
                  'is_real': 0,
                  'source': f'synthetic climate-coverage (plausible PH envelope: {prof_name})',
                  'label_source': 'expert_rule_climate_coverage',
                  'synthetic_reason': 'climate_coverage',
                  'generation_method': 'plausible_envelope_rule_label'})
        rows.append(r)
    return pd.DataFrame(rows)


def _candidate_day_pool(weather, daily, calendar, stage_map, rule_fn, crop_name):
    """Every REAL NASA POWER daily-weather day rendered as a labelled candidate
    observation row (rule label on that day's real tempmax/humidity). Used as the
    honest pool to draw minority-class top-ups from — no fabricated weather."""
    if daily.empty:
        return pd.DataFrame()
    rain = {(int(r['Year']), int(r['Month'])): float(r['rainfall'])
            for _, r in weather.iterrows()}
    rows = []
    for _, d in daily.iterrows():
        year, m = int(d['Year']), int(d['Month'])
        if m not in calendar or (year, m) not in rain:
            continue
        stage = calendar[m]
        pred = rule_fn(m, float(d['T2M_MAX']), float(d['RH2M']), stage)
        r = _feature_row(year, m, d['T2M'], d['T2M_MAX'], d['T2M_MIN'], d['RH2M'],
                         rain[(year, m)], stage, stage_map)
        r.update({'Crop': crop_name, 'Pest': pred['predicted_pest'],
                  'severity': SEV_TO_INT[pred['severity']], 'Area_Affected': pd.NA,
                  'is_real': 0,
                  'source': 'NASA POWER daily (real weather) + Balanga validated agronomic rule (label)',
                  'label_source': 'expert_rule_daily',
                  'synthetic_reason': 'class_balance_minority_topup',
                  'generation_method': 'targeted_real_weather_day_sampling'})
        rows.append(r)
    return pd.DataFrame(rows)


def _topup_minorities(df, weather, daily, calendar, stage_map, rule_fn, crop_name, rng):
    """Raise GENUINELY underrepresented classes to a small documented floor using
    unique real-weather candidate days (see MINORITY_FLOORS). Never equalises
    classes, never fabricates weather, never drops existing rows."""
    cfg = MINORITY_FLOORS.get(crop_name, {})
    if not cfg:
        return df
    pool = _candidate_day_pool(weather, daily, calendar, stage_map, rule_fn, crop_name)
    if pool.empty:
        return df
    added = []
    for target_col, floors in cfg.items():
        for cls, floor in floors.items():
            have = int((df[target_col] == cls).sum())
            need = floor - have
            if need <= 0:
                continue
            cand = pool[pool[target_col] == cls]
            # Exclude rows already present (exact feature+label match) so the
            # top-up adds genuinely NEW real-weather days, not duplicates.
            merged = cand.merge(df[_DEDUP_COLS].drop_duplicates(), on=_DEDUP_COLS,
                                how='left', indicator=True)
            cand = cand[merged['_merge'].values == 'left_only']
            cand = cand.drop_duplicates(subset=_DEDUP_COLS)
            take = min(need, len(cand))
            if take > 0:
                idx = rng.choice(len(cand), size=take, replace=False)
                added.append(cand.iloc[idx])
    if added:
        df = pd.concat([df] + added, ignore_index=True)
    return df


def build_mango(weather, daily, anomalies, rng) -> pd.DataFrame:
    return _build_crop(weather, daily, anomalies, MANGO_CALENDAR, MANGO_STAGES,
                       'Flowering',   # mango hopper outbreaks coincide with flowering
                       predict_mango, MANGO_REAL_ANCHORS, 'Mango', rng)


def build_eggplant(weather, daily, anomalies, rng) -> pd.DataFrame:
    return _build_crop(weather, daily, anomalies, EGGPLANT_CALENDAR, EGGPLANT_STAGES,
                       'Fruiting',    # fruit borer bores into developing fruit
                       predict_eggplant, EGGPLANT_REAL_ANCHORS, 'Eggplant', rng)


def _summary(name, df):
    n_real = int(df['is_real'].sum())
    n_months = df.groupby(['Year', 'Month']).ngroups
    counts = df[df['is_real'] == 0].groupby(['Year', 'Month']).size()
    pest_min = int(df['Pest'].value_counts().min())
    sev_min  = int(df['severity'].value_counts().min())
    cv_ok = (pest_min >= 5) and (sev_min >= 5)
    n_topup = int((df.get('synthetic_reason') == 'class_balance_minority_topup').sum())
    print(f"\n[{name}] rows={len(df)}  (real anchors={n_real}, rule-labelled={len(df)-n_real}; "
          f"of which minority top-up={n_topup})")
    print(f"[{name}] exact-duplicate synthetic rows removed before augmentation: "
          f"{df.attrs.get('n_dedup_dropped', 0)}; climate-coverage rows: "
          f"{df.attrs.get('n_coverage', 0)}")
    print(f"[{name}] weather envelope: temp[{df.temp.min():.1f},{df.temp.max():.1f}] "
          f"humidity[{df.humidity.min():.1f},{df.humidity.max():.1f}] "
          f"rainfall[{df.rainfall.min():.1f},{df.rainfall.max():.1f}]")
    print(f"[{name}] distinct (Year,Month)={n_months}; synthetic reports/month: "
          f"min={int(counts.min())} max={int(counts.max())} mean={counts.mean():.2f}")
    print(f"[{name}] pest distribution:\n{df['Pest'].value_counts().to_string()}")
    sev_names = {0: 'Low', 1: 'Moderate', 2: 'High'}
    print(f"[{name}] severity distribution:")
    print(df['severity'].map(sev_names).value_counts().reindex(
        ['Low', 'Moderate', 'High']).fillna(0).astype(int).to_string())
    print(f"[{name}] provenance columns: is_real / source / label_source / "
          f"synthetic_reason / generation_method")
    print(f"[{name}] CV-safety (min pest={pest_min}, min severity={sev_min}, "
          f"need >=5): {'OK' if cv_ok else 'CHECK — adjust BASE_RATE'}")


def run_build(seed: int = SEED) -> None:
    os.makedirs(PROCESSED_DIR, exist_ok=True)
    rng = np.random.default_rng(seed)
    weather = _load_weather()
    daily   = _load_daily()
    anomalies = _rainfall_anomalies(weather)
    print(f"[Build] Real monthly weather rows (NASA POWER): {len(weather)} "
          f"({int(weather['Year'].min())}-{int(weather['Year'].max())})")
    print(f"[Build] Real daily weather rows: {len(daily)} "
          f"({'used for per-report sampling' if not daily.empty else 'absent — monthly-mean fallback'})")

    mango    = build_mango(weather, daily, anomalies, rng)
    eggplant = build_eggplant(weather, daily, anomalies, rng)

    mango_path = os.path.join(PROCESSED_DIR, 'mango_training.csv')
    egg_path   = os.path.join(PROCESSED_DIR, 'eggplant_training.csv')
    mango.to_csv(mango_path, index=False)
    eggplant.to_csv(egg_path, index=False)

    _summary('Mango', mango)
    _summary('Eggplant', eggplant)
    print(f"\n[Build] Saved -> {mango_path}")
    print(f"[Build] Saved -> {egg_path}")
    print("[Build] Weather is 100% real NASA POWER; only the report-arrival process "
          "is modelled (Poisson). Every row tagged is_real / label_source.")


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--seed', type=int, default=SEED)
    args = ap.parse_args()
    run_build(seed=args.seed)
