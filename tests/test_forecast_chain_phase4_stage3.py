"""Phase 4 Stage 3: the forecast runs inside the pipeline's own held lock.

WHAT THIS STAGE ADDED
  * An upload-triggered training run chains a forecast after its classifier
    step and BEFORE releasing the pipeline lock, so both systems judge the
    same dataset in the same window.
  * forecast_ops.start_backtest accepts the pipeline's borrowed lock token: it
    stops the forecast refusing itself (the pipeline holds that crop's lock),
    and relabels the lock to the new 'forecast' purpose. The forecast NEVER
    acquires or releases that lock.
  * forecast_ops.run_chained waits for the run, keeps the borrowed lock's
    heartbeat fresh, and -- with no queue anywhere -- records
    "not produced: another forecast was running" if the single forecast slot
    is already taken.
  * Two pipeline_runs rows per upload, one per system, sharing run_group.
  * Manual training still chains nothing.

SANDBOX -- IN FROM THE FIRST LINE
  * The autouse fixture muzzles BOTH subprocesses: mlops cannot train and
    forecast_ops cannot forecast. Tests observe the chain through a recording
    stub on forecast_ops.run_chained / start_backtest; none of them runs a real
    forecast or a real training subprocess.
  * paths.MODELS_DIR, the datasets, the registry database, the versions tree
    and the pipeline lock file are all redirected (the lock by conftest's
    autouse per-test fixture).
  * tests/conftest.py hashes every live file and the live predictions.db
    around the session as the independent check.
"""
import os
import shutil
import sqlite3
import subprocess as _sp
import sys
import tempfile
import time
import types
import uuid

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
    """Both engines muzzled, before any test can assert anything."""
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


def test_the_module_sandbox_blocks_both_engines():
    with pytest.raises(AssertionError, match='real training subprocess'):
        mlops.subprocess.Popen(['echo'])
    with pytest.raises(AssertionError, match='real FORECAST'):
        fops.subprocess.Popen(['echo'])


@pytest.fixture
def box(tmp_path, monkeypatch):
    """Sandboxed models/, versions/, registry database and dataset copies."""
    root = tempfile.mkdtemp(prefix='_pytest_p4s3_', dir=REPO_ROOT)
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


def _rows(db_path, **where):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        sql = 'SELECT * FROM pipeline_runs'
        if where:
            sql += ' WHERE ' + ' AND '.join('%s = ?' % k for k in where)
        return [dict(r) for r in conn.execute(sql + ' ORDER BY id',
                                              list(where.values()))]
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()


def _popen_returning(rc):
    return lambda *a, **k: types.SimpleNamespace(wait=lambda timeout=None: rc)


def _install_popen(monkeypatch, popen):
    monkeypatch.setattr(mlops, 'subprocess',
                        types.SimpleNamespace(Popen=popen, STDOUT=_sp.STDOUT,
                                              TimeoutExpired=_sp.TimeoutExpired))


def _record_chain_calls(monkeypatch, result=None):
    """Observe the chain instead of running a forecast."""
    calls = []

    def _fake(track, username, lock_token, run_group, **kw):
        calls.append({'track': track, 'username': username,
                      'lock_token': lock_token, 'run_group': run_group,
                      'lock_at_call': pipeline_lock.status()})
        return result or {'started': True, 'status': 'Success'}

    monkeypatch.setattr(fops, 'run_chained', _fake)
    return calls


def _train(task='train_mango', lock_token=None):
    ok, msg = mlops.start_task(task, 'pytest', lock_token=lock_token)
    assert ok, msg
    deadline = time.time() + 60
    while mlops._job['running'] and time.time() < deadline:
        time.sleep(0.02)
    # The worker releases the lock AFTER clearing the slot; the chain runs in
    # between, so wait for the lock to go too before asserting on it.
    while pipeline_lock.status() and time.time() < deadline:
        time.sleep(0.02)
    return mlops._job['last_result']


