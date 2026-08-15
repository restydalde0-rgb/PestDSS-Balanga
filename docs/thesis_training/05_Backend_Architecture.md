# Part 5 of 15 — Backend Architecture

> **PestDSS Developer Training Guide — Part 5 of 15**
> Current-state refresh: 2026-08-15.

## Application composition

`app/__init__.py:create_app()` configures sessions/cookies, installs Flask-WTF CSRF, registers display filters, initializes/migrates SQLite, installs live user loading, registers `auth`, `admin`, and `main`, then installs error handlers.

| Blueprint | Rules | Guard |
|---|---:|---|
| `auth` | 2 | public login/logout behavior |
| `main` | 11 | `main._require_login` |
| `admin` | 59 | `admin._require_admin` |

The 73rd rule is Flask static delivery.

## Boundary rules

- Routes validate/translate HTTP and choose a service; scientific code does not know Flask.
- `app/` owns operational lifecycle and state coordination.
- `src/` owns transforms, model execution/training, statistical analytics, and experiments.
- SQLite holds operational records and pointers; CSVs/model packages remain filesystem stores.
- Git is outside the runtime dependency graph.

## Core operational services

| Service | Responsibility |
|---|---|
| `app/db.py` | SQLite connections and audit writer |
| `app/datasets.py` | managed CSV CRUD/import, backup/atomic write/status/fingerprint |
| `app/dataset_validation.py` | pure validation/canonicalization/preparation |
| `app/cache_invalidation.py` | centralized alias-aware analytics/model/forecast cache clearing |
| `app/mlops.py` | training job, output verification, deployment archive and registry |
| `app/model_restore.py` | classifier version verification, restore/rollback, pointer transaction, disclosures |
| `app/forecast_ops.py` | forecast readiness/job/package/approval/activation/restore |
| `app/forecast_active.py` | read active approved package only |
| `app/model_metadata.py` | post-inference algorithm/version/dataset/weather transparency |

## Prediction backend

`routes.predict_view` dispatches to `src.predict.predict` for Rice or `src.predict_crops.predict_*_ml` for Mango/Eggplant. Shared feature definitions come from `src.feature_engineering`; model column order is checked against serialized artifacts. Predictor returns class probabilities, severity, explanation/advice, method tags, and OOD. The route then attaches taxonomy, weather provenance, version metadata, and saves the result.

Rice loads artifacts on each call. Crop artifacts use `predict_crops._CACHE`, which is why Phase 1 invalidation clears both top-level and `src.` module identities. Mango/Eggplant catch load/inference failure and invoke `src.rule_based`; Rice reports missing artifacts.

## Dataset backend (Phase 1)

`datasets.DATASETS` is the hard contract; an upload cannot redefine columns. `prepare_import` stages parsing and cleaning before mutation, saves rejected rows, prepares derived fields, backs up, atomically writes, verifies, invalidates caches, and writes status. Record CRUD validates and rederives the entire Rice label mapping when a pest vocabulary change could renumber classes.

`dataset_validation.SELF_PERSISTS` is empty. Rice uses pure `feature_engineering.derive_features`; Dataset Management does not deploy labels/models. Training owns model and label artifact persistence.

`cache_invalidation.py` looks only at already-loaded module aliases and never raises. Dataset mutation clears analytics, crop-model, and approved forecast-package caches. Model mutation clears model metadata/crop caches. No restart is required.

## Classifier lifecycle backend

`mlops.start_task` serializes one ML job in process, backs up declared outputs, launches `scripts/run_admin_task.py`, verifies every declared output, rolls back failure, archives success, updates `model_versions`, clears caches, and audits. Training writes directly to the deployed artifact paths, so success after verification is auto-deployed.

`model_restore.restore` is a separate explicit administrator workflow:

1. read-only preflight;
2. deployed-file snapshot and safe replacement;
3. checksum + estimator-load verification and Rice metadata settlement;
4. `BEGIN IMMEDIATE` pointer update with exactly-one-active check;
5. cleanup/cache/disclosure/audit.

There is no `model_versions` unique partial index. Failure restores both filesystem and pointer state.

## Forecast backend

`src.forecasting` is pure statistics. It constructs a continuous monthly observation-frequency series, assesses readiness, creates rolling-origin folds, compares registered candidates, calculates MAE/RMSE/sMAPE/MASE/coverage, recommends the deterministic champion, performs final fit, and validates the package.

`forecast_ops` owns Flask-adjacent lifecycle and SQLite. Backtest packages are inactive drafts. Approval and activation are separate administrator actions. `ux_forecast_active` enforces one active row per forecast track. `forecast_active` verifies the active approved row/package/fingerprint before serving.

## Analysis services

`dataset_profile`, `eda_analysis`, `data_preparation_analysis`, `model_analysis`, `prediction_analysis`, `research_analysis`, and `system_health` form a read-only evidence stack. They reuse stored files/results rather than retraining or rerunning predictions. Exports write temporary response files and audit events only.

## Database

Current application tables and columns:

- `predictions` 26;
- `users` 7;
- `audit_log` 7;
- `model_versions` 9;
- `forecast_versions` 61.

There are no foreign keys. The forecast registry has two explicit indexes; classifier single-active state is transactional/application-verified. See Part 11 and the appendix for columns.

## Security model

Every request reloads the user record. The app distinguishes browser redirects from JSON 401/403. Passwords use Werkzeug hashes. Sessions are cleared before login identity is set and when a user becomes inactive. CSRF is global; templates use hidden tokens and JS uses the meta token through `ui_common.js`. Cookies are HttpOnly and SameSite Lax.

## Runtime-generated paths

- `backups/database`, `backups/datasets`, `backups/ml_runs`, restore snapshots;
- `logs/ml`, `logs/forecast`;
- `models/versions` packages;
- `data/processed/_dataset_state`;
- temporary export files in the OS temp directory.

These are operational state, not source architecture. A clean clone has no live DB registry and therefore no registered active classifier/forecast state even when reproducibility artifacts exist.

*Part 5 of 15 — PestDSS Developer Training Guide*
