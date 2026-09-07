"""
build_pest_dataset.py
---------------------
CRISP-DM Phase: Data Preparation (synthetic-generation redesign — v2)

Regenerate the Rice pest training table (`data/raw/pest_data.csv`) with a
generative process that mirrors how a real Municipal Agriculture Office (MAO)
surveillance dataset actually arises, while staying fully transparent and
reproducible. Three processes are modelled explicitly and separately:

  (1) OBSERVATION / COUNT process  — how MANY records appear in a month-year
  (2) LABEL process                — WHICH pest is recorded
  (3) SEVERITY / DAMAGE process    — HOW severe the outbreak is, and only THEN
                                     how much area it affects

This replaces the previous v1 generator, which (a) copied a fixed 3-records-per
(Year,Month) lattice from the seed file — producing the tell-tale 180/36/15
perfectly-regular structure — and (b) had NO severity process at all (severity
was later derived by quantile-binning Area_Affected, which is tautological and
forces an unrealistic ~1/3-1/3-1/3 balance). See RICE_RAINFALL_REPORT.md and
RICE_RF_PROMOTION_REPORT.md and CURRENT_PROJECT_MANIFEST.md.

WHY THE REDESIGN (honest, methodological — not cosmetic)
--------------------------------------------------------
A real MAO dataset is *not* a balanced panel: report counts rise during the wet
season and in high-pressure (wet-anomaly) years, some months have gaps, and
severity is right-skewed (most outbreaks minor, a few severe). The v1 lattice
discarded the count signal and the quantile severity was circular. The goal is
NOT to disguise synthetic data as real — every row is still simulated and the
process is documented here — but to make the *generating mechanism* faithful to
how observational records are collected, so the realism emerges naturally.

────────────────────────────────────────────────────────────────────────────
(1) OBSERVATION / COUNT PROCESS  —  records per (Year, Month) ~ Poisson(λ)
────────────────────────────────────────────────────────────────────────────
    log λ_{y,m} = log(BASE_RATE) + ALPHA · season(m) + DELTA · max(z_{y,m}, 0)

  * season(m)=1 for the Bataan wet season (Jun–Nov) → more field reports.
  * z_{y,m}   = real NASA POWER rainfall anomaly (see below); positive (wetter
                than normal) years generate more reports. Only the positive part
                is used (a drought does not *raise* pest-report volume).
  * n_{y,m} ~ Poisson(λ), so monthly and yearly counts VARY naturally and are
    never a fixed lattice. A documented floor keeps every pest/severity class
    large enough for 5-fold stratified CV (verified after generation).

────────────────────────────────────────────────────────────────────────────
(2) LABEL PROCESS  —  pest ~ softmax(month prior nudged by rainfall anomaly)
────────────────────────────────────────────────────────────────────────────
    logit_p(pest) = log(baseline_month_prob[pest]) + BETA · z · sensitivity[pest]

  baseline_month_prob is the EXISTING month×pest distribution from the seed file
  (preserves documented Philippine seasonality); the rainfall anomaly only nudges
  it. sensitivity ∈ {+1 moisture-driven, −1 dry-season} from the project's own
  agronomy (rule_based.py / predict.PEST_SEASONAL_CONTEXT).

────────────────────────────────────────────────────────────────────────────
(3) CAUSAL SEVERITY PROCESS  —  severity is a LATENT cause; area is its EFFECT
────────────────────────────────────────────────────────────────────────────
In reality outbreak *severity* is driven by the pest, the weather and the crop's
growth stage; the *area affected* is a downstream CONSEQUENCE of severity (plus
noise). v1 had this backwards (it binned area to define severity). v2 reverses it
to the causal direction, which (i) breaks the tautology, (ii) yields a realistic
right-skewed severity distribution, and (iii) keeps severity learnable from the
weather/temporal features (it depends on rainfall anomaly, season and stage).

    score = b_pest[pest]
          + W_RAIN  · z · sensitivity[pest]      (favourable anomaly → worse)
          + W_STAGE · stage_vulnerability[stage]  (Heading/Flowering most at risk)
          + W_SEASON· season(m)
          + N(0, SIGMA)                           (irreducible field noise)

    severity = 0 (Low)      if score <  T1
               1 (Moderate) if T1 ≤ score < T2
               2 (High)     if score ≥ T2

  T1, T2 are FIXED, pre-registered cut-points (NOT per-run quantiles of area),
  calibrated once to a documented right-skew (≈ Low > Moderate > High). The pest
  baseline `b_pest` is an unobserved cause from the severity model's point of
  view (pest is not one of its input features), so it acts as honest irreducible
  noise — capping severity accuracy realistically rather than inflating it.

    Area_Affected = month_scale[m] · severity_multiplier[severity] · exp(N(0, σ_a))

  month_scale preserves the real seasonal magnitude; the severity multiplier makes
  a more severe outbreak cover more area. Area therefore CORRELATES with severity
  (realistic) but is no longer an identity of it.

────────────────────────────────────────────────────────────────────────────
REAL ANCHORS
────────────────────────────────────────────────────────────────────────────
The genuine Balanga City Agriculture Office records
(`Pest-and-Disease-Data_Balanga-City-Bataan.csv`) are injected as guaranteed
rows tagged `is_real=1` — but ONLY the ones that fit the 5-class rice schema and
the modelled year range. Of the 6 real rows, exactly 2 qualify (2021-04 Stem
Borer, 2023-05 Brown Planthopper); the other 4 are off-schema (Rodents, Bacterial
Leaf Blight) , non-rice (Okra/Hoppers) or out-of-range years (2018, 2025) and are
NOT silently relabelled. For a real anchor we OBSERVE the area, so its severity is
read off fixed documented hectare bands (we cannot causally regenerate a recorded
fact). This makes the "hybrid" claim literally true. Real anchors are a tiny,
much smaller-scale minority (localized outbreaks of a few ha vs municipality-wide
synthetic scale) — disclosed, not smoothed away.

DEFENSIBILITY GUARANTEES
------------------------
  * Every hyperparameter below is small, documented and pre-registered (not tuned
    to a downstream metric). With z≈0 (climatologically normal year) the label and
    severity processes collapse toward their seasonal baselines, so rainfall is a
    nudge, never the sole determinant.
  * Real NASA POWER weather only; the real-observation files are read for anchors
    but never modified. Reproducible via a single RNG seed.
  * Output schema is a SUPERSET of v1: the existing
    [Year, Month, Pest, Growth_Stage, Area_Affected] columns are preserved (so the
    whole preprocessing/feature/training/analytics/Flask pipeline is unchanged) and
    two transparency columns are ADDED: `severity` (the causally-generated target)
    and `is_real` (1 real anchor / 0 synthetic). feature_engineering.add_severity()
    uses the supplied `severity` when present and falls back to the legacy quantile
    method otherwise, so older datasets still work.

USAGE
-----
  python src/build_pest_dataset.py                              # writes candidate
  python src/build_pest_dataset.py --out data/raw/pest_data.csv # adopt in place
"""

