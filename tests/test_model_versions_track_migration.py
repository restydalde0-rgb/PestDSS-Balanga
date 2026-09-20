"""model_versions loses its CHECK constraint without losing a single row.

WHAT THIS CHANGE IS
-------------------
``model_versions.track`` carried ``CHECK (track IN ('rice','crops'))``. SQLite
cannot alter a CHECK constraint in place, so admitting per-crop classifier
tracks means rebuilding the table -- and the ``active = 1`` rows in that table
are the ONLY pointer the running application has to which classifier files are
deployed right now. Getting it wrong does not break a feature; it breaks
predictions.

So the rebuild is verified INSIDE its own transaction, before the rename, and
these tests exist to prove the two properties that matter:

  1. every existing row survives byte-for-byte, and every previously-active row
     is still active, on the same id, for the same track;
  2. a failure at ANY point -- including a deliberately failed verification --
     leaves the original table exactly as it was.

When this file was written the change was capability-only: the schema accepted
'mango' but nothing wrote it. Phase 2 Step 2 then split Mango and Eggplant into
independent tracks, so the capability is now in use --
test_the_application_now_writes_per_crop_tracks() carries the assertion that
used to say the opposite. Everything else here is unchanged and still tests the
migration itself, which must keep working for as long as any database predates
it (app._init_db re-runs it on a restored backup).

SAFETY: every migration in this file runs against a throw-away database built
in tmp_path. The live predictions.db is never opened.
"""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import types

import joblib
import pytest

from app import mlops, model_removal, model_restore
from app import schema_migrations as sm

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

#: The nine columns the CHECK-removal rebuild copies, in order. The migration
#: tests below operate on exactly this shape and must keep doing so.
CONTRACT = ['id', 'created_at', 'track', 'version_label', 'archive_dir',
            'metrics_json', 'trained_by', 'active', 'dataset_fingerprint']

#: The LIVE schema: the nine above, then the four review-workflow columns that
#: app._init_db adds AFTER the migration (schema_migrations.REVIEW_COLUMNS).
#: Duplicated from tests/test_forecast_rbac.py::test_model_versions_table_is_untouched
#: on purpose, so the live contract is asserted from both files.
LIVE_CONTRACT = CONTRACT + ['status', 'reviewed_by', 'reviewed_at', 'review_note']

#: The schema exactly as it was before this change: eight columns with the CHECK
#: constraint, plus the ninth appended by ALTER TABLE, which is how every
#: existing database on disk actually got its shape.
OLD_DDL = """
    CREATE TABLE model_versions (
        id            INTEGER PRIMARY KEY AUTOINCREMENT,
        created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        track         TEXT NOT NULL CHECK (track IN ('rice', 'crops')),
        version_label TEXT NOT NULL,
        archive_dir   TEXT NOT NULL,
        metrics_json  TEXT,
        trained_by    TEXT,
        active        INTEGER NOT NULL DEFAULT 0
    )
"""

#: A realistic spread: both tracks, active and inactive, historical and current,
#: NULLs in every nullable column, and a row whose fingerprint is the two-key
#: crops shape.
SEED_ROWS = [
    # (track, version_label, archive_dir, metrics_json, trained_by, active, fp)
    ('rice',  'rice_v20260101_000000',  'models/versions/rice_v20260101_000000',
     '{}', 'admin', 0, json.dumps({'rice': 'FP-OLD'})),
    ('crops', 'crops_v20260102_000000', 'models/versions/crops_v20260102_000000',
     None, None, 0, None),                       # legacy row, all-NULL optionals
    ('rice',  'rice_v20260305_120000',  'models/versions/rice_v20260305_120000',
     '{"rice": {}}', 'admin', 1, json.dumps({'rice': 'FP-NOW'})),
    ('crops', 'crops_v20260306_130000', 'models/versions/crops_v20260306_130000',
     '{"mango": {}, "eggplant": {}}', 'admin', 1,
     json.dumps({'mango': 'FP-M', 'eggplant': 'FP-E'})),
    ('crops', 'crops_v20260307_140000_preremoval',
     'models/versions/crops_v20260307_140000_preremoval',
     '{}', 'removal snapshot', 0, json.dumps({'mango': 'FP-M', 'eggplant': None})),
]


