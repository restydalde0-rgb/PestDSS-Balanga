"""Phase 3, Stage 1: the cross-process pipeline lock, the review-workflow schema,
and the Rice test split kept with each version.

Nothing user-visible changes about training in this stage -- it still activates
on success. What changes:

  * every write to a crop training CSV or to models/ takes one cross-process
    lock (app/pipeline_lock.py), so overlapping writes are refused with a clear
    message instead of racing -- the race that let the model registry record a
    fingerprint for a file the model was never trained on;
  * the forecast <-> dataset interlock works again (it keyed on a task
    attribute nothing has set since the Feature Engineering task was removed);
  * model_versions gains four nullable review columns (plain ADD COLUMN, no
    rebuild) and the one-active-version-per-track index;
  * Rice's test_split.pkl travels with its version, and Evaluate refuses rather
    than scoring a restored model on another run's held-out rows.

SAFETY: every lock file lives in a per-test path (tests/conftest.py), every
database is a throw-away, every models/ tree is a sandbox. Nothing is trained.
"""
import io
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import types
from datetime import datetime, timedelta

import joblib
import pytest

from app import datasets as ds
from app import dataset_restore as dr
from app import mlops, model_removal, model_restore, pipeline_lock
from app import forecast_ops as fops
from app import schema_migrations as sm
from src import paths as P

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

#: Live files this module must never change, whatever a test does and even if
#: the guard under test is broken. The first draft of this file called the real
#: dataset functions on the LIVE files with the lock as the only protection; a
#: mutation check that disabled the lock then deleted a row of the live Rice
#: dataset and overwrote all four dataset state files. Never again: every
#: dataset is sandboxed below, and this list is hashed before and after.
_LIVE_DIRS = [os.path.join(REPO_ROOT, 'data', 'processed'),
              os.path.join(REPO_ROOT, 'data', 'processed', '_dataset_state'),
              os.path.join(REPO_ROOT, 'models')]


def _hash_live():
    import hashlib
    out = {}
    for d in _LIVE_DIRS:
        if not os.path.isdir(d):
            continue
        for n in sorted(os.listdir(d)):
            p = os.path.join(d, n)
            if os.path.isfile(p):
                with open(p, 'rb') as f:
                    out[p] = hashlib.sha256(f.read()).hexdigest()
    return out


@pytest.fixture(scope='module', autouse=True)
def _live_data_untouched():
    """Fail the module loudly if any live dataset, state or model file changed."""
    before = _hash_live()
    yield
    after = _hash_live()
    changed = sorted(p for p in set(before) | set(after)
                     if before.get(p) != after.get(p))
    assert not changed, 'Stage 1 tests modified live files: %s' % changed


@pytest.fixture(autouse=True)
def _sandbox_datasets(tmp_path, monkeypatch):
    """Every managed dataset, its backups and its state live in tmp_path.

    Each live file is COPIED in, so the functions under test see realistic
    data -- but a write, a deletion or a state update can only ever reach the
    copy. Model paths are sandboxed too, for the model restore/removal sites.
    """
    live_dir = tmp_path / 'datasets'
    live_dir.mkdir()
    for key, meta in ds.DATASETS.items():
        dest = live_dir / os.path.basename(meta['path'])
        if os.path.exists(meta['path']):
            shutil.copy2(meta['path'], dest)
        monkeypatch.setitem(ds.DATASETS[key], 'path', str(dest))
    monkeypatch.setattr(ds, 'BACKUP_ROOT', str(tmp_path / 'ds_backups'))
    monkeypatch.setattr(ds, 'STATE_DIR', str(tmp_path / 'ds_state'))
    monkeypatch.setattr(ds, '_invalidate_caches', lambda: None)
    models = tmp_path / 'models'
    (models / 'versions').mkdir(parents=True)
    monkeypatch.setattr(mlops, 'BASE_DIR', str(tmp_path))
    monkeypatch.setattr(mlops, 'MODELS_DIR', str(models))
    monkeypatch.setattr(mlops, 'VERSIONS_DIR', str(models / 'versions'))
    monkeypatch.setattr(model_removal, 'STATE_DIR', str(models / '_model_state'))
    yield


def _hold(purpose='train', crop='mango'):
    """Take the lock as 'someone else'. Returns its token."""
    return pipeline_lock.acquire(purpose, crop=crop, owner='another-admin')


