"""Dataset validation, cleaning, and preparation engine.

This module owns the *value-level* rules for the managed datasets. It reuses the
project's existing feature logic and NEVER duplicates a transform:

  * ``feature_engineering``  — the shared classifiers and ``derive_features``,
    the PURE half of the Rice feature pipeline: identical transforms, but it
    writes no file and no model artifact (see the SELF_PERSISTS note below for
    why preparing a dataset must never touch the deployed encoder artifacts).
  * ``build_crop_datasets``  — the per-crop growth-stage encodings
    (``MANGO_STAGES`` / ``EGGPLANT_STAGES``).
  * ``pest_taxonomy``        — the canonical Crop -> {Pest, Disease} vocabulary.
  * ``data_preprocessing``   — the month-name -> integer map.

Separation of concerns: ``app.datasets`` owns the column contract, backups and
atomic file writes; this module only receives an already schema-checked
DataFrame and returns cleaned / rejected rows plus a prepared (feature-derived)
frame. That keeps the two modules free of a circular import.

Public API
  clean_and_validate(key, df)          -> (clean_df, rejected_df, summary)
  prepare(key, clean_df, source_name)  -> prepared_df (final on-disk shape)
  prepare_row(key, row, pest_map)      -> prepared single record
  SELF_PERSISTS                        -> keys whose prepare() also writes model
                                          artifacts
"""
import ntpath
import os
import sys
import time
from difflib import get_close_matches

import pandas as pd

# The feature modules live under src/. app.routes adds this too, but this module
# may be imported (via app.datasets) before app.routes runs, so ensure it here.
_SRC = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'src')
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

import feature_engineering as fe                      # noqa: E402
from build_crop_datasets import MANGO_STAGES, EGGPLANT_STAGES  # noqa: E402
from pest_taxonomy import CROP_OUTBREAKS              # noqa: E402
from data_preprocessing import MONTH_MAP             # noqa: E402


# ── Per-dataset metadata ─────────────────────────────────────────────────────

# Crop label carried by each managed training dataset.
CROP_OF = {'rice': 'Rice', 'mango': 'Mango', 'eggplant': 'Eggplant'}

# Growth-stage vocabulary per crop (reused, not redefined).
STAGE_MAP_OF = {
    'rice':     fe.GROWTH_STAGE_ORDER,
    'mango':    MANGO_STAGES,
    'eggplant': EGGPLANT_STAGES,
}

# Columns that are DERIVED from base inputs. Their uploaded values are ignored
# (re-derived in prepare()), so they are never value-validated.
DERIVED_COLS = {
    'rice':     {'temp_range', 'humidity_risk', 'season', 'growth_stage_enc',
                 'pest_label'},
    'mango':    {'temp_range', 'humidity_risk', 'season', 'growth_stage_enc'},
    'eggplant': {'temp_range', 'humidity_risk', 'season', 'growth_stage_enc'},
    'weather':  set(),
}

# Provenance / bookkeeping columns: kept verbatim, never invented, not required.
# A cell that ARRIVES WITH A VALUE is never rewritten — that half of the rule is
# absolute. Only the EMPTY case changed: prepare() / prepare_row() fill a blank
# cell with a token that states what is actually known about how the row got
# here (see the "Provenance defaulting" section below), because a blank was being
# read by every consumer as "computer-generated", a claim the blank never made.
# `is_real` is the one exception to "not value-checked": unlike the free-text
# three it is read as a NUMBER by the provenance counters, so it is validated in
# clean_and_validate (see that check for what breaks otherwise) and its decimal
# spelling is canonicalised there — '1.0' -> '1', the same value written
# differently, never a different value.
PROVENANCE_COLS = {'is_real', 'source', 'label_source', 'synthetic_reason',
                   'generation_method'}

# Numeric bounds: column -> (low, high or None, human description). Shared across
# the crop datasets; the weather dataset uses its own subset below.
_CROP_NUMERIC = {
    'Year':          (1900, 2200, 'a 4-digit year'),
    'Month':         (1, 12, 'a month from 1 to 12'),
    'temp':          (0, 60, 'temperature in °C'),
    'tempmax':       (0, 65, 'max temperature in °C'),
    'tempmin':       (-5, 60, 'min temperature in °C'),
    'humidity':      (0, 100, 'relative humidity 0–100%'),
    'rainfall':      (0, None, 'non-negative rainfall (mm)'),
    'Area_Affected': (0, None, 'a non-negative area'),
}

