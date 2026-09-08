# Authentication, RBAC & Administration Suite — Developer Documentation / Defense Walkthrough

**System:** PestDSS Bataan — Pest & Crop Disease Outbreak Decision Support System, Balanga City
**Feature set covered:** Login, Role-Based Access Control, User Management, Dataset Management **(validate → clean → prepare pipeline, staging, rejected-rows reporting, dataset status, and fingerprint-based model matching — Section 6)**, Database Backup & Restore, ML Management **with the live-execution system** (run console, step timeline, execution timer, pre-run backups, output verification, result panels — Section 8) **and fingerprint-based model versioning (Section 9)**, Audit Log, "Predicted By" tracking
**Companion document:** `AUTH_RBAC_IMPLEMENTATION_REPORT.md` (verification results)
**Last updated:** 2026-07-21 — adds the Dataset Management validate/clean/prepare engine (`app/dataset_validation.py`), SHA-256 fingerprint-based model tracking, dataset/model status, and the sectioned record editor, on top of the 2026-07-17 ML execution-system redesign.

**Line-number note:** citations below are indicative anchors, not a contract. The 2026-07-21 changes are line-verified in Sections 1, 3, 6, 9, 10, 13–16. The dense ML-execution walkthrough in Section 8 describes **unchanged logic**, but its inline `app/mlops.py` line numbers predate the fingerprint block inserted around lines 253–380 — `mlops.py` grew from 665 to **759 lines**, so anchors after `_archive_version` there are shifted by roughly +90; grep the function name to locate the current line.

---

# SECTION 1 — NEW FILES

## Python modules

### `app/db.py`
- **Path:** `app/db.py`
- **Purpose:** Shared low-level database helpers used by every part of the auth/admin suite: `get_db()` (opens `predictions.db` with `sqlite3.Row` row factory, lines 16–19) and `log_action()` (the single audit-log writer, lines 22–43). It exists as a separate module specifically to break circular imports: `app/auth.py`, `app/admin.py`, and `app/mlops.py` all need database access, and none of them may import `app/routes.py`.
- **Lines:** 43
- **Imported by:** `app/auth.py`, `app/admin.py`, `app/mlops.py`
- **Routes that call it:** indirectly, every route in the `auth` and `admin` blueprints (all of them read/write the DB or write audit entries through it).

### `app/auth.py`
- **Path:** `app/auth.py`
- **Purpose:** The complete authentication layer. Defines the `auth` blueprint, the login/logout routes, the per-request user loader `load_logged_in_user()` (lines 21–37), the open-redirect guard `_safe_next()` (lines 40–44), and the two RBAC decorators `login_required` (lines 51–61) and `admin_required` (lines 64–81).
- **Lines:** 133
- **Imported by:** `app/__init__.py` (registers the blueprint and installs `load_logged_in_user` app-wide). The decorators are import-ready for any future module.
- **Routes:** `GET/POST /login` (lines 84–123), `GET /logout` (lines 126–133).

### `app/admin.py`
- **Path:** `app/admin.py`
- **Purpose:** The entire administrator surface as one blueprint (`url_prefix='/admin'`). Contains the blueprint-level RBAC guard `_require_admin()` (lines 24–34) plus all routes for User Management (lines 55–203), Dataset Management (lines 206–381: now including `dataset_import` → the staged `prepare_import` at 309–347, the new `dataset_rejected` download at 350–360, and the new `dataset_status` JSON route at 362–370), Backup & Restore (lines 383–519), ML Management (lines 521–589: `ml_page` 524–537 — now passing `readiness=mlops.training_readiness()`, `ml_run` 539–545, `ml_status` 547–552 — now embedding `readiness`, and the three execution-system read-only routes `ml_results` 555–563, `ml_eda_artifact` 565–577, `ml_eda_report` 579–589), and the Audit Log viewer (lines 591–628).
- **Lines:** 630 (+ the two Data Understanding routes added 2026-07-21: `eda_page` and `eda_data` — see Section 1 `app/eda_analysis.py` and the dedicated EDA section)
- **Imported by:** `app/__init__.py` (blueprint registration). It imports `app/datasets.py`, `app/mlops.py` (lazily inside the ML routes), `app/eda_analysis.py` (lazily inside `eda_data`), and `app/db.py`.
- **Routes:** all `/admin/*` routes (full list in Section 13), **plus `GET /admin/eda` and `GET /admin/eda/<key>/data`** (Data Understanding, added 2026-07-21), **`GET /admin/data-preparation` and `GET /admin/data-preparation/<key>/data`** (Data Preparation, Phase 3), **`GET /admin/model-understanding`, `.../<track>/data`, `.../figure/<name>`, `.../<track>/export/<kind>`** (Model Understanding, Phase 4), **`GET /admin/prediction-intelligence`, `.../list`, `.../<int:pid>/data`, `.../<int:pid>/export/<kind>`** (Prediction Intelligence, Phase 5), **`GET /admin/research-validation`, `.../data`, `.../export/<kind>`** (Research Validation & Reporting, Phase 6), **and `GET /admin/system-excellence`, `.../data`, `.../doc/<name>`, `.../export/<kind>`** (System Excellence & Deployment Readiness, Phase 7 — all read-only, admin-only, lazily importing `app/system_health.py`).

### `app/datasets.py`
- **Path:** `app/datasets.py`
- **Purpose:** The Dataset Management engine — no routes, pure logic. Holds the dataset registry with hard-coded column contracts (`DATASETS`, lines 28–87), the user-facing `DatasetError`, metadata reader `get_meta()` (now surfacing status + last summary), lossless CSV reader `read_df()`, pre-mutation backup `backup()`, atomic writer `_atomic_write()`, cache invalidation `_invalidate_caches()`, the record operations `add_row`/`edit_row`/`delete_row` (each now validating + re-deriving the row before write), and the new validate/clean/prepare surface:
  - **`fingerprint(key)`** (206–216) — SHA-256 of the live file;
  - **`read_state`/`_write_state`/`_mark_changed`** (219–249) — persisted per-dataset state in `data/processed/_dataset_state/<key>.json`;
  - **`dataset_status(key)`** (252–277) — computes the human status from fingerprint match + last outcome;
  - **`_save_rejected`/`rejected_path`** (279–300) — writes/serves the rejected-rows CSV;
  - **`_backup_rice_artifacts`/`_restore_rice_artifacts`/`_restore_active`/`_verify_prepared`** (303–347) — rollback + post-write verification;
  - **`_validate_and_rederive_row`** (356–367) — single-record validation via `dataset_validation`;
  - **`prepare_import(key, file_storage)`** (434–496) — the full staged pipeline (schema check → clean/validate → rejected report → prepare → backup → atomic write → verify → cache invalidation → status/fingerprint);
  - `import_csv` (499–503) — thin backwards-compatible alias of `prepare_import`.
  All mutations are serialized by a module-level `threading.Lock`.
- **Lines:** 503
- **Imported by:** `app/admin.py` (all dataset routes), `app/mlops.py` (dataset backup before Feature Engineering + fingerprint reads), `app/dataset_validation.py` is imported *by* it (not vice-versa, to avoid a cycle).
- **Routes that call it:** `/admin/datasets`, `/admin/datasets/<key>` and every `/admin/datasets/<key>/...` mutation/export/rejected/status route.

### `app/dataset_validation.py`  *(NEW)*
- **Path:** `app/dataset_validation.py`
- **Purpose:** The value-level rules + cleaning + preparation engine, kept separate from `datasets.py` (which owns file I/O) so the two never form an import cycle. It **reuses, never duplicates**, the project's own logic:
  - `clean_and_validate(key, df) -> (clean_df, rejected_df, summary)` (131–283) — trims whitespace, canonicalises categorical labels (case-insensitive match to the taxonomy), maps month names→int, coerces numerics, applies value rules (`_CROP_NUMERIC`/`_WEATHER_NUMERIC` bounds, severity ∈ {0,1,2}, cross-field `tempmax ≥ tempmin`, Pest/Disease ∈ `CROP_OUTBREAKS`, Growth_Stage ∈ the crop stage map, required-non-empty), drops exact duplicates, and builds the rejected-rows frame with `_row_number`/`_reason`/`_suggestion`;
  - `prepare(key, clean_df)` (285–321) — Rice delegates to `feature_engineering.run_feature_engineering()` (regenerating engineered columns + encoder artifacts); Mango/Eggplant re-derive `temp_range`/`humidity_risk`/`season`/`growth_stage_enc` with the shared classifiers + `MANGO_STAGES`/`EGGPLANT_STAGES`; Weather is identity;
  - `prepare_row(key, row)` (323–365) — single-record re-derivation that never rewrites model artifacts.
- **Reuses:** `feature_engineering` (classifiers, `GROWTH_STAGE_ORDER`, `run_feature_engineering`), `build_crop_datasets` (`MANGO_STAGES`/`EGGPLANT_STAGES`), `pest_taxonomy` (`CROP_OUTBREAKS`), `data_preprocessing.MONTH_MAP`. Adds `src/` to `sys.path` itself (it may import before `app/routes.py` runs).
- **Lines:** 365
- **Imported by:** `app/datasets.py`.

### `app/mlops.py`
- **Path:** `app/mlops.py`
- **Purpose:** ML Management engine — task running, run-lifecycle hardening (pre-run backups, output verification, restore-on-failure) and the read-only results collector for the execution UI. Contents by line:
  - task catalog `TASKS` (44–104: label, script, description, warning, training track per task — entries: `eda` 45, `preprocess` 54, `features` 62, `train_rice` 74, `train_crops` 84, `evaluate` 95);
  - per-track model file lists `TRACK_FILES` (35–42);
  - per-task output manifest `TASK_OUTPUTS` (109–124, drives the pre-run backup) and the narrower freshness manifest `TASK_VERIFY` (126–135, drives output verification — see Section 8.8 for why they differ);
  - single-job state `_job` + lock (137–152, now including `started_ts` and `phase`);
  - metrics readers `current_metrics()`/`last_trained()` (177–212);
  - version registry `list_versions()`/`active_versions()`/`_archive_version()` (228–298 — `_archive_version` now also stores the consumed datasets' fingerprints in `model_versions.dataset_fingerprint`);
  - **fingerprint layer (NEW):** `TRACK_DATASETS` (35–38, which datasets feed each track), `_current_dataset_fingerprints()` (301–307), `dataset_fingerprint_for()` (310–324), `dataset_matches_model()` (327–340), `model_status()` (342–361), `training_readiness()` (363–380) — the per-track dataset/model readiness the ML page renders;
  - rollback helpers `_snapshot_for_rollback()`/`_rollback()` (383–402);
  - backup/verification helpers `_manifest_files()` (311–318), `_backup_outputs()` (321–334), `_restore_outputs()` (337–348), `_csv_shape()` (351–359), `_verify_outputs()` (362–414);
  - cache clearing `_clear_prediction_caches()` (417–426);
  - polling payload `get_status()` (429–451: `started_ts` at 436, full log tail — last 400 lines — at 448);
  - background runner `start_task()` (454–558) with its inner `_run()` thread body (496–555);
  - results collector `_file_info()`/`_csv_columns()`/`_rice_labels()`/`task_results()` (657–759).
- **Lines:** 759 (665 → 759 with the fingerprint layer)
- **Imported by:** `app/admin.py` (inside `ml_page`, `ml_run`, `ml_status`, `ml_results`, `ml_eda_artifact`, `ml_eda_report` — imported lazily so the app boots even if `pandas`/model files are being rebuilt); `app/datasets.py` (lazily, inside `dataset_status`, for the fingerprint comparison).
- **Routes:** `/admin/ml`, `/admin/ml/run/<task>`, `/admin/ml/status`, `/admin/ml/results/<task>`, `/admin/ml/eda/<filename>`, `/admin/ml/eda-report`.

### `scripts/run_admin_task.py`
- **Path:** `scripts/run_admin_task.py`
- **Purpose:** CLI dispatcher executed as a **subprocess** by `mlops.start_task()`. Sets `sys.path` for the repo root + `src/`, then calls the same existing entry points that `run_pipeline.py` uses (dispatch block, lines 53–72): `eda.main()` (55), `data_preprocessing.run_preprocessing()` (58), `feature_engineering.run_feature_engineering(_load_merged())` (61, `_load_merged` at 32–43), `train_model.run_training()` + `evaluate_model.run_evaluation()` (65–66), `train_crop_rf.run()` (69), `evaluate_model.run_evaluation()` (72). Contains **zero data-processing or training logic** of its own.
- **Lines:** 78
- **Imported by:** nobody (it is executed, not imported): `subprocess.Popen([sys.executable, '-u', RUNNER, task], ...)` in `app/mlops.py` lines 500–503.
- **Routes:** invoked indirectly by `POST /admin/ml/run/<task>`.

### `app/eda_analysis.py`  *(NEW — 2026-07-21)*
- **Path:** `app/eda_analysis.py`
- **Purpose:** The **Data Understanding (EDA)** analysis engine — pure computation, no routes, no rendering (CRISP-DM Phase 2). `get_eda(key)` returns a JSON-serialisable dict of the fourteen research sections for one managed dataset, computed dynamically from the file on disk:
  - Section builders `_s1_overview` … `_s14_limitations` (overview/dtypes/memory; descriptive stats — count/mean/median/mode/min/max/std/variance/Q1/Q3/IQR; missing values; duplicates *sample, never deleted*; distributions; Pearson correlation matrix + strongest ± pairs; IQR outliers + boxplot spread; class distribution + imbalance ratio; seasonality — wet/dry, monthly/yearly, season×severity, season×pest; crop-specific summary; feature-vs-severity relationships; leakage screening at |r| ≥ 0.85 + the structural Area_Affected↔severity note; auto-generated insights; computed limitations).
  - Helpers: `_py()` (numpy/NaN/inf → JSON-safe), `_typed_frame()` (type-inferred read for honest dtypes/memory; adds `_year`/`_month` for weather), `_describe`, `_histogram`, `_category_counts`, `_boxplot_stats`, `_pearson`, `_imbalance`.
  - Cached in-process keyed by the **combined dataset fingerprints** (`_fingerprints()`), so any import/edit invalidates automatically.
- **Reuses:** `app.datasets` (`DATASETS`, `read_df`, `fingerprint`, `get_meta`), `app.dataset_dictionary` (`ML_FEATURES_OF`/`ML_TARGETS_OF`), `app.dataset_validation` (`STAGE_MAP_OF`, `CROP_OF`), `pest_taxonomy.TAXONOMY`. **Read-only** — never writes a file, calls `prepare()`, touches a model or the DB.
- **Lines:** ~540
- **Imported by:** `app/admin.py` (lazily, inside `eda_data`).
- **Routes:** `GET /admin/eda/<key>/data`.

### `app/data_preparation_analysis.py`  *(NEW — Phase 3, 2026-07-21)*
- **Path:** `app/data_preparation_analysis.py`
- **Purpose:** The **Data Preparation & Feature Engineering** analysis engine — pure computation, no routes, no rendering (CRISP-DM Phase 3). `get_preparation(key)` returns a JSON-serialisable dict of the sixteen sections for one managed dataset, computed dynamically from the file **and the project's own preparation rules/contracts**:
  - Section builders `_s1_overview` … `_s16_summary` (preparation overview + computed readiness label; CRISP-DM pipeline stage map; raw-vs-prepared from the last-import state; cleaning actions with modify/impute/flag/remove kinds; missing-value strategy; duplicate handling; data-type conversion; feature-engineering registry with exact formulas; feature selection/exclusion with leakage-risk + prediction-time availability; target construction from the causal-severity rule; encoding & scaling with the honest "no scaling — trees are scale-invariant" note; read-only prepared preview with role badges; discrete readiness checks with a visible score; evidence-based warnings; data lineage with model-version + upstream chain; a computed research summary).
  - Helpers: `_basename` (no absolute-path leaks), `_num_series`, `_first_examples`, `_engineered_columns`, `_col_source`; reuses `_py`/`_typed_frame`/`_numeric_cols`/`_describe`/`_category_counts` from `eda_analysis`.
  - Cached in-process by `_signature()` = the **combined dataset fingerprints + the active model versions**, so an import/edit or a retrain invalidates it automatically.
- **Reuses (never duplicates):** `app.eda_analysis` (JSON-safe + stat helpers), `app.dataset_profile` (`get_profile`), `app.dataset_dictionary` (`get_dictionary`/`ML_FEATURES_OF`/`ML_TARGETS_OF`), `app.datasets` (`read_df`/`read_state`/`get_meta`/`fingerprint`/`TRACK_OF`/`DATASETS`), `app.dataset_validation` (`DERIVED_COLS`/`PROVENANCE_COLS`/`OPTIONAL_NUMERIC`/`STAGE_MAP_OF`/`CROP_OF`/`valid_pests`), `feature_engineering` (formula constants), `train_model.FEATURE_COLS`, `app.mlops` (`dataset_matches_model`/`model_status`/`active_versions`/`dataset_fingerprint_for`). **Read-only** — never writes a file, calls `prepare()`, runs a pipeline, touches a model or the DB.
- **Lines:** ~540
- **Imported by:** `app/admin.py` (lazily, inside `data_preparation_data`).
- **Routes:** `GET /admin/data-preparation/<key>/data`.

### `app/model_analysis.py`  *(NEW — Phase 4, 2026-07-22)*
- **Path:** `app/model_analysis.py`
- **Purpose:** The **Model Understanding** analysis engine — pure computation, no routes, no rendering (CRISP-DM Modeling). `get_model_understanding(track)` (track ∈ rice/mango/eggplant) returns a JSON-serialisable dict of the sixteen sections by **reading** the metric reports the pipeline already produced:
  - Section builders `_s1_overview` … `_s16_help` (overview; why-this-algorithm from a static `ALGO_INFO` methodology map; training config from `rf_params.json` + documented DT constants; CRISP-DM pipeline; feature importance; confusion matrix; performance; cross-validation; overfitting; comparison; version history; training history; limitations; insights; export descriptor; help glossary).
  - Compute-only-what-is-missing helpers (all read-only): `_per_class_from_cm` (per-class precision/recall/F1/support + TP/FP/TN/FN + macro/weighted **from a stored confusion matrix**), `_train_events` (pairs `ML Task Start`/`Finish` audit rows for duration), `_model_size` (file bytes), `_signature` (active versions + model-file mtimes) for the cache.
  - `export_report(track, kind)` builds Markdown/CSV from the computed payload (no model regenerated).
- **Reuses (never duplicates):** `app.mlops` (`_load_json`, `list_versions`, `active_versions`, `model_status`, `last_trained`, `MODELS_DIR`, `BASE_DIR`), `app.datasets` (`get_meta`, `DATASETS`), `app.db` (`get_db`, read-only audit query), `rf_params.json`, `pest_categories.pkl`, `app.eda_analysis._py`. **Read-only** — never trains, retrains, loads or scores a model, recomputes an existing metric, or writes to models/data/DB.
- **Lines:** ~540
- **Imported by:** `app/admin.py` (lazily, inside `model_understanding_data` / `_export`).
- **Routes:** `GET /admin/model-understanding/<track>/data`, `.../figure/<name>`, `.../<track>/export/<kind>`.

### `app/prediction_analysis.py`  *(NEW — Phase 5, 2026-07-22)*
- **Path:** `app/prediction_analysis.py`
- **Purpose:** The **Prediction Intelligence** analysis engine — pure computation, no routes, no rendering (CRISP-DM Evaluation). Explains the predictions ALREADY stored in the `predictions` table:
  - `list_predictions(q, limit)` — read-only `get_db()` SELECT of recent predictions for the selector, optional case-insensitive filter on crop/pest/barangay.
  - `get_prediction_intelligence(pid)` — the ten sections (`_s1_summary` … research + export descriptor) for one stored prediction; `exists:false` when the id is missing.
  - Reuse-only explanation helpers: `_explanation_bullets` (dispatches to `predict._build_explanation` / `rule_based._build_mango/eggplant_explanation`), `_advice` (`predict._get_pest_advice` / `_*_PEST_ADVICE`), `_seasonal_context`, `_feature_importance` (from the stored metric JSONs), `_s5_similar` (normalised nearest-neighbour over the prepared CSV), `_s7_reliability` (reuses Phase-4 `model_analysis`), `_ood_flags` (`training_ranges.json`).
  - `export_report(pid, kind)` builds Markdown/CSV from the payload.
  - Cached by `_signature(pid)` = (id + dataset fingerprints + active model versions).
- **Reuses (never duplicates):** `predict` / `rule_based` (pure explanation + advice + `RISK_COLORS`), `app.mlops` (`_load_json`, `active_versions`, `dataset_matches_model`), the Phase-4 `app.model_analysis`, `app.datasets` (`read_df`, `fingerprint`, `DATASETS`), `app.dataset_validation` (`STAGE_MAP_OF`), `app.db.get_db`, `app.eda_analysis` (`_py`, `MONTH_ABBR`), `training_ranges.json`. **Read-only** — never loads a `.pkl`, calls `model.predict`, re-runs a prediction, or writes to models/data/DB.
- **Lines:** ~500
- **Imported by:** `app/admin.py` (lazily, inside the four prediction-intelligence routes).
- **Routes:** `GET /admin/prediction-intelligence/list`, `/<int:pid>/data`, `/<int:pid>/export/<kind>`.

### `app/research_analysis.py`  *(NEW — Phase 6, 2026-07-22)*
- **Path:** `app/research_analysis.py`
- **Purpose:** The **Research Validation & Reporting** aggregation engine — the final research layer. `get_research_report()` composes the read-only outputs of the Phase 2–5 engines into ten research sections (`_s1_overview` … `_s10_thesis` + reports descriptor): overview + computed Overall Readiness, dataset provenance, experiment history, unified model comparison, reproducibility, a six-check validation composite, aggregated limitations, contributions, exportable reports, and a thesis-defence summary. `export_report(kind)` builds seven Markdown/CSV report types. Constants `RESEARCH_TITLE` / `SYSTEM_VERSION = '6.0'` are defined here (none existed before).
- **Reuses (never duplicates):** `dataset_profile.get_profile`, `data_preparation_analysis.get_preparation`, `model_analysis.get_model_understanding`, `mlops` (`list_versions`/`active_versions`/`last_trained`/`model_status`), `datasets.fingerprint`, `eda_analysis._py`, `app.db.get_db` (read-only prediction count/confidence). **Aggregator only** — no new model/statistical computation; never trains, re-runs a model/prediction, or writes to models/data/DB.
- **Lines:** ~430
- **Imported by:** `app/admin.py` (lazily, inside the three research-validation routes).
- **Routes:** `GET /admin/research-validation/data`, `/export/<kind>`.

### `app/system_health.py`  *(NEW — Phase 7 / RC1, 2026-07-22)*
- **Path:** `app/system_health.py`
- **Purpose:** The **System Excellence & Deployment Readiness** engine — the Release-Candidate diagnostics layer. `get_system_report()` composes ten system-health sections (`_s1_health` … `_s10_release`) from file/DB/config checks + reuse of the Phase 2–6 engines: system health cards, performance (live load-timing + audit durations), data integrity, diagnostics, deployment readiness, documentation center, maintenance center, system metrics, thesis-defence mode and the final release checklist. Computed live each request. `list_docs()`/`doc_path(name)` implement the whitelisted doc route (`DOC_WHITELIST` + `secure_filename` + containment); `export_report(kind)` builds a release report / health CSV.
- **Reuses (never duplicates):** `datasets` (`all_meta`/`fingerprint`/`dataset_status`/`get_meta`/`DATASETS`), `mlops` (`TRACK_FILES`/`MODELS_DIR`/`EDA_DIR`/`BASE_DIR`/`model_status`/`list_versions`/`active_versions`/`last_trained`/`dataset_matches_model`/`_load_json`), `research_analysis.get_research_report`, `app.db.get_db` (read-only counts + `PRAGMA integrity_check`), `eda_analysis._py`. **Read-only, diagnostics-only** — grep-verified to contain no `joblib.load`/`.predict`/`.fit`/`run_*`/`start_task`; never loads/executes a model, runs a prediction, trains, or writes to models/data/DB.
- **Lines:** ~430
- **Imported by:** `app/admin.py` (lazily, inside the four system-excellence routes).
- **Routes:** `GET /admin/system-excellence/data`, `/doc/<name>`, `/export/<kind>`.

## Templates

### `templates/login.html`
- **Purpose:** Sign-in page. Centered card (`col-md-6 col-lg-4`) in the project's design language: `card border-0 shadow-sm`, `card-header bg-success text-white`, fields with `form-label fw-semibold`, submit `btn btn-success w-100 py-2 fw-semibold`. Username, password with show/hide toggle, Remember-me checkbox, "Forgot password?" placeholder (tooltip: contact your administrator), "Authorized personnel only" notice. Errors arrive through the global flash block in `base.html`.
- **Lines:** 77 · **Route:** `auth.login` · **JS:** `static/js/login.js`

### `templates/403.html`
- **Purpose:** Styled "403 — Access Restricted" page (shield-lock icon, explanation, Back-to-Dashboard button). Rendered by the app-level `errorhandler(403)` in `app/__init__.py` (lines 134–139).
- **Lines:** 25 · **Route:** none (error handler)

### `templates/admin_users.html`
- **Purpose:** User Management page: KPI strip (`.insight-card` × 3: total / active / administrators), users table (Full Name, Username, Role badge, Status badge, Created, Actions), and five Bootstrap modals (Add, Edit, Reset Password, Toggle Status, Delete). The shared modals are populated from `data-*` attributes by `static/js/admin_users.js`, honoring the project's no-Jinja-in-script convention.
- **Lines:** 267 · **Route:** `admin.users_page` · **JS:** `static/js/admin_users.js`

### `templates/admin_datasets.html`
- **Purpose:** Dataset Management overview: four dataset cards (icon, label, record-count badge, "Updated <mtime>", columns, size) with View/Edit, Export CSV, and **Replace & Prepare Dataset** actions. Each card now shows a **status badge** (Current / Ready to Retrain / Ready for Analytics / Validation Failed) with an *Open ML Management* link when a retrain is pending, the **last-preparation summary** (uploaded / valid / cleaned / duplicates / rejected counts) with a **Download rejected rows** button, and an "Analytics-only" note on the Weather card. Shared upload modal explains the validate-and-clean-then-replace behavior.
- **Lines:** 169 · **Route:** `admin.datasets_page` · **JS:** `static/js/admin_datasets.js`

### `templates/dataset_view.html`
- **Purpose:** **One generic template that serves all four datasets.** Paginated (25/page) searchable record table with per-row Edit/Delete buttons and Add Record. The Add/Edit modal (now `modal-xl`) is a **sectioned form built by JS** into a `#rowSections` mount point — Basic Information / Weather Information / Dataset Metadata / Generated Features cards, with friendly labels, dropdowns, a searchable Pest datalist, a Yes/No toggle, read-only generated features and inline validation. Data reaches JS via three JSON data islands (`#dataset-columns`, `#dataset-rows`, `#dataset-config` — the last now also carries the dataset `label`) — no Jinja inside executable script.
- **Lines:** 176 · **Route:** `admin.dataset_view` · **JS:** `static/js/admin_datasets.js`

### `templates/admin_backups.html`
- **Purpose:** Backup & Restore page: Create Backup card, Restore card (file input + warnings), backup-history table (filename, created, size, Download), and the typed-confirmation modal (user must type `RESTORE`).
- **Lines:** 149 · **Routes:** `admin.backups_page` (+ create/download/restore actions) · **JS:** `static/js/admin_backups.js`

### `templates/admin_ml.html`
- **Purpose:** ML Management page, rebuilt around the live-execution system. Top to bottom:
  - **Run Console card** `#runConsole` (lines 19–74, hidden until a run starts): dark header with task title, status badge `#rcStatus` (24), started-by/at meta, live execution timer `#rcTimer` (26); animated striped progress bar `#rcProgressBar` (38–39); step timeline `#rcSteps` (48); live console `<pre id="rcLog" class="ml-console">` (66) with Auto-scroll and Collapse toolbar buttons (56–63); failure alert `#rcError` (72).
  - **Run Results card** `#resultsPanel` (77–93): "Outputs verified" badge `#resVerified` (82), summary chip strip `#resSummary` (89), task-specific results body `#resBody` (91) — all filled by JS from `/admin/ml/results/<task>`.
  - Server-rendered last-result banner `#lastResultSlot` (96–111) with a **View Results** button `#viewLastRunBtn` (105) after page reloads.
  - Current Model Performance table (114–166; `#ltRice`/`#ltCrops` last-trained stamps at 120–121, re-renderable `#metricsTbody` at 137).
  - Six Pipeline Operation cards (169–192) — each `form.ml-run-form` carries `data-task`/`data-label` (179–180) so JS can run it via fetch; the plain POST still works with JS disabled.
  - Model Version History card (194–252; staged-reveal caption `#versionAnim` at 195, re-renderable `#versionsTbody` at 210).
  - **Training Readiness panel (NEW):** a per-track card grid (`data-readiness-grid` / `data-readiness-track`) above Pipeline Operations, server-rendered from `readiness=mlops.training_readiness()`, showing each dataset's status badge, the model status badge (Active / Needs Retraining / Training / Training Failed) and a **Retrain now** / Train button — updated live by `admin_ml.js`'s `renderReadiness()`.
  - JSON data island `#ml-init-data` = `{{ job | tojson }}` so a page opened mid-run resumes the console without any Jinja inside executable script.
- **Lines:** 321 · **Route:** `admin.ml_page` · **JS:** `static/js/admin_ml.js`

### `templates/admin_audit.html`
- **Purpose:** Audit Log viewer: filter card (Action / User / Status dropdowns), paginated table (Timestamp, Username, Action, Target, Status badge, Details).
- **Lines:** 126 · **Route:** `admin.audit_page` · **JS:** none

### `templates/admin_eda.html`  *(NEW — 2026-07-21)*
- **Purpose:** The **Data Understanding (EDA)** page shell (CRISP-DM Phase 2). Header + advisory, a dataset switcher (four buttons carrying `data-eda-key`/`data-eda-url`), a sticky in-page jump-nav, and fourteen collapsible Bootstrap section cards each with a `data-section-body` mount the JS fills. A Jinja `eda_sections` list (anchor, number, icon, title) drives **both** the jump-nav and the section shells so they can never drift. Honours the project's no-Jinja-in-executable-script convention — dataset keys/URLs travel via `data-*` attributes; charts are drawn entirely client-side.
- **Lines:** ~120 · **Route:** `admin.eda_page` · **JS:** `static/js/eda_dashboard.js`

### `templates/admin_data_preparation.html`  *(NEW — Phase 3, 2026-07-21)*
- **Purpose:** The **Data Preparation & Feature Engineering** page shell (CRISP-DM Phase 3). Header + advisory, a dataset switcher (four buttons carrying `data-prep-key`/`data-prep-url`), **Validate & Prepare** and **Retrain in ML Management** deep-link buttons (to the existing `admin.datasets_page` / `admin.ml_page` — no second preparation button), a sticky jump-nav, and sixteen collapsible section cards each with a `data-section-body` mount. A Jinja `prep_sections` list drives both the jump-nav and the shells. No Jinja in executable script; keys/URLs travel via `data-*`; `#prepRoot` carries `data-prep-datasets-url`/`data-prep-ml-url`.
- **Lines:** ~120 · **Route:** `admin.data_preparation_page` · **JS:** `static/js/data_preparation_dashboard.js`

### `templates/admin_model_understanding.html`  *(NEW — Phase 4, 2026-07-22)*
- **Purpose:** The **Model Understanding** page shell (CRISP-DM Modeling). Header + advisory, a model switcher (Rice Decision Tree / Mango Random Forest / Eggplant Random Forest, `data-mu-key`/`data-mu-url`), an **Open ML Management** link, a sticky jump-nav, and sixteen collapsible section cards. A Jinja `mu_sections` list drives both the jump-nav and the shells. `#muRoot` carries `data-mu-figure-base` (with a `__NAME__` placeholder) and `data-mu-ml-url`. No Jinja in executable script.
- **Lines:** ~110 · **Route:** `admin.model_understanding_page` · **JS:** `static/js/model_understanding_dashboard.js`

### `templates/admin_prediction_intelligence.html`  *(NEW — Phase 5, 2026-07-22)*
- **Purpose:** The **Prediction Intelligence** page shell (CRISP-DM Evaluation). Header + advisory, a searchable **prediction selector** (`#piSearch` + `#piList`, populated by JS from `/list`), a jump-nav, and ten collapsible section cards. A Jinja `pi_sections` list drives both the jump-nav and the shells. `#piRoot` carries `data-pi-list-url` and `data-pi-data-base`. No Jinja in executable script.
- **Lines:** ~100 · **Route:** `admin.prediction_intelligence_page` · **JS:** `static/js/prediction_intelligence_dashboard.js`

### `templates/admin_research_validation.html`  *(NEW — Phase 6, 2026-07-22)*
- **Purpose:** The **Research Validation & Reporting** page shell (CRISP-DM final layer). Header + advisory, a jump-nav and ten collapsible section cards. A Jinja `rv_sections` list drives both the jump-nav and the shells. `#rvRoot` carries `data-rv-export-base` (with a `__KIND__` placeholder). No Jinja in executable script.
- **Lines:** ~90 · **Route:** `admin.research_validation_page` · **JS:** `static/js/research_validation_dashboard.js`

### `templates/admin_system_excellence.html`  *(NEW — Phase 7, 2026-07-22)*
- **Purpose:** The **System Excellence & Deployment Readiness** page shell (Release Candidate). Header with a **Refresh diagnostics** button (`#sxRefresh`), advisory, a jump-nav and ten collapsible section cards. A Jinja `sx_sections` list drives both the jump-nav and the shells. `#sxRoot` carries `data-sx-data-url`, `data-sx-doc-base` (`__NAME__` placeholder) and `data-sx-export-base` (`__KIND__`). No Jinja in executable script.
- **Lines:** ~90 · **Route:** `admin.system_excellence_page` · **JS:** `static/js/system_excellence_dashboard.js`

## Static JavaScript

| File | Lines | Loaded by | Purpose |
|---|---|---|---|
| `static/js/login.js` | 12 | login.html | Password show/hide toggle |
| `static/js/admin_users.js` | 57 | admin_users.html | Populates the five shared user modals from row `data-*` attributes; builds POST form actions (`/admin/users/<id>/...`) |
| `static/js/admin_datasets.js` | 400 | admin_datasets.html + dataset_view.html | Upload modal wiring; **builds the sectioned Add/Edit record form** (per-column descriptors → grouped section cards, friendly labels, Month/Growth-Stage/Severity `<select>`s, searchable Pest `<datalist>`, Is-Real Yes/No toggle, read-only generated features, help text) with **live inline validation** (numeric bounds, humidity 0–100, non-negative area/rainfall, `tempmax ≥ tempmin`, required fields) that disables Save while invalid; still submits `col_<i>` values so the backend contract is unchanged; wires delete confirmation. Option lists mirror the Python taxonomy/stage maps (presentation constants, commented as such). |
| `static/js/admin_backups.js` | 29 | admin_backups.html | Typed-`RESTORE` confirmation gate; requires a chosen file before opening the modal |
| `static/js/admin_ml.js` | 917 | admin_ml.html | The execution-system engine: runs tasks via fetch, polls `GET /admin/ml/status` every **1 s**, streams the real subprocess log with client-side arrival timestamps, advances the step timeline off the scripts' own log markers, drives the timer/progress bar, then renders real results from `GET /admin/ml/results/<task>` and refreshes the metrics/version tables in place (no page reload). **Now also `renderReadiness()`** updates the Training-Readiness dataset/model badges and Retrain buttons from each poll's `readiness` payload. Full function map in Section 8.3. |
| `static/js/eda_dashboard.js` *(NEW — 2026-07-21)* | ~640 | admin_eda.html | **Data Understanding (EDA) renderer.** Fetches `GET /admin/eda/<key>/data` and draws the fourteen sections with the already-loaded Chart.js (histograms, category/severity bars, doughnut, line, stacked season bars, boxplot spread bars) plus a **CSS-grid Pearson heatmap** (diverging green/red). Per-section `render*()` functions; hides sections the backend marks `available:false` (and their jump-nav links) — e.g. Weather has no class/target sections. Dataset switcher + smooth-scroll jump-nav wiring. **Pure presentation** — every number comes from the backend payload; canvases are appended to the DOM before Chart.js measures them. |
| `static/js/data_preparation_dashboard.js` *(NEW — Phase 3, 2026-07-21)* | ~640 | admin_data_preparation.html | **Data Preparation & Feature Engineering renderer.** Fetches `GET /admin/data-preparation/<key>/data` and draws the sixteen sections with Chart.js (raw-vs-prepared bars, missing-values bar, feature-role doughnut, per-target distribution bars) plus HTML/CSS diagrams: the **CRISP-DM pipeline stage strip** (`.dp-stage`), the **feature-lineage diagram** (`.dp-lineage`) and the **upstream chain** (`.dp-chain`). Per-section `r*()` functions; sections the backend marks `available:false` render an explicit "Not applicable" state (weather's crop-only sections). Dataset switcher + jump-nav wiring. **Pure presentation** — every number comes from the backend; canvases are appended to the DOM before `new Chart()` (the Phase-2 0×0 fix, applied in the `pending`/append-then-draw pattern). |
| `static/js/model_understanding_dashboard.js` *(NEW — Phase 4, 2026-07-22)* | ~640 | admin_model_understanding.html | **Model Understanding renderer.** Fetches `GET /admin/model-understanding/<track>/data` and draws the sixteen sections with Chart.js (feature-importance bars, cross-validation per-fold bars, Rice 3-way comparison bars) plus a **CSS confusion-matrix grid** (`.mu-cm`, colour-coded, diagonal emphasised, TP/FP/TN/FN table) and the CRISP-DM pipeline strip. A **Pest/Severity sub-model toggle** re-renders the relevant sections; comparison figures are lazy-loaded via the figure route; export buttons link to the export route. Per-section `r*()` functions; `available:false` → "Not applicable". Model switcher + jump-nav wiring. **Pure presentation** — canvases appended to the DOM before `new Chart()`. |
| `static/js/prediction_intelligence_dashboard.js` *(NEW — Phase 5, 2026-07-22)* | ~500 | admin_prediction_intelligence.html | **Prediction Intelligence renderer.** Fetches `GET /admin/prediction-intelligence/list` (debounced search-driven **prediction selector**) and `/<id>/data`, and draws the ten sections with Chart.js (feature-importance bar) plus HTML/CSS: a confidence meter (`.pi-conf-*`), explanation bullets, similarity bars (`.pi-sim-bar`), severity-scaled recommendations (`.pi-rec`) with the educational disclaimer, a staleness banner (`.pi-stale`), the CRISP-DM lineage strip and the similar-records table. Per-section `r*()` functions; `available:false` → "Not available". **Pure presentation** — canvases appended to the DOM before `new Chart()`. |
| `static/js/research_validation_dashboard.js` *(NEW — Phase 6, 2026-07-22)* | ~430 | admin_research_validation.html | **Research Validation & Reporting renderer.** Fetches `GET /admin/research-validation/data` and draws the ten sections with Chart.js (model-comparison grouped bars) plus HTML/CSS: the **readiness hero** (`.rv-hero`), provenance cards (`.rv-prov`), the experiment-history timeline (reused `.mu-timeline`), the reproducibility pipeline strip (reused `.dp-pipeline`), the six-check validation list (`.rv-check`), aggregated limitation cards, the contributions block, the seven report-export buttons and the thesis-defence definition list (`.rv-thesis`). Per-section `r*()` functions. **Pure presentation** — canvases appended to the DOM before `new Chart()`. |
| `static/js/system_excellence_dashboard.js` *(NEW — Phase 7, 2026-07-22)* | ~440 | admin_system_excellence.html | **System Excellence & Deployment Readiness renderer.** Fetches `GET /admin/system-excellence/data` and draws the ten sections with Chart.js (prediction/version growth, prediction/training history, crop & severity distribution bars, storage doughnut) plus HTML/CSS: the health/RC **status heroes** (`.sx-hero`), colour-coded health **status cards** (`.sx-card` green/amber/red), checklists (`.sx-check`), the documentation link list, and the maintenance issue cards (`.sx-issue`). A **Refresh** button re-runs diagnostics. Per-section renderers. **Pure presentation** — canvases appended to the DOM before `new Chart()`. |

## Documentation

- `AUTH_RBAC_IMPLEMENTATION_REPORT.md` — implementation + verification report (103 automated checks).
- `AUTH_RBAC_DEVELOPER_AUDIT.md` — this document.

---

# SECTION 2 — MODIFIED FILES

### `app/__init__.py` (56 → 147 lines)
**What changed**
1. **Schema extensions inside the existing `_init_db()`** (lines 19–106): `users` table (50–61), `audit_log` table (63–72), `model_versions` table (73–84), the **`dataset_fingerprint` ALTER migration on `model_versions`** (87–90, same `PRAGMA table_info` idiom as the other migrations — records which dataset a model was trained from), `predicted_by` ALTER migration on `predictions` (45–47, same idiom as the pre-existing `rainfall` migration at 41–43), and the idempotent administrator seed (92–105).
2. **Config hardening in `create_app()`** (103–141): `secret_key` now overridable via `PESTDSS_SECRET_KEY` env var (109–111); `PERMANENT_SESSION_LIFETIME = 30 days` for Remember-me (112); `MAX_CONTENT_LENGTH = 16 MB` upload cap (113). ⚠ **Superseded in part by SECTION 27:** the literal fallback described here no longer exists — an unset `PESTDSS_SECRET_KEY` now yields a random per-process key.
3. **Wiring** (124–139): `app.before_request(load_logged_in_user)` (124); registration of the `auth` and `admin` blueprints before `main` (126–128); `current_user` context processor (130–132); app-level `errorhandler(403)` that renders `403.html` for pages and JSON for `/api/*` paths (134–139).

**Why:** `_init_db()` is the single schema owner of the project — the new tables belong there so a fresh clone self-initializes; the wiring must live in the factory because it is app-global.

### `app/routes.py` (~1,281 → 1,316 lines)
**What changed**
1. Flask import extended with `g, redirect, session, url_for` (lines 22–23).
2. **`@main.before_request` login gate `_require_login()`** (lines 35–48): every route on the existing `main` blueprint — all seven pages and both `/api/*` endpoints — now requires a signed-in account; anonymous page requests are redirected to `/login?next=<path>`, anonymous `/api/*` requests get JSON 401.
3. **`_save_prediction()`** gains a `predicted_by` parameter appended to the INSERT column list and values tuple (lines 188–203).
4. The `/predict` call site passes `predicted_by=session.get('username')` (line 1027).

**Why:** a blueprint-level hook is a ~14-line diff that protects every current and future `main` route uniformly, instead of nine separate decorators; the `_save_prediction` change is the minimal way to attribute predictions to accounts.

### `templates/base.html` (212 → 275 lines)
**What changed**
1. All existing nav `<li>` items (Home … About, Help) wrapped in `{% if current_user %}` (opens line 32, closes line 147) so the login page shows only the brand + language toggle.
2. **Administration dropdown** (lines 75–110), rendered only inside `{% if current_user.role == 'admin' %}`: Dataset Management, **Data Understanding (EDA)** *(added 2026-07-21, `admin.eda_page`)*, **Data Preparation** *(Phase 3, `admin.data_preparation_page`)*, User Management, ML Management, **Model Understanding** *(Phase 4, `admin.model_understanding_page`)*, **Prediction Intelligence** *(Phase 5, `admin.prediction_intelligence_page`)*, **Research Validation & Reporting** *(Phase 6, `admin.research_validation_page`)*, **System Excellence & Readiness** *(Phase 7, `admin.system_excellence_page`)*, Backup & Restore, Audit Log; active-state via `request.endpoint.startswith('admin.')` (line 78). `admin_ml.html` also gained a single read-only header link to Model Understanding.
3. **Account dropdown** (lines 122–146): username toggle, full name, role badge (Administrator / Agriculture Staff), Logout link → `auth.logout`.

**Why:** the navbar is the single navigation source; RBAC-aware links must be conditioned on the injected `current_user`, and the two admin-only entries must never render for staff (server-side 403 still enforces it regardless).

### `templates/history.html` (+3 places)
- New `<th data-i18n="hist-th-user">Predicted By</th>` (line 154) and matching `<td>` with a person icon or "—" for NULL (line 184) in the desktop table.
- Mobile card view shows the same value under the timestamp (line 218).
**Why:** requirement to display who generated each prediction; the pre-existing CSV/Excel export JS reads `thead th`/`td` generically, so it picks the column up with zero JS changes.

### `static/js/main.js` (now 1,097 lines)
- "Auth / RBAC" key block in the **EN** dictionary (dictionary opens line 19) and the **FIL** dictionary (opens line 476): `nav-admin`, `nav-datasets`, `nav-users`, `nav-ml`, `nav-backups`, `nav-audit`, `nav-logout`, `role-admin`, `role-user`, all `login-*` keys, `hist-th-user`, `btn-cancel/save/confirm`, `err403-*`, and the admin page titles.
- **ML execution-console keys** added with the execution-system redesign: `ml-steps-title`, `ml-console-title`, `ml-autoscroll`, `ml-collapse-log`, `ml-results-title`, `ml-verified`, `ml-view-last`, `ml-waiting` — EN at lines 60–67, FIL at lines 517–524.
- **Admin nav keys (Phase 3, 2026-07-21):** `nav-eda` and `nav-dataprep` added to both the EN and FIL dictionaries (Data Understanding / Data Preparation dropdown items); the labels also carry inline English/Filipino fallbacks in `base.html`.
- **Admin nav key (Phase 4, 2026-07-22):** `nav-model` added to both dictionaries (Model Understanding dropdown item + the ML Management header link).
- **Admin nav key (Phase 5, 2026-07-22):** `nav-predint` added to both dictionaries (Prediction Intelligence dropdown item).
- **Admin nav key (Phase 6, 2026-07-22):** `nav-research` added to both dictionaries (Research Validation & Reporting dropdown item).
- **Admin nav key (Phase 7, 2026-07-22):** `nav-sysx` added to both dictionaries (System Excellence & Readiness dropdown item).
**Why:** the project's i18n is 100 % client-side via `data-i18n` attributes; new UI text needs entries in both languages (missing keys harmlessly fall back to the inline English).

### `static/css/style.css` (now 615 lines)
- `.ml-log` (~463–469): max-height, scroll, pre-wrap — retained from the original live-log panel.
- **ML execution-system block** (~471–557, `/* ML Management: run console, step timeline, results */`): `.ml-console` dark terminal with blinking-cursor `::after`, `.ml-steps`/`.ml-step` state styles, pulsing status badge `.ml-badge-pulse`, summary chips `.ml-chip`, stat boxes/metric tiles, EDA gallery, confusion-matrix table `.ml-cm`, feature-importance bars `.ml-fi-*`, new-version row flash `.ml-version-new`, all with a `prefers-reduced-motion` opt-out.
- **Dataset record-modal block (NEW, ~559–615, `/* Dataset record modal */`):** `.ds-section` section cards, `.ds-field`/`.ds-help`/`.ds-error` field + help + inline-error styling, `.ds-generated`/`.ds-readonly` disabled-look read-only inputs, `.ds-toggle` Yes/No group, and the sectioned-modal body/spacing.
- **Data Understanding (EDA) block (NEW, 2026-07-21, appended `/* Data Understanding (EDA) module */`):** `.eda-switch` pill dataset switcher, `.eda-jumpnav` sticky in-page nav, `.eda-section`/`.eda-num`/`.eda-toggle`/`.eda-chevron` section shells, `.eda-tile` stat tiles, `.eda-chart-box` Chart.js sizing, `.eda-heatmap*` CSS-grid correlation heatmap, `.eda-box-track`/`.eda-box-range`/`.eda-box-median` boxplot spread bars, and `.eda-insight`/`.eda-limitation`/`.eda-warning`/`.eda-note` callouts. Presentation only, no Jinja.
- **Data Preparation block (NEW, Phase 3 — 2026-07-21, appended `/* Data Preparation & Feature Engineering module */`):** reuses the `.eda-*` primitives and adds `.dp-pipeline`/`.dp-stage` CRISP-DM stage strip, `.dp-lineage*` feature-lineage diagram, `.dp-chain*` upstream chain, `.dp-check` readiness rows, `.dp-role-badge`/`.dp-badge-*` column-role badges, `.dp-kind*` cleaning-action kind chips, `.dp-preview-wrap` sticky-header preview table, and `.dp-cmp-*` raw-vs-prepared tiles. Presentation only, no Jinja.
- **Model Understanding block (NEW, Phase 4 — 2026-07-22, appended `/* Model Understanding module */`):** reuses `.eda-*`/`.dp-*` and adds `.mu-subtoggle` Pest/Severity toggle, `.mu-cm*` colour-coded confusion-matrix grid, `.mu-why-col`/`.mu-adv`/`.mu-lim` algorithm-justification lists, `.mu-config-tbl` config table, `.mu-verdict*` overfitting pills, `.mu-timeline`/`.mu-tl-item` version timeline, `.mu-fig*` comparison-figure cards, and `.mu-help` glossary. Presentation only, no Jinja.
- **Prediction Intelligence block (NEW, Phase 5 — 2026-07-22, appended `/* Prediction Intelligence module */`):** reuses `.eda-*`/`.dp-*`/`.mu-*` and adds `.pi-selector`/`.pi-pred-list`/`.pi-pred-item` searchable prediction selector, `.pi-conf-*` confidence meter, `.pi-explain` bullets, `.pi-ctx-val` context chips, `.pi-rec`/`.pi-disclaimer` recommendations, `.pi-sim-bar` similarity bars, and `.pi-stale` staleness banner. Presentation only, no Jinja.
- **Research Validation & Reporting block (NEW, Phase 6 — 2026-07-22, appended `/* Research Validation & Reporting module */`):** reuses `.eda-*`/`.dp-*`/`.mu-*`/`.pi-*` and adds the `.rv-hero` gradient readiness hero, `.rv-check` validation rows, `.rv-prov`/`.rv-fp`/`.rv-chip` provenance cards, `.rv-thesis` defence definition list, and `.rv-report-btn` export buttons. Presentation only, no Jinja.
- **System Excellence & Deployment Readiness block (NEW, Phase 7 — 2026-07-22, appended `/* System Excellence & Deployment Readiness */`):** reuses `.eda-*`/`.dp-*`/`.rv-*` and adds `.sx-hero` (ok/warn/fail gradient status hero), `.sx-card` colour-coded health cards + `.sx-dot` status dots, `.sx-check` checklist rows, `.sx-group-lbl` group labels, `.sx-doc-row` documentation rows, and `.sx-issue` (known/resolved/pending) maintenance cards. Presentation only, no Jinja.
**Why:** the execution console, the sectioned record editor and the EDA module introduce genuinely new visual primitives (terminal, step timeline, metric tiles, section cards, read-only fields, correlation heatmap, boxplot bars); everything else still reuses `card`, `insight-card`, table and badge idioms.

### `src/data_preprocessing.py` (276 → 285 lines) and `src/feature_engineering.py` (243 → 249 lines)
- **Additive progress `print()` lines only — zero logic changes** (permitted explicitly so the live console has real markers to stream, instead of a faked progress bar):
  - `data_preprocessing.run_preprocessing()` now announces each real stage at lines 261–275: reading the pest CSV (+ row count), reading the weather CSV (+ row count), cleaning (+ rows dropped), aggregating, merging — followed by the pre-existing `[Preprocessing] Saved ->` line (280).
  - `feature_engineering.run_feature_engineering()` announces each transform at lines 223–235 (load, temp range, humidity risk, season, severity labels, growth-stage encoding, pest-label encoding) before the pre-existing `Saved ->` line (241).
- These marker lines are exactly what `static/js/admin_ml.js` `TASK_STEPS` matches to advance the step timeline (Section 8.3).
**Why:** requirement "do not fake anything" — steps in the UI may only advance on output the script actually produced, so the two quietest scripts gained honest logging.

### `wsgi.py` (13 → 20 lines)
- `debug` now read from the `FLASK_DEBUG` env var (default `1`, i.e. unchanged behavior locally).
**Why:** the app binds to `0.0.0.0`; the Werkzeug debugger is remote code execution if the port is reachable, so production must be able to switch it off without editing code.

**Deliberately NOT modified:** `requirements.txt` (Werkzeug ships with Flask 3), every model file, every dataset filename, every existing route URL, all existing page templates other than the two above, and every `src/` module **except** the additive progress prints in `data_preprocessing.py` / `feature_engineering.py` documented above — no training, evaluation, or data-processing logic changed anywhere (`eda.py`, `train_model.py`, `train_crop_rf.py`, `evaluate_model.py` are byte-untouched by the execution-system work).

---

# SECTION 3 — DATABASE CHANGES

All changes live in the existing **`predictions.db`** and are applied by the existing migration mechanism `_init_db()` in `app/__init__.py` (`CREATE TABLE IF NOT EXISTS` + `PRAGMA table_info` ALTER pattern), so an old database upgrades itself on the next start.

**Why one database, not a separate auth DB (design decision to defend):** the project is deliberately a single-file SQLite system with one connection helper and one schema owner. A second file would duplicate the path constant, the connection helper and the init hook while providing no isolation benefit — and `predictions.predicted_by` naturally references data living beside the `users` table.

## `users` (created at `app/__init__.py` lines 50–61)

```sql
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    fullname      TEXT NOT NULL,
    username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'user'
                  CHECK (role IN ('admin', 'user')),
    status        TEXT NOT NULL DEFAULT 'active'
                  CHECK (status IN ('active', 'inactive')),
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)
```

| Column | Why it exists |
|---|---|
| `id` | Primary key; stored in the session (`session['user_id']`) and used by every user-management route (`/admin/users/<int:uid>/...`). |
| `fullname` | Display name (account dropdown, User Management table) — usernames stay short/loginable while the office keeps real names. |
| `username` | Login identifier. `UNIQUE COLLATE NOCASE` makes duplicates impossible even with different capitalization (`staff1` vs `STAFF1`), enforced by the database itself, not just application code. |
| `password_hash` | Werkzeug `generate_password_hash()` output (scrypt). Plaintext is never stored anywhere. |
| `role` | The entire RBAC model: exactly two roles, enforced by a `CHECK` constraint so no code path can write an invalid role. Default `user` = least privilege. |
| `status` | Soft deactivation (`active`/`inactive`). Deactivated accounts fail login **and** lose live sessions on their next request (checked per-request in `load_logged_in_user()`), without deleting their history. |
| `created_at` | Provenance for the User Management table and audits. |

**Seed logic** (lines 86–99): if `COUNT(*) FROM users WHERE role='admin' AND status='active'` is 0, insert `admin` with a hash of `PESTDSS_ADMIN_PASSWORD`. Runs at every startup → idempotent, and **self-healing**: a restored pre-auth backup can never lock all administrators out.

⚠ **Updated by SECTION 27.** There is **no built-in default literal** any more. When a first administrator must be seeded and `PESTDSS_ADMIN_PASSWORD` is unset, `_seed_admin_password()` raises `RuntimeError` before the commit. The self-healing property is preserved by the restore pre-check in `app/admin.py :: _restore_would_lock_out` (SECTION 27.3), which refuses a restore that would leave zero administrators while the live database is still untouched.

## `audit_log` (lines 63–72)

```sql
CREATE TABLE IF NOT EXISTS audit_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    username   TEXT,
    action     TEXT NOT NULL,
    status     TEXT NOT NULL DEFAULT 'Success',
    target     TEXT,
    details    TEXT
)
```

| Column | Why |
|---|---|
| `created_at` | When the action happened (SQLite server time). |
| `username` | Who did it. Plain text (not an FK) **on purpose**: audit rows must survive user deletion, and failed logins need to record usernames that may not exist. |
| `action` | What happened ("Login", "CSV Import", "ML Task Finish: …" — full catalog in Section 10). |
| `target` | What it happened to (a username, dataset key, filename, task id). |
| `status` | `Success` / `Failed` — failures (bad login, rejected import, failed restore/training) are first-class audit events. |
| `details` | Free-text context: backup filename, error message, record count, archived version label. |

## `model_versions` (CREATE at lines 73–84; `dataset_fingerprint` ALTER at 87–90)

```sql
CREATE TABLE IF NOT EXISTS model_versions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at    TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    track         TEXT NOT NULL CHECK (track IN ('rice', 'crops')),
    version_label TEXT NOT NULL,
    archive_dir   TEXT NOT NULL,
    metrics_json  TEXT,
    trained_by    TEXT,
    active        INTEGER NOT NULL DEFAULT 0
)
-- added later, in place, by the lightweight PRAGMA table_info migration (87–90):
ALTER TABLE model_versions ADD COLUMN dataset_fingerprint TEXT
```

| Column | Why |
|---|---|
| `track` | The two deployable model families: `rice` (Decision Tree pair) and `crops` (Mango+Eggplant Random Forests — one track because `train_crop_rf.py` trains both together). |
| `version_label` | Human-readable id, e.g. `rice_v20260717_020316`. |
| `archive_dir` | Relative path of the archived copy under `models/versions/` — lets the page (and a human) locate the exact artifact set. |
| `metrics_json` | Frozen metrics snapshot `{crop: {model: {accuracy, precision, recall, f1, cv_mean, cv_std}}}` — the version table stays meaningful even after later retrains overwrite the live report JSONs. |
| `trained_by` | Username of the administrator who launched the run (accountability). |
| `active` | Exactly one row per track has `active=1` — the version currently deployed in `models/`. |
| `dataset_fingerprint` **(NEW)** | JSON map `{dataset_key: sha256}` of the dataset file(s) this version was trained from (rice → `features.csv`; crops → `mango_training.csv` + `eggplant_training.csv`). Written by `mlops._archive_version()` at archive time; read back by `dataset_matches_model()` to decide **Active vs Needs Retraining** by comparing against the live file's current hash. See Section 9. NULL for versions trained before this feature (treated as "unknown" → Current, never a false alarm). |

## Modified table: `predictions`
- New column `predicted_by TEXT` (ALTER migration, `app/__init__.py` lines 45–47). NULL for the 97 pre-authentication rows (rendered "—"); stores the session username for every new prediction. Stored as a username string (not an FK) so history rows survive account deletion.

**Foreign keys:** none were added — a deliberate choice, explained per-table above (audit/history durability across user deletion; SQLite FK enforcement is off by default in this codebase).

---

# SECTION 4 — LOGIN CONNECTIVITY (complete code flow)

```
Browser: GET /login
  └► app/auth.py :: login()                          (lines 84–92, GET branch)
       └► render_template('login.html')              → templates/login.html
            (form action = url_for('auth.login', next=request.args.get('next')))

Browser: submits form → POST /login[?next=/history]
  └► app/auth.py :: login()                          (lines 93–123, POST branch)
       1. read username / password / remember        (lines 94–96)
       2. SELECT * FROM users
          WHERE username = ? COLLATE NOCASE          (lines 98–102 → SQLite users table)
       3. verify: check_password_hash(
             user['password_hash'], password)        (line 105, werkzeug.security)
          ├─ mismatch → log_action('Login', status='Failed')  (app/db.py :: log_action, 22–43)
          │             flash('Invalid username or password.', 'danger')
          │             → re-render login.html (flash shown by base.html lines ~150–162)
          ├─ status != 'active' → log_action(...Failed, 'Account inactive')
          │             flash('This account has been deactivated…', 'warning')
          └─ success:
              4. session.clear()                     (line 113 — session-fixation guard)
              5. session['user_id']  = user['id']    (line 114)
                 session['username'] = user['username']
                 session['role']     = user['role']  (lines 115–116)
                 session.permanent   = remember      (line 117 — 30-day cookie iff Remember-me,
                                                      lifetime set in app/__init__.py line 112)
              6. log_action('Login', target=username) (line 118)
              7. redirect(_safe_next(request.args.get('next'))
                          or url_for('main.dashboard'))   (lines 121–122;
                          _safe_next at lines 40–44 accepts only same-site relative paths)

Every subsequent request (any URL):
  └► app/__init__.py line 124: app.before_request(load_logged_in_user)
       └► app/auth.py :: load_logged_in_user()       (lines 21–37)
            reads session['user_id'] → SELECT * FROM users WHERE id=?
            → g.user = row   (or session.clear() + g.user = None if the account
                              was deleted or deactivated since login)
       └► app/__init__.py lines 130–132: context processor exposes g.user
            to every template as `current_user`

Logout: GET /logout
  └► app/auth.py :: logout()                         (lines 126–133)
       log_action('Logout') → session.clear() → flash('You have been signed out.', 'info')
       → redirect(url_for('auth.login'))
```

---

# SECTION 5 — RBAC CONNECTIVITY

Three enforcement layers exist; each request passes through at least two.

## Layer 0 — `load_logged_in_user()` (identity)
- **Defined:** `app/auth.py` lines 21–37. **Installed:** `app/__init__.py` line 124 (`app.before_request`), so it runs on **every** request before any blueprint hook.
- Loads the user row into `g.user`; sets `g.user = None` **and clears the session** if the user id no longer exists or `status != 'active'` → deactivation/deletion takes effect on the victim's very next request.

## `@login_required`
- **Defined:** `app/auth.py` lines 51–61.
- **Logic:** if `g.user is None` → for paths starting with `/api/` return `jsonify(...), 401`; otherwise `redirect(url_for('auth.login', next=request.path))`. Then run the wrapped view.
- **Where the same rule is actually enforced in production:** the blueprint-level hook `_require_login()` in `app/routes.py` lines 35–48 (identical body, applied by `@main.before_request` so all nine existing `main` routes — `/`, `/predict`, `/dashboard`, `/analytics`, `/crop-intelligence`, `/history`, `/about`, `/api/predict`, `/api/analytics/crop-modules` — are covered without touching each view). The decorator remains available for any future route outside the guarded blueprints.

## `@admin_required`
- **Defined:** `app/auth.py` lines 64–81.
- **Logic (order matters and is a defense point):**
  1. not logged in → JSON 401 (`/api/` paths) or redirect to `/login?next=…` — an anonymous visitor gets the login page, **not** a 403;
  2. logged in but `g.user['role'] != 'admin'` → JSON 403 (`/api/`) or `abort(403)`.
- **Where the same rule is enforced in production:** the blueprint-level hook `_require_admin()` in `app/admin.py` lines 24–36, applied by `@admin.before_request` → every current and future `/admin/*` route is guarded once, uniformly (the `/admin/ml/status` polling endpoint returns JSON 401 for expired sessions, line 27–29).

## Where the pieces live
| Concern | File / line |
|---|---|
| Role stored | `users.role` column; copied into `session['role']` at login (`app/auth.py` 116) |
| Role checked | `app/admin.py` line 31 (`g.user['role'] != 'admin'` → `abort(403)`); `app/auth.py` line 73 (decorator) |
| Redirect to login | `app/auth.py` 60, 71; `app/admin.py` 30; `app/routes.py` 48 |
| 403 raised | `app/admin.py` line 32 / `app/auth.py` line 79 (`abort(403)`) |
| 403 rendered | `app/__init__.py` lines 134–139 → `templates/403.html` (JSON for `/api/*` paths) |
| Navbar visibility | `templates/base.html` line 32 (`{% if current_user %}`), line 75 (`{% if current_user.role == 'admin' %}`) — **UI convenience only; the server-side guards above are the real control** |

---

# SECTION 6 — DATASET MANAGEMENT (validate → clean → prepare → explicit retrain)

## The four managed CSVs (registry: `app/datasets.py` `DATASETS`, lines 28–87)

| Key | File | Columns | Role in the system |
|---|---|---|---|
| `rice` | `data/processed/features.csv` | 21 | Rice training dataset (Decision Tree track) + analytics. **This file is the *output* of feature engineering** — it already carries the engineered columns, so "Prepare" re-derives them from the base columns (see 6.3). |
| `mango` | `data/processed/mango_training.csv` | 21 | Mango RF training dataset — read at runtime by `analytics.build_crop_records()` |
| `eggplant` | `data/processed/eggplant_training.csv` | 21 | Eggplant RF training dataset — same |
| `weather` | `data/raw/Weather Data.csv` | 33 | Daily weather for **analytics / Crop Intelligence humidity context ONLY — not the ML models**. The registry points at `Weather Data.csv` *with the space* (Visual Crossing export, °F), intentionally separate from the `weather_data.csv` twin the preprocessing pipeline consumes (see 6.4). |

Each registry entry hard-codes `expected_columns` — the ML pipeline's column contract. It is deliberately **not** derived from the file on disk, so a corrupted file can never redefine the contract. `TRACK_OF` (in `datasets.py`) maps each managed dataset to its model track (`rice`→`rice`, `mango`/`eggplant`→`crops`; `weather` feeds no model).

## 6.1 Flow: editing a record (now validated + re-derived)

```
Browser: /admin/datasets                 → admin.datasets_page (app/admin.py 214–216)
                                           → datasets.all_meta() (get_meta:
                                             per card record count, mtime, size,
                                             STATUS, last-preparation summary)
                                           → templates/admin_datasets.html

Browser: "View / Edit Records"           → GET /admin/datasets/rice
  └► admin.dataset_view (app/admin.py 219–256)
       datasets.read_df('rice')          (pd.read_csv(dtype=str, keep_default_na=False,
                                          encoding='utf-8-sig') — lossless string round-trip)
       optional search filter, 25/page pagination; rows carry their ABSOLUTE csv
       row index so edits target the right record even while filtered
       → dataset_view.html + JSON islands (#dataset-columns/#dataset-rows/#dataset-config)
       → admin_datasets.js builds the SECTIONED Add/Edit modal (Section 6.5)

Browser: saves the modal (POST form, fields col_0 … col_20 — unchanged contract)
  └► POST /admin/datasets/rice/rows/<rid>/edit
       admin.dataset_row_edit (app/admin.py 276–289)
         └► datasets.edit_row (app/datasets.py 382–395) — inside _write_lock:
              1. read_df(key)                          (rid still exists? else DatasetError)
              2. _validate_and_rederive_row(...)       (356–367: validate the submitted values
                                                        via dataset_validation; reject invalid with a
                                                        clear reason; re-derive engineered columns via
                                                        dataset_validation.prepare_row — no artifact rewrite)
              3. backup(key)                           (timestamped, collision-safe copy →
                                                        backups/datasets/rice/features_YYYYmmdd_HHMMSS[_n].csv)
              4. df.iloc[rid] = <validated row>
              5. _atomic_write(df, key)                (temp file in the SAME dir → os.replace,
                                                        5×0.2 s retry if a download briefly holds it)
              6. _invalidate_caches()                  (analytics caches + predict_crops._CACHE)
       7. _mark_changed(key)                           (persist status → "Ready to Retrain")
       log_action('Dataset Record Edit', target='rice#<rid>', details='backup=<file>')
       flash + redirect
```

`add_row` (370–380) and `delete_row` (397–409) follow the same lock → (validate) → backup → mutate → atomic write → cache-clear → mark-changed sequence. An invalid add/edit is rejected (flash) with the file untouched.

## 6.2 Flow: Import Dataset (bulk upload) — `datasets.prepare_import` (434–496)

*(UI label since §22.17; previously "Replace & Prepare". Function/route/behaviour unchanged.)*

`POST /admin/datasets/<key>/import` → `admin.dataset_import` (309–347) → `datasets.prepare_import`:

```
1. Parse the upload (pandas, utf-8-sig; dtype=str, keep_default_na=False). Parse failure → DatasetError.
2. SCHEMA check — _schema_error(key, columns) (411–432): exact names + order; names every
   missing / extra / duplicated / reordered column. HARD ABORT on failure: the live file is
   byte-identical, state → "Validation Failed". (This is the only remaining "reject the whole file".)
3. dataset_validation.clean_and_validate(key, raw)  → (clean_df, rejected_df, summary)
      · cleaning: trim, canonicalise categorical labels, month name→int, coerce numerics
      · validation: numeric bounds, humidity 0–100, rainfall/Area ≥ 0, tempmax ≥ tempmin,
        severity ∈ {0,1,2}, Pest/Disease ∈ CROP_OUTBREAKS, Growth_Stage ∈ crop stage map, required non-empty
      · drop exact duplicate rows
4. _save_rejected(key, rejected_df) → backups/datasets/<key>/rejected_<ts>.csv
      (columns: _row_number, _reason, _suggestion, then the original row)
5. require summary.final_row_count ≥ 1 (else return committed=False, state "Validation Failed",
   live file untouched — the rejected report is still downloadable)
6. under _write_lock:
      backup(key)                                     (current live file → backups/datasets/<key>/)
      [rice only] _backup_rice_artifacts()            (severity_thresholds/pest_label_map/pest_categories .pkl)
      prepared = dataset_validation.prepare(key, clean)   (re-derive engineered columns; Section 6.3)
      _atomic_write(prepared, key)
      ok = _verify_prepared(key)                      (exists, parses, exact columns, ≥1 row)
        └─ on failure → _restore_active + _restore_rice_artifacts, raise (live file rolled back)
      _invalidate_caches()
7. status = "Ready for Analytics" (weather) | "Ready to Retrain" (crop); _write_state(...); return summary
```

`admin.dataset_import` then audits the full summary and flashes **uploaded / valid / cleaned / duplicates removed / rejected** counts + backup name; the card shows the same summary and a **Download rejected rows** button (`GET /admin/datasets/<key>/rejected/<file>` → `dataset_rejected`, 350–360, `secure_filename` + containment). `import_csv` (499–503) is a thin alias kept for backward compatibility.

## 6.3 Prepare re-derives engineered columns (`dataset_validation.prepare`, 285–321)

- **Rice** → `feature_engineering.run_feature_engineering(clean_base_df)` — the very function the CRISP-DM pipeline uses — recomputes `temp_range`, `humidity_risk`, `season`, `growth_stage_enc`, `pest_label` from the (edited) base columns and regenerates the encoder artifacts (`severity_thresholds.pkl`, `pest_label_map.pkl`, `pest_categories.pkl`). Because Rice *is* `features.csv` (the FE output), this keeps the file internally consistent and matching how the model trains. The prior artifacts are backed up first (`_backup_rice_artifacts`) so a failed prepare rolls back.
- **Mango / Eggplant** → re-derive `temp_range`/`humidity_risk`/`season`/`growth_stage_enc` with the shared `classify_humidity`/`classify_season` and the crop stage maps `MANGO_STAGES`/`EGGPLANT_STAGES`; `severity` and `Pest` are kept as validated (crop `pest_label` is built inside `train_crop_rf`).
- **Weather** → identity (already the final artifact).

No transform is duplicated — `dataset_validation` imports these from `src/`.

## 6.4 Weather is deliberately analytics-only

`Weather Data.csv` is read **only** by `src/analytics.py` (`WEATHER_FILE_CSV`, humidity fallback) for the Analytics and Crop Intelligence pages. It is **not** consumed by the Rice preprocessing pipeline, which reads the separate `data/raw/weather_data.csv`; the crop training CSVs already carry their own per-record weather. So a Weather prepare/edit refreshes analytics immediately, shows status **"Ready for Analytics"**, and marks **no** model "Needs Retraining". This separation is intentional and preserved.

## 6.5 The sectioned record editor (presentation only)

`admin_datasets.js` builds the Add/Edit modal into `#rowSections` as bordered section cards — **Basic Information / Weather Information / Dataset Metadata / Generated Features** (Weather instead gets Identification / Temperature / Moisture / Wind / Additional Fields, and no Generated section). Friendly labels replace raw column names; Month/Growth Stage/Severity are `<select>`s, Pest is a searchable `<datalist>`, Is Real is a Yes/No toggle, generated features are read-only, and each field carries help text + an inline error. **Correctness constraint:** every control keeps `name="col_<i>"` with `i` = the column's index in `expected_columns`, so the `_form_to_row` contract is unchanged; DOM grouping is purely visual. Generated/read-only fields are re-derived server-side regardless of what they submit. Client-side validation (numeric bounds, humidity 0–100, non-negative area/rainfall, `tempmax ≥ tempmin`, required fields) disables Save while invalid — the server (`_validate_and_rederive_row` / `clean_and_validate`) remains authoritative.

## 6.6 Dataset status + fingerprint (`datasets.dataset_status`, 252–277)

Per-dataset status is persisted in `data/processed/_dataset_state/<key>.json` (last status, summary, rejected-report name, timestamp) and combined with the fingerprint comparison:

- **Validation Failed** — the last import was schema-rejected or produced 0 valid rows.
- **Weather** — "Ready for Analytics" after a change, else "Current".
- **Crop/Rice** — compare `datasets.fingerprint(key)` against the active model's stored fingerprint (via `mlops.dataset_matches_model`): match → **Current**; mismatch → **Ready to Retrain**; unknown (no fingerprint recorded) → fall back to the persisted edit state so a fresh install never shows a false "Ready to Retrain".

Full fingerprint mechanics and the *why-not-a-flag* rationale are in **Section 9**.

## 6.7 Why analytics refresh without restart
`src/analytics.py` caches its data in module globals and `src/predict_crops.py` caches loaded models in `_CACHE`. Since the Flask process already has these modules imported (via `app/routes.py`), `_invalidate_caches()` resets them in place; the next request re-reads the CSVs. Training-dataset edits do **not** change deployed models until an administrator explicitly retrains — enforced by the fingerprint model (Section 9) and stated in the page's advisory banner.

---

# SECTION 7 — BACKUP & RESTORE

All functions in `app/admin.py`; storage in `backups/database/`.

## Create Backup — `POST /admin/backups/create` → `backups_create()` (383–393)
- Calls `_snapshot_db()` (364–375): opens the live DB and a destination file, then uses **SQLite's official backup API** (`src.backup(dst)`) — a transactionally consistent snapshot even if a request is writing simultaneously (a plain file copy could capture a torn state).
- Filename: `predictions_backup_YYYYmmdd_HHMMSS.db`. Audited as `Database Backup`.

## Backup history + Download
- `backups_page()` (378–380) renders `_list_db_backups()` (345–361): every `*.db` in `backups/database/` with created time and size, newest first.
- `GET /admin/backups/download/<filename>` → `backups_download()` (396–405): `secure_filename()` **plus** an absolute-path containment check (`os.path.dirname(abspath(full)) == abspath(BACKUP_DB_DIR)`) so `../` traversal cannot escape the backup directory; 404 otherwise. Audited as `Database Backup Download`.

## Restore — `POST /admin/backups/restore` → `backups_restore()` (438–476)
Order of operations (each step is a defense point):
1. **Browser-side gate** (`admin_backups.html` + `admin_backups.js`): a modal that requires literally typing `RESTORE`, with the warning text; a file must be selected first.
2. **Validation** — `_validate_sqlite_upload()` (408–435): the upload is saved via `tempfile.mkstemp(dir=os.path.dirname(DB_PATH))` — **on the same volume as the live DB**, because the final `os.replace` must be an atomic same-drive rename (a cross-drive move fails on Windows; this was caught and fixed during testing). Then three checks: (a) first 16 bytes == `SQLite format 3\0` magic header; (b) `PRAGMA integrity_check` returns `ok`; (c) the required `predictions` table exists. Any failure deletes the temp file and flashes `Restore rejected: …` — the live DB is never touched.
3. **Safety backup** — `_snapshot_db(prefix='pre_restore')`: the current database is snapshotted as `predictions_pre_restore_<ts>.db` *before* replacement, so a bad restore is always reversible.
4. **Atomic replacement** — `os.replace(tmp_path, DB_PATH)`.
5. **Schema re-initialization** — `_init_db()` is re-run (imported from `app`): if the restored backup predates authentication it lacks `users`/`audit_log`/`model_versions`; they are recreated, and the admin seed re-fires if no active administrator exists → **a restore can never lock the administrator out**.
6. **Audit + feedback** — `log_action('Database Restore', details='safety backup=<file>')` (with the restorer's username captured *before* replacement, since their account may not exist in the restored DB), and a flash explaining the safety-backup name and the possible sign-out.

---

# SECTION 8 — ML MANAGEMENT: THE LIVE-EXECUTION SYSTEM

Clicking **Run** no longer just returns "Success". Every operation now runs through a full,
observable lifecycle — and **nothing shown is simulated**: steps advance only when the real
subprocess log contains each script's own marker lines, timestamps are the actual arrival time
of each log line in the browser, "Success" is only reported after the expected output files are
verified on disk, and every number in the results panel is read from artifacts the pipeline
scripts themselves wrote.

## 8.1 The complete lifecycle (every stage, every file, every line)

```
Button Click
  └► templates/admin_ml.html lines 179–186: <form class="ml-run-form"
     data-task="…" data-label="…" action="/admin/ml/run/<task>" method="POST">
  └► static/js/admin_ml.js 823–836: submit intercepted → setButtonsDisabled(true) (290),
     clicked button becomes spinner + "Running…" (markRunningButton, 299–307),
     showConsole() opens the Run Console (266–288), fetch POST fired, polling starts
        ↓
Flask Route
  └► POST /admin/ml/run/<task> → admin.ml_run (app/admin.py 494–499)
       └► mlops.start_task(task, g.user['username'])  (app/mlops.py 454–558)
        ↓
Background Task setup (app/mlops.py, inside start_task)
  1. under _lock: refuse if _job['running'] — one task at a time (459–462)
  2. _job.update(running=True, …, started_ts=time.time(), phase='running') (463–466)
  3. log file created: logs/ml/<task>_<ts>.log (468–472)
  4. train task? → _snapshot_for_rollback(track) (475; helper 289–299:
     current model files copied to models/versions/_rollback_<track>/)
  5. EVERY task → _backup_outputs(task, stamp) (480; helper 321–334:
     timestamped copy of every file the task may overwrite
     → backups/ml_runs/<task>_<stamp>/, preserving relative paths)
  6. 'features' task? → datasets.backup('rice') first (484–491)
  7. log_action('ML Task Start: …') (493)
        ↓
Python Script Execution (daemon thread _run, app/mlops.py 496–555)
  └► subprocess.Popen([sys.executable, '-u', 'scripts/run_admin_task.py', <task>],
         cwd=<repo root>, stdout=<log file>, stderr=STDOUT)   (500–503)
  └► scripts/run_admin_task.py dispatch (53–72) calls the EXISTING pipeline
     entry point for the task (see per-pipeline subsections 8.4)
        ↓
Live Console Streaming (while the subprocess runs)
  └► static/js/admin_ml.js poll() (310–338) fetches GET /admin/ml/status every 1 s
     (startPolling 340–345) → admin.ml_status (app/admin.py 502–505)
     → mlops.get_status() (429–451): {running, task, label, started_at,
        started_ts, phase, started_by, last_result, log_tail (last 400 lines)}
  └► feedLog() (209–247) diffs the tail against already-rendered lines and
     appends only new ones, each stamped with its real arrival time [HH:MM:SS]
        ↓
Progress Timeline
  └► TASK_STEPS (admin_ml.js 53–123) holds one regex per step, each matching a
     line the script REALLY prints; a matched marker completes its step and all
     steps above it (log order is sequential) — renderSteps() 161–184,
     updateProgress() 186–197 sets the bar width = done/total steps
  └► Execution timer: startTimer() (249–262) ticks every 500 ms from the
     server-side started_ts epoch
        ↓
Output Verification (server-side, before Success is ever reported)
  └► _job['phase'] = 'verifying' (mlops 514) — the badge shows "Verifying outputs…"
  └► _verify_outputs(task, start_ts) (515; function 362–414): every file in
     TASK_VERIFY[task] must exist AND have mtime >= run start; CSVs must parse
     with >0 rows; metrics JSONs must contain real metrics (details in 8.9).
     Failure → status='Failed', detail='output verification failed: …'
        ↓
Archive / Restore
  └► success + train track → _archive_version(track, username) (524; Section 9)
  └► failure + train track → _rollback(track, rollback_dir) (531)
  └► failure + non-track task → _restore_outputs(pre_backup_dir) (534;
     helper 337–348: pre-run backup copied back — outputs never left corrupted)
  └► _clear_prediction_caches() (537), log_action('ML Task Finish: …') (538),
     _job.last_result = {task, label, status, detail, version, log_path,
        exit_code, verified, elapsed_seconds, backup_dir, finished_at} (544–554)
        ↓
Result Summary (browser)
  └► poll() sees running=false → finishRun(last_result) (admin_ml.js 352–391):
     timer frozen at elapsed_seconds, all steps ticked (success) or the active
     step marked failed + red alert #rcError with exit code + restore note
  └► success → loadResults(task) (393–407) fetches GET /admin/ml/results/<task>
     → admin.ml_results (app/admin.py 508–516) → mlops.task_results(task)
       (597–665: real artifact listings + the pipeline's own report JSONs)
  └► renderResults() (417–447): summary chips (Execution Time, verified facts,
     New Version, Pre-run Backup) + the task-specific renderer (8.10)
        ↓
Model Refresh (no page reload)
  └► refreshTables() (721–759): #metricsTbody rebuilt from task_results'
     metrics_table (same current_metrics() source as the server render),
     #ltRice/#ltCrops last-trained stamps updated
        ↓
Version History Refresh
  └► renderVersions() (761–801) rebuilds #versionsTbody from task_results'
     versions list; after a training run animateVersionUpdate() (803–820)
     stages the reveal — "Adding new version <label>… → Archiving previous
     version… → Setting active version… → Version history updated ✓" — of
     facts that ALREADY happened server-side (only the reveal is staged),
     with the new row flash-highlighted (.ml-version-new)
```

If the page is opened (or refreshed) while a job is running, the JSON island `#ml-init-data`
(`admin_ml.html` 255) carries the live `get_status()` payload, and `admin_ml.js` 852–860
resumes the console, timer and polling exactly where they were.

## 8.2 The task catalog (`app/mlops.py` TASKS, lines 44–104)

| Task key (TASKS line) | Existing code invoked (via `scripts/run_admin_task.py`) | Track | Notes / disclosed warnings |
|---|---|---|---|
| `eda` (45) | `eda.main()` | — | Read-only; regenerates `eda_output/*.png` + `EDA_REPORT.md` |
| `preprocess` (54) | `src/data_preprocessing.run_preprocessing()` | — | Rebuilds `data/processed/merged_data.csv` from raw sources |
| `features` (62) | `src/feature_engineering.run_feature_engineering(merged)` | — | **Warns:** overwrites the Rice Training Dataset (manual record edits are replaced); a dataset backup is taken automatically first (`mlops.start_task` 484–491). The dispatcher loads `merged_data.csv` if present, else runs preprocessing first (`run_admin_task._load_merged`, 32–43) — exactly what `run_pipeline.py` would do |
| `train_rice` (74) | `src/train_model.run_training()` **then** `src/evaluate_model.run_evaluation()` | `rice` | Retrains the Rice Decision Trees and refreshes `models/evaluation_results.json` |
| `train_crops` (84) | `src/train_crop_rf.run()` | `crops` | **Disclosed:** the existing script trains Mango **and** Eggplant together, so the UI presents one honest operation instead of faking two buttons |
| `evaluate` (95) | `src/evaluate_model.run_evaluation()` | — | Refreshes Rice metrics only |

**No training logic was duplicated anywhere** — `scripts/run_admin_task.py` (78 lines) is purely an `import + call` dispatcher mirroring `run_pipeline.py`'s style.

## 8.3 The client engine — `static/js/admin_ml.js` (917 lines) function map

> Note: `admin_ml.js` grew from 862 to 917 lines with `renderReadiness()` and the readiness style maps (inserted before the polling code), so the line anchors in this subsection are shifted downward by roughly +55; grep the function name to locate the current line.

| Concern | Function (lines) |
|---|---|
| Step definitions (marker regexes per task) | `TASK_STEPS` 53–123 (`eda` 54, `preprocess` 69, `features` 80, `train_rice` 93, `train_crops` 105, `evaluate` 113); shared `FINISH_RE` 51 matches `[AdminTask] Task "…" completed successfully` |
| Run start | submit wiring 823–836 → `showConsole()` 266–288, `markRunningButton()` 299–307, `setButtonsDisabled()` 290–297 |
| Polling | `poll()` 310–338 (1 s via `startPolling()` 340–345); resumes mid-run sessions and reflects `phase === 'verifying'` as a "Verifying outputs…" badge + active verify step |
| Console | `appendLogLine()` 199–207 (client-side `[HH:MM:SS]` stamp per line, auto-scroll), `feedLog()` 209–247 (line diffing, dynamic EDA per-chart steps, marker matching) |
| Timeline / progress / timer | `buildSteps()` 151–159 (adds the server-driven "Verifying generated outputs" step), `renderSteps()` 161–184, `updateProgress()` 186–197, `startTimer()` 249–262 |
| Finish | `finishRun()` 352–391 (success: all steps ticked, bar 100 %, badge "Finished ✓"; failure: failed step icon, red bar, `#rcError` with `detail` + exit code, log expanded) |
| Results | `loadResults()` 393–407 → `renderResults()` 417–447 with per-task renderers: `renderEda()` 449–495, `renderPreprocess()` 524–534, `renderFeatures()` 536–560, `renderRiceReport()` 666–688, `renderCropsReport()` 690–719; shared builders `chip()` 409, `fileCard()` 497, `statFlow()` 512, `metricBadges()` 562, `confusionTable()` 582–613, `importanceBars()` 615–630, `modelSection()` 632–648, `downloadJsonButton()` 650–664 |
| Table refresh | `refreshTables()` 721–759, `renderVersions()` 761–801, `animateVersionUpdate()` 803–820 |
| Mid-run page load | init-island parse + resume 852–860 |

## 8.4 Pipeline: EDA (Exploratory Data Analysis)

```
Run button (admin_ml.html 179–186, data-task="eda")
  └► POST /admin/ml/run/eda → admin.ml_run (app/admin.py 494–499)
  └► mlops.start_task (454–558): pre-run backup of eda_output/*.png +
     EDA_REPORT.md → backups/ml_runs/eda_<ts>/ (TASK_OUTPUTS['eda'], mlops 110)
  └► subprocess → run_admin_task.py 53–55 → eda.main() (eda.py 724)
       eda.py prints the markers the timeline consumes:
         section banners LOAD / AGGREGATE / PLOTS,
         one "  [plot] NN_name.png" line per chart (_save(), eda.py 85–92),
         "[report] wrote …" (eda.py 719)
  └► admin_ml.js: the three static steps (Loading dataset / Computing statistics /
     Generating charts) complete off those banners, then EVERY "[plot]" line
     inserts a dynamic, already-completed step named after the chart
     ("Generated Yearly Trend", …) — TASK_STEPS.eda.dynamic, admin_ml.js 60–63
  └► verification (mlops 383–388): ≥1 fresh PNG in eda_output/ AND a fresh
     EDA_REPORT.md, both with mtime >= run start → verified facts
     {"Charts generated": N, "Report generated": "EDA_REPORT.md"}
  └► results: GET /admin/ml/results/eda → task_results (mlops 615–621):
     charts = every *.png in eda_output/ (auto-detected via glob — NO hardcoded
     filenames) with name/size_kb/modified, report = _file_info(EDA_REPORT)
  └► renderEda (admin_ml.js 449–495): responsive card gallery, one card per PNG,
     title prettified from the filename, <img src="/admin/ml/eda/<name>">
       └► GET /admin/ml/eda/<filename> → ml_eda_artifact (app/admin.py 518–530):
          secure_filename + .png suffix check + absolute-path containment
          (eda_output/ lives outside static/, so it needs an admin-guarded route)
     plus "Download EDA Report" → /admin/ml/eda-report?download=1 and
     "Open Full Report" → /admin/ml/eda-report (ml_eda_report, app/admin.py 532–544)
```

## 8.5 Pipeline: Data Preprocessing

```
Raw CSVs (data/raw/pest_data.csv + data/raw/weather_data.csv)
  └► POST /admin/ml/run/preprocess → run_admin_task.py 56–58
  └► data_preprocessing.run_preprocessing() (src/data_preprocessing.py 254–281)
       progress prints (261–275): read pest (+count) → read weather (+count) →
       clean (+dropped count) → aggregate → merge → "[Preprocessing] Saved ->
       data/processed/merged_data.csv shape=(…)" (280)
  └► admin_ml.js TASK_STEPS.preprocess (69–78): six steps matched 1:1 to those prints
  └► verification (mlops 389–397): merged_data.csv exists, fresh, parses with
     >0 rows (_csv_shape, 351–359) → verified {Output file, Rows, Columns}
  └► results: task_results (mlops 622–636) counts the REAL files:
     raw_pest_rows / raw_weather_rows (line counts of the two raw CSVs),
     rows/columns of merged_data.csv, rows_removed = raw − processed,
     output_file + _file_info (size, saved-at)
  └► renderPreprocess (admin_ml.js 524–534): Raw Pest Records → Processed
     Records → Rows Removed stat flow (statFlow, 512–522) + green-check
     output-file card (fileCard, 497–510)
```

## 8.6 Pipeline: Feature Engineering

```
merged_data.csv
  └► POST /admin/ml/run/features
  └► BEFORE launch: datasets.backup('rice') (mlops 484–491) — the same
     guarantee as any Dataset Management mutation, because features.csv is the
     managed Rice Training Dataset. The card shows the OVERWRITE warning
     (TASKS['features'].warning, mlops 66–68): manual record edits are replaced.
  └► run_admin_task.py 59–61: _load_merged() (32–43; reuses merged_data.csv or
     runs preprocessing first) → feature_engineering.run_feature_engineering()
     (src/feature_engineering.py 216–244)
       progress prints (223–235) per transform; encoder artifacts written:
       models/severity_thresholds.pkl (134–137 or 152–153),
       models/pest_label_map.pkl + models/pest_categories.pkl (173–175);
       "[Feature Engineering] Saved -> features.csv shape=(…)" (241)
  └► admin_ml.js TASK_STEPS.features (80–91): eight steps matched to those prints
  └► verification (mlops 389–397 + TASK_VERIFY['features'] manifest, 112–115 in
     TASK_OUTPUTS): features.csv + all three encoder artifacts fresh; CSV >0 rows
  └► results: task_results (mlops 637–651): rows/columns, new_features =
     features.csv columns minus merged_data.csv columns (computed from the real
     headers), output-file info, encoder artifact list with sizes/mtimes
  └► renderFeatures (admin_ml.js 536–560): "New Features Created (N)" badges,
     Rows/Columns chips, output-file card, "Encoder Artifacts Updated" list
```

## 8.7 Pipelines: Training & Evaluation

### Train Rice (Decision Tree)

```
data/processed/features.csv (467 records)
  └► POST /admin/ml/run/train_rice
  └► _snapshot_for_rollback('rice') (mlops 475) + pre-run backup (480)
  └► run_admin_task.py 62–66:
       train_model.run_training() (src/train_model.py 126–155)
         prints "[Train] Dataset: N records | Features: […]",
         saves pest_model.pkl (99), severity_model.pkl (118),
         feature_cols.pkl (137), test_split.pkl (143–148 — the held-out rows
         evaluate_model.py reuses so its metrics describe the same split)
       evaluate_model.run_evaluation() (src/evaluate_model.py 177–228)
         prints the "Pest Prediction Model" / "Severity Prediction Model"
         banners with accuracy/precision/recall/F1 + confusion matrix +
         classification report (80–88), 5-fold CV lines (153–155),
         writes models/evaluation_results.json (221)
  └► admin_ml.js TASK_STEPS.train_rice (93–103): seven steps off those markers
  └► verification (TASK_VERIFY['train_rice'], mlops 127–130): pest_model.pkl,
     severity_model.pkl, feature_cols.pkl, evaluation_results.json all fresh,
     and the JSON must actually contain pest-model metrics (398–403).
     NOTE the deliberate TASK_OUTPUTS vs TASK_VERIFY split (126–135):
     pest_categories.pkl belongs to the rice ARCHIVE set (TRACK_FILES) but is
     written by feature engineering, not by training — verifying its freshness
     here would false-fail every run (this exact failure was caught live and
     the rollback restored the previous models correctly).
  └► success → _archive_version('rice', username) (524) → Section 9
  └► results: task_results (mlops 652–659): the full evaluation_results.json
     (accuracy, precision, recall, F1, confusion_matrix, feature_importance,
     cross_validation with fold scores/mean/std/95 % CI) + confusion-matrix
     labels: pest classes loaded from models/pest_categories.pkl — the
     pipeline's own encoder (_rice_labels, 584–594) — and Low/Moderate/High
     for severity; dataset_rows from features.csv
  └► renderRiceReport (admin_ml.js 666–688): per-model metric tiles, CV ± std,
     class-labeled shaded confusion matrices, feature-importance bars, and a
     "Download Metrics (evaluation_results.json)" button (downloadJsonButton,
     650–664 — a client-side Blob of the real report)
  └► refreshTables + animateVersionUpdate refresh Current Model Performance,
     last-trained stamps and Version History in place
```

### Train Mango & Eggplant (Random Forest)

```
data/processed/mango_training.csv + eggplant_training.csv
  (paths hard-coded in src/train_crop_rf.py 164–165)
  └► POST /admin/ml/run/train_crops
  └► _snapshot_for_rollback('crops') + pre-run backup
  └► run_admin_task.py 67–69 → train_crop_rf.run() (src/train_crop_rf.py 163–249)
       prints "[Mango] training pest + severity Random Forests" (186),
       "[Eggplant] …" (211 or 230), "[CropRF] Saved models + report" (242);
       saves crop_feature_cols.pkl (174), mango_pest_categories.pkl (191),
       mango_pest_rf.pkl / mango_severity_rf.pkl (195–196), the eggplant
       models (215–219 multi-class branch, 232 single-class branch), and
       models/crop_models_report.json (241)
  └► admin_ml.js TASK_STEPS.train_crops (105–111): three steps off those markers
  └► verification (TASK_VERIFY['train_crops'], mlops 131–135): only the files
     the script writes UNCONDITIONALLY (crop_feature_cols, both mango RFs,
     eggplant severity RF, the report JSON) — eggplant_pest_rf.pkl is written
     only when >1 eggplant pest class exists, so it is backed up (TASK_OUTPUTS)
     but not freshness-checked; the report must contain both crop sections (404–410)
  └► success → _archive_version('crops', username)
  └► results: task_results (mlops 660–663): the full crop_models_report.json —
     per crop: n_rows, n_real_anchors, pest_classes + class counts,
     pest_model / severity_model each with n_train/n_test, accuracy, precision,
     recall, F1, confusion_matrix, cross_validation, calibration,
     feature_importance
  └► renderCropsReport (admin_ml.js 690–719): per-crop header with Dataset rows
     and Train/Test chips, then the same metric-tile + confusion-matrix +
     feature-importance sections per model, labeled with each crop's own
     pest_classes / severity_classes from the report
```

### Evaluate Rice Models

```
POST /admin/ml/run/evaluate → run_admin_task.py 70–72
  └► evaluate_model.run_evaluation() only (no retraining): reloads the saved
     models + test_split.pkl, recomputes accuracy/precision/recall/F1,
     confusion matrices, feature importances and 5-fold cross-validation,
     rewrites models/evaluation_results.json (221)
  └► TASK_STEPS.evaluate (admin_ml.js 113–121): five steps
  └► verification: evaluation_results.json fresh + contains pest-model metrics
  └► results/rendering: identical path to Train Rice (task_results 652–659,
     renderRiceReport) — metric tiles, labeled confusion matrices, feature
     importance, CV, download button — but no version is archived because
     evaluate has no train_track (TASKS['evaluate'], mlops 95–103)
```

*(There is no ROC metric anywhere in the UI because the pipeline's reports do not
compute one — displaying only what the scripts actually produce is a design rule.)*

## 8.8 The backup system (pre-run backups, rollback, restore-on-failure)

Three complementary mechanisms, all server-side in `app/mlops.py`:

| Mechanism | When | Where on disk | Code |
|---|---|---|---|
| **Pre-run output backup** (new) | before EVERY task launch | `backups/ml_runs/<task>_<YYYYmmdd_HHMMSS>/` — every existing file in `TASK_OUTPUTS[task]`, stored under its BASE_DIR-relative path | `_backup_outputs()` 321–334, called at `start_task` 480; manifest expansion `_manifest_files()` 311–318 |
| **Training rollback snapshot** (original) | before a train task | `models/versions/_rollback_<track>/` — every `TRACK_FILES[track]` file | `_snapshot_for_rollback()` 289–299 (call 475); restore `_rollback()` 302–307 (call 531); snapshot deleted on success (527–528) |
| **Rice dataset backup** (original) | before the `features` task | `backups/datasets/rice/` (same engine as Dataset Management) | `datasets.backup('rice')` via `start_task` 484–491 |

**Restore on failure:** if the subprocess exits non-zero **or output verification fails**, train
tasks get `_rollback()` (previous models copied back over `models/`), and every other task gets
`_restore_outputs(pre_backup_dir)` (mlops 533–535; helper 337–348 walks the backup dir and copies
each file back to its original location). The audit row and the UI `detail` both state
`— previous models restored` / `— previous outputs restored from backup`. Timestamp naming is
uniform: `<task>_<YYYYmmdd_HHMMSS>` for `backups/ml_runs/`, `<track>_v<YYYYmmdd_HHMMSS>` for
version archives, and the shared `stamp` is generated once in `start_task` (469–470) so a run's
log file and backup folder always carry the same timestamp.

## 8.9 Output verification (Success ≠ exit code 0)

`_verify_outputs(task, start_ts)` — `app/mlops.py` 362–414, invoked at 512–518 after the
subprocess exits 0 and **before** any Success is recorded (the job's `phase` flips to
`'verifying'` at 514, which the UI shows as a "Verifying outputs…" badge and an active
"Verifying generated outputs" timeline step):

1. **Existence + freshness** — every entry of `TASK_VERIFY[task]` (126–135) must exist, and its
   mtime must be ≥ run start (5 s clock slack, line 366). Glob entries (the EDA PNGs) require at
   least one freshly generated match (372–376). A file that exists but was NOT rewritten by this
   run fails with `"<file> was not updated by this run"` (380–381).
2. **Content checks per task** (383–410): EDA → count of fresh PNGs + fresh report;
   preprocess/features → the CSV parses and has > 0 data rows (`_csv_shape`, 351–359);
   train_rice/evaluate → `evaluation_results.json` actually contains pest-model metrics;
   train_crops → `crop_models_report.json` contains both the `mango` and `eggplant` sections.
3. **Outcome** — failure returns the exact problem string, which becomes
   `detail = 'output verification failed: …'` (516–518) and triggers the restore path;
   success returns a `verified` dict of real facts (`Charts generated: 12`,
   `Rows: 467`, `Metrics refreshed: evaluation_results.json`, …) that is stored in
   `last_result` (549) and displayed as chips in the results panel.

This is checked in practice: the verification gate caught a real over-strict manifest during
rollout (see 8.7 Train Rice note) and the forced-failure test in the companion report shows a
deliberately broken run being failed, explained and restored.

## 8.10 The result panels (what the user sees after a verified run)

Rendered by `renderResults()` (`admin_ml.js` 417–447) into `#resultsPanel` (`admin_ml.html` 77–93):

- **Summary chips** (`chip()`, 409–415): **Execution Time** (`last_result.elapsed_seconds`,
  measured server-side at mlops 550), every **verified fact** (Charts generated / Rows /
  Columns / Output file / Records processed / Metrics refreshed), **New Version** label,
  **Pre-run Backup** folder, and the **"Outputs verified"** badge (#resVerified, shown only
  when a Success run carries verified facts).
- **Per-task bodies** (8.4–8.7): EDA gallery + report buttons; preprocessing stat-flow +
  output card; feature list + artifacts; training metric tiles, confusion matrices,
  feature-importance bars, **Download** buttons (EDA report download/open via the two
  `/admin/ml/eda-report` modes; metrics JSON via a client-side Blob of the real report).
- **Failure panel**: `#rcError` (finishRun 371–389) with the task label, `detail`
  (exit code / verification problem / restore note) and the console log auto-expanded.
- After a page reload, the server-rendered banner (`admin_ml.html` 96–111) offers
  **View Results** (`#viewLastRunBtn` → `loadResults`, admin_ml.js 846–849), which rebuilds
  the same results view from the current artifacts.

## 8.11 Where the metrics come from

`mlops.current_metrics()` (177–198) reads the **two report files the pipeline already produces** —
`models/evaluation_results.json` (Rice pest + severity) and `models/crop_models_report.json`
(Mango/Eggplant pest + severity) — through `_metric_row()` (165–174): accuracy, precision,
recall, F1, CV mean ± std. This is the same source the Dashboard's Model Performance panel uses
(`app/routes.py` `load_evaluation()`/`load_crop_models()`), so the two pages can never disagree —
and `task_results()` embeds the same `current_metrics()` output as `metrics_table` (609), so the
in-place refresh after a run can never disagree either. `last_trained()` (201–212) reports the
mtimes of `pest_model.pkl` / `mango_pest_rf.pkl`.

---

# SECTION 9 — MODEL VERSIONING

## Directory layout
```
models/
  versions/
    rice_v20260717_020316/       ← archived version (dir name == version_label)
        pest_model.pkl
        severity_model.pkl
        pest_categories.pkl
        feature_cols.pkl
        evaluation_results.json
    crops_v<ts>/                 ← mango_pest_rf.pkl, mango_severity_rf.pkl,
                                   mango_pest_categories.pkl, eggplant_pest_rf.pkl,
                                   eggplant_severity_rf.pkl, eggplant_pest_categories.pkl,
                                   crop_feature_cols.pkl, crop_models_report.json
    _rollback_<track>/           ← transient pre-training snapshot (deleted on success)
```
The exact per-track file lists are `TRACK_FILES` (`app/mlops.py` 35–42) — precisely the artifacts the running app loads for that track, plus the metrics report. (The execution system adds a sibling runtime folder, `backups/ml_runs/<task>_<ts>/`, documented in Section 8.8 — pre-run copies of task outputs, distinct from version archives.)

## What happens on a successful training run — `_archive_version()` (253–298)
1. Copies every `TRACK_FILES[track]` file from `models/` into `models/versions/<track>_v<timestamp>/`.
2. Extracts a compact metrics summary from the freshly written report JSON (`{crop: {model: {accuracy, precision, recall, f1, cv_mean, cv_std}}}`).
3. **Computes the dataset fingerprint(s)** the run consumed via `_current_dataset_fingerprints(track)` (301–307): rice → `{rice: sha256(features.csv)}`; crops → `{mango: …, eggplant: …}`.
4. `UPDATE model_versions SET active = 0 WHERE track = ?` then INSERTs the new row with `active = 1`, `trained_by = <admin username>`, `archive_dir = <relative path>`, **and `dataset_fingerprint = <json>`** → exactly one Active version per track, shown with a green **Active** badge in the ML page's Version History table; earlier versions remain listed as **Archived** and inspectable on disk.

## Fingerprint-based model tracking — why a hash, not a manual flag

```
Dataset file  ──sha256──►  datasets.fingerprint(key)
Train run     ──stores──►  model_versions.dataset_fingerprint  (via _archive_version)
Status check  ──compare──►  fingerprint(key)  vs  active version's stored value
                             match  → Current / Active
                             differ → Ready to Retrain / Needs Retraining
                             none   → treated as Current (no false alarm)
```

- `dataset_matches_model(key)` (mlops 327–340) returns True/False/None; `model_status(track)` (342–361) returns **Active / Needs Retraining / Training / Training Failed** (Training/Failed come from the live job + last result); `training_readiness()` (363–380) bundles, per track, each dataset's `dataset_status` + the model status + a `needs_retrain` flag for the ML page's Training-Readiness panel.
- **Why a fingerprint instead of a boolean "dirty" flag:** a flag must be set on every edit path and cleared on every training path — miss one and it lies. A content hash is *derived from the bytes on disk*, so it is correct by construction: it cannot report "Current" while the file has secretly changed, it self-heals after a retrain (stored hash == file hash again), and it correctly reports "Current" if a file is edited and then reverted to identical bytes. It also needs no schema for "pending changes" — the truth is always recomputable.
- **Explicit retrain:** preparing/editing a dataset only changes the fingerprint (→ Needs Retraining). Models change **only** when an administrator clicks Train Rice / Train Mango & Eggplant. After a successful, verified run, `_archive_version` re-stores the current fingerprint and the badges flip back to Active/Current — reflected live by `admin_ml.js renderReadiness()` without a page reload.

**How the page reflects it (no reload):** archiving only runs after output verification passes (`start_task` inner `_run`, mlops 521–528). The new row reaches the browser inside `task_results().versions` (mlops 611) and `renderVersions()` (admin_ml.js 761–801) rebuilds `#versionsTbody`; `animateVersionUpdate()` (803–820) stages the reveal of those already-committed facts ("Adding new version … → Archiving previous version … → Setting active version … → Version history updated ✓") and flash-highlights the new Active row.

## Rollback on failure
- **Before** training starts, `_snapshot_for_rollback(track)` (289–299, called at `start_task` 475) copies the current model files aside — necessary because the existing training scripts overwrite `models/*.pkl` **in place**, so a crash mid-write could leave corrupt models.
- If the subprocess exits non-zero **or output verification fails (Section 8.9)**, `_rollback()` (302–307, called at 531) copies the snapshot back over `models/` and the audit row records `Failed … previous models restored`. The `model_versions` registry is not touched (no new version existed). Non-training tasks are restored from their pre-run backup instead (`_restore_outputs`, 337–348, called at 534).
- If training succeeds, the rollback snapshot is deleted and the archive becomes the restore point.
- Restoring an **older archived version manually** is a documented file operation (copy the files from `models/versions/<label>/` back into `models/`) — an intentional scope boundary; a one-click rollback button is listed as future work.

---

# SECTION 10 — AUDIT LOG

## The single writer
Every audit row is inserted by **one function**: `log_action(action, target='', status='Success', details='', username=None)` in **`app/db.py` lines 22–43**. It resolves the username from the Flask session automatically, accepts an explicit `username=` for background threads (ML jobs have no request context — they pass the launcher's name) and for failed logins, and deliberately swallows its own errors so auditing can never break the action being audited.

## Complete event catalog (grep `log_action(` to verify)

| Event | Caller | File : line (approx.) |
|---|---|---|
| `Login` (Success / Failed: bad password, inactive account) | `login()` | `app/auth.py` 106–118 |
| `Logout` | `logout()` | `app/auth.py` 129 |
| `User Add` (+ Failed on duplicate) | `users_add()` | `app/admin.py` 90–100 |
| `User Edit` | `users_edit()` | `app/admin.py` 132 |
| `User Password Reset` | `users_reset_password()` | `app/admin.py` 151 |
| `User Deactivate` / `User Activate` | `users_toggle_status()` | `app/admin.py` 176 |
| `User Delete` | `users_delete()` | `app/admin.py` 201 |
| `Dataset Record Add` (+ Failed) | `dataset_row_add()` | `app/admin.py` 263–270 |
| `Dataset Record Edit` (+ Failed) | `dataset_row_edit()` | `app/admin.py` 279–287 |
| `Dataset Record Delete` (+ Failed) | `dataset_row_delete()` | `app/admin.py` 296–303 |
| `CSV Import` (+ Failed) — details now carry the full prepare summary (imported / cleaned / duplicates removed / rejected + backup + resulting status; a schema abort or 0-valid-rows logs Failed) | `dataset_import()` | `app/admin.py` 310–347 |
| `Rejected Rows Download` **(NEW)** | `dataset_rejected()` | `app/admin.py` 350–360 |
| `CSV Export` | `dataset_export()` | `app/admin.py` 373–381 |
| `Database Backup` (+ Failed) | `backups_create()` | `app/admin.py` 427–437 |
| `Database Backup Download` | `backups_download()` | `app/admin.py` 440–449 |
| `Database Restore` (Success / Failed at validation or replacement) | `backups_restore()` | `app/admin.py` 482–519 |
| `ML Task Start: <label>` | `start_task()` | `app/mlops.py` 587 |
| `ML Task Finish: <label>` (Success / Failed — including archived-version label, `output verification failed: …` reasons, rollback / `previous outputs restored from backup` notes) | runner thread `_run()` | `app/mlops.py` 632 |

The execution-system redesign added **no new audit event types** (the Start/Finish pair covers
every run, with richer Finish `details`); the Dataset Management overhaul added exactly **one**
new type — **`Rejected Rows Download`** — and enriched the `CSV Import` details with the full
prepare summary. The read-only view routes (`ml_results`, `ml_eda_artifact`, `ml_eda_report`,
`dataset_status`) are deliberately unaudited: they render files/state already on disk, equivalent
to rendering a page.

## The viewer
`GET /admin/audit` → `audit_page()` (`app/admin.py` 591–628): dynamic WHERE built from three filters (Action / Username / Status, dropdowns populated by `SELECT DISTINCT`), 30 rows/page, newest first → `templates/admin_audit.html`.

---

# SECTION 11 — USER MANAGEMENT

All routes in `app/admin.py`, all POST-only for mutations, all behind the admin blueprint guard, all audited, all confirmed through modals populated by `static/js/admin_users.js`.

| Operation | Route → function (lines) | Behavior & safeguards |
|---|---|---|
| **Create User** | `POST /admin/users/add` → `users_add()` (70–103) | Requires fullname/username/password; role whitelist (`admin`/`user`, anything else coerced to `user`); ≥6-char password enforced server-side; hash via `generate_password_hash()`; duplicate usernames rejected by the DB's `UNIQUE COLLATE NOCASE` constraint, caught as `sqlite3.IntegrityError` → friendly flash. |
| **Edit User** (fullname, role) | `POST /admin/users/<uid>/edit` → `users_edit()` (106–136) | 404 for unknown ids. **Self-role lock:** editing yourself forces `role = <your current role>` server-side (line ~118; the UI also disables the select). **Promote to admin** = choosing `Administrator` in this form. |
| **Reset Password** | `POST /admin/users/<uid>/reset-password` → `users_reset_password()` (139–154) | ≥6 chars; new hash replaces old; verified in tests that the old password stops working immediately. |
| **Deactivate / Reactivate** | `POST /admin/users/<uid>/toggle-status` → `users_toggle_status()` (157–181) | Flips `status`. **Self-protection:** cannot deactivate your own account (line ~164). |
| **Delete** | `POST /admin/users/<uid>/delete` → `users_delete()` (184–205) | **Self-protection:** cannot delete your own account. Past predictions/audit rows keep the username (stated in the confirm dialog). |
| **Protect Last Admin** | `_count_other_active_admins()` (39–44), called from edit (demotion), toggle (deactivation) and delete | If the target is an admin and no **other active** admin exists → refused with a warning flash. Combined with the startup seed (Section 3), administrator lock-out is impossible by construction. |
| **Session invalidation** | `load_logged_in_user()` (`app/auth.py` 21–37) | Because the account row and its `status` are re-checked on **every request**, deactivating or deleting a user kills their already-open session on their next click — verified by an automated test that held two parallel sessions. |

UI detail: the current admin's own row renders its Deactivate/Delete buttons `disabled` with an explanatory tooltip (`admin_users.html`), but the server-side checks are authoritative — direct POSTs are refused too (tested).

---

# SECTION 12 — "PREDICTED BY" (complete flow)

```
Browser: signed in as staff1 → fills the Predict form → POST /predict
  └► @main.before_request _require_login()      (app/routes.py 35–48: request allowed
                                                 because g.user is set)
  └► predict_view()                             (app/routes.py ~949+)
       reads form → dispatches to the UNCHANGED predictors:
         Rice     → src/predict.py::predict()          (Decision Tree)
         Mango    → src/predict_crops.py::predict_mango_ml()   (Random Forest)
         Eggplant → src/predict_crops.py::predict_eggplant_ml()
       └► _save_prediction(                      (call site ~lines 1021–1028)
              crop_type, barangay, month, temp, tempmax, tempmin,
              humidity, rainfall, growth_stage,
              result['predicted_pest'], result['severity'],
              result.get('pest_confidence'),
              predicted_by=session.get('username'))   ← line 1027: the ONLY new argument
            └► _save_prediction()                (app/routes.py 188–203)
                 INSERT INTO predictions (…, predicted_by) VALUES (…, ?)
                 → predictions.db, column added by the ALTER migration
                   (app/__init__.py lines 45–47)

Browser: /history
  └► history()                                  (app/routes.py, unchanged —
                                                 SELECT * flows the new column through
                                                 automatically)
       → templates/history.html
           desktop:  <th> line 154, <td> line 184  → "👤 staff1" or "—" for the
                                                     97 pre-auth NULL rows
           mobile:   card meta line 218
           export:   the existing CSV/Excel export JS reads thead/td generically,
                     so the column appears in exports with zero JS changes
```

Note: `/api/predict` (the JSON endpoint used by the Analytics "ML Outlook") never wrote to the database before this project and still does not — no attribution needed there.

---

# SECTION 13 — NAVIGATION (every page/endpoint)

## New pages & endpoints

| URL | Template | Route function (file) | Access |
|---|---|---|---|
| `/login` (GET, POST) | `login.html` | `auth.login` (`app/auth.py`) | Public (redirects to Dashboard if already signed in) |
| `/logout` | — (redirect) | `auth.logout` (`app/auth.py`) | Both roles |
| `/admin/users` | `admin_users.html` | `admin.users_page` | **Admin** |
| `/admin/users/add` (POST) | — | `admin.users_add` | **Admin** |
| `/admin/users/<uid>/edit` (POST) | — | `admin.users_edit` | **Admin** |
| `/admin/users/<uid>/reset-password` (POST) | — | `admin.users_reset_password` | **Admin** |
| `/admin/users/<uid>/toggle-status` (POST) | — | `admin.users_toggle_status` | **Admin** |
| `/admin/users/<uid>/delete` (POST) | — | `admin.users_delete` | **Admin** |
| `/admin/datasets` | `admin_datasets.html` | `admin.datasets_page` | **Admin** |
| `/admin/datasets/<key>` | `dataset_view.html` | `admin.dataset_view` | **Admin** |
| `/admin/datasets/<key>/rows/add` (POST) | — | `admin.dataset_row_add` | **Admin** |
| `/admin/datasets/<key>/rows/<rid>/edit` (POST) | — | `admin.dataset_row_edit` | **Admin** |
| `/admin/datasets/<key>/rows/<rid>/delete` (POST) | — | `admin.dataset_row_delete` | **Admin** |
| `/admin/datasets/<key>/import` (POST) | — | `admin.dataset_import` (validate/clean/prepare) | **Admin** |
| `/admin/datasets/<key>/export` | file download | `admin.dataset_export` | **Admin** |
| `/admin/datasets/<key>/rejected/<filename>` **(NEW)** | file download | `admin.dataset_rejected` | **Admin** |
| `/admin/datasets/<key>/status` **(NEW, JSON)** | — | `admin.dataset_status` | **Admin** |
| `/admin/backups` | `admin_backups.html` | `admin.backups_page` | **Admin** |
| `/admin/backups/create` (POST) | — | `admin.backups_create` | **Admin** |
| `/admin/backups/download/<filename>` | file download | `admin.backups_download` | **Admin** |
| `/admin/backups/restore` (POST) | — | `admin.backups_restore` | **Admin** |
| `/admin/ml` | `admin_ml.html` | `admin.ml_page` | **Admin** |
| `/admin/ml/run/<task>` (POST) | — | `admin.ml_run` | **Admin** |
| `/admin/ml/status` (JSON) | — | `admin.ml_status` | **Admin** |
| `/admin/ml/results/<task>` (JSON) | — | `admin.ml_results` | **Admin** |
| `/admin/ml/eda/<filename>` (PNG) | — | `admin.ml_eda_artifact` | **Admin** |
| `/admin/ml/eda-report` (view / `?download=1`) | — | `admin.ml_eda_report` | **Admin** |
| `/admin/audit` | `admin_audit.html` | `admin.audit_page` | **Admin** |
| *(error page)* | `403.html` | `errorhandler(403)` in `app/__init__.py` | shown to non-admins |

## Existing pages — protection level changed from *public* to:

| URL | Access now |
|---|---|
| `/`, `/predict`, `/dashboard`, `/crop-intelligence`, `/analytics`, `/history`, `/about` | **Both roles** (login required) |
| `/api/predict`, `/api/analytics/crop-modules` | **Both roles** (JSON 401 when anonymous) |
| `/static/*` | Public (so the login page renders styled) |

## Navbar composition (`templates/base.html`)
- Anonymous: brand + language toggle only.
- Both roles: Home, Predict, Crop Intelligence, Dashboard, Trends & Forecast, History, About, Help, account dropdown (full name, role badge, **Logout**), language toggle.
- Admin additionally: **Administration** dropdown (lines 75–110) → Dataset Management, User Management, ML Management, Backup & Restore, Audit Log. These entries do not exist in the DOM for staff — and even a hand-typed URL hits the server-side 403.

---

# SECTION 14 — SECURITY

| Control | Implementation |
|---|---|
| **Password hashing** | `werkzeug.security.generate_password_hash()` (scrypt under Werkzeug 3) on create/reset/seed; `check_password_hash()` at login (`app/auth.py` 105). No plaintext column, no reversible encryption, no logging of passwords. |
| **Session protection** | Signed cookies via `SECRET_KEY` (env-overridable, `app/__init__.py` 109–111). `session.clear()` **before** writing the new identity at login (session-fixation guard, `app/auth.py` 113). Remember-me = `session.permanent` with a 30-day lifetime; otherwise a browser-session cookie. Logout clears everything. Account existence + `status='active'` re-verified on **every request** (`load_logged_in_user`), so deactivation is immediate. |
| **Role validation** | Role lives in the DB with a `CHECK` constraint; checked server-side in `admin.before_request` and `@admin_required` — never trusted from the client. Navbar hiding is cosmetic on top of that. |
| **403 handling** | Non-admins hitting `/admin/*` → `abort(403)` → branded `403.html`; `/api/*` paths get JSON 403 (both in the guards and in the app-level `errorhandler(403)`, so even an `abort(403)` inside a future API view returns JSON). |
| **Unauthorized redirects** | Anonymous page requests → `302 /login?next=<original path>`; after login the user lands where they were going. `next` is validated by `_safe_next()` — only same-site relative paths (`/x`, never `//host` or absolute URLs) → open-redirect attack neutralized (tested with `?next=https://evil.com`). |
| **Dataset write protection** | Every write path is inside the `admin` blueprint (admin-only). Engine-level: module `threading.Lock` serializes backup→read→mutate→write; positional range guards reject stale row ids; automatic timestamped backup precedes **every** mutation. Regular users have no route whatsoever that touches `data/raw/`, `data/processed/`, `models/` or `predictions.db`. |
| **Dataset validation & staging** | Imports parsed by pandas only (never manual line splitting → quoted commas safe); `utf-8-sig` handles Excel BOMs. A **schema check** (exact names + order, hard-coded per dataset, not derived from disk) hard-aborts a mismatched file with the live file byte-identical. Surviving uploads then go through **value validation + cleaning in a staging DataFrame** (`dataset_validation.clean_and_validate`): numeric bounds, humidity 0–100, non-negative area/rainfall, `tempmax ≥ tempmin`, severity ∈ {0,1,2}, Pest/Disease ∈ taxonomy, Growth_Stage ∈ crop stage map, required-non-empty, exact-duplicate removal — un-fixable rows are **rejected, not silently accepted**, and reported in a downloadable CSV. At least one valid row is required before any replacement, the prepared file is **re-verified after write** (rolled back on failure), and the re-serialized validated DataFrame is written, never raw upload bytes. All reads use `dtype=str, keep_default_na=False` → numeric formatting and blanks survive round-trips byte-for-byte (no silent `1` → `1.0` training-data corruption). |
| **Atomic writes** | CSVs: `.tmp` in the same directory + `os.replace` (atomic same-volume rename on Windows), with a bounded retry against transient sharing violations; leftover temp files cleaned in `finally`. DB restore: temp staged on the same volume + `os.replace`; DB backup via SQLite's backup API (consistent snapshot). |
| **Upload bounding** | `MAX_CONTENT_LENGTH = 16 MB` app-wide (`app/__init__.py` 113). |
| **Path traversal** | Backup downloads **and rejected-rows downloads** (`datasets.rejected_path`): `secure_filename()` + absolute-path containment check; dataset keys validated against the registry (404 otherwise). |
| **Debug/RCE** | `wsgi.py` debug controlled by `FLASK_DEBUG` env (the Werkzeug debugger on `0.0.0.0` would be remote code execution). |
| **Lock-out impossibility** | Last-active-admin guards on demote/deactivate/delete + self-action blocks + the self-healing admin seed at startup + schema re-init after restore. |

---

# SECTION 15 — COMPLETE FILE TREE (added / modified only)

```
B:\PestDASHBOARD\
│   wsgi.py                                (MODIFIED — debug via FLASK_DEBUG env)
│   AUTH_RBAC_IMPLEMENTATION_REPORT.md     (implementation & verification report)
│   AUTH_RBAC_DEVELOPER_AUDIT.md           (this document)
│   predictions.db                         (MIGRATED in place — 3 new tables + 1 new column)
│   EDA_REPORT.md                          (runtime output — regenerated by the EDA task,
│                                           served via /admin/ml/eda-report)
│
├── app\
│       __init__.py                        (MODIFIED — schema, seed, config, wiring,
│                                           dataset_fingerprint migration; 147 lines)
│       routes.py                          (MODIFIED — login gate, predicted_by; 1,316 lines)
│       db.py                              (NEW —  43 lines)
│       auth.py                            (NEW — 133 lines)
│       admin.py                           (NEW — 630 lines; +5 dataset/ML routes since the
│                                           original: rejected-rows, dataset-status, +3 ML)
│       datasets.py                        (NEW — 503 lines; validate/prepare pipeline,
│                                           fingerprint, status, rejected-rows storage)
│       dataset_validation.py              (NEW — 365 lines; value rules + cleaning + prepare,
│                                           reusing feature_engineering / build_crop_datasets /
│                                           pest_taxonomy — no duplicated transforms)
│       mlops.py                           (NEW — 759 lines; execution-system backups,
│                                           verification, results collector + fingerprint layer)
│
├── scripts\
│       run_admin_task.py                  (NEW —  78 lines)
│
├── src\
│       data_preprocessing.py              (MODIFIED — additive progress prints only; 285 lines)
│       feature_engineering.py             (MODIFIED — additive progress prints only; 249 lines)
│
├── templates\
│       base.html                          (MODIFIED — role-aware navbar; 275 lines)
│       history.html                       (MODIFIED — Predicted By column, +3 places)
│       login.html                         (NEW —  77 lines)
│       403.html                           (NEW —  25 lines)
│       admin_users.html                   (NEW — 267 lines)
│       admin_datasets.html                (NEW — 169 lines; status badges, prepare summary,
│                                           rejected-rows download, weather note)
│       dataset_view.html                  (NEW — 176 lines; sectioned Add/Edit modal mount)
│       admin_backups.html                 (NEW — 149 lines)
│       admin_ml.html                      (NEW — 321 lines; execution system + Training-Readiness panel)
│       admin_audit.html                   (NEW — 126 lines)
│
├── static\
│   ├── css\
│   │       style.css                      (MODIFIED — ML execution block + dataset record-modal
│   │                                       block; 615 lines)
│   └── js\
│           main.js                        (MODIFIED — EN+FIL i18n keys incl. ML console keys; 1,097 lines)
│           login.js                       (NEW —  12 lines)
│           admin_users.js                 (NEW —  57 lines)
│           admin_datasets.js              (NEW — 400 lines; sectioned record editor + inline validation)
│           admin_backups.js               (NEW —  29 lines)
│           admin_ml.js                    (NEW — 917 lines; execution engine + readiness rendering)
│
├── data\processed\_dataset_state\         (runtime output — per-dataset status/summary JSON)
│
├── backups\                               (runtime output — created automatically)
│   ├── datasets\<rice|mango|eggplant|weather>\   pre-mutation CSV backups + rejected_<ts>.csv reports
│   ├── database\                          predictions_backup_*.db / predictions_pre_restore_*.db
│   └── ml_runs\<task>_<timestamp>\        pre-run copies of every file an ML task
│                                          may overwrite (restore source on failure)
│
├── eda_output\                            (runtime output — *.png regenerated by the EDA
│                                           task, served via /admin/ml/eda/<filename>)
│
├── logs\
│   └── ml\                                (runtime output — one log per ML task run;
│                                           streamed live by /admin/ml/status)
│
└── models\
    └── versions\                          (runtime output — archived model versions
                                            <track>_v<timestamp>\ + transient _rollback_<track>\)
```

Untouched (by design): everything in `src/` **except the two additive-print files above**, all dataset filenames, all live model filenames, `requirements.txt`, all other templates and JS.

---

# SECTION 16 — IMPLEMENTATION STATISTICS

| Metric | Count |
|---|---|
| New Python files | **7** (`app/db.py` 43, `app/auth.py` 133, `app/admin.py` 630, `app/datasets.py` 503, `app/dataset_validation.py` 365, `app/mlops.py` 759, `scripts/run_admin_task.py` 78) — 2,511 lines |
| Modified Python files | **5** (`app/__init__.py`, `app/routes.py`, `wsgi.py`, plus additive-prints-only `src/data_preprocessing.py`, `src/feature_engineering.py`) |
| New HTML templates | **8** (`login` 77, `403` 25, `admin_users` 267, `admin_datasets` 169, `dataset_view` 176, `admin_backups` 149, `admin_ml` 321, `admin_audit` 126) — 1,310 lines |
| Modified templates | **2** (`base.html`, `history.html`) |
| CSS files changed | **1** (`style.css` — ML execution block + dataset record-modal block; 615 lines) |
| JS files changed | **6** (5 new: `login` 12, `admin_users` 57, `admin_datasets` 400, `admin_backups` 29, `admin_ml` 917 = 1,415 lines; 1 modified: `main.js` — auth/RBAC + ML-console keys × EN/FIL) |
| Routes added | **28** (2 auth + 26 admin: 6 users, **9 datasets** — page, view, add, edit, delete, import, export, rejected, status — 4 backups, **6 ML** — page, run, status, results, eda artifact, eda report — 1 audit) |
| Existing routes newly protected | **9** (7 pages + 2 APIs on the `main` blueprint) |
| Decorators / hooks added | **2 decorators** (`@login_required`, `@admin_required`) + **3 `before_request` hooks** (app-level user loader, `main` login gate, `admin` role gate) + **1 context processor** + **1 error handler** (403) |
| Database tables added | **3** (`users`, `audit_log`, `model_versions`) + **2 new columns** (`predictions.predicted_by`, `model_versions.dataset_fingerprint`) |
| Audit event types | **18** (Section 10 catalog — `Rejected Rows Download` added by the Dataset Management overhaul; the ML Finish and CSV Import `details` also got richer) |
| ML execution-system surface | 6 task step-timelines (`TASK_STEPS`), 2 output manifests (`TASK_OUTPUTS`/`TASK_VERIFY`), 3 backup/restore mechanisms, 1 verification gate, 5 result renderers, 3 new read-only routes |
| Dataset validation / fingerprint surface | 1 value-rules engine (`dataset_validation`: `clean_and_validate`/`prepare`/`prepare_row`), staged `prepare_import` pipeline, rejected-rows reporting, 6 dataset statuses + 4 model statuses, SHA-256 fingerprint stored in `model_versions.dataset_fingerprint`, `training_readiness()` per track, sectioned record editor |
| Data Understanding (EDA) surface *(2026-07-21)* | 1 read-only analysis engine (`eda_analysis.get_eda`), **14 computed research sections × 4 datasets**, 2 admin-only routes (page + JSON), 1 template + 1 JS renderer + 1 CSS block, fingerprint-cached, **0 new dependencies**, **0 DB/schema/model changes** |
| Data Preparation surface *(Phase 3, 2026-07-21)* | 1 read-only analysis engine (`data_preparation_analysis.get_preparation`), **16 computed preparation sections × 4 datasets**, 2 admin-only routes (page + JSON), 1 template + 1 JS renderer + 1 CSS block, deep-links to existing Prepare/Retrain (no new mutating route), fingerprint+model-version-cached, **0 new dependencies**, **0 DB/schema/model/preparation-logic changes** |
| Model Understanding surface *(Phase 4, 2026-07-22)* | 1 read-only analysis engine (`model_analysis.get_model_understanding`), **16 sections × 3 model tracks**, 4 admin-only routes (page + JSON + figure + export), 1 template + 1 JS renderer + 1 CSS block + a header link on ML Management, reads the existing metric reports and derives only per-class/CM breakdowns + training duration, version+mtime-cached, **0 new dependencies**, **0 training/model/evaluation/DB/schema/route changes** |
| Prediction Intelligence surface *(Phase 5, 2026-07-22)* | 1 read-only analysis engine (`prediction_analysis`), **10 sections per stored prediction**, 4 admin-only routes (page + list + JSON + export), 1 template + 1 JS renderer + 1 CSS block, reuses the project's own pure explanation/advice generators + stored model metrics + prepared training data (nearest-neighbour), id+fingerprint+version-cached, **0 new dependencies**, **never loads a `.pkl` / re-runs a prediction**, **0 prediction/model/dataset/DB/route changes** |
| Research Validation & Reporting surface *(Phase 6, 2026-07-22)* | 1 read-only **aggregation** engine (`research_analysis.get_research_report`), **10 research sections**, 3 admin-only routes (page + JSON + export), 1 template + 1 JS renderer + 1 CSS block, composes the Phase 2–5 engines (no new computation), 7 Markdown/CSV report types, fingerprint+version+prediction-count-cached, **0 new dependencies**, **0 data/model/prediction/DB/route changes** — completes the six-phase CRISP-DM cycle |
| System Excellence & Deployment Readiness surface *(Phase 7 / RC1, 2026-07-22)* | 1 read-only **diagnostics** engine (`system_health.get_system_report`), **10 health/readiness sections**, 4 admin-only routes (page + JSON + whitelisted doc viewer + export), 1 template + 1 JS renderer + 1 CSS block, file/DB/config checks + reuse of the Phase 2–6 engines, **never loads/executes a model or runs a prediction** (grep-verified), computed live, **0 new dependencies**, **0 data/model/prediction/DB/route changes** — Release Candidate RC1 |
| Automated verification checks passed | **103** (original auth/RBAC suite) + **35 browser checks + API/failure-path checks** (execution system) + **dataset validate/prepare/fingerprint/RBAC/modal end-to-end checks** (2026-07-21, see `AUTH_RBAC_IMPLEMENTATION_REPORT.md` §10) |

---

## One-paragraph defense summary (memorize this)

> "We added authentication and two-role RBAC without touching any ML algorithm, dataset file name, or existing URL. Identity is plain Flask sessions over a `users` table in the existing SQLite database, with scrypt-hashed passwords. Enforcement is server-side at three layers — a per-request user loader, a login gate on the public blueprint, and a role gate on the admin blueprint — so hiding links is cosmetic, not the control. Administrators additionally get a full Dataset Management pipeline: uploads and record edits are validated and cleaned in a staging copy (value ranges, categories, cross-field checks, duplicate removal), un-fixable rows are rejected into a downloadable report rather than silently accepted, and only then — after an automatic backup, atomic write and post-write verification — does the live file change; Rice's 'Prepare' reuses our own `feature_engineering.py` to re-derive the engineered columns. Whether a deployed model still matches its dataset is answered by a SHA-256 fingerprint stored at training time and compared against the file on disk, not a manual flag that could drift — so a dataset shows 'Ready to Retrain' and the model 'Needs Retraining' the moment it changes, and retraining stays a separate, explicit administrator action. The Weather dataset is intentionally analytics-only and never marks a model stale. They also get one-click database backup and validated restore, and an ML console that runs our existing pipeline scripts in a background subprocess with a live console, a marker-driven step timeline, and — critically — output verification, so 'Success' is reported only after the expected files are confirmed to exist and to have been rewritten by that very run; failures restore the previous state automatically. Successful training runs are versioned with metrics, trainer and dataset fingerprint recorded, and everything lands in a complete audit trail. Nothing in the UI is simulated. The auth suite is backed by 103 automated end-to-end checks, the execution system by 35 real-browser checks plus a forced-failure restore test, and the dataset validate/prepare/fingerprint work by an end-to-end suite covering validation, rejection, fingerprint lifecycle, RBAC 403s and the sectioned editor. Finally, for CRISP-DM's Data Understanding phase we added an admin-only, read-only EDA module that recomputes fourteen research sections live from each of the four datasets — never modifying anything — so the data itself is defensible before feature engineering and modelling; and for the Data Preparation phase, a second admin-only, read-only module that computes sixteen sections explaining exactly how each raw dataset becomes a model-ready training table — the validation rules, cleaning actions, engineered-feature formulas, the leakage-safe feature selection, the target construction, a transparent readiness assessment and full data lineage — reusing the real pipeline modules and deep-linking to the existing Prepare/Retrain workflows rather than duplicating them, so the preparation itself is defensible without changing a single line of preprocessing logic; and for the Modeling phase, a third admin-only, read-only Model Understanding module that reads the metric reports the training pipeline already produced and explains, per model track, why the algorithm was chosen, its exact configuration, its feature importance, confusion matrices with per-class precision/recall/F1 derived from those matrices, cross-validation, an honestly-disclosed overfitting proxy, the Rice three-way comparison, version and training history, and its limitations — training nothing, recomputing no existing metric, and touching no training script, model file, dataset or existing route; and for the Evaluation phase, a fourth admin-only, read-only Prediction Intelligence module that explains each already-recorded prediction — why the model produced it (reusing the project's own agronomic explanation rules), which features matter, how confident and reliable it is, its nearest historical records, and educational decision-support guidance — without ever loading a model, re-running a prediction, or modifying any prediction, dataset, model or route; then a Research Validation & Reporting layer that aggregates all five modules into one centralized, read-only research report — dataset provenance, experiment history, a unified model comparison, reproducibility with fingerprints, a transparent validation composite, disclosed limitations, contributions, exportable summaries and a thesis-defence summary — completing the six-phase CRISP-DM cycle as admin modules; and finally a System Excellence & Deployment Readiness dashboard that verifies the whole platform is healthy and release-ready via file/DB/config diagnostics and reuse of the earlier engines — health cards, integrity and diagnostics checklists, a deployment-readiness score, a documentation centre, a maintenance centre, live system metrics, a thesis-defence mode and a final release checklist (RC1 100%) — all strictly additive, never loading a model, running a prediction, retraining, or changing any data, model, prediction or existing route."

---

# SECTION 14 — DATA UNDERSTANDING (EDA) MODULE (2026-07-21)

**CRISP-DM phase:** Phase 2 — Data Understanding. **Research purpose:** for the thesis *"Predictive Modeling for Pest and Crop Disease Outbreaks Using Data Science: A Localized Study in Balanga City, Bataan,"* it replaces the static, Rice-only EDA (`eda.py` → PNGs) with an interactive, dynamically-computed exploration of **all four** managed datasets so data-quality, imbalance, seasonality and leakage are visible and defensible.

## 14.1 What was added (all additive)
- **Backend engine:** `app/eda_analysis.py` — `get_eda(key)` (Section 1 catalog). Pure computation, JSON-serialisable, fingerprint-cached, **read-only**.
- **Routes** (`app/admin.py`, inside the existing admin-only blueprint):
  - `GET /admin/eda` → `eda_page()` renders `admin_eda.html` (page shell).
  - `GET /admin/eda/<key>/data` → `eda_data()` validates the key (`_dataset_or_404`), then `jsonify(eda_analysis.get_eda(key))`. No audit write — read-only, consistent with `dataset_profile`/`dataset_status`.
- **Frontend:** `templates/admin_eda.html` + `static/js/eda_dashboard.js` + an appended `static/css/style.css` block. Nav: one item in the Administration dropdown (`base.html`).

## 14.2 The fourteen sections and their statistical methods
1. **Overview** — rows, columns, dtype histogram, `memory_usage(deep=True)`, on-disk size, missing cells, duplicate rows, date coverage, #classes, #features, real/synthetic split.
2. **Descriptive statistics** — count, mean, median, mode, min, max, std, variance, Q1, Q3, IQR per numeric column (pandas).
3. **Missing values** — per-column count/% + `problematic` flag (≥ 20 %); horizontal bar chart.
4. **Duplicates** — `duplicated()` count, %, inspectable sample. **Analysis only — never deleted.**
5. **Distributions** — `numpy.histogram` for temp/humidity/rainfall/area + category counts for pest/growth-stage/month/severity/crop.
6. **Correlation** — Pearson matrix (`DataFrame.corr`) over non-constant numeric columns → CSS-grid heatmap + strongest ± pairs. **Observed association only; no causation.**
7. **Outliers** — IQR rule (Q1 − 1.5·IQR, Q3 + 1.5·IQR): per-feature outlier count/%, whiskers, boxplot spread bar.
8. **Class distribution** — severity/pest/stage/crop counts + imbalance ratio (max/min) with majority/minority.
9. **Seasonality** — wet (Jun–Nov) vs dry, monthly & yearly trends, season×severity, season×pest (crosstabs).
10. **Crop-specific** — most common pest, severity split, weather summary, monthly trend, growth-stage analysis (per crop dataset).
11. **Feature relationships** — mean feature value grouped by severity + Pearson r (temp/humidity/rainfall/area/growth-stage) + month-vs-outbreak. **Observed, not causal.**
12. **Leakage screening** — flags model features with |corr(feature, severity)| ≥ 0.85; always surfaces the structural Area_Affected↔severity note (it is *not* a model input). **Warnings only.**
13. **Insights** — sentences generated strictly from the computed statistics (largest dataset, seasonal dominance, strongest severity correlate, high-severity share, duplicate/completeness notes). None hand-written.
14. **Limitations** — computed where possible (small-n, imbalance ratio, missing values, synthetic share) + documented structural facts (no barangay column, no soil variables; weather analytics-only).

## 14.3 Architecture decisions
Mirrors the proven Dataset Intelligence pattern — pure engine → thin JSON route → template shell → JS renderer. The engine reuses `datasets`, `dataset_dictionary`, `dataset_validation` and `pest_taxonomy` (no duplicated contracts). Cached by the **combined dataset fingerprints**, so any import/edit invalidates automatically. Weather (no pest/severity/stage/crop columns) returns `available:false` on the target-dependent sections; the client hides those sections *and* their jump-nav links. A known Chart.js pitfall was fixed during verification: canvases are appended to the DOM **before** `new Chart()` measures them (a canvas created inside a detached/`display:none` element paints at 0×0).

## 14.4 Security implications
No new RBAC surface — both routes sit inside `admin.before_request` (anonymous → login redirect; non-admin → **403**). Unknown dataset key → **404**. The engine is strictly **read-only**: it never writes a file, calls `prepare()`, touches a model or the DB, and adds no external dependency or CDN.

## 14.5 Database changes
**None.** No table, column or migration was added or altered.

## 14.6 Testing performed
- **Engine:** `get_eda()` returns for all four datasets and serialises with no NaN; values cross-checked against independent pandas (duplicate count 1; humidity mean 79.81 / std 10.40 / IQR 10.35; rainfall~severity r 0.649; Area_Affected IQR outliers 0 — exact).
- **Routes (Flask test client):** admin `/admin/eda` 200; `/admin/eda/<key>/data` 200 for rice/mango/eggplant/weather; unknown key 404; anonymous → login redirect; staff (role `user`) **403** on both.
- **Browser (Chrome):** all sections render across datasets (histograms, category/severity bars, doughnut, line, stacked season bars, boxplot spreads, correlation heatmap); the Weather switch correctly drops the four target-only sections from page and jump-nav; **zero console errors**.

## 14.7 Regression verification
All seven DSS pages and all admin pages (Datasets, Users, ML, Backups, Audit, dataset profile/view) return 200 after the change; the Dashboard was visually confirmed. **No file under `data/` or `models/` changed during testing** (verified by mtime) — the module is confirmed read-only. The pre-existing static EDA gallery in ML Management is untouched.

## 14.8 Limitations & future improvements
- Correlations/relationships are observed statistics on a hybrid synthetic-over-real-weather dataset — illustrative, not field-validated causation.
- The Weather dataset is a small recent 15-day sample; the module reports whatever the file currently holds.
- **Phase 3 suggestions:** bivariate scatter explorer; per-barangay geographic coverage once official records expand; "export EDA summary" (PDF/Markdown); optional cross-dataset comparison view.

---

# SECTION 15 — DATA PREPARATION & FEATURE ENGINEERING MODULE (Phase 3, 2026-07-21)

**CRISP-DM phase:** Phase 3 — Data Preparation. **Research purpose:** make the project's **existing** preparation pipeline transparent, reproducible and defensible for the thesis defence, answering the ten preparation questions (raw source, validation rules, cleaning, affected rows/values, features selected/engineered/excluded, target, readiness, which prepared version fed the model).

## 15.1 Scope discipline (what it does NOT do)
The module **exposes, explains, compares and documents** the pipeline. It does **not** redesign preprocessing/feature-engineering, does **not** add a second preparation button, and changes **no** preparation, ML, prediction, fingerprint, DB-schema, auth or RBAC behaviour. *Validate & Prepare* and *Retrain* are plain links to the existing `/admin/datasets` and `/admin/ml` routes (all confirmation/authorization/fingerprint/audit behaviour preserved). Honest observations (Rice Prepare regenerates encoder `.pkl`s via `SELF_PERSISTS`; the Rice pest model excludes `climate_coverage` rows) are surfaced as notes, not code changes.

## 15.2 Files
- **New:** `app/data_preparation_analysis.py` (engine, Section 1), `templates/admin_data_preparation.html`, `static/js/data_preparation_dashboard.js`, `PROJECT_ROADMAP.md`.
- **Modified:** `app/admin.py` (+2 read-only routes), `templates/base.html` (+1 nav item), `static/css/style.css` (+`/* Data Preparation & Feature Engineering module */` block), `static/js/main.js` (+`nav-dataprep`/`nav-eda` EN+FIL).

## 15.3 Routes (inside the `admin.before_request` admin-only guard)
- `GET /admin/data-preparation` → `data_preparation_page()` renders the shell.
- `GET /admin/data-preparation/<key>/data` → `data_preparation_data()` validates the key (`_dataset_or_404`) then `jsonify(data_preparation_analysis.get_preparation(key))`. No audit write (read-only, consistent with `/profile`, `/eda/<key>/data`).

## 15.4 The sixteen sections & their sources
Overview (profile+status+computed readiness) · CRISP-DM pipeline map (real stages, contract columns, state row counts) · raw-vs-prepared (`datasets.read_state` else "Not tracked") · cleaning actions (real transforms, modify/impute/flag/remove) · missing-value strategy (genuine-zero/blank/unavailable/N-A/imputed) · duplicate handling (exact + key-field, retention reasoning) · data-type conversion · feature-engineering registry (formulas read from `feature_engineering`) · feature selection/exclusion (`dataset_dictionary` roles + leakage-risk + prediction-time availability; Area_Affected flagged excluded) · target construction (causal severity vs dormant quantile fallback via `severity_thresholds.pkl`) · encoding & scaling (honest "no scaling — trees are scale-invariant") · read-only prepared preview (role badges, no paths) · readiness assessment (Passed/Warning/Failed/N-A checks + visible score) · warnings & limitations · data lineage (fingerprints, model version, upstream chain) · research summary.

## 15.5 Statistical / transformation & feature-engineering methods exposed
Value-range & cross-field validation, label canonicalisation, month→int, numeric coercion, exact-dedup, documented median/climatology imputation (from `data_preprocessing`); engineered `temp_range`, `humidity_risk` (0/1/2 at 70/85%), `season` (wet Jun–Nov), `growth_stage_enc` (ordinal), `pest_label` (alphabetical) — all read from `feature_engineering`; the 10-feature contract from `train_model.FEATURE_COLS`; the causal severity target. **Feature inclusion/exclusion rule:** included == `FEATURE_COLS` exactly; targets = severity + pest_label; Area_Affected excluded as a post-outbreak effect of severity (leakage), consistent with the Phase-2 leakage screening. **Target-construction rule:** severity is a generated latent cause passed through (`method='causal_generated'`); the legacy Area_Affected-quantile path is dormant.

## 15.6 Data lineage & fingerprint/caching behaviour
Lineage ties raw identity+fingerprint → prepared identity+fingerprint → prep timestamp/status → prep & FE module → associated `model_versions` row (via `mlops.active_versions`/`dataset_fingerprint_for`) → retrain-required flag, plus the informational upstream chain (Rice/crops). The payload is cached by `_signature()` = combined dataset fingerprints + active model versions, so an import/edit **or** a retrain invalidates it automatically.

## 15.7 Security implications
No new RBAC surface — both routes admin-only via the blueprint guard (anonymous → login; non-admin → 403). Dataset keys validated against the registry (unknown → 404). Strictly read-only; only the existing protected routes mutate, reached via plain links. The JSON exposes no stack traces, secrets, env vars or absolute filesystem paths (basenames only, enforced in the engine). No new dependency/CDN; CSRF/auth/audit/file-validation untouched.

## 15.8 Testing performed
- **Engine:** returns and is JSON-serialisable (no NaN, no path leak) for all four datasets; cross-checked vs pandas + the training contract (included == `FEATURE_COLS`; targets severity+pest_label; Area_Affected excluded; severity 155/120/192; duplicate count 1).
- **Routes (test client):** admin page 200; JSON 200 for all four; unknown key 404; anonymous → redirect; staff → 403 on both.
- **Read-only proof:** mtimes under `data/`/`models/` unchanged before/after viewing all four; cache returns the same object for an unchanged signature.
- **Browser (Chrome):** all 16 sections render for every dataset (DOM-verified present with content; all four canvases sized and drawing — overview tiles, CRISP-DM stage strip, cleaning/dtype/duplicate/selection/preview tables, missing bar, feature-role doughnut, target pest+severity bars visually confirmed); Weather greys stages 5–8 and shows "Not applicable" on the four crop-only sections; **zero console errors**. (Programmatic-scroll assertions were inconclusive due to an automation-harness `window.scrollY` quirk; wheel-scroll/layout are correct.)

## 15.9 Regression verification & confirmations
All DSS + admin pages (Dataset Management, Dataset Intelligence, EDA, ML Management, Prediction, Dashboard, Crop Intelligence, Trends, History, Users, Audit, Backups) return 200; login/logout unaffected. **Raw dataset changed:** no. **Prepared dataset changed:** no. **Model changed:** no. **DB schema changed:** no. **Auth/RBAC changed:** no. **Existing preparation behaviour changed:** no. **All four datasets tested:** yes. **Browser console errors:** none.

## 15.10 Limitations & future work
`read_state` is empty until a UI import runs, so raw-vs-prepared / cleaning affected-counts honestly show "Not tracked by the current pipeline" for datasets seeded outside the web UI. The module is descriptive and never claims preprocessing guarantees model accuracy. **Phase 4 (Modeling):** delivered — see SECTION 16.

---

# SECTION 16 — MODEL UNDERSTANDING MODULE (Phase 4, 2026-07-22)

**CRISP-DM phase:** Modeling. **Research purpose:** explain the project's **existing** trained models (how built, why the algorithm, how trained/evaluated, reliability, limitations) for the thesis defence, from the metric reports the pipeline already produced.

## 16.1 Scope discipline (what it does NOT do)
Exposes, visualizes, documents and explains — never trains, retrains, loads or scores a model, recomputes an existing metric, or modifies any training script, model algorithm, model file, evaluation logic, dataset, DB schema, fingerprint or existing route. User-confirmed decisions: a **new dedicated page** (ML Management execution console untouched) and the **CV-vs-test overfitting proxy** (training accuracy is not recorded — disclosed).

## 16.2 Files
- **New:** `app/model_analysis.py` (engine, Section 1), `templates/admin_model_understanding.html`, `static/js/model_understanding_dashboard.js`.
- **Modified:** `app/admin.py` (+4 read-only routes), `templates/base.html` (+1 nav item), `templates/admin_ml.html` (+1 header link), `static/css/style.css` (+`/* Model Understanding module */` block), `static/js/main.js` (+`nav-model` EN+FIL), `PROJECT_ROADMAP.md` (Phase 4 complete).

## 16.3 Routes (inside the `admin.before_request` admin-only guard)
- `GET /admin/model-understanding` → `model_understanding_page()` renders the shell.
- `GET /admin/model-understanding/<track>/data` → validates track ∈ {rice,mango,eggplant} (else 404); `jsonify(model_analysis.get_model_understanding(track))`. No audit write.
- `GET /admin/model-understanding/figure/<name>` → serves a `comparison_output/*.png` (secure_filename + `.png` + path-containment; traversal → 404).
- `GET /admin/model-understanding/<track>/export/<kind>` → `send_file` a Markdown/CSV generated from the payload (kind ∈ summary/evaluation/training/metrics_csv; logs one `Model Report Export` row; no model regenerated).

## 16.4 The sixteen sections & sources
Overview (versions/status/size/duration) · Why This Algorithm (methodology facts) · Training Configuration (`rf_params.json` + documented DT constants) · Model Pipeline · Feature Importance · Confusion Matrix (+ per-class TP/FP/TN/FN derived from the matrix) · Performance (per-class precision/recall/F1 + macro/weighted **derived from the stored confusion matrices**) · Cross-Validation · Overfitting (CV-vs-test proxy, disclosed) · Comparison (Rice 3-way `model_comparison.json` + 7 `comparison_output` figures; crops → RF calibration) · Version History (`list_versions`) · Training History (paired `audit_log` Start→Finish) · Limitations · Insights · Export · Help.

## 16.5 Metrics reused vs computed
*Reused as-is:* accuracy/precision/recall/F1, confusion matrices, feature importances, cross-validation, calibration, comparison, class labels, version registry. *Computed (did not exist), all read-only:* per-class precision/recall/F1, macro/weighted averages, per-class TP/FP/TN/FN (from stored CMs — verified against manual computation); training duration (paired audit timestamps); model file sizes; overfitting classification (CV + test only).

## 16.6 Architecture & caching
Pure engine → thin JSON route → template → Chart.js renderer. Cached by `_signature()` = active model-version labels + primary model-file mtimes, so a retrain invalidates it. JSON scrubbed to plain Python (no NaN, no absolute paths).

## 16.7 Security
All four routes admin-only via the blueprint guard (anonymous → login; non-admin → 403). Track allow-list (unknown → 404); figure path-containment (traversal → 404); export limited to four fixed kinds. No stack traces/secrets/paths in responses. No new dependency/CDN.

## 16.8 Testing & confirmations
Engine returns JSON-safe (no NaN/paths) for all three tracks; reused values equal source JSON; per-class-from-CM verified manually; overfitting uses CV+test only. Routes (test client): page 200; JSON 200 ×3; unknown 404; figure 200 + traversal 404; export file; bad kind 404; anonymous redirect; staff 403 ×all. Read-only proof: mtimes under `models/`/`data/`/`comparison_output/` unchanged. Browser: all 16 sections + 4 canvases render across tracks; confusion-matrix grid, per-class table, CV bars, comparison figures (probe 3252×1691) and Pest/Severity toggle confirmed; ML Management intact with the new link; **zero console errors**. **Confirmations:** training logic changed **no**; model/eval/dataset/schema/fingerprint/prediction/existing-routes changed **no**; all 3 tracks tested **yes**; console errors **none**; no retraining on page load.

## 16.9 Regression note (pre-existing, out of scope)
`/analytics` returns a **pre-existing 500** unrelated to Phase 4 — a pandas frequency error in `src/analytics.py` `_monthly_series` (`s.index.freq = 'MS'` on a gapped monthly index). The traceback has no Phase-4 frames, `analytics.build_all()` fails identically standalone, and no Phase-4 file references analytics. Left unmodified under Phase 4's read-only mandate; safest fix (a separate change): `try/except` around the `freq` assignment or `s.asfreq('MS')`.

## 16.10 Limitations & future work
Training accuracy is not recorded (CV-vs-test proxy, disclosed); crops have no stored head-to-head comparison (RF-only; 3-way is Rice); export is Markdown/CSV (no PDF generator); Mango/Eggplant share the "crops" track. **Phase 5 (Evaluation):** delivered — see SECTION 17.

---

# SECTION 17 — PREDICTION INTELLIGENCE MODULE (Phase 5, 2026-07-22)

**CRISP-DM phase:** Evaluation & decision support. **Research purpose:** answer *"why did the model predict this?"* for the **existing stored predictions**, turning raw ML outputs into transparent, explainable, defensible decision support.

## 17.1 Scope discipline (what it does NOT do)
Explains STORED predictions only — never trains, re-runs a model (no `.pkl` load, no `model.predict`), or modifies any prediction, dataset, model, DB or existing route. User-confirmed: explanations from **stored outputs + reuse of the pure generators**; Similar Historical Records via **nearest-neighbour over the prepared training datasets**.

## 17.2 Files
- **New:** `app/prediction_analysis.py` (engine, Section 1), `templates/admin_prediction_intelligence.html`, `static/js/prediction_intelligence_dashboard.js`.
- **Modified:** `app/admin.py` (+4 read-only routes), `templates/base.html` (+1 nav item), `static/css/style.css` (+`/* Prediction Intelligence module */` block), `static/js/main.js` (+`nav-predint` EN+FIL), `PROJECT_ROADMAP.md` (Phase 5 complete).

## 17.3 Routes (inside the `admin.before_request` admin-only guard)
- `GET /admin/prediction-intelligence` → page shell.
- `GET /admin/prediction-intelligence/list` → `jsonify(prediction_analysis.list_predictions(q, limit))` (selector; `?q=` search).
- `GET /admin/prediction-intelligence/<int:pid>/data` → `abort(404)` if the id is missing else `jsonify(...)`. No audit write.
- `GET /admin/prediction-intelligence/<int:pid>/export/<kind>` → `send_file` a Markdown/CSV (kind ∈ report/csv; bad kind → 404; logs one `Prediction Report Export` row; no model re-run).

## 17.4 The ten sections & sources
Summary (stored row + version/fingerprint + staleness caveat) · Explanation (reuse `predict._build_explanation` / `rule_based._build_*_explanation`) · Feature Contribution (stored model `feature_importance` × this prediction's inputs) · Confidence (band + `training_ranges.json` OOD) · Similar Historical Records (normalised nearest-neighbour over the prepared CSV) · Decision Support (severity-scaled educational recommendations + reused expert advice + disclaimer) · Reliability (reuse Phase-4 `model_analysis`) · Lineage (CRISP-DM strip) · Research Notes (auto paragraph) · Export (Markdown/CSV).

## 17.5 Prediction interpretation methods
Reuse of the project's documented agronomic explanation rules (NOT a re-run model); global model feature importance × context (deliberately no per-sample SHAP/LIME); std-normalised Euclidean nearest-neighbour over the prepared features (verified vs manual pandas); confidence-band interpretation + `training_ranges.json` OOD screening; Phase-4 cross-validated metrics for reliability.

## 17.6 Architecture & caching
Pure engine → thin JSON routes → template → Chart.js renderer. Cached by (prediction id + dataset fingerprints + active model versions): the prediction row is immutable, but a retrain/dataset change refreshes reliability and similar-records. JSON scrubbed to plain Python (no NaN, no absolute paths).

## 17.7 Security
All four routes admin-only via the blueprint guard (anonymous → login; non-admin → 403). Unknown id → 404; `int` route converter blocks path abuse; export limited to two fixed kinds (bad kind → 404). No stack traces/secrets/paths in responses. No new dependency.

## 17.8 Testing & confirmations
Engine returns JSON-safe (no NaN/paths) for Rice/Mango/Eggplant predictions; unknown id → `exists:false`; explanation equals the reused generator output; feature importance equals source JSON; nearest-neighbour top similarity/pest verified vs manual pandas (Mango 46.3% / Anthracnose — exact); **no `.pkl` loaded**. Routes (test client): page 200; `/list` 200 (97; `?q=mango` → 45); `/<id>/data` 200; unknown 404; export file; bad kind 404; anonymous redirect; staff 403 ×all. Read-only proof: `models/`/`data/` mtimes unchanged and `predictions` rowcount stays 97 before/after viewing + exporting. Browser: all ten sections + the feature-importance canvas render; explanation bullets, context chips, confidence meter, similar-records + similarity bars, severity-scaled decision support + disclaimer, 2-row reliability confirmed; Rice/Mango/Eggplant selection + debounced search (97 → 45) work; **zero console errors**. **Confirmations:** prediction pipeline/algorithm changed **no**; model re-run **no** (no `.pkl`/`predict`); predictions modified **no** (rowcount 97); model/dataset/DB-schema/fingerprint/auth/RBAC/route changed **no**; all 3 crops tested **yes**; console errors **none**.

## 17.9 Regression note
All DSS + admin pages 200 (clean retry). `/analytics` remains the **pre-existing** 500 documented in SECTION 16.9 (unrelated to Phase 5). A transient `MemoryError` during the heavy sklearn import (memory pressure with the browser + two Python processes) recovered on retry — an environment artifact, not a code fault.

## 17.10 Limitations & future work
Explains stored predictions only (no new predictions); Feature Contribution is global importance × context (no per-sample attribution); similarity is over partly-synthetic prepared data (illustrative); recommendations are educational, not prescriptions; pre-retrain predictions carry a staleness caveat. **Phase 6 (final research layer):** delivered — see SECTION 18.

---

# SECTION 18 — RESEARCH VALIDATION & REPORTING MODULE (Phase 6, 2026-07-22)

**CRISP-DM phase:** Final research layer (Deployment / validation & documentation). **Research purpose:** one centralized, read-only place for the thesis panel to see what data was used, how it was prepared, how models were trained, how reliable the results are, how to reproduce the experiment, and its limitations.

## 18.1 Scope discipline
An **aggregator** — it composes the read-only outputs of the Phase 2–5 engines and introduces **no new model/statistical computation**. It never trains, re-runs a model/prediction, or modifies any dataset, model, DB or existing route.

## 18.2 Files
- **New:** `app/research_analysis.py` (engine, Section 1), `templates/admin_research_validation.html`, `static/js/research_validation_dashboard.js`.
- **Modified:** `app/admin.py` (+3 read-only routes), `templates/base.html` (+1 nav item), `static/css/style.css` (+`/* Research Validation & Reporting module */` block), `static/js/main.js` (+`nav-research` EN+FIL), `PROJECT_ROADMAP.md` (Phase 6 complete).

## 18.3 Routes (inside the `admin.before_request` admin-only guard)
- `GET /admin/research-validation` → page shell.
- `GET /admin/research-validation/data` → `jsonify(research_analysis.get_research_report())`. No audit write.
- `GET /admin/research-validation/export/<kind>` → `send_file` a Markdown/CSV (7 kinds; bad kind → 404; logs one `Research Report Export` row; no model re-run).

## 18.4 The ten sections & sources
Overview (+ computed readiness) · Dataset Provenance (`get_profile`) · Experiment History (`list_versions` + `training_history`) · Model Comparison (`get_model_understanding` ×3) · Reproducibility (fingerprints + pipeline + checklist) · Validation (6-check composite) · Limitations (aggregated) · Contributions · Reports (7 exports) · Thesis Defense Summary.

## 18.5 Validation methods
Transparent composite of six checks — dataset validity, preparation readiness, model cross-validation, prediction confidence, model currency, local coverage — each Passed/Warning/Failed, with Overall Readiness = passed ÷ total (never a single opaque score).

## 18.6 Backend reuse
`dataset_profile.get_profile`, `data_preparation_analysis.get_preparation`, `model_analysis.get_model_understanding`, `mlops` (`list_versions`/`active_versions`/`last_trained`/`model_status`), `datasets.fingerprint`, `eda_analysis._py`, `app.db.get_db`. Export mirrors the Phase-4/5 `export_report` pattern.

## 18.7 Security
All three routes admin-only via the blueprint guard (anonymous → login; non-admin → 403). Export limited to 7 fixed kinds (bad → 404). No stack traces/secrets/paths in responses. No new dependency.

## 18.8 Testing & confirmations
Engine returns JSON-safe (no NaN/paths); aggregated values equal sources (predictions 97, training 8, Rice 46.7%/28-60, Mango 97.6%/164-168, Eggplant 98.4%/121-123, fingerprints match). Routes (test client): page 200; `/data` 200 (10 sections); export 200 ×7; bad kind 404; anonymous redirect; staff 403 ×all. Read-only proof: `models/`/`data/` mtimes unchanged and `predictions` (97) / `model_versions` (8) rowcounts constant before/after viewing + exporting. Browser: all ten sections + the model-comparison canvas render; readiness hero, provenance cards, experiment timeline, comparison table+chart, reproducibility pipeline+fingerprints, 6-check validation, 11 limitations, contributions, 7 export buttons, 9-item thesis summary confirmed; **zero console errors**. **Confirmations:** data/models/predictions/model-versions/DB-schema/auth/RBAC/route changed **no**; retraining **no**; all modules tested **yes**; console errors **none**.

## 18.9 Regression note
All DSS + admin pages 200. `/analytics` remains the **pre-existing** 500 documented in SECTION 16.9 (unrelated to Phase 6).

## 18.10 Limitations & CRISP-DM status
Aggregation-only (no new computation); the readiness composite is a transparent sum of visible sub-checks; export is Markdown/CSV (no PDF generator). **With Phase 6 the six-phase CRISP-DM cycle is fully represented as admin modules.** Remaining optional work: fix the pre-existing `/analytics` monthly-series error and operational deployment hardening.

---

# SECTION 19 — SYSTEM EXCELLENCE & DEPLOYMENT READINESS MODULE (Phase 7 / RC1, 2026-07-22)

**Phase intent:** the final engineering / release-candidate layer (NOT another ML phase). One centralized, read-only dashboard for administrators and the thesis panel to verify the whole DSS is healthy, complete and deployment-ready.

## 19.1 Scope discipline
Diagnostics-only: file/DB/config checks + reuse of the Phase 2–6 engines. **No training, no model execution (never loads/scores a `.pkl`), no prediction re-run, no write** to any dataset/model/DB. Grep-verified: the engine contains no `joblib.load`/`.predict`/`.fit`/`run_*`/`start_task`.

## 19.2 Files
- **New:** `app/system_health.py` (engine, Section 1), `templates/admin_system_excellence.html`, `static/js/system_excellence_dashboard.js`.
- **Modified:** `app/admin.py` (+4 read-only routes), `templates/base.html` (+1 nav item), `static/css/style.css` (+`/* System Excellence & Deployment Readiness */` block), `static/js/main.js` (+`nav-sysx` EN+FIL), `PROJECT_ROADMAP.md` (Phase 7 / RC1 complete).

## 19.3 Routes (inside the `admin.before_request` admin-only guard)
- `GET /admin/system-excellence` → page shell.
- `GET /admin/system-excellence/data` → `jsonify(system_health.get_system_report())` (computed live). No audit write.
- `GET /admin/system-excellence/doc/<name>` → view/`?download=1` a **whitelisted** root `.md` (`DOC_WHITELIST` + `secure_filename` + containment; traversal/non-whitelist → 404).
- `GET /admin/system-excellence/export/<kind>` → `send_file` release_report/health_csv (bad kind → 404; logs one `System Report Export` row).

## 19.4 The ten sections
System Health Overview (+ overall hero) · Performance Dashboard (live load-times + audit durations; latency "not instrumented") · Data Integrity (existence/parse) · System Diagnostics (files/config only) · Deployment Readiness (checklist + research-readiness reuse) · Documentation Center (7 whitelisted docs + in-app mappings) · Maintenance Center (known/resolved/pending + `/analytics` issue + technical debt) · System Metrics (Chart.js) · Thesis Defense Mode (reuses Phase-6 thesis) · Final Release Checklist (+ RC status).

## 19.5 Diagnostic / health-check methods
File existence/size, `os.walk` storage sums, DB `PRAGMA integrity_check` + `COUNT(*)`, a read-only `read_df` load-timing proxy, env-var presence (never values), audit-derived training durations, `dataset_status`/`model_status`/`dataset_matches_model`, and the Phase-6 readiness composite. Un-instrumented request latency is disclosed, not fabricated.

## 19.6 Security
All four routes admin-only via the blueprint guard (anonymous → login; non-admin → 403). Doc route strictly whitelisted + `secure_filename` + containment; export limited to two fixed kinds; config checks report presence only. No stack traces/paths in responses. No new dependency.

## 19.7 Testing & confirmations
Engine returns JSON-safe (no NaN/paths); health signals equal reality (integrity ok, versions 8, predictions 97, storage 302 MB, RC1 100%); grep confirms no model load/exec/train/predict; doc whitelist rejects `../wsgi.py`. Routes (test client): page 200; `/data` 200 (10 sections); doc view/download 200; traversal/non-whitelist 404; export 200 ×2; bad kind 404; anonymous redirect; staff 403 ×all. Read-only proof: `models/`/`data/` mtimes unchanged and `predictions`/`model_versions`/`audit_log` counts constant when the engine runs. Browser: all ten sections + all seven canvases render; health hero (Healthy 12/12), integrity 24/24, diagnostics 8/8, deployment 100%, doc links, maintenance (Analytics issue), metrics charts, thesis summary, RC1-100% release checklist; Refresh button works; **zero console errors**. **Confirmations:** data/models/predictions/model-versions/DB-schema/auth/RBAC/route changed **no**; retraining/prediction-rerun **no**; all modules tested **yes**; console errors **none**.

## 19.8 Regression note & Release Candidate
All DSS + admin pages 200. `/analytics` remains the **pre-existing** 500 (SECTION 16.9), now surfaced as a documented known issue with a safe recommended fix. **Release Candidate assessment: RC1 — Ready for defence (100%).**

## 19.9 Limitations
Diagnostics-only (no new computation, no model execution); per-request latency is not instrumented (disclosed as technical debt); the Documentation Center links real docs and maps absent guides to their in-app home (no fabricated files); export is Markdown/CSV (no PDF generator).

---

# SECTION 20 — UX REFINEMENT, INFORMATION ARCHITECTURE & DESIGN SYSTEM (Phase 8, 2026-07-22)

Presentation-only. No `app/*.py`, `src/*`, `*_dashboard.js` render logic, dataset, model, DB or route was changed. This section is the developer-level record of the UI changes.

## 20.1 Files created
- `templates/partials/ui.html` — Jinja macro library: `page_header(title, lede, icon, sub, title_i18n, lede_i18n)` (optional `{% call %}` action slot), `advisory`, `next_action(text, tone, icon)`, `stat_tile(label, value, tone, sub)`, `empty_state`, `loading_block`, `error_banner`. Import `with context`.
- `static/js/ui_common.js` — global helper loaded once from `base.html` after `main.js`. Three concerns: per-session collapse memory (`sessionStorage` key `p8-collapse:<pathname>`, applied on `DOMContentLoaded`, updated on `shown/hidden.bs.collapse`); `Chart.getChart(canvas).resize()` on `shown.bs.collapse`; Bootstrap tooltip init. Defensive (`try/catch`, feature-detected), no fetch.
- `PHASE8_UX_REFINEMENT_REPORT.md` — the standard 15-section phase report.

## 20.2 Files modified
- `static/css/style.css` — appended the "PHASE 8 DESIGN SYSTEM" layer (tokens, focus ring, `.eyebrow`, `.page-head*`, `.next-action`, `.stat-tile`, `.badge-status`, `.empty-state`/`.loading-block`/`.error-banner`, grouped-dropdown header styling, legacy status-pair token refactor, tablet/laptop media queries, reduced-motion). Additive; no existing rule removed.
- `templates/base.html` — admin dropdown rebuilt into a grouped menu (`.dropdown-header` × 5: Data/Models/Predictions/Research/System) with dividers; added a "Dataset Intelligence" deep-link (`…/admin/datasets#dataset-intelligence`); added `<script src=".../ui_common.js">` after `main.js`. All routes, `data-i18n` keys and active-highlight preserved.
- `static/js/main.js` — new i18n keys (EN + FIL): `nav-group-data/models/predictions/research/system`, `nav-datint`, `dash-new-prediction`; relabelled `ds-intel-fp` ("Fingerprint" → "Version Identifier" / "Bersyon na Pagkakakilanlan").
- `templates/dashboard.html` — header now uses the `page_header` macro with a "New Prediction" action.
- `templates/admin_eda.html`, `admin_data_preparation.html`, `admin_model_understanding.html`, `admin_prediction_intelligence.html`, `admin_research_validation.html`, `admin_system_excellence.html` — progressive disclosure (see 20.4) + a "What to do next" `.next-action` line before the jump-nav.
- `templates/admin_datasets.html` — `#dataset-intelligence` anchor on the dataset-cards row; "Fingerprint" label → tooltip-backed "Version Identifier".
- `static/js/data_preparation_dashboard.js` — one readiness-card label string "Fingerprint" → "Version identifier" (display text only; no logic).
- `PROJECT_ROADMAP.md`, `AUTH_RBAC_IMPLEMENTATION_REPORT.md` (§18) — updated per the permanent rule.

## 20.3 Navigation IA
Single grouped Administration dropdown. Order (most-used first): **Data** (Dataset Management, Dataset Intelligence, Data Understanding (EDA), Data Preparation) · **Models** (ML Management, Model Understanding) · **Predictions** (Prediction Intelligence) · **Research** (Research Validation & Reporting) · **System** (System Excellence & Readiness, User Management, Backup & Restore, Audit Log). Group labels are non-clickable `<h6 class="dropdown-header">`; keyboard-accessible; no nested submenus. Non-admin primary nav unchanged.

## 20.4 Progressive-disclosure mechanism
Each admin template defines a top-level `{% set <p>_open = [...] %}` and the section-shell loop renders `class="collapse{{ ' show' if anchor in <p>_open else '' }}"` and `aria-expanded="{{ 'true' if anchor in <p>_open else 'false' }}"`. The `_sections` registry and the jump-nav loop are unchanged. Chevron direction is driven by `aria-expanded` (existing `.eda-toggle[aria-expanded="false"] .eda-chevron` rule), so collapsed sections show a right chevron with no JS change. Core-open sets: eda `[overview, descriptive, insights]`; prep `[overview, readiness, summary]`; mu `[overview, performance, insights]`; pi `[summary, explanation, decision]`; rv `[overview, validation, thesis]`; sx `[health, deployment, release]`. Verified: the `*_dashboard.js` `RENDERERS` loop fills every `[data-section-body]` by id on the single `/data` fetch regardless of collapse state, so no section goes unpopulated; charts in initially-collapsed sections are resized by `ui_common.js` on first expand.

## 20.5 Design tokens & typography
One consolidated token set in `style.css` (surfaces/text, semantic status pairs matching the existing badge families exactly, `--fs-*` type scale, `--space-*`, `--radius-*`). Values formalize what was already in use → no visual regression. `.eyebrow` unifies the repeated uppercase-label pattern; global `h1–h6` weight/color already handled by the prior polish layer.

## 20.6 Accessibility & responsive
Global `:focus-visible` outline on `a/button/.btn/[role=button]/inputs/.nav-link/.dropdown-item/summary/[tabindex]`; tooltip-backed microcopy; `prefers-reduced-motion` disables the new fade + tightens focus offset. Added `max-width: 991.98px` and `767.98px` refinements (page-head stacking, static jump-nav, touch tables). Light theme only.

## 20.7 Regression
Baseline vs post-change route statuses identical: admin 200 on `/`, `/dashboard`, `/predict`, `/crop-intelligence`, `/analytics`, `/history`, `/about` and all 11 `/admin/*`; staff 200 on user pages and 403 on all `/admin/*` (RBAC unchanged). `mcp__ide__getDiagnostics` = 0 diagnostics on every changed template/CSS/JS (upholds the no-Jinja-in-validated-regions rule). `/analytics` stays 200 (prior-turn `_monthly_series` fix preserved).

## 20.8 Limitations
Light theme only (dark mode deferred — legacy hex migration required first). Already-clean pages (login/about/history/predict/analytics/crop-intelligence) retain their i18n-bound headers and inherit the global system rather than being rewritten onto the macro (avoids stale-translation risk). Live-browser interaction pass recommended pre-defence.

## 20.9 Live-browser QA & contrast fix (2026-07-23)
Full Chrome pass over all 18 routes confirmed every Phase 8 behaviour (grouped dropdown + keyboard nav skipping the non-interactive group headers; visible `:focus-visible` ring; per-session collapse memory surviving a reload; chart resize-to-full-width on `shown.bs.collapse`; tooltips; empty/loading states; progressive disclosure; responsive breakpoints present in the loaded stylesheet). Semantic token pairs measured ≥ 7:1 (AAA); no console errors on any page. One **pre-existing Minor** defect found (not a Phase 8 regression): four `/analytics` gradient-banner headings (`.exec-wrap`, `.group-banner`) inherited-then-were-overridden to dark green by the base global rule `static/css/style.css:270` (`h1…h6 { color: var(--green-darker) }`), despite the panels setting `color:#fff`. **Fix:** one additive, page-scoped rule appended to `templates/analytics.html`'s `<style>` block — `.exec-wrap :is(h1,h2,h3,h4,h5,h6), .group-banner :is(h1,h2,h3,h4,h5,h6){color:#fff;}` (specificity 0,1,1 beats the global 0,0,1). Post-fix: all four headings white, 6.4–11.5:1 over their text region; `.exec-wrap`/`.group-banner` are analytics-only so nothing else is affected; 0 editor diagnostics; `/analytics` still 200. No route/JS/model/data change.

## 20.10 Dataset Management ⇄ Dataset Intelligence IA split (2026-07-23)
**Problem.** No Dataset Intelligence route existed: nav pointed at `datasets_page()#dataset-intelligence`, and the analysis (profile/quality/coverage/stats/dictionary) was a per-card collapsible on `admin_datasets.html` fetched from `/datasets/<key>/profile`. Both nav items → same URL ⇒ the pages were identical and the operational page carried the full report.

**Change (smallest architecture-safe refactor; frontend presentation only).**
- **New route** `admin.dataset_intelligence_page` → `@admin.route('/dataset-intelligence')`, read-only, `render_template('admin_dataset_intelligence.html', datasets=ds.all_meta())`. Sits under the existing `admin.before_request` admin-only guard (RBAC inherited, no new guard code).
- **New template** `templates/admin_dataset_intelligence.html` — dataset chip selector (reuses `.eda-switch`/`.eda-jumpnav`/`.eda-section` classes) + Phase 8 macros (`page_header`/`advisory`/`next_action`); 10 sections. The relocated analytical markup keeps the same `data-intel*` hooks.
- **Repurposed** `static/js/dataset_intelligence.js` — trigger changed from per-card `show.bs.collapse` to page-load + chip-switch fetch of `/datasets/<key>/profile`; same `render()` helpers; **new** pure client-side derivations `readiness()`/`limitations()`/`renderRecommend()` computed only from the payload (`quality.*`, `profile.*`, `coverage.barangay_note`). `?dataset=<key>` preselects a chip.
- **`admin_datasets.html`** — analytical `ds-intel-*` panel + `#dataset-intelligence` anchor + `dataset_intelligence.js` include removed; per-card **View Dataset Intelligence** (`?dataset=<key>`) + conditional **Continue to Data Preparation** links added; operational controls untouched. Header lede → operational.
- **`base.html`** nav href → `admin.dataset_intelligence_page`. **`main.js`** — new EN+FIL `di-*`, `ds-view-intel`, `ds-next-prep` keys.

**Never touched.** `app/datasets.py`, `app/dataset_validation.py`, `app/dataset_profile.py`, `app/dataset_dictionary.py`, all dataset action routes (`/rows/*`, `/import`, `/rejected`, `/status`, `/profile`, `/export`), ML training/prediction, the DB, `.pkl` models. The `/datasets/<key>/profile` JSON contract is reused verbatim.

**Regression.** Test client (admin): `/admin/datasets` + `/admin/dataset-intelligence` 200; all other admin routes 200. Staff: 403 on both. Content asserts: Management has no analytical markup but keeps `ds-import-btn`/`importModal`; Intelligence has the chip selector + analysis markup and **no** upload/import controls. Live Chrome: chip switch across all four datasets with correct verdicts (weather verdict adapts to "power analytics"), Weather coverage N/A empty states, derived limitations, readiness-aware cross-links, cross-page dataset context, no console errors. 0 editor diagnostics on every changed template/JS.

---

# SECTION 21 — PREDICT: THREE WEATHER INPUT METHODS (2026-07-24)

## 21.1 Scope discipline
Convenience + provenance only. **Never touched:** `src/predict.py`, `src/predict_crops.py`, `src/rule_based.py`, `src/feature_engineering.py`, `src/train_*.py`, any `.pkl`, any dataset under `data/`, the analytics/EDA/model-understanding engines, RBAC, or the existing auth guards. `predict_view`'s model-input construction is unchanged: the same five `request.form` values are read and dispatched to the same three predictors. The weather **mode / source / metadata is never passed to a predictor** — `_build_weather_meta()` is called *after* `rice_predict()` / `predict_mango_ml()` / `predict_eggplant_ml()` has already returned, which makes the non-influence structural rather than a matter of trust.

## 21.2 Files
- **New** `app/weather_providers.py` — `WeatherProviderError`; `WeatherProvider` base (`.fetch(**kwargs) -> {'values','meta'}`); `HistoricalProvider` (stdlib `csv` over `data/raw/weather_data.csv`, plus `available_years()`); `VisualCrossingProvider` (stdlib `urllib`, `unitGroup=metric`, `include=days`, 10 s timeout, 15-min in-process cache keyed by `(lat, lon, start, end)`).
- **New** `app/weather_service.py` — `get_weather(mode, **kwargs)`, `available_years()`, `SUPPORTED_MODES`. Normalizes both providers, rounds the five values to 1 dp (preserving `None` as a blank field), and converts **every** exception into `{'ok': False, 'error', 'fallback': 'manual'}`. It never raises to the route.
- **New** `static/js/predict_weather.js` — IIFE, no Jinja, exits immediately when `#weatherSourcePanel` is absent. Mode switching, `/api/weather` fetch, form pre-fill, rainfall re-labelling, provenance hidden-input writing, fallback-to-Manual on failure.
- **Modified** `app/routes.py`, `app/__init__.py`, `templates/predict.html`, `templates/history.html`, `static/js/main.js`.

## 21.3 Route
`GET /api/weather` on the `main` blueprint ⇒ inherits the existing `main.before_request` login guard, which already answers `/api/*` with JSON 401 rather than an HTML redirect. Params: `mode=current&date=YYYY-MM-DD` or `mode=historical&year=&month=`; `barangay` is accepted and echoed as the location of interest only. **Always HTTP 200** with `{ok: true|false, …}` so the browser can degrade cleanly. Read-only: no DB write, no model load, no prediction.

## 21.4 Aggregation rule (deliberate)
`VisualCrossingProvider` aggregates daily → month-to-date with **mean daily temp, mean of daily max, mean of daily min, mean humidity, summed precipitation** — identical to `src/build_weather_dataset.py :: aggregate_monthly()`, the script that produced the training weather file. Using the *mean* of the daily extremes (not absolute monthly extremes) is what keeps `temp_range = tempmax - tempmin` equal to the diurnal range present in training, avoiding spurious out-of-distribution flags. Rainfall is the **sum**; when daily coverage is incomplete it is returned as `None` (blank field) and never estimated.

## 21.5 Server-side hardening
- `_build_weather_meta(form, submitted)` sanitizes everything from the client: mode must be in `WEATHER_MODES`; dates must parse as `YYYY-MM-DD` (`_iso_date_or_none`); year/month are range-bounded (`_int_or_none`); `rainfall_aggregation_type` is whitelisted; `rainfall_is_partial` is coerced to 0/1; `weather_retrieved_at` is length-capped.
- **Honesty guard:** `mode='current'` without a valid reference date, or `mode='historical'` without a valid year+month, is downgraded to `Manual Input` — a row can never claim a source it cannot substantiate.
- `_weather_values_edited()` **re-derives** `weather_modified_by_user` server-side by diffing the submitted values against the posted `weather_snapshot` JSON (what the provider actually returned), rather than trusting a client-supplied flag. Returns `None` when no snapshot exists.
- API key: `os.environ['VISUAL_CROSSING_API_KEY']`, read only inside `VisualCrossingProvider._api_key()`, placed in the request URL server-side. It is never rendered into a template, never sent to the browser, and never logged; the browser only ever calls `/api/weather`.
- Future dates are rejected; HTTP 401/403/429 and `URLError` are mapped to distinct friendly messages that leak no key or URL.

## 21.6 Database
Eleven nullable columns added to `predictions` inside `_init_db()` via the established `PRAGMA table_info` loop (same pattern as `rainfall` / `predicted_by`): `weather_source`, `weather_mode`, `weather_retrieved_at`, `weather_reference_date`, `weather_reference_year`, `weather_reference_month`, `weather_modified_by_user`, `rainfall_aggregation_type`, `rainfall_period_start`, `rainfall_period_end`, `rainfall_is_partial`. `_save_prediction()` takes a new keyword-only-in-practice `weather_meta=None` dict and widens its INSERT to 24 columns. Metadata only — nothing reads these back as a model feature. Pre-migration rows stay `NULL` and render `—`.

## 21.7 Template contract
`predict.html` gains a `weather_mode` radio group (Manual checked by default and restored from `request.form` after a POST), two per-mode control panels, `#wsrcStatus`, and nine hidden inputs whose values also round-trip from `request.form` on re-render. Ids added for JS: `#monthSelect`, `#temp`, `#humidity`, `#rainfallLabel`, `#rainfallHelp`, `#rainfallPartialNote`. The historical year `<option>`s are rendered from the new `weather_years=weather_service.available_years()` template variable — bounded by the CSV, so the UI cannot request a year that has no validated record. Rainfall re-labelling swaps the element's `data-i18n` **key** (not just its text) so a later language toggle stays correct. All new strings have EN + FIL keys in `main.js`.

## 21.8 Testing & confirmations
Unit: historical hit/miss (2020-08 ✓, 1990-08 → `ok:false`, no fallback), missing-key current → `ok:false`, unknown mode → `ok:false`. Stubbed VC daily payloads: 1st→10th ⇒ `month_to_date` + `is_partial=1`; 1st→30th ⇒ `monthly_total` + `is_partial=0`; missing/`null` `precip` ⇒ `rainfall=None` + explanatory note; future date rejected. Test client: `/api/weather` 200 in all four cases; five `/predict` POSTs covering manual, historical-untouched (`modified=0`), historical-edited (`modified=1`), current-without-provenance (downgraded to `Manual Input`), current-with-provenance (timestamp + period + `is_partial=1`) — all persisted exactly per the per-mode null rules; `/history` 200 rendering the new column. **Integrity:** the manual and historical rows with identical inputs produced identical `predicted_pest` and `severity`. Test rows were deleted afterwards; the schema migration was kept. Regression: all 18 routes 200 (`/analytics` included). `mcp__ide__getDiagnostics`: **0** problems on `app/weather_providers.py`, `app/weather_service.py`, `app/routes.py`, `static/js/predict_weather.js`, `templates/predict.html`.

## 21.9 Limitations
City-level granularity for Current mode (one VC point for all barangays — disclosed in the UI and stored `barangay` remains the location of interest). Current mode needs network + key. Historical bounded to 2014–2024 by design. The OOD banner can fire on daily Current values (correct behaviour). No per-prediction user-facing Print/Export report exists — still future work.

## 21.10 Live Visual Crossing validation & History column fix (2026-07-24)

**Live API.** Key supplied via the Windows user-level env var; server started with it in
process (an env var cannot be injected into a running process, and Flask's reloader inherits
the parent environment, so a restart is mandatory). 38/38 backend checks + 6 route checks
passed across three real calls. Aggregates were re-derived from the API's raw daily rows and
matched exactly, confirming `aggregate_monthly()` semantics (**mean** of daily extremes, not
absolute extremes) are what actually execute. Cache behaviour noted: a repeated
`(lat, lon, start, end)` inside 15 minutes is a cache hit, not a new request.

**Browser.** All three modes exercised on `/predict`; provenance round-tripped through the
POST re-render; stale-metadata probe (Current → Manual) cleared all eleven columns; edited
flag re-derived server-side from `weather_snapshot` flipped 0→1 on a humidity edit. No
browser→Visual Crossing request, no key in DOM, zero console errors.

**DEFECT FIXED — `templates/history.html`.** The SECTION 21 edit replaced
`<td>{{ rec.growth_stage }}</td>` rather than inserting before it, so desktop rows emitted
**11 `<td>` against 12 `<th>`**, shifting Growth Stage / Weather Source / Predicted By one
column left. Restored the growth-stage cell. Verified 12/12 cells, correct values per source
(`Manual`, `Current (Online) <date> · partial month`, `Historical <Month Year> · edited`),
and `—` for pre-migration rows. The mobile card block was unaffected (it never used the
desktop cell order).

**Note for future template edits:** this class of bug is invisible to route-status and
diagnostics checks — both passed while the table was misaligned. Column-count assertions
(`thead th` vs `tbody td`) are the cheap guard.

**Test data hygiene.** Three browser-test predictions (ids 111–113) were deleted after
verification; the user's own earlier Historical test (id 110) and all 99 pre-existing rows
were preserved. Schema migration retained.

---

# SECTION 22 — PREDICT: PREDICTION DETAILS TRANSPARENCY CARD (2026-07-25)

## 22.1 Scope discipline
Presentation + one read-only helper module. **Never touched:** `src/predict.py`, `src/predict_crops.py`, `src/rule_based.py`, `src/feature_engineering.py`, `src/train_*.py`, any `.pkl`, any dataset under `data/`, the `predictions` schema, `POST /api/predict`, RBAC, or any analysis engine. `predict_view`'s model-input construction and the three predictor calls are byte-identical. As with SECTION 21's weather provenance, `build_prediction_details()` runs **after** the predictor has returned and its output is never passed to anything — the non-influence is structural, not a matter of trust.

## 22.2 Files
- **New** `app/model_metadata.py` — `build_prediction_details(result) -> dict` plus private helpers `_is_ml`, `_unwrap`, `_humanise`, `_load_estimator`, `_algorithm_from_artifact`, `_primary_artifact`. Read-only: no train, no re-predict, no write to models/data/DB (grep-verified — the only I/O is `os.path.getmtime/exists` and a guarded `joblib.load`).
- **Modified** `app/routes.py` — module-level `from app import model_metadata`; one assignment in `predict_view`. `api_predict` deliberately untouched.
- **Modified** `templates/predict.html` — old header badge removed; Prediction Details card added after the assessment card; context-banner badge now renders the derived engine label.
- **Modified** `static/js/main.js` — 16 `result-pd-*` keys in **both** the EN and FIL dictionaries.

## 22.3 Return contract
`{is_ml, method, method_source, model_version, model_version_kind, model_trained, dataset_status_key, fallback_reason, model_track}`. **Every key may be `None`**; the template renders `Unknown` (its own i18n key) in that case and never omits a row. `dataset_status_key` is a key (`current`/`stale`/`training`/`failed`), not a sentence — the template owns the wording so the i18n layer can translate it. `method_source` (`model`|`metadata`) records whether the algorithm name came from the estimator or from the backend's own `method` string.

## 22.4 No hardcoded model facts (the central requirement)
- **Algorithm** ← `type(estimator).__name__`, CamelCase-split by regex with `Classifier`/`Regressor`/`CV` dropped. No lookup table, so a model swap is described correctly with no code change.
- **Calibration unwrap** ← gated on `hasattr(est, 'calibrated_classifiers_')`, *not* on a class name; takes `est.estimator`, else `est.calibrated_classifiers_[0].estimator`. **Never test an estimator for truthiness** — `RandomForestClassifier.__len__` raises `AttributeError: … has no attribute 'estimators_'` when unfitted (hit during development; the guard is deliberate).
- **Artifact choice** ← `model_analysis._MODEL_FILES[crop][0]` (the pest classifier). **Crop → track** ← `datasets.TRACK_OF`. Neither mapping is re-declared here.
- **Version** ← `mlops.active_versions()[track]['version_label']` → artifact basename → `None`. **Dataset state** ← `mlops.model_status(track)`, which already owns the fingerprint comparison.

## 22.5 Failure & performance behaviour
Every field sits in its own `try/except Exception` → `None`; there is no path by which transparency metadata can 500 the Predict page. Derived algorithm **strings** are cached by `(basename, mtime)` — a retrain invalidates them, and no model object is retained by this module. `_load_estimator` prefers `predict_crops._CACHE`, so the ~10 MB crop forests are read from the copy the just-completed prediction already loaded; only Rice's 8.7 KB tree is ever `joblib.load`-ed here.

## 22.6 Fallback path semantics
When `is_ml` is false the builder **returns early**: no method lookup, no version, no dataset status. Quoting a model version for a prediction no model produced would be misleading. The card instead shows the rule engine, `Fallback Logic`, and the genuine `fallback_reason` exception text from `predict_crops`.

## 22.7 Backwards compatibility
Display-only — nothing is persisted, so stored rows, `/history`, and Admin → Prediction Intelligence (which derives its own version/algorithm for past rows) are untouched. `_is_ml()` tolerates three result shapes: an explicit `is_ml`, a `model_backend` only, and the oldest shape with neither (Rice-only ML). A result with **no** `prediction_details` key renders `Unknown` in every slot — verified by rendering the template with an old-shape dict.

## 22.8 Testing & confirmations
Unit: Rice → `Decision Tree` / `rice_v20260722_162643` / `current`; Mango + Eggplant → `Random Forest (probability-calibrated)` / `crops_v20260717_131248` / `current`; fallback dict → engine `Fallback Logic` + reason echoed; `{}` and an unknown crop → all-`None`, no exception. Test client: three ML POSTs rendered all four rows correctly. **Fallback exercised by monkeypatching `predict_crops._load` to raise inside the test process — no file on disk was renamed or moved.** API: `POST /api/predict` 200 with `prediction_details` **absent** from the payload (asserted on the serialized JSON). i18n: both directions checked — every `data-i18n="result-pd-*"` in the template exists in `main.js`, every `result-pd-*` in `main.js` is used, and each appears exactly twice (EN + FIL). Regression: 17 routes 200 including `/analytics` and all six CRISP-DM admin modules. `mcp__ide__getDiagnostics`: **0** problems on `app/model_metadata.py`, `templates/predict.html`, `static/js/main.js`. Live Chrome: both branches rendered from the real page HTML (served locally with live `/static` assets) — layout matches the Weather Data Source card; no credential was typed into the login form.

## 22.9 Limitations
The card names the crop's **pest classifier**; the severity model of the same track always shares its algorithm, so the single line is honest but is not a per-sub-model breakdown. `Training Dataset` is evaluated at render time — correct for a just-computed prediction, wrong if this card were ever reused for a stored row (use Prediction Intelligence's staleness note there). The crop-selector helper text at `templates/predict.html:52-54` still names the three algorithms in static copy — pre-existing, outside this card, deliberately not changed.

## 22.10 Final-thesis UI refinement (2026-07-25)

**Scope.** Presentation layer only. `app/model_metadata.py` gained two **read-only passthrough** keys; no new computation, no new dependency, and nothing in `src/`, `models/`, `data/`, the DB schema, `/api/predict`, or `app/weather_*.py` was touched.

**Call-order change (the one behavioural edit).** `build_prediction_details(result)` moved in `predict_view` from *before* the PAGASA block to *after* `result['weather_meta'] = weather_meta`, so it can read that provenance. It is now the **last** computation before `_save_prediction()`. The non-influence guarantee is structurally stronger, not weaker: it still runs strictly after the predictor returned, and its output is still passed to nothing.

**New keys.** `weather_mode` (`manual`|`current`|`historical`|`None`) and `weather_source` (the stored label) — both lifted verbatim from `result['weather_meta']`, which `_build_weather_meta()` already sanitized and honesty-downgrades when a mode cannot be substantiated. `model_metadata` does **not** re-derive or re-validate them, so the card, the Weather Data Source panel and the persisted row are guaranteed to agree.

**Template.** The Weather Source row branches on `weather_mode` and reuses the **existing** `result-wsrc-manual` / `-current` / `-historical` i18n keys rather than introducing a parallel string set — the three UI labels the requirement asked for are exactly those keys' values. Order of precedence: mode branch → stored `weather_source` label → `Unknown`. The row renders on both paths; `Model Version` and `Training Dataset` remain gated behind `is_ml`.

**CSS.** New `.pd-list` block appended to `static/css/style.css` using Phase 8 tokens only (`--fw-regular`/`--fw-semibold`, `--text-subtle`/`--text`, `--space-2`, `--fs-xs`). No existing selector was modified and no new colour literal was introduced. A `max-width: 575.98px` rule keeps stacked label/value pairs joined.

**i18n.** `result-pd-weather` added (EN + FIL). Reworded in both dictionaries: `result-pd-dataset` → *Training Dataset*, `result-pd-ds-current` → *Current*, `result-pd-ds-stale` → *Updated Since Training*, and both footer notes shortened. 17 `result-pd-*` keys, each defined exactly twice, all used by the template, none missing.

**Testing.** Three POSTs covering every weather mode (with the same hidden provenance fields the real form posts) plus a fallback run: rows rendered exactly as specified in all four cases. Unit: no `weather_meta` ⇒ `weather_mode=None` ⇒ "Unknown", no exception. Regression: 16 routes 200; `/api/predict` payload still free of `prediction_details`; 0 diagnostics on the three changed frontend files. Live Chrome pass on all four rendered pages. **Test-data hygiene:** every verification prediction deleted; `predictions` back to 101 rows, max id 115 (ids 114–115 are the user's own).

## 22.11 Algorithm-name normalisation via a Jinja filter (2026-07-25)

**Why a filter and not a metadata field.** The requirement was to simplify the *displayed* algorithm while leaving backend metadata alone. Adding a `method_display` key would have changed the metadata contract; a Jinja filter leaves `build_prediction_details()` byte-identical and does the work at render time. `prediction_details['method']` still returns `Random Forest (probability-calibrated)` — asserted after the change — so the DB, `/api/predict`, `prediction_analysis` and `model_analysis` see exactly what they saw before.

**Files.** **New** `app/display_filters.py` (`algorithm_name(value)` + `register(app)`; pure string formatting, no I/O, no imports beyond `re` and one shared constant). **Modified** `app/__init__.py` — three lines in `create_app()` beside the existing `jinja_env.globals` registrations. **Modified** `templates/predict.html` — `{% set method_display = pd.method | algorithm_name %}`. **Modified** `static/js/main.js` — `result-pd-ds-current` text only.

**Rule order** (each generic; no algorithm name is hardcoded anywhere):
1. Parenthetical resolution against `_GENERIC_WRAPPERS = {machine learning, ml, model, prediction, algorithm}` — generic prefix ⇒ keep the parenthetical (`Machine Learning (Decision Tree)` → `Decision Tree`); otherwise keep the prefix and drop the qualifier (`Random Forest (probability-calibrated)` → `Random Forest`). One filter therefore handles both `method_source` forms without needing that field.
2. Module path stripped **only** when the value has no spaces and fully matches `[\w.]+`, so prose containing a full stop is never truncated.
3. CamelCase split with `_DROP_TOKENS` **imported from `app.model_metadata`** (union'd locally with `Estimator`/`Model`) — single source of truth across the layer boundary, consistent with this codebase's existing practice of importing private helpers rather than re-implementing them (`prediction_analysis` ← `predict`/`rule_based`).
4. `_ABBREVIATIONS = {XGB: XGBoost, LGBM: LightGBM}` — expansions a CamelCase split cannot derive. Deliberately minimal; it is not a catalogue of this project's models.
5. Falsy/unparseable ⇒ `None`; the whole body is inside `try/except Exception` ⇒ the filter cannot raise, and the template's existing `{% if %}` shows "Unknown".

**Known edge case (accepted).** `CalibratedClassifierCV` alone normalises to *Calibrated*. It cannot occur on this page — `model_metadata._unwrap()` resolves the calibrator to its inner forest before the string is ever built — and inventing a special case for it would add an untested branch.

**Testing.** 18-case filter table incl. all five forms named in the requirement, plus `''`/`None`/whitespace/non-string. Rendered end-to-end: Rice *Decision Tree*, Mango *Random Forest*, Eggplant *Random Forest* — the "(probability-calibrated)" suffix appears nowhere in the served HTML while remaining in the metadata. `Training Dataset` reads *Current Version* / *Kasalukuyang Bersyon*; template default text matches the EN key exactly; 17 `result-pd-*` keys still defined exactly twice. 16 routes 200; `/api/predict` unchanged; 0 diagnostics on `app/display_filters.py`, `app/__init__.py`, `templates/predict.html`. Verification rows deleted (101 rows, max id 115).

## 22.12 Rice standardized on Random Forest where evaluation supports it (2026-07-25)

**Why.** Mango/Eggplant already run Random Forest; the request was to standardize Rice on RF *only if the evaluation supports it*. Rice has two classifiers, so the question was answered per sub-model on the current dataset (2153 rows) via the existing fair harness (`src/compare_models.py`, identical split/seed/5-fold CV).

**Evidence (CV is the tie-breaker, not the single held-out split).** Pest: DT CV **0.5751** beats every RF variant (RF balanced 0.527, unbalanced 0.564) — RF's held-out 0.674 is non-reproducible overfitting. Severity: RF wins held-out (0.682 vs 0.647) **and** CV (**0.6554** vs 0.6437) with comparable/lower variance. Verdict: **pest → Decision Tree (unchanged), severity → Random Forest (promoted)**.

> **⚠ 2026-09-07 update.** The Rice dataset was cut to 2014–2024 (2,153 → 1,797 rows). Re-running the comparison on the cut table: severity **DT CV 0.6500 ± 0.0207 vs RF 0.6527 ± 0.0286** — the RF's lead shrank from +0.0117 to **+0.0027**, and the DT now wins held-out accuracy (**0.6389** vs 0.6333), precision (0.6446 vs 0.6395) and F1 (0.6384 vs 0.6351). The promotion is **not** reverted; the narrowed margin is recorded so the decision can be revisited on its own. Separately, `src/compare_models.py` was found loading `severity_model.pkl` into the slot labelled *"Decision Tree (production)"* — after this promotion that made its severity comparison print the RF's held-out scores under both the DT and RF headings (CV was unaffected: it clones a fresh estimator). Fixed 2026-09-07: the DT column is resolved **by estimator type**, a genuine DT baseline is fitted on the same split when no DT is deployed for a target, `LABELS` is now target-neutral, and `model_comparison.json` carries `deployed` + `dt_candidate_provenance`. Pest is unaffected (its production artifact is a real DT).


**Change is evaluation-gated, not preference.** `src/train_model.py` gained `RICE_RF_KWARGS` (single source of truth — `train_random_forest.py` now imports it, so the compared candidate ≡ the deployed model), `_fit_random_forest()`, and `PEST_ALGORITHM`/`SEVERITY_ALGORITHM` constants; `train_severity_model()` fits RF; `_fit_decision_tree()` is **retained** for the pest model and future comparison. Same features, same 80/20 `random_state=42` stratified split, same pkl paths.

**Honesty in the evaluator.** `evaluate_model._run_cross_validation()` previously **hardcoded a DecisionTree** for both CV blocks — after promotion that would have reported a DT's CV under an RF severity model. It now `clone()`s the actual loaded estimators, so the CV block matches production (pest DT 0.5751 / severity RF 0.6554).

**Prediction Method card (the only user-visible change).** Read live from each estimator (`app/model_metadata.py` — new `_severity_artifact()`, `method_pest`/`method_severity` populated only when the sub-models differ). `templates/predict.html` shows *Pest Model: Decision Tree / Severity Model: Random Forest* for Rice, and a single *Random Forest* line for Mango/Eggplant (sub-models equal ⇒ no dual display). New i18n keys `result-pd-method-pest`/`-severity` (EN + FIL), each defined exactly twice.

**Non-authoritative labels kept truthful.** `routes.py` Rice fallback string → *Machine Learning (Decision Tree + Random Forest)* (both paths); `mlops.TASKS['train_rice']['label']` and `model_analysis._TRAIN_ACTION['rice']` updated in lockstep (byte-identical — the training-events timeline pairs audit rows on that exact string); the Model Understanding modeling-setup section reports the severity model's RF hyperparameters via the existing `_rf_config()` (reads `rf_params.json`). `TRACKS['rice']['algorithm']` stays *Decision Tree* — it drives `ALGO_INFO` and describes the pest headline classifier, which is still a Decision Tree.

**Not touched.** Dataset schema, `features.csv`, Dataset Management, automatic cleaning, retrain workflow, `/api/predict`, `predictions` schema (which stores **no** method column — history is inherently compatible), model versioning, weather integration.

**Testing.** `scripts/run_admin_task.py train_rice` (= the Admin button) succeeded, re-derived both models, refreshed metrics, and archived active `rice_v20260725_031006` (previous versions retained). On-disk: `pest_model.pkl`=DecisionTreeClassifier, `severity_model.pkl`=RandomForestClassifier. `/predict` form renders the dual method rows; Mango renders single; `/history`, `/admin/ml`, `/admin/model-understanding/rice/data` all 200; admin reports *Decision Tree (pest) + Random Forest (severity)* with correct per-model hyperparameters. Both verification predictions deleted (`predictions` = 102 rows). Full comparison + rationale: `RICE_RF_PROMOTION_REPORT.md`.

## 22.13 Single-source model metadata + Current Weather month-sync (2026-07-25)

Two post-hybrid follow-ups (Rice: pest Decision Tree + severity Random Forest).

**PART A — one live resolver feeds every metadata display.** New
`model_metadata.track_algorithms(track)` reads the DEPLOYED pest+severity
estimators (reusing `_MODEL_FILES` + `_algorithm_from_artifact`, mtime-keyed so a
retrain self-invalidates) and returns `{pest, severity, headline, combined,
uniform}`, each name normalised through the existing `display_filters.algorithm_name`
(so crops read "Random Forest", not "…(probability-calibrated)"). It is the ONLY
source of algorithm strings now. Migrated consumers:
- **Dashboard** (`routes.dashboard` → `algo_labels`; `dashboard.html` metric cells)
  — Rice Severity now correctly "Random Forest"; crop cells resolver-driven too.
- **Model Understanding** (`model_analysis._s1/_s2/_s5/_s14/analyze`): overview +
  top-level show the hybrid `combined`; `_s2_why` composes BOTH rationales
  (labelled per sub-model) in the SAME JSON shape so the renderer is unchanged;
  `_s5_importance` carries each sub-model's algorithm and the FI panel badge
  (`model_understanding_dashboard.js`) shows "pest · Decision Tree" /
  "severity · Random Forest"; the switch-badge is fed by `admin.mu_badges`.
- **ML Management** (`mlops.current_metrics` labels; `admin_ml.html` readiness +
  version badge "Rice (DT + RF)"; `admin_ml.js` results/log labels).
- **Prediction Intelligence** (`prediction_analysis._live_algorithm`) and
  **Research Validation** (`research_analysis._live_algorithm`) resolve the crop
  algorithm live at use-time (static CROP_MAP/CROPS value kept only as fallback).
- **Predict** already live (`method_pest`/`method_severity`) — unchanged.

**Misleading static prose corrected** (about/index/predict/dashboard + EN & TL
i18n keys in `main.js`): "Rice uses two Decision Tree classifiers", "Decision Tree
for Rice", the About ML-algorithm row and the ML-accuracy caveat (which
mis-attributed severity to the Decision Tree and cited stale numbers → now points
to the live Dashboard). Analytics-outlook prose that names the Rice **pest** model
as a Decision Tree is left as-is (it genuinely uses the pest DT).

**Contract preserved:** `model_analysis._TRAIN_ACTION['rice']` still byte-identical
to `mlops.TASKS['train_rice']['label']`.

**PART B — Current Weather month/date sync** (`static/js/predict_weather.js`,
client-only; `/api/weather` + providers untouched). The **Month selector is
primary**. Selecting "Current Weather (Online)" or changing the Month while it is
active sets the weather Date to today's day within the selected month (clamped to
the last valid day) and auto-fetches; editing a weather **value** never triggers a
fetch (only a Date or Month change does). **Future month:** no silent last-year
substitution — an info status explains the "up to today" limit, the date picker
stays enabled, and hand-picking a valid past date auto-fetches (date→month sync +
`fetchCurrent`). Programmatic date sets don't dispatch `change`, so no double
fetch/loop. New i18n key `predict-wsrc-future-month` (EN + TL) and an `info` status
style.

> **Superseded 2026-07-26 — see §22.14.** The future-month branch shipped broken
> (`t` shadowed) and its status is now a `warn` alert, not `info`.

**Testing.** `track_algorithms` → rice {pest DT, severity RF, uniform False},
crops {RF, uniform True}. Test-client sweep: Dashboard (Rice Severity = Random
Forest), Predict card (pest DT / severity RF), Model Understanding overview/why/FI
+ switch badge = hybrid, ML Management severity label + "Rice (DT + RF)" badge +
readiness, Prediction/Research Intelligence carry the hybrid; grep confirms no
misleading Rice-only-DT claim remains (analytics pest refs excepted). All routes
200. Part B date logic unit-tested in Node across current/past/future months, day
clamping (Feb 28/29, 30-day months) and leap years. `node --check` passes on every
changed JS; `py_compile` on every changed `.py`. Verification prediction deleted
(the user's own concurrent rows left intact).

## 22.14 Future-month weather: defect fix + completed behaviour (2026-07-26)

Client-only (`static/js/predict_weather.js`, `static/js/main.js`). `/api/weather`,
`app/weather_providers.py`, `app/weather_service.py`, `app/routes.py`, the
`predictions` schema, every model and every dataset: **untouched**.

**Defect.** §22.13 Part B's future-month branch never ran. `syncCurrentToMonth`
opened with `var t = todayParts();`, shadowing the module-scope i18n helper `t()`,
so `t('predict-wsrc-future-month', …)` threw `TypeError: t is not a function`.
The handler died before `showStatus`, so selecting a future month produced **no**
warning and left the previous month's green "Weather loaded — <date>" line and its
hidden provenance inputs on screen — the exact stale-state the sync was meant to
prevent. The Node unit tests cited in §22.13 exercised the date arithmetic, not
this branch, which is why it shipped. Locals renamed to `now` in
`syncCurrentToMonth` and `dateForSelectedMonth`; a comment now marks `t` as
reserved in this file.

**Completed behaviour** (new `showFutureMonthWarning()`, called from
`syncCurrentToMonth` and from `fetchCurrent`'s empty-date path):
no fetch; `clearProvenance()` drops the 8 meta inputs + `weather_snapshot`;
`setRainfallLabel('manual', false)` removes any month-to-date wording; the date
value — which belongs to a different month — is cleared; one visible warning
replaces whatever status was there. Date picker and Get Weather stay **enabled**;
picking a valid past date auto-fetches and the success message replaces the
warning. Already-entered environmental **values** are never wiped (they remain
editable). Clearing provenance is what makes this honest end-to-end: a row
submitted from this state hits the existing `_build_weather_meta` guard
(`mode == 'current' and not reference_date` → `manual`) and is recorded as
**Manual Input** rather than claiming a source it never fetched.

**Coherence hardening.** `fetchCurrent()` now syncs Month from the picked date on
*every* path (previously only the `change` listener did). Without it, pressing Get
Weather while a future month was selected would have loaded a different month's
weather than the one being predicted for.

**Status style.** `showStatus` gained a `warn` kind rendered as
`alert alert-warning py-2 px-2 mb-0` (Bootstrap `text-warning` on the light panel
was too low-contrast to read as a warning). `predict-wsrc-future-month` retext in
EN + TL to the wording requested.

**Testing (real browser, Chrome, local instance on :5055, local date 2026-07-26).**
Current month (July) → auto-fetch, "Weather loaded — July 26, 2026", live Visual
Crossing values. Past month (June) → date 2026-06-26, auto-fetch, success.
Future month (September) from the June success state → **0** fetch calls
(instrumented `window.fetch`), success line gone, amber warning rendered below the
Date/Get Weather row, date cleared, both controls `disabled === false`, all
provenance + snapshot emptied, mode still Current. Then a valid past date
(2025-08-15) → exactly 1 `/api/weather` call, warning replaced by "Weather loaded
— August 15, 2025", Month synced to August, provenance repopulated,
`rainfall_is_partial=1` with the month-to-date rainfall label. Get Weather pressed
under a future month (December) → no fetch, warning repeated. Tagalog string
verified via the language toggle. Console clean across a fresh load + interaction
(the old build threw `TypeError` here). `node --check` passes on both changed JS
files. No prediction was submitted, so `predictions` is unchanged.

## 22.15 ML Management: one Rice training workflow (2026-07-26)

Presentation + one route-level display grouping. **`app/mlops.py` is byte-identical.**
No model, dataset, `.pkl`, preprocessing or feature-engineering code touched; no route
added or removed.

**The redundancy.** `train_rice` was rendered TWICE — the Rice tile in *Training
Readiness* (`admin_ml.html:210-218`) and a card in *Pipeline Operations*
(`admin_ml.html:229-254`) — both POSTing to the identical `/admin/ml/run/train_rice`.
Same for `train_crops`. Nothing was ever merged because no two tasks do the same
backend work: `train_rice` already fits BOTH Rice sub-models and evaluates
(`scripts/run_admin_task.py:62-66` → `run_training(); run_evaluation()`;
`src/train_model.py:139-165`). The "do I need to click two buttons?" confusion was
100% layout, and `evaluate` sitting beside the train card implied a mandatory second
step it never was.

**Disposition.** KEEP the two readiness tiles (the only dataset-aware controls) as the
single training entry point; REMOVE the duplicate `train_rice`/`train_crops` cards from
the page (the task keys stay in `TASKS` — they key `start_task`, `TASK_OUTPUTS`,
`TASK_VERIFY`, `model_status`, backups, rollback and `_archive_version`); MOVE `eda`,
`preprocess`, `features`, `evaluate` into a collapsed *Advanced / Developer Tools*
section, `features` keeping its destructive-overwrite warning verbatim.

**HARD CONSTRAINT — labels are load-bearing, so all new wording is display-only.**
`model_analysis._TRAIN_ACTION` (58-63) must stay byte-identical to
`mlops.TASKS[...]['label']`: the Model Understanding training-events timeline pairs
audit rows on `f'ML Task Start: {action}'`. Renaming a label silently orphans history
with no visible failure. Hence: `mlops.py` untouched, friendly console titles live in a
JS `DISPLAY_TITLES` map, and card/button wording lives in the template.

**Files.**
- `app/admin.py` — new `_ML_ADVANCED_TASKS` (display grouping + render order; preferred
  over a `group` field on `TASKS` so `mlops.py` and its docs stay unchanged) and
  `_ML_ALGO_TRACKS`; `ml_page()` now passes `advanced_tasks` + `algos`. Extracted
  `_algo_badge()` from `model_understanding_page`'s inline logic, now shared by both
  routes (a hybrid collapses to "A + B"; `combined` is prose and reads badly in a badge).
- `templates/admin_ml.html` — "Training Readiness" → **Model Training** with a
  `train_tile` macro; sub-model lines rendered from `algos` and placed OUTSIDE
  `[data-readiness-datasets]` (that container is `replaceChildren()`-ed every poll);
  new `data-train-label`/`data-retrain-label` as the single source for both the server
  paint and the live repaint; metrics card moved below training; Pipeline Operations
  replaced by the collapsed Advanced section; "Open Dataset Management" back-link added;
  version badge now `algos.*.badge`; new `#ml-algo-data` island (`#ml-init-data` shape
  deliberately untouched — `admin_ml.js` reads `init.running` off its top level).
- `static/js/admin_ml.js` — `ALGOS` island reader + `algo()`; `DISPLAY_TITLES`/
  `displayTitle()` (the ONLY `rcTitle` write, so the polled backend label can no longer
  overwrite the friendly one); `setButtonsDisabled` restores `data-rest-label` and
  re-applies `data-i18n="ml-run-btn"` instead of hardcoding 'Run';
  `renderReadiness` reads the button labels from the dataset; version badge and
  `renderRiceReport` headings sourced from `ALGOS`.
- `static/js/main.js` — `ml-workflow-title/-sub`, `ml-open-datasets`,
  `ml-advanced-title/-sub`, `ml-eda-crosslink` in EN + FIL. Sub-model labels REUSE the
  existing bilingual `result-pd-method-pest` / `result-pd-method-severity`; the
  `data-i18n` span wraps only the static label, never the live algorithm name.
- `static/css/style.css` — `.ml-adv-chevron` rotation (+ reduced-motion), so the toggle
  keeps one static label and only the chevron reflects state.

**Single-source fix.** The page previously disagreed with itself: `admin_ml.html:282`
`"Rice (DT + RF)"`, `admin_ml.js:832` `"Rice (DT)"` for the SAME badge (the JS won after
any run), plus a third hardcoded pair in `renderRiceReport`. All now resolve from
`model_metadata.track_algorithms()`.

**Testing (real browser, local instance :5055, admin).** `/admin/ml` renders with zero
console errors; exactly ONE control each for `train_rice` and `train_crops`; 6
`.ml-run-form`s (2 training + 4 advanced) all with `data-task` + `data-label`. After ≥3
poll cycles the sub-model lines survive and the Rice button still reads its contextual
label (the two `renderReadiness` regressions). Real `eda` run: console + 18 steps +
live log, "Outputs verified", Execution Time / Charts generated / Report generated /
Pre-run Backup chips, 12-chart gallery, both report buttons; afterwards the Advanced
buttons still read "Run" and the Rice button was NOT clobbered. Mid-run refresh
reattached (console visible, timer 00:05) — both JSON islands parse. Tagalog toggle:
new keys translate and the live algorithm names survive the swap. Version badges show
"Rice (Decision Tree + Random Forest)". `node --check` on both JS files, `py_compile` on
`app/admin.py`, Jinja parse on the template.

**PRE-EXISTING DEFECT FOUND, NOT INTRODUCED AND NOT FIXED.** Rice
`training_history` is already empty (`available: false, events: []`). The audit log
holds 9 `ML Task Start/Finish: Train Rice Model (Decision Tree)` rows, but §22.12
renamed the label to `... (Decision Tree + Random Forest)`, so `_TRAIN_ACTION['rice']`
no longer matches them. Mango's timeline works (2 events), confirming the mechanism and
this diagnosis. Fix would be to let `_TRAIN_ACTION` carry known historical aliases —
out of scope here, and NOT attempted so this UX change stays presentation-only.
**RESOLVED in §22.16.**

## 22.16 Historical training-action aliases (2026-07-26)

Fixes the §22.15 pre-existing defect. **Read-path only:** `app/model_analysis.py`
(+ one display tag in `static/js/model_understanding_dashboard.js`). No audit row, DB
schema, task label, `mlops.py`, model, dataset or route touched; nothing was migrated or
rewritten — `audit_log` is treated as an immutable historical record.

**Root cause.** `_train_events` matched a single exact string per track. §22.12 renamed
`mlops.TASKS['train_rice']['label']` to `... (Decision Tree + Random Forest)`, so the 9
pre-rename rows (`ML Task Start/Finish: Train Rice Model (Decision Tree)`) stopped
matching. The rename is correct and stays; the *lookup* was too narrow.

**Change.**

- New `_TRAIN_ACTION_ALIASES` (retired labels per `model_track`; `rice` carries
  `'Train Rice Model (Decision Tree)'`, `crops` is empty) and `_train_action_labels()`
  returning the current label FIRST, then aliases, de-duplicated.
- `_train_events` now builds `ML Task Start:/Finish:` variants for every label and
  queries `WHERE action IN (<n placeholders>)` — still parameterised, no string
  interpolation of values. Start/Finish pairing, ordering (`id ASC`, reversed) and the
  returned keys are unchanged; two additive keys per event: `logged_as` (the label on
  the row) and `legacy_label` (set only when that label is retired).
- `_s12_training_history` appends a provenance sentence to `note` when legacy rows are
  present and returns `current_action` + `legacy_actions`. The `training` export marks
  those rows `· logged as "<old label>"`. The dashboard renders a muted badge in the
  Details cell when `legacy_label` is set — additive, no new column.

**Invariant preserved.** `_TRAIN_ACTION` remains byte-identical to
`mlops.TASKS[...]['label']` and is still the ONLY label a new run can write. Aliases are
append-only history; adding one never renames anything. `_compute` continues to read
`events[0]['duration']` for the overview, so Rice's *Training duration* now resolves
(`2s`, its most recent recorded run) instead of `—`.

**Testing.** `py_compile` + `node --check` clean. Against the real `predictions.db`
(9 Rice / 2 crop `ML Task` pairs): rice `available=True, events=9,
legacy_actions=['Train Rice Model (Decision Tree)']`; mango and eggplant unchanged at
2 events with `legacy_actions=[]` and their note untouched. Authenticated test client:
`/admin/model-understanding`, `/rice/data`, `/mango/data`,
`/rice/export/training` all 200; the export lists all 9 runs (including the
`output verification failed` one) with the legacy tag. DB opened read-only — SELECT only.

## 22.17 Dataset/ML workflow clarity pass — "Import Dataset" + visible pipeline (2026-07-27)

Final-polish pass. **Presentation + two read-only derivations. No route added or
removed, no schema change, no model or dataset touched, and the import/training
pipelines are byte-identical in behaviour.**

**Files.** `app/datasets.py` (metadata + two pure helpers), `app/admin.py`
(`datasets_page` composes the display dicts), `templates/admin_datasets.html`,
`templates/admin_ml.html`, NEW `templates/partials/workflow.html`,
`static/js/admin_datasets.js`, `static/js/main.js` (i18n EN+TL),
`static/css/style.css` (appended component layer),
`templates/admin_data_preparation.html`, `templates/admin_dataset_intelligence.html`,
`static/js/dataset_intelligence.js` (stale cross-page wording).

**1 — Rename (display only).** "Replace & Prepare Dataset" → **Import Dataset**
everywhere it is user-visible (card button, modal title, modal submit, cross-page
CTAs, panel-facing docs). `prepare_import()`, `POST /admin/datasets/<key>/import`,
the audit action `CSV Import` and every flash message are untouched, so audit
history and tests keep matching. First-import vs replacement is NOT a new backend
mode: it never was one — the modal now *states* which case applies, read from
`data-records` / `data-exists` on the button the page already renders.

**2 — `datasets.pipeline_stages(meta)` (new, pure).** Returns the five documented
stages (`import → validation → cleaning → features → ready`) with a state in
`done | current | failed | skipped | pending | running`. It RE-READS the summary
`prepare_import` already persisted via `_write_state` plus the live
`dataset_status()`; it computes no statistic, opens no CSV and writes nothing.
Attached in `datasets_page()` (`dict(m, stages=…)`) rather than inside
`get_meta()`, so every other consumer of the meta dict is unaffected.
Accuracy rules encoded there:
  - validation reports `valid_rows` (pre-dedup) and cleaning reports
    `duplicates_removed`, so the two never double-count the same rows;
  - `rows_corrected` counts rows whose cells cleaning rewrote **at all**,
    including pure numeric re-formatting (`'0'`→`0.0`) — hence a clean re-import
    of an unchanged file reports ~99% "corrected". The counter is UNCHANGED; the
    label is now "N rows normalised (spacing, label spelling and number
    formatting)", which is what it actually measures;
  - weather skips feature engineering and never claims a model was trained from it;
  - the final stage IS the live status, so the card no longer shows a status badge
    and the strip separately (one fact, one place).

**3 — Stale-summary honesty (`summary_describes_current_file`, new, pure).** The
stored summary describes the imported file, but the file can change afterwards
(record edits here, or a rebuild by the project's data scripts). `_write_state`
now also records `summary_at` + `summary_ts` when it writes a summary
(`updated_at` alone moves on `_mark_changed`, which made an old summary look
fresh); `get_meta` exposes `summary_updated`, `summary_ts`, `mtime`. When
`mtime > summary_ts + 60s` the card says so in one line. Legacy state files
without `summary_ts` fall back to parsing `summary_at`; unknown → no claim.
Rice is the live example: state from Jul 25 (2156 rows) vs a file rebuilt Jul 26
(467 records) — previously shown side by side with no explanation.

**4 — Shared workflow map** (`partials/workflow.html`, macro `workflow_map(active)`):
the 9-step Import → … → Ready for Prediction sequence, rendered on Dataset
Management (`'data'`) and ML Management (`'train'`) with the current phase
highlighted and each step marked "You choose/click" vs "Automatic". Fixed
documented sequence; it reads no state and triggers nothing.

**5 — Duplicate/step audit.** Dataset card: status badge removed (now the final
pipeline stage); "Last preparation" badge block removed (its five counts are the
stage details); "Open ML Management" badge + full-width "Dataset Intelligence"
button + "Continue to Data Preparation" link collapsed into ONE contextual
next-step CTA (only when `Ready to Retrain` / `Validation Failed`) plus a quiet
"Analyse:" line. Action row is now Import (primary, amber) → View / Edit → Export.
ML Management already had one control per track (§22.15) — unchanged; only the
sub-copy now says datasets are prepared *on import*.

**Constraint preserved.** `mlops.TASKS[...]['label']` and
`model_analysis._TRAIN_ACTION` were NOT touched — renaming a *task* label orphans
training history (§22.16); the renamed string here is a dataset button, which no
audit row matches on.

**6 — i18n (EN + FIL together).** New keys for every string added here, plus the
map's 9 step labels / 5 "kind" captions and the 4 fixed card stage labels, so the
Tagalog view is no longer half-translated. Also filled 18 pre-existing gaps on ML
Management (`ml-th-*`, `ml-metrics-title`, `ml-versions-title`, `ml-last-trained`,
`ml-versions-empty`, `ml-run-btn`, `ds-advisory`). **Deliberately NOT translated:**
`ml-active`, `ml-archived`, `ml-no-metrics` — `admin_ml.js` (818–894) rewrites those
cells as plain English after every poll, so a dictionary entry would leave the table
half-translated after a run; and the live status vocabulary (`Ready to Retrain`,
`Current`, …) plus the Python-generated stage details, which carry live numbers.
Verified: no duplicate keys, EN ⊆ FIL, every rendered key resolves.

**Browser verification (user's own instance, admin, EN + FIL).** Both pages render
as designed; one real defect found and fixed there: the 9-step map wrapped and
orphaned "Ready for Prediction" onto its own row (`.wf-step` was `flex: 1 1 8.5rem`
→ now `flex: 1 1 0; min-width: 6rem`, so the row fits on a desktop container and
still stacks under 576px). Import modal opens with the correct replacement context
("836 records are in use now"), the four automatic steps, the column-count hint and
a cleared file input — **the modal was never submitted; no dataset was imported and
no model was trained.** The FIL toggle now translates the map, the stage names, both
CTAs and the stale-summary note.

**Testing.** `py_compile` (app/datasets.py, app/admin.py,
scripts/generate_demo_datasets.py) + `node --check` (main.js, admin_datasets.js,
dataset_intelligence.js) clean. Authenticated test client: `/admin/datasets`,
`/admin/ml`, `/admin/datasets/rice`, `/admin/dataset-intelligence`,
`/admin/data-preparation` all 200; exactly one `wf-map`, 9 `wf-step`, 4 import
buttons, 4 pipeline strips, zero occurrences of the old label. Pipeline stages
verified against the REAL state for all four datasets and against a **sandboxed
real run of `prepare_import`** (paths, backups and state redirected into a temp
dir on the same drive; project files verified byte-identical afterwards) for four
cases: clean re-import, dirty upload (2 duplicates + 2 invalid rows → 2 rejected),
schema mismatch (hard abort), and an out-of-band file change (staleness flips to
False). No dataset was imported, and no model was trained, through the running app.

## 22.18 Dataset Intelligence vs Data Understanding — de-duplication (2026-07-27)

Information-architecture split. **Two read-only engines re-scoped; no route added
or removed, no schema change, no model or dataset touched.** Both pages were
computing the same facts independently, so they read as two versions of one report.

**Files.** `app/dataset_profile.py`, `app/eda_analysis.py`,
`templates/admin_dataset_intelligence.html`, `templates/admin_eda.html`,
`static/js/dataset_intelligence.js`, `static/js/eda_dashboard.js`,
`static/js/main.js` (i18n EN+TL).

**Overlap found (audited section by section).**

| Topic | Dataset Intelligence | Data Understanding | Disposition |
|---|---|---|---|
| Identity tiles | §1 (10 tiles) | §1 (10 tiles, 7 identical) | DI keeps the operational set; EDA slimmed to analysis context |
| Missing values | §4 (2 tiles) | §3 (per-column table + chart) | → **DI only** (richer version moved over) |
| Duplicates | §5 (2 tiles) | §4 (count + sample rows) | → **DI only** (sample moved over) |
| Statistics | §7 Quick Statistics (6 values) | §2 Descriptive Statistics (full describe) | → **EDA only**; DI §7 deleted |
| Limitations | §9 Data Limitations | §14 Research Limitations | split by kind: dataset limits → DI, interpretation caveats → EDA §11 |
| Coverage vs class/seasonal | §6 (which values exist) | §8/§9 (how many per class) | complementary — both kept |
| Validation status | implicit in the verdict | — | → **new DI §3** |

**Dataset Intelligence — "is this dataset ready for training?" (10 sections).**
New `§3 Validation Status` renders `dataset_profile._validation`, which REUSES
`datasets.pipeline_stages()` (§22.17) plus the live `invalid_rows` this engine
already computed — the two pages therefore cannot disagree about whether a dataset
passed validation. `§5 Completeness & Missing Values` and `§6 Duplicate Records`
are now JS-rendered from new pure helpers `_missing_by_column` / `_duplicates`,
each stating status → impact → action (blocking vs optional blanks; duplicate
train/test leakage; "re-importing de-duplicates automatically"). `§7 Quick
Statistics` and the `statistics` payload key are **deleted** — grep-verified that
only the removed markup consumed them (`data_preparation_analysis` and
`research_analysis` read `profile`/`quality`/`coverage` only, all untouched).
Data Limitations gained the two structural items EDA no longer carries.

**Data Understanding — "what patterns exist?" (11 sections).** `_s3_missing`,
`_s4_duplicates` and `_s14_limitations` deleted from the engine, the payload, the
section registry and `RENDERERS`; `renderMissing` / `renderDuplicates` /
`renderLimitations` removed from the JS. `_s1_overview` no longer computes
`missing_cells` / `missing_pct` / `duplicate_rows` / `dataset_size` / `filename`
and gains `n_numeric`. `_s13_insights` dropped its duplicate/missing bullets and
returns a new `caveats` list (small sample, class imbalance, synthetic share, US
units, association-not-causation) rendered under a "Caveats for interpretation"
heading. Renames: Dataset Overview → Dataset Snapshot, Data Distribution →
Feature Distributions, Dataset Insights → Research Insights.

**Not changed (deliberate).** `data_preparation_analysis._s5_missing` / `._s6_duplicates`
are a THIRD view of the same columns, but framed as *how the pipeline treats each
column* (`treatment`/`kind` per column) rather than as a health metric — a
different question, on a different CRISP-DM phase, so it stays. Flagged here so a
future pass does not "fix" it by accident.

**i18n.** New `di-s-validation` / `di-explore` and reworded `di-lede` / `di-advisory`
/ `di-next` / `di-view-eda` / `di-s-completeness` in EN + TL; nine orphaned keys
(`ds-intel-stats`, `ds-intel-s-*`, `ds-intel-missing`, `ds-intel-dupes`) pruned
after grep-verifying no remaining consumer. EDA has no i18n keys (pre-existing).

**Testing.** `py_compile` (both engines) + `node --check` (three JS files) clean.
28 authenticated routes 200 including all eight JSON endpoints; anon 302, staff 403.
Payloads asserted per dataset: `statistics` absent from all four profiles;
`missing`/`duplicates`/`limitations` absent from all four EDA payloads (11 sections
each). Browser (user's instance, admin, hard reload): DI renders 10 sections —
Validation Status shows the verdict, the four fact tiles, the five pipeline stages
and the stale-import note; Duplicate Records shows the impact statement, the two
matched Rice rows and the re-import action; DOM-verified 4 limitation bullets
(including both new ones) and 3 Recommended Actions. EDA renders 11 sections with
the new titles and no missing/duplicate/limitations section. Zero console errors.

## 22.19 Predict — Prediction Review confirmation modal (2026-07-27)

A pre-submit confirmation step. **Presentation only: the POST body, the request
path, `/api/weather`, `src/predict.py`, `src/predict_crops.py`, `src/ood_check.py`
and every model artifact are untouched.** No route added.

**Files.** `app/model_metadata.py` (+`prediction_review_meta()`), `app/routes.py`
(one additive template kwarg), `templates/predict.html` (data island + modal),
NEW `static/js/predict_review.js`, `static/css/style.css` (appended `.review-*`
layer), `static/js/main.js` (30 i18n keys × EN/FIL).

**Mechanism.** `predict_review.js` listens on `#predictForm`'s `submit`. Because
every input carries `required`, that event fires ONLY after the browser's own
constraint validation passes — so "All required fields completed" is a fact at
that instant, not a re-implemented check. The handler `preventDefault()`s, reads
the form, shows the modal; the confirm button sets `form.dataset.reviewConfirmed`
and calls `form.submit()`, which does not re-fire the listener and posts the form
verbatim. **The module contains no assignment to any form field** — grep-verified:
its only writes are `textContent`/`innerHTML` on `[data-review]` slots inside the
modal.

**No rule is redefined.** `model_metadata.prediction_review_meta()` hands the
browser exactly two server-side facts:
  - `wet_months` from `feature_engineering.WET_SEASON_START/END` (the constants
    behind `classify_season`), so the displayed season cannot drift from the
    feature the pipeline computes;
  - `ranges` from `ood_check._load()` + `_LABELS`/`_UNITS` — the SAME
    `models/training_ranges.json`, labels and units the post-prediction
    out-of-range banner uses, and `Month` is skipped exactly as
    `check_inputs` skips it.
Weather source and effective date are read from the mode radios and the hidden
provenance inputs `predict_weather.js` already maintains (§21); the modal never
calls a weather provider.

**Failure behaviour (a confirmation must never trap a user).** Missing/unparseable
data island → range line omitted, modal still confirms. Bootstrap absent → the
listener is never attached and the page submits as before. An exception inside
`populate()` → the handler sets the confirm flag and submits immediately. The
out-of-range notice is informational: the confirm button is never disabled.

**Placement.** The modal is rendered OUTSIDE `<form id="predictForm">` and every
control in it is `type="button"` — asserted in the test suite below, so it cannot
submit the form by itself.

**Testing.** `py_compile` (model_metadata, routes) + `node --check`
(predict_review.js, main.js) clean. Rendered `<form>` markup diffed against a
pre-change snapshot: **byte-identical, 17 035 bytes, all 21 field names unchanged**.
Data island parses with `wet_months == [6,7,8,9,10,11]` and all three crops'
five features. Asserted: modal offset > `</form>` offset, and no `type="submit"`
within the modal. i18n: 30 review keys in both EN and FIL, no duplicates, EN ⊆ FIL,
every key used by the template or the script resolves.

**Browser (user's instance, Rice / Bagumbayan / August / Heading, manual weather).**
Modal opens on submit showing Rice · Bagumbayan · August · **Wet Season (derived
automatically)** · Heading · Manual Input · "Manual Input — no source date", the
five environment chips (30.5 °C, 85 %, 250 mm, 34 °C, 26 °C) and two green ticks;
whole dialog ≈340 px tall — one screen, no scrolling. With rainfall 1500 mm the
status line becomes ⚠ "One or more values are outside the training range…" with
the detail `rainfall (1500 mm; trained range 2.29–1323.66 mm)` and the confirm
button stays enabled. **Back to Edit** returned every field unchanged (verified:
setting rainfall afterwards reported `previous: 250`). **The final Generate
Prediction was deliberately NOT pressed** — `predictions` table still holds 107
rows, newest 2026-07-25, so no prediction was generated during verification.
Zero console errors.

## 22.20 Information Popover system (2026-07-27)

Contextual help across the app. **Presentation only** — no prediction logic, model,
confidence calculation, recommendation, schema, training pipeline or existing API
response shape is touched. One new read-only endpoint; no route removed or changed.

**Files.** NEW `app/help_registry.py`, NEW `static/js/info_popover.js`,
`app/routes.py` (+`GET /api/help`), `app/display_filters.py` (+`help_key` filter),
`templates/base.html` (one script tag), `static/css/style.css` (appended `.info-pop`
layer), and `data-help` attributes in `predict.html` (13), `dashboard.html` (5),
`history.html` (1), `admin_dataset_intelligence.html` (9), `admin_eda.html` (6 via a
section→key map), `research_validation_dashboard.js` (6) and `crop_intelligence.js`
(dynamic per class name).

**Single-source composition (the point of the module).** `help_registry` AUTHORS only
plain-language text. Everything else is imported so it cannot drift:
  - `pest_taxonomy.TAXONOMY` supplies each pest's category, scientific agent and icon,
    and `CROP_OUTBREAKS` supplies the crop for the eyebrow line ("Rice Insect Pest");
  - `model_analysis._s16_help()` supplies the ENGLISH wording of all twelve ML terms,
    so the Model Understanding help section and the popovers are the same sentences.
    `decision_tree` / `random_forest` add a Filipino block only (they appear on the
    farmer-facing Predict page); their English is still the glossary's.
60 topics; 29 carry Filipino (16 pests + 13 prediction terms), per the agreed split.

**Endpoint.** `GET /api/help` returns `{version, topics}` with an ETag derived from a
content hash and `Cache-Control: private, max-age=3600`; a conditional GET answers
304. Login is enforced by the existing blueprint `before_request`, which already
answers `/api/*` with JSON 401 — verified, not assumed.

**Component.** One `<div class="info-pop">` created lazily and reused; one delegated
listener set, so markup injected later by the dashboard/EDA/analytics renderers is
covered with no re-initialisation. Registry fetched once, cached in `sessionStorage`
by `version` and revalidated in the background. Desktop: hover/focus with a 120 ms
open and 150 ms close grace so the pointer can enter the popover. Mobile (<576 px):
bottom sheet with backdrop. Positioning flips above when short of room and clamps to
an 8 px viewport margin.

**Capture-phase click handling — the one non-obvious detail.** A ⓘ mark frequently
sits INSIDE another control (an EDA/DI collapse header). Bootstrap registers its
delegated click listener on `document` when its bundle loads, i.e. BEFORE this file,
so a bubble-phase `stopPropagation()` runs too late and the section still toggles —
observed in the browser during this work. The click and keydown handlers are therefore
registered with `capture: true`, which stops the event before it reaches Bootstrap.
Any future help mark placed inside an interactive control depends on this.

**Accessibility.** Non-focusable anchors get `tabindex="0"` + `role="button"` on first
encounter; the anchor receives `aria-describedby="infoPopover"` while open; Esc closes
and restores focus; Enter/Space activates a ⓘ; `prefers-reduced-motion` disables the
fade. The popover is `aria-hidden` when closed.

**Fails soft by design.** Fetch failure, unknown key, missing Bootstrap, or the script
absent entirely → the element behaves exactly as before. A missing explanation can
never break a page.

**Testing.** `py_compile` (3 modules) + `node --check` (7 scripts) clean. Registry
integrity script asserts: all 21 literal `data-help` keys in `templates/` and
`static/js/` resolve; all 60 topics have a title and description; all 16 taxonomy
classes have a topic (so a prediction can never name a class with no explanation);
all 29 farmer-facing topics carry Filipino; no topic exceeds ~140 words. 19 routes
200; `/api/help` 200 authenticated, **401 JSON anonymous**, 304 on conditional GET.
Predict POST contract re-verified by field names + method + action (the form markup
itself is no longer byte-identical — a label gained a ⓘ — so the guard now compares
the 21 field names, which are unchanged). Extensibility proof from the brief executed:
a temporary topic was added to the registry, served by `/api/help`, and
`info_popover.js` was confirmed byte-identical throughout; the probe was then removed.

**Browser verification — PARTIAL, stated honestly.** On the live instance the popover
was confirmed to open on hover over the Dataset Intelligence "Validation Status" ⓘ
with correct eyebrow/title/description/blocks, and to close on pointer-out. The
collapse-toggle conflict was found there and fixed. **The capture-phase fix itself,
the mobile bottom sheet, keyboard focus/Esc, and the Predict/Crop Intelligence/
Research Validation anchors were NOT re-verified in the browser** — the browser tool
hit a usage limit mid-session. Those remain to be checked manually.

*Superseded by 22.21: that verification was completed, and it disproved the
capture-phase claim in the paragraph above. Read 22.21 before trusting it.*

## 22.21 Information Popover — completed browser verification + three fixes (2026-07-28)

The verification deferred in 22.20 was carried out against the running instance.
It found **three genuine defects**, all in `static/js/info_popover.js`. No registry
entry, template, route, model, dataset or prediction was touched; `app/help_registry.py`
is unchanged and `/api/help` still serves the same 60 topics (version `40b7220886ef`).

**Fix 1 — `document` capture was still too late; the listeners moved to `window`.**
22.20 states that a capture-phase listener on `document` stops the event before
Bootstrap. **That is wrong, and the ⓘ inside every collapse header still toggled its
section.** Bootstrap 5 registers *delegated* data-api handlers as
`addEventListener(type, fn, /* useCapture */ true)` — so Bootstrap is *also* on
`document` during capture, and `bootstrap.js` loads first. `stopPropagation()` never
cancels listeners already bound to the same node, so Bootstrap always won. Traced
live: `hide.bs.collapse` fired *before* our own capture probe. The click and keydown
handlers are now bound to **`window`**, the first node in the capture path.
Verified: all 6 EDA marks and both Dataset Intelligence header marks open with
`collapseChanged: false`, while clicking the header itself still toggles normally,
and Bootstrap dropdowns/links are unaffected.

**Fix 2 — clicking a ⓘ could never open it (would have broken touch entirely).**
A pointer click focuses the mark, `focusin` opened the popover, and the click arriving
milliseconds later read it as "already open" and toggled it shut — net effect, nothing
happened. On desktop hover hid the bug; on a touch screen, where tap is the *only*
way in, the feature would have been dead. `focusin` now opens only for **keyboard**
focus (`:focus-visible`, with a try/catch that keeps the old behaviour where the
selector is unsupported); pointer and touch fall through to the click toggle.
Verified: pointer focus alone no longer opens, tap opens then closes on second tap,
real Tab-key focus opens with a visible focus ring, Esc closes and restores focus,
Enter reopens without submitting the Predict form.

**Fix 3 — no ⓘ was reachable by keyboard at all.** `makeFocusable()` only ever ran
from `mouseover`/`focusin`/`click`, and `focusin` cannot fire on a `<span>` that is not
yet focusable — so the "works with no pointer at all" keyboard path in 22.20 was
unreachable without first using a mouse. A startup sweep plus a `MutationObserver`
(marks are rendered from JSON on EDA / Crop Intelligence / Research Validation) now
put every `[data-help]` in the tab order. The queued sweep uses `setTimeout`, **not**
`requestAnimationFrame`, because a background tab pauses rAF — caught live on
/crop-intelligence, where 4 of 16 marks stayed non-focusable while the tab was hidden.

**Also verified.** Hover open/close with the grace period; outside-click dismiss;
Esc; viewport positioning (opens below, flips `is-above` near the bottom, clamped to
the 8px margin at both edges — measured at anchor x=2 and x=viewport−20); the mobile
branch (`info-pop-sheet` + visible backdrop, backdrop tap dismisses); the Filipino
path (`Yugto ng Paglaki`). Pages: Predict (3), Dashboard (5), History (1), Dataset
Intelligence (9), EDA (6), Crop Intelligence (16, `.help-term` — hover/focus by
design, tap covered by the mobile branch). Every rendered key resolves against
`/api/help`; 17 routes 200; **zero console errors**.

**Not defects, recorded so they are not re-investigated.** `/analytics` has no
`data-help` marks — the page was never integrated, and none were added here.
`.help-term` marks do not open on a desktop *click* by design (hover and keyboard
focus serve desktop; the mobile branch serves touch).

**No prediction or training was run:** verification used read-only navigation and the
existing `/api/help` endpoint only.

---

# SECTION 23 — THESIS CHAPTER: PROTOTYPE SYSTEM / DASHBOARD DEVELOPMENT (2026-07-29)

Companion to implementation report §30. Line citations are indicative anchors, not a
contract.

> **Numbering note.** This file contains a pre-existing collision: SECTIONs 14, 15 and 16
> each appear twice (around lines 1198/1333, 1217/1384 and 1300/1425). It was **not**
> renumbered — doing so would invalidate every cross-reference and line citation in a
> 250 KB defence document. This section is numbered 23 to continue past the highest existing
> section (22) without compounding the collision. Future sections should continue from 24.

## 23.1 What this section covers

A documentation-first task: produce the thesis "Prototype System / Dashboard Development"
chapter from an audit of the running system, not from assumption. Six new chapters
(Parts 10–15), one appendix, five diagram sources with rendered output, three corrections,
and cross-links into the existing set.

## 23.2 The audit method

| Claim type | How it was established |
|---|---|
| Table, column, type, default, constraint | `sqlite_master` + `PRAGMA table_info` against the live `predictions.db` |
| Foreign keys | `PRAGMA foreign_key_list` on all four tables — empty for every one |
| Indexes | `SELECT name, tbl_name FROM sqlite_master WHERE type='index'` — one row, the implicit `sqlite_autoindex_users_1` |
| Deployed algorithm | `joblib.load` each `.pkl` and read `type(m).__name__` + `get_params()` — **not** from source comments |
| Metrics | read from `models/evaluation_results.json` and `models/crop_models_report.json` |
| Routes | `app.url_map.iter_rules()` from `create_app()` — 61 rules |
| Library versions | imported in the running interpreter; `importlib.metadata.version` for Werkzeug |
| Feature presence | route + template + JS file located before the feature was listed |

## 23.3 Schema facts recorded

`app/__init__.py:19-130` `_init_db()` — the single source of all DDL, called at `:152` and
re-called after restore at `app/admin.py:811-812`.

- `predictions` — 26 cols. Base 14 at `:21-38`; `rainfall` `:42-43`; `predicted_by` `:46-47`;
  11 provenance cols `:57-71`. Written only by `app/routes.py:337-372`. **No UPDATE or DELETE
  path exists anywhere in the codebase** — verified by grep.
- `users` — 7 cols `:73-85`. Seed `:116-128`.
- `audit_log` — 7 cols `:86-96`. Single writer `app/db.py:22-43`.
- `model_versions` — 9 cols `:97-108` + `dataset_fingerprint` `:112-114`. Writer
  `app/mlops.py:302-309`.

**Live counts at audit:** predictions 113, users 2, model_versions 13, audit_log 321.

**The `track` CHECK admits only `rice` and `crops`.** Mango and eggplant are display tracks
(`_MU_TRACKS`), never DB values — documented explicitly so a reader diffing the UI against the
DB does not conclude a value is missing.

## 23.4 Non-tables enumerated

Recorded so they are never re-documented as tables: `datasets.DATASETS`
(`app/datasets.py:42-104`, a dict over four CSVs); `mlops.TASKS` / `_job`
(`app/mlops.py:51,146-157`, in-memory, lost on restart — **there is no jobs table**);
`data/processed/_dataset_state/<key>.json`; `models/*.pkl` and `*.json`;
`logs/ml/*.log`; `backups/**`; report exports (temp dir + one `audit_log` row — **there is no
exports table**).

Training history is reconstructed by pairing `audit_log.action` prefixes `ML Task Start:` /
`ML Task Finish:` — `app/model_analysis.py:530-555`. This makes task-label renames
history-fragmenting, which is why the retired-label alias list exists.

## 23.5 Change 1 — models/training_ranges.json regenerated

**Gate, run before touching anything** (read-only):

```
datasets.fingerprint('rice')            -> 7a55c2bd5e864cf6
mlops.dataset_fingerprint_for('rice')   -> {'rice': '7a55c2bd5e864cf6'}
mlops.dataset_matches_model('rice')     -> True
```

Match confirmed, so the rebuild was authorised. `models/training_ranges.json` was
checkpointed, then `src/build_training_ranges.py` was run.

Rice envelope 467 rows to 2153 rows; `temp` 25.30–37.93 to 24.48–37.98; `tempmax`
26.83–42.42 to 27.00–43.04; `tempmin` 21.17–32.14 to 21.22–32.33; `humidity` 45.02–97.77 to
45.02–97.89; `rainfall` 2.29–1323.66 to 0.19–1342.16. Mango and Eggplant blocks compared
equal before and after (`old['ranges'][c] == new['ranges'][c]` returns `True`).

**Post-checks:** all 18 `models/*.pkl` retain pre-session mtimes; `training_ranges.json` is the
only file under `models/` modified in the session; four table counts unchanged;
`max(audit_log.id)` still 321.

Note the `crops` track has `dataset_fingerprint = NULL` (archived before that column existed),
so `dataset_matches_model` returns `None` for mango and eggplant. The rebuild was justified on
the rice gate alone; the crop envelopes were already consistent with
`crop_models_report.json` (836 / 613) and are unchanged.

## 23.6 Change 2 — src/predict.py unsupported statistic removed

`_build_explanation()` at `:207`. Three edits, all text:

- `:219` comment reading "Humidity — highest importance feature per model (38% importance)"
  replaced with a note stating live weights are in `models/evaluation_results.json` and must
  not be hard-coded here.
- `:224` **user-visible string** — the clause "with a feature importance weight of ~38% in the
  ML model." was removed. Replaced with "Sustained humidity at this level is a
  well-established driver of fungal and bacterial disease outbreaks in Balanga's climate."
- `:238` comment reading "Temperature — second highest importance (~32%)" given neutral
  wording.

Ground truth from `evaluation_results.json` pest model: `temp_range` 0.3992, `tempmax` 0.2697,
`Month` 0.1366, `humidity` **0.0489**. The claim was wrong by roughly 8 times.

**Unchanged:** every branch condition, every threshold, `classify_humidity`, the number of
bullets emitted, and every other string. `python -m py_compile src/predict.py` passes.
No predictor was invoked during verification — the change is a literal string substitution
inside one branch, and running it would have created a prediction.

## 23.7 Change 3 — 05_Backend_Architecture.md section 5 corrected

Added the 11 provenance columns with the note that they are metadata assembled post-inference
(`app/routes.py:1194-1202`) and never model features. Replaced three frozen counts
(`predictions` 98, `audit_log` 218, `model_versions` 10 plus stale active labels) with the
introspection commands that produce current values, keeping audit-date figures only as
parentheticals. Added a pointer making Part 11 authoritative.

## 23.8 Diagrams

`docs/thesis_training/diagrams/` — Mermaid is the source of truth; Graphviz renders for print.

`ml_integration_workflow.dot` uses `splines=polyline`, **not** `splines=ortho`: under `ortho`
Graphviz silently drops edge labels, which removed the "on any inference exception" and
"needs retraining" annotations. Recorded so it is not "optimised" back.

Mermaid CLI (`mmdc`) is not installed and no Node toolchain exists in this project; `.mmd`
files are viewed via VS Code preview or mermaid.live. This is exactly why the Graphviz
companions exist.

## 23.9 Verification performed

- `python -m py_compile src/predict.py` — passes.
- `app.url_map` — 61 rules enumerated; every route named in Part 13 confirmed present.
- Every documented table/field name diffed against `sqlite_master` / `PRAGMA table_info`.
- `dot -Tpng` and `dot -Tsvg` on both `.dot` files — clean, no warnings after the spline fix.
- Credential scan over all new documents for the default admin/staff password literals, the
  fallback secret-key literal, hash prefixes (`scrypt:`, `pbkdf2:`) and assigned API-key
  values — no matches.
- Row counts before and after the whole session: identical (2 / 113 / 13 / 321).

**No prediction created. No training run. No database record altered.** Checkpoint with
SHA-256 manifest at `backups/docs_checkpoint_20260729_004013/`.

## 23.10 Left deliberately unfixed

> **Superseded — see SECTION 24.** The stale defence figures described below were flagged
> here on 2026-07-29 and then **corrected on the candidate's instruction later the same day**.
> The paragraph is retained for the record; it no longer describes the current state.

~~`09_Thesis_Defense_Guide.md` sections 3 and 13, and `03_Administrator_Role.md:209`, carry
stale metrics and stale counts. Flagged in a warning table at the head of the new `09`
section 14 rather than edited — these are memorised defence numbers and the candidate must
decide.~~

Also documented but not changed: `templates/eggplant.html` is orphaned (no route, no include);
history export covers the visible page only; `/api/predict` skips whitelist validation and
does not persist; report exports accumulate in the OS temp folder; Bacterial Leaf Blight has
no entry in `PEST_SPECIFIC_ADVICE` and falls through to `_GENERIC_ADVICE`; severity confidence
and prediction source are not persisted.

---

# SECTION 25 — TRENDS & FORECAST: APPROVED vs EXPLORATORY SCOPE SEPARATION (2026-07-30)

> **Numbering note.** SECTION 23.10 contains a "see SECTION 24" pointer, but no SECTION 24
> heading was ever written. This section is numbered 25 rather than 24 so that dangling
> reference is not silently redirected to unrelated work.

## 25.1 Scope of the change

Presentation, routing and read-path only. **Not touched:** `src/forecasting.py`,
`src/analytics.py`, `app/forecast_ops.py`, `app/forecast_sections.py`,
`scripts/run_forecast_task.py`, any dataset, any `.pkl`, any classifier, any real
`models/versions/*` artifact. No model was trained or retrained in the live system and no
forecasting algorithm, backtest result or lifecycle rule was altered.

## 25.2 Files changed

| File | Nature |
|---|---|
| `app/forecast_active.py` | **+** `comparison_summary()`, `_horizon_window()`, `_num()` — read-only, additive |
| `app/routes.py` | `api_crop_modules` scope modes; `analytics_view` dead-call removal |
| `templates/analytics.html` | jump nav, disclaimer consolidation, titles, moved scope panel, empty-state card, comparison block, `crop_required()` macro |
| `static/js/analytics_dashboard.js` | coercion removal, scope-mode branch, comparison cards, `selectCrop`, deferred scroll, `metricNum`, `escKeepStrong` |
| `tests/test_analytics_scope.py` | **new** — 39 tests |
| `tests/test_forecast_rbac.py` | one test rewritten (see 25.6) |
| `scripts/sandbox_analytics_demo.py` | **new** — sandbox-only verification harness |
| `AUTH_RBAC_IMPLEMENTATION_REPORT.md` | section 31 |
| `AUTH_RBAC_DEVELOPER_AUDIT.md` | this section |

## 25.3 API contract change — `/api/analytics/crop-modules`

`crop` now defaults to `All` (was `Rice`); an unrecognised crop falls back to `All` (was `Rice`).
A bare request therefore no longer returns Rice data.

New response fields: `scope_mode` (`all_crops` or `single_crop`), `package_state`
(`active`, `none` or `requires_crop`), `package_scope` (`crop_level` or null),
`package_scope_label`, `pest_filter_active`, `comparison`. Under `all_crops`, `forecast` and
`risk_outlook` become `{available: false, requires_crop: true, reason: ...}`. Every pre-existing
field keeps its shape, so all existing renderers continue to work
(`test_legacy_forecast_blocks_are_still_returned` still passes unchanged).

## 25.4 Invariants preserved

- **No silent broadening.** The `needs_confirmation` gate is functionally untouched; only its
  wording changed. Verified live: Eggplant + Aphids (122 monthly periods, **9** active months,
  below the 12-active-month minimum) produces the gate, produces no projection, and only widens
  after the explicit click.
- **No merged all-crop forecast.** `crop == 'All'` never calls `build_forecast_modules` or
  `_build_risk_outlook`. Raw observation counts from the three crop datasets are never summed.
- **A crop-level version is never presented as pest-specific.** Asserted by
  `package_scope` / `package_scope_label`, and by
  `test_the_approved_package_is_identical_with_and_without_a_pest_filter`.
- **RBAC unchanged.** The admin-only markup uses the existing
  `{% if current_user and current_user.role == 'admin' %}` idiom, including inside the new
  empty-state card, so staff never receive the "Manage Forecast Model" action at all.

## 25.5 Bugs found during verification (all fixed)

| Symptom | Cause | Fix |
|---|---|---|
| Rice MASE displayed as **1** | comparison card used `fcNum` (`Math.round`) for an error metric | new `metricNum` (3 dp) for all error metrics |
| Interval coverage shown as "0.8%" | `coverage80/95` are 0-1 fractions from `forecasting.fold_metrics` | scale by 100 at render |
| "View Details" overshot the target by ~1111 px | Chart.js sizes canvases after markup lands, changing height above the anchor | `flushPendingScroll`: two animation frames, then re-assert at 500 ms |
| Server-supplied disclaimer silently dropped | `setText('fcpkg-disclaimer-text', ...)` targeted an element that never existed | dead call removed; wording is now fixed in the template |
| Backend `<strong>` rendered as literal text | escaping the reason also escaped its intended markup | `escKeepStrong` — escape all, restore only `<strong>` |

**Security note.** That reason string interpolates the `pest` query argument and was previously
inserted into `innerHTML` unescaped. `escKeepStrong` now escapes it in full and restores only the
one known tag, so a crafted `?pest=` value can no longer inject markup.

## 25.6 Test whose contract was deliberately reversed

`tests/test_forecast_rbac.py` —
`test_pest_specific_scope_is_never_served_as_an_approved_version` asserted
`payload['package'] is None` whenever a pest filter was active. That rule is now wrong: it removed
the only backtested output on the page and replaced it with an unlabelled exploratory projection.
Renamed to `test_pest_specific_scope_is_never_presented_as_a_pest_specific_version`, it now
asserts the invariant that actually matters — the package is served **with** an explicit crop-level
scope and label, the label never names the filtered pest, and the pest-specific projection appears
separately in the exploratory block. Recorded here because it rewrites a previously guarded
invariant.

## 25.7 Sandbox verification — exact paths and isolation

`scripts/sandbox_analytics_demo.py` stands up a fully isolated instance and runs the **real**
lifecycle (validate, backtest, champion by MASE, approve, activate) per track.

| Item | Path used on 2026-07-30 |
|---|---|
| Temporary database | `C:\Users\RESTYD~1\AppData\Local\Temp\pestdss_sandbox__kg1t78y\sandbox_predictions.db` |
| Sandbox artifacts | `B:\PestDASHBOARD\models\versions\_sandbox_da010981` |
| Preserved run logs | scratchpad `sandbox_logs/` (`forecast_rice_*.log`, `forecast_mango_*.log`, `run.log`) |
| Served on | `http://127.0.0.1:5099` (admin + staff1 — since SECTION 27 the sandbox admin password is generated per run and printed in the start-up banner) |

Guards asserted at start-up: aborts if the temp DB resolves to the live `predictions.db`; aborts
if the artifact path resolves to `models/versions` itself; aborts if the directory already exists
or lacks the `_sandbox_` prefix; aborts if the redirect of `forecast_ops.VERSIONS_DIR` did not take
effect. `tests/test_analytics_scope.py::_assert_sandbox` applies the same check before every
pytest lifecycle run, guarding against a fixture-ordering regression dropping real artifacts into
`models/versions/`.

**Known constraint, stated plainly.** `app/forecast_active.get_active_package` confines a
version's `archive_dir` to `<repo>/models/versions` via `os.path.commonpath`
(`forecast_active.py:82-89`). A package stored outside that tree is rejected by design and can
never be served, so a sandbox fully outside `models/versions` cannot exercise the active-forecast
path at all. The sandbox is therefore a uniquely-named `_sandbox_*` **subdirectory** of
`models/versions` — the pattern `tests/conftest.py:31` already uses. No real version folder was
read for writing, renamed or deleted, and the sandbox was removed afterwards.

Activated in the sandbox: Rice `forecast_rice_v20260730_182254` (linear_trend, MASE 0.747,
10 folds) and Mango `forecast_mango_v20260730_182256` (linear_trend, MASE 0.7998, 9 folds).
Eggplant was left **unactivated on purpose** so the empty state could be verified against a real
crop while two others were live.

## 25.8 Evidence — what was actually verified

Browser, against the isolated instance:

| # | Check | Result |
|---|---|---|
| 1-2 | Main filters drive exploratory Trend Direction / Seasonal Projection | PASS — crop and pest changes change the reported basis; Month/Year/Barangay disclosed as dropped |
| 3 | Rice loads the active Rice forecast | PASS — `forecast_rice_v20260730_182254` |
| 4 | Mango loads the active Mango forecast | PASS — `forecast_mango_v20260730_182256` via View Details |
| 5 | Eggplant loads the active Eggplant forecast | **NOT verified in the browser** — deliberately left unactivated to test #9. Covered by pytest (`test_each_crop_loads_its_own_active_forecast[Eggplant]`), which runs the full Eggplant lifecycle |
| 6 | All Crops shows comparison cards, not a combined forecast | PASS — 3 cards; `fcpkg-wrap` and `fcpkg-empty` both hidden; no crop-specific series in the response |
| 7 | Pest-specific shows crop-level approved and pest-specific exploratory separately | PASS — approved labelled "Approved crop-level forecast — all recorded Rice pests and diseases"; exploratory basis "Rice · Brown Planthopper" |
| 8 | Insufficient pest history never broadens silently | PASS — Eggplant + Aphids gated, then broadened only after the explicit click, with full disclosure |
| 9 | No active version shows a proper empty-state card | PASS — Eggplant: status card with both actions, no empty chart / table / readiness / annual cards |
| 10 | Active version shows the complete approved forecast | PASS — readiness (10 fields), method, version, dataset status, coverage, backtesting, 10 folds, MASE 0.747, MAE/RMSE/sMAPE, 82.5% / 95.0% coverage, horizon, validation, field validation, fan chart with 80/95 bands, 12-row monthly table, 12-entry scouting calendar, 11 limitations |
| 11 | Staff cannot access Manage Forecast Model | PASS — `/admin/forecast` 403, `/admin/forecast/forecast_rice/data` 403, string and href both absent from the DOM, empty-state card offers only "View Exploratory Projection" |
| 12 | Administrators can access it | PASS — `/admin/forecast` 200, link present |
| 13 | Historical charts, GIS map, ML Outlook, exports, filters still work | PASS — Leaflet choropleth and flood toggles, ML Outlook honours the pest filter (Eggplant / Aphids, 36 obs), CSV export fires, all six filters live |
| 14 | No browser console errors | PASS — zero messages across Rice / Mango / Eggplant / All Crops plus an export |
| — | Scroll behaviour | PASS — View Details to `#t-projection` at viewport top (0 / -1 px); View Exploratory Projection to `#t-exploratory` at -1 px; quick-select applies the crop, clears an incompatible pest ("Fruit Fly" to All), preserves Month / Year / Barangay |

Automated: `177 passed` (39 new in `tests/test_analytics_scope.py`, which run real backtests for
all three tracks in the sandbox). Zero VS Code diagnostics on every edited file.

**Not verified, stated explicitly: the live `/analytics` page with an active forecast.** The live
database has no forecast versions and none were created. Status is therefore: sandbox lifecycle
verified, isolated browser UI verified, **live activation pending manual administrator action**
(runbook in 25.9).

## 25.9 Live activation runbook (manual, administrator)

Run per crop — Rice, then Mango, then Eggplant.

1. **Back up first.** Copy `predictions.db` to
   `backups/pre_forecast_activation_<YYYY-MM-DD_HHMMSS>/predictions.db`. The activation itself is
   a single-transaction pointer flip and is reversible via Restore, but take the copy anyway.
2. `python wsgi.py`, sign in as an administrator, go to **Administration → Forecast Model
   Management** (`/admin/forecast`).
3. Select the track. Under **Forecast Dataset Status** / **Forecast Readiness**, click
   **Validate Forecast Dataset**. Read the readiness verdict — `Ready` or `Ready with Warnings`
   is required; `Insufficient` blocks the run and states why.
4. Click **Run Rolling Backtest**. Watch the live console. Expect around 10 folds for Rice.
5. Open **Candidate Comparison** and **Recommended Champion**. Check the primary metric
   (**MASE**, lower is better; **below 1.0 beats the seasonal-naive baseline**) and the supporting
   metrics (MAE, RMSE, sMAPE, 80% / 95% interval coverage). The sandbox produced MASE 0.747 for
   Rice and 0.7998 for Mango — treat those as the expected order of magnitude, not a target.
6. **Approve** the recommended candidate. Approval alone changes nothing: the version is still
   not active.
7. **Activate** it. Confirm the state becomes `Active` and that the track shows exactly one
   active version.
8. Open `/analytics`, select that crop, and confirm the **Statistical Activity Projection** shows
   the "Approved version" badge, the correct version label, MASE, both intervals, the monthly
   table and the scouting calendar — and that with **All Crops** the card for that crop flips from
   "No approved forecast" to Active.
9. Check **Administration → Audit Log** for the `Forecast Dataset Validation`, backtest, approval
   and activation rows against your username.
10. **If anything looks wrong:** use **Version History and Restore** to reactivate the previous
    version, or leave the track with no active version — `/analytics` then falls back to the
    empty-state card and the exploratory projection, which is a safe, honest state. Restore the
    database backup from step 1 only if the registry itself is damaged.

Note: after any dataset change, a previously approved version keeps serving and is flagged
**Needs Revalidation** / `Dataset status: Stale` rather than being withdrawn. That is deliberate
existing behaviour and is disclosed on the page.

## 25.10 Left deliberately unfixed

- `templates/analytics.html` still contains inline Chart.js blocks for `#dtChart` / `#dtDonut`,
  canvases that no longer exist on the page. They are guarded by an existence check and are inert;
  removing them is unrelated to this change.
- `#btn-apply` ("Apply Filters") remains functionally redundant — every filter `<select>` already
  re-renders on `change`. It is kept because users expect the button.
- `field_validation` is still a hardcoded `'Not yet available'` literal with no table, column or
  workflow behind it. The new explanation text now states the reason plainly ("Field validation
  requires future confirmed outbreak records") rather than implying a pending process exists.

---

# SECTION 26 — TRENDS & FORECAST: EXPLORATORY FORECAST HORIZON (2026-08-03)

## 26.1 The defect

SECTION 25 separated the two projections on `/analytics` into an **approved** section
(versioned, backtested, crop-level) and an **Exploratory Filtered Projection**. The separation
was structurally correct but the exploratory horizon was not: `src/analytics._forecast_window`
ran in calendar mode only —

```python
end_year = max(int(min_end_year), int(start.year) + int(horizon_years) - 1)
```

— with `min_end_year=2028` and `DEFAULT_HORIZON_YEARS=5`. Against the live data (history ends
Dec 2026) that yields **Jan 2027 → Dec 2031, 60 months, unconditionally**. The exploratory
section therefore opened on five years of yearly summary cards (2027, 2028, 2029, 2030, 2031)
with no user choice behind them. Next to an approved package whose own default horizon is 12
months, the *longer, more confident-looking* output was the unapproved one — the exact reading
error SECTION 25 set out to prevent.

There was no exploratory horizon control at all. `#fcpkg-horizon` existed, but it selects the
display slice of the **approved** package and is fed by `forecast_active._slice`; it never
reached `build_forecast_modules`.

## 26.2 What changed

**`src/analytics.py`**

- New constants `EXPLORATORY_HORIZONS = (12, 24, 36, 60)` and
  `DEFAULT_EXPLORATORY_HORIZON = 12`, plus `clean_exploratory_horizon(value)` — the single
  coercion point. Anything not in the allowed set (including `None`, `''`, `18`, `'sixty'`,
  `12.5`, a list) becomes 12. It never returns 60 by accident.
- `_forecast_window` gained a `horizon_months` keyword and now has **two modes**. With
  `horizon_months` it returns `pd.date_range(start=start, periods=horizon_months, freq='MS')` —
  exactly N months from the first forecast month. Without it, the previous calendar mode is
  byte-for-byte unchanged, so `build_all` and every other caller behave as before.
- `build_forecast_modules` gained `horizon_months=None`, cleans it through
  `clean_exploratory_horizon` on entry (so a bad value from any caller cannot propagate), passes
  it to `_forecast_window`, and reports `meta.horizon_months` / `meta.horizon_options`.

`linear_regression_forecast` and `sarima_forecast` were **not touched**. Both already derive
their forecast length from `len(fut)`, so shortening the window shortens `fcast_values`,
`fcast_labels`, `lower`, `upper`, `periods` and `_annual_rollup` together — the chart, the
monthly table and the yearly cards cannot drift apart.

**`app/routes.py`** — `api_crop_modules` now reads a **second, independent** horizon:

| Query argument | Governs | Read by |
| --- | --- | --- |
| `horizon` | which slice of the ACTIVE APPROVED package is displayed | `forecast_active.get_active_package` |
| `exp_horizon` | how far the EXPLORATORY projection runs | `analytics.build_forecast_modules` |

Neither is ever defaulted from the other. `exp_horizon` is cleaned by
`analytics.clean_exploratory_horizon` at the boundary and echoed back as `exploratory_horizon`
in both scope modes (`all_crops` and `single_crop`).

**`templates/analytics.html`**

- New `#exp-horizon-panel` **inside** `#exploratory-card`, above the tab strip so it visibly
  governs both tabs. It carries `#exp-horizon` (the four labelled options), `#exp-horizon-range`
  (the window actually returned) and `#exp-horizon-caution`.
- The `<select>` carries `autocomplete="off"`. Browsers restore form-control values on reload and
  on back-forward navigation; without this a 60-month choice could reappear on a fresh page open,
  which is precisely what must not happen.
- The exploratory subtitle now opens with the literal sentence *"Exploratory filtered projection —
  not an approved forecast version."* The approved subtitle keeps *"Administrator-approved
  crop-level projection…"* unchanged.
- The collapsible **Full note** no longer asserts a single shared window ("through
  `{{ meta.fcast_end }}` (`{{ meta.fcast_months }}` months)"), which described the 60-month
  calendar mode and became false for the exploratory side the moment the horizon was selectable.
  It now says the approved package runs over its own versioned horizon and the exploratory
  projection over the selected one.

**`static/js/analytics_dashboard.js`**

- `_expHorizon` (module-scope, initialised to `EXP_HORIZON_DEFAULT = 12`) is appended to every
  crop-modules request as `exp_horizon`. It is a **plain variable with no persistence**: nothing
  writes it to `localStorage` or `sessionStorage`, and `ui_common.js` persists collapse state
  only, never form-control values.
- `initExpHorizon()` runs in `DOMContentLoaded` **before** the first `render()`, so the first
  fetch of the session already carries 12. It re-asserts `_expHorizon = 12` and
  `sel.value = '12'` explicitly rather than trusting the markup, which is the defence against
  browser form restoration described above.
- The `change` handler validates against the four allowed values, writes the sanitised value back
  into the `<select>`, clears `_lastFcKey` so `maybeFetchCropModules`' dedupe cannot swallow the
  refetch, and re-fetches carrying `_fcConfirm` — a horizon change is not a filter change, so a
  previously granted broaden consent is preserved rather than re-prompted.
- `renderExpHorizonNote(meta)` labels the badge from the window the server actually returned, so
  the badge cannot disagree with the rendered points.
- `renderSARIMA` now calls `_annualCards(..., allYears=true)`. It previously passed `false`,
  showing only `meta.highlight_years` (2026–2028) — at a 60-month horizon that displayed 2 cards
  for a 5-year window, and it would no longer track a user-selected horizon. Key years are still
  badged; they are simply no longer the only cards. `renderLR` already passed `true`.

## 26.3 Horizon preservation across the two tabs

No code was needed. Trend Direction and Seasonal Projection are Bootstrap tab **panes inside one
card**, both rendered from a single `renderForecastModules` call on one response. Switching tabs
toggles visibility only — it does not refetch, re-render or reset anything — so the selected
horizon is inherently shared. `test_the_selected_horizon_produces_exactly_that_many_points`
asserts both modules report the same `periods` from the same response, which is the property that
makes this true.

## 26.4 Invariants preserved (verified, not assumed)

| Invariant | Evidence |
| --- | --- |
| Candidate methods unchanged | `app/forecasting.py` not modified |
| Active forecast version unchanged | `forecast_versions` not read for writing; `_activate` only runs in the sandbox fixture |
| Backtesting metrics unchanged | `forecast_ops` / `fold_metrics` not modified |
| Datasets unchanged | no dataset file written; `build_crop_records` untouched |
| Approval lifecycle unchanged | `approve` / `activate` / `deactivate` not modified |
| Approved package identical at every exploratory horizon | `test_the_exploratory_horizon_never_changes_the_approved_forecast` compares the **whole** package dict across all four horizons |
| The two horizons never leak into each other | `test_the_approved_horizon_is_not_copied_into_the_exploratory_projection` and its converse |
| Crop + pest filters still work | parametrised over 3 crops × 4 horizons, plus the consent gate at every horizon |

## 26.5 Verification performed

- `python -m pytest -q` → **177 passed** on the pre-existing suite after the template and engine
  changes (no existing assertion needed rewording; `test_section_titles_and_wording` still matches
  because the substring it pins is retained).
- `python -m pytest tests/test_exploratory_horizon.py -q` → **45 passed** (new file, 20 test
  functions before parametrisation).
- Direct engine check across `None, 12, 24, 36, 60, 999, 'abc'`: point counts
  `12/12/24/36/60/12/12`, windows `Jan 2027→Dec 2027`, `→Dec 2028`, `→Dec 2029`, `→Dec 2031`.
- API check through the Flask test client: `LRpts == SApts == fcast_months == exp_horizon` for
  every horizon, and the approved-package signature (`version_label`, `method`, `view_horizon`,
  `point`, `lower80`, `upper95`, `mase`, `primary_metric_value`, `backtest_folds`, `annual_view`)
  identical across all of them.
- `node --check static/js/analytics_dashboard.js` → clean.
- `/analytics` returns 200; all four horizon option labels, the separation sentence, the
  uncertainty sentence and both section labels are present in the rendered HTML.

**No browser session was driven and no live artifact was touched: `models/versions/` and the live
`predictions.db` are unmodified. The checks in 26.6 are for the administrator to run.**

## 26.6 Manual UI checks for the administrator

1. Open `/analytics` and select a crop. The **Exploratory Filtered Projection** section shows
   **Exploratory Forecast Horizon** set to **12 months — Operational**, the badge reads
   `12 months · Jan 2027 → Dec 2027`, and the caution line is hidden.
2. The monthly table has 12 rows, one yearly card (2027), and the chart's projection stops at
   Dec 2027.
3. Choose 24, then 36, then 60. Rows/points/cards follow (24/2, 36/3, 60/5) and the caution line
   appears for all three.
4. Switch to **Seasonal Projection** and back. The selector keeps its value and both tabs cover
   the same window.
5. Reload the page. The selector is back at **12 months**, not the last value chosen.
6. Confirm the **Statistical Activity Projection** above is unchanged throughout — same version
   label, same MASE, same horizon chip — and that its own **Horizon** control still works
   independently.
7. Change Crop and Pest at a non-default horizon: the projection follows the filters and keeps the
   horizon.

## 26.7 Left deliberately unfixed

- Everything listed in 25.10 remains as recorded there.
- `meta.highlight_years` is still the hardcoded `range(2026, 2029)` from the original
  "professor's years of interest" requirement. It now only controls the red **key year** badge,
  not which cards render, so a horizon reaching 2031 is fully displayed; the badge simply stops
  after 2028. Making the key years configurable is a separate change.
- `min_end_year=2028` is still passed from `api_crop_modules`. It is inert whenever
  `horizon_months` is set (always, for this endpoint) and is kept so the calendar mode stays
  available to `build_all` and to any future caller without a second code path.

---

# SECTION 27 — PRE-PUBLICATION SECURITY HARDENING: NO CREDENTIAL FALLBACKS (2026-08-03)

**Trigger.** The repository was being prepared for its first public Git commit. Two
hardcoded credential fallbacks would have become publicly readable on publication.

**Scope.** Configuration and initialisation only. No model was trained, no forecast
backtest was run, no version was activated or restored, and `predictions.db` was not
modified. Forecast runtime behaviour is unchanged.

## 27.1 `app/__init__.py` — session key

`app.secret_key = os.environ.get('PESTDSS_SECRET_KEY', <literal>)` is gone.

```
_env_secret = os.environ.get('PESTDSS_SECRET_KEY')
app.secret_key = _env_secret or secrets.token_hex(32)
app.config['PESTDSS_SECRET_KEY_SOURCE'] = 'environment' if _env_secret else 'ephemeral'
```

`import secrets` added. The key is never logged, printed or rendered — only the **source**
is recorded, which is what lets diagnostics report configuration without the value.

**Behavioural consequence:** with `PESTDSS_SECRET_KEY` unset, every restart invalidates
every session. That is correct and intended for local/thesis use; persistent deployments
must set the variable.

## 27.2 `app/__init__.py` — first-administrator password

- Module-level `DEFAULT_ADMIN_PASSWORD` **deleted**. It also read the environment at
  *import* time, which was the wrong moment.
- `DEFAULT_ADMIN_USERNAME = 'admin'` **kept** — a username is not a credential.
- New `_seed_admin_password()` reads `PESTDSS_ADMIN_PASSWORD` at seed time and raises
  `RuntimeError` with an actionable message (names the variable, points at `README.md`,
  contains no password) when it is absent.
- Called **only** inside the existing `if n_admins == 0:` branch, and resolved **before**
  `conn.commit()`, so a failure leaves no half-seeded database.

**A database that already has an active administrator boots with no environment set.**
Only a fresh/empty database requires the variable.

## 27.3 `app/admin.py` — restore can no longer cause a lockout

Removing the seed fallback created a new hazard: `_init_db()` is called *after*
`os.replace(tmp_path, DB_PATH)`, and the `except` clause caught only `OSError`. A seed
failure would have escaped as a 500 **with the database already swapped and no
administrator seeded**. Two layers now prevent that.

1. **Pre-check, before the swap** — `_active_admin_count(db_path)` (missing `users` table
   counts as zero) and `_restore_would_lock_out(db_path)`. Zero active admins *and* no
   `PESTDSS_ADMIN_PASSWORD` → the upload is deleted, the attempt is audited `Failed` with
   a safe reason, the user gets a clear message, and the live database is never touched.
2. **Rollback, after the swap** — `except (OSError, RuntimeError, sqlite3.Error)` now
   calls `_rollback_restore(safety)`, which copies the `pre_restore` snapshot back over
   `DB_PATH` (`shutil.copyfile`, so the snapshot survives as evidence) and re-runs
   `_init_db()` as a health check. Audited `Failed`; the user sees a plain message, not a
   raw 500. `import shutil` added.

The original "can never lock the administrator out" guarantee is preserved — it is now
enforced by refusing the restore rather than by a published password.

## 27.4 `app/system_health.py` — honest Deployment Readiness

The Configuration check read `bool(current_app.secret_key)`, which is *always* true once a
key is generated and would have reported **Passed** for an ephemeral key. It now reads
`current_app.config['PESTDSS_SECRET_KEY_SOURCE']` — config state, never contents:

| Source | Status | Text |
|---|---|---|
| `environment` | Passed | session key set from `PESTDSS_SECRET_KEY` |
| `ephemeral` | **Warning** | ephemeral session key — sessions end at restart; set `PESTDSS_SECRET_KEY` for persistent deployments |

Warning, not Failed: ephemeral is appropriate locally. Every other System Excellence
section is unchanged.

## 27.5 Test harness and sandbox

- `tests/conftest.py` force-assigns a per-session `PESTDSS_ADMIN_PASSWORD`
  (`'pytest-admin-' + uuid4 hex`) at module scope, beside the existing `PESTDSS_DB_PATH`
  assignment and **before** `app` is imported. `admin_client` logs in with that value
  instead of the former literal. Assigned rather than `setdefault`-ed so a developer's
  real password cannot leak into the test process. The live-DB guard, `_SANDBOX`
  redirection and `_seed_staff` are untouched.
- `scripts/sandbox_analytics_demo.py` does the same with a `'sandbox-'` prefix, since it
  also creates an empty temporary database.

## 27.6 New `tests/test_security_config.py` (16 tests)

Seeding (fresh + no password → `RuntimeError`; fresh + password → admin created; existing
admin + no password → succeeds; failed seed leaves no rows), secret key (environment vs
ephemeral, two calls differ, no literal fallback left in the source), and restore safety
(`_active_admin_count` incl. pre-auth backups, `_restore_would_lock_out` in all three
states, rollback restores the snapshot, and the HTTP rejection path leaves the database
byte-identical). All tests build their own temp SQLite files and monkeypatch the DB_PATH
constants; the HTTP route is driven **only** on the rejection path, which returns before
any swap.

## 27.7 Repository documentation

New `README.md` (setup, environment variables, first run, repository notes) and
`.env.example` (**names and placeholders only**; states plainly that the project does not
use `python-dotenv` and does not load `.env` automatically). Stale "falls back to a
built-in default" statements corrected in `docs/thesis_training/01`, `04`, `05`,
`CURRENT_PROJECT_MANIFEST.md` and this document (SECTION 8.2, SECTION 11).

**Forecast-package clarification recorded in the README:** `models/versions/forecast_<track>_v*`
packages are committed as thesis/reproducibility artifacts only, for **every** forecast
track. A clean clone considers **none of them active** — `forecast_versions` lives in the
excluded `predictions.db` and `app/forecast_active.py` requires an active approved row
there. No automatic reactivation mechanism exists or was added.

**Ignore-policy addendum (same day).** The negation was originally written
`!models/versions/forecast_rice_v*/`, back when Rice was the only track. After a Mango
forecast was validated, backtested, approved and activated through the admin UI, that
pattern would have silently dropped the new package, contradicting the stated policy. It
is now `!models/versions/forecast_*_v*/`, with explicit `_pytest_*` / `_sandbox_*` guards
placed **after** the negation so scratch runs can never become publishable. Classifier
archives (`rice_*`, `crops_*`) stay excluded — they duplicate the deployed `models/`.

**Live-state clarification (2026-08-10, documentation only — no code, model, dataset or
database change).** SECTION 25 / implementation report §31.5 record that
`forecast_versions` held 0 rows at the time of that work; that statement stands as a record
of its own moment and was not amended. The live table now holds **4 rows** — **Rice**
(`forecast_rice_v20260730_231850`) and **Mango** (`forecast_mango_v20260803_230818`) each
active and approved, **Eggplant** none. A **clean clone still starts with no active forecast
registry**, because `predictions.db` is intentionally excluded. Dated clarifications appended
to implementation report §31.5; current live figures refreshed in
`CURRENT_PROJECT_MANIFEST.md` §1.3, §1.4, §2.9, §2.13 (which also now records the seventh
test module, `tests/test_security_config.py`, and the real collected total of **237 tests**).

Implementation report § 33.

---

# SECTION 28 — AUTONOMY HARDENING PHASE 1: DATASET / CACHE / RICE SAFETY (2026-08-11)

**Trigger.** A read-only end-to-end autonomy audit traced the administrator
workflow (dataset management → classifier lifecycle → forecast lifecycle) against
live source and concluded **Mostly Autonomous**, with three Category-C gaps that
required developer/terminal/file work or an application restart. Phase 1 closes
the three highest-risk of them. Git/GitHub remains entirely outside the
operational workflow — no route, task, template or engine invokes it.

## 28.1 Defect A — analytics caches cleared on only one module object

`src/` has no `__init__.py` and is also on `sys.path`, so `src/analytics.py` is
imported under **two module names** producing **two independent module objects**,
each with its own `_crop_records_cache` / `_crop_provenance_cache` /
`_weather_hum_cache`:

| Consumer | Import form | Module object |
|---|---|---|
| `app/routes.py:30` (public pages) | `import analytics` | `analytics` |
| `app/forecast_ops.py:600,862` | `from src import analytics` | `src.analytics` |
| `app/forecast_sections.py:60,157` | `from src import analytics` | `src.analytics` |
| `src/forecasting.build_series():184` | `from src import analytics` | `src.analytics` |

`datasets._invalidate_caches()` and `mlops._clear_prediction_caches()` both did a
bare `import analytics` and cleared only the top-level copy. **Consequence:** after
an in-app dataset import or record edit, Forecast Model Management kept serving
the pre-mutation series, month counts and provenance until Flask was restarted.

**Fix.** New `app/cache_invalidation.py` — the single place both callers now
delegate to. It walks `sys.modules` for every known alias and nulls the cache
globals on each. Deliberately `sys.modules`-only (never imports a module that is
not already loaded — an unloaded module cannot hold a stale cache) and total
(never raises — invalidation runs after a completed, verified write and must not
turn it into an error response). Public API: `invalidate_dataset_caches()` and
`invalidate_model_caches()`. **No import-path refactor was performed**; if the
paths are ever unified the alias tuples can simply be shortened.

## 28.2 Defect B — dataset preparation mutated deployed model artifacts

`dataset_validation.prepare('rice')` called
`feature_engineering.run_feature_engineering()`, which regenerates
`models/pest_label_map.pkl`, `models/pest_categories.pkl` and
`models/severity_thresholds.pkl`. `src/predict.py:357` maps the **deployed**
classifier's predicted class id through `pest_categories.pkl`. A Rice import
whose pest vocabulary differed from the deployed model's therefore made
`/predict` report the **wrong pest name** (or raise `IndexError`) until the next
retrain. A data operation was mutating production model state.

**Fix — lifecycle boundary restored.**

* `src/feature_engineering.py` split into pure derivation vs persistence:
  * `derive_severity(df) -> (df, audit)` — pure
  * `derive_pest_labels(df) -> (df, pest_map, pest_categories)` — pure
  * `derive_features(df) -> df` — pure; the full transform set, **no writes**
  * `save_label_artifacts()` / `save_severity_audit()` — explicit persistence
  * `add_severity()` / `encode_pest_label()` / `run_feature_engineering()` keep
    their previous signatures and behaviour (derive + persist), so the modelling
    pipeline and `run_pipeline.py` are unchanged.
* `dataset_validation.prepare('rice')` now calls `derive_features()`.
  `SELF_PERSISTS` is **empty**; the backup/restore machinery in `app.datasets` is
  retained so a future dataset with genuine side effects can opt back in.
* `src/train_model.run_training()` now writes the label artifacts, from the very
  frame the models are fitted on, using the same deterministic rule — so a model
  and its label mapping are always produced **together**.
* `pest_label` is derived deterministically (distinct `Pest` values of the frame,
  sorted alphabetically, numbered from 0). Verified against the live file: this
  rule reproduces the deployed mapping exactly, so the change is a no-op on
  unchanged data.
* `dataset_validation.prepare_row()` no longer reads the deployed
  `pest_label_map.pkl`; it takes the encoding of the **dataset being edited**
  (`datasets._dataset_pest_map`). New `dataset_validation.rederive_frame()` settles
  the whole `pest_label` column after add/edit/delete, because a record change can
  alter the file's pest vocabulary and shift every other row's index.

## 28.3 Defect C — a rejected import condemned the active dataset

`dataset_status()` returned `'Validation Failed'` from the state file, and nothing
cleared it. A rejected upload — which by design never touches the file in use —
left the card permanently red.

**Fix.** The two facts are now separated:

* `_write_import_failure()` records the rejected attempt under its own keys
  (`last_import_status`, `last_import_at`, `last_import_error`) and leaves
  `last_status` describing the live file. All three failure paths (schema gate,
  zero valid rows, prepare/verify failure) route through it.
* `_active_file_problem()` — cheap structural check (header + first data row, not
  a full parse) of the file **currently in use**: missing / unreadable /
  off-contract / no records.
* `dataset_status()` returns `'Validation Failed'` only when that check fails —
  i.e. only when the **live dataset really is unusable**. A legacy
  `last_status == 'Validation Failed'` is treated as stale.
* `_write_state()` clears the failure keys, since it is only reached on a
  successful mutation.
* `get_meta()` exposes `import_failed`, `import_error`, `import_attempted_at`,
  `active_file_problem`; `templates/admin_datasets.html` renders a distinct
  "Last import attempt failed … the dataset currently in use was not modified and
  remains valid" banner, separate from the status badge.
* **History preserved**: the summary, the downloadable rejected-rows report, the
  pipeline-stage strip and the audit-log entry are all unchanged.

## 28.4 Terminal instructions removed from user-facing text

| Surface | Before | After |
|---|---|---|
| `app/routes.py` `/predict` error | "Please run run_pipeline.py first." | "Go to Admin → ML Management and train the Rice model." |
| `templates/analytics.html` empty state | "Run `run_pipeline.py` first." | "An administrator can import it from Admin → Dataset Management." |
| `src/predict.py` `_load_models` | "Run run_pipeline.py first." | "Go to Admin -> ML Management and train the Rice model." |
| `src/predict_crops.py` `_load` | "Run train_crop_rf.py." | "…train the Mango & Eggplant models." |
| `src/train_model.py` `load_features` | "…or execute run_pipeline.py…" | "Import it from Admin -> Dataset Management, or … Run Feature Engineering." |
| `src/evaluate_model.py` `_load_artifacts` | "Run train_model.py (or run_pipeline.py) first." | "Go to Admin -> ML Management and train the Rice model first." |

`templates/about.html` keeps its CRISP-DM architecture table (module name + role).
That is provenance documentation, not an instruction, and the regression test is
phrase-based (`run/execute/launch … .py`, `python <file>.py`, "command line") so it
passes correctly. Developer scripts are unchanged and were not removed.

## 28.5 Status language (unchanged semantics, now restart-free)

`Ready to Retrain` → `mlops.model_status()` = **Needs Retraining**;
`forecast_ops.forecast_status()` = **Needs Revalidation**. Both are visible in the
same process that performed the mutation. Nothing auto-trains or auto-backtests —
`test_dataset_change_does_not_auto_train_or_auto_backtest` asserts both job slots
stay idle after an import.

## 28.6 Files changed

| File | Change |
|---|---|
| `app/cache_invalidation.py` | **NEW** — alias-aware cache invalidation |
| `app/datasets.py` | delegate invalidation; `_active_file_problem`; `_write_import_failure`; `_dataset_pest_map`; `rederive_frame` calls; `get_meta` keys; `csv` import |
| `app/dataset_validation.py` | `SELF_PERSISTS = set()`; pure `prepare('rice')`; `rederive_frame()`; `prepare_row(pest_map=…)` |
| `app/mlops.py` | delegate invalidation |
| `app/routes.py` | predict error copy |
| `src/feature_engineering.py` | pure/persist split; `derive_features()` |
| `src/train_model.py` | owns label artifacts; error copy |
| `src/evaluate_model.py`, `src/predict.py`, `src/predict_crops.py` | error copy |
| `templates/admin_datasets.html` | failed-attempt banner; status wording |
| `templates/analytics.html` | empty-state copy |
| `tests/test_autonomy_phase1.py` | **NEW** — 24 regression tests |

## 28.7 Verification

`pytest tests/ -q` → **261 passed** (24 new + 237 pre-existing). All admin/public
routes render 200. Zero editor diagnostics. A 50-file SHA-256 snapshot taken before
the work and re-checked after the full suite shows **every** `models/*.pkl`,
`models/*.json`, `data/processed/*.csv`, `data/raw/*.csv` and `predictions.db`
**byte-identical**. No model was trained, no forecast run, nothing activated,
nothing committed or pushed.

## 28.8 Category-C gaps remaining after Phase 1

1. No in-app rollback of a trained classifier version (`mlops._archive_version`
   is still the only writer of `model_versions.active`).
2. `data/raw/weather_data.csv`, `data/raw/pest_data.csv` and
   `data/processed/merged_data.csv` are still not managed datasets.
3. The active `crops` model version still has `dataset_fingerprint = NULL`
   (self-heals on the next in-app `train_crops`).
4. No per-crop classifier training (`train_crop_rf.run()` trains both).
5. Eggplant still has no forecast version (backtest-ready; three clicks).

---

# SECTION 29 — AUTONOMY HARDENING PHASE 2: IN-APP CLASSIFIER VERSION RESTORE (2026-08-13)

**Trigger.** Phase 1 closed three of five Category-C gaps and recorded the
largest survivor first (SECTION 28.8 item 1): *"No in-app rollback of a trained
classifier version — `mlops._archive_version` is still the only writer of
`model_versions.active`."* Training already archived every artifact into
`models/versions/<track>_v<stamp>/`, but recovering one meant a terminal, a
hand-copy of `.pkl` files and a Flask restart — and left `model_versions.active`
pointing at a version that was no longer deployed. Phase 2 closes that gap.

**Note on this section's provenance.** Phase 2 implementation was interrupted by
an unplanned host power-off. The surviving working tree was audited before any
further edit (see 29.8); nothing was discarded, reset or restarted.

## 29.1 New module — `app/model_restore.py`

The only writer of `model_versions.active` other than `_archive_version`. It
deliberately mirrors the three-phase shape of `app.forecast_ops.activate`
(pre-flight → one transaction → cosmetic post-commit), the proven activation
pattern in this codebase.

| Phase | Does | On failure |
|---|---|---|
| **A** pre-flight | `get_version` → track known? not already active? no training job running? `verify_archive` (every `TRACK_FILES` member present and non-empty; every `.json` member parses) | Returns before **anything** is written. Deployed classifier untouched. |
| **B** deploy | `_snapshot_deployed` copies the live artifacts aside → per-file `_deploy_file` (copy to `.restore-tmp`, then `os.replace`) → SHA-256 archive-vs-deployed compare → Rice label-map settlement → `joblib.load` every deployed `.pkl` | `_rollback_deployed` restores every snapshotted file **and deletes files the restore introduced**, caches cleared, audit `Failed`. |
| **C** pointer | one `BEGIN IMMEDIATE` transaction: `active = 0` for the track → `active = 1` for the id → **`SELECT COUNT(*) … active = 1` must equal 1** → `COMMIT` | `ROLLBACK`, then the Phase-B file rollback as well, so the pointer and the files on disk can never disagree. |
| **D** post-commit | `mlops._clear_prediction_caches()` (Phase 1 dual-alias invalidation), disclosure assembly, audit `Succeeded` | Cosmetic only — never fails a committed restore. |

Per the design decision, **no partial unique index was added** in Phase 2; the
single-active invariant is enforced inside the transaction and verified before
commit.

**Path containment.** `archive_dir` is stored repo-relative and re-resolved on
every read; `version_dir()` refuses any path that does not sit under
`VERSIONS_DIR` (`os.path.commonpath`, with the Windows cross-drive `ValueError`
treated as a containment failure). A tampered database row cannot make the
application deploy files from elsewhere on disk. Regression-tested.

**Sandbox reachability.** Every path is read off `mlops` at call time
(`_models_dir()` / `_versions_dir()` / `_base_dir()`), never imported by value —
`from app.mlops import MODELS_DIR` would freeze the live directory into the
module and make the tests' monkeypatched sandbox unreachable.

## 29.2 Legacy Rice label-map compatibility

New `mlops.COMPANION_FILES = {'rice': ['pest_label_map.pkl',
'severity_thresholds.pkl'], 'crops': []}`. `_archive_version` now copies these
into new archives (archiving only — what a training run *deploys*, and both
`TASK_OUTPUTS` and `TASK_VERIFY`, are unchanged). They are **not** part of the
required set, so their absence never blocks a restore.

All thirteen existing Rice archives predate this and contain no
`pest_label_map.pkl`. The confirmed rule, implemented in `_settle_rice_label_map`:

| Archive | Behaviour |
|---|---|
| Contains the map (post-Phase-2) | Restored, then **verified** against the restored `pest_categories.pkl`. Disagreement = corrupt package → hard failure → full rollback. |
| No map, categories match the contract | Rebuilt from **that version's own restored categories** and disclosed (`REBUILT_MAP_NOTICE`). |
| No map, categories off-contract | Restored anyway; disclosed as `Legacy version — label-map metadata unavailable/unverified.` Deployed map left untouched. |

The contract is the one that produced the artifact
(`src.feature_engineering.derive_pest_labels`): `pest_categories =
sorted(unique)`, `pest_map = {pest: idx for idx, pest in enumerate(categories)}`.
The map is therefore a **pure function of the categories**, which is why exact
reconstruction is possible without reading anything else.
`reconstruct_label_map()` returns `None` — "disclose, do not guess" — for empty,
non-string, duplicated or non-sorted categories.

**The dataset is never consulted.** Rebuilding the map from today's data would
renumber an old classifier's classes against a vocabulary it was not trained on.
A regression test monkeypatches `pandas.read_csv` to raise during a legacy
restore.

## 29.3 Dataset-fingerprint disclosure

`version_dataset_state(version)` → `current` | `changed` | `unverified`,
surfaced by `annotate_versions()` from **inside** `mlops.list_versions()` so the
Jinja table and the JSON the ML console repaints from cannot drift apart. Keys
added are purely additive (`dataset_state`, `dataset_state_label`,
`status_label`, `restorable`, `restore_blocked_reason`) — `model_analysis`,
`research_analysis` and `system_health` all read `list_versions()` and are
unaffected. Regression-tested.

| Recorded fingerprint | Label |
|---|---|
| equals current dataset | `Active / Current Dataset` |
| differs | `Active / Dataset Changed — Retraining Recommended` |
| NULL / unparseable / key-set mismatch | `Active / Dataset Match Unverified` |

Deliberately **separate** from `mlops.dataset_matches_model`, which maps an
unknown state onto "Current" so Dataset Management never cries wolf. Version
history answers a different question and discloses the unknown as unknown. The
recorded fingerprint is history: a restore never rewrites or fabricates it
(regression-tested).

`last_trained()` reads the deployed `pest_model.pkl` mtime and `_deploy_file`
uses `copy2`, so after a restore the page correctly reports **when the restored
model was originally trained**. The same mtime preservation invalidates
`model_metadata._ALGO_CACHE`, which is keyed on `(filename, mtime)`.

## 29.4 Route, RBAC, CSRF

`POST /admin/ml/version/<int:vid>/restore` → `admin.ml_restore_version`.
Administrator-only via the existing blueprint `before_request` (login first,
role second); CSRF-protected by the app-wide `CSRFProtect`; a plain
POST/redirect/GET page action, **not** added to `_JSON_POLL_PREFIXES` — the
outcome belongs in a flash message where an administrator will read it. Audit
actions are Title Case, matching every other `audit_log` row and the
`/admin/audit` DISTINCT-action filter: `Classifier Restore Started` /
`Succeeded` / `Failed`; machine-readable specifics live in `details`.

`forecast_versions` is never read or written. Regression-tested on both the
success and failure paths.

## 29.5 UI

`templates/admin_ml.html` — Model Version History gains an **Action** column
(version, track, created, active state, dataset-match badge, existing metrics,
action). Active row → "Deployed", no button. Restorable row → **Restore
Version**. Incomplete archive → disabled "Unavailable" with the reason in a
tooltip. One shared CSRF-bearing modal, filled from the clicked button's
`data-*` attributes (the user-management pattern), carrying the exact confirmed
wording plus a conditional dataset-state alert. Buttons are disabled while a
training job runs.

`static/js/admin_ml.js` — `restoreCell()` mirrors the Jinja Action cell because
`renderVersions()` takes over the whole table after a training run; `DS_BADGE`
mirrors `_DS_BADGE` in `app/admin.py` (engine decides the *state*, page decides
the *look*). `static/js/main.js` — 12 new i18n keys in both `en` and `tl`.

## 29.6 Tests — `tests/test_autonomy_phase2.py` (40 new)

Every artifact operation runs in a throw-away `models/` tree created under the
repo root (same-drive: `os.path.relpath` cannot span Windows drives) reached by
monkeypatching `mlops.BASE_DIR` / `MODELS_DIR` / `VERSIONS_DIR`. Rows go to
conftest's throw-away database, with `model_versions` emptied and fully restored
around each test. A module-scoped fixture hashes the **real** `models/` tree and
`predictions.db` and asserts byte-identity afterwards. The RBAC/CSRF tests stub
`model_restore.restore` so a guard regression still could not reach a real
restore. **No restore was ever performed against the live classifier.**

Coverage: older Rice restore · older crops restore · exactly one active row ·
deployed files byte-equal to the archive (including companions) · caches cleared
· incomplete archive refused before any mutation (missing *and* zero-byte) ·
not offered in the UI either · copy/verification failure rolls files back ·
DB failure rolls files back · active pointer survives failure · rollback deletes
introduced files · fingerprint mismatch disclosed and never rewritten · NULL
fingerprint unverified · match reads current · legacy Rice without a map stays
restorable and is rebuilt · rebuild reads no dataset · off-contract categories
disclosed not guessed · contract unit tests · new archives include the map ·
restored new-style map and categories agree · inconsistent package rejected and
rolled back · non-admin 403 · anonymous redirected · CSRF enforced · GET 405 ·
`forecast_versions` untouched · audit Started/Succeeded/Failed in Title Case ·
refused while training runs · already-active refused · unknown id refused ·
path-containment escape refused · `list_versions()` annotations additive ·
`/admin/ml` renders the column.

## 29.7 Verification

`pytest tests/ -q` → **301 passed** (40 new + 261 Phase 1 and earlier). A
128-file SHA-256 snapshot of `predictions.db`, `models/` and `data/` taken before
the work and re-checked after the full suite: **byte-identical**. No model
trained, no forecast run, nothing activated, nothing committed or pushed.

## 29.8 Interrupted-work recovery audit (power-off)

| Item | State found | Action |
|---|---|---|
| `app/model_restore.py` (untracked, 593 lines) | Complete engine; compiled clean | Kept; extended for 29.2 |
| `app/mlops.py` | `COMPANION_FILES` + archive copy + `annotate_versions` hook — complete | Kept |
| `app/admin.py` | Route + `_DS_BADGE` + `ds_badge` context — complete | Kept |
| `templates/admin_ml.html` | Column, badge, action cell, modal — complete | Kept; `card-footer` moved out of `card-body` |
| `static/js/admin_ml.js` | Repaint parity + modal binding — complete | Kept |
| `static/js/main.js` | 12 i18n keys × 2 locales — complete | Kept |
| Legacy Rice label-map reconstruction | **Missing** — the module only warned about a mismatch and left a stale map deployed | Implemented (29.2) |
| Phase 2 tests | **None** — testing had not begun | 40 written |

All five modified files and the new module compiled/parsed clean on first check
(`python -m py_compile`, `node --check`): nothing was left syntactically broken by
the power-off.

## 29.9 Category-C gaps remaining after Phase 2

1. `data/raw/weather_data.csv`, `data/raw/pest_data.csv` and
   `data/processed/merged_data.csv` are still not managed datasets.
2. The active `crops` model version still has `dataset_fingerprint = NULL`
   (self-heals on the next in-app `train_crops`); the six legacy Rice versions
   likewise read *Dataset Match Unverified*, which is the honest state.
3. No per-crop classifier training (`train_crop_rf.run()` trains both).
4. Eggplant still has no forecast version (backtest-ready; three clicks).
5. Restore has no in-app *undo of the undo* beyond restoring the other version
   again — which is sufficient, since every version stays archived.
6. Archived versions cannot be deleted or pruned from the UI.

## 30. Post-Phase-2 Current State Update — 2026-08-15

Section 29 is the implementation record for Phase 2 and remains historical.
The live read-only database has since changed in one material respect: Eggplant
now has an approved, active forecast version (`forecast_eggplant_v20260813_162828`).
Rice, Mango, and Eggplant therefore each have one active approved forecast.
Rice is marked **Needs Revalidation** because its active forecast fingerprint no
longer matches the current managed Rice dataset; Mango and Eggplant match their
current managed datasets.

The current classifier registry contains 14 rows: 12 Rice versions and 2 shared
`crops` versions. Exactly one row is active for each classifier track. The active
Rice version matches the current managed Rice dataset; both `crops` rows have a
NULL fingerprint and are correctly displayed as **Unverified**. These facts are
a current-state clarification, not a rewrite of the Phase 2 implementation
evidence above. See `CURRENT_PROJECT_MANIFEST.md` for the complete current
snapshot.

---

## 31. Crop Intelligence — Dataset-Absence Honesty (2026-09-06)

**Problem.** With a managed dataset removed, `/crop-intelligence` returned 200
and every computed value degraded correctly — but the page's *hardcoded prose*
did not. Computed halves go blank (`analytics.build_crop_records` skips a path
that does not exist); the sentences around them kept asserting what the blanks
used to hold. The page's own Data Transparency section stated, in the present
tense, that the Project Observation Dataset "Drives Most Active
Pests/Diseases…" about files that were no longer on disk.

This is presentation only. No forecast maths, no retraining, no pipeline run,
no schema or route contract change, and no dataset was read, written or moved.

## 31.1 New helper — `app.routes._observation_availability()`

Returns `{crop: {available, state, label, sub, phrase, note}}` for Rice, Mango
and Eggplant.

* **Presence** comes from `mlops.dataset_state(key) == DATASET_STATE_MISSING` —
  the same probe ML Management and the Predict page use, so this page cannot
  disagree with them about whether a file exists.
* **Removed vs unavailable** comes from `datasets.dataset_status(key)`. A
  deliberate removal is recoverable from a snapshot and a vanished file is not,
  so the two are never described with the same words. This reuses the
  `'Removed'` state added in the dataset-removal work, rather than inventing a
  second vocabulary.
* A probe that raises is reported as **available**, so a status failure degrades
  to the page's normal wording instead of inventing a removal.

The route also passes `obs_any`, `obs_absent` and `obs_removed`, derived in
Python rather than in Jinja so the Data Transparency section can name exactly
which crops are missing and offer the restore hint only when a snapshot exists.

## 31.2 What now reacts to absence

| Region | Before | After |
|---|---|---|
| Answer-strip tiles (4 × 3 crops) | `—` / "Observation dataset" | "Dataset removed" / "Observation dataset removed" |
| Header stat *Documented Pest/Disease Classes* | `—` / "Across all 3 crops" | count over surviving crops / "Across 2 of 3 crops · Rice absent"; all gone → "Dataset removed" |
| §02 Rice description | "The richest documented crop — full … catalog" | official-records-only wording |
| §03 Mango description | "…with Anthracnose as the key wet-season disease" | Anthracnose clause dropped (observation-only class) |
| §04 Eggplant description | "the observation dataset adds the documented disease catalog" | catalog clause dropped |
| §02 Key finding | "Rice Bug is not in the ML training set" | comparison withdrawn while the dataset is absent |
| §05 gov bullet | "…but is not in the ML training dataset" | same |
| §05 observation panel | present-tense "Drives / Surfaces / Weather is real" | absence alert + past-tense restatement |
| Share bars | "No documented pest records." | "Dataset removed — no pest records can be shown." |
| Heatmap empty row / legend max | "No documented occurrences." / `N obs` | absence wording / `—` |
| Provenance badge | "Project Observation Dataset" | "… · dataset removed" |
| Source badges (page + 3 sections) | "Observation Dataset" | "Observation Dataset · absent", greyed via `.ci-src-obs.is-off` |

`"No documented pest records."` was cited as the pattern to follow. It was kept
as the voice model but its wording was also corrected: it asserts that nothing
was ever recorded, which is false when the file is merely gone.

## 31.3 Weather

`/crop-intelligence` does **not** read the weather dataset. §01 Shared Climate
Intelligence is built entirely from `routes.PAGASA_MONTHLY`, a hardcoded literal
of PAGASA CLIMAP normals, via `_build_pagasa_chart_data()`. `OUTBREAK_RECORDS`
is likewise a literal. Verified by rendering with `Weather Data.csv` absent: the
climate section is byte-identical. **No change was made, and none is owed.** The
§05 line "Weather is real NASA POWER (2014–2024)" describes the weather
*columns inside the crop training CSVs*, so it is conditioned on those crop
datasets, not on the weather dataset.

## 31.4 Conventions honoured

Jinja stays out of every editor-validated region: the `<style>` block gained
only plain CSS (`.ci-ans-v.is-absent`, `.ci-src-obs.is-off`), availability
reaches the client through a `ci-availability-data` JSON island, and the
executable `<script>` is untouched. Absence is styled by class, never by an
interpolated inline `style`.

## 31.5 Verification

Sandboxed harness only: every managed dataset path, plus `datasets.STATE_DIR`
and `BACKUP_ROOT`, was redirected into a temp copy, and removals were recorded
through `dataset_restore._mark_removed` so the app saw a real administrator
removal (`Removed`) rather than a file that merely vanished
(`Validation Failed`). The database was redirected to a throw-away file. Pages
were driven in a real Chromium via Playwright so `crop_intelligence.js` actually
ran; only GETs were issued and every mutating URL was aborted at the network
layer.

* Three states rendered — all four present, Rice only removed, all four removed.
* **Baseline is unchanged**: the all-present page text is identical before and
  after this work.
* Rice-only removal leaves the Mango and Eggplant sections untouched.
* Honesty sweep over the all-removed render: the only surviving present-tense
  claims are about the PAGASA normals, the government records, and a column
  heading sitting directly above the absence alert — all three true.
* `node --check static/js/crop_intelligence.js`, `py_compile app/routes.py`,
  Jinja parse of the template: clean.
* Full suite **311 passed**. Live CSVs hashed before and after: byte-identical.

## 31.6 Same class of problem elsewhere (reported, NOT fixed)

Surveyed `/dashboard`, `/analytics`, `/predict` and all eight admin analysis
modules by rendering each in both states and diffing the visible text.

* `/analytics` — filter note hardcodes "Crops span different years (Rice
  2019–2023; Mango/Eggplant 2014–2024)"; the exploratory-projection explainer
  still describes "past records" beside an empty chart; the tech-notes badge
  "Weather · Real NASA POWER, PAGASA-Validated". All minor; its major panels
  already degrade honestly.
* `/dashboard` — the one flagged sentence describes the *models*, which still
  exist. Not a defect.
* `/predict` and every admin module — already covered by the Dataset Removed
  work; `/admin/datasets` correctly shows **Removed** plus the snapshot offer.

Left untouched pending a scope decision.

---

## 32. Trends & Forecast — the three claims §31.6 reported (2026-09-06)

Closes the three `/analytics` items §31.6 left "pending a scope decision".
Presentation only: no forecast maths, no retraining, no pipeline run, no schema
or route contract change, no dataset read, written or moved, no existing test
edited, no JavaScript touched.

## 32.1 The date-range note — computed, not corrected

The filter note read "Crops span different years (Rice 2019–2023;
Mango/Eggplant 2014–2024)". The Rice half had been wrong for weeks: the
prepared Rice table is **2014–2026** (2,153 rows). The Mango/Eggplant half was
right.

It was not re-typed with the right numbers. A literal describing a file that a
pipeline rewrites goes stale silently — that is how this one broke — so the
sentence is now built by the new `app.routes._crop_year_coverage()`:

* Ranges come from `analytics.crop_provenance()`, which already returns a
  per-crop `year_range` and is the **same cached summary Crop Intelligence
  renders**, so the two pages cannot disagree about coverage.
* **Cost is not a per-request read.** `crop_provenance()` is cached per process
  behind `_crop_provenance_cache`, and the route already parses the same three
  tables for `build_crop_records()`. One cached parse per process, invalidated
  through `app.cache_invalidation` like every other analytics cache — so no
  alternative to render-time computation was needed.
* Crops sharing a range are **grouped** ("Mango and Eggplant span 2014–2024"),
  and the "Crops span different years" framing is used **only when the ranges
  actually differ** — the old sentence asserted difference unconditionally.
* A crop with no readable table is **named as absent**, grouped by state, rather
  than silently dropped: dropping it would leave a sentence that reads complete.
* A failure in `crop_provenance()` is caught and degrades to "Recorded year
  coverage is unavailable." A coverage note must never take the page down.

`span` / `span_years` (the union of readable crops, inclusive) are returned by
the same helper and feed §32.2.

## 32.2 The exploratory-projection explainer

Two explainers in the Exploratory Filtered Projection card sit **outside** the
client-side `#lr-available` / `#sa-available` gate, so they stayed on screen
beside an empty chart once the datasets went:

* the horizon panel's "The trend projection averages the whole **13-year
  record**; the seasonal projection follows the most recent years, **which have
  run above that average**";
* the SARIMA sub-heading's "**It repeats the recorded yearly rhythm forward**".

Both are claims about records on disk. They are now gated on
`_observation_availability()` — the helper built for Crop Intelligence in §31,
reused unchanged. `13-year` is additionally no longer a literal: it is
`coverage.span_years`, computed by §32.1.

The crop filter is client-side, so absence is stated **once**, per crop, in a
new `#exp-dataset-absent` alert at the top of the card, rather than guessed at
in each explainer. With some crops readable the explainers stand and the alert
names what cannot be projected; with none readable the explainers are replaced
by a statement that neither method can be run.

**Deliberately NOT gated:** the two `graph-help` paragraphs *inside*
`#lr-available` / `#sa-available` (`"the yearly rhythm seen in past records"`,
`"the green line is the recorded history"`). The JS already hides those and
shows the API's own reason, **per selection**. A server-side gate there would be
wrong: with only Rice removed and Mango selected, those paragraphs are true, and
hiding them would suppress correct text.

## 32.3 The "Weather · Real NASA POWER" badge — what it actually describes

**Finding: the crop tables' weather columns, not the managed Weather Dataset** —
the same answer as Crop Intelligence §05. Evidence:

* `data/raw/weather_data.csv` (NASA POWER, produced by
  `src/build_weather_dataset.py`) is a **pipeline input**. It is merged into the
  crop tables by `src/data_preprocessing.py` and `src/build_crop_datasets.py`,
  which is how `temp/tempmax/tempmin/humidity/rainfall` come to sit in
  `features.csv`, `mango_training.csv` and `eggplant_training.csv`. It is **not**
  a managed dataset and cannot be removed from Dataset Management.
* The managed `weather` key points at `src.paths.WEATHER_FILE_CSV` =
  `data/raw/Weather Data.csv` — the auxiliary °F file. `src/analytics.py` reads
  it in exactly one place, `_weather_file_humidity()`, as **priority 2 of 3** in
  `resolve_monthly_humidity()`, behind the processed dataset. It is not NASA
  POWER and is not PAGASA-validated.
* Everything `/analytics` charts as weather comes from
  `build_crop_records()`, i.e. the crop tables.

So the badge is gated on the **crop** datasets. Removing the managed Weather
Dataset does not falsify it, and it is not gated on that. The badge greys out
(`.method-badge.is-off`) and labels itself "· crop tables absent" only when every
crop table is gone; its two supporting sentences pick up the scope in the same
condition.

## 32.4 Baseline is unchanged except the date range

Verified by diffing the full rendered HTML of `/analytics` against `HEAD` with
all four datasets present. The **only** visible-text change is the corrected
date range. The two other diff hunks are line-break positions moved by Jinja tag
stripping — the words are identical and HTML collapses the whitespace. The new
`.method-badge.is-off` CSS rule is inert in the baseline.

This is why the weather sentences were **not** reworded in the present state:
naming their scope inline would have changed the baseline. The scope is stated
only in the branches where a table is actually missing.

## 32.5 Conventions

Jinja stays out of every editor-validated region: the `<style>` block gained one
plain CSS rule (`.method-badge.is-off`), and the executable `<script>` blocks are
untouched — **no JavaScript file was modified by this work**. Absence is styled
by class, never by an interpolated inline `style`. Zero editor diagnostics on
both changed files.

`_observation_availability()`'s docstring was generalised: it named Crop
Intelligence, and two pages now depend on it. Its behaviour is unchanged.

## 32.6 Verification

Sandboxed harness only. The four managed CSVs and the `datasets.STATE_DIR` JSONs
were moved into a scratch vault, removal was recorded as an administrator
removal (`removed_at`, so `dataset_status` reports `Removed`, not
`Validation Failed`), `/analytics` was rendered in a **fresh subprocess** per
state so no module-level cache could leak, and everything was restored.

* Three states rendered — all four present, Rice only removed, all four removed;
  HTTP 200 in all three.
* **Baseline unchanged** except the corrected date range (§32.4).
* Rice-only removal: coverage note reads "Mango and Eggplant span 2014–2024.
  The Rice dataset was removed."; the absence alert names Rice and offers the
  snapshot; the explainers still stand for the readable crops.
* All-removed: no explainer asserts a record the system does not hold.
* Corrected range confirmed against live data: **Rice 2014–2026**.
* Full suite **311 passed**. Live CSVs and state JSONs hashed before and after:
  byte-identical.

`/dashboard` and the admin modules are unaffected by this change; §31.6's
assessment of them stands.

---

## 33. The "Rice 2019–2023" literal, everywhere else (2026-09-07)

§32 fixed the figure on `/analytics`. The same literal survived in five more
places; this closes them. Presentation only: no forecast maths, no retraining,
no pipeline run, no schema or route contract change, no dataset read, written or
moved, no existing test edited.

## 33.1 One computed value, published once

`_crop_year_coverage()` (§32.1) gained `span_paren` — the union span pre-wrapped
as " (2014–2026)", or the empty string when nothing is readable — so a sentence
that mentions coverage in passing can drop it without leaving an empty bracket.

A new `_LazyCoverage` plus `@main.app_context_processor` makes `coverage`
available to EVERY template. It is lazy: the payload is computed on first
attribute access and cached for the request, so a template that never mentions
coverage pays nothing. It is built per request, not per process, because the
underlying `crop_provenance()` cache is invalidated when a dataset changes and a
long-lived wrapper would pin a stale copy past that invalidation. The global
omits the `observation` argument on purpose — that keeps it to one cached
provenance read with no per-request dataset probe; `/analytics`, which needs the
removed-vs-unavailable distinction, still passes its own, and the explicit value
wins.

`base.html` publishes the value as a `data-year-span` meta tag, next to the
existing `csrf-token` meta and for the same reason: no Jinja inside an
executable script element.

## 33.2 The five sites

| Site | Treatment |
|---|---|
| `templates/index.html` CRISP-DM phase 2 | Computed from `coverage.span_paren` |
| `templates/dashboard.html` training-data banner | Computed from `coverage.ranges.Rice` |
| `static/js/main.js` `crisp-desc-2`, en | `{yearspan}` placeholder, filled at runtime |
| `static/js/main.js` `crisp-desc-2`, fil | `{yearspan}` placeholder, filled at runtime |
| `src/analytics.py` docstrings ×2 | Corrected literals (comments, per instruction) |

`applyLanguage()` gained `fillTokens()`, which substitutes `{yearspan}` from the
meta tag on both the `data-i18n` and `data-i18n-ph` paths. Translated copy can
now carry a dataset figure without a translator having to maintain it — the
literal that went stale did so in BOTH locales at once, which is exactly the
failure a placeholder prevents.

The Jinja comment explaining phase 2 sits ABOVE the phase-list `set` block, not
inside it: a Jinja `set` parses a single expression, and a comment inside it is a
`TemplateSyntaxError`. Caught by rendering, not by review.

The `src/analytics.py` docstrings are corrected literals because they are
comments, but both now say the figures are illustrative and point at the computed
source, so a future drift is visibly a comment problem rather than a UI one. The
`_forecast_window` worked example was recomputed for the current data: Jan 2027
to Dec 2031, since `end_year = max(2028, 2027 + 5 - 1) = 2031`.

## 33.3 A stale figure that could NOT be computed — about.html

`templates/about.html` (and its en/fil copies in `main.js`) carried:

> The one real local disease record **not yet modelled** — Bacterial Leaf Blight
> (2 reports, Feb 2025, **outside the 2019–2023 modelling window**) — was
> intentionally **not** added as a class ... **No eggplant disease class was
> fabricated**, as no local occurrence data exists.

Computing the window here would have made the page WORSE: Rice now runs
2014–2026, so Feb 2025 is INSIDE the window, and "outside the 2014–2026
modelling window" would be a fresh falsehood. Checking why exposed two claims
that the pest-and-disease expansion had already overturned:

* **Bacterial Leaf Blight is a modelled Rice class.** It is in
  `pest_taxonomy.CROP_OUTBREAKS` under Rice/Disease and holds 119 rows in
  `features.csv`. The page said it was not.
* **Three eggplant disease classes exist** — Bacterial Wilt (68 rows), Phomopsis
  Blight (155), Cercospora Leaf Spot (116) — and every one has `is_real = 0`.
  The page said no eggplant disease class had been created; in fact three exist
  and are entirely generated, which is the more important disclosure and was
  missing.

Both were corrected in all three copies, and the corrected text states the
eggplant classes' fully-synthetic provenance outright. The year figure did not
need computing because the claim it supported — an exclusion window — no longer
exists. The paragraph's "Trends & Forecast" mention is deliberately plain text,
not a link: the element is `data-i18n`, so a language toggle overwrites its
`innerHTML` and a link would silently disappear on the first toggle.

### 33.3a Follow-up (2026-09-07) — the Dataset Period row, now computed

§33.3 removed the exclusion-window claim but left the **"Dataset Period"** row in
the Thesis Information table reading `2019 – 2023`. That was the last hardcoded
year span in the UI and the only page not updating itself.

**It was never a typo.** `2019–2023` is the exact span of `data/raw/pest_data.csv`
— the ORIGINAL pipeline input, still the source `data_preprocessing.run_preprocessing()`
reads. The live `features.csv` came from a different lineage
(`scripts/generate_demo_datasets.py` → Dataset Management import), so the row
described a file the system had stopped training from. Deleting the surrounding
clause in §33.3 removed the blocker; the figure itself was never revisited.

Now computed from the same `_crop_year_coverage()` every other page uses. Reads
**2014 – 2024** after the Rice span cut (§39).

Two additions to the coverage payload, both because this is the first page to
print `span` as a STANDALONE figure rather than inside a sentence:

* **`absent`** — crops with no readable range (already computed inside the
  function; previously discarded). A template cannot otherwise ask "does this
  span describe everything?" without knowing how many crops exist, and a
  hardcoded `3` would be the same class of stale literal the function exists to
  remove.
* **`uniform`** — `True` when every readable crop shares one range. Before the
  cut, Rice ran 2014–2026 against Mango/Eggplant's 2014–2024, so a bare
  `2014–2026` would have been true of the union and false of two crops out of
  three.

When either says the figure is partial, the computed `coverage.note` renders
beneath it. `/about` passes its own `_observation_availability()` — as
`/analytics` does — so a deliberate removal reads "was removed", never "could not
be read"; the app-wide lazy `coverage` still omits the probe to stay cheap.

**Filipino copy: no change needed, and none invented.** `about-lbl-period` is
`'Dataset Period'` / `'Panahon ng Dataset'` — the LABEL only. The figure was
never in a translation string, so the stale span existed in exactly one place.
One new key was added for the all-datasets-unreadable fallback,
`about-period-unavailable`, defined once in each locale.

**Verified.** 311 passed. `/about` 200 and renders `2014–2024`. All five coverage
states exercised (all readable / Rice removed / Mango unreadable / all three gone
/ crops diverge) — each produces the right wording. No page renders a year span
ending 2019 or 2023 any more; the remaining `2019` strings on `/analytics`,
`/predict` and `/crop-intelligence` are legitimate `"Jan 2019"` chart labels.

## 33.4 Verification

Sandboxed harness only, same construction as §32.6 (CSVs and state JSONs moved to
a scratch vault, administrator removal recorded, one fresh subprocess per dataset
state, everything restored).

* `/`, `/dashboard`, `/about`, `/analytics` rendered in all three states — HTTP
  200 throughout.
* Visible-text diff against `HEAD`, all four pages: the ONLY changes are the
  corrected figures and the `about.html` factual correction.
* Degradation: with Rice removed the dashboard banner reads "(Rice)" and phase 2
  reads "(2014–2024)"; with everything removed phase 2 reads "Explore pest
  records and local weather data" — the span drops cleanly, no empty bracket.
* **Real Chromium (Playwright)**, because the Tagalog string only reaches the DOM
  through `applyLanguage()`: meta content " (2014–2026)"; English and Tagalog
  both render the computed span after a toggle; with the meta forced empty both
  close cleanly; no literal `{yearspan}` anywhere in the DOM. Only GETs; non-GET
  aborted at the network layer.
* `node --check static/js/main.js` clean; zero editor diagnostics on all eight
  changed files; full suite **311 passed**; live CSVs and state JSONs
  byte-identical before and after.

## 33.5 Reported, NOT fixed — routes._get_db() ignores PESTDSS_DB_PATH

`app/routes.py` defines a module-level `DB_PATH` literal (line 61) and
`_get_db()` (line 190) connects to it directly. It does NOT consult
`PESTDSS_DB_PATH`, which `app/db.py` reads at import time and which
`tests/conftest.py` relies on to guarantee that no test may touch the real
`predictions.db`.

Consequence: every dashboard/history query that goes through `routes._get_db()`
reads the LIVE `predictions.db` even under a redirected test or harness
environment. It surfaced here because the `/dashboard` training-data banner is
gated on a zero prediction count and never appeared in the sandbox — the live
database has records. The harness worked around it by reassigning
`routes.DB_PATH` in the harness process only; the repository is unchanged.

Only GETs were issued, so nothing was written to the live database, and the CSV
and state hashes confirm nothing else moved. Left unfixed: routing `_get_db()`
through `app.db` changes database access for every page that uses it, which is a
behaviour change well outside a text-figure pass and wants its own review of the
conftest guarantee.

---

## 34. Model Removal and Restore, per track (2026-09-07)

Gives the model side the reversible, snapshot-first removal Dataset Management
already had, and fixes the status field that lied about it. No retraining, no
pipeline run, no dataset change, no schema change, no existing test edited.

## 34.1 What a removal removes

Two tracks only, `rice` and `crops`. `crops` means Mango AND Eggplant: they
train in one run, share `crop_feature_cols.pkl`, and `model_versions.track`
carries `CHECK (track IN ('rice','crops'))`. The button is labelled **"Remove
crop models (Mango & Eggplant)"** so it cannot imply a granularity the schema
does not have. `train_crop_rf.py` and the CHECK constraint are untouched.

The unit is `TRACK_FILES + COMPANION_FILES` — Rice 5 + 2, crops 8 + 0. All or
nothing: a pest model without its label encoder still answers, and answers
wrongly.

`models/training_ranges.json` is deliberately OUTSIDE the unit. It holds the
out-of-distribution envelope for all three crops in one file, so deleting it
from a track-scoped action would silence OOD warnings for crops the
administrator did not touch. The modal says so.

## 34.2 Why the snapshot is a version archive

`models/versions/` plus `model_versions` is already this project's model
snapshot store, and `app/model_restore.py` already restores from it with
SHA-256 verification, three-phase rollback and legacy-archive reconstruction. A
second snapshot format under `backups/` would have meant a second restore path
to keep correct, so a removal writes an ordinary archive and an ordinary
registry row.

The `backups/ml_runs` pre-run backup could NOT be reused: it is driven by
`TASK_OUTPUTS`, which for `train_rice` is the five REQUIRED files and carries
neither `pest_label_map.pkl` nor `severity_thresholds.pkl`. Verified on disk —
`train_rice_20260903_014917/models/` holds exactly five files. The removal
snapshot copies REQUIRED **and** COMPANION, so Rice archives seven.

## 34.3 The restore blocker — resolved by clearing the flag alone

`model_restore.restore()` refuses a version whose row says `active`: "This
version is already active — it is the deployed classifier." After a removal the
active row would still point at the version whose files were just deleted, so
restoring it would be both what the administrator wants and what is forbidden.

**No removal-aware exception was added.** The guard reads `version['active']`
straight from the row, so clearing the track's active flag during the removal
transaction is sufficient. Verified end to end: after a removal
`get_version(vid)['active']` is `0` and zero rows are active for the track;
`restore()` then proceeds normally, and its Phase C (set all rows to 0, set the
target to 1, assert exactly one active) starts correctly from zero. The
clearing is not bookkeeping — it is what makes the snapshot reachable, and
`model_removal` says so at the point it happens.

`model_restore.restore()` also now calls `model_removal.clear_removed(track)` in
Phase D. Cosmetic by design: `track_state()` re-checks the files on every read,
so a stale record could never make a deployed model read as removed.

## 34.4 The lying badge

`mlops.model_status(track)` derived its answer from job state and dataset
fingerprints and never looked at the artifacts. With every crop pickle deleted
it reported **Active**. It now checks artifact presence, ranked directly below
`Training` and above everything else: every other branch answers a question
ABOUT a deployed model and presupposes one exists. `Training` still wins,
because mid-run the artifacts are legitimately being rewritten and a transient
absence is not a removal.

Vocabulary matches the dataset side rather than inventing a fourth dialect:
**Model Removed** (deliberate, snapshot behind it) and **Model Unavailable**
(files gone some other way, nothing to offer back). `track_state()` requires
BOTH absence AND a recorded removal before it says "removed" — otherwise
"restore it from ML Management" would be a promise the system cannot keep.

## 34.5 Disclosure

| Surface | Before | Now |
|---|---|---|
| ML Management badge | "Active" with no files | **Model Removed**, red |
| ML Management tile | "Pest Model — Unknown" | absence stated, missing files named |
| ML Management | last-trained silently "—" | "—" plus "(artifacts absent)" |
| `/dashboard` | table 6 rows -> 4 or 2, no note | names which track and why; same for feature importance |
| Model Understanding | sections blank | banner naming the absent tracks |
| Research Validation | track drops out of the readiness composite | same banner |
| `/predict` Rice | already an honest refusal | unchanged — correct as it was |
| `/predict` crops | rules answered, visible only in a method string | banner above the result saying no model answered, and why |

Rice REFUSES because there is no Rice rule engine: `src/rule_based.py` defines
`predict_mango` and `predict_eggplant` only. Crops FALL BACK because
`rule_based.py` has zero imports and zero file I/O, so it works with every model
file and every dataset gone.

## 34.6 The JS

`static/js/admin_ml.js` opens its `DOMContentLoaded` with
`if (!consoleCard) return;` — a top-level early return. Anything appended inside
it dies on any render without `#runConsole`, which is the shape that shipped a
non-functional Dataset Management button twice. The removal handlers therefore
own **their own listener** at the end of the file, so no unrelated early return
can reach them. Verified by clicking, not by reading.

## 34.7 Verification

Sandboxed throughout: `PESTDSS_DB_PATH` redirects `app.db`, `routes.DB_PATH` is
reassigned in-process (it is a hardcoded literal — see §33.5), `models/` is
vaulted up front and restored from the vault afterwards, and every file is
SHA-256 compared against its pre-task state. Removals are driven through the
REAL admin route, so what is verified is the shipped path.

Matrix — baseline / rice removed / crops removed:

* `model_status` returns Model Removed for the removed track and never Active;
  the other track keeps its own status and artifacts throughout.
* `/predict`: Rice REFUSED when removed (Mango/Eggplant still ML); Mango and
  Eggplant answered by RULES when crops removed (Rice still ML), with the new
  banner naming the removal.
* `/dashboard`, `/admin/ml`, Model Understanding, Research Validation, and
  `/analytics` all 200 in every state, each naming the absent track.
* A replayed POST carrying the wrong name is refused server-side; artifacts stay
  present.
* Restore returns every artifact SHA-256-identical to the original.
* `models/` **byte-identical** to its pre-task state after all of it.

Real Chromium (Playwright), 18 checks, all passing: both buttons render with the
right labels, the modal opens, it lists the artifact set (7 for Rice), submit is
disabled before typing and on a near-miss and enabled only on an exact match,
the post-removal banner appears and its one-click restore works, the badge reads
Model Removed, and no JavaScript error is raised. A separate run seeds fourteen
versions into the throw-away database to exercise the ten-rows-then-"Show all"
disclosure, which the main run could not reach.

Full suite **311 passed**, no existing test edited. `node --check` clean.

## 34.8 The JS checker

The character-walking checker referred to in the brief does not exist in this
repository — no such file, and no mention in either document. One was written in
the session scratchpad for this task: it walks the source tracking string,
template-literal, comment and `${}` state, and reports unterminated literals
BEFORE bracket imbalance (an unterminated literal makes every later bracket
count meaningless). It self-tests against six fixtures first, and that self-test
caught a real bug in its own `_CLOSE` table before it was trusted on any file.
It is a scratchpad tool, not committed. If it should live in the repo, that is a
separate, deliberate addition.

---

## 35. Dashboard honesty, crop pills, product name, hectares unit (2026-09-07)

## 35.1 Why §34's dashboard disclosure did not fire

§34 added a "some models are not deployed" note to the dashboard's Model
Performance card. It was placed INSIDE the card, and the card is wrapped in
`{% if eval_data or crop_models %}`. Removing BOTH tracks deletes both metric
reports, so the condition went false and the whole card -- note included --
stopped rendering. The note therefore only ever appeared when exactly ONE track
was removed.

Confirmed by rendering: with both tracks gone the note was absent and the card
was absent, which is worse than the shrinking table it was meant to explain. The
guard is now `eval_data or crop_models or absent_tracks`: the card renders
whenever there is something to SHOW **or** something to SAY.

## 35.2 Stored predictions are history; the page now says so

At a Glance and the recommendation banner are computed from the stored
predictions, which are real and stay on the page. What was missing was the
tense. Three claims asserted currency that the system could no longer support:

* "Most frequent in **current** records"
* "**Active** High-Risk Alerts"
* "**Immediate recommendation:** High-risk predictions are present — scout the
  affected fields now..."

The last is the serious one: it instructs someone to act in the field on model
output when no model exists. It is not suppressed -- dropping the only line that
says what to do would leave tiles and no guidance -- it is REPLACED by "No
current recommendation", which states what the stored records showed, that this
is history rather than a live assessment, and what to restore.

A single `absent_tracks` / `absent_datasets` pair is computed once above At a
Glance and reused by the banner, the tiles and the Model Performance card, so
the page cannot make one surface honest and leave another asserting.

## 35.3 The dataset side

With all four datasets removed the dashboard said nothing at all, while Crop
Intelligence declared it. New `routes._dataset_removal_states()` uses the same
`datasets.dataset_status` probe every other surface uses, and the same banner now
names the removed datasets and states that training and dataset analysis are
unavailable -- while making clear stored predictions are unaffected, because they
were produced before the removal.

## 35.4 The invisible crop pills

`templates/dashboard.html` built the badge class by splicing the colour into the
middle of a utility name::

    bg-{% if Rice %}success{% else %}info text-dark{% endif %}-subtle

For a non-Rice crop that emits `bg-info` and `text-dark-subtle` -- NOT
`bg-info-subtle` and `text-dark` -- and a later `text-info` then put blue text on
a solid blue pill. Every crop name except Rice was invisible. The colour is now
chosen once and each class is built whole (`.crop-pill-*` in style.css), so no
token can be split again; Mango and Eggplant take the amber and purple already
used elsewhere on the page.

## 35.5 Product name: PestDSS Balanga

Fifteen occurrences, all of them the PRODUCT name. Genuine geography was left
alone -- "Balanga City, Bataan" is where the city is, and the thesis title, the
footer, the study-area row and "common rice pests in Bataan province" all keep
it.

* Navbar wordmark and onboarding heading -- `templates/base.html`
* Sign-in wordmark and page title -- `templates/login.html`
* Page titles -- about, analytics, crop_intelligence, dashboard, eggplant,
  history, index, predict
* `static/js/main.js` -- file header, plus `onboarding-title` in BOTH locales
* `static/js/analytics_dashboard.js` -- file header

Admin page titles read "— Pest DSS" with no place name and were untouched.

## 35.6 Hectares unit: HAS -> ha

No prior catalogue of these locations exists in either document, so the list was
re-derived rather than trusted. A word-boundary scan (`\bHAS\b`, which cannot
match the English "has") found 64 occurrences across seven files, all of them the
unit:

| File | count |
|---|---|
| `static/js/main.js` (both locales) | 23 |
| `templates/eggplant.html` | 16 |
| `templates/crop_intelligence.html` | 11 |
| `src/rule_based.py` | 6 |
| `static/js/crop_intelligence.js` | 3 |
| `templates/dashboard.html` | 3 |
| `src/predict.py` | 2 |

All replaced with `ha`. **No data changed** -- these are labels, axis titles and
advice strings; the government outbreak records themselves are untouched.

## 35.7 Verification

Sandboxed four-state harness (baseline / datasets removed / models removed /
both), with the 224 stored predictions copied read-only into a throw-away
database so the tiles and banner carry the same history the browser session
showed.

| | baseline | datasets only | models only | both |
|---|---|---|---|---|
| system-state banner | absent | datasets named | models named | both named |
| Immediate recommendation | shown | shown | **replaced** | **replaced** |
| "Active High-Risk Alerts" | shown | shown | "High-Risk Records (stored)" | same |
| "current records" subtitle | shown | shown | "the stored records" | same |
| Model Performance card | renders | renders | renders + explains | renders + explains |
| metrics note | absent | absent | "No model metrics can be shown" | same |

No sentence in any state asserts a current finding the system cannot support.
Live `models/` and `data/` byte-identical throughout (30 files).

## 35.8 The JS checker, and two false positives it had

The character-walking checker (§34.8, scratchpad only) reported three problems on
files `node --check` accepts. Two were real bugs IN THE CHECKER and are fixed:

1. **No regex-literal handling.** `.replace(/"/g, ...)` made it enter a phantom
   double-quoted string. It now recognises regex literals using the standard
   preceding-token heuristic, tracks `[...]` character classes (an unescaped `/`
   inside one does not end the regex), and reports an unterminated regex in the
   same severity class as an unterminated string.
2. **`prev` was not updated when a string closed**, so a `/` after a closing
   quote was read as a regex start.
3. **Jinja/HTML comments were scanned for `<script>` tags.** This project's own
   comments discuss `<script>`, so a mention inside `{# ... #}` opened a phantom
   block that swallowed the surrounding HTML -- which is why `base.html` was
   flagged. Comments are now blanked (newlines preserved, so line numbers hold)
   before script extraction.

Four new self-tests cover the regex class. The self-test suite is run before the
checker is trusted on any file, and it caught the original `_CLOSE` typo the same
way.

**One false positive remains**, at `static/js/analytics_dashboard.js:1859`, on a
`//` comment containing quoted words. It is present on the committed HEAD version
of that file, so it is not caused by this work (the only change to that file is
one word in a header comment), and `node --check` validates the file. Recorded
here rather than left to be rediscovered.

# SECTION 30 — PROVENANCE DEFAULTING ON DATASET ENTRY (2026-09-08)

**Trigger.** An adviser dry-run of the system will import a dataset. Both entry
routes let a row land with `source` / `label_source` / `synthetic_reason` /
`generation_method` blank: **Add Record** (the form has no input for the three
free-text columns) and **Import Dataset** (a file may carry the required headers
with empty cells). Every provenance consumer partitions on `is_real` and has no
third bucket, so a blank row is counted as computer-generated — false for
precisely the rows a person collected by hand.

## 30.1 The two tokens

```
manual_entry            a human typed this row
imported_unspecified    a file supplied it and did not say how it was made
```

Both are new values in the existing snake_case vocabulary, alongside the
generators' own (`poisson_count_causal_severity`,
`plausible_envelope_causal_severity`, `targeted_real_weather_day_sampling`,
`official_record`). **Neither borrows a generator's name**, so a defaulted row
can never be mistaken for one the observation process or the climate-coverage
envelope produced, and both are as greppable as the tokens already in the files.

## 30.2 Where the defaulting lives

`app/dataset_validation.py`, one new section (*Provenance defaulting*) placed
between cleaning and preparation:

| Symbol | Role |
|---|---|
| `MANUAL_ENTRY`, `IMPORTED_UNSPECIFIED`, `REAL_RECORD`, `MANUAL_SOURCE` | the four constants |
| `_blank(value)` | one definition of "carries nothing" — `None`, `NaN`, `''`, whitespace |
| `_import_source(source_name)` | `Imported CSV (<leaf name>)`; `ntpath.basename` strips **both** separators so a full path from an older client names the file, not the uploader's disk |
| `_provenance_defaults(token, source, is_real)` | the four values for one row |
| `_default_provenance(df, token, source)` | applies them to a frame, **blank cells only** |

`prepare_row()` reuses `_default_provenance` on a one-row frame rather than
restating the rule, so the two entry routes cannot drift apart on what a blank
means. It round-trips only the provenance columns the caller actually supplied,
so it never *adds* a column to a row that had none.

`prepare()` gained an optional third parameter `source_name`; the early
`return`s in its three branches became assignments so every key exits through
one defaulting call on the **finished** frame — what the defaults describe is
exactly what lands on disk. The parameter is optional, so the older
two-argument call still works (those rows are sourced as a plain
`Imported CSV`). `app/datasets.py::prepare_import` passes
`getattr(file_storage, 'filename', None)`.

## 30.3 The rule, stated exactly

**Only a blank cell is written.** A cell that arrives with a value keeps it
verbatim — including a value this module would never produce. The
`PROVENANCE_COLS` header comment was updated to say this precisely: the
*never rewritten* half of the promise is absolute; only the *empty* case
changed.

`is_real` is settled first because the other three read it. A blank becomes
`'0'` — that states what was already true (every consumer reads blank as 0) and
leaves the column numerically clean for the counters that call `.sum()` on it
(SECTION 28's failure mode). On the Add/Edit route the toggle always submits
`0` or `1`, so the fallback fires only for a caller that supplies nothing.

**`synthetic_reason` stays blank on `is_real=1`.** There is no synthetic reason
for a record that was not synthesised. This is the shape of all 11 live
Agriculture Office anchors (Rice 2, Mango 5, Eggplant 4), and it is why they
round-trip through `prepare()` byte-unchanged.

## 30.4 Two comments that now said the opposite

Both were corrected rather than left to contradict the code:

* `PROVENANCE_COLS` — *"No value here is ever defaulted, and a blank is never
  filled in."*
* `_canonical_flag` — *"Blank is returned unchanged and stays blank … filling it
  in would be inventing provenance."*

The second is still true **of that function**: cleaning's job is to reject bad
values, not to supply missing ones. The blank is settled one stage later, where
the entry route is known and `'0'` can be written as a statement rather than a
guess. The `is_real` validation check in `clean_and_validate` is otherwise
untouched, including the `'1.0' -> '1'` canonicalisation.

## 30.5 Schema gate — the message, not the behaviour

`_schema_error` still rejects a file missing the provenance columns and still
names them. Naming them is not enough on its own: provenance is the one part of
the contract an uploader cannot infer from their own data, and the cheapest way
past an apparent requirement is to copy a value out of an existing row — which
puts a generator's token on a hand-collected record, undetectably. New
`_PROVENANCE_HELP` is appended when the missing set intersects
`dv.PROVENANCE_COLS`, and says the part that is not obvious:

> These columns record where each row came from, not what it measured. Add them
> as headers, then leave their cells EMPTY unless you already know the answer —
> a blank is accepted and the row is recorded as "imported_unspecified" (a file
> supplied it and did not state how it was made), NOT as computer-generated. The
> one worth filling in is is_real: put 1 on rows that are genuine field records,
> 0 or blank on the rest. Never copy a value from another row to satisfy this
> check — a wrong provenance value cannot be detected later.

## 30.6 Verification

Sandboxed harness — every `app.datasets` dataset path redirected to a copy under
a throw-away directory inside the repo root (the repo-root constraint is the one
`conftest.py` documents: `os.path.relpath` against `BASE_DIR` raises across
drives on Windows). No Flask app, no `predictions.db`, no server on port 5000.

| # | Scenario | Result |
|---|---|---|
| 1 | Add Record, every provenance cell blank | four `manual_entry` values; `is_real` stays `0`; no generator token |
| 2 | Add Record, `is_real=1` | `label_source=real_record`, `synthetic_reason` **blank** |
| 3 | Add Record, provenance already filled | all five pass through unchanged |
| 4 | Edit Record, cells cleared on an existing row | defaults to `manual_entry` |
| 5 | Import, provenance columns present but empty | all rows `imported_unspecified`; `source = Imported CSV (adviser_dryrun.csv)`; a full path reduces to the leaf name |
| 6 | Import the populated live file | **no provenance cell changed**; 5 anchors identical; anchors' `synthetic_reason` still blank |
| 7 | Import with the columns removed | still rejected; active file byte-identical; message names all five and explains them |
| 8 | All 3 live crop datasets through `prepare()` | all 11 anchors unchanged |

**35 checks, 0 failed.** Full suite **311 passed**, no existing test edited.
Live `models/` and `data/` byte-identical (470 files hashed before and after).

## 30.7 Pre-existing finding — not fixed here

Running the **full** suite (not `test_autonomy_phase2.py` alone) rewrites
`models/_model_state/crops.json` and `models/_model_state/rice.json` to `{}`,
clearing a deliberate removal record. Cause: `model_removal.STATE_DIR` is
computed at **import time** from `mlops.MODELS_DIR`. The Phase-2 `sandbox`
fixture monkeypatches `mlops.MODELS_DIR`, but `model_restore.restore()` imports
`app.model_removal` lazily — so when an earlier test file has already imported
it against the live tree, `clear_removed()` writes to the **live**
`models/_model_state/`. The fixture's own `live_artifacts` guard does not catch
it because `_hash_tree` is non-recursive ("every file **directly inside**
`directory`"). Reproduced on the unmodified `main` code with this task's changes
stashed; unrelated to provenance, and out of scope here because the fix belongs
in `model_removal` / that fixture and this task must not edit existing tests.

## 30.8 Deliberately deferred

The three-way counter split on the reporting surfaces (real / generated /
imported-unspecified) is **pass two**. The surfaces still read a defaulted row
as not-real. The wording is to be designed against real `imported_unspecified`
rows once they are in the data.