def test_batch_runs_synchronously_and_keeps_its_lock(box, monkeypatch):
    _install_popen(monkeypatch, _popen_returning(1))
    calls = _record_chain_calls(monkeypatch)
    token = _upload_token()
    try:
        ok, msg = mlops.start_task('train_mango', 'pytest', lock_token=token,
                                  batch=True)
        assert ok, msg
        assert not mlops._job['running']
        assert pipeline_lock.status()['token'] == token
        assert len(calls) == 1
        assert mlops._job['last_result']['forecast']['status'] == 'Success'
    finally:
        pipeline_lock.release(token)


def _upload_token(crop='mango'):
    """A lock taken exactly as a dataset import takes it before handing over."""
    return pipeline_lock.acquire('import', crop=crop, owner='pytest')


# ══════════════════════════════════════════════ 1. when the chain fires

def test_an_upload_triggered_run_chains_the_forecast(box, monkeypatch):
    _install_popen(monkeypatch, _popen_returning(1))
    calls = _record_chain_calls(monkeypatch)
    token = _upload_token()
    _train(lock_token=token)

    assert len(calls) == 1, 'the upload-triggered run did not chain a forecast'
    assert calls[0]['track'] == 'forecast_mango'
    assert calls[0]['lock_token'] == token, 'the chain did not borrow the lock'
    assert calls[0]['run_group'], 'the chain carried no run group'


def test_manual_training_does_not_chain_a_forecast(box, monkeypatch):
    """ML Management stays classifier-only (D-A)."""
    _install_popen(monkeypatch, _popen_returning(1))
    calls = _record_chain_calls(monkeypatch)
    _train()
    assert calls == [], 'a manual Train chained a forecast'
    assert _rows(box.db)[0]['run_group'] is None


def test_a_blocked_classifier_still_lets_the_forecast_run(box, monkeypatch):
    """The two gates check unrelated things, so one blocking must not silence
    the other. There is no "skipped" state."""
    _install_popen(monkeypatch, lambda *a, **k: pytest.fail('blocked run launched'))
    calls = _record_chain_calls(monkeypatch)
    path = ds.DATASETS['mango']['path']
    pd.read_csv(path).head(5).to_csv(path, index=False)

    result = _train(lock_token=_upload_token())
    assert result['status'] == mlops.STATUS_BLOCKED
    assert len(calls) == 1, 'a blocked classifier stopped the forecast'


def test_a_crashed_classifier_still_lets_the_forecast_run(box, monkeypatch):
    class _Broken:
        def wait(self, timeout=None):
            raise RuntimeError('worker blew up')
    _install_popen(monkeypatch, lambda *a, **k: _Broken())
    calls = _record_chain_calls(monkeypatch)
    result = _train(lock_token=_upload_token())
    assert result['status'] == 'Failed'
    assert len(calls) == 1, 'a crashed classifier stopped the forecast'


def test_the_chain_runs_while_the_lock_is_still_held_and_releases_after(
        box, monkeypatch):
    """THE SEQUENCE GUARANTEE: same held lock, forecast after the classifier,
    release only once both are done."""
    _install_popen(monkeypatch, _popen_returning(1))
    calls = _record_chain_calls(monkeypatch)
    token = _upload_token()
    _train(lock_token=token)

    held = calls[0]['lock_at_call']
    assert held is not None, 'the lock was already released when the chain ran'
    assert held['token'] == token
    assert pipeline_lock.status() is None, 'the lock outlived the chained run'


def test_a_chain_failure_never_costs_the_run_its_lock(box, monkeypatch):
    """THE GUARD: the chain is bookkeeping around someone else's lock."""
    _install_popen(monkeypatch, _popen_returning(1))

    def _boom(*_a, **_k):
        raise RuntimeError('chain exploded')
    monkeypatch.setattr(fops, 'run_chained', _boom)

    result = _train(lock_token=_upload_token())
    assert result['status'] == 'Failed'          # the classifier's own result
    assert pipeline_lock.status() is None, 'a broken chain stranded the lock'
    assert mlops._job['running'] is False


