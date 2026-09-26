"""The ML page reports a run the same way on every worker process.

THE BUG
On the live site: restore the Mango dataset, press "Train Mango", and the page
said "Train Mango Model (Random Forest) failed" at once -- 0/7 steps, an empty
console. A minute later a reload showed the candidate awaiting approval, and it
approved and activated normally. The run never failed.

WHY
mlops._job (and forecast_ops._job) is a module-level dict -- one per uWSGI
worker process. The click reached worker A, which started the run. The page's
once-a-second poll could reach worker B, whose own dict said "not running, no
result". The page read "not running" as "finished", found no result, and fell
through to "Operation failed". B had no log path either, hence the blank
console. And because the final poll repainted the cards while the page still
counted the run as running, the Mango card's button kept its "Running..."
spinner under a console that said Failed.

WHAT IS TESTED
  1. app/job_state -- the merge rule, staleness, and never-raising IO.
  2. The bug itself, in a REAL second Python process: while a run is live in
     this process, a separate interpreter's mlops.get_status() must say running
     (with the log), and afterwards must hand back the finished result with the
     same run_id.
  3. start_task refuses a run that is live on another worker, and a run whose
     worker died (stale heartbeat) is reported as interrupted, not running
     forever -- the old stuck-slot bug must not come back in a shared form.
  4. The route answers the page's click with JSON naming THIS run.
  5. The same slot for the forecast engine.
  6. The page's poll rule, run under node: "not running" without a result for
     this run is never reported as a failure.

SANDBOX -- IN FROM THE FIRST LINE
The autouse fixture below refuses a real subprocess for both engines before any
test can assert anything; `box` redirects models/, versions/, the registry
database and the dataset state into a throw-away tree with the crop tables
copied in. The job-state mirrors and the pipeline lock are per-test files
(tests/conftest.py). Nothing trains or touches a live file; conftest hashes
every live file around the session as the independent check.
"""
import json
import os
import shutil
import sqlite3
import subprocess as _sp
import sys
import tempfile
import threading
import time
import types

import pytest

from app import datasets as ds
from app import forecast_ops as fops
from app import job_state
from app import mlops, model_restore, model_review
from app import pipeline_lock
from app import schema_migrations as sm
from src import paths as P

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE_DB = os.path.join(REPO_ROOT, 'predictions.db')
ADMIN_ML_JS = os.path.join(REPO_ROOT, 'static', 'js', 'admin_ml.js')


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
    monkeypatch.setattr(fops, 'LOG_DIR', str(tmp_path / 'forecast_logs'))
    assert os.path.abspath(mlops.DB_PATH) != os.path.abspath(LIVE_DB)
    # conftest's per-test mirrors, never the live ones.
    for mod in (mlops, fops):
        assert not os.path.abspath(mod.JOB_STATE_PATH).startswith(
            os.path.join(REPO_ROOT, 'models'))
    yield


def test_the_module_sandbox_holds():
    with pytest.raises(AssertionError, match='real training subprocess'):
        mlops.subprocess.Popen(['echo'])
    with pytest.raises(AssertionError, match='real FORECAST'):
        fops.subprocess.Popen(['echo'])


@pytest.fixture
def box(tmp_path, monkeypatch):
    root = tempfile.mkdtemp(prefix='_pytest_jobstate_', dir=REPO_ROOT)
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
    monkeypatch.setattr(mlops, '_current_dataset_fingerprints',
                        lambda t: {t: 'FP-%s' % t})
    monkeypatch.setattr(mlops, '_clear_prediction_caches', lambda: None)
    monkeypatch.setattr(mlops, 'log_action', lambda *a, **k: None)
    monkeypatch.setattr(mlops.interpreter, 'resolve',
                        lambda: types.SimpleNamespace(path=sys.executable,
                                                      source='t'))
    job_before = dict(mlops._job)
    # A never-used slot, as on a worker that has done nothing yet. Earlier
    # tests leave a finished run (with a recent updated_ts) in this module
    # global, and merged() rightly prefers newer local knowledge -- which would
    # make these tests depend on what happened to run before them.
    _pristine(mlops._job)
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


def _pristine(slot):
    fresh = {k: None for k in slot}
    fresh['running'] = False
    slot.clear()
    slot.update(fresh)


def _install_popen(monkeypatch, popen):
    monkeypatch.setattr(mlops, 'subprocess',
                        types.SimpleNamespace(Popen=popen, STDOUT=_sp.STDOUT,
                                              TimeoutExpired=_sp.TimeoutExpired))


