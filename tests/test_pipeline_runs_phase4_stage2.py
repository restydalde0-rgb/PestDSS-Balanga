"""Phase 4 Stage 2: pipeline_runs records every run, failures included.

WHAT THIS STAGE ADDED
  * app/pipeline_runs.py -- the table (additive, all columns nullable, no CHECK),
    a writer that never breaks a run, and forecast_failure(), which reads a
    failed forecast's reason from the file the runner stopped at.
  * forecast_ops and mlops write one row per forecast run and per TRAINING run.
    forecast_versions and model_versions are untouched: a failure still leaves
    no registry row there.
  * Forecast Model Management section 8, "Latest Run Not Produced", at the
    stable anchor #fm-last_not_produced.

SANDBOX -- IN FROM THE FIRST LINE
  * The autouse fixture below makes mlops REFUSE to start a process unless a
    test installs its own stub; no classifier is ever trained here.
  * Forecast runs go through conftest's version sandbox (autouse), and either
    a stub runner written into tmp_path or the real runner against
    sandboxed_rice_table (a tmp copy of the frozen fixture).
  * Classifier runs use `box`: sandboxed models/, versions/, registry database
    and COPIES of the crop tables.
  * Rows land in the session's throw-away database or a tmp_path database.
  * tests/conftest.py hashes every live file AND the live predictions.db
    around the session as the independent check.
"""
import json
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

from app import cache_invalidation as ci
from app import datasets as ds
from app import forecast_ops as ops
from app import forecast_sections as fsec
from app import mlops, model_restore, model_review
from app import pipeline_lock
from app import pipeline_runs as pr
from app import schema_migrations as sm
from src import paths as P

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE_DB = os.path.join(REPO_ROOT, 'predictions.db')
LIVE_RICE = os.path.join(REPO_ROOT, 'data', 'processed', 'features.csv')
TRACK = 'forecast_rice'


# ══════════════════════════════════════════════════════ sandbox

@pytest.fixture(autouse=True)
def _nothing_here_can_reach_a_live_path(tmp_path, monkeypatch):
    """Every test, before it can assert anything: no training subprocess, no
    live models/ for the training scripts, and the forecast database is the
    session's throw-away one."""
    monkeypatch.delenv(P.MODELS_OUT_ENV, raising=False)
    deployed = tmp_path / '_deployed_sandbox'
    deployed.mkdir(exist_ok=True)
    monkeypatch.setattr(P, 'MODELS_DIR', str(deployed))

    def _refuse(*_a, **_k):
        raise AssertionError('a test in this module tried to launch a real '
                             'training subprocess')

    monkeypatch.setattr(mlops, 'subprocess',
                        types.SimpleNamespace(Popen=_refuse, STDOUT=_sp.STDOUT,
                                              TimeoutExpired=_sp.TimeoutExpired))
    assert os.path.abspath(ops.DB_PATH) != os.path.abspath(LIVE_DB)
    assert os.path.abspath(mlops.DB_PATH) != os.path.abspath(LIVE_DB)
    yield


def test_the_module_sandbox_holds():
    with pytest.raises(AssertionError, match='real training subprocess'):
        mlops.subprocess.Popen(['echo'])
    assert os.path.abspath(ops.VERSIONS_DIR) != os.path.abspath(
        os.path.join(REPO_ROOT, 'models', 'versions'))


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


# ══════════════════════════════════════════════════════ 1. the table

def test_init_db_creates_the_table_nullable_and_without_check(app):
    conn = sqlite3.connect(ops.DB_PATH)
    try:
        ddl = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' "
                           "AND name = 'pipeline_runs'").fetchone()
        cols = conn.execute('PRAGMA table_info(pipeline_runs)').fetchall()
    finally:
        conn.close()
    assert ddl is not None, 'create_app did not create pipeline_runs'
    assert 'CHECK' not in ddl[0].upper()
    assert cols and all(c[3] == 0 for c in cols), 'a column is NOT NULL'