# ── helpers ───────────────────────────────────────────────────────────────────

def make_old_db(path, rows=SEED_ROWS, delete_ids=()):
    """A database carrying the PRE-migration model_versions schema."""
    conn = sqlite3.connect(path)
    conn.execute(OLD_DDL)
    conn.execute('ALTER TABLE model_versions ADD COLUMN dataset_fingerprint TEXT')
    conn.executemany(
        'INSERT INTO model_versions (track, version_label, archive_dir, '
        'metrics_json, trained_by, active, dataset_fingerprint) '
        'VALUES (?, ?, ?, ?, ?, ?, ?)', rows)
    for rid in delete_ids:
        conn.execute('DELETE FROM model_versions WHERE id = ?', (rid,))
    conn.commit()
    return conn


def snapshot(conn, table='model_versions'):
    """Full ordered content of a table, for exact comparison."""
    cols = ', '.join(CONTRACT)
    return [tuple(r) for r in
            conn.execute('SELECT %s FROM %s ORDER BY id' % (cols, table))]


def columns(conn, table='model_versions'):
    return [r[1] for r in conn.execute('PRAGMA table_info(%s)' % table)]


def ddl(conn, table='model_versions'):
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
        (table,)).fetchone()
    return row[0] if row else None


def ddl_normalised(conn, table='model_versions'):
    """The stored DDL with the table identifier unquoted.

    ALTER TABLE ... RENAME TO rewrites the stored CREATE TABLE text and quotes
    the identifier it substitutes, so a table renamed away and back reads as
    ``CREATE TABLE "model_versions" (...)`` rather than
    ``CREATE TABLE model_versions (...)``. That is a cosmetic difference in
    SQLite's own bookkeeping -- every column, type, constraint and default is
    byte-identical -- but it means the raw text cannot be compared across a
    rename round-trip. Normalising just the identifier keeps the comparison
    strict about everything that actually defines the table.
    """
    text = ddl(conn, table)
    return None if text is None else text.replace('"%s"' % table, table, 1)


def sequence(conn, table='model_versions'):
    row = conn.execute('SELECT seq FROM sqlite_sequence WHERE name = ?',
                       (table,)).fetchone()
    return row[0] if row else None


@pytest.fixture
def old_db(tmp_path):
    """A throw-away pre-migration database. Never the live one."""
    path = str(tmp_path / 'legacy.db')
    conn = make_old_db(path)
    try:
        yield conn, path
    finally:
        conn.close()


# ── 1. the fixture really reproduces the old schema ───────────────────────────

def test_the_fixture_reproduces_the_pre_migration_schema(old_db):
    conn, _ = old_db
    assert 'CHECK' in ddl(conn).upper()
    assert columns(conn) == CONTRACT
    assert sm.model_versions_has_track_check(conn) is True
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO model_versions (track, version_label, "
                     "archive_dir) VALUES ('mango', 'x', 'y')")


# ── 2. every row survives byte-for-byte ───────────────────────────────────────

def test_migration_preserves_every_row_exactly(old_db):
    conn, _ = old_db
    before = snapshot(conn)
    assert len(before) == len(SEED_ROWS)

    sm.migrate_model_versions_track(conn)

    assert snapshot(conn) == before


