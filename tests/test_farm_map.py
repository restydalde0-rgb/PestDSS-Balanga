"""Farm Map & Cropping Calendar (RSBSA land parcels).

Covers the offline builder (scripts/build_rsbsa_parcels.py), the committed
anonymised layer, app/farm_parcels.py and the two routes.

PRIVACY is the first block on purpose: the RSBSA source names every farmer
and landowner, and the web app and repository are public. The committed files
must carry only the fields the builder whitelists.

The builder tests use a tiny shapefile written into tmp_path with made-up
names; the real RSBSA file is never read here (it is not in the repository).
Predictions are inserted into the throw-away test database with a 2031
timestamp and removed afterwards.
"""
import gzip
import json
import os
import re
import shutil
import subprocess
import sys

import pytest

from app import farm_parcels as fp

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, 'scripts'))
import build_rsbsa_parcels as builder  # noqa: E402

COMMITTED_PARCELS = os.path.join(REPO, 'data', 'gis', 'rsbsa_parcels.geojson')
COMMITTED_SUMMARY = os.path.join(REPO, 'data', 'gis', 'rsbsa_summary.json')
#: An RSBSA reference number: region-province-city-barangay-farmer-parcel.
RSBSA_REF = re.compile(r'\d{2,3}-\d{2,3}-\d{2}-\d{3}-[0-9A-Z]{6}')


# ── Privacy of the committed data ─────────────────────────────────────────────

class TestCommittedDataIsAnonymous:
    def test_parcels_carry_only_whitelisted_fields(self):
        with open(COMMITTED_PARCELS, encoding='utf-8') as fh:
            gj = json.load(fh)
        assert len(gj['features']) > 0
        for f in gj['features']:
            assert set(f['properties']) == set(builder.PUBLIC_PROPERTIES)

    def test_no_rsbsa_numbers_anywhere(self):
        for path in (COMMITTED_PARCELS, COMMITTED_SUMMARY):
            with open(path, encoding='utf-8') as fh:
                assert not RSBSA_REF.search(fh.read()), path

    def test_parcel_ids_are_new_sequential_numbers(self):
        with open(COMMITTED_PARCELS, encoding='utf-8') as fh:
            gj = json.load(fh)
        pids = [f['properties']['pid'] for f in gj['features']]
        assert pids == list(range(1, len(pids) + 1))
        assert {f['properties']['parcel_no'] for f in gj['features']} <= set(range(1, 10)) | {None}

    def test_tenure_is_only_in_barangay_totals(self):
        with open(COMMITTED_SUMMARY, encoding='utf-8') as fh:
            summary = json.load(fh)
        assert set(summary) == {'source', 'barangays'}
        for b in summary['barangays'].values():
            assert set(b) == {'parcels', 'area_ha', 'crops', 'tenure'}
            assert all(isinstance(v, int) for v in b['tenure'].values())

    def test_private_source_is_git_ignored(self):
        git = shutil.which('git')
        if not git or not os.path.isdir(os.path.join(REPO, '.git')):
            pytest.skip('not a git checkout')
        for path in ('Addons DATA/RSBSA LAND PARCEL OF BALANGA/City of Balanga.shp',
                     'Addons DATA/RSBSA LAND PARCEL OF BALANGA/City of Balanga.dbf',
                     'RSBSA_LAND_PARCEL_OF_BALANGA.zip'):
            proc = subprocess.run([git, 'check-ignore', '-q', path], cwd=REPO)
            assert proc.returncode == 0, path

    def test_layer_is_not_in_the_public_static_folder(self):
        assert not os.path.exists(os.path.join(REPO, 'static', 'gis', 'rsbsa_parcels.geojson'))
        assert fp.PARCELS_PATH == COMMITTED_PARCELS


# ── The builder ───────────────────────────────────────────────────────────────

