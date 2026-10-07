"""ONE dataset for the whole system: one file, one Import, one Remove, one Restore.

The administrator works with a single training dataset. Each row says which
crop it is about (the Crop column: Rice, Mango or Eggplant), and the file as a
whole IS the dataset:

  * IMPORT replaces the whole dataset. A crop with rows in the file gets them
    (validated, cleaned and prepared exactly as before); a crop with NO rows in
    the file is cleared -- its data, model and forecast are taken down -- so
    after importing a Rice-only file the system has Rice data and nothing else.
    The check before importing says so in plain words, with the row counts
    that would be lost.
  * REMOVE clears every crop at once (data, model, forecast).
  * RESTORE puts the whole dataset back the way it was before any import or
    removal: every such action first records a restore point naming each
    crop's backup (or that the crop was empty then).

Behind the scenes nothing downstream changed: each crop is still stored in its
own file and trained by its own model, because the crops have different pests
-- one model for all three could predict a mango disease for a rice field.
The split happens here, on import; the join happens here, on export.

Old separate files (a Rice file, a Mango file, an Eggplant file) are accepted
too, picked together: they are combined into one dataset the same way.

The Weather dataset is not part of it: every row carries its own weather.
Rows without weather are rejected by the usual row checks.

Every write runs inside ONE pipeline lock the caller holds, and the crops that
changed then retrain one after another under that same lock.
"""
import io
import json
import ntpath
import os
from datetime import datetime

import pandas as pd
from werkzeug.datastructures import FileStorage

from app import dataset_restore as dr
from app import dataset_validation as dv
from app import datasets as ds

CROPS = ('rice', 'mango', 'eggplant')
CROP_NAME = {'rice': 'Rice', 'mango': 'Mango', 'eggplant': 'Eggplant'}
#: Accepted spellings of each crop in the Crop column (case-insensitive).
CROP_WORDS = {'rice': 'rice', 'palay': 'rice', 'mango': 'mango', 'mangga': 'mango',
              'eggplant': 'eggplant', 'talong': 'eggplant'}

REQUIRED = ['Crop', 'Year', 'Month', 'Growth_Stage', 'Pest', 'severity',
            'temp', 'tempmax', 'tempmin', 'humidity', 'rainfall']
OPTIONAL = ['Area_Affected', 'is_real', 'source', 'label_source',
            'synthetic_reason', 'generation_method']
#: Columns the system works out itself; accepted (an exported file has them)
#: but always recomputed.
DERIVED = sorted(set().union(*(dv.DERIVED_COLS.get(k, set()) for k in CROPS)))
COLUMNS = REQUIRED[:6] + ['Area_Affected'] + REQUIRED[6:] + OPTIONAL[1:]

POINTS_NAME = '_restore_points.json'
POINTS_KEEP = 50
REJECTED_DIR = '_combined'
MAX_FILES = 6


class Upload:
    """One picked file, read once so it can be checked and then imported."""

    def __init__(self, filename, data):
        self.filename = ntpath.basename(str(filename or '')) or 'upload.csv'
        self.data = data

    @classmethod
    def from_storage(cls, fs):
        return cls(fs.filename, fs.read())


# ── Reading files into one table ─────────────────────────────────────────────

def _read(upload):
    return pd.read_csv(io.BytesIO(upload.data), dtype=str, keep_default_na=False,
                       encoding='utf-8-sig')


def _canonical_columns(df):
    """Match headers case-insensitively to the known names."""
    known = {c.lower(): c for c in COLUMNS + DERIVED}
    return df.rename(columns={c: known.get(str(c).strip().lower(), str(c).strip())
                              for c in df.columns})


def _single_crop_of(df, filename):
    """For an old per-crop file (no Crop column): which crop, or None."""
    cols = set(df.columns)
    rice_cols = set(ds.DATASETS['rice']['expected_columns'])
    if 'pest_label' in cols or cols == rice_cols:
        return 'rice'
    low = filename.lower()
    hits = [k for w, k in CROP_WORDS.items() if w in low]
    return hits[0] if len(set(hits)) == 1 else None


