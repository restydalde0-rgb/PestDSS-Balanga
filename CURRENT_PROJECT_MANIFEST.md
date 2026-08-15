# PestDSS Bataan — Current Project Manifest

**System:** Pest and Crop Disease Outbreak Decision Support System for Balanga City, Bataan
**Reverified:** 2026-08-15 (Asia/Shanghai)
**Git checkpoint:** `bb7920d` — `Add autonomous classifier version restore`
**Remote checkpoint:** `origin/main` = `bb7920d`
**Test collection:** 301 tests
**Authority:** current source → filesystem → `app.url_map` → read-only SQLite → artifacts → tests → documentation.

This is the current-state source-of-truth snapshot after Autonomy Hardening Phases 1 and 2. It was rebuilt from the repository rather than copied from the prior manifest. Route enumeration used a throw-away database selected through `PESTDSS_DB_PATH`; live database inspection used SQLite `mode=ro`. No prediction, import, training, backtest, approval, activation, restore, user mutation, or backup operation was run.

The worktree already contained user-owned operational changes before this refresh: `data/processed/features.csv` and five Rice model/report artifacts were modified, and `models/versions/forecast_eggplant_v20260813_162828/` was untracked. They are the current filesystem state and were not altered by this documentation pass.

## 1. Current architecture at a glance

| Fact | Current value |
|---|---|
| Flask blueprints | 3: `auth`, `main`, `admin` |
| Registered URL rules | 73 total: 2 auth, 11 main, 59 admin, 1 static |
| Rules accepting POST | 22; no PUT, PATCH, or DELETE rules |
| Application tables | 5: `predictions`, `users`, `audit_log`, `model_versions`, `forecast_versions` |
| Live rows | 114 predictions; 2 users; 368 audit rows; 14 classifier versions; 5 forecast versions |
| Managed datasets | Rice, Mango, Eggplant, Weather |
| Classifier tracks | `rice`; `crops` (shared Mango/Eggplant) |
| Forecast tracks | `forecast_rice`, `forecast_mango`, `forecast_eggplant` |
| Python files in `tests/` | 9: `conftest.py` plus 8 test modules |
| Collected tests | 301 |

### Layer map

```text
Browser templates + static/js
        ↓ Flask routes, auth/RBAC, CSRF
app/routes.py | app/admin.py | app/auth.py
        ↓ service/orchestration modules
datasets | mlops | model_restore | forecast_ops | analysis modules
        ↓ scientific engines
src/feature_engineering.py | predict*.py | forecasting.py | training modules
        ↓ durable state
CSV datasets | models/*.pkl + JSON | models/versions/* | predictions.db
```

Git/GitHub is developer source versioning only. It is not consulted by dataset mutation, training, restore, forecasting, prediction, authentication, or any other operational workflow.

## 2. Route map derived from `app.url_map`

### Blueprint counts and access

| Owner | Rules | Access |
|---|---:|---|
| `auth` | 2 | `/login` is public; `/logout` is reachable without the main/admin guards |
| `main` | 11 | `main._require_login`; active signed-in user required |
| `admin` | 59 | `admin._require_admin`; active administrator required |
| Flask static | 1 | `/static/<path:filename>` |
| **Total** | **73** | |

### Auth and main rules

| Methods | Rule | Endpoint | State effect |
|---|---|---|---|
| GET, POST | `/login` | `auth.login` | POST changes session and appends audit success/failure |
| GET | `/logout` | `auth.logout` | clears session and, when logged in, appends audit |
| GET | `/` | `main.index` | read-only |
| GET | `/about` | `main.about` | read-only |
| GET | `/analytics` | `main.analytics_view` | read-only views; approved and exploratory forecast families remain separate |
| GET | `/crop-intelligence` | `main.crop_intelligence` | read-only |
| GET | `/dashboard` | `main.dashboard` | reads predictions and metric artifacts |
| GET | `/history` | `main.history` | reads saved predictions |
| GET, POST | `/predict` | `main.predict_view` | POST runs inference and saves one prediction |
| GET | `/api/analytics/crop-modules` | `main.api_crop_modules` | read-only computation |
| GET | `/api/help` | `main.api_help` | read-only registry |
| POST | `/api/predict` | `main.api_predict` | inference only; does **not** persist a prediction |
| GET | `/api/weather` | `main.api_weather` | editable weather pre-fill and provenance only |

