"""Administration blueprint: user management, dataset management,
database backup/restore, ML management, and the audit log viewer.

Every route in this blueprint is administrator-only, enforced once by the
blueprint-level before_request guard below (login first, role second).
"""
import math
import os
import shutil
import sqlite3
import tempfile
from datetime import datetime

from flask import (Blueprint, Response, abort, flash, g, jsonify, redirect,
                   render_template, request, send_file, session, url_for)
from werkzeug.security import generate_password_hash
from werkzeug.utils import secure_filename

from app import dataset_restore as dr
from app import datasets as ds
from app.db import DB_PATH, get_db, log_action

admin = Blueprint('admin', __name__, url_prefix='/admin')


#: Endpoints polled by JavaScript at ~1 Hz. They must answer with JSON in EVERY
#: outcome, because an HTML login page or error page fed to JSON.parse throws in
#: the poller once per second. str.startswith accepts a tuple, so adding a path
#: here costs nothing.
_JSON_POLL_PREFIXES = ('/admin/ml/status',
                       '/admin/datasets/pipeline-status')


@admin.before_request
def _require_admin():
    """Login check first (redirect to login), role check second (403).

    The role branch answers polling endpoints with JSON too. Previously it
    always abort(403)'d, so a logged-in non-admin who still had an ML page open
    received an HTML error page into JSON.parse every second.
    """
    is_poll = request.path.startswith(_JSON_POLL_PREFIXES)
    if g.get('user') is None:
        if is_poll:
            return jsonify({'status': 'error',
                            'message': 'Authentication required'}), 401
        return redirect(url_for('auth.login', next=request.path))
    if g.user['role'] != 'admin':
        if is_poll:
            return jsonify({'status': 'error',
                            'message': 'Administrator access required'}), 403
        abort(403)
    return None


# ============================================================ User Management

def _count_other_active_admins(conn, exclude_id):
    return conn.execute(
        "SELECT COUNT(*) FROM users "
        "WHERE role = 'admin' AND status = 'active' AND id != ?",
        (exclude_id,)
    ).fetchone()[0]


def _get_user_or_404(conn, uid):
    user = conn.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
    if user is None:
        conn.close()
        abort(404)
    return user


@admin.route('/users')
def users_page():
    conn = get_db()
    users = conn.execute(
        "SELECT * FROM users ORDER BY role = 'admin' DESC, username"
    ).fetchall()
    conn.close()
    stats = {
        'total':  len(users),
        'active': sum(1 for u in users if u['status'] == 'active'),
        'admins': sum(1 for u in users if u['role'] == 'admin'),
    }
    return render_template('admin_users.html', users=users, stats=stats)


@admin.route('/users/add', methods=['POST'])
def users_add():
    fullname = (request.form.get('fullname') or '').strip()
    username = (request.form.get('username') or '').strip()
    password = request.form.get('password') or ''
    role     = request.form.get('role') or 'user'

    if role not in ('admin', 'user'):
        role = 'user'
    if not fullname or not username or not password:
        flash('Full name, username and password are all required.', 'danger')
        return redirect(url_for('admin.users_page'))
    if len(password) < 6:
        flash('Password must be at least 6 characters long.', 'danger')
        return redirect(url_for('admin.users_page'))

    conn = get_db()
    try:
        conn.execute(
            "INSERT INTO users (fullname, username, password_hash, role) "
            "VALUES (?, ?, ?, ?)",
            (fullname, username, generate_password_hash(password), role)
        )
        conn.commit()
    except sqlite3.IntegrityError:
        conn.close()
        log_action('User Add', target=username, status='Failed',
                   details='Username already exists')
        flash(f'Username "{username}" is already taken.', 'danger')
        return redirect(url_for('admin.users_page'))
    conn.close()
    log_action('User Add', target=username, details=f'role={role}')
    flash(f'User "{username}" created successfully.', 'success')
    return redirect(url_for('admin.users_page'))


@admin.route('/users/<int:uid>/edit', methods=['POST'])
def users_edit(uid):
    fullname = (request.form.get('fullname') or '').strip()
    role     = request.form.get('role') or 'user'
    if role not in ('admin', 'user'):
        role = 'user'
    if not fullname:
        flash('Full name is required.', 'danger')
        return redirect(url_for('admin.users_page'))

    conn = get_db()
    user = _get_user_or_404(conn, uid)

    if uid == g.user['id']:
        # Administrators cannot change their own role (the form disables the
        # select for the own row; enforce it server-side as well).
        role = user['role']
    if (user['role'] == 'admin' and role != 'admin'
            and _count_other_active_admins(conn, uid) == 0):
        conn.close()
        flash('Cannot demote the last active administrator.', 'warning')
        return redirect(url_for('admin.users_page'))

    conn.execute("UPDATE users SET fullname = ?, role = ? WHERE id = ?",
                 (fullname, role, uid))
    conn.commit()
    conn.close()
    log_action('User Edit', target=user['username'],
               details=f'fullname={fullname}, role={role}')
    flash(f'User "{user["username"]}" updated.', 'success')
    return redirect(url_for('admin.users_page'))


@admin.route('/users/<int:uid>/reset-password', methods=['POST'])
def users_reset_password(uid):
    password = request.form.get('password') or ''
    if len(password) < 6:
        flash('Password must be at least 6 characters long.', 'danger')
        return redirect(url_for('admin.users_page'))

    conn = get_db()
    user = _get_user_or_404(conn, uid)
    conn.execute("UPDATE users SET password_hash = ? WHERE id = ?",
                 (generate_password_hash(password), uid))
    conn.commit()
    conn.close()
    log_action('User Password Reset', target=user['username'])
    flash(f'Password for "{user["username"]}" has been reset.', 'success')
    return redirect(url_for('admin.users_page'))


@admin.route('/users/<int:uid>/toggle-status', methods=['POST'])
def users_toggle_status(uid):
    conn = get_db()
    user = _get_user_or_404(conn, uid)

    if uid == g.user['id']:
        conn.close()
        flash('You cannot deactivate your own account.', 'warning')
        return redirect(url_for('admin.users_page'))

    new_status = 'inactive' if user['status'] == 'active' else 'active'
    if (new_status == 'inactive' and user['role'] == 'admin'
            and _count_other_active_admins(conn, uid) == 0):
        conn.close()
        flash('Cannot deactivate the last active administrator.', 'warning')
        return redirect(url_for('admin.users_page'))

    conn.execute("UPDATE users SET status = ? WHERE id = ?", (new_status, uid))
    conn.commit()
    conn.close()
    verb = 'deactivated' if new_status == 'inactive' else 'reactivated'
    log_action('User ' + ('Deactivate' if new_status == 'inactive' else 'Activate'),
               target=user['username'])
    flash(f'User "{user["username"]}" {verb}.', 'success')
    return redirect(url_for('admin.users_page'))


@admin.route('/users/<int:uid>/delete', methods=['POST'])
def users_delete(uid):
    conn = get_db()
    user = _get_user_or_404(conn, uid)

    if uid == g.user['id']:
        conn.close()
        flash('You cannot delete your own account.', 'warning')
        return redirect(url_for('admin.users_page'))
    if user['role'] == 'admin' and _count_other_active_admins(conn, uid) == 0:
        conn.close()
        flash('Cannot delete the last active administrator.', 'warning')
        return redirect(url_for('admin.users_page'))

    conn.execute("DELETE FROM users WHERE id = ?", (uid,))
    conn.commit()
    conn.close()
    log_action('User Delete', target=user['username'])
    flash(f'User "{user["username"]}" deleted.', 'success')
    return redirect(url_for('admin.users_page'))


# ========================================================= Dataset Management

def _dataset_or_404(key):
    if key not in ds.DATASETS:
        abort(404)
    return ds.DATASETS[key]


@admin.route('/datasets')
def datasets_page():
    # `stages` is a display-only view of what the import pipeline already did
    # (ds.pipeline_stages re-reads the stored summary; it computes nothing new
    # and writes nothing). Attached here rather than inside get_meta() so every
    # other consumer of the meta dict is untouched.
    # `snapshots` is the per-dataset backup listing (read-only; it only reads
    # backups/datasets/<key>/ and never writes). Keyed by dataset so a folder
    # that cannot be read reports itself unavailable without affecting the
    # other cards -- the shape forecast_active.comparison_summary() uses.
    snaps = dr.all_snapshots()
    # Is a pipeline holding the cross-process lock right now? Read from the
    # LOCK rather than from mlops._job on purpose: the lock is what actually
    # refuses an upload (dataset_import), and under uWSGI the job slot is
    # per-worker-process while the lock is not. Keying the button off anything
    # else would let it stay enabled for a run another worker started.
    #
    # The disabled button is a CONVENIENCE. The server-side refusal is the
    # guard, and it is tested as such.
    from app import pipeline_lock, pipeline_view
    lock_holder = pipeline_lock.status()
    views = pipeline_view.all_views()
    # One-click-undo banner after a removal. Both values are validated before
    # they reach the template: an unknown key or a snapshot that is not a real
    # snapshot for that dataset renders no banner at all.
    removed_key = request.args.get('removed')
    removed_snap = request.args.get('snapshot')
    if (removed_key not in ds.DATASETS
            or dr.snapshot_path(removed_key, removed_snap) is None):
        removed_key = removed_snap = None
    return render_template(
        'admin_datasets.html',
        removed_key=removed_key,
        removed_snapshot=removed_snap,
        removed_label=(ds.DATASETS[removed_key]['label']
                       if removed_key else None),
        datasets=[dict(m, stages=ds.pipeline_stages(m),
                       summary_current=ds.summary_describes_current_file(m),
                       # The pipeline's journey for this crop -- status line,
                       # the two Phase 3 stepper rows, conditional links. Built
                       # by the SAME function the pipeline-status endpoint
                       # returns, so the first paint and every JS repaint agree.
                       pipeline=views['crops'].get(m['key']),
                       snapshots=snaps.get(m['key']))
                  for m in ds.all_meta()],
        pipeline_running=views['running'],
        # The one-pipeline overview: strip, results of the last import, and
        # the dataset list (app/dataset_overview.py).
        ov=_overview(),
        weather=_weather_reference(),
        snapshots=snaps,
        restore_points=_restore_points(),
        pipeline_busy=lock_holder,
        pipeline_busy_note=(pipeline_lock.describe(lock_holder)
                            if lock_holder else None),
        # The model section (formerly ML Management): live console, scores,
        # version history and rollback.
        **_ml_context(),
        # The forecast section (formerly Forecast Model Management): each
        # crop's live forecast, why none was produced, and version history.
        forecasts=_forecasts_context())