# The auxiliary Weather Data.csv (Visual Crossing export) is in FAHRENHEIT, unlike
# the Celsius training data — so temperature bounds are deliberately wide enough to
# accept °F while still catching corrupt values. Weather feeds analytics only.
_WEATHER_NUMERIC = {
    'tempmax':  (0, 140, 'max temperature'),
    'tempmin':  (0, 120, 'min temperature'),
    'temp':     (0, 130, 'temperature'),
    'humidity': (0, 100, 'relative humidity 0–100%'),
    'precip':   (0, None, 'non-negative precipitation'),
}

# Numeric columns that may legitimately be blank on some rows (not required).
#   * Area_Affected — only the real anchor rows in the crop datasets carry it;
#     synthetic observation rows have none, so a blank must not be rejected.
#   * Every weather numeric is optional (analytics-only; only datetime is required).
OPTIONAL_NUMERIC = {'Area_Affected'}

# prepare() for these keys would write model artifacts to disk as a side effect.
#
# DELIBERATELY EMPTY. Rice used to be listed here because prepare() called
# feature_engineering.run_feature_engineering(), which regenerates
# pest_label_map.pkl / pest_categories.pkl / severity_thresholds.pkl — artifacts
# the DEPLOYED classifier reads at inference time. That made a data operation
# mutate production model state: between a Rice import and the next retrain,
# src/predict.py could map the deployed model's class id through a freshly
# rewritten category list and report the WRONG pest name.
#
# prepare() now uses the pure feature_engineering.derive_features(), and the
# training pipeline (src/train_model.run_training) writes the label artifacts
# alongside the model they belong to. The set and the backup/restore machinery
# in app.datasets are kept so a future dataset with genuine artifact
# side-effects can opt back in.
SELF_PERSISTS = set()


def valid_pests(key):
    """Canonical Pest/Disease names accepted for a crop dataset."""
    groups = CROP_OUTBREAKS.get(CROP_OF.get(key, ''), {})
    names = []
    for lst in groups.values():
        names.extend(lst)
    return names


# ── Cleaning helpers ─────────────────────────────────────────────────────────

def _canonical(value, choices):
    """Case-insensitive match of a stripped string to a canonical choice.
    Returns the canonical spelling, or None if there is no exact (case-folded)
    match."""
    v = str(value).strip()
    low = {c.lower(): c for c in choices}
    return low.get(v.lower())


def _suggest(value, choices):
    m = get_close_matches(str(value).strip(), list(choices), n=1, cutoff=0.6)
    return f'did you mean "{m[0]}"?' if m else ''


def _canonical_flag(value):
    """Normalise a 0/1 flag written as a decimal back to '0' / '1'.

    A spreadsheet round-trip turns a numeric column into '1.0' / '0.0' (and
    '1.00' with two decimal places set), which is the SAME VALUE written
    differently — not a different one. Canonicalising the representation here,
    alongside the Month / Pest / Growth_Stage / Crop canonicalisation this
    function already does, matters for more than the check below: the value is
    written to the file as-is, and the three provenance counters do not read it
    the same way. app.dataset_profile compares the raw string to '1', while
    analytics.crop_provenance and app.eda_analysis coerce it to a number. Left
    as '1.0', one real anchor would be counted as real on two surfaces and
    generated on the third.

    Anything that is not exactly 0 or 1 is returned untouched, so the caller's
    membership test still rejects it ('2', '-1', 'yes', 'TRUE', 'x', 'nan').
    Blank is returned unchanged HERE — cleaning's job is to reject bad values,
    not to supply missing ones. The blank is settled later, in prepare() /
    prepare_row(), where the entry route is known and '0' can be written as a
    statement rather than a guess.
    """
    s = str(value).strip()
    if s in ('', '0', '1'):
        return s
    try:
        f = float(s)
    except (TypeError, ValueError):
        return s
    if f == 0.0:
        return '0'
    if f == 1.0:
        return '1'
    return s


# ── Validation + cleaning ────────────────────────────────────────────────────

#: What each kind of cleaning change is called on the page.
CORRECTION_KINDS = ('spaces', 'labels', 'months', 'numbers', 'weather')
#: Weather columns a crop row may leave empty: they are filled from the
#: built-in NASA POWER reference for that row's month (app/weather_reference).
WEATHER_FILL_COLS = ('temp', 'tempmax', 'tempmin', 'humidity', 'rainfall')


