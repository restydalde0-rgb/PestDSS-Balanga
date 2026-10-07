"""Active approved forecast — the public read path for Trends & Forecast.

Deliberately small and dependency-light: app/routes.py imports THIS module and
not app/forecast_ops.py, so the public analytics page never pulls in the job
machinery, the subprocess module, or any write path.

Contract: get_active_package(crop) returns a ready-to-render dict, or None. It
never raises — a missing, unparseable or half-written package degrades to None
and the caller falls back to the existing live exploratory path, so the page
cannot break because a forecast version went wrong.
"""
import json
import os
import sqlite3
import threading

from app import DB_PATH
# src.paths is standard-library only and does no I/O at import time, so it does
# not compromise this module's deliberately dependency-light contract.
from src import paths as P

_lock = threading.Lock()
_cache = {}          # crop -> {'key': (...), 'payload': {...}}


def invalidate(crop=None):
    """Drop cached packages. Called on activation, restore and dataset change."""
    with _lock:
        if crop is None:
            _cache.clear()
        else:
            _cache.pop(crop, None)


def _track_for(crop):
    from src import forecasting as F
    return F.CROP_TRACK.get(crop)


def _active_row(track):
    try:
        conn = sqlite3.connect(DB_PATH, timeout=10)
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT * FROM forecast_versions WHERE track = ? AND active = 1",
            (track,)).fetchone()
        conn.close()
        return dict(row) if row else None
    except sqlite3.Error:
        return None


def _dataset_fingerprint(track):
    try:
        from app import datasets as ds
        from src import forecasting as F
        return ds.fingerprint(F.TRACK_DATASET.get(track))
    except Exception:
        return None


def _crop_has_data(crop):
    from app import datasets as ds
    meta = ds.DATASETS.get(str(crop or '').lower())
    return bool(meta) and os.path.exists(meta['path'])


def get_active_package(crop, horizon=None):
    """The active approved forecast package for a crop, or None.

    Cached on (version id, version label, forecast_output.json mtime): the id
    catches activation and restore, the mtime catches a regenerated or edited
    artifact. The database lookup itself is one indexed SELECT per call, so the
    cache only avoids re-parsing and re-shaping the JSON.

    A package whose dataset fingerprint no longer matches the file on disk is
    still returned, flagged `stale`. That is deliberate and required: the
    previously approved forecast stays live after a dataset change, and the page
    discloses that it came from the previous approved dataset version.
    """
    track = _track_for(crop)
    if not track:
        return None
    if not _crop_has_data(crop):
        # One dataset: a crop with no rows in it has nothing active -- not even
        # a forecast left over from before (the import clears it, and this
        # keeps every page saying so even if a leftover were still on record).
        return None
    row = _active_row(track)
    if not row:
        return None

    archive = row.get('archive_dir')
    if not archive:
        return None
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    # Normalises the stored separator before resolving: archive_dir is written
    # with the HOST's separator, so a row created on Windows would not resolve
    # on a Linux host and this function would return None — the approved MASE
    # panel would silently read as "no active version". See src/paths.py.
    vdir = P.resolve_versioned_dir(
        base, archive, os.path.join(base, 'models', 'versions'))
    if not vdir:
        return None
    out_path = os.path.join(vdir, 'forecast_output.json')
    if not os.path.exists(out_path):
        return None

    try:
        key = (row['id'], row['version_label'], os.path.getmtime(out_path))
    except OSError:
        return None
    with _lock:
        hit = _cache.get(crop)
        if hit and hit['key'] == key:
            return _slice(hit['payload'], horizon)

    try:
        with open(out_path, 'r', encoding='utf-8') as f:
            payload = json.load(f)
    except (OSError, ValueError):
        return None

    from src import forecasting as F
    current_fp = _dataset_fingerprint(track)
    match = F.dataset_match_state(current_fp, row.get('dataset_fingerprint'))

    built = _build(row, payload, current_fp, match)
    with _lock:
        _cache[crop] = {'key': key, 'payload': built}
    return _slice(built, horizon)


