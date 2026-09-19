"""Prediction transparency metadata — READ-ONLY, post-inference.

Answers, for a prediction that has ALREADY been computed: which engine produced
it, from which model version, against which dataset state, and — when the crop
models degraded to the rule-based expert system — why.

Deliberate sequencing (identical rationale to routes._build_weather_meta): every
value here is derived AFTER the predictor returned, from the result's own
backend tags plus the model registry. Nothing in this module is ever passed to a
model, so it is self-evident that it cannot influence a prediction.

Guarantees
  * 100% read-only. No training, no re-prediction, no writes to models/data/DB.
  * Nothing is hardcoded: the algorithm name is read from the ACTUAL loaded
    estimator class (so swapping a model changes the label automatically), the
    version comes from the model_versions registry, and the dataset state from
    the existing dataset↔model fingerprint comparison.
  * Nothing fails loudly: every field is computed defensively and falls back to
    None, which the template renders as "Unknown". The Predict page can never
    break because of transparency metadata.

REUSES, never duplicates: app.datasets.TRACK_OF (crop → model track),
app.model_analysis._MODEL_FILES (crop → model artifacts), app.mlops
(active_versions / model_status), predict_crops._CACHE (models already loaded by
the prediction that just ran).
"""
import os
import re

# Human status vocabulary for the dataset↔model comparison, keyed by the value
# mlops.model_status() already returns. Kept as keys (not sentences) so the
# template owns the wording and the i18n layer can translate it.
#
# 'removed' is deliberately its own key rather than an alias of 'stale'. A model
# whose training dataset was deleted is not "a dataset edit behind" — there is
# nothing to retrain from — and it must never be able to reach 'current'. Any
# status this map does NOT know falls through to None, which the card renders as
# "Unknown"; that is the safe direction, never "Current Version".
_DATASET_STATUS_KEYS = {
    'Active':           'current',
    'Needs Retraining': 'stale',
    'Dataset Removed':  'removed',
    'Training':         'training',
    'Training Failed':  'failed',
}

# Class-name suffixes that carry no information for a reader ("Random Forest
# Classifier" reads worse than "Random Forest").
_DROP_TOKENS = {'Classifier', 'Regressor', 'CV'}

# Derived algorithm STRINGS only, keyed by (artifact basename, mtime) so a
# retrain invalidates the entry. No model object is retained here.
_ALGO_CACHE = {}


# ── Algorithm name, read from the real estimator ─────────────────────────────

def _unwrap(estimator):
    """Return (inner_estimator, is_calibrated).

    The crop models are a CalibratedClassifierCV wrapping the actual forest, so
    the meaningful algorithm name is one level in. Detection is by the
    calibrator's own attribute rather than by class name, and the estimator is
    NEVER tested for truthiness — sklearn ensembles raise from __len__ when they
    are not fitted.
    """
    if not hasattr(estimator, 'calibrated_classifiers_'):
        return estimator, False
    inner = getattr(estimator, 'estimator', None)
    if inner is None:
        fitted = getattr(estimator, 'calibrated_classifiers_', None) or []
        inner = getattr(fitted[0], 'estimator', None) if len(fitted) else None
    return (inner if inner is not None else estimator), True


def _humanise(class_name):
    """'RandomForestClassifier' → 'Random Forest'. Generic CamelCase split, so a
    future model swap is described correctly without touching this file."""
    tokens = re.findall(r'[A-Z]+(?![a-z])|[A-Z][a-z0-9]*|\d+', class_name or '')
    words = [t for t in tokens if t not in _DROP_TOKENS]
    return ' '.join(words) if words else None


def _load_estimator(filename):
    """The estimator object for an artifact, preferring the copy the prediction
    that just ran already put in predict_crops' cache (the crop forests are
    ~10 MB — never load a second copy)."""
    try:
        import predict_crops                      # src/ is on sys.path via app.routes
        cached = predict_crops._CACHE.get(filename)
        if cached is not None:
            return cached
    except Exception:                              # noqa: BLE001
        pass
    import joblib
    from app import mlops
    return joblib.load(os.path.join(mlops.MODELS_DIR, filename))


def _algorithm_from_artifact(filename):
    """Display name of the algorithm inside `filename`, or None."""
    from app import mlops
    path = os.path.join(mlops.MODELS_DIR, filename)
    try:
        key = (filename, os.path.getmtime(path))
    except OSError:
        return None
    if key in _ALGO_CACHE:
        return _ALGO_CACHE[key]
    try:
        estimator, calibrated = _unwrap(_load_estimator(filename))
        name = _humanise(type(estimator).__name__)
        if name and calibrated:
            name += ' (probability-calibrated)'
    except Exception:                              # noqa: BLE001
        name = None
    _ALGO_CACHE[key] = name
    return name