### Admin rules grouped by subsystem

| Subsystem | Rules | Mutating rules |
|---|---|---|
| Users | page + add/edit/reset/toggle/delete | five POST rules under `/admin/users/...` |
| Dataset Management | page, view, status, profile, export, rejected report, import, add/edit/delete | import + three row CRUD POST rules |
| Dataset Intelligence | page | none |
| Data Understanding / EDA | page + per-dataset JSON | none |
| Data Preparation | page + per-dataset JSON | none |
| ML Management | page, status, results, EDA artifacts/report, training, classifier restore | `POST /admin/ml/run/<task>` and `POST /admin/ml/version/<int:vid>/restore` |
| Model Understanding | page, data, figure, export | export GET writes a temporary report and audit row only |
| Forecast Management | page, data, status, artifacts, export, validate, run, approve, reject, activate, restore | six POST rules |
| Prediction Intelligence | page, list, data, export | export GET writes a temporary report and audit row only |
| Research Validation | page, data, export | export GET writes a temporary report and audit row only |
| System Excellence | page, data, whitelisted docs, export | export GET writes a temporary report and audit row only |
| Backup & Restore | page, create, download, restore | create and restore POST rules; download GET appends audit |
| Audit Log | page | read-only |

The Phase-2 classifier endpoint is exactly `POST /admin/ml/version/<int:vid>/restore` (`admin.ml_restore_version`). It remains part of the existing `/admin/ml` mutation family; it does not create a new top-level family. It requires an active administrator and a valid CSRF token.

### Mutation-family correction

There are seven operational mutation families, not the old five:

1. authentication/session (`/login`, `/logout`);
2. saved prediction (`/predict`; `/api/predict` is POST but intentionally non-persistent);
3. users (`/admin/users/...`);
4. datasets (`/admin/datasets/...`);
5. database backup/restore (`/admin/backups/...`);
6. classifier/ML lifecycle (`/admin/ml/...`, including classifier Restore Version);
7. forecast lifecycle (`/admin/forecast/...`).

Several download/export GET routes also append an audit row, and report exports create a temporary file. They are read-only with respect to datasets, models, forecasts, predictions, and users, but are not literally storage-neutral.

## 3. Live SQLite schema and state (read-only)

**File:** `predictions.db` at the repository root
**Size/hash at audit start:** 212,992 bytes; SHA-256 `038acf1da41ba84e78570fe3ffaa060535b828148f0c85033c01febd4704cd25`.

| Table | Rows | Columns | Purpose |
|---|---:|---:|---|
| `predictions` | 114 | 26 | saved `/predict` requests, outputs, actor, and weather provenance |
| `users` | 2 | 7 | hashed accounts, roles, active/inactive status |
| `audit_log` | 368 | 7 | append-only action trail |
| `model_versions` | 14 | 9 | classifier archive registry for `rice` and `crops` |
| `forecast_versions` | 5 | 61 | forecast evidence, candidate metrics, approval, activation, and active pointer |
| `sqlite_sequence` | 5 | 2 | SQLite internal AUTOINCREMENT state, not an application table |

### Constraints and indexes

- `users.username` is `UNIQUE COLLATE NOCASE`; role is checked against `admin|user`; status against `active|inactive`.
- `model_versions.track` is checked against `rice|crops`.
- `forecast_versions.version_label` is unique; its lifecycle enums are validated in Python.
- `ux_forecast_active` is a partial unique index on `forecast_versions(track) WHERE active = 1`.
- `ix_forecast_track_created` indexes `forecast_versions(track, created_at DESC)`.
- SQLite also creates `sqlite_autoindex_users_1` and the autoindex for the unique forecast version label.
- No foreign keys, views, or triggers exist.
- **There is no partial unique index on `model_versions`.** Classifier restore uses `BEGIN IMMEDIATE`, updates the selected track, verifies exactly one active row, and commits.