def _build(row, payload, current_fp, match):
    """Shape the stored artifact into what the page needs.

    ``match`` is a forecasting.DATASET_MATCH_* tri-state. ``stale`` stays a
    boolean for the templates and JS that already consume it, but it is now
    "not confirmed current" rather than "confirmed different": an unverified
    fingerprint warns instead of silently reading as Current.
    """
    from src import forecasting as F
    fc = payload.get('forecast') or {}
    facts = payload.get('facts') or {}
    prov = payload.get('provenance') or {}
    stale = match != F.DATASET_MATCH_CURRENT
    return {
        'available': True,
        'source': 'approved_package',
        'crop': payload.get('crop'),
        'track': row['track'],
        'scope': payload.get('scope'),
        'composition': payload.get('composition'),
        'composition_label': payload.get('composition_label'),

        # Identity / provenance strip
        'version_label': row['version_label'],
        'method': row['champion_method'],
        'method_label': payload.get('method_label'),
        'engine_version': row.get('engine_version'),
        'approved_by': row.get('approved_by'),
        'approved_at': row.get('approved_at'),
        'activated_at': row.get('activated_at'),
        'dataset_file': row.get('dataset_file'),
        'dataset_fingerprint': row.get('dataset_fingerprint'),
        'current_fingerprint': current_fp,
        'dataset_match': match,
        'dataset_status': F.DATASET_MATCH_LABEL[match],
        'stale': stale,
        'stale_notice': (
            'Dataset updated — forecast revalidation required. Historical charts '
            'use the latest dataset. The statistical projection below was '
            'generated using the previous approved forecast version.'
            if match == F.DATASET_MATCH_CHANGED else
            'Dataset unavailable — the managed dataset backing this forecast '
            'could not be read, so it cannot be confirmed as the one this '
            'forecast was approved against. The projection below still comes '
            'from the last approved forecast version.'
            if match == F.DATASET_MATCH_UNVERIFIED else None),

        # Validation strip
        'backtest_folds': row.get('n_valid_folds'),
        'primary_metric': row.get('primary_metric') or 'MASE',
        'primary_metric_value': row.get('primary_metric_value'),
        'primary_metric_explanation': F.PRIMARY_METRIC_EXPLANATION,
        'mae': row.get('mae'), 'rmse': row.get('rmse'),
        'smape': row.get('smape'), 'mase': row.get('mase'),
        'coverage80': row.get('coverage80'), 'coverage95': row.get('coverage95'),
        'confidence': row.get('confidence'),
        'validation_status': row.get('validation_status'),
        'readiness_status': row.get('readiness_status'),
        'historical_backtesting': 'Completed',
        'field_validation': 'Not yet available',

        # Readiness summary for the compact user-facing card
        'readiness_summary': {
            'crop': payload.get('crop'),
            'scope': payload.get('scope'),
            'coverage': facts.get('coverage_label'),
            'n_months': facts.get('n_months'),
            'n_active_months': facts.get('n_active_months'),
            'n_zero_months': facts.get('n_zero_months'),
            'records_used': facts.get('total_records'),
            'n_real': prov.get('n_real'),
            'n_generated': prov.get('n_synth'),
            'status': ('Active with limitations' if row.get('readiness_status')
                       == F.READY_WARN else 'Active'),
            'field_validation': 'Not yet available',
        },

        # The forecast itself
        'horizon': fc.get('horizon'),
        'default_horizon': payload.get('default_horizon') or F.DEFAULT_HORIZON,
        'approved_horizons': payload.get('approved_horizons') or list(F.HORIZONS),
        'hist_labels': fc.get('hist_labels') or [],
        'hist_values': fc.get('hist_values') or [],
        'labels': fc.get('labels') or [],
        'dates': fc.get('dates') or [],
        'point': fc.get('point') or [],
        'lo80': fc.get('lo80'), 'hi80': fc.get('hi80'),
        'lo95': fc.get('lo95'), 'hi95': fc.get('hi95'),
        'supports_intervals': fc.get('supports_intervals'),
        'display_rule': fc.get('display_rule'),
        'annual': payload.get('annual') or {},
        'scouting_calendar': payload.get('scouting_calendar') or [],

        # Wording that must never drift
        'target_label': F.TARGET_LABEL,
        'disclaimer': F.TARGET_DISCLAIMER,
        'backtest_disclaimer': F.BACKTEST_DISCLAIMER,
        'zero_month_note': F.ZERO_MONTH_NOTE,
        'limitations': payload.get('limitations') or [],
        'generated_at': payload.get('generated_at'),
    }


def _slice(built, horizon):
    """Return the package truncated to `horizon` months.

    The final fit always runs at the maximum horizon and the h-step forecast is
    a strict prefix for every registered candidate family, so a shorter view is
    an exact slice — switching the displayed horizon can never change the
    near-term numbers.
    """
    from src import forecasting as F
    if not horizon:
        horizon = built.get('default_horizon') or F.DEFAULT_HORIZON
    try:
        horizon = int(horizon)
    except (TypeError, ValueError):
        horizon = F.DEFAULT_HORIZON
    if horizon not in (built.get('approved_horizons') or list(F.HORIZONS)):
        horizon = built.get('default_horizon') or F.DEFAULT_HORIZON
    full = built.get('horizon') or horizon
    horizon = min(horizon, full)

    out = dict(built)
    for key in ('labels', 'dates', 'point', 'lo80', 'hi80', 'lo95', 'hi95'):
        val = built.get(key)
        out[key] = val[:horizon] if isinstance(val, list) else val
    out['view_horizon'] = horizon
    out['annual_view'] = (built.get('annual') or {}).get(str(horizon)) or []
    # The panel's own copy now explains the widening bands directly under the
    # chart, so this second, weaker restatement was removed rather than left to
    # say the same thing twice. Sole consumer was the analytics dashboard's
    # #fcpkg-uncertainty line; no export, admin view or test reads this key.
    return out


