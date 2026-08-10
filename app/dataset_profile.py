"""Dataset Intelligence — read-only dataset HEALTH engine.

Answers one question: **is this dataset fit to train a model?** Computes,
dynamically from the files on disk, everything the Dataset Intelligence panels
show: profile counts, honest data-quality scores, validation outcome, missing
and duplicate detail, and coverage vocabularies. Nothing here mutates a
dataset, calls ``prepare()``, touches a model or writes to the database.

Deliberate division of labour with ``app.eda_analysis`` (Data Understanding),
which answers **what patterns exist in this dataset?**:
  * health facts (quality scores, validation, missing, duplicates, dictionary,
    readiness) live HERE and are not repeated there;
  * analytical facts (descriptive statistics, distributions, correlation,
    outliers, class balance, seasonality, relationships) live THERE and are not
    repeated here.
Each page cross-links to the other instead of restating it.

Quality formulas (all computed, never invented):
  * Completeness — 1 − blank cells in contract-required columns / expected cells.
  * Validity     — share of rows passing the SAME bounds/vocabulary rules the
                   import validator enforces (reuses dataset_validation
                   constants; vectorised, side-effect free).
  * Consistency  — share of checked categorical/temporal cells that match the
                   canonical vocabularies (taxonomy, growth stages, month 1–12,
                   plausible year). Derived columns are skipped — they are
                   regenerated at Prepare.
  * Duplicates   — 1 − exact duplicate rows / total rows.

Results are cached in-process keyed by the dataset's SHA-256 fingerprint, so
any import/record edit invalidates automatically (content hash changes).
"""
import os
import threading

import pandas as pd

from app import datasets as ds
from app import dataset_validation as dv
from app import dataset_dictionary as dd

# Real ground-truth records from the Balanga City Agriculture Office — the only
# source carrying Barangay / Variety, which the training tables do not track.
REAL_RECORDS_CSV = os.path.join(ds.BASE_DIR, 'data', 'raw',
                                'Pest-and-Disease-Data_Balanga-City-Bataan.csv')

_lock = threading.Lock()
_cache = {}   # key -> (fingerprint, real_records_mtime, payload)


# ── Helpers ──────────────────────────────────────────────────────────────────

def _num(series):
    """String series -> numeric (blank/garbage -> NaN)."""
    return pd.to_numeric(series.str.strip(), errors='coerce')


def _blank(series):
    return series.str.strip() == ''


def _pct(x):
    return round(float(x) * 100, 1)


def _real_records():
    """Tolerant read of the official records CSV (UTF-8 BOM, a newline inside
    the 'Area Affected' header, 'Growth stage' casing). Read-only; returns an
    empty frame when absent/unreadable."""
    if not os.path.exists(REAL_RECORDS_CSV):
        return pd.DataFrame()
    try:
        df = pd.read_csv(REAL_RECORDS_CSV, dtype=str, keep_default_na=False,
                         encoding='utf-8-sig')
    except Exception:                                       # noqa: BLE001
        return pd.DataFrame()
    df.columns = [' '.join(str(c).split()) for c in df.columns]
    return df


def _clean_unique(series):
    vals = series.str.strip()
    return sorted(v for v in vals.unique() if v)


# ── Quality ──────────────────────────────────────────────────────────────────

def _completeness(key, df):
    cols = [c for c in dd.COMPLETENESS_COLS_OF[key] if c in df.columns]
    total = len(df) * len(cols)
    if total == 0:
        return 100.0, 0
    missing = int(sum(_blank(df[c]).sum() for c in cols))
    return _pct(1 - missing / total), missing


def _validity(key, df):
    n = len(df)
    if n == 0:
        return 100.0, 0
    valid = pd.Series(True, index=df.index)

    bounds = dv._WEATHER_NUMERIC if key == 'weather' else dv._CROP_NUMERIC
    for col, (low, high, _desc) in bounds.items():
        if col not in df.columns:
            continue
        v = _num(df[col])
        ok = v.notna() & (v >= low)
        if high is not None:
            ok &= v <= high
        # Optional numerics may be blank (Area_Affected; every weather numeric).
        if col in dv.OPTIONAL_NUMERIC or key == 'weather':
            ok |= _blank(df[col])
        valid &= ok

    if {'tempmax', 'tempmin'} <= set(df.columns):
        tmax, tmin = _num(df['tempmax']), _num(df['tempmin'])
        both = tmax.notna() & tmin.notna()
        valid &= ~both | (tmax >= tmin)

    if key == 'weather':
        valid &= pd.to_datetime(df['datetime'].str.strip(),
                                errors='coerce').notna()
    else:
        valid &= df['severity'].str.strip().isin({'0', '1', '2'})
        valid &= df['Pest'].str.strip().isin(set(dv.valid_pests(key)))
        valid &= df['Growth_Stage'].str.strip().isin(set(dv.STAGE_MAP_OF[key]))
        if 'Crop' in df.columns:
            valid &= df['Crop'].str.strip() == dv.CROP_OF[key]

    n_invalid = int((~valid).sum())
    return _pct(valid.mean()), n_invalid