def _overview():
    from app import dataset_overview
    try:
        return dataset_overview.build()
    except Exception:                                           # noqa: BLE001
        # The page must still render; the overview then shows nothing ran.
        return {'rows': [], 'steps': [], 'batch': None, 'running': False}


def _restore_points():
    from app import combined_dataset as cd
    try:
        return cd.restore_points()
    except Exception:                                           # noqa: BLE001
        return []


def _overview_html():
    """The two overview halves, rendered from the page's own template, for
    the live repaint while a pipeline runs."""
    from app import pipeline_lock
    holder = pipeline_lock.status()
    ctx = dict(ov=_overview(), snapshots=dr.all_snapshots(),
               pipeline_busy=holder,
               pipeline_busy_note=pipeline_lock.describe(holder) if holder else None)
    return {part: render_template('_ds_overview.html', ov_part=part, **ctx)
            for part in ('pipeline', 'files', 'datasets')}


@admin.route('/dataset-intelligence')
def dataset_intelligence_page():
    """Read-only Dataset Intelligence — a quality/readiness analysis report for
    each managed dataset. Renders only the shell + dataset chip selector; the
    per-dataset analysis is fetched client-side from the shared
    ``/datasets/<key>/profile`` JSON (see dataset_profile.get_profile). No write
    path, no model, no dataset mutation — mirrors datasets_page()."""
    return render_template('admin_dataset_intelligence.html',
                           datasets=ds.all_meta())


@admin.route('/datasets/pipeline-status')
def datasets_pipeline_status():
    """Read-only JSON: what the pipeline is doing for each crop.

    Polled by admin_datasets.js ONLY while a pipeline holds the lock, and read
    once more when it frees so each card settles into candidate-ready or
    blocked. Writes nothing and logs nothing -- consistent with dataset_status.

    Declared BEFORE /datasets/<key> so a reader need not know that Werkzeug
    ranks a static segment above a converter; a test pins that it routes here.
    """
    from flask import get_template_attribute
    from app import pipeline_view
    payload = pipeline_view.all_views()
    # The SAME Jinja macros the page used for its first paint, rendered here so
    # admin_datasets.js swaps markup in rather than building its own. Two
    # renderers of one card is how a first paint and a repaint start to
    # disagree; this keeps it to one.
    line = get_template_attribute('_ds_pipeline.html', 'pipe_line')
    stage = get_template_attribute('_ds_pipeline.html', 'pipe_stage')
    links = get_template_attribute('_ds_pipeline.html', 'pipe_links')
    outcomes = get_template_attribute('_ds_pipeline.html', 'pipe_outcomes')
    for key, view in payload['crops'].items():
        view['html'] = {
            'line': str(line(key, view)),
            'outcomes': str(outcomes(key, view)),
            'stages': ''.join(str(stage(st, extra=True))
                              for st in view['stages']),
            'links': str(links(key, view)),
        }
    try:
        payload['overview'] = _overview_html()
    except Exception:                                           # noqa: BLE001
        payload['overview'] = None
    return jsonify(payload)


@admin.route('/datasets/<key>')
def dataset_view(key):
    _dataset_or_404(key)
    per_page = 25
    page = max(request.args.get('page', 1, type=int), 1)
    search = (request.args.get('q') or '').strip()

    try:
        df = ds.read_df(key)
    except ds.DatasetError as exc:
        flash(str(exc), 'danger')
        return redirect(url_for('admin.datasets_page'))

    total_all = len(df)
    if search:
        mask = df.apply(
            lambda col: col.str.contains(search, case=False, regex=False))
        df = df[mask.any(axis=1)]

    total = len(df)
    total_pages = max(math.ceil(total / per_page), 1)
    page = min(page, total_pages)
    start = (page - 1) * per_page
    chunk = df.iloc[start:start + per_page]

    # Rows carry their absolute position in the CSV so edit/delete target the
    # right record even when a search filter is active.
    rows = [{'idx': int(i), 'values': list(r)}
            for i, r in zip(chunk.index, chunk.itertuples(index=False))]

    return render_template(
        'dataset_view.html',
        meta=ds.get_meta(key),
        columns=ds.DATASETS[key]['expected_columns'],
        rows=rows,
        page=page, total_pages=total_pages,
        total=total, total_all=total_all, search=search,
    )


def _backup_phrase(bak):
    """How to describe the snapshot a record-level mutation took.

    add/edit/delete all read the dataset before mutating it, so a missing file
    is already turned into a clear DatasetError long before backup() is reached
    — None here means only that the file vanished between that read and the
    snapshot. Rare, but the message must not name a file that does not exist.
    """
    return (f'A backup of the previous dataset was saved ({bak}).' if bak else
            'No backup was saved — the previous dataset file was not there to '
            'copy.')


@admin.route('/datasets/<key>/rows/add', methods=['POST'])
def dataset_row_add(key):
    _dataset_or_404(key)
    try:
        bak = ds.add_row(key, request.form)
    except ds.DatasetError as exc:
        log_action('Dataset Record Add', target=key, status='Failed',
                   details=str(exc))
        flash(str(exc), 'danger')
        return redirect(url_for('admin.dataset_view', key=key))
    log_action('Dataset Record Add', target=key, details=f'backup={bak}')
    flash(f'Record added. {_backup_phrase(bak)}', 'success')
    return redirect(url_for('admin.dataset_view', key=key))


@admin.route('/datasets/<key>/rows/<int:rid>/edit', methods=['POST'])
def dataset_row_edit(key, rid):
    _dataset_or_404(key)
    try:
        bak = ds.edit_row(key, rid, request.form)
    except ds.DatasetError as exc:
        log_action('Dataset Record Edit', target=f'{key}#{rid}',
                   status='Failed', details=str(exc))
        flash(str(exc), 'danger')
        return redirect(url_for('admin.dataset_view', key=key))
    log_action('Dataset Record Edit', target=f'{key}#{rid}',
               details=f'backup={bak}')
    flash(f'Record #{rid + 1} updated. {_backup_phrase(bak)}', 'success')
    return redirect(url_for('admin.dataset_view', key=key,
                            page=request.args.get('page', 1)))


@admin.route('/datasets/<key>/rows/<int:rid>/delete', methods=['POST'])
def dataset_row_delete(key, rid):
    _dataset_or_404(key)
    try:
        bak = ds.delete_row(key, rid)
    except ds.DatasetError as exc:
        log_action('Dataset Record Delete', target=f'{key}#{rid}',
                   status='Failed', details=str(exc))
        flash(str(exc), 'danger')
        return redirect(url_for('admin.dataset_view', key=key))
    log_action('Dataset Record Delete', target=f'{key}#{rid}',
               details=f'backup={bak}')
    flash(f'Record #{rid + 1} deleted. {_backup_phrase(bak)}', 'success')
    return redirect(url_for('admin.dataset_view', key=key,
                            page=request.args.get('page', 1)))


@admin.route('/datasets/<key>/preview', methods=['POST'])
def dataset_preview(key):
    """Dry run: what an import of this file WOULD do. Writes nothing.

    Deliberately separate from dataset_import, and deliberately harmless:
    ds.preview_import takes no pipeline lock, writes no backup, no dataset, no
    state file and no rejected-rows report. Checking a file is not a mutation,
    so it neither waits for a running pipeline nor blocks one -- and the moment
    someone most wants to check a file is while a run is in flight.

    Answers JSON in every outcome, including a refusal, because the browser
    asks for it with fetch().
    """
    _dataset_or_404(key)
    file = request.files.get('file')
    if file is None or file.filename == '':
        return jsonify({'ok': False, 'stage': 'no_file',
                        'error': 'Please choose a CSV file to check.'}), 400
    try:
        result = ds.preview_import(key, file)
    except ds.DatasetError as exc:
        return jsonify({'ok': False, 'stage': 'refused', 'error': str(exc)})
    except Exception as exc:                                    # noqa: BLE001
        return jsonify({'ok': False, 'stage': 'error',
                        'error': 'The file could not be checked (%s).' % exc})
    # A dry run is not an action on the dataset, so it writes no audit row --
    # audit records what CHANGED, and nothing did.
    return jsonify(result)


def _picked_files():
    from app import combined_dataset as cd
    files = [f for f in request.files.getlist('files') if f and f.filename]
    return [cd.Upload.from_storage(f) for f in files]


@admin.route('/datasets/import-all/check', methods=['POST'])
def datasets_import_all_check():
    """Dry run of importing the dataset: rows per crop, what would be kept or
    rejected, and which crops would be CLEARED because the file has none of
    their rows. Writes nothing, takes no lock."""
    from app import combined_dataset as cd
    try:
        return jsonify(cd.check(_picked_files()))
    except Exception as exc:                                    # noqa: BLE001
        return jsonify({'ok': False, 'crops': [], 'will_clear': [], 'unknown': [],
                        'errors': ['The files could not be checked (%s).' % exc]})


def _start_chain(keys, token, trigger=None):
    """Retrain these crops one after another under `token`. (ok, message)."""
    from app import mlops
    tasks = ['train_%s' % ds.TRACK_OF[k] for k in keys if k in ds.TRACK_OF]
    if not tasks:
        return False, None
    ok, why = mlops.start_task(tasks[0], g.user['username'], candidate=True,
                               lock_token=token, trigger=trigger, then=tasks[1:])
    names = ', '.join(t.split('_', 1)[1].title() for t in tasks)
    if ok:
        log_action('Pipeline Auto-Start', target=','.join(tasks),
                   details=('triggered by %s' % (trigger or 'an import'))[:900])
        if len(tasks) == 1:
            return True, ('Training started automatically for %s — the new model '
                          'and forecast go live on their own when it finishes.' % names)
        return True, ('Training started automatically for %s, one after another '
                      '— each new model and forecast goes live on its own when it '
                      'finishes.' % names)
    log_action('Pipeline Auto-Start', target=','.join(tasks), status='Failed',
               details=why[:900])
    return False, ('Training could not start: %s Use "Retrain now" once the '
                   'problem is resolved.' % why)


