"""ONE dataset: one file with a Crop column, one Import that replaces the whole
dataset, one Remove, one Restore (app/combined_dataset.py and its routes).

SANDBOX -- REUSED, NOT REWRITTEN. The autouse fixtures of the Stage 4 import
tests are imported here, so every test runs with every dataset copied into a
throw-away folder, models/ redirected, and both the training and the forecast
subprocess muzzled. start_task is replaced by a spy in every route test:
nothing here trains. tests/conftest.py hashes every live file around the
session as the independent check.
"""
import hashlib
import io
import os

import pandas as pd
import pytest

from app import combined_dataset as cd
from app import datasets as ds
from app import mlops, pipeline_lock
from test_pipeline_autostart_stage4 import (  # noqa: F401  (autouse fixtures)
    _nothing_here_can_reach_a_live_path, sandbox)

ROWS = 30


def _crop_csv(key, rows=ROWS, transform=None):
    df = pd.read_csv(ds.DATASETS[key]['path'], dtype=str, keep_default_na=False).head(rows)
    if transform:
        df = transform(df)
    return df.to_csv(index=False).encode('utf-8')


def _combined(crops=cd.CROPS, rows=ROWS, transform=None):
    frames = []
    for key in crops:
        df = pd.read_csv(ds.DATASETS[key]['path'], dtype=str, keep_default_na=False).head(rows)
        df['Crop'] = cd.CROP_NAME[key]
        frames.append(df.reindex(columns=cd.COLUMNS, fill_value=''))
    out = pd.concat(frames, ignore_index=True)
    if transform:
        out = transform(out)
    return out.to_csv(index=False).encode('utf-8')


def _up(data, name='dataset.csv'):
    return cd.Upload(name, data)


def _hash(key):
    p = ds.DATASETS[key]['path']
    return hashlib.sha256(open(p, 'rb').read()).hexdigest() if os.path.exists(p) else None


def _rows(key):
    p = ds.DATASETS[key]['path']
    return len(pd.read_csv(p)) if os.path.exists(p) else None


# ── Reading files ────────────────────────────────────────────────────────────

class TestLoad:
    def test_one_combined_file(self):
        table, errors = cd.load([_up(_combined())])
        assert errors == [] and len(table) == 3 * ROWS
        assert table['_row'].iloc[0] == 2 and set(table['_file']) == {'dataset.csv'}

    def test_headers_are_matched_without_case(self):
        data = _combined().replace(b'Crop,Year,Month', b'crop,YEAR,month', 1)
        table, errors = cd.load([_up(data)])
        assert errors == [] and 'Crop' in table.columns and 'Year' in table.columns

    def test_missing_and_unexpected_columns_are_named(self):
        bad = _combined(transform=lambda df: df.drop(columns=['humidity']).assign(Note='x'))
        _, errors = cd.load([_up(bad)])
        assert 'missing columns: humidity' in errors[0] and 'unexpected columns: Note' in errors[0]

    def test_old_separate_files_are_combined(self):
        ups = [_up(_crop_csv('rice'), 'features.csv'), _up(_crop_csv('mango'), 'mango_training.csv'),
               _up(_crop_csv('eggplant'), 'Eggplant 2024.csv')]
        table, errors = cd.load(ups)
        assert errors == [] and sorted(set(table['Crop'])) == ['Eggplant', 'Mango', 'Rice']

    def test_a_file_without_crop_that_cannot_be_told_apart(self):
        no_crop = _crop_csv('mango', transform=lambda df: df.drop(columns=['Crop']))
        _, errors = cd.load([_up(no_crop, 'data.csv')])
        assert 'no Crop column' in errors[0]

    def test_only_csv(self):
        _, errors = cd.load([_up(_combined(), 'dataset.xlsx')])
        assert 'only .csv' in errors[0]

    def test_crop_names_in_filipino_and_unknown_crops(self):
        def rename(df):
            df.loc[df['Crop'] == 'Rice', 'Crop'] = 'palay'
            df.loc[df.index[-2:], 'Crop'] = 'Banana'
            return df
        table, _ = cd.load([_up(_combined(transform=rename))])
        parts, unknown = cd.split(table)
        assert len(parts['rice'][0]) == ROWS
        assert [u['crop'] for u in unknown] == ['Banana', 'Banana']
        assert unknown[0]['row'] == 3 * ROWS        # the file line it came from


