# Project Roadmap — PestDSS

**Research:** *Predictive Modeling for Pest and Crop Disease Outbreaks Using Data Science: A Localized Study in Balanga City, Bataan.*
**Methodology:** CRISP-DM. **Stack:** Flask + SQLite, Bootstrap 5 + Chart.js, scikit-learn (Decision Tree for Rice, Random Forest for Mango/Eggplant).

This roadmap tracks the admin-facing, research-oriented CRISP-DM modules layered on top of the core DSS (Predict / Dashboard / Crop Intelligence / Trends & Forecast / History). Living technical detail lives in `AUTH_RBAC_DEVELOPER_AUDIT.md` and `AUTH_RBAC_IMPLEMENTATION_REPORT.md`, which are updated every phase.

---

## Phase 1 — Foundation & Business Understanding ✅ Complete
- Core Flask DSS: prediction pipeline, dashboard, analytics/trends, crop intelligence, history.
- Hybrid dataset design (real Balanga City anchors + documented synthetic augmentation over real NASA POWER weather).
- Pest/Disease taxonomy, causal severity generation, climate-coverage rows.

## Phase 1b — Authentication, RBAC & Administration Suite ✅ Complete (2026-07-17 → 2026-07-21)
- Login + two-role RBAC (admin / Agriculture Staff), audit logging, all in `predictions.db`.
- Dataset Management: Import Dataset pipeline (validate → clean → re-derive → verify; `prepare_import`), rejected-rows reports, SHA-256 dataset↔model fingerprinting, per-dataset status.
- ML Management: background pipeline runner with a live console, marker-driven step timeline, output verification and versioning.
- Backup & Restore; Dataset Intelligence panels.
- Reference: `AUTH_RBAC_IMPLEMENTATION_REPORT.md`, `AUTH_RBAC_DEVELOPER_AUDIT.md`.

## Phase 2 — Data Understanding (EDA) ✅ Complete (2026-07-21)
- **New admin-only, read-only module** `/admin/eda` + `/admin/eda/<key>/data` (`app/eda_analysis.py`).
- **14 computed research sections × 4 datasets** (overview, descriptive stats, missing values, duplicates, distributions, Pearson correlation heatmap, IQR outliers, class distribution, seasonality, crop-specific, feature relationships, leakage screening, auto-insights, computed limitations).
- Chart.js + CSS-grid heatmap; weather gracefully hides target-only sections. Zero new dependencies; nothing mutated.

## Phase 3 — Data Preparation & Feature Engineering ✅ Complete (2026-07-21)
- **New admin-only, read-only module** `/admin/data-preparation` + `/admin/data-preparation/<key>/data` (`app/data_preparation_analysis.py`).
- **16 computed sections × 4 datasets** explaining how each raw dataset becomes a model-ready training table: preparation overview + computed readiness, the CRISP-DM pipeline map, raw-vs-prepared, cleaning actions, missing-value strategy, duplicate handling, data-type conversion, the **feature-engineering registry** (exact formulas), **feature selection/exclusion** (leakage-safe; Area_Affected excluded), **target construction**, encoding & scaling (honest "no scaling — trees are scale-invariant"), a read-only prepared preview, a transparent **readiness assessment**, warnings & limitations, and **data lineage & reproducibility**.
- **Exposes, never redesigns** the existing pipeline: reuses `dataset_validation`, `feature_engineering`, `train_model.FEATURE_COLS`, `dataset_dictionary`, `mlops` (lineage/readiness); deep-links to the existing Prepare (`/admin/datasets`) and Retrain (`/admin/ml`) workflows — **no second preparation button**.
- Fingerprint + model-version-aware caching; Chart.js + HTML/CSS pipeline & lineage diagrams; weather shows "Not applicable" for crop-only sections.
- **Delivered capabilities:** the researcher can now answer, from computed facts, what raw data was used, which validation & cleaning rules applied, which rows/values were affected, which features were selected/engineered/excluded, the target and how it is constructed, whether the dataset is training-ready, and which prepared version fed which model.
- Confirmed: no raw/prepared dataset, model, DB schema, auth/RBAC, or preparation behaviour changed; zero new dependencies; strictly read-only.