def load(uploads):
    """(table, errors). One combined table with a `_file` and `_row` column
    saying where each row came from; errors are problems with whole files."""
    frames, errors = [], []
    if not uploads:
        return None, ['Choose your dataset file.']
    if len(uploads) > MAX_FILES:
        return None, ['Choose at most %d files.' % MAX_FILES]
    for up in uploads:
        if not up.filename.lower().endswith('.csv'):
            errors.append('%s: only .csv files can be imported.' % up.filename)
            continue
        try:
            df = _canonical_columns(_read(up))
        except Exception as exc:                                # noqa: BLE001
            errors.append('%s: not a readable CSV file (%s).' % (up.filename, exc))
            continue
        if 'Crop' not in df.columns:
            crop = _single_crop_of(df, up.filename)
            if crop is None:
                errors.append('%s: there is no Crop column, so the system cannot '
                              'tell which crop each row is. Add a Crop column '
                              '(Rice, Mango or Eggplant).' % up.filename)
                continue
            df.insert(0, 'Crop', CROP_NAME[crop])
        missing = [c for c in REQUIRED if c not in df.columns]
        unknown = [c for c in df.columns if c not in COLUMNS + DERIVED]
        if missing or unknown:
            parts = []
            if missing:
                parts.append('missing columns: ' + ', '.join(missing))
            if unknown:
                parts.append('unexpected columns: ' + ', '.join(unknown))
            errors.append('%s: %s. Download the template to see the columns.'
                          % (up.filename, '; '.join(parts)))
            continue
        df['_file'] = up.filename
        df['_row'] = range(2, len(df) + 2)          # line number in that file
        frames.append(df)
    if errors:
        return None, errors
    table = pd.concat(frames, ignore_index=True).fillna('')
    return table, []


def split(table):
    """({crop: (per-crop frame in that crop's stored columns, [(file, row)])},
    unknown) -- `unknown` lists rows whose Crop is empty or not a known crop."""
    crop_key = table['Crop'].map(lambda v: CROP_WORDS.get(str(v).strip().lower()))
    unknown = table[crop_key.isna()]
    parts = {}
    for key in CROPS:
        rows = table[crop_key == key]
        if rows.empty:
            continue
        cols = ds.DATASETS[key]['expected_columns']
        out = pd.DataFrame({c: (rows[c].values if c in rows.columns else '')
                            for c in cols}, columns=cols)
        if 'Crop' in cols:
            out['Crop'] = CROP_NAME[key]
        parts[key] = (out.reset_index(drop=True),
                      list(zip(rows['_file'], rows['_row'])))
    return parts, [{'file': f, 'row': int(r), 'crop': str(c)}
                   for f, r, c in zip(unknown['_file'], unknown['_row'], unknown['Crop'])]


def _storage(key, frame):
    return FileStorage(stream=io.BytesIO(frame.to_csv(index=False).encode('utf-8')),
                       filename='%s.csv' % key)


def _where(origin, row_number):
    """'file.csv row 12' for a per-crop row number (line in the split file)."""
    i = int(row_number) - 2
    if 0 <= i < len(origin):
        f, r = origin[i]
        return '%s row %d' % (f, r)
    return 'row %s' % row_number


def current_records():
    """{crop: rows in use now} for the crops that have data."""
    out = {}
    for m in ds.all_meta():
        if m['key'] in CROPS and m['exists']:
            out[m['key']] = m['records']
    return out


# ── Checking (writes nothing) ────────────────────────────────────────────────

def check(uploads):
    """What importing these files WOULD do. Writes nothing, takes no lock.

    {'ok', 'errors', 'files', 'total_rows', 'crops': [...], 'unknown': [...],
     'will_clear': [{key, label, records}]}. `ok` only when every crop in the
    file would keep at least one row and no file has a structural problem.
    """
    table, errors = load(uploads)
    out = {'ok': False, 'errors': errors, 'files': [u.filename for u in uploads or []],
           'total_rows': 0, 'crops': [], 'unknown': [], 'will_clear': []}
    if errors:
        return out
    parts, unknown = split(table)
    out['total_rows'] = int(len(table))
    out['unknown'] = unknown[:20]
    out['unknown_count'] = len(unknown)
    if not parts:
        out['errors'] = ['No row says Rice, Mango or Eggplant in the Crop column.']
        return out
    for key in CROPS:
        if key not in parts:
            continue
        frame, origin = parts[key]
        pv = ds.preview_import(key, _storage(key, frame))
        row = {'key': key, 'label': CROP_NAME[key], 'rows': int(len(frame))}
        if not pv.get('ok'):
            row.update(ok=False, error=pv.get('error'))
        else:
            reasons = (pv.get('rejection_reasons') or {})
            for r in reasons.get('reasons') or []:
                if r.get('example_row'):
                    r['example_row'] = _where(origin, r['example_row'])
            row.update(ok=bool(pv.get('would_commit')), keep=pv['would_keep'],
                       reject=pv['would_reject'], corrected=pv['rows_corrected'],
                       weather_filled=pv.get('weather_filled', 0),
                       rejection_reasons=reasons)
            if not pv.get('would_commit'):
                row['error'] = 'No %s row passed the checks.' % CROP_NAME[key]
        out['crops'].append(row)
    now = current_records()
    out['will_clear'] = [{'key': k, 'label': CROP_NAME[k], 'records': n}
                         for k, n in now.items() if k not in parts]
    refusal = _clear_refusal([c['key'] for c in out['will_clear']])
    if refusal:
        out['errors'].append(refusal)
    out['ok'] = not out['errors'] and all(c['ok'] for c in out['crops'])
    return out


