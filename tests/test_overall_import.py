import io
import json
import os

import pandas as pd
import pytest
from werkzeug.datastructures import FileStorage

from app import datasets as ds, overall_import as overall, pipeline_lock, mlops


def workbook(frames):
    stream = io.BytesIO()
    with pd.ExcelWriter(stream, engine='openpyxl') as writer:
        for key, frame in frames.items():
            frame.to_excel(writer, sheet_name=key.title(), index=False)
    stream.seek(0)
    return FileStorage(stream=stream, filename='observations.xlsx')


@pytest.fixture
def frames():
    return {key: pd.read_csv(ds.DATASETS[key]['path'], dtype=str,
                            keep_default_na=False).head(8).drop(
                                columns=list(overall.DERIVED), errors='ignore')
            for key in overall.CROPS}


def test_template_requires_no_engineered_values():
    sheets = pd.read_excel(overall.template(), sheet_name=None)
    assert set(sheets) == {'Rice', 'Mango', 'Eggplant'}
    assert all(not set(frame.columns) & overall.DERIVED for frame in sheets.values())


def test_all_sheets_parse_and_features_are_derived(frames):
    staged = overall.parse(workbook(frames))
    assert set(staged) == set(overall.CROPS)
    for key, raw in staged.items():
        result = ds.preview_import(key, FileStorage(stream=io.BytesIO(raw)))
        assert result['would_commit']


@pytest.mark.parametrize('failure', ['missing', 'invalid', 'extra'])
def test_invalid_package_writes_nothing(frames, monkeypatch, tmp_path, failure):
    monkeypatch.setattr(overall, 'ROOT', str(tmp_path / 'batches'))
    if failure == 'missing':
        del frames['mango']
    elif failure == 'invalid':
        frames['eggplant']['Pest'] = 'not a pest'
    else:
        frames['mango']['unexpected'] = 'x'
    with pytest.raises(ds.DatasetError):
        overall.parse(workbook(frames))
    assert not list(tmp_path.iterdir())


def test_batch_keeps_snapshots_and_continues_after_failed_crop(frames, monkeypatch, tmp_path, app):
    from app import eda_analysis, forecast_ops
    staged = overall.parse(workbook(frames))
    for key in overall.CROPS:
        path = tmp_path / f'{key}.csv'
        frames[key].reindex(columns=ds.DATASETS[key]['expected_columns']).to_csv(path, index=False)
        monkeypatch.setitem(ds.DATASETS[key], 'path', str(path))
    monkeypatch.setattr(ds, 'BACKUP_ROOT', str(tmp_path / 'snapshots'))
    monkeypatch.setattr(ds, 'STATE_DIR', str(tmp_path / 'state'))
    monkeypatch.setattr(ds, '_invalidate_caches', lambda: None)
    monkeypatch.setattr(eda_analysis, 'get_eda', lambda key: {'crop': key})
    monkeypatch.setattr(forecast_ops, 'get_status', lambda: {'running': False})
    calls = []
    def train(task, username, **kwargs):
        assert pipeline_lock.status()['token'] == kwargs['lock_token']
        assert kwargs['batch']
        calls.append(task)
        return task != 'train_mango', 'test launch failure'
    monkeypatch.setattr(mlops, 'start_task', train)
    monkeypatch.setattr(mlops, 'get_status', lambda: {'last_result': {
        'status': 'Success', 'forecast': {'status': 'Success'}}})
    token = pipeline_lock.acquire('import')
    state = {'status': 'running', 'crops': {key: {'stage': 'pending'} for key in staged}}
    folder = str(tmp_path / 'run')
    overall._run(staged, 'tester', app, token, folder, state)
    assert calls == ['train_rice', 'train_mango', 'train_eggplant']
    assert state['status'] == 'completed_with_issues'
    assert state['crops']['mango']['classifier']['status'] == 'Failed'
    assert pipeline_lock.status() is None
    for key in overall.CROPS:
        snapshot = state['crops'][key]['dataset']['backup']
        assert os.path.isfile(os.path.join(ds.BACKUP_ROOT, key, snapshot))
        assert os.path.isfile(os.path.join(folder, key + '_eda.json'))


def test_status_reports_interrupted_without_exposing_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(overall, 'ROOT', str(tmp_path))
    run_id = 'a' * 32
    overall._save(str(tmp_path / run_id / 'status.json'), {
        'status': 'running', 'lock_token': 'lost', 'crops': {}})
    result = overall.read(run_id)
    assert result['status'] == 'interrupted'
    assert 'lock_token' not in result
    assert overall.read('../status') is None


def test_batch_requires_owned_lock():
    ok, _ = mlops.start_task('train_rice', 'tester', batch=True)
    assert not ok


def test_overall_routes_require_login(anon_client):
    assert anon_client.get('/admin/datasets/overall/status/' + 'a' * 32).status_code == 401


def test_overall_routes_require_admin(staff_client):
    assert staff_client.get('/admin/datasets/overall/status/' + 'a' * 32).status_code == 403
    assert staff_client.get('/admin/datasets/overall/template').status_code == 403


def test_admin_can_download_template_and_view_form(admin_client):
    response = admin_client.get('/admin/datasets/overall/template')
    assert response.status_code == 200
    assert set(pd.read_excel(io.BytesIO(response.data), sheet_name=None)) == {'Rice', 'Mango', 'Eggplant'}
    page = admin_client.get('/admin/datasets')
    assert page.status_code == 200
    assert b'Import and update all crops' in page.data


def test_bad_workbook_releases_lock(app):
    upload = FileStorage(stream=io.BytesIO(b'not excel'), filename='bad.xlsx')
    with pytest.raises(ds.DatasetError):
        overall.start(upload, 'tester', app)
    assert pipeline_lock.status() is None
