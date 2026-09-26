"""pipeline_runs -- one durable row for every classifier-training and forecast run.

WHY A SEPARATE TABLE
model_versions and forecast_versions are registries of things that EXIST: a
row there is a package a page can review, approve or activate. Both keep the
rule "a failed run leaves no registry row", and nothing that reads them should
ever have to learn to skip failures. So a run that produced nothing had
nowhere durable to go: its reason sat inside a run folder no page pointed at,
and the audit log carried only an exit code. This table is where every run's
outcome lives, success or not, without either registry changing.

SHAPE
Created with CREATE TABLE IF NOT EXISTS, every column nullable, no CHECK
constraint -- the same decision as forecast_versions (see app/__init__.py):
enum values are validated here in Python, so a new outcome or system is a
one-line change and never a table rebuild.

RECORDING NEVER BREAKS A RUN
The run workers call record_safely() (classifier) and
record_forecast_run_safely() (forecast). Both swallow every exception and
report it on stderr, exactly as db.log_action does for the audit log. A run
that trained or forecast correctly must not be turned into a stuck job or a
false failure because its bookkeeping row could not be written. It also
creates the table if it is missing, so a database that predates this table --
or a test's minimal registry -- does not lose the row either.

REASONS ARE READ, NOT REBUILT
forecast_failure() takes a failed forecast's reason from the structured file
the runner wrote at the point it stopped, word for word. Only where no such
file exists (a crash, or a failure on the app side after the runner exited) is
the reason taken from the traceback or the app's own detail text.
"""
import json
import os
import sqlite3
import sys
import time
from datetime import datetime

SYSTEM_CLASSIFIER = 'classifier'
SYSTEM_FORECAST = 'forecast'
SYSTEMS = frozenset((SYSTEM_CLASSIFIER, SYSTEM_FORECAST))

#: A package was produced (a candidate staged, or a forecast draft registered).
OUTCOME_SUCCEEDED = 'succeeded'
#: The data honestly could not support a forecast: readiness refused it, no
#: feasible backtest design, or no candidate qualified. Amber, not red.
OUTCOME_NOT_PRODUCED = 'not_produced'
#: The classifier readiness gate refused to start training.
OUTCOME_BLOCKED = 'blocked'
#: A genuine fault: a crash, invalid output, a verification or registry error.
OUTCOME_FAILED = 'failed'
OUTCOMES = frozenset((OUTCOME_SUCCEEDED, OUTCOME_NOT_PRODUCED,
                      OUTCOME_BLOCKED, OUTCOME_FAILED))

TRIGGER_MANUAL = 'manual'
TRIGGER_UPLOAD = 'upload'
#: A dataset restore handed its lock to training, exactly as an import does.
TRIGGER_RESTORE = 'restore'
#: "Retrain now" on a dataset card, after its records were edited.
TRIGGER_RETRAIN = 'retrain'
TRIGGERS = frozenset((TRIGGER_MANUAL, TRIGGER_UPLOAD, TRIGGER_RESTORE,
                      TRIGGER_RETRAIN))

DDL = """
    CREATE TABLE IF NOT EXISTS pipeline_runs (
        id               INTEGER PRIMARY KEY AUTOINCREMENT,
        recorded_at      TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        run_group        TEXT,
        system           TEXT,
        track            TEXT,
        task             TEXT,
        run_trigger      TEXT,
        outcome          TEXT,
        stage            TEXT,
        reason           TEXT,
        details_json     TEXT,
        exit_code        INTEGER,
        run_label        TEXT,
        version_ref      TEXT,
        run_dir          TEXT,
        log_path         TEXT,
        started_by       TEXT,
        started_at       TEXT,
        finished_at      TEXT,
        elapsed_seconds  REAL
    )
"""
INDEX_DDL = ("CREATE INDEX IF NOT EXISTS ix_pipeline_runs_system_track "
             "ON pipeline_runs(system, track, id)")
GROUP_INDEX_DDL = ("CREATE INDEX IF NOT EXISTS ix_pipeline_runs_group "
                   "ON pipeline_runs(run_group)")

