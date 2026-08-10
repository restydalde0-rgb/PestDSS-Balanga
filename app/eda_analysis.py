"""Data Understanding (EDA) — read-only analysis engine (CRISP-DM Phase 2).

Computes, dynamically from the files on disk, everything the interactive Data
Understanding module renders: the fourteen research sections (overview,
descriptive statistics, missing values, duplicates, distributions, correlation,
outliers, class distribution, seasonality, crop-specific summary, feature
relationships, data-leakage screening, auto-generated insights and research
limitations) for each of the four managed datasets.

Design guarantees (identical spirit to ``app.dataset_profile``):
  * 100% READ-ONLY — never writes a file, never calls ``prepare()``, never
    touches a model, a prediction or the database. It only READS the CSVs.
  * Nothing is hardcoded — every number is computed from the current file.
  * The analysis ENGINE is separated from rendering: this module emits a plain,
    JSON-serialisable dict; ``static/js/eda_dashboard.js`` draws the charts.
  * It reuses the project's existing contracts rather than redefining them:
      - ``app.datasets``            — file registry, typed read, fingerprint, meta.
      - ``app.dataset_dictionary``  — ML feature / target lists, column metadata.
      - ``app.dataset_validation``  — numeric bounds, stage vocab, crop labels.
      - ``pest_taxonomy.TAXONOMY``  — Pest-vs-Disease biological labels.
  * Correlation / leakage / relationship outputs are labelled OBSERVED statistics
    only — the module never asserts causation.

Results are cached in-process keyed by the combined SHA-256 fingerprints of all
managed datasets, so any import / record edit invalidates automatically.
"""
import math
import os
import threading

import numpy as np
import pandas as pd

from app import datasets as ds
from app import dataset_dictionary as dd
from app import dataset_validation as dv

# src/ is placed on sys.path by dataset_validation before this import runs.
from pest_taxonomy import TAXONOMY                       # noqa: E402


# ── Constants (mirrors eda.py / the dashboard identity) ──────────────────────

MONTH_ABBR = ['', 'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
              'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
SEV_MAP = {0: 'Low', 1: 'Moderate', 2: 'High'}
SEV_ORDER = ['Low', 'Moderate', 'High']
WET_MONTHS = {6, 7, 8, 9, 10, 11}          # Jun–Nov (matches eda.py season rule)

# Continuous measurement columns worth distribution / outlier analysis, per
# family. Encoded flags, identifiers and near-constant columns are excluded on
# purpose (an "outlier" in a 0/1 flag or a Year is not meaningful).
CONTINUOUS_CROP = ['temp', 'tempmax', 'tempmin', 'humidity', 'rainfall',
                   'temp_range', 'Area_Affected']
CONTINUOUS_WEATHER = ['temp', 'tempmax', 'tempmin', 'humidity', 'dew', 'precip',
                      'windspeed', 'windgust', 'sealevelpressure', 'cloudcover',
                      'visibility', 'solarradiation', 'uvindex']

SMALL_N = 300           # research "small dataset" threshold for the limitations
IMBALANCE_FLAG = 3.0    # majority/minority ratio that flags class imbalance
LEAKAGE_CORR = 0.85     # |corr(feature, target)| that raises a leakage warning

_lock = threading.Lock()
_cache = {}             # key -> (fingerprints_tuple, payload)


# ── Small helpers ────────────────────────────────────────────────────────────

def _py(o):
    """Recursively convert numpy scalars / NaN / inf to plain JSON-safe Python
    so ``flask.jsonify`` never chokes and the browser's JSON.parse never sees a
    bare NaN."""
    if isinstance(o, dict):
        return {k: _py(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_py(v) for v in o]
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating):
        o = float(o)
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, float):
        return None if (math.isnan(o) or math.isinf(o)) else round(o, 4)
    return o


def _typed_frame(key):
    """Type-inferred read of the active dataset file (pandas guesses dtypes),
    used for honest dtypes / memory / statistics. Read-only. For weather, adds a
    numeric ``_month`` / ``_year`` derived from the date for seasonal grouping."""
    path = ds.DATASETS[key]['path']
    df = pd.read_csv(path, encoding='utf-8-sig')
    if key == 'weather' and 'datetime' in df.columns:
        dt = pd.to_datetime(df['datetime'], errors='coerce')
        df['_year'] = dt.dt.year
        df['_month'] = dt.dt.month
    return df


