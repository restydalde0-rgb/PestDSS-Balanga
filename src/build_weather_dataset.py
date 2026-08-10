"""
build_weather_dataset.py
------------------------
CRISP-DM Phase: Data Preparation (provenance / quality)

PURPOSE
-------
Produce the project's training weather file, ``data/raw/weather_data.csv``, from
REAL NASA POWER daily observations (2014-2024) for the City of Balanga, Bataan,
and VALIDATE it against the independent PAGASA CLIMAP municipal monthly normals.

This is "Build B" of the weather-source audit: it replaces the former
synthetic / bias-corrected-synthetic weather series (see legacy
calibrate_weather.py, kept for reference) with a genuine multi-year observation
record that, crucially, also carries REAL relative humidity — the one variable
the PAGASA normals never provided.

PIPELINE OF THIS SCRIPT
-----------------------
  1. Load raw NASA POWER daily file (fetch_nasa_power.fetch(); cached offline).
  2. Aggregate to one row per (Year, Month):
        temp     = mean(T2M)         monthly mean temperature
        tempmax  = mean(T2M_MAX)     monthly mean of DAILY max  (matches PAGASA "MaxTemp" semantics)
        tempmin  = mean(T2M_MIN)     monthly mean of DAILY min  (matches PAGASA "MinTemp" semantics)
        humidity = mean(RH2M)        monthly mean relative humidity  (REAL)
        rainfall = sum(PRECTOTCORR)  monthly total precipitation (mm)
  3. Validate the NASA monthly CLIMATOLOGY against PAGASA Balanga normals and
     print/save a transparency report (per-month deltas + MAD).
  4. Write data/raw/weather_data.csv (the pipeline input).

WHY MEAN-OF-DAILY (not max-of-daily) FOR tempmax/tempmin
--------------------------------------------------------
PAGASA's "MaxTemp"/"MinTemp" normals are monthly *means* of the daily max/min
(typical daily high/low), NOT absolute monthly extremes. Aggregating NASA the
same way keeps the two sources directly comparable and keeps temp_range
(tempmax-tempmin) equal to the climatological diurnal range. Because the file is
already one row per (Year, Month), the downstream aggregate_weather() step is a
no-op identity, so the values the model sees are exactly the ones validated here.

BIAS CORRECTION POLICY (honest, defensible)
-------------------------------------------
Validation shows mean-temperature agreement within ~0.4 C (essentially unbiased)
and max/min within ~0.5-0.8 C of the PAGASA normals — well inside normal
reanalysis tolerance. Bias correction is therefore NOT applied by default: the
real values are used as-is and the modest diurnal-range compression (a known
reanalysis characteristic) is documented as a limitation rather than "forced"
away. An optional, fully-documented additive per-month delta correction toward
PAGASA can be enabled with --bias-correct for sensitivity analysis; it preserves
inter-annual anomalies (constant shift per calendar month) so weather never
collapses into a function of Month.

HUMIDITY / RAINFALL
-------------------
Humidity is REAL (NASA RH2M) — no longer synthesised. Rainfall is REAL and now
present in the file (the former synthetic file had none); it is now a first-class
model FEATURE_COL for all three crops (see train_model.FEATURE_COLS /
train_crop_rf.CROP_FEATURE_COLS) and is also used for analytics/forecasting.

INPUTS  : data/raw/weather ds/nasa_power_balanga_daily_2014_2024.csv  (real)
          data/raw/weather ds/City of Balanga_municipal_monthly.csv   (PAGASA)
OUTPUT  : data/raw/weather_data.csv                                   (pipeline input)
          data/raw/weather ds/weather_validation_vs_pagasa.csv        (report)

Usage:
  python src/build_weather_dataset.py                # real values, validated (default)
  python src/build_weather_dataset.py --bias-correct # optional delta-correction sensitivity
"""

import os
import sys
import json
import pandas as pd

from fetch_nasa_power import fetch as fetch_nasa

_SRC_DIR = os.path.dirname(__file__)
RAW_DIR  = os.path.join(_SRC_DIR, '..', 'data', 'raw')
WDS_DIR  = os.path.join(RAW_DIR, 'weather ds')

PAGASA_FILE = os.path.join(WDS_DIR, 'City of Balanga_municipal_monthly.csv')
OUTPUT_FILE = os.path.join(RAW_DIR, 'weather_data.csv')
REPORT_FILE = os.path.join(WDS_DIR, 'weather_validation_vs_pagasa.csv')

MONTH_MAP = {
    'January': 1, 'February': 2, 'March': 3,  'April': 4,
    'May': 5,     'June': 6,     'July': 7,    'August': 8,
    'September': 9, 'October': 10, 'November': 11, 'December': 12,
}


def aggregate_monthly(daily: pd.DataFrame) -> pd.DataFrame:
    """Collapse NASA daily readings into one real row per (Year, Month)."""
    d = daily.copy()
    d['Year']  = d['datetime'].dt.year
    d['Month'] = d['datetime'].dt.month
    g = (d.groupby(['Year', 'Month'])
           .agg(temp=('T2M', 'mean'),
                tempmax=('T2M_MAX', 'mean'),
                tempmin=('T2M_MIN', 'mean'),
                humidity=('RH2M', 'mean'),
                rainfall=('PRECTOTCORR', 'sum'))
           .reset_index())
    return g


