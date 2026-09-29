"""
build_rsbsa_parcels.py
----------------------
ONE-TIME, OFFLINE preparation of the RSBSA land-parcel layer for the Farm Map
and the Cropping Calendar.

SOURCE
    The Registry System for Basic Sectors in Agriculture (RSBSA) land-parcel
    shapefile for the City of Balanga (809 GPS-traced parcels, surveyed
    Aug 2025 - Jan 2026), placed locally at

        Addons DATA/RSBSA LAND PARCEL OF BALANGA/City of Balanga.shp

    THAT FOLDER IS PRIVATE AND NEVER COMMITTED (.gitignore). Each record names
    the farmer and the landowner and carries the farmer's RSBSA reference
    number. The web app and the repository are public, so none of that may
    leave this machine (Republic Act 10173, the Data Privacy Act of 2012).

OUTPUT (committed; the app reads only these)
    data/gis/rsbsa_parcels.geojson
        One feature per parcel with ONLY these properties:
          pid        a new sequential number (1..N) -- NOT the RSBSA number
          barangay   official barangay name (matches static/gis boundaries)
          crop       main crop / commodity, tidied (e.g. 'Rice', 'Eggplant')
          other_crop a second commodity on the same parcel, or null
          area_ha    verified area in hectares (declared area if unverified)
          parcel_no  1..6 -- the farmer's parcel number (the last part of the
                     RSBSA number); alone it identifies nobody
          cycles     up to three [planting month, harvest month] pairs (1-12)
          flood_yr   5 / 25 / 100 -- the most frequent flood-hazard extent
                     (static/gis/flood_*.geojson) the parcel touches, or null
        Tenure (tenant / registered owner / lessee) is deliberately NOT per
        parcel: a parcel's location plus its tenure points at a person.
    data/gis/rsbsa_summary.json
        Per-barangay totals only: parcels, hectares per crop, tenure shares.
    data/gis/barangay_neighbours.json
        {barangay: [neighbouring barangays]} from the official boundaries, for
        the Predict page's "watch the neighbours" panel.

GEOMETRY
    The parcels are GPS tracks, so many rings cross themselves or run the
    wrong way. Each shape is repaired (shapely make_valid, keeping only the
    polygon parts), simplified (~2 m) and rounded to 5 decimals (~1 m) to keep the file small. Coordinates are WGS84 per the .prj.

Requires pyshp and shapely (development only, like scripts/prepare_gis.py;
the web app itself never imports them). Re-runnable and idempotent.

    python scripts/build_rsbsa_parcels.py [path/to/City of Balanga.shp]
"""
import json
import os
import re
import sys
from collections import Counter, defaultdict

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_SOURCE = os.path.join(BASE_DIR, 'Addons DATA',
                              'RSBSA LAND PARCEL OF BALANGA', 'City of Balanga.shp')
OUT_DIR = os.path.join(BASE_DIR, 'data', 'gis')
PARCELS_OUT = os.path.join(OUT_DIR, 'rsbsa_parcels.geojson')
SUMMARY_OUT = os.path.join(OUT_DIR, 'rsbsa_summary.json')
BOUNDARIES = os.path.join(BASE_DIR, 'static', 'gis', 'balanga_barangays.geojson')
NEIGHBOURS_OUT = os.path.join(OUT_DIR, 'barangay_neighbours.json')
#: DENR / Project NOAH flood-hazard extents already in the app, most frequent
#: flood first: a parcel's flood_yr is the SHORTEST return period that
#: reaches it (5 = floods in a 5-year rain, the most exposed).
FLOOD_FILES = ((5, os.path.join(BASE_DIR, 'static', 'gis', 'flood_5yr.geojson')),
               (25, os.path.join(BASE_DIR, 'static', 'gis', 'flood_25yr.geojson')),
               (100, os.path.join(BASE_DIR, 'static', 'gis', 'flood_100yr.geojson')))
#: Barangays whose (simplified) boundaries come within ~30 m are neighbours.
NEIGHBOUR_GAP_DEG = 0.0003

