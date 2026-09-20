"""
train_model.py
--------------
CRISP-DM Phase: Modeling
Responsibility: Read the prepared feature set, train the two Rice classifiers,
and persist all artifacts needed by evaluate_model.py and predict.py.

Algorithm choice is per sub-model and set by evaluation (see
models/model_comparison.json + RICE_RF_PROMOTION_REPORT.md):
  * pest model      — Decision Tree  (best 5-fold CV: DT 0.575 vs every RF variant)
  * severity model  — Random Forest  (best CV 0.655 vs DT 0.644, better held-out)
The Decision Tree trainer is retained for the pest model AND for future
comparison — do not delete it.

What is saved (into paths.models_out(), which is models/ unless the caller
redirects it -- see the note on _models_out below):
  pest_model.pkl      — classifier: predicts pest type
  severity_model.pkl  — classifier: predicts outbreak severity
  feature_cols.pkl    — ordered list of input feature names
  test_split.pkl      — held-out test rows for evaluate_model.py

This module has NO knowledge of preprocessing or feature engineering.
It reads features.csv and nothing else.
"""

import os
import sys
import joblib
import pandas as pd
from sklearn.tree import DecisionTreeClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import train_test_split

_SRC_DIR      = os.path.dirname(__file__)
PROCESSED_DIR = os.path.join(_SRC_DIR, '..', 'data', 'processed')

# Runnable as a script from src/ and as an import from the repo root.
try:
    from src import paths as _paths
except ImportError:                                  # run as a script from src/
    import paths as _paths


def _models_out():
    """Where this run writes its artifacts.

    Called at every use site rather than captured into a module constant: a
    training run staged as a CANDIDATE writes into its own version directory
    and must not touch the deployed models/ at all (src/paths.models_out).
    Freezing the value here would make the redirect depend on import order.
    """
    return _paths.models_out()

# Same self-locating import style as predict.py, so this module works whether it
# is run as a script, imported by run_pipeline.py, or dispatched by
# scripts/run_admin_task.py.
sys.path.insert(0, _SRC_DIR)
import feature_engineering as fe                                     # noqa: E402

# Production algorithm per Rice sub-model — set by evaluation, not by preference.
# Pest stays a Decision Tree (its 5-fold CV beats every Random Forest variant and
# it is fully auditable); severity is a Random Forest (higher CV + held-out, and
# comparable/lower variance). Kept as named constants so the choice is explicit
# and greppable; _fit_decision_tree remains available for both models.
PEST_ALGORITHM     = 'decision_tree'
SEVERITY_ALGORITHM = 'random_forest'

# Random Forest hyperparameters for the promoted RICE SEVERITY model. This is the
# SINGLE SOURCE OF TRUTH — train_random_forest.py imports it as RF_KWARGS so the
# evaluation candidate and the promoted production model can never drift apart.
# Values match the balanced RF that won the severity comparison (CV 0.655).
RICE_RF_KWARGS = dict(
    n_estimators=300,
    max_depth=None,
    min_samples_split=4,
    min_samples_leaf=2,
    max_features='sqrt',
    class_weight='balanced',
    random_state=42,
    n_jobs=-1,
)

# Exact columns fed to every model — order matters for joblib reloads.
# `rainfall` (real NASA POWER monthly total) is a first-class feature, matching
# the crop Random Forest feature order in train_crop_rf.CROP_FEATURE_COLS.
FEATURE_COLS = [
    'Month',
    'temp',
    'tempmax',
    'tempmin',
    'humidity',
    'rainfall',
    'temp_range',
    'humidity_risk',
    'season',
    'growth_stage_enc',
]


# ── Loaders ───────────────────────────────────────────────────────────────────

def load_features() -> pd.DataFrame:
    path = os.path.join(PROCESSED_DIR, 'features.csv')
    if not os.path.exists(path):
        # Surfaced in the ML Management console, so it names in-system actions.
        raise FileNotFoundError(
            f"The prepared Rice dataset is unavailable ({path} is missing). "
            "Import it from Admin -> Dataset Management, or restore its last "
            "snapshot there. Importing re-derives every engineered column "
            "automatically, so no separate preparation step is needed."
        )
    return pd.read_csv(path)


# ── Model trainers ────────────────────────────────────────────────────────────

def _fit_decision_tree(X_train, y_train, max_depth: int) -> DecisionTreeClassifier:
    """
    Fit a single Decision Tree.  max_depth is the only hyperparameter
    that differs between the pest and severity models.
    """
    model = DecisionTreeClassifier(
        max_depth=max_depth,
        min_samples_split=4,
        min_samples_leaf=2,
        random_state=42,
    )
    model.fit(X_train, y_train)
    return model


