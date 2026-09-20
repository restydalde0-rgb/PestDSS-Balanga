"""
train_dt_balanced.py
--------------------
CRISP-DM Phase: Modeling  (fairness-experiment track)

Train a SECOND Decision Tree for Rice that is identical to the production Decision
Tree EXCEPT for class_weight='balanced'. This isolates the effect of class
balancing so the production Decision Tree, a balanced Decision Tree, and the
balanced Random Forest can be compared symmetrically (see compare_models.py).

EVALUATION ONLY — this is NOT the production model and is NEVER loaded by
predict.py. It exists purely for the thesis fairness comparison.

Fair-comparison guarantees (identical to train_model.py / train_random_forest.py)
  * Same feature set      — FEATURE_COLS imported from train_model.py.
  * Same 80/20 split      — identical train_test_split (test_size=0.2,
                            random_state=42, stratify=target), so all models are
                            evaluated on the SAME held-out rows.
  * Same per-target depth — pest max_depth=6, severity max_depth=5 (production).
  * ONLY difference vs production — class_weight='balanced'.

Artifacts written (NEW candidates — production artifacts untouched)
  models/pest_model_dt_balanced.pkl
  models/severity_model_dt_balanced.pkl
"""

import os
import sys
import joblib

from sklearn.tree import DecisionTreeClassifier
from sklearn.model_selection import train_test_split

sys.path.insert(0, os.path.dirname(__file__))
from train_model import FEATURE_COLS, load_features

# MODELS_DIR used to come from train_model, which no longer has one: a training
# run's output directory is now resolved per call, because the in-app path
# redirects it to a candidate directory awaiting approval
# (src/paths.models_out).
#
# This script is NOT on that path. It is an offline comparison experiment, never
# dispatched by scripts/run_admin_task.py, and its artifacts (pest_model_dt_balanced.pkl, severity_model_dt_balanced.pkl)
# are evaluation records that belong beside the deployed models. So it keeps a
# fixed models/ directory -- the same one it always wrote to -- taken straight
# from the path registry.
try:
    from src import paths as _paths
except ImportError:                                  # run as a script from src/
    import paths as _paths

MODELS_DIR = _paths.MODELS_DIR

# Production Decision Tree hyperparameters + class_weight='balanced' (the only change).
DTB_PEST_KWARGS = dict(max_depth=6, min_samples_split=4, min_samples_leaf=2,
                       class_weight='balanced', random_state=42)
DTB_SEV_KWARGS  = dict(max_depth=5, min_samples_split=4, min_samples_leaf=2,
                       class_weight='balanced', random_state=42)


def _train_one(df, target, kwargs):
    X = df[FEATURE_COLS]
    y = df[target]
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=42, stratify=y)
    model = DecisionTreeClassifier(**kwargs)
    model.fit(X_train, y_train)
    return model, len(X_train), len(X_test)


def run_training() -> None:
    os.makedirs(MODELS_DIR, exist_ok=True)
    df = load_features()
    print(f"\n[DT-balanced] Dataset: {len(df)} records  |  Features: {FEATURE_COLS}")
    print(f"[DT-balanced] Pest kwargs:     {DTB_PEST_KWARGS}")
    print(f"[DT-balanced] Severity kwargs: {DTB_SEV_KWARGS}")

    pest_model, n_tr, n_te = _train_one(df, 'pest_label', DTB_PEST_KWARGS)
    joblib.dump(pest_model, os.path.join(MODELS_DIR, 'pest_model_dt_balanced.pkl'))
    print(f"[DT-balanced] pest_model_dt_balanced saved      (train={n_tr}, test={n_te})")

    sev_model, n_tr, n_te = _train_one(df, 'severity', DTB_SEV_KWARGS)
    joblib.dump(sev_model, os.path.join(MODELS_DIR, 'severity_model_dt_balanced.pkl'))
    print(f"[DT-balanced] severity_model_dt_balanced saved  (train={n_tr}, test={n_te})")
    print("[DT-balanced] Production Decision Tree models were NOT modified.")


if __name__ == '__main__':
    run_training()
    print("\n[DT-balanced] Done. Run compare_models.py for the 3-way comparison.")
