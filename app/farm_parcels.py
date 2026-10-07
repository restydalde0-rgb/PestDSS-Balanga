"""RSBSA land parcels for the Farm Map and the Cropping Calendar.

Reads the ANONYMISED layer scripts/build_rsbsa_parcels.py produces:

  data/gis/rsbsa_parcels.geojson  one feature per parcel (no names, no RSBSA
                                  numbers, no tenure)
  data/gis/rsbsa_summary.json     per-barangay totals, the only place tenure
                                  appears

and turns it into what the pages need: per-crop and per-barangay totals, the
cropping calendar (hectares planted, standing and harvested in each month) and
the pest context a parcel popup shows (pests usually seen per month for Rice,
Mango and Eggplant; predictions saved per barangay).

READ-ONLY, like every analytics module: nothing here writes a file, a row or a
model. Everything tolerates the layer being absent -- the page then says the
parcel data is not installed instead of failing.
"""
import json
import os
import threading

from src import paths as P

PARCELS_PATH = os.path.join(P.DATA_DIR, 'gis', 'rsbsa_parcels.geojson')
SUMMARY_PATH = os.path.join(P.DATA_DIR, 'gis', 'rsbsa_summary.json')

#: The crops the system has pest models for, in the order the app lists them.
MODELED_CROPS = ('Rice', 'Mango', 'Eggplant')
#: Which cycle a [plant, harvest] pair is, by its position in the survey. The
#: first is the crop standing in the field when the parcel was surveyed.
CYCLE_NAMES = ('1st crop', '2nd crop', '3rd crop')


def season_of_month(month):
    """Balanga's wet season is June-November, the rule the whole app uses."""
    return 'Wet' if 6 <= month <= 11 else 'Dry'

_lock = threading.Lock()
_cache = {}


def _load_json(path):
    """Parsed JSON, re-read only when the file changes. None when absent."""
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return None
    with _lock:
        hit = _cache.get(path)
        if hit and hit[0] == mtime:
            return hit[1]
    with open(path, encoding='utf-8') as fh:
        data = json.load(fh)
    with _lock:
        _cache[path] = (mtime, data)
    return data


def available():
    return os.path.isfile(PARCELS_PATH)


def parcels():
    """The parcel FeatureCollection, or None when the layer is not installed."""
    return _load_json(PARCELS_PATH)


def barangay_summary():
    data = _load_json(SUMMARY_PATH) or {}
    return data.get('barangays') or {}


def _props():
    fc = parcels() or {}
    return [f.get('properties') or {} for f in fc.get('features') or []]


# ── Months ────────────────────────────────────────────────────────────────────

def months_in_field(plant, harvest):
    """Months a crop stands in the field, planting and harvest months included.

    Wraps across the new year: planted December, harvested March -> Dec, Jan,
    Feb, Mar. Planted and harvested the same month -> just that month.
    """
    if not (1 <= plant <= 12 and 1 <= harvest <= 12):
        return []
    months, m = [plant], plant
    while m != harvest:
        m = m % 12 + 1
        months.append(m)
    return months


def in_field(props, month):
    """True when any of the parcel's crop cycles is in the field in `month`."""
    return any(month in months_in_field(p, h) for p, h in props.get('cycles') or [])


# ── Totals ────────────────────────────────────────────────────────────────────

def overview():
    """Headline numbers and per-crop totals for the page header and legend."""
    props = _props()
    crops = {}
    for p in props:
        c = crops.setdefault(p.get('crop') or 'Unrecorded',
                             {'crop': p.get('crop') or 'Unrecorded',
                              'parcels': 0, 'area_ha': 0.0})
        c['parcels'] += 1
        c['area_ha'] += p.get('area_ha') or 0
    rows = sorted(crops.values(), key=lambda c: (c['crop'] not in MODELED_CROPS,
                                                 -c['area_ha']))
    for c in rows:
        c['area_ha'] = round(c['area_ha'], 2)
        c['modeled'] = c['crop'] in MODELED_CROPS
    return {
        'available': bool(props),
        'parcels': len(props),
        'area_ha': round(sum(p.get('area_ha') or 0 for p in props), 1),
        'barangays': len({p.get('barangay') for p in props if p.get('barangay')}),
        'farmer_parcels_max': max((p.get('parcel_no') or 0 for p in props), default=0),
        'crops': rows,
    }


def barangay_rows(predictions=None):
    """One row per barangay: parcels, hectares by crop group, tenure shares and
    saved predictions. Tenure comes only from the per-barangay summary."""
    summary = barangay_summary()
    rows = []
    for name, b in summary.items():
        crops = b.get('crops') or {}
        modeled = {c: round((crops.get(c) or {}).get('area_ha', 0.0), 2)
                   for c in MODELED_CROPS}
        other = round(sum(v.get('area_ha', 0.0) for k, v in crops.items()
                          if k not in MODELED_CROPS), 2)
        tenure = b.get('tenure') or {}
        total = sum(tenure.values())
        shares = sorted(((k, round(100.0 * v / total)) for k, v in tenure.items()),
                        key=lambda kv: -kv[1]) if total else []
        preds = (predictions or {}).get(name) or {}
        rows.append({
            'barangay': name,
            'parcels': b.get('parcels', 0),
            'area_ha': b.get('area_ha', 0.0),
            'crops': modeled,
            'other_ha': other,
            'tenure': shares,
            'predictions': sum(sum(m['count'] for m in c.values())
                               for c in preds.values()),
        })
    return sorted(rows, key=lambda r: -r['area_ha'])


# ── Cropping calendar ─────────────────────────────────────────────────────────

