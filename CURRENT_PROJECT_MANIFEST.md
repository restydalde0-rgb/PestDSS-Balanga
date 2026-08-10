# CURRENT_PROJECT_MANIFEST.md

**PestDSS Bataan — Pest & Crop Disease Outbreak Decision Support System**
Study area: Balanga City, Bataan, Philippines.

**Manifest generated:** 2026-08-03
**Live state re-verified:** 2026-08-10 (read-only; forecast, database-count and `tests/`
facts refreshed — see §1.3, §1.4, §2.9, §2.13)
**Method:** derived by inspecting the **live filesystem, live source code, and the live
SQLite schema** of `B:\PestDASHBOARD`. Route counts come from `app.url_map`; table facts
come from a **read-only** (`mode=ro`) connection to `predictions.db`.

**Nothing was executed that changes state.** No training run, no forecast backtest, no
prediction, no dataset write, no version activation, no database write. The Flask app was
instantiated once against a throw-away **copy** of the database (via `PESTDSS_DB_PATH`)
purely to enumerate routes.

**Secrets policy:** no password, password hash, API key, or session secret appears in this
document. Where a credential or key *exists*, only the variable name and its file are named.

> ### Read this before trusting older documents
> Several older documents in this repo are still accurate in spirit but stale in detail.
> Three concrete conflicts found during this audit — the live filesystem wins:
>
> 1. **`PROJECT_STATUS.md`, `ARCHITECTURE.md`, `CHANGELOG.md` DO NOT EXIST.** `app/routes.py`
>    line 5 still says "see verification in PROJECT_STATUS.md". That file is gone.
> 2. **`forecast_versions` is no longer empty.** `AUTH_RBAC_IMPLEMENTATION_REPORT.md` §31.5
>    states "`forecast_versions` still holds 0 rows". It now holds **4 rows, two of them
>    ACTIVE** — `forecast_rice_v20260730_231850` (Rice) and `forecast_mango_v20260803_230818`
>    (Mango). This describes **this machine's** database only; see the live-vs-clean-clone
>    note in §1.4.
> 3. **The `docs/thesis_training/` parts say "Part X of 13"** in their own headers, but
>    **15 parts exist** (Parts 10–15 were added later and the banner was never updated).

---

# PART 1 — CURRENT SYSTEM SNAPSHOT

## 1.1 Flask blueprint structure (current)

The application factory is `app/__init__.py :: create_app()`. There are exactly **three
blueprints**, plus Flask's built-in static endpoint.

| Blueprint | Object defined in | `url_prefix` | Rules | Access rule |
|---|---|---|---|---|
| `auth` | `app/auth.py` | *(none)* | 2 | Public (the only unauthenticated pages) |
| `admin` | `app/admin.py` | `/admin` | 58 | `@admin_required` on every view |
| `main` | `app/routes.py` | *(none)* | 11 | `@main.before_request _require_login` — any signed-in role |
| `static` | Flask built-in | `/static` | 1 | Public |

Wiring order in `create_app()`: CSRF (`flask_wtf.CSRFProtect`) → display filters →
`_init_db()` → `app.before_request(load_logged_in_user)` → register `auth`, `admin`, `main`
→ context processor injecting `current_user` → 403 and CSRF error handlers.

**Total registered rules: 72.**

## 1.2 Recount of every registered route (from `app.url_map`)

### `auth` blueprint — 2 rules
| Methods | Rule | Endpoint |
|---|---|---|
| GET, POST | `/login` | `auth.login` |
| GET | `/logout` | `auth.logout` |

### `main` blueprint — 11 rules (all require login)
| Methods | Rule | Endpoint | Template / Output |
|---|---|---|---|
| GET | `/` | `main.index` | `index.html` |
| GET | `/about` | `main.about` | `about.html` |
| GET | `/analytics` | `main.analytics_view` | `analytics.html` |
| GET | `/crop-intelligence` | `main.crop_intelligence` | `crop_intelligence.html` |
| GET | `/dashboard` | `main.dashboard` | `dashboard.html` |
| GET | `/history` | `main.history` | `history.html` |
| GET, POST | `/predict` | `main.predict_view` | `predict.html` — **the only route that creates predictions** |
| GET | `/api/analytics/crop-modules` | `main.api_crop_modules` | JSON |
| GET | `/api/help` | `main.api_help` | JSON |
| POST | `/api/predict` | `main.api_predict` | JSON (read-only inference; does **not** save) |
| GET | `/api/weather` | `main.api_weather` | JSON |

### `admin` blueprint — 58 rules (all admin-only)
| Methods | Rule | Endpoint |
|---|---|---|
| GET | `/admin/audit` | `admin.audit_page` |
| GET | `/admin/backups` | `admin.backups_page` |
| POST | `/admin/backups/create` | `admin.backups_create` |
| GET | `/admin/backups/download/<filename>` | `admin.backups_download` |
| POST | `/admin/backups/restore` | `admin.backups_restore` |
| GET | `/admin/data-preparation` | `admin.data_preparation_page` |
| GET | `/admin/data-preparation/<key>/data` | `admin.data_preparation_data` |
| GET | `/admin/dataset-intelligence` | `admin.dataset_intelligence_page` |
| GET | `/admin/datasets` | `admin.datasets_page` |
| GET | `/admin/datasets/<key>` | `admin.dataset_view` |
| GET | `/admin/datasets/<key>/export` | `admin.dataset_export` |
| POST | `/admin/datasets/<key>/import` | `admin.dataset_import` |
| GET | `/admin/datasets/<key>/profile` | `admin.dataset_profile` |
| GET | `/admin/datasets/<key>/rejected/<filename>` | `admin.dataset_rejected` |
| POST | `/admin/datasets/<key>/rows/<int:rid>/delete` | `admin.dataset_row_delete` |
| POST | `/admin/datasets/<key>/rows/<int:rid>/edit` | `admin.dataset_row_edit` |
| POST | `/admin/datasets/<key>/rows/add` | `admin.dataset_row_add` |
| GET | `/admin/datasets/<key>/status` | `admin.dataset_status` |
| GET | `/admin/eda` | `admin.eda_page` |
| GET | `/admin/eda/<key>/data` | `admin.eda_data` |
| GET | `/admin/forecast` | `admin.forecast_page` |
| GET | `/admin/forecast/<track>/data` | `admin.forecast_data` |
| GET | `/admin/forecast/<track>/export/<kind>` | `admin.forecast_export` |
| POST | `/admin/forecast/<track>/run` | `admin.forecast_run` |
| POST | `/admin/forecast/<track>/validate` | `admin.forecast_validate` |
| GET | `/admin/forecast/status` | `admin.forecast_status` |
| POST | `/admin/forecast/version/<int:vid>/activate` | `admin.forecast_activate` |
| POST | `/admin/forecast/version/<int:vid>/approve` | `admin.forecast_approve` |
| GET | `/admin/forecast/version/<int:vid>/artifact/<filename>` | `admin.forecast_artifact` |
| POST | `/admin/forecast/version/<int:vid>/reject` | `admin.forecast_reject` |
| POST | `/admin/forecast/version/<int:vid>/restore` | `admin.forecast_restore` |
| GET | `/admin/ml` | `admin.ml_page` |
| GET | `/admin/ml/eda-report` | `admin.ml_eda_report` |
| GET | `/admin/ml/eda/<filename>` | `admin.ml_eda_artifact` |
| GET | `/admin/ml/results/<task>` | `admin.ml_results` |
| POST | `/admin/ml/run/<task>` | `admin.ml_run` |
| GET | `/admin/ml/status` | `admin.ml_status` |
| GET | `/admin/model-understanding` | `admin.model_understanding_page` |
| GET | `/admin/model-understanding/<track>/data` | `admin.model_understanding_data` |
| GET | `/admin/model-understanding/<track>/export/<kind>` | `admin.model_understanding_export` |
| GET | `/admin/model-understanding/figure/<name>` | `admin.model_understanding_figure` |
| GET | `/admin/prediction-intelligence` | `admin.prediction_intelligence_page` |
| GET | `/admin/prediction-intelligence/<int:pid>/data` | `admin.prediction_intelligence_data` |
| GET | `/admin/prediction-intelligence/<int:pid>/export/<kind>` | `admin.prediction_intelligence_export` |
| GET | `/admin/prediction-intelligence/list` | `admin.prediction_intelligence_list` |
| GET | `/admin/research-validation` | `admin.research_validation_page` |
| GET | `/admin/research-validation/data` | `admin.research_validation_data` |
| GET | `/admin/research-validation/export/<kind>` | `admin.research_validation_export` |
| GET | `/admin/system-excellence` | `admin.system_excellence_page` |
| GET | `/admin/system-excellence/data` | `admin.system_excellence_data` |
| GET | `/admin/system-excellence/doc/<name>` | `admin.system_excellence_doc` |
| GET | `/admin/system-excellence/export/<kind>` | `admin.system_excellence_export` |
| GET | `/admin/users` | `admin.users_page` |
| POST | `/admin/users/<int:uid>/delete` | `admin.users_delete` |
| POST | `/admin/users/<int:uid>/edit` | `admin.users_edit` |
| POST | `/admin/users/<int:uid>/reset-password` | `admin.users_reset_password` |
| POST | `/admin/users/<int:uid>/toggle-status` | `admin.users_toggle_status` |
| POST | `/admin/users/add` | `admin.users_add` |

**The only 5 mutating route families in the whole app:** `/predict` (POST) writes a
prediction; `/admin/users/*` writes users; `/admin/datasets/*` writes CSVs; `/admin/ml/run/*`
writes models; `/admin/forecast/*` writes forecast versions. Everything else is read-only.

## 1.3 Every current SQLite table

Single database file: **`predictions.db`** (project root, 192,512 B ≈ 188 KB). Path resolution:
`app/db.py :: DB_PATH` and `app/__init__.py :: DB_PATH`, both `os.environ['PESTDSS_DB_PATH']
or <root>/predictions.db`. Created/migrated idempotently by `app/__init__.py :: _init_db()`
on every `create_app()`.

| Table | Rows now | Cols | Purpose | Written by |
|---|---|---|---|---|
| `predictions` | 113 | 26 | One row per **saved** prediction from `/predict`. Columns 1–14 are the request + result; columns 15–26 are **weather-provenance metadata only** and never reach a model. | `app/routes.py :: _save_prediction` |
| `users` | 2 | 7 | Accounts. `role IN ('admin','user')`, `status IN ('active','inactive')`, `username UNIQUE COLLATE NOCASE`. | `app/admin.py`, seed in `_init_db()` |
| `audit_log` | 355 | 7 | Append-only action trail (`username, action, target, status, details`). Also the **source of training history** for Model Understanding. | `app/db.py :: log_action` |
| `model_versions` | 13 | 9 | Registry of archived **classifier** versions. `track IN ('rice','crops')` (a CHECK constraint). `active=1` marks the deployed set. | `app/mlops.py` |
| `forecast_versions` | 4 | 61 | Registry of **statistical forecast** versions — identity, dataset provenance, series shape, readiness, backtest design, candidate metrics, champion, final forecast, and the approval/activation lifecycle. **Deliberately no CHECK constraints** (enums validated in Python). | `app/forecast_ops.py` |
| `sqlite_sequence` | 5 | 2 | SQLite internal AUTOINCREMENT bookkeeping. Not application data. | SQLite |

**Indexes — only two, both on `forecast_versions`:**
- `ux_forecast_active` — `UNIQUE ON forecast_versions(track) WHERE active = 1`. A
  *correctness guarantee*, not a performance tweak: a track can never have two active
  forecasts, enforced by the storage engine rather than by application code.
- `ix_forecast_track_created` — `ON forecast_versions(track, created_at DESC)`, backs the
  version-history list.

**No other table has an index, and there are no foreign keys and no views anywhere.**

## 1.4 Active model / version tracks (live registry state)

### Classifier tracks (`model_versions`)
| Track | Active version | Archive | Covers |
|---|---|---|---|
| `rice` | **`rice_v20260727_013709`** (id 14) | `models/versions/rice_v20260727_013709/` | `pest_model.pkl`, `severity_model.pkl`, `pest_categories.pkl`, `feature_cols.pkl`, `evaluation_results.json` |
| `crops` | **`crops_v20260717_131248`** (id 7) | `models/versions/crops_v20260717_131248/` | Mango + Eggplant pest & severity RFs, categories, `crop_feature_cols.pkl`, `crops_models_report.json` |

11 archived `rice_*` folders, 2 archived `crops_*` folders.

### Forecast tracks (`forecast_versions`)
| Track | Crop | Versions | Active |
|---|---|---|---|
| `forecast_rice` | Rice | 3 | **`forecast_rice_v20260730_231850`** (id 3) |
| `forecast_mango` | Mango | 1 | **`forecast_mango_v20260803_230818`** (id 4) |
| `forecast_eggplant` | Eggplant | **0** | none |

