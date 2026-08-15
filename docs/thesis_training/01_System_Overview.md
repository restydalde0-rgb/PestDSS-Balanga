# Part 1 of 15 — System Overview

> **PestDSS Developer Training Guide — Part 1 of 15**
> Current-state refresh: 2026-08-15.

PestDSS Bataan is a localized decision-support system for Agriculture Staff and administrators in Balanga City. It combines supervised pest/severity classification, reliability/explanation metadata, saved operational predictions, historical intelligence, exploratory analytics, and governed statistical observation-frequency forecasts.

## What the system predicts

| Crop | Pest/disease model | Severity model | Failure behavior |
|---|---|---|---|
| Rice | Decision Tree | Random Forest | clear error if artifacts are unavailable |
| Mango | calibrated Random Forest | calibrated Random Forest | rule-based fallback |
| Eggplant | calibrated Random Forest | calibrated Random Forest | rule-based fallback |

All deployed estimators use the same 10 columns: `Month`, `temp`, `tempmax`, `tempmin`, `humidity`, `rainfall`, `temp_range`, `humidity_risk`, `season`, `growth_stage_enc`. Barangay is location metadata. Weather provenance describes how editable values reached the form; it is not model input. OOD warnings describe input-range reliability and never change the class selected by the model.

## What the forecast means

Forecasting estimates monthly **project observation frequency**. It does not promise real outbreaks, affected hectares, or confirmed field cases. Candidate methods are seasonal naive, linear trend with monthly seasonality, and SARIMA. Rolling backtests rank them by MASE. An administrator must approve and activate a candidate before public Trends & Forecast can serve it.

## Main architecture

```text
Templates + JavaScript
→ Flask auth/main/admin blueprints
→ dataset, ML restore, forecast, and analysis services
→ pure src/ scientific engines
→ CSV + joblib/JSON packages + SQLite
```

- `app/` owns HTTP, security, operational lifecycle, registries, and administrator analysis services.
- `src/` owns feature engineering, prediction, training, experiments, analytics, and pure forecasting.
- `templates/` and `static/` render the UI.
- `predictions.db` holds five application tables: predictions, users, audit, classifier versions, and forecast versions.
- managed CSVs and model packages remain filesystem state; they are not database tables.

Current registered routes: 73 total—2 auth, 11 main, 59 admin, and one Flask static rule. All main routes require an active session; every admin rule requires the `admin` role.

## User surfaces

Agriculture Staff can use Home, Predict, Crop Intelligence, Dashboard, Trends & Forecast, History, About, Help, and Logout.

Administrators receive all staff surfaces plus Dataset Management, Dataset Intelligence, Data Understanding, Data Preparation, ML Management, classifier Restore Version, Forecast Model Management, Model Understanding, Prediction Intelligence, Research Validation, System Excellence, User Management, Backup & Restore, and Audit Log.

## Current operational lifecycles

Dataset mutation is fully in-app: validate → canonicalize/reject → rederive → backup → atomic write → verify → invalidate caches → fingerprint/status → audit/UI. No restart, Git step, or terminal instruction is required. A rejected attempted import is distinct from corruption of the active file.

Successful classifier training verifies and auto-deploys its outputs, archives a package, and registers the newest row active. Classifiers have no candidate approval or separate activation button. An administrator may later select **Restore Version**; the system verifies the archive, snapshots the deployed files, restores safely, verifies estimator loads, transactionally moves the active pointer, invalidates caches, and audits the action.

Forecasts intentionally use a different lifecycle: readiness → backtest → candidate → approval → activation → active approved package → restore.

## Current checkpoint

- Git `HEAD` and `origin/main`: `bb7920d`.
- 301 tests collected; last verified full run: 301 passed.
- Rice classifier: active/current `rice_v20260813_162305`.
- Shared crops classifier: active `crops_v20260717_131248`, dataset fingerprint unverified because the legacy row is NULL.
- Rice/Mango/Eggplant each have an approved active forecast; Rice currently needs revalidation after a dataset change.

## Read next

Part 2 teaches staff operation; Part 3 teaches administration; Part 5 explains backend boundaries; Part 6 traces lifecycles; Part 11 documents SQLite; Part 15 traces ML and classifier restore.

*Part 1 of 15 — PestDSS Developer Training Guide*
