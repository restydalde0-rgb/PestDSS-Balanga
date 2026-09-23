"""Background-task interpreter resolution (Change 5).

Train Rice / Train Mango & Eggplant (app/mlops.py) and Forecast Fit & Backtest
(app/forecast_ops.py) launch ``[<python>, '-u', <runner>, ...]``. Both used
``sys.executable``, which under uWSGI -- PythonAnywhere -- is the uwsgi binary.
uwsgi rejected ``-u`` in getopt_long and no Python ran:

    /usr/local/bin/uwsgi: invalid option -- 'u'

INVISIBLE ON A DEV MACHINE, because ``python wsgi.py`` makes sys.executable a
real interpreter. The discriminating tests therefore drive
``src.interpreter.resolve`` with injected probes and ``pathmod=posixpath``,
reproducing the PythonAnywhere host confirmed from its console
(``/usr/local/bin/python3.13``, ``sys.prefix == /usr/local``) on any machine.

Nothing here trains, runs a backtest or starts a subprocess. The two launch
tests replace ``subprocess`` inside the module under test with a recorder, use
the ``eda`` task (no model track, so a recorded failure cannot flip any model's
status), redirect every log and backup, and restore the job state afterwards.
"""
import io
import ntpath
import os
import posixpath
import time
import tokenize
import types

import pytest

from src import interpreter as I

UWSGI = '/usr/local/bin/uwsgi'
PA_BINDIR = '/usr/local/bin'
PA_PYTHON = '/usr/local/bin/python3.13'


def _boom(*_a, **_k):
    raise AssertionError('this probe must not be reached')


def _config(bindir, exe=''):
    return {'BINDIR': bindir, 'EXE': exe}.get


def _pythonanywhere(**overrides):
    """Every probe shaped like the PythonAnywhere uWSGI worker."""
    kw = dict(environ={}, executable=UWSGI, base_executable=UWSGI,
              config_var=_config(PA_BINDIR), version_info=(3, 13),
              exists=lambda p: p == PA_PYTHON, which=lambda _n: None,
              pathmod=posixpath)
    kw.update(overrides)
    return kw


# ── 1. PESTDSS_PYTHON wins, and nothing else is consulted ─────────────────────

def test_env_override_is_returned_without_any_further_probe():
    r = I.resolve(environ={'PESTDSS_PYTHON': '/opt/custom/python3.13'},
                  executable=_boom, base_executable=_boom, config_var=_boom,
                  version_info=_boom, exists=_boom, which=_boom,
                  pathmod=posixpath)
    assert r == I.Resolution('/opt/custom/python3.13', I.SOURCE_ENVIRONMENT)


@pytest.mark.parametrize('blank', ['', '   '])
def test_blank_env_override_falls_through(blank):
    r = I.resolve(**_pythonanywhere(environ={'PESTDSS_PYTHON': blank}))
    assert r.source != I.SOURCE_ENVIRONMENT


# ── 2. sys.executable is trusted only when it names a Python ──────────────────

@pytest.mark.parametrize('exe, pathmod', [
    (r'C:\Users\dev\AppData\Local\Programs\Python\Python314\python.exe', ntpath),
    (r'C:\venv\Scripts\Python.exe', ntpath),
    ('/usr/local/bin/python3.13', posixpath),
    ('/usr/bin/python3', posixpath),
])
def test_python_named_sys_executable_is_used(exe, pathmod):
    r = I.resolve(environ={}, executable=exe, exists=_boom, which=_boom,
                  config_var=_boom, pathmod=pathmod)
    assert r == I.Resolution(exe, I.SOURCE_EXECUTABLE)


# ── 3. The regression itself: a uwsgi-shaped executable is never returned ─────

def test_uwsgi_executable_is_rejected_and_not_returned():
    probed = []

    def exists(p):
        probed.append(p)
        return False

    r = I.resolve(**_pythonanywhere(exists=exists))
    assert r.path != UWSGI
    assert r == I.Resolution(None, I.SOURCE_UNRESOLVED)
    # _base_executable is ALSO the uwsgi binary under embedding; it must be
    # filtered by the same predicate, never probed as a candidate.
    assert UWSGI not in probed