def _clear_refusal(keys):
    """Why clearing these crops is not possible now, or None. Same question the
    removal cascade asks before it touches anything."""
    from app import forecast_ops, model_removal
    for key in keys:
        mt, ft = dr._cascade_targets(key)
        if mt and model_removal.served_by_legacy(mt):
            mt = None                     # kept in place, see _clear
        if mt and model_removal.artifacts_present(mt):
            reason = model_removal.remove_refusal(mt)
            if reason:
                return 'The %s model cannot be removed right now: %s' % (CROP_NAME[key], reason)
        if ft and forecast_ops.active_version(ft) is not None:
            reason = forecast_ops.remove_refusal(ft)
            if reason:
                return 'The %s forecast cannot be removed right now: %s' % (CROP_NAME[key], reason)
    return None


# ── Restore points ───────────────────────────────────────────────────────────

def _points_path():
    return os.path.join(ds.STATE_DIR, POINTS_NAME)


def restore_points():
    """Newest first: [{id, at, at_label, by, reason, files: {crop: snapshot|None},
    records: {crop: n}}]."""
    try:
        with open(_points_path(), encoding='utf-8') as fh:
            data = json.load(fh)
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _save_point(reason, files, records, username):
    now = datetime.now()
    point = {'id': now.strftime('%Y%m%d%H%M%S%f'), 'at': now.isoformat(timespec='seconds'),
             'at_label': now.strftime('%d %b %Y, %I:%M %p'), 'by': username,
             'reason': reason, 'files': files, 'records': records}
    points = [point] + restore_points()
    os.makedirs(ds.STATE_DIR, exist_ok=True)
    tmp = _points_path() + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(points[:POINTS_KEEP], fh)
    os.replace(tmp, _points_path())
    return point


def _clear(key, username, token):
    """Take one crop down (data + model + forecast). Returns (ok, message,
    snapshot)."""
    if not os.path.isfile(ds.DATASETS[key]['path']):
        return True, '', None
    ok, message, result = dr._remove_cascade_locked(key, username, token,
                                                    keep_legacy_model=True)
    return ok, message, result.get('snapshot')


# ── Import ───────────────────────────────────────────────────────────────────

def _combined_rejected(parts_done):
    """One rejected-rows report for the whole import, rows numbered by the
    file they came from. Returns its filename or None."""
    frames = []
    for key, (summary, origin) in parts_done.items():
        name = summary.get('rejected_file')
        path = ds.rejected_path(key, name) if name else None
        if not path:
            continue
        rej = pd.read_csv(path, dtype=str, keep_default_na=False)
        if '_row_number' in rej.columns:
            rej.insert(0, '_where', [_where(origin, r) for r in rej['_row_number']])
            rej = rej.drop(columns=['_row_number'])
        rej.insert(0, '_crop', CROP_NAME[key])
        frames.append(rej)
    return frames


def _save_report(frames, unknown):
    if unknown:
        frames = frames + [pd.DataFrame({
            '_crop': [u['crop'] for u in unknown],
            '_where': ['%s row %d' % (u['file'], u['row']) for u in unknown],
            '_reason': ['Crop "%s" is not Rice, Mango or Eggplant' % u['crop']
                        if str(u['crop']).strip() else 'Crop is empty'
                        for u in unknown]})]
    if not frames:
        return None
    dest = os.path.join(ds.BACKUP_ROOT, REJECTED_DIR)
    os.makedirs(dest, exist_ok=True)
    name = 'rejected_%s.csv' % datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    pd.concat(frames, ignore_index=True).fillna('').to_csv(
        os.path.join(dest, name), index=False, encoding='utf-8')
    return name


def report_path(filename):
    dest = os.path.abspath(os.path.join(ds.BACKUP_ROOT, REJECTED_DIR))
    full = os.path.abspath(os.path.join(dest, os.path.basename(filename or '')))
    if os.path.dirname(full) != dest or not os.path.isfile(full):
        return None
    return full


