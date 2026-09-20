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
from datetime import datetime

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
#: No value reaching the writers is user-controlled: _archive_version takes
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
        'description': 'Retrains the Rice pest Decision Tree and severity Random Forest '
                       'on the current Rice Training Dataset, then re-evaluates and '
                       'refreshes all metrics.',
        'warning': 'Replaces the production Rice models. The previous version is '
                   'archived automatically and restored if training fails.',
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
        'description': 'Retrains the Mango pest and severity Random Forests on the '
                       'current Mango Training Dataset, then re-evaluates and '
                       'refreshes its metrics.',
        'warning': 'Replaces the production Mango models. The previous version is '
                   'archived automatically and restored if training fails.',
        'train_track': 'mango',
    },
    'train_eggplant': {
        'label': 'Train Eggplant Model (Random Forest)',
        'script': 'src/train_crop_rf.py',
        'icon': 'bi-cpu-fill',
        'description': 'Retrains the Eggplant pest and severity Random Forests on the '
                       'current Eggplant Training Dataset, then re-evaluates and '
                       'refreshes its metrics.',
        'warning': 'Replaces the production Eggplant models. The previous version is '
                   'archived automatically and restored if training fails.',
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

NO_TEST_SPLIT_MESSAGE = (
    'The deployed Rice version has no stored test split -- it was restored from '
    'an archive made before the split was kept with each version. Evaluating it '
    'against another run\'s split could score it on rows it was trained on, so '
    'Evaluate is unavailable. Retrain Rice to evaluate it.')

# Every file (or glob) a task may create/overwrite, relative to BASE_DIR.
# Used for the timestamped pre-run backup, failure restore, and the
# post-run output verification that gates the "Success" status.
TASK_OUTPUTS = {
    'eda':        ['eda_output/*.png', 'EDA_REPORT.md'],
    # training_ranges.json is listed for BOTH training tracks and belongs to
    # NEITHER of them. It is one document covering Rice, Mango and Eggplant, and
    # build_training_ranges.run() rewrites the whole thing from whichever crop
    # tables are on disk — so each training task rewrites it, and each therefore
    # has to be able to put it back. It is deliberately absent from TRACK_FILES
    # and from app.model_removal's removal unit for the same reason: a
    # track-scoped archive or deletion must not carry a file that describes the
    # other crops (see the note in app/model_removal.py).
    'train_rice':  ['models/' + f for f in TRACK_FILES['rice']]
                   + ['models/training_ranges.json'],
    'train_mango':    ['models/' + f for f in TRACK_FILES['mango']]
                      + ['models/training_ranges.json'],
    'train_eggplant': ['models/' + f for f in TRACK_FILES['eggplant']]
                      + ['models/training_ranges.json'],
    'evaluate':   ['models/evaluation_results.json'],
}

# Freshness verification checks only the files the run itself rewrites.
# TASK_OUTPUTS above stays broader on purpose: it drives the pre-run backup,
# which must also cover companion files (e.g. pest_categories.pkl belongs to
# the rice track archive but is written by feature engineering, and the
# eggplant pest files are only written when >1 pest class exists).
TASK_VERIFY = dict(TASK_OUTPUTS)
TASK_VERIFY['train_rice'] = ['models/pest_model.pkl',
                             'models/severity_model.pkl',
                             'models/feature_cols.pkl',
                             'models/evaluation_results.json']
TASK_VERIFY['train_mango'] = ['models/mango_feature_cols.pkl',
                              'models/mango_pest_rf.pkl',
                              'models/mango_severity_rf.pkl',
                              'models/mango_model_report.json']
# eggplant_pest_rf.pkl is deliberately absent: it is written only when the table
# has more than one pest class (src/train_crop_rf._train_eggplant). It stays a
# REQUIRED file of the track for archive/restore purposes, where its absence
# really is a broken package.
TASK_VERIFY['train_eggplant'] = ['models/eggplant_feature_cols.pkl',
                                 'models/eggplant_severity_rf.pkl',
                                 'models/eggplant_model_report.json']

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
                           #  'verified','elapsed_seconds','exit_code'}
}


# ------------------------------------------------------------------ metrics

def _load_json(name):
    path = os.path.join(MODELS_DIR, name)
    if os.path.exists(path):
        try:
            with open(path) as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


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


