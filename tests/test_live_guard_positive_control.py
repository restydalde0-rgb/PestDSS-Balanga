"""Positive control for the live-file guard in tests/conftest.py.

The guard has only ever been seen passing, and a guard that always passes looks
exactly like a guard that works. Phase 4 adds several test paths that write
forecast artifacts, and a forecast run's first act is to create a NEW directory
under models/versions/ -- not to modify an existing file. So this proves, in a
real pytest session, that the guard fails the session when a brand-new
directory appears there.

HOW
Two real pytest subprocesses run tests/fixtures/guard_probe.py under the real
tests/conftest.py:
  * baseline -- the probe writes nothing; the session must PASS, so a failure
    in the second run can only come from the directory;
  * probe -- the probe creates models/versions/<unique name>/run.log and leaves
    it; the session must FAIL, naming that file.

THIS TEST WRITES TO THE LIVE models/versions/ ON PURPOSE -- that is the only way
to show the guard sees it. What keeps that safe:
  * the name is unique per run and checked not to exist first;
  * it is removed in `finally`, whatever the subprocess did or however it ended;
  * this outer session's own guard hashed models/ before this test ran and
    hashes it again after the last one, so if that removal ever failed, THIS
    session fails too, naming the leftover directory.
"""
import os
import pathlib
import shutil
import subprocess
import sys
import uuid

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
PROBE = REPO_ROOT / 'tests' / 'fixtures' / 'guard_probe.py'
VERSIONS = REPO_ROOT / 'models' / 'versions'

#: Mirrors conftest._LIVE_SKIP_PREFIXES. Copied, not imported: importing
#: conftest re-executes it (see tests/test_forecast_test_isolation.py).
_SKIP_PREFIXES = ('_pytest_', '_sandbox_')

_GUARD_MESSAGE = 'THE TEST SUITE MODIFIED LIVE FILES'


def _run_inner(probe_dir=None):
    env = dict(os.environ)
    env.pop('GUARD_PROBE_DIR', None)
    env['GUARD_PROBE_OUTER'] = '1'
    if probe_dir is not None:
        env['GUARD_PROBE_DIR'] = probe_dir
    return subprocess.run(
        [sys.executable, '-m', 'pytest', str(PROBE), '-q',
         '-p', 'no:cacheprovider', '--rootdir', str(REPO_ROOT)],
        cwd=str(REPO_ROOT), env=env, capture_output=True, text=True,
        timeout=600)


def test_guard_fails_the_session_when_a_new_versions_directory_appears():
    name = 'guardprobe_' + uuid.uuid4().hex[:12]
    assert not name.startswith(_SKIP_PREFIXES), 'the guard would skip this name'
    target = VERSIONS / name
    assert not target.exists()

    baseline = _run_inner()
    assert baseline.returncode == 0, (
        'the clean baseline session did not pass, so the probe run below would '
        'prove nothing:\n' + baseline.stdout + baseline.stderr)
    assert _GUARD_MESSAGE not in baseline.stdout

    try:
        probe = _run_inner(name)
        out = probe.stdout + probe.stderr
        assert target.is_dir(), 'the probe never created %s:\n%s' % (target, out)
        assert probe.returncode != 0, (
            'THE GUARD MISSED A NEW DIRECTORY under models/versions/ -- the '
            'session passed:\n' + out)
        assert _GUARD_MESSAGE in out, out
        # The guard prints its lists with %s, i.e. each path as its repr().
        created = os.path.join('models', 'versions', name, 'run.log')
        assert 'created:  [%r]' % created in out, (
            'guard failed but did not name %s as created:\n%s' % (created, out))
    finally:
        shutil.rmtree(target, ignore_errors=True)
    assert not target.exists(), 'could not remove the probe directory %s' % target


def test_guard_hashes_the_live_database():
    """Phase 4 Stage 2 added predictions.db to the guard, when run recording
    started writing database rows.

    WHAT THIS PROVES, AND WHAT IT CANNOT
    It proves the guard's hash map -- the exact function the session fixture
    compares before and after -- contains the live database, keyed as the guard
    reports it, with the file's real digest. It reads the live database; it
    never writes it. The behavioural half (a changed live database fails the
    session) is NOT exercised: the only way to show it would be to modify the
    real predictions.db, which no test may do. It rests on the same
    before/after comparison the directory probe above proves for models/.

    The loaded conftest is taken from sys.modules, not imported: importing it
    re-executes it (see tests/test_forecast_test_isolation.py).
    """
    import hashlib
    cf = sys.modules.get('conftest')
    assert cf is not None and pathlib.Path(cf.__file__).resolve() == (
        REPO_ROOT / 'tests' / 'conftest.py'), 'the live conftest is not loaded'
    live_db = REPO_ROOT / 'predictions.db'
    assert live_db.is_file()
    hashed = cf._hash_live_files()
    assert 'predictions.db' in hashed, 'the guard does not hash the live database'
    assert hashed['predictions.db'] == hashlib.sha256(live_db.read_bytes()).hexdigest()