The active Rice forecast: champion **`linear_trend`**, primary metric **MASE = 0.747**
(beats the seasonal-naive baseline by ~25%), horizon 60 months, window **2027-01-01 →
2031-12-01**, `validation_status = passed`, series 156 months / 156 active, built from
`rice` / `features.csv`, engine `1.0.0`. Versions 1 and 2 are `approved` + `superseded`.

The active Mango forecast: champion **`linear_trend`** (runner-up `seasonal_naive`,
delta 0.1702), primary metric **MASE = 0.7998**, MAE 3.031 / RMSE 3.639 / sMAPE 50.26,
80%-interval coverage 0.806 and 95% coverage 0.935, confidence **Strong**, **9 valid
backtest folds**, horizon 60 months, window **2025-01-01 → 2029-12-01**,
`validation_status = passed`, series 2014-01 → 2024-12 (132 months / 132 active / 0 zero),
readiness "Ready with Warnings", built from `mango` / `mango_training.csv` (836 rows,
5 real / 831 generated), engine `1.0.0`. Approved and activated by `admin` on 2026-08-03.

> **Defense-relevant consequence:** on **this machine**, `/analytics` shows a full approved
> package for **Rice and Mango**, and the "No approved forecast" status card for **Eggplant**
> only. That is correct, current behaviour, not a bug.

> **Live system vs clean clone — read this before demonstrating.** The table above describes
> **this machine's** `predictions.db`. A clean clone from GitHub has **no** active forecast
> for any crop, including Mango: `predictions.db` — and with it `forecast_versions`, the only
> place approval and activation are recorded — is intentionally not committed. The
> `models/versions/forecast_*` packages **are** committed, but they are reproducibility /
> thesis artifacts; committing a package does not register or activate it. On a fresh clone
> `/analytics` therefore shows the "No approved forecast" card for **every** crop until an
> administrator runs, approves and activates a version through **Admin → Forecast Model
> Management**. There is no automatic reactivation mechanism and none is implied.

---

# PART 2 — FILE-BY-FILE MANIFEST

Legend for the **Class** field: `runtime-critical` · `training-only` · `admin-only` ·
`read-only analysis` · `frontend` · `test` · `documentation` · `legacy`.

---

## 2.1 Project-root Python files

### `wsgi.py`
- **Type:** Python entry point · **Class:** runtime-critical
- **Purpose:** WSGI/dev entry point that builds the Flask app.
- **Defines:** module-level `app = create_app()`.
- **Used by:** the web server / `python wsgi.py`.
- **Reads:** nothing directly. **Writes:** nothing.
- **Affects:** nothing on its own (UI availability only).
- **Related:** `app/__init__.py`.

### `run_pipeline.py`
- **Type:** CLI script · **Class:** training-only, **legacy** (superseded by `/admin/ml`)
- **Purpose:** Original end-to-end Rice CLI pipeline: preprocess → feature engineering → train → evaluate.
- **Defines:** `main()`.
- **Used by:** a human at a shell. **Not** called by the app — `app/mlops.py` invokes the individual `src/` scripts instead.
- **Reads:** `data/raw/*`, `data/processed/*`. **Writes:** `data/processed/merged_data.csv`, `data/processed/features.csv`, `models/pest_model.pkl`, `models/severity_model.pkl`, `models/test_split.pkl`, `models/evaluation_results.json`.
- **Affects:** prediction behavior · dataset contents · classification models.
- **Related:** duplicates `app/mlops.py` TASKS `preprocess`/`features`/`train_rice`/`evaluate` — **but bypasses versioning, backups and the audit log.** ⚠ dangerous to run.

### `run_rf_pipeline.py`
- **Type:** CLI script · **Class:** training-only, **legacy**
- **Purpose:** Random-Forest comparison pipeline (crop datasets → RF training → model comparison).
- **Defines:** `main()`.
- **Used by:** a human at a shell only.
- **Reads:** `data/processed/*`. **Writes:** `models/pest_model_rf.pkl`, `models/severity_model_rf.pkl`, `models/model_comparison.json`, crop RF artifacts.
- **Affects:** classification models · dataset contents.
- **Related:** `src/build_crop_datasets.py`, `src/train_crop_rf.py`, `src/compare_models.py`. ⚠ dangerous to run.

### `eda.py`
- **Type:** Analysis script (771 lines) · **Class:** read-only analysis / training-only tooling
- **Purpose:** Standalone exploratory data analysis — regenerates the PNG gallery and `EDA_REPORT.md`.
- **Defines:** `load_primary`, `load_real_records`, 12 `plot_*` functions, `build_report`, `main`.
- **Used by:** `scripts/run_admin_task.py` (task `eda`), therefore by `/admin/ml/run/eda`.
- **Reads:** `data/processed/features.csv`, `data/raw/pest_data.csv`, `data/raw/Pest-and-Disease-Data_Balanga-City-Bataan.csv`, `models/evaluation_results.json`, `models/severity_thresholds.pkl`.
- **Writes:** `eda_output/*.png` (12 figures), `EDA_REPORT.md`.
- **Affects:** UI only (the EDA gallery). It **never** touches a model or a dataset.
- **Related:** the newer interactive `app/eda_analysis.py` (`/admin/eda`) is a *different*, additive engine; this PNG gallery is kept alongside it.

### `analyze_data.py`
- **Type:** Ad-hoc console script · **Class:** **legacy**
- **Purpose:** Early console dump of dataset shape/statistics; predates every analysis module.
- **Defines:** `section`, `analyze_df`.
- **Used by:** nothing. **Reads:** `data/` CSVs. **Writes:** nothing.
- **Affects:** nothing. **Related:** fully superseded by `app/eda_analysis.py` and `app/dataset_profile.py`.

---

## 2.2 `app/` — the Flask application (24 modules)

### `app/__init__.py`
- **Type:** Application factory · **Class:** runtime-critical
- **Purpose:** Builds the Flask app, creates/migrates every SQLite table, registers the three blueprints and error handlers.
- **Defines:** `DB_PATH`, `DEFAULT_ADMIN_USERNAME`, `_seed_admin_password()`, `_init_db()`, `create_app()`. ⚠ `DEFAULT_ADMIN_PASSWORD` **no longer exists** — it was removed in the pre-publication hardening pass; there is no password default anywhere in the source.
- **Used by:** `wsgi.py`, `tests/conftest.py`, `scripts/sandbox_analytics_demo.py`, `app/admin.py` (imports `_init_db` for restore).
- **Reads:** env `PESTDSS_DB_PATH`, `PESTDSS_SECRET_KEY`, `PESTDSS_ADMIN_PASSWORD`. **Writes:** all 5 tables' DDL + 2 indexes; seeds one admin **only if zero active admins exist**.
- **Neither credential has a fallback.** No `PESTDSS_SECRET_KEY` → a random per-process key (`secrets.token_hex(32)`) and `config['PESTDSS_SECRET_KEY_SOURCE'] = 'ephemeral'`; sessions then end at every restart. No `PESTDSS_ADMIN_PASSWORD` **at the moment a first admin must be seeded** → `RuntimeError` before the commit, so the database is never half-initialised. An existing active admin means the variable is never consulted.
- **Affects:** database records · UI.
- **Related:** `app/db.py` (must stay in lock-step on `DB_PATH`), `app/auth.py`, `app/admin.py`, `app/routes.py`.

### `app/db.py`
- **Type:** DB helper (51 lines) · **Class:** runtime-critical
- **Purpose:** One shared `sqlite3` connection helper plus the audit-log writer.
- **Defines:** `DB_PATH`, `get_db()`, `log_action(action, target, status, details)`.
- **Used by:** `admin.py`, `auth.py`, `forecast_ops.py`, `mlops.py`, `model_analysis.py`, `prediction_analysis.py`, `research_analysis.py`, `system_health.py`, tests, sandbox script.
- **Reads/Writes:** `predictions.db` — inserts into `audit_log`.
- **Affects:** database records.

### `app/auth.py`
- **Type:** Blueprint (133 lines) · **Class:** runtime-critical
- **Purpose:** Login/logout, session loading, and the two RBAC decorators the whole app depends on.
- **Defines:** blueprint `auth`; `load_logged_in_user`, `login_required`, `admin_required`, `_wants_json`, `_safe_next`, `login`, `logout`.
- **Used by:** `app/__init__.py`; `admin_required` used by every admin view.
- **Reads:** `users` table. **Writes:** `audit_log` (Login/Logout, success and failure); Flask session.
- **Affects:** database records · UI. **Security note:** `_safe_next` blocks open redirects; deactivated accounts are killed mid-session.

### `app/routes.py` (1670 lines) — **the biggest runtime file**
- **Type:** Blueprint · **Class:** runtime-critical
- **Purpose:** Every non-admin page and the three public JSON APIs, including the prediction entry point.
- **Defines:** blueprint `main`; constants `CROP_TYPES`, `BARANGAYS`, `GROWTH_STAGES_BY_CROP`, `MONTH_NAMES`, `PAGASA_MONTHLY`, `OUTBREAK_RECORDS`, `WEATHER_MODES`, `WEATHER_SOURCE_LABELS`; views `index`, `dashboard`, `predict_view`, `analytics_view`, `crop_intelligence`, `history`, `about`, `api_predict`, `api_weather`, `api_help`, `api_crop_modules`; helpers `_save_prediction`, `_build_weather_meta`, `_build_risk_outlook`, `_build_dashboard_insights`, `_build_executive_summary`, `_barangay_risk_summary`.
- **Used by:** `app/__init__.py`.
- **Reads:** `predictions` table; `models/*.pkl` + `models/*.json` (via the predictors); `data/processed/*.csv` (via `analytics`); `static/gis/*.geojson` (barangay names).
- **Writes:** `predictions` table (**only** in `_save_prediction`, called only from `predict_view` POST).
- **Affects:** prediction behavior · database records · UI.
- **Related:** imports `predict`, `predict_crops`, `pest_taxonomy`, `analytics` from `src/`, plus `app.weather_service`, `app.model_metadata`, `app.forecast_active`, `app.help_registry`.
- ⚠ **Stale comment:** the module docstring points at `PROJECT_STATUS.md`, which no longer exists.

### `app/admin.py` (1160 lines)
- **Type:** Blueprint · **Class:** admin-only
- **Purpose:** All 58 administration routes — users, datasets, EDA, data preparation, model understanding, prediction intelligence, research validation, system excellence, backups, ML management, forecast management, audit log.
- **Defines:** blueprint `admin` (prefix `/admin`); `_require_admin`, `_dataset_or_404`, `_forecast_track_or_404`, `_snapshot_db`, `_validate_sqlite_upload`, and one view per route.
- **Used by:** `app/__init__.py`.
- **Reads:** every read-only engine below; `backups/database/*.db`; whitelisted docs.
- **Writes:** `users` (INSERT/UPDATE/DELETE), `audit_log`; DB backup files; delegates dataset/model/forecast writes to `datasets.py` / `mlops.py` / `forecast_ops.py`.
- **Affects:** database records · dataset contents · classification models · forecast models · UI.
- **Related:** the single fan-out point to 12 engine modules.

### `app/display_filters.py`
- **Type:** Jinja filter registry (102 lines) · **Class:** frontend support
- **Purpose:** Presentation-only filters that humanise algorithm names and resolve help keys.
- **Defines:** `algorithm_name`, `help_key`, `register(app)`.
- **Used by:** `app/__init__.py`, `app/model_metadata.py`. **Reads/Writes:** nothing.
- **Affects:** UI only.

### `app/help_registry.py` (1032 lines)
- **Type:** Content registry · **Class:** frontend support / documentation-in-code
- **Purpose:** Single source of every contextual-help popover (English + Filipino), including pest reference cards and the ML glossary.
- **Defines:** `help_key`, `get_registry()`, `_pest_topics`, `_ml_topics`.
- **Used by:** `app/routes.py` (`/api/help`), `app/display_filters.py`.
- **Reads:** `app/model_analysis._s16_help`. **Writes:** nothing.
- **Affects:** UI only. **Related:** `static/js/info_popover.js` consumes it.

### `app/weather_providers.py` / `app/weather_service.py`
- **Type:** Integration layer · **Class:** runtime-critical (Predict page convenience)
- **Purpose:** The three weather input modes. `weather_providers` holds the provider classes; `weather_service` is the thin façade the route calls.
- **Defines:** `WeatherProviderError`, `WeatherProvider`, `HistoricalProvider`, `VisualCrossingProvider`, `WEATHER_CSV`, `BALANGA_LAT/LON`, `VC_CACHE_TTL`; `get_weather()`, `available_years()`.
- **Used by:** `app/routes.py :: api_weather`, indirectly `predict.html`.
- **Reads:** `data/raw/weather_data.csv` (historical mode); the Visual Crossing HTTP API (current mode, key from env `VISUAL_CROSSING_API_KEY`).
- **Writes:** an in-memory 15-minute cache only.
- **Affects:** **UI only.** These values *pre-fill editable form inputs*; the ML pipeline is untouched and identical inputs from any source give an identical prediction.

