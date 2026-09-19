"""Prediction Intelligence — read-only analysis engine (CRISP-DM Phase 5: Evaluation).

Answers "why did the model predict this?" for the predictions ALREADY stored in
the ``predictions`` table. It turns a recorded ML output into a transparent,
explainable decision-support view: a plain-language explanation, feature
contribution, confidence interpretation, similar historical records, educational
recommendations, reliability, lineage and research notes.

Design guarantees (identical spirit to eda_analysis / model_analysis):
  * 100% READ-ONLY and STRICTLY ADDITIVE. It NEVER trains, re-runs the model
    (no ``model.predict``, no ``.pkl`` load), modifies a prediction/dataset/model,
    or writes to the database (the export route logs one audit row by design).
  * It explains the STORED prediction outputs — nothing is re-computed by a model
    and nothing is fabricated (no invented SHAP/LIME).
  * Analysis engine separated from rendering: emits a JSON-serialisable dict;
    static/js/prediction_intelligence_dashboard.js draws it.
  * REUSES, never duplicates: the project's own pure explanation/advice
    generators (``predict`` / ``rule_based``), the stored model metric reports
    (via ``mlops`` and the Phase-4 ``model_analysis``), the prepared training
    tables (``datasets.read_df``) and the JSON-safe helper (``eda_analysis._py``).
  * No absolute filesystem paths are exposed.

Cached in-process keyed by (prediction id + dataset fingerprints + active model
versions): the prediction row is immutable, but a retrain / dataset change
refreshes the reliability and similar-records context.
"""
import math
import os
import threading

import numpy as np
import pandas as pd

from app import datasets as ds
from app import dataset_validation as dv
from app import mlops
from app.db import get_db
from app.eda_analysis import _py, MONTH_ABBR

# src/ is on sys.path (dataset_validation ensures it). Reuse the project's own
# pure explanation / advice generators — imported, never re-implemented.
import predict as _rice_predict                          # noqa: E402
import rule_based as _rb                                 # noqa: E402

RISK_STYLE = {'Low': 'success', 'Moderate': 'warning', 'High': 'danger'}
SEV_TO_INT = {'Low': 0, 'Moderate': 1, 'High': 2}

# Crop → (dataset key, model track). Every crop is its own independent track.
# The 'algorithm' here is a FALLBACK only — the live label is resolved from the
# deployed estimators via _live_algorithm() so a retrain/model-swap is reflected.
CROP_MAP = {
    'Rice':     {'dataset': 'rice',     'track': 'rice',     'algorithm': 'Decision Tree'},
    'Mango':    {'dataset': 'mango',    'track': 'mango',    'algorithm': 'Random Forest'},
    'Eggplant': {'dataset': 'eggplant', 'track': 'eggplant', 'algorithm': 'Random Forest'},
}


def _live_algorithm(cfg):
    """The crop's live algorithm label from the single source of truth
    (model_metadata.track_algorithms over the DEPLOYED estimators). For Rice this
    is the hybrid 'Decision Tree (pest) + Random Forest (severity)'; for the crops
    'Random Forest'. Falls back to the static CROP_MAP label on any failure."""
    try:
        from app import model_metadata
        return (model_metadata.track_algorithms(cfg['dataset'])['combined']
                or cfg['algorithm'])
    except Exception:                                     # noqa: BLE001
        return cfg['algorithm']

# Features shared between a stored prediction and the prepared training tables,
# used for the nearest-neighbour "similar records" search.
SIM_FEATURES = ['temp', 'tempmax', 'tempmin', 'humidity', 'rainfall', 'Month',
                'growth_stage_enc']

_lock = threading.Lock()
_cache = {}

