"""Clear Predictions — export, verify, then delete one crop's prediction rows.

WHAT THIS IS, AND WHAT IT IS NOT
--------------------------------
It removes every saved row in the ``predictions`` table for one crop, after
writing those rows to a verified file. It is deliberately SEPARATE from dataset
removal: a dataset removal affects Crop Intelligence and training, this affects
only the prediction log and the pages that read it. Someone chooses to clear
predictions; the system never infers it from a dataset being removed.

**EXPORT-ONLY. There is no restore path, and none is planned.** The
reversibility on offer is that the rows are preserved in a hashed, verified
file — not that a button exists to put them back. The confirmation UI states
this in those words, because an administrator who assumes otherwise would be
making an irreversible decision on a false premise.

The database FILE is never deleted, replaced or restored. This is a DELETE of
rows in one table, inside one transaction.

WHY THE AUDIT ROW IS WRITTEN INSIDE THAT TRANSACTION
----------------------------------------------------
``db.log_action`` opens its own connection, commits separately, and swallows
every sqlite3.Error (see app/db.py). Used here it would give exactly the state
worth avoiding — rows gone, no record they existed — and give it silently.
``predictions`` and ``audit_log`` live in the same database file, so the DELETE
and the audit INSERT go in one transaction: either the rows are gone AND the
audit row exists, or neither happened.

That diverges from dataset/model removal, which audit from the route afterwards.
Those can afford it: each leaves a snapshot and a state file recording what
happened. Here the audit row is the only permanent record that the data existed,
so it must not be the thing that goes missing.

The consequence is that a rollback destroys its own audit row, so every
non-happy path — including a rollback — is logged separately through the
unchanged ``log_action``, matching how the rest of the system records failures.
"""
import hashlib
import json
import os
import re
import sqlite3
from datetime import datetime

from app.db import DB_PATH

BASE_DIR = os.path.dirname(os.path.dirname(__file__))

#: Exports live in their own tree, beside backups/datasets/ and
#: backups/database/ but inside neither — a prediction export is not a dataset
#: snapshot and must never be picked up by dataset restore, which scans
#: backups/datasets/<key>/ with a filename pattern of its own.
EXPORT_ROOT = os.path.join(BASE_DIR, 'backups', 'predictions')

#: The audit action string. One string for success and failure, with `status`
#: carrying the difference — the convention every other action here follows.
AUDIT_ACTION = 'Predictions Cleared'

#: Export format version, written into every file so a reader years from now
#: can tell what it is holding.
SCHEMA_VERSION = 1


def _slug(crop):
    """Filesystem-safe stem for a crop name.

    The crop scope comes from the DATA (SELECT DISTINCT crop_type), not from a
    trusted constant, so it could in principle contain anything a prediction was
    once saved with. The slug is used for the path only; the exact original
    string is what gets stored in the export and the audit row.
    """
    s = re.sub(r'[^A-Za-z0-9]+', '_', str(crop or '')).strip('_').lower()
    return s or 'unnamed'


def _sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


def _connect():
    conn = sqlite3.connect(DB_PATH, timeout=15, isolation_level=None)
    conn.row_factory = sqlite3.Row
    return conn


def _columns(conn):
    return [r[1] for r in conn.execute('PRAGMA table_info(predictions)')]


def scopes():
    """Every clearable scope, built from the data.

    Deliberately ``SELECT DISTINCT crop_type`` rather than the CROP_TYPES
    constant in app/routes.py: the table holds a 'Corn' row that the constant
    does not know about, and a scope the UI cannot reach is a scope nobody can
    ever clear. Anything that was saved can be cleared.
    """
    conn = _connect()
    try:
        rows = conn.execute(
            'SELECT crop_type, COUNT(*) AS n, MIN(created_at) AS earliest, '
            'MAX(created_at) AS latest FROM predictions '
            'WHERE crop_type IS NOT NULL '
            'GROUP BY crop_type ORDER BY n DESC, crop_type'
        ).fetchall()
    finally:
        conn.close()
    return [{'crop': r['crop_type'], 'rows': r['n'],
             'earliest': r['earliest'], 'latest': r['latest'],
             'slug': _slug(r['crop_type'])} for r in rows]


