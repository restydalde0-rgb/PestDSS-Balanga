"""
analytics.py
------------
Descriptive analytics and DEMONSTRATION-ONLY forecasting for the Pest DSS.

This module is intentionally SEPARATE from predict.py (the Decision Tree
classification pipeline). It performs:

  * Module 1 — Trends & Patterns: pure descriptive aggregation of the training
    dataset (historical trend, monthly pattern, seasonal pattern, pest
    frequency, month x pest heatmap).
  * Module 2 — Infection-rate / crisis-count prediction via Linear Regression
    (forecasts aggregate Area_Affected).
  * Module 4 — Future-outbreak-over-time via SARIMA (seasonal time-series
    forecast of aggregate Area_Affected).

DATA-DRIVEN DESIGN
------------------
Nothing here is hard-coded to a specific dataset, year range, or set of column
names. The processed dataset is read dynamically and its columns are mapped
through a flexible alias table, so the page automatically adapts when the
underlying weather/pest data is replaced (e.g. with official PAGASA records)
and the pipeline is re-run. Forecasts begin at the month immediately AFTER the
last historical observation (a mathematically correct chronological
continuation) and run through at least December 2028.

ACADEMIC DISCLOSURE — HYBRID DATASET
------------------------------------
The pest/outbreak series (Area_Affected) is drawn from a HYBRID dataset: a small
set of REAL ground-truth observations from the Balanga City Agriculture Office
(``Pest-and-Disease-Data_Balanga-City-Bataan.csv``) supplemented with SYNTHETIC
DATA AUGMENTATION that preserves realistic seasonal behaviour, pest-occurrence
patterns and agricultural trends. The augmentation deliberately addresses data
scarcity — only a handful of official records are currently digitised, which is
insufficient for meaningful trend analysis or forecasting — and is constructed so
that it does not contradict the real observations. Every forecast below is
therefore an ILLUSTRATIVE DEMONSTRATION of system capability on this hybrid
history — NOT a validated real-world forecast. No classification model is
modified or retrained here.
"""

import os
import warnings

import numpy as np
import pandas as pd

# This module is loaded under BOTH names — 'analytics' (app/routes.py, via the
# src/ sys.path entry) and 'src.analytics' (everywhere else); see the note in
# app/cache_invalidation.py. Accept either import context. paths holds only
# immutable strings and pure functions, so a duplicate module object here is
# harmless — unlike this module's own caches.
try:
    from src import paths
except ImportError:                      # loaded as a top-level module
    import paths

warnings.filterwarnings('ignore')  # silence SARIMA convergence chatter

BASE_DIR      = os.path.dirname(os.path.dirname(__file__))
PROCESSED_DIR = os.path.join(BASE_DIR, 'data', 'processed')
RAW_DIR       = os.path.join(BASE_DIR, 'data', 'raw')
FEATURES_CSV  = paths.rice_table()
# Real ground-truth pest records (Balanga City Agriculture Office) that anchor
# the hybrid dataset, and an auxiliary weather file used for humidity fallback.
REAL_RECORDS_CSV = os.path.join(RAW_DIR, 'Pest-and-Disease-Data_Balanga-City-Bataan.csv')
WEATHER_FILE_CSV = paths.WEATHER_FILE_CSV

MONTH_ABBR = ['', 'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
              'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

MONTH_NAME_TO_NUM = {
    'jan': 1, 'feb': 2, 'mar': 3, 'apr': 4, 'may': 5, 'jun': 6,
    'jul': 7, 'aug': 8, 'sep': 9, 'oct': 10, 'nov': 11, 'dec': 12,
}

SEV_MAP = {0: 'Low', 1: 'Moderate', 2: 'High'}

# Minimum calendar year the forecast must reach (professor's horizon of interest).
DEFAULT_MIN_END_YEAR = 2028
# Always project at least this many calendar years forward from the data end.
DEFAULT_HORIZON_YEARS = 5

# ── Forecast methodology constant ─────────────────────────────────────────────
# Every crop's Trend & Seasonal Pattern Projection now forecasts MONTHLY
# OBSERVATION FREQUENCY (records per month), never Area_Affected (hectares). A
# seasonal projection needs at least two full yearly cycles to be statistically
# meaningful, so a filter scope is considered sufficient only when its monthly
# series spans >= FORECAST_MIN_MONTHS months AND carries actual signal in
# >= FORECAST_MIN_ACTIVE of them. Below that the scope is broadened transparently
# (never padded with fabricated records).
FORECAST_MIN_MONTHS  = 24   # >= 2 seasonal cycles (SARIMA requirement)
FORECAST_MIN_ACTIVE  = 12   # >= 12 months must carry at least one real observation

# ── Exploratory forecast horizon ──────────────────────────────────────────────
# The EXPLORATORY (filter-driven, unapproved) projection is horizon-selectable and
# is a SEPARATE analysis from the administrator-approved forecast package: the
# approved package carries its own versioned horizon and is never copied into the
# exploratory section, and vice versa. The default is deliberately the shortest,
# operational horizon so a long research-demonstration view is only ever shown
# because the user explicitly asked for it.
EXPLORATORY_HORIZONS = (12, 24, 36, 60)
DEFAULT_EXPLORATORY_HORIZON = 12


def clean_exploratory_horizon(value) -> int:
    """Coerce a requested exploratory horizon to an allowed month count."""
    try:
        h = int(value)
    except (TypeError, ValueError):
        return DEFAULT_EXPLORATORY_HORIZON
    return h if h in EXPLORATORY_HORIZONS else DEFAULT_EXPLORATORY_HORIZON

MONTH_FULL = ['', 'January', 'February', 'March', 'April', 'May', 'June',
              'July', 'August', 'September', 'October', 'November', 'December']

SOURCE_NOTE = ('Hybrid dataset: real Balanga City pest records supplemented with '
               'synthetic data augmentation. Demonstration only — not a validated '
               'real-world forecast.')

# Flexible column-name resolution. Maps a CANONICAL name to the lower-cased
# aliases that may appear in a replacement dataset (e.g. PAGASA exports). This
# is what lets the analytics adapt without manual code edits.
_COL_ALIASES = {
    'Year':          ['year', 'yr', 'yyyy'],
    'Month':         ['month', 'mo', 'mon'],
    'Pest':          ['pest', 'pest_name', 'pestname', 'species', 'pest_type'],
    'Area_Affected': ['area_affected', 'areaaffected', 'area', 'area_ha',
                      'area_has', 'affected_area', 'areaffected', 'hectares'],
    'Growth_Stage':  ['growth_stage', 'growthstage', 'stage', 'crop_stage'],
    'temp':          ['temp', 'meantemp', 'mean_temp', 'tmean', 't_mean',
                      'temperature', 'avgtemp', 'avg_temp', 'tavg'],
    'tempmax':       ['tempmax', 'maxtemp', 'max_temp', 'tmax', 't_max'],
    'tempmin':       ['tempmin', 'mintemp', 'min_temp', 'tmin', 't_min'],
    'humidity':      ['humidity', 'rh', 'relative_humidity', 'humid', 'rhum'],
    'season':        ['season'],
    'severity':      ['severity', 'severity_level'],
    'rainfall':      ['rainfall', 'rain', 'precip', 'precipitation', 'rr'],
    'Crop':          ['crop', 'crop_type', 'commodity'],
    'Barangay':      ['barangay', 'brgy', 'village'],
}


def _norm_col(s) -> str:
    """Lower-case a column name and strip every non-alphanumeric character so
    that aliases match regardless of spaces, underscores or casing
    (e.g. 'Area  Affected', 'area_affected', 'MeanTemp' all collapse cleanly)."""
    return ''.join(ch for ch in str(s).lower() if ch.isalnum())


# ── Data loading (dataset-agnostic) ───────────────────────────────────────────

def _canonicalize(df: pd.DataFrame) -> pd.DataFrame:
    """Rename incoming columns to canonical names via a flexible alias map and
    repair anything the descriptive/forecast code depends on. Safe to call on
    the standard ``features.csv`` (it is already canonical) and on a replacement
    dataset whose columns are named differently."""
    df = df.copy()
    df.columns = [str(c).strip() for c in df.columns]
    # Match on a normalised form so spacing/underscore variants all resolve.
    norm_to_actual = {}
    for c in df.columns:
        norm_to_actual.setdefault(_norm_col(c), c)

    rename = {}
    for canon, aliases in _COL_ALIASES.items():
        if canon in df.columns:
            continue  # already canonical
        for alias in aliases:
            actual = norm_to_actual.get(_norm_col(alias))
            if actual is not None and actual not in rename:
                rename[actual] = canon
                break
    if rename:
        df = df.rename(columns=rename)

    # Month may arrive as a name ("January") or abbreviation — normalise to int.
    if 'Month' in df.columns and not pd.api.types.is_numeric_dtype(df['Month']):
        df['Month'] = (df['Month'].astype(str).str.strip().str[:3].str.lower()
                       .map(MONTH_NAME_TO_NUM))
    for col in ('Month', 'Year', 'Area_Affected'):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors='coerce')

    # Derive a wet/dry season flag if the dataset doesn't carry one
    # (Bataan wet season = Jun–Nov, matching feature_engineering.classify_season).
    if 'season' not in df.columns and 'Month' in df.columns:
        df['season'] = df['Month'].apply(lambda m: 1 if 6 <= m <= 11 else 0)

    return df


