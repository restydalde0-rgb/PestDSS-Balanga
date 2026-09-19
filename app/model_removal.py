"""Classifier removal — the write half of the "Remove model" control on ML
Management, and the artifact-presence probe the rest of the app reads.

WHY THIS MODULE EXISTS
----------------------
Dataset Management can already remove a managed dataset, snapshot-first and
reversibly (``app/dataset_restore.py``). The model side had the opposite shape:
a track's artifacts could only be replaced by training over them, and nothing
in the application could state that they were absent. ``mlops.model_status``
reported **Active** with every pickle on the track deleted, because it derived
its answer from job state and dataset fingerprints and never looked at the
artifacts themselves.

This module supplies the two things that were missing:

  1. ``artifacts_state`` / ``track_state`` — does this track's deployable set
     actually exist right now, and if not, was it removed deliberately?
  2. ``remove`` — take a complete snapshot, verify it, delete the set as a unit,
     clear the track's active pointer, and record the removal.

WHY THE SNAPSHOT IS A VERSION ARCHIVE
-------------------------------------
``models/versions/`` plus the ``model_versions`` registry is already this
project's model snapshot store, and ``app/model_restore.py`` already restores
from it with SHA-256 verification, three-phase rollback and legacy-archive
reconstruction. Inventing a second snapshot format under ``backups/`` would
have meant a second restore path to keep correct. So a removal writes an
ordinary version archive and an ordinary registry row, and the restore control
that already exists puts it back.

Two details make that work:

* The pre-run backup under ``backups/ml_runs`` is NOT sufficient here. It is
  driven by ``mlops.TASK_OUTPUTS``, which for ``train_rice`` is the five
  REQUIRED files — it carries neither ``pest_label_map.pkl`` nor
  ``severity_thresholds.pkl``. A removal snapshot copies REQUIRED **and**
  COMPANION, so the package can be restored whole.
* The row is inserted with ``active = 0``, and every other row for the track is
  cleared at the same time. That is not bookkeeping: ``model_restore.restore``
  refuses a version whose row says ``active`` (it is "the deployed
  classifier"), so a removal that left the pointer set would archive a snapshot
  the administrator could not restore. Clearing it is what makes the snapshot
  reachable. ``model_restore`` Phase C sets every row for the track to 0 and
  the target to 1, then asserts exactly one active row, so it starts correctly
  from zero.

WHAT IS DELIBERATELY NOT REMOVED
--------------------------------
``models/training_ranges.json`` holds the out-of-distribution envelope for Rice,
Mango AND Eggplant in one file. Deleting it as part of a track-scoped action
would silence OOD warnings for crops the administrator did not touch, so it is
outside the removal unit. The same reasoning covers the other shared and
comparison artifacts (``test_split.pkl``, ``model_comparison.json``,
``rf_params.json``, the DT/RF comparison pickles): none belongs to one track's
deployable set.

TRACK GRANULARITY
-----------------
There are exactly two tracks, ``rice`` and ``crops``, and ``crops`` means Mango
and Eggplant together. That is not a simplification made here: ``train_crop_rf``
trains both in one run, and both share ``crop_feature_cols.pkl``. Removing one
crop's forests alone is not expressible, and the UI says so rather than implying
a granularity the code does not have.

``model_versions.track`` used to carry ``CHECK (track IN ('rice','crops'))``,
which made that granularity a storage-level fact as well. The constraint has
since been removed (app/schema_migrations.py) so that per-crop tracks CAN be
stored; the allowed values are now ``app.mlops.TRACKS``, validated in Python.
Nothing writes a per-crop track yet, and until the training, artifact and
consumer layers are split, ``crops`` remains the only crop track there is.
"""
import hashlib
import json
import os
import shutil
import sqlite3
from datetime import datetime

from app import mlops
from app.db import DB_PATH

#: Where the "this was removed deliberately" record lives, one JSON per track.
#: A sibling of models/versions/ rather than a database table: adding a table
#: for two booleans would have meant a schema migration, and this mirrors the
#: dataset side (``datasets.STATE_DIR``) so both removals are read the same way.
STATE_DIR = os.path.join(mlops.MODELS_DIR, '_model_state')

#: Human labels for a track, used in prose and in the typed confirmation.
TRACK_LABELS = {
    'rice':  'Rice Prediction Models',
    'crops': 'Mango & Eggplant Prediction Models',
}

#: Vocabulary shared with the dataset side. 'removed' is an administrator's
#: deliberate act with a snapshot behind it; 'unavailable' is a file that went
#: missing some other way and has nothing to offer back. They must never be
#: described with the same words.
STATE_PRESENT = 'present'
STATE_REMOVED = 'removed'
STATE_UNAVAILABLE = 'unavailable'

#: What model_status() reports for a track with no artifacts. Matches the
#: dataset side's 'Dataset Removed' / 'Removed' rather than introducing a
#: fourth dialect.
STATUS_REMOVED = 'Model Removed'
STATUS_UNAVAILABLE = 'Model Unavailable'


# ── Artifact presence ─────────────────────────────────────────────────────────

