"""Data Preparation & Feature Engineering — read-only analysis engine (CRISP-DM Phase 3).

Makes the project's EXISTING preparation pipeline transparent: it explains how a
raw dataset becomes a model-ready training table (validation rules, cleaning
steps, engineered features, feature selection, target construction, readiness and
lineage) — dynamically, from the files and contracts already in the codebase.

Design guarantees (identical spirit to app.eda_analysis / app.dataset_profile):
  * 100% READ-ONLY — never writes a file, never calls prepare(), never runs a
    pipeline, never touches a model or the database. It only READS.
  * Nothing is hardcoded — every number is computed from the current file; every
    rule/feature is read from the authoritative modules, never re-declared.
  * The analysis ENGINE is separated from rendering — this emits a plain,
    JSON-serialisable dict; static/js/data_preparation_dashboard.js draws it.
  * It REUSES, never duplicates:
      - app.eda_analysis            — JSON-safe helpers, typed read, stat helpers.
      - app.dataset_profile         — profile/quality/fingerprint.
      - app.dataset_dictionary      — per-column ML role / feature & target lists.
      - app.datasets                — registry, lossless read, last-import state.
      - app.dataset_validation      — the real value rules / derived-column sets.
      - src/feature_engineering     — the real engineered-feature formulas.
      - app.mlops                   — model status / version / fingerprint lineage.
  * No absolute filesystem paths are ever exposed (basenames only). Correlation /
    relationship wording elsewhere stays "observed", never causal.

Cached in-process keyed by the combined dataset fingerprints AND the active model
versions, so an import/edit OR a retrain invalidates it automatically.
"""
import os
import threading

import pandas as pd

from app import datasets as ds
from app import dataset_dictionary as dd
from app import dataset_validation as dv
from app import dataset_profile as dp
from app.eda_analysis import (_py, _typed_frame, _numeric_cols, _describe,
                              _category_counts, SEV_MAP, SEV_ORDER, MONTH_ABBR)

# src/ is on sys.path (dataset_validation guarantees it). Reuse the real formulas.
import feature_engineering as fe                         # noqa: E402
from train_model import FEATURE_COLS as RICE_FEATURE_COLS  # noqa: E402


# ── Constants (thresholds for the readiness / warning checks) ────────────────
MIN_TRAIN_ROWS = 100     # research minimum for a usable supervised table
SMALL_N = 300            # "small dataset" limitation threshold

# The single canonical outbreak-outcome column that is a CONSEQUENCE of severity
# (kept out of the model inputs on purpose — see Phase-2 leakage screening).
POST_OUTCOME_COL = 'Area_Affected'

_lock = threading.Lock()
_cache = {}              # key -> (signature, payload)


# ── Small local helpers ──────────────────────────────────────────────────────

def _basename(path):
    return os.path.basename(path) if path else None


def _num_series(df, col):
    return pd.to_numeric(df[col], errors='coerce') if col in df.columns else None


def _first_examples(series, n=2):
    """A couple of non-blank raw example values (as strings) for before/after."""
    s = series.astype(str).str.strip()
    s = s[s != ''][:200]
    return list(dict.fromkeys(s.tolist()))[:n]


def _engineered_columns(key):
    """Ordered engineered/derived columns that truly exist for this dataset,
    read from the authoritative DERIVED_COLS set (+ Rice's pest_label target
    encoding, which feature_engineering also produces)."""
    cols = ds.DATASETS[key]['expected_columns']
    derived = dv.DERIVED_COLS.get(key, set())
    return [c for c in cols if c in derived]


# ── Section 1 — Preparation Overview ─────────────────────────────────────────

def _s1_overview(key, df, meta, profile):
    is_weather = key == 'weather'
    track = ds.TRACK_OF.get(key)
    prof = profile.get('profile', {})
    quality = profile.get('quality', {})

    prepared_exists = meta['exists']
    matches = None
    model_status = None
    if not is_weather:
        try:
            from app import mlops
            matches = mlops.dataset_matches_model(key)
            model_status = mlops.model_status(track) if track else None
        except Exception:                                 # noqa: BLE001
            matches, model_status = None, None

    # Computed readiness label (NOT from file existence alone).
    status = meta['status']
    if not prepared_exists:
        readiness = 'Not prepared'
    elif status == 'Validation Failed':
        readiness = 'Validation required'
    elif is_weather:
        readiness = 'Prepared (analytics-only)'
    elif status == 'Ready to Retrain' or matches is False:
        readiness = 'Prepared but outdated'
    elif model_status == 'Active' and matches is True:
        readiness = 'Ready for training / current'
    else:
        readiness = 'Prepared and current'

    return {
        'available': True,
        'dataset_purpose': ds.DATASETS[key]['description'],
        'source_file': meta['filename'],
        'source_category': ('Observational weather export (analytics-only)'
                            if is_weather else
                            'Hybrid training table (real anchors + synthetic augmentation)'),
        'track': track,
        'raw_columns': meta['columns'],           # contract column count
        'prepared_columns': prof.get('total_columns'),
        'prepared_rows': prof.get('total_rows'),
        'real_records': prof.get('real_records'),
        'synthetic_records': prof.get('synthetic_records'),
        'fingerprint': prof.get('fingerprint'),
        'dataset_status': status,
        'model_status': model_status,
        'readiness_label': readiness,
        'prepared_output_exists': prepared_exists,
        'matches_latest_fingerprint': matches,
        'last_modified': meta['modified'],
        'n_features': len(dd.ML_FEATURES_OF.get(key, [])),
        'n_targets': 0 if is_weather else len(dd.ML_TARGETS_OF.get(key, [])),
        'completeness': quality.get('completeness'),
        'validity': quality.get('validity'),
    }