def test_migration_preserves_nulls_exactly(old_db):
    conn, _ = old_db
    nulls_before = {c: conn.execute(
        'SELECT COUNT(*) FROM model_versions WHERE %s IS NULL' % c).fetchone()[0]
        for c in CONTRACT}
    assert nulls_before['metrics_json'] == 1        # the fixture really has NULLs
    assert nulls_before['trained_by'] == 1
    assert nulls_before['dataset_fingerprint'] == 1

    sm.migrate_model_versions_track(conn)

    nulls_after = {c: conn.execute(
        'SELECT COUNT(*) FROM model_versions WHERE %s IS NULL' % c).fetchone()[0]
        for c in CONTRACT}
    assert nulls_after == nulls_before


# ── 3. ids and the AUTOINCREMENT high-water mark ──────────────────────────────

def test_migration_preserves_ids(old_db):
    conn, _ = old_db
    ids_before = [r[0] for r in conn.execute(
        'SELECT id FROM model_versions ORDER BY id')]
    sm.migrate_model_versions_track(conn)
    assert [r[0] for r in conn.execute(
        'SELECT id FROM model_versions ORDER BY id')] == ids_before


def test_migration_preserves_the_autoincrement_high_water_mark(tmp_path):
    """AUTOINCREMENT promises an id is never reused. A naive rebuild resets the
    mark to MAX(id), which would hand the next row an id that was already
    issued to a deleted one."""
    path = str(tmp_path / 'gappy.db')
    conn = make_old_db(path, delete_ids=(4, 5))
    try:
        assert sequence(conn) == 5                 # mark outlives the rows
        assert conn.execute(
            'SELECT MAX(id) FROM model_versions').fetchone()[0] == 3

        sm.migrate_model_versions_track(conn)

        assert sequence(conn) == 5
        conn.execute("INSERT INTO model_versions (track, version_label, "
                     "archive_dir) VALUES ('rice', 'next', 'd')")
        assert conn.execute(
            'SELECT MAX(id) FROM model_versions').fetchone()[0] == 6
    finally:
        conn.close()


# ── 4. the active pointer — the critical constraint ───────────────────────────

def test_every_previously_active_row_is_still_active(old_db):
    conn, _ = old_db
    active_before = sorted(tuple(r) for r in conn.execute(
        'SELECT id, track, version_label FROM model_versions WHERE active = 1'))
    assert len(active_before) == 2                 # rice and crops both deployed

    sm.migrate_model_versions_track(conn)

    active_after = sorted(tuple(r) for r in conn.execute(
        'SELECT id, track, version_label FROM model_versions WHERE active = 1'))
    assert active_after == active_before


def test_exactly_one_active_row_per_track_after_migration(old_db):
    conn, _ = old_db
    sm.migrate_model_versions_track(conn)
    counts = dict(conn.execute(
        'SELECT track, COUNT(*) FROM model_versions WHERE active = 1 '
        'GROUP BY track'))
    assert counts == {'rice': 1, 'crops': 1}


# ── 5. the capability this whole change exists for ────────────────────────────

def test_the_check_constraint_is_gone(old_db):
    conn, _ = old_db
    sm.migrate_model_versions_track(conn)
    assert 'CHECK' not in ddl(conn).upper()
    assert sm.model_versions_has_track_check(conn) is False


@pytest.mark.parametrize('track', ['mango', 'eggplant'])
def test_a_per_crop_track_can_now_be_stored(old_db, track):
    conn, _ = old_db
    sm.migrate_model_versions_track(conn)
    conn.execute('INSERT INTO model_versions (track, version_label, '
                 'archive_dir, active) VALUES (?, ?, ?, 0)',
                 (track, '%s_v1' % track, 'models/versions/%s_v1' % track))
    conn.commit()
    assert conn.execute('SELECT COUNT(*) FROM model_versions WHERE track = ?',
                        (track,)).fetchone()[0] == 1