def required_files(track):
    return list(mlops.TRACK_FILES.get(track, []))


def companion_files(track):
    return list(mlops.COMPANION_FILES.get(track, []))


def all_files(track):
    """The full deployable set: required first, then companions."""
    return required_files(track) + companion_files(track)


def missing_required(track):
    """Required artifacts that are absent or empty in models/ right now.

    Emptiness counts as absence for the same reason ``model_restore`` treats it
    that way: a zero-byte pickle is not a model, and reporting the track as
    healthy because a file name exists would be the exact dishonesty this
    module was written to end.
    """
    out = []
    for name in required_files(track):
        path = os.path.join(mlops.MODELS_DIR, name)
        try:
            if not os.path.isfile(path) or os.path.getsize(path) <= 0:
                out.append(name)
        except OSError:
            out.append(name)
    return out


def artifacts_present(track):
    """True when every REQUIRED artifact for the track is on disk and non-empty.

    Companions are excluded on purpose: a legacy Rice archive restored without
    ``pest_label_map.pkl`` is still a working deployed model, and reporting it
    as removed would be wrong.
    """
    return not missing_required(track)


def track_state(track):
    """``'present' | 'removed' | 'unavailable'`` for one track.

    'removed' requires BOTH that the artifacts are gone AND that a removal was
    recorded here. A track whose files vanished some other way is 'unavailable':
    there is no snapshot to offer, and saying "restore it from ML Management"
    would be a promise the system cannot keep.
    """
    if track not in mlops.TRACK_FILES:
        return STATE_PRESENT
    if artifacts_present(track):
        return STATE_PRESENT
    return STATE_REMOVED if read_state(track).get('removed_at') else STATE_UNAVAILABLE


def describe(track):
    """One dict carrying every wording variant a page needs for this track.

    Built here rather than in each template so 'removed' and 'unavailable' are
    phrased in exactly one place — the mistake the dataset work had to correct
    was the same sentence drifting between pages.
    """
    state = track_state(track)
    label = TRACK_LABELS.get(track, track)
    if state == STATE_PRESENT:
        return {'track': track, 'label': label, 'available': True,
                'state': state, 'status': None, 'phrase': '', 'note': '',
                'missing': []}
    removed = state == STATE_REMOVED
    st = read_state(track)
    return {
        'track': track,
        'label': label,
        'available': False,
        'state': state,
        'status': STATUS_REMOVED if removed else STATUS_UNAVAILABLE,
        # Drops into mid-sentence: "the Rice models <phrase>, so ...".
        'phrase': 'were removed' if removed else 'could not be read',
        'note': (('The %s were removed by an administrator on %s. A snapshot '
                  'was saved first — it can be restored from ML Management.')
                 % (label, st.get('removed_at', 'an earlier date')))
                if removed else
                (('The %s could not be read, so nothing on this page is '
                  'computed from them.') % label),
        'missing': missing_required(track),
        'snapshot_label': st.get('removed_version_label'),
        'snapshot_id': st.get('removed_version_id'),
    }


def all_states():
    """``{track: describe(track)}`` for every track — the page-level view."""
    return {t: describe(t) for t in mlops.TRACK_FILES}


#: Which track answers for a crop, for the surfaces that speak per crop.
TRACK_OF_CROP = {'Rice': 'rice', 'Mango': 'crops', 'Eggplant': 'crops'}


def crop_available(crop):
    """Is the model that answers for this crop deployed? Used by /predict."""
    return artifacts_present(TRACK_OF_CROP.get(crop, 'rice'))


# ── Removal record ────────────────────────────────────────────────────────────

def _state_path(track):
    return os.path.join(STATE_DIR, '%s.json' % track)


def read_state(track):
    try:
        with open(_state_path(track), 'r', encoding='utf-8') as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def _write_state(track, state):
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = _state_path(track) + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(state, f, indent=2)
    os.replace(tmp, _state_path(track))


def _mark_removed(track, version_label, version_id):
    state = read_state(track)
    state['removed_at'] = datetime.now().strftime('%b %d, %Y %I:%M %p')
    state['removed_version_label'] = version_label
    state['removed_version_id'] = version_id
    _write_state(track, state)


def clear_removed(track):
    """Drop the removal record once the artifacts are back.

    ``track_state`` re-checks the files on every read, so a stale record cannot
    make a deployed model read as removed. Clearing it keeps the state file
    honest rather than relying on that guard — and it is what a restore calls.
    """
    state = read_state(track)
    if not any(k in state for k in
               ('removed_at', 'removed_version_label', 'removed_version_id')):
        return
    for k in ('removed_at', 'removed_version_label', 'removed_version_id'):
        state.pop(k, None)
    try:
        _write_state(track, state)
    except OSError:
        pass                     # cosmetic only — the on-disk check still rules


# ── Snapshot + removal ────────────────────────────────────────────────────────