def test_both_systems_rows_share_one_run_group(box, monkeypatch):
    """Two rows, not one: the systems succeed or fail independently."""
    _install_popen(monkeypatch, _popen_returning(1))

    def _fake(track, username, lock_token, run_group, **kw):
        pr.record(box.db, system=pr.SYSTEM_FORECAST, track=track,
                  task='backtest', trigger=pr.TRIGGER_UPLOAD,
                  run_group=run_group, outcome=pr.OUTCOME_NOT_PRODUCED,
                  stage='readiness', reason='too short')
        return {'started': True, 'status': 'Failed'}
    monkeypatch.setattr(fops, 'run_chained', _fake)

    _train(lock_token=_upload_token())
    rows = _rows(box.db)
    assert [r['system'] for r in rows] == ['classifier', 'forecast']
    assert rows[0]['run_group'] and rows[0]['run_group'] == rows[1]['run_group']
    assert {r['run_trigger'] for r in rows} == {'upload'}
    assert rows[0]['outcome'] == 'failed' and rows[1]['outcome'] == 'not_produced'


# ══════════════════════════════════════════════ 2. the borrowed lock

def test_the_forecast_no_longer_refuses_itself_under_the_pipelines_lock(box):
    """Without the token it must still refuse -- that interlock is the reason
    _ml_busy_conflict exists."""
    token = pipeline_lock.acquire('train', crop='rice', owner='pytest')
    try:
        assert fops._ml_busy_conflict('forecast_rice') is not None
        assert fops._ml_busy_conflict('forecast_rice', lock_token=token) is None
        assert fops._ml_busy_conflict('forecast_rice',
                                      lock_token='not-the-holder') is not None
    finally:
        pipeline_lock.release(token)


def test_another_crops_lock_is_never_a_conflict(box):
    token = pipeline_lock.acquire('train', crop='mango', owner='pytest')
    try:
        assert fops._ml_busy_conflict('forecast_rice') is None
    finally:
        pipeline_lock.release(token)


def test_start_backtest_relabels_the_lock_and_never_releases_it(box, monkeypatch):
    """The lock must describe the phase that is running now, and the forecast
    must not free a lock it does not own."""
    seen = {}

    def _popen(*_a, **_k):
        seen['holder'] = pipeline_lock.status()
        return types.SimpleNamespace(wait=lambda timeout=None: 3)
    monkeypatch.setattr(fops, 'subprocess',
                        types.SimpleNamespace(Popen=_popen, STDOUT=_sp.STDOUT,
                                              TimeoutExpired=_sp.TimeoutExpired))
    token = _upload_token('rice')
    try:
        ok, msg = fops.start_backtest('forecast_rice', 'pytest',
                                      lock_token=token, run_group='G1',
                                      trigger=pr.TRIGGER_UPLOAD)
        assert ok, msg
        deadline = time.time() + 30
        while fops.get_status()['running'] and time.time() < deadline:
            time.sleep(0.05)
        assert seen['holder'] is not None
        assert seen['holder']['purpose'] == 'forecast'
        assert seen['holder']['token'] == token
        assert pipeline_lock.status() is not None, \
            'the forecast released a lock it borrowed'
        assert pipeline_lock.status()['token'] == token
    finally:
        pipeline_lock.release(token)


def test_a_refusal_during_the_forecast_phase_says_forecasting(box):
    token = _upload_token('rice')
    try:
        pipeline_lock.relabel(token, 'forecast', crop='rice')
        assert pipeline_lock.describe(pipeline_lock.status()).startswith(
            'Forecasting is in progress for Rice')
    finally:
        pipeline_lock.release(token)


# ══════════════════════════════════════════════ 3. run_chained itself

