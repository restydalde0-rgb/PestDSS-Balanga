"""Classifier version restore — put an archived model back into production
from inside the application.

WHY THIS MODULE EXISTS
----------------------
A successful training run already archives its artifacts into
``models/versions/<track>_v<stamp>/`` and flips ``model_versions.active``
(``mlops._archive_version``). Automatic rollback existed only for the FAILURE
path (``mlops._snapshot_for_rollback`` / ``_rollback``).

So when training SUCCEEDED but the administrator then judged an older model
preferable, the only recovery was to open a terminal and hand-copy .pkl files
out of ``models/versions/`` — a developer operation that has no place in the
PestDSS administrator workflow, and one that leaves ``model_versions.active``
pointing at a version that is no longer the deployed one.

This module removes that manual step. It deliberately mirrors the three-phase
shape of ``app.forecast_ops.activate`` (pre-flight → one transaction → cosmetic
post-commit), which is the proven activation pattern in this codebase.

SAFETY MODEL
------------
* Phase A is READ-ONLY. A verification failure writes nothing at all, so the
  deployed classifier cannot be disturbed by a refused restore.
* Phase B snapshots the deployed artifacts BEFORE copying anything, and rolls
  them back on any copy, hash or load failure.
* Phase C is a single ``BEGIN IMMEDIATE`` transaction that also VERIFIES that
  exactly one active row remains for the track before committing. A database
  failure rolls the deployed files back too, so the active pointer and the
  files on disk can never disagree.
* ``forecast_versions`` is never read or written here. Forecast lifecycle is a
  separate subsystem with its own activation path.

ARTIFACT SETS
-------------
``mlops.TRACK_FILES`` is the authoritative REQUIRED set: every member must exist
and be non-empty in the archive or the restore is refused outright. There is no
partial restore.

``mlops.COMPANION_FILES`` are artifacts the deployed package likes to keep in
step but which no archive created before this phase contains
(``pest_label_map.pkl``, ``severity_thresholds.pkl``). They are restored when
the archive has them and skipped when it does not.

LEGACY RICE ARCHIVES
--------------------
Every Rice archive created before this phase holds ``pest_categories.pkl`` but
no ``pest_label_map.pkl``. Those versions MUST stay restorable, so a missing
label map is never a reason to refuse. Instead the map is rebuilt from the
version's OWN restored categories, using the one contract that created it
(``src.feature_engineering.derive_pest_labels``)::

    pest_categories = sorted(df['Pest'].unique())
    pest_map        = {pest: idx for idx, pest in enumerate(pest_categories)}

The map is therefore a pure function of the categories: reconstruction is exact
and reads no dataset. That restriction is the whole point — rebuilding the map
from TODAY's data would renumber an old classifier's classes against the very
vocabulary it was not trained on. When the archived categories do not match the
shape that contract produces, nothing is guessed and the version is restored
with the inconsistency disclosed instead.
"""
import hashlib
import json
import os
import shutil
import sqlite3
from datetime import datetime

from app import mlops
from app.db import DB_PATH, log_action
from src import paths as P

# Audit actions. Title Case to match every other audit_log row and the
# /admin/audit DISTINCT-action filter; machine-readable specifics live in the
# `details` payload, never in the action label.
ACTION_STARTED = 'Classifier Restore Started'
ACTION_SUCCEEDED = 'Classifier Restore Succeeded'
ACTION_FAILED = 'Classifier Restore Failed'

#: Suffix used for the atomic per-file deploy (copy to temp, then os.replace).
_TMP_SUFFIX = '.restore-tmp'

#: Dataset-fingerprint disclosure. Never invents a fingerprint: a legacy row
#: with no recorded fingerprint is reported as unverified, not as matching.
DATASET_STATE_LABELS = {
    'current': 'Current Dataset',
    'changed': 'Dataset Changed — Retraining Recommended',
    'unverified': 'Dataset Match Unverified',
}


