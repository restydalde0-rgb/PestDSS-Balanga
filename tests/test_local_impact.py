"""Local Impact card on the Predict page (app/local_impact.py).

What a prediction means for one barangay's farms: area at risk, exposure
window, official record scale, neighbours, parcels to inspect first.

A small parcel layer and neighbour file are written into tmp_path for the
unit tests; the committed layer is only read. Predictions made through the
Predict page here are deleted afterwards, and any inserted directly carry a
2031 timestamp.
"""
import json
import os
import sys

import pytest

from app import farm_parcels as fp
from app import local_impact as li
from conftest import csrf_token

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, 'scripts'))
import build_rsbsa_parcels as builder  # noqa: E402


def _square(x, y, d=0.001):
    return {'type': 'Polygon', 'coordinates': [[[x, y], [x + d, y], [x + d, y + d], [x, y + d], [x, y]]]}


def _f(pid, bgy, crop, area, cycles, flood=None, x=120.5, y=14.6):
    return {'type': 'Feature', 'geometry': _square(x, y),
            'properties': {'pid': pid, 'barangay': bgy, 'crop': crop, 'other_crop': None,
                           'area_ha': area, 'parcel_no': 1, 'cycles': cycles, 'flood_yr': flood}}


@pytest.fixture
def layer(tmp_path, monkeypatch):
    parcels = tmp_path / 'rsbsa_parcels.geojson'
    parcels.write_text(json.dumps({'type': 'FeatureCollection', 'features': [
        # Tuyo rice: four in the field in July (harvest Oct x2 by area), one not
        _f(1, 'Tuyo', 'Rice', 1.0, [[6, 10]], flood=None),
        _f(2, 'Tuyo', 'Rice', 3.0, [[7, 10]], flood=25),
        _f(3, 'Tuyo', 'Rice', 0.5, [[7, 9]], flood=5),
        _f(4, 'Tuyo', 'Rice', 2.0, [[7, 9]], flood=5),
        _f(5, 'Tuyo', 'Rice', 4.0, [[12, 3]], flood=5),       # not in the field in July
        _f(6, 'Tuyo', 'Corn', 9.0, [[7, 10]]),
        _f(7, 'Tanato', 'Mango', 0.3, [[1, 5]]),
    ]}))
    (tmp_path / 'rsbsa_summary.json').write_text(json.dumps({'source': 't', 'barangays': {}}))
    nb = tmp_path / 'barangay_neighbours.json'
    nb.write_text(json.dumps({'Tuyo': ['Tanato', 'Ibayo'], 'Tanato': ['Tuyo'], 'Ibayo': ['Tuyo']}))
    monkeypatch.setattr(fp, 'PARCELS_PATH', str(parcels))
    monkeypatch.setattr(fp, 'SUMMARY_PATH', str(tmp_path / 'rsbsa_summary.json'))
    monkeypatch.setattr(li, 'NEIGHBOURS_PATH', str(nb))
    return parcels


# ── Farms: area, exposure, inspect first ──────────────────────────────────────

class TestFarms:
    def test_area_at_risk(self, layer):
        f = li.farms('Rice', 'Tuyo', 7)
        assert f['available'] and f['parcels'] == 5 and f['area_ha'] == 10.5
        assert f['in_field_parcels'] == 4 and f['in_field_area_ha'] == 6.5
        assert f['barangay_parcels'] == 6
        assert f['pids_in_field'] == [1, 2, 3, 4]

    def test_exposure_uses_the_harvest_month_with_most_area(self, layer):
        e = li.farms('Rice', 'Tuyo', 7)['exposure']
        # Oct carries 1.0 + 3.0 ha, Sep 0.5 + 2.0 ha
        assert e == {'state': 'in_field', 'harvest_month': 10, 'months_left': 3}

    def test_exposure_across_the_new_year(self, layer):
        e = li.farms('Rice', 'Tuyo', 1)['exposure']
        assert e == {'state': 'in_field', 'harvest_month': 3, 'months_left': 2}

    def test_empty_fields_say_when_planting_resumes(self, layer):
        f = li.farms('Rice', 'Tuyo', 4)
        assert f['in_field_parcels'] == 0
        assert f['exposure'] == {'state': 'empty', 'next_planting_month': 6, 'months_until': 2}

    def test_inspect_first_flood_then_size(self, layer):
        f = li.farms('Rice', 'Tuyo', 7)
        assert [p['pid'] for p in f['inspect']] == [4, 3, 2, 1]
        assert [p['rank'] for p in f['inspect']] == [1, 2, 3, 4]
        assert f['inspect'][0]['flood_yr'] == 5 and f['inspect'][0]['harvest_month'] == 9
        assert f['inspect'][0]['centre'] == [14.6005, 120.5005]
        assert f['flood_parcels'] == 2

    def test_inspect_is_capped(self, layer, monkeypatch):
        monkeypatch.setattr(li, 'INSPECT_LIMIT', 2)
        assert len(li.farms('Rice', 'Tuyo', 7)['inspect']) == 2

    def test_barangay_without_parcels(self, layer):
        assert li.farms('Rice', 'Poblacion', 7) == {'available': False,
                                                   'reason': 'no_parcels_in_barangay'}

    def test_crop_not_grown_here(self, layer):
        f = li.farms('Eggplant', 'Tuyo', 7)
        assert f['available'] and f['reason'] == 'crop_not_grown_here'
        assert f['parcels'] == 0 and f['barangay_parcels'] == 6

    def test_no_layer(self, tmp_path, monkeypatch):
        monkeypatch.setattr(fp, 'PARCELS_PATH', str(tmp_path / 'none.geojson'))
        assert li.farms('Rice', 'Tuyo', 7) == {'available': False, 'reason': 'no_layer'}

    @pytest.mark.parametrize('a, b, n', [(7, 10, 3), (12, 3, 3), (5, 5, 0), (11, 1, 2)])
    def test_months_until(self, a, b, n):
        assert li._months_until(a, b) == n


