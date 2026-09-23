"""Phase 3, Stage 4: a successful dataset import starts the pipeline itself.

WHAT THIS STAGE ADDED
---------------------
admin.dataset_import now takes the cross-process pipeline lock BEFORE parsing
the upload, and HANDS that same lock to the training run it starts when the
import commits. One lock across both phases, so no window opens between them.

Everything downstream is unchanged and already tested: the readiness gate
(Stage 3), the EDA snapshot (Stage 3), candidate registration and human
approval (Stage 2). This module tests the trigger and the lock handover only.

SAFETY -- SANDBOXED FROM THE FIRST LINE
---------------------------------------
Same discipline as Stage 3, for the reason Stages 1 and 2 both learned the
expensive way: a test that proves a guard works must not depend on that guard
to stay safe. The autouse fixture clears PESTDSS_MODELS_OUT, points
paths.MODELS_DIR at tmp_path, sandboxes every dataset path and the lock file,
and replaces mlops.subprocess with one that REFUSES to start a process. Those
apply to every test here regardless of what any mutation disables, so no
mutation check can turn a test into a real import or a real training run.
tests/conftest.py hashes every live file around the session as the independent
check.
"""
import io
import json
import os
import shutil
import sqlite3
import subprocess as _sp
import tempfile
import time
import types

import pytest

from app import datasets as ds
from app import mlops, model_restore, pipeline_lock
from app import forecast_ops as fops
from app import schema_migrations as sm
from src import paths as P

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CROPS = ('rice', 'mango', 'eggplant')


# ══════════════════════════════════════════════════════ sandbox

@pytest.fixture(autouse=True)
def _nothing_here_can_reach_a_live_path(tmp_path, monkeypatch):
    """Applied to EVERY test in this module, before it asserts anything."""
    monkeypatch.delenv(P.MODELS_OUT_ENV, raising=False)
    deployed = tmp_path / '_deployed_sandbox'
    deployed.mkdir(exist_ok=True)
    monkeypatch.setattr(P, 'MODELS_DIR', str(deployed))

    def _refuse(*_a, **_k):
        raise AssertionError(
            'a test in this module tried to launch a real subprocess. The '
            'trigger is tested by observing the call, never by training.')

    monkeypatch.setattr(mlops, 'subprocess',
                        types.SimpleNamespace(Popen=_refuse, STDOUT=_sp.STDOUT,
                                              TimeoutExpired=_sp.TimeoutExpired))

    # Phase 4 Stage 3 extends this muzzle to the FORECAST subprocess too. The
    # classifier worker now chains a forecast on upload-triggered runs, so a
    # mutation of that chaining condition could launch a real forecast from any
    # test here that runs the worker thread. Same lesson as Phase 3's two
    # live-data incidents: a test must never rely on the logic under test.
    def _refuse_forecast(*_a, **_k):
        raise AssertionError(
            'a test in this module tried to launch a real FORECAST subprocess. '
            'Chaining is tested by observing the call, never by forecasting.')

    monkeypatch.setattr(fops, 'subprocess',
                        types.SimpleNamespace(Popen=_refuse_forecast,
                                              STDOUT=_sp.STDOUT,
                                              TimeoutExpired=_sp.TimeoutExpired))
    yield