# ── Paths ─────────────────────────────────────────────────────────────────────
#
# Every path constant is read off `mlops` at CALL time rather than imported by
# value. `from app.mlops import MODELS_DIR` would freeze the live directory into
# this module and make the tests' monkeypatched sandbox unreachable.

def _models_dir():
    return mlops.MODELS_DIR


def _versions_dir():
    return mlops.VERSIONS_DIR


def _base_dir():
    return mlops.BASE_DIR


def required_files(track):
    """Artifacts that MUST be present in the archive for it to be restorable."""
    return list(mlops.TRACK_FILES.get(track, []))


def companion_files(track):
    """Artifacts restored only when the archive happens to contain them."""
    return list(getattr(mlops, 'COMPANION_FILES', {}).get(track, []))


def version_dir(version):
    """Absolute artifact directory for a model version row, or None if unsafe.

    ``archive_dir`` is stored repo-relative, with the separator of whichever
    host wrote the row. That spelling is normalised before resolving, so a
    version registered on Windows can still be restored on a Linux host; the
    resolved path is then confined to VERSIONS_DIR on every read so a tampered
    database row cannot make the app copy files in from outside the versions
    tree.
    """
    if not version or not version.get('archive_dir'):
        return None
    return P.resolve_versioned_dir(
        _base_dir(), version['archive_dir'], _versions_dir())


# ── Database ──────────────────────────────────────────────────────────────────

def _db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def get_version(version_id):
    """One model_versions row as a plain dict, or None. mlops has no equivalent
    (it only lists), and the restore gate needs a single row by id."""
    try:
        conn = _db()
        row = conn.execute("SELECT * FROM model_versions WHERE id = ?",
                           (int(version_id),)).fetchone()
        conn.close()
    except (sqlite3.Error, TypeError, ValueError):
        return None
    return dict(row) if row else None


def _active_label(track):
    try:
        conn = _db()
        row = conn.execute("SELECT version_label FROM model_versions "
                           "WHERE track = ? AND active = 1 "
                           "ORDER BY id DESC LIMIT 1", (track,)).fetchone()
        conn.close()
    except sqlite3.Error:
        return None
    return row['version_label'] if row else None


# ── Verification ──────────────────────────────────────────────────────────────

def _sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


def missing_artifacts(version):
    """Required artifacts that are absent or empty in this version's archive.

    Cheap (stat only) — used to decide whether to offer the Restore button on
    every history row. ``verify_archive`` does the deeper checks at restore time.
    """
    track = (version or {}).get('track')
    if track not in mlops.TRACK_FILES:
        return ['<unknown track>']
    vdir = version_dir(version)
    if not vdir or not os.path.isdir(vdir):
        return ['<archive directory>']
    bad = []
    for name in required_files(track):
        path = os.path.join(vdir, name)
        try:
            if not os.path.isfile(path) or os.path.getsize(path) <= 0:
                bad.append(name)
        except OSError:
            bad.append(name)
    return bad


def verify_archive(version):
    """(ok, problems) — is this archive complete and well-formed?

    READ-ONLY. Called before anything on disk is touched, so a malformed or
    truncated archive is caught while the deployed classifier is still intact.
    """
    problems = []
    if not version:
        return False, ['Unknown model version.']
    track = version.get('track')
    if track not in mlops.TRACK_FILES:
        return False, [f'Version references an unknown model track ({track!r}).']
    vdir = version_dir(version)
    if not vdir:
        return False, ['Version directory could not be resolved safely.']
    if not os.path.isdir(vdir):
        return False, [f'Version directory is missing: {version.get("archive_dir")}']

    for name in required_files(track):
        path = os.path.join(vdir, name)
        if not os.path.isfile(path):
            problems.append(f'Missing artifact: {name}')
            continue
        try:
            if os.path.getsize(path) <= 0:
                problems.append(f'Empty artifact: {name}')
        except OSError as exc:
            problems.append(f'Unreadable artifact {name}: {exc}')
    if problems:
        return False, problems

    # Reports are the only human/machine-readable members; a truncated JSON is
    # a malformed archive even though its size is non-zero.
    for name in required_files(track):
        if not name.lower().endswith('.json'):
            continue
        try:
            with open(os.path.join(vdir, name), 'r', encoding='utf-8') as f:
                json.load(f)
        except (OSError, ValueError) as exc:
            problems.append(f'{name} is not valid JSON ({exc}).')

    return (not problems), problems


