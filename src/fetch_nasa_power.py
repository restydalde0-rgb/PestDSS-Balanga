"""
fetch_nasa_power.py
-------------------
CRISP-DM Phase: Data Understanding (data acquisition / provenance)

PURPOSE
-------
Download REAL multi-year daily weather observations for the City of Balanga,
Bataan from NASA POWER and cache them as a raw provenance file. This is the
real-data backbone that replaces the project's former synthetic weather series
("Build B" of the weather-source audit).

SOURCE
------
NASA POWER (Prediction Of Worldwide Energy Resources), MERRA-2 reanalysis,
AG community, daily temporal resolution, single point:

    latitude  = 14.6760 N
    longitude = 120.5360 E   (City of Balanga, Bataan)

Parameters requested (all real, observation-constrained reanalysis):
    T2M          - 2 m mean air temperature        (deg C)
    T2M_MAX      - 2 m daily maximum air temp       (deg C)
    T2M_MIN      - 2 m daily minimum air temp       (deg C)
    RH2M         - 2 m relative humidity            (%)
    PRECTOTCORR  - bias-corrected total precipitation (mm/day)

WHY NASA POWER
--------------
  * Free, citable, reproducible, no API key.
  * Provides the one variable PAGASA CLIMAP normals lack: relative humidity.
  * Continuous daily coverage 2014-2024 -> genuine inter-annual variation
    (60+ distinct year-months), unlike a 12-row monthly normal.

OUTPUT (cached; only downloaded once, then reused offline)
    data/raw/weather ds/nasa_power_balanga_daily_2014_2024.csv

The file is the preserved RAW real source. Monthly aggregation, PAGASA
validation and the project training file are produced by build_weather_dataset.py.

Usage:
  python src/fetch_nasa_power.py
"""

import os
import io
import json
import urllib.request
import pandas as pd

_SRC_DIR  = os.path.dirname(__file__)
RAW_DIR   = os.path.join(_SRC_DIR, '..', 'data', 'raw')
WDS_DIR   = os.path.join(RAW_DIR, 'weather ds')

# City of Balanga, Bataan (municipal centroid, matches the PAGASA CLIMAP anchor).
LATITUDE  = 14.6760
LONGITUDE = 120.5360
START     = '20140101'
END       = '20241231'
PARAMS    = ['T2M', 'T2M_MAX', 'T2M_MIN', 'RH2M', 'PRECTOTCORR']

OUTPUT_FILE = os.path.join(WDS_DIR, 'nasa_power_balanga_daily_2014_2024.csv')

# NASA POWER fill value for missing daily records.
NASA_FILL = -999.0


def _api_url() -> str:
    return (
        "https://power.larc.nasa.gov/api/temporal/daily/point?"
        f"parameters={','.join(PARAMS)}&community=AG"
        f"&longitude={LONGITUDE}&latitude={LATITUDE}"
        f"&start={START}&end={END}&format=JSON"
    )


def fetch(force: bool = False) -> pd.DataFrame:
    """Download (or load cached) NASA POWER daily data and return a tidy frame.

    Columns: datetime, T2M, T2M_MAX, T2M_MIN, RH2M, PRECTOTCORR
    NASA fill values (-999) are converted to NaN so missing days are explicit.
    """
    os.makedirs(WDS_DIR, exist_ok=True)

    if os.path.exists(OUTPUT_FILE) and not force:
        print(f"[NASA POWER] Using cached file -> {OUTPUT_FILE}")
        return pd.read_csv(OUTPUT_FILE, parse_dates=['datetime'])

    url = _api_url()
    print(f"[NASA POWER] Downloading 2014-2024 daily for Balanga "
          f"({LATITUDE} N, {LONGITUDE} E) ...")
    with urllib.request.urlopen(url, timeout=120) as resp:
        payload = json.load(resp)

    param = payload['properties']['parameter']
    # Each parameter is a dict {YYYYMMDD: value}; align on the date keys.
    dates = sorted(param[PARAMS[0]].keys())
    rows = []
    for d in dates:
        rec = {'datetime': pd.to_datetime(d, format='%Y%m%d')}
        for p in PARAMS:
            v = param[p].get(d, NASA_FILL)
            rec[p] = pd.NA if v == NASA_FILL else v
        rows.append(rec)

    df = pd.DataFrame(rows)
    for p in PARAMS:
        df[p] = pd.to_numeric(df[p], errors='coerce')

    # Persist provenance metadata as a header comment-free, but record source in a sidecar.
    df.to_csv(OUTPUT_FILE, index=False)
    meta = {
        'source': 'NASA POWER (MERRA-2 reanalysis), AG community, daily',
        'api_url': url,
        'latitude': LATITUDE, 'longitude': LONGITUDE,
        'start': START, 'end': END, 'parameters': PARAMS,
        'rows': int(len(df)),
        'retrieved_for': 'City of Balanga, Bataan',
    }
    with open(OUTPUT_FILE.replace('.csv', '_provenance.json'), 'w') as f:
        json.dump(meta, f, indent=2)

    print(f"[NASA POWER] Saved -> {OUTPUT_FILE}  rows={len(df)}  "
          f"range={df['datetime'].min().date()}..{df['datetime'].max().date()}")
    # Report missing-day counts (transparency).
    miss = {p: int(df[p].isna().sum()) for p in PARAMS}
    print(f"[NASA POWER] Missing daily values per parameter: {miss}")
    return df


if __name__ == '__main__':
    fetch()