def _is_blank(value):
    return value is None or (isinstance(value, float) and pd.isna(value)) \
        or (isinstance(value, str) and not value.strip())


def _fill_weather(original, work):
    """Fill EMPTY weather cells with that month's NASA POWER values.

    Only cells that were blank in the uploaded file -- a cell holding text
    that is not a number is still rejected, never overwritten. Needs a valid
    Year and Month on the row. Months newer than the reference are fetched
    from NASA once (weather_reference.ensure_months); a month NASA does not
    have is left empty, so the row is rejected with that reason.

    Returns ({row index: [columns filled]}, {row index: 'YYYY-MM'} for rows
    whose month the reference does not have).
    """
    cols = [c for c in WEATHER_FILL_COLS if c in work.columns]
    if not cols or not {'Year', 'Month'} <= set(work.columns):
        return {}, {}
    year = pd.to_numeric(work['Year'], errors='coerce')
    month = pd.to_numeric(work['Month'], errors='coerce')
    blank = pd.DataFrame({c: original[c].map(_is_blank) for c in cols})
    need = blank.any(axis=1) & year.notna() & month.between(1, 12)
    if not need.any():
        return {}, {}
    try:
        from app import weather_reference as wr
    except Exception:                                           # noqa: BLE001
        return {}, {}
    months = sorted({(int(y), int(m)) for y, m in zip(year[need], month[need])})
    try:
        wr.ensure_months(months)
    except Exception:                                           # noqa: BLE001
        pass
    filled, missing = {}, {}
    cache = {}
    for i in need[need].index:
        ym = (int(year[i]), int(month[i]))
        if ym not in cache:
            cache[ym] = wr.month_values(*ym)
        vals = cache[ym]
        if vals is None:
            missing[i] = '%d-%02d' % ym
            continue
        done = []
        for c in cols:
            if blank.at[i, c]:
                work.at[i, c] = vals[c]
                done.append(c)
        if done:
            filled[i] = done
    return filled, missing
_LABEL_COLS = ('Pest', 'Growth_Stage', 'Crop', 'is_real')


def _corrections(original, work, kept, numeric, is_weather, filled=None):
    """WHAT cleaning changed, by kind, among the rows that were kept.

    [{'kind', 'cells', 'columns': {column: cells}}] in CORRECTION_KINDS order,
    kinds with no change left out. A display summary only: the counts compare
    each cell before and after cleaning, as text, the same comparison that
    decides `rows_corrected`.
      spaces  -- only leading/trailing spaces were removed
      labels  -- a Pest / Growth stage / Crop / is_real value was put in its
                 standard spelling or case
      months  -- a month name was turned into its number
      numbers -- a number was written in the standard form (e.g. 25 -> 25.0)
      weather -- an empty weather cell was filled from NASA POWER for that month
    """
    filled = filled or {}
    out = {k: {} for k in CORRECTION_KINDS}
    for c in original.columns:
        if c not in work.columns:
            continue
        before = original[c].astype(str)[kept]
        after = work[c].astype(str)[kept]
        changed = before != after
        if not changed.any():
            continue
        b, a = before[changed], after[changed]
        if c in WEATHER_FILL_COLS and filled:
            weather = [i for i in b.index if c in filled.get(i, ())]
            for _ in weather:
                out['weather'][c] = out['weather'].get(c, 0) + 1
            b = b.drop(weather)
            if b.empty:
                continue
        if c in numeric:
            kind_of = ['months' if (c == 'Month' and not is_weather
                                    and not str(x).strip().replace('.', '', 1).isdigit())
                       else 'numbers' for x in b]
        else:
            kind_of = ['spaces' if str(x).strip() == y else
                       ('labels' if c in _LABEL_COLS else 'spaces')
                       for x, y in zip(b, a)]
        for k in kind_of:
            out[k][c] = out[k].get(c, 0) + 1
    return [{'kind': k, 'cells': sum(out[k].values()), 'columns': out[k]}
            for k in CORRECTION_KINDS if out[k]]