SIMPLIFY_DEG = 0.00002       # ~2 m: invisible at farm-map zoom, 1/3 of the size
ROUND_DP = 5                 # ~1 m

#: The only properties allowed in the published file. tests/test_farm_map.py
#: checks the committed file against this list.
PUBLIC_PROPERTIES = ('pid', 'barangay', 'crop', 'other_crop', 'area_ha',
                     'parcel_no', 'cycles', 'flood_yr')

#: Source column names (the .dbf truncates them to 10 characters).
COL_BARANGAY = 'FARM LOCAT'
COL_CROP = 'CROP/COMMO'
COL_OTHER = 'OTHER COMM'
COL_DECLARED = 'DECLARED A'
COL_VERIFIED = 'VERIFIED A'
COL_TENURE = 'TYPE OF OW'
COL_REF = 'name'             # the RSBSA reference number; read for parcel_no only
CYCLE_COLS = (('(STANDING', '(STANDIN_1'), ('(2ND CROP)', '(2ND CRO_1'),
              ('(3RD CROP)', '(3RD CRO_1'))

#: Survey spellings -> official boundary names (static/gis/balanga_barangays).
BARANGAY_ALIASES = {
    'DANGCOL (BERNABE)': 'Dangcol (Bernabe)',
    'DONA FRANCISCA': 'Doña Francisca',
    'DOÑA FRANCISCA': 'Doña Francisca',
    'MUNTING BATANGAS': 'Munting Batangas (Cadre)',
    'PTO. RIVAS IBABA': 'Pto. Rivas Ibaba',
    'PTO. RIVAS ITAAS': 'Pto. Rivas Itaas',
}

#: RSBSA commodity labels -> short names. The three crops the system models
#: keep the exact names the rest of the app uses.
CROP_NAMES = {
    'RICE/PALAY': 'Rice',
    'MANGO': 'Mango',
    'EGGPLANT (TALONG)': 'Eggplant',
    'CORN': 'Corn',
    'COCONUT': 'Coconut',
    'CAMOTE': 'Camote',
    'BANANA': 'Banana',
    'CHILI (LABUYO)': 'Chili (labuyo)',
    'LONG CHILI': 'Long chili',
    'SQUASH (KALABASA)': 'Squash',
    'STRING BEANS - HARVESTED GREEN (SITAO)': 'String beans',
    'LIME (CALAMANSI)': 'Calamansi',
    'TOMATO (KAMATIS)': 'Tomato',
}

_MONTHS = ['JAN', 'FEB', 'MAR', 'APR', 'MAY', 'JUN', 'JUL', 'AUG', 'SEP',
           'OCT', 'NOV', 'DEC']
#: Typos actually present in the survey, mapped explicitly rather than guessed.
_MONTH_TYPOS = {'OCOTBER': 10, 'OCROBER': 10, 'DECMEBER': 12}

TENURE_NAMES = {
    'TENANT': 'Tenant',
    'REGISTERED OWNER': 'Registered owner',
    'REGISTER OWNER': 'Registered owner',
    'RO': 'Registered owner',
    'LESSE': 'Lessee',
    'LESSEE': 'Lessee',
    'OTHERS': 'Others',
}


def _text(value):
    return str(value or '').strip()


class _Record(dict):
    """A source record that finds a column whether it was saved with spaces
    ('TYPE OF OW', as the RSBSA file has it) or underscores ('TYPE_OF_OW', as
    some GIS tools write it on re-export)."""
    def get(self, key, default=None):
        if key in self:
            return self[key]
        return super().get(key.replace(' ', '_'), default)


def parse_month(value):
    """1-12 for a survey month ('JULY', 'OCT', 'SEPT', 'OCOTBER'), else None."""
    text = _text(value).upper().rstrip('.')
    if not text:
        return None
    if text in _MONTH_TYPOS:
        return _MONTH_TYPOS[text]
    if text[:3] in _MONTHS:
        return _MONTHS.index(text[:3]) + 1
    return None


