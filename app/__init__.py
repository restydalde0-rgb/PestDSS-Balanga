"""Flask application factory."""
import os
import secrets
import sqlite3
import sys
from datetime import timedelta

from flask import Flask, g, jsonify, render_template, request
from werkzeug.security import generate_password_hash

from app import schema_migrations

_BASE_DIR = os.path.dirname(os.path.dirname(__file__))
# Must stay in lock-step with app.db.DB_PATH — see the note there on why the
# test redirection is an environment variable rather than an app.config key.
DB_PATH   = os.environ.get('PESTDSS_DB_PATH') or os.path.join(_BASE_DIR, 'predictions.db')

# Username of the seeded administrator account. A username is not a credential,
# so it stays a plain default. There is deliberately NO password default: see
# _seed_admin_password() below.
DEFAULT_ADMIN_USERNAME = 'admin'


def _seed_admin_password():
    """The password used to create the FIRST administrator, from the
    PESTDSS_ADMIN_PASSWORD environment variable.

    Read at seed time rather than at import time, and with no fallback: a
    literal default here would be published with the source and would be the
    real password of every deployment that never overrode it. Callers must
    invoke this ONLY when a first administrator actually has to be created, so
    a database that already has one keeps starting with no environment set.
    """
    password = os.environ.get('PESTDSS_ADMIN_PASSWORD')
    if not password:
        raise RuntimeError(
            'Cannot create the first administrator account: this database has '
            'no active administrator and the PESTDSS_ADMIN_PASSWORD '
            'environment variable is not set. Set PESTDSS_ADMIN_PASSWORD to '
            'the password you want that account to have, then start the '
            'application again. This is required only when seeding the first '
            'administrator — a database that already has one starts without '
            'it. See README.md > Environment Variables.'
        )
    return password


