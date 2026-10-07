"""Forecast Model Lifecycle — orchestration, versioning and activation.

The Flask-side counterpart to src/forecasting.py. It owns:

  * the background job slot for backtest runs (its own, independent of
    app.mlops — see the note on the interlock below),
  * the forecast_versions registry (the ONLY module that writes that table),
  * the approve / activate / restore state machine,
  * artifact path resolution, whitelisting and traversal defence.

SAFETY PROPERTIES
-----------------
1. A backtest run writes a BRAND-NEW version directory and never overwrites an
   existing one. Activation is a pure database pointer flip. Together these mean
   "a failed run can never remove the last working active version" holds
   structurally — there is no artifact to roll back, so there is no cleanup
   routine that could get it wrong.
2. Fitting never activates. The runner explicitly logs that the candidate is
   inactive, insert_version() always writes approval_status='draft' and
   active=0, and activate() refuses any version that is not approved.
3. The partial unique index ux_forecast_active makes two simultaneously active
   versions of one track impossible at the storage layer.

This module never loads, trains or writes a pest/severity classifier.
"""
import json
import os
import shutil
import sqlite3
import subprocess
import threading
import time
from datetime import datetime

from app import DB_PATH
from app import job_state
from app import pipeline_lock
from app.db import log_action
from src import interpreter
from src import paths as P

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VERSIONS_DIR = os.path.join(BASE_DIR, 'models', 'versions')
LOG_DIR = os.path.join(BASE_DIR, 'logs', 'forecast')
RUNNER = os.path.join(BASE_DIR, 'scripts', 'run_forecast_task.py')

# Enum values validated in Python rather than by SQL CHECK constraints — see the
# rationale in app/__init__.py where forecast_versions is created.
TRACKS = frozenset(('forecast_rice', 'forecast_mango', 'forecast_eggplant'))
RUN_STATUSES = frozenset(('backtested', 'validation_failed', 'backtest_failed'))
APPROVAL_STATUSES = frozenset(('draft', 'approved', 'rejected'))
ACTIVATION_STATUSES = frozenset(('never', 'active', 'superseded',
                                 'activation_failed', 'removed'))
COMPOSITIONS = frozenset(('all', 'generated', 'real'))

#: Files a complete forecast package must contain before it may be activated.
REQUIRED_ARTIFACTS = ('forecast_config.json', 'readiness_report.json',
                      'monthly_series.csv', 'candidate_comparison.csv',
                      'backtest_results.json', 'forecast_metrics.json',
                      'forecast_output.json', 'diagnostics.json',
                      'provenance.json')

#: Artifacts an administrator may download. Anything not listed is refused —
#: the version label and the filename are BOTH whitelisted, so no user-supplied
#: string ever reaches the filesystem unvalidated.
DOWNLOADABLE = frozenset(REQUIRED_ARTIFACTS) | {'run.log', 'validation.json',
                                                'linear_model.pkl',
                                                'sarima_model.pkl'}

# ── State machine vocabulary ──────────────────────────────────────────────────
S_ACTIVE = 'Active'
S_NEEDS_REVALIDATION = 'Needs Revalidation'
S_VALIDATING = 'Validating'
S_BACKTESTING = 'Backtesting'
S_CANDIDATE_READY = 'Candidate Ready'
S_AWAITING_APPROVAL = 'Awaiting Approval'
S_ACTIVATING = 'Activating'
S_VALIDATION_FAILED = 'Validation Failed'
S_BACKTEST_FAILED = 'Backtest Failed'
S_ACTIVATION_FAILED = 'Activation Failed'
S_DATASET_UNVERIFIED = 'Dataset Unverified'
#: The managed dataset this track forecasts from is no longer on disk.
#:
#: The classifier has said this since Phase 2 (mlops.model_status ->
#: 'Dataset Removed'); the forecast said nothing at all, so a removed dataset
#: left the public projection being served with no disclosure while the
#: classifier beside it declared the same fact. Ranked above Needs Revalidation
#: and Active for the same reason mlops ranks it there: a revalidation would
#: answer a changed dataset, but there is nothing left to revalidate against.
S_DATASET_REMOVED = 'Dataset Removed'
S_NONE = 'No Approved Forecast'

STATE_TONE = {
    S_ACTIVE: 'success', S_NEEDS_REVALIDATION: 'warning',
    S_DATASET_UNVERIFIED: 'warning',
    S_VALIDATING: 'info', S_BACKTESTING: 'info', S_ACTIVATING: 'info',
    S_CANDIDATE_READY: 'primary', S_AWAITING_APPROVAL: 'primary',
    S_VALIDATION_FAILED: 'danger', S_BACKTEST_FAILED: 'danger',
    S_ACTIVATION_FAILED: 'danger', S_NONE: 'secondary',
    # Amber, not red: the dataset being gone is a fact about the data, not a
    # failure of the forecast -- the same distinction Phase 4 drew between a
    # forecast that was not produced and one that failed.
    S_DATASET_REMOVED: 'warning',
}


def track_crop(track):
    from src import forecasting as F
    return F.FORECAST_TRACKS.get(track)


def dataset_key(track):
    from src import forecasting as F
    return F.TRACK_DATASET.get(track)


def valid_track(track):
    """Server-side track validation. Every route calls this before anything."""
    return isinstance(track, str) and track in TRACKS


# ── Database helpers ──────────────────────────────────────────────────────────

def _db():
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


def _row_to_dict(row):
    if row is None:
        return None
    d = dict(row)
    for key in ('readiness_json', 'backtest_design_json', 'candidates_json',
                'metrics_json', 'diagnostics_json', 'validation_json',
                'limitations_json', 'warnings_json'):
        raw = d.get(key)
        if raw:
            try:
                d[key.replace('_json', '')] = json.loads(raw)
            except (ValueError, TypeError):
                d[key.replace('_json', '')] = None
    return d


def list_versions(track=None, limit=50):
    conn = _db()
    if track:
        rows = conn.execute(
            "SELECT * FROM forecast_versions WHERE track = ? "
            "ORDER BY id DESC LIMIT ?", (track, int(limit))).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM forecast_versions ORDER BY id DESC LIMIT ?",
            (int(limit),)).fetchall()
    conn.close()
    return [_row_to_dict(r) for r in rows]


def get_version(version_id):
    conn = _db()
    row = conn.execute("SELECT * FROM forecast_versions WHERE id = ?",
                       (int(version_id),)).fetchone()
    conn.close()
    return _row_to_dict(row)


def active_version(track):
    conn = _db()
    row = conn.execute(
        "SELECT * FROM forecast_versions WHERE track = ? AND active = 1",
        (track,)).fetchone()
    conn.close()
    return _row_to_dict(row)


