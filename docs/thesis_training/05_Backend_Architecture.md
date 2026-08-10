# Part 5 — Backend Architecture

> **PestDSS Developer Training Guide — Part 5 of 13**
> Written for a developer joining the project. Covers the architecture,
> blueprints, service modules, the three pipelines, caching, shared components,
> the design system and the security model. Every claim was verified against the
> codebase on **2026-07-23**.

---

## Table of Contents

1. [Architectural Overview](#1-architectural-overview)
2. [Bootstrap and the Application Factory](#2-bootstrap-and-the-application-factory)
3. [Blueprints](#3-blueprints)
4. [RBAC Implementation](#4-rbac-implementation)
5. [The Data Model](#5-the-data-model)
6. [Service Modules — `app/`](#6-service-modules--app)
7. [The ML Package — `src/`](#7-the-ml-package--src)
8. [Pipeline 1 — The Dataset Pipeline](#8-pipeline-1--the-dataset-pipeline)
9. [Pipeline 2 — The ML Pipeline](#9-pipeline-2--the-ml-pipeline)
10. [Pipeline 3 — The Prediction Pipeline](#10-pipeline-3--the-prediction-pipeline)
11. [The Analytics & Forecasting Engine](#11-the-analytics--forecasting-engine)
12. [The Seven Read-Only Analysis Engines](#12-the-seven-read-only-analysis-engines)
13. [Caching Strategy](#13-caching-strategy)
14. [Reports and Exports](#14-reports-and-exports)
15. [Shared Frontend Components](#15-shared-frontend-components)
16. [The Design System](#16-the-design-system)
17. [Navigation](#17-navigation)
18. [Concurrency, Atomicity and Safety Patterns](#18-concurrency-atomicity-and-safety-patterns)
19. [The Security Model](#19-the-security-model)
20. [House Rules and Conventions](#20-house-rules-and-conventions)
21. [Extension Guide](#21-extension-guide)
22. [Known Technical Debt](#22-known-technical-debt)
23. [Thesis Defense Notes](#23-thesis-defense-notes)

---

## 1. Architectural Overview

### The five layers

```
┌────────────────────────────────────────────────────────────────────────┐
│  PRESENTATION                                                          │
│  24 Jinja templates · 16 JavaScript modules · 1 stylesheet             │
│  Bootstrap 5 · Chart.js · Leaflet · Bootstrap Icons  (all CDN)         │
└────────────────────────┬───────────────────────────────────────────────┘
                         │  HTTP  (HTML pages + JSON endpoints)
┌────────────────────────▼───────────────────────────────────────────────┐
│  ROUTING — 3 Flask blueprints                                          │
│  auth (2 routes) · main (10 routes) · admin (46 routes)                │
│  Guards: load_logged_in_user → main.before_request → admin.before_request│
└────────────────────────┬───────────────────────────────────────────────┘
                         │
┌────────────────────────▼───────────────────────────────────────────────┐
│  SERVICES — app/  (16 modules)                                         │
│  Write services:  datasets · dataset_validation · mlops · db           │
│  Read engines:    dataset_profile · dataset_dictionary · eda_analysis  │
│                   data_preparation_analysis · model_analysis           │
│                   prediction_analysis · research_analysis · system_health│
└────────────────────────┬───────────────────────────────────────────────┘
                         │
┌────────────────────────▼───────────────────────────────────────────────┐
│  DOMAIN — src/  (25 modules)                                           │
│  Pipeline:  data_preprocessing → feature_engineering → train_* → evaluate│
│  Inference: predict · predict_crops · rule_based · ood_check           │
│  Reference: pest_taxonomy · analytics                                  │
│  Generators (NOT web-reachable): build_pest_dataset · build_crop_datasets│
└────────────────────────┬───────────────────────────────────────────────┘
                         │
┌────────────────────────▼───────────────────────────────────────────────┐
│  PERSISTENCE                                                           │
│  predictions.db (SQLite, 4 tables) · data/*.csv · models/*.pkl + *.json│
│  backups/{database,datasets,ml_runs} · models/versions · logs/ml       │
└────────────────────────────────────────────────────────────────────────┘
```

### The dependency rule

**`src/` never imports `app/`.** The domain layer knows nothing about Flask, the
web, sessions or the database. This is why `run_pipeline.py` can execute the
entire CRISP-DM pipeline from a terminal with no web server running.

`app/` imports `src/` freely. The bridge is a `sys.path` insertion made in two
places:

```python
# app/routes.py
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

# app/dataset_validation.py  (may be imported before routes.py runs)
_SRC = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'src')
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)
```

**Implementation note.** The second insertion exists because `app.datasets`
imports `app.dataset_validation`, which imports `feature_engineering` — and that
chain can run before `app.routes` is ever loaded. Without it, importing
`app.datasets` alone would fail.

### What deliberately is not here

| Absent | Chosen instead | Why it is defensible |
|---|---|---|
| ORM (SQLAlchemy) | Parameterised raw SQL | 4 tables, simple queries; no mapping layer to explain |
| Flask-Login | Plain signed-cookie sessions + `before_request` loader | Gives live account revocation for free |
| Flask-Migrate / Alembic | `PRAGMA table_info` column additions in `_init_db()` | 3 migrations total; runs automatically at startup |
| Flask-Babel | Client-side `data-i18n` dictionary | No server round-trip to switch language |
| Celery / Redis | `threading.Thread` + `subprocess.Popen` | Single-machine deployment; one job at a time by design |
| A JS build step | CDN scripts, hand-written ES5-compatible modules | No `node_modules`, no toolchain to reproduce |

---

## 2. Bootstrap and the Application Factory

### Entry point

```python
# wsgi.py
from app import create_app
app = create_app()

if __name__ == '__main__':
    debug = os.environ.get('FLASK_DEBUG', '1') == '1'
    app.run(debug=debug, host='0.0.0.0', port=5000)
```

### `create_app()` — the exact sequence

```python
def create_app():
    app = Flask(__name__, template_folder='../templates',
                static_folder='../static')

    # No literal fallback: unset -> a random key for THIS process only.
    _env_secret = os.environ.get('PESTDSS_SECRET_KEY')
    app.secret_key = _env_secret or secrets.token_hex(32)
    app.config['PESTDSS_SECRET_KEY_SOURCE'] = (
        'environment' if _env_secret else 'ephemeral')
    app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=30)
    app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024      # bounds uploads

    app.jinja_env.globals['enumerate'] = enumerate
    app.jinja_env.globals['zip'] = zip

    _init_db()                                # ← schema + admin seeding

    from app.auth import auth, load_logged_in_user
    from app.admin import admin
    from app.routes import main

    app.before_request(load_logged_in_user)   # ← runs for EVERY request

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

    return app
```

### Why `_init_db()` runs at startup, every time

It is **idempotent** — `CREATE TABLE IF NOT EXISTS` plus `PRAGMA`-guarded column
additions. Running it on every boot means:

1. A fresh clone works with no setup step.
2. A restored database that predates a column is repaired automatically.
3. A database with zero active administrators is reseeded, so lockout is
   impossible.

It is also called **again** immediately after a database restore
(`app/admin.py` → `backups_restore`).

### The before-request chain

Requests pass through up to three guards, in this order:

```
1. app.before_request  → load_logged_in_user()      (app-wide, every request)
       reads session['user_id'], re-queries the users table, sets g.user
       clears the session if the account is gone or inactive

2. main.before_request → _require_login()           (DSS pages only)
       g.user is None → 401 JSON for /api/*, else 302 to /login?next=

3. admin.before_request → _require_admin()          (admin routes only)
       g.user is None → 302 to /login (401 for /admin/ml/status)
       g.user.role != 'admin' → abort(403)
```

---

## 3. Blueprints

| Blueprint | File | Prefix | Routes | Guard |
|---|---|---|---|---|
| `auth` | `app/auth.py` (133 lines) | — | 2 | **none** — this is the gate |
| `main` | `app/routes.py` (1,316 lines) | — | 10 | login required, any role |
| `admin` | `app/admin.py` (910 lines) | `/admin` | 46 | login **and** `role == 'admin'` |

### `auth` — 2 routes

`GET,POST /login` · `GET /logout`

Also exports three things the rest of the app depends on:

| Export | Used by |
|---|---|
| `load_logged_in_user` | registered as an app-wide `before_request` |
| `login_required` | a decorator (available; the blueprint guards do the work) |
| `admin_required` | a decorator (available; the blueprint guard does the work) |

### `main` — 10 routes

7 pages (`/`, `/predict`, `/dashboard`, `/analytics`, `/crop-intelligence`,
`/history`, `/about`) + 2 APIs + the blueprint guard.

`routes.py` also owns four significant module-level constants:

| Constant | Contents |
|---|---|
| `PAGASA_MONTHLY` | 12 months × rainfall / max / min / mean temperature, from PAGASA CLIMAP |
| `OUTBREAK_RECORDS` | 4 real Agriculture Office record sets with hectares and action thresholds |
| `CROP_TYPES`, `GROWTH_STAGES_BY_CROP` | The crop and stage vocabularies |
| `BARANGAYS` | A legacy fallback list, used only if the GeoJSON is missing |

### `admin` — 46 routes

Organised into clearly commented sections: User Management · Dataset Management ·
Data Understanding · Data Preparation · Model Understanding · Prediction
Intelligence · Research Validation · System Excellence · Backup & Restore ·
ML Management · Audit Log.

**Implementation note — deferred imports.** Heavy analysis engines are imported
*inside* their route functions, not at module top level:

```python
@admin.route('/eda/<key>/data')
def eda_data(key):
    _dataset_or_404(key)
    from app import eda_analysis          # ← imported here, not at the top
    return jsonify(eda_analysis.get_eda(key))
```

This keeps application start-up fast — pandas, numpy and statsmodels are only
imported when a route that needs them is actually hit.

---

## 4. RBAC Implementation

### Four layers

**Layer 1 — the database constraint.**

```sql
role TEXT NOT NULL DEFAULT 'user' CHECK (role IN ('admin', 'user'))
```

A third role cannot be inserted. SQLite rejects it.

**Layer 2 — the app-wide user loader.**

```python
def load_logged_in_user():
    user_id = session.get('user_id')
    if user_id is None:
        g.user = None
        return
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    conn.close()
    if user is None or user['status'] != 'active':
        session.clear()          # ← immediate revocation
        g.user = None
        return
    g.user = user
```

The row is re-read on **every request**. Deactivation takes effect on the next
click, not at next login.

**Layer 3 — the blueprint guards.** One `before_request` per blueprint, shown in
§2. There is no per-route decorator that can be forgotten.

**Layer 4 — the template condition.** `{% if current_user.role == 'admin' %}`
hides the Administration dropdown. **Cosmetic only** — removing it would change
nothing about security.

### Content-aware failures

Both the guards and the 403 handler check `request.path.startswith('/api/')` and
answer with JSON instead of HTML, so client-side `fetch()` callers can handle
expiry cleanly rather than parsing a login page.

---

## 5. The Data Model

> **Authoritative reference:** this section is a working summary for backend developers.
> The complete, verified schema documentation is
> **[Part 11 — Database Schema](11_Database_Schema.md)**, with the full field-by-field
> dictionary in **[Appendix — Full Data Dictionary](appendix/Full_Data_Dictionary.md)**
> and the entity-relationship diagram in [`diagrams/`](diagrams/). Where this summary and
> Part 11 differ, Part 11 is correct.

Four tables in `predictions.db`. No foreign keys — the tables are deliberately
independent so that deleting a user never orphans a prediction or truncates the
audit trail.

### `predictions`

26 columns. The original 14, plus 12 added by later migrations.

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER PK AUTOINCREMENT | |
| `created_at` | TIMESTAMP DEFAULT CURRENT_TIMESTAMP | |
| `crop_type`, `barangay`, `growth_stage` | TEXT | |
| `month` | INTEGER | |
| `temp`, `tempmax`, `tempmin`, `humidity`, `rainfall` | REAL | the 6 raw inputs |
| `predicted_pest`, `severity` | TEXT | model outputs |
| `confidence` | REAL | **the pest confidence**, `NULL` on rule fallback |
| `predicted_by` | TEXT | added by migration; `NULL` on pre-auth rows |

**Weather provenance — 11 further columns** added by the migration at
`app/__init__.py:57-71`. Every one is transparency and audit metadata: none is a model
feature, and all are assembled *after* inference (`app/routes.py:1194-1202`).

| Column | Type | Notes |
|---|---|---|
| `weather_source` | TEXT | `Manual Input` / `Visual Crossing` / `Historical Dataset` |
| `weather_mode` | TEXT | `manual` / `current` / `historical` |
| `weather_retrieved_at` | TEXT | ISO timestamp — current mode only |
| `weather_reference_date` | TEXT | selected date — current mode only |
| `weather_reference_year` | INTEGER | historical mode only |
| `weather_reference_month` | INTEGER | historical mode only |
| `weather_modified_by_user` | INTEGER | `1` iff a pre-filled value was edited |
| `rainfall_aggregation_type` | TEXT | `monthly_total` / `month_to_date` / `manual` |
| `rainfall_period_start` | TEXT | ISO date |
| `rainfall_period_end` | TEXT | ISO date |
| `rainfall_is_partial` | INTEGER | `1` if a partial-month rainfall sum |

**Row counts are not fixed properties and are not restated here.** They change with normal
use, and a hardcoded figure in documentation goes stale silently. Read the current values
directly:

```bash
python -c "import sqlite3; c=sqlite3.connect('predictions.db'); [print(t, c.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]) for t in ('predictions','users','audit_log','model_versions')]"
```

*(For reference only: at the 2026-07-29 audit the table held 113 rows, 14 with `NULL`
confidence and 97 with `NULL` `predicted_by`.)*

### `users`

| Column | Notes |
|---|---|
| `id` | INTEGER PK |
| `fullname` | NOT NULL |
| `username` | NOT NULL **UNIQUE COLLATE NOCASE** |
| `password_hash` | NOT NULL — `werkzeug.security.generate_password_hash` |
| `role` | CHECK `IN ('admin','user')` |
| `status` | CHECK `IN ('active','inactive')` |
| `created_at` | |

### `audit_log`

| Column | Notes |
|---|---|
| `id`, `created_at` | |
| `username` | text, not a foreign key — survives user deletion |
| `action` | NOT NULL, e.g. `ML Task Finish: Train Rice Model (Decision Tree)` |
| `target` | e.g. `rice`, `train_rice`, a username |
| `status` | DEFAULT `'Success'` |
| `details` | free text |

This table is also the **only durable record of model training history** — the
`ML Task Start:` / `ML Task Finish:` pairs are matched to reconstruct it
(`app/model_analysis.py:530-555`). There is no jobs table. Row count grows with use; read it
with the command above rather than relying on a figure quoted here.

### `model_versions`

| Column | Notes |
|---|---|
| `id`, `created_at` | |
| `track` | CHECK `IN ('rice','crops')` |
| `version_label` | e.g. `rice_v20260722_162643` |
| `archive_dir` | relative path under `models/versions/` |
| `metrics_json` | nested `{crop: {model: metrics}}` |
| `trained_by` | username |
| `active` | 0/1 — one active row per track |
| `dataset_fingerprint` | added by migration; JSON `{key: sha256_prefix}` |

Row count and the active labels change with every retrain, so they are not frozen here.
Read the current state with:

```bash
python -c "import sqlite3; [print(r) for r in sqlite3.connect('predictions.db').execute('SELECT track, version_label, active FROM model_versions ORDER BY id DESC LIMIT 5')]"
```

*(At the 2026-07-29 audit: 13 rows; active `rice_v20260727_013709` and
`crops_v20260717_131248`.)*

### The three lightweight migrations

```python
cols = {row[1] for row in conn.execute("PRAGMA table_info(predictions)")}
if 'rainfall' not in cols:
    conn.execute("ALTER TABLE predictions ADD COLUMN rainfall REAL")
if 'predicted_by' not in cols:
    conn.execute("ALTER TABLE predictions ADD COLUMN predicted_by TEXT")

mv_cols = {row[1] for row in conn.execute("PRAGMA table_info(model_versions)")}
if 'dataset_fingerprint' not in mv_cols:
    conn.execute("ALTER TABLE model_versions ADD COLUMN dataset_fingerprint TEXT")
```

Idempotent, dependency-free, and run on every boot. Pre-existing rows keep
`NULL` and render as `—` — never back-filled with a guess.

---

## 6. Service Modules — `app/`

Sixteen modules, 6,300 lines.

| Module | Lines | Role | Writes? |
|---|---|---|---|
| `__init__.py` | 147 | App factory, schema init, admin seeding | DB schema |
| `auth.py` | 133 | Login/logout, session, RBAC decorators | session, audit |
| `routes.py` | 1,316 | All DSS pages + 2 APIs | `predictions` |
| `admin.py` | 910 | All 47 admin routes | delegates |
| `db.py` | 43 | Connection factory + audit writer | `audit_log` |
| `datasets.py` | 503 | Dataset CRUD, backups, fingerprints, atomic writes | **CSV files** |
| `dataset_validation.py` | 365 | Value rules, cleaning, preparation | via `prepare()` |
| `mlops.py` | 759 | Training runner, versioning, verification, rollback | **models, `model_versions`** |
| `dataset_profile.py` | 323 | Dataset Intelligence engine | ❌ |
| `dataset_dictionary.py` | 231 | Column dictionary | ❌ |
| `eda_analysis.py` | 737 | Data Understanding engine (14 sections) | ❌ |
| `data_preparation_analysis.py` | 889 | Data Preparation engine (16 sections) | ❌ |
| `model_analysis.py` | 698 | Model Understanding engine (16 sections) | ❌ |
| `prediction_analysis.py` | 528 | Prediction Intelligence engine (10 sections) | ❌ |
| `research_analysis.py` | 481 | Research Validation aggregator (10 sections) | ❌ |
| `system_health.py` | 591 | System Excellence diagnostics (10 sections) | ❌ |

### The four write services

**`db.py`** — deliberately tiny (43 lines) so `auth`, `admin` and `routes` can
all import it without a circular dependency. Two functions:

```python
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row     # dict-like row access
    return conn

def log_action(action, target='', status='Success', details='', username=None):
    ...
    try:
        ...INSERT...
    except sqlite3.Error:
        pass                            # auditing must never break the action
```

**`datasets.py`** — owns the column contract, backups and atomic writes. Its
docstring states five design rules:

> 1. Every dataset has a hard-coded column contract taken from the ML pipeline —
>    a corrupted file can never redefine the contract.
> 2. All reads use `dtype=str` + `keep_default_na=False` so values round-trip
>    byte-for-byte.
> 3. A timestamped backup is written before EVERY mutation.
> 4. Writes are atomic: temp file in the same directory + `os.replace`.
> 5. A module lock serialises backup → read → mutate → write.

**`dataset_validation.py`** — owns the *value-level* rules and reuses the
project's own logic rather than duplicating it:

```python
import feature_engineering as fe                       # shared classifiers
from build_crop_datasets import MANGO_STAGES, EGGPLANT_STAGES
from pest_taxonomy import CROP_OUTBREAKS               # canonical vocabulary
from data_preprocessing import MONTH_MAP               # month-name map
```

**Separation of concerns:** `datasets.py` owns the *column contract, backups and
file writes*; `dataset_validation.py` receives an already schema-checked
DataFrame and returns cleaned/rejected rows. This split is what keeps the two
modules free of a circular import.

**`mlops.py`** — the training runner. Its opening docstring states the key
guarantee:

> *"It never duplicates any training logic: every task is dispatched through
> `scripts/run_admin_task.py`, which calls the same `run_*()` entry points that
> `run_pipeline.py` uses."*

---

## 7. The ML Package — `src/`

Twenty-five modules. The ones that matter:

### Pipeline modules (run in order)

| Module | Input | Output |
|---|---|---|
| `data_preprocessing.py` | `data/raw/pest_data.csv` + `weather_data.csv` | `data/processed/merged_data.csv` |
| `feature_engineering.py` | `merged_data.csv` | `features.csv` + 3 encoder `.pkl` files |
| `train_model.py` | `features.csv` | `pest_model.pkl`, `severity_model.pkl`, `feature_cols.pkl`, `test_split.pkl` |
| `evaluate_model.py` | the models + `test_split.pkl` | `evaluation_results.json` |
| `train_crop_rf.py` | `mango_training.csv`, `eggplant_training.csv` | 6 crop `.pkl` files + `crop_models_report.json` |

### Inference modules

| Module | Role |
|---|---|
| `predict.py` | Rice inference; imports `build_inference_row` from `feature_engineering` |
| `predict_crops.py` | Mango/Eggplant inference; validates the feature contract; catches all exceptions and falls back |
| `rule_based.py` | The expert-system fallback (650 lines of documented agronomic rules + advice text) |
| `ood_check.py` | Applicability-domain disclosure against `training_ranges.json` |

### Reference and analysis modules

| Module | Role |
|---|---|
| `pest_taxonomy.py` | Pest/Disease taxonomy + `CROP_OUTBREAKS` — the single source for the outbreak vocabulary |
| `analytics.py` | Descriptive statistics + Linear Regression + SARIMA (1,027 lines) |
| `build_training_ranges.py` | Produces `training_ranges.json` |

### Generators — deliberately NOT web-reachable

| Module | Produces |
|---|---|
| `build_pest_dataset.py` | The Rice synthetic observations |
| `build_crop_datasets.py` | The Mango/Eggplant synthetic observations |

Neither appears in `mlops.TASKS`. **Nobody can regenerate the training data from
a browser.** This is an intentional integrity boundary.

### Experiment and comparison modules

`compare_models.py`, `train_random_forest.py`, `train_dt_balanced.py`,
`plot_model_comparison.py`, `experiment_rainfall.py`,
`experiment_pest_augmentation.py`, `calibrate_weather.py`, `fetch_nasa_power.py`,
`build_weather_dataset.py` — used to produce `model_comparison.json` and the
seven figures in `comparison_output/`. Run from the terminal, not the web app.

---

## 8. Pipeline 1 — The Dataset Pipeline

### The write path

```
Admin uploads a CSV
      │
      ▼
app/admin.py :: dataset_import(key)
      │
      ▼
app/datasets.py :: prepare_import(key, file_storage)
      │
      ├── pd.read_csv(dtype=str, keep_default_na=False, encoding='utf-8-sig')
      │     ↳ ParserError / EmptyDataError / UnicodeDecodeError
      │       → DatasetError, file UNTOUCHED
      │
      ├── _schema_error(key, list(raw.columns))
      │     names + ORDER must match expected_columns exactly
      │     ↳ mismatch → state 'Validation Failed', file UNTOUCHED
      │
      ├── dataset_validation.clean_and_validate(key, raw)
      │     ├─ trim every text cell
      │     ├─ month name → integer (via data_preprocessing.MONTH_MAP)
      │     ├─ canonicalise Pest / Growth_Stage / Crop (case-insensitive)
      │     ├─ coerce numerics (invalid → NaN)
      │     ├─ per-row validation (bounds, cross-field, vocabulary)
      │     ├─ drop_duplicates()
      │     └─ returns (clean_df, rejected_df, summary)
      │
      ├── _save_rejected(key, rejected)  → backups/datasets/<key>/rejected_*.csv
      │
      ├── if final_row_count == 0 → 'Validation Failed', return (no write)
      │
      └── with _write_lock:
            ├── backup(key)                       → backups/datasets/<key>/
            ├── _backup_rice_artifacts()          (rice only)
            ├── dataset_validation.prepare(key, clean)
            │     rice     → fe.run_feature_engineering()   ← the REAL pipeline
            │     mango    → re-derive 4 engineered columns
            │     eggplant → re-derive 4 engineered columns
            │     weather  → identity
            ├── _atomic_write(prepared, key)      temp + os.replace
            ├── _verify_prepared(key)             reopen, check columns + rows
            │     ↳ fail → _restore_active() + _restore_rice_artifacts() + raise
            └── _invalidate_caches()
```

### Validation rules (`dataset_validation.py`)

**Numeric bounds — crop datasets:**

| Column | Min | Max | Optional? |
|---|---|---|---|
| `Year` | 1900 | 2200 | no |
| `Month` | 1 | 12 | no |
| `temp` | 0 | 60 | no |
| `tempmax` | 0 | 65 | no |
| `tempmin` | −5 | 60 | no |
| `humidity` | 0 | 100 | no |
| `rainfall` | 0 | — | no |
| `Area_Affected` | 0 | — | **yes** — only real anchors carry it |

**Numeric bounds — weather dataset** (deliberately wide, because the file is in
Fahrenheit): `tempmax` 0–140, `tempmin` 0–120, `temp` 0–130, `humidity` 0–100,
`precip` ≥ 0. Every weather numeric is optional; only `datetime` is required.

**Categorical rules:** `Pest` must be in the crop's `CROP_OUTBREAKS` vocabulary ·
`Growth_Stage` must be in the crop's stage map · `Crop` must equal the dataset's
crop · `severity` ∈ {0, 1, 2} · cross-field `tempmax ≥ tempmin`.

**Rejection reports** carry `_row_number` (1-based, as it appeared in the
uploaded CSV), `_reason`, and `_suggestion` produced by
`difflib.get_close_matches(cutoff=0.6)` — e.g. *"did you mean 'Anthracnose'?"*

### Derived columns are never trusted

```python
DERIVED_COLS = {
    'rice':     {'temp_range', 'humidity_risk', 'season',
                 'growth_stage_enc', 'pest_label'},
    'mango':    {'temp_range', 'humidity_risk', 'season', 'growth_stage_enc'},
    'eggplant': {'temp_range', 'humidity_risk', 'season', 'growth_stage_enc'},
    'weather':  set(),
}
```

Their uploaded values are ignored and re-derived in `prepare()`. A user cannot
smuggle in a wrong `humidity_risk`.

### The fingerprint mechanism

```python
def fingerprint(key):
    h = hashlib.sha256()
    with open(DATASETS[key]['path'], 'rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()[:16]
```

Streaming read (64 KB chunks) so a large file never loads into memory.
Recorded into `model_versions.dataset_fingerprint` at training time and compared
by `mlops.dataset_matches_model()`.

### The state file

Each dataset has `data/processed/_dataset_state/<key>.json`:

```json
{
  "last_status": "Ready to Retrain",
  "updated_at": "Jul 27, 2026 01:36 AM",
  "summary": { "uploaded_rows": 2153, "valid_rows": 2153,
               "rows_corrected": 0, "duplicates_removed": 0,
               "rows_rejected": 0, "final_row_count": 2153,
               "columns": 21, "processing_seconds": 0.95, ... },
  "rejected_file": null
}
```

Written atomically (temp + `os.replace`), and drives the *"Last preparation"*
chips on the Dataset Management card.

---

## 9. Pipeline 2 — The ML Pipeline

### Two independent tracks

| Track | Datasets | Script | Models |
|---|---|---|---|
| `rice` | `rice` | `train_model.py` + `evaluate_model.py` | 2 Decision Trees |
| `crops` | `mango`, `eggplant` | `train_crop_rf.py` | 4 calibrated Random Forests |

### The Rice track

```python
FEATURE_COLS = ['Month', 'temp', 'tempmax', 'tempmin', 'humidity', 'rainfall',
                'temp_range', 'humidity_risk', 'season', 'growth_stage_enc']

DecisionTreeClassifier(max_depth=6 (pest) | 5 (severity),
                       min_samples_split=4, min_samples_leaf=2,
                       random_state=42)

train_test_split(test_size=0.2, random_state=42, stratify=y)
```

**A subtle and important detail** — the pest model excludes climate-coverage
rows:

```python
def train_pest_model(df):
    if 'synthetic_reason' in df.columns:
        df = df[df['synthetic_reason'] != 'climate_coverage'].copy()
```

The code explains why:

> *"Climate-stress COVERAGE rows are EXCLUDED here: they exist to teach the
> weather→SEVERITY relationship over a wider environmental envelope, and their
> deliberately-widened within-month weather variance would dilute the documented
> pest↔season signal the pest classifier relies on. The pest model therefore
> trains on the realistic seasonal observation rows + real anchors; the severity
> model uses ALL rows including coverage."*

Rice row breakdown *(as verified during the July 29, 2026 system audit)*:
`causal_observation_process` 1,389 · `climate_coverage` 762 · 2 real anchors
= **2,153 total**. The pest model excludes the coverage rows and therefore sees
**1,391 rows**; the severity model sees all **2,153**.

`evaluate_model.py` mirrors this exclusion in its cross-validation, so the CV
number is comparable to the trained model.

### The crops track

```python
RF_KWARGS = {  # models/rf_params.json
  "n_estimators": 300, "max_depth": null, "min_samples_split": 4,
  "min_samples_leaf": 2, "max_features": "sqrt",
  "class_weight": "balanced", "random_state": 42, "n_jobs": -1
}

def _make_estimator():
    return CalibratedClassifierCV(RandomForestClassifier(**RF_KWARGS),
                                  method='sigmoid', cv=5)
```

**Two design decisions worth knowing:**

**1. The production model IS the calibrated estimator.** The script trains a raw
forest first *only* to measure calibration quality, then trains and saves the
calibrated one:

```python
raw = RandomForestClassifier(**RF_KWARGS).fit(X_tr, y_tr)
ll_before = log_loss(y_te, raw.predict_proba(X_te))
model = _make_estimator().fit(X_tr, y_tr)         # ← this is what is saved
ll_after = log_loss(y_te, model.predict_proba(X_te))
```

Both log-loss and a hand-implemented multiclass Brier score are reported
before and after.

**2. Feature importance survives calibration.** `CalibratedClassifierCV` has no
`feature_importances_`, so the script averages across the calibration folds'
base estimators:

```python
elif hasattr(model, 'calibrated_classifiers_'):
    per = [np.asarray(cc.estimator.feature_importances_, dtype=float)
           for cc in model.calibrated_classifiers_ if hasattr(cc, 'estimator')]
    imp = np.mean(per, axis=0) if per else np.zeros(len(cols))
```

**3. Class imbalance is respected, not resampled.** `class_weight='balanced'` is
cost-sensitive; the natural distribution is preserved. The report `note` field
states this and adds the honesty disclaimer:

> *"These RFs largely DISTILL the project's validated expert rules over REAL
> Balanga weather (plus real outbreak anchors). High accuracy therefore reflects
> fidelity to the documented rules, NOT independent field validation."*

### The web-triggered execution path

```
POST /admin/ml/run/<task>
   → mlops.start_task(task, username)
        │
        ├─ acquire _lock; refuse if _job['running']
        ├─ open logs/ml/<task>_<stamp>.log
        ├─ _snapshot_for_rollback(track)   → models/versions/_rollback_<track>/
        ├─ _backup_outputs(task, stamp)    → backups/ml_runs/<task>_<stamp>/
        ├─ ds.backup(rebuilds_dataset)     if the task overwrites a dataset
        ├─ log_action('ML Task Start: …')
        │
        └─ threading.Thread(target=_run).start()
               │
               ├─ subprocess.Popen([sys.executable, '-u',
               │                    'scripts/run_admin_task.py', task],
               │                   cwd=BASE_DIR, stdout=logf,
               │                   stderr=STDOUT)
               ├─ rc = proc.wait()
               ├─ if rc != 0 → 'Failed'
               ├─ phase = 'verifying'; _verify_outputs(task, start_ts)
               ├─ success  → _archive_version(track, username)
               ├─ failure  → _rollback() or _restore_outputs()
               ├─ _clear_prediction_caches()
               └─ log_action('ML Task Finish: …')
```

### Why a subprocess, not an import

Three reasons:

1. **Isolation.** A training crash cannot take the web server down.
2. **No duplicated logic.** `scripts/run_admin_task.py` calls the same `run_*()`
   entry points `run_pipeline.py` uses.
3. **A real log file.** `-u` forces unbuffered output, so the live console can
   stream markers as they are printed.

### Output verification — the part that makes training trustworthy

```python
def _verify_outputs(task, start_ts):
    slack = start_ts - 5                       # small clock slack
    for rel in TASK_VERIFY.get(task, []):
        if not os.path.isfile(pattern):
            problems.append(f'missing expected output {rel}')
        elif os.path.getmtime(pattern) < slack:
            problems.append(f'{rel} was not updated by this run')
    ...
    return (not problems), '; '.join(problems), facts
```

**Exit code 0 is never enough.** Every expected artifact must exist *and* have
been rewritten by that run. It also extracts real facts (chart counts, CSV row
and column counts, metric presence) for the results panel.

### `TASK_OUTPUTS` vs `TASK_VERIFY`

| Constant | Scope | Drives |
|---|---|---|
| `TASK_OUTPUTS` | Broad — includes companion files | The pre-run backup |
| `TASK_VERIFY` | Narrow — only what the run rewrites | The freshness gate |

The code explains the split: `pest_categories.pkl` belongs to the rice archive
but is written by *feature engineering*, and the eggplant pest files are only
written when more than one pest class exists. Verifying the broad list would
produce false failures.

---

## 10. Pipeline 3 — The Prediction Pipeline

```
POST /predict  (or POST /api/predict)
   │
   ├─ validate inputs (routes.py)
   │
   ├─ dispatch by crop
   │    Rice     → predict.predict()
   │    Mango    → predict_crops.predict_mango_ml()
   │    Eggplant → predict_crops.predict_eggplant_ml()
   │
   ├─ RICE PATH  (src/predict.py)
   │    _load_models()  ← 4 artifacts; FileNotFoundError if any is missing
   │    X = build_inference_row(...)     ← imported from feature_engineering
   │    X = X[feature_cols]              ← reorder to the saved contract
   │    pest_idx  = pest_model.predict(X)[0]
   │    pest_proba = pest_model.predict_proba(X)[0]
   │    sev_idx   = sev_model.predict(X)[0]
   │    advice     = PEST_SPECIFIC_ADVICE[pest][severity]
   │    explanation = _build_explanation(...)
   │    ood        = ood_check.check_inputs('Rice', {...})
   │
   ├─ CROP PATH  (src/predict_crops.py)
   │    try:
   │      _load(...)  ← cached joblib loads
   │      _feature_cols()  ← ASSERTS the .pkl matches CROP_FEATURE_COLS
   │      X = _build_crop_row(...)  ← same classify_humidity / classify_season
   │      … predict + predict_proba ×2 …
   │      advice/seasonal/explanation reused from rule_based
   │    except Exception as e:
   │      result = _rule_mango|_rule_eggplant(...)
   │      result['model_backend']   = 'rule_fallback'
   │      result['is_ml']           = False
   │      result['fallback_reason'] = str(e)
   │
   ├─ attach_outbreak_type(result)      ← taxonomy label, post-inference
   ├─ _get_pagasa_advisory(month)       ← displayed context
   └─ _save_prediction(...)             ← ONLY on POST /predict
```

### The preprocessing-parity guarantee

`src/predict.py`'s docstring states it:

> *"This module imports `build_inference_row()` directly from
> `feature_engineering.py` — the same function that was used during training.
> There is no duplicated transform logic here."*

The crop track enforces the same guarantee differently — by asserting the saved
contract:

```python
def _feature_cols():
    cols = _load('crop_feature_cols.pkl')
    if list(cols) != CROP_FEATURE_COLS:
        raise ValueError(f"crop_feature_cols.pkl {list(cols)} != expected …")
    return list(cols)
```

A drift between the trained artifact and the inference code raises immediately —
and, because it raises inside the `try`, degrades to the rule-based fallback
rather than serving a silently wrong prediction.

### The OOD check never overrides

```python
# src/ood_check.py docstring
# IMPORTANT — this is NOT a rule-based prediction override:
#   * It never changes the predicted pest, severity, or confidence.
#   * The trained ML model still produces the prediction exactly as before.
#   * It only ATTACHES an informational warning …
```

It also **degrades silently**: if `training_ranges.json` is missing, it returns
"not flagged" rather than breaking the prediction. `Month` is skipped explicitly
because it is categorical 1–12 and can never be out of range.

### The taxonomy is applied after the model decides

```python
# src/pest_taxonomy.py docstring
# IMPORTANT — this is NOT prediction logic.
#     The machine-learning model alone decides WHICH class is predicted …
#     This module never changes that decision, never selects a class, never
#     alters the risk/severity. It only attaches a static, textbook taxonomy
#     label to the class the model already chose.
```

`CROP_OUTBREAKS` is the single source for the outbreak vocabulary, consumed by
three separate places: the analytics filter cascade, the dataset validator's
accepted `Pest` values, and the prediction badge. It also ships a
`validate_against_models()` helper that cross-checks the taxonomy against what
the models can actually output.

---

## 11. The Analytics & Forecasting Engine

`src/analytics.py` (1,027 lines) is deliberately separate from the classification
pipeline. Its docstring is explicit: *"No classification model is modified or
retrained here."*

### Column canonicalisation — why the page survives a dataset swap

```python
_COL_ALIASES = {
    'Area_Affected': ['area_affected', 'areaaffected', 'area', 'area_ha',
                      'area_has', 'affected_area', 'areaffected', 'hectares'],
    'temp': ['temp', 'meantemp', 'mean_temp', 'tmean', 'temperature', ...],
    ...
}

def _norm_col(s):
    return ''.join(ch for ch in str(s).lower() if ch.isalnum())
```

Normalising to alphanumerics means `Area  Affected`, `area_affected` and
`AreaAffected` all resolve. Month names are converted to integers, and a
wet/dry `season` flag is derived if absent.

### The forecasting target

```python
FORECAST_MIN_MONTHS  = 24   # >= 2 seasonal cycles (SARIMA requirement)
FORECAST_MIN_ACTIVE  = 12   # >= 12 months must carry a real observation
```

The metric is **monthly observation frequency (records per month)**, never
`Area_Affected`. Stated as a module-level constant comment.

### The gap-filling fix

```python
def _monthly_series(df):
    ...
    s = pd.Series(g['Area_Affected'].values, index=idx).sort_index()
    # Observed months can be non-contiguous, so the raw index has no regular
    # frequency. Resample to a continuous month-start grid — empty months become
    # an honest zero — which also stamps a proper 'MS' freq for SARIMA.
    s = s.resample('MS').sum()
    return s
```

**This is the fix for the historical `/analytics` 500 error.** The previous code
assigned `s.index.freq = 'MS'` on a gapped index, which raises `ValueError`.
`_monthly_counts` uses the identical pattern so the two series stay positionally
aligned.

### The two forecast models

| Model | Specification | Notes |
|---|---|---|
| **Linear Regression** | trend index `t` + 11 month dummies (January is the baseline) | Reports slope, intercept, a printable equation, and in-sample R². Requires ≥ 12 points. |
| **SARIMA** | `SARIMAX(1,1,0)(1,1,0)[12]`, `enforce_stationarity=False`, `enforce_invertibility=False` | Requires ≥ 24 points. Returns 95 % confidence bands (clipped at 0) and AIC. |

The purely autoregressive SARIMA order was chosen deliberately, and the reason is
documented in the function docstring:

> *"On a short (~60-point) series the moving-average variants (q/Q = 1) fail to
> converge under non-enforced invertibility and produce a degenerate forecast
> variance (confidence bounds exploding to astronomically large values). The AR
> specification converges cleanly, has a far lower AIC, and yields realistic
> confidence intervals — no result is clipped or falsified; only the model order
> was changed to a stable one."*

### The transparent fallback ladder

```
Crop + Pest   →   Crop only   →   (insufficient: honest message)
```

Month, Year and Barangay are reported as **inapplicable** with written reasons
rather than silently ignored:

```python
dropped.append({'filter': 'Barangay', 'value': barangay,
                'reason': 'historical pest records are not geo-tagged '
                          'at barangay level'})
```

Broadening from *Crop + Pest* to *Crop only* materially changes the series, so it
requires `confirm_broaden=1` — the UI turns this into a *[Broaden Analysis]*
button.

### The humidity priority chain

```python
def resolve_monthly_humidity(month, sub=None):
    1. the processed dataset (features.csv)
    2. the auxiliary Weather Data file's monthly mean
    3. a Philippine-climatology fallback
    returns (value, source_label)
```

The source label is surfaced in the UI, so the reader always knows where the
number came from.

---

## 12. The Seven Read-Only Analysis Engines

| Engine | Module | Sections | Cache signature |
|---|---|---|---|
| Dataset Intelligence | `dataset_profile.py` | 10 | file SHA-256 + real-records mtime |
| Data Understanding | `eda_analysis.py` | 14 | dataset fingerprints |
| Data Preparation | `data_preparation_analysis.py` | 16 | fingerprints + active versions |
| Model Understanding | `model_analysis.py` | 16 | active versions + model-file mtimes |
| Prediction Intelligence | `prediction_analysis.py` | 10 | pid + fingerprints + versions |
| Research Validation | `research_analysis.py` | 10 | fingerprints + versions + prediction count |
| System Excellence | `system_health.py` | 10 | **none — live every request** |

### The shared contract

Every engine follows the same five rules, stated in each module docstring:

1. **100 % read-only and strictly additive.** No training, no model execution, no
   writes to datasets/models/DB. The export routes write one audit row by design.
2. **Analysis separated from rendering.** The engine emits a JSON-serialisable
   dict; a matching `static/js/*_dashboard.js` draws it.
3. **Reuses, never duplicates.** Each lists exactly which existing modules it
   composes.
4. **No absolute filesystem paths are exposed** — basenames only.
5. **Cached in-process, keyed by a signature** that invalidates automatically.

### The shared JSON-safe helper

```python
from app.eda_analysis import _py
```

`_py()` recursively converts numpy scalars, numpy arrays and pandas types into
plain Python so `jsonify` never fails on a `np.int64`. Written once in
`eda_analysis` and imported by five other engines.

### The composition graph

```
system_health  ──────► research_analysis ──┬──► dataset_profile ──► dataset_dictionary
     │                                     ├──► data_preparation_analysis
     ├──► datasets                         │        └──► eda_analysis (helpers)
     ├──► mlops                            └──► model_analysis ──► mlops
     └──► eda_analysis (_py, MONTH_ABBR)
```

**Research Validation is a pure aggregator** — it calls
`dataset_profile.get_profile()` (×4), `data_preparation_analysis.get_preparation()`
(×3) and `model_analysis.get_model_understanding()` (×3), then formats. Because
those are all fingerprint-cached, the aggregation is cheap after the first call.

### Standard caching implementation

```python
_lock = threading.Lock()
_cache = {}

def get_x(key):
    sig = _signature()
    with _lock:
        hit = _cache.get(key)
        if hit and hit[0] == sig:
            return hit[1]
    payload = _py(_compute(key))       # computed OUTSIDE the lock
    with _lock:
        _cache[key] = (sig, payload)
    return payload
```

**Implementation note.** The expensive computation happens *outside* the lock, so
a slow engine never blocks other requests. The worst case is duplicated work on a
cold cache, never a stall.

---

## 13. Caching Strategy

### Every cache in the system

| Cache | Location | Key | Cleared by |
|---|---|---|---|
| `analytics._crop_records_cache` | module global | none (per process) | `datasets._invalidate_caches()`, `mlops._clear_prediction_caches()` |
| `analytics._crop_provenance_cache` | module global | none | same |
| `analytics._weather_hum_cache` | module global | none | same |
| `predict_crops._CACHE` | module dict | artifact filename | same |
| `ood_check._cache` | module global | none | never (ranges are static) |
| 7 analysis engines | `_cache` dict + `threading.Lock` | fingerprint signature | self-invalidating |

### The two explicit invalidators

```python
# app/datasets.py — after any dataset mutation
def _invalidate_caches():
    import analytics
    import predict_crops
    analytics._crop_records_cache = None
    analytics._crop_provenance_cache = None
    analytics._weather_hum_cache = None
    predict_crops._CACHE.clear()

# app/mlops.py — after any ML task
def _clear_prediction_caches():
    try:
        import predict_crops, analytics
        predict_crops._CACHE.clear()
        analytics._crop_records_cache = None
        ...
    except ImportError:
        pass
```

`predict_crops._CACHE.clear()` is the important one after a retrain — otherwise
the process would keep serving predictions from the **old** in-memory `.pkl`
objects.

### Why the analysis engines need no explicit clearing

Their keys *are* the content:

- Change a CSV → its SHA-256 changes → signature changes → recompute.
- Retrain → the active version label changes → signature changes → recompute.
- Add a prediction → the count changes → Research Validation recomputes.

**There is no manual cache-busting anywhere in the codebase.**

### The one deliberate exception

`system_health.get_system_report()` is **not** cached:

> *"Computed live on each request (a health dashboard must be fresh); the heavy
> sub-engines it calls are themselves fingerprint-cached."*

The cost is bounded because everything expensive underneath is cached.

---

## 14. Reports and Exports

### Fourteen export endpoints, one pattern

```python
result = <engine>.export_report(<args>, kind)
if result is None:
    abort(404)
filename, mimetype, text = result
log_action('<X> Report Export', target=f'{...}/{kind}')
tmp = os.path.join(tempfile.gettempdir(), filename)
with open(tmp, 'w', encoding='utf-8') as f:
    f.write(text)
return send_file(tmp, mimetype=mimetype, as_attachment=True,
                 download_name=filename, max_age=0)
```

**Every export is generated from an already-computed payload.** No model is
re-run, no metric recomputed. The `kind` is validated against a whitelist tuple
*before* any work happens.

| Module | Kinds |
|---|---|
| Model Understanding | `summary` · `evaluation` · `training` · `metrics_csv` |
| Prediction Intelligence | `report` · `csv` |
| Research Validation | `research_summary` · `dataset_summary` · `model_summary` · `validation_summary` · `prediction_summary` · `experiment_history` · `thesis_defense` |
| System Excellence | `release_report` · `health_csv` |

### Generated artifacts outside the web layer

| Artifact | Produced by | Consumed by |
|---|---|---|
| `eda_output/*.png` (12 charts) | `eda.py` | ML Management results panel, System Excellence |
| `EDA_REPORT.md` | `eda.py` | ML Management, System Excellence doc viewer |
| `comparison_output/*.png` (7 figures) | `plot_model_comparison.py` | Model Understanding §10 |
| `models/model_comparison.json` | `compare_models.py` | Model Understanding §10 |
| `models/evaluation_results.json` | `evaluate_model.py` | Dashboard, ML Management, Model Understanding |
| `models/crop_models_report.json` | `train_crop_rf.py` | the same three |
| `models/training_ranges.json` | `build_training_ranges.py` | OOD check, Prediction Intelligence |

### `eda.py` structure

Twelve plot functions plus a Markdown report builder. `main()` prints four
section markers — `LOAD`, `AGGREGATE`, `PLOTS`, `REPORT` — which are **exactly
the strings the live console's step regexes match**:

```javascript
eda: { pre: [
  { label: 'Loading dataset',      re: /^\s*LOAD\s*$/ },
  { label: 'Computing statistics', re: /^\s*AGGREGATE\s*$/ },
  { label: 'Generating charts',    re: /^\s*PLOTS\s*$/ },
]}
```

It also degrades gracefully: if matplotlib is not installed it prints a warning,
skips the plots, and still writes the report.

---

## 15. Shared Frontend Components

### Sixteen JavaScript modules

| File | Loaded on | Role |
|---|---|---|
| `main.js` | every page (`base.html`) | i18n dictionary + toggle, onboarding modal, probability bars |
| `ui_common.js` | every page (`base.html`) | collapse memory, chart resize, tooltips |
| `login.js` | login | password visibility toggle |
| `analytics_dashboard.js` | `/analytics` | filters, charts, Leaflet map, forecast fetch |
| `crop_intelligence.js` | `/crop-intelligence` | charts + crop switching |
| `admin_datasets.js` | dataset pages | import modal, row editor |
| `admin_ml.js` | `/admin/ml` | live console, timers, results rendering |
| `admin_users.js` | `/admin/users` | modal population |
| `admin_backups.js` | `/admin/backups` | the `RESTORE` typed-confirmation gate |
| `dataset_intelligence.js` | Dataset Intelligence | section rendering |
| `eda_dashboard.js` | EDA | 14 sections, Chart.js + CSS-grid heatmap |
| `data_preparation_dashboard.js` | Data Preparation | 16 sections |
| `model_understanding_dashboard.js` | Model Understanding | 16 sections |
| `prediction_intelligence_dashboard.js` | Prediction Intelligence | 10 sections |
| `research_validation_dashboard.js` | Research Validation | 10 sections |
| `system_excellence_dashboard.js` | System Excellence | 10 sections |

### `templates/partials/ui.html` — seven Jinja macros

```jinja
{% from "partials/ui.html" import page_header, advisory, next_action,
   stat_tile, empty_state, loading_block, error_banner with context %}
```

| Macro | Renders |
|---|---|
| `page_header(title, lede, icon, sub, …)` | Standard header with an optional `{% call %}` action area |
| `advisory(text, icon)` | The read-only reassurance banner |
| `next_action(text, tone)` | The "what to do next" strip |
| `stat_tile(label, value, tone, sub)` | A single KPI tile |
| `empty_state(title, hint, icon)` | Standard empty state |
| `loading_block(text, id)` | Spinner + message |
| `error_banner(id)` | An initially hidden alert |

The `with context` import keeps `request` and `url_for` available inside the
macros. Each accepts an optional `*_i18n` key so translated strings work.

### `ui_common.js` — three cross-cutting concerns

**1. Per-session collapse memory.** Every collapse state is stored in
`sessionStorage` under `'p8-collapse:' + location.pathname`, so a page reopens
the way you left it during a session.

**2. Chart resize on reveal.** A Chart.js canvas rendered inside a hidden
container sizes itself to zero width. The module listens for
`shown.bs.collapse` and calls `chart.resize()`:

```javascript
document.addEventListener('shown.bs.collapse', function (e) {
  if (!e.target || !window.Chart || !Chart.getChart) return;
  e.target.querySelectorAll('canvas').forEach(function (cv) {
    var ch = Chart.getChart(cv);
    if (ch) { ch.resize(); }
  });
});
```

This was a real bug (0 × 0 canvases in collapsed sections) and is listed under
*resolved* in the System Excellence Maintenance Center.

**3. Tooltip initialisation** for any `[data-bs-toggle="tooltip"]`.

All three degrade silently if `sessionStorage` or `Chart` is unavailable.

### `main.js` — the i18n layer

| Attribute | Swaps |
|---|---|
| `data-i18n` | `innerHTML` |
| `data-i18n-ph` | placeholder text |
| `data-i18n-sev` | Low / Moderate / High |
| `data-i18n-season` | Wet / Dry |
| `data-i18n-dynamic` | Python-generated advice, seasonal context, PAGASA text |

Dynamic keys are computed server-side at prediction time:

```python
result['advice_key']   = f"advice-{_pest_slug}-{result['severity'].lower()}"
result['seasonal_key'] = f"seasonal-{_pest_slug}"
result['pagasa_key']   = f"pagasa-adv-{month}"
```

**Honest limitation:** a JavaScript dictionary, not server-side
internationalisation. A missing Filipino key leaves the English text in place.

---

## 16. The Design System

`static/css/style.css` — 1,122 lines, three `:root` blocks layered
chronologically.

### Block 1 — original brand colours

```css
:root {
  --green-dark:  #1a4731;
  --green-mid:   #198754;
  --green-light: #d1e7dd;
  --font-main:   'Inter', system-ui, sans-serif;
}
```

### Block 2 — extended palette and elevation

```css
:root {
  --green-darker: #143524;   --green-accent: #20c997;
  --ink:          #1f2d27;   --muted:        #6c757d;
  --surface:      #ffffff;   --surface-alt:  #f4f7f5;
  --radius-lg:    0.9rem;
  --shadow-sm:    0 1px 3px rgba(16,40,28,.06), 0 1px 2px rgba(16,40,28,.04);
  --shadow-md:    0 6px 22px rgba(16,40,28,.10);
  --line:         #e6ebe7;
}
```

### Block 3 — the Phase 8 token layer

An **additive** layer whose header explains its purpose:

> *"Consolidates the previously ad-hoc neutrals, type sizes and status colors
> into one token set … Tokens formalize values already in use, so nothing shifts
> visually."*

| Category | Tokens |
|---|---|
| Surfaces & text | `--surface-sunken`, `--border`, `--text`, `--text-muted`, `--text-subtle` |
| Status pairs | `--success-bg/-fg`, `--warning-bg/-fg`, `--danger-bg/-fg`, `--info-bg/-fg`, `--neutral-bg/-fg` |
| Type scale | `--fs-display` 2rem · `--fs-h1` 1.6 · `--fs-h2` 1.32 · `--fs-h3` 1.12 · `--fs-body` 0.95 · `--fs-sm` 0.82 · `--fs-xs` 0.72 |
| Weights | `--fw-regular` 400 · `--fw-medium` 500 · `--fw-semibold` 600 · `--fw-bold` 700 |
| Spacing | `--space-1` 0.25rem … `--space-6` 2rem |
| Radii | `--radius-sm` 0.5rem · `--radius-md` 0.7rem · `--radius-lg` 0.9rem |

The token layer collapsed roughly **eight off-whites, ten greys and thirty
ad-hoc font sizes** into one named set.

### Accessibility

A WCAG 2.4.7 focus ring applies to every interactive element:

```css
a:focus-visible, button:focus-visible, .btn:focus-visible,
input:focus-visible, select:focus-visible, .nav-link:focus-visible,
.dropdown-item:focus-visible, [tabindex]:focus-visible {
  outline: 2px solid var(--green-accent);
  outline-offset: 2px;
  border-radius: 3px;
}
```

### Shared component classes

`.page-head` / `.page-title` / `.page-lede` · `.dss-advisory` · `.next-action` ·
`.stat-tile` · `.empty-state` · `.loading-block` · `.error-banner` · `.eyebrow`
(aliasing several older per-page classes) · `.fade-rise` / `.fade-rise-2` /
`.fade-rise-3` (staggered entrance animations) · `.lift` (hover elevation).

---

## 17. Navigation

### Three levels

**Level 1 — the global navbar** (`base.html`): 7 DSS links + Administration
dropdown (admins only) + Help + account menu + language toggle. The active link
is highlighted by comparing `request.endpoint`:

```jinja
<a class="nav-link {% if request.endpoint == 'main.predict_view' %}active{% endif %}"
```

The Administration item highlights on any admin page via
`request.endpoint.startswith('admin.')`.

**Level 2 — the in-page jump navigation.** Every multi-section admin module
renders a jump-nav from its section registry:

```jinja
<nav class="eda-jumpnav">
  {% for anchor, num, icon, title in eda_sections %}
  <a href="#eda-{{ anchor }}" data-jump="{{ anchor }}">
    <i class="bi {{ icon }} me-1"></i>{{ num }}. {{ title }}</a>
  {% endfor %}
</nav>
```

**Level 3 — cross-page deep links.** Pages point forward through the CRISP-DM
sequence:

| From | To | Trigger |
|---|---|---|
| Dataset Management | Dataset Intelligence | *"View Dataset Intelligence"* (`?dataset=<key>`) |
| Dataset Management | Data Preparation | *"Continue to Data Preparation"* |
| Dataset Management | ML Management | *"Open ML Management"* (only when Ready to Retrain) |
| Data Preparation | Dataset Management / ML Management | Prepare / Retrain buttons |
| ML Management | Model Understanding | header button |
| Model Understanding | ML Management | header button |

---

## 18. Concurrency, Atomicity and Safety Patterns

### Pattern 1 — atomic file write

```python
def _atomic_write(df, key):
    tmp = path + '.tmp'
    try:
        df.to_csv(tmp, index=False, encoding='utf-8', lineterminator='\n')
        for attempt in range(5):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 4:
                    raise DatasetError('The dataset file is currently in use …')
                time.sleep(0.2)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
```

`os.replace` is atomic on the same volume. The retry loop exists because on
Windows the rename fails while another handle (for example a download still
streaming) holds the destination open.

The same discipline is applied to the state JSON and to the database restore.

### Pattern 2 — module-level write lock

```python
_write_lock = threading.Lock()

def add_row(key, form):
    with _write_lock:
        row = _validate_and_rederive_row(...)
        bak = backup(key)
        df  = read_df(key)
        df.loc[len(df)] = row
        _atomic_write(df, key)
        _invalidate_caches()
    _mark_changed(key)
```

Serialises backup → read → mutate → write. Documented as a single-process
assumption.

### Pattern 3 — single-job lock

```python
with _lock:
    if _job['running']:
        return False, f"Another operation ({_job['label']}) is still running…"
    _job.update(running=True, task=task, ...)
```

`_job` is a module-level dict; every read and write is inside `_lock`. The
background thread updates it the same way.

### Pattern 4 — backup before every mutation

| Operation | Backup taken |
|---|---|
| Dataset add/edit/delete/import | `backups/datasets/<key>/<stem>_<stamp>.csv` |
| Rice prepare | + the three encoder `.pkl` files |
| ML task | `backups/ml_runs/<task>_<stamp>/` (relative paths preserved) |
| Training task | + `models/versions/_rollback_<track>/` |
| Database restore | `predictions_pre_restore_<stamp>.db` |

Collision-safe naming:

```python
n = 1
while os.path.exists(dest):
    dest = os.path.join(dest_dir, f'{stem}_{stamp}_{n}{ext}')
    n += 1
```

### Pattern 5 — verify, then restore on failure

Both the dataset pipeline (`_verify_prepared`) and the ML pipeline
(`_verify_outputs`) verify **after** writing and restore on failure. Success is
never assumed from the absence of an exception.

---

## 19. The Security Model

### What is defended, and how

| Threat | Defence | Location |
|---|---|---|
| SQL injection | Parameterised queries everywhere; no string interpolation of values | all modules |
| Session fixation | `session.clear()` before setting identity | `auth.py` |
| Open redirect | `_safe_next()` rejects anything not starting with a single `/` | `auth.py` |
| Path traversal | `secure_filename` **plus** an explicit containment check | 6 file routes |
| Arbitrary file read | 7-file whitelist on the documentation route | `system_health.doc_path` |
| Malicious upload (CSV) | Hard schema contract + per-row validation + 16 MB cap | `datasets.py` |
| Malicious upload (DB) | Magic bytes + `PRAGMA integrity_check` + required-table check | `admin.py` |
| Privilege escalation | Blueprint guard + server-side own-role lock | `admin.py` |
| Admin lockout | 5 UI guards + database-level reseed | `admin.py`, `__init__.py` |
| Stale sessions | User row re-read on every request | `auth.py` |
| Accidental destruction | Modal confirmations + a typed `RESTORE` gate | templates + JS |
| Unaudited actions | `log_action()` on every mutation, including failures | `db.py` |

### Password storage

`werkzeug.security.generate_password_hash` (PBKDF2-SHA256 with a per-password
salt by default) and `check_password_hash`. Plaintext passwords are never
stored, logged or echoed.

### Known gaps — disclose these, do not hide them

| Gap | Honest framing |
|---|---|
| No rate limiting / lockout | Out of scope for a single-machine municipal deployment; every attempt is audited |
| No CSRF tokens | No Flask-WTF; mitigated by same-site session cookies and an admin-only surface. **A genuine gap for a public deployment.** |
| No HTTPS enforcement | Deployment concern, not application code |
| Debug mode defaults on | `wsgi.py` documents that `FLASK_DEBUG=0` is required for any machine reachable by others, because the interactive debugger allows remote code execution |
| Audit log not tamper-proof | Append-only in practice, but anyone with filesystem access could edit `predictions.db` |
| Single-process locking | Correct for one worker; a multi-worker deployment would need file locking |

---

## 20. House Rules and Conventions

Follow these when extending the project.

### Rule 1 — no Jinja inside editor-validated regions

Jinja is kept out of inline `style` attributes, `<style>` blocks and executable
`<script>` blocks. Instead:

| Need | Technique |
|---|---|
| Dynamic width | `data-pct` attribute + a CSS class; JavaScript sets the width |
| Dynamic colour | a CSS class such as `.risk-high` |
| Passing data to JS | a **JSON data island** |

```html
<!-- Initial job state for the page script (data island — never executed). -->
<script type="application/json" id="ml-init-data">{{ job | tojson }}</script>
```

```css
/* Probability bar width is set from a data-pct attribute by main.js (keeps Jinja
   out of inline style attributes per the project convention). */
.proba-bar { width: 0; transition: width .4s ease; }
```

The payoff is zero editor/linter problems and no disabled validators.

### Rule 2 — single source of truth, always imported

| Concept | Defined once in | Imported by |
|---|---|---|
| Feature list (Rice) | `train_model.FEATURE_COLS` | `dataset_dictionary`, `data_preparation_analysis` |
| Feature list (crops) | `predict_crops.CROP_FEATURE_COLS` | the same, plus validated against the `.pkl` |
| Feature formulas | `feature_engineering` | `dataset_validation`, `data_preparation_analysis` |
| Outbreak vocabulary | `pest_taxonomy.CROP_OUTBREAKS` | `dataset_validation`, analytics filters, prediction badge |
| Growth-stage maps | `feature_engineering.GROWTH_STAGE_ORDER`, `build_crop_datasets.MANGO_STAGES` / `EGGPLANT_STAGES` | `dataset_validation`, `predict_crops` |
| Column contracts | `datasets.DATASETS[key]['expected_columns']` | validator, dictionary, verification |
| Month-name map | `data_preprocessing.MONTH_MAP` | `dataset_validation` |

### Rule 3 — the section registry drives the template

Define sections once as a Jinja `{% set %}` list of tuples. The jump-nav and the
section shells both iterate it, so they cannot drift.

### Rule 4 — engines emit data, JavaScript renders it

Never build HTML in Python. Never compute a statistic in Jinja.

### Rule 5 — disclose, never override

Applies to the OOD check, the fallback tags, the "no baseline yet" fingerprint
state and the forecast scope panel. When the system cannot be certain, it says
so rather than silently choosing.

### Rule 6 — no absolute paths in any payload

Every engine exposes basenames or `BASE_DIR`-relative paths only.

### Rule 7 — documentation obligation

The project maintains a standing rule that `AUTH_RBAC_DEVELOPER_AUDIT.md` and
`AUTH_RBAC_IMPLEMENTATION_REPORT.md` are updated with every change.

---

## 21. Extension Guide

### Add a new crop

1. Build its training CSV with the same 21-column contract.
2. Register it in `datasets.DATASETS` and `datasets.TRACK_OF`.
3. Add its classes to `pest_taxonomy.TAXONOMY` and `CROP_OUTBREAKS`.
4. Add its stage map to `dataset_validation.STAGE_MAP_OF` and `CROP_OF`.
5. Add a predictor in `predict_crops.py` and (optionally) a rule fallback.
6. Add it to `routes.CROP_TYPES` and `GROWTH_STAGES_BY_CROP`.
7. Extend `train_crop_rf.run()` and `mlops.TRACK_FILES` / `TRACK_DATASETS`.
8. Add it to `model_analysis.TRACKS` and `prediction_analysis.CROP_MAP`.

### Add a new pest or disease class

1. Add it to `pest_taxonomy.TAXONOMY` (category, detail, agent, icon) and to the
   crop's `CROP_OUTBREAKS` list.
2. Add advice text to the relevant `_*_PEST_ADVICE` dictionary.
3. Add seasonal context to `_*_SEASONAL_CONTEXT`.
4. Add an i18n slug in `routes._ADVICE_SLUG`.
5. Ensure training rows exist for the class, then **retrain** — otherwise the UI
   would offer a class the model cannot predict.

### Add a new analysis section

1. Write `_sN_<name>(...)` in the engine, returning a plain dict.
2. Add it to the engine's `_compute()` sections dict.
3. Add a tuple to the template's `{% set %}` registry.
4. Add a renderer branch in the matching `*_dashboard.js`.

No route change is needed — the `/data` endpoint returns whatever the engine
emits.

### Add a new ML task

1. Add an entry to `mlops.TASKS` (label, script, icon, description, warning,
   `train_track`).
2. Add `TASK_OUTPUTS` and, if it differs, `TASK_VERIFY`.
3. Add a branch to `scripts/run_admin_task.py`.
4. Optionally add step markers to `admin_ml.js`'s `TASK_STEPS`.
5. Optionally add a results branch in `mlops.task_results()`.

### Add a new managed dataset

1. Add an entry to `datasets.DATASETS` with the full `expected_columns` list.
2. Add validation metadata to `dataset_validation` (`CROP_OF`, `STAGE_MAP_OF`,
   `DERIVED_COLS`) and a `prepare()` branch.
3. Add column metadata to `dataset_dictionary`.
4. Map it in `datasets.TRACK_OF` and `mlops.TRACK_DATASETS` if it feeds a model.

---

## 22. Known Technical Debt

Stated in `system_health._s7_maintenance()` and verified in the code.

| Item | Status | Detail |
|---|---|---|
| **Stale Known Issue entry** | ⚠️ **Fix before defense** | Still lists the `/analytics` 500 as open; it is fixed (`resample('MS')`) and `/analytics` returns 200 |
| Single-process file locking | Accepted | Fine for the thesis dev/demo setup; a multi-worker deployment needs file locking |
| Forgot-password is admin-driven | By design | A deliberate placeholder, not an oversight |
| Request latency not instrumented | Pending | The engine discloses this in `request_latency_note` |
| No PDF export | Pending | Reports are Markdown/CSV; no PDF generator is bundled |
| Deployment hardening | Pending | Multi-worker locking, monitoring, health checks for a production WSGI deployment |
| No CSRF tokens | Not listed, but real | Would matter for a public deployment |
| `features.csv` diverged from `merged_data.csv` | Operational | 2,153 rows on disk vs 467 from the script path — running the `features` task would revert it |
| `EDA_REPORT.md` stale | Operational | Reports 467 rows; re-run the EDA task |
| `crops` track has no fingerprint baseline | Cosmetic | Archived before the column existed; reports "no baseline yet" honestly |

### Resolved items (already fixed, listed for completeness)

- Chart.js 0 × 0 canvases in collapsed sections — fixed by `ui_common.js`.
- Model performance display gaps — precision/recall and all-crop feature
  importance now shown.
- The `/analytics` frequency error — fixed in `src/analytics.py`.

---

## 23. Thesis Defense Notes

### 23.1 The architecture answer in 60 seconds

> *"It is a five-layer Flask application. Presentation is Jinja plus vanilla
> JavaScript with no build step. Routing is three blueprints — auth, main and
> admin — each with a single `before_request` guard. Services live in `app/`:
> four that write, and seven read-only analysis engines that each emit a JSON
> dict which a matching JavaScript module renders. The domain layer lives in
> `src/` and never imports `app/`, which is why the whole CRISP-DM pipeline runs
> from a terminal with no web server. Persistence is a four-table SQLite
> database, four managed CSVs, and versioned `.pkl` model artifacts."*

### 23.2 Questions you will be asked

**Q: "Why no ORM?"**
> Four tables, simple queries, and every statement is parameterised. An ORM would
> add a mapping layer to explain and defend without removing any real complexity.
> The trade-off is deliberate, not an omission.

**Q: "Why did you write your own migrations?"**
> There are three of them, all additive column adds. `_init_db()` inspects
> `PRAGMA table_info` and adds what is missing, idempotently, on every boot. That
> also means a restored database that predates a column repairs itself. Alembic
> would be correct at a larger scale; here it would be more machinery than
> problem.

**Q: "How do you know training and inference use the same transforms?"**
> Two mechanisms. For Rice, `predict.py` imports `build_inference_row()` from
> `feature_engineering.py` — the same function used during training, so there is
> literally no second copy. For the crops, the saved `crop_feature_cols.pkl` is
> asserted equal to the in-code contract at load time; a drift raises
> immediately.

**Q: "Why run training in a subprocess?"**
> Three reasons: a training crash cannot take the web server down; the dispatcher
> calls the same `run_*()` entry points that the command-line pipeline uses, so no
> logic is duplicated; and unbuffered subprocess output gives a real log file that
> the live console streams.

**Q: "How does your caching stay correct?"**
> The cache keys are the content. Each engine's signature is built from the
> dataset SHA-256 fingerprints plus the active model version labels, and where
> relevant the prediction count. Any import, edit, retrain or new prediction
> changes the signature, so the cache invalidates itself. There is no manual
> cache-busting anywhere. The health dashboard is deliberately uncached because it
> must be fresh.

**Q: "What are the security weaknesses?"**
> Three I would name before you do. There are no CSRF tokens, which would matter
> for a public deployment; there is no rate limiting on login, though every
> attempt is audited; and debug mode defaults on, which `wsgi.py` explicitly
> documents as unsafe for a machine reachable by others. What *is* defended:
> parameterised SQL, session-fixation and open-redirect guards, two-layer path
> containment on every file route, a hard schema contract on uploads, and
> validated database restores.

**Q: "Why is `src/` separate from `app/`?"**
> A one-way dependency. `src/` knows nothing about Flask, sessions or HTTP, which
> means the entire CRISP-DM pipeline runs headless via `run_pipeline.py`. It also
> means the web layer can be replaced without touching the science.

### 23.3 The strongest architectural talking points

| Point | Why it lands |
|---|---|
| **One-way `src/` ← `app/` dependency** | The research is runnable without the web app |
| **Single source of truth, imported not re-typed** | Seven concepts each defined exactly once |
| **Content-addressed caching** | Correctness by construction, no invalidation bugs |
| **Verify-then-restore in both pipelines** | Success is proven, never assumed |
| **Subprocess isolation for training** | No duplicated logic, no server risk, a real log |
| **Analysis/rendering separation** | Every engine is testable as a pure function |
| **The section registry pattern** | Navigation and content cannot drift apart |
| **No Jinja in validated regions** | Zero editor problems, no disabled linters |

---

## Part 5 Checklist

Confirm you can explain, without notes:

- [ ] The five layers and the one-way dependency rule
- [ ] What `create_app()` does, in order
- [ ] Why `_init_db()` runs on every boot
- [ ] The three-guard before-request chain
- [ ] The four tables and the three lightweight migrations
- [ ] Which four service modules write, and what the other twelve do
- [ ] All twelve stages of the dataset pipeline
- [ ] Why the Rice pest model excludes `climate_coverage` rows
- [ ] Why the production crop model is the *calibrated* estimator
- [ ] Why training runs in a subprocess
- [ ] `TASK_OUTPUTS` vs `TASK_VERIFY`
- [ ] The preprocessing-parity guarantee, for both tracks
- [ ] Why `resample('MS')` fixed the analytics error
- [ ] The SARIMA order choice and its documented justification
- [ ] Every cache in the system and how each is invalidated
- [ ] The seven house rules
- [ ] The six named security gaps

---

*Part 5 of 13 — PestDSS Developer Training Guide*
*Next: `06_System_Workflow.md` — the complete lifecycle from dataset upload to
research report, with every transition explained.*