def _take_lock(purpose):
    from app import pipeline_lock
    try:
        return pipeline_lock.acquire(purpose, crop='rice', owner=g.user['username']), None
    except pipeline_lock.PipelineBusy as exc:
        return None, str(exc)


@admin.route('/datasets/import-all', methods=['POST'])
def datasets_import_all():
    """Import THE dataset: the file(s) replace the whole dataset.

    Crops with rows are validated, cleaned and prepared as before; crops with
    none are cleared with their model and forecast. Everything is checked
    first (any problem refuses before a byte is written), a restore point is
    recorded, and the crops that changed retrain one after another under ONE
    pipeline lock -- the same automated pipeline as always.
    """
    from app import combined_dataset as cd, dataset_overview, pipeline_lock
    back = redirect(url_for('admin.datasets_page'))
    uploads = _picked_files()
    checked = cd.check(uploads)
    if not checked['ok']:
        problems = list(checked['errors']) + [
            '%s: %s' % (c['label'], c.get('error')) for c in checked['crops'] if not c['ok']]
        log_action('CSV Import', target='dataset', status='Failed',
                   details=('refused before writing: ' + ' | '.join(problems))[:900])
        flash('Nothing was imported — please fix this first: ' + ' '.join(problems),
              'danger')
        return back
    token, busy = _take_lock('import')
    if busy:
        log_action('CSV Import', target='dataset', status='Failed',
                   details=('refused: %s' % busy)[:900])
        flash(busy, 'warning')
        return back
    handed_over = False
    try:
        res = cd.import_files(uploads, g.user['username'], token)
        if res['errors'] and not res['imported']:
            flash('Nothing was imported — ' + ' '.join(res['errors']), 'danger')
            return back
        dataset_overview.record_dataset_import(res, [u.filename for u in uploads],
                                               g.user['username'])
        for key, s in res['imported'].items():
            log_action('CSV Import', target=key,
                       details=(f"dataset import of {', '.join(u.filename for u in uploads)}: "
                                f"{s['final_row_count']} imported, {s['rows_corrected']} cleaned, "
                                f"{s['duplicates_removed']} duplicates removed, "
                                f"{s['rows_rejected']} rejected, backup={s.get('backup') or '(none)'}")[:900])
        for key in res['cleared']:
            log_action('Dataset Removed', target=key,
                       details='cleared: the imported dataset has no %s rows' % key)
        parts = ['%s %s rows' % (cd.CROP_NAME[k], '{:,}'.format(s['final_row_count']))
                 for k, s in res['imported'].items()]
        msg = 'Dataset imported — ' + ', '.join(parts) + '.'
        if res['cleared']:
            msg += (' No rows for %s, so %s cleared (a backup was kept).'
                    % (', '.join(cd.CROP_NAME[k] for k in res['cleared']),
                       'it was' if len(res['cleared']) == 1 else 'they were'))
        if res['failed']:
            msg += ' Problems: ' + '; '.join(res['failed']) + '.'
        ok, train_msg = _start_chain(list(res['imported']), token)
        handed_over = ok
        flash(msg + (' ' + train_msg if train_msg else ''),
              'success' if ok and not res['failed'] else 'warning')
        return back
    finally:
        if token and not handed_over:
            pipeline_lock.release(token)


@admin.route('/datasets/remove-all', methods=['POST'])
def datasets_remove_all():
    """Remove THE dataset: every crop's data, model and forecast, in one go,
    after recording a restore point."""
    from app import combined_dataset as cd, pipeline_lock
    back = redirect(url_for('admin.datasets_page'))
    if not _confirmed():
        log_action('Dataset Removed', target='dataset', status='Failed', details='not confirmed')
        flash(NOT_CONFIRMED, 'danger')
        return back
    token, busy = _take_lock('dataset_remove')
    if busy:
        flash(busy, 'warning')
        return back
    try:
        ok, message, point = cd.remove_all(g.user['username'], token)
    finally:
        pipeline_lock.release(token)
    log_action('Dataset Removed', target='dataset', status='Success' if ok else 'Failed',
               details=message[:900])
    flash(message, 'warning' if ok else 'danger')
    return back


@admin.route('/datasets/restore-point', methods=['POST'])
def datasets_restore_point():
    """Put the whole dataset back as it was at a restore point, then retrain
    the crops that came back."""
    from app import combined_dataset as cd, pipeline_lock
    from app import pipeline_runs as pr
    back = redirect(url_for('admin.datasets_page'))
    point_id = (request.form.get('point') or '').strip()
    token, busy = _take_lock('dataset_restore')
    if busy:
        flash(busy, 'warning')
        return back
    handed_over = False
    try:
        ok, message, restored = cd.restore(point_id, g.user['username'], token)
        log_action('Dataset Restore', target='dataset', status='Success' if ok else 'Failed',
                   details=('point=%s: %s' % (point_id, message))[:900])
        started, train_msg = _start_chain(restored, token, trigger=pr.TRIGGER_RESTORE)
        handed_over = started
        flash(message + (' ' + train_msg if train_msg else ''),
              'success' if ok else 'danger')
        return back
    finally:
        if token and not handed_over:
            pipeline_lock.release(token)


def _weather_reference():
    """What the built-in NASA weather reference holds, for the import card."""
    try:
        from app import weather_reference as wr
        cov = wr.coverage()
    except Exception:                                           # noqa: BLE001
        return {'available': False}
    if cov.get('available'):
        cov['first_label'] = cov['first_day'].strftime('%d %b %Y')
        cov['last_label'] = cov['last_day'].strftime('%d %b %Y')
        # 'Oct 8, 2026' from the stored '2026-10-08 10:26'.
        from datetime import datetime as _dt
        try:
            d = _dt.strptime(str(cov.get('updated_at')), '%Y-%m-%d %H:%M')
            cov['updated_label'] = '%s %d, %d' % (d.strftime('%b'), d.day, d.year)
        except ValueError:
            cov['updated_label'] = None
    return cov


@admin.route('/weather/update', methods=['POST'])
def weather_update():
    """Download the newest days of NASA POWER weather for Balanga."""
    from app import weather_reference as wr
    res = wr.update_from_nasa(username=g.user['username'])
    log_action('Weather Update', target='weather reference',
               status='Success' if res['ok'] else 'Failed', details=res['message'][:900])
    flash(('Weather reference: ' + res['message']) if res['ok'] else
          ('The weather could not be updated from NASA: %s Nothing was changed. You can '
           'download the file from the NASA POWER website and use Load NASA file.'
           % res['message']), 'success' if res['ok'] else 'warning')
    return redirect(url_for('admin.datasets_page'))


@admin.route('/weather/load', methods=['POST'])
def weather_load():
    """Add a daily CSV downloaded from the NASA POWER website."""
    import tempfile
    from app import weather_reference as wr
    up = request.files.get('file')
    if not up or not up.filename:
        flash('Choose the CSV file you downloaded from NASA POWER.', 'warning')
        return redirect(url_for('admin.datasets_page'))
    fd, tmp = tempfile.mkstemp(suffix='.csv')
    os.close(fd)
    try:
        up.save(tmp)
        msg = wr.load_file(tmp, username=g.user['username'])
        ok = True
    except (wr.WeatherReferenceError, ValueError, KeyError, UnicodeDecodeError) as exc:
        ok, msg = False, str(exc) or 'The file could not be read.'
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
    log_action('Weather Update', target='weather reference', status='Success' if ok else 'Failed',
               details=('file %s: %s' % (up.filename, msg))[:900])
    flash(('Weather reference: ' + msg) if ok else
          ('That file was not added: %s Nothing was changed.' % msg),
          'success' if ok else 'warning')
    return redirect(url_for('admin.datasets_page'))


@admin.route('/datasets/export-all')
def datasets_export_all():
    """The whole dataset as one CSV, in the same format Import reads."""
    from app import combined_dataset as cd
    stamp = datetime.now().strftime('%Y%m%d')
    return Response(cd.export_csv(), mimetype='text/csv',
                    headers={'Content-Disposition':
                             'attachment; filename="PestDSS_dataset_%s.csv"' % stamp})


@admin.route('/datasets/template.csv')
def datasets_template():
    from app import combined_dataset as cd
    return Response(cd.template_csv(), mimetype='text/csv',
                    headers={'Content-Disposition':
                             'attachment; filename="PestDSS_dataset_template.csv"'})


@admin.route('/datasets/rejected-all/<path:filename>')
def datasets_rejected_all(filename):
    """The rejected-rows report of one dataset import."""
    from app import combined_dataset as cd
    path = cd.report_path(filename)
    if not path:
        abort(404)
    return send_file(path, mimetype='text/csv', as_attachment=True,
                     download_name=os.path.basename(path))


@admin.route('/datasets/<key>/restore', methods=['POST'])
def dataset_restore(key):
    """Restore one snapshot over the live dataset file.

    Admin-only via the blueprint's before_request guard (_require_admin), like
    every other route here -- no decorator. The heavy lifting, including taking
    a backup of the CURRENT file first so this is undoable, lives in
    app/dataset_restore.py.
    """
    _dataset_or_404(key)
    name = (request.form.get('snapshot') or '').strip()

    # A crop dataset's restore runs the same automated pipeline an import does:
    # ONE lock, taken here, held across the restore and handed to the training
    # run -- see dataset_import for why one lock and not two. Restoring a crop
    # used to leave its model to be retrained by hand; with the removal cascade
    # taking the model and forecast down with the dataset, that left the crop
    # with nothing serving predictions until someone went and fixed it.
    from app import mlops, pipeline_lock
    token = None
    if key in pipeline_lock.LOCKED_DATASETS:
        try:
            token = pipeline_lock.acquire('dataset_restore', crop=key,
                                          owner=g.user['username'])
        except pipeline_lock.PipelineBusy as exc:
            log_action('Dataset Restore', target=key, status='Failed',
                       details=('refused: %s' % exc)[:900])
            flash(str(exc), 'warning')
            return redirect(url_for('admin.datasets_page'))

    handed_over = False
    try:
        ok, message = dr.restore(key, name, lock_token=token)
        if not ok:
            log_action('Dataset Restore', target=key, status='Failed',
                       details=f'snapshot={name or "(none)"}: {message}')
            flash(message, 'danger')
            return redirect(url_for('admin.datasets_page'))
        log_action('Dataset Restore', target=key, details=f'snapshot={name}')

        track = ds.TRACK_OF.get(key)
        if not track:
            flash(message, 'success')             # weather: nothing to train
            return redirect(url_for('admin.datasets_page'))

        from app import pipeline_runs as pr
        task = 'train_%s' % track
        started, msg = mlops.start_task(task, g.user['username'],
                                        candidate=True, lock_token=token,
                                        trigger=pr.TRIGGER_RESTORE)
        if started:
            handed_over = True
            log_action('Pipeline Auto-Start', target=task,
                       details=('triggered by a %s restore of %s'
                                % (key, name))[:900])
            flash(message + ' Training started automatically — the new model '
                  'and forecast go live on their own when it finishes.',
                  'success')
        else:
            # Never undoes the restore: the file is back and verified. Same
            # rule as an import whose training cannot start.
            log_action('Pipeline Auto-Start', target=task, status='Failed',
                       details=msg[:900])
            flash(message + f' Training could not start: {msg}', 'warning')
        return redirect(url_for('admin.datasets_page'))
    finally:
        if token and not handed_over:
            pipeline_lock.release(token)