#: Columns added after the table first shipped. CREATE TABLE IF NOT EXISTS does
#: nothing to a table that already exists -- and this one already exists in
#: databases that ran Phase 4 Stage 2 -- so each later column is added here.
#: Additive and idempotent: no rebuild, no data movement, nothing to roll back.
_LATER_COLUMNS = (
    # Phase 4 Stage 3: ties the classifier row and the forecast row of ONE
    # upload-triggered pipeline run together. NULL for a manual run.
    ('run_group', 'TEXT'),
)


def ensure_table(conn):
    conn.execute(DDL)
    have = {r[1] for r in conn.execute('PRAGMA table_info(pipeline_runs)')}
    for name, decl in _LATER_COLUMNS:
        if name not in have:
            conn.execute('ALTER TABLE pipeline_runs ADD COLUMN %s %s' % (name, decl))
    conn.execute(INDEX_DDL)
    conn.execute(GROUP_INDEX_DDL)


def record(db_path, *, system, track, outcome, reason=None, task=None,
           trigger=TRIGGER_MANUAL, stage=None, details=None, exit_code=None,
           run_label=None, version_ref=None, run_dir=None, log_path=None,
           started_by=None, started_at=None, elapsed_seconds=None,
           run_group=None):
    """Insert one run row. Raises on an invalid value or a database error.

    Run workers call record_safely() instead; this raising form exists so the
    validation is testable and so a programming error is loud in tests.
    """
    if system not in SYSTEMS:
        raise ValueError('unknown pipeline system: %r' % (system,))
    if outcome not in OUTCOMES:
        raise ValueError('unknown pipeline outcome: %r' % (outcome,))
    if trigger not in TRIGGERS:
        raise ValueError('unknown pipeline trigger: %r' % (trigger,))
    conn = sqlite3.connect(db_path, timeout=15)
    try:
        ensure_table(conn)
        cur = conn.execute(
            'INSERT INTO pipeline_runs (system, track, task, run_trigger, '
            'outcome, stage, reason, details_json, exit_code, run_label, '
            'version_ref, run_dir, log_path, started_by, started_at, '
            'finished_at, elapsed_seconds, run_group) '
            'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
            (system, track, task, trigger, outcome, stage, reason,
             json.dumps(details, default=str) if details is not None else None,
             exit_code, run_label, version_ref, run_dir, log_path, started_by,
             started_at, datetime.now().isoformat(timespec='seconds'),
             elapsed_seconds, run_group))
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def _report(system, track, exc):
    try:
        print('[pipeline_runs] could not record a %s run for %s: %s'
              % (system, track, exc), file=sys.stderr)
    except Exception:                                           # noqa: BLE001
        pass


def record_safely(db_path, **fields):
    """record(), but a failure is reported and swallowed. Returns the row id or
    None. See the module docstring: bookkeeping never breaks a run.

    THE GUARD for the classifier worker, which calls this directly."""
    try:
        return record(db_path, **fields)
    except Exception as exc:                                    # noqa: BLE001
        _report(fields.get('system'), fields.get('track'), exc)
        return None


def record_forecast_run_safely(db_path, *, track, label, run_dir, log_path,
                               username, failed, detail, version_id, rc,
                               started_at=None, started_ts=None,
                               trigger=TRIGGER_MANUAL, run_group=None):
    """Record one finished forecast run. Never raises.

    THE GUARD for the forecast worker. The whole step -- reading the failure
    reason from the run folder as well as the insert -- sits inside it, so no
    part of the bookkeeping can strand forecast_ops' job slot.
    """
    try:
        if failed:
            outcome, stage, reason, details = forecast_failure(
                rc, run_dir, log_path, detail)
        else:
            outcome, stage, reason, details = OUTCOME_SUCCEEDED, None, detail, None
        return record(
            db_path, system=SYSTEM_FORECAST, track=track, task='backtest',
            trigger=trigger, run_group=run_group, outcome=outcome, stage=stage,
            reason=reason, details=details, exit_code=rc, run_label=label,
            version_ref=str(version_id) if version_id is not None else None,
            run_dir=run_dir, log_path=log_path, started_by=username,
            started_at=started_at,
            elapsed_seconds=(round(time.time() - started_ts, 1)
                             if started_ts else None))
    except Exception as exc:                                    # noqa: BLE001
        _report(SYSTEM_FORECAST, track, exc)
        return None


# ── Reading ───────────────────────────────────────────────────────────────────

def _row(row):
    if row is None:
        return None
    d = dict(row)
    try:
        d['details'] = json.loads(d['details_json']) if d.get('details_json') else None
    except (TypeError, ValueError):
        d['details'] = None
    return d


