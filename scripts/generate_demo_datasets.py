"""
generate_demo_datasets.py
-------------------------
Standalone generator for LARGER replacement training datasets, used to demonstrate
the complete no-code machine-learning workflow through the web interface:

    Dataset Management  ->  Import Dataset      (validate / clean / re-derive)
    ML Management       ->  Train Specific Model
    Predict             ->  a prediction from the freshly trained model

WHAT THIS SCRIPT IS NOT
-----------------------
It is NOT part of the application. Nothing in `app/` or `src/` imports it, and it
modifies no existing file. It only READS the project's own generators and WRITES
new files:

    data/raw/weather ds/nasa_power_balanga_daily_2025_2026.csv   (new real weather)
    data/demo_upload/rice_features_expanded.csv
    data/demo_upload/mango_training_expanded.csv
    data/demo_upload/eggplant_training_expanded.csv

`data/demo_upload/` is a staging folder that NO pipeline reads — the datasets only
become live when a human uploads them through Dataset Management.

HOW MORE ROWS ARE PRODUCED (no code is edited)
----------------------------------------------
The documented generating processes already expose their sample size as module
constants, so this script sets them at RUNTIME and calls the existing functions:

  * src/build_pest_dataset.py   (Rice)      BASE_RATE, N_COVERAGE_PER_PEST
  * src/build_crop_datasets.py  (Mango/Egg) BASE_RATE, N_COVERAGE_PER_CROP,
                                            MINORITY_FLOORS

The agronomy is untouched: labels still come from the same validated expert rules
and the same causal severity process, evaluated on REAL NASA POWER weather.

WHY THE SPAN GROWS TO 2026
--------------------------
The committed weather record stops at 2024-12-31. This script re-runs the project's
own fetcher (src/fetch_nasa_power.py) for 2025-01-01 onward into a NEW raw file, so
the added years carry genuinely measured weather rather than a simulated stand-in.
Only COMPLETE months are used — a partial final month would carry an understated
rainfall total, and rainfall is a first-class model feature.

HONEST SCOPE
------------
More rows are NOT more field evidence. The real outbreak anchors remain 2 (Rice),
5 (Mango) and 4 (Eggplant); everything else is the same documented simulation over
a longer stretch of the same real climate.

Usage:
  python scripts/generate_demo_datasets.py                # generate everything
  python scripts/generate_demo_datasets.py --skip-fetch   # reuse the cached 2025-26 file
"""

import argparse
import os
import sys
from datetime import date

import numpy as np
import pandas as pd

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE_DIR, 'src'))
sys.path.insert(0, BASE_DIR)

import build_crop_datasets as bcd                       # noqa: E402
import build_pest_dataset as bpd                        # noqa: E402
import build_weather_dataset as bwd                     # noqa: E402
import fetch_nasa_power as fnp                          # noqa: E402
from feature_engineering import (classify_humidity, classify_season,  # noqa: E402
                                 GROWTH_STAGE_ORDER)
from data_preprocessing import MONTH_MAP                # noqa: E402
from app.datasets import DATASETS                       # noqa: E402  (column contract only)

RAW_DIR      = os.path.join(BASE_DIR, 'data', 'raw')
WDS_DIR      = os.path.join(RAW_DIR, 'weather ds')
OUT_DIR      = os.path.join(BASE_DIR, 'data', 'demo_upload')
DAILY_2014_24 = os.path.join(WDS_DIR, 'nasa_power_balanga_daily_2014_2024.csv')
DAILY_2025_26 = os.path.join(WDS_DIR, 'nasa_power_balanga_daily_2025_2026.csv')

SEED = 2026

# Sample-size settings for the demo build (runtime overrides; the modules' own
# defaults are left on disk untouched). Chosen to land near ~3x the committed
# datasets while keeping the climate-coverage share of each dataset comparable to
# today's, so extreme-input behaviour is preserved.
RICE_BASE_RATE        = 6.0     # module default 3.0
RICE_COVERAGE_PER_PEST = 127    # module default 34
MANGO_BASE_RATE       = 9.0     # module default 2.0
MANGO_COVERAGE        = 400     # module default 130
EGGPLANT_BASE_RATE    = 13.0
EGGPLANT_COVERAGE     = 330

# Minority floors are raised proportionally. They are CV-safety minimums, not class
# balancing: the top-up draws ONLY from real weather days the validated rule labels
# as that class, so a genuinely rare class simply exhausts its pool and stays rare.
MINORITY_FLOORS_DEMO = {
    'Mango':    {'severity': {0: 300}, 'Pest': {'Mealybugs': 100, 'Sooty Mold': 200}},
    'Eggplant': {'Pest': {'Aphids': 120, 'Bacterial Wilt': 200}},
}


