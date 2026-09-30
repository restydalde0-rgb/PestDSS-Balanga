"""Forecast facts — read-only section builder.

The Forecast Model Management page this was written for was folded into
Dataset Management; dataset_page() below is what that page renders now.

Mirrors app/model_analysis.py: one _sNN_*() function per numbered section of the
admin page, each returning a JSON-serialisable dict, assembled by build(track).

STRICTLY READ-ONLY. It composes what app/forecast_ops.py and src/forecasting.py
already produced (registry rows + versioned artifacts) and computes nothing that
would change state. It never fits a model, never writes the database, and never
touches a pest/severity classifier.
"""
import csv
import io
import json
import os
from datetime import datetime

from app import forecast_ops as ops

#: (anchor, number, icon, title) — the section registry. The template renders
#: shells from this list and the JavaScript fills them by anchor, so adding a
#: section means adding one tuple here and one renderer in the JS.
ORDER = [
    ('dataset',     1,  'bi-database',          'Forecast Dataset Status'),
    ('series',      2,  'bi-calendar3',         'Monthly-Series Preparation'),
    ('readiness',   3,  'bi-clipboard-check',   'Forecast Readiness'),
    ('composition', 4,  'bi-pie-chart',         'Data Composition and Provenance'),
    ('candidates',  5,  'bi-sliders',           'Candidate Model Configuration'),
    ('backtest_cfg', 6, 'bi-arrow-repeat',      'Rolling Backtest Configuration'),
    ('console',     7,  'bi-terminal',          'Live Run Console'),
    # Its content now reaches Dataset Management through dataset_page()
    # (the Forecast Model Management page was folded in there).
    ('last_not_produced', 8, 'bi-exclamation-octagon', 'Latest Run Not Produced'),
    ('comparison',  9,  'bi-bar-chart-line',    'Candidate Comparison'),
    ('diagnostics', 10, 'bi-activity',          'Forecast Diagnostics'),
    ('champion',    11, 'bi-trophy',            'Recommended Champion'),
    ('approval',    12, 'bi-shield-check',      'Approval and Activation'),
    ('active',      13, 'bi-broadcast',         'Active Forecast Summary'),
    ('history',     14, 'bi-clock-history',     'Version History and Restore'),
    ('limitations', 15, 'bi-exclamation-triangle', 'Limitations'),
]

#: Stable anchor of the "latest run that did not produce a forecast" section.
LAST_NOT_PRODUCED_ANCHOR = 'last_not_produced'

#: Sections open by default. Everything else starts collapsed (progressive
#: disclosure) — advanced configuration and raw diagnostics stay out of the way.
DEFAULT_OPEN = ('dataset', 'readiness', 'champion', 'active')

EXPORT_KINDS = ('readiness', 'comparison', 'backtest', 'diagnostics',
                'active_summary', 'package')


def _fmt_pct(v, dp=1):
    return None if v is None else round(float(v) * 100.0, dp)


def _candidate_version(track):
    """The most recent version row, active or not — what the page reviews."""
    return ops.latest_version(track)


# ── Sections ──────────────────────────────────────────────────────────────────

def _s1_dataset(track, latest, active, status):
    from src import forecasting as F
    from src import analytics
    crop = ops.track_crop(track)
    key = ops.dataset_key(track)
    prov = analytics.crop_provenance().get(crop, {})
    path = analytics.CROP_TRAINING_CSV.get(crop)
    current_fp = ops.current_dataset_fingerprint(track)
    active_fp = (active or {}).get('dataset_fingerprint')
    return {
        'available': True,
        'crop': crop, 'track': track, 'dataset_key': key,
        'dataset_file': os.path.basename(path or ''),
        'dataset_exists': bool(path and os.path.exists(path)),
        'dataset_rows': prov.get('n_total'),
        'dataset_fingerprint': current_fp,
        'active_fingerprint': active_fp,
        # Already tri-state (None = could not compare); routed through the
        # shared helper so it cannot drift from the other call sites.
        'dataset_match': F.dataset_match_state(current_fp, active_fp),
        'fingerprint_match': (None if not (current_fp and active_fp)
                              else current_fp == active_fp),
        'state': status['state'], 'state_tone': status['tone'],
        'state_detail': status['detail'],
        'scope': f'All recorded {crop} pests and diseases',
        'target': F.TARGET_LABEL,
        'target_note': F.TARGET_DISCLAIMER,
        'modified': (datetime.fromtimestamp(os.path.getmtime(path))
                     .strftime('%b %d, %Y %I:%M %p')
                     if path and os.path.exists(path) else None),
        'next_action': _next_action(status['state']),
    }


