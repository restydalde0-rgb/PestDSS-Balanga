"""Dataset snapshot listing and restore — the read/write pair behind the
"Restore from backup" control on Dataset Management.

WHAT A SNAPSHOT IS
------------------
``datasets.backup(key)`` copies the live CSV to
``backups/datasets/<key>/<stem>_YYYYMMDD_HHMMSS[_N].csv`` before every mutation
(add / edit / delete a record, import, and a pipeline task that rebuilds a
managed dataset). This module only READS that folder and copies a chosen file
back over the live dataset. It creates no new backup format and no new file
handling: ``datasets.backup()`` and ``datasets._restore_active()`` do the work.

``backup()`` returns **None** when the live file is absent — there is nothing to
copy, which is the ordinary state of a removed dataset rather than an error. Both
functions here already check the file before calling it, so None can only arrive
through a race; each treats it as "no snapshot exists" and never puts it in a
path or in a message.

THREE THINGS THAT ARE EASY TO GET WRONG HERE
--------------------------------------------
1. **mtime is not the snapshot time.** ``backup()`` uses ``shutil.copy2``, which
   preserves the SOURCE file's modification time, so a snapshot's mtime is when
   the dataset was last edited — not when the copy was taken. Ordering by mtime
   genuinely disagrees with ordering by creation. The timestamp encoded in the
   FILENAME is the only authoritative snapshot time, so that is what is parsed,
   sorted and displayed.

2. **The folder holds more than snapshots.** ``_save_rejected()`` writes
   ``rejected_<stamp>.csv`` (a rejected-ROWS report with a different column
   structure) into the same directory, and ``_backup_rice_artifacts()`` writes a
   ``_artifacts_rollback/`` subdirectory of .pkl files. Restoring either would
   corrupt the dataset, so the filename pattern is matched strictly and anything
   that does not parse is ignored rather than guessed at.

3. **A restore is a mutation like any other.** It rewrites the live CSV, so it
   takes its own backup first (restoring is itself undoable), verifies the copy
   by SHA-256, and invalidates the runtime caches through
   ``datasets._invalidate_caches()`` exactly as add/edit/delete/import do.

WHAT THIS MODULE DELIBERATELY DOES NOT DO
-----------------------------------------
It computes no dataset status. After a restore the file bytes differ, and
``datasets.dataset_status()`` re-hashes the file on every call
(``fingerprint()`` -> ``mlops.dataset_matches_model()``), so the card badge
flips from "Current" to "Ready to Retrain" on the next render with no new logic
here. The one exception is the weather dataset: ``datasets.TRACK_OF`` has no
weather entry, so ``dataset_matches_model('weather')`` returns None and its
badge does NOT change. ``status_follows_restore(key)`` reports that honestly so
the UI never promises a badge change it cannot deliver.
"""
import json
import os
import re
from datetime import datetime

from app import datasets as ds
from app.model_restore import _sha256

#: Shown per card before the "Show all" toggle.
DEFAULT_VISIBLE = 10


def _stem_ext(key):
    """The live filename's stem and extension — what backup() names copies by."""
    return os.path.splitext(os.path.basename(ds.DATASETS[key]['path']))


def _pattern(key):
    """Strict snapshot-filename matcher for one dataset.

    ``<stem>_YYYYMMDD_HHMMSS[_N]<ext>`` — the exact shape backup() produces,
    including the ``_N`` suffix it appends when several mutations land in the
    same second. Anything else (rejected_*.csv, a stray file, a directory) does
    not match and is skipped.
    """
    stem, ext = _stem_ext(key)
    return re.compile(r'^' + re.escape(stem) + r'_(\d{8})_(\d{6})(?:_(\d+))?'
                      + re.escape(ext) + r'$')


def snapshot_dir(key):
    return os.path.join(ds.BACKUP_ROOT, key)


def snapshot_path(key, filename):
    """Contained absolute path to one snapshot, or None.

    Path-traversal safe in the same way as ``datasets.rejected_path()``:
    basename-only, then an explicit dirname containment check. The filename must
    also match the snapshot pattern, so this can never resolve to a
    rejected-rows CSV or anything else living in the folder.
    """
    if not filename:
        return None
    name = os.path.basename(str(filename))
    if not _pattern(key).match(name):
        return None
    dest_dir = snapshot_dir(key)
    full = os.path.join(dest_dir, name)
    if (os.path.dirname(os.path.abspath(full)) != os.path.abspath(dest_dir)
            or not os.path.isfile(full)):
        return None
    return full