def load_features() -> pd.DataFrame:
    """Load the processed dataset (features.csv) and canonicalise its columns.

    Returns an empty frame if the file is missing or lacks the minimum columns
    needed for any analytics (Year, Month, Area_Affected)."""
    if not os.path.exists(FEATURES_CSV):
        return pd.DataFrame()
    df = _canonicalize(pd.read_csv(FEATURES_CSV))
    required = {'Year', 'Month', 'Area_Affected'}
    if not required.issubset(df.columns):
        return pd.DataFrame()
    df = df.dropna(subset=['Year', 'Month', 'Area_Affected'])
    if df.empty:
        return df
    df['Year']  = df['Year'].astype(int)
    df['Month'] = df['Month'].astype(int)
    return df


# ── Unified multi-crop descriptive records (for the interactive analytics UI) ──

CROP_TRAINING_CSV = {
    'Rice':     FEATURES_CSV,                                  # rice modelling table
    'Mango':    paths.crop_table('mango'),
    'Eggplant': paths.crop_table('eggplant'),
}

_crop_records_cache = None
_crop_provenance_cache = None


def crop_provenance() -> dict:
    """Per-crop real-vs-synthetic composition of the modelling/training tables, for
    the Analytics page's transparency disclosures (objective: number of real,
    synthetic and total observations per crop). Read straight from each crop's
    training CSV ``is_real`` column — pure description, no model is touched. Cached
    per process. Real observations are NEVER deleted or overwritten; synthetic rows
    are the rule-labelled augmentation tagged ``is_real=0``.

    Returns ``{crop: {n_real, n_synth, n_total, year_range}}`` plus a ``_combined``
    roll-up across all crops.
    """
    global _crop_provenance_cache
    if _crop_provenance_cache is not None:
        return _crop_provenance_cache

    out, tot_real, tot_synth = {}, 0, 0
    for crop, path in CROP_TRAINING_CSV.items():
        if not os.path.exists(path):
            continue
        df = _canonicalize(pd.read_csv(path))
        n_total = int(len(df))
        n_real = int(df['is_real'].sum()) if 'is_real' in df.columns else 0
        n_synth = max(n_total - n_real, 0)
        years = (sorted(int(y) for y in df['Year'].dropna().unique())
                 if 'Year' in df.columns else [])
        out[crop] = {
            'n_real':     n_real,
            'n_synth':    n_synth,
            'n_total':    n_total,
            'year_range': (f"{years[0]}–{years[-1]}" if len(years) > 1
                           else (str(years[0]) if years else '')),
        }
        tot_real += n_real
        tot_synth += n_synth
    out['_combined'] = {'n_real': tot_real, 'n_synth': tot_synth,
                        'n_total': tot_real + tot_synth}
    _crop_provenance_cache = out
    return out


