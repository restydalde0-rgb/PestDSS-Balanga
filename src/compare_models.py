"""
compare_models.py
-----------------
CRISP-DM Phase: Evaluation  (fairness-experiment track)

THREE-WAY, symmetric comparison for Rice, on the IDENTICAL held-out test split AND
via 5-fold StratifiedKFold cross-validation:

  1. Decision Tree            — documented DT configuration
  2. Decision Tree (balanced) — same config + class_weight='balanced'
  3. Random Forest (balanced) — class_weight='balanced'

Adding model (2) makes the comparison fair: the Random Forest's class_weight
advantage is neutralised, so any remaining Decision Tree superiority is robust.

WHICH ONE IS DEPLOYED DEPENDS ON THE TARGET
  pest     -> Decision Tree   (models/pest_model.pkl)
  severity -> Random Forest   (models/severity_model.pkl, promoted July 2026 —
              see RICE_RF_PROMOTION_REPORT.md)
Column 1 is therefore NOT "the production model" in general, and this module no
longer labels it that way. The deployed algorithm per target is written to the
report as data (`deployed`), and the DT column's origin is recorded in
`dt_candidate_provenance`.

NON-DESTRUCTIVE
  * No .pkl model is modified, and nothing is promoted.
  * Fitting happens in exactly two places, both evaluation-only and neither
    persisted: the CV clones, and — for a target with no deployed Decision Tree
    — the DT baseline for column 1, fitted on the same 80/20 split.

Artifact produced
  models/model_comparison.json   — full 3-model metrics for pest & severity.

Consumes (run run_pipeline.py, train_random_forest.py, train_dt_balanced.py first)
  models/pest_model.pkl (DT), models/severity_model.pkl (RF since Jul 2026)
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
from sklearn.model_selection import (StratifiedKFold, cross_val_score,
                                     train_test_split)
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
#
# Deliberately target-NEUTRAL. These used to read "Decision Tree (production)",
# which is true for pest and false for severity — the severity model is a Random
# Forest. A label that is only half true is worse than none, because it reads as
# provenance. Which algorithm is deployed for which target is now stated as data,
# per target, in the report's ``deployed`` key.
LABELS = {
    'decision_tree':          'Decision Tree',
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


def _verdict(cv_means: dict, cv_stds: dict, deployed_key: str = 'decision_tree') -> str:
    """3-way verdict. Compares the BEST Decision Tree (production or balanced) with
    the Random Forest on CV mean (primary), std as tie-break. Cross-validation is
    the reliable signal on a 54-row held-out split."""
    deployed_name = LABELS.get(deployed_key, deployed_key)
    dt_best_key = max(('decision_tree', 'decision_tree_balanced'), key=lambda k: cv_means[k])
    dt_best = cv_means[dt_best_key]
    rf = cv_means['random_forest']
    bal_effect = cv_means['decision_tree_balanced'] - cv_means['decision_tree']

    # "Keep X" must name what is ACTUALLY DEPLOYED for this target, not assume the
    # Decision Tree. Severity has been a Random Forest since July 2026, and the
    # generic wording used to recommend keeping a Decision Tree that is not in use.
    if dt_best > rf + 0.01:
        head = (f"Decision Tree is better even under balancing "
                f"(best DT CV {dt_best:.3f} vs RF {rf:.3f}). "
                + ("Keep the Decision Tree." if deployed_key == 'decision_tree'
                   else f"The deployed model here is the {deployed_name} — "
                        "review the choice separately."))
    elif rf > dt_best + 0.01:
        head = (f"Random Forest is better (CV {rf:.3f} vs best DT {dt_best:.3f}). "
                + ("Keep the Random Forest." if deployed_key == 'random_forest'
                   else "Consider promotion after manual review."))
    else:
        # Within noise -> prefer the more stable, else keep whatever is deployed.
        if cv_stds['random_forest'] < min(cv_stds['decision_tree'], cv_stds['decision_tree_balanced']) - 0.005:
            head = ("Accuracy comparable; Random Forest slightly more stable. "
                    + ("Keep the Random Forest." if deployed_key == 'random_forest'
                       else "Promotion optional — review first."))
        else:
            head = (f"Accuracy comparable; no clear winner on CV. "
                    f"Keep the deployed model ({deployed_name}).")

    eff = ("no meaningful change" if abs(bal_effect) < 0.01
           else (f"improved CV by {bal_effect:+.3f}" if bal_effect > 0
                 else f"reduced CV by {bal_effect:+.3f}"))
    return f"{head}  (class_weight='balanced' on the Decision Tree: {eff}.)"


def _compare_target(name, models, X_test, y_test, X_full, y_full, feature_cols,
                    deployed_key='decision_tree') -> dict:
    """models: ordered dict key -> (fitted_model, cv_estimator)."""
    out, cv_means, cv_stds = {}, {}, {}
    for key in ORDER:
        model, cv_est = models[key]
        held = _heldout(model, X_test, y_test)
        cv = _cv_block(cv_est, X_full, y_full)
        cv_means[key], cv_stds[key] = cv['mean_accuracy'], cv['std']
        out[key] = {**held, 'cross_validation': cv,
                    'feature_importance': _importance(model, feature_cols)}

    verdict = _verdict(cv_means, cv_stds, deployed_key)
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


def _decision_tree_candidate(artifact, target, kwargs, df, feature_cols):
    """Return ``(fitted_decision_tree, provenance)`` for the DT column.

    The deployed artifact is used WHEN IT IS ACTUALLY A DECISION TREE. That was
    once true for both targets, but the Rice severity model was promoted to a
    Random Forest in July 2026 (RICE_RF_PROMOTION_REPORT.md) while this function's
    predecessor still loaded ``severity_model.pkl`` into the slot labelled
    "Decision Tree (production)". The severity comparison therefore printed the
    Random Forest's held-out scores twice, under two different names, and its
    verdict recommended "keep the Decision Tree" for a model that is a forest.
    The CV column was unaffected (it always clones a fresh estimator), which made
    the defect quiet rather than obvious.

    So the slot is resolved by TYPE, not by filename. When the deployed model is
    not a tree, the documented DT baseline is fitted here on the same 80/20 split
    the production trainer uses — identical call, identical seed, identical
    stratification — so the three columns stay symmetric. That fit is recorded in
    the report (``source``/``is_production``) rather than being passed off as a
    deployed artifact.
    """
    if isinstance(artifact, DecisionTreeClassifier):
        return artifact, {'source': 'deployed artifact', 'is_production': True}

    X = df[feature_cols]
    y = df[target]
    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=0.2, random_state=42, stratify=y)
    model = DecisionTreeClassifier(**kwargs).fit(X_train, y_train)
    return model, {
        'source': 'fitted for this comparison (no Decision Tree is deployed for '
                  'this target)',
        'is_production': False,
        'deployed_instead': type(artifact).__name__,
        'fit': {'n_train': len(X_train), 'n_test': len(X_test),
                'params': kwargs, 'split': 'test_size=0.2, random_state=42, '
                                            'stratify=y (same as train_model.py)'},
    }


def run_comparison() -> dict:
    # Deployed production models. pest_model.pkl is a Decision Tree;
    # severity_model.pkl has been a Random Forest since the July 2026 promotion,
    # which _decision_tree_candidate() detects and handles.
    prod_pest = joblib.load(_require(os.path.join(MODELS_DIR, 'pest_model.pkl')))
    prod_sev  = joblib.load(_require(os.path.join(MODELS_DIR, 'severity_model.pkl')))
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

    dt_pest, prov_pest = _decision_tree_candidate(
        prod_pest, 'pest_label', DT_PEST_KWARGS, df, feature_cols)
    dt_sev, prov_sev = _decision_tree_candidate(
        prod_sev, 'severity', DT_SEV_KWARGS, df, feature_cols)

    # Which algorithm is actually deployed per target — so the report never has to
    # infer "production" from a column heading again.
    deployed = {
        'pest':     ('decision_tree' if prov_pest['is_production']
                     else 'random_forest'),
        'severity': ('decision_tree' if prov_sev['is_production']
                     else 'random_forest'),
    }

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
                           df[feature_cols], df['pest_label'], feature_cols,
                           deployed_key=deployed['pest'])
    sev  = _compare_target('severity', sev_models, split['X_sev'], split['y_sev'],
                           df[feature_cols], df['severity'], feature_cols,
                           deployed_key=deployed['severity'])

    results = {
        'crop': 'Rice',
        'models_compared': LABELS,
        'deployed': deployed,
        'dt_candidate_provenance': {'pest': prov_pest, 'severity': prov_sev},
        'note': ('3-way fairness comparison on the identical held-out split and '
                 '5-fold CV. The deployed algorithm DIFFERS BY TARGET: pest is the '
                 'Decision Tree, severity is the Random Forest (promoted July 2026). '
                 'Read the "deployed" key rather than inferring production status '
                 'from a column heading. Where no Decision Tree is deployed for a '
                 'target, the documented DT baseline is fitted for this comparison '
                 'on the same split so the three columns stay symmetric; '
                 '"dt_candidate_provenance" records which columns those were. No '
                 'model was promoted or modified by this run.'),
        'pest_classes': pest_categories,
        'severity_classes': ['Low', 'Moderate', 'High'],
        'pest_model': pest,
        'severity_model': sev,
    }

    out = os.path.join(MODELS_DIR, 'model_comparison.json')
    with open(out, 'w') as f:
        json.dump(results, f, indent=2)
    print(f"\n[Compare] Saved -> {out}")
    for tgt, prov in (('pest', prov_pest), ('severity', prov_sev)):
        if not prov['is_production']:
            print(f"[Compare] NOTE: {tgt} has no deployed Decision Tree "
                  f"({prov['deployed_instead']} is deployed); its DT column was "
                  f"fitted for this comparison on the same split.")
    print(f"[Compare] Deployed per target: {deployed}")
    print("[Compare] No promotion performed; no model file was modified.")
    return results


if __name__ == '__main__':
    run_comparison()