def clean_and_validate(key, df):
    """Clean an already schema-checked DataFrame and split it into rows that
    pass validation and rows that must be rejected.

    Returns (clean_df, rejected_df, summary). ``clean_df`` keeps the SAME column
    set/order as the input (derived columns are re-computed later in prepare()).
    ``rejected_df`` prepends ``_row_number`` / ``_reason`` / ``_suggestion``.
    """
    started = time.time()
    df = df.reset_index(drop=True)
    n_uploaded = len(df)
    is_weather = key == 'weather'
    numeric = _WEATHER_NUMERIC if is_weather else _CROP_NUMERIC
    derived = DERIVED_COLS.get(key, set())
    stage_map = STAGE_MAP_OF.get(key)
    pests = None if is_weather else valid_pests(key)

    original = df.copy()                       # to detect per-row corrections
    work = df.copy()

    # 1) Trim whitespace on every text cell.
    for c in work.columns:
        if work[c].dtype == object:
            work[c] = work[c].map(lambda x: x.strip() if isinstance(x, str) else x)

    # 2) Month name -> integer (crop datasets only).
    if 'Month' in work.columns and not is_weather:
        if not pd.api.types.is_numeric_dtype(work['Month']):
            work['Month'] = work['Month'].map(
                lambda x: MONTH_MAP.get(str(x).strip().title(), x))

    # 3) Canonicalise categorical labels (case-insensitive) where possible.
    if not is_weather:
        if 'is_real' in work.columns:
            work['is_real'] = work['is_real'].map(_canonical_flag)
        if 'Pest' in work.columns:
            work['Pest'] = work['Pest'].map(
                lambda x: _canonical(x, pests) or x)
        if 'Growth_Stage' in work.columns and stage_map:
            work['Growth_Stage'] = work['Growth_Stage'].map(
                lambda x: _canonical(x, stage_map.keys()) or x)
        if 'Crop' in work.columns:
            work['Crop'] = work['Crop'].map(
                lambda x: _canonical(x, [CROP_OF[key]]) or x)

    # 4) Coerce numeric columns (invalid -> NaN, caught in validation).
    for c in numeric:
        if c in work.columns:
            work[c] = pd.to_numeric(work[c], errors='coerce')

    # 4b) Empty weather -> that month's NASA POWER values (crop datasets).
    filled, no_ref = ({}, {}) if is_weather else _fill_weather(original, work)

    # ── Per-row validation ──
    reasons, suggestions, corrected = [], [], []
    for i in range(len(work)):
        row = work.iloc[i]
        errs, sugg = [], []

        # numeric bounds + emptiness
        for c, (lo, hi, desc) in numeric.items():
            if c not in work.columns:
                continue
            optional = is_weather or c in OPTIONAL_NUMERIC
            val = row[c]
            if pd.isna(val):
                if not optional:
                    if c in WEATHER_FILL_COLS and i in no_ref:
                        errs.append(f'{c} is missing and the NASA weather for '
                                    f'{no_ref[i]} is not available yet')
                    else:
                        errs.append(f'{c} is missing or not a number ({desc})')
                continue
            if lo is not None and val < lo:
                errs.append(f'{c}={val} below minimum ({desc})')
            if hi is not None and val > hi:
                errs.append(f'{c}={val} above maximum ({desc})')

        # cross-field temperature sanity
        if {'tempmax', 'tempmin'}.issubset(work.columns):
            tx, tn = row.get('tempmax'), row.get('tempmin')
            if pd.notna(tx) and pd.notna(tn) and tx < tn:
                errs.append(f'tempmax ({tx}) is below tempmin ({tn})')
                sugg.append('swap tempmax and tempmin')

        if not is_weather:
            # severity ∈ {0,1,2}
            if 'severity' in work.columns:
                sv = pd.to_numeric(pd.Series([row.get('severity')]),
                                   errors='coerce').iloc[0]
                if pd.isna(sv) or int(sv) not in (0, 1, 2):
                    errs.append(f'severity={row.get("severity")!r} is not 0, 1 or 2')
            # is_real ∈ {'', '0', '1'} — the one provenance column with
            # load-bearing semantics, so it is the one that gets checked.
            # analytics.crop_provenance() does int(df['is_real'].sum()) on a
            # column pandas has type-inferred, and analytics._canonicalize
            # coerces only Month / Year / Area_Affected. A single non-numeric
            # value anywhere in this column makes it object-dtype, .sum() then
            # CONCATENATES the strings and int() raises — taking /analytics,
            # Crop Intelligence and forecast readiness down together. Rejecting
            # the row keeps that class of value out of the file entirely.
            # Blank is accepted and MEANS 0; it stays blank through cleaning
            # and is filled in by the defaulting step in prepare() /
            # prepare_row(), which knows which route the row came in by. A
            # decimal spelling ('1.0' from a spreadsheet) was already folded to
            # '1' by _canonical_flag in step 3, so it reaches here as a plain
            # flag.
            if 'is_real' in work.columns:
                ir = str(row.get('is_real') or '').strip()
                if ir not in ('', '0', '1'):
                    errs.append(f'is_real={row.get("is_real")!r} is not 0 or 1 '
                                f'(blank is allowed and means 0)')
                    sugg.append('use 1 for a real field record, 0 or blank '
                                'for a generated one')
            # Pest in taxonomy
            if 'Pest' in work.columns:
                p = row.get('Pest')
                if not str(p).strip():
                    errs.append('Pest is empty')
                elif p not in pests:
                    errs.append(f'Pest "{p}" is not a known {CROP_OF[key]} '
                                'pest/disease')
                    sugg.append(_suggest(p, pests))
            # Growth_Stage in crop vocabulary
            if 'Growth_Stage' in work.columns and stage_map:
                gs = row.get('Growth_Stage')
                if not str(gs).strip():
                    errs.append('Growth_Stage is empty')
                elif gs not in stage_map:
                    errs.append(f'Growth_Stage "{gs}" is not valid for '
                                f'{CROP_OF[key]}')
                    sugg.append(_suggest(gs, stage_map.keys()))
            # Crop label must match
            if 'Crop' in work.columns and row.get('Crop') != CROP_OF[key]:
                errs.append(f'Crop "{row.get("Crop")}" must be {CROP_OF[key]}')
        else:
            # weather: datetime must be present and parseable
            if 'datetime' in work.columns:
                dtv = row.get('datetime')
                if not str(dtv).strip() or pd.isna(
                        pd.to_datetime(dtv, errors='coerce')):
                    errs.append(f'datetime "{dtv}" is empty or unparseable')

        reasons.append('; '.join(errs))
        suggestions.append('; '.join(s for s in sugg if s))

        # a row is "corrected" if cleaning changed any cell but it still passed
        changed = not original.iloc[i].astype(str).equals(
            work.iloc[i].astype(str))
        corrected.append(changed and not errs)

    work = work.reset_index(drop=True)
    reasons = pd.Series(reasons)
    bad_mask = reasons.str.len() > 0

    rejected = original[bad_mask.values].copy()
    if len(rejected):
        rejected.insert(0, '_suggestion',
                        pd.Series(suggestions)[bad_mask.values].values)
        rejected.insert(0, '_reason', reasons[bad_mask.values].values)
        # 1-based data row number as it appeared in the uploaded CSV
        rejected.insert(0, '_row_number',
                        [i + 2 for i in original.index[bad_mask.values]])

    clean = work[~bad_mask.values].copy()
    n_before_dedup = len(clean)
    clean = clean.drop_duplicates().reset_index(drop=True)
    duplicates_removed = n_before_dedup - len(clean)
    rows_corrected = int(sum(c for c, b in zip(corrected, ~bad_mask.values) if b))

    summary = {
        'uploaded_rows':      n_uploaded,
        'valid_rows':         n_before_dedup,
        'rows_corrected':     rows_corrected,
        'corrections':        _corrections(original, work, ~bad_mask.values,
                                           numeric, is_weather, filled),
        'weather_filled':     sum(1 for i in filled if not bad_mask.iloc[i]),
        'duplicates_removed': duplicates_removed,
        'rows_rejected':      int(bad_mask.sum()),
        'final_row_count':    len(clean),
        'columns':            len(clean.columns),
        'processing_seconds': round(time.time() - started, 2),
    }
    return clean, rejected, summary


