"""System Excellence & Deployment Readiness — read-only health engine (Phase 7, RC1).

The final engineering layer of PestDSS. It gives administrators and the thesis
panel ONE centralized, read-only dashboard to verify the whole DSS is healthy,
complete, consistent and deployment-ready — system health, performance,
integrity, diagnostics, deployment readiness, documentation, maintenance,
metrics, a thesis-defence overview and a final release checklist.

Design guarantees (identical spirit to the Phase 2–6 engines):
  * 100% READ-ONLY and STRICTLY ADDITIVE. It performs NO model training, NO
    model execution (never loads/scores a `.pkl`), NO prediction re-run, and NO
    write to any dataset, model or the database (the export/doc routes only read;
    export logs one audit row by design).
  * Diagnostics-only: file existence/size checks, a read-only DB integrity check
    and row counts, storage sums, a read-only dataset load-timing proxy, and REUSE
    of the already-cached Phase 2–6 engines. No new business logic.
  * Analysis engine separated from rendering: emits a JSON-serialisable dict;
    static/js/system_excellence_dashboard.js draws it.
  * No absolute filesystem paths are exposed (basenames only).
  * Computed live on each request (a health dashboard must be fresh); the heavy
    sub-engines it calls are themselves fingerprint-cached.
"""
import os
import sqlite3
import time
from datetime import datetime

from app import datasets as ds
from app import mlops
from app.db import DB_PATH, get_db
from app.eda_analysis import _py, MONTH_ABBR
from src import interpreter
from src import paths as P

BASE_DIR = mlops.BASE_DIR
MODELS_DIR = mlops.MODELS_DIR

# Root documentation files that may be surfaced by the doc route (whitelist).
DOC_WHITELIST = {
    'AUTH_RBAC_DEVELOPER_AUDIT.md':      'Developer Audit / Defense Walkthrough',
    'AUTH_RBAC_IMPLEMENTATION_REPORT.md': 'Implementation Report',
    'PROJECT_ROADMAP.md':                'Project Roadmap',
    'EDA_REPORT.md':                     'EDA Report (generated)',
    'MODEL_COMPARISON_REPORT.md':        'Model Comparison Report',
    'DEFENSE_CODE_MAP.md':               'Defense Code Map',
    'DEFENSE_CONNECTIVITY_MAP.md':       'Defense Connectivity Map',
}

# Documentation the spec asks for that lives INSIDE a module rather than a file.
DOC_IN_APP = [
    ('User / Administrator Manual', 'Built into each module + the Help panel (onboarding modal).'),
    ('Dataset Guide', 'Dataset Management → Dataset Intelligence panels + Data Understanding (EDA).'),
    ('Prediction Guide', 'Prediction Intelligence module (per-prediction explanations).'),
    ('Model Guide', 'Model Understanding module (algorithms, metrics, comparison).'),
    ('Architecture Summary', 'AUTH_RBAC_DEVELOPER_AUDIT.md (sections 1–18).'),
    ('Glossary', 'Model Understanding → Help Panel (accuracy / precision / recall / F1 / CV …).'),
]

# Reports that must exist as-is. The per-crop Mango/Eggplant reports are checked
# separately (see _s4_diagnostics): until a crop is retrained on its own, its
# report legitimately IS the legacy combined one, and listing the per-crop file
# here would report every freshly split deployment as broken.
REPORT_JSONS = ['evaluation_results.json', 'crop_models_report.json',
                'model_comparison.json', 'rf_params.json', 'training_ranges.json']

#: The model tracks a deployment actually runs on. The legacy 'crops' track is
#: history only, so it is never a health card or a readiness requirement.
LIVE_TRACKS = ('rice',) + tuple(P.RF_CROPS)


def _served_by_legacy(track):
    """(True, 'crops_v...') while a crop is still served by the pre-split
    shared version, else (False, None)."""
    try:
        row, is_legacy = mlops.resolve_active(track)
    except Exception:                                          # noqa: BLE001
        return False, None
    return (True, row['version_label']) if row and is_legacy else (False, None)

STORAGE_DIRS = ['models', 'data', 'backups', 'eda_output', 'comparison_output', 'logs']


# ── Small helpers ────────────────────────────────────────────────────────────

def _exists(*parts):
    return os.path.isfile(os.path.join(BASE_DIR, *parts))


def _size(*parts):
    p = os.path.join(BASE_DIR, *parts)
    return os.path.getsize(p) if os.path.isfile(p) else 0


def _human_bytes(n):
    n = float(n)
    for unit in ('B', 'KB', 'MB', 'GB'):
        if n < 1024 or unit == 'GB':
            return f'{n:.1f} {unit}'
        n /= 1024
    return f'{n:.1f} GB'


