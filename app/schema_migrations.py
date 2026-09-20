"""Schema changes that ``CREATE TABLE IF NOT EXISTS`` cannot express.

WHY THIS MODULE EXISTS
----------------------
``app/__init__.py`` initialises the database with ``CREATE TABLE IF NOT
EXISTS``, which by definition does nothing to a table that already exists. A
column can still be added with the one-line ``ALTER TABLE ... ADD COLUMN``
pattern used there for ``model_versions.dataset_fingerprint``. A CHECK
constraint cannot: SQLite's ``ALTER TABLE`` supports RENAME, ADD COLUMN, RENAME
COLUMN and DROP COLUMN only, and a CHECK constraint is part of the table
definition. Removing one means rebuilding the table.

That rebuild is too large to inline twice, and it has to exist in two places:

  * ``app._init_db`` -- so that a database restored from a pre-migration backup
    self-heals. ``admin.backups_restore`` swaps in an uploaded file and then
    calls ``_init_db()`` exactly so that missing schema is recreated
    (app/admin.py). Without the migration there, restoring any older backup
    silently reinstates the CHECK constraint, and the next per-crop training run
    fails at the INSERT -- after the model files have already been written.
  * ``scripts/migrate_model_versions_track.py`` -- the deliberate, logged runner
    used for the live migration.

Both call the same function here, so the two paths cannot drift.

DESIGN CONSTRAINTS
------------------
* Standard library only. No Flask, no project imports. This module is imported
  during database initialisation and by a standalone script.
* Every rebuild runs in ONE transaction, with verification INSIDE it, before the
  rename. SQLite's DDL is transactional -- CREATE TABLE, INSERT, DROP TABLE and
  ALTER TABLE ... RENAME TO all roll back together -- so a failure at any point,
  including a failed verification, leaves the original table untouched. That is
  the primary safety guarantee; the file-level backup is the secondary one.
* Idempotent. Detecting that the constraint is already gone is a clean no-op, so
  it is safe to run on every application start.
"""
import sqlite3
from datetime import datetime

#: The ordered column contract of ``model_versions`` as the CHECK-removal
#: rebuild knows it -- the nine original columns. REVIEW_COLUMNS (below) are
#: added after it, so the live table is these nine followed by those four;
#: tests/test_forecast_rbac.py pins the full thirteen.
#:
#: Order matters. ``dataset_fingerprint`` is LAST because it was originally appended
#: by ALTER TABLE, and a rebuild must reproduce the same order rather than
#: quietly renumbering the columns underneath every ``SELECT *`` in the codebase.
MODEL_VERSIONS_COLUMNS = (
    'id',
    'created_at',
    'track',
    'version_label',
    'archive_dir',
    'metrics_json',
    'trained_by',
    'active',
    'dataset_fingerprint',
)

#: Columns that may legitimately hold NULL. Checked before and after the copy so
#: a rebuild cannot quietly null something out.
_NULLABLE = ('metrics_json', 'trained_by', 'dataset_fingerprint')

#: Columns that must never be NULL.
_NOT_NULL = ('id', 'created_at', 'track', 'version_label', 'archive_dir',
             'active')


def model_versions_ddl(name='model_versions', if_not_exists=False):
    """CREATE TABLE text for the post-migration ``model_versions``.

    Identical to the original in every column -- same names, same order, same
    types, same NOT NULL, same DEFAULT -- except that ``track`` no longer
    carries ``CHECK (track IN ('rice','crops'))``. Track values are validated in
    Python instead (``app.mlops.valid_track``), matching how
    ``forecast_versions`` has always handled its enums.
    """
    guard = 'IF NOT EXISTS ' if if_not_exists else ''
    return (
        '\n        CREATE TABLE %s%s (\n'
        '            id                  INTEGER PRIMARY KEY AUTOINCREMENT,\n'
        '            created_at          TIMESTAMP DEFAULT CURRENT_TIMESTAMP,\n'
        '            track               TEXT NOT NULL,\n'
        '            version_label       TEXT NOT NULL,\n'
        '            archive_dir         TEXT NOT NULL,\n'
        '            metrics_json        TEXT,\n'
        '            trained_by          TEXT,\n'
        '            active              INTEGER NOT NULL DEFAULT 0,\n'
        '            dataset_fingerprint TEXT\n'
        '        )\n    ' % (guard, name))


def model_versions_ddl_if_not_exists():
    """The same DDL, as a CREATE TABLE IF NOT EXISTS for fresh databases.

    A database created by this statement needs no migration: it is born with
    all nine columns, in the contract order, and without the CHECK constraint.
    """
    return model_versions_ddl(if_not_exists=True)