def test_record_validates_values_in_python(tmp_path):
    db = str(tmp_path / 'r.db')
    for bad in ({'system': 'nope'}, {'outcome': 'nope'}, {'trigger': 'nope'}):
        fields = dict(system=pr.SYSTEM_FORECAST, track=TRACK,
                      outcome=pr.OUTCOME_FAILED)
        fields.update(bad)
        with pytest.raises(ValueError):
            pr.record(db, **fields)
    assert _rows(db) == []


def test_record_creates_the_table_on_a_database_that_lacks_it(tmp_path):
    """A test's minimal registry, or a database predating the table."""
    db = str(tmp_path / 'bare.db')
    sqlite3.connect(db).close()
    rid = pr.record(db, system=pr.SYSTEM_CLASSIFIER, track='mango',
                    outcome=pr.OUTCOME_SUCCEEDED, reason='ok',
                    details={'a': 1})
    row = _rows(db)[0]
    assert row['id'] == rid and row['reason'] == 'ok'
    assert json.loads(row['details_json']) == {'a': 1}


def test_record_safely_swallows_and_returns_none(tmp_path):
    bad_db = str(tmp_path)                      # a directory: cannot open
    assert pr.record_safely(bad_db, system=pr.SYSTEM_FORECAST, track=TRACK,
                            outcome=pr.OUTCOME_FAILED) is None
    assert pr.record_safely(str(tmp_path / 'x.db'), system='nope',
                            track=TRACK, outcome=pr.OUTCOME_FAILED) is None


def test_latest_tolerates_a_missing_table(tmp_path):
    db = str(tmp_path / 'empty.db')
    sqlite3.connect(db).close()
    assert pr.latest(db, pr.SYSTEM_FORECAST, TRACK) is None


# ══════════════════════════════════════════════════════ 2. forecast runs

_STUB_RUNNER = """\
import json, os, sys
spec = json.loads(os.environ['PESTDSS_TEST_STUB_SPEC'])
out = sys.argv[2]
os.makedirs(out, exist_ok=True)
for name, payload in spec.get('files', {}).items():
    with open(os.path.join(out, name), 'w', encoding='utf-8') as f:
        json.dump(payload, f)
print(spec.get('stdout', '[Forecast] stub run'))
sys.exit(spec['exit'])
"""


@pytest.fixture
def stub_runner(tmp_path, monkeypatch, sandbox_dir):
    """Point forecast_ops at a stub runner that writes exactly the structured
    files a test specifies and exits with the code it specifies."""
    path = tmp_path / 'stub_runner.py'
    path.write_text(_STUB_RUNNER, encoding='utf-8')
    monkeypatch.setattr(ops, 'RUNNER', str(path))

    def configure(exit_code, files=None):
        monkeypatch.setenv('PESTDSS_TEST_STUB_SPEC',
                           json.dumps({'exit': exit_code, 'files': files or {}}))
    return configure


def _max_id(db_path):
    rows = _rows(db_path)
    return rows[-1]['id'] if rows else 0


def _forecast_run(cfg=None):
    # Rows are matched by id, not label: forecast labels have one-second
    # resolution, and stub runs finish well inside a second.
    global _floor
    _floor = _max_id(ops.DB_PATH)
    ok, msg = ops.start_backtest(TRACK, 'pytest', cfg=cfg)
    assert ok, msg
    deadline = time.time() + 600
    while ops.get_status()['running'] and time.time() < deadline:
        time.sleep(0.2)
    assert not ops.get_status()['running'], 'the forecast job never finished'
    return ops.get_status()['last_result']


_floor = 0


def _row_for(result):
    rows = [r for r in _rows(ops.DB_PATH) if r['id'] > _floor]
    assert len(rows) == 1, 'expected exactly one new pipeline_runs row, got %d' % len(rows)
    assert rows[0]['run_label'] == result['label']
    return rows[0]