@pytest.mark.parametrize('path', ['/usr/local/bin/uwsgi', '/usr/local/bin/uwsgi.exe',
                                  '/usr/bin/gunicorn', '/usr/sbin/mod_wsgi', '', None])
def test_non_python_paths_fail_the_predicate(path):
    assert not I.is_python_interpreter(path, posixpath)


# ── 4. The full fallback chain ────────────────────────────────────────────────

def test_derived_resolves_the_confirmed_pythonanywhere_interpreter():
    """BINDIR read from the build config, not assumed: /usr/local/bin here,
    NOT /usr/bin -- the host's sys.prefix is /usr/local."""
    assert I.resolve(**_pythonanywhere()) == I.Resolution(PA_PYTHON, I.SOURCE_DERIVED)


def test_derived_follows_bindir_wherever_it_points():
    r = I.resolve(**_pythonanywhere(config_var=_config('/usr/bin'),
                                    exists=lambda p: p == '/usr/bin/python3.13'))
    assert r == I.Resolution('/usr/bin/python3.13', I.SOURCE_DERIVED)
    # ...and the /usr/local/bin spelling is not found when BINDIR says /usr/bin.
    r = I.resolve(**_pythonanywhere(config_var=_config('/usr/bin')))
    assert r.path != PA_PYTHON


def test_derived_candidate_order_is_exact_version_first():
    probed = []

    def exists(p):
        probed.append(p)
        return False

    I.resolve(**_pythonanywhere(exists=exists,
                                base_executable='/opt/base/bin/python3.13'))
    assert probed == ['/usr/local/bin/python3.13', '/usr/local/bin/python3',
                      '/usr/local/bin/python', '/opt/base/bin/python3.13']


def test_derived_on_windows_uses_bindir_and_exe_not_scripts():
    bindir = r'C:\Python314'
    target = ntpath.join(bindir, 'python.exe')
    probed = []

    def exists(p):
        probed.append(p)
        return p == target

    r = I.resolve(environ={}, executable=r'C:\srv\uwsgi.exe', base_executable=None,
                  config_var=_config(bindir, '.exe'), version_info=(3, 14),
                  exists=exists, which=_boom, pathmod=ntpath)
    assert r == I.Resolution(target, I.SOURCE_DERIVED)
    assert all('Scripts' not in p for p in probed)


def test_python_named_base_executable_is_a_derived_candidate():
    base = '/opt/base/bin/python3.13'
    r = I.resolve(**_pythonanywhere(config_var=_config(None), base_executable=base,
                                    exists=lambda p: p == base))
    assert r == I.Resolution(base, I.SOURCE_DERIVED)


def test_path_lookup_is_the_last_resort_python3_before_python():
    asked = []

    def which(name):
        asked.append(name)
        return '/usr/bin/python' if name == 'python' else None

    r = I.resolve(**_pythonanywhere(exists=lambda _p: False, which=which))
    assert r == I.Resolution('/usr/bin/python', I.SOURCE_PATH)
    assert asked == ['python3', 'python']


def test_chain_is_walked_in_order_as_each_branch_is_removed():
    kw = dict(environ={'PESTDSS_PYTHON': '/opt/override/python'},
              executable='/usr/bin/python3', base_executable=None,
              config_var=_config(PA_BINDIR), version_info=(3, 13),
              exists=lambda p: p == PA_PYTHON,
              which=lambda n: '/bin/python3' if n == 'python3' else None,
              pathmod=posixpath)
    steps = [
        ({}, I.SOURCE_ENVIRONMENT),
        ({'environ': {}}, I.SOURCE_EXECUTABLE),
        ({'executable': UWSGI}, I.SOURCE_DERIVED),
        ({'exists': lambda _p: False}, I.SOURCE_PATH),
        ({'which': lambda _n: None}, I.SOURCE_UNRESOLVED),
    ]
    for change, expected in steps:
        kw.update(change)
        r = I.resolve(**kw)
        assert r.source == expected
        assert (r.path is None) == (expected == I.SOURCE_UNRESOLVED)


