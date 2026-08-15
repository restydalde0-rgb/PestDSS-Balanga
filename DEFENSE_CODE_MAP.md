# PestDSS Bataan — Defense Code Map

**Current after Autonomy Hardening Phases 1 and 2; reverified 2026-08-15.**
Use this as the “where is it implemented?” index. Line numbers are navigation aids; function names are the stable reference.

## Fast panel answers

| Panel question | Exact implementation |
|---|---|
| Where is the Flask app assembled? | `app/__init__.py:create_app` (line 270); schema in `_init_db` (45) |
| Where is login/session handling? | `app/auth.py:login`, `logout`, `load_logged_in_user`, `login_required`, `admin_required` |
| Where is admin authorization enforced? | `app/admin.py:_require_admin` (blueprint `before_request`) |
| Where is CSRF enabled? | `app/__init__.py:create_app`; frontend token helper `static/js/ui_common.js` |
| Where are passwords hashed/checked? | `app/__init__.py:_init_db` and `app/admin.py` use `generate_password_hash`; `app/auth.py:login` uses `check_password_hash` |
| Where is prediction done? | route `app/routes.py:predict_view` (1118); Rice `src/predict.py:predict` (327); Mango/Eggplant `src/predict_crops.py:predict_mango_ml` (115), `predict_eggplant_ml` (191) |
| Where is the API prediction? | `app/routes.py:api_predict` (1523); it has no `_save_prediction` call |
| Where is feature engineering? | `src/feature_engineering.py:derive_features`, `build_inference_row` (217), `run_feature_engineering` (273) |
| Where is the 10-feature contract? | `src/train_model.py:FEATURE_COLS`, `src/train_crop_rf.py:CROP_FEATURE_COLS`, `src/predict_crops.py:CROP_FEATURE_COLS`, and the two committed feature-column PKLs |
| Where is OOD checked? | `src/ood_check.py:check_inputs` (46) |
| Where are output explanation/advice generated? | `src/predict.py:_build_explanation`, `_get_pest_advice`; crop helpers in `src/rule_based.py`, reused by `src/predict_crops.py` |
| Where is taxonomy attached? | `src/pest_taxonomy.py:attach_outbreak_type`, called after inference in `routes.predict_view`/`api_predict` |
| Where is prediction provenance built? | `app/model_metadata.py:build_prediction_details` (196), called after inference |
| Where is a prediction saved? | `app/routes.py:_save_prediction` (336), called only by `predict_view` |
| Where is dataset validation? | contracts in `app/datasets.py:DATASETS`; values in `app/dataset_validation.py:clean_and_validate` (144) |
| Where is bulk import? | `app/datasets.py:prepare_import` (725), route `app/admin.py:dataset_import` |
| Where is dataset CRUD? | `app/datasets.py:add_row` (654), `edit_row` (669), `delete_row` (685) |
| Where are deterministic Rice labels derived? | `app/datasets.py:_dataset_pest_map`; `app/dataset_validation.py:rederive_frame`; `src/feature_engineering.py:derive_pest_labels` |
| Where is dataset status/fingerprint decided? | `app/datasets.py:fingerprint` (389), `dataset_status` (517); model comparison in `app/mlops.py:dataset_matches_model` (365) |
| Where is alias-aware cache invalidation? | `app/cache_invalidation.py:clear_analytics_caches`, `clear_model_caches`, `clear_forecast_package_cache`, `invalidate_dataset_caches`, `invalidate_model_caches` |
| Where is model training started? | route `app/admin.py:ml_run`; orchestration `app/mlops.py:start_task` (585); subprocess dispatcher `scripts/run_admin_task.py:main` |
| Where is successful training archived/deployed? | outputs are produced into `models/`; verification in `app/mlops.py:_verify_outputs`; registry/archive in `_archive_version` (284); finish logic in `start_task` worker |
| Where is classifier restore? | route `app/admin.py:ml_restore_version` (990); engine `app/model_restore.py:restore` (511) |
| Where is restore archive validation? | `app/model_restore.py:version_dir`, `missing_artifacts`, `verify_archive`, `_load_check` |
| Where is restore file rollback? | `app/model_restore.py:_snapshot_deployed`, `_rollback_deployed`, `_deploy_file`, `_cleanup` |
| Where is legacy Rice compatibility? | `app/model_restore.py:reconstruct_label_map`, `_map_agrees`, `_settle_rice_label_map` |
| Where is dataset-match disclosure? | `app/model_restore.py:version_dataset_state`, `annotate_versions`; called from `app/mlops.py:list_versions` |
| Where is the classifier active pointer transaction? | `app/model_restore.py:restore`, Phase C: `BEGIN IMMEDIATE`, update track, count exactly one, commit |
| Where are restore audit names? | `app/model_restore.py:ACTION_STARTED`, `ACTION_SUCCEEDED`, `ACTION_FAILED` |
| Where is forecasting defined? | pure engine `src/forecasting.py`; lifecycle `app/forecast_ops.py`; active serving `app/forecast_active.py` |
| Where is forecast readiness? | `src/forecasting.py:assess_readiness` (241); `app/forecast_ops.py:validate_dataset` (589) |
| Where is forecast backtesting? | `src/forecasting.py:design_backtest`, `run_backtest` (996), `recommend_champion` (1121) |
| Where are candidate methods? | `src/forecasting.py:SeasonalNaive`, `LinearTrend`, `Sarima`; registry `CANDIDATES` |
| Where is MASE computed? | `src/forecasting.py:mase` (936); champion constant `PRIMARY_METRIC = 'MASE'` |
| Where are forecast approve/activate/restore actions? | `app/forecast_ops.py:approve` (625), `activate` (677), `restore` (775); routes in `app/admin.py` |
| Where is the active forecast read? | `app/forecast_active.py:get_active_package` (59) |
| Where are approved and exploratory forecasts kept separate? | `app/routes.py:api_crop_modules`, `src/analytics.py:build_forecast_modules`, `app/forecast_active.py:get_active_package` |
| Where is audit logging? | `app/db.py:log_action` (30); callers in auth/admin/mlops/model_restore/forecast_ops |
| Where is database backup/restore? | `app/admin.py:_snapshot_db`, `_validate_sqlite_upload`, `_restore_would_lock_out`, `backups_restore` |
| Where are EDA/Data Preparation analyses? | `app/eda_analysis.py:get_eda`; `app/data_preparation_analysis.py:get_preparation` |
| Where is Model Understanding? | `app/model_analysis.py:get_model_understanding` |
| Where is Prediction Intelligence? | `app/prediction_analysis.py:list_predictions`, `get_prediction_intelligence` |
| Where is Research Validation? | `app/research_analysis.py:get_research_report` |
| Where is System Excellence? | `app/system_health.py:get_system_report` |