def _load_check(paths):
    """Load every restored .pkl to prove the deployed package is usable.

    Returns a problem string, or None. This is what turns "the bytes copied" into
    "the classifier will actually load on the next /predict".
    """
    try:
        import joblib
    except ImportError:                                         # pragma: no cover
        return None
    for path in paths:
        if not path.lower().endswith('.pkl'):
            continue
        try:
            joblib.load(path)
        except Exception as exc:                                # noqa: BLE001
            return f'{os.path.basename(path)} could not be loaded ({exc})'
    return None


# ── Dataset fingerprint disclosure ────────────────────────────────────────────

def version_dataset_state(version):
    """'current' | 'changed' | 'unverified' for one version row.

    Compares the fingerprints recorded when the version was trained against the
    managed datasets as they stand right now. Restoring an older classifier while
    the dataset has moved on is a legitimate administrator decision — but it must
    never be presented as a match.

    Deliberately SEPARATE from ``mlops.dataset_matches_model``, which maps an
    unknown state onto "Current" so Dataset Management never cries wolf. Version
    history answers a different question and discloses the unknown as unknown.
    """
    if not version:
        return 'unverified'
    track = version.get('track')
    if track not in mlops.TRACK_DATASETS:
        return 'unverified'
    raw = version.get('dataset_fingerprint')
    if not raw:
        return 'unverified'
    try:
        stored = json.loads(raw)
    except (ValueError, TypeError):
        return 'unverified'
    if not isinstance(stored, dict) or not stored:
        return 'unverified'
    try:
        current = mlops._current_dataset_fingerprints(track)
    except Exception:                                           # noqa: BLE001
        return 'unverified'

    # Every dataset the track trains from must be accounted for on both sides.
    if set(stored) != set(current):
        return 'unverified'
    for key, fp in stored.items():
        if fp is None or current.get(key) is None:
            return 'unverified'
        if fp != current[key]:
            return 'changed'
    return 'current'


def annotate_versions(rows):
    """Add the restore/fingerprint display fields to model_versions rows.

    Applied inside ``mlops.list_versions()`` so the Jinja table and the JSON the
    ML console re-renders from stay in lockstep by construction. Purely additive
    keys — existing consumers of list_versions() are unaffected.
    """
    for row in rows or []:
        state = version_dataset_state(row)
        row['dataset_state'] = state
        row['dataset_state_label'] = DATASET_STATE_LABELS[state]
        row['status_label'] = (('Active / ' + DATASET_STATE_LABELS[state])
                               if row.get('active')
                               else DATASET_STATE_LABELS[state])
        if row.get('active'):
            row['restorable'] = False
            row['restore_blocked_reason'] = 'This version is already active.'
            continue
        missing = missing_artifacts(row)
        if missing:
            row['restorable'] = False
            row['restore_blocked_reason'] = (
                'Archive is incomplete — cannot be restored (missing or empty: '
                + ', '.join(missing) + ').')
        else:
            row['restorable'] = True
            row['restore_blocked_reason'] = None
    return rows


# ── Deployed-artifact snapshot / rollback ─────────────────────────────────────

def _snapshot_deployed(track, stamp):
    """Copy every currently deployed artifact of the track aside.

    Returns (snapshot_dir, present) where `present` lists the names that
    actually existed — rollback needs that to delete files the restore
    introduced rather than leaving a half-new package behind.
    """
    dest = os.path.join(_versions_dir(), f'_restore_snapshot_{track}_{stamp}')
    shutil.rmtree(dest, ignore_errors=True)
    os.makedirs(dest, exist_ok=True)
    present = []
    for name in required_files(track) + companion_files(track):
        src = os.path.join(_models_dir(), name)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(dest, name))
            present.append(name)
    return dest, present


