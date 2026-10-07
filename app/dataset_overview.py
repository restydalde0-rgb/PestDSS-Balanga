"""Dataset Management in one view: the last import and everything it set off.

The page used to show four big cards, one per dataset, each with its own
pipeline. The administrator asked for one picture instead: one import, then
ONE pipeline across every dataset (validation -> cleaning -> feature
engineering -> EDA -> models -> forecast), then what the import cleaned and
removed and how accurate each crop's model now is.

READ-ONLY, like pipeline_view (which it reads): every number here was written
by the module that owns it -- the import summary (datasets / dataset_validation),
the training and forecast runs (pipeline_runs via pipeline_view), the live
model scores (mlops.current_metrics) and the live forecast (forecast_quality).
The only thing this module writes is the record of WHICH datasets the last
one-step import contained (record_batch), so the page can tell "waiting for
its turn" from "not part of this import".
"""
import json
import ntpath
import os
from datetime import datetime

from app import datasets as ds
from app import dataset_validation as dv

BATCH_NAME = '_last_import.json'
HISTORY_NAME = '_import_history.json'
HISTORY_KEEP = 200            # newest entries kept; older ones drop off
CROPS = ('rice', 'mango', 'eggplant')
STEP_KEYS = ('import', 'validation', 'cleaning', 'features', 'eda', 'models', 'forecast')
STEP_LABELS = {'import': 'Import', 'validation': 'Validation', 'cleaning': 'Cleaning',
               'features': 'Feature Engineering', 'eda': 'EDA', 'models': 'Models',
               'forecast': 'Forecast'}
CORRECTION_TEXT = {
    'spaces': 'extra spaces removed',
    'labels': 'label spelling or case fixed',
    'months': 'month names turned into numbers',
    'numbers': 'numbers written the same way (e.g. 25 → 25.0)',
    'weather': 'empty weather filled from NASA POWER (that month in Balanga)',
}


# ── The last one-step import ─────────────────────────────────────────────────

def _batch_path():
    return os.path.join(ds.STATE_DIR, BATCH_NAME)


def record_batch(files, username, filenames=None):
    """Remember which datasets the last one-step import contained.
    `files` = [(key, filename)]. Never raises: the page simply knows less."""
    try:
        os.makedirs(ds.STATE_DIR, exist_ok=True)
        now = datetime.now()
        payload = {'at': now.isoformat(timespec='seconds'),
                   'at_label': now.strftime('%b %d, %Y %I:%M %p'),
                   'by': username,
                   'files': [{'key': k, 'filename': f} for k, f in files],
                   'filenames': list(filenames or [])}
        tmp = _batch_path() + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(payload, fh)
        os.replace(tmp, _batch_path())
    except Exception:                                           # noqa: BLE001
        pass


def last_batch():
    try:
        with open(_batch_path(), encoding='utf-8') as fh:
            data = json.load(fh)
        data['keys'] = [f['key'] for f in data.get('files') or []]
        return data
    except (OSError, ValueError, TypeError):
        return None


# ── Every imported file (newest first) ───────────────────────────────────────

def _history_path():
    return os.path.join(ds.STATE_DIR, HISTORY_NAME)


def _read_history():
    try:
        with open(_history_path(), encoding='utf-8') as fh:
            data = json.load(fh)
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


_SUMMARY_FIELDS = ('uploaded_rows', 'final_row_count', 'rows_corrected',
                   'duplicates_removed', 'rows_rejected', 'corrections',
                   'rejection_reasons', 'rejected_file', 'backup', 'processing_seconds')


def _write_history(entries):
    os.makedirs(ds.STATE_DIR, exist_ok=True)
    tmp = _history_path() + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(entries[:HISTORY_KEEP], fh)
    os.replace(tmp, _history_path())


def record_dataset_import(result, filenames, username):
    """Add one dataset import (combined_dataset.import_files result) to the
    history. Never raises.

    Each crop's dataset fingerprint is stored with it: a model version records
    the fingerprint of the file it was trained on, so the history can say
    which model -- and how accurate -- came from THIS import, with no guessing
    by time.
    """
    try:
        crops = {}
        for key, summary in (result.get('imported') or {}).items():
            crops[key] = dict({f: (summary or {}).get(f) for f in _SUMMARY_FIELDS},
                              fingerprint=ds.fingerprint(key))
        entry = {'kind': 'dataset',
                 'files': [ntpath.basename(str(f)) for f in filenames if f],
                 'at': datetime.now().isoformat(timespec='seconds'), 'by': username,
                 'crops': crops, 'cleared': list(result.get('cleared') or []),
                 'unknown': result.get('unknown') or 0,
                 'report': result.get('report')}
        _write_history([entry] + _read_history())
        record_batch([(k, ', '.join(entry['files'])) for k in crops], username,
                     filenames=entry['files'])
    except Exception:                                           # noqa: BLE001
        pass