### Users and audit

- Users: one active administrator and one active Agriculture Staff account. Credentials and hashes are intentionally not documented.
- Audit rows: 368. Restore action constants in source are `Classifier Restore Started`, `Classifier Restore Succeeded`, and `Classifier Restore Failed`. No live restore was executed merely to create those rows.

### Classifier registry

| Track | Rows | Active | Fingerprint state | Physical verification |
|---|---:|---|---|---|
| `rice` | 12 | id 15, `rice_v20260813_162305` | `{"rice":"39be80e74f96d316"}` matches current `features.csv` | all seven archive artifacts byte-match deployed files |
| `crops` | 2 | id 7, `crops_v20260717_131248` | NULL; legacy **Unverified**, never a confirmed match | all eight archive artifacts byte-match deployed files |

Five Rice rows and both crops rows have NULL fingerprints. Version history must label NULL/unparseable/key-mismatch state as **Dataset Match Unverified**. Other non-NULL historical versions are **Current Dataset** only when their stored per-dataset fingerprints equal the current managed files; otherwise they are **Dataset Changed — Retraining Recommended**.

### Forecast registry

| Crop | Versions | Active approved package | Dataset relation | Champion / MASE |
|---|---:|---|---|---|
| Rice | 3 | `forecast_rice_v20260730_231850` | package fingerprint `7a55c2bd5e864cf6`; current Rice is `39be80e74f96d316` → **Needs Revalidation** | linear trend / 0.7470 |
| Mango | 1 | `forecast_mango_v20260803_230818` | `36282ca4032cc540` matches current | linear trend / 0.7998 |
| Eggplant | 1 | `forecast_eggplant_v20260813_162828` | `4d9da59defab99d8` matches current | linear trend / 0.8686 |

All three active rows are `backtested`, `approved`, `active`, and `validation_status=passed`. MASE is a scaled error measure; it is not “accuracy.” The target is monthly **project observation frequency**, not guaranteed outbreaks, affected hectares, or confirmed field cases.

## 4. Current classifiers and feature contract

| Crop/target | Deployed estimator |
|---|---|
| Rice pest | `DecisionTreeClassifier` |
| Rice severity | `RandomForestClassifier` |
| Mango pest and severity | `CalibratedClassifierCV(RandomForestClassifier)` |
| Eggplant pest and severity | `CalibratedClassifierCV(RandomForestClassifier)` |

`src/rule_based.py` is an automatic fallback only for Mango/Eggplant when their ML artifacts cannot load or inference fails. Rice has no rule fallback.

Every deployed estimator and both feature-order artifacts expose this exact 10-feature contract:

```text
Month, temp, tempmax, tempmin, humidity, rainfall,
temp_range, humidity_risk, season, growth_stage_enc
```

`Barangay` is location metadata, not a classifier input. Weather mode/source/retrieval fields are provenance metadata, not classifier inputs. `ood_check.check_inputs()` annotates reliability against `models/training_ranges.json`; it does not replace or alter the model output.

## 5. Managed dataset structure

| Key | Runtime file | Rows | Columns | SHA-256 prefix | Current interpretation |
|---|---|---:|---:|---|---|
| `rice` | `data/processed/features.csv` | 2,205 | 21 | `39be80e74f96d316` | classifier Current; active forecast Needs Revalidation |
| `mango` | `data/processed/mango_training.csv` | 836 | 21 | `36282ca4032cc540` | classifier fingerprint unverified; forecast current |
| `eggplant` | `data/processed/eggplant_training.csv` | 613 | 21 | `4d9da59defab99d8` | classifier fingerprint unverified; forecast current |
| `weather` | `data/raw/Weather Data.csv` | 15 | 33 | `94ad4f30630d60a0` | analytics/pre-fill managed dataset; no classifier track |

Supporting datasets include `data/raw/pest_data.csv` (467×16) and `data/processed/merged_data.csv` (467×16). They are pipeline inputs/intermediates but are not among the four Dataset Management keys.

