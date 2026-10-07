"""The built-in weather reference: NASA POWER daily weather for Balanga.

WHAT IT IS
One file, ``data/raw/weather ds/nasa_power_balanga_daily.csv``: every day of
NASA POWER weather for the City of Balanga (14.676 N, 120.536 E, the same point
the training weather was built from), 1991 onward. Five readings a day:

    T2M          mean air temperature at 2 m        (deg C)  -> temp
    T2M_MAX      daily maximum                       (deg C)  -> tempmax
    T2M_MIN      daily minimum                       (deg C)  -> tempmin
    RH2M         relative humidity at 2 m            (%)      -> humidity
    PRECTOTCORR  bias-corrected precipitation        (mm/day) -> rainfall

A month is built from EVERY day of that month: temperature and humidity are
the average of the days, rainfall is their total. A month with any day missing
is left out -- never filled in or guessed. This is exactly how the training
weather (data/raw/weather_data.csv, 2014-2024) was built, so the two agree to
the decimal for those years and a model trained on the dataset gets weather on
the same scale.

WHO USES IT
  * Predict's Historical Monthly Reference (app/weather_providers).
  * Import: a row whose weather cells are empty gets that month's values
    (app/dataset_validation), and the import report says which rows.

KEEPING IT CURRENT
``update_from_nasa()`` downloads the days after the last one held, straight
from NASA's public API (no key). It runs from the Update button on Dataset
Management, by itself when an import needs a month newer than the file, and
from the command line (for a scheduled task):

    python -m app.weather_reference update
    python -m app.weather_reference status
    python -m app.weather_reference load <file downloaded from NASA POWER>

A failed download changes nothing: the file is only replaced after the new days
have been read and checked, and through an atomic rename.
"""
import calendar
import io
import json
import os
import threading
import time
from datetime import date, datetime, timedelta

import pandas as pd

_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEATHER_DIR = os.path.join(_BASE_DIR, 'data', 'raw', 'weather ds')
DAILY_PATH = os.path.join(WEATHER_DIR, 'nasa_power_balanga_daily.csv')

LATITUDE = 14.676
LONGITUDE = 120.536
PARAMS = ('T2M', 'T2M_MAX', 'T2M_MIN', 'RH2M', 'PRECTOTCORR')
FIELDS = ('temp', 'tempmax', 'tempmin', 'humidity', 'rainfall')
NASA_FILL = -999
SOURCE = 'NASA POWER daily weather for Balanga (MERRA-2, AG community)'
API = 'https://power.larc.nasa.gov/api/temporal/daily/point'

#: An automatic update is not retried sooner than this after a failure, so an
#: unreachable NASA does not slow every import down.
RETRY_SECONDS = 600

_lock = threading.Lock()
_cache = {}
_last_try = {'at': 0.0, 'ok': None, 'message': ''}


class WeatherReferenceError(Exception):
    pass


def meta_path(path=None):
    return (path or DAILY_PATH).replace('.csv', '_provenance.json')


# ── Reading ──────────────────────────────────────────────────────────────────

def read_daily(path=None):
    """The daily file as a frame (datetime + PARAMS), or None if absent."""
    path = path or DAILY_PATH
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return None
    with _lock:
        hit = _cache.get(('daily', path))
        if hit and hit[0] == mtime:
            return hit[1]
    try:
        df = pd.read_csv(path, parse_dates=['datetime'])
    except Exception:                                           # noqa: BLE001
        return None
    if any(c not in df.columns for c in ('datetime',) + PARAMS):
        return None
    df = df.sort_values('datetime').reset_index(drop=True)
    with _lock:
        _cache[('daily', path)] = (mtime, df)
    return df