def record_import(key, filename, summary, username):
    """One single-dataset import (the older per-dataset route): stored in the
    same shape as a dataset import that contained just that crop."""
    record_dataset_import({'imported': {key: summary}}, [filename], username)


def _when(iso):
    try:
        return datetime.fromisoformat(iso).strftime('%d %b %Y, %I:%M %p')
    except (TypeError, ValueError):
        return iso or '—'


def _versions_by_fingerprint():
    """{(crop, fingerprint): newest model version row}."""
    from app import mlops
    out = {}
    try:
        rows = mlops.list_versions()
    except Exception:                                           # noqa: BLE001
        return out
    for v in rows:                                   # list_versions: newest first
        try:
            fps = json.loads(v.get('dataset_fingerprint') or '{}')
        except (TypeError, ValueError):
            continue
        for crop, fp in (fps or {}).items():
            out.setdefault((crop, fp), v)
    return out


def _version_accuracy(v, crop):
    m = ((v or {}).get('metrics') or {}).get(crop) or {}
    return {k: (m.get(k) or {}).get('accuracy') for k in ('pest', 'severity')
            if (m.get(k) or {}).get('accuracy') is not None}


def _normalise(entry):
    """Any stored entry as {'files', 'at', 'by', 'crops', 'cleared', ...};
    entries written by the earlier per-file version are converted, and the
    Weather dataset (no longer part of the dataset) is left out."""
    if 'crops' in entry:
        out = dict(entry)
    else:
        key = entry.get('key')
        out = {'files': [entry.get('filename')] if entry.get('filename') else [],
               'at': entry.get('at'), 'at_label': entry.get('at_label'),
               'by': entry.get('by'), 'cleared': [], 'unknown': 0, 'report': None,
               'crops': {key: {f: entry.get(f) for f in _SUMMARY_FIELDS + ('fingerprint',)}}}
    out['crops'] = {k: v for k, v in (out.get('crops') or {}).items() if k in CROPS}
    return out if out['crops'] or out.get('cleared') else None


def history(rows_by_key=None):
    """Every dataset import, newest first: per crop what it kept, cleaned and
    removed, and the model trained from it (if one was).

    Before the first import here, the data in use gets one "earlier import"
    entry built from each crop's last import summary, so the table is never
    blank.
    """
    entries = [e for e in (_normalise(x) for x in _read_history()) if e]
    if not entries:
        seed = {}
        for m in ds.all_meta():
            s = m.get('last_summary')
            if m['key'] in CROPS and s:
                seed[m['key']] = dict(
                    {f: s.get(f) for f in _SUMMARY_FIELDS},
                    fingerprint=(ds.fingerprint(m['key'])
                                 if ds.summary_describes_current_file(m) else None),
                    at_label=m.get('summary_updated'))
        if seed:
            entries = [{'files': [], 'at': None, 'by': None, 'crops': seed, 'cleared': [],
                        'unknown': 0, 'report': None,
                        'at_label': next(iter(seed.values())).get('at_label')}]
    versions = _versions_by_fingerprint()
    live_fp = {k: ds.fingerprint(k) for k in CROPS}
    for i, e in enumerate(entries):
        e['id'] = 'h%d' % i
        e['newest'] = i == 0
        e['at_label'] = e.get('at_label') or _when(e.get('at'))
        rows = []
        for key in CROPS:
            c = e['crops'].get(key)
            if not c:
                continue
            c = dict(c)
            c['key'], c['label'] = key, key.title()
            c['removed'] = (c.get('rows_rejected') or 0) + (c.get('duplicates_removed') or 0)
            c['cleaning'] = _cleaning({'corrections': c.get('corrections')})
            rr = c.get('rejection_reasons') or {}
            c['reasons'] = rr.get('reasons') or []
            c['reasons_total'] = rr.get('total_reasons') or 0
            c['derived'] = sorted(dv.DERIVED_COLS.get(key) or [])
            c['in_use'] = bool(c.get('fingerprint')) and c['fingerprint'] == live_fp.get(key)
            v = versions.get((key, c.get('fingerprint')))
            c['version'] = ({'label': v['version_label'], 'live': bool(v.get('active'))}
                            if v else None)
            c['accuracy'] = _version_accuracy(v, key) if v else None
            row = (rows_by_key or {}).get(key) or {}
            state = row.get('model_state')
            c['training'] = state if e['newest'] and not v and state in ('running', 'waiting') else None
            c['blocked'] = bool(e['newest'] and not v and state in ('blocked', 'failed'))
            rows.append(c)
        e['rows'] = rows
        e['cleared_labels'] = [k.title() for k in e.get('cleared') or []]
        for f in ('uploaded_rows', 'final_row_count', 'rows_corrected', 'rows_rejected', 'removed'):
            e[f] = sum(r.get(f) or 0 for r in rows)
        e['in_use'] = any(r['in_use'] for r in rows)
    return entries