def _fit_random_forest(X_train, y_train) -> RandomForestClassifier:
    """
    Fit a Random Forest using the shared RICE_RF_KWARGS. Used for the severity
    model, which the evaluation showed is more accurate and no less robust than a
    single tree; the pest model deliberately stays a Decision Tree.
    """
    model = RandomForestClassifier(**RICE_RF_KWARGS)
    model.fit(X_train, y_train)
    return model


def train_pest_model(df: pd.DataFrame):
    """
    Train the pest-type classifier.
    Target column: pest_label (integer, encoded by feature_engineering.py)

    Climate-stress COVERAGE rows are EXCLUDED here: they exist to teach the
    weather→SEVERITY relationship over a wider environmental envelope, and their
    deliberately-widened within-month weather variance would dilute the
    documented pest↔season signal the pest classifier relies on. The pest model
    therefore trains on the realistic seasonal observation rows + real anchors;
    the severity model (below) uses ALL rows including coverage.
    """
    if 'synthetic_reason' in df.columns:
        df = df[df['synthetic_reason'] != 'climate_coverage'].copy()
    X = df[FEATURE_COLS]
    y = df['pest_label']

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=42, stratify=y
    )

    model = _fit_decision_tree(X_train, y_train, max_depth=6)
    joblib.dump(model, os.path.join(_models_out(), 'pest_model.pkl'))
    print(f"[Train] pest_model saved  "
          f"(train={len(X_train)}, test={len(X_test)})")
    return model, X_test, y_test


def train_severity_model(df: pd.DataFrame):
    """
    Train the severity classifier — a Random Forest (SEVERITY_ALGORITHM), promoted
    after evaluation over the Decision Tree baseline. The 80/20 split, seed and
    stratification are IDENTICAL to the pest model and to train_random_forest.py,
    so the comparison stayed fair.
    Target column: severity (0=Low, 1=Moderate, 2=High)
    """
    X = df[FEATURE_COLS]
    y = df['severity']

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=42, stratify=y
    )

    model = _fit_random_forest(X_train, y_train)
    joblib.dump(model, os.path.join(_models_out(), 'severity_model.pkl'))
    print(f"[Train] severity_model saved  (Random Forest; "
          f"train={len(X_train)}, test={len(X_test)})")
    return model, X_test, y_test


# ── Pipeline entry point ──────────────────────────────────────────────────────

def run_training() -> None:
    """
    Train both models and write all artifacts to paths.models_out().
    Returns nothing — downstream steps (evaluate_model.py) load from disk.
    """
    os.makedirs(_models_out(), exist_ok=True)

    df = load_features()
    print(f"\n[Train] Dataset: {len(df)} records  |  Features: {FEATURE_COLS}")

    # ── Label artifacts belong to the MODEL, not to the dataset ──────────────
    # predict.py maps the classifier's predicted class id back to a pest name
    # through pest_categories.pkl, so those two must be produced together or the
    # deployed model starts reporting the wrong pest. Dataset preparation is
    # therefore forbidden from writing them (it derives pest_label purely, via
    # feature_engineering.derive_pest_labels) and training writes them here,
    # from the very frame the models below are fitted on, using the same
    # deterministic rule.
    df, pest_map, pest_categories = fe.derive_pest_labels(df)
    fe.save_label_artifacts(pest_map, pest_categories)
    print(f"[Train] pest label artifacts saved for this model: {pest_map}")

    _, severity_audit = fe.derive_severity(df)
    fe.save_severity_audit(severity_audit)

    # Persist the feature column order so predict.py always uses the same order
    joblib.dump(FEATURE_COLS, os.path.join(_models_out(), 'feature_cols.pkl'))

    pest_model,  X_pest_test,  y_pest_test  = train_pest_model(df)
    sev_model,   X_sev_test,   y_sev_test   = train_severity_model(df)

    # Save the held-out test split so evaluate_model.py can run independently
    joblib.dump(
        {
            'X_pest': X_pest_test, 'y_pest': y_pest_test,
            'X_sev':  X_sev_test,  'y_sev':  y_sev_test,
        },
        os.path.join(_models_out(), 'test_split.pkl')
    )
    print("[Train] test_split.pkl saved for evaluate_model.py")


if __name__ == '__main__':
    run_training()
    print("\n[Train] Done. Run evaluate_model.py next.")
