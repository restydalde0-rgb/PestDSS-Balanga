"""Restoring a crop dataset runs the same automated pipeline an import does.

THE GAP
An import trained the crop's model on its own; restoring a dataset did not.
With the removal cascade taking the model and forecast down with the dataset,
a remove-then-restore left the crop with nothing serving predictions until
someone retrained it by hand.

WHAT IS TESTED
  1. The restore route takes ONE pipeline lock, restores inside it and hands
     the same lock to the training run, with trigger 'restore'. A refusal to
     train never undoes the restore; the weather dataset trains nothing.
  2. If the retrain after a restore cannot put a new model live, the model the
     removal took down is put back -- but only after a RESTORE (after an
     import the data is new), and only if no model is deployed.
  3. Same for the forecast: a restore whose data produces no live forecast
     puts back the forecast the removal took out of service.

SANDBOX -- IN FROM THE FIRST LINE
Real subprocesses are refused for both engines. `box` redirects models/,
versions/, logs, the registry database, the dataset files, their state and
their snapshots into a throw-away tree (tables COPIED in). Lock and job-state
files are per-test (conftest), which hashes every live file around the session.
"""
import io
import json
import os
import shutil
import sqlite3
import subprocess as _sp
import sys
import tempfile
import time
import types

import joblib
import pandas as pd
import pytest

from app import datasets as ds
from app import forecast_ops as fops
from app import mlops, model_restore, model_review
from app import pipeline_lock
from app import pipeline_runs as pr
from app import schema_migrations as sm
from src import paths as P

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE_DB = os.path.join(REPO_ROOT, 'predictions.db')


@pytest.fixture(autouse=True)
def _nothing_here_can_reach_a_live_path(tmp_path, monkeypatch):
    monkeypatch.delenv(P.MODELS_OUT_ENV, raising=False)
    deployed = tmp_path / '_deployed_sandbox'
    deployed.mkdir(exist_ok=True)
    monkeypatch.setattr(P, 'MODELS_DIR', str(deployed))

    def _refuse(*_a, **_k):
        raise AssertionError('a test in this module tried to launch a real '
                             'subprocess')

    for mod in (mlops, fops):
        monkeypatch.setattr(mod, 'subprocess',
                            types.SimpleNamespace(Popen=_refuse,
                                                  STDOUT=_sp.STDOUT,
                                                  TimeoutExpired=_sp.TimeoutExpired))
    assert os.path.abspath(mlops.DB_PATH) != os.path.abspath(LIVE_DB)
    yield


@pytest.fixture
def box(tmp_path, monkeypatch):
    root = tempfile.mkdtemp(prefix='_pytest_restorepipe_', dir=REPO_ROOT)
    models = os.path.join(root, 'models')
    versions = os.path.join(models, 'versions')
    os.makedirs(versions)
    data = os.path.join(root, 'data')
    os.makedirs(data)
    for key, meta in ds.DATASETS.items():
        dest = os.path.join(data, os.path.basename(meta['path']))
        if os.path.exists(meta['path']):
            shutil.copy2(meta['path'], dest)
        monkeypatch.setitem(ds.DATASETS[key], 'path', dest)
    monkeypatch.setattr(ds, 'STATE_DIR', os.path.join(root, 'ds_state'))
    monkeypatch.setattr(ds, 'BACKUP_ROOT', os.path.join(root, 'ds_backups'))
    monkeypatch.setattr(ds, '_invalidate_caches', lambda: None)

    db = str(tmp_path / 'reg.db')
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    conn.execute(sm.model_versions_ddl())
    sm.add_review_columns(conn)
    conn.commit()
    for mod, attr, val in ((mlops, 'BASE_DIR', root),
                           (mlops, 'MODELS_DIR', models),
                           (mlops, 'VERSIONS_DIR', versions),
                           (mlops, 'ML_LOG_DIR', os.path.join(root, 'logs')),
                           (mlops, 'ML_RUN_BACKUP_DIR', os.path.join(root, 'bk')),
                           (mlops, 'DB_PATH', db),
                           (model_restore, 'DB_PATH', db),
                           (model_review, 'DB_PATH', db)):
        monkeypatch.setattr(mod, attr, val)
    monkeypatch.setattr(mlops, '_current_dataset_fingerprints',
                        lambda t: {t: 'FP-%s' % t})
    monkeypatch.setattr(mlops, '_clear_prediction_caches', lambda: None)
    monkeypatch.setattr(mlops, 'log_action', lambda *a, **k: None)
    monkeypatch.setattr(model_restore, 'log_action', lambda *a, **k: None)
    monkeypatch.setattr(mlops.interpreter, 'resolve',
                        lambda: types.SimpleNamespace(path=sys.executable,
                                                      source='t'))
    job_before = dict(mlops._job)
    try:
        yield types.SimpleNamespace(root=root, models=models, versions=versions,
                                    db=db, conn=conn)
    finally:
        deadline = time.time() + 15
        while mlops._job['running'] and time.time() < deadline:
            time.sleep(0.05)
        mlops._job.clear()
        mlops._job.update(job_before)
        conn.close()
        shutil.rmtree(root, ignore_errors=True)