Rice has 21 columns: `Year`, `Month`, `Pest`, `Growth_Stage`, `Area_Affected`, `severity`, `is_real`, `source`, `label_source`, `synthetic_reason`, `generation_method`, the six raw environmental fields, and derived `temp_range`, `humidity_risk`, `season`, `growth_stage_enc`, `pest_label`. Mango/Eggplant use the same environmental and derived fields plus `Crop`; their 21-column ordering is enforced by `app.datasets.DATASETS`.

## 6. Repository structure re-enumeration

Counts below are live filesystem counts. “Immediate” excludes generated `__pycache__`; recursive raw/backups counts include nested machine-local material.

| Area | Current structure |
|---|---|
| Root runtime | `wsgi.py`, `requirements.txt`, `.env.example`, `predictions.db`; legacy/offline entry points `run_pipeline.py`, `run_rf_pipeline.py`, `analyze_data.py`, `eda.py` |
| `app/` | 26 Python modules; Flask/controller/service layer |
| `src/` | 24 Python modules; scientific, training, inference, and analytics engines |
| `templates/` | 27 HTML files: 25 immediate + two partials |
| `static/js/` | 20 JavaScript files |
| `static/css/` | one `style.css` |
| `static/gis/` | five deployed GeoJSON layers |
| `scripts/` | six Python scripts |
| `tests/` | nine Python files: one `conftest.py` + eight test modules |
| `data/raw/` | 10 immediate files, 97 recursively including climate evidence/bulk local material |
| `data/processed/` | four managed/intermediate CSVs + machine-local `_dataset_state/rice.json` |
| `models/` | 25 immediate deployed/comparison artifacts |
| `models/versions/` | 19 version directories: 12 Rice classifier, 2 crops classifier, 5 forecast |
| `docs/` | 26 files under `thesis_training/`: 15 parts, appendix, diagram sources/renders |
| `backups/` | machine-local; 451 files recursively across database/dataset/ML/legacy checkpoints |
| `logs/` | machine-local; 40 files recursively in root, `logs/ml`, and `logs/forecast` |

### Root runtime and offline files

| File | Purpose / reads / writes / callers | Class |
|---|---|---|
| `wsgi.py` | calls `create_app()` and runs Flask; reads environment | runtime-critical |
| `requirements.txt` | dependency contract for Flask, data science, forecast, tests | setup |
| `.env.example` | variable names only; not auto-loaded | documentation/config |
| `predictions.db` | operational users, saved predictions, audit, classifier/forecast registries | runtime-critical, private |
| `run_pipeline.py` | developer CLI for preprocessing → features → Rice train → evaluation; writes data/models | legacy/training-only; not operational dependency |
| `run_rf_pipeline.py` | developer comparison/crop-training orchestration; writes comparison/model artifacts | training-only/offline |
| `analyze_data.py` | standalone dataset inspection | read-only analysis |
| `eda.py` | standalone static EDA generator; reads datasets/models and writes `eda_output/` + `EDA_REPORT.md` | offline analysis/report generator |

### `app/` runtime map