def _next_action(state):
    return {
        ops.S_NONE: 'Run Validate Forecast Dataset, then Fit & Backtest Candidates.',
        ops.S_NEEDS_REVALIDATION: ('The dataset changed. Re-validate and re-run '
                                   'Fit & Backtest, then approve and activate the '
                                   'new candidate.'),
        ops.S_DATASET_UNVERIFIED: ('The managed dataset could not be matched against '
                                   'this forecast. Restore the dataset file, then '
                                   're-validate and re-run Fit & Backtest.'),
        ops.S_AWAITING_APPROVAL: 'Review the candidate results, then Approve Recommended Model.',
        ops.S_CANDIDATE_READY: 'Approved. Use Activate Selected Model to put it live.',
        ops.S_ACTIVE: 'Nothing to do — the approved forecast is live.',
        ops.S_BACKTEST_FAILED: 'Review the run log, correct the issue, and re-run.',
        ops.S_ACTIVATION_FAILED: ('Activation was refused. The previous forecast is '
                                  'still live; re-run Fit & Backtest.'),
    }.get(state, 'Review the sections below.')


def _s2_series(track, latest):
    from src import forecasting as F
    crop = ops.track_crop(track)
    try:
        s = F.build_series(crop)
        facts = F.series_facts(s)
        points = [{'month': d.strftime('%Y-%m'), 'value': int(v)}
                  for d, v in zip(s.index, s.values)]
    except Exception as exc:
        return {'available': False, 'reason': f'Could not build the series: {exc}'}
    by_month = {}
    for d, v in zip(s.index, s.values):
        by_month.setdefault(d.month, []).append(float(v))
    return {
        'available': True,
        'facts': facts,
        'series': points,
        'seasonal_profile': [
            {'month': F.MONTH_ABBR[m],
             'mean': round(sum(by_month.get(m, [0])) / max(len(by_month.get(m, [1])), 1), 2)}
            for m in range(1, 13)],
        'zero_note': F.ZERO_MONTH_NOTE,
        'method': ('Records are grouped by year and month, counted, then '
                   'reindexed onto a complete month-start calendar. Calendar '
                   'months with no record become a true zero.'),
        'series_fingerprint': F.series_fingerprint(s),
        'artifact': 'monthly_series.csv',
    }


def _s3_readiness(track, latest):
    rd = ops.validate_dataset(track, write_audit=False)
    if not rd.get('available'):
        return {'available': False, 'reason': rd.get('reason', 'Unavailable.')}
    return {
        'available': True,
        'status': rd['status'], 'reason': rd['reason'],
        'can_backtest': rd['can_backtest'],
        'checks': rd['checks'],
        'checks_passed': rd['checks_passed'], 'checks_total': rd['checks_total'],
        'warnings': rd['warnings'],
        'facts': rd['facts'], 'scope': rd['scope'],
        'composition_label': rd['composition_label'],
        'dataset_fingerprint': rd['dataset_fingerprint'],
        'series_fingerprint': rd['series_fingerprint'],
        'field_validation': rd['field_validation'],
        'design_preview': rd.get('design_preview'),
        'recorded_status': (latest or {}).get('readiness_status'),
    }


def _s4_composition(track, latest, active):
    from src import forecasting as F
    from src import analytics
    crop = ops.track_crop(track)
    prov = analytics.crop_provenance().get(crop, {})
    views = []
    for comp in F.COMPOSITIONS:
        try:
            s = F.build_series(crop, composition=comp)
            facts = F.series_facts(s)
            usable = (facts['n_months'] >= F.MIN_MONTHS
                      and facts['n_active_months'] >= F.MIN_ACTIVE_MONTHS
                      and facts['n_months'] >= F.min_months_for_backtest())
        except Exception:
            facts, usable = F.series_facts(None), False
        views.append({
            'composition': comp, 'label': F.COMPOSITION_LABEL[comp],
            'n_months': facts['n_months'],
            'n_active_months': facts['n_active_months'],
            'total_records': facts['total_records'],
            'coverage': facts['coverage_label'],
            'forecastable': usable,
            'note': (None if usable else
                     'Forecast unavailable: insufficient field-confirmed '
                     'observation history.' if comp == 'real' else
                     'Insufficient history for a statistically meaningful '
                     'projection.'),
        })
    return {
        'available': True,
        'n_real': prov.get('n_real'), 'n_synth': prov.get('n_synth'),
        'n_total': prov.get('n_total'),
        'real_pct': (round(100.0 * (prov.get('n_real') or 0)
                           / max(prov.get('n_total') or 1, 1), 2)),
        'year_range': prov.get('year_range'),
        'views': views,
        'active_composition': (active or {}).get('composition'),
        'note': ('Real anchors are field-confirmed records from the official '
                 'outbreak dataset. Generated observations are the rule-labelled '
                 'augmentation used to make the series modellable. No real '
                 'observation is ever fabricated or interpolated.'),
    }