def _numeric_cols(df):
    return list(df.select_dtypes(include=[np.number]).columns)


def _human_bytes(n):
    n = float(n)
    for unit in ('B', 'KB', 'MB', 'GB'):
        if n < 1024 or unit == 'GB':
            return f'{n:.1f} {unit}'
        n /= 1024
    return f'{n:.1f} GB'


def _describe(series):
    """Full descriptive-statistics block for one numeric column (Section 2)."""
    s = pd.to_numeric(series, errors='coerce').dropna()
    if s.empty:
        return None
    q1, q2, q3 = (float(s.quantile(0.25)), float(s.quantile(0.50)),
                  float(s.quantile(0.75)))
    modes = s.mode()
    return {
        'count': int(s.count()),
        'mean': float(s.mean()),
        'median': q2,
        'mode': float(modes.iloc[0]) if len(modes) else None,
        'min': float(s.min()),
        'max': float(s.max()),
        'std': float(s.std()) if len(s) > 1 else 0.0,
        'variance': float(s.var()) if len(s) > 1 else 0.0,
        'q1': q1,
        'q3': q3,
        'iqr': q3 - q1,
    }


def _histogram(series, bins=12):
    s = pd.to_numeric(series, errors='coerce').dropna()
    if s.empty or s.nunique() < 2:
        return None
    counts, edges = np.histogram(s.values, bins=min(bins, max(s.nunique(), 2)))
    return {
        'labels': [f'{edges[i]:.1f}–{edges[i + 1]:.1f}'
                   for i in range(len(counts))],
        'counts': [int(c) for c in counts],
    }


def _category_counts(series, order=None, limit=None):
    s = series.astype(str).str.strip()
    s = s[s != ''].replace('nan', np.nan).dropna()
    vc = s.value_counts()
    if order:
        vc = vc.reindex([str(o) for o in order]).dropna()
    elif limit:
        vc = vc.head(limit)
    return {'labels': [str(i) for i in vc.index],
            'counts': [int(v) for v in vc.values]}


def _boxplot_stats(series):
    """IQR fences + whiskers + outlier list for one column (Section 7)."""
    s = pd.to_numeric(series, errors='coerce').dropna()
    if len(s) < 4:
        return None
    q1, q3 = float(s.quantile(0.25)), float(s.quantile(0.75))
    iqr = q3 - q1
    lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
    outliers = s[(s < lo) | (s > hi)]
    inliers = s[(s >= lo) & (s <= hi)]
    return {
        'min': float(s.min()), 'q1': q1, 'median': float(s.median()),
        'q3': q3, 'max': float(s.max()), 'iqr': iqr,
        'lower_fence': lo, 'upper_fence': hi,
        'whisker_low': float(inliers.min()) if len(inliers) else float(s.min()),
        'whisker_high': float(inliers.max()) if len(inliers) else float(s.max()),
        'n_outliers': int(len(outliers)),
        'pct_outliers': round(100 * len(outliers) / len(s), 1),
        'outlier_sample': [float(v) for v in outliers.head(12)],
    }


def _pearson(df, a, b):
    """Observed Pearson r between two columns (NaN-safe); None if undefined."""
    x = pd.to_numeric(df.get(a), errors='coerce')
    y = pd.to_numeric(df.get(b), errors='coerce')
    if x is None or y is None:
        return None
    m = x.notna() & y.notna()
    if m.sum() < 3 or x[m].nunique() < 2 or y[m].nunique() < 2:
        return None
    return float(x[m].corr(y[m]))


# ── Section builders ─────────────────────────────────────────────────────────