def tidy_barangay(value):
    text = _text(value)
    if not text:
        return None
    upper = re.sub(r'\s+', ' ', text.upper())
    if upper in BARANGAY_ALIASES:
        return BARANGAY_ALIASES[upper]
    return ' '.join(w.capitalize() if not re.match(r'^[A-Z]+-[A-Z]+$', w)
                    else '-'.join(p.capitalize() for p in w.split('-'))
                    for w in upper.split(' '))


def tidy_crop(value):
    text = re.sub(r'\s+', ' ', _text(value).upper())
    if not text:
        return None
    return CROP_NAMES.get(text, text.capitalize())


def parcel_number(ref):
    """The farmer's parcel number: the last '-NN' part of the RSBSA number."""
    m = re.search(r'-(\d{1,2})\s*$', _text(ref))
    return int(m.group(1)) if m else None


def _repair(geom):
    """A valid (Multi)Polygon from a GPS-traced ring, or None."""
    from shapely.geometry import MultiPolygon, Polygon
    from shapely.geometry.polygon import orient
    from shapely.validation import make_valid
    if not geom.is_valid:
        geom = make_valid(geom)
    parts = []
    stack = [geom]
    while stack:
        g = stack.pop()
        if isinstance(g, Polygon):
            if not g.is_empty and g.area > 0:
                parts.append(orient(g))
        elif hasattr(g, 'geoms'):
            stack.extend(g.geoms)
    if not parts:
        return None
    out = parts[0] if len(parts) == 1 else MultiPolygon(parts)
    out = out.simplify(SIMPLIFY_DEG, preserve_topology=True)
    return out if not out.is_empty else None


def _round_coords(obj):
    if isinstance(obj, (list, tuple)):
        if obj and isinstance(obj[0], (int, float)):
            return [round(obj[0], ROUND_DP), round(obj[1], ROUND_DP)]
        return [_round_coords(o) for o in obj]
    return obj


def _boundaries():
    from shapely.geometry import shape
    with open(BOUNDARIES, encoding='utf-8') as fh:
        gj = json.load(fh)
    return [(f['properties']['name'], shape(f['geometry'])) for f in gj['features']]


def _floods():
    """[(return period, geometry)] for the flood layers that exist."""
    from shapely.geometry import shape
    out = []
    for years, path in FLOOD_FILES:
        if not os.path.isfile(path):
            continue
        with open(path, encoding='utf-8') as fh:
            gj = json.load(fh)
        for f in gj.get('features') or []:
            out.append((years, shape(f['geometry'])))
    return out


def flood_level(geom, floods):
    """The shortest return period whose flood extent the parcel touches."""
    hits = [years for years, zone in floods if zone.intersects(geom)]
    return min(hits) if hits else None


def neighbours():
    """{barangay: sorted neighbouring barangays}."""
    bounds = _boundaries()
    return {a: sorted(b for b, pb in bounds
                      if b != a and pa.buffer(NEIGHBOUR_GAP_DEG).intersects(pb))
            for a, pa in bounds}