def _lock_record():
    with open(pipeline_lock.LOCK_PATH, encoding='utf-8') as f:
        return json.load(f)


# ── 1. the lock itself ────────────────────────────────────────────────────────

def test_the_lock_is_sandboxed_by_conftest():
    real = os.path.join(P.MODELS_DIR, '_pipeline.lock')
    assert os.path.abspath(pipeline_lock.LOCK_PATH) != os.path.abspath(real)


def test_acquire_writes_the_documented_record():
    token = pipeline_lock.acquire('import', crop='rice', owner='admin')
    rec = _lock_record()
    assert rec['token'] == token and rec['version'] == 1
    assert rec['purpose'] == 'import' and rec['crop'] == 'rice'
    assert rec['owner'] == 'admin' and rec['pid'] == os.getpid()
    assert rec['host'] == socket.gethostname()
    assert rec['started_at'] and rec['heartbeat_at']
    assert pipeline_lock.release(token) is True
    assert not os.path.exists(pipeline_lock.LOCK_PATH)


def test_a_held_lock_refuses_a_second_holder():
    _hold('train', 'mango')
    with pytest.raises(pipeline_lock.PipelineBusy) as exc:
        pipeline_lock.acquire('import', crop='rice')
    msg = str(exc.value)
    assert 'Training a model' in msg and 'Mango' in msg
    assert 'another-admin' in msg and 'Nothing was changed' in msg


def test_release_only_removes_its_own_lock():
    token = _hold()
    assert pipeline_lock.release('not-the-token') is False
    assert os.path.exists(pipeline_lock.LOCK_PATH)
    assert pipeline_lock.release(token) is True


def test_heartbeat_refreshes_only_for_the_owner(monkeypatch):
    token = _hold()
    rec = _lock_record()
    rec['heartbeat_at'] = '2000-01-01T00:00:00'
    with open(pipeline_lock.LOCK_PATH, 'w', encoding='utf-8') as f:
        json.dump(rec, f)
    assert pipeline_lock.heartbeat('someone-else') is False
    assert _lock_record()['heartbeat_at'] == '2000-01-01T00:00:00'
    assert pipeline_lock.heartbeat(token) is True
    assert _lock_record()['heartbeat_at'] != '2000-01-01T00:00:00'


def test_held_releases_even_when_the_body_raises():
    with pytest.raises(RuntimeError):
        with pipeline_lock.held('record_edit', crop='rice'):
            raise RuntimeError('boom')
    assert pipeline_lock.status() is None


def test_held_with_a_token_runs_inside_the_callers_lock():
    token = _hold('import', 'rice')
    with pipeline_lock.held('import', crop='rice', token=token) as t:
        assert t == token
    assert _lock_record()['token'] == token, 'a borrowed lock must not be released'


def test_held_refuses_a_token_that_does_not_own_the_lock():
    _hold()
    with pytest.raises(pipeline_lock.PipelineBusy):
        with pipeline_lock.held('import', crop='rice', token='forged'):
            pass


def test_an_unreadable_lock_is_treated_as_held():
    with open(pipeline_lock.LOCK_PATH, 'w', encoding='utf-8') as f:
        f.write('{ not json')
    with pytest.raises(pipeline_lock.PipelineBusy):
        pipeline_lock.acquire('import', crop='rice')


def _write_holder(**over):
    rec = {'version': 1, 'token': 'old', 'purpose': 'train', 'crop': 'mango',
           'owner': 'x', 'host': socket.gethostname(), 'pid': os.getpid(),
           'started_at': datetime.now().strftime('%Y-%m-%dT%H:%M:%S'),
           'heartbeat_at': datetime.now().strftime('%Y-%m-%dT%H:%M:%S')}
    rec.update(over)
    with open(pipeline_lock.LOCK_PATH, 'w', encoding='utf-8') as f:
        json.dump(rec, f)
    return rec


def test_a_lock_with_an_old_heartbeat_is_stale_and_moved_aside():
    old = (datetime.now() - timedelta(seconds=pipeline_lock.STALE_AFTER + 60))
    _write_holder(heartbeat_at=old.strftime('%Y-%m-%dT%H:%M:%S'))
    token = pipeline_lock.acquire('import', crop='rice')
    assert _lock_record()['token'] == token
    kept = [n for n in os.listdir(os.path.dirname(pipeline_lock.LOCK_PATH))
            if n.startswith(os.path.basename(pipeline_lock.LOCK_PATH) + '.stale-')]
    assert kept, 'a broken lock is moved aside for the record, never deleted'


