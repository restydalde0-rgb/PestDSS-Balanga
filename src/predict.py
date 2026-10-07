"""
predict.py
----------
CRISP-DM Phase: Deployment / Inference
Responsibility: Accept raw user inputs, apply feature transforms,
run both trained models, and return a structured prediction result.

Preprocessing parity guarantee:
  This module imports build_inference_row() directly from
  feature_engineering.py — the same function that was used during training.
  There is no duplicated transform logic here.

Artifacts consumed (all written by the training pipeline):
  models/pest_model.pkl
  models/severity_model.pkl
  models/pest_categories.pkl
  models/feature_cols.pkl
"""

import os
import sys
import joblib

sys.path.insert(0, os.path.dirname(__file__))
from feature_engineering import build_inference_row, GROWTH_STAGE_ORDER, classify_humidity
from ood_check import check_inputs

_SRC_DIR   = os.path.dirname(__file__)
MODELS_DIR = os.path.join(_SRC_DIR, '..', 'models')

SEVERITY_LABELS = {0: 'Low', 1: 'Moderate', 2: 'High'}

RISK_COLORS = {
    'Low':      'success',
    'Moderate': 'warning',
    'High':     'danger',
}

# ── Pest-specific advice (informed by farmer interviews and Balanga local records) ──

PEST_SPECIFIC_ADVICE = {
    'Brown Planthopper': {
        'Low': (
            'Brown Planthopper activity is currently low. '
            'Monitor field borders and waterlogged areas regularly. '
            'Maintain consistent water management — avoid excess irrigation.'
        ),
        'Moderate': (
            'Brown Planthopper populations are rising. '
            'Scout every 3–4 days, especially in irrigated paddies. '
            'Apply buprofezin or imidacloprid if density exceeds 15 BPH per tiller. '
            'Drain the field for 3–5 days to disrupt nymph development.'
        ),
        'High': (
            'URGENT — Brown Planthopper outbreak risk is HIGH. '
            'Hopperburn may develop if not treated immediately. '
            'Drain the field, apply systemic insecticide (imidacloprid or buprofezin), '
            'and alert the Balanga City Agriculture Office.'
        ),
    },
    'Rice Blast': {
        'Low': (
            'Rice Blast risk is low. '
            'Ensure balanced fertilization — excess nitrogen increases susceptibility. '
            'Maintain proper field drainage to reduce leaf wetness duration.'
        ),
        'Moderate': (
            'Rice Blast conditions are developing. '
            'Monitor leaf tips and collars for diamond-shaped lesions. '
            'Apply tricyclazole or propiconazole as a preventive fungicide. '
            'Reduce nitrogen application and improve canopy aeration.'
        ),
        'High': (
            'URGENT — Rice Blast outbreak risk is HIGH. '
            'Cool temperatures combined with prolonged high humidity create severe infection windows. '
            'Apply tricyclazole or isoprothiolane immediately. '
            'Avoid overhead irrigation and wetting of leaves at night.'
        ),
    },
    'Stem Borer': {
        'Low': (
            'Stem Borer activity is low. '
            'Check leaf surfaces for white cottony egg masses during field visits.'
        ),
        'Moderate': (
            'Stem Borer infestation signs are emerging. '
            'Scout for "deadheart" (vegetative) or "whitehead" (reproductive) symptoms. '
            'Apply cartap hydrochloride or chlorpyrifos if egg mass density is high. '
            'Wet season favors stem borer outbreaks — increase monitoring frequency.'
        ),
        'High': (
            'URGENT — Stem Borer outbreak risk is HIGH. '
            'Local records show stem borer is the most documented outbreak in Balanga City, '
            'causing 15–42 ha damage per wet season from 2021–2025 (Balanga City Agri Office). '
            'Apply cartap or chlorantraniliprole immediately and coordinate with the DA extension office.'
        ),
    },
    'Rice Tungro': {
        'Low': (
            'Rice Tungro risk is low. '
            'Monitor for green leafhoppers (GLH), the vector transmitting the tungro virus. '
            'Use tungro-resistant varieties when replanting.'
        ),
        'Moderate': (
            'Rice Tungro conditions are building. '
            'Watch for yellowing, stunting, and orange-yellow leaf discoloration. '
            'Local farmers note that leaf and grain color changes are early indicators. '
            'Control green leafhopper populations using buprofezin or imidacloprid.'
        ),
        'High': (
            'URGENT — Rice Tungro outbreak risk is HIGH. '
            'Remove and destroy infected plants immediately to prevent virus spread via leafhoppers. '
            'Avoid late transplanting. Report to DA extension officer for area surveillance.'
        ),
    },
    'Leaf Folder': {
        'Low': (
            'Leaf Folder activity is low. '
            'No immediate intervention needed. '
            'Continue standard crop monitoring.'
        ),
        'Moderate': (
            'Leaf Folder larvae are becoming active. '
            'Identify folded leaves with scraped, whitish tissue inside. '
            'Apply chlorantraniliprole or lambda-cyhalothrin if more than 10% of tillers show damage. '
            'High humidity favors larval activity — improve canopy ventilation.'
        ),
        'High': (
            'URGENT — Leaf Folder outbreak risk is HIGH. '
            'Wet season and high humidity are creating ideal moth breeding conditions. '
            'Apply contact insecticide targeting larvae immediately. '
            'Manage nitrogen application to reduce lush growth, which attracts Leaf Folder moths.'
        ),
    },
}