# ── Facts per dataset ────────────────────────────────────────────────────────

def _accuracy():
    """{crop: {'pest': 0.56, 'severity': 0.63}} of the LIVE models."""
    from app import mlops
    out = {}
    try:
        rows = mlops.current_metrics() or []
    except Exception:                                           # noqa: BLE001
        return out
    for label, m in rows:
        low = str(label).lower()
        crop = next((c for c in CROPS if low.startswith(c)), None)
        if not crop or not isinstance(m, dict) or m.get('accuracy') is None:
            continue
        kind = 'severity' if 'severity' in low else 'pest'
        out.setdefault(crop, {})[kind] = m['accuracy']
    return out


def _forecast_error(crop):
    try:
        from app import forecast_quality
        q = forecast_quality.for_crop(crop.title())
        return q.get('mae') if q else None
    except Exception:                                           # noqa: BLE001
        return None


def _cleaning(summary):
    """Plain lines saying what cleaning changed, or [] (older imports did not
    record the breakdown; their row count is still shown)."""
    lines = []
    for item in (summary or {}).get('corrections') or []:
        cols = ', '.join('%s (%d)' % (c, n) for c, n in
                         sorted(item['columns'].items(), key=lambda kv: -kv[1]))
        lines.append({'kind': item['kind'], 'text': CORRECTION_TEXT.get(item['kind'], item['kind']),
                      'cells': item['cells'], 'columns': cols})
    return lines


def _crop_state(view, batch, holder, system):
    """(state, text, at, why) of one system (classifier/forecast) for one crop.

    state: running | waiting | succeeded | blocked | failed | not_produced | none
    'waiting' = part of the import still in progress, its turn not come yet.
    """
    row = next((r for r in view['outcomes'] if r['system'] == system), None) or {}
    state, text, at = row.get('state', 'none'), row.get('text', ''), row.get('at')
    if state == 'running':
        if system == 'forecast':
            return 'waiting', 'Runs right after the model.', at, []
        return 'running', 'Training now.', at, []
    if (holder and batch and view['key'] in batch['keys']
            and (not at or str(at) < batch['at'])):
        return 'waiting', 'Waiting for its turn in this import.', at, []
    return state, text, at, [w for w in row.get('why') or [] if w]


def _row(meta, view, batch, holder, accuracy):
    s = meta.get('last_summary') or {}
    key = meta['key']
    row = {
        'key': key, 'label': meta['label'], 'icon': meta['icon'],
        'description': meta.get('description'),
        'accent': meta['accent'], 'records': meta['records'], 'exists': meta['exists'],
        'status': meta['status'], 'modified': meta['modified'],
        'in_batch': bool(batch and key in batch['keys']),
        'filename': next((f['filename'] for f in (batch or {}).get('files') or []
                          if f['key'] == key), None),
        'imported_at': meta.get('summary_updated') if s else None,
        'uploaded': s.get('uploaded_rows'), 'kept': s.get('final_row_count'),
        'cleaned': s.get('rows_corrected'), 'duplicates': s.get('duplicates_removed'),
        'rejected': s.get('rows_rejected'),
        'cleaning': _cleaning(s),
        'reasons': (s.get('rejection_reasons') or {}).get('reasons') or [],
        'reasons_total': (s.get('rejection_reasons') or {}).get('total_reasons') or 0,
        'rejected_file': meta.get('rejected_file') if s.get('rows_rejected') else None,
        'derived': sorted(dv.DERIVED_COLS.get(key) or []),
        'import_failed': meta.get('import_failed'),
        'import_error': meta.get('import_error'),
        'is_crop': key in ds.TRACK_OF,
    }
    if row['is_crop'] and view:
        (row['model_state'], row['model_text'], row['model_at'],
         row['model_why']) = _crop_state(view, batch, holder, 'classifier')
        (row['forecast_state'], row['forecast_text'], _,
         row['forecast_why']) = _crop_state(view, batch, holder, 'forecast')
        row['accuracy'] = accuracy.get(key) or {}
        row['forecast_mae'] = _forecast_error(key)
        # A refusal by the readiness gate, or a trained version that is not
        # live: pipeline_view's status line, stated once, in the details.
        line = view.get('line') or {}
        row['line'] = line if line.get('kind') in ('blocked', 'candidate') else None
        if (row['line'] and line.get('kind') == 'blocked'
                and row['model_state'] not in ('running', 'waiting')):
            row['model_state'] = 'blocked'
        eda = next((s for s in view['stages'] if s['key'] == 'eda'), {})
        row['eda_state'] = eda.get('state', 'pending')
        row['eda_link'] = next((l['href'] for l in view['links'] if l['key'] == 'eda'), None)
    return row


