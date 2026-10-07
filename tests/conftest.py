"""Shared pytest fixtures for the Pest DSS test suite.

SAFETY CONTRACT
---------------
1. The environment variable PESTDSS_DB_PATH is set to a throw-away file BEFORE
   the application package is imported, so every connection in the process goes
   to a temporary database. app.db reads it once at import time, which is why it
   must be set here at module scope rather than in a fixture.
2. pytest_sessionstart re-checks the resolved path and ABORTS THE WHOLE RUN if
   it ever points at the real predictions.db. No test may create, modify or
   delete a real prediction record, dataset, model artifact or active version.
3. Forecast version directories are redirected into a clearly-named sandbox
   under models/versions/ (same drive — Windows os.path.relpath cannot span
   drives) and removed at session end.
4. Nothing here trains, retrains or overwrites a pest/severity classifier.
5. Every live dataset, dataset-state and model file is hashed before the first
   test and after the last one. If ANY of them changed, the session fails.
   See _live_files_untouched below for why that check is independent of the
   application's own safeguards.
"""
import os
import pathlib
import shutil
import tempfile
import uuid

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
LIVE_DB = REPO_ROOT / 'predictions.db'

# MUST happen before `import app` anywhere in the test session.
_TMP_DIR = pathlib.Path(tempfile.mkdtemp(prefix='pestdss_tests_'))
os.environ['PESTDSS_DB_PATH'] = str(_TMP_DIR / 'test_predictions.db')

# The throw-away database above is empty, so create_app() seeds the first
# administrator — which requires PESTDSS_ADMIN_PASSWORD (app/__init__.py has no
# password default on purpose). The suite supplies its own single-session value
# so it never depends on, or reveals, a real credential. Assigned rather than
# setdefault-ed, exactly like PESTDSS_DB_PATH above: a developer's real password
# must not leak into the test process.
TEST_ADMIN_PASSWORD = 'pytest-admin-' + uuid.uuid4().hex[:16]
os.environ['PESTDSS_ADMIN_PASSWORD'] = TEST_ADMIN_PASSWORD

# Same-drive sandbox for forecast artifacts.
_SANDBOX = REPO_ROOT / 'models' / 'versions' / ('_pytest_' + uuid.uuid4().hex[:8])

import pytest  # noqa: E402


def pytest_sessionstart(session):
    """Hard guard: refuse to run against the live database."""
    from app import db as _db
    resolved = pathlib.Path(_db.DB_PATH).resolve()
    if resolved == LIVE_DB.resolve():
        raise pytest.UsageError(
            'REFUSING TO RUN: the test suite resolved to the live '
            f'predictions.db at {LIVE_DB}. Check PESTDSS_DB_PATH.')
    _SANDBOX.mkdir(parents=True, exist_ok=True)


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(_TMP_DIR, ignore_errors=True)
    shutil.rmtree(_SANDBOX, ignore_errors=True)


@pytest.fixture(scope='session')
def repo_root():
    return REPO_ROOT


@pytest.fixture(scope='session')
def sandbox_dir():
    """Same-drive temp directory for forecast version artifacts."""
    return _SANDBOX


@pytest.fixture(scope='session')
def app():
    from app import create_app
    application = create_app({'TESTING': True})
    return application


@pytest.fixture(scope='session', autouse=True)
def _seed_staff(app):
    """One non-admin account for the RBAC tests."""
    from app.db import get_db
    from werkzeug.security import generate_password_hash
    conn = get_db()
    exists = conn.execute("SELECT 1 FROM users WHERE username = 'staff1'").fetchone()
    if not exists:
        conn.execute("INSERT INTO users (fullname, username, password_hash, role) "
                     "VALUES (?, ?, ?, 'user')",
                     ('Staff One', 'staff1', generate_password_hash('staff123')))
        conn.commit()
    conn.close()


@pytest.fixture(autouse=True)
def _sandbox_versions(app, sandbox_dir, monkeypatch):
    """Point every forecast run at the sandbox, never at models/versions/."""
    from app import forecast_ops as ops
    monkeypatch.setattr(ops, 'VERSIONS_DIR', str(sandbox_dir))
    monkeypatch.setattr(ops, 'LOG_DIR', str(sandbox_dir / 'logs'))
    yield


#: A FROZEN copy of the Rice table the forecast tests were written against:
#: byte-identical to data/processed/features.csv as committed at c508f63
#: (1,797 rows, 132 months, 2014-2024). Git stores it as that same blob.
FORECAST_RICE_FIXTURE = REPO_ROOT / 'tests' / 'fixtures' / 'forecast_rice_features.csv'

