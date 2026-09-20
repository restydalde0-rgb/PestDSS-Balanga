"""Single source of truth for the project's managed data and model locations.

WHY THIS LIVES IN src/ AND NOT app/
-----------------------------------
`src/` never imports `app/` — the pipeline scripts run standalone from the CLI,
and only wsgi.py crosses the boundary in the other direction. A path registry
that both layers can consult therefore has to sit in `src/`, not in
`app/datasets.py`. `app.datasets.DATASETS[...]['path']` stays the app-facing
API; it just stops owning the literal and reads it from here instead.

DESIGN CONSTRAINTS
------------------
* Standard library only — no pandas, no Flask, no project imports. This module
  is imported by the Flask app, by the analytics engine and by standalone
  scripts, so it must be safe to import from a bare interpreter.
* No I/O at import time. Nothing here touches the filesystem; these are string
  constants. Whether a file EXISTS is a separate question, deliberately, so a
  missing dataset never breaks an import.
* Path spellings match what the call sites already produced, byte for byte, so
  routing an existing site through this module is a pure refactor.

WHAT IS DELIBERATELY NOT HERE
-----------------------------
The four training scripts (feature_engineering, train_model, evaluate_model,
compare_models) and experiment_rainfall keep their own local constants on
purpose. They are read-once module globals that play no part in dataset-absence
handling, and leaving them alone keeps this refactor out of the training path.

WHAT IS HERE THAT LOOKS LIKE A TRAINING CONSTANT
-------------------------------------------------
The per-crop Mango/Eggplant artifact filenames (CROP_FEATURE_COLS_FILE,
CROP_REPORT_FILE) and their legacy shared equivalents (LEGACY_ARTIFACT_OF) DO
live here, and that is not an exception to the rule above. They are not
read-once training globals: the training script writes them, the Flask app
checks them for "is this model deployed?", and src/predict_crops.py loads them
at inference time. Three layers, one set of names -- which is exactly what this
module is for. They were first defined in src/train_crop_rf.py and moved here
when inference needed them, because src/ cannot import app/ and the web layer
should not import a training module (and scikit-learn with it) to read strings.
"""
import os

#: Repo root. `os.path.dirname(os.path.dirname(...))` on this file's directory,
#: matching the idiom every existing call site already uses.
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DATA_DIR      = os.path.join(BASE_DIR, 'data')
RAW_DIR       = os.path.join(DATA_DIR, 'raw')
PROCESSED_DIR = os.path.join(DATA_DIR, 'processed')
MODELS_DIR    = os.path.join(BASE_DIR, 'models')

#: Prepared per-crop training table, by managed-dataset key.
#:
#: Rice's table is the FEATURE-ENGINEERING OUTPUT (features.csv), not a raw
#: file: the Rice dataset a model trains on is produced by the pipeline, which
#: is why "replace the Rice dataset" and "rebuild features.csv" are the same
#: operation. Mango and Eggplant are prepared tables in their own right.
CROP_TABLE_FILE = {
    'rice':     'features.csv',
    'mango':    'mango_training.csv',
    'eggplant': 'eggplant_training.csv',
}

CROP_TABLE = {key: os.path.join(PROCESSED_DIR, name)
              for key, name in CROP_TABLE_FILE.items()}

#: The three prepared tables, in the fixed order the health checks report them.
CROP_TABLE_FILES = tuple(CROP_TABLE_FILE[k] for k in ('rice', 'mango', 'eggplant'))

# -- Per-crop Mango / Eggplant model artifacts ---------------------------------
#
# Mango and Eggplant are independent model tracks. Each writes its OWN copy of
# the feature-order contract and its OWN metrics report, so a crop's version
# archive restores without depending on the other crop's training run.

#: The two Random-Forest crops, in display order.
RF_CROPS = ('mango', 'eggplant')

#: Per-crop feature-order contract (a 10-element list, identical for both crops
#: today -- which is why a single shared file worked, and why it only worked by
#: coincidence).
CROP_FEATURE_COLS_FILE = {'mango': 'mango_feature_cols.pkl',
                          'eggplant': 'eggplant_feature_cols.pkl'}

