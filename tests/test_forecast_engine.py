"""Forecast engine: readiness, candidates, metrics, champion selection.

Covers required cases 1-9 and 19. Pure statistics — no Flask, no database, no
real dataset file is read (every series is a synthetic fixture).
"""
import numpy as np
import pandas as pd
import pytest

from src import forecasting as F


# ── 1-3. Readiness ────────────────────────────────────────────────────────────

def _readiness(s, n_real=50, n_total=500, path=__file__):
    facts = F.series_facts(s)
    prov = {'n_real': n_real, 'n_synth': n_total - n_real, 'n_total': n_total}
    return F.assess_readiness('Rice', s, facts, prov, dataset_path=path,
                              dataset_fingerprint='abc123def456')


def test_readiness_passes_for_a_valid_crop_level_series(series_good):
    """CASE 1: a healthy 60-month series is cleared for backtesting."""
    rd = _readiness(series_good)
    assert rd['can_backtest'] is True
    assert rd['status'] in (F.READY, F.READY_WARN)
    assert rd['checks_passed'] == rd['checks_total']
    assert all(c['ok'] for c in rd['checks'] if c['blocking'])


def test_readiness_fails_below_24_months(series_short):
    """CASE 2: fewer than 24 monthly periods is Insufficient History."""
    rd = _readiness(series_short)
    assert rd['status'] == F.INSUFFICIENT
    assert rd['can_backtest'] is False
    failed = [c['key'] for c in rd['checks'] if not c['ok']]
    assert 'min_months' in failed
    assert 'No synthetic observations were generated' in rd['reason']


def test_readiness_warns_when_real_records_are_very_limited(series_good):
    """CASE 3: a series dominated by generated rows is Ready WITH WARNINGS."""
    rd = _readiness(series_good, n_real=2, n_total=2153)
    assert rd['status'] == F.READY_WARN
    assert rd['can_backtest'] is True
    keys = {w['key'] for w in rd['warnings']}
    assert 'few_real' in keys
    assert 'mostly_generated' in keys


def test_readiness_flags_sparse_series(series_sparse):
    """A long-but-empty series fails on active months, not on length."""
    rd = _readiness(series_sparse)
    assert rd['can_backtest'] is False
    failed = [c['key'] for c in rd['checks'] if not c['ok']]
    assert 'min_active' in failed and 'min_months' not in failed


def test_readiness_reports_zero_month_meaning(series_sparse):
    """The zero-filled disclosure must never claim absence of pest activity."""
    rd = _readiness(series_sparse)
    assert 'does not prove that no pest activity occurred' in rd['zero_month_note']


# ── 4-6. Candidate backtesting ────────────────────────────────────────────────

@pytest.fixture
def backtest(series_good):
    design = F.design_backtest(len(series_good))
    assert design['feasible']
    return F.run_backtest(series_good, design)


def test_seasonal_naive_backtest_produces_valid_output(backtest):
    """CASE 4."""
    r = backtest['results']['seasonal_naive']
    assert r['valid_folds'] == r['n_folds'] and r['failed_folds'] == 0
    m = r['metrics']
    for key in ('mae', 'rmse', 'smape', 'mase'):
        assert m[key] is not None and np.isfinite(m[key]) and m[key] >= 0


def test_linear_trend_backtest_produces_valid_output(backtest):
    """CASE 5."""
    r = backtest['results']['linear_trend']
    assert r['valid_folds'] == r['n_folds'] and r['failed_folds'] == 0
    m = r['metrics']
    assert m['mase'] is not None and np.isfinite(m['mase'])
    assert 0.0 <= m['coverage95'] <= 1.0


def test_sarima_failure_does_not_crash_the_comparison(series_good, monkeypatch):
    """CASE 6: one candidate blowing up must not cost the others their results."""
    def boom(self, s):
        raise RuntimeError('simulated SARIMA convergence failure')
    monkeypatch.setattr(F.Sarima, 'fit', boom)

    design = F.design_backtest(len(series_good))
    bt = F.run_backtest(series_good, design)

    assert bt['available'] is True
    sar = bt['results']['sarima']
    assert sar['failed_folds'] == sar['n_folds']
    assert sar['valid_folds'] == 0
    assert 'simulated SARIMA convergence failure' in sar['folds'][0]['error']
    # The other two are unaffected.
    for key in ('seasonal_naive', 'linear_trend'):
        assert bt['results'][key]['valid_folds'] == bt['results'][key]['n_folds']
    # And a champion is still selectable.
    champ = F.recommend_champion(bt)
    assert champ['available'] is True
    assert champ['champion'] != 'sarima'
    assert any(e['key'] == 'sarima' for e in champ['excluded'])


def test_every_candidate_produces_ordered_intervals(series_good):
    for key, cand in F.CANDIDATES.items():
        fitted = cand.fit(series_good)
        idx = pd.date_range('2024-01-01', periods=12, freq='MS')
        fc = cand.predict(fitted, 12, index=idx)
        assert len(fc.point) == 12, key
        assert np.all(np.isfinite(fc.point)), key
        if cand.supports_intervals:
            assert np.all(fc.lo95 <= fc.lo80 + 1e-9), key
            assert np.all(fc.lo80 <= fc.point + 1e-9), key
            assert np.all(fc.point <= fc.hi80 + 1e-9), key
            assert np.all(fc.hi80 <= fc.hi95 + 1e-9), key