def _s5_candidates(track, latest):
    from src import forecasting as F
    return {
        'available': True,
        'candidates': F.list_candidates(),
        'baseline': 'seasonal_naive',
        'extensible_note': ('New methods (Exponential Smoothing, Poisson, '
                            'Negative Binomial) register through the same '
                            'interface; no page or database change is required.'),
        'evaluated': [c['key'] for c in ((latest or {}).get('candidates') or [])],
    }


def _s6_backtest_cfg(track, latest):
    from src import forecasting as F
    crop = ops.track_crop(track)
    try:
        s = F.build_series(crop)
        n = F.series_facts(s)['n_months']
    except Exception:
        n = 0
    return {
        'available': True,
        'defaults': F.DEFAULT_BACKTEST,
        'bounds': {k: {'min': lo, 'max': hi}
                   for k, (lo, hi) in F.BACKTEST_BOUNDS.items()},
        'preview': F.design_backtest(n) if n else None,
        'recorded': (latest or {}).get('backtest_design'),
        'scheme_note': ('Expanding-window rolling origin. The training window '
                        'grows by one step each fold; each fold forecasts the '
                        'next validation window and is scored against the '
                        'actual recorded monthly frequencies.'),
        'validation_note': ('All values are validated server-side against the '
                            'bounds above. A configuration that could not '
                            'produce enough valid folds is rejected with a '
                            'reason, never silently adjusted.'),
    }


def _s7_console(track, latest):
    job = ops.get_status()
    return {
        'available': True,
        'running': bool(job.get('running') and job.get('track') == track),
        'job': {k: v for k, v in job.items() if k != 'log_tail'},
        'last_result': job.get('last_result'),
        'log_available': bool((latest or {}).get('run_log_path')),
        'note': ('The console streams the real run log. A run writes a new '
                 'version directory and never overwrites an existing one.'),
    }


#: Where a run that produced nothing stopped, in plain language.
_STAGE_TEXT = {
    'readiness':         'Stopped at the readiness check, before any backtest ran.',
    'backtest_design':   'Stopped before backtesting: no feasible backtest design.',
    'champion':          'The backtest ran, but no forecasting method qualified.',
    'output_validation': 'A forecast was fitted, but its output failed validation.',
    'crash':             'The forecast run crashed with an unexpected error.',
    'app_side':          ('The forecast run finished, but the application could '
                          'not verify or register its result.'),
    'runner':            'The forecast runner stopped with an error.',
    'launch':            'The forecast run could not be started.',
}