#: How many times each crop's cached payloads have been cleared.
#:
#: Keyed by crop name, plus the key ``None`` counting unscoped ("everything")
#: clears. Bumped by app.cache_invalidation, always while holding `_lock`.
#:
#: WHY THIS EXISTS
#: ---------------
#: get_prediction_intelligence() computes OUTSIDE the lock — it has to, because
#: `_compute` is slow and a non-reentrant lock held across it would serialise
#: every reader. That leaves a window in which a reader can read a row, an
#: administrator can delete that row and invalidate the cache, and the reader
#: can then write its now-stale payload into the just-cleared cache. The
#: invalidation did nothing wrong; it simply ran before the write it needed to
#: beat. The result is a deleted prediction still rendering in full, after an
#: audit row has already recorded the clear as successful.
#:
#: Comparing this counter across the computation closes that: a payload
#: computed before a clear of its crop is still returned to the one in-flight
#: request that asked for it (that request read live data and cannot be
#: retracted), but it is never CACHED, so no later request can see it.
#:
#: Per crop, not global, on purpose: a global counter would also stop
#: concurrent reads of every OTHER crop from caching during a clear, quietly
#: turning cached pages into uncached ones.
_cleared = {}


def _crop_key(crop):
    """Normalised counter key: casefolded, or None for an unscoped clear.

    Matches how app.cache_invalidation selects entries to drop (casefolded), so
    a clear issued as 'rice' bumps the same counter a payload recorded as
    'Rice' is checked against. Keying on the raw string would clear the cache
    but leave the counter untouched, and the race would stay open for exactly
    the case-mismatched calls the clear path goes out of its way to support.
    """
    return None if crop is None else str(crop).casefold()


def _note_cleared(crop):
    """Record that `crop`'s payloads were cleared (None = an unscoped clear).

    MUST be called with `_lock` held — app.cache_invalidation calls it from
    inside the same critical section in which it empties the cache, so the bump
    and the clear are seen together by any reader.
    """
    key = _crop_key(crop)
    _cleared[key] = _cleared.get(key, 0) + 1


def _may_cache(crop, before):
    """True when no clear has landed for `crop` since `before` was taken.

    Checks the unscoped counter as well, so a full clear also suppresses the
    write for a crop that has no counter of its own yet.
    """
    key = _crop_key(crop)
    return (_cleared.get(key, 0) == before.get(key, 0)
            and _cleared.get(None, 0) == before.get(None, 0))


# ── Row access ───────────────────────────────────────────────────────────────

def _row(pid):
    conn = get_db()
    r = conn.execute("SELECT * FROM predictions WHERE id = ?", (pid,)).fetchone()
    conn.close()
    return dict(r) if r else None


def list_predictions(q=None, limit=100):
    """Recent predictions for the selector (read-only). Optional case-insensitive
    filter on crop / pest / barangay."""
    conn = get_db()
    sql = ("SELECT id, created_at, crop_type, barangay, month, predicted_pest, "
           "severity, confidence, predicted_by FROM predictions")
    params = ()
    if q:
        like = f'%{q.strip().lower()}%'
        sql += (" WHERE lower(crop_type) LIKE ? OR lower(predicted_pest) LIKE ? "
                "OR lower(barangay) LIKE ?")
        params = (like, like, like)
    sql += " ORDER BY id DESC LIMIT ?"
    params += (int(limit),)
    rows = [dict(r) for r in conn.execute(sql, params).fetchall()]
    conn.close()
    for r in rows:
        r['month_name'] = MONTH_ABBR[r['month']] if r.get('month') and 1 <= r['month'] <= 12 else '—'
    return {'predictions': rows, 'count': len(rows)}


# Why a stored prediction can no longer be reproduced from the live dataset,
# keyed by mlops.dataset_state. Both cases mean "this view explains the
# prediction AS RECORDED", but they are not the same fact and must not share a
# sentence.
_STALE_NOTE = {
    'changed': ('The training dataset for this crop has changed since this '
                'prediction was recorded — a newer model may now give a different '
                'result. This view explains the prediction AS RECORDED.'),
    'missing': ('The training dataset for this crop has since been removed from '
                'the system, so this prediction can no longer be checked against '
                'the data it came from. This view explains the prediction AS '
                'RECORDED.'),
}


# ── Section 1 — Prediction Summary ───────────────────────────────────────────