# ── Provenance defaulting ────────────────────────────────────────────────────
#
# THE PROBLEM. Every provenance consumer (analytics.crop_provenance,
# app.dataset_profile, app.eda_analysis) partitions the file into "real" and
# "generated" and has nothing else to put a row in. So a row that arrives with
# its provenance cells empty — typed into Add Record, or imported from a file
# that simply has no such column filled — gets counted as computer-generated.
# That is a claim about the row that nobody made, and it is false for exactly
# the rows an administrator adds by hand.
#
# THE FIX. Fill a BLANK cell with a token naming what is actually known: who
# handed the row over, and that the method was not stated. Neither token borrows
# a generator's name, so a defaulted row can never be mistaken for one produced
# by the Poisson observation process or the climate-coverage envelope, and the
# tokens are as greppable as the generators' own.
#
# DEFAULT, NEVER REQUIRE. Rejecting a row for an empty provenance cell would
# fail an import on a field the uploader usually cannot answer correctly, and
# the cheapest way past such a gate is to copy a value out of another row —
# putting 'poisson_count_causal_severity' on a record a person typed. A silent,
# honest default is strictly safer than a gate that rewards a false answer.
MANUAL_ENTRY = 'manual_entry'                    # a human typed this row
IMPORTED_UNSPECIFIED = 'imported_unspecified'    # a file supplied it, no method
REAL_RECORD = 'real_record'                      # the existing anchor token
MANUAL_SOURCE = 'Manual entry (Dataset Management)'