def build_crop_records() -> list:
    """Return a flat, JSON-serialisable list of DESCRIPTIVE pest-observation rows
    across all three crops (Rice from ``features.csv``; Mango/Eggplant from their
    training tables), for the page's client-side interactive filtering.

    This is pure descriptive aggregation of the EXISTING hybrid datasets — no model
    is loaded, trained or modified, and no new data is invented. Each row carries
    only the fields the charts/insights need. Cached per-process so the CSVs are
    parsed once (performance requirement), not on every request.

    Note the crops cover different year ranges (as of 2026-09: Rice 2014–2026;
    Mango/Eggplant 2014–2024) — surfaced honestly in the UI rather than silently
    aligned. The UI does NOT copy those figures: ``crop_provenance()`` below
    returns each crop's real ``year_range`` and every page that states the
    coverage reads it from there, so only this comment can go stale.
    """
    global _crop_records_cache
    if _crop_records_cache is not None:
        return _crop_records_cache

    records = []
    for crop, path in CROP_TRAINING_CSV.items():
        if not os.path.exists(path):
            continue
        df = _canonicalize(pd.read_csv(path))
        needed = {'Year', 'Month', 'Area_Affected'}
        if not needed.issubset(df.columns):
            continue
        df = df.dropna(subset=['Year', 'Month'])
        for _, r in df.iterrows():
            try:
                month = int(r['Month'])
            except (TypeError, ValueError):
                continue
            sev = r.get('severity')
            sev = int(sev) if pd.notna(sev) else None
            records.append({
                'crop':           crop,
                'year':           int(r['Year']),
                'month':          month,
                'pest':           str(r['Pest']) if pd.notna(r.get('Pest')) else '—',
                'season':         'Wet' if 6 <= month <= 11 else 'Dry',
                'severity':       sev,
                'severity_label': SEV_MAP.get(sev, '—') if sev is not None else '—',
                'area':           round(float(r['Area_Affected']), 2)
                                  if pd.notna(r.get('Area_Affected')) else 0.0,
                'temp':           round(float(r['temp']), 1) if pd.notna(r.get('temp')) else None,
                'tempmax':        round(float(r['tempmax']), 1) if pd.notna(r.get('tempmax')) else None,
                'tempmin':        round(float(r['tempmin']), 1) if pd.notna(r.get('tempmin')) else None,
                'humidity':       round(float(r['humidity']), 1) if pd.notna(r.get('humidity')) else None,
                'rainfall':       round(float(r['rainfall']), 1) if pd.notna(r.get('rainfall')) else None,
                'growth_stage':   str(r['Growth_Stage']) if pd.notna(r.get('Growth_Stage')) else '—',
                # Provenance flag (1 = real field-confirmed anchor, 0 = generated
                # observation). Present in all three training CSVs; carried here
                # so the forecasting module can build a real-anchors-only series
                # without re-parsing the datasets. Purely additive — every
                # existing consumer of these rows reads by key.
                'is_real':        int(r['is_real']) if pd.notna(r.get('is_real')) else 0,
            })
    _crop_records_cache = records
    return records


# ── Hybrid dataset: real ground-truth records + provenance ────────────────────

def load_real_records() -> pd.DataFrame:
    """Load the REAL ground-truth pest observations (Balanga City Agriculture
    Office) that anchor the hybrid dataset.

    These are genuine field records but currently too few for trend analysis on
    their own, which is exactly why synthetic augmentation is layered on top (see
    the module docstring). The reader is tolerant of the messy real-world header
    layout (a UTF-8 BOM, the double-spaced ``Area  Affected`` column, a ``Growth
    stage`` column and month NAMES) via :func:`_canonicalize`. Returns an empty
    frame if the file is absent or unreadable."""
    if not os.path.exists(REAL_RECORDS_CSV):
        return pd.DataFrame()
    try:
        df = pd.read_csv(REAL_RECORDS_CSV, encoding='utf-8-sig')
    except Exception:
        return pd.DataFrame()
    # Collapse irregular internal whitespace in headers before canonicalising.
    df.columns = [' '.join(str(c).split()) for c in df.columns]
    df = _canonicalize(df)
    keep = [c for c in ['Year', 'Month', 'Barangay', 'Crop', 'Pest',
                        'Growth_Stage', 'Area_Affected'] if c in df.columns]
    if not keep:
        return pd.DataFrame()
    df = df[keep].copy()
    if 'Year' in df.columns:
        df['Year'] = pd.to_numeric(df['Year'], errors='coerce')
        df = df.dropna(subset=['Year'])
    return df


def dataset_provenance() -> dict:
    """Describe the HYBRID composition of the analytics dataset for the page's
    data-provenance panel and disclosures: the real ground-truth records that
    anchor it plus the synthetic augmentation layered on top to overcome data
    scarcity. Pure description — no model is touched."""
    real  = load_real_records()
    feats = load_features()

    real_rows = []
    for _, r in real.iterrows():
        yr = int(r['Year']) if pd.notna(r.get('Year')) else None
        mo = r.get('Month')
        real_rows.append({
            'year':     yr,
            'month':    MONTH_ABBR[int(mo)] if pd.notna(mo) and 1 <= int(mo) <= 12 else '—',
            'barangay': str(r['Barangay']) if pd.notna(r.get('Barangay')) else '—',
            'crop':     str(r['Crop']) if pd.notna(r.get('Crop')) else '—',
            'pest':     str(r['Pest']) if pd.notna(r.get('Pest')) else '—',
            'area':     round(float(r['Area_Affected']), 2) if pd.notna(r.get('Area_Affected')) else None,
        })
    real_rows.sort(key=lambda d: (d['year'] or 0, d['month']))

    real_years  = sorted({rr['year'] for rr in real_rows if rr['year']})
    synth_years = sorted(int(y) for y in feats['Year'].unique()) if not feats.empty else []

    # ── Canonical composition of the MODELLING/ANALYTICS table (single source of
    # truth, matching the EDA, About page and PROJECT_STATUS). The 6-row real file
    # above is the *source* of anchors; only the rows that fit the rice schema and
    # modelled years were actually injected into the table (tagged is_real=1). We
    # report the table's own split here so the page does not double-count those
    # anchors (previously 6 + 268 = 274; the 268 already contains the anchors).
    n_table_total  = int(len(feats))
    n_real_anchors = int(feats['is_real'].sum()) if ('is_real' in feats.columns and not feats.empty) else 0
    n_synth_rows   = max(n_table_total - n_real_anchors, 0)
    # Year range of the injected anchors only (distinct from the 6-record source
    # file's range), so any count paired with this range stays self-consistent.
    if n_real_anchors and 'is_real' in feats.columns and 'Year' in feats.columns:
        ay = sorted(int(y) for y in feats.loc[feats['is_real'] == 1, 'Year'].dropna().unique())
        anchor_year_range = (f"{ay[0]}–{ay[-1]}" if len(ay) > 1 else (str(ay[0]) if ay else ''))
    else:
        anchor_year_range = ''

    return {
        'has_real':         len(real_rows) > 0,
        'n_real':           len(real_rows),
        'real_records':     real_rows,
        'real_year_min':    real_years[0]  if real_years else None,
        'real_year_max':    real_years[-1] if real_years else None,
        'real_year_range':  (f"{real_years[0]}–{real_years[-1]}"
                             if len(real_years) > 1 else
                             (str(real_years[0]) if real_years else '')),
        'real_pests':       sorted({rr['pest'] for rr in real_rows
                                    if rr['pest'] and rr['pest'] != '—'}),
        # Canonical modelling-table composition (no double-counting):
        'n_table_total':    n_table_total,
        'n_real_anchors':   n_real_anchors,
        'n_synth_rows':     n_synth_rows,
        'anchor_year_range': anchor_year_range,
        'n_synth':          int(len(feats)),
        'synth_year_range': f"{synth_years[0]}–{synth_years[-1]}" if synth_years else '',
        'augmentation_note': (
            'This dashboard utilizes available historical pest records '
            'supplemented with synthetic data augmentation to address data '
            'scarcity and support descriptive analytics and forecasting.'),
        'source': SOURCE_NOTE,
    }


# ── Humidity resolution (documented fallback chain for PAGASA-readiness) ───────

