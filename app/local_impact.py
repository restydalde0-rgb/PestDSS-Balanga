"""Local impact of a prediction: what it means for the farms of one barangay.

Shown on the Predict page under the prediction result, with a map. For the
crop, barangay and month of a prediction it gathers, from REAL data only:

  * area at risk     -- the crop's RSBSA parcels in that barangay, and how
                        many hectares are in the field in that month;
  * exposure window  -- how many months until those fields are usually
                        harvested (or, if they are empty that month, when
                        planting usually resumes);
  * past scale       -- the Agriculture Office's official outbreak records
                        for the predicted pest: hectares affected per season
                        (never as a share of the RSBSA area -- see past_scale);
  * neighbours       -- predictions saved for the same crop and month in the
                        barangays that share a border;
  * inspect first    -- the in-field parcels most worth checking: flood-prone
                        ones first (DENR / Project NOAH extents), then larger;
  * action threshold -- from the same official records.

WHAT IT DELIBERATELY DOES NOT DO
It never estimates damaged hectares or how long damage lasts: nothing in the
system measures damage per farm, so such a number would be invented. The
prediction itself stays barangay-level; the parcels show where it applies.

READ-ONLY and failure-tolerant: build() never raises for a data problem --
a missing layer just makes the matching part say it is not available. It is
computed AFTER the prediction exists and cannot influence it.
"""
import json
import os

from app import farm_parcels as fp
from src import paths as P

NEIGHBOURS_PATH = os.path.join(P.DATA_DIR, 'gis', 'barangay_neighbours.json')
INSPECT_LIMIT = 5


def _months_until(start, end):
    """Months from `start` forward to `end` (0 when equal), wrapping the year."""
    return (end - start) % 12


def _cycle_in_field(props, month):
    """The [plant, harvest] cycle that has the parcel in the field in `month`."""
    for plant, harvest in props.get('cycles') or []:
        if month in fp.months_in_field(plant, harvest):
            return plant, harvest
    return None


def _weighted_mode(pairs):
    """The value carrying the most weight in [(value, weight)], or None."""
    totals = {}
    for value, weight in pairs:
        totals[value] = totals.get(value, 0.0) + (weight or 0.0)
    return max(totals, key=lambda v: (totals[v], -v)) if totals else None


def _centre(geometry):
    """A label point for a parcel: the middle of its bounding box."""
    xs, ys = [], []

    def walk(c):
        if c and isinstance(c[0], (int, float)):
            xs.append(c[0])
            ys.append(c[1])
        else:
            for x in c or []:
                walk(x)
    walk((geometry or {}).get('coordinates'))
    if not xs:
        return None
    return [round((min(ys) + max(ys)) / 2, 6), round((min(xs) + max(xs)) / 2, 6)]