def _archive_version(track, trained_by):
    """Copy the freshly-trained model files into a version folder and record
    it in model_versions as the new active version for its track."""
    # FIRST, before anything is created on disk or in the database. The CHECK
    # constraint model_versions used to carry was the backstop against an
    # unknown track reaching the registry; it was removed so that per-crop
    # tracks CAN be stored (app/schema_migrations.py), and this is that backstop
    # moved up a layer. It has to precede os.makedirs below, or a bad value
    # still leaves an empty archive directory behind before failing.
    if not valid_track(track):
        raise ValueError('refusing to register a model version for unknown '
                         'track %r (known: %s)'
                         % (track, ', '.join(sorted(TRACKS))))
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    label = f'{track}_v{stamp}'
    dest = os.path.join(VERSIONS_DIR, label)
    os.makedirs(dest, exist_ok=True)
    for name in TRACK_FILES[track]:
        src = os.path.join(MODELS_DIR, name)
        if os.path.exists(src):
            shutil.copy2(src, dest)
    # Companion artifacts: archived so a future restore can put the whole
    # package back together. Archiving only — what a training run DEPLOYS is
    # unchanged, as are TASK_OUTPUTS/TASK_VERIFY and the row written below.
    for name in COMPANION_FILES.get(track, []):
        src = os.path.join(MODELS_DIR, name)
        if os.path.exists(src):
            shutil.copy2(src, dest)

    metrics_summary = {}
    if track == 'rice':
        full = _load_json('evaluation_results.json')
        if full:
            # Same nesting as the crop summaries ({crop: {model: metrics}}) so
            # the version-history template renders every track identically.
            metrics_summary = {'rice': {
                'pest': _metric_row(full.get('pest_model')),
                'severity': _metric_row(full.get('severity_model'))}}
    else:
        # A per-crop track summarises only its own crop. The legacy 'crops'
        # track summarises both, which is what its archives actually contain.
        crops = ['mango', 'eggplant'] if track == 'crops' else [track]
        for crop in crops:
            full = crop_report(crop)
            if crop in full:
                metrics_summary[crop] = {
                    m.replace('_model', ''): _metric_row(full[crop].get(m))
                    for m in ('pest_model', 'severity_model')
                    if m in full[crop]}

    fingerprints = json.dumps(_current_dataset_fingerprints(track))

    conn = _db()
    conn.execute("UPDATE model_versions SET active = 0 WHERE track = ?", (track,))
    conn.execute(
        "INSERT INTO model_versions "
        "(track, version_label, archive_dir, metrics_json, trained_by, active, "
        " dataset_fingerprint) "
        "VALUES (?, ?, ?, ?, ?, 1, ?)",
        # Forward slashes regardless of host: relpath emits the host's
        # separator, and a backslash spelling does not resolve on POSIX, so a
        # version registered on Windows would be unrestorable after deployment
        # to a Linux host. See src/paths.py.
        (track, label, os.path.relpath(dest, BASE_DIR).replace(os.sep, '/'),
         json.dumps(metrics_summary), trained_by, fingerprints))
    _retire_legacy_if_superseded(conn, track)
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
    with _lock:
        running_task = _job['task'] if _job['running'] else None
        last = _job['last_result']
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
        out[track] = {
            'model_status': model_status(track),
            'datasets': datasets,
            'needs_retrain': any(d['status'] == 'Ready to Retrain'
                                 for d in datasets),
            'legacy_version': (row['version_label']
                               if row and is_legacy else None),
        }
    return out


def _snapshot_for_rollback(track):
    """Copy the current model files aside so a failed training run can be
    rolled back (the training scripts overwrite models/ in place)."""
    dest = os.path.join(VERSIONS_DIR, f'_rollback_{track}')
    shutil.rmtree(dest, ignore_errors=True)
    os.makedirs(dest, exist_ok=True)
    # Companions too. Training rewrites them (the Rice label map, severity
    # audit and test split), so a failed run restored from required files alone
    # would leave the old models beside a new run's split and label map.
    for name in TRACK_FILES[track] + COMPANION_FILES.get(track, []):
        src = os.path.join(MODELS_DIR, name)
        if os.path.exists(src):
            shutil.copy2(src, dest)
    return dest


def _rollback(track, snapshot_dir):
    for name in os.listdir(snapshot_dir):
        shutil.copy2(os.path.join(snapshot_dir, name),
                     os.path.join(MODELS_DIR, name))
    shutil.rmtree(snapshot_dir, ignore_errors=True)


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
    elif task in ('train_rice', 'evaluate'):
        report = _load_json('evaluation_results.json')
        if report.get('pest_model', {}).get('accuracy') is None:
            problems.append('evaluation_results.json has no pest-model metrics')
        else:
            facts['Metrics refreshed'] = 'evaluation_results.json'
    elif task in ('train_mango', 'train_eggplant'):
        crop = task.split('_', 1)[1]
        name = P.CROP_REPORT_FILE[crop]
        report = _load_json(name)
        if crop not in report:
            problems.append(f'{name} has no {crop} section')
        else:
            facts['Metrics refreshed'] = name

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
    with _lock:
        status = {
            'running': _job['running'],
            'task': _job['task'],
            'label': _job['label'],
            'started_at': _job['started_at'],
            'started_ts': _job['started_ts'],
            'phase': _job['phase'],
            'started_by': _job['started_by'],
            'last_result': _job['last_result'],
            'log_tail': '',
        }
        log_path = _job['log_path'] if _job['running'] else (
            (_job['last_result'] or {}).get('log_path'))
    if log_path and os.path.exists(log_path):
        try:
            with open(log_path, 'r', encoding='utf-8', errors='replace') as f:
                lines = f.readlines()
            status['log_tail'] = ''.join(lines[-400:])
        except OSError:
            pass
    return status


