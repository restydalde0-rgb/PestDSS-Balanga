# PestDSS Bataan — Defense Connectivity Map

**Reverified 2026-08-15.** Each row traces the current connection from browser surface to Python and durable state. A dash under “writes” means the operation is read-only apart from optional temporary export files and audit rows explicitly noted.

## Complete surface-to-state map

| Capability | Template → JavaScript | Route | Python engine | Reads | Writes / response |
|---|---|---|---|---|---|
| Login | `login.html` → `login.js` | GET/POST `/login` | `auth.login`, `db.log_action` | `users` | session + `audit_log`; redirect/flash |
| Logout | `base.html` account menu | GET `/logout` | `auth.logout` | session | clears session + audit |
| Prediction | `predict.html` → `predict_weather.js`, `predict_review.js` | GET/POST `/predict` | `routes.predict_view` → `predict.predict` or `predict_crops.predict_*_ml` → `model_metadata.build_prediction_details` | deployed model artifacts, OOD ranges, weather pre-fill data | `predictions`; rendered result |
| Inference API | JSON caller | POST `/api/predict` | `routes.api_predict` → same crop predictors | deployed artifacts | JSON only; no prediction row |
| Weather pre-fill | `predict.html` → `predict_weather.js` | GET `/api/weather` | `weather_service.get_weather` → `weather_providers` | provider or historical weather CSV | JSON pre-fill/provenance only |
| Dashboard | `dashboard.html` | GET `/dashboard` | `routes.dashboard` and chart helpers | `predictions`, evaluation reports, static outbreak/GIS context | rendered charts/cards |
| History | `history.html` | GET `/history` | `routes.history` | `predictions` | paginated HTML |
| Trends & Forecast | `analytics.html` → `analytics_dashboard.js` | GET `/analytics`; GET `/api/analytics/crop-modules` | `analytics.build_all`, `build_forecast_modules`, `forecast_active.get_active_package`, route risk helpers | managed datasets, active approved forecast row/package, deployed classifiers for risk outlook | HTML + JSON; no persistence |
| Crop Intelligence | `crop_intelligence.html` → `crop_intelligence.js` | GET `/crop-intelligence` | `routes.crop_intelligence`, `analytics.build_crop_records`, `pest_taxonomy.crop_outbreaks` | official/project observations, GIS/context | rendered historical intelligence |
| Context help | `base.html` → `info_popover.js` | GET `/api/help` | `help_registry.get_registry` | in-code help registry | versioned JSON |
| Dataset Management | `admin_datasets.html`, `dataset_view.html` → `admin_datasets.js` | `/admin/datasets...` | `datasets.prepare_import/add_row/edit_row/delete_row`, `dataset_validation` | managed CSV + state | backup, atomic CSV/state write, cache clear, audit, UI status |
| Dataset Intelligence | `admin_dataset_intelligence.html` → `dataset_intelligence.js` | GET page + `/<key>/profile` | `dataset_profile.get_profile`, `dataset_dictionary.get_dictionary` | managed CSVs, fingerprints | JSON/HTML; no data/model write |
| EDA | `admin_eda.html` → `eda_dashboard.js` | GET page + `/<key>/data` | `eda_analysis.get_eda` | managed CSVs | JSON charts/tables; no persistence |
| Data Preparation explanation | `admin_data_preparation.html` → `data_preparation_dashboard.js` | GET page + `/<key>/data` | `data_preparation_analysis.get_preparation` | dataset contracts/CSV, feature code, readiness | JSON; does not prepare or train |
| Classifier training | `admin_ml.html` → `admin_ml.js` | POST `/admin/ml/run/<task>`; GET status/results | `mlops.start_task` → `scripts/run_admin_task.py` → training/evaluation modules | managed datasets, current artifacts | backups/logs, deployed artifacts, classifier archive, `model_versions`, audit |
| Classifier Restore Version | `admin_ml.html` modal → `admin_ml.js:bindRestoreButtons` | POST `/admin/ml/version/<int:vid>/restore` | `admin.ml_restore_version` → `model_restore.restore` | target `model_versions` row/archive, deployed files, current fingerprints | safe file replacement, active pointer transaction, audit, cache clear, flash |
| Model Understanding | `admin_model_understanding.html` → `model_understanding_dashboard.js` | GET page/data/figure/export | `model_analysis.get_model_understanding`, export helpers | stored evaluation reports, version/audit history, comparison figures | JSON/figure; export temp file + audit |
| Forecast lifecycle | `admin_forecast.html` → `forecast_dashboard.js` | validate/run/approve/reject/activate/restore POSTs; data/status/artifact/export GETs | `forecast_ops` → `scripts/run_forecast_task.py` → `src.forecasting` | managed crop CSV, registry, packages | forecast package/log/row, lifecycle pointer, cache, audit |
| Prediction Intelligence | `admin_prediction_intelligence.html` → `prediction_intelligence_dashboard.js` | GET page/list/data/export | `prediction_analysis.list_predictions/get_prediction_intelligence` | saved prediction, prepared dataset, stored metrics | JSON; export temp file + audit; never reruns model |
| Research Validation | `admin_research_validation.html` → `research_validation_dashboard.js` | GET page/data/export | `research_analysis.get_research_report` | outputs of data/model/prediction analysis modules | JSON; export temp file + audit |
| System Excellence | `admin_system_excellence.html` → `system_excellence_dashboard.js` | GET page/data/doc/export | `system_health.get_system_report`, whitelist/export helpers | files, DB metadata, analysis services | JSON/doc; export temp file + audit |
| User Management | `admin_users.html` → `admin_users.js` | five POST routes + page GET | `admin.users_*` | `users` | users + audit + flash |
| Database Backup & Restore | `admin_backups.html` → `admin_backups.js` | create/download/restore | `_snapshot_db`, `_validate_sqlite_upload`, `_restore_would_lock_out`, `backups_restore` | live/uploaded SQLite | backup or safe DB swap/rollback + audit |
| Audit Log | `admin_audit.html` | GET `/admin/audit` | `admin.audit_page` | `audit_log` | filtered/paginated HTML |

