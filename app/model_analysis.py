"""Model Understanding — read-only analysis engine (CRISP-DM Phase 4: Modeling).

Explains the project's EXISTING trained models: how each was built, why the
algorithm was chosen, how it was trained and evaluated, how reliable it is and
what it cannot do. It **reads** the metric reports the training pipeline already
produced and derives only the few breakdowns that are not stored (per-class
precision/recall/F1 from the saved confusion matrices, TP/FP/TN/FN, training
duration from the audit log, model file sizes). It NEVER trains, retrains, loads
or scores a model, recomputes an existing metric, or writes to models/data/DB.

Design guarantees (identical spirit to eda_analysis / data_preparation_analysis):
  * 100% READ-ONLY. Nothing is fabricated — every number is read from an existing
    artifact or derived from one (confusion matrix, audit timestamps).
  * Analysis engine separated from rendering: emits a JSON-serialisable dict;
    static/js/model_understanding_dashboard.js draws it.
  * REUSES, never duplicates: `app.mlops` (report loaders, versions, status,
    last-trained), `app.datasets`, `app.db` (read-only audit query),
    `app.eda_analysis._py` (JSON-safe), `rf_params.json` / `train_model` config.
  * No absolute filesystem paths are exposed (basenames only). Overfitting uses a
    cross-validation-vs-test proxy and discloses that training accuracy is not
    recorded by the pipeline.

Cached in-process keyed by the active model-version labels + primary model-file
mtimes, so a retrain invalidates it automatically.
"""
import json
import os
import threading
from datetime import datetime

from app import datasets as ds
from app import mlops
from app.db import get_db
from app.eda_analysis import _py
from src import paths as P

MODELS_DIR = mlops.MODELS_DIR
SEV_LABELS = ['Low', 'Moderate', 'High']

# Which model track + report each crop uses, and the class-label sources.
TRACKS = {
    'rice':     {'label': 'Rice', 'algorithm': 'Decision Tree', 'model_track': 'rice',
                 'report': 'evaluation_results.json', 'flat': True},
    # Mango and Eggplant are independent tracks. `report` names the crop's OWN
    # report; _compute reads through mlops.crop_report(), which falls back to
    # the legacy combined report while a crop has not been retrained on its own.
    'mango':    {'label': 'Mango', 'algorithm': 'Random Forest', 'model_track': 'mango',
                 'report': P.CROP_REPORT_FILE['mango'], 'flat': False},
    'eggplant': {'label': 'Eggplant', 'algorithm': 'Random Forest', 'model_track': 'eggplant',
                 'report': P.CROP_REPORT_FILE['eggplant'], 'flat': False},
}

# Files that make up each crop's on-disk model (for the "model size" figure).
_MODEL_FILES = {
    'rice':     ['pest_model.pkl', 'severity_model.pkl', 'pest_categories.pkl',
                 'feature_cols.pkl'],
    'mango':    ['mango_pest_rf.pkl', 'mango_severity_rf.pkl', 'mango_pest_categories.pkl'],
    'eggplant': ['eggplant_pest_rf.pkl', 'eggplant_severity_rf.pkl', 'eggplant_pest_categories.pkl'],
}

# The audit action whose Start/Finish pair times each track's training run.
#: The label every training run before the Mango/Eggplant split was logged
#: under. Retired as a task, kept as a lookup key: those audit rows are history.
_LEGACY_CROPS_ACTION = 'Train Mango & Eggplant Models (Random Forest)'

_TRAIN_ACTION = {
    # Must stay byte-identical to mlops.TASKS[...]['label'] — the training-events
    # timeline pairs audit rows on this exact action string. The per-crop labels
    # are READ from mlops.TASKS rather than restated, so they cannot drift.
    'rice':     'Train Rice Model (Decision Tree + Random Forest)',
    'mango':    mlops.TASKS['train_mango']['label'],
    'eggplant': mlops.TASKS['train_eggplant']['label'],
    'crops':    _LEGACY_CROPS_ACTION,                     # legacy, never logged again
}

# Retired labels that named the SAME training action in earlier releases.
# Audit rows are immutable historical records, so renaming a task label orphans
# every run logged before the rename. These aliases widen the read-only audit
# *lookup* only: new runs still log mlops.TASKS[...]['label'] verbatim, and
# nothing here changes task names, the audit format or version history.
_TRAIN_ACTION_ALIASES = {
    # §22.12 promoted Rice severity to Random Forest and renamed the task; runs
    # before that rename were logged as "Train Rice Model (Decision Tree)".
    'rice':  ['Train Rice Model (Decision Tree)'],
    # Every run before the split trained BOTH crops, so it belongs in BOTH
    # crops' timelines. _s12_training_history labels those rows as shared.
    'mango':    [_LEGACY_CROPS_ACTION],
    'eggplant': [_LEGACY_CROPS_ACTION],
    'crops': [],
}


def _train_action_labels(model_track):
    """Current action label first, then retired aliases (historical lookup only)."""
    current = _TRAIN_ACTION.get(model_track)
    if not current:
        return []
    labels = [current]
    for alias in _TRAIN_ACTION_ALIASES.get(model_track, ()):
        if alias not in labels:
            labels.append(alias)
    return labels