def _s1_summary(row, cfg):
    track = cfg['track']
    # resolve_active: a crop not yet retrained on its own is still served by the
    # legacy shared version -- the right answer, declared as such.
    active, active_is_legacy = mlops.resolve_active(track)
    dkey = cfg['dataset']
    fp = ds.fingerprint(dkey)
    # Staleness: has the crop's model/dataset changed since this prediction?
    # The state, not the boolean, because a dataset that was REMOVED cannot be
    # described as one that "has changed" — see mlops.dataset_state.
    try:
        dstate = mlops.dataset_state(dkey)
    except Exception:                                     # noqa: BLE001
        dstate = 'unverified'
    matches = {'current': True, 'unverified': None}.get(dstate, False)
    return {
        'available': True,
        'crop': row['crop_type'],
        'barangay': row['barangay'],
        'prediction_date': row['created_at'],
        'predicted_by': row.get('predicted_by') or '—',
        'predicted_pest': row['predicted_pest'],
        'severity': row['severity'],
        'risk_style': RISK_STYLE.get(row['severity'], 'secondary'),
        'confidence': row.get('confidence'),
        'algorithm': _live_algorithm(cfg),
        'model_track': track,
        'model_version': active['version_label'] if active else None,
        'model_version_shared': bool(active and active_is_legacy),
        'model_trained': active['created_at'] if active else None,
        'dataset': ds.DATASETS[dkey]['label'],
        'dataset_fingerprint': fp,
        'target': 'Pest / Disease class + Severity',
        'stale': (matches is False),
        'stale_note': (_STALE_NOTE.get(dstate) if matches is False else None),
    }


# ── Section 2 — Prediction Explanation (reuse pure generators) ───────────────

def _explanation_bullets(row):
    crop = row['crop_type']
    m = int(row['month']); t = float(row['temp']); tx = float(row['tempmax'])
    tn = float(row['tempmin']); h = float(row['humidity'])
    rain = float(row['rainfall']); gs = row['growth_stage']
    pest = row['predicted_pest']; sev = row['severity']
    try:
        if crop == 'Rice':
            return list(_rice_predict._build_explanation(m, t, tx, tn, h, rain, gs, pest, sev))
        if crop == 'Mango':
            return list(_rb._build_mango_explanation(m, t, h, gs, pest, sev))
        if crop == 'Eggplant':
            return list(_rb._build_eggplant_explanation(m, t, h, gs, sev, pest))
    except Exception:                                     # noqa: BLE001
        return []
    return []


def _seasonal_context(row):
    crop = row['crop_type']; pest = row['predicted_pest']
    if crop == 'Rice':
        return _rice_predict.PEST_SEASONAL_CONTEXT.get(pest, '')
    if crop == 'Mango':
        return _rb._MANGO_SEASONAL_CONTEXT.get(pest, '')
    if crop == 'Eggplant':
        return _rb._EGGPLANT_SEASONAL_CONTEXT.get(pest, '')
    return ''


def _s2_explanation(row):
    bullets = _explanation_bullets(row)
    return {
        'available': bool(bullets),
        'bullets': bullets,
        'seasonal_context': _seasonal_context(row),
        'note': ('These explanations are generated by the project\'s own documented '
                 'agronomic rules from the recorded inputs — they describe why these '
                 'conditions favour the predicted outbreak, not a per-sample SHAP/LIME '
                 'attribution.'),
    }


# ── Section 3 — Feature Contribution (global importance × this prediction) ───

def _feature_importance(cfg, kind='pest'):
    track = cfg['track']
    if track == 'rice':
        rep = mlops._load_json('evaluation_results.json').get(f'{kind}_model', {})
    else:
        rep = (mlops.crop_report(cfg['dataset'])
               .get(cfg['dataset'], {}).get(f'{kind}_model', {}))
    fi = sorted(rep.get('feature_importance', []),
                key=lambda d: d.get('importance', 0), reverse=True)
    return [{'feature': d['feature'], 'importance': round(float(d['importance']), 4)}
            for d in fi]