def latest_version(track):
    conn = _db()
    row = conn.execute(
        "SELECT * FROM forecast_versions WHERE track = ? ORDER BY id DESC LIMIT 1",
        (track,)).fetchone()
    conn.close()
    return _row_to_dict(row)


def _dataset_is_removed(track):
    """Is this track's managed dataset absent from disk?

    Delegated to mlops.dataset_state rather than probed here: the classifier
    already answers this question, and two probes are two chances to disagree
    about one crop's data.
    """
    try:
        from app import mlops
        return mlops.dataset_state(dataset_key(track)) == mlops.DATASET_STATE_MISSING
    except Exception:                                           # noqa: BLE001
        # A status page must render. Unknown is reported as "not removed",
        # which is the state every other branch below already handles.
        return False


def current_dataset_fingerprint(track):
    """Fingerprint of the managed dataset this track reads, right now."""
    try:
        from app import datasets as ds
        return ds.fingerprint(dataset_key(track))
    except Exception:
        return None


# ── Artifact paths ────────────────────────────────────────────────────────────

def _rel_to_base(path):
    """Repo-relative path, falling back to absolute when that is impossible.

    os.path.relpath raises on Windows when the two paths sit on different
    drives. That cannot happen in normal operation (VERSIONS_DIR lives under
    BASE_DIR), but a relocated versions directory must degrade to an absolute
    path rather than crashing a completed run at the registration step.

    The relative result is spelled with forward slashes regardless of host.
    relpath emits the host's separator, and a backslash spelling does not
    resolve on POSIX — a version registered on Windows would be unreadable
    after deployment to a Linux host. Forward slashes resolve on both. The
    absolute fallback is left exactly as the host wrote it: it is already
    host-specific and re-spelling it would not make it portable.
    """
    try:
        return os.path.relpath(path, BASE_DIR).replace(os.sep, '/')
    except ValueError:
        return os.path.abspath(path)


def version_dir(version):
    """Absolute artifact directory for a version row, or None if unsafe.

    archive_dir is stored repo-relative. It is re-resolved and confined to
    VERSIONS_DIR on every read so a tampered database row cannot make the app
    read outside the versions tree.

    The stored separator is normalised first: rows written on Windows carry
    backslashes, which do not resolve on a POSIX host and would blank out the
    admin forecast sections, the artifact downloads and the activation gate.
    """
    if not version or not version.get('archive_dir'):
        return None
    return P.resolve_versioned_dir(
        BASE_DIR, version['archive_dir'], VERSIONS_DIR)


def artifact_path(version, filename):
    """Absolute path of a whitelisted artifact, or None.

    Both the containing directory and the filename are validated: the filename
    must be in DOWNLOADABLE (so no traversal segment can appear at all) and the
    resolved path must still sit inside the version directory.
    """
    if filename not in DOWNLOADABLE:
        return None
    vdir = version_dir(version)
    if not vdir:
        return None
    path = os.path.abspath(os.path.join(vdir, filename))
    if os.path.dirname(path) != vdir or not os.path.exists(path):
        return None
    return path


def read_artifact_json(version, filename):
    path = artifact_path(version, filename)
    if not path:
        return None
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def verify_package(version):
    """(ok, problems) — is this version's artifact package complete and valid?

    Called before activation. Re-runs the numerical validation against the
    stored artifact rather than trusting the run that produced it, so a
    truncated or hand-edited package is caught at the activation gate.
    """
    problems = []
    vdir = version_dir(version)
    if not vdir:
        return False, ['Version directory could not be resolved safely.']
    if not os.path.isdir(vdir):
        return False, [f'Version directory is missing: {version["archive_dir"]}']
    for name in REQUIRED_ARTIFACTS:
        if not os.path.exists(os.path.join(vdir, name)):
            problems.append(f'Missing artifact: {name}')
    if problems:
        return False, problems

    payload = read_artifact_json(version, 'forecast_output.json')
    if payload is None:
        return False, ['forecast_output.json could not be parsed.']
    fc = payload.get('forecast') or {}
    pts = fc.get('point') or []
    if not pts:
        problems.append('Forecast contains no point estimates.')
    if any(v is None for v in pts):
        problems.append('Forecast contains missing point estimates.')
    if any(v is not None and v < 0 for v in pts):
        problems.append('Forecast contains a negative displayed count.')
    raw = fc.get('point_raw') or []
    if any(v is None for v in raw):
        problems.append('Forecast contains NaN or infinite raw values.')
    if fc.get('horizon') and len(pts) != fc['horizon']:
        problems.append(f'Forecast length {len(pts)} does not match the recorded '
                        f'horizon {fc["horizon"]}.')
    dates = fc.get('dates') or []
    if len(dates) != len(pts):
        problems.append('Forecast date sequence does not match the value series.')
    return (not problems), problems


# ── Background job slot ───────────────────────────────────────────────────────
#
# Deliberately SEPARATE from app.mlops._job. A 2-second forecast backtest must
# not be blocked by a 10-minute Random Forest retrain, and the two write
# disjoint outputs (models/versions/forecast_* vs models/*.pkl), so serialising
# them would buy nothing. One forecast job at a time process-wide, which keeps
# the polling contract identical to the ML console.

_lock = threading.Lock()
_job = {
    'running': False,
    'track': None,
    'label': None,
    'mode': None,          # 'backtest'
    'phase': None,         # 'running' | 'verifying'
    'started_at': None,
    'started_ts': None,
    'started_by': None,
    'log_path': None,
    'version_dir': None,
    'last_result': None,
    'run_id': None,
    'updated_ts': None,
    'heartbeat_ts': None,
}

#: The slot's cross-process mirror, for the same reason as
#: app.mlops.JOB_STATE_PATH: under uWSGI each worker has its own _job, and the
#: Forecast page's poller flipped between "Running" and "Idle" -- and reloaded
#: its sections early -- whenever a poll landed on a worker that was not the
#: one running the backtest. See app/job_state.py. Redirected by tests.
JOB_STATE_PATH = os.path.join(BASE_DIR, 'models', '_forecast_job.json')


def _save_job_locked():
    """Mirror _job to the shared file. The caller holds _lock."""
    now = time.time()
    _job['updated_ts'] = now
    if _job['running']:
        _job['heartbeat_ts'] = now
    job_state.write(JOB_STATE_PATH, dict(_job, pid=os.getpid()))


def _job_view():
    """This process's slot when it owns the run or knows better, otherwise
    the shared record (app/job_state.merged)."""
    with _lock:
        local = dict(_job)
    return job_state.merged(local, job_state.read(JOB_STATE_PATH))