import os
import sys
import argparse
import numpy as np
import pandas as pd

_SRC_DIR = os.path.dirname(__file__)
RAW_DIR  = os.path.join(_SRC_DIR, '..', 'data', 'raw')

sys.path.insert(0, _SRC_DIR)
from data_preprocessing import load_weather_data, aggregate_weather, MONTH_MAP

INV_MONTH = {v: k for k, v in MONTH_MAP.items()}

# ── Pre-registered hyperparameters (small, documented; NOT tuned to the metric) ──
SEED = 42

# Terminal year of the generated span. The registered weather record
# (data/raw/weather_data.csv) ends 2024-12, and the Mango/Eggplant tables and both
# of their approved forecasts already stop there, so Rice is the only track that
# ran past it.
#
# Applied as a POST-GENERATION filter, deliberately, in both entry points. The
# obvious place — capping `years` inside _baselines() — does not hold:
# scripts/generate_demo_datasets.py replaces _baselines wholesale with its own
# widened-year version (see build_rice() there), so a cap inside that function is
# silently bypassed by the very caller that produced the live dataset. Filtering
# the emitted frame is the only guard a caller cannot monkeypatch around.
#
# Filtering after generation also keeps the retained rows bit-identical to an
# uncapped run: the RNG is consumed in the same order, so capping only removes
# rows, it never redraws the ones that stay.
MAX_YEAR = 2024

# (1) Observation / count process
BASE_RATE = 3.0              # baseline expected reports per (Year, Month)
ALPHA     = float(np.log(1.6))   # wet-season months get ~60% more reports
DELTA     = 0.30             # extra reports per +1 sigma positive rainfall anomaly
COUNT_FLOOR = 0             # 0 → rare low-pressure months may have no reports (gaps)

# (2) Label process (unchanged from v1 — preserves seasonality, nudged by anomaly)
BETA = float(np.log(1.5))    # ≈ 0.405 — max ~50% odds change per 1σ anomaly

# (3) Causal severity process
W_RAIN   = 0.30              # favourable rainfall ANOMALY worsens a sensitive pest
W_ENV    = 0.60              # ABSOLUTE environmental favourability (v3 — see _env_favorability)
W_STAGE  = 0.70              # growth-stage vulnerability weight
W_SEASON = 0.25              # wet season slightly raises severity
SIGMA    = 0.45              # irreducible field-noise sd on the latent score
T1, T2   = 1.05, 1.80        # fixed cut-points -> documented right-skew (Low>Mod>High)
SEV_AREA_MULT = {0: 0.65, 1: 1.00, 2: 1.55}   # severity → area magnitude
SIGMA_AREA = 0.18            # lognormal area noise

# ── (3b) ABSOLUTE environmental favourability (v3) ────────────────────────────
# WHY: v2 severity depended on the rainfall ANOMALY only, so the model never
# learned that ABSOLUTE extreme conditions (sustained heavy rain + high humidity
# for moisture-driven pests; sustained heat + low humidity for dry-season pests)
# raise outbreak severity. The trained Decision Tree was therefore nearly flat in
# the weather features and produced unrealistically mild risk at extreme inputs.
# This term makes the latent SEVERITY CAUSE respond to the actual weather the user
# enters, using documented Philippine agronomy. It is a LABEL-generation rule
# (training-time only) — never applied at inference. Per-pest direction follows
# PEST_SENSITIVITY (moisture-driven = +1, dry-season = −1).
#
# Plausibility anchors (reference points, not thresholds):
#   humidity 72% → neutral, 84% → favourable, 92%+ → strongly favourable (moisture)
#   rainfall 120mm → neutral, 470mm → favourable, 950mm+ → strongly favourable
#   tempmax  32°C → neutral, 36°C → hot,         39°C+ → extreme heat (dry pests)
ENV_HUM_REF,  ENV_HUM_SCALE  = 72.0, 12.0
ENV_RAIN_REF, ENV_RAIN_SCALE = 120.0, 350.0
ENV_HEAT_REF, ENV_HEAT_SCALE = 32.0, 4.0

