"""
predict_crops.py
----------------
CRISP-DM Phase: Deployment / Inference  (multi-crop ML track)

PRODUCTION inference for MANGO and EGGPLANT using the trained Random Forest
models (see train_crop_rf.py), with an automatic, transparent FALLBACK to the
validated rule-based expert system (rule_based.py) whenever a model cannot be
loaded or a prediction fails.

Why a fallback
--------------
The Random Forests bootstrap the project's validated expert rules over REAL NASA
POWER weather (2014–2024) anchored by real outbreak records. If the .pkl
artifacts are missing/corrupt or a prediction raises, the system degrades
gracefully to the exact rule logic it was distilled from — the app never breaks
and never silently returns nothing. Every result is tagged with `model_backend`
('rf' or 'rule_fallback') and `method` so the runtime path is always auditable.

Return contract
---------------
Both predictors return the SAME dict shape as rule_based.predict_mango /
predict_eggplant, so templates, DB logging and the JSON API are unchanged. The
rich agronomic advice / explainability text is reused from rule_based.py — the
Random Forest decides the pest + severity, and the curated guidance for that
pest/severity is attached (ML decision + documented expert guidance).

Artifacts consumed (written by train_crop_rf.py)
  models/<crop>_pest_rf.pkl, models/<crop>_severity_rf.pkl
  models/<crop>_pest_categories.pkl
  models/<crop>_feature_cols.pkl -- each crop's own feature contract; until a
      crop is retrained on its own, the legacy shared crop_feature_cols.pkl
      serves in its place (see _resolve_artifact).
"""

import os
import sys
import joblib
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))

from feature_engineering import classify_humidity, classify_season
from ood_check import check_inputs

try:
    from src import paths as _paths
except ImportError:                                  # imported with src/ on sys.path
    import paths as _paths
from rule_based import (
    RISK_COLORS,
    predict_mango as _rule_mango,
    predict_eggplant as _rule_eggplant,
    _MANGO_PEST_ADVICE, _MANGO_SEASONAL_CONTEXT, _build_mango_explanation, _mango_season,
    _EGGPLANT_PEST_ADVICE, _EGGPLANT_SEASONAL_CONTEXT, _build_eggplant_explanation, _eggplant_season,
)

_SRC_DIR   = os.path.dirname(__file__)
MODELS_DIR = os.path.join(_SRC_DIR, '..', 'models')

SEVERITY_LABELS = {0: 'Low', 1: 'Moderate', 2: 'High'}

# Feature order used at training time (train_crop_rf.CROP_FEATURE_COLS). Kept here
# as the contract; the real list is also loaded from crop_feature_cols.pkl and
# validated against this at load time so a drift cannot pass silently.
CROP_FEATURE_COLS = ['Month', 'temp', 'tempmax', 'tempmin', 'humidity', 'rainfall',
                     'temp_range', 'humidity_risk', 'season', 'growth_stage_enc']

# Crop-specific growth-stage ordinal encodings (must match build_crop_datasets.py).
MANGO_STAGES    = {'Vegetative': 0, 'Flowering': 1, 'Fruiting': 2, 'Harvesting': 3}
EGGPLANT_STAGES = {'Transplanting': 0, 'Vegetative': 1, 'Flowering': 2,
                   'Fruiting': 3, 'Harvesting': 4}

# Lazy model cache so the .pkl files are read once per process, not per request.
_CACHE = {}


def _load(name):
    """Load and cache a model artifact; raises if missing/corrupt (caught upstream)."""
    if name not in _CACHE:
        path = os.path.join(MODELS_DIR, name)
        if not os.path.exists(path):
            raise FileNotFoundError(
                f"Crop model artifacts are unavailable ('{name}' is missing). "
                "Go to Admin -> ML Management and train the Mango & Eggplant "
                "models.")
        _CACHE[name] = joblib.load(path)
    return _CACHE[name]


def _resolve_artifact(name):
    """The file that actually serves `name` right now.

    The crop's own artifact when it exists; otherwise its legacy shared
    equivalent (src/paths.LEGACY_ARTIFACT_OF) -- the state of every deployment
    between splitting Mango and Eggplant and each crop's first independent
    training, when mango_feature_cols.pkl does not exist yet but the shared
    crop_feature_cols.pkl does. app.model_removal.missing_required applies the
    SAME rule, so "is this crop deployed?" and "can it be loaded?" always agree.

    Returns `name` itself when neither exists, so the resulting error names the
    file the crop is actually supposed to have.
    """
    if os.path.exists(os.path.join(MODELS_DIR, name)):
        return name
    legacy = _paths.LEGACY_ARTIFACT_OF.get(name)
    if legacy and os.path.exists(os.path.join(MODELS_DIR, legacy)):
        return legacy
    return name


