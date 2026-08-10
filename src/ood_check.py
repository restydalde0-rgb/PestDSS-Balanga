"""
ood_check.py
------------
Out-of-distribution (applicability-domain) check for the prediction inputs.

Compares the user's environmental inputs against the per-crop training envelope
recorded by build_training_ranges.py (models/training_ranges.json) and returns a
transparent reliability flag.

IMPORTANT — this is NOT a rule-based prediction override:
  * It never changes the predicted pest, severity, or confidence.
  * The trained ML model still produces the prediction exactly as before.
  * It only ATTACHES an informational warning when an input lies outside the range
    of data the model was trained on — a standard, honest disclosure for any
    data-driven model ("this input is outside what I learned from").

Degrades silently (returns "not flagged") if the ranges artifact is missing.
"""

import os
import json

_SRC_DIR    = os.path.dirname(__file__)
RANGES_PATH = os.path.join(_SRC_DIR, '..', 'models', 'training_ranges.json')

_LABELS = {'Month': 'month', 'temp': 'average temperature',
           'tempmax': 'maximum temperature', 'tempmin': 'minimum temperature',
           'humidity': 'humidity', 'rainfall': 'rainfall'}
_UNITS = {'temp': '°C', 'tempmax': '°C', 'tempmin': '°C',
          'humidity': '%', 'rainfall': ' mm'}

_cache = None


def _load() -> dict:
    global _cache
    if _cache is None:
        try:
            with open(RANGES_PATH) as f:
                _cache = json.load(f)
        except Exception:
            _cache = {}
    return _cache


def check_inputs(crop: str, inputs: dict) -> dict:
    """Return an OOD report for `inputs` against `crop`'s training envelope.

    inputs: {'Month','temp','tempmax','tempmin','humidity','rainfall'} (extras ignored).
    Returns {'ood_warning': bool, 'out_of_range': [...], 'message': str|None}.
    """
    data = _load()
    ranges = (data.get('ranges', {}) or {}).get(crop, {}).get('features', {})
    if not ranges:
        return {'ood_warning': False, 'out_of_range': [], 'message': None}

    flagged = []
    for feat, spec in ranges.items():
        if feat == 'Month':            # month is categorical 1–12; never OOD
            continue
        if feat not in inputs or inputs[feat] is None:
            continue
        try:
            val = float(inputs[feat])
        except (TypeError, ValueError):
            continue
        lo, hi = spec.get('min'), spec.get('max')
        if lo is None or hi is None:
            continue
        if val < lo or val > hi:
            flagged.append({
                'feature': feat,
                'label':   _LABELS.get(feat, feat),
                'value':   round(val, 1),
                'min':     lo,
                'max':     hi,
                'unit':    _UNITS.get(feat, ''),
            })

    if not flagged:
        return {'ood_warning': False, 'out_of_range': [], 'message': None}

    parts = [f"{f['label']} ({f['value']}{f['unit']}; trained range "
             f"{f['min']}–{f['max']}{f['unit']})" for f in flagged]
    msg = ("Some inputs are outside the climate ranges represented in the training "
           "data — " + '; '.join(parts) + ". The prediction below is still produced "
           "by the machine-learning model, but its reliability may be reduced for "
           "these out-of-range conditions.")
    return {'ood_warning': True, 'out_of_range': flagged, 'message': msg}