## 1. Prediction connection in detail

```text
predict.html form
  ├─ predict_weather.js → GET /api/weather
  │    → weather_service → current provider OR historical CSV
  │    → editable values + provenance fields
  └─ POST /predict
       → routes.predict_view validates
       → Rice: feature_engineering.build_inference_row → predict.predict
       → Mango/Eggplant: predict_crops._build_crop_row → predict_*_ml
            └─ on artifact/inference failure only → rule_based fallback
       → model.predict + predict_proba → pest/severity/confidence
       → explanation/advice → ood_check → taxonomy
       → model_metadata.build_prediction_details
       → routes._save_prediction → predictions
       → predict.html result
```

The model frame contains exactly 10 features. Barangay is saved location metadata. Weather source, mode, reference, retrieval, modification, and rainfall-period fields are attached after inference and stored as provenance only. OOD adds a warning; it does not select another class.

`POST /api/predict` shares dispatch and inference but ends at `jsonify`; it never calls `_save_prediction`.

## 2. Dataset mutation connection (Phase 1)

```text
admin_datasets.html / dataset_view.html
→ POST import|add|edit|delete
→ admin.dataset_* route
→ datasets.prepare_import|add_row|edit_row|delete_row
→ fixed DATASETS column contract
→ dataset_validation.clean_and_validate
→ canonicalize + reject bad rows + rederive engineered fields
→ datasets.backup → _atomic_write → _verify_prepared
→ cache_invalidation.invalidate_dataset_caches
   ├─ both analytics module identities
   ├─ both crop-predictor identities
   └─ active forecast-package cache
→ fingerprint/status → audit → redirect/UI refresh
```

Rice preparation calls pure `feature_engineering.derive_features`; it does not write deployed classifier artifacts. Training owns `pest_categories.pkl`, `pest_label_map.pkl`, and trained model persistence. A rejected upload writes rejection/state evidence but leaves the active CSV intact, so “Last import attempt failed” and “active file invalid” are separate facts.

## 3. Classifier training connection

```text
admin_ml.html training form
→ POST /admin/ml/run/train_rice|train_crops
→ mlops.start_task
→ snapshot/backup current outputs
→ background scripts/run_admin_task.py
→ train_model + evaluate_model OR train_crop_rf
→ mlops._verify_outputs
→ files in models/ are the deployed result
→ mlops._archive_version copies the package
→ model_versions: prior track inactive, new row active
→ cache_invalidation.invalidate_model_caches
→ audit + status/results polling → admin_ml.js
```

After verification, successful training auto-deploys. The classifier lifecycle has no approval/candidate/activation step.

## 4. Classifier Restore Version connection (Phase 2)