_lock = threading.Lock()
_cache = {}


# ── Helpers ──────────────────────────────────────────────────────────────────

def _human_bytes(n):
    n = float(n)
    for unit in ('B', 'KB', 'MB', 'GB'):
        if n < 1024 or unit == 'GB':
            return f'{n:.1f} {unit}'
        n /= 1024
    return f'{n:.1f} GB'


def _model_size(track):
    total = 0
    for name in _MODEL_FILES[track]:
        p = os.path.join(MODELS_DIR, name)
        if os.path.exists(p):
            total += os.path.getsize(p)
    return total


def _pest_labels(track, report):
    if track == 'rice':
        try:
            import joblib
            return list(joblib.load(os.path.join(MODELS_DIR, 'pest_categories.pkl')))
        except Exception:                                 # noqa: BLE001
            return [str(i) for i in range(len(report.get('pest_model', {}).get('confusion_matrix', [])))]
    return list(report.get('pest_classes', []))


def _submodel(report, track, kind):
    """Return the raw sub-model report dict (kind ∈ 'pest'|'severity')."""
    if track == 'rice':
        return report.get(f'{kind}_model', {})
    return report.get(f'{kind}_model', {})


# ── Per-class metrics derived from a stored confusion matrix ─────────────────

def _per_class_from_cm(cm, labels):
    """precision/recall/F1/support + TP/FP/TN/FN per class, and macro/weighted
    averages — all derived from the ALREADY-STORED confusion matrix (no model is
    run). cm[i][j] = true class i predicted as j."""
    n = len(cm)
    total = sum(sum(row) for row in cm)
    col_sum = [sum(cm[i][j] for i in range(n)) for j in range(n)]
    rows = []
    macro = {'precision': 0.0, 'recall': 0.0, 'f1': 0.0}
    weighted = {'precision': 0.0, 'recall': 0.0, 'f1': 0.0}
    for i in range(n):
        tp = cm[i][i]
        support = sum(cm[i])              # true instances of class i
        fp = col_sum[i] - tp
        fn = support - tp
        tn = total - tp - fp - fn
        prec = tp / col_sum[i] if col_sum[i] else 0.0
        rec = tp / support if support else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
        rows.append({
            'label': labels[i] if i < len(labels) else str(i),
            'precision': round(prec, 4), 'recall': round(rec, 4),
            'f1': round(f1, 4), 'support': int(support),
            'tp': int(tp), 'fp': int(fp), 'fn': int(fn), 'tn': int(tn),
        })
        for key, val in (('precision', prec), ('recall', rec), ('f1', f1)):
            macro[key] += val
            weighted[key] += val * support
    macro = {k: round(v / n, 4) for k, v in macro.items()} if n else macro
    weighted = ({k: round(v / total, 4) for k, v in weighted.items()}
                if total else weighted)
    return rows, macro, weighted


# ── Section builders ─────────────────────────────────────────────────────────

def _track_algos(track):
    """Live per-sub-model algorithm names for `track`, from the single source of
    truth (model_metadata.track_algorithms → the deployed estimators). Lazy import
    avoids a circular dependency. Always returns the resolver's dict shape; on any
    failure the fields are None and callers fall back to the static TRACKS label."""
    try:
        from app import model_metadata
        return model_metadata.track_algorithms(track)
    except Exception:                                     # noqa: BLE001
        return {'pest': None, 'severity': None, 'headline': None,
                'combined': None, 'uniform': False}


def _versions_for(model_track):
    """The track's own version rows, then -- for a per-crop track -- the legacy
    shared crops_v* rows, which ARE part of that crop's history. Each row gains
    `shared` so a page can label the pre-split ones honestly."""
    legacy = mlops.LEGACY_TRACK_OF.get(model_track)
    out = []
    for v in mlops.list_versions():
        if v['track'] == model_track:
            out.append(dict(v, shared=False))
        elif legacy and v['track'] == legacy:
            out.append(dict(v, shared=True))
    return out


def _s1_overview(track, cfg, report, ta):
    model_track = cfg['model_track']
    versions = _versions_for(model_track)
    resolved, is_legacy = mlops.resolve_active(model_track)
    # resolve_active() returns the slim active_versions() row; the overview also
    # needs trained_by, so take the full history row carrying the same label.
    active = (next((v for v in versions
                    if v['version_label'] == resolved['version_label']), resolved)
              if resolved else None)
    previous = next((v for v in versions
                     if not v['active']
                     and (not active or v['version_label'] != active['version_label'])),
                    None)
    n_records = None
    if track == 'rice':
        n_records = ds.get_meta('rice')['records']
    else:
        n_records = report.get('n_rows')
    return {
        'available': True,
        'algorithm': _track_algos(track)['combined'] or cfg['algorithm'],
        'purpose': (f"Predict the {cfg['label']} pest/disease class and outbreak "
                    "severity from month, weather and growth-stage features."),
        'training_dataset': ds.DATASETS[track]['label'] if track in ds.DATASETS else cfg['label'],
        'training_records': n_records,
        'training_date': (active['created_at'] if active else
                          mlops.last_trained().get(model_track)),
        'model_version': active['version_label'] if active else None,
        'previous_version': previous['version_label'] if previous else None,
        'status': mlops.model_status(model_track),
        'trained_by': active.get('trained_by') if active else None,
        'model_size': _human_bytes(_model_size(track)),
        'training_duration': ta.get('duration'),
        'n_versions': len(versions),
        'model_track_note': (
            ('Served by the shared Mango & Eggplant version %s, from before the '
             'two crops were split. Train %s to give it an independent version.'
             % (active['version_label'], cfg['label']))
            if active and is_legacy else None),
    }