| File | Purpose; reads/writes; callers/dependencies | Class |
|---|---|---|
| `__init__.py` | Flask factory, CSRF, cookie/session settings, idempotent schema migration/seed, blueprint registration | runtime-critical |
| `auth.py` | login/logout, live user reload, active-status enforcement, role decorators; reads users, writes session/audit | runtime-critical/security |
| `admin.py` | 59 admin routes; calls all admin services; writes only through explicit mutation/export helpers | runtime-critical/admin-only |
| `routes.py` | 11 authenticated DSS routes; prediction dispatch, saved prediction, dashboards, APIs | runtime-critical |
| `db.py` | SQLite connection and best-effort `log_action()` | runtime-critical |
| `datasets.py` | four managed CSV contracts, CRUD/import, backup, atomic write, verification, status/fingerprint | runtime-critical/admin mutation |
| `dataset_validation.py` | schema/type/canonicalization/rejection and pure re-derivation; no persistence | runtime-critical/admin data |
| `cache_invalidation.py` | clears both `analytics`/`src.analytics` and `predict_crops`/`src.predict_crops` aliases plus forecast packages | runtime-critical |
| `mlops.py` | in-app training job, backup/verification, auto-deploy, classifier version archive/registry/fingerprint | runtime-critical/admin training |
| `model_restore.py` | archive preflight, safe deploy/rollback, legacy Rice map, active-pointer transaction, disclosure | runtime-critical/admin restore |
| `forecast_ops.py` | forecast job/version/readiness/approval/activation/restore state machine | runtime-critical/admin forecast |
| `forecast_active.py` | resolves and slices only active approved forecast packages; caches by package state | runtime-critical/read-only serving |
| `forecast_sections.py` | builds the admin forecast page’s section payloads | admin-only/read-only presentation |
| `model_metadata.py` | post-inference algorithm/version/dataset/weather disclosure from live artifacts/registry | runtime-critical/read-only |
| `dataset_dictionary.py` | managed-column semantics tied to actual feature contracts | admin-only/read-only analysis |
| `dataset_profile.py` | dataset health/readiness/coverage profile | admin-only/read-only analysis |
| `eda_analysis.py` | dynamic four-dataset EDA | admin-only/read-only analysis |
| `data_preparation_analysis.py` | explains current preparation/feature pipeline | admin-only/read-only analysis |
| `model_analysis.py` | model metrics, configuration, history, comparison, exports | admin-only/read-only analysis |
| `prediction_analysis.py` | stored-prediction explanation and nearest-record analysis; never reruns models | admin-only/read-only analysis |
| `research_analysis.py` | aggregates data/model/prediction evidence into research views/exports | admin-only/read-only analysis |
| `system_health.py` | live health/readiness/document whitelist/exports; does not execute models | admin-only/read-only diagnostics |
| `weather_providers.py` | current Visual Crossing and historical-file adapters | runtime helper/read-only external/file |
| `weather_service.py` | safe weather pre-fill orchestration and provenance; never enters training/inference | runtime helper |
| `display_filters.py` | Jinja display formatting | frontend/runtime helper |
| `help_registry.py` | versioned contextual-help text returned by `/api/help` | documentation/runtime helper |

### `src/` engine map

| File | Purpose; reads/writes; callers/dependencies | Class |
|---|---|---|
| `predict.py` | Rice feature construction, artifact load, probabilities, severity, explanation, OOD | runtime-critical inference |
| `predict_crops.py` | Mango/Eggplant calibrated-RF inference with cached artifacts and rule fallback | runtime-critical inference |
| `feature_engineering.py` | shared transforms and `build_inference_row`; pure `derive_features`; pipeline `run_feature_engineering` writes features/artifacts | runtime-critical + training |
| `ood_check.py` | compares inputs with `training_ranges.json`; reliability annotation only | runtime-critical/read-only |
| `rule_based.py` | Mango/Eggplant fallback and shared advice/explanation logic | runtime fallback |
| `pest_taxonomy.py` | post-inference Pest/Disease taxonomy | runtime metadata |
| `analytics.py` | descriptive analytics, exploratory projections, risk modules; reads CSVs/models/DB through callers | runtime/read-only analytics |
| `forecasting.py` | pure monthly observation-frequency series, readiness, candidates, rolling backtest, MASE champion, final fit | forecast engine/training-only |
| `data_preprocessing.py` | raw pest/weather merge to `merged_data.csv` | training-only |
| `train_model.py` | Rice Decision Tree pest + Random Forest severity and label artifacts | training-only |
| `evaluate_model.py` | Rice evaluation JSON | training-only |
| `train_crop_rf.py` | shared Mango+Eggplant calibrated-RF training/report | training-only |
| `build_training_ranges.py` | OOD envelopes for deployed feature contract | training-only |
| `build_pest_dataset.py` | Rice dataset construction/relabel augmentation | offline dataset builder |
| `build_crop_datasets.py` | Mango/Eggplant dataset construction | offline dataset builder |
| `build_weather_dataset.py` | weather dataset construction/validation | offline dataset builder |
| `fetch_nasa_power.py` | NASA POWER download/cache adapter | offline dataset builder |
| `calibrate_weather.py` | PAGASA normal comparison/calibration | offline analysis |
| `compare_models.py` | Rice candidate comparison result; promotes nothing | offline analysis |
| `train_random_forest.py` | Rice RF comparison artifacts, not production serving | offline training |
| `train_dt_balanced.py` | balanced Rice DT comparison artifacts | offline training |
| `experiment_pest_augmentation.py` | baseline/candidate augmentation experiment | offline research |
| `experiment_rainfall.py` | rainfall feature experiment | offline research |
| `plot_model_comparison.py` | writes comparison figures | offline report generator |