def latest(db_path, system, track, outcomes=None):
    """Newest run for (system, track), optionally restricted to some outcomes.
    None if there is none -- including when the table does not exist yet."""
    sql = 'SELECT * FROM pipeline_runs WHERE system = ? AND track = ?'
    args = [system, track]
    if outcomes:
        sql += ' AND outcome IN (%s)' % ', '.join('?' * len(outcomes))
        args.extend(outcomes)
    sql += ' ORDER BY id DESC LIMIT 1'
    try:
        conn = sqlite3.connect(db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            return _row(conn.execute(sql, args).fetchone())
        finally:
            conn.close()
    except sqlite3.Error:
        return None


# ── Forecast failure reasons, from the file the runner stopped at ─────────────

#: Exit codes whose stop is a statement about the DATA, not a fault.
FORECAST_NOT_PRODUCED_EXITS = frozenset((3, 4, 5))


def _load(run_dir, name):
    try:
        with open(os.path.join(run_dir, name), encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError, TypeError):
        return None


def _traceback_tail(log_path):
    """The unhandled exception the runner printed: everything from its
    '[Forecast] ERROR unhandled exception:' marker to the end of the log."""
    try:
        with open(log_path, encoding='utf-8', errors='replace') as f:
            text = f.read()
    except (OSError, TypeError):
        return None
    marker = '[Forecast] ERROR unhandled exception:'
    at = text.rfind(marker)
    if at < 0:
        return None
    tail = text[at + len(marker):].strip()
    return tail or None


def forecast_failure(rc, run_dir, log_path, app_detail):
    """(outcome, stage, reason, details) for a forecast run that produced no
    version.

    rc is the runner's exit code (None when the runner never ran). app_detail
    is the text forecast_ops already built for the run; it is the reason
    whenever the runner left no structured account of its own.
    """
    if rc == 3:
        rd = _load(run_dir, 'readiness_report.json')
        if rd and rd.get('reason'):
            failed = [c for c in rd.get('checks') or []
                      if c.get('blocking') and not c.get('ok')]
            return (OUTCOME_NOT_PRODUCED, 'readiness',
                    '%s: %s' % (rd.get('status'), rd['reason']),
                    {'readiness_status': rd.get('status'),
                     'failed_checks': [{'key': c.get('key'),
                                        'label': c.get('label'),
                                        'detail': c.get('detail')}
                                       for c in failed]})
    elif rc == 4:
        bt = _load(run_dir, 'backtest_results.json')
        design = (bt or {}).get('design') or {}
        if design.get('reason'):
            return (OUTCOME_NOT_PRODUCED, 'backtest_design', design['reason'],
                    {'design': design})
    elif rc == 5:
        fm = _load(run_dir, 'forecast_metrics.json')
        champ = (fm or {}).get('champion') or {}
        if champ.get('reason'):
            excluded = champ.get('excluded') or []
            lines = [champ['reason']] + ['%s: %s' % (e.get('label') or e.get('key'),
                                                     e.get('reason'))
                                         for e in excluded]
            return (OUTCOME_NOT_PRODUCED, 'champion', ' '.join(lines),
                    {'required_folds': champ.get('required_folds'),
                     'excluded': excluded})
    elif rc == 6:
        val = _load(run_dir, 'validation.json')
        problems = (val or {}).get('problems') or []
        if problems:
            return (OUTCOME_FAILED, 'output_validation',
                    'Forecast output validation failed: ' + '; '.join(problems),
                    {'problems': problems})
    elif rc == 1:
        tb = _traceback_tail(log_path)
        if tb:
            return (OUTCOME_FAILED, 'crash', tb, None)

    # No structured source: a crash without a readable traceback, an exit code
    # the runner does not document, a structured file that is missing, or a
    # failure on the app side after a clean exit (rc 0). The reason is the
    # detail text forecast_ops built -- never an empty string.
    if rc == 0:
        stage = 'app_side'
    elif rc is None:
        stage = 'launch'
    else:
        stage = 'runner'
    outcome = (OUTCOME_NOT_PRODUCED if rc in FORECAST_NOT_PRODUCED_EXITS
               else OUTCOME_FAILED)
    return outcome, stage, app_detail or 'no reason was recorded', None
