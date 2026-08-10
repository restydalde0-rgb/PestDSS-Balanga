"""Sandbox Trends & Forecast demo server — verification only, NEVER the live app.

Why this exists
---------------
The Trends & Forecast page has an "active approved forecast" state that can only
be seen once an administrator has activated a backtested forecast version. The
live database intentionally has none. This harness stands up a fully isolated
copy of the application, runs the REAL forecast lifecycle for all three crops
inside it, and serves it on a separate port so the active state can be inspected
in a browser without activating anything in the live system.

Isolation contract (all four are asserted at start-up, not assumed)
-------------------------------------------------------------------
1. PESTDSS_DB_PATH is pointed at a throw-away database BEFORE `app` is imported,
   because app.db reads it once at import time. Start-up ABORTS if the resolved
   path is the live predictions.db.
2. Forecast artifacts are redirected to a uniquely-named sandbox directory that
   must not already exist. Start-up ABORTS if that path is models/versions
   itself, or if it collides with an existing version folder.
3. NOTE ON PATH PLACEMENT: app/forecast_active.py confines a version's
   archive_dir to <repo>/models/versions via os.path.commonpath, so a package
   stored outside that tree is rejected by design and could never be served.
   The sandbox is therefore a clearly-marked `_sandbox_*` SUBDIRECTORY of
   models/versions — the same pattern tests/conftest.py already uses. No live
   version folder is read for writing, renamed or deleted, and the sandbox is
   removed on exit.
4. Nothing here trains, retrains or overwrites a pest/severity classifier, and
   no live dataset, prediction, audit row or active model is modified.

Usage
-----
    python scripts/sandbox_analytics_demo.py            # activate all 3 crops
    python scripts/sandbox_analytics_demo.py --only Rice Mango
    python scripts/sandbox_analytics_demo.py --port 5099 --keep-sandbox

The sandbox database is created empty, so its administrator account is seeded
with a throw-away password generated at startup and printed in the startup
banner (the database is deleted on exit and never leaves this machine). Set
PESTDSS_ADMIN_PASSWORD beforehand to choose it yourself. A staff account
(staff1) is seeded separately for the RBAC checks. Press Ctrl+C to stop; the
sandbox is deleted on the way out.
"""
import argparse
import atexit
import os
import pathlib
import shutil
import sys
import tempfile
import time
import uuid

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
LIVE_DB = REPO_ROOT / 'predictions.db'
VERSIONS_ROOT = REPO_ROOT / 'models' / 'versions'

TRACKS = {'Rice': 'forecast_rice',
          'Mango': 'forecast_mango',
          'Eggplant': 'forecast_eggplant'}


def _abort(message):
    print('\n*** ABORTING: %s\n' % message, file=sys.stderr)
    raise SystemExit(2)


# ── 1. Temporary database, established BEFORE `import app` ────────────────────

_TMP_DIR = pathlib.Path(tempfile.mkdtemp(prefix='pestdss_sandbox_'))
_TMP_DB = _TMP_DIR / 'sandbox_predictions.db'
os.environ['PESTDSS_DB_PATH'] = str(_TMP_DB)
os.environ.setdefault('FLASK_DEBUG', '0')

# The sandbox database is empty, so create_app() below seeds the first
# administrator, which requires PESTDSS_ADMIN_PASSWORD (there is deliberately no
# password default in app/__init__.py). Generate a throw-away value unless the
# operator chose one: it belongs to a database that is deleted on exit, and it
# is shown in the startup banner because you need it to log into the demo.
os.environ.setdefault('PESTDSS_ADMIN_PASSWORD', 'sandbox-' + uuid.uuid4().hex[:16])
SANDBOX_ADMIN_PASSWORD = os.environ['PESTDSS_ADMIN_PASSWORD']

if _TMP_DB.resolve() == LIVE_DB.resolve():
    _abort('the sandbox database resolved to the live predictions.db')

# ── 2. Sandbox artifact directory ────────────────────────────────────────────

_SANDBOX = VERSIONS_ROOT / ('_sandbox_' + uuid.uuid4().hex[:8])

if _SANDBOX.resolve() == VERSIONS_ROOT.resolve():
    _abort('the sandbox path resolved to the live models/versions directory')
if _SANDBOX.exists():
    _abort('the sandbox directory already exists: %s' % _SANDBOX)
if not _SANDBOX.name.startswith('_sandbox_'):
    _abort('refusing to use a sandbox directory without the _sandbox_ prefix')

sys.path.insert(0, str(REPO_ROOT))


def _cleanup(keep=False):
    shutil.rmtree(_TMP_DIR, ignore_errors=True)
    if keep:
        print('Sandbox artifacts KEPT at: %s' % _SANDBOX)
        return
    shutil.rmtree(_SANDBOX, ignore_errors=True)


