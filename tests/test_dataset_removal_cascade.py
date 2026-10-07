"""Dataset removal cascades to the crop's deployed model and active forecast.

Removing a crop dataset now also removes that crop's model (model_removal) and
takes its active forecast out of service (forecast_ops.remove_active), in one
action under one pipeline lock. Every refusal any part would make is checked
first; if one would be refused, nothing is removed.

SANDBOXED THROUGHOUT. The dataset file, its backups and state live under
tmp_path; models/ and versions/ live in a _pytest_ directory with a throw-away
model registry; forecast rows go to the session's throw-away database
(PESTDSS_DB_PATH) and are removed afterwards. conftest's live-file hash guard
fails the session if any of this leaks into the real tree.
"""
import os
import shutil
import sqlite3
import tempfile
import types
import uuid

import pytest

from app import DB_PATH
from app import dataset_restore as dr
from app import datasets as ds
from app import forecast_ops, mlops, model_removal, model_restore, pipeline_lock
from app import schema_migrations as sm
from src import paths as P

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ── Sandbox ───────────────────────────────────────────────────────────────────

@pytest.fixture
def box(tmp_path, monkeypatch):
    """Sandboxed datasets, models/, model registry, and forecast rows."""
    root = tempfile.mkdtemp(prefix='_pytest_cascade_', dir=REPO_ROOT)
    models = os.path.join(root, 'models')
    versions = os.path.join(models, 'versions')
    os.makedirs(versions)
    db = str(tmp_path / 'registry.db')
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    conn.execute(sm.model_versions_ddl())
    conn.commit()

    monkeypatch.setattr(mlops, 'BASE_DIR', root)
    monkeypatch.setattr(mlops, 'MODELS_DIR', models)
    monkeypatch.setattr(mlops, 'VERSIONS_DIR', versions)
    monkeypatch.setattr(mlops, 'DB_PATH', db)
    monkeypatch.setattr(model_restore, 'DB_PATH', db)
    monkeypatch.setattr(model_removal, 'DB_PATH', db)
    monkeypatch.setattr(model_removal, 'STATE_DIR',
                        os.path.join(models, '_model_state'))
    monkeypatch.setattr(mlops, 'get_status', lambda: {'running': False})
    monkeypatch.setattr(mlops, '_current_dataset_fingerprints',
                        lambda track: {})
    monkeypatch.setattr(mlops, '_clear_prediction_caches', lambda: None)
    monkeypatch.setattr(forecast_ops, 'get_status', lambda: {'running': False})

    data = tmp_path / 'data'
    data.mkdir()
    live = {}
    for key in ('rice', 'mango', 'eggplant', 'weather'):
        path = data / ('%s.csv' % key)
        path.write_text('a,b\n1,2\n', encoding='utf-8')
        monkeypatch.setitem(ds.DATASETS[key], 'path', str(path))
        live[key] = str(path)
    monkeypatch.setattr(ds, 'BACKUP_ROOT', str(tmp_path / 'backups'))
    monkeypatch.setattr(ds, 'STATE_DIR', str(tmp_path / 'ds_state'))
    monkeypatch.setattr(ds, '_invalidate_caches', lambda: None)

    # Forecast rows: park any active row the session DB already has for these
    # tracks, and put it back afterwards.
    fconn = sqlite3.connect(DB_PATH)
    parked = [r[0] for r in fconn.execute(
        "SELECT id FROM forecast_versions WHERE active = 1 AND track IN "
        "('forecast_rice','forecast_mango','forecast_eggplant')")]
    fconn.execute("UPDATE forecast_versions SET active = 0 WHERE id IN (%s)"
                  % ','.join('?' * len(parked)), parked)
    fconn.commit()
    tag = '_pytest_cascade_' + uuid.uuid4().hex[:8]

    ns = types.SimpleNamespace(root=root, models=models, versions=versions,
                               db=db, conn=conn, live=live, tag=tag,
                               backups=str(tmp_path / 'backups'))
    try:
        yield ns
    finally:
        fconn.execute("DELETE FROM forecast_versions WHERE version_label LIKE ?",
                      (tag + '%',))
        fconn.execute("UPDATE forecast_versions SET active = 1 WHERE id IN (%s)"
                      % ','.join('?' * len(parked)), parked)
        fconn.commit()
        fconn.close()
        conn.close()
        shutil.rmtree(root, ignore_errors=True)