def _parse(key, name):
    """(sort_key, display_dict) for a snapshot filename, or None if it does not
    parse. The sort key is the filename stamp plus the collision counter, so the
    three snapshots sharing 20260717_020133 order 1 < 2 < 3 rather than
    lexically."""
    m = _pattern(key).match(name)
    if not m:
        return None
    ymd, hms, n = m.group(1), m.group(2), m.group(3)
    try:
        taken = datetime.strptime(ymd + hms, '%Y%m%d%H%M%S')
    except ValueError:                                      # impossible date
        return None
    return (ymd + hms, int(n or 0)), taken, (int(n) if n else None)


def list_snapshots(key):
    """Snapshots for ONE dataset, newest first.

    Returns the per-dataset shape used by
    ``forecast_active.comparison_summary()``: a dict that always carries `key`
    and `available`, reporting emptiness as a fact rather than raising or
    returning None. Mango and Eggplant have no backup directory at all, which is
    the ordinary case, not an error.
    """
    if key not in ds.DATASETS:
        return {'key': key, 'available': False, 'snapshots': [], 'count': 0,
                'state': 'Unknown dataset',
                'reason': 'No managed dataset has that name.'}

    label = ds.DATASETS[key]['label']
    base = {'key': key, 'label': label,
            'status_follows_restore': status_follows_restore(key),
            'default_visible': DEFAULT_VISIBLE}
    d = snapshot_dir(key)
    if not os.path.isdir(d):
        return dict(base, available=False, snapshots=[], count=0,
                    state='No backups yet',
                    reason=('No snapshot has been taken for this dataset yet. '
                            'One is saved automatically the first time it is '
                            'imported or edited.'))

    live = ds.DATASETS[key]['path']
    live_fp = live_size = None
    if os.path.isfile(live):
        try:
            live_size = os.path.getsize(live)
            live_fp = _sha256(live)
        except OSError:
            live_fp = live_size = None

    rows = []
    for name in os.listdir(d):
        full = os.path.join(d, name)
        if not os.path.isfile(full):
            continue                                   # _artifacts_rollback/
        parsed = _parse(key, name)
        if parsed is None:
            continue                                   # rejected_*.csv, strays
        sort_key, taken, seq = parsed
        try:
            size = os.path.getsize(full)
        except OSError:
            continue
        rows.append({
            'filename': name,
            'sort_key': sort_key,
            'taken_at': taken.strftime('%b %d, %Y %I:%M:%S %p'),
            'taken_iso': taken.strftime('%Y-%m-%d %H:%M:%S'),
            # Several mutations can land in the same second; the counter and the
            # size are what make those rows tellable apart in the list and in
            # the confirm dialog.
            'sequence': seq,
            'size_bytes': size,
            'size_kb': round(size / 1024, 1),
            'is_live_copy': False,
        })

    rows.sort(key=lambda r: r['sort_key'], reverse=True)
    for r in rows:
        r.pop('sort_key')
        # Size is a stat and settles most candidates for free: a different size
        # cannot be the same bytes, so only same-size files are worth hashing.
        if live_fp is not None and r['size_bytes'] == live_size:
            try:
                r['is_live_copy'] = _sha256(os.path.join(d, r['filename'])) == live_fp
            except OSError:
                r['is_live_copy'] = False

    if not rows:
        return dict(base, available=False, snapshots=[], count=0,
                    state='No backups yet',
                    reason=('This dataset has a backup folder but no usable '
                            'snapshot in it.'))
    return dict(base, available=True, snapshots=rows, count=len(rows),
                state=f'{len(rows)} snapshot' + ('s' if len(rows) != 1 else ''),
                reason=None)


