"""One import for all datasets: Rice, Mango, Eggplant and Weather together.

The administrator picks one or more CSV files in a single step. Each file is
recognised by its columns -- the same column contract each dataset's import
already enforces -- and Mango vs Eggplant (whose columns are identical) by the
value in their Crop column, or failing that by the file name. Then every
recognised file goes through exactly the import it always went through
(datasets.prepare_import: validate, clean, feature engineering, backup,
verify), and the crops that changed are retrained one after another, each
followed by its forecast, all inside ONE pipeline lock.

ALL OR NOTHING BEFORE ANYTHING IS WRITTEN. Every file is checked first with the
same dry run "Check file first" uses (datasets.preview_import, writes nothing).
If any file is unrecognised, duplicated, or would import zero rows, the whole
import is refused and no dataset changes. That keeps the crops consistent: an
administrator never ends up with new Rice data but old Mango data because the
third file of four had a typo.
"""
import io
import os

import pandas as pd
from werkzeug.datastructures import FileStorage

from app import datasets as ds

#: The order files are imported and crops retrained in, whatever order they
#: were picked in.
ORDER = ('rice', 'mango', 'eggplant', 'weather')
CROP_VALUES = {'mango': 'mango', 'eggplant': 'eggplant'}
NAME_HINTS = {'rice': ('rice', 'palay'), 'mango': ('mango', 'mangga'),
              'eggplant': ('eggplant', 'talong'), 'weather': ('weather', 'panahon')}
MAX_FILES = len(ORDER)


class Upload:
    """One picked file, read once into memory so it can be checked, then
    imported, from the same bytes (a request stream can be read only once)."""

    def __init__(self, filename, data):
        self.filename = os.path.basename(filename or '') or 'upload.csv'
        self.data = data

    def storage(self):
        return FileStorage(stream=io.BytesIO(self.data), filename=self.filename)

    @classmethod
    def from_storage(cls, fs):
        return cls(fs.filename, fs.read())


def _read_head(upload):
    """(columns, crop_values) without trusting the file: any parse error
    leaves both empty and the dataset check reports it properly."""
    try:
        df = pd.read_csv(io.BytesIO(upload.data), dtype=str, keep_default_na=False,
                         encoding='utf-8-sig')
    except Exception:                                           # noqa: BLE001
        return [], set()
    crops = set()
    if 'Crop' in df.columns:
        crops = {str(v).strip().lower() for v in df['Crop'] if str(v).strip()}
    return list(df.columns), crops


def _name_hint(filename):
    low = filename.lower()
    hits = [k for k, words in NAME_HINTS.items() if any(w in low for w in words)]
    return hits[0] if len(hits) == 1 else None


def identify(upload):
    """(dataset key or None, reason). The reason explains a None in plain words."""
    cols, crops = _read_head(upload)
    if not cols:
        return None, 'This file could not be read as a CSV.'
    got = set(cols)
    exact = [k for k in ORDER if set(ds.DATASETS[k]['expected_columns']) == got]
    if not exact:
        # Closest dataset by shared columns, so the message can say what the
        # file looks like and what it is missing.
        best = max(ORDER, key=lambda k: len(got & set(ds.DATASETS[k]['expected_columns'])))
        share = (len(got & set(ds.DATASETS[best]['expected_columns']))
                 / len(ds.DATASETS[best]['expected_columns']))
        if share >= 0.6:
            return best, None          # recognised; the import check names the problem
        return None, ('Its columns do not match the Rice, Mango, Eggplant or '
                      'Weather dataset.')
    if len(exact) == 1:
        return exact[0], None
    # Mango and Eggplant share their columns: the Crop column decides.
    by_crop = [k for k in exact if CROP_VALUES.get(k) in crops]
    if len(by_crop) == 1 and len(crops) == 1:
        return by_crop[0], None
    if len(by_crop) > 1 or len(crops) > 1:
        return None, ('It mixes rows of more than one crop (%s). Put each crop '
                      'in its own file.' % ', '.join(sorted(c.title() for c in crops)))
    hint = _name_hint(upload.filename)
    if hint in exact:
        return hint, None
    return None, ('It could be Mango or Eggplant, but its Crop column is empty or '
                  'unknown. Fill in the Crop column, or put "mango" or "eggplant" '
                  'in the file name.')


def check(uploads):
    """Check every file without writing anything.

    Returns {'ok': bool, 'files': [...], 'errors': [...]}: one row per file
    (detected dataset, rows kept / rejected, or why it cannot be imported),
    plus problems with the set as a whole (no files, too many, two files for
    one dataset). `ok` is True only when EVERYTHING would import.
    """
    rows, errors = [], []
    if not uploads:
        errors.append('Choose at least one CSV file.')
    if len(uploads) > MAX_FILES:
        errors.append('Choose at most %d files: one each for Rice, Mango, '
                      'Eggplant and Weather.' % MAX_FILES)
    seen = {}
    for up in uploads:
        row = {'filename': up.filename, 'key': None, 'label': None, 'ok': False}
        if not up.filename.lower().endswith('.csv'):
            row['error'] = 'Only .csv files can be imported.'
            rows.append(row)
            continue
        key, why = identify(up)
        if key is None:
            row['error'] = why
            rows.append(row)
            continue
        row.update(key=key, label=ds.DATASETS[key]['label'])
        seen.setdefault(key, []).append(up.filename)
        pv = ds.preview_import(key, up.storage())
        if not pv.get('ok'):
            row['error'] = pv.get('error')
        elif not pv.get('would_commit'):
            row['error'] = ('No valid rows would remain after validation '
                            '(%d uploaded, %d rejected).'
                            % (pv['uploaded_rows'], pv['would_reject']))
            row['rejection_reasons'] = pv.get('rejection_reasons')
        else:
            row.update(ok=True, uploaded=pv['uploaded_rows'], keep=pv['would_keep'],
                       reject=pv['would_reject'], corrected=pv['rows_corrected'],
                       rejection_reasons=pv.get('rejection_reasons'))
        rows.append(row)
    for key, names in seen.items():
        if len(names) > 1:
            errors.append('%s was picked more than once (%s). Choose one file '
                          'per dataset.' % (ds.DATASETS[key]['label'], ', '.join(names)))
    rows.sort(key=lambda r: (ORDER.index(r['key']) if r['key'] else len(ORDER),
                             r['filename']))
    ok = bool(rows) and not errors and all(r['ok'] for r in rows)
    return {'ok': ok, 'files': rows, 'errors': errors}


def by_dataset(uploads, checked):
    """[(key, Upload)] in ORDER, from a check() that passed."""
    lookup = {}
    for up in uploads:
        key, _ = identify(up)
        lookup[key] = up
    return [(r['key'], lookup[r['key']]) for r in checked['files']]


def crops_in(checked):
    """The crop datasets (those that train a model) in a check result."""
    return [r['key'] for r in checked['files']
            if r['key'] in ds.TRACK_OF]