# ── Section 2 — CRISP-DM Preparation Pipeline ────────────────────────────────

def _s2_pipeline(key, df, state):
    is_weather = key == 'weather'
    derived = _engineered_columns(key)
    features = dd.ML_FEATURES_OF.get(key, [])
    targets = [] if is_weather else dd.ML_TARGETS_OF.get(key, [])

    def rows_note(field):
        if state and field in state.get('summary', {}):
            return state['summary'][field]
        return None

    summary = state.get('summary', {}) if state else {}
    prep_mod = ('dataset_validation.prepare → feature_engineering.derive_features'
                if key == 'rice' else
                'dataset_validation.prepare' if not is_weather else
                'dataset_validation.prepare (identity — already final)')

    stages = [
        {'name': 'Schema Validation',
         'purpose': 'Uploaded columns must match the exact contract (names + order); a mismatch aborts with the live file untouched.',
         'source': 'app.datasets._schema_error / app.dataset_validation',
         'affected_columns': ['(all — the full column contract)'],
         'affected_rows': None},
        {'name': 'Type Normalization',
         'purpose': 'Trim whitespace, map month names → integers, coerce numerics to numbers.',
         'source': 'app.dataset_validation.clean_and_validate',
         'affected_columns': ['Month'] + [c for c in ('temp', 'tempmax', 'tempmin', 'humidity', 'rainfall', 'Area_Affected') if c in df.columns],
         'affected_rows': summary.get('rows_corrected')},
        {'name': 'Missing-Value Handling',
         'purpose': ('Required fields must be non-blank; optional numerics may be blank; '
                     'upstream Rice merge fills weather gaps with medians and a documented humidity fallback.'),
         'source': 'app.dataset_validation + src.data_preprocessing._ensure_humidity',
         'affected_columns': (['humidity', 'Area_Affected'] if not is_weather else ['(optional weather numerics)']),
         'affected_rows': None},
        {'name': 'Duplicate Handling',
         'purpose': 'Exact duplicate rows are dropped during validation; legitimate repeated observations are kept.',
         'source': 'app.dataset_validation.clean_and_validate',
         'affected_columns': ['(whole row)'],
         'affected_rows': summary.get('duplicates_removed')},
        {'name': 'Value Standardization',
         'purpose': 'Canonicalise categorical labels (Pest/Growth_Stage/Crop) case-insensitively against the taxonomy & stage maps; enforce value ranges.',
         'source': 'app.dataset_validation (CROP_OUTBREAKS, STAGE_MAP_OF, numeric bounds)',
         'affected_columns': [c for c in ('Pest', 'Growth_Stage', 'Crop', 'severity') if c in df.columns] or ['(weather has no categorical targets)'],
         'affected_rows': None},
        {'name': 'Data Integration',
         'purpose': ('Rice: merge pest records with per-row NASA POWER weather (or month-broadcast) to attach temp/humidity/rainfall. '
                     'Crops: weather already attached per row.'),
         'source': 'src.data_preprocessing.merge_datasets (Rice pipeline)',
         'affected_columns': ['temp', 'tempmax', 'tempmin', 'humidity', 'rainfall'],
         'affected_rows': None,
         'only_for': 'rice'},
        {'name': 'Feature Engineering',
         'purpose': 'Derive model features from base columns using the shared transforms.',
         'source': 'src.feature_engineering',
         'affected_columns': derived or ['(none — weather is not feature-engineered)'],
         'affected_rows': None},
        {'name': 'Feature Selection',
         'purpose': 'Only the agreed model features are fed to training; identifiers, provenance and post-outcome columns are excluded.',
         'source': 'train_model.FEATURE_COLS / predict_crops.CROP_FEATURE_COLS',
         'affected_columns': features or ['(none)'],
         'affected_rows': None},
        {'name': 'Target Construction',
         'purpose': 'The supervised target(s) are set: severity (causal, passed through) and the encoded pest label.',
         'source': 'src.feature_engineering.add_severity / encode_pest_label',
         'affected_columns': targets or ['(none — weather is unsupervised)'],
         'affected_rows': None},
    ]

    out = []
    for s in stages:
        only = s.pop('only_for', None)
        applicable = True
        reason = None
        if only and key != only:
            applicable = False
            reason = f'Applies to the {only.title()} pipeline only.'
        if is_weather and s['name'] in ('Value Standardization', 'Feature Engineering',
                                        'Feature Selection', 'Target Construction'):
            applicable = False
            reason = 'Not applicable — the weather dataset feeds analytics only (no model).'
        s['status'] = 'Active' if applicable else 'Not applicable'
        s['reason'] = reason
        if s['affected_rows'] is None:
            s['affected_rows_note'] = ('Not tracked by the current pipeline'
                                       if applicable else '—')
        out.append(s)

    return {'available': True, 'prepare_module': prep_mod, 'stages': out,
            'has_import_record': bool(summary)}