def build(source=DEFAULT_SOURCE):
    """(features, summary, report) from the private shapefile. Writes nothing."""
    import logging
    import shapefile
    from shapely.geometry import mapping, shape

    # pyshp logs a warning for every ring traced the wrong way round; _repair
    # fixes those, so the warnings are noise here.
    logging.getLogger('shapefile').setLevel(logging.ERROR)
    reader = shapefile.Reader(os.path.splitext(source)[0], encoding='utf-8')
    boundaries = _boundaries()
    official = {name for name, _ in boundaries}
    floods = _floods()

    features, report = [], Counter()
    tenure = defaultdict(Counter)
    for sr in reader.iterShapeRecords():
        rec = _Record(sr.record.as_dict())
        geom = _repair(shape(sr.shape.__geo_interface__))
        if geom is None:
            report['dropped_empty_shape'] += 1
            continue

        barangay = tidy_barangay(rec.get(COL_BARANGAY))
        inside = next((name for name, poly in boundaries
                       if poly.contains(geom.representative_point())), None)
        if barangay not in official:
            # Blank or unrecognised location: use the boundary it lies in.
            report['barangay_from_map'] += 1
            barangay = inside
        elif inside and inside != barangay:
            report['barangay_differs_from_map'] += 1   # the survey is kept
        if barangay is None:
            report['dropped_no_barangay'] += 1
            continue

        area = rec.get(COL_VERIFIED)
        if not isinstance(area, (int, float)) or area <= 0:
            area = rec.get(COL_DECLARED)
            report['area_declared_not_verified'] += 1
        area = round(float(area), 4) if isinstance(area, (int, float)) and area > 0 else None

        cycles = []
        for plant_col, harvest_col in CYCLE_COLS:
            plant, harvest = parse_month(rec.get(plant_col)), parse_month(rec.get(harvest_col))
            if plant and harvest:
                cycles.append([plant, harvest])
            elif _text(rec.get(plant_col)) or _text(rec.get(harvest_col)):
                report['cycle_incomplete'] += 1

        features.append({
            'type': 'Feature',
            'properties': {
                'pid': len(features) + 1,
                'barangay': barangay,
                'crop': tidy_crop(rec.get(COL_CROP)) or 'Unrecorded',
                'other_crop': tidy_crop(rec.get(COL_OTHER)),
                'area_ha': area,
                'parcel_no': parcel_number(rec.get(COL_REF)),
                'cycles': cycles,
                'flood_yr': flood_level(geom, floods),
            },
            'geometry': _round_coords(mapping(geom)),
        })
        tenure[barangay][TENURE_NAMES.get(_text(rec.get(COL_TENURE)).upper(),
                                          'Unrecorded')] += 1

    summary = summarize(features, tenure)
    report['parcels'] = len(features)
    return features, summary, dict(report)


def summarize(features, tenure):
    """Per-barangay totals: the only place tenure appears."""
    by = {}
    for f in features:
        p = f['properties']
        b = by.setdefault(p['barangay'], {'parcels': 0, 'area_ha': 0.0,
                                          'crops': {}, 'tenure': {}})
        b['parcels'] += 1
        b['area_ha'] += p['area_ha'] or 0
        c = b['crops'].setdefault(p['crop'], {'parcels': 0, 'area_ha': 0.0})
        c['parcels'] += 1
        c['area_ha'] += p['area_ha'] or 0
    for name, b in by.items():
        b['area_ha'] = round(b['area_ha'], 2)
        for c in b['crops'].values():
            c['area_ha'] = round(c['area_ha'], 2)
        b['tenure'] = dict(tenure.get(name, {}))
    return {
        'source': 'RSBSA land parcels, City of Balanga (surveyed Aug 2025 - Jan 2026)',
        'barangays': dict(sorted(by.items())),
    }


def write(features, summary):
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(PARCELS_OUT, 'w', encoding='utf-8') as fh:
        json.dump({'type': 'FeatureCollection', 'features': features}, fh,
                  ensure_ascii=False, separators=(',', ':'))
    with open(SUMMARY_OUT, 'w', encoding='utf-8') as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=1)
    with open(NEIGHBOURS_OUT, 'w', encoding='utf-8') as fh:
        json.dump(neighbours(), fh, ensure_ascii=False, indent=1)


def main(argv):
    source = argv[1] if len(argv) > 1 else DEFAULT_SOURCE
    if not os.path.isfile(source):
        sys.exit('RSBSA shapefile not found: %s' % source)
    features, summary, report = build(source)
    write(features, summary)
    print('Wrote %d parcels to %s (%.0f KB)' % (
        len(features), os.path.relpath(PARCELS_OUT, BASE_DIR),
        os.path.getsize(PARCELS_OUT) / 1024))
    for key, value in sorted(report.items()):
        print('  %-28s %s' % (key, value))


if __name__ == '__main__':
    main(sys.argv)