def test_the_application_now_writes_per_crop_tracks():
    """The inverse of the assertion this file made when the schema change
    shipped alone.

    Step 1 was capability-only: the schema accepted 'mango' but the allow-list
    was still {'rice', 'crops'}, and this test asserted exactly that. Phase 2
    Step 2 split Mango and Eggplant into independent tracks, so the capability is
    now used. Replaced rather than deleted, so the transition is visible in the
    test history instead of a guard quietly disappearing.
    """
    assert mlops.TRACKS == frozenset({'rice', 'mango', 'eggplant', 'crops'})
    assert mlops.valid_track('mango') is True
    assert mlops.valid_track('eggplant') is True
    # 'crops' remains VALID but LEGACY: model_restore writes it back when an
    # administrator restores a historical crops_v* version, so it must stay
    # acceptable -- while nothing trains it any more.
    assert mlops.valid_track('crops') is True
    assert mlops.LEGACY_TRACKS == frozenset({'crops'})
    assert 'crops' not in {t['train_track'] for t in mlops.TASKS.values()}


# ── 6. legacy crops rows stay readable and restorable ─────────────────────────

def _write_artifact(path, name, label):
    if name.endswith('.json'):
        with open(path, 'w', encoding='utf-8') as f:
            json.dump({'version': label, 'artifact': name}, f)
    elif name.endswith('pest_categories.pkl'):
        joblib.dump(['Anthracnose', 'Fruit Fly'], path)
    else:
        joblib.dump({'artifact': name, 'version': label}, path)


@pytest.fixture
def crops_sandbox(monkeypatch):
    """A throw-away models/ tree with two complete crops archives.

    Created under the repo so os.path.relpath works (Windows cannot take a
    relative path across drives), and removed afterwards.
    """
    root = tempfile.mkdtemp(prefix='_pytest_mvmig_', dir=REPO_ROOT)
    models = os.path.join(root, 'models')
    versions = os.path.join(models, 'versions')
    os.makedirs(versions)
    monkeypatch.setattr(mlops, 'BASE_DIR', root)
    monkeypatch.setattr(mlops, 'MODELS_DIR', models)
    monkeypatch.setattr(mlops, 'VERSIONS_DIR', versions)
    monkeypatch.setattr(mlops, 'get_status', lambda: {'running': False})
    monkeypatch.setattr(
        mlops, '_current_dataset_fingerprints',
        lambda track: ({'rice': 'FP-NOW'} if track == 'rice'
                       else {'mango': 'FP-M', 'eggplant': 'FP-E'}))

    labels = []
    for label in ('crops_vOLD', 'crops_vNEW'):
        d = os.path.join(versions, label)
        os.makedirs(d)
        for name in mlops.TRACK_FILES['crops']:
            _write_artifact(os.path.join(d, name), name, label)
        labels.append(label)
    # crops_vNEW is the deployed package.
    for name in os.listdir(os.path.join(versions, 'crops_vNEW')):
        shutil.copy2(os.path.join(versions, 'crops_vNEW', name),
                     os.path.join(models, name))
    try:
        yield types.SimpleNamespace(root=root, models=models,
                                    versions=versions, labels=labels)
    finally:
        shutil.rmtree(root, ignore_errors=True)


@pytest.fixture
def sandbox_db(tmp_path, crops_sandbox, monkeypatch):
    """A pre-migration database whose crops rows point at the sandbox."""
    path = str(tmp_path / 'restorable.db')
    fp = json.dumps({'mango': 'FP-M', 'eggplant': 'FP-E'})
    rows = [
        ('crops', 'crops_vOLD',
         os.path.relpath(os.path.join(crops_sandbox.versions, 'crops_vOLD'),
                         crops_sandbox.root).replace(os.sep, '/'),
         '{}', 'admin', 0, fp),
        ('crops', 'crops_vNEW',
         os.path.relpath(os.path.join(crops_sandbox.versions, 'crops_vNEW'),
                         crops_sandbox.root).replace(os.sep, '/'),
         '{}', 'admin', 1, fp),
    ]
    conn = make_old_db(path, rows=rows)
    monkeypatch.setattr(mlops, 'DB_PATH', path)
    monkeypatch.setattr(model_restore, 'DB_PATH', path)
    try:
        yield conn, path
    finally:
        conn.close()