```text
admin_ml.html version row Restore Version
→ admin_ml.js fills CSRF-bearing modal form action
→ POST /admin/ml/version/<id>/restore
→ admin._require_admin + app-wide CSRF
→ admin.ml_restore_version
→ model_restore.restore
   A preflight: version, track, inactive, no ML job, contained path,
                required non-empty/parseable artifacts
   B files: snapshot current → temp copy/os.replace → SHA-256 compare
            → Rice label-map settlement → joblib load check
   C DB: BEGIN IMMEDIATE → one selected-track active pointer
         → require COUNT(active)=1 → COMMIT
   D cache + disclosure + audit
→ flash message → ML Management
→ next prediction reads restored artifacts
```

If B or C fails, `_rollback_deployed` restores the snapshot and removes introduced files; the DB transaction rolls back; prior active remains active; caches clear; `Classifier Restore Failed` is audited. The registry has no classifier partial unique index.

Legacy Rice behavior is archive-local: missing `pest_label_map.pkl` is tolerated; an on-contract map is rebuilt from restored `pest_categories.pkl`. Current dataset contents never participate. If exact reconstruction is not verifiable, the administrator is told `Legacy version — label-map metadata unavailable/unverified`.

## 5. Forecast lifecycle connection

```text
admin_forecast.html + forecast_dashboard.js
→ Validate Dataset → forecast_ops.validate_dataset (no version)
→ Fit & Backtest → forecast_ops.start_backtest
→ scripts/run_forecast_task.py
→ forecasting.build_series / assess_readiness / design_backtest
→ SeasonalNaive + LinearTrend + Sarima
→ run_backtest → recommend_champion (MASE) → final_fit → validate_forecast
→ package under models/versions/forecast_* + draft forecast_versions row
→ Approve (still inactive)
→ Activate (approved only; BEGIN IMMEDIATE)
→ forecast_active.get_active_package
→ analytics crop modules / Trends & Forecast
→ Restore Previous Version uses the same verification/activation path
```

The target is the count of project observations in each month. The approved crop-level package stays available even while exploratory filters are applied, but it remains labelled crop-level. Exploratory filtered projections use `src.analytics` and their own requested horizon; they do not become approved packages or inherit the approved horizon.

## 6. Analysis-module connections

```text
Dataset CSVs
 ├─ dataset_profile → Dataset Intelligence
 ├─ eda_analysis → Data Understanding
 └─ data_preparation_analysis → Data Preparation explanation

Stored model reports + model_versions + audit_log
 └─ model_analysis → Model Understanding

predictions + prepared CSV + stored metrics
 └─ prediction_analysis → Prediction Intelligence

all read-only evidence above
 └─ research_analysis → Research Validation
     └─ system_health + file/DB/config checks → System Excellence
```

The analysis engines do not train, predict, mutate managed datasets, or alter version pointers. GET exports are the exception to literal no-write behavior: they create temporary report files and append audit rows.

## 7. Authorization and CSRF connection

```text
every request
→ app.before_request(auth.load_logged_in_user)
→ user row reloaded; inactive/missing → session cleared

main request → main._require_login
admin request → admin._require_admin

state-changing method
→ Flask-WTF CSRFProtect
→ hidden form csrf_token OR X-CSRFToken from ui_common.js
```

The new classifier restore inherits both the administrator blueprint guard and global CSRF without a route-specific bypass.

## 8. Durable-state ownership

| Store | Writers | Main consumers |
|---|---|---|
| `data/processed/features.csv` | Dataset Management; feature pipeline | Rice train, analytics, OOD/readiness, forecast |
| Mango/Eggplant training CSVs | Dataset Management; offline builders | crop training, analytics, forecast |
| `data/raw/Weather Data.csv` | Dataset Management | weather/analytics context |
| `models/*.pkl` | verified training; classifier restore | prediction, metadata |
| classifier archive dirs | successful training | classifier restore/version history |
| forecast package dirs | forecast backtest | forecast verify/activate/serve/restore |
| `predictions` | saved `/predict` | Dashboard, History, Prediction/Research analytics |
| `model_versions` | training archive + restore pointer | ML/version metadata |
| `forecast_versions` | forecast lifecycle | active package serving/admin history |
| `audit_log` | `db.log_action` | Audit, model/research/system history |

No operational arrow passes through Git. No classifier restore arrow passes through forecast tables. No forecast backtest arrow touches classifier PKLs.
