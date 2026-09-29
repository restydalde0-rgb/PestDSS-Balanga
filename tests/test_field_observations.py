"""Field observations: the blank form, the entry page, and "Add to training
data" (app/field_observations.py, app/field_form_pdf.py).

"Add to training data" writes to a crop dataset, so EVERY test in this file
runs against copies (the autouse fixture below): all three crop datasets, the
backup folder and the status files are redirected into tmp_path. It is autouse
on purpose -- an earlier version sandboxed only the tests that were meant to
write, and a mutation check that removed the admin guard let a "staff cannot
add" test write a row into the real Rice table. Structural beats remembered.
"""
import io
import shutil

import pandas as pd
import pytest

from app import field_observations as fo
from conftest import csrf_token

GOOD = {
    'crop': 'Rice', 'observed_on': '2024-07-15', 'barangay': 'Tuyo', 'parcel_pid': '576',
    'growth_stage': 'Tillering', 'pest': 'Stem Borer', 'severity': 'High',
    'count_value': '3', 'count_unit': 'sq.m', 'area_ha': '1.5',
    'action_taken': 'Informed the farmer', 'notes': '',
}
WEATHER = {'temp': '27.5', 'tempmax': '30.1', 'tempmin': '24.9', 'humidity': '88', 'rainfall': '640'}


@pytest.fixture
def clean_table(app):
    from app.db import get_db
    yield
    conn = get_db()
    conn.execute('DELETE FROM field_observations')
    conn.commit()
    conn.close()


@pytest.fixture(autouse=True)
def _sandbox_all_crops(tmp_path, monkeypatch):
    """Every test here writes, if at all, only to private copies."""
    from app import cache_invalidation as ci
    from app import datasets as ds
    copies = {}
    for key in ('rice', 'mango', 'eggplant'):
        live = ds.DATASETS[key]['path']
        copy = tmp_path / ('%s.csv' % key)
        shutil.copy2(live, copy)
        monkeypatch.setitem(ds.DATASETS[key], 'path', str(copy))
        copies[key] = copy
    monkeypatch.setattr(ds, 'BACKUP_ROOT', str(tmp_path / 'backups'))
    monkeypatch.setattr(ds, 'STATE_DIR', str(tmp_path / 'state'))
    try:
        yield copies
    finally:
        ci.clear_analytics_caches()


@pytest.fixture
def sandbox_rice(_sandbox_all_crops):
    return _sandbox_all_crops['rice']


# ── Validation ────────────────────────────────────────────────────────────────

class TestValidate:
    def test_good_observation(self):
        c = fo.validate(GOOD)
        assert c['crop'] == 'Rice' and c['parcel_pid'] == 576 and c['count_value'] == 3.0
        assert c['temp'] is None                               # weather left blank

    @pytest.mark.parametrize('field, value, message', [
        ('crop', 'Corn', 'crop'),
        ('observed_on', '2099-01-01', 'future'),
        ('observed_on', 'yesterday', 'date'),
        ('barangay', 'Atlantis', 'barangay'),
        ('growth_stage', 'Fruiting', 'growth stage'),          # a mango stage, not rice
        ('pest', 'Anthracnose', 'pest'),                       # a mango disease
        ('severity', 'Extreme', 'severe'),
        ('parcel_pid', '03-08-03-012-000111-01', 'whole number'),   # an RSBSA number
        ('area_ha', '-2', 'between'),
        ('count_value', 'many', 'number'),
    ])
    def test_rejects(self, field, value, message):
        with pytest.raises(fo.ObservationError) as err:
            fo.validate(dict(GOOD, **{field: value}))
        assert message in str(err.value).lower()

    def test_weather_is_all_or_nothing(self):
        with pytest.raises(fo.ObservationError, match='all five'):
            fo.validate(dict(GOOD, temp='27'))
        c = fo.validate(dict(GOOD, **WEATHER))
        assert c['rainfall'] == 640.0

    def test_weather_sanity(self):
        with pytest.raises(fo.ObservationError, match='Maximum temperature'):
            fo.validate(dict(GOOD, **dict(WEATHER, tempmax='20')))

    def test_options_follow_the_crop(self):
        mango = fo.options('Mango')
        assert 'Anthracnose' in mango['pests'] and 'Flowering' in mango['stages']
        assert fo.options('Rice')['thresholds']['Stem Borer'] == '2 insects / sq.m.'