def _primary_artifact(crop_key):
    """The model file that decides the outbreak class for a crop (the pest
    classifier), taken from the Model Understanding registry — not re-declared."""
    try:
        from app.model_analysis import _MODEL_FILES
        files = _MODEL_FILES.get(crop_key) or []
        return files[0] if files else None
    except Exception:                              # noqa: BLE001
        return None


def _severity_artifact(crop_key):
    """The model file that scores outbreak SEVERITY for a crop (the second
    artifact in the registry), or None. Used to surface a genuinely hybrid crop
    honestly — Rice pairs a Decision Tree pest model with a Random Forest severity
    model — without re-declaring the file layout."""
    try:
        from app.model_analysis import _MODEL_FILES
        files = _MODEL_FILES.get(crop_key) or []
        return files[1] if len(files) > 1 else None
    except Exception:                              # noqa: BLE001
        return None


# ── Single source of truth: per-track algorithm labels ───────────────────────

def track_algorithms(track):
    """Live algorithm names for a model track's two sub-models, read straight from
    the DEPLOYED estimators — the ONE resolver every metadata display should use.

    `track` is a crop/track key present in model_analysis._MODEL_FILES
    ('rice' | 'mango' | 'eggplant'). Because the names come from
    `_algorithm_from_artifact` (keyed by artifact mtime), a retrain that swaps a
    model automatically changes every label with no code change and no stale cache.

    Returns a dict; any field is None if it cannot be resolved, so callers keep a
    safe default:
        {
          'pest':     'Decision Tree',        # the outbreak-class classifier
          'severity': 'Random Forest',        # the severity classifier
          'headline': 'Decision Tree',        # == pest (names the crop's result)
          'combined': 'Decision Tree (pest) + Random Forest (severity)',
          'uniform':  False,                  # True when both sub-models match
        }
    When the two sub-models are the same algorithm (e.g. the crop Random Forests),
    `combined` collapses to that single name and `uniform` is True.
    """
    # Normalise each live name to its bare algorithm for display parity with the
    # rest of the app ("Random Forest (probability-calibrated)" → "Random Forest"),
    # reusing the same filter the Predict page applies. Lazy import avoids a
    # circular dependency (display_filters imports a constant from this module).
    try:
        from app.display_filters import algorithm_name as _clean
    except Exception:                              # noqa: BLE001
        _clean = lambda v: v                       # noqa: E731

    key = str(track or '').strip().lower()
    pest = severity = None
    pest_art = _primary_artifact(key)
    sev_art = _severity_artifact(key)
    if pest_art:
        pest = _clean(_algorithm_from_artifact(pest_art))
    if sev_art:
        severity = _clean(_algorithm_from_artifact(sev_art))

    uniform = bool(pest and severity and pest == severity)
    if pest and severity:
        combined = pest if uniform else f'{pest} (pest) + {severity} (severity)'
    else:
        combined = pest or severity           # whichever resolved, else None

    return {
        'pest':     pest,
        'severity': severity,
        'headline': pest or severity,
        'combined': combined,
        'uniform':  uniform,
    }


# ── Public entry point ───────────────────────────────────────────────────────

