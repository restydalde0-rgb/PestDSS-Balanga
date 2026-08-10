"""
experiment_pest_augmentation.py
-------------------------------
Decision-gate comparison (NON-DESTRUCTIVE): does the rainfall-anomaly-aware
synthetic augmentation (build_pest_dataset.py) make `rainfall` a genuinely
informative Rice feature WITHOUT hurting overall model quality?

For each pest dataset (BASELINE current vs CANDIDATE new) it runs the real
preprocessing + the same feature transforms in-memory (it does NOT call the
disk-writing feature_engineering functions, so production artifacts are never
overwritten), trains the production-config Decision Trees on the identical 80/20
stratified split, and reports:

  * Accuracy / Precision / Recall / F1 (held-out) for pest & severity
  * 5-fold StratifiedKFold CV (mean ± std)
  * rainfall feature importance
  * I(rainfall ; pest | Month) — the conditional signal that was 0 before

Output: models/pest_augmentation_comparison.json  (+ console table)
Run:    python src/experiment_pest_augmentation.py
"""

import os
import sys
import json
import numpy as np
import pandas as pd

from sklearn.tree import DecisionTreeClassifier
from sklearn.model_selection import train_test_split, StratifiedKFold, cross_val_score
from sklearn.metrics import (
    accuracy_score, precision_score, recall_score, f1_score,
)
from sklearn.feature_selection import mutual_info_classif

sys.path.insert(0, os.path.dirname(__file__))
from data_preprocessing import (
    load_pest_data, preprocess_pest, load_weather_data, aggregate_weather, merge_datasets,
)
from feature_engineering import (
    classify_humidity, classify_season, encode_growth_stage_value,
)
from train_model import FEATURE_COLS

_SRC_DIR      = os.path.dirname(__file__)
RAW_DIR       = os.path.join(_SRC_DIR, '..', 'data', 'raw')
MODELS_DIR    = os.path.join(_SRC_DIR, '..', 'models')

DT_KWARGS = {
    'pest_label': dict(max_depth=6, min_samples_split=4, min_samples_leaf=2, random_state=42),
    'severity':   dict(max_depth=5, min_samples_split=4, min_samples_leaf=2, random_state=42),
}


def _build_features(pest_path: str) -> pd.DataFrame:
    """Replicate the production transforms in-memory (no .pkl writes)."""
    pest = preprocess_pest(load_pest_data(pest_path))
    weather = aggregate_weather(load_weather_data())
    df = merge_datasets(pest, weather)
    df['temp_range']       = df['tempmax'] - df['tempmin']
    df['humidity_risk']    = df['humidity'].apply(classify_humidity)
    df['season']           = df['Month'].apply(classify_season)
    df['growth_stage_enc'] = df['Growth_Stage'].apply(encode_growth_stage_value)
    # severity target — identical quantile rule as feature_engineering.add_severity
    q33, q66 = df['Area_Affected'].quantile(0.33), df['Area_Affected'].quantile(0.66)
    df['severity'] = df['Area_Affected'].apply(lambda a: 0 if a <= q33 else (1 if a <= q66 else 2))
    # pest label — alphabetical, as feature_engineering.encode_pest_label
    cats = sorted(df['Pest'].unique())
    df['pest_label'] = df['Pest'].map({p: i for i, p in enumerate(cats)})
    return df


def _heldout(kwargs, X, y):
    Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.2, random_state=42, stratify=y)
    mdl = DecisionTreeClassifier(**kwargs).fit(Xtr, ytr)
    yp = mdl.predict(Xte)
    imp = dict(zip(FEATURE_COLS, mdl.feature_importances_))
    return {
        'accuracy':  round(float(accuracy_score(yte, yp)), 4),
        'precision': round(float(precision_score(yte, yp, average='weighted', zero_division=0)), 4),
        'recall':    round(float(recall_score(yte, yp, average='weighted', zero_division=0)), 4),
        'f1_score':  round(float(f1_score(yte, yp, average='weighted', zero_division=0)), 4),
        'rainfall_importance': round(float(imp['rainfall']), 4),
    }


def _cv(kwargs, X, y):
    cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
    s = cross_val_score(DecisionTreeClassifier(**kwargs), X, y, cv=cv, scoring='accuracy')
    return {'mean_accuracy': round(float(s.mean()), 4), 'std': round(float(s.std()), 4)}


def _cond_mi_rainfall_pest_given_month(df: pd.DataFrame) -> float:
    """Average within-month I(rainfall ; pest) — the signal that was 0 in baseline."""
    mis = []
    for _, sub in df.groupby('Month'):
        if sub['pest_label'].nunique() > 1 and sub['rainfall'].nunique() > 1:
            mi = mutual_info_classif(sub[['rainfall']], sub['pest_label'],
                                     discrete_features=[False], random_state=42)[0]
            mis.append(mi)
    return round(float(np.mean(mis)) if mis else 0.0, 4)


def _evaluate(pest_path: str) -> dict:
    df = _build_features(pest_path)
    X = df[FEATURE_COLS]
    res = {}
    for tgt in ('pest_label', 'severity'):
        res[tgt] = {**_heldout(DT_KWARGS[tgt], X, df[tgt]),
                    'cross_validation': _cv(DT_KWARGS[tgt], X, df[tgt])}
    res['cond_mi_rainfall_pest_given_month'] = _cond_mi_rainfall_pest_given_month(df)
    return res


def run() -> dict:
    files = {
        'baseline':  os.path.join(RAW_DIR, 'pest_data.csv'),
        'candidate': os.path.join(RAW_DIR, 'pest_data_candidate.csv'),
    }
    results = {'note': ('Baseline = current pest_data.csv; candidate = rainfall-anomaly '
                        'augmentation (build_pest_dataset.py). Identical 80/20 split + '
                        '5-fold CV, production DT config. In-memory only; no production '
                        'artifact written.'),
               'datasets': {}}
    for name, path in files.items():
        if os.path.exists(path):
            results['datasets'][name] = _evaluate(path)

    out = os.path.join(MODELS_DIR, 'pest_augmentation_comparison.json')
    with open(out, 'w') as f:
        json.dump(results, f, indent=2)

    # ── console report ────────────────────────────────────────────────────────
    b, c = results['datasets'].get('baseline'), results['datasets'].get('candidate')
    for tgt, label in (('pest_label', 'PEST'), ('severity', 'SEVERITY')):
        print(f"\n{'='*72}\n  {label} — baseline vs candidate (rainfall-anomaly augmentation)\n{'='*72}")
        print(f"  {'metric':<22}{'baseline':>14}{'candidate':>14}{'delta':>12}")
        for m in ('accuracy', 'precision', 'recall', 'f1_score', 'rainfall_importance'):
            print(f"  {m:<22}{b[tgt][m]:>14}{c[tgt][m]:>14}{c[tgt][m]-b[tgt][m]:>+12.4f}")
        bc, cc = b[tgt]['cross_validation'], c[tgt]['cross_validation']
        print(f"  {'CV mean':<22}{bc['mean_accuracy']:>14}{cc['mean_accuracy']:>14}"
              f"{cc['mean_accuracy']-bc['mean_accuracy']:>+12.4f}")
        print(f"  {'CV std':<22}{bc['std']:>14}{cc['std']:>14}")
    print(f"\n  I(rainfall;pest|Month):  baseline={b['cond_mi_rainfall_pest_given_month']}"
          f"  candidate={c['cond_mi_rainfall_pest_given_month']}")
    print(f"\n[Experiment] Saved -> {out}")
    return results


if __name__ == '__main__':
    run()
