"""Statistical observation-frequency forecasting engine (pure statistics).

WHAT THIS MODULE FORECASTS
--------------------------
Monthly OBSERVATION FREQUENCY: the number of records per month in the project
dataset. It is NOT a forecast of confirmed outbreaks, affected hectares, or
actual field cases. Every artifact, export and UI string produced downstream
must preserve that distinction.

WHAT THIS MODULE IS NOT
-----------------------
It is completely separate from the pest and severity CLASSIFICATION models
(src/predict.py, src/predict_crops.py, models/*.pkl). It never loads, trains,
or consults a classifier, and a forecast run never touches models/*.pkl.

DESIGN CONSTRAINTS
------------------
* Pure statistics. No Flask, no sqlite3, no request context, no global mutable
  state beyond the candidate registry. Everything takes data in and returns
  plain dicts / pandas objects, so the whole engine is unit-testable without a
  web server and re-runnable from a subprocess.
* Deterministic. The same monthly series must always produce the same champion
  recommendation — asserted directly by the test suite. All float comparisons
  in the ranking path operate on pre-rounded values.
* Honest about failure. A candidate that blows up is recorded as a failed fold
  with its error text; it never aborts the comparison and never silently
  disappears from the results table.

VALIDATION SEMANTICS
--------------------
Rolling-origin backtesting validates a method against held-out HISTORICAL
periods of the project dataset. That is not field validation of future
outbreaks, and nothing in this module may be presented as such.
"""
import hashlib
import math
import os
import time
import warnings
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

# ── Identity ──────────────────────────────────────────────────────────────────

ENGINE_VERSION = '1.1.0'

#: Managed forecast tracks. Crop-level only — one track per crop, covering all
#: recorded pests and diseases for that crop. Pest-specific projections stay
#: exploratory and on-demand (see src/analytics.build_forecast_modules).
FORECAST_TRACKS = {
    'forecast_rice':     'Rice',
    'forecast_mango':    'Mango',
    'forecast_eggplant': 'Eggplant',
}

#: Track -> managed dataset key in app/datasets.py DATASETS.
TRACK_DATASET = {
    'forecast_rice':     'rice',
    'forecast_mango':    'mango',
    'forecast_eggplant': 'eggplant',
}

CROP_TRACK = {crop: track for track, crop in FORECAST_TRACKS.items()}

#: Result of comparing the dataset fingerprint recorded on a forecast version
#: against the managed dataset as it stands right now.
#:
#:   'current'    both fingerprints are known and identical
#:   'changed'    both are known and differ
#:   'unverified' at least one side is unknown, so NO comparison was possible
#:
#: 'unverified' exists because a missing or unreadable dataset makes
#: ``app.datasets.fingerprint()`` return None. Folding that None into "matches"
#: would let a vanished dataset relabel an archived forecast as Current/Active —
#: missing data must never increase the confidence the system reports. The
#: vocabulary deliberately mirrors ``app.model_restore.version_dataset_state``,
#: which already solved this for the classifier version history.
DATASET_MATCH_CURRENT    = 'current'
DATASET_MATCH_CHANGED    = 'changed'
DATASET_MATCH_UNVERIFIED = 'unverified'

DATASET_MATCH_LABEL = {
    DATASET_MATCH_CURRENT:    'Current',
    DATASET_MATCH_CHANGED:    'Stale',
    DATASET_MATCH_UNVERIFIED: 'Unverified',
}

#: Lifecycle state an ACTIVE forecast version reports for each match state.
#: Shared here so app/forecast_active.py (public read path, which must not
#: import the job machinery in app/forecast_ops.py) and app/forecast_ops.py
#: cannot drift. Only DATASET_MATCH_CURRENT may ever yield 'Active'.
DATASET_MATCH_STATE = {
    DATASET_MATCH_CURRENT:    'Active',
    DATASET_MATCH_CHANGED:    'Needs Revalidation',
    DATASET_MATCH_UNVERIFIED: 'Dataset Unverified',
}


def dataset_match_state(current_fp, stored_fp):
    """Tri-state comparison of two dataset fingerprints. Never raises.

    Pure: takes the two fingerprints already in hand and returns one of the
    DATASET_MATCH_* constants. Every forecast call site routes through this so
    the public read path, the admin lifecycle state and the review sections
    cannot drift apart in how they treat an unknown fingerprint.
    """
    if not current_fp or not stored_fp:
        return DATASET_MATCH_UNVERIFIED
    return (DATASET_MATCH_CURRENT if current_fp == stored_fp
            else DATASET_MATCH_CHANGED)

#: Data-composition views. 'real' exists so the UI can honestly refuse to
#: forecast from field-confirmed anchors alone rather than pretending.
COMPOSITIONS = ('all', 'generated', 'real')

COMPOSITION_LABEL = {
    'all':       'All project observations',
    'generated': 'Generated observations only',
    'real':      'Real official anchors only',
}

#: Approved forecast horizons, in months.
HORIZONS = (12, 24, 36, 60)
DEFAULT_HORIZON = 12
MAX_HORIZON = 60

MONTH_ABBR = {1: 'Jan', 2: 'Feb', 3: 'Mar', 4: 'Apr', 5: 'May', 6: 'Jun',
              7: 'Jul', 8: 'Aug', 9: 'Sep', 10: 'Oct', 11: 'Nov', 12: 'Dec'}
MONTH_FULL = {1: 'January', 2: 'February', 3: 'March', 4: 'April', 5: 'May',
              6: 'June', 7: 'July', 8: 'August', 9: 'September', 10: 'October',
              11: 'November', 12: 'December'}

SEASONAL_PERIOD = 12

TARGET_LABEL = 'Projected Monthly Observation Frequency'
TARGET_DISCLAIMER = (
    'This statistical projection estimates records per month in the project '
    'dataset. It is not a forecast of confirmed outbreaks, affected hectares, '
    'or actual field cases.'
)
BACKTEST_DISCLAIMER = (
    'The forecasting module projects monthly observation frequency in the '
    'project dataset. Candidate methods are evaluated through rolling '
    'historical backtesting, and an administrator approves the active forecast '
    'version. This validates the method against held-out historical dataset '
    'periods, but it does not constitute field validation of future outbreaks.'
)
ZERO_MONTH_NOTE = (
    'A zero-filled month means no record was present in the dataset. It does '
    'not prove that no pest activity occurred.'
)


# ── Fingerprints ──────────────────────────────────────────────────────────────

def file_fingerprint(path):
    """SHA-256 of a file's bytes, truncated to 16 hex chars.

    MUST stay byte-identical to app.datasets.fingerprint() — the two values are
    compared directly to decide whether an active forecast still matches the
    dataset on disk. Reimplemented here (rather than imported) only so this
    module stays free of any Flask-side import.
    """
    if not path or not os.path.exists(path):
        return None
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()[:16]


def series_fingerprint(s):
    """SHA-256 (16 hex chars) of the monthly series itself.

    Distinct from the dataset fingerprint: two different dataset files can
    aggregate to the same monthly series (e.g. a column was corrected but no
    row moved month), and this is what actually determines the forecast.
    """
    if s is None or len(s) == 0:
        return None
    payload = '|'.join(f'{d.strftime("%Y-%m")}:{float(v):.6f}'
                       for d, v in zip(s.index, s.values))
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()[:16]


# ── Monthly series construction ───────────────────────────────────────────────

def build_series_from_records(records, composition='all'):
    """Contiguous monthly observation-frequency series from crop_records rows.

    The index runs unbroken from the first to the last observed month. Months
    carrying no record are filled with a TRUE zero — 0 is the honest observed
    count for an empty month, not a fabricated value. See ZERO_MONTH_NOTE for
    what that does and does not prove.
    """
    if composition not in COMPOSITIONS:
        raise ValueError(f'Unknown composition: {composition!r}')
    if composition == 'real':
        records = [r for r in records if int(r.get('is_real') or 0) == 1]
    elif composition == 'generated':
        records = [r for r in records if int(r.get('is_real') or 0) == 0]

    if not records:
        return pd.Series(dtype=float)

    df = pd.DataFrame(records)
    g = (df.groupby(['year', 'month']).size()
           .reset_index(name='cnt').sort_values(['year', 'month']))
    idx = pd.to_datetime(
        g['year'].astype(int).astype(str) + '-' +
        g['month'].astype(int).astype(str).str.zfill(2) + '-01')
    s = pd.Series(g['cnt'].values, index=idx).sort_index()
    full = pd.date_range(s.index.min(), s.index.max(), freq='MS')
    s = s.reindex(full, fill_value=0).astype(float)
    s.index.freq = 'MS'
    return s


def build_series(crop, composition='all', records=None):
    """Monthly observation-frequency series for a crop.

    Reuses src.analytics.build_crop_records() — the SAME cached descriptive
    rows the Trends & Forecast page already renders — so the forecast can never
    drift from what the historical charts show. No duplicate forecast CSV is
    introduced anywhere in this module.
    """
    if records is None:
        from src import analytics
        records = [r for r in analytics.build_crop_records() if r['crop'] == crop]
    return build_series_from_records(records, composition=composition)