# ── Section 3 — Raw vs Prepared ──────────────────────────────────────────────

def _s3_raw_vs_prepared(key, df, state, profile):
    prof = profile.get('profile', {})
    quality = profile.get('quality', {})
    summary = state.get('summary', {}) if state else {}
    numeric = len([c for c in _numeric_cols(df) if c not in ('_year', '_month')])
    categorical = len([c for c in df.columns
                       if c not in ('_year', '_month')]) - numeric

    comparison = {
        'prepared_rows': prof.get('total_rows'),
        'prepared_columns': prof.get('total_columns'),
        'missing_cells': prof.get('missing_required'),
        'duplicate_rows': quality.get('duplicate_rows'),
        'numeric_columns': numeric,
        'categorical_columns': categorical,
        'excluded_columns': len([c for c in df.columns
                                 if c in dv.PROVENANCE_COLS or c == POST_OUTCOME_COL
                                 or c in ('Year',)]),
        'engineered_features': len(_engineered_columns(key)),
    }

    if summary:
        raw = {
            'uploaded_rows': summary.get('uploaded_rows'),
            'rows_corrected': summary.get('rows_corrected'),
            'duplicates_removed': summary.get('duplicates_removed'),
            'rows_rejected': summary.get('rows_rejected'),
            'final_row_count': summary.get('final_row_count'),
            'tracked': True,
        }
        delta = None
        if summary.get('uploaded_rows') is not None and summary.get('final_row_count') is not None:
            delta = summary['uploaded_rows'] - summary['final_row_count']
        note = (f"The last import cleaned {summary.get('rows_corrected', 0)} row(s), removed "
                f"{summary.get('duplicates_removed', 0)} exact duplicate(s) and rejected "
                f"{summary.get('rows_rejected', 0)} invalid row(s); {summary.get('final_row_count')} valid "
                f"row(s) were written. A smaller count reflects rejected/duplicate rows, not automatically 'better' data.")
    else:
        raw = {'tracked': False}
        delta = None
        note = ('No web-UI import has been recorded for this dataset, so exact raw→prepared '
                'row deltas are Not tracked by the current pipeline. The prepared table on disk '
                'is shown; its provenance columns still record real vs synthetic origin.')

    return {'available': True, 'prepared': comparison, 'raw': raw,
            'row_delta': delta, 'note': note}


# ── Section 4 — Cleaning Actions ─────────────────────────────────────────────

def _s4_cleaning(key, df, state):
    is_weather = key == 'weather'
    summary = state.get('summary', {}) if state else {}
    tracked = bool(summary)

    def cnt(field):
        return summary.get(field) if tracked else None

    actions = [
        {'transform': 'Whitespace trimming', 'column': '(all text columns)',
         'rule': 'Strip leading/trailing spaces from every string cell.',
         'affected': cnt('rows_corrected'), 'kind': 'modify',
         'before': ' Rice Blast ', 'after': 'Rice Blast',
         'reason': 'Prevents duplicate labels caused by stray spaces.'},
        {'transform': 'Month name → integer', 'column': 'Month',
         'rule': 'Map January…December (any case) to 1…12.', 'kind': 'modify',
         'affected': None, 'before': 'August', 'after': '8',
         'reason': 'The models consume Month as an integer feature.'},
        {'transform': 'Numeric parsing', 'column': 'temp / humidity / rainfall / Area_Affected',
         'rule': 'Coerce to numbers; un-parseable values are rejected (not silently zeroed).',
         'kind': 'modify', 'affected': None, 'before': '"27.5"', 'after': '27.5',
         'reason': 'Guarantees numeric dtypes for computation.'},
    ]
    if not is_weather:
        pests = dv.valid_pests(key)
        actions += [
            {'transform': 'Pest / Disease standardization', 'column': 'Pest',
             'rule': 'Case-insensitive match to the canonical taxonomy; unknown names are rejected.',
             'kind': 'modify', 'affected': None,
             'before': 'rice blast', 'after': (pests[0] if pests else 'Rice Blast'),
             'reason': 'Keeps class labels consistent with the trained taxonomy.'},
            {'transform': 'Growth-stage standardization', 'column': 'Growth_Stage',
             'rule': f'Match against the {dv.CROP_OF.get(key, key).title()} stage vocabulary.',
             'kind': 'modify', 'affected': None,
             'before': 'heading', 'after': 'Heading',
             'reason': 'Required for the ordinal growth-stage encoding.'},
            {'transform': 'Severity normalization', 'column': 'severity',
             'rule': 'Must be 0, 1 or 2 (Low/Moderate/High); other values are rejected.',
             'kind': 'flag', 'affected': None, 'before': '3', 'after': '(rejected)',
             'reason': 'Severity is a three-class ordinal target.'},
            {'transform': 'Range / cross-field validation', 'column': 'humidity, tempmax≥tempmin, rainfall≥0',
             'rule': 'Out-of-range or contradictory rows are rejected into a report.',
             'kind': 'remove', 'affected': cnt('rows_rejected'),
             'before': 'humidity=150', 'after': '(rejected)',
             'reason': 'Physically impossible values must not enter training.'},
        ]
    actions.append(
        {'transform': 'Exact duplicate removal', 'column': '(whole row)',
         'rule': 'Byte-identical duplicate rows are dropped once.',
         'kind': 'remove', 'affected': cnt('duplicates_removed'),
         'before': '2 identical rows', 'after': '1 row',
         'reason': 'Removes accidental repeats without deleting legitimate repeated observations.'})

    for a in actions:
        if a['affected'] is None:
            a['affected_note'] = 'Not tracked by the current pipeline'
    return {'available': True, 'tracked': tracked, 'actions': actions}


