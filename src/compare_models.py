"""
compare_models.py
-----------------
CRISP-DM Phase: Evaluation  (fairness-experiment track)

THREE-WAY, symmetric comparison for Rice, on the IDENTICAL held-out test split AND
via 5-fold StratifiedKFold cross-validation:

  1. Decision Tree            — current PRODUCTION configuration
  2. Decision Tree (balanced) — production config + class_weight='balanced'
  3. Random Forest (balanced) — class_weight='balanced'

Adding model (2) makes the comparison fair: the Random Forest's class_weight
advantage is neutralised, so any remaining Decision Tree superiority is robust.

NON-DESTRUCTIVE
  * Loads existing artifacts only; no .pkl model is modified.
  * The only fitting here is on CV clones for the cross-validation estimate.
  * NOTHING is promoted. The production model is unchanged.

Artifact produced
  models/model_comparison.json   — full 3-model metrics for pest & severity.

Consumes (run run_pipeline.py, train_random_forest.py, train_dt_balanced.py first)
  models/pest_model.pkl, models/severity_model.pkl                       (DT production)
  models/pest_model_dt_balanced.pkl, models/severity_model_dt_balanced.pkl (DT balanced)
  models/pest_model_rf.pkl, models/severity_model_rf.pkl                 (RF balanced)
  models/test_split.pkl, models/feature_cols.pkl, models/pest_categories.pkl
  data/processed/features.csv
"""

import os
import sys
import json
import joblib
import pandas as pd

from sklearn.metrics import (
    accuracy_score, precision_score, recall_score, f1_score, confusion_matrix,
)
from sklearn.model_selection import StratifiedKFold, cross_val_score
from sklearn.tree import DecisionTreeClassifier
from sklearn.ensemble import RandomForestClassifier

sys.path.insert(0, os.path.dirname(__file__))
from train_random_forest import RF_KWARGS
from train_dt_balanced import DTB_PEST_KWARGS, DTB_SEV_KWARGS

_SRC_DIR      = os.path.dirname(__file__)
MODELS_DIR    = os.path.join(_SRC_DIR, '..', 'models')
PROCESSED_DIR = os.path.join(_SRC_DIR, '..', 'data', 'processed')

# Production Decision Tree hyperparameters (mirror train_model.py; no class_weight).
DT_PEST_KWARGS = dict(max_depth=6, min_samples_split=4, min_samples_leaf=2, random_state=42)
DT_SEV_KWARGS  = dict(max_depth=5, min_samples_split=4, min_samples_leaf=2, random_state=42)

# Human-readable labels, kept in display order.
LABELS = {
    'decision_tree':          'Decision Tree (production)',
    'decision_tree_balanced': 'Decision Tree (balanced)',
    'random_forest':          'Random Forest (balanced)',
}
ORDER = ['decision_tree', 'decision_tree_balanced', 'random_forest']


def _require(path):
    if not os.path.exists(path):
        raise FileNotFoundError(
            f"{os.path.basename(path)} not found.\n"
            "Run run_pipeline.py, src/train_random_forest.py, and "
            "src/train_dt_balanced.py first (or python run_rf_pipeline.py).")
    return path


def _heldout(model, X_test, y_test) -> dict:
    yp = model.predict(X_test)
    return {
        'accuracy':  round(float(accuracy_score(y_test, yp)), 4),
        'precision': round(float(precision_score(y_test, yp, average='weighted', zero_division=0)), 4),
        'recall':    round(float(recall_score(y_test, yp, average='weighted', zero_division=0)), 4),
        'f1_score':  round(float(f1_score(y_test, yp, average='weighted', zero_division=0)), 4),
        'confusion_matrix': confusion_matrix(y_test, yp).tolist(),
    }


def _cv_block(estimator, X, y) -> dict:
    cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
    scores = cross_val_score(estimator, X, y, cv=cv, scoring='accuracy')
    return {
        'n_folds':       5,
        'fold_scores':   [round(float(s), 4) for s in scores],
        'mean_accuracy': round(float(scores.mean()), 4),
        'std':           round(float(scores.std()), 4),
        'ci_95_low':     round(float(scores.mean() - 1.96 * scores.std()), 4),
        'ci_95_high':    round(float(scores.mean() + 1.96 * scores.std()), 4),
    }


def _importance(model, feature_cols) -> list:
    return [{'feature': f, 'importance': round(float(i), 4)}
            for f, i in sorted(zip(feature_cols, model.feature_importances_),
                               key=lambda x: x[1], reverse=True)]


def _verdict(cv_means: dict, cv_stds: dict) -> str:
    """3-way verdict. Compares the BEST Decision Tree (production or balanced) with
    the Random Forest on CV mean (primary), std as tie-break. Cross-validation is
    the reliable signal on a 54-row held-out split."""
    dt_best_key = max(('decision_tree', 'decision_tree_balanced'), key=lambda k: cv_means[k])
    dt_best = cv_means[dt_best_key]
    rf = cv_means['random_forest']
    bal_effect = cv_means['decision_tree_balanced'] - cv_means['decision_tree']

    if dt_best > rf + 0.01:
        head = (f"Decision Tree is better even under balancing "
                f"(best DT CV {dt_best:.3f} vs RF {rf:.3f}). Keep the Decision Tree.")
    elif rf > dt_best + 0.01:
        head = (f"Random Forest is better (CV {rf:.3f} vs best DT {dt_best:.3f}). "
                "Consider promotion after manual review.")
    else:
        # within noise -> prefer more stable, else keep production baseline
        if cv_stds['random_forest'] < min(cv_stds['decision_tree'], cv_stds['decision_tree_balanced']) - 0.005:
            head = ("Accuracy comparable; Random Forest slightly more stable. "
                    "Promotion optional — review first.")
        else:
            head = ("Accuracy comparable; no clear winner. Keep the Decision Tree baseline.")

    eff = ("no meaningful change" if abs(bal_effect) < 0.01
           else (f"improved CV by {bal_effect:+.3f}" if bal_effect > 0
                 else f"reduced CV by {bal_effect:+.3f}"))
    return f"{head}  (class_weight='balanced' on the Decision Tree: {eff}.)"