class _Gate:
    """A fake training subprocess that stays 'running' until released.

    `launched` is set when the worker reaches the subprocess -- by then the
    readiness gate has written its lines to the log -- and `release(rc)` lets
    the run finish with that exit code."""

    def __init__(self):
        self.launched = threading.Event()
        self._go = threading.Event()
        self.rc = 1

    def popen(self, *_a, **_k):
        self.launched.set()
        gate = self

        class _Proc:
            def wait(self, timeout=None):
                if gate._go.wait(timeout if timeout is not None else 60):
                    return gate.rc
                raise _sp.TimeoutExpired('fake-training', timeout)
        return _Proc()

    def release(self, rc=1):
        self.rc = rc
        self._go.set()


def _wait_idle(timeout=60):
    deadline = time.time() + timeout
    while mlops._job['running'] and time.time() < deadline:
        time.sleep(0.02)
    assert not mlops._job['running'], 'the job never finished'


_OTHER_WORKER = r'''
import json, sys
sys.path.insert(0, {repo!r})
from app import mlops
mlops.JOB_STATE_PATH = {path!r}
# A fresh interpreter: its own mlops._job has never seen the run. That IS a
# second uWSGI worker.
assert mlops._job['running'] is False and mlops._job['last_result'] is None
st = mlops.get_status()
out = {{k: st.get(k) for k in ('running', 'task', 'run_id', 'last_result',
                               'log_tail')}}
if {with_model_status!r}:
    out['model_status'] = mlops.model_status('mango')
print(json.dumps(out, default=str))
'''


def _ask_another_worker(with_model_status=False):
    code = _OTHER_WORKER.format(repo=REPO_ROOT, path=mlops.JOB_STATE_PATH,
                                with_model_status=with_model_status)
    env = dict(os.environ)
    assert env.get('PESTDSS_DB_PATH'), 'the second process would use the live DB'
    proc = _sp.run([sys.executable, '-c', code], capture_output=True, text=True,
                   timeout=120, cwd=REPO_ROOT, env=env)
    assert proc.returncode == 0, proc.stderr[-2000:]
    return json.loads(proc.stdout.strip().splitlines()[-1])


# ══════════════════════════════════════════════ 1. app/job_state

def _rec(**kw):
    base = {'running': False, 'task': None, 'label': None, 'last_result': None,
            'updated_ts': None, 'heartbeat_ts': None}
    base.update(kw)
    return base


def test_merged_prefers_the_process_that_owns_a_live_run():
    now = time.time()
    local = _rec(running=True, task='train_mango', updated_ts=now - 5)
    disk = _rec(running=False, updated_ts=now)          # newer, but not the owner
    assert job_state.merged(local, disk, now=now) is local


def test_merged_falls_back_to_the_local_copy_without_a_record():
    local = _rec(last_result={'status': 'Success'})
    assert job_state.merged(local, None) is local


def test_merged_keeps_the_local_copy_on_a_tie_or_an_older_record():
    now = time.time()
    local = _rec(updated_ts=now, last_result={'status': 'Success', 'run_id': 'L'})
    assert job_state.merged(local, _rec(updated_ts=now,
                                        last_result={'run_id': 'D'})) is local
    assert job_state.merged(local, _rec(updated_ts=now - 1,
                                        last_result={'run_id': 'D'})) is local


def test_merged_takes_a_newer_record_from_another_process():
    """THE BUG, as a rule: a worker that never ran the job must report what the
    worker that did run it wrote -- not its own empty slot."""
    now = time.time()
    fresh_worker = _rec()                                 # never saw anything
    disk = _rec(running=True, task='train_mango', updated_ts=now,
                heartbeat_ts=now, run_id='R1')
    view = job_state.merged(fresh_worker, disk, now=now)
    assert view['running'] is True and view['run_id'] == 'R1'

    done = _rec(updated_ts=now, last_result={'status': 'Success', 'run_id': 'R1'})
    assert job_state.merged(fresh_worker, done, now=now)['last_result'][
        'run_id'] == 'R1'