def monthly_humidity_fallback(month: int) -> float:
    """Philippine-climatology relative-humidity (%) fallback for a calendar month.

    Wet-season months (Jun–Nov) are markedly more humid than dry-season months in
    Bataan. Used ONLY when neither the processed dataset nor an auxiliary weather
    file supplies humidity, so the analytics pipeline never breaks on missing
    humidity. This is a documented fallback, not a primary source."""
    wet = {6: 86.0, 7: 88.0, 8: 89.0, 9: 87.0, 10: 84.0, 11: 80.0}
    dry = {12: 75.0, 1: 73.0, 2: 71.0, 3: 71.0, 4: 73.0, 5: 79.0}
    return float(wet.get(month, dry.get(month, 78.0)))


_weather_hum_cache = None


def _weather_file_humidity() -> dict:
    """Month → mean relative-humidity (%) read from the auxiliary Weather Data
    file when present (cached). Supports the documented humidity-source priority;
    silently returns an empty mapping if the file is absent or has no humidity."""
    global _weather_hum_cache
    if _weather_hum_cache is not None:
        return _weather_hum_cache
    out = {}
    if os.path.exists(WEATHER_FILE_CSV):
        try:
            w = pd.read_csv(WEATHER_FILE_CSV)
            w.columns = [str(c).strip() for c in w.columns]
            dt_col = next((c for c in w.columns if c.lower() == 'datetime'), None)
            h_col  = next((c for c in w.columns
                           if c.lower() in ('humidity', 'rh', 'relative_humidity')), None)
            if dt_col and h_col:
                w[dt_col] = pd.to_datetime(w[dt_col], errors='coerce')
                w = w.dropna(subset=[dt_col])
                w['_m'] = w[dt_col].dt.month
                out = {int(m): round(float(v), 1)
                       for m, v in w.groupby('_m')[h_col].mean().items()}
        except Exception:
            out = {}
    _weather_hum_cache = out
    return out


def resolve_monthly_humidity(month: int, sub: pd.DataFrame = None) -> tuple:
    """Resolve a month's humidity (%) using a documented PRIORITY so the system
    adapts cleanly to PAGASA / external weather data without code edits:

      1. the processed dataset (``features.csv``, which already merges the
         project's weather records — PAGASA-ready);
      2. the auxiliary Weather Data file's monthly mean;
      3. a Philippine-climatology fallback (so humidity is never missing).

    Returns ``(value, source_label)``."""
    if sub is not None and 'humidity' in sub.columns and sub['humidity'].notna().any():
        return float(sub['humidity'].mean()), 'processed dataset'
    wf = _weather_file_humidity().get(month)
    if wf is not None:
        return float(wf), 'weather data file'
    return monthly_humidity_fallback(month), 'climatology fallback'


def _monthly_series(df: pd.DataFrame) -> pd.Series:
    """Chronological monthly total Area_Affected, indexed by month-start date."""
    g = (df.groupby(['Year', 'Month'])['Area_Affected'].sum()
           .reset_index().sort_values(['Year', 'Month']))
    idx = pd.to_datetime(
        g['Year'].astype(int).astype(str) + '-' +
        g['Month'].astype(int).astype(str).str.zfill(2) + '-01'
    )
    s = pd.Series(g['Area_Affected'].values, index=idx).sort_index()
    # Observed months can be non-contiguous (some months carry no records), so
    # the raw index has no regular frequency. Resample to a continuous month-start
    # grid — empty months become an honest zero (no recorded area) — which also
    # stamps a proper 'MS' freq for the seasonal (SARIMA) forecast downstream.
    s = s.resample('MS').sum()
    return s


def _monthly_counts(df: pd.DataFrame) -> pd.Series:
    """Chronological number of outbreak records per month (a 'pest-crisis count'
    proxy), aligned to the same index as ``_monthly_series``."""
    g = (df.groupby(['Year', 'Month']).size()
           .reset_index(name='cnt').sort_values(['Year', 'Month']))
    idx = pd.to_datetime(
        g['Year'].astype(int).astype(str) + '-' +
        g['Month'].astype(int).astype(str).str.zfill(2) + '-01'
    )
    s = pd.Series(g['cnt'].values, index=idx).sort_index()
    # Same continuous month-start grid as ``_monthly_series`` so the two series
    # stay positionally aligned; an empty month is an honest zero-count.
    return s.resample('MS').sum()


def _forecast_window(s: pd.Series,
                     min_end_year: int = DEFAULT_MIN_END_YEAR,
                     horizon_years: int = DEFAULT_HORIZON_YEARS,
                     horizon_months: int = None) -> pd.DatetimeIndex:
    """Future month-start dates beginning the month AFTER the last historical
    observation.

    Two modes:

    * ``horizon_months`` given → exactly that many months from the first forecast
      month. This is what the horizon-selectable EXPLORATORY projection uses, so a
      selected horizon of N months always yields exactly N projected points.
    * otherwise (calendar mode) → run through December of ``end_year``, where::

        end_year = max(min_end_year, first_forecast_year + horizon_years - 1)

    Worked example, for the data bundled as of 2026-09 (Rice runs to Dec 2026):
    calendar mode yields Jan 2027 → Dec 2031 (60 months), since
    ``end_year = max(2028, 2027 + 5 - 1) = 2031``. A continuous, mathematically
    correct chronological continuation with no gap. The dates move with the
    data — they are computed from ``s``, never hardcoded — so this example is
    an illustration of the arithmetic, not a promise about any particular
    year."""
    last = s.index[-1]
    start = last + pd.offsets.MonthBegin(1)
    if horizon_months:
        return pd.date_range(start=start, periods=int(horizon_months), freq='MS')
    end_year = max(int(min_end_year), int(start.year) + int(horizon_years) - 1)
    end = pd.Timestamp(year=end_year, month=12, day=1)
    return pd.date_range(start=start, end=end, freq='MS')


def _annual_rollup(fc_series: pd.Series) -> list:
    """Per-calendar-year roll-up of a monthly forecast series."""
    annual = []
    for yr, grp in fc_series.groupby(fc_series.index.year):
        peak_pos = int(np.argmax(grp.values))
        annual.append({
            'year':       int(yr),
            'total':      round(float(grp.sum()), 1),
            'mean':       round(float(grp.mean()), 1),
            'peak_month': MONTH_ABBR[grp.index[peak_pos].month],
            'peak_val':   round(float(grp.iloc[peak_pos]), 1),
        })
    return annual


# ── Module 1: Trends & Patterns (descriptive) ─────────────────────────────────