def _init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS predictions (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            crop_type      TEXT,
            barangay       TEXT,
            month          INTEGER,
            temp           REAL,
            tempmax        REAL,
            tempmin        REAL,
            humidity       REAL,
            rainfall       REAL,
            growth_stage   TEXT,
            predicted_pest TEXT,
            severity       TEXT,
            confidence     REAL
        )
    """)
    # Lightweight migration: add the rainfall column to pre-existing databases
    # that were created before rainfall became a first-class manual input.
    cols = {row[1] for row in conn.execute("PRAGMA table_info(predictions)")}
    if 'rainfall' not in cols:
        conn.execute("ALTER TABLE predictions ADD COLUMN rainfall REAL")
    # Lightweight migration: record which account generated each prediction.
    # Rows saved before authentication existed stay NULL and render as '—'.
    if 'predicted_by' not in cols:
        conn.execute("ALTER TABLE predictions ADD COLUMN predicted_by TEXT")

    # Lightweight migration: weather PROVENANCE for the Predict page's three
    # input methods (Manual / Current online / Historical monthly reference).
    #
    # IMPORTANT: every column below is TRANSPARENCY + AUDIT METADATA ONLY. None
    # of it is a machine-learning feature, none of it reaches a model, and the
    # prediction is computed purely from the five environmental values the user
    # submitted on the form. Rows saved before this migration stay NULL and
    # render as '—'.
    for _col, _type in (
        ('weather_source',            'TEXT'),     # Manual Input / Visual Crossing / Historical Dataset
        ('weather_mode',              'TEXT'),     # manual / current / historical
        ('weather_retrieved_at',      'TEXT'),     # ISO timestamp (current mode only)
        ('weather_reference_date',    'TEXT'),     # selected date (current mode only)
        ('weather_reference_year',    'INTEGER'),  # historical mode only
        ('weather_reference_month',   'INTEGER'),  # historical mode only
        ('weather_modified_by_user',  'INTEGER'),  # 1 iff a pre-filled value was edited
        ('rainfall_aggregation_type', 'TEXT'),     # month_to_date / monthly_total / manual
        ('rainfall_period_start',     'TEXT'),     # ISO date (current mode only)
        ('rainfall_period_end',       'TEXT'),     # ISO date (current mode only)
        ('rainfall_is_partial',       'INTEGER'),  # 1 if a partial-month rainfall sum
    ):
        if _col not in cols:
            conn.execute(f"ALTER TABLE predictions ADD COLUMN {_col} {_type}")

    conn.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            fullname      TEXT NOT NULL,
            username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            role          TEXT NOT NULL DEFAULT 'user'
                          CHECK (role IN ('admin', 'user')),
            status        TEXT NOT NULL DEFAULT 'active'
                          CHECK (status IN ('active', 'inactive')),
            created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    # Real pest / disease sightings entered from the field observation form
    # (app/field_observations.py). Deliberately NO farmer name or RSBSA number:
    # the location is the barangay plus, optionally, a Farm Map parcel number.
    # The weather columns are optional -- a sighting is kept either way, and
    # can only become a training record once its month's weather is known.
    conn.execute("""
        CREATE TABLE IF NOT EXISTS field_observations (
            id               INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at       TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            observed_on      TEXT NOT NULL,
            crop             TEXT NOT NULL,
            barangay         TEXT NOT NULL,
            parcel_pid       INTEGER,
            growth_stage     TEXT NOT NULL,
            pest             TEXT NOT NULL,
            severity         TEXT NOT NULL CHECK (severity IN ('Low', 'Moderate', 'High')),
            count_value      REAL,
            count_unit       TEXT,
            area_ha          REAL,
            temp             REAL,
            tempmax          REAL,
            tempmin          REAL,
            humidity         REAL,
            rainfall         REAL,
            action_taken     TEXT,
            notes            TEXT,
            observer         TEXT,
            added_to_dataset_at TIMESTAMP,
            added_by         TEXT
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS audit_log (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            username   TEXT,
            action     TEXT NOT NULL,
            target     TEXT,
            status     TEXT NOT NULL DEFAULT 'Success',
            details    TEXT
        )
    """)
    # `track` deliberately carries NO CHECK constraint. It used to allow only
    # 'rice' and 'crops'; SQLite cannot alter a CHECK in place, so admitting
    # per-crop tracks meant rebuilding a live table whose active=1 rows are the
    # only pointer to the deployed classifiers. Track values are validated in
    # Python instead — app.mlops.TRACKS / valid_track() — exactly as
    # forecast_versions below has always validated its enums.
    conn.execute(schema_migrations.model_versions_ddl_if_not_exists())
    # Lightweight migration: record the fingerprint(s) of the dataset(s) a model
    # was trained from, so the system can truthfully tell whether the active
    # model still matches the current dataset on disk.
    mv_cols = {row[1] for row in conn.execute("PRAGMA table_info(model_versions)")}
    if 'dataset_fingerprint' not in mv_cols:
        conn.execute("ALTER TABLE model_versions ADD COLUMN dataset_fingerprint TEXT")

    # Heavier migration: drop the legacy CHECK constraint from an EXISTING
    # database by rebuilding the table. A no-op once done, so it is safe on
    # every start — and it has to run here, not only in the standalone script,
    # because admin.backups_restore swaps in an uploaded database and then calls
    # _init_db() precisely so missing schema is recreated. Without this, a
    # restore of any pre-migration backup silently reinstates the constraint.
    #
    # A precondition failure must not stop the application from starting: the
    # constraint being present is exactly the state every release before this
    # one ran in. It is reported loudly and left alone; the standalone runner
    # (scripts/migrate_model_versions_track.py) treats the same condition as a
    # hard failure, which is where a human is actually watching.
    try:
        schema_migrations.migrate_model_versions_track(conn)
    except Exception as exc:                                    # noqa: BLE001
        print('[PestDSS] model_versions track migration skipped: %s' % exc,
              file=sys.stderr)

    # Review workflow columns, then the one-active-version-per-track index.
    # AFTER the migration above on purpose: the rebuild copies exactly the
    # original nine columns (and refuses to run on a table carrying more).
    # Neither step can stop the app starting: duplicate active rows make the
    # index impossible, so it is skipped and reported (System Health shows it).
    schema_migrations.add_review_columns(conn)
    _index_ok, _dupes = schema_migrations.ensure_active_index(conn)
    if _dupes:
        print('[PestDSS] ux_model_active NOT created: more than one active '
              'model version for %s. Resolve by hand.' % ', '.join(_dupes),
              file=sys.stderr)

    # ── Forecast model registry ───────────────────────────────────────────────
    # Statistical OBSERVATION-FREQUENCY forecasting is a separate lifecycle from
    # the pest/severity classifiers, so it gets its own registry rather than
    # sharing model_versions. Two concrete reasons:
    #
    #   1. model_versions.track CARRIED CHECK (track IN ('rice','crops')) when
    #      this table was designed, and SQLite cannot alter a CHECK constraint.
    #      Admitting 'forecast_rice' would have meant rebuilding a live table
    #      whose active=1 rows are the only pointer to the deployed classifiers
    #      — an unacceptable risk for a purely additive feature. (That rebuild
    #      has since been done deliberately, on its own, to admit per-crop
    #      classifier tracks: see app/schema_migrations.py. The reasoning for
    #      keeping the two registries separate is unchanged — point 2 alone
    #      settles it.)
    #   2. The two entities share almost no columns: a forecast version needs a
    #      backtest design, per-candidate metrics, interval coverage, and
    #      separate approval + activation lifecycles, none of which mean
    #      anything for a classifier.
    #
    # NOTE: deliberately NO CHECK constraints here — that is the direct lesson
    # from model_versions above. Every enum (track, run_status, approval_status,
    # activation_status) is validated in Python against frozensets in
    # app/forecast_ops.py, so adding a fourth crop or a new lifecycle state
    # later stays a one-line change instead of a table rebuild.
    conn.execute("""
        CREATE TABLE IF NOT EXISTS forecast_versions (
            id                    INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at            TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            -- identity
            track                 TEXT NOT NULL,
            crop                  TEXT NOT NULL,
            version_label         TEXT NOT NULL UNIQUE,
            archive_dir           TEXT NOT NULL,
            engine_version        TEXT,
            created_by            TEXT,
            run_log_path          TEXT,
            -- dataset provenance
            dataset_key           TEXT,
            dataset_file          TEXT,
            dataset_fingerprint   TEXT,
            series_fingerprint    TEXT,
            dataset_rows          INTEGER,
            n_real                INTEGER,
            n_generated           INTEGER,
            composition           TEXT,
            -- monthly series shape
            series_start          TEXT,
            series_end            TEXT,
            n_months              INTEGER,
            n_active_months       INTEGER,
            n_zero_months         INTEGER,
            forecast_scope        TEXT,
            -- readiness
            readiness_status      TEXT,
            readiness_json        TEXT,
            -- backtest
            backtest_design_json  TEXT,
            candidates_json       TEXT,
            metrics_json          TEXT,
            diagnostics_json      TEXT,
            n_valid_folds         INTEGER,
            -- champion
            champion_method       TEXT,
            champion_reason       TEXT,
            runner_up_method      TEXT,
            champion_delta        REAL,
            primary_metric        TEXT,
            primary_metric_value  REAL,
            mae                   REAL,
            rmse                  REAL,
            smape                 REAL,
            mase                  REAL,
            coverage80            REAL,
            coverage95            REAL,
            confidence            TEXT,
            -- final forecast
            horizon_months        INTEGER,
            forecast_start        TEXT,
            forecast_end          TEXT,
            validation_status     TEXT,
            validation_json       TEXT,
            limitations_json      TEXT,
            warnings_json         TEXT,
            -- lifecycle
            run_status            TEXT NOT NULL DEFAULT 'backtested',
            approval_status       TEXT NOT NULL DEFAULT 'draft',
            approved_by           TEXT,
            approved_at           TIMESTAMP,
            approval_note         TEXT,
            activation_status     TEXT NOT NULL DEFAULT 'never',
            activated_by          TEXT,
            activated_at          TIMESTAMP,
            deactivated_at        TIMESTAMP,
            failure_reason        TEXT,
            active                INTEGER NOT NULL DEFAULT 0
        )
    """)
    # The one structural invariant of the whole lifecycle: a track can never
    # have two active forecast versions. Enforced by the storage engine rather
    # than by application code, so a bug in activate() cannot corrupt the
    # pointer that the public Trends & Forecast page reads. (The rest of this
    # database has no indexes; this one is a correctness guarantee, not a
    # performance tweak. The second index below backs the version-history list.)
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ux_forecast_active "
                 "ON forecast_versions(track) WHERE active = 1")
    conn.execute("CREATE INDEX IF NOT EXISTS ix_forecast_track_created "
                 "ON forecast_versions(track, created_at DESC)")

    # One row per classifier-training and forecast run, success or failure.
    # Separate from both registries on purpose, and like forecast_versions it
    # has no CHECK constraints -- see app/pipeline_runs.py.
    from app import pipeline_runs
    pipeline_runs.ensure_table(conn)

    # Idempotent seed: guarantee at least one active administrator exists so
    # the system can never lock itself out (also self-heals a restored backup
    # that predates authentication).
    n_admins = conn.execute(
        "SELECT COUNT(*) FROM users WHERE role = 'admin' AND status = 'active'"
    ).fetchone()[0]
    if n_admins == 0:
        # Resolved before the commit below, so a missing PESTDSS_ADMIN_PASSWORD
        # aborts without leaving a half-initialised database behind.
        try:
            password = _seed_admin_password()
        except RuntimeError:
            conn.close()
            raise
        conn.execute(
            "INSERT INTO users (fullname, username, password_hash, role) "
            "VALUES (?, ?, ?, 'admin')",
            ('System Administrator', DEFAULT_ADMIN_USERNAME,
             generate_password_hash(password))
        )
    conn.commit()
    conn.close()


def create_app(test_config=None):
    app = Flask(
        __name__,
        template_folder='../templates',
        static_folder='../static'
    )
    # Session signing key. There is deliberately no literal fallback: a default
    # committed to source is a published key, and anyone holding it can forge a
    # session cookie against every deployment that never overrode it.
    #
    # PESTDSS_SECRET_KEY set  → persistent signing; sessions survive a restart.
    # PESTDSS_SECRET_KEY unset→ a cryptographically random key for THIS process
    #                           only. Safe, but every restart invalidates every
    #                           existing session (users are signed out).
    # Persistent and production deployments must set PESTDSS_SECRET_KEY.
    # The key itself is never logged, printed or rendered; only the SOURCE below
    # is recorded, so diagnostics can report configuration without the value.
    _env_secret = os.environ.get('PESTDSS_SECRET_KEY')
    app.secret_key = _env_secret or secrets.token_hex(32)
    app.config['PESTDSS_SECRET_KEY_SOURCE'] = (
        'environment' if _env_secret else 'ephemeral'
    )
    app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=30)
    app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # bounds CSV/db uploads
    # Same-site cookies are a defence-in-depth partner to the CSRF tokens below,
    # not a replacement: 'Lax' already blocks cross-site POSTs in current
    # browsers, while CSRFProtect covers older clients and same-site attacks.
    app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
    app.config['SESSION_COOKIE_HTTPONLY'] = True
    # CSRF tokens must outlive a long form-filling session; the session cookie
    # lifetime is the real bound.
    app.config['WTF_CSRF_TIME_LIMIT'] = None

    if test_config:
        app.config.update(test_config)

    app.jinja_env.globals['enumerate'] = enumerate
    app.jinja_env.globals['zip'] = zip

    # ── Project-wide CSRF protection ─────────────────────────────────────────
    # Applies to every state-changing request (POST/PUT/PATCH/DELETE) across all
    # three blueprints. Read-only GET/HEAD/OPTIONS routes are exempt by default,
    # so no analytics, dashboard, export or polling endpoint is affected.
    #
    # Two token delivery paths, both already wired up:
    #   * server-rendered forms carry a hidden csrf_token field;
    #   * JavaScript fetch() mutations send the X-CSRFToken header, read from
    #     the <meta name="csrf-token"> tag in base.html via window.PestCSRF
    #     (static/js/ui_common.js).
    # WTF_CSRF_ENABLED can be turned off per-app for tests that specifically
    # exercise non-CSRF behaviour; the CSRF tests themselves leave it ON.
    from flask_wtf.csrf import CSRFProtect, CSRFError
    csrf = CSRFProtect(app)
    app.extensions['csrf_protect_instance'] = csrf

    # Display-only Jinja filters (formatting; they never touch stored metadata).
    from app.display_filters import register as _register_display_filters
    _register_display_filters(app)

    _init_db()

    from app.auth import auth, load_logged_in_user
    from app.admin import admin
    from app.routes import main

    app.before_request(load_logged_in_user)

    app.register_blueprint(auth)
    app.register_blueprint(admin)
    app.register_blueprint(main)

    @app.context_processor
    def _inject_user():
        return {'current_user': g.get('user')}

    @app.errorhandler(403)
    def _forbidden(_err):
        if request.path.startswith('/api/'):
            return jsonify({'status': 'error',
                            'message': 'Administrator access required'}), 403
        return render_template('403.html'), 403

    @app.errorhandler(CSRFError)
    def _csrf_failed(err):
        """Missing or invalid CSRF token.

        The reason string is safe to surface — it names the failure mode
        ('The CSRF token has expired', 'The CSRF token is missing') without
        leaking the expected token, any session content, or a stack trace.
        A JSON caller gets JSON; a form user gets a flash message and is sent
        back where they came from rather than a bare error page, because the
        overwhelmingly common cause is a session that expired in a background
        tab.
        """
        from flask import flash, redirect, url_for
        wants_json = (request.path.startswith('/api/')
                      or request.accept_mimetypes.best == 'application/json'
                      or request.headers.get('X-Requested-With') == 'XMLHttpRequest'
                      or request.headers.get('X-CSRFToken') is not None)
        why = (err.description or 'Invalid CSRF token').rstrip('.')
        if wants_json:
            return jsonify({'status': 'error', 'code': 'csrf',
                            'message': f'Security check failed: {why}. '
                                       f'Reload the page and try again.'}), 400
        flash(f'Security check failed: {why}. Your session may have expired — '
              f'please reload the page and try again.', 'danger')
        target = request.referrer
        if not target or not target.startswith(request.host_url):
            # Never redirect to an attacker-supplied Referer.
            target = url_for('main.index')
        return redirect(target), 302

    return app