def all_snapshots():
    """Snapshot listing for every managed dataset, keyed by dataset key.

    Never raises and never omits a dataset: one unreadable folder reports itself
    as unavailable while the others still list, mirroring
    ``comparison_summary()``.
    """
    out = {}
    for key in ds.DATASETS:
        try:
            out[key] = list_snapshots(key)
        except Exception as exc:                            # noqa: BLE001
            out[key] = {'key': key, 'label': ds.DATASETS[key]['label'],
                        'available': False, 'snapshots': [], 'count': 0,
                        'state': 'Unavailable',
                        'reason': f'Could not read the backup folder ({exc}).',
                        'status_follows_restore': status_follows_restore(key),
                        'default_visible': DEFAULT_VISIBLE}
    return out


def status_follows_restore(key):
    """Will the card's status badge react to a restore of this dataset?

    True for the model-backed datasets, whose status is a fingerprint comparison
    against the model's training data. False for weather: ``datasets.TRACK_OF``
    has no weather entry, so ``mlops.dataset_matches_model('weather')`` returns
    None and ``dataset_status()`` falls back to the recorded edit state. The UI
    reads this so it never claims a badge will change when it will not.
    """
    return ds.TRACK_OF.get(key) is not None


def _restore_unlocked(key, filename):
    """Restore one snapshot over the live dataset file. Returns (ok, message).

    Order matters and mirrors the existing mutating functions:
      1. resolve the requested snapshot path safely (rejects traversal, and
         anything that is not a real snapshot),
      2. back up the CURRENT file first, so the restore is itself undoable,
      3. copy the snapshot in via ``datasets._restore_active()``,
      4. verify the live file now matches the snapshot byte-for-byte (SHA-256,
         the same check ``model_restore`` makes after deploying an artifact),
      5. invalidate the runtime caches.

    Step 4 failing rolls the pre-restore backup straight back, so a half-copied
    file is never left in place. No model, no database row and no prepared
    output is touched.
    """
    if key not in ds.DATASETS:
        return False, 'Unknown dataset.'

    src = snapshot_path(key, filename)
    if src is None:
        return False, ('That backup could not be found. It may have been '
                       'removed since the page was loaded.')

    live = ds.DATASETS[key]['path']

    # 2. The current file becomes a snapshot of its own BEFORE anything is
    #    overwritten -- this is what makes a restore undoable.
    #
    #    When the dataset was REMOVED there is no current file to snapshot, and
    #    nothing would be lost by overwriting nothing. Restoring must still work
    #    in that state: it is the documented way back from a removal, and the
    #    removal already took its own snapshot. `safety` stays None so the
    #    message does not promise an undo that was never created.
    safety = None
    if os.path.isfile(live):
        try:
            safety = ds.backup(key)
        except OSError as exc:
            return False, (f'Could not back up the current dataset ({exc}). '
                           f'Nothing was changed.')

    name = os.path.basename(src)
    try:
        os.makedirs(os.path.dirname(live), exist_ok=True)
        ds._restore_active(key, name)
        # 4. Integrity: the live file must now be byte-identical to the snapshot.
        if _sha256(live) != _sha256(src):
            raise OSError('the restored file does not match the backup')
    except OSError as exc:
        if safety:
            try:
                ds._restore_active(key, safety)              # put it back
            except OSError:
                pass
            return False, (f'Restore failed ({exc}). The dataset in use was put '
                           f'back from {safety}.')
        # Nothing was in place to put back; leave no half-written file behind.
        try:
            if os.path.isfile(live):
                os.remove(live)
        except OSError:
            pass
        return False, f'Restore failed ({exc}). The dataset is still absent.'

    _clear_removed(key)
    ds._invalidate_caches()
    if safety:
        return True, (f'Restored {name}. The previous dataset was saved as '
                      f'{safety}, so this can be undone.')
    return True, (f'Restored {name}. The dataset is in use again.')


# ── Removal ───────────────────────────────────────────────────────────────────

def _clear_removed(key):
    """Drop the removal record once a file is present again.

    ``get_meta`` and ``dataset_status`` both re-check the file on disk, so a
    stale record cannot make a present dataset read as removed. Clearing it
    keeps the state file honest rather than relying on that guard.
    """
    state = ds.read_state(key)
    if not (state.get('removed_at') or state.get('removed_snapshot')):
        return
    state.pop('removed_at', None)
    state.pop('removed_snapshot', None)
    try:
        os.makedirs(ds.STATE_DIR, exist_ok=True)
        with open(ds._state_path(key), 'w', encoding='utf-8') as f:
            json.dump(state, f, indent=2)
    except OSError:
        pass                    # cosmetic only -- the on-disk check still rules