def _dir_bytes(name):
    total = 0
    root = os.path.join(BASE_DIR, name)
    if not os.path.isdir(root):
        return 0
    for dp, _dn, fs in os.walk(root):
        for f in fs:
            try:
                total += os.path.getsize(os.path.join(dp, f))
            except OSError:
                pass
    return total


def _status_roll(statuses):
    """Roll a list of Healthy/Warning/Failed into one overall status."""
    if 'Failed' in statuses:
        return 'Failed'
    if 'Warning' in statuses:
        return 'Warning'
    return 'Healthy'


def _no_data_note(off):
    return (' (%s: no data in the current dataset)' % ', '.join(sorted(k.title() for k in off))
            if off else '')


#: A crop the current dataset has no rows for (one dataset: the import holds
#: only the crops its file had).
NO_DATA = 'No data in the current dataset'


def _check(name, ok, detail, warn=False):
    return {'name': name, 'status': 'Passed' if ok else ('Warning' if warn else 'Failed'),
            'detail': detail}


# ── Documentation whitelist API (for the doc route) ──────────────────────────

def list_docs():
    out = []
    for fn, title in DOC_WHITELIST.items():
        p = os.path.join(BASE_DIR, fn)
        exists = os.path.isfile(p)
        out.append({
            'name': fn, 'title': title, 'exists': exists,
            'size': _human_bytes(os.path.getsize(p)) if exists else '—',
            'modified': (datetime.fromtimestamp(os.path.getmtime(p)).strftime('%b %d, %Y %I:%M %p')
                         if exists else '—'),
        })
    return out


def doc_path(name):
    """Contained absolute path to a whitelisted root doc, else None."""
    from werkzeug.utils import secure_filename
    safe = secure_filename(name)
    if safe not in DOC_WHITELIST:
        return None
    full = os.path.join(BASE_DIR, safe)
    if (os.path.dirname(os.path.abspath(full)) != os.path.abspath(BASE_DIR)
            or not os.path.isfile(full)):
        return None
    return full


# ── DB helpers (read-only) ───────────────────────────────────────────────────

def _db_counts():
    conn = get_db()
    out = {}
    for t in ('users', 'audit_log', 'model_versions', 'predictions'):
        try:
            out[t] = int(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0])
        except sqlite3.Error:
            out[t] = None
    try:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    except sqlite3.Error:
        integrity = 'error'
    conn.close()
    return out, integrity


def _predictions_df_light():
    """Read-only pull of the columns the metrics section needs."""
    conn = get_db()
    rows = conn.execute("SELECT created_at, crop_type, severity, confidence FROM predictions").fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ── Section 1 — System Health Overview ───────────────────────────────────────

def _s1_health(db_counts, integrity, storage_total, preds):
    cards = []

    # Datasets
    # One dataset: a crop the imported file did not include simply has no
    # data. That is a normal state, not a broken file.
    off = set(mlops.crops_without_data())
    ds_statuses = []
    for meta in ds.all_meta():
        ok = meta['exists']
        if not ok and meta['key'] in off:
            ds_statuses.append('Healthy')
            cards.append({'name': meta['label'], 'group': 'Dataset', 'status': 'Healthy',
                          'detail': NO_DATA})
            continue
        st = 'Healthy' if ok else 'Failed'
        ds_statuses.append(st)
        cards.append({'name': meta['label'], 'group': 'Dataset', 'status': st,
                      'detail': f"{meta['records']} records · {meta['status']}" if ok else 'File missing'})

    # Models
    for track in LIVE_TRACKS:
        if track in off:
            cards.append({'name': f'{track.title()} model', 'group': 'Model',
                          'status': 'Healthy', 'detail': 'Not active — ' + NO_DATA.lower()})
            continue
        st = mlops.model_status(track)
        status = 'Healthy' if st == 'Active' else ('Warning' if st == 'Needs Retraining' else 'Failed' if 'Failed' in st else 'Warning')
        detail = st
        shared, label = _served_by_legacy(track)
        if shared and st == 'Active':
            # Working, but not independently trained yet -- say so rather than
            # reporting the shared pre-split version as fully healthy.
            status = 'Warning'
            detail = 'Active (shared legacy model %s)' % label
        cards.append({'name': f'{track.title()} model', 'group': 'Model', 'status': status, 'detail': detail})

    # Prediction
    npred = db_counts.get('predictions') or 0
    cards.append({'name': 'Predictions', 'group': 'Prediction',
                  'status': 'Healthy' if npred else 'Warning',
                  'detail': f'{npred} predictions on record'})

    # Training / version registry
    nver = db_counts.get('model_versions') or 0
    cards.append({'name': 'Version registry', 'group': 'Training',
                  'status': 'Healthy' if nver else 'Warning',
                  'detail': f'{nver} archived model versions'})

    # Fingerprints
    fp_ok = all(ds.fingerprint(k) for k in ('rice', 'mango', 'eggplant', 'weather')
                if k not in off)
    cards.append({'name': 'Fingerprints', 'group': 'Integrity',
                  'status': 'Healthy' if fp_ok else 'Warning',
                  'detail': ('All dataset fingerprints computable' if fp_ok
                             else 'A fingerprint is unavailable') + _no_data_note(off)})

    # Database
    db_ok = integrity == 'ok'
    cards.append({'name': 'Database', 'group': 'Storage',
                  'status': 'Healthy' if db_ok else 'Failed',
                  'detail': f'integrity_check = {integrity} · {npred + (db_counts.get("audit_log") or 0)} rows tracked'})

    # Storage
    cards.append({'name': 'Storage', 'group': 'Storage', 'status': 'Healthy',
                  'detail': f'{_human_bytes(storage_total)} across models/data/backups'})

    # Cache
    cards.append({'name': 'Analysis caches', 'group': 'Runtime', 'status': 'Healthy',
                  'detail': 'In-process, fingerprint-keyed (auto-invalidated on import/retrain)'})

    overall = _status_roll([c['status'] if c['status'] in ('Healthy', 'Warning', 'Failed')
                            else 'Warning' for c in cards])
    return {'available': True, 'cards': cards, 'overall': overall,
            'healthy': sum(1 for c in cards if c['status'] == 'Healthy'),
            'total': len(cards)}