def _write_package(dest, track, marker):
    os.makedirs(dest, exist_ok=True)
    for name in (list(mlops.TRACK_FILES[track])
                 + list(mlops.COMPANION_FILES.get(track, []))):
        path = os.path.join(dest, name)
        if name.endswith('.pkl'):
            joblib.dump({'marker': marker, 'name': name}, path)
            continue
        with io.open(path, 'w', encoding='utf-8') as f:
            json.dump({'marker': marker}, f)


def _preremoval_version(box, track='mango'):
    """What the cascade leaves when it removes a model: an inactive
    <track>_v..._preremoval version, and no deployed files."""
    label = '%s_v20260924_003500_preremoval' % track
    d = os.path.join(box.versions, label)
    _write_package(d, track, 'removed')
    box.conn.execute(
        "INSERT INTO model_versions (track, version_label, archive_dir, "
        "metrics_json, trained_by, active, dataset_fingerprint) "
        "VALUES (?, ?, ?, '{}', 'pytest', 0, ?)",
        (track, label, os.path.relpath(d, box.root).replace(os.sep, '/'),
         json.dumps({track: 'FP-%s' % track})))
    box.conn.commit()
    return label


def _row(box, label):
    return dict(box.conn.execute('SELECT * FROM model_versions '
                                 'WHERE version_label = ?', (label,)).fetchone())


def _deployed_marker(box, track='mango'):
    name = [n for n in mlops.TRACK_FILES[track] if n.endswith('.pkl')][0]
    path = os.path.join(box.models, name)
    return joblib.load(path)['marker'] if os.path.isfile(path) else None


def _block_training(key='mango'):
    """Too few rows per class: the readiness gate refuses -- a deterministic
    'retraining could not produce a model'."""
    path = ds.DATASETS[key]['path']
    pd.read_csv(path).head(5).to_csv(path, index=False)


def _no_forecast_phase(monkeypatch, active=True):
    monkeypatch.setattr(fops, 'run_chained',
                        lambda *a, **k: {'started': False,
                                         'outcome': pr.OUTCOME_NOT_PRODUCED,
                                         'reason': 'no forecast'})
    monkeypatch.setattr(fops, 'active_version',
                        lambda t: {'id': 1} if active else None)


def _run_with(trigger, key='mango'):
    token = pipeline_lock.acquire('dataset_restore', crop=key, owner='pytest')
    ok, msg = mlops.start_task('train_%s' % key, 'pytest', lock_token=token,
                               trigger=trigger)
    assert ok, msg
    deadline = time.time() + 60
    while mlops._job['running'] and time.time() < deadline:
        time.sleep(0.02)
    assert not mlops._job['running']
    return mlops._job['last_result']


# ══════════════════════════════════════════════ 1. the route

@pytest.fixture
def started(monkeypatch):
    calls = []

    def _start(task, username, candidate=True, lock_token=None, run_id=None,
               trigger=None):
        holder = pipeline_lock.status()
        calls.append({'task': task, 'trigger': trigger, 'token': lock_token,
                      'lock_is_that_token': bool(holder)
                      and holder.get('token') == lock_token})
        return True, 'started'
    monkeypatch.setattr(mlops, 'start_task', _start)
    return calls