def monthly(path=None):
    """One row per COMPLETE month: Year, Month, temp, tempmax, tempmin,
    humidity, rainfall, days, first, last. None when the file is absent."""
    path = path or DAILY_PATH
    daily = read_daily(path)
    if daily is None:
        return None
    mtime = os.path.getmtime(path)
    with _lock:
        hit = _cache.get(('monthly', path))
        if hit and hit[0] == mtime:
            return hit[1]
    d = daily.dropna(subset=list(PARAMS)).copy()
    d['Year'] = d['datetime'].dt.year
    d['Month'] = d['datetime'].dt.month
    g = (d.groupby(['Year', 'Month'])
          .agg(temp=('T2M', 'mean'), tempmax=('T2M_MAX', 'mean'),
               tempmin=('T2M_MIN', 'mean'), humidity=('RH2M', 'mean'),
               rainfall=('PRECTOTCORR', 'sum'), days=('T2M', 'size'),
               first=('datetime', 'min'), last=('datetime', 'max'))
          .reset_index())
    # Every day of the month, or the month is not offered at all.
    full = g.apply(lambda r: calendar.monthrange(int(r['Year']), int(r['Month']))[1],
                   axis=1) if len(g) else pd.Series(dtype=int)
    g = g[g['days'] == full].copy() if len(g) else g
    for c in FIELDS:
        g[c] = g[c].round(1)
    g = g.reset_index(drop=True)
    with _lock:
        _cache[('monthly', path)] = (mtime, g)
    return g


def month_values(year, month, path=None):
    """{temp, tempmax, tempmin, humidity, rainfall, days, first, last} for one
    complete month, or None when the reference does not have it."""
    m = monthly(path)
    if m is None:
        return None
    row = m[(m['Year'] == int(year)) & (m['Month'] == int(month))]
    if row.empty:
        return None
    r = row.iloc[0]
    out = {c: float(r[c]) for c in FIELDS}
    out.update(days=int(r['days']), first=r['first'].date(), last=r['last'].date())
    return out


def years(path=None):
    """Years whose twelve months are all in the reference."""
    m = monthly(path)
    if m is None or m.empty:
        return []
    counts = m.groupby('Year')['Month'].nunique()
    return sorted(int(y) for y, n in counts.items() if n == 12)


def coverage(path=None):
    """What the reference holds, for the pages. {'available': False} when the
    file is absent."""
    path = path or DAILY_PATH
    daily = read_daily(path)
    m = monthly(path)
    if daily is None or m is None or m.empty:
        return {'available': False}
    meta = _read_meta(path)
    first, last = daily['datetime'].min().date(), daily['datetime'].max().date()
    lm = m.iloc[-1]
    return {
        'available': True,
        'source': SOURCE,
        'latitude': LATITUDE, 'longitude': LONGITUDE,
        'first_day': first, 'last_day': last,
        'days': int(len(daily)), 'months': int(len(m)),
        'first_year': int(m['Year'].min()), 'last_year': int(m['Year'].max()),
        'last_month': (int(lm['Year']), int(lm['Month'])),
        'last_month_label': '%s %d' % (calendar.month_name[int(lm['Month'])], int(lm['Year'])),
        'updated_at': meta.get('updated_at'),
        'updated_by': meta.get('updated_by'),
        'how': meta.get('how'),
    }


def _read_meta(path=None):
    try:
        with open(meta_path(path), encoding='utf-8') as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


# ── Parsing what NASA sends ──────────────────────────────────────────────────

def _tidy(df):
    """datetime + PARAMS, NASA's -999 turned into a missing value, one row per
    day, sorted."""
    out = pd.DataFrame({'datetime': pd.to_datetime(df['datetime']).dt.normalize()})
    for p in PARAMS:
        v = pd.to_numeric(df[p], errors='coerce')
        out[p] = v.where(v > NASA_FILL + 1)
    out = out.drop_duplicates('datetime', keep='last')
    return out.sort_values('datetime').reset_index(drop=True)


def parse_power_csv(text):
    """A NASA POWER daily CSV (the website / API download, with its
    -BEGIN HEADER- block) as a tidy frame."""
    lines = text.splitlines()
    start = 0
    if lines and lines[0].strip().startswith('-BEGIN HEADER-'):
        try:
            start = next(i for i, l in enumerate(lines) if l.strip() == '-END HEADER-') + 1
        except StopIteration:
            raise WeatherReferenceError('The NASA file has no end to its header.')
    df = pd.read_csv(io.StringIO('\n'.join(lines[start:])))
    df.columns = [str(c).strip().upper() for c in df.columns]
    missing = [p for p in PARAMS if p not in df.columns]
    if missing:
        raise WeatherReferenceError('The NASA file is missing: %s. Download it with '
                                    'T2M, T2M_MAX, T2M_MIN, RH2M and PRECTOTCORR.'
                                    % ', '.join(missing))
    if {'YEAR', 'DOY'} <= set(df.columns):
        dt = (pd.to_datetime(df['YEAR'].astype(int).astype(str), format='%Y')
              + pd.to_timedelta(df['DOY'].astype(int) - 1, unit='D'))
    elif {'YEAR', 'MO', 'DY'} <= set(df.columns):
        dt = pd.to_datetime(dict(year=df['YEAR'], month=df['MO'], day=df['DY']))
    else:
        raise WeatherReferenceError('The NASA file has no date columns (YEAR + DOY).')
    df['datetime'] = dt
    return _tidy(df)


