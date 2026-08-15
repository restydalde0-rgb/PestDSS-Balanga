# Part 13 of 15 — System Features

> **PestDSS Developer Training Guide — Part 13 of 15**
> Current-state refresh: 2026-08-15.

## Implemented staff features

- active-account login/logout with hashed passwords and session fixation protection;
- role-aware navigation and bilingual/contextual help;
- Rice/Mango/Eggplant pest/disease and severity prediction;
- manual, current-online, and historical file-based editable weather input modes;
- class probabilities, separate severity, explanation, advice, taxonomy, model/version/data/weather metadata, and OOD reliability warning;
- saved normal predictions, dashboard, filters, history, barangay risk/GIS;
- Crop Intelligence historical evidence;
- Trends & Forecast with descriptive history, exploratory scoped projections, classifier risk outlook, and separately governed approved packages.

## Implemented administrator features

- validated managed Dataset Management with import/CRUD/export/rejected reports;
- immediate no-restart cache and lifecycle status refresh;
- Dataset Intelligence, dynamic EDA, and Data Preparation explanation;
- background classifier training/evaluation with live console, backup, output verification, auto-deployment, archive/version registry;
- Model Version History with dataset-match disclosure and safe **Restore Version**;
- Model Understanding and report exports;
- forecast readiness/backtest/candidate evidence, approval/rejection, activation, active-package serving, restore, artifact/report exports;
- Prediction Intelligence for stored records without rerunning models;
- Research Validation and System Excellence aggregation/diagnostics;
- user management with last-admin safeguards;
- SQLite Backup & Restore with validation/rollback/lockout refusal;
- searchable Audit Log.

## Phase 1 autonomy features

`app/cache_invalidation.py` centrally clears both import identities for analytics and crop inference plus approved forecast package caches. Dataset import/CRUD now appears immediately without restart. Rice data preparation is independent from deployed artifact persistence and deterministic in its dataset labels. Failed upload status no longer condemns the active file. Fingerprints drive Needs Retraining and Needs Revalidation.

## Phase 2 classifier restore features

- supports `rice` and shared `crops` tracks;
- administrator-only CSRF-protected POST;
- archive path containment and required/non-empty/parseable checks;
- deployed snapshot, atomic replacement, hash and estimator-load verification;
- legacy Rice label-map handling from restored categories only;
- `BEGIN IMMEDIATE` active pointer update and exactly-one-active verification;
- file/DB rollback and introduced-file cleanup on failure;
- cache invalidation and Title Case audit;
- Current Dataset, Dataset Changed, and Unverified badges.

Successful classifier training remains auto-deploy after verification. Candidate approval and activation buttons exist only for forecasting.

## Forecast features and truth limits

Candidate methods are seasonal naive, linear trend with monthly seasonality, and SARIMA. Rolling historical backtests use MASE as champion metric. Active packages exist for all crops; Rice currently needs revalidation after a dataset fingerprint change.

The forecast target is record frequency in project data. A zero month means no record, not proven absence of pests. Approved forecasting is distinct from exploratory analytics.

## Security features

- live user row every request;
- global CSRF;
- HttpOnly/SameSite session cookie;
- safe redirect target;
- JSON 401/403 behavior for APIs;
- upload size bound and filename/path containment;
- safe SQLite restore validation;
- audit logging across significant operations.

## Not implemented

- operational autonomous historical-weather acquisition/versioning/refresh UI;
- independent Mango and Eggplant classifier training/version tracks;
- classifier candidate approval/activation after training;
- archive pruning UI;
- model_versions partial unique active index;
- multi-worker cross-process file mutation locks;
- field-confirmed outbreak surveillance or automatic diagnosis.

*Part 13 of 15 — PestDSS Developer Training Guide*