# ── Weather source ────────────────────────────────────────────────────────────

class TestWeather:
    def test_entered_weather_wins(self):
        w, src = fo.weather_for(dict(fo.validate(dict(GOOD, **WEATHER))))
        assert src == 'entered' and w['humidity'] == 88.0

    def test_historical_month_is_used_when_covered(self):
        w, src = fo.weather_for(fo.validate(GOOD))                 # July 2024
        assert src == 'historical' and all(w[f] is not None for f in fo.WEATHER_FIELDS)

    def test_uncovered_month_has_no_weather(self, monkeypatch):
        monkeypatch.setattr(fo, '_historical_weather', lambda d: None)
        assert fo.weather_for(fo.validate(GOOD)) == (None, None)


# ── Add to training data ──────────────────────────────────────────────────────

class TestAddToDataset:
    def test_lands_as_a_real_record(self, app, clean_table, sandbox_rice):
        obs_id = fo.save(fo.validate(dict(GOOD, **WEATHER)), 'staff1')
        before = len(pd.read_csv(sandbox_rice))
        with app.app_context():
            ok, msg = fo.add_to_dataset(obs_id, 'admin')
        assert ok, msg
        df = pd.read_csv(sandbox_rice)
        assert len(df) == before + 1
        row = df.iloc[-1]
        assert row['Pest'] == 'Stem Borer' and row['Growth_Stage'] == 'Tillering'
        assert int(row['Year']) == 2024 and int(row['Month']) == 7
        assert int(row['severity']) == 2 and int(row['is_real']) == 1
        assert row['label_source'] == 'real_record'
        assert row['source'] == fo.SOURCE
        assert float(row['rainfall']) == 640.0 and float(row['Area_Affected']) == 1.5
        assert fo.get(obs_id)['added_by'] == 'admin'

    def test_only_once(self, app, clean_table, sandbox_rice):
        obs_id = fo.save(fo.validate(dict(GOOD, **WEATHER)), 'staff1')
        with app.app_context():
            assert fo.add_to_dataset(obs_id, 'admin')[0]
            ok, msg = fo.add_to_dataset(obs_id, 'admin')
        assert not ok and 'already' in msg
        assert int(pd.read_csv(sandbox_rice)['source'].eq(fo.SOURCE).sum()) == 1

    def test_refused_without_weather(self, app, clean_table, sandbox_rice, monkeypatch):
        monkeypatch.setattr(fo, '_historical_weather', lambda d: None)
        obs_id = fo.save(fo.validate(GOOD), 'staff1')
        before = pd.read_csv(sandbox_rice).shape
        with app.app_context():
            ok, msg = fo.add_to_dataset(obs_id, 'admin')
        assert not ok and 'No weather' in msg
        assert pd.read_csv(sandbox_rice).shape == before

    def test_weather_can_be_filled_in_later(self, app, clean_table, sandbox_rice, monkeypatch):
        monkeypatch.setattr(fo, '_historical_weather', lambda d: None)
        obs_id = fo.save(fo.validate(GOOD), 'staff1')
        assert fo.update_weather(obs_id, WEATHER)
        with app.app_context():
            assert fo.add_to_dataset(obs_id, 'admin')[0]
        assert not fo.update_weather(obs_id, WEATHER)          # locked once added


# ── Blank form ────────────────────────────────────────────────────────────────