def series_facts(s):
    """Shape facts about a monthly series, for readiness and disclosure."""
    if s is None or len(s) == 0:
        return {'n_months': 0, 'n_active_months': 0, 'n_zero_months': 0,
                'zero_pct': 0.0, 'start': None, 'end': None,
                'start_label': '—', 'end_label': '—', 'coverage_label': '—',
                'total_records': 0, 'mean_per_month': 0.0, 'max_per_month': 0.0,
                'years': [], 'duplicate_index': False, 'negative_counts': 0}
    active = int((s > 0).sum())
    return {
        'n_months':        int(len(s)),
        'n_active_months': active,
        'n_zero_months':   int(len(s) - active),
        'zero_pct':        round(100.0 * (len(s) - active) / len(s), 1),
        'start':           s.index[0].strftime('%Y-%m'),
        'end':             s.index[-1].strftime('%Y-%m'),
        'start_label':     f'{MONTH_FULL[s.index[0].month]} {s.index[0].year}',
        'end_label':       f'{MONTH_FULL[s.index[-1].month]} {s.index[-1].year}',
        'coverage_label':  (f'{MONTH_FULL[s.index[0].month]} {s.index[0].year}'
                            f'–{MONTH_FULL[s.index[-1].month]} {s.index[-1].year}'),
        'total_records':   int(s.sum()),
        'mean_per_month':  round(float(s.mean()), 2),
        'max_per_month':   round(float(s.max()), 2),
        'years':           sorted({int(d.year) for d in s.index}),
        'duplicate_index': bool(s.index.duplicated().any()),
        'negative_counts': int((s < 0).sum()),
    }


# ── Forecast readiness ────────────────────────────────────────────────────────

MIN_MONTHS = 24          # >= 2 seasonal cycles (mirrors analytics.FORECAST_MIN_MONTHS)
MIN_ACTIVE_MONTHS = 12   # mirrors analytics.FORECAST_MIN_ACTIVE

READY = 'Ready for Backtesting'
READY_WARN = 'Ready with Warnings'
INSUFFICIENT = 'Insufficient History'
FAILED = 'Validation Failed'

# Warning thresholds, named so the admin page can display them verbatim.
WARN_ZERO_PCT = 40.0        # zero-filled months share
WARN_MIN_REAL = 10          # real field-confirmed anchors
WARN_GENERATED_PCT = 90.0   # share of generated labels
WARN_SHORT_COVERAGE = 36    # months
WARN_CONCENTRATION_PCT = 60.0  # share of records in the top 3 calendar months


def _check(key, label, ok, detail, blocking=True):
    return {'key': key, 'label': label, 'ok': bool(ok), 'detail': detail,
            'blocking': bool(blocking)}


def assess_readiness(crop, s, facts, provenance, dataset_path=None,
                     dataset_fingerprint=None, composition='all',
                     scope=None, active_fingerprint=None, backtest_cfg=None):
    """Forecast Readiness engine.

    Runs the hard checks that decide whether a monthly series may enter
    backtesting at all, then the soft checks that qualify how much the result
    should be trusted. Returns one of four states plus the full reasoning, so
    the page can always show WHY a state was assigned rather than just the
    badge.

    `backtest_cfg` is the backtest configuration the run will use (None for
    the defaults). Readiness passes only if design_backtest can build a design
    from it that is able to produce a champion, so "ready" never means "ready
    to run a backtest that cannot succeed".
    """
    scope = scope or f'All recorded {crop} pests and diseases'
    prov = provenance or {}
    n_real = int(prov.get('n_real') or 0)
    n_synth = int(prov.get('n_synth') or 0)
    n_total = int(prov.get('n_total') or 0)

    checks = []

    # 1. dataset file readable
    readable = bool(dataset_path) and os.path.exists(dataset_path)
    checks.append(_check(
        'dataset_readable', 'Dataset file is readable', readable,
        os.path.basename(dataset_path) if readable
        else f'Dataset file not found: {dataset_path or "(not supplied)"}'))

    # 2. required crop/date fields available (proved by a non-empty series)
    has_fields = bool(facts['n_months'] > 0)
    checks.append(_check(
        'required_fields', 'Required crop and date fields are available', has_fields,
        'Year and Month resolved for every retained record' if has_fields
        else 'No record carried a usable Year/Month pair'))

    # 3. year and month values valid
    years_ok = bool(facts['years']) and all(1900 <= y <= 2200 for y in facts['years'])
    checks.append(_check(
        'valid_dates', 'Year and month values are valid', years_ok,
        f'Years {facts["years"][0]}–{facts["years"][-1]}' if facts['years']
        else 'No valid year values'))

    # 4. monthly index generated successfully
    idx_ok = bool(facts['n_months'] > 0 and s is not None
                  and getattr(s.index, 'freq', None) is not None)
    checks.append(_check(
        'monthly_index', 'Complete monthly index was generated', idx_ok,
        f'{facts["n_months"]} contiguous month-start periods (freq=MS)' if idx_ok
        else 'Could not build a contiguous month-start index'))

    # 5. at least 24 total monthly periods
    enough_months = facts['n_months'] >= MIN_MONTHS
    checks.append(_check(
        'min_months', f'At least {MIN_MONTHS} monthly periods exist', enough_months,
        f'{facts["n_months"]} monthly periods '
        f'(need >= {MIN_MONTHS} for two seasonal cycles)'))

    # 6. at least 12 active months
    enough_active = facts['n_active_months'] >= MIN_ACTIVE_MONTHS
    checks.append(_check(
        'min_active', f'At least {MIN_ACTIVE_MONTHS} active months exist', enough_active,
        f'{facts["n_active_months"]} months carry at least one record '
        f'(need >= {MIN_ACTIVE_MONTHS})'))

    # 6b. enough history for a backtest that can select a champion. Checked
    # against the same design the run will build, so the two cannot disagree.
    design = design_backtest(facts['n_months'], backtest_cfg)
    feasible = bool(design.get('feasible'))
    needed = min_months_for_backtest(backtest_cfg)
    if feasible:
        feasible_detail = (f'{design["n_folds"]} backtest fold(s) possible '
                           f'(need >= {design["min_folds"]})')
    elif design.get('errors'):
        feasible_detail = design['reason']
    else:
        feasible_detail = (f'{facts["n_months"]} monthly periods; a backtest '
                           f'needs >= {needed} for the required '
                           f'{design["min_folds"]} folds')
    checks.append(_check(
        'backtest_feasible',
        'Enough history for a backtest that can select a method',
        feasible, feasible_detail))

    # 7. no duplicate monthly index rows after aggregation
    no_dupes = not facts['duplicate_index']
    checks.append(_check(
        'no_duplicates', 'No duplicate monthly index rows after aggregation', no_dupes,
        'Each month appears exactly once' if no_dupes
        else 'Duplicate month entries detected after grouping'))

    # 8. no negative monthly observation counts
    no_negative = facts['negative_counts'] == 0
    checks.append(_check(
        'no_negative', 'No negative monthly observation counts', no_negative,
        'All monthly counts are >= 0' if no_negative
        else f'{facts["negative_counts"]} month(s) carry a negative count'))

    # 9. dataset fingerprint calculated
    fp_ok = bool(dataset_fingerprint)
    checks.append(_check(
        'fingerprint', 'Dataset fingerprint was calculated', fp_ok,
        dataset_fingerprint or 'Fingerprint unavailable'))

    # 10. real/generated composition calculated
    comp_ok = n_total > 0
    checks.append(_check(
        'composition', 'Real / generated composition was calculated', comp_ok,
        f'{n_real} real field anchors, {n_synth} generated observations, '
        f'{n_total} total' if comp_ok else 'Composition could not be determined'))

    # 11. requested scope clearly identified
    checks.append(_check(
        'scope', 'Forecast scope is clearly identified', True,
        f'{scope} — composition: {COMPOSITION_LABEL[composition]}'))

    # 12. dataset match against the active forecast version (informational)
    if active_fingerprint is None:
        match_detail = 'No active forecast version to compare against yet'
    elif dataset_fingerprint and active_fingerprint == dataset_fingerprint:
        match_detail = 'Dataset matches the active forecast version'
    else:
        match_detail = ('Dataset DIFFERS from the active forecast version — '
                        'revalidation required')
    checks.append(_check(
        'dataset_match', 'Dataset state versus the active forecast version',
        True, match_detail, blocking=False))

    # ── Warnings ─────────────────────────────────────────────────────────────
    warnings_out = []

    def warn(key, text):
        warnings_out.append({'key': key, 'text': text})

    if facts['n_months'] and facts['zero_pct'] >= WARN_ZERO_PCT:
        warn('zero_months',
             f'{facts["zero_pct"]}% of months are zero-filled '
             f'({facts["n_zero_months"]} of {facts["n_months"]}). ' + ZERO_MONTH_NOTE)
    if n_real < WARN_MIN_REAL:
        warn('few_real',
             f'Only {n_real} real field-confirmed record(s) exist for {crop}. '
             f'The projection is dominated by generated observations.')
    if n_total and (100.0 * n_synth / n_total) >= WARN_GENERATED_PCT:
        warn('mostly_generated',
             f'{round(100.0 * n_synth / n_total, 1)}% of the records are generated '
             f'observations, not field-confirmed reports.')
    if 0 < facts['n_months'] < WARN_SHORT_COVERAGE:
        warn('short_coverage',
             f'Historical coverage is only {facts["n_months"]} months. Seasonal '
             f'estimates from fewer than {WARN_SHORT_COVERAGE} months are fragile.')
    if s is not None and len(s) > 0 and float(s.sum()) > 0:
        by_month = s.groupby(s.index.month).sum()
        top3 = float(by_month.nlargest(3).sum())
        share = 100.0 * top3 / float(s.sum())
        if share >= WARN_CONCENTRATION_PCT:
            names = ', '.join(MONTH_ABBR[int(m)] for m in by_month.nlargest(3).index)
            warn('concentration',
                 f'{round(share, 1)}% of all records fall in just three calendar '
                 f'months ({names}). The series is highly seasonally concentrated.')
    if composition == 'real':
        warn('real_only',
             'Real-anchors-only composition selected. Field-confirmed records are '
             'far too few for a statistically meaningful projection.')

    # ── State ────────────────────────────────────────────────────────────────
    # An invalid backtest configuration is a structural failure; a valid one
    # that the series is too short for is a history shortfall.
    history_keys = ('min_months', 'min_active') + (
        () if design.get('errors') else ('backtest_feasible',))
    hard = [c for c in checks if c['blocking']]
    structural_failed = [c for c in hard
                         if not c['ok'] and c['key'] not in history_keys]
    history_failed = [c for c in hard
                      if not c['ok'] and c['key'] in history_keys]

    if structural_failed:
        status = FAILED
        reason = ('Blocking validation failure: '
                  + '; '.join(c['label'] for c in structural_failed))
    elif history_failed:
        status = INSUFFICIENT
        reason = ('Not enough history for a statistically meaningful projection: '
                  + '; '.join(c['detail'] for c in history_failed)
                  + '. No synthetic observations were generated to fill the gap.')
    elif warnings_out:
        status = READY_WARN
        reason = (f'All {len(hard)} blocking checks passed, with '
                  f'{len(warnings_out)} data-quality warning(s) that qualify how '
                  f'much the projection should be trusted.')
    else:
        status = READY
        reason = f'All {len(hard)} blocking checks passed with no warnings.'

    return {
        'crop':             crop,
        'track':            CROP_TRACK.get(crop),
        'scope':            scope,
        'composition':      composition,
        'composition_label': COMPOSITION_LABEL[composition],
        'status':           status,
        'reason':           reason,
        'can_backtest':     status in (READY, READY_WARN),
        'checks':           checks,
        'checks_passed':    sum(1 for c in hard if c['ok']),
        'checks_total':     len(hard),
        'warnings':         warnings_out,
        'facts':            facts,
        'provenance':       {'n_real': n_real, 'n_synth': n_synth, 'n_total': n_total},
        'dataset_file':     os.path.basename(dataset_path) if dataset_path else None,
        'dataset_fingerprint': dataset_fingerprint,
        'series_fingerprint':  series_fingerprint(s),
        'field_validation':  'Not yet validated',
        'zero_month_note':   ZERO_MONTH_NOTE,
        'target_label':      TARGET_LABEL,
        'disclaimer':        TARGET_DISCLAIMER,
        'engine_version':    ENGINE_VERSION,
    }