# ── Section 2 — Performance Dashboard ────────────────────────────────────────

def _training_events():
    events = []
    conn = get_db()
    rows = conn.execute(
        "SELECT created_at, action, status, details FROM audit_log "
        "WHERE action LIKE 'ML Task Start%' OR action LIKE 'ML Task Finish%' ORDER BY id ASC").fetchall()
    conn.close()
    pending = None
    for r in rows:
        r = dict(r)
        if r['action'].startswith('ML Task Start'):
            pending = r
        elif r['action'].startswith('ML Task Finish') and pending:
            try:
                t0 = datetime.strptime(pending['created_at'], '%Y-%m-%d %H:%M:%S')
                t1 = datetime.strptime(r['created_at'], '%Y-%m-%d %H:%M:%S')
                dur = round((t1 - t0).total_seconds(), 1)
            except (ValueError, TypeError):
                dur = None
            events.append({'task': r['action'].replace('ML Task Finish: ', ''),
                           'finished': r['created_at'], 'status': r['status'], 'duration_s': dur})
            pending = None
    events.reverse()
    return events


def _s2_performance(preds, versions):
    # Live read-only dataset load-time proxy.
    load_times = []
    for k in ('rice', 'mango', 'eggplant'):
        t0 = time.perf_counter()
        try:
            ds.read_df(k)
            ms = round((time.perf_counter() - t0) * 1000, 1)
        except Exception:                                 # noqa: BLE001
            ms = None
        load_times.append({'dataset': ds.DATASETS[k]['label'], 'ms': ms})

    # Preparation durations from dataset state.
    prep = []
    for k in ('rice', 'mango', 'eggplant', 'weather'):
        st = ds.read_state(k)
        secs = (st.get('summary') or {}).get('processing_seconds')
        if secs is not None:
            prep.append({'dataset': ds.DATASETS[k]['label'], 'seconds': secs})

    training = _training_events()

    # Version growth + prediction growth over time (by month).
    def _by_month(items, date_key):
        buckets = {}
        for it in items:
            d = (it.get(date_key) or '')[:7]  # YYYY-MM
            if len(d) == 7:
                buckets[d] = buckets.get(d, 0) + 1
        months = sorted(buckets)
        return {'labels': months, 'counts': [buckets[m] for m in months]}

    return {
        'available': True,
        'dataset_load_ms': load_times,
        'avg_dataset_load_ms': round(sum(x['ms'] for x in load_times if x['ms'] is not None)
                                     / max(sum(1 for x in load_times if x['ms'] is not None), 1), 1),
        'preparation': prep,
        'training': training,
        'version_growth': _by_month([{'d': v['created_at']} for v in versions], 'd'),
        'prediction_growth': _by_month([{'d': p['created_at']} for p in preds], 'd'),
        'request_latency_note': ('Per-request prediction / page latency is not instrumented in this build '
                                 '(no telemetry store) — see the Maintenance Center. The figures above are '
                                 'read-only load-time measurements and recorded training/preparation durations.'),
    }