def start_task(task, username):
    """Launch a task in a background subprocess. Returns (ok, message)."""
    if task not in TASKS:
        return False, 'Unknown task.'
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
    lock_token = None
    if task in LOCKING_TASKS:
        try:
            lock_token = pipeline_lock.acquire(
                'evaluate' if task == 'evaluate' else 'train',
                crop=TASKS[task]['train_track'] or 'rice', owner=username)
        except pipeline_lock.PipelineBusy as exc:
            return False, str(exc)

    start_ts = time.time()
    with _lock:
        if _job['running']:
            if lock_token:
                pipeline_lock.release(lock_token)
            return False, (f"Another operation ({_job['label']}) is still "
                           "running. Please wait for it to finish.")
        _job.update(running=True, task=task, label=TASKS[task]['label'],
                    started_at=datetime.now().strftime('%b %d, %Y %I:%M %p'),
                    started_ts=start_ts, phase='running',
                    started_by=username)
    try:
        return _launch(task, username, python, start_ts, lock_token)
    except BaseException:
        # Anything that fails before the worker thread owns the lock must give
        # it back, or every write in the app is refused until it goes stale.
        if lock_token:
            pipeline_lock.release(lock_token)
        with _lock:
            _job.update(running=False, task=None, label=None, started_at=None,
                        started_ts=None, phase=None, started_by=None,
                        log_path=None)
        raise


def _launch(task, username, python, start_ts, lock_token):
    """The body of start_task after the job slot and lock are claimed."""

    os.makedirs(ML_LOG_DIR, exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    log_path = os.path.join(ML_LOG_DIR, f'{task}_{stamp}.log')
    with _lock:
        _job['log_path'] = log_path

    track = TASKS[task]['train_track']
    rollback_dir = _snapshot_for_rollback(track) if track else None

    # Timestamped backup of every output file this task may overwrite
    # (in addition to the track rollback snapshot for training tasks).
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
            with _lock:
                if _job['running'] and _job['task'] == task:
                    _job.update(running=False, task=None, label=None,
                                started_at=None, started_ts=None, phase=None,
                                started_by=None, log_path=None,
                                last_result={
                                    'task': task,
                                    'label': TASKS[task]['label'],
                                    'status': 'Failed', 'detail': detail,
                                    'version': None, 'log_path': log_path,
                                    'exit_code': None, 'verified': {},
                                    'elapsed_seconds': round(
                                        time.time() - start_ts, 1),
                                    'backup_dir': None,
                                    'finished_at': datetime.now()
                                    .strftime('%b %d, %Y %I:%M %p'),
                                })
        finally:
            if lock_token:
                pipeline_lock.release(lock_token)

    def _run_body():
        status, detail, rc, verified = 'Success', '', None, {}
        try:
            with open(log_path, 'w', encoding='utf-8') as logf:
                proc = subprocess.Popen(
                    [python.path, '-u', RUNNER, task],
                    cwd=BASE_DIR, stdout=logf, stderr=subprocess.STDOUT)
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
                detail = f'exit code {rc} — see log {os.path.basename(log_path)}'
        except OSError as exc:
            status, detail = 'Failed', str(exc)

        # Success is only reported after the expected outputs are confirmed
        # to exist and to have been rewritten by this very run.
        if status == 'Success':
            with _lock:
                _job['phase'] = 'verifying'
            ok, problem, verified = _verify_outputs(task, start_ts)
            if not ok:
                status = 'Failed'
                detail = f'output verification failed: {problem}'

        version_label = None
        if track:
            if status == 'Success':
                try:
                    version_label = _archive_version(track, username)
                    detail = f'archived as {version_label}'
                except (OSError, sqlite3.Error) as exc:
                    detail = f'trained OK but version archive failed: {exc}'
                shutil.rmtree(os.path.join(VERSIONS_DIR, f'_rollback_{track}'),
                              ignore_errors=True)
            elif rollback_dir and os.path.isdir(rollback_dir):
                _rollback(track, rollback_dir)
                detail += ' — previous models restored'
        elif status != 'Success' and pre_backup_dir:
            if _restore_outputs(pre_backup_dir):
                detail += ' — previous outputs restored from backup'

        _clear_prediction_caches()
        log_action(f'ML Task Finish: {TASKS[task]["label"]}', target=task,
                   status=status, details=detail, username=username)
        with _lock:
            _job.update(running=False, task=None, label=None,
                        started_at=None, started_ts=None, phase=None,
                        started_by=None, log_path=None,
                        last_result={
                            'task': task, 'label': TASKS[task]['label'],
                            'status': status, 'detail': detail,
                            'version': version_label, 'log_path': log_path,
                            'exit_code': rc,
                            'verified': verified,
                            'elapsed_seconds': round(time.time() - start_ts, 1),
                            'backup_dir': (os.path.relpath(pre_backup_dir, BASE_DIR)
                                           if pre_backup_dir else None),
                            'finished_at': datetime.now()
                            .strftime('%b %d, %Y %I:%M %p'),
                        })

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

    last = _job['last_result']
    out = {
        'task': task,
        'label': TASKS[task]['label'],
        'last_result': last if (last and last.get('task') == task) else None,
        'metrics_table': [[name, row] for name, row in current_metrics()],
        'last_trained': last_trained(),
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