# ── Checking ─────────────────────────────────────────────────────────────────

class TestCheck:
    def test_a_full_file(self):
        res = cd.check([_up(_combined())])
        assert res['ok'] and res['will_clear'] == []
        assert [(c['key'], c['keep']) for c in res['crops']] == [(k, ROWS) for k in cd.CROPS]

    def test_a_rice_only_file_warns_what_will_be_cleared(self):
        res = cd.check([_up(_combined(crops=['rice']))])
        assert res['ok']
        assert [c['key'] for c in res['will_clear']] == ['mango', 'eggplant']
        assert res['will_clear'][0]['records'] == _rows('mango')

    def test_checking_writes_nothing(self, sandbox):
        before = {k: _hash(k) for k in cd.CROPS}
        cd.check([_up(_combined(crops=['rice']))])
        assert {k: _hash(k) for k in cd.CROPS} == before
        assert cd.restore_points() == []

    def test_a_crop_with_no_valid_rows_refuses_the_import(self):
        bad = _combined(transform=lambda df: df.assign(
            Month=df['Month'].where(df['Crop'] != 'Mango', '13')))
        res = cd.check([_up(bad)])
        assert not res['ok']
        mango = next(c for c in res['crops'] if c['key'] == 'mango')
        assert not mango['ok'] and 'No Mango row' in mango['error']

    def test_rejected_rows_point_to_the_file_line(self):
        def one_bad(df):
            df.loc[ROWS + 4, 'Month'] = '13'         # a Mango row, file line ROWS+6
            return df
        res = cd.check([_up(_combined(transform=one_bad))])
        mango = next(c for c in res['crops'] if c['key'] == 'mango')
        assert mango['reject'] == 1
        assert mango['rejection_reasons']['reasons'][0]['example_row'] == 'dataset.csv row %d' % (ROWS + 6)

    def test_empty_weather_is_filled_from_nasa(self):
        """An empty weather cell is filled with that month's NASA POWER value
        (the row is kept); text that is not a number is still rejected."""
        res = cd.check([_up(_combined(transform=lambda df: df.assign(
            humidity=df['humidity'].where(df.index != 0, ''))))])
        rice = next(c for c in res['crops'] if c['key'] == 'rice')
        assert rice['reject'] == 0 and rice['weather_filled'] == 1
        res = cd.check([_up(_combined(transform=lambda df: df.assign(
            humidity=df['humidity'].where(df.index != 0, 'humid'))))])
        rice = next(c for c in res['crops'] if c['key'] == 'rice')
        assert rice['reject'] == 1 and rice['weather_filled'] == 0


# ── Import, remove, restore ──────────────────────────────────────────────────

def _token():
    return pipeline_lock.acquire('import', crop='rice', owner='pytest')