ALGO_INFO = {
    'Decision Tree': {
        'why': ('A single Decision Tree was chosen for Rice because the Rice table is '
                'small and the thesis prioritises an interpretable, fully auditable '
                'decision path a Municipal Agriculture Office can inspect and defend.'),
        'advantages': ['Fully interpretable — the exact split path can be read and explained',
                       'No feature scaling required (threshold splits)',
                       'Fast to train and to predict',
                       'Handles the mixed numeric/ordinal features directly'],
        'limitations': ['Higher variance — a single tree can change with small data changes',
                        'Can overfit without a depth limit (bounded here at max_depth 5–6)',
                        'Weaker on the rarest, hardest multi-class boundaries'],
        'interpretability': 'Very high — a human can trace every prediction to its splits.',
        'suitable_when': 'Small, well-understood tabular data where transparency outweighs a marginal accuracy gain.',
    },
    'Random Forest': {
        'why': ('A Random Forest was chosen for Mango and Eggplant because their tables '
                'are larger and multi-class, and the ensemble of bootstrapped trees gives '
                'more stable, better-calibrated probabilities than a single tree, while '
                'class_weight="balanced" respects the natural class imbalance.'),
        'advantages': ['Lower variance than one tree (averaging many bootstrapped trees)',
                       'Strong multi-class accuracy on the larger crop tables',
                       'Built-in feature-importance; class_weight="balanced" handles imbalance',
                       'Probabilities further improved by sigmoid calibration'],
        'limitations': ['Less directly interpretable than one tree (an ensemble)',
                        'Larger on disk and slower to predict than a single tree',
                        'Importance can be diluted across correlated features'],
        'interpretability': 'Moderate — importances and partial paths, but not one readable tree.',
        'suitable_when': 'Larger multi-class tabular data where stability and calibrated probabilities matter.',
    },
}


def _s2_why(track, cfg):
    """Why-this-algorithm rationale. For a uniform track this is the single
    ALGO_INFO entry; for a hybrid track (Rice: Decision Tree pest + Random Forest
    severity) it composes BOTH rationales, labelled by sub-model, in the same JSON
    shape the renderer already expects (no JS change needed)."""
    algos = _track_algos(track)
    pest, sev = algos['pest'], algos['severity']

    # Uniform (or unresolved) → single rationale, keyed by the live combined name
    # with a fallback to the static label.
    if algos['uniform'] or not (pest and sev):
        name = algos['combined'] or cfg['algorithm']
        info = ALGO_INFO.get(name) or ALGO_INFO.get(cfg['algorithm'], {})
        return {'available': True, 'algorithm': name, **info}

    # Hybrid → merge the two algorithm rationales, each prefixed by its sub-model.
    p = ALGO_INFO.get(pest, {})
    s = ALGO_INFO.get(sev, {})

    def _prefixed(role, algo, items):
        return [f'{role} ({algo}): {x}' for x in (items or [])]

    return {
        'available': True,
        'algorithm': algos['combined'],
        'why': (f"Rice pairs two models, each chosen for its sub-task on this "
                f"dataset. The pest classifier is a {pest} — the transparent, fully "
                f"auditable choice the evaluation favoured for the multi-class pest "
                f"problem. The severity model is a {sev} — the ensemble won severity "
                f"on both held-out accuracy and cross-validation, with comparable or "
                f"lower variance."),
        'advantages': (_prefixed('Pest', pest, p.get('advantages'))
                       + _prefixed('Severity', sev, s.get('advantages'))),
        'limitations': (_prefixed('Pest', pest, p.get('limitations'))
                        + _prefixed('Severity', sev, s.get('limitations'))),
        'interpretability': (f"Pest ({pest}): {p.get('interpretability', '')} "
                             f"Severity ({sev}): {s.get('interpretability', '')}").strip(),
        'suitable_when': (f"Pest ({pest}): {p.get('suitable_when', '')} "
                          f"Severity ({sev}): {s.get('suitable_when', '')}").strip(),
    }


def _dt_config(kind):
    # Documented from src/train_model.py (production Decision Tree constants).
    return {
        'criterion': 'gini (default)',
        'max_depth': 6 if kind == 'pest' else 5,
        'min_samples_split': 4,
        'min_samples_leaf': 2,
        'random_state': 42,
        'class_weight': 'None (production DT)',
    }


def _rf_config():
    try:
        with open(os.path.join(MODELS_DIR, 'rf_params.json')) as f:
            return json.load(f)
    except Exception:                                     # noqa: BLE001
        return {}