# ── Official records ──────────────────────────────────────────────────────────

class TestPastScale:
    def test_recorded_pest(self):
        h = li.past_scale('Rice', 'Stem Borer')
        assert h['available'] and h['min_ha'] == 15.0 and h['max_ha'] == 42.0
        assert h['seasons'] == 5 and h['first_period'] == 'WS-2021'
        assert h['latest'] == {'period': 'WS-2025', 'area_has': 15.0}
        assert h['threshold'] == '2 insects / sq.m.'

    def test_never_a_share_of_the_rsbsa_area(self):
        # The RSBSA map covers registered farms only; the records cover all
        # farms. A percentage would mix the two (Eggplant came out > 100%).
        h = li.past_scale('Eggplant', 'Fruit Borer')
        assert not any('pct' in k or 'city_area' in k for k in h)

    def test_pest_without_records_names_what_is_recorded(self):
        h = li.past_scale('Rice', 'Rice Blast')
        assert not h['available'] and h['recorded_pests'] == ['Rice Bug', 'Stem Borer']


# ── Neighbours ────────────────────────────────────────────────────────────────

@pytest.fixture
def predictions(app):
    from app.db import get_db
    rows = [('Tanato', 'Rice', 7, 'Rice Blast', 'High'), ('Tanato', 'Rice', 7, 'Stem Borer', 'Low'),
            ('Tanato', 'Rice', 7, 'Rice Blast', 'Low'), ('Ibayo', 'Rice', 7, 'Leaf Folder', 'Moderate'),
            ('Tuyo', 'Rice', 7, 'Rice Blast', 'High'), ('Tanato', 'Rice', 8, 'Rice Bug', 'High')]
    conn = get_db()
    for r in rows:
        conn.execute("INSERT INTO predictions (created_at, barangay, crop_type, month, predicted_pest, "
                     "severity) VALUES ('2031-03-03 00:00:00',?,?,?,?,?)", r)
    conn.commit()
    conn.close()
    try:
        yield rows
    finally:
        conn = get_db()
        conn.execute("DELETE FROM predictions WHERE created_at = '2031-03-03 00:00:00'")
        conn.commit()
        conn.close()


class TestNeighbours:
    def test_same_crop_and_month_next_door(self, app, layer, predictions):
        with app.app_context():
            nb = li.neighbours('Rice', 'Tuyo', 7)
        assert nb['names'] == ['Tanato', 'Ibayo']                # most high-severity first
        tanato = nb['rows'][0]
        assert tanato == {'barangay': 'Tanato', 'count': 3, 'high': 1, 'top_pest': 'Rice Blast'}
        assert nb['rows'][1]['count'] == 1 and nb['rows'][1]['high'] == 0
        assert nb['here'] == {'barangay': 'Tuyo', 'count': 1, 'high': 1, 'top_pest': 'Rice Blast'}

    def test_missing_neighbour_file(self, app, layer, tmp_path, monkeypatch):
        monkeypatch.setattr(li, 'NEIGHBOURS_PATH', str(tmp_path / 'none.json'))
        with app.app_context():
            assert li.neighbours('Rice', 'Tuyo', 7)['rows'] == []


class TestBuild:
    def test_a_failing_part_does_not_break_the_rest(self, app, layer, monkeypatch):
        def boom(*a):
            raise RuntimeError('parcels unreadable')
        monkeypatch.setattr(li, 'farms', boom)
        with app.app_context():
            out = li.build('Rice', 'Tuyo', 7, 'Stem Borer', 'High')
        assert out['farms']['available'] is False and 'unreadable' in out['farms']['detail']
        assert out['history']['available'] is True


# ── Committed layers ──────────────────────────────────────────────────────────