def _s1_overview(key, df, meta):
    is_weather = key == 'weather'
    dtypes = df.drop(columns=[c for c in ('_year', '_month') if c in df.columns],
                     errors='ignore').dtypes
    dtype_counts = {}
    for t in dtypes:
        dtype_counts[str(t)] = dtype_counts.get(str(t), 0) + 1

    if is_weather:
        dt = pd.to_datetime(df['datetime'], errors='coerce').dropna()
        coverage = (f'{dt.min():%b %d, %Y} – {dt.max():%b %d, %Y}'
                    if len(dt) else '—')
        n_classes = None
        real = len(df)
        synth = 0
    else:
        yrs = sorted(int(y) for y in pd.to_numeric(df['Year'], errors='coerce')
                     .dropna().unique())
        coverage = (f'{yrs[0]}–{yrs[-1]}' if len(yrs) > 1
                    else (str(yrs[0]) if yrs else '—'))
        n_classes = int(df['Pest'].astype(str).str.strip().replace('', np.nan)
                        .nunique())
        real = int(pd.to_numeric(df.get('is_real'), errors='coerce')
                   .fillna(0).eq(1).sum())
        synth = len(df) - real

    # Deliberately NOT reported here: missing cells, duplicate rows and file
    # size. Those are dataset-health facts and belong to Dataset Intelligence;
    # this snapshot only carries what an analysis needs for context.
    return {
        'available': True,
        'total_rows': int(len(df)),
        'total_columns': int(len(dtypes)),
        'data_types': dtype_counts,
        'memory_usage': _human_bytes(df.memory_usage(deep=True).sum()),
        'date_coverage': coverage,
        'n_classes': n_classes,
        'n_features': len(dd.ML_FEATURES_OF.get(key, [])),
        'n_numeric': len([c for c in _numeric_cols(df)
                          if c not in ('_year', '_month')]),
        'real_records': real,
        'synthetic_records': synth,
        'last_modified': meta['modified'],
    }


def _s2_descriptive(df):
    cols = [c for c in _numeric_cols(df) if c not in ('_year', '_month')]
    rows = []
    for c in cols:
        d = _describe(df[c])
        if d:
            rows.append({'column': c, **d})
    return {'available': bool(rows), 'columns': rows}


# Missing-value and duplicate analysis deliberately live on the Dataset
# Intelligence page (dataset_profile._missing_by_column / ._duplicates): they
# answer "is this dataset usable?", which is a health question, and repeating
# them here made the two pages read as two versions of the same report.


def _s5_distribution(key, df):
    is_weather = key == 'weather'
    numeric = {}
    for c in (['temp', 'humidity', 'precip'] if is_weather
              else ['temp', 'humidity', 'rainfall', 'Area_Affected']):
        if c in df.columns:
            h = _histogram(df[c])
            if h:
                numeric[c] = h
    categorical = {}
    if 'severity' in df.columns:
        sev = pd.to_numeric(df['severity'], errors='coerce').map(SEV_MAP)
        categorical['Severity'] = _category_counts(sev, order=SEV_ORDER)
    if 'Pest' in df.columns:
        categorical['Pest'] = _category_counts(df['Pest'], limit=15)
    if 'Growth_Stage' in df.columns:
        order = list(dv.STAGE_MAP_OF.get(key, {}))
        categorical['Growth Stage'] = _category_counts(df['Growth_Stage'],
                                                       order=order or None)
    if 'Crop' in df.columns:
        categorical['Crop'] = _category_counts(df['Crop'])
    month_col = '_month' if is_weather else ('Month' if 'Month' in df else None)
    if month_col:
        mc = pd.to_numeric(df[month_col], errors='coerce').dropna().astype(int)
        vc = mc.value_counts().reindex(range(1, 13), fill_value=0)
        categorical['Month'] = {'labels': [MONTH_ABBR[m] for m in range(1, 13)],
                                'counts': [int(vc[m]) for m in range(1, 13)]}
    return {'available': bool(numeric or categorical),
            'numeric': numeric, 'categorical': categorical}