#: The real forecast runner, and the variable the test-only wrapper reads.
_REAL_FORECAST_RUNNER = REPO_ROOT / 'scripts' / 'run_forecast_task.py'
_RICE_TABLE_ENV = 'PESTDSS_TEST_RICE_TABLE'

#: A throw-away runner that points the forecast at the sandboxed Rice table and
#: then executes the REAL scripts/run_forecast_task.py unchanged.
_WRAPPER_SOURCE = """\
import os, runpy, sys
REPO = {repo!r}
sys.path[:0] = [REPO, os.path.join(REPO, 'scripts'), os.path.join(REPO, 'src')]
# KeyError on purpose if the variable is missing: this runner must never fall
# back to the live table it exists to keep the tests away from.
table = os.environ[{env!r}]
live = os.path.abspath(os.path.join(REPO, 'data', 'processed', 'features.csv'))
if os.path.abspath(table) == live:
    sys.exit('refusing to run a test forecast against the live Rice table')
for name in ('src.analytics', 'analytics'):
    __import__(name)
    mod = sys.modules[name]
    mod.CROP_TRAINING_CSV['Rice'] = table
    mod.FEATURES_CSV = table
runpy.run_path({runner!r}, run_name='__main__')
"""


@pytest.fixture
def sandboxed_rice_table(tmp_path, monkeypatch):
    """Give a forecast test its own Rice table instead of the live one.

    WHY THIS EXISTS
    The forecast tests sandboxed the forecast's OUTPUT (VERSIONS_DIR, LOG_DIR)
    but read its INPUT -- the live data/processed/features.csv. So their outcome
    depended on production data: a deliberate Rice import that narrowed the
    table from 132 months to 36 left too little history for any forecast method
    to qualify, and 28 of them failed with "exit code 5" while every line of
    code was unchanged. Tests must never depend on production data.

    WHAT IT COVERS, BOTH SIDES OF THE PROCESS BOUNDARY
      * in this process: datasets.DATASETS['rice']['path'] (every fingerprint
        check reads it) and analytics.CROP_TRAINING_CSV['Rice'] on BOTH loaded
        aliases of analytics -- the app imports it as `analytics` and as
        `src.analytics`, and each copy has its own dict and its own caches;
      * in the forecast SUBPROCESS, which computes its paths afresh and cannot
        see a monkeypatch: forecast_ops.RUNNER is pointed at a small wrapper that
        repoints analytics and then runs the real runner, untouched. The runner
        code under test is exactly the production code; only its input moves.

    Test-side only. No production file changes to make this work.

    Opt-in, not autouse: tests that genuinely want to profile the live data are
    unaffected. The three forecast lifecycle files opt in with pytestmark.
    """
    import shutil as _shutil
    from app import cache_invalidation as ci
    from app import datasets as _ds
    from app import forecast_ops as _ops

    table = tmp_path / 'features.csv'
    _shutil.copy2(FORECAST_RICE_FIXTURE, table)

    # Import EVERY alias before patching. Patching only the aliases already
    # loaded left a gap: if `src.analytics` was first imported during the test
    # (forecast_sections imports it lazily), that fresh copy was never patched
    # and read the live table. Both names are importable -- src/ is on sys.path.
    import importlib as _importlib
    for name in ci._ANALYTICS_ALIASES:
        _importlib.import_module(name)
    monkeypatch.setitem(_ds.DATASETS['rice'], 'path', str(table))
    for mod in ci._loaded(ci._ANALYTICS_ALIASES):
        monkeypatch.setitem(mod.CROP_TRAINING_CSV, 'Rice', str(table))
        monkeypatch.setattr(mod, 'FEATURES_CSV', str(table))

    wrapper = tmp_path / 'run_forecast_task_sandboxed.py'
    wrapper.write_text(_WRAPPER_SOURCE.format(
        repo=str(REPO_ROOT), env=_RICE_TABLE_ENV,
        runner=str(_REAL_FORECAST_RUNNER)), encoding='utf-8')
    monkeypatch.setattr(_ops, 'RUNNER', str(wrapper))
    monkeypatch.setenv(_RICE_TABLE_ENV, str(table))

    # Records built from the live table must not survive into this test, and
    # records built from the fixture must not survive out of it.
    ci.clear_analytics_caches()
    try:
        yield table
    finally:
        ci.clear_analytics_caches()