# ── 7-8. Metrics ──────────────────────────────────────────────────────────────

def test_smape_handles_zero_actuals_safely():
    """CASE 7: zero months must not divide by zero or explode."""
    assert F.smape([0, 0, 0], [0, 0, 0]) == 0.0          # both zero == perfect
    assert F.smape([0], [5]) == 200.0                     # the symmetric maximum
    assert np.isfinite(F.smape([0, 4, 0, 9], [0, 3, 2, 8]))
    assert F.smape([0, 10], [0, 10]) == 0.0


def test_mase_uses_seasonal_naive_as_the_baseline():
    """CASE 8: the denominator is the in-sample seasonal difference of TRAIN."""
    rng = np.random.default_rng(7)
    train = np.concatenate([np.arange(12, dtype=float),
                            np.arange(12, dtype=float) + rng.normal(0, 2, 12),
                            np.arange(12, dtype=float) + rng.normal(0, 2, 12)])
    actual = np.arange(12, dtype=float)

    denom = float(np.mean(np.abs(train[12:] - train[:-12])))
    pred = actual + 1.0
    expected = float(np.mean(np.abs(actual - pred))) / denom
    assert F.mase(actual, pred, train) == pytest.approx(expected)

    # A perfect forecast scores 0; the baseline itself scores about 1.
    assert F.mase(actual, actual, train) == pytest.approx(0.0)


def test_mase_returns_none_when_the_baseline_is_degenerate():
    """A perfectly seasonal training window has a zero denominator: exclude the
    fold rather than reporting an infinite or zero score."""
    train = np.tile(np.arange(12, dtype=float), 4)
    assert F.mase(np.arange(12, dtype=float), np.arange(12, dtype=float) + 1,
                  train) is None


def test_mase_denominator_never_uses_the_validation_window(series_good):
    """No leakage: scores computed on train-only vs train+valid must differ."""
    train = series_good.values[:36]
    valid = series_good.values[36:48]
    pred = valid + 1.5
    on_train = F.mase(valid, pred, train)
    on_all = F.mase(valid, pred, series_good.values[:48])
    assert on_train is not None and on_all is not None
    assert on_train != pytest.approx(on_all)


# ── 9. Champion selection ─────────────────────────────────────────────────────

def test_candidate_recommendation_is_deterministic(backtest):
    """CASE 9: identical inputs always yield an identical recommendation."""
    runs = [F.recommend_champion(backtest) for _ in range(5)]
    assert len({r['champion'] for r in runs}) == 1
    assert len({r['reason'] for r in runs}) == 1
    assert len({r['confidence'] for r in runs}) == 1
    assert len({tuple(x['key'] for x in r['ranking']) for r in runs}) == 1


def test_champion_prefers_lower_mase(backtest):
    champ = F.recommend_champion(backtest)
    ranking = champ['ranking']
    assert ranking[0]['key'] == champ['champion']
    assert all(ranking[i]['mase'] <= ranking[i + 1]['mase'] + 1e-6
               for i in range(len(ranking) - 1))


def test_champion_falls_back_to_baseline_when_nothing_beats_it(backtest):
    """If no candidate scores below 1.0 the baseline is retained and the
    recommendation is labelled Marginal rather than dressed up."""
    faked = {'available': True, 'design': backtest['design'],
             'results': {}, 'primary_metric': 'MASE'}
    for key, r in backtest['results'].items():
        clone = dict(r)
        clone['metrics'] = dict(r['metrics'])
        clone['metrics']['mase'] = 1.4 if key != 'seasonal_naive' else 1.2
        faked['results'][key] = clone
    champ = F.recommend_champion(faked)
    assert champ['champion'] == 'seasonal_naive'
    assert champ['beats_baseline'] is False
    assert champ['confidence'] == 'Marginal'
    assert 'does NOT beat the Seasonal Naive baseline' in champ['reason']


def test_champion_never_auto_activates(backtest):
    champ = F.recommend_champion(backtest)
    assert champ['auto_activate'] is False
    assert 'not active until an administrator approves' in champ['approval_note']


def test_primary_metric_is_mase_with_the_panel_explanation(backtest):
    champ = F.recommend_champion(backtest)
    assert champ['primary_metric'] == 'MASE'
    assert 'below 1.0' in champ['primary_metric_explanation']
    assert 'Seasonal Naive' in champ['primary_metric_explanation']
    # Supporting metrics are still reported.
    for key in ('mae', 'rmse', 'smape', 'coverage80', 'coverage95'):
        assert key in champ['metrics']


# ── Backtest design ───────────────────────────────────────────────────────────