def test_run_chained_records_not_produced_when_the_slot_is_taken(box, monkeypatch):
    """NO QUEUE: the forecast slot is single, and a run that cannot have it
    records why and stops."""
    monkeypatch.setattr(fops, 'get_status',
                        lambda: {'running': True, 'label': 'forecast_rice_vBUSY'})

    def _never(*_a, **_k):
        pytest.fail('run_chained started a forecast while the slot was taken')
    monkeypatch.setattr(fops, 'start_backtest', _never)

    out = fops.run_chained('forecast_mango', 'pytest', 'TOKEN', 'G2')
    assert out['outcome'] == pr.OUTCOME_NOT_PRODUCED
    row = _rows(box.db)[0]
    assert row['outcome'] == 'not_produced' and row['stage'] == 'slot'
    assert 'another forecast was running' in row['reason']
    assert 'forecast_rice_vBUSY' in row['reason']
    assert row['run_group'] == 'G2' and row['run_trigger'] == 'upload'


def test_run_chained_records_a_launch_failure_as_failed(box, monkeypatch):
    """A refusal that is NOT the busy slot is a fault, not a data outcome."""
    monkeypatch.setattr(fops, 'get_status', lambda: {'running': False})
    monkeypatch.setattr(fops, 'start_backtest',
                        lambda *a, **k: (False, 'No Python interpreter found.'))
    out = fops.run_chained('forecast_mango', 'pytest', 'TOKEN', 'G3')
    assert out['outcome'] == pr.OUTCOME_FAILED
    row = _rows(box.db)[0]
    assert row['outcome'] == 'failed' and row['stage'] == 'launch'
    assert row['reason'] == 'No Python interpreter found.'


def test_run_chained_classifies_a_race_by_the_slot_not_by_the_message(
        box, monkeypatch):
    """A forecast that starts between the check and the call is the no-queue
    case. Classified by the slot's real state, never by matching text."""
    states = iter([{'running': False},                    # the first check
                   {'running': True, 'label': 'forecast_rice_vRACE'},
                   {'running': True, 'label': 'forecast_rice_vRACE'}])
    monkeypatch.setattr(fops, 'get_status', lambda: next(states))
    monkeypatch.setattr(fops, 'start_backtest',
                        lambda *a, **k: (False, 'A forecast run is in progress.'))
    out = fops.run_chained('forecast_mango', 'pytest', 'TOKEN', 'G4')
    assert out['outcome'] == pr.OUTCOME_NOT_PRODUCED
    assert _rows(box.db)[0]['stage'] == 'slot'


def test_run_chained_waits_for_the_forecast_to_finish(box, monkeypatch):
    """The pipeline must not release its lock while the forecast still runs.

    The slot check before starting is cross-process (get_status); the wait is
    on THIS process's slot (_local_status), because the run being waited on
    was started here -- see forecast_ops._local_status."""
    ticks = {'n': 0}

    def _status():
        # Busy for three polls, then done.
        ticks['n'] += 1
        return {'running': 1 <= ticks['n'] <= 3,
                'last_result': {'status': 'Success', 'label': 'L'}}
    monkeypatch.setattr(fops, 'get_status', lambda: {'running': False})
    monkeypatch.setattr(fops, '_local_status', _status)
    monkeypatch.setattr(fops, 'start_backtest', lambda *a, **k: (True, 'started'))

    out = fops.run_chained('forecast_mango', 'pytest', 'TOKEN', 'G5', poll=0.01)
    assert ticks['n'] >= 4, 'run_chained returned before the forecast finished'
    assert out == {'started': True, 'status': 'Success', 'label': 'L',
                   'detail': None, 'version_id': None}


