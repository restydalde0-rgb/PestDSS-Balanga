"""One import for every dataset (app/import_all.py, admin.datasets_import_all).

SANDBOX -- REUSED, NOT REWRITTEN. The autouse fixtures of the Stage 4 import
tests are imported here, so every test in this file runs with every dataset
copied into a throw-away folder, models/ redirected, and both the training and
the forecast subprocess muzzled. start_task is replaced by a spy in every
route test: nothing here trains. tests/conftest.py hashes every live file
around the session as the independent check.
"""
import hashlib
import io
import os

import pandas as pd
import pytest

from app import datasets as ds
from app import import_all as ia
from app import mlops, pipeline_lock
from test_pipeline_autostart_stage4 import (  # noqa: F401  (autouse fixtures)
    _nothing_here_can_reach_a_live_path, sandbox)

ROWS = 40


def _csv(key, rows=ROWS, transform=None):
    df = pd.read_csv(ds.DATASETS[key]['path'], dtype=str, keep_default_na=False)
    df = df.head(rows)
    if transform:
        df = transform(df)
    return df.to_csv(index=False).encode('utf-8')


def _up(key, name=None, **kw):
    return ia.Upload(name or '%s.csv' % key, _csv(key, **kw))


def _hashes():
    out = {}
    for key, meta in ds.DATASETS.items():
        path = meta['path']
        out[key] = (hashlib.sha256(open(path, 'rb').read()).hexdigest()
                    if os.path.exists(path) else None)
    return out


@pytest.fixture
def spy(monkeypatch):
    calls = []

    def _fake(task, username, candidate=True, lock_token=None, then=None, **kw):
        calls.append({'task': task, 'then': list(then or []), 'lock_token': lock_token,
                      'lock_at_call': pipeline_lock.status(), 'candidate': candidate})
        return True, 'started'

    monkeypatch.setattr(mlops, 'start_task', _fake)
    return calls


def _post(client, files, url='/admin/datasets/import-all'):
    data = {'csrf_token': client.csrf,
            'files': [(io.BytesIO(body), name) for name, body in files]}
    return client.post(url, data=data, content_type='multipart/form-data',
                       follow_redirects=url.endswith('import-all'))


# ── Recognising files ────────────────────────────────────────────────────────

class TestIdentify:
    @pytest.mark.parametrize('key', ia.ORDER)
    def test_each_dataset_is_recognised_whatever_the_file_name(self, key):
        assert ia.identify(_up(key, name='export (3).csv')) == (key, None)

    def test_the_crop_column_beats_the_file_name(self):
        assert ia.identify(_up('mango', name='eggplant_new.csv'))[0] == 'mango'

    def test_empty_crop_falls_back_to_the_file_name(self):
        blank = lambda df: df.assign(Crop='')              # noqa: E731
        assert ia.identify(_up('eggplant', name='Talong 2025.csv', transform=blank))[0] == 'eggplant'
        key, why = ia.identify(_up('eggplant', name='data.csv', transform=blank))
        assert key is None and 'Mango or Eggplant' in why

    def test_mixed_crops_are_refused(self):
        def mix(df):
            df = df.copy()
            df.loc[df.index[:5], 'Crop'] = 'Eggplant'
            return df
        key, why = ia.identify(_up('mango', transform=mix))
        assert key is None and 'more than one crop' in why

    def test_unrelated_columns_are_not_recognised(self):
        key, why = ia.identify(ia.Upload('x.csv', b'a,b,c\n1,2,3\n'))
        assert key is None and 'do not match' in why

    def test_unreadable_file(self):
        assert ia.identify(ia.Upload('x.csv', b''))[0] is None

    def test_a_close_match_is_recognised_so_the_check_can_say_what_is_wrong(self):
        up = _up('rice', transform=lambda df: df.drop(columns=['humidity_risk']))
        assert ia.identify(up)[0] == 'rice'
        row = ia.check([up])['files'][0]
        assert not row['ok'] and 'humidity_risk' in row['error']