## Phase 4 — Modeling & Model Understanding ✅ Complete (2026-07-22)
- **New admin-only, read-only module** `/admin/model-understanding` + `/…/<track>/data` + `/…/figure/<name>` + `/…/<track>/export/<kind>` (`app/model_analysis.py`), plus a header link from ML Management.
- **16 computed sections × 3 model tracks** (Rice = Decision Tree, Mango/Eggplant = Random Forest, each with pest + severity sub-models): overview, why-this-algorithm, training configuration, model pipeline, feature importance, confusion matrix, performance, cross-validation, overfitting, model comparison, version history, training history, limitations, insights, export, help.
- **Reads existing outputs** (`evaluation_results.json`, `crop_models_report.json`, `model_comparison.json`, `rf_params.json`, `comparison_output/*.png`, `model_versions`, `audit_log`) and derives only what is missing (per-class precision/recall/F1 + TP/FP/TN/FN from the stored confusion matrices, training duration from paired audit rows, model sizes). **No training/evaluation logic changed; no model, dataset, DB schema or existing route touched.**
- Overfitting uses a CV-vs-test proxy (training accuracy is not recorded — disclosed). Markdown/CSV export (no PDF generator exists). Chart.js + CSS confusion-matrix grid; version+mtime-aware caching; zero new dependencies.
- **Delivered capabilities:** the researcher can now explain how each model was built, why the algorithm was chosen, its exact configuration, which features drive it, its confusion matrix and per-class reliability, its cross-validated performance and generalisation, the Rice three-way comparison, its version/training history, and its limitations.
- **Regression note:** `/analytics` has a **pre-existing** 500 (pandas frequency error in `src/analytics.py` `_monthly_series`) unrelated to Phase 4; documented for a separate fix.

## Phase 5 — Evaluation & Prediction Intelligence ✅ Complete (2026-07-22)
- **New admin-only, read-only module** `/admin/prediction-intelligence` + `/list` + `/<int:pid>/data` + `/<int:pid>/export/<kind>` (`app/prediction_analysis.py`).
- **10 sections per stored prediction** (of the 97 in the `predictions` table): summary (+ staleness caveat), explanation, feature contribution, confidence (+ OOD), similar historical records, decision support, reliability, lineage, research notes, export.
- Answers *"why did the model predict this?"* by **reusing the project's own pure explanation/advice generators** (`predict._build_explanation`/`_get_pest_advice`, `rule_based._build_mango/eggplant_explanation` + advice/seasonal dicts), the stored model feature-importance/metrics, the Phase-4 `model_analysis` reliability, and a normalised nearest-neighbour over the prepared training CSVs. **Never loads a model, re-runs a prediction, or modifies anything.**
- Searchable prediction selector; Chart.js + HTML/CSS confidence meter, similarity bars, CRISP-DM lineage strip; Markdown/CSV export; id+fingerprint+version-aware caching; zero new dependencies.
- **Delivered capabilities:** a researcher can, for any recorded prediction, explain the agronomic reasoning, see which features the model relies on, interpret confidence and out-of-distribution risk, compare against similar historical records, read educational decision-support guidance, and cite the model's reliability and lineage.
- **Regression note:** `/analytics` still carries the **pre-existing** 500 from Phase 4 (`src/analytics.py` `_monthly_series`), unrelated to Phase 5.

## Phase 6 — Research Validation & Reporting ✅ Complete (2026-07-22) — CRISP-DM cycle complete
- **New admin-only, read-only module** `/admin/research-validation` + `/data` + `/export/<kind>` (`app/research_analysis.py`).
- **10 research sections** aggregating the whole system: research overview (+ computed Overall Readiness), dataset provenance, experiment history, unified model comparison (Rice DT / Mango RF / Eggplant RF), reproducibility (fingerprints + pipeline + checklist), a six-check validation composite, aggregated limitations, contributions, seven exportable reports, and a thesis-defence summary.
- **Aggregator only** — composes the read-only outputs of the Phase 2–5 engines (`dataset_profile`, `data_preparation_analysis`, `model_analysis`, `mlops`) with **no new model/statistical computation**; never trains, re-runs a model/prediction, or changes any data/model/DB/route.
- Readiness hero, version timeline, model-comparison chart, reproducibility pipeline; seven Markdown/CSV report exports (research/dataset/model/validation/prediction summaries, experiment history, thesis defence); fingerprint+version+prediction-count-aware caching; zero new dependencies.
- **Delivered capabilities:** the thesis panel can now, in one place, verify data provenance, review every experiment, compare all models, reproduce the pipeline from fingerprints, read a transparent validation composite, see disclosed limitations and contributions, export research reports, and read a defence-ready thesis summary.

---

## CRISP-DM cycle complete
All six CRISP-DM phases are now represented as admin-only, read-only research modules (Business/Data Understanding → Data Preparation → Modeling → Evaluation → final validation/reporting), layered additively on the core DSS without touching any training, prediction, dataset, model, DB, auth/RBAC or existing route.

