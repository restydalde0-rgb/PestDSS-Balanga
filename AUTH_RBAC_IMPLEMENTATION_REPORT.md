# Authentication & RBAC Implementation Report

**Date:** 2026-07-21 (originally 2026-07-17; extended with the Dataset Management validate/clean/prepare engine, fingerprint-based model tracking, and the sectioned record editor)
**Scope:** Login system, two-role RBAC (Administrator / Agriculture Staff), User Management, Dataset Management **(now a full validate → clean → prepare pipeline with staging, rejected-rows reporting, dataset status tracking, and SHA-256 fingerprint-based model matching)**, Database Backup & Restore, ML Management with model versioning **and the live-execution system** (run console, step timeline, execution timer, pre-run backups, output verification, restore-on-failure, real result panels), and Audit Logging — integrated into the existing Flask DSS without changing any prediction logic, ML algorithm, dataset filename, or existing route URL.
**Companion document:** `AUTH_RBAC_DEVELOPER_AUDIT.md` (line-by-line developer walkthrough; Section 6 covers Dataset Management + validation/prepare/fingerprint, Section 8 covers the ML execution system, Section 9 covers versioning + fingerprint storage).

**What changed since 2026-07-17 (this revision):**
- Dataset Management evolved from a column-contract-only "replace-all import" into a **validate → clean → prepare** pipeline: per-value validation, safe cleaning, duplicate removal, a **staging** DataFrame that never touches the live file until it passes, a downloadable **rejected-rows report**, atomic write + automatic pre-mutation backup, and cache invalidation.
- New engine module **`app/dataset_validation.py`** owns the value rules and reuses the existing pipeline logic (never duplicates it): `feature_engineering.py` for Rice, `build_crop_datasets.py` stage maps for Mango/Eggplant, `pest_taxonomy.CROP_OUTBREAKS` for valid pest/disease names.
- **Fingerprint-based model tracking**: `model_versions` gained a `dataset_fingerprint` column; training stores the SHA-256 of the dataset(s) it consumed, and the system compares that against the current file to derive **dataset status** (Current / Ready to Retrain / Ready for Analytics / Validation Failed) and **model status** (Active / Needs Retraining / Training / Training Failed) — no manual "dirty" flag.
- Retraining remains a **separate, explicit administrator action** in ML Management; preparing a dataset only marks the model "Needs Retraining".
- The Add/Edit record editor was redesigned into a **sectioned, enterprise-style form** (friendly labels, dropdowns/toggles, read-only generated features, inline validation) — presentation only; the `col_<i>` submission contract and all backend behavior are unchanged.

---

## 1. Accounts & Roles

| Role | Access |
|---|---|
| **Administrator** | Everything: all DSS pages + `/admin/*` (users, datasets, backups, ML, audit) |
| **User (Agriculture Staff)** | All DSS pages (Home, Predict, Dashboard, Crop Intelligence, Trends & Forecast, History, About). **No** access to any `/admin/*` page, dataset file, model file, or the database — enforced server-side (403), not just hidden in the UI. |

Seeded accounts (change the passwords after first login):

| Username | Password | Role |
|---|---|---|
| `admin` | `<configured admin password>` — `PESTDSS_ADMIN_PASSWORD` **must** be set before the first run; there is no built-in default (see §33) | Administrator |
| `staff1` | `<configured staff password>` — set when the demo account was created | Agriculture Staff (demo account) |

> Credential values are deliberately not printed in this report. Read the built-in default
> from `app/__init__.py`, and change it after first login in any real deployment.

The seed is idempotent and self-healing: if the database ever ends up with **zero active administrators** (e.g. after restoring a backup that predates authentication), the default admin is recreated at startup so the system can never lock itself out.

---

## 2. New files