def _in_sandbox(path, sandbox_dir):
    return os.path.commonpath([str(path), str(sandbox_dir)]) == str(sandbox_dir)


def _read_json(run_dir, name):
    with open(os.path.join(run_dir, name), encoding='utf-8') as f:
        return json.load(f)


def _cut_to_36_months(table):
    df = pd.read_csv(table)
    df[df['Year'] >= 2022].to_csv(table, index=False)
    ci.clear_analytics_caches()


def test_exit3_readiness_reason_is_read_from_readiness_report(
        app, sandbox_dir, sandboxed_rice_table):
    """The real runner, a real readiness refusal, on a sandbox copy cut to 36
    months. The stored reason is the report's own status and reason."""
    assert os.path.abspath(str(sandboxed_rice_table)) != os.path.abspath(LIVE_RICE)
    _cut_to_36_months(str(sandboxed_rice_table))
    before = len(ops.list_versions(TRACK))

    result = _forecast_run()
    assert _in_sandbox(result['version_dir'], sandbox_dir)
    assert 'exit code 3' in result['detail']
    row = _row_for(result)
    rd = _read_json(result['version_dir'], 'readiness_report.json')

    assert row['outcome'] == pr.OUTCOME_NOT_PRODUCED
    assert row['stage'] == 'readiness' and row['exit_code'] == 3
    assert row['reason'] == '%s: %s' % (rd['status'], rd['reason'])
    assert '42' in row['reason']
    details = json.loads(row['details_json'])
    assert [c['key'] for c in details['failed_checks']] == ['backtest_feasible']
    assert row['system'] == 'forecast' and row['run_trigger'] == 'manual'
    assert len(ops.list_versions(TRACK)) == before, \
        'a failed run must still leave no forecast_versions row'


def test_exit4_design_reason_is_read_from_backtest_results(app, stub_runner):
    reason = 'Only 30 monthly periods are available. [stub %s]' % uuid.uuid4().hex
    stub_runner(4, {'backtest_results.json':
                    {'available': False, 'design': {'feasible': False,
                                                    'reason': reason}}})
    row = _row_for(_forecast_run())
    assert (row['outcome'], row['stage'], row['reason']) == (
        pr.OUTCOME_NOT_PRODUCED, 'backtest_design', reason)


def test_exit5_champion_reason_includes_every_excluded_candidate(app, stub_runner):
    """The shape recorded by the real Sep 22 Rice runs, verbatim."""
    champion = {
        'available': False,
        'reason': 'No candidate completed enough valid backtest folds.',
        'excluded': [
            {'key': 'seasonal_naive', 'label': 'Seasonal Naive',
             'reason': 'Completed only 2 of 2 folds (needs 3).'},
            {'key': 'sarima', 'label': 'SARIMA (1,1,0)(1,1,0)[12]',
             'reason': 'Completed only 1 of 2 folds (needs 3).'}],
        'required_folds': 3}
    stub_runner(5, {'forecast_metrics.json': {'champion': champion,
                                              'backtest_design': {}}})
    before = len(ops.list_versions(TRACK))
    row = _row_for(_forecast_run())
    assert row['outcome'] == pr.OUTCOME_NOT_PRODUCED
    assert row['stage'] == 'champion'
    assert row['reason'] == (
        'No candidate completed enough valid backtest folds. '
        'Seasonal Naive: Completed only 2 of 2 folds (needs 3). '
        'SARIMA (1,1,0)(1,1,0)[12]: Completed only 1 of 2 folds (needs 3).')
    details = json.loads(row['details_json'])
    assert details['required_folds'] == 3
    assert details['excluded'] == champion['excluded']
    assert len(ops.list_versions(TRACK)) == before


