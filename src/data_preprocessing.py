"""
data_preprocessing.py
---------------------
CRISP-DM Phase: Data Understanding & Data Preparation
Responsibility: Load raw CSVs, clean, and produce a single merged DataFrame.

What this module does NOT do:
  - Feature engineering (that belongs to feature_engineering.py)
  - Model training (that belongs to train_model.py)

Output artifact:
  data/processed/merged_data.csv

DATASET-FLEXIBLE WEATHER LOADING
--------------------------------
The weather loader is format- and column-name agnostic so the project can be
re-pointed at official PAGASA records without code edits:

  * Bi-weekly / daily time series with a ``datetime`` column (the bundled
    synthetic format) — handled exactly as before.
  * Monthly records (PAGASA "*_municipal_monthly.csv" style) keyed by a month
    NAME, with ``MaxTemp`` / ``MinTemp`` / ``MeanTemp`` / ``Rainfall`` columns.
    Such files are monthly climatology (no Year), so they are merged onto the
    pest records by Month and broadcast across every year present in the pest
    data.

Column names are resolved through a flexible alias table, and the existing
synthetic pipeline produces byte-identical output (the new logic only adds
fallbacks; the original path is unchanged).

HUMIDITY FALLBACK
-----------------
Humidity is the model's most important feature, but some official weather
exports (notably the PAGASA "*_municipal_monthly.csv" climatology) carry no
relative-humidity column. To keep the pipeline from ever emitting a missing
humidity — which would break downstream feature engineering / analytics — a
documented climatology-based fallback synthesises reasonable RH values from the
calendar month, monthly rainfall and temperature when, and only when, no real
humidity is available. Real humidity (from the pest or weather source) always
takes precedence; the fallback is a last resort and does not alter datasets that
already contain humidity (so current output stays byte-identical).
"""

import os
import pandas as pd

_SRC_DIR      = os.path.dirname(__file__)
RAW_DIR       = os.path.join(_SRC_DIR, '..', 'data', 'raw')
PROCESSED_DIR = os.path.join(_SRC_DIR, '..', 'data', 'processed')

MONTH_MAP = {
    'January': 1, 'February': 2, 'March': 3,  'April': 4,
    'May': 5,     'June': 6,     'July': 7,    'August': 8,
    'September': 9, 'October': 10, 'November': 11, 'December': 12,
}

# Canonical weather column -> accepted aliases (lower-cased). Lets PAGASA-style
# exports (MaxTemp/MinTemp/MeanTemp/Rainfall, RH, ...) map onto the names the
# feature pipeline expects without manual edits.
WEATHER_COL_ALIASES = {
    'temp':     ['temp', 'meantemp', 'mean_temp', 'tmean', 't_mean',
                 'tavg', 'avgtemp', 'avg_temp', 'temperature'],
    'tempmax':  ['tempmax', 'maxtemp', 'max_temp', 'tmax', 't_max'],
    'tempmin':  ['tempmin', 'mintemp', 'min_temp', 'tmin', 't_min'],
    'humidity': ['humidity', 'rh', 'relative_humidity', 'humid', 'rhum'],
    'rainfall': ['rainfall', 'rain', 'precip', 'precipitation', 'rr'],
}

_WEATHER_NUMERIC = ['temp', 'tempmax', 'tempmin', 'humidity', 'rainfall']


# ── Loaders ───────────────────────────────────────────────────────────────────

def load_pest_data(filepath: str = None) -> pd.DataFrame:
    if filepath is None:
        filepath = os.path.join(RAW_DIR, 'pest_data.csv')
    df = pd.read_csv(filepath)
    df.columns = df.columns.str.strip()
    return df