def _rollback_deployed(snapshot_dir, present, touched):
    """Put the previous deployed artifacts back. Best-effort and total: this
    runs on a failure path, where raising would replace one problem with two."""
    for name in present:
        src = os.path.join(snapshot_dir, name)
        if os.path.isfile(src):
            try:
                shutil.copy2(src, os.path.join(_models_dir(), name))
            except OSError:
                continue
    for name in touched:
        if name in present:
            continue
        try:
            os.remove(os.path.join(_models_dir(), name))
        except OSError:
            pass


def _deploy_file(src, dest):
    """Copy one artifact into models/ atomically (temp file + os.replace)."""
    tmp = dest + _TMP_SUFFIX
    try:
        shutil.copy2(src, tmp)
        os.replace(tmp, dest)
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _cleanup(path):
    shutil.rmtree(path, ignore_errors=True)


# ── Rice label-map compatibility ──────────────────────────────────────────────

#: Shown when a legacy Rice archive carries no label map AND the map cannot be
#: reconstructed exactly from that version's own categories. Deliberately states
#: the limit rather than papering over it.
LEGACY_MAP_NOTICE = 'Legacy version — label-map metadata unavailable/unverified.'

#: Shown when the map WAS rebuilt from the restored categories. Disclosed rather
#: than done silently: an administrator should know which artifact in the
#: deployed package was derived rather than restored.
REBUILT_MAP_NOTICE = ('This version predates label-map archiving, so '
                      'models/pest_label_map.pkl was rebuilt from the version\'s '
                      'own restored pest categories. No dataset was read.')


def reconstruct_label_map(categories):
    """The pest label map implied by a list of pest categories, or None.

    Implements the ONLY contract that ever produced pest_label_map.pkl (see the
    module docstring): the map is ``enumerate(categories)`` inverted, so it is
    fully determined by the categories alone.

    Returns None — meaning "disclose, do not guess" — when the categories do not
    have the shape that contract produces (empty, non-string, duplicated, or not
    in sorted order). In those cases the archive was not written by the known
    pipeline and any reconstruction would be an invention.
    """
    try:
        cats = list(categories)
    except TypeError:
        return None
    if not cats or not all(isinstance(c, str) for c in cats):
        return None
    if len(set(cats)) != len(cats):
        return None
    if cats != sorted(cats):
        return None
    return {c: i for i, c in enumerate(cats)}


def _map_agrees(pest_map, categories):
    """Do a label map and a category list describe the same vocabulary?"""
    try:
        return dict(pest_map) == {c: i for i, c in enumerate(list(categories))}
    except (TypeError, ValueError):
        return False


def _settle_rice_label_map(archived_map):
    """Bring models/pest_label_map.pkl into step with the restored categories.

    Returns ``(notice, written_name)``.

    * archive HAD the map  → it is already deployed; only VERIFY it against the
      restored categories. A disagreement means the archive itself is
      inconsistent, which is a package-integrity failure, so it raises and the
      caller rolls the whole restore back.
    * archive LACKED it (every pre-Phase-2 Rice version) → rebuild it from the
      restored categories when the contract allows, otherwise disclose.

    Raises OSError on an inconsistent new-style package. Never raises for a
    legacy one: legacy archives must stay restorable.
    """
    import joblib

    cats_path = os.path.join(_models_dir(), 'pest_categories.pkl')
    map_path = os.path.join(_models_dir(), 'pest_label_map.pkl')

    if archived_map:
        # New-style package: both artifacts came out of the same archive, so
        # they are required to agree.
        try:
            cats = joblib.load(cats_path)
            pmap = joblib.load(map_path)
        except Exception as exc:                                # noqa: BLE001
            raise OSError(f'restored Rice label artifacts could not be read '
                          f'({exc})') from exc
        if not _map_agrees(pmap, cats):
            raise OSError('archived pest_label_map.pkl does not describe the '
                          'same pest vocabulary as the archived '
                          'pest_categories.pkl')
        return None, None

    # Legacy package: reconstruct from THIS VERSION's categories, never data.
    try:
        cats = joblib.load(cats_path)
    except Exception:                                           # noqa: BLE001
        return LEGACY_MAP_NOTICE, None
    implied = reconstruct_label_map(cats)
    if implied is None:
        return LEGACY_MAP_NOTICE, None
    try:
        tmp = map_path + _TMP_SUFFIX
        joblib.dump(implied, tmp)
        os.replace(tmp, map_path)
    except Exception:                                           # noqa: BLE001
        try:
            os.remove(map_path + _TMP_SUFFIX)
        except OSError:
            pass
        return LEGACY_MAP_NOTICE, None
    return REBUILT_MAP_NOTICE, 'pest_label_map.pkl'


