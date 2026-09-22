"""Phase 4 Stage 1: forecast readiness means a champion is actually possible.

THE CONTRADICTION THIS REMOVES
design_backtest used to end its degradation ladder with a 'last_resort' tier
that accepted as few as 2 folds when no tier could reach `min_folds`. But
recommend_champion requires at least `min_folds` VALID folds, so a last-resort
design could never produce a champion. Readiness meanwhile only asked for 24
months. A 36-month Rice table therefore passed readiness ("Ready with
Warnings"), got a 2-fold design, ran every candidate, and failed at the very
end with "No candidate completed enough valid backtest folds" -- every time.

Now there is no tier below `min_folds`, and readiness blocks on the same
design the run will build, with the configuration the run will use.

SANDBOX
Everything here is either pure computation on synthetic in-memory series, or a
real runner subprocess against conftest's sandboxed_rice_table (a tmp copy of
the frozen fixture) writing into conftest's version sandbox. Nothing reads or
writes the live dataset; conftest's live-file guard covers this module.
"""
import math
import os
import time

import numpy as np
import pandas as pd
import pytest

from app import cache_invalidation as ci
from app import forecast_ops as ops
from src import forecasting as F

#: Configurations the design sweep runs over: the defaults plus admin-style
#: overrides that move every term of the ladder.
_CONFIGS = [
    None,
    {'min_folds': 2},
    {'min_folds': 5},
    {'horizon': 6, 'step': 6},
    {'min_train': 36, 'horizon': 12, 'step': 3},
    {'min_train': 12, 'horizon': 1, 'step': 1, 'min_folds': 4},
]


def _series(n):
    """n months, every one active, mildly seasonal. Deterministic."""
    idx = pd.date_range('2015-01-01', periods=n, freq='MS')
    vals = 5 + 3 * np.sin(2 * np.pi * (idx.month - 3) / 12) + np.arange(n) * 0.01
    s = pd.Series(np.round(vals) + 1, index=idx, dtype=float)
    s.index.freq = 'MS'
    return s


def _readiness(s, cfg=None):
    facts = F.series_facts(s)
    prov = {'n_real': 50, 'n_synth': 450, 'n_total': 500}
    return F.assess_readiness('Rice', s, facts, prov, dataset_path=__file__,
                              dataset_fingerprint='abc123def456',
                              backtest_cfg=cfg)


def _required_valid_folds(design):
    """The rule recommend_champion applies, restated independently."""
    return max(design['min_folds'], math.ceil(0.6 * design['n_folds']))


# ── design_backtest ───────────────────────────────────────────────────────────

@pytest.mark.parametrize('cfg', _CONFIGS, ids=repr)
def test_no_design_is_ever_too_small_to_produce_a_champion(cfg):
    """THE GUARD for the removed tier. Every feasible design must have enough
    folds that recommend_champion could accept a candidate completing all of
    them. A last-resort design breaks this at the first n where the ladder
    runs out."""
    for n in range(0, 181):
        d = F.design_backtest(n, cfg)
        if not d['feasible']:
            continue
        assert d['tier'] in ('requested', 'denser_origins', 'shorter_horizon'), (n, d['tier'])
        assert d['n_folds'] >= d['min_folds'], (n, d)
        assert d['n_folds'] >= _required_valid_folds(d), (n, d)


@pytest.mark.parametrize('cfg', _CONFIGS, ids=repr)
def test_min_months_for_backtest_is_the_exact_boundary(cfg):
    needed = F.min_months_for_backtest(cfg)
    assert F.design_backtest(needed, cfg)['feasible'] is True
    below = F.design_backtest(needed - 1, cfg)
    assert below['feasible'] is False
    assert below['months_needed'] == needed
    assert str(needed) in below['reason']


def test_default_boundary_is_42_months_and_36_is_refused():
    """42 = 24 training + 6 validation + 2 further 6-month steps: the shortest
    tier at the default 3 folds. 36 months -- the live Rice table's current
    coverage -- used to get a doomed 2-fold last-resort design."""
    assert F.min_months_for_backtest() == 42
    d = F.design_backtest(36)
    assert d['feasible'] is False and d['n_folds'] == 0
    assert 'folds' not in d
    assert '42 months' in d['reason'] and '3 folds' in d['reason']


def test_invalid_configuration_still_reports_errors_not_a_month_count():
    d = F.design_backtest(120, {'min_train': 5})
    assert d['feasible'] is False and d['errors']
    assert F.min_months_for_backtest({'min_train': 5}) is None


# ── assess_readiness ──────────────────────────────────────────────────────────

def test_readiness_blocks_36_months_as_insufficient_history():
    rd = _readiness(_series(36))
    assert rd['status'] == F.INSUFFICIENT
    assert rd['can_backtest'] is False
    failed = [c['key'] for c in rd['checks'] if not c['ok']]
    assert failed == ['backtest_feasible'], failed
    check = next(c for c in rd['checks'] if c['key'] == 'backtest_feasible')
    assert check['blocking'] is True
    assert '42' in check['detail']
    assert 'No synthetic observations were generated' in rd['reason']