def _sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def _snapshot(track):
    """Archive the deployed artifacts and register them as an inactive version.

    Returns ``(label, version_id, copied)``. Raises OSError if the archive
    cannot be written or does not match the deployed bytes — the caller must
    treat that as "nothing was removed".
    """
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    label = '%s_v%s_preremoval' % (track, stamp)
    dest = os.path.join(mlops.VERSIONS_DIR, label)
    os.makedirs(dest, exist_ok=True)

    copied = []
    for name in all_files(track):
        src = os.path.join(mlops.MODELS_DIR, name)
        if not os.path.isfile(src):
            continue
        shutil.copy2(src, os.path.join(dest, name))
        copied.append(name)

    # Verify the archive holds the deployed bytes BEFORE anything is deleted —
    # the same integrity check restore makes, applied in the direction where
    # getting it wrong is unrecoverable.
    for name in copied:
        if _sha256(os.path.join(dest, name)) != \
                _sha256(os.path.join(mlops.MODELS_DIR, name)):
            raise OSError('snapshot of %s does not match the deployed file' % name)

    missing = [n for n in required_files(track) if n not in copied]
    if missing:
        raise OSError('cannot snapshot a complete package — missing: %s'
                      % ', '.join(missing))

    # The database no longer rejects an unknown track (the CHECK constraint was
    # removed so per-crop tracks could exist); this is that backstop, moved up a
    # layer. Checked before the transaction opens, so a bad value writes nothing.
    if not mlops.valid_track(track):
        raise OSError('refusing to register a removal snapshot for unknown '
                      'track %r' % track)

    # Registry row. active = 0 AND every other row for the track cleared, in one
    # transaction: a removal that left a pointer at deleted files would make the
    # snapshot unrestorable (see the module docstring).
    conn = sqlite3.connect(DB_PATH, timeout=15, isolation_level=None)
    try:
        conn.execute('PRAGMA busy_timeout = 15000')
        conn.execute('BEGIN IMMEDIATE')
        conn.execute("UPDATE model_versions SET active = 0 WHERE track = ?",
                     (track,))
        cur = conn.execute(
            "INSERT INTO model_versions "
            "(track, version_label, archive_dir, metrics_json, trained_by, "
            " active, dataset_fingerprint) VALUES (?, ?, ?, ?, ?, 0, ?)",
            # Forward slashes regardless of host — see mlops.register_version
            # and src/paths.py: a backslash spelling does not resolve on POSIX,
            # which would make this removal snapshot unrestorable on Linux.
            (track, label,
             os.path.relpath(dest, mlops.BASE_DIR).replace(os.sep, '/'),
             json.dumps({}), 'removal snapshot',
             json.dumps(mlops._current_dataset_fingerprints(track))))
        version_id = cur.lastrowid
        conn.execute('COMMIT')
    except Exception:
        try:
            conn.execute('ROLLBACK')
        except sqlite3.Error:
            pass
        shutil.rmtree(dest, ignore_errors=True)
        raise
    finally:
        conn.close()

    return label, version_id, copied


def remove(track, username=None):
    """Remove a track's deployed artifacts as a unit. ``(ok, message, info)``.

    Snapshot first, always — and verified before a single file is deleted, so a
    failure at any point leaves the deployed model exactly as it was. The whole
    set goes or none of it does: a pest model without its label encoder is
    worse than no model, because it still answers.
    """
    if track not in mlops.TRACK_FILES:
        return False, 'Unknown model track.', None

    label = TRACK_LABELS.get(track, track)

    if mlops.get_status().get('running'):
        return False, ('A training run is in progress. Wait for it to finish '
                       'before removing a model — a removal must not delete '
                       'files while training is writing them.'), None

    if not artifacts_present(track):
        return False, 'Those model artifacts are already absent.', None

    try:
        version_label, version_id, copied = _snapshot(track)
    except OSError as exc:
        return False, ('Could not snapshot the models before removing them '
                       '(%s). Nothing was changed.' % exc), None
    except Exception as exc:                                    # noqa: BLE001
        return False, ('Could not record the snapshot before removing the '
                       'models (%s). Nothing was changed.' % exc), None

    # Deletion. Anything already gone is skipped rather than treated as an
    # error: the goal is "the set is not deployed", not "every unlink returned".
    deleted, failed = [], []
    for name in all_files(track):
        path = os.path.join(mlops.MODELS_DIR, name)
        if not os.path.exists(path):
            continue
        try:
            os.remove(path)
            deleted.append(name)
        except OSError as exc:
            failed.append('%s (%s)' % (name, exc))

    if failed:
        # Put back what was deleted so the track is never left half-removed.
        vdir = os.path.join(mlops.VERSIONS_DIR, version_label)
        for name in deleted:
            src = os.path.join(vdir, name)
            if os.path.isfile(src):
                shutil.copy2(src, os.path.join(mlops.MODELS_DIR, name))
        return False, ('Could not remove %s. The models were put back and are '
                       'still deployed.' % '; '.join(failed)), None

    _mark_removed(track, version_label, version_id)
    mlops._clear_prediction_caches()

    return True, ('%s were removed. A snapshot was saved as %s, so they can be '
                  'restored from the version history below.'
                  % (label, version_label)), {
        'track': track,
        'label': label,
        'version_label': version_label,
        'version_id': version_id,
        'files': deleted,
    }