def _last_not_produced(track):
    """Latest forecast run for this track that did NOT produce a forecast,
    and why. Read-only: reads pipeline_runs, never forecast_versions."""
    from app import pipeline_runs as pr
    run = pr.latest(ops.DB_PATH, pr.SYSTEM_FORECAST, track,
                    outcomes=(pr.OUTCOME_NOT_PRODUCED, pr.OUTCOME_FAILED))
    if run is None:
        return {'available': True, 'run': None,
                'note': ('No forecast run for this track has ended without '
                         'producing a forecast.')}
    newest = pr.latest(ops.DB_PATH, pr.SYSTEM_FORECAST, track)
    later_success = (newest if newest and newest['id'] > run['id']
                     and newest['outcome'] == pr.OUTCOME_SUCCEEDED else None)
    not_produced = run['outcome'] == pr.OUTCOME_NOT_PRODUCED
    details = run.get('details') or {}
    return {
        'available': True,
        'run': {
            'id': run['id'],
            'outcome': run['outcome'],
            'outcome_label': 'Not produced' if not_produced else 'Failed',
            'tone': 'warning' if not_produced else 'danger',
            'stage': run.get('stage'),
            'stage_text': _STAGE_TEXT.get(run.get('stage'),
                                          'The run did not produce a forecast.'),
            'reason': run.get('reason'),
            'failed_checks': details.get('failed_checks') or [],
            'excluded': details.get('excluded') or [],
            'problems': details.get('problems') or [],
            'exit_code': run.get('exit_code'),
            'run_label': run.get('run_label'),
            'trigger': run.get('run_trigger'),
            'started_by': run.get('started_by'),
            'started_at': run.get('started_at'),
            'finished_at': run.get('finished_at'),
        },
        'later_success': ({'run_label': later_success.get('run_label'),
                           'finished_at': later_success.get('finished_at')}
                          if later_success else None),
        'note': ('A run that does not produce a forecast leaves the active '
                 'forecast exactly as it was. Not produced (amber) means the '
                 'data could not support a forecast; Failed (red) means a '
                 'genuine error.'),
    }


def _s8_comparison(track, latest):
    if not latest:
        return {'available': False,
                'reason': 'No backtest has been run for this track yet.'}
    metrics = latest.get('metrics') or {}
    champ = metrics.get('champion') or {}
    rows = champ.get('ranking') or []
    if not rows:
        rows = [{'key': c['key'], 'label': c.get('label'),
                 'mase': (c.get('metrics') or {}).get('mase'),
                 'smape': (c.get('metrics') or {}).get('smape'),
                 'mae': (c.get('metrics') or {}).get('mae'),
                 'rmse': (c.get('metrics') or {}).get('rmse'),
                 'coverage80': (c.get('metrics') or {}).get('coverage80'),
                 'coverage95': (c.get('metrics') or {}).get('coverage95'),
                 'valid_folds': c.get('valid_folds'),
                 'failed_folds': c.get('failed_folds')}
                for c in (latest.get('candidates') or [])]
    return {
        'available': bool(rows),
        'version_label': latest['version_label'],
        'primary_metric': latest.get('primary_metric') or 'MASE',
        'primary_metric_explanation': champ.get('primary_metric_explanation'),
        'rows': rows,
        'excluded': champ.get('excluded') or [],
        'required_folds': champ.get('required_folds'),
        'design': latest.get('backtest_design'),
        'per_candidate_detail': latest.get('candidates') or [],
        'artifact': 'candidate_comparison.csv',
    }


def _s9_diagnostics(track, latest):
    if not latest:
        return {'available': False, 'reason': 'No backtest has been run yet.'}
    diag = latest.get('diagnostics') or {}
    return {
        'available': bool(diag),
        'version_label': latest['version_label'],
        'diagnostics': diag,
        'validation': latest.get('validation') or {},
        'aic_note': diag.get('aic_note'),
        'artifact': 'diagnostics.json',
    }


def _s10_champion(track, latest):
    if not latest:
        return {'available': False,
                'reason': 'No candidate has been fitted for this track yet.'}
    metrics = latest.get('metrics') or {}
    champ = metrics.get('champion') or {}
    if not champ:
        return {'available': False, 'reason': 'No champion was recorded.'}
    return {
        'available': True,
        'version_label': latest['version_label'],
        'champion': champ.get('champion'),
        'champion_label': champ.get('champion_label'),
        'reason': champ.get('reason'),
        'runner_up': champ.get('runner_up_label') or champ.get('runner_up'),
        'delta_text': champ.get('delta_text'),
        'delta_mase': champ.get('delta_mase'),
        'confidence': champ.get('confidence'),
        'confidence_reasons': champ.get('confidence_reasons') or [],
        'beats_baseline': champ.get('beats_baseline'),
        'primary_metric': champ.get('primary_metric'),
        'primary_metric_value': champ.get('primary_metric_value'),
        'primary_metric_explanation': champ.get('primary_metric_explanation'),
        'metrics': champ.get('metrics') or {},
        'coverage80_pct': _fmt_pct((champ.get('metrics') or {}).get('coverage80')),
        'coverage95_pct': _fmt_pct((champ.get('metrics') or {}).get('coverage95')),
        'tie_rule_fired': champ.get('tie_rule_fired'),
        'approval_note': champ.get('approval_note'),
        'auto_activate': False,
    }


