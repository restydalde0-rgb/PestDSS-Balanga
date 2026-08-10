"""
verify_forecast.py
------------------
Thin standalone verification runner for the Forecast Model Lifecycle.

Intended for quick offline checks and defence-day verification, when opening a
browser or remembering pytest flags is inconvenient.

It contains NO testing logic of its own. It delegates to the pytest suite in
tests/ when pytest is installed, and otherwise falls back to calling the same
engine service functions directly for a reduced smoke check — so there is only
ever one definition of correct behaviour.

Usage:
  python scripts/verify_forecast.py            # full suite (or smoke fallback)
  python scripts/verify_forecast.py --smoke    # force the dependency-free path
  python scripts/verify_forecast.py --quiet

Safety: the pytest path inherits tests/conftest.py, which redirects the database
to a temporary file and ABORTS if it ever resolves to the live predictions.db.
The smoke path is strictly read-only — it never opens the database, never fits
into a version directory, and never creates a prediction record.
"""
import argparse
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'src'))

TESTS_DIR = os.path.join(ROOT, 'tests')


def run_pytest(quiet):
    """Delegate to the real suite. Returns the process exit code."""
    args = [sys.executable, '-m', 'pytest', TESTS_DIR,
            '-q' if quiet else '-v', '--no-header']
    print(f'[Verify] Running the pytest suite: {" ".join(args[2:])}\n')
    return subprocess.call(args, cwd=ROOT)


def run_smoke():
    """Dependency-free read-only smoke check over the engine service functions.

    Deliberately minimal — it answers "is the forecasting engine healthy on the
    real datasets right now", not "is every rule correct". The pytest suite is
    the authority on behaviour.
    """
    from src import forecasting as F
    from src import analytics

    failures = []

    def check(label, condition, detail=''):
        ok = bool(condition)
        print(f'  [{"PASS" if ok else "FAIL"}] {label}' + (f' - {detail}' if detail else ''))
        if not ok:
            failures.append(label)
        return ok

    print('[Verify] Smoke check (read-only, no database access)\n')
    print(f'  Engine version: {F.ENGINE_VERSION}')
    print(f'  Candidates registered: '
          f'{", ".join(c["key"] for c in F.list_candidates())}\n')

    check('Seasonal Naive baseline is registered',
          'seasonal_naive' in F.CANDIDATES and F.CANDIDATES['seasonal_naive'].is_baseline)
    check('Primary metric is MASE', F.PRIMARY_METRIC == 'MASE')
    check('sMAPE is zero-safe', F.smape([0, 0], [0, 0]) == 0.0)
    check('Target wording is observation frequency',
          F.TARGET_LABEL == 'Projected Monthly Observation Frequency')
    check('Defence-safe statement is present',
          'does not constitute field validation' in F.BACKTEST_DISCLAIMER)

    for track, crop in F.FORECAST_TRACKS.items():
        # ASCII only: the Windows console defaults to cp1252 and raises
        # UnicodeEncodeError on box-drawing characters.
        print(f'\n  -- {crop} ({track}) --')
        try:
            s = F.build_series(crop)
            facts = F.series_facts(s)
            path = analytics.CROP_TRAINING_CSV.get(crop)
            rd = F.assess_readiness(
                crop, s, facts, analytics.crop_provenance().get(crop, {}),
                dataset_path=path, dataset_fingerprint=F.file_fingerprint(path))
            print(f'     coverage {facts["coverage_label"]} | '
                  f'{facts["n_months"]} months | {facts["n_active_months"]} active | '
                  f'{facts["n_zero_months"]} zero-filled')
            check(f'{crop}: readiness computed', rd['status'], rd['status'])
            if not rd['can_backtest']:
                print(f'     (skipping backtest - {rd["reason"][:70]})')
                continue
            design = F.design_backtest(facts['n_months'])
            check(f'{crop}: backtest design feasible', design.get('feasible'),
                  f'{design.get("n_folds")} folds x {design.get("horizon")} months')
            bt = F.run_backtest(s, design)
            champ = F.recommend_champion(bt)
            check(f'{crop}: champion selected', champ.get('available'),
                  f'{champ.get("champion")} MASE {champ.get("primary_metric_value")}')
            check(f'{crop}: recommendation is deterministic',
                  F.recommend_champion(bt)['champion'] == champ['champion'])
            final = F.final_fit(s, champ['champion'], horizon=F.MAX_HORIZON)
            v = F.validate_forecast(final, s, dataset_fingerprint='smoke')
            check(f'{crop}: forecast output validates', v['passed'],
                  '; '.join(v['problems']) or 'all checks passed')
            check(f'{crop}: no negative displayed counts',
                  all(x is not None and x >= 0 for x in final['point']))
        except Exception as exc:
            check(f'{crop}: engine ran without error', False,
                  f'{type(exc).__name__}: {exc}')

    print('\n' + ('-' * 60))
    if failures:
        print(f'[Verify] {len(failures)} check(s) FAILED:')
        for f in failures:
            print(f'   - {f}')
        return 1
    print('[Verify] All smoke checks passed.')
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--smoke', action='store_true',
                    help='skip pytest and run the dependency-free smoke check')
    ap.add_argument('--quiet', action='store_true', help='less pytest output')
    args = ap.parse_args()

    if not args.smoke:
        try:
            import pytest  # noqa: F401
        except ImportError:
            print('[Verify] pytest is not installed - falling back to the smoke '
                  'check. Install it with: pip install pytest\n')
        else:
            if os.path.isdir(TESTS_DIR):
                sys.exit(run_pytest(args.quiet))
            print(f'[Verify] tests/ not found at {TESTS_DIR} - running the smoke '
                  f'check instead.\n')

    sys.exit(run_smoke())


if __name__ == '__main__':
    main()