@pytest.mark.parametrize('cfg', _CONFIGS, ids=repr)
def test_readiness_and_the_run_design_cannot_disagree(cfg):
    """For a series that passes every other check, readiness says
    can_backtest exactly when the run's own design is feasible."""
    for n in range(24, 121):
        rd = _readiness(_series(n), cfg)
        feasible = F.design_backtest(n, cfg)['feasible']
        assert rd['can_backtest'] is feasible, (n, rd['status'], rd['reason'])


def test_readiness_uses_the_configuration_it_is_given():
    s = _series(36)
    assert _readiness(s)['can_backtest'] is False
    # min_folds=2 makes 36 months enough (shorter_horizon: 2 folds).
    assert _readiness(s, {'min_folds': 2})['can_backtest'] is True
    # A long series refused by a demanding configuration.
    long_s = _series(132)
    assert _readiness(long_s)['can_backtest'] is True
    assert _readiness(long_s, {'min_train': 120})['can_backtest'] is False


def test_invalid_configuration_is_a_validation_failure_not_short_history():
    rd = _readiness(_series(120), {'min_train': 5})
    assert rd['status'] == F.FAILED
    assert rd['can_backtest'] is False


def test_healthy_long_series_is_still_ready():
    rd = _readiness(_series(60))
    assert rd['can_backtest'] is True
    assert rd['checks_passed'] == rd['checks_total']


# ── The real runner, end to end, against the sandboxed Rice table ─────────────

def _run_and_wait(cfg=None):
    ok, msg = ops.start_backtest('forecast_rice', 'pytest', cfg=cfg)
    assert ok, msg
    start = time.time()
    while ops.get_status()['running'] and time.time() - start < 600:
        time.sleep(0.3)
    return ops.get_status()['last_result']


def _read(version_dir, name):
    with open(os.path.join(version_dir, name), encoding='utf-8') as f:
        return f.read()


def test_36_month_rice_stops_at_readiness_not_at_champion_selection(
        app, sandbox_dir, sandboxed_rice_table):
    """The live failure, reproduced on a sandbox copy: the frozen fixture cut
    to its last 36 months (2022-2024), which is the live table's coverage.
    Before: readiness passed, a 2-fold last-resort backtest ran, and the run
    died at champion selection (exit 5). Now: refused at readiness (exit 3),
    before any backtest."""
    table = str(sandboxed_rice_table)
    live = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        'data', 'processed', 'features.csv')
    assert os.path.abspath(table) != os.path.abspath(live)   # before any write
    df = pd.read_csv(table)
    df[df['Year'] >= 2022].to_csv(table, index=False)
    ci.clear_analytics_caches()

    result = _run_and_wait()
    vdir = result['version_dir']
    assert os.path.commonpath([vdir, str(sandbox_dir)]) == str(sandbox_dir)
    assert result['status'] == 'Failed'
    assert 'exit code 3' in result['detail'], result['detail']
    log = _read(vdir, 'run.log')
    assert 'Monthly series built: 36 periods' in log
    assert 'readiness gate failed' in log
    assert 'Running rolling-origin backtest' not in log
    assert 'last_resort' not in log
    assert not os.path.exists(os.path.join(vdir, 'backtest_results.json'))
    assert result['version_id'] is None


def test_the_runner_checks_readiness_with_the_requested_configuration(
        app, sandbox_dir, sandboxed_rice_table):
    """132 months pass readiness at the defaults but not at min_train=120
    (needs 138). If the runner judged readiness at the defaults instead, the
    run would get past readiness and die at the design stage (exit 4)."""
    result = _run_and_wait({'min_train': 120})
    vdir = result['version_dir']
    assert os.path.commonpath([vdir, str(sandbox_dir)]) == str(sandbox_dir)
    assert result['status'] == 'Failed'
    assert 'exit code 3' in result['detail'], result['detail']
    assert 'Monthly series built: 132 periods' in _read(vdir, 'run.log')


def test_composition_view_does_not_call_36_months_forecastable(
        app, sandboxed_rice_table):
    """The admin page's Composition section computed "forecastable" from the
    24-month floor alone, so it would still have shown the 36-month table as
    forecastable while readiness refused it."""
    from app import forecast_sections as sections
    table = str(sandboxed_rice_table)
    live = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        'data', 'processed', 'features.csv')
    assert os.path.abspath(table) != os.path.abspath(live)   # before any write

    # Sandbox proof first: the frozen fixture has 132 months (2014-2024). The
    # live table does not, so reading it would fail here, before any write.
    full = sections._s4_composition('forecast_rice', None, None)
    full_all = next(v for v in full['views'] if v['composition'] == 'all')
    assert full_all['n_months'] == 132, full_all
    assert full_all['forecastable'] is True

    df = pd.read_csv(table)
    df[df['Year'] >= 2022].to_csv(table, index=False)
    ci.clear_analytics_caches()
    cut = sections._s4_composition('forecast_rice', None, None)
    view = next(v for v in cut['views'] if v['composition'] == 'all')
    assert view['n_months'] == 36
    assert view['forecastable'] is False