## Phase 7 — System Excellence & Deployment Readiness (Release Candidate RC1) ✅ Complete (2026-07-22)
- **New admin-only, read-only module** `/admin/system-excellence` + `/data` + `/doc/<name>` + `/export/<kind>` (`app/system_health.py`).
- **10 engineering sections**: system health overview, performance dashboard, data integrity, system diagnostics, deployment readiness, documentation center, maintenance center, system metrics, thesis-defence mode, final release checklist.
- **Diagnostics-only** — file/DB/config checks + reuse of the Phase 2–6 engines; it **never loads or executes a model, runs a prediction, or trains** (grep-verified: no `joblib.load`/`.predict`/`.fit`/`run_*`), and writes nothing to data/models/DB.
- Health status cards (green/amber/red), live system metrics (Chart.js), a whitelisted documentation viewer, a maintenance centre (surfaces the `/analytics` known issue), and export (release report / health CSV).
- **Release Candidate assessment: RC1 — Ready for defence (100%)** — all health/integrity/diagnostics/deployment/release checks pass.
- **Delivered capabilities:** administrators and the thesis panel can verify, in one place, that the whole platform is healthy, complete, consistent, documented and deployment-ready.

## Phase 8 — UX Refinement, Information Architecture & Design System ✅ Complete (2026-07-22) — presentation only
- **No new functionality.** A pure user-experience, information-architecture and visual-consistency pass so a first-time user understands any page in ~5 seconds while the full thesis-defence depth is retained. No route, model, dataset, training, evaluation, RBAC, auth, DB or API contract changed.
- **Design system** (`static/css/style.css`, additive "PHASE 8" layer): consolidated the previously ad-hoc neutrals, ~30 font sizes and status colors into one token set (surfaces/text, semantic success/warning/danger/info/neutral pairs, a named type scale, spacing, radii), plus shared components — page header, "what to do next" callout, KPI stat tile, standard status badges, and standard empty/loading/error states.
- **Shared scaffolding**: new Jinja macro library `templates/partials/ui.html` (`page_header`, `advisory`, `next_action`, `stat_tile`, `empty_state`, `loading_block`, `error_banner`) and a global helper `static/js/ui_common.js` (per-session expand/collapse memory, chart-resize on reveal, Bootstrap tooltip init) loaded once from `base.html`.
- **Navigation**: the flat 11-item Administration menu is now one grouped dropdown with non-clickable section headers — **Data / Models / Predictions / Research / System** — keyboard-accessible and responsive; every route, `data-i18n` key and active-highlight preserved (added EN+FIL keys for the group labels and a "Dataset Intelligence" deep-link into Dataset Management).
- **Progressive disclosure**: the six CRISP-DM admin pages now open with only ~3 core sections (Overview / Status / Primary result) expanded and all advanced sections collapsed behind expanders, each with a plain-language "What to do next" line; the sticky jump-nav and all `*_dashboard.js` `/data` contracts are unchanged (JS still populates every section body on load).
- **Dashboard**: standardized page header with a primary "New Prediction" action.
- **Accessibility**: visible `:focus-visible` ring on all interactive elements, tooltip-backed microcopy (e.g. "Fingerprint" → "Version Identifier"), reduced-motion honored; **light theme only** (a safe dark mode remains out of scope — see report Limitations).
- **Regression**: every route returns its baseline status (admin 200; staff 200 on user pages, 403 on all admin pages); zero VS Code Problems across all changed files. Reference: `PHASE8_UX_REFINEMENT_REPORT.md`, `AUTH_RBAC_IMPLEMENTATION_REPORT.md` §18, `AUTH_RBAC_DEVELOPER_AUDIT.md` SECTION 20.

### Phase 8 follow-ups (2026-07-23) — presentation only
- **Analytics gradient-heading contrast fix**: four `/analytics` banner headings were dark-green on green/orange gradients (pre-existing, ~1.4–3.1:1); one additive page-scoped CSS rule in `analytics.html` makes them white (6.4–11.5:1). No route/model/data change.
- **Dataset Management ⇄ Dataset Intelligence IA split**: "Dataset Intelligence" was only a nav anchor to a per-card panel on the Management page — the two felt identical. Split into a **Management** operational workspace (`/admin/datasets`, unchanged route — analytical panel removed, cross-links added) and a **new read-only** `/admin/dataset-intelligence` analysis page (chip selector; Overview/Readiness/Quality/Completeness/Duplicates/Coverage/Stats/Dictionary/Limitations/Recommended-Actions; derived verdict/limitations from the existing `/profile` payload). Frontend-only: shared `dataset_profile`/`/profile`/`dataset_dictionary`/`all_meta` unchanged; no ML/DB/dataset/API change; RBAC inherited; both routes 200 (staff 403). Reference: `PHASE8_UX_REFINEMENT_REPORT.md` §17, `AUTH_RBAC_IMPLEMENTATION_REPORT.md`, `AUTH_RBAC_DEVELOPER_AUDIT.md` §20.10.