#: Every destructive dialog (remove a dataset, clear predictions, delete a
#: model version, restore the database) posts this hidden field when its red
#: button is pressed. It replaced the old "type the name to confirm" box
#: (post-defense request: confirm with one click, don't type). A POST without
#: it -- a stray or hand-made request that never went through the dialog --
#: changes nothing.
CONFIRM_FIELD = 'confirmed'
NOT_CONFIRMED = 'The action was not confirmed. Nothing was changed.'


def _confirmed():
    return (request.form.get(CONFIRM_FIELD) or '').strip().lower() == 'yes'


@admin.route('/datasets/<key>/remove', methods=['POST'])
def dataset_remove(key):
    """Remove the live dataset file, after snapshotting it.

    Admin-only via the blueprint's before_request guard, like every other route
    here. Only a POST from the confirmation dialog (carrying CONFIRM_FIELD) is
    acted on.
    """
    meta = _dataset_or_404(key)
    if not _confirmed():
        log_action('Dataset Removed', target=key, status='Failed',
                   details='not confirmed')
        flash(NOT_CONFIRMED, 'danger')
        return redirect(url_for('admin.datasets_page'))

    # For a crop dataset this also removes the crop's deployed model and its
    # active forecast (dataset_restore.remove_with_dependents). Each part keeps
    # its own audit row: dataset and model here, the forecast in forecast_ops.
    ok, message, result = dr.remove_with_dependents(key, g.user['username'])
    snapshot = result['snapshot']
    if snapshot is None:
        log_action('Dataset Removed', target=key, status='Failed',
                   details=message[:900])
        flash(message, 'danger')
        return redirect(url_for('admin.datasets_page'))
    log_action('Dataset Removed', target=key, details=f'snapshot={snapshot}')
    if result['model'] is not None:
        _log_model_removal(result['model']['track'], result['model']['ok'],
                           result['model']['message'], result['model']['info'])
    flash(message, 'warning' if ok else 'danger')
    # The banner offers one-click restore of the snapshot just taken.
    return redirect(url_for('admin.datasets_page',
                            removed=key, snapshot=snapshot))


@admin.route('/datasets/<key>/import', methods=['POST'])
def dataset_import(key):
    """Import a CSV and, for a crop dataset, start its training pipeline.

    THE WHOLE IMPORT RUNS INSIDE ONE PIPELINE LOCK, taken before a single byte
    is parsed and handed to the training run at the end. One lock across both
    phases, not two: releasing after the import and re-acquiring for training
    would open a window in which another import, a record edit or a manual
    Train could land between them — and the model would then be trained on a
    file nobody had reviewed.

    Taken for CROP datasets only. Weather is exempt from the lock by design
    (pipeline_lock.LOCKED_DATASETS) because it feeds no model, and it starts no
    training either, so locking it would only serialise it against runs it
    cannot affect.

    A failure to START TRAINING never undoes the import. The rows are committed,
    verified and backed up by then; throwing them away because an interpreter
    could not be resolved would destroy good work to tidy up after a separate
    problem. The flash says both halves plainly instead.
    """
    _dataset_or_404(key)
    file = request.files.get('file')
    if file is None or file.filename == '':
        flash('Please choose a CSV file to import.', 'warning')
        return redirect(url_for('admin.datasets_page'))

    from app import mlops, pipeline_lock
    token = None
    if key in pipeline_lock.LOCKED_DATASETS:
        try:
            token = pipeline_lock.acquire('import', crop=key,
                                          owner=g.user['username'])
        except pipeline_lock.PipelineBusy as exc:
            # Refused BEFORE the upload is read, so nothing was written and
            # there is nothing to undo.
            log_action('CSV Import', target=key, status='Failed',
                       details=('refused: %s' % exc)[:900])
            flash(str(exc), 'warning')
            return redirect(url_for('admin.datasets_page'))

    # `handed_over` tracks OWNERSHIP of that lock. Once start_task accepts it,
    # the training worker releases it when the run ends; until then it is ours,
    # and the finally below must give it back on every path out of here --
    # including an exception, which would otherwise leave the lock held for the
    # full staleness window and refuse every write in the app meanwhile.
    handed_over = False
    try:
        try:
            summary = ds.prepare_import(key, file, lock_token=token)
        except ds.DatasetError as exc:
            log_action('CSV Import', target=key, status='Failed',
                       details=str(exc))
            flash(str(exc), 'danger')
            return redirect(url_for('admin.datasets_page'))

        if not summary.get('committed'):
            log_action('CSV Import', target=key, status='Failed',
                       details=(f"{summary['uploaded_rows']} uploaded, 0 valid, "
                                f"{summary['rows_rejected']} rejected"))
            flash(f"Import rejected — no valid rows survived validation. "
                  f"{summary['uploaded_rows']} uploaded, {summary['rows_rejected']} "
                  f"rejected. Open the dataset to download the rejected-rows report.",
                  'danger')
            return redirect(url_for('admin.datasets_page'))

        # An import into a REMOVED dataset has no previous version to snapshot, so
        # datasets.backup() returns None (see its docstring). Both the audit line and
        # the flash must say that plainly instead of naming a file that was never
        # written — a "backed up as None" would send an administrator hunting for a
        # snapshot that does not exist at exactly the moment they need one.
        backed_up = summary.get('backup')
        from app import dataset_overview
        dataset_overview.record_import(key, file.filename, summary,
                                       g.user['username'])
        log_action('CSV Import', target=key,
                   details=(f"{summary['final_row_count']} imported, "
                            f"{summary['rows_corrected']} cleaned, "
                            f"{summary['duplicates_removed']} duplicates removed, "
                            f"{summary['rows_rejected']} rejected, "
                            f"backup={backed_up or '(none — dataset was absent)'}, "
                            f"status={summary['status']}"))
        backup_note = (f' Previous version backed up as {backed_up}.' if backed_up
                       else ' There was no previous version to back up — the '
                            'dataset file was absent, and this import puts the '
                            'dataset back in use.')
        base = (f"Dataset prepared: {summary['final_row_count']} valid records "
                f"saved ({summary['rows_rejected']} rejected, "
                f"{summary['duplicates_removed']} duplicates removed)."
                f"{backup_note}")

        track = ds.TRACK_OF.get(key)
        if not track:
            # Weather: feeds no model, so there is nothing to train.
            flash(base, 'success')
            return redirect(url_for('admin.datasets_page'))

        task = 'train_%s' % track
        ok, msg = mlops.start_task(task, g.user['username'], candidate=True,
                                   lock_token=token)
        if ok:
            handed_over = True
            log_action('Pipeline Auto-Start', target=task,
                       details=('triggered by a %s import of %d rows'
                                % (key, summary['final_row_count']))[:900])
            flash(base + ' Training started automatically — the new model and '
                         'forecast go live on their own when it finishes.',
                  'success')
        else:
            log_action('Pipeline Auto-Start', target=task, status='Failed',
                       details=msg[:900])
            flash(base + f' Training could not start: {msg} The import itself '
                         f'is complete — import or restore the dataset again '
                         f'once the problem is resolved.', 'warning')
        return redirect(url_for('admin.datasets_page'))
    finally:
        if token and not handed_over:
            pipeline_lock.release(token)


@admin.route('/datasets/<key>/retrain', methods=['POST'])
def dataset_retrain(key):
    """"Retrain now" on a crop dataset's card: the same automated pipeline an
    import runs -- train, go live, forecast -- for a dataset whose records were
    edited since its model was trained.

    Imports and restores start the pipeline themselves; editing individual rows
    does not, because each save would otherwise start a multi-minute run and
    lock the dataset against the next edit. The button appears only when the
    dataset has changed since training (datasets status 'Ready to Retrain').

    ONE lock, taken here and handed to the run -- the same handover as
    dataset_import, so it chains the forecast phase the way an import does.
    """
    _dataset_or_404(key)
    track = ds.TRACK_OF.get(key)
    if not track:
        abort(404)                   # weather feeds no model
    from app import mlops, pipeline_lock
    from app import pipeline_runs as pr
    try:
        token = pipeline_lock.acquire('train', crop=key,
                                      owner=g.user['username'])
    except pipeline_lock.PipelineBusy as exc:
        flash(str(exc), 'warning')
        return redirect(url_for('admin.datasets_page'))
    handed_over = False
    try:
        task = 'train_%s' % track
        ok, msg = mlops.start_task(task, g.user['username'], candidate=True,
                                   lock_token=token,
                                   trigger=pr.TRIGGER_RETRAIN)
        if ok:
            handed_over = True
            log_action('Pipeline Auto-Start', target=task,
                       details='Retrain now on the %s dataset' % key)
            flash('Training started — the new model and forecast go live on '
                  'their own when it finishes.', 'success')
        else:
            log_action('Pipeline Auto-Start', target=task, status='Failed',
                       details=msg[:900])
            flash('Training could not start: %s' % msg, 'warning')
        return redirect(url_for('admin.datasets_page'))
    finally:
        if not handed_over:
            pipeline_lock.release(token)


@admin.route('/datasets/<key>/rejected/<filename>')
def dataset_rejected(key, filename):
    """Download the rejected-rows report from the last import of a dataset."""
    _dataset_or_404(key)
    full = ds.rejected_path(key, filename)
    if full is None:
        abort(404)
    log_action('Rejected Rows Download', target=key)
    return send_file(full, as_attachment=True,
                     download_name=os.path.basename(full), mimetype='text/csv')