def historical_trend(df: pd.DataFrame) -> dict:
    s = _monthly_series(df)
    counts = _monthly_counts(df)
    ma = s.rolling(window=3, min_periods=3).mean()  # trailing 3-month average
    peak_pos = int(np.argmax(s.values))
    peak_dt = s.index[peak_pos]
    return {
        'labels':     [f"{MONTH_ABBR[d.month]} {d.year}" for d in s.index],
        'values':     [round(float(v), 1) for v in s.values],
        'counts':     [int(v) for v in counts.values],
        'ma_values':  [round(float(v), 1) if pd.notna(v) else None for v in ma.values],
        'ma_window':  3,
        'peak_value': round(float(s.max()), 1),
        'peak_index': peak_pos,
        'peak_label': f"{MONTH_ABBR[peak_dt.month]} {peak_dt.year}",
        'mean_value': round(float(s.mean()), 1),
        'source': SOURCE_NOTE,
    }


def monthly_pattern(df: pd.DataFrame) -> dict:
    m = df.groupby('Month')['Area_Affected'].mean().reindex(range(1, 13))
    vals = [round(float(v), 1) if pd.notna(v) else 0 for v in m]
    present = [v for v in vals if v > 0]
    hi = int(np.argmax(vals)) if any(vals) else 0
    lo = int(min(range(12), key=lambda i: vals[i] if vals[i] > 0 else float('inf'))) \
        if present else 0
    return {
        'labels':       [MONTH_ABBR[i] for i in range(1, 13)],
        'values':       vals,
        'high_index':   hi,
        'low_index':    lo,
        'high_month':   MONTH_ABBR[hi + 1],
        'low_month':    MONTH_ABBR[lo + 1],
        'source': SOURCE_NOTE,
    }


def seasonal_pattern(df: pd.DataFrame) -> dict:
    wet = df[df['season'] == 1]['Area_Affected']   # Jun–Nov
    dry = df[df['season'] == 0]['Area_Affected']    # Dec–May
    total = float(df['Area_Affected'].sum()) or 1.0
    wet_sum, dry_sum = float(wet.sum()), float(dry.sum())

    # Per-pest wet/dry mean area — supports a grouped-bar seasonal comparison
    # (each pest gets a Wet bar and a Dry bar side by side).
    pests = sorted(df['Pest'].unique().tolist()) if 'Pest' in df.columns else []
    wet_by_pest, dry_by_pest = [], []
    for p in pests:
        w = df[(df['season'] == 1) & (df['Pest'] == p)]['Area_Affected']
        d = df[(df['season'] == 0) & (df['Pest'] == p)]['Area_Affected']
        wet_by_pest.append(round(float(w.mean()), 1) if len(w) else 0)
        dry_by_pest.append(round(float(d.mean()), 1) if len(d) else 0)

    return {
        'labels':       ['Wet (Jun–Nov)', 'Dry (Dec–May)'],
        'avg_area':     [round(float(wet.mean()), 1) if len(wet) else 0,
                         round(float(dry.mean()), 1) if len(dry) else 0],
        'records':      [int(wet.count()), int(dry.count())],
        'wet_share':    round(100 * wet_sum / total, 1),
        'dry_share':    round(100 * dry_sum / total, 1),
        'wet_total':    round(wet_sum, 1),
        'dry_total':    round(dry_sum, 1),
        'pests':        pests,
        'wet_avg':      wet_by_pest,
        'dry_avg':      dry_by_pest,
        'source': SOURCE_NOTE,
    }


def pest_frequency(df: pd.DataFrame) -> dict:
    years = sorted(int(y) for y in df['Year'].unique())
    pests = sorted(df['Pest'].unique().tolist()) if 'Pest' in df.columns else []
    grand = int(len(df)) or 1
    totals = {p: int((df['Pest'] == p).sum()) for p in pests}
    return {
        'years':  years,
        'series': [
            {'pest': p,
             'counts': [int(((df['Year'] == y) & (df['Pest'] == p)).sum())
                        for y in years]}
            for p in pests
        ],
        'totals': totals,
        'shares': {p: round(100 * totals[p] / grand, 1) for p in pests},
        'grand_total': grand,
        'source': SOURCE_NOTE,
    }


def month_pest_heatmap(df: pd.DataFrame) -> dict:
    if 'Pest' not in df.columns:
        return {'months': [MONTH_ABBR[i] for i in range(1, 13)], 'rows': [],
                'col_totals': [0] * 12, 'grand_total': 0, 'max': 0,
                'source': SOURCE_NOTE}
    pivot = (df.pivot_table(index='Pest', columns='Month',
                            values='Area_Affected', aggfunc='sum', fill_value=0)
               .reindex(columns=range(1, 13), fill_value=0))
    hm_max = float(pivot.values.max()) if pivot.size else 0.0
    return {
        'months': [MONTH_ABBR[i] for i in range(1, 13)],
        'rows':   [{'pest': p,
                    'cells': [round(float(v), 1) for v in pivot.loc[p]],
                    'total': round(float(pivot.loc[p].sum()), 1)}
                   for p in pivot.index],
        'col_totals':  [round(float(pivot[c].sum()), 1) for c in range(1, 13)],
        'grand_total': round(float(pivot.values.sum()), 1),
        'max':    round(hm_max, 1),
        'source': SOURCE_NOTE,
    }


# ── Module 2: Linear Regression forecast of Area_Affected ─────────────────────