def parse_power_json(payload):
    """The API's JSON answer as a tidy frame."""
    try:
        param = payload['properties']['parameter']
    except (KeyError, TypeError):
        msgs = (payload or {}).get('messages') or (payload or {}).get('errors') or []
        raise WeatherReferenceError('NASA did not return weather data%s.'
                                    % (': ' + '; '.join(map(str, msgs)) if msgs else ''))
    days = sorted(param[PARAMS[0]].keys())
    df = pd.DataFrame({'datetime': pd.to_datetime(days, format='%Y%m%d')})
    for p in PARAMS:
        df[p] = [param.get(p, {}).get(d, NASA_FILL) for d in days]
    return _tidy(df)


def _check_point(text_or_payload):
    """The download must be for Balanga's point, not somewhere else."""
    if isinstance(text_or_payload, dict):
        try:
            lon, lat = text_or_payload['geometry']['coordinates'][:2]
        except (KeyError, TypeError, ValueError):
            return
    else:
        import re
        m = re.search(r'latitude\s+([-\d.]+)\s+longitude\s+([-\d.]+)', text_or_payload[:2000])
        if not m:
            return
        lat, lon = float(m.group(1)), float(m.group(2))
    if abs(float(lat) - LATITUDE) > 0.01 or abs(float(lon) - LONGITUDE) > 0.01:
        raise WeatherReferenceError('This NASA file is for %s N, %s E, not Balanga '
                                    '(%s N, %s E).' % (lat, lon, LATITUDE, LONGITUDE))


# ── Writing ──────────────────────────────────────────────────────────────────

def _merge_and_write(new, how, username=None, path=None):
    """Add `new` days to the reference (new values win for the same day) and
    write it atomically. Returns (days added, days replaced)."""
    path = path or DAILY_PATH
    new = new.dropna(subset=list(PARAMS))         # a day NASA does not have yet
    if new.empty:
        return 0, 0
    old = read_daily(path)
    if old is None:
        merged, added, replaced = new, len(new), 0
    else:
        known = set(old['datetime'])
        added = int((~new['datetime'].isin(known)).sum())
        replaced = int(len(new) - added)
        merged = (pd.concat([old, new], ignore_index=True)
                    .drop_duplicates('datetime', keep='last')
                    .sort_values('datetime').reset_index(drop=True))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    out = merged.copy()
    out['datetime'] = out['datetime'].dt.strftime('%Y-%m-%d')
    out.to_csv(tmp, index=False)
    os.replace(tmp, path)
    meta = {
        'source': SOURCE, 'api': API,
        'latitude': LATITUDE, 'longitude': LONGITUDE, 'parameters': list(PARAMS),
        'first_day': str(merged['datetime'].min().date()),
        'last_day': str(merged['datetime'].max().date()),
        'days': int(len(merged)),
        'updated_at': datetime.now().strftime('%Y-%m-%d %H:%M'),
        'updated_by': username, 'how': how,
    }
    mtmp = meta_path(path) + '.tmp'
    with open(mtmp, 'w', encoding='utf-8') as fh:
        json.dump(meta, fh, indent=2)
    os.replace(mtmp, meta_path(path))
    with _lock:
        _cache.clear()
    return added, replaced


def load_file(file_path, username=None, path=None):
    """Add a daily CSV downloaded from the NASA POWER website. Returns a
    message."""
    with open(file_path, encoding='utf-8-sig') as fh:
        text = fh.read()
    _check_point(text)
    new = parse_power_csv(text)
    added, replaced = _merge_and_write(new, 'file: %s' % os.path.basename(file_path),
                                       username, path)
    return '%d days added, %d updated (%s to %s).' % (
        added, replaced, new['datetime'].min().date(), new['datetime'].max().date())