# ── Seasonal context per pest (NASA POWER climate averages, Balanga records-backed) ───────

PEST_SEASONAL_CONTEXT = {
    'Brown Planthopper': (
        'Brown Planthopper outbreaks peak July–September, when Balanga City receives '
        'about 400–525 mm of rainfall per month (NASA POWER, 1991–2020), creating sustained '
        'wet and humid conditions ideal for BPH population buildup.'
    ),
    'Rice Blast': (
        'Rice Blast is driven by prolonged leaf wetness and moderate temperatures. '
        'Risk is highest January–February and October–November when humidity remains '
        'elevated after the wet season while temperatures cool slightly.'
    ),
    'Stem Borer': (
        'Stem Borer is the most documented outbreak pest in Balanga City. '
        'Official Agriculture Office records show wet season (WS) outbreaks every year from '
        '2021–2025, with WS-2022 recording the highest area affected (42 ha).'
    ),
    'Rice Tungro': (
        'Rice Tungro peaks March–May when green leafhopper populations surge during '
        'the dry season transition. Synchronized planting and early GLH monitoring '
        'are the most effective prevention strategies.'
    ),
    'Leaf Folder': (
        'Leaf Folder moths thrive in high-humidity conditions (>80%). '
        'August is Balanga\'s wettest month (~525 mm, NASA POWER, 1991–2020), '
        'making it the highest Leaf Folder risk period of the year.'
    ),
}

# ── Growth stage vulnerability descriptions ───────────────────────────────────

_STAGE_VULNERABILITY = {
    'Vegetative': (
        'Vegetative stage — crops are establishing root and tiller systems. '
        'Pest damage here affects tiller count and overall plant density.'
    ),
    'Tillering': (
        'Tillering stage — "deadheart" symptoms from stem borer are most visible at this stage. '
        'Early intervention prevents permanent tiller loss.'
    ),
    'Booting': (
        'Booting stage — crop is transitioning to reproductive phase. '
        'Fungal and bacterial diseases entering now can damage developing panicles.'
    ),
    'Heading': (
        'Heading stage — one of the most vulnerable windows. '
        'Pest or disease damage at heading directly reduces grain filling and causes yield loss.'
    ),
    'Flowering': (
        'Flowering stage — critical period. '
        'Any disruption at flowering causes significant grain sterility and yield reduction.'
    ),
    'Ripening': (
        'Ripening stage — late-season damage from Brown Planthopper (hopperburn) '
        'and Rice Bugs can still cause significant losses at harvest.'
    ),
}

_GENERIC_ADVICE = {
    'Low':      'Routine monitoring is sufficient. Continue standard crop management practices.',
    'Moderate': 'Increase field scouting frequency. Consider preventive treatment and consult your local extension officer.',
    'High':     'Immediate intervention required. Apply targeted treatment and alert the Balanga City Agriculture Office.',
}


def _get_pest_advice(pest: str, severity: str) -> str:
    return PEST_SPECIFIC_ADVICE.get(pest, {}).get(severity, _GENERIC_ADVICE[severity])