def _s3_contribution(row, cfg):
    # This prediction's actual feature values (for annotation/context only).
    ctx = {
        'Month': int(row['month']), 'temp': float(row['temp']),
        'tempmax': float(row['tempmax']), 'tempmin': float(row['tempmin']),
        'humidity': float(row['humidity']), 'rainfall': float(row['rainfall']),
        'temp_range': round(float(row['tempmax']) - float(row['tempmin']), 1),
    }
    # humidity_risk / season are engineered; compute their labels read-only.
    hr = 2 if row['humidity'] >= 85 else (1 if row['humidity'] >= 70 else 0)
    ctx['humidity_risk'] = ['Low', 'Moderate', 'High'][hr]
    ctx['season'] = 'Wet (Jun–Nov)' if 6 <= int(row['month']) <= 11 else 'Dry (Dec–May)'
    ctx['growth_stage_enc'] = row['growth_stage']
    pest_fi = _feature_importance(cfg, 'pest')
    sev_fi = _feature_importance(cfg, 'severity')
    return {
        'available': bool(pest_fi or sev_fi),
        'pest_importance': pest_fi,
        'severity_importance': sev_fi,
        'context': ctx,
        'note': ('Bars show the trained model\'s GLOBAL feature importance; the values '
                 'beside them are this prediction\'s actual inputs. This is importance × '
                 'context, not a per-prediction attribution.'),
    }


# ── Section 4 — Prediction Confidence ────────────────────────────────────────

def _ood_flags(row, cfg):
    """Which inputs fall outside the crop's recorded training envelope
    (training_ranges.json). Read-only OOD reliability signal."""
    tr = mlops._load_json('training_ranges.json').get('ranges', {}).get(row['crop_type'], {})
    feats = tr.get('features', {})
    out = []
    for f in ('temp', 'tempmax', 'tempmin', 'humidity', 'rainfall', 'Month'):
        rng = feats.get(f)
        val = row.get('month' if f == 'Month' else f)
        if rng and val is not None:
            lo, hi = rng.get('min'), rng.get('max')
            if lo is not None and hi is not None and not (lo <= float(val) <= hi):
                out.append({'feature': f, 'value': float(val), 'min': lo, 'max': hi})
    return out


def _s4_confidence(row, cfg):
    conf = row.get('confidence')
    if conf is None:
        band, interp = 'Unknown', 'No confidence was recorded for this prediction.'
    elif conf >= 85:
        band, interp = 'High', ('The model was strongly decided on this class. High confidence '
                                'reflects a clear signal in the inputs, not certainty of the field outcome.')
    elif conf >= 60:
        band, interp = 'Moderate', ('The model favoured this class but with meaningful competition '
                                    'from others — treat as a leading indicator and confirm in the field.')
    else:
        band, interp = 'Low', ('The model was uncertain; several classes were plausible. Rely on '
                               'field scouting before acting on this prediction.')
    ood = _ood_flags(row, cfg)
    return {
        'available': True,
        'confidence': conf,
        'band': band,
        'interpretation': interp,
        'ood': ood,
        'ood_note': ('One or more inputs fall outside the range the model was trained on, '
                     'so this prediction is an extrapolation — lower its weight.' if ood else
                     'All inputs fall within the model\'s training range.'),
        'reliability_note': ('Confidence is the model\'s own probability for the chosen class; '
                             'it does not measure real-world accuracy, which is reported separately '
                             'under Prediction Reliability.'),
    }


# ── Section 5 — Similar Historical Records (nearest-neighbour) ───────────────

def _prepared_frame(dkey):
    df = ds.read_df(dkey)
    for c in SIM_FEATURES:
        if c in df.columns:
            df[c] = pd.to_numeric(df[c], errors='coerce')
    return df


