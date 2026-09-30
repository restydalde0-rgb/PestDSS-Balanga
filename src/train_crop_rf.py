"""
train_crop_rf.py
----------------
CRISP-DM Phases: Modeling + Evaluation  (multi-crop ML track)

Train crop-specific Random Forest models for MANGO and EGGPLANT from the
transparent, climate-rule-bootstrapped datasets produced by build_crop_datasets.py,
then evaluate them (held-out split + 5-fold cross-validation) and write a report.

Models trained (2026-06-19d expansion — both crops now multi-class pest + severity)
  * Mango    — pest RF (Anthracnose / Fruit Fly / Mealybugs / Powdery Mildew /
               Sooty Mold) + severity RF.
  * Eggplant — pest RF (Fruit Borer / Aphids / Bacterial Wilt / Phomopsis Blight /
               Cercospora Leaf Spot) + severity RF. The genuine multi-class pest
               classifier replaced the old severity-only / single-"Fruit Borer"
               design; a degenerate single-class fallback path is retained only for
               robustness (it never fires on the current 5-class table).

Honesty / class imbalance
  * class_weight='balanced' (cost-sensitive) — the natural class distribution is
    PRESERVED; no oversampling.
  * These RFs largely DISTILL the project's validated expert rules over REAL
    Balanga weather (plus real outbreak anchors). High accuracy therefore reflects
    fidelity to the documented rules, NOT independent field validation — and the
    models can be re-fit on more real records later with no code change. This is
    stated in the report so it is defensible at the thesis defence.

Per-crop independence
  Mango and Eggplant are separate model tracks. run('mango') and run('eggplant')
  train one crop each, from that crop's dataset, writing only that crop's
  artifacts. run(None) trains both and additionally writes the legacy shared
  artifacts, which is what run_rf_pipeline.py still expects.

Artifacts written, per crop, into paths.models_out() -- models/ for a CLI run,
the candidate's own directory for a staged in-app training run
  <crop>_pest_rf.pkl, <crop>_severity_rf.pkl
  <crop>_pest_categories.pkl
  <crop>_feature_cols.pkl     — own copy of the feature-order contract
  <crop>_model_report.json    — own metrics report

Legacy shared artifacts, written only by a combined run(None)
  crop_feature_cols.pkl
  crop_models_report.json
  Neither is split retroactively: the combined report is a historical evaluation
  record belonging to the legacy 'crops' track, and rewriting its bytes to look
  per-crop would falsify it.
"""

import os
import sys
import json
import joblib
import numpy as np
import pandas as pd

from sklearn.ensemble import RandomForestClassifier
from sklearn.calibration import CalibratedClassifierCV
from sklearn.model_selection import train_test_split, StratifiedKFold, cross_val_score
from sklearn.metrics import (
    accuracy_score, precision_score, recall_score, f1_score, confusion_matrix,
    log_loss,
)

sys.path.insert(0, os.path.dirname(__file__))
from train_random_forest import RF_KWARGS

# Probability-calibration method. 'sigmoid' (Platt) is robust on the few-hundred-row
# crop tables (isotonic needs far more data). Calibration is a learned, data-driven
# monotonic remap of the RF's probabilities — NOT a rule; argmax classes are
# essentially unchanged, but confidence numbers become trustworthy (lower log-loss
# / Brier). The production model IS the calibrated estimator.
CALIBRATION_METHOD = 'sigmoid'


def _make_estimator():
    """Production estimator: a Random Forest wrapped in probability calibration."""
    return CalibratedClassifierCV(
        RandomForestClassifier(**RF_KWARGS), method=CALIBRATION_METHOD, cv=5)


def _multiclass_brier(y_true, proba, classes) -> float:
    """Standard multiclass Brier score: mean over samples of Σ_k (p_k − y_k)²
    against the one-hot truth. Lower is better; a proper scoring rule for
    probability quality (complements log-loss)."""
    cls_idx = {c: i for i, c in enumerate(classes)}
    Y = np.zeros_like(proba, dtype=float)
    for i, y in enumerate(y_true):
        Y[i, cls_idx[y]] = 1.0
    return float(np.mean(np.sum((proba - Y) ** 2, axis=1)))

_SRC_DIR      = os.path.dirname(__file__)
PROCESSED_DIR = os.path.join(_SRC_DIR, '..', 'data', 'processed')

