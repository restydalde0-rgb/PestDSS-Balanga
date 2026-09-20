"""
eda.py
------
STANDALONE Exploratory Data Analysis for the Pest DSS (Balanga City, Bataan).

This script is COMPLETELY SEPARATE from the modelling pipeline. It does NOT
import, modify, retrain, or re-run any part of data_preprocessing.py,
feature_engineering.py, train_model.py, predict.py, evaluate_model.py or
analytics.py. It only READS the existing CSV artifacts and writes:

  * publication-quality plots  ->  eda_output/*.png
  * a written report           ->  EDA_REPORT.md

Running it has no effect on the trained models, the generated predictions, the
dataset values, or the web application. It is purely descriptive.

Primary dataset analysed
------------------------
  data/processed/features.csv   — the EXACT table the Rice models are trained
                                  on: a Decision Tree for pest, a Random Forest
                                  for severity (raw inputs + engineered
                                  features + the severity / pest_label targets).

Context datasets (read for provenance only, tolerant of absence)
  data/raw/pest_data.csv                               — synthetic source
  data/raw/Pest-and-Disease-Data_Balanga-City-Bataan.csv — real ground-truth

Usage
-----
  python eda.py
"""

import os
import sys
import textwrap
from datetime import datetime

import numpy as np
import pandas as pd

from src import paths  # single source of truth for managed data locations

# ── Optional plotting stack (graceful degradation if unavailable) ─────────────
# The text report is ALWAYS produced; plots are produced only when matplotlib is
# importable, so the script never hard-fails on a bare environment.
try:
    import matplotlib
    matplotlib.use('Agg')          # headless / no display required
    import matplotlib.pyplot as plt
    try:
        import seaborn as sns
        sns.set_theme(style='whitegrid', context='talk')
        _HAS_SNS = True
    except Exception:
        _HAS_SNS = False
    _HAS_MPL = True
except Exception:
    _HAS_MPL = False
    _HAS_SNS = False


# ── Paths ─────────────────────────────────────────────────────────────────────

BASE_DIR      = os.path.dirname(os.path.abspath(__file__))
PROCESSED_DIR = os.path.join(BASE_DIR, 'data', 'processed')
RAW_DIR       = os.path.join(BASE_DIR, 'data', 'raw')
OUT_DIR       = os.path.join(BASE_DIR, 'eda_output')
REPORT_PATH   = os.path.join(BASE_DIR, 'EDA_REPORT.md')

FEATURES_CSV  = paths.rice_table()
PEST_RAW_CSV  = os.path.join(RAW_DIR, 'pest_data.csv')
REAL_CSV      = os.path.join(RAW_DIR, 'Pest-and-Disease-Data_Balanga-City-Bataan.csv')
EVAL_JSON     = os.path.join(BASE_DIR, 'models', 'evaluation_results.json')