def test_live_derivation_on_this_host_returns_a_usable_interpreter():
    """Real sysconfig, real filesystem, uwsgi-shaped executable: branch 3 must
    find this machine's own interpreter without any injected configuration."""
    r = I.resolve(environ={}, executable=UWSGI, which=lambda _n: None)
    assert r.source == I.SOURCE_DERIVED
    assert os.path.isfile(r.path)
    assert I.is_python_interpreter(r.path)


def test_live_default_resolution_is_usable():
    r = I.resolve()
    assert r.path is not None and os.path.isfile(r.path)


# ── 5. The System Excellence diagnostic reports the branch ────────────────────

@pytest.mark.parametrize('source, phrase', [
    (I.SOURCE_ENVIRONMENT, 'PESTDSS_PYTHON'),
    (I.SOURCE_EXECUTABLE, 'sys.executable'),
    (I.SOURCE_DERIVED, 'derived'),
    (I.SOURCE_PATH, 'PATH'),
])
def test_diagnostic_names_the_resolving_branch(app, source, phrase):
    from app import system_health
    c = system_health._interpreter_check(I.Resolution(PA_PYTHON, source))
    assert c['name'] == 'Task interpreter'
    assert c['status'] == 'Passed'
    assert c['detail'].startswith('python3.13 · ')
    assert phrase in c['detail']
    assert '/usr/local' not in c['detail']          # basenames only (module contract)


def test_diagnostic_fails_legibly_when_unresolved(app):
    from app import system_health
    c = system_health._interpreter_check(I.Resolution(None, I.SOURCE_UNRESOLVED))
    assert c['status'] == 'Failed'
    assert 'PESTDSS_PYTHON' in c['detail']


def test_diagnostic_is_wired_into_section_4(app):
    from app import system_health
    with app.app_context():
        checks = system_health._s4_diagnostics()['checks']
    found = [c for c in checks if c['name'] == 'Task interpreter']
    assert len(found) == 1 and found[0]['status'] == 'Passed'


# ── Call sites: one shared helper, never sys.executable ───────────────────────

def _code_tokens(module):
    """Names and operators only -- comments and string literals dropped -- so a
    comment that MENTIONS sys.executable cannot satisfy or fail the check."""
    with open(module.__file__, encoding='utf-8') as f:
        src = f.read()
    keep = (tokenize.NAME, tokenize.OP)
    return ' '.join(t.string for t in tokenize.generate_tokens(io.StringIO(src).readline)
                    if t.type in keep)


def test_both_launchers_and_the_diagnostic_share_one_helper_module():
    from app import forecast_ops, mlops, system_health
    assert mlops.interpreter is I
    assert forecast_ops.interpreter is I
    assert system_health.interpreter is I


def test_launcher_code_no_longer_reads_sys_executable():
    from app import forecast_ops, mlops
    for module in (mlops, forecast_ops):
        code = _code_tokens(module)
        assert 'sys . executable' not in code, module.__name__
        assert 'interpreter . resolve ( )' in code, module.__name__
        assert '[ python . path ,' in code, module.__name__


def _recording_subprocess(recorded):
    import subprocess as real

    class FakePopen:
        def __init__(self, args, **_kw):
            recorded.append(list(args))

        def wait(self):
            return 1                                   # a failed, harmless run

    return types.SimpleNamespace(Popen=FakePopen, STDOUT=real.STDOUT)


def _wait(get_status, timeout=30):
    start = time.time()
    while get_status()['running']:
        assert time.time() - start < timeout, 'mocked job did not finish'
        time.sleep(0.05)


@pytest.fixture
def mlops_isolated(app, monkeypatch, tmp_path):
    from app import mlops
    import subprocess as _isp

    from app import forecast_ops as fops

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
                                              STDOUT=_isp.STDOUT,
                                              TimeoutExpired=_isp.TimeoutExpired))
    monkeypatch.setattr(mlops, 'ML_LOG_DIR', str(tmp_path / 'ml_logs'))
    monkeypatch.setattr(mlops, '_backup_outputs', lambda *_a, **_k: None)
    for key in ('last_result', 'running', 'task', 'label'):
        monkeypatch.setitem(mlops._job, key, mlops._job[key])
    return mlops