### `app/model_metadata.py`
- **Type:** Read-only metadata resolver · **Class:** read-only analysis (runtime-attached)
- **Purpose:** The **single source of truth for algorithm labels** — read from the LIVE estimator object, never hardcoded — plus the Predict page's transparency card and review modal metadata.
- **Defines:** `track_algorithms`, `build_prediction_details`, `prediction_review_meta`, `_load_estimator`, `_algorithm_from_artifact`.
- **Used by:** `routes.py`, `admin.py`, `mlops.py`, `model_analysis.py`, `prediction_analysis.py`, `research_analysis.py`, `display_filters.py`.
- **Reads:** `models/*.pkl` (to read `type(estimator).__name__`), `models/training_ranges.json`, `model_versions` via `mlops`.
- **Writes:** nothing.
- **Affects:** UI only — it runs strictly **after** inference.

### `app/datasets.py` (690 lines)
- **Type:** Dataset CRUD engine · **Class:** admin-only
- **Purpose:** Record-level and file-level dataset management with atomic writes, backups, re-derivation, and the dataset↔model fingerprint status.
- **Defines:** `DATASETS` (the 4-key registry), `TRACK_OF`, `BACKUP_ROOT`, `STATE_DIR`, `RICE_ARTIFACTS`, `DatasetError`; `read_df`, `backup`, `fingerprint`, `dataset_status`, `add_row`, `edit_row`, `delete_row`, `prepare_import`, `import_csv`, `pipeline_stages`.
- **Used by:** 13 modules + `scripts/generate_demo_datasets.py`.
- **Reads/Writes:** `data/processed/features.csv`, `mango_training.csv`, `eggplant_training.csv`; `data/raw/Weather Data.csv`; `data/processed/_dataset_state/*.json`; `backups/datasets/**`; Rice encoder artifacts in `models/`.
- **Affects:** dataset contents · (indirectly) classification models · forecast models · UI.
- ⚠ **Key fact:** the Rice dataset is **`data/processed/features.csv`** (the feature-engineering *output*), not a raw file.

### `app/dataset_validation.py`
- **Type:** Validation/cleaning engine · **Class:** admin-only
- **Purpose:** Validates, canonicalises and **re-derives engineered columns** for uploaded/edited rows; produces the rejected-rows CSV.
- **Defines:** `CROP_OF`, `STAGE_MAP_OF`, `DERIVED_COLS`, `PROVENANCE_COLS`, `OPTIONAL_NUMERIC`, `SELF_PERSISTS`; `clean_and_validate`, `prepare`, `prepare_row`, `valid_pests`.
- **Used by:** `datasets.py`, `dataset_dictionary.py`, `dataset_profile.py`, `eda_analysis.py`, `data_preparation_analysis.py`, `prediction_analysis.py`.
- **Reads:** `src/feature_engineering.py` constants, `src/pest_taxonomy.py`. **Writes:** rejected-rows CSVs.
- **Affects:** dataset contents.

### `app/dataset_dictionary.py` / `app/dataset_profile.py`
- **Type:** Read-only engines · **Class:** read-only analysis (admin-only surface)
- **Purpose:** `dataset_dictionary` = per-column meaning/type/ML role. `dataset_profile` = dataset **HEALTH** ("is this ready to train?") — completeness, validity, consistency, coverage, duplicates, validation status.
- **Defines:** `ML_FEATURES_OF`, `ML_TARGETS_OF`, `REQUIRED_OF`, `get_dictionary()`; `REAL_RECORDS_CSV`, `get_profile()`.
- **Used by:** `admin.py`, `data_preparation_analysis.py`, `eda_analysis.py`, `research_analysis.py`.
- **Reads:** the 4 registered datasets + `data/raw/Pest-and-Disease-Data_Balanga-City-Bataan.csv`. **Writes:** nothing.
- **Affects:** UI only.
- **Related:** deliberate split — **Dataset Intelligence = health**, **Data Understanding = analysis**.

### `app/eda_analysis.py` (678 lines)
- **Type:** Read-only engine · **Class:** read-only analysis (CRISP-DM Phase 2)
- **Purpose:** 14 computed EDA sections × 4 datasets, served as JSON to an interactive dashboard.
- **Defines:** `MONTH_ABBR`, `SEV_MAP`, `WET_MONTHS`, `LEAKAGE_CORR`, `IMBALANCE_FLAG`; `get_eda(key)` and `_s1…_s13` builders.
- **Used by:** `admin.py` (`/admin/eda`), and its helpers `_py`/`_typed_frame` are reused by 5 other engines.
- **Reads:** the 4 datasets. **Writes:** nothing. **Affects:** UI only.

### `app/data_preparation_analysis.py` (889 lines)
- **Type:** Read-only engine · **Class:** read-only analysis (CRISP-DM Phase 3)
- **Purpose:** 16 sections exposing the real preparation pipeline: cleaning rules, feature registry, selection, target, leakage checks, readiness, lineage.
- **Defines:** `MIN_TRAIN_ROWS`, `POST_OUTCOME_COL`, `get_preparation(key)`.
- **Used by:** `admin.py`, `research_analysis.py`. **Reads:** datasets + `src/feature_engineering.py` + `src/train_model.py` metadata. **Writes:** nothing. **Affects:** UI only.

### `app/model_analysis.py` (805 lines)
- **Type:** Read-only engine · **Class:** read-only analysis (CRISP-DM Phase 4)
- **Purpose:** 16 sections × 3 tracks explaining the trained classifiers — config, feature importance, confusion matrices, per-class metrics, CV, overfitting proxy, versions, training history.
- **Defines:** `TRACKS`, `ALGO_INFO`, `COMPARISON_FIGS`, `_MODEL_FILES`, `_TRAIN_ACTION`, `_TRAIN_ACTION_ALIASES`, `get_model_understanding`, `export_report`.
- **Used by:** `admin.py`, `help_registry.py`, `model_metadata.py`, `prediction_analysis.py`, `research_analysis.py`.
- **Reads:** `models/evaluation_results.json`, `crop_models_report.json`, `model_comparison.json`, `rf_params.json`, `comparison_output/*.png`, `model_versions`, `audit_log`. **Never loads a `.pkl` to train.**
- **Writes:** nothing. **Affects:** UI only.
- ⚠ **Maintenance rule:** if you rename an ML task label, append the old label to `_TRAIN_ACTION_ALIASES` or Rice training history silently disappears.

### `app/prediction_analysis.py` (543 lines)
- **Type:** Read-only engine · **Class:** read-only analysis (CRISP-DM Phase 5)
- **Purpose:** Explains *why* a **stored** prediction came out as it did — 10 sections per row.
- **Defines:** `RISK_STYLE`, `CROP_MAP`, `SIM_FEATURES`, `list_predictions`, `get_prediction_intelligence`, `export_report`.
- **Used by:** `admin.py`.
- **Reads:** `predictions` table; reuses the **pure generator functions** `predict._build_explanation`, `predict._get_pest_advice`, `rule_based._build_mango/eggplant_explanation`; stored feature importances; prepared CSVs for nearest-neighbour context.
- **Writes:** nothing. **Affects:** UI only.
- ⚠ **Guarantee:** it never loads a `.pkl`, never re-runs a model, and never changes a stored prediction.

### `app/research_analysis.py` (494 lines)
- **Type:** Read-only aggregator · **Class:** read-only analysis (CRISP-DM Phase 6)
- **Purpose:** Composes Phases 2–5 into a thesis-facing validation report with a 6-check readiness composite.
- **Defines:** `RESEARCH_TITLE`, `SYSTEM_VERSION = '6.0'`, `STUDY_AREA`, `CROPS`, `DATASET_KEYS`, `get_research_report`, `export_report`.
- **Used by:** `admin.py`, `system_health.py`. **Reads:** other engines only. **Writes:** nothing. **Affects:** UI only.

### `app/system_health.py` (591 lines)
- **Type:** Read-only diagnostics · **Class:** read-only analysis (Phase 7 / RC1)
- **Purpose:** 10 sections of deployment readiness — health checks, performance, integrity, diagnostics, docs, maintenance, release status.
- **Defines:** `DOC_WHITELIST`, `REPORT_JSONS`, `STORAGE_DIRS`, `get_system_report`, `list_docs`, `doc_path`, `export_report`.
- **Used by:** `admin.py`. **Reads:** file/DB existence checks + Phase 2–6 engines. **Writes:** nothing.
- **Affects:** UI only. ⚠ `DOC_WHITELIST` is the security boundary for `/admin/system-excellence/doc/<name>` — never widen it to a user-supplied path.

### `app/mlops.py` (775 lines) — **classifier lifecycle**
- **Type:** Orchestration engine · **Class:** admin-only, **training-critical**
- **Purpose:** Runs the `src/` pipeline scripts in a background subprocess, verifies outputs, archives + registers versions, and can roll back.
- **Defines:** `TASKS` (6), `TASK_OUTPUTS`, `TASK_VERIFY`, `TRACK_FILES`, `TRACK_DATASETS`, `VERSIONS_DIR`, `ML_LOG_DIR`, `ML_RUN_BACKUP_DIR`, `RUNNER`; `start_task`, `get_status`, `task_results`, `model_status`, `training_readiness`, `dataset_matches_model`, `_archive_version`, `_rollback`.
- **Used by:** `admin.py` + 8 analysis engines (for status/metrics).
- **Reads:** `data/processed/*`, `models/*`, `model_versions`.
- **Writes:** `models/*.pkl`, `models/*.json`, `models/versions/<label>/`, `logs/ml/*.log`, `backups/ml_runs/<task>_<ts>/`, `model_versions`, `audit_log`.
- **Affects:** classification models · dataset contents (`preprocess`/`features`) · database records · prediction behavior.
- ⚠ `TASK_OUTPUTS` ≠ `TASK_VERIFY` — the distinction gates whether a run is reported Success.

### `app/forecast_ops.py` (890 lines) — **forecast lifecycle**
- **Type:** Orchestration engine · **Class:** admin-only, **forecast-critical**
- **Purpose:** Validate → backtest → approve/reject → activate → restore, with full artifact verification and audit.
- **Defines:** `TRACKS` (3), `RUN_STATUSES`, `APPROVAL_STATUSES`, `ACTIVATION_STATUSES`, `COMPOSITIONS`, `REQUIRED_ARTIFACTS` (9 files), `DOWNLOADABLE`, `VERSIONS_DIR`, `LOG_DIR`, `RUNNER`, the `S_*` status strings; `validate_dataset`, `start_backtest`, `approve`, `reject`, `activate`, `restore`, `list_versions`, `active_version`, `verify_package`, `get_status`, `all_track_summaries`.
- **Used by:** `admin.py`, `forecast_sections.py`, tests, sandbox script.
- **Reads:** dataset CSVs, `models/versions/forecast_*/`, `forecast_versions`.
- **Writes:** `forecast_versions`, `models/versions/forecast_*/`, `logs/forecast/*.log`, `audit_log`.
- **Affects:** forecast models · database records · UI.
- ⚠ Enum validation lives in Python **on purpose** (the table has no CHECK constraints) — adding a crop stays a one-line change.

### `app/forecast_active.py` (371 lines) — **the public forecast read path**
- **Type:** Read-only accessor · **Class:** runtime-critical
- **Purpose:** Serves the ACTIVE APPROVED forecast package to `/analytics` without re-running model selection.
- **Defines:** `get_active_package(crop, horizon)`, `comparison_summary(horizon)`, `active_summary()`, `invalidate()`, `_slice`, `_horizon_window`.
- **Used by:** `app/routes.py :: api_crop_modules`, `datasets.py` (cache invalidation), `forecast_ops.py`, tests.
- **Reads:** `forecast_versions` (active row), the version's stored `forecast_output.json`/metrics; dataset fingerprint for staleness.
- **Writes:** an in-process cache only.
- **Affects:** UI only.
- ⚠ `_slice` truncates the stored max-horizon forecast — **switching the displayed horizon can never change the numbers**, which is what makes the approved package reproducible.

### `app/forecast_sections.py` (652 lines)
- **Type:** Read-only page builder · **Class:** admin-only
- **Purpose:** Builds the 14 ordered sections of Forecast Model Management and the 6 export kinds.
- **Defines:** `ORDER` (14 sections), `DEFAULT_OPEN`, `EXPORT_KINDS`, `build(track)`, `export_report`.
- **Used by:** `admin.py`. **Reads:** `forecast_ops` + `src/forecasting` + `src/analytics`. **Writes:** nothing. **Affects:** UI only.