def deploy_model(box, track):
    for name in mlops.TRACK_FILES[track] + mlops.COMPANION_FILES.get(track, []):
        with open(os.path.join(box.models, name), 'wb') as f:
            f.write(b'artifact ' + name.encode())


def seed_forecast(box, crop_key):
    label = '%s_%s' % (box.tag, crop_key)
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        'INSERT INTO forecast_versions (track, crop, version_label, archive_dir, '
        'champion_method, approval_status, activation_status, active) '
        "VALUES (?, ?, ?, ?, 'seasonal_naive', 'approved', 'active', 1)",
        ('forecast_' + crop_key, crop_key.title(), label,
         'models/versions/' + label))
    conn.commit()
    conn.close()
    return label


def forecast_row(label):
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    row = conn.execute('SELECT * FROM forecast_versions WHERE version_label = ?',
                       (label,)).fetchone()
    conn.close()
    return dict(row)


def model_files(box):
    return sorted(n for n in os.listdir(box.models)
                  if os.path.isfile(os.path.join(box.models, n)))


def dataset_snapshots(box, key):
    d = os.path.join(box.backups, key)
    return sorted(os.listdir(d)) if os.path.isdir(d) else []


def audit_rows(action, target):
    conn = sqlite3.connect(DB_PATH)
    rows = conn.execute('SELECT status, details FROM audit_log WHERE action = ? '
                        'AND target = ? ORDER BY id', (action, target)).fetchall()
    conn.close()
    return rows


def assert_untouched(box, key, label, files_before):
    assert os.path.isfile(box.live[key]), 'the dataset was removed'
    assert dataset_snapshots(box, key) == [], 'a dataset snapshot was taken'
    assert model_files(box) == files_before, 'a model file was touched'
    assert box.conn.execute('SELECT COUNT(*) FROM model_versions').fetchone()[0] \
        == 0, 'a model snapshot row was written'
    if label:
        assert forecast_row(label)['active'] == 1, 'the forecast was removed'


# ── Standalone forecast removal ───────────────────────────────────────────────

def test_remove_active_forecast_flips_the_pointer_and_keeps_the_version(box):
    label = seed_forecast(box, 'rice')
    ok, message, info = forecast_ops.remove_active('forecast_rice', 'pytest')
    assert ok, message
    row = forecast_row(label)
    assert row['active'] == 0
    assert row['activation_status'] == 'removed'
    assert row['approval_status'] == 'approved', 'restore needs it approved'
    assert forecast_ops.active_version('forecast_rice') is None
    assert info['version_label'] == label
    assert pipeline_lock.status() is None, 'the lock was not released'


def test_remove_active_forecast_writes_its_own_audit_row(box):
    label = seed_forecast(box, 'rice')
    assert forecast_ops.remove_active('forecast_rice', 'pytest')[0]
    rows = audit_rows('Forecast Version Removed', label)
    assert len(rows) == 1 and rows[0][0] == 'Success'


def test_remove_active_forecast_is_refused_while_the_pipeline_lock_is_held(box):
    label = seed_forecast(box, 'rice')
    token = pipeline_lock.acquire('train', crop='mango', owner='someone')
    try:
        ok, message, info = forecast_ops.remove_active('forecast_rice', 'pytest')
    finally:
        pipeline_lock.release(token)
    assert ok is False and info is None
    assert 'in progress' in message
    assert forecast_row(label)['active'] == 1


def test_remove_active_forecast_is_refused_during_a_forecast_run(box, monkeypatch):
    label = seed_forecast(box, 'rice')
    monkeypatch.setattr(forecast_ops, 'get_status',
                        lambda: {'running': True, 'track': 'forecast_rice'})
    ok, message, _ = forecast_ops.remove_active('forecast_rice', 'pytest')
    assert ok is False and 'forecast run' in message
    assert forecast_row(label)['active'] == 1


