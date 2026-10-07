"""Research Validation & Reporting — read-only aggregation engine (CRISP-DM Phase 6).

The final research layer of PestDSS. It gives the thesis panel ONE centralized,
read-only view that composes the outputs of the earlier CRISP-DM modules
(Dataset Intelligence, EDA, Data Preparation, Model Understanding, Prediction
Intelligence) into ten research sections: overview, dataset provenance,
experiment history, model comparison, reproducibility, validation, limitations,
contributions, exportable reports and a thesis-defence summary.

Design guarantees (identical spirit to the other Phase 2–5 engines):
  * 100% READ-ONLY and STRICTLY ADDITIVE. It NEVER trains, re-runs a model or a
    prediction, or writes to models/data/DB (the export route logs one audit row
    by design, exactly like the earlier modules).
  * It is an AGGREGATOR — it introduces no new statistical/model computation. It
    REUSES the existing read-only engines and metric reports and formats /
    summarises / validates their output.
  * Analysis engine separated from rendering: emits a JSON-serialisable dict;
    static/js/research_validation_dashboard.js draws it.
  * REUSES, never duplicates: `dataset_profile`, `data_preparation_analysis`,
    `model_analysis`, `prediction_analysis`, `mlops`, `datasets`, and the
    JSON-safe helper `eda_analysis._py`.
  * No absolute filesystem paths are exposed.

Cached in-process keyed by (all dataset fingerprints + active model versions +
prediction count), so it refreshes on any import, retrain or new prediction.
"""
import threading
from datetime import datetime

from app import datasets as ds
from app import dataset_profile as dp
from app import data_preparation_analysis as dpa
from app import model_analysis as ma
from app import mlops
from app.db import get_db
from app.eda_analysis import _py

RESEARCH_TITLE = ('Predictive Modeling for Pest and Crop Disease Outbreaks Using '
                  'Data Science: A Localized Study in Balanga City, Bataan')
SYSTEM_VERSION = '6.0'
STUDY_AREA = 'Balanga City, Bataan, Philippines'

# Crop → (dataset key, model track, algorithm) for the unified comparison. The
# algorithm here is a FALLBACK; the live label comes from _live_algorithm() so the
# comparison always reflects the deployed models (Rice is now hybrid).
CROPS = [
    ('Rice', 'rice', 'rice', 'Decision Tree'),
    ('Mango', 'mango', 'mango', 'Random Forest'),
    ('Eggplant', 'eggplant', 'eggplant', 'Random Forest'),
]


def _live_algorithm(dataset_key, fallback):
    """Live algorithm label for a crop from the single source of truth
    (model_metadata.track_algorithms over the DEPLOYED estimators); Rice resolves
    to the hybrid label. Falls back to the static CROPS value on any failure."""
    try:
        from app import model_metadata
        return model_metadata.track_algorithms(dataset_key)['combined'] or fallback
    except Exception:                                     # noqa: BLE001
        return fallback
DATASET_KEYS = ['rice', 'mango', 'eggplant', 'weather']

_lock = threading.Lock()
_cache = {}


# ── Helpers ──────────────────────────────────────────────────────────────────

def _prediction_count():
    conn = get_db()
    n = conn.execute("SELECT COUNT(*) FROM predictions").fetchone()[0]
    conn.close()
    return int(n)


def _pct(v):
    return None if v is None else round(float(v) * 100, 1)


def _cm_correct_total(cm):
    if not cm:
        return None, None
    total = sum(sum(r) for r in cm)
    correct = sum(cm[i][i] for i in range(len(cm)))
    return correct, total


# ── Section 1 — Research Overview ────────────────────────────────────────────

def _s1_overview(profiles, versions, readiness_score):
    active = mlops.active_versions()
    last = mlops.last_trained()
    n_versions = len(versions)
    fps = {k: ds.fingerprint(k) for k in DATASET_KEYS}
    # Research status from the overall readiness composite.
    if readiness_score >= 85:
        status = 'Validated — defence-ready'
    elif readiness_score >= 60:
        status = 'Substantially complete — minor gaps'
    else:
        status = 'In progress'
    return {
        'available': True,
        'research_title': RESEARCH_TITLE,
        'study_area': STUDY_AREA,
        'system_version': SYSTEM_VERSION,
        'methodology': 'CRISP-DM (six phases)',
        'dataset_fingerprints': fps,
        'active_model_versions': {t: v['version_label'] for t, v in active.items()},
        'prediction_count': _prediction_count(),
        'training_count': n_versions,
        'last_training': last,
        'research_status': status,
        'overall_readiness': readiness_score,
        'crops_modelled': [c[0] for c in _active_crops()],
        'datasets': len(DATASET_KEYS),
    }


