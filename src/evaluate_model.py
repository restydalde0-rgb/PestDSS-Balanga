"""
evaluate_model.py
-----------------
CRISP-DM Phase: Evaluation
Responsibility: Load saved models and the held-out test split, compute
all metrics, and write evaluation_results.json for the Flask dashboard.

This module does NOT retrain anything.

It reads and writes ONE directory, paths.models_out() -- models/ for an
ordinary evaluation of the deployed models, and the candidate's own directory
when a staged training run evaluates what it just produced. Both sides move
together deliberately: evaluating a candidate against the DEPLOYED test split,
or writing a candidate's metrics over the deployed evaluation_results.json,
would each report one model's numbers for another model.

Artifacts consumed (from that directory):
  pest_model.pkl
  severity_model.pkl
  test_split.pkl      (written by train_model.py)
  pest_categories.pkl (written by feature_engineering.py)
  feature_cols.pkl    (written by train_model.py)

Artifact produced (in that directory):
  evaluation_results.json

data/processed/features.csv, read by the cross-validation below, is a DATASET
and is never redirected -- there is one Rice table and every run reads it.
"""

import os
import json
import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import (
    accuracy_score, precision_score, recall_score,
    f1_score, confusion_matrix, classification_report,
)
from sklearn.model_selection import StratifiedKFold, cross_val_score
from sklearn.base import clone

_SRC_DIR      = os.path.dirname(__file__)
PROCESSED_DIR = os.path.join(_SRC_DIR, '..', 'data', 'processed')

# Runnable as a script from src/ and as an import from the repo root.
try:
    from src import paths as _paths
except ImportError:                                  # run as a script from src/
    import paths as _paths


def _models_out():
    """The model directory this evaluation reads from AND writes to.

    Resolved at every use site, never captured, so a candidate run's redirect
    cannot be defeated by import order (src/paths.models_out).
    """
    return _paths.models_out()


# ── Loaders ───────────────────────────────────────────────────────────────────

def _load_artifacts():
    """Load every artifact needed for evaluation from models/."""
    required = [
        'pest_model.pkl', 'severity_model.pkl',
        'test_split.pkl', 'pest_categories.pkl', 'feature_cols.pkl',
    ]
    models_dir = _models_out()
    for name in required:
        path = os.path.join(models_dir, name)
        if not os.path.exists(path):
            # Surfaced in the ML Management console, so it names in-system actions.
            raise FileNotFoundError(
                f"Rice model artifacts are unavailable ({name} is missing from "
                f"{models_dir}). Go to Admin -> ML Management and train the "
                "Rice model first."
            )

    return {
        'pest_model':      joblib.load(os.path.join(models_dir, 'pest_model.pkl')),
        'severity_model':  joblib.load(os.path.join(models_dir, 'severity_model.pkl')),
        'test_split':      joblib.load(os.path.join(models_dir, 'test_split.pkl')),
        'pest_categories': joblib.load(os.path.join(models_dir, 'pest_categories.pkl')),
        'feature_cols':    joblib.load(os.path.join(models_dir, 'feature_cols.pkl')),
    }


# ── Metric helpers ────────────────────────────────────────────────────────────

def _compute_metrics(model, X_test, y_test,
                     label: str, class_names: list) -> dict:
    """
    Run the model on X_test, print a classification report,
    and return a metrics dict suitable for JSON serialization.
    """
    y_pred = model.predict(X_test)

    acc  = accuracy_score(y_test, y_pred)
    prec = precision_score(y_test, y_pred, average='weighted', zero_division=0)
    rec  = recall_score(y_test, y_pred,    average='weighted', zero_division=0)
    f1   = f1_score(y_test, y_pred,        average='weighted', zero_division=0)
    # Explicit labels: one row and column per class, in class_names order, even
    # for a class absent from this test split -- so the per-class scores on
    # Dataset Management (app/class_scores.py) can never pair a row with the
    # wrong name.
    cm   = confusion_matrix(y_test, y_pred, labels=list(range(len(class_names))))

    print(f"\n{'='*52}")
    print(f"  {label}")
    print(f"{'='*52}")
    print(f"  Accuracy  : {acc:.4f}")
    print(f"  Precision : {prec:.4f}")
    print(f"  Recall    : {rec:.4f}")
    print(f"  F1 Score  : {f1:.4f}")
    print(f"\n  Confusion Matrix:\n{cm}\n")
    print(classification_report(
        y_test, y_pred, labels=list(range(len(class_names))),
        target_names=class_names, zero_division=0
    ))

    return {
        'accuracy':          round(acc,  4),
        'precision':         round(prec, 4),
        'recall':            round(rec,  4),
        'f1_score':          round(f1,   4),
        'confusion_matrix':  cm.tolist(),
        'class_names':       [str(c) for c in class_names],
    }


