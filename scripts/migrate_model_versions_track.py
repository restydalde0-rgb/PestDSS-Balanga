"""
migrate_model_versions_track.py
-------------------------------
Deliberate runner for the one schema change that CREATE TABLE IF NOT EXISTS
cannot express: removing ``CHECK (track IN ('rice','crops'))`` from
``model_versions.track``, so per-crop classifier tracks can be stored.

Contains NO migration logic of its own. It calls
``app.schema_migrations.migrate_model_versions_track`` -- the same function
``app._init_db`` calls -- so the deliberate path and the self-healing path can
never drift.

The difference between the two callers is how a precondition failure is treated.
``_init_db`` reports it and carries on, because the pre-migration state is
exactly what every earlier release ran in and refusing to start would be a worse
outcome. This script exits non-zero: it is run by a human who is watching, and a
silent skip there would be the whole problem.

BEFORE RUNNING THIS, take and download a database backup through
Admin -> Backups -> Create Backup, then Download. That path uses the SQLite
online backup API (a consistent snapshot, safe with the app running) and writes
an audit row. A hand-copied .db file can capture a torn page.

Usage:
  python scripts/migrate_model_versions_track.py --dry-run     # inspect only
  python scripts/migrate_model_versions_track.py               # migrate
  python scripts/migrate_model_versions_track.py --rollback model_versions_pre_split_20260919_...

  --db PATH   operate on a specific database (default: the app's DB_PATH)

The rollback is ONLY valid together with reverting the code: _init_db detects
the CHECK constraint and would migrate again on the next application start, so
revert first, then roll back, then restart.
"""
import argparse
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from app import schema_migrations as sm                          # noqa: E402


def log(msg):
    print('[migrate] %s' % msg, flush=True)


def _db_path(explicit):
    if explicit:
        return explicit
    # Read the same way app.db does, without importing Flask.
    return (os.environ.get('PESTDSS_DB_PATH')
            or os.path.join(ROOT, 'predictions.db'))


def _report(conn):
    """Read-only description of the current state."""
    has_check = sm.model_versions_has_track_check(conn)
    log('CHECK constraint on track: %s' % ('PRESENT' if has_check else 'absent'))
    n = conn.execute('SELECT COUNT(*) FROM model_versions').fetchone()[0]
    log('rows: %d' % n)
    for track, count in conn.execute(
            'SELECT track, COUNT(*) FROM model_versions '
            'GROUP BY track ORDER BY track'):
        log('  track %-10s %d row(s)' % (track, count))
    active = conn.execute(
        'SELECT track, id, version_label FROM model_versions '
        'WHERE active = 1 ORDER BY track').fetchall()
    log('active versions (the deployed-classifier pointer):')
    for track, vid, label in active:
        log('  %-10s id=%-4s %s' % (track, vid, label))
    dupes = conn.execute(
        'SELECT track, COUNT(*) FROM model_versions WHERE active = 1 '
        'GROUP BY track HAVING COUNT(*) > 1').fetchall()
    if dupes:
        log('WARNING: more than one active row for %s'
            % ', '.join(t for t, _ in dupes))
    archives = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' "
        "AND name LIKE 'model_versions_pre_split_%' ORDER BY name")]
    if archives:
        log('archived pre-migration tables: %s' % ', '.join(archives))
    return has_check


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--db', default=None,
                    help='database file (default: the application DB_PATH)')
    ap.add_argument('--dry-run', action='store_true',
                    help='report the current state and exit without writing')
    ap.add_argument('--rollback', metavar='ARCHIVE_TABLE', default=None,
                    help='swap an archived pre-migration table back into place')
    args = ap.parse_args()

    path = _db_path(args.db)
    if not os.path.isfile(path):
        log('ERROR: no database at %s' % path)
        return 2
    log('database: %s' % path)

    conn = sqlite3.connect(path, timeout=15)
    try:
        if args.rollback:
            _report(conn)
            log('rolling back to %s' % args.rollback)
            log('NOTE: this is only correct if the code change has ALREADY been '
                'reverted -- otherwise _init_db will migrate again on the next '
                'application start.')
            parked = sm.rollback_model_versions_track(conn, args.rollback)
            log('done; the migrated table is parked as %s' % parked)
            _report(conn)
            return 0

        has_check = _report(conn)
        if args.dry_run:
            log('dry run -- nothing was written.')
            return 0
        if not has_check:
            log('nothing to do.')
            return 0

        archive = sm.migrate_model_versions_track(conn, log=log)
        log('original table preserved as %s' % archive)
        log('keep it until the first successful per-crop training run, then '
            'drop it under separate approval.')
        _report(conn)
        ok = conn.execute('PRAGMA integrity_check').fetchone()[0]
        log('PRAGMA integrity_check: %s' % ok)
        if ok != 'ok':
            log('ERROR: integrity check failed after migration.')
            return 1
        return 0
    except (sm.MigrationAborted, sm.MigrationVerificationFailed) as exc:
        log('ABORTED: %s' % exc)
        log('Nothing was written. The original table is untouched.')
        return 1
    except sqlite3.Error as exc:
        log('SQLITE ERROR: %s' % exc)
        log('The transaction was rolled back; the original table is untouched.')
        return 1
    finally:
        conn.close()


if __name__ == '__main__':
    sys.exit(main())
