"""How good can a forecast of these records get -- in plain words.

The panel's question: "MAE 3.7, is that low? How can people trust it?" A
forecast error means little without two reference points, and this module
supplies them from the live forecast's own files:

  * LOWEST POSSIBLE monthly error. Pest records arrive by chance, like
    raindrops: even a forecaster who knew each calendar month's true usual
    level exactly would still be off by some amount every month. Treating the
    monthly count as Poisson around its calendar-month average, that
    unavoidable error is E|X - lambda| = 2 e^-lambda lambda^(floor(lambda)+1)
    / floor(lambda)!, averaged over the months of the history. It is an
    ESTIMATE (it assumes the chance part is Poisson), labelled as one.

  * SEASON TOTALS. Chance ups and downs partly cancel over six months, so a
    Wet / Dry season total is steadier than any single month. The totals come
    from the live forecast (forecasting.season_totals) and their tested error
    from the backtest, where the engine scored the same season totals on past
    years it had not seen (forecast versions made before engine 1.1.0 have no
    season scores; the page says so).

READ-ONLY. Nothing here fits, trains or writes.
"""
import math

import numpy as np
import pandas as pd

TRACKS = {'Rice': 'forecast_rice', 'Mango': 'forecast_mango',
          'Eggplant': 'forecast_eggplant'}


def poisson_mad(lam):
    """Mean absolute deviation of a Poisson(lam) count from lam."""
    lam = float(lam)
    if lam <= 0:
        return 0.0
    k = math.floor(lam)
    return 2.0 * math.exp(-lam + (k + 1) * math.log(lam) - math.lgamma(k + 1))


def lowest_possible_mae(dates, values):
    """Unavoidable monthly error for this history, or None if too short."""
    if not dates or not values or len(dates) != len(values) or len(values) < 24:
        return None
    s = pd.Series(np.asarray(values, dtype=float), index=pd.DatetimeIndex(dates))
    lam = s.groupby(s.index.month).transform('mean')
    return float(np.mean([poisson_mad(v) for v in lam.values]))


def _series(fc):
    return fc.get('hist_dates') or [], fc.get('hist_values') or []


def season_forecasts(fc, years=None):
    """Wet / Dry totals of the live forecast, each season complete in it."""
    from src import forecasting as F
    dates = fc.get('dates') or []
    point = fc.get('point_raw') or fc.get('point') or []
    lo = fc.get('lo80_raw') or fc.get('lo80')
    hi = fc.get('hi80')
    if not dates or len(point) != len(dates):
        return []
    if lo is not None and hi is not None and not (len(lo) == len(hi) == len(dates)):
        lo = hi = None
    rows = F.season_totals(pd.DatetimeIndex(dates), point, lo, hi)
    if years is not None:
        rows = [r for r in rows if r['year'] in years]
    return rows


def season_test(backtest, method):
    """The champion's backtested season scores, or None (older versions)."""
    try:
        m = backtest['results'][method]['metrics']
    except (KeyError, TypeError):
        return None
    if not m.get('season_n') or m.get('season_mae') is None:
        return None
    mean = m.get('season_mean_actual') or 0
    held = m.get('season_coverage80')
    n = int(m['season_n'])
    return {'n': n, 'mae': m['season_mae'], 'mean_actual': mean,
            'pct': int(round(100.0 * m['season_mae'] / mean)) if mean else None,
            'coverage80': held,
            'held': int(round(held * n)) if held is not None else None}


def for_version(version, track=None):
    """Everything the page shows for one live forecast version, or None."""
    from app import forecast_ops as ops
    if not version:
        return None
    payload = ops.read_artifact_json(version, 'forecast_output.json') or {}
    fc = payload.get('forecast') or {}
    if not fc:
        return None
    dates, values = _series(fc)
    floor = lowest_possible_mae(dates, values)
    mae = version.get('mae')
    backtest = ops.read_artifact_json(version, 'backtest_results.json') or {}
    seasons = season_forecasts(fc)
    return {
        'method_label': payload.get('method_label') or version.get('champion_method'),
        'mae': mae,
        'floor': floor,
        'above_floor': (mae - floor) if (mae is not None and floor is not None) else None,
        'hist_mean': float(np.mean(values)) if values else None,
        'season_test': season_test(backtest, version.get('champion_method')),
        'seasons': seasons[:4],
    }


def for_crop(crop):
    """for_version() for a crop's live forecast; None when there is none."""
    from app import forecast_ops as ops
    try:
        return for_version(ops.active_version(TRACKS[crop]))
    except Exception:                                           # noqa: BLE001
        return None