class TestImportRemoveRestore:
    def test_import_replaces_every_crop(self):
        token = _token()
        try:
            res = cd.import_files([_up(_combined())], 'admin', token)
        finally:
            pipeline_lock.release(token)
        assert res['ok'] and sorted(res['imported']) == sorted(cd.CROPS)
        assert all(_rows(k) == ROWS for k in cd.CROPS)
        point = cd.restore_points()[0]
        assert point['reason'] == 'Before importing dataset.csv'
        assert all(point['files'][k] for k in cd.CROPS)       # each crop backed up

    def test_a_rice_only_import_leaves_only_rice(self):
        mango_before = _hash('mango')
        token = _token()
        try:
            res = cd.import_files([_up(_combined(crops=['rice']))], 'admin', token)
        finally:
            pipeline_lock.release(token)
        assert list(res['imported']) == ['rice'] and res['cleared'] == ['mango', 'eggplant']
        assert _rows('rice') == ROWS and _rows('mango') is None and _rows('eggplant') is None
        # ...and Restore puts the whole dataset back as it was.
        point = cd.restore_points()[0]
        token = _token()
        try:
            ok, message, restored = cd.restore(point['id'], 'admin', token)
        finally:
            pipeline_lock.release(token)
        assert ok and sorted(restored) == sorted(cd.CROPS)
        assert _hash('mango') == mango_before and _rows('eggplant') > ROWS

    def test_remove_clears_everything_and_restore_brings_it_back(self):
        before = {k: _hash(k) for k in cd.CROPS}
        token = _token()
        try:
            ok, message, point = cd.remove_all('admin', token)
            assert ok and all(_rows(k) is None for k in cd.CROPS)
            assert 'Restore brings it all back' in message
            ok, _, restored = cd.restore(point['id'], 'admin', token)
        finally:
            pipeline_lock.release(token)
        assert ok and {k: _hash(k) for k in cd.CROPS} == before
        # The restore itself was recorded first, so it can be undone too.
        assert cd.restore_points()[0]['reason'].startswith('Before restoring')

    def test_restoring_a_point_where_a_crop_was_empty_clears_it(self):
        full, rice_only = _combined(), _combined(crops=['rice'])
        token = _token()
        try:
            cd.import_files([_up(rice_only)], 'admin', token)   # rice only
            cd.import_files([_up(full)], 'admin', token)        # all three
            point = cd.restore_points()[0]          # before the full import: rice only
            ok, _, restored = cd.restore(point['id'], 'admin', token)
        finally:
            pipeline_lock.release(token)
        assert ok and restored == ['rice']
        assert _rows('rice') == ROWS and _rows('mango') is None and _rows('eggplant') is None

    def test_removing_nothing_says_so(self):
        token = _token()
        try:
            cd.remove_all('admin', token)
            ok, message, _ = cd.remove_all('admin', token)
        finally:
            pipeline_lock.release(token)
        assert not ok and 'no dataset' in message

    def test_one_rejected_rows_report_for_the_whole_import(self):
        def bad(df):
            df.loc[1, 'Month'] = '13'
            df.loc[len(df) - 1, 'Crop'] = 'Corn'
            return df
        token = _token()
        try:
            res = cd.import_files([_up(_combined(transform=bad))], 'admin', token)
        finally:
            pipeline_lock.release(token)
        report = pd.read_csv(cd.report_path(res['report']), dtype=str)
        assert set(report['_where']) == {'dataset.csv row 3', 'dataset.csv row %d' % (3 * ROWS + 1)}
        assert 'Crop "Corn" is not Rice, Mango or Eggplant' in set(report['_reason'])

    def test_export_reimports_as_the_same_dataset(self):
        res = cd.check([_up(cd.export_csv().encode('utf-8'))])
        assert res['ok'] and [(c['key'], c['rows']) for c in res['crops']] == \
            [(k, _rows(k)) for k in cd.CROPS]
        assert cd.template_csv().strip() == ','.join(cd.COLUMNS)


# ── Routes ───────────────────────────────────────────────────────────────────

@pytest.fixture
def spy(monkeypatch):
    calls = []

    def _fake(task, username, candidate=True, lock_token=None, then=None, trigger=None, **kw):
        calls.append({'task': task, 'then': list(then or []), 'lock_token': lock_token,
                      'trigger': trigger, 'lock_at_call': pipeline_lock.status()})
        return True, 'started'

    monkeypatch.setattr(mlops, 'start_task', _fake)
    return calls


def _post(client, files, url='/admin/datasets/import-all'):
    data = {'csrf_token': client.csrf,
            'files': [(io.BytesIO(body), name) for name, body in files]}
    return client.post(url, data=data, content_type='multipart/form-data',
                       follow_redirects=not url.endswith('/check'))