def _s3_config(track, cfg, report):
    is_rice = track == 'rice'
    features = report.get('feature_cols') or [
        'Month', 'temp', 'tempmax', 'tempmin', 'humidity', 'rainfall',
        'temp_range', 'humidity_risk', 'season', 'growth_stage_enc']
    common = {
        'available': True,
        'train_test_split': '80% train / 20% test (stratified)',
        'random_state': 42,
        'cv_folds': 5,
        'cv_strategy': 'StratifiedKFold (shuffle=True, random_state=42)',
        'features': features,
        'n_features': len(features),
        'engineered_features': ['temp_range', 'humidity_risk', 'season', 'growth_stage_enc'],
        'targets': (['pest_label', 'severity'] if is_rice else ['Pest (encoded)', 'severity']),
        'source_module': 'src/train_model.py' if is_rice else 'src/train_crop_rf.py',
    }
    if is_rice:
        # Hybrid by evaluation: the pest classifier stays a Decision Tree, the
        # severity model is a Random Forest (see models/model_comparison.json).
        common['algorithm'] = 'Decision Tree (pest) + Random Forest (severity)'
        common['hyperparameters'] = {'pest_model': _dt_config('pest'),
                                     'severity_model': _rf_config()}
        common['calibration'] = None
    else:
        rf = _rf_config()
        common['algorithm'] = 'Random Forest'
        common['hyperparameters'] = {'both_models': rf}
        cal = report.get('pest_model', {}).get('calibration', {})
        common['calibration'] = (f"CalibratedClassifierCV (method='{cal.get('method')}', cv=5)"
                                 if cal else 'CalibratedClassifierCV (sigmoid, cv=5)')
    return common


def _s4_pipeline():
    stages = ['Prepared Dataset', 'Feature Engineering', 'Training', 'Cross-Validation',
              'Evaluation', 'Model Version', 'Prediction']
    return {'available': True, 'stages': stages, 'active_index': 5,
            'note': 'The active model is the most recent versioned artifact; predictions consume it.'}


def _fi(sub):
    fi = sorted(sub.get('feature_importance', []),
                key=lambda d: d.get('importance', 0), reverse=True)
    return [{'feature': d['feature'], 'importance': round(float(d['importance']), 4)}
            for d in fi]


def _s5_importance(report, track):
    algos = _track_algos(track)
    algo_by_kind = {'pest': algos['pest'], 'severity': algos['severity']}
    out = {}
    for kind in ('pest', 'severity'):
        sub = _submodel(report, track, kind)
        fi = _fi(sub)
        if fi:
            out[kind] = {'features': fi, 'top': fi[0]['feature'] if fi else None,
                         'least': fi[-1]['feature'] if fi else None,
                         'algorithm': algo_by_kind.get(kind)}
    return {'available': bool(out), 'models': out,
            'note': 'Importance is the tree/forest impurity-decrease attributed to each feature — an observed model property, not proof of real-world causation.'}


def _s6_confusion(report, track, pest_labels):
    out = {}
    label_map = {'pest': pest_labels, 'severity': SEV_LABELS}
    for kind in ('pest', 'severity'):
        sub = _submodel(report, track, kind)
        cm = sub.get('confusion_matrix')
        if not cm:
            continue
        labels = label_map[kind]
        rows, _macro, _weighted = _per_class_from_cm(cm, labels)
        out[kind] = {'labels': labels, 'matrix': cm,
                     'per_class': [{'label': r['label'], 'tp': r['tp'], 'fp': r['fp'],
                                    'fn': r['fn'], 'tn': r['tn']} for r in rows]}
    return {'available': bool(out), 'models': out,
            'note': 'Rows = true class, columns = predicted class. The diagonal is correct predictions; per-class TP/FP/TN/FN are derived from this matrix.'}


def _s7_performance(report, track, pest_labels):
    out = {}
    label_map = {'pest': pest_labels, 'severity': SEV_LABELS}
    for kind in ('pest', 'severity'):
        sub = _submodel(report, track, kind)
        cm = sub.get('confusion_matrix')
        if not cm:
            continue
        per_class, macro, weighted = _per_class_from_cm(cm, label_map[kind])
        out[kind] = {
            'accuracy': round(float(sub.get('accuracy', 0)), 4),
            'precision_weighted': round(float(sub.get('precision', weighted['precision'])), 4),
            'recall_weighted': round(float(sub.get('recall', weighted['recall'])), 4),
            'f1_weighted': round(float(sub.get('f1_score', weighted['f1'])), 4),
            'macro': macro,
            'weighted': weighted,
            'per_class': per_class,
            'n_classes': len(cm),
        }
    return {'available': bool(out), 'models': out,
            'glossary': {
                'accuracy': 'Share of all predictions that were correct.',
                'precision': 'Of the cases the model flagged as a class, how many truly were.',
                'recall': 'Of the true cases of a class, how many the model caught.',
                'f1': 'Harmonic mean of precision and recall (balances the two).',
                'macro': 'Unweighted mean across classes (treats every class equally).',
                'weighted': 'Mean across classes weighted by how many samples each has.'}}