@pytest.fixture(autouse=True)
def _sandbox_pipeline_lock(monkeypatch):
    """Point the cross-process pipeline lock at a per-test file, never the real
    models/_pipeline.lock. Every lock site -- dataset import, record edits,
    dataset and model restore/removal, training -- would otherwise create and
    delete a file in the live models/ tree during the suite. A fresh path per
    test also means one test's leftover lock cannot refuse the next test."""
    from app import pipeline_lock
    path = _TMP_DIR / 'locks' / ('%s.lock' % uuid.uuid4().hex)
    path.parent.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(pipeline_lock, 'LOCK_PATH', str(path))
    yield


@pytest.fixture(autouse=True)
def _sandbox_job_state(monkeypatch):
    """Point both job slots' cross-process mirrors (app/job_state.py) at
    per-test files, never models/_ml_job.json or models/_forecast_job.json.
    Every start/finish writes the mirror; without this the suite would write
    into the live models/ tree (which the live-file guard would then flag),
    and one test's finished run would be read back by the next test as
    another worker's."""
    from app import forecast_ops, mlops
    base = _TMP_DIR / 'job_state' / uuid.uuid4().hex
    base.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(mlops, 'JOB_STATE_PATH', str(base / 'ml_job.json'))
    monkeypatch.setattr(forecast_ops, 'JOB_STATE_PATH',
                        str(base / 'forecast_job.json'))
    yield


@pytest.fixture(autouse=True)
def _no_nasa_downloads(monkeypatch):
    """No test reaches NASA or writes the real weather reference
    (data/raw/weather ds/nasa_power_balanga_daily.csv). An update attempted
    during a test fails like an offline server would; tests that exercise the
    update itself point weather_reference at a temporary file and replace
    fetch_from_nasa with their own fake."""
    from app import weather_reference as wr

    def _offline(*_a, **_k):
        raise wr.WeatherReferenceError('NASA downloads are switched off in tests.')
    monkeypatch.setattr(wr, 'fetch_from_nasa', _offline)
    monkeypatch.setitem(wr._last_try, 'ok', None)
    monkeypatch.setitem(wr._last_try, 'at', 0.0)
    yield


# ── Live-file guard ───────────────────────────────────────────────────────────
#
# WHY THIS EXISTS, AND WHY IT IS SEPARATE FROM EVERYTHING ELSE
#
# Phase 3 Stage 1 shipped a cross-process lock that refuses overlapping writes
# to a dataset or to models/. The tests for it called the real dataset
# functions against the LIVE files and relied on that very lock to stop the
# write. A mutation check then switched the lock off -- which is exactly what a
# mutation check is for -- and ds.delete_row('rice', 0) deleted a row from the
# live Rice dataset, while the four dataset state files were overwritten in the
# same run. The data was recovered from the backup the application itself takes,
# but the lesson is the point: A TEST MUST NEVER RELY ON THE FEATURE IT IS
# TESTING TO PROTECT LIVE DATA.
#
# This guard is that independent check. It knows nothing about locks, sandboxes
# or fixtures: it takes a SHA-256 of every live file before the first test and
# again after the last, and fails the session if a single byte differs. It
# would have caught the Stage 1 incident on the run that caused it, no matter
# which safeguard was disabled.
#
# Scope: the three managed dataset locations (data/processed for the crop
# tables and their state, data/raw for the weather table) and the whole of
# models/, archives included. Directories the suite legitimately creates are
# skipped by name prefix -- conftest's own forecast sandbox and the per-test
# trees every module builds under models/versions/.
#
# Cost: about 1.7s per pass, 3.3s per session, for ~580MB.
#
# The live predictions.db is hashed too (Phase 4 Stage 2, when run recording
# started writing database rows). PESTDSS_DB_PATH and pytest_sessionstart keep
# the suite on a throw-away database; this is the independent check that they
# did. Caveat: a live Flask app writing to the real database WHILE the suite
# runs fails the session too -- a false alarm, but a loud one, by design.

_LIVE_ROOTS = ('data/processed', 'data/raw', 'models')

#: Single live files outside _LIVE_ROOTS.
_LIVE_FILES = ('predictions.db',)

#: Directory-name prefixes the suite owns and may freely create and delete.
_LIVE_SKIP_PREFIXES = ('_pytest_', '_sandbox_')