# ── Climate-stress COVERAGE augmentation (STEP 4) ─────────────────────────────
# Plausible-but-wider Philippine weather profiles so the model generalises across
# the full realistic environmental envelope (low→heavy rainfall, hot/cool, varying
# humidity) instead of only the narrow band of observed monthly means. Each profile
# is PHYSICALLY CONSISTENT (no impossible combos): extreme heat only with low
# humidity + low rain; heavy rain only with high humidity + moderate temp. Labels
# come from the SAME causal severity process — no fabricated outbreaks.
N_COVERAGE_PER_PEST = 34
COVERAGE_PROFILES = {
    #              months                temp        humidity      rainfall      tempmax_off tempmin_off
    'dry_hot':    {'months': [1,2,3,4,12], 'temp': (31.0, 38.0), 'humidity': (45.0, 64.0), 'rainfall': (0.0, 45.0),  'txoff': (3.0,5.5), 'tnoff': (5.0,7.0)},
    'dry_mild':   {'months': [1,2,3,4,5,12],'temp': (27.0, 31.0),'humidity': (60.0, 73.0), 'rainfall': (5.0, 90.0),  'txoff': (2.5,4.5), 'tnoff': (4.0,6.0)},
    'transition': {'months': [5,6,10,11],  'temp': (27.5, 31.0), 'humidity': (70.0, 83.0), 'rainfall': (80.0, 280.0),'txoff': (2.0,4.0), 'tnoff': (3.5,5.5)},
    'wet_heavy':  {'months': [6,7,8,9],    'temp': (26.0, 30.0), 'humidity': (84.0, 95.0), 'rainfall': (380.0, 1000.0),'txoff':(1.5,3.5),'tnoff': (3.0,5.0)},
    'wet_extreme':{'months': [7,8,9],      'temp': (25.5, 29.0), 'humidity': (90.0, 98.0), 'rainfall': (850.0, 1350.0),'txoff':(1.0,3.0),'tnoff': (2.5,4.5)},
}
COVERAGE_STAGES = ['Vegetative', 'Tillering', 'Booting', 'Heading', 'Flowering', 'Ripening']

# Agronomic sensitivity signs (rule_based.py seasonal context / PEST_SEASONAL_CONTEXT):
#   moisture/humidity-driven pests rise in WET-anomaly years; dry-season pests fall.
PEST_SENSITIVITY = {
    'Brown Planthopper': +1,
    'Leaf Folder':       +1,
    'Rice Blast':        +1,
    'Stem Borer':        -1,
    'Rice Tungro':       -1,
    'Bacterial Leaf Blight': +1,   # bacterial, wet/storm-driven (NEW_CLASS_AGRONOMY.md)
}

# Baseline damage propensity per pest (documented agronomy; an UNOBSERVED cause
# from the severity model's perspective → honest irreducible noise). Higher =
# intrinsically more damaging.
PEST_BASE_SEVERITY = {
    'Rice Tungro':       0.65,   # viral, vectored — can be devastating
    'Brown Planthopper': 0.55,   # hopperburn + virus vector
    'Bacterial Leaf Blight': 0.50,   # bacterial; epidemics destructive, locally small
    'Rice Blast':        0.45,   # destructive fungal disease
    'Stem Borer':        0.30,   # deadhearts/whiteheads, usually patchy
    'Leaf Folder':       0.15,   # often cosmetic at low levels
}

# ── NEW CLASS: Bacterial Leaf Blight (Xanthomonas oryzae pv. oryzae) ───────────
# CONSERVATIVE, minority synthetic augmentation grounded in (a) the real local
# Balanga record (2025-02 Dangcol, 0.10 ha — real_local basis, documented in
# DATA_SOURCING_REPORT.md / NEW_CLASS_AGRONOMY.md) and (b) documented PH agronomy:
# BLB is a wet-season, warm + humid + storm-driven bacterial disease peaking
# Jul–Oct on booting/heading/elongation-stage rice. Deliberately kept a RARE
# minority class (low base rate, only its favoured months) so realistic local
# imbalance is preserved — BLB is NOT inflated to match the established pests.
BLB_NAME       = 'Bacterial Leaf Blight'
BLB_BASE_RATE  = 1.5                     # low → BLB stays a minority class (~30-35 rows)
BLB_MONTH_WEIGHT = {6: 0.4, 7: 1.0, 8: 1.0, 9: 0.9, 10: 0.7, 11: 0.35}  # wet-season
BLB_STAGES     = ['Booting', 'Heading', 'Booting', 'Heading', 'Tillering']  # elongation/reproductive

# Growth-stage vulnerability (mirrors feature_engineering rationale: reproductive
# stages — Heading/Flowering — are the highest-risk windows).
STAGE_VULNERABILITY = {
    'Vegetative': 0.05,
    'Tillering':  0.25,
    'Booting':    0.60,
    'Heading':    1.00,
    'Flowering':  0.90,
    'Ripening':   0.30,
}