class TestBuilderHelpers:
    @pytest.mark.parametrize('text, month', [
        ('JULY', 7), ('OCT', 10), ('SEPT', 9), ('OCOTBER', 10), ('OCROBER', 10),
        ('DECMEBER', 12), (' december ', 12), ('', None), (None, None), ('SOON', None),
    ])
    def test_parse_month(self, text, month):
        assert builder.parse_month(text) == month

    @pytest.mark.parametrize('raw, name', [
        ('CUPANG PROPER', 'Cupang Proper'), ('CABOG-CABOG', 'Cabog-Cabog'),
        ('DANGCOL (BERNABE)', 'Dangcol (Bernabe)'), ('DONA FRANCISCA', 'Doña Francisca'),
        ('', None),
    ])
    def test_tidy_barangay(self, raw, name):
        assert builder.tidy_barangay(raw) == name

    def test_tidy_crop_keeps_the_app_crop_names(self):
        assert builder.tidy_crop('RICE/PALAY') == 'Rice'
        assert builder.tidy_crop('EGGPLANT (TALONG)') == 'Eggplant'
        assert builder.tidy_crop('MANGO') == 'Mango'
        assert builder.tidy_crop('') is None

    def test_parcel_number_is_the_last_part_only(self):
        assert builder.parcel_number('03-08-03-012-000123-06') == 6
        assert builder.parcel_number('nothing') is None


FAKE_NAMES = ('ZZTESTLASTNAME', 'ZZTESTFIRSTNAME', 'ZZTESTOWNER')


@pytest.fixture
def fake_rsbsa(tmp_path, monkeypatch):
    """A three-parcel shapefile shaped like the RSBSA one, with fake people."""
    shapefile = pytest.importorskip('shapefile')
    pytest.importorskip('shapely')
    # One square "barangay" so the tests don't depend on the real boundaries.
    bounds = tmp_path / 'barangays.geojson'
    bounds.write_text(json.dumps({'type': 'FeatureCollection', 'features': [{
        'type': 'Feature', 'properties': {'name': 'Cupang Proper'},
        'geometry': {'type': 'Polygon', 'coordinates': [[[120.0, 14.0], [120.1, 14.0],
                                                         [120.1, 14.1], [120.0, 14.1],
                                                         [120.0, 14.0]]]}}]}))
    monkeypatch.setattr(builder, 'BOUNDARIES', str(bounds))

    base = str(tmp_path / 'City of Balanga')
    w = shapefile.Writer(base, shapeType=shapefile.POLYGON, encoding='utf-8')
    for name in ('name', 'LAST NAME', 'FIRST NAME', 'MIDDLE NAM', 'LAND OWNER',
                 'TYPE OF OW', 'CROP/COMMO', 'OTHER COMM', 'FARM LOCAT',
                 '(STANDING', '(STANDIN_1', '(2ND CROP)', '(2ND CRO_1',
                 '(3RD CROP)', '(3RD CRO_1'):
        w.field(name, 'C', size=100)
    w.field('DECLARED A', 'N', size=24, decimal=6)
    w.field('VERIFIED A', 'N', size=24, decimal=6)

    def square(x, y, d=0.001):
        return [[[x, y], [x, y + d], [x + d, y + d], [x + d, y], [x, y]]]
    # 1: normal rice parcel, two cycles, typo month
    w.poly(square(120.01, 14.01))
    w.record('03-08-03-012-000111-01', FAKE_NAMES[0], FAKE_NAMES[1], 'X', FAKE_NAMES[2],
             'TENANT', 'RICE/PALAY', '', 'CUPANG PROPER',
             'JULY', 'OCOTBER', 'DECEMBER', 'MARCH', '', '', 1.1, 1.0)
    # 2: self-crossing "bow-tie" ring, blank barangay (taken from the map),
    #    no verified area (declared used)
    w.poly([[[120.02, 14.02], [120.03, 14.03], [120.03, 14.02], [120.02, 14.03], [120.02, 14.02]]])
    w.record('03-08-03-012-000222-06', FAKE_NAMES[0], FAKE_NAMES[1], '', '',
             'REGISTERED OWNER', 'EGGPLANT (TALONG)', 'CAMOTE', '',
             'JANUARY', 'APRIL', '', '', '', '', 0.5, 0)
    # 3: mango with an incomplete cycle
    w.poly(square(120.05, 14.05))
    w.record('03-08-03-012-000333-02', FAKE_NAMES[0], FAKE_NAMES[1], '', FAKE_NAMES[2],
             'LESSE', 'MANGO', '', 'CUPANG PROPER', 'DECEMBER', '', '', '', '', '', 0.3, 0.25)
    w.close()
    return base + '.shp'