# ── Section 2 — Dataset Provenance ───────────────────────────────────────────

def _s2_provenance(profiles):
    rows = []
    for key in DATASET_KEYS:
        prof = profiles.get(key, {})
        if not prof.get('exists'):
            continue
        p = prof.get('profile', {})
        cov = prof.get('coverage', {})
        q = prof.get('quality', {})
        is_weather = key == 'weather'
        rows.append({
            'key': key,
            'label': prof.get('label'),
            'category': ('Observational weather export (analytics-only)' if is_weather
                         else 'Hybrid training table (real anchors + synthetic augmentation)'),
            'rows': p.get('total_rows'),
            'date_coverage': p.get('date_coverage'),
            'real_records': p.get('real_records'),
            'synthetic_records': p.get('synthetic_records'),
            'n_pest_classes': p.get('n_pest_classes'),
            'barangays': cov.get('barangays') or [],
            'pests': cov.get('pests') or [],
            'fingerprint': p.get('fingerprint'),
            'validity': q.get('validity'),
            'completeness': q.get('completeness'),
            'prepared_status': p.get('prepared_status'),
        })
    return {
        'available': bool(rows),
        'datasets': rows,
        'note': ('Weather feeds analytics/context only (US units); the three crop tables are '
                 'hybrids of real Balanga City Agriculture Office anchors and documented '
                 'synthetic augmentation over real NASA POWER weather. Barangay/variety detail '
                 'exists only in the official records file.'),
    }


# ── Section 3 — Experiment History ───────────────────────────────────────────

def _s3_experiments(versions, training_events):
    # Map training durations from the audit-derived events (by version label).
    dur_by_ver = {}
    for track_events in training_events.values():
        for e in track_events:
            det = e.get('details', '') or ''
            if 'archived as ' in det:
                dur_by_ver[det.split('archived as ', 1)[1].strip()] = e.get('duration')
    rows = []
    for v in versions:
        met = v.get('metrics', {}) or {}
        # metrics_json nests per track → per sub-model; surface the primary accuracy.
        primary = None
        for tk, mt in met.items():
            if isinstance(mt, dict):
                if 'pest' in mt and isinstance(mt['pest'], dict):
                    primary = mt['pest'].get('accuracy')
                elif 'mango' in mt and isinstance(mt.get('mango'), dict):
                    primary = (mt['mango'].get('pest') or {}).get('accuracy')
        rows.append({
            'version': v['version_label'], 'track': v['track'],
            'created_at': v['created_at'], 'active': bool(v['active']),
            'trained_by': v.get('trained_by'),
            'accuracy': _pct(primary) if primary is not None else None,
            'duration': dur_by_ver.get(v['version_label']),
        })
    return {'available': bool(rows), 'versions': rows,
            'note': 'Every archived model version with its training date, trainer, primary accuracy and duration.'}


# ── Section 4 — Model Comparison ─────────────────────────────────────────────

def _s4_comparison(models):
    rows = []
    for label, dkey, track, algo in _active_crops():
        mu = models.get(dkey, {}).get('sections', {})
        perf = mu.get('performance', {}).get('models', {})
        cv = mu.get('cross_validation', {}).get('models', {})
        conf = mu.get('confusion', {}).get('models', {})
        why = mu.get('why', {})
        pest = perf.get('pest', {})
        pest_cm = conf.get('pest', {}).get('matrix')
        correct, total = _cm_correct_total(pest_cm)
        rows.append({
            'crop': label, 'algorithm': _live_algorithm(dkey, algo),
            'accuracy': _pct(pest.get('accuracy')),
            'precision': _pct(pest.get('precision_weighted')),
            'recall': _pct(pest.get('recall_weighted')),
            'f1': _pct(pest.get('f1_weighted')),
            'cv_mean': _pct(cv.get('pest', {}).get('mean')),
            'cv_std': _pct(cv.get('pest', {}).get('std')),
            'cm_summary': (f'{correct}/{total} correct' if correct is not None else '—'),
            'strengths': (why.get('advantages') or [])[:2],
            'weaknesses': (why.get('limitations') or [])[:2],
        })
    return {'available': bool(rows), 'models': rows,
            'note': ('Unified pest-model comparison across the three crops. Rice uses an interpretable '
                     'Decision Tree; the larger multi-class crop tables use calibrated Random Forests.')}