def _map_weather_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Rename weather columns to canonical names via the alias table."""
    df = df.copy()
    df.columns = df.columns.str.strip()
    lower_to_actual = {c.lower(): c for c in df.columns}
    rename = {}
    for canon, aliases in WEATHER_COL_ALIASES.items():
        if canon in df.columns:
            continue
        for alias in aliases:
            if alias in lower_to_actual:
                rename[lower_to_actual[alias]] = canon
                break
    return df.rename(columns=rename) if rename else df


def load_weather_data(filepath: str = None) -> pd.DataFrame:
    """Load weather data from any supported layout and return a frame with
    canonical weather columns plus a ``Month`` (int) and, when derivable, a
    ``Year`` column."""
    if filepath is None:
        filepath = os.path.join(RAW_DIR, 'weather_data.csv')
    df = pd.read_csv(filepath)
    df.columns = df.columns.str.strip()

    # ── Layout A: explicit datetime time series (bundled synthetic format) ──
    dt_col = next((c for c in df.columns if c.lower() == 'datetime'), None)
    if dt_col is not None:
        df[dt_col] = pd.to_datetime(df[dt_col])
        df['Year']  = df[dt_col].dt.year
        df['Month'] = df[dt_col].dt.month
        return _map_weather_columns(df)

    # ── Layout B: monthly records keyed by a Month name/number (PAGASA-style) ──
    df = _map_weather_columns(df)
    month_col = next((c for c in df.columns if c.lower() in ('month', 'mo', 'mon')),
                     None)
    if month_col and month_col != 'Month':
        df = df.rename(columns={month_col: 'Month'})
    if 'Month' in df.columns and not pd.api.types.is_numeric_dtype(df['Month']):
        df['Month'] = (df['Month'].astype(str).str.strip().str.title()
                       .map(MONTH_MAP))
    year_col = next((c for c in df.columns if c.lower() in ('year', 'yr', 'yyyy')),
                    None)
    if year_col and year_col != 'Year':
        df = df.rename(columns={year_col: 'Year'})

    for col in _WEATHER_NUMERIC + (['Month', 'Year'] if 'Year' in df.columns else ['Month']):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors='coerce')

    # If only max/min are present, derive the mean used as the model's 'temp'.
    if 'temp' not in df.columns and {'tempmax', 'tempmin'}.issubset(df.columns):
        df['temp'] = (df['tempmax'] + df['tempmin']) / 2.0

    return df


# ── Cleaners ──────────────────────────────────────────────────────────────────

def preprocess_pest(df: pd.DataFrame) -> pd.DataFrame:
    """Convert month names to integers and drop rows with missing essentials."""
    df = df.copy()
    if not pd.api.types.is_numeric_dtype(df['Month']):
        df['Month'] = df['Month'].map(MONTH_MAP)
    df['Area_Affected'] = pd.to_numeric(df['Area_Affected'], errors='coerce')
    df['Month'] = pd.to_numeric(df['Month'], errors='coerce')
    df.dropna(subset=['Month', 'Year', 'Area_Affected'], inplace=True)
    df['Month'] = df['Month'].astype(int)
    df['Year']  = df['Year'].astype(int)
    return df


def aggregate_weather(df: pd.DataFrame) -> pd.DataFrame:
    """Collapse weather rows into one row per period.

    Period is (Year, Month) when the source carries a Year (time series), else
    Month alone (monthly climatology, e.g. PAGASA normals). Only the weather
    columns actually present are aggregated, so partial datasets are tolerated.
    """
    has_year = 'Year' in df.columns and df['Year'].notna().any()
    keys = ['Year', 'Month'] if has_year else ['Month']

    agg = {}
    if 'temp' in df.columns:     agg['temp']     = ('temp', 'mean')
    if 'tempmax' in df.columns:  agg['tempmax']  = ('tempmax', 'max')
    if 'tempmin' in df.columns:  agg['tempmin']  = ('tempmin', 'min')
    if 'humidity' in df.columns: agg['humidity'] = ('humidity', 'mean')
    if 'rainfall' in df.columns: agg['rainfall'] = ('rainfall', 'mean')

    out = df.groupby(keys).agg(**agg).reset_index()

    if 'temp' not in out.columns and {'tempmax', 'tempmin'}.issubset(out.columns):
        out['temp'] = (out['tempmax'] + out['tempmin']) / 2.0
    return out


def _climatology_humidity(month: int, rainfall=None, temp=None) -> float:
    """Reasonable relative-humidity (%) estimate from Philippine/Bataan
    climatology, refined by monthly rainfall and temperature when available.

    Wet-season months (Jun–Nov) and wetter/cooler conditions are more humid.
    DOCUMENTED FALLBACK ONLY — used when neither the pest nor the weather source
    provides humidity, so the pipeline never produces a missing-humidity column."""
    base_wet = {6: 86.0, 7: 88.0, 8: 89.0, 9: 87.0, 10: 84.0, 11: 80.0}
    base_dry = {12: 75.0, 1: 73.0, 2: 71.0, 3: 71.0, 4: 73.0, 5: 79.0}
    rh = base_wet.get(month, base_dry.get(month, 78.0))
    if rainfall is not None and pd.notna(rainfall):
        if rainfall >= 300:   rh += 3.0   # very wet month → more humid
        elif rainfall <= 30:  rh -= 3.0   # dry month → less humid
    if temp is not None and pd.notna(temp) and temp >= 31:
        rh -= 2.0                          # hot months are slightly less humid
    return float(min(98.0, max(55.0, rh)))


def _ensure_humidity(df: pd.DataFrame) -> pd.DataFrame:
    """Guarantee a non-missing ``humidity`` column.

    If humidity is entirely absent or still has gaps after merging (e.g. PAGASA
    monthly normals carry no RH), the gaps are filled with a climatology-based
    estimate. Real values always take precedence, so a dataset that already has
    complete humidity is returned unchanged (byte-identical output preserved)."""
    if 'Month' not in df.columns:
        return df
    df = df.copy()
    if 'humidity' not in df.columns:
        df['humidity'] = pd.NA
    need = df['humidity'].isna()
    if need.any():
        rain = df['rainfall'] if 'rainfall' in df.columns else pd.Series(pd.NA, index=df.index)
        tmp  = df['temp']     if 'temp'     in df.columns else pd.Series(pd.NA, index=df.index)
        df.loc[need, 'humidity'] = [
            _climatology_humidity(int(m), r, t)
            for m, r, t in zip(df.loc[need, 'Month'], rain[need], tmp[need])
        ]
    return df


def merge_datasets(pest_df: pd.DataFrame,
                   weather_df: pd.DataFrame) -> pd.DataFrame:
    """Left-join pest records with weather; fill gaps with medians.

    Joins on (Year, Month) when the weather carries a Year, otherwise on Month
    alone — broadcasting monthly climatology across every year in the pest data.
    A documented climatology fallback then guarantees humidity is never missing
    (it is a no-op when humidity is already present, so existing output is
    unchanged).
    """
    # ── Per-row weather pass-through (build_pest_dataset v3+) ──────────────────
    # When the pest table already carries its own weather columns (each row's true
    # monthly NASA POWER weather for real/observation rows, or plausible synthetic
    # weather for tagged climate-coverage rows), use them as-is instead of the
    # lossy broadcast-by-month merge. This is what lets coverage rows keep their
    # own wider-envelope weather. Falls back to the legacy merge for older tables.
    if all(c in pest_df.columns for c in _WEATHER_NUMERIC):
        merged = pest_df.copy()
        for col in _WEATHER_NUMERIC:
            if merged[col].isna().any():
                merged[col] = merged[col].fillna(merged[col].median())
        return _ensure_humidity(merged)

    on = ['Year', 'Month'] if 'Year' in weather_df.columns else ['Month']
    merged = pd.merge(pest_df, weather_df, on=on, how='left')
    for col in _WEATHER_NUMERIC:
        if col in merged.columns:
            merged[col] = merged[col].fillna(merged[col].median())
    merged = _ensure_humidity(merged)   # last-resort humidity fallback (documented)
    return merged


# ── Pipeline entry point ──────────────────────────────────────────────────────

def run_preprocessing() -> pd.DataFrame:
    """
    Execute the full preprocessing pipeline and save merged_data.csv.
    Returns the merged DataFrame for direct use by run_feature_engineering().
    """
    os.makedirs(PROCESSED_DIR, exist_ok=True)

    print("[Preprocessing] Reading raw pest dataset (data/raw/pest_data.csv)")
    pest_raw    = load_pest_data()
    print(f"[Preprocessing] Pest records loaded: {len(pest_raw)} rows")
    print("[Preprocessing] Reading raw weather dataset (data/raw/weather_data.csv)")
    weather_raw = load_weather_data()
    print(f"[Preprocessing] Weather records loaded: {len(weather_raw)} rows")

    print("[Preprocessing] Cleaning pest records (month mapping, missing values)")
    pest_clean  = preprocess_pest(pest_raw)
    dropped = len(pest_raw) - len(pest_clean)
    print(f"[Preprocessing] Pest records after cleaning: {len(pest_clean)} "
          f"({dropped} dropped)")
    print("[Preprocessing] Aggregating weather to one row per period")
    weather_agg = aggregate_weather(weather_raw)
    print("[Preprocessing] Merging pest and weather datasets")
    merged      = merge_datasets(pest_clean, weather_agg)

    output_path = os.path.join(PROCESSED_DIR, 'merged_data.csv')
    merged.to_csv(output_path, index=False)
    print(f"[Preprocessing] Saved -> {output_path}  shape={merged.shape}")
    return merged


if __name__ == '__main__':
    run_preprocessing()