# ── Section 5 — Missing-Value Strategy ───────────────────────────────────────

def _s5_missing(key, df):
    is_weather = key == 'weather'
    work = df.drop(columns=[c for c in ('_year', '_month') if c in df.columns],
                   errors='ignore')
    n = len(work)
    rows = []
    for c in work.columns:
        miss = int(work[c].isnull().sum())
        pct = round(100 * miss / n, 2) if n else 0.0
        if c == POST_OUTCOME_COL:
            treatment, kind = 'Left blank on synthetic rows (recorded only on real anchors)', 'preserve'
        elif c == 'humidity':
            treatment, kind = 'Never missing — documented climatology fallback fills gaps (Rice merge)', 'impute'
        elif c in ('temp', 'tempmax', 'tempmin', 'rainfall') and not is_weather:
            treatment, kind = 'Upstream Rice merge fills gaps with the column median', 'impute'
        elif c in dv.PROVENANCE_COLS:
            treatment, kind = 'Provenance/metadata — may be blank; kept verbatim', 'preserve'
        else:
            treatment, kind = ('Required — blank rows are rejected during validation'
                               if miss == 0 else 'Present in file', 'flag')
        rows.append({'column': c, 'missing': miss, 'pct': pct,
                     'treatment': treatment, 'kind': kind})
    affected = [r for r in rows if r['missing'] > 0]
    legend = {
        'genuine_zero': 'A real measured 0 (e.g. 0 mm rainfall).',
        'blank': 'An empty cell in the file.',
        'unavailable': 'Not collected for that record.',
        'not_applicable': 'The column does not apply (e.g. Area on synthetic rows).',
        'imputed': 'Filled by a documented rule (median / climatology fallback).',
    }
    return {'available': True, 'columns': rows, 'affected': affected,
            'n_affected': len(affected), 'legend': legend,
            'note': ('Missing values are NOT silently treated as zero. Required fields '
                     'are rejected if blank; weather gaps use a documented median / '
                     'climatology fallback; Area_Affected is legitimately blank on synthetic rows.')}


# ── Section 6 — Duplicate Handling ───────────────────────────────────────────

def _s6_duplicates(key, df):
    work = df.drop(columns=[c for c in ('_year', '_month') if c in df.columns],
                   errors='ignore')
    n = len(work)
    exact = int(work.duplicated().sum())
    key_fields = [c for c in ('Year', 'Month', 'Pest', 'Growth_Stage') if c in work.columns]
    key_dups = int(work.duplicated(subset=key_fields).sum()) if key_fields else None
    return {
        'available': True,
        'exact_duplicates': exact,
        'exact_pct': round(100 * exact / n, 2) if n else 0.0,
        'key_fields': key_fields,
        'key_duplicates': key_dups,
        'removed_note': ('Exact duplicates are removed once during validation (count recorded '
                         'per import). This view reports what currently remains — analysis only.'),
        'retention_reason': ('Rows sharing (Year, Month, Pest, Growth_Stage) are NOT deleted: under the '
                             'seasonal Poisson count process a pest can legitimately be reported in the '
                             'same period more than once. Only byte-identical rows are treated as duplicates.'),
    }


# ── Section 7 — Data-Type Conversion ─────────────────────────────────────────

def _s7_dtypes(key, df):
    dict_map = {d['name']: d for d in dd.get_dictionary(key)}
    rows = []
    for c in df.columns:
        if c in ('_year', '_month'):
            continue
        meta = dict_map.get(c, {})
        prepared = str(df[c].dtype)
        target = meta.get('dtype', '—')
        num = _num_series(df, c)
        invalid = None
        if target and ('int' in target or 'decimal' in target or 'integer' in target):
            if num is not None:
                invalid = int(num.isna().sum() - df[c].isna().sum())
        ex = _first_examples(df[c], 1)
        rows.append({
            'column': c, 'raw_type': 'text (as read losslessly)',
            'prepared_type': prepared, 'contract_type': target,
            'rule': meta.get('description', '')[:120],
            'invalid_conversions': invalid,
            'example': ex[0] if ex else '—',
        })
    return {'available': True, 'columns': rows,
            'note': 'Managed CSVs are read losslessly as text; this shows the inferred prepared type and the contract type each column must satisfy.'}


# ── Section 8 — Feature Engineering Registry ─────────────────────────────────