def _compare_target(name, models, X_test, y_test, X_full, y_full, feature_cols) -> dict:
    """models: ordered dict key -> (fitted_model, cv_estimator)."""
    out, cv_means, cv_stds = {}, {}, {}
    for key in ORDER:
        model, cv_est = models[key]
        held = _heldout(model, X_test, y_test)
        cv = _cv_block(cv_est, X_full, y_full)
        cv_means[key], cv_stds[key] = cv['mean_accuracy'], cv['std']
        out[key] = {**held, 'cross_validation': cv,
                    'feature_importance': _importance(model, feature_cols)}

    verdict = _verdict(cv_means, cv_stds)
    out['recommendation'] = verdict

    # console table
    print(f"\n{'='*78}\n  {name.upper()} MODEL - 3-way comparison\n{'='*78}")
    print(f"  {'metric':<20}" + "".join(f"{LABELS[k]:>22}" for k in ORDER))
    for m in ('accuracy', 'precision', 'recall', 'f1_score'):
        print(f"  {m:<20}" + "".join(f"{out[k][m]:>22}" for k in ORDER))
    print(f"  {'CV mean accuracy':<20}" + "".join(f"{out[k]['cross_validation']['mean_accuracy']:>22}" for k in ORDER))
    print(f"  {'CV std':<20}" + "".join(f"{out[k]['cross_validation']['std']:>22}" for k in ORDER))
    print(f"  -> {verdict}")
    return out


def run_comparison() -> dict:
    # production DT
    dt_pest = joblib.load(_require(os.path.join(MODELS_DIR, 'pest_model.pkl')))
    dt_sev  = joblib.load(_require(os.path.join(MODELS_DIR, 'severity_model.pkl')))
    # balanced DT
    dtb_pest = joblib.load(_require(os.path.join(MODELS_DIR, 'pest_model_dt_balanced.pkl')))
    dtb_sev  = joblib.load(_require(os.path.join(MODELS_DIR, 'severity_model_dt_balanced.pkl')))
    # balanced RF
    rf_pest = joblib.load(_require(os.path.join(MODELS_DIR, 'pest_model_rf.pkl')))
    rf_sev  = joblib.load(_require(os.path.join(MODELS_DIR, 'severity_model_rf.pkl')))

    split   = joblib.load(_require(os.path.join(MODELS_DIR, 'test_split.pkl')))
    feature_cols    = joblib.load(_require(os.path.join(MODELS_DIR, 'feature_cols.pkl')))
    pest_categories = joblib.load(_require(os.path.join(MODELS_DIR, 'pest_categories.pkl')))
    df = pd.read_csv(_require(os.path.join(PROCESSED_DIR, 'features.csv')))

    pest_models = {
        'decision_tree':          (dt_pest,  DecisionTreeClassifier(**DT_PEST_KWARGS)),
        'decision_tree_balanced': (dtb_pest, DecisionTreeClassifier(**DTB_PEST_KWARGS)),
        'random_forest':          (rf_pest,  RandomForestClassifier(**RF_KWARGS)),
    }
    sev_models = {
        'decision_tree':          (dt_sev,  DecisionTreeClassifier(**DT_SEV_KWARGS)),
        'decision_tree_balanced': (dtb_sev, DecisionTreeClassifier(**DTB_SEV_KWARGS)),
        'random_forest':          (rf_sev,  RandomForestClassifier(**RF_KWARGS)),
    }

    pest = _compare_target('pest', pest_models, split['X_pest'], split['y_pest'],
                           df[feature_cols], df['pest_label'], feature_cols)
    sev  = _compare_target('severity', sev_models, split['X_sev'], split['y_sev'],
                           df[feature_cols], df['severity'], feature_cols)

    results = {
        'crop': 'Rice',
        'models_compared': LABELS,
        'note': ('3-way fairness comparison. Decision Tree (production) is the deployed '
                 'model. A balanced Decision Tree and a balanced Random Forest are '
                 'evaluation-only candidates. No model was promoted; the production '
                 'pipeline is unchanged.'),
        'pest_classes': pest_categories,
        'severity_classes': ['Low', 'Moderate', 'High'],
        'pest_model': pest,
        'severity_model': sev,
    }

    out = os.path.join(MODELS_DIR, 'model_comparison.json')
    with open(out, 'w') as f:
        json.dump(results, f, indent=2)
    print(f"\n[Compare] Saved -> {out}")
    print("[Compare] No promotion performed. Decision Tree remains in production.")
    return results


if __name__ == '__main__':
    run_comparison()