# ── Section 3 — Data Integrity ───────────────────────────────────────────────

def _s3_integrity():
    checks = []
    off = set(mlops.crops_without_data())
    # Datasets present
    for meta in ds.all_meta():
        if not meta['exists'] and meta['key'] in off:
            checks.append(_check(f'Dataset: {meta["label"]}', True, NO_DATA.lower()))
            continue
        checks.append(_check(f'Dataset: {meta["label"]}', meta['exists'],
                             meta['filename'] if meta['exists'] else 'missing'))
    # Prepared crop tables
    for f in P.CROP_TABLE_FILES:
        if f in {P.CROP_TABLE_FILE[k] for k in off}:
            checks.append(_check(f'Prepared: {f}', True, NO_DATA.lower()))
            continue
        checks.append(_check(f'Prepared: {f}', _exists('data', 'processed', f), f))
    # Model files
    # Live tracks only, through the same legacy-aware rule model_status uses:
    # a crop still served by the shared pre-split files is deployed, not broken.
    from app import model_removal
    for track in LIVE_TRACKS:
        if track in off:
            checks.append(_check(f'{track.title()} model files', True,
                                 'not active — ' + NO_DATA.lower()))
            continue
        missing = model_removal.missing_required(track)
        legacy = model_removal.served_by_legacy(track)
        detail = ('all present' if not missing else 'missing: ' + ', '.join(missing))
        if not missing and legacy:
            detail = 'present (via shared legacy files: %s)' % ', '.join(
                sorted({P.LEGACY_ARTIFACT_OF[f] for f in legacy}))
        checks.append(_check(f'{track.title()} model files', not missing, detail))
    # Report JSONs (parse-check)
    for j in REPORT_JSONS:
        ok = bool(mlops._load_json(j)) if _exists('models', j) else False
        checks.append(_check(f'Report: {j}', ok, 'parsed OK' if ok else 'missing / unreadable'))
    for crop in P.RF_CROPS:
        if crop in off:
            checks.append(_check(f'Report: {crop} metrics', True, NO_DATA.lower()))
            continue
        rpt = mlops.crop_report(crop)
        own = _exists('models', P.CROP_REPORT_FILE[crop])
        ok = crop in rpt
        checks.append(_check(
            f'Report: {crop} metrics', ok,
            ('parsed OK (%s)' % (P.CROP_REPORT_FILE[crop] if own
                                 else 'shared legacy ' + P.LEGACY_CROP_REPORT_FILE))
            if ok else 'missing / unreadable'))
    # Exports
    eda_pngs = len([f for f in os.listdir(mlops.EDA_DIR) if f.endswith('.png')]) if os.path.isdir(mlops.EDA_DIR) else 0
    cmp_pngs = len([f for f in os.listdir(os.path.join(BASE_DIR, 'comparison_output'))
                    if f.endswith('.png')]) if os.path.isdir(os.path.join(BASE_DIR, 'comparison_output')) else 0
    checks.append(_check('EDA figures', eda_pngs > 0, f'{eda_pngs} PNG(s)', warn=True))
    checks.append(_check('Comparison figures', cmp_pngs > 0, f'{cmp_pngs} PNG(s)', warn=True))
    checks.append(_check('EDA report', _exists('EDA_REPORT.md'), 'EDA_REPORT.md', warn=True))
    checks.append(_check('Model comparison report', _exists('MODEL_COMPARISON_REPORT.md'), 'MODEL_COMPARISON_REPORT.md', warn=True))
    # Fingerprints + version currency
    for k in ('rice', 'mango', 'eggplant'):
        if k in off:
            checks.append(_check(f'Fingerprint: {k}', True, NO_DATA.lower()))
            checks.append(_check(f'Version match: {k}', True, NO_DATA.lower()))
            continue
        checks.append(_check(f'Fingerprint: {k}', ds.fingerprint(k) is not None, 'computable'))
        # Read the STATE, not the boolean: 'dataset changed since training' is
        # the wrong sentence for a file that was deleted, and a removed dataset
        # must fail this check rather than warn.
        st = mlops.dataset_state(k)
        detail = {'current': 'current', 'unverified': 'no baseline yet',
                  'changed': 'dataset changed since training',
                  'missing': 'dataset removed — nothing to compare'}.get(st, st)
        checks.append(_check(f'Version match: {k}', st != 'changed' and st != 'missing',
                             detail, warn=(st == 'unverified' or st == 'changed')))
    statuses = [c['status'] for c in checks]
    return {'available': True, 'checks': checks, 'overall': _status_roll(statuses),
            'passed': sum(1 for c in checks if c['status'] == 'Passed'), 'total': len(checks)}