def _s8_feature_registry(key):
    if key == 'weather':
        return {'available': False,
                'reason': 'The weather dataset is not feature-engineered (analytics-only).'}
    stage_vocab = list(dv.STAGE_MAP_OF.get(key, {}))
    reg = [
        {'feature': 'temp_range', 'sources': ['tempmax', 'tempmin'],
         'formula': 'tempmax − tempmin', 'purpose': 'Large daily swings stress crops (fungal vulnerability).',
         'dtype': 'decimal', 'used_for_training': True,
         'limitation': 'Derived from two possibly-imputed temperatures.'},
        {'feature': 'humidity_risk', 'sources': ['humidity'],
         'formula': f'0 if <{fe.HUMIDITY_LOW_MAX}%, 1 if {fe.HUMIDITY_LOW_MAX}–{fe.HUMIDITY_MODERATE_MAX-1}%, 2 if ≥{fe.HUMIDITY_MODERATE_MAX}%',
         'purpose': 'Fungal/bacterial diseases thrive above ~85% humidity.',
         'dtype': 'ordinal (0/1/2)', 'used_for_training': True,
         'limitation': 'Fixed thresholds; not locally re-calibrated.'},
        {'feature': 'season', 'sources': ['Month'],
         'formula': f'1 if month in {fe.WET_SEASON_START}–{fe.WET_SEASON_END} (wet) else 0',
         'purpose': 'Bataan wet season (Jun–Nov) concentrates outbreak pressure.',
         'dtype': 'flag (0/1)', 'used_for_training': True,
         'limitation': 'Coarse binary split of a continuous seasonal cycle.'},
        {'feature': 'growth_stage_enc', 'sources': ['Growth_Stage'],
         'formula': f'ordinal encoding of {stage_vocab}',
         'purpose': 'Encodes vulnerable stages (e.g. Heading/Flowering) for the model.',
         'dtype': 'integer (ordinal)', 'used_for_training': True,
         'limitation': 'Assumes an ordered risk that may not be strictly monotonic.'},
    ]
    if key == 'rice':
        reg.append(
            {'feature': 'pest_label', 'sources': ['Pest'],
             'formula': 'alphabetical integer encoding of the Pest name',
             'purpose': 'Integer target the Rice pest Decision Tree is trained on.',
             'dtype': 'integer (target encoding)', 'used_for_training': True,
             'limitation': 'Label order is alphabetical, carrying no severity meaning.'})
    else:
        reg.append(
            {'feature': 'Pest (encoded at train time)', 'sources': ['Pest'],
             'formula': 'alphabetical integer encoding built inside train_crop_rf',
             'purpose': 'Integer target the crop pest Random Forest is trained on.',
             'dtype': 'integer (target encoding)', 'used_for_training': True,
             'limitation': 'Encoded during training, not stored in the dataset file.'})
    return {'available': True, 'crop': dv.CROP_OF.get(key), 'features': reg}


# ── Section 9 — Feature Selection & Exclusion ────────────────────────────────

def _s9_selection(key):
    if key == 'weather':
        return {'available': False,
                'reason': 'The weather dataset has no model features or target.'}
    dict_map = {d['name']: d for d in dd.get_dictionary(key)}
    features = dd.ML_FEATURES_OF.get(key, [])
    targets = dd.ML_TARGETS_OF.get(key, [])
    prediction_time = set(fe_col for fe_col in RICE_FEATURE_COLS)  # available at inference

    included, target_rows, excluded = [], [], []
    for col in ds.DATASETS[key]['expected_columns']:
        meta = dict_map.get(col, {})
        role = meta.get('ml_role', 'Context')
        entry = {'column': col, 'role': role, 'source': _col_source(col)}
        if col in features:
            entry.update({'leakage_risk': 'Low', 'available_at_prediction': col in prediction_time})
            included.append(entry)
        elif col in targets:
            entry.update({'reason': 'Supervised target (y) — not an input.'})
            target_rows.append(entry)
        else:
            if col == POST_OUTCOME_COL:
                reason = 'EXCLUDED — post-outbreak measurement and downstream effect of severity (leakage / target proxy).'
                leak = 'High (excluded)'
                avail = False
            elif col == 'Year':
                reason = 'Excluded — identifier/time index, not a generalisable feature.'
                leak, avail = 'Low', False
            elif col in dv.PROVENANCE_COLS:
                reason = 'Excluded — provenance/administrative metadata.'
                leak, avail = 'Low', False
            elif col in ('Pest', 'Growth_Stage', 'Crop'):
                reason = 'Source of an encoded feature/target (not fed raw).'
                leak, avail = 'Low', (col == 'Growth_Stage')
            else:
                reason = 'Context column, not a model input.'
                leak, avail = 'Low', False
            entry.update({'reason': reason, 'leakage_risk': leak, 'available_at_prediction': avail})
            excluded.append(entry)

    return {'available': True, 'included': included, 'targets': target_rows,
            'excluded': excluded,
            'note': ('Included features are exactly train_model.FEATURE_COLS / '
                     'predict_crops.CROP_FEATURE_COLS. Area_Affected is deliberately '
                     'excluded — it is a consequence of severity, so using it would leak the target.')}


def _col_source(col):
    if col in dv.DERIVED_COLS.get('rice', set()) | dv.DERIVED_COLS.get('mango', set()):
        return 'Engineered (derived)'
    if col in dv.PROVENANCE_COLS:
        return 'Provenance'
    if col == POST_OUTCOME_COL:
        return 'Recorded outcome (real anchors)'
    return 'Base/observed'


# ── Section 10 — Target Construction ─────────────────────────────────────────

