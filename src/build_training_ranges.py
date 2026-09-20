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

Output: training_ranges.json, in paths.models_out().

ONE DOCUMENT, THREE CROPS -- AND WHY A CANDIDATE RUN WRITES ONLY ITS OWN BLOCK
-----------------------------------------------------------------------------
The deployed models/training_ranges.json covers Rice, Mango and Eggplant
together, because ood_check reads one file for whichever crop is being
predicted. It is therefore NOT a track-scoped artifact (the same reason
app/model_removal.py excludes it from a removal).

A whole-file rewrite was safe while training deployed straight into models/.
It is not safe for a CANDIDATE: a Mango candidate that rewrote the whole
document would recompute Rice's and Eggplant's envelopes from whatever their
tables hold today and stage them for approval alongside Mango -- approving
Mango would then silently move two other crops' reliability envelopes, neither
of which anybody reviewed.

So `run('mango')` writes a PARTIAL document containing Mango's block only,
marked with `partial_crop`. Approving the candidate merges that one block into
the deployed file (app/model_restore). `run()` with no crop keeps writing the
complete document, which is what run_pipeline.py and the CLI expect.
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

# User-facing environmental inputs (what the prediction form collects).
INPUT_FEATURES = ['Month', 'temp', 'tempmax', 'tempmin', 'humidity', 'rainfall']

#: Display name -> managed dataset key. The display name is the key ood_check
#: and prediction_analysis index the document by ('Rice', not 'rice'), so it is
#: part of the file format and cannot be lower-cased for tidiness.
CROP_NAME = {'rice': 'Rice', 'mango': 'Mango', 'eggplant': 'Eggplant'}

CROP_TABLES = {name: paths.crop_table(key) for key, name in CROP_NAME.items()}

#: Key marking a document that covers ONE crop, naming which. Absent from a
#: complete document. The merge step refuses a partial block whose crop is not
#: the one it expected, so a mis-staged file cannot overwrite another crop's
#: envelope.
PARTIAL_KEY = 'partial_crop'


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


def run(crop=None) -> dict:
    """Write the training envelope document. All three crops, or just one.

    `crop` is a managed dataset key ('rice' / 'mango' / 'eggplant'). Naming one
    produces a PARTIAL document holding only that crop -- see the module
    docstring for why a candidate run must not restate the other crops.
    """
    if crop is not None and crop not in CROP_NAME:
        raise ValueError('unknown crop %r (known: %s)'
                         % (crop, ', '.join(sorted(CROP_NAME))))
    wanted = (CROP_TABLES if crop is None
              else {CROP_NAME[crop]: CROP_TABLES[CROP_NAME[crop]]})

    ranges = {}
    for name, path in wanted.items():
        if not os.path.exists(path):
            continue
        df = pd.read_csv(path)
        ranges[name] = {'n_rows': int(len(df)), 'features': _ranges_for(df)}
    out_dir = paths.models_out()
    # A partial document must NEVER land on the deployed file. It names one
    # crop, so writing it to models/ would delete the other two crops'
    # envelopes -- and ood_check degrades SILENTLY on a missing envelope, so
    # the damage would show up only as reliability warnings that quietly
    # stopped appearing. The caller is expected to redirect the output first
    # (scripts/run_admin_task.py does); this refuses the write outright rather
    # than trusting every future caller to remember.
    if (crop is not None
            and os.path.abspath(out_dir) == os.path.abspath(paths.MODELS_DIR)):
        raise ValueError(
            'refusing to write a %s-only training envelope over the deployed '
            '%s: it would erase the other crops. Redirect the output with %s '
            '(a candidate run does), or call run() with no crop to rebuild the '
            'whole document.'
            % (CROP_NAME[crop], os.path.join(paths.MODELS_DIR,
                                             'training_ranges.json'),
               paths.MODELS_OUT_ENV))
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, 'training_ranges.json')
    payload = {
        'note': ('Per-crop training envelope of the user-entered inputs. Used ONLY to '
                 'attach an out-of-distribution reliability warning at inference; the ML '
                 'model still produces the prediction (no rule override).'),
        'input_features': INPUT_FEATURES,
        'ranges': ranges,
    }
    if crop is not None:
        payload[PARTIAL_KEY] = CROP_NAME[crop]
    with open(out_path, 'w') as f:
        json.dump(payload, f, indent=2)
    print(f"[Ranges] Wrote {out_path}")
    for crop, r in ranges.items():
        print(f"[Ranges] {crop} (n={r['n_rows']}): " +
              ', '.join(f"{k}[{v['min']}..{v['max']}]" for k, v in r['features'].items()))
    return payload


if __name__ == '__main__':
    run()