def _s8_cv(report, track):
    out = {}
    for kind in ('pest', 'severity'):
        sub = _submodel(report, track, kind)
        cv = sub.get('cross_validation', {})
        if not cv or not cv.get('fold_scores'):
            continue
        out[kind] = {
            'n_folds': cv.get('n_folds', len(cv['fold_scores'])),
            'fold_scores': [round(float(s), 4) for s in cv['fold_scores']],
            'mean': round(float(cv.get('mean_accuracy', 0)), 4),
            'std': round(float(cv.get('std', 0)), 4),
            'ci_95_low': (round(float(cv['ci_95_low']), 4) if 'ci_95_low' in cv else None),
            'ci_95_high': (round(float(cv['ci_95_high']), 4) if 'ci_95_high' in cv else None),
            'strategy': cv.get('strategy', 'StratifiedKFold, 5-fold'),
        }
    return {'available': bool(out), 'models': out,
            'note': 'Cross-validation trains and tests on several data splits, so the reported mean ± standard deviation reflects how the model is expected to generalise, not luck from one split.'}


def _s9_overfitting(report, track):
    out = {}
    for kind in ('pest', 'severity'):
        sub = _submodel(report, track, kind)
        cv = sub.get('cross_validation', {})
        test_acc = sub.get('accuracy')
        cv_mean = cv.get('mean_accuracy')
        cv_std = cv.get('std')
        if test_acc is None or cv_mean is None:
            continue
        gap = round(float(test_acc) - float(cv_mean), 4)
        # Classification from the CV-vs-test proxy (train accuracy is not stored).
        if gap > 0.12:
            verdict, why = ('Test split looks optimistic', 'The held-out test accuracy is well above the cross-validation mean, so this single split is flattering; trust the CV mean.')
        elif float(cv_mean) < 0.55 and float(test_acc) < 0.55:
            verdict, why = ('Possible underfitting / hard problem', 'Both test and CV accuracy are modest — the classes are genuinely hard to separate at this data size, not an overfit.')
        elif abs(gap) <= 0.07 and float(cv_std) <= 0.08:
            verdict, why = ('Healthy generalisation', 'Test accuracy sits close to the cross-validation mean with low fold variance.')
        else:
            verdict, why = ('Watch fold variance', 'The gap or the fold-to-fold variance is moderate; interpret the single test number with the CV spread in mind.')
        out[kind] = {'test_accuracy': round(float(test_acc), 4),
                     'cv_mean': round(float(cv_mean), 4), 'cv_std': round(float(cv_std), 4),
                     'gap': gap, 'verdict': verdict, 'explanation': why}
    return {'available': bool(out), 'models': out,
            'disclosure': 'Training accuracy is not recorded by the pipeline, so this uses a cross-validation-vs-test proxy rather than a train-vs-test gap.'}


COMPARISON_FIGS = [
    ('fig1_pest_metrics.png', 'Pest models — accuracy / precision / recall / F1'),
    ('fig2_severity_metrics.png', 'Severity models — accuracy / precision / recall / F1'),
    ('fig3_cv_comparison.png', 'Cross-validation comparison'),
    ('fig4_pest_feature_importance.png', 'Pest feature importance'),
    ('fig5_severity_feature_importance.png', 'Severity feature importance'),
    ('fig6_pest_confusion_matrices.png', 'Pest confusion matrices'),
    ('fig7_severity_confusion_matrices.png', 'Severity confusion matrices'),
]


def _s10_comparison(track):
    if track != 'rice':
        # Crops have no stored head-to-head; surface RF calibration honestly.
        report = mlops.crop_report(track).get(track, {})
        cal = {}
        for kind in ('pest', 'severity'):
            c = report.get(f'{kind}_model', {}).get('calibration')
            if c:
                cal[kind] = c
        return {'available': True, 'kind': 'crops', 'calibration': cal,
                'note': ('No head-to-head algorithm comparison is stored for the crop '
                         'Random Forests. Probability calibration (sigmoid) was applied; '
                         'the before/after log-loss and Brier scores show the improvement.')}
    mc = mlops._load_json('model_comparison.json')
    if not mc:
        return {'available': False, 'reason': 'No comparison report found.'}
    comp = {}
    for kind in ('pest', 'severity'):
        block = mc.get(f'{kind}_model', {})
        models = []
        for key in ('decision_tree', 'decision_tree_balanced', 'random_forest'):
            m = block.get(key)
            if not m:
                continue
            cv = m.get('cross_validation', {})
            models.append({
                'name': mc.get('models_compared', {}).get(key, key),
                'accuracy': round(float(m.get('accuracy', 0)), 4),
                'f1': round(float(m.get('f1_score', 0)), 4),
                'cv_mean': round(float(cv.get('mean_accuracy', 0)), 4),
                'cv_std': round(float(cv.get('std', 0)), 4),
            })
        comp[kind] = {'models': models, 'recommendation': block.get('recommendation')}
    figs = [{'name': n, 'caption': c} for n, c in COMPARISON_FIGS
            if os.path.exists(os.path.join(mlops.BASE_DIR, 'comparison_output', n))]
    return {'available': True, 'kind': 'rice', 'comparison': comp, 'figures': figs,
            'note': mc.get('note')}