class TestBlankForm:
    def test_pdf_lists_the_crop_and_asks_for_no_names(self):
        pypdf = pytest.importorskip('pypdf')
        from app import field_form_pdf
        data = field_form_pdf.render(fo.options('Eggplant'))
        assert data[:4] == b'%PDF'
        text = ' '.join(' '.join(p.extract_text() for p in pypdf.PdfReader(io.BytesIO(data)).pages).split())
        for needle in ('Field Observation Form', 'Eggplant', 'Fruit Borer', 'Flowering',
                       'act at 6 larvae / plant', 'Farm Map parcel'):
            assert needle in text, needle
        assert "Do not write the farmer's name or RSBSA number" in text
        assert len(pypdf.PdfReader(io.BytesIO(data)).pages) == 1


# ── Pages ─────────────────────────────────────────────────────────────────────

def _post(client, **kw):
    data = dict(GOOD, csrf_token=csrf_token(client, '/field-observations'))
    data.update(kw)
    return client.post('/field-observations', data=data)


class TestPages:
    def test_staff_can_record_and_see_it(self, staff_client, clean_table):
        r = _post(staff_client)
        assert r.status_code == 302 and r.location.endswith('#obsList')
        html = staff_client.get('/field-observations').get_data(as_text=True)
        assert 'Stem Borer' in html and '#576' in html
        rows = fo.recent()
        assert rows[0]['observer'] == 'staff1'
        assert 'Add to training data' not in html.split('id="obsList"')[1]   # staff can't

    def test_invalid_input_keeps_the_form(self, staff_client, clean_table):
        r = _post(staff_client, pest='Anthracnose')
        html = r.get_data(as_text=True)
        assert r.status_code == 200 and 'Choose the pest' in html
        assert 'value="576"' in html                           # what was typed stays
        assert fo.counts()['total'] == 0

    def test_staff_cannot_add_to_training(self, staff_client, clean_table):
        obs_id = fo.save(fo.validate(GOOD), 'staff1')
        r = staff_client.post('/field-observations/%d/add' % obs_id,
                              data={'csrf_token': csrf_token(staff_client, '/field-observations')})
        assert r.status_code == 403
        assert fo.get(obs_id)['added_to_dataset_at'] is None

    def test_admin_adds_to_training(self, admin_client, clean_table, sandbox_rice):
        obs_id = fo.save(fo.validate(dict(GOOD, **WEATHER)), 'staff1')
        before = len(pd.read_csv(sandbox_rice))
        r = admin_client.post('/field-observations/%d/add' % obs_id,
                              data={'csrf_token': admin_client.csrf}, follow_redirects=True)
        assert 'Retrain the Rice model' in r.get_data(as_text=True)
        assert len(pd.read_csv(sandbox_rice)) == before + 1

    def test_blank_form_download(self, staff_client):
        r = staff_client.get('/field-observations/form/mango.pdf')
        assert r.status_code == 200 and r.data[:4] == b'%PDF'
        assert 'Field_Observation_Form_Mango.pdf' in r.headers['Content-Disposition']
        assert staff_client.get('/field-observations/form/corn.pdf').status_code == 404

    def test_csv_export(self, staff_client, clean_table):
        fo.save(fo.validate(GOOD), 'staff1')
        r = staff_client.get('/field-observations.csv')
        lines = r.get_data(as_text=True).splitlines()
        assert lines[0].startswith('id,observed_on,crop,barangay,parcel_pid')
        assert 'Stem Borer' in lines[1]

    def test_reports_page_links_here(self, staff_client):
        assert 'href="/field-observations"' in staff_client.get('/reports').get_data(as_text=True)

    @pytest.mark.parametrize('url', ['/field-observations', '/field-observations/form/rice.pdf',
                                     '/field-observations.csv'])
    def test_signed_out_visitors_are_sent_to_login(self, anon_client, url):
        r = anon_client.get(url)
        assert r.status_code == 302 and '/login' in r.location