class TestRoutes:
    def test_import_trains_the_imported_crops_in_one_chain(self, admin_client, spy):
        html = _post(admin_client, [('dataset.csv', _combined())]).get_data(as_text=True)
        assert 'Dataset imported' in html
        assert spy[0]['task'] == 'train_rice' and spy[0]['then'] == ['train_mango', 'train_eggplant']
        assert spy[0]['lock_at_call']['token'] == spy[0]['lock_token']
        from app import dataset_overview
        entry = dataset_overview._read_history()[0]
        assert entry['files'] == ['dataset.csv'] and sorted(entry['crops']) == sorted(cd.CROPS)

    def test_a_rice_only_import_says_what_it_cleared(self, admin_client, spy):
        html = _post(admin_client, [('rice.csv', _combined(crops=['rice']))]).get_data(as_text=True)
        assert 'No rows for Mango, Eggplant, so they were cleared' in html
        assert [c['task'] for c in spy] == ['train_rice'] and spy[0]['then'] == []

    def test_a_bad_file_imports_nothing(self, admin_client, spy):
        before = {k: _hash(k) for k in cd.CROPS}
        html = _post(admin_client, [('x.csv', b'a,b\n1,2\n')]).get_data(as_text=True)
        assert 'Nothing was imported' in html and spy == []
        assert {k: _hash(k) for k in cd.CROPS} == before and pipeline_lock.status() is None

    def test_a_busy_pipeline_refuses_before_writing(self, admin_client, spy):
        token = pipeline_lock.acquire('train', crop='mango', owner='other')
        before = {k: _hash(k) for k in cd.CROPS}
        try:
            html = _post(admin_client, [('d.csv', _combined())]).get_data(as_text=True)
            assert 'in progress' in html and spy == []
            assert {k: _hash(k) for k in cd.CROPS} == before
        finally:
            pipeline_lock.release(token)

    def test_check_route(self, admin_client):
        data = _post(admin_client, [('rice.csv', _combined(crops=['rice']))],
                     url='/admin/datasets/import-all/check').get_json()
        assert data['ok'] and [c['key'] for c in data['will_clear']] == ['mango', 'eggplant']

    def test_remove_needs_the_dialog(self, admin_client):
        before = {k: _hash(k) for k in cd.CROPS}
        admin_client.post('/admin/datasets/remove-all', data={'csrf_token': admin_client.csrf})
        assert {k: _hash(k) for k in cd.CROPS} == before

    def test_remove_then_restore(self, admin_client, spy):
        before = {k: _hash(k) for k in cd.CROPS}
        html = admin_client.post('/admin/datasets/remove-all',
                                 data={'csrf_token': admin_client.csrf, 'confirmed': 'yes'},
                                 follow_redirects=True).get_data(as_text=True)
        assert 'The dataset was removed' in html and all(_rows(k) is None for k in cd.CROPS)
        point = cd.restore_points()[0]
        assert 'data-ds-row="rice"' in html and point['at_label'] in html   # listed in the dialog
        html = admin_client.post('/admin/datasets/restore-point',
                                 data={'csrf_token': admin_client.csrf, 'point': point['id']},
                                 follow_redirects=True).get_data(as_text=True)
        assert 'The dataset is back' in html
        assert {k: _hash(k) for k in cd.CROPS} == before
        from app import pipeline_runs as pr
        assert spy[0]['trigger'] == pr.TRIGGER_RESTORE and len(spy[0]['then']) == 2

    def test_downloads(self, admin_client):
        r = admin_client.get('/admin/datasets/template.csv')
        assert r.status_code == 200 and r.get_data(as_text=True).startswith('Crop,Year,Month')
        r = admin_client.get('/admin/datasets/export-all')
        lines = r.get_data(as_text=True).splitlines()
        assert len(lines) == 1 + sum(_rows(k) for k in cd.CROPS)

    @pytest.mark.parametrize('url', ['/admin/datasets/template.csv', '/admin/datasets/export-all'])
    def test_downloads_are_admin_only(self, staff_client, url):
        assert staff_client.get(url).status_code in (302, 403)

    def test_writes_are_admin_only(self, staff_client):
        for url in ('/admin/datasets/import-all', '/admin/datasets/remove-all',
                    '/admin/datasets/restore-point'):
            r = staff_client.post(url, data={'csrf_token': staff_client.csrf})
            assert r.status_code in (302, 403), url