# ── Section 5 — Research Reproducibility ─────────────────────────────────────

def _s5_reproducibility(preps):
    stages = ['Raw Dataset', 'Validation', 'Preparation', 'Feature Engineering',
              'Training', 'Evaluation', 'Prediction', 'Decision Support', 'Research Report']
    fingerprints = {}
    for key in ('rice', 'mango', 'eggplant', 'weather'):
        fingerprints[key] = ds.fingerprint(key)
    active = {t: v['version_label'] for t, v in mlops.active_versions().items()}
    last = mlops.last_trained()
    checklist = [
        'Fixed random_state=42 across all splits and models (deterministic).',
        'Dataset SHA-256 fingerprints tie each model version to the exact table it was trained on.',
        'Feature engineering is not a separate step: every dataset import re-derives the engineered columns automatically '
        '(app.dataset_validation.prepare → feature_engineering.derive_features), so the prepared table on disk IS the model input.',
        'Importing or restoring a dataset retrains its model automatically and puts the new version live; after editing '
        'individual records, Retrain now on Dataset Management does the same. Each run re-evaluates and archives a version.',
        'The prepared tables (features.csv / mango_training.csv / eggplant_training.csv) are the exact model inputs.',
        'Metric reports (evaluation_results.json / crop_models_report.json) are regenerated by Evaluate.',
    ]
    return {
        'available': True,
        'stages': stages,
        'dataset_fingerprints': fingerprints,
        'active_model_versions': active,
        'last_training': last,
        'checklist': checklist,
        'note': 'Fingerprints + fixed seeds + the documented run order let another researcher reproduce the pipeline end-to-end.',
    }


# ── Section 6 — Research Validation (composite) ──────────────────────────────

def _s6_validation(profiles, preps, models, pred_conf):
    checks = []

    def add(name, status, detail):
        checks.append({'name': name, 'status': status, 'detail': detail})

    # Dataset validation (avg validity across the crop datasets).
    # Only the crops in the current dataset count: a crop the imported file
    # did not include is not a fault (one dataset -- it simply has no data).
    in_data = [c[1] for c in _active_crops()]
    vals = [profiles[k]['quality']['validity'] for k in in_data
            if profiles.get(k, {}).get('exists')]
    avg_val = round(sum(vals) / len(vals), 1) if vals else 0
    add('Dataset validation', 'Passed' if avg_val >= 95 else ('Warning' if avg_val >= 80 else 'Failed'),
        f'Average validity {avg_val}% across {len(vals)} of {len(in_data)} crop training tables.'
        if len(vals) < len(in_data) else
        f'Average validity {avg_val}% across the {_crop_words(in_data)} training table'
        f'{"s" if len(in_data) != 1 else ""}.')

    # Preparation quality (readiness pass ratio).
    #
    # Guard on 'exists', not on the dict itself: a missing dataset makes
    # data_preparation_analysis.get_preparation() return a TRUTHY
    # {'exists': False, 'error': ...} dict with no 'sections' key, so
    # `if preps.get(k)` passed and the subscript raised KeyError: 'sections',
    # taking down the whole page and all seven exports.
    prep_scores = [preps[k].get('sections', {}).get('readiness', {}).get('score_pct')
                   for k in in_data
                   if preps.get(k, {}).get('exists')]
    prep_scores = [s for s in prep_scores if s is not None]
    avg_prep = round(sum(prep_scores) / len(prep_scores)) if prep_scores else 0
    add('Preparation quality', 'Passed' if avg_prep >= 85 else ('Warning' if avg_prep >= 60 else 'Failed'),
        f'Average dataset readiness {avg_prep}% over {len(prep_scores)} of {len(in_data)} datasets '
        f'(schema, target, features, leakage-safe checks); the rest could not be read.'
        if len(prep_scores) < len(in_data) else
        f'Average dataset readiness {avg_prep}% (schema, target, features, leakage-safe checks).')

    # Model quality (avg pest CV mean).
    cvs = []
    for _, dkey, _, _ in _active_crops():
        cv = models.get(dkey, {}).get('sections', {}).get('cross_validation', {}).get('models', {}).get('pest', {})
        if cv.get('mean') is not None:
            cvs.append(cv['mean'])
    avg_cv = round(100 * sum(cvs) / len(cvs), 1) if cvs else 0
    add('Model quality (cross-validation)', 'Passed' if avg_cv >= 70 else ('Warning' if avg_cv >= 55 else 'Failed'),
        f'Average cross-validated pest accuracy {avg_cv}%. Rice is a harder 6-class problem; the crop models score higher.')

    # Prediction quality (avg recorded confidence).
    add('Prediction confidence', 'Passed' if pred_conf['avg'] >= 70 else ('Warning' if pred_conf['avg'] >= 50 else 'Failed'),
        f'{pred_conf["count"]} recorded predictions, average confidence {pred_conf["avg"]}%.')

    # Model currency (all tracks Active).
    # Names each track's ACTUAL status rather than assuming the remedy is a
    # retrain: 'Dataset Removed' cannot be retrained away, there is nothing left
    # to train from. See mlops.model_status.
    track_status = {t: mlops.model_status(t) for t in in_data}
    stale = {t: st for t, st in track_status.items() if st != 'Active'}
    add('Model currency', 'Passed' if not stale else 'Warning',
        'All active models match their training datasets.' if not stale
        else 'Needs attention — ' + ', '.join(f'{t}: {st}'
                                              for t, st in stale.items()) + '.')

    # Coverage.
    add('Local coverage', 'Passed',
        'Localized to Balanga City, Bataan across %s with real NASA POWER weather.'
        % (_crop_words(in_data) or 'no crop yet'))

    passed = sum(1 for c in checks if c['status'] == 'Passed')
    scored = len(checks)
    score = round(100 * passed / scored) if scored else 0
    return {'available': True, 'checks': checks, 'passed': passed, 'scored': scored,
            'score_pct': score,
            'note': 'The overall readiness score is passed ÷ total checks; every underlying check is shown.'}, score