def _s11_approval(track, latest, active, status):
    pending = None
    if latest and not latest['active']:
        pending = {
            'id': latest['id'], 'version_label': latest['version_label'],
            'approval_status': latest['approval_status'],
            'activation_status': latest['activation_status'],
            'validation_status': latest['validation_status'],
            'champion_method': latest['champion_method'],
            'primary_metric_value': latest['primary_metric_value'],
            'approved_by': latest['approved_by'],
            'approved_at': latest['approved_at'],
            'failure_reason': latest['failure_reason'],
            'can_approve': latest['approval_status'] == 'draft',
            'can_activate': (latest['approval_status'] == 'approved'
                             and not latest['active']),
        }
    return {
        'available': True,
        'state': status['state'], 'state_tone': status['tone'],
        'pending': pending,
        'active': ({'id': active['id'], 'version_label': active['version_label'],
                    'champion_method': active['champion_method'],
                    'activated_by': active['activated_by'],
                    'activated_at': active['activated_at']} if active else None),
        'workflow': [
            {'step': 1, 'label': 'Validate Forecast Dataset',
             'done': bool(latest)},
            {'step': 2, 'label': 'Fit & Backtest Candidates',
             'done': bool(latest)},
            {'step': 3, 'label': 'Review Candidate Results',
             'done': bool(latest and latest['approval_status'] != 'draft')},
            {'step': 4, 'label': 'Approve and Activate',
             'done': bool(active)},
        ],
        'rules': [
            'Fitting a candidate never activates it.',
            'Only an approved candidate can be activated.',
            'Activation re-verifies the package before switching the pointer.',
            'A failed activation retains the previously active forecast.',
            'Every approval, activation and restore writes an audit entry.',
        ],
    }


def _s12_active(track, active):
    if not active:
        return {'available': False,
                'reason': 'No approved forecast is active for this crop. The '
                          'Trends & Forecast page shows an exploratory '
                          'projection instead.'}
    payload = ops.read_artifact_json(active, 'forecast_output.json') or {}
    fc = payload.get('forecast') or {}
    from src import forecasting as F
    current_fp = ops.current_dataset_fingerprint(track)
    match = F.dataset_match_state(current_fp, active.get('dataset_fingerprint'))
    stale = match != F.DATASET_MATCH_CURRENT
    return {
        'available': True,
        'version_label': active['version_label'],
        'method': active['champion_method'],
        'method_label': payload.get('method_label'),
        'engine_version': active['engine_version'],
        'created_at': active['created_at'], 'created_by': active['created_by'],
        'approved_by': active['approved_by'], 'approved_at': active['approved_at'],
        'activated_by': active['activated_by'], 'activated_at': active['activated_at'],
        'dataset_file': active['dataset_file'],
        'dataset_fingerprint': active['dataset_fingerprint'],
        'current_fingerprint': current_fp,
        'dataset_match': match,
        'stale': stale,
        'series_fingerprint': active['series_fingerprint'],
        'coverage': f"{active['series_start']} – {active['series_end']}",
        'n_months': active['n_months'], 'n_active_months': active['n_active_months'],
        'n_zero_months': active['n_zero_months'],
        'n_real': active['n_real'], 'n_generated': active['n_generated'],
        'n_valid_folds': active['n_valid_folds'],
        'primary_metric': active['primary_metric'],
        'primary_metric_value': active['primary_metric_value'],
        'mae': active['mae'], 'rmse': active['rmse'],
        'smape': active['smape'], 'mase': active['mase'],
        'coverage80_pct': _fmt_pct(active['coverage80']),
        'coverage95_pct': _fmt_pct(active['coverage95']),
        'confidence': active['confidence'],
        'horizon_months': active['horizon_months'],
        'forecast_start': active['forecast_start'], 'forecast_end': active['forecast_end'],
        'validation_status': active['validation_status'],
        'readiness_status': active['readiness_status'],
        'field_validation': 'Not yet available',
        'default_horizon': payload.get('default_horizon'),
        'annual': (payload.get('annual') or {}).get('12'),
        'preview': [{'label': l, 'point': p}
                    for l, p in zip((fc.get('labels') or [])[:12],
                                    (fc.get('point') or [])[:12])],
    }