def test_remove_active_forecast_with_nothing_active_is_refused(box):
    ok, message, _ = forecast_ops.remove_active('forecast_rice', 'pytest')
    assert ok is False and 'no active forecast' in message.lower()


def test_remove_active_forecast_rejects_an_unknown_track(box):
    ok, message, _ = forecast_ops.remove_active('forecast_bogus', 'pytest')
    assert ok is False and 'Unknown' in message


# ── The cascade ───────────────────────────────────────────────────────────────

def test_cascade_removes_dataset_model_and_forecast_together(box):
    deploy_model(box, 'rice')
    label = seed_forecast(box, 'rice')

    ok, message, result = dr.remove_with_dependents('rice', 'pytest')

    assert ok, message
    assert not os.path.exists(box.live['rice'])
    assert result['snapshot'] in dataset_snapshots(box, 'rice')
    assert model_files(box) == [], 'model artifacts were left deployed'
    assert result['model']['ok'] and result['model']['info']['version_label']
    assert forecast_row(label)['active'] == 0
    assert result['forecast']['ok']
    assert pipeline_lock.status() is None, 'the lock was not released'


def test_cascade_only_touches_the_crop_being_removed(box):
    deploy_model(box, 'rice')
    rice = seed_forecast(box, 'rice')
    other = seed_forecast(box, 'eggplant')
    assert dr.remove_with_dependents('rice', 'pytest')[0]
    assert os.path.isfile(box.live['mango'])
    assert os.path.isfile(box.live['eggplant'])
    assert forecast_row(other)['active'] == 1
    assert forecast_row(rice)['active'] == 0


def test_cascade_is_refused_while_the_pipeline_lock_is_held(box):
    deploy_model(box, 'rice')
    label = seed_forecast(box, 'rice')
    before = model_files(box)
    token = pipeline_lock.acquire('train', crop='rice', owner='someone')
    try:
        ok, message, result = dr.remove_with_dependents('rice', 'pytest')
    finally:
        pipeline_lock.release(token)
    assert ok is False and result['snapshot'] is None
    assert 'in progress' in message
    assert_untouched(box, 'rice', label, before)


def test_cascade_refuses_everything_when_the_model_would_be_refused(box):
    """Mango still served by the legacy shared files: model_removal refuses it,
    so the dataset and forecast must stay too."""
    for name in ('mango_pest_rf.pkl', 'mango_severity_rf.pkl',
                 'mango_pest_categories.pkl', P.LEGACY_CROP_FEATURE_COLS_FILE,
                 P.LEGACY_CROP_REPORT_FILE):
        with open(os.path.join(box.models, name), 'wb') as f:
            f.write(b'x')
    assert model_removal.served_by_legacy('mango')
    label = seed_forecast(box, 'mango')
    before = model_files(box)

    ok, message, result = dr.remove_with_dependents('mango', 'pytest')

    assert ok is False and result['snapshot'] is None
    assert 'model cannot be removed' in message and 'Train Mango first' in message
    assert_untouched(box, 'mango', label, before)


def test_cascade_refuses_everything_during_a_training_run(box, monkeypatch):
    deploy_model(box, 'rice')
    label = seed_forecast(box, 'rice')
    before = model_files(box)
    monkeypatch.setattr(mlops, 'get_status', lambda: {'running': True})
    ok, message, _ = dr.remove_with_dependents('rice', 'pytest')
    assert ok is False and 'training run' in message
    assert_untouched(box, 'rice', label, before)


def test_cascade_refuses_everything_during_a_forecast_run(box, monkeypatch):
    deploy_model(box, 'rice')
    label = seed_forecast(box, 'rice')
    before = model_files(box)
    monkeypatch.setattr(forecast_ops, 'get_status',
                        lambda: {'running': True, 'track': 'forecast_rice'})
    ok, message, _ = dr.remove_with_dependents('rice', 'pytest')
    assert ok is False and 'forecast cannot be removed' in message
    assert_untouched(box, 'rice', label, before)


def test_cascade_skips_a_model_and_forecast_that_are_not_there(box):
    ok, message, result = dr.remove_with_dependents('rice', 'pytest')
    assert ok, message
    assert not os.path.exists(box.live['rice'])
    assert result['model'] is None and result['forecast'] is None
    assert 'No deployed model' in message and 'No active forecast' in message