@admin.route('/datasets/<key>/status')
def dataset_status(key):
    """JSON status for no-reload refresh of the Dataset Management cards."""
    _dataset_or_404(key)
    meta = ds.get_meta(key)
    return jsonify({'key': key, 'status': meta['status'],
                    'records': meta['records'], 'modified': meta['modified'],
                    'rejected_file': meta['rejected_file'],
                    'summary': meta['last_summary']})


@admin.route('/datasets/<key>/profile')
def dataset_profile(key):
    """Read-only Dataset Intelligence payload (profile, quality, coverage,
    statistics, column dictionary) for the collapsible panel on the Dataset
    Management page. Computed dynamically from the file on disk and cached by
    its fingerprint; no audit write — consistent with dataset_status."""
    _dataset_or_404(key)
    from app import dataset_profile as dp
    return jsonify(dp.get_profile(key))


@admin.route('/datasets/<key>/export')
def dataset_export(key):
    meta = _dataset_or_404(key)
    if not os.path.exists(meta['path']):
        abort(404)
    log_action('CSV Export', target=key)
    return send_file(meta['path'], as_attachment=True,
                     download_name=os.path.basename(meta['path']),
                     mimetype='text/csv')


# =================================================== Data Understanding (EDA)
# CRISP-DM Phase 2. A read-only, dynamically-computed exploration of all four
# managed datasets. It never mutates a file, calls prepare(), touches a model or
# writes to the database — it only READS the CSVs (see app/eda_analysis.py).

# EDA section registry: (anchor, number, icon, title).
#
# In PYTHON, not in the template, because two pages need it now -- Data
# Understanding and the per-candidate EDA snapshot -- and a Jinja {% include %}
# cannot export a {% set %} back to its parent. A template-side copy in each
# page is exactly the drift this avoids: static/js/eda_dashboard.js keys its
# renderers on these anchors, so the JS, the jump-nav and the section shells
# have to agree.
_EDA_SECTIONS = [
    ('overview', 1, 'bi-clipboard-data', 'Dataset Snapshot'),
    ('descriptive', 2, 'bi-table', 'Descriptive Statistics'),
    ('distribution', 3, 'bi-bar-chart', 'Feature Distributions'),
    ('correlation', 4, 'bi-grid-3x3', 'Correlation Analysis'),
    ('outliers', 5, 'bi-exclamation-diamond', 'Outlier Analysis'),
    ('class_balance', 6, 'bi-pie-chart', 'Class Distribution'),
    ('seasonal', 7, 'bi-cloud-sun', 'Seasonal Analysis'),
    ('crop_specific', 8, 'bi-flower1', 'Crop-Specific Analysis'),
    ('relationships', 9, 'bi-diagram-3', 'Feature Relationships'),
    ('leakage', 10, 'bi-shield-exclamation', 'Data Leakage Screening'),
    ('insights', 11, 'bi-lightbulb', 'Research Insights'),
]

#: Section anchor -> Information Popover help key (see app/help_registry.py).
_EDA_HELP = {'descriptive': 'descriptive_statistics', 'distribution': 'distribution',
             'correlation': 'correlation', 'outliers': 'outliers',
             'class_balance': 'class_balance', 'leakage': 'data_leakage'}

#: Sections expanded on first paint; the rest stay collapsed to keep the first
#: screen calm.
_EDA_OPEN = ['overview', 'descriptive', 'insights']


def _eda_context():
    """The three variables _eda_shells.html needs, for any page including it."""
    return {'eda_sections': _EDA_SECTIONS, 'eda_help': _EDA_HELP,
            'eda_open': _EDA_OPEN}


@admin.route('/eda')
def eda_page():
    """The interactive Data Understanding module (admin-only via the blueprint
    guard). The shell only; charts are drawn client-side from the JSON route."""
    return render_template('admin_eda.html', datasets=ds.all_meta(),
                           **_eda_context())


@admin.route('/eda/<key>/data')
def eda_data(key):
    """JSON payload of the fourteen EDA sections for one dataset. Computed
    dynamically and cached by dataset fingerprint (no audit write — read-only,
    consistent with dataset_profile / dataset_status)."""
    _dataset_or_404(key)
    from app import eda_analysis
    return jsonify(eda_analysis.get_eda(key))


# ============================================= Data Preparation (CRISP-DM P3)
# Read-only, admin-only. Exposes and explains the EXISTING preparation pipeline
# (validation, cleaning, feature engineering, selection, target, readiness,
# lineage). It never mutates: the "Prepare"/"Retrain" buttons on the page
# deep-link to the existing Dataset Management / ML Management routes, which keep
# all their confirmation, authorization, fingerprint and audit behaviour.

@admin.route('/data-preparation')
def data_preparation_page():
    """The interactive Data Preparation & Feature Engineering module."""
    return render_template('admin_data_preparation.html', datasets=ds.all_meta())


@admin.route('/data-preparation/<key>/data')
def data_preparation_data(key):
    """JSON payload of the sixteen Data-Preparation sections for one dataset.
    Computed dynamically and cached by the combined dataset fingerprints + active
    model versions (no audit write — read-only)."""
    _dataset_or_404(key)
    from app import data_preparation_analysis
    return jsonify(data_preparation_analysis.get_preparation(key))


# ============================================ Model Understanding (CRISP-DM P4)
# Read-only, admin-only. Explains the EXISTING trained models (how built, why the
# algorithm, how trained/evaluated, reliability, limitations) by reading the
# metric reports the pipeline already produced. It NEVER trains, retrains, loads
# or scores a model, recomputes an existing metric, or writes to models/data/DB.
# The ML Management execution console (training runner) is untouched.

_MU_TRACKS = ('rice', 'mango', 'eggplant')


def _algo_badge(a):
    """Compact algorithm label for a badge, from a track_algorithms() result.

    `combined` is prose ("Decision Tree (pest) + Random Forest (severity)") and
    reads badly inside a small badge, so a hybrid collapses to "A + B" here.
    Shared by Model Understanding and ML Management so both stay identical.
    """
    if a['uniform']:
        return a['pest'] or a['combined']
    if a['pest'] and a['severity']:
        return f"{a['pest']} + {a['severity']}"
    return a['combined']


@admin.route('/model-understanding')
def model_understanding_page():
    """The interactive Model Understanding module (admin-only via the guard)."""
    # Compact algorithm badge per track, read LIVE from the deployed estimators
    # (single source of truth) so the switcher never shows a stale label. Rice is
    # a hybrid ("Decision Tree + Random Forest"); the crops are "Random Forest".
    from app import model_metadata
    mu_badges = {tk: _algo_badge(model_metadata.track_algorithms(tk))
                 for tk in _MU_TRACKS}
    # This page explains models from their stored metric reports. A removal
    # deletes those reports along with the models, so the affected track's
    # sections empty out; the banner names which and why rather than leaving
    # the reader to infer it from blank panels.
    from app import model_removal
    return render_template('admin_model_understanding.html', mu_badges=mu_badges,
                           removal=model_removal.all_states())


@admin.route('/model-understanding/<track>/data')
def model_understanding_data(track):
    """JSON payload of the sixteen Model-Understanding sections for one model
    track (rice|mango|eggplant). Cached by active versions + model-file mtimes;
    no audit write (read-only)."""
    if track not in _MU_TRACKS:
        abort(404)
    from app import model_analysis
    return jsonify(model_analysis.get_model_understanding(track))


@admin.route('/model-understanding/figure/<name>')
def model_understanding_figure(name):
    """Serve one pre-rendered comparison figure from comparison_output/ (read-only;
    suffix + path-containment checked, mirroring ml_eda_artifact)."""
    from app import mlops
    comp_dir = os.path.join(mlops.BASE_DIR, 'comparison_output')
    safe = secure_filename(name)
    full = os.path.join(comp_dir, safe)
    if (not safe.lower().endswith('.png')
            or os.path.dirname(os.path.abspath(full)) != os.path.abspath(comp_dir)
            or not os.path.exists(full)):
        abort(404)
    return send_file(full, mimetype='image/png', max_age=0)


@admin.route('/model-understanding/<track>/export/<kind>')
def model_understanding_export(track, kind):
    """Download a Markdown / CSV report generated from the already-computed
    metrics (no model is regenerated)."""
    if track not in _MU_TRACKS or kind not in ('summary', 'evaluation', 'training', 'metrics_csv'):
        abort(404)
    from app import model_analysis
    result = model_analysis.export_report(track, kind)
    if result is None:
        abort(404)
    filename, mimetype, text = result
    log_action('Model Report Export', target=f'{track}/{kind}')
    tmp = os.path.join(tempfile.gettempdir(), filename)
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(text)
    return send_file(tmp, mimetype=mimetype, as_attachment=True,
                     download_name=filename, max_age=0)


# ========================================= Prediction Intelligence (CRISP-DM P5)
# Read-only, admin-only. Explains the EXISTING stored predictions ("why did the
# model predict this?") by reusing the project's own pure explanation/advice
# generators + the stored model metrics + the prepared training data. It NEVER
# trains, re-runs a model, or modifies a prediction/dataset/model/DB (the export
# route logs one audit row by design).

# ===================================================== Clear Predictions (P5b)
# Destructive, admin-only, and scoped to ONE crop. Modelled on dataset_remove /
# ml_remove_models so the three read as one convention: one-click confirmation
# enforced server-side, the safety copy verified before anything is deleted,
# and one audit action string with `status` carrying success or failure.
#
# It differs from those two in one respect, deliberately: there is NO restore
# path. The export is the only copy, and the confirmation screen says so.

@admin.route('/predictions')
def predictions_page():
    """Clearable prediction scopes, built from the data (SELECT DISTINCT)."""
    from app import prediction_clear as pc
    return render_template('admin_predictions.html', scopes=pc.scopes())


