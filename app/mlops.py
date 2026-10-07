"""ML Management engine — runs the existing pipeline scripts in a background
subprocess (one at a time), archives model versions, and reads the metrics
reports the pipeline already produces.

It never duplicates any training logic: every task is dispatched through
scripts/run_admin_task.py, which calls the same run_*() entry points that
run_pipeline.py uses.
"""
import glob
import json
import os
import shutil
import sqlite3
import subprocess
import threading
# Bound directly, not reached through `subprocess.`: tests (and anything else)
# may replace this module's `subprocess` attribute to intercept Popen, and the
# heartbeat loop must still recognise a timeout.
from subprocess import TimeoutExpired as _TimeoutExpired
import time
import uuid
from datetime import datetime

from app import job_state
from app import pipeline_lock
from app.db import DB_PATH, log_action

from src import interpreter
from src import paths as P

BASE_DIR    = os.path.dirname(os.path.dirname(__file__))
MODELS_DIR  = os.path.join(BASE_DIR, 'models')
VERSIONS_DIR = os.path.join(MODELS_DIR, 'versions')
ML_LOG_DIR  = os.path.join(BASE_DIR, 'logs', 'ml')
RUNNER      = os.path.join(BASE_DIR, 'scripts', 'run_admin_task.py')
EDA_DIR     = os.path.join(BASE_DIR, 'eda_output')
EDA_REPORT  = os.path.join(BASE_DIR, 'EDA_REPORT.md')
ML_RUN_BACKUP_DIR = os.path.join(BASE_DIR, 'backups', 'ml_runs')

# Which managed datasets each model track is trained from (drives the
# dataset↔model fingerprint match and the "Needs Retraining" status).
TRACK_DATASETS = {
    'rice':     ['rice'],         # data/processed/features.csv
    'mango':    ['mango'],
    'eggplant': ['eggplant'],
    # LEGACY. Mango and Eggplant used to be one 'crops' track, trained together
    # from both tables in a single run. Retained, never written to again, so the
    # crops_v* rows already in model_versions stay readable and restorable.
    'crops':    ['mango', 'eggplant'],
}

#: Tracks that exist only to keep historical versions resolvable. Nothing trains
#: them, and the UI must not offer them as something to train or remove.
LEGACY_TRACKS = frozenset({'crops'})

#: Which legacy track answers for a per-crop track that has no version of its
#: own yet. See resolve_active() and dataset_fingerprint_for().
LEGACY_TRACK_OF = {'mango': 'crops', 'eggplant': 'crops'}

# Files that make up each deployable model track (used for pre-training
# snapshots, failure rollback, and version archives).
TRACK_FILES = {
    'rice': ['pest_model.pkl', 'severity_model.pkl', 'pest_categories.pkl',
             'feature_cols.pkl', 'evaluation_results.json'],
    # Each crop carries its OWN feature-order contract and metrics report, so a
    # restore of one crop's archive never depends on the other crop's training
    # run having left the right shared file on disk.
    'mango': ['mango_pest_rf.pkl', 'mango_severity_rf.pkl',
              'mango_pest_categories.pkl', 'mango_feature_cols.pkl',
              'mango_model_report.json'],
    'eggplant': ['eggplant_pest_rf.pkl', 'eggplant_severity_rf.pkl',
                 'eggplant_pest_categories.pkl', 'eggplant_feature_cols.pkl',
                 'eggplant_model_report.json'],
    # LEGACY, unchanged: this is the exact file set every existing crops_v*
    # archive contains, and model_restore refuses a track it cannot resolve
    # here. Never written to again.
    'crops': ['mango_pest_rf.pkl', 'mango_severity_rf.pkl',
              'mango_pest_categories.pkl', 'eggplant_pest_rf.pkl',
              'eggplant_severity_rf.pkl', 'eggplant_pest_categories.pkl',
              'crop_feature_cols.pkl', 'crop_models_report.json'],
}

# Artifacts that belong with a track's package but are NOT part of the required
# set above. They are copied into new version archives so a restored package can
# stay internally consistent, and restored only when the archive contains them —
# every archive created before this was added has none of them, and those
# versions must remain restorable. See app/model_restore.py.
COMPANION_FILES = {
    # test_split.pkl is written by training and read back by evaluate_model.
    # It belongs to the version that produced it: archived and restored WITH
    # it, or Evaluate scores a restored model on another run's held-out rows
    # -- rows that may be in that model's own training set. A companion, not a
    # required file, so every existing Rice archive (none carries it) stays
    # restorable; model_restore handles those archives explicitly.
    'rice': ['pest_label_map.pkl', 'severity_thresholds.pkl', 'test_split.pkl'],
    'mango': [],
    'eggplant': [],
    'crops': [],
}

#: Every value that may be written to model_versions.track.
#:
#: This REPLACES the SQL CHECK constraint the table used to carry. SQLite cannot
#: alter a CHECK in place, so admitting per-crop tracks meant rebuilding a live
#: table whose active=1 rows are the only pointer to the deployed classifiers
#: (app/schema_migrations.py). Validating in Python instead is the same decision,
#: for the same reason, in the same shape as forecast_ops.TRACKS — which was
#: built that way precisely because of this table.
#:
#: No value reaching the writers is user-controlled: _register_candidate takes
#: TASKS[task]['train_track'], model_removal.remove is gated by an abort(404) on
#: TRACK_LABELS, and model_restore reads a value the system itself wrote. This is
#: a backstop against a programming error, which is exactly what the CHECK was.
TRACKS = frozenset(TRACK_FILES)


def valid_track(track):
    """Server-side track validation. Every writer calls this before inserting."""
    return isinstance(track, str) and track in TRACKS


#: Review state of a model version (model_versions.status). NULL means the row
#: predates the review workflow. Validated here rather than by a CHECK
#: constraint -- the same decision as TRACKS above, for the same reason.
VERSION_STATUSES = frozenset(('candidate', 'approved', 'rejected'))


def valid_status(status):
    """None (a pre-review row) or one of VERSION_STATUSES."""
    return status is None or (isinstance(status, str)
                              and status in VERSION_STATUSES)


TASKS = {
    'eda': {
        'label': 'Run Exploratory Data Analysis',
        'script': 'eda.py',
        'icon': 'bi-search',
        'description': 'Regenerates the EDA plots and EDA_REPORT.md in eda_output/. '
                       'Read-only: no dataset or model is modified.',
        'warning': None,
        'train_track': None,
    },
    'train_rice': {
        'label': 'Train Rice Model (Decision Tree + Random Forest)',
        'script': 'src/train_model.py + src/evaluate_model.py',
        'icon': 'bi-cpu',
        'description': 'Trains the Rice pest Decision Tree and severity Random Forest '
                       'on the current Rice Training Dataset and evaluates them, as a '
                       'candidate awaiting your approval.',
        'warning': 'Does NOT replace the deployed Rice models. The result is staged '
                   'as a candidate for review; it goes live only when you approve it.',
        'train_track': 'rice',
    },
    # Mango and Eggplant are INDEPENDENT. There is deliberately no "train both"
    # task: each crop has its own dataset, its own action and its own model
    # version, and nothing in the UI may imply they move together. The old
    # combined 'train_crops' task is gone; the 'crops' TRACK survives only so
    # historical crops_v* versions stay restorable (see LEGACY_TRACKS).
    'train_mango': {
        'label': 'Train Mango Model (Random Forest)',
        'script': 'src/train_crop_rf.py',
        'icon': 'bi-cpu-fill',
        'description': 'Trains the Mango pest and severity Random Forests on the '
                       'current Mango Training Dataset and evaluates them, as a '
                       'candidate awaiting your approval.',
        'warning': 'Does NOT replace the deployed Mango models. The result is staged '
                   'as a candidate for review; it goes live only when you approve it.',
        'train_track': 'mango',
    },
    'train_eggplant': {
        'label': 'Train Eggplant Model (Random Forest)',
        'script': 'src/train_crop_rf.py',
        'icon': 'bi-cpu-fill',
        'description': 'Trains the Eggplant pest and severity Random Forests on the '
                       'current Eggplant Training Dataset and evaluates them, as a '
                       'candidate awaiting your approval.',
        'warning': 'Does NOT replace the deployed Eggplant models. The result is staged '
                   'as a candidate for review; it goes live only when you approve it.',
        'train_track': 'eggplant',
    },
    'evaluate': {
        'label': 'Evaluate Rice Models',
        'script': 'src/evaluate_model.py',
        'icon': 'bi-clipboard-data',
        'description': 'Re-runs the held-out test evaluation for the Rice models and '
                       'refreshes models/evaluation_results.json.',
        'warning': None,
        'train_track': None,
    },
}

#: Tasks that write models/ and therefore take the cross-process pipeline lock.
#: 'eda' writes only eda_output/ and EDA_REPORT.md, and only READS the Rice
#: table (whose writers replace it atomically), so it does not.
LOCKING_TASKS = frozenset(t for t, spec in TASKS.items()
                          if spec['train_track']) | {'evaluate'}

#: A run the readiness gate refused. Deliberately its own status rather than
#: 'Failed': nothing was trained and nothing was touched, so reporting it as a
#: failure would make model_status() call a perfectly healthy deployed model
#: "Training Failed".
STATUS_BLOCKED = 'Blocked'

NO_TEST_SPLIT_MESSAGE = (
    'The deployed Rice version has no stored test split -- it was restored from '
    'an archive made before the split was kept with each version. Evaluating it '
    'against another run\'s split could score it on rows it was trained on, so '
    'Evaluate is unavailable. Retrain Rice to evaluate it.')

# Every file (or glob) a task may create/overwrite, relative to BASE_DIR.
# Used for the timestamped pre-run backup, failure restore, and the
# post-run output verification that gates the "Success" status.
#
# THE TRAINING TASKS ARE DELIBERATELY ABSENT FROM BOTH DICTS.
#
# They used to list every models/ file they overwrote, plus training_ranges.json,
# because training deployed straight into models/ and a failed run had to be able
# to put the previous artifacts back. A training run now writes ONLY into its own
# candidate directory under models/versions/ and touches no deployed file at all,
# so there is nothing to back up, nothing to restore, and nothing in models/ whose
# freshness could be checked. A stale entry here would claim otherwise.
#
# Their verification moved to _verify_candidate(), which checks the candidate
# directory against the track's FULL required artifact set — see that function
# for why it is stricter than the manifest it replaces.
TASK_OUTPUTS = {
    'eda':        ['eda_output/*.png', 'EDA_REPORT.md'],
    'evaluate':   ['models/evaluation_results.json'],
}

#: Freshness verification for the non-staged tasks. Same entries today; kept as
#: a separate name because the two answer different questions (what to back up
#: vs. what proves the run happened) and have diverged before.
TASK_VERIFY = dict(TASK_OUTPUTS)