def _feature_importance(model, feature_cols: list) -> list:
    """Return feature importances sorted descending."""
    pairs = zip(feature_cols, model.feature_importances_)
    return [
        {'feature': f, 'importance': round(float(imp), 4)}
        for f, imp in sorted(pairs, key=lambda x: x[1], reverse=True)
    ]


def _run_cross_validation(feature_cols: list, pest_model, sev_model) -> dict:
    """
    5-fold StratifiedKFold cross-validation of the ACTUAL production estimators.

    Each fold re-fits a fresh ``clone()`` of the loaded model, so the CV reflects
    exactly what is deployed — a Decision Tree for the pest model and a Random
    Forest for the severity model — instead of a hardcoded architecture. Cloning
    copies the hyperparameters but not the fitted state, so nothing is leaked and
    the .pkl models are never retrained or replaced.

    It evaluates on the full features.csv (the pest CV excludes climate_coverage
    rows, mirroring training) for a more reliable estimate than a single held-out
    split.
    """
    features_path = os.path.join(PROCESSED_DIR, 'features.csv')
    if not os.path.exists(features_path):
        print("[CV] features.csv not found — skipping cross-validation")
        return {}

    df_cv  = pd.read_csv(features_path)

    # Pest CV mirrors training: climate-stress COVERAGE rows are excluded (they
    # exist for the weather→severity relationship, not pest classification). The
    # severity CV uses ALL rows, including coverage.
    if 'synthetic_reason' in df_cv.columns:
        df_pest = df_cv[df_cv['synthetic_reason'] != 'climate_coverage']
    else:
        df_pest = df_cv
    X_pest = df_pest[feature_cols]
    y_pest = df_pest['pest_label']
    X_cv   = df_cv[feature_cols]
    y_sev  = df_cv['severity']

    cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)

    pest_scores = cross_val_score(
        clone(pest_model), X_pest, y_pest, cv=cv, scoring='accuracy'
    )
    sev_scores = cross_val_score(
        clone(sev_model), X_cv, y_sev, cv=cv, scoring='accuracy'
    )

    print(f"\n[CV] Pest model   5-fold mean: {pest_scores.mean():.4f}  "
          f"std: {pest_scores.std():.4f}")
    print(f"[CV] Severity mdl 5-fold mean: {sev_scores.mean():.4f}  "
          f"std: {sev_scores.std():.4f}")

    def _cv_block(scores):
        return {
            'n_folds':       5,
            'strategy':      'StratifiedKFold (shuffle=True, random_state=42)',
            'fold_scores':   [round(float(s), 4) for s in scores],
            'mean_accuracy': round(float(scores.mean()), 4),
            'std':           round(float(scores.std()),  4),
            'ci_95_low':     round(float(scores.mean() - 1.96 * scores.std()), 4),
            'ci_95_high':    round(float(scores.mean() + 1.96 * scores.std()), 4),
        }

    return {
        'pest_model':     _cv_block(pest_scores),
        'severity_model': _cv_block(sev_scores),
    }


# ── Pipeline entry point ──────────────────────────────────────────────────────

def run_evaluation() -> dict:
    """
    Load saved models and test data, compute all metrics,
    write evaluation_results.json, and return the results dict.
    """
    artifacts = _load_artifacts()

    pest_model     = artifacts['pest_model']
    sev_model      = artifacts['severity_model']
    split          = artifacts['test_split']
    pest_categories = artifacts['pest_categories']
    feature_cols   = artifacts['feature_cols']

    X_pest, y_pest = split['X_pest'], split['y_pest']
    X_sev,  y_sev  = split['X_sev'],  split['y_sev']

    pest_metrics = _compute_metrics(
        pest_model, X_pest, y_pest,
        label='Pest Prediction Model',
        class_names=pest_categories,
    )
    sev_metrics = _compute_metrics(
        sev_model, X_sev, y_sev,
        label='Severity Prediction Model',
        class_names=['Low', 'Moderate', 'High'],
    )

    cv_results = _run_cross_validation(feature_cols, pest_model, sev_model)

    results = {
        'pest_model': {
            **pest_metrics,
            'feature_importance': _feature_importance(pest_model, feature_cols),
            'cross_validation':   cv_results.get('pest_model', {}),
        },
        'severity_model': {
            **sev_metrics,
            'feature_importance': _feature_importance(sev_model, feature_cols),
            'cross_validation':   cv_results.get('severity_model', {}),
        },
    }

    out_path = os.path.join(_models_out(), 'evaluation_results.json')
    with open(out_path, 'w') as f:
        json.dump(results, f, indent=2)
    print(f"\n[Evaluate] Results saved -> {out_path}")

    return results


if __name__ == '__main__':
    run_evaluation()