# ── Real weather ──────────────────────────────────────────────────────────────

def fetch_recent_weather(skip_fetch=False) -> pd.DataFrame:
    """Download real NASA POWER daily weather from 2025-01-01 to today into a NEW
    raw file (the committed 2014-2024 file is never touched). Returns the frame."""
    if skip_fetch and os.path.exists(DAILY_2025_26):
        print(f'[weather] Reusing cached {os.path.basename(DAILY_2025_26)}')
        return pd.read_csv(DAILY_2025_26, parse_dates=['datetime'])

    # Runtime overrides of the fetcher's module constants — no file is edited.
    fnp.START = '20250101'
    fnp.END = date.today().strftime('%Y%m%d')
    fnp.OUTPUT_FILE = DAILY_2025_26
    print(f'[weather] Fetching NASA POWER {fnp.START}..{fnp.END} (real observations)')
    return fnp.fetch(force=True)


def build_weather_frames(skip_fetch=False):
    """Return (daily, monthly) covering 2014-01 .. the last COMPLETE month.

    Both frames are built with the project's own aggregation
    (build_weather_dataset.aggregate_monthly), so the added months sit on exactly
    the same measurement basis as the committed weather_data.csv.
    """
    old = pd.read_csv(DAILY_2014_24, parse_dates=['datetime'])
    new = fetch_recent_weather(skip_fetch)
    new['datetime'] = pd.to_datetime(new['datetime'])

    daily = pd.concat([old, new], ignore_index=True).sort_values('datetime')
    for col in ('T2M', 'T2M_MAX', 'T2M_MIN', 'RH2M', 'PRECTOTCORR'):
        daily[col] = pd.to_numeric(daily[col], errors='coerce')
        daily.loc[daily[col] <= -900, col] = np.nan
    daily = daily.dropna(subset=['T2M', 'T2M_MAX', 'T2M_MIN', 'RH2M'])
    daily = daily.drop_duplicates(subset='datetime', keep='last')

    # Complete months only: a partial month understates its rainfall TOTAL, and
    # rainfall is a first-class model feature.
    period = daily['datetime'].dt.to_period('M')
    days_in_month = daily['datetime'].dt.days_in_month
    complete = period.groupby(period).transform('size') >= days_in_month
    dropped = sorted(str(p) for p in period[~complete].unique())
    daily = daily[complete.values].reset_index(drop=True)
    if dropped:
        print(f'[weather] Excluded incomplete month(s): {", ".join(dropped)}')

    monthly = bwd.aggregate_monthly(daily)
    daily = daily.assign(Year=daily['datetime'].dt.year,
                         Month=daily['datetime'].dt.month)
    print(f'[weather] daily rows={len(daily)}  months={len(monthly)}  '
          f'span={int(monthly.Year.min())}-{int(monthly.Month[monthly.Year.idxmin()]):02d} .. '
          f'{int(monthly.Year.max())}-{int(monthly[monthly.Year == monthly.Year.max()].Month.max()):02d}')
    return daily, monthly


# ── Mango / Eggplant ──────────────────────────────────────────────────────────

def build_crop(crop, daily, monthly, anomalies):
    """Generate one crop table with the EXISTING builder (which returns a frame;
    only its run_build() writes files), under runtime sample-size overrides."""
    bcd.MINORITY_FLOORS = MINORITY_FLOORS_DEMO
    if crop == 'mango':
        bcd.BASE_RATE = MANGO_BASE_RATE
        bcd.N_COVERAGE_PER_CROP = MANGO_COVERAGE
        return bcd.build_mango(monthly, daily, anomalies,
                               np.random.default_rng(SEED))
    bcd.BASE_RATE = EGGPLANT_BASE_RATE
    bcd.N_COVERAGE_PER_CROP = EGGPLANT_COVERAGE
    return bcd.build_eggplant(monthly, daily, anomalies,
                              np.random.default_rng(SEED))


# ── Rice ──────────────────────────────────────────────────────────────────────

