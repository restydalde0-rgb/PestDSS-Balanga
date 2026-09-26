"""Classifier candidate review — approve, reject, delete.

WHY THIS MODULE EXISTS
----------------------
Training used to deploy. A successful run overwrote ``models/`` and flipped
``model_versions.active`` in the same breath, so the classifier serving public
predictions changed the moment the run finished — before any human had seen a
metric, a confusion matrix or a row count. The only review available was
noticing afterwards and restoring the previous version.

Training now stages a CANDIDATE (``mlops._register_candidate``): a complete,
verified model package in its own version directory, recorded with
``active = 0`` and ``status = 'candidate'``. Nothing is deployed. This module is
where a person decides what happens to it.

THE THREE DECISIONS
-------------------
``approve``  deploy it, recording who decided and when.
``reject``   record that it must not be deployed, keeping the package.
``delete``   remove a version's package and row for good.

WHY APPROVE IS NOT AN ACTIVATION OF ITS OWN
-------------------------------------------
It would have been shorter to flip ``active`` here. It would also have been a
second, less careful way to put a classifier into production, sitting next to
``model_restore`` — which verifies the archive, snapshots what is deployed,
load-checks every .pkl, rolls back on any failure, and confirms exactly one
active row before committing. Two activation paths means one of them eventually
lacks a check the other has, and the one that lacks it will be the one that
deploys an unreviewed model.

So ``approve`` performs its own review-specific pre-flight and then hands the
deployment to ``model_restore.restore(..., review=...)``, which writes the
review inside the same transaction as the active pointer. There is one way for
a classifier to become deployed.

WHAT IS DELIBERATELY NOT HERE
-----------------------------
No "approve all", and no way to approve a track's candidate from another
track's page. Mango and Eggplant are independent tracks (Phase 2), and a
one-click action spanning them would quietly undo that.
"""
import os
import shutil
import sqlite3

from app import mlops, model_restore
from app.db import DB_PATH, log_action

# Audit actions. Title Case, matching every other audit_log row and the
# /admin/audit DISTINCT-action filter; specifics live in `details`.
ACTION_APPROVED = 'Classifier Candidate Approved'
ACTION_REJECTED = 'Classifier Candidate Rejected'
ACTION_DELETED = 'Classifier Version Deleted'

#: Review notes are free text from an administrator. Stored truncated, exactly
#: as forecast_ops does with its approval notes, so one field cannot grow the
#: row without bound.
NOTE_MAX = 500


def _db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def get_version(version_id):
    """One model_versions row as a dict, or None. Delegated so this module and
    the restore path can never disagree about what a version id resolves to."""
    return model_restore.get_version(version_id)


# ── Approve ───────────────────────────────────────────────────────────────────

def approve(version_id, username, note='', lock_token=None, pipeline_run=False):
    """Approve a candidate AND deploy it. Returns (ok, message).

    Since the approval step was removed from the UI, the only caller is the
    training run itself (mlops._activate_automatically), which passes its own
    `lock_token` and `pipeline_run=True` -- see model_restore.restore. The
    decision is still recorded exactly as a human approval was: status,
    reviewer (the automatic actor) and note, beside the active pointer.

    One action, not two. The forecast subsystem separates Approve from Activate
    because a forecast package is chosen from several competing candidates and
    the choice is worth pausing over. A classifier candidate is the single
    result of the retrain the administrator asked for: approving it and then
    having to find a second button would only create a state where a model is
    approved but not serving, which nothing else in the page can explain.
    """
    version = get_version(version_id)
    if not version:
        return False, 'Unknown model version.'
    label = version.get('version_label') or str(version_id)
    status = version.get('status')

    if version.get('active'):
        return False, 'This version is already the deployed classifier.'
    if status == 'approved':
        return False, (f'{label} was already approved. Restore it from the '
                       f'version history if it should be deployed again.')
    if status not in ('candidate', 'rejected'):
        # A NULL-status row predates the review workflow and was deployed by
        # the run that made it. Approving it would claim a review of something
        # that was never a proposal; Restore is the action for those.
        return False, ('Only a candidate awaiting approval can be approved. '
                       'Use Restore Version for an earlier version.')

    ok, message = model_restore.restore(
        version_id, username,
        review={'status': 'approved', 'note': (note or '')[:NOTE_MAX]},
        lock_token=lock_token, pipeline_run=pipeline_run)
    if not ok:
        log_action(ACTION_APPROVED, target=label, status='Failed',
                   details=('approval refused: %s' % message)[:900],
                   username=username)
        return False, message

    log_action(ACTION_APPROVED, target=label,
               details=('track %s; approved and deployed%s'
                        % (version.get('track'),
                           '; note: ' + note.strip() if (note or '').strip()
                           else ''))[:900],
               username=username)
    return True, message