# ── The one pipeline strip ───────────────────────────────────────────────────

def _fmt(n):
    return '{:,}'.format(int(n or 0))


def _short(row):
    return row['label'].split()[0]


def _system_step(rows, field, done_word, label, verb):
    """(state, detail) of one of the last three steps across the crops."""
    crops = [r for r in rows if r.get(field)]
    if not crops:
        return 'pending', 'Runs automatically after an import.'
    states = [r[field] for r in crops]

    def names(*want):
        return ', '.join(_short(r) for r in crops if r[field] in want)

    if 'running' in states:
        i = states.index('running')
        return 'running', '%s %s now (%d of %d).' % (verb, _short(crops[i]), i + 1, len(crops))
    if 'waiting' in states:
        return 'running', 'Waiting: %s.' % names('waiting')
    good = states.count('succeeded')
    if any(st in ('failed', 'blocked') for st in states):
        return 'warning', '%d of %d %s; not for %s.' % (good, len(states), done_word,
                                                        names('failed', 'blocked'))
    if 'not_produced' in states:
        return 'warning', '%d of %d %s; none made for %s.' % (good, len(states), done_word,
                                                              names('not_produced'))
    if good == len(states):
        n = len(states)
        return 'done', '%s %s.' % (label % (n, '' if n == 1 else 's'), done_word)
    return 'pending', 'Runs automatically after an import.'


def steps(rows, batch, holder):
    inb = [r for r in rows if r['in_batch']] if batch else []
    crop_rows = [r for r in rows if r['is_crop']
                 and (not batch or r['in_batch']
                      or (holder and holder.get('crop') == r['key']))]
    out = []
    if batch:
        n_files = len(batch.get('filenames') or []) or len(inb)
        out.append(('import', 'done', '%d file%s · %s' % (
            n_files, '' if n_files == 1 else 's', batch.get('at_label', ''))))
        checked = sum(r['uploaded'] or 0 for r in inb)
        rejected = sum(r['rejected'] or 0 for r in inb)
        out.append(('validation', 'done' if not rejected else 'warning',
                    '%s rows checked · %s rejected' % (_fmt(checked), _fmt(rejected))))
        out.append(('cleaning', 'done', '%s rows cleaned · %s duplicates removed' % (
            _fmt(sum(r['cleaned'] or 0 for r in inb)),
            _fmt(sum(r['duplicates'] or 0 for r in inb)))))
        n_crop = sum(1 for r in inb if r['is_crop'])
        out.append(('features', 'done' if n_crop else 'skipped',
                    ('%d crop dataset%s prepared' % (n_crop, '' if n_crop == 1 else 's'))
                    if n_crop else 'Nothing to prepare'))
    else:
        out.append(('import', 'pending', 'Choose your CSV files above.'))
        out.append(('validation', 'pending', 'Every column and row is checked.'))
        out.append(('cleaning', 'pending', 'Spaces, labels and duplicates fixed.'))
        out.append(('features', 'pending', 'Model columns re-derived.'))
    eda_rows = [dict(r, eda_sys={'done': 'succeeded', 'running': 'running',
                                 'failed': 'failed', 'skipped': 'failed'}.get(r.get('eda_state'), None))
                for r in crop_rows]
    for r in eda_rows:
        if r.get('model_state') == 'waiting':
            r['eda_sys'] = 'waiting'
    out.append(('eda',) + _system_step(eda_rows, 'eda_sys', 'taken', 'EDA for %d crop%s', 'Analysing'))
    out.append(('models',) + _system_step(crop_rows, 'model_state', 'live', '%d model%s', 'Training'))
    out.append(('forecast',) + _system_step(crop_rows, 'forecast_state', 'live', '%d forecast%s', 'Forecasting'))
    return [{'key': k, 'label': STEP_LABELS[k], 'state': st, 'detail': d} for k, st, d in out]


def build():
    """Everything the overview shows. Never raises for one bad source."""
    from app import pipeline_lock, pipeline_view
    holder = pipeline_lock.status()
    try:
        views = pipeline_view.all_views()['crops']
    except Exception:                                           # noqa: BLE001
        views = {}
    batch = last_batch()
    accuracy = _accuracy()
    rows = [_row(m, views.get(m['key']), batch, holder, accuracy) for m in ds.all_meta()
            if m['key'] in CROPS]
    try:
        files = history({r['key']: r for r in rows})
    except Exception:                                           # noqa: BLE001
        files = []
    return {'rows': rows, 'files': files, 'steps': steps(rows, batch, holder), 'batch': batch,
            'running': bool(holder),
            'holder_crop': (holder or {}).get('crop')}