CROP_FEATURE_COLS = ['Month', 'temp', 'tempmax', 'tempmin', 'humidity', 'rainfall',
                     'temp_range', 'humidity_risk', 'season', 'growth_stage_enc']

SEV_NAMES = ['Low', 'Moderate', 'High']


def _heldout(model, X_te, y_te, class_names=None) -> dict:
    """Held-out scores. With ``class_names`` the confusion matrix has one row
    and column per class in that order (app/class_scores.py reads it)."""
    yp = model.predict(X_te)
    labels = list(range(len(class_names))) if class_names else None
    out = {
        'accuracy':  round(float(accuracy_score(y_te, yp)), 4),
        'precision': round(float(precision_score(y_te, yp, average='weighted', zero_division=0)), 4),
        'recall':    round(float(recall_score(y_te, yp, average='weighted', zero_division=0)), 4),
        'f1_score':  round(float(f1_score(y_te, yp, average='weighted', zero_division=0)), 4),
        'confusion_matrix': confusion_matrix(y_te, yp, labels=labels).tolist(),
    }
    if class_names:
        out['class_names'] = [str(c) for c in class_names]
    return out


def _cv(X, y) -> dict:
    """5-fold CV accuracy of the PRODUCTION (calibrated) estimator, so the reported
    CV reflects what is actually served."""
    n_splits = min(5, int(pd.Series(y).value_counts().min()))
    if n_splits < 2:
        return {'available': False, 'reason': 'a class has too few samples for CV'}
    cv = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=42)
    scores = cross_val_score(_make_estimator(), X, y, cv=cv, scoring='accuracy')
    return {
        'available':     True,
        'n_folds':       n_splits,
        'fold_scores':   [round(float(s), 4) for s in scores],
        'mean_accuracy': round(float(scores.mean()), 4),
        'std':           round(float(scores.std()), 4),
    }


def _importance(model, cols) -> list:
    """Feature importances. Handles both a raw RF and a CalibratedClassifierCV
    (whose importances are averaged over the fitted base estimators of each
    calibration fold — the calibration layer adds no features of its own)."""
    if hasattr(model, 'feature_importances_'):
        imp = np.asarray(model.feature_importances_, dtype=float)
    elif hasattr(model, 'calibrated_classifiers_'):
        per = [np.asarray(cc.estimator.feature_importances_, dtype=float)
               for cc in model.calibrated_classifiers_ if hasattr(cc, 'estimator')]
        imp = np.mean(per, axis=0) if per else np.zeros(len(cols))
    else:
        imp = np.zeros(len(cols))
    return [{'feature': f, 'importance': round(float(i), 4)}
            for f, i in sorted(zip(cols, imp), key=lambda x: x[1], reverse=True)]


def _train_target(df, target, label_desc, class_names=None):
    X = df[CROP_FEATURE_COLS]
    y = df[target]
    X_tr, X_te, y_tr, y_te = train_test_split(
        X, y, test_size=0.2, random_state=42, stratify=y)

    # Raw RF first — to measure calibration quality BEFORE calibrating.
    raw = RandomForestClassifier(**RF_KWARGS).fit(X_tr, y_tr)
    raw_proba = raw.predict_proba(X_te)
    ll_before    = round(float(log_loss(y_te, raw_proba, labels=raw.classes_)), 4)
    brier_before = round(_multiclass_brier(y_te, raw_proba, raw.classes_), 4)

    # Production model: calibrated RF (learned probability remap; argmax ≈ unchanged).
    model = _make_estimator().fit(X_tr, y_tr)
    cal_proba = model.predict_proba(X_te)
    ll_after    = round(float(log_loss(y_te, cal_proba, labels=model.classes_)), 4)
    brier_after = round(_multiclass_brier(y_te, cal_proba, model.classes_), 4)

    held = _heldout(model, X_te, y_te, class_names)
    cv = _cv(X, y)
    calib = {'method': CALIBRATION_METHOD,
             'log_loss_before': ll_before, 'log_loss_after': ll_after,
             'brier_before': brier_before, 'brier_after': brier_after}
    print(f"  [{label_desc}] held-out acc={held['accuracy']}  f1={held['f1_score']}  "
          f"CV={cv.get('mean_accuracy')}+/-{cv.get('std')} (n_folds={cv.get('n_folds')})  "
          f"| calib log-loss {ll_before}->{ll_after}, Brier {brier_before}->{brier_after}")
    return model, {'n_train': len(X_tr), 'n_test': len(X_te),
                   **held, 'cross_validation': cv, 'calibration': calib,
                   'feature_importance': _importance(model, CROP_FEATURE_COLS)}