def _snapshot(key):
    name = ds.backup(key)
    assert name, 'no snapshot was taken'
    return name


def test_restoring_a_crop_dataset_starts_its_pipeline(admin_client, box,
                                                      started):
    """THE GUARD. One lock: taken, restored inside, handed to training."""
    name = _snapshot('mango')
    resp = admin_client.post('/admin/datasets/mango/restore',
                             data={'snapshot': name,
                                   'csrf_token': admin_client.csrf})
    assert resp.status_code in (302, 303)
    assert len(started) == 1
    call = started[0]
    assert call['task'] == 'train_mango'
    assert call['trigger'] == pr.TRIGGER_RESTORE
    assert call['token'] and call['lock_is_that_token'], \
        'training did not receive the lock the restore held'
    # Handed over: the route must NOT release it -- the run does.
    assert pipeline_lock.status()['token'] == call['token']
    pipeline_lock.release(call['token'])
    with admin_client.session_transaction() as sess:
        text = ' '.join(m for _c, m in sess.get('_flashes', []))
    assert 'Training started automatically' in text


def test_a_training_refusal_releases_the_lock_and_keeps_the_restore(
        admin_client, box, monkeypatch):
    name = _snapshot('mango')
    path = ds.DATASETS['mango']['path']
    restored_bytes = open(os.path.join(ds.BACKUP_ROOT, 'mango', name), 'rb').read()
    with open(path, 'ab') as f:                  # make the live file differ
        f.write(b'')
    monkeypatch.setattr(mlops, 'start_task',
                        lambda *a, **k: (False, 'No Python interpreter found.'))
    admin_client.post('/admin/datasets/mango/restore',
                      data={'snapshot': name, 'csrf_token': admin_client.csrf})
    assert pipeline_lock.status() is None, 'the lock was left held'
    assert open(path, 'rb').read() == restored_bytes, 'the restore was undone'
    with admin_client.session_transaction() as sess:
        text = ' '.join(m for _c, m in sess.get('_flashes', []))
    assert 'Training could not start: No Python interpreter found.' in text


def test_restoring_the_weather_dataset_trains_nothing(admin_client, box,
                                                      started):
    name = _snapshot('weather')
    admin_client.post('/admin/datasets/weather/restore',
                      data={'snapshot': name, 'csrf_token': admin_client.csrf})
    assert started == []
    assert pipeline_lock.status() is None


def test_a_busy_pipeline_refuses_the_restore_before_touching_anything(
        admin_client, box, started):
    name = _snapshot('mango')
    path = ds.DATASETS['mango']['path']
    before = open(path, 'rb').read()
    other = pipeline_lock.acquire('train', crop='rice', owner='someone')
    try:
        admin_client.post('/admin/datasets/mango/restore',
                          data={'snapshot': name,
                                'csrf_token': admin_client.csrf})
    finally:
        pipeline_lock.release(other)
    assert started == []
    assert open(path, 'rb').read() == before


# ══════════════════════════════════════════════ 2. the model safety net

def test_a_restore_that_cannot_retrain_puts_the_removed_model_back(
        box, monkeypatch):
    _no_forecast_phase(monkeypatch)
    label = _preremoval_version(box)
    _block_training()
    assert _deployed_marker(box) is None

    result = _run_with(pr.TRIGGER_RESTORE)

    assert result['status'] == mlops.STATUS_BLOCKED
    assert _row(box, label)['active'] == 1
    assert _deployed_marker(box) == 'removed'
    assert 'was put back' in result['detail'] and label in result['detail']
    assert pipeline_lock.status() is None


def test_after_an_import_the_old_model_is_not_revived(box, monkeypatch):
    """New data: a model trained on the old table must not come back silently."""
    _no_forecast_phase(monkeypatch)
    label = _preremoval_version(box)
    _block_training()
    result = _run_with(pr.TRIGGER_UPLOAD)
    assert _row(box, label)['active'] == 0
    assert _deployed_marker(box) is None
    assert 'put back' not in result['detail']