---

## 2.3 `src/` — data, models and statistics (24 modules)

### Runtime inference (loaded by the web app)

#### `src/predict.py`
- **Type:** Inference module (420 lines) · **Class:** runtime-critical
- **Purpose:** **Rice** prediction — pest class + severity + confidence + explanation + advice.
- **Defines:** `predict()`, `_load_models`, `_build_explanation`, `_get_pest_advice`, `SEVERITY_LABELS`, `RISK_COLORS`, `PEST_SPECIFIC_ADVICE`, `PEST_SEASONAL_CONTEXT`, `GROWTH_STAGE_ORDER` (re-exported).
- **Used by:** `app/routes.py` (as `rice_predict`), `app/prediction_analysis.py` (explanation generators only).
- **Reads:** `models/pest_model.pkl` (**Decision Tree**), `models/severity_model.pkl` (**Random Forest**), `models/pest_categories.pkl`, `models/feature_cols.pkl`, `models/training_ranges.json` via `ood_check`.
- **Writes:** nothing. **Affects:** **prediction behavior** · UI.

#### `src/predict_crops.py`
- **Type:** Inference module (292 lines) · **Class:** runtime-critical
- **Purpose:** **Mango and Eggplant** prediction via calibrated Random Forests, with automatic rule-based fallback.
- **Defines:** `predict_mango_ml`, `predict_eggplant_ml`, `crop_runtime_status`, `CROP_FEATURE_COLS`, `MANGO_STAGES`, `EGGPLANT_STAGES`.
- **Used by:** `app/routes.py`, `app/datasets.py`, `app/mlops.py`, `app/model_metadata.py`, `app/dataset_dictionary.py`.
- **Reads:** `models/mango_pest_rf.pkl`, `mango_severity_rf.pkl`, `eggplant_pest_rf.pkl`, `eggplant_severity_rf.pkl`, `*_pest_categories.pkl`, `crop_feature_cols.pkl`, `training_ranges.json`.
- **Writes:** nothing. **Affects:** **prediction behavior** · UI.

#### `src/rule_based.py`
- **Type:** Expert-system fallback (650 lines) · **Class:** runtime-critical (fallback path)
- **Purpose:** Agronomic rule-based Mango/Eggplant prediction used **only** when an RF fails to load or predict; also the source of the crop advice dictionaries.
- **Defines:** `predict_mango`, `predict_eggplant`, `_build_mango_explanation`, `_build_eggplant_explanation`, `_MANGO_PEST_ADVICE`, `_EGGPLANT_PEST_ADVICE`, seasonal-context dicts.
- **Used by:** `src/predict_crops.py`, `app/prediction_analysis.py`, `src/build_crop_datasets.py`.
- **Reads/Writes:** nothing. **Affects:** prediction behavior (fallback only) · UI text.

#### `src/ood_check.py`
- **Type:** Guard (89 lines) · **Class:** runtime-critical
- **Purpose:** Flags out-of-distribution inputs against the recorded training ranges. **The model still predicts** — this only annotates.
- **Defines:** `check_inputs`, `RANGES_PATH`.
- **Used by:** `predict.py`, `predict_crops.py`, `app/model_metadata.py`.
- **Reads:** `models/training_ranges.json`. **Writes:** nothing. **Affects:** UI only.

#### `src/pest_taxonomy.py`
- **Type:** Reference data (173 lines) · **Class:** runtime-critical (labelling only)
- **Purpose:** The **single source** of the Pest vs Disease taxonomy and the Crop→Type→Specific cascade.
- **Defines:** `PEST`, `DISEASE`, `TAXONOMY`, `CROP_OUTBREAKS`, `classify`, `attach_outbreak_type`, `crop_outbreaks`, `validate_against_models`.
- **Used by:** `app/routes.py`, `app/eda_analysis.py`, `app/dataset_validation.py`, `app/help_registry.py`, `analytics.html`, `crop_intelligence.html`.
- **Reads/Writes:** nothing. **Affects:** UI labels only — applied **after** inference; it never changes which class was predicted.

#### `src/feature_engineering.py`
- **Type:** Pipeline stage (249 lines) · **Class:** training-only **+ runtime-critical**
- **Purpose:** Builds `features.csv` for training **and** builds the single inference row at runtime — the same code path, which is what guarantees train/serve consistency.
- **Defines:** `GROWTH_STAGE_ORDER`, `HUMIDITY_LOW_MAX`, `WET_SEASON_START/END`; `build_inference_row` (runtime), `run_feature_engineering` (training), `add_temp_range`, `add_humidity_risk`, `add_season`, `add_severity`, `encode_growth_stage`, `encode_pest_label`.
- **Used by:** 10 modules including `predict.py`, `predict_crops.py`, `app/dataset_validation.py`.
- **Reads:** `data/processed/merged_data.csv`. **Writes:** `data/processed/features.csv`, `models/severity_thresholds.pkl`, `models/pest_label_map.pkl`, `models/pest_categories.pkl`.
- **Affects:** **prediction behavior · dataset contents · classification models.** ⚠ The single most dangerous file in `src/` — a change here silently shifts both training and inference.

### Forecasting

#### `src/forecasting.py` (1583 lines) — **the forecast engine**
- **Type:** Statistical engine · **Class:** runtime-critical + admin-only
- **Purpose:** Pure-statistics observation-frequency forecasting: candidate registry, readiness assessment, rolling backtest, champion recommendation, final fit, validation, diagnostics.
- **Defines:** `ENGINE_VERSION='1.0.0'`, `FORECAST_TRACKS`, `TRACK_DATASET`, `HORIZONS=(12,24,36,60)`, `DEFAULT_HORIZON=12`, `MAX_HORIZON=60`, `SEASONAL_PERIOD=12`, `MIN_MONTHS=24`, `MIN_ACTIVE_MONTHS=12`, `COMPOSITIONS`, the disclaimer strings; classes `FitResult`, `ForecastResult`, `BaseCandidate`, **`SeasonalNaive`**, **`LinearTrend`**, **`Sarima`**; functions `build_series`, `assess_readiness`, `design_backtest`, `run_backtest`, `fold_metrics`, `mase`, `smape`, `recommend_champion`, `final_fit`, `validate_forecast`, `annual_rollup`, `scouting_calendar`, `build_limitations`, `file_fingerprint`, `series_fingerprint`.
- **Used by:** `app/forecast_ops.py`, `app/forecast_active.py`, `app/forecast_sections.py`, `app/admin.py`, `scripts/run_forecast_task.py`, `scripts/verify_forecast.py`, `tests/test_forecast_engine.py`.
- **Reads:** dataset CSVs via `src/analytics`. **Writes:** nothing itself (the runner persists).
- **Affects:** **forecast models** · UI.
- **Three candidates, exactly:** `seasonal_naive` (required MASE baseline), `linear_trend` (OLS trend + 11 monthly dummies, t-based intervals), `sarima` (SARIMAX(1,1,0)(1,1,0)[12] — AR-only *on purpose*; MA variants fail to converge and blow up the variance).

#### `src/analytics.py` (1072 lines)
- **Type:** Analytics + exploratory forecasting engine · **Class:** runtime-critical (read-only)
- **Purpose:** Loads and canonicalises the crop records, computes every descriptive series, and produces the **exploratory** (unapproved, filter-driven) Linear-Regression + SARIMA projections for `/analytics`.
- **Defines:** `FEATURES_CSV`, `REAL_RECORDS_CSV`, `WEATHER_FILE_CSV`, `SOURCE_NOTE`, `DEFAULT_MIN_END_YEAR=2028`, `DEFAULT_HORIZON_YEARS=5`, `FORECAST_MIN_MONTHS=24`, `FORECAST_MIN_ACTIVE=12`, **`EXPLORATORY_HORIZONS=(12,24,36,60)`**, **`DEFAULT_EXPLORATORY_HORIZON=12`**, `clean_exploratory_horizon`; `load_features`, `build_crop_records`, `crop_provenance`, `dataset_provenance`, `historical_trend`, `monthly_pattern`, `seasonal_pattern`, `pest_frequency`, `month_pest_heatmap`, `_monthly_series`, `_monthly_counts`, `_forecast_window`, `linear_regression_forecast`, `sarima_forecast`, `build_all`, `build_forecast_modules`.
- **Used by:** `app/routes.py`, `app/datasets.py`, `app/mlops.py`, `app/forecast_ops.py`, `app/forecast_sections.py`, `src/forecasting.py`, `scripts/run_forecast_task.py`, `tests/test_exploratory_horizon.py`.
- **Reads:** `data/processed/features.csv`, `mango_training.csv`, `eggplant_training.csv`; `data/raw/Pest-and-Disease-Data_Balanga-City-Bataan.csv`; `data/raw/Weather Data.csv`.
- **Writes:** nothing (a `json.dump` exists only in the `__main__` debug block).
- **Affects:** UI only — **no model is trained or loaded here.**
- ⚠ Two horizon systems live side by side and must never be merged: `EXPLORATORY_HORIZONS` (this file, exploratory section) vs `forecasting.HORIZONS` (approved package).

### Training pipeline (run through `/admin/ml`)

| File | Class | Purpose | Writes | Affects |
|---|---|---|---|---|
| `src/data_preprocessing.py` | training-only | Merges raw pest + weather into `merged_data.csv`; column aliasing, climatology humidity fill. | `data/processed/merged_data.csv` | dataset contents |
| `src/train_model.py` | training-only | **Rice hybrid trainer.** `PEST_ALGORITHM='decision_tree'`, `SEVERITY_ALGORITHM='random_forest'`, `RICE_RF_KWARGS`, `FEATURE_COLS`. | `models/pest_model.pkl`, `severity_model.pkl`, `test_split.pkl` | classification models · prediction behavior |
| `src/train_crop_rf.py` | training-only | Mango + Eggplant RF trainer **with probability calibration** (`CALIBRATION_METHOD='sigmoid'`). | `models/{mango,eggplant}_{pest,severity}_rf.pkl`, `*_pest_categories.pkl`, `crop_feature_cols.pkl`, `crop_models_report.json` | classification models · prediction behavior |
| `src/evaluate_model.py` | training-only | Held-out evaluation + CV for the Rice models. | `models/evaluation_results.json` | UI only (metrics display) |
| `src/build_training_ranges.py` | training-only | Recomputes the OOD guard ranges from the current crop tables. | `models/training_ranges.json` | UI only (OOD annotations) |

### Dataset generation (offline, not wired to any route)

| File | Class | Purpose | Writes |
|---|---|---|---|
| `src/build_pest_dataset.py` (721 lines) | training-only ⚠ | Rice observation generator — seasonal Poisson counts + **causal** severity (latent cause; area is an effect) over real weather; `SEED=42`, `W_ENV`, `W_STAGE`, `COVERAGE_PROFILES`. | `data/raw/pest_data.csv` |
| `src/build_crop_datasets.py` (532 lines) | training-only ⚠ | Mango + Eggplant generators over real daily NASA POWER weather; `MINORITY_FLOORS`, `COVERAGE_PROFILES`, stage calendars. | `data/processed/{mango,eggplant}_training.csv` |
| `src/build_weather_dataset.py` | training-only | Aggregates NASA POWER daily → monthly and validates against PAGASA. | `data/raw/weather_data.csv`, `weather_validation_vs_pagasa.csv` |
| `src/fetch_nasa_power.py` | training-only | Downloads NASA POWER daily data for Balanga (lat 14.676 / lon 120.536, 2014–2024). | `data/raw/weather ds/nasa_power_*.csv` + provenance JSON |

### Comparison, experiments and legacy

| File | Class | Note |
|---|---|---|
| `src/compare_models.py` | training-only | Produces `models/model_comparison.json` (DT vs balanced DT vs RF). Reads/writes only comparison artifacts. |
| `src/plot_model_comparison.py` | training-only | Renders `comparison_output/fig1…fig7.png` from that JSON. UI-facing figures only. |
| `src/train_random_forest.py` | **legacy** | Writes `models/pest_model_rf.pkl` / `severity_model_rf.pkl` — **comparison artifacts, not the runtime models.** Only `compare_models.py` and `run_rf_pipeline.py` use it. |
| `src/train_dt_balanced.py` | **legacy** | Writes `models/*_dt_balanced.pkl` — fairness-experiment artifacts only. |
| `src/experiment_rainfall.py` | **legacy** (evidence) | One-off experiment behind `models/rainfall_experiment.json`. Kept as thesis evidence. |
| `src/experiment_pest_augmentation.py` | **legacy** (evidence) | One-off experiment behind `models/pest_augmentation_comparison.json`. |
| `src/calibrate_weather.py` | **legacy / superseded** | Old synthetic-weather calibration. Superseded by `build_weather_dataset.py` (real NASA POWER). Its input `weather_data_raw_synthetic.csv` is also legacy. |