# ── Restore ───────────────────────────────────────────────────────────────────

def _restore_unlocked(version_id, username):
    """Restore an archived classifier version into production. (ok, message).

    Phase A  read-only pre-flight — a refusal writes nothing.
    Phase B  snapshot, copy, verify — any failure rolls the files back.
    Phase C  one BEGIN IMMEDIATE transaction that also verifies the resulting
             active pointer; a failure rolls the files back too.
    Phase D  caches, disclosure, audit — cosmetic, never fails the restore.
    """
    version = get_version(version_id)
    if not version:
        log_action(ACTION_FAILED, target=str(version_id), status='Failed',
                   details='Unknown model version id.', username=username)
        return False, 'Unknown model version.'

    track = version.get('track')
    label = version.get('version_label') or str(version_id)
    prev_label = _active_label(track)

    log_action(ACTION_STARTED, target=label,
               details=f'track {track}; currently active: {prev_label or "none"}',
               username=username)

    def _fail(reason, message=None):
        log_action(ACTION_FAILED, target=label, status='Failed',
                   details=(f'track {track}; {reason}')[:900], username=username)
        return False, (message or reason)

    # ── Phase A: pre-flight, read-only ───────────────────────────────────────
    # Two checks, deliberately both: TRACK_FILES answers "can this package be
    # assembled", mlops.valid_track answers "is this a value we are willing to
    # write back". The second replaces the CHECK constraint model_versions used
    # to carry (app/schema_migrations.py) — Phase C re-writes this track into the
    # active pointer, so a row holding a value the registry no longer recognises
    # must be refused here, before anything on disk is touched.
    if track not in mlops.TRACK_FILES or not mlops.valid_track(track):
        return _fail(f'unknown model track {track!r}',
                     'This version references an unknown model track.')
    if version.get('active'):
        return _fail('version is already active',
                     'This version is already active — it is the deployed '
                     'classifier.')
    job = mlops.get_status()
    if job.get('running'):
        return _fail('a training job is running',
                     'A training run is in progress. Wait for it to finish '
                     'before restoring a version — a restore must not overwrite '
                     'models while training is writing them.')

    # A legacy shared version (crops_v*) writes the SAME filenames the
    # independent per-crop models now own -- mango_pest_rf.pkl and the rest.
    # Once either crop has a version of its own, restoring the shared package
    # would silently overwrite that crop's deployed forests while its own row
    # stayed active, and resolve_active() would then name a version that is no
    # longer on disk. Allowed only while every crop it covers is still served
    # by the legacy version (the gap), where it replaces like with like.
    if track in mlops.LEGACY_TRACKS:
        moved_on = sorted(t for t, lg in mlops.LEGACY_TRACK_OF.items()
                          if lg == track and mlops.active_versions().get(t))
        if moved_on:
            names = ' and '.join(t.title() for t in moved_on)
            return _fail(
                'legacy version refused: %s already %s an independent '
                'version' % (', '.join(moved_on),
                             'has' if len(moved_on) == 1 else 'have'),
                'This is a shared Mango & Eggplant version from before the two '
                'crops were split. %s already %s an independently trained '
                'version, and restoring this one would overwrite %s deployed '
                'files. Restore %s own version history instead. Nothing was '
                'changed.' % (names, 'has' if len(moved_on) == 1 else 'have',
                              'its' if len(moved_on) == 1 else 'their',
                              'that crop\'s' if len(moved_on) == 1
                              else 'each crop\'s'))

    ok, problems = verify_archive(version)
    if not ok:
        reason = 'archive verification failed: ' + '; '.join(problems)
        return _fail(reason,
                     'This version cannot be restored: ' + '; '.join(problems)
                     + ' Nothing was changed — the current classifier is still '
                       'deployed.')

    vdir = version_dir(version)
    names = required_files(track)
    companions = [n for n in companion_files(track)
                  if os.path.isfile(os.path.join(vdir, n))]

    # ── Phase B: snapshot, copy, verify ──────────────────────────────────────
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    try:
        snapshot_dir, present = _snapshot_deployed(track, stamp)
    except OSError as exc:
        return _fail(f'could not snapshot the deployed artifacts: {exc}',
                     f'Could not back up the currently deployed models ({exc}). '
                     f'Nothing was changed.')

    touched = []
    map_notice = None
    split_notice = None
    try:
        for name in names + companions:
            _deploy_file(os.path.join(vdir, name),
                         os.path.join(_models_dir(), name))
            touched.append(name)

        bad = []
        for name in names + companions:
            src = os.path.join(vdir, name)
            dest = os.path.join(_models_dir(), name)
            if not os.path.isfile(dest) or _sha256(dest) != _sha256(src):
                bad.append(name)
        if bad:
            raise OSError('deployed artifacts do not match the archive: '
                          + ', '.join(bad))

        # Rice test split: it belongs to the version that produced it. An
        # archive made before splits were stored with each version has none,
        # and leaving the live one in place would let Evaluate score this
        # older model on another run's held-out rows -- possibly rows it was
        # trained on. Remove it so Evaluate refuses (mlops.start_task) instead
        # of reporting inflated figures. The live file was captured by
        # _snapshot_deployed (it is a companion), so any rollback below puts it
        # back.
        if track == 'rice' and 'test_split.pkl' not in companions:
            live_split = os.path.join(_models_dir(), 'test_split.pkl')
            if os.path.exists(live_split):
                os.remove(live_split)
            split_notice = ('This version was archived before test splits were '
                            'kept with each version, so Evaluate is unavailable '
                            'for it until Rice is retrained.')

        # Rice label map: verified when the archive carried one, rebuilt from
        # the restored categories when it did not. Runs INSIDE the try so a
        # rebuilt file is covered by `touched` and undone by the rollback.
        checked = list(names + companions)
        if track == 'rice':
            map_notice, written = _settle_rice_label_map(
                'pest_label_map.pkl' in companions)
            if written:
                touched.append(written)
                checked.append(written)

        problem = _load_check([os.path.join(_models_dir(), n) for n in checked])
        if problem:
            raise OSError(problem)
    except Exception as exc:                                    # noqa: BLE001
        _rollback_deployed(snapshot_dir, present, touched)
        _cleanup(snapshot_dir)
        mlops._clear_prediction_caches()
        return _fail(f'restore failed while deploying artifacts: {exc}',
                     f'Restore failed ({exc}). The previously deployed '
                     f'classifier has been put back and remains active.')

    # ── Phase C: the active pointer, one transaction ─────────────────────────
    conn = None
    try:
        conn = sqlite3.connect(DB_PATH, timeout=15, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA busy_timeout = 15000')
        conn.execute('BEGIN IMMEDIATE')
        conn.execute("UPDATE model_versions SET active = 0 WHERE track = ?",
                     (track,))
        conn.execute("UPDATE model_versions SET active = 1 WHERE id = ?",
                     (int(version_id),))
        n = conn.execute("SELECT COUNT(*) FROM model_versions "
                         "WHERE track = ? AND active = 1", (track,)).fetchone()[0]
        if n != 1:
            raise sqlite3.IntegrityError(
                f'{n} active versions for track {track} after the update — '
                f'exactly one is required')
        # Same rule training follows (mlops._archive_version): restoring a
        # per-crop version can be the moment every crop the legacy shared row
        # covered has its own, and that row must stop claiming to be deployed
        # in the same transaction, never a moment later.
        mlops._retire_legacy_if_superseded(conn, track)
        conn.execute('COMMIT')
    except Exception as exc:                                    # noqa: BLE001
        if conn is not None:
            try:
                conn.execute('ROLLBACK')
            except sqlite3.Error:
                pass
        _rollback_deployed(snapshot_dir, present, touched)
        _cleanup(snapshot_dir)
        mlops._clear_prediction_caches()
        return _fail(f'database update failed: {exc}',
                     f'Restore failed while updating the version records '
                     f'({exc}). The previously deployed classifier has been put '
                     f'back and remains active.')
    finally:
        if conn is not None:
            try:
                conn.close()
            except sqlite3.Error:
                pass

    # ── Phase D: post-commit — caches, disclosure, audit ─────────────────────
    _cleanup(snapshot_dir)
    # Phase 1 invalidation: clears predict_crops._CACHE on BOTH module aliases,
    # so the next /predict uses the restored artifacts with no Flask restart.
    # Rice needs no equivalent — src.predict._load_models() re-reads every call.
    mlops._clear_prediction_caches()

    # A restore is the documented way back from a removal, so it retires the
    # removal record. Cosmetic by design: model_removal.track_state() re-checks
    # the files on every read, so a record left behind could not make a
    # deployed model read as removed — this just stops the state file from
    # describing a past that is no longer true.
    try:
        from app import model_removal
        model_removal.clear_removed(track)
    except Exception:                                           # noqa: BLE001
        pass

    warnings = []
    if map_notice:
        warnings.append(map_notice)
    if split_notice:
        warnings.append(split_notice)
    state = version_dataset_state(version)
    if state == 'changed':
        warnings.append('This version was trained on an earlier version of the '
                        'managed dataset — retraining is recommended.')
    elif state == 'unverified':
        warnings.append('No dataset fingerprint was recorded for this version, '
                        'so its match with the current dataset cannot be '
                        'verified.')

    log_action(ACTION_SUCCEEDED, target=label,
               details=(f'{track}: {prev_label or "none"} -> {label}; '
                        f'artifacts {len(names)} required'
                        + (f' + {len(companions)} companion' if companions else '')
                        + f'; dataset fingerprint {state}'
                        + ('; ' + ' '.join(warnings) if warnings else ''))[:900],
               username=username)

    message = (f'{label} is now the deployed classifier'
               + (f' (replacing {prev_label}, which remains archived and can be '
                  f'restored again later)' if prev_label else '')
               + '.')
    if warnings:
        message += ' ' + ' '.join(warnings)
    return True, message


# -- Cross-process locking ------------------------------------------------------
#
# A restore overwrites models/, so it takes app.pipeline_lock like every other
# write there: it can never land in the middle of a training run, an import, or
# another restore. The body above is unchanged.

def restore(version_id, username):
    """Restore an archived classifier version -- see _restore_unlocked.
    Returns (ok, message)."""
    from app import pipeline_lock
    version = get_version(version_id) or {}
    try:
        with pipeline_lock.held('model_restore', crop=version.get('track'),
                                owner=username):
            return _restore_unlocked(version_id, username)
    except pipeline_lock.PipelineBusy as exc:
        log_action(ACTION_FAILED,
                   target=version.get('version_label') or str(version_id),
                   status='Failed', details=('refused: %s' % exc)[:900],
                   username=username)
        return False, str(exc)