def _consistency(key, df):
    """Cell-level coherence of the categorical/temporal columns."""
    checks = []   # list of boolean Series (True = consistent cell)
    if key == 'weather':
        dt = pd.to_datetime(df['datetime'].str.strip(), errors='coerce')
        checks.append(dt.notna())
        checks.append(dt.dt.year.between(2000, 2100).fillna(False))
        names = df['name'].str.strip()
        modal = names.mode()
        if len(modal):
            checks.append(names == modal.iloc[0])
    else:
        checks.append(_num(df['Month']).between(1, 12).fillna(False))
        checks.append(_num(df['Year']).between(1900, 2200).fillna(False))
        checks.append(df['Pest'].str.strip().isin(set(dv.valid_pests(key))))
        checks.append(df['Growth_Stage'].str.strip()
                      .isin(set(dv.STAGE_MAP_OF[key])))
        checks.append(df['severity'].str.strip().isin({'0', '1', '2'}))
        if 'Crop' in df.columns:
            checks.append(df['Crop'].str.strip() == dv.CROP_OF[key])
    total = sum(len(c) for c in checks)
    if total == 0:
        return 100.0
    ok = sum(int(c.sum()) for c in checks)
    return _pct(ok / total)


def _quality(key, df):
    completeness, missing_required = _completeness(key, df)
    validity, invalid_rows = _validity(key, df)
    dup_rows = int(df.duplicated().sum())
    n = len(df)
    return {
        'completeness': completeness,
        'validity': validity,
        'consistency': _consistency(key, df),
        'uniqueness': _pct(1 - dup_rows / n) if n else 100.0,
        'missing_required': missing_required,
        'invalid_rows': invalid_rows,
        'duplicate_rows': dup_rows,
    }


# ── Coverage ─────────────────────────────────────────────────────────────────

def _stage_order(key):
    return list(dv.STAGE_MAP_OF.get(key, []))


def _coverage(key, df):
    if key == 'weather':
        dt = pd.to_datetime(df['datetime'].str.strip(), errors='coerce')
        years = sorted(int(y) for y in dt.dt.year.dropna().unique())
        months = sorted(int(m) for m in dt.dt.month.dropna().unique())
        return {
            'years': years,
            'months': months,
            'barangays': None,          # city-level export — N/A
            'barangay_note': 'city_level',
            'pests': None,
            'stages': None,
            'varieties': None,
        }

    years = sorted(int(y) for y in _num(df['Year']).dropna().unique())
    months = sorted(int(m) for m in _num(df['Month']).dropna().unique()
                    if 1 <= m <= 12)
    stages_present = set(_clean_unique(df['Growth_Stage']))
    # Keep the crop's canonical stage order, then any unexpected extras.
    stages = ([s for s in _stage_order(key) if s in stages_present]
              + sorted(stages_present - set(_stage_order(key))))

    # Barangay / Variety are only tracked in the official government records —
    # surfaced honestly with their source, never invented for training rows.
    real = _real_records()
    barangays, varieties = [], []
    if not real.empty and 'Crop' in real.columns:
        mine = real[real['Crop'].str.strip().str.lower()
                    == dv.CROP_OF[key].lower()]
        if 'Barangay' in mine.columns:
            barangays = _clean_unique(mine['Barangay'])
        if 'Variety' in mine.columns:
            varieties = _clean_unique(mine['Variety'])

    return {
        'years': years,
        'months': months,
        'barangays': barangays,
        'barangay_note': 'official_records',
        'pests': _clean_unique(df['Pest']),
        'stages': stages,
        'varieties': varieties,
    }


# ── Missing values & duplicates (health detail) ───────────────────────────────
# Descriptive statistics deliberately live on the Data Understanding page — the
# question here is "which cells are unusable?", not "how are values distributed?".

def _missing_by_column(key, df):
    """Blank cells per column, flagged by whether the column is contract-required.

    The file is read as text (dtype=str), so "missing" means an empty/whitespace
    cell — the same definition the completeness score and the import validator
    use. Optional columns are reported but never counted as a defect.
    """
    required = set(dd.COMPLETENESS_COLS_OF.get(key, []))
    n = len(df)
    rows = []
    for c in df.columns:
        blank = int(_blank(df[c]).sum())
        rows.append({
            'column': c,
            'missing': blank,
            'pct': round(100 * blank / n, 2) if n else 0.0,
            'required': c in required,
            # Only a required column with blanks blocks training.
            'blocking': bool(blank and c in required),
        })
    affected = [r for r in rows if r['missing'] > 0]
    return {
        'columns': rows,
        'affected': affected,
        'n_affected': len(affected),
        'n_blocking': len([r for r in affected if r['blocking']]),
        'clean': not affected,
    }