def test_a_dead_pid_on_this_host_is_stale():
    proc = subprocess.Popen([sys.executable, '-c', 'pass'])
    proc.wait()
    _write_holder(pid=proc.pid)            # fresh heartbeat, but the process is gone
    assert pipeline_lock.is_stale(_lock_record()) is True


def test_a_live_pid_with_a_fresh_heartbeat_is_not_stale():
    _write_holder(pid=os.getpid())
    assert pipeline_lock.is_stale(_lock_record()) is False


def test_another_hosts_lock_is_only_stale_by_age():
    _write_holder(host='some-other-host', pid=999999)
    assert pipeline_lock.is_stale(_lock_record()) is False


def test_liveness_never_calls_os_kill_on_windows(monkeypatch):
    """On Windows, CPython's os.kill is TerminateProcess -- probing a pid that
    way would kill it. The probe must use the Win32 API instead."""
    if os.name != 'nt':
        pytest.skip('Windows-specific hazard')

    def _forbidden(*a, **k):
        pytest.fail('os.kill was called on Windows -- that terminates the process')

    monkeypatch.setattr(pipeline_lock.os, 'kill', _forbidden)
    assert pipeline_lock._pid_alive(os.getpid()) is True
    proc = subprocess.Popen([sys.executable, '-c', 'pass'])
    proc.wait()
    assert pipeline_lock._pid_alive(proc.pid) is False


# ── 2. every write site refuses while someone else holds the lock ─────────────

class _Upload:
    def __init__(self, text):
        self.stream = io.BytesIO(text.encode('utf-8'))
        self.filename = 'upload.csv'


def _live_bytes(key):
    path = ds.DATASETS[key]['path']
    return open(path, 'rb').read() if os.path.exists(path) else None


@pytest.mark.parametrize('key', sorted(pipeline_lock.LOCKED_DATASETS))
def test_import_is_refused_while_the_lock_is_held(key):
    before = _live_bytes(key)
    _hold('train', 'mango')
    with pytest.raises(ds.DatasetError) as exc:
        ds.prepare_import(key, _Upload('Year\n2024\n'))
    assert 'in progress' in str(exc.value)
    assert _live_bytes(key) == before


@pytest.mark.parametrize('fn,args', [
    (ds.add_row, ({'Year': '2024'},)),
    (ds.edit_row, (0, {'Year': '2024'})),
    (ds.delete_row, (0,)),
])
def test_record_edits_are_refused_while_the_lock_is_held(fn, args):
    before = _live_bytes('rice')
    _hold('train', 'mango')
    with pytest.raises(ds.DatasetError) as exc:
        fn('rice', *args)
    assert 'in progress' in str(exc.value)
    assert _live_bytes('rice') == before


def test_weather_is_not_locked():
    """The weather dataset feeds no model, so training must not block it."""
    assert 'weather' not in pipeline_lock.LOCKED_DATASETS
    _hold('train', 'rice')
    # A schema-invalid upload: reaching the schema check at all proves the lock
    # did not refuse it first.
    with pytest.raises(ds.DatasetError) as exc:
        ds.prepare_import('weather', _Upload('wrong\n1\n'))
    assert 'in progress' not in str(exc.value)


def test_dataset_restore_and_remove_are_refused_while_held():
    before = _live_bytes('mango')
    _hold('train', 'rice')
    ok, msg = dr.restore('mango', 'mango_training_20000101_000000.csv')
    assert ok is False and 'in progress' in msg
    ok, msg, snap = dr.remove('mango')
    assert ok is False and snap is None and 'in progress' in msg
    assert _live_bytes('mango') == before


def test_model_removal_is_refused_while_held():
    _hold('train', 'rice')
    ok, msg, info = model_removal.remove('mango', 'pytest')
    assert ok is False and info is None and 'in progress' in msg


def test_model_restore_is_refused_while_held_and_audited(app):
    _hold('train', 'rice')
    ok, msg = model_restore.restore(987654, 'pytest')
    assert ok is False and 'in progress' in msg
    from app.db import get_db
    conn = get_db()
    try:
        row = conn.execute('SELECT action, status, details FROM audit_log '
                           'ORDER BY id DESC LIMIT 1').fetchone()
    finally:
        conn.close()
    assert row['action'] == model_restore.ACTION_FAILED
    assert row['status'] == 'Failed' and 'refused' in row['details']