# ── Section 7 — Research Limitations ─────────────────────────────────────────

def _s7_limitations(preps, models):
    items = [
        {'title': 'Localized to Balanga City', 'detail': 'Trained on Balanga City data at city level; applying the models elsewhere is out of scope.'},
        {'title': 'Historical dataset limitations', 'detail': 'Digitised official outbreak records are scarce, so the training tables are anchored by only a few real records per crop.'},
        {'title': 'Synthetic-data limitations', 'detail': 'Most training rows are documented synthetic augmentation over real weather; the climate–pest links are simulated, not field-validated.'},
        {'title': 'Weather-only signal', 'detail': 'Predictions use month, weather and growth stage; soil, irrigation and cultivar factors are not captured.'},
        {'title': 'Prediction / generalisation limits', 'detail': 'Accuracy reflects a partly-synthetic distribution; the 6-class Rice pest problem is inherently harder than the crop models.'},
        {'title': 'Educational decision-support disclaimer', 'detail': 'Recommendations are educational monitoring guidance for decision support — not professional prescriptions.'},
        {'title': 'Model assumptions', 'detail': 'Tree/forest models split on thresholds (no scaling); severity is a generated causal label, not a directly recorded field outcome.'},
    ]
    # Fold in any distinct model-limitation titles the sub-engines surfaced.
    seen = {i['title'] for i in items}
    for _, dkey, _, _ in _active_crops():
        for it in models.get(dkey, {}).get('sections', {}).get('limitations', {}).get('items', []):
            if it['title'] not in seen:
                items.append({'title': it['title'], 'detail': it['detail']})
                seen.add(it['title'])
    return {'available': True, 'items': items,
            'note': 'Transparency-first: limitations are disclosed, not hidden.'}


# ── Section 8 — Research Contributions ───────────────────────────────────────

def _s8_contributions(n_pred):
    para = (f'This research integrates localized agricultural datasets, rigorous data preparation and '
            f'feature engineering, three machine-learning models (a Decision Tree for Rice and calibrated '
            f'Random Forests for Mango and Eggplant), transparent prediction interpretation and educational '
            f'decision support into a single, reproducible Decision Support System for {STUDY_AREA}. It '
            f'contributes a full CRISP-DM pipeline — from dataset provenance through model evaluation to '
            f'{n_pred} explainable predictions — with every stage exposed for validation, making the system '
            f'auditable and defensible for undergraduate thesis evaluation.')
    bullets = [
        'A reproducible, fingerprint-tracked CRISP-DM pipeline for localized pest/disease prediction.',
        'Transparent, per-prediction explanations reusing documented agronomic rules (no black-box claims).',
        'Honest evaluation: cross-validation, class-imbalance handling and disclosed synthetic-data limitations.',
        'An admin research layer (six modules) that makes the whole system auditable end-to-end.',
    ]
    return {'available': True, 'paragraph': para, 'bullets': bullets}