def test_nothing_is_put_back_while_a_model_is_still_deployed(box, monkeypatch):
    _no_forecast_phase(monkeypatch)
    label = _preremoval_version(box)
    _write_package(box.models, 'mango', 'current')
    _block_training()
    _run_with(pr.TRIGGER_RESTORE)
    assert _row(box, label)['active'] == 0
    assert _deployed_marker(box) == 'current'


# ══════════════════════════════════════════════ 3. the forecast safety net

def test_a_restore_without_a_new_forecast_puts_the_removed_one_back(
        box, monkeypatch):
    _write_package(box.models, 'mango', 'current')     # classifier irrelevant
    _block_training()
    _no_forecast_phase(monkeypatch, active=False)
    calls = []
    monkeypatch.setattr(fops, 'restore_removed', lambda track, user: (
        calls.append((track, user)) or (True, 'forecast_mango_vOLD is live again.')))

    result = _run_with(pr.TRIGGER_RESTORE)

    assert calls == [('forecast_mango', 'pytest (automatic)')]
    assert 'forecast_mango_vOLD is live again.' in result['detail']
    log = open(result['log_path'], encoding='utf-8').read()
    assert '[Pipeline] Forecast put back' in log


def test_after_an_import_the_removed_forecast_stays_removed(box, monkeypatch):
    _write_package(box.models, 'mango', 'current')
    _block_training()
    _no_forecast_phase(monkeypatch, active=False)
    calls = []
    monkeypatch.setattr(fops, 'restore_removed',
                        lambda *a: calls.append(a) or (True, 'x'))
    _run_with(pr.TRIGGER_UPLOAD)
    assert calls == []


@pytest.fixture
def fdb(tmp_path, monkeypatch):
    """A forecast registry with the real table, in a throw-away database."""
    from app import create_app  # noqa: F401  (the app's schema is the truth)
    db = str(tmp_path / 'fc.db')
    src = sqlite3.connect(fops.DB_PATH)
    ddl = src.execute("SELECT sql FROM sqlite_master WHERE name = "
                      "'forecast_versions'").fetchone()[0]
    src.close()
    conn = sqlite3.connect(db)
    conn.execute(ddl)
    conn.commit()
    monkeypatch.setattr(fops, 'DB_PATH', db)
    yield conn
    conn.close()


def _fv(conn, label, status, active=0, deactivated='2026-09-24 00:35:00'):
    conn.execute(
        "INSERT INTO forecast_versions (track, crop, version_label, archive_dir, "
        "approval_status, activation_status, active, deactivated_at, run_status) "
        "VALUES ('forecast_mango', 'Mango', ?, ?, 'approved', ?, ?, ?, 'backtested')",
        (label, 'models/versions/' + label, status, active, deactivated))
    conn.commit()
    return conn.execute('SELECT id FROM forecast_versions WHERE version_label=?',
                        (label,)).fetchone()[0]


def test_restore_removed_picks_the_most_recently_removed_version(fdb,
                                                                 monkeypatch):
    _fv(fdb, 'forecast_mango_vA', 'removed', deactivated='2026-09-01 10:00:00')
    newest = _fv(fdb, 'forecast_mango_vB', 'removed',
                 deactivated='2026-09-24 00:35:00')
    _fv(fdb, 'forecast_mango_vC', 'superseded', deactivated='2026-09-25 00:00:00')
    seen = []
    monkeypatch.setattr(fops, 'restore',
                        lambda vid, user: seen.append(vid) or (True, 'ok'))
    ok, msg = fops.restore_removed('forecast_mango', 'pytest (automatic)')
    assert ok is True and seen == [newest]
    assert 'forecast_mango_vB' in msg


def test_restore_removed_does_nothing_when_nothing_applies(fdb, monkeypatch):
    monkeypatch.setattr(fops, 'restore', lambda *a: pytest.fail('restored'))
    assert fops.restore_removed('forecast_mango', 'x')[0] is None   # none removed
    _fv(fdb, 'forecast_mango_vLIVE', 'active', active=1)
    _fv(fdb, 'forecast_mango_vGONE', 'removed')
    assert fops.restore_removed('forecast_mango', 'x')[0] is None   # one is live