---

## 2.4 `templates/` (25 pages + 2 partials) — all **frontend**, **UI-only** impact

Every page extends `base.html`. Jinja is kept **out of** `<style>` and executable `<script>`
by project convention — server data reaches JS via `data-*` attributes and JSON data islands.

| Template | Lines | Rendered by | JS | Notes |
|---|---|---|---|---|
| `base.html` | 337 | (layout) | `main.js`, `ui_common.js`, `info_popover.js` | Nav, CSRF meta tag, Bootstrap 5.3.2 + Chart.js. Loaded on every page. |
| `index.html` | 250 | `main.index` | — | Landing page. |
| `login.html` | 79 | `auth.login` | `login.js` | Only unauthenticated page. |
| `403.html` | 26 | 403 handler | — | |
| `predict.html` | 912 | `main.predict_view` | `predict_weather.js`, `predict_review.js` | **The prediction form.** Island `#predict-review-data`. |
| `dashboard.html` | 765 | `main.dashboard` | (`main.js`) | Includes `partials/ui.html`. |
| `analytics.html` | **1638** | `main.analytics_view` | `analytics_dashboard.js` | Trends & Forecast. Islands: `analytics-data`, `records-data`, `taxonomy-data`, `gis-config`, `barangay-history-data`. |
| `crop_intelligence.html` | 618 | `main.crop_intelligence` | `crop_intelligence.js` | Islands `ci-*`. |
| `history.html` | 368 | `main.history` | (`main.js`) | Search/export/stats over `predictions`. |
| `about.html` | 340 | `main.about` | — | |
| `admin_users.html` | 273 | `admin.users_page` | `admin_users.js` | |
| `admin_datasets.html` | 247 | `admin.datasets_page` | `admin_datasets.js` | Includes `partials/workflow.html`. |
| `dataset_view.html` | 179 | `admin.dataset_view` | `admin_datasets.js` | Islands `dataset-config/columns/rows`. |
| `admin_dataset_intelligence.html` | 332 | `admin.dataset_intelligence_page` | `dataset_intelligence.js` | Includes `partials/ui.html`. |
| `admin_eda.html` | 117 | `admin.eda_page` | `eda_dashboard.js` | |
| `admin_data_preparation.html` | 116 | `admin.data_preparation_page` | `data_preparation_dashboard.js` | |
| `admin_model_understanding.html` | 117 | `admin.model_understanding_page` | `model_understanding_dashboard.js` | |
| `admin_prediction_intelligence.html` | 102 | `admin.prediction_intelligence_page` | `prediction_intelligence_dashboard.js` | |
| `admin_research_validation.html` | 88 | `admin.research_validation_page` | `research_validation_dashboard.js` | |
| `admin_system_excellence.html` | 93 | `admin.system_excellence_page` | `system_excellence_dashboard.js` | |
| `admin_ml.html` | 416 | `admin.ml_page` | `admin_ml.js` | Islands `ml-init-data`, `ml-algo-data`. |
| `admin_forecast.html` | 206 | `admin.forecast_page` | `forecast_dashboard.js` | Islands `fm-init-data`, `fm-config-data`. |
| `admin_backups.html` | 152 | `admin.backups_page` | `admin_backups.js` | |
| `admin_audit.html` | 127 | `admin.audit_page` | — | |
| **`eggplant.html`** | 507 | **NOTHING** | — | ⚠ **LEGACY / ORPHANED.** No route renders it and no template references it. Superseded by `crop_intelligence.html`. |
| `partials/ui.html` | 70 | (macros) | — | Shared UI macros. |
| `partials/workflow.html` | 50 | (macros) | — | Pipeline/workflow strip. |

---

## 2.5 `static/js/` (20 files) — all **frontend**, **UI-only** impact

| File | Lines | Purpose | Talks to |
|---|---|---|---|
| `main.js` | 1587 | Global behaviour + i18n (EN/FIL via `localStorage['pestdss-lang']`) + shared charts. | — |
| `ui_common.js` | 120 | Phase-8 helpers: per-session collapse memory (`sessionStorage`), chart resize on reveal, tooltips, `window.PestCSRF`. | — |
| `info_popover.js` | 432 | The `data-help` contextual popover system. ⚠ Bootstrap 5 delegates on `document` in the **capture** phase, so interceptors must bind to `window`. | `GET /api/help` |
| `analytics_dashboard.js` | **1685** | Trends & Forecast engine: filters, Leaflet GIS, dynamic charts, approved package, exploratory projection, compare, export. | `GET /api/analytics/crop-modules`, `POST /api/predict`, `static/gis/*` |
| `crop_intelligence.js` | 312 | Historical Intelligence dashboard renderer. | data islands only |
| `predict_weather.js` | 370 | The three weather input modes on Predict. | `GET /api/weather` |
| `predict_review.js` | 258 | Pre-submit confirmation modal. ⚠ Must keep the POST body byte-identical. | reads `training_ranges.json` values passed inline |
| `forecast_dashboard.js` | 984 | Forecast Model Management client: sections, live console, lifecycle buttons. | `/admin/forecast/*` |
| `admin_ml.js` | 969 | ML Management: live console/steps/timer driven by **real** log markers, results panel. | `/admin/ml/status`, `/admin/ml/results/<task>`, `/admin/ml/eda*` |
| `eda_dashboard.js` | 647 | Data Understanding renderer (Chart.js + CSS-grid heatmap). | `/admin/eda/<key>/data` |
| `data_preparation_dashboard.js` | 644 | Data Preparation renderer. | `/admin/data-preparation/<key>/data` |
| `model_understanding_dashboard.js` | 610 | Model Understanding renderer. | `/admin/model-understanding/<track>/data` |
| `dataset_intelligence.js` | 510 | Dataset health report renderer. | `/admin/datasets/<key>/profile` |
| `admin_datasets.js` | 428 | Import modal + Add/Edit record modal. | `/admin/datasets/<key>/*` |
| `prediction_intelligence_dashboard.js` | 399 | Prediction Intelligence renderer. | `/admin/prediction-intelligence/*` |
| `research_validation_dashboard.js` | 365 | Research report renderer. | `/admin/research-validation/data` |
| `system_excellence_dashboard.js` | 364 | System health renderer. | `/admin/system-excellence/data` |
| `admin_users.js` | 57 | Populates user modals from `data-*`. | `/admin/users/*` |
| `admin_backups.js` | 29 | Typed-confirmation gate before restore. | form POST |
| `login.js` | 12 | Password show/hide. | — |

## 2.6 `static/css/`
- **`static/css/style.css`** — 62,953 B, the **only** stylesheet. Base styles + the Phase-8
  design-token layer appended at the end. **Class:** frontend. **Affects:** UI only. Safe to edit.

## 2.7 `static/gis/` — 5 GeoJSON files, **read-only frontend data**
| File | Size | Purpose |
|---|---|---|
| `balanga_barangays.geojson` | 101 KB | Barangay boundaries — drives the Leaflet map and the barangay name list. |
| `balanga_city.geojson` | 18 KB | City outline. |
| `flood_5yr.geojson` | 504 KB | DENR 5-year flood hazard overlay. |
| `flood_25yr.geojson` | 441 KB | DENR 25-year overlay. |
| `flood_100yr.geojson` | 911 KB | DENR 100-year overlay. |

Generated by `scripts/prepare_gis.py` from `Addons DATA/`. Read by `analytics_dashboard.js`
and by `app/routes.py :: _load_gis_barangay_names`. **Affects:** UI only.

---

## 2.8 `scripts/` (6 files)

| File | Class | Purpose | Danger |
|---|---|---|---|
| `run_admin_task.py` | admin-only runner | The subprocess `app/mlops.py` spawns. `TASKS=('eda','preprocess','features','train_rice','train_crops','evaluate')`. | ⚠ **retrains models** |
| `run_forecast_task.py` | admin-only runner | The subprocess `app/forecast_ops.py` spawns: builds the series, runs the rolling backtest, fits the champion, writes all 9 artifacts + `linear_model.pkl`/`sarima_model.pkl`. | ⚠ **creates forecast versions** |
| `prepare_gis.py` | tooling | Simplifies `Addons DATA/` shapes into `static/gis/*.geojson` (tolerances `BRGY_TOL=8e-05` etc.). | UI only |
| `generate_demo_datasets.py` | tooling | Builds the larger demo CSVs in `data/demo_upload/` for the Import demo. Writes **only** to `data/demo_upload/`. | safe |
| `sandbox_analytics_demo.py` | verification | Spins up a **fully isolated** demo (temp DB + `models/versions/_sandbox_*`) so an active approved forecast can be demonstrated **without touching `predictions.db`**. | safe by construction |
| `verify_forecast.py` | verification | Runs the pytest suite plus a forecast smoke check. | safe (tests are sandboxed) |

---

## 2.9 `tests/` (7 files, **237 tests**) — **Class:** test

**Safety contract** (`tests/conftest.py`): `PESTDSS_DB_PATH` is redirected to a temp file
*before* `app` is imported; `pytest_sessionstart` **aborts the entire run** if the resolved
path is ever the live `predictions.db`; forecast artifacts are redirected into
`models/versions/_pytest_<hex>/` and deleted at session end. **No test can create a real
prediction, dataset, model, or active version.**

| File | Tests | Covers |
|---|---|---|
Counts below are the real collected totals (`python -m pytest --collect-only -q`,
2026-08-10 — collection only, no test body executed).

| File | Tests | Covers |
|---|---|---|
| `conftest.py` | 0 | Fixtures `app`, `admin_client`, `staff_client`, `anon_client`, `sandbox_dir`, `series_good/short/sparse`. |
| `test_forecast_engine.py` | 28 | `src/forecasting.py` — backtests, MASE, champion determinism, "champion never auto-activates". |
| `test_forecast_lifecycle.py` | 17 | validate → backtest → approve → activate → restore through `forecast_ops`. |
| `test_forecast_rbac.py` | 93 | Staff are 403 on every `/admin/forecast/*`; forecast module creates no prediction and leaves `model_versions` untouched. |
| `test_analytics_scope.py` | 39 | Approved vs exploratory separation; "All Crops" never becomes Rice; pest filter keeps the crop-level version. |
| `test_exploratory_horizon.py` | 45 | 12/24/36/60 → exactly that many points; default 12; approved package unchanged at every exploratory horizon. |
| `test_security_config.py` | 15 | Admin-seed refusal without `PESTDSS_ADMIN_PASSWORD` (and no password in the error), secret-key source, and backup-restore lockout protection + rollback. |

---

## 2.10 `data/raw/` — source inputs

| File | Shape | Purpose | Class |
|---|---|---|---|
| `Pest-and-Disease-Data_Balanga-City-Bataan.csv` | 6 rows × 11 | **The real government outbreak anchors.** The ground truth behind every "real records" count. | runtime-critical reference |
| `weather_data.csv` | 132 rows × 7 | **Real NASA POWER monthly** (Year, Month, temp, tempmax, tempmin, humidity, rainfall), PAGASA-validated. Used by the Historical weather mode and the crop generators. | runtime-critical |
| `Weather Data.csv` | 15 rows × 33 | A Visual-Crossing-style daily export (°F). **Analytics-only**, registered as dataset key `weather`. | read-only analysis |
| `pest_data.csv` | 467 rows × 16 | Generated Rice observation table — input to preprocessing. | training-only |
| `pest_data_candidate.csv` | 458 rows × 16 | A superseded candidate generation. | **legacy** |
| `weather_data_raw_synthetic.csv` | 120 rows × 5 | Pre-NASA synthetic weather. | **legacy** |
| `mango_pest_data.csv` | 10 rows × 6 | Small mango seed records. | training-only |
| `barangay_balanga.csv` | 10 rows × 4 | Barangay climate reference. | read-only |
| `farmer_interview_dataset.csv` | 18 rows × 5 | Qualitative field-interview evidence. | documentation |
| `balanga_outbreak_records.xlsx` | — | Source workbook for the official records. | documentation |
| `weather ds/` | 14 entries | NASA POWER daily 2014–2024 + 2025–2026 CSVs with provenance JSON, PAGASA municipal/regional monthly CSVs, PNG summaries, `weather_validation_vs_pagasa.csv`. | runtime reference / evidence |

⚠ **`weather_data.csv` ≠ `Weather Data.csv`.** Different files, different units, different
consumers. Confusing them is the classic bug in this project.

## 2.11 `data/processed/` — model-ready tables (the 4 registered datasets)