def linear_regression_forecast(s: pd.Series, fut: pd.DatetimeIndex) -> dict:
    """
    Forecast aggregate monthly Area_Affected with ordinary least-squares linear
    regression on a time index plus calendar-month seasonal terms.

    Transparent, assumption-light, no new dependency (scikit-learn already used
    by the Decision Tree). Demonstration only.

    The forecast is a CHRONOLOGICAL CONTINUATION: the trend index and the
    calendar both pick up at the month right after the last training point, so
    the displayed dates (``fut``) and the model's extrapolation are aligned —
    no artificial gap, no re-dating.
    """
    from sklearn.linear_model import LinearRegression

    n = len(s)
    # The design matrix below is an intercept + a trend column + 11 month
    # dummies = 13 free parameters. At n = 12 that system is UNDERDETERMINED:
    # lstsq interpolates every point exactly, ss_res collapses to ~0 and the
    # r2_insample reported to the page renders as 1.0 — a saturated fit
    # displayed as a perfect model. _build_executive_summary also prefers this
    # module's peak_label/peak_value over SARIMA's, so the page's headline peak
    # month would be read off that fit.
    #
    # The threshold is therefore the SHARED one, not a parameter count: two full
    # seasonal cycles, the same bar sarima_forecast and _scope_sufficient already
    # apply. It is comfortably above 13, so a saturated fit can never occur.
    if n < FORECAST_MIN_MONTHS:
        return {'available': False,
                'reason': (f'Only {n} monthly period(s) of history are available. '
                           f'A trend-plus-seasonal projection needs at least '
                           f'{FORECAST_MIN_MONTHS} (two full seasonal cycles) to be '
                           f'statistically meaningful. No synthetic observations '
                           f'were generated to fill the gap.'),
                'source': SOURCE_NOTE}

    months = np.array([d.month for d in s.index])
    t = np.arange(n)
    # design matrix: linear trend + 11 month dummies (drop Jan as baseline)
    dummies = np.zeros((n, 11))
    for i, mo in enumerate(months):
        if mo >= 2:
            dummies[i, mo - 2] = 1
    X = np.column_stack([t, dummies])
    y = s.values.astype(float)

    model = LinearRegression().fit(X, y)
    fitted = model.predict(X)

    periods = len(fut)
    ft = np.arange(n, n + periods)
    fdum = np.zeros((periods, 11))
    for i, d in enumerate(fut):
        if d.month >= 2:
            fdum[i, d.month - 2] = 1
    Xf = np.column_stack([ft, fdum])
    fcast = np.maximum(model.predict(Xf), 0.0)

    ss_res = float(np.sum((y - fitted) ** 2))
    ss_tot = float(np.sum((y - y.mean()) ** 2)) or 1.0
    r2 = 1 - ss_res / ss_tot

    fc_series = pd.Series(fcast, index=fut)
    annual = _annual_rollup(fc_series)
    peak_pos = int(np.argmax(fcast)) if periods else 0

    b0 = float(model.intercept_)
    b1 = float(model.coef_[0])

    return {
        'available':     True,
        'method':        'Linear Regression using trend and seasonal components.',
        'hist_labels':   [f"{MONTH_ABBR[d.month]} {d.year}" for d in s.index],
        'hist_values':   [round(float(v), 1) for v in y],
        'fitted_values': [round(float(v), 1) for v in fitted],
        'fcast_labels':  [f"{MONTH_ABBR[d.month]} {d.year}" for d in fut],
        'fcast_values':  [round(float(v), 1) for v in fcast],
        'fcast_annual':  annual,
        'peak_label':    f"{MONTH_ABBR[fut[peak_pos].month]} {fut[peak_pos].year}" if periods else '',
        'peak_value':    round(float(fcast[peak_pos]), 1) if periods else 0,
        'trend_per_month': round(b1, 2),
        'intercept':     round(b0, 1),
        'equation':      f"Frequency(t) = {b0:.1f} + {b1:.2f}·t + seasonal(month)",
        'r2_insample':   round(float(r2), 3),
        'periods':       periods,
        'source': SOURCE_NOTE,
    }


# ── Module 4: SARIMA seasonal forecast ────────────────────────────────────────

def sarima_forecast(s: pd.Series, fut: pd.DatetimeIndex) -> dict:
    """
    Seasonal ARIMA forecast of aggregate monthly Area_Affected.

    SARIMAX(1,1,0)(1,1,0)[12] — a first-difference + seasonal-difference
    autoregressive specification. A purely autoregressive seasonal model is used
    deliberately: on a short (~60-point) series the moving-average variants
    (q/Q = 1) fail to converge under non-enforced invertibility and produce a
    degenerate forecast variance (confidence bounds exploding to astronomically
    large values). The AR specification converges cleanly, has a far lower AIC,
    and yields realistic confidence intervals — no result is clipped or
    falsified; only the model order was changed to a stable one.

    The forecast is a chronological continuation beginning the month after the
    last observation (``fut``); no dates are re-anchored.
    """
    if len(s) < 24:
        return {'available': False, 'source': SOURCE_NOTE}

    # statsmodels is the only import on the /analytics path that can fail at
    # IMPORT time rather than at fit time, and it is needed by this one panel
    # alone. It used to be imported above the length guard and outside any
    # try/except, so an unimportable statsmodels propagated out of build_all
    # (app/routes.py:1425) and _build_executive_summary (app/routes.py:1329) —
    # neither of which is wrapped — and returned 500 for the ENTIRE page. That
    # took down the approved, backtested forecast comparison and its MASE
    # figures, which are read from the database and never touch statsmodels.
    #
    # Caught broadly rather than as ImportError alone: a binary extension that
    # cannot be loaded (missing wheel for the deploy environment, ABI mismatch,
    # absent system library, a Windows binary-reputation block) surfaces as
    # ImportError, but a missing shared object can surface as OSError.
    try:
        from statsmodels.tsa.statespace.sarimax import SARIMAX
    except Exception as e:                                    # noqa: BLE001
        return {'available': False,
                'reason': ('The seasonal projection engine is not available on '
                           'this server, so this panel cannot be produced. '
                           'Every other section of this page is unaffected, '
                           'including the approved, backtested forecast.'),
                'error': f'{type(e).__name__}: {e}',
                'source': SOURCE_NOTE}

    periods = len(fut)
    try:
        model = SARIMAX(s, order=(1, 1, 0), seasonal_order=(1, 1, 0, 12),
                        enforce_stationarity=False, enforce_invertibility=False)
        res = model.fit(disp=False)
        fc = res.get_forecast(steps=periods)
        mean = fc.predicted_mean
        ci = fc.conf_int(alpha=0.05)
    except Exception as e:
        return {'available': False, 'error': str(e), 'source': SOURCE_NOTE}

    lower = ci.iloc[:, 0].clip(lower=0)
    upper = ci.iloc[:, 1].clip(lower=0)
    fc_series = pd.Series(np.maximum(mean.values, 0.0), index=fut)
    annual = _annual_rollup(fc_series)
    peak_pos = int(np.argmax(fc_series.values)) if periods else 0

    return {
        'available':    True,
        'hist_labels':  [f"{MONTH_ABBR[d.month]} {d.year}" for d in s.index],
        'hist_values':  [round(float(v), 1) for v in s.values],
        'fcast_labels': [f"{MONTH_ABBR[d.month]} {d.year}" for d in fut],
        'fcast_values': [round(float(max(v, 0)), 1) for v in mean.values],
        'lower':        [round(float(v), 1) for v in lower.values],
        'upper':        [round(float(v), 1) for v in upper.values],
        'fcast_annual': annual,
        'peak_label':   f"{MONTH_ABBR[fut[peak_pos].month]} {fut[peak_pos].year}" if periods else '',
        'peak_value':   round(float(fc_series.iloc[peak_pos]), 1) if periods else 0,
        'order':        '(1,1,0)(1,1,0)[12]',
        'aic':          round(float(res.aic), 1),
        'periods':      periods,
        'source': SOURCE_NOTE,
    }


# ── Aggregator ────────────────────────────────────────────────────────────────