def _local_status():
    """THIS process's slot only. For run_chained, which waits on a run it
    started itself: the shared record could by then describe a different
    crop's forecast started on another worker, and waiting on that one would
    report its result as this run's."""
    with _lock:
        return dict(_job)


def _heartbeat(run_id):
    with _lock:
        if not (_job['running'] and _job.get('run_id') == run_id):
            return False
        _save_job_locked()
    return True


def _read_log_tail(path, n=400):
    if not path or not os.path.exists(path):
        return ''
    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            return ''.join(f.readlines()[-n:])
    except OSError:
        return ''


def get_status():
    """Live job snapshot for the admin poller (same contract as mlops).

    The same answer on every uWSGI worker -- see _job_view()."""
    status = _job_view()
    status['log_tail'] = _read_log_tail(status.get('log_path'))
    status['elapsed_seconds'] = (round(time.time() - status['started_ts'], 1)
                                 if status.get('running') and status.get('started_ts')
                                 else None)
    return status


def _ml_busy_conflict(track, lock_token=None):
    """One-way interlock with everything that writes this crop's dataset.

    `lock_token` is a lock the CALLER already holds and is running this
    forecast inside (Phase 4 Stage 3: the upload-triggered pipeline, after its
    classifier step). That holder is not in conflict with itself -- without
    this, a chained forecast would refuse itself, because the pipeline holds
    this very crop's lock for the whole run.

    A forecast run reads the managed dataset CSV, so it must not start while
    that CSV is being imported, edited, restored or removed, or while a
    pipeline for the same crop holds app.pipeline_lock. Other crops are not a
    conflict. The forecast never TAKES the lock, so a forecast run can never
    block a retrain.

    This used to key on an ML task's `rebuilds_dataset` attribute, which only
    the Feature Engineering task ever set. Since that task was removed the
    check could not fire at all -- while dataset imports, which do rewrite the
    CSV, were never covered. Reading the cross-process lock fixes both.
    """
    try:
        holder = pipeline_lock.status()
        if holder and lock_token and holder.get('token') == lock_token:
            return None
        if holder and holder.get('crop') == dataset_key(track):
            return ('The %s dataset is in use: %s'
                    % (dataset_key(track), pipeline_lock.describe(holder)))
    except Exception:
        return None
    return None


def start_backtest(track, username, cfg=None, composition='all',
                   forecast_horizon=None, lock_token=None, run_group=None,
                   trigger=None):
    """Launch a Fit & Backtest run in the background. Returns (ok, message).

    Never activates anything: on success the new version lands as
    approval_status='draft', active=0 -- chained runs included.

    `lock_token` is a pipeline lock the caller holds and goes on holding. The
    forecast NEVER acquires or releases that lock. It borrows the token only to
    avoid refusing itself in _ml_busy_conflict, and to relabel the lock so a
    refusal during this phase reads "Forecasting is in progress" instead of
    naming the import or training that started the run. Releasing it belongs to
    the classifier worker's own finally -- see app/mlops.py.

    `run_group` ties this run's pipeline_runs row to the classifier row of the
    same upload-triggered pipeline; `trigger` records how the run was started.
    """
    if not valid_track(track):
        return False, 'Unknown forecast track.'
    if composition not in COMPOSITIONS:
        return False, 'Unknown data composition.'

    from src import forecasting as F
    clean_cfg, errors = F.validate_backtest_config(cfg)
    if errors:
        return False, 'Invalid backtest configuration: ' + ' '.join(errors)
    if forecast_horizon is not None:
        try:
            forecast_horizon = int(forecast_horizon)
        except (TypeError, ValueError):
            return False, 'Forecast horizon must be a whole number.'
        if forecast_horizon not in F.HORIZONS:
            return False, (f'Forecast horizon must be one of '
                           f'{", ".join(str(h) for h in F.HORIZONS)} months.')

    conflict = _ml_busy_conflict(track, lock_token=lock_token)
    if conflict:
        return False, conflict

    # Resolved before the job is claimed and its directories are created, so
    # an unresolvable interpreter leaves nothing behind. Same helper as
    # mlops.start_task -- see src/interpreter.py.
    python = interpreter.resolve()
    if python.path is None:
        return False, interpreter.UNRESOLVED_MESSAGE

    run_id = job_state.new_run_id()
    with _lock:
        # One forecast job at a time across EVERY worker, not per worker.
        busy = job_state.merged(dict(_job), job_state.read(JOB_STATE_PATH))
        if busy.get('running'):
            return False, (f'A forecast run for {busy.get("label")} is still in '
                           f'progress. Only one forecast job runs at a time.')
        stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        label = f'{track}_v{stamp}'
        out_dir = os.path.join(VERSIONS_DIR, label)
        os.makedirs(LOG_DIR, exist_ok=True)
        os.makedirs(out_dir, exist_ok=True)
        log_path = os.path.join(LOG_DIR, f'{label}.log')
        _job.update({
            'running': True, 'track': track, 'label': label, 'mode': 'backtest',
            'phase': 'running', 'started_at': datetime.now().strftime('%b %d, %Y %I:%M:%S %p'),
            'started_ts': time.time(), 'started_by': username,
            'log_path': log_path, 'version_dir': out_dir, 'last_result': _job['last_result'],
            'run_id': run_id,
        })
        _save_job_locked()

    log_action('Forecast Backtest Start', target=label,
               details=(f'{track}: min_train={clean_cfg["min_train"]}, '
                        f'horizon={clean_cfg["horizon"]}, step={clean_cfg["step"]}, '
                        f'max_folds={clean_cfg["max_folds"]}, '
                        f'composition={composition}'),
               username=username)

    args = [python.path, '-u', RUNNER, track, out_dir,
            '--composition', composition,
            '--min-train', str(clean_cfg['min_train']),
            '--horizon', str(clean_cfg['horizon']),
            '--step', str(clean_cfg['step']),
            '--max-folds', str(clean_cfg['max_folds']),
            '--min-folds', str(clean_cfg['min_folds']),
            '--created-by', username or 'system']
    if forecast_horizon:
        args += ['--forecast-horizon', str(forecast_horizon)]

    # The lock now describes the phase that is actually running. Only the
    # token's own holder may relabel it, and only while it still holds it.
    if lock_token:
        try:
            pipeline_lock.relabel(lock_token, 'forecast',
                                  crop=dataset_key(track))
        except Exception:                                       # noqa: BLE001
            pass

    t = threading.Thread(target=_run, args=(track, label, out_dir, log_path,
                                            args, username, composition,
                                            clean_cfg),
                         kwargs={'trigger': trigger, 'run_group': run_group},
                         daemon=True)
    t.start()
    job_state.start_heartbeat(lambda: _heartbeat(run_id))
    return True, f'Fit & Backtest started for {track_crop(track)}.'