def test_mlops_launches_the_resolved_interpreter_with_u(mlops_isolated, monkeypatch):
    mlops = mlops_isolated
    recorded = []
    monkeypatch.setattr(mlops, 'subprocess', _recording_subprocess(recorded))
    monkeypatch.setattr(I, 'resolve',
                        lambda: I.Resolution('/sentinel/python3.13', I.SOURCE_DERIVED))
    ok, msg = mlops.start_task('eda', 'pytest')
    assert ok, msg
    _wait(mlops.get_status)
    assert recorded == [['/sentinel/python3.13', '-u', mlops.RUNNER, 'eda']]


def test_forecast_launches_the_resolved_interpreter_with_u(app, monkeypatch):
    from app import forecast_ops as ops
    recorded = []
    monkeypatch.setattr(ops, 'subprocess', _recording_subprocess(recorded))
    monkeypatch.setattr(I, 'resolve',
                        lambda: I.Resolution('/sentinel/python3.13', I.SOURCE_DERIVED))
    monkeypatch.setitem(ops._job, 'last_result', ops._job['last_result'])
    ok, msg = ops.start_backtest('forecast_rice', 'pytest')
    assert ok, msg
    _wait(ops.get_status)
    assert len(recorded) == 1
    assert recorded[0][:3] == ['/sentinel/python3.13', '-u', ops.RUNNER]


# ── Part 3: refused before any state changes ──────────────────────────────────

def test_mlops_refuses_before_claiming_the_job_or_snapshotting(mlops_isolated, monkeypatch):
    mlops = mlops_isolated
    monkeypatch.setattr(I, 'resolve', lambda: I.Resolution(None, I.SOURCE_UNRESOLVED))
    # _snapshot_for_rollback is gone -- a training run no longer writes models/,
    # so there is nothing to snapshot. The equivalent "nothing happened before
    # the interpreter check" guard is now the candidate directory: an
    # unresolvable interpreter must not leave one behind.
    monkeypatch.setattr(mlops, 'new_candidate_label', _boom)
    monkeypatch.setattr(mlops, '_backup_outputs', _boom)
    monkeypatch.setattr(mlops, 'log_action', _boom)
    monkeypatch.setattr(mlops, 'subprocess', types.SimpleNamespace(Popen=_boom))
    before = dict(mlops._job)
    ok, msg = mlops.start_task('train_rice', 'pytest')
    assert (ok, msg) == (False, I.UNRESOLVED_MESSAGE)
    assert 'PESTDSS_PYTHON' in msg
    assert mlops._job == before
    assert not os.path.exists(mlops.ML_LOG_DIR)
    # No assertion on VERSIONS_DIR here: this fixture does not sandbox it, so
    # the only honest check is that the candidate machinery was never reached --
    # which the _boom patch on new_candidate_label above already makes fatal.


def test_forecast_refuses_before_claiming_the_job_or_creating_dirs(app, monkeypatch):
    from app import forecast_ops as ops
    monkeypatch.setattr(I, 'resolve', lambda: I.Resolution(None, I.SOURCE_UNRESOLVED))
    monkeypatch.setattr(ops, 'log_action', _boom)
    monkeypatch.setattr(ops, 'subprocess', types.SimpleNamespace(Popen=_boom))

    def listing():
        return set(os.listdir(ops.VERSIONS_DIR)) if os.path.isdir(ops.VERSIONS_DIR) else set()

    before_job, before_dirs = dict(ops._job), listing()
    ok, msg = ops.start_backtest('forecast_rice', 'pytest')
    assert (ok, msg) == (False, I.UNRESOLVED_MESSAGE)
    assert ops._job == before_job
    assert listing() == before_dirs


def test_the_mlops_fixture_blocks_a_forecast_launch(mlops_isolated, monkeypatch):
    """Phase 4 Stage 3: a chained forecast must not escape this fixture."""
    from app import forecast_ops as fops
    with pytest.raises(AssertionError, match='real FORECAST'):
        fops.subprocess.Popen(['echo', 'hi'])