## Phase 9 — Thesis Chapter: Prototype System / Dashboard Development ✅ Complete (2026-07-29) — documentation + 3 corrections
- **Purpose.** Produce the thesis "Prototype System / Dashboard Development" section covering the instructor's eight required items: database schema and its purpose, schema diagram, description of every major table, table relationships and how they support the workflow, data dictionary, system features, development tools, and machine-learning integration.
- **Audit-driven, not assumption-driven.** Schema read from the live `predictions.db` via `sqlite_master` + `PRAGMA`; deployed algorithms read from the actual `.pkl` estimator objects rather than from source comments; all 61 routes enumerated from `app.url_map`; every library version read from the running interpreter; every feature verified against its route/template before being listed.
- **New chapters** (`docs/thesis_training/`, continuing the `NN_Title.md` / `# Part N` convention): `10_Prototype_System_Dashboard_Development.md` (umbrella), `11_Database_Schema.md`, `12_Data_Dictionary_Main.md`, `13_System_Features.md`, `14_Development_Tools.md`, `15_Machine_Learning_Integration.md`, plus `appendix/Full_Data_Dictionary.md` (all 4 DB tables + the 4 managed CSV column contracts + the JSON/PKL artifact registry, files clearly distinguished from tables).
- **New diagrams** (`docs/thesis_training/diagrams/`): Mermaid is authoritative (`database_schema.mmd`, `database_schema_full.mmd`, `ml_integration_workflow.mmd`); Graphviz `.dot` companions render print-ready `.png`/`.svg`. All relationships drawn **dashed and labelled "logical (no FK)"** — the DB declares zero foreign keys, and no relationship is presented as enforced when it is not.
- **Key facts recorded:** SQLite 3 (not MySQL, no ORM); 4 application tables — `predictions` (26 cols), `users` (7), `audit_log` (7), `model_versions` (9); zero foreign keys; zero `CREATE INDEX` (only the implicit unique index on `users.username`); no `datasets`/jobs/exports table — those are CSVs, an in-memory slot + `audit_log` pairs, and temp files respectively.
- **Three corrections.** (1) `models/training_ranges.json` was stale for Rice (467-row envelope vs 2153-row deployed model) — rebuilt **only after** verifying the Rice dataset fingerprint still matches the active model version (`7a55c2bd5e864cf6`); one file written, no model retrained, Mango/Eggplant envelopes byte-identical. (2) `src/predict.py` showed users an unsupported "~38% humidity feature importance" (live value 0.049) — the figure was removed from the user-visible string and two stale comments; the agronomic sentence kept; no threshold, branch or output value changed. (3) `05_Backend_Architecture.md` §5 was missing all 11 weather-provenance columns and carried frozen row counts — corrected, with introspection commands replacing hardcoded figures.
- **Integrated, not left disconnected:** `05` §5 now points to Part 11 as authoritative; `08_CRISP_DM_Alignment.md` Modeling + Deployment cross-link Part 15; `09_Thesis_Defense_Guide.md` gains §14 with defensible answers to all eight slide questions plus the two hardest follow-ups.
- **Flagged, not silently changed:** the defence cue card in `09` §3/§13 and `03_Administrator_Role.md:209` carry metrics and counts that have drifted from the live system. A warning table listing each stale figure against its live value was added rather than editing numbers the candidate has memorised.
- **Integrity:** no prediction created, no training run, no database record altered — table counts identical before and after (2 / 113 / 13 / 321). Pre-work checkpoint with SHA-256 manifest at `backups/docs_checkpoint_20260729_004013/`. References: `AUTH_RBAC_IMPLEMENTATION_REPORT.md` §30, `AUTH_RBAC_DEVELOPER_AUDIT.md` SECTION 23.

---

## Status: Release Candidate RC1 (defence-ready)
The full PestDSS platform — core DSS + auth/RBAC/admin suite + six CRISP-DM research modules + the RC1 engineering dashboard — is complete, transparent, reproducible and presentation-ready.

## Optional remaining work (post-RC)
- ~~**Fix the pre-existing `/analytics` 500**~~ ✅ **Fixed (2026-07-22)** — `src/analytics.py` `_monthly_series` now `resample('MS').sum()`s onto a continuous month grid (honest zero-fill + valid `MS` freq) instead of forcing `index.freq`; `_monthly_counts` aligned to match. `/analytics` returns 200.
- **Deployment hardening** — multi-worker file locking, monitoring/health checks, per-request latency instrumentation, and (optionally) a PDF report generator.