def _num(v):
    """Coerce to a finite float, or None. Never raises."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if f != f or f in (float('inf'), float('-inf')):
        return None
    return f


def _horizon_window(pkg, horizon):
    """Projected total / likely range / peak month for the first `horizon` months.

    Every figure is read straight out of the stored package or is an exact sum of
    stored values — nothing is re-modelled and no new statistic is invented. The
    likely range prefers the annual rollup the artifact already carries (built by
    forecasting.annual_rollup via quadrature of the monthly standard errors); it
    only falls back to summing bounds when the 12-month window straddles two
    calendar years, and says so.
    """
    point = [v for v in (pkg.get('point') or [])[:horizon]]
    total = None
    nums = [_num(v) for v in point]
    nums = [v for v in nums if v is not None]
    if nums:
        total = round(sum(nums), 1)

    peak_month, peak_value = None, None
    if nums:
        idx = nums.index(max(nums))
        labels = pkg.get('labels') or []
        peak_month = labels[idx] if idx < len(labels) else None
        peak_value = round(nums[idx], 1)

    annual = pkg.get('annual_view') or []
    range_label, range_basis = None, None
    if len(annual) == 1:
        row = annual[0] or {}
        range_label = row.get('range_label')
        range_basis = row.get('range_basis')
        if row.get('peak_month'):
            peak_month = row.get('peak_month')
            peak_value = _num(row.get('peak_value'))
    elif len(annual) > 1:
        lows = [_num((r or {}).get('range_low')) for r in annual]
        highs = [_num((r or {}).get('range_high')) for r in annual]
        if all(v is not None for v in lows) and all(v is not None for v in highs):
            range_label = '%s–%s' % (int(round(sum(lows))), int(round(sum(highs))))
            range_basis = ('combined across two partial calendar years '
                           '(conservative — wider than a single-year interval)')
    return {'projected_total': total, 'peak_month': peak_month,
            'peak_value': peak_value, 'range_label': range_label,
            'range_basis': range_basis, 'n_months_shown': len(point)}


def comparison_summary(horizon=12):
    """Per-crop approved-forecast comparison cards for Crop = "All Crops".

    Read-only and additive: it composes get_active_package() per crop and
    projects out only what a compact card needs. Raw observation counts from the
    three crop datasets are NEVER combined — each crop keeps its own dataset,
    historical period, method and version, which is exactly why the page shows
    three cards instead of one merged forecast.

    Never raises: a crop whose package is missing or unreadable degrades to
    {'available': False}.
    """
    from src import forecasting as F
    out = {}
    for track, crop in F.FORECAST_TRACKS.items():
        try:
            pkg = get_active_package(crop, horizon=horizon)
        except Exception:
            pkg = None
        if not pkg or not pkg.get('available'):
            no_data = not _crop_has_data(crop)
            out[crop] = {'crop': crop, 'track': track, 'available': False,
                         'no_data': no_data,
                         'state': 'No data' if no_data else 'No approved forecast'}
            continue
        win = _horizon_window(pkg, pkg.get('view_horizon') or horizon)
        rs = pkg.get('readiness_summary') or {}
        out[crop] = {
            'crop': crop,
            'track': track,
            'available': True,
            'state': F.DATASET_MATCH_STATE.get(
                pkg.get('dataset_match'), 'Dataset Unverified'),
            'method': pkg.get('method_label') or pkg.get('method'),
            'version_label': pkg.get('version_label'),
            'view_horizon': pkg.get('view_horizon'),
            'projected_total': win['projected_total'],
            'range_label': win['range_label'],
            'range_basis': win['range_basis'],
            'peak_month': win['peak_month'],
            'peak_value': win['peak_value'],
            'primary_metric': pkg.get('primary_metric') or 'MASE',
            'primary_metric_value': pkg.get('primary_metric_value'),
            'mase': pkg.get('mase'),
            'dataset_status': pkg.get('dataset_status'),
            'stale': pkg.get('stale'),
            'coverage': rs.get('coverage'),
            'n_months': rs.get('n_months'),
            'validation_status': pkg.get('validation_status'),
            'backtest_folds': pkg.get('backtest_folds'),
        }
    return out


def active_summary():
    """One-line status per crop, for the admin link strip and the page header."""
    from src import forecasting as F
    out = {}
    for track, crop in F.FORECAST_TRACKS.items():
        row = _active_row(track)
        if not row:
            out[crop] = {'available': False, 'state': 'No Approved Forecast'}
            continue
        current_fp = _dataset_fingerprint(track)
        match = F.dataset_match_state(current_fp, row.get('dataset_fingerprint'))
        out[crop] = {
            'available': True,
            'version_label': row['version_label'],
            'method': row['champion_method'],
            'dataset_match': match,
            'state': F.DATASET_MATCH_STATE[match],
        }
    return out