# Artifact filenames live in src/paths.py: the Flask app and src/predict_crops.py
# need the same names, and src/ cannot import app/. The module-level aliases
# below keep this file's call sites readable and are the SAME objects, not
# copies, so the two can never drift.
try:
    from src import paths as _paths
except ImportError:                                  # run as a script from src/
    import paths as _paths

CROP_TABLE_FILE = {c: _paths.CROP_TABLE_FILE[c] for c in _paths.RF_CROPS}
FEATURE_COLS_FILE = _paths.CROP_FEATURE_COLS_FILE
REPORT_FILE = _paths.CROP_REPORT_FILE
LEGACY_FEATURE_COLS_FILE = _paths.LEGACY_CROP_FEATURE_COLS_FILE
LEGACY_REPORT_FILE = _paths.LEGACY_CROP_REPORT_FILE
CROPS = _paths.RF_CROPS


def _models_out():
    """Where this run writes its artifacts.

    models/ from the command line. A training run staged as a CANDIDATE
    redirects it to that candidate's own directory (src/paths.models_out), so
    the deployed Mango or Eggplant forests are untouched until an administrator
    approves the candidate. Resolved at every use site, never captured.
    """
    return _paths.models_out()

REPORT_NOTE = ('Mango/Eggplant Random Forests bootstrap the validated expert rules '
               'over REAL NASA POWER weather (2014-2024), anchored by real outbreak '
               'records. class_weight=balanced preserves natural imbalance. Accuracy '
               'reflects fidelity to the documented rules, not independent field '
               'validation; models can be re-fit on more real records later.')


def _load_table(crop):
    path = os.path.join(PROCESSED_DIR, CROP_TABLE_FILE[crop])
    if not os.path.exists(path):
        raise FileNotFoundError(
            f"{os.path.basename(path)} not found. Import it from "
            f"Admin -> Dataset Management, or run src/build_crop_datasets.py.")
    return pd.read_csv(path)


def _write_report(crop, section):
    """Write one crop's metrics report.

    Shape is deliberately the same as the combined file's -- the shared note, the
    feature contract, and the crop's own section under its own crop key -- so a
    reader that falls back to the legacy combined report needs no second code
    path, only a different filename.
    """
    payload = {'note': REPORT_NOTE, 'feature_cols': CROP_FEATURE_COLS,
               crop: section}
    out = os.path.join(_models_out(), REPORT_FILE[crop])
    with open(out, 'w') as f:
        json.dump(payload, f, indent=2)
    return out


def _train_mango(mango) -> dict:
    """Train Mango's pest + severity forests and write its artifacts.

    The "[Mango] training" marker is what the ML console keys its step timeline
    on (static/js/admin_ml.js TASK_STEPS) -- do not reword it.
    """
    print("\n[Mango] training pest + severity Random Forests")
    pest_cats = sorted(mango['Pest'].unique())
    pest_map = {p: i for i, p in enumerate(pest_cats)}
    mango = mango.copy()
    mango['pest_label'] = mango['Pest'].map(pest_map)
    joblib.dump(pest_cats, os.path.join(_models_out(), 'mango_pest_categories.pkl'))

    m_pest_model, m_pest_rep = _train_target(mango, 'pest_label', 'Mango pest', pest_cats)
    m_sev_model, m_sev_rep = _train_target(mango, 'severity', 'Mango severity', SEV_NAMES)
    joblib.dump(m_pest_model, os.path.join(_models_out(), 'mango_pest_rf.pkl'))
    joblib.dump(m_sev_model, os.path.join(_models_out(), 'mango_severity_rf.pkl'))
    return {
        'n_rows': len(mango), 'n_real_anchors': int(mango['is_real'].sum()),
        'pest_classes': pest_cats,
        'pest_class_counts': mango['Pest'].value_counts().to_dict(),
        'severity_classes': SEV_NAMES,
        'pest_model': m_pest_rep, 'severity_model': m_sev_rep,
    }