def test_a_run_whose_worker_stopped_is_interrupted_not_running_forever():
    """Without this the shared file would make the old stuck-"Running" bug
    universal: a worker killed mid-run would leave every process reporting a
    run that no longer exists."""
    now = time.time()
    dead = _rec(running=True, task='train_mango', label='Train Mango',
                run_id='R2', log_path='/x.log',
                updated_ts=now - job_state.STALE_AFTER - 5,
                heartbeat_ts=now - job_state.STALE_AFTER - 5)
    view = job_state.merged(_rec(), dead, now=now)
    assert view['running'] is False
    lr = view['last_result']
    assert lr['status'] == job_state.STATUS_INTERRUPTED
    assert lr['run_id'] == 'R2' and lr['task'] == 'train_mango'
    assert lr['log_path'] == '/x.log'
    assert 'deployed model is unchanged' in lr['detail']

    alive = dict(dead, heartbeat_ts=now - 1, updated_ts=now - 1)
    assert job_state.merged(_rec(), alive, now=now)['running'] is True


def test_read_treats_missing_or_garbage_as_no_record(tmp_path):
    assert job_state.read(str(tmp_path / 'absent.json')) is None
    bad = tmp_path / 'bad.json'
    bad.write_text('{not json', encoding='utf-8')
    assert job_state.read(str(bad)) is None
    arr = tmp_path / 'arr.json'
    arr.write_text('[1, 2]', encoding='utf-8')
    assert job_state.read(str(arr)) is None


def test_write_is_atomic_and_never_raises(tmp_path):
    path = str(tmp_path / 'sub' / 'job.json')
    assert job_state.write(path, {'running': True, 'n': 1}) is True
    assert job_state.read(path) == {'running': True, 'n': 1}
    assert [p for p in os.listdir(tmp_path / 'sub') if p.endswith('.tmp')] == []
    # A path that cannot be written: reported, not raised.
    blocker = tmp_path / 'afile'
    blocker.write_text('x', encoding='utf-8')
    assert job_state.write(str(blocker / 'job.json'), {'a': 1}) is False


# ══════════════════════════════════════════════ 2. the bug, across processes

def test_another_worker_sees_the_live_run_and_then_its_result(box, monkeypatch):
    """THE GUARD. A real second Python process, with its own mlops._job, asked
    while the run is live in this one -- exactly the poll that used to say
    "failed" with an empty console."""
    gate = _Gate()
    _install_popen(monkeypatch, gate.popen)
    ok, msg = mlops.start_task('train_mango', 'pytest', run_id='RUN-A')
    assert ok, msg
    try:
        assert gate.launched.wait(60), 'the run never reached its subprocess'

        mid = _ask_another_worker(with_model_status=True)
        assert mid['running'] is True, \
            'another worker reported the live run as not running'
        assert mid['task'] == 'train_mango'
        assert mid['run_id'] == 'RUN-A'
        assert '[Pipeline] Readiness' in mid['log_tail'], \
            'another worker could not stream the log (the blank console)'
        assert mid['model_status'] == 'Training'
    finally:
        gate.release(rc=1)
    _wait_idle()

    after = _ask_another_worker()
    assert after['running'] is False
    assert after['last_result'] is not None, \
        'another worker had no result for the finished run'
    assert after['last_result']['status'] == 'Failed'
    assert after['last_result']['run_id'] == 'RUN-A'


def test_the_finished_result_carries_its_run_id(box, monkeypatch):
    _install_popen(monkeypatch, lambda *a, **k: types.SimpleNamespace(
        wait=lambda timeout=None: 1))
    ok, _ = mlops.start_task('train_mango', 'pytest', run_id='RUN-B')
    assert ok
    _wait_idle()
    assert mlops._job['last_result']['run_id'] == 'RUN-B'
    assert job_state.read(mlops.JOB_STATE_PATH)['last_result']['run_id'] == 'RUN-B'

    ok, _ = mlops.start_task('train_mango', 'pytest')      # none given
    assert ok
    _wait_idle()
    generated = mlops._job['last_result']['run_id']
    assert generated and generated != 'RUN-B'


def test_results_and_tile_come_from_the_shared_record_on_a_fresh_worker(
        box, monkeypatch):
    """Simulated in-process AFTER the run (so the live run's own slot is not
    disturbed): wipe this process's slot to a never-used one and ask."""
    _install_popen(monkeypatch, lambda *a, **k: types.SimpleNamespace(
        wait=lambda timeout=None: 1))
    ok, _ = mlops.start_task('train_mango', 'pytest', run_id='RUN-C')
    assert ok
    _wait_idle()

    _pristine(mlops._job)

    assert mlops.task_results('train_mango')['last_result']['run_id'] == 'RUN-C'
    assert mlops.model_status('mango') == 'Training Failed'


# ══════════════════════════════════════════════ 3. refusal and staleness