| File | Rows | Cols | Registry key | Feeds |
|---|---|---|---|---|
| `features.csv` | **2153** | 21 | `rice` | Rice DT/RF training **and** `src/analytics` **and** the `forecast_rice` series |
| `mango_training.csv` | **836** | 21 | `mango` | Mango RF training, analytics |
| `eggplant_training.csv` | **613** | 21 | `eggplant` | Eggplant RF training, analytics |
| `merged_data.csv` | 467 | 16 | *(not registered)* | Intermediate: preprocessing output → feature engineering input |
| `_dataset_state/rice.json` | — | — | — | Last prepare/validate summary + readiness status (`"Ready to Retrain"`, 2153/2153 valid) |

All crop tables carry the provenance columns `is_real`, `source`, `label_source`,
`synthetic_reason`, `generation_method` — this is what makes the real/synthetic disclosure on
every page truthful.

`data/demo_upload/` holds 3 larger CSVs used only for demonstrating the Import flow. Safe.

---

## 2.12 `models/` — artifact names (no binary contents)

### Runtime (loaded during prediction) — ⚠ touching these changes predictions
`pest_model.pkl` (Rice pest, **Decision Tree**) · `severity_model.pkl` (Rice severity,
**Random Forest**) · `pest_categories.pkl` · `feature_cols.pkl` ·
`mango_pest_rf.pkl` · `mango_severity_rf.pkl` · `mango_pest_categories.pkl` ·
`eggplant_pest_rf.pkl` · `eggplant_severity_rf.pkl` · `eggplant_pest_categories.pkl` ·
`crop_feature_cols.pkl` · `training_ranges.json` (OOD guard).

### Pipeline encoders (written by feature engineering)
`severity_thresholds.pkl` · `pest_label_map.pkl`.

### Reports (read by the analysis engines; display only)
`evaluation_results.json` (keys `pest_model`, `severity_model`) · `crop_models_report.json` ·
`model_comparison.json` · `rf_params.json` · `pest_augmentation_comparison.json` ·
`rainfall_experiment.json`.

### Comparison / experiment artifacts — **NOT runtime**
`pest_model_rf.pkl` · `severity_model_rf.pkl` · `pest_model_dt_balanced.pkl` ·
`severity_model_dt_balanced.pkl` · `test_split.pkl`. Referenced only by
`src/compare_models.py`, `src/train_random_forest.py`, `src/train_dt_balanced.py`,
`src/evaluate_model.py`, `run_*_pipeline.py`. **Legacy for runtime purposes.**

> Note: `severity_model.pkl` and `severity_model_rf.pkl` are the same size — consistent with
> the Rice RF severity promotion, where the deployed severity model *is* a Random Forest.
> The **deployed** one is `severity_model.pkl`; the `_rf` copy is a comparison artifact.

## 2.13 `models/versions/` — structure (17 folders, no binaries listed)

Three naming families, one per registry track:

```
models/versions/
├── rice_v<YYYYMMDD_HHMMSS>/          × 11   ← model_versions.track = 'rice'
│     evaluation_results.json, feature_cols.pkl,
│     pest_categories.pkl, pest_model.pkl, severity_model.pkl        (5 files)
├── crops_v<YYYYMMDD_HHMMSS>/         ×  2   ← model_versions.track = 'crops'
│     crop_feature_cols.pkl, crop_models_report.json,
│     mango_pest_rf.pkl, mango_severity_rf.pkl, mango_pest_categories.pkl,
│     eggplant_pest_rf.pkl, eggplant_severity_rf.pkl,
│     eggplant_pest_categories.pkl                                   (8 files)
├── forecast_rice_v<YYYYMMDD_HHMMSS>/ ×  3   ← forecast_versions.track = 'forecast_rice'
│     forecast_config.json, readiness_report.json, monthly_series.csv,
│     candidate_comparison.csv, backtest_results.json, forecast_metrics.json,
│     forecast_output.json, diagnostics.json, provenance.json   ← the 9 REQUIRED_ARTIFACTS
│     + linear_model.pkl, validation.json, run.log              (12 files)
└── forecast_mango_v<YYYYMMDD_HHMMSS>/ × 1   ← forecast_versions.track = 'forecast_mango'
      same 12 files (currently forecast_mango_v20260803_230818)
```

No `forecast_eggplant_*` folder exists yet. Test and sandbox runs create `_pytest_*` /
`_sandbox_*` folders here and delete them on exit.

⚠ **What a clean clone actually receives:** **11** of those 12 files per package. `run.log`
is excluded by the repository-wide `*.log` ignore rule. All **9 `REQUIRED_ARTIFACTS`** are
committed, so `forecast_ops.verify_package()` still passes on a fresh clone — the run log is
a diagnostic, not a required artifact.

## 2.14 `database/`
**Empty directory.** No file, no code path references it. Historical placeholder — the real
database is `predictions.db` at the project root. **Legacy.**

## 2.15 `backups/` — structure

| Path | Contents | Written by |
|---|---|---|
| `backups/database/` | 10 `.db` snapshots: `predictions_backup_<ts>.db` (manual) and `predictions_pre_restore_<ts>.db` (auto, before a restore). | `app/admin.py` |
| `backups/datasets/rice/` (22), `.../weather/` (2) | Timestamped CSV copies taken before every dataset write. | `app/datasets.py :: backup()` |
| `backups/ml_runs/<task>_<ts>/` (24) | Pre-run output snapshots so a failed ML run can be restored. | `app/mlops.py` |
| 10 dated `*_<feature>_<date>/` folders | **Manual developer checkpoints** from earlier build phases (`build_b`, `causal_severity`, `climate_coverage`, `crop_augmentation`, `ml_hardening`, `rf_integration`, `rf_upgrade`, `rice_rainfall`, `forecast_lifecycle`, `docs_checkpoint_*`). Each mirrors a subset of `app/`, `src/`, `models/`, `templates/`, `data/`. | a human |

**Class:** all backup content is **legacy/archival**. Never import from `backups/` — several
folders contain *older* copies of live modules and will silently shadow current behaviour.

## 2.16 `logs/` — structure
| Path | Contents |
|---|---|
| `logs/ml/*.log` | 27 ML task logs, `<task>_<timestamp>.log`. Parsed by `admin_ml.js` for the live console. |
| `logs/forecast/*.log` | 4 forecast run logs, one per forecast version (`run_log_path` in the registry). |
| `logs/*.log` (6) | Ad-hoc dev/browser test server logs (`eda_test_server.log`, `mu_`, `pi_`, `prep_`, `rv_`, `sx_`, `forecast_browser_test.log`). **Legacy.** |
| `flask_stdout.log`, `flask_stderr.log` (root) | Dev-server capture. **Legacy.** |

## 2.17 `docs/` — the thesis training set
`docs/thesis_training/` holds **15 numbered parts** (Parts 1–15, ~13,600 lines total) plus:
- `appendix/Full_Data_Dictionary.md`
- `diagrams/` — `database_schema.{mmd,dot,png,svg}`, `database_schema_full.mmd`,
  `ml_integration_workflow.{mmd,dot,png,svg}`, `README.md`

**Class:** documentation. ⚠ Every part's header still reads "**Part X of 13**" — stale;
Parts 14 and 15 exist.

## 2.18 Root documentation — duplicates and supersessions

| File | Lines | Status |
|---|---|---|
| `AUTH_RBAC_DEVELOPER_AUDIT.md` | 2929 | **CURRENT — the primary developer record.** 26 sections. Permanent rule: every change updates this **and** the implementation report. |
| `AUTH_RBAC_IMPLEMENTATION_REPORT.md` | 1487 | **CURRENT** — 32 narrative sections. ⚠ §31.5's "`forecast_versions` still holds 0 rows" describes the state at the time of that section's work; the live table now holds 4. A dated clarification is appended beneath it. |
| `PROJECT_ROADMAP.md` | 104 | **CURRENT** — CRISP-DM phase tracker. |
| `EDA_REPORT.md` | 299 | **GENERATED** by `eda.py`. Regenerating it is safe. |
| `MODEL_COMPARISON_REPORT.md` | 386 | Evidence for the DT-vs-RF decision. Current but static. |
| `RICE_RF_PROMOTION_REPORT.md` | 127 | Narrow, current: the Rice severity→RF promotion. |
| `PHASE8_UX_REFINEMENT_REPORT.md` | 221 | **Superseded in substance** by report §18 / audit SECTION 20 — kept as a phase record. |
| `DEFENSE_CODE_MAP.md` | 479 | ⚠ **Duplicate/overlapping.** Largely re-covered by `docs/thesis_training/05_Backend_Architecture.md` and this manifest. Verify line numbers before quoting. |
| `DEFENSE_CONNECTIVITY_MAP.md` | 708 | ⚠ **Duplicate/overlapping.** Same caveat; superseded by diagrams F and G below. |
| **`PROJECT_STATUS.md`, `ARCHITECTURE.md`, `CHANGELOG.md`** | — | ⚠ **DO NOT EXIST.** Referenced by `app/routes.py` and by older notes. |

## 2.19 `comparison_output/` and `eda_output/`
- **`comparison_output/`** — 7 PNGs (`fig1_pest_metrics` … `fig7_severity_confusion_matrices`).
  Written by `src/plot_model_comparison.py`; served by `admin.model_understanding_figure`.
  **Read-only analysis / UI.**
- **`eda_output/`** — 12 PNGs (`01_yearly_trend` … `12_rainfall_vs_area`). Written by `eda.py`;
  served by `admin.ml_eda_artifact`. **Read-only analysis / UI.**

## 2.20 Other top-level folders
- **`Addons DATA/`** — raw GIS sources (25 barangay files, 12 flood files, `Bataan (1).geojson`,
  `City_of_Balanga_Capital.geojson`). Input to `scripts/prepare_gis.py`. **Not** served.
- **`Bataan (2)/Bataan/`** — 4 leftover shapefile parts. **Legacy.**
- **`notebooks/`** — **empty.**
- **`.claude/settings.local.json`** — tool permissions for the assistant. Not application code.
- **`requirements.txt`** — flask, Flask-WTF, pandas, numpy, scikit-learn, joblib, openpyxl,
  statsmodels, matplotlib, seaborn, tabulate, pytest.

---

# PART 3 — DIAGRAMS

## A. Complete folder tree

```
B:\PestDASHBOARD\
├── wsgi.py                     ← entry point
├── run_pipeline.py             ← LEGACY CLI training
├── run_rf_pipeline.py          ← LEGACY CLI RF training
├── eda.py                      ← EDA gallery generator
├── analyze_data.py             ← LEGACY
├── predictions.db              ← THE database (5 tables)
├── requirements.txt
├── AUTH_RBAC_DEVELOPER_AUDIT.md        ← primary dev record
├── AUTH_RBAC_IMPLEMENTATION_REPORT.md  ← primary narrative record
├── PROJECT_ROADMAP.md · EDA_REPORT.md · MODEL_COMPARISON_REPORT.md
├── RICE_RF_PROMOTION_REPORT.md · PHASE8_UX_REFINEMENT_REPORT.md
├── DEFENSE_CODE_MAP.md · DEFENSE_CONNECTIVITY_MAP.md   ← overlapping
│
├── app/                        ← Flask application (24 modules)
│   ├── __init__.py  db.py  auth.py  admin.py  routes.py
│   ├── display_filters.py  help_registry.py
│   ├── weather_providers.py  weather_service.py  model_metadata.py
│   ├── datasets.py  dataset_validation.py  dataset_dictionary.py  dataset_profile.py
│   ├── eda_analysis.py  data_preparation_analysis.py  model_analysis.py
│   ├── prediction_analysis.py  research_analysis.py  system_health.py
│   ├── mlops.py                        ← classifier lifecycle
│   └── forecast_ops.py  forecast_active.py  forecast_sections.py   ← forecast lifecycle
│
├── src/                        ← data science layer (24 modules)
│   ├── predict.py  predict_crops.py  rule_based.py  ood_check.py  pest_taxonomy.py
│   ├── feature_engineering.py  data_preprocessing.py
│   ├── train_model.py  train_crop_rf.py  evaluate_model.py  build_training_ranges.py
│   ├── forecasting.py  analytics.py
│   ├── build_pest_dataset.py  build_crop_datasets.py
│   ├── build_weather_dataset.py  fetch_nasa_power.py
│   ├── compare_models.py  plot_model_comparison.py
│   └── train_random_forest.py  train_dt_balanced.py            ← LEGACY
│       experiment_rainfall.py  experiment_pest_augmentation.py ← LEGACY evidence
│       calibrate_weather.py                                    ← LEGACY superseded
│
├── templates/  (25 pages + partials/{ui,workflow}.html)   ← eggplant.html = ORPHANED
├── static/
│   ├── css/style.css           ← the only stylesheet
│   ├── js/   (20 files)
│   ├── gis/  (5 geojson)
│   └── img/  (empty)
│
├── scripts/  run_admin_task.py  run_forecast_task.py  prepare_gis.py
│             generate_demo_datasets.py  sandbox_analytics_demo.py  verify_forecast.py
├── tests/    conftest.py + 6 test modules (237 tests)
│
├── data/
│   ├── raw/        (10 files + weather ds/)
│   ├── processed/  features.csv · mango_training.csv · eggplant_training.csv
│   │               merged_data.csv · _dataset_state/rice.json
│   └── demo_upload/(3 demo CSVs)
│
├── models/   (25 artifacts) + versions/ (11 rice_ · 2 crops_ · 3 forecast_rice_
│                                          · 1 forecast_mango_)
├── database/ (EMPTY — legacy)
├── backups/  database/ · datasets/ · ml_runs/ · 10 manual checkpoints
├── logs/     ml/ (27) · forecast/ (4) · 6 ad-hoc logs
├── docs/thesis_training/ (15 parts + appendix/ + diagrams/)
├── comparison_output/ (7 PNG)   eda_output/ (12 PNG)
├── Addons DATA/ (GIS sources)   Bataan (2)/ (legacy)   notebooks/ (empty)
└── .claude/settings.local.json
```