#: Tasks that stage their output as a candidate for review instead of deploying
#: it. Every task that trains a model, and only those.
STAGED_TASKS = frozenset(t for t, spec in TASKS.items() if spec['train_track'])

#: Side-car files a candidate carries beside its model artifacts.
#:
#: Deliberately NOT in TRACK_FILES or COMPANION_FILES. Those two sets define the
#: DEPLOYABLE package -- what model_restore copies into models/ and refuses an
#: archive for lacking. These describe the run that produced the package: they
#: are read from the archive directory and never deployed, so adding them to
#: either set would make every version archived before Stage 3 unrestorable for
#: the sake of two reports.
READINESS_FILE = 'readiness.json'
EDA_SNAPSHOT_FILE = 'eda_snapshot.json'

#: The out-of-distribution training envelope. One document covering all three
#: crops when deployed; a one-crop PARTIAL inside a candidate, which approval
#: merges into the deployed file. Names mirrored from src/build_training_ranges
#: rather than imported: this module must stay importable without pandas.
RANGES_FILE = 'training_ranges.json'
RANGES_PARTIAL_KEY = 'partial_crop'
RANGES_CROP_NAME = {'rice': 'Rice', 'mango': 'Mango', 'eggplant': 'Eggplant'}

_lock = threading.Lock()
_job = {
    'running': False,
    'task': None,
    'label': None,
    'started_at': None,
    'started_ts': None,    # epoch float — drives the client-side elapsed timer
    'phase': None,         # 'running' | 'verifying'
    'log_path': None,
    'started_by': None,
    'last_result': None,   # {'task','label','status','finished_at','detail',
                           #  'verified','elapsed_seconds','exit_code','run_id'}
    'run_id': None,        # identifies one run, so a page never shows another
                           # run's outcome as its own
    'updated_ts': None,    # when this copy last changed (see app/job_state)
    'heartbeat_ts': None,  # refreshed while a run is live
}

#: The job slot's cross-process mirror. _job is per worker process under
#: uWSGI; this file is what every OTHER worker reads -- see app/job_state.py
#: for the bug that made it necessary. Module-level so tests redirect it
#: (tests/conftest.py), exactly like pipeline_lock.LOCK_PATH.
JOB_STATE_PATH = os.path.join(MODELS_DIR, '_ml_job.json')


def _save_job_locked():
    """Mirror _job to the shared file. The caller holds _lock.

    Called after EVERY change to _job, so another worker never reports a state
    this one has already left. job_state.write never raises: losing the mirror
    costs other workers their view, it must not strand this slot.
    """
    now = time.time()
    _job['updated_ts'] = now
    if _job['running']:
        _job['heartbeat_ts'] = now
    job_state.write(JOB_STATE_PATH, dict(_job, pid=os.getpid()))


def _job_view():
    """The job slot as every process should report it: this process's copy
    when it owns the run or knows better, otherwise the shared record."""
    with _lock:
        local = dict(_job)
    return job_state.merged(local, job_state.read(JOB_STATE_PATH))


#: Recorded as the reviewer of a version the pipeline activated by itself, so
#: the version history and audit log say plainly that no person approved it.
AUTO_ACTOR = '%s (automatic)'
AUTO_NOTE = 'Activated automatically when training finished.'


def _restore_trigger():
    from app import pipeline_runs as pr
    return pr.TRIGGER_RESTORE


def _activate_automatically(version_label, username, lock_token):
    """Put a freshly registered version live. Returns (ok, message).

    The approval step was removed at the administrator's request: every
    successful training run goes live on its own, and the newest model always
    replaces the deployed one. This runs the SAME path Approve & Activate ran
    (model_review.approve -> model_restore.restore): the package is verified,
    the deployed files are snapshotted first, and the decision is written
    beside the active pointer -- only the reviewer is now "<user> (automatic)".

    Called from inside the run's worker, which still holds the job slot and the
    pipeline lock, hence `lock_token` and `pipeline_run=True`. Never raises: a
    fault here must not cost the run its lock or strand the slot.
    """
    try:
        from app import model_review
        conn = sqlite3.connect(DB_PATH, timeout=15)
        try:
            row = conn.execute('SELECT id FROM model_versions '
                               'WHERE version_label = ?',
                               (version_label,)).fetchone()
        finally:
            conn.close()
        if row is None:
            return False, 'the new version is not in the registry.'
        return model_review.approve(
            row[0], AUTO_ACTOR % (username or 'system'), note=AUTO_NOTE,
            lock_token=lock_token, pipeline_run=True)
    except Exception as exc:                                    # noqa: BLE001
        return False, 'internal error: %s' % exc


def _heartbeat(run_id):
    """One tick of the owner's heartbeat. False stops the thread."""
    with _lock:
        if not (_job['running'] and _job.get('run_id') == run_id):
            return False
        _save_job_locked()
    return True


# ------------------------------------------------------------------ metrics

def _load_json_at(dirpath, name):
    """Parse one JSON artifact from `dirpath`, or {} if absent/unreadable.

    The directory is a parameter because the same reports are read from two
    places now: models/ for the DEPLOYED model, and a candidate's own version
    directory for one awaiting review. Reading a candidate's metrics out of
    models/ would report the deployed model's numbers as the candidate's.
    """
    path = os.path.join(dirpath, name)
    if os.path.exists(path):
        try:
            with open(path) as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def _load_json(name):
    """One JSON artifact of the DEPLOYED model package."""
    return _load_json_at(MODELS_DIR, name)


def _write_json_at(dirpath, name, payload):
    """Write one JSON side-car into a candidate directory.

    Returns True on success. A side-car is descriptive, never load-bearing, so
    the caller treats a False as something to mention rather than something to
    fail the run over.
    """
    try:
        os.makedirs(dirpath, exist_ok=True)
        with open(os.path.join(dirpath, name), 'w', encoding='utf-8') as f:
            json.dump(payload, f, indent=2, default=str)
        return True
    except (OSError, TypeError, ValueError):
        return False


def read_readiness(vdir):
    """The readiness record stored with a version, or {}."""
    return _load_json_at(vdir, READINESS_FILE) if vdir else {}


def write_readiness(vdir, payload):
    """Store the readiness record alongside a candidate's artifacts."""
    return _write_json_at(vdir, READINESS_FILE, payload)


def read_eda_snapshot(vdir):
    """The EDA snapshot stored with a version, or {}.

    Pinned to the exact table the candidate trained on: taken while the pipeline
    lock was held, so nothing could rewrite the dataset between the snapshot and
    the fit. Reading the LIVE dataset's EDA on the approval page instead would
    describe whatever the file holds today, which is the one thing a reviewer
    must not be shown when deciding about a model trained days ago.
    """
    return _load_json_at(vdir, EDA_SNAPSHOT_FILE) if vdir else {}


def _metric_row(d):
    cv = (d or {}).get('cross_validation', {})
    return {
        'accuracy':  (d or {}).get('accuracy'),
        'precision': (d or {}).get('precision'),
        'recall':    (d or {}).get('recall'),
        'f1':        (d or {}).get('f1_score'),
        'cv_mean':   cv.get('mean_accuracy'),
        'cv_std':    cv.get('std'),
    }


def crop_report(crop):
    """One crop's metrics report: its own file, else the legacy combined one.

    Both files use the same shape -- a dict keyed by crop -- so callers index
    the result by crop name either way. Preferring the per-crop file means a
    crop retrained independently reports its own fresh metrics, while a crop
    still served by the legacy shared version keeps reporting the metrics that
    version actually produced.
    """
    own = (_load_json(P.CROP_REPORT_FILE[crop])
           if crop in P.CROP_REPORT_FILE else {})
    if crop in own:
        return own
    return _load_json(P.LEGACY_CROP_REPORT_FILE)


def current_metrics():
    """Compact per-model metrics from the two existing pipeline reports.

    The algorithm in each row label is read LIVE from the deployed estimators
    (model_metadata.track_algorithms — the single source of truth), so a retrain
    that swaps a model relabels these rows automatically. Rice is a hybrid
    (pest Decision Tree + severity Random Forest); the crops are Random Forest.
    """
    rice = _load_json('evaluation_results.json')
    mango_rpt = crop_report('mango')
    egg_rpt = crop_report('eggplant')
    from app import model_metadata

    def _algos(track):
        a = model_metadata.track_algorithms(track)
        return (a.get('pest') or '—', a.get('severity') or '—')

    out = []
    if rice:
        rp, rs = _algos('rice')
        out.append((f'Rice — Pest Model ({rp})',
                    _metric_row(rice.get('pest_model'))))
        out.append((f'Rice — Severity Model ({rs})',
                    _metric_row(rice.get('severity_model'))))
    if 'mango' in mango_rpt:
        mp, msv = _algos('mango')
        out.append((f'Mango — Pest Model ({mp})',
                    _metric_row(mango_rpt['mango'].get('pest_model'))))
        out.append((f'Mango — Severity Model ({msv})',
                    _metric_row(mango_rpt['mango'].get('severity_model'))))
    if 'eggplant' in egg_rpt:
        ep, esv = _algos('eggplant')
        if 'pest_model' in egg_rpt['eggplant']:
            out.append((f'Eggplant — Pest Model ({ep})',
                        _metric_row(egg_rpt['eggplant'].get('pest_model'))))
        out.append((f'Eggplant — Severity Model ({esv})',
                    _metric_row(egg_rpt['eggplant'].get('severity_model'))))
    return out


def crops_without_data():
    """Crop keys whose dataset is not in the current dataset. Their models are
    not active: pages that list live models leave them out (the one-dataset
    rule -- a Rice-only dataset means only Rice is active)."""
    from app import datasets as ds
    return [k for k in ('rice', 'mango', 'eggplant')
            if k in ds.DATASETS and not os.path.exists(ds.DATASETS[k]['path'])]


def active_metrics():
    """current_metrics() without the crops that have no data."""
    off = set(crops_without_data())
    return [(name, row) for name, row in current_metrics()
            if name.split(' ', 1)[0].lower() not in off]


def active_last_trained():
    """last_trained() with 'No data' for the crops that have no data."""
    out = last_trained()
    for k in crops_without_data():
        out[k] = 'No data'
    return out


def last_trained():
    """Modification time of each track's primary model file."""
    out = {}
    for track, primary in (('rice', 'pest_model.pkl'),
                           ('mango', 'mango_pest_rf.pkl'),
                           ('eggplant', 'eggplant_severity_rf.pkl')):
        path = os.path.join(MODELS_DIR, primary)
        out[track] = (datetime.fromtimestamp(os.path.getmtime(path))
                      .strftime('%b %d, %Y %I:%M %p')
                      if os.path.exists(path) else '—')
    return out


# --------------------------------------------------------------- versioning

