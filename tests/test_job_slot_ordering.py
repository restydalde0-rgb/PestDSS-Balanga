"""The job slot is freed LAST, after every bit of cleanup.

THE RACE THIS CLOSES
The worker used to publish `running=False` and only then discard the candidate
directory and release the pipeline lock. Anything watching the slot -- the ML
page, model_restore, model_removal -- could therefore see "idle" while an
orphan directory still sat in models/versions/ and the lock was still held.
It showed up as two intermittent test failures (an orphan directory listed
before the worker deleted it; a lock still held after the slot went free), but
the real hazard is a restore or a removal starting against a half-cleaned run.

HOW THIS IS TESTED, AND WHY NOT BY TIMING
A test that polls for the window would be a race about a race: it passes
whenever the window happens to close first. These tests instrument the ORDER
instead. Each cleanup step records what the job slot said at the moment it ran,
and the assertion is that cleanup ran while the slot was still claimed. That is
the property the fix establishes, and it holds on a fast machine and a slow one
alike.

SANDBOX -- IN FROM THE FIRST LINE
The autouse fixture below refuses a real subprocess for BOTH engines before any
test can assert anything, and hides the live models directory; `box` redirects
models/, versions/, the registry database and the dataset state into a
throw-away tree, with the crop tables COPIED in. The pipeline lock file is
per-test (conftest). Nothing trains, forecasts or touches a live file;
tests/conftest.py hashes every live file and the live predictions.db around the
session as the independent check.
"""
import os
import shutil
import sqlite3
import subprocess as _sp
import sys
import tempfile
import time
import types

import pandas as pd
import pytest

from app import datasets as ds
from app import forecast_ops as fops
from app import mlops, model_restore, model_review
from app import pipeline_lock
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

    def _refuse_training(*_a, **_k):
        raise AssertionError('a test in this module tried to launch a real '
                             'training subprocess')

    def _refuse_forecast(*_a, **_k):
        raise AssertionError('a test in this module tried to launch a real '
                             'FORECAST subprocess')

    monkeypatch.setattr(mlops, 'subprocess',
                        types.SimpleNamespace(Popen=_refuse_training,
                                              STDOUT=_sp.STDOUT,
                                              TimeoutExpired=_sp.TimeoutExpired))
    monkeypatch.setattr(fops, 'subprocess',
                        types.SimpleNamespace(Popen=_refuse_forecast,
                                              STDOUT=_sp.STDOUT,
                                              TimeoutExpired=_sp.TimeoutExpired))
    assert os.path.abspath(mlops.DB_PATH) != os.path.abspath(LIVE_DB)
    yield


def test_the_module_sandbox_holds():
    with pytest.raises(AssertionError, match='real training subprocess'):
        mlops.subprocess.Popen(['echo'])
    with pytest.raises(AssertionError, match='real FORECAST'):
        fops.subprocess.Popen(['echo'])


@pytest.fixture
def box(tmp_path, monkeypatch):
    root = tempfile.mkdtemp(prefix='_pytest_slot_', dir=REPO_ROOT)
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
                           (fops, 'DB_PATH', db),
                           (model_restore, 'DB_PATH', db),
                           (model_review, 'DB_PATH', db)):
        monkeypatch.setattr(mod, attr, val)
    monkeypatch.setattr(mlops, 'get_status', lambda: {'running': False})
    monkeypatch.setattr(mlops, '_current_dataset_fingerprints',
                        lambda t: {t: 'FP-%s' % t})
    monkeypatch.setattr(mlops, '_clear_prediction_caches', lambda: None)
    monkeypatch.setattr(mlops, 'log_action', lambda *a, **k: None)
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


@pytest.fixture
def witness(monkeypatch):
    """Record what the job slot said at the moment each cleanup step ran.

    The steps still do their real work -- this only watches them."""
    seen = {'discard': [], 'release': []}
    real_discard = mlops._discard_candidate
    real_release = pipeline_lock.release

    def _discard(cand_dir):
        seen['discard'].append({'running': mlops._job['running'],
                                'dir': cand_dir,
                                'existed': bool(cand_dir) and os.path.isdir(cand_dir)})
        return real_discard(cand_dir)

    def _release(token):
        seen['release'].append({'running': mlops._job['running']})
        return real_release(token)

    monkeypatch.setattr(mlops, '_discard_candidate', _discard)
    monkeypatch.setattr(pipeline_lock, 'release', _release)
    return seen


def _popen_returning(rc):
    return lambda *a, **k: types.SimpleNamespace(wait=lambda timeout=None: rc)


def _install_popen(monkeypatch, popen):
    monkeypatch.setattr(mlops, 'subprocess',
                        types.SimpleNamespace(Popen=popen, STDOUT=_sp.STDOUT,
                                              TimeoutExpired=_sp.TimeoutExpired))


