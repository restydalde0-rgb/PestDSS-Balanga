# PestDSS Full System Inspection Report

**Inspection date:** 2026-08-19 (Asia/Shanghai)  
**Project root:** `B:\PestDASHBOARD`  
**Method:** static source tracing, read-only filesystem/artifact inspection, read-only SQLite (`mode=ro`), AST-based route/test inventory, and read-only joblib/JSON/CSV inspection. No application factory, prediction, test, preprocessing, training, backtest, approval, activation, restore, backup, cache-clear, migration, or other state-changing workflow was executed.

**Evidence rule used throughout:** current source code first, then current files/artifacts, declared Flask routes, read-only SQLite, current model/forecast packages, tests, documentation, and comments. Where the implementation does not establish a fact, this report says **Not verified from the current implementation.**

---

## 1. Executive Technical Summary

PestDSS is a localized Flask/SQLite decision-support system for Rice, Mango, and Eggplant in Balanga City, Bataan. It has three distinct analytical families that must not be conflated:

1. **Per-scenario classification:** submitted month, weather, and crop growth stage are transformed into ten ordered features. Two classifiers produce pest/disease class and severity. Rice uses a `DecisionTreeClassifier` for pest class and a `RandomForestClassifier` for severity. Mango and Eggplant use two probability-calibrated Random Forests each. Source: `app/routes.py::predict_view`, `src/predict.py::predict`, `src/predict_crops.py::predict_mango_ml`, `predict_eggplant_ml`, `src/train_model.py`, `src/train_crop_rf.py`.
2. **Descriptive/exploratory intelligence:** saved predictions, managed crop datasets, official local records, PAGASA context, GIS layers, and on-demand exploratory projections feed Dashboard, Crop Intelligence, Trends & Forecast, EDA, and research pages. These are not new confirmed field observations. Source: `app/routes.py`, `src/analytics.py`, `app/eda_analysis.py`.
3. **Governed statistical forecasting:** monthly counts of records in the project dataset are aggregated and forecast. The target is **project observation frequency per month**, not field outbreak incidence, affected hectares, confirmed future cases, or guaranteed outbreaks. Seasonal Naive, Linear Trend + monthly seasonality, and SARIMA are compared through rolling-origin backtesting; a candidate must be approved and activated. Source: `src/forecasting.py`, `scripts/run_forecast_task.py`, `app/forecast_ops.py`, `app/forecast_active.py`.

The system has three blueprints and 72 application-declared routes: 2 auth, 11 main, and 59 admin. Flask adds one static rule, producing 73 URL rules in a running app. All main routes require an active account; every admin route requires role `admin`. Authentication establishes identity; authorization restricts capabilities. Source: `app/auth.py`, `app/routes.py::_require_login`, `app/admin.py::_require_admin`.

The database has five application tables and passed `PRAGMA integrity_check` during this read-only inspection. Current counts are: 2 users, 114 predictions, 368 audit rows, 14 classifier-version rows, and 5 forecast-version rows. There are no declared foreign keys. Source: `predictions.db`, `app/__init__.py::_init_db`.

The live training tables are overwhelmingly generated: Rice 2 real anchors + 2,203 generated rows (2,205 total), Mango 5 + 831 (836), and Eggplant 4 + 609 (613). The generated records use real NASA POWER weather in major portions, agronomic/rule-derived labels, targeted minority top-ups, and synthetic climate-envelope rows. They are not independent farm outbreak observations and do not establish field accuracy. Source: current CSVs, `src/build_pest_dataset.py`, `src/build_crop_datasets.py`.

Current registered classifier state is Rice `rice_v20260813_162305` (active and fingerprint-current) and shared crops `crops_v20260717_131248` (active but dataset match unverified because the registry row has no fingerprint). Current active forecasts are Rice `forecast_rice_v20260730_231850` (active but stale/Needs Revalidation), Mango `forecast_mango_v20260803_230818` (current), and Eggplant `forecast_eggplant_v20260813_162828` (current).

The strongest implementation caveats are: incomplete prediction-time provenance persistence; current-model metadata being retroactively shown for old saved predictions; normal `/predict` not validating month or growth stage server-side; `/api/predict` performing even less validation; fallback rules receiving mean temperature although their own contract and dataset builder describe daytime maximum; a Rice-only training-data fallback on an empty Dashboard filter even for Mango/Eggplant; process-local locks/caches; no classifier unique-active database index; and unsafe production defaults if `wsgi.py` is exposed unchanged (`debug=True` by default, `0.0.0.0`, and no configured `SESSION_COOKIE_SECURE`). These are reported only, not changed.

---

## 2. Complete Architecture Map