def test_legacy_crops_rows_report_the_same_state_after_migration(sandbox_db):
    conn, _ = sandbox_db
    before = {v['version_label']: (v['restorable'], v['dataset_state'])
              for v in mlops.list_versions()}
    assert before['crops_vOLD'] == (True, 'current')

    sm.migrate_model_versions_track(conn)

    after = {v['version_label']: (v['restorable'], v['dataset_state'])
             for v in mlops.list_versions()}
    assert after == before


def test_a_legacy_crops_version_can_still_be_restored(sandbox_db, crops_sandbox):
    """The one that actually matters: after the rebuild, a historical shared
    crops package still deploys."""
    conn, _ = sandbox_db
    sm.migrate_model_versions_track(conn)

    old_id = conn.execute(
        "SELECT id FROM model_versions WHERE version_label = 'crops_vOLD'"
    ).fetchone()[0]

    ok, message = model_restore.restore(old_id, 'pytest')

    assert ok, message
    # The archive's own payload is now the deployed one.
    deployed = joblib.load(os.path.join(crops_sandbox.models,
                                        'mango_pest_rf.pkl'))
    assert deployed['version'] == 'crops_vOLD'
    # ...and the active pointer moved, still exactly one row.
    active = conn.execute(
        'SELECT version_label FROM model_versions WHERE track = ? '
        'AND active = 1', ('crops',)).fetchall()
    assert [r[0] for r in active] == ['crops_vOLD']


# ── 7-8. failure leaves the original table untouched ──────────────────────────

def test_a_failure_mid_migration_leaves_the_original_table_untouched(
        old_db, monkeypatch):
    conn, _ = old_db
    before, ddl_before = snapshot(conn), ddl(conn)

    def _boom(*args, **kwargs):
        raise RuntimeError('simulated failure between copy and rename')

    monkeypatch.setattr(sm, '_verify', _boom)
    with pytest.raises(RuntimeError):
        sm.migrate_model_versions_track(conn)

    assert snapshot(conn) == before
    assert ddl(conn) == ddl_before
    assert 'CHECK' in ddl(conn).upper()
    assert not _tables_like(conn, 'model_versions_pre_split_%')
    assert not _tables_like(conn, 'model_versions_new_%')


def test_verification_failure_rolls_the_whole_migration_back(old_db, monkeypatch):
    """Drive a REAL verification failure through the real code path: make the
    staging table's active pointer read as empty."""
    conn, _ = old_db
    before, ddl_before = snapshot(conn), ddl(conn)
    real = sm._active_pairs

    def _lying(c, table):
        return [] if table != 'model_versions' else real(c, table)

    monkeypatch.setattr(sm, '_active_pairs', _lying)
    with pytest.raises(sm.MigrationVerificationFailed) as exc:
        sm.migrate_model_versions_track(conn)
    assert 'active-version pointer' in str(exc.value)

    assert snapshot(conn) == before
    assert ddl(conn) == ddl_before
    assert not _tables_like(conn, 'model_versions_new_%')


def _tables_like(conn, pattern):
    return [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE ?",
        (pattern,))]


# ── 9. idempotence ────────────────────────────────────────────────────────────

def test_migration_is_idempotent(old_db):
    conn, _ = old_db
    first = sm.migrate_model_versions_track(conn)
    assert first and first.startswith('model_versions_pre_split_')
    after_first = snapshot(conn)

    second = sm.migrate_model_versions_track(conn)

    assert second is None, 'a second run must be a clean no-op'
    assert snapshot(conn) == after_first
    assert len(_tables_like(conn, 'model_versions_pre_split_%')) == 1


# ── 10. the restore-safety path ───────────────────────────────────────────────