#: Per-crop metrics report. Same shape as the legacy combined report (a dict
#: keyed by crop), so a reader falling back to it needs a different filename,
#: not a different code path.
CROP_REPORT_FILE = {'mango': 'mango_model_report.json',
                    'eggplant': 'eggplant_model_report.json'}

#: The legacy shared artifacts from when both crops trained as one 'crops'
#: track. Never split or rewritten: crop_models_report.json is a historical
#: evaluation record. Still written by a combined train_crop_rf.run(None).
LEGACY_CROP_FEATURE_COLS_FILE = 'crop_feature_cols.pkl'
LEGACY_CROP_REPORT_FILE = 'crop_models_report.json'

#: Per-crop artifact -> the legacy shared file that serves in its place until
#: the crop is retrained on its own.
#:
#: Every existing deployment is in this state the moment the split ships: the
#: per-crop forests are on disk, but mango_feature_cols.pkl and
#: mango_model_report.json are not, because only a per-crop training run writes
#: them. "Is Mango deployed?" (app.model_removal) and "can Mango be loaded?"
#: (src.predict_crops) both resolve through this one map, so they cannot give
#: different answers.
LEGACY_ARTIFACT_OF = {
    CROP_FEATURE_COLS_FILE['mango']:    LEGACY_CROP_FEATURE_COLS_FILE,
    CROP_FEATURE_COLS_FILE['eggplant']: LEGACY_CROP_FEATURE_COLS_FILE,
    CROP_REPORT_FILE['mango']:          LEGACY_CROP_REPORT_FILE,
    CROP_REPORT_FILE['eggplant']:       LEGACY_CROP_REPORT_FILE,
}

# -- Where a training run WRITES its artifacts -----------------------------------
#
# MODELS_DIR is where the DEPLOYED artifacts live: what src/predict.py and
# src/predict_crops.py load, and what the Flask app reads for "is this model
# deployed?". Nothing may overwrite it except a human-approved activation.
#
# A training run therefore must not write there at all. It writes into a
# candidate directory instead, and an administrator decides whether that
# candidate becomes the deployed model. The directory is passed to the training
# SUBPROCESS through this environment variable, because the five scripts that
# produce artifacts (train_model, evaluate_model, train_crop_rf,
# feature_engineering, build_training_ranges) run in their own interpreter --
# there is no function call to thread a parameter through, and giving each of
# them a new CLI argument would change five public entry points that
# run_pipeline.py and the standalone CLI also call.
#
# READ AT CALL TIME, never captured into a module global. A module-level
# `MODELS_DIR = models_out()` would freeze whatever the environment held at
# import, which is wrong in both directions: the Flask process (where the
# variable is never set) would be correct only by accident, and a test that sets
# it would find the value already baked in.
MODELS_OUT_ENV = 'PESTDSS_MODELS_OUT'


def models_out():
    """Directory a training run writes its model artifacts to.

    The deployed models/ directory unless PESTDSS_MODELS_OUT names somewhere
    else -- which only the ML Management training subprocess ever does, so
    every other caller (the web app, the CLI pipelines, inference) gets
    MODELS_DIR exactly as before.

    A blank or whitespace value is treated as unset rather than as "write to
    the current directory": an environment variable that got emptied somewhere
    in a shell wrapper must not silently scatter .pkl files into the process's
    working directory.
    """
    override = (os.environ.get(MODELS_OUT_ENV) or '').strip()
    return override or MODELS_DIR


#: Preprocessing output that feature engineering consumes.
MERGED_CSV = os.path.join(PROCESSED_DIR, 'merged_data.csv')

#: The auxiliary weather file (°F, analytics-only). NOT weather_data.csv, which
#: is the real NASA POWER table — the two are routinely confused.
WEATHER_FILE_CSV = os.path.join(RAW_DIR, 'Weather Data.csv')


def crop_table(key):
    """Absolute path to a crop's prepared training table.

    Raises KeyError on an unknown key rather than returning None: a typo'd crop
    key is a programming error, and silently handing back None would surface it
    much later as a confusing "dataset not found".
    """
    return CROP_TABLE[key]