```text
Agriculture Staff / Administrator
        ↓ HTTP(S)
Browser: Jinja HTML + Bootstrap/Chart.js/Leaflet + static JavaScript
        ↓ form submit / fetch
Flask app factory (`app/__init__.py::create_app`)
        ├─ auth blueprint (`app/auth.py`)
        ├─ main blueprint (`app/routes.py`)
        └─ admin blueprint (`app/admin.py`)
                ↓
Application/service/orchestration (`app/`)
        ├─ sessions/RBAC/CSRF/error handling
        ├─ dataset validation, atomic persistence, fingerprints, caches
        ├─ ML and forecast job/version governance
        ├─ analysis/report composition
        └─ SQLite access/audit/prediction persistence
                ↓
Data-science engine (`src/`)
        ├─ feature engineering and OOD checks
        ├─ Rice/crop inference and rule fallback
        ├─ preprocessing/dataset builders/training/evaluation
        ├─ descriptive analytics
        └─ forecast candidates/backtesting/MASE/final fit
                ↓
Persistent/runtime artifacts
        ├─ `predictions.db`
        ├─ `data/raw`, `data/processed`
        ├─ deployed `models/*`
        ├─ classifier/forecast `models/versions/*`
        ├─ `backups/*`, `logs/*`, `eda_output/*`, `comparison_output/*`
        └─ static GIS/research assets
                ↓
Flask response: rendered HTML, JSON, or controlled download
```

`app/` is the web/application boundary: it understands Flask requests, sessions, roles, database state, admin workflows, file governance, and presentation payloads. `src/` is primarily the scientific/computational layer: transformations, estimators, inference, offline builders, evaluation, analytics, and forecasting. The boundary is not perfectly pure: `src/analytics.py` is used at runtime, while `app/eda_analysis.py` and related modules perform analytics. The practical distinction is that `app/` owns web orchestration/governance and `src/` owns model/statistical logic.

---

## 3. Folder Structure and Module Responsibility Map

| Path | Actual responsibility | Runtime class |
|---|---|---|
| `app/` | Flask factory, blueprints, RBAC, SQLite helpers, datasets, caching, MLOps, restore, forecasts, report/analysis services, weather adapters | Core runtime/application layer |
| `src/` | Feature transforms, inference, OOD, taxonomy/rules, training/evaluation, dataset/weather builders, experiments, analytics, forecast engine | Scientific/ML/statistical layer |
| `templates/` | Jinja pages for auth, staff, admin, error, and partial UI components | Frontend view layer |
| `static/js/` | Page controllers, AJAX/fetch, prediction review/weather, charts/maps, admin forms/status polling | Frontend behavior |
| `static/css/` | Consolidated presentation system | Frontend styling |
| `static/gis/` | Balanga city/barangay and flood-return GeoJSON | Context/display, never classifier input |
| `data/raw/` | Official/local source records, NASA/PAGASA/Visual Crossing weather, interview/reference material, intermediate candidates | Source/reference data |
| `data/processed/` | Managed Rice/Mango/Eggplant training tables and Rice merge; `_dataset_state` | Live managed training data |
| `data/demo_upload/` | Larger demonstration upload CSVs | Demo/offline, not current deployed datasets |
| `models/` | Currently deployed classifier artifacts, metrics, feature contracts, OOD ranges, comparison artifacts | Live model state + research evidence |
| `models/versions/` | Immutable-style classifier archives and forecast packages | Version/recovery/governance evidence |
| `scripts/` | Admin subprocess dispatchers, forecast package builder, demos/GIS/verification | Orchestration/offline tools |
| `tests/` | Eight pytest modules plus sandboxing fixture | Software verification |
| `backups/` | Database, dataset, ML-run, and legacy recovery copies | Machine-local operational recovery |
| `logs/` | ML/forecast subprocess logs and older Flask logs | Operational evidence |
| `eda_output/` | 12 current EDA PNG artifacts | Offline-generated analysis outputs |
| `comparison_output/` | Seven current model-comparison figures | Offline evaluation outputs |
| `docs/thesis_training/` | Current teaching guide and diagrams | Documentation, lower authority than code |
| `presentation/` | Presenter guide, PPTX/PDF/preview | Defense material, lower authority than code |
| `Addons DATA/`, `Bataan (2)/`, `notebooks/`, `database/` | Legacy/reference/working material; no current runtime import/route dependency found | Non-core/legacy/reference |
| `wsgi.py` | Creates app and starts Werkzeug development server | Entry point |
| `run_pipeline.py` | Direct Rice preprocessing → feature engineering → train → evaluate | Legacy/developer write pipeline |
| `run_rf_pipeline.py` | Comparison models plus crop dataset/model pipeline | Offline/developer pipeline |
| `predictions.db` | Five application tables | Primary operational store |

Important `app/` modules are individually mapped in Sections 4, 18–24, and 30–44. Important `src/` modules are mapped in Sections 9–17 and 25–29.

---

## 4. Flask Startup Call Graph

```text
`python wsgi.py`
↓
`wsgi.py`: import `app.create_app`
↓
module-level `app = create_app()`
↓
`app/__init__.py::create_app(test_config=None)`
├─ construct Flask(template_folder=../templates, static_folder=../static)
├─ configure secret/session/upload/CSRF options
├─ register Jinja filters/globals
├─ `_init_db()`
│  ├─ CREATE TABLE IF NOT EXISTS five tables
│  ├─ lightweight `ALTER TABLE` additions for older databases
│  ├─ forecast indexes
│  └─ require/seed first active administrator
├─ import auth/admin/main blueprints
├─ `before_request(auth.load_logged_in_user)`
├─ register blueprints: auth, admin (`/admin`), main
├─ context processor for `current_user`
├─ 403 handler
└─ CSRFError handler
↓
`wsgi.py` main guard: `app.run(debug=FLASK_DEBUG default 1, host=0.0.0.0, port=5000)`
```

Configuration facts:

- `DB_PATH` is `PESTDSS_DB_PATH` or root `predictions.db`; both `app/__init__.py` and `app/db.py` maintain this contract.
- `SECRET_KEY` is `PESTDSS_SECRET_KEY` or a cryptographically random `secrets.token_hex(32)` per process. The latter invalidates sessions at restart; it is not a stable deployment secret.
- Permanent session lifetime is 30 days; login sets `session.permanent` from the remember checkbox.
- Cookies explicitly set `HttpOnly=True` and `SameSite=Lax`. `SESSION_COOKIE_SECURE` is not set in the implementation, so Flask's default is used.
- Global Flask-WTF `CSRFProtect` is installed; `WTF_CSRF_TIME_LIMIT=None`; request size is capped at 16 MiB.
- `_init_db()` is an idempotent schema initializer/light migration, not a versioned migration framework.
- `_seed_admin_password()` refuses startup if there is no active admin and `PESTDSS_ADMIN_PASSWORD` is absent. When present, it hashes the supplied password and creates username `admin`/fullname `System Administrator`.
- API/JSON/XHR CSRF errors return JSON; browser failures flash and redirect only to a same-host referrer or `/`. The 403 handler returns JSON only for paths beginning `/api`, otherwise `403.html`.

---

## 5. Blueprint and Route Inventory

Authentication column meanings: **Public** = no active session required; **Active user** = either `user` or `admin`; **Admin** = active `admin`. Global CSRF applies to unsafe methods.

| Methods | Route | Blueprint / function | Access | Purpose |
|---|---|---|---|---|
| GET, POST | `/login` | auth / `login` | Public | Form login and session creation |
| GET | `/logout` | auth / `logout` | Session optional | Audit and clear session |
| GET | `/` | main / `index` | Active user | Home |
| GET | `/analytics` | main / `analytics_view` | Active user | Trends, exploratory analytics, approved forecasts |
| GET, POST | `/predict` | main / `predict_view` | Active user | Prediction form/result; POST persists |
| GET | `/dashboard` | main / `dashboard` | Active user | Saved-prediction/model/context dashboard |
| GET | `/crop-intelligence` | main / `crop_intelligence` | Active user | Historical/project crop intelligence |
| GET | `/about` | main / `about` | Active user | Architecture/about page |
| GET | `/history` | main / `history` | Active user | Filtered paginated prediction history |
| GET | `/api/help` | main / `api_help` | Active user | Context-help JSON |
| GET | `/api/weather` | main / `api_weather` | Active user | Current/historical weather pre-fill JSON |
| POST | `/api/predict` | main / `api_predict` | Active user + CSRF | Non-persisting JSON inference |
| GET | `/api/analytics/crop-modules` | main / `api_crop_modules` | Active user | Filtered analytics/forecast modules JSON |
| GET | `/admin/users` | admin / `users_page` | Admin | User list |
| POST | `/admin/users/add` | admin / `users_add` | Admin | Create user |
| POST | `/admin/users/<uid>/edit` | admin / `users_edit` | Admin | Edit fullname/role |
| POST | `/admin/users/<uid>/reset-password` | admin / `users_reset_password` | Admin | Replace password hash |
| POST | `/admin/users/<uid>/toggle-status` | admin / `users_toggle_status` | Admin | Activate/deactivate |
| POST | `/admin/users/<uid>/delete` | admin / `users_delete` | Admin | Delete account |
| GET | `/admin/datasets` | admin / `datasets_page` | Admin | Dataset management overview |
| GET | `/admin/dataset-intelligence` | admin / `dataset_intelligence_page` | Admin | Dataset quality UI |
| GET | `/admin/datasets/<key>` | admin / `dataset_view` | Admin | Paginated rows/CRUD UI |
| POST | `/admin/datasets/<key>/rows/add` | admin / `dataset_row_add` | Admin | Validate/add row |
| POST | `/admin/datasets/<key>/rows/<rid>/edit` | admin / `dataset_row_edit` | Admin | Validate/edit row |
| POST | `/admin/datasets/<key>/rows/<rid>/delete` | admin / `dataset_row_delete` | Admin | Delete row |
| POST | `/admin/datasets/<key>/import` | admin / `dataset_import` | Admin | Bulk CSV import |
| GET | `/admin/datasets/<key>/rejected/<filename>` | admin / `dataset_rejected` | Admin | Download rejection evidence |
| GET | `/admin/datasets/<key>/status` | admin / `dataset_status` | Admin | Live dataset status JSON |
| GET | `/admin/datasets/<key>/profile` | admin / `dataset_profile` | Admin | Dataset profile JSON |
| GET | `/admin/datasets/<key>/export` | admin / `dataset_export` | Admin | Export managed CSV |
| GET | `/admin/eda` | admin / `eda_page` | Admin | EDA shell |
| GET | `/admin/eda/<key>/data` | admin / `eda_data` | Admin | EDA JSON |
| GET | `/admin/data-preparation` | admin / `data_preparation_page` | Admin | Preparation explanation shell |
| GET | `/admin/data-preparation/<key>/data` | admin / `data_preparation_data` | Admin | Preparation JSON |
| GET | `/admin/model-understanding` | admin / `model_understanding_page` | Admin | Model-analysis shell |
| GET | `/admin/model-understanding/<track>/data` | admin / `model_understanding_data` | Admin | Model-analysis JSON |
| GET | `/admin/model-understanding/figure/<name>` | admin / `model_understanding_figure` | Admin | Whitelisted comparison figure |
| GET | `/admin/model-understanding/<track>/export/<kind>` | admin / `model_understanding_export` | Admin | Model report export |
| GET | `/admin/prediction-intelligence` | admin / `prediction_intelligence_page` | Admin | Stored-prediction analysis shell |
| GET | `/admin/prediction-intelligence/list` | admin / `prediction_intelligence_list` | Admin | Prediction selector JSON |
| GET | `/admin/prediction-intelligence/<pid>/data` | admin / `prediction_intelligence_data` | Admin | Prediction analysis JSON |
| GET | `/admin/prediction-intelligence/<pid>/export/<kind>` | admin / `prediction_intelligence_export` | Admin | Prediction report export |
| GET | `/admin/research-validation` | admin / `research_validation_page` | Admin | Research aggregation shell |
| GET | `/admin/research-validation/data` | admin / `research_validation_data` | Admin | Research JSON |
| GET | `/admin/research-validation/export/<kind>` | admin / `research_validation_export` | Admin | Research export |
| GET | `/admin/system-excellence` | admin / `system_excellence_page` | Admin | System health/readiness shell |
| GET | `/admin/system-excellence/data` | admin / `system_excellence_data` | Admin | System diagnostics JSON |
| GET | `/admin/system-excellence/doc/<name>` | admin / `system_excellence_doc` | Admin | Whitelisted document view |
| GET | `/admin/system-excellence/export/<kind>` | admin / `system_excellence_export` | Admin | System report export |
| GET | `/admin/backups` | admin / `backups_page` | Admin | DB backup list |
| POST | `/admin/backups/create` | admin / `backups_create` | Admin | SQLite snapshot |
| GET | `/admin/backups/download/<filename>` | admin / `backups_download` | Admin | Contained backup download |
| POST | `/admin/backups/restore` | admin / `backups_restore` | Admin | Validated DB restore |
| GET | `/admin/ml` | admin / `ml_page` | Admin | ML management |
| POST | `/admin/ml/run/<task>` | admin / `ml_run` | Admin | Start allowed ML task |
| POST | `/admin/ml/version/<vid>/restore` | admin / `ml_restore_version` | Admin | Restore classifier version |
| GET | `/admin/ml/status` | admin / `ml_status` | Admin | Poll ML job |
| GET | `/admin/ml/results/<task>` | admin / `ml_results` | Admin | Read task results |
| GET | `/admin/ml/eda/<filename>` | admin / `ml_eda_artifact` | Admin | Whitelisted EDA artifact |
| GET | `/admin/ml/eda-report` | admin / `ml_eda_report` | Admin | EDA report view/download |
| GET | `/admin/forecast` | admin / `forecast_page` | Admin | Forecast management |
| GET | `/admin/forecast/<track>/data` | admin / `forecast_data` | Admin | Forecast track sections JSON |
| GET | `/admin/forecast/status` | admin / `forecast_status` | Admin | Poll forecast job |
| POST | `/admin/forecast/<track>/validate` | admin / `forecast_validate` | Admin | Readiness validation |
| POST | `/admin/forecast/<track>/run` | admin / `forecast_run` | Admin | Start backtest/package creation |
| POST | `/admin/forecast/version/<vid>/approve` | admin / `forecast_approve` | Admin | Approve candidate only |
| POST | `/admin/forecast/version/<vid>/reject` | admin / `forecast_reject` | Admin | Reject candidate |
| POST | `/admin/forecast/version/<vid>/activate` | admin / `forecast_activate` | Admin | Activate approved candidate |
| POST | `/admin/forecast/version/<vid>/restore` | admin / `forecast_restore` | Admin | Reactivate previous approved package |
| GET | `/admin/forecast/version/<vid>/artifact/<filename>` | admin / `forecast_artifact` | Admin | Whitelisted artifact download |
| GET | `/admin/forecast/<track>/export/<kind>` | admin / `forecast_export` | Admin | Forecast report export |
| GET | `/admin/audit` | admin / `audit_page` | Admin | Filtered/paginated audit log |

Count: `app/auth.py` 2 + `app/routes.py` 11 + `app/admin.py` 59 = **72 declared application routes**; running Flask also has its static-file rule = **73 URL rules**.

---

## 6. Authentication / Authorization / RBAC Call Graph

```text
POST /login
↓ `app/auth.py::login`
read username/password/remember/next
↓ SQLite `users` lookup, username COLLATE NOCASE
status inactive? → audit Failed → reject
`werkzeug.security.check_password_hash`
invalid? → audit Failed → reject
valid? → `session.clear()`
↓ set user_id, username, role; set permanent
↓ audit Login Success
↓ safe same-site relative `next` or main.index

Every later request
↓ `app/auth.py::load_logged_in_user`
lookup `users.id == session.user_id`
missing/deleted/inactive → clear session, `g.user=None`
active → `g.user=row`
↓ blueprint guard
main: active identity required
admin: active identity + role == admin required
```

**Authentication = who the user is.** It is implemented by username lookup, password-hash verification, session creation, and live row reload in `app/auth.py`.

**Authorization = what the user is permitted to do.** It is implemented by `app/routes.py::_require_login`, `app/admin.py::_require_admin`, and the `role` field (`admin`/`user`). Agriculture Staff (`role='user'`) can use all main staff pages/APIs but receives 403 from every `/admin` route. Hiding admin navigation in `templates/base.html` is usability only; the blueprint guard is the control.

Security behavior:

- Login clears the existing session before establishing identity, mitigating session fixation.
- `_safe_next` permits paths starting `/` but rejects `//`, limiting open redirects.
- Inactive and deleted users lose access on their next request because the user is reloaded.
- Logout is `GET /logout`, clears the session, and logs an audit event. Because it changes state using GET and has no CSRF check, cross-site logout is possible; this is a security-design weakness, not a privilege escalation.
- Passwords are one-way Werkzeug hashes. Creation/reset require six characters, but no complexity, history, rate limit, MFA, lockout, or self-service recovery is implemented.
- First-admin seeding requires an environment password and never publishes a default.
- Admin cannot deactivate/delete itself; role edit cannot demote self. The last active admin cannot be demoted, deactivated, or deleted (`_count_other_active_admins`).
- `login_required` and `admin_required` decorators exist in `app/auth.py` but the current route protection is blueprint-wide; the decorators are compatibility/unused in current routes.
- Global CSRF applies to unsafe methods, including JSON `/api/predict`; JavaScript uses `static/js/ui_common.js::PestCSRF.fetch` to attach `X-CSRFToken`.
- Audit logging is best-effort: `app/db.py::log_action` catches SQLite errors so audit failure does not abort the primary operation.

---

## 7. Frontend-to-Backend Connectivity Map

| Frontend | JavaScript | Backend | Data/result |
|---|---|---|---|
| `login.html` | `login.js` | `/login` | Session + audit + redirect |
| `predict.html` | `predict_weather.js` | GET `/api/weather` | Editable pre-fill + provenance |
| `predict.html` | `predict_review.js` | client review, then POST `/predict` | Persisted prediction + rendered result |
| `analytics.html` | `analytics_dashboard.js` | POST `/api/predict`; GET `/api/analytics/crop-modules`; GIS fetches | Non-persisting risk scenarios, filtered analytics, maps |
| global `base.html` | `info_popover.js` | GET `/api/help` | Help registry |
| `dashboard.html` | mostly inline Chart.js + global JS | GET `/dashboard` | Server-composed chart JSON |
| `crop_intelligence.html` | `crop_intelligence.js` | GET `/crop-intelligence` | Serialized records/provenance/taxonomy |
| `admin_datasets.html`, `dataset_view.html` | `admin_datasets.js` | dataset import/CRUD/profile/status routes | Forms, modals, profile/status |
| `admin_dataset_intelligence.html` | `dataset_intelligence.js` | GET profile route | Quality/coverage visualizations |
| `admin_eda.html` | `eda_dashboard.js` | GET `/admin/eda/<key>/data` | 11 EDA sections |
| `admin_data_preparation.html` | `data_preparation_dashboard.js` | GET data-preparation JSON | 16 preparation sections |
| `admin_ml.html` | `admin_ml.js` | run/status/results/restore/EDA routes | Job console, metrics, versions |
| `admin_forecast.html` | `forecast_dashboard.js` | validate/run/status/version actions/data | 14 lifecycle sections and job console |
| `admin_model_understanding.html` | `model_understanding_dashboard.js` | model data/figure/export | Metrics/config/importances/history |
| `admin_prediction_intelligence.html` | `prediction_intelligence_dashboard.js` | list/id data/export | Stored-prediction analysis |
| `admin_research_validation.html` | `research_validation_dashboard.js` | research data/export | Research aggregation |
| `admin_system_excellence.html` | `system_excellence_dashboard.js` | system data/doc/export | Health/readiness |
| `admin_users.html` | `admin_users.js` | five user mutations | CSRF-bearing modal forms |
| `admin_backups.html` | `admin_backups.js` | backup create/download/restore | Confirmed DB operations |

`static/js/main.js` is the large global UI/i18n behavior file; `ui_common.js` owns CSRF-aware fetch; `info_popover.js` owns contextual help. Page-specific JavaScript generally reads route URLs from Jinja `data-*` attributes, reducing hardcoded endpoint drift, although several scripts still hardcode stable route strings.

---

## 8. Full Prediction Call Graph

```text
User selects crop, barangay, month, stage, weather mode/values
↓
`templates/predict.html`
├─ `static/js/predict_weather.js`
│  ├─ manual: user types
│  ├─ current: GET `/api/weather?mode=current&date=...`
│  │  → `weather_service.get_weather`
│  │  → `VisualCrossingProvider.fetch` (optional network, 15-min process cache)
│  └─ historical: GET `/api/weather?mode=historical&year=&month=`
│     → `HistoricalProvider.fetch` → `data/raw/weather_data.csv`
│  All modes fill editable inputs and hidden provenance.
└─ `static/js/predict_review.js`
   → intercept first submit, render summary/OOD-envelope warning
   → user confirms → native `form.submit()`
↓
POST `/predict`
↓ `app/routes.py::predict_view`
parse crop, barangay, month, temp/maximum/minimum, humidity, rainfall, stage
validate humidity 0..100, max >= min, rainfall >= 0, crop, barangay
↓ dispatch
Rice → `src/predict.py::predict`
      → `feature_engineering.build_inference_row`
      → load deployed model/category/column artifacts
      → ordered frame → pest `predict`/`predict_proba`
      → severity `predict`/`predict_proba`
Mango → `src/predict_crops.py::predict_mango_ml`
Eggplant → `src/predict_crops.py::predict_eggplant_ml`
      → cached calibrated RF artifacts
      → `_build_crop_row`
      → pest/severity predict + probabilities
      → any exception only: `src/rule_based.py` fallback
↓
advice + explanation + seasonal context
↓ `src/ood_check.py::check_inputs` (ML path only)
↓ `src/pest_taxonomy.py::attach_outbreak_type`
↓ PAGASA advisory/context in `app/routes.py`
↓ `_build_weather_meta` (post-inference)
↓ `app/model_metadata.py::build_prediction_details` (post-inference)
↓ `_save_prediction` → SQLite `predictions`
↓ render `predict.html` result
↓ later reuse by Dashboard, History, Prediction Intelligence, Research/System pages
```

Normal form validation does **not** explicitly check month 1–12 or verify growth stage against the selected crop. An out-of-range month can fail later at `MONTH_NAMES[month]`; an unknown growth stage silently maps to 0 in feature building. Documentation/presentation claims of server-side valid-month/stage validation therefore exceed the current implementation.

`POST /api/predict` differs as follows:

- JSON rather than form; active session and CSRF still required.
- `crop_type` defaults Rice; `barangay` defaults Central; `tempmax/min` default to `temp ± 4`; rainfall remains required.
- It validates only the crop via dispatch. It does not enforce humidity range, non-negative rainfall, max/min ordering, known barangay, valid month, or valid stage.
- It attaches taxonomy and PAGASA advisory but not `_build_weather_meta` or `build_prediction_details`.
- It does **not** call `_save_prediction`; no prediction row is written.
- All errors are returned as HTTP 400 JSON with the raw exception message.

---

## 9. Feature Engineering Contract

All six deployed classifiers consume the same ordered ten columns. Trees/forests do not require scaling; none is implemented.

| Feature | Source | Transformation/type | Created at training/inference | Rationale in implementation |
|---|---|---|---|---|
| `Month` | submitted month / dataset month | integer 1–12 | retained; `build_inference_row`/`_build_crop_row` | seasonality |
| `temp` | mean temperature | float °C | raw | overall heat environment |
| `tempmax` | mean daily maximum | float °C | raw | high-temperature pressure |
| `tempmin` | mean daily minimum | float °C | raw | low/night environment |
| `humidity` | relative humidity | float percent | raw | moisture/disease pressure |
| `rainfall` | monthly total or reviewed partial scenario | float mm | raw | moisture driver |
| `temp_range` | max and min | `tempmax - tempmin`; Rice unrounded, crop inference rounded to 1 decimal | `add_temp_range` / row builders | diurnal stress |
| `humidity_risk` | humidity | 0 if `<70`; 1 if `70–<85`; 2 if `>=85` | `classify_humidity` | thresholded moisture regime |
| `season` | month | 1 for June–November, else 0 | `classify_season` | Bataan wet/dry regime |
| `growth_stage_enc` | crop stage | ordinal crop-specific map; unknown defaults 0 | shared/source maps | phenological susceptibility |

Stage encodings:

- Rice: Vegetative 0, Tillering 1, Booting 2, Heading 3, Flowering 4, Ripening 5 (`src/feature_engineering.py::GROWTH_STAGE_ORDER`).
- Mango: Vegetative 0, Flowering 1, Fruiting 2, Harvesting 3.
- Eggplant: Transplanting 0, Vegetative 1, Flowering 2, Fruiting 3, Harvesting 4 (`src/build_crop_datasets.py`; reused in `predict_crops.py`).

Training/inference mismatch prevention:

- Rice training and inference reuse `src/feature_engineering.py` atomic transforms; inference orders the frame by serialized `models/feature_cols.pkl`.
- Crop training declares `CROP_FEATURE_COLS`; inference loads `crop_feature_cols.pkl` and refuses it if it differs from the in-code list.
- Dataset Management ignores uploaded derived values and re-derives them through `app/dataset_validation.py::prepare`.
- Pest labels are alphabetical and deterministic; training writes categories/map beside the new Rice model.

Explicit answers:

- **Barangay is metadata, not an ML feature.** It localizes persistence, history, dashboard, and GIS. No feature frame contains it.
- **Weather source/provenance is metadata, not an ML feature.** The numeric values may enter the model; their provider/mode/timestamps do not.
- **OOD does not change class, severity, or confidence.** It is a post-prediction reliability annotation.
- `Year`, `Crop`, `Pest`, `severity`, `Area_Affected`, `is_real`, and provenance columns are not classifier inputs. Pest/severity are targets; `Area_Affected` is deliberately excluded to avoid target leakage and because it is unavailable at prediction time.

---

## 10. Rice Dataset Pipeline

Offline/reference path:

```text
Official/local records + legacy pest priors + NASA POWER weather
↓ `src/build_pest_dataset.py`
`data/raw/pest_data.csv` / candidate construction
↓ `src/data_preprocessing.py::run_preprocessing`
load pest + `data/raw/weather_data.csv`
normalize month/weather columns → aggregate by Year/Month → merge/fill
↓ `data/processed/merged_data.csv`
↓ `src/feature_engineering.py::run_feature_engineering`
derive ten features + severity target + alphabetical pest label
↓ `data/processed/features.csv`
```

Current-state qualification: `pest_data.csv` and `merged_data.csv` each contain 467 rows, but current `features.csv` contains 2,205 rows. Its state file records a 2026-08-13 admin import of 2,206 rows, one duplicate removed, 297 corrected, zero rejected, producing 2,205 rows. Therefore the current live feature table is not simply the current 467-row merge passed once through feature engineering. The exact external upload source is **Not verified from the current implementation.**

Current Rice table (`data/processed/features.csv`): 2,205 × 21; 2 real (`is_real=1`) and 2,203 generated. Pest counts: Brown Planthopper 682, Leaf Folder 472, Rice Blast 445, Stem Borer 289, Rice Tungro 198, Bacterial Leaf Blight 119. Severity: High/code 2 = 827, Low/0 = 746, Moderate/1 = 632. Synthetic-reason counts include causal observation process 1,389, climate coverage 762, and 54 blank; blank does not prove real because only two rows have `is_real=1`.

`src/build_pest_dataset.py` uses:

- Real anchors: 2021 Stem Borer/2.5 ha and 2023 Brown Planthopper/2.0 ha; observed area is converted through fixed bands only for real-anchor severity.
- A Poisson observation-count process across month/year, month-conditional pest priors, rainfall anomalies, growth-stage vulnerability, environmental favorability, random noise, and latent ordinal severity; area is generated downstream of severity.
- Climate-coverage rows with plausible Philippine envelopes and synthetic weather.
- A conservative generated Bacterial Leaf Blight minority based on documented local/agronomic basis; those records are not the real 2025 record itself.

The current raw official CSV has six records, but only two anchors satisfy the original modeled pest/year schema used by `REAL_ANCHORS`; excluded rows include other pests/classes/years. A comment still says “5-class” even though BLB makes the current model six-class.

---

## 11. Rice Training Call Graph

```text
Admin POST `/admin/ml/run/train_rice`
↓ `app/mlops.py::start_task`
snapshot/backup → background subprocess
↓ `scripts/run_admin_task.py::main('train_rice')`
↓ `src/train_model.py::run_training`
load current `features.csv`
rederive alphabetical pest labels/categories
write label/category/severity-audit/feature-column artifacts
├─ `train_pest_model`
│  exclude `synthetic_reason == climate_coverage`
│  stratified 80/20 split, random_state 42
│  DecisionTreeClassifier
└─ `train_severity_model`
   all rows
   stratified 80/20 split, random_state 42
   RandomForestClassifier
write test split
↓ `src/evaluate_model.py::run_evaluation`
held-out metrics + 5-fold CV + feature importance
↓ MLOps output verification/archive/active registration
```

Pest model exact parameters: `DecisionTreeClassifier(criterion='gini', max_depth=6, min_samples_split=4, min_samples_leaf=2, class_weight=None, random_state=42)`. It targets `pest_label`. Current climate-coverage exclusion leaves 1,443 rows, giving a 1,154/289 stratified train/test split.

Severity exact parameters: `RandomForestClassifier(n_estimators=300, max_depth=None, min_samples_split=4, min_samples_leaf=2, max_features='sqrt', class_weight='balanced', random_state=42, n_jobs=-1)`. It targets severity 0/1/2. All 2,205 rows yield 1,764/441 train/test.

Why separate classifiers: pest/disease identity and severity are different targets. A six-class identity model cannot substitute for a three-level severity model. The current evaluated choice favors an interpretable shallow tree for pest and a balanced ensemble for the noisier ordinal severity relationship. Climate-coverage rows are excluded only from pest learning because their widened within-month weather is intended to teach severity generalization and would dilute the intended pest-season relation.

---

## 12. Rice Inference Call Graph

```text
`predict_view` or `api_predict`
↓ `src/predict.py::predict`
↓ `_load_models` on each call
  `pest_model.pkl`, `severity_model.pkl`, `pest_categories.pkl`, `feature_cols.pkl`
↓ `feature_engineering.build_inference_row`
↓ reorder by loaded feature columns
├─ pest `predict` + `predict_proba`
│  numeric class → `pest_categories[index]`
│  max probability → confidence; sorted top classes
└─ severity `predict` + `predict_proba`
   0/1/2 → Low/Moderate/High
↓ explanation, advice, seasonal context, OOD, input summary
```

The Rice loader is not process-cached; it reloads joblib artifacts each prediction. Missing files propagate `FileNotFoundError`; normal `/predict` converts that to the Admin ML Management message. Corrupt/incompatible artifacts raise another exception displayed as an error; the API returns 400. Rice has no rule fallback.

**Does clicking Predict retrain the model? No.** Neither prediction route calls a trainer, evaluator, MLOps task, subprocess, or write to `models/`. It only loads deployed artifacts and calls inference. Training is separately authorized from Admin → ML Management.

---

## 13. Rice Evaluation

`src/evaluate_model.py` actually computes:

- **Accuracy:** correct classifications / total. It measures overall held-out correctness on the current data distribution; it does not show which classes fail or prove field/general geographic validity.
- **Weighted precision:** class precision (TP/(TP+FP)) averaged by class support. It measures false-positive behavior while giving larger classes more weight; it can conceal minority weakness.
- **Weighted recall:** class recall (TP/(TP+FN)) averaged by support. In single-label multiclass classification it numerically tracks accuracy, but its interpretation remains class-weighted recovery.
- **Weighted F1:** harmonic mean of precision/recall per class, support-weighted. It balances the two but remains distribution-dependent.
- **Confusion matrix:** actual class rows versus predicted class columns. It exposes systematic class confusion, but not calibration or causal validity.
- **Five-fold stratified CV accuracy:** fresh clones of the deployed estimator are trained/evaluated across five shuffled stratified folds (`random_state=42`). It measures stability across internal splits, not a spatial/temporal external field trial.
- **Feature importance:** impurity-based tree/forest importance. It is global association within the fitted model, not causal impact or per-prediction attribution.

No MSE is used in Rice classification evaluation. `classification_report` is printed but only aggregate metrics/matrix are persisted. The reported `ci_95_low/high` is mean ± 1.96 × fold-score standard deviation, not the conventional standard-error confidence interval; it should be described as an indicative spread band.

Current Rice pest held-out: accuracy .5813, weighted precision .5824, recall .5813, F1 .5657; CV .5807 ± .0201. Severity: .6893, .6927, .6893, .6908; CV .6576 ± .0201. These are software/model evaluation on a mostly generated table, not agricultural field accuracy.

---

## 14. Mango/Eggplant Dataset Pipeline

```text
5 Mango / 4 Eggplant official anchors
+ NASA POWER daily weather 2014–2024
+ documented agronomic rule functions
↓ `src/build_crop_datasets.py`
monthly/date candidate generation
Poisson record counts tied to rule severity/rain anomaly
rule-derived pest/severity labels on real-weather days
targeted minority top-ups from unique real-weather days
130 plausible synthetic climate-envelope rows per crop
append official real anchors
derive ten features/provenance
↓ `mango_training.csv`, `eggplant_training.csv`
```

Current Mango: 836 × 21; 5 real + 831 generated. Classes: Anthracnose 404, Fruit Fly 180, Powdery Mildew 137, Sooty Mold 87, Mealybugs 28. Severity 412 High, 297 Moderate, 127 Low. Generated reasons: observation process 609, class-balance minority top-up 92, climate coverage 130.

Current Eggplant: 613 × 21; 4 real + 609 generated. Classes: Fruit Borer 238, Phomopsis Blight 155, Cercospora Leaf Spot 116, Bacterial Wilt 68, Aphids 36. Severity 335 Moderate, 140 Low, 138 High. Generated reasons: observation process 425, top-up 54, climate coverage 130.

The training code does not use SMOTE or runtime oversampling. However, the dataset builder deliberately adds targeted minority rows; therefore “no oversampling” is true only about `train_crop_rf.py`, not about the entire data-construction lifecycle.

Scientific limitation: labels for almost all rows are generated by rules that the Random Forests then learn. High accuracy mainly demonstrates fidelity to those rules under their generated distribution. Calibration, CV, and held-out splits do not make generated records independent field outbreaks.

---

## 15. Mango/Eggplant Training Call Graph

```text
Admin `train_crops`
↓ `mlops.start_task`
↓ subprocess `run_admin_task.py`
↓ `src/train_crop_rf.py::run`
for Mango and Eggplant:
  alphabetical pest labels
  for pest and severity targets:
    stratified 80/20 split, seed 42
    raw RF for before-calibration probability metrics
    CalibratedClassifierCV(RF, method='sigmoid', cv=5) production fit
    held-out accuracy/weighted precision/recall/F1/confusion
    full-data stratified CV of production estimator
    averaged base-estimator feature importance
save six models/categories/columns + `crop_models_report.json`
```

Base RF parameters are 300 trees, unlimited depth, min split 4, min leaf 2, `sqrt` features, `class_weight='balanced'`, seed 42, all cores. Production wraps it in `CalibratedClassifierCV(method='sigmoid', cv=5)`.

Probability calibration learns a monotonic sigmoid mapping so confidence is intended to better match observed frequencies. It is not “higher accuracy.” Current evidence demonstrates this nuance: Mango log loss/Brier improve after calibration; Eggplant pest log loss worsens while Brier improves; Eggplant severity both log loss and Brier worsen. Class predictions can remain strong while probability-quality measures move differently.

Current held-out/CV results are listed in Section 54's state summary and Section 38's model discussion. They validate rule fidelity/internal generalization, not field outcomes.

---

## 16. Mango/Eggplant Inference and Fallback

`src/predict_crops.py` lazily caches artifacts in `_CACHE`, validates `crop_feature_cols.pkl`, builds the ten-feature row, predicts pest and severity, calculates calibrated probabilities/confidences, and attaches static agronomic advice/explanation. Results tag `model_backend='rf'`, `is_ml=True`.

Any exception in artifact existence/load, feature validation, inference, probability handling, category lookup, or output assembly triggers the rule fallback. Low confidence does **not** trigger fallback. Fallback calls `rule_based.predict_mango` or `predict_eggplant`, then tags `model_backend='rule_fallback'`, `is_ml=False`, and `fallback_reason`.

Fallback outputs have no probability confidence/top-class list and do not receive ML OOD data inside the predictor. The rendered Prediction Details card can distinguish fallback through method/backend and reason, but `_save_prediction` does not persist backend/fallback reason, so History cannot prove which backend originally produced an old row.

Mango rule priority includes wet/humid Anthracnose, dry flowering Powdery Mildew, hot/dry Fruit Fly, dry humid Sooty Mold, Mealybugs, and a low Anthracnose default. Eggplant partitions wet/humid Bacterial Wilt/Phomopsis/Cercospora and dry/transition Aphids/Fruit Borer.

Implementation mismatch: rule docstrings and dataset construction describe daytime-high temperature, but `predict_crops.py` passes the submitted mean `temp` to fallback rather than `tempmax`. This can make fallback behavior differ from rule-labeled training-data construction.

---

## 17. OOD / Reliability Architecture

OOD means out-of-distribution/applicability-domain: one or more numeric inputs are outside the minimum/maximum represented in the training table. `src/ood_check.py::check_inputs` loads `models/training_ranges.json`, checks `temp`, `tempmax`, `tempmin`, `humidity`, and `rainfall`; Month is intentionally skipped as categorical. It does not check derived features or growth stage.

Current ranges:

| Crop | Mean °C | Max °C | Min °C | Humidity % | Rainfall mm |
|---|---:|---:|---:|---:|---:|
| Rice | 24.48–37.98 | 27.00–43.04 | 21.22–32.33 | 45.02–97.89 | 0.19–1342.16 |
| Mango | 23.02–37.93 | 24.52–42.42 | 19.51–32.66 | 47.80–97.19 | 1.58–1347.41 |
| Eggplant | 23.02–37.94 | 25.73–42.89 | 19.51–31.33 | 45.22–97.49 | 0.92–1342.30 |

The artifact is built by `src/build_training_ranges.py` from the managed CSVs. If missing/corrupt, OOD silently reports no flag. `_cache` is not included in `app/cache_invalidation.py`, so replacing/rebuilding ranges during a process can leave old ranges cached until restart. OOD never modifies model output; it changes only how reliability should be interpreted.

---

## 18. Dataset Management Lifecycle

```text
Admin import/add/edit/delete
↓ route in `app/admin.py`
↓ hard dataset key + exact ordered schema (`app/datasets.py::DATASETS`)
↓ `dataset_validation.clean_and_validate`
trim → numeric coercion → canonical crop/pest/stage → bounds/cross-field checks
↓ split valid/rejected; deduplicate; save rejected evidence
↓ require at least one valid row
↓ rederive engineered fields (`prepare`, `rederive_frame`, `prepare_row`)
↓ timestamped backup
↓ `_atomic_write`: same-directory temp CSV + `os.replace`
↓ `_verify_prepared`: exists, parses, exact columns, nonempty
↓ on failure restore previous backup
↓ alias-aware cache invalidation
↓ SHA-256 fingerprint/status/state JSON
↓ audit in admin route
↓ redirect/UI refresh
```

Partial imports commit valid rows and preserve rejected rows in a separate CSV. A fully invalid or schema-invalid upload leaves the active dataset untouched. CRUD validates one row and rederives whole-file Rice pest labels if vocabulary changes. Dataset Management uses pure `derive_features` and does not change deployed model artifacts (`SELF_PERSISTS=set()`).

Managed contracts: Rice 21 columns, Mango/Eggplant 21, Visual Crossing weather 33. Crop bounds include year 1900–2200, month 1–12, temperature ranges, humidity 0–100, nonnegative rainfall/area, severity {0,1,2}, taxonomy pest, valid crop-specific stage, and crop name. Uploaded derived fields are ignored/rebuilt.

The requested lifecycle's “fingerprint” is computed after write but not stored in the dataset-state JSON as a dedicated field; it is recomputed from current bytes when queried. Classifier/forecast registries store fingerprints at their own version creation.

---

## 19. Dataset Fingerprinting and Staleness

`app/datasets.py::fingerprint` computes SHA-256 over exact file bytes and truncates to 16 hexadecimal characters. Current: Rice `39be80e74f96d316`, Mango `36282ca4032cc540`, Eggplant `4d9da59defab99d8`, weather `94ad4f30630d60a0`.

Classifier versions store a JSON mapping such as `{"rice":"..."}` or both crop keys. `mlops.dataset_matches_model` returns True/False/None. Dataset Management deliberately maps None to recorded/default state so it does not raise a false warning. Model-version history instead labels missing/invalid fingerprint as **Dataset Match Unverified**, a mismatch as **Dataset Changed — Retraining Recommended**, and equality as **Current Dataset** (`model_restore.version_dataset_state`).

Forecast versions store direct dataset and monthly-series fingerprints. `series_fingerprint` hashes `YYYY-MM:value` monthly aggregation, allowing two byte-different datasets to be recognized as the same forecast series. `forecast_active.get_active_package` still serves an active stale package but labels it stale/Needs Revalidation.

Current: Rice classifier current; shared crops classifier match unverified because its active 2026-07-17 row predates fingerprint storage; Rice forecast stale (stored `7a55...`, current `39be...`); Mango and Eggplant forecasts current.

---

## 20. Cache Architecture

| Cache | Module/variable | Purpose | Invalidation |
|---|---|---|---|
| Crop artifacts | `src/predict_crops.py::_CACHE` | Avoid reloading large RFs | `clear_model_caches` |
| Analytics records/provenance/weather humidity | `src/analytics.py` globals | Reuse parsed datasets | `clear_analytics_caches` |
| Active forecast package | `app/forecast_active.py::_cache` | Avoid reparsing output JSON | forecast/dataset invalidation |
| Dataset profile | `app/dataset_profile.py::_cache` | Profile by fingerprint/mtime signature | naturally key changes |
| EDA/preparation/model/prediction/research caches | corresponding `app/*_analysis.py::_cache` | Avoid recomputation | mostly fingerprint/version/count signatures |
| Algorithm strings | `app/model_metadata.py::_ALGO_CACHE` | Artifact mtime → class label | mtime changes; not explicitly cleared |
| Visual Crossing | `app/weather_providers.py::_VC_CACHE` | 15-minute response cache | TTL only |
| OOD ranges | `src/ood_check.py::_cache` | Avoid JSON reload | no central invalidation found |

`app/routes.py` inserts `src/` into `sys.path` and imports `analytics`/`predict_crops` top-level while other code imports `src.analytics`/`src.predict_crops`; Python may load two module objects. `app/cache_invalidation.py` explicitly clears both identities. Dataset invalidation clears analytics, crop model, and active forecast package caches. Model invalidation clears analytics/model caches but not OOD/weather. Locks and caches are process-local; multi-worker deployments can disagree.

---

## 21. ML Management / MLOps Lifecycle

In this project, MLOps means administrator-controlled local task orchestration, backups, output freshness verification, deployed-file replacement by trainer output, version archiving/registry, rollback on task failure, cache invalidation, and audit. It is not a cloud CI/CD platform.

```text
Dataset fingerprint changes → UI Needs Retraining
↓ Admin starts `train_rice` or `train_crops`
`app/mlops.py::start_task`
↓ single in-process job lock
↓ track rollback snapshot + timestamped output backup
↓ `subprocess.Popen([python, -u, scripts/run_admin_task.py, task])`
↓ actual trainers/evaluators in `src/`
↓ return code + fresh-mtime/semantic artifact verification
├─ failure → restore snapshot/outputs
└─ success → `_archive_version` + deactivate old/register active
↓ cache invalidation
↓ Start/Finish audit + polled UI result
```

Tracks: Rice uses `features.csv`; shared `crops` uses Mango and Eggplant together. Tasks are EDA, preprocess, features, train Rice, train crops, and evaluate Rice. `mlops.py` orchestrates; `scripts/run_admin_task.py` only dispatches; `train_model.py` and `train_crop_rf.py` actually train.

Advanced tasks are write-producing even where UI descriptions call EDA read-only: standalone `eda.py` writes PNG/report. Preprocess writes `merged_data.csv`; feature engineering overwrites Rice `features.csv` and encoder artifacts; evaluate overwrites evaluation JSON. None was run during this inspection.

---

## 22. Classifier Deployment Lifecycle

Successful trainers write directly into deployed `models/` paths. MLOps then verifies required files exist and are freshly rewritten, parses required metrics, archives a copy under `models/versions/<label>`, stores fingerprints/metrics in `model_versions`, deactivates the previous track row, and clears caches. Thus “deployment” occurs before registration: verified trainer output is already live.

There is **no separate classifier Approve/Activate action**. A successful verified training auto-deploys. Forecast approval/activation must not be projected onto classifiers.

Failure before verification restores prior files. A weakness is that successful training followed by archive/registry failure remains status `Success` with detail “trained OK but version archive failed”; deployed files can therefore become unregistered. Rice training verification omits freshness checks for category/map/test-split artifacts even though training rewrites them. Training rollback snapshot omits companion label map, severity audit, and test split, so a failure after those writes can leave a mixed package.

---

## 23. Classifier Versioning

`model_versions`: `id`, `created_at`, `track` (`rice`/`crops` CHECK), `version_label`, `archive_dir`, `metrics_json`, `trained_by`, `active`, `dataset_fingerprint`. `version_label` is not unique in schema; application labels are timestamp-based. There is no partial unique active index. Training deactivates the track before insert; restore uses a transaction and verifies one active row.

Current registry: 12 Rice rows and 2 crops rows (14 total; ID 8 absent). Active Rice ID 15 `rice_v20260813_162305`; active crops ID 7 `crops_v20260717_131248`. Current archive directories match these labels. The crops active row has no fingerprint, so its relationship to current Mango/Eggplant files is unverified.

---

## 24. Classifier Restore / Rollback Call Graph

```text
POST `/admin/ml/version/<id>/restore`
↓ admin + CSRF
`app/model_restore.py::restore`
Phase A preflight
  version exists/supported/inactive
  no running ML task
  archive path contained in `models/versions`
  required non-empty artifacts + valid JSON
Phase B deployed files
  snapshot current required + companion files
  each archive file → temporary copy → `os.replace`
  compare full SHA-256 archive/deployed bytes
  settle Rice legacy label map
  `joblib.load` all deployed PKLs
Phase C DB
  `BEGIN IMMEDIATE`
  deactivate track → activate target
  verify exactly one active row → COMMIT
Phase D
  clear caches → audit → flash
```

If restore fails after files were replaced, `_rollback_deployed` copies every previously present file back and removes newly introduced files. If DB work began, the transaction rolls back. The previous active pointer therefore remains. Snapshot cleanup is best-effort; caches are invalidated on both success/failure. A rollback copy itself is best-effort and suppresses per-file errors, so catastrophic filesystem failure cannot be guaranteed recoverable, but the intended code path is total rollback.

Legacy Rice archives may lack `pest_label_map.pkl`. If restored categories are nonempty, unique, string, and alphabetically sorted, `reconstruct_label_map` creates `{category:index}` from that archive's categories only; it never reads the current dataset. Otherwise the UI discloses “Legacy version — label-map metadata unavailable/unverified.” New archives include the map as a companion. Runtime Rice inference uses categories, not the label-map file, so the map is chiefly consistency/provenance evidence.

---

## 25. Forecasting Architecture

```text
managed crop CSV
↓ `src.analytics.build_crop_records`
↓ `forecasting.build_series`
group records by Year/Month; fill missing calendar months with 0
↓ `assess_readiness`
↓ expanding-window rolling-origin design
↓ each candidate on held-out 12-month folds
↓ MAE/RMSE/sMAPE/MASE/interval coverage
↓ deterministic champion recommendation
↓ final fit on full series, up to 60 months
↓ validate finite/date/length/bounds/fingerprint
↓ complete candidate package + draft DB row
↓ administrator approval
↓ administrator activation
↓ `forecast_active.get_active_package`
↓ Trends & Forecast frontend
```

The target is monthly count of project dataset records. A zero-filled month means no record exists in the dataset, not proven biological absence. Scope is crop-level all recorded pests/diseases for approved packages. Pest-filtered projections on the analytics page are exploratory and do not become approved versions.

Readiness requires readable data, resolvable valid dates, contiguous monthly index, at least 24 months/two seasonal cycles, at least 12 active months, nonnegative counts, no duplicate monthly index, fingerprint, composition, and explicit scope. Warnings flag sparse series, few real anchors, generated dominance, limited duration, concentration, and real-only insufficiency.

---

## 26. Forecast Model Comparison

- **Seasonal Naive:** repeats the last 12-month cycle. Seasonal residual standard deviation creates 80/95% intervals that widen by square-root seasonal cycles. It is both a candidate and scaling baseline.
- **Linear Trend + monthly seasonality:** OLS design `[intercept, t, 11 month dummies]` with January reference, fit by `numpy.linalg.lstsq`, pseudoinverse covariance, and t-based prediction intervals.
- **SARIMA:** statsmodels `SARIMAX(order=(1,1,0), seasonal_order=(1,1,0,12), enforce_stationarity=False, enforce_invertibility=False)`, with forecast intervals, AIC/BIC, convergence, residual and Ljung–Box diagnostics. Candidate failure is isolated rather than aborting all comparison.

Current active-package comparisons:

| Crop/candidate | MASE | sMAPE % | MAE | RMSE | 80/95 coverage | Result |
|---|---:|---:|---:|---:|---|---|
| Rice Seasonal | .9029 | 31.40 | 4.292 | 5.407 | .842/.958 | runner-up |
| Rice Linear | **.7470** | 26.35 | 3.548 | 4.373 | .825/.950 | champion |
| Rice SARIMA | 1.1337 | 41.22 | 5.365 | 6.464 | .917/.967 | third |
| Mango Seasonal | .9700 | 61.57 | 3.694 | 4.527 | .796/.935 | runner-up |
| Mango Linear | **.7998** | 50.26 | 3.031 | 3.639 | .806/.935 | champion |
| Mango SARIMA | 1.2352 | 74.26 | 4.786 | 5.673 | .870/.982 | third; warning |
| Eggplant Seasonal | 1.0533 | 64.94 | 2.824 | 3.668 | .833/.954 | runner-up |
| Eggplant Linear | **.8686** | 58.39 | 2.324 | 2.815 | .889/.991 | champion |
| Eggplant SARIMA | 1.1381 | 80.69 | 3.056 | 3.742 | .935/.991 | third; warning |

Selection first requires enough valid folds/numerical validity, minimizes unrounded MASE, and uses a 5% practical tie band favoring simpler/stable/coverage behavior. It never auto-activates.

---

## 27. MASE Explanation

For validation actuals \(y_t\), predictions \(\hat y_t\), training series \(x_t\), and seasonal period 12:

```text
MASE = mean(|y_t - ŷ_t|)
       ---------------------------------------
       mean(|x_t - x_(t-12)|) on training only
```

- MASE < 1: average absolute candidate error is lower than the seasonal-naive scale.
- MASE = 1: same average absolute error scale.
- MASE > 1: worse than that scale.
- Zero denominator returns None and excludes the fold.

`MASE = 0.747` means the candidate's absolute error is about 74.7% of the seasonal-naive training scale—about 25.3% lower—not 74.7% forecasting accuracy. MASE has no “percent correct” interpretation.

---

## 28. Forecast Governance Lifecycle

Validation checks readiness but creates no version. Backtest generates an inactive draft package/row. Approval re-verifies evidence and changes approval state only. Activation requires approved status, passed validation, package verification, then transactionally switches the one active pointer. Restore reactivates a previously approved version through the same activation checks. Dataset changes do not delete/deactivate the old package; it remains served with stale disclosure.

Approval and activation separate scientific review from deployment: an admin can accept candidate evidence without immediately changing public output. Classifiers differ because training is designed as verified auto-deployment and has no candidate registry/approval state.

---

## 29. Forecast Versioning

Each `models/versions/forecast_*` package currently contains: `forecast_config.json`, `readiness_report.json`, `monthly_series.csv`, `candidate_comparison.csv`, `backtest_results.json`, `forecast_metrics.json`, `forecast_output.json`, `diagnostics.json`, `provenance.json`, `validation.json`, `run.log`, and the champion fitted object (`linear_model.pkl` here).

`forecast_versions` stores identity, dataset/series fingerprints/composition, monthly shape, readiness JSON, backtest design/candidates/metrics/diagnostics, champion/runner-up and metrics, horizon/dates/validation/limitations/warnings, run/approval/activation lifecycle, actors/times, failure, and active flag.

Current active packages:

- Rice ID 3: 2,153 records used (2 real), Jan 2014–Dec 2026, 10 folds, Linear, MASE .7470, approved/active, but stale against current 2,205-row dataset.
- Mango ID 4: 836 (5 real), Jan 2014–Dec 2024, 9 folds, Linear, MASE .7998, current.
- Eggplant ID 5: 613 (4 real), 132 months/3 zero months, 9 folds, Linear, MASE .8686, current.

Three historical approved Rice versions exist; IDs 1–2 are superseded, ID 3 active. The unique partial index `ux_forecast_active(track) WHERE active=1` enforces at most one active forecast per track.

---

## 30. SQLite Database Architecture

Database: root `predictions.db`, integrity `ok`. SQLite types are dynamic but declared types follow.

### `users`

Purpose: credentials/RBAC. Columns: `id INTEGER PRIMARY KEY AUTOINCREMENT`; `fullname TEXT NOT NULL`; `username TEXT NOT NULL UNIQUE COLLATE NOCASE`; `password_hash TEXT NOT NULL`; `role TEXT NOT NULL DEFAULT 'user' CHECK admin/user`; `status TEXT NOT NULL DEFAULT 'active' CHECK active/inactive`; `created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP`. Index: implicit unique username. No last-login column. Used by `app/auth.py`, `app/admin.py`, `_init_db`.

### `predictions`

Purpose: operational form predictions. Columns: `id INTEGER PK`; `created_at TIMESTAMP`; `crop_type TEXT`; `barangay TEXT`; `month INTEGER`; `temp/tempmax/tempmin/humidity/rainfall REAL`; `growth_stage TEXT`; `predicted_pest TEXT`; `severity TEXT`; `confidence REAL`; `predicted_by TEXT`; weather fields `weather_source`, `weather_mode`, `weather_retrieved_at`, `weather_reference_date` TEXT; `weather_reference_year/month INTEGER`; `weather_modified_by_user INTEGER`; `rainfall_aggregation_type`, `rainfall_period_start/end TEXT`; `rainfall_is_partial INTEGER`. No explicit indexes/FKs. Used by `routes._save_prediction`, Dashboard/History and analysis services.

### `audit_log`

Purpose: best-effort action ledger. `id INTEGER PK`; `created_at TIMESTAMP`; `username TEXT`; `action TEXT NOT NULL`; `target TEXT`; `status TEXT DEFAULT Success`; `details TEXT`. No explicit indexes/FKs. Used by `db.log_action`, admin audit/history/report modules.

### `model_versions`

Purpose: classifier archive registry/active pointers. `id INTEGER PK`; `created_at TIMESTAMP`; `track TEXT CHECK rice/crops`; `version_label TEXT`; `archive_dir TEXT`; `metrics_json TEXT`; `trained_by TEXT`; `active INTEGER`; `dataset_fingerprint TEXT`. No unique/index constraint beyond PK; app transactions enforce active state.

### `forecast_versions`

Purpose: complete forecast evidence/governance. Identity columns: `id INTEGER PK`, `created_at TIMESTAMP`, `track`, `crop`, `version_label UNIQUE`, `archive_dir`, `engine_version`, `created_by`, `run_log_path` TEXT. Dataset: `dataset_key/file/fingerprint`, `series_fingerprint` TEXT; `dataset_rows/n_real/n_generated INTEGER`; `composition TEXT`. Series: `series_start/end`, `forecast_scope TEXT`; `n_months/n_active_months/n_zero_months INTEGER`. Readiness/backtest: `readiness_status/json`, `backtest_design_json`, `candidates_json`, `metrics_json`, `diagnostics_json` TEXT; `n_valid_folds INTEGER`. Champion: method/reason/runner-up TEXT; delta/value/MAE/RMSE/sMAPE/MASE/coverage REAL; primary metric/confidence TEXT. Final: `horizon_months INTEGER`, forecast dates/status/JSON/limitations/warnings TEXT. Lifecycle: run/approval/activation statuses and actors/timestamps/notes/failure TEXT; `active INTEGER`. Indexes: implicit unique version label; `ix_forecast_track_created(track, created_at DESC)`; partial unique active index.

There are no foreign keys. Username and track/crop relationships are logical, preserving historical rows after user deletion but sacrificing referential enforcement. Predictions/audit/model lookups lack purpose-built indexes, a scalability concern beyond thesis-scale data.

---

## 31. Prediction Persistence

`app/routes.py::_save_prediction` saves crop, barangay, month, five weather values, growth stage, predicted pest, severity, pest confidence, actor username, and 11 weather provenance fields plus DB timestamp.

It does **not** save severity confidence, top probabilities, explanation, advice, taxonomy, OOD status/features, model backend/fallback reason, classifier version, algorithm, dataset fingerprint, or the `prediction_details` object. Therefore later History cannot fully reproduce the original result card. Prediction Intelligence reconstructs explanation/OOD and labels the row using the **current** active model/version/current fingerprint; it is not preserved prediction-time lineage. This is a major provenance limitation.

Only normal `POST /predict` saves. `/api/predict` does not. Dashboard, History, Prediction Intelligence, Research Validation, and System Excellence read these rows.

---

## 32. Dashboard Data Flow

```text
GET `/dashboard?crop=&barangay=`
↓ `_load_db_chart_data`
SQLite filtered monthly counts, pest counts, severity counts, last 10, total
├─ if total > 0: operational prediction source
└─ if total == 0: `_load_training_chart_data` from Rice `features.csv`
↓ model reports/feature importance + live algorithm labels
↓ PAGASA chart + official outbreak summary + barangay latest-risk query
↓ `_build_dashboard_insights`
↓ `dashboard.html` inline Chart.js/cards
```

KPIs/charts are prediction total, monthly prediction volume, predicted pest distribution, severity distribution, recent rows, latest prediction by barangay, official outbreak/context cards, model performance and global feature importance. They are not confirmed outbreak surveillance.

Bug/weakness: the empty-result fallback always uses Rice `features.csv`, even if the active filter is Mango or Eggplant. The UI discloses “training data,” but the crop mismatch can make a filtered empty view misleading.

---

## 33. History Data Flow

`app/routes.py::history` queries `predictions`, filters exact crop/barangay/severity, orders ID descending, and paginates 20 rows. It calculates severity counts/top pest/top barangay over the full filtered result, not just page. It displays timestamp, crop/location/month/conditions/stage, predicted class, severity, confidence, actor and weather provenance available in schema. There is no deletion/edit route for predictions and no model-version/backend field to show.

---

## 34. Crop Intelligence Data Flow

`crop_intelligence` combines:

- **Actual official data:** hardcoded structured `OUTBREAK_RECORDS` in `app/routes.py`, sourced/described as Balanga City Agriculture Office evidence.
- **Managed project observations:** `src/analytics.py::build_crop_records` from the three training CSVs, explicitly mixed real/generated.
- **Derived analytics:** frequencies, month/season patterns and summaries produced in browser/server.
- **Static research context:** pest taxonomy/advice and PAGASA monthly normals/advisories.

No classifier is executed. Climate intelligence is reference/context, not field forecast. Map/heat patterns are historical/project observations, not live outbreak feeds.

---

## 35. Dataset Intelligence

`dataset_profile.get_profile` reads current managed files and computes row/column counts, SHA fingerprint, real/generated composition, date/pest/stage/barangay coverage, completeness, validity, consistency, duplicates, missingness and validation/readiness. `dataset_dictionary.get_dictionary` describes column semantics and training use. The frontend fetches `/admin/datasets/<key>/profile` and draws quality cards/charts. Results are cached by dataset fingerprint and official-record mtime. Generated and real counts come from `is_real`; they are displayed separately.

---

## 36. EDA / Data Understanding

Two different EDA paths exist:

- Dynamic web EDA: `app/eda_analysis.py::get_eda` reads managed datasets and returns overview, descriptive statistics, histograms/category distributions, Pearson matrix, 1.5×IQR outliers, class imbalance, seasonal patterns, crop-specific summaries, feature/severity associations, leakage screening, insights/caveats. It writes nothing and caches by all fingerprints.
- Offline EDA task: root `eda.py` writes `eda_output/*.png` and `EDA_REPORT.md`; Admin ML Management can invoke it as a subprocess. It was not run here.

Dynamic EDA explicitly says correlation is association, not causation, outlier detection does not remove rows, and synthetic augmentation affects interpretation. Missingness/duplicates are deliberately centralized in Dataset Intelligence rather than duplicated.

---

## 37. Data Preparation

Offline scientific Rice preparation (`src/data_preprocessing.py`) loads raw pest/weather, maps flexible weather columns, normalizes months, aggregates Year+Month when available, merges, and fills missing weather with medians/month climatology; it writes `merged_data.csv`. `feature_engineering.run_feature_engineering` derives fields/labels and writes `features.csv` plus model-side encoder artifacts.

Runtime/admin preparation (`app/dataset_validation.py`) begins from an already complete managed schema, validates/canonicalizes values, and purely rederives derived fields before atomic replacement. It does not perform the raw scientific merge and intentionally does not write deployed label/model artifacts.

The Data Preparation page (`app/data_preparation_analysis.py`) is explanatory/read-only: 16 sections cover overview, pipeline, raw-vs-prepared, cleaning, missingness, duplicates, types, feature registry/selection/source, target, encoding, preview, readiness, warnings, lineage, and summary.

---

## 38. Model Understanding

`app/model_analysis.py::get_model_understanding` combines live artifact-derived algorithm names, stored evaluation JSON, feature importance, confusion/per-class metrics, CV/overfitting interpretation, comparison figures, active/history rows, audit training events, limitations and insights. It does not load models to predict.

Current crop metrics:

- Mango pest held-out .9762, CV .9713±.0070; severity .9940, CV .9713±.0175.
- Eggplant pest .9837, CV .9788±.0098; severity .9431, CV .9560±.0142.
- Rice metrics appear in Section 13.

Feature importance is impurity-based/global. Cross-validation is internal to the generated/hybrid dataset. Version and provenance are registry/artifact metadata, not proof of biological accuracy.

---

## 39. Prediction Intelligence

`app/prediction_analysis.py` selects a stored row, constructs a rule-based textual explanation from recorded inputs, combines global importance with local values (not SHAP/LIME), recomputes current OOD, finds nearest rows by standard-deviation-normalized Euclidean distance, adds educational advice, shows current model reliability metrics, and creates a research paragraph/export.

Its cache key is prediction ID + current dataset fingerprints + active versions. Similarity uses a partly generated training table and is illustrative. Most importantly, the displayed algorithm/version/fingerprint are current at viewing time, not persisted prediction-time facts; its text “this prediction was produced by version X” may be historically inaccurate after model restore/retrain.

---

## 40. Research Validation

`app/research_analysis.py::get_research_report` aggregates Dataset Intelligence, Data Preparation, Model Understanding, Prediction Intelligence, MLOps versions/audit, and current prediction count. Sections cover overview, provenance, experiment history, model comparison, reproducibility, a six-check readiness composite, limitations, contributions, exports, and thesis summary.

It distinguishes generated-data limitations in its limitations text, but its “Validated—defence-ready” status is a software/readiness composite, not agricultural validation. Checks include dataset validity, preparation readiness, model CV, average recorded confidence, model currency, and local coverage. “Local coverage Passed” is hardcoded as a check and should not be interpreted as independent field validation.

---

## 41. System Excellence

`app/system_health.py::get_system_report` measures file/database/configuration readiness: dataset/model/report presence, DB integrity, fingerprints, registry/prediction counts, storage, dataset parse/load times, recorded task durations, output/report availability, model-file non-emptiness, documentation, active registry state, permissions and configuration-source presence.

It explicitly does not load/execute models or run a prediction in diagnostics. Request latency is not instrumented. Its release score can say “Ready for defence” based on software evidence; that is not field accuracy. It self-reports an analytics monthly-index frequency issue and multi-worker locking/monitoring as technical debt.

---

## 42. User Management

Admin routes call `generate_password_hash`; login uses `check_password_hash`. Add requires fullname/username/password, password length ≥6, and normalizes invalid role to `user`; duplicate username fails cleanly. Edit changes fullname/role, with self-role and last-active-admin protection. Reset replaces hash. Toggle prevents self-deactivation and last-admin deactivation. Delete prevents self and last-admin deletion. There is no password reveal/decryption, email recovery, expiry, forced first change, MFA, or user self-service password change. Live per-request reload immediately enforces deactivation/deletion.

---

## 43. Backup and Restore

`_snapshot_db` uses SQLite's backup API to create a consistent timestamped file under `backups/database`. Download applies `secure_filename`, absolute-directory containment, and existence check.

Restore stages the upload on the same volume, verifies SQLite magic, runs `PRAGMA integrity_check`, and requires a `predictions` table. Before replacement it counts active admins; a zero-admin backup is refused unless `PESTDSS_ADMIN_PASSWORD` is available to reseed. It takes a pre-restore safety snapshot, atomically replaces the DB, runs `_init_db` to add missing schema/seed, and on any OSError/RuntimeError/SQLite error copies the safety snapshot back and reinitializes. Success/failure/download/create are audited.

The validator does not require all five tables before swap because `_init_db` creates them. A valid SQLite containing `predictions` and arbitrary other schema can be accepted subject to initialization/admin safeguards. No cryptographic signature/authenticity check exists.

---

## 44. Audit Logging

`audit_log` records timestamp, username, action, target, status, details. Actor defaults to session username or `system`. Major action families: login/logout; user add/edit/reset/activate/deactivate/delete; dataset CRUD/import/export/rejected download; ML task start/finish; classifier restore started/succeeded/failed; forecast validation/backtest/failure/approval/rejection/activation/restore; model/prediction/research/system/forecast exports; DB backup/download/restore.

Current audit has 368 rows. Important failed safety attempts are sometimes only flashed: self/last-admin protections return before `log_action`, so not every rejected administrative attempt is audited. Viewing pages/predictions is generally not audited. Export/download GET routes append audit rows and therefore are not literally read-only GETs.

---

## 45. Model / Forecast Artifact Map

**Deployed Rice:** `pest_model.pkl`, `severity_model.pkl`, `feature_cols.pkl`, `pest_categories.pkl`, `pest_label_map.pkl`, `severity_thresholds.pkl`, `test_split.pkl`, `evaluation_results.json`.

**Deployed crops:** `mango_pest_rf.pkl`, `mango_severity_rf.pkl`, `mango_pest_categories.pkl`, `eggplant_pest_rf.pkl`, `eggplant_severity_rf.pkl`, `eggplant_pest_categories.pkl`, `crop_feature_cols.pkl`, `crop_models_report.json`.

**Reliability/comparison:** `training_ranges.json`; Rice alternative/comparison PKLs, `model_comparison.json`, `rf_params.json`, rainfall/augmentation experiment JSON. Alternative PKLs are not read by production inference.

**Classifier archives:** copy the deployable track and optional companions under `rice_v*`/`crops_v*`. They are recovery/version packages; only root `models/*` is served by inference.

**Forecast archives:** self-contained evidence under `forecast_*`; public serving requires an active registry row pointing to `forecast_output.json`. Package presence alone is inactive evidence.

Potential ambiguity: both classifier and forecast archives share `models/versions`, distinguished by prefix/registry table. Forecast fitted PKLs are not classifiers and classifier restore never touches forecast rows.

---

## 46. Test Architecture

The source contains 185 test functions whose parametrization expands to the documented/current collection of 301 tests. Collection/full suite was not rerun because the task prohibited any runtime/temp/cache writes; 301 is supported by source parametrization and the 2026-08-15 manifest, not newly executed here.

| Module | Collected | Purpose/edge cases |
|---|---:|---|
| `test_analytics_scope.py` | 39 | all-crop semantics, each active package, pest scope/consent gate, staff visibility, routes/wording |
| `test_autonomy_phase1.py` | 24 | duplicate-module cache invalidation, dataset import safety, pure rederivation, artifact consistency, status, no auto-training/backtest |
| `test_autonomy_phase2.py` | 40 | classifier restore success, hashes, file/DB rollback, legacy map, fingerprint disclosure, RBAC/CSRF/audit/conflicts |
| `test_exploratory_horizon.py` | 45 | four horizons, prefix/annual consistency, invalid fallback, crop/pest/gate separation |
| `test_forecast_engine.py` | 28 | readiness, candidates, failures, intervals, sMAPE/MASE leakage safety, deterministic champion, validation |
| `test_forecast_lifecycle.py` | 17 | no auto-activation, approve/activate, stale serving, restore, package/row/audit/path safety |
| `test_forecast_rbac.py` | 93 | staff/anonymous/admin matrices, CSRF across mutations, traversal/invalid inputs, read APIs, subsystem isolation |
| `test_security_config.py` | 15 | seed password, secret source, zero-admin restore lockout, rollback |

`tests/conftest.py` redirects DB use to disposable test state and guards against resolving to live `predictions.db`. Passing tests prove tested software behavior, not agricultural field accuracy, independent field validation, or forecast certainty.

---

## 47. Failure Scenario Map

| Trigger | Code path/protection | Final state / visible result |
|---|---|---|
| Invalid login | `auth.login`, hash/user fail, audit | Session absent; generic flash |
| Inactive login | status check | Failed audit; rejected |
| Deleted/inactivated after login | `load_logged_in_user` | Session cleared next request |
| Staff opens admin | `_require_admin` | 403; polling JSON 403 |
| Missing identity | main/admin guard | redirect login; API/poll JSON 401 where implemented |
| CSRF failure | global handler | no route body; JSON 400 or flash/redirect |
| Invalid form weather/crop/barangay | `predict_view` checks | no DB row; error rendered |
| Invalid month/stage | no explicit check | month may later error; unknown stage becomes 0; no row on caught error |
| Invalid API inputs | sparse validation | 400 raw error; no row |
| Missing Rice model | `predict._load_models` | friendly Admin ML message; no fallback/row |
| Corrupt Rice model | joblib/predict exception | error rendered/400; no row |
| Crop load/inference failure | broad `except` | rule fallback result, backend/reason shown; normal form may save class with no confidence |
| Low crop confidence | no fallback condition | ML result remains ML |
| OOD | `ood_check` min/max | unchanged output + reliability warning |
| Invalid CSV schema | `_schema_error` | active file untouched; failed-attempt state/audit |
| Partially invalid CSV | split/rejection report | valid rows commit if ≥1; rejected evidence retained |
| No valid rows | `prepare_import` | no commit; active unchanged |
| Atomic/verification failure | backup + `_restore_active` | previous CSV restored; failed state/audit |
| Fingerprint mismatch | on-demand compare | classifier Needs Retraining; forecast Needs Revalidation; no automatic model change |
| Training subprocess failure | return code | prior required track files restored; failure audit |
| Incomplete/freshness-failed training outputs | `_verify_outputs` | training failed and rollback path |
| Archive failure after verified train | caught archive exception | new deployed model can remain, unregistered; status still Success—weakness |
| Classifier restore incomplete/corrupt | preflight/load/hash | refused or rolled back; previous active/files intended intact |
| Restore DB pointer transaction fail | rollback transaction + files | old pointer/files restored |
| Stale caches | central alias invalidation | dataset/model/forecast workflows clear known caches; OOD/weather exceptions remain |
| Forecast readiness fail | `assess_readiness`/runner | no valid candidate row; run dir/log may remain |
| One forecast candidate fails | per-candidate isolation | others compared; failed candidate disclosed |
| Entire backtest/output fail | parent verifier | no registry row; prior active remains |
| Approval fail | verify/status checks | remains draft/rejected state; inactive |
| Activation fail | verify + DB transaction | previous active preserved; failure state/audit |
| Forecast restore unapproved/missing | `restore` → activation checks | refused; current active preserved |
| Active forecast dataset changes | fingerprint compare | old active still served with stale notice |
| DB backup error | SQLite exception | no new backup; failed audit/flash |
| Invalid DB upload | magic/integrity/table/admin checks | live DB untouched |
| DB restore fails after swap | safety snapshot `_rollback_restore` | previous DB copied back; failure flash/audit |
| Last admin demote/deactivate/delete | count safeguards | refused; account unchanged |
| Multi-worker simultaneous file jobs | only process-local locks | cross-process race possible; not protected |

---

## 48. Security Architecture

Strengths: one-way password hashing; no default published admin password; live user revalidation; session fixation reset; same-site `next`; blueprint-wide RBAC; global CSRF; 16 MiB request limit; cookie HttpOnly/SameSite; filename/path containment; forecast/classifier archive containment; SQLite integrity/admin-lockout restore checks; atomic replacement/transactions; best-effort auditing; no secrets in `.env.example`.

Weaknesses/limits: debug server defaults on and binds all interfaces; no `SESSION_COOKIE_SECURE`; ephemeral secret when env absent; logout via GET; no rate limiting/MFA/password complexity/expiry; raw exception messages may reach prediction/fallback/API UI; process-local concurrency only; no classifier unique-active DB constraint; active forecast reader trusts `active=1` and does not independently filter `approval_status='approved'` (activation normally enforces it); no backup signature; GET exports/downloads cause writes; SQLite and files rely on OS permissions; no CSP/security-header configuration found.

---

## 49. Known Limitations

1. Very few real field anchors: 2 Rice, 5 Mango, 4 Eggplant.
2. Generated/rule-derived labels dominate; field accuracy cannot be claimed.
3. Weather/stage-only features omit soil, cultivar, irrigation, management, observed symptoms, and spatial history.
4. Barangay is not learned; no barangay-specific model/forecast can be claimed.
5. Visual Crossing is one city point, not exact barangay measurement; current mode needs internet/API key, but manual/historical prediction works offline.
6. Approved forecast target is record frequency and uses generated-dominated history.
7. Rice active forecast is stale/needs revalidation.
8. Shared crops classifier fingerprint lineage is unverified.
9. Prediction rows lack immutable model/backend/probability/OOD lineage.
10. Locks/caches are single-process; production multi-worker behavior needs hardening.
11. No operational telemetry/latency monitoring, archive pruning, or field-outcome validation.
12. SQLite is appropriate at prototype scale but lacks indexes/FKs for growth/integrity.

---

## 50. Technical Debt / Legacy Code

- Duplicate import identities (`analytics` vs `src.analytics`, `predict_crops` vs `src.predict_crops`) require special invalidation.
- Unused current route decorators `login_required`/`admin_required` coexist with blueprint guards.
- `templates/eggplant.html` has no current route found.
- Root `database/`, `notebooks/`, `Addons DATA/`, `Bataan (2)/`, old logs/caches and alternative model PKLs are non-runtime/legacy clutter.
- `run_pipeline.py`/`run_rf_pipeline.py` narratives predate the current hybrid Rice promotion and admin governance.
- `train_crop_rf.py` says artifacts are “NEW—nothing existing overwritten,” but reruns overwrite deployed paths.
- `feature_engineering` says prediction rainfall is manually supplied, while current/historical modes can pre-fill editable rainfall.
- A `build_pest_dataset` comment says five-class after BLB made six.
- Feature-engineering admin task writes model label artifacts before retraining, creating a possible old-model/new-category mismatch; ordinary Dataset Management correctly avoids this.
- Training rollback/verification omits some artifacts as described in Section 22.
- OOD and weather caches are outside central invalidation.
- Prediction Intelligence retroactively attributes current model/version to historical rows.
- Dashboard empty filtered views use Rice training data regardless of crop.
- Fallback receives mean instead of documented max temperature.
- `/predict` and `/api/predict` validation contracts diverge.
- System Health contains a hardcoded known analytics frequency issue; source should be treated as evidence of an acknowledged risk, not proof every request fails.
- No classifier partial unique active index; forecast has one.
- No archive deletion/pruning UI; version/storage growth is unbounded.

---

## 51. Documentation vs Implementation Discrepancies

| Claim | Documentation source | Actual implementation | Match? | Notes |
|---|---|---|---|---|
| 73 routes | thesis guide/presentation | 72 app-declared + Flask static = 73 URL rules | Yes, qualified | Route inventory should state both counts |
| Predict validates valid month/stage | presenter guide line around review | no explicit checks; stage defaults 0 | **No** | Most important defense correction |
| Saved prediction has provenance/model metadata | connectivity/guide wording | weather provenance saved; model/backend/OOD/version not saved | Partial | Result page has it transiently |
| Prediction Intelligence explains original model version | page narrative | resolves current active version | **No** | Historical attribution can drift |
| All classifiers share 10 features | README/maps | exact current artifacts confirm | Yes | Crop stage mappings differ |
| Barangay/provenance not ML | README/maps | absent from frames | Yes | Strongly verified |
| OOD only advisory | docs | `check_inputs` only adds fields | Yes | Range cache caveat |
| Crop fallback only on failure | README | broad exception, never confidence | Yes | Includes any output assembly error |
| Crop training uses no oversampling | trainer doc | trainer no SMOTE; builder uses targeted minority top-ups | Partial | Lifecycle wording must be precise |
| Calibration improves probability trust | trainer comment | current Eggplant severity log loss/Brier worsen | Partial | Calibration intent ≠ guaranteed improvement |
| Dataset lifecycle safe/atomic | maps | implemented with backup/replace/verify/rollback | Yes | State/rejection writes are additional |
| Training rollback restores previous package | maps | required track files restored; companions/test split omitted | Partial | Mixed package possible after certain failures |
| Verified classifier success always archived | maps | archive failure leaves deployed unregistered result | Partial | Exception is swallowed into detail |
| Active forecast is approved | docs | activation enforces approval; public reader filters only active | Operationally yes, structurally partial | Direct DB corruption could violate |
| EDA task “read-only” | ML task description | writes EDA PNGs/report | **No, in filesystem sense** | It is read-only with respect to datasets/models |
| Current collection 301 passed | README/manifest | 301 parametrized collection documented; not rerun here | Not newly verified | Source has 185 functions; last verified 2026-08-15 |
| Current raw→features pipeline | generic diagrams | live 2,205-row Rice table came via admin import, not current 467-row merge alone | Partial | Current state must be separated from canonical pipeline |
| Git not operational | docs | no runtime path invokes Git | Yes | Git is developer-only |

---

## 52. Defense-Oriented Technical Glossary

- **Authentication:** verifying identity through credentials/session.
- **Authorization/RBAC:** permitting actions based on role.
- **Blueprint:** Flask route group with shared prefix/guard.
- **Application factory:** function constructing/configuring Flask.
- **CSRF:** forged state-changing browser request; tokens bind action to session/page.
- **Session:** signed client cookie holding identity references; user is rechecked in DB.
- **Hash:** one-way digest; password hash cannot be decrypted.
- **Feature:** numeric input supplied to a model.
- **Target/label:** value a supervised model learns to predict.
- **Metadata/provenance:** descriptive context excluded from feature frame.
- **Decision Tree:** threshold-rule classifier; interpretable but can overfit.
- **Random Forest:** ensemble of randomized trees; votes/probabilities improve robustness.
- **Class weight:** higher training cost for minority-class mistakes; not new data.
- **Calibration:** remapping probability estimates to better frequency meaning; not accuracy itself.
- **Held-out split:** data not used in a particular fit, used for evaluation.
- **Stratification:** preserving class proportions across splits/folds.
- **Cross-validation:** repeated train/validation partitions for internal stability.
- **Confusion matrix:** actual-versus-predicted class counts.
- **Precision/recall/F1:** false-positive/recovery/balanced classification metrics.
- **OOD:** submitted inputs beyond training envelope; reliability warning.
- **Fallback:** deterministic expert rules used only after crop ML failure.
- **Fingerprint:** truncated SHA-256 of exact bytes, linking data and versions.
- **Artifact:** persisted model, category map, feature contract, metric, or package file.
- **Deployment:** files actually used by inference/serving.
- **Version registry:** DB rows mapping identity/state to archived packages.
- **Atomic replacement:** temporary same-directory file followed by `os.replace`.
- **Rollback:** restore prior files/transaction after failure.
- **Cache invalidation:** discard old in-memory derived data after state change.
- **Forecast readiness:** checks that monthly series/backtest are technically defensible.
- **Rolling-origin backtest:** repeatedly train on past and validate on later periods.
- **Seasonal Naive:** same month last year baseline.
- **SARIMA:** autoregressive integrated seasonal time-series model.
- **MASE:** absolute error scaled by seasonal-naive training differences.
- **sMAPE:** symmetric percentage error, zero-safe here.
- **Interval coverage:** fraction of actuals inside forecast intervals.
- **Field validation:** comparison against independently verified real future outcomes; not currently available.
- **CRISP-DM:** business/data understanding, preparation, modeling, evaluation, deployment process framing.

---

## 53. Current System State Summary

| Item | Current verified state |
|---|---|
| DB | integrity `ok`; 2 users, 114 predictions, 368 audit, 14 model versions, 5 forecast versions |
| Users | `admin` active admin; `staff1` active user |
| Predictions | Rice 51, Mango 47, Eggplant 15, legacy Corn 1; May–Aug 2026 |
| Rice dataset | 2,205 rows, 2 real, fingerprint `39be80e74f96d316` |
| Mango dataset | 836, 5 real, `36282ca4032cc540` |
| Eggplant dataset | 613, 4 real, `4d9da59defab99d8` |
| Weather managed file | 15 Visual Crossing daily rows, 33 cols, US units, fingerprint `94ad4f30630d60a0` |
| Rice deployed model | Decision Tree pest + RF severity; active `rice_v20260813_162305`; dataset current |
| Crops deployed model | calibrated RF pest/severity; active `crops_v20260717_131248`; match unverified |
| Rice forecast | active `forecast_rice_v20260730_231850`; Linear; MASE .7470; **Needs Revalidation** |
| Mango forecast | active `forecast_mango_v20260803_230818`; Linear; MASE .7998; current |
| Eggplant forecast | active `forecast_eggplant_v20260813_162828`; Linear; MASE .8686; current |
| Tests | 301 collected/last documented passed on 2026-08-15; not rerun in this inspection |
| Git pre-inspection | modified `features.csv`, Rice deployed/evaluation artifacts; untracked Eggplant forecast package; report did not yet exist |

The legacy Corn prediction cannot be analyzed by current Prediction Intelligence because current `CROP_MAP` supports only Rice/Mango/Eggplant. No GitHub connection is required for runtime. Without internet, manual prediction and historical-file pre-fill work; Visual Crossing current pre-fill fails gracefully to manual. Everything else depending only on local files/SQLite can operate, assuming dependencies are installed.

---

## 54. 50 Likely Thesis/System Defense Questions

### Q1
**Panel Question:** Trace one saved prediction end to end.  
**What the panel is testing:** Architectural understanding.  
**Technical points a correct answer should contain:**
- Predict template/weather/review JavaScript.
- `POST /predict`, validation, crop dispatch, ten features.
- Two outputs, metadata/OOD/taxonomy, then `_save_prediction`.
- Later Dashboard/History reuse.
**Relevant files/functions:** `templates/predict.html`; `predict_weather.js`; `predict_review.js`; `app/routes.py::predict_view,_save_prediction`; `src/predict*.py`.

### Q2
**Panel Question:** Why is `app/` separate from `src/`?  
**What the panel is testing:** Separation of concerns.  
**Technical points:**
- `app/` owns Flask, RBAC, DB, workflows, governance/presentation services.
- `src/` owns transforms, inference, training, analytics, statistics.
- Boundary is pragmatic, not perfectly pure.
**Relevant files/functions:** `app/__init__.py`; `app/routes.py`; `src/feature_engineering.py`; `src/forecasting.py`.

### Q3
**Panel Question:** How does the app start?  
**What the panel is testing:** Factory/startup knowledge.  
**Technical points:**
- `wsgi.py` calls `create_app` at import.
- Config/CSRF/schema/seed/blueprints/hooks/handlers.
- Dev server defaults debug on/0.0.0.0.
**Relevant files/functions:** `wsgi.py`; `app/__init__.py::create_app,_init_db`.

### Q4
**Panel Question:** Authentication versus authorization?  
**What the panel is testing:** Security fundamentals.  
**Technical points:**
- Authentication is username/hash/session/live reload.
- Authorization is main active-user versus admin-role guard.
- UI hiding is not the control.
**Relevant files/functions:** `app/auth.py`; `app/routes.py::_require_login`; `app/admin.py::_require_admin`.

### Q5
**Panel Question:** What prevents Agriculture Staff accessing admin pages?  
**What the panel is testing:** Server-side RBAC.  
**Technical points:**
- Admin blueprint `before_request` applies to all 59 routes.
- Requires active `g.user` and role `admin`.
- Staff gets 403 even with direct URL.
**Relevant files/functions:** `app/admin.py::_require_admin`; `app/auth.py::load_logged_in_user`.

### Q6
**Panel Question:** What happens to a deleted/inactive logged-in user?  
**What the panel is testing:** Session invalidation.  
**Technical points:**
- DB user reloaded by ID each request.
- Missing/inactive clears session and `g.user`.
- Access ends without waiting for cookie expiry.
**Relevant files/functions:** `app/auth.py::load_logged_in_user`.

### Q7
**Panel Question:** Why collect Barangay if it is not an ML feature?  
**What the panel is testing:** Metadata versus feature.  
**Technical points:**
- Localizes saved record/history/dashboard/GIS.
- No evidence for learned barangay-specific risk.
- Excluded from ten-column frames.
**Relevant files/functions:** `routes._save_prediction`; `feature_engineering.build_inference_row`; `predict_crops._build_crop_row`.

### Q8
**Panel Question:** List and derive the exact features.  
**What the panel is testing:** Feature contract.  
**Technical points:**
- Six numeric/time raw values + selected stage.
- `temp_range`, humidity bands, Jun–Nov season, crop stage ordinal.
- Exact serialized ordering.
**Relevant files/functions:** `src/train_model.py::FEATURE_COLS`; `src/feature_engineering.py`; `src/train_crop_rf.py::CROP_FEATURE_COLS`.

### Q9
**Panel Question:** How is training/inference mismatch prevented?  
**What the panel is testing:** Reproducibility.  
**Technical points:**
- Shared transform functions.
- Feature-column PKLs/order checks.
- Dataset-derived columns rebuilt.
- Training owns label artifacts.
**Relevant files/functions:** `feature_engineering`; `dataset_validation.prepare`; `predict_crops._feature_cols`.

### Q10
**Panel Question:** Why are there two Rice classifiers?  
**What the panel is testing:** Target design.  
**Technical points:**
- Pest identity is six-class target.
- Severity is Low/Moderate/High target.
- Different evaluated algorithms fit each task.
**Relevant files/functions:** `train_model.train_pest_model,train_severity_model`.

### Q11
**Panel Question:** Why Decision Tree for Rice pest?  
**What the panel is testing:** Model choice evidence.  
**Technical points:**
- Current comparison comments/report favor DT CV and interpretability.
- Depth/min-leaf regularization.
- It is not claimed universally superior.
**Relevant files/functions:** `train_model.PEST_ALGORITHM,_fit_decision_tree`; `models/model_comparison.json`.

### Q12
**Panel Question:** Why Random Forest for Rice severity?  
**What the panel is testing:** Ensemble rationale.  
**Technical points:**
- Separate nonlinear/noisy severity task.
- 300-tree balanced RF won stored comparison.
- Handles imbalance; still limited by generated labels.
**Relevant files/functions:** `train_model.RICE_RF_KWARGS,_fit_random_forest`.

### Q13
**Panel Question:** Why exclude climate-coverage rows only from Rice pest training?  
**What the panel is testing:** Dataset/target logic.  
**Technical points:**
- Rows widen weather to teach severity reliability.
- Would dilute intended pest-season relationship.
- Severity uses all rows.
**Relevant files/functions:** `train_model.train_pest_model`; `evaluate_model._run_cross_validation`.

### Q14
**Panel Question:** Does Predict retrain?  
**What the panel is testing:** Inference/training separation.  
**Technical points:**
- Routes call deployed joblib estimators only.
- No trainers/subprocess/artifact writes.
- Admin ML task is separate.
**Relevant files/functions:** `routes.predict_view`; `predict.predict`; `mlops.start_task`.

### Q15
**Panel Question:** Why calibrated Random Forests for Mango/Eggplant?  
**What the panel is testing:** Probability interpretation.  
**Technical points:**
- Sigmoid/Platt wrapper with five-fold calibration.
- Intended to improve probability reliability, not accuracy.
- Current calibration metrics are mixed, especially Eggplant severity.
**Relevant files/functions:** `train_crop_rf._make_estimator,_train_target`; `crop_models_report.json`.

### Q16
**Panel Question:** Is oversampling used?  
**What the panel is testing:** Precise data language.  
**Technical points:**
- Training uses class weights, no SMOTE.
- Dataset builder adds targeted minority top-up generated rows.
- Natural current distribution remains imbalanced.
**Relevant files/functions:** `train_crop_rf`; `build_crop_datasets._topup_minorities`.

### Q17
**Panel Question:** What happens if Mango/Eggplant ML fails?  
**What the panel is testing:** Resilience/transparency.  
**Technical points:**
- Broad exception triggers rules.
- Backend/is_ml/reason tags distinguish path.
- Not triggered by low confidence.
- Backend is not persisted.
**Relevant files/functions:** `predict_crops.predict_mango_ml,predict_eggplant_ml`; `rule_based.py`.

### Q18
**Panel Question:** What happens if Rice ML fails?  
**What the panel is testing:** Crop-specific failure contract.  
**Technical points:**
- No Rice rule fallback.
- Missing artifact has friendly admin guidance.
- Other exceptions shown/400; no row.
**Relevant files/functions:** `predict.py::_load_models`; `routes.predict_view,api_predict`.

### Q19
**Panel Question:** What is OOD and does it change output?  
**What the panel is testing:** Reliability versus prediction.  
**Technical points:**
- Min/max training envelope for five environmental values.
- Month skipped; stage/derived fields not checked.
- Warning only; prediction unchanged.
**Relevant files/functions:** `ood_check.check_inputs`; `training_ranges.json`.

### Q20
**Panel Question:** What is confidence?  
**What the panel is testing:** Probability literacy.  
**Technical points:**
- Max class probability for chosen pest/severity.
- Saved `confidence` is pest confidence only.
- Not field accuracy/certainty.
**Relevant files/functions:** `predict.py`; `predict_crops.py`; `routes._save_prediction`.

### Q21
**Panel Question:** Can you claim field accuracy?  
**What the panel is testing:** Scientific honesty.  
**Technical points:**
- No: overwhelmingly generated/rule labels.
- Held-out/CV test internal distribution.
- Need independent prospective field outcomes.
**Relevant files/functions:** current CSV `is_real`; `research_analysis._s7_limitations`.

### Q22
**Panel Question:** Why generated data?  
**What the panel is testing:** Data scarcity tradeoff.  
**Technical points:**
- Very few digitized anchors.
- Expands class/climate coverage and enables prototype modeling.
- Must preserve provenance and limit claims.
**Relevant files/functions:** `build_pest_dataset`; `build_crop_datasets`; managed provenance columns.

### Q23
**Panel Question:** What exactly is real versus generated weather/data?  
**What the panel is testing:** Provenance.  
**Technical points:**
- Real anchors are `is_real=1` office records.
- Major generated rows use real NASA daily/monthly weather with rule labels.
- Climate coverage uses plausible synthetic weather.
- Visual Crossing managed file is analytics/pre-fill context.
**Relevant files/functions:** dataset builders; CSV provenance fields; weather providers.

### Q24
**Panel Question:** Explain Accuracy, Precision, Recall, F1.  
**What the panel is testing:** Metrics.  
**Technical points:**
- Correct fraction; false-positive purity; true-class recovery; harmonic balance.
- Weighted averages favor large classes.
- None proves causality/field validity.
**Relevant files/functions:** `evaluate_model._compute_metrics`; `train_crop_rf._heldout`.

### Q25
**Panel Question:** What does the confusion matrix add?  
**What the panel is testing:** Per-class error analysis.  
**Technical points:**
- Actual versus predicted counts.
- Reveals class pairs and minority failure hidden by aggregate accuracy.
- Does not assess calibration.
**Relevant files/functions:** same evaluation modules/reports.

### Q26
**Panel Question:** How does dataset import avoid corruption?  
**What the panel is testing:** Transaction-like file workflow.  
**Technical points:**
- Hard schema/staging/row rejection/rederivation.
- Backup + same-directory atomic replace + verify.
- Rollback and cache/status/audit.
**Relevant files/functions:** `datasets.prepare_import,_atomic_write,_verify_prepared`; `dataset_validation`.

### Q27
**Panel Question:** What happens with partially invalid upload rows?  
**What the panel is testing:** Failure granularity.  
**Technical points:**
- Bad rows saved to rejection report.
- Valid rows deduplicated/prepared and can commit.
- Zero valid leaves old active file.
**Relevant files/functions:** `dataset_validation.clean_and_validate`; `datasets.prepare_import`.

### Q28
**Panel Question:** What is a dataset fingerprint?  
**What the panel is testing:** Lineage/staleness.  
**Technical points:**
- First 16 hex SHA-256 of exact bytes.
- Stored with model/forecast version.
- Live compare drives retraining/revalidation disclosure.
**Relevant files/functions:** `datasets.fingerprint`; `forecasting.file_fingerprint`; registries.

### Q29
**Panel Question:** Why cache invalidation?  
**What the panel is testing:** Runtime consistency.  
**Technical points:**
- Parsed datasets/models/packages otherwise remain stale in process.
- Clear both duplicate import identities.
- Known OOD/weather caches are separate caveats.
**Relevant files/functions:** `app/cache_invalidation.py`.

### Q30
**Panel Question:** What does MLOps mean here?  
**What the panel is testing:** Scope-specific terminology.  
**Technical points:**
- Admin local subprocess, backup, verify, deploy, archive, registry, rollback, cache, audit.
- Orchestrator versus trainer distinction.
- Not cloud automation.
**Relevant files/functions:** `app/mlops.py`; `scripts/run_admin_task.py`; trainers.

### Q31
**Panel Question:** Does classifier training require approval?  
**What the panel is testing:** Lifecycle distinction.  
**Technical points:**
- No; verified success auto-deploys/registers active.
- Forecasts use draft/approve/activate.
- State exact risks of archive failure.
**Relevant files/functions:** `mlops.start_task`; `forecast_ops.approve,activate`.

### Q32
**Panel Question:** What happens after successful classifier training?  
**What the panel is testing:** Deployment flow.  
**Technical points:**
- Deployed paths overwritten by trainer.
- Verify fresh artifacts/metrics.
- Archive/register active, preserve prior, clear caches/audit.
**Relevant files/functions:** `mlops._verify_outputs,_archive_version,start_task`.

### Q33
**Panel Question:** What happens if classifier restore fails halfway?  
**What the panel is testing:** Transaction/rollback.  
**Technical points:**
- Current files snapshotted.
- Atomic per-file copies/hash/load checks.
- File rollback + DB rollback; old pointer remains.
**Relevant files/functions:** `model_restore._snapshot_deployed,_rollback_deployed,restore`.

### Q34
**Panel Question:** Why legacy Rice label-map reconstruction?  
**What the panel is testing:** Backward compatibility.  
**Technical points:**
- Old archives predate companion map.
- Rebuild only from sorted unique restored categories.
- Never use current dataset; disclose unverifiable case.
**Relevant files/functions:** `model_restore.reconstruct_label_map,_settle_rice_label_map`.

### Q35
**Panel Question:** What is the forecast target?  
**What the panel is testing:** Claim discipline.  
**Technical points:**
- Monthly project record count.
- Not outbreak incidence/hectares/cases/guarantees.
- Zero means no record, not no pest.
**Relevant files/functions:** `forecasting.TARGET_LABEL,TARGET_DISCLAIMER,ZERO_MONTH_NOTE`.

### Q36
**Panel Question:** How are forecast candidates tested?  
**What the panel is testing:** Time-series validation.  
**Technical points:**
- Expanding rolling origin, normally 12-month validation/step.
- Training precedes validation; no random shuffle.
- Candidate failures isolated.
**Relevant files/functions:** `forecasting.design_backtest,run_backtest`.

### Q37
**Panel Question:** Why is MASE not accuracy?  
**What the panel is testing:** Metric literacy.  
**Technical points:**
- Ratio of MAE to seasonal lag-12 training scale.
- Lower is better; 0.747 means error scale, not percent correct.
- Explain <,=,>1.
**Relevant files/functions:** `forecasting.mase`.

### Q38
**Panel Question:** Why approve and activate forecasts separately?  
**What the panel is testing:** Governance.  
**Technical points:**
- Approval accepts evidence; activation changes public serving.
- Reverification and one-active transaction.
- Prevents automatic statistical recommendation deployment.
**Relevant files/functions:** `forecast_ops.approve,activate`; `forecast_versions`.

### Q39
**Panel Question:** What happens when forecast data changes?  
**What the panel is testing:** Staleness behavior.  
**Technical points:**
- Fingerprint mismatch gives Needs Revalidation.
- Old approved package remains served with disclosure.
- Historical chart can use new dataset while projection remains old.
**Relevant files/functions:** `forecast_active.get_active_package`; `forecast_ops.current_dataset_fingerprint`.

### Q40
**Panel Question:** Why SQLite?  
**What the panel is testing:** Architectural tradeoff.  
**Technical points:**
- Embedded transactional store, simple prototype deployment/backups.
- Operational rows/version pointers separate from large CSV/models.
- Limits: concurrency, indexing, multi-process scale.
**Relevant files/functions:** `predictions.db`; `app/db.py`; `_init_db`.

### Q41
**Panel Question:** What does prediction persistence omit?  
**What the panel is testing:** Provenance honesty.  
**Technical points:**
- No model version/backend/top probabilities/severity confidence/OOD/advice.
- Later analysis uses current metadata.
- Weather provenance is persisted.
**Relevant files/functions:** `routes._save_prediction`; `prediction_analysis._s1_summary`.

### Q42
**Panel Question:** How is the Dashboard sourced?  
**What the panel is testing:** Data lineage.  
**Technical points:**
- Saved prediction aggregates primarily.
- Empty filter falls back to Rice training data.
- Model metrics/static official/PAGASA/GIS are separate layers.
**Relevant files/functions:** `routes.dashboard,_load_db_chart_data,_load_training_chart_data`.

### Q43
**Panel Question:** System testing versus agricultural validation?  
**What the panel is testing:** Validation categories.  
**Technical points:**
- Tests verify coded behavior/security/failure handling.
- Model evaluation checks held-out/CV internal data.
- Agricultural validation requires independent real field outcomes/domain review.
**Relevant files/functions:** `tests/*`; evaluation modules; `research_analysis._s7_limitations`.

### Q44
**Panel Question:** Is GitHub necessary to run PestDSS?  
**What the panel is testing:** Operational dependencies.  
**Technical points:**
- No runtime Git call/path.
- Local Flask, SQLite, CSV, artifacts operate independently.
- Git is source versioning/distribution only.
**Relevant files/functions:** runtime imports/routes; `README.md` clean-clone section.

### Q45
**Panel Question:** What happens without internet?  
**What the panel is testing:** External dependency resilience.  
**Technical points:**
- Visual Crossing current pre-fill unavailable → manual.
- Historical local weather/manual and local classifiers still work.
- No internet needed for SQLite/dashboards if assets/dependencies local.
**Relevant files/functions:** `weather_service.get_weather`; `VisualCrossingProvider`; `HistoricalProvider`.

### Q46
**Panel Question:** What does Research Validation actually validate?  
**What the panel is testing:** Avoiding inflated claims.  
**Technical points:**
- Composite of dataset/preparation/CV/confidence/currency/coverage checks.
- Aggregates existing evidence; no new field experiment.
- “defence-ready” is software/research completeness.
**Relevant files/functions:** `research_analysis._s6_validation,get_research_report`.

### Q47
**Panel Question:** What does System Excellence measure?  
**What the panel is testing:** Operational metrics.  
**Technical points:**
- Presence, parseability, integrity, registry, config, storage, durations.
- Diagnostics do not execute models.
- Scores are not field accuracy.
**Relevant files/functions:** `system_health.get_system_report` and `_s*` sections.

### Q48
**Panel Question:** How does DB restore prevent admin lockout?  
**What the panel is testing:** Recovery security.  
**Technical points:**
- Validate staged DB/integrity/predictions.
- Count active admins before swap.
- Require seed env if zero; safety snapshot/rollback.
**Relevant files/functions:** `admin._validate_sqlite_upload,_restore_would_lock_out,backups_restore`.

### Q49
**Panel Question:** Which parts are automated versus administrator decisions?  
**What the panel is testing:** Governance boundary.  
**Technical points:**
- Automated: validation, derivation, backup, atomic write, inference, metrics, verification, cache/audit.
- Admin starts training/import/restore/backtest.
- Forecast approval and activation are separate human decisions.
**Relevant files/functions:** datasets, mlops, forecast_ops, admin routes.

### Q50
**Panel Question:** If you redesigned it for production, what would you change first?  
**What the panel is testing:** Critical engineering judgment.  
**Technical points:**
- Persist immutable prediction lineage and unify validation.
- Cross-process locks/transactional artifact deployment/unique classifier active constraint.
- Harden HTTPS cookies/server/secrets/rate limiting.
- Collect independent field data and prospective validation before model tuning.
**Relevant files/functions:** weaknesses in `routes`, `mlops`, `model_versions`, `wsgi.py`, dataset provenance.

---

## 55. Difficult Panel Follow-Up Questions

1. If `pest_categories.pkl` changes before the old Rice model, how could numeric classes be misnamed, and which workflows prevent or still permit it?
2. Why does the current Rice feature table have 2,205 rows while raw/merged have 467, and how should that be disclosed?
3. Why is calibration retained when Eggplant severity probability metrics worsened?
4. Why does the rule fallback use mean temperature when its own contract describes daytime high?
5. Could an active draft forecast be served if the DB were manually corrupted, and why?
6. What guarantees exactly one active classifier without a unique index, and what happens under multiple processes?
7. Is MLOps rollback truly complete when companion/test artifacts are omitted from the snapshot?
8. Why does an empty Mango Dashboard filter display Rice training fallback data?
9. How can Prediction Intelligence claim a version for an old row if version was never saved?
10. Why is a 30-day permanent session acceptable when deleted users are reloaded every request?
11. Does `class_weight='balanced'` fix data bias, or only change training loss?
12. How could random splits over generated rows overestimate generalization due to shared generator structure?
13. Why is the forecast's seasonal-naive candidate MASE not necessarily exactly 1 on aggregate folds?
14. Why use byte fingerprints in addition to monthly-series fingerprints?
15. What happens if audit logging fails after a successful action?
16. What operations work offline and which exact one requires Visual Crossing?
17. What is the difference between official outbreak records, training observations, saved predictions, and forecast records?
18. Why does OOD silently become “not flagged” when its artifact is missing, and is that fail-open behavior defensible?
19. What prevents path traversal in backup/model/forecast downloads/restores?
20. Which claims would require a prospective field trial that the current project does not have?

---

## 56. Claims I Must NEVER Make During Defense

- “The system diagnoses or confirms an outbreak.”
- “The generated rows are real farm outbreaks.”
- “97–99% crop-model accuracy is independent field accuracy.”
- “Confidence is the probability the event will truly happen in the field.”
- “MASE .747 means 74.7% forecast accuracy.”
- “Forecasts predict affected hectares or guaranteed outbreak cases.”
- “A zero-record month proves no pests existed.”
- “Barangay is an ML feature or the model learns barangay risk.”
- “The Visual Crossing/PAGASA source name affects the classifier.”
- “OOD changes or corrects the predicted class.”
- “Low confidence triggers the rule fallback.”
- “Clicking Predict trains the model.”
- “All invalid uploads replace the active dataset.”
- “Classifier training waits for Approve/Activate.”
- “Forecast approval automatically activates.”
- “Passing 301 tests validates agricultural biology.”
- “Prediction History preserves the exact model version/backend used.”
- “The current Rice dataset came solely from the current 467-row raw merge.”
- “The current shared crops model fingerprint is verified.”
- “The active Rice forecast is current.”
- “GitHub is required for normal system operation.”
- “The system is production-hardened for public internet/multi-worker deployment.”

---

## 57. Most Important Files and Functions to Memorize

1. `wsgi.py` — real entry point.
2. `app/__init__.py::create_app,_init_db,_seed_admin_password` — startup/security/schema.
3. `app/auth.py::login,load_logged_in_user,logout` — identity/session.
4. `app/routes.py::_require_login,predict_view,api_predict,_save_prediction,dashboard,history,api_crop_modules` — staff workflows.
5. `app/admin.py::_require_admin,users_*,dataset_*,backups_restore,ml_run,ml_restore_version,forecast_*` — admin HTTP boundary.
6. `app/db.py::log_action` — audit semantics.
7. `src/feature_engineering.py::build_inference_row,derive_features,classify_humidity,classify_season` — feature contract.
8. `src/train_model.py::FEATURE_COLS,train_pest_model,train_severity_model,run_training` — Rice modeling.
9. `src/predict.py::predict` — Rice inference.
10. `src/evaluate_model.py::_compute_metrics,_run_cross_validation,run_evaluation` — Rice evidence.
11. `src/build_pest_dataset.py::run_build,run_relabel_augment` — Rice generation/provenance.
12. `src/build_crop_datasets.py::_build_crop,_topup_minorities,_climate_coverage,run_build` — crop data.
13. `src/train_crop_rf.py::_make_estimator,_train_target,run` — calibrated RF training/evaluation.
14. `src/predict_crops.py::_build_crop_row,predict_mango_ml,predict_eggplant_ml` — crop inference/fallback.
15. `src/rule_based.py::predict_mango,predict_eggplant` — failure fallback.
16. `src/ood_check.py::check_inputs` — applicability disclosure.
17. `app/datasets.py::DATASETS,prepare_import,_atomic_write,fingerprint,dataset_status` — managed data.
18. `app/dataset_validation.py::clean_and_validate,prepare,rederive_frame` — data rules.
19. `app/cache_invalidation.py` — in-process consistency.
20. `app/mlops.py::TASKS,start_task,_verify_outputs,_archive_version,model_status` — classifier lifecycle.
21. `scripts/run_admin_task.py::main` — dispatcher, not trainer.
22. `app/model_restore.py::verify_archive,version_dataset_state,reconstruct_label_map,restore` — classifier recovery.
23. `src/forecasting.py::assess_readiness,SeasonalNaive,LinearTrend,Sarima,mase,run_backtest,recommend_champion,final_fit` — forecast science.
24. `scripts/run_forecast_task.py::main` — package builder.
25. `app/forecast_ops.py::start_backtest,verify_package,approve,activate,restore` — forecast governance.
26. `app/forecast_active.py::get_active_package` — public approved-package read path.
27. `app/model_metadata.py::build_prediction_details` — transient prediction transparency.
28. `app/prediction_analysis.py::get_prediction_intelligence` — stored-row interpretation caveat.
29. `app/research_analysis.py::get_research_report` — research composite.
30. `app/system_health.py::get_system_report` — software readiness, not field accuracy.

---

### Final defense framing

The most defensible one-sentence description is: **PestDSS is a role-protected, localized decision-support prototype that classifies likely pest/disease class and severity from a documented ten-feature environmental/stage contract, preserves operational prediction records, exposes transparent internal evaluation and limitations, and separately governs statistical forecasts of monthly project record frequency; it supports—not replaces—field inspection and agricultural judgment.**