def _s6_correlation(df):
    cols = [c for c in _numeric_cols(df) if c not in ('_year', '_month')]
    num = df[cols]
    num = num.loc[:, num.nunique() > 1]
    if num.shape[1] < 2:
        return {'available': False,
                'reason': 'Not enough varying numeric columns to correlate.'}
    corr = num.corr(numeric_only=True)
    labels = list(corr.columns)
    matrix = [[None if pd.isna(v) else round(float(v), 3) for v in row]
              for row in corr.values]
    pairs = []
    for i in range(len(labels)):
        for j in range(i + 1, len(labels)):
            v = corr.iloc[i, j]
            if pd.notna(v):
                pairs.append({'a': labels[i], 'b': labels[j],
                              'r': round(float(v), 3)})
    pairs.sort(key=lambda p: abs(p['r']), reverse=True)
    pos = [p for p in pairs if p['r'] > 0][:5]
    neg = sorted([p for p in pairs if p['r'] < 0],
                 key=lambda p: p['r'])[:5]
    return {
        'available': True,
        'labels': labels,
        'matrix': matrix,
        'strongest_positive': pos,
        'strongest_negative': neg,
        'note': ('Pearson correlation shows OBSERVED linear association only — '
                 'it is not evidence of causation.'),
    }


def _s7_outliers(key, df):
    cols = (CONTINUOUS_WEATHER if key == 'weather' else CONTINUOUS_CROP)
    boxes = []
    for c in cols:
        if c in df.columns:
            b = _boxplot_stats(df[c])
            if b:
                boxes.append({'column': c, **b})
    affected = [b['column'] for b in boxes if b['n_outliers'] > 0]
    return {'available': bool(boxes), 'boxplots': boxes,
            'affected_features': affected,
            'total_outliers': int(sum(b['n_outliers'] for b in boxes)),
            'note': 'IQR rule (1.5×IQR fences). Analysis only — no row removed.'}


def _imbalance(counts):
    vals = [c for c in counts if c > 0]
    if not vals:
        return None
    return round(max(vals) / min(vals), 2)


def _s8_class_distribution(key, df):
    if key == 'weather':
        return {'available': False,
                'reason': 'The weather dataset carries no class / target column.'}
    blocks = {}
    if 'severity' in df.columns:
        sev = pd.to_numeric(df['severity'], errors='coerce').map(SEV_MAP)
        blocks['Severity'] = _category_counts(sev, order=SEV_ORDER)
    if 'Pest' in df.columns:
        blocks['Pest / Disease'] = _category_counts(df['Pest'])
    if 'Growth_Stage' in df.columns:
        order = list(dv.STAGE_MAP_OF.get(key, {}))
        blocks['Growth Stage'] = _category_counts(df['Growth_Stage'],
                                                  order=order or None)
    if 'Crop' in df.columns:
        blocks['Crop'] = _category_counts(df['Crop'])
    imbalance = {}
    for name, b in blocks.items():
        ratio = _imbalance(b['counts'])
        if ratio is not None:
            i_max = int(np.argmax(b['counts']))
            i_min = int(np.argmin(b['counts']))
            imbalance[name] = {
                'ratio': ratio,
                'majority': b['labels'][i_max],
                'majority_count': b['counts'][i_max],
                'minority': b['labels'][i_min],
                'minority_count': b['counts'][i_min],
                'imbalanced': ratio >= IMBALANCE_FLAG,
            }
    return {'available': bool(blocks), 'blocks': blocks, 'imbalance': imbalance}