def _hash_live_files():
    """{path: sha256} for every live file, skipping test-owned directories."""
    import hashlib
    out = {}

    def _digest(path):
        digest = hashlib.sha256()
        with open(path, 'rb') as f:
            for chunk in iter(lambda: f.read(1 << 20), b''):
                digest.update(chunk)
        return digest.hexdigest()

    for name in _LIVE_FILES:
        path = REPO_ROOT / name
        try:
            out[name] = _digest(path)
        except OSError:
            continue                    # absent: reported as created/removed
    for root in _LIVE_ROOTS:
        base = REPO_ROOT / root
        if not base.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames
                           if not d.startswith(_LIVE_SKIP_PREFIXES)]
            for name in filenames:
                path = os.path.join(dirpath, name)
                try:
                    out[os.path.relpath(path, REPO_ROOT)] = _digest(path)
                except OSError:
                    continue            # vanished mid-walk: reported as removed
    return out


@pytest.fixture(scope='session', autouse=True)
def _live_files_untouched():
    """Fail the session if any live dataset, state or model file changed."""
    before = _hash_live_files()
    yield
    after = _hash_live_files()
    changed = sorted(p for p in set(before) & set(after) if before[p] != after[p])
    added = sorted(set(after) - set(before))
    removed = sorted(set(before) - set(after))
    if changed or added or removed:
        raise AssertionError(
            'THE TEST SUITE MODIFIED LIVE FILES. A test wrote outside its '
            'sandbox.\n  modified: %s\n  created:  %s\n  deleted:  %s\n'
            'Recover from backups/ (datasets keep timestamped snapshots) and '
            'sandbox the test before running it again.'
            % (changed or 'none', added or 'none', removed or 'none'))


# ── HTTP clients ──────────────────────────────────────────────────────────────

import re  # noqa: E402

_TOKEN_RE = re.compile(r'name="csrf[_-]token" (?:value|content)="([^"]+)"')


def csrf_token(client, path='/login'):
    """Pull a CSRF token out of any rendered page."""
    html = client.get(path).get_data(as_text=True)
    m = _TOKEN_RE.search(html)
    return m.group(1) if m else None


def _login(client, username, password):
    token = csrf_token(client)
    return client.post('/login', data={'username': username,
                                       'password': password,
                                       'csrf_token': token})


@pytest.fixture
def anon_client(app):
    with app.test_client() as c:
        yield c


@pytest.fixture
def admin_client(app):
    with app.test_client() as c:
        resp = _login(c, 'admin', TEST_ADMIN_PASSWORD)
        assert resp.status_code == 302, 'admin login failed'
        # A page with forms. (This was /admin/forecast, which now redirects
        # to Dataset Management's Forecasts section.)
        c.csrf = csrf_token(c, '/admin/datasets')
        yield c


@pytest.fixture
def staff_client(app):
    with app.test_client() as c:
        resp = _login(c, 'staff1', 'staff123')
        assert resp.status_code == 302, 'staff login failed'
        c.csrf = csrf_token(c, '/')
        yield c


# ── Synthetic series fixtures (never touch the real datasets) ────────────────

@pytest.fixture
def series_good():
    """60 months of seasonal + trend + noise, deterministic."""
    import numpy as np
    import pandas as pd
    rng = np.random.default_rng(1234)
    idx = pd.date_range('2019-01-01', periods=60, freq='MS')
    t = np.arange(60)
    seasonal = 6 + 5 * np.sin(2 * np.pi * (idx.month - 3) / 12)
    values = np.maximum(np.round(seasonal + 0.05 * t + rng.normal(0, 1.2, 60)), 0)
    s = pd.Series(values.astype(float), index=idx)
    s.index.freq = 'MS'
    return s


@pytest.fixture
def series_short():
    """14 months — below the 24-month minimum."""
    import numpy as np
    import pandas as pd
    idx = pd.date_range('2022-01-01', periods=14, freq='MS')
    s = pd.Series(np.arange(1, 15, dtype=float), index=idx)
    s.index.freq = 'MS'
    return s


@pytest.fixture
def series_sparse():
    """36 months but only 8 active — enough length, too little signal."""
    import numpy as np
    import pandas as pd
    idx = pd.date_range('2020-01-01', periods=36, freq='MS')
    vals = np.zeros(36)
    vals[[2, 7, 11, 14, 19, 23, 28, 33]] = [3, 5, 2, 4, 6, 3, 2, 5]
    s = pd.Series(vals, index=idx)
    s.index.freq = 'MS'
    return s