def test_the_module_sandbox_blocks_a_launch_and_hides_live_models():
    """Load-bearing, so checked rather than trusted."""
    with pytest.raises(AssertionError, match='real subprocess'):
        mlops.subprocess.Popen(['echo', 'hi'])
    assert os.path.abspath(P.MODELS_DIR) != os.path.abspath(
        os.path.join(REPO_ROOT, 'models'))


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    """Datasets, models, versions and the registry, all in a throw-away tree.

    Autouse, so a test cannot forget it. The live CSVs are COPIED in, so the
    import path sees realistic columns while every write lands on the copy.
    """
    root = tempfile.mkdtemp(prefix='_pytest_s4_', dir=REPO_ROOT)
    data = os.path.join(root, 'data')
    models = os.path.join(root, 'models')
    versions = os.path.join(models, 'versions')
    os.makedirs(data)
    os.makedirs(versions)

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
                           (model_restore, 'DB_PATH', db)):
        monkeypatch.setattr(mod, attr, val)
    monkeypatch.setattr(mlops, '_clear_prediction_caches', lambda: None)

    job_before = dict(mlops._job)
    try:
        yield types.SimpleNamespace(root=root, data=data, models=models,
                                    versions=versions, conn=conn)
    finally:
        # No test in this module starts a worker thread -- subprocess is muzzled
        # and start_task is either stubbed or has _launch replaced. So the slot
        # is reset directly rather than waited on: several tests deliberately
        # leave _job['running'] True, and a wait would simply burn its full
        # timeout on each of them (60s of a 68s module, measured).
        #
        # mlops._job is a MODULE GLOBAL, so restoring it matters beyond this
        # file: a failed run left in it makes model_status() report "Training
        # Failed" for that track in every later test file.
        mlops._job.clear()
        mlops._job.update(job_before)
        conn.close()
        for tok in ([pipeline_lock.status()] if pipeline_lock.status() else []):
            pipeline_lock.release(tok.get('token'))
        shutil.rmtree(root, ignore_errors=True)


@pytest.fixture
def spy(monkeypatch):
    """Record every start_task call instead of running one."""
    calls = []

    def _fake(task, username, candidate=True, lock_token=None):
        calls.append({'task': task, 'username': username,
                      'candidate': candidate, 'lock_token': lock_token,
                      'lock_at_call': pipeline_lock.status()})
        return True, '%s started.' % task

    monkeypatch.setattr(mlops, 'start_task', _fake)
    return calls


#: Rows sent by upload() unless a test asks for a different slice.
#:
#: A SLICE of the real table, not the whole thing. These tests are about the
#: TRIGGER and the lock handover: start_task is a stub in almost all of them,
#: so the readiness gate never runs and the row count carries no meaning here.
#: Importing the full 1797-row Rice table thirty times over ran the entire
#: validation and feature-engineering pipeline each time -- minutes of CPU and
#: tens of thousands of sklearn warnings, to prove nothing this module claims.
#: What prepare_import actually checks is the header and the column contract,
#: and a slice keeps both intact.
UPLOAD_ROWS = 60


def upload(client, key, rows=UPLOAD_ROWS, filename='upload.csv'):
    """POST a real CSV to the import route."""
    src = ds.DATASETS[key]['path']
    body = io.open(src, encoding='utf-8').read()
    if rows is not None:
        lines = body.splitlines()
        body = '\n'.join(lines[:rows + 1]) + '\n'
    return client.post(
        '/admin/datasets/%s/import' % key,
        data={'csrf_token': client.csrf,
              'file': (io.BytesIO(body.encode('utf-8')), filename)},
        content_type='multipart/form-data', follow_redirects=True)


def flashes(resp):
    return resp.get_data(as_text=True)


# ═══════════════════════════════════════ 1. the lock is taken before parsing

def test_a_held_lock_refuses_the_upload_before_anything_is_written(
        admin_client, sandbox):
    """THE GUARD. Refused before a byte is parsed, so there is nothing to undo."""
    token = pipeline_lock.acquire('train', crop='rice', owner='someone-else')
    path = ds.DATASETS['rice']['path']
    before = io.open(path, 'rb').read()

    resp = upload(admin_client, 'rice')

    assert 'in progress' in flashes(resp)
    assert io.open(path, 'rb').read() == before, \
        'a refused upload still rewrote the dataset'
    # The other holder still owns it -- the refusal released nothing.
    assert (pipeline_lock.status() or {}).get('token') == token
    pipeline_lock.release(token)