def _s9_seasonal(key, df):
    is_weather = key == 'weather'
    month_col = '_month' if is_weather else ('Month' if 'Month' in df else None)
    year_col = '_year' if is_weather else ('Year' if 'Year' in df else None)
    if not month_col:
        return {'available': False, 'reason': 'No month information available.'}
    mc = pd.to_numeric(df[month_col], errors='coerce')
    wet = mc.isin(WET_MONTHS)

    monthly = mc.dropna().astype(int).value_counts().reindex(
        range(1, 13), fill_value=0)
    out = {
        'available': True,
        'wet_count': int(wet.sum()),
        'dry_count': int((~wet & mc.notna()).sum()),
        'monthly_trend': {'labels': [MONTH_ABBR[m] for m in range(1, 13)],
                          'counts': [int(monthly[m]) for m in range(1, 13)]},
    }
    if year_col:
        yc = pd.to_numeric(df[year_col], errors='coerce').dropna().astype(int)
        yv = yc.value_counts().sort_index()
        out['yearly_trend'] = {'labels': [str(y) for y in yv.index],
                               'counts': [int(v) for v in yv.values]}
    if is_weather:
        for c, lbl in (('precip', 'rain_mean'), ('temp', 'temp_mean')):
            if c in df.columns:
                v = pd.to_numeric(df[c], errors='coerce')
                out[f'wet_{lbl}'] = round(float(v[wet].mean()), 2)
                out[f'dry_{lbl}'] = round(float(v[~wet].mean()), 2)
        return out
    # Crop: season × severity, season × pest
    if 'severity' in df.columns:
        sev = pd.to_numeric(df['severity'], errors='coerce').map(SEV_MAP)
        ct = pd.crosstab(np.where(wet, 'Wet', 'Dry'), sev)
        ct = ct.reindex(columns=SEV_ORDER, fill_value=0)
        out['season_severity'] = {
            'seasons': list(ct.index),
            'labels': SEV_ORDER,
            'counts': [[int(ct.loc[s, c]) for c in SEV_ORDER]
                       for s in ct.index],
        }
    if 'Pest' in df.columns:
        ct = pd.crosstab(df['Pest'].astype(str).str.strip(),
                         np.where(wet, 'Wet', 'Dry'))
        for s in ('Wet', 'Dry'):
            if s not in ct.columns:
                ct[s] = 0
        ct = ct.sort_values('Wet', ascending=False)
        out['season_pest'] = {
            'pests': [str(i) for i in ct.index],
            'wet': [int(v) for v in ct['Wet']],
            'dry': [int(v) for v in ct['Dry']],
        }
    return out


def _s10_crop_specific(key, df):
    if key == 'weather':
        return {'available': False,
                'reason': 'Crop-specific analysis applies to the crop datasets.'}
    out = {'available': True, 'crop': dv.CROP_OF.get(key, key.title())}
    if 'Pest' in df.columns:
        vc = df['Pest'].astype(str).str.strip().replace('', np.nan).dropna() \
            .value_counts()
        out['most_common_pest'] = (str(vc.index[0]) if len(vc) else None)
        out['most_common_pest_count'] = int(vc.iloc[0]) if len(vc) else 0
    if 'severity' in df.columns:
        sev = pd.to_numeric(df['severity'], errors='coerce').map(SEV_MAP)
        out['severity'] = _category_counts(sev, order=SEV_ORDER)
    weather = {}
    for c, lbl in (('temp', 'Avg Temp (°C)'), ('humidity', 'Avg Humidity (%)'),
                   ('rainfall', 'Avg Rainfall (mm)')):
        if c in df.columns:
            v = pd.to_numeric(df[c], errors='coerce').dropna()
            if len(v):
                weather[lbl] = round(float(v.mean()), 1)
    out['weather_summary'] = weather
    if 'Month' in df.columns:
        mc = pd.to_numeric(df['Month'], errors='coerce').dropna().astype(int)
        vc = mc.value_counts().reindex(range(1, 13), fill_value=0)
        out['monthly_trend'] = {'labels': [MONTH_ABBR[m] for m in range(1, 13)],
                                'counts': [int(vc[m]) for m in range(1, 13)]}
    if 'Growth_Stage' in df.columns:
        order = list(dv.STAGE_MAP_OF.get(key, {}))
        out['growth_stage'] = _category_counts(df['Growth_Stage'],
                                               order=order or None)
    return out