class TestPage:
    def test_one_dataset_page(self, admin_client):
        html = admin_client.get('/admin/datasets').get_data(as_text=True)
        card = html.split('id="importAllCard"')[1].split('id="dsOverviewPipeline"')[0]
        assert 'action="/admin/datasets/import-all"' in card and 'name="files"' in card
        assert '/admin/datasets/template.csv' in card
        assert 'data-ds-row="weather"' not in html and 'ds-import-btn' not in html
        tab = html.split('id="dsOverviewDatasets"')[1]
        assert 'id="removeAllBtn"' in tab and 'data-bs-target="#removeModal"' in tab
        assert 'action="/admin/datasets/remove-all"' in html
        assert 'id="restorePointsModal"' in html
        assert (html.index('id="importAllCard"') < html.index('id="dsPipelineCard"')
                < html.index('id="dsResultsCard"'))
        assert 'tab-pane fade show active" id="dsTabFiles"' in html

    def test_import_is_disabled_while_a_pipeline_runs(self, admin_client):
        token = pipeline_lock.acquire('train', crop='rice', owner='other')
        try:
            html = admin_client.get('/admin/datasets').get_data(as_text=True)
            assert 'disabled' in html.split('id="importFiles"')[1].split('>')[0]
            assert 'disabled' in html.split('id="removeAllBtn"')[1].split('>')[0]
        finally:
            pipeline_lock.release(token)

    def test_predict_greys_out_a_crop_without_data(self, staff_client):
        os.remove(ds.DATASETS['mango']['path'])
        html = staff_client.get('/predict').get_data(as_text=True)
        opt = html.split('value="Mango"')[1].split('</option>')[0]
        assert 'disabled' in opt and 'no data' in opt
        assert 'id="cropNoData"' in html


class TestCropsWithoutData:
    """Only the crops in the dataset are active anywhere: a crop with no data
    shows no forecast and no model outlook, even if something were left over."""

    def test_no_forecast_package_without_data(self, monkeypatch):
        from app import forecast_active as fa
        monkeypatch.setattr(fa, '_active_row', lambda track: pytest.fail(
            'a crop without data must not even look for an active forecast'))
        os.remove(ds.DATASETS['mango']['path'])
        assert fa.get_active_package('Mango') is None

    def test_no_risk_outlook_without_data(self):
        from app import routes
        os.remove(ds.DATASETS['eggplant']['path'])
        out = routes._build_risk_outlook('Eggplant')
        assert out['available'] is False and 'no Eggplant data' in out['reason']

    def test_trends_page_data_for_a_crop_without_data(self, staff_client):
        os.remove(ds.DATASETS['mango']['path'])
        j = staff_client.get('/api/analytics/crop-modules?crop=Mango').get_json()
        assert j['package'] is None and j['package_state'] == 'none'
        assert j['risk_outlook']['available'] is False


class TestCropStillOnTheSharedLegacyModel:
    """Mango and Eggplant may still be served by the old shared model (never
    trained on their own). A Rice-only import must still clear them -- data and
    forecast -- and leave the shared model files alone instead of refusing."""

    @pytest.fixture
    def legacy(self, monkeypatch):
        from app import model_removal as mr
        shared = {'mango', 'eggplant'}
        real_present, real_remove = mr.artifacts_present, mr.remove
        monkeypatch.setattr(mr, 'served_by_legacy',
                            lambda t: ['%s_feature_cols.pkl' % t] if t in shared else [])
        monkeypatch.setattr(mr, 'artifacts_present',
                            lambda t: True if t in shared else real_present(t))

        def remove(track, *a, **k):
            assert track not in shared, 'the shared legacy model files must be left alone'
            return real_remove(track, *a, **k)
        monkeypatch.setattr(mr, 'remove', remove)
        return shared

    def test_the_check_does_not_refuse(self, legacy):
        out = cd.check([_up(_combined(crops=['rice']))])
        assert out['ok'], out['errors']
        assert [c['key'] for c in out['will_clear']] == ['mango', 'eggplant']

    def test_a_rice_only_import_clears_them(self, legacy):
        token = _token()
        try:
            res = cd.import_files([_up(_combined(crops=['rice']))], 'admin', token)
        finally:
            pipeline_lock.release(token)
        assert res['ok'] and not res['failed'], res
        assert res['cleared'] == ['mango', 'eggplant']
        assert _rows('rice') == ROWS and _rows('mango') is None and _rows('eggplant') is None

    def test_removing_one_crop_on_its_own_still_refuses(self, legacy):
        from app import dataset_restore as dr
        before = _hash('mango')
        ok, message, _ = dr.remove_with_dependents('mango', 'admin')
        assert not ok and 'legacy' in message and _hash('mango') == before