def _s5_similar(row, cfg, k=8):
    dkey = cfg['dataset']
    try:
        df = _prepared_frame(dkey)
    except Exception:                                     # noqa: BLE001
        return {'available': False, 'reason': 'Training data not available.'}
    cols = [c for c in SIM_FEATURES if c in df.columns]
    sub = df.dropna(subset=cols).copy()
    if len(sub) == 0:
        return {'available': False, 'reason': 'No comparable rows.'}
    # Query vector from the stored prediction (growth stage encoded per crop).
    stage_map = dv.STAGE_MAP_OF.get(dkey, {})
    query = {
        'temp': float(row['temp']), 'tempmax': float(row['tempmax']),
        'tempmin': float(row['tempmin']), 'humidity': float(row['humidity']),
        'rainfall': float(row['rainfall']), 'Month': float(row['month']),
        'growth_stage_enc': float(stage_map.get(row['growth_stage'], 0)),
    }
    # Normalise each feature by its std so no single scale dominates.
    stds = {c: (sub[c].std() or 1.0) for c in cols}
    dist = np.zeros(len(sub))
    for c in cols:
        dist += ((sub[c].values - query[c]) / stds[c]) ** 2
    dist = np.sqrt(dist)
    sub['_dist'] = dist
    dmax = float(dist.max()) or 1.0
    nearest = sub.nsmallest(k, '_dist')
    rows = []
    for _, r in nearest.iterrows():
        rows.append({
            'year': int(r['Year']) if 'Year' in r and pd.notna(r['Year']) else None,
            'pest': r.get('Pest'),
            'severity': ['Low', 'Moderate', 'High'][int(r['severity'])] if 'severity' in r and pd.notna(r['severity']) and str(r['severity']).strip() != '' else None,
            'temp': round(float(r['temp']), 1) if pd.notna(r.get('temp')) else None,
            'humidity': round(float(r['humidity']), 1) if pd.notna(r.get('humidity')) else None,
            'rainfall': round(float(r['rainfall']), 1) if pd.notna(r.get('rainfall')) else None,
            'growth_stage': r.get('Growth_Stage'),
            'similarity': round(100 * (1 - r['_dist'] / dmax), 1),
        })
    # How often the neighbours' pest matches the prediction (agreement).
    match = sum(1 for x in rows if x['pest'] == row['predicted_pest'])
    return {
        'available': True, 'records': rows, 'k': len(rows),
        'agreement': f'{match}/{len(rows)}',
        'note': ('Nearest-neighbour over the prepared training table by normalised weather / '
                 'month / growth-stage distance. Similarity is illustrative (the training data is '
                 'partly synthetic); it is not field-proven ground truth.'),
    }


# ── Section 6 — Decision Support (educational) ───────────────────────────────

def _advice(row):
    crop = row['crop_type']; pest = row['predicted_pest']; sev = row['severity']
    try:
        if crop == 'Rice':
            return _rice_predict._get_pest_advice(pest, sev)
        if crop == 'Mango':
            return _rb._MANGO_PEST_ADVICE.get(pest, {}).get(sev, '')
        if crop == 'Eggplant':
            return _rb._EGGPLANT_PEST_ADVICE.get(pest, {}).get(sev, '')
    except Exception:                                     # noqa: BLE001
        return ''
    return ''


def _s6_decision(row):
    sev = row['severity']
    base = ['Scout the affected fields and confirm the prediction against actual symptoms.',
            'Observe humidity and moisture — the strongest driver of outbreak pressure here.']
    if sev == 'High':
        base = ['Increase monitoring frequency immediately (daily field checks).',
                'Inspect the affected crop closely for early symptoms of the predicted class.',
                'Coordinate with the Balanga City Agriculture Office before any treatment.',
                'Schedule a follow-up inspection within the week.'] + base
    elif sev == 'Moderate':
        base = ['Raise monitoring frequency and prepare traps/controls.',
                'Coordinate with the Agriculture Office if symptoms appear.'] + base
    else:
        base = ['Maintain routine monitoring; conditions are currently lower-risk.'] + base
    return {
        'available': True,
        'pest': row['predicted_pest'], 'severity': sev,
        'risk_style': RISK_STYLE.get(sev, 'secondary'),
        'recommendations': base,
        'expert_guidance': _advice(row),
        'disclaimer': ('These are EDUCATIONAL monitoring suggestions for decision support — not a '
                       'professional prescription. Always confirm with field observation and the '
                       'Municipal Agriculture Office before acting.'),
    }


# ── Section 7 — Prediction Reliability (reuse Phase-4 model metrics) ──────────