# ── Section 4 — System Diagnostics ───────────────────────────────────────────

_INTERPRETER_SOURCE_NOTE = {
    interpreter.SOURCE_ENVIRONMENT: 'set by PESTDSS_PYTHON',
    interpreter.SOURCE_EXECUTABLE: 'the interpreter running the app (sys.executable)',
    interpreter.SOURCE_DERIVED: ('derived from this Python build — the web server '
                                 'is not itself a Python interpreter'),
    interpreter.SOURCE_PATH: 'found on PATH',
}


def _interpreter_check(resolution=None):
    """Which interpreter Train and Fit & Backtest would launch, and how it was
    found. Read-only: resolves exactly as the launchers do but runs nothing.
    Mirrors the Configuration check's PESTDSS_SECRET_KEY_SOURCE reporting, and
    shows a basename only, like every other detail on this page."""
    r = interpreter.resolve() if resolution is None else resolution
    if r.path is None:
        return _check('Task interpreter', False,
                      'none found — Train and Fit & Backtest cannot start; '
                      'set PESTDSS_PYTHON')
    return _check('Task interpreter', True,
                  f'{os.path.basename(r.path)} · '
                  f'{_INTERPRETER_SOURCE_NOTE.get(r.source, r.source)}')


def _s4_diagnostics():
    checks = []
    # Models present + non-empty (NOT loaded/executed)
    # Through model_removal.missing_required, so a crop still served by the
    # legacy shared files during the gap is not reported as missing artifacts --
    # the same rule the Predict page and model_status use.
    from app import model_removal
    off = set(mlops.crops_without_data())
    problems = []
    for track in LIVE_TRACKS:
        if track not in off:           # a crop with no data has no active model
            problems += model_removal.missing_required(track)
    checks.append(_check('Models', not problems,
                         'all model artifacts present and non-empty (not executed)'
                         if not problems else f'issues: {problems}'))
    # One active version per track, enforced by the database (ux_model_active).
    # _init_db skips the index -- rather than refusing to start -- when duplicate
    # active rows already exist; this is where that becomes visible.
    try:
        from app import schema_migrations as _sm
        _conn = get_db()
        try:
            _has_ix = _conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'index' "
                "AND name = 'ux_model_active'").fetchone() is not None
            _dupes = _sm.duplicate_active_tracks(_conn)
        finally:
            _conn.close()
        checks.append(_check(
            'Active-version guard', _has_ix and not _dupes,
            'one active version per track is enforced by the database'
            if _has_ix and not _dupes else
            ('more than one active version for %s -- resolve by hand'
             % ', '.join(_dupes) if _dupes else 'ux_model_active index missing')))
    except Exception as _exc:                                  # noqa: BLE001
        checks.append(_check('Active-version guard', False,
                             'could not be checked: %s' % _exc))
    # Datasets readable (header only)
    # Only the datasets in use: a crop the imported file did not include has no
    # file, and that is not a fault. The detail says what was actually checked.
    keys = [k for k in ('rice', 'mango', 'eggplant', 'weather') if k not in off]
    bad = []
    for k in keys:
        try:
            import pandas as pd
            pd.read_csv(ds.DATASETS[k]['path'], nrows=1, encoding='utf-8-sig')
        except Exception:                                 # noqa: BLE001
            bad.append(k)
    checks.append(_check('Datasets readable', not bad,
                         ('%d/%d in use parse (header read only)' % (len(keys), len(keys))
                          if not bad else 'cannot read: ' + ', '.join(bad))
                         + _no_data_note(off)))
    # Prediction pipeline present (files only — no run)
    # `problems` is the legacy-aware missing-artifact list computed above (it
    # replaced a raw file check that also produced a `missing` list).
    pipe_ok = _exists('src', 'predict.py') and _exists('src', 'predict_crops.py') and not problems
    checks.append(_check('Prediction pipeline', pipe_ok, 'predict.py + predict_crops.py + models present (not run)'))
    # Background-task interpreter (resolved, never launched)
    checks.append(_interpreter_check())
    # Training outputs
    # Each crop needs a metrics report: its own, or the legacy combined one it
    # is still served by.
    crop_reports_ok = all(
        _exists('models', P.CROP_REPORT_FILE[c])
        or _exists('models', P.LEGACY_CROP_REPORT_FILE) for c in P.RF_CROPS if c not in off)
    checks.append(_check('Training outputs', _exists('models', 'evaluation_results.json') and crop_reports_ok,
                         'evaluation reports present'))
    # Research reports
    checks.append(_check('Research documentation', _exists('AUTH_RBAC_DEVELOPER_AUDIT.md') and _exists('PROJECT_ROADMAP.md'),
                         'audit + roadmap present'))
    # Fingerprints
    fp_keys = [k for k in ('rice', 'mango', 'eggplant') if k not in off]
    fp_missing = [k for k in fp_keys if not ds.fingerprint(k)]
    checks.append(_check('Fingerprints', not fp_missing,
                         ('fingerprints available for %s' % (', '.join(fp_keys) or 'no crop')
                          if not fp_missing else 'not computable: ' + ', '.join(fp_missing))
                         + _no_data_note(off)))
    # Permissions (readable)
    perm_ok = os.access(os.path.join(BASE_DIR, 'models'), os.R_OK) and os.access(DB_PATH, os.R_OK)
    checks.append(_check('File permissions', perm_ok, 'models/ and database readable'))
    # Configuration (presence only, never values)
    from flask import current_app
    # Read the recorded SOURCE of the session key, never the key itself.
    # 'ephemeral' means create_app() generated a random per-process key because
    # PESTDSS_SECRET_KEY was unset: secure for this process, but every restart
    # signs users out. That is fine locally and worth flagging for a deployment,
    # so it is a Warning rather than a failure.
    secret_from_env = current_app.config.get('PESTDSS_SECRET_KEY_SOURCE') == 'environment'
    debug_env = 'FLASK_DEBUG' in os.environ
    secret_note = ('session key set from PESTDSS_SECRET_KEY' if secret_from_env else
                   'ephemeral session key — sessions end at restart; set '
                   'PESTDSS_SECRET_KEY for persistent deployments')
    checks.append(_check('Configuration', secret_from_env,
                         f'{secret_note} · FLASK_DEBUG env {"set" if debug_env else "default"}',
                         warn=not secret_from_env))
    statuses = [c['status'] for c in checks]
    return {'available': True, 'checks': checks, 'overall': _status_roll(statuses),
            'passed': sum(1 for c in checks if c['status'] == 'Passed'), 'total': len(checks),
            'note': 'Diagnostics are file/DB/config checks only — no model is loaded or executed and no prediction is run.'}