class TestBuilder:
    def test_output_has_no_people_and_only_public_fields(self, fake_rsbsa):
        features, summary, _report = builder.build(fake_rsbsa)
        text = json.dumps([features, summary])
        for name in FAKE_NAMES:
            assert name not in text
        assert '000111' not in text and '000222' not in text
        for f in features:
            assert tuple(f['properties']) == builder.PUBLIC_PROPERTIES

    def test_fields_are_parsed(self, fake_rsbsa):
        features, _summary, report = builder.build(fake_rsbsa)
        p = [f['properties'] for f in features]
        assert [x['pid'] for x in p] == [1, 2, 3]
        assert p[0]['crop'] == 'Rice' and p[0]['cycles'] == [[7, 10], [12, 3]]
        assert p[0]['area_ha'] == 1.0 and p[0]['parcel_no'] == 1
        assert p[1]['crop'] == 'Eggplant' and p[1]['other_crop'] == 'Camote'
        assert p[1]['barangay'] == 'Cupang Proper'          # from the map
        assert p[1]['area_ha'] == 0.5                        # declared, not verified
        assert p[1]['parcel_no'] == 6
        assert p[2]['cycles'] == []                          # incomplete cycle dropped
        assert report['barangay_from_map'] == 1
        assert report['cycle_incomplete'] == 1

    def test_self_crossing_ring_is_repaired(self, fake_rsbsa):
        from shapely.geometry import shape
        features, _s, _r = builder.build(fake_rsbsa)
        geom = shape(features[1]['geometry'])
        assert geom.is_valid and geom.area > 0

    def test_tenure_goes_to_the_summary_as_counts(self, fake_rsbsa):
        _f, summary, _r = builder.build(fake_rsbsa)
        b = summary['barangays']['Cupang Proper']
        assert b['tenure'] == {'Tenant': 1, 'Registered owner': 1, 'Lessee': 1}
        assert b['parcels'] == 3
        assert b['crops']['Rice'] == {'parcels': 1, 'area_ha': 1.0}


# ── farm_parcels ──────────────────────────────────────────────────────────────

def _feature(pid, barangay, crop, area, cycles, other=None, parcel_no=1):
    return {'type': 'Feature', 'geometry': None, 'properties': {
        'pid': pid, 'barangay': barangay, 'crop': crop, 'other_crop': other,
        'area_ha': area, 'parcel_no': parcel_no, 'cycles': cycles}}


@pytest.fixture
def sample_layer(tmp_path, monkeypatch):
    parcels = tmp_path / 'rsbsa_parcels.geojson'
    summary = tmp_path / 'rsbsa_summary.json'
    parcels.write_text(json.dumps({'type': 'FeatureCollection', 'features': [
        _feature(1, 'Tuyo', 'Rice', 2.0, [[7, 10], [12, 3]]),
        _feature(2, 'Tuyo', 'Rice', 1.0, [[6, 10]]),
        _feature(3, 'Tanato', 'Rice', 0.5, []),
        _feature(4, 'Tanato', 'Corn', 3.0, [[8, 12]]),
        _feature(5, 'Tanato', 'Mango', 0.25, [[1, 5]]),
    ]}))
    summary.write_text(json.dumps({'source': 'test', 'barangays': {
        'Tuyo': {'parcels': 2, 'area_ha': 3.0, 'crops': {'Rice': {'parcels': 2, 'area_ha': 3.0}},
                 'tenure': {'Tenant': 3, 'Registered owner': 1}},
        'Tanato': {'parcels': 3, 'area_ha': 3.75,
                   'crops': {'Rice': {'parcels': 1, 'area_ha': 0.5},
                             'Corn': {'parcels': 1, 'area_ha': 3.0},
                             'Mango': {'parcels': 1, 'area_ha': 0.25}},
                   'tenure': {'Others': 2}},
    }}))
    monkeypatch.setattr(fp, 'PARCELS_PATH', str(parcels))
    monkeypatch.setattr(fp, 'SUMMARY_PATH', str(summary))
    return parcels