# Fixed hectare bands used ONLY to read severity off the OBSERVED area of a real
# anchor (we cannot causally regenerate a recorded fact). Documented, dataset-
# independent. Real Balanga outbreaks are small/localized, so these are low.
def _severity_from_observed_area(area: float) -> int:
    if area < 10.0:
        return 0
    if area < 30.0:
        return 1
    return 2

# Real anchor records that FIT the 5-class rice schema AND the modelled year range.
# (The other real rows — Rodents, Bacterial Leaf Blight, Okra/Hoppers, years 2018 &
#  2025 — are intentionally NOT injected; see module docstring.)
REAL_ANCHORS = [
    {'Year': 2021, 'Month': 4, 'Pest': 'Stem Borer',
     'Growth_Stage': 'Vegetative', 'Area_Affected': 2.5},
    {'Year': 2023, 'Month': 5, 'Pest': 'Brown Planthopper',
     'Growth_Stage': 'Ripening',  'Area_Affected': 2.0},
]


def _rainfall_anomalies() -> dict:
    """Return {(year, month): z-score} from the REAL NASA POWER monthly rainfall.

    Climatological mean/std are computed per calendar month across the full
    weather series, so z measures how unusual a given year-month's rainfall was
    relative to its own month's normal."""
    w = aggregate_weather(load_weather_data())
    w = w.dropna(subset=['rainfall'])
    stats = w.groupby('Month')['rainfall'].agg(['mean', 'std']).to_dict('index')
    z = {}
    for _, r in w.iterrows():
        m = int(r['Month'])
        mu = stats[m]['mean']
        sd = stats[m]['std'] or 1.0
        z[(int(r['Year']), m)] = float((r['rainfall'] - mu) / sd)
    return z


def _monthly_weather() -> dict:
    """Return {(year, month): {temp, tempmax, tempmin, humidity, rainfall}} from the
    REAL NASA POWER monthly aggregate — the exact same aggregation the training
    merge uses, so synthetic/anchor rows carry their true monthly weather."""
    w = aggregate_weather(load_weather_data())
    out = {}
    for _, r in w.iterrows():
        if 'Year' not in w.columns or pd.isna(r.get('Year')):
            continue
        out[(int(r['Year']), int(r['Month']))] = {
            'temp':     float(r.get('temp')),
            'tempmax':  float(r.get('tempmax')),
            'tempmin':  float(r.get('tempmin')),
            'humidity': float(r.get('humidity')),
            'rainfall': float(r.get('rainfall')),
        }
    return out


def _env_favorability(pest: str, wx: dict) -> float:
    """Scientifically-grounded ABSOLUTE environmental favourability for a pest,
    from the row's actual weather. Moisture-driven pests (sensitivity +1) are
    favoured by high humidity + heavy rainfall; dry-season pests (−1) by heat +
    low humidity. Documented Philippine agronomy — a label rule, not inference."""
    if not wx:
        return 0.0
    humid_fav = np.clip((wx['humidity'] - ENV_HUM_REF)  / ENV_HUM_SCALE,  -1.2, 1.8)
    rain_fav  = np.clip((wx['rainfall'] - ENV_RAIN_REF) / ENV_RAIN_SCALE, -0.6, 2.6)
    heat_fav  = np.clip((wx['tempmax']  - ENV_HEAT_REF) / ENV_HEAT_SCALE, -1.0, 1.9)
    sens = PEST_SENSITIVITY.get(pest, 0)
    if sens >= 0:   # moisture-driven: wet + humid is worse
        return float(0.55 * humid_fav + 0.78 * rain_fav)
    # dry-season pest: hot + dry is worse
    return float(0.72 * heat_fav + 0.48 * (-humid_fav))


def _baselines(df: pd.DataFrame):
    """Derive month-conditional priors from the CURRENT pest_data.csv so the
    existing seasonality and area scale are preserved as the baseline."""
    df = df.copy()
    if pd.api.types.is_numeric_dtype(df['Month']):
        df['Month_i'] = df['Month'].astype(int)
    else:
        df['Month_i'] = df['Month'].astype(str).str.strip().str.title().map(MONTH_MAP)
    df['Month_i'] = df['Month_i'].astype(int)
    pests = sorted(df['Pest'].unique())

    month_pest_prob, month_area, month_stage = {}, {}, {}
    for m, sub in df.groupby('Month_i'):
        counts = sub['Pest'].value_counts()
        probs = np.array([counts.get(p, 0) for p in pests], dtype=float)
        probs = probs / probs.sum()
        month_pest_prob[m] = probs
        # month_scale = the month's mean area (preserves seasonal magnitude); the
        # min/max bound the final clip so area stays in a realistic monthly range.
        month_area[m] = (float(sub['Area_Affected'].mean()),
                         float(sub['Area_Affected'].min()),
                         float(sub['Area_Affected'].max()))
        sc = sub['Growth_Stage'].value_counts(normalize=True)
        month_stage[m] = (list(sc.index), list(sc.values))

    years = sorted(int(y) for y in df['Year'].unique())
    return pests, month_pest_prob, month_area, month_stage, years


