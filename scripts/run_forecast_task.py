"""
run_forecast_task.py
--------------------
CLI dispatcher for the Forecast Model Management admin page.

Mirrors scripts/run_admin_task.py: it is executed in a background subprocess by
app/forecast_ops.py, prints the ``[Forecast] ...`` markers the live console keys
on, and writes a complete versioned artifact package to disk.

It deliberately does NOT touch the database. The parent thread inserts the
forecast_versions row only AFTER these artifacts have been written and verified,
which is what makes "a failed run can never remove the last working active
version" a structural property rather than a cleanup routine.

It also never loads, trains or writes a pest/severity classifier — no file under
models/*.pkl is opened.

Usage:
  python scripts/run_forecast_task.py <track> <out_dir> [--composition all]
                                      [--min-train 24] [--horizon 12]
                                      [--step 12] [--max-folds 10]
                                      [--forecast-horizon 60]
                                      [--validate-only]
"""
import argparse
import json
import os
import sys
import traceback
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'src'))


def log(msg):
    """Every line the live admin console parses goes through here."""
    print(msg, flush=True)


def _json_safe(obj):
    """Recursively drop non-JSON-serialisable values (e.g. a fitted estimator)."""
    import numpy as np
    if isinstance(obj, dict):
        return {k: _json_safe(v) for k, v in obj.items() if k != 'model'}
    if isinstance(obj, (list, tuple)):
        return [_json_safe(v) for v in obj]
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating,)):
        val = float(obj)
        return val if val == val and abs(val) != float('inf') else None
    if isinstance(obj, np.ndarray):
        return _json_safe(obj.tolist())
    if isinstance(obj, float):
        return obj if obj == obj and abs(obj) != float('inf') else None
    return obj