def scope(crop):
    """One scope, or None when the crop has no rows."""
    for s in scopes():
        if s['crop'] == crop:
            return s
    return None


def export_path(crop, when=None):
    """A fresh, non-colliding export path.

    ``predictions_<slug>_YYYYMMDD_HHMMSS[_N].json`` under
    backups/predictions/<slug>/ — the same timestamped, collision-suffixed
    grammar datasets.backup() uses, so two clears in the same second never
    overwrite one another.
    """
    slug = _slug(crop)
    stamp = (when or datetime.now()).strftime('%Y%m%d_%H%M%S')
    dest_dir = os.path.join(EXPORT_ROOT, slug)
    dest = os.path.join(dest_dir, 'predictions_%s_%s.json' % (slug, stamp))
    n = 1
    while os.path.exists(dest):
        dest = os.path.join(dest_dir,
                            'predictions_%s_%s_%d.json' % (slug, stamp, n))
        n += 1
    return dest


def _write_export(path, crop, rows, columns, username):
    """Write the export and return (sha256, verified_row_count).

    Raises OSError if it cannot be written, or if reading it back does not
    reproduce the rows just written.
    """
    payload = {
        'schema': SCHEMA_VERSION,
        'kind': 'pestdss.predictions.export',
        'crop_type': crop,
        'row_count': len(rows),
        'earliest_created_at': min((r['created_at'] for r in rows), default=None),
        'latest_created_at': max((r['created_at'] for r in rows), default=None),
        'exported_at': datetime.now().isoformat(timespec='seconds'),
        'exported_by': username or 'system',
        'columns': columns,
        # Every stored column, nulls preserved. JSON rather than CSV precisely
        # for that: 13 of these 26 columns are nullable, and CSV cannot tell
        # NULL from an empty string. This file is the only surviving copy.
        'rows': [{c: r[c] for c in columns} for r in rows],
    }
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)

    # Read it back before anything is deleted: it must parse, and it must hold
    # the rows we think it does. Verifying in the direction where being wrong
    # is unrecoverable, exactly as dataset/model removal do.
    with open(path, 'r', encoding='utf-8') as f:
        back = json.load(f)
    if back.get('row_count') != len(rows) or len(back.get('rows') or []) != len(rows):
        raise OSError('the export does not contain the rows it should '
                      '(%s of %s)' % (len(back.get('rows') or []), len(rows)))
    return _sha256(path), len(back['rows'])


def _details(crop, count, earliest, latest, rel_path, digest, username, at):
    """The audit `details` string.

    Self-contained on purpose: this row is the only permanent record that the
    data existed, so it must answer what was cleared, when, by whom and where
    the copy went WITHOUT the export file being present to consult.
    """
    return ('crop=%s; rows=%d; earliest=%s; latest=%s; export=%s; '
            'sha256=%s; actor=%s; at=%s'
            % (crop, count, earliest, latest, rel_path, digest,
               username or 'system', at))[:900]