def _run(track, label, out_dir, log_path, args, username, composition, cfg,
         trigger=None, run_group=None):
    """Background worker: run the subprocess, verify, then register the version."""
    status, detail, version_id, rc = 'Success', '', None, None
    try:
        with open(log_path, 'w', encoding='utf-8') as logf:
            proc = subprocess.Popen(args, cwd=BASE_DIR, stdout=logf,
                                    stderr=subprocess.STDOUT)
            rc = proc.wait()
        # Keep the run log inside the version directory too, so the exported
        # package is self-contained.
        try:
            shutil.copy2(log_path, os.path.join(out_dir, 'run.log'))
        except OSError:
            pass

        if rc != 0:
            status = 'Failed'
            detail = (f'exit code {rc} — see {os.path.basename(log_path)}. '
                      f'The previous active forecast is unchanged.')
        else:
            with _lock:
                _job['phase'] = 'verifying'
                _save_job_locked()
            ok, problems = _verify_run_outputs(out_dir)
            if not ok:
                status = 'Failed'
                detail = ('output verification failed: ' + '; '.join(problems)
                          + '. The previous active forecast is unchanged.')
            else:
                version_id, detail = _insert_version(
                    track, label, out_dir, log_path, username, composition, cfg)
                if trigger in AUTO_ACTIVATE_TRIGGERS:
                    detail = _activate_automatically(version_id, label,
                                                     username, detail)
    except Exception as exc:
        status = 'Failed'
        detail = f'{type(exc).__name__}: {exc}'

    if status == 'Failed':
        # A failed run leaves NO registry row, so nothing can point at it and
        # the active version is untouched. The artifacts and log are kept for
        # diagnosis.
        log_action('Forecast Run Failure', target=label, status='Failed',
                   details=detail[:900], username=username)
    else:
        log_action('Forecast Backtest Finish', target=label, status='Success',
                   details=detail[:900], username=username)

    # The durable record, success or failure -- pipeline_runs, never
    # forecast_versions (see app/pipeline_runs.py). A failure's reason is read
    # from the file the runner stopped at, not reduced to its exit code.
    # record_forecast_run_safely never raises: bookkeeping cannot strand the
    # job slot below.
    _record_run(track, label, out_dir, log_path, username, status, detail,
                version_id, rc, trigger=trigger, run_group=run_group)

    with _lock:
        _job.update({
            'running': False, 'phase': None,
            'last_result': {
                'track': track, 'label': label, 'status': status,
                'detail': detail, 'version_id': version_id,
                'log_path': log_path, 'version_dir': out_dir,
                'finished_at': datetime.now().strftime('%b %d, %Y %I:%M:%S %p'),
                'elapsed_seconds': (round(time.time() - _job['started_ts'], 1)
                                    if _job.get('started_ts') else None),
                'run_id': _job.get('run_id'),
            },
        })
        _save_job_locked()


#: Forecasts produced by the automated pipeline -- a dataset import, restore
#: or "Retrain now" -- go live on their own; the approval step was removed at
#: the administrator's request. Those are now the ONLY forecast runs: Forecast
#: Model Management and its manual Fit & Backtest button were removed. A run
#: started any other way (the engine still accepts trigger='manual') is not in
#: this set and is left as a draft for the version history.
AUTO_ACTIVATE_TRIGGERS = frozenset(('upload', 'restore', 'retrain'))

AUTO_ACTOR = '%s (automatic)'
AUTO_NOTE = 'Approved and activated automatically by the dataset pipeline.'


def _activate_automatically(version_id, label, username, detail):
    """Approve and activate a pipeline-produced forecast. Returns the run's
    detail text, saying plainly whether it went live. Never raises.

    The same two calls an administrator made by hand (approve(), then
    activate()), with the same package verification and single-transaction
    flip -- only the actor is now "<user> (automatic)". A refusal leaves the
    previous forecast live and the new version as a draft on Forecast Model
    Management, where it can still be approved by hand.
    """
    actor = AUTO_ACTOR % (username or 'system')
    try:
        ok, msg = approve(version_id, actor, note=AUTO_NOTE)
        if ok:
            ok, msg = activate(version_id, actor)
    except Exception as exc:                                    # noqa: BLE001
        ok, msg = False, 'internal error: %s' % exc
    if ok:
        return ('%s registered and activated automatically -- it is now the '
                'live forecast.' % label)
    return ('%s registered, but it could not be activated automatically: %s '
            'The previous forecast is still live; the new version is in the '
            'forecast version history on Dataset Management, where Restore '
            'puts it live.' % (label, msg))


def _record_run(track, label, out_dir, log_path, username, status, detail,
                version_id, rc, trigger=None, run_group=None):
    from app import pipeline_runs as pr
    pr.record_forecast_run_safely(
        DB_PATH, track=track, label=label, run_dir=out_dir, log_path=log_path,
        username=username, failed=(status == 'Failed'), detail=detail,
        version_id=version_id, rc=rc, started_at=_job.get('started_at'),
        started_ts=_job.get('started_ts'),
        trigger=trigger or pr.TRIGGER_MANUAL, run_group=run_group)


#: How long a chained forecast may run before the pipeline stops waiting for
#: it. Generous on purpose: a real backtest of three candidates over a decade
#: of monthly history takes minutes, not hours.
CHAINED_TIMEOUT_SECONDS = 2 * 60 * 60