class TestCommittedLayers:
    def test_neighbours_cover_every_barangay_and_are_mutual(self):
        with open(li.NEIGHBOURS_PATH, encoding='utf-8') as fh:
            nb = json.load(fh)
        with open(os.path.join(REPO, 'static', 'gis', 'balanga_barangays.geojson'), encoding='utf-8') as fh:
            names = {f['properties']['name'] for f in json.load(fh)['features']}
        assert set(nb) == names
        for a, others in nb.items():
            assert others and a not in others
            for b in others:
                assert a in nb[b], (a, b)

    def test_parcels_carry_flood_levels(self):
        fc = fp.parcels()
        levels = {f['properties']['flood_yr'] for f in fc['features']}
        assert levels <= {5, 25, 100, None} and 5 in levels


class TestBuilderGeometry:
    def test_flood_level_is_the_most_frequent_zone(self):
        pytest.importorskip('shapely')
        from shapely.geometry import box
        floods = [(5, box(0, 0, 1, 1)), (25, box(0, 0, 2, 2)), (100, box(0, 0, 3, 3))]
        assert builder.flood_level(box(0.5, 0.5, 0.6, 0.6), floods) == 5
        assert builder.flood_level(box(1.5, 1.5, 1.6, 1.6), floods) == 25
        assert builder.flood_level(box(2.5, 2.5, 2.6, 2.6), floods) == 100
        assert builder.flood_level(box(5, 5, 6, 6), floods) is None

    def test_neighbours_from_boundaries(self, tmp_path, monkeypatch):
        pytest.importorskip('shapely')
        path = tmp_path / 'b.geojson'
        path.write_text(json.dumps({'type': 'FeatureCollection', 'features': [
            {'type': 'Feature', 'properties': {'name': 'A'}, 'geometry': _square(0, 0, 1)},
            {'type': 'Feature', 'properties': {'name': 'B'}, 'geometry': _square(1, 0, 1)},
            {'type': 'Feature', 'properties': {'name': 'C'}, 'geometry': _square(5, 5, 1)}]}))
        monkeypatch.setattr(builder, 'BOUNDARIES', str(path))
        assert builder.neighbours() == {'A': ['B'], 'B': ['A'], 'C': []}


# ── The Predict page ──────────────────────────────────────────────────────────

FORM = dict(crop_type='Rice', barangay='Cupang Proper', month='7', temp='27.5', tempmax='30',
            tempmin='25', humidity='88', rainfall='700', growth_stage='Tillering', weather_mode='manual')


@pytest.fixture
def cleanup_predictions(app):
    from app.db import get_db
    conn = get_db()
    last = conn.execute('SELECT COALESCE(MAX(id), 0) FROM predictions').fetchone()[0]
    conn.close()
    yield
    conn = get_db()
    conn.execute('DELETE FROM predictions WHERE id > ?', (last,))
    conn.commit()
    conn.close()


def _predict(client, **kw):
    form = dict(FORM, csrf_token=csrf_token(client, '/predict'))
    form.update(kw)
    return client.post('/predict', data=form)


class TestPredictPage:
    def test_card_appears_after_a_prediction(self, staff_client, cleanup_predictions):
        r = _predict(staff_client)
        assert r.status_code == 200
        body = r.get_data(as_text=True)
        assert 'id="localImpact"' in body and 'js/predict_map.js' in body and 'leaflet.js' in body
        data = json.loads(body.split('<script type="application/json" id="liData">')[1].split('</script>')[0])
        assert data['barangay'] == 'Cupang Proper' and data['crop'] == 'Rice' and data['month'] == 7
        assert data['farms']['available'] and data['farms']['in_field_parcels'] > 0
        assert '/farm-map?barangay=Cupang+Proper&amp;crop=Rice&amp;month=7' in body

    def test_no_card_before_predicting(self, staff_client):
        body = staff_client.get('/predict').get_data(as_text=True)
        assert 'id="localImpact"' not in body and 'predict_map.js' not in body

    def test_a_local_impact_failure_never_breaks_the_prediction(self, app, staff_client, monkeypatch,
                                                                cleanup_predictions):
        from app.db import get_db
        def boom(*a, **k):
            raise RuntimeError('local impact exploded')
        monkeypatch.setattr(li, 'build', boom)
        conn = get_db()
        before = conn.execute('SELECT COUNT(*) FROM predictions').fetchone()[0]
        conn.close()
        r = _predict(staff_client)
        body = r.get_data(as_text=True)
        assert r.status_code == 200 and 'id="localImpact"' not in body
        assert 'result-recommendation' in body               # the prediction still shows
        assert 'local impact exploded' not in body           # no error surfaced
        conn = get_db()
        assert conn.execute('SELECT COUNT(*) FROM predictions').fetchone()[0] == before + 1  # still saved
        conn.close()

    def test_prediction_is_still_saved(self, app, staff_client, cleanup_predictions):
        from app.db import get_db
        conn = get_db()
        before = conn.execute("SELECT COUNT(*) FROM predictions WHERE barangay='Cupang Proper'").fetchone()[0]
        conn.close()
        _predict(staff_client)
        conn = get_db()
        after = conn.execute("SELECT COUNT(*) FROM predictions WHERE barangay='Cupang Proper'").fetchone()[0]
        conn.close()
        assert after == before + 1
