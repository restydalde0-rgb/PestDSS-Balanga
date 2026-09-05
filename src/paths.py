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