def _feature_cols(crop):
    """Return `crop`'s training feature order, validated against the in-code
    contract. Each crop has its own copy since the Mango/Eggplant split."""
    name = _resolve_artifact(_paths.CROP_FEATURE_COLS_FILE[crop])
    cols = _load(name)
    if list(cols) != CROP_FEATURE_COLS:
        raise ValueError(
            f"{name} {list(cols)} != expected {CROP_FEATURE_COLS}")
    return list(cols)


def _build_crop_row(month, temp, tempmax, tempmin, humidity, rainfall,
                    growth_stage, stage_map, crop) -> pd.DataFrame:
    """Build the single inference row using the SAME transforms as training."""
    row = {
        'Month':            int(month),
        'temp':             float(temp),
        'tempmax':          float(tempmax),
        'tempmin':          float(tempmin),
        'humidity':         float(humidity),
        'rainfall':         float(rainfall),
        'temp_range':       round(float(tempmax) - float(tempmin), 1),
        'humidity_risk':    classify_humidity(float(humidity)),
        'season':           classify_season(int(month)),
        'growth_stage_enc': stage_map.get(growth_stage, 0),
    }
    return pd.DataFrame([row])[_feature_cols(crop)]


# ── Mango — Random Forest (pest + severity), rule-based fallback ──────────────

def predict_mango_ml(month: int, temp: float, tempmax: float, tempmin: float,
                     humidity: float, rainfall: float, growth_stage: str) -> dict:
    """Mango pest + severity from the trained Random Forests.

    Falls back to rule_based.predict_mango on any load/predict failure.
    """
    try:
        pest_model = _load('mango_pest_rf.pkl')
        sev_model  = _load('mango_severity_rf.pkl')
        pest_cats  = list(_load('mango_pest_categories.pkl'))

        X = _build_crop_row(month, temp, tempmax, tempmin, humidity, rainfall,
                            growth_stage, MANGO_STAGES, 'mango')

        pest_idx        = int(pest_model.predict(X)[0])
        pest_proba      = pest_model.predict_proba(X)[0]
        predicted_pest  = pest_cats[pest_idx]
        pest_confidence = round(float(max(pest_proba)) * 100, 1)
        top_pests = [
            {'pest': p, 'probability': round(float(prob) * 100, 1)}
            for p, prob in sorted(zip(pest_cats, pest_proba),
                                  key=lambda x: x[1], reverse=True)
        ]

        sev_idx             = int(sev_model.predict(X)[0])
        sev_proba           = sev_model.predict_proba(X)[0]
        severity            = SEVERITY_LABELS[sev_idx]
        severity_confidence = round(float(max(sev_proba)) * 100, 1)

        advice      = _MANGO_PEST_ADVICE.get(predicted_pest, {}).get(severity, '')
        seasonal    = _MANGO_SEASONAL_CONTEXT.get(predicted_pest, '')
        explanation = _build_mango_explanation(
            month, temp, humidity, growth_stage, predicted_pest, severity)

        ood = check_inputs('Mango', {'Month': month, 'temp': temp, 'tempmax': tempmax,
                                     'tempmin': tempmin, 'humidity': humidity, 'rainfall': rainfall})

        return {
            'predicted_pest':      predicted_pest,
            'pest_confidence':     pest_confidence,
            'top_pests':           top_pests,
            'severity':            severity,
            'severity_confidence': severity_confidence,
            'risk_color':          RISK_COLORS[severity],
            'advice':              advice,
            'explanation':         explanation,
            'seasonal_context':    seasonal,
            'method':              'Machine Learning (Random Forest)',
            'model_backend':       'rf',
            'is_ml':               True,
            'ood_warning':         ood['ood_warning'],
            'ood_message':         ood['message'],
            'ood_features':        ood['out_of_range'],
            'input_summary': {
                'month':        month,
                'temp':         temp,
                'tempmax':      tempmax,
                'tempmin':      tempmin,
                'humidity':     humidity,
                'rainfall':     rainfall,
                'growth_stage': growth_stage,
                'temp_range':   round(float(tempmax) - float(tempmin), 1),
                'season':       _mango_season(month),
            },
        }
    except Exception as e:
        result = _rule_mango(month, temp, humidity, growth_stage)
        result['method']         = 'Rule-Based Expert System (fallback)'
        result['model_backend']  = 'rule_fallback'
        result['is_ml']          = False
        result['fallback_reason'] = str(e)
        return result


# ── Eggplant — Random Forests (multi-class pest + severity), rule fallback ────