def _s11_versions(cfg):
    model_track = cfg['model_track']
    out = []
    for v in _versions_for(model_track):
        fp = v.get('dataset_fingerprint')
        try:
            fp_map = json.loads(fp) if fp else {}
        except (json.JSONDecodeError, TypeError):
            fp_map = {}
        out.append({
            'version': v['version_label'], 'created_at': v['created_at'],
            'active': bool(v['active']), 'trained_by': v.get('trained_by'),
            'fingerprint': fp_map, 'metrics': v.get('metrics', {}),
            # Pre-split version that trained Mango and Eggplant together.
            'shared': v.get('shared', False),
        })
    return {'available': bool(out), 'track': model_track, 'versions': out}


def _train_events(model_track):
    """Read-only pairing of ML Task Start/Finish audit rows for a track."""
    labels = _train_action_labels(model_track)
    if not labels:
        return []
    current, retired = labels[0], set(labels[1:])
    actions = []
    for lab in labels:
        actions += [f'ML Task Start: {lab}', f'ML Task Finish: {lab}']
    conn = get_db()
    rows = conn.execute(
        'SELECT created_at, username, action, status, details FROM audit_log '
        'WHERE action IN (%s) ORDER BY id ASC' % ','.join('?' * len(actions)),
        actions).fetchall()
    conn.close()
    events, pending = [], None
    for r in rows:
        r = dict(r)
        if r['action'].startswith('ML Task Start: '):
            pending = r
        elif r['action'].startswith('ML Task Finish: '):
            dur = None
            if pending:
                try:
                    t0 = datetime.strptime(pending['created_at'], '%Y-%m-%d %H:%M:%S')
                    t1 = datetime.strptime(r['created_at'], '%Y-%m-%d %H:%M:%S')
                    dur = f'{(t1 - t0).total_seconds():.0f}s'
                except (ValueError, TypeError):
                    dur = None
            logged_as = r['action'].split('ML Task Finish: ', 1)[1]
            events.append({'started': pending['created_at'] if pending else None,
                           'finished': r['created_at'], 'by': r['username'],
                           'status': r['status'], 'details': r['details'], 'duration': dur,
                           # Display-only provenance: which label the audit row carries.
                           'logged_as': logged_as,
                           'legacy_label': logged_as if logged_as in retired else None})
            pending = None
    events.reverse()
    return events


def _s12_training_history(cfg):
    events = _train_events(cfg['model_track'])
    note = ('Reconstructed from the audit log (ML Task Start → Finish); duration is the '
            'wall-clock time between them.')
    legacy = sorted({e['legacy_label'] for e in events if e.get('legacy_label')})
    if legacy:
        note += (' Runs logged under this track\'s earlier task name (' +
                 ', '.join(f'"{L}"' for L in legacy) +
                 ') are included — the audit rows are unchanged; only the lookup '
                 'recognises the retired name.')
    if _LEGACY_CROPS_ACTION in legacy:
        note += (' Those runs trained Mango and Eggplant together, before the two '
                 'crops were split, so each appears in both crops\' histories.')
    return {'available': bool(events), 'events': events, 'note': note,
            'current_action': _TRAIN_ACTION.get(cfg['model_track']),
            'legacy_actions': legacy}


def _s13_limitations(track, report):
    items = []
    if track == 'rice':
        n = ds.get_meta('rice')['records']
    else:
        n = report.get('n_rows')
    if n and n < 700:
        items.append({'title': 'Modest dataset size',
                      'detail': f'{n} training rows — small for machine learning; metrics are indicative and would sharpen with more field data.'})
    # Class imbalance from the pest class counts (crops) or CM support (rice).
    counts = report.get('pest_class_counts')
    if counts:
        vals = [v for v in counts.values() if v]
        if vals and max(vals) / min(vals) >= 3:
            items.append({'title': 'Class imbalance',
                          'detail': f'Pest classes range from {max(vals)} down to {min(vals)} records; class_weight="balanced" mitigates but does not remove this.'})
    else:
        pm = report.get('pest_model', {})
        supports = [sum(row) for row in pm.get('confusion_matrix', [])]
        if supports and max(supports) / max(min(supports), 1) >= 3:
            items.append({'title': 'Class imbalance',
                          'detail': 'Some pest classes have far fewer test samples than others, so their per-class metrics are noisier.'})
    real = report.get('n_real_anchors')
    if real is not None and n:
        items.append({'title': 'Hybrid synthetic + real data',
                      'detail': f'Only {real} of {n} rows are real Balanga anchors; the rest are documented synthetic augmentation over real NASA POWER weather, so accuracy reflects a simulated-agronomy distribution.'})
    items.append({'title': 'Generalisation scope',
                  'detail': 'Trained on Balanga City data at city level (no barangay, soil or irrigation features); applying it elsewhere is out of scope.'})
    items.append({'title': 'Weather-only signal',
                  'detail': 'Predictions rely on month, weather and growth stage; agronomic drivers not captured cannot be reflected.'})
    return {'available': True, 'items': items}