@admin.route('/predictions/<crop>/clear', methods=['POST'])
def predictions_clear(crop):
    """Export, verify, then delete every saved prediction for one crop.

    Only a POST from the confirmation dialog (carrying CONFIRM_FIELD) is acted
    on -- the same guard as dataset_remove and ml_delete_version.

    Every non-happy path writes a Failed audit row through log_action. That is
    not belt-and-braces: prediction_clear.clear() writes its success audit row
    INSIDE the delete transaction, so a rollback destroys that row along with
    the delete, and this is then the only trace the attempt ever happened.
    """
    from app import prediction_clear as pc

    if pc.scope(crop) is None:
        abort(404)

    if not _confirmed():
        log_action(pc.AUDIT_ACTION, target=crop, status='Failed',
                   details='not confirmed')
        flash(NOT_CONFIRMED, 'danger')
        return redirect(url_for('admin.predictions_page'))

    expected = request.form.get('expected_rows')
    ok, message, info = pc.clear(crop, username=g.user['username'],
                                 expected_rows=expected)

    if not ok:
        log_action(pc.AUDIT_ACTION, target=crop, status='Failed',
                   details=('%s | export=%s' % (message, info.get('export'))
                            if info.get('export') else message)[:900])
        flash(message, 'danger')
        return redirect(url_for('admin.predictions_page'))

    # The success audit row was already written inside the transaction.
    flash(message, 'warning')
    return redirect(url_for('admin.predictions_page',
                            cleared=crop, rows=info['rows'],
                            export=info['export'], sha256=info['sha256']))


# ======================================= Prediction Intelligence (Phase 5)
@admin.route('/prediction-intelligence')
def prediction_intelligence_page():
    """The interactive Prediction Intelligence module (admin-only via the guard)."""
    return render_template('admin_prediction_intelligence.html')


@admin.route('/prediction-intelligence/list')
def prediction_intelligence_list():
    """JSON list of recent predictions for the selector (optional ?q= search)."""
    from app import prediction_analysis
    q = request.args.get('q')
    return jsonify(prediction_analysis.list_predictions(q=q, limit=200))


@admin.route('/prediction-intelligence/<int:pid>/data')
def prediction_intelligence_data(pid):
    """JSON payload of the ten Prediction-Intelligence sections for one stored
    prediction. Cached by (id + dataset fingerprints + active versions); no audit
    write (read-only)."""
    from app import prediction_analysis
    payload = prediction_analysis.get_prediction_intelligence(pid)
    if not payload.get('exists'):
        abort(404)
    return jsonify(payload)


@admin.route('/prediction-intelligence/<int:pid>/export/<kind>')
def prediction_intelligence_export(pid, kind):
    """Download a Markdown / CSV prediction report generated from the payload
    (no model is re-run)."""
    if kind not in ('report', 'csv'):
        abort(404)
    from app import prediction_analysis
    result = prediction_analysis.export_report(pid, kind)
    if result is None:
        abort(404)
    filename, mimetype, text = result
    log_action('Prediction Report Export', target=f'{pid}/{kind}')
    tmp = os.path.join(tempfile.gettempdir(), filename)
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(text)
    return send_file(tmp, mimetype=mimetype, as_attachment=True,
                     download_name=filename, max_age=0)


# ======================================= Research Validation & Reporting (P6)
# Read-only, admin-only. The final research layer: it AGGREGATES the read-only
# outputs of the Phase 2–5 modules into a single research-validation view
# (provenance, experiment history, comparison, reproducibility, validation,
# limitations, contributions, exportable reports, thesis-defence summary). It
# introduces no new model/statistical computation and never trains, re-runs a
# model/prediction, or writes to models/data/DB.

_RESEARCH_KINDS = ('research_summary', 'dataset_summary', 'model_summary',
                   'validation_summary', 'prediction_summary', 'experiment_history',
                   'thesis_defense')


@admin.route('/research-validation')
def research_validation_page():
    """The interactive Research Validation & Reporting module (admin-only)."""
    # The composite readiness score aggregates the per-track model engines. A
    # removed track drops out of `active_model_versions` with nothing said, so
    # the absence is declared here — a readiness figure computed over fewer
    # models than the reader expects is worse than no figure.
    from app import model_removal
    return render_template('admin_research_validation.html',
                           removal=model_removal.all_states())


@admin.route('/research-validation/data')
def research_validation_data():
    """JSON payload of the ten research sections (composed from the Phase 2–5
    engines). Cached by dataset fingerprints + active versions + prediction
    count; no audit write (read-only)."""
    from app import research_analysis
    return jsonify(research_analysis.get_research_report())


@admin.route('/research-validation/export/<kind>')
def research_validation_export(kind):
    """Download a Markdown / CSV research report generated from the payload
    (no model is re-run)."""
    if kind not in _RESEARCH_KINDS:
        abort(404)
    from app import research_analysis
    result = research_analysis.export_report(kind)
    if result is None:
        abort(404)
    filename, mimetype, text = result
    log_action('Research Report Export', target=kind)
    tmp = os.path.join(tempfile.gettempdir(), filename)
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(text)
    return send_file(tmp, mimetype=mimetype, as_attachment=True,
                     download_name=filename, max_age=0)


# ================================= System Excellence & Deployment Readiness (P7)
# Read-only, admin-only. The Release-Candidate engineering dashboard: it verifies
# the whole DSS is healthy, complete and deployment-ready via file/DB/health
# diagnostics + reuse of the Phase 2–6 engines. It performs NO training, NO model
# execution, NO prediction re-run, and NO write to any dataset/model/DB.

@admin.route('/system-excellence')
def system_excellence_page():
    """The System Excellence & Deployment Readiness dashboard (admin-only)."""
    return render_template('admin_system_excellence.html')


@admin.route('/system-excellence/data')
def system_excellence_data():
    """JSON payload of the ten system-health sections (computed live, read-only;
    no audit write)."""
    from app import system_health
    return jsonify(system_health.get_system_report())


@admin.route('/system-excellence/doc/<name>')
def system_excellence_doc(name):
    """View or download one WHITELISTED root documentation file (read-only;
    whitelist + secure_filename + path-containment; 404 otherwise)."""
    from app import system_health
    full = system_health.doc_path(name)
    if full is None:
        abort(404)
    as_download = request.args.get('download') == '1'
    return send_file(full, mimetype='text/markdown' if as_download else 'text/plain',
                     as_attachment=as_download, download_name=os.path.basename(full),
                     max_age=0)


@admin.route('/system-excellence/export/<kind>')
def system_excellence_export(kind):
    """Download the release report (Markdown) or a health CSV generated from the
    payload (no model is executed)."""
    if kind not in ('release_report', 'health_csv'):
        abort(404)
    from app import system_health
    result = system_health.export_report(kind)
    if result is None:
        abort(404)
    filename, mimetype, text = result
    log_action('System Report Export', target=kind)
    tmp = os.path.join(tempfile.gettempdir(), filename)
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(text)
    return send_file(tmp, mimetype=mimetype, as_attachment=True,
                     download_name=filename, max_age=0)


# ========================================================== Backup & Restore

BACKUP_DB_DIR = os.path.join(os.path.dirname(DB_PATH), 'backups', 'database')


def _list_db_backups():
    if not os.path.isdir(BACKUP_DB_DIR):
        return []
    items = []
    for name in os.listdir(BACKUP_DB_DIR):
        if not name.endswith('.db'):
            continue
        full = os.path.join(BACKUP_DB_DIR, name)
        items.append({
            'filename': name,
            'created': datetime.fromtimestamp(os.path.getmtime(full))
                       .strftime('%b %d, %Y %I:%M %p'),
            'size_kb': round(os.path.getsize(full) / 1024, 1),
            'mtime': os.path.getmtime(full),
        })
    items.sort(key=lambda x: x['mtime'], reverse=True)
    return items


def _snapshot_db(prefix='backup'):
    """Consistent snapshot of the live database via the SQLite backup API."""
    os.makedirs(BACKUP_DB_DIR, exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    dest = os.path.join(BACKUP_DB_DIR, f'predictions_{prefix}_{stamp}.db')
    src = sqlite3.connect(DB_PATH)
    dst = sqlite3.connect(dest)
    with dst:
        src.backup(dst)
    dst.close()
    src.close()
    return os.path.basename(dest)


def _rollback_restore(safety_name):
    """Put the pre-restore snapshot back over the live database.

    The second safety layer behind _restore_would_lock_out: if anything fails
    between the swap and a successful _init_db(), the live file is left holding
    a database the application could not initialise. Returns True when a
    rollback was actually performed.
    """
    if not safety_name:
        return False
    source = os.path.join(BACKUP_DB_DIR, safety_name)
    if not os.path.isfile(source):
        return False
    # copyfile, not replace: the snapshot stays on disk as evidence.
    shutil.copyfile(source, DB_PATH)
    # Confirm the database we just put back is usable. This must not mask the
    # original failure, so anything going wrong here is swallowed.
    try:
        from app import _init_db
        _init_db()
    except Exception:
        pass
    return True


@admin.route('/backups')
def backups_page():
    return render_template('admin_backups.html', backups=_list_db_backups())


@admin.route('/backups/create', methods=['POST'])
def backups_create():
    try:
        name = _snapshot_db()
    except sqlite3.Error as exc:
        log_action('Database Backup', status='Failed', details=str(exc))
        flash(f'Backup failed: {exc}', 'danger')
        return redirect(url_for('admin.backups_page'))
    log_action('Database Backup', target=name)
    flash(f'Database backup created: {name}', 'success')
    return redirect(url_for('admin.backups_page'))


@admin.route('/backups/download/<filename>')
def backups_download(filename):
    safe = secure_filename(filename)
    full = os.path.join(BACKUP_DB_DIR, safe)
    # Containment check on top of secure_filename (path-traversal defence).
    if (os.path.dirname(os.path.abspath(full)) != os.path.abspath(BACKUP_DB_DIR)
            or not os.path.exists(full)):
        abort(404)
    log_action('Database Backup Download', target=safe)
    return send_file(full, as_attachment=True, download_name=safe)


def _validate_sqlite_upload(file_storage):
    """Persist the upload to a temp file and verify it is a healthy SQLite
    database containing the predictions table. Returns the temp path."""
    # Stage the upload on the same volume as the live database so the final
    # os.replace is an atomic same-drive rename (cross-drive moves fail).
    fd, tmp_path = tempfile.mkstemp(suffix='.db', dir=os.path.dirname(DB_PATH))
    with os.fdopen(fd, 'wb') as f:
        file_storage.save(f)
    try:
        with open(tmp_path, 'rb') as f:
            if f.read(16) != b'SQLite format 3\x00':
                raise ValueError('The uploaded file is not a SQLite database.')
        conn = sqlite3.connect(tmp_path)
        try:
            ok = conn.execute('PRAGMA integrity_check').fetchone()[0]
            if ok != 'ok':
                raise ValueError(f'Database failed integrity check: {ok}')
            tables = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            if 'predictions' not in tables:
                raise ValueError('The database does not contain the required '
                                 '"predictions" table.')
        finally:
            conn.close()
    except Exception:
        os.remove(tmp_path)
        raise
    return tmp_path


def _active_admin_count(db_path):
    """Active administrators in the SQLite file at `db_path`.

    A backup taken before authentication existed has no `users` table at all;
    that counts as zero, which is exactly the case the seed self-heals.
    """
    conn = sqlite3.connect(db_path)
    try:
        has_users = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='users'"
        ).fetchone()
        if not has_users:
            return 0
        return conn.execute(
            "SELECT COUNT(*) FROM users WHERE role = 'admin' AND status = 'active'"
        ).fetchone()[0]
    finally:
        conn.close()