# ── Reject ────────────────────────────────────────────────────────────────────

def reject(version_id, username, note=''):
    """Record that a candidate must not be deployed. Returns (ok, message).

    The package is KEPT. Rejecting is a judgement about a model, not a cleanup
    action, and the artifacts are the evidence for it — being able to look at
    what was rejected, and to change your mind, is the point of recording the
    decision at all. ``delete`` is the separate, explicit action for removing
    it.
    """
    version = get_version(version_id)
    if not version:
        return False, 'Unknown model version.'
    label = version.get('version_label') or str(version_id)

    if version.get('active'):
        return False, ('This version is the deployed classifier and cannot be '
                       'rejected. Restore a different version first.')
    if version.get('status') == 'rejected':
        return False, f'{label} is already rejected.'
    if version.get('status') != 'candidate':
        return False, ('Only a candidate awaiting approval can be rejected.')

    try:
        conn = _db()
        conn.execute(
            "UPDATE model_versions SET status = 'rejected', reviewed_by = ?, "
            "reviewed_at = CURRENT_TIMESTAMP, review_note = ? WHERE id = ?",
            (username, (note or '')[:NOTE_MAX], int(version_id)))
        conn.commit()
        conn.close()
    except (sqlite3.Error, TypeError, ValueError) as exc:
        log_action(ACTION_REJECTED, target=label, status='Failed',
                   details=str(exc)[:900], username=username)
        return False, f'Could not record the rejection ({exc}). Nothing was changed.'

    log_action(ACTION_REJECTED, target=label,
               details=('track %s; rejected. %s'
                        % (version.get('track'),
                           (note or '').strip() or 'No reason given.'))[:900],
               username=username)
    return True, (f'{label} was rejected. Its files are kept, so it can still '
                  f'be inspected or approved later. The deployed classifier is '
                  f'unchanged.')


# ── Delete ────────────────────────────────────────────────────────────────────

def delete(version_id, username):
    """Permanently delete a non-active version: its archive and its row.

    Returns (ok, message).

    THE ACTIVE VERSION IS REFUSED, and that is the whole safety rule. Its
    archive is the only copy of the deployed package that can be put back after
    a bad restore or a removal — deleting it would leave the .pkl files sitting
    in models/ with no way to recover them and no record of where they came
    from. Every other version is fair game: a rejected candidate nobody wants,
    a superseded version from months ago, a failed experiment.

    The row is deleted only after the directory is gone. The other order can
    leave an archive on disk that no row points to, which no page can see and
    nothing can clean up; this order can at worst leave a row whose directory is
    missing, which ``missing_artifacts`` already reports and the administrator
    can delete again.
    """
    version = get_version(version_id)
    if not version:
        return False, 'Unknown model version.'
    label = version.get('version_label') or str(version_id)
    track = version.get('track')

    if version.get('active'):
        return False, ('This version is the deployed classifier and cannot be '
                       'deleted. It is also the only way back if a future '
                       'restore goes wrong.')

    # Resolve through the same containment check every other read uses, so a
    # tampered archive_dir cannot point a recursive delete outside the versions
    # tree. A row whose directory will not resolve is still deletable — the row
    # itself is the thing being removed — but nothing is deleted from disk.
    vdir = model_restore.version_dir(version)
    removed_dir = False
    if vdir and os.path.isdir(vdir):
        try:
            shutil.rmtree(vdir)
            removed_dir = True
        except OSError as exc:
            log_action(ACTION_DELETED, target=label, status='Failed',
                       details=('could not remove %s: %s' % (vdir, exc))[:900],
                       username=username)
            return False, (f'Could not delete this version\'s files ({exc}). '
                           f'Nothing was changed.')

    try:
        conn = _db()
        conn.execute("DELETE FROM model_versions WHERE id = ?",
                     (int(version_id),))
        conn.commit()
        conn.close()
    except (sqlite3.Error, TypeError, ValueError) as exc:
        log_action(ACTION_DELETED, target=label, status='Failed',
                   details=('files removed but the row survived: %s' % exc)[:900],
                   username=username)
        return False, (f'This version\'s files were deleted but its record '
                       f'could not be removed ({exc}). The entry will show as '
                       f'an incomplete archive.')

    log_action(ACTION_DELETED, target=label,
               details=('track %s; status %s; %s'
                        % (track, version.get('status') or 'pre-review',
                           'archive removed' if removed_dir
                           else 'no archive directory on disk'))[:900],
               username=username)
    return True, (f'{label} was permanently deleted. The deployed classifier '
                  f'is unchanged.')


def deletable(version):
    """Is this version eligible for deletion? Mirrors ``delete``'s own rule.

    Kept beside the action rather than only in ``annotate_versions`` so the
    button and the server enforce one rule, not two that can drift.
    """
    return bool(version) and not version.get('active')