def _db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def list_versions():
    conn = _db()
    rows = conn.execute(
        "SELECT * FROM model_versions ORDER BY id DESC LIMIT 50").fetchall()
    conn.close()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d['metrics'] = json.loads(d['metrics_json']) if d['metrics_json'] else {}
        except json.JSONDecodeError:
            d['metrics'] = {}
        out.append(d)
    # Restore eligibility + dataset-fingerprint disclosure are added here, once,
    # so the server-rendered table and the JSON the ML console re-renders from
    # cannot drift apart. Additive keys only. Imported locally: model_restore
    # imports this module.
    from app import model_restore
    return model_restore.annotate_versions(out)


def active_versions():
    conn = _db()
    rows = conn.execute(
        "SELECT track, version_label, created_at FROM model_versions "
        "WHERE active = 1").fetchall()
    conn.close()
    return {r['track']: dict(r) for r in rows}


def new_candidate_label(track):
    """Version label for a training run about to start: `<track>_v<stamp>`.

    Unchanged in shape from the labels training has always produced, so version
    history reads continuously across this change.
    """
    if not valid_track(track):
        raise ValueError('refusing to name a model version for unknown '
                         'track %r (known: %s)'
                         % (track, ', '.join(sorted(TRACKS))))
    return '%s_v%s' % (track, datetime.now().strftime('%Y%m%d_%H%M%S'))


def candidate_dir(label):
    """Absolute directory a candidate's artifacts are trained into.

    The SAME place an approved version's archive lives, because it is the same
    directory: a training run writes its package straight into
    models/versions/<label>/ and approval deploys out of it. Nothing is copied
    from models/ any more, which also removes the window where an import landing
    mid-run could be archived against the previous run's files.
    """
    return os.path.join(VERSIONS_DIR, label)


def _track_metrics_summary(track, from_dir):
    """The compact per-model metrics stored on a version row.

    `from_dir` is the package being summarised -- a candidate's own directory,
    never models/ -- so the numbers recorded against a version are the ones that
    version's own evaluation produced.
    """
    summary = {}
    if track == 'rice':
        full = _load_json_at(from_dir, 'evaluation_results.json')
        if full:
            # Same nesting as the crop summaries ({crop: {model: metrics}}) so
            # the version-history template renders every track identically.
            summary = {'rice': {
                'pest': _metric_row(full.get('pest_model')),
                'severity': _metric_row(full.get('severity_model'))}}
        return summary
    # A per-crop track summarises only its own crop. The legacy 'crops' track
    # summarises both, which is what its archives actually contain.
    crops = ['mango', 'eggplant'] if track == 'crops' else [track]
    for crop in crops:
        full = _load_json_at(from_dir, P.CROP_REPORT_FILE[crop]) \
            if crop in P.CROP_REPORT_FILE else {}
        if crop not in full:
            full = _load_json_at(from_dir, P.LEGACY_CROP_REPORT_FILE)
        if crop in full:
            summary[crop] = {
                m.replace('_model', ''): _metric_row(full[crop].get(m))
                for m in ('pest_model', 'severity_model')
                if m in full[crop]}
    return summary


def _store_readiness(track, cand_dir, report):
    """Write the readiness record, with the post-training metric comparison
    folded in, into the candidate directory.

    The metric warnings cannot come from the gate: they compare THIS run's
    numbers against the deployed version's, and this run had not produced any
    numbers when the gate ran. So they are appended here, where both sides
    exist, and the approver sees one warnings list rather than two.
    """
    if not report:
        return False
    from app import training_readiness as tr
    payload = dict(report)
    try:
        summary = _track_metrics_summary(track, cand_dir)
        comparison = candidate_comparison({'track': track, 'metrics': summary})
        payload['comparison'] = comparison
        payload['warnings'] = list(payload.get('warnings') or []) + \
            tr.metric_warnings(comparison)
    except Exception:                                           # noqa: BLE001
        # A comparison failure must not cost the reviewer the readiness record
        # they would otherwise have had.
        pass
    return write_readiness(cand_dir, payload)


def _register_candidate(track, label, cand_dir, trained_by, fingerprints):
    """Record a finished training run as a CANDIDATE awaiting review.

    This is what `_archive_version` became. The differences are the whole point
    of Stage 2:

      * active = 0. A training run no longer deploys anything. The row is a
        proposal; app/model_review.approve is the only path to active = 1, and
        it goes through the same verified restore an administrator would use on
        any archived version.
      * status = 'candidate', so every surface can tell a reviewed version from
        one nobody has looked at, and from the NULL-status rows that predate the
        workflow.
      * Nothing is copied. The candidate directory IS the training output.
      * `fingerprints` is passed in, captured when the run STARTED. Recording it
        here would date it to the moment training finished, and the lock this
        run holds is released moments later -- an import landing in between
        would then be stamped onto a model trained from the previous file.
    """
    if not valid_track(track):
        raise ValueError('refusing to register a model version for unknown '
                         'track %r (known: %s)'
                         % (track, ', '.join(sorted(TRACKS))))
    conn = _db()
    conn.execute(
        "INSERT INTO model_versions "
        "(track, version_label, archive_dir, metrics_json, trained_by, active, "
        " dataset_fingerprint, status) "
        "VALUES (?, ?, ?, ?, ?, 0, ?, 'candidate')",
        # Forward slashes regardless of host: relpath emits the host's
        # separator, and a backslash spelling does not resolve on POSIX, so a
        # version registered on Windows would be unrestorable after deployment
        # to a Linux host. See src/paths.py.
        (track, label,
         os.path.relpath(cand_dir, BASE_DIR).replace(os.sep, '/'),
         json.dumps(_track_metrics_summary(track, cand_dir)),
         trained_by, json.dumps(fingerprints)))
    conn.commit()
    conn.close()
    return label


def _retire_legacy_if_superseded(conn, track):
    """Clear the legacy shared row's active flag once every crop it covered has
    a version of its own.

    Runs in the SAME transaction as the insert above, so the pointer is never
    momentarily wrong in either direction.

    Why it is needed: the UPDATE above clears `active` only for the track being
    written, so the old crops_v* row would otherwise stay active=1 forever. Once
    both Mango and Eggplant have their own versions that row is simply false --
    it claims to be the deployed model for two crops that have each moved on --
    and active_versions() would report it alongside them. It is also what
    resolve_active() and dataset_fingerprint_for() fall back to, so it must stop
    being active at exactly the moment it stops being true.

    Deliberately a cross-track write, which this module otherwise avoids. It is
    confined to retiring a pointer that this very insert superseded, never to
    creating or activating anything.
    """
    legacy = LEGACY_TRACK_OF.get(track)
    if not legacy:
        return
    # The per-crop TRACKS this legacy track stands in for -- derived from the
    # relation itself, not from TRACK_DATASETS, whose values are DATASET keys.
    # They happen to be spelled the same; relying on that would be coincidence.
    covered = sorted(t for t, lg in LEGACY_TRACK_OF.items() if lg == legacy)
    if not covered:
        return
    rows = conn.execute(
        "SELECT DISTINCT track FROM model_versions WHERE active = 1 "
        "AND track IN (%s)" % ','.join('?' * len(covered)), covered).fetchall()
    if {r['track'] for r in rows} != set(covered):
        return          # at least one crop still relies on the shared version
    conn.execute("UPDATE model_versions SET active = 0 WHERE track = ?",
                 (legacy,))


# ----------------------------------------------- dataset ↔ model fingerprints

def _current_dataset_fingerprints(track):
    """{dataset_key: fingerprint} for every dataset the track is trained from."""
    from app import datasets as ds_mod
    out = {}
    for key in TRACK_DATASETS.get(track, []):
        out[key] = ds_mod.fingerprint(key)
    return out


def _stored_fingerprints(track):
    """Raw {dataset_key: fingerprint} recorded on a track's active row, or None."""
    conn = _db()
    row = conn.execute(
        "SELECT dataset_fingerprint FROM model_versions "
        "WHERE track = ? AND active = 1 ORDER BY id DESC LIMIT 1",
        (track,)).fetchone()
    conn.close()
    if not row or not row['dataset_fingerprint']:
        return None
    try:
        return json.loads(row['dataset_fingerprint'])
    except (json.JSONDecodeError, TypeError):
        return None


def dataset_fingerprint_for(track):
    """The dataset fingerprints recorded for the active model of a track, or
    None if there is no active model / no fingerprint was stored.

    LEGACY FALLBACK, and why it is not cosmetic
    -------------------------------------------
    A per-crop track has no version of its own until somebody retrains it. With
    no fallback, this returns None, dataset_state() reports 'unverified',
    dataset_matches_model() returns None, and model_status() reports **Active**
    -- indistinguishable from a genuinely verified model. Worse, editing that
    crop's dataset would then NOT mark it Needs Retraining, because the
    comparison it relies on is unavailable. The staleness signal would vanish
    silently for as long as the retrain was delayed.

    The fingerprint is not missing, though: the legacy crops_v* row records BOTH
    crops under their own keys ({"mango": ..., "eggplant": ...}), because
    _current_dataset_fingerprints('crops') walked TRACK_DATASETS['crops']. So the
    fallback reads a fact the system already stored, keyed exactly right -- it
    invents nothing.
    """
    stored = _stored_fingerprints(track)
    if stored:
        return stored
    legacy = LEGACY_TRACK_OF.get(track)
    if not legacy:
        return None
    legacy_stored = _stored_fingerprints(legacy) or {}
    # Only this crop's key. Handing back the whole two-crop dict would make
    # model_restore.version_dataset_state's set(stored) == set(current) check
    # fail, reporting 'unverified' for the very case this exists to fix.
    keys = TRACK_DATASETS.get(track, [])
    picked = {k: legacy_stored[k] for k in keys if k in legacy_stored}
    return picked or None


def pending_candidates(track=None):
    """Candidate versions awaiting review, newest first.

    One track's, or every track's when `track` is None. Read-only.

    Only status = 'candidate' rows. A rejected version is not pending -- it has
    been reviewed -- and a NULL-status row predates the workflow and was
    deployed by the training run that made it, so neither belongs in a queue of
    things somebody still has to decide about.
    """
    sql = ("SELECT * FROM model_versions WHERE status = 'candidate'"
           + (" AND track = ?" if track else "")
           + " ORDER BY id DESC")
    conn = _db()
    try:
        rows = conn.execute(sql, (track,) if track else ()).fetchall()
    except sqlite3.OperationalError:
        # The review columns are missing: a database that has not been through
        # _init_db's add_review_columns yet. Report "nothing pending" rather
        # than propagate -- this function feeds training_readiness(), which
        # feeds the whole ML Management page and its one-second status poll, so
        # raising here would replace the page with a 500.
        #
        # Degrading this way is safe in the direction that matters. A database
        # with no status column can hold no candidates, because the column the
        # writer sets does not exist, so there is nothing being hidden. And
        # nothing is deployed by staying quiet: approval is the only path to
        # active = 1, and it cannot run without the row it would approve.
        rows = []
    finally:
        conn.close()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d['metrics'] = json.loads(d['metrics_json']) if d['metrics_json'] else {}
        except json.JSONDecodeError:
            d['metrics'] = {}
        out.append(d)
    return out