# ── Candidate registry ────────────────────────────────────────────────────────

@dataclass
class FitResult:
    """Outcome of fitting one candidate to one training window."""
    model: object = None
    fit_seconds: float = 0.0
    converged: bool = True
    warnings: list = field(default_factory=list)
    meta: dict = field(default_factory=dict)


@dataclass
class ForecastResult:
    """A candidate's forecast. `point` is RAW — never clipped here.

    The non-negative display rule is applied downstream, at packaging time, so
    the raw statistical estimate survives in the technical artifact while the
    UI never shows a negative record count.
    """
    index: pd.DatetimeIndex = None
    point: np.ndarray = None
    lo80: np.ndarray = None
    hi80: np.ndarray = None
    lo95: np.ndarray = None
    hi95: np.ndarray = None
    meta: dict = field(default_factory=dict)


class BaseCandidate:
    """Protocol every forecasting candidate implements.

    Adding a method later (Exponential Smoothing, Poisson, Negative Binomial)
    means writing one subclass and applying @register. No template, JavaScript,
    route or SQL change is required: the admin page renders the configuration
    section from list_candidates(), the comparison table from whatever keys the
    backtest produced, and the champion rule sorts a list.
    """
    key = ''                    # stable id — persisted in the DB, CSVs and filenames
    label = ''                  # display string
    family = ''                 # baseline | regression | statespace
    complexity = 1              # 1..5; the ONLY input to the simpler-model tie-break
    supports_intervals = False
    min_months = MIN_MONTHS
    description = ''
    is_baseline = False

    def fit(self, s):
        raise NotImplementedError

    def predict(self, fitted, horizon, index=None):
        raise NotImplementedError

    def diagnostics(self, fitted, s):
        return {}


CANDIDATES = {}


def register(cls):
    """Register a candidate class. Instantiated once; candidates are stateless."""
    CANDIDATES[cls.key] = cls()
    return cls


def list_candidates():
    """Registry metadata for the admin Candidate Model Configuration section."""
    return [{
        'key': c.key, 'label': c.label, 'family': c.family,
        'complexity': c.complexity, 'supports_intervals': c.supports_intervals,
        'min_months': c.min_months, 'description': c.description,
        'is_baseline': c.is_baseline,
    } for c in sorted(CANDIDATES.values(), key=lambda c: (c.complexity, c.key))]


def _future_index(s, horizon):
    """`horizon` month-starts beginning the month AFTER the last observation."""
    start = s.index[-1] + pd.offsets.MonthBegin(1)
    return pd.date_range(start=start, periods=horizon, freq='MS')


def _capture_warnings():
    """Context manager that records warnings even though src/analytics.py sets a
    process-wide warnings.filterwarnings('ignore') at import time.

    catch_warnings restores the previous filter list on exit, so the global
    'ignore' is unaffected everywhere else. Without this, convergence warnings
    would silently never be captured and the 'convergence warnings' metric would
    be a lie.
    """
    return warnings.catch_warnings(record=True)


@register
class SeasonalNaive(BaseCandidate):
    key = 'seasonal_naive'
    label = 'Seasonal Naive'
    family = 'baseline'
    complexity = 1
    supports_intervals = True
    min_months = SEASONAL_PERIOD + 1
    is_baseline = True
    description = (
        'Forecasts each month using the value recorded in the same month of the '
        'previous year. This is the required reference baseline: MASE compares '
        'every other method against it, and a method is only worth using if it '
        'beats this.')

    def fit(self, s):
        t0 = time.perf_counter()
        with _capture_warnings() as w:
            warnings.simplefilter('always')
            values = np.asarray(s.values, dtype=float)
            if len(values) <= SEASONAL_PERIOD:
                raise ValueError(
                    f'Seasonal Naive needs more than {SEASONAL_PERIOD} months '
                    f'(got {len(values)}).')
            # In-sample seasonal residuals drive the prediction intervals.
            resid = values[SEASONAL_PERIOD:] - values[:-SEASONAL_PERIOD]
            sigma = float(np.std(resid, ddof=1)) if len(resid) > 1 else 0.0
            msgs = [str(x.message) for x in w]
        return FitResult(
            model={'last_cycle': values[-SEASONAL_PERIOD:], 'sigma': sigma},
            fit_seconds=time.perf_counter() - t0, converged=True, warnings=msgs,
            meta={'residual_sigma': round(sigma, 4), 'n_train': len(values)})

    def predict(self, fitted, horizon, index=None):
        last = fitted.model['last_cycle']
        sigma = fitted.model['sigma']
        point = np.array([last[i % SEASONAL_PERIOD] for i in range(horizon)],
                         dtype=float)
        # Uncertainty grows with the number of seasonal cycles ahead: a random
        # walk on the seasonal lag, so the standard error scales with sqrt(k).
        k = np.array([math.floor(i / SEASONAL_PERIOD) + 1 for i in range(horizon)],
                     dtype=float)
        se = sigma * np.sqrt(k)
        return ForecastResult(
            index=index, point=point,
            lo80=point - 1.2816 * se, hi80=point + 1.2816 * se,
            lo95=point - 1.9600 * se, hi95=point + 1.9600 * se,
            meta={'residual_sigma': round(sigma, 4)})

    def diagnostics(self, fitted, s):
        values = np.asarray(s.values, dtype=float)
        resid = values[SEASONAL_PERIOD:] - values[:-SEASONAL_PERIOD]
        return _residual_diagnostics(resid, aic=None)


@register
class LinearTrend(BaseCandidate):
    key = 'linear_trend'
    label = 'Linear Trend with Monthly Seasonality'
    family = 'regression'
    complexity = 2
    supports_intervals = True
    min_months = MIN_MONTHS
    description = (
        'Ordinary least squares on a time trend plus eleven monthly seasonal '
        'indicators (January is the reference month). Preserves the model that '
        'already drove the Trend Direction chart, and adds proper t-based '
        'prediction intervals it previously lacked.')

    @staticmethod
    def _design(months, t):
        """[trend, 11 month dummies] — January dropped as the baseline level."""
        n = len(t)
        dummies = np.zeros((n, SEASONAL_PERIOD - 1))
        for i, mo in enumerate(months):
            if mo >= 2:
                dummies[i, mo - 2] = 1.0
        return np.column_stack([np.ones(n), t, dummies])

    def fit(self, s):
        t0 = time.perf_counter()
        with _capture_warnings() as w:
            warnings.simplefilter('always')
            y = np.asarray(s.values, dtype=float)
            n = len(y)
            if n < self.min_months:
                raise ValueError(f'Linear Trend needs >= {self.min_months} months '
                                 f'(got {n}).')
            t = np.arange(n, dtype=float)
            X = self._design([d.month for d in s.index], t)
            # lstsq rather than sklearn: identical OLS solution, but it degrades
            # gracefully to the minimum-norm solution if a month is unobserved
            # in a short training window (a rank-deficient design), which does
            # happen in the earliest backtest folds.
            beta, _, rank, _ = np.linalg.lstsq(X, y, rcond=None)
            resid = y - X @ beta
            dof = max(n - rank, 1)
            sigma2 = float(resid @ resid) / dof
            XtX_inv = np.linalg.pinv(X.T @ X)
            msgs = [str(x.message) for x in w]
        return FitResult(
            model={'beta': beta, 'sigma2': sigma2, 'XtX_inv': XtX_inv,
                   'n': n, 'dof': dof, 'resid': resid, 'rank': int(rank)},
            fit_seconds=time.perf_counter() - t0,
            converged=bool(rank >= 2), warnings=msgs,
            meta={'r2_insample': _r2(y, X @ beta),
                  'trend_per_month': round(float(beta[1]), 4),
                  'rank': int(rank), 'n_train': n})

    def predict(self, fitted, horizon, index=None):
        m = fitted.model
        n = m['n']
        ft = np.arange(n, n + horizon, dtype=float)
        Xf = self._design([d.month for d in index], ft)
        point = Xf @ m['beta']
        # Prediction (not confidence) interval: model variance + the variance of
        # the mean response at the new design point.
        leverage = np.einsum('ij,jk,ik->i', Xf, m['XtX_inv'], Xf)
        se = np.sqrt(m['sigma2'] * (1.0 + np.maximum(leverage, 0.0)))
        t80, t95 = _t_quantiles(m['dof'])
        return ForecastResult(
            index=index, point=point,
            lo80=point - t80 * se, hi80=point + t80 * se,
            lo95=point - t95 * se, hi95=point + t95 * se,
            meta={'r2_insample': fitted.meta.get('r2_insample'),
                  'trend_per_month': fitted.meta.get('trend_per_month')})

    def diagnostics(self, fitted, s):
        d = _residual_diagnostics(fitted.model['resid'], aic=None)
        d['r2_insample'] = fitted.meta.get('r2_insample')
        d['trend_per_month'] = fitted.meta.get('trend_per_month')
        d['specification'] = 'OLS: intercept + t + 11 monthly indicators'
        d['differencing'] = 'None (trend modelled explicitly)'
        return d