def test_a_held_lock_refuses_whatever_crop_holds_it(admin_client, sandbox):
    """No queue, and no per-crop exemption: one pipeline at a time."""
    token = pipeline_lock.acquire('train', crop='eggplant', owner='other')
    resp = upload(admin_client, 'mango')
    assert 'in progress' in flashes(resp)
    pipeline_lock.release(token)


def test_a_successful_import_leaves_no_lock_behind(admin_client, sandbox, spy):
    """The worker owns it after the handover; here start_task is a stub that
    never runs one, so nothing should still be holding it at the end."""
    upload(admin_client, 'rice')
    assert spy, 'training was not triggered'
    # The stub accepted the token, so ownership moved; the route must not have
    # released it on the way out.
    assert spy[0]['lock_token'] is not None


# ═══════════════════════════════════════ 2. the trigger

@pytest.mark.parametrize('key', CROPS)
def test_a_committed_crop_import_starts_that_crop_s_training(
        admin_client, sandbox, spy, key):
    resp = upload(admin_client, key)

    assert len(spy) == 1, spy
    assert spy[0]['task'] == 'train_%s' % key
    assert spy[0]['candidate'] is True
    assert 'training started' in flashes(resp).lower()


def test_the_import_hands_over_the_lock_it_already_holds(admin_client, sandbox,
                                                         spy):
    """One lock across both phases. Releasing after the import and
    re-acquiring for training would open a window in which another write could
    land between them -- and the model would then train on a file nobody
    reviewed."""
    upload(admin_client, 'rice')

    call = spy[0]
    assert call['lock_token'], 'training was started without the import lock'
    held = call['lock_at_call']
    assert held is not None, 'the lock was released before training was started'
    assert held['token'] == call['lock_token'], \
        'training got a DIFFERENT lock -- it was re-acquired, not handed over'
    assert held['crop'] == 'rice'


def test_a_weather_import_takes_no_lock_and_starts_no_training(
        admin_client, sandbox, spy):
    """Weather feeds no model, so it is exempt from the lock by design and has
    nothing to train. Locking it would only serialise it against runs it
    cannot affect."""
    assert 'weather' not in pipeline_lock.LOCKED_DATASETS

    resp = upload(admin_client, 'weather')

    assert spy == [], 'a weather import triggered training'
    assert 'training started' not in flashes(resp).lower()


def test_a_weather_import_is_not_refused_by_a_busy_pipeline(admin_client,
                                                            sandbox, spy):
    """It takes no lock, so a running pipeline is none of its business."""
    token = pipeline_lock.acquire('train', crop='rice', owner='other')
    resp = upload(admin_client, 'weather')

    # The page shows the running-pipeline banner (the lock IS held), but the
    # weather import itself went through: it takes no lock to be refused by.
    assert 'Dataset prepared' in flashes(resp), 'the weather import was refused'
    # Deliberately NOT comparing the file bytes: the upload IS the file's own
    # content, so identical bytes prove nothing either way. 'Dataset prepared'
    # is what proves the import committed.
    assert spy == []
    assert (pipeline_lock.status() or {}).get('token') == token,         'the weather import disturbed a lock it should never have touched'
    pipeline_lock.release(token)


# ═══════════════════════════════════════ 3. failure paths

def test_a_rejected_import_starts_no_training_and_frees_the_lock(
        admin_client, sandbox, spy):
    """Nothing was committed, so there is nothing to train on."""
    resp = admin_client.post(
        '/admin/datasets/rice/import',
        data={'csrf_token': admin_client.csrf,
              'file': (io.BytesIO(b'not,a,valid\nrice,table,here\n'), 'x.csv')},
        content_type='multipart/form-data', follow_redirects=True)

    assert spy == [], 'a rejected import triggered training'
    assert pipeline_lock.status() is None, 'a rejected import leaked the lock'
    assert resp.status_code == 200


def test_no_file_chosen_frees_the_lock(admin_client, sandbox, spy):
    resp = admin_client.post(
        '/admin/datasets/rice/import',
        data={'csrf_token': admin_client.csrf},
        content_type='multipart/form-data', follow_redirects=True)
    assert 'choose a CSV' in flashes(resp)
    assert pipeline_lock.status() is None
    assert spy == []