#: How much a metric must move before the comparison calls it a change rather
#: than noise. Held-out accuracy on a few-hundred-row crop table shifts in the
#: third decimal between identical runs; presenting that as an improvement would
#: teach a reviewer to ignore the column.
METRIC_EPSILON = 0.005


def _metrics_of(version):
    """The stored metrics summary of a version row, as {crop: {model: row}}."""
    if not version:
        return {}
    if isinstance(version.get('metrics'), dict):
        return version['metrics']
    try:
        return json.loads(version.get('metrics_json') or '{}')
    except (json.JSONDecodeError, TypeError):
        return {}


def candidate_comparison(candidate):
    """Side-by-side metrics for a candidate against the model it would replace.

    Returns {'baseline_label', 'baseline_is_legacy', 'rows': [...]}, where each
    row is {'name', 'metric', 'candidate', 'baseline', 'delta', 'direction'}.

    WHAT THIS IS FOR
    A reviewer being asked to approve a model needs the one fact the training
    log does not give them: is it better than what is running now? Without it
    "Approve" is a button pressed on trust, which is the thing this whole stage
    exists to replace.

    WHAT IT DELIBERATELY DOES NOT DO
    It does not recommend. `direction` says 'up', 'down' or 'flat' about each
    number and nothing decides on the reviewer's behalf, because a lower
    held-out accuracy on a dataset that just grew is not automatically a worse
    model, and a rule that claimed otherwise would be wrong often enough to be
    ignored.

    Both sides are read from the metrics recorded ON THE VERSION ROWS, never
    from models/: the deployed report on disk is rewritten by a plain Evaluate
    run and would not necessarily describe the active version any more.
    """
    track = (candidate or {}).get('track')
    baseline, is_legacy = resolve_active(track) if track else (None, False)
    if baseline:
        # resolve_active returns the slim active_versions() row, which carries
        # no metrics. Re-read the full row -- by ITS OWN track, which is the
        # legacy one when the crop is still served by a shared crops_v*
        # version, not the track being compared.
        conn = _db()
        row = conn.execute("SELECT * FROM model_versions WHERE track = ? "
                           "AND active = 1 ORDER BY id DESC LIMIT 1",
                           (baseline['track'],)).fetchone()
        conn.close()
        baseline = dict(row) if row else None

    cand_m = _metrics_of(candidate)
    base_m = _metrics_of(baseline)

    rows = []
    for crop in sorted(cand_m):
        for model in ('pest', 'severity'):
            if model not in (cand_m.get(crop) or {}):
                continue
            for metric, label in (('accuracy', 'Accuracy'), ('f1', 'F1'),
                                  ('cv_mean', 'CV mean')):
                cur = (cand_m[crop][model] or {}).get(metric)
                old = ((base_m.get(crop) or {}).get(model) or {}).get(metric)
                if cur is None and old is None:
                    continue
                delta = (round(cur - old, 4)
                         if isinstance(cur, (int, float))
                         and isinstance(old, (int, float)) else None)
                if delta is None:
                    direction = 'new'
                elif delta > METRIC_EPSILON:
                    direction = 'up'
                elif delta < -METRIC_EPSILON:
                    direction = 'down'
                else:
                    direction = 'flat'
                rows.append({
                    'name': '%s — %s' % (crop.title(), model.title()),
                    'metric': label, 'candidate': cur, 'baseline': old,
                    'delta': delta, 'direction': direction,
                })
    return {
        'baseline_label': (baseline or {}).get('version_label'),
        'baseline_is_legacy': bool(is_legacy),
        'rows': rows,
    }


def resolve_active(track):
    """(active_row, is_legacy) for the version answering for `track`.

    Returns the track's own active row when it has one. Otherwise falls back to
    the legacy shared row that genuinely is still deployed for this crop, with
    is_legacy=True so every surface can SAY SO rather than quietly presenting a
    shared version as the crop's own.
    """
    own = active_versions().get(track)
    if own:
        return own, False
    legacy = LEGACY_TRACK_OF.get(track)
    if not legacy:
        return None, False
    row = active_versions().get(legacy)
    return (row, True) if row else (None, False)


#: A managed dataset can be in a state the fingerprint comparison itself cannot
#: express: the file is not on disk at all. ``src.forecasting.dataset_match_state``
#: sees only two fingerprints, and an absent file makes ``datasets.fingerprint()``
#: return None — indistinguishable there from "no fingerprint was ever recorded".
#: Those two facts must NOT be reported the same way. An unrecorded baseline is
#: benign (the file is fine; nobody wrote down what the model was trained from),
#: so it stays 'unverified' and callers keep reading it as Current — the
#: never-cry-wolf rule. An ABSENT file is not benign, and folding it into either
#: 'unverified' or 'changed' would let a deleted dataset be reported as Current,
#: or as a mere edit. Missing data must never read as more confidence.
DATASET_STATE_MISSING = 'missing'


def dataset_state(key):
    """Dataset ↔ model comparison for one managed dataset, as a state name.

    Returns one of:
      'current'     the active model was trained from this exact file
      'changed'     the file differs from the fingerprint recorded at training
      'unverified'  the file is present but no fingerprint was recorded to
                    compare it against (a model trained before fingerprinting,
                    or the crops track, which records none)
      'missing'     the file is not on disk

    The first three names, and their meanings, are NOT invented here: they are
    ``src.forecasting.DATASET_MATCH_*``, which took them from
    ``app.model_restore.version_dataset_state``. The comparison itself is
    delegated to ``forecasting.dataset_match_state`` rather than re-implemented,
    so the classifier side and the forecast side cannot drift in how they treat
    an unknown fingerprint. Only the existence probe is added here — see
    DATASET_STATE_MISSING for why it has to come first.
    """
    from src import forecasting as F
    from app import datasets as ds_mod
    meta = ds_mod.DATASETS.get(key) or {}
    path = meta.get('path')
    # Existence FIRST, before the track lookup: "the file is gone" is a fact
    # about the file, true whether or not the key backs a model track.
    if not path or not os.path.exists(path):
        return DATASET_STATE_MISSING
    track = ds_mod.TRACK_OF.get(key)
    if track is None:                       # 'weather' — feeds no model at all
        return F.DATASET_MATCH_UNVERIFIED
    stored = dataset_fingerprint_for(track) or {}
    return F.dataset_match_state(ds_mod.fingerprint(key), stored.get(key))


def dataset_matches_model(key):
    """Does dataset `key` on disk match the fingerprint the active model was
    trained from? True / False, or None when NO comparison was possible.

    A three-valued view of ``dataset_state`` for the callers that only need
    "is it fine?": 'current' → True, 'changed' and 'missing' → False,
    'unverified' → None. None is still treated as 'Current' by callers so we
    never cry wolf about a present file with no recorded baseline; an absent
    file is False, never None, so it can never take that path. Callers that must
    say WHY (removed vs. edited) should call ``dataset_state`` instead.
    """
    from src import forecasting as F
    state = dataset_state(key)
    if state == F.DATASET_MATCH_CURRENT:
        return True
    if state == F.DATASET_MATCH_UNVERIFIED:
        return None
    return False


def model_status(track):
    """Model status for a track: Training / Training Failed / Model Removed /
    Model Unavailable / Dataset Removed / Needs Retraining / Active.

    ORDERING, and why the artifact check comes first
    ------------------------------------------------
    Every other branch here answers a question ABOUT the deployed model —
    is it stale, is its data still there. All of them presuppose that a
    deployed model exists. Until this check was added it reported **Active**
    for a track whose every artifact had been deleted, because it derived its
    answer from job state and dataset fingerprints and never looked at the
    files. A status field that names a model has to be able to say the model
    is not there, and that fact outranks anything said about its data.

    'Training' still wins over it: mid-run the artifacts are legitimately
    being rewritten, and a transient absence is not a removal.

    'Dataset Removed' keeps its own precedence below this and above
    'Needs Retraining' — a different fact, not a worse one: a retrain would fix
    a changed dataset, but there is nothing left to retrain from. It must also
    outrank 'Active' for EVERY track, including one that records no
    fingerprints — that is the whole point of ``dataset_state`` returning
    'missing' rather than 'unverified'.
    """
    from src import forecasting as F
    # The cross-process view, not this worker's own dict: a tile that says
    # "Training" on one reload and not the next is the per-worker bug again.
    job = _job_view()
    running_task = job.get('task') if job.get('running') else None
    last = job.get('last_result')
    if running_task and TASKS.get(running_task, {}).get('train_track') == track:
        return 'Training'
    if (last and TASKS.get(last.get('task'), {}).get('train_track') == track
            and last.get('status') == 'Failed'):
        return 'Training Failed'
    # Do the artifacts this status describes actually exist? Imported here
    # rather than at module scope: app.model_removal imports app.mlops.
    from app import model_removal
    art = model_removal.track_state(track)
    if art == model_removal.STATE_REMOVED:
        return model_removal.STATUS_REMOVED
    if art == model_removal.STATE_UNAVAILABLE:
        return model_removal.STATUS_UNAVAILABLE
    from app import datasets as ds_mod
    keys = TRACK_DATASETS.get(track, [])
    states = {key: dataset_state(key) for key in keys}
    if DATASET_STATE_MISSING in states.values():
        return 'Dataset Removed'
    for key in keys:
        st = ds_mod.dataset_status(key)
        # 'Ready to Retrain' means the dataset changed since the model was built
        # (either a proven fingerprint mismatch, or an edit with no baseline yet).
        if st == 'Ready to Retrain' or states[key] == F.DATASET_MATCH_CHANGED:
            return 'Needs Retraining'
    return 'Active'


def training_readiness():
    """Per-track summary for the ML Management page: model status + each
    dataset's readiness. Read-only.

    Legacy tracks are skipped: nothing trains them, so the page has no tile to
    give them. Each per-crop entry carries `legacy_version` -- the shared
    crops_v* label while the crop is still served by it, else None -- so the
    tile can SAY that its crop has not been trained on its own yet, instead of
    presenting the shared version as the crop's own.

    `pending_candidate` is the newest version awaiting review for the track, or
    None. It is reported ALONGSIDE model_status rather than folded into it:
    those are two different facts. model_status describes the model serving
    predictions right now, which a candidate has not changed and must not
    appear to have changed; the candidate is a decision waiting for someone.
    """
    from app import datasets as ds_mod
    out = {}
    for track, keys in TRACK_DATASETS.items():
        if track in LEGACY_TRACKS:
            continue
        datasets = []
        for key in keys:
            meta = ds_mod.DATASETS[key]
            datasets.append({'key': key, 'label': meta['label'],
                             'status': ds_mod.dataset_status(key)})
        row, is_legacy = resolve_active(track)
        pending = pending_candidates(track)
        out[track] = {
            'model_status': model_status(track),
            'datasets': datasets,
            'needs_retrain': any(d['status'] == 'Ready to Retrain'
                                 for d in datasets),
            'legacy_version': (row['version_label']
                               if row and is_legacy else None),
            'pending_candidate': (pending[0]['version_label']
                                  if pending else None),
            'pending_candidate_id': pending[0]['id'] if pending else None,
            'pending_count': len(pending),
        }
    return out


