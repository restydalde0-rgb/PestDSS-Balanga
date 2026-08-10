"""
calibrate_weather.py
--------------------
CRISP-DM Phase: Data Preparation (data provenance / quality improvement)

PURPOSE
-------
Produce the project's training weather file, ``data/raw/weather_data.csv``, by
*bias-correcting* the original synthetic weather series so its monthly
temperature climatology matches the REAL PAGASA CLIMAP normals for the City of
Balanga, Bataan — while preserving the synthetic series' sub-monthly and
inter-annual variability.

WHY (academic justification)
----------------------------
The raw synthetic series (``weather_data_raw_synthetic.csv``) ran ~2-4 C warmer
than Balanga's true climate (MeanTemp MAD 2.26 C, MaxTemp MAD 3.70 C vs PAGASA).
Two naive alternatives were rejected:

  * Train directly on PAGASA monthly normals  -> only 12 distinct weather
    vectors broadcast across 5 years, so every weather feature collapses into a
    deterministic function of Month (weather becomes an alias of the calendar).
    Apparent accuracy rises, but the model learns nothing about weather. Not
    defensible.
  * Leave the synthetic series unchanged       -> temperatures do not reflect the
    real local climate.

This module takes the defensible middle path: a standard *additive delta
(bias) correction* (Hawkins et al.-style climatological de-biasing). For each
calendar month m and variable v in {tempmax, tempmin}:

    offset_v[m] = PAGASA_normal_v[m] - mean(synthetic_v in month m)
    corrected_v = synthetic_v + offset_v[month]

Because the offset is constant within a month, every reading shifts by the same
amount, so:
  * the monthly MEAN now equals the PAGASA normal (anchored to real data), but
  * the bi-weekly (1st/15th) structure and the year-to-year deviations are
    preserved untouched -> 60 distinct (Year, Month) weather vectors remain,
    NOT 12. Weather stays informative and is not a mere alias of Month.

``temp`` is recomputed as the midpoint (tempmax + tempmin) / 2, which matches how
PAGASA reports MeanTemp (MeanTemp == midpoint(MaxTemp, MinTemp) in the source).

HUMIDITY
--------
PAGASA CLIMAP monthly normals carry NO relative-humidity column, so humidity
cannot be calibrated against real data. It is therefore left exactly as in the
synthetic source and remains clearly synthetic (documented limitation).

RAINFALL
--------
Not added. The trained models do not use rainfall (it is absent from
train_model.FEATURE_COLS), and fabricating a bi-weekly rainfall series from
monthly totals would be unjustified synthesis.

INPUTS  : data/raw/weather_data_raw_synthetic.csv   (preserved original)
          data/raw/weather ds/City of Balanga_municipal_monthly.csv  (PAGASA)
OUTPUT  : data/raw/weather_data.csv                 (calibrated; pipeline input)

The script is idempotent: it always reads the preserved raw synthetic source,
so re-running it never double-corrects.

Usage:
  python src/calibrate_weather.py
"""

import os
import pandas as pd

_SRC_DIR = os.path.dirname(__file__)
RAW_DIR  = os.path.join(_SRC_DIR, '..', 'data', 'raw')

RAW_SYNTHETIC = os.path.join(RAW_DIR, 'weather_data_raw_synthetic.csv')
PAGASA_FILE   = os.path.join(RAW_DIR, 'weather ds', 'City of Balanga_municipal_monthly.csv')
OUTPUT_FILE   = os.path.join(RAW_DIR, 'weather_data.csv')

MONTH_MAP = {
    'January': 1, 'February': 2, 'March': 3,  'April': 4,
    'May': 5,     'June': 6,     'July': 7,    'August': 8,
    'September': 9, 'October': 10, 'November': 11, 'December': 12,
}


def load_pagasa_normals() -> pd.DataFrame:
    """Return PAGASA municipal monthly normals indexed by month number (1-12)."""
    g = pd.read_csv(PAGASA_FILE)
    g.columns = g.columns.str.strip()
    g['m'] = g['Month'].astype(str).str.strip().str.title().map(MONTH_MAP)
    return g.set_index('m').sort_index()


def calibrate() -> pd.DataFrame:
    """Apply per-month additive delta correction and write weather_data.csv."""
    if not os.path.exists(RAW_SYNTHETIC):
        raise FileNotFoundError(
            f"Preserved synthetic source not found at {RAW_SYNTHETIC}.\n"
            "It should be a copy of the original synthetic weather_data.csv."
        )

    s = pd.read_csv(RAW_SYNTHETIC)
    s.columns = s.columns.str.strip()
    month = pd.to_datetime(s['datetime']).dt.month

    g = load_pagasa_normals()

    # Per-month offsets: shift synthetic monthly mean onto the PAGASA normal.
    off_max = g['MaxTemp'] - s.groupby(month)['tempmax'].mean()
    off_min = g['MinTemp'] - s.groupby(month)['tempmin'].mean()

    out = s.copy()
    out['tempmax'] = (out['tempmax'] + month.map(off_max)).round(1)
    out['tempmin'] = (out['tempmin'] + month.map(off_min)).round(1)
    # MeanTemp == midpoint(Max, Min) in PAGASA; mirror that for internal consistency.
    out['temp'] = ((out['tempmax'] + out['tempmin']) / 2.0).round(1)
    # humidity + datetime carried through unchanged (synthetic; PAGASA has no RH).

    # Preserve original column order exactly.
    out = out[s.columns]
    out.to_csv(OUTPUT_FILE, index=False)

    # ---- transparency report ----
    def mmean(df, col):
        return df.groupby(month)[col].mean()
    mad = lambda a, p: (mmean(out, a) - g[p]).abs().mean()
    mad_before = lambda b, p: (mmean(s, b) - g[p]).abs().mean()
    print(f"[Calibrate] Wrote -> {OUTPUT_FILE}  rows={len(out)}")
    print("[Calibrate] Monthly-mean MAD vs PAGASA (before -> after):")
    print(f"             temp    {mad_before('temp','MeanTemp'):.2f} -> {mad('temp','MeanTemp'):.3f} C")
    print(f"             tempmax {mad_before('tempmax','MaxTemp'):.2f} -> {mad('tempmax','MaxTemp'):.3f} C")
    print(f"             tempmin {mad_before('tempmin','MinTemp'):.2f} -> {mad('tempmin','MinTemp'):.3f} C")
    print(f"[Calibrate] Distinct (Year,Month) periods preserved: "
          f"{pd.to_datetime(out['datetime']).dt.to_period('M').nunique()} "
          f"(inter-annual variation retained; weather is NOT an alias of Month)")
    return out


if __name__ == '__main__':
    calibrate()