class TestModelsOfCropsWithoutData:
    """The Models tab and the Dashboard list only the models of crops that
    have data."""

    M = dict(accuracy=0.9, precision=0.9, recall=0.9, f1=0.9, cv_mean=0.9, cv_std=0.01)
    ROWS = [('Rice — Pest Model (Decision Tree)', M),
            ('Mango — Pest Model (Random Forest)', M),
            ('Eggplant — Pest Model (Random Forest)', M)]

    def test_active_metrics(self, monkeypatch):
        monkeypatch.setattr(mlops, 'current_metrics', lambda: list(self.ROWS))
        assert [n for n, _ in mlops.active_metrics()] == [n for n, _ in self.ROWS]
        os.remove(ds.DATASETS['mango']['path'])
        assert mlops.crops_without_data() == ['mango']
        assert [n.split()[0] for n, _ in mlops.active_metrics()] == ['Rice', 'Eggplant']
        assert mlops.active_last_trained()['mango'] == 'No data'

    def test_models_tab(self, admin_client, monkeypatch):
        monkeypatch.setattr(mlops, 'current_metrics', lambda: list(self.ROWS))
        html = admin_client.get('/admin/datasets').get_data(as_text=True)
        assert 'id="inactiveModelsNote"' not in html and 'Mango — Pest Model' in html
        os.remove(ds.DATASETS['mango']['path'])
        html = admin_client.get('/admin/datasets').get_data(as_text=True)
        assert 'id="inactiveModelsNote"' in html and 'Mango — Pest Model' not in html

    def test_dashboard_table(self, monkeypatch):
        from app import routes
        section = {'pest_model': {'accuracy': 0.9}, 'severity_model': {'accuracy': 0.9}}
        monkeypatch.setattr(mlops, 'crop_report', lambda crop: {crop: dict(section)})
        assert {'mango_pest', 'eggplant_pest'} <= set(routes.load_crop_models())
        os.remove(ds.DATASETS['mango']['path'])
        out = routes.load_crop_models()
        assert 'mango_pest' not in out and 'eggplant_pest' in out


class TestEveryPageFollowsTheDataset:
    """After an import that leaves a crop with no data, admin pages say so
    plainly: no stale scores, no 'Failed' for a crop the file did not have,
    and nothing from an older dataset presented as current."""

    def test_model_understanding(self):
        from app import model_analysis as ma
        os.remove(ds.DATASETS['mango']['path'])
        out = ma.get_model_understanding('mango')
        assert out['exists'] is False and 'no Mango data' in out['error']

    def test_data_pages_say_there_is_no_data(self):
        from app import data_preparation_analysis as dpa, dataset_profile as dp, eda_analysis as ea
        os.remove(ds.DATASETS['eggplant']['path'])
        for out in (ea.get_eda('eggplant'), dp.get_profile('eggplant'),
                    dpa.get_preparation('eggplant')):
            assert out['exists'] is False and 'no Eggplant data' in out['error']

    def test_research_validation(self):
        from app import research_analysis as ra
        os.remove(ds.DATASETS['mango']['path'])
        os.remove(ds.DATASETS['eggplant']['path'])
        s = ra.get_research_report()['sections']
        assert s['overview']['crops_modelled'] == ['Rice']
        assert [m['crop'] for m in s['comparison']['models']] == ['Rice']
        checks = {c['name']: c for c in s['validation']['checks']}
        assert 'mango' not in checks['Model currency']['detail'].lower()
        assert '836' not in str(s['limitations'])

    def test_system_health_has_no_failure_for_a_crop_without_data(self, admin_client):
        os.remove(ds.DATASETS['mango']['path'])
        rep = admin_client.get('/admin/system-excellence/data').get_json()
        checks = []

        def walk(o):
            if isinstance(o, dict):
                if 'name' in o and 'status' in o:
                    checks.append(o)
                for v in o.values():
                    walk(v)
            elif isinstance(o, list):
                for v in o:
                    walk(v)
        walk(rep)
        mango = [c for c in checks if 'mango' in str(c['name']).lower()
                 and 'model files' not in c['name']]
        bad = [c for c in mango if c['status'] not in ('Passed', 'Healthy')]
        assert mango and not bad, bad
        named = {c['name']: c for c in checks if 'group' not in c}     # the check lists
        for name in ('Datasets readable', 'Fingerprints', 'Datasets available',
                     'Prepared datasets available'):
            assert named[name]['status'] == 'Passed', named[name]
            assert 'Mango: no data in the current dataset' in named[name]['detail']
        cards = {c['name']: c for c in checks if 'group' in c}         # the health cards
        assert cards['Fingerprints']['status'] == 'Healthy'

    def test_pipeline_steps_say_one_crop(self):
        from app import dataset_overview as ov
        rows = [{'key': 'rice', 'is_crop': True, 'in_batch': True, 'model_state': 'succeeded',
                 'eda_state': 'done', 'forecast_state': 'succeeded'}]
        steps = {s['key']: s['detail'] for s in ov.steps(rows, None, None)}
        assert steps['eda'] == 'EDA for 1 crop taken.'
        assert steps['models'] == '1 model live.' and steps['forecast'] == '1 forecast live.'