def _s13_history(track):
    versions = ops.list_versions(track, limit=50)
    rows = []
    for v in versions:
        vdir = ops.version_dir(v)
        rows.append({
            'id': v['id'], 'version_label': v['version_label'],
            'created_at': v['created_at'], 'created_by': v['created_by'],
            'method': v['champion_method'],
            'primary_metric_value': v['primary_metric_value'],
            'n_valid_folds': v['n_valid_folds'],
            'readiness_status': v['readiness_status'],
            'validation_status': v['validation_status'],
            'approval_status': v['approval_status'],
            'activation_status': v['activation_status'],
            'active': bool(v['active']),
            'dataset_fingerprint': v['dataset_fingerprint'],
            'artifacts_present': bool(vdir and os.path.isdir(vdir)),
            'can_restore': bool(v['approval_status'] == 'approved'
                                and not v['active']
                                and vdir and os.path.isdir(vdir)),
        })
    return {
        'available': bool(rows), 'rows': rows, 'count': len(rows),
        'reason': (None if rows else
                   'No forecast versions have been created for this track yet.'),
        'note': ('Restoring a version re-verifies its package and then switches '
                 'the active pointer. No artifact is copied or overwritten.'),
    }


def _s14_limitations(track, latest, active):
    from src import forecasting as F
    items = []
    src_version = active or latest
    if src_version:
        items = src_version.get('limitations') or []
    if not items:
        items = [
            'The forecast target is monthly OBSERVATION FREQUENCY (records per '
            'month in the project dataset). It is not a count of confirmed '
            'outbreaks, affected hectares, or actual field cases.',
            F.BACKTEST_DISCLAIMER,
            F.ZERO_MONTH_NOTE,
        ]
    return {
        'available': True,
        'items': items,
        'defense_statement': F.BACKTEST_DISCLAIMER,
        'target_disclaimer': F.TARGET_DISCLAIMER,
        'source_version': (src_version or {}).get('version_label'),
        'field_validation': 'Not yet available',
    }


# ── Assembly ──────────────────────────────────────────────────────────────────

def build(track):
    """All 15 sections for one forecast track."""
    if not ops.valid_track(track):
        return None
    latest = _candidate_version(track)
    active = ops.active_version(track)
    status = ops.forecast_status(track)

    sections = {}
    builders = {
        'dataset':      lambda: _s1_dataset(track, latest, active, status),
        'series':       lambda: _s2_series(track, latest),
        'readiness':    lambda: _s3_readiness(track, latest),
        'composition':  lambda: _s4_composition(track, latest, active),
        'candidates':   lambda: _s5_candidates(track, latest),
        'backtest_cfg': lambda: _s6_backtest_cfg(track, latest),
        'console':      lambda: _s7_console(track, latest),
        'last_not_produced': lambda: _last_not_produced(track),
        'comparison':   lambda: _s8_comparison(track, latest),
        'diagnostics':  lambda: _s9_diagnostics(track, latest),
        'champion':     lambda: _s10_champion(track, latest),
        'approval':     lambda: _s11_approval(track, latest, active, status),
        'active':       lambda: _s12_active(track, active),
        'history':      lambda: _s13_history(track),
        'limitations':  lambda: _s14_limitations(track, latest, active),
    }
    for anchor, fn in builders.items():
        # One failing section must never blank the whole page.
        try:
            sections[anchor] = fn()
        except Exception as exc:
            sections[anchor] = {'available': False,
                                'reason': f'{type(exc).__name__}: {exc}'}

    return {
        'exists': True, 'track': track, 'crop': ops.track_crop(track),
        'state': status['state'], 'state_tone': status['tone'],
        'state_detail': status['detail'],
        'latest_version_id': (latest or {}).get('id'),
        'active_version_id': (active or {}).get('id'),
        'sections': sections,
        'generated_at': datetime.now().strftime('%b %d, %Y %I:%M:%S %p'),
    }


# ── Dataset Management's Forecasts section ────────────────────────────────────
#
# Forecast Model Management was removed at the administrator's request and the
# three things kept from it moved into Dataset Management: each crop's live
# forecast, the reason when a crop's data produced none, and the version
# history with rollback. Built from the same builders the page used
# (_s12_active, _last_not_produced), so the numbers cannot drift from them.