### Templates, JavaScript, CSS, GIS

Templates: `403.html`, `about.html`, `analytics.html`, `base.html`, `crop_intelligence.html`, `dashboard.html`, `dataset_view.html`, `eggplant.html`, `history.html`, `index.html`, `login.html`, `predict.html`; admin templates for audit, backups, data preparation, dataset intelligence/management, EDA, forecast, ML, model/prediction/research/system analysis, users; partials `ui.html` and `workflow.html`.

JavaScript: global `main.js`, `ui_common.js`, `info_popover.js`; prediction `predict_weather.js`, `predict_review.js`; user/dashboard analytics `analytics_dashboard.js`, `crop_intelligence.js`; admin modules `admin_backups.js`, `admin_datasets.js`, `admin_ml.js`, `admin_users.js`, `data_preparation_dashboard.js`, `dataset_intelligence.js`, `eda_dashboard.js`, `forecast_dashboard.js`, `model_understanding_dashboard.js`, `prediction_intelligence_dashboard.js`, `research_validation_dashboard.js`, `system_excellence_dashboard.js`; plus `login.js`.

`static/css/style.css` is the consolidated visual system. `static/gis/` contains `balanga_city.geojson`, `balanga_barangays.geojson`, and three flood return-period layers. These are frontend assets; none is a classifier input.

### Scripts

| Script | Role / effects | Class |
|---|---|---|
| `run_admin_task.py` | subprocess dispatcher used by `mlops.start_task`; calls existing pipeline entry points | admin training-only |
| `run_forecast_task.py` | subprocess backtest/final-fit/package writer used by `forecast_ops` | admin forecast-only |
| `generate_demo_datasets.py` | builds upload-ready demo CSVs and may fetch weather | offline data generation |
| `prepare_gis.py` | transforms raw GIS sources into deployed GeoJSON | offline asset generation |
| `sandbox_analytics_demo.py` | isolated forecast demonstration; never live state | test/demo |
| `verify_forecast.py` | test/smoke runner | verification |

## 7. Current workflows

### Saved prediction

```text
templates/predict.html + predict_weather.js + predict_review.js
→ POST /predict → routes.predict_view
→ validate crop/barangay/month/weather/growth stage
→ feature_engineering.build_inference_row or predict_crops._build_crop_row
→ predict.predict OR predict_crops.predict_mango_ml/predict_eggplant_ml
→ deployed artifacts → class probabilities + severity
→ explanation/advice + taxonomy + OOD/reliability
→ model_metadata.build_prediction_details
→ routes._save_prediction → predictions table
→ Dashboard / History / Analytics / Prediction Intelligence / Research modules
```

`POST /api/predict` dispatches the same inference engines and returns JSON, but has no `_save_prediction` call and persists nothing.

### Dataset lifecycle (Phase 1)

```text
Admin Dataset Management → import/add/edit/delete
→ fixed schema + type/canonical validation
→ rejected-row report when needed
→ derived-feature recalculation
→ pre-write backup → atomic same-directory replace → post-write verification
→ cache_invalidation.invalidate_dataset_caches
→ SHA-256 fingerprint
→ classifier Needs Retraining / forecast Needs Revalidation where fingerprints differ
→ audit + immediate UI status
```