def farms(crop, barangay, month):
    """Area at risk, exposure window and parcels to inspect first."""
    fc = fp.parcels()
    if not fc:
        return {'available': False, 'reason': 'no_layer'}
    here = [f for f in fc.get('features') or []
            if (f.get('properties') or {}).get('barangay') == barangay]
    if not here:
        return {'available': False, 'reason': 'no_parcels_in_barangay'}
    mine = [f for f in here if f['properties'].get('crop') == crop]
    out = {
        'available': True,
        'barangay_parcels': len(here),
        'parcels': len(mine),
        'area_ha': round(sum(f['properties'].get('area_ha') or 0 for f in mine), 2),
    }
    if not mine:
        out['reason'] = 'crop_not_grown_here'
        return out

    standing, idle = [], []
    for f in mine:
        (standing if _cycle_in_field(f['properties'], month) else idle).append(f)
    out['in_field_parcels'] = len(standing)
    out['in_field_area_ha'] = round(sum(f['properties'].get('area_ha') or 0
                                        for f in standing), 2)
    out['flood_parcels'] = sum(1 for f in standing if f['properties'].get('flood_yr') == 5)

    if standing:
        harvest = _weighted_mode(
            (_cycle_in_field(f['properties'], month)[1], f['properties'].get('area_ha'))
            for f in standing)
        out['exposure'] = {'state': 'in_field', 'harvest_month': harvest,
                           'months_left': _months_until(month, harvest)}
    else:
        plants = [(p, f['properties'].get('area_ha')) for f in mine
                  for p, _h in (f['properties'].get('cycles') or [])]
        nxt = min((p for p, _w in plants), key=lambda p: _months_until(month, p),
                  default=None) if plants else None
        out['exposure'] = {'state': 'empty', 'next_planting_month': nxt,
                           'months_until': _months_until(month, nxt) if nxt else None}

    ranked = sorted(standing, key=lambda f: (
        f['properties'].get('flood_yr') or 999,
        -(f['properties'].get('area_ha') or 0),
        f['properties'].get('pid') or 0))
    out['inspect'] = []
    for rank, f in enumerate(ranked[:INSPECT_LIMIT], 1):
        p = f['properties']
        cycle = _cycle_in_field(p, month)
        out['inspect'].append({
            'rank': rank, 'pid': p.get('pid'), 'area_ha': p.get('area_ha'),
            'flood_yr': p.get('flood_yr'),
            'harvest_month': cycle[1] if cycle else None,
            'centre': _centre(f.get('geometry')),
        })
    out['pids_in_field'] = sorted(f['properties']['pid'] for f in standing)
    return out


def past_scale(crop, pest):
    """The official outbreak records for this crop and pest.

    Deliberately NOT expressed as a share of the RSBSA-mapped area: the RSBSA
    map covers registered farmers' parcels only, while the Agriculture
    Office's records count every affected farm, so the two do not share a
    denominator (Eggplant would come out above 100%).
    """
    from app import routes
    records = [r for r in routes.OUTBREAK_RECORDS.values() if r['crop'] == crop]
    match = next((r for r in records if r['pest'] == pest), None)
    if not match:
        return {'available': False, 'pest': pest,
                'recorded_pests': sorted(r['pest'] for r in records)}
    areas = [row['area_has'] for row in match['records']]
    lo, hi = min(areas), max(areas)
    return {
        'available': True, 'pest': pest,
        'seasons': len(areas), 'min_ha': lo, 'max_ha': hi,
        'latest': match['records'][-1],
        'first_period': match['records'][0]['period'],
        'threshold': match.get('population_threshold'),
    }


def neighbour_barangays(barangay):
    try:
        with open(NEIGHBOURS_PATH, encoding='utf-8') as fh:
            return json.load(fh).get(barangay) or []
    except (OSError, ValueError):
        return []


def neighbours(crop, barangay, month):
    """Predictions saved for this crop and month here and next door."""
    preds = fp.predictions_by_barangay()

    def cell(name):
        c = ((preds.get(name) or {}).get(crop) or {}).get(month)
        if not c:
            return {'barangay': name, 'count': 0, 'high': 0, 'top_pest': None}
        top = max(c['pests'].items(), key=lambda kv: (kv[1], kv[0]))[0]
        return {'barangay': name, 'count': c['count'], 'high': c['high'], 'top_pest': top}

    rows = [cell(n) for n in neighbour_barangays(barangay)]
    rows.sort(key=lambda r: (-r['high'], -r['count'], r['barangay']))
    return {'names': [r['barangay'] for r in rows], 'rows': rows,
            'here': cell(barangay)}


def _safely(fn, *args):
    try:
        return fn(*args)
    except Exception as exc:                                    # noqa: BLE001
        return {'available': False, 'reason': 'error', 'detail': str(exc)}


def build(crop, barangay, month, pest, severity):
    """Everything the Predict page's Local Impact card shows."""
    return {
        'crop': crop, 'barangay': barangay, 'month': month,
        'pest': pest, 'severity': severity,
        'farms': _safely(farms, crop, barangay, month),
        'history': _safely(past_scale, crop, pest),
        'neighbours': _safely(neighbours, crop, barangay, month),
        'layer': fp.available(),
    }