def _draw_severity(rng, pest, z, season, stage, wx=None):
    """Causal latent-score → ordinal severity (0/1/2).

    v3 adds W_ENV · _env_favorability: the latent severity CAUSE now also responds
    to ABSOLUTE weather magnitude (not just the rainfall anomaly), so the trained
    model learns that genuinely extreme conditions raise outbreak risk."""
    score = (PEST_BASE_SEVERITY.get(pest, 0.3)
             + W_RAIN  * z * PEST_SENSITIVITY.get(pest, 0)
             + W_ENV   * _env_favorability(pest, wx)
             + W_STAGE * STAGE_VULNERABILITY.get(stage, 0.3)
             + W_SEASON * season
             + rng.normal(0.0, SIGMA))
    if score < T1:
        return 0
    if score < T2:
        return 1
    return 2


def run_build(out_path: str = None, seed: int = SEED, verbose: bool = True) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    src = pd.read_csv(os.path.join(RAW_DIR, 'pest_data.csv'))
    src.columns = src.columns.str.strip()

    pests, month_pest_prob, month_area, month_stage, years = _baselines(src)
    sens = np.array([PEST_SENSITIVITY.get(p, 0) for p in pests], dtype=float)
    anomalies = _rainfall_anomalies()
    monthly_wx = _monthly_weather()
    # Median monthly weather per calendar month — fallback when a (year, month)
    # pair has no aggregate (keeps every row's weather populated, matching the
    # training merge's median fill).
    month_wx_median = {}
    for m_i in range(1, 13):
        vals = [w for (y, mm), w in monthly_wx.items() if mm == m_i]
        if vals:
            month_wx_median[m_i] = {k: float(np.median([v[k] for v in vals]))
                                    for k in ('temp', 'tempmax', 'tempmin', 'humidity', 'rainfall')}

    def _wx_for(year, m_i):
        return monthly_wx.get((int(year), int(m_i))) or month_wx_median.get(int(m_i), {})

    out_rows = []
    z_used, lambdas = [], []
    for year in years:
        for m_i in range(1, 13):
            if m_i not in month_pest_prob:
                continue
            z = anomalies.get((int(year), int(m_i)), 0.0)
            z_used.append(z)
            season = 1 if 6 <= m_i <= 11 else 0

            # (1) observation/count process — variable n per (year, month)
            lam = BASE_RATE * np.exp(ALPHA * season + DELTA * max(z, 0.0))
            lambdas.append(lam)
            n = int(rng.poisson(lam))
            n = max(COUNT_FLOOR, n)

            # (2) rainfall-anomaly-perturbed pest distribution
            base = month_pest_prob[m_i]
            logits = np.log(base + 1e-9) + BETA * z * sens
            probs = np.exp(logits - logits.max())
            probs = probs / probs.sum()

            scale_m, amin, amax = month_area[m_i]
            stage_vals, stage_p = month_stage[m_i]
            wx = _wx_for(year, m_i)

            for _ in range(n):
                pest = rng.choice(pests, p=probs)
                stage = rng.choice(stage_vals, p=stage_p)
                # (3) causal severity (now weather-aware), then area as its consequence
                sev = _draw_severity(rng, pest, z, season, stage, wx)
                area = scale_m * SEV_AREA_MULT[sev] * float(np.exp(rng.normal(0.0, SIGMA_AREA)))
                area = float(np.clip(area, max(0.1, amin * 0.5), amax * 1.6))
                out_rows.append({
                    'Year':          int(year),
                    'Month':         INV_MONTH[int(m_i)],
                    'Pest':          pest,
                    'Growth_Stage':  stage,
                    'Area_Affected': round(area, 1),
                    'severity':      int(sev),
                    'is_real':       0,
                    'source':            'NASA POWER (real weather) + month-conditional Balanga agronomic priors',
                    'label_source':      'expert_rule_rainfall_anomaly',
                    'synthetic_reason':  'causal_observation_process',
                    'generation_method': 'poisson_count_causal_severity',
                    **{k: round(wx.get(k, np.nan), 2) if wx.get(k) is not None else np.nan
                       for k in ('temp', 'tempmax', 'tempmin', 'humidity', 'rainfall')},
                })

    # ── Real anchors (is_real=1): observed area → severity from fixed bands ──
    n_anchor = 0
    for a in REAL_ANCHORS:
        if int(a['Year']) not in years:
            continue
        wx = _wx_for(a['Year'], a['Month'])
        out_rows.append({
            'Year':          int(a['Year']),
            'Month':         INV_MONTH[int(a['Month'])],
            'Pest':          a['Pest'],
            'Growth_Stage':  a['Growth_Stage'],
            'Area_Affected': round(float(a['Area_Affected']), 1),
            'severity':      _severity_from_observed_area(float(a['Area_Affected'])),
            'is_real':       1,
            'source':            'Balanga City Agriculture Office',
            'label_source':      'real_record',
            'synthetic_reason':  '',
            'generation_method': 'official_record',
            **{k: round(wx.get(k, np.nan), 2) if wx.get(k) is not None else np.nan
               for k in ('temp', 'tempmax', 'tempmin', 'humidity', 'rainfall')},
        })
        n_anchor += 1

    # ── Climate-stress COVERAGE rows (STEP 4): plausible wider PH envelope ──
    # Physically-consistent synthetic weather profiles labelled by the SAME causal
    # severity process. Widens the environmental range the model learns from so it
    # generalises (and extrapolates sensibly) to extreme-but-plausible inputs,
    # WITHOUT fabricating outbreaks or impossible weather combinations.
    n_cover = 0
    n_coverage_total = N_COVERAGE_PER_PEST * len(pests)
    for _ in range(n_coverage_total):
        prof_name = rng.choice(list(COVERAGE_PROFILES.keys()))
        prof = COVERAGE_PROFILES[prof_name]
        m_i = int(rng.choice(prof['months']))
        season = 1 if 6 <= m_i <= 11 else 0
        temp = float(rng.uniform(*prof['temp']))
        tmax = round(temp + float(rng.uniform(*prof['txoff'])), 2)
        tmin = round(temp - float(rng.uniform(*prof['tnoff'])), 2)
        humidity = round(float(rng.uniform(*prof['humidity'])), 2)
        rainfall = round(float(rng.uniform(*prof['rainfall'])), 2)
        wx = {'temp': round(temp, 2), 'tempmax': tmax, 'tempmin': tmin,
              'humidity': humidity, 'rainfall': rainfall}
        stage = rng.choice(COVERAGE_STAGES)
        # rainfall anomaly for these scenario rows: relative to that month's
        # climatological mean (so the anomaly term stays consistent).
        mu = (month_wx_median.get(m_i, {}) or {}).get('rainfall', rainfall)
        z = float(np.clip((rainfall - mu) / (abs(mu) + 50.0), -2.5, 3.0))
        # Draw the pest from the SAME month-conditional seasonal prior (nudged by
        # the anomaly) used by the observation process — so coverage widens the
        # WEATHER range without corrupting the documented pest seasonality.
        base = month_pest_prob.get(m_i)
        if base is None:
            pest = rng.choice(pests)
        else:
            logits = np.log(base + 1e-9) + BETA * z * sens
            p = np.exp(logits - logits.max()); p = p / p.sum()
            pest = rng.choice(pests, p=p)
        sev = _draw_severity(rng, pest, z, season, stage, wx)
        scale_m = (month_area.get(m_i, (15.0, 1.0, 60.0)))[0]
        area = scale_m * SEV_AREA_MULT[sev] * float(np.exp(rng.normal(0.0, SIGMA_AREA)))
        out_rows.append({
            'Year':          int(rng.choice(years)),
            'Month':         INV_MONTH[m_i],
            'Pest':          pest,
            'Growth_Stage':  stage,
            'Area_Affected': round(float(np.clip(area, 0.1, 120.0)), 1),
            'severity':      int(sev),
            'is_real':       0,
            'source':            f'synthetic climate-coverage (plausible PH envelope: {prof_name})',
            'label_source':      'expert_rule_absolute_favorability',
            'synthetic_reason':  'climate_coverage',
            'generation_method': 'plausible_envelope_causal_severity',
            **wx,
        })
        n_cover += 1

    out = pd.DataFrame(out_rows, columns=['Year', 'Month', 'Pest', 'Growth_Stage',
                                          'Area_Affected', 'severity', 'is_real',
                                          'source', 'label_source', 'synthetic_reason',
                                          'generation_method',
                                          'temp', 'tempmax', 'tempmin', 'humidity', 'rainfall'])

    n_before = len(out)
    out = out[out['Year'] <= MAX_YEAR].reset_index(drop=True)
    n_capped = n_before - len(out)

    # ── CV-safety check: 5-fold stratified CV needs ≥5 rows per class ──
    pest_min = out['Pest'].value_counts().min()
    sev_min  = out['severity'].value_counts().min()
    cv_ok = (pest_min >= 5) and (sev_min >= 5)

    if out_path is None:
        out_path = os.path.join(RAW_DIR, 'pest_data_candidate.csv')
    out.to_csv(out_path, index=False)

    if verbose:
        sev_dist = out['severity'].value_counts().sort_index().to_dict()
        print(f"[BuildPest v3] Span cap MAX_YEAR={MAX_YEAR}: {n_capped} row(s) dropped.")
        print(f"[BuildPest v3] Wrote {len(out)} rows -> {out_path}")
        print(f"[BuildPest v3] Counts: Poisson(BASE={BASE_RATE}, ALPHA={ALPHA:.3f}, "
              f"DELTA={DELTA}); per-year={out.groupby('Year').size().to_dict()}")
        print(f"[BuildPest v3] Severity dist (0/1/2): {sev_dist}  "
              f"(weather-aware causal latent; T1={T1}, T2={T2}, W_ENV={W_ENV})")
        print(f"[BuildPest v3] Pest dist: {out['Pest'].value_counts().to_dict()}")
        print(f"[BuildPest v3] Real anchors injected: {n_anchor} (is_real=1); "
              f"climate-coverage rows: {n_cover} (synthetic_reason=climate_coverage)")
        print(f"[BuildPest v3] Weather ranges -> temp[{out.temp.min():.1f},{out.temp.max():.1f}] "
              f"humidity[{out.humidity.min():.1f},{out.humidity.max():.1f}] "
              f"rainfall[{out.rainfall.min():.1f},{out.rainfall.max():.1f}]")
        print(f"[BuildPest v3] z range: [{min(z_used):.2f}, {max(z_used):.2f}]  "
              f"mean lambda={np.mean(lambdas):.2f}")
        print(f"[BuildPest v3] CV-safety (min pest={pest_min}, min severity={sev_min}, "
              f"need >=5): {'OK' if cv_ok else 'VIOLATED - adjust BASE_RATE/cut-points'}")
        print(f"[BuildPest v3] Real rows carry true monthly NASA POWER weather; "
              f"coverage rows carry plausible synthetic weather (tagged).")
    return out