def test_a_refused_start_does_not_roll_back_the_import(admin_client, sandbox,
                                                       monkeypatch):
    """The rows are committed, verified and backed up by then. Throwing them
    away because an interpreter could not be resolved would destroy good work
    to tidy up after a separate problem."""
    monkeypatch.setattr(mlops, 'start_task',
                        lambda *a, **k: (False, 'no interpreter.'))
    path = ds.DATASETS['rice']['path']
    before_rows = len(io.open(path, encoding='utf-8').read().splitlines())

    resp = upload(admin_client, 'rice')

    body = flashes(resp)
    assert 'Dataset prepared' in body, 'the import was not reported as done'
    assert 'could not start' in body
    assert 'no interpreter' in body
    after_rows = len(io.open(path, encoding='utf-8').read().splitlines())
    assert after_rows != before_rows, 'the import did not actually commit'
    assert ds.fingerprint('rice') is not None


def test_a_refused_start_releases_the_lock(admin_client, sandbox, monkeypatch):
    """THE GUARD. start_task refused, so ownership never moved -- the route
    still holds it and must give it back, or every write in the app is refused
    until the lock goes stale."""
    monkeypatch.setattr(mlops, 'start_task',
                        lambda *a, **k: (False, 'nope.'))

    upload(admin_client, 'rice')

    assert pipeline_lock.status() is None, \
        'a refused training start leaked the import lock'


def test_an_exception_after_the_commit_releases_the_lock(admin_client, sandbox,
                                                         monkeypatch):
    """THE GUARD for the gap this stage created. Nothing used to sit between
    the commit and the redirect; now the route holds a lock across it, and an
    exception there would hold it for the full staleness window."""
    def _boom(*_a, **_k):
        raise RuntimeError('kaboom')

    monkeypatch.setattr(mlops, 'start_task', _boom)

    with pytest.raises(RuntimeError, match='kaboom'):
        upload(admin_client, 'rice')

    assert pipeline_lock.status() is None, \
        'an exception between commit and hand-over leaked the lock'


# ═══════════════════════════════════════ 4. what must NOT trigger

def test_calling_prepare_import_directly_starts_no_training(sandbox, spy):
    """The trigger lives in the ROUTE. Existing tests call prepare_import
    directly and must not start training runs as a side effect."""
    src = ds.DATASETS['rice']['path']
    body = io.open(src, encoding='utf-8').read()

    from werkzeug.datastructures import FileStorage
    upload_file = FileStorage(stream=io.BytesIO(body.encode('utf-8')),
                              filename='x.csv')

    ds.prepare_import('rice', upload_file)

    assert spy == [], 'prepare_import itself triggered training'


@pytest.mark.parametrize('url, data', [
    ('/admin/datasets/rice/rows/add', {'Year': '2024', 'Month': '6'}),
    ('/admin/datasets/rice/rows/1/edit', {'Year': '2024', 'Month': '6'}),
    ('/admin/datasets/rice/rows/1/delete', {}),
])
def test_record_level_edits_do_not_trigger_the_pipeline(admin_client, sandbox,
                                                        spy, url, data):
    """Confirmed decision: a single-row change is not an import, and manual
    Train stays available for it. Easy to wire in by accident while editing
    the same route file, so it is asserted rather than assumed."""
    data = dict(data, csrf_token=admin_client.csrf)
    admin_client.post(url, data=data, follow_redirects=True)
    assert spy == [], 'a record-level edit triggered the training pipeline'


# ═══════════════════════════════════════ 5. the borrowed lock in start_task

