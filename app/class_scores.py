"""Scores per pest / disease and per severity level, against a 0.5 line.

The panel's "did not pass the threshold of 0.5": overall accuracy passes, but
some individual classes do not. This module reports every class of every
deployed model so that is visible rather than hidden inside an average.

LIVE: it reads the evaluation each training run writes --
models/evaluation_results.json (Rice) and each crop's report (Mango,
Eggplant) -- so a new dataset, which retrains automatically, updates the
table with no extra step. Nothing here trains or predicts.

For each class, from that run's held-out confusion matrix:
  * caught (recall)     -- of the real cases, how many the model named;
  * right (precision)   -- of the times it named this class, how often it was
                           right;
  * test cases          -- how many real cases the held-out test had.

A class "passes 0.5" when BOTH caught and right are at least 0.5. A failing
class gets one factual reason: rare in the test data, or most often mistaken
for a named other class.
"""
import json
import os

THRESHOLD = 0.5
RARE_SHARE = 0.12            # under ~1 in 8 test cases counts as "rare"
SEVERITY_NAMES = ['Low', 'Moderate', 'High']


def _models_dir():
    from app import mlops
    return mlops.MODELS_DIR


def _load_json(name):
    try:
        with open(os.path.join(_models_dir(), name), encoding='utf-8') as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _rice_pest_names():
    """Fallback names for an evaluation written before class_names existed."""
    try:
        import joblib
        return [str(c) for c in joblib.load(os.path.join(_models_dir(), 'pest_categories.pkl'))]
    except Exception:                                           # noqa: BLE001
        return None


def per_class(block, fallback_names=None):
    """Per-class scores from one model's evaluation block, or None.

    Uses the block's own class_names when present; otherwise the fallback, but
    only if its length matches the matrix -- a guessed pairing of names and
    rows would be worse than showing nothing.
    """
    if not block or 'confusion_matrix' not in block:
        return None
    cm = block['confusion_matrix']
    names = block.get('class_names') or fallback_names
    if not names or len(names) != len(cm) or any(len(r) != len(cm) for r in cm):
        return None
    total = sum(sum(r) for r in cm)
    rows = []
    for i, name in enumerate(names):
        support = sum(cm[i])
        predicted = sum(cm[r][i] for r in range(len(cm)))
        tp = cm[i][i]
        recall = tp / support if support else None
        precision = tp / predicted if predicted else None
        f1 = (2 * recall * precision / (recall + precision)
              if recall and precision else 0.0 if support else None)
        passes = (recall is not None and precision is not None
                  and recall >= THRESHOLD and precision >= THRESHOLD)
        reason = None
        if not passes and support:
            share = support / total if total else 0
            confused = [(cm[i][j], names[j]) for j in range(len(names)) if j != i]
            top = max(confused) if confused else (0, None)
            if share < RARE_SHARE:
                reason = ('rare', {'n': support, 'total': total})
            elif top[0]:
                reason = ('confused', {'with': top[1], 'n': top[0], 'of': support})
        rows.append({'name': str(name), 'support': support,
                     'recall': None if recall is None else round(recall, 3),
                     'precision': None if precision is None else round(precision, 3),
                     'f1': None if f1 is None else round(f1, 3),
                     'passes': passes, 'reason': reason})
    return {'classes': rows, 'passing': sum(1 for r in rows if r['passes']),
            'count': len(rows), 'test_cases': total,
            'accuracy': block.get('accuracy')}


def _crop_blocks(crop):
    from app import mlops
    rpt = (mlops.crop_report(crop) or {}).get(crop) or {}
    return rpt, rpt.get('pest_model'), rpt.get('severity_model')


def all_models():
    """[{crop, target, label, scores}] for every deployed model with a report."""
    out = []
    rice = _load_json('evaluation_results.json')
    if rice:
        out.append({'crop': 'Rice', 'target': 'pest', 'label': 'Rice — pests & diseases',
                    'scores': per_class(rice.get('pest_model'), _rice_pest_names())})
        out.append({'crop': 'Rice', 'target': 'severity', 'label': 'Rice — severity',
                    'scores': per_class(rice.get('severity_model'), SEVERITY_NAMES)})
    for crop in ('mango', 'eggplant'):
        try:
            rpt, pest, sev = _crop_blocks(crop)
        except Exception:                                       # noqa: BLE001
            continue
        name = crop.capitalize()
        if pest:
            out.append({'crop': name, 'target': 'pest', 'label': '%s — pests & diseases' % name,
                        'scores': per_class(pest, rpt.get('pest_classes'))})
        if sev:
            out.append({'crop': name, 'target': 'severity', 'label': '%s — severity' % name,
                        'scores': per_class(sev, rpt.get('severity_classes') or SEVERITY_NAMES)})
    return out


def summary(models):
    """Totals for the card header."""
    scored = [m for m in models if m['scores']]
    return {'passing': sum(m['scores']['passing'] for m in scored),
            'count': sum(m['scores']['count'] for m in scored)}