def _train(task='train_mango', lock_token=None):
    ok, msg = mlops.start_task(task, 'pytest', lock_token=lock_token)
    assert ok, msg
    deadline = time.time() + 60
    while mlops._job['running'] and time.time() < deadline:
        time.sleep(0.02)
    assert not mlops._job['running'], 'the job never finished'
    return mlops._job['last_result']


# ── the ordering ──────────────────────────────────────────────────────────────

def test_a_crashed_run_discards_its_candidate_before_freeing_the_slot(
        box, witness, monkeypatch):
    """THE GUARD. This is the race: the crash path used to free the slot first,
    so an orphan directory was visible to anything that looked."""
    class _Broken:
        def wait(self, timeout=None):
            raise RuntimeError('worker blew up')
    _install_popen(monkeypatch, lambda *a, **k: _Broken())

    result = _train()

    assert result['status'] == 'Failed'
    assert witness['discard'], 'the crashed run never discarded its candidate'
    assert all(step['running'] for step in witness['discard']), \
        'the candidate was discarded AFTER the job slot was freed'
    assert os.listdir(box.versions) == [], 'an orphan candidate directory is left'


def test_a_failed_run_discards_its_candidate_before_freeing_the_slot(
        box, witness, monkeypatch):
    _install_popen(monkeypatch, _popen_returning(1))
    result = _train()
    assert result['status'] == 'Failed'
    assert witness['discard'] and all(s['running'] for s in witness['discard'])
    assert os.listdir(box.versions) == []


def test_a_blocked_run_discards_its_candidate_before_freeing_the_slot(
        box, witness, monkeypatch):
    _install_popen(monkeypatch, lambda *a, **k: pytest.fail('a blocked run launched'))
    path = ds.DATASETS['mango']['path']
    pd.read_csv(path).head(5).to_csv(path, index=False)

    result = _train()

    assert result['status'] == mlops.STATUS_BLOCKED
    assert witness['discard'] and all(s['running'] for s in witness['discard'])
    assert os.listdir(box.versions) == []


def test_the_lock_is_released_before_the_slot_is_freed(box, witness, monkeypatch):
    """The other half of the same race: a run whose slot read idle while its
    lock was still held made the two disagree about whether it had finished."""
    _install_popen(monkeypatch, _popen_returning(1))
    # Not released here: a borrowed lock is the WORKER's to give back when the
    # run ends (see mlops.start_task). Releasing it in the test as well would
    # add a second, later release to the witness and prove nothing.
    token = pipeline_lock.acquire('import', crop='mango', owner='pytest')
    _train(lock_token=token)

    assert witness['release'], 'the borrowed lock was never released'
    assert all(step['running'] for step in witness['release']), \
        'the lock was released AFTER the job slot was freed'
    assert pipeline_lock.status() is None


def test_nothing_sees_the_slot_free_while_the_lock_is_held(box, monkeypatch):
    """Stated the way a caller experiences it: at the moment the slot reads
    idle, the lock is gone and the versions tree is clean."""
    _install_popen(monkeypatch, _popen_returning(1))
    token = pipeline_lock.acquire('import', crop='mango', owner='pytest')
    ok, msg = mlops.start_task('train_mango', 'pytest', lock_token=token)
    assert ok, msg

    deadline = time.time() + 60
    while mlops._job['running'] and time.time() < deadline:
        time.sleep(0.01)
    # Read once, immediately: no settling time, no second chance.
    lock_now = pipeline_lock.status()
    versions_now = os.listdir(box.versions)

    assert not mlops._job['running']
    assert lock_now is None, 'the slot read idle while the lock was still held'
    assert versions_now == [], 'the slot read idle with a candidate still on disk'


# ── the result itself is not lost by moving when it is published ─────────────

def test_the_result_still_reaches_the_slot_on_every_path(box, monkeypatch):
    _install_popen(monkeypatch, _popen_returning(1))
    assert _train()['status'] == 'Failed'

    _install_popen(monkeypatch, _popen_returning(0))
    monkeypatch.setattr(mlops, '_verify_candidate',
                        lambda track, cand_dir, ts: (True, '', {}))
    monkeypatch.setattr(mlops, '_register_candidate',
                        lambda *a, **k: 'mango_vORDERED')
    monkeypatch.setattr(mlops, '_activate_automatically',
                        lambda *a, **k: (True, 'activated'))
    ok_result = _train()
    assert ok_result['status'] == 'Success'
    assert ok_result['version'] == 'mango_vORDERED'
    assert ok_result['finished_at'] and ok_result['elapsed_seconds'] is not None


def test_a_blocked_run_is_still_not_reported_as_a_failure(box, monkeypatch):
    """STATUS_BLOCKED survives the move: model_status() reads this, and calling
    a blocked run 'Failed' would libel a perfectly healthy deployed model."""
    _install_popen(monkeypatch, lambda *a, **k: pytest.fail('a blocked run launched'))
    path = ds.DATASETS['mango']['path']
    pd.read_csv(path).head(5).to_csv(path, index=False)
    result = _train()
    assert result['status'] == mlops.STATUS_BLOCKED
    assert result['readiness'], 'the readiness report was dropped'