def _s14_insights(report, track, pest_labels):
    items = []
    # Most influential feature (pest model).
    pfi = _fi(_submodel(report, track, 'pest'))
    if pfi:
        items.append(f'The most influential feature for the {TRACKS[track]["label"]} pest model is "{pfi[0]["feature"]}", followed by "{pfi[1]["feature"]}" — consistent with weather-driven pest pressure.')
    # Strongest / weakest class by recall (pest model).
    pm = _submodel(report, track, 'pest')
    if pm.get('confusion_matrix'):
        rows, _macro, _w = _per_class_from_cm(pm['confusion_matrix'], pest_labels)
        rows_supported = [r for r in rows if r['support'] > 0]
        if rows_supported:
            best = max(rows_supported, key=lambda r: r['recall'])
            worst = min(rows_supported, key=lambda r: r['recall'])
            items.append(f'The model recognises "{best["label"]}" most reliably (recall {best["recall"]:.0%}) and struggles most with "{worst["label"]}" (recall {worst["recall"]:.0%}), which is the priority for more data.')
    # Reliability read.
    cv = pm.get('cross_validation', {})
    if cv.get('mean_accuracy') is not None:
        items.append(f'Cross-validated pest accuracy is {cv["mean_accuracy"]:.0%} ± {cv.get("std", 0):.0%}; the severity model is stronger, reflecting an easier 3-class target than the multi-class pest problem.')
    algos = _track_algos(track)
    if not algos['uniform'] and algos['pest'] and algos['severity']:
        items.append(f'Algorithms are chosen per sub-task: the pest classifier is '
                     f'a {algos["pest"]} (interpretable single tree for the small, '
                     f'transparency-first Rice table), while the severity model is a '
                     f'{algos["severity"]} (a stable ensemble that won severity on '
                     f'cross-validation).')
    else:
        algo = algos['combined'] or TRACKS[track]['algorithm']
        items.append(f'{algo} suits this track: ' + ('an interpretable single tree for the small, transparency-first Rice table.' if algo == 'Decision Tree' else 'a stable, calibrated ensemble for the larger multi-class crop tables.'))
    items.append('Improvement opportunities: more real field records for the rarest classes, and additional agronomic features (soil, irrigation, cultivar).')
    return {'available': True, 'items': items}


def _s16_help():
    return {'available': True, 'terms': [
        ('Accuracy', 'The share of all predictions that were correct. Can look high when one class dominates.'),
        ('Precision', 'When the model predicts a class, how often it is right. High precision = few false alarms.'),
        ('Recall', 'Of all the real cases of a class, how many the model caught. High recall = few misses.'),
        ('F1 score', 'The harmonic mean of precision and recall — a single balanced score.'),
        ('Cross-validation', 'Training and testing on several rotated data splits to estimate real-world performance, not just one lucky split.'),
        ('Confusion matrix', 'A grid of true vs predicted classes; the diagonal is correct, off-diagonal cells are the mistakes.'),
        ('Decision Tree', 'A single flowchart of yes/no feature splits — very interpretable, but higher variance.'),
        ('Random Forest', 'Many decision trees trained on bootstrapped samples and averaged — more stable and accurate, less directly readable.'),
        ('Feature importance', 'How much each input feature reduced the model’s error — which inputs the model relies on most.'),
        ('Overfitting', 'When a model memorises its training data and generalises poorly (great on train, weaker on new data).'),
        ('Underfitting', 'When a model is too simple (or the problem too hard for the data) and does poorly even on training patterns.'),
        ('Calibration', 'Adjusting a model’s probabilities so a "70% chance" really means about 70% — measured by log-loss / Brier score.'),
    ]}


# ── Public API ───────────────────────────────────────────────────────────────

def _signature():
    try:
        versions = tuple(sorted((t, v.get('version_label'))
                                for t, v in mlops.active_versions().items()))
    except Exception:                                     # noqa: BLE001
        versions = ()
    mtimes = []
    for name in ('pest_model.pkl', 'mango_pest_rf.pkl', 'eggplant_pest_rf.pkl',
                 'evaluation_results.json', P.LEGACY_CROP_REPORT_FILE,
                 P.CROP_REPORT_FILE['mango'], P.CROP_REPORT_FILE['eggplant']):
        p = os.path.join(MODELS_DIR, name)
        mtimes.append(os.path.getmtime(p) if os.path.exists(p) else 0)
    return (versions, tuple(mtimes), tuple(mlops.crops_without_data()))