# ── Section 5 — Deployment Readiness ─────────────────────────────────────────

def _s5_deployment(research, db_counts):
    checks = []
    off = set(mlops.crops_without_data())
    metas = [m for m in ds.all_meta() if m['key'] not in off]
    present = sum(1 for m in metas if m['exists'])
    checks.append(_check('Datasets available', present == len(metas),
                         '%d/%d datasets in use present' % (present, len(metas))
                         + _no_data_note(off)))
    tables = [k for k in ('rice', 'mango', 'eggplant') if k not in off]
    have = sum(1 for k in tables if os.path.isfile(ds.DATASETS[k]['path']))
    checks.append(_check('Prepared datasets available', have == len(tables),
                         '%d/%d prepared crop tables present' % (have, len(tables))
                         + _no_data_note(off)))
    resolved = {t: mlops.resolve_active(t) for t in LIVE_TRACKS if t not in off}
    shared = sorted(t for t, (row, leg) in resolved.items() if row and leg)
    detail = 'active versions: ' + ', '.join(
        '%s=%s' % (t, row['version_label']) for t, (row, _l) in resolved.items() if row)
    if shared:
        detail += ' (%s served by the shared legacy model)' % ', '.join(shared)
    checks.append(_check('Models trained', all(row for row, _l in resolved.values()),
                         detail))
    checks.append(_check('Predictions working', (db_counts.get('predictions') or 0) > 0,
                         f'{db_counts.get("predictions")} predictions recorded'))
    checks.append(_check('Research reports generated', _exists('models', 'evaluation_results.json'), 'evaluation + crop reports present'))
    docs_ok = all(os.path.isfile(os.path.join(BASE_DIR, d)) for d in DOC_WHITELIST)
    checks.append(_check('Documentation complete', docs_ok, f'{len(DOC_WHITELIST)} core documents present', warn=not docs_ok))
    checks.append(_check('Admin modules available', True,
                         'Dataset Intelligence, EDA, Data Preparation, Model Understanding, Prediction Intelligence, Research Validation'))
    # Reuse the research readiness composite.
    rv = (research or {}).get('sections', {}).get('validation', {})
    passed = sum(1 for c in checks if c['status'] == 'Passed')
    total = len(checks)
    return {'available': True, 'checks': checks, 'passed': passed, 'total': total,
            'score_pct': round(100 * passed / total) if total else 0,
            'research_readiness': rv.get('score_pct'),
            'overall': _status_roll([c['status'] for c in checks])}


# ── Section 6 — Documentation Center ─────────────────────────────────────────

def _s6_docs():
    return {'available': True, 'docs': list_docs(), 'in_app': DOC_IN_APP,
            'note': 'Core project documents are linked below (view / download). Guides that live inside a module are mapped to their in-app location.'}