def test_exit6_validation_problems_are_a_failure_not_a_data_outcome(app, stub_runner):
    stub_runner(6, {'validation.json': {'passed': False,
                                        'problems': ['negative value in 2025-03',
                                                     'NaN in interval']}})
    row = _row_for(_forecast_run())
    assert row['outcome'] == pr.OUTCOME_FAILED
    assert row['stage'] == 'output_validation'
    assert row['reason'] == ('Forecast output validation failed: '
                             'negative value in 2025-03; NaN in interval')


_CRASH_WRAPPER = """\
import os, runpy, sys
REPO = {repo!r}
sys.path[:0] = [REPO, os.path.join(REPO, 'scripts'), os.path.join(REPO, 'src')]
from src import forecasting
def _boom(*a, **k):
    raise RuntimeError({mark!r})
forecasting.build_series = _boom
runpy.run_path({inner!r}, run_name='__main__')
"""


def test_exit1_crash_reason_is_the_runners_own_traceback(
        app, sandbox_dir, sandboxed_rice_table, tmp_path, monkeypatch):
    """No structured file exists for a crash. The REAL runner is made to crash
    inside main() (through the sandboxed wrapper, so it reads the sandbox
    table); its own crash handler prints the marker and traceback, and the row
    must carry that traceback exactly as the log has it."""
    assert os.path.abspath(str(sandboxed_rice_table)) != os.path.abspath(LIVE_RICE)
    mark = 'stage2-crash-%s' % uuid.uuid4().hex
    wrapper = tmp_path / 'crash_runner.py'
    wrapper.write_text(_CRASH_WRAPPER.format(repo=REPO_ROOT, mark=mark,
                                             inner=ops.RUNNER), encoding='utf-8')
    monkeypatch.setattr(ops, 'RUNNER', str(wrapper))

    result = _forecast_run()
    assert _in_sandbox(result['version_dir'], sandbox_dir)
    assert 'exit code 1' in result['detail']
    row = _row_for(result)
    with open(result['log_path'], encoding='utf-8') as f:
        log = f.read()
    marker = '[Forecast] ERROR unhandled exception:'
    assert marker in log
    expected = log[log.rindex(marker) + len(marker):].strip()

    assert row['outcome'] == pr.OUTCOME_FAILED and row['stage'] == 'crash'
    assert row['exit_code'] == 1
    assert row['reason'] == expected
    assert row['reason'].startswith('Traceback (most recent call last):')
    assert row['reason'].rstrip().endswith('RuntimeError: %s' % mark)


def test_exit0_verification_failure_reason_is_the_apps_detail(app, stub_runner):
    """Runner exits cleanly but leaves no package: the reason is the detail
    text forecast_ops built, exactly."""
    stub_runner(0, {})
    result = _forecast_run()
    assert result['status'] == 'Failed'
    row = _row_for(result)
    assert row['outcome'] == pr.OUTCOME_FAILED
    assert row['stage'] == 'app_side' and row['exit_code'] == 0
    assert row['reason'] == result['detail']
    assert row['reason'].startswith('output verification failed: ')


def test_exit0_registry_failure_reason_is_the_apps_detail(app, stub_runner,
                                                          monkeypatch):
    """Runner exits cleanly, verification passes, the registry insert fails:
    the reason is the detail forecast_ops built from the exception."""
    stub_runner(0, {})
    monkeypatch.setattr(ops, '_verify_run_outputs', lambda d: (True, []))

    def _broken_insert(*_a, **_k):
        raise sqlite3.OperationalError('stage2 registry %s' % uuid.uuid4().hex)
    monkeypatch.setattr(ops, '_insert_version', _broken_insert)

    result = _forecast_run()
    assert result['status'] == 'Failed'
    row = _row_for(result)
    assert row['outcome'] == pr.OUTCOME_FAILED and row['stage'] == 'app_side'
    assert row['reason'] == result['detail']
    assert row['reason'].startswith('OperationalError: stage2 registry ')