class TestOlderDatasetModels:
    """A model trained on a different (older) dataset is never presented as
    the current one."""

    def _version(self, fp):
        import json
        return {'id': 7, 'track': 'rice', 'version_label': 'rice_v20260923_122539',
                'created_at': '2026-09-23 04:25:43', 'status': 'candidate', 'active': 0,
                'archive_dir': 'models/versions/none',
                'dataset_fingerprint': json.dumps({'rice': fp})}

    def test_its_data_profile_says_so(self, admin_client, monkeypatch):
        from app import model_review
        monkeypatch.setattr(model_review, 'get_version', lambda vid: self._version('0' * 16))
        html = admin_client.get('/admin/ml/version/7/eda').get_data(as_text=True)
        assert 'id="edaOtherDataset"' in html and 'data-eda-snapshot="1"' in html
        assert '{:,}'.format(_rows('rice')) in html
        current = self._version(ds.fingerprint('rice'))
        monkeypatch.setattr(model_review, 'get_version', lambda vid: current)
        html = admin_client.get('/admin/ml/version/7/eda').get_data(as_text=True)
        assert 'id="edaOtherDataset"' not in html

    def test_the_dataset_tab_does_not_offer_it(self, monkeypatch):
        from app import pipeline_view as pv
        old, now = self._version('0' * 16), self._version(ds.fingerprint('rice'))
        monkeypatch.setattr(mlops, 'pending_candidates', lambda track=None: [old])
        assert pv._newest_candidate('rice')[0] is None
        monkeypatch.setattr(mlops, 'pending_candidates', lambda track=None: [now, old])
        row, _, _, count = pv._newest_candidate('rice')
        assert row is now and count == 1