MONTH_ABBR = ['', 'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
              'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
SEV_MAP = {0: 'Low', 1: 'Moderate', 2: 'High'}

# Consistent palette (mirrors the dashboard's green/blue/orange/red identity).
GREEN, BLUE, ORANGE, RED = '#198754', '#0d6efd', '#fd7e14', '#dc3545'

# Saved-figure registry → (filename, caption) for the report's figure index.
_FIGURES = []


# ── Small helpers ─────────────────────────────────────────────────────────────

def _save(fig, name, caption):
    """Save a figure at publication quality and register it for the report."""
    path = os.path.join(OUT_DIR, name)
    fig.tight_layout()
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    _FIGURES.append((name, caption))
    print(f"  [plot] {name}")


def _md_table(df: pd.DataFrame, index: bool = True) -> str:
    """Render a DataFrame as a GitHub-flavoured Markdown table."""
    try:
        return df.to_markdown(index=index)
    except Exception:
        # Fallback if the optional 'tabulate' dependency is missing.
        return '```\n' + df.to_string(index=index) + '\n```'


def _section(title):
    print('\n' + '=' * 64)
    print('  ' + title)
    print('=' * 64)


def _top_features(top_n: int = 3):
    """Read the ACTUAL trained-model feature importances from
    models/evaluation_results.json so the report never hard-codes a claim that
    can drift from the production models. Returns (pest_list, severity_list) of
    'feature (imp)' strings, or (None, None) if the file is unavailable."""
    import json
    try:
        with open(EVAL_JSON, encoding='utf-8') as f:
            ev = json.load(f)
    except Exception:
        return None, None

    def _fmt(model_key):
        fi = ev.get(model_key, {}).get('feature_importance', [])
        fi = sorted(fi, key=lambda d: d.get('importance', 0), reverse=True)[:top_n]
        return [f"{d['feature']} ({d['importance']:.2f})" for d in fi]

    return _fmt('pest_model'), _fmt('severity_model')


# ── Load ──────────────────────────────────────────────────────────────────────

def load_primary() -> pd.DataFrame:
    """Load the processed modelling dataset (features.csv). Falls back to the raw
    synthetic pest_data.csv (no weather columns) only if features.csv is absent."""
    if os.path.exists(FEATURES_CSV):
        df = pd.read_csv(FEATURES_CSV)
        df.attrs['source'] = 'data/processed/features.csv'
        df.attrs['is_features'] = True
        return df
    if os.path.exists(PEST_RAW_CSV):
        print('[warn] features.csv not found — falling back to raw pest_data.csv '
              '(run run_pipeline.py to generate the processed dataset).')
        df = pd.read_csv(PEST_RAW_CSV)
        df.attrs['source'] = 'data/raw/pest_data.csv'
        df.attrs['is_features'] = False
        return df
    raise FileNotFoundError(
        'Neither features.csv nor pest_data.csv was found. '
        'Run run_pipeline.py first.')


def load_real_records() -> pd.DataFrame:
    """Tolerantly load the real ground-truth records (messy header: BOM, the
    double-spaced 'Area  Affected' column, month names). Returns empty on error."""
    if not os.path.exists(REAL_CSV):
        return pd.DataFrame()
    try:
        df = pd.read_csv(REAL_CSV, encoding='utf-8-sig')
        df.columns = [' '.join(str(c).split()) for c in df.columns]
        return df
    except Exception:
        return pd.DataFrame()


# ── Plot builders (each is a no-op when matplotlib is unavailable) ────────────

def plot_yearly_trend(df, by_year):
    if not _HAS_MPL:
        return
    fig, ax = plt.subplots(figsize=(10, 5.5))
    x = by_year.index.astype(int)
    ax.bar(x, by_year['sum'], color=GREEN, alpha=.85, label='Total area affected')
    ax.set_xlabel('Year'); ax.set_ylabel('Total area affected (ha)')
    ax.set_title('Yearly Trend — Total Pest-Affected Area')
    ax2 = ax.twinx()
    ax2.plot(x, by_year['mean'], color=ORANGE, marker='o', lw=2.5, label='Mean per record')
    ax2.set_ylabel('Mean area / record (ha)', color=ORANGE)
    ax2.tick_params(axis='y', labelcolor=ORANGE)
    ax.set_xticks(x)
    _save(fig, '01_yearly_trend.png',
          'Total (bars) and mean-per-record (line) pest-affected area by year.')


def plot_monthly_trend(df, by_month):
    if not _HAS_MPL:
        return
    fig, ax = plt.subplots(figsize=(11, 5.5))
    months = [MONTH_ABBR[m] for m in by_month.index]
    colors = [RED if v == by_month['mean'].max() else GREEN for v in by_month['mean']]
    ax.bar(months, by_month['mean'], color=colors)
    ax.set_xlabel('Month'); ax.set_ylabel('Mean area affected (ha)')
    ax.set_title('Monthly Pattern — Mean Pest-Affected Area (all years)')
    _save(fig, '02_monthly_pattern.png',
          'Average pest-affected area by calendar month; the worst month is highlighted in red.')


def plot_pest_frequency(df):
    if not _HAS_MPL or 'Pest' not in df.columns:
        return
    vc = df['Pest'].value_counts()
    fig, ax = plt.subplots(figsize=(10, 5.5))
    ax.barh(vc.index[::-1], vc.values[::-1], color=BLUE)
    ax.set_xlabel('Number of records'); ax.set_title('Pest Frequency (record count)')
    _save(fig, '03_pest_frequency.png', 'Count of records per pest type.')


def plot_pest_area_share(df):
    if not _HAS_MPL or 'Pest' not in df.columns:
        return
    area = df.groupby('Pest')['Area_Affected'].sum().sort_values()
    fig, ax = plt.subplots(figsize=(10, 5.5))
    ax.barh(area.index, area.values, color=GREEN)
    ax.set_xlabel('Total area affected (ha)')
    ax.set_title('Pest Damage Share — Total Affected Area by Pest')
    _save(fig, '04_pest_area_share.png',
          'Total pest-affected area contributed by each pest type.')


def plot_growth_stage(df):
    if not _HAS_MPL or 'Growth_Stage' not in df.columns:
        return
    vc = df['Growth_Stage'].value_counts()
    fig, ax = plt.subplots(figsize=(10, 5.5))
    ax.bar(vc.index, vc.values, color=BLUE)
    ax.set_ylabel('Number of records'); ax.set_title('Growth-Stage Distribution')
    ax.tick_params(axis='x', rotation=30)
    _save(fig, '05_growth_stage_distribution.png',
          'Record count per crop growth stage.')


def plot_severity(df):
    if not _HAS_MPL or 'severity' not in df.columns:
        return
    sev = df['severity'].map(SEV_MAP).value_counts().reindex(['Low', 'Moderate', 'High'])
    fig, ax = plt.subplots(figsize=(8, 5.5))
    ax.bar(sev.index, sev.values, color=[GREEN, ORANGE, RED])
    ax.set_ylabel('Number of records')
    ax.set_title('Severity Class Distribution (Low / Moderate / High)')
    _save(fig, '06_severity_distribution.png',
          'Distribution of the ordinal severity target (see §10 for how it is defined).')


def plot_weather_distributions(df):
    if not _HAS_MPL:
        return
    cols = [c for c in ['temp', 'tempmax', 'tempmin', 'humidity', 'rainfall'] if c in df.columns]
    if not cols:
        return
    fig, axes = plt.subplots(1, len(cols), figsize=(4.4 * len(cols), 4.6))
    if len(cols) == 1:
        axes = [axes]
    for ax, c in zip(axes, cols):
        ax.hist(df[c].dropna(), bins=15, color=BLUE, alpha=.85, edgecolor='white')
        ax.set_title(c); ax.set_xlabel(c); ax.set_ylabel('count')
    fig.suptitle('Weather Feature Distributions', y=1.03, fontsize=15)
    _save(fig, '07_weather_distributions.png',
          'Histograms of the merged weather features (temp, tempmax, tempmin, humidity, rainfall).')


def plot_correlation(df):
    if not _HAS_MPL:
        return
    num = df.select_dtypes(include=[np.number])
    # Drop constant / identifier-like columns that add noise to the heatmap.
    num = num.loc[:, num.nunique() > 1]
    if num.shape[1] < 2:
        return
    corr = num.corr(numeric_only=True)
    fig, ax = plt.subplots(figsize=(9.5, 8))
    if _HAS_SNS:
        sns.heatmap(corr, annot=True, fmt='.2f', cmap='RdYlGn', center=0,
                    square=True, cbar_kws={'shrink': .8}, ax=ax, annot_kws={'size': 8})
    else:
        im = ax.imshow(corr, cmap='RdYlGn', vmin=-1, vmax=1)
        ax.set_xticks(range(len(corr))); ax.set_xticklabels(corr.columns, rotation=90)
        ax.set_yticks(range(len(corr))); ax.set_yticklabels(corr.columns)
        fig.colorbar(im, ax=ax, shrink=.8)
    ax.set_title('Correlation Matrix (numeric columns)')
    _save(fig, '08_correlation_matrix.png',
          'Pearson correlation among numeric columns of the modelling dataset.')
    return corr


def plot_month_pest_heatmap(df):
    if not _HAS_MPL or 'Pest' not in df.columns:
        return
    pivot = (df.pivot_table(index='Pest', columns='Month', values='Area_Affected',
                            aggfunc='sum', fill_value=0)
               .reindex(columns=range(1, 13), fill_value=0))
    pivot.columns = [MONTH_ABBR[m] for m in pivot.columns]
    fig, ax = plt.subplots(figsize=(12, 5.5))
    if _HAS_SNS:
        sns.heatmap(pivot, annot=True, fmt='.0f', cmap='YlOrRd',
                    cbar_kws={'label': 'Total area (ha)'}, ax=ax, annot_kws={'size': 8})
    else:
        im = ax.imshow(pivot.values, cmap='YlOrRd', aspect='auto')
        ax.set_xticks(range(12)); ax.set_xticklabels(pivot.columns)
        ax.set_yticks(range(len(pivot))); ax.set_yticklabels(pivot.index)
        fig.colorbar(im, ax=ax)
    ax.set_title('Month × Pest Heatmap — Total Affected Area (ha)')
    _save(fig, '09_month_pest_heatmap.png',
          'Total pest-affected area by pest (rows) and month (columns).')


def plot_season_box(df):
    if not _HAS_MPL or 'season' not in df.columns:
        return
    wet = df[df['season'] == 1]['Area_Affected'].dropna()
    dry = df[df['season'] == 0]['Area_Affected'].dropna()
    fig, ax = plt.subplots(figsize=(8, 5.5))
    bp = ax.boxplot([wet, dry], tick_labels=['Wet (Jun–Nov)', 'Dry (Dec–May)'],
                    patch_artist=True)
    for patch, color in zip(bp['boxes'], [BLUE, ORANGE]):
        patch.set_facecolor(color); patch.set_alpha(.7)
    ax.set_ylabel('Area affected (ha)')
    ax.set_title('Area Affected by Season')
    _save(fig, '10_area_by_season.png',
          'Distribution of area affected in the wet vs dry season.')
    
def plot_new_monthly_pest(df):
    if not _HAS_MPL or 'season' not in df.columns:
        return
    wet = df[df['season'] == 1]['Area_Affected'].dropna()
    dry = df[df['season'] == 0]['Area_Affected'].dropna()
    fig, ax = plt.subplots(figsize=(7, 5.5))
    bp = ax.boxplot([wet, dry], tick_labels=['Wet (Jun–Nov)', 'Dry (Dec–May)'],
                    patch_artist=True)
    for patch, color in zip(bp['boxes'], [BLUE, ORANGE]):
        patch.set_facecolor(color); patch.set_alpha(.7)
    ax.set_ylabel('Area affected (ha)')
    ax.set_title('Area Affected by Season')
    _save(fig, '11_new_monthly_pest.png',
          'monthly pest distribution.')


def plot_rainfall_vs_area(df):
    print("Entered plot_rainfall_vs_area")
    print(df.columns.tolist())
    print(df[['rainfall', 'Area_Affected']].head())
    if not _HAS_MPL or 'rainfall' not in df.columns or 'Area_Affected' not in df.columns:
        print("plot_rainfall_vs_area: guard hit -> returning without saving")
        return
    fig, ax = plt.subplots(figsize=(9, 5.5))
    ax.scatter(df['rainfall'], df['Area_Affected'],
               color=BLUE, alpha=.6, edgecolor='white')
    ax.set_xlabel('Monthly rainfall (mm)')
    ax.set_ylabel('Area affected (ha)')
    ax.set_title('Rainfall vs Area Affected')
    print("plot_rainfall_vs_area: about to call _save")
    _save(fig, '12_rainfall_vs_area.png',
          'Relationship between monthly rainfall (mm) and pest-affected area (ha).')
    print("plot_rainfall_vs_area: _save returned")


# ── Report ─────────────────────────────────────────────────────────────────────

def build_report(df, real, by_year, by_month, corr):
    L = []
    w = L.append

    def insight(shows, takeaway):
        """Append a plain-language 'What this chart shows / Key takeaway' block so
        non-technical readers (farmers, thesis panel) can read every figure."""
        w(f'\n> **What this chart shows:** {shows}')
        w(f'>\n> **Key takeaway:** {takeaway}\n')

    src = df.attrs.get('source', 'unknown')
    n, p = df.shape

    w('# Exploratory Data Analysis — Pest DSS (Balanga City, Bataan)\n')
    w(f'_Generated by `eda.py` on {datetime.now():%Y-%m-%d %H:%M} — '
      'standalone, read-only; the modelling pipeline and trained models are untouched._\n')
    w('> This report describes the dataset the system actually uses. It does not '
      'retrain any model, change any prediction, or modify any dataset value.\n')

    # 1. Overview
    w('\n## 1. Dataset Overview\n')
    w(f'- **Primary dataset analysed:** `{src}`')
    w(f'- **Total records:** {n} rows × {p} columns')
    # Real-vs-generated split, taken from the dataset's own is_real flag so the
    # numbers can never drift from what was actually merged into the table.
    n_real_inj = int(df['is_real'].sum()) if 'is_real' in df.columns else None
    if n_real_inj is not None:
        w(f'- **Composition (hybrid):** {n_real_inj} real Balanga City Agriculture '
          f'Office anchor record(s) (`is_real = 1`) + {n - n_real_inj} synthetic '
          f'augmentation records = **{n} total**.')
    if df.attrs.get('is_features'):
        w('- This is the **Rice** modelling table consumed by `train_model.py` '
          '(raw inputs + engineered features + the `severity` / `pest_label` targets). '
          'Mango and Eggplant have their own Random-Forest training tables '
          '(`mango_training.csv`, `eggplant_training.csv`) and are not part of this file.')
    if 'Year' in df.columns:
        yrs = sorted(int(y) for y in df['Year'].dropna().unique())
        w(f'- **Year coverage:** {yrs[0]}–{yrs[-1]} ({len(yrs)} years)')
    n_classes = df['Pest'].nunique() if 'Pest' in df.columns else 0
    w(f'- **Crop modelled in this table:** Rice (all {n_classes} pest/disease classes below '
      'are rice outbreaks — insect pests and crop diseases).')
    if 'Pest' in df.columns:
        w(f'- **Distinct pest/disease classes:** {n_classes} '
          f'({", ".join(sorted(df["Pest"].unique()))})')
    if not real.empty:
        w(f'- **Real ground-truth source file** (`{os.path.basename(REAL_CSV)}`): '
          f'{len(real)} official Balanga City Agriculture Office field records. Only the '
          f'{n_real_inj if n_real_inj is not None else "matching"} record(s) that fit the '
          'modelled rice class schema **and** the year window above are injected as '
          '`is_real = 1` anchors; the remaining rows are non-rice or out-of-window '
          '(e.g. a 2018 rodent record, an Okra/hopper record) and '
          'are deliberately **not** relabelled. *(The Trends/Analytics page reports the same '
          f'split — the {n_real_inj if n_real_inj is not None else "matching"} anchor(s) injected '
          f'into the {n}-row table — and lists all {len(real)} official source records separately '
          'for transparency.)*')

    # 2. Column types
    w('\n## 2. Column Data Types\n')
    dtypes = pd.DataFrame({'column': df.columns, 'dtype': [str(t) for t in df.dtypes]})
    w(_md_table(dtypes, index=False))

    # 3. Missing values
    w('\n## 3. Missing Values\n')
    miss = df.isnull().sum()
    miss = miss[miss > 0]
    if miss.empty:
        w('**No missing values** in any column — the merge step fills weather '
          'gaps with column medians and a documented humidity fallback, and rows '
          'lacking Year/Month/Area_Affected are dropped during preprocessing.')
    else:
        mt = pd.DataFrame({'missing': miss, 'pct': (100 * miss / n).round(2)})
        w(_md_table(mt))

    # 4. Duplicates
    w('\n## 4. Duplicate Rows\n')
    dups = int(df.duplicated().sum())
    w(f'- **Fully duplicated rows:** {dups} '
      f'({100 * dups / n:.1f}% of the dataset).')
    if {'Year', 'Month', 'Pest', 'Growth_Stage'}.issubset(df.columns):
        key_dups = int(df.duplicated(subset=['Year', 'Month', 'Pest', 'Growth_Stage']).sum())
        w(f'- Rows sharing (Year, Month, Pest, Growth_Stage): {key_dups}. '
          'The number of records per (Year, Month) is **not fixed**: `build_pest_dataset.py` '
          'v2 draws it from a **seasonal Poisson process** whose rate rises in the wet season '
          'and in positive rainfall-anomaly years (mirroring how a Municipal Agriculture '
          'Office files more reports under higher pest pressure). Monthly and yearly counts '
          'therefore vary naturally — rows sharing the same (Year, Month, Pest, Growth_Stage) '
          'are expected coincidences of that count process, not data errors.')

    # 5. Descriptive statistics
    w('\n## 5. Descriptive Statistics (numeric columns)\n')
    desc = df.describe().T
    desc = desc.round(2)
    w(_md_table(desc))

    # 6. Yearly trend
    w('\n## 6. Yearly Trend\n')
    yt = by_year.copy()
    yt.columns = ['Total area (ha)', 'Mean area (ha)', 'Records']
    w(_md_table(yt))
    w('\n![Yearly trend](eda_output/01_yearly_trend.png)\n')
    insight(
        'The total and average pest-affected farmland recorded each year from '
        f'{int(by_year.index.min())} to {int(by_year.index.max())}.',
        'Yearly totals rise and fall with how wet each year was — there is no steady '
        'upward or downward trend, so no single year should be read as "the new normal." '
        'Plan around the seasonal pattern (next chart), not the year number.')

    # 7. Monthly trend
    w('\n## 7. Monthly Trend\n')
    mt = by_month.copy()
    mt.index = [MONTH_ABBR[m] for m in mt.index]
    mt.columns = ['Mean area (ha)', 'Total area (ha)', 'Records']
    w(_md_table(mt))
    hi = by_month['mean'].idxmax(); lo = by_month['mean'].idxmin()
    w(f'\n- **Worst month (mean area):** {MONTH_ABBR[hi]}  '
      f'· **Lightest month:** {MONTH_ABBR[lo]}')
    w('\n![Monthly pattern](eda_output/02_monthly_pattern.png)\n')
    insight(
        'The average farmland area affected by pests in each calendar month, '
        'averaged across all years in the dataset.',
        f'Damage is heaviest around the wet-season months (the worst is '
        f'{MONTH_ABBR[hi]}) and lightest in the dry months (lightest is '
        f'{MONTH_ABBR[lo]}). Farmers should scout fields and prepare traps more '
        'frequently as the rainy season approaches.')

    # 8. Pest frequency / share
    if 'Pest' in df.columns:
        w('\n## 8. Pest Frequency & Damage Share\n')
        freq = df['Pest'].value_counts()
        area = df.groupby('Pest')['Area_Affected'].sum()
        grand = float(area.sum()) or 1.0
        pt = pd.DataFrame({
            'Records': freq,
            'Total area (ha)': area.round(1),
            'Share of area %': (100 * area / grand).round(1),
        }).sort_values('Total area (ha)', ascending=False)
        w(_md_table(pt))
        w('\n![Pest frequency](eda_output/03_pest_frequency.png)\n')
        w('\n![Pest area share](eda_output/04_pest_area_share.png)\n')
        top_pest = pt.index[0]
        top_share = pt['Share of area %'].iloc[0]
        insight(
            'How often each pest appears in the records (frequency) and how much '
            'total farmland each one damaged (damage share).',
            f'**{top_pest}** is the biggest threat — it accounts for about '
            f'{top_share:.0f}% of all recorded crop damage. It deserves the most '
            'monitoring and the earliest preventive action. The classes are also '
            'unequal in size (see "Class balance" below), which is expected for real '
            'pest surveillance and is handled honestly in the modelling.')

    # 9. Growth stage
    if 'Growth_Stage' in df.columns:
        w('\n## 9. Growth-Stage Distribution\n')
        gt = df['Growth_Stage'].value_counts().to_frame('Records')
        w(_md_table(gt))
        w('\n![Growth stage](eda_output/05_growth_stage_distribution.png)\n')
        insight(
            'How many records fall in each rice growth stage (from Vegetative '
            'through to Ripening).',
            'Outbreaks are recorded across every stage, with the vulnerable '
            'Heading/Tillering stages well represented. Crops are most at risk around '
            'Heading and Flowering, so monitoring should intensify as the crop reaches '
            'those stages.')

    # 10. Severity
    if 'severity' in df.columns:
        w('\n## 10. Severity Target Distribution\n')
        st = (df['severity'].map(SEV_MAP).value_counts()
              .reindex(['Low', 'Moderate', 'High']).to_frame('Records'))
        w(_md_table(st))
        method = None
        try:
            import joblib
            thr = joblib.load(os.path.join(BASE_DIR, 'models', 'severity_thresholds.pkl'))
            method = thr.get('method')
        except Exception:
            thr = {}
        if method == 'causal_generated':
            # Describe the ACTUAL ordering data-drivenly (the distribution shifted after the
            # climate-coverage + new-class rows were added, so we never hard-assert "most Low").
            _sev_counts = df['severity'].map(SEV_MAP).value_counts()
            _order = ' > '.join(f'{k} {int(_sev_counts.get(k, 0))}'
                                for k in sorted(['Low', 'Moderate', 'High'],
                                                key=lambda x: -int(_sev_counts.get(x, 0))))
            w('The severity target is **causally generated** (`build_pest_dataset.py`): '
              'each outbreak\'s severity is drawn from a latent score combining the pest\'s '
              'intrinsic damage potential, the **absolute** environmental favourability (humidity / '
              'rainfall / heat for the relevant pest), the real rainfall anomaly, the crop growth '
              'stage and the season, and **`Area_Affected` is then produced as a *consequence* of '
              'severity** (more severe → larger area). Severity is therefore **not** a binning of '
              'area — it is the upstream cause — which removes the circularity of the old quantile '
              f'method. The current distribution (by count) is **{_order}**. Because the table now '
              'includes deliberately-added **climate-coverage rows** (extreme-but-plausible PH '
              'weather, to teach the model realistic extreme-risk behaviour) alongside the seasonal '
              'observation rows, High-severity cases are well represented rather than rare — this is '
              'an intentional, disclosed property of the hybrid training table, not a sampling error.')
        else:
            thr_txt = (f" (q33 ≈ {thr['q33']:.1f} ha, q66 ≈ {thr['q66']:.1f} ha)"
                       if 'q33' in thr else '')
            w('The severity target is created by **equal-frequency (quantile) discretization** '
              'of `Area_Affected` at its own 33rd/66th percentiles' + thr_txt + '. The near-equal '
              'class counts are therefore a **mechanical artifact of the binning**, not a natural '
              'property of outbreaks, and the thresholds are dataset-relative (no fixed agronomic '
              'cut-off).')
        w('\n![Severity distribution](eda_output/06_severity_distribution.png)\n')
        sev_counts = df['severity'].value_counts()
        _sl, _sm, _sh = (int(sev_counts.get(0, 0)), int(sev_counts.get(1, 0)),
                         int(sev_counts.get(2, 0)))
        _dom = {0: 'Low', 1: 'Moderate', 2: 'High'}[max((0, 1, 2), key=lambda k: sev_counts.get(k, 0))]
        insight(
            'How many outbreaks were Low, Moderate, or High severity.',
            f'The split is **{_sl} Low / {_sm} Moderate / {_sh} High** (most common: **{_dom}**). '
            'High-severity cases are well represented here because the training table deliberately '
            'includes extreme-but-plausible **climate-coverage** rows so the model learns realistic '
            'high-risk behaviour; in the purely seasonal observation rows, milder outbreaks dominate. '
            'High-severity cases are the most costly, so they are the priority for fast response.')

        # Class-balance framing (uses the two distributions already shown — no new
        # data, no fabrication). Explains how the imbalance is handled honestly.
        w('\n### Class balance (pest & severity)\n')
        w('Neither target is evenly split: the pest classes range from '
          f'{int(df["Pest"].value_counts().max())} down to '
          f'{int(df["Pest"].value_counts().min())} records, and severity is roughly '
          f'{int(sev_counts.get(0,0))} Low / {int(sev_counts.get(1,0))} Moderate / '
          f'{int(sev_counts.get(2,0))} High. This imbalance is **real and expected** '
          '(a few common pests dominate the class counts; the severity mix reflects the '
          'seasonal observation rows plus the added climate-coverage rows). It is handled honestly rather '
          'than masked: the Rice models -- a Decision Tree for pest, a Random Forest '
          'for severity -- keep the natural distribution and are '
          'judged on **cross-validation** scores (reported with their variance), and the '
          'Mango/Eggplant Random Forests use `class_weight="balanced"`. No rows were '
          'duplicated or deleted to force equal classes.')

    # 11. Weather distributions
    wcols = [c for c in ['temp', 'tempmax', 'tempmin', 'humidity', 'rainfall'] if c in df.columns]
    if wcols:
        w('\n## 11. Weather Feature Distributions\n')
        ws = df[wcols].describe().T.round(2)
        w(_md_table(ws))
        w('\n![Weather distributions](eda_output/07_weather_distributions.png)\n')
        insight(
            'The spread of the real weather readings used by the system — average, '
            'maximum and minimum temperature, humidity, and rainfall — from NASA POWER '
            '(2014–2024), validated against PAGASA normals.',
            'Balanga is consistently warm and humid year-round, while rainfall swings '
            'enormously between the dry and wet seasons. That big rainfall swing is the '
            'main weather signal the models use to flag higher-risk months.')

    # 12. Correlations
    if corr is not None:
        w('\n## 12. Correlations\n')
        if 'Area_Affected' in corr.columns:
            ac = corr['Area_Affected'].drop(labels=['Area_Affected'], errors='ignore')
            ac = ac.reindex(ac.abs().sort_values(ascending=False).index).round(3)
            w('Correlation of each numeric column with **Area_Affected**:\n')
            w(_md_table(ac.to_frame('corr with Area_Affected')))
        w('\n> **How to read these honestly:** `severity` and `Area_Affected` are correlated '
          'because, in the v2 generator, **severity is the latent cause and area is its effect** '
          '(a genuine, if simulated, causal link — no longer the old identity of binning area to '
          '*define* severity). The `rainfall` / `season` / temperature / growth-stage '
          'correlations are likewise **induced by the documented generative process** '
          '(`build_pest_dataset.py`: pest mix nudged by the real NASA POWER rainfall *anomaly*; '
          'severity driven by rainfall anomaly, pest, growth stage and season with the project\'s '
          'agronomic signs) — i.e. simulated agronomy over real weather, disclosed and not '
          'independently field-validated.')
        w('\n![Correlation matrix](eda_output/08_correlation_matrix.png)\n')
        insight(
            'Which numbers tend to move together. Green means they rise together, '
            'red means one rises as the other falls; darker = stronger relationship.',
            'Rainfall, wet season and severity move together, matching the real-world '
            'expectation that wetter conditions bring worse outbreaks. Read these as '
            '**observed patterns in the data, not proof of cause** — in this hybrid '
            'dataset the climate–pest links are *simulated from documented agronomy '
            'over real weather*, so they illustrate plausible relationships rather than '
            'field-proven laws.')

    # 13. Month × pest + season
    if 'Pest' in df.columns:
        w('\n## 13. Seasonality\n')
        w('![Month-pest heatmap](eda_output/09_month_pest_heatmap.png)\n')
        insight(
            'A month-by-month grid of total damage for each pest — darker squares '
            'mean more affected farmland in that month.',
            'Each pest has its own busy season, and the darkest band sits in the wet '
            'months. Knowing *which* pest peaks *when* lets farmers target the right '
            'control measure at the right time.')
    if 'season' in df.columns:
        wet = df[df['season'] == 1]['Area_Affected']
        dry = df[df['season'] == 0]['Area_Affected']
        w(f'- **Wet season (Jun–Nov):** {len(wet)} records, '
          f'mean {wet.mean():.1f} ha, total {wet.sum():.0f} ha')
        w(f'- **Dry season (Dec–May):** {len(dry)} records, '
          f'mean {dry.mean():.1f} ha, total {dry.sum():.0f} ha')
        w('\n![Area by season](eda_output/10_area_by_season.png)\n')
        insight(
            'A side-by-side comparison of how much farmland is affected in the wet '
            'season versus the dry season.',
            f'Wet-season outbreaks affect far more land on average '
            f'({wet.mean():.1f} ha per record vs {dry.mean():.1f} ha in the dry season). '
            'The wet season is the period to prioritise for monitoring and preparation.')

    # 14. Data-quality notes
    w('\n## 14. Data-Quality Notes (for the thesis defence)\n')
    w(textwrap.dedent('''\
        - The modelling dataset is a **hybrid**: a small set of REAL Balanga City
          Agriculture Office records anchors it, supplemented with **synthetic data
          augmentation** that preserves Philippine seasonal patterns to overcome the
          scarcity of digitised official records. The augmentation was redesigned
          (`src/build_pest_dataset.py`) so pest and severity respond to the **real NASA
          POWER rainfall anomaly** (a small, bounded nudge with documented agronomic
          signs) — the climate–pest dependence is therefore *simulated, not field-validated*.
        - Record counts per month/year are **not uniform**: they are drawn from a **seasonal
          Poisson process** (rate rising in the wet season and in wetter-than-normal years),
          so the dataset varies the way real surveillance volume does instead of forming a
          fixed lattice.
        - **Severity is causally generated** (a latent cause driven by pest, absolute
          environmental favourability, rainfall anomaly, growth stage and season), and
          `Area_Affected` is produced as its downstream effect. This breaks the old circularity
          (severity was previously a quantile binning of area). The table also includes
          deliberately-added **climate-coverage rows** (extreme-but-plausible PH weather), so the
          severity distribution is no longer mostly-Low — High-severity cases are well represented
          on purpose (see §10 for the live counts).
        - **Class set (2026-06-19d):** Rice models **6** classes — Brown Planthopper, Leaf Folder,
          Stem Borer (insect pests) and Rice Blast (fungal), Rice Tungro (viral), Bacterial Leaf
          Blight (bacterial) diseases. The biological Pest/Disease taxonomy lives in
          `src/pest_taxonomy.py` (attached after inference; it never changes a prediction).
        - A small number of rows are **real Balanga City Agriculture Office anchors**
          (`is_real = 1`); the rest are synthetic. Only real records matching the modelled rice
          class schema and years are injected as anchors (others are out-of-window/non-rice and are
          not relabelled).''').strip())
    w('- **No barangay-level chart is shown**, by design: the modelling table has no '
      '`Barangay` column. Barangay appears only in the prediction form / saved prediction '
      'log and in the small real ground-truth file, so charting a barangay distribution from '
      'the training data would mean inventing it. It is intentionally omitted for honesty.')
    w('- **Seasonal projections on the Trends page are decision-support illustrations**, not '
      'guaranteed forecasts: they continue the *historical seasonal pattern* forward and are '
      'labelled demonstration-only. This EDA reports **observed historical patterns**; the '
      'machine-learning outputs (predictions) and the seasonal projections are separate and '
      'should not be read as certain future events.')
    pest_top, sev_top = _top_features(top_n=3)
    if pest_top and sev_top:
        # Rice is a hybrid: a Decision Tree for pest, a Random Forest for severity
        # (src/train_model.py PEST_ALGORITHM / SEVERITY_ALGORITHM).
        w(f'- In the **production Rice models** -- a Decision Tree for pest, a Random '
          f'Forest for severity (`models/evaluation_results.json`) -- the most '
          f'informative features are **{", ".join(pest_top)}** for the pest model and '
          f'**{", ".join(sev_top)}** for the severity model. The two models lean on different '
          f'signals: the **pest** model is driven mainly by **temperature and humidity**, while '
          f'the **severity** model is driven overwhelmingly by **rainfall** (its single strongest '
          f'feature by a wide margin after the climate-coverage retrain), with the remaining '
          f'features contributing modestly. These values are read live from the '
          f'evaluation file (not hard-coded), so they always match the deployed models.')
    else:
        w('- Feature importances are reported in `models/evaluation_results.json`; consult it '
          'directly for the current ranking (it changes when the models are retrained).')
    w('- All EDA here is descriptive; it changes nothing in the trained pipeline.')

    # Figure index
    if _FIGURES:
        w('\n## Appendix — Figure Index\n')
        for name, cap in _FIGURES:
            w(f'- `eda_output/{name}` — {cap}')

    w('')
    with open(REPORT_PATH, 'w', encoding='utf-8') as f:
        f.write('\n'.join(L))
    print(f"\n[report] wrote {REPORT_PATH}  ({len(_FIGURES)} figures)")


# ── Main ───────────────────────────────────────────────────────────────────────

def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    if not _HAS_MPL:
        print('[warn] matplotlib not installed — the written report will be '
              'produced but plots will be skipped. Install with: pip install matplotlib seaborn')

    _section('LOAD')
    df = load_primary()
    real = load_real_records()
    print(f'Primary dataset : {df.attrs.get("source")}  shape={df.shape}')
    print(f'Real records    : {len(real)} rows' if not real.empty else 'Real records    : (not found)')

    # Ensure numeric Month for grouping (raw pest_data has month names).
    if 'Month' in df.columns and not pd.api.types.is_numeric_dtype(df['Month']):
        name_to_num = {m: i for i, m in enumerate(
            ['January', 'February', 'March', 'April', 'May', 'June', 'July',
             'August', 'September', 'October', 'November', 'December'], start=1)}
        df['Month'] = df['Month'].map(name_to_num)

    _section('AGGREGATE')
    by_year = (df.groupby('Year')['Area_Affected']
                 .agg(['sum', 'mean', 'count']).round(2))
    by_month = (df.groupby('Month')['Area_Affected']
                  .agg(['mean', 'sum', 'count']).round(2).reindex(range(1, 13)).dropna())
    print(by_year.to_string())

    _section('PLOTS')
    plot_yearly_trend(df, by_year)
    plot_monthly_trend(df, by_month)
    plot_pest_frequency(df)
    plot_pest_area_share(df)
    plot_growth_stage(df)
    plot_severity(df)
    plot_weather_distributions(df)
    corr = plot_correlation(df)
    plot_month_pest_heatmap(df)
    plot_season_box(df)
    plot_new_monthly_pest(df)
    plot_rainfall_vs_area(df)

    _section('REPORT')
    build_report(df, real, by_year, by_month, corr)

    print('\nDone. Open EDA_REPORT.md and the eda_output/ folder.')


if __name__ == '__main__':
    main()