def _duplicates(df, sample_limit=8, sample_cols=8):
    """Exact duplicate rows + a small sample, so an administrator can see what
    was matched. Reported only — this page never edits a dataset."""
    n = len(df)
    dup_first = df.duplicated()
    n_dup = int(dup_first.sum())
    cols = list(df.columns[:sample_cols])
    sample = (df[df.duplicated(keep=False)].head(sample_limit)[cols]
              .astype(str).to_dict(orient='records')) if n_dup else []
    return {
        'duplicate_rows': n_dup,
        'duplicate_pct': round(100 * n_dup / n, 2) if n else 0.0,
        'sample_columns': cols,
        'sample_rows': sample,
    }


# ── Validation status ────────────────────────────────────────────────────────

def _validation(key, meta, quality):
    """Outcome of the last import pipeline run + the live invalid-row count.

    Reuses ``datasets.pipeline_stages`` — the SAME derivation the Dataset
    Management cards show — so the two pages can never disagree about whether a
    dataset passed validation. Adds nothing but the live rule-check counts this
    engine already computes.
    """
    state = ds.read_state(key)
    summary = state.get('summary') or {}
    stages = ds.pipeline_stages(meta)
    by_key = {s['key']: s for s in stages}
    return {
        'status': meta['status'],
        'stages': stages,
        'validation_stage': by_key.get('validation'),
        'ran': bool(summary),
        'summary_updated': meta.get('summary_updated'),
        'summary_current': ds.summary_describes_current_file(meta),
        'uploaded_rows': summary.get('uploaded_rows'),
        'rows_rejected': summary.get('rows_rejected'),
        'rejected_file': state.get('rejected_file'),
        'error': summary.get('error'),
        # Live re-check of the file on disk (not the import-time snapshot).
        'invalid_rows_now': quality['invalid_rows'],
        'checked_rules': ('date parsing, numeric bounds and station name'
                          if key == 'weather' else
                          'numeric bounds, severity 0–2, known pest/disease '
                          'names, known growth stages and crop match'),
    }


# ── Profile ──────────────────────────────────────────────────────────────────

def _profile(key, df, meta, quality, coverage):
    n = len(df)
    if key == 'weather':
        real, synth = n, 0     # observational export — no synthetic rows
        n_pests = None
    else:
        real = int((df['is_real'].str.strip() == '1').sum())
        synth = n - real
        n_pests = int(df['Pest'].str.strip().replace('', pd.NA).nunique())

    years = coverage['years']
    if key == 'weather':
        dt = pd.to_datetime(df['datetime'].str.strip(), errors='coerce').dropna()
        date_coverage = (f"{dt.min():%b %d, %Y} – {dt.max():%b %d, %Y}"
                         if len(dt) else '—')
    else:
        date_coverage = (f"{years[0]}–{years[-1]}" if len(years) > 1
                         else (str(years[0]) if years else '—'))

    barangays = coverage['barangays']
    return {
        'total_rows': n,
        'total_columns': len(df.columns),
        'date_coverage': date_coverage,
        'n_barangays': len(barangays) if barangays else None,
        'n_pest_classes': n_pests,
        'missing_required': quality['missing_required'],
        'duplicate_rows': quality['duplicate_rows'],
        'real_records': real,
        'synthetic_records': synth,
        'last_updated': meta['modified'],
        'fingerprint': ds.fingerprint(key),
        'prepared_status': meta['status'],
    }


# ── Public API ───────────────────────────────────────────────────────────────

def get_profile(key):
    """Full Dataset Intelligence payload for one managed dataset (cached by
    file fingerprint; JSON-serialisable)."""
    if key not in ds.DATASETS:
        raise KeyError(key)

    fp = ds.fingerprint(key)
    real_mtime = (os.path.getmtime(REAL_RECORDS_CSV)
                  if os.path.exists(REAL_RECORDS_CSV) else 0)
    with _lock:
        hit = _cache.get(key)
        if hit and hit[0] == fp and hit[1] == real_mtime:
            return hit[2]

    if fp is None:
        return {'exists': False, 'error': 'Dataset file not found.'}

    df = ds.read_df(key)
    meta = ds.get_meta(key)
    quality = _quality(key, df)
    coverage = _coverage(key, df)
    payload = {
        'exists': True,
        'key': key,
        'label': meta['label'],
        'profile': _profile(key, df, meta, quality, coverage),
        'quality': quality,
        'validation': _validation(key, meta, quality),
        'missing': _missing_by_column(key, df),
        'duplicates': _duplicates(df),
        'coverage': coverage,
        'dictionary': dd.get_dictionary(key),
    }
    with _lock:
        _cache[key] = (fp, real_mtime, payload)
    return payload