def _s7_reliability(cfg):
    try:
        from app import model_analysis
        mu = model_analysis.get_model_understanding(cfg['dataset'])
        secs = mu.get('sections', {})
    except Exception:                                     # noqa: BLE001
        return {'available': False, 'reason': 'Model metrics unavailable.'}
    perf = secs.get('performance', {}).get('models', {})
    cv = secs.get('cross_validation', {}).get('models', {})
    over = secs.get('overfitting', {}).get('models', {})
    out = {'available': True, 'algorithm': _live_algorithm(cfg), 'models': {}}
    for kind in ('pest', 'severity'):
        p = perf.get(kind, {}); c = cv.get(kind, {}); o = over.get(kind, {})
        if not p and not c:
            continue
        out['models'][kind] = {
            'accuracy': p.get('accuracy'),
            'cv_mean': c.get('mean'), 'cv_std': c.get('std'),
            'verdict': o.get('verdict'),
        }
    out['limitations'] = [it['title'] + ' — ' + it['detail']
                          for it in secs.get('limitations', {}).get('items', [])][:4]
    ov = secs.get('overview', {})
    out['model_version'] = ov.get('model_version')
    out['note'] = ('Reliability figures are the crop model\'s cross-validated performance from '
                   'the Model Understanding module — how the model behaves in general, not a '
                   'guarantee for this single prediction.')
    return out


# ── Section 8 — Prediction Lineage ───────────────────────────────────────────

def _s8_lineage(row, cfg, s1):
    return {
        'available': True,
        'stages': ['Input (recorded)', 'Cleaning / Validation', 'Feature Engineering',
                   f'{_live_algorithm(cfg)} Model', 'Prediction', 'Decision Support'],
        'model_version': s1.get('model_version'),
        'dataset_fingerprint': s1.get('dataset_fingerprint'),
        'note': 'The recorded inputs flowed through the same shared feature transforms the model was trained on, then the active model produced this prediction.',
    }


# ── Section 9 — Research Notes ───────────────────────────────────────────────

def _s9_research(row, cfg, s1):
    conf = row.get('confidence')
    conf_txt = f'{conf:.0f}% recorded confidence' if conf is not None else 'unrecorded confidence'
    stale = ' Note: the crop\'s dataset has since changed, so a current model may differ.' if s1.get('stale') else ''
    para = (f'This prediction of {row["predicted_pest"]} ({row["severity"]} severity, {conf_txt}) for '
            f'{row["crop_type"]} in {row["barangay"]} was produced by the {_live_algorithm(cfg)} model '
            f'(version {s1.get("model_version") or "—"}) from the recorded environmental inputs, using '
            f'the same prepared-dataset feature pipeline described in Phases 3–4. Results are intended '
            f'to support agricultural decision-making and should always be interpreted together with '
            f'field observations and the Municipal Agriculture Office\'s guidance.{stale}')
    return {'available': True, 'paragraph': para}


# ── Public API ───────────────────────────────────────────────────────────────

def _signature(pid):
    fps = tuple(ds.fingerprint(k) for k in ('rice', 'mango', 'eggplant'))
    try:
        vers = tuple(sorted((t, v.get('version_label'))
                            for t, v in mlops.active_versions().items()))
    except Exception:                                     # noqa: BLE001
        vers = ()
    return (pid, fps, vers)


def _compute(pid):
    row = _row(pid)
    if not row:
        return {'exists': False, 'id': pid, 'error': 'Prediction not found.'}
    cfg = CROP_MAP.get(row['crop_type'])
    if not cfg:
        return {'exists': False, 'id': pid,
                'error': f'Unsupported crop "{row["crop_type"]}".'}
    s1 = _s1_summary(row, cfg)
    sections = {
        'summary':      s1,
        'explanation':  _s2_explanation(row),
        'contribution': _s3_contribution(row, cfg),
        'confidence':   _s4_confidence(row, cfg),
        'similar':      _s5_similar(row, cfg),
        'decision':     _s6_decision(row),
        'reliability':  _s7_reliability(cfg),
        'lineage':      _s8_lineage(row, cfg, s1),
        'research':     _s9_research(row, cfg, s1),
        'export':       {'available': True, 'kinds': ['report', 'csv']},
    }
    return {
        'exists': True,
        'id': pid,
        'prediction': {'crop': row['crop_type'], 'pest': row['predicted_pest'],
                       'severity': row['severity'], 'date': row['created_at'],
                       'barangay': row['barangay']},
        'sections': sections,
    }