def test_cascade_stops_and_reports_when_the_model_removal_fails(box, monkeypatch):
    deploy_model(box, 'rice')
    label = seed_forecast(box, 'rice')
    monkeypatch.setattr(model_removal, 'remove',
                        lambda *a, **k: (False, 'disk said no.', None))
    ok, message, result = dr.remove_with_dependents('rice', 'pytest')
    assert ok is False
    assert result['snapshot'], 'the dataset removal must still be reported'
    assert 'disk said no.' in message and 'forecast was NOT removed' in message
    assert forecast_row(label)['active'] == 1, \
        'the forecast was removed after the model removal failed'


def test_weather_removal_does_not_cascade(box):
    deploy_model(box, 'rice')
    label = seed_forecast(box, 'rice')
    before = model_files(box)
    ok, message, result = dr.remove_with_dependents('weather', 'pytest')
    assert ok, message
    assert result['model'] is None and result['forecast'] is None
    assert model_files(box) == before
    assert forecast_row(label)['active'] == 1


# ── The route ─────────────────────────────────────────────────────────────────

def _post_remove(client, key, confirmed=True):
    """POST the remove form the way its dialog does (one-click confirm)."""
    data = {'csrf_token': client.csrf}
    if confirmed:
        data['confirmed'] = 'yes'
    return client.post('/admin/datasets/%s/remove' % key, data=data)


def test_route_cascade_writes_three_separate_audit_rows(box, admin_client):
    deploy_model(box, 'rice')
    label = seed_forecast(box, 'rice')
    before_ds = len(audit_rows('Dataset Removed', 'rice'))
    before_model = len(audit_rows('Model Removed', 'rice'))

    resp = _post_remove(admin_client, 'rice')

    assert resp.status_code in (302, 303)
    assert not os.path.exists(box.live['rice'])
    ds_rows = audit_rows('Dataset Removed', 'rice')[before_ds:]
    model_rows = audit_rows('Model Removed', 'rice')[before_model:]
    fc_rows = audit_rows('Forecast Version Removed', label)
    assert [r[0] for r in ds_rows] == ['Success']
    assert [r[0] for r in model_rows] == ['Success']
    assert 'preremoval' in model_rows[0][1]
    assert [r[0] for r in fc_rows] == ['Success']


def test_route_confirmation_is_still_enforced_server_side(box, admin_client):
    deploy_model(box, 'rice')
    label = seed_forecast(box, 'rice')
    before = model_files(box)
    resp = _post_remove(admin_client, 'rice', confirmed=False)
    assert resp.status_code in (302, 303)
    assert_untouched(box, 'rice', label, before)


def test_route_refused_while_locked_changes_nothing(box, admin_client):
    deploy_model(box, 'rice')
    label = seed_forecast(box, 'rice')
    before = model_files(box)
    token = pipeline_lock.acquire('forecast', crop='rice', owner='someone')
    try:
        _post_remove(admin_client, 'rice')
    finally:
        pipeline_lock.release(token)
    assert_untouched(box, 'rice', label, before)
    assert audit_rows('Dataset Removed', 'rice')[-1][0] == 'Failed'


def test_route_logs_a_failed_model_row_when_the_model_step_fails(
        box, admin_client, monkeypatch):
    deploy_model(box, 'rice')
    seed_forecast(box, 'rice')
    monkeypatch.setattr(model_removal, 'remove',
                        lambda *a, **k: (False, 'disk said no.', None))
    _post_remove(admin_client, 'rice')
    assert audit_rows('Dataset Removed', 'rice')[-1][0] == 'Success'
    last = audit_rows('Model Removed', 'rice')[-1]
    assert last[0] == 'Failed' and 'disk said no.' in last[1]


def test_modal_warns_that_the_model_and_forecast_go_too(admin_client):
    html = admin_client.get('/admin/datasets').get_data(as_text=True)
    # One dataset: the one Remove dialog says the models and forecasts go too.
    assert 'together with their models and forecasts' in html
    assert 'No model is deleted' not in html