## Prediction proof path

```text
templates/predict.html
  POST /predict
app/routes.py:predict_view
  validate → dispatch
Rice: src/predict.py:predict
Mango/Eggplant: src/predict_crops.py:predict_*_ml
  ↓
feature_engineering / deployed joblib artifacts / predict + predict_proba
  ↓
advice + explanation + ood_check + pest_taxonomy
  ↓
app/model_metadata.py:build_prediction_details
  ↓
app/routes.py:_save_prediction → predictions
```

The six raw user values are month, mean/max/min temperature, humidity, rainfall, and growth stage. Derived model columns are temperature range, humidity risk, season, and growth-stage encoding. Barangay never enters the feature frame. Weather source/mode is constructed after inference and is stored only as provenance.

## Dataset safety proof path (Phase 1)

| Guarantee | Code evidence |
|---|---|
| fixed schema cannot be redefined by an upload | `datasets.DATASETS[*].expected_columns`, `_schema_error` |
| type and category validation | `dataset_validation.clean_and_validate` |
| derived columns recomputed | `dataset_validation.prepare`, `rederive_frame`, `prepare_row` |
| Rice dataset preparation does not deploy artifacts | `dataset_validation.SELF_PERSISTS = set()`; pure `feature_engineering.derive_features` |
| old file recoverable | `datasets.backup`, `_restore_active` |
| safe replacement | `datasets._atomic_write` uses same-directory temp + `os.replace` |
| written file verified | `datasets._verify_prepared` |
| no-restart visibility | `datasets._invalidate_caches` → `cache_invalidation.invalidate_dataset_caches` |
| failed upload is not active corruption | `_write_import_failure` + `_active_file_problem` + `dataset_status` |
| immediate lifecycle status | `fingerprint`, `mlops.dataset_matches_model`, `forecast_ops.current_dataset_fingerprint` |