def _build_explanation(month: int, temp: float, tempmax: float, tempmin: float,
                       humidity: float, rainfall: float, growth_stage: str,
                       predicted_pest: str, severity: str) -> list:
    """
    Build human-readable explanation bullets describing why the current
    environmental conditions led to this prediction.
    """
    explanations = []
    season      = 'Wet' if 6 <= month <= 11 else 'Dry'
    hum_level   = classify_humidity(humidity)
    temp_range  = round(tempmax - tempmin, 1)

    # Humidity — agronomic risk band (feature_engineering.classify_humidity).
    # NOTE: do not quote a feature-importance percentage here. The live weights are
    # recorded in models/evaluation_results.json and change on every retrain; the
    # Dashboard and Model Understanding pages read them from there. This bullet
    # states the agronomic meaning of the humidity band only.
    if hum_level == 2:
        explanations.append(
            f'Humidity of {humidity}% is in the HIGH RISK range (≥85%). '
            'Sustained humidity at this level is a well-established driver of fungal and '
            'bacterial disease outbreaks in Balanga\'s climate.'
        )
    elif hum_level == 1:
        explanations.append(
            f'Humidity of {humidity}% is at MODERATE level (70–85%). '
            'Disease-favorable conditions are developing — increase monitoring frequency.'
        )
    else:
        explanations.append(
            f'Humidity of {humidity}% is LOW (<70%). '
            'Fungal disease risk is reduced at this level, '
            'but insect pest activity (stem borer, tungro vector) may still occur.'
        )

    # Temperature — agronomic bands (see the note above on feature importance).
    if temp >= 32:
        explanations.append(
            f'High average temperature ({temp}°C) favors insect pest activity, '
            'particularly stem borers and leafhoppers active during dry season conditions.'
        )
    elif temp <= 27:
        explanations.append(
            f'Cooler temperature ({temp}°C), combined with elevated humidity, '
            'creates favorable conditions for fungal diseases such as Rice Blast.'
        )
    else:
        explanations.append(
            f'Temperature of {temp}°C is within the moderate range typical of Bataan\'s climate. '
            'Pest pressure is shaped primarily by humidity and growth stage at this temperature level.'
        )

    # Temperature range
    if temp_range > 8:
        explanations.append(
            f'Temperature range of {temp_range}°C (max {tempmax}°C − min {tempmin}°C) indicates '
            'environmental stress conditions that weaken plant natural defenses.'
        )

    # Season
    if season == 'Wet':
        explanations.append(
            'Current month falls in the WET SEASON (June–November). '
            'Balanga City receives about 120–525 mm/month during this period (NASA POWER, 1991–2020), '
            'significantly increasing pest and disease pressure.'
        )
    else:
        explanations.append(
            'Current month is in the DRY SEASON (December–May). '
            'Balanga receives under about 170 mm/month during this period (NASA POWER, 1991–2020). '
            'Dry season pests (Stem Borer, Rice Tungro) become more prevalent.'
        )

    # Rainfall — real NASA POWER monthly total entered by the user
    if rainfall is not None:
        if rainfall >= 400:
            explanations.append(
                f'Monthly rainfall of {rainfall:.0f} mm reflects PEAK WET-SEASON '
                'conditions. Sustained moisture favors Brown Planthopper buildup and '
                'fungal disease (Rice Blast, Leaf Folder).'
            )
        elif rainfall >= 100:
            explanations.append(
                f'Monthly rainfall of {rainfall:.0f} mm indicates MODERATE wet '
                'conditions — disease pressure is building; increase monitoring.'
            )
        else:
            explanations.append(
                f'Low monthly rainfall of {rainfall:.0f} mm (drier conditions) '
                'reduces fungal disease risk, but dry-season insect pests '
                '(Stem Borer, Rice Tungro vector) remain active.'
            )

    # Growth stage
    if growth_stage in _STAGE_VULNERABILITY:
        explanations.append(_STAGE_VULNERABILITY[growth_stage])

    # Pest-specific seasonal context
    if predicted_pest in PEST_SEASONAL_CONTEXT:
        explanations.append(PEST_SEASONAL_CONTEXT[predicted_pest])

    return explanations