# ── Checking the set ─────────────────────────────────────────────────────────

class TestCheck:
    def test_all_four_pass_and_come_back_in_order(self):
        res = ia.check([_up('weather'), _up('eggplant'), _up('rice'), _up('mango')])
        assert res['ok'] and res['errors'] == []
        assert [r['key'] for r in res['files']] == list(ia.ORDER)
        assert all(r['keep'] > 0 for r in res['files'])

    def test_checking_writes_nothing(self, sandbox):
        before = _hashes()
        files_before = sorted(os.listdir(sandbox.root))
        ia.check([_up(k) for k in ia.ORDER])
        assert _hashes() == before and sorted(os.listdir(sandbox.root)) == files_before

    def test_two_files_for_one_dataset(self):
        res = ia.check([_up('rice', name='a.csv'), _up('rice', name='b.csv')])
        assert not res['ok'] and 'more than once' in res['errors'][0]

    def test_not_a_csv(self):
        res = ia.check([ia.Upload('rice.xlsx', _csv('rice'))])
        assert not res['ok'] and 'Only .csv' in res['files'][0]['error']

    def test_too_many_and_none(self):
        assert not ia.check([])['ok']
        res = ia.check([_up(k, name='%s%d.csv' % (k, i)) for k in ia.ORDER for i in (1, 2)][:5])
        assert any('at most 4' in e for e in res['errors'])

    def test_a_file_with_no_valid_rows(self):
        bad = _up('mango', transform=lambda df: df.assign(Month='99', Year='abc'))
        row = ia.check([bad])['files'][0]
        assert not row['ok'] and 'No valid rows' in row['error']


# ── The import route ─────────────────────────────────────────────────────────

class TestImportAll:
    def test_everything_imports_and_the_crops_train_in_one_chain(self, admin_client, spy):
        files = [('weather.csv', _csv('weather')), ('rice.csv', _csv('rice')),
                 ('mango.csv', _csv('mango')), ('eggplant.csv', _csv('eggplant'))]
        html = _post(admin_client, files).get_data(as_text=True)
        for key in ('rice', 'mango', 'eggplant'):
            assert len(pd.read_csv(ds.DATASETS[key]['path'])) == ROWS, key
        assert len(spy) == 1
        call = spy[0]
        assert call['task'] == 'train_rice' and call['then'] == ['train_mango', 'train_eggplant']
        assert call['candidate'] is True
        held = call['lock_at_call']
        assert held and held['token'] == call['lock_token'], 'training must get the import lock'
        assert 'Training started automatically for Rice, Mango, Eggplant' in html
        from app import dataset_overview
        batch = dataset_overview.last_batch()
        assert batch['keys'] == ['rice', 'mango', 'eggplant', 'weather']
        assert batch['files'][0]['filename'] == 'rice.csv'
        # Each file is in the imported-files history, with what its import did.
        hist = dataset_overview._read_history()
        assert sorted(e['filename'] for e in hist[:4]) == sorted(n for n, _ in files)
        assert all(e['final_row_count'] == ROWS for e in hist[:3] if e['key'] != 'weather')
        assert all(e['fingerprint'] == ds.fingerprint(e['key']) for e in hist[:4])

    def test_one_bad_file_imports_nothing(self, admin_client, spy):
        before = _hashes()
        files = [('rice.csv', _csv('rice')), ('mango.csv', _csv('mango')),
                 ('junk.csv', b'a,b\n1,2\n')]
        html = _post(admin_client, files).get_data(as_text=True)
        assert _hashes() == before, 'a refused set still changed a dataset'
        assert spy == [] and pipeline_lock.status() is None
        assert 'Nothing was imported' in html and 'junk.csv' in html

    def test_only_the_crops_included_retrain(self, admin_client, spy):
        _post(admin_client, [('m.csv', _csv('mango'))])
        assert [c['task'] for c in spy] == ['train_mango'] and spy[0]['then'] == []

    def test_weather_alone_takes_no_lock_and_trains_nothing(self, admin_client, spy):
        token = pipeline_lock.acquire('train', crop='rice', owner='other')
        try:
            html = _post(admin_client, [('w.csv', _csv('weather'))]).get_data(as_text=True)
            assert 'Weather Dataset: ' in html and spy == []
            assert pipeline_lock.status()['token'] == token
        finally:
            pipeline_lock.release(token)

    def test_a_busy_pipeline_refuses_before_writing(self, admin_client, spy):
        token = pipeline_lock.acquire('train', crop='eggplant', owner='other')
        before = _hashes()
        try:
            html = _post(admin_client, [('r.csv', _csv('rice'))]).get_data(as_text=True)
            assert 'in progress' in html
            assert _hashes() == before and spy == []
            assert pipeline_lock.status()['token'] == token
        finally:
            pipeline_lock.release(token)

    def test_training_that_cannot_start_keeps_the_import_and_frees_the_lock(
            self, admin_client, monkeypatch):
        monkeypatch.setattr(mlops, 'start_task', lambda *a, **k: (False, 'no interpreter.'))
        html = _post(admin_client, [('r.csv', _csv('rice'))]).get_data(as_text=True)
        assert len(pd.read_csv(ds.DATASETS['rice']['path'])) == ROWS
        assert 'Training could not start' in html and pipeline_lock.status() is None

    def test_no_files(self, admin_client, spy):
        html = admin_client.post('/admin/datasets/import-all',
                                 data={'csrf_token': admin_client.csrf},
                                 content_type='multipart/form-data',
                                 follow_redirects=True).get_data(as_text=True)
        assert 'Choose at least one CSV file' in html and spy == []