def test_a_successful_forecast_is_recorded_with_its_version(
        app, sandbox_dir, sandboxed_rice_table):
    assert os.path.abspath(str(sandboxed_rice_table)) != os.path.abspath(LIVE_RICE)
    result = _forecast_run()
    assert result['status'] == 'Success', result['detail']
    assert _in_sandbox(result['version_dir'], sandbox_dir)
    row = _row_for(result)
    assert row['outcome'] == pr.OUTCOME_SUCCEEDED and row['stage'] is None
    assert row['version_ref'] == str(result['version_id'])
    assert row['exit_code'] == 0
    assert ops.get_version(result['version_id'])['version_label'] == result['label']


def test_a_broken_recorder_never_breaks_a_forecast_run(app, stub_runner,
                                                       monkeypatch):
    """THE GUARD. The recorder raising must leave the run exactly as it would
    have been: finished, its job slot free, its own result intact."""
    def _broken(*_a, **_k):
        raise sqlite3.OperationalError('recorder is broken')
    monkeypatch.setattr(pr, 'record', _broken)
    stub_runner(3, {'readiness_report.json': {'status': 'Insufficient History',
                                              'reason': 'stub', 'checks': []}})
    floor = _max_id(ops.DB_PATH)
    ok, msg = ops.start_backtest(TRACK, 'pytest')
    assert ok, msg
    deadline = time.time() + 30
    while ops.get_status()['running'] and time.time() < deadline:
        time.sleep(0.1)
    status = ops.get_status()
    assert status['running'] is False, 'a broken recorder stranded the job slot'
    assert status['last_result']['status'] == 'Failed'
    assert 'exit code 3' in status['last_result']['detail']
    assert _max_id(ops.DB_PATH) == floor, 'a row was written despite the broken recorder'


# ══════════════════════════════════════════════════════ 3. classifier runs

@pytest.fixture
def box(tmp_path, monkeypatch):
    """Sandboxed models/, versions/, registry database, dataset state, with the
    crop tables COPIED in. Same shape as test_readiness_gate_stage3.box."""
    root = tempfile.mkdtemp(prefix='_pytest_p4s2_', dir=REPO_ROOT)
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
    monkeypatch.setattr(mlops, 'get_status', lambda: {'running': False})
    monkeypatch.setattr(mlops, '_current_dataset_fingerprints',
                        lambda t: {t: 'FP-%s' % t})
    monkeypatch.setattr(mlops, '_clear_prediction_caches', lambda: None)
    monkeypatch.setattr(mlops, 'log_action', lambda *a, **k: None)
    monkeypatch.setattr(mlops.interpreter, 'resolve',
                        lambda: types.SimpleNamespace(path=sys.executable,
                                                      source='t'))

    # Phase 4 Stage 3: no chained forecast may escape a classifier test. The
    # module-level muzzle cannot do this -- the forecast tests here launch a
    # sandboxed stub runner on purpose -- so it belongs to this fixture.
    def _refuse_forecast(*_a, **_k):
        raise AssertionError('a classifier test tried to launch a real '
                             'FORECAST subprocess')

    monkeypatch.setattr(ops, 'subprocess',
                        types.SimpleNamespace(Popen=_refuse_forecast,
                                              STDOUT=_sp.STDOUT,
                                              TimeoutExpired=_sp.TimeoutExpired))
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
    assert not mlops._job['running'], 'the training job never finished'
    return mlops._job['last_result']


def test_classifier_failure_is_recorded_with_the_workers_detail(box, monkeypatch):
    _install_popen(monkeypatch, _popen_returning(1))
    result = _train()
    rows = _rows(box.db)
    assert len(rows) == 1
    row = rows[0]
    assert (row['system'], row['track'], row['task']) == ('classifier', 'mango',
                                                          'train_mango')
    assert row['outcome'] == pr.OUTCOME_FAILED and row['stage'] == 'training'
    assert row['reason'] == result['detail'] and row['exit_code'] == 1
    assert row['run_trigger'] == 'manual'
    assert row['run_dir'] is None, 'a failed run names a discarded folder'
    assert row['log_path'] and os.path.isfile(row['log_path'])
    assert box.conn.execute('SELECT COUNT(*) FROM model_versions').fetchone()[0] == 0