def _s11_relationships(key, df):
    if key == 'weather' or 'severity' not in df.columns:
        return {'available': False,
                'reason': 'Feature-vs-severity analysis needs a severity target.'}
    sev = pd.to_numeric(df['severity'], errors='coerce')
    rel = []
    feat_labels = [('temp', 'Temperature'), ('humidity', 'Humidity'),
                   ('rainfall', 'Rainfall'), ('Area_Affected', 'Area Affected'),
                   ('growth_stage_enc', 'Growth Stage')]
    for col, label in feat_labels:
        if col not in df.columns:
            continue
        val = pd.to_numeric(df[col], errors='coerce')
        means = {}
        for code, name in SEV_MAP.items():
            m = val[sev == code].dropna()
            means[name] = round(float(m.mean()), 2) if len(m) else None
        rel.append({'feature': label, 'column': col,
                    'corr': _pearson(df, col, 'severity'),
                    'means_by_severity': means})
    month_outbreak = None
    if 'Month' in df.columns:
        mc = pd.to_numeric(df['Month'], errors='coerce').dropna().astype(int)
        vc = mc.value_counts().reindex(range(1, 13), fill_value=0)
        month_outbreak = {'labels': [MONTH_ABBR[m] for m in range(1, 13)],
                          'counts': [int(vc[m]) for m in range(1, 13)]}
    return {'available': bool(rel), 'relationships': rel,
            'month_outbreak': month_outbreak,
            'note': ('Values are OBSERVED averages and correlations in this '
                     'dataset, not proof that a feature causes higher severity.')}


def _s12_leakage(key, df):
    if key == 'weather':
        return {'available': False,
                'reason': 'No prediction target in the weather dataset.'}
    warnings = []
    features = dd.ML_FEATURES_OF.get(key, [])
    if 'severity' in df.columns:
        for col in features:
            r = _pearson(df, col, 'severity')
            if r is not None and abs(r) >= LEAKAGE_CORR:
                warnings.append({
                    'feature': col, 'target': 'severity', 'corr': round(r, 3),
                    'message': (f'"{col}" is very strongly correlated with '
                                f'severity (r = {r:.2f}); check that it is not a '
                                'proxy for the target.'),
                })
    if 'Area_Affected' in df.columns and 'severity' in df.columns:
        r = _pearson(df, 'Area_Affected', 'severity')
        warnings.append({
            'feature': 'Area_Affected', 'target': 'severity',
            'corr': None if r is None else round(r, 3),
            'message': ('Structural note: in the synthetic generator severity is '
                        'the latent cause and Area_Affected is its downstream '
                        'effect, so the two are related by construction. '
                        'Area_Affected is NOT used as a model input (it only '
                        'anchors severity thresholds during Prepare), which '
                        'avoids leakage into the trained models.'),
        })
    return {'available': True, 'warnings': warnings,
            'clean': len(warnings) == 0,
            'note': ('Warnings only — these are screening heuristics for the '
                     'researcher, not automatic changes to the data.')}