def import_files(uploads, username, token):
    """Replace the whole dataset with these files, inside the caller's lock.

    Returns {'ok', 'errors', 'imported': {crop: summary}, 'cleared': [crop],
    'failed': [text], 'point': restore point, 'report': filename, ...}.
    Re-checks everything first: any problem refuses the import before a byte
    is written.
    """
    checked = check(uploads)
    result = {'ok': False, 'errors': list(checked['errors']), 'checked': checked,
              'imported': {}, 'cleared': [], 'failed': [], 'point': None, 'report': None}
    if not checked['ok']:
        result['errors'] += ['%s: %s' % (c['label'], c.get('error'))
                             for c in checked['crops'] if not c['ok']]
        return result
    table, _ = load(uploads)
    parts, unknown = split(table)
    before = current_records()
    files, done = {}, {}
    for key in CROPS:
        if key in parts:
            frame, origin = parts[key]
            try:
                summary = ds.prepare_import(key, _storage(key, frame), lock_token=token)
            except Exception as exc:                            # noqa: BLE001
                result['failed'].append('%s (%s)' % (CROP_NAME[key], exc))
                continue
            if not summary.get('committed'):
                result['failed'].append('%s (no valid rows)' % CROP_NAME[key])
                continue
            for r in (summary.get('rejection_reasons') or {}).get('reasons') or []:
                if r.get('example_row'):
                    r['example_row'] = _where(origin, r['example_row'])
            files[key] = summary.get('backup')
            done[key] = (summary, origin)
            result['imported'][key] = summary
        elif key in before:
            ok, message, snapshot = _clear(key, username, token)
            files[key] = snapshot
            if ok:
                result['cleared'].append(key)
            else:
                result['failed'].append('%s could not be cleared: %s' % (CROP_NAME[key], message))
    for key in CROPS:
        files.setdefault(key, None)
    result['report'] = _save_report(_combined_rejected(done), unknown)
    result['unknown'] = len(unknown)
    if result['imported'] or result['cleared']:
        result['point'] = _save_point(
            'Before importing %s' % ', '.join(u.filename for u in uploads),
            files, before, username)
    result['ok'] = bool(result['imported'])
    return result


# ── Remove and restore ───────────────────────────────────────────────────────

def remove_all(username, token):
    """Clear every crop. Returns (ok, message, point)."""
    before = current_records()
    if not before:
        return False, 'There is no dataset to remove.', None
    files, failed = {k: None for k in CROPS}, []
    for key in before:
        ok, message, snapshot = _clear(key, username, token)
        files[key] = snapshot
        if not ok:
            failed.append('%s: %s' % (CROP_NAME[key], message))
    point = _save_point('Before removing the dataset', files, before, username)
    if failed:
        return False, 'Part of the dataset could not be removed: ' + ' '.join(failed), point
    return True, ('The dataset was removed (%s), with its models and forecasts. '
                  'Restore brings it all back.'
                  % ', '.join('%s %s rows' % (CROP_NAME[k], '{:,}'.format(n))
                              for k, n in before.items())), point


def restore(point_id, username, token):
    """Put the whole dataset back as it was at a restore point.

    Returns (ok, message, restored crops). Itself undoable: the current state
    is recorded as a new restore point first.
    """
    point = next((p for p in restore_points() if p['id'] == point_id), None)
    if point is None:
        return False, 'That restore point could not be found.', []
    for key, snap in point['files'].items():
        if snap and dr.snapshot_path(key, snap) is None:
            return False, ('The %s backup of that restore point is missing, so '
                           'nothing was changed.' % CROP_NAME.get(key, key)), []
    before = current_records()
    pre = {k: (ds.backup(k) if k in before else None) for k in CROPS}
    restored, failed = [], []
    for key in CROPS:
        snap = point['files'].get(key)
        if snap:
            ok, message = dr._restore_unlocked(key, snap)
            if ok:
                restored.append(key)
            else:
                failed.append('%s: %s' % (CROP_NAME[key], message))
        elif key in before:
            ok, message, _ = _clear(key, username, token)
            if not ok:
                failed.append('%s: %s' % (CROP_NAME[key], message))
    _save_point('Before restoring the dataset from %s' % point['at_label'], pre, before, username)
    if failed:
        return False, 'Part of the dataset could not be restored: ' + ' '.join(failed), restored
    return True, ('The dataset is back as it was on %s.' % point['at_label']), restored


# ── Export and template ──────────────────────────────────────────────────────

def export_csv():
    """The whole dataset as one CSV in the import format."""
    frames = []
    for key in CROPS:
        path = ds.DATASETS[key]['path']
        if not os.path.isfile(path):
            continue
        df = pd.read_csv(path, dtype=str, keep_default_na=False)
        df['Crop'] = CROP_NAME[key]
        frames.append(df.reindex(columns=COLUMNS, fill_value=''))
    if not frames:
        return ','.join(COLUMNS) + '\n'
    return pd.concat(frames, ignore_index=True).to_csv(index=False)


def template_csv():
    return ','.join(COLUMNS) + '\n'