def _restore_would_lock_out(db_path):
    """Reason string if restoring `db_path` would leave nobody able to log in,
    or None when the restore is safe.

    Checked BEFORE the live database is replaced. Restoring a database with no
    active administrator is normally fine — _init_db() reseeds one — but that
    reseed now requires PESTDSS_ADMIN_PASSWORD. Without it the swap would strand
    the system with zero administrators, so it is refused while the live
    database is still untouched.
    """
    if _active_admin_count(db_path) > 0:
        return None
    if os.environ.get('PESTDSS_ADMIN_PASSWORD'):
        return None
    return ('the uploaded database contains no active administrator account '
            'and the PESTDSS_ADMIN_PASSWORD environment variable is not set, '
            'so no administrator could be recreated afterwards')


@admin.route('/backups/restore', methods=['POST'])
def backups_restore():
    # The Restore Now button in the confirmation dialog sets CONFIRM_FIELD.
    # (This check used to exist only in the browser, as the typed RESTORE.)
    if not _confirmed():
        flash(NOT_CONFIRMED, 'danger')
        return redirect(url_for('admin.backups_page'))
    file = request.files.get('file')
    if file is None or file.filename == '':
        flash('Please choose a database file to restore.', 'warning')
        return redirect(url_for('admin.backups_page'))

    try:
        tmp_path = _validate_sqlite_upload(file)
    except ValueError as exc:
        log_action('Database Restore', target=file.filename,
                   status='Failed', details=str(exc))
        flash(f'Restore rejected: {exc}', 'danger')
        return redirect(url_for('admin.backups_page'))

    # First safety layer: refuse before the live database is touched at all.
    lockout = _restore_would_lock_out(tmp_path)
    if lockout:
        os.remove(tmp_path)
        log_action('Database Restore', target=file.filename,
                   status='Failed', details=f'Refused: {lockout}')
        flash(f'Restore rejected: {lockout}. The current database was not '
              'replaced. Set PESTDSS_ADMIN_PASSWORD and try again, or restore '
              'a backup that still contains an administrator account.',
              'danger')
        return redirect(url_for('admin.backups_page'))

    restorer = session.get('username')
    safety = None
    try:
        safety = _snapshot_db(prefix='pre_restore')
        os.replace(tmp_path, DB_PATH)
        # Recreate any tables the restored database lacks (e.g. a backup
        # taken before authentication existed) and reseed the default admin
        # if none survives — this can never lock the administrator out.
        from app import _init_db
        _init_db()
    except (OSError, RuntimeError, sqlite3.Error) as exc:
        # Second safety layer. If the swap already happened, the live database
        # is now an unusable restore — put the pre-restore snapshot back so the
        # application never keeps running on a database with no administrator.
        rolled_back = _rollback_restore(safety)
        if os.path.exists(tmp_path):   # the swap itself never happened
            os.remove(tmp_path)
        log_action('Database Restore', target=file.filename, status='Failed',
                   details=f'{exc} · rollback={"ok" if rolled_back else "not needed"}')
        flash(f'Restore failed: {exc}. The previous database has been put back '
              'and the system is unchanged.', 'danger')
        return redirect(url_for('admin.backups_page'))

    log_action('Database Restore', target=file.filename,
               details=f'safety backup={safety}', username=restorer)
    flash(f'Database restored from "{file.filename}". The previous database '
          f'was saved as {safety}. If the restored database does not contain '
          'your account, you may be signed out and the default administrator '
          'account will be recreated.', 'success')
    return redirect(url_for('admin.backups_page'))


# ============================================================= ML Management

# Tracks whose algorithm names the page resolves live -- one per independent
# model track. (This was always per-crop: track_algorithms() never knew the
# legacy 'crops' training track, which is now history only.)
_ML_ALGO_TRACKS = ('rice', 'mango', 'eggplant')

# Badge styling for model_restore's dataset-fingerprint states. Kept next to the
# page that renders it rather than in the engine: the engine decides the STATE,
# the page decides how it looks. static/js/admin_ml.js carries the same map for
# the rows it re-renders after a training run.
_DS_BADGE = {
    'current': 'bg-success-subtle text-success border border-success',
    'changed': 'bg-warning-subtle text-warning border border-warning',
    'unverified': 'bg-secondary-subtle text-secondary border border-secondary',
}

# Badge styling for model_restore's review states, same split of
# responsibilities as _DS_BADGE: the engine decides the state, the page decides
# how it looks. A candidate is INFO, not success -- nothing has been decided
# about it yet, and a green badge on an unreviewed model would say otherwise.
_STATUS_BADGE = {
    'candidate': 'bg-info-subtle text-info border border-info',
    'approved': 'bg-success-subtle text-success border border-success',
    'rejected': 'bg-danger-subtle text-danger border border-danger',
    None: 'bg-secondary-subtle text-secondary border border-secondary',
}


def _scores_context(metrics=None):
    """What _ml_scores.html needs: what the scores mean (baseline and upper
    limit) and the per-class scores against 0.5. Each part is optional -- a
    failure in either leaves the rest of the page intact."""
    from app import mlops
    if metrics is None:
        metrics = mlops.active_metrics()
    try:
        from app import model_limits
        score_limits = model_limits.explain(metrics)
    except Exception:                                           # noqa: BLE001
        score_limits = []
    try:
        from app import class_scores
        off = {k.capitalize() for k in mlops.crops_without_data()}
        class_models = [m for m in class_scores.all_models() if m['crop'] not in off]
        class_summary = class_scores.summary(class_models)
    except Exception:                                           # noqa: BLE001
        class_models, class_summary = [], {'passing': 0, 'count': 0}
    return {'score_limits': score_limits, 'class_models': class_models,
            'class_summary': class_summary}


def _ml_context():
    """What the model section of Dataset Management renders: the live console's
    starting state, the scores table and the version history.

    This was the ML Management page. It was folded into Dataset Management at
    the administrator's request, so the whole pipeline -- import, restore,
    training, the live run, the scores and rollback -- lives on one page. The
    approval panel, the per-crop Train/Remove buttons and the advanced tools
    went with it: a training run now goes live on its own (app/mlops.py), and
    removing a dataset takes its model down with it (dataset_restore cascade).
    """
    from app import mlops, model_metadata
    # Live algorithm names straight from the deployed estimators -- the same
    # resolver every other metadata display uses, so a retrain that swaps an
    # algorithm relabels this page with no code change.
    algos = {}
    for tk in _ML_ALGO_TRACKS:
        a = model_metadata.track_algorithms(tk)
        a['badge'] = _algo_badge(a)        # compact form for the version badges
        algos[tk] = a
    metrics = mlops.active_metrics()
    # What the scores mean (baseline and the data's own upper limit). Never
    # allowed to break the page: the scores table stands on its own.
    return {
        'algos': algos,
        'metrics': metrics,
        **_scores_context(metrics),
        'last_trained': mlops.active_last_trained(),
        'inactive_crops': [k.capitalize() for k in mlops.crops_without_data()],
        'versions': mlops.list_versions(),
        'active_versions': mlops.active_versions(),
        'job': mlops.get_status(),
        'ds_badge': _DS_BADGE,
        'status_badge': _STATUS_BADGE,
    }


def _forecasts_context():
    from app import forecast_sections as fsec
    try:
        return fsec.dataset_page()
    except Exception:                                           # noqa: BLE001
        # The dataset page must render even if the forecast registry cannot
        # be read; the section then says so instead of taking the page down.
        return {'crops': [], 'history': [], 'unavailable': True}


@admin.route('/datasets/model-scores-panel')
def datasets_model_scores_panel():
    """Just the model score cards, from the same template the page includes.

    Fetched by admin_ml.js when a pipeline run ends, so the per-class scores
    and the score limits of a freshly trained model appear without a reload.
    """
    return render_template('_ml_scores.html', **_scores_context())


@admin.route('/datasets/forecasts-panel')
def datasets_forecasts_panel():
    """Just the Forecasts section, from the same template the page includes.

    Fetched by admin_ml.js when a pipeline run ends: the forecast phase runs
    inside that run, so a new forecast (or the reason none was produced)
    appears without a reload -- the page used to need one to show it.
    """
    from app import mlops
    return render_template('_forecast_models.html',
                           forecasts=_forecasts_context(),
                           job=mlops.get_status())


@admin.route('/ml')
def ml_page():
    """ML Management now lives inside Dataset Management. Old links and
    bookmarks land on its model section instead of a missing page."""
    return redirect(url_for('admin.datasets_page') + '#models')


@admin.route('/ml/run/<task>', methods=['POST'])
def ml_run(task):
    """Start an ML task.

    The page's own button asks for JSON (X-Requested-With: fetch) and gets the
    outcome of THIS click back: whether the run started, the refusal message if
    not, and the run's id. It used to get a redirect it ignored, then poll and
    trust whatever finished result it found -- so a refused click showed the
    PREVIOUS run's outcome, and the refusal message was consumed by a page no
    one saw. A plain form post (no JavaScript) still gets flash + redirect.
    """
    from app import job_state, mlops
    run_id = job_state.new_run_id()
    ok, msg = mlops.start_task(task, g.user['username'], run_id=run_id)
    if request.headers.get('X-Requested-With') == 'fetch':
        return jsonify({'ok': bool(ok), 'message': msg,
                        'run_id': run_id if ok else None})
    flash(msg, 'success' if ok else 'warning')
    return redirect(url_for('admin.datasets_page') + '#models')