def _s13_insights(key, df, s1, s6, s8, s9, row_counts):
    out = []
    # Largest crop dataset (cross-dataset, computed from live row counts).
    crop_counts = {k: v for k, v in row_counts.items() if k != 'weather'}
    if crop_counts and key in crop_counts:
        biggest = max(crop_counts, key=crop_counts.get)
        if biggest == key:
            out.append(f'{dv.CROP_OF.get(key, key.title())} holds the largest '
                       f'training table of the three crops '
                       f'({crop_counts[key]} records).')
    # Seasonal dominance.
    if s9.get('available') and s9.get('wet_count') is not None:
        wet, dry = s9['wet_count'], s9['dry_count']
        if wet + dry > 0:
            season = 'wet' if wet >= dry else 'dry'
            share = round(100 * max(wet, dry) / (wet + dry))
            out.append(f'Most observations ({share}%) fall in the {season} '
                       f'season (Jun–Nov vs Dec–May).')
    # Strongest observed correlate of severity.
    if key != 'weather' and 'severity' in df.columns:
        best, best_r = None, 0.0
        for col in dd.ML_FEATURES_OF.get(key, []):
            r = _pearson(df, col, 'severity')
            if r is not None and abs(r) > abs(best_r):
                best, best_r = col, r
        if best:
            out.append(f'Among the model features, "{best}" shows the strongest '
                       f'observed correlation with severity (r = {best_r:.2f}); '
                       'this is association, not causation.')
    # High-severity representation.
    sev_block = s8.get('blocks', {}).get('Severity') if s8.get('available') else None
    if sev_block and 'High' in sev_block['labels']:
        i = sev_block['labels'].index('High')
        total = sum(sev_block['counts'])
        share = round(100 * sev_block['counts'][i] / total) if total else 0
        if share < 20:
            out.append(f'High-severity cases are under-represented '
                       f'({share}% of rows) — a class-imbalance the modelling '
                       'must account for.')
        else:
            out.append(f'High-severity cases are well represented '
                       f'({share}% of rows) because climate-coverage rows were '
                       'deliberately added to teach realistic extreme-risk behaviour.')
    # Cleanliness notes are NOT repeated here — missing cells and duplicate
    # rows are reported once, on Dataset Intelligence.

    # Caveats that qualify how the findings above may be read. Dataset-health
    # limitations (missing values, no barangay column, unavailable agronomic
    # variables, analytics-only weather) live on Dataset Intelligence; only the
    # ones that change the INTERPRETATION of these statistics are kept here.
    caveats = []
    n = s1['total_rows']
    if n < SMALL_N:
        caveats.append({
            'title': 'Small sample',
            'detail': (f'{n} records — modest for statistical inference; the '
                       'patterns above are indicative and would sharpen with '
                       'more field data.')})
    imbalanced = [f'{name} (ratio {info["ratio"]}:1)'
                  for name, info in s8.get('imbalance', {}).items()
                  if info.get('imbalanced')]
    if imbalanced:
        caveats.append({
            'title': 'Class imbalance',
            'detail': 'Uneven class sizes in ' + ', '.join(imbalanced) +
                      ' — per-class findings for the smaller classes rest on '
                      'fewer observations.'})
    if s1.get('synthetic_records', 0) > 0:
        caveats.append({
            'title': 'Synthetic augmentation',
            'detail': (f'{s1["synthetic_records"]} of {n} rows are synthetic '
                       '(simulated agronomy over real NASA POWER weather), so '
                       'the relationships below partly reflect the documented '
                       'generator, not only observed nature.')})
    if key == 'weather':
        caveats.append({
            'title': 'US units',
            'detail': ('This Visual Crossing export is in °F and inches; figures '
                       'above are in those units, unlike the crop tables (°C, mm).')})
    caveats.append({
        'title': 'Association, not causation',
        'detail': ('Every correlation, relationship and seasonal pattern here is '
                   'an observed statistic. None of it establishes cause.')})

    return {'available': bool(out), 'items': out, 'caveats': caveats}


# ── Public API ───────────────────────────────────────────────────────────────

def _fingerprints():
    return tuple(ds.fingerprint(k) for k in ds.DATASETS)


def _compute(key):
    df = _typed_frame(key)
    meta = ds.get_meta(key)
    row_counts = {k: ds.get_meta(k)['records'] for k in ds.DATASETS}

    s1 = _s1_overview(key, df, meta)
    s6 = _s6_correlation(df)
    s8 = _s8_class_distribution(key, df)
    s9 = _s9_seasonal(key, df)
    sections = {
        # Missing-value and duplicate analysis live on Dataset Intelligence.
        'overview':       s1,
        'descriptive':    _s2_descriptive(df),
        'distribution':   _s5_distribution(key, df),
        'correlation':    s6,
        'outliers':       _s7_outliers(key, df),
        'class_balance':  s8,
        'seasonal':       s9,
        'crop_specific':  _s10_crop_specific(key, df),
        'relationships':  _s11_relationships(key, df),
        'leakage':        _s12_leakage(key, df),
        'insights':       _s13_insights(key, df, s1, s6, s8, s9, row_counts),
    }
    return {
        'exists': True,
        'key': key,
        'label': meta['label'],
        'track': meta['track'],
        'is_weather': key == 'weather',
        'sections': sections,
    }


def get_eda(key):
    """Full Data Understanding payload for one managed dataset (cached by the
    combined dataset fingerprints; JSON-serialisable)."""
    if key not in ds.DATASETS:
        raise KeyError(key)

    fps = _fingerprints()
    with _lock:
        hit = _cache.get(key)
        if hit and hit[0] == fps:
            return hit[1]

    if ds.fingerprint(key) is None:
        return {'exists': False, 'key': key,
                'error': 'Dataset file not found.'}

    payload = _py(_compute(key))
    with _lock:
        _cache[key] = (fps, payload)
    return payload