class TestFarmMapReportsAndTheRest:
    """Farm Map, Reports, Dashboard, Trends and Field Observations follow the
    dataset too: a crop with no data is shown as such everywhere."""

    def test_every_page_carries_the_list(self, staff_client):
        html = staff_client.get('/predict').get_data(as_text=True)
        assert '<meta name="crops-without-data" content="" />' in html
        os.remove(ds.DATASETS['mango']['path'])
        html = staff_client.get('/farm-map').get_data(as_text=True)
        assert '<meta name="crops-without-data" content="Mango" />' in html

    def test_farm_map(self):
        from app import farm_parcels
        os.remove(ds.DATASETS['eggplant']['path'])
        ctx = farm_parcels.page_context()
        assert ctx['no_data'] == ['Eggplant'] and 'Eggplant' not in ctx['usual']

    def test_outlook_report_covers_only_crops_in_the_dataset(self):
        from app import outlook_pdf, outlook_report as orp
        os.remove(ds.DATASETS['mango']['path'])
        os.remove(ds.DATASETS['eggplant']['path'])
        r = orp.build('month', 2026, 10, 'en')
        assert [c['crop'] for c in r['crops']] == ['Rice']
        assert r['absent'] == ['Mango', 'Eggplant']
        assert any('Mango, Eggplant: not in the current dataset' in g for g in r['glance'])
        fil = orp.build('year', 2025, None, 'fil')
        assert any('wala sa kasalukuyang dataset' in g for g in fil['glance'])
        assert outlook_pdf.render(r)[:4] == b'%PDF'

    def test_forecast_comparison_card(self):
        from app import forecast_active as fa
        os.remove(ds.DATASETS['mango']['path'])
        out = fa.comparison_summary()
        assert out['Mango']['available'] is False and out['Mango']['no_data'] is True
        assert out['Mango']['state'] == 'No data'

    def test_dashboard(self, staff_client):
        html = staff_client.get('/dashboard').get_data(as_text=True)
        assert 'id="dashNoDataCrops"' not in html
        os.remove(ds.DATASETS['mango']['path'])
        html = staff_client.get('/dashboard').get_data(as_text=True)
        assert 'id="dashNoDataCrops"' in html and 'id="dashOutbreakNoData"' in html
        # Said once, as a normal state -- not as a removed dataset or model.
        assert 'Mango Training Dataset' not in html.split('id="dashNoDataCrops"')[1].split('</div>')[0]
        if 'id="dashSystemState"' in html:      # the sandbox has no model files at all
            warning = html.split('id="dashSystemState"')[1].split('</div>\n  </div>')[0]
            assert 'Mango' not in warning

    def test_field_observation_is_not_added_to_a_crop_without_data(self, monkeypatch):
        from app import field_observations as fo
        os.remove(ds.DATASETS['mango']['path'])
        monkeypatch.setattr(fo, 'get', lambda obs_id: {
            'id': 1, 'crop': 'Mango', 'observed_on': '2024-03-01', 'added_to_dataset_at': None})
        monkeypatch.setattr(ds, 'add_row', lambda *a, **k: pytest.fail('must not write'))
        ok, message = fo.add_to_dataset(1, 'admin')
        assert not ok and 'no Mango data in the current dataset' in message
        assert not os.path.exists(ds.DATASETS['mango']['path'])


class TestPredictApi:
    """/api/predict follows the same rule as the Predict page."""

    BODY = {'crop_type': 'Mango', 'barangay': 'Central', 'month': 2, 'temp': 27.0,
            'humidity': 75.0, 'rainfall': 20.0, 'growth_stage': 'Flowering'}

    def test_a_crop_without_data_is_refused(self, staff_client, monkeypatch):
        from app import routes
        os.remove(ds.DATASETS['mango']['path'])
        monkeypatch.setattr(routes, 'predict_mango_ml', lambda *a: pytest.fail('model must not run'))
        r = staff_client.post('/api/predict', json=self.BODY,
                              headers={'X-CSRFToken': 'x'})
        if r.status_code == 400 and b'CSRF' in r.data:     # CSRF on: send a real token
            html = staff_client.get('/predict').get_data(as_text=True)
            import re
            tok = re.search(r'name="csrf-token" content="([^"]+)"', html).group(1)
            r = staff_client.post('/api/predict', json=self.BODY, headers={'X-CSRFToken': tok})
        assert r.status_code == 409
        assert 'no Mango data in the current dataset' in r.get_json()['message']


class TestWeatherReferenceDays:
    """Each month of the built-in weather reference says how many daily NASA
    readings it was built from (every day of the month)."""

    def test_the_note_names_the_daily_readings(self):
        from app import weather_providers as wp
        prov = wp.HistoricalProvider()
        note = prov.fetch(2016, 2)['meta']['notes'][0]
        assert 'Built from 29 daily NASA POWER readings' in note       # leap year
        assert '01 Feb 2016 to 29 Feb 2016' in note
        assert 'Built from 31 daily' in prov.fetch(2018, 3)['meta']['notes'][0]

    def test_without_the_daily_file_it_falls_back_to_the_monthly_file(self, monkeypatch, tmp_path):
        from app import weather_providers as wp
        monkeypatch.setattr(wp, 'REFERENCE_DAILY', str(tmp_path / 'gone.csv'))
        monkeypatch.setattr(wp.HistoricalProvider, 'fixed_path', str(tmp_path / 'gone.csv'))
        prov = wp.HistoricalProvider()
        assert 'From the built-in NASA POWER' in prov.fetch(2018, 3)['meta']['notes'][0]