def test_init_db_migrates_a_restored_pre_migration_database(tmp_path, monkeypatch):
    """admin.backups_restore swaps in an uploaded database and then calls
    _init_db(). A pre-migration backup must self-heal there, or the constraint
    silently comes back."""
    import app as app_pkg
    path = str(tmp_path / 'restored.db')
    conn = make_old_db(path)
    before = snapshot(conn)
    conn.close()

    monkeypatch.setattr(app_pkg, 'DB_PATH', path)
    app_pkg._init_db()

    conn = sqlite3.connect(path)
    try:
        assert 'CHECK' not in ddl(conn).upper()
        assert snapshot(conn) == before
        # Migrated first (nine columns copied intact, `before` compares them),
        # then widened by the review columns.
        assert columns(conn) == LIVE_CONTRACT
    finally:
        conn.close()


def test_a_fresh_database_is_born_without_the_check(tmp_path, monkeypatch):
    import app as app_pkg
    path = str(tmp_path / 'fresh.db')
    monkeypatch.setattr(app_pkg, 'DB_PATH', path)
    app_pkg._init_db()

    conn = sqlite3.connect(path)
    try:
        assert 'CHECK' not in ddl(conn).upper()
        assert columns(conn) == LIVE_CONTRACT
        assert sm.model_versions_has_track_check(conn) is False
        # A fresh database needs no rebuild, so it keeps no archive table.
        assert not _tables_like(conn, 'model_versions_pre_split_%')
    finally:
        conn.close()


# ── 11. preconditions abort without writing ───────────────────────────────────

def test_duplicate_active_rows_abort_the_migration(tmp_path):
    """Two active rows for one track means the deployed-model pointer is
    already ambiguous. Resolve that by hand before rebuilding the table."""
    path = str(tmp_path / 'ambiguous.db')
    rows = list(SEED_ROWS) + [
        ('crops', 'crops_vDUPLICATE', 'models/versions/crops_vDUPLICATE',
         '{}', 'admin', 1, None)]
    conn = make_old_db(path, rows=rows)
    try:
        before, ddl_before = snapshot(conn), ddl(conn)
        with pytest.raises(sm.MigrationAborted) as exc:
            sm.migrate_model_versions_track(conn)
        assert 'more than one active version' in str(exc.value)
        assert snapshot(conn) == before
        assert ddl(conn) == ddl_before
        assert not _tables_like(conn, 'model_versions_new_%')
    finally:
        conn.close()


def test_an_unexpected_index_aborts_the_migration(old_db):
    """The rebuild only covers a bare table; an index it did not plan for would
    be silently dropped by the rename."""
    conn, _ = old_db
    conn.execute('CREATE INDEX ix_probe ON model_versions(track)')
    conn.commit()
    before = snapshot(conn)
    with pytest.raises(sm.MigrationAborted) as exc:
        sm.migrate_model_versions_track(conn)
    assert 'index ix_probe' in str(exc.value)
    assert snapshot(conn) == before
    assert 'CHECK' in ddl(conn).upper()


# ── 12. the column contract ───────────────────────────────────────────────────

def test_column_contract_is_unchanged_by_the_migration(old_db):
    conn, _ = old_db
    assert columns(conn) == CONTRACT
    sm.migrate_model_versions_track(conn)
    assert columns(conn) == CONTRACT


def test_the_live_schema_matches_the_contract(app):
    """The same assertion tests/test_forecast_rbac.py makes, from this side."""
    from app.db import get_db
    conn = get_db()
    try:
        assert columns(conn) == LIVE_CONTRACT
    finally:
        conn.close()


# ── 13. the rollback is tested, not assumed ───────────────────────────────────