def build_all(min_end_year: int = DEFAULT_MIN_END_YEAR) -> dict:
    df = load_features()
    if df.empty:
        return {'available': False}

    df = df.copy()
    if 'severity' in df.columns:
        df['severity_label'] = df['severity'].map(SEV_MAP)
    years = sorted(int(y) for y in df['Year'].unique())
    total_area = float(df['Area_Affected'].sum())
    # Area_Affected is OPTIONAL (app.dataset_validation.OPTIONAL_NUMERIC) and
    # 0 is a valid value (its bound is 0..None), so an imported dataset can
    # legitimately carry a column of zeros. Every month then sums to 0.0 and
    # idxmax() returns the FIRST index — announcing January as the busiest month
    # on the strength of nothing at all. There is no peak to report when the
    # measure is empty, so say so rather than pick a month.
    #
    # An all-BLANK column does not reach here: load_features() drops rows on a
    # NaN Area_Affected, so the frame is empty and build_all has already
    # returned {'available': False}. All-zero is the case that gets this far.
    monthly_area = df.groupby('Month')['Area_Affected'].sum()
    peak_month_idx = (int(monthly_area.idxmax())
                      if len(monthly_area) and float(monthly_area.max()) > 0
                      else None)

    s   = _monthly_series(df)
    fut = _forecast_window(s, min_end_year=min_end_year)

    cards = {
        'total_records': int(len(df)),
        'total_area':    round(total_area, 1),
        'n_pests':       int(df['Pest'].nunique()) if 'Pest' in df.columns else 0,
        'n_years':       len(years),
        'year_range':    f"{years[0]}–{years[-1]}" if years else '',
        'dominant_pest': df['Pest'].value_counts().idxmax() if 'Pest' in df.columns else '—',
        'peak_month':    (MONTH_ABBR[peak_month_idx]
                          if peak_month_idx is not None else None),
    }

    meta = {
        'n_obs':             int(len(s)),
        'year_range':        cards['year_range'],
        'n_seasonal_cycles': round(len(s) / 12.0, 1),
        'hist_start':        f"{MONTH_ABBR[s.index[0].month]} {s.index[0].year}",
        'hist_end':          f"{MONTH_ABBR[s.index[-1].month]} {s.index[-1].year}",
        'fcast_start':       f"{MONTH_ABBR[fut[0].month]} {fut[0].year}",
        'fcast_end':         f"{MONTH_ABBR[fut[-1].month]} {fut[-1].year}",
        'fcast_start_year':  int(fut[0].year),
        'fcast_end_year':    int(fut[-1].year),
        'fcast_months':      int(len(fut)),
        # Years to spotlight on summary cards (professor's interest: 2026–2028).
        'highlight_years':   [y for y in range(2026, 2029) if fut[0].year <= y <= fut[-1].year],
    }

    return {
        'available':       True,
        'cards':           cards,
        'meta':            meta,
        'provenance':      dataset_provenance(),
        'historical':      historical_trend(df),
        'monthly':         monthly_pattern(df),
        'seasonal':        seasonal_pattern(df),
        'frequency':       pest_frequency(df),
        'heatmap':         month_pest_heatmap(df),
        'lr_forecast':     linear_regression_forecast(s, fut),
        'sarima_forecast': sarima_forecast(s, fut),
        'source': SOURCE_NOTE,
    }


def _count_series(records: list) -> pd.Series:
    """Contiguous monthly OBSERVATION-FREQUENCY series (records per month) for a
    set of crop_records rows. The index runs unbroken from the first to the last
    observed month; months with no record are filled with a TRUE zero (0 is the
    honest observed count for an empty month — not a fabricated value). This is
    the single forecasting target for every crop, replacing Area_Affected."""
    if not records:
        return pd.Series(dtype=float)
    df = pd.DataFrame(records)
    g = (df.groupby(['year', 'month']).size()
           .reset_index(name='cnt').sort_values(['year', 'month']))
    idx = pd.to_datetime(
        g['year'].astype(int).astype(str) + '-' +
        g['month'].astype(int).astype(str).str.zfill(2) + '-01')
    s = pd.Series(g['cnt'].values, index=idx).sort_index()
    full = pd.date_range(s.index.min(), s.index.max(), freq='MS')
    s = s.reindex(full, fill_value=0).astype(float)
    s.index.freq = 'MS'
    return s


def _scope_sufficient(s: pd.Series) -> bool:
    """A monthly series is forecastable when it spans enough months AND carries
    real signal in enough of them (see FORECAST_MIN_MONTHS / FORECAST_MIN_ACTIVE)."""
    return len(s) >= FORECAST_MIN_MONTHS and int((s > 0).sum()) >= FORECAST_MIN_ACTIVE