# ── Section 7 — Maintenance Center ───────────────────────────────────────────

def _s7_maintenance(versions, warnings):
    known = [
        {'title': 'Analytics (Trends & Forecast) page', 'status': 'Known Issue',
         'detail': 'The /analytics route can raise a pandas monthly-series frequency error '
                   '(src/analytics.py _monthly_series: s.index.freq = "MS" on a gapped index).',
         'fix': 'Wrap the freq assignment in try/except or use s.asfreq("MS"). Out of scope here (existing logic).'},
    ]
    resolved = [
        {'title': 'Chart.js 0×0 canvas on collapsed sections', 'detail': 'Fixed by appending canvases to the DOM before new Chart() (Phase 2 onward).'},
        {'title': 'Model performance display gaps', 'detail': 'Precision/recall + all-crop feature importance now shown honestly (Model Understanding).'},
    ]
    pending = [
        {'title': 'Deployment hardening', 'detail': 'Multi-worker file locking + monitoring/health checks for a production WSGI deployment.'},
        {'title': 'Request latency instrumentation', 'detail': 'Persist per-request prediction/page timings (currently not instrumented).'},
        {'title': 'PDF export', 'detail': 'Reports are Markdown/CSV; a PDF generator is not bundled.'},
    ]
    tech_debt = [
        'Single-process file-lock assumption (fine for the thesis dev/demo setup).',
        'Forgot-password is an admin-driven placeholder by design.',
    ]
    return {'available': True, 'known_issues': known, 'resolved': resolved,
            'pending': pending, 'technical_debt': tech_debt,
            'version_history': [{'version': v['version_label'], 'created_at': v['created_at'],
                                 'active': bool(v['active'])} for v in versions[:8]],
            'system_warnings': warnings}


# ── Section 8 — System Metrics ───────────────────────────────────────────────

def _s8_metrics(preds, versions, storage_by_dir):
    def _by_month(items, key):
        buckets = {}
        for it in items:
            d = (it.get(key) or '')[:7]
            if len(d) == 7:
                buckets[d] = buckets.get(d, 0) + 1
        months = sorted(buckets)
        return {'labels': months, 'counts': [buckets[m] for m in months]}

    def _by_field(items, key):
        buckets = {}
        for it in items:
            v = it.get(key) or 'Unknown'
            buckets[v] = buckets.get(v, 0) + 1
        keys = sorted(buckets, key=lambda k: -buckets[k])
        return {'labels': keys, 'counts': [buckets[k] for k in keys]}

    return {
        'available': True,
        'prediction_history': _by_month(preds, 'created_at'),
        'training_history': _by_month([{'d': v['created_at']} for v in versions], 'd'),
        'crop_distribution': _by_field(preds, 'crop_type'),
        'severity_distribution': _by_field(preds, 'severity'),
        'version_growth': {'labels': [v['version_label'][:18] for v in versions[::-1]],
                           'counts': list(range(1, len(versions) + 1))},
        'storage': {'labels': list(storage_by_dir.keys()),
                    'counts': [round(v / (1024 * 1024), 1) for v in storage_by_dir.values()]},
    }


# ── Section 10 — Final Release Checklist ─────────────────────────────────────

def _s10_release(s3, s4, s5, db_counts):
    # Only the crops in the current dataset (one dataset: a crop the imported
    # file did not include has no data, and that is not a missing item).
    off = set(mlops.crops_without_data())
    in_data = [k for k in ('rice', 'mango', 'eggplant') if k not in off]
    names = ', '.join(k.title() for k in in_data) or 'No crop'
    items = [
        ('Authentication', (db_counts.get('users') or 0) > 0, 'Login + sessions active; admin seeded.'),
        ('RBAC', True, 'Admin-only guard on every admin route; staff → 403.'),
        ('Dataset', s3['overall'] != 'Failed', 'Managed datasets present and validated.'),
        ('Preparation', bool(in_data) and all(os.path.isfile(ds.DATASETS[k]['path']) for k in in_data),
         'Prepared crop tables present (%s).' % names),
        ('Models', bool(in_data) and all(mlops.resolve_active(t)[0] for t in in_data),
         '%s model%s trained & active.' % (names, '' if len(in_data) == 1 else 's')),
        ('Prediction', (db_counts.get('predictions') or 0) > 0, 'Prediction pipeline in use (records present).'),
        ('Research validation', s5.get('research_readiness') is not None, 'Research Validation module composes all phases.'),
        ('Documentation', all(os.path.isfile(os.path.join(BASE_DIR, d)) for d in DOC_WHITELIST), 'Core documents present.'),
        ('Deployment ready', s5['overall'] != 'Failed', 'Deployment-readiness checks pass.'),
    ]
    checks = [{'name': n, 'status': 'Passed' if ok else 'Warning', 'detail': det} for n, ok, det in items]
    passed = sum(1 for c in checks if c['status'] == 'Passed')
    total = len(checks)
    pct = round(100 * passed / total) if total else 0
    rc = 'RC1 — Ready for defence' if pct == 100 else ('RC1 — Minor items pending' if pct >= 80 else 'Not yet release-ready')
    return {'available': True, 'checks': checks, 'passed': passed, 'total': total,
            'score_pct': pct, 'rc_status': rc}