def run_chained(track, username, lock_token, run_group, timeout=None,
                poll=0.5, trigger=None):
    """Run a forecast inside a lock the CALLER holds, and wait for it.

    Phase 4 Stage 3. The classifier worker calls this after its own step, with
    the pipeline lock still held, so both systems judge the same dataset in the
    same window. Returns a summary dict and never raises.

    NO QUEUE. There is one forecast slot. If it is taken when this run's turn
    arrives -- a manual forecast for another crop, say -- this records
    "not produced: another forecast was running" and returns. Nothing queues,
    exactly as an upload itself never queues.

    The lock is NEVER released here; the classifier worker's finally owns it.
    """
    from app import pipeline_runs as pr
    # 'upload' or 'restore' -- what started the classifier run this follows.
    trigger = trigger or pr.TRIGGER_UPLOAD
    deadline = time.time() + (timeout or CHAINED_TIMEOUT_SECONDS)

    def _not_produced(reason):
        pr.record_safely(DB_PATH, system=pr.SYSTEM_FORECAST, track=track,
                         task='backtest', trigger=trigger,
                         run_group=run_group, outcome=pr.OUTCOME_NOT_PRODUCED,
                         stage='slot', reason=reason, started_by=username)
        return {'started': False, 'outcome': pr.OUTCOME_NOT_PRODUCED,
                'reason': reason}

    busy = get_status()
    if busy.get('running'):
        return _not_produced(
            'No forecast was produced: another forecast was running (%s).'
            % (busy.get('label') or 'another run'))

    ok, msg = start_backtest(track, username, lock_token=lock_token,
                             run_group=run_group, trigger=trigger)
    if not ok:
        # Classified by the slot's actual state, never by matching the text of
        # the refusal: a forecast that started between the check above and this
        # call is the no-queue case; anything else is a genuine fault.
        if get_status().get('running'):
            return _not_produced(
                'No forecast was produced: another forecast was running (%s).'
                % msg)
        pr.record_safely(DB_PATH, system=pr.SYSTEM_FORECAST, track=track,
                         task='backtest', trigger=trigger,
                         run_group=run_group, outcome=pr.OUTCOME_FAILED,
                         stage='launch', reason=msg, started_by=username)
        return {'started': False, 'outcome': pr.OUTCOME_FAILED, 'reason': msg}

    # Wait, keeping the borrowed lock's heartbeat fresh: this thread is what
    # keeps the lock alive now, and a lock that stops beating goes stale and
    # can be taken from under the run.
    last_beat = time.time()
    # This process's own slot: the run being waited on was started just above,
    # in this process (see _local_status for why not the shared view).
    while _local_status().get('running') and time.time() < deadline:
        time.sleep(poll)
        if lock_token and time.time() - last_beat >= pipeline_lock.HEARTBEAT_SECONDS:
            last_beat = time.time()
            try:
                pipeline_lock.heartbeat(lock_token)
            except Exception:                                   # noqa: BLE001
                pass
    result = _local_status().get('last_result') or {}
    return {'started': True, 'status': result.get('status'),
            'label': result.get('label'), 'detail': result.get('detail'),
            'version_id': result.get('version_id')}


def _verify_run_outputs(out_dir):
    problems = []
    for name in REQUIRED_ARTIFACTS:
        path = os.path.join(out_dir, name)
        if not os.path.exists(path):
            problems.append(f'missing {name}')
        elif os.path.getsize(path) == 0:
            problems.append(f'{name} is empty')
    if problems:
        return False, problems
    try:
        with open(os.path.join(out_dir, 'forecast_output.json'), 'r',
                  encoding='utf-8') as f:
            payload = json.load(f)
        if not (payload.get('forecast') or {}).get('point'):
            problems.append('forecast_output.json carries no point estimates')
    except (OSError, ValueError) as exc:
        problems.append(f'forecast_output.json unreadable: {exc}')
    return (not problems), problems


def _insert_version(track, label, out_dir, log_path, username, composition, cfg):
    """Register a completed run. ALWAYS draft + inactive — never auto-activates."""
    def load(name):
        try:
            with open(os.path.join(out_dir, name), 'r', encoding='utf-8') as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    output = load('forecast_output.json')
    metrics = load('forecast_metrics.json')
    readiness = load('readiness_report.json')
    backtest = load('backtest_results.json')
    diagnostics = load('diagnostics.json')
    validation = load('validation.json')
    config = load('forecast_config.json')

    champ = metrics.get('champion') or {}
    cm = champ.get('metrics') or {}
    design = metrics.get('backtest_design') or {}
    champ_result = (backtest.get('results') or {}).get(champ.get('champion')) or {}
    n_valid_folds = champ_result.get('valid_folds')
    facts = output.get('facts') or {}
    prov = output.get('provenance') or {}
    fc = output.get('forecast') or {}

    conn = _db()
    cur = conn.execute(
        """INSERT INTO forecast_versions
           (track, crop, version_label, archive_dir, engine_version, created_by,
            run_log_path, dataset_key, dataset_file, dataset_fingerprint,
            series_fingerprint, dataset_rows, n_real, n_generated, composition,
            series_start, series_end, n_months, n_active_months, n_zero_months,
            forecast_scope, readiness_status, readiness_json,
            backtest_design_json, candidates_json, metrics_json,
            diagnostics_json, n_valid_folds, champion_method, champion_reason,
            runner_up_method, champion_delta, primary_metric,
            primary_metric_value, mae, rmse, smape, mase, coverage80,
            coverage95, confidence, horizon_months, forecast_start,
            forecast_end, validation_status, validation_json, limitations_json,
            warnings_json, run_status, approval_status, activation_status,
            active)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,
                   ?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0)""",
        (track, track_crop(track), label, _rel_to_base(out_dir),
         config.get('engine_version'), username, _rel_to_base(log_path),
         dataset_key(track), config.get('dataset_file'),
         config.get('dataset_fingerprint'), config.get('series_fingerprint'),
         facts.get('total_records'), prov.get('n_real'), prov.get('n_synth'),
         composition, facts.get('start'), facts.get('end'), facts.get('n_months'),
         facts.get('n_active_months'), facts.get('n_zero_months'),
         output.get('scope'), readiness.get('status'), json.dumps(readiness),
         json.dumps(design),
         json.dumps([{'key': k, 'label': r.get('label'),
                      'valid_folds': r.get('valid_folds'),
                      'failed_folds': r.get('failed_folds'),
                      'metrics': r.get('metrics')}
                     for k, r in (backtest.get('results') or {}).items()]),
         json.dumps(metrics), json.dumps(diagnostics), n_valid_folds,
         champ.get('champion'), champ.get('reason'), champ.get('runner_up'),
         champ.get('delta_mase'), champ.get('primary_metric'),
         champ.get('primary_metric_value'),
         cm.get('mae'), cm.get('rmse'), cm.get('smape'), cm.get('mase'),
         cm.get('coverage80'), cm.get('coverage95'), champ.get('confidence'),
         fc.get('horizon'),
         (fc.get('dates') or [None])[0], (fc.get('dates') or [None])[-1],
         validation.get('status', 'passed'), json.dumps(validation),
         json.dumps(output.get('limitations') or []),
         json.dumps([w.get('text') for w in (readiness.get('warnings') or [])]),
         'backtested', 'draft', 'never'))
    conn.commit()
    version_id = cur.lastrowid
    conn.close()
    detail = (f'candidate registered as {label} (method '
              f'{champ.get("champion")}, MASE {champ.get("primary_metric_value")}). '
              f'NOT active — administrator approval and activation required.')
    return version_id, detail


# ── Synchronous readiness validation (stage 1) ────────────────────────────────