def _another_workers_run(age=0.0, label='Train Mango Model (Random Forest)'):
    now = time.time() - age
    job_state.write(mlops.JOB_STATE_PATH, _rec(
        running=True, task='train_mango', label=label, run_id='ELSEWHERE',
        started_by='someone', updated_ts=now, heartbeat_ts=now))


def test_start_task_refuses_a_run_live_on_another_worker(box, monkeypatch):
    _install_popen(monkeypatch, lambda *a, **k: pytest.fail(
        'a second run was launched while one was live on another worker'))
    _another_workers_run()
    ok, msg = mlops.start_task('train_rice', 'pytest')
    assert not ok
    assert 'Train Mango Model (Random Forest)' in msg and 'still running' in msg
    assert mlops._job['running'] is False
    assert pipeline_lock.status() is None, 'the refused run kept the lock'


def test_a_stale_run_blocks_nothing_and_reads_interrupted(box, monkeypatch):
    _another_workers_run(age=job_state.STALE_AFTER + 30)
    st = mlops.get_status()
    assert st['running'] is False
    assert st['last_result']['status'] == job_state.STATUS_INTERRUPTED
    assert st['last_result']['run_id'] == 'ELSEWHERE'

    _install_popen(monkeypatch, lambda *a, **k: types.SimpleNamespace(
        wait=lambda timeout=None: 1))
    ok, msg = mlops.start_task('train_mango', 'pytest', run_id='RUN-D')
    assert ok, msg
    _wait_idle()
    assert mlops.get_status()['last_result']['run_id'] == 'RUN-D'


def test_the_owner_keeps_the_heartbeat_fresh_and_stops_when_done(
        box, monkeypatch):
    monkeypatch.setattr(job_state, 'HEARTBEAT_SECONDS', 0.05)
    gate = _Gate()
    _install_popen(monkeypatch, gate.popen)
    ok, _ = mlops.start_task('train_mango', 'pytest', run_id='RUN-E')
    assert ok
    try:
        assert gate.launched.wait(60)
        first = job_state.read(mlops.JOB_STATE_PATH)['heartbeat_ts']
        deadline = time.time() + 10
        while time.time() < deadline:
            time.sleep(0.05)
            if job_state.read(mlops.JOB_STATE_PATH)['heartbeat_ts'] > first:
                break
        assert job_state.read(mlops.JOB_STATE_PATH)['heartbeat_ts'] > first, \
            'the live run never refreshed its heartbeat'
    finally:
        gate.release(rc=1)
    _wait_idle()
    time.sleep(0.3)                  # several ticks: none may revive the run
    rec = job_state.read(mlops.JOB_STATE_PATH)
    assert rec['running'] is False and rec['last_result']['run_id'] == 'RUN-E'


# ══════════════════════════════════════════════ 4. the route

def test_the_run_route_answers_the_pages_click_with_json(admin_client):
    resp = admin_client.post('/admin/ml/run/not_a_task',
                             data={'csrf_token': admin_client.csrf},
                             headers={'X-Requested-With': 'fetch'})
    assert resp.status_code == 200
    body = resp.get_json()
    assert body == {'ok': False, 'message': 'Unknown task.', 'run_id': None}
    with admin_client.session_transaction() as sess:
        assert not sess.get('_flashes'), \
            'a JSON refusal was also flashed onto a page no one sees'


def test_an_accepted_click_gets_the_id_its_result_will_carry(
        admin_client, box, monkeypatch):
    # admin_client first: logging in renders /admin/forecast, which must read
    # the real test database before `box` points the registry elsewhere.
    _install_popen(monkeypatch, lambda *a, **k: types.SimpleNamespace(
        wait=lambda timeout=None: 1))
    resp = admin_client.post('/admin/ml/run/train_mango',
                             data={'csrf_token': admin_client.csrf},
                             headers={'X-Requested-With': 'fetch'})
    body = resp.get_json()
    assert body['ok'] is True and len(body['run_id']) == 32
    _wait_idle()
    assert mlops.get_status()['last_result']['run_id'] == body['run_id']


def test_a_plain_form_post_still_redirects(admin_client):
    resp = admin_client.post('/admin/ml/run/not_a_task',
                             data={'csrf_token': admin_client.csrf})
    assert resp.status_code in (302, 303)


# ══════════════════════════════════════════════ 5. the forecast slot

@pytest.fixture
def fslot():
    before = dict(fops._job)
    _pristine(fops._job)                  # see the note in `box`
    try:
        yield
    finally:
        deadline = time.time() + 15
        while fops._job['running'] and time.time() < deadline:
            time.sleep(0.05)
        fops._job.clear()
        fops._job.update(before)