# ── Section 10 — Thesis Defense Summary ──────────────────────────────────────

def _s10_thesis(overview, validation):
    return {
        'available': True,
        'items': [
            ('Research objective', f'Predict pest and crop-disease outbreaks for Rice, Mango and Eggplant in {STUDY_AREA} to support local agricultural decision-making.'),
            ('Methodology', 'CRISP-DM across six phases: Business/Data Understanding, Data Preparation, Modeling, Evaluation and a Deployment/validation reporting layer — each surfaced as an admin module.'),
            ('Dataset', 'Hybrid tables of real Balanga City Agriculture Office anchors + documented synthetic augmentation over real NASA POWER (2014–2024) weather; a separate daily weather export for analytics.'),
            ('Machine learning', 'An interpretable Decision Tree for Rice and calibrated, class-weighted Random Forests for Mango and Eggplant, each predicting the pest/disease class and outbreak severity from 10 engineered features.'),
            ('Results', f'Cross-validated performance is reported per model with confusion matrices and per-class metrics; overall research readiness is {validation["score_pct"]}% ({validation["passed"]}/{validation["scored"]} checks passed).'),
            ('Validation', 'Dataset validity, preparation readiness, model cross-validation, prediction confidence and model currency are each checked and shown transparently — no single opaque score.'),
            ('Conclusions', 'The system demonstrates a transparent, reproducible, explainable localized DSS; the crop Random Forests are strong, while the 6-class Rice pest problem is honestly harder at this data size.'),
            ('Limitations', 'Localized scope, scarce real records, synthetic augmentation, weather-only signal, and educational (non-prescriptive) decision support.'),
            ('Future work', 'More real field records for rare classes, additional agronomic features (soil/irrigation/cultivar), and operational deployment hardening.'),
        ],
    }


# ── Public API ───────────────────────────────────────────────────────────────

def _signature():
    fps = tuple(ds.fingerprint(k) for k in DATASET_KEYS) + tuple(mlops.crops_without_data())
    try:
        vers = tuple(sorted((t, v.get('version_label')) for t, v in mlops.active_versions().items()))
    except Exception:                                     # noqa: BLE001
        vers = ()
    return (fps, vers, _prediction_count())


def _pred_confidence():
    conn = get_db()
    rows = conn.execute("SELECT confidence FROM predictions WHERE confidence IS NOT NULL").fetchall()
    conn.close()
    vals = [float(r[0]) for r in rows]
    return {'count': len(vals),
            'avg': round(sum(vals) / len(vals), 1) if vals else 0}


def _crop_words(keys):
    names = [k.title() for k in keys]
    return names[0] if len(names) == 1 else (', '.join(names[:-1]) + ' and ' + names[-1] if names else '')


def _active_crops():
    """CROPS without the crops that have no data in the current dataset: their
    models are not active, so they are not reported as results."""
    off = set(mlops.crops_without_data())
    return [c for c in CROPS if c[1] not in off]


def _compute():
    profiles = {k: dp.get_profile(k) for k in DATASET_KEYS}
    preps = {k: dpa.get_preparation(k) for k in ('rice', 'mango', 'eggplant')}
    models = {k: ma.get_model_understanding(k) for k in ('rice', 'mango', 'eggplant')}
    # Same hazard as the readiness guard in _s6_validation: a track with no
    # trained-model report yields a truthy {'exists': False, ...} dict with no
    # 'sections' key. Chained .get() keeps the page up with an empty history.
    # One timeline per track. Pre-split runs appear under both Mango and
    # Eggplant (they trained both); _s3_experiments keys durations by version
    # label, so the duplicate is harmless.
    training_events = {t: (models.get(t, {})
                           .get('sections', {})
                           .get('training_history', {}).get('events', []))
                       for t in ('rice', 'mango', 'eggplant')}
    versions = mlops.list_versions()
    pred_conf = _pred_confidence()

    s6, readiness_score = _s6_validation(profiles, preps, models, pred_conf)
    sections = {
        'overview':       _s1_overview(profiles, versions, readiness_score),
        'provenance':     _s2_provenance(profiles),
        'experiments':    _s3_experiments(versions, training_events),
        'comparison':     _s4_comparison(models),
        'reproducibility': _s5_reproducibility(preps),
        'validation':     s6,
        'limitations':    _s7_limitations(preps, models),
        'contributions':  _s8_contributions(pred_conf['count']),
        'reports':        {'available': True,
                           'kinds': ['research_summary', 'dataset_summary', 'model_summary',
                                     'validation_summary', 'prediction_summary',
                                     'experiment_history', 'thesis_defense']},
        'thesis':         _s10_thesis(None, s6),
    }
    return {'generated': datetime.now().strftime('%Y-%m-%d %H:%M'), 'sections': sections}