def _train_eggplant(egg) -> dict:
    """Train Eggplant's forests and write its artifacts.

    Eggplant is MULTI-CLASS (Fruit Borer + Aphids + Bacterial Wilt + Phomopsis
    Blight + Cercospora Leaf Spot -- see NEW_CLASS_AGRONOMY.md), so a genuine
    pest Random Forest is trained exactly like Mango's. The degenerate
    single-class fallback below is retained only for robustness; it never fires
    on the current 5-class table.

    The "[Eggplant]" marker is a console step marker -- do not reword it.
    """
    egg_cats = sorted(egg['Pest'].unique())
    if len(egg_cats) > 1:
        print("\n[Eggplant] training pest + severity Random Forests")
        egg_pest_map = {p: i for i, p in enumerate(egg_cats)}
        egg = egg.copy()
        egg['pest_label'] = egg['Pest'].map(egg_pest_map)
        joblib.dump(egg_cats,
                    os.path.join(_models_out(), 'eggplant_pest_categories.pkl'))
        e_pest_model, e_pest_rep = _train_target(egg, 'pest_label', 'Eggplant pest', egg_cats)
        joblib.dump(e_pest_model, os.path.join(_models_out(), 'eggplant_pest_rf.pkl'))
        e_sev_model, e_sev_rep = _train_target(egg, 'severity', 'Eggplant severity', SEV_NAMES)
        joblib.dump(e_sev_model, os.path.join(_models_out(), 'eggplant_severity_rf.pkl'))
        return {
            'n_rows': len(egg), 'n_real_anchors': int(egg['is_real'].sum()),
            'pest_classes': egg_cats,
            'pest_class_counts': egg['Pest'].value_counts().to_dict(),
            'severity_classes': SEV_NAMES,
            'pest_model': e_pest_rep, 'severity_model': e_sev_rep,
        }

    print("\n[Eggplant] single pest class detected — training severity RF only")
    e_sev_model, e_sev_rep = _train_target(egg, 'severity', 'Eggplant severity', SEV_NAMES)
    joblib.dump(e_sev_model, os.path.join(_models_out(), 'eggplant_severity_rf.pkl'))
    return {
        'n_rows': len(egg), 'n_real_anchors': int(egg['is_real'].sum()),
        'pest': f'{egg_cats[0]} (single-class; no pest classifier built)',
        'severity_classes': SEV_NAMES, 'severity_model': e_sev_rep,
    }


_TRAINER = {'mango': _train_mango, 'eggplant': _train_eggplant}


def run(crop=None) -> dict:
    """Train ONE crop's Random Forests, or both when `crop` is None.

    Mango and Eggplant are independent model tracks: their own datasets, their
    own training actions, their own model versions. The in-app path always names
    a crop.

    `crop=None` (train both) is retained deliberately rather than removed:
    run_rf_pipeline.py does `from train_crop_rf import run` and calls it with no
    arguments, so a required parameter would break that standalone pipeline. A
    combined run additionally writes the legacy shared artifacts
    (crop_feature_cols.pkl, crop_models_report.json), so the command-line
    pipeline keeps producing exactly what its docstring documents.
    """
    if crop is not None and crop not in _TRAINER:
        raise ValueError('unknown crop %r (known: %s)'
                         % (crop, ', '.join(sorted(_TRAINER))))
    crops = CROPS if crop is None else (crop,)

    tables = {c: _load_table(c) for c in crops}
    os.makedirs(_models_out(), exist_ok=True)

    report = {'note': REPORT_NOTE, 'feature_cols': CROP_FEATURE_COLS}
    for c in crops:
        # Each crop owns a copy of the feature-order contract, so its archive
        # restores without depending on the other crop's training run.
        joblib.dump(CROP_FEATURE_COLS,
                    os.path.join(_models_out(), FEATURE_COLS_FILE[c]))
        report[c] = _TRAINER[c](tables[c])
        written = _write_report(c, report[c])
        print("[CropRF] Saved models + %s" % os.path.basename(written))

    if crop is None:
        joblib.dump(CROP_FEATURE_COLS,
                    os.path.join(_models_out(), LEGACY_FEATURE_COLS_FILE))
        out = os.path.join(_models_out(), LEGACY_REPORT_FILE)
        with open(out, 'w') as f:
            json.dump(report, f, indent=2)
        print("\n[CropRF] Saved models + %s" % os.path.basename(out))

    print("[CropRF] These Random Forests are the PRODUCTION path for Mango/Eggplant "
          "(predict_crops.py), with rule_based.py as the automatic fallback.")
    return report


if __name__ == '__main__':
    run()
