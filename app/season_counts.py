"""Counts per season, Wet (June-November) vs Dry (December-May).

The panel asked for "count per season, WS / DS". The same split feeds two
pages, each from the data it already shows:

  * Dashboard          -- the saved PREDICTIONS under the page's filters
                          (barangay, crop, date range), by the month each
                          prediction is for;
  * Crop Intelligence  -- per crop: the observation dataset's records, the
                          Agriculture Office's official outbreak records
                          (count and hectares), and the RSBSA farm crop
                          cycles, each by season.

One season rule everywhere: routes._season_of_month (6 <= month <= 11 is Wet),
which the records, the official periods and the cropping calendar all use.

READ-ONLY. Every function tolerates a missing source by reporting it absent.
"""
import os

SEASONS = ('Wet', 'Dry')
CROPS = ('Rice', 'Mango', 'Eggplant')


def _season(month):
    return 'Wet' if 6 <= int(month) <= 11 else 'Dry'


def _blank_prediction_season():
    return {'count': 0, 'High': 0, 'Moderate': 0, 'Low': 0, 'pests': {}}


def predictions(barangay='All', crop='All', date_from=None, date_to=None):
    """Saved predictions split by the season of the month they are for,
    under exactly the Dashboard's filters."""
    from app.db import get_db
    from app.routes import _dashboard_filter_sql
    where, params = _dashboard_filter_sql(barangay, crop, date_from, date_to)
    conn = get_db()
    try:
        rows = conn.execute(
            'SELECT month, severity, predicted_pest, COUNT(*) AS n FROM predictions '
            + where + ' GROUP BY month, severity, predicted_pest', params).fetchall()
    finally:
        conn.close()
    out = {s: _blank_prediction_season() for s in SEASONS}
    for r in rows:
        try:
            s = out[_season(r['month'])]
        except (TypeError, ValueError):
            continue                       # a row without a usable month
        s['count'] += r['n']
        if r['severity'] in ('High', 'Moderate', 'Low'):
            s[r['severity']] += r['n']
        pest = r['predicted_pest'] or '—'
        s['pests'][pest] = s['pests'].get(pest, 0) + r['n']
    total = sum(out[s]['count'] for s in SEASONS)
    for s in SEASONS:
        cell = out[s]
        cell['share'] = round(100.0 * cell['count'] / total) if total else 0
        cell['top_pest'] = (max(cell['pests'].items(), key=lambda kv: (kv[1], kv[0]))[0]
                            if cell['pests'] else None)
        del cell['pests']
    out['total'] = total
    return out


def _observations(crop):
    """Observation-dataset records per season, or None if the table is absent."""
    import pandas as pd
    from app import datasets as ds
    path = ds.DATASETS[crop.lower()]['path']
    if not os.path.isfile(path):
        return None
    months = pd.read_csv(path, usecols=['Month'])['Month'].dropna().astype(int)
    wet = int(((months >= 6) & (months <= 11)).sum())
    return {'Wet': wet, 'Dry': int(len(months) - wet)}


def _official(crop):
    """Official outbreak records per season: how many, and hectares affected."""
    from app import routes
    out = {s: {'records': 0, 'area_ha': 0.0} for s in SEASONS}
    for series in routes.outbreak_records_with_periods(routes.OUTBREAK_RECORDS).values():
        if series['crop'] != crop:
            continue
        for row in series['records']:
            if row.get('season') in out:
                out[row['season']]['records'] += 1
                out[row['season']]['area_ha'] += row.get('area_has') or 0
    for s in SEASONS:
        out[s]['area_ha'] = round(out[s]['area_ha'], 1)
    return out


def _farm_cycles(crop):
    """RSBSA crop cycles per season they are planted in, or None."""
    from app import farm_parcels as fp
    if not fp.available():
        return None
    seasons = fp.calendar(crop).get('seasons') or {}
    return {s: {'cycles': (seasons.get(s) or {}).get('cycles', 0),
                'area_ha': (seasons.get(s) or {}).get('area_ha', 0.0)} for s in SEASONS}


def _safe(fn, *args):
    try:
        return fn(*args)
    except Exception:                                           # noqa: BLE001
        return None


def crops():
    """Per crop: observation records, official records and farm cycles by season."""
    return [{'crop': c,
             'observations': _safe(_observations, c),
             'official': _safe(_official, c),
             'farm_cycles': _safe(_farm_cycles, c)} for c in CROPS]