def test_classifier_success_is_recorded_with_its_candidate(box, monkeypatch):
    """Verification and registration are stubbed: this is about the RECORD of a
    successful run, not re-testing the candidate pipeline (Stage 2/3 tests)."""
    _install_popen(monkeypatch, _popen_returning(0))
    monkeypatch.setattr(mlops, '_verify_candidate',
                        lambda track, cand_dir, ts: (True, '', {}))
    label = 'mango_vSTAGE2_%s' % uuid.uuid4().hex[:6]
    monkeypatch.setattr(mlops, '_register_candidate', lambda *a, **k: label)
    # Activation follows registration since approval was removed; stubbed for
    # the same reason (tests/test_auto_activation.py covers it for real).
    monkeypatch.setattr(mlops, '_activate_automatically',
                        lambda *a, **k: (True, 'activated'))
    result = _train()
    assert result['status'] == 'Success', result['detail']
    row = _rows(box.db)[0]
    assert row['outcome'] == pr.OUTCOME_SUCCEEDED and row['stage'] is None
    assert row['version_ref'] == label and row['exit_code'] == 0
    assert row['run_dir'] and os.path.isdir(row['run_dir'])
    assert row['reason'] == result['detail']


def test_classifier_blocked_run_is_recorded_as_blocked(box, monkeypatch):
    _install_popen(monkeypatch, lambda *a, **k: pytest.fail('a blocked run launched'))
    path = ds.DATASETS['mango']['path']
    pd.read_csv(path).head(5).to_csv(path, index=False)
    result = _train()
    assert result['status'] == mlops.STATUS_BLOCKED
    row = _rows(box.db)[0]
    assert row['outcome'] == pr.OUTCOME_BLOCKED and row['stage'] == 'readiness'
    assert row['reason'] == result['detail']
    details = json.loads(row['details_json'])
    assert details['failed_checks'], 'the blocking checks were not recorded'


def test_classifier_worker_crash_is_recorded(box, monkeypatch):
    class _Broken:
        def wait(self, timeout=None):
            raise RuntimeError('worker blew up')
    _install_popen(monkeypatch, lambda *a, **k: _Broken())
    result = _train()
    row = _rows(box.db)[0]
    assert row['outcome'] == pr.OUTCOME_FAILED and row['stage'] == 'crash'
    assert row['reason'] == result['detail'] == 'internal error: worker blew up'


def test_an_upload_triggered_run_is_recorded_as_upload(box, monkeypatch):
    """A dataset import hands its own lock to start_task -- that is the
    upload-triggered path. The lock file is per-test (conftest autouse)."""
    _install_popen(monkeypatch, _popen_returning(1))
    token = pipeline_lock.acquire('import', crop='mango', owner='pytest')
    try:
        _train(lock_token=token)
    finally:
        pipeline_lock.release(token)
    assert _rows(box.db)[0]['run_trigger'] == 'upload'


def test_maintenance_tasks_are_not_recorded(box, monkeypatch):
    """Only TRAINING runs are pipeline runs. EDA writes nothing here: box
    points BASE_DIR at the sandbox, so there is nothing to back up or restore."""
    _install_popen(monkeypatch, _popen_returning(1))
    _train('eda')
    assert _rows(box.db) == []


def test_a_broken_recorder_never_breaks_a_classifier_run(box, monkeypatch):
    """THE GUARD, classifier side."""
    def _broken(*_a, **_k):
        raise sqlite3.OperationalError('recorder is broken')
    monkeypatch.setattr(pr, 'record', _broken)
    _install_popen(monkeypatch, _popen_returning(1))
    result = _train()
    assert result['status'] == 'Failed'
    assert result['detail'].startswith('exit code 1')
    assert _rows(box.db) == []