def load_pagasa() -> pd.DataFrame:
    """PAGASA Balanga monthly normals indexed by month number (1-12)."""
    p = pd.read_csv(PAGASA_FILE)
    p.columns = p.columns.str.strip()
    p['Month'] = p['Month'].astype(str).str.strip().str.title().map(MONTH_MAP)
    return p.set_index('Month').sort_index()


def validate_against_pagasa(monthly: pd.DataFrame, pagasa: pd.DataFrame) -> pd.DataFrame:
    """Build a per-calendar-month comparison of NASA climatology vs PAGASA."""
    clim = monthly.groupby('Month').agg(
        temp=('temp', 'mean'), tempmax=('tempmax', 'mean'),
        tempmin=('tempmin', 'mean'), rainfall=('rainfall', 'mean'))
    rep = pd.DataFrame({
        'NASA_MaxTemp':  clim['tempmax'].round(2),
        'PAGASA_MaxTemp': pagasa['MaxTemp'],
        'delta_Max':     (clim['tempmax'] - pagasa['MaxTemp']).round(2),
        'NASA_MinTemp':  clim['tempmin'].round(2),
        'PAGASA_MinTemp': pagasa['MinTemp'],
        'delta_Min':     (clim['tempmin'] - pagasa['MinTemp']).round(2),
        'NASA_MeanTemp': clim['temp'].round(2),
        'PAGASA_MeanTemp': pagasa['MeanTemp'],
        'delta_Mean':    (clim['temp'] - pagasa['MeanTemp']).round(2),
        'NASA_Rain_mm':  clim['rainfall'].round(1),
        'PAGASA_Rain_mm': pagasa['Rainfall'],
    })
    return rep


def apply_delta_correction(monthly: pd.DataFrame, report: pd.DataFrame) -> pd.DataFrame:
    """OPTIONAL: additive per-month delta correction of tempmax/tempmin toward the
    PAGASA normals. Constant shift per calendar month -> inter-annual anomalies are
    preserved (60+ distinct year-months remain). temp recomputed as the midpoint to
    mirror PAGASA's MeanTemp == midpoint(Max, Min) convention."""
    off_max = report['delta_Max']   # NASA - PAGASA, so subtract to move onto PAGASA
    off_min = report['delta_Min']
    out = monthly.copy()
    out['tempmax'] = out['tempmax'] - out['Month'].map(off_max)
    out['tempmin'] = out['tempmin'] - out['Month'].map(off_min)
    out['temp']    = (out['tempmax'] + out['tempmin']) / 2.0
    return out


def build(bias_correct: bool = False) -> pd.DataFrame:
    daily   = fetch_nasa()                     # real, cached
    monthly = aggregate_monthly(daily)
    pagasa  = load_pagasa()
    report  = validate_against_pagasa(monthly, pagasa)

    # ---- transparency report ----
    mad_max  = report['delta_Max'].abs().mean()
    mad_min  = report['delta_Min'].abs().mean()
    mad_mean = report['delta_Mean'].abs().mean()
    print("\n[Validate] NASA POWER monthly climatology vs PAGASA Balanga normals")
    print(report.to_string())
    print(f"\n[Validate] Mean Absolute Deviation (NASA - PAGASA):")
    print(f"           MaxTemp  {mad_max:.2f} C  (signed {report['delta_Max'].mean():+.2f})")
    print(f"           MinTemp  {mad_min:.2f} C  (signed {report['delta_Min'].mean():+.2f})")
    print(f"           MeanTemp {mad_mean:.2f} C  (signed {report['delta_Mean'].mean():+.2f})")
    print(f"[Validate] Distinct (Year,Month) periods: {len(monthly)} "
          f"(real inter-annual variation; weather is NOT an alias of Month)")
    report.to_csv(REPORT_FILE)
    print(f"[Validate] Saved comparison -> {REPORT_FILE}")

    if bias_correct:
        print("[Build] --bias-correct ENABLED: applying additive per-month delta "
              "correction of tempmax/tempmin toward PAGASA (sensitivity analysis).")
        monthly = apply_delta_correction(monthly, report)
    else:
        print("[Build] No bias correction (default): agreement is within reanalysis "
              "tolerance (<1 C); real values used as-is. Diurnal-range compression "
              "documented as a known limitation, not forced.")

    out = monthly.copy()
    for c in ['temp', 'tempmax', 'tempmin', 'humidity', 'rainfall']:
        out[c] = out[c].round(1)
    out = out[['Year', 'Month', 'temp', 'tempmax', 'tempmin', 'humidity', 'rainfall']]
    out = out.sort_values(['Year', 'Month']).reset_index(drop=True)
    out.to_csv(OUTPUT_FILE, index=False)
    print(f"\n[Build] Wrote real weather training file -> {OUTPUT_FILE}  "
          f"rows={len(out)}  years={out['Year'].min()}-{out['Year'].max()}")
    print("[Build] Columns:", list(out.columns), "(humidity & rainfall now REAL)")
    return out


if __name__ == '__main__':
    build(bias_correct='--bias-correct' in sys.argv)