def rice_table():
    """Absolute path to the Rice training table (data/processed/features.csv)."""
    return CROP_TABLE['rice']


def repo_rel(path):
    """Repo-relative, forward-slash spelling of `path`, for display and for the
    output manifests that are declared relative to the repo root.

    Forward slashes regardless of platform: these strings are compared against
    and rendered next to manifest entries that have always been written with
    '/', so normalising here keeps a Windows run's output identical to the
    literals it replaces. A path outside the repo is returned unchanged.
    """
    try:
        rel = os.path.relpath(path, BASE_DIR)
    except ValueError:
        # Different drive on Windows — not relative to the repo at all.
        return path
    if rel.startswith(os.pardir):
        return path
    return rel.replace(os.sep, '/')


# ── Stored artifact paths (database ↔ filesystem) ─────────────────────────────
#
# `model_versions.archive_dir` and `forecast_versions.archive_dir` hold a
# REPO-RELATIVE directory produced by os.path.relpath at write time. relpath
# emits the HOST's separator, so a row written on Windows reads
# 'models\versions\<label>' while one written on Linux reads
# 'models/versions/<label>'.
#
# That asymmetry is a one-way portability hazard:
#
#   Windows  'models/versions/X'  -> C:\repo\models\versions\X   resolves
#   Windows  'models\versions\X'  -> C:\repo\models\versions\X   resolves
#   POSIX    'models/versions/X'  -> /repo/models/versions/X     resolves
#   POSIX    'models\versions\X'  -> /repo/models\versions\X     DOES NOT RESOLVE
#
# On POSIX the backslash form is a single FILENAME, not a path, so the
# containment check below fails and the caller gets None — an approved forecast
# package silently reads as "not active". Forward slashes work on both
# platforms, so '/' is the portable spelling: write it (see the call sites that
# append .replace(os.sep, '/')) and normalise it on read (below), which lets
# rows already stored with backslashes self-heal without a database migration.

def from_repo_rel(rel, pathmod=os.path):
    """OS-native spelling of a stored repo-relative path.

    Accepts either separator and rejoins with `pathmod`'s. Absolute values are
    returned untouched: the forecast writer falls back to an absolute path when
    the versions directory sits on another drive, and re-splitting that would
    corrupt it.

    Parent references ('..') are deliberately PRESERVED rather than collapsed
    here, so a tampered row becomes a real traversal that
    resolve_versioned_dir's containment check can recognise and refuse — on
    POSIX a backslash traversal used to be an inert filename that the check
    never even saw.

    A POSIX directory name may legally contain a backslash; such a name would be
    split here. Every value this reads is written by os.path.relpath over
    'models/versions/<version_label>', and version labels are generated as
    'forecast_<track>_v<timestamp>', so no such name is reachable.
    """
    if not rel:
        return rel
    if pathmod.isabs(rel):
        return rel
    parts = [p for p in rel.replace('\\', '/').split('/') if p]
    if not parts:
        return rel
    return pathmod.join(*parts)


def resolve_versioned_dir(base_dir, archive_dir, versions_root,
                          pathmod=os.path):
    """Absolute artifact directory for a stored archive_dir, or None if unsafe.

    Normalises the stored separator, resolves against `base_dir`, then confines
    the result to `versions_root` so a tampered database row cannot make the app
    read or copy files from outside the versions tree. Returning None rather
    than raising keeps the public read path's "never break the page" contract.

    `pathmod` exists so the resolver can be exercised under genuine POSIX string
    semantics from a Windows host — the separator bug is otherwise untestable
    there, because Windows accepts forward and back slashes interchangeably at
    the syscall layer. Production always uses the default.
    """
    if not archive_dir:
        return None
    path = pathmod.abspath(
        pathmod.join(base_dir, from_repo_rel(archive_dir, pathmod=pathmod)))
    root = pathmod.abspath(versions_root)
    try:
        # commonpath raises on Windows when the paths are on different drives —
        # which is itself a containment failure, so treat it as one.
        if pathmod.commonpath([path, root]) != root:
            return None
    except ValueError:
        return None
    return path