def test_start_task_with_a_borrowed_token_acquires_nothing(sandbox, monkeypatch):
    token = pipeline_lock.acquire('import', crop='rice', owner='admin')

    def _no_acquire(*_a, **_k):
        pytest.fail('start_task acquired a second lock instead of borrowing')

    monkeypatch.setattr(pipeline_lock, 'acquire', _no_acquire)
    monkeypatch.setattr(mlops, '_launch', lambda *a, **k: (True, 'started.'))
    monkeypatch.setattr(mlops.interpreter, 'resolve',
                        lambda: types.SimpleNamespace(path='py', source='t'))

    ok, _msg = mlops.start_task('train_rice', 'admin', lock_token=token)

    assert ok is True
    pipeline_lock.release(token)


def test_a_borrowed_lock_is_relabelled_to_what_is_actually_happening(
        sandbox, monkeypatch):
    """THE GUARD. `purpose` is what describe() turns into the refusal message
    everyone else sees. Left as 'import', it would tell anyone refused during
    the training run that an import is in progress -- false for most of the
    wait, and badly understating how long it will take."""
    token = pipeline_lock.acquire('import', crop='rice', owner='admin')
    assert pipeline_lock.status()['purpose'] == 'import'
    monkeypatch.setattr(mlops, '_launch', lambda *a, **k: (True, 'started.'))
    monkeypatch.setattr(mlops.interpreter, 'resolve',
                        lambda: types.SimpleNamespace(path='py', source='t'))

    mlops.start_task('train_rice', 'admin', lock_token=token)

    assert pipeline_lock.status()['purpose'] == 'train'
    assert 'Training a model' in pipeline_lock.describe(pipeline_lock.status())
    pipeline_lock.release(token)


def test_a_refusal_never_releases_a_lock_the_caller_owns(sandbox, monkeypatch):
    """THE GUARD. Releasing a caller's lock on a path that changed nothing
    would free it while the caller still believed it held it."""
    token = pipeline_lock.acquire('import', crop='rice', owner='admin')
    monkeypatch.setattr(mlops.interpreter, 'resolve',
                        lambda: types.SimpleNamespace(path=None,
                                                      source='unresolved'))

    ok, _msg = mlops.start_task('train_rice', 'admin', lock_token=token)

    assert ok is False
    assert (pipeline_lock.status() or {}).get('token') == token, \
        'a refusal released the borrowed lock out from under its owner'
    pipeline_lock.release(token)


def test_a_busy_job_slot_refusal_keeps_the_borrowed_lock(sandbox, monkeypatch):
    """The OTHER refusal path, and the one a mutation check found untested.

    The interpreter check returns before the lock block is reached at all; this
    one returns from inside it, after the borrow has been recorded. Both must
    leave a caller's lock alone -- releasing it here would free it while the
    route still believed it held it, and the route's own finally would then
    release a lock somebody else had since taken.
    """
    token = pipeline_lock.acquire('import', crop='rice', owner='admin')
    monkeypatch.setattr(mlops.interpreter, 'resolve',
                        lambda: types.SimpleNamespace(path='py', source='t'))
    monkeypatch.setitem(mlops._job, 'running', True)
    monkeypatch.setitem(mlops._job, 'label', 'Something Else')

    ok, msg = mlops.start_task('train_rice', 'admin', lock_token=token)

    assert ok is False and 'still' in msg
    assert (pipeline_lock.status() or {}).get('token') == token,         'a busy-slot refusal released the borrowed lock out from under its owner'
    pipeline_lock.release(token)


def test_a_launch_failure_keeps_the_borrowed_lock(sandbox, monkeypatch):
    """Third refusal path: _launch itself raises. Same rule."""
    token = pipeline_lock.acquire('import', crop='rice', owner='admin')
    monkeypatch.setattr(mlops.interpreter, 'resolve',
                        lambda: types.SimpleNamespace(path='py', source='t'))

    def _boom(*_a, **_k):
        raise OSError('disk full')

    monkeypatch.setattr(mlops, '_launch', _boom)

    with pytest.raises(OSError):
        mlops.start_task('train_rice', 'admin', lock_token=token)

    assert (pipeline_lock.status() or {}).get('token') == token,         'a launch failure released the borrowed lock'
    assert mlops._job['running'] is False
    pipeline_lock.release(token)