def build_forecast_modules(crop: str, pest: str = 'All', month='All', year='All',
                           barangay: str = 'All',
                           min_end_year: int = DEFAULT_MIN_END_YEAR,
                           confirm_broaden: bool = False,
                           horizon_months: int = None) -> dict:
    """Per-crop Linear-Regression + SARIMA modules on MONTHLY OBSERVATION FREQUENCY
    (records per month), REUSING the existing statistical functions unchanged (no
    retraining, no new model, no Area_Affected). Every crop uses the same metric,
    so the methodology is unified and comparable.

    Hierarchical, fully transparent fallback (no runtime synthetic data is ever
    generated): the projection is built at the most specific *applicable* filter
    scope that still has enough real observations, broadening only when a scope is
    too thin. Of the page filters, only Crop and Pest can validly subset a monthly
    TIME SERIES; Month, Year and Barangay cannot (a single calendar month/year is
    not a multi-cycle monthly series, and the historical records are not geo-tagged
    at barangay level), so they are reported as not-applicable rather than silently
    ignored. Fallback ladder over the applicable dimensions:

        Crop + Pest   →   Crop only   →   (insufficient: honest message)

    The returned ``scope`` block fully documents the requested filters, the
    effective scope actually used, every dropped filter with its reason, and an
    ``expanded`` flag for the UI's "Forecast Scope" badge.

    ``horizon_months`` is the EXPLORATORY horizon selected by the user (one of
    EXPLORATORY_HORIZONS, default 12). It governs this exploratory output only and
    is never taken from — or applied to — the administrator-approved forecast
    package, which carries its own versioned horizon."""
    horizon_months = clean_exploratory_horizon(horizon_months)
    base = [r for r in build_crop_records() if r['crop'] == crop]
    if not base:
        return {'available': False, 'metric': 'count',
                'reason': f'No historical records for {crop}.',
                'scope': {'effective': 'None', 'badge': 'expanded', 'expanded': True,
                          'dropped': [], 'requested': [{'label': 'Crop', 'value': crop}]}}

    # ── Requested filters (for the transparency panel) ───────────────────────
    month_label = (MONTH_FULL[int(month)] if str(month).isdigit() and 1 <= int(month) <= 12
                   else 'All')
    requested = [
        {'label': 'Crop',     'value': crop},
        {'label': 'Pest',     'value': pest if pest else 'All'},
        {'label': 'Month',    'value': month_label},
        {'label': 'Year',     'value': str(year) if year not in (None, 'All', '') else 'All'},
        {'label': 'Barangay', 'value': barangay if barangay else 'All'},
    ]

    # ── Filters that cannot validly subset a monthly time series → reported ──
    dropped = []
    if str(month) not in ('All', '', 'None'):
        dropped.append({'filter': 'Month', 'value': month_label,
                        'reason': 'a single calendar month is not a monthly time series'})
    if str(year) not in ('All', '', 'None'):
        dropped.append({'filter': 'Year', 'value': str(year),
                        'reason': 'a single year is too short for a multi-cycle seasonal projection'})
    if barangay not in ('All', '', None):
        dropped.append({'filter': 'Barangay', 'value': barangay,
                        'reason': 'historical pest records are not geo-tagged at barangay level'})

    # ── Hierarchical fallback over the APPLICABLE dimensions (Crop, Pest) ────
    ladder = []
    pest_requested = pest not in ('All', '', None)
    if pest_requested:
        ladder.append(('Crop + Pest', [r for r in base if r['pest'] == pest], pest))
    ladder.append(('Crop only', base, 'All'))

    chosen = None
    for label, recs, used_pest in ladder:
        s = _count_series(recs)
        if _scope_sufficient(s):
            chosen = (label, s, used_pest)
            break

    if chosen is None:
        # Even the broadest applicable scope (Crop only) is too thin — be honest.
        s_all = _count_series(base)
        reason = (f'Insufficient historical observations for a statistically meaningful '
                  f'projection of {crop}'
                  + (f' / {pest}' if pest_requested else '')
                  + f' (need ≥{FORECAST_MIN_MONTHS} monthly points with ≥{FORECAST_MIN_ACTIVE} '
                  f'active months; the available records do not meet this). No synthetic '
                  f'observations were generated to fill the gap.')
        return {'available': True, 'metric': 'count', 'unit': 'records/month',
                'meta': {'crop': crop, 'n_obs': int(len(s_all))},
                'provenance': crop_provenance().get(crop, {}),
                'scope': {'requested': requested, 'effective': 'Crop only',
                          'effective_filters': {'crop': crop, 'pest': 'All'},
                          'badge': 'insufficient', 'expanded': True, 'dropped': dropped,
                          'n_months': int(len(s_all)), 'n_active': int((s_all > 0).sum())},
                'lr_forecast': {'available': False, 'reason': reason},
                'sarima_forecast': {'available': False, 'reason': reason}}

    label, s, used_pest = chosen
    pest_dropped = pest_requested and used_pest == 'All'

    # ── Explicit-confirmation gate (Part 2: never silently broaden) ───────────
    # Broadening the Pest filter (Crop + Pest → all Crop pests) materially changes
    # the projected series, so it requires the user's explicit consent. Until
    # confirm_broaden is set we DO NOT compute the broadened forecast — we return a
    # transparent prompt the UI turns into a [Broaden Analysis] button.
    if pest_dropped and not confirm_broaden:
        s_pest = _count_series([r for r in base if r['pest'] == pest])
        reason = (f'Only {int((s_pest > 0).sum())} month(s) carry {crop} / {pest} '
                  f'observations — too few for a statistically meaningful projection '
                  f'(need ≥{FORECAST_MIN_ACTIVE} active months over ≥{FORECAST_MIN_MONTHS} '
                  f'monthly points). The projection can be broadened to <strong>all {crop} '
                  f'pests &amp; diseases</strong>, but only if you choose to. No synthetic '
                  f'observations are generated to fill the gap.')
        return {'available': True, 'metric': 'count', 'unit': 'records/month',
                'meta': {'crop': crop, 'n_obs': int(len(s_pest))},
                'provenance': crop_provenance().get(crop, {}),
                'scope': {'requested': requested, 'effective': f'{crop} / {pest} (too thin)',
                          'effective_filters': {'crop': crop, 'pest': pest},
                          'badge': 'needs_confirmation', 'expanded': False, 'dropped': dropped,
                          'broaden_to': f'{crop} (all pests & diseases)',
                          'n_months': int(len(s_pest)), 'n_active': int((s_pest > 0).sum())},
                'lr_forecast': {'available': False, 'reason': reason, 'needs_confirmation': True},
                'sarima_forecast': {'available': False, 'reason': reason, 'needs_confirmation': True}}

    if pest_dropped:
        dropped.insert(0, {'filter': 'Pest', 'value': pest,
                           'reason': f'too few {crop} / {pest} observations alone for a '
                                     f'meaningful projection — broadened to all {crop} pests '
                                     f'(you confirmed this broadening)'})
    expanded = bool(dropped) or pest_dropped

    years = sorted({d.year for d in s.index})
    fut = _forecast_window(s, min_end_year=min_end_year,
                           horizon_months=horizon_months)
    meta = {
        'crop':             crop,
        'horizon_months':   int(horizon_months),
        'horizon_options':  list(EXPLORATORY_HORIZONS),
        'metric':           'count',
        'unit':             'records/month',
        'year_range':       f"{years[0]}–{years[-1]}" if years else '',
        'n_obs':            int(len(s)),
        'hist_start':       f"{MONTH_ABBR[s.index[0].month]} {s.index[0].year}",
        'hist_end':         f"{MONTH_ABBR[s.index[-1].month]} {s.index[-1].year}",
        'fcast_start':      f"{MONTH_ABBR[fut[0].month]} {fut[0].year}",
        'fcast_end':        f"{MONTH_ABBR[fut[-1].month]} {fut[-1].year}",
        'fcast_start_year': int(fut[0].year),
        'fcast_end_year':   int(fut[-1].year),
        'fcast_months':     int(len(fut)),
        'highlight_years':  [y for y in range(2026, 2029) if fut[0].year <= y <= fut[-1].year],
    }

    lr = linear_regression_forecast(s, fut)
    sa = sarima_forecast(s, fut)

    return {
        'available':       True,
        'metric':          'count',
        'unit':            'records/month',
        'meta':            meta,
        'provenance':      crop_provenance().get(crop, {}),
        'scope': {
            'requested':        requested,
            'effective':        label,
            'effective_filters': {'crop': crop, 'pest': used_pest},
            'badge':            'expanded' if expanded else 'original',
            'expanded':         expanded,
            'dropped':          dropped,
            'n_months':         int(len(s)),
            'n_active':         int((s > 0).sum()),
        },
        'lr_forecast':     lr,
        'sarima_forecast': sa,
    }


if __name__ == '__main__':
    import json
    out = build_all()
    print('available:', out.get('available'))
    if out.get('available'):
        print('cards:', json.dumps(out['cards']))
        print('meta:',  json.dumps(out['meta']))
        lr = out['lr_forecast']
        print('LR available:', lr.get('available'),
              '| trend/mo:', lr.get('trend_per_month'),
              '| R2:', lr.get('r2_insample'),
              '| periods:', lr.get('periods'))
        print('LR annual:', json.dumps(lr.get('fcast_annual')))
        sa = out['sarima_forecast']
        print('SARIMA available:', sa.get('available'),
              '| AIC:', sa.get('aic'),
              '| periods:', sa.get('periods'))
        print('SARIMA annual:', json.dumps(sa.get('fcast_annual')))
        print('heatmap pests:', [r['pest'] for r in out['heatmap']['rows']])