@register
class MonthlyAverage(BaseCandidate):
    key = 'monthly_average'
    label = 'Monthly Average (recent 5 years)'
    family = 'seasonal_mean'
    complexity = 1
    supports_intervals = True
    min_months = MIN_MONTHS
    YEARS = 5
    description = (
        'Forecasts each month as the average of that same calendar month over '
        'the most recent five years (fewer if the history is shorter). It '
        'follows the usual yearly pattern without chasing a trend, which suits '
        'a small, noisy count series. Intervals come from how far past months '
        'fell from their month average.')

    def fit(self, s):
        t0 = time.perf_counter()
        with _capture_warnings() as w:
            warnings.simplefilter('always')
            n_all = len(s)
            if n_all < self.min_months:
                raise ValueError(f'Monthly Average needs >= {self.min_months} '
                                 f'months (got {n_all}).')
            win = s.iloc[-self.YEARS * SEASONAL_PERIOD:]
            y = np.asarray(win.values, dtype=float)
            months = np.array([d.month for d in win.index])
            means, counts = {}, {}
            for mo in range(1, SEASONAL_PERIOD + 1):
                vals = y[months == mo]
                counts[mo] = int(len(vals))
                means[mo] = float(vals.mean()) if len(vals) else float(y.mean())
            fitted_vals = np.array([means[mo] for mo in months])
            resid = y - fitted_vals
            dof = max(len(y) - SEASONAL_PERIOD, 1)
            sigma = float(np.sqrt(resid @ resid / dof))
            msgs = [str(x.message) for x in w]
        return FitResult(
            model={'means': means, 'counts': counts, 'sigma': sigma,
                   'dof': dof, 'resid': resid},
            fit_seconds=time.perf_counter() - t0, converged=True, warnings=msgs,
            meta={'r2_insample': _r2(y, fitted_vals),
                  'residual_sigma': round(sigma, 4),
                  'window_months': int(len(y)), 'n_train': int(n_all)})

    def predict(self, fitted, horizon, index=None):
        m = fitted.model
        mos = [d.month for d in index]
        point = np.array([m['means'][mo] for mo in mos], dtype=float)
        # A new month's value = its month mean (estimated from k past years)
        # plus fresh noise, so se = sigma * sqrt(1 + 1/k).
        k = np.array([max(m['counts'][mo], 1) for mo in mos], dtype=float)
        se = m['sigma'] * np.sqrt(1.0 + 1.0 / k)
        t80, t95 = _t_quantiles(m['dof'])
        return ForecastResult(
            index=index, point=point,
            lo80=point - t80 * se, hi80=point + t80 * se,
            lo95=point - t95 * se, hi95=point + t95 * se,
            meta={'r2_insample': fitted.meta.get('r2_insample')})

    def diagnostics(self, fitted, s):
        d = _residual_diagnostics(fitted.model['resid'], aic=None)
        d['r2_insample'] = fitted.meta.get('r2_insample')
        d['specification'] = ('Mean of each calendar month over the last '
                              f'{fitted.meta.get("window_months")} months')
        d['differencing'] = 'None (no trend term)'
        return d