# WHERE THE TRAINING ROLLBACK WENT
#
# _snapshot_for_rollback() and _rollback() used to copy the deployed artifacts
# aside before every training run and put them back when it failed, because the
# training scripts overwrote models/ in place and a crash halfway through left
# a half-new, half-old package deployed.
#
# A training run now writes only into its own candidate directory
# (src/paths.models_out) and never touches a deployed file, so there is nothing
# to snapshot and nothing that could need restoring. Keeping the snapshot would
# be worse than useless: it would copy the deployed package on every run to
# guard against a write that can no longer happen, and read as though training
# still overwrote models/.
#
# A failed run instead has its candidate directory deleted (_discard_candidate)
# and records no version, so it leaves nothing behind in either place.


def _discard_candidate(cand_dir):
    """Delete a failed run's candidate directory.

    Confined to VERSIONS_DIR before deleting anything. `cand_dir` is built by
    candidate_dir() from a label this module generated, so it is already inside
    the tree -- this is a guard against a future caller passing something else
    into a recursive delete, not a suspicion about the current one.
    """
    if not cand_dir:
        return
    root = os.path.abspath(VERSIONS_DIR)
    path = os.path.abspath(cand_dir)
    if path == root or os.path.commonpath([path, root]) != root:
        return
    shutil.rmtree(path, ignore_errors=True)


# ----------------------------------------- pre-run backup / output verification

def _manifest_files(task):
    """Expand the task's output manifest into existing absolute paths."""
    files = []
    for rel in TASK_OUTPUTS.get(task, []):
        pattern = os.path.join(BASE_DIR, rel)
        matches = glob.glob(pattern) if any(c in rel for c in '*?[') else [pattern]
        files.extend(p for p in matches if os.path.isfile(p))
    return files