def test_the_forecast_page_sees_a_backtest_running_on_another_worker(fslot):
    now = time.time()
    job_state.write(fops.JOB_STATE_PATH, {
        'running': True, 'track': 'forecast_rice', 'label': 'forecast_rice_vX',
        'run_id': 'F1', 'started_ts': now, 'updated_ts': now,
        'heartbeat_ts': now, 'last_result': None})
    st = fops.get_status()
    assert st['running'] is True and st['label'] == 'forecast_rice_vX'

    job_state.write(fops.JOB_STATE_PATH, {
        'running': True, 'track': 'forecast_rice', 'label': 'forecast_rice_vX',
        'run_id': 'F1', 'updated_ts': now - job_state.STALE_AFTER - 5,
        'heartbeat_ts': now - job_state.STALE_AFTER - 5, 'last_result': None})
    st = fops.get_status()
    assert st['running'] is False
    assert st['last_result']['status'] == job_state.STATUS_INTERRUPTED


def test_start_backtest_refuses_a_backtest_live_on_another_worker(fslot):
    now = time.time()
    job_state.write(fops.JOB_STATE_PATH, {
        'running': True, 'track': 'forecast_mango', 'label': 'forecast_mango_vX',
        'run_id': 'F2', 'updated_ts': now, 'heartbeat_ts': now,
        'last_result': None})
    ok, msg = fops.start_backtest('forecast_rice', 'pytest')
    assert not ok
    assert 'forecast_mango_vX' in msg and 'still in progress' in msg
    assert fops._job['running'] is False


# ══════════════════════════════════════════════ 6. the page's poll rule (node)

_NODE_HARNESS = r'''
const fs = require('fs');
const vm = require('vm');
const ctx = { document: { addEventListener() {} }, window: {}, console };
vm.createContext(ctx);
// `node -e` puts the first extra argument at argv[1].
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), ctx);
const cases = JSON.parse(process.argv[2]);
const out = cases.map(([watch, data]) => ctx.mlPollDecision(watch, data));
process.stdout.write(JSON.stringify(out));
'''


def _decide(cases):
    node = shutil.which('node')
    if not node:
        pytest.skip('node is not installed')
    proc = _sp.run([node, '-e', _NODE_HARNESS, ADMIN_ML_JS, json.dumps(cases)],
                   capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


WATCHING = {'running': True, 'runId': 'R1', 'unknownPolls': 0}


def test_not_running_without_a_result_is_never_a_failure():
    """THE BUG, in the page: this exact payload is what a worker that did not
    run the job returned, and it used to render "Operation failed"."""
    out = _decide([
        [WATCHING, {'running': False, 'last_result': None}],
        [WATCHING, {'running': False, 'last_result': {}}],
    ])
    assert [d['action'] for d in out] == ['wait', 'wait']


def test_the_page_says_unknown_after_waiting_not_failed():
    limit_minus_one = dict(WATCHING, unknownPolls=4)
    out = _decide([[limit_minus_one, {'running': False, 'last_result': None}]])
    assert out[0]['action'] == 'unknown'


def test_another_runs_result_is_never_taken_as_this_runs():
    out = _decide([[WATCHING, {'running': False, 'last_result': {
        'status': 'Failed', 'run_id': 'SOMEONE-ELSE'}}]])
    assert out[0]['action'] == 'wait'


def test_this_runs_result_finishes_the_run():
    out = _decide([
        [WATCHING, {'running': False,
                    'last_result': {'status': 'Success', 'run_id': 'R1'}}],
        [WATCHING, {'running': True}],
        [{'running': False, 'runId': None, 'unknownPolls': 0},
         {'running': False, 'last_result': None}],
    ])
    assert out[0] == {'action': 'finish',
                      'result': {'status': 'Success', 'run_id': 'R1'}}
    assert out[1]['action'] == 'running'
    assert out[2]['action'] == 'idle'


def test_the_page_script_uses_the_rule_and_asks_for_json():
    js = open(ADMIN_ML_JS, encoding='utf-8').read()
    assert 'finishRun(data.last_result || {})' not in js
    assert 'mlPollDecision(state, data)' in js
    assert "'X-Requested-With': 'fetch'" in js
    # The card buttons are repainted once polling stops (the leftover
    # "Running..." spinner under a finished console).
    finish = js[js.index('function finishRun(lr)'):]
    assert 'refreshReadiness();' in finish[:400]