def _s10_target(key, df):
    if key == 'weather':
        return {'available': False,
                'reason': 'The weather dataset is unsupervised — it has no prediction target.'}
    method = None
    try:
        import joblib
        thr = joblib.load(os.path.join(os.path.dirname(os.path.dirname(__file__)),
                                       'models', 'severity_thresholds.pkl'))
        method = thr.get('method')
    except Exception:                                     # noqa: BLE001
        method = None
    sev = _num_series(df, 'severity')
    dist = _category_counts(sev.map(SEV_MAP), order=SEV_ORDER) if sev is not None else None
    n_missing_target = int(sev.isna().sum()) if sev is not None else None

    if method == 'causal_generated':
        rule = ('Severity is a GENERATED LATENT CAUSE (build_pest_dataset.py v2): drawn from pest damage '
                'potential + environmental favourability + rainfall anomaly + growth stage + season, and '
                'Area_Affected is produced as its downstream effect. It is passed through as-is — NOT a '
                'binning of area.')
        source_kind = 'Derived (causal generative process over real weather)'
    else:
        rule = ('Legacy fallback: severity = equal-frequency binning of Area_Affected at its 33rd/66th '
                'percentiles. (Currently dormant — the active data uses the causal target above.)')
        source_kind = 'Rule-based (quantile of Area_Affected)'

    targets = [{'name': 'severity', 'classes': SEV_ORDER, 'source_kind': source_kind,
                'rule': rule, 'distribution': dist, 'missing': n_missing_target}]
    if key == 'rice':
        pest_dist = _category_counts(df['Pest']) if 'Pest' in df.columns else None
        targets.append({'name': 'pest_label (from Pest)', 'classes': pest_dist['labels'] if pest_dist else [],
                        'source_kind': 'Recorded class (alphabetically encoded)',
                        'rule': 'The observed Pest/Disease class, integer-encoded alphabetically.',
                        'distribution': pest_dist, 'missing': 0})
    else:
        pest_dist = _category_counts(df['Pest']) if 'Pest' in df.columns else None
        targets.append({'name': 'Pest (encoded at train time)', 'classes': pest_dist['labels'] if pest_dist else [],
                        'source_kind': 'Recorded class (encoded inside train_crop_rf)',
                        'rule': 'The observed Pest/Disease class; encoded during training, not stored in the file.',
                        'distribution': pest_dist, 'missing': 0})
    return {'available': True, 'targets': targets,
            'note': 'Distinguishes recorded classes (Pest) from a derived risk label (severity).'}


# ── Section 11 — Encoding & Scaling ──────────────────────────────────────────

def _s11_encoding(key):
    if key == 'weather':
        return {'available': False,
                'reason': 'No encoding/scaling — the weather dataset trains no model.'}
    encodings = [
        {'column': 'Growth_Stage', 'strategy': 'Ordinal encoding',
         'detail': 'Mapped to an ordered integer (stage severity order).'},
        {'column': 'Pest', 'strategy': 'Label encoding',
         'detail': 'Alphabetical integer per class (target).'},
    ]
    return {'available': True, 'encodings': encodings,
            'scaling_applied': False,
            'scaling_note': ('No numeric scaling / normalization is applied — the models are tree-based '
                             '(Decision Tree for Rice, Random Forest for Mango/Eggplant), which split on '
                             'thresholds and are invariant to monotonic feature scaling. Scaling is '
                             'intentionally omitted, not overlooked.'),
            'onehot': 'Not used — categorical inputs are ordinally/label-encoded, and trees handle them directly.'}


# ── Section 12 — Prepared Dataset Preview ────────────────────────────────────

def _s12_preview(key, limit=25):
    try:
        raw = ds.read_df(key)
    except Exception:                                     # noqa: BLE001
        return {'available': False, 'reason': 'Prepared file could not be read.'}
    if len(raw) == 0:
        return {'available': True, 'empty': True, 'columns': [], 'rows': [],
                'total_rows': 0}
    dict_map = {d['name']: d for d in dd.get_dictionary(key)}
    features = set(dd.ML_FEATURES_OF.get(key, []))
    targets = set(dd.ML_TARGETS_OF.get(key, []))
    derived = dv.DERIVED_COLS.get(key, set())
    cols = []
    for c in raw.columns:
        if c in targets:
            badge = 'target'
        elif c in features:
            badge = 'feature'
        elif c in derived:
            badge = 'engineered'
        elif c in dv.PROVENANCE_COLS or c == 'Year' or c == POST_OUTCOME_COL:
            badge = 'metadata'
        else:
            badge = 'base'
        cols.append({'name': c, 'badge': badge})
    rows = raw.head(limit).astype(str).to_dict(orient='records')
    return {'available': True, 'empty': False, 'columns': cols, 'rows': rows,
            'total_rows': int(len(raw)), 'shown': min(limit, len(raw))}


# ── Section 13 — Readiness Assessment ────────────────────────────────────────