def _load_models() -> tuple:
    required = ['pest_model.pkl', 'severity_model.pkl',
                'pest_categories.pkl', 'feature_cols.pkl']
    for name in required:
        if not os.path.exists(os.path.join(MODELS_DIR, name)):
            raise FileNotFoundError(
                f"Rice model artifacts are unavailable ('{name}' is missing). "
                "Go to Admin -> ML Management and train the Rice model."
            )
    pest_model      = joblib.load(os.path.join(MODELS_DIR, 'pest_model.pkl'))
    sev_model       = joblib.load(os.path.join(MODELS_DIR, 'severity_model.pkl'))
    pest_categories = joblib.load(os.path.join(MODELS_DIR, 'pest_categories.pkl'))
    feature_cols    = joblib.load(os.path.join(MODELS_DIR, 'feature_cols.pkl'))
    return pest_model, sev_model, pest_categories, feature_cols


def predict(month: int, temp: float, tempmax: float, tempmin: float,
            humidity: float, rainfall: float, growth_stage: str) -> dict:
    """
    Generate a pest outbreak prediction from raw environmental inputs.

    Parameters
    ----------
    month        : Calendar month as integer (1=January … 12=December)
    temp         : Average temperature in °C
    tempmax      : Maximum temperature in °C
    tempmin      : Minimum temperature in °C
    humidity     : Relative humidity in percent (0–100)
    rainfall     : Monthly rainfall total in mm (real NASA POWER scale), entered
                   manually by the user — NOT auto-filled from climatology
    growth_stage : One of Vegetative, Tillering, Booting, Heading, Flowering, Ripening

    Returns
    -------
    dict with keys:
      predicted_pest, pest_confidence, top_pests,
      severity, severity_confidence, risk_color, advice,
      explanation, seasonal_context, input_summary
    """
    pest_model, sev_model, pest_categories, feature_cols = _load_models()

    X = build_inference_row(month, temp, tempmax, tempmin, humidity, rainfall, growth_stage)
    X = X[feature_cols]

    # ── Pest prediction ───────────────────────────────────────────────────────
    pest_idx       = pest_model.predict(X)[0]
    pest_proba     = pest_model.predict_proba(X)[0]
    predicted_pest = pest_categories[pest_idx]
    pest_confidence = round(float(max(pest_proba)) * 100, 1)

    top_pests = [
        {'pest': p, 'probability': round(float(prob) * 100, 1)}
        for p, prob in sorted(
            zip(pest_categories, pest_proba),
            key=lambda x: x[1], reverse=True
        )[:3]
    ]

    # ── Severity prediction ───────────────────────────────────────────────────
    sev_idx             = sev_model.predict(X)[0]
    sev_proba           = sev_model.predict_proba(X)[0]
    severity_label      = SEVERITY_LABELS[sev_idx]
    severity_confidence = round(float(max(sev_proba)) * 100, 1)

    # ── Pest-specific advice and explainability ───────────────────────────────
    advice      = _get_pest_advice(predicted_pest, severity_label)
    explanation = _build_explanation(
        month, temp, tempmax, tempmin, humidity, rainfall, growth_stage,
        predicted_pest, severity_label,
    )

    # Applicability-domain (out-of-distribution) disclosure — does NOT change the
    # prediction; only flags inputs outside the model's training ranges.
    ood = check_inputs('Rice', {'Month': month, 'temp': temp, 'tempmax': tempmax,
                                'tempmin': tempmin, 'humidity': humidity, 'rainfall': rainfall})

    return {
        'predicted_pest':       predicted_pest,
        'pest_confidence':      pest_confidence,
        'top_pests':            top_pests,
        'severity':             severity_label,
        'severity_confidence':  severity_confidence,
        'risk_color':           RISK_COLORS[severity_label],
        'advice':               advice,
        'explanation':          explanation,
        'seasonal_context':     PEST_SEASONAL_CONTEXT.get(predicted_pest, ''),
        'ood_warning':          ood['ood_warning'],
        'ood_message':          ood['message'],
        'ood_features':         ood['out_of_range'],
        'input_summary': {
            'month':        month,
            'temp':         temp,
            'tempmax':      tempmax,
            'tempmin':      tempmin,
            'humidity':     humidity,
            'rainfall':     rainfall,
            'growth_stage': growth_stage,
            'temp_range':   round(tempmax - tempmin, 1),
            'season':       'Wet' if 6 <= month <= 11 else 'Dry',
        },
    }


if __name__ == '__main__':
    sample = predict(
        month=7, temp=30.3, tempmax=34.4, tempmin=26.2,
        humidity=90, rainfall=713.0, growth_stage='Tillering'
    )
    print("\n=== Sample Prediction ===")
    for k, v in sample.items():
        print(f"  {k}: {v}")