def test_start_task_is_refused_while_held_and_claims_nothing(monkeypatch):
    monkeypatch.setattr(mlops.interpreter, 'resolve',
                        lambda: types.SimpleNamespace(path=sys.executable, source='t'))

    def _boom(*a, **k):
        pytest.fail('a refused start_task launched something')

    monkeypatch.setattr(mlops, '_launch', _boom)
    token = _hold('import', 'rice')
    before = dict(mlops._job)
    ok, msg = mlops.start_task('train_rice', 'pytest')
    assert ok is False and 'in progress' in msg
    assert mlops._job == before
    assert _lock_record()['token'] == token


def test_eda_does_not_take_the_lock():
    """eda writes only eda_output/ and only READS the Rice table."""
    assert 'eda' not in mlops.LOCKING_TASKS
    assert {'train_rice', 'train_mango', 'train_eggplant',
            'evaluate'} == set(mlops.LOCKING_TASKS)


# ── 3. training holds the lock for its whole run, then releases it ────────────

@pytest.fixture
def ml_box(monkeypatch):
    root = tempfile.mkdtemp(prefix='_pytest_s1ml_', dir=REPO_ROOT)
    models = os.path.join(root, 'models')
    os.makedirs(os.path.join(models, 'versions'))
    monkeypatch.setattr(mlops, 'BASE_DIR', root)
    monkeypatch.setattr(mlops, 'MODELS_DIR', models)
    monkeypatch.setattr(mlops, 'VERSIONS_DIR', os.path.join(models, 'versions'))
    monkeypatch.setattr(mlops, 'ML_LOG_DIR', os.path.join(root, 'logs'))
    monkeypatch.setattr(mlops, 'ML_RUN_BACKUP_DIR', os.path.join(root, 'bk'))

    # Phase 4 Stage 3 extends this fixture to muzzle the FORECAST subprocess.
    # The classifier worker now chains a forecast on upload-triggered runs, so
    # a mutation of that chaining condition could launch a real forecast from
    # any test here that runs the worker thread. Same lesson as Phase 3's two
    # live-data incidents: a test must never rely on the logic under test.
    def _refuse_forecast(*_a, **_k):
        raise AssertionError(
            'a test in this module tried to launch a real FORECAST subprocess. '
            'Chaining is tested by observing the call, never by forecasting.')

    monkeypatch.setattr(fops, 'subprocess',
                        types.SimpleNamespace(Popen=_refuse_forecast,
                                              STDOUT=subprocess.STDOUT,
                                              TimeoutExpired=subprocess.TimeoutExpired))
    monkeypatch.setattr(mlops.interpreter, 'resolve',
                        lambda: types.SimpleNamespace(path=sys.executable, source='t'))

    # mlops._job is a MODULE GLOBAL that outlives this test. Waiting for the
    # slot to free is not enough: the tests here deliberately drive runs to
    # failure, and a failed last_result left behind makes model_status() report
    # "Training Failed" for that track in every later test file. That is how
    # test_candidate_review_stage2's job-slot pair started failing whenever its
    # module ran after this one -- alphabetical order was all that hid it.
    # Snapshotted and restored rather than reset, so a future key is covered
    # without anyone remembering to add it here. Same shape as the box fixtures
    # in test_candidate_review_stage2 and test_readiness_gate_stage3.
    job_before = dict(mlops._job)
    try:
        yield types.SimpleNamespace(root=root, models=models)
    finally:
        # Never leave the process-global job slot claimed for the next test.
        deadline = time.time() + 15
        while mlops._job['running'] and time.time() < deadline:
            time.sleep(0.05)
        mlops._job.clear()
        mlops._job.update(job_before)
        shutil.rmtree(root, ignore_errors=True)


class _FakeProc:
    """Times out `beats` times (driving the heartbeat), then exits with rc."""

    def __init__(self, beats=2, rc=1):
        self.beats, self.rc = beats, rc

    def wait(self, timeout=None):
        if self.beats:
            self.beats -= 1
            raise subprocess.TimeoutExpired('fake', timeout)
        return self.rc