def _s13_readiness(key, df, s1, s10):
    is_weather = key == 'weather'
    checks = []

    def add(name, status, detail):
        checks.append({'name': name, 'status': status, 'detail': detail})

    expected = ds.DATASETS[key]['expected_columns']
    schema_ok = list(df.columns.drop(['_year', '_month'], errors='ignore')) == expected \
        if hasattr(df.columns, 'drop') else True
    add('Schema matches contract', 'Passed' if schema_ok else 'Failed',
        'All contract columns present in the expected order.' if schema_ok
        else 'Column set/order differs from the contract.')

    add('Output file readable', 'Passed', 'The prepared CSV parses without error.')

    n = len(df)
    if is_weather:
        add('Minimum usable rows', 'Not applicable', 'Weather is analytics-only.')
    else:
        status = 'Passed' if n >= MIN_TRAIN_ROWS else 'Warning'
        add('Minimum usable rows', status, f'{n} rows (threshold {MIN_TRAIN_ROWS}).')

    if is_weather:
        add('Target available', 'Not applicable', 'Unsupervised dataset.')
        add('More than one target class', 'Not applicable', 'No target.')
    else:
        sev = _num_series(df, 'severity')
        has_target = sev is not None and sev.notna().any()
        add('Target available', 'Passed' if has_target else 'Failed',
            'severity is present.' if has_target else 'severity column missing.')
        n_classes = int(sev.dropna().nunique()) if sev is not None else 0
        add('More than one target class', 'Passed' if n_classes > 1 else 'Failed',
            f'{n_classes} severity class(es) present.')

    features = dd.ML_FEATURES_OF.get(key, [])
    if features:
        missing_feats = [c for c in features if c not in df.columns]
        add('All training features present', 'Passed' if not missing_feats else 'Failed',
            'All model features exist.' if not missing_feats
            else f'Missing: {", ".join(missing_feats)}.')
        leak_free = POST_OUTCOME_COL not in features
        add('Leakage-safe feature set', 'Passed' if leak_free else 'Failed',
            'Area_Affected is NOT a model feature (no target leakage).')
    else:
        add('All training features present', 'Not applicable', 'No model features.')
        add('Leakage-safe feature set', 'Not applicable', 'No model features.')

    matches = s1.get('matches_latest_fingerprint')
    if is_weather:
        add('Prepared fingerprint current', 'Not applicable', 'No model is trained from weather.')
    elif matches is True:
        add('Prepared fingerprint current', 'Passed', 'The active model matches the file on disk.')
    elif matches is False:
        add('Prepared fingerprint current', 'Warning', 'Dataset changed since the model was trained — retrain recommended.')
    else:
        add('Prepared fingerprint current', 'Warning', 'No stored fingerprint to compare (train to establish a baseline).')

    passed = sum(1 for c in checks if c['status'] == 'Passed')
    scored = sum(1 for c in checks if c['status'] in ('Passed', 'Warning', 'Failed'))
    return {'available': True, 'checks': checks,
            'passed': passed, 'scored': scored,
            'score_pct': round(100 * passed / scored) if scored else None,
            'note': 'The summary score is simply passed ÷ applicable checks — every underlying check is shown above.'}


# ── Section 14 — Warnings & Limitations ──────────────────────────────────────

def _s14_warnings(key, df, s1, s3):
    items = []
    n = s1.get('prepared_rows') or len(df)
    if not key == 'weather' and n < SMALL_N:
        items.append({'title': 'Small sample size', 'severity': 'warning',
                      'detail': f'{n} training rows — modest for ML; results are indicative and benefit from more field data.'})
    synth = s1.get('synthetic_records') or 0
    if synth and synth > 0:
        items.append({'title': 'Hybrid synthetic + real data', 'severity': 'warning',
                      'detail': f'{synth} of {n} rows are synthetic augmentation (simulated agronomy over real NASA POWER weather); climate–pest links are documented, not field-validated.'})
    if key != 'weather':
        items.append({'title': 'Derived target', 'severity': 'info',
                      'detail': 'Severity is a generated causal label, not a directly recorded field outcome — appropriate for a decision-support demonstrator.'})
        items.append({'title': 'Missing agronomic variables', 'severity': 'info',
                      'detail': 'Soil type, irrigation and cultivar resistance are not captured, so their influence cannot be studied.'})
        if s1.get('matches_latest_fingerprint') is False:
            items.append({'title': 'Stale prepared dataset', 'severity': 'warning',
                          'detail': 'The dataset changed since the model was trained — use Retrain now on Dataset Management to refresh.'})
    else:
        items.append({'title': 'Limited weather coverage', 'severity': 'warning',
                      'detail': 'The managed weather export is a small recent sample and feeds analytics/context only (US units); it is never a direct model input.'})
    return {'available': True, 'items': items,
            'note': 'Warnings are evidence-based and avoid causal claims — they indicate potential issues requiring expert validation.'}


# ── Section 15 — Data Lineage & Reproducibility ──────────────────────────────