def test_run_chained_keeps_the_borrowed_locks_heartbeat_fresh(box, monkeypatch):
    """A long forecast must not let the pipeline's lock go stale underneath it:
    this thread is what keeps that lock alive while it waits."""
    beats = []
    monkeypatch.setattr(pipeline_lock, 'HEARTBEAT_SECONDS', 0)
    monkeypatch.setattr(pipeline_lock, 'heartbeat', lambda tok: beats.append(tok))
    ticks = {'n': 0}

    def _status():
        ticks['n'] += 1
        return {'running': 1 <= ticks['n'] <= 4, 'last_result': {}}
    monkeypatch.setattr(fops, 'get_status', lambda: {'running': False})
    monkeypatch.setattr(fops, '_local_status', _status)
    monkeypatch.setattr(fops, 'start_backtest', lambda *a, **k: (True, 'started'))

    fops.run_chained('forecast_mango', 'pytest', 'TOKEN-HB', 'G8', poll=0.01)
    assert beats and set(beats) == {'TOKEN-HB'},         'the borrowed lock was never heartbeaten while the forecast ran'


def test_a_chain_failure_is_audited(box, monkeypatch):
    """A fault in the chain is swallowed so the run keeps its lock -- but it
    must not vanish silently."""
    audited = []
    monkeypatch.setattr(mlops, 'log_action',
                        lambda action, **kw: audited.append((action, kw.get('status'))))
    _install_popen(monkeypatch, _popen_returning(1))

    def _boom(*_a, **_k):
        raise RuntimeError('chain exploded')
    monkeypatch.setattr(fops, 'run_chained', _boom)

    _train(lock_token=_upload_token())
    assert ('Pipeline Forecast Phase', 'Failed') in audited


def test_run_chained_never_raises_when_recording_fails(box, monkeypatch):
    monkeypatch.setattr(fops, 'get_status',
                        lambda: {'running': True, 'label': 'X'})

    def _broken(*_a, **_k):
        raise sqlite3.OperationalError('recorder is broken')
    monkeypatch.setattr(pr, 'record', _broken)
    out = fops.run_chained('forecast_mango', 'pytest', 'TOKEN', 'G6')
    assert out['outcome'] == pr.OUTCOME_NOT_PRODUCED


# ══════════════════════════════════════════════ 4. the schema addition

def test_run_group_is_added_to_a_table_that_predates_it(tmp_path):
    """The live database already had pipeline_runs from Stage 2, so the column
    has to be added to an existing table, not just declared in the DDL."""
    db = str(tmp_path / 'stage2.db')
    conn = sqlite3.connect(db)
    conn.execute("""CREATE TABLE pipeline_runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        recorded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        system TEXT, track TEXT, task TEXT, run_trigger TEXT, outcome TEXT,
        stage TEXT, reason TEXT, details_json TEXT, exit_code INTEGER,
        run_label TEXT, version_ref TEXT, run_dir TEXT, log_path TEXT,
        started_by TEXT, started_at TEXT, finished_at TEXT,
        elapsed_seconds REAL)""")
    conn.execute("INSERT INTO pipeline_runs (system, track, outcome) "
                 "VALUES ('classifier', 'rice', 'succeeded')")
    conn.commit()
    conn.close()

    rid = pr.record(db, system=pr.SYSTEM_FORECAST, track='forecast_rice',
                    outcome=pr.OUTCOME_NOT_PRODUCED, run_group='G7')
    rows = _rows(db)
    assert len(rows) == 2, 'the pre-existing row was lost'
    assert rows[0]['run_group'] is None, 'an existing row was rewritten'
    assert rows[1]['id'] == rid and rows[1]['run_group'] == 'G7'

    # Idempotent: a second ensure_table must not fail or duplicate the column.
    conn = sqlite3.connect(db)
    pr.ensure_table(conn)
    cols = [r[1] for r in conn.execute('PRAGMA table_info(pipeline_runs)')]
    conn.close()
    assert cols.count('run_group') == 1


def test_run_group_is_null_for_a_manual_run(tmp_path):
    db = str(tmp_path / 'm.db')
    pr.record(db, system=pr.SYSTEM_FORECAST, track='forecast_rice',
              outcome=pr.OUTCOME_SUCCEEDED)
    assert _rows(db)[0]['run_group'] is None