def write_json(path, payload):
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(_json_safe(payload), f, indent=2, ensure_ascii=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('track')
    ap.add_argument('out_dir')
    ap.add_argument('--composition', default='all')
    ap.add_argument('--min-train', type=int, default=None)
    ap.add_argument('--horizon', type=int, default=None)
    ap.add_argument('--step', type=int, default=None)
    ap.add_argument('--max-folds', type=int, default=None)
    ap.add_argument('--min-folds', type=int, default=None)
    ap.add_argument('--forecast-horizon', type=int, default=None)
    ap.add_argument('--validate-only', action='store_true')
    ap.add_argument('--created-by', default='system')
    args = ap.parse_args()

    from src import forecasting as F
    from src import analytics

    if args.track not in F.FORECAST_TRACKS:
        log(f'[Forecast] ERROR unknown track: {args.track}')
        sys.exit(2)
    crop = F.FORECAST_TRACKS[args.track]
    out = args.out_dir
    os.makedirs(out, exist_ok=True)

    log(f'[Forecast] Starting run for track "{args.track}" (crop: {crop})')
    log(f'[Forecast] Engine version {F.ENGINE_VERSION}')
    log(f'[Forecast] Artifact directory: {out}')

    # ── Stage 1: load the managed dataset and build the monthly series ───────
    log('[Forecast] Loading managed dataset')
    dataset_path = analytics.CROP_TRAINING_CSV.get(crop)
    dataset_fp = F.file_fingerprint(dataset_path)
    provenance = analytics.crop_provenance().get(crop, {})
    log(f'[Forecast] Dataset: {os.path.basename(dataset_path or "?")} '
        f'(fingerprint {dataset_fp})')

    log('[Forecast] Building monthly observation-frequency series')
    s = F.build_series(crop, composition=args.composition)
    facts = F.series_facts(s)
    log(f'[Forecast] Monthly series built: {facts["n_months"]} periods, '
        f'{facts["n_active_months"]} active, {facts["n_zero_months"]} zero-filled')

    if facts['n_months']:
        import pandas as pd
        pd.DataFrame({
            'month': [d.strftime('%Y-%m-01') for d in s.index],
            'observation_count': [int(v) for v in s.values],
            'is_zero_filled': [1 if v == 0 else 0 for v in s.values],
        }).to_csv(os.path.join(out, 'monthly_series.csv'), index=False)
        log('[Forecast] monthly_series.csv saved')

    # ── Stage 2: readiness validation ────────────────────────────────────────
    # The backtest configuration is resolved first: readiness checks that THIS
    # configuration yields a design able to produce a champion.
    cfg = {k: v for k, v in (('min_train', args.min_train),
                             ('horizon', args.horizon),
                             ('step', args.step),
                             ('max_folds', args.max_folds),
                             ('min_folds', args.min_folds)) if v is not None}
    log('[Forecast] Validating forecast readiness')
    readiness = F.assess_readiness(
        crop, s, facts, provenance, dataset_path=dataset_path,
        dataset_fingerprint=dataset_fp, composition=args.composition,
        backtest_cfg=cfg or None)
    write_json(os.path.join(out, 'readiness_report.json'), readiness)
    log(f'[Forecast] Readiness status: {readiness["status"]} '
        f'({readiness["checks_passed"]}/{readiness["checks_total"]} blocking checks, '
        f'{len(readiness["warnings"])} warning(s))')
    log('[Forecast] readiness_report.json saved')

    config = {
        'track': args.track, 'crop': crop, 'composition': args.composition,
        'engine_version': F.ENGINE_VERSION,
        'created_by': args.created_by,
        'generated_at': datetime.now().isoformat(timespec='seconds'),
        'dataset_file': os.path.basename(dataset_path or ''),
        'dataset_fingerprint': dataset_fp,
        'series_fingerprint': F.series_fingerprint(s),
        'target': 'Monthly observation frequency (dataset records per month)',
        'target_label': F.TARGET_LABEL,
        'disclaimer': F.TARGET_DISCLAIMER,
        'backtest_disclaimer': F.BACKTEST_DISCLAIMER,
        'scope': f'All recorded {crop} pests and diseases',
        'validate_only': bool(args.validate_only),
        'requested_backtest': {
            'min_train': args.min_train, 'horizon': args.horizon,
            'step': args.step, 'max_folds': args.max_folds,
            'min_folds': args.min_folds},
        'forecast_horizon': args.forecast_horizon or F.MAX_HORIZON,
    }
    write_json(os.path.join(out, 'forecast_config.json'), config)
    log('[Forecast] forecast_config.json saved')

    if not readiness['can_backtest']:
        log(f'[Forecast] ERROR readiness gate failed: {readiness["reason"]}')
        write_json(os.path.join(out, 'provenance.json'),
                   {'config': config, 'readiness_status': readiness['status'],
                    'stopped_at': 'readiness'})
        sys.exit(3)

    if args.validate_only:
        log('[Forecast] Validate-only run requested — stopping after readiness.')
        log('[Forecast] Task "validate" completed successfully.')
        return

    # ── Stage 3: rolling-origin backtest ─────────────────────────────────────
    log('[Forecast] Designing rolling-origin backtest')
    design = F.design_backtest(facts['n_months'], cfg or None)
    if not design.get('feasible'):
        log(f'[Forecast] ERROR backtest design not feasible: {design.get("reason")}')
        write_json(os.path.join(out, 'backtest_results.json'),
                   {'available': False, 'design': design})
        sys.exit(4)
    log(f'[Forecast] Backtest design: {design["n_folds"]} fold(s), '
        f'{design["horizon"]}-month validation windows, '
        f'{design["min_train"]}-month minimum training window '
        f'(tier: {design["tier"]})')

    log('[Forecast] Running rolling-origin backtest')
    backtest = F.run_backtest(s, design, progress=log)
    write_json(os.path.join(out, 'backtest_results.json'), backtest)
    log('[Forecast] backtest_results.json saved')

    # Candidate comparison CSV
    import csv
    with open(os.path.join(out, 'candidate_comparison.csv'), 'w',
              newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['candidate', 'label', 'family', 'complexity', 'valid_folds',
                    'total_folds', 'failed_folds', 'mase', 'smape_pct', 'mae',
                    'rmse', 'coverage80', 'coverage95', 'avg_fit_seconds',
                    'convergence_warnings'])
        for key, r in backtest['results'].items():
            m = r['metrics']
            w.writerow([key, r['label'], r['family'], r['complexity'],
                        r['valid_folds'], r['n_folds'], r['failed_folds'],
                        '' if m['mase'] is None else round(m['mase'], 6),
                        '' if m['smape'] is None else round(m['smape'], 4),
                        '' if m['mae'] is None else round(m['mae'], 6),
                        '' if m['rmse'] is None else round(m['rmse'], 6),
                        '' if m['coverage80'] is None else round(m['coverage80'], 4),
                        '' if m['coverage95'] is None else round(m['coverage95'], 4),
                        r['avg_fit_seconds'], len(r['convergence_warnings'])])
    log('[Forecast] candidate_comparison.csv saved')

    # ── Stage 4: champion recommendation ─────────────────────────────────────
    log('[Forecast] Selecting recommended champion')
    champion = F.recommend_champion(backtest)
    if not champion.get('available'):
        log(f'[Forecast] ERROR no eligible candidate: {champion.get("reason")}')
        write_json(os.path.join(out, 'forecast_metrics.json'),
                   {'champion': champion, 'backtest_design': design})
        sys.exit(5)
    log(f'[Forecast] Recommended champion: {champion["champion_label"]} '
        f'(MASE {champion["primary_metric_value"]}, '
        f'confidence {champion["confidence"]})')
    log(f'[Forecast] Runner-up: {champion.get("runner_up_label") or "none"}')

    # ── Stage 5: final fit on the complete series ────────────────────────────
    horizon = int(args.forecast_horizon or F.MAX_HORIZON)
    log(f'[Forecast] Fitting {champion["champion_label"]} on the complete series '
        f'and generating a {horizon}-month forecast')
    final = F.final_fit(s, champion['champion'], horizon=horizon)
    log(f'[Forecast] Final fit complete in {final["fit_seconds"]}s '
        f'(converged: {final["converged"]})')

    # Persist the fitted artifact where it is meaningful. Seasonal Naive and
    # Monthly Average are fully described by their forecast output (last year's
    # values / the month averages), so no pickle is written for them.
    if champion['champion'] not in ('seasonal_naive', 'monthly_average'):
        try:
            import joblib
            artifact = ('sarima_model.pkl' if champion['champion'] == 'sarima'
                        else 'linear_model.pkl')
            joblib.dump(final['model'], os.path.join(out, artifact))
            log(f'[Forecast] {artifact} saved')
        except Exception as exc:      # a missing pickle must not fail the run
            log(f'[Forecast] WARNING could not persist fitted artifact: {exc}')

    # ── Stage 6: validation of the forecast output ───────────────────────────
    log('[Forecast] Validating forecast output')
    validation = F.validate_forecast(final, s, dataset_fingerprint=dataset_fp,
                                     expected_fingerprint=dataset_fp)
    write_json(os.path.join(out, 'validation.json'), validation)
    if not validation['passed']:
        log(f'[Forecast] ERROR forecast validation failed: '
            f'{"; ".join(validation["problems"])}')
        sys.exit(6)
    log(f'[Forecast] Forecast validation passed '
        f'({len(validation["checks"])} checks)')

    # ── Stage 7: package ─────────────────────────────────────────────────────
    diagnostics = {
        'candidate_specification': final['diagnostics'].get('specification'),
        'training_period':  f'{facts["start_label"]} – {facts["end_label"]}',
        'training_months':  facts['n_months'],
        'validation_periods': [f'{f["valid_start"]} – {f["valid_end"]}'
                               for f in design['folds']],
        'fold_count':       design['n_folds'],
        'forecast_horizon': horizon,
        'missing_month_treatment': (
            'Calendar months with no record are reindexed to a true zero. '
            + F.ZERO_MONTH_NOTE),
        'convergence_status': ('Converged' if final['converged']
                               else 'Did NOT converge'),
        'convergence_warnings': final['warnings'],
        'residuals':        final['diagnostics'],
        'backtest_metrics': champion['metrics'],
        'interval_coverage': {'p80': champion['metrics'].get('coverage80'),
                              'p95': champion['metrics'].get('coverage95')},
        'dataset_fingerprint': dataset_fp,
        'series_fingerprint':  F.series_fingerprint(s),
        'generated_at':     datetime.now().isoformat(timespec='seconds'),
        'aic_note': ('AIC, where shown, measures in-sample fit with a complexity '
                     'penalty. It is NOT an out-of-sample accuracy metric and was '
                     'not used to select the champion.'),
    }
    write_json(os.path.join(out, 'diagnostics.json'), diagnostics)
    log('[Forecast] diagnostics.json saved')

    limitations = F.build_limitations(readiness, backtest, champion)
    metrics_payload = {
        'primary_metric': F.PRIMARY_METRIC,
        'primary_metric_explanation': F.PRIMARY_METRIC_EXPLANATION,
        'champion': champion,
        'backtest_design': design,
        'per_candidate': {k: r['metrics'] for k, r in backtest['results'].items()},
        'limitations': limitations,
    }
    write_json(os.path.join(out, 'forecast_metrics.json'), metrics_payload)
    log('[Forecast] forecast_metrics.json saved')

    output = {
        'track': args.track, 'crop': crop,
        'scope': config['scope'],
        'composition': args.composition,
        'composition_label': F.COMPOSITION_LABEL[args.composition],
        'method': champion['champion'],
        'method_label': champion['champion_label'],
        'engine_version': F.ENGINE_VERSION,
        'horizon': horizon,
        'default_horizon': F.DEFAULT_HORIZON,
        'approved_horizons': list(F.HORIZONS),
        'target_label': F.TARGET_LABEL,
        'disclaimer': F.TARGET_DISCLAIMER,
        'backtest_disclaimer': F.BACKTEST_DISCLAIMER,
        'forecast': {k: v for k, v in final.items() if k != 'model'},
        'annual': {str(h): F.annual_rollup(final, h) for h in F.HORIZONS if h <= horizon},
        'scouting_calendar': F.scouting_calendar(final, s, F.DEFAULT_HORIZON),
        'readiness': readiness,
        'facts': facts,
        'provenance': readiness['provenance'],
        'limitations': limitations,
        'field_validation': 'Not yet available',
        'generated_at': diagnostics['generated_at'],
    }
    write_json(os.path.join(out, 'forecast_output.json'), output)
    log('[Forecast] forecast_output.json saved')

    write_json(os.path.join(out, 'provenance.json'), {
        'config': config,
        'dataset_file': config['dataset_file'],
        'dataset_fingerprint': dataset_fp,
        'series_fingerprint': config['series_fingerprint'],
        'composition': args.composition,
        'records_used': facts['total_records'],
        'real_anchors': readiness['provenance']['n_real'],
        'generated_observations': readiness['provenance']['n_synth'],
        'monthly_periods': facts['n_months'],
        'active_months': facts['n_active_months'],
        'zero_filled_months': facts['n_zero_months'],
        'coverage': facts['coverage_label'],
        'engine_version': F.ENGINE_VERSION,
        'candidates_evaluated': list(backtest['results'].keys()),
        'selected_method': champion['champion'],
        'generated_at': diagnostics['generated_at'],
        'limitations': limitations,
    })
    log('[Forecast] provenance.json saved')

    log(f'[Forecast] Summary: method={champion["champion"]} '
        f'MASE={champion["primary_metric_value"]} '
        f'folds={design["n_folds"]} horizon={horizon}m '
        f'readiness={readiness["status"]}')
    log('[Forecast] This candidate is NOT active. An administrator must approve '
        'and then activate it.')
    log(f'[Forecast] Task "{args.track}" completed successfully.')


if __name__ == '__main__':
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        log('[Forecast] ERROR unhandled exception:')
        traceback.print_exc()
        sys.exit(1)