def test_training_holds_the_lock_heartbeats_and_releases(ml_box, monkeypatch):
    beats = []
    real_heartbeat = pipeline_lock.heartbeat
    monkeypatch.setattr(pipeline_lock, 'heartbeat',
                        lambda t: beats.append(t) or real_heartbeat(t))
    seen_during = {}

    def _popen(*a, **k):
        seen_during['holder'] = pipeline_lock.status()
        return _FakeProc(beats=2, rc=1)          # a failing run: nothing archived

    monkeypatch.setattr(mlops.subprocess, 'Popen', _popen)
    ok, _msg = mlops.start_task('train_mango', 'pytest')
    assert ok is True
    deadline = time.time() + 15
    while mlops._job['running'] and time.time() < deadline:
        time.sleep(0.05)

    assert seen_during['holder']['purpose'] == 'train'
    assert seen_during['holder']['crop'] == 'mango'
    assert len(beats) == 2, 'the heartbeat must run while the subprocess lives'
    assert pipeline_lock.status() is None, 'the lock must be released when the run ends'


def test_an_exception_in_the_run_frees_both_the_slot_and_the_lock(ml_box, monkeypatch):
    """Anything escaping the worker used to kill the thread with the job slot
    still claimed: "running" forever, every task refused. Now the run is
    recorded as failed, and the lock and the slot are both free again."""
    class _Broken:
        def wait(self, timeout=None):
            raise RuntimeError('worker blew up')

    monkeypatch.setattr(mlops.subprocess, 'Popen', lambda *a, **k: _Broken())
    ok, _ = mlops.start_task('train_rice', 'pytest')
    assert ok is True
    deadline = time.time() + 15
    while mlops._job['running'] and time.time() < deadline:
        time.sleep(0.05)
    assert mlops._job['running'] is False, 'the job slot must not stay claimed'
    assert mlops._job['last_result']['status'] == 'Failed'
    assert 'worker blew up' in mlops._job['last_result']['detail']
    assert pipeline_lock.status() is None


def test_a_chain_trains_each_crop_in_turn_under_one_lock(ml_box, monkeypatch):
    """The one-step import retrains several crops: start_task(..., then=[...]).
    Each crop runs only after the previous run has finished, all under the SAME
    lock (no other write can land between crops), released after the last.
    A failed crop does not stop the next one: the crops are independent."""
    seen = []

    def _popen(*a, **k):
        seen.append((mlops._job.get('task'), (pipeline_lock.status() or {}).get('token')))
        return _FakeProc(beats=0, rc=1)          # failing runs: nothing archived

    forecasts = []
    monkeypatch.setattr(mlops.subprocess, 'Popen', _popen)
    monkeypatch.setattr(fops, 'run_chained',
                        lambda track, *a, **k: forecasts.append(track) or {'status': 'ok'})
    token = pipeline_lock.acquire('import', crop='rice', owner='pytest')
    ok, _ = mlops.start_task('train_rice', 'pytest', lock_token=token,
                             then=['train_mango', 'train_eggplant'])
    assert ok is True
    deadline = time.time() + 30
    while time.time() < deadline and (pipeline_lock.status() or mlops._job['running']):
        time.sleep(0.05)

    assert [t for t, _ in seen] == ['train_rice', 'train_mango', 'train_eggplant']
    assert all(tok == token for _, tok in seen), 'a crop ran under another lock'
    assert forecasts == ['forecast_rice', 'forecast_mango', 'forecast_eggplant']
    assert pipeline_lock.status() is None, 'the lock must be released after the last crop'
    assert mlops._job['running'] is False


def test_a_chain_that_cannot_continue_releases_the_lock(ml_box, monkeypatch):
    """If the next crop cannot start, the lock is given back and the refusal
    logged, never left held."""
    monkeypatch.setattr(mlops.subprocess, 'Popen', lambda *a, **k: _FakeProc(beats=0, rc=1))
    monkeypatch.setattr(fops, 'run_chained', lambda *a, **k: {'status': 'ok'})
    real = mlops.start_task
    calls = []

    def _start(task, *a, **k):
        calls.append(task)
        if task == 'train_mango':
            return False, 'refused for the test'
        return real(task, *a, **k)

    monkeypatch.setattr(mlops, 'start_task', _start)
    token = pipeline_lock.acquire('import', crop='rice', owner='pytest')
    ok, _ = real('train_rice', 'pytest', lock_token=token,
                 then=['train_mango', 'train_eggplant'])
    assert ok
    deadline = time.time() + 15
    while time.time() < deadline and (pipeline_lock.status() or mlops._job['running']):
        time.sleep(0.05)
    assert calls == ['train_mango']
    assert pipeline_lock.status() is None