# ── Lifecycle ────────────────────────────────────────────────────────────────

def _wait(ops, timeout=900):
    start = time.time()
    while ops.get_status()['running']:
        if time.time() - start > timeout:
            _abort('forecast run exceeded %ss' % timeout)
        time.sleep(0.5)
    return ops.get_status()['last_result']


def _seed_users():
    from app.db import get_db
    from werkzeug.security import generate_password_hash
    conn = get_db()
    row = conn.execute("SELECT 1 FROM users WHERE username = 'staff1'").fetchone()
    if not row:
        conn.execute("INSERT INTO users (fullname, username, password_hash, role) "
                     "VALUES (?, ?, ?, 'user')",
                     ('Staff One', 'staff1',
                      generate_password_hash('staff123')))
        conn.commit()
    conn.close()


def _run_lifecycle(crops):
    from app import forecast_ops as ops

    # Redirect artifacts and verify the redirect actually took effect.
    ops.VERSIONS_DIR = str(_SANDBOX)
    ops.LOG_DIR = str(_SANDBOX / 'logs')
    if os.path.abspath(ops.VERSIONS_DIR) == os.path.abspath(str(VERSIONS_ROOT)):
        _abort('forecast artifacts are still pointed at the live directory')
    _SANDBOX.mkdir(parents=True, exist_ok=False)

    for crop in crops:
        track = TRACKS[crop]
        print('\n=== %s (%s) ===' % (crop, track))

        readiness = ops.validate_dataset(track, username='sandbox')
        print('  validate  : %s — %s (can_backtest=%s)'
              % (readiness.get('status'), readiness.get('reason'),
                 readiness.get('can_backtest')))
        if not readiness.get('can_backtest'):
            _abort('%s: dataset is not fit for forecasting' % crop)

        ok, msg = ops.start_backtest(track, 'sandbox')
        if not ok:
            _abort('%s: could not start the backtest — %s' % (crop, msg))
        result = _wait(ops)
        print('  backtest  : %s — %s' % (result['status'], result['detail']))
        if result['status'] != 'Success':
            _abort('%s: backtest failed' % crop)

        version = ops.list_versions(track)[0]
        print('  champion  : %s | %s=%s | folds=%s'
              % (version['champion_method'], version['primary_metric'],
                 version['primary_metric_value'], version['n_valid_folds']))

        ok, msg = ops.approve(version['id'], 'sandbox', note='sandbox demo')
        print('  approve   : %s — %s' % (ok, msg))
        if not ok:
            _abort('%s: approval failed' % crop)

        ok, msg = ops.activate(version['id'], 'sandbox')
        print('  activate  : %s — %s' % (ok, msg))
        if not ok:
            _abort('%s: activation failed' % crop)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--port', type=int, default=5099)
    ap.add_argument('--only', nargs='*', choices=sorted(TRACKS),
                    help='activate only these crops (default: all three)')
    ap.add_argument('--keep-sandbox', action='store_true',
                    help='do not delete the sandbox artifacts on exit')
    ap.add_argument('--no-serve', action='store_true',
                    help='run the lifecycle and exit without serving')
    args = ap.parse_args()

    atexit.register(_cleanup, args.keep_sandbox)

    print('=' * 74)
    print('SANDBOX Trends & Forecast demo — the live system is NOT touched')
    print('=' * 74)
    print('Temp database    : %s' % _TMP_DB)
    print('Sandbox artifacts: %s' % _SANDBOX)
    print('Live database    : %s  (untouched)' % LIVE_DB)

    from app import DEFAULT_ADMIN_USERNAME, create_app
    from app import db as _db
    if pathlib.Path(_db.DB_PATH).resolve() == LIVE_DB.resolve():
        _abort('the application resolved to the live database')

    application = create_app()
    _seed_users()

    crops = args.only or list(TRACKS)
    _run_lifecycle(crops)

    from app import forecast_active
    print('\nActive versions now served by /analytics:')
    for crop, info in forecast_active.active_summary().items():
        print('  %-9s %s' % (crop, info))

    if args.no_serve:
        print('\n--no-serve given; exiting.')
        return

    print('\n' + '=' * 74)
    print('Serving on http://127.0.0.1:%d' % args.port)
    print('Sandbox admin login: %s / %s' % (DEFAULT_ADMIN_USERNAME,
                                            SANDBOX_ADMIN_PASSWORD))
    print('Sandbox staff login: staff1 / staff123   (for the RBAC checks)')
    print('Trends & Forecast: http://127.0.0.1:%d/analytics' % args.port)
    print('Ctrl+C to stop — the sandbox is deleted on exit.')
    print('=' * 74)
    application.run(host='127.0.0.1', port=args.port, debug=False,
                    use_reloader=False)


if __name__ == '__main__':
    main()