| File | Purpose |
|---|---|
| `app/db.py` | Shared `get_db()` + `log_action()` audit writer (breaks circular imports) |
| `app/auth.py` | `auth` blueprint: `/login`, `/logout`; `load_logged_in_user()`; **`@login_required`** and **`@admin_required`** decorators |
| `app/admin.py` | `admin` blueprint (`/admin/*`, 630 lines): user management, dataset management (now including the rejected-rows download and dataset-status JSON routes), backup/restore, ML management (now passing per-track dataset/model readiness to the page), audit log viewer |
| `app/datasets.py` | Dataset engine (503 lines): column contracts, lossless string round-trip, timestamped backups, atomic writes, thread lock, record CRUD, the staged **`prepare_import()`** pipeline, per-record validation on add/edit, SHA-256 `fingerprint()`, per-dataset status (`dataset_status()`) + persisted state, rejected-rows report storage, cache invalidation |
| `app/dataset_validation.py` | **(NEW)** Value-level rules engine (365 lines): `clean_and_validate(key, df)` (schema + value validation, cleaning, dedup, rejected-rows), `prepare(key, df)` (re-derives engineered columns — Rice via `feature_engineering.run_feature_engineering`, crops via the shared classifiers + `MANGO_STAGES`/`EGGPLANT_STAGES`), and `prepare_row()` for single-record edits. Reuses `pest_taxonomy.CROP_OUTBREAKS` for valid pest/disease names; never duplicates a transform |
| `app/mlops.py` | Background one-at-a-time task runner (subprocess + live log), model version archiving/rollback, metrics readers, the execution system (per-task output manifests `TASK_OUTPUTS`/`TASK_VERIFY`, timestamped pre-run backups to `backups/ml_runs/`, restore-on-failure, output verification, `task_results()`) — **and now the fingerprint layer**: `TRACK_DATASETS`, `_current_dataset_fingerprints()`, `dataset_fingerprint_for()`, `dataset_matches_model()`, `model_status()`, `training_readiness()`; `_archive_version()` stores the consumed datasets' fingerprints (759 lines) |
| `scripts/run_admin_task.py` | CLI dispatcher that calls the **existing** `run_*()` pipeline functions (zero duplicated training logic) |
| `templates/login.html` | Sign-in page (username, password + show/hide, remember-me, forgot-password placeholder) |
| `templates/403.html` | Styled Access Restricted page |
| `templates/admin_users.html` | User Management (KPI strip, table, add/edit/reset/deactivate/delete modals) |
| `templates/admin_datasets.html` | Dataset cards (records, last modified, view/export/import) |
| `templates/dataset_view.html` | Generic paginated + searchable record table with add/edit/delete modals (serves all 4 datasets) |
| `templates/admin_backups.html` | Backup creation/history/download + restore with typed `RESTORE` confirmation |
| `templates/admin_ml.html` | Rebuilt around the live-execution system: Run Console (status badge, execution timer, marker-driven progress bar, step timeline, dark live console with auto-scroll/collapse), Run Results panel (verified-outputs badge, summary chips, task-specific outputs), Current Model Performance table, pipeline operation cards, Model Version History with staged new-version reveal (260 lines) |
| `templates/admin_audit.html` | Filterable, paginated audit trail |
| `static/js/login.js`, `admin_users.js`, `admin_datasets.js`, `admin_backups.js` | Page scripts (external files + `data-*`/JSON islands, per the project's no-Jinja-in-script convention) |
| `static/js/admin_ml.js` | The execution-system engine (862 lines): fetch-runs tasks, polls `/admin/ml/status` every 1 s, streams the real subprocess log with arrival timestamps, advances the step timeline **only** on the scripts' own log markers, drives timer/progress, renders real results from `/admin/ml/results/<task>` (EDA gallery, metric tiles, labeled confusion matrices, feature-importance bars, download buttons) and refreshes the metrics/version tables in place — no page reload, nothing simulated |
| `app/eda_analysis.py` | **(NEW, 2026-07-21)** Read-only Data Understanding engine (CRISP-DM Phase 2). `get_eda(key)` computes the fourteen research sections (overview, descriptive statistics, missing values, duplicates, distributions, Pearson correlation, IQR outliers, class distribution, seasonality, crop-specific summary, feature relationships, leakage screening, auto-generated insights, computed limitations) for each managed dataset, dynamically from the file on disk. Cached by the combined dataset fingerprints; JSON-serialisable (numpy/NaN scrubbed). Reuses `datasets`, `dataset_dictionary`, `dataset_validation`, `pest_taxonomy` — never writes a file, calls `prepare()`, touches a model or the DB |
| `templates/admin_eda.html` | **(NEW, 2026-07-21)** The Data Understanding page shell: header, advisory, dataset switcher, sticky jump-nav and the fourteen collapsible section cards. A Jinja `eda_sections` list drives both the jump-nav and the shells so they never drift. No Jinja in `<script>`/inline styles (project convention); dataset keys/URLs are passed via `data-*` attributes |
| `static/js/eda_dashboard.js` | **(NEW, 2026-07-21)** Client renderer (~640 lines): fetches `/admin/eda/<key>/data`, draws the sections with Chart.js (histograms, category/severity bars, doughnut, line, season-stacked bars, boxplot spread bars) plus a CSS-grid Pearson heatmap; hides sections the backend marks unavailable (e.g. weather has no class/target sections). Pure presentation — every number comes from the backend |
| `app/data_preparation_analysis.py` | **(NEW, Phase 3 — 2026-07-21)** Read-only Data Preparation & Feature Engineering engine (CRISP-DM Phase 3). `get_preparation(key)` computes the sixteen sections (preparation overview, CRISP-DM pipeline map, raw-vs-prepared, cleaning actions, missing-value strategy, duplicate handling, data-type conversion, feature-engineering registry, feature selection/exclusion, target construction, encoding & scaling, prepared preview, readiness assessment, warnings & limitations, data lineage, research summary) dynamically from the file **and the project's own preparation rules**. Cached by the combined dataset fingerprints + active model versions; JSON-safe; no absolute paths. **Reuses (never duplicates)** `eda_analysis` helpers, `dataset_profile`, `dataset_dictionary`, `datasets`, `dataset_validation`, `feature_engineering`, `train_model.FEATURE_COLS`, `mlops`. Never writes a file, calls `prepare()`, touches a model or the DB |
| `templates/admin_data_preparation.html` | **(NEW, Phase 3 — 2026-07-21)** The Data Preparation page shell: header, advisory, dataset switcher, **Validate & Prepare / Retrain deep-link buttons** (to the existing Dataset/ML Management routes — no second preparation button), sticky jump-nav and the sixteen collapsible section cards. A Jinja `prep_sections` list drives both the jump-nav and the shells. No Jinja in `<script>`; deep-link URLs + dataset keys travel via `data-*` |
| `static/js/data_preparation_dashboard.js` | **(NEW, Phase 3 — 2026-07-21)** Client renderer (~640 lines): fetches `/admin/data-preparation/<key>/data`, draws the sections with Chart.js (raw-vs-prepared bars, missing bar, feature-role doughnut, target-distribution bars) plus HTML/CSS CRISP-DM pipeline strip, feature-lineage diagram and upstream chain; renders "Not applicable" states for weather's crop-only sections. Canvases are appended to the DOM before `new Chart()` (the Phase-2 0×0 fix). Pure presentation |
| `app/model_analysis.py` | **(NEW, Phase 4 — 2026-07-22)** Read-only Model Understanding engine (CRISP-DM Modeling). `get_model_understanding(track)` (track ∈ rice/mango/eggplant) computes the sixteen sections (overview, why-this-algorithm, training configuration, model pipeline, feature importance, confusion matrix, performance, cross-validation, overfitting, comparison, version history, training history, limitations, insights, export, help) by **reading** the pipeline's existing metric reports. Derives only what is not stored — per-class precision/recall/F1 and TP/FP/TN/FN from the saved confusion matrices, training duration from paired audit rows, model file sizes. Cached by active versions + model-file mtimes; JSON-safe; no absolute paths. `export_report(track, kind)` builds Markdown/CSV from the payload. **Reuses** `mlops` (`_load_json`, `list_versions`, `active_versions`, `model_status`, `last_trained`), `datasets`, `app.db` (read-only audit query), `rf_params.json`, `eda_analysis._py`. NEVER trains, retrains, loads or scores a model, recomputes an existing metric, or writes to models/data/DB |
| `templates/admin_model_understanding.html` | **(NEW, Phase 4 — 2026-07-22)** The Model Understanding page shell: header, advisory, model switcher (Rice DT / Mango RF / Eggplant RF), a link to ML Management, sticky jump-nav and the sixteen collapsible section cards. A Jinja `mu_sections` list drives both the jump-nav and the shells. No Jinja in `<script>`; figure/track URLs via `data-*` |
| `static/js/model_understanding_dashboard.js` | **(NEW, Phase 4 — 2026-07-22)** Client renderer (~640 lines): fetches `/admin/model-understanding/<track>/data`, draws the sections with Chart.js (feature-importance bars, cross-validation per-fold bars, 3-way comparison bars) plus a CSS confusion-matrix grid and CRISP-DM pipeline strip; a Pest/Severity sub-model toggle; lazy-loaded comparison figures; export buttons. Canvases appended to the DOM before `new Chart()`. Pure presentation |
| `app/prediction_analysis.py` | **(NEW, Phase 5 — 2026-07-22)** Read-only Prediction Intelligence engine (CRISP-DM Evaluation). `list_predictions(q, limit)` + `get_prediction_intelligence(pid)` explain a STORED prediction across ten sections (summary, explanation, feature contribution, confidence, similar records, decision support, reliability, lineage, research notes, export) by **reusing the project's own pure explanation/advice generators** (`predict._build_explanation`/`_get_pest_advice`, `rule_based._build_mango/eggplant_explanation` + advice/seasonal dicts), the stored model metric reports, the Phase-4 `model_analysis` reliability, and a normalised nearest-neighbour over the prepared training CSVs. Cached by (id + dataset fingerprints + active versions); JSON-safe; no absolute paths. `export_report(pid, kind)` builds Markdown/CSV. **Never** loads a `.pkl`, calls `model.predict`, re-runs a prediction, or writes to models/data/DB |
| `templates/admin_prediction_intelligence.html` | **(NEW, Phase 5 — 2026-07-22)** The Prediction Intelligence page shell: header, advisory, a searchable **prediction selector**, jump-nav and the ten collapsible section cards. A Jinja `pi_sections` list drives both the jump-nav and the shells. No Jinja in `<script>`; list/data URLs via `data-*` |
| `static/js/prediction_intelligence_dashboard.js` | **(NEW, Phase 5 — 2026-07-22)** Client renderer (~500 lines): fetches `/list` (debounced search selector) and `/<id>/data`, draws the ten sections with Chart.js (feature-importance bar) plus HTML/CSS confidence meter, similarity bars, CRISP-DM lineage strip and tables. Canvases appended to the DOM before `new Chart()`. Pure presentation |
| `app/research_analysis.py` | **(NEW, Phase 6 — 2026-07-22)** Read-only Research Validation & Reporting engine (CRISP-DM final research layer). `get_research_report()` **aggregates** the read-only outputs of the Phase 2–5 engines into ten research sections (overview, dataset provenance, experiment history, model comparison, reproducibility, validation, limitations, contributions, reports, thesis-defence summary). Cached by (dataset fingerprints + active versions + prediction count); JSON-safe; no absolute paths. `export_report(kind)` builds seven Markdown/CSV report types. **Reuses** `dataset_profile`, `data_preparation_analysis`, `model_analysis`, `mlops`, `datasets`, `eda_analysis._py`, `app.db.get_db` (read-only). Introduces **no new model/statistical computation**; never trains, re-runs a model/prediction, or writes to models/data/DB |
| `templates/admin_research_validation.html` | **(NEW, Phase 6 — 2026-07-22)** The Research Validation & Reporting page shell: header, advisory, jump-nav and the ten collapsible section cards. A Jinja `rv_sections` list drives both the jump-nav and the shells. No Jinja in `<script>`; the export base URL is passed via `data-*` |
| `static/js/research_validation_dashboard.js` | **(NEW, Phase 6 — 2026-07-22)** Client renderer (~430 lines): fetches `/research-validation/data`, draws the ten sections with Chart.js (model-comparison grouped bars) plus HTML/CSS readiness hero, version timeline, reproducibility pipeline strip, validation checklist, provenance cards and the seven report-export buttons. Canvases appended to the DOM before `new Chart()`. Pure presentation |
| `app/system_health.py` | **(NEW, Phase 7 / RC1 — 2026-07-22)** Read-only System Excellence & Deployment Readiness engine. `get_system_report()` verifies the whole DSS across ten sections (system health, performance, data integrity, diagnostics, deployment readiness, documentation, maintenance, metrics, thesis-defence mode, final release checklist) via file/DB/config checks + reuse of the Phase 2–6 engines. Computed live (fresh); JSON-safe; no absolute paths. `list_docs()`/`doc_path()` whitelist the doc route; `export_report(kind)` builds a release report / health CSV. **Never** loads/executes a `.pkl`, runs a prediction, trains, or writes to models/data/DB |
| `templates/admin_system_excellence.html` | **(NEW, Phase 7 — 2026-07-22)** The System Excellence page shell: header, advisory, a **Refresh diagnostics** button, jump-nav and the ten collapsible section cards. A Jinja `sx_sections` list drives both the jump-nav and the shells. No Jinja in `<script>`; data/doc/export base URLs via `data-*` |
| `static/js/system_excellence_dashboard.js` | **(NEW, Phase 7 — 2026-07-22)** Client renderer (~440 lines): fetches `/system-excellence/data`, draws the ten sections with Chart.js (prediction/version growth, prediction/training history, crop & severity distribution, storage doughnut) plus HTML/CSS health status cards (green/amber/red), checklists, health hero, doc links and a maintenance list; a refresh button re-runs diagnostics. Canvases appended to the DOM before `new Chart()`. Pure presentation |

## 3. Modified files

| File | Change |
|---|---|
| `app/__init__.py` | New tables + migrations + admin seed in `_init_db()`; secret key from `PESTDSS_SECRET_KEY` (**no literal fallback** since §33 — random per-process key otherwise); session lifetime (30 days for remember-me); 16 MB upload cap; blueprint registration; `current_user` context processor; 403 error handler (HTML page, JSON for `/api/*`) |
| `app/routes.py` | `@main.before_request` login guard (pages redirect to login, `/api/*` return JSON 401); `_save_prediction()` gains `predicted_by`, filled from the session |
| `templates/base.html` | Navbar is role-aware: nav links only when signed in; **Administration** dropdown (Dataset Management, **Data Understanding (EDA)**, **Data Preparation**, User Management, ML Management, **Model Understanding**, **Prediction Intelligence**, **Research Validation & Reporting**, **System Excellence & Readiness** — Phase 7, Backup & Restore, Audit Log) only for admins; account dropdown with full name, role badge, Logout |
| `templates/admin_ml.html` | **(Phase 4)** Header gained a single read-only **Model Understanding** link button (non-execution area); the training runner, live console, results panel and version table are unchanged |
| `templates/history.html` | New **Predicted By** column (desktop table + mobile cards; CSV/Excel export picks it up automatically; pre-auth rows show “—”) |
| `static/js/main.js` | EN + FIL translation keys for all new UI text, including the 8 ML execution-console keys (`ml-steps-title`, `ml-console-title`, `ml-autoscroll`, `ml-collapse-log`, `ml-results-title`, `ml-verified`, `ml-view-last`, `ml-waiting`) |
| `static/css/style.css` | `.ml-log` style plus the ML execution block (lines 471–557): dark terminal console with blinking cursor, step-timeline states, pulsing status badge, summary chips, metric tiles, EDA gallery cards, confusion-matrix table, feature-importance bars, new-version row flash — all with a reduced-motion opt-out. **(2026-07-21)** Appended a Data Understanding (EDA) block: dataset switcher, sticky jump-nav, section shells, stat tiles, chart-box sizing, CSS-grid correlation heatmap, boxplot spread bars, insight/limitation/warning callouts — presentation only, no Jinja |
| `src/data_preprocessing.py`, `src/feature_engineering.py` | **Additive progress `print()` lines only, zero logic changes** — real stage markers (rows read, rows dropped, each feature transform) so the live console and step timeline reflect actual script progress instead of a faked progress bar |
| `wsgi.py` | Debug mode now controlled by `FLASK_DEBUG` env var (Werkzeug debugger on `0.0.0.0` is a remote-code-execution risk) |

**Not changed:** `requirements.txt` (password hashing uses Werkzeug, already shipped with Flask; the new EDA module renders with the already-loaded Chart.js and pandas/numpy — **zero new dependencies**), all model files, all dataset filenames, every existing route URL, and all `src/` ML **logic** — `eda.py`, `train_model.py`, `train_crop_rf.py`, `evaluate_model.py` are untouched, and the two files above gained log lines only. The **2026-07-21 Data Understanding (EDA) module is purely additive** (three new files + one nav item + an appended CSS block): it does not modify authentication, RBAC, audit logging, dataset import/export/validation/prepare, the ML or prediction pipelines, the fingerprint system, the database schema, or the pre-existing static EDA (`eda.py` → `eda_output/*.png` + `EDA_REPORT.md`, still reachable from ML Management). The **Phase 3 Data Preparation module is likewise purely additive** (three new files + one nav item + appended CSS + two i18n keys + a `PROJECT_ROADMAP.md`): it changes no preparation, validation, ML, prediction, fingerprint, DB-schema, auth or RBAC behaviour, adds **zero dependencies**, and is strictly read-only (its Prepare/Retrain buttons deep-link to the existing protected workflows). Verified read-only: no file under `data/` or `models/` changes when the page is viewed. The **Phase 4 Model Understanding module is also purely additive** (three new files + one nav item + a header link on ML Management + appended CSS + one i18n key): it changes **no training script, model algorithm, model file, evaluation logic, dataset, DB schema, fingerprint logic, prediction pipeline or existing route**, adds **zero dependencies**, and only reads the metric reports the pipeline already produced (deriving per-class/CM breakdowns + training duration from that stored data). Verified read-only: no file under `models/`, `data/` or `comparison_output/` changes when the page is viewed or a report is exported. The **Phase 5 Prediction Intelligence module is likewise purely additive** (three new files + one nav item + appended CSS + one i18n key): it explains STORED predictions, **never** loading a `.pkl`, calling `model.predict`, re-running a prediction, or modifying any prediction/dataset/model/DB/route; it adds **zero dependencies** and reuses the project's own pure explanation/advice generators, stored model metrics and the prepared training tables. Verified read-only: no file under `models/`/`data/` changes and the `predictions` table row count stays constant (97) when predictions are viewed or exported. The **Phase 6 Research Validation & Reporting module is also purely additive** (three new files + one nav item + appended CSS + one i18n key): it is an **aggregator** that composes the read-only outputs of the Phase 2–5 engines into a research report, introducing **no new model/statistical computation** and never training, re-running a model/prediction, or modifying any dataset/model/DB/route; **zero dependencies**. Verified read-only: no file under `models/`/`data/` changes and both the `predictions` (97) and `model_versions` (8) row counts stay constant when the report is viewed or exported. The **Phase 7 System Excellence & Deployment Readiness module is likewise purely additive** (three new files + one nav item + appended CSS + one i18n key): it is a diagnostics dashboard that performs **file/DB/config checks + reuse of the Phase 2–6 engines only** — it **never loads or executes a `.pkl`, runs a prediction, or trains** (grep-verified: no `joblib.load`/`.predict`/`.fit`/`run_*`/`start_task` in the engine), and writes nothing to models/data/DB; **zero dependencies**. Verified read-only: no file under `models/`/`data/` changes and the `predictions` (97) / `model_versions` (8) / `audit_log` counts stay constant when the dashboard is viewed (the export/doc routes only read; export adds one deliberate audit row).

## 4. Database changes (all in `predictions.db`, via the existing `_init_db()` migration pattern)

- **`users`** — `id, fullname, username (UNIQUE, case-insensitive), password_hash, role ('admin'|'user'), status ('active'|'inactive'), created_at`
- **`audit_log`** — `id, created_at, username, action, target, status ('Success'|'Failed'), details`
- **`model_versions`** — `id, created_at, track ('rice'|'crops'), version_label, archive_dir, metrics_json, trained_by, active, dataset_fingerprint` — the **`dataset_fingerprint`** column (added by an ALTER migration, same idiom as `predicted_by`) stores a JSON map `{dataset_key: sha256}` of the dataset(s) that version was trained from
- **`predictions`** — new `predicted_by TEXT` column (ALTER migration; the 97 pre-existing rows stay NULL and render as “—”)

Passwords are stored only as Werkzeug `generate_password_hash()` output (scrypt) and verified with `check_password_hash()` — never plaintext. Sessions store `user_id`, `username`, `role`.

**Why one database (not a separate auth DB):** the app is deliberately a single-file SQLite system with one schema owner (`_init_db()`); a second file would need a second path constant, connection helper and init hook for zero benefit, and `predicted_by` naturally lives beside `predictions`.

## 5. New routes

**Auth (both roles):** `GET/POST /login`, `GET /logout`

**Admin-only (guarded once by a blueprint-level `before_request`):**
- Users: `GET /admin/users`; `POST /admin/users/add`, `/<id>/edit`, `/<id>/reset-password`, `/<id>/toggle-status`, `/<id>/delete`
- Datasets: `GET /admin/datasets`, `GET /admin/datasets/<key>` (view/search/paginate), `GET .../export`, **`GET .../rejected/<filename>`** (download the last rejected-rows report), **`GET .../status`** (JSON dataset status for no-reload refresh); `POST .../import` (now the validate/clean/prepare pipeline), `.../rows/add`, `.../rows/<rid>/edit`, `.../rows/<rid>/delete`
- Backups: `GET /admin/backups`, `GET /admin/backups/download/<file>`; `POST /admin/backups/create`, `/admin/backups/restore`
- ML: `GET /admin/ml`, `GET /admin/ml/status` (JSON polling, 1 s while a job runs); `POST /admin/ml/run/<task>`; execution-system read-only routes `GET /admin/ml/results/<task>` (real artifacts + metrics for the results panel), `GET /admin/ml/eda/<filename>` (serves generated PNGs from `eda_output/`, suffix + containment checked), `GET /admin/ml/eda-report` (view or `?download=1`)
- Audit: `GET /admin/audit`
- **Data Understanding (EDA) — added 2026-07-21:** `GET /admin/eda` (the interactive page shell), `GET /admin/eda/<key>/data` (read-only JSON of the fourteen sections for one dataset; 404 on an unknown key; no audit write — consistent with `/admin/datasets/<key>/profile` / `.../status`). Both inherit the `admin.before_request` admin-only guard; **no new roles or RBAC surface.**
- **Data Preparation — added Phase 3 (2026-07-21):** `GET /admin/data-preparation` (page shell), `GET /admin/data-preparation/<key>/data` (read-only JSON of the sixteen preparation sections; 404 on unknown key; no audit write). Both inherit the `admin.before_request` admin-only guard; **no new roles or RBAC surface.** The page's Prepare/Retrain actions are plain links to the existing `/admin/datasets` and `/admin/ml` routes — no new mutating route.
- **Model Understanding — added Phase 4 (2026-07-22):** `GET /admin/model-understanding` (page shell); `GET /admin/model-understanding/<track>/data` (read-only JSON of the sixteen sections for a model track rice/mango/eggplant; 404 on unknown track; no audit write); `GET /admin/model-understanding/figure/<name>` (serves a `comparison_output/*.png`, secure_filename + `.png` + path-containment checked, 404 on traversal); `GET /admin/model-understanding/<track>/export/<kind>` (kind ∈ summary/evaluation/training/metrics_csv → Markdown/CSV download generated from existing metrics; logs a `Model Report Export` audit row; no model regenerated). All inherit the `admin.before_request` admin-only guard; **no new roles or RBAC surface.**
- **Prediction Intelligence — added Phase 5 (2026-07-22):** `GET /admin/prediction-intelligence` (page shell); `GET /admin/prediction-intelligence/list` (read-only JSON of recent predictions for the selector, optional `?q=` search); `GET /admin/prediction-intelligence/<int:pid>/data` (read-only JSON of the ten sections for one stored prediction; 404 on unknown id; no audit write); `GET /admin/prediction-intelligence/<int:pid>/export/<kind>` (kind ∈ report/csv → Markdown/CSV generated from the payload; logs a `Prediction Report Export` audit row; no model re-run). All inherit the `admin.before_request` admin-only guard; **no new roles or RBAC surface.**
- **Research Validation & Reporting — added Phase 6 (2026-07-22):** `GET /admin/research-validation` (page shell); `GET /admin/research-validation/data` (read-only JSON of the ten research sections composed from the Phase 2–5 engines; no audit write); `GET /admin/research-validation/export/<kind>` (kind ∈ research_summary/dataset_summary/model_summary/validation_summary/prediction_summary/experiment_history/thesis_defense → Markdown/CSV generated from the payload; 404 on bad kind; logs a `Research Report Export` audit row; no model re-run). All inherit the `admin.before_request` admin-only guard; **no new roles or RBAC surface.**
- **System Excellence & Deployment Readiness — added Phase 7 / RC1 (2026-07-22):** `GET /admin/system-excellence` (page shell); `GET /admin/system-excellence/data` (read-only JSON of the ten system-health sections, computed live; no audit write); `GET /admin/system-excellence/doc/<name>` (view/`?download=1` one **whitelisted** root `.md`; `secure_filename` + path-containment; 404 for non-whitelisted/traversal); `GET /admin/system-excellence/export/<kind>` (kind ∈ release_report/health_csv → Markdown/CSV; 404 on bad kind; logs a `System Report Export` audit row; no model executed). All inherit the `admin.before_request` admin-only guard; **no new roles or RBAC surface.**

## 6. Decorators / guards

- `@login_required` and `@admin_required` in `app/auth.py` (available for any future route).
- `@main.before_request` — every existing DSS page/API requires login (future `main` routes are covered automatically).
- `@admin.before_request` — every `/admin/*` route requires an active administrator: anonymous → redirect to login with `next`; signed-in non-admin → **403**.

## 7. Dataset Management design (validate → clean → prepare → explicit retrain)

Managed datasets (records edited **only** through the web UI; files never renamed):

| Card | File | Feeds |
|---|---|---|
| Rice Training Dataset | `data/processed/features.csv` | Rice Decision-Tree models + analytics. **This is the *output* of feature engineering** — "Prepare" re-derives the engineered columns from the base columns. |
| Mango Training Dataset | `data/processed/mango_training.csv` | Mango Random-Forest models + analytics |
| Eggplant Training Dataset | `data/processed/eggplant_training.csv` | Eggplant Random-Forest models + analytics |
| Weather Dataset | `data/raw/Weather Data.csv` | **Analytics / Crop Intelligence humidity context ONLY — NOT the ML models** (see below) |

### 7.1 The Import Dataset pipeline (`datasets.prepare_import` → `dataset_validation`)

> UI label since §26: **Import Dataset** (it was "Replace & Prepare Dataset"). The
> function name, route and behaviour are unchanged.

Clicking **Import Dataset** on an upload runs a staged pipeline; the live file is never touched until every stage passes:

```
Upload CSV
  ↓  parse (utf-8-sig, dtype=str, keep_default_na=False — lossless)
  ↓  SCHEMA validation — exact column names + order; missing/extra/duplicate/
     reordered columns → HARD ABORT, live file byte-identical, status "Validation Failed"
  ↓  VALUE validation + CLEANING in a STAGING DataFrame (never the live file):
        · trim whitespace, canonicalise categorical labels, month name→int, coerce numerics
        · reject un-fixable rows (Month 1–12, humidity 0–100, rainfall ≥ 0,
          tempmax ≥ tempmin, Area_Affected ≥ 0, severity ∈ {0,1,2},
          Pest/Disease ∈ crop taxonomy, Growth_Stage ∈ crop stage map, required non-empty)
        · drop exact duplicate rows
  ↓  REJECTED-ROWS REPORT written to backups/datasets/<key>/rejected_<ts>.csv
        (columns: _row_number, _reason, _suggestion + the original row)
  ↓  require ≥ 1 valid row (else abort, live file untouched)
  ↓  PREPARE — re-derive engineered columns (reuse existing pipeline logic)
  ↓  BACKUP the current live file  →  backups/datasets/<key>/
  ↓  ATOMIC WRITE the prepared DataFrame (temp file + same-volume os.replace, retry)
  ↓  VERIFY the written file (exists, parses, exact columns, ≥ 1 row) — restore on failure
  ↓  INVALIDATE analytics + prediction caches (no Flask restart needed)
  ↓  record dataset STATUS + FINGERPRINT + audit
```

A summary is returned and shown on the card: **uploaded / valid / cleaned / duplicates removed / rejected / final count**, plus the backup name and a **Download rejected rows** button.

**Value validation & cleaning live in `app/dataset_validation.py`**, which reuses — never re-implements — the project's own logic: the shared classifiers and `run_feature_engineering()` from `src/feature_engineering.py`, the crop growth-stage maps `MANGO_STAGES`/`EGGPLANT_STAGES` from `src/build_crop_datasets.py`, and the canonical `CROP_OUTBREAKS` pest/disease vocabulary from `src/pest_taxonomy.py`.

### 7.2 Rice = `features.csv`; "Prepare" re-runs feature engineering

Because the Rice managed file is the **output** of feature engineering (it already contains `temp_range`, `humidity_risk`, `season`, `growth_stage_enc`, `pest_label`), preparing Rice delegates to `feature_engineering.run_feature_engineering(clean_base_df)`, which **re-derives all engineered columns from the (edited) base columns** and regenerates the encoder artifacts (`severity_thresholds.pkl`, `pest_label_map.pkl`, `pest_categories.pkl`). Those artifacts are backed up first so a failed prepare rolls back. Mango/Eggplant re-derive `temp_range`/`humidity_risk`/`season`/`growth_stage_enc` with the same shared classifiers + crop stage maps. **Retraining is never triggered automatically** — preparing only marks the model *Ready to Retrain*.

### 7.3 Weather is deliberately analytics-only

`data/raw/Weather Data.csv` (the card's file, Visual Crossing export in °F) is read **only** by `src/analytics.py` for humidity context on the Analytics and Crop Intelligence pages. It is intentionally **separate** from `data/raw/weather_data.csv`, the file the Rice preprocessing pipeline consumes; the crop training CSVs already carry their own per-record weather. Therefore a Weather edit refreshes analytics immediately and shows status **"Ready for Analytics"**, and marks **no** model "Needs Retraining". This separation is preserved by design.

### 7.4 Record-level editing (add / edit / delete)

Single-record add/edit now runs the same value validation (`_validate_and_rederive_row`): invalid values are rejected with a clear reason instead of being silently saved, and the engineered columns for that row are re-derived (via `dataset_validation.prepare_row`, without rewriting the model artifacts). The redesigned modal groups fields into **Basic Information / Weather Information / Dataset Metadata / Generated Features** with dropdowns (Month, Growth Stage, Severity), a searchable Pest datalist, a Yes/No "Real Historical Data" toggle, read-only generated features, help text, and inline validation — presentation only; the form still submits `col_<i>` values and every backend guarantee is unchanged.

### 7.5 Shared safety guarantees (all paths)

- **Timestamped backup before every mutation** → `backups/datasets/<key>/` (collision-safe filenames).
- **Lossless round-trip:** CSVs read as strings (`dtype=str, keep_default_na=False`) so `27.5` never becomes `27.500000` and blanks stay blank.
- **Atomic writes** (temp file + same-volume `os.replace`, with retry) under a process-wide lock; the re-serialised validated DataFrame is written, never raw upload bytes.
- **Cache invalidation:** analytics/crop caches and the Mango/Eggplant model cache are cleared after every change, so Analytics/Crop Intelligence reflect edits **without restarting Flask**.
- Training-dataset edits do not affect deployed models until an administrator explicitly retrains — enforced by the fingerprint model below and stated on the page.

## 7A. Fingerprint-based model tracking (why not a manual flag)

The system answers "does the deployed model still match the dataset on disk?" **truthfully**, without a manually-set "dirty" flag that could drift out of sync:

```
Dataset file (features.csv / mango_training.csv / eggplant_training.csv)
        ↓  hashlib.sha256 of the file bytes  →  datasets.fingerprint(key)
Training run (Train Rice / Train Mango & Eggplant)
        ↓  mlops._archive_version() stores {dataset_key: sha256}
           in model_versions.dataset_fingerprint for the new active version
Status computation (on every page load / poll)
        ↓  compare datasets.fingerprint(key) against the active model's stored value
Model status  →  Active  |  Needs Retraining
Dataset status →  Current |  Ready to Retrain  |  Ready for Analytics  |  Validation Failed
```

- **Match** → dataset **Current**, model **Active**.
- **Mismatch** (file changed since training) → dataset **Ready to Retrain**, model **Needs Retraining**.
- **No fingerprint recorded** (a model trained before this feature, or a fresh install) → treated as **Current/Active** so the system never cries wolf; the first edit sets the persisted state to *Ready to Retrain* regardless.

**Why a fingerprint, not a flag:** a boolean "needs retraining" flag has to be set on every edit path and cleared on every training path, and any missed path leaves it lying. A content hash is *derived* from the actual bytes on disk, so it is correct by construction — it cannot say "Current" while the file has secretly changed, and it self-heals after a retrain because the stored hash then equals the file hash again. It also correctly reports "Current" even if a file is edited and then reverted to identical bytes.

**Dataset status vocabulary** (`datasets.dataset_status`): `Current`, `Modified`, `Validating`, `Validation Failed`, `Ready to Retrain`, `Ready for Analytics`.
**Model status vocabulary** (`mlops.model_status`): `Active`, `Needs Retraining`, `Training`, `Training Failed`. The ML Management page renders a **Training Readiness** panel per track from `mlops.training_readiness()` — dataset badges + model badge + a highlighted **Retrain now** button when a dataset is *Ready to Retrain*.

## 8. Backup, Restore, ML Management, Versioning, Audit

- **Backup:** consistent snapshot via SQLite's backup API → `backups/database/`, listed with date/size, downloadable (path-traversal-checked).
- **Restore:** typed `RESTORE` confirmation → automatic safety backup of the current DB → upload validated (SQLite magic header, `PRAGMA integrity_check`, required `predictions` table) → atomic same-volume replace → `_init_db()` re-run so pre-auth backups regain the auth tables and a default admin. Success/failure audited.
- **ML Management — live-execution system:** six operations (EDA, Preprocessing, Feature Engineering, Train Rice, Train Mango & Eggplant, Evaluate) run the repository's **existing** scripts in a background subprocess, one task at a time. Clicking **Run** now walks through a complete, observable lifecycle instead of a bare "Success":
  1. **Run** — the clicked button becomes a spinner + "Running…", all other Run buttons are disabled, and the Run Console opens (status badge, started-by/at, live execution timer).
  2. **Pre-run backups** — before launch, every file the task can overwrite is copied to `backups/ml_runs/<task>_<timestamp>/`; training tasks additionally get the model rollback snapshot, and Feature Engineering still backs up the Rice dataset first.
  3. **Live console** — the subprocess writes stdout+stderr to `logs/ml/<task>_<ts>.log`; the browser polls every second and appends only new lines, each stamped with its real arrival time, with auto-scroll and a collapsible panel.
  4. **Step timeline + progress** — each task has a step list whose steps complete **only** when the script's own marker lines appear in the log (e.g. `[Train] pest_model saved`, `[plot] 01_yearly_trend.png` — EDA even adds one completed step per chart as it is generated); the progress bar is the real done/total step ratio.
  5. **Output verification** — after exit code 0 the badge switches to "Verifying outputs…" and the server checks that every expected output (PNGs, CSVs, metrics JSONs, model `.pkl` files) exists, **was rewritten by this very run** (mtime ≥ run start), parses, and contains real content. Only then is Success reported, together with verified facts ("Charts generated: 12", "Rows: 467", …). Exit code 0 alone is never enough.
  6. **Restore on failure** — a non-zero exit **or** a failed verification restores the previous state automatically (models from the rollback snapshot; other outputs from the pre-run backup) and the UI shows a red failure panel with the exit code, the exact verification problem, the restore note, and the expanded log.
  7. **Result panels** — a verified run renders its real outputs: EDA shows a gallery of **every** PNG auto-detected in `eda_output/` plus Download/Open report buttons; Preprocessing shows Raw → Processed → Removed record counts read from the actual files; Feature Engineering shows the engineered-feature list, rows/columns and encoder artifacts; training/evaluation show per-model metric tiles, CV ± std, class-labeled confusion matrices, feature-importance bars and a metrics-JSON download. Summary chips show Execution Time, verified facts, the new version label and the pre-run backup folder.
  8. **In-place refresh** — the Current Model Performance table, last-trained stamps and Model Version History re-render from the results payload without a page reload.
  Honest disclosures remain built into the UI: Feature Engineering overwrites manual Rice record edits (a dataset backup is taken first), `train_crop_rf.py` trains Mango and Eggplant together so they are presented as one operation, and no metric is displayed that the pipeline does not actually compute (hence no ROC anywhere). Full connectivity with exact files, functions and line numbers: `AUTH_RBAC_DEVELOPER_AUDIT.md` Section 8.
- **Dataset ↔ ML Management relationship (prepare then retrain):** Dataset Management prepares data; ML Management retrains models — the two are deliberately decoupled. Preparing (or editing) a training dataset changes its fingerprint, which flips the dataset to **Ready to Retrain** and the model to **Needs Retraining**; the ML page's **Training Readiness** panel shows this per track and highlights the **Retrain now** button. Retraining is only ever triggered by the administrator clicking **Train Rice** or **Train Mango & Eggplant** — never automatically on save.
- **Model versioning:** before training, current models are snapshotted for rollback (a failed run restores them automatically); after a successful **and verified** run the new models + metrics are archived to `models/versions/<track>_v<timestamp>/`, recorded in `model_versions` with trainer, metrics, **and the SHA-256 fingerprint(s) of the dataset(s) the run consumed** (`dataset_fingerprint`), and marked **Active**. Storing the fingerprint at archive time is what lets the system later report *Active* vs *Needs Retraining* truthfully. The version table then refreshes in place with a staged reveal, and the Training-Readiness badges flip back to **Active / Current** without a page reload.
- **Audit log:** every login (incl. failures), logout, user-management action, dataset record add/edit/delete, CSV **prepare/import** (now logging the full summary: imported / cleaned / duplicates removed / rejected + backup + resulting status), **rejected-rows download**, CSV export, DB backup/download/restore, and ML task start/finish is recorded with timestamp, username, action, target, status, details — viewable with filters at `/admin/audit`.

## 9. Security improvements

1. Server-side RBAC on every route (blueprint guards + decorators), not UI hiding.
2. Werkzeug scrypt password hashing; no plaintext anywhere.
3. Session-fixation guard (`session.clear()` before setting identity on login).
4. Open-redirect protection on the login `next` parameter (same-site relative paths only).
5. Immediate deactivation: account status is re-checked on **every request**, so deactivating a user kills their live session, not just future logins.
6. Self-protection + last-admin protection: admins cannot delete/deactivate themselves or remove/demote the last active administrator.
7. API endpoints return JSON `401`/`403` instead of HTML redirects.
8. Path-traversal check on backup downloads **and rejected-rows downloads** (`secure_filename` + absolute-path containment); uploaded restore files fully validated before touching the live DB.
9. Upload size capped at 16 MB; `SECRET_KEY` and admin password overridable via environment variables; `FLASK_DEBUG` env switch documented (debugger = RCE if exposed).
10. Case-insensitive unique usernames; minimum password length enforced server-side.
11. **Staged dataset validation:** uploaded/edited data is validated and cleaned in a staging DataFrame and verified after write; a schema mismatch aborts with the live file byte-identical, and at least one valid row is required before any replacement — so a bad file can never corrupt a training dataset. Value rules (ranges, categories, cross-field, duplicates) reject bad rows rather than silently accepting them.

## 10. Verification results

Automated end-to-end suite (Flask test client) + live-server smoke test — **103 checks passed** after fixes:

- ✅ Every DSS page + `/admin/*` page redirects anonymous visitors to `/login?next=…`; `POST /api/predict` returns JSON 401; static assets stay open so the login page renders styled.
- ✅ Login (correct/wrong password, inactive account), logout, remember-me, `next` honored, `?next=https://evil.com` blocked.
- ✅ Admin reaches all 7 DSS pages and all 6 admin pages (200); staff reaches all 7 DSS pages (200) and gets **403** on all 6 admin pages and on every dataset/backup/ML mutation attempt; staff navbar contains no admin links.
- ✅ User management: create, duplicate rejected (case-insensitive), edit, reset password (old rejected/new works), deactivate → open session dies on next request → login blocked → reactivate; self-delete/self-deactivate blocked.
- ✅ Predicted By: new predictions store the session username, shown in History (desktop + mobile + export); old rows show “—”.
- ✅ Datasets: add/edit/delete record round-trip leaves the file byte-equivalent to the original; header never changes; a timestamped backup exists for every mutation; invalid import rejected with named columns and file untouched; export → re-import preserves data exactly; `weather_data.csv` (non-runtime twin) untouched; Rice & Mango predictions still work after dataset operations.
- ✅ Backup/restore: backup created/listed/downloaded (`SQLite format 3` verified); traversal attempt → 404; non-SQLite restore rejected; valid restore succeeds with safety backup, intact tables, `PRAGMA integrity_check = ok`, session surviving, operation audited.
- ✅ ML: `train_rice` ran end-to-end from the UI route (concurrent task correctly refused), models updated on disk, version archived to `models/versions/…` and marked Active with metrics + trainer, finish audited, and a Rice prediction succeeded immediately afterwards **without restarting Flask**.
- ✅ Audit log records Login/Logout/User/Dataset/CSV/Backup/ML actions with Success/Failed status.
- ✅ Regression: `/`, `/dashboard`, `/predict`, `/analytics`, `/crop-intelligence`, `/history`, `/about`, `/api/predict`, `/api/analytics/crop-modules` all work for both roles; language toggle unaffected; live `python wsgi.py` smoke test passed.

Issues found and fixed during verification: same-second backup filename collisions (now collision-safe), `os.replace` failing while an export download held the file (retry added), cross-drive temp file on restore (now staged on the same volume), and a version-metrics nesting mismatch in the ML page (normalized).

### Execution-system verification (2026-07-17 update)

All six pipeline operations were executed end-to-end through the redesigned page against the live Flask server, plus **35 real-browser (Playwright/Chromium) checks** and API-level checks:

- ✅ **All 6 tasks ran to verified success from the UI/API:** EDA (12 charts + report verified, 7.6 s), Preprocessing (467 rows × 16 cols verified), Feature Engineering (467 × 21 verified), Evaluate (metrics JSON verified), Train Rice (`rice_v20260717_130103` archived) and Train Mango & Eggplant (`crops_v20260717_125940` archived, 69.7 s). Retrained metrics were **identical** to the documented canonical results (fixed random seeds — Rice pest accuracy still exactly 41.7 %), confirming the runs used the real, unchanged training code.
- ✅ **21/21 browser checks on the EDA run:** console appears on click, clicked button shows "Running…", other Run buttons disabled, status badge, real log streamed with timestamps, step timeline populated, dynamic per-chart steps added, timer ticking, progress at 100 %, "Outputs verified" badge, Execution Time and Charts-generated chips, gallery showing all 12 PNGs with images actually loading, Download/Open report buttons, buttons re-enabled, zero JS page errors.
- ✅ **14/14 browser checks on the Train Rice run:** both model sections rendered, accuracy 41.7 % tile, CV ± std, two class-labeled confusion matrices, ≥10 feature-importance bars, Training-Dataset-Records chip, New Version chip, metrics-download button, version table refreshed **without reload** with the new version Active, performance table refreshed, zero JS errors.
- ✅ **Forced-failure path:** with `data/raw/pest_data.csv` temporarily renamed, Preprocessing failed with `exit code 1 … previous outputs restored from backup` and `merged_data.csv` was verified **byte-identical** after the restore; re-running after restoring the file succeeded normally.
- ✅ **Verification gate proved itself during rollout:** the initial freshness manifest wrongly required `pest_categories.pkl` to be rewritten by Train Rice (it is written by Feature Engineering) — the gate failed the run, the rollback restored the previous models cleanly, and the manifest split (`TASK_OUTPUTS` for backup vs `TASK_VERIFY` for freshness) was introduced as the fix.
- ✅ **New routes hardened:** `/admin/ml/eda/<png>` serves `image/png` when authenticated, returns 404 on a path-traversal attempt, and all three new routes redirect anonymous visitors to login; pre-run backups confirmed present under `backups/ml_runs/` for every task.

### Dataset validation / prepare / fingerprint verification (2026-07-21 update)

The validate/clean/prepare engine, fingerprint model, and sectioned record editor were exercised end-to-end against the live Flask app (test client) with production data restored **byte-identical** afterward:

- ✅ **Weather (analytics-only):** an upload with a bad row was cleaned (1 rejected, rejected-rows report generated and downloadable), status became **Ready for Analytics**, and the Rice/Crops models stayed **Active** — a weather edit correctly marks no model stale; the file was then restored byte-identical.
- ✅ **Schema abort byte-identical:** a column-broken upload was hard-rejected and the target CSV's SHA-256 was unchanged; status **Validation Failed**.
- ✅ **Rice prepare (keep-valid, reject-bad, dedup):** an upload of 470 rows (2 invalid + duplicates) produced the correct summary (2 rejected, duplicates removed), re-derived all engineered columns via the real `feature_engineering.py`, and flipped the dataset to **Ready to Retrain** / model to **Needs Retraining**.
- ✅ **Fingerprint lifecycle:** with no stored fingerprint → *Current/Active*; storing the current fingerprint (simulating a successful train) → *Current/Active*; a subsequent record edit changed the file hash → *Ready to Retrain / Needs Retraining*. Self-heals after retraining.
- ✅ **Real record save round-trip:** posting the redesigned form's `col_<i>` fields added a row and the backend re-derived the generated columns correctly (`temp_range`, `humidity_risk`, `season`, `growth_stage_enc`, `pest_label`), flipping status to *Ready to Retrain*.
- ✅ **Sectioned modal (JS executed in jsdom against real data):** every `col_<i>` maps to the correct column for Rice, Mango, and Weather (zero mapping problems); Edit mode round-trips all 21 values to the right indices; Month/Growth Stage/Severity render as dropdowns, Pest as a searchable datalist, Is Real as a toggle, generated features read-only; inline validation flags humidity 150, `tempmax < tempmin`, and negative area, disabling Save until fixed; Weather shows no Generated section and all 33 columns map.
- ✅ **RBAC on the new surface:** Agriculture Staff (role `user`) receives **403** on `/admin/datasets`, `/admin/ml`, and `/admin/datasets/<key>/import`; the rejected-rows download route enforces `secure_filename` + containment (path-traversal → 404).
- ✅ **Regression:** `/`, `/predict`, `/dashboard`, `/analytics`, `/crop-intelligence`, `/history`, `/about`, and the admin pages all return 200 after the changes; language toggle unaffected.

## 11. Known limitations (documented, acceptable for this deployment)

- File locking assumes a single Flask process (the standard `python wsgi.py` setup); a multi-worker WSGI deployment would need cross-process locking.
- Forgot-password is a placeholder by design — password resets are performed by the administrator (appropriate for an office-internal system).
- Deleting a user keeps their username in past predictions/audit rows (historical record, stated in the delete dialog).

## 12. Data Understanding (EDA) module — CRISP-DM Data Understanding (2026-07-21)

**CRISP-DM phase.** Phase 2, *Data Understanding*. The module helps the researcher/administrator understand each dataset **before** feature engineering and model training.

**Research purpose.** Supports the thesis *"Predictive Modeling for Pest and Crop Disease Outbreaks Using Data Science: A Localized Study in Balanga City, Bataan."* It turns the previously static, Rice-only EDA (pre-rendered PNGs from `eda.py`) into an interactive, dynamically-computed exploration of **all four** managed datasets (Rice, Mango, Eggplant, Weather), so data-quality issues, class imbalance, seasonality and possible leakage are visible and defensible at the defence.

**New page / route / modules / frontend.**
- Page: `GET /admin/eda` (admin-only) — dataset switcher + sticky jump-nav + fourteen collapsible sections.
- JSON API: `GET /admin/eda/<key>/data` — the computed sections for one dataset (404 on unknown key).
- Backend engine: `app/eda_analysis.py` (analysis separated from rendering).
- Frontend: `templates/admin_eda.html` + `static/js/eda_dashboard.js` + an appended `static/css/style.css` block. Nav: one item in the Administration dropdown.

**The fourteen sections (all computed, nothing hardcoded).** (1) Overview — rows, columns, dtypes, in-memory + on-disk size, missing cells, duplicates, date coverage, #classes, #features, real/synthetic split. (2) Descriptive statistics — count, mean, median, mode, min, max, std, variance, Q1/Q3, IQR per numeric column. (3) Missing-value analysis — per-column count/%, problem flag, bar chart. (4) Duplicate analysis — count, %, inspectable sample (**analysis only, never deleted**). (5) Distributions — histograms (temp/humidity/rainfall/area) + category bars (pest, growth stage, month, severity, crop). (6) Correlation — Pearson matrix (non-constant numeric columns) as a CSS-grid heatmap + strongest ± pairs. (7) Outliers — IQR fences, per-feature outlier counts, boxplot spread. (8) Class distribution — severity/pest/stage/crop counts + imbalance ratio, majority/minority. (9) Seasonal — wet vs dry, monthly & yearly trends, season×severity, season×pest. (10) Crop-specific — most common pest, severity split, weather summary, monthly trend, growth-stage analysis. (11) Feature relationships — mean feature value by severity + Pearson r. (12) Leakage screening — flags |corr(feature, target)| ≥ 0.85 + the structural Area_Affected↔severity note (warnings only). (13) Insights — sentences generated from the computed statistics. (14) Limitations — computed (small-n, imbalance, missing values, synthetic share) plus documented structural facts (no barangay column, no soil variables; weather is analytics-only).

**Statistical methods.** Pandas descriptive statistics and quantiles; Pearson correlation (`DataFrame.corr`, observed association only — **no causal claims anywhere**); IQR rule (1.5×IQR fences) for outliers; majority/minority imbalance ratio; frequency/crosstab tabulations for seasonality and class balance.

**Architecture decisions.** Mirrors the proven Dataset Intelligence pattern (`dataset_profile.get_profile` → `/admin/datasets/<key>/profile` → JS): a pure engine, a thin JSON route, a template shell, a JS renderer. Cached by the combined dataset fingerprints (any import/edit invalidates automatically). Weather (no pest/severity/growth-stage/crop columns) returns `available:false` on the target-dependent sections and the client hides them (and their jump-nav links).

**Security implications.** No new RBAC surface — both routes sit inside the existing `admin.before_request` guard (anonymous → login redirect; non-admin → 403). Read-only: the engine never writes a file, calls `prepare()`, touches a model or the DB. Unknown dataset key → 404. No new external dependency or CDN.

**Testing performed.** Engine: `get_eda()` succeeds and is JSON-serialisable (no NaN) for all four datasets; computed values cross-checked against independent pandas (duplicate count 1, humidity mean 79.81 / std 10.40 / IQR 10.35, rainfall~severity r 0.649, Area_Affected IQR outliers 0 — all exact). Routes (Flask test client): admin `/admin/eda` → 200; `/admin/eda/<key>/data` → 200 for rice/mango/eggplant/weather; unknown key → 404; anonymous → login redirect; staff → 403 on both. Browser (Chrome): every section renders across datasets; histograms, category bars, doughnut, line, stacked season bars, boxplot spreads and the correlation heatmap all draw; the Weather switch correctly drops the four target-only sections from the page and jump-nav; **zero console errors**.

**Regression verification.** All DSS pages (`/`, `/predict`, `/crop-intelligence`, `/dashboard`, `/analytics`, `/history`, `/about`) and all admin pages (Datasets, Users, ML, Backups, Audit, dataset profile/view) still return 200; the Dashboard was also visually confirmed. No file under `data/` or `models/` changed during testing (verified by mtime) — the module is confirmed read-only. The pre-existing static EDA gallery in ML Management is untouched.

**Limitations.** Correlations/relationships are observed statistics on a hybrid synthetic-over-real-weather dataset — illustrative, not field-validated causation. The Weather dataset is a small recent 15-day sample (the module reports whatever the file currently holds). No PDF/Markdown export of the interactive summary yet.

**Future improvements (Phase 3 suggestions).** A bivariate scatter explorer; per-barangay geographic coverage once official records expand; an "export EDA summary" (PDF/Markdown) button; optional cross-dataset comparison view.

## 13. Data Preparation & Feature Engineering module — CRISP-DM Data Preparation (Phase 3, 2026-07-21)

**CRISP-DM phase.** Phase 3, *Data Preparation*. The module makes the project's **existing** preparation pipeline transparent, reproducible and defensible — it explains how each raw dataset becomes a model-ready training table.

**Research purpose.** Answers the ten thesis-defence questions (raw source, validation rules, cleaning steps, affected rows/values, features selected, features engineered, columns excluded, target variable, training readiness, which prepared version the model used) from computed facts, for the thesis *"Predictive Modeling for Pest and Crop Disease Outbreaks Using Data Science."*

**Scope rule honoured.** The module **exposes, explains, compares and documents** the pipeline; it does **not** redesign preprocessing or feature engineering and does **not** add a second preparation button. Its *Validate & Prepare* and *Retrain* controls are plain links to the existing `/admin/datasets` and `/admin/ml` pages, preserving every confirmation, authorization, fingerprint and audit behaviour. No preparation logic was changed; observations (Rice Prepare regenerates encoder `.pkl`s via `SELF_PERSISTS`; the Rice pest model excludes `climate_coverage` rows) are surfaced as honest notes, not code changes.

**New page / routes / modules / frontend.**
- Page: `GET /admin/data-preparation` (admin-only) — dataset switcher + deep-link buttons + sticky jump-nav + sixteen collapsible sections.
- JSON API: `GET /admin/data-preparation/<key>/data` — the computed sections for one dataset (404 on unknown key; no audit write).
- Backend engine: `app/data_preparation_analysis.py` (analysis separated from rendering).
- Frontend: `templates/admin_data_preparation.html` + `static/js/data_preparation_dashboard.js` + an appended `static/css/style.css` block + two `main.js` i18n keys (`nav-dataprep`, `nav-eda`). Nav: one item in the Administration dropdown, between Data Understanding and User Management.

**The sixteen sections (all computed / read from the real modules).** (1) Preparation Overview — purpose, source file, source category, raw vs prepared row/column counts, fingerprint, dataset & model status, a computed readiness label (never from file existence alone), completeness/validity. (2) CRISP-DM Pipeline — the stages that truly exist (schema validation → type normalization → missing-value handling → dedup → standardization → integration → feature engineering → feature selection → target construction), each with purpose, source module, status, affected columns (from contracts) and affected rows (from the last import state, else "Not tracked"). (3) Raw vs Prepared — from `datasets.read_state` last-import summary (or "Not tracked") + the live prepared profile. (4) Cleaning Actions — the real transforms with column/rule/kind (modify/impute/flag/remove)/before-after/reason/affected count. (5) Missing-Value Strategy — before/after per column, distinguishing genuine-zero / blank / unavailable / N-A / imputed; surfaces the documented humidity climatology fallback and Area_Affected-optional-on-synthetic. (6) Duplicate Handling — exact + key-field duplicates, retention reasoning (legitimate repeated observations kept). (7) Data-Type Conversion — raw→prepared→contract type per column, invalid-conversion count, example. (8) Feature Engineering Registry — every engineered feature with source columns, exact formula/threshold (read from `feature_engineering` constants), purpose, dtype, training flag, limitation, plus an HTML/CSS lineage diagram. (9) Feature Selection & Exclusion — included features / target(s) / excluded-metadata via `dataset_dictionary` roles, with per-column leakage-risk and available-at-prediction-time; Area_Affected explicitly flagged as an excluded post-outcome/target-proxy. (10) Target Construction — target column(s), classes, source kind (recorded vs derived vs rule-based), the causal-severity rule (or dormant quantile fallback, from `severity_thresholds.pkl` `method`), live class distribution. (11) Encoding & Scaling — ordinal/label encoding, and an honest statement that **no scaling is applied because the models are tree-based** (scale-invariant). (12) Prepared Dataset Preview — read-only first-N rows with feature/target/engineered/metadata badges, no absolute paths. (13) Readiness Assessment — discrete Passed/Warning/Failed/N-A checks (schema, target present, ≥ min rows, ≥2 classes, fingerprint current, leakage-safe feature set, all features present, file readable) with a visible passed÷applicable score. (14) Warnings & Limitations — evidence-based (small-n, hybrid synthetic/real, derived target, missing soil, stale prepared). (15) Data Lineage & Reproducibility — raw/prepared identity + fingerprints, prep timestamp/status, prep & FE module names, associated model version, retrain-required flag, plus the informational upstream chain (Rice: `pest_data.csv` + `weather_data.csv` → `merged_data.csv` → `features.csv`; crops: `build_crop_datasets` over NASA daily). (16) Research Summary — a defence-ready per-dataset card generated from the computed facts.

**Statistical / transformation methods exposed.** Value-range & cross-field validation, whitespace/label canonicalisation, month-name→int, numeric coercion, exact-duplicate removal, documented median / climatology imputation (read from `data_preprocessing`); engineered features `temp_range`, `humidity_risk` (classify_humidity 0/1/2 at 70/85%), `season` (wet Jun–Nov), `growth_stage_enc` (ordinal), `pest_label` (alphabetical) — all read from `feature_engineering`; the 10-feature model contract from `train_model.FEATURE_COLS`; the causal severity target and its dormant quantile fallback.

**Architecture & caching.** Mirrors the Dataset Intelligence / EDA pattern (pure engine → thin JSON route → template shell → JS renderer). Cached by the combined dataset fingerprints **and** the active model versions, so an import/edit **or** a retrain invalidates the analysis automatically. JSON is scrubbed to plain Python (no NaN, no numpy, no absolute paths).

**Security implications.** No new RBAC surface — both routes sit inside the `admin.before_request` admin-only guard (anonymous → login redirect; non-admin → 403). Dataset keys validated against the registry (unknown → 404). Strictly read-only; the only mutating actions are the existing protected routes reached via plain links. No stack traces, secrets, env vars or filesystem paths are exposed in the JSON. No new dependency or CDN; CSRF/auth/audit/file-validation untouched.

**Testing performed.** Engine: `get_preparation()` returns and is JSON-serialisable (no NaN, no path leak) for all four datasets; cross-checked against pandas + the training contract (included features == `FEATURE_COLS` exactly; targets = severity + pest_label; Area_Affected excluded; severity distribution 155/120/192 exact; duplicate count 1). Routes (Flask test client): admin page → 200; JSON → 200 for all four; unknown key → 404; anonymous → redirect; staff → 403 on both. Read-only proof: mtimes of every file under `data/` and `models/` unchanged before/after viewing all four datasets; cache returns the same object for an unchanged signature. Browser (Chrome, live server): all 16 sections render for every dataset (DOM-verified: all present, all four canvases sized correctly and drawing — overview tiles, CRISP-DM stage strip, cleaning/dtype/duplicate/selection/preview tables, missing bar, feature-role doughnut, target pest/severity bars all confirmed); the Weather switch correctly greys stages 5–8 and shows "Not applicable" for the four crop-only sections; **zero console errors**. (Programmatic scroll assertions were inconclusive due to an automation-harness `window.scrollY` quirk; wheel-scroll and layout are correct, and the jump-nav uses the standard `scrollIntoView` pattern.)

**Regression verification.** All DSS pages and all admin pages — including Dataset Management, Dataset Intelligence, EDA, ML Management, Prediction, Dashboard, Crop Intelligence, Trends, History, Users, Audit, Backups — return 200 after the change; login/logout unaffected. No raw or prepared dataset, model file, or DB schema changed.

**Confirmations.** Raw dataset changed: **no.** Prepared dataset changed: **no.** Model changed: **no.** Database schema changed: **no.** Auth/RBAC changed: **no.** Existing preparation behaviour changed: **no.** All four datasets tested: **yes.** Browser console errors: **none.**

**Limitations.** `read_state` is empty until a UI import runs, so Raw-vs-Prepared / cleaning affected-counts honestly show "Not tracked by the current pipeline" for datasets seeded outside the web UI. Preparation numbers reflect whatever the managed file currently holds. The module is descriptive — it does not claim preprocessing guarantees model accuracy.

**Future work → Phase 4 (Modeling).** A parallel Model Understanding module (algorithms, hyperparameters, cross-validation, confusion matrices, per-class precision/recall, feature importance, model comparison) reusing `models/evaluation_results.json`, `models/crop_models_report.json` and the `model_versions` registry.

## 14. Model Understanding module — CRISP-DM Modeling (Phase 4, 2026-07-22)

**CRISP-DM phase.** Phase 4, *Modeling*. The module explains the project's **existing** trained models — how each was built, why the algorithm was chosen, how it was trained and evaluated, how reliable it is, and its limitations — for the thesis defence.

**Scope rule honoured.** It **exposes, visualizes, documents and explains** the models; it does **not** train, retrain, recompute an existing metric, or modify any training script, model, evaluation logic, dataset, DB schema, fingerprint or existing route. Confirmed with the user: a **new dedicated page** (leaving the ML Management execution console untouched) and an **overfitting CV-vs-test proxy** (training accuracy is not recorded by the pipeline — disclosed).

**New page / routes / modules / frontend.**
- Page: `GET /admin/model-understanding` (admin-only) — model switcher + link to ML Management + jump-nav + sixteen sections.
- JSON API: `GET /admin/model-understanding/<track>/data` (rice/mango/eggplant; 404 on unknown; no audit write).
- Figure: `GET /admin/model-understanding/figure/<name>` — serves a pre-rendered `comparison_output/*.png` (mirrors `ml_eda_artifact`: secure_filename + `.png` + path containment).
- Export: `GET /admin/model-understanding/<track>/export/<kind>` — Markdown/CSV generated from the payload (logs one `Model Report Export` audit row; no model regenerated).
- Backend engine: `app/model_analysis.py`. Frontend: `templates/admin_model_understanding.html` + `static/js/model_understanding_dashboard.js` + an appended `static/css/style.css` block + one `main.js` i18n key + a header link on `admin_ml.html`.

**The sixteen sections & sources.** (1) Overview — algorithm, dataset + records, version/previous version (`list_versions`), status (`model_status`), training date, model size (file bytes), training duration (paired audit rows). (2) Why This Algorithm — structured DT-vs-RF justification (advantages/limitations/interpretability/suitability) — methodology facts, not fabricated metrics. (3) Training Configuration — hyperparameters (RF from `rf_params.json`; DT from the documented `train_model.py` constants), split, CV, features, targets. (4) Model Pipeline — CRISP-DM flow strip with the active stage highlighted. (5) Feature Importance — `feature_importance` bars + top/least (pest & severity via a toggle). (6) Confusion Matrix — stored matrices as a colour-coded CSS grid + per-class TP/FP/TN/FN **derived from the matrix**. (7) Performance — accuracy + **per-class precision/recall/F1 and macro/weighted averages derived from the stored confusion matrices** (verified against manual computation). (8) Cross-Validation — fold scores, mean ± std, 95% CI, per-fold bars. (9) Overfitting — test vs CV-mean gap + CV std → Healthy / hard-problem / watch-variance, with the training-accuracy disclosure. (10) Model Comparison — Rice 3-way `model_comparison.json` table + bars + recommendation + the 7 `comparison_output` figures; crops → RF calibration before/after (log-loss/Brier) with an honest "no head-to-head stored" note. (11) Version History — `list_versions()` timeline with fingerprints, active highlighted. (12) Training History — paired `audit_log` Start→Finish events with duration. (13) Limitations — auto-generated from data facts (small n, imbalance from class counts, synthetic share, generalisation). (14) Research Insights — most-influential feature, strongest/weakest class by recall, reliability read. (15) Export — Markdown/CSV downloads. (16) Help — plain-language glossary.

**Metrics reused vs computed.** *Reused as-is:* accuracy/precision/recall/F1, confusion matrices, feature importances, cross-validation (fold scores/mean/std/CI), calibration, model comparison, class labels, version registry. *Computed (did not exist), all read-only:* per-class precision/recall/F1, macro/weighted averages, per-class TP/FP/TN/FN (from the stored confusion matrices); training duration (paired audit timestamps); model file sizes; the overfitting classification (from CV + test only).

**Architecture & caching.** Mirrors the EDA / Data-Preparation pattern (pure engine → thin JSON route → template → Chart.js renderer). Cached by the active model-version labels + primary model-file mtimes, so a retrain invalidates it. JSON scrubbed to plain Python (no NaN, no absolute paths).

**Security implications.** No new RBAC surface — all four routes sit inside the `admin.before_request` admin-only guard (anonymous → login; non-admin → 403). Track validated against a fixed allow-list (unknown → 404); figure route path-containment-checked (traversal → 404); export limited to four fixed kinds. No stack traces / secrets / absolute paths in responses. No new dependency.

**Testing performed.** Engine: `get_model_understanding()` returns and is JSON-serialisable (no NaN, no path leak) for all three tracks; reused values equal the source JSON (Rice pest accuracy 0.4667, severity 0.6383; Mango pest 0.9762); per-class precision derived from a CM verified against a manual computation; overfitting uses CV+test only. Routes (test client): admin page 200; `/…/<track>/data` 200 for the 3 tracks; unknown track 404; figure 200 + traversal 404; export returns a file; bad export kind 404; anonymous → redirect; staff → 403 on all. Read-only proof: mtimes under `models/`, `data/`, `comparison_output/` unchanged before/after viewing all tracks + exporting; cache returns the same object for an unchanged signature. Browser (Chrome): all 16 sections render for every track (DOM-verified present + 4 canvases sized); the per-class performance table, CV per-fold bars, CSS confusion-matrix grid, comparison figures (probe-loaded 3252×1691) and Pest/Severity toggle all confirmed; Mango shows RF + calibration comparison; ML Management renders with the new link and its execution console intact; **zero console errors**.

**Regression verification.** All DSS + admin pages return 200 **except `/analytics`**, which returns a **pre-existing 500 unrelated to Phase 4**: a pandas frequency error in `src/analytics.py` `_monthly_series` (`s.index.freq = 'MS'` on a monthly index with a gap). The traceback contains **no Phase-4 frames**, `analytics.build_all()` fails identically when called directly, and no Phase-4 file references analytics — so this is out-of-scope existing fragility (safest fix: `try/except` around the `freq` assignment or `s.asfreq('MS')`), flagged for a separate change rather than modified under Phase 4's read-only mandate.

**Confirmations.** Training logic changed: **no.** Model algorithm changed: **no.** Model files changed: **no.** Existing evaluation logic changed: **no.** Dataset changed: **no.** Database schema changed: **no.** Fingerprint logic changed: **no.** Prediction pipeline changed: **no.** Existing routes changed: **no** (only new read-only routes added). All three model tracks tested: **yes.** Browser console errors: **none.** No retraining occurred during page load.

**Limitations.** Training accuracy is not recorded → overfitting uses a CV-vs-test proxy (disclosed). Crops have no stored head-to-head comparison (RF only) → Section 10 shows RF + calibration, the 3-way is Rice-only. Export is Markdown/CSV (no PDF generator exists). Mango and Eggplant share the "crops" training track, so their version/date/status are the same (disclosed).

**Future work → Phase 5 (Evaluation).** Decision-threshold review, error analysis, business-impact framing and a defence-readiness checklist; and, separately, fixing the pre-existing `/analytics` monthly-series frequency error.

## 15. Prediction Intelligence module — CRISP-DM Evaluation (Phase 5, 2026-07-22)

**CRISP-DM phase.** Evaluation & decision support. The module answers *"why did the model predict this?"* for the **existing stored predictions**, turning raw ML outputs into transparent, explainable, research-defensible decision support for the thesis defence.

**Scope rule honoured.** It **explains** stored predictions only — it never trains, re-runs a model (no `.pkl` load, no `model.predict`), or modifies any prediction, dataset, model, DB or existing route. Confirmed with the user: explanations come from **stored outputs + reuse of the pure generators**, and Similar Historical Records use **nearest-neighbour over the prepared training datasets**.

**New page / routes / modules / frontend.**
- Page: `GET /admin/prediction-intelligence` (admin-only) — searchable prediction selector + jump-nav + ten sections.
- JSON: `GET /admin/prediction-intelligence/list` (selector, `?q=` search) and `/<int:pid>/data` (ten sections; 404 unknown id).
- Export: `/<int:pid>/export/<kind>` (report|csv; logs one `Prediction Report Export` row; no model re-run).
- Backend engine: `app/prediction_analysis.py`. Frontend: `templates/admin_prediction_intelligence.html` + `static/js/prediction_intelligence_dashboard.js` + an appended `static/css/style.css` block + one `main.js` i18n key.

**The ten sections & sources.** (1) Summary — the stored row (crop, barangay, date, pest, severity + risk colour, confidence, predicted_by) + active model version/dataset fingerprint, with a **staleness caveat** when the crop's dataset changed since (via `dataset_matches_model`). (2) Explanation — the crop's own `_build_explanation` / `_build_*_explanation` on the stored inputs (Rice/Mango/Eggplant) + seasonal context; no SHAP/LIME invented. (3) Feature Contribution — the model's stored global `feature_importance` (Chart.js bar) annotated with this prediction's actual inputs. (4) Confidence — recorded confidence + interpretation band + an **out-of-distribution** check against `training_ranges.json`. (5) Similar Historical Records — normalised nearest-neighbour over the crop's prepared CSV (verified against manual pandas), with Year/Pest/Severity/weather/similarity% and neighbour agreement. (6) Decision Support — severity-scaled **educational** monitoring recommendations + the crop's documented expert guidance, with an explicit "not a professional prescription" disclaimer. (7) Reliability — reuses the Phase-4 `model_analysis` cross-validation/accuracy/limitations for the crop's track. (8) Lineage — CRISP-DM pipeline strip with the model version + dataset fingerprint. (9) Research Notes — an auto-generated academic paragraph. (10) Export — Markdown/CSV.

**Prediction interpretation methods.** Reuse of the project's own documented agronomic explanation rules (not a re-run model); global model feature importance × the prediction's context (deliberately not per-sample SHAP/LIME); a normalised (std-scaled) Euclidean nearest-neighbour over the prepared training features; confidence-band interpretation + `training_ranges.json` OOD screening; and the Phase-4 cross-validated metrics for reliability.

**Architecture & caching.** Mirrors Phases 2–4 (pure engine → thin JSON routes → template → Chart.js renderer). Cached by (prediction id + dataset fingerprints + active model versions) — the prediction row is immutable, but a retrain/dataset change refreshes reliability and similar-records. JSON scrubbed to plain Python (no NaN, no absolute paths).

**Backend reuse.** `predict` / `rule_based` (pure explanation + advice + seasonal-context + `RISK_COLORS`), `mlops._load_json` / `active_versions` / `dataset_matches_model`, the Phase-4 `model_analysis`, `datasets.read_df` / `fingerprint`, `dataset_validation.STAGE_MAP_OF`, `training_ranges.json`, `eda_analysis._py` / `MONTH_ABBR`, `app.db.get_db` (read-only SELECT).

**Security implications.** All four routes admin-only via the `admin.before_request` guard (anonymous → login; non-admin → 403). Unknown prediction id → 404; export limited to two fixed kinds (bad kind → 404); integer `pid` route converter blocks path abuse. No stack traces/secrets/absolute paths in responses. No new dependency.

**Testing performed.** Engine: `get_prediction_intelligence()` returns and is JSON-serialisable (no NaN, no path leak) for Rice/Mango/Eggplant predictions; unknown id → `exists:false`; the explanation equals the reused generator's output; feature-importance equals the source JSON; the nearest-neighbour top similarity + pest verified against a manual pandas computation (Mango 46.3% / Anthracnose — exact); **no `.pkl` is loaded**. Routes (test client): page 200; `/list` 200 (count 97; `?q=mango` → 45); `/<id>/data` 200 for valid ids; unknown id 404; export file; bad kind 404; anonymous → redirect; staff → 403 on all. Read-only proof: mtimes under `models/`/`data/` unchanged and `predictions` rowcount stays 97 before/after viewing + exporting; cache returns the same object for an unchanged signature. Browser (Chrome): all ten sections render (DOM-verified + the feature-importance canvas sized/drawing); explanation bullets, context chips, confidence meter, similar-records table with similarity bars, severity-scaled decision support + disclaimer, and 2-row reliability confirmed; selecting Rice/Mango/Eggplant predictions and the debounced search (97 → 45 Mango) work; **zero console errors**.

**Regression verification.** All DSS + admin pages return 200 (clean retry), including Model Understanding and ML Management. `/analytics` remains the **pre-existing** 500 documented under Phase 4 (unrelated to Phase 5, not introduced here). A transient `MemoryError` during the heavy sklearn import (memory pressure with the browser + two Python processes running) recovered on retry and is an environment artifact, not a code fault.

**Confirmations.** Prediction pipeline changed: **no.** Prediction algorithm changed: **no.** Model re-run: **no** (no `.pkl` loaded, no `model.predict`). Predictions modified: **no** (rowcount constant 97). Model/dataset/DB-schema/fingerprint/auth/RBAC/existing-route changed: **no.** All three crops tested: **yes.** Browser console errors: **none.**

**Limitations.** Explains stored predictions only (does not generate new predictions). Feature Contribution is global importance × context (no per-sample attribution). Similarity is over partly-synthetic prepared data — illustrative, not field-proven. Recommendations are educational, not prescriptions (stated on the page). Older predictions made before a retrain are flagged with a staleness caveat.

**Future work → Phase 6 (Deployment).** Operational hardening (multi-worker locking, monitoring), thesis-defence packaging, and fixing the pre-existing `/analytics` monthly-series error.

## 16. Research Validation & Reporting module — CRISP-DM final research layer (Phase 6, 2026-07-22)

**CRISP-DM phase.** The final research/reporting layer (Deployment / validation & documentation). It gives the thesis panel ONE centralized, read-only place to see what data was used, how it was prepared, how the models were trained, how reliable the results are, how the experiment can be reproduced, and what the limitations are.

**Scope rule honoured.** It is an **aggregator** — it composes the read-only outputs of the Phase 2–5 modules and introduces **no new model/statistical computation**. It never trains, re-runs a model or a prediction, or modifies any dataset, model, DB or existing route.

**New page / routes / modules / frontend.**
- Page: `GET /admin/research-validation` (admin-only) — jump-nav + ten sections.
- JSON: `GET /admin/research-validation/data` (the ten composed sections; no audit write).
- Export: `/export/<kind>` for seven report types (research/dataset/model/validation/prediction summaries, experiment history, thesis defence) as Markdown/CSV; 404 on bad kind; logs one `Research Report Export` row.
- Backend engine: `app/research_analysis.py`. Frontend: `templates/admin_research_validation.html` + `static/js/research_validation_dashboard.js` + an appended `static/css/style.css` block + one `main.js` i18n key.

**The ten research sections & sources.** (1) Research Overview — title, `SYSTEM_VERSION` 6.0, dataset/model versions + fingerprints, prediction count (97), training count (8), last-training dates, and a **computed Overall Readiness** hero. (2) Dataset Provenance — per dataset via `dataset_profile.get_profile`: rows, coverage, real/synthetic split, barangay/pest vocabularies, validity, fingerprint. (3) Experiment History — `mlops.list_versions()` timeline with primary accuracy and training duration (from `model_analysis.training_history`). (4) Model Comparison — one unified table + grouped bar chart across Rice (DT) / Mango (RF) / Eggplant (RF): accuracy/precision/recall/F1/CV + confusion summary + strengths/weaknesses (reused from `model_analysis`). (5) Research Reproducibility — CRISP-DM pipeline strip + dataset/model fingerprints + a deterministic "how to reproduce" checklist. (6) Research Validation — six computed checks (dataset validity, preparation readiness, model cross-validation, prediction confidence, model currency, local coverage) with a transparent Overall Readiness score. (7) Research Limitations — aggregated, evidence-based, transparency-first. (8) Research Contributions — an auto-generated academic paragraph + bullets. (9) Research Reports — seven Markdown/CSV exports. (10) Thesis Defense Summary — objective, methodology, dataset, ML, results, validation, conclusions, limitations, future work.

**Validation methods.** A transparent composite: average dataset validity (`get_profile.quality`), average preparation-readiness pass ratio (`get_preparation.readiness`), average cross-validated pest accuracy (`model_analysis.cross_validation`), average recorded prediction confidence (DB query), model currency (`model_status`), and coverage — each shown as a Passed/Warning/Failed check, with Overall Readiness = passed ÷ total (never a single opaque score).

**Backend reuse.** `dataset_profile.get_profile`, `data_preparation_analysis.get_preparation`, `model_analysis.get_model_understanding` (+ its versions/comparison/limitations), `mlops.list_versions`/`active_versions`/`last_trained`/`model_status`, `datasets.fingerprint`/`get_meta`, `eda_analysis._py`, `app.db.get_db` (read-only). No duplicated logic; the export mirrors the Phase-4/5 `export_report` pattern.

**Architecture & caching.** Mirrors Phases 2–5 (pure engine → thin JSON routes → template → Chart.js renderer). Cached by (all dataset fingerprints + active model versions + prediction count) so it refreshes on any import, retrain or new prediction. JSON scrubbed to plain Python (no NaN, no absolute paths).

**Security implications.** All three routes admin-only via the `admin.before_request` guard (anonymous → login; non-admin → 403). Export limited to seven fixed kinds (bad kind → 404). No stack traces/secrets/absolute paths in responses. No new dependency.

**Testing performed.** Engine: `get_research_report()` returns and is JSON-serialisable (no NaN, no path leak); aggregated values equal the sources (prediction count 97, training count 8 = `list_versions`, Rice 46.7%/28-60, Mango 97.6%/164-168, Eggplant 98.4%/121-123, fingerprints match `datasets.fingerprint`); all seven exports build. Routes (test client): page 200; `/data` 200 (10 sections); export 200 for each valid kind; bad kind 404; anonymous → redirect; staff → 403 on all. Read-only proof: mtimes under `models/`/`data/` unchanged and `predictions` (97) / `model_versions` (8) row counts constant before/after viewing + exporting; cache returns the same object for an unchanged signature. Browser (Chrome): all ten sections render (DOM-verified + the model-comparison canvas sized/drawing); the readiness hero (100%), provenance cards, experiment timeline, comparison table + chart, reproducibility pipeline + fingerprints, six-check validation list, 11 limitations, contributions, seven export buttons and the nine-item thesis-defence summary confirmed; **zero console errors**.

**Regression verification.** All DSS + admin pages return 200 — including Prediction Intelligence, Model Understanding and ML Management. `/analytics` remains the **pre-existing** 500 documented under Phase 4 (unrelated to Phase 6).

**Confirmations.** Data changed: **no.** Models changed: **no.** Predictions changed: **no** (rowcount 97). Model versions changed: **no** (rowcount 8). Retraining: **no.** DB schema/auth/RBAC/audit/existing-route changed: **no** (only new read-only routes added). All modules/pages tested: **yes.** Browser console errors: **none.**

**Limitations.** Aggregation-only (reuses the Phase 2–5 engines, no new computation); the readiness/validation composite is a transparent sum of visible sub-checks, not a claim of field accuracy; export is Markdown/CSV (no PDF generator); the pre-existing `/analytics` 500 is unrelated and left for a separate cleanup.

**CRISP-DM status.** With Phase 6, the six-phase CRISP-DM cycle is fully represented as admin modules (Business/Data Understanding → Data Preparation → Modeling → Evaluation → Deployment/validation reporting).

## 17. System Excellence & Deployment Readiness module — Release Candidate RC1 (Phase 7, 2026-07-22)

**Phase intent.** The final **engineering / release-candidate** layer (not another ML phase). It gives administrators and the thesis panel ONE centralized, read-only dashboard to verify the whole DSS is healthy, complete, consistent and deployment-ready.

**Scope rule honoured.** Diagnostics-only: file/DB/config checks + reuse of the Phase 2–6 engines. It performs **no training, no model execution (never loads/scores a `.pkl`), no prediction re-run, and no write** to any dataset/model/DB.

**New page / routes / modules / frontend.**
- Page: `GET /admin/system-excellence` (admin-only) — Refresh button + jump-nav + ten sections.
- JSON: `GET /admin/system-excellence/data` (ten sections, computed live; no audit write).
- Doc viewer: `GET /admin/system-excellence/doc/<name>` (whitelisted root `.md`, view or `?download=1`; traversal/non-whitelist → 404).
- Export: `/export/<kind>` (release_report / health_csv; logs one `System Report Export` row).
- Backend engine: `app/system_health.py`. Frontend: `templates/admin_system_excellence.html` + `static/js/system_excellence_dashboard.js` + an appended `static/css/style.css` block + one `main.js` i18n key.

**The ten sections.** (1) System Health Overview — dataset/model/prediction/training/fingerprint/DB/storage/cache status cards + an **Overall System Health** hero (Healthy/Warning/Failed). (2) Performance Dashboard — live read-only dataset load-times, training-duration history (audit pairs), preparation durations (state), version/prediction growth; per-request latency honestly marked "not instrumented". (3) Data Integrity — existence/parse checks for datasets, prepared tables, `TRACK_FILES` models, report JSONs, exports, fingerprints and version matches. (4) System Diagnostics — models/datasets/pipeline/config checks (files only, **not executed**). (5) Deployment Readiness — a checklist + the reused research-readiness composite. (6) Documentation Center — the 7 real docs (view/download via the whitelisted route) + in-app mappings for guides that live inside a module. (7) Maintenance Center — known issues (the `/analytics` 500 with a recommended fix), resolved items, pending improvements, version history, active warnings and accepted technical debt. (8) System Metrics — Chart.js prediction/training history, crop & severity distribution, version growth, storage doughnut. (9) Thesis Defense Mode — reuses the Phase-6 thesis summary + a problem statement. (10) Final Release Checklist — nine RC checks + an **Overall Release Candidate status**.

**Diagnostic methods.** File existence/size, `os.walk` storage sums, DB `PRAGMA integrity_check` + `COUNT(*)`, a read-only `datasets.read_df` load-timing proxy, env-var **presence** checks (never values), audit-derived training durations, and reuse of `datasets.dataset_status`/`mlops.model_status`/`dataset_matches_model` + the Phase-6 `research_analysis` readiness composite. Nothing is fabricated: un-instrumented request latency is disclosed as such.

**Backend reuse.** `datasets` (`all_meta`/`fingerprint`/`dataset_status`/`get_meta`/`DATASETS`), `mlops` (`TRACK_FILES`/`model_status`/`list_versions`/`active_versions`/`last_trained`/`dataset_matches_model`/`_load_json`/`EDA_DIR`/`MODELS_DIR`/`BASE_DIR`), `research_analysis.get_research_report` (thesis + readiness), `app.db.get_db` (read-only counts/integrity), `eda_analysis._py`. No duplicated logic.

**Security implications.** All four routes admin-only via the `admin.before_request` guard (anonymous → login; non-admin → 403). The doc route is strictly whitelisted (`DOC_WHITELIST`) + `secure_filename` + path-containment (traversal/non-whitelist → 404); export limited to two fixed kinds. Config checks report **presence only**, never secret values. No stack traces/absolute paths in responses. No new dependency.

**Testing performed.** Engine: `get_system_report()` returns and is JSON-serialisable (no NaN, no path leak); health signals equal reality (DB `integrity_check = ok`, model_versions 8, predictions 97, all model files present, storage 302 MB, RC1 100%); **grep confirms no `joblib.load`/`.predict`/`.fit`/`run_*`/`start_task` in the engine**; the doc whitelist rejects `../wsgi.py` and non-listed names. Routes (test client): page 200; `/data` 200 (10 sections); doc view/download 200; traversal/non-whitelist 404; export 200 for both kinds; bad kind 404; anonymous → redirect; staff → 403 on all. Read-only proof: `models/`/`data/` mtimes unchanged and `predictions`/`model_versions`/`audit_log` counts constant when the engine runs (the export route adds one deliberate audit row). Browser (Chrome): all ten sections render (DOM-verified + all seven canvases sized/drawing); the health hero (Healthy 12/12), status cards, performance load-times, integrity checklist (24/24), diagnostics (8/8), deployment (100%), documentation links, maintenance (Analytics known issue), metrics charts (crop distribution drew Mango/Rice/Eggplant/Corn), thesis summary and the RC1-100% release checklist confirmed; the Refresh button re-runs diagnostics; **zero console errors**.

**Regression verification.** All DSS + admin pages return 200 — including all six CRISP-DM modules and ML Management. `/analytics` remains the **pre-existing** 500 (now surfaced by this module as a documented known issue with a recommended fix, not introduced here).

**Confirmations.** Data changed: **no.** Models changed: **no.** Predictions changed: **no** (rowcount 97). Model versions changed: **no** (rowcount 8). Retraining: **no.** Prediction re-run: **no** (no `.pkl` loaded, no `predict()`). DB schema/auth/RBAC/audit/existing-route changed: **no** (only new read-only routes added). Every module/page tested: **yes.** Browser console errors: **none.**

**Release Candidate assessment.** **RC1 — Ready for defence (100%).** All ten health/integrity/diagnostics/deployment/release sections pass; the single tracked known issue (`/analytics` monthly-series 500) is documented with a safe recommended fix and is out of scope under the DO-NOT-MODIFY mandate.

**Limitations.** Diagnostics-only (no new computation, no model execution); per-request latency is not instrumented (disclosed as technical debt); the Documentation Center links real docs and maps absent guides to their in-app home (no fabricated files); export is Markdown/CSV (no PDF generator).

---

## 18. UX Refinement, Information Architecture & Design System — Phase 8 (2026-07-22)

**Scope.** A **presentation-only** pass. No new functionality, algorithms, dashboards, analytics, research modules, prediction logic, datasets, training, evaluation, CRISP-DM workflow, RBAC, auth, DB behaviour or API contract was changed. Goal: a first-time user understands any page in ~5 seconds, and the whole app reads as one product, while the full thesis-defence depth is retained.

**Design system (`static/css/style.css`, additive "PHASE 8 DESIGN SYSTEM" layer).** Consolidated the previously ad-hoc styling into one token set — neutral surfaces/text (collapsing ~8 off-whites and ~10 grays), semantic status pairs (`--success/--warning/--danger/--info/--neutral`, each `-bg`/`-fg`), a named type scale (`--fs-display…--fs-xs` + weights), spacing (`--space-1…6`) and radii (`--radius-sm/md/lg`). The tokens formalize values already in use, so nothing shifts visually. Added reusable components: `.page-head`/`.page-title`/`.page-lede`/`.page-actions`, `.next-action` (what-to-do-next callout), `.stat-tile` (unifies the KPI-tile language), `.badge-status` (semantic badges), and standard `.empty-state`/`.loading-block`/`.error-banner`. Legacy status-pair families (`.intensity-*`, `.dp-badge-*`) were re-pointed at the tokens.

**Shared scaffolding.**
- `templates/partials/ui.html` (new) — Jinja macros `page_header`, `advisory`, `next_action`, `stat_tile`, `empty_state`, `loading_block`, `error_banner` (imported `with context`). Kills header duplication and guarantees consistency.
- `static/js/ui_common.js` (new, loaded once from `base.html`) — (1) remembers each page's expand/collapse state per-session in `sessionStorage`; (2) resizes Chart.js canvases when a collapsed section is first revealed (fixes zero-width charts in hidden containers); (3) initialises Bootstrap tooltips. Purely additive, defensive (`try/catch`), no data fetching.

**Navigation (`templates/base.html` + `static/js/main.js`).** The flat 11-item Administration dropdown became one grouped menu with non-clickable `.dropdown-header` section labels — **Data / Models / Predictions / Research / System** — with dividers and spacing (not decorative colors), keyboard-accessible, stacking cleanly on mobile (single dropdown, no nested hover submenus). Every `url_for`, `data-i18n` key and the `request.endpoint.startswith('admin.')` active-highlight are preserved. Added EN+FIL i18n keys for the five group labels and a "Dataset Intelligence" item that deep-links to Dataset Management (`#dataset-intelligence` anchor added there) — **not a new route**.

**Progressive disclosure (six CRISP-DM admin pages).** Each `*_dashboard.html` now opens with only ~3 core sections expanded (Overview / Status-Readiness / Primary-result) and every advanced section (large tables, methodology, validation, version history, raw metrics, research notes, supporting charts) collapsed behind an expander, plus a plain-language **"What to do next"** guidance line so the first screen answers *what is this page for / current status / what next*. Implemented with a per-page `*_open` set gating `collapse show` + `aria-expanded`; the section registry, sticky jump-nav and every `*_dashboard.js` `/data` contract are untouched (the JS still populates every `[data-section-body]` on load regardless of collapse state — verified).

**Dashboard.** Standardized page header via the `page_header` macro with a primary "New Prediction" action (new `dash-new-prediction` i18n key EN+FIL); existing insight/risk/recommendation widgets retained.

**Microcopy.** Renamed the jargon label "Fingerprint" → "Version Identifier" with a tooltip preserving the technical term (SHA-256), in `admin_datasets.html`, `main.js` (EN+FIL) and the data-preparation readiness card. (The other illustrative renames were already good: the predict page already says "Input outside training range"; no literal "Model Currency" label exists.)

**Accessibility.** Global `:focus-visible` ring on all interactive elements (WCAG 2.4.7), tooltip-backed abbreviated labels, `prefers-reduced-motion` honoured for the new entrance animation and focus offset; collapsibles keep `aria-expanded`/`aria-controls` in sync with the new default state.

**Responsive.** Added tablet/laptop refinements (page-head stacking, non-sticky jump-nav on narrow viewports, touch-scroll tables); desktop remains the default layout. Theme: **light only** — token consolidation + AA contrast; a safe dark mode is out of scope (~150 legacy hex values would need migration first).

**Files.** Created: `templates/partials/ui.html`, `static/js/ui_common.js`, `PHASE8_UX_REFINEMENT_REPORT.md`. Modified: `static/css/style.css`, `templates/base.html`, `static/js/main.js`, the six `admin_*` CRISP-DM templates, `templates/dashboard.html`, `templates/admin_datasets.html`, `static/js/data_preparation_dashboard.js`, `PROJECT_ROADMAP.md`. **Never touched:** any `app/*.py`, any `src/*`, any `*_dashboard.js` render logic, datasets, DB, or `.pkl` models.

**Confirmations.** Functionality changed: **no.** Routes changed: **no.** Models changed: **no.** Datasets changed: **no.** Predictions changed: **no** (no write paths added). Database writes: **no.** Only presentation changed: **yes.** Regression — every route returns its baseline status (admin 200 on all; staff 200 on user pages and 403 on all admin pages); zero VS Code Problems across every changed file; the strict "no Jinja inside inline `style`/`<style>`/executable `<script>`" rule upheld (dynamic data still flows only via `data-*`/JSON islands). `/analytics` remains 200 (the prior-turn `_monthly_series` fix is preserved).

**Limitations.** Light theme only (no dark mode). The already-clean pages (login, about, history, predict, analytics, crop-intelligence) keep their existing i18n-bound headers and inherit the global token/typography/focus system rather than being rewritten onto the macro, to avoid stale-translation risk. Interactive behaviours (collapse memory, chart resize, grouped dropdown keyboard nav) are verified by architecture + rendering; a live browser pass is recommended before the defence.

**Live-browser QA (2026-07-23).** A full Chrome pass over all 18 routes confirmed every Phase 8 behaviour (grouped dropdown + keyboard nav skipping group headers, focus ring, collapse memory across reload, chart resize on expand, tooltips, empty/loading states, responsive breakpoints; semantic tokens ≥ 7:1 AAA; zero console errors). It surfaced one **pre-existing, Minor** contrast defect — four `/analytics` gradient-banner headings (`.exec-wrap`, `.group-banner`) rendered dark green because base rule `static/css/style.css:270` overrode the panels' `color:#fff`. **Fixed** with one additive, page-scoped rule in `templates/analytics.html` (`.exec-wrap :is(h1..h6), .group-banner :is(h1..h6){color:#fff}`); headings now white at 6.4–11.5:1. Scope, routes, JS, models, data unchanged; zero editor diagnostics; `/analytics` 200.

**Dataset Management ⇄ Dataset Intelligence IA split (2026-07-23).** *Root cause:* "Dataset Intelligence" was only a nav anchor (`/admin/datasets#dataset-intelligence`) to a per-card collapsible on the Management page — both nav items opened the same URL, so the operational page also carried the full analysis report. *Fix (frontend-only, backend shared):* Management (`/admin/datasets`, route unchanged) becomes an operational workspace — the analytical panel was removed, replaced by a **"View Dataset Intelligence"** cross-link (`?dataset=<key>`) + **"Continue to Data Preparation"** next-step; all operational controls (View/Edit, Export, Replace & Prepare, rejected-rows) retained. New read-only route **`admin.dataset_intelligence_page`** (`/admin/dataset-intelligence`) + `templates/admin_dataset_intelligence.html` render a dataset-chip-selector analysis report (Overview · Readiness verdict · Quality · Completeness · Duplicates · Coverage · Stats · Column Dictionary · Limitations · Recommended Actions) with no upload/edit/destructive controls. `static/js/dataset_intelligence.js` repurposed from per-card collapse to the page renderer + client-side readiness/limitations/recommendation derivations (from the existing payload only). Nav repointed; new `di-*`/`ds-view-intel`/`ds-next-prep` i18n keys (EN+FIL). **Shared & unchanged:** `dataset_profile.get_profile`, `/datasets/<key>/profile`, `dataset_dictionary`, `datasets.all_meta`; no ML/DB/API/dataset change; RBAC inherited. *Regression:* both routes 200 (others unchanged); staff 403 on both; live Chrome pass — chip switch Rice→Mango→Eggplant→Weather with correct verdicts, Weather empty states (N/A), derived limitations, readiness-aware cross-links, `?dataset=` preselect, no console errors; 0 editor diagnostics.

---

## 19. Predict — Three Weather Input Methods (2026-07-24)

**Scope.** The Predict page previously required staff to type all five environmental values (avg/max/min temperature, humidity, monthly rainfall) from memory or from a separate document — the main usability barrier reported by Agriculture Office users. This change adds **two convenience pre-fill methods** beside the existing manual entry, and records where each prediction's numbers came from.

**Research integrity is preserved by construction.** A weather source only writes numbers into the **same editable form** the user has always submitted. `predict_view`'s model-input construction, `feature_engineering.build_inference_row`, the `predict()` / `predict_mango_ml()` / `predict_eggplant_ml()` signatures, every `.pkl`, every dataset and every accuracy figure are **unchanged**. The weather **mode is never passed to any predictor** — the provenance dict is deliberately built *after* the prediction is computed, so no code path exists by which it could influence a result. Verified empirically: identical submitted values produce a byte-identical pest / severity / confidence regardless of which method filled them.

**The three methods.**
- **Manual Input** — the existing behaviour, still the **default**, works offline. Always available.
- **Current Weather (Online)** — Visual Crossing Timeline API only (matching the provenance of `data/raw/Weather Data.csv`); no NASA POWER runtime fallback. The user picks a date; the prediction Month follows the date automatically.
- **Historical Monthly Reference** — reads the project's own `data/raw/weather_data.csv` (132 rows, 2014–2024 × Month), already in the model's exact scale (°C, monthly-total mm; real NASA POWER, PAGASA-validated). **Strict**: the year dropdown offers only years present in that file, and a missing `(year, month)` is an error — there is **no PAGASA fallback and no silent substitution**.

**Rainfall — the scale question that mattered most.** Rainfall is the #1 Rice-severity feature (importance ≈ 0.77) and every model was trained on **monthly totals**, so a single day's rain must never land in that field. Historical mode uses the file's monthly total as-is. Current mode pre-fills the **month-to-date sum** of daily precipitation (1st of the month → selected date), using the *same aggregation as `src/build_weather_dataset.py`* (mean daily temp, **mean** of daily max, **mean** of daily min, mean humidity, **summed** precipitation — mean-of-daily-extremes keeps `temp_range` equal to the diurnal range the models were trained on). It is labelled "Rainfall from the 1st of the month to the selected date (mm)" with a partial-month notice, and stays editable. If the API's daily coverage is incomplete the field is left **blank** with a prompt to type it — it is **never estimated**. Selecting the last day of a completed month is recorded as a full `monthly_total`.

**Graceful degradation.** Any failure — missing API key, timeout, rate limit, HTTP error, offline — returns a structured `{ok: false}` answer, shows *"Unable to retrieve weather data. Please enter the values manually."*, and auto-switches the form back to Manual. **A prediction is never blocked by the network.**

**Transparency.** A post-prediction **Weather Data Source** panel states the source, the retrieval timestamp or reference month, and — for Current mode — that these are *"the nearest available weather data for the City of Balanga, not exact barangay-level measurements"* (one weather point serves all barangays, consistent with the existing "records are not geo-tagged" honesty). If a pre-filled value was changed before submitting, the panel says so. History gained a **Weather Source** column with the same detail. The existing out-of-distribution banner may fire on daily Current values — that is correct, expected, honest behaviour.

**New files.** `app/weather_providers.py` (`WeatherProvider` base + `HistoricalProvider` + `VisualCrossingProvider`), `app/weather_service.py` (single orchestration seam; normalizes both providers, rounds to form precision, owns graceful failure, never raises), `static/js/predict_weather.js` (mode switching, `/api/weather` calls, form pre-fill; contains no Jinja).

**Modified.** `app/routes.py` (new `GET /api/weather`; `_build_weather_meta()` + `_weather_values_edited()` helpers; `predict_view` and `_save_prediction` extended), `app/__init__.py` (additive `PRAGMA table_info` migration), `templates/predict.html` (source radio group, per-mode panels, hidden provenance inputs, transparency panel), `templates/history.html` (Weather Source column + mobile card line), `static/js/main.js` (EN + FIL i18n keys). **No new dependency** — the provider uses stdlib `urllib`, the same approach as `src/fetch_nasa_power.py` (`requests` is not installed). No `requirements.txt` change.

**Database.** 11 new nullable `predictions` columns via the existing migration pattern — `weather_source`, `weather_mode`, `weather_retrieved_at`, `weather_reference_date`, `weather_reference_year`, `weather_reference_month`, `weather_modified_by_user`, `rainfall_aggregation_type`, `rainfall_period_start`, `rainfall_period_end`, `rainfall_is_partial`. **All are transparency/audit metadata — never ML features.** Rows predating the migration stay `NULL` and render as `—`.

**Configuration.** `VISUAL_CROSSING_API_KEY` environment variable, read **server-side only** (never emitted into HTML, JS or logs), documented alongside `PESTDSS_ADMIN_PASSWORD`. When absent, Current mode reports the friendly failure and Manual continues to work. Responses are cached in-process for 15 minutes; the historical file is static.

**Verification.** Unit — `get_weather('historical', 2020, 8)` returns °C/monthly-mm from the file; `year=1990` → `ok:false` with no fallback; `get_weather('current', …)` with no key → `ok:false`. Stubbed daily payloads confirm month-to-date vs full-month classification, and blank rainfall on incomplete precipitation. Route — `/api/weather` answers HTTP 200 with `ok:true/false` in every case. Persistence — Manual stores `Manual Input`/`manual` with all reference columns `NULL`; Historical stores the year/month and `monthly_total`; Current stores the timestamp, reference date, period and partial flag; the edited flag is **re-derived server-side** by diffing the submitted values against the posted provider snapshot (0 when untouched, 1 when humidity was changed). A mode claiming provenance it cannot substantiate (e.g. Current selected but never fetched) is honestly downgraded to `Manual Input`. Integrity — same inputs, different source ⇒ same prediction. Regression — all 18 routes 200 including `/analytics`; zero VS Code Problems on every changed file; the "no Jinja in executable `<script>`" convention upheld in the new JS.

**Limitations.** One Visual Crossing point serves the whole city, so Current mode is city-level, not barangay-level (disclosed in the UI). Current mode requires network + a configured key. Historical mode is bounded to 2014–2024 by design. A per-prediction user-facing Print/Export report still does not exist and remains future work.

### 19.1 Live Visual Crossing validation (2026-07-24)

The Current Weather path was validated against the **real** Visual Crossing API with
`VISUAL_CROSSING_API_KEY` configured as a Windows user-level environment variable. The key
was never hardcoded, never rendered, and never logged; a source audit confirmed a single
read site (`app/weather_providers.py :: _api_key()`) and zero `print`/`logging` calls in
either weather module.

**Backend — 38/38 checks passed.** Three live calls (2026-07-24 month-to-date, 2024-06-10
partial, 2024-06-30 completed month). Every aggregate was **independently re-derived from
the API's own daily rows** rather than trusted from the provider: `temp`/`humidity` means,
`tempmax` = **mean of daily maxima** (31.4, not the absolute 33.9), `tempmin` = **mean of
daily minima** (23.9, not the absolute 21.5), rainfall = summed 1st→selected date. The
completed-month query was correctly recorded as `monthly_total` with `rainfall_is_partial=0`;
partial months as `month_to_date` with `=1`. Future dates rejected with `fallback:'manual'`.
The route answers HTTP 200 with keys `[barangay, meta, ok, values]` and the key absent from
the response body.

**Browser — all three modes confirmed.** Manual is the default with both control panels
hidden and no provenance. Current retrieved live values (27.6/31.4/23.7/82.2/231.3 for
2026-07-01→20), auto-synced the prediction Month to the picked date, re-labelled rainfall to
the month-to-date wording with the partial-month notice, and left every field editable.
Historical loaded August 2020 from the local file (27.6/28.9/26.5/83.9/283.1) as
`monthly_total`. Zero console errors; the page made **no request to visualcrossing.com** and
carried no key in the DOM (only the pre-existing jsdelivr/Google-Fonts CDN assets are
off-origin).

**Integrity re-confirmed live.** The same five values submitted once via Current and once via
Manual produced identical `predicted_pest`, `severity` **and** `confidence`
(Brown Planthopper / High / 45.5).

**Stale-metadata probe passed.** After a Current fetch, switching to Manual cleared every
provenance field plus the snapshot, reverted the rainfall label, and the submitted row was
honestly recorded as `Manual Input` with all reference columns `NULL`. Editing a pre-filled
value flipped `weather_modified_by_user` to 1 and surfaced "Weather values were manually
adjusted before prediction."

**One defect found and fixed.** The desktop History table rendered **11 cells against 12
headers** — the §19 edit had *replaced* `<td>{{ rec.growth_stage }}</td>` with the new
Weather Source cell instead of inserting beside it, shifting Growth Stage / Weather Source /
Predicted By one column left. Fixed by restoring the growth-stage cell in
`templates/history.html`; the table now renders 12/12 with all three sources correct and
pre-migration rows showing `—`. No other file changed; no model, dataset, feature order,
taxonomy or analytics code was touched.

**Regression.** 20 routes 200 (including `/analytics` and `/api/weather`); staff RBAC intact
(`/predict` 200, `/admin/users` 403, `/api/weather` 200); zero editor diagnostics.

**Limitation surfaced.** Cross-checking June 2024 shows the two providers disagree —
Visual Crossing `28.9/32.4/26.0/80.8/184.4 mm` vs the project's NASA POWER training file
`29.2/31.0/27.8/79.1/234.7 mm`. Expected for independent reanalysis sources, but it means a
Current-mode pre-fill is **not on the same measurement basis as the training data**. This is
a thesis limitation, and is precisely why the values remain editable and the mode is never
passed to a model.

---

## 20. Predict — Prediction Details transparency card (2026-07-25)

**Scope.** The Predict page stated *how* a result was produced with a single badge — `ML Output` or `Rule Fallback` — plus the raw `method` string in the context banner. A defence panel could not tell **which model version** answered, whether that model still matches the dataset on disk, or **why** a fallback happened (`fallback_reason` was carried by the backend but rendered nowhere). This change replaces the badge with a **Prediction Details** card sitting directly beneath the Predicted Outbreak Assessment. **Presentation + one read-only helper module only** — no prediction logic, model, dataset, feature engineering, DB schema or API contract was touched.

**What the card states.**
- *Machine-learning results* — Prediction Method · Model Version · Dataset Status · Prediction Engine.
- *Fallback results* — Prediction Method (`Rule-Based Expert System`) · Prediction Engine (`Fallback Logic`) · **Reason** (the real exception text from `predict_crops`). Model Version and Dataset Status are deliberately **omitted** on this path: no model answered, so quoting a version would be misleading.

**Nothing is hardcoded — this was the central requirement.**
- **Prediction Method** is read from the **actual estimator object** that produced the result: `type(estimator).__name__` is CamelCase-split and stripped of the uninformative `Classifier`/`Regressor`/`CV` tokens, so `DecisionTreeClassifier` → *Decision Tree* and `RandomForestClassifier` → *Random Forest*. The crop models are a `CalibratedClassifierCV` wrapping the forest, detected by the calibrator's own `calibrated_classifiers_` attribute (never by class name) and unwrapped one level, yielding *Random Forest (probability-calibrated)*. If a model is ever swapped, the label follows it with no code change. The estimator is **never tested for truthiness** — sklearn ensembles raise from `__len__` when unfitted.
- **Model Version** comes from the `model_versions` registry (`mlops.active_versions()`), falling back to the **artifact basename actually on disk**, then `Unknown`.
- **Dataset Status** reuses the existing dataset↔model SHA-256 fingerprint comparison via `mlops.model_status(track)`: `Active → Current Dataset`, `Needs Retraining → Dataset Updated Since Training`, `Training → Retraining In Progress`, `Training Failed → Last Retraining Failed`.
- Every field that cannot be resolved renders **"Unknown"** rather than failing or being omitted.

**Integrity by construction.** `build_prediction_details()` is called **after** the predictor has returned, from the result's own backend tags plus the model registry — the same deliberate sequencing as the §19 weather provenance, so no code path exists by which it could influence a prediction. The module is 100% read-only: it never trains, re-predicts, or writes to models/data/DB, and every field is computed inside its own `try/except` so the Predict page can never fail because of transparency metadata.

**Performance.** Derived algorithm **strings** are cached by `(artifact basename, mtime)`, so a retrain invalidates them automatically and no model object is retained. The ~10 MB crop forests are read from `predict_crops._CACHE` — already resident from the prediction that just ran — never loaded a second time.

**New file.** `app/model_metadata.py` (~190 lines). **Reuses, never duplicates:** `datasets.TRACK_OF` (crop → model track), `model_analysis._MODEL_FILES` (crop → artifacts), `mlops.active_versions` / `model_status`, `predict_crops._CACHE`.

**Modified.** `app/routes.py` (one `result['prediction_details'] = …` line in `predict_view` + import), `templates/predict.html` (old badge removed, card added, context-banner badge now shows the derived engine label so banner and card cannot disagree), `static/js/main.js` (16 `result-pd-*` keys × EN + FIL).

**Database & API.** **Unchanged.** The details are display-only for the prediction just made — no new `predictions` columns, and `POST /api/predict` was deliberately left untouched (verified: `prediction_details` is absent from its payload). Stored history and Admin → Prediction Intelligence, which already derives model version and algorithm for past rows, are unaffected. Backwards compatible by construction: a result dict with no `prediction_details` renders every field as "Unknown".

**Verification.** Unit — all four backends resolved correctly: Rice → *Decision Tree* / `rice_v20260722_162643`; Mango and Eggplant → *Random Forest (probability-calibrated)* / `crops_v20260717_131248`; all three `Current Dataset`; fallback → `Fallback Logic` with the real reason echoed. Degradation — `{}` and an unknown crop return all-`None` with no exception. Rendered — the fallback branch was exercised end-to-end by making the model loader raise (**no file on disk was renamed or touched**), producing *Rule-Based Expert System / Fallback Logic / "'mango_pest_rf.pkl' not found in models/. Run train_crop_rf.py."*. A result lacking the metadata entirely rendered "Unknown" in every slot. i18n — all 16 keys present in **both** dictionaries, and the template's keys and `main.js`'s keys match exactly in both directions. Regression — 17 routes 200 (`/predict`, `/history`, `/dashboard`, `/analytics`, `/crop-intelligence` and all six CRISP-DM admin modules); `/api/predict` 200 with an unchanged payload; zero VS Code diagnostics on every changed file; the "no Jinja in executable `<script>`/`<style>`" convention upheld. Visual — live Chrome pass over both branches confirmed the card matches the neighbouring Weather Data Source card's language (white header, muted `dt` / bold `dd` rows, footnote above a top border).

**Limitations.** The card describes the **pest classifier** for the crop; the severity model of the same track always shares its algorithm, so one line is honest but it is not a per-sub-model breakdown. `Training Dataset` reflects the state **at render time**, which is the correct reading for a prediction just computed but would be wrong if the card were ever reused for a stored row (Prediction Intelligence handles that case with its own staleness note). The crop-selector helper text on the input form still names the three algorithms in static copy — pre-existing, outside this card, and not updated here.

### 20.1 Final-thesis refinement (2026-07-25)

A presentation-layer pass over the same card for the defence build. **No** prediction logic, model, dataset, DB schema, API contract, feature engineering or weather provider was touched.

- **New row — `Weather Source`.** States which of the three §19 methods filled the environmental inputs: *Manual Input* / *Current Weather (Visual Crossing)* / *Historical Monthly Reference*. Read dynamically from `weather_meta.weather_mode`, the provenance `_build_weather_meta()` already derives, and rendered through the **existing** `result-wsrc-*` i18n keys so the card and the Weather Data Source panel below it are physically incapable of disagreeing. Shown on **both** the ML and fallback paths — a fallback prediction still consumed weather values, so their origin is still material. Falls back to the stored `weather_source` label, then `Unknown`.
- **Sequencing.** `build_prediction_details()` now runs **after** `_build_weather_meta()` (previously before it) so it can read that provenance. It remains the **last** thing computed before persistence — still strictly after the prediction it describes, so the non-influence guarantee is unchanged and, if anything, more evident.
- **Label clarified.** `Dataset Status` → **`Training Dataset`**, with the value shortened to the state alone (*Current* / *Updated Since Training* / *Retraining In Progress* / *Last Retraining Failed*). "Training Dataset: Current" reads as a fact about the dataset the model was built from; the old "Dataset Status: Current Dataset" read as a tautology.
- **Footer shortened** to one sentence: *"Prediction metadata is retrieved from the loaded model and model registry for transparency. It does not influence the prediction result."* The fallback footer was cut to a matching single line.
- **Visual hierarchy.** New `.pd-list` rules in `static/css/style.css` (design tokens only, no new colours): labels drop to `--fw-regular` / `--text-subtle`, values rise to `--fw-semibold` / `--text`, row spacing tightened, and a small-screen rule keeps each stacked pair visually joined. `Prediction Engine` is now a badge — **green** for Machine Learning, **amber** for Fallback Logic — matching the header badge it sits under. Existing colours elsewhere are untouched.
- **Fallback rows unchanged in spirit:** Prediction Method · Prediction Engine · Reason · Weather Source. `Model Version` and `Training Dataset` stay **hidden** on that path — no model answered, so there is no version to quote.

**Verification.** All three weather modes exercised end-to-end through the Predict form and confirmed in a live browser: Manual → *Manual Input*, Current → *Current Weather (Visual Crossing)*, Historical → *Historical Monthly Reference*; the fallback page showed *Rule-Based Expert System / Fallback Logic / real reason / Current Weather (Visual Crossing)* with Model Version and Training Dataset correctly absent. Degradation re-checked: a result with no `weather_meta` yields `weather_mode=None` and renders "Unknown" rather than raising. 16 routes 200; `POST /api/predict` 200 with `prediction_details` still absent; 17 `result-pd-*` keys defined exactly twice (EN + FIL) and matched to the template in both directions; zero editor diagnostics on `templates/predict.html`, `static/css/style.css`, `static/js/main.js`. All verification predictions were deleted afterwards (DB back to 101 rows, max id 115).

### 20.2 Algorithm-name normalisation (2026-07-25)

A second presentation-only pass for the defence build. **The stored metadata is untouched** — `prediction_details['method']` still carries the backend's full string (`Random Forest (probability-calibrated)`), which the DB, the API and the analysis engines continue to see — while the card now prints the bare algorithm.

**Implemented as a Jinja filter, not as a metadata change.** New `app/display_filters.py` registers `algorithm_name` on the app's Jinja environment (`create_app()`), and the template renders `{{ pd.method | algorithm_name }}`. Formatting therefore lives entirely in the presentation layer: no route, engine, model-loading path or metadata generator was modified, and removing the filter would restore the previous text with no other consequence.

**Normalisation rules** (applied in order, all generic — no algorithm name is hardcoded):
1. **Parenthetical resolution.** If the text before a parenthetical is a generic engine word (`machine learning`, `ml`, `model`, `prediction`, `algorithm`), the parenthetical is the specific answer → *Machine Learning (Decision Tree)* → **Decision Tree**. Otherwise the prefix is the algorithm and the parenthetical is a qualifier to drop → *Random Forest (probability-calibrated)* → **Random Forest**. This is what lets one filter handle both the estimator-derived and the backend-label forms.
2. **Module path stripped** from a dotted identifier only (never from prose containing a full stop) → *sklearn.ensemble.RandomForestClassifier* → **Random Forest**.
3. **Class-style names become words** — CamelCase split with `Classifier` / `Regressor` / `CV` / `Estimator` / `Model` dropped. The drop-token set is **imported from `app.model_metadata`** so the two layers cannot drift.
4. **Library abbreviations expanded** via a small documented table (`XGB → XGBoost`, `LGBM → LightGBM`) that a CamelCase split cannot resolve on its own. It names no algorithm this project uses and stays inert unless such a model is ever loaded.
5. **Anything empty or unrecognisable → `None` → "Unknown".** The filter is wrapped in `try/except` and cannot raise.

**Label.** `Training Dataset` value *Current* → **Current Version** (EN) / *Kasalukuyang Bersyon* (FIL) — i18n text only, same `result-pd-ds-current` key and same backend state.

**Verified.** Filter unit table: `Random Forest (probability-calibrated)`, `RandomForestClassifier`, `sklearn.ensemble.RandomForestClassifier`, `Machine Learning (Random Forest)` → **Random Forest**; `DecisionTreeClassifier`, `Machine Learning (Decision Tree)` → **Decision Tree**; `XGBClassifier` → **XGBoost**; `LGBMClassifier` → **LightGBM**; `GradientBoostingClassifier` → **Gradient Boosting**; `''`/`None` → `None` → "Unknown". Rendered: Rice → *Decision Tree*, Mango and Eggplant → *Random Forest* (no "(probability-calibrated)" suffix anywhere), all three showing *Current Version* and the correct Weather Source. Metadata integrity re-asserted after the change: `build_prediction_details(...)['method']` still returns `Random Forest (probability-calibrated)`. 16 routes 200; `/api/predict` payload unchanged; zero diagnostics on `app/display_filters.py`; verification rows deleted (101 rows, max id 115).

## 21. Rice Model Standardized on Random Forest (evaluation-gated hybrid, 2026-07-25)

**Goal.** Standardize Rice on Random Forest to match Mango/Eggplant — *but only where the evaluation supports it.* Rice has two classifiers (pest + severity), so the decision was made per sub-model on the current dataset (2153 rows) using the existing fair comparison (`src/compare_models.py`: identical dataset, preprocessing, features, 80/20 `random_state=42` stratified split, 5-fold `StratifiedKFold`).

**Result — evaluation-honest hybrid.** Cross-validation (the reliable estimator on this small, imbalanced table) showed the **pest** Decision Tree beats every Random Forest variant (DT CV 0.5751 vs RF 0.527–0.564; RF's high single-split held-out is overfitting), while the **severity** Random Forest wins both held-out (0.682 vs 0.647) and CV (0.6554 vs 0.6437). Therefore: **pest stays Decision Tree, severity is promoted to Random Forest.** The promoted RF is byte-for-byte the compared candidate (`RICE_RF_KWARGS` single-sourced in `train_model.py`, imported by `train_random_forest.py`).

**Files.** `src/train_model.py` (RF import, `RICE_RF_KWARGS`, `_fit_random_forest`, `PEST_ALGORITHM`/`SEVERITY_ALGORITHM`, severity→RF; DT trainer retained), `src/train_random_forest.py` (imports the shared kwargs), `src/evaluate_model.py` (CV now `clone()`s the actual production estimators instead of a hardcoded DT), `app/model_metadata.py` (`_severity_artifact` + `method_pest`/`method_severity`), `templates/predict.html` (dual method rows for a hybrid crop), `static/js/main.js` (2 i18n keys ×2 languages), `app/routes.py` + `app/mlops.py` + `app/model_analysis.py` (truthful fallback/admin labels; audit-pairing string kept byte-identical).

**Only visible change.** The Predict page **Prediction Details → Prediction Method** now reads, for Rice, *Pest Model: Decision Tree / Severity Model: Random Forest* — each name read live from its estimator, never hardcoded. Mango/Eggplant still show a single *Random Forest* line.

**Unchanged.** Dataset schema, `features.csv`, Dataset Management, automatic cleaning, retrain workflow, prediction API, `predictions` history schema (no method column ⇒ old and new rows compatible, no migration), model versioning, weather integration.

**Verified.** Admin retrain (`scripts/run_admin_task.py train_rice`, = the ML Management button) trains the hybrid automatically and archives active `rice_v20260725_031006`; artifacts confirm pest=DecisionTree/severity=RandomForest; `/predict`, `/history`, `/admin/ml`, `/admin/model-understanding` all 200. Full detail: `RICE_RF_PROMOTION_REPORT.md`; developer audit §22.12.

> **⚠ 2026-09-07 update — margin narrowed.** After the Rice dataset was truncated at 2024-12 (2,153 → 1,797 rows; span aligned to the registered weather record and to Mango/Eggplant), the severity RF's CV lead over the Decision Tree fell from **+0.0117 to +0.0027** (DT 0.6500 ± 0.0207 vs RF 0.6527 ± 0.0286), and the **DT is now ahead on held-out accuracy (0.6389 vs 0.6333), precision and F1**. The promotion **stands** and the RF remains deployed; revisiting it is a separate decision, deliberately not taken as part of the dataset cut. Detail: `RICE_RF_PROMOTION_REPORT.md` §2.


## 22. Metadata Consistency Audit + Current Weather Month-Sync (2026-07-25)

Follow-up to the Rice hybrid (pest Decision Tree + severity Random Forest).

**Part A — single source of truth for algorithm labels.** Before, only the Predict
page read the algorithm from the live estimator; every other page hardcoded
"Decision Tree" for Rice, now stale for severity. A new resolver
`model_metadata.track_algorithms(track)` reads the deployed pest+severity
estimators and returns per-sub-model + combined labels (self-invalidating on
retrain). Every dynamic display now consumes it: **Dashboard** metrics table,
**Admin Model Understanding** (overview, why — both rationales composed for the
hybrid, feature-importance per sub-model, insights, switch badge), **ML
Management** (metric labels, readiness label, version badge "Rice (DT + RF)"),
**Prediction Intelligence**, **Research Validation**. Misleading static prose and
its EN+TL i18n mirrors were corrected (About "two Decision Tree classifiers",
hero/architecture lines, the ML-accuracy caveat that mis-attributed severity to a
Decision Tree). Rice now reads everywhere as **Pest = Decision Tree, Severity =
Random Forest**; the crops remain Random Forest.

**Part B — Current Weather workflow.** The Month selector is now the primary
control. Selecting Current Weather (Online), or changing the Month while it is
active, sets the Date to today's day within the selected month (clamped to a valid
day) and auto-fetches; for a **future month** the system does not silently use last
year's data — it explains the "available up to today" limit, keeps the date picker
enabled, and auto-fetches once the user picks a valid past date. Manual editing of
the date and every weather value is preserved; Manual and Historical modes are
unchanged. Client-only change in `static/js/predict_weather.js`; the `/api/weather`
route and providers are untouched.

**Files.** `app/model_metadata.py` (resolver), `app/routes.py`,
`app/model_analysis.py`, `app/mlops.py`, `app/admin.py`,
`app/prediction_analysis.py`, `app/research_analysis.py`; templates
`dashboard.html`, `admin_model_understanding.html`, `admin_ml.html`,
`predict.html`, `about.html`, `index.html`; JS `predict_weather.js`,
`admin_ml.js`, `model_understanding_dashboard.js`, `main.js` (EN+TL i18n).

**Verified.** Every listed page shows the hybrid consistently via the test client;
no misleading Rice-only-DT text remains; Part B date logic unit-tested (Node) for
current/past/future months, day clamping and leap years; all routes 200; all
changed JS pass `node --check`, all changed Python `py_compile`. Developer audit
§22.13.

## 23. Predict — Future-Month Weather Handling Completed (2026-07-26)

Section 22 Part B described the intended future-month behaviour, but it never
actually ran. `syncCurrentToMonth` declared a local `var t = todayParts()` that
shadowed the file's `t()` translation helper, so the future-month branch threw
`TypeError: t is not a function` and stopped before showing anything. In practice,
selecting a month later than the current one displayed **no** warning and left the
previous month's green "Weather loaded" message — and its hidden provenance —
sitting on the form, which is precisely the stale, misleading state the feature
was written to avoid.

**What the page does now** when the selected Month is later than the current month:

1. No weather is fetched.
2. The previous "Weather loaded" message is removed, together with the retrieval
   provenance and snapshot behind it, so nothing stale survives the month change.
3. An amber warning appears directly under the Date / Get Weather controls:
   *"Online weather is only available up to today. Select a valid past date using
   the calendar, or enter the weather values manually."*
4. The date picker and the Get Weather button stay enabled; the stale date value
   is cleared because it belongs to a different month.
5. Picking a valid past date fetches normally and the success message replaces the
   warning.
6. Environmental values already in the form are left alone — they stay editable,
   and a prediction is never blocked.
7. Current and past months behave exactly as before.

Because the provenance is cleared, a prediction submitted from the future-month
state is recorded as **Manual Input** by the existing server-side guard rather
than claiming a retrieval that never happened. Pressing Get Weather now also keeps
the Month and the fetched date in step, so it can no longer load one month's
weather for a different prediction month.

**Files.** `static/js/predict_weather.js`, `static/js/main.js` (EN + TL string).
Presentation only — `/api/weather`, the weather providers, `app/routes.py`, the
`predictions` schema, every model and every dataset are untouched.

**Verified in a real browser** (Chrome, local instance, system date 2026-07-26)
across all four required cases: current month (July → auto-fetch + success), past
month (June → auto-fetch + success), future month (September → zero network calls,
stale success cleared, warning shown, controls enabled), and future month followed
by a valid past date (2025-08-15 → one call, success replaces warning, Month
re-synced, month-to-date rainfall labelled). Tagalog wording checked via the
language toggle; browser console clean where the previous build threw. Developer
audit §22.14.

## 24. ML Management — One Clear Rice Training Workflow (2026-07-26)

Since Rice became a hybrid (pest = Decision Tree, severity = Random Forest), the ML
Management page had been presenting training as if it were several separate jobs. Two
different buttons retrained Rice, and an "Evaluate Rice Models" card sat beside them as
if it were a required follow-up. An administrator had no way to tell whether one click
or three were needed.

**What was actually redundant.** Only the layout. `Train Rice` has always trained both
Rice models and evaluated them in the same run — it calls the training script and the
evaluation script back to back, then archives a version. But the page rendered that one
action twice (once in Training Readiness, once in Pipeline Operations), pointing at the
identical operation, and surrounded it with pipeline steps that read like prerequisites.

**The page now.**

- **Model Training** (was "Training Readiness") — one card per model track, each showing
  its sub-models by name and a single button:
  *Rice Prediction Models · Pest Model — Decision Tree · Severity Model — Random Forest*
  → **[ Train Rice Prediction Models ]**, with the line "Trains both models, re-evaluates
  them, and archives a new version — in one step." A link to Dataset Management completes
  the loop the copy already described. The button turns amber and reads **Retrain** the
  moment its dataset is marked *Ready to Retrain*.
- **Current Model Performance** and **Model Version History** — unchanged, now below the
  action they describe.
- **Advanced / Developer Tools** — collapsed by default, holding EDA, Data Preprocessing,
  Feature Engineering and Evaluate Rice Models, introduced as steps you do *not* need for
  a normal retrain. Feature Engineering keeps its warning that it overwrites the Rice
  training dataset, and the EDA card now points to the interactive Data Understanding
  module for exploration.

Everyday workflow, end to end: **Dataset Management → Replace & Prepare → "Ready to
Retrain" → one button → done.**

**Every algorithm name on the page is now read from the live deployed models** through
the same resolver the Predict page and Dashboard use, including in the version-history
badges. The page had previously contradicted itself there — the server rendered
"Rice (DT + RF)" and the JavaScript replaced it with "Rice (DT)" after any run.

**Nothing was removed or renamed in the backend.** All six pipeline tasks remain
runnable; task labels are untouched (the audit log and Model Understanding match on
those exact strings, so renaming them would silently orphan training history); backups,
failure rollback, version archiving, evaluation, preprocessing and feature engineering
all behave exactly as before. The friendlier wording is display-only.

**Verified in a real browser** (admin, local instance): exactly one training control per
track; six run forms still wired to the live console; a real EDA run produced its console,
step timeline, verified-output chips, pre-run backup chip and 12-chart gallery; the
training-card labels survived the one-second live refresh; a mid-run page refresh
reattached to the running job; and the Tagalog toggle translates the new headings while
leaving the live algorithm names intact.

**One pre-existing defect surfaced and deliberately left alone:** Rice's training-events
timeline in Model Understanding is already empty, because the label rename in §21
(Rice → Random Forest severity) no longer matches the nine historical audit rows written
under the old name. Mango's timeline works, which confirms both the mechanism and the
cause. Fixing it means teaching the matcher about historical label aliases — a separate
change, not folded into this presentation-only pass. Developer audit §22.15.
**Fixed in §25.**

## 25. Model Understanding — Recovering the Rice Training History (2026-07-26)

Rice's *Training History* panel was empty even though Rice had been retrained nine
times. When Rice became a hybrid model (§21), its training task was renamed to
"Train Rice Model (Decision Tree + Random Forest)". The audit log, correctly, keeps
every past run under the name it was actually run with — so the timeline, which looked
for one exact name, matched none of them.

**The fix is a historical alias, not a rewrite.** Not a single audit record was edited,
deleted or migrated; the audit log stays an immutable record of what happened. Model
Understanding now knows that "Train Rice Model (Decision Tree)" was an earlier name for
the same Rice training action, and includes those runs when it reconstructs the
timeline. Any future rename is handled the same way: the old name is appended to the
alias list and the history stays whole.

**What an administrator sees now.** All nine Rice runs — dates, Success/Failed status,
duration, who ran them and the archived version or failure reason — including the
2026-07-17 run that failed output verification and rolled back. Runs recorded under the
earlier name carry a small grey tag showing that name, and the panel's footnote says so
plainly, so nothing implies those runs used today's hybrid architecture. Rice's
*Training duration* on the overview also fills in instead of showing a dash. Mango and
Eggplant are untouched — same two runs, no tag, same wording.

**Nothing else changed.** Current task names, the audit format, version history and the
training workflow are exactly as they were; new runs still log the current name only.
This affects historical lookup and timeline reconstruction, plus the display of what it
recovers. Verified against the live database and through the authenticated pages and
the training-history export (all 200). Developer audit §22.16.

## 26. Dataset & ML Workflow Clarity — "Import Dataset" and a Visible Pipeline (2026-07-27)

Final-polish pass over the two pages an administrator actually works in. No new
capability was added: the same import runs the same checks and the same button
trains the same models. What changed is that the system now *shows* what it does
on its own, in plain words.

**"Import Dataset" replaces "Replace & Prepare Dataset".** The old name described
the implementation; the new one describes the intent. Whether an import creates a
dataset for the first time or replaces an existing one was already detected
automatically — now the confirmation dialog says which case you are in ("Replacing
an existing dataset — 836 records are in use now" or "First import — this dataset
is currently empty"), tells you how many columns the file must have, and lists the
four things that happen automatically once you click. The route, the pipeline, the
flash messages and the audit entries are all unchanged.

**Each dataset card now shows the processing pipeline.** Instead of a status badge
and a row of count chips, the card walks through the real stages with what happened
at each one:

```
✓ Dataset Imported      2 156 rows read from the uploaded CSV
✓ Validation            2 156 of 2 156 rows passed validation
✓ Data Cleaning         3 duplicate rows removed
✓ Feature Engineering   engineered columns and label encoders regenerated
→ Ready to Retrain      this dataset no longer matches the deployed model
```

Every line is read back from the record the import itself wrote — nothing is
estimated, and nothing new is computed. A dataset that has never been imported
through this page says so honestly and previews the stages instead of pretending
they ran. The Weather dataset shows Feature Engineering as *not required* and never
claims a model was trained from it. The last stage is the dataset's live status, so
the same fact is no longer displayed twice on one card.

**A card now admits when its summary is out of date.** If the file changed after
that import — records edited here, or the file rebuilt by the project's data
scripts — the card says the counts describe that import and not the file in use.
The Rice card is the honest example: a July 25 import of 2 156 rows, but the file
in use was rebuilt afterwards and holds 467 records. Previously both numbers sat on
the same card with no explanation.

**Both pages open with the same nine-step map** — Import Dataset → Validation →
Data Cleaning → Feature Engineering → Ready to Retrain → Train Models → Evaluation
→ Version Recorded → Ready for Prediction — with the current phase highlighted and
every step marked either "you choose/click" or "automatic". A panel can read the
whole workflow in one glance, and it makes the central point visually: **an
administrator acts twice; the system does the rest.**

**Fewer, clearer controls.** Each card now offers one primary action (Import
Dataset), then View / Edit Records and Export CSV, then a single contextual
next step that appears only when there is one — "train this model in ML
Management" when the dataset is ready, or "download the rejected rows, fix them and
import again" when an import was refused. The two analysis pages moved into one
quiet "Analyse:" line so they never compete with the workflow. ML Management keeps
its single button per model track from §24.

**Wording consistency.** Algorithm names were removed from the dataset
descriptions (the deployed model is the only source for those, and Rice is now a
hybrid); "re-prepare the dataset" became "import the corrected file" on the
Dataset Intelligence and Data Preparation pages; the record editor no longer refers
to a "Prepare Dataset" step that has no button. English and Filipino were updated
together.

**One honest re-label, not a fix.** The cleaning stage reports "N rows normalised
(spacing, label spelling and number formatting)" rather than "N rows corrected".
The underlying counter is unchanged — it counts any row whose cells cleaning
rewrote, which includes pure number re-formatting, so re-importing an unchanged
file legitimately reports almost every row. The old wording implied errors were
found; the new wording says what was actually measured.

**Filipino parity.** The workflow map, the pipeline stage names, both call-to-action
lines and the whole import dialog now translate, and eighteen labels on ML Management
that had never been translated (the metrics and version-history table headers) were
filled in. Three version-history words are deliberately left in English because the
page script rewrites those cells in English after every run — translating them would
leave the table in two languages mid-run. Live status words (*Ready to Retrain*,
*Current*) stay identical in both languages on purpose, so a panelist reading either
version sees the same vocabulary the ML Management page uses.

**Checked in a real browser** on the running instance, signed in as an administrator,
in both languages. One layout defect was found and fixed there: the nine-step map
wrapped, leaving *Ready for Prediction* alone on a second row. The import dialog was
opened to confirm its wording and its replacement warning ("836 records are in use
now"), then cancelled — **no dataset was imported and no model was retrained.**

**Unchanged:** automatic validation, automatic cleaning, feature engineering,
backups before every change, rejected-row reports, retraining, evaluation, version
history, rollback and audit logging all behave exactly as before. Verified by
running the real import pipeline against sandboxed copies (clean re-import, a dirty
upload with duplicates and invalid rows, a schema mismatch, and a file changed
after import), with the project's own datasets confirmed untouched afterwards.
Developer audit §22.17.

## 27. Dataset Intelligence and Data Understanding — Two Pages, Two Questions (2026-07-27)

The two analysis pages had grown into near-copies. Both counted missing values,
both counted duplicates, both listed limitations, both opened with a near-identical
tile grid, and both reported statistics — one in summary, one in full. A reader had
no way to tell which page to open, and a panel would fairly ask why the system
computes the same thing twice.

Each page now answers exactly one question, and says so in its own heading.

**Dataset Intelligence — "Is this dataset ready for model training?"**

It is the health check an administrator reads before retraining:

1. Overview · 2. Training Readiness · 3. **Validation Status (new)** · 4. Data Quality ·
5. Completeness & Missing Values · 6. Duplicate Records · 7. Temporal & Category
Coverage · 8. Column Dictionary · 9. Data Limitations · 10. Recommended Actions

**Validation Status** is the section that was missing. It states plainly whether the
file passes the rules — "Passing validation: every row in the file on disk satisfies
the same rules the importer enforces" — names the rules actually applied, shows how
many rows were rejected at the last import, and repeats the import pipeline's own
stage results. Those stages come from the same code the Dataset Management cards
use, so the two pages can never contradict each other, and when the file has changed
since the import the section says so rather than presenting stale counts as current.

**Missing values and duplicates now answer "so what?"** Missing values are split
into blanks that block training (a required column — those rows get rejected) and
blanks that are simply expected (an optional column), with the impact spelled out
per column. Duplicates explain the actual cost — repeated rows carry extra weight in
training and can land on both sides of the train/test split, flattering the accuracy
figures — show the matched rows, and give the fix: re-importing de-duplicates
automatically. Both were previously two bare numbers.

**Quick Statistics was deleted.** Six hand-picked averages were a strictly smaller
copy of the full table on the other page.

**Data Understanding (EDA) — "What patterns and relationships exist in this dataset?"**

1. Dataset Snapshot · 2. Descriptive Statistics · 3. Feature Distributions ·
4. Correlation Analysis · 5. Outlier Analysis · 6. Class Distribution ·
7. Seasonal Analysis · 8. Crop-Specific Analysis · 9. Feature Relationships ·
10. Data Leakage Screening · 11. Research Insights

Missing Value Analysis, Duplicate Analysis and Research Limitations were removed as
sections. The first two are health questions and are now answered once, in more
depth, on Dataset Intelligence. The third was split by kind: limits of the *dataset*
(no barangay column, no soil or irrigation data, analytics-only weather) moved to
Dataset Intelligence, while the caveats that qualify how to read *these statistics*
(small sample, class imbalance, synthetic share, association is not causation) now
sit directly under the findings they qualify, as "Caveats for interpretation". The
opening snapshot dropped the tiles that duplicated the health page and gained the
numeric-column count an analysis actually needs.

**Both pages now link to each other** instead of restating each other, in the header,
the advisory line and the closing actions. Nothing was lost: every figure that
existed before is still computed and still displayed — once, on the page whose
question it answers.

**One related overlap left in place, on purpose.** The Data Preparation page also
lists missing values and duplicates per column, but it answers a different question:
how the preparation pipeline *treats* each column (impute, preserve, reject). That
belongs to its own CRISP-DM phase and was left alone; it is documented in the
developer audit so it is not "tidied away" later by mistake.

**Verified** by compiling both engines and all three scripts, exercising all 28 admin
routes and JSON endpoints signed in as an administrator (plus anonymous and staff
access checks), asserting the removed data is genuinely gone from every payload, and
reading both rebuilt pages in a real browser with zero console errors. Developer
audit §22.18.

## 28. Predict — Prediction Review Before Submitting (2026-07-27)

Until now the Predict page sent the request the instant **Generate Prediction** was
clicked. A wrong crop, the wrong month, or a weather value left over from an earlier
fetch only surfaced after a prediction had already been produced and written to
history. A decision-support system should let its user check the request first.

**What the user now sees.** Clicking Generate Prediction opens a compact review
dialog — it fits one laptop screen with no scrolling:

```
Prediction Review
Please confirm your prediction request before continuing.

Crop              Rice
Barangay          Bagumbayan
Prediction Month  August
Season            Wet Season (derived automatically)
Growth Stage      Heading
Weather Source    Manual Input
Weather Date      Manual Input — no source date

ENVIRONMENTAL CONDITIONS
Temperature 30.5°C · Humidity 85% · Rainfall 250 mm · Max Temp 34°C · Min Temp 26°C

INPUT STATUS
✓ All required fields completed
✓ Environmental values are within the expected training ranges

                                        [ Back to Edit ]  [ Generate Prediction ]
```

**Season is derived, not asked for.** It comes from the same wet-season definition
(June–November) the feature pipeline itself uses, so what the dialog shows and what
the model receives cannot disagree.

**Weather Source names where the numbers came from** — Manual Input, Current Weather
(Visual Crossing) or Historical Monthly Reference — together with the effective date
(“August 26, 2026” for a live fetch, “August 2024” for a historical reference). When
a live fetch supplied a month-to-date rainfall total rather than a full month, the
dialog says so, because that materially changes how the figure should be read.

**Input Status is honest and never blocks.** The required-field tick is not a second
validation: the dialog only appears once the browser's own checks have passed, so the
statement is true by construction. The range check compares the entered values against
the same recorded training envelope the system already uses to flag out-of-range inputs
after a prediction — the identical file, labels and units — so the warning before and
the warning after always agree. When something falls outside it, the dialog says which
value and what range the model was trained on, and the Generate Prediction button
stays fully enabled. An unusual scenario remains the user's to run.

**Nothing about the prediction changed.** The dialog only reads the form; it writes to
no field, calls no API, and runs no model. Pressing Generate Prediction submits exactly
the request the page would have submitted before this feature existed — verified by
diffing the rendered form markup, which is byte-for-byte identical, all twenty-one
fields unchanged. If the browser blocks the script or the supporting data is missing,
the page simply submits as it always did; a confirmation step must never be able to
trap someone.

**Verified in a real browser**, in both the in-range and out-of-range cases, including
that Back to Edit returns every field untouched. As agreed, the final Generate
Prediction was **not** pressed during verification, so no prediction was written to the
demo's history — that last click stays with the user. Developer audit §22.19.

## 29. Information Popover System — Contextual Help Everywhere (2026-07-27)

PestDSS uses a lot of vocabulary that is obvious to the people who built it and opaque
to everyone else: model confidence, severity, Decision Tree, precision, correlation,
validation status, class balance. Until now the only explanations lived in the
onboarding modal, and the most common misreading — treating model confidence as the
probability of an outbreak — had nowhere to be corrected at the moment it happens.

**What it does.** Hovering, tabbing to, or tapping a marked term shows a short panel:
what it is, why it matters, and where relevant the symptoms to look for. It appears
only when asked for and disappears when the pointer leaves, so it costs no permanent
screen space. Marked terms carry a faint dotted underline; badges and metric headings
carry a small ⓘ.

**Sixty topics**, covering pests and diseases, risk and severity, confidence, the
prediction method, growth stage and season, weather source, training ranges, data
quality and validation, the EDA statistics, the research metrics, and the history and
versioning fields. Twenty-nine are available in Filipino — every pest and disease plus
every farmer-facing prediction term — matching the agreed split; the administrative
and statistical topics stay English, as those pages already are.

**Nothing is written twice.** A pest popover takes its category and scientific name
from the same taxonomy the models and badges use, so correcting the taxonomy corrects
every popover. The machine-learning definitions are the exact sentences already shown
in Model Understanding, imported rather than re-typed, so the two can never disagree.
Only the plain-language descriptions and symptom lists were newly written, and each
pest panel is labelled *General agronomic reference — not a model output*, so a
definition is never mistaken for a prediction about the reader's own field.

**Adding a topic takes one line.** Explanations live in a single registry file, not in
the pages. A new term needs one entry there and `data-help="its_key"` on the element —
no change to the component. This was proven during testing by adding a throwaway topic,
confirming it was served and rendered, and verifying the component file was untouched.

**Built to stay out of the way.** One popover element is reused for the whole
application rather than one per term; the explanations are fetched once per session and
cached; keyboard users get the same panel on focus, with Escape to close; on a phone it
opens as a bottom sheet instead of a cramped floating box; and if anything fails —
network, an unknown key, a blocked script — the page behaves exactly as it did before.
No prediction logic, model, confidence value, recommendation, database table or
existing API was touched.

**Verified** by compiling everything, asserting that every help key used anywhere
resolves and that every pest the models can predict has an explanation, and checking
the endpoint's authentication and caching. In the browser, the popover was confirmed
working on Dataset Intelligence — and one real bug was found and fixed there: clicking
the ⓘ inside a collapsible section header also toggled the section.

**Not yet verified in a browser:** that fix itself, the mobile bottom sheet, keyboard
Escape, and the Predict, Crop Intelligence and Research Validation marks. The browser
tool reached its usage limit mid-check, so those remain manual. Developer audit §22.20.

### 29a. Verification completed — and three real defects fixed (2026-07-28)

The checks left open above were finished against the running application. They were
worth doing: **three genuine defects surfaced**, all in the popover component itself.
No explanation text, page, route, model or dataset changed.

**The collapse-header fix from 2026-07-27 did not actually work.** Clicking the ⓘ in a
section header still opened *and* toggled the section. The earlier fix assumed Bootstrap
could be beaten by listening earlier on the same element; in fact Bootstrap listens in
the same phase on the same element and loads first, so it always ran first. The
listeners now attach one level higher, where nothing can precede them. Every marked
header on Data Understanding and Dataset Intelligence was then confirmed to explain
itself without opening or closing its section, while clicking the header itself still
works normally.

**Clicking a ⓘ never opened it — which would have made the feature unusable on a
phone.** Clicking focused the mark, the focus opened the panel, and the click that
followed immediately closed it again, so nothing appeared to happen. On a desktop this
was hidden by hover; on a touch screen, where tapping is the only way in, the help
would simply not have worked. Focus now opens the panel only for genuine keyboard
navigation, leaving tap and click to open it.

**No ⓘ could be reached by keyboard.** The marks were only added to the tab order once
a mouse had touched them, so a keyboard-only user could never reach a single one — the
keyboard support described above existed but was unreachable. Every mark is now in the
tab order as soon as it appears, including the many that are drawn from data after the
page loads.

**Everything else behaved correctly** and is now confirmed on the live app: hover,
click, keyboard focus, Escape, clicking away, the panel flipping above the term near the
bottom of the screen and staying inside the window at the edges, the phone bottom sheet
and its backdrop, and the Filipino wording. Checked across Predict, Dashboard, History,
Dataset Intelligence, Data Understanding and Crop Intelligence, with **no console
errors** and all pages loading normally. Trends & Forecast has no marked terms — it was
never included, and none were added here. **No prediction and no training run was
carried out during verification.** Developer audit §22.21.

---

## 30. Thesis Chapter — Prototype System / Dashboard Development (2026-07-29)

**What this was.** The thesis requires a "Prototype System / Dashboard Development" section
covering eight items from the instructor's slides: the database schema and its purpose, a
schema diagram, a description of every major table, table relationships and how they support
the workflow, a data dictionary, system features, development tools, and how the
machine-learning models are integrated.

The work was **documentation-first and audit-driven**. Nothing was written from assumption.
The schema was read out of the live `predictions.db` with `sqlite_master` and `PRAGMA`; the
deployed algorithms were read out of the actual `.pkl` estimator objects rather than from
comments; every feature was verified against its route and template before being listed; and
every library version was read from the running interpreter.

### 30.1 What was created

| File | Contents |
|---|---|
| `docs/thesis_training/10_Prototype_System_Dashboard_Development.md` | Part 10 — the umbrella chapter answering all eight slide items |
| `docs/thesis_training/11_Database_Schema.md` | Part 11 — engine, purpose, migrations, all four tables, relationships, constraints, what is deliberately not a table |
| `docs/thesis_training/12_Data_Dictionary_Main.md` | Part 12 — the selective main-chapter dictionary |
| `docs/thesis_training/13_System_Features.md` | Part 13 — verified feature inventory with code evidence |
| `docs/thesis_training/14_Development_Tools.md` | Part 14 — verified tool inventory, each with its role in PestDSS |
| `docs/thesis_training/15_Machine_Learning_Integration.md` | Part 15 — all 21 integration stages traced to code |
| `docs/thesis_training/appendix/Full_Data_Dictionary.md` | Every DB field, the four CSV column contracts, the artifact registry |
| `docs/thesis_training/diagrams/database_schema.mmd` + `_full.mmd` | Mermaid ER diagrams (thesis + appendix) |
| `docs/thesis_training/diagrams/ml_integration_workflow.mmd` | Mermaid ML workflow |
| `docs/thesis_training/diagrams/*.dot`, `*.png`, `*.svg` | Graphviz rendering companions and print-ready output |
| `docs/thesis_training/diagrams/README.md` | Which format is authoritative and how to re-render |

### 30.2 What the audit established

**Database engine: SQLite 3**, one file, stdlib `sqlite3`, no ORM, **no MySQL**. Four
application tables — `predictions` (26 columns), `users` (7), `audit_log` (7),
`model_versions` (9) — plus SQLite's internal `sqlite_sequence`.

**Zero foreign keys and zero `CREATE INDEX` statements** exist in the project. The only index
is the implicit one enforcing `users.username UNIQUE`. All four relationships are logical
references carried by username or track. The diagrams draw them dashed and labelled
accordingly, so no relationship is presented as enforced when it is not.

**Deployed models, read from the estimator objects:** rice pest = `DecisionTreeClassifier`,
rice severity = `RandomForestClassifier`, mango and eggplant = `CalibratedClassifierCV`
wrapping a `RandomForestClassifier` for both targets.

**Documented as files, never as tables:** the four managed CSV datasets, all `.pkl` models,
all `.json` metric reports, dataset state files, training logs, backups, and report exports.
No fictional table (`Weather_Data`, `Historical_Data`, `Model_Metadata`, `Prediction_Results`)
appears anywhere in the new documentation.

### 30.3 Corrections applied

Three defects were found and fixed; each was approved before implementation.

1. **`models/training_ranges.json` was stale for rice.** It recorded a 467-row envelope while
   the deployed rice models were trained on 2,153 rows, so the out-of-distribution warning was
   checking a narrower range than the model actually knows. **Gated on a fingerprint check
   first**: the current rice dataset fingerprint (`7a55c2bd5e864cf6`) was confirmed identical
   to the one recorded on the active rice model version, proving the deployed model still
   matches the dataset. Only then was `src/build_training_ranges.py` re-run. It wrote exactly
   one file. Verified afterwards: all 18 `.pkl` files retain their original timestamps, all
   four table row counts unchanged, no new audit row, mango and eggplant envelopes
   byte-identical.

2. **`src/predict.py` displayed an unsupported statistic.** The rice explanation told users
   humidity carried "a feature importance weight of ~38% in the ML model". The deployed pest
   tree actually ranks `temp_range` 0.399, `tempmax` 0.270, `Month` 0.137 — humidity is
   **0.049**. The figure was removed from the user-visible text and from two stale code
   comments; the agronomic sentence was retained, and a note added directing maintainers to
   read live importances from `models/evaluation_results.json`. **No model, threshold, branch
   or output value changed.**

3. **`05_Backend_Architecture.md` §5 was out of date.** It omitted all 11 weather-provenance
   columns and quoted frozen row counts. The provenance columns were added, and every frozen
   count was replaced with the introspection command that produces the current value, with the
   audit-date figure kept only as a parenthetical reference.

### 30.4 Integration into the existing documentation set

- `05_Backend_Architecture.md` §5 — corrected, and now points to Part 11 as authoritative.
- `08_CRISP_DM_Alignment.md` — Modeling and Deployment phases cross-link Part 15.
- `09_Thesis_Defense_Guide.md` — new §14 with defensible answers to all eight slide questions,
  plus two anticipated follow-ups ("why a Decision Tree when the forest scored higher?" and
  "isn't 59% too low?").

### 30.5 Flagged for manual review, not changed

`09_Thesis_Defense_Guide.md` §3 and §13 (the printed cue card) contain figures that have
drifted from the live system — rice pest quoted as 57.1% against a live 59.5%, severity 70.1%
against 68.2%, plus stale prediction, audit, version and route counts. These were **not
edited**: they are numbers the candidate has memorised, and silently changing them would be
worse than flagging them. A prominent warning table was added at the top of the new §14 listing
each stale figure against its live value and its source.

Separately, `03_Administrator_Role.md:209` quotes the same stale accuracy pair and should be
reviewed alongside them.

### 30.6 Verification

`src/predict.py` compiles. All 61 routes enumerate. Every documented table and field name was
diffed against the live database. Both Graphviz diagrams render without warnings. The new
documents were scanned for credentials, hashes and key-shaped literals — none present. Table
row counts were recorded before and after the entire session and are unchanged:
`users` 2, `predictions` 113, `model_versions` 13, `audit_log` 321, with `max(audit_log.id)`
still 321.

**No prediction was created, no training was run, and no database record was altered at any
point.** A timestamped checkpoint of all eight pre-existing files that would be modified was
taken before any edit, with SHA-256 manifest, at `backups/docs_checkpoint_20260729_004013/`.

Developer audit SECTION 23.

---

## 31. Trends & Forecast — Approved vs Exploratory Scope Separation (2026-07-30)

### 31.1 Problem

`/analytics` presented two fundamentally different things in one visual flow: the
administrator-approved, backtested, **versioned** crop-level forecast (`forecast_versions` →
`app/forecast_active.get_active_package`) and an **exploratory** Linear-Regression / SARIMA
projection recomputed live from whatever the main filters happened to be
(`src/analytics.build_forecast_modules`). Three concrete defects followed:

1. **The empty approved section.** With no active version — the state of the live database —
   `renderForecastPackage` hid `#fcpkg-wrap` and left a single grey one-line alert beneath a
   full heading, subtitle, rule and disclaimer. It read as a load failure rather than "no
   administrator has activated a version yet".
2. **Silent Rice coercion.** `analytics_dashboard.js:705` read
   `var crop = (f.crop && f.crop !== 'All') ? f.crop : 'Rice';`. With Crop = "All Crops" the ML
   Risk Outlook, the ML Outlook and both exploratory projections presented **Rice** results with
   no disclosure — exactly the silent scope substitution the rest of the page avoids.
3. **A pest filter destroyed the approved forecast.** `app/routes.py:1603` fetched the package
   only when `pest in ('All','',None)`, so selecting "Brown Planthopper" removed the only
   backtested output on the page instead of keeping it and labelling it crop-level.

### 31.2 What changed

**`app/forecast_active.py`** — additive, read-only. New `comparison_summary(horizon=12)` plus
helpers `_num` and `_horizon_window`. It composes the existing `get_active_package(crop, horizon)`
per crop and projects out the comparison-card fields. Every number is read straight from the
stored artifact or is an exact sum of stored values — no new statistic is computed. The likely
range prefers the artifact's own annual rollup (built by `forecasting.annual_rollup` via
quadrature of the monthly standard errors); only when a 12-month window straddles two calendar
years does it sum the stored bounds, and it then says so in `range_basis`. `get_active_package`
and `active_summary` are untouched.

**`app/routes.py`** — `api_crop_modules` now has two explicit scope modes.
`crop` defaults to `All` and an unknown crop falls back to `All`, never to Rice.
`crop == 'All'` computes **nothing** crop-specific — no `build_forecast_modules`, no
`_build_risk_outlook` — and returns `scope_mode: 'all_crops'`, `requires_crop: True` on both
blocks, and `comparison`. A specific crop always fetches the package, plus
`package_scope: 'crop_level'`, `package_scope_label`, `pest_filter_active` and `package_state`.
In `analytics_view`, the two dead calls that resolved `forecast_package` for a hardcoded 'Rice'
and `active_summary()` were removed: grep confirmed no template referenced either, so they were
a wasted SELECT and JSON parse on every page load.

**`templates/analytics.html`** — jump nav relabelled to Records / Historical Patterns / ML
Outlook / Approved Projection / Exploratory Projection / Notes, with `t-ml` moved off the group
banner onto the ML Outlook card and `#t-forecast` renamed `#t-exploratory`. The near-duplicate
"How to read the seasonal outlook below" block was deleted and its unique content folded into a
collapsible **Full note** under a new always-visible **"What is being projected?"** explanation.
The exploratory section is retitled **Exploratory Filtered Projection**; the approved section
keeps **Statistical Activity Projection** with the administrator-approved subtitle. The scope /
consent panel moved into the exploratory section where it belongs. New: `#fcpkg-empty` status
card, `#fcpkg-compare` comparison block, `#fcpkg-scope-note` crop-level disclosure, and a
`crop_required()` Jinja macro so the "Select a crop" wording is byte-identical everywhere.

**`static/js/analytics_dashboard.js`** — the All→Rice coercion is gone from both
`maybeFetchCropModules` and `runMLOutlook`. New `renderAllCropsScope`, `renderComparisonCards`,
`setCropScopeVisibility`, `selectCrop`, `scrollToSection`, `flushPendingScroll`, `metricNum` and
`escKeepStrong`. The consent gate keeps its existing explicit-confirmation flow and is only
relabelled: "Insufficient monthly history for this outbreak-specific projection." and
"Use *Crop* Crop-Level Forecast".

### 31.3 Three display bugs found and fixed during browser verification

These were found by inspecting the rendered page, not by reading code:

- **MASE was rounded to a whole number.** The comparison card formatted the primary metric with
  `fcNum`, which does `Math.round`. Rice MASE 0.747 displayed as **1** — reading as "no better
  than the seasonal-naive baseline" when the forecast is in fact 25% better than it. Added
  `metricNum` (3 dp) and used it for every error metric.
- **Interval coverage was shown 100× too small.** `coverage80`/`coverage95` are stored as 0–1
  fractions by `forecasting.fold_metrics`; printing them raw gave "0.8%" instead of "82.5%".
- **A late layout shift defeated the smooth scroll.** "View Details" scrolled ~1111 px past the
  target because Chart.js sizes its canvases after the markup lands, changing the height of
  everything above it. `flushPendingScroll` now scrolls after two animation frames and
  re-asserts 500 ms later.

Also fixed while there: `renderForecastPackage` wrote to `fcpkg-disclaimer-text`, an element that
has never existed, so any server-supplied disclaimer was silently discarded — that dead call was
removed. And the supporting metrics the specification requires (MAE, RMSE, sMAPE, 80%/95%
interval coverage) were absent from the active-version strip and have been added.

### 31.4 A security detail worth recording

The scope-fallback reason built by `analytics.build_forecast_modules` contains deliberate
`<strong>` emphasis **and** interpolates the `pest` query argument, which is attacker-controllable
through a crafted URL. The original code inserted it into `innerHTML` unescaped. It is now escaped
in full by `escKeepStrong`, which restores only that one known tag (and collapses the
double-encoding of the backend's pre-encoded `&amp;`), so emphasis survives and injected markup
does not.

### 31.5 Verification

Sandbox lifecycle and isolated-browser UI **verified**; live activation **pending manual
administrator action** — see developer audit SECTION 25 for the full evidence, the exact sandbox
paths, and the live activation runbook. `177 passed` on the full suite; zero VS Code diagnostics;
zero browser console messages across all four crop scopes plus an export.

**The live database and `models/versions/` were not modified: `forecast_versions` still holds 0
rows and 0 forecast audit rows, and only the pre-existing classifier version folders remain.**

> **Clarification added 2026-08-10 (does not amend the statement above).** The paragraph above
> records the state **at the time of the Section 31 work** and remains accurate as that record.
> Since then an administrator has used the lifecycle for real. The live `forecast_versions`
> table now holds **4 rows**: **Rice** and **Mango** each have an **active approved** forecast
> (`forecast_rice_v20260730_231850` and `forecast_mango_v20260803_230818`); **Eggplant** has
> none. A **clean clone from GitHub still starts with no active forecast registry at all**,
> because `predictions.db` — and with it `forecast_versions`, the only place approval and
> activation are recorded — is intentionally excluded from the repository; the committed
> `models/versions/forecast_*` packages are reproducibility artifacts, not activations.
> Current live figures: `CURRENT_PROJECT_MANIFEST.md` §1.3–§1.4.

Developer audit SECTION 25.

---

## 32. Trends & Forecast — Exploratory Forecast Horizon (2026-08-03)

### 32.1 Problem

Section 31 split `/analytics` into an **approved** projection (versioned, backtested, crop-level)
and an **Exploratory Filtered Projection** driven by the page filters. The split was right; the
horizons were not.

The exploratory window came from `src/analytics._forecast_window`, which only ever ran in
*calendar* mode: continue from the last historical month through December of
`max(min_end_year, first_forecast_year + 5 - 1)`. With history ending Dec 2026 that is **Jan 2027
→ Dec 2031 — 60 months, every time, with no control over it**. The section opened on five yearly
summary cards (2027 … 2031) sitting directly beneath an approved package whose own default view is
12 months.

The practical effect was the opposite of the intent: the **longer and more authoritative-looking**
output on the page was the *unapproved* one, so an exploratory five-year run could easily be read
as the approved forecast. The approved section's `#fcpkg-horizon` control did not help — it slices
the stored approved artifact via `forecast_active._slice` and never reached
`build_forecast_modules`.

### 32.2 What changed

**A selectable exploratory horizon, defaulting to the shortest view.** Four options, inside the
exploratory section and above both tabs so it plainly governs them:

| Option | Label |
| --- | --- |
| 12 months | Operational — **the default** |
| 24 months | Extended |
| 36 months | Advanced |
| 60 months | Research demonstration |

`src/analytics.py` gained `EXPLORATORY_HORIZONS`, `DEFAULT_EXPLORATORY_HORIZON = 12` and
`clean_exploratory_horizon()`, the single place a horizon is validated: anything outside the four
allowed values becomes 12, never 60. `_forecast_window` now takes `horizon_months` and returns
exactly that many months from the first forecast month; without it the previous calendar mode is
unchanged, so `build_all` and every other caller are unaffected. `build_forecast_modules` accepts
and reports the horizon.

**Neither horizon is copied into the other.** `/api/analytics/crop-modules` now reads two
independent arguments: `horizon` (which slice of the approved package to display) and
`exp_horizon` (how far the exploratory projection runs). Selecting a 60-month approved view leaves
the exploratory projection at 12, and a 60-month exploratory view leaves the approved package
byte-identical. Both directions are pinned by tests.

**Everything downstream follows the horizon automatically.** The two forecasting functions were
not modified: both already take their length from the forecast window, so the chart, the monthly
table, the `periods` pill, the interval bounds and the yearly roll-up all shorten together and
cannot disagree. At 12 months that is 12 table rows, one yearly card, and a chart that stops at
Dec 2027.

**Both sections stay explicitly labelled.** The approved subtitle keeps *"Administrator-approved
crop-level projection…"*. The exploratory subtitle now opens with *"Exploratory filtered
projection — not an approved forecast version."* The new panel carries the permanent note *"This
horizon applies only to the exploratory filtered projection. The administrator-approved forecast
above uses its own versioned forecast package,"* and, for 24/36/60 only, *"Longer projections carry
greater uncertainty. The 60-month view is intended for research demonstration and long-range
pattern exploration."*

**The horizon resets to 12 on every page open, and survives a tab switch.** The selector is a
plain in-memory variable — nothing is written to `localStorage` or `sessionStorage`, and
`ui_common.js` persists collapse state only. Because browsers restore `<select>` values on reload
and on back-forward navigation, the control also carries `autocomplete="off"` and the JS re-asserts
12 on `DOMContentLoaded` before the first fetch. Preservation across the two tabs needed no code:
they are panes of one card rendered from one response, so switching them toggles visibility and
nothing else.

One display change went with it: the Seasonal Projection tab's yearly cards were previously
filtered to the hardcoded 2026–2028 "key years", which at a 60-month horizon showed 2 cards for a
5-year window. They now cover the selected horizon in full, like the Trend Direction tab already
did; key years keep their red badge.

### 32.3 What was deliberately not touched

Candidate forecasting methods, the active forecast version, backtesting metrics, the datasets and
the approval lifecycle are all unchanged — `app/forecasting.py` and `app/forecast_ops.py` were not
modified, and no version was created, approved, activated or deactivated.

### 32.4 Verification

`177 passed` on the existing suite, plus a new `tests/test_exploratory_horizon.py` — **45 passed**
— asserting that 12/24/36/60 produce exactly 12/24/36/60 projected points in *both* modules and in
the labels that feed the monthly table; that an absent or unusable horizon falls back to 12 and
never to 60; that the whole approved package dict is identical across all four exploratory
horizons; that neither horizon leaks into the other; and that the crop filter, the pest filter and
the broaden-consent gate still behave at every horizon.

Also verified: `node --check` clean on the dashboard script, `/analytics` 200 with all four option
labels and both required explanation sentences present in the rendered HTML, and a direct engine
run confirming the windows Jan 2027→Dec 2027 / Dec 2028 / Dec 2029 / Dec 2031.

**No live artifact was modified and no browser session was driven** — `models/versions/` and the
live `predictions.db` are untouched. The seven manual UI checks are listed in developer audit
section 26.6.

Developer audit SECTION 26.

---

## 33. Pre-Publication Security Hardening — Removing Credential Fallbacks (2026-08-03)

**Why.** The project was being prepared for its first public Git commit. Two convenience
fallbacks that were harmless in a private folder become genuine vulnerabilities the moment
the source is published: a fixed Flask `secret_key` lets anyone forge a session cookie
against a deployment that never overrode it, and a fixed first-administrator password is
simply the admin password of every installation that never set the variable.

**What was removed.** Both literals, entirely. `app/__init__.py` no longer contains any
credential value.

**Session key.** `PESTDSS_SECRET_KEY` is used when set. When it is not, the application
generates a cryptographically random key with `secrets.token_hex(32)` for that process
only. This is secure — but it means sessions do not survive a restart, so persistent
deployments must set the variable. The key is never logged or rendered; only its *source*
(`'environment'` or `'ephemeral'`) is recorded in `app.config`, which is what lets the
System Excellence page report configuration honestly without ever touching the value.
That page previously showed **Passed** whenever a key existed at all; it now shows Passed
only for an environment-configured key and a **Warning** for an ephemeral one.

**First administrator.** The seed is unchanged in spirit — `_init_db()` still guarantees at
least one active administrator — but the password now comes from `PESTDSS_ADMIN_PASSWORD`
with no default, read at seed time rather than at import time. If a first administrator
must be created and the variable is absent, startup stops with an explanatory error naming
the variable. Crucially, **this only ever applies to a database with zero active
administrators**: an existing installation continues to boot with no environment set.

**The lockout hazard this created, and how it is closed.** `_init_db()` is also called by
the backup-restore route, *after* the uploaded database has already replaced the live one,
and that route caught only `OSError`. A seed failure would therefore have produced a 500
with the database already swapped and nobody able to log in — the exact outcome the
self-healing seed was designed to prevent. Two layers now stand in the way. Before the
swap, the staged upload is inspected: if it has no active administrator and no seed
password is available, the restore is refused outright and the live database is never
touched. After the swap, the failure path restores the `pre_restore` snapshot the route
already takes, verifies it, audits the attempt, and shows a plain message. The original
guarantee is preserved; it is now enforced by refusing an unsafe restore instead of by a
published password.

**Test harness.** `tests/conftest.py` and `scripts/sandbox_analytics_demo.py` both create
empty databases and therefore both trigger first-admin seeding. Each now supplies its own
throwaway `PESTDSS_ADMIN_PASSWORD` before the application is imported, so the suite no
longer depends on — or reveals — a production credential. A new `tests/test_security_config.py`
covers seeding, key generation and every branch of the restore safety logic.

**Documentation.** A new `README.md` carries setup and environment-variable instructions,
and `.env.example` documents the variable names with placeholders. Both state plainly that
**this project does not use `python-dotenv` and does not load a `.env` file** — the
variables must be set in the shell. Stale "falls back to a built-in default" claims were
corrected across the thesis training docs and the project manifest.

**Scope discipline.** Configuration and initialisation only. No model was trained, no
forecast backtest was run, no version was activated or restored, `predictions.db` was not
modified, and forecast runtime behaviour is unchanged. The README also corrects an earlier
overstatement: the committed `models/versions/forecast_<track>_v*` packages — Rice, Mango
and any future track — are reproducibility artifacts, and a clean clone considers **none
of them active**, because `app/forecast_active.py` requires an active approved row in
`forecast_versions`, which lives in the intentionally excluded database.

Developer audit SECTION 27.

---

## 34. Autonomy Hardening — Phase 1: Dataset, Cache and Rice Safety (2026-08-11)

### Why

The panel requirement is that normal operation happens **inside PestDSS**, with
Git/GitHub reserved for developer backup. A read-only audit of the live code
found the system was already close to that — dataset validation, cleaning,
backup, atomic write, verification, fingerprinting, audit logging, one-click
retraining and the four-stage forecast lifecycle all work without a terminal —
but three gaps still forced an administrator (or a developer) out of the app.
Phase 1 removes those three. Nothing about classification, forecasting, dataset
schemas or the database was otherwise changed.

### What an administrator sees now

**1. Changes take effect immediately, everywhere.**
Previously, importing or editing a dataset refreshed the public pages but left
**Forecast Model Management** showing the old month counts, provenance and
readiness numbers until Flask was restarted. The cause was subtle: `analytics.py`
is loaded under two different module names (`analytics` and `src.analytics`) and
therefore exists as two objects with two separate caches — only one was being
cleared. A new `app/cache_invalidation.py` clears every loaded copy. **No restart
is required after any dataset change.**

**2. Editing a dataset can no longer disturb the deployed model.**
Preparing a Rice dataset used to regenerate the pest label artifacts
(`pest_categories.pkl`, `pest_label_map.pkl`) that the **currently deployed**
classifier uses to turn a prediction into a pest name. If an imported Rice CSV
had a different set of pests, `/predict` could confidently report the **wrong
pest** until the next retrain. That boundary is now enforced:

* **Dataset import/edit** validates, cleans, derives its columns, writes the
  prepared dataset, and marks the model *Needs Retraining* — and touches nothing
  in `models/`.
* **Training** produces the label artifacts alongside the model they belong to,
  so a model and its labels are always consistent.
* `pest_label` is still present in the prepared CSV, derived by a fixed
  deterministic rule (the file's own pest names, alphabetical, numbered from 0) —
  verified to reproduce the existing mapping exactly, so live data is unaffected.

The deployed model and its label mapping now stay internally consistent until a
verified replacement is trained and in place. The pest taxonomy and prediction
semantics are unchanged.

**3. A rejected upload no longer looks like a broken dataset.**
Importing a bad CSV never modifies the dataset in use — but the card used to show
**Validation Failed** afterwards, indefinitely, implying the live data was
corrupt. Those are now two separate statements:

* *"Last import attempt failed"* — a warning banner naming the reason, with the
  rejected-rows report still downloadable, stating plainly that the dataset in use
  was not modified and remains valid.
* *"Validation Failed"* — reserved for the case where the file **actually in use**
  is missing, unreadable, off-contract or empty.

Real problems are still reported: a genuinely broken active dataset still reads
Validation Failed. The banner clears on the next successful change, and the
rejection history (summary, rejected-rows CSV, audit log) is fully preserved.

**4. No screen tells anyone to open a terminal.**
Messages such as *"Please run run_pipeline.py first"* now read *"Rice model
artifacts are unavailable. Go to Admin → ML Management and train the Rice
model."* This covers the `/predict` page, the Trends & Forecast empty state, and
the prediction and pipeline exception messages that surface in the ML Management
console. The About page keeps its CRISP-DM architecture table — naming a module
and describing its role is documentation the panel expects, not an instruction to
run anything. Developer scripts still exist and were not removed.

**5. Status language is unchanged — and still deliberate.**
After a crop dataset change the classifier reads **Needs Retraining** and the
forecast reads **Needs Revalidation**, both immediately and without a restart.
Nothing retrains or backtests itself; those remain administrator actions, and a
regression test asserts both job slots stay idle after an import.

### Safety

Everything was developed and tested against sandbox copies. Verified by a 50-file
SHA-256 snapshot taken before the work and re-checked after the full test run:
every model artifact, every dataset and `predictions.db` are **byte-identical**.
No model was retrained, no classifier or forecast was activated, no forecast was
run, and nothing was committed or pushed. The live Rice, Mango and Eggplant
classifiers and the live Rice and Mango forecasts are exactly as they were.

`pytest tests/ -q` → **261 passed** (24 new Phase 1 tests + 237 pre-existing
dataset, forecast-lifecycle, RBAC and security tests). All admin and public routes
render 200; zero editor diagnostics.

### Still outstanding (Phase 2 candidates)

Rolling a trained classifier back to an archived version is still the one
operation with no in-app route; `weather_data.csv` and the raw pest source are
still not managed datasets; the deployed crops model still carries no dataset
fingerprint (one in-app retrain fixes it); Mango and Eggplant can only be trained
together; and Eggplant has no approved forecast yet, though it is backtest-ready.

Full detail: `AUTH_RBAC_DEVELOPER_AUDIT.md` SECTION 28.

---

## 35. Autonomy Hardening — Phase 2: In-App Classifier Version Restore (2026-08-13)

### Why

Phase 1 ended with one gap named first among those still outstanding: *"Rolling a
trained classifier back to an archived version is still the one operation with no
in-app route."* Every successful training run already saved a complete copy of the
model it replaced, but getting one of those copies back into service meant opening
a terminal, hand-copying `.pkl` files and restarting Flask — and even then the
version history would still claim the newer model was the deployed one. For a
system whose whole premise is that normal operation happens inside PestDSS, that
was the last routine task that pushed an administrator out of the application.

Phase 2 closes it. Implementation was interrupted part-way by an unplanned power
cut; the surviving work was audited file by file and completed rather than
restarted.

### What an administrator sees now

**Model Version History gained an Action column.** Each row already showed the
version, which models it covers, when it was trained, by whom and its key
accuracy figures. It now also shows whether that version was trained on the
dataset as it stands today, and offers a **Restore Version** button.

* The currently deployed version is marked **Active / Deployed** and has no
  button — there is nothing to restore.
* Any older version with a complete archive gets **Restore Version**.
* A version whose archive is incomplete shows a greyed-out **Unavailable** with
  the reason on hover. It is refused *before* anything is touched, so a damaged
  archive can never half-replace a working model.

Clicking Restore asks for confirmation in the agreed words — *"Restore this
classifier version? The currently deployed classifier will be replaced by this
archived version. The existing version remains archived and can be restored again
later."* — and, when relevant, adds a note that the version was trained on an
earlier dataset, or that no dataset fingerprint was recorded for it.

**The restored model is live immediately.** No terminal, no file copying, no
Flask restart. The next prediction uses it.

**Restoring is not destructive.** The version being replaced stays archived and
can be restored again. Restoring is not retraining: no dataset is read and no
model is fitted, so the metrics shown for a restored version are the ones it was
originally evaluated with.

### Honesty about the dataset

Each version carries a fingerprint of the dataset it was trained on. The badge
says one of three things, and never guesses:

| | |
|---|---|
| **Current Dataset** | trained on the dataset exactly as it stands today |
| **Dataset Changed — Retraining Recommended** | the dataset has moved on since |
| **Dataset Match Unverified** | no fingerprint was recorded (every version from before fingerprinting existed) |

A stale-dataset version can still be restored — that is a legitimate
administrator decision — but it is never presented as a match, and the recorded
fingerprint is treated as history and never rewritten.

### Older Rice versions still work

Rice versions archived before this release do not contain the small
`pest_label_map.pkl` metadata file, because archives did not include it yet.
Those versions remain fully restorable. Where the file can be rebuilt *exactly*
from the restored version's own pest list — which it can, because the two were
always generated from one another by a fixed rule — it is rebuilt and the rebuild
is disclosed. Where it cannot, the version is still restored and the page states
plainly: *"Legacy version — label-map metadata unavailable/unverified."* The
current dataset is never used for this: doing so would renumber an old model's
classes against a vocabulary it was never trained on. From now on, every new Rice
archive stores the file alongside the pest list, and a restore checks the two
agree.

### Nothing can be left half-restored

Before any file is replaced, the archive is checked in full and the currently
deployed files are copied aside. Files are then swapped in one at a time, each
verified by checksum against the archive and loaded to prove it actually works.
The version-history pointer is moved in a single database transaction that
refuses to commit unless exactly one version is left marked active for that
track.

If anything fails at any point — a bad copy, an unreadable model, a database
error — the previous files are put back, the previous active version stays
active, caches are cleared and the administrator gets a clear message saying so.
The forecast lifecycle is a separate subsystem and is never touched.

Restoring requires administrator sign-in, is CSRF-protected, is refused while a
training run is in progress, and records **Classifier Restore Started /
Succeeded / Failed** in the audit log.

### Safety

Everything was developed and tested against sandbox copies of the model
directory and a throw-away database. **No restore was ever performed against the
live classifier.** Verified by a 128-file SHA-256 snapshot taken before the work
and re-checked after the full test run: every model artifact, every dataset and
`predictions.db` are **byte-identical**. No model was retrained, no forecast was
run or activated, and nothing was committed or pushed.

`pytest tests/ -q` → **301 passed** (40 new Phase 2 tests + 261 pre-existing).
Zero editor diagnostics.

### Still outstanding

`weather_data.csv`, the raw pest source and `merged_data.csv` are still not
managed datasets; the deployed crops model still carries no dataset fingerprint
(one in-app retrain fixes it); Mango and Eggplant can only be trained together;
Eggplant has no approved forecast yet; and archived versions cannot yet be pruned
from the UI.

Full detail: `AUTH_RBAC_DEVELOPER_AUDIT.md` SECTION 29.

## Post-Phase-2 Current State Update — 2026-08-15

The preceding Phase 2 account is preserved as implementation history. The live
read-only registry now includes an approved, active Eggplant forecast
(`forecast_eggplant_v20260813_162828`), so the earlier statement that Eggplant
had no approved forecast is no longer a current-state claim. Rice, Mango, and
Eggplant each have one active approved forecast; Rice currently needs
revalidation after its managed dataset changed.

The classifier registry currently has one active Rice row and one active shared
`crops` row. The active Rice fingerprint matches the managed Rice dataset. The
legacy `crops` rows have no stored dataset fingerprint and therefore remain
**Unverified**, never a confirmed dataset match. Current counts and architecture
belong to `CURRENT_PROJECT_MANIFEST.md`; historical metrics and implementation
evidence above remain unchanged.

---

## 36. Crop Intelligence — Dataset-Absence Honesty (2026-09-06)

**What was wrong.** Removing a managed dataset left `/crop-intelligence`
structurally sound — HTTP 200, no crash — but factually wrong. Computed values
degrade on their own, because `analytics.build_crop_records()` skips a CSV path
that does not exist. The prose around those values was hardcoded and degraded
with it. A reader saw "—" in every *Most Active Pest*, *Most Active Disease*,
*Peak Months* and *Dominant Season* tile with the subtitle "Observation
dataset", and could not tell whether that meant no data ever existed, the
dataset was removed, or nothing was active. Worse, §05 Data Transparency — the
page's own honesty section — still said the Project Observation Dataset
"**Drives** Most Active Pests/Diseases, the monthly occurrence calendar, and the
answer strips", in the present tense, about files that were gone.

**What changed.** Presentation only. The route now computes, per crop, whether
that crop's observation dataset is actually on disk, and both the Jinja prose
and the client-side tiles are driven from that one fact — so the sentences and
the numbers cannot disagree. Presence is read through `mlops.dataset_state`,
the same probe ML Management and Predict use; the removed-vs-unavailable
distinction is read through `datasets.dataset_status`, reusing the `Removed`
state rather than inventing a second vocabulary. Tiles now read
"Dataset removed", the header stat counts only surviving crops and names the
absent ones, each section description drops the clauses that depend on the
missing dataset, and §05 replaces its present-tense bullets with an absence
alert plus a past-tense restatement.

**Weather.** This page does not read the weather dataset at all. §01 Shared
Climate Intelligence is built from `PAGASA_MONTHLY`, a hardcoded literal of
PAGASA CLIMAP normals; the government outbreak records are a literal too.
Confirmed by rendering with the weather dataset absent — that section is
byte-identical. Nothing was changed, because nothing on the page depends on it.

**Not changed.** No forecast maths, no retraining, no pipeline run, no model or
dataset touched, no route contract or schema change, no existing test edited.
With all four datasets present the page is **identical** to before.

**Verified.** Three states rendered in a real browser against a fully sandboxed
app (dataset paths, state directory, backup root and database all redirected to
temp copies; removals recorded the way the admin UI records them; only GETs, and
mutating URLs aborted at the network layer): all present, Rice only removed, all
removed. Baseline unchanged; Rice-only removal leaves Mango and Eggplant intact;
no sentence in the all-removed render asserts data that is absent. Full suite
**311 passed**; live CSVs byte-identical before and after.

Details, including the survey of the same problem on other pages, are in
`AUTH_RBAC_DEVELOPER_AUDIT.md` SECTION 31.

---

## 37. Trends & Forecast — Dataset-Absence & Stale-Figure Fixes (2026-09-06)

**What was wrong.** Three claims on `/analytics`, reported but not fixed by §36's
scope check.

1. *The date-range note.* The filter note stated "Crops span different years
   (Rice 2019–2023; Mango/Eggplant 2014–2024)". Rice is **2014–2026** with 2,153
   rows — wrong for weeks, and wrong with every dataset present, so no removal
   was needed to expose it. The Mango/Eggplant half was correct.
2. *The exploratory-projection explainer.* Two sentences in the Exploratory
   Filtered Projection card describe past records — "averages the whole 13-year
   record", "It repeats the recorded yearly rhythm forward" — and sit outside the
   client-side availability gate, so they stayed on screen beside an empty chart
   after a dataset was removed.
3. *The "Weather · Real NASA POWER, PAGASA-Validated" badge.* Advertised a
   property of files on disk unconditionally.

**What changed.**

*The date range is computed, not corrected.* Re-typing the right numbers would
have set up the same failure again, so the sentence is now built from the data by
`app.routes._crop_year_coverage()`, reading `analytics.crop_provenance()` — the
same cached per-crop summary Crop Intelligence renders, so the two pages cannot
disagree. It is not a per-request read: that summary is cached per process and
the route already parses the same tables. Crops sharing a range are grouped, the
"different years" framing is used only when the ranges genuinely differ, and a
crop with no readable table is named as absent rather than dropped. The same
helper supplies the span that replaced the hardcoded "13-year".

*The explainers are gated on `_observation_availability()`*, the helper built for
Crop Intelligence in §36 and reused unchanged. Because the crop filter is
client-side, absence is stated once per crop in a new alert at the top of the
card rather than guessed at in each sentence. The `graph-help` paragraphs inside
the availability gate were deliberately left alone — the JS already handles them
per selection, and gating them server-side would hide text that is still true for
a crop whose dataset survives.

*The weather badge was traced before being changed.* It describes the **weather
columns inside the crop tables**, not the managed Weather Dataset — the same
answer found for Crop Intelligence §05. `data/raw/weather_data.csv` (NASA POWER)
is a pipeline input merged into the crop tables; the managed `weather` key points
at `data/raw/Weather Data.csv`, the auxiliary °F file that analytics reads only as
a humidity fallback, which is neither NASA POWER nor PAGASA-validated. The badge
is therefore gated on the crop datasets. Removing the Weather Dataset does not
falsify it and does not grey it out.

**Not changed.** No forecast maths, no retraining, no pipeline run, no model or
dataset touched, no route contract or schema change, no existing test edited, and
no JavaScript file modified.

**Baseline.** Verified by diffing the full rendered `/analytics` HTML against
`HEAD` with all four datasets present: the only visible-text change is the
corrected date range. This is why the weather sentences keep their existing
wording in the present state — their scope is named only in the branches where a
crop table is actually missing.

**Verified.** Sandboxed harness only: the managed CSVs and dataset-state JSONs
were moved to a scratch vault, removal was recorded as a real administrator
removal so the app saw `Removed` rather than `Validation Failed`, each state was
rendered in a fresh subprocess so no cache could leak, and everything was
restored. Three states rendered at HTTP 200 — all present, Rice only removed, all
removed. Corrected range confirmed against live data: **Rice 2014–2026**. Full
suite **311 passed**; live CSVs and state JSONs byte-identical before and after;
zero editor diagnostics on both changed files.

**Still stale elsewhere (reported, NOT fixed — outside this page's scope).** The
same "Rice 2019–2023" figure survives in `templates/dashboard.html`,
`templates/about.html`, `templates/index.html`, `static/js/main.js` (both
locales) and the `src/analytics.py` docstrings at lines 274 and 534. Those are
separate pages and comments, not `/analytics`, and were left for a scoped pass.

---

## 38. The Stale Year Figure, Everywhere Else (2026-09-07)

**Scope.** §37 fixed "Rice 2019–2023" on `/analytics`. It survived in five more
places, listed at the end of §37; this closes all of them.

**What changed.** The computed coverage from §37 is now published once and read
everywhere. `_crop_year_coverage()` gained `span_paren` (the span pre-wrapped as
" (2014–2026)", or empty when nothing is readable), a lazy app-wide context
processor makes `coverage` available to every template at no cost to templates
that ignore it, and `base.html` publishes the value as a `data-year-span` meta
tag beside the existing CSRF meta.

* **`index.html`** (CRISP-DM phase 2) and **`dashboard.html`** (training-data
  banner) now compose the sentence from `coverage`, never a literal.
* **`static/js/main.js`** is a static file with no Jinja, so both the English and
  Tagalog copies carry a `{yearspan}` placeholder that `applyLanguage()` fills
  from the meta tag. This is the important one: the old literal was stale in
  BOTH locales at once, because a figure typed into a translation string has to
  be maintained by a translator.
* **`src/analytics.py`** — corrected literals, since these are docstrings. Both
  now point at the computed source, and the `_forecast_window` worked example was
  recomputed for current data (Jan 2027 to Dec 2031).

**Where computing was the wrong answer — about.html.** This one could not be
mechanically fixed. The figure sat inside "Bacterial Leaf Blight ... outside the
2019–2023 modelling window", and Rice now runs 2014–2026, so computing it would
have asserted that a Feb 2025 record falls outside a window that contains it.
Checking why turned up two claims the pest-and-disease expansion had already
overturned: Bacterial Leaf Blight IS a modelled Rice class (119 rows), and three
eggplant disease classes DO exist (Bacterial Wilt, Phomopsis Blight, Cercospora
Leaf Spot) and are entirely generated — `is_real = 0` on every row. The page
asserted the opposite of both. All three copies (template, en, fil) were
corrected, and the corrected text now discloses the eggplant classes' synthetic
provenance, which is the more important fact and was absent. The year figure
needed no computing because the exclusion-window claim it supported no longer
exists.

**Follow-up (2026-09-07) — the row itself.** Removing the clause left the
"Dataset Period" row still reading `2019 – 2023`, the last hardcoded span in the
UI and the only page not updating itself. It was not a typo: that is the span of
`data/raw/pest_data.csv`, the original pipeline input, while the live
`features.csv` came from a different lineage — so the row described a file the
system no longer trains from. It is now computed from `_crop_year_coverage()`
and reads **2014 – 2024**. That function gained `absent` and `uniform` so a page
printing the span as a standalone figure can tell whether it describes every
crop; when it does not, the computed note renders beside it. `/about` passes its
own `_observation_availability()`, so a removed dataset is described as removed
rather than unreadable. The Filipino copy needed no correction —
`about-lbl-period` is the label only, so the figure lived in exactly one place;
one fallback key (`about-period-unavailable`) was added to both locales. Suite
green at 311.

**Not changed.** No forecast maths, no retraining, no pipeline run, no model or
dataset touched, no route contract or schema change, no existing test edited.

**Verified.** Same sandboxed harness as §37, extended to `/`, `/dashboard`,
`/about` and `/analytics` across three dataset states — HTTP 200 throughout, and
a visible-text diff against `HEAD` showing only the corrected figures and the
`about.html` correction. Because the Tagalog string only reaches the DOM through
JavaScript, the language toggle was additionally driven in real Chromium: both
locales render the computed span, both close cleanly when the span is empty, and
no `{yearspan}` literal leaks into the DOM. `node --check` clean, zero editor
diagnostics on all eight changed files, full suite **311 passed**, live CSVs and
dataset-state JSONs byte-identical.

**Reported, NOT fixed.** `app/routes.py:_get_db()` connects to a module-level
`DB_PATH` literal and ignores `PESTDSS_DB_PATH`, so dashboard and history queries
read the live `predictions.db` even under a redirected test environment — which
weakens the isolation guarantee `tests/conftest.py` documents. Found because the
`/dashboard` no-records banner never appeared in the sandbox. Only GETs were
issued and nothing was written; the harness worked around it in-process. Fixing
it changes database access for every page that uses `_get_db()`, so it belongs in
its own scoped change.

---

## 39. Model Removal & Restore (2026-09-07)

**What was missing.** Dataset Management could remove a managed dataset
snapshot-first and reversibly. The model side had no equivalent: a track's
artifacts could only be replaced by training over them, and nothing in the
application could state that they were absent. `mlops.model_status` reported
**Active** for a track whose every pickle had been deleted, because it derived
its answer from job state and dataset fingerprints and never looked at the
files.

**What was built.** A new `app/model_removal.py` plus a `/admin/ml/<track>/remove`
route, mirroring the dataset removal in shape and vocabulary:

* **Two buttons, not one** — "Remove Rice model" and "Remove crop models
  (Mango & Eggplant)". The crops label names both crops because they are one
  unit: same training run, shared `crop_feature_cols.pkl`, and
  `model_versions.track` only admits `rice` or `crops`. Neither the CHECK
  constraint nor `train_crop_rf.py` was changed.
* **Snapshot first, always** — and verified before a single file is deleted. The
  `backups/ml_runs` pre-run backup was not sufficient: it covers five of Rice's
  seven files, missing `pest_label_map.pkl` and `severity_thresholds.pkl`. The
  removal snapshot copies the full required + companion set.
* **The snapshot is an ordinary version archive** with an ordinary
  `model_versions` row, so `app/model_restore.py` restores it with the SHA-256
  verification, three-phase rollback and legacy reconstruction it already has.
  No second snapshot format, no second restore path.
* **Typed confirmation**, enforced server-side as well as in the browser — a
  replayed POST without the exact label is refused.
* **Audit** — `log_action('Model Removed', ...)` on success, and a `Failed` row
  on both the confirmation mismatch and the removal failure paths.
* **Post-removal banner** offering one-click restore of the snapshot just taken.
* `training_ranges.json` stays outside the unit: it holds the out-of-
  distribution envelope for all three crops, so a track-scoped action must not
  delete it.

**The restore blocker, resolved without an exception.** `restore()` refuses a
version whose row says `active`, which after a removal would be exactly the
snapshot the administrator wants back. Clearing the track's active flag during
the removal transaction turned out to be sufficient on its own — the guard reads
the flag from the row — so no removal-aware exception was added. Verified: after
a removal the row reads `active = 0`, zero rows are active for the track, and
Phase C's "exactly one active" assertion starts correctly from zero.

**The lying badge, fixed.** `model_status` now checks artifact presence, ranked
below `Training` (mid-run absence is not a removal) and above everything else.
It reports **Model Removed** for a deliberate removal and **Model Unavailable**
for files that vanished some other way — the dataset side's existing
distinction, not a new dialect.

**Honest disclosure** added everywhere the absence previously passed in silence:
the dashboard metric table and feature-importance panel now say which track is
missing instead of quietly rendering fewer rows; ML Management states it on the
tile and in last-trained; Model Understanding and Research Validation carry a
banner; and `/predict` shows a banner above a crop result when the rule engine
answered, instead of hiding that in a method string. Rice still refuses — there
is no Rice rule engine and none was authored.

**Not changed.** No retraining, no pipeline run, no dataset touched, no schema
change, no existing test edited.

**Verified.** Sandboxed harness driving the real admin route across baseline /
rice removed / crops removed: status never reads Active for an absent track, the
other track is unaffected throughout, a wrong-name POST is refused, every page
returns 200 while naming the missing track, and restore returns every artifact
SHA-256-identical. Real Chromium confirmed the UI itself — both buttons, modal
opening, typed confirmation gating, restore list, "Show all" (with a seeded
version list), and the post-removal banner — 18 checks, no JavaScript errors,
because a working route proves nothing about a button. Full suite **311
passed**; `models/` byte-identical to its pre-task state.

**Noted.** The character-walking JS checker referenced in the brief does not
exist in this repository; one was written in the session scratchpad, self-tested
against six fixtures (which caught a real bug in it before use), and is not
committed.

---

## 40. Dashboard Honesty After Removal, and Three Labelling Fixes (2026-09-07)

**What was wrong.** With every dataset and both model tracks removed, Crop
Intelligence degraded correctly and the Dashboard did not. It still presented
"Fruit Fly — Most Active Pest", "Rice — Highest-Risk Crop" and "36 Active
High-Risk Alerts" as current findings, told the reader to "scout the affected
fields now", and dropped the Model Performance table with no note at all.

**Why §39's dashboard disclosure did not fire.** It was placed inside the Model
Performance card, and that card is wrapped in `{% if eval_data or crop_models %}`.
Removing both tracks deletes both metric reports, so the card and the note
disappeared together; the note only ever showed when exactly one track was gone.
The guard now also fires on an absence, so the card renders whenever there is
something to show **or** something to say.

**What changed.**

* A system-state banner above At a Glance names the removed models and datasets
  and states that the figures below are stored results from earlier predictions
  — real history, kept on the page — not current findings.
* The "Immediate recommendation" banner is **replaced**, not suppressed, when no
  model is deployed: it now reads "No current recommendation", says what the
  stored records showed, and says what to restore. Suppressing it would have left
  tiles with no guidance at all.
* The tile labels that asserted currency were reworded for the removed state:
  "current records" → "the stored records", and "Active High-Risk Alerts" →
  "High-Risk Records (stored)".
* The Model Performance card explains missing rows in both cases — some rows
  missing, or no metrics at all — and the same applies to feature importance.
* The dataset side now matches Crop Intelligence: a new
  `routes._dataset_removal_states()` feeds the same banner.

**Three labelling fixes.**

* **Invisible crop pills.** The badge class spliced the colour into the middle of
  a Bootstrap utility name, emitting `bg-info` + `text-dark-subtle` instead of
  `bg-info-subtle` + `text-dark`; a later `text-info` then put blue text on a
  solid blue pill, so every crop name except Rice was unreadable. Replaced with
  one `.crop-pill-*` class per crop.
* **PestDSS Balanga.** Fifteen product-name occurrences changed across templates,
  page titles and both JS locales. Genuine geography ("Balanga City, Bataan", the
  thesis title, "pests in Bataan province") deliberately kept.
* **HAS → ha.** 64 occurrences across seven files. No prior catalogue existed, so
  the list was re-derived with a word-boundary scan. Labels only — the government
  outbreak data is untouched.

**Not changed.** No retraining, no pipeline run, no dataset or model content
changed, no existing test edited.

**Verified.** Four-state sandboxed harness (baseline / datasets removed / models
removed / both), with the 224 stored predictions copied read-only into a
throw-away database so the tiles carry real history. In every state no sentence
asserts a current finding the system cannot support. Full suite **311 passed**;
live `models/` and `data/` byte-identical (30 files) and identical to the
committed HEAD.

**Note on the working tree.** The datasets and models had been removed through
the browser before this task; the suite cannot pass in that state (50 failed, 38
errors, all pre-existing tests that need real artifacts). Everything was restored
through the application's own restore paths — which also exercised the §39
feature end-to-end — and verified byte-identical against the committed blobs.

## 41. Provenance Defaulting on Dataset Entry (2026-09-08)

**What was wrong.** A row could enter a training dataset with all four
free-text provenance cells empty — every row typed into **Add Record**, and
every row of an imported CSV whose provenance columns were present but blank.
Nothing downstream has a third bucket: `analytics.crop_provenance`,
`app.dataset_profile` and `app.eda_analysis` each split the file into *real*
(`is_real=1`) and *generated*, so a blank row was counted as
computer-generated. That is a claim about the row that nobody made, and it is
false for exactly the rows an administrator collects by hand.

**Two new tokens**, in the existing snake_case style, neither borrowing a
generator's name:

| Token | Means |
|---|---|
| `manual_entry` | a human typed this row |
| `imported_unspecified` | a file supplied it and did not say how it was made |

**What changed.** Only the **empty** case. A provenance cell that arrives with a
value is still never rewritten, so the `PROVENANCE_COLS` promise — *kept
verbatim, never invented* — stays true.

*Add / Edit Record* (`dataset_validation.prepare_row`):

| Column | Default |
|---|---|
| `is_real` | the administrator's toggle; the form's default stays **No** |
| `source` | `Manual entry (Dataset Management)` |
| `label_source` | `real_record` when `is_real=1`, else `manual_entry` |
| `synthetic_reason` | **blank** when `is_real=1`, else `manual_entry` |
| `generation_method` | `manual_entry` |

*CSV import* (`dataset_validation.prepare`, with the uploaded filename passed
through from `prepare_import`):

| Column | Default |
|---|---|
| `is_real` | `0` |
| `source` | `Imported CSV (<original filename>)` |
| `label_source` | `real_record` when `is_real=1`, else `imported_unspecified` |
| `synthetic_reason` | **blank** when `is_real=1`, else `imported_unspecified` |
| `generation_method` | `imported_unspecified` |

**A blank `synthetic_reason` on a real record is correct and stays blank.**
There is no synthetic reason for a record that was not synthesised; inventing
one would be the same error in the opposite direction. This is the shape the 11
existing Agriculture Office anchors already carry (`is_real=1`, empty
`synthetic_reason`), and it is why they pass through every default untouched.

**Default, never require.** Rejecting a row for an empty provenance cell would
fail an import on the one field an uploader usually cannot answer, and the
cheapest way past such a gate is to copy a value out of a neighbouring row —
putting `poisson_count_causal_severity` on a record a person collected by hand.
Nothing downstream could ever detect that. A silent, honest default is strictly
safer than a gate that rewards a false answer.

**Schema-gate message.** The hard column gate still rejects a file missing the
provenance columns, and still names them — that behaviour is unchanged and
correct. What it did not say is what to put in them, and "missing columns:
synthetic_reason" with no further guidance leaves an uploader two moves: give
up, or copy a value to get past the check. The rejection now appends what is
not inferable: the headers are required, the **cells are not**, a blank is
accepted and recorded as `imported_unspecified` rather than as
computer-generated, `is_real` is the one worth filling in, and a value must
never be copied from another row.

**Not changed.** No retraining, no pipeline run, no dataset content, no schema,
no route, no template, no JS, no RBAC. `is_real` validation, cleaning and the
`'1.0' -> '1'` canonicalisation are untouched; cleaning still rejects bad values
rather than supplying missing ones, and the blank is settled one stage later in
`prepare()` / `prepare_row()`, where the entry route is known.

**Verified** in a sandboxed harness (every dataset path redirected to a copy; no
Flask app, no `predictions.db`, no server): 35 checks, 0 failed — Add Record
blank → four `manual_entry` values with `is_real` still `0`; Add Record with
`is_real=1` → `real_record` and a blank `synthetic_reason`; Add and Edit with
provenance already filled → passed through unchanged; import with empty
provenance columns → all rows `imported_unspecified` with the source naming the
file; import of the populated live file → **no provenance cell changed**;
import with the columns removed → still rejected, active file untouched,
message names them and explains them; all 11 live anchors round-trip through
`prepare()` unchanged. Full suite **311 passed**, no existing test edited; live
`models/` and `data/` byte-identical (470 files).

**Deferred to pass two.** The three-way counter split on the reporting surfaces
(*real / generated / imported-unspecified*) is deliberately not part of this
change — the surfaces still read a defaulted row as not-real. The wording is to
be designed against real `imported_unspecified` rows once they exist in the
data, not before.