def test_only_training_can_be_chained(monkeypatch):
    monkeypatch.setattr(mlops, '_launch', lambda *a, **k: pytest.fail('launched'))
    assert mlops.start_task('train_rice', 'pytest', then=['eda'])[0] is False
    assert mlops.start_task('eda', 'pytest', then=['train_rice'])[0] is False


def test_the_lock_is_released_if_launch_fails(ml_box, monkeypatch):
    def _explode(*a, **k):
        raise OSError('disk full')

    monkeypatch.setattr(mlops, '_launch', _explode)
    with pytest.raises(OSError):
        mlops.start_task('train_rice', 'pytest')
    assert pipeline_lock.status() is None
    assert mlops._job['running'] is False


def test_evaluate_refuses_without_a_stored_test_split(ml_box, monkeypatch):
    def _boom(*a, **k):
        pytest.fail('Evaluate launched without a test split')

    monkeypatch.setattr(mlops, '_launch', _boom)
    before = dict(mlops._job)
    ok, msg = mlops.start_task('evaluate', 'pytest')
    assert ok is False and msg == mlops.NO_TEST_SPLIT_MESSAGE
    assert mlops._job == before
    assert pipeline_lock.status() is None, 'refused before taking the lock'


# ── 4. the forecast interlock works again ─────────────────────────────────────

def test_forecast_is_refused_while_its_own_crop_is_locked():
    from app import forecast_ops as ops
    assert ops._ml_busy_conflict('forecast_mango') is None
    _hold('import', 'mango')
    assert 'mango dataset is in use' in ops._ml_busy_conflict('forecast_mango')
    assert ops._ml_busy_conflict('forecast_rice') is None, 'other crops unaffected'


# ── 5. schema ─────────────────────────────────────────────────────────────────

REVIEW = ['status', 'reviewed_by', 'reviewed_at', 'review_note']


def _registry(tmp_path, rows=()):
    conn = sqlite3.connect(str(tmp_path / 'reg.db'))
    conn.execute(sm.model_versions_ddl())
    for track, label, active in rows:
        conn.execute('INSERT INTO model_versions (track, version_label, '
                     'archive_dir, active) VALUES (?, ?, ?, ?)',
                     (track, label, 'models/versions/' + label, active))
    conn.commit()
    return conn


def test_review_columns_are_added_idempotently(tmp_path):
    conn = _registry(tmp_path)
    assert sm.add_review_columns(conn) == REVIEW
    assert sm.add_review_columns(conn) == []
    cols = [r[1] for r in conn.execute('PRAGMA table_info(model_versions)')]
    assert cols[-4:] == REVIEW


def test_the_active_index_enforces_one_active_version_per_track(tmp_path):
    conn = _registry(tmp_path, [('rice', 'rice_v1', 1)])
    assert sm.ensure_active_index(conn) == (True, [])
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO model_versions (track, version_label, "
                     "archive_dir, active) VALUES ('rice', 'rice_v2', 'd', 1)")
    # ...while inactive rows, and one active row per OTHER track, are fine.
    conn.execute("INSERT INTO model_versions (track, version_label, archive_dir, "
                 "active) VALUES ('rice', 'rice_v2', 'd', 0)")
    conn.execute("INSERT INTO model_versions (track, version_label, archive_dir, "
                 "active) VALUES ('mango', 'mango_v1', 'd', 1)")


def test_the_index_is_skipped_not_fatal_when_duplicates_exist(tmp_path):
    conn = _registry(tmp_path, [('rice', 'a', 1), ('rice', 'b', 1)])
    assert sm.ensure_active_index(conn) == (False, ['rice'])
    assert conn.execute("SELECT 1 FROM sqlite_master "
                        "WHERE name = 'ux_model_active'").fetchone() is None


def test_init_db_starts_even_with_duplicate_active_rows(tmp_path, monkeypatch, capsys):
    import app as app_pkg
    conn = _registry(tmp_path, [('rice', 'a', 1), ('rice', 'b', 1)])
    conn.close()
    monkeypatch.setattr(app_pkg, 'DB_PATH', str(tmp_path / 'reg.db'))
    app_pkg._init_db()                                   # must not raise
    assert 'ux_model_active NOT created' in capsys.readouterr().err


