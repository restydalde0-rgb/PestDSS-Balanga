"""Security configuration: no hardcoded credential fallbacks, and a restore
that can never strand the system without an administrator.

SAFETY
------
Every test here builds its own SQLite file under a private temp directory (the
`workdir` fixture below) and monkeypatches the module-level DB_PATH constants at
their point of use. Nothing
touches the live predictions.db (conftest already redirects PESTDSS_DB_PATH and
aborts the session if it ever resolves to the live file), and nothing loads,
trains or writes a model or a forecast version.
"""
import os
import pathlib
import shutil
import sqlite3
import tempfile

import pytest

import app as app_pkg
from app import admin as admin_mod


SEED_ENV = 'PESTDSS_ADMIN_PASSWORD'
SECRET_ENV = 'PESTDSS_SECRET_KEY'


@pytest.fixture
def workdir():
    """A private temp directory, created the same way conftest creates its own.

    Deliberately NOT pytest's `tmp_path`: its root under %LOCALAPPDATA%\\Temp is
    not writable on this Windows profile (PermissionError WinError 5), while
    tempfile.mkdtemp() works — which is why conftest.py uses it too.
    """
    path = pathlib.Path(tempfile.mkdtemp(prefix='pestdss_sec_'))
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def _fresh_db(workdir, name='fresh.db'):
    """An empty file path — _init_db() creates the schema from nothing."""
    return str(workdir / name)


def _active_admins(db_path):
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute(
            "SELECT COUNT(*) FROM users WHERE role='admin' AND status='active'"
        ).fetchone()[0]
    finally:
        conn.close()


# ── First-administrator seeding ──────────────────────────────────────────────

def test_fresh_db_without_seed_password_refuses_to_seed(workdir, monkeypatch):
    """The whole point of the change: no password default in the source."""
    db = _fresh_db(workdir)
    monkeypatch.setattr(app_pkg, 'DB_PATH', db)
    monkeypatch.delenv(SEED_ENV, raising=False)

    with pytest.raises(RuntimeError) as exc:
        app_pkg._init_db()

    message = str(exc.value)
    assert SEED_ENV in message, 'the error must name the variable to set'
    assert 'README' in message, 'the error must point somewhere actionable'


def test_seed_error_message_carries_no_password_value(workdir, monkeypatch):
    db = _fresh_db(workdir, 'nopw.db')
    monkeypatch.setattr(app_pkg, 'DB_PATH', db)
    monkeypatch.delenv(SEED_ENV, raising=False)

    with pytest.raises(RuntimeError) as exc:
        app_pkg._init_db()

    # The historical hardcoded default must not have survived anywhere.
    assert 'admin123' not in str(exc.value)


def test_fresh_db_with_seed_password_creates_the_first_admin(workdir, monkeypatch):
    db = _fresh_db(workdir, 'seeded.db')
    monkeypatch.setattr(app_pkg, 'DB_PATH', db)
    monkeypatch.setenv(SEED_ENV, 'unit-test-seed-value')

    app_pkg._init_db()

    conn = sqlite3.connect(db)
    try:
        row = conn.execute(
            "SELECT username, role, status FROM users WHERE role='admin'"
        ).fetchone()
    finally:
        conn.close()
    assert row == (app_pkg.DEFAULT_ADMIN_USERNAME, 'admin', 'active')


def test_existing_admin_boots_without_the_seed_password(workdir, monkeypatch):
    """A normal deployment must not suddenly require an environment variable."""
    db = _fresh_db(workdir, 'existing.db')
    monkeypatch.setattr(app_pkg, 'DB_PATH', db)
    monkeypatch.setenv(SEED_ENV, 'unit-test-seed-value')
    app_pkg._init_db()                      # seeds the first admin
    assert _active_admins(db) == 1

    monkeypatch.delenv(SEED_ENV, raising=False)
    app_pkg._init_db()                      # must be a no-op, not an error
    assert _active_admins(db) == 1


def test_failed_seed_leaves_no_user_rows_behind(workdir, monkeypatch):
    db = _fresh_db(workdir, 'aborted.db')
    monkeypatch.setattr(app_pkg, 'DB_PATH', db)
    monkeypatch.delenv(SEED_ENV, raising=False)

    with pytest.raises(RuntimeError):
        app_pkg._init_db()

    # Either the file has no committed schema at all, or the users table is
    # empty — never a half-seeded database.
    conn = sqlite3.connect(db)
    try:
        has_users = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='users'"
        ).fetchone()
        assert not has_users or conn.execute(
            'SELECT COUNT(*) FROM users').fetchone()[0] == 0
    finally:
        conn.close()


# ── Session secret key ───────────────────────────────────────────────────────

def test_secret_key_comes_from_the_environment_when_set(monkeypatch):
    monkeypatch.setenv(SECRET_ENV, 'unit-test-secret-key-value')
    application = app_pkg.create_app({'TESTING': True})

    assert application.secret_key == 'unit-test-secret-key-value'
    assert application.config['PESTDSS_SECRET_KEY_SOURCE'] == 'environment'


def test_secret_key_is_random_per_process_when_unset(monkeypatch):
    monkeypatch.delenv(SECRET_ENV, raising=False)
    first = app_pkg.create_app({'TESTING': True})
    second = app_pkg.create_app({'TESTING': True})

    assert first.secret_key and second.secret_key
    assert first.secret_key != second.secret_key, 'must not be a fixed default'
    assert len(first.secret_key) >= 32
    assert first.config['PESTDSS_SECRET_KEY_SOURCE'] == 'ephemeral'