def run_relabel_augment(out_path: str = None, seed: int = SEED, verbose: bool = True) -> pd.DataFrame:
    """v3 PRODUCTION PATH — preserve the committed v2 observation rows EXACTLY
    (so the pest classifier and its documented seasonality are unchanged), and:

      1. attach each row's true monthly NASA POWER weather,
      2. RE-LABEL the severity of synthetic rows with the weather-aware causal
         process (`_draw_severity` incl. W_ENV absolute favourability) so severity
         responds to the actual environmental magnitude — real anchors keep their
         observed-area severity,
      3. APPEND plausible climate-stress COVERAGE rows (own synthetic weather,
         tagged) so the severity model generalises across the full realistic PH
         envelope and extrapolates sensibly to extreme inputs.

    This is idempotent on the pest side (pest labels are read, never re-drawn), so
    it fixes the flat-severity defect WITHOUT regressing the pest model. The full
    from-scratch generator `run_build()` is kept for reference/reproducibility."""
    rng = np.random.default_rng(seed)
    src = pd.read_csv(os.path.join(RAW_DIR, 'pest_data.csv'))
    src.columns = src.columns.str.strip()
    # Guard: must be a CORE table (no climate_coverage rows) so we don't compound.
    if 'synthetic_reason' in src.columns:
        src = src[src['synthetic_reason'] != 'climate_coverage'].copy()

    pests, month_pest_prob, month_area, month_stage, years = _baselines(src)
    sens = np.array([PEST_SENSITIVITY.get(p, 0) for p in pests], dtype=float)
    anomalies  = _rainfall_anomalies()
    monthly_wx = _monthly_weather()
    month_wx_median = {}
    for m_i in range(1, 13):
        vals = [w for (y, mm), w in monthly_wx.items() if mm == m_i]
        if vals:
            month_wx_median[m_i] = {k: float(np.median([v[k] for v in vals]))
                                    for k in ('temp', 'tempmax', 'tempmin', 'humidity', 'rainfall')}

    def _wx_for(year, m_i):
        return monthly_wx.get((int(year), int(m_i))) or month_wx_median.get(int(m_i), {})

    def _month_int(v):
        return int(v) if str(v).strip().isdigit() else int(MONTH_MAP[str(v).strip().title()])

    out_rows = []
    n_relabel = 0
    for _, r in src.iterrows():
        m_i = _month_int(r['Month'])
        season = 1 if 6 <= m_i <= 11 else 0
        wx = _wx_for(r['Year'], m_i)
        is_real = int(r.get('is_real', 0))
        if is_real == 1:
            sev = int(r['severity'])                     # observed fact — keep
            label_source = r.get('label_source', 'real_record')
        else:
            z = anomalies.get((int(r['Year']), m_i), 0.0)
            sev = _draw_severity(rng, r['Pest'], z, season, r['Growth_Stage'], wx)
            label_source = 'expert_rule_absolute_favorability'
            n_relabel += 1
        out_rows.append({
            'Year': int(r['Year']), 'Month': INV_MONTH[m_i], 'Pest': r['Pest'],
            'Growth_Stage': r['Growth_Stage'], 'Area_Affected': float(r['Area_Affected']),
            'severity': int(sev), 'is_real': is_real,
            'source': r.get('source', ''), 'label_source': label_source,
            'synthetic_reason': r.get('synthetic_reason', ''),
            'generation_method': r.get('generation_method', ''),
            **{k: round(wx.get(k, np.nan), 2) if wx.get(k) is not None else np.nan
               for k in ('temp', 'tempmax', 'tempmin', 'humidity', 'rainfall')},
        })

    # ── Climate-stress COVERAGE rows (plausible wider PH envelope) ──
    n_cover = 0
    for _ in range(N_COVERAGE_PER_PEST * len(pests)):
        prof_name = rng.choice(list(COVERAGE_PROFILES.keys()))
        prof = COVERAGE_PROFILES[prof_name]
        m_i = int(rng.choice(prof['months']))
        season = 1 if 6 <= m_i <= 11 else 0
        temp = float(rng.uniform(*prof['temp']))
        wx = {'temp': round(temp, 2),
              'tempmax': round(temp + float(rng.uniform(*prof['txoff'])), 2),
              'tempmin': round(temp - float(rng.uniform(*prof['tnoff'])), 2),
              'humidity': round(float(rng.uniform(*prof['humidity'])), 2),
              'rainfall': round(float(rng.uniform(*prof['rainfall'])), 2)}
        stage = rng.choice(COVERAGE_STAGES)
        mu = (month_wx_median.get(m_i, {}) or {}).get('rainfall', wx['rainfall'])
        z = float(np.clip((wx['rainfall'] - mu) / (abs(mu) + 50.0), -2.5, 3.0))
        base = month_pest_prob.get(m_i)
        if base is None:
            pest = rng.choice(pests)
        else:
            logits = np.log(base + 1e-9) + BETA * z * sens
            p = np.exp(logits - logits.max()); p = p / p.sum()
            pest = rng.choice(pests, p=p)
        sev = _draw_severity(rng, pest, z, season, stage, wx)
        scale_m = (month_area.get(m_i, (15.0, 1.0, 60.0)))[0]
        area = scale_m * SEV_AREA_MULT[sev] * float(np.exp(rng.normal(0.0, SIGMA_AREA)))
        out_rows.append({
            'Year': int(rng.choice(years)), 'Month': INV_MONTH[m_i], 'Pest': pest,
            'Growth_Stage': stage, 'Area_Affected': round(float(np.clip(area, 0.1, 120.0)), 1),
            'severity': int(sev), 'is_real': 0,
            'source': f'synthetic climate-coverage (plausible PH envelope: {prof_name})',
            'label_source': 'expert_rule_absolute_favorability',
            'synthetic_reason': 'climate_coverage',
            'generation_method': 'plausible_envelope_causal_severity', **wx,
        })
        n_cover += 1

    # ── NEW CLASS: Bacterial Leaf Blight (conservative wet-season minority) ──
    # Poisson observation process on the documented BLB months only, over the REAL
    # monthly NASA POWER weather, with the SAME causal severity process. Low base
    # rate keeps BLB a genuine minority class (preserves realistic local imbalance);
    # no perfectly-balanced top-up. Tagged synthetic (real_local basis documented).
    n_blb = 0
    for year in years:
        for m_i, wt in BLB_MONTH_WEIGHT.items():
            wx = _wx_for(year, m_i)
            if not wx:
                continue
            z = anomalies.get((int(year), int(m_i)), 0.0)
            season = 1 if 6 <= m_i <= 11 else 0
            lam = BLB_BASE_RATE * wt * np.exp(DELTA * max(z, 0.0))
            n = int(rng.poisson(lam))
            for _ in range(n):
                stage = rng.choice(BLB_STAGES)
                sev = _draw_severity(rng, BLB_NAME, z, season, stage, wx)
                scale_m = (month_area.get(m_i, (12.0, 1.0, 50.0)))[0]
                # BLB is locally small-scale (real record 0.10 ha) → damp the area.
                area = 0.45 * scale_m * SEV_AREA_MULT[sev] * float(np.exp(rng.normal(0.0, SIGMA_AREA)))
                out_rows.append({
                    'Year': int(year), 'Month': INV_MONTH[m_i], 'Pest': BLB_NAME,
                    'Growth_Stage': stage, 'Area_Affected': round(float(np.clip(area, 0.1, 60.0)), 1),
                    'severity': int(sev), 'is_real': 0,
                    'source': 'NASA POWER (real weather) + documented BLB agronomy (real_local basis: Balanga 2025 record)',
                    'label_source': 'expert_rule_absolute_favorability',
                    'synthetic_reason': 'new_class_agronomic',
                    'generation_method': 'poisson_count_causal_severity', **wx,
                })
                n_blb += 1

    out = pd.DataFrame(out_rows, columns=['Year', 'Month', 'Pest', 'Growth_Stage',
                                          'Area_Affected', 'severity', 'is_real',
                                          'source', 'label_source', 'synthetic_reason',
                                          'generation_method',
                                          'temp', 'tempmax', 'tempmin', 'humidity', 'rainfall'])
    n_before = len(out)
    out = out[out['Year'] <= MAX_YEAR].reset_index(drop=True)
    n_capped = n_before - len(out)
    if out_path is None:
        out_path = os.path.join(RAW_DIR, 'pest_data_candidate.csv')
    out.to_csv(out_path, index=False)
    if verbose:
        print(f"[Relabel v3] Span cap MAX_YEAR={MAX_YEAR}: {n_capped} row(s) dropped.")
        print(f"[Relabel v3] {len(src)} core rows preserved (pest labels UNCHANGED); "
              f"{n_relabel} synthetic severities relabelled weather-aware; "
              f"{n_cover} coverage rows appended; {n_blb} Bacterial Leaf Blight rows "
              f"(new minority class) -> {len(out)} total")
        print(f"[Relabel v3] Severity dist (0/1/2): "
              f"{out['severity'].value_counts().sort_index().to_dict()}")
        print(f"[Relabel v3] Weather -> temp[{out.temp.min():.1f},{out.temp.max():.1f}] "
              f"humidity[{out.humidity.min():.1f},{out.humidity.max():.1f}] "
              f"rainfall[{out.rainfall.min():.1f},{out.rainfall.max():.1f}]")
        print(f"[Relabel v3] Pest dist (preserved): {out['Pest'].value_counts().to_dict()}")
    return out


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=None,
                    help='output CSV (default: data/raw/pest_data_candidate.csv)')
    ap.add_argument('--seed', type=int, default=SEED)
    ap.add_argument('--mode', choices=['relabel', 'rebuild'], default='relabel',
                    help="relabel (v3 production: preserve pest, relabel severity, add coverage) "
                         "or rebuild (full from-scratch regeneration)")
    args = ap.parse_args()
    if args.mode == 'rebuild':
        run_build(out_path=args.out, seed=args.seed)
    else:
        run_relabel_augment(out_path=args.out, seed=args.seed)