No restart, Git operation, or terminal command is required. A failed import attempt does not alter the active file and is displayed separately from an invalid active dataset. Rice preparation uses pure `derive_features()` and deterministic labels; deployed Rice classifier artifacts are written only by training.

### Classifier training and auto-deployment

```text
Dataset change → Needs Retraining
→ administrator POST /admin/ml/run/<task>
→ mlops backup + subprocess training/evaluation
→ output manifest verification
→ trained artifacts remain the deployed artifacts
→ mlops._archive_version + model_versions active pointer
→ previous package retained → caches invalidated → audit/UI
```

Successful classifier training still auto-deploys after verification. There is no classifier candidate approval, Approve button, or separate activation step.

### Classifier Restore Version (Phase 2)

```text
Model Version History → Restore Version
→ model_restore.restore
→ version/track/not-active/no-job/path/artifact preflight
→ snapshot current deployed files
→ safe temp-copy + os.replace + SHA-256 compare + joblib load verification
→ legacy Rice label-map settlement from restored categories only
→ BEGIN IMMEDIATE
→ deactivate selected track → activate target → verify exactly one active row
→ COMMIT → clear caches → audit → next prediction uses restored files
```

Failure restores snapshotted files, removes files introduced by the failed attempt, rolls back the DB transaction, leaves the previous active pointer in place, clears caches safely, audits failure, and reports it to the administrator.

Legacy Rice archives are not rejected solely for missing `pest_label_map.pkl`. When restored categories satisfy the original sorted-unique contract, `{category: index}` is rebuilt from those restored categories—never the current dataset. Otherwise the system discloses `Legacy version — label-map metadata unavailable/unverified`. Historical archives are not rewritten; future archives include the map as a companion artifact.

### Forecast lifecycle

```text
Managed dataset → readiness → rolling backtest
→ seasonal naive | linear trend + monthly seasonality | SARIMA
→ deterministic MASE champion recommendation
→ candidate package + forecast_versions row (draft, inactive)
→ administrator approval → administrator activation
→ active approved package served by forecast_active
→ later restore uses the same verified activation path
```

Forecast candidates require approval and activation. This lifecycle is intentionally different from classifiers. Approved crop-level forecasting and filtered exploratory analytics are separate computation families with separate horizons and provenance.

## 8. Security and authorization

- `load_logged_in_user()` reloads the user row every request. Missing/deleted/inactive users have their session cleared immediately.
- Passwords are stored with Werkzeug hashing; plaintext credentials are neither stored nor documented.
- Login clears the old session before setting identity, preventing session fixation; `next` is restricted to same-site relative paths.
- App-wide Flask-WTF CSRF protection covers POST/PUT/PATCH/DELETE. Forms carry a hidden token; JavaScript mutations use `X-CSRFToken` through `ui_common.js`.
- Session cookies are `HttpOnly` and `SameSite=Lax`. Without `PESTDSS_SECRET_KEY`, a secure ephemeral key signs only the current process and restart logs everyone out.
- Admin authorization is a blueprint-wide guard. Normal users receive 403 for admin pages; unauthenticated API callers receive JSON 401.
- `log_action()` records best-effort audit events without breaking the primary action.

### Navigation by role

Agriculture Staff: Home, Predict, Crop Intelligence, Dashboard, Trends & Forecast, History, About, Help, Logout.

Administrator: all staff functions plus Dataset Management, Dataset Intelligence, Data Understanding (EDA), Data Preparation, ML Management (including classifier Restore Version), Forecast Model Management, Model Understanding, Prediction Intelligence, Research Validation & Reporting, System Excellence & Readiness, User Management, Backup & Restore, Audit Log.

## 9. Tests

`python -m pytest --collect-only -q` on 2026-08-15 collected:

| Module | Tests |
|---|---:|
| `test_analytics_scope.py` | 39 |
| `test_autonomy_phase1.py` | 24 |
| `test_autonomy_phase2.py` | 40 |
| `test_exploratory_horizon.py` | 45 |
| `test_forecast_engine.py` | 28 |
| `test_forecast_lifecycle.py` | 17 |
| `test_forecast_rbac.py` | 93 |
| `test_security_config.py` | 15 |
| **Total** | **301** |