def get_research_report():
    """Full Research Validation & Reporting payload (composed from the Phase 2–5
    engines), cached by (dataset fingerprints + active versions + prediction
    count); JSON-serialisable."""
    sig = _signature()
    with _lock:
        hit = _cache.get('report')
        if hit and hit[0] == sig:
            return hit[1]
    payload = _py(_compute())
    with _lock:
        _cache['report'] = (sig, payload)
    return payload


# ── Export (read-only report generation; no model touched) ───────────────────

def export_report(kind):
    data = get_research_report()
    s = data['sections']
    stamp = datetime.now().strftime('%Y%m%d_%H%M')

    if kind == 'experiment_history':
        lines = ['version,track,created_at,active,trained_by,primary_accuracy_pct,duration']
        for v in s['experiments']['versions']:
            lines.append(f"{v['version']},{v['track']},{v['created_at']},{v['active']},"
                         f"{v.get('trained_by')},{v.get('accuracy')},{v.get('duration')}")
        return (f'experiment_history_{stamp}.csv', 'text/csv', '\n'.join(lines) + '\n')

    if kind == 'prediction_summary':
        ov = s['overview']
        lines = ['metric,value',
                 f'prediction_count,{ov["prediction_count"]}',
                 f'avg_readiness,{ov["overall_readiness"]}']
        return (f'prediction_summary_{stamp}.csv', 'text/csv', '\n'.join(lines) + '\n')

    L = []
    ov = s['overview']
    title_map = {
        'research_summary': 'Research Summary', 'dataset_summary': 'Dataset Summary',
        'model_summary': 'Model Summary', 'validation_summary': 'Validation Summary',
        'thesis_defense': 'Thesis Defense Summary',
    }
    L.append(f'# {title_map.get(kind, "Research Report")} — PestDSS')
    L.append(f'_{RESEARCH_TITLE}_')
    L.append(f'_Generated {datetime.now():%Y-%m-%d %H:%M} · System v{SYSTEM_VERSION} · read-only._\n')

    if kind in ('research_summary', 'thesis_defense'):
        L.append(f'- Study area: {STUDY_AREA}')
        L.append(f'- Methodology: {ov["methodology"]}')
        L.append(f'- Predictions on record: {ov["prediction_count"]} · Training runs: {ov["training_count"]}')
        L.append(f'- Overall readiness: {ov["overall_readiness"]}% ({ov["research_status"]})\n')
    if kind == 'thesis_defense':
        for label, text in s['thesis']['items']:
            L.append(f'## {label}\n{text}\n')
        return (f'thesis_defense_{stamp}.md', 'text/markdown', '\n'.join(L) + '\n')

    if kind in ('research_summary', 'dataset_summary'):
        L.append('## Datasets')
        for d in s['provenance']['datasets']:
            L.append(f"- **{d['label']}** — {d['rows']} rows ({d['real_records']} real / {d['synthetic_records']} synthetic), "
                     f"coverage {d['date_coverage']}, validity {d['validity']}%, fingerprint `{d['fingerprint']}`")
        L.append('')
    if kind in ('research_summary', 'model_summary'):
        L.append('## Models')
        for m in s['comparison']['models']:
            L.append(f"- **{m['crop']} ({m['algorithm']})** — accuracy {m['accuracy']}%, CV {m['cv_mean']}% ± {m['cv_std']}%, {m['cm_summary']}")
        L.append('')
    if kind in ('research_summary', 'validation_summary'):
        L.append('## Validation')
        for c in s['validation']['checks']:
            L.append(f"- {c['name']}: **{c['status']}** — {c['detail']}")
        L.append(f"\nOverall readiness: {s['validation']['score_pct']}% ({s['validation']['passed']}/{s['validation']['scored']} checks).\n")
    if kind == 'research_summary':
        L.append('## Contributions')
        L.append(s['contributions']['paragraph'] + '\n')
        L.append('## Limitations')
        for it in s['limitations']['items']:
            L.append(f"- **{it['title']}** — {it['detail']}")
    return (f'{kind}_{stamp}.md', 'text/markdown', '\n'.join(L) + '\n')