@register
class Sarima(BaseCandidate):
    key = 'sarima'
    label = 'SARIMA (1,1,0)(1,1,0)[12]'
    family = 'statespace'
    complexity = 4
    supports_intervals = True
    min_months = MIN_MONTHS
    description = (
        'Seasonal ARIMA with first and seasonal differencing and autoregressive '
        'terms at both frequencies. The purely autoregressive order is retained '
        'from the existing implementation: moving-average variants fail to '
        'converge on this series and produce a degenerate forecast variance.')

    ORDER = (1, 1, 0)
    SEASONAL_ORDER = (1, 1, 0, SEASONAL_PERIOD)

    def fit(self, s):
        from statsmodels.tsa.statespace.sarimax import SARIMAX
        t0 = time.perf_counter()
        with _capture_warnings() as w:
            warnings.simplefilter('always')
            if len(s) < self.min_months:
                raise ValueError(f'SARIMA needs >= {self.min_months} months '
                                 f'(got {len(s)}).')
            model = SARIMAX(s, order=self.ORDER, seasonal_order=self.SEASONAL_ORDER,
                            enforce_stationarity=False, enforce_invertibility=False)
            res = model.fit(disp=False)
            msgs = [str(x.message) for x in w]
        retvals = getattr(res, 'mle_retvals', None) or {}
        converged = bool(retvals.get('converged', True))
        return FitResult(
            model=res, fit_seconds=time.perf_counter() - t0,
            converged=converged, warnings=msgs,
            meta={'aic': round(float(res.aic), 3) if np.isfinite(res.aic) else None,
                  'bic': round(float(res.bic), 3) if np.isfinite(res.bic) else None,
                  'order': f'{self.ORDER}{self.SEASONAL_ORDER}',
                  'converged': converged, 'n_train': int(len(s))})

    def predict(self, fitted, horizon, index=None):
        with _capture_warnings():
            warnings.simplefilter('always')
            fc = fitted.model.get_forecast(steps=horizon)
            point = np.asarray(fc.predicted_mean, dtype=float)
            ci80 = np.asarray(fc.conf_int(alpha=0.20), dtype=float)
            ci95 = np.asarray(fc.conf_int(alpha=0.05), dtype=float)
        return ForecastResult(
            index=index, point=point,
            lo80=ci80[:, 0], hi80=ci80[:, 1],
            lo95=ci95[:, 0], hi95=ci95[:, 1],
            meta={'aic': fitted.meta.get('aic'), 'order': fitted.meta.get('order')})

    def diagnostics(self, fitted, s):
        res = fitted.model
        resid = np.asarray(res.resid, dtype=float)
        # The first d + D*m residuals are differencing start-up artefacts.
        burn = self.ORDER[1] + self.SEASONAL_ORDER[1] * SEASONAL_PERIOD
        d = _residual_diagnostics(resid[burn:], aic=fitted.meta.get('aic'))
        d['specification'] = (f'SARIMAX{self.ORDER}{self.SEASONAL_ORDER}, '
                              f'enforce_stationarity=False, '
                              f'enforce_invertibility=False')
        d['differencing'] = (f"d={self.ORDER[1]}, D={self.SEASONAL_ORDER[1]}, "
                             f"m={SEASONAL_PERIOD}")
        d['converged'] = fitted.converged
        d['bic'] = fitted.meta.get('bic')
        try:
            from statsmodels.stats.diagnostic import acorr_ljungbox
            lags = min(12, max(1, len(resid[burn:]) // 5))
            lb = acorr_ljungbox(resid[burn:], lags=[lags], return_df=True)
            pval = float(lb['lb_pvalue'].iloc[0])
            d['ljung_box'] = {
                'lags': lags, 'p_value': round(pval, 4),
                'valid': True,
                'interpretation': (
                    'No significant residual autocorrelation (p >= 0.05) — the '
                    'model captured the structure.' if pval >= 0.05 else
                    'Residual autocorrelation remains (p < 0.05) — structure is '
                    'left unmodelled.')}
        except Exception as exc:
            d['ljung_box'] = {'valid': False, 'reason': str(exc)}
        return d


def _r2(y, fitted):
    ss_res = float(np.sum((y - fitted) ** 2))
    ss_tot = float(np.sum((y - np.mean(y)) ** 2)) or 1.0
    return round(1.0 - ss_res / ss_tot, 4)


def _t_quantiles(dof):
    """Two-sided 80% and 95% t quantiles, with a normal fallback."""
    try:
        from scipy.stats import t as _t
        return float(_t.ppf(0.90, dof)), float(_t.ppf(0.975, dof))
    except Exception:
        return 1.2816, 1.9600


def _residual_diagnostics(resid, aic=None):
    resid = np.asarray(resid, dtype=float)
    resid = resid[np.isfinite(resid)]
    if len(resid) < 3:
        return {'residual_mean': None, 'residual_std': None,
                'residual_acf1': None, 'aic': aic, 'n_residuals': int(len(resid))}
    acf1 = None
    if len(resid) > 2:
        c = resid - resid.mean()
        denom = float(c @ c)
        if denom > 0:
            acf1 = round(float(c[:-1] @ c[1:]) / denom, 4)
    return {
        'residual_mean': round(float(resid.mean()), 4),
        'residual_std':  round(float(resid.std(ddof=1)), 4),
        'residual_acf1': acf1,
        'aic':           aic,
        'n_residuals':   int(len(resid)),
        'aic_note':      ('AIC measures in-sample fit with a complexity penalty. '
                          'It is NOT an out-of-sample accuracy metric and is not '
                          'used to select the champion.'),
    }


# ── Backtest configuration ────────────────────────────────────────────────────

#: Server-side defaults. 12-month validation windows evaluate one complete
#: agricultural cycle per fold, which is what justifies a seasonal method.
DEFAULT_BACKTEST = {
    'min_train': 24,
    'horizon':   12,
    'step':      12,
    'max_folds': 10,
    'min_folds': 3,
}

#: Hard server-side bounds for admin-supplied overrides. Values outside these
#: ranges are rejected, never silently clamped.
BACKTEST_BOUNDS = {
    'min_train': (12, 240),
    'horizon':   (1, 24),
    'step':      (1, 24),
    'max_folds': (2, 50),
    'min_folds': (2, 20),
}


def validate_backtest_config(cfg):
    """Validate an admin-supplied backtest configuration.

    Returns (clean_cfg, errors). Every value is validated server-side; a
    configuration that could not produce enough valid folds is rejected with a
    reason rather than quietly falling back.
    """
    errors = []
    clean = dict(DEFAULT_BACKTEST)
    for key, (lo, hi) in BACKTEST_BOUNDS.items():
        if cfg is None or key not in cfg or cfg[key] in (None, ''):
            continue
        try:
            val = int(cfg[key])
        except (TypeError, ValueError):
            errors.append(f'{key}: "{cfg[key]}" is not a whole number.')
            continue
        if not (lo <= val <= hi):
            errors.append(f'{key}: {val} is outside the allowed range {lo}–{hi}.')
            continue
        clean[key] = val
    if clean['min_folds'] > clean['max_folds']:
        errors.append(f'min_folds ({clean["min_folds"]}) cannot exceed '
                      f'max_folds ({clean["max_folds"]}).')
    if clean['step'] > clean['horizon'] * 2:
        errors.append(f'step ({clean["step"]}) is more than twice the validation '
                      f'horizon ({clean["horizon"]}); folds would skip history.')
    return clean, errors


def _backtest_ladder(clean):
    """(tier, min_train, horizon, step) for each design tier, most preferred
    first, from an already-validated configuration."""
    half = max(1, clean['horizon'] // 2)
    return [
        ('requested', clean['min_train'], clean['horizon'], clean['step']),
        ('denser_origins', clean['min_train'], clean['horizon'], half),
        ('shorter_horizon', clean['min_train'], half, half),
    ]


def min_months_for_backtest(cfg=None):
    """Fewest monthly periods for which design_backtest is feasible.

    The smallest, over the ladder's tiers, of the months that tier needs for
    `min_folds` folds. Returns None for an invalid configuration.
    """
    clean, errors = validate_backtest_config(cfg)
    if errors:
        return None
    return min(min_train + horizon + (clean['min_folds'] - 1) * step
               for _tier, min_train, horizon, step in _backtest_ladder(clean))


def design_backtest(n_months, cfg=None):
    """Expanding-window rolling-origin design sized from the available coverage.

    Expanding rather than sliding: with 60–132 months of history, discarding
    early data to hold the training window fixed costs more than the regime
    drift it would avoid.

    If the requested configuration cannot yield `min_folds`, a documented
    degradation ladder shortens the validation horizon rather than failing
    outright — and the tier that fired is recorded so the page can disclose it.

    Every tier must still reach `min_folds`. There is deliberately no tier
    below that: recommend_champion requires at least `min_folds` VALID folds,
    so a design with fewer could never produce a champion — it would only run
    the whole backtest to fail at the end. Such a series is refused here, with
    the number of months it would need.
    """
    clean, errors = validate_backtest_config(cfg)
    if errors:
        return {'feasible': False, 'errors': errors,
                'reason': 'Invalid backtest configuration: ' + ' '.join(errors)}

    requested = dict(clean)
    chosen = None
    for tier, min_train, horizon, step in _backtest_ladder(clean):
        if n_months < min_train + horizon:
            continue
        k = (n_months - min_train - horizon) // step + 1
        if k >= clean['min_folds']:
            chosen = (tier, min_train, horizon, step, k)
            break
    if chosen is None:
        needed = min_months_for_backtest(clean)
        return {
            'feasible': False,
            'n_folds': 0,
            'errors': [],
            'requested': requested,
            'min_folds': clean['min_folds'],
            'months_needed': needed,
            'reason': (
                f'Only {n_months} monthly periods are available. A rolling '
                f'backtest needs at least {needed} months to produce the '
                f'required {clean["min_folds"]} folds, even at the shortest '
                f'validation window it allows.')}

    tier, min_train, horizon, step, k_possible = chosen
    capped = k_possible > clean['max_folds']
    k = min(k_possible, clean['max_folds'])
    # Keep the MOST RECENT origins: a decade-old regime should not dominate the
    # average for crops with long coverage.
    origins = sorted(n_months - horizon - i * step for i in range(k))
    folds = [{'fold': i + 1, 'train_end': o, 'train_months': o,
              'valid_start': o, 'valid_end': o + horizon}
             for i, o in enumerate(origins)]
    return {
        'feasible':        True,
        'errors':          [],
        'requested':       requested,
        'min_train':       min_train,
        'horizon':         horizon,
        'step':            step,
        'max_folds':       clean['max_folds'],
        'min_folds':       clean['min_folds'],
        'n_folds':         k,
        'n_folds_possible': k_possible,
        'capped':          capped,
        'tier':            tier,
        'coverage_months': n_months,
        'folds':           folds,
        'scheme':          'Expanding-window rolling origin',
        'note':            (f'{k} fold(s) of {horizon}-month validation, expanding '
                            f'the training window by {step} month(s) each time'
                            + (f'; capped from {k_possible} possible folds to the '
                               f'{k} most recent.' if capped else '.')),
    }


# ── Metrics ───────────────────────────────────────────────────────────────────

def smape(actual, pred):
    """Symmetric MAPE as a percentage, safe at zero.

    A month where BOTH the actual and the prediction are zero contributes 0
    error (it was predicted perfectly), rather than 0/0. This matters here
    because the target series is zero-filled by construction.
    """
    a = np.asarray(actual, dtype=float)
    p = np.asarray(pred, dtype=float)
    denom = np.abs(a) + np.abs(p)
    terms = np.where(denom == 0, 0.0, 2.0 * np.abs(a - p) / np.where(denom == 0, 1.0, denom))
    return float(np.mean(terms) * 100.0)


def mase(actual, pred, train, period=SEASONAL_PERIOD):
    """Mean Absolute Scaled Error against the SEASONAL NAIVE baseline.

    The denominator is the in-sample mean absolute seasonal difference of the
    TRAINING window only — never the validation window — so no information
    leaks from the held-out period. Returns None when the denominator is zero
    (a perfectly seasonal training window), in which case the fold is excluded
    rather than counted as infinitely good or bad.
    """
    a = np.asarray(actual, dtype=float)
    p = np.asarray(pred, dtype=float)
    tr = np.asarray(train, dtype=float)
    if len(tr) <= period:
        return None
    denom = float(np.mean(np.abs(tr[period:] - tr[:-period])))
    if denom <= 0 or not np.isfinite(denom):
        return None
    return float(np.mean(np.abs(a - p)) / denom)


def _coverage(actual, lo, hi):
    if lo is None or hi is None:
        return None
    a = np.asarray(actual, dtype=float)
    lo = np.asarray(lo, dtype=float)
    hi = np.asarray(hi, dtype=float)
    ok = np.isfinite(lo) & np.isfinite(hi)
    if not ok.any():
        return None
    return float(np.mean((a[ok] >= lo[ok]) & (a[ok] <= hi[ok])))


def fold_metrics(actual, fc, train):
    """All metrics for one candidate on one validation fold."""
    a = np.asarray(actual, dtype=float)
    p = np.asarray(fc.point, dtype=float)
    err = a - p
    return {
        'mae':        float(np.mean(np.abs(err))),
        'rmse':       float(np.sqrt(np.mean(err ** 2))),
        'smape':      smape(a, p),
        'mase':       mase(a, p, train),
        'coverage80': _coverage(a, fc.lo80, fc.hi80),
        'coverage95': _coverage(a, fc.lo95, fc.hi95),
        'n_points':   int(len(a)),
    }


#: Wet season = June-November, Dry = the other six months -- the rule used by
#: every page. Seasons are counted inside a calendar year (Dry = Jan-May plus
#: Dec of that year), the same way the Dashboard and Crop Intelligence count
#: per season, and the same way the 12-month backtest windows (Jan-Dec) fall.
WET_MONTHS = (6, 7, 8, 9, 10, 11)


def _season_key(ts):
    ts = pd.Timestamp(ts)
    return ('Wet' if ts.month in WET_MONTHS else 'Dry', ts.year)


def season_totals(index, point, lo80=None, hi80=None, actual=None):
    """Totals per Wet / Dry season, for seasons whose six months ALL fall in
    `index` (a half-covered season is left out rather than shown short).

    The point total adds the monthly estimates, each floored at zero (a
    count). The 80% range treats the months' errors as independent:
    half-width = sqrt(sum of squared monthly half-widths). Whether that is
    honest is exactly what the backtest's season coverage checks.
    """
    groups = {}
    for i, ts in enumerate(pd.DatetimeIndex(index)):
        groups.setdefault(_season_key(ts), []).append(i)
    p = np.maximum(np.asarray(point, dtype=float), 0.0)
    out = []
    for (season, year), idx in sorted(groups.items(),
                                      key=lambda kv: (kv[0][1], kv[0][0] != 'Dry')):
        if len(idx) != 6:
            continue
        row = {'season': season, 'year': int(year), 'point': float(p[idx].sum())}
        if lo80 is not None and hi80 is not None:
            half = (np.asarray(hi80, float)[idx] - np.asarray(lo80, float)[idx]) / 2.0
            h = float(np.sqrt(np.sum(np.maximum(half, 0.0) ** 2)))
            row['lo80'] = max(0.0, row['point'] - h)
            row['hi80'] = row['point'] + h
        if actual is not None:
            row['actual'] = float(np.asarray(actual, float)[idx].sum())
        out.append(row)
    return out


def _season_metrics(rows):
    """MAE, sMAPE and 80% coverage over backtested season totals."""
    rows = [r for r in rows if 'actual' in r]
    if not rows:
        return {'season_n': 0, 'season_mae': None, 'season_smape': None,
                'season_coverage80': None, 'season_mean_actual': None}
    a = np.array([r['actual'] for r in rows])
    p = np.array([r['point'] for r in rows])
    ranged = [r for r in rows if 'lo80' in r]
    cov = (float(np.mean([r['lo80'] <= r['actual'] <= r['hi80'] for r in ranged]))
           if ranged else None)
    return {'season_n': int(len(rows)),
            'season_mae': float(np.mean(np.abs(a - p))),
            'season_smape': smape(a, p),
            'season_coverage80': cov,
            'season_mean_actual': float(np.mean(a))}


def _mean_or_none(values):
    vals = [v for v in values if v is not None and np.isfinite(v)]
    return float(np.mean(vals)) if vals else None


def _sd_or_none(values):
    vals = [v for v in values if v is not None and np.isfinite(v)]
    return float(np.std(vals, ddof=1)) if len(vals) > 1 else None


# ── Rolling-origin backtest ───────────────────────────────────────────────────

def run_backtest(s, design, candidate_keys=None, progress=None):
    """Rolling-origin backtest of every candidate over the designed folds.

    Each candidate/fold is isolated: an exception, a non-finite forecast, or a
    degenerate interval marks that ONE fold failed for that ONE candidate and
    the comparison continues. A SARIMA blow-up therefore never costs you the
    Seasonal Naive and Linear Trend results.
    """
    if not design.get('feasible'):
        return {'available': False, 'reason': design.get('reason', 'Backtest not feasible.'),
                'design': design, 'results': {}}

    keys = candidate_keys or [c['key'] for c in list_candidates()]
    keys = [k for k in keys if k in CANDIDATES]
    horizon = design['horizon']
    results = {}

    def emit(msg):
        if progress:
            progress(msg)

    for key in keys:
        cand = CANDIDATES[key]
        emit(f'[Forecast] Backtesting candidate: {cand.label}')
        folds_out, fit_times, warn_msgs = [], [], []
        n_failed = n_nonconverged = 0

        for spec in design['folds']:
            f_no = spec['fold']
            train = s.iloc[:spec['train_end']]
            valid = s.iloc[spec['valid_start']:spec['valid_end']]
            row = {'fold': f_no,
                   'train_months': int(len(train)),
                   'train_start': train.index[0].strftime('%Y-%m') if len(train) else None,
                   'train_end': train.index[-1].strftime('%Y-%m') if len(train) else None,
                   'valid_start': valid.index[0].strftime('%Y-%m') if len(valid) else None,
                   'valid_end': valid.index[-1].strftime('%Y-%m') if len(valid) else None,
                   'n_valid': int(len(valid))}
            try:
                if len(train) < cand.min_months:
                    raise ValueError(
                        f'training window of {len(train)} months is below this '
                        f"method's minimum of {cand.min_months}")
                fitted = cand.fit(train)
                fc = cand.predict(fitted, len(valid), index=valid.index)
                point = np.asarray(fc.point, dtype=float)
                if point.shape[0] != len(valid):
                    raise ValueError(f'forecast length {point.shape[0]} != '
                                     f'validation length {len(valid)}')
                if not np.all(np.isfinite(point)):
                    raise ValueError('forecast contains NaN or infinite values')
                for bound in (fc.lo80, fc.hi80, fc.lo95, fc.hi95):
                    if bound is not None and not np.all(np.isfinite(np.asarray(bound, float))):
                        raise ValueError('prediction interval contains NaN or '
                                         'infinite bounds')
                row.update(fold_metrics(valid.values, fc, train.values))
                row['seasons'] = [
                    {k: (round(v, 3) if isinstance(v, float) else v)
                     for k, v in r.items()}
                    for r in season_totals(valid.index, point, fc.lo80, fc.hi80,
                                           actual=valid.values)]
                row['ok'] = True
                fit_times.append(fitted.fit_seconds)
                if not fitted.converged:
                    n_nonconverged += 1
                    row['converged'] = False
                warn_msgs.extend(fitted.warnings)
            except Exception as exc:
                n_failed += 1
                row.update({'ok': False, 'error': f'{type(exc).__name__}: {exc}'})
                emit(f'[Forecast]   fold {f_no} failed for {cand.label}: {exc}')
            folds_out.append(row)

        valid_folds = [f for f in folds_out if f.get('ok')]
        agg = {
            'mae':        _mean_or_none([f['mae'] for f in valid_folds]),
            'rmse':       _mean_or_none([f['rmse'] for f in valid_folds]),
            'smape':      _mean_or_none([f['smape'] for f in valid_folds]),
            'mase':       _mean_or_none([f['mase'] for f in valid_folds]),
            'mase_sd':    _sd_or_none([f['mase'] for f in valid_folds]),
            'coverage80': _mean_or_none([f['coverage80'] for f in valid_folds]),
            'coverage95': _mean_or_none([f['coverage95'] for f in valid_folds]),
        }
        agg.update(_season_metrics(
            [r for f in valid_folds for r in f.get('seasons', [])]))
        seen, uniq = set(), []
        for m in warn_msgs:
            if m not in seen:
                seen.add(m)
                uniq.append(m)
        results[key] = {
            'key':                key,
            'label':              cand.label,
            'family':             cand.family,
            'complexity':         cand.complexity,
            'supports_intervals': cand.supports_intervals,
            'is_baseline':        cand.is_baseline,
            'folds':              folds_out,
            'n_folds':            len(folds_out),
            'valid_folds':        len(valid_folds),
            'failed_folds':       n_failed,
            'nonconverged_folds': n_nonconverged,
            'convergence_warnings': uniq,
            'avg_fit_seconds':    round(float(np.mean(fit_times)), 3) if fit_times else None,
            'metrics':            agg,
        }
        emit(f'[Forecast]   {cand.label}: {len(valid_folds)}/{len(folds_out)} valid folds'
             + (f', MASE {agg["mase"]:.4f}' if agg['mase'] is not None else ', MASE n/a'))

    return {
        'available':      True,
        'design':         design,
        'results':        results,
        'primary_metric': 'MASE',
        'series_start':   s.index[0].strftime('%Y-%m'),
        'series_end':     s.index[-1].strftime('%Y-%m'),
        'disclaimer':     BACKTEST_DISCLAIMER,
    }


# ── Champion selection ────────────────────────────────────────────────────────

PRIMARY_METRIC = 'MASE'
PRIMARY_METRIC_EXPLANATION = (
    'MASE compares each forecasting method against the Seasonal Naive baseline. '
    'A value below 1.0 means the method performs better than repeating the same '
    "month's value from the previous year."
)
TIE_BAND = 0.05          # relative MASE difference treated as a practical tie
ROUND_DP = 6             # ranking comparisons operate on pre-rounded values


def recommend_champion(backtest):
    """Deterministic champion recommendation.

    Selection rules, applied in order:
      1. The candidate must complete the required valid backtest folds.
      2. It must pass numerical-validity and diagnostic checks.
      3. Lowest aggregate MASE wins.
      4. Candidates with MASE below 1.0 are preferred — they outperform
         Seasonal Naive.
      5. sMAPE, MAE, RMSE and interval coverage are reported as supporting
         metrics; they never override MASE except inside a practical tie.
      6. On a practical tie (MASE within 5% relative), the simpler and more
         stable method wins.
      7. The recommendation is NEVER activated automatically — an administrator
         must approve and then activate it.

    Every comparison uses pre-rounded values and terminates in an alphabetical
    key tie-break, so identical inputs always yield an identical champion.
    """
    if not backtest.get('available'):
        return {'available': False,
                'reason': backtest.get('reason', 'No backtest results.')}

    design = backtest['design']
    n_folds = design['n_folds']
    required = max(design.get('min_folds', 2), math.ceil(0.6 * n_folds))

    eligible, excluded = [], []
    for key, r in backtest['results'].items():
        m = r['metrics']
        if r['valid_folds'] < required:
            excluded.append({'key': key, 'label': r['label'],
                             'reason': f'Completed only {r["valid_folds"]} of '
                                       f'{n_folds} folds (needs {required}).'})
            continue
        if m['mase'] is None or not np.isfinite(m['mase']):
            excluded.append({'key': key, 'label': r['label'],
                             'reason': 'MASE could not be computed on any fold.'})
            continue
        if any(v is not None and not np.isfinite(v)
               for v in (m['mae'], m['rmse'], m['smape'])):
            excluded.append({'key': key, 'label': r['label'],
                             'reason': 'Numerical-validity check failed '
                                       '(non-finite error metric).'})
            continue
        eligible.append(r)

    if not eligible:
        return {'available': False,
                'reason': 'No candidate completed enough valid backtest folds.',
                'excluded': excluded, 'required_folds': required}

    def cov_error(r):
        m = r['metrics']
        err = 0.0
        if m['coverage95'] is not None:
            err += abs(m['coverage95'] - 0.95)
        if m['coverage80'] is not None:
            err += abs(m['coverage80'] - 0.80)
        return round(err, 4)

    def sort_key(r):
        m = r['metrics']
        return (
            round(m['mase'], ROUND_DP),                                  # rule 3
            0 if round(m['mase'], ROUND_DP) < 1.0 else 1,                # rule 4
            r['complexity'],                                             # rule 6a
            round(m['mase_sd'], ROUND_DP) if m['mase_sd'] is not None else 9e9,  # 6b
            cov_error(r),                                                # rule 5
            r['key'],                                                    # final
        )

    ranked = sorted(eligible, key=sort_key)
    champ = ranked[0]
    runner = ranked[1] if len(ranked) > 1 else None
    c_mase = round(champ['metrics']['mase'], ROUND_DP)

    # Rule 6: inside the practical tie band, prefer the simpler / more stable
    # method even if its MASE is marginally higher.
    tie_rule_fired = False
    if runner is not None:
        tied = [r for r in ranked
                if abs(round(r['metrics']['mase'], ROUND_DP) - c_mase)
                / max(c_mase, 1e-9) < TIE_BAND]
        if len(tied) > 1:
            simplest = sorted(
                tied, key=lambda r: (r['complexity'],
                                     round(r['metrics']['mase_sd'], ROUND_DP)
                                     if r['metrics']['mase_sd'] is not None else 9e9,
                                     cov_error(r), r['key']))[0]
            if simplest['key'] != champ['key']:
                tie_rule_fired = True
                ranked = [simplest] + [r for r in ranked if r['key'] != simplest['key']]
                champ = ranked[0]
                runner = ranked[1] if len(ranked) > 1 else None
                c_mase = round(champ['metrics']['mase'], ROUND_DP)

    beats_baseline = c_mase < 1.0
    cm = champ['metrics']

    # Confidence
    reasons_marginal = []
    if not beats_baseline:
        reasons_marginal.append('the champion does not beat the Seasonal Naive '
                                'baseline (MASE >= 1.0)')
    if champ['valid_folds'] < n_folds:
        reasons_marginal.append(f'only {champ["valid_folds"]} of {n_folds} folds '
                                f'produced a valid score')
    if cm['coverage95'] is not None and not (0.80 <= cm['coverage95'] <= 1.0):
        reasons_marginal.append(f'95% interval coverage is '
                                f'{round(cm["coverage95"] * 100, 1)}%, outside the '
                                f'acceptable 80–100% band')
    if cm['coverage80'] is not None and not (0.60 <= cm['coverage80'] <= 0.95):
        reasons_marginal.append(f'80% interval coverage is '
                                f'{round(cm["coverage80"] * 100, 1)}%, outside the '
                                f'acceptable 60–95% band')
    if champ['convergence_warnings']:
        reasons_marginal.append(f'{len(champ["convergence_warnings"])} convergence '
                                f'warning(s) were recorded')
    if runner is not None:
        delta_rel = abs(round(runner['metrics']['mase'], ROUND_DP) - c_mase) / max(c_mase, 1e-9)
        if delta_rel < TIE_BAND:
            reasons_marginal.append('the runner-up is within 5% on MASE, so the '
                                    'advantage is not decisive')
    confidence = 'Strong' if not reasons_marginal else 'Moderate'
    if not beats_baseline:
        confidence = 'Marginal'

    delta = (round(runner['metrics']['mase'] - cm['mase'], 4)
             if runner is not None else None)
    head = (f'Lowest rolling-backtest MASE ({cm["mase"]:.3f}) across '
            f'{champ["valid_folds"]} of {n_folds} valid folds, '
            + ('which beats the Seasonal Naive baseline (MASE < 1.0)'
               if beats_baseline else
               'but it does NOT beat the Seasonal Naive baseline (MASE >= 1.0)'))
    parts = [head]
    if cm['smape'] is not None:
        parts.append(f'supporting sMAPE {cm["smape"]:.1f}%')
    if cm['coverage95'] is not None:
        parts.append(f'95% interval coverage {cm["coverage95"] * 100:.0f}%')
    if tie_rule_fired:
        parts.append('selected as the simpler method inside a practical tie')

    return {
        'available':        True,
        'champion':         champ['key'],
        'champion_label':   champ['label'],
        'reason':           '; '.join(parts) + '.',
        'runner_up':        runner['key'] if runner else None,
        'runner_up_label':  runner['label'] if runner else None,
        'delta_mase':       delta,
        'delta_text':       (f'{champ["label"]} improved MASE by {abs(delta):.3f} '
                             f'versus {runner["label"]}.' if delta is not None else
                             'Only one eligible candidate — no runner-up to compare.'),
        'beats_baseline':   beats_baseline,
        'confidence':       confidence,
        'confidence_reasons': reasons_marginal,
        'primary_metric':   PRIMARY_METRIC,
        'primary_metric_value': round(cm['mase'], 4),
        'primary_metric_explanation': PRIMARY_METRIC_EXPLANATION,
        'metrics':          cm,
        'ranking':          [{'key': r['key'], 'label': r['label'],
                              'mase': round(r['metrics']['mase'], 4),
                              'smape': (round(r['metrics']['smape'], 2)
                                        if r['metrics']['smape'] is not None else None),
                              'mae': (round(r['metrics']['mae'], 3)
                                      if r['metrics']['mae'] is not None else None),
                              'rmse': (round(r['metrics']['rmse'], 3)
                                       if r['metrics']['rmse'] is not None else None),
                              'coverage80': r['metrics']['coverage80'],
                              'coverage95': r['metrics']['coverage95'],
                              'complexity': r['complexity'],
                              'valid_folds': r['valid_folds'],
                              'failed_folds': r['failed_folds']}
                             for r in ranked],
        'excluded':         excluded,
        'required_folds':   required,
        'tie_rule_fired':   tie_rule_fired,
        'auto_activate':    False,
        'approval_note':    ('This is a recommendation only. It is not active '
                             'until an administrator approves and then activates '
                             'it.'),
    }


# ── Final fit and forecast package ────────────────────────────────────────────

def final_fit(s, candidate_key, horizon=MAX_HORIZON):
    """Fit the selected candidate on the COMPLETE approved monthly series.

    Always fits at MAX_HORIZON and stores the full array. For every registered
    candidate family the h-step forecast is a strict prefix of the longer one,
    so 12 / 24 / 36 month views are exact slices — no refitting, and switching
    the displayed horizon can never change the near-term numbers.
    """
    if candidate_key not in CANDIDATES:
        raise ValueError(f'Unknown candidate: {candidate_key!r}')
    cand = CANDIDATES[candidate_key]
    horizon = int(horizon)
    if horizon < 1 or horizon > MAX_HORIZON:
        raise ValueError(f'Horizon must be 1..{MAX_HORIZON} (got {horizon}).')
    idx = _future_index(s, horizon)
    fitted = cand.fit(s)
    fc = cand.predict(fitted, horizon, index=idx)

    def arr(x):
        return None if x is None else [None if not np.isfinite(v) else round(float(v), 4)
                                       for v in np.asarray(x, dtype=float)]

    raw = np.asarray(fc.point, dtype=float)
    # Documented non-negative DISPLAY rule: a negative statistical estimate is
    # meaningless as a record count, so it displays as 0 — but the raw value is
    # preserved in the technical artifact for reproducibility.
    display = np.maximum(raw, 0.0)
    clipped = int(np.sum(raw < 0))

    return {
        'candidate':     candidate_key,
        'candidate_label': cand.label,
        'horizon':       horizon,
        'labels':        [f'{MONTH_ABBR[d.month]} {d.year}' for d in idx],
        'dates':         [d.strftime('%Y-%m-%d') for d in idx],
        'point_raw':     arr(raw),
        'point':         arr(display),
        'lo80':          arr(np.maximum(fc.lo80, 0.0) if fc.lo80 is not None else None),
        'hi80':          arr(fc.hi80),
        'lo95':          arr(np.maximum(fc.lo95, 0.0) if fc.lo95 is not None else None),
        'hi95':          arr(fc.hi95),
        'lo80_raw':      arr(fc.lo80),
        'lo95_raw':      arr(fc.lo95),
        'supports_intervals': cand.supports_intervals,
        'negative_clipped':   clipped,
        'display_rule': ('Negative statistical estimates are displayed as 0 '
                         'records; the raw values are preserved in point_raw / '
                         'lo80_raw / lo95_raw.'),
        'fit_seconds':   round(fitted.fit_seconds, 3),
        'converged':     fitted.converged,
        'warnings':      fitted.warnings,
        'meta':          fitted.meta,
        'diagnostics':   cand.diagnostics(fitted, s),
        'hist_labels':   [f'{MONTH_ABBR[d.month]} {d.year}' for d in s.index],
        'hist_values':   [round(float(v), 2) for v in s.values],
        'hist_dates':    [d.strftime('%Y-%m-%d') for d in s.index],
        'model':         fitted.model,   # stripped before JSON serialisation
    }


def validate_forecast(final, s, dataset_fingerprint=None, expected_fingerprint=None):
    """Numerical and structural validation of a final forecast package."""
    problems, checks = [], []

    def add(key, label, ok, detail):
        checks.append({'key': key, 'label': label, 'ok': bool(ok), 'detail': detail})
        if not ok:
            problems.append(f'{label}: {detail}')

    pts = [v for v in (final.get('point_raw') or [])]
    finite = all(v is not None and np.isfinite(v) for v in pts)
    add('finite', 'No NaN or infinite values', finite and bool(pts),
        f'{len(pts)} point estimates checked' if finite and pts
        else 'Non-finite or empty forecast values')

    disp = final.get('point') or []
    non_neg = all(v is not None and v >= 0 for v in disp)
    add('non_negative', 'No negative displayed counts', non_neg,
        f'{final.get("negative_clipped", 0)} raw estimate(s) clipped to 0 for display'
        if non_neg else 'A displayed value is negative')

    dates = final.get('dates') or []
    seq_ok = len(dates) == final.get('horizon')
    add('length', 'Correct forecast length', seq_ok,
        f'{len(dates)} periods for a {final.get("horizon")}-month horizon')

    try:
        parsed = pd.to_datetime(pd.Series(dates))
        contiguous = bool(
            len(parsed) > 1 and
            all((parsed.iloc[i] + pd.offsets.MonthBegin(1)) == parsed.iloc[i + 1]
                for i in range(len(parsed) - 1)))
        starts_after = bool(len(parsed) and
                            parsed.iloc[0] == s.index[-1] + pd.offsets.MonthBegin(1))
        add('dates', 'Correct date sequence', contiguous and starts_after,
            f'{dates[0]} to {dates[-1]}, contiguous month-starts beginning the '
            f'month after the last observation' if contiguous and starts_after
            else 'Dates are not a contiguous month-start sequence starting '
                 'immediately after the history')
    except Exception as exc:
        add('dates', 'Correct date sequence', False, f'Could not parse dates: {exc}')

    if final.get('supports_intervals'):
        lo95 = final.get('lo95_raw') or []
        lo80 = final.get('lo80_raw') or []
        hi80 = final.get('hi80') or []
        hi95 = final.get('hi95') or []
        ok = (len(lo95) == len(pts) and len(hi95) == len(pts)
              and all(a is not None and b is not None and c is not None
                      and d is not None and e is not None
                      and a <= b <= c <= d <= e
                      for a, b, c, d, e in zip(lo95, lo80, pts, hi80, hi95)))
        add('bounds', 'Valid lower / upper bounds', ok,
            'lo95 <= lo80 <= point <= hi80 <= hi95 holds for every period' if ok
            else 'Interval bounds are out of order or missing')
    else:
        add('bounds', 'Valid lower / upper bounds', True,
            'This method does not produce prediction intervals')

    if expected_fingerprint is None:
        add('fingerprint', 'Matching dataset fingerprint', True,
            f'Recorded as {dataset_fingerprint or "unavailable"}')
    else:
        match = dataset_fingerprint == expected_fingerprint
        add('fingerprint', 'Matching dataset fingerprint', match,
            'Fingerprint matches the validated dataset' if match
            else f'Fingerprint changed: expected {expected_fingerprint}, '
                 f'found {dataset_fingerprint}')

    return {'passed': not problems, 'status': 'passed' if not problems else 'failed',
            'checks': checks, 'problems': problems}


def annual_rollup(final, horizon=None):
    """Per-calendar-year roll-up with a LIKELY RANGE, never a bare total."""
    n = horizon or final['horizon']
    dates = pd.to_datetime(pd.Series(final['dates'][:n]))
    pts = np.array([v if v is not None else 0.0 for v in final['point'][:n]], float)
    lo = final.get('lo95') or []
    hi = final.get('hi95') or []
    out = []
    for yr in sorted({int(d.year) for d in dates}):
        mask = np.array([d.year == yr for d in dates])
        vals = pts[mask]
        months = [d for d, m in zip(dates, mask) if m]
        peak_i = int(np.argmax(vals)) if len(vals) else 0
        row = {'year': yr,
               'total': int(round(float(vals.sum()))),
               'mean': round(float(vals.mean()), 1) if len(vals) else 0.0,
               'peak_month': MONTH_FULL[months[peak_i].month] if months else '—',
               'peak_value': int(round(float(vals[peak_i]))) if len(vals) else 0,
               'n_months': int(mask.sum()),
               'partial_year': bool(mask.sum() < 12),
               'status': 'Demonstration projection'}
        if lo and hi:
            lo_a = np.array([v if v is not None else 0.0 for v in lo[:n]], float)[mask]
            hi_a = np.array([v if v is not None else 0.0 for v in hi[:n]], float)[mask]
            # The interval for an ANNUAL TOTAL is not the sum of the monthly
            # bounds — that would assume the twelve monthly errors are perfectly
            # correlated and produces a uselessly wide range. Combine the monthly
            # standard errors in quadrature instead (independent-error
            # approximation), which is the standard treatment for a sum of
            # forecasts. Stated explicitly in range_basis so the assumption is
            # disclosed rather than hidden.
            se = (hi_a - lo_a) / (2.0 * 1.9600)
            se_total = float(np.sqrt(np.sum(se ** 2)))
            total = float(vals.sum())
            row['range_low'] = int(round(max(total - 1.9600 * se_total, 0.0)))
            row['range_high'] = int(round(total + 1.9600 * se_total))
            row['range_label'] = f'{row["range_low"]}–{row["range_high"]}'
            row['range_basis'] = ('95% interval for the annual total, combining '
                                  'the monthly standard errors in quadrature '
                                  '(independent-error approximation).')
        else:
            row['range_label'] = None
            row['range_basis'] = None
        out.append(row)
    return out


# ── Scouting calendar ─────────────────────────────────────────────────────────

def scouting_calendar(final, s, horizon=DEFAULT_HORIZON, risk_outlook=None):
    """Turn the approved projection into monitoring guidance.

    Decision support only. This never produces pesticide prescriptions, chemical
    dosage instructions, or guaranteed outbreak declarations — it says when to
    look, not what to spray.
    """
    n = min(horizon, final['horizon'])
    dates = pd.to_datetime(pd.Series(final['dates'][:n]))
    pts = np.array([v if v is not None else 0.0 for v in final['point'][:n]], float)
    if len(pts) == 0:
        return []
    hi_cut = float(np.percentile(pts, 75))
    lo_cut = float(np.percentile(pts, 25))
    hist_by_month = s.groupby(s.index.month).mean().to_dict() if len(s) else {}

    rows = []
    for i, d in enumerate(dates):
        v = float(pts[i])
        if v >= hi_cut and v > 0:
            direction, tone = 'Peak', 'high'
        elif v <= lo_cut:
            direction, tone = 'Low', 'low'
        else:
            direction, tone = 'Moderate', 'moderate'
        wet = 6 <= d.month <= 11
        risk = (risk_outlook or {}).get(d.month)
        if tone == 'high':
            action = ('Conduct intensified field scouting and verify symptoms in '
                      'priority fields.')
        elif tone == 'moderate':
            action = ('Maintain the routine scouting schedule and record any '
                      'symptoms observed.')
        else:
            action = ('Baseline monitoring is sufficient; log observations to keep '
                      'the record continuous.')
        rows.append({
            'month':          MONTH_FULL[d.month],
            'month_abbr':     MONTH_ABBR[d.month],
            'year':           int(d.year),
            'label':          f'{MONTH_ABBR[d.month]} {d.year}',
            'projected':      round(v, 1),
            'direction':      direction,
            'tone':           tone,
            'ml_risk':        risk,
            'season':         'Wet season' if wet else 'Dry season',
            'climate_note':   ('Wet season — higher humidity and rainfall '
                               'historically coincide with more recorded activity.'
                               if wet else
                               'Dry season — historically lower recorded activity.'),
            'historical_mean': (round(float(hist_by_month.get(d.month, 0.0)), 1)
                                if hist_by_month else None),
            'action':         action,
        })
    return rows


# ── Limitations ───────────────────────────────────────────────────────────────

def build_limitations(readiness, backtest, champion):
    """Limitations carried into every artifact, export and UI surface."""
    facts = readiness['facts']
    prov = readiness['provenance']
    items = [
        'The forecast target is monthly OBSERVATION FREQUENCY (records per month '
        'in the project dataset). It is not a count of confirmed outbreaks, '
        'affected hectares, or actual field cases.',
        BACKTEST_DISCLAIMER,
        ZERO_MONTH_NOTE,
        f'{prov["n_real"]} of {prov["n_total"]} records are real field anchors; '
        f'{prov["n_synth"]} are generated observations.',
        f'{facts["n_zero_months"]} of {facts["n_months"]} months '
        f'({facts["zero_pct"]}%) carry no record and are zero-filled.',
        'Forecast uncertainty increases with the horizon; the 24, 36 and 60-month '
        'views are progressively more speculative than the 12-month default.',
        'Field-outcome validation has not been performed. No projection here has '
        'been compared against verified future field results.',
        'The projection is crop-level. Pest-specific projections remain '
        'exploratory and are not part of an approved forecast version.',
        'Historical records are not geo-tagged at barangay level, so no '
        'barangay-level forecast is produced.',
    ]
    for w in readiness.get('warnings', []):
        items.append(w['text'])
    if champion and champion.get('available') and not champion.get('beats_baseline'):
        items.append('The recommended method does not outperform the Seasonal '
                     'Naive baseline (MASE >= 1.0), so the projection carries no '
                     'demonstrated advantage over repeating last year.')
    if backtest.get('available'):
        for key, r in backtest['results'].items():
            if r['failed_folds']:
                items.append(f'{r["label"]} failed {r["failed_folds"]} of '
                             f'{r["n_folds"]} backtest folds.')
    return items