def _why_none(track):
    """The newest run's reason for producing no forecast, or None.

    Only when the NEWEST run did not produce one: an older refusal followed by
    a success is history, not the current state of the crop.
    """
    from app import pipeline_runs as pr
    newest = pr.latest(ops.DB_PATH, pr.SYSTEM_FORECAST, track)
    if not newest or newest.get('outcome') == pr.OUTCOME_SUCCEEDED:
        return None
    run = (_last_not_produced(track) or {}).get('run')
    if not run:
        return None
    checks = [c.get('detail') or c.get('label')
              for c in run.get('failed_checks') or []]
    return {'outcome_label': run['outcome_label'], 'tone': run['tone'],
            'text': run.get('reason') or run['stage_text'],
            'checks': [c for c in checks if c],
            'finished_at': run.get('finished_at')}


def dataset_page():
    """{'crops': [...], 'history': [...]} for the Forecasts section.

    Never raises: a crop whose forecast facts cannot be read says so, and the
    rest of Dataset Management still renders.
    """
    crops, history = [], []
    order = ('forecast_rice', 'forecast_mango', 'forecast_eggplant')
    tracks = [t for t in order if t in ops.TRACKS] + sorted(
        t for t in ops.TRACKS if t not in order)
    for track in tracks:
        crop = ops.track_crop(track)
        quality = None
        try:
            row = ops.active_version(track)
            active = _s12_active(track, row)
            why = _why_none(track)
            error = None
            try:
                from app import forecast_quality
                quality = forecast_quality.for_version(row)
            except Exception:                                   # noqa: BLE001
                quality = None      # the accuracy card is extra; never fatal
        except Exception as exc:                                # noqa: BLE001
            active, why, error = {'available': False}, None, str(exc)
        crops.append({'track': track, 'crop': crop, 'active': active,
                      'why': why, 'error': error, 'quality': quality})
        try:
            for v in ops.list_versions(track, limit=50):
                history.append({
                    'id': v['id'], 'track': track, 'crop': crop,
                    'version_label': v['version_label'],
                    'created_at': v['created_at'],
                    'method': v['champion_method'],
                    'mase': v['primary_metric_value'],
                    'active': bool(v['active']),
                    'approval_status': v['approval_status'],
                    'activation_status': v['activation_status'],
                    'can_restore': ops.restorable(v),
                })
        except Exception:                                       # noqa: BLE001
            pass
    history.sort(key=lambda r: (r['created_at'] or '', r['id']), reverse=True)
    return {'crops': crops, 'history': history}


# ── Exports ───────────────────────────────────────────────────────────────────