## B. HTTP request flow

```
Browser
  │
  ▼
wsgi.py  →  app/__init__.py :: create_app()
  │            ├─ CSRFProtect (all POST/PUT/PATCH/DELETE)
  │            ├─ display_filters.register()
  │            ├─ _init_db()          ← CREATE TABLE IF NOT EXISTS × 5, + 2 indexes
  │            └─ register_blueprint(auth, admin, main)
  ▼
before_request:  auth.load_logged_in_user()   → g.user  (from session['user_id'])
  │
  ├── path starts with /login or /logout ─────────────► auth blueprint (public)
  │
  ├── path starts with /admin ────────────────────────► admin blueprint
  │        @admin_required:  no user → 401 JSON (/api) or redirect
  │                          role != 'admin' → 403 JSON or 403.html
  │
  └── anything else ──────────────────────────────────► main blueprint
           @main.before_request _require_login:
                          no user → 401 JSON (/api) or redirect to /login?next=…
  │
  ▼
View function
  ├─ render_template(...)  →  templates/*.html  →  base.html
  │        server data crosses into JS ONLY via data-* attrs and JSON islands
  └─ jsonify(...)          →  fetch() in static/js/*
  │
  ▼
Errors:  403 → 403.html or JSON  ·  CSRFError → JSON 400 or flash + safe redirect
```

## C. Prediction flow

```
predict.html  (form: crop, barangay, month, temp, tempmax, tempmin, humidity,
               rainfall, growth_stage)
   │  optional pre-fill ─► predict_weather.js ─► GET /api/weather
   │                              └─► app/weather_service ─► weather_providers
   │                                     ├─ HistoricalProvider → data/raw/weather_data.csv
   │                                     └─ VisualCrossingProvider → HTTPS (env key)
   │        ⚠ pre-fill writes EDITABLE inputs only — never a model feature
   │
   │  pre-submit ─► predict_review.js  (modal; POST body must stay byte-identical)
   ▼
POST /predict  ──►  app/routes.py :: predict_view()
   │
   ├─ validate (humidity 0–100, tempmax ≥ tempmin, rainfall ≥ 0, crop, barangay)
   │
   ├─ crop == 'Rice'      ─► src/predict.py :: predict()
   │                            ├─ feature_engineering.build_inference_row()
   │                            ├─ models/pest_model.pkl       (Decision Tree)
   │                            ├─ models/severity_model.pkl   (Random Forest)
   │                            └─ ood_check.check_inputs() ← models/training_ranges.json
   │
   ├─ crop == 'Mango'     ─► src/predict_crops.py :: predict_mango_ml()
   │                            └─ mango_pest_rf.pkl + mango_severity_rf.pkl (calibrated)
   │                                 └─ on failure ─► src/rule_based.py :: predict_mango()
   │
   └─ crop == 'Eggplant'  ─► predict_eggplant_ml()  (same shape, eggplant artifacts)
   │
   ▼  the prediction now EXISTS and is final. Everything below is metadata:
   ├─ pest_taxonomy.attach_outbreak_type()   ← Pest vs Disease label only
   ├─ _get_pagasa_advisory(month)            ← PAGASA_MONTHLY reference
   ├─ _build_weather_meta(form)              ← provenance, from hidden fields
   └─ model_metadata.build_prediction_details()  ← algorithm read from the LIVE estimator
   │
   ▼
_save_prediction()  ──►  INSERT INTO predictions   (26 columns: 14 real + 12 provenance)
   │
   ▼
render predict.html with result   ·   later readable at /history
                                  ·   explained at /admin/prediction-intelligence

(POST /api/predict is the same inference WITHOUT the INSERT — used by analytics_dashboard.js
 for the ML Outlook, which is why the Trends page never creates prediction rows.)
```

## D. Dataset → training → model activation flow

```
data/raw/*  (real anchors, NASA POWER weather, generated observation tables)
   │
   │  [offline, not routed]  src/build_pest_dataset.py · build_crop_datasets.py
   │                         src/build_weather_dataset.py ← fetch_nasa_power.py
   ▼
/admin/datasets  ──► app/datasets.py  ──► app/dataset_validation.py
   │   Replace & Prepare:  validate → clean → RE-DERIVE engineered cols
   │                       → rejected-rows CSV → atomic write → backups/datasets/
   │                       → data/processed/_dataset_state/<key>.json
   ▼
data/processed/{features,mango_training,eggplant_training}.csv
   │
   │  SHA-256 fingerprint compared with model_versions.dataset_fingerprint
   ▼
   Status: "Ready to Retrain"  ·  "Needs Retraining"   ← shown, never auto-acted on
   │
   ▼
/admin/ml  ──► app/mlops.py :: start_task(task)
   │              ├─ pre-run snapshot ─► backups/ml_runs/<task>_<ts>/
   │              └─ subprocess ─► scripts/run_admin_task.py
   │                                 ├─ preprocess  → src/data_preprocessing.py
   │                                 ├─ features    → src/feature_engineering.py
   │                                 ├─ train_rice  → src/train_model.py + evaluate_model.py
   │                                 ├─ train_crops → src/train_crop_rf.py
   │                                 ├─ evaluate    → src/evaluate_model.py
   │                                 └─ eda         → eda.py
   │              live progress ─► logs/ml/<task>_<ts>.log ─► admin_ml.js console
   ▼
   _verify_outputs(TASK_VERIFY)   ← gate: nothing is "Success" unless files really appeared
   │       fail ─► _rollback() restores the pre-run snapshot
   ▼
models/*.pkl + models/*.json   (the LIVE artifacts predict.py / predict_crops.py load)
   │
   ▼
_archive_version()  ─► models/versions/<track>_v<ts>/   +   INSERT INTO model_versions
   │                                                        (active = 1, previous → 0)
   ▼
audit_log:  "ML Task Start/Finish: <label>"
   │
   ▼
Next prediction loads the new artifacts.   ⚠ Activation here is IMPLICIT — the newest
successful training becomes active. (Contrast with forecasts, where activation is explicit.)
```

## E. Forecast validation → backtest → approval → activation flow

```
data/processed/<dataset>.csv     (rice → features.csv)
   │
   ▼
POST /admin/forecast/<track>/validate  ──► forecast_ops.validate_dataset()
   │        src/forecasting.build_series()  → monthly observation-frequency series
   │        src/forecasting.assess_readiness() → MIN_MONTHS=24, MIN_ACTIVE_MONTHS=12
   │        audit_log: "Forecast Dataset Validation"
   ▼        ✗ not ready → readiness_status recorded, run refused
POST /admin/forecast/<track>/run  ──► forecast_ops.start_backtest()
   │        ⚠ refuses if an ML task is running (_ml_busy_conflict)
   │        subprocess ─► scripts/run_forecast_task.py
   │             ├─ design_backtest()   rolling origin: min_train / horizon / step / folds
   │             ├─ run_backtest()      3 CANDIDATES, every fold:
   │             │        · seasonal_naive  (required MASE baseline)
   │             │        · linear_trend    (OLS trend + 11 monthly dummies)
   │             │        · sarima          SARIMAX(1,1,0)(1,1,0)[12]
   │             ├─ fold_metrics()      MAE · RMSE · sMAPE · MASE · 80/95 coverage
   │             ├─ recommend_champion()   ⚠ RECOMMENDS ONLY — never auto-activates
   │             ├─ final_fit(MAX_HORIZON=60)   ← fit once at max horizon
   │             ├─ validate_forecast()  → validation.json
   │             └─ writes the 9 REQUIRED_ARTIFACTS + linear_model.pkl + run.log
   │        live progress ─► logs/forecast/<label>.log ─► forecast_dashboard.js
   ▼
   _verify_run_outputs()  ← every required artifact must exist and parse
   ▼
INSERT INTO forecast_versions
   run_status='backtested' · approval_status='draft' · activation_status='never' · active=0
   │
   ▼
POST /admin/forecast/version/<id>/approve    (or /reject)
   approval_status='approved', approved_by, approved_at, approval_note
   audit_log: "Forecast Candidate Approval"
   │
   ▼
POST /admin/forecast/version/<id>/activate   ← A HUMAN DECISION, always
   verify_package()  →  previous active: activation_status='superseded', active=0
                     →  this one:        activation_status='active',     active=1
   ⚠ enforced by the UNIQUE INDEX ux_forecast_active — two active rows are impossible
   audit_log: "Forecast Version Activation"
   │
   ▼
app/forecast_active.get_active_package(crop, horizon)
   └─ _slice(): truncate the stored 60-month forecast to the requested horizon
        ⚠ display horizon can NEVER change the numbers
   │
   ▼
GET /api/analytics/crop-modules ─► analytics.html "Statistical Activity Projection"
   (POST /admin/forecast/version/<id>/restore reactivates an older approved version.)

CURRENT LIVE STATE (this machine, 2026-08-10):
  forecast_rice   → 3 versions, champion linear_trend, MASE 0.747,
                    v20260730_231850 ACTIVE
  forecast_mango  → 1 version,  champion linear_trend, MASE 0.7998,
                    v20260803_230818 ACTIVE
  forecast_eggplant → none
  ⚠ A CLEAN CLONE HAS NONE ACTIVE — predictions.db (and forecast_versions with it)
    is not committed. The committed packages are artifacts, not activations.
```

## F. Database / file dependency map

```
                       ┌───────────────── predictions.db ─────────────────┐
                       │  predictions(113) users(2) audit_log(355)        │
                       │  model_versions(13) forecast_versions(4)         │
                       └──┬───────┬────────┬──────────┬──────────────┬────┘
     writes predictions ──┘       │        │          │              │
     app/routes.py                │        │          │              │
                                  │        │          │              │
     writes users ────────────────┘        │          │              │
     app/admin.py + app/__init__(seed)     │          │              │
                                           │          │              │
     writes audit_log ─────────────────────┘          │              │
     app/db.py :: log_action  (called by admin, auth, │              │
                               mlops, forecast_ops)   │              │
                                                      │              │
     writes model_versions ───────────────────────────┘              │
     app/mlops.py                                                    │
                                                                     │
     writes forecast_versions ───────────────────────────────────────┘
     app/forecast_ops.py

FILES
  data/raw/*  ──► src/data_preprocessing ──► data/processed/merged_data.csv
                                              │
                                              ▼
                       src/feature_engineering ──► data/processed/features.csv
                                              └──► models/severity_thresholds.pkl
                                                   models/pest_label_map.pkl
                                                   models/pest_categories.pkl
  data/processed/features.csv ──┬──► src/train_model.py ──► models/pest_model.pkl
                                │                            models/severity_model.pkl
                                ├──► src/analytics.py  (read-only, /analytics)
                                └──► src/forecasting.py (series for forecast_rice)

  data/processed/{mango,eggplant}_training.csv ──► src/train_crop_rf.py
                                                   ──► models/*_rf.pkl + crop_models_report.json

  models/*.pkl ──► src/predict.py, src/predict_crops.py   (RUNTIME READ)
  models/training_ranges.json ──► src/ood_check.py, app/model_metadata.py

  models/versions/<label>/  ◄── app/mlops.py (classifiers) · app/forecast_ops.py (forecasts)
        └─ pointed at by  model_versions.archive_dir  /  forecast_versions.archive_dir

  backups/database/*.db     ◄── app/admin.py
  backups/datasets/**       ◄── app/datasets.py
  backups/ml_runs/**        ◄── app/mlops.py
  logs/ml/*.log             ◄── app/mlops.py           ─► admin_ml.js
  logs/forecast/*.log       ◄── app/forecast_ops.py    ─► forecast_dashboard.js
  eda_output/*.png          ◄── eda.py                 ─► /admin/ml/eda/<file>
  comparison_output/*.png   ◄── src/plot_model_comparison.py ─► /admin/model-understanding/figure/<name>
  static/gis/*.geojson      ◄── scripts/prepare_gis.py ─► analytics_dashboard.js + routes.py
```