def test_rollback_restores_the_original_table_exactly(old_db):
    conn, _ = old_db
    before = snapshot(conn)
    ddl_before = ddl_normalised(conn)
    seq_before = sequence(conn)
    cols_before = columns(conn)

    archive = sm.migrate_model_versions_track(conn)
    assert 'CHECK' not in ddl(conn).upper()

    parked = sm.rollback_model_versions_track(conn, archive)

    assert snapshot(conn) == before, 'row content must be byte-identical'
    assert ddl_normalised(conn) == ddl_before, 'the original schema must be back'
    assert 'CHECK' in ddl(conn).upper(), 'the CHECK constraint must be back'
    assert columns(conn) == cols_before
    assert sequence(conn) == seq_before
    # The migrated table is kept aside rather than destroyed.
    assert parked in _tables_like(conn, 'model_versions_rolledback_%')


def test_rollback_refuses_an_unknown_archive(old_db):
    conn, _ = old_db
    sm.migrate_model_versions_track(conn)
    with pytest.raises(sm.MigrationAborted):
        sm.rollback_model_versions_track(conn, 'model_versions_pre_split_nope')


# ── the Python guards that replace the CHECK constraint ───────────────────────

#: A value that is not, and will not become, a model track. These guard tests
#: used to use 'mango' as their example of an unknown track; Phase 2 made it a
#: real one, so the example had to become something that can never be valid.
UNKNOWN_TRACK = 'durian'


def test_valid_track_accepts_exactly_the_known_tracks():
    for good in ('rice', 'mango', 'eggplant', 'crops'):
        assert mlops.valid_track(good) is True
    for bad in (UNKNOWN_TRACK, '', 'RICE', 'Mango', None, 7, ['rice']):
        assert mlops.valid_track(bad) is False


def test_archive_version_refuses_an_unknown_track(monkeypatch):
    """The CHECK constraint used to catch this. Now mlops does — and before any
    write, so a bad value leaves the registry untouched.

    _archive_version became _register_candidate (training stages a proposal
    instead of deploying). Both ends of the rename are checked: the label
    generator refuses before a directory could be created, and the registrar
    refuses before a database connection is opened.
    """
    def _boom(*a, **k):
        pytest.fail('_register_candidate opened a database connection for an '
                    'unknown track')

    monkeypatch.setattr(mlops, '_db', _boom)
    with pytest.raises(ValueError, match='unknown'):
        mlops.new_candidate_label(UNKNOWN_TRACK)
    with pytest.raises(ValueError, match='unknown'):
        mlops._register_candidate(UNKNOWN_TRACK, 'x_v1', 'x', 'pytest', {})


def test_removal_snapshot_refuses_an_unknown_track(monkeypatch, tmp_path):
    monkeypatch.setattr(mlops, 'TRACK_FILES', dict(mlops.TRACK_FILES,
                                                   ghost=[]))
    monkeypatch.setattr(mlops, 'COMPANION_FILES', dict(mlops.COMPANION_FILES,
                                                       ghost=[]))
    monkeypatch.setattr(mlops, 'VERSIONS_DIR', str(tmp_path))
    monkeypatch.setattr(mlops, 'TRACKS',
                        frozenset({'rice', 'mango', 'eggplant', 'crops'}))

    def _boom(*a, **k):
        pytest.fail('a database connection was opened for an unknown track')

    monkeypatch.setattr(model_removal.sqlite3, 'connect', _boom)
    with pytest.raises(OSError, match='unknown'):
        model_removal._snapshot('ghost')


def test_restore_refuses_a_row_holding_an_unknown_track(sandbox_db, monkeypatch):
    """With no CHECK constraint, a row could hold a track the registry no longer
    recognises. Phase A must refuse it before touching a single file."""
    conn, _ = sandbox_db
    sm.migrate_model_versions_track(conn)
    conn.execute("UPDATE model_versions SET track = ? "
                 "WHERE version_label = 'crops_vOLD'", (UNKNOWN_TRACK,))
    conn.commit()
    vid = conn.execute("SELECT id FROM model_versions "
                       "WHERE version_label = 'crops_vOLD'").fetchone()[0]

    ok, message = model_restore.restore(vid, 'pytest')

    assert not ok
    assert 'unknown model track' in message.lower()
