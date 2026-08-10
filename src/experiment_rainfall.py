"""
experiment_rainfall.py
----------------------
DECISION-GATE experiment (non-destructive): does adding `rainfall` as a feature
help or hurt the RICE models?

Compares, for both the Decision Tree (production config) and the Random Forest
(future-proofing config), the BASELINE 9-feature set against the candidate
10-feature set that adds real NASA POWER `rainfall`:

    BASE     = [Month, temp, tempmax, tempmin, humidity,
                temp_range, humidity_risk, season, growth_stage_enc]
    +RAINFALL = BASE + [rainfall]

For each (model, target, feature-set) it reports held-out Accuracy / Precision /
Recall / F1 on the IDENTICAL 80/20 stratified split (random_state=42) and 5-fold
StratifiedKFold CV mean ± std. Reading and reporting only — writes no model and
modifies nothing in the production pipeline. Output:

    models/rainfall_experiment.json

Run:  python src/experiment_rainfall.py
"""

import os
import sys
import json

import pandas as pd
from sklearn.tree import DecisionTreeClassifier
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import train_test_split, StratifiedKFold, cross_val_score
from sklearn.metrics import (
    accuracy_score, precision_score, recall_score, f1_score,
)

sys.path.insert(0, os.path.dirname(__file__))
from train_random_forest import RF_KWARGS

_SRC_DIR      = os.path.dirname(__file__)
PROCESSED_DIR = os.path.join(_SRC_DIR, '..', 'data', 'processed')
MODELS_DIR    = os.path.join(_SRC_DIR, '..', 'models')

BASE_COLS = [
    'Month', 'temp', 'tempmax', 'tempmin', 'humidity',
    'temp_range', 'humidity_risk', 'season', 'growth_stage_enc',
]
RAIN_COLS = BASE_COLS + ['rainfall']

# Production DT hyperparameters (mirror train_model.py).
DT_KWARGS = {
    'pest_label': dict(max_depth=6, min_samples_split=4, min_samples_leaf=2, random_state=42),
    'severity':   dict(max_depth=5, min_samples_split=4, min_samples_leaf=2, random_state=42),
}


def _heldout(estimator, X, y):
    """Fit on the identical 80/20 stratified split and score on the held-out 20%."""
    X_tr, X_te, y_tr, y_te = train_test_split(
        X, y, test_size=0.2, random_state=42, stratify=y
    )
    estimator.fit(X_tr, y_tr)
    yp = estimator.predict(X_te)
    return {
        'accuracy':  round(float(accuracy_score(y_te, yp)), 4),
        'precision': round(float(precision_score(y_te, yp, average='weighted', zero_division=0)), 4),
        'recall':    round(float(recall_score(y_te, yp, average='weighted', zero_division=0)), 4),
        'f1_score':  round(float(f1_score(y_te, yp, average='weighted', zero_division=0)), 4),
        'n_train':   int(len(X_tr)),
        'n_test':    int(len(X_te)),
    }


def _cv(estimator, X, y):
    cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
    scores = cross_val_score(estimator, X, y, cv=cv, scoring='accuracy')
    return {
        'fold_scores':   [round(float(s), 4) for s in scores],
        'mean_accuracy': round(float(scores.mean()), 4),
        'std':           round(float(scores.std()), 4),
    }


def _make(model_kind, target):
    if model_kind == 'decision_tree':
        return DecisionTreeClassifier(**DT_KWARGS[target])
    return RandomForestClassifier(**RF_KWARGS)


def _delta(after, before):
    return {k: round(after[k] - before[k], 4)
            for k in ('accuracy', 'precision', 'recall', 'f1_score')}


def run_experiment() -> dict:
    df = pd.read_csv(os.path.join(PROCESSED_DIR, 'features.csv'))
    assert 'rainfall' in df.columns, "rainfall missing from features.csv"

    results = {
        'crop': 'Rice',
        'note': ('Non-destructive decision-gate experiment. Compares the 9-feature '
                 'baseline against baseline + rainfall (10 features) for the Rice '
                 'Decision Tree (production config) and Random Forest. Identical '
                 '80/20 stratified split (random_state=42) and 5-fold StratifiedKFold '
                 'CV. No model artifact written; production pipeline untouched.'),
        'base_features': BASE_COLS,
        'rainfall_features': RAIN_COLS,
        'models': {},
    }

    for model_kind in ('decision_tree', 'random_forest'):
        results['models'][model_kind] = {}
        for target in ('pest_label', 'severity'):
            y = df[target]
            X_base = df[BASE_COLS]
            X_rain = df[RAIN_COLS]

            before = {
                **_heldout(_make(model_kind, target), X_base, y),
                'cross_validation': _cv(_make(model_kind, target), X_base, y),
            }
            after = {
                **_heldout(_make(model_kind, target), X_rain, y),
                'cross_validation': _cv(_make(model_kind, target), X_rain, y),
            }
            # rainfall importance (fit on full data, just for transparency)
            est = _make(model_kind, target)
            est.fit(X_rain, y)
            rain_imp = round(float(est.feature_importances_[RAIN_COLS.index('rainfall')]), 4)

            cv_delta = round(after['cross_validation']['mean_accuracy']
                             - before['cross_validation']['mean_accuracy'], 4)

            results['models'][model_kind][target] = {
                'without_rainfall': before,
                'with_rainfall':    after,
                'heldout_delta':    _delta(after, before),
                'cv_mean_delta':    cv_delta,
                'rainfall_importance': rain_imp,
            }

    out = os.path.join(MODELS_DIR, 'rainfall_experiment.json')
    with open(out, 'w') as f:
        json.dump(results, f, indent=2)

    # ── console report ────────────────────────────────────────────────────────
    target_names = {'pest_label': 'PEST', 'severity': 'SEVERITY'}
    model_names  = {'decision_tree': 'Decision Tree', 'random_forest': 'Random Forest'}
    for model_kind in ('decision_tree', 'random_forest'):
        for target in ('pest_label', 'severity'):
            r = results['models'][model_kind][target]
            b, a = r['without_rainfall'], r['with_rainfall']
            print(f"\n{'='*70}\n  {model_names[model_kind]} — {target_names[target]}\n{'='*70}")
            print(f"  {'metric':<14}{'no rainfall':>14}{'+ rainfall':>14}{'delta':>10}")
            for m in ('accuracy', 'precision', 'recall', 'f1_score'):
                print(f"  {m:<14}{b[m]:>14}{a[m]:>14}{r['heldout_delta'][m]:>+10}")
            print(f"  {'CV mean':<14}{b['cross_validation']['mean_accuracy']:>14}"
                  f"{a['cross_validation']['mean_accuracy']:>14}{r['cv_mean_delta']:>+10}")
            print(f"  {'CV std':<14}{b['cross_validation']['std']:>14}"
                  f"{a['cross_validation']['std']:>14}")
            print(f"  rainfall feature importance (+rainfall model): {r['rainfall_importance']}")

    print(f"\n[Experiment] Saved -> {out}")
    return results


if __name__ == '__main__':
    run_experiment()