def predict_eggplant_ml(month: int, temp: float, tempmax: float, tempmin: float,
                        humidity: float, rainfall: float, growth_stage: str) -> dict:
    """Eggplant pest + severity from the trained Random Forests.

    Eggplant is now MULTI-CLASS (Fruit Borer, Aphids, Bacterial Wilt, Phomopsis
    Blight, Cercospora Leaf Spot — see NEW_CLASS_AGRONOMY.md), so a genuine pest
    classifier predicts WHICH outbreak, and the severity RF predicts the risk
    level. Both probabilities are the models' own predict_proba (calibrated) — no
    runtime rules, no hardcoded class. Falls back to rule_based.predict_eggplant on
    any load/predict failure (and the rule is itself multi-class now).
    """
    try:
        sev_model  = _load('eggplant_severity_rf.pkl')
        pest_model = _load('eggplant_pest_rf.pkl')
        pest_cats  = list(_load('eggplant_pest_categories.pkl'))

        X = _build_crop_row(month, temp, tempmax, tempmin, humidity, rainfall,
                            growth_stage, EGGPLANT_STAGES, 'eggplant')

        pest_idx        = int(pest_model.predict(X)[0])
        pest_proba      = pest_model.predict_proba(X)[0]
        pest            = pest_cats[pest_idx]
        pest_confidence = round(float(max(pest_proba)) * 100, 1)
        top_pests = [
            {'pest': p, 'probability': round(float(prob) * 100, 1)}
            for p, prob in sorted(zip(pest_cats, pest_proba),
                                  key=lambda x: x[1], reverse=True)
        ]

        sev_idx             = int(sev_model.predict(X)[0])
        sev_proba           = sev_model.predict_proba(X)[0]
        severity            = SEVERITY_LABELS[sev_idx]
        severity_confidence = round(float(max(sev_proba)) * 100, 1)

        advice      = _EGGPLANT_PEST_ADVICE.get(pest, {}).get(severity, '')
        seasonal    = _EGGPLANT_SEASONAL_CONTEXT.get(pest, '')
        explanation = _build_eggplant_explanation(
            month, temp, humidity, growth_stage, severity, pest)

        ood = check_inputs('Eggplant', {'Month': month, 'temp': temp, 'tempmax': tempmax,
                                        'tempmin': tempmin, 'humidity': humidity, 'rainfall': rainfall})

        return {
            'predicted_pest':      pest,
            'pest_confidence':     pest_confidence,
            'top_pests':           top_pests,
            'severity':            severity,
            'severity_confidence': severity_confidence,
            'risk_color':          RISK_COLORS[severity],
            'advice':              advice,
            'explanation':         explanation,
            'seasonal_context':    seasonal,
            'method':              'Machine Learning (Random Forest)',
            'model_backend':       'rf',
            'is_ml':               True,
            'ood_warning':         ood['ood_warning'],
            'ood_message':         ood['message'],
            'ood_features':        ood['out_of_range'],
            'input_summary': {
                'month':        month,
                'temp':         temp,
                'tempmax':      tempmax,
                'tempmin':      tempmin,
                'humidity':     humidity,
                'rainfall':     rainfall,
                'growth_stage': growth_stage,
                'temp_range':   round(float(tempmax) - float(tempmin), 1),
                'season':       _eggplant_season(month),
            },
        }
    except Exception as e:
        result = _rule_eggplant(month, temp, humidity, growth_stage)
        result['method']         = 'Rule-Based DSS (fallback)'
        result['model_backend']  = 'rule_fallback'
        result['is_ml']          = False
        result['fallback_reason'] = str(e)
        return result


def crop_runtime_status() -> dict:
    """Report which crop models load successfully — used by the runtime verifier."""
    status = {}
    for key, files in {
        'mango':    ['mango_pest_rf.pkl', 'mango_severity_rf.pkl', 'mango_pest_categories.pkl'],
        'eggplant': ['eggplant_pest_rf.pkl', 'eggplant_severity_rf.pkl', 'eggplant_pest_categories.pkl'],
    }.items():
        ok, detail = True, {}
        # This crop's own feature contract, or the legacy shared one serving in
        # its place -- whichever inference would actually load.
        for f in files + [_resolve_artifact(_paths.CROP_FEATURE_COLS_FILE[key])]:
            try:
                obj = _load(f)
                detail[f] = type(obj).__name__
            except Exception as e:
                ok = False
                detail[f] = f'MISSING/ERROR: {e}'
        status[key] = {'models_ok': ok, 'artifacts': detail}
    return status


if __name__ == '__main__':
    print("=== Mango RF (August, humid, wet) ===")
    for k, v in predict_mango_ml(8, 27.3, 29.3, 25.3, 88, 779.87, 'Vegetative').items():
        print(f"  {k}: {v}")
    print("\n=== Eggplant RF (January, warm, dry) ===")
    for k, v in predict_eggplant_ml(1, 31.5, 33.5, 23.3, 55, 9.23, 'Fruiting').items():
        print(f"  {k}: {v}")
