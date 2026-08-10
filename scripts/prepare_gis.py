"""
prepare_gis.py
--------------
ONE-TIME, OFFLINE GIS preparation for the Analytics Decision-Support map.

Reads the official boundary GeoJSONs + DENR/Project NOAH flood-hazard ESRI
shapefiles in ``Addons DATA/`` and emits small, web-ready GeoJSON layers into
``static/gis/`` for Leaflet to consume:

  * balanga_barangays.geojson  — 25 barangay polygons merged into one
    FeatureCollection (property ``name`` = official ADM4_EN), lightly simplified.
  * balanga_city.geojson       — the City of Balanga outline (simplified).
  * flood_5yr / flood_25yr / flood_100yr .geojson — the provincial flood-hazard
    polygons CLIPPED to the Balanga city boundary and simplified, so the browser
    receives only Balanga's flood extent rather than the whole province.

NOTHING here touches any ML model, the prediction pipeline, or any dataset used
for training. The flood layers are DECISION-SUPPORT context only — they are never
fed into a model. Coordinates are already WGS84 (EPSG:4326) per the .prj files,
so no reprojection is performed. Re-runnable and idempotent.
"""

import os
import json
import glob

import shapefile  # pyshp
from shapely.geometry import shape, mapping
from shapely.ops import unary_union
from shapely import clip_by_rect

BASE_DIR   = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADDONS_DIR = os.path.join(BASE_DIR, 'Addons DATA')
BRGY_DIR   = os.path.join(ADDONS_DIR, 'Barangays')
FLOOD_DIR  = os.path.join(ADDONS_DIR, 'bataan flood data')
OUT_DIR    = os.path.join(BASE_DIR, 'static', 'gis')

os.makedirs(OUT_DIR, exist_ok=True)

# Simplification tolerances in degrees (~111 km / deg). Barangays keep their
# shared edges readable; flood polygons are coarse decision-support context.
BRGY_TOL  = 0.00008   # ~9 m
CITY_TOL  = 0.00010   # ~11 m
FLOOD_TOL = 0.00040   # ~44 m


def _write(path, geojson_obj):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(geojson_obj, f, separators=(',', ':'))
    return os.path.getsize(path)


def _clean(geom):
    """Repair invalid geometry (self-intersections in raw gov polygons)."""
    if geom is None or geom.is_empty:
        return geom
    if not geom.is_valid:
        geom = geom.buffer(0)
    return geom


def build_barangays():
    files = sorted(glob.glob(os.path.join(BRGY_DIR, '*.geojson')))
    feats = []
    for fp in files:
        with open(fp, encoding='utf-8') as fh:
            d = json.load(fh)
        feature = (d.get('features') or [d])[0]
        props = feature.get('properties', {})
        name = props.get('ADM4_EN') or os.path.splitext(os.path.basename(fp))[0]
        geom = _clean(shape(feature['geometry']))
        geom = geom.simplify(BRGY_TOL, preserve_topology=True)
        feats.append({
            'type': 'Feature',
            'properties': {
                'name':  name,
                'pcode': props.get('ADM4_PCODE', ''),
            },
            'geometry': mapping(geom),
        })
    fc = {'type': 'FeatureCollection', 'features': feats}
    size = _write(os.path.join(OUT_DIR, 'balanga_barangays.geojson'), fc)
    print(f'  balanga_barangays.geojson  : {len(feats)} polygons, {size/1024:.0f} KB')
    return feats


def build_city():
    fp = os.path.join(ADDONS_DIR, 'City_of_Balanga_Capital.geojson')
    with open(fp, encoding='utf-8') as fh:
        d = json.load(fh)
    feature = (d.get('features') or [d])[0]
    geom = _clean(shape(feature['geometry']))
    city_full = geom                                    # keep full-res for clipping
    geom_s = geom.simplify(CITY_TOL, preserve_topology=True)
    fc = {'type': 'FeatureCollection', 'features': [{
        'type': 'Feature',
        'properties': {'name': 'City of Balanga'},
        'geometry': mapping(geom_s),
    }]}
    size = _write(os.path.join(OUT_DIR, 'balanga_city.geojson'), fc)
    print(f'  balanga_city.geojson       : {size/1024:.0f} KB')
    return city_full


def build_flood(city_geom):
    layers = {
        'flood_5yr':   'PH030800000_FH_5yr.shp',
        'flood_25yr':  'PH030800000_FH_25yr.shp',
        'flood_100yr': 'BATAAN_FH_100yr.shp',
    }
    for out_name, shp_name in layers.items():
        shp_path = os.path.join(FLOOD_DIR, shp_name)
        if not os.path.exists(shp_path):
            print(f'  ! missing {shp_name} — skipped')
            continue
        minx, miny, maxx, maxy = city_geom.bounds
        reader = shapefile.Reader(shp_path)
        parts = []
        for sr in reader.shapeRecords():
            gi = sr.shape.__geo_interface__
            if not gi or gi.get('coordinates') is None:
                continue
            g = shape(gi)
            # FAST rectangular pre-clip to the Balanga bounding box first — this
            # collapses the province-wide polygon to a tiny piece before the
            # costly validity-repair + exact boundary intersection.
            try:
                g = clip_by_rect(g, minx, miny, maxx, maxy)
            except Exception:
                pass
            if g is None or g.is_empty:
                continue
            g = _clean(g)
            if g is None or g.is_empty:
                continue
            if g.intersects(city_geom):
                parts.append(g.intersection(city_geom))
        if not parts:
            print(f'  {out_name}: no overlap with Balanga — empty layer written')
            _write(os.path.join(OUT_DIR, out_name + '.geojson'),
                   {'type': 'FeatureCollection', 'features': []})
            continue
        merged = _clean(unary_union(parts))
        merged = merged.simplify(FLOOD_TOL, preserve_topology=True)
        fc = {'type': 'FeatureCollection', 'features': [{
            'type': 'Feature',
            'properties': {'hazard': out_name},
            'geometry': mapping(merged),
        }]}
        size = _write(os.path.join(OUT_DIR, out_name + '.geojson'), fc)
        print(f'  {out_name}.geojson{" " * (18 - len(out_name))}: {size/1024:.0f} KB '
              f'(clipped to Balanga from {os.path.getsize(shp_path)/1e6:.0f} MB shp)')


if __name__ == '__main__':
    print('Preparing GIS layers -> static/gis/')
    build_barangays()
    city = build_city()
    build_flood(city)
    print('Done.')