# ══════════════════════════════════════════════════════ 4. the panel

@pytest.fixture
def panel_db(tmp_path, monkeypatch):
    db = str(tmp_path / 'panel.db')
    sqlite3.connect(db).close()
    monkeypatch.setattr(ops, 'DB_PATH', db)
    return db


def _seed(db, outcome, stage=None, reason='r', track=TRACK, **extra):
    return pr.record(db, system=pr.SYSTEM_FORECAST, track=track, outcome=outcome,
                     stage=stage, reason=reason, run_label='L%s' % outcome,
                     **extra)


def test_panel_says_so_when_no_run_failed(panel_db):
    s = fsec._last_not_produced(TRACK)
    assert s['available'] is True and s['run'] is None


def test_panel_shows_the_latest_not_produced_run_in_plain_language(panel_db):
    _seed(panel_db, pr.OUTCOME_FAILED, 'crash', reason='older failure')
    _seed(panel_db, pr.OUTCOME_NOT_PRODUCED, 'readiness',
          reason='Insufficient History: too short',
          details={'failed_checks': [{'key': 'backtest_feasible',
                                      'label': 'Enough history', 'detail': '36 < 42'}]})
    _seed(panel_db, pr.OUTCOME_FAILED, 'crash', track='forecast_mango')
    s = fsec._last_not_produced(TRACK)
    run = s['run']
    assert run['reason'] == 'Insufficient History: too short'
    assert run['outcome_label'] == 'Not produced' and run['tone'] == 'warning'
    assert 'readiness check' in run['stage_text']
    assert run['failed_checks'][0]['key'] == 'backtest_feasible'
    assert s['later_success'] is None


def test_panel_ignores_successes_and_notes_a_later_success(panel_db):
    _seed(panel_db, pr.OUTCOME_FAILED, 'output_validation', reason='bad output')
    _seed(panel_db, pr.OUTCOME_SUCCEEDED)
    s = fsec._last_not_produced(TRACK)
    assert s['run']['reason'] == 'bad output'
    assert s['run']['tone'] == 'danger'
    assert s['later_success']['run_label'] == 'Lsucceeded'


def test_panel_is_section_8_at_its_stable_anchor(admin_client):
    """Through the real routes, against the session's throw-away database (the
    other sections need its registry tables). The seeded row is the newest for
    its track, so it is the one the panel must show."""
    track = 'forecast_eggplant'
    reason = 'none qualified [%s]' % uuid.uuid4().hex
    pr.record(ops.DB_PATH, system=pr.SYSTEM_FORECAST, track=track,
              outcome=pr.OUTCOME_NOT_PRODUCED, stage='champion', reason=reason)
    data = admin_client.get('/admin/forecast/%s/data' % track).get_json()
    assert data['sections']['last_not_produced']['run']['reason'] == reason
    html = admin_client.get('/admin/forecast?track=%s' % track).get_data(as_text=True)
    assert 'id="fm-last_not_produced"' in html
    assert '8. Latest Run Not Produced' in html
    assert ('last_not_produced', 8) == next(
        (a, n) for a, n, _i, _t in fsec.ORDER if a == fsec.LAST_NOT_PRODUCED_ANCHOR)


def test_the_panel_is_admin_only(staff_client, anon_client):
    assert staff_client.get('/admin/forecast/%s/data' % TRACK).status_code in (302, 403)
    assert anon_client.get('/admin/forecast/%s/data' % TRACK).status_code in (302, 401)


def test_the_classifier_box_blocks_a_forecast_launch(box):
    """The classifier sandbox's forecast muzzle is checked, not trusted."""
    with pytest.raises(AssertionError, match='real FORECAST'):
        ops.subprocess.Popen(['echo', 'hi'])