def _backup_outputs(task, stamp):
    """Timestamped copy of every existing output file the task may overwrite.
    Files keep their BASE_DIR-relative subpath inside the backup folder so a
    failed run can be restored exactly. Returns the backup dir (or None)."""
    files = _manifest_files(task)
    if not files:
        return None
    dest_root = os.path.join(ML_RUN_BACKUP_DIR, f'{task}_{stamp}')
    for src in files:
        rel = os.path.relpath(src, BASE_DIR)
        dest = os.path.join(dest_root, rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copy2(src, dest)
    return dest_root


def _restore_outputs(backup_dir):
    """Copy every backed-up output file back to its original location."""
    if not backup_dir or not os.path.isdir(backup_dir):
        return False
    for root, _dirs, names in os.walk(backup_dir):
        for name in names:
            src = os.path.join(root, name)
            rel = os.path.relpath(src, backup_dir)
            dest = os.path.join(BASE_DIR, rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            shutil.copy2(src, dest)
    return True


def _csv_shape(path):
    """(rows, cols) of a CSV counted from the file itself (header excluded)."""
    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            header = f.readline()
            rows = sum(1 for line in f if line.strip())
        return rows, len(header.rstrip('\n').split(','))
    except OSError:
        return None, None


def _verify_outputs(task, start_ts):
    """Check that every expected output file exists and was (re)written by
    this run (mtime >= start). Returns (ok, problem, facts) where facts is a
    dict of real, human-readable results pulled from the artifacts."""
    slack = start_ts - 5  # small clock slack
    facts = {}
    problems = []

    for rel in TASK_VERIFY.get(task, []):
        pattern = os.path.join(BASE_DIR, rel)
        if any(c in rel for c in '*?['):
            fresh = [p for p in glob.glob(pattern)
                     if os.path.getmtime(p) >= slack]
            if not fresh:
                problems.append(f'no freshly generated files match {rel}')
        else:
            if not os.path.isfile(pattern):
                problems.append(f'missing expected output {rel}')
            elif os.path.getmtime(pattern) < slack:
                problems.append(f'{rel} was not updated by this run')

    if task == 'eda':
        pngs = sorted(p for p in glob.glob(os.path.join(EDA_DIR, '*.png'))
                      if os.path.getmtime(p) >= slack)
        facts['Charts generated'] = len(pngs)
        if os.path.isfile(EDA_REPORT) and os.path.getmtime(EDA_REPORT) >= slack:
            facts['Report generated'] = 'EDA_REPORT.md'
    elif task == 'evaluate':
        report = _load_json('evaluation_results.json')
        if report.get('pest_model', {}).get('accuracy') is None:
            problems.append('evaluation_results.json has no pest-model metrics')
        else:
            facts['Metrics refreshed'] = 'evaluation_results.json'

    # The train_rice / train_mango / train_eggplant branches that used to sit
    # here are gone rather than left unreachable. They read the DEPLOYED report
    # out of models/, which a staged run never writes, so they would have been
    # checking the previous model's metrics and calling them this run's. Staged
    # tasks go through _verify_candidate instead; keeping a dead branch that
    # looks live is how _ml_busy_conflict quietly stopped working (see
    # app/pipeline_lock.py).

    return (not problems), '; '.join(problems), facts


def _verify_candidate(track, cand_dir, start_ts):
    """Is this candidate a complete, well-formed, freshly-written package?

    (ok, problem, facts), the same shape as _verify_outputs.

    STRICTER THAN THE MANIFEST IT REPLACES, deliberately. TASK_VERIFY listed a
    subset of each track's files, and for Eggplant it deliberately omitted
    eggplant_pest_rf.pkl because src/train_crop_rf only writes that file when the
    table holds more than one pest class. That omission made sense when a
    training run deployed in place: the run had still produced a working model.

    It does not survive staging. The candidate directory IS the archive, and
    app/model_restore refuses to restore an archive missing any member of
    TRACK_FILES -- so a candidate passing verification without one would be
    recorded as a version that can never be approved. Checking the full required
    set here turns that into an honest training failure at the moment it
    happens, with the file named.

    The consequence worth stating plainly: a single-pest-class Eggplant table
    now FAILS the training task instead of producing an unapprovable version.
    """
    slack = start_ts - 5          # small clock slack, as in _verify_outputs
    problems, facts = [], {}
    required = TRACK_FILES[track]

    for name in required:
        path = os.path.join(cand_dir, name)
        if not os.path.isfile(path):
            problems.append(f'missing expected output {name}')
            continue
        try:
            if os.path.getsize(path) <= 0:
                problems.append(f'{name} is empty')
            elif os.path.getmtime(path) < slack:
                problems.append(f'{name} was not written by this run')
        except OSError as exc:
            problems.append(f'{name} could not be read ({exc})')
    if problems:
        return False, '; '.join(problems), facts

    # Reports are the only human/machine-readable members. A truncated JSON is a
    # malformed package even at non-zero size, and model_restore's verification
    # would reject it at approval time -- catch it now, while the run that
    # produced it is still on screen.
    for name in required:
        if not name.lower().endswith('.json'):
            continue
        try:
            with open(os.path.join(cand_dir, name), 'r', encoding='utf-8') as f:
                json.load(f)
        except (OSError, ValueError) as exc:
            problems.append(f'{name} is not valid JSON ({exc})')

    # The metrics the reviewer will compare must actually be in there.
    if track == 'rice':
        report = _load_json_at(cand_dir, 'evaluation_results.json')
        if report.get('pest_model', {}).get('accuracy') is None:
            problems.append('evaluation_results.json has no pest-model metrics')
        else:
            facts['Metrics staged'] = 'evaluation_results.json'
    else:
        name = P.CROP_REPORT_FILE[track]
        report = _load_json_at(cand_dir, name)
        if track not in report:
            problems.append(f'{name} has no {track} section')
        else:
            facts['Metrics staged'] = name

    # The OOD envelope block this run staged for the merge that approval
    # performs. A candidate without it would approve into a deployed envelope
    # still describing the previous dataset -- a STALE, wider envelope produces
    # fewer reliability warnings than the new model warrants, which is the wrong
    # direction for this signal to fail in.
    envelope = _load_json_at(cand_dir, RANGES_FILE)
    expected = RANGES_CROP_NAME.get(track)
    if not envelope:
        problems.append(f'missing expected output {RANGES_FILE}')
    elif envelope.get(RANGES_PARTIAL_KEY) != expected:
        problems.append(
            f'{RANGES_FILE} is not a {expected}-only envelope '
            f'(partial_crop={envelope.get(RANGES_PARTIAL_KEY)!r})')
    elif expected not in (envelope.get('ranges') or {}):
        problems.append(f'{RANGES_FILE} has no {expected} block')
    else:
        facts['Training envelope staged'] = expected

    if not problems:
        facts['Artifacts staged'] = len(required)
    return (not problems), '; '.join(problems), facts


# ------------------------------------------------------------------- runner

def _clear_prediction_caches():
    """Drop cached model artifacts + analytics frames after a pipeline run.

    Delegates to app.cache_invalidation so every loaded alias of the module is
    cleared (see that module's docstring); this used to clear only the
    top-level ``analytics`` copy.
    """
    from app import cache_invalidation
    cache_invalidation.invalidate_model_caches()


def get_status():
    """The job slot for the ML page's poller -- the same answer on every worker.

    Read through _job_view(), never _job alone. The poll that follows a click on
    "Train" can be answered by a different uWSGI worker than the one running
    the job, and that worker's own _job says "idle, no result": the page used
    to report the run as failed, with an empty console, while it was still
    training correctly on the other worker. See app/job_state.py.
    """
    job = _job_view()
    status = {
        'running': bool(job.get('running')),
        'task': job.get('task'),
        'label': job.get('label'),
        'started_at': job.get('started_at'),
        'started_ts': job.get('started_ts'),
        'phase': job.get('phase'),
        'started_by': job.get('started_by'),
        'last_result': job.get('last_result'),
        'run_id': job.get('run_id'),
        'log_tail': '',
    }
    log_path = job.get('log_path') if job.get('running') else (
        (job.get('last_result') or {}).get('log_path'))
    if log_path and os.path.exists(log_path):
        try:
            with open(log_path, 'r', encoding='utf-8', errors='replace') as f:
                lines = f.readlines()
            status['log_tail'] = ''.join(lines[-400:])
        except OSError:
            pass
    return status


def start_task(task, username, candidate=True, lock_token=None, run_id=None,
               trigger=None, then=None):
    """Launch a task in a background subprocess. Returns (ok, message).

    `then` is a list of further training tasks to run after this one, one at a
    time, INSIDE THE SAME PIPELINE LOCK (the one-file import of several crops,
    app/combined_dataset.py). Each runs only after the previous run, its forecast and
    its result are completely finished; the lock is released only after the
    last. A follow-up that cannot start is logged and the lock released, so a
    chain can never strand it.

    `trigger` records what started the run: 'upload' (a dataset import handed
    its lock over), 'restore' (a dataset restore did), or 'manual'. Defaults to
    'upload' for a borrowed lock and 'manual' otherwise. A restore-triggered run
    also puts back what the dataset removal took down if retraining cannot
    replace it -- see _fallback_after_restore.

    `run_id` names this run. The ML page generates one, passes it in, and only
    accepts a finished result carrying the same id -- so it can never report a
    previous run's outcome as the outcome of the click it just made. Generated
    here when the caller has no use for it (the dataset-import path).

    `lock_token` runs this task inside a pipeline lock the CALLER already
    holds, instead of acquiring one. A dataset import hands its own lock
    straight to the training it triggers (app/admin.dataset_import), so no
    window opens between the import finishing and the training starting in
    which another write could slip through.

    OWNERSHIP, which is the part worth being precise about:
      * On success the worker thread takes over and releases the lock when the
        run ends, borrowed or not. That IS the handover.
      * On any refusal here, a BORROWED lock is left alone -- the caller still
        owns it and releases it itself. Releasing a caller's lock on a path
        that changed nothing would free it while the caller still believed it
        held it.
      * A lock this function acquired itself is released on every refusal, as
        before.

    `candidate` states, at the call site, that a training run produces a
    proposal rather than a deployment. It is not a choice: passing False for a
    training task is REFUSED, because no auto-activating path exists any more
    (see below). The parameter earns its place by making that explicit where
    training is started from, including the automated trigger Stage 4 adds --
    a reader of that call should not have to come here to learn that a human
    still has to approve the result.

    WHY AUTO-ACTIVATION WAS REMOVED RATHER THAN MADE OPTIONAL
    A successful run used to flip model_versions.active and overwrite models/ in
    the same breath, so the deployed classifier changed the moment training
    finished -- before anyone had seen a single metric. Leaving that as an
    option would leave the hazard in the codebase behind a flag, and a flag that
    deploys an unreviewed model to a public prediction service is one default
    away from being the behaviour again.
    """
    if task not in TASKS:
        return False, 'Unknown task.'
    then = list(then or [])
    if any(t not in STAGED_TASKS for t in then):
        return False, 'Only training tasks can follow a training run.'
    if then and task not in STAGED_TASKS:
        return False, 'Only a training run can be followed by another.'
    if not candidate and task in STAGED_TASKS:
        return False, ('Training always produces a candidate for review. '
                       'There is no path that deploys a model without '
                       'approval.')
    # Resolve the interpreter BEFORE any state changes: an unresolvable one
    # must be refused here, not discovered after the job is marked running
    # and the rollback snapshot taken. See src/interpreter.py for why this is
    # not simply sys.executable.
    python = interpreter.resolve()
    if python.path is None:
        return False, interpreter.UNRESOLVED_MESSAGE

    # Evaluate scores the deployed Rice models on the held-out rows stored WITH
    # them. A version restored from an archive that predates storing its split
    # has none -- and scoring it on another run's split can leak its own
    # training rows into the test set. Refuse rather than report inflated
    # figures. Checked before any state changes, like the interpreter above.
    if task == 'evaluate' and not os.path.isfile(
            os.path.join(MODELS_DIR, 'test_split.pkl')):
        return False, NO_TEST_SPLIT_MESSAGE

    # Cross-process lock, for every task that writes models/. Taken AFTER the
    # checks above (a refusal must change nothing) and released by the worker
    # thread when the run ends -- see _run's finally.
    borrowed = lock_token is not None
    purpose = 'evaluate' if task == 'evaluate' else 'train'
    crop = TASKS[task]['train_track'] or 'rice'
    if task in LOCKING_TASKS and not borrowed:
        try:
            lock_token = pipeline_lock.acquire(purpose, crop=crop,
                                               owner=username)
        except pipeline_lock.PipelineBusy as exc:
            return False, str(exc)
    elif borrowed and task in LOCKING_TASKS:
        # The lock still says what the CALLER was doing when it took it (an
        # import). Anyone refused from here on is waiting on training, and the
        # refusal message is built from this field -- so it has to say so.
        #
        # Restricted to LOCKING_TASKS rather than every borrowed call: `purpose`
        # and `crop` above are derived for a task that writes models/, and
        # stamping them onto a lock borrowed for something else (eda holds no
        # lock and has no track) would relabel it into a lie. No caller does
        # that today; the condition is what keeps it that way.
        pipeline_lock.relabel(lock_token, purpose, crop=crop)

    start_ts = time.time()
    run_id = run_id or job_state.new_run_id()
    with _lock:
        # Busy on ANY worker, not just this one. The pipeline lock already
        # refuses a second training run across processes; this is what refuses
        # the tasks that take no lock (EDA), and what names the run that is in
        # the way. A run whose worker died stops counting once its heartbeat
        # goes stale (job_state.STALE_AFTER).
        busy = job_state.merged(dict(_job), job_state.read(JOB_STATE_PATH))
        if busy.get('running'):
            if lock_token and not borrowed:
                pipeline_lock.release(lock_token)
            return False, (f"Another operation ({busy.get('label')}) is still "
                           "running. Please wait for it to finish.")
        _job.update(running=True, task=task, label=TASKS[task]['label'],
                    started_at=datetime.now().strftime('%b %d, %Y %I:%M %p'),
                    started_ts=start_ts, phase='running',
                    started_by=username, run_id=run_id, log_path=None)
        _save_job_locked()
    from app import pipeline_runs as _pr
    trigger = trigger or (_pr.TRIGGER_UPLOAD if borrowed else _pr.TRIGGER_MANUAL)
    try:
        return _launch(task, username, python, start_ts, lock_token,
                       upload_triggered=borrowed, run_id=run_id,
                       trigger=trigger, then=then)
    except BaseException:
        # Anything that fails before the worker thread owns the lock must give
        # it back, or every write in the app is refused until it goes stale. A
        # BORROWED lock is the caller's to give back, not ours.
        if lock_token and not borrowed:
            pipeline_lock.release(lock_token)
        with _lock:
            _job.update(running=False, task=None, label=None, started_at=None,
                        started_ts=None, phase=None, started_by=None,
                        log_path=None)
            _save_job_locked()
        raise


def _start_next(then, username, lock_token, trigger):
    """Start the next training of a chain under the lock it already holds.

    Never raises and never strands the lock: if the next run cannot start, the
    reason is logged and the lock released (the remaining crops stay imported
    and can be retrained with "Retrain now").
    """
    nxt, rest = then[0], list(then[1:])
    try:
        ok, msg = start_task(nxt, username, candidate=True,
                             lock_token=lock_token, trigger=trigger, then=rest)
    except Exception as exc:                                    # noqa: BLE001
        ok, msg = False, 'internal error: %s' % exc
    if ok:
        return
    try:
        log_action('Pipeline Auto-Start', target=nxt, status='Failed',
                   details=('next crop in the import could not start: %s'
                            % msg)[:900], username=username)
    except Exception:                                           # noqa: BLE001
        pass
    pipeline_lock.release(lock_token)


def _launch(task, username, python, start_ts, lock_token,
            upload_triggered=False, run_id=None, trigger=None, then=None):
    """The body of start_task after the job slot and lock are claimed.

    `upload_triggered` is True when a dataset import handed its own lock over
    (start_task's `lock_token`), which is exactly the upload-triggered path.
    `run_id` is the id start_task claimed the slot with; the finished result
    carries it so the page can match it to the click that started it.
    """

    os.makedirs(ML_LOG_DIR, exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    log_path = os.path.join(ML_LOG_DIR, f'{task}_{stamp}.log')
    with _lock:
        _job['log_path'] = log_path
        # Mirrored, so a poll answered by another worker can stream this log.
        # Before, that worker had no log path at all: the console stayed blank.
        _save_job_locked()

    track = TASKS[task]['train_track']

    # ── Candidate staging ────────────────────────────────────────────────────
    # A training task gets its own output directory and an environment that
    # points every artifact-writing script at it. models/ is not opened for
    # writing at any point in the run.
    cand_label = cand_dir = None
    fingerprints = {}
    if track:
        cand_label = new_candidate_label(track)
        cand_dir = candidate_dir(cand_label)
        os.makedirs(cand_dir, exist_ok=True)
        # Captured NOW, not when the run finishes. This is the state of the
        # datasets the model is about to be fitted on; recording it at the end
        # would date it to a moment after the lock is released.
        fingerprints = _current_dataset_fingerprints(track)

    # Timestamped backup of every output file this task may overwrite. Training
    # tasks overwrite nothing, so TASK_OUTPUTS has no entry for them and this is
    # a no-op for the staged path -- see the note above TASK_OUTPUTS.
    try:
        pre_backup_dir = _backup_outputs(task, stamp)
    except OSError:
        pre_backup_dir = None

    if TASKS[task].get('rebuilds_dataset'):
        # Feature engineering overwrites a managed dataset: back it up first,
        # same guarantee as any Dataset Management mutation.
        #
        # A removed dataset has nothing to snapshot; backup() returns None for
        # that rather than raising, and the task is allowed to proceed and
        # rebuild the file — there is no previous version to protect. The
        # except is for a real IO failure on a file that IS there, where the
        # rebuild is still the better outcome than refusing to start.
        from app import datasets as ds_mod
        try:
            ds_mod.backup(TASKS[task]['rebuilds_dataset'])
        except OSError:
            pass

    log_action(f'ML Task Start: {TASKS[task]["label"]}', target=task,
               username=username)
    started_label = datetime.now().strftime('%b %d, %Y %I:%M %p')

    #: The run's outcome, held until every bit of cleanup is done.
    #:
    #: WHY THE SLOT IS FREED LAST
    #: The worker used to publish `running=False` and then go on to discard the
    #: candidate directory and release the pipeline lock. Anything watching the
    #: slot -- the ML page, model_restore, model_removal, and the tests -- could
    #: therefore see "idle" while an orphan directory still sat in versions/ and
    #: the lock was still held. That is not a test artifact: it is the window in
    #: which a restore could start against a half-cleaned run.
    #:
    #: So the result is parked here, and _run publishes it at the very end,
    #: after the candidate is discarded, the forecast phase has finished and the
    #: lock is released. "Not running" now means cleanup is genuinely done.
    _outcome = {}

    def _finish(result):
        """Record the run's result. Published by _run once cleanup is done."""
        _outcome['result'] = result

    def _publish():
        """Free the job slot. Called once, last, from _run's finally."""
        result = _outcome.get('result')
        if result is not None:
            result = dict(result, run_id=run_id)
        with _lock:
            if _job['running'] and _job['task'] == task:
                _job.update(running=False, task=None, label=None,
                            started_at=None, started_ts=None, phase=None,
                            started_by=None, log_path=None,
                            last_result=result or _job.get('last_result'))
                # The finished state reaches every worker in the same step
                # that frees the slot here -- including the result and its
                # run_id, which is what the page is waiting to match.
                _save_job_locked()

    # Phase 4 Stage 3. One id per upload-triggered pipeline run, carried by
    # BOTH systems' pipeline_runs rows. Two rows, not one: the classifier and
    # the forecast succeed or fail independently, so a single row could not
    # state both outcomes honestly. None for a manual run, which chains
    # nothing and therefore has nothing to tie together.
    run_group = uuid.uuid4().hex if upload_triggered else None

    def _record(outcome, stage, reason, version_label=None, rc=None,
                details=None):
        """One pipeline_runs row for a TRAINING run (Evaluate and EDA are
        maintenance tasks, not pipeline runs, and are not recorded).
        record_safely never raises, so this cannot strand the job slot."""
        if not track:
            return
        from app import pipeline_runs as pr
        pr.record_safely(
            DB_PATH, system=pr.SYSTEM_CLASSIFIER, track=track, task=task,
            trigger=trigger or (pr.TRIGGER_UPLOAD if upload_triggered
                                else pr.TRIGGER_MANUAL),
            outcome=outcome, stage=stage, reason=reason, details=details,
            run_group=run_group,
            exit_code=rc, run_label=cand_label, version_ref=version_label,
            # Only a staged candidate keeps its folder; every other outcome
            # discards it, so pointing at it would name a folder that is gone.
            run_dir=cand_dir if outcome == 'succeeded' else None,
            log_path=log_path, started_by=username,
            started_at=started_label,
            elapsed_seconds=round(time.time() - start_ts, 1))

    def _chain_forecast():
        """Phase 4 Stage 3: the forecast phase of an upload-triggered run.

        Runs after the classifier step and BEFORE the lock is released (see
        _run's finally), so both systems judge the same dataset in the same
        window. Only runs handed a lock by the pipeline get here -- an import,
        a restore or "Retrain now". (Forecast Model Management, with its manual
        forecast button, was removed: these are the only forecast runs now.)

        Each system's readiness gate decides independently, so a classifier
        that was blocked, or that failed, does not stop the forecast from
        trying: the two gates check unrelated things (rows per class versus
        months of history). There is no "skipped" state.

        Never raises: a fault here must not cost the run its lock.
        """
        if not (upload_triggered and track and lock_token):
            return
        try:
            from app import forecast_ops as fops
            ftrack = 'forecast_%s' % track
            if not fops.valid_track(ftrack):
                return                      # legacy 'crops': no forecast track
            with open(log_path, 'a', encoding='utf-8') as logf:
                logf.write('[Pipeline] Forecast phase: %s\n' % ftrack)
            summary = fops.run_chained(ftrack, username, lock_token, run_group,
                                       trigger=trigger)
            with open(log_path, 'a', encoding='utf-8') as logf:
                logf.write('[Pipeline] Forecast phase finished: %s\n'
                           % (summary.get('status') or summary.get('reason')))
            if trigger == _restore_trigger() and fops.active_version(ftrack) is None:
                # A restore that could not produce a live forecast puts back
                # the one the dataset removal took down (see
                # forecast_ops.restore_removed). Rice's current table cannot
                # produce a forecast at all, so without this a remove-and-
                # restore round trip would cost Rice its forecast for good.
                ok, msg = fops.restore_removed(
                    ftrack, AUTO_ACTOR % (username or 'system'))
                if ok is not None:
                    with open(log_path, 'a', encoding='utf-8') as logf:
                        logf.write('[Pipeline] Forecast put back: %s\n' % msg)
                    _note('Forecast: ' + msg)
        except Exception as exc:                                # noqa: BLE001
            try:
                log_action('Pipeline Forecast Phase', target=task,
                           status='Failed', details=str(exc)[:900],
                           username=username)
            except Exception:                                   # noqa: BLE001
                pass

    def _note(text):
        """Append a sentence to the run's parked result (see _outcome)."""
        result = _outcome.get('result')
        if result is not None:
            result['detail'] = ('%s %s' % (result.get('detail') or '',
                                           text)).strip()

    def _fallback_after_restore():
        """A RESTORE-triggered run that did not put a new model live puts back
        the model the dataset removal took down.

        Only for a restore, and only when no model is deployed for the track:
        the restored table is the one that model was trained on, so bringing
        it back is replacing like with like. After an IMPORT the data is new,
        and silently reviving a model trained on older data would be wrong --
        the crop stays without a model and the card says why. Runs inside the
        run's lock; never raises.
        """
        if trigger != _restore_trigger() or not track or not lock_token:
            return
        result = _outcome.get('result') or {}
        if result.get('status') == 'Success':
            return
        try:
            from app import model_removal, model_restore
            if model_removal.artifacts_present(track):
                return                      # a model is still serving
            conn = _db()
            try:
                row = conn.execute(
                    "SELECT id, version_label FROM model_versions "
                    "WHERE track = ? AND version_label LIKE '%\\_preremoval' "
                    "ESCAPE '\\' ORDER BY id DESC LIMIT 1", (track,)).fetchone()
            finally:
                conn.close()
            if row is None:
                return
            ok, msg = model_restore.restore(
                row[0], AUTO_ACTOR % (username or 'system'),
                lock_token=lock_token, pipeline_run=True)
            with open(log_path, 'a', encoding='utf-8') as logf:
                logf.write('[Pipeline] Model put back after restore: %s\n' % msg)
            _note(('The model removed with the dataset (%s) was put back, so '
                   '%s still has a live model.' % (row[1], track.title()))
                  if ok else
                  ('The model removed with the dataset (%s) could not be put '
                   'back either: %s' % (row[1], msg)))
        except Exception as exc:                                # noqa: BLE001
            _note('Putting back the removed model failed: %s' % exc)

    def _run():
        try:
            _run_body()
        except Exception as exc:                               # noqa: BLE001
            # Anything escaping the body used to kill this thread with the job
            # slot still claimed -- the ML page then showed "running" forever
            # and refused every task. With the pipeline lock released in the
            # finally below, that would also leave the lock free but the slot
            # stuck. Record the run as failed so the two agree again.
            detail = 'internal error: %s' % exc
            try:
                log_action(f'ML Task Finish: {TASKS[task]["label"]}',
                           target=task, status='Failed', details=detail[:900],
                           username=username)
            except Exception:                                  # noqa: BLE001
                pass
            _record('failed', 'crash', detail)
            # The half-written package goes BEFORE the slot is freed. _run_body
            # discards it on every path it controls, but an exception escaping
            # it would otherwise leave a directory that no version row points at
            # -- invisible to every page, and indistinguishable from a real
            # archive on disk.
            _discard_candidate(cand_dir)
            _finish({
                'task': task, 'label': TASKS[task]['label'],
                'status': 'Failed', 'detail': detail,
                'version': None, 'log_path': log_path,
                'exit_code': None, 'verified': {},
                'elapsed_seconds': round(time.time() - start_ts, 1),
                'backup_dir': None,
                'finished_at': datetime.now().strftime('%b %d, %Y %I:%M %p'),
            })
        finally:
            # The forecast phase runs INSIDE the held lock, whatever the
            # classifier did -- candidate, blocked or crashed. Its own nested
            # finally guarantees the release still happens.
            #
            # ORDER MATTERS, and it is the point of this block: forecast, then
            # release the lock, and only THEN free the job slot. Anything that
            # sees the slot free can rely on the cleanup behind it being done.
            try:
                _fallback_after_restore()
                _chain_forecast()
            finally:
                if then and lock_token:
                    # The next crop keeps the lock: free the slot first (so
                    # the next run can claim it), then hand the lock over.
                    try:
                        _publish()
                    finally:
                        _start_next(then, username, lock_token, trigger)
                else:
                    try:
                        if lock_token:
                            pipeline_lock.release(lock_token)
                    finally:
                        _publish()

    def _child_env():
        """Environment for the training subprocess.

        The redirect is SET for a staged run and explicitly REMOVED otherwise,
        never just left alone: a value inherited from the parent environment
        would send a plain Evaluate's results into some previous candidate's
        directory, and the run would then fail verification for a reason with no
        visible cause.
        """
        env = dict(os.environ)
        if cand_dir:
            env[P.MODELS_OUT_ENV] = cand_dir
        else:
            env.pop(P.MODELS_OUT_ENV, None)
        return env

    def _blocked(report, why):
        """Record a run the readiness gate refused to start.

        STATUS_BLOCKED, not 'Failed', and the distinction is load-bearing.
        model_status() reads the job slot's last_result and reports "Training Failed"
        for the track when it sees a failed run -- which would be a lie here:
        nothing was trained, nothing was touched, and the deployed model is
        exactly as healthy as it was a second ago. The run was correctly
        refused, and the tile must keep saying Active.
        """
        _discard_candidate(cand_dir)
        detail = why or 'blocked by the readiness gate'
        log_action(f'ML Task Finish: {TASKS[task]["label"]}', target=task,
                   status=STATUS_BLOCKED, details=detail[:900],
                   username=username)
        _record('blocked', 'readiness', detail,
                details=({'readiness_status': (report or {}).get('status'),
                          'failed_checks': [
                              {'key': c.get('key'), 'label': c.get('label'),
                               'detail': c.get('detail')}
                              for c in (report or {}).get('checks') or []
                              if c.get('blocking') and not c.get('ok')]}
                         if report else None))
        # Surfaced on the dataset card too, so the reason is visible without
        # opening the ML console -- the administrator who triggered this was
        # most likely on Dataset Management when they did.
        try:
            from app import datasets as ds_mod
            key = (TRACK_DATASETS.get(track) or [track])[0]
            ds_mod.note_training_blocked(key, detail)
        except Exception:                                       # noqa: BLE001
            pass
        _clear_prediction_caches()
        _finish({
            'task': task, 'label': TASKS[task]['label'],
            'status': STATUS_BLOCKED, 'detail': detail,
            'version': None, 'log_path': log_path,
            'exit_code': None, 'verified': {},
            'readiness': report or {},
            'elapsed_seconds': round(time.time() - start_ts, 1),
            'backup_dir': None,
            'finished_at': datetime.now().strftime('%b %d, %Y %I:%M %p'),
        })

    def _preflight(readiness_holder):
        """Readiness gate, then the EDA snapshot. (ok, detail).

        Runs in the WORKER thread, after the lock is held and the fingerprint is
        recorded, before the subprocess starts -- so the table it judges is the
        table that will be trained on, and a refusal costs no training time.

        Order is gate-then-snapshot on purpose: a blocked run creates no
        candidate, so a snapshot taken first would belong to nothing.
        """
        from app import training_readiness as tr
        with open(log_path, 'a', encoding='utf-8') as logf:
            logf.write('[Pipeline] Readiness check: %s\n' % track)
            logf.flush()
            key = (TRACK_DATASETS.get(track) or [track])[0]
            try:
                import pandas as pd
                from app import datasets as ds_mod
                # Through the MANAGED dataset registry, not paths.crop_table().
                # Both resolve to the same file in production, but
                # ds.DATASETS[key]['path'] is the app-facing API every other
                # consumer reads. The gate has to judge the file the rest of the
                # system calls this crop's dataset, not hold a second opinion
                # about where that lives.
                df = pd.read_csv(ds_mod.DATASETS[key]['path'])
            except Exception as exc:                            # noqa: BLE001
                logf.write('[Pipeline] Readiness check FAILED to read the '
                           'training table: %s\n' % exc)
                return False, 'could not read the %s training table: %s' % (
                    track, exc)

            report = tr.assess(track, df,
                               rejected_pct=tr.rejected_pct(key),
                               active=tr.active_training_facts(track))
            readiness_holder['report'] = report
            logf.write('[Pipeline] Readiness: %s — %s\n'
                       % (report['status'], report['reason']))
            for w in report['warnings']:
                logf.write('[Pipeline] Warning: %s\n' % w['text'])
            if not report['can_train']:
                logf.flush()
                return False, report['reason']
            # Past the gate: retire any notice from a previous refusal so the
            # dataset card stops describing a block that no longer applies.
            try:
                from app import datasets as ds_mod
                ds_mod.clear_training_blocked(key)
            except Exception:                                   # noqa: BLE001
                pass

            # EDA snapshot. A failure here is reported and does NOT stop the
            # run: it is a descriptive artifact for the reviewer, not a
            # correctness gate, and losing a chart payload is no reason to
            # discard a model that trained correctly.
            logf.write('[Pipeline] EDA snapshot: %s\n' % track)
            logf.flush()
            try:
                from app import eda_analysis
                snap = eda_analysis.get_eda(key)
                if not _write_json_at(cand_dir, EDA_SNAPSHOT_FILE, snap):
                    raise OSError('could not write %s' % EDA_SNAPSHOT_FILE)
                logf.write('[Pipeline] EDA snapshot stored with the candidate\n')
            except Exception as exc:                            # noqa: BLE001
                readiness_holder.setdefault('report', {}).setdefault(
                    'warnings', []).append(
                        {'key': 'no_eda',
                         'text': 'The exploratory-analysis snapshot could not be '
                                 'taken for this candidate (%s), so the approval '
                                 'page has no data profile to show. The model '
                                 'itself trained normally.' % exc})
                logf.write('[Pipeline] EDA snapshot skipped: %s\n' % exc)
            logf.flush()
        return True, ''

    def _run_body():
        status, detail, rc, verified = 'Success', '', None, {}
        stage = None
        readiness_holder = {}

        # The gate writes the first lines of the log itself, so the console can
        # show its steps; the subprocess then APPENDS to the same file.
        if cand_dir:
            with open(log_path, 'w', encoding='utf-8'):
                pass
            ok, why = _preflight(readiness_holder)
            if not ok:
                _blocked(readiness_holder.get('report'), why)
                return

        try:
            with open(log_path, 'a' if cand_dir else 'w', encoding='utf-8') as logf:
                proc = subprocess.Popen(
                    [python.path, '-u', RUNNER, task],
                    cwd=BASE_DIR, stdout=logf, stderr=subprocess.STDOUT,
                    env=_child_env())
                # Wait in slices so the lock's heartbeat stays fresh for as
                # long as the run genuinely lives; a dead worker stops beating
                # and its lock goes stale on its own.
                while True:
                    try:
                        rc = proc.wait(timeout=pipeline_lock.HEARTBEAT_SECONDS)
                        break
                    except _TimeoutExpired:
                        if lock_token:
                            pipeline_lock.heartbeat(lock_token)
            if rc != 0:
                status = 'Failed'
                stage = 'training'
                detail = f'exit code {rc} — see log {os.path.basename(log_path)}'
        except OSError as exc:
            status, detail, stage = 'Failed', str(exc), 'launch'

        # Success is only reported after the expected outputs are confirmed
        # to exist and to have been rewritten by this very run.
        if status == 'Success':
            with _lock:
                _job['phase'] = 'verifying'
                _save_job_locked()
            if cand_dir:
                ok, problem, verified = _verify_candidate(
                    track, cand_dir, start_ts)
            else:
                ok, problem, verified = _verify_outputs(task, start_ts)
            if not ok:
                status = 'Failed'
                stage = 'verification'
                detail = f'output verification failed: {problem}'

        version_label = None
        if track:
            if status == 'Success':
                try:
                    # The readiness record goes in BEFORE the row is written:
                    # once the row exists the approval page will look for it,
                    # and a candidate whose warnings are missing reads as a
                    # candidate with no warnings.
                    _store_readiness(track, cand_dir,
                                     readiness_holder.get('report'))
                    version_label = _register_candidate(
                        track, cand_label, cand_dir, username, fingerprints)
                except (OSError, ValueError, sqlite3.Error) as exc:
                    # The package is on disk but unrecorded, so nothing can find
                    # it and nothing can approve it. Discard it rather than leave
                    # an orphan directory that looks like a real version.
                    status = 'Failed'
                    stage = 'registration'
                    detail = f'trained OK but the candidate could not be recorded: {exc}'
                    _discard_candidate(cand_dir)
                if status == 'Success':
                    # No approval step: the new version goes live now, inside
                    # this run's lock and before the job slot is freed, so
                    # nothing can start between "trained" and "live". The
                    # newest model always wins -- a deliberate choice, so no
                    # score comparison gates it.
                    ok_act, act_msg = _activate_automatically(
                        version_label, username, lock_token)
                    if ok_act:
                        detail = (f'{version_label} trained and is now the '
                                  f'live model (activated automatically).')
                    else:
                        # Kept, not discarded: it is registered and verified,
                        # and the version history can still put it live.
                        status = 'Failed'
                        stage = 'activation'
                        detail = (f'{version_label} trained, but it could not '
                                  f'be activated: {act_msg} The previous model '
                                  f'is still live; {version_label} is kept in '
                                  f'the model version history.')
            else:
                # Nothing deployed was touched, so there is nothing to restore;
                # the half-written package is simply thrown away.
                _discard_candidate(cand_dir)
        elif status != 'Success' and pre_backup_dir:
            if _restore_outputs(pre_backup_dir):
                detail += ' — previous outputs restored from backup'

        _clear_prediction_caches()
        log_action(f'ML Task Finish: {TASKS[task]["label"]}', target=task,
                   status=status, details=detail, username=username)
        _record('succeeded' if status == 'Success' else 'failed', stage,
                detail, version_label=version_label, rc=rc)
        _finish({
            'task': task, 'label': TASKS[task]['label'],
            'status': status, 'detail': detail,
            'version': version_label, 'log_path': log_path,
            'exit_code': rc,
            'verified': verified,
            'elapsed_seconds': round(time.time() - start_ts, 1),
            'backup_dir': (os.path.relpath(pre_backup_dir, BASE_DIR)
                           if pre_backup_dir else None),
            'finished_at': datetime.now().strftime('%b %d, %Y %I:%M %p'),
        })

    # Keeps the shared record's heartbeat fresh for as long as THIS process
    # holds the run. If the process dies, the heartbeat stops with it, and
    # every other worker reports the run as interrupted instead of running
    # forever (job_state.STALE_AFTER). Stops itself once the slot is freed.
    # Started BEFORE the worker: if it cannot start, start_task's cleanup
    # frees the slot and nothing has run -- the reverse order could leave a
    # live worker behind a slot that cleanup had just marked idle.
    job_state.start_heartbeat(lambda: _heartbeat(run_id))
    threading.Thread(target=_run, daemon=True).start()
    return True, f'{TASKS[task]["label"]} started.'


# ------------------------------------------------------- results (read-only)

def _file_info(path):
    """Real size/mtime facts about a file (never fabricated)."""
    if not os.path.isfile(path):
        return None
    return {
        'name': os.path.basename(path),
        'size_kb': round(os.path.getsize(path) / 1024, 1),
        'modified': datetime.fromtimestamp(os.path.getmtime(path))
                    .strftime('%b %d, %Y %I:%M:%S %p'),
        'mtime': os.path.getmtime(path),
    }


def _rice_labels():
    """Class labels for the Rice confusion matrices (from the encoder the
    pipeline itself saved)."""
    labels = {'pest': [], 'severity': ['Low', 'Moderate', 'High']}
    try:
        import joblib
        cats = joblib.load(os.path.join(MODELS_DIR, 'pest_categories.pkl'))
        labels['pest'] = [str(c) for c in list(cats)]
    except Exception:  # noqa: BLE001 — labels are cosmetic; matrix still shown
        pass
    return labels


def task_results(task):
    """Everything the page needs to display a run's REAL outputs: artifact
    listings, the pipeline's own metrics reports, and refreshed table data.
    Read-only — safe to call at any time."""
    if task not in TASKS:
        return None

    # Cross-process: the results panel asks right after a run finishes, and
    # that request can land on a worker that did not run it.
    last = _job_view().get('last_result')
    out = {
        'task': task,
        'label': TASKS[task]['label'],
        'last_result': last if (last and last.get('task') == task) else None,
        'metrics_table': [[name, row] for name, row in active_metrics()],
        'last_trained': active_last_trained(),
        'versions': list_versions(),
        'active_versions': active_versions(),
    }

    if task == 'eda':
        charts = []
        for path in sorted(glob.glob(os.path.join(EDA_DIR, '*.png'))):
            charts.append(_file_info(path))
        out['charts'] = charts
        out['report'] = _file_info(EDA_REPORT)

    elif task in ('train_rice', 'evaluate'):
        out['report'] = _load_json('evaluation_results.json')
        out['labels'] = _rice_labels()
        rows, _ = _csv_shape(P.rice_table())
        out['dataset_rows'] = rows
        out['report_file'] = _file_info(
            os.path.join(MODELS_DIR, 'evaluation_results.json'))

    elif task in ('train_mango', 'train_eggplant'):
        crop = task.split('_', 1)[1]
        out['report'] = crop_report(crop)
        out['report_file'] = _file_info(
            os.path.join(MODELS_DIR, P.CROP_REPORT_FILE[crop]))

    return out