def fetch_from_nasa(start, end, timeout=60):
    """Days `start`..`end` (dates) for Balanga, straight from NASA's API."""
    import urllib.error
    import urllib.request
    url = ('%s?parameters=%s&community=AG&longitude=%s&latitude=%s&start=%s&end=%s'
           '&format=JSON' % (API, ','.join(PARAMS), LONGITUDE, LATITUDE,
                             start.strftime('%Y%m%d'), end.strftime('%Y%m%d')))
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            payload = json.load(resp)
    except urllib.error.HTTPError as exc:
        raise WeatherReferenceError('NASA answered with an error (%s).' % exc.code)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise WeatherReferenceError('NASA could not be reached (%s). Check the '
                                    'internet connection of this server.'
                                    % getattr(exc, 'reason', exc))
    _check_point(payload)
    return parse_power_json(payload)


def update_from_nasa(username=None, today=None, timeout=60, path=None):
    """Download the days after the last one held, up to yesterday.
    Returns {'ok', 'added', 'message', 'coverage'}; never raises."""
    path = path or DAILY_PATH
    today = today or date.today()
    daily = read_daily(path)
    start = (daily['datetime'].max().date() + timedelta(days=1)) if daily is not None \
        else date(1991, 1, 1)
    end = today - timedelta(days=1)
    try:
        if start > end:
            msg = 'Already up to date (last day %s).' % (start - timedelta(days=1))
            ok, added = True, 0
        else:
            new = fetch_from_nasa(start, end, timeout=timeout)
            added, _ = _merge_and_write(new, 'NASA API', username, path)
            cov = coverage(path)
            msg = ('%d new day%s from NASA. The reference now runs to %s; complete '
                   'months to %s.' % (added, '' if added == 1 else 's',
                                      cov.get('last_day'), cov.get('last_month_label'))
                   if added else 'NASA has no newer days yet (they usually arrive '
                                 'a few days late).')
            ok = True
    except WeatherReferenceError as exc:
        ok, added, msg = False, 0, str(exc)
    _last_try.update(at=time.time(), ok=ok, message=msg)
    return {'ok': ok, 'added': added, 'message': msg, 'coverage': coverage(path)}


def ensure_months(year_months, username=None, path=None):
    """Make sure these (year, month) pairs are in the reference when NASA has
    them: one automatic update if any is newer than the last complete month.
    Quiet and cheap when nothing is needed; not retried for RETRY_SECONDS after
    a failure. Returns the update result, or None when none was attempted."""
    cov = coverage(path)
    last = cov.get('last_month') if cov.get('available') else (1990, 12)
    today = date.today()
    wanted = [(int(y), int(m)) for y, m in year_months
              if (int(y), int(m)) > tuple(last) and (int(y), int(m)) < (today.year, today.month)]
    if not wanted:
        return None
    if _last_try['ok'] is False and time.time() - _last_try['at'] < RETRY_SECONDS:
        return None
    return update_from_nasa(username=username, path=path, timeout=30)


# ── Command line (also for a scheduled task) ─────────────────────────────────

def _main(argv):
    cmd = argv[1] if len(argv) > 1 else 'status'
    if cmd == 'update':
        r = update_from_nasa(username='scheduled task')
        print(('OK: ' if r['ok'] else 'FAILED: ') + r['message'])
        return 0 if r['ok'] else 1
    if cmd == 'load' and len(argv) > 2:
        print(load_file(argv[2], username='command line'))
        return 0
    cov = coverage()
    if not cov.get('available'):
        print('No weather reference at %s.' % DAILY_PATH)
        return 1
    print('%s\n%s to %s: %d days, %d complete months (to %s). Updated %s via %s.' % (
        cov['source'], cov['first_day'], cov['last_day'], cov['days'], cov['months'],
        cov['last_month_label'], cov.get('updated_at') or '-', cov.get('how') or '-'))
    return 0


if __name__ == '__main__':
    import sys
    sys.exit(_main(sys.argv))
