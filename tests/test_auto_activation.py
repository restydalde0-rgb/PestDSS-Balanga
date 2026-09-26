"""A finished training run goes live on its own -- no approval step.

WHAT CHANGED, AND WHY
The administrator asked for the pipeline to be automated all the way: a
dataset import (or restore) trains the crop's model AND puts it live, and the
same for the forecast the pipeline produces. The Awaiting Approval step is
gone. They chose "always use the newest": no score comparison gates it.

WHAT IS TESTED
  1. A successful classifier run registers its version and activates it, via
     the SAME path Approve & Activate used (verified package, deployed files
     snapshotted first, decision written beside the active pointer), with the
     reviewer recorded as "<user> (automatic)".
  2. If activation fails, the run says so, the previous model stays live, and
     the new version is KEPT (not discarded) so the version history can still
     put it live.
  3. A forecast produced by an import or restore is approved and activated
     automatically; one started by hand on Forecast Model Management is not.
  4. The 'restore' trigger is a recognised pipeline trigger.

SANDBOX -- IN FROM THE FIRST LINE
Real subprocesses are refused for both engines; the only "training" is a fake
that writes a package into the candidate directory the run hands it. `box`
redirects models/, versions/, logs and the registry database into a throw-away
tree, with the crop tables COPIED in. The job-state mirrors and pipeline lock
are per-test (conftest), which hashes every live file around the session.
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
    monkeypatch.setattr(fops, 'LOG_DIR', str(tmp_path / 'forecast_logs'))
    assert os.path.abspath(mlops.DB_PATH) != os.path.abspath(LIVE_DB)
    yield


@pytest.fixture
def box(tmp_path, monkeypatch):
    root = tempfile.mkdtemp(prefix='_pytest_auto_', dir=REPO_ROOT)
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
    monkeypatch.setattr(model_review, 'log_action', lambda *a, **k: None)
    monkeypatch.setattr(mlops.interpreter, 'resolve',
                        lambda: types.SimpleNamespace(path=sys.executable,
                                                      source='t'))
    # The fake package passes the content checks by construction; what is
    # under test is what happens AFTER a run is verified.
    monkeypatch.setattr(mlops, '_verify_candidate',
                        lambda track, cand_dir, ts: (True, '', {}))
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
            # Real pickles: the restore path loads every model file before it
            # lets a version go live, and refuses one that does not load.
            joblib.dump({'marker': marker, 'name': name}, path)
            continue
        with io.open(path, 'w', encoding='utf-8') as f:
            if name.endswith('.json'):
                json.dump({'marker': marker}, f)
            else:
                f.write('%s:%s' % (marker, name))
    crop = mlops.RANGES_CROP_NAME[track]
    with io.open(os.path.join(dest, mlops.RANGES_FILE), 'w',
                 encoding='utf-8') as f:
        json.dump({'note': 'n', 'input_features': ['temp'],
                   'ranges': {crop: {'n_rows': 10, 'features': {
                       'temp': {'min': 20, 'max': 30, 'p01': 21, 'p99': 29}}}},
                   mlops.RANGES_PARTIAL_KEY: crop}, f)


def _fake_training(marker='fresh'):
    """A Popen stand-in that writes a package where the run told it to --
    the candidate directory, passed as PESTDSS_MODELS_OUT -- and exits 0."""
    def _popen(args, cwd=None, stdout=None, stderr=None, env=None):
        out = (env or {}).get(P.MODELS_OUT_ENV)
        assert out and os.path.abspath(out).startswith(
            os.path.abspath(mlops.VERSIONS_DIR)), 'training wrote outside the sandbox'
        _write_package(out, args[-1].replace('train_', ''), marker)
        return types.SimpleNamespace(wait=lambda timeout=None: 0)
    return _popen


def _deploy_old(box, track='mango'):
    """An active version whose files are the deployed ones."""
    label = '%s_vOLD' % track
    d = os.path.join(box.versions, label)
    _write_package(d, track, 'old')
    _write_package(box.models, track, 'old')
    box.conn.execute(
        "INSERT INTO model_versions (track, version_label, archive_dir, "
        "metrics_json, trained_by, active, dataset_fingerprint, status) "
        "VALUES (?, ?, ?, '{}', 'pytest', 1, ?, 'approved')",
        (track, label, os.path.relpath(d, box.root).replace(os.sep, '/'),
         json.dumps({track: 'FP-%s' % track})))
    box.conn.commit()
    return label


def _rows(box, track='mango'):
    return [dict(r) for r in box.conn.execute(
        'SELECT * FROM model_versions WHERE track = ? ORDER BY id', (track,))]


def _train(task='train_mango'):
    ok, msg = mlops.start_task(task, 'pytest')
    assert ok, msg
    deadline = time.time() + 60
    while mlops._job['running'] and time.time() < deadline:
        time.sleep(0.02)
    assert not mlops._job['running'], 'the job never finished'
    return mlops._job['last_result']


def _deployed_marker(box, track='mango'):
    name = [n for n in mlops.TRACK_FILES[track] if n.endswith('.pkl')][0]
    return joblib.load(os.path.join(box.models, name))['marker']


# ══════════════════════════════════════════════ 1-2. the classifier

def test_a_finished_run_goes_live_without_anyone_approving_it(box, monkeypatch):
    """THE GUARD. Trained -> registered -> live, in one run, with the decision
    recorded as automatic."""
    old = _deploy_old(box)
    monkeypatch.setattr(mlops, 'subprocess', types.SimpleNamespace(
        Popen=_fake_training('fresh'), STDOUT=_sp.STDOUT,
        TimeoutExpired=_sp.TimeoutExpired))

    result = _train()

    assert result['status'] == 'Success', result['detail']
    assert 'is now the live model' in result['detail']
    rows = {r['version_label']: r for r in _rows(box)}
    new = rows[result['version']]
    assert new['active'] == 1 and new['status'] == 'approved'
    assert new['reviewed_by'] == 'pytest (automatic)'
    assert new['review_note'] == mlops.AUTO_NOTE
    assert rows[old]['active'] == 0
    assert _deployed_marker(box) == 'fresh', \
        'the new model was recorded as live but its files were not deployed'
    assert pipeline_lock.status() is None


def test_activation_runs_inside_the_runs_own_lock_and_slot(box, monkeypatch):
    """It happens before the lock is released and the slot is freed, so nothing
    can start between "trained" and "live"."""
    _deploy_old(box)
    monkeypatch.setattr(mlops, 'subprocess', types.SimpleNamespace(
        Popen=_fake_training(), STDOUT=_sp.STDOUT,
        TimeoutExpired=_sp.TimeoutExpired))
    seen = {}
    real = model_review.approve

    def _watch(vid, user, note='', lock_token=None, pipeline_run=False):
        holder = pipeline_lock.status()
        seen.update(running=mlops._job['running'], pipeline_run=pipeline_run,
                    lock_held=bool(holder),
                    same_token=bool(holder) and holder.get('token') == lock_token)
        return real(vid, user, note=note, lock_token=lock_token,
                    pipeline_run=pipeline_run)
    monkeypatch.setattr(model_review, 'approve', _watch)

    assert _train()['status'] == 'Success'
    assert seen == {'running': True, 'pipeline_run': True, 'lock_held': True,
                    'same_token': True}


def test_a_failed_activation_keeps_the_old_model_and_the_new_version(
        box, monkeypatch):
    old = _deploy_old(box)
    monkeypatch.setattr(mlops, 'subprocess', types.SimpleNamespace(
        Popen=_fake_training(), STDOUT=_sp.STDOUT,
        TimeoutExpired=_sp.TimeoutExpired))
    monkeypatch.setattr(model_review, 'approve',
                        lambda *a, **k: (False, 'The archive is incomplete.'))

    result = _train()

    assert result['status'] == 'Failed'
    assert 'could not be activated' in result['detail']
    assert 'The archive is incomplete.' in result['detail']
    assert 'previous model is still live' in result['detail']
    rows = {r['version_label']: r for r in _rows(box)}
    assert rows[old]['active'] == 1
    new = rows[result['version']]
    assert new['active'] == 0 and new['status'] == 'candidate'
    assert os.path.isdir(os.path.join(box.versions, result['version'])), \
        'a verified, registered version was discarded'
    assert _deployed_marker(box) == 'old'
    run = pr.latest(box.db, pr.SYSTEM_CLASSIFIER, 'mango')
    assert run['outcome'] == pr.OUTCOME_FAILED and run['stage'] == 'activation'


def test_an_activation_fault_never_strands_the_run(box, monkeypatch):
    _deploy_old(box)
    monkeypatch.setattr(mlops, 'subprocess', types.SimpleNamespace(
        Popen=_fake_training(), STDOUT=_sp.STDOUT,
        TimeoutExpired=_sp.TimeoutExpired))

    def _boom(*_a, **_k):
        raise RuntimeError('registry exploded')
    monkeypatch.setattr(model_review, 'approve', _boom)

    result = _train()
    assert result['status'] == 'Failed'
    assert 'registry exploded' in result['detail']
    assert pipeline_lock.status() is None, 'the lock was stranded'


def test_only_the_run_itself_may_activate_while_a_run_is_live(box, monkeypatch):
    """pipeline_run=True is how the run gets past "a training job is running";
    an ordinary restore during a run is still refused."""
    _deploy_old(box)
    other = '%s_vOTHER' % 'mango'
    d = os.path.join(box.versions, other)
    _write_package(d, 'mango', 'other')
    box.conn.execute(
        "INSERT INTO model_versions (track, version_label, archive_dir, "
        "metrics_json, trained_by, active, dataset_fingerprint, status) "
        "VALUES ('mango', ?, ?, '{}', 'pytest', 0, '{}', 'approved')",
        (other, os.path.relpath(d, box.root).replace(os.sep, '/')))
    box.conn.commit()
    vid = box.conn.execute('SELECT id FROM model_versions WHERE version_label=?',
                           (other,)).fetchone()[0]
    monkeypatch.setattr(mlops, 'get_status', lambda: {'running': True})
    ok, msg = model_restore.restore(vid, 'admin')
    assert not ok and 'training run is in progress' in msg


# ══════════════════════════════════════════════ 3. the forecast

@pytest.fixture
def fslot(monkeypatch, tmp_path):
    before = dict(fops._job)
    calls = []
    monkeypatch.setattr(fops, 'approve', lambda vid, user, note='': (
        calls.append(('approve', vid, user)) or (True, 'approved')))
    monkeypatch.setattr(fops, 'activate', lambda vid, user, is_restore=False: (
        calls.append(('activate', vid, user)) or (True, 'activated')))
    monkeypatch.setattr(fops, '_verify_run_outputs', lambda d: (True, []))
    monkeypatch.setattr(fops, '_insert_version',
                        lambda *a, **k: (41, 'candidate registered'))
    monkeypatch.setattr(fops, '_record_run', lambda *a, **k: None)
    monkeypatch.setattr(fops, 'log_action', lambda *a, **k: None)
    monkeypatch.setattr(fops, 'subprocess', types.SimpleNamespace(
        Popen=lambda *a, **k: types.SimpleNamespace(wait=lambda: 0),
        STDOUT=_sp.STDOUT, TimeoutExpired=_sp.TimeoutExpired))
    out = tmp_path / 'fc_out'
    out.mkdir()
    try:
        yield types.SimpleNamespace(calls=calls, out=str(out),
                                    log=str(tmp_path / 'fc.log'))
    finally:
        fops._job.clear()
        fops._job.update(before)


def _forecast_run(fslot, trigger):
    fops._job.update(running=True, started_ts=time.time(), run_id='F')
    fops._run('forecast_mango', 'forecast_mango_vT', fslot.out, fslot.log,
              ['python', 'x'], 'pytest', 'all', {}, trigger=trigger)
    return fops._job['last_result']


@pytest.mark.parametrize('trigger', [pr.TRIGGER_UPLOAD, pr.TRIGGER_RESTORE])
def test_a_pipeline_forecast_is_approved_and_activated_automatically(
        fslot, trigger):
    lr = _forecast_run(fslot, trigger)
    assert fslot.calls == [('approve', 41, 'pytest (automatic)'),
                           ('activate', 41, 'pytest (automatic)')]
    assert lr['status'] == 'Success'
    assert 'is now the live forecast' in lr['detail']


def test_a_forecast_started_by_hand_still_waits_for_approval(fslot):
    lr = _forecast_run(fslot, pr.TRIGGER_MANUAL)
    assert fslot.calls == []
    assert 'is now the live forecast' not in lr['detail']


def test_a_refused_forecast_activation_is_said_plainly(fslot, monkeypatch):
    monkeypatch.setattr(fops, 'activate',
                        lambda *a, **k: (False, 'Package verification failed.'))
    lr = _forecast_run(fslot, pr.TRIGGER_UPLOAD)
    assert 'could not be activated automatically' in lr['detail']
    assert 'Package verification failed.' in lr['detail']
    assert 'previous forecast is still live' in lr['detail']


# ══════════════════════════════════════════════ 4. triggers

def test_restore_is_a_recognised_trigger_and_matches_the_forecast_set():
    assert pr.TRIGGER_RESTORE in pr.TRIGGERS
    assert fops.AUTO_ACTIVATE_TRIGGERS == {pr.TRIGGER_UPLOAD, pr.TRIGGER_RESTORE,
                                       pr.TRIGGER_RETRAIN}