def build_rice(monthly, tmp_path):
    """Generate the Rice table with the EXISTING v2 rebuild path, extended to the
    full real-weather span.

    Three runtime overrides, all of which leave the agronomy alone:
      * BASE_RATE / N_COVERAGE_PER_PEST — sample size only.
      * load_weather_data -> returns the extended monthly frame, so both
        _monthly_weather() and _rainfall_anomalies() see 2014-2026.
      * _baselines -> widened `years`; the month x pest priors, area scale and
        growth-stage mix still come verbatim from data/raw/pest_data.csv.
    """
    bpd.BASE_RATE = RICE_BASE_RATE
    bpd.N_COVERAGE_PER_PEST = RICE_COVERAGE_PER_PEST

    weather_frame = monthly.copy()
    bpd.load_weather_data = lambda *a, **kw: weather_frame

    years = sorted(int(y) for y in monthly['Year'].unique())
    original_baselines = bpd._baselines

    def _baselines_extended(df):
        pests, month_pest_prob, month_area, month_stage, _ = original_baselines(df)
        return pests, month_pest_prob, month_area, month_stage, years

    bpd._baselines = _baselines_extended
    try:
        return bpd.run_build(out_path=tmp_path, seed=SEED, verbose=True)
    finally:
        bpd._baselines = original_baselines


def rice_to_features_schema(raw: pd.DataFrame) -> pd.DataFrame:
    """Map the generator's 16-column output onto the features.csv contract.

    The five engineered columns are computed with the SAME shared functions the
    pipeline uses, so the file is internally consistent on arrival. Dataset
    Management ignores and re-derives them during Prepare regardless.
    """
    df = raw.copy()
    if not pd.api.types.is_numeric_dtype(df['Month']):
        df['Month'] = df['Month'].astype(str).str.strip().str.title().map(MONTH_MAP)
    df['Month'] = df['Month'].astype(int)

    df['temp_range'] = df['tempmax'] - df['tempmin']
    df['humidity_risk'] = df['humidity'].apply(classify_humidity)
    df['season'] = df['Month'].apply(classify_season)
    df['growth_stage_enc'] = df['Growth_Stage'].map(
        lambda s: GROWTH_STAGE_ORDER.get(s, 0))
    # Identical to feature_engineering.encode_pest_label: alphabetical index.
    pest_map = {p: i for i, p in enumerate(sorted(df['Pest'].unique()))}
    df['pest_label'] = df['Pest'].map(pest_map)
    return df


# ── Output ────────────────────────────────────────────────────────────────────

def write_dataset(key, df, filename):
    """Reindex to the dataset's exact column contract and write the upload CSV."""
    cols = DATASETS[key]['expected_columns']
    missing = [c for c in cols if c not in df.columns]
    if missing:
        raise SystemExit(f'{key}: generated frame is missing {missing}')
    out = df[cols]
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, filename)
    out.to_csv(path, index=False)
    print(f'[write] {filename}: {len(out)} rows x {len(cols)} cols -> {path}')
    return path


def summarise(name, df):
    sev = df['severity'].value_counts().sort_index().to_dict()
    print(f'\n[{name}] rows={len(df)}  real anchors={int(pd.to_numeric(df["is_real"]).sum())}  '
          f'years={int(df.Year.min())}-{int(df.Year.max())}')
    print(f'[{name}] Pest: {df["Pest"].value_counts().to_dict()}')
    print(f'[{name}] severity (0/1/2): {sev}')
    print(f'[{name}] weather: temp[{df.temp.min():.1f},{df.temp.max():.1f}] '
          f'humidity[{df.humidity.min():.1f},{df.humidity.max():.1f}] '
          f'rainfall[{df.rainfall.min():.1f},{df.rainfall.max():.1f}]')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--skip-fetch', action='store_true',
                    help='reuse the cached 2025-2026 daily file instead of downloading')
    args = ap.parse_args()

    daily, monthly = build_weather_frames(args.skip_fetch)
    anomalies = bcd._rainfall_anomalies(monthly)

    mango = build_crop('mango', daily, monthly, anomalies)
    eggplant = build_crop('eggplant', daily, monthly, anomalies)

    os.makedirs(OUT_DIR, exist_ok=True)
    rice_raw = build_rice(monthly, os.path.join(OUT_DIR, '_rice_raw_intermediate.csv'))
    rice = rice_to_features_schema(rice_raw)

    write_dataset('rice', rice, 'rice_features_expanded.csv')
    write_dataset('mango', mango, 'mango_training_expanded.csv')
    write_dataset('eggplant', eggplant, 'eggplant_training_expanded.csv')

    summarise('Rice', rice)
    summarise('Mango', mango)
    summarise('Eggplant', eggplant)
    print('\n[done] Upload these through Dataset Management -> Import Dataset. '
          'Nothing live has been modified by this script.')


if __name__ == '__main__':
    main()