def calendar(crop):
    """Hectares and parcels planted, standing and harvested in each month.

    Returned per cycle (1st / 2nd / 3rd crop, as the survey records them) and
    all cycles together. Lists are indexed 0..11 for January..December.
    A parcel with no complete cycle is counted in `no_dates`, not guessed.
    """
    props = [p for p in _props() if p.get('crop') == crop]

    def blank():
        return {'planted': [0.0] * 12, 'standing': [0.0] * 12,
                'harvested': [0.0] * 12,
                'planted_n': [0] * 12, 'harvested_n': [0] * 12,
                'parcels': 0, 'area_ha': 0.0}

    cycles = [blank() for _ in CYCLE_NAMES]
    total = blank()
    no_dates = 0
    # Crop cycles counted by the season they are PLANTED in (WS/DS counts).
    seasons = {'Wet': {'cycles': 0, 'area_ha': 0.0},
               'Dry': {'cycles': 0, 'area_ha': 0.0}}
    for p in props:
        area = p.get('area_ha') or 0.0
        pairs = p.get('cycles') or []
        if not pairs:
            no_dates += 1
        for i, (plant, harvest) in enumerate(pairs[:len(CYCLE_NAMES)]):
            months = months_in_field(plant, harvest)
            if not months:
                continue
            for target in (cycles[i], total):
                target['planted'][plant - 1] += area
                target['harvested'][harvest - 1] += area
                target['planted_n'][plant - 1] += 1
                target['harvested_n'][harvest - 1] += 1
                for m in months:
                    target['standing'][m - 1] += area
            cycles[i]['parcels'] += 1
            cycles[i]['area_ha'] += area
            season = seasons[season_of_month(plant)]
            season['cycles'] += 1
            season['area_ha'] += area
    total['parcels'] = len(props)
    total['area_ha'] = sum(p.get('area_ha') or 0.0 for p in props)

    def tidy(block):
        for key in ('planted', 'standing', 'harvested'):
            block[key] = [round(v, 2) for v in block[key]]
        block['area_ha'] = round(block['area_ha'], 2)
        return block

    out = [dict(tidy(c), name=CYCLE_NAMES[i]) for i, c in enumerate(cycles)
           if c['parcels']]
    tidy(total)
    peak = lambda xs: (max(range(12), key=lambda i: xs[i]) + 1) if any(xs) else None
    return {
        'crop': crop, 'parcels': len(props), 'no_dates': no_dates,
        'area_ha': total['area_ha'], 'cycles': out, 'all': total,
        'seasons': {k: {'cycles': v['cycles'], 'area_ha': round(v['area_ha'], 2)}
                    for k, v in seasons.items()},
        'peak_planting': peak(total['planted']),
        'peak_harvest': peak(total['harvested']),
    }


# ── Pest context ──────────────────────────────────────────────────────────────

def usual_pests_by_month(top=3):
    """{crop: {month: [{pest, share}]}} from each crop's observation table.

    The same "model reference data" the Outlook report labels as mostly
    generated; the Farm Map shows it with that label. A crop whose dataset is
    removed is simply absent.
    """
    import pandas as pd
    from app import datasets as ds
    out = {}
    for crop in MODELED_CROPS:
        path = ds.DATASETS[crop.lower()]['path']
        if not os.path.isfile(path):
            continue
        try:
            df = pd.read_csv(path, usecols=['Month', 'Pest'])
        except (ValueError, OSError):
            continue
        months = {}
        for month, grp in df.dropna().groupby('Month'):
            counts = grp['Pest'].value_counts()
            n = int(counts.sum())
            months[int(month)] = [{'pest': str(p), 'share': int(round(100.0 * c / n))}
                                  for p, c in counts.head(top).items()]
        out[crop] = months
    return out


def predictions_by_barangay():
    """{barangay: {crop: {month: {count, high, pests: {pest: n}}}}} for every
    saved prediction. Months are the month each prediction is FOR."""
    from app.db import get_db
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT barangay, crop_type, month, predicted_pest, severity, "
            "COUNT(*) AS n FROM predictions "
            "WHERE barangay IS NOT NULL AND barangay != '' "
            "GROUP BY barangay, crop_type, month, predicted_pest, severity"
        ).fetchall()
    finally:
        conn.close()
    out = {}
    for r in rows:
        month = r['month'] if isinstance(r['month'], int) and 1 <= r['month'] <= 12 else 0
        cell = (out.setdefault(r['barangay'], {})
                   .setdefault(r['crop_type'] or 'Unknown', {})
                   .setdefault(month, {'count': 0, 'high': 0, 'pests': {}}))
        cell['count'] += r['n']
        if r['severity'] == 'High':
            cell['high'] += r['n']
        pest = r['predicted_pest'] or 'Unknown'
        cell['pests'][pest] = cell['pests'].get(pest, 0) + r['n']
    return out


def page_context():
    """Everything the Farm Map page embeds as JSON (the parcels themselves are
    fetched separately, behind login, so the page HTML stays small)."""
    from app import mlops
    preds = predictions_by_barangay()
    return {
        # Crops the current dataset has no rows for: no pest model is active
        # for them, so the map says so instead of showing pest context.
        'no_data': [k.title() for k in mlops.crops_without_data()],
        'overview': overview(),
        'barangays': barangay_rows(preds),
        'usual': usual_pests_by_month(),
        'predictions': preds,
        'calendars': {c['crop']: calendar(c['crop'])
                      for c in overview()['crops']},
        'source': (_load_json(SUMMARY_PATH) or {}).get('source'),
    }