def clear(crop, username=None, expected_rows=None):
    """Export, verify, then delete every prediction row for `crop`.

    Returns ``(ok, message, info)``. On failure nothing is deleted and `info`
    carries what the caller needs to log; the caller is responsible for writing
    the Failed audit row through db.log_action (this function only writes the
    SUCCESS audit row, and only inside the delete transaction).
    """
    current = scope(crop)
    if current is None:
        return False, 'No saved predictions for that crop.', {'crop': crop}

    count = current['rows']

    # 1. Guard the race between the confirmation screen and this submit.
    if expected_rows is not None and int(expected_rows) != count:
        return False, ('The number of saved predictions changed while the '
                       'confirmation was open (%s then, %s now). Nothing was '
                       'cleared — reopen the page and check the figures.'
                       % (expected_rows, count)), {'crop': crop,
                                                   'rows': count,
                                                   'expected': expected_rows}

    conn = _connect()
    try:
        columns = _columns(conn)
        rows = conn.execute(
            'SELECT * FROM predictions WHERE crop_type = ? ORDER BY id',
            (crop,)).fetchall()
    except sqlite3.Error as exc:
        conn.close()
        return False, 'Could not read the predictions to export (%s). Nothing '\
                      'was cleared.' % exc, {'crop': crop}

    if len(rows) != count:
        conn.close()
        return False, ('The number of saved predictions changed while reading '
                       'them. Nothing was cleared.'), {'crop': crop}

    # 2 + 3. Export, then verify it parses and holds every row — BEFORE any
    # delete. A failure here leaves the database completely untouched.
    path = export_path(crop)
    try:
        digest, verified = _write_export(path, crop, rows, columns, username)
    except (OSError, TypeError, ValueError) as exc:
        conn.close()
        return False, ('The export could not be written or verified (%s). '
                       'Nothing was cleared.' % exc), {'crop': crop,
                                                       'rows': count,
                                                       'export': path}

    rel_path = os.path.relpath(path, BASE_DIR).replace(os.sep, '/')
    earliest, latest = current['earliest'], current['latest']
    at = datetime.now().isoformat(timespec='seconds')
    details = _details(crop, count, earliest, latest, rel_path, digest,
                       username, at)

    # 5 + 7. One transaction: the rows go and the audit row lands, or neither.
    try:
        conn.execute('PRAGMA busy_timeout = 15000')
        conn.execute('BEGIN IMMEDIATE')
        # Re-check under the write lock — this is the authoritative count.
        locked = conn.execute(
            'SELECT COUNT(*) FROM predictions WHERE crop_type = ?',
            (crop,)).fetchone()[0]
        if locked != count:
            conn.execute('ROLLBACK')
            conn.close()
            return False, ('The saved predictions changed as the clear began '
                           '(%s expected, %s found). Nothing was cleared. The '
                           'export at %s is unused and can be deleted.'
                           % (count, locked, rel_path)), {
                'crop': crop, 'rows': count, 'export': rel_path,
                'sha256': digest}
        conn.execute('DELETE FROM predictions WHERE crop_type = ?', (crop,))
        conn.execute(
            'INSERT INTO audit_log (username, action, target, status, details) '
            'VALUES (?, ?, ?, ?, ?)',
            (username or 'system', AUDIT_ACTION, crop, 'Success', details))
        conn.execute('COMMIT')
    except sqlite3.Error as exc:
        try:
            conn.execute('ROLLBACK')
        except sqlite3.Error:
            pass
        conn.close()
        # The rollback took the in-transaction audit row with it, so the caller
        # MUST log this separately or the attempt leaves no trace at all.
        return False, ('The clear could not be completed (%s). Nothing was '
                       'deleted. The export at %s was written and verified but '
                       'is unused — it can be kept or deleted; no predictions '
                       'were removed.' % (exc, rel_path)), {
            'crop': crop, 'rows': count, 'export': rel_path, 'sha256': digest}
    finally:
        try:
            conn.close()
        except sqlite3.Error:
            pass

    # 6. Cache invalidation AFTER the commit — clearing caches for a
    # transaction that then rolled back would evict live entries for nothing.
    #
    # NOTE: app.cache_invalidation.invalidate_prediction_caches, NOT
    # mlops._clear_prediction_caches — that one clears analytics and model
    # artifact caches despite its name and would do nothing for us here.
    from app import cache_invalidation
    dropped = cache_invalidation.invalidate_prediction_caches(crop=crop)

    return True, ('Cleared %d saved prediction%s for %s. They were exported to '
                  '%s and verified before deletion. This cannot be undone from '
                  'the application — that file is the only copy.'
                  % (count, '' if count == 1 else 's', crop, rel_path)), {
        'crop': crop,
        'rows': count,
        'verified_rows': verified,
        'earliest': earliest,
        'latest': latest,
        'export': rel_path,
        'export_abs': path,
        'sha256': digest,
        'actor': username or 'system',
        'at': at,
        'details': details,
        'caches_dropped': dropped,
    }