def test_the_migration_refuses_a_table_with_columns_it_would_not_copy(tmp_path):
    """The CHECK-removal rebuild copies exactly nine columns. On a table that
    also carries later columns it would drop their data -- so it refuses."""
    conn = sqlite3.connect(str(tmp_path / 'old.db'))
    conn.execute("CREATE TABLE model_versions (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                 "created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP, track TEXT NOT NULL "
                 "CHECK (track IN ('rice','crops')), version_label TEXT NOT NULL, "
                 "archive_dir TEXT NOT NULL, metrics_json TEXT, trained_by TEXT, "
                 "active INTEGER NOT NULL DEFAULT 0, dataset_fingerprint TEXT, "
                 "status TEXT)")
    conn.execute("INSERT INTO model_versions (track, version_label, archive_dir, "
                 "status) VALUES ('rice', 'r', 'd', 'approved')")
    conn.commit()
    with pytest.raises(sm.MigrationAborted, match='status'):
        sm.migrate_model_versions_track(conn)
    assert conn.execute('SELECT status FROM model_versions').fetchone()[0] == 'approved'


def test_valid_status():
    for ok in (None, 'candidate', 'approved', 'rejected'):
        assert mlops.valid_status(ok) is True
    for bad in ('', 'Approved', 'active', 7):
        assert mlops.valid_status(bad) is False


def test_system_health_reports_the_active_version_guard(app):
    from app import system_health as sh
    with app.app_context():                     # _s4_diagnostics reads current_app
        checks = {c['name']: c for c in sh._s4_diagnostics()['checks']}
    guard = checks['Active-version guard']
    assert guard['status'] == 'Passed', guard['detail']
    assert 'enforced by the database' in guard['detail']


# ── 6. the Rice test split travels with its version ───────────────────────────

CATS = ['Brown Planthopper', 'Leaf Folder', 'Rice Blast']


def _rice_artifact(path, name, label):
    if name.endswith('.json'):
        with open(path, 'w', encoding='utf-8') as f:
            json.dump({'version': label, 'pest_model': {'accuracy': 0.5}}, f)
    elif name == 'pest_categories.pkl':
        joblib.dump(list(CATS), path)
    elif name == 'pest_label_map.pkl':
        joblib.dump({c: i for i, c in enumerate(CATS)}, path)
    else:
        joblib.dump({'artifact': name, 'version': label}, path)


@pytest.fixture
def rice_box(tmp_path, monkeypatch):
    root = tempfile.mkdtemp(prefix='_pytest_s1rice_', dir=REPO_ROOT)
    models = os.path.join(root, 'models')
    versions = os.path.join(models, 'versions')
    os.makedirs(versions)
    db = str(tmp_path / 'reg.db')
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    conn.execute(sm.model_versions_ddl())
    sm.add_review_columns(conn)
    conn.commit()
    for mod, attr, val in ((mlops, 'BASE_DIR', root), (mlops, 'MODELS_DIR', models),
                           (mlops, 'VERSIONS_DIR', versions), (mlops, 'DB_PATH', db),
                           (model_restore, 'DB_PATH', db)):
        monkeypatch.setattr(mod, attr, val)
    monkeypatch.setattr(mlops, 'get_status', lambda: {'running': False})
    monkeypatch.setattr(mlops, '_current_dataset_fingerprints',
                        lambda t: {'rice': 'FP'})
    try:
        yield types.SimpleNamespace(root=root, models=models, versions=versions,
                                    conn=conn)
    finally:
        conn.close()
        shutil.rmtree(root, ignore_errors=True)


def _rice_version(box, label, active, with_split):
    d = os.path.join(box.versions, label)
    os.makedirs(d)
    names = mlops.TRACK_FILES['rice'] + ['pest_label_map.pkl',
                                         'severity_thresholds.pkl']
    if with_split:
        names.append('test_split.pkl')
    for n in names:
        _rice_artifact(os.path.join(d, n), n, label)
    rel = os.path.relpath(d, box.root).replace(os.sep, '/')
    cur = box.conn.execute(
        'INSERT INTO model_versions (track, version_label, archive_dir, '
        'metrics_json, trained_by, active, dataset_fingerprint) '
        "VALUES ('rice', ?, ?, '{}', 'pytest', ?, ?)",
        (label, rel, active, json.dumps({'rice': 'FP'})))
    box.conn.commit()
    return cur.lastrowid, d


def _deploy(box, archive_dir):
    for n in os.listdir(archive_dir):
        shutil.copy2(os.path.join(archive_dir, n), os.path.join(box.models, n))