def validate_dataset(track, username=None, composition='all', write_audit=True):
    """Stage 1: Validate Forecast Dataset. Fast, synchronous, read-only.

    Creates no version and changes no state — it answers "is this dataset fit
    for forecasting, and why".
    """
    if not valid_track(track):
        return {'available': False, 'reason': 'Unknown forecast track.'}
    if composition not in COMPOSITIONS:
        composition = 'all'
    from src import forecasting as F
    from src import analytics

    crop = track_crop(track)
    dataset_path = analytics.CROP_TRAINING_CSV.get(crop)
    fp = current_dataset_fingerprint(track) or F.file_fingerprint(dataset_path)
    active = active_version(track)
    s = F.build_series(crop, composition=composition)
    facts = F.series_facts(s)
    readiness = F.assess_readiness(
        crop, s, facts, analytics.crop_provenance().get(crop, {}),
        dataset_path=dataset_path, dataset_fingerprint=fp,
        composition=composition,
        active_fingerprint=(active or {}).get('dataset_fingerprint'))
    readiness['available'] = True
    readiness['design_preview'] = F.design_backtest(facts['n_months'])
    if write_audit:
        log_action('Forecast Dataset Validation', target=track,
                   status='Success' if readiness['can_backtest'] else 'Failed',
                   details=f'{readiness["status"]}: {readiness["reason"]}'[:900],
                   username=username)
    return readiness


# ── Approval ──────────────────────────────────────────────────────────────────

def approve(version_id, username, note=''):
    """Mark a candidate approved. Does NOT activate it."""
    version = get_version(version_id)
    if not version:
        return False, 'Unknown forecast version.'
    if not valid_track(version['track']):
        return False, 'Version references an unknown track.'
    if version['approval_status'] == 'approved':
        return False, 'This version is already approved.'
    if version['run_status'] != 'backtested':
        return False, 'Only a completed backtest candidate can be approved.'
    ok, problems = verify_package(version)
    if not ok:
        return False, 'Package verification failed: ' + '; '.join(problems)

    conn = _db()
    conn.execute("UPDATE forecast_versions SET approval_status = 'approved', "
                 "approved_by = ?, approved_at = CURRENT_TIMESTAMP, "
                 "approval_note = ? WHERE id = ?",
                 (username, (note or '')[:500], int(version_id)))
    conn.commit()
    conn.close()
    log_action('Forecast Candidate Approval', target=version['version_label'],
               details=(f'{version["track"]}: method {version["champion_method"]}, '
                        f'MASE {version["primary_metric_value"]}, '
                        f'dataset fingerprint {version["dataset_fingerprint"]}'),
               username=username)
    return True, (f'{version["version_label"]} approved. It is still NOT active — '
                  f'use Activate Selected Model to put it live.')


def reject(version_id, username, note=''):
    version = get_version(version_id)
    if not version:
        return False, 'Unknown forecast version.'
    if version['active']:
        return False, 'Cannot reject the currently active forecast version.'
    conn = _db()
    conn.execute("UPDATE forecast_versions SET approval_status = 'rejected', "
                 "approval_note = ? WHERE id = ?",
                 ((note or '')[:500], int(version_id)))
    conn.commit()
    conn.close()
    log_action('Forecast Candidate Approval', target=version['version_label'],
               status='Failed',
               details=f'Rejected: {(note or "no reason given")[:400]}',
               username=username)
    return True, f'{version["version_label"]} rejected.'


# ── Activation ────────────────────────────────────────────────────────────────