class MigrationAborted(Exception):
    """A precondition failed. Nothing was written."""


class MigrationVerificationFailed(Exception):
    """Post-copy verification failed inside the transaction, so the whole
    migration was rolled back. The original table is untouched."""


# ── Probes ────────────────────────────────────────────────────────────────────

def model_versions_has_track_check(conn):
    """Does the live ``model_versions`` still carry the CHECK constraint?

    Read from ``sqlite_master.sql``, which holds the table's real definition
    including any column appended later by ALTER TABLE.
    """
    row = conn.execute(
        "SELECT sql FROM sqlite_master "
        "WHERE type = 'table' AND name = 'model_versions'").fetchone()
    if row is None or not row[0]:
        return False
    return 'CHECK' in row[0].upper()


def _table_exists(conn, name):
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (name,)).fetchone() is not None


def _sequence_of(conn, table):
    """The AUTOINCREMENT high-water mark for `table`, or None.

    ``sqlite_sequence`` only exists once some AUTOINCREMENT table has held a
    row, and carries no entry for a table that never has.
    """
    if not _table_exists(conn, 'sqlite_sequence'):
        return None
    row = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = ?",
                       (table,)).fetchone()
    return row[0] if row else None


def _rows(conn, table):
    cols = ', '.join(MODEL_VERSIONS_COLUMNS)
    # Table names are module constants and a generated stamp, never user input.
    return [tuple(r) for r in
            conn.execute('SELECT %s FROM %s ORDER BY id' % (cols, table))]


def _null_counts(conn, table):
    return {c: conn.execute(
        'SELECT COUNT(*) FROM %s WHERE %s IS NULL' % (table, c)).fetchone()[0]
        for c in MODEL_VERSIONS_COLUMNS}


def _active_pairs(conn, table):
    return sorted(tuple(r) for r in conn.execute(
        'SELECT id, track FROM %s WHERE active = 1' % table))


# ── The migration ─────────────────────────────────────────────────────────────