@admin.route('/ml/version/<int:vid>/restore', methods=['POST'])
def ml_restore_version(vid):
    """Put an archived classifier version back into production.

    Deliberately a plain POST/redirect/GET page action, not JSON: it must not be
    added to _JSON_POLL_PREFIXES, and the outcome belongs in a flash message
    where an administrator will actually read it.
    """
    from app import model_restore
    ok, msg = model_restore.restore(vid, g.user['username'])
    flash(msg, 'success' if ok else 'danger')
    return redirect(url_for('admin.datasets_page') + '#models')


@admin.route('/ml/version/<int:vid>/eda')
def ml_version_eda(vid):
    """The stored exploratory profile of the table one candidate trained on."""
    from app import datasets as ds, model_restore, model_review
    version = model_review.get_version(vid)
    if not version:
        abort(404)
    # Said plainly when this is not the data in use now: a snapshot of an older
    # dataset must not read as the current one.
    rows = {m['key']: m['records'] for m in ds.all_meta() if m['exists']}
    return render_template('admin_ml_eda.html', version=version,
                           dataset_state=model_restore.version_dataset_state(version),
                           current_rows=rows.get(version.get('track')),
                           **_eda_context())


@admin.route('/ml/version/<int:vid>/eda/data')
def ml_version_eda_data(vid):
    """The snapshot payload, in the shape eda_dashboard.js already consumes.

    Read from the version's archive directory, never recomputed: recomputing
    would profile the dataset as it stands TODAY, which is the one thing a
    reviewer must not be shown when deciding about a model trained days ago.

    `exists: False` is the renderer's own "nothing to show" contract, so a
    candidate whose snapshot could not be taken degrades to the error banner
    the page already has rather than a blank set of sections.
    """
    from app import mlops, model_restore, model_review
    version = model_review.get_version(vid)
    if not version:
        abort(404)
    snapshot = mlops.read_eda_snapshot(model_restore.version_dir(version))
    if not snapshot:
        return jsonify({
            'exists': False,
            'error': 'No exploratory snapshot was stored with this version. '
                     'Versions trained before this feature have none.'})
    return jsonify(snapshot)


@admin.route('/ml/version/<int:vid>/approve', methods=['POST'])
def ml_approve_version(vid):
    """Approve a candidate and deploy it, in one reviewed action.

    A plain POST/redirect/GET page action like the restore beside it, for the
    same reason: the outcome is a sentence an administrator has to read, not a
    status code a poller swallows.
    """
    from app import model_review
    ok, msg = model_review.approve(vid, g.user['username'],
                                   note=request.form.get('note', ''))
    flash(msg, 'success' if ok else 'danger')
    return redirect(url_for('admin.datasets_page') + '#models')


@admin.route('/ml/version/<int:vid>/reject', methods=['POST'])
def ml_reject_version(vid):
    from app import model_review
    ok, msg = model_review.reject(vid, g.user['username'],
                                  note=request.form.get('note', ''))
    flash(msg, 'success' if ok else 'warning')
    return redirect(url_for('admin.datasets_page') + '#models')


@admin.route('/ml/version/<int:vid>/delete', methods=['POST'])
def ml_delete_version(vid):
    """Permanently delete one non-active model version.

    Only a POST from the confirmation dialog (carrying CONFIRM_FIELD) is acted
    on, as for every destructive action here. This one is irreversible -- a
    removed model can be restored from its snapshot; a deleted version has
    nothing left to restore from -- which the dialog says in red.
    """
    from app import model_review
    version = model_review.get_version(vid)
    if not version:
        abort(404)
    label = version.get('version_label') or str(vid)

    if not _confirmed():
        log_action(model_review.ACTION_DELETED, target=label, status='Failed',
                   details='not confirmed')
        flash(NOT_CONFIRMED, 'danger')
        return redirect(url_for('admin.datasets_page') + '#models')

    ok, msg = model_review.delete(vid, g.user['username'])
    flash(msg, 'warning' if ok else 'danger')
    return redirect(url_for('admin.datasets_page') + '#models')


def _log_model_removal(track, ok, message, info):
    """The 'Model Removed' audit row, shared by ml_remove_models and the
    dataset-removal cascade so both record a model removal identically."""
    if not ok:
        log_action('Model Removed', target=track, status='Failed',
                   details=message[:900])
        return
    log_action('Model Removed', target=track,
               details=(f'snapshot={info["version_label"]} '
                        f'(version id {info["version_id"]}); '
                        f'artifacts removed: {", ".join(info["files"])}')[:900])


@admin.route('/ml/<track>/remove', methods=['POST'])
def ml_remove_models(track):
    """Remove one track's deployed artifacts, after snapshotting them.

    Admin-only via the blueprint's before_request guard, like every other route
    here. Only a POST carrying CONFIRM_FIELD is acted on, like dataset_remove.
    """
    from app import model_removal
    if track not in model_removal.TRACK_LABELS:
        abort(404)
    label = model_removal.TRACK_LABELS[track]

    if not _confirmed():
        log_action('Model Removed', target=track, status='Failed',
                   details='not confirmed')
        flash(NOT_CONFIRMED, 'danger')
        return redirect(url_for('admin.datasets_page') + '#models')

    ok, message, info = model_removal.remove(track, g.user['username'])
    _log_model_removal(track, ok, message, info)
    if not ok:
        flash(message, 'danger')
        return redirect(url_for('admin.datasets_page') + '#models')

    # No button reaches this any more -- removing a dataset takes its model
    # down with it (dataset_restore.remove_with_dependents) -- but the route
    # keeps working for a direct POST, and the snapshot it took is in the
    # version history on Dataset Management, ready to restore.
    flash(message, 'warning')
    return redirect(url_for('admin.datasets_page') + '#models')


@admin.route('/ml/status')
def ml_status():
    from app import mlops
    status = mlops.get_status()
    status['readiness'] = mlops.training_readiness()
    return jsonify(status)


@admin.route('/ml/results/<task>')
def ml_results(task):
    """Real artifacts + metrics produced by a task, for the results panel."""
    from app import mlops
    data = mlops.task_results(task)
    if data is None:
        abort(404)
    return jsonify(data)


@admin.route('/ml/eda/<filename>')
def ml_eda_artifact(filename):
    """Serve one generated EDA chart (eda_output/ lives outside static/)."""
    from app import mlops
    safe = secure_filename(filename)
    full = os.path.join(mlops.EDA_DIR, safe)
    if (not safe.lower().endswith('.png')
            or os.path.dirname(os.path.abspath(full))
            != os.path.abspath(mlops.EDA_DIR)
            or not os.path.exists(full)):
        abort(404)
    return send_file(full, mimetype='image/png', max_age=0)


@admin.route('/ml/eda-report')
def ml_eda_report():
    """View (text) or download the Markdown EDA report."""
    from app import mlops
    if not os.path.exists(mlops.EDA_REPORT):
        abort(404)
    as_download = request.args.get('download') == '1'
    return send_file(mlops.EDA_REPORT,
                     mimetype='text/markdown' if as_download else 'text/plain',
                     as_attachment=as_download,
                     download_name='EDA_REPORT.md', max_age=0)


# ================================================= Forecast Model Management
#
# Statistical observation-frequency forecasting: a lifecycle that is separate
# from the pest/severity classification models above. None of these routes
# loads, trains or writes a classifier.
#
# The four-stage workflow is deliberately four separate actions:
#   1. /forecast/<track>/validate   — readiness only, creates no version
#   2. /forecast/<track>/run        — fit + backtest, creates a DRAFT version
#   3. (review the results in the page sections)
#   4. /forecast/version/<id>/approve  then  /activate
# Fitting never activates; activation refuses anything unapproved.

@admin.route('/forecast')
def forecast_page():
    """Forecast Model Management was folded into Dataset Management (the live
    forecast per crop, why none was produced, and version history with
    rollback). Old links and bookmarks land on that section."""
    return redirect(url_for('admin.datasets_page') + '#forecasts')


@admin.route('/forecast/version/<int:vid>/restore', methods=['POST'])
def forecast_restore(vid):
    """Put a forecast version live from the version history on Dataset
    Management. Same verification path as activation; a version that was
    never approved is approved first, recorded against this administrator
    (forecast_ops.restore_any) -- there is no separate approval step any more.

    The manual Validate / Fit & Backtest / Approve / Reject / Activate routes
    were removed with the page: forecasts now come only from the automated
    pipeline (import, restore, Retrain now) and go live on their own.
    """
    from app import forecast_ops as fops
    ok, msg = fops.restore_any(vid, g.user['username'])
    flash(msg, 'success' if ok else 'danger')
    return redirect(url_for('admin.datasets_page') + '#forecasts')


# ================================================================= Audit Log

@admin.route('/audit')
def audit_page():
    per_page = 30
    page = max(request.args.get('page', 1, type=int), 1)
    f_action = (request.args.get('action') or 'All')
    f_user   = (request.args.get('user') or 'All')
    f_status = (request.args.get('status') or 'All')

    where, params = [], []
    if f_action != 'All':
        where.append('action = ?')
        params.append(f_action)
    if f_user != 'All':
        where.append('username = ?')
        params.append(f_user)
    if f_status != 'All':
        where.append('status = ?')
        params.append(f_status)
    where_sql = ('WHERE ' + ' AND '.join(where)) if where else ''

    conn = get_db()
    total = conn.execute(
        f'SELECT COUNT(*) FROM audit_log {where_sql}', params).fetchone()[0]
    total_pages = max(math.ceil(total / per_page), 1)
    page = min(page, total_pages)
    logs = conn.execute(
        f'SELECT * FROM audit_log {where_sql} ORDER BY id DESC LIMIT ? OFFSET ?',
        params + [per_page, (page - 1) * per_page]).fetchall()
    actions = [r[0] for r in conn.execute(
        'SELECT DISTINCT action FROM audit_log ORDER BY action')]
    users = [r[0] for r in conn.execute(
        'SELECT DISTINCT username FROM audit_log ORDER BY username')]
    conn.close()

    return render_template('admin_audit.html', logs=logs, total=total,
                           page=page, total_pages=total_pages,
                           actions=actions, users=users,
                           f_action=f_action, f_user=f_user, f_status=f_status)
