"""
train_random_forest.py
----------------------
CRISP-DM Phase: Modeling  (future-proofing track)

Train Random Forest classifiers for RICE *alongside* the existing Decision Tree
baseline — WITHOUT replacing the production Decision Tree models.

Why this exists
---------------
The Decision Tree is kept as the transparent, defensible baseline. Random Forest
is an ensemble of trees that usually generalises better and is more robust on the
small, imbalanced pest dataset. Training both lets us compare them honestly
(see compare_models.py) and promote the Random Forest only after evaluation and
manual approval — never automatically.

Fair-comparison guarantees
--------------------------
  * Same feature set         — imports FEATURE_COLS from train_model.py.
  * Same 80/20 split         — identical train_test_split call (same test_size,
                               random_state=42, stratify=target) as train_model.py,
                               so the Random Forest is evaluated on the IDENTICAL
                               held-out rows the Decision Tree was.
  * Class imbalance kept     — uses class_weight='balanced' (cost-sensitive
                               learning) instead of resampling, so the natural
                               pest distribution is preserved (BPH 50 … Tungro 25).

Artifacts written (NEW — Decision Tree artifacts are never touched)
  models/pest_model_rf.pkl
  models/severity_model_rf.pkl
  models/rf_params.json        — hyperparameters, for transparency / the thesis

The production inference path (predict.py) keeps using the Decision Tree until a
Random Forest comparison artifacts are not auto-promoted; current deployment
and promotion history are documented in CURRENT_PROJECT_MANIFEST.md and
RICE_RF_PROMOTION_REPORT.md.
"""

import os
import sys
import json
import joblib

from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import train_test_split

sys.path.insert(0, os.path.dirname(__file__))
from train_model import FEATURE_COLS, load_features, RICE_RF_KWARGS

# MODELS_DIR used to come from train_model, which no longer has one: a training
# run's output directory is now resolved per call, because the in-app path
# redirects it to a candidate directory awaiting approval
# (src/paths.models_out).
#
# This script is NOT on that path. It is an offline comparison experiment, never
# dispatched by scripts/run_admin_task.py, and its artifacts (pest_model_rf.pkl, severity_model_rf.pkl, rf_params.json)
# are evaluation records that belong beside the deployed models. So it keeps a
# fixed models/ directory -- the same one it always wrote to -- taken straight
# from the path registry.
try:
    from src import paths as _paths
except ImportError:                                  # run as a script from src/
    import paths as _paths

MODELS_DIR = _paths.MODELS_DIR

# ── Random Forest hyperparameters ─────────────────────────────────────────────
# Imported from train_model.RICE_RF_KWARGS (the single source of truth) so the RF
# evaluated here is BYTE-FOR-BYTE the RF now promoted for the production severity
# model — the comparison candidate and the deployed model can never drift apart.
# Documented settings (regularised, appropriate for the small/imbalanced table):
#   * 300 trees, max_depth=None (min_samples_leaf=2 regularises), max_features='sqrt'
#   * class_weight='balanced' (cost-sensitive), random_state=42 (reproducible)
RF_KWARGS = RICE_RF_KWARGS


def _train_one(df, target: str):
    """Train one Random Forest on the SAME split train_model.py uses for `target`."""
    X = df[FEATURE_COLS]
    y = df[target]
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=42, stratify=y
    )
    model = RandomForestClassifier(**RF_KWARGS)
    model.fit(X_train, y_train)
    return model, len(X_train), len(X_test)


def run_training() -> None:
    """Train both Random Forests and write the *_rf.pkl artifacts."""
    os.makedirs(MODELS_DIR, exist_ok=True)

    df = load_features()
    print(f"\n[RF Train] Dataset: {len(df)} records  |  Features: {FEATURE_COLS}")
    print(f"[RF Train] Hyperparameters: {RF_KWARGS}")

    pest_rf, n_tr, n_te = _train_one(df, 'pest_label')
    joblib.dump(pest_rf, os.path.join(MODELS_DIR, 'pest_model_rf.pkl'))
    print(f"[RF Train] pest_model_rf saved      (train={n_tr}, test={n_te})")

    sev_rf, n_tr, n_te = _train_one(df, 'severity')
    joblib.dump(sev_rf, os.path.join(MODELS_DIR, 'severity_model_rf.pkl'))
    print(f"[RF Train] severity_model_rf saved  (train={n_tr}, test={n_te})")

    with open(os.path.join(MODELS_DIR, 'rf_params.json'), 'w') as f:
        json.dump(RF_KWARGS, f, indent=2)
    print("[RF Train] rf_params.json saved (transparency)")
    print("[RF Train] Decision Tree production models were NOT modified.")


if __name__ == '__main__':
    run_training()
    print("\n[RF Train] Done. Run compare_models.py to evaluate DT vs RF.")