def migrate_model_versions_track(conn, stamp=None, log=None):
    """Rebuild ``model_versions`` without the CHECK constraint on ``track``.

    Returns the name of the archived original table, or None when the database
    was already migrated (a clean no-op).

    The original table is RENAMED aside rather than dropped, so a problem found
    after COMMIT can be undone without restoring the whole database file. It is
    dropped later, under separate approval, once per-crop training has run.

    Raises MigrationAborted if a precondition fails (nothing is written) or
    MigrationVerificationFailed if the copy does not match (rolled back).
    """
    log = log or (lambda _msg: None)

    if not model_versions_has_track_check(conn):
        log('model_versions already has no CHECK on track -- nothing to do.')
        return None

    stamp = stamp or datetime.now().strftime('%Y%m%d_%H%M%S')
    archive = 'model_versions_pre_split_%s' % stamp
    staging = 'model_versions_new_%s' % stamp

    # Flush any implicit transaction the caller left open, then take explicit
    # control. app._init_db hands us a default connection, whose isolation_level
    # would otherwise let Python decide when transactions begin and end.
    conn.commit()
    previous_isolation = conn.isolation_level
    conn.isolation_level = None

    try:
        conn.execute('PRAGMA busy_timeout = 15000')
        conn.execute('BEGIN IMMEDIATE')
        try:
            # ── Pre-flight, inside the write lock so nothing can shift ───────
            for name in (archive, staging):
                if _table_exists(conn, name):
                    raise MigrationAborted(
                        'table %s already exists -- a previous migration may be '
                        'half-finished. Investigate before retrying.' % name)

            # This rebuild copies exactly MODEL_VERSIONS_COLUMNS. It must run
            # before any later column is added (app._init_db's order ensures
            # that); if it ever met a table carrying columns it does not know,
            # the copy would drop their data without a word. Refuse instead.
            unknown = [r[1] for r in conn.execute(
                'PRAGMA table_info(model_versions)')
                if r[1] not in MODEL_VERSIONS_COLUMNS]
            if unknown:
                raise MigrationAborted(
                    'model_versions has columns this rebuild would not copy '
                    '(%s) -- refusing rather than dropping their data.'
                    % ', '.join(unknown))

            extras = conn.execute(
                "SELECT type, name FROM sqlite_master "
                "WHERE tbl_name = 'model_versions' "
                "AND type IN ('index', 'trigger', 'view')").fetchall()
            if extras:
                raise MigrationAborted(
                    'model_versions unexpectedly has %s -- this migration only '
                    'covers a bare table and would silently drop them.'
                    % ', '.join('%s %s' % (t, n) for t, n in extras))

            dupes = conn.execute(
                'SELECT track, COUNT(*) FROM model_versions WHERE active = 1 '
                'GROUP BY track HAVING COUNT(*) > 1').fetchall()
            if dupes:
                raise MigrationAborted(
                    'more than one active version for %s -- the deployed-model '
                    'pointer is already ambiguous and must be resolved by hand '
                    'before migrating.'
                    % ', '.join('%s (%d)' % (t, n) for t, n in dupes))

            fk = conn.execute('PRAGMA foreign_key_check').fetchall()
            if fk:
                raise MigrationAborted(
                    'PRAGMA foreign_key_check reported %d problem(s); refusing '
                    'to migrate a database with existing integrity faults.'
                    % len(fk))

            n_before = conn.execute(
                'SELECT COUNT(*) FROM model_versions').fetchone()[0]
            rows_before = _rows(conn, 'model_versions')
            nulls_before = _null_counts(conn, 'model_versions')
            active_before = _active_pairs(conn, 'model_versions')
            seq_before = _sequence_of(conn, 'model_versions')
            log('pre-flight: %d rows, %d active, sequence=%s'
                % (n_before, len(active_before), seq_before))

            # ── Build and copy ───────────────────────────────────────────────
            conn.execute(model_versions_ddl(staging))
            cols = ', '.join(MODEL_VERSIONS_COLUMNS)
            conn.execute(
                'INSERT INTO %s (%s) SELECT %s FROM model_versions'
                % (staging, cols, cols))

            # ── Verification, still inside the transaction ───────────────────
            _verify(conn, staging, n_before, rows_before, nulls_before,
                    active_before, log)

            # ── Swap ─────────────────────────────────────────────────────────
            conn.execute('ALTER TABLE model_versions RENAME TO %s' % archive)
            conn.execute('ALTER TABLE %s RENAME TO model_versions' % staging)

            # ── Restore the AUTOINCREMENT high-water mark ────────────────────
            # A rename carries the sqlite_sequence row with it, so the new table
            # would otherwise inherit MAX(id) (plus one for the capability
            # probe) rather than the original mark. Equal today -- production
            # never deletes a model_versions row -- but correct by construction
            # rather than by coincidence.
            _restore_sequence(conn, seq_before)

            conn.execute('COMMIT')
        except Exception:
            # Roll back, but never let a failing ROLLBACK replace the exception
            # that explains WHY the migration failed -- that message is what the
            # operator needs. Same shape as model_restore's Phase C handler.
            try:
                conn.execute('ROLLBACK')
            except sqlite3.Error:
                pass
            raise
    finally:
        conn.isolation_level = previous_isolation

    log('migrated; original table kept as %s' % archive)
    return archive


def _verify(conn, staging, n_before, rows_before, nulls_before, active_before,
            log):
    """Every check from the migration plan, run before the rename."""
    n_after = conn.execute('SELECT COUNT(*) FROM %s' % staging).fetchone()[0]
    if n_after != n_before:
        raise MigrationVerificationFailed(
            'row count changed: %d before, %d after' % (n_before, n_after))

    rows_after = _rows(conn, staging)
    if rows_after != rows_before:
        raise MigrationVerificationFailed(
            'copied rows differ from the originals (%d vs %d rows compared '
            'column by column)' % (len(rows_before), len(rows_after)))

    active_after = _active_pairs(conn, staging)
    if active_after != active_before:
        raise MigrationVerificationFailed(
            'the active-version pointer changed: %r before, %r after'
            % (active_before, active_after))

    nulls_after = _null_counts(conn, staging)
    if nulls_after != nulls_before:
        raise MigrationVerificationFailed(
            'NULL counts changed: %r before, %r after'
            % (nulls_before, nulls_after))
    for col in _NOT_NULL:
        if nulls_after[col]:
            raise MigrationVerificationFailed(
                '%s holds %d NULL(s) after the copy' % (col, nulls_after[col]))

    ddl = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?",
        (staging,)).fetchone()
    if ddl is None or 'CHECK' in (ddl[0] or '').upper():
        raise MigrationVerificationFailed(
            'the rebuilt table still carries a CHECK constraint')

    # Capability proof: the whole point of the migration. Inserted and removed
    # inside the transaction, so it is never visible to anything.
    conn.execute(
        'INSERT INTO %s (track, version_label, archive_dir, active) '
        "VALUES ('mango', '__migration_probe__', '__probe__', 0)" % staging)
    conn.execute(
        "DELETE FROM %s WHERE version_label = '__migration_probe__'" % staging)
    left = conn.execute(
        "SELECT COUNT(*) FROM %s WHERE version_label = '__migration_probe__'"
        % staging).fetchone()[0]
    if left:
        raise MigrationVerificationFailed(
            'the capability probe row could not be removed')
    if conn.execute('SELECT COUNT(*) FROM %s' % staging).fetchone()[0] != n_before:
        raise MigrationVerificationFailed(
            'row count changed after the capability probe')

    log('verified: %d rows identical, active pointer unchanged, '
        'per-crop track accepted' % n_before)