def test_backtest_design_defaults_to_twelve_month_windows(series_good):
    d = F.design_backtest(len(series_good))
    assert d['feasible'] and d['horizon'] == 12 and d['step'] == 12
    assert d['min_train'] == 24 and d['n_folds'] >= 3
    for fold in d['folds']:
        assert fold['valid_end'] - fold['valid_start'] == 12
        assert fold['train_months'] >= 24


def test_backtest_config_is_validated_server_side():
    _, errors = F.validate_backtest_config({'min_train': 5})
    assert errors and 'outside the allowed range' in errors[0]
    _, errors = F.validate_backtest_config({'horizon': 'twelve'})
    assert errors and 'not a whole number' in errors[0]
    _, errors = F.validate_backtest_config({'min_folds': 9, 'max_folds': 3})
    assert errors and 'cannot exceed' in errors[0]
    clean, errors = F.validate_backtest_config({'horizon': 6, 'step': 6})
    assert not errors and clean['horizon'] == 6


def test_backtest_design_refuses_impossible_configurations():
    d = F.design_backtest(20)
    assert d['feasible'] is False and d['reason']


# ── 19. Forecast output validity ──────────────────────────────────────────────

def test_forecast_output_contains_no_nan_infinity_or_negative_display(series_good):
    """CASE 19."""
    for key in F.CANDIDATES:
        final = F.final_fit(series_good, key, horizon=60)
        v = F.validate_forecast(final, series_good, dataset_fingerprint='abc')
        assert v['passed'], f'{key}: {v["problems"]}'
        assert all(x is not None and np.isfinite(x) for x in final['point_raw'])
        assert all(x >= 0 for x in final['point'])
        parsed = pd.to_datetime(pd.Series(final['dates']))
        assert len(parsed) == 60
        assert parsed.iloc[0] == series_good.index[-1] + pd.offsets.MonthBegin(1)


def test_negative_estimates_are_clipped_for_display_but_kept_raw():
    """The documented non-negative DISPLAY rule must not destroy the raw value."""
    idx = pd.date_range('2019-01-01', periods=48, freq='MS')
    # A steep downward trend drives the linear projection below zero.
    s = pd.Series(np.linspace(40, 1, 48), index=idx)
    s.index.freq = 'MS'
    final = F.final_fit(s, 'linear_trend', horizon=60)
    assert final['negative_clipped'] > 0, 'expected some negative raw estimates'
    assert min(final['point']) == 0.0
    assert min(final['point_raw']) < 0
    v = F.validate_forecast(final, s, dataset_fingerprint='abc')
    assert v['passed']


def test_horizon_views_are_exact_prefixes(series_good):
    """Switching the displayed horizon must never change near-term numbers."""
    long_fit = F.final_fit(series_good, 'linear_trend', horizon=60)
    short_fit = F.final_fit(series_good, 'linear_trend', horizon=12)
    assert long_fit['point'][:12] == short_fit['point']
    assert long_fit['dates'][:12] == short_fit['dates']


def test_annual_rollup_always_carries_a_range(series_good):
    final = F.final_fit(series_good, 'linear_trend', horizon=24)
    rows = F.annual_rollup(final, 24)
    assert rows
    for r in rows:
        assert r['range_label'] and '–' in r['range_label']
        assert r['range_low'] <= r['total'] <= r['range_high']
        assert 'quadrature' in r['range_basis']


def test_scouting_calendar_is_monitoring_guidance_only(series_good):
    final = F.final_fit(series_good, 'linear_trend', horizon=12)
    rows = F.scouting_calendar(final, series_good, 12)
    assert len(rows) == 12
    banned = ('pesticide', 'insecticide', 'fungicide', 'spray', 'dosage',
              'guaranteed', 'will occur')
    for r in rows:
        low = r['action'].lower()
        assert not any(w in low for w in banned), r['action']
        assert r['direction'] in ('Peak', 'Moderate', 'Low')


def test_real_anchor_only_composition_is_refused_when_too_thin():
    """'Real official anchors only' must decline rather than fabricate."""
    records = [{'year': 2020, 'month': 6, 'is_real': 1},
               {'year': 2022, 'month': 7, 'is_real': 1},
               {'year': 2019, 'month': 3, 'is_real': 0}]
    s = F.build_series_from_records(records, composition='real')
    facts = F.series_facts(s)
    rd = F.assess_readiness('Rice', s, facts, {'n_real': 2, 'n_synth': 1, 'n_total': 3},
                            dataset_path=__file__, dataset_fingerprint='x',
                            composition='real')
    assert rd['can_backtest'] is False
    assert rd['status'] == F.INSUFFICIENT


def test_target_wording_never_claims_outbreaks():
    for text in (F.TARGET_LABEL, F.TARGET_DISCLAIMER, F.BACKTEST_DISCLAIMER):
        low = text.lower()
        assert 'confirmed outbreak' not in low or 'not a forecast' in low \
            or 'does not' in low or 'not constitute' in low
    assert 'does not constitute field validation' in F.BACKTEST_DISCLAIMER
    assert F.TARGET_LABEL == 'Projected Monthly Observation Frequency'