class TestCheckRoute:
    def test_reports_each_file(self, admin_client):
        r = _post(admin_client, [('a.csv', _csv('eggplant')), ('b.csv', b'x,y\n1,2\n')],
                  url='/admin/datasets/import-all/check')
        data = r.get_json()
        assert data['ok'] is False
        assert data['files'][0]['key'] == 'eggplant' and data['files'][0]['ok']
        assert data['files'][1]['key'] is None

    def test_admin_only(self, staff_client):
        r = staff_client.post('/admin/datasets/import-all/check',
                              data={'csrf_token': staff_client.csrf},
                              content_type='multipart/form-data')
        assert r.status_code in (302, 403)
        r = staff_client.post('/admin/datasets/import-all',
                              data={'csrf_token': staff_client.csrf},
                              content_type='multipart/form-data')
        assert r.status_code in (302, 403)


class TestPage:
    def test_one_import_and_no_per_dataset_cards(self, admin_client):
        html = admin_client.get('/admin/datasets').get_data(as_text=True)
        card = html.split('id="importAllCard"')[1].split('id="dsOverviewPipeline"')[0]
        assert 'action="/admin/datasets/import-all"' in card
        assert 'name="files"' in card and 'multiple' in card
        assert 'ds-import-btn' not in html and 'data-ds-card=' not in html
        assert '/import"' not in html                   # no per-dataset import form
        # Order: import, then the pipeline, then results, then the datasets.
        assert (html.index('id="importAllCard"') < html.index('id="dsPipelineCard"')
                < html.index('id="dsResultsCard"'))
        # One tabbed card: imported files (first, shown), datasets, models,
        # forecasts.
        tabs = html[html.index('id="dsResultsCard"'):]
        order = [tabs.index('id="dsTab%s"' % n) for n in ('Files', 'Datasets', 'Models', 'Forecasts')]
        assert order == sorted(order)
        assert 'tab-pane fade show active" id="dsTabFiles"' in html

    def test_import_is_disabled_while_a_pipeline_runs(self, admin_client):
        token = pipeline_lock.acquire('train', crop='rice', owner='other')
        try:
            html = admin_client.get('/admin/datasets').get_data(as_text=True)
            pick = html.split('id="importFiles"')[1].split('>')[0]
            assert 'disabled' in pick
            assert 'data-running="1"' in html.split('id="dsOverviewPipeline"')[1][:40]
        finally:
            pipeline_lock.release(token)