def get_prediction_intelligence(pid):
    """Full Prediction Intelligence payload for one stored prediction, cached by
    (id + dataset fingerprints + active model versions); JSON-serialisable.

    CACHE ENTRY SHAPE: ``{pid: (signature, crop, payload)}``.

    The crop is stored alongside the payload so a prediction ROW change can be
    invalidated per crop. It cannot be recovered any other way at invalidation
    time: the signature does not carry it, and by the time rows are deleted the
    database can no longer say which crop a pid belonged to. It is read from the
    payload HERE, in the module that defines that payload's shape, rather than
    by the invalidator — a cross-module reader digging into `_compute`'s return
    value would silently stop matching if that shape ever changed, which is the
    stale-cache bug this exists to prevent.

    `crop` is None for a payload with ``exists: False`` (a missing pid, or a
    crop outside CROP_MAP). A crop-scoped clear leaves those alone; they already
    report the prediction as absent.

    LOCKING: `_lock` is non-reentrant. It is held only around the dict read and
    the dict write — never across `_signature()` (file I/O + a DB read) or
    `_compute()` (the whole analysis). Anything that clears this cache must
    keep that property; see app.cache_invalidation.
    """
    sig = _signature(pid)
    with _lock:
        hit = _cache.get(pid)
        if hit and hit[0] == sig:
            return hit[2]
        cleared_before = dict(_cleared)
    payload = _py(_compute(pid))
    crop = (payload.get('prediction') or {}).get('crop')
    with _lock:
        # Skip the write when this crop was cleared while we were computing —
        # see the note on `_cleared`. The caller still gets `payload`; it read
        # live data and cannot be retracted. Nothing after it sees this row.
        if _may_cache(crop, cleared_before):
            _cache[pid] = (sig, crop, payload)
    return payload


# ── Export (read-only report generation; no model touched) ───────────────────

def export_report(pid, kind):
    data = get_prediction_intelligence(pid)
    if not data.get('exists'):
        return None
    s = data['sections']
    su = s['summary']
    from datetime import datetime
    stamp = datetime.now().strftime('%Y%m%d_%H%M')

    if kind == 'csv':
        lines = ['field,value',
                 f'id,{pid}', f'crop,{su["crop"]}', f'barangay,{su["barangay"]}',
                 f'date,{su["prediction_date"]}', f'predicted_pest,{su["predicted_pest"]}',
                 f'severity,{su["severity"]}', f'confidence,{su.get("confidence")}',
                 f'model_version,{su.get("model_version")}']
        lines.append('')
        lines.append('similar_year,similar_pest,similar_severity,similarity_pct')
        for r in s['similar'].get('records', []):
            lines.append(f'{r.get("year")},{r.get("pest")},{r.get("severity")},{r.get("similarity")}')
        return (f'prediction_{pid}_{stamp}.csv', 'text/csv', '\n'.join(lines) + '\n')

    L = [f'# Prediction Intelligence Report — #{pid}',
         f'_Generated {datetime.now():%Y-%m-%d %H:%M} — read-only; no model was re-run._', '',
         '## Summary',
         f'- Crop: **{su["crop"]}** · Barangay: {su["barangay"]}',
         f'- Predicted: **{su["predicted_pest"]}** · Severity: **{su["severity"]}** · Confidence: {su.get("confidence")}%',
         f'- Model: {su["algorithm"]} (version {su.get("model_version") or "—"}) · Dataset: {su["dataset"]}',
         f'- Recorded: {su["prediction_date"]} by {su.get("predicted_by")}', '']
    if su.get('stale'):
        L.append(f'> ⚠ {su["stale_note"]}\n')
    L.append('## Why this prediction')
    for b in s['explanation'].get('bullets', []):
        L.append(f'- {b}')
    L.append('\n## Recommendations (educational)')
    for r in s['decision'].get('recommendations', []):
        L.append(f'- {r}')
    L.append(f'\n_{s["decision"]["disclaimer"]}_')
    rel = s['reliability']
    if rel.get('available'):
        L.append('\n## Reliability')
        for kind2, m in rel.get('models', {}).items():
            L.append(f'- {kind2.title()} model — accuracy {m.get("accuracy")}, CV {m.get("cv_mean")} ± {m.get("cv_std")} ({m.get("verdict")})')
    L.append('\n## Research note')
    L.append(s['research']['paragraph'])
    return (f'prediction_{pid}_{stamp}.md', 'text/markdown', '\n'.join(L) + '\n')