def activate(version_id, username, is_restore=False):
    """Activate an approved forecast version. Returns (ok, message).

    Phase A re-verifies the package (read-only — a failure here writes nothing
    that could disturb the current active version). Phase B is a single
    BEGIN IMMEDIATE transaction that takes the write lock up front, so the
    deactivate and activate statements can never be separated by a lock failure.
    Phase C is idempotent cache/audit work whose failure is cosmetic.
    """
    version = get_version(version_id)
    if not version:
        return False, 'Unknown forecast version.'
    track = version['track']
    if not valid_track(track):
        return False, 'Version references an unknown track.'

    # ── Phase A: pre-flight, read-only ───────────────────────────────────────
    if version['approval_status'] != 'approved':
        return False, ('This version has not been approved. Approve the '
                       'recommended model before activating it.')
    if version['validation_status'] not in (None, '', 'passed'):
        return False, (f'This version failed forecast validation '
                       f'({version["validation_status"]}) and cannot be activated.')
    if version['active']:
        return False, 'This version is already active.'
    ok, problems = verify_package(version)
    if not ok:
        reason = 'Package verification failed: ' + '; '.join(problems)
        conn = _db()
        conn.execute("UPDATE forecast_versions SET activation_status = "
                     "'activation_failed', failure_reason = ? WHERE id = ?",
                     (reason[:900], int(version_id)))
        conn.commit()
        conn.close()
        log_action('Forecast Version Activation', target=version['version_label'],
                   status='Failed',
                   details=(reason + ' — the previous active forecast was '
                            'retained.')[:900],
                   username=username)
        return False, (reason + ' The previously active forecast has been '
                                'retained and is still serving the public page.')

    # ── Phase B: the flip, one transaction ───────────────────────────────────
    prev_label = None
    conn = sqlite3.connect(DB_PATH, timeout=15, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute('PRAGMA busy_timeout = 15000')
        conn.execute('BEGIN IMMEDIATE')
        prev = conn.execute("SELECT id, version_label FROM forecast_versions "
                            "WHERE track = ? AND active = 1", (track,)).fetchone()
        prev_label = prev['version_label'] if prev else None
        conn.execute("UPDATE forecast_versions SET active = 0, "
                     "activation_status = 'superseded', "
                     "deactivated_at = CURRENT_TIMESTAMP "
                     "WHERE track = ? AND active = 1", (track,))
        conn.execute("UPDATE forecast_versions SET active = 1, "
                     "activation_status = 'active', activated_by = ?, "
                     "activated_at = CURRENT_TIMESTAMP, failure_reason = NULL "
                     "WHERE id = ?", (username, int(version_id)))
        conn.execute('COMMIT')
    except sqlite3.Error as exc:
        try:
            conn.execute('ROLLBACK')
        except sqlite3.Error:
            pass
        conn.close()
        log_action('Forecast Version Activation', target=version['version_label'],
                   status='Failed', details=f'Database error: {exc}'[:900],
                   username=username)
        return False, (f'Activation failed ({exc}). Nothing was changed — the '
                       f'previously active forecast is still live.')
    finally:
        try:
            conn.close()
        except sqlite3.Error:
            pass

    # ── Phase C: post-commit ─────────────────────────────────────────────────
    try:
        from app import forecast_active
        forecast_active.invalidate(track_crop(track))
    except Exception:
        pass
    action = 'Forecast Version Restore' if is_restore else 'Forecast Version Activation'
    log_action(action, target=version['version_label'],
               details=(f'{track}: {prev_label or "none"} -> '
                        f'{version["version_label"]}; method '
                        f'{version["champion_method"]}, dataset fingerprint '
                        f'{version["dataset_fingerprint"]}'),
               username=username)
    verb = 'restored' if is_restore else 'activated'
    return True, (f'{version["version_label"]} is now the active forecast for '
                  f'{track_crop(track)} ({verb}).'
                  + (f' Previous version {prev_label} was archived.'
                     if prev_label else ''))


def restorable(version):
    """Can this version be put live from the forecast version history?

    Any completed backtest that passed validation, is not live and still has its
    package on disk -- approved or not. Forecast Model Management (with its
    Approve button) was removed; a version that never went live automatically
    can only be put live from the history now, and restore_any() records the
    decision when it does.
    """
    if not version or version.get('active'):
        return False
    if version.get('run_status') != 'backtested':
        return False
    if version.get('validation_status') not in (None, '', 'passed'):
        return False
    vdir = version_dir(version)
    return bool(vdir and os.path.isdir(vdir))


def restore_any(version_id, username):
    """Put a version live from the forecast version history. (ok, message).

    An approved version goes through restore() unchanged. One that was never
    approved (a draft whose automatic activation did not happen, or one from
    before approval was removed) is approved first, recorded against the
    administrator who restored it, then activated -- the same two calls the
    old page made by hand, so the decision is never missing from the record.
    """
    version = get_version(version_id)
    if not version:
        return False, 'Unknown forecast version.'
    if not restorable(version):
        return False, ('This forecast version cannot be restored (it is live, '
                       'did not complete a backtest, failed validation, or its '
                       'files are missing). Nothing was changed.')
    if version['approval_status'] != 'approved':
        ok, msg = approve(version_id, username,
                          note='Activated from the forecast version history.')
        if not ok:
            return False, msg
    return activate(version_id, username, is_restore=True)


def restore(version_id, username):
    """Restore a previous version. Same code path, same guarantees."""
    version = get_version(version_id)
    if not version:
        return False, 'Unknown forecast version.'
    if version['approval_status'] != 'approved':
        return False, ('Only a previously approved version can be restored. '
                       'This version was never approved.')
    return activate(version_id, username, is_restore=True)


# ── Removal ───────────────────────────────────────────────────────────────────
#
# Takes a track's active forecast out of service without activating another.
# Like activation it is a pure pointer flip: the version directory and its row
# stay exactly as they are, so the removed version is still approved and can be
# put back with the existing Restore control (restore() -> activate()). There is
# deliberately no file deletion here -- nothing to snapshot, nothing to lose.

def remove_refusal(track):
    """Why removing `track`'s active forecast must not happen now, or None.

    Separate from remove_active() so the dataset cascade can ask the SAME
    question before it touches anything (app/dataset_restore). Does not check
    the pipeline lock -- remove_active() takes it, and the cascade already
    holds it.
    """
    if not valid_track(track):
        return 'Unknown forecast track.'
    job = get_status()
    if job.get('running') and job.get('track') == track:
        return ('A forecast run for %s is in progress. Wait for it to finish '
                'before removing the active forecast.' % track_crop(track))
    if not active_version(track):
        return 'There is no active forecast for %s to remove.' % track_crop(track)
    return None


def _remove_active_unlocked(track, username):
    reason = remove_refusal(track)
    if reason:
        return False, reason, None

    conn = sqlite3.connect(DB_PATH, timeout=15, isolation_level=None)
    conn.row_factory = sqlite3.Row
    label = None
    try:
        conn.execute('PRAGMA busy_timeout = 15000')
        conn.execute('BEGIN IMMEDIATE')
        row = conn.execute("SELECT id, version_label FROM forecast_versions "
                           "WHERE track = ? AND active = 1", (track,)).fetchone()
        if row is None:
            conn.execute('ROLLBACK')
            return False, ('There is no active forecast for %s to remove.'
                           % track_crop(track)), None
        label, vid = row['version_label'], row['id']
        conn.execute("UPDATE forecast_versions SET active = 0, "
                     "activation_status = 'removed', "
                     "deactivated_at = CURRENT_TIMESTAMP WHERE id = ?", (vid,))
        conn.execute('COMMIT')
    except sqlite3.Error as exc:
        try:
            conn.execute('ROLLBACK')
        except sqlite3.Error:
            pass
        log_action('Forecast Version Removed', target=label or track,
                   status='Failed', details=f'Database error: {exc}'[:900],
                   username=username)
        return False, (f'Could not remove the active forecast ({exc}). '
                       f'Nothing was changed.'), None
    finally:
        try:
            conn.close()
        except sqlite3.Error:
            pass

    try:
        from app import forecast_active
        forecast_active.invalidate(track_crop(track))
    except Exception:
        pass
    log_action('Forecast Version Removed', target=label,
               details=(f'{track}: {label} -> none. The version is kept and '
                        f'can be restored.'),
               username=username)
    return True, (f'The active {track_crop(track)} forecast ({label}) was '
                  f'removed. The version is kept and can be restored.'), {
        'track': track, 'version_label': label, 'version_id': vid}


def restore_removed(track, username):
    """Put back the forecast the dataset cascade took out of service.

    Returns (ok, message), or (None, reason) when there is nothing to put back
    -- no version of this track was ever removed, or one is already live.

    For a RESTORE-triggered pipeline whose own forecast did not go live
    (app/mlops.py): the restored table is the one this version was fitted on,
    so reviving it replaces like with like. Uses restore() -> activate(), the
    same verified path as the Restore button, so a package that no longer
    verifies is refused rather than activated.
    """
    if not valid_track(track):
        return None, 'Unknown forecast track.'
    if active_version(track):
        return None, 'A forecast is already live.'
    conn = _db()
    try:
        row = conn.execute(
            "SELECT id, version_label FROM forecast_versions "
            "WHERE track = ? AND activation_status = 'removed' "
            "ORDER BY deactivated_at DESC, id DESC LIMIT 1", (track,)).fetchone()
    finally:
        conn.close()
    if row is None:
        return None, 'No removed forecast to put back.'
    ok, msg = restore(row['id'], username)
    if ok:
        return True, ('%s, removed with the dataset, is live again because '
                      'this data did not produce a new forecast.'
                      % row['version_label'])
    return False, ('%s could not be put back: %s' % (row['version_label'], msg))


def remove_active(track, username, lock_token=None):
    """Take `track`'s active forecast out of service. (ok, message, info).

    Refused while the pipeline lock is held -- a training or forecast run for
    any crop -- exactly like every other destructive action. `lock_token` lets
    a caller that already holds the lock (the dataset cascade) run this inside
    it instead of being refused by itself.
    """
    if not valid_track(track):
        return False, 'Unknown forecast track.', None
    try:
        with pipeline_lock.held('forecast_remove', crop=dataset_key(track),
                                owner=username, token=lock_token):
            return _remove_active_unlocked(track, username)
    except pipeline_lock.PipelineBusy as exc:
        return False, str(exc), None


# ── State machine ─────────────────────────────────────────────────────────────

def forecast_status(track):
    """Settled + transient state for a track.

    Transient states (Validating / Backtesting / Activating) are DERIVED from
    the live job rather than persisted, exactly as mlops.model_status() derives
    'Training'. A process crash therefore cannot strand a track mid-state.
    """
    if not valid_track(track):
        return {'state': S_NONE, 'tone': 'secondary', 'detail': 'Unknown track.'}

    job = get_status()
    if job.get('running') and job.get('track') == track:
        state = S_BACKTESTING if job.get('mode') == 'backtest' else S_VALIDATING
        return {'state': state, 'tone': STATE_TONE[state],
                'detail': f'Started {job.get("started_at")} by '
                          f'{job.get("started_by")}.',
                'running': True}

    last = job.get('last_result') or {}
    active = active_version(track)
    latest = latest_version(track)
    current_fp = current_dataset_fingerprint(track)

    # Is the dataset this track forecasts from still there? Asked through
    # mlops.dataset_state, the same probe the classifier's status uses, so the
    # two sides of one crop cannot disagree about whether its data exists.
    # Below a running job (a run in flight describes itself) and above
    # everything that describes the ACTIVE forecast, because a projection
    # standing on a dataset that is gone must say so before it says anything
    # else about itself.
    if _dataset_is_removed(track):
        detail = ('There is no %s data in the current dataset. The '
                  'forecast below is the last one approved from it; it cannot '
                  'be revalidated or rerun until %s data is imported or '
                  'restored.' % (track_crop(track), track_crop(track)))
        if not active:
            detail = ('There is no %s data in the current dataset. No '
                      'forecast can be validated or run until %s data is '
                      'imported or restored.' % (track_crop(track), track_crop(track)))
        out = {'state': S_DATASET_REMOVED, 'tone': STATE_TONE[S_DATASET_REMOVED],
               'detail': detail, 'running': False, 'dataset_removed': True}
        if active:
            out.update(active_label=active['version_label'],
                       active_method=active['champion_method'])
        return out

    if last.get('track') == track and last.get('status') == 'Failed' and not active:
        return {'state': S_BACKTEST_FAILED, 'tone': STATE_TONE[S_BACKTEST_FAILED],
                'detail': last.get('detail', ''), 'running': False}

    pending = None
    if latest and not latest['active']:
        if latest['approval_status'] == 'draft':
            pending = S_AWAITING_APPROVAL
        elif latest['approval_status'] == 'approved':
            pending = S_CANDIDATE_READY

    if active:
        from src import forecasting as F
        match = F.dataset_match_state(current_fp, active.get('dataset_fingerprint'))
        if match == F.DATASET_MATCH_CHANGED:
            return {
                'state': S_NEEDS_REVALIDATION, 'tone': STATE_TONE[S_NEEDS_REVALIDATION],
                'detail': ('The managed dataset changed after this forecast was '
                           'approved. Historical charts use the latest dataset; '
                           'the projection still comes from the previous approved '
                           'forecast version.'),
                'active_label': active['version_label'],
                'active_method': active['champion_method'],
                'dataset_match': match,
                'stale': True, 'pending_state': pending, 'running': False}
        if match == F.DATASET_MATCH_UNVERIFIED:
            # An unreadable dataset (or a version with no recorded fingerprint)
            # makes the comparison impossible. That is disclosed as unknown —
            # it must NEVER fall through to the Active branch below.
            return {
                'state': S_DATASET_UNVERIFIED, 'tone': STATE_TONE[S_DATASET_UNVERIFIED],
                'detail': (('The managed dataset for this crop could not be read, '
                            'so it cannot be confirmed as the one this forecast '
                            'was approved against.')
                           if not current_fp else
                           ('This forecast version records no dataset fingerprint, '
                            'so it cannot be matched against the managed dataset.')),
                'active_label': active['version_label'],
                'active_method': active['champion_method'],
                'dataset_match': match,
                'stale': True, 'pending_state': pending, 'running': False}
        return {'state': S_ACTIVE, 'tone': STATE_TONE[S_ACTIVE],
                'detail': (f'Active since {active.get("activated_at") or "—"} '
                           f'(method {active.get("champion_method")}).'),
                'active_label': active['version_label'],
                'active_method': active['champion_method'],
                'dataset_match': match,
                'stale': False, 'pending_state': pending, 'running': False}

    if latest and latest['activation_status'] == 'activation_failed':
        return {'state': S_ACTIVATION_FAILED, 'tone': STATE_TONE[S_ACTIVATION_FAILED],
                'detail': latest.get('failure_reason') or 'Activation failed.',
                'running': False}
    if pending:
        return {'state': pending, 'tone': STATE_TONE[pending],
                'detail': (f'{latest["version_label"]} is ready. '
                           + ('Approve it to continue.'
                              if pending == S_AWAITING_APPROVAL
                              else 'Activate it to put it live.')),
                'candidate_label': latest['version_label'], 'running': False}
    return {'state': S_NONE, 'tone': STATE_TONE[S_NONE],
            'detail': ('No forecast has been fitted and approved for this crop '
                       'yet. Validate the dataset, then run Fit & Backtest.'),
            'running': False}


def all_track_summaries():
    """Crop summary cards for the admin landing view."""
    from src import forecasting as F
    from src import analytics
    out = []
    for track, crop in F.FORECAST_TRACKS.items():
        status = forecast_status(track)
        active = active_version(track)
        prov = analytics.crop_provenance().get(crop, {})
        try:
            s = F.build_series(crop)
            facts = F.series_facts(s)
        except Exception:
            facts = F.series_facts(None)
        out.append({
            'track': track, 'crop': crop,
            'dataset_key': dataset_key(track),
            'dataset_rows': prov.get('n_total'),
            'n_real': prov.get('n_real'), 'n_synth': prov.get('n_synth'),
            'coverage': facts['coverage_label'],
            'n_months': facts['n_months'],
            'n_active_months': facts['n_active_months'],
            'n_zero_months': facts['n_zero_months'],
            'status': status,
            'active_version': active['version_label'] if active else None,
            'active_method': active['champion_method'] if active else None,
            'active_metric': active['primary_metric_value'] if active else None,
            'dataset_fingerprint': current_dataset_fingerprint(track),
            'forecast_fingerprint': active['series_fingerprint'] if active else None,
            'version_count': len(list_versions(track, limit=999)),
        })
    return out