def _mark_removed(key, snapshot):
    """Record that this dataset was removed deliberately, and which snapshot
    holds its contents. This is what separates 'Removed' from the
    'Validation Failed' a corrupt or externally-deleted file produces."""
    state = ds.read_state(key)
    state['removed_at'] = datetime.now().strftime('%b %d, %Y %I:%M %p')
    state['removed_snapshot'] = snapshot
    os.makedirs(ds.STATE_DIR, exist_ok=True)
    with open(ds._state_path(key), 'w', encoding='utf-8') as f:
        json.dump(state, f, indent=2)


def _remove_unlocked(key):
    """Delete the live dataset file, snapshotting it first. Returns
    (ok, message, snapshot_name).

    A removal is a restore in reverse and uses the same machinery: the current
    file is snapshotted with ``datasets.backup()`` -- the identical call the
    four existing mutators make -- so the dataset is recoverable through the
    Restore control that already exists. Mango and Eggplant have no snapshots
    today, so removal creates their first one; there is deliberately no path
    that deletes a dataset without leaving a copy behind.

    Only the CSV is deleted. No model, no prepared output, no database row and
    no other dataset is touched.
    """
    if key not in ds.DATASETS:
        return False, 'Unknown dataset.', None

    live = ds.DATASETS[key]['path']
    if not os.path.isfile(live):
        return False, 'That dataset file is already absent.', None

    try:
        snapshot = ds.backup(key)
    except OSError as exc:
        return False, (f'Could not snapshot the dataset before removing it '
                       f'({exc}). Nothing was changed.'), None
    if snapshot is None:
        # backup() reports an absent file as None rather than raising. The check
        # above found the file, so reaching here means it went away in between.
        # There is nothing left to remove and -- more importantly -- nothing was
        # snapshotted, so this must not proceed to record a removal that has no
        # recoverable copy behind it.
        return False, ('The dataset file disappeared before it could be '
                       'snapshotted. Nothing was removed.'), None

    # Verify the snapshot really holds the bytes BEFORE deleting the original --
    # the same integrity check restore makes, applied in the direction where
    # getting it wrong is unrecoverable.
    saved = os.path.join(snapshot_dir(key), snapshot)
    try:
        if _sha256(saved) != _sha256(live):
            raise OSError('the snapshot does not match the dataset')
    except OSError as exc:
        return False, (f'The safety snapshot could not be verified ({exc}). '
                       f'The dataset was NOT removed.'), None

    try:
        os.remove(live)
    except OSError as exc:
        return False, f'Could not remove the dataset file ({exc}).', None

    _mark_removed(key, snapshot)
    ds._invalidate_caches()
    return True, (f'{ds.DATASETS[key]["label"]} was removed. A snapshot was '
                  f'saved as {snapshot}, so it can be restored.'), snapshot


# -- Cross-process locking ------------------------------------------------------
#
# Restoring or removing a crop training CSV is a write to a model's training
# data, so it takes app.pipeline_lock like every other such write (see
# app.datasets). Weather stays unlocked. The bodies above are unchanged.

def _busy_result(exc, arity):
    return (False, str(exc)) if arity == 2 else (False, str(exc), None)


def restore(key, filename):
    """Restore one snapshot over the live dataset -- see _restore_unlocked.
    Returns (ok, message)."""
    from app import pipeline_lock
    if key not in pipeline_lock.LOCKED_DATASETS:
        return _restore_unlocked(key, filename)
    try:
        with pipeline_lock.held('dataset_restore', crop=key):
            return _restore_unlocked(key, filename)
    except pipeline_lock.PipelineBusy as exc:
        return _busy_result(exc, 2)


def remove(key):
    """Remove the live dataset file after snapshotting it -- see
    _remove_unlocked. Returns (ok, message, snapshot_name)."""
    from app import pipeline_lock
    if key not in pipeline_lock.LOCKED_DATASETS:
        return _remove_unlocked(key)
    try:
        with pipeline_lock.held('dataset_remove', crop=key):
            return _remove_unlocked(key)
    except pipeline_lock.PipelineBusy as exc:
        return _busy_result(exc, 3)