def _compute(track):
    cfg = TRACKS[track]
    if track in mlops.crops_without_data():
        crop = track.title()
        return {'exists': False, 'track': track, 'no_data': True,
                'error': ('There is no %s data in the current dataset, so no %s '
                          'model is active. Import a dataset that includes %s '
                          'rows.' % (crop, crop, crop))}
    full = (mlops._load_json(cfg['report']) if cfg['flat']
            else mlops.crop_report(track))
    report = full if cfg['flat'] else full.get(track, {})
    if not report:
        return {'exists': False, 'track': track,
                'error': 'No trained-model report found for this track.'}
    pest_labels = _pest_labels(track, report)
    ta = {}
    events = _train_events(cfg['model_track'])
    if events:
        ta['duration'] = events[0].get('duration')

    sections = {
        'overview':     _s1_overview(track, cfg, report, ta),
        'why':          _s2_why(track, cfg),
        'config':       _s3_config(track, cfg, report),
        'pipeline':     _s4_pipeline(),
        'importance':   _s5_importance(report, track),
        'confusion':    _s6_confusion(report, track, pest_labels),
        'performance':  _s7_performance(report, track, pest_labels),
        'cross_validation': _s8_cv(report, track),
        'overfitting':  _s9_overfitting(report, track),
        'comparison':   _s10_comparison(track),
        'versions':     _s11_versions(cfg),
        'training_history': _s12_training_history(cfg),
        'limitations':  _s13_limitations(track, report),
        'insights':     _s14_insights(report, track, pest_labels),
        'export':       {'available': True, 'kinds': ['summary', 'evaluation', 'training', 'metrics_csv']},
        'help':         _s16_help(),
    }
    return {
        'exists': True,
        'track': track,
        'label': cfg['label'],
        'algorithm': _track_algos(track)['combined'] or cfg['algorithm'],
        'sub_models': ['pest', 'severity'],
        'sections': sections,
    }


def get_model_understanding(track):
    """Full Model Understanding payload for one model track (rice|mango|eggplant),
    cached by active versions + model-file mtimes; JSON-serialisable."""
    if track not in TRACKS:
        raise KeyError(track)
    sig = _signature()
    with _lock:
        hit = _cache.get(track)
        if hit and hit[0] == sig:
            return hit[1]
    payload = _py(_compute(track))
    with _lock:
        _cache[track] = (sig, payload)
    return payload


# ── Export (read-only report generation; no model touched) ───────────────────

def _fmt_pct(v):
    return f'{float(v) * 100:.1f}%' if isinstance(v, (int, float)) else '—'


def export_report(track, kind):
    """Return (filename, mimetype, text) for a downloadable report generated from
    the already-computed payload. Never regenerates a model."""
    data = get_model_understanding(track)
    if not data.get('exists'):
        return None
    s = data['sections']
    label = data['label']
    stamp = datetime.now().strftime('%Y%m%d_%H%M')

    if kind == 'metrics_csv':
        lines = ['track,sub_model,class,precision,recall,f1,support']
        for km in ('pest', 'severity'):
            perf = s['performance']['models'].get(km, {})
            for r in perf.get('per_class', []):
                lines.append(f"{track},{km},{r['label']},{r['precision']},{r['recall']},{r['f1']},{r['support']}")
        return (f'{track}_metrics_{stamp}.csv', 'text/csv', '\n'.join(lines) + '\n')

    L = [f'# {label} Model — {kind.title()} Report',
         f'_Generated {datetime.now():%Y-%m-%d %H:%M} — read-only; no model was retrained._', '']
    ov = s['overview']
    if kind in ('summary', 'evaluation'):
        L += [f'- Algorithm: **{ov["algorithm"]}**',
              f'- Training dataset: {ov["training_dataset"]} ({ov["training_records"]} records)',
              f'- Active version: {ov["model_version"]} · status: {ov["status"]}',
              f'- Trained: {ov["training_date"]} by {ov["trained_by"]} · duration {ov["training_duration"] or "—"}',
              f'- Model size: {ov["model_size"]}', '']
    if kind in ('summary', 'evaluation'):
        L.append('## Performance')
        for km in ('pest', 'severity'):
            perf = s['performance']['models'].get(km, {})
            if not perf:
                continue
            L.append(f'### {km.title()} model — accuracy {_fmt_pct(perf.get("accuracy"))}')
            L.append('| Class | Precision | Recall | F1 | Support |')
            L.append('|---|---|---|---|---|')
            for r in perf.get('per_class', []):
                L.append(f"| {r['label']} | {_fmt_pct(r['precision'])} | {_fmt_pct(r['recall'])} | {_fmt_pct(r['f1'])} | {r['support']} |")
            cv = s['cross_validation']['models'].get(km, {})
            if cv:
                L.append(f"\nCross-validation: mean {_fmt_pct(cv['mean'])} ± {_fmt_pct(cv['std'])} ({cv['n_folds']}-fold).")
            L.append('')
    if kind == 'training':
        L.append('## Training history')
        for e in s['training_history']['events']:
            tag = f" · logged as \"{e['legacy_label']}\"" if e.get('legacy_label') else ''
            L.append(f"- {e['finished']} · {e['status']} · {e.get('duration') or '—'} · by {e['by']} · {e['details']}{tag}")
        L.append('\n## Configuration')
        cfg = s['config']
        L.append(f"- Split: {cfg['train_test_split']} · CV: {cfg['cv_folds']}-fold · features: {cfg['n_features']}")
        L.append(f"- Hyperparameters: `{json.dumps(cfg['hyperparameters'])}`")
    if kind in ('summary', 'evaluation'):
        L.append('## Limitations')
        for it in s['limitations']['items']:
            L.append(f"- **{it['title']}** — {it['detail']}")
    return (f'{track}_{kind}_{stamp}.md', 'text/markdown', '\n'.join(L) + '\n')