def export_report(track, kind):
    """(filename, mimetype, text) or None. Same contract as the other engines."""
    if not ops.valid_track(track) or kind not in EXPORT_KINDS:
        return None
    from src import forecasting as F
    data = build(track)
    if not data:
        return None
    s = data['sections']
    stamp = datetime.now().strftime('%Y%m%d_%H%M')
    crop = data['crop']

    def limitations_block():
        out = ['', '## Limitations and data composition', '']
        for item in (s['limitations'].get('items') or []):
            out.append(f'- {item}')
        out += ['', f'**Defence-safe statement.** {F.BACKTEST_DISCLAIMER}', '']
        return out

    if kind == 'comparison':
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(['# ' + F.TARGET_DISCLAIMER])
        w.writerow(['# ' + F.BACKTEST_DISCLAIMER])
        w.writerow([])
        w.writerow(['candidate', 'label', 'mase', 'smape_pct', 'mae', 'rmse',
                    'coverage80', 'coverage95', 'valid_folds', 'failed_folds'])
        for r in (s['comparison'].get('rows') or []):
            w.writerow([r.get('key'), r.get('label'), r.get('mase'),
                        r.get('smape'), r.get('mae'), r.get('rmse'),
                        r.get('coverage80'), r.get('coverage95'),
                        r.get('valid_folds'), r.get('failed_folds')])
        return (f'{track}_candidate_comparison_{stamp}.csv', 'text/csv', buf.getvalue())

    if kind == 'package':
        payload = {'track': track, 'crop': crop, 'generated_at': data['generated_at'],
                   'state': data['state'], 'sections': s,
                   'target_disclaimer': F.TARGET_DISCLAIMER,
                   'backtest_disclaimer': F.BACKTEST_DISCLAIMER}
        return (f'{track}_forecast_package_{stamp}.json', 'application/json',
                json.dumps(payload, indent=2, ensure_ascii=False, default=str))

    lines = [f'# Forecast Report — {crop} ({track})', '',
             f'**Generated:** {data["generated_at"]}  ',
             f'**Forecast state:** {data["state"]}  ',
             f'**Target:** {F.TARGET_LABEL}  ',
             '', f'> {F.TARGET_DISCLAIMER}', '']

    if kind == 'readiness':
        r = s['readiness']
        lines += ['## Forecast Readiness', '',
                  f'- **Status:** {r.get("status")}',
                  f'- **Reason:** {r.get("reason")}',
                  f'- **Scope:** {r.get("scope")}',
                  f'- **Composition:** {r.get("composition_label")}',
                  f'- **Dataset fingerprint:** {r.get("dataset_fingerprint")}',
                  f'- **Field-validation status:** {r.get("field_validation")}', '',
                  '### Checks', '', '| Check | Result | Detail |', '|---|---|---|']
        for c in (r.get('checks') or []):
            lines.append(f'| {c["label"]} | {"PASS" if c["ok"] else "FAIL"} | {c["detail"]} |')
        lines += ['', '### Warnings', '']
        lines += ([f'- {w["text"]}' for w in (r.get('warnings') or [])]
                  or ['- None.'])

    elif kind == 'backtest':
        c = s['comparison']
        d = c.get('design') or {}
        lines += ['## Rolling-origin backtest', '',
                  f'- **Scheme:** {d.get("scheme")}',
                  f'- **Folds:** {d.get("n_folds")}',
                  f'- **Validation horizon:** {d.get("horizon")} months',
                  f'- **Minimum training window:** {d.get("min_train")} months',
                  f'- **Primary metric:** {c.get("primary_metric")}',
                  '', f'> {c.get("primary_metric_explanation") or ""}', '',
                  '| Candidate | MASE | sMAPE % | MAE | RMSE | 80% cov | 95% cov | Valid folds | Failed |',
                  '|---|---|---|---|---|---|---|---|---|']
        for r in (c.get('rows') or []):
            lines.append(f'| {r.get("label")} | {r.get("mase")} | {r.get("smape")} | '
                         f'{r.get("mae")} | {r.get("rmse")} | {r.get("coverage80")} | '
                         f'{r.get("coverage95")} | {r.get("valid_folds")} | '
                         f'{r.get("failed_folds")} |')
        ch = s['champion']
        if ch.get('available'):
            lines += ['', '## Recommended champion', '',
                      f'- **Method:** {ch.get("champion_label")}',
                      f'- **Reason:** {ch.get("reason")}',
                      f'- **Runner-up:** {ch.get("runner_up")}',
                      f'- **Difference:** {ch.get("delta_text")}',
                      f'- **Confidence:** {ch.get("confidence")}',
                      '', '_The recommendation is not active until an '
                      'administrator approves and activates it._']

    elif kind == 'diagnostics':
        d = s['diagnostics']
        lines += ['## Forecast diagnostics', '']
        if not d.get('available'):
            lines.append(d.get('reason', 'Unavailable.'))
        else:
            for k, v in (d.get('diagnostics') or {}).items():
                lines.append(f'- **{k}:** {v}')

    elif kind == 'active_summary':
        a = s['active']
        lines += ['## Active forecast summary', '']
        if not a.get('available'):
            lines.append(a.get('reason', 'No active forecast.'))
        else:
            for label, key in (('Version', 'version_label'), ('Method', 'method'),
                               ('Coverage', 'coverage'), ('Monthly periods', 'n_months'),
                               ('Active months', 'n_active_months'),
                               ('Zero-filled months', 'n_zero_months'),
                               ('Real anchors', 'n_real'),
                               ('Generated observations', 'n_generated'),
                               ('Rolling folds', 'n_valid_folds'),
                               ('MASE', 'primary_metric_value'), ('sMAPE %', 'smape'),
                               ('MAE', 'mae'), ('RMSE', 'rmse'),
                               ('80% coverage', 'coverage80_pct'),
                               ('95% coverage', 'coverage95_pct'),
                               ('Horizon (months)', 'horizon_months'),
                               ('Validation status', 'validation_status'),
                               ('Field validation', 'field_validation'),
                               ('Approved by', 'approved_by'),
                               ('Activated by', 'activated_by')):
                lines.append(f'- **{label}:** {a.get(key)}')

    lines += limitations_block()
    return (f'{track}_{kind}_{stamp}.md', 'text/markdown', '\n'.join(lines))
