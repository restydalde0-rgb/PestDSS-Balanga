"""
build_training_ranges.py
-------------------------
CRISP-DM Phase: Deployment support (out-of-distribution / applicability domain).

Record, per crop, the range of the user-entered environmental inputs that the
trained models actually SAW during training. At inference, `ood_check.py` compares
a user's inputs against these ranges and attaches a transparent reliability WARNING
when an input lies outside the training envelope.

This is NOT a rule-based override: the trained ML model still produces the
prediction exactly as before. The warning only informs the user that an input is
outside the data the model learned from, so the confidence should be read with
caution (a standard "applicability domain" disclosure for a data-driven model).

For every feature we store both the hard min/max and a robust 1st–99th percentile
band (so a single freak day does not widen the envelope unrealistically).

Output: models/training_ranges.json
"""

import os
import sys
import json
import numpy as np
import pandas as pd

# Runnable both as `python src/build_training_ranges.py` (src/ on sys.path) and
# as an import from the app (repo root on sys.path), so accept either context.
try:
    from src import paths
except ImportError:                      # loaded as a top-level module
    import paths

PROCESSED_DIR = paths.PROCESSED_DIR
MODELS_DIR    = paths.MODELS_DIR

# User-facing environmental inputs (what the prediction form collects).
INPUT_FEATURES = ['Month', 'temp', 'tempmax', 'tempmin', 'humidity', 'rainfall']

CROP_TABLES = {
    'Rice':     paths.crop_table('rice'),
    'Mango':    paths.crop_table('mango'),
    'Eggplant': paths.crop_table('eggplant'),
}


def _ranges_for(df: pd.DataFrame) -> dict:
    out = {}
    for f in INPUT_FEATURES:
        if f not in df.columns:
            continue
        s = pd.to_numeric(df[f], errors='coerce').dropna()
        if s.empty:
            continue
        out[f] = {
            'min':  round(float(s.min()), 2),
            'max':  round(float(s.max()), 2),
            'p01':  round(float(np.percentile(s, 1)), 2),
            'p99':  round(float(np.percentile(s, 99)), 2),
        }
    return out


def run() -> dict:
    ranges = {}
    for crop, path in CROP_TABLES.items():
        if not os.path.exists(path):
            continue
        df = pd.read_csv(path)
        ranges[crop] = {'n_rows': int(len(df)), 'features': _ranges_for(df)}
    os.makedirs(MODELS_DIR, exist_ok=True)
    out_path = os.path.join(MODELS_DIR, 'training_ranges.json')
    payload = {
        'note': ('Per-crop training envelope of the user-entered inputs. Used ONLY to '
                 'attach an out-of-distribution reliability warning at inference; the ML '
                 'model still produces the prediction (no rule override).'),
        'input_features': INPUT_FEATURES,
        'ranges': ranges,
    }
    with open(out_path, 'w') as f:
        json.dump(payload, f, indent=2)
    print(f"[Ranges] Wrote {out_path}")
    for crop, r in ranges.items():
        print(f"[Ranges] {crop} (n={r['n_rows']}): " +
              ', '.join(f"{k}[{v['min']}..{v['max']}]" for k, v in r['features'].items()))
    return payload


if __name__ == '__main__':
    run()