## Classifier lifecycle proof path

Training is a verified auto-deploy lifecycle, not a forecast-style approval lifecycle:

```text
admin.ml_run → mlops.start_task
→ backup outputs/current track → scripts/run_admin_task.py
→ train/evaluate → verify output manifest
→ artifacts are deployed in models/
→ mlops._archive_version → model_versions active row
→ prior version retained → cache clear → audit/UI
```

There is no classifier candidate row, Approve button, or separate activation route.

Restore is explicit:

```text
admin_ml.html Restore Version
→ admin_ml.js sets /admin/ml/version/<id>/restore
→ admin.ml_restore_version
→ model_restore.restore
```

Preflight checks existence, supported track, inactive target, no training conflict, archive containment, required non-empty artifacts, and parseability. File deployment snapshots current artifacts, uses temp files + `os.replace`, hashes archive vs deployed, and `joblib.load`s every deployed PKL. Phase C uses `BEGIN IMMEDIATE` and verifies one active row. Failure rolls back both files and DB state. The classifier registry has no unique partial index.

## Forecast lifecycle proof path

```text
admin.forecast_validate → forecast_ops.validate_dataset
admin.forecast_run → forecast_ops.start_backtest → scripts/run_forecast_task.py
→ forecasting.run_backtest / recommend_champion / final_fit
→ package + draft forecast_versions row
admin.forecast_approve → forecast_ops.approve
admin.forecast_activate → forecast_ops.activate
admin.forecast_restore → forecast_ops.restore → same activation verifier
forecast_active.get_active_package → Trends & Forecast
```

MASE below 1 means the candidate’s average absolute error is lower than the seasonal-naive scaling baseline over the backtest. It is not a percentage accuracy claim. Backtesting is historical method validation, not field validation of future outbreaks.

## Database write ownership

| Table | Normal writers |
|---|---|
| `predictions` | `routes._save_prediction` from `POST /predict` |
| `users` | administrator user routes; first-admin seed in `_init_db` |
| `audit_log` | `db.log_action` from auth/admin/lifecycle/export actions |
| `model_versions` | `mlops._archive_version`; `model_restore.restore` active pointer only |
| `forecast_versions` | `forecast_ops` backtest registration, approval/reject, activate/restore |

No table has a declared foreign key. Logical identity links use usernames and crop/track mapping so historical rows survive user deletion.

## RBAC and request protection

- `create_app()` installs `load_logged_in_user` before every request.
- `main._require_login` guards all 11 main rules.
- `admin._require_admin` guards all 59 admin rules.
- inactive/deleted users are cleared from the session by `auth.load_logged_in_user`.
- CSRF is global; Restore Version is a normal CSRF-bearing POST/redirect/GET action.
- `POST /admin/ml/version/<int:vid>/restore` cannot be called by staff or anonymous users.

## Tests that defend autonomy changes

- `tests/test_autonomy_phase1.py` — 24 cache/dataset/artifact/status/wording tests.
- `tests/test_autonomy_phase2.py` — 40 restore success/failure/rollback/legacy/RBAC/CSRF/audit tests.
- Entire current collection: 301 tests across eight modules.

The full file inventory and live row/version state are in `CURRENT_PROJECT_MANIFEST.md`; historical model metrics remain in their dedicated reports.