def test_no_literal_secret_fallback_remains_in_the_factory(repo_root):
    """Guards against the old default being reintroduced."""
    source = (repo_root / 'app' / '__init__.py').read_text(encoding='utf-8')
    assert 'pest-dss-balanga-bataan-2024' not in source
    assert "os.environ.get('PESTDSS_SECRET_KEY', " not in source
    assert "os.environ.get('PESTDSS_ADMIN_PASSWORD', " not in source


# ── Restore lockout safety ───────────────────────────────────────────────────

def _db_with_admin(workdir, name, active=True):
    path = str(workdir / name)
    conn = sqlite3.connect(path)
    conn.execute('CREATE TABLE predictions (id INTEGER PRIMARY KEY)')
    conn.execute("""CREATE TABLE users (
        id INTEGER PRIMARY KEY, fullname TEXT, username TEXT,
        password_hash TEXT, role TEXT, status TEXT DEFAULT 'active')""")
    conn.execute("INSERT INTO users (fullname, username, password_hash, role, status) "
                 "VALUES ('A', 'admin', 'x', 'admin', ?)",
                 ('active' if active else 'inactive',))
    conn.commit()
    conn.close()
    return path


def _db_without_users(workdir, name):
    """A backup taken before authentication existed."""
    path = str(workdir / name)
    conn = sqlite3.connect(path)
    conn.execute('CREATE TABLE predictions (id INTEGER PRIMARY KEY)')
    conn.commit()
    conn.close()
    return path


def test_active_admin_count_handles_a_pre_auth_backup(workdir):
    assert admin_mod._active_admin_count(_db_with_admin(workdir, 'has.db')) == 1
    assert admin_mod._active_admin_count(
        _db_with_admin(workdir, 'inactive.db', active=False)) == 0
    assert admin_mod._active_admin_count(_db_without_users(workdir, 'old.db')) == 0


def test_restore_allowed_when_the_upload_has_an_active_admin(workdir, monkeypatch):
    monkeypatch.delenv(SEED_ENV, raising=False)
    assert admin_mod._restore_would_lock_out(
        _db_with_admin(workdir, 'ok.db')) is None


def test_restore_refused_when_it_would_leave_zero_admins(workdir, monkeypatch):
    monkeypatch.delenv(SEED_ENV, raising=False)
    reason = admin_mod._restore_would_lock_out(_db_without_users(workdir, 'bad.db'))

    assert reason, 'a database with nobody able to log in must be refused'
    assert SEED_ENV in reason


def test_restore_allowed_without_admins_when_a_seed_password_exists(workdir, monkeypatch):
    """_init_db() can reseed in this case, so the restore is safe."""
    monkeypatch.setenv(SEED_ENV, 'unit-test-seed-value')
    assert admin_mod._restore_would_lock_out(
        _db_without_users(workdir, 'reseedable.db')) is None


def test_rollback_puts_the_pre_restore_snapshot_back(workdir, monkeypatch):
    """Second safety layer: a failure after the swap must not be left in place."""
    live = _db_with_admin(workdir, 'live.db')
    backup_dir = workdir / 'backups'
    backup_dir.mkdir()
    snapshot = _db_with_admin(workdir / 'backups', 'predictions_pre_restore_x.db')

    # Simulate the swap having already happened: the live file now holds a
    # database with no users table at all.
    replacement = _db_without_users(workdir, 'replacement.db')
    with open(replacement, 'rb') as src, open(live, 'wb') as dst:
        dst.write(src.read())
    assert admin_mod._active_admin_count(live) == 0

    monkeypatch.setattr(admin_mod, 'DB_PATH', live)
    monkeypatch.setattr(admin_mod, 'BACKUP_DB_DIR', str(backup_dir))
    # _rollback_restore re-runs _init_db() as a health check; keep that off the
    # real database by pointing it at the same temp file.
    monkeypatch.setattr(app_pkg, 'DB_PATH', live)
    monkeypatch.setenv(SEED_ENV, 'unit-test-seed-value')

    assert admin_mod._rollback_restore(os.path.basename(snapshot)) is True
    assert admin_mod._active_admin_count(live) == 1, 'original admin restored'


def test_rollback_is_a_no_op_when_no_snapshot_was_taken():
    assert admin_mod._rollback_restore(None) is False


def test_restore_route_rejects_a_lockout_upload_without_touching_the_db(
        admin_client, workdir, monkeypatch):
    """End-to-end on the rejection path only — it returns before any swap."""
    import io
    monkeypatch.delenv(SEED_ENV, raising=False)

    admins_before = admin_mod._active_admin_count(admin_mod.DB_PATH)
    assert admins_before >= 1
    # The upload has no `users` table at all, so if it were ever swapped in the
    # count below would drop to zero.
    payload = open(_db_without_users(workdir, 'upload.db'), 'rb').read()

    resp = admin_client.post(
        '/admin/backups/restore',
        data={'file': (io.BytesIO(payload), 'upload.db'),
              'csrf_token': admin_client.csrf,
              'confirmed': 'yes'},          # as the dialog's button sends it
        content_type='multipart/form-data')

    assert resp.status_code == 302
    assert admin_mod._active_admin_count(admin_mod.DB_PATH) == admins_before, \
        'the live database must not have been replaced by the rejected upload'

    # The refusal is audited. (This row is the ONLY write a rejected restore
    # performs, which is why the database is not compared byte-for-byte.)
    conn = sqlite3.connect(admin_mod.DB_PATH)
    try:
        row = conn.execute(
            "SELECT status FROM audit_log WHERE action = 'Database Restore' "
            "ORDER BY id DESC LIMIT 1").fetchone()
    finally:
        conn.close()
    assert row and row[0] == 'Failed'
