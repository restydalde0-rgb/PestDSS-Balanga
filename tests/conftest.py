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

_LIVE_ROOTS = ('data/processed', 'data/raw', 'models')

#: Directory-name prefixes the suite owns and may freely create and delete.
_LIVE_SKIP_PREFIXES = ('_pytest_', '_sandbox_')


def _hash_live_files():
    """{path: sha256} for every live file, skipping test-owned directories."""
    import hashlib
    out = {}
    for root in _LIVE_ROOTS:
        base = REPO_ROOT / root
        if not base.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames
                           if not d.startswith(_LIVE_SKIP_PREFIXES)]
            for name in filenames:
                path = os.path.join(dirpath, name)
                digest = hashlib.sha256()
                try:
                    with open(path, 'rb') as f:
                        for chunk in iter(lambda: f.read(1 << 20), b''):
                            digest.update(chunk)
                except OSError:
                    continue            # vanished mid-walk: reported as removed
                out[os.path.relpath(path, REPO_ROOT)] = digest.hexdigest()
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
        c.csrf = csrf_token(c, '/admin/forecast')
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