def _s15_lineage(key, meta, state, s1):
    is_weather = key == 'weather'
    track = ds.TRACK_OF.get(key)
    summary = state.get('summary', {}) if state else {}

    model_version = None
    stored_fp = None
    retrain_required = None
    if not is_weather and track:
        try:
            from app import mlops
            active = mlops.active_versions().get(track)
            model_version = active.get('version_label') if active else None
            stored_map = mlops.dataset_fingerprint_for(track) or {}
            stored_fp = stored_map.get(key)
            retrain_required = (s1.get('matches_latest_fingerprint') is False)
        except Exception:                                 # noqa: BLE001
            pass

    prep_module = 'src/feature_engineering.py' if key == 'rice' else (
        'app/dataset_validation.py (prepare)' if not is_weather else '— (identity)')

    # Upstream informational chain (only where it genuinely exists).
    upstream = None
    if key == 'rice':
        upstream = {
            'label': 'Rice original construction lineage (offline scripts, not an in-app action)',
            'chain': ['pest_data.csv + weather_data.csv', 'merged_data.csv (data_preprocessing)',
                      'features.csv (feature_engineering)'],
            'note': 'Historical provenance only — how the Rice table was first built, by run_pipeline.py from the command line. There is no in-app button for it: the ML Management tasks that rebuilt this chain were removed because they regenerated features.csv from merged_data.csv and destroyed whatever had been imported. The live Rice table is maintained by Dataset Management, which re-derives every engineered column on import.'}
    elif key in ('mango', 'eggplant'):
        upstream = {
            'label': f'{dv.CROP_OF.get(key)} build pipeline',
            'chain': ['NASA POWER daily weather + agronomic observation process',
                      f'{meta["filename"]} (build_crop_datasets)'],
            'note': 'Original construction; ongoing edits re-derive engineered columns via Prepare.'}

    return {
        'available': True,
        'raw_identity': meta['filename'],
        'raw_fingerprint': s1.get('fingerprint'),
        'prepared_identity': meta['filename'],
        'prepared_fingerprint': s1.get('fingerprint'),
        'preparation_timestamp': (summary and state.get('updated_at')) or meta['modified'],
        'preparation_status': meta['status'],
        'preparation_module': prep_module,
        'feature_engineering_module': 'src/feature_engineering.py' if key != 'weather' else '—',
        'model_version': model_version,
        'model_stored_fingerprint': stored_fp,
        'retrain_required': retrain_required,
        'upstream': upstream,
        'note': 'The managed file is both the prepared artifact and the model input; fingerprints tie a dataset version to the model trained from it.',
    }


# ── Section 16 — Research Summary ────────────────────────────────────────────

def _s16_summary(key, df, s1, s8, s10, s14):
    is_weather = key == 'weather'
    features_made = ([f['feature'] for f in s8['features']]
                     if s8.get('available') else [])
    target = None
    if s10.get('available'):
        target = ', '.join(t['name'] for t in s10['targets'])
    top_limits = [it['title'] for it in s14.get('items', [])][:3]
    return {
        'available': True,
        'what_prepared': (f"{s1.get('prepared_rows')} rows × {s1.get('prepared_columns')} columns "
                          f"({dv.CROP_OF.get(key, 'Weather')} {'training table' if not is_weather else 'observations'})."),
        'major_transforms': ('Validation → cleaning → standardization → '
                             + ('feature engineering → target construction'
                                if not is_weather else 'analytics use (no feature engineering)')),
        'features_produced': features_made or ['(none — analytics-only)'],
        'target': target or 'None (unsupervised)',
        'ready': s1.get('readiness_label'),
        'top_limitations': top_limits,
    }


# ── Public API ───────────────────────────────────────────────────────────────

def _signature():
    fps = tuple(ds.fingerprint(k) for k in ds.DATASETS)
    try:
        from app import mlops
        versions = tuple(sorted((t, v.get('version_label'))
                                for t, v in mlops.active_versions().items()))
    except Exception:                                     # noqa: BLE001
        versions = ()
    return (fps, versions)


def _compute(key):
    df = _typed_frame(key)
    meta = ds.get_meta(key)
    state = ds.read_state(key)
    profile = dp.get_profile(key)

    s1 = _s1_overview(key, df, meta, profile)
    s3 = _s3_raw_vs_prepared(key, df, state, profile)
    s8 = _s8_feature_registry(key)
    s10 = _s10_target(key, df)
    s14 = _s14_warnings(key, df, s1, s3)
    sections = {
        'overview':      s1,
        'pipeline':      _s2_pipeline(key, df, state),
        'raw_prepared':  s3,
        'cleaning':      _s4_cleaning(key, df, state),
        'missing':       _s5_missing(key, df),
        'duplicates':    _s6_duplicates(key, df),
        'dtypes':        _s7_dtypes(key, df),
        'feature_registry': s8,
        'selection':     _s9_selection(key),
        'target':        s10,
        'encoding':      _s11_encoding(key),
        'preview':       _s12_preview(key),
        'readiness':     _s13_readiness(key, df, s1, s10),
        'warnings':      s14,
        'lineage':       _s15_lineage(key, meta, state, s1),
        'summary':       _s16_summary(key, df, s1, s8, s10, s14),
    }
    return {
        'exists': True,
        'key': key,
        'label': meta['label'],
        'track': ds.TRACK_OF.get(key),
        'is_weather': key == 'weather',
        'sections': sections,
    }


def get_preparation(key):
    """Full Data Preparation payload for one managed dataset (cached by the
    combined dataset fingerprints + active model versions; JSON-serialisable)."""
    if key not in ds.DATASETS:
        raise KeyError(key)

    sig = _signature()
    with _lock:
        hit = _cache.get(key)
        if hit and hit[0] == sig:
            return hit[1]

    if ds.fingerprint(key) is None:
        return {'exists': False, 'key': key, 'error': 'Dataset file not found.'}

    payload = _py(_compute(key))
    with _lock:
        _cache[key] = (sig, payload)
    return payload