def test_the_split_is_a_rice_companion():
    assert 'test_split.pkl' in mlops.COMPANION_FILES['rice']
    assert 'test_split.pkl' not in mlops.TRACK_FILES['rice'], \
        'required would make every existing Rice archive unrestorable'


def test_a_failed_training_run_leaves_the_deployed_package_alone(rice_box):
    """What the rollback snapshot used to guarantee, now guaranteed structurally.

    _snapshot_for_rollback copied the deployed artifacts (companions included)
    aside before every run so a failure could put them back. A training run
    writes only into its candidate directory, so there is nothing to put back --
    the deployed package is never opened for writing at all. The property is the
    same; the mechanism is that the write cannot happen, which is why the
    snapshot is gone rather than merely unused.
    """
    assert not hasattr(mlops, '_snapshot_for_rollback')
    assert not hasattr(mlops, '_rollback')
    for n in mlops.TRACK_FILES['rice'] + mlops.COMPANION_FILES['rice']:
        _rice_artifact(os.path.join(rice_box.models, n), n, 'live')
    before = {n: open(os.path.join(rice_box.models, n), 'rb').read()
              for n in os.listdir(rice_box.models)
              if os.path.isfile(os.path.join(rice_box.models, n))}

    # A candidate directory is created and then discarded, as a failed run does.
    label = mlops.new_candidate_label('rice')
    cand = mlops.candidate_dir(label)
    os.makedirs(cand, exist_ok=True)
    open(os.path.join(cand, 'pest_model.pkl'), 'wb').close()
    mlops._discard_candidate(cand)

    assert not os.path.exists(cand)
    after = {n: open(os.path.join(rice_box.models, n), 'rb').read()
             for n in os.listdir(rice_box.models)
             if os.path.isfile(os.path.join(rice_box.models, n))}
    assert after == before


def test_restoring_an_archive_with_a_split_restores_that_split(rice_box):
    _, cur = _rice_version(rice_box, 'rice_vNOW', 1, with_split=True)
    _deploy(rice_box, cur)
    old_id, old = _rice_version(rice_box, 'rice_vOLD', 0, with_split=True)

    ok, msg = model_restore.restore(old_id, 'pytest')

    assert ok, msg
    deployed = joblib.load(os.path.join(rice_box.models, 'test_split.pkl'))
    assert deployed['version'] == 'rice_vOLD'


def test_restoring_an_archive_without_a_split_removes_the_live_one(rice_box):
    _, cur = _rice_version(rice_box, 'rice_vNOW', 1, with_split=True)
    _deploy(rice_box, cur)
    old_id, _ = _rice_version(rice_box, 'rice_vOLD', 0, with_split=False)

    ok, msg = model_restore.restore(old_id, 'pytest')

    assert ok, msg
    assert not os.path.exists(os.path.join(rice_box.models, 'test_split.pkl')), \
        "another run's split must not stay beside the restored model"
    assert 'Evaluate is unavailable' in msg


def test_a_failed_restore_puts_the_split_back(rice_box, monkeypatch):
    _, cur = _rice_version(rice_box, 'rice_vNOW', 1, with_split=True)
    _deploy(rice_box, cur)
    old_id, _ = _rice_version(rice_box, 'rice_vOLD', 0, with_split=False)
    monkeypatch.setattr(model_restore, '_load_check', lambda paths: 'forced failure')

    ok, _msg = model_restore.restore(old_id, 'pytest')

    assert ok is False
    split = joblib.load(os.path.join(rice_box.models, 'test_split.pkl'))
    assert split['version'] == 'rice_vNOW', 'rollback must restore the deleted split'


# ── 7. the small fixes ────────────────────────────────────────────────────────

def test_the_eda_report_no_longer_calls_both_rice_models_decision_trees():
    src = io.open(os.path.join(REPO_ROOT, 'eda.py'), encoding='utf-8').read()
    assert 'production Decision Trees' not in src
    assert 'a Random Forest for severity' in src or \
        'Random Forest for severity' in src


def test_the_lock_file_is_git_ignored():
    text = io.open(os.path.join(REPO_ROOT, '.gitignore'), encoding='utf-8').read()
    assert 'models/_pipeline.lock' in text


def test_the_module_sandbox_blocks_a_forecast_launch(ml_box):
    """The forecast muzzle is load-bearing, so it is checked, not trusted."""
    with pytest.raises(AssertionError, match='real FORECAST'):
        fops.subprocess.Popen(['echo', 'hi'])