def _restore_sequence(conn, seq_before):
    if seq_before is None:
        # The table never held a row, so it should not own a sequence entry —
        # the capability probe must not leave one behind.
        if _table_exists(conn, 'sqlite_sequence'):
            conn.execute(
                "DELETE FROM sqlite_sequence WHERE name = 'model_versions'")
        return
    cur = conn.execute(
        "UPDATE sqlite_sequence SET seq = ? WHERE name = 'model_versions'",
        (seq_before,))
    if cur.rowcount == 0:
        conn.execute(
            "INSERT INTO sqlite_sequence (name, seq) VALUES ('model_versions', ?)",
            (seq_before,))


def rollback_model_versions_track(conn, archive):
    """Undo a committed migration by swapping the archived table back.

    ONLY valid together with reverting the code: ``app._init_db`` detects the
    CHECK constraint and would migrate again on the next start, so the revert
    has to happen first. Returns the name the migrated table was parked under.
    """
    if not _table_exists(conn, archive):
        raise MigrationAborted('no archived table named %s' % archive)

    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    parked = 'model_versions_rolledback_%s' % stamp
    seq_before = _sequence_of(conn, 'model_versions')

    conn.commit()
    previous_isolation = conn.isolation_level
    conn.isolation_level = None
    try:
        conn.execute('PRAGMA busy_timeout = 15000')
        conn.execute('BEGIN IMMEDIATE')
        try:
            conn.execute('ALTER TABLE model_versions RENAME TO %s' % parked)
            conn.execute('ALTER TABLE %s RENAME TO model_versions' % archive)
            _restore_sequence(conn, seq_before)
            conn.execute('COMMIT')
        except Exception:
            try:
                conn.execute('ROLLBACK')
            except sqlite3.Error:
                pass
            raise
    finally:
        conn.isolation_level = previous_isolation
    return parked


# -- Review workflow (Phase 3) ---------------------------------------------------
#
# Plain ADD COLUMN -- no rebuild. Possible without one because the CHECK
# constraint is gone (above), and every column is nullable: NULL marks a row that
# predates the review workflow. Values are validated in Python
# (app.mlops.VERSION_STATUSES), never by the database.

#: Columns added after MODEL_VERSIONS_COLUMNS, in this order.
REVIEW_COLUMNS = (
    ('status',      'TEXT'),        # 'candidate' | 'approved' | 'rejected' | NULL
    ('reviewed_by', 'TEXT'),
    ('reviewed_at', 'TIMESTAMP'),
    ('review_note', 'TEXT'),
)


def add_review_columns(conn):
    """Add any missing review column. Idempotent. Returns the names added."""
    have = {r[1] for r in conn.execute('PRAGMA table_info(model_versions)')}
    added = []
    for name, decl in REVIEW_COLUMNS:
        if name not in have:
            conn.execute('ALTER TABLE model_versions ADD COLUMN %s %s'
                         % (name, decl))
            added.append(name)
    return added


def duplicate_active_tracks(conn):
    """Tracks with more than one active version -- which the unique index
    below forbids, and which must be resolved by hand before it can exist."""
    return [r[0] for r in conn.execute(
        'SELECT track FROM model_versions WHERE active = 1 '
        'GROUP BY track HAVING COUNT(*) > 1')]


def ensure_active_index(conn):
    """Create ux_model_active -- at most one active version per track, enforced
    by the storage engine (the forecast registry's ux_forecast_active, applied
    here). Returns (present, duplicates).

    Never raises for duplicates: CREATE UNIQUE INDEX would fail on them, and a
    failure here runs at application start. The index is skipped instead and
    the duplicates are returned so the caller (and System Health) can report
    them loudly. An existing index is left as it is.
    """
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'index' "
        "AND name = 'ux_model_active'").fetchone()
    if exists:
        return True, []
    dupes = duplicate_active_tracks(conn)
    if dupes:
        return False, dupes
    conn.execute('CREATE UNIQUE INDEX IF NOT EXISTS ux_model_active '
                 'ON model_versions(track) WHERE active = 1')
    return True, []
