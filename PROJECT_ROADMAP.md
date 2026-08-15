# PestDSS Bataan — Current Roadmap

**Reverified:** 2026-08-15
**Current checkpoint:** `bb7920d` on both `HEAD` and `origin/main`.

This roadmap distinguishes CRISP-DM product modules from the later Autonomy Hardening phases. Completion means implemented in the current source, not merely proposed in an older report.

## Completed platform work

- Core Flask DSS: authenticated Predict, Dashboard, Trends & Forecast, Crop Intelligence, History, About, and contextual help.
- Rice Decision Tree pest classifier and Random Forest severity classifier.
- Calibrated Random Forest pest/severity classifiers for Mango and Eggplant, with rule-based fallback only on ML failure.
- SQLite authentication, live-session user reload, two-role RBAC, CSRF, password hashing, inactive-account handling, audit logging, and administrator-safe database backup/restore.
- Dataset Management for Rice, Mango, Eggplant, and Weather: import, record CRUD, validation, canonicalization, rejected-row reporting, backups, atomic writes, fingerprints, and readiness status.
- Administrator CRISP-DM modules: Dataset Intelligence, Data Understanding (EDA), Data Preparation, ML Management, Model Understanding, Prediction Intelligence, Research Validation, and System Excellence.
- Forecast governance for Rice, Mango, and Eggplant: readiness, candidate backtesting, approval, activation, active-package serving, and restore.
- UX/design-system and grouped navigation refinement.
- Private Git/GitHub repository setup and clean-clone policy. Git remains developer versioning, not an operational dependency.

## Autonomy Hardening Phase 1 — complete

- Added `app/cache_invalidation.py` with alias-aware invalidation of `analytics`/`src.analytics` and `predict_crops`/`src.predict_crops`.
- Dataset mutations now refresh analytics, classifier, and forecast caches immediately; no Flask restart.
- Rice dataset preparation no longer overwrites deployed classifier artifacts.
- Rice prepared data receives deterministic labels; classifier training owns persisted label artifacts.
- Failed import attempts are distinct from active-file validation failures.
- Dataset changes immediately drive classifier **Needs Retraining** and forecast **Needs Revalidation**.
- Administrator-facing terminal instructions were removed from operational error paths.
- Added `tests/test_autonomy_phase1.py`; Phase-1 checkpoint was 261 passed.

## Autonomy Hardening Phase 2 — complete

- Added `app/model_restore.py` and `POST /admin/ml/version/<int:vid>/restore`.
- Rice and shared Mango/Eggplant classifier archives can be restored in-app by an administrator.
- Restore performs track/job/path/artifact preflight, non-empty/hash/load verification, deployed-file snapshot, safe replacement, rollback, `BEGIN IMMEDIATE` pointer update, exactly-one-active verification, cache invalidation, and Title Case audit actions.
- No partial unique index was added to `model_versions`.
- Legacy Rice archives without `pest_label_map.pkl` remain restorable; exact metadata is rebuilt only from restored categories, or disclosed as unavailable/unverified.
- Version history distinguishes Current Dataset, Dataset Changed, and Unverified.
- Added `tests/test_autonomy_phase2.py`; current collection and last verified full suite are 301 tests/passed.

## Current operational state

- Rice classifier: `rice_v20260813_162305`, active and current against the managed Rice dataset.
- Shared crops classifier: `crops_v20260717_131248`, active; dataset fingerprint is legacy NULL, so Mango/Eggplant match is unverified.
- Rice forecast: active/approved but **Needs Revalidation** because the Rice dataset changed after the package was built.
- Mango forecast: active, approved, and dataset-current.
- Eggplant forecast: active, approved, and dataset-current. The older “Eggplant has no forecast” gap is closed.

## Remaining work

### Autonomy Phase 3 — not implemented

Operational historical-weather autonomy remains incomplete. The current system can use an optional current-weather provider and historical file-based pre-fill, and it manages `Weather Data.csv`, but it does not provide a complete administrator workflow for acquiring, validating, versioning, and refreshing long-term operational weather history.

### Verified gaps

1. Establish a fingerprint baseline for the shared crops classifier by a future verified in-app retrain; never fabricate or backfill the legacy NULL row.
2. Decide whether Mango and Eggplant need independent classifier training/version tracks. Current `train_crops` trains and deploys them together.
3. Revalidate/backtest the Rice forecast against the current Rice dataset before claiming dataset-current forecast evidence.
4. Add a safe archive pruning/retention UI if operational storage growth warrants it. Current archives can be restored but not deleted in-app.
5. Add cross-process locking/coordination before multi-worker deployment of file-writing operations.
6. Add operational monitoring and production deployment instrumentation as deployment needs mature.

## Explicit non-goals of completed Phase 2

- no classifier candidate-approval workflow;
- no Approve or separate Activate button after classifier training;
- no model retraining during restore;
- no forecast execution during classifier restore;
- no rewriting of historical archive contents;
- no Git-based operational recovery.