def _blank(value):
    """True when a provenance cell carries nothing (None, NaN, '', whitespace)."""
    if value is None:
        return True
    try:
        if pd.isna(value):
            return True
    except (TypeError, ValueError):     # arrays / unorderable types
        pass
    return str(value).strip() == ''


def _import_source(source_name):
    """The `source` value for a bulk upload: the file that supplied the rows."""
    # ntpath.basename strips BOTH separators on every platform: a browser sends
    # only the leaf name, but an older client (or a scripted caller) can send a
    # full path, and the source line should name the file, not the uploader's disk.
    name = ntpath.basename(str(source_name or '').strip())
    return f'Imported CSV ({name})' if name else 'Imported CSV'


def _provenance_defaults(token, source, is_real):
    """The four free-text provenance values for a row with blank cells.

    ``is_real`` decides two of them, because a record the administrator marked
    as a genuine field observation is not synthetic no matter which door it came
    in by:

      * ``label_source``     -> 'real_record' (the token the 11 existing
                                Agriculture Office anchors already carry),
                                otherwise the route token.
      * ``synthetic_reason`` -> BLANK on a real record. There is no synthetic
                                reason for a record that was not synthesised,
                                and inventing one would be the same error in the
                                opposite direction. This is why the real anchors
                                — is_real=1 with an empty synthetic_reason — pass
                                through every default untouched.
    """
    real = str(is_real).strip() == '1'
    return {
        'source':            source,
        'label_source':      REAL_RECORD if real else token,
        'synthetic_reason':  '' if real else token,
        'generation_method': token,
    }


def _default_provenance(df, token, source):
    """Fill blank provenance cells of a frame. Returns the same frame.

    ONLY blank cells are written. A cell that arrived with a value keeps it
    exactly, including a value this module would never have produced.
    """
    if 'is_real' not in df.columns:
        return df                       # weather carries no provenance columns

    # Settle is_real first: the other defaults read it. A blank already means 0
    # to every consumer, so writing '0' states what was already true and leaves
    # the column numerically clean for the counters that call .sum() on it.
    flags = ['0' if _blank(v) else v for v in df['is_real'].tolist()]
    df['is_real'] = flags

    per_row = [_provenance_defaults(token, source, f) for f in flags]
    for col in ('source', 'label_source', 'synthetic_reason',
                'generation_method'):
        if col not in df.columns:
            continue
        df[col] = [cur if not _blank(cur) else d[col]
                   for cur, d in zip(df[col].tolist(), per_row)]
    return df


# ── Preparation (feature derivation) ─────────────────────────────────────────