`tests/conftest.py` redirects database access to a throw-away file and guards against resolving to live `predictions.db`. Collection was used for this documentation pass; the last verified full-suite result supplied with the checkpoint is 301 passed.

## 10. Clean-clone behavior

- `predictions.db`, `backups/`, `logs/`, dataset state JSON, and classifier archives are machine-local/ignored.
- `_init_db()` creates the five application tables. A fresh database requires `PESTDSS_ADMIN_PASSWORD` to seed its first active administrator.
- Deployed-path classifier artifacts in `models/` are committed and can be loaded by inference, but a clean clone has no `model_versions` rows. Therefore they must be described as reproducibility/inference assets, not as a registered active version with verified dataset lineage.
- Committed forecast packages are evidence only. A package is served only when an active approved `forecast_versions` row points to it; a clean clone starts with none.
- Git is not an operational database, registry, deployment controller, or recovery system.

## 11. Dangerous files, commands, and edit-safety guide

| Target/action | Risk | Safe rule |
|---|---|---|
| `predictions.db` | users, audit, predictions, active pointers | inspect with SQLite `mode=ro`; use in-app backup/restore for operations |
| `models/*.pkl` and companion JSON/PKL | live classifier behavior | do not hand-copy; use verified training or Restore Version |
| `models/versions/*` | classifier/forecast recovery evidence | do not rewrite historical packages; no pruning UI exists |
| managed CSVs | changes analytics and model/forecast readiness | use Dataset Management for operational changes |
| `run_pipeline.py`, `run_rf_pipeline.py`, `src/train*.py` | can overwrite model/data artifacts outside normal audit/version flow | developer/offline only; not administrator instructions |
| `scripts/run_forecast_task.py` | creates forecast packages | invoked by in-app forecast orchestration, not routine direct use |
| direct SQLite UPDATE/DELETE | can desynchronize files and registries | prohibited for normal operations |

For documentation/diagnostics, use filesystem reads, AST/source inspection, a throw-away `PESTDSS_DB_PATH`, SQLite `mode=ro`, `pytest --collect-only`, and pre/post hashes. Never validate documentation by running prediction, training, backtest, approval, activation, or restore against live state.

## 12. Current known limitations

1. Operational acquisition/management of historical weather remains incomplete; current weather is optional pre-fill and the managed weather dataset is file-based. Autonomy Phase 3 is not implemented.
2. The active shared `crops` classifier row has no dataset fingerprint, so Mango/Eggplant dataset match is unverified until a future in-app shared-track retrain records both fingerprints.
3. Mango and Eggplant classifier training remains one shared `crops` task rather than per-crop training/activation granularity.
4. The active Rice forecast remains usable/approved but needs revalidation because the current Rice dataset fingerprint differs from its package.
5. Classifier/forecast version archives have no pruning/deletion UI.
6. File mutation/training locks are process-local; multi-worker deployment requires stronger cross-process coordination.
7. The live database and registry are intentionally not portable through Git; a clean clone has no operational history or active-version pointers.

Eggplant no longer belongs on the missing-forecast list: the live registry contains an approved active Eggplant package.

## 13. Documentation and diagrams

- `README.md` covers safe setup and clean-clone behavior.
- `DEFENSE_CODE_MAP.md` answers “where is this implemented?” with current functions.
- `DEFENSE_CONNECTIVITY_MAP.md` traces template → JavaScript → route → engine → state → response.
- `PROJECT_ROADMAP.md` separates completed Git/foundation/autonomy work from unbuilt weather autonomy.
- `docs/thesis_training/` is a 15-part current-system guide.
- `docs/thesis_training/diagrams/database_schema.*` includes all five application tables and distinguishes the forecast-only unique active index from classifier transactional enforcement.
- `docs/thesis_training/diagrams/ml_integration_workflow.*` includes auto-deploy and administrator classifier Restore Version.

Historical reports retain the facts and metrics true when they were written. Dated current-state clarifications should be read after, not retroactively merged into, their historical evidence.