def test_a_busy_job_slot_still_releases_a_lock_start_task_acquired(
        sandbox, monkeypatch):
    """The un-borrowed side of the same branch stays as it was."""
    monkeypatch.setattr(mlops.interpreter, 'resolve',
                        lambda: types.SimpleNamespace(path='py', source='t'))
    monkeypatch.setitem(mlops._job, 'running', True)
    monkeypatch.setitem(mlops._job, 'label', 'Something Else')

    ok, _msg = mlops.start_task('train_rice', 'admin')

    assert ok is False
    assert pipeline_lock.status() is None,         'start_task kept a lock it acquired itself after refusing'


def test_start_task_without_a_token_still_releases_what_it_acquired(
        sandbox, monkeypatch):
    """The un-borrowed path is unchanged."""
    monkeypatch.setattr(mlops.interpreter, 'resolve',
                        lambda: types.SimpleNamespace(path=None,
                                                      source='unresolved'))
    ok, _msg = mlops.start_task('train_rice', 'admin')
    assert ok is False
    assert pipeline_lock.status() is None


# ═══════════════════════════════════════ 6. relabel itself

def test_relabel_is_token_checked(sandbox):
    """Same rule as release() and heartbeat(): a caller that no longer owns the
    lock cannot rewrite it."""
    token = pipeline_lock.acquire('import', crop='rice', owner='admin')
    assert pipeline_lock.relabel('not-the-token', 'train') is False
    assert pipeline_lock.status()['purpose'] == 'import'
    assert pipeline_lock.relabel(token, 'train') is True
    assert pipeline_lock.status()['purpose'] == 'train'
    pipeline_lock.release(token)


def test_relabel_refuses_an_unknown_purpose(sandbox):
    token = pipeline_lock.acquire('import', crop='rice', owner='admin')
    with pytest.raises(ValueError, match='unknown lock purpose'):
        pipeline_lock.relabel(token, 'nonsense')
    assert pipeline_lock.status()['purpose'] == 'import'
    pipeline_lock.release(token)


def test_relabel_on_a_free_lock_changes_nothing(sandbox):
    assert pipeline_lock.status() is None
    assert pipeline_lock.relabel('anything', 'train') is False


# ═══════════════════════════════════════ 7. the page

def test_the_import_button_is_disabled_while_a_pipeline_runs(admin_client,
                                                             sandbox):
    token = pipeline_lock.acquire('train', crop='rice', owner='admin')
    try:
        html = admin_client.get('/admin/datasets').get_data(as_text=True)
        assert 'Pipeline running' in html
        assert 'pipelineBusyBanner' in html
        assert 'disabled' in html
    finally:
        pipeline_lock.release(token)


def test_the_import_button_is_live_when_nothing_is_running(admin_client,
                                                           sandbox):
    assert pipeline_lock.status() is None
    html = admin_client.get('/admin/datasets').get_data(as_text=True)
    assert 'Import Dataset' in html
    assert 'pipelineBusyBanner' not in html


def test_the_page_keys_the_button_off_the_lock_not_the_job_slot():
    """Under uWSGI the job slot is per-worker-process; the lock is not. Keying
    the button off _job would leave it enabled for a run another worker
    started -- and the button would then disagree with the server-side
    refusal."""
    admin_py = io.open(os.path.join(REPO_ROOT, 'app', 'admin.py'),
                       encoding='utf-8').read()
    start = admin_py.index('def datasets_page')
    body = admin_py[start:start + 2000]
    assert 'pipeline_lock.status()' in body
    assert 'mlops.get_status' not in body


def test_the_module_sandbox_blocks_a_forecast_launch():
    """The forecast muzzle is load-bearing, so it is checked, not trusted."""
    with pytest.raises(AssertionError, match='real FORECAST'):
        fops.subprocess.Popen(['echo', 'hi'])