def prepare(key, clean_df, source_name=None):
    """Return the final on-disk DataFrame for a dataset, re-deriving every
    engineered column from the (validated) base columns so the file is always
    internally consistent and matches how the model is trained.

    ``source_name`` is the uploaded file's original name, passed through from
    prepare_import(); it names the file in the `source` cell of every row that
    arrived without one. Optional, so the older two-argument call still works —
    those rows are then sourced as a plain "Imported CSV".

    * Rice     -> reuse feature_engineering.derive_features(), the PURE half of
                  the Rice feature pipeline: identical transforms, but it writes
                  no file and NO model artifact. Preparing a dataset must never
                  rewrite the encoder artifacts the deployed classifier is using
                  (see the SELF_PERSISTS note above); pest_label is derived by
                  the same deterministic alphabetical rule that
                  src/train_model.run_training() re-applies when it saves
                  pest_label_map.pkl / pest_categories.pkl for the NEW model.
    * Mango /
      Eggplant -> re-derive temp_range / humidity_risk / season /
                  growth_stage_enc with the shared classifiers + crop stage map;
                  severity and Pest are kept as validated (severity is a causal
                  target; crop pest_label is built inside train_crop_rf).
    * Weather  -> identity (already the final artifact).

    Blank provenance cells are then defaulted to `imported_unspecified` — a file
    supplied the row and did not say how it was made. The defaulting runs on the
    FINISHED frame, so what it describes is exactly what lands on disk; cells
    that arrived with a value pass through untouched.
    """
    if key == 'rice':
        # Full reuse of the Rice feature transforms (no duplicated transform),
        # minus every side effect on models/.
        df = fe.derive_features(clean_df.copy())

    elif key in ('mango', 'eggplant'):
        df = clean_df.copy()
        stage_map = STAGE_MAP_OF[key]
        df['temp_range'] = (pd.to_numeric(df['tempmax'], errors='coerce')
                            - pd.to_numeric(df['tempmin'], errors='coerce'))
        df['humidity_risk'] = pd.to_numeric(df['humidity'], errors='coerce') \
            .map(fe.classify_humidity)
        df['season'] = pd.to_numeric(df['Month'], errors='coerce').astype(int) \
            .map(fe.classify_season)
        df['growth_stage_enc'] = df['Growth_Stage'].map(
            lambda s: stage_map.get(s, 0))

    else:
        # weather (and any other) — already final
        df = clean_df.copy()

    return _default_provenance(df, IMPORTED_UNSPECIFIED,
                               _import_source(source_name))


def rederive_frame(key, df):
    """Re-derive the columns whose value depends on the WHOLE dataset, after a
    record-level add / edit / delete. Returns the frame (a copy when changed).

    Only Rice has such a column: ``pest_label`` is the alphabetical index of the
    distinct ``Pest`` values *in this file*, so adding a record with a
    previously-unseen pest shifts the encoding of the other rows. Re-deriving
    the whole column keeps the file internally consistent instead of leaving a
    silently wrong label behind.

    Writes NO model artifact — it reuses the pure derivation, exactly like
    prepare(). On an unchanged pest vocabulary this is a no-op.
    """
    if key != 'rice' or 'Pest' not in df.columns:
        return df
    out, _pest_map, _cats = fe.derive_pest_labels(df)
    # The frame is read with dtype=str so it round-trips byte-for-byte; keep
    # pest_label a plain integer string rather than a numpy repr.
    out['pest_label'] = out['pest_label'].map(
        lambda v: '' if pd.isna(v) else str(int(v)))
    return out


def prepare_row(key, row, pest_map=None):
    """Re-derive the engineered columns of a SINGLE record (used by the
    record-level add/edit forms) without touching any model artifact.

    Uses the same shared classifiers as the batch path. For Rice, ``pest_label``
    is resolved from ``pest_map`` — the encoding of the DATASET the record is
    being written into, supplied by the caller — never from the deployed
    model's pest_label_map.pkl. Reading the deployed artifact here would tie a
    dataset edit to whichever model happens to be live; rederive_frame() then
    settles the whole column authoritatively.

    Blank provenance cells are defaulted to `manual_entry` — a human typed this
    row. ``is_real`` is the administrator's own answer and is never overridden;
    only an entirely absent one falls back to the form's default of "No".
    """
    row = dict(row)
    if key == 'weather':
        return row

    def _num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    tx, tn = _num(row.get('tempmax')), _num(row.get('tempmin'))
    if tx is not None and tn is not None:
        row['temp_range'] = round(tx - tn, 2)
    hum = _num(row.get('humidity'))
    if hum is not None:
        row['humidity_risk'] = fe.classify_humidity(hum)
    month = _num(row.get('Month'))
    if month is not None:
        row['season'] = fe.classify_season(int(month))
    stage_map = STAGE_MAP_OF.get(key, {})
    row['growth_stage_enc'] = stage_map.get(row.get('Growth_Stage'), 0)

    if key == 'rice' and pest_map and row.get('Pest') in pest_map:
        row['pest_label'] = int(pest_map[row['Pest']])

    # Reuse the frame-level rule rather than restating it, so the two entry
    # routes can never drift apart on what a blank cell means. Only columns the
    # caller actually supplied are round-tripped, so this never ADDS a
    # provenance column to a row that had none.
    present = {c: row.get(c) for c in PROVENANCE_COLS if c in row}
    if present:
        one = _default_provenance(pd.DataFrame([present]),
                                  MANUAL_ENTRY, MANUAL_SOURCE)
        row.update(one.iloc[0].to_dict())
    return row