## G. Template → JavaScript → API → engine map

```
PUBLIC (any signed-in role)
 predict.html ──► predict_weather.js ──► GET  /api/weather      ──► app/weather_service
                                                                     └► weather_providers
              ──► predict_review.js  ──► (no API; client-side gate)
              ──► POST /predict      ──► routes.predict_view    ──► src/predict
                                                                     src/predict_crops
                                                                     src/rule_based (fallback)
                                                                     src/ood_check
                                                                     app/model_metadata

 analytics.html ─► analytics_dashboard.js ─► GET /api/analytics/crop-modules
                          │                        └► routes.api_crop_modules
                          │                              ├► src/analytics.build_forecast_modules
                          │                              │      (EXPLORATORY, exp_horizon)
                          │                              ├► app/forecast_active.get_active_package
                          │                              │      (APPROVED, horizon)
                          │                              └► routes._build_risk_outlook
                          ├──► POST /api/predict  ──► routes.api_predict (no DB write)
                          └──► static/gis/*.geojson (Leaflet)

 crop_intelligence.html ─► crop_intelligence.js ─► (JSON islands only; no API)
 dashboard.html · history.html · index.html · about.html ─► main.js (islands only)
 base.html ─► info_popover.js ─► GET /api/help ─► routes.api_help ─► app/help_registry
           ─► ui_common.js (collapse memory, chart resize, CSRF token)

ADMIN
 admin_ml.html ─► admin_ml.js ─► GET /admin/ml/status
                              ─► GET /admin/ml/results/<task>   ──► app/mlops
                              ─► POST /admin/ml/run/<task>      ──► scripts/run_admin_task.py
 admin_forecast.html ─► forecast_dashboard.js
                              ─► GET  /admin/forecast/<track>/data   ──► app/forecast_sections
                              ─► GET  /admin/forecast/status         ──► app/forecast_ops
                              ─► POST /admin/forecast/<track>/validate|run
                              ─► POST /admin/forecast/version/<id>/approve|reject|activate|restore
 admin_datasets.html · dataset_view.html ─► admin_datasets.js
                              ─► /admin/datasets/<key>/import|rows/*  ──► app/datasets
                                                                          app/dataset_validation
 admin_dataset_intelligence.html ─► dataset_intelligence.js ─► /admin/datasets/<key>/profile
                                                                  ──► app/dataset_profile
 admin_eda.html ─► eda_dashboard.js ─► /admin/eda/<key>/data      ──► app/eda_analysis
 admin_data_preparation.html ─► data_preparation_dashboard.js
                              ─► /admin/data-preparation/<key>/data ──► app/data_preparation_analysis
 admin_model_understanding.html ─► model_understanding_dashboard.js
                              ─► /admin/model-understanding/<track>/data ──► app/model_analysis
 admin_prediction_intelligence.html ─► prediction_intelligence_dashboard.js
                              ─► /admin/prediction-intelligence/list|<pid>/data ──► app/prediction_analysis
 admin_research_validation.html ─► research_validation_dashboard.js
                              ─► /admin/research-validation/data ──► app/research_analysis
 admin_system_excellence.html ─► system_excellence_dashboard.js
                              ─► /admin/system-excellence/data   ──► app/system_health
 admin_users.html ─► admin_users.js ─► /admin/users/*            ──► users table
 admin_backups.html ─► admin_backups.js ─► /admin/backups/*      ──► backups/database/
 admin_audit.html ─► (server-rendered)                            ──► audit_log
```

---

# PART 4 — EDIT-SAFETY GUIDE

## 4.1 Safe to edit for UI-only changes
These cannot change a prediction, a dataset, a model, a forecast, or a database record.

- `static/css/style.css` — the only stylesheet.
- All 20 files in `static/js/` **except** the two caveats below.
- All of `templates/` (keep Jinja out of `<style>`/`<script>`; use `data-*` + JSON islands).
- `templates/partials/ui.html`, `templates/partials/workflow.html`.
- `app/display_filters.py` — presentation filters only.
- `app/help_registry.py` — popover copy only.
- The read-only analysis engines, **as long as you only change wording/sections**:
  `app/eda_analysis.py`, `app/data_preparation_analysis.py`, `app/model_analysis.py`,
  `app/prediction_analysis.py`, `app/research_analysis.py`, `app/system_health.py`,
  `app/dataset_profile.py`, `app/dataset_dictionary.py`, `app/forecast_sections.py`.
- `app/model_metadata.py` — runs strictly after inference.
- `app/forecast_active.py` — read path only (**but** don't touch `_slice`'s truncation logic).
- All `.md` documentation.

**Two JS caveats:** `predict_review.js` must keep the submitted POST body byte-identical, and
`info_popover.js` must keep binding interceptors to `window`, not `document` (Bootstrap 5
delegates on `document` in the capture phase).

## 4.2 Dangerous to edit — these change model behaviour

**Tier 1 — changes predictions immediately, no retraining needed:**
- `src/predict.py` · `src/predict_crops.py` · `src/rule_based.py`
- `src/feature_engineering.py` ← **the most dangerous file in the repo:** `build_inference_row`
  serves runtime *and* `run_feature_engineering` builds the training table. A change here
  desynchronises train/serve unless you retrain.
- `models/*.pkl`, `models/*_categories.pkl`, `models/*feature_cols.pkl`, `models/training_ranges.json`
- `app/routes.py :: predict_view` (input validation and dispatch)

**Tier 2 — changes the models the next time training runs:**
- `src/train_model.py` (`PEST_ALGORITHM`, `SEVERITY_ALGORITHM`, `RICE_RF_KWARGS`, `FEATURE_COLS`)
- `src/train_crop_rf.py` (`CALIBRATION_METHOD`, `CROP_FEATURE_COLS`)
- `src/data_preprocessing.py` · `src/build_training_ranges.py`
- `app/mlops.py` (`TASKS`, `TASK_OUTPUTS`, `TASK_VERIFY`, `TRACK_FILES`)
- `scripts/run_admin_task.py`

**Tier 3 — changes datasets, therefore everything downstream:**
- `src/build_pest_dataset.py` · `src/build_crop_datasets.py` · `src/build_weather_dataset.py`
- `app/datasets.py` · `app/dataset_validation.py`
- Any file in `data/processed/` or `data/raw/`

**Tier 4 — changes forecasts:**
- `src/forecasting.py` (candidates, metrics, backtest design, horizons)
- `app/forecast_ops.py` (lifecycle, `REQUIRED_ARTIFACTS`, status enums)
- `scripts/run_forecast_task.py`
- `src/analytics.py` — **`build_forecast_modules` / `_forecast_window` / `EXPLORATORY_HORIZONS`
  drive the exploratory projection only**, but `build_crop_records` feeds the approved series too.

**Tier 5 — changes database structure or access:**
- `app/__init__.py :: _init_db` (schema + the `ux_forecast_active` index)
- `app/db.py` · `app/auth.py` (RBAC decorators guard all 58 admin routes)

## 4.3 Dangerous to RUN during a defense

**Never run these live:**
| Command | Why |
|---|---|
| `python run_pipeline.py` | Retrains Rice **outside** versioning, backups and the audit log. |
| `python run_rf_pipeline.py` | Rewrites RF artifacts and comparison JSON. |
| `python src/train_model.py` / `train_crop_rf.py` / `train_random_forest.py` / `train_dt_balanced.py` | Overwrites live `.pkl` files. |
| `python src/build_pest_dataset.py` / `build_crop_datasets.py` | Regenerates datasets — every count on every page shifts. |
| `python src/feature_engineering.py` / `data_preprocessing.py` | Rebuilds `features.csv` and the encoders. |
| `python scripts/run_admin_task.py <task>` | The raw runner behind ML Management. |
| `python scripts/run_forecast_task.py …` | Creates a forecast version directly. |
| `python src/fetch_nasa_power.py` / `build_weather_dataset.py` | Network fetch; rewrites weather data. |
| `python src/calibrate_weather.py` | **Legacy** — would overwrite real weather with synthetic. |

**Dangerous in the UI during a defense:**
`/admin/ml` → any **Run** button · `/admin/datasets` → **Import / Replace & Prepare / Add /
Edit / Delete** · `/admin/forecast` → **Run Backtest / Approve / Activate / Restore** ·
`/admin/backups` → **Restore** · `/admin/users` → **Delete / Deactivate**.

**Slow but safe:** `python -m pytest` (~8.5 min, fully sandboxed — it aborts if it ever
resolves to the live DB). `python eda.py` only rewrites `eda_output/` + `EDA_REPORT.md`.
`python scripts/sandbox_analytics_demo.py` is isolated by construction.

**Safe to demo freely:** every GET page, `/predict` (creates a row — expected and fine),
every export/download button, every read-only admin dashboard.

## 4.4 What to memorise for the thesis defense

**The seven numbers**
1. **Blueprints:** 3 (`auth`, `admin` `/admin`, `main`) + Flask static. **72 routes** — 58 admin, 11 main, 2 auth, 1 static.
2. **Tables:** 5 real (`predictions` 113 · `users` 2 · `audit_log` 355 · `model_versions` 13 · `forecast_versions` 4) + `sqlite_sequence`. **No foreign keys. Exactly 2 indexes, both on `forecast_versions`.**
3. **Datasets:** Rice `features.csv` **2153** rows · Mango **836** · Eggplant **613**, all 21 columns with 5 provenance columns. Weather is analytics-only.
4. **Rice is a hybrid:** pest = **Decision Tree**, severity = **Random Forest** — because that is what the evaluation supported (severity CV 0.655 > 0.644; the pest DT still beats every RF). Mango and Eggplant = calibrated **Random Forest**.
5. **Forecast candidates: exactly 3** — `seasonal_naive` (the required MASE baseline), `linear_trend`, `sarima`. Active Rice champion = `linear_trend`, **MASE 0.747** (~25% better than the baseline); active Mango champion = `linear_trend`, **MASE 0.7998** (9 valid folds, confidence Strong).
6. **Forecast horizons:** approved package `HORIZONS=(12,24,36,60)`, default 12, fitted once at 60 and **sliced** for display. Exploratory section has its **own** `EXPLORATORY_HORIZONS`, default 12, reset on every page open.
7. **Active versions (this machine):** `rice_v20260727_013709` · `crops_v20260717_131248` · `forecast_rice_v20260730_231850` · `forecast_mango_v20260803_230818`. **Eggplant** has no approved forecast — that is why its card says so. ⚠ On a **clean clone** no forecast is active for any crop, because `forecast_versions` lives in the uncommitted `predictions.db`; the committed packages are artifacts, not activations (§1.4).

**The seven ideas**
1. **Two independent lifecycles.** Classifiers (`model_versions`, activation implicit on successful training) vs forecasts (`forecast_versions`, activation **explicitly human**). They do not share a table — `model_versions.track` has a CHECK constraint SQLite cannot alter, and the two entities share almost no columns.
2. **The champion is recommended, never auto-activated.** There is a test named for it.
3. **Approved vs exploratory is the whole point of `/analytics`.** Approved = versioned, backtested, crop-level. Exploratory = filter-driven, unapproved, horizon-selectable. Their horizons never touch.
4. **The scope is never silently broadened.** A too-thin pest filter produces a consent prompt, not a quiet widening — and no synthetic row is ever generated at runtime.
5. **Metadata is always post-inference.** Weather provenance, taxonomy labels, and the algorithm name are all derived *after* the prediction exists — the algorithm is read from the live estimator object, never hardcoded.
6. **CRISP-DM is literally the admin menu.** Data Understanding → Data Preparation → Modeling → Evaluation → Deployment map to `/admin/eda`, `/admin/data-preparation`, `/admin/model-understanding`, `/admin/prediction-intelligence`, `/admin/research-validation` + `/admin/system-excellence`.
7. **Honest provenance everywhere.** Every crop table carries `is_real` / `source` / `label_source` / `synthetic_reason` / `generation_method`, so the real-vs-synthetic disclosure on every page is computed, not asserted. The real government anchors are the 6 rows in `data/raw/Pest-and-Disease-Data_Balanga-City-Bataan.csv`.

**Five files to be able to open instantly**
`app/routes.py` (`predict_view`, `api_crop_modules`) · `src/predict.py` ·
`src/forecasting.py` (the 3 candidate classes) · `app/forecast_ops.py` (the lifecycle) ·
`app/__init__.py :: _init_db` (the schema).

---

*End of manifest. Generated read-only on 2026-08-03; live forecast, database-count and
`tests/` facts re-verified read-only on 2026-08-10. No project file, dataset, model, version,
or database row was modified in producing or updating it.*