class TestMonths:
    @pytest.mark.parametrize('plant, harvest, months', [
        (7, 10, [7, 8, 9, 10]), (12, 3, [12, 1, 2, 3]), (5, 5, [5]),
        (0, 3, []), (3, 13, []),
    ])
    def test_months_in_field(self, plant, harvest, months):
        assert fp.months_in_field(plant, harvest) == months

    def test_page_script_uses_the_same_rule(self):
        node = shutil.which('node')
        if not node:
            pytest.skip('node is not installed')
        js = open(os.path.join(REPO, 'static', 'js', 'farm_map.js'), encoding='utf-8').read()
        fn = re.search(r'function monthsInField\(p, h\) \{.*?\n  \}', js, re.S).group(0)
        cases = [[7, 10], [12, 3], [5, 5], [0, 3], [11, 2]]
        prog = fn + '\nprocess.stdout.write(JSON.stringify(%s.map(c => monthsInField(c[0], c[1]))));' % json.dumps(cases)
        out = subprocess.run([node, '-e', prog], capture_output=True, text=True, timeout=30)
        assert out.returncode == 0, out.stderr
        assert json.loads(out.stdout) == [fp.months_in_field(*c) for c in cases]

    def test_season_rule_matches_the_app(self):
        assert [fp.season_of_month(m) for m in range(1, 13)] == (
            ['Dry'] * 5 + ['Wet'] * 6 + ['Dry'])

    def test_in_field(self):
        assert fp.in_field({'cycles': [[12, 3]]}, 1)
        assert not fp.in_field({'cycles': [[12, 3]]}, 6)
        assert not fp.in_field({'cycles': []}, 1)


class TestNumbers:
    def test_overview(self, sample_layer):
        ov = fp.overview()
        assert ov['parcels'] == 5 and ov['area_ha'] == 6.8 and ov['barangays'] == 2
        assert [c['crop'] for c in ov['crops']] == ['Rice', 'Mango', 'Corn']
        assert ov['crops'][0]['modeled'] and not ov['crops'][2]['modeled']

    def test_calendar(self, sample_layer):
        cal = fp.calendar('Rice')
        assert cal['parcels'] == 3 and cal['no_dates'] == 1
        allc = cal['all']
        assert allc['planted'][6] == 2.0 and allc['planted'][5] == 1.0     # Jul, Jun
        assert allc['harvested'][9] == 3.0                                 # Oct
        assert allc['standing'][0] == 2.0                                  # Jan: Dec->Mar cycle
        assert allc['standing'][7] == 3.0                                  # Aug: both 1st crops
        assert allc['standing'][4] == 0.0                                  # May: nothing
        assert [c['name'] for c in cal['cycles']] == ['1st crop', '2nd crop']
        assert cal['cycles'][1]['standing'][11] == 2.0
        assert cal['peak_harvest'] == 10

    def test_seasons_count_cycles_by_planting_month(self, sample_layer):
        s = fp.calendar('Rice')['seasons']
        assert s['Wet'] == {'cycles': 2, 'area_ha': 3.0}      # planted Jul and Jun
        assert s['Dry'] == {'cycles': 1, 'area_ha': 2.0}      # planted Dec

    def test_barangay_rows_and_tenure_shares(self, sample_layer):
        rows = {r['barangay']: r for r in fp.barangay_rows()}
        assert rows['Tuyo']['tenure'] == [('Tenant', 75), ('Registered owner', 25)]
        assert rows['Tanato']['crops'] == {'Rice': 0.5, 'Mango': 0.25, 'Eggplant': 0.0}
        assert rows['Tanato']['other_ha'] == 3.0

    def test_absent_layer(self, tmp_path, monkeypatch):
        monkeypatch.setattr(fp, 'PARCELS_PATH', str(tmp_path / 'none.geojson'))
        monkeypatch.setattr(fp, 'SUMMARY_PATH', str(tmp_path / 'none.json'))
        assert not fp.available()
        assert fp.overview()['parcels'] == 0
        assert fp.calendar('Rice')['parcels'] == 0


@pytest.fixture
def saved_predictions(app):
    from app.db import get_db
    rows = [('Tuyo', 'Rice', 7, 'Rice Blast', 'High'), ('Tuyo', 'Rice', 7, 'Rice Blast', 'Low'),
            ('Tuyo', 'Rice', 10, 'Stem Borer', 'High'), ('Tanato', 'Mango', 1, 'Anthracnose', 'Moderate')]
    conn = get_db()
    for r in rows:
        conn.execute("INSERT INTO predictions (created_at, barangay, crop_type, month, "
                     "predicted_pest, severity) VALUES ('2031-02-02 00:00:00',?,?,?,?,?)", r)
    conn.commit()
    conn.close()
    try:
        yield rows
    finally:
        conn = get_db()
        conn.execute("DELETE FROM predictions WHERE created_at = '2031-02-02 00:00:00'")
        conn.commit()
        conn.close()