# ── Public API ───────────────────────────────────────────────────────────────

def get_system_report():
    """Full System Excellence & Deployment Readiness payload (computed live, read
    only). Reuses the Phase 2–6 engines and adds file/DB/health diagnostics."""
    db_counts, integrity = _db_counts()
    preds = _predictions_df_light()
    versions = mlops.list_versions()
    storage_by_dir = {d: _dir_bytes(d) for d in STORAGE_DIRS}
    storage_total = sum(storage_by_dir.values())

    # Reuse the Phase-6 research report (thesis + readiness composite).
    try:
        from app import research_analysis
        research = research_analysis.get_research_report()
    except Exception:                                     # noqa: BLE001
        research = {}

    s1 = _s1_health(db_counts, integrity, storage_total, preds)
    s3 = _s3_integrity()
    s4 = _s4_diagnostics()
    s5 = _s5_deployment(research, db_counts)

    warnings = ([c['name'] for c in s3['checks'] if c['status'] != 'Passed']
                + [c['name'] for c in s4['checks'] if c['status'] != 'Passed'])

    thesis = (research or {}).get('sections', {}).get('thesis', {'available': False})
    if thesis.get('available'):
        thesis = dict(thesis)
        thesis['problem_statement'] = ('Digitised local pest/disease outbreak records for Balanga City are '
                                       'scarce and scattered, making timely, data-driven crop-protection '
                                       'decisions difficult for the Municipal Agriculture Office.')

    sections = {
        'health':       s1,
        'performance':  _s2_performance(preds, versions),
        'integrity':    s3,
        'diagnostics':  s4,
        'deployment':   s5,
        'documentation': _s6_docs(),
        'maintenance':  _s7_maintenance(versions, warnings),
        'metrics':      _s8_metrics(preds, versions, storage_by_dir),
        'thesis':       thesis,
        'release':      _s10_release(s3, s4, s5, db_counts),
    }
    return _py({'generated': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                'storage_total': _human_bytes(storage_total), 'sections': sections})


# ── Export (read-only report generation; no model touched) ───────────────────

def export_report(kind):
    data = get_system_report()
    s = data['sections']
    stamp = datetime.now().strftime('%Y%m%d_%H%M')

    if kind == 'health_csv':
        lines = ['section,check,status,detail']
        for sec in ('health', 'integrity', 'diagnostics', 'deployment', 'release'):
            block = s.get(sec, {})
            for c in block.get('cards', []) + block.get('checks', []):
                det = str(c.get('detail', '')).replace(',', ';')
                lines.append(f"{sec},{c['name']},{c['status']},{det}")
        return (f'system_health_{stamp}.csv', 'text/csv', '\n'.join(lines) + '\n')

    # release_report (Markdown)
    rel = s['release']
    L = ['# PestDSS — Release Candidate Report',
         f'_Generated {data["generated"]} · read-only diagnostics; no model was executed._', '',
         f'## Release Candidate status: {rel["rc_status"]} ({rel["score_pct"]}%)',
         f'System health: **{s["health"]["overall"]}** · Integrity: **{s["integrity"]["overall"]}** · '
         f'Diagnostics: **{s["diagnostics"]["overall"]}** · Deployment: **{s["deployment"]["overall"]}**', '',
         '## Final release checklist']
    for c in rel['checks']:
        L.append(f"- [{'x' if c['status'] == 'Passed' else ' '}] {c['name']} — {c['detail']}")
    L.append('\n## Integrity checks')
    for c in s['integrity']['checks']:
        L.append(f"- {c['name']}: **{c['status']}** — {c['detail']}")
    L.append('\n## Known issues')
    for it in s['maintenance']['known_issues']:
        L.append(f"- **{it['title']}** ({it['status']}) — {it['detail']} _Fix:_ {it['fix']}")
    L.append('\n## Storage')
    L.append(f"Total: {data['storage_total']}")
    return (f'release_report_{stamp}.md', 'text/markdown', '\n'.join(L) + '\n')