def build_prediction_details(result):
    """Transparency metadata for an ALREADY-COMPUTED prediction dict.

    Reads `is_ml` / `model_backend` / `method` / `fallback_reason` — the tags the
    predictors themselves attach (src/predict_crops.py, app/routes.py) — and
    resolves the live model version and dataset state for the crop's track.

    Every key may be None; callers render "Unknown" in that case.
    """
    result = result or {}
    weather = result.get('weather_meta') or {}
    details = {
        'is_ml':              _is_ml(result),
        'method':             None,
        'method_source':      None,
        # Per sub-model algorithms — populated only for a genuinely hybrid crop
        # (different pest vs severity estimators), so the card can name both
        # honestly. None for a uniform crop, which keeps its single method line.
        'method_pest':        None,
        'method_severity':    None,
        'model_version':      None,
        'model_version_kind': None,
        'model_trained':      None,
        'dataset_status_key': None,
        'fallback_reason':    (result.get('fallback_reason') or None),
        # Where the environmental values came from — read straight from the
        # provenance the weather layer already derived (routes._build_weather_meta).
        # Pre-fill provenance only; it is never a model feature.
        'weather_mode':       (weather.get('weather_mode') or None),
        'weather_source':     (weather.get('weather_source') or None),
    }

    crop_key = str(result.get('crop_type') or '').strip().lower() or None
    track = None
    try:
        from app import datasets as ds
        track = ds.TRACK_OF.get(crop_key)
    except Exception:                              # noqa: BLE001
        track = None
    details['model_track'] = track

    if not details['is_ml']:
        # Rule fallback: no model answered, so no version/dataset state applies.
        return details

    # Prediction Method — the real estimator first, the backend's own label second.
    artifact = _primary_artifact(crop_key)
    if artifact:
        algorithm = _algorithm_from_artifact(artifact)
        if algorithm:
            details['method'] = algorithm
            details['method_source'] = 'model'
    if not details['method'] and result.get('method'):
        details['method'] = result['method']
        details['method_source'] = 'metadata'

    # Surface the severity sub-model only when it genuinely differs from the pest
    # model (Rice: Decision Tree pest + Random Forest severity). A uniform crop
    # leaves these None and the card shows its single clean method line.
    sev_artifact = _severity_artifact(crop_key)
    if artifact and sev_artifact:
        sev_algo = _algorithm_from_artifact(sev_artifact)
        if sev_algo and details['method'] and sev_algo != details['method']:
            details['method_pest'] = details['method']
            details['method_severity'] = sev_algo

    # Model Version — the registry label, else the artifact actually on disk.
    #
    # resolve_active() rather than active_versions().get(track): a crop that has
    # not been retrained on its own since Mango and Eggplant were split is still
    # served by the legacy shared crops_v* version. That IS the deployed model,
    # so it is the right label -- but it must be declared as shared, never
    # presented as the crop's own ('legacy_shared', which the card renders with
    # a note).
    if track:
        try:
            from app import mlops
            active, is_legacy = mlops.resolve_active(track)
            if active and active.get('version_label'):
                details['model_version'] = active['version_label']
                details['model_version_kind'] = ('legacy_shared' if is_legacy
                                                 else 'version')
                details['model_trained'] = active.get('created_at')
        except Exception:                          # noqa: BLE001
            pass
    if not details['model_version'] and artifact:
        try:
            from app import mlops
            if os.path.exists(os.path.join(mlops.MODELS_DIR, artifact)):
                details['model_version'] = os.path.basename(artifact)
                details['model_version_kind'] = 'file'
        except Exception:                          # noqa: BLE001
            pass

    # Dataset Status — reuses the existing dataset↔model fingerprint comparison.
    if track:
        try:
            from app import mlops
            details['dataset_status_key'] = _DATASET_STATUS_KEYS.get(
                mlops.model_status(track))
        except Exception:                          # noqa: BLE001
            pass

    return details


# ── Prediction Review modal metadata (display only, PRE-submit) ──────────────
# The Predict page's confirmation modal needs two facts in the browser: which
# months are wet season, and the training envelope each crop was fitted on. Both
# already exist server-side — this helper only hands the SAME values to the page
# so the modal cannot drift from the rules the system actually applies:
#   * season boundary  → feature_engineering.WET_SEASON_START/END (the function
#     the pipeline itself calls is classify_season, built from these constants);
#   * training ranges  → ood_check (models/training_ranges.json), the identical
#     artifact, labels and units the POST-prediction out-of-range banner uses.
# Nothing here predicts, loads a model, or writes.

def prediction_review_meta():
    """Wet-season months + per-crop training ranges, for the review modal.

    Returns ``{'wet_months': [...], 'ranges': {crop: {feature: {...}}}}``.
    Degrades to empty structures if the artifacts are unavailable — the modal
    then simply omits the range check rather than failing.
    """
    meta = {'wet_months': [], 'ranges': {}}

    try:
        import feature_engineering as fe          # src/ is on sys.path via app.routes
        meta['wet_months'] = list(range(fe.WET_SEASON_START,
                                        fe.WET_SEASON_END + 1))
    except Exception:                             # noqa: BLE001
        pass

    try:
        import ood_check
        data = ood_check._load() or {}
        for crop, spec in (data.get('ranges') or {}).items():
            feats = {}
            for feat, rng in (spec.get('features') or {}).items():
                # Month is categorical 1–12 and is never flagged out-of-range,
                # exactly as ood_check.check_inputs skips it.
                if feat == 'Month':
                    continue
                lo, hi = rng.get('min'), rng.get('max')
                if lo is None or hi is None:
                    continue
                feats[feat] = {
                    'min': lo,
                    'max': hi,
                    'label': ood_check._LABELS.get(feat, feat),
                    'unit': ood_check._UNITS.get(feat, ''),
                }
            if feats:
                meta['ranges'][crop] = feats
    except Exception:                             # noqa: BLE001
        meta['ranges'] = {}

    return meta


def _is_ml(result):
    """Was this result produced by a model? Trusts the predictor's own `is_ml`
    tag; infers from `model_backend` when a caller predates it."""
    if 'is_ml' in result:
        return bool(result['is_ml'])
    backend = result.get('model_backend')
    if backend:
        return backend != 'rule_fallback'
    # Oldest contract: only Rice was ML and it carried no tags at all.
    return str(result.get('crop_type') or '') == 'Rice'