class TestPredictionContext:
    def test_grouped_by_barangay_crop_month(self, app, saved_predictions):
        with app.app_context():
            preds = fp.predictions_by_barangay()
        tuyo = preds['Tuyo']['Rice']
        assert tuyo[7] == {'count': 2, 'high': 1, 'pests': {'Rice Blast': 2}}
        assert tuyo[10]['high'] == 1
        assert preds['Tanato']['Mango'][1] == {'count': 1, 'high': 0,       # Moderate is not high
                                               'pests': {'Anthracnose': 1}}

    def test_barangay_rows_count_predictions(self, app, sample_layer, saved_predictions):
        with app.app_context():
            rows = {r['barangay']: r for r in fp.barangay_rows(fp.predictions_by_barangay())}
        assert rows['Tuyo']['predictions'] == 3 and rows['Tanato']['predictions'] == 1

    def test_usual_pests_are_per_crop_and_month(self, app):
        with app.app_context():
            usual = fp.usual_pests_by_month()
        assert set(usual) <= set(fp.MODELED_CROPS)
        for months in usual.values():
            for tops in months.values():
                assert 1 <= len(tops) <= 3
                assert all(0 <= t['share'] <= 100 for t in tops)


# ── Pages ─────────────────────────────────────────────────────────────────────

class TestPages:
    def test_staff_page(self, staff_client):
        r = staff_client.get('/farm-map')
        assert r.status_code == 200
        body = r.get_data(as_text=True)
        assert 'id="farmMap"' in body and 'id="calTable"' in body
        assert '/farm-map/parcels.geojson' in body
        assert 'data-i18n="nav-farm"' in body
        assert 'Cupang Proper' in body                       # barangay table
        assert not RSBSA_REF.search(body)

    def test_flood_overlays_moved_here(self, staff_client):
        body = staff_client.get('/farm-map').get_data(as_text=True)
        for years in (5, 25, 100):
            assert 'id="fmFlood%d" data-years="%d"' % (years, years) in body
            assert '/static/gis/flood_%dyr.geojson' % years in body
        assert 'id="fmFloodNote"' in body

    def test_page_without_the_layer_says_so(self, staff_client, tmp_path, monkeypatch):
        monkeypatch.setattr(fp, 'PARCELS_PATH', str(tmp_path / 'none.geojson'))
        monkeypatch.setattr(fp, 'SUMMARY_PATH', str(tmp_path / 'none.json'))
        r = staff_client.get('/farm-map')
        assert r.status_code == 200
        body = r.get_data(as_text=True)
        assert 'data-i18n="fm-missing"' in body and 'id="farmMap"' not in body

    def test_parcels_are_gzipped_behind_login(self, staff_client):
        r = staff_client.get('/farm-map/parcels.geojson', headers={'Accept-Encoding': 'gzip'})
        assert r.status_code == 200
        assert r.headers['Content-Encoding'] == 'gzip'
        with open(COMMITTED_PARCELS, 'rb') as fh:
            assert gzip.decompress(r.data) == fh.read()
        etag = r.headers['ETag']
        again = staff_client.get('/farm-map/parcels.geojson', headers={'If-None-Match': etag})
        assert again.status_code == 304

    def test_parcels_without_gzip(self, staff_client):
        r = staff_client.get('/farm-map/parcels.geojson', headers={'Accept-Encoding': 'identity'})
        assert r.status_code == 200 and 'Content-Encoding' not in r.headers
        assert json.loads(r.data)['type'] == 'FeatureCollection'

    def test_missing_layer_is_404(self, staff_client, tmp_path, monkeypatch):
        monkeypatch.setattr(fp, 'PARCELS_PATH', str(tmp_path / 'none.geojson'))
        assert staff_client.get('/farm-map/parcels.geojson').status_code == 404

    @pytest.mark.parametrize('url', ['/farm-map', '/farm-map/parcels.geojson'])
    def test_signed_out_visitors_are_sent_to_login(self, anon_client, url):
        r = anon_client.get(url)
        assert r.status_code == 302 and '/login' in r.location
