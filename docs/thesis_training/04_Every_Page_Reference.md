# Part 4 — Every Page: Complete Reference

> **PestDSS Developer Training Guide — Part 4 of 13**
> A lookup reference for all **61 routes**. Parts 2 and 3 teach the pages
> narratively; this part is the table you check when you need a specific fact
> fast. Every route, status code and error message below was observed against the
> running application on **2026-07-23**.

---

## Table of Contents

1. [Complete Route Inventory](#1-complete-route-inventory)
2. [Universal Behaviours](#2-universal-behaviours)
3. [Reference Card Format](#3-reference-card-format)
4. [Section A — User-Facing Pages](#section-a--user-facing-pages)
5. [Section B — Administration Pages](#section-b--administration-pages)
6. [Section C — Public APIs](#section-c--public-apis)
7. [Section D — JSON Data Endpoints](#section-d--json-data-endpoints)
8. [Section E — File-Serving & Export Endpoints](#section-e--file-serving--export-endpoints)
9. [Section F — Mutation Endpoints](#section-f--mutation-endpoints)
10. [Cross-Reference Tables](#10-cross-reference-tables)
11. [The File & Database Dependency Map](#11-the-file--database-dependency-map)
12. [Thesis Defense Notes](#12-thesis-defense-notes)

---

## 1. Complete Route Inventory

### By blueprint

| Blueprint | Source file | URL prefix | Routes | Guard |
|---|---|---|---|---|
| `auth` | `app/auth.py` | — | 2 | none — this *is* the gate |
| `main` | `app/routes.py` | — | 11 | `before_request` → any logged-in role |
| `admin` | `app/admin.py` | `/admin` | 47 | `before_request` → login **and** `role == 'admin'` |
| Flask `static` | built-in | `/static` | 1 | none |
| | | | **61** | |

*Counts verified during the July 29, 2026 system audit via `app.url_map`.*

### By type

| Type | Count |
|---|---|
| Rendered HTML pages | 21 |
| JSON data endpoints | 13 |
| Export / download endpoints | 14 |
| Mutation endpoints (POST) | 10 |
| Public APIs | 4 |
| Error page (handler, not a route) | 1 |

*The by-type breakdown is indicative — a route can fall into more than one
category, so the column does not sum to 61. The blueprint table above is the
authoritative count.*

### The full list, alphabetically

| Methods | Route | Endpoint |
|---|---|---|
| GET | `/` | `main.index` |
| GET | `/about` | `main.about` |
| GET | `/admin/audit` | `admin.audit_page` |
| GET | `/admin/backups` | `admin.backups_page` |
| POST | `/admin/backups/create` | `admin.backups_create` |
| GET | `/admin/backups/download/<filename>` | `admin.backups_download` |
| POST | `/admin/backups/restore` | `admin.backups_restore` |
| GET | `/admin/data-preparation` | `admin.data_preparation_page` |
| GET | `/admin/data-preparation/<key>/data` | `admin.data_preparation_data` |
| GET | `/admin/dataset-intelligence` | `admin.dataset_intelligence_page` |
| GET | `/admin/datasets` | `admin.datasets_page` |
| GET | `/admin/datasets/<key>` | `admin.dataset_view` |
| GET | `/admin/datasets/<key>/export` | `admin.dataset_export` |
| POST | `/admin/datasets/<key>/import` | `admin.dataset_import` |
| GET | `/admin/datasets/<key>/profile` | `admin.dataset_profile` |
| GET | `/admin/datasets/<key>/rejected/<filename>` | `admin.dataset_rejected` |
| POST | `/admin/datasets/<key>/rows/<int:rid>/delete` | `admin.dataset_row_delete` |
| POST | `/admin/datasets/<key>/rows/<int:rid>/edit` | `admin.dataset_row_edit` |
| POST | `/admin/datasets/<key>/rows/add` | `admin.dataset_row_add` |
| GET | `/admin/datasets/<key>/status` | `admin.dataset_status` |
| GET | `/admin/eda` | `admin.eda_page` |
| GET | `/admin/eda/<key>/data` | `admin.eda_data` |
| GET | `/admin/ml` | `admin.ml_page` |
| GET | `/admin/ml/eda-report` | `admin.ml_eda_report` |
| GET | `/admin/ml/eda/<filename>` | `admin.ml_eda_artifact` |
| GET | `/admin/ml/results/<task>` | `admin.ml_results` |
| POST | `/admin/ml/run/<task>` | `admin.ml_run` |
| GET | `/admin/ml/status` | `admin.ml_status` |
| GET | `/admin/model-understanding` | `admin.model_understanding_page` |
| GET | `/admin/model-understanding/<track>/data` | `admin.model_understanding_data` |
| GET | `/admin/model-understanding/<track>/export/<kind>` | `admin.model_understanding_export` |
| GET | `/admin/model-understanding/figure/<name>` | `admin.model_understanding_figure` |
| GET | `/admin/prediction-intelligence` | `admin.prediction_intelligence_page` |
| GET | `/admin/prediction-intelligence/<int:pid>/data` | `admin.prediction_intelligence_data` |
| GET | `/admin/prediction-intelligence/<int:pid>/export/<kind>` | `admin.prediction_intelligence_export` |
| GET | `/admin/prediction-intelligence/list` | `admin.prediction_intelligence_list` |
| GET | `/admin/research-validation` | `admin.research_validation_page` |
| GET | `/admin/research-validation/data` | `admin.research_validation_data` |
| GET | `/admin/research-validation/export/<kind>` | `admin.research_validation_export` |
| GET | `/admin/system-excellence` | `admin.system_excellence_page` |
| GET | `/admin/system-excellence/data` | `admin.system_excellence_data` |
| GET | `/admin/system-excellence/doc/<name>` | `admin.system_excellence_doc` |
| GET | `/admin/system-excellence/export/<kind>` | `admin.system_excellence_export` |
| GET | `/admin/users` | `admin.users_page` |
| POST | `/admin/users/<int:uid>/delete` | `admin.users_delete` |
| POST | `/admin/users/<int:uid>/edit` | `admin.users_edit` |
| POST | `/admin/users/<int:uid>/reset-password` | `admin.users_reset_password` |
| POST | `/admin/users/<int:uid>/toggle-status` | `admin.users_toggle_status` |
| POST | `/admin/users/add` | `admin.users_add` |
| GET | `/analytics` | `main.analytics_view` |
| GET | `/api/analytics/crop-modules` | `main.api_crop_modules` |
| GET | `/api/help` | `main.api_help` |
| POST | `/api/predict` | `main.api_predict` |
| GET | `/api/weather` | `main.api_weather` |
| GET | `/crop-intelligence` | `main.crop_intelligence` |
| GET | `/dashboard` | `main.dashboard` |
| GET | `/history` | `main.history` |
| GET, POST | `/login` | `auth.login` |
| GET | `/logout` | `auth.logout` |
| GET, POST | `/predict` | `main.predict_view` |

---

## 2. Universal Behaviours

These apply everywhere and are not repeated in each card.

### 2.1 Authentication outcomes

| Situation | HTML page | `/api/*` path | `/admin/ml/status` |
|---|---|---|---|
| Logged out | `302` → `/login?next=<path>` | `401` JSON | `401` JSON |
| Logged in as `user`, admin route | `403` (renders `403.html`) | `403` JSON | `403` |
| Logged in as `admin` | `200` | `200` | `200` |

### 2.2 Verified error status codes

Every one of these was requested against the live application:

| Request | Result |
|---|---|
| `/admin/datasets/banana` | **404** — unknown dataset key |
| `/admin/eda/banana/data` | **404** |
| `/admin/model-understanding/corn/data` | **404** — invalid track |
| `/admin/prediction-intelligence/99999/data` | **404** — no such prediction |
| `/admin/prediction-intelligence/1/export/pdf` | **404** — invalid export kind |
| `/admin/ml/results/nope` | **404** — unknown task |
| `/admin/system-excellence/doc/secret.md` | **404** — not whitelisted |
| `/admin/model-understanding/figure/x.png` | **404** — file does not exist |
| `/admin/research-validation/export/bogus` | **404** |
| `/admin/backups/download/../predictions.db` | **404** — path traversal blocked |
| `/admin/datasets/rice/rejected/nothere.csv` | **404** |
| `POST /admin/ml/run/bogus` | **302** → `/admin/ml` + flash *"Unknown task."* |

### 2.3 The path-containment pattern

Four routes serve files from disk. All apply the same two-layer defence:

```python
safe = secure_filename(name)                       # layer 1
full = os.path.join(BASE_DIR, safe)
if (os.path.dirname(os.path.abspath(full))         # layer 2
        != os.path.abspath(BASE_DIR)
        or not os.path.exists(full)):
    abort(404)
```

| Route | Extra check |
|---|---|
| `/admin/backups/download/<filename>` | — |
| `/admin/ml/eda/<filename>` | must end `.png` |
| `/admin/model-understanding/figure/<name>` | must end `.png` |
| `/admin/system-excellence/doc/<name>` | must be in a 7-file whitelist |

### 2.4 Application-wide configuration

| Setting | Value | Source |
|---|---|---|
| Secret key | `PESTDSS_SECRET_KEY` env var; if unset, a random per-process key (no literal default) | `app/__init__.py` |
| Session lifetime | 30 days (only when "Remember me" is checked) | `PERMANENT_SESSION_LIFETIME` |
| Max upload size | **16 MB** | `MAX_CONTENT_LENGTH` |
| First admin password | `PESTDSS_ADMIN_PASSWORD` env var — **no built-in default**; required only to seed the first administrator | `app/__init__.py` |
| Debug mode | `FLASK_DEBUG` env var (default on) | `wsgi.py` |

### 2.5 Jinja globals

`enumerate` and `zip` are injected into the template environment
(`app/__init__.py`), plus a context processor providing `current_user`.

---

## 3. Reference Card Format

Each page card below carries these ten fields, as requested:

| Field | Meaning |
|---|---|
| **Purpose** | What the page is for, in one sentence |
| **Inputs** | Form fields, query parameters, uploads |
| **Outputs** | What is rendered |
| **Backend processing** | The functions that run, in order |
| **Files involved** | Templates, JavaScript, engines, data files |
| **Database involved** | Which tables are read or written |
| **Common errors** | Exact messages and status codes |
| **Relationship to next page** | Where you go from here |
| **Why this page exists** | The justification |
| **When to use it** | The operational trigger |

---

# SECTION A — USER-FACING PAGES

---

## A1 · Login — `GET, POST /login`

| Field | Detail |
|---|---|
| **Purpose** | Authenticate and establish a session |
| **Inputs** | `username`, `password`, `remember` (checkbox); `?next=` query param |
| **Outputs** | Redirect to `/dashboard` or `next`; or the form redisplayed with a flash message |
| **Backend processing** | `auth.login` → `get_db()` → `SELECT … COLLATE NOCASE` → `check_password_hash` → `session.clear()` → set `user_id`/`username`/`role` → `session.permanent = remember` → `log_action('Login')` → `_safe_next()` |
| **Files involved** | `templates/login.html`, `static/js/login.js`, `app/auth.py`, `app/db.py` |
| **Database involved** | Reads `users`; **writes** `audit_log` on both success and failure |
| **Common errors** | *"Invalid username or password."* (danger) · *"This account has been deactivated. Please contact your administrator."* (warning) |
| **Relationship to next page** | `/dashboard` |
| **Why this page exists** | RBAC and audit attribution are impossible without an identity |
| **When to use it** | Session start; after logout; after a database restore |

**Implementation notes**
- `session.clear()` runs *before* the identity is set — session-fixation guard.
- `_safe_next()` rejects any target not starting with a single `/`.
- Failure branches are audited, so brute force attempts are visible.

---

## A2 · Home — `GET /`

| Field | Detail |
|---|---|
| **Purpose** | Orientation and capability overview |
| **Inputs** | none |
| **Outputs** | System Capabilities · CRISP-DM diagram · Monitored Pests — all static |
| **Backend processing** | `return render_template('index.html')` — one line |
| **Files involved** | `templates/index.html` |
| **Database involved** | none |
| **Common errors** | none possible |
| **Relationship to next page** | `/predict` |
| **Why this page exists** | A landing page so the app does not open on a form |
| **When to use it** | Rarely — skip it in a demonstration |

---

## A3 · Predict — `GET, POST /predict` ⭐

| Field | Detail |
|---|---|
| **Purpose** | Produce and log one outbreak prediction — the only page that creates one |
| **Inputs** | `crop_type`, `barangay`, `month`, `temp`, `tempmax`, `tempmin`, `humidity`, `rainfall`, `growth_stage` |
| **Outputs** | OOD banner (conditional) · Predicted Outbreak Assessment · PAGASA context · Seasonal context · Probability breakdown · Input summary |
| **Backend processing** | validate → dispatch (`rice_predict` / `predict_mango_ml` / `predict_eggplant_ml`) → `build_inference_row()` → `predict()` + `predict_proba()` ×2 → advice lookup → `_build_explanation()` → `check_inputs()` → `attach_outbreak_type()` → `_get_pagasa_advisory()` → `_save_prediction()` |
| **Files involved** | `templates/predict.html`; `src/predict.py`, `src/predict_crops.py`, `src/rule_based.py`, `src/feature_engineering.py`, `src/ood_check.py`, `src/pest_taxonomy.py`; `models/*.pkl`, `models/training_ranges.json`; `static/gis/balanga_barangays.geojson` |
| **Database involved** | **Writes 1 row to `predictions`** (13 columns) |
| **Common errors** | *"Humidity must be between 0 and 100."* · *"Max temperature must be ≥ min temperature."* · *"Rainfall must be ≥ 0 mm."* · *"Unknown crop type: X"* · *"Unknown barangay: X"* · *"Rice ML models not found. Please run run_pipeline.py first."* |
| **Relationship to next page** | `/dashboard` or `/history` |
| **Why this page exists** | It is the thesis deliverable — the DSS itself |
| **When to use it** | Every demonstration; make 2–3 predictions first |

**Implementation notes**
- **On any validation error, nothing is saved** — `result` stays `None`.
- The stored `confidence` is `result['pest_confidence']`, **not** the severity confidence.
- `predicted_by = session['username']`.
- Rule-based fallback results have `pest_confidence = None` → `NULL` in the database.

---

## A4 · Dashboard — `GET /dashboard`

| Field | Detail |
|---|---|
| **Purpose** | Operational overview of logged predictions plus model performance |
| **Inputs** | `?barangay=` · `?crop=` |
| **Outputs** | Insight strip · recent 10 · pest & severity distributions · 6-model performance table · feature importance (crop selector) · official outbreak records · PAGASA chart · barangay risk list |
| **Backend processing** | `load_evaluation()` → `load_crop_models()` → `_load_db_chart_data()` (5 SQL aggregates) → *fallback* `_load_training_chart_data()` if count is 0 → `_barangay_risk_summary()` → `_build_dashboard_insights()` → `_build_pagasa_chart_data()` → `_build_outbreak_summary()` |
| **Files involved** | `templates/dashboard.html`; `models/evaluation_results.json`, `models/crop_models_report.json`; `data/processed/features.csv` (fallback only) |
| **Database involved** | Reads `predictions` |
| **Common errors** | Empty result set → silently switches to training-data charts **with a visible banner** · Missing metric JSON → *"No evaluation reports found. Run the pipeline first."* |
| **Relationship to next page** | `/history` or `/analytics` |
| **Why this page exists** | Aggregate view; proves the models exist and perform |
| **When to use it** | First page after login; sanity check after a retrain |

---

## A5 · Trends & Forecast — `GET /analytics` ⭐

| Field | Detail |
|---|---|
| **Purpose** | Explore historical observations; demonstrate forecasting |
| **Inputs** | Six client-side filters (Crop → Type → Specific cascade, Barangay, Month, Year). **The server takes no parameters.** |
| **Outputs** | Filtered Snapshot · historical charts · heatmap · Leaflet GIS map with flood overlays · ML Risk Outlook · Linear-Regression projection · SARIMA projection · Technical Notes |
| **Backend processing** | `analytics.build_all(min_end_year=2028)` → `_build_dt_outbreak_outlook()` → `_build_executive_summary()` → `analytics.build_crop_records()` (cached) → `analytics.crop_provenance()` → `_load_gis_barangay_names()` → `_barangay_prediction_history()` → `crop_outbreaks()` |
| **Files involved** | `templates/analytics.html` (92 KB), `static/js/analytics_dashboard.js`; `src/analytics.py`, `src/pest_taxonomy.py`; all three crop CSVs; 5 GeoJSON layers |
| **Database involved** | Reads `predictions` (for the per-barangay map history only) |
| **Common errors** | `features.csv` missing → *"Processed dataset (features.csv) not found. Run run_pipeline.py first."* · Too-thin pest filter → the forecast refuses and offers *[Broaden Analysis]* |
| **Relationship to next page** | `/crop-intelligence` |
| **Why this page exists** | Delivers the descriptive-analytics and forecasting objectives |
| **When to use it** | When asked "what do the records show?" or "can it forecast?" |

**Implementation notes**
- Forecast target is **records per month**, never hectares (`analytics.py` module constant).
- Broadening requires `confirm_broaden=1` — never silent.
- Thresholds: `FORECAST_MIN_MONTHS = 24`, `FORECAST_MIN_ACTIVE = 12`.
- Month, Year and Barangay are reported as inapplicable filters with written reasons.

---

## A6 · Crop Intelligence — `GET /crop-intelligence`

| Field | Detail |
|---|---|
| **Purpose** | The historical evidence page — real government records plus the documented catalog |
| **Inputs** | none server-side; client-side crop switching |
| **Outputs** | Official record cards (hectares, action thresholds, season) · Most Active Pests/Diseases · month × class heatmap · seasonal activity · DSS answer strip · PAGASA chart — **each with a source badge** |
| **Backend processing** | `_build_outbreak_summary()` → `analytics.build_crop_records()` → `analytics.crop_provenance()` → `crop_outbreaks()` → `_build_pagasa_chart_data()`. **No model is loaded.** |
| **Files involved** | `templates/crop_intelligence.html`, `static/js/crop_intelligence.js`; `src/analytics.py`, `src/pest_taxonomy.py`; `OUTBREAK_RECORDS` in `app/routes.py` |
| **Database involved** | none |
| **Common errors** | none — degrades to empty panels if a CSV is absent |
| **Relationship to next page** | `/predict` |
| **Why this page exists** | Separates real government evidence from generated observations, **visibly** |
| **When to use it** | The moment a panelist asks "is any of this real?" |

---

## A7 · History — `GET /history`

| Field | Detail |
|---|---|
| **Purpose** | Complete, paginated log of every prediction |
| **Inputs** | `?crop=` · `?barangay=` · `?severity=` · `?page=` (20 per page) |
| **Outputs** | Statistics over the **full filtered set** (Total, Low/Moderate/High, Top Pest, Top Barangay) · table with `Predicted By` · pagination |
| **Backend processing** | Five parameterised SQL queries: `COUNT(*)`, paged `SELECT`, severity `GROUP BY`, top pest, top barangay |
| **Files involved** | `templates/history.html` |
| **Database involved** | Reads `predictions` |
| **Common errors** | `?page=999` → clamped to the last page · Empty result → *"No prediction records found."* |
| **Relationship to next page** | `/admin/prediction-intelligence` (admins only) |
| **Why this page exists** | Traceability — every prediction is recoverable and attributable |
| **When to use it** | To show persistence; to find a row worth explaining |

**Implementation note.** `Predicted By` shows `—` for rows created before the
authentication layer existed. **97 of 98 rows show `—`.**

---

## A8 · About — `GET /about`

| Field | Detail |
|---|---|
| **Purpose** | Written academic disclosure inside the application |
| **Inputs** | none |
| **Outputs** | Thesis Information · System Architecture · Engineered Features · Input–Process–Output model · Technology Stack |
| **Backend processing** | `render_template('about.html')` only |
| **Files involved** | `templates/about.html` |
| **Database involved** | none |
| **Common errors** | none |
| **Relationship to next page** | terminal |
| **Why this page exists** | Lets the system state its own methodology |
| **When to use it** | When you would rather the system answered than you |

---

## A9 · Logout — `GET /logout`

| Field | Detail |
|---|---|
| **Purpose** | End the session |
| **Inputs** | none |
| **Outputs** | Redirect to `/login` + blue flash *"You have been signed out."* |
| **Backend processing** | `log_action('Logout')` → `session.clear()` → flash → redirect |
| **Files involved** | `app/auth.py` |
| **Database involved** | **Writes** `audit_log` |
| **Common errors** | none |
| **Relationship to next page** | `/login` |
| **Why this page exists** | Explicit session termination |
| **When to use it** | End of a session; before handing the machine over |

**Note:** no confirmation step — one click signs you out.

---

## A10 · 403 — error handler (not a route)

| Field | Detail |
|---|---|
| **Purpose** | Explain an access refusal without leaking the page |
| **Inputs** | none |
| **Outputs** | Shield icon · *"403 — Access Restricted"* · explanatory text · **Back to Dashboard** button |
| **Backend processing** | `@app.errorhandler(403)` in `app/__init__.py`; content-aware — returns JSON for `/api/*` paths |
| **Files involved** | `templates/403.html` |
| **Database involved** | none |
| **When you see it** | A `user` account requesting any `/admin/*` route |

---

# SECTION B — ADMINISTRATION PAGES

---

## B1 · User Management — `GET /admin/users`

| Field | Detail |
|---|---|
| **Purpose** | Account lifecycle management |
| **Inputs** | Modal forms: `fullname`, `username`, `password` (≥ 6 chars), `role` |
| **Outputs** | Stat cards (Total / Active / Admins) · table sorted admins-first |
| **Backend processing** | `SELECT * FROM users ORDER BY role='admin' DESC, username`; mutations guarded by `_count_other_active_admins()` |
| **Files involved** | `templates/admin_users.html`, `static/js/admin_users.js`, `app/admin.py`, `app/db.py` |
| **Database involved** | Reads/**writes** `users`; **writes** `audit_log` |
| **Common errors** | *"Full name, username and password are all required."* · *"Password must be at least 6 characters long."* · *"Username 'x' is already taken."* · *"Cannot demote the last active administrator."* · *"Cannot deactivate the last active administrator."* · *"You cannot deactivate your own account."* · *"You cannot delete your own account."* |
| **Relationship to next page** | `/admin/backups` |
| **Why this page exists** | RBAC needs a management surface; self-lockout must be impossible |
| **When to use it** | System setup; onboarding; immediate revocation; password reset |

---

## B2 · Backup & Restore — `GET /admin/backups`

| Field | Detail |
|---|---|
| **Purpose** | Protect and recover `predictions.db` |
| **Inputs** | Create: none · Restore: a `.db` upload **plus** typing the literal word `RESTORE` |
| **Outputs** | Backup history table — filename, created, size KB — newest first |
| **Backend processing** | `_snapshot_db()` uses `sqlite3.Connection.backup()` · `_validate_sqlite_upload()` (magic bytes → `PRAGMA integrity_check` → `predictions` table exists) → safety snapshot → `os.replace()` → `_init_db()` |
| **Files involved** | `templates/admin_backups.html`, `static/js/admin_backups.js`; `backups/database/*.db` |
| **Database involved** | **Replaces the entire database**; writes `audit_log` |
| **Common errors** | *"Restore rejected: The uploaded file is not a SQLite database."* · *"Restore rejected: Database failed integrity check: …"* · *"Restore rejected: The database does not contain the required 'predictions' table."* · *"Please choose a database file to restore."* |
| **Relationship to next page** | `/admin/datasets` |
| **Why this page exists** | The database holds irreplaceable data |
| **When to use it** | **Before every risky operation and before your defense** |

**Implementation note.** Uses the official SQLite online-backup API, not a file
copy, so the snapshot is transactionally consistent. The upload is staged in the
same directory as the live database so the final `os.replace()` is an atomic
same-volume rename.

---

## B3 · Dataset Management — `GET /admin/datasets` ⭐

| Field | Detail |
|---|---|
| **Purpose** | The only page that can modify a training dataset |
| **Inputs** | CSV upload per dataset (`multipart/form-data`, max 16 MB) |
| **Outputs** | Four cards: record count, status badge, columns, size, modified, last-preparation summary chips, rejected-rows download |
| **Backend processing** | `ds.all_meta()` → per-key `dataset_status()` → `mlops.dataset_matches_model()` (SHA-256 comparison) |
| **Files involved** | `templates/admin_datasets.html`, `static/js/admin_datasets.js`; `app/datasets.py`, `app/dataset_validation.py`; the four CSVs; `backups/datasets/<key>/`; `data/processed/_dataset_state/<key>.json` |
| **Database involved** | Reads `model_versions.dataset_fingerprint`; writes `audit_log` |
| **Common errors** | *"Upload rejected — the CSV does not match the required column structure (missing columns: …). The existing dataset was not modified."* · *"Import rejected — no valid rows survived validation."* · *"The uploaded file is not a readable CSV (…)."* · *"The dataset file is currently in use (possibly a download in progress). Please try again."* |
| **Relationship to next page** | `/admin/dataset-intelligence` |
| **Why this page exists** | Data must be maintainable without a developer or a shell |
| **When to use it** | When new field records arrive; to correct a bad row |

### The four managed datasets

| Key | File | Columns | Rows | Track |
|---|---|---|---|---|
| `rice` | `data/processed/features.csv` | 21 | 2,153 | `rice` |
| `mango` | `data/processed/mango_training.csv` | 21 | 836 | `crops` |
| `eggplant` | `data/processed/eggplant_training.csv` | 21 | 613 | `crops` |
| `weather` | `data/raw/Weather Data.csv` | 33 | — | none |

### Status vocabulary

| Status | Trigger |
|---|---|
| `Current` | Fingerprint matches the active model's recorded hash |
| `Ready to Retrain` | Fingerprint mismatch, or an edit with no baseline |
| `Validation Failed` | The last import was rejected |
| `Ready for Analytics` | Weather-dataset equivalent of "changed" |

---

## B3b · Record Browser — `GET /admin/datasets/<key>`

| Field | Detail |
|---|---|
| **Purpose** | Browse, search and edit individual records |
| **Inputs** | `?page=` (25 per page) · `?q=` (full-text across all columns); add/edit forms use fields named `col_0` … `col_n` |
| **Outputs** | Paged table with absolute row indices · Add / Edit / Delete controls · search box |
| **Backend processing** | `ds.read_df(key)` (lossless `dtype=str`) → optional filter → slice. Mutations: lock → `_validate_and_rederive_row()` → `backup()` → mutate → `_atomic_write()` → `_invalidate_caches()` → `_mark_changed()` |
| **Files involved** | `templates/dataset_view.html`, `static/js/admin_datasets.js` |
| **Database involved** | Writes `audit_log` |
| **Common errors** | Unknown key → **404** · *"Dataset file for 'X' was not found."* · *"Record rejected — \<reason\>."* · *"Record no longer exists (it may have been modified by another administrator)."* |
| **Relationship to next page** | Back to `/admin/datasets` |
| **Why this page exists** | Single-record correction without re-uploading a whole file |
| **When to use it** | Fixing one bad value |

**Implementation note.** Rows carry their **absolute CSV index**, so edit and
delete target the correct record even while a search filter is active.

---

## B4 · Dataset Intelligence — `GET /admin/dataset-intelligence`

| Field | Detail |
|---|---|
| **Purpose** | Answer "is this dataset good enough?" with computed numbers |
| **Inputs** | Dataset chip selector; deep link `?dataset=<key>` |
| **Outputs** | 10 sections: Overview · Training Readiness · Data Quality · Completeness & Missing · Duplicate Records · Temporal & Category Coverage · Quick Statistics · Column Dictionary · Data Limitations · Recommended Actions |
| **Backend processing** | Shell renders empty; JS fetches `/admin/datasets/<key>/profile` → `dataset_profile.get_profile()` → completeness / validity / consistency / uniqueness + `dataset_dictionary.get_dictionary()` |
| **Files involved** | `templates/admin_dataset_intelligence.html`, `static/js/dataset_intelligence.js`; `app/dataset_profile.py`, `app/dataset_dictionary.py` |
| **Database involved** | none |
| **Common errors** | Missing file → `{"exists": false, "error": "Dataset file not found."}` · Unknown key → **404** |
| **Relationship to next page** | `/admin/eda` |
| **Why this page exists** | Quality must be measured from the file, not asserted |
| **When to use it** | Immediately after any import or record edit |

**Sections open by default:** Overview · Training Readiness · Data Quality · Recommended Actions
**Cache key:** file SHA-256 + the real-records file's mtime

---

## B5 · Data Understanding (EDA) — `GET /admin/eda`

*CRISP-DM Phase 2*

| Field | Detail |
|---|---|
| **Purpose** | Interactive exploratory analysis, computed live |
| **Inputs** | Dataset chip selector |
| **Outputs** | 14 sections (see below) |
| **Backend processing** | JS fetches `/admin/eda/<key>/data` → `eda_analysis.get_eda(key)` → 14 pure functions `_s1`…`_s14` |
| **Files involved** | `templates/admin_eda.html`, `static/js/eda_dashboard.js`; `app/eda_analysis.py` |
| **Database involved** | none |
| **Common errors** | Unknown key → **404** |
| **Relationship to next page** | `/admin/data-preparation` |
| **Why this page exists** | CRISP-DM requires Data Understanding as an explicit phase; §12 pre-empts the leakage question |
| **When to use it** | After Dataset Intelligence passes; before defending your data |

### The 14 sections

| # | Section | Open |
|---|---|---|
| 1 | Dataset Overview | ✓ |
| 2 | Descriptive Statistics | ✓ |
| 3 | Missing Value Analysis | |
| 4 | Duplicate Analysis | |
| 5 | Data Distribution | |
| 6 | Correlation Analysis | |
| 7 | Outlier Analysis | |
| 8 | Class Distribution | |
| 9 | Seasonal Analysis | |
| 10 | Crop-Specific Analysis | |
| 11 | Feature Relationships | |
| 12 | **Data Leakage Screening** | |
| 13 | Dataset Insights | ✓ |
| 14 | Research Limitations | |

**Behaviour note.** Selecting `weather` auto-hides sections 8, 10 and 12 — a
dataset with no target has no class distribution and no leakage risk.

---

## B6 · Data Preparation — `GET /admin/data-preparation`

*CRISP-DM Phase 3*

| Field | Detail |
|---|---|
| **Purpose** | Explain how a raw dataset becomes a model-ready training table |
| **Inputs** | Dataset chip selector |
| **Outputs** | 16 sections (see below) |
| **Backend processing** | JS fetches `/admin/data-preparation/<key>/data` → `data_preparation_analysis.get_preparation(key)`; imports the real formulas from `src/feature_engineering.py` and the real feature list from `train_model.FEATURE_COLS` |
| **Files involved** | `templates/admin_data_preparation.html`, `static/js/data_preparation_dashboard.js`; `app/data_preparation_analysis.py` |
| **Database involved** | Reads `model_versions` (lineage) |
| **Common errors** | Unknown key → **404** |
| **Relationship to next page** | `/admin/ml` — the page deep-links there |
| **Why this page exists** | Makes the pipeline auditable without reading source code |
| **When to use it** | Before retraining; when explaining feature engineering |

### The 16 sections

| # | Section | Open |
|---|---|---|
| 1 | Preparation Overview | ✓ |
| 2 | CRISP-DM Preparation Pipeline | |
| 3 | Raw vs Prepared | |
| 4 | Cleaning Actions | |
| 5 | Missing-Value Strategy | |
| 6 | Duplicate Handling | |
| 7 | Data-Type Conversion | |
| 8 | Feature Engineering Registry | |
| 9 | Feature Selection & Exclusion | |
| 10 | Target Variable Construction | |
| 11 | Encoding & Scaling | |
| 12 | Prepared Dataset Preview | |
| 13 | **Readiness Assessment** | ✓ |
| 14 | Warnings & Limitations | |
| 15 | Data Lineage & Reproducibility | |
| 16 | Research Summary | ✓ |

**Key constants:** `MIN_TRAIN_ROWS = 100` · `SMALL_N = 300` ·
`POST_OUTCOME_COL = 'Area_Affected'`
**Cache key:** dataset fingerprints + active model versions

---

## B7 · ML Management — `GET /admin/ml` ⭐

| Field | Detail |
|---|---|
| **Purpose** | Execute the pipeline, monitor live, version the output |
| **Inputs** | One of six task names via `POST /admin/ml/run/<task>` |
| **Outputs** | Run Console (live) · Run Results · 6-model metrics table · Training Readiness · six task cards · Model Version History |
| **Backend processing** | `mlops.start_task()` → lock → log file → rollback snapshot → pre-run output backup → `subprocess.Popen` → exit code → `_verify_outputs()` → `_archive_version()` **or** `_rollback()` → `_clear_prediction_caches()` → audit |
| **Files involved** | `templates/admin_ml.html`, `static/js/admin_ml.js`; `app/mlops.py`, `scripts/run_admin_task.py`, `src/*.py`, `eda.py`; `logs/ml/*.log`, `backups/ml_runs/`, `models/versions/`, `models/*.pkl`, `models/*.json` |
| **Database involved** | **Writes** `model_versions`; **writes** `audit_log` (2 rows per run) |
| **Common errors** | *"Another operation (\<label\>) is still running. Please wait for it to finish."* · *"Unknown task."* (302) · *"exit code N — see log \<file\>"* · *"output verification failed: \<problem\>"* · *"trained OK but version archive failed: \<error\>"* |
| **Relationship to next page** | `/admin/model-understanding` |
| **Why this page exists** | Retraining must be possible from the UI, safely and auditably, without duplicating training logic |
| **When to use it** | Only when a dataset shows **Ready to Retrain** |

### The six tasks

| Key | Label | Script | Warning |
|---|---|---|---|
| `eda` | Run Exploratory Data Analysis | `eda.py` | none |
| `preprocess` | Run Data Preprocessing | `src/data_preprocessing.py` | none |
| `features` | Run Feature Engineering | `src/feature_engineering.py` | ⚠️ overwrites the Rice dataset |
| `train_rice` | Train Rice Model (Decision Tree) | `train_model.py` + `evaluate_model.py` | ⚠️ replaces production models |
| `train_crops` | Train Mango & Eggplant Models (Random Forest) | `src/train_crop_rf.py` | ⚠️ replaces production models |
| `evaluate` | Evaluate Rice Models | `src/evaluate_model.py` | none |

**Not exposed:** `src/build_pest_dataset.py` and `src/build_crop_datasets.py` —
the synthetic generators are deliberately unreachable from the browser.

---

## B8 · Model Understanding — `GET /admin/model-understanding`

*CRISP-DM Phase 4*

| Field | Detail |
|---|---|
| **Purpose** | Explain each trained model; never trains or loads a `.pkl` |
| **Inputs** | Track selector: `rice` / `mango` / `eggplant` |
| **Outputs** | 16 sections (see below) |
| **Backend processing** | JS fetches `/admin/model-understanding/<track>/data` → `model_analysis.get_model_understanding(track)`. **Reads** the metric reports; **derives** only per-class metrics from stored confusion matrices, training duration from paired audit rows, and file sizes |
| **Files involved** | `templates/admin_model_understanding.html`, `static/js/model_understanding_dashboard.js`; `app/model_analysis.py`; `models/*.json`; `comparison_output/*.png` |
| **Database involved** | Reads `model_versions`, `audit_log` |
| **Common errors** | Invalid track → **404** · invalid export kind → **404** · non-PNG or traversal on `/figure/` → **404** |
| **Relationship to next page** | `/admin/prediction-intelligence` |
| **Why this page exists** | Panelists ask "why this algorithm / is it overfitting?" — the system answers with stored evidence |
| **When to use it** | After every retrain; while rehearsing your defense |

### The 16 sections

| # | Section | Open |
|---|---|---|
| 1 | Model Overview | ✓ |
| 2 | Why This Algorithm? | |
| 3 | Training Configuration | |
| 4 | Model Pipeline | |
| 5 | Feature Importance | |
| 6 | Confusion Matrix | |
| 7 | **Model Performance** | ✓ |
| 8 | Cross-Validation | |
| 9 | **Overfitting Analysis** | |
| 10 | Model Comparison | |
| 11 | Model Version History | |
| 12 | Training History | |
| 13 | Model Limitations | |
| 14 | **Research Insights** | ✓ |
| 15 | Export | |
| 16 | Help Panel | |

**Cache key:** active version labels + primary model-file mtimes

---

## B9 · Prediction Intelligence — `GET /admin/prediction-intelligence`

*CRISP-DM Phase 5*

| Field | Detail |
|---|---|
| **Purpose** | Answer "why did the model predict this?" for a stored prediction |
| **Inputs** | Prediction id via a searchable selector (`?q=` searches crop, pest, barangay; limit 200) |
| **Outputs** | 10 sections (see below) |
| **Backend processing** | JS fetches `/admin/prediction-intelligence/<pid>/data` → `prediction_analysis.get_prediction_intelligence(pid)`. Reuses `predict._build_explanation`, `predict._get_pest_advice`, `rule_based` advice dicts; stored feature importances; normalised nearest-neighbour over the prepared CSV. **No `.pkl` load, no `model.predict`** |
| **Files involved** | `templates/admin_prediction_intelligence.html`, `static/js/prediction_intelligence_dashboard.js`; `app/prediction_analysis.py`; `src/predict.py`, `src/rule_based.py`; `models/training_ranges.json`; the three crop CSVs |
| **Database involved** | Reads `predictions` |
| **Common errors** | Nonexistent id → **404** · invalid export kind → **404** · `NULL` confidence → band shows *"Unknown"* |
| **Relationship to next page** | `/admin/research-validation` |
| **Why this page exists** | Explainability is a stated objective; this delivers it without inventing SHAP/LIME |
| **When to use it** | When asked "can you explain one specific prediction?" |

### The 10 sections

| # | Section | Open |
|---|---|---|
| 1 | Prediction Summary | ✓ |
| 2 | Prediction Explanation | ✓ |
| 3 | Feature Contribution | |
| 4 | Prediction Confidence | |
| 5 | Similar Historical Records | |
| 6 | **Decision Support** | ✓ |
| 7 | Prediction Reliability | |
| 8 | Prediction Lineage | |
| 9 | Research Notes | |
| 10 | Export | |

**Nearest-neighbour features:** `temp`, `tempmax`, `tempmin`, `humidity`,
`rainfall`, `Month`, `growth_stage_enc` — normalised by standard deviation,
Euclidean distance, top 8, with an agreement ratio.
**Cache key:** prediction id + dataset fingerprints + active versions

---

## B10 · Research Validation & Reporting — `GET /admin/research-validation`

*CRISP-DM Phase 6*

| Field | Detail |
|---|---|
| **Purpose** | Compose all phases into one research-validation report |
| **Inputs** | none |
| **Outputs** | 10 sections (see below) |
| **Backend processing** | `research_analysis.get_research_report()` — a pure aggregator calling `dataset_profile` ×4, `data_preparation_analysis` ×3, `model_analysis` ×3, `mlops`. **Adds no new computation** |
| **Files involved** | `templates/admin_research_validation.html`, `static/js/research_validation_dashboard.js`; `app/research_analysis.py` |
| **Database involved** | Reads `predictions` (count + average confidence), `model_versions`, `audit_log` |
| **Common errors** | Invalid export kind → **404** |
| **Relationship to next page** | `/admin/system-excellence` |
| **Why this page exists** | Closes the CRISP-DM cycle; gives the panel a single defensible view |
| **When to use it** | The centrepiece of your defense |

### The 10 sections

| # | Section | Open |
|---|---|---|
| 1 | Research Overview | ✓ |
| 2 | Dataset Provenance | |
| 3 | Experiment History | |
| 4 | Model Comparison | |
| 5 | Research Reproducibility | |
| 6 | **Research Validation** | ✓ |
| 7 | Research Limitations | |
| 8 | Research Contributions | |
| 9 | Research Reports | |
| 10 | **Thesis Defense Summary** | ✓ |

**Live result: 100 % (6/6) — "Validated — defence-ready."**
**Cache key:** all dataset fingerprints + active versions + prediction count

---

## B11 · System Excellence & Deployment Readiness — `GET /admin/system-excellence`

*Phase 7 — engineering*

| Field | Detail |
|---|---|
| **Purpose** | Verify the whole platform is healthy and deployment-ready |
| **Inputs** | "Refresh diagnostics" button |
| **Outputs** | 10 sections (see below) |
| **Backend processing** | `system_health.get_system_report()` — file existence/size checks, `PRAGMA integrity_check`, row counts, storage sums, a read-only dataset load-timing proxy, plus reuse of the Phase 2–6 engines. **Computed live on every request** |
| **Files involved** | `templates/admin_system_excellence.html`, `static/js/system_excellence_dashboard.js`; `app/system_health.py`; 7 whitelisted root `.md` documents |
| **Database involved** | Reads `users`, `audit_log`, `model_versions`, `predictions` |
| **Common errors** | Non-whitelisted doc name → **404** · invalid export kind → **404** |
| **Relationship to next page** | `/admin/audit` |
| **Why this page exists** | Turns "it works on my machine" into an auditable checklist |
| **When to use it** | Final pre-defense check |

### The 10 sections and live results

| # | Section | Open | Live result |
|---|---|---|---|
| 1 | System Health Overview | ✓ | Healthy |
| 2 | Performance Dashboard | | latency **not instrumented** (disclosed) |
| 3 | Data Integrity | | **24/24 Passed** |
| 4 | System Diagnostics | | **8/8 Passed** |
| 5 | Deployment Readiness | ✓ | **100 % (7/7)** |
| 6 | Documentation Center | | 7 whitelisted docs |
| 7 | Maintenance Center | | ⚠️ contains one **stale** Known Issue |
| 8 | System Metrics | | storage 302.1 MB |
| 9 | Thesis Defense Mode | | composed from Research Validation |
| 10 | Final Release Checklist | ✓ | **100 % (9/9) — RC1 Ready for defence** |

---

## B12 · Audit Log — `GET /admin/audit`

| Field | Detail |
|---|---|
| **Purpose** | Immutable record of who did what, when, with what outcome |
| **Inputs** | `?action=` · `?user=` · `?status=` · `?page=` (30 per page) |
| **Outputs** | Table: Timestamp · Username · Action · Target · Status · Details. Filter options come from `SELECT DISTINCT` |
| **Backend processing** | Parameterised `COUNT` + paged `SELECT` + two `DISTINCT` queries |
| **Files involved** | `templates/admin_audit.html`; writer is `db.log_action()` |
| **Database involved** | Reads `audit_log` (321 rows (as verified during the July 29, 2026 system audit)) |
| **Common errors** | `?page=999` → clamped |
| **Relationship to next page** | terminal — ongoing reference |
| **Why this page exists** | Accountability; proves ML runs and dataset changes actually happened |
| **When to use it** | To prove a training run occurred; to investigate failed logins |

**Limitations:** append-only in practice but **not cryptographically
tamper-proof**; no delete path in the UI; no retention policy; no export.

---

# SECTION C — PUBLIC APIs

---

## C1 · `POST /api/predict`

| Field | Detail |
|---|---|
| **Purpose** | Programmatic single prediction |
| **Inputs (JSON)** | `crop_type` (default `Rice`) · `barangay` (default `Central`) · `month` · `temp` · `humidity` · `growth_stage` · `rainfall` (**required**) · `tempmax` / `tempmin` (default `temp ± 4`) |
| **Outputs** | `{"status": "success", "result": {…}}` — the same dict the page renders, plus taxonomy labels |
| **Backend processing** | Identical dispatch to `/predict`: `rice_predict` / `predict_mango_ml` / `predict_eggplant_ml` → `attach_outbreak_type()` → `_get_pagasa_advisory()` |
| **Files involved** | `src/predict.py`, `src/predict_crops.py`, `src/pest_taxonomy.py`, `models/*.pkl` |
| **Database involved** | **NONE — it does not save.** There is no `_save_prediction()` call |
| **Common errors** | Missing key → `400 {"status":"error","message":"'rainfall'"}` (**verified**) · Unsupported crop → `400` with a named message · Logged out → `401` |
| **Why this endpoint exists** | Allows integration and scripted testing without a browser |
| **When to use it** | Automated testing; a future mobile or SMS client |

> ⚠️ **The single most important difference from `/predict`: this endpoint is
> read-only.** It never writes to `predictions`. Do not claim otherwise.

---

## C2 · `GET /api/analytics/crop-modules`

| Field | Detail |
|---|---|
| **Purpose** | Per-crop forecast + ML risk outlook for the Analytics page |
| **Inputs** | `?crop=` · `?pest=` · `?month=` · `?year=` · `?barangay=` · `?confirm_broaden=` |
| **Outputs** | `{status, crop, forecast: {lr_forecast, sarima_forecast, scope, meta, provenance}, risk_outlook: {…}}` |
| **Backend processing** | `analytics.build_forecast_modules()` + `_build_risk_outlook(crop)` — the latter feeds monthly climatological means into the **existing trained models** |
| **Files involved** | `src/analytics.py`, `app/routes.py`, `models/*.pkl` |
| **Database involved** | **NONE.** The docstring states: *"Does not write to the database."* |
| **Common errors** | Unknown crop → silently falls back to `Rice` · Exceptions → `400` JSON · Logged out → `401` |
| **Why this endpoint exists** | Lets the Analytics filters drive the forecast without retraining or a page reload |
| **When to use it** | Automatically, whenever Analytics filters change |

---

# SECTION D — JSON DATA ENDPOINTS

All are admin-only. All are read-only. None writes an audit row.

| Route | Returns | Cache key |
|---|---|---|
| `/admin/datasets/<key>/status` | status, records, modified, rejected file, last summary | live |
| `/admin/datasets/<key>/profile` | Dataset Intelligence payload (profile, quality, coverage, statistics, dictionary) | file SHA-256 + real-records mtime |
| `/admin/eda/<key>/data` | 14 EDA sections | dataset fingerprints |
| `/admin/data-preparation/<key>/data` | 16 preparation sections | fingerprints + active versions |
| `/admin/model-understanding/<track>/data` | 16 model sections | active versions + model-file mtimes |
| `/admin/prediction-intelligence/list` | selector list (≤ 200, `?q=` search) | live |
| `/admin/prediction-intelligence/<pid>/data` | 10 prediction sections | pid + fingerprints + versions |
| `/admin/research-validation/data` | 10 research sections | fingerprints + versions + prediction count |
| `/admin/system-excellence/data` | 10 health sections | **live every request** |
| `/admin/ml/status` | running, task, phase, `started_ts`, last result, **400-line log tail**, readiness | live (polled every 1 s) |
| `/admin/ml/results/<task>` | real artifacts: charts, row counts, new columns, metrics report, versions | live |

**Design note.** System Excellence is deliberately **not** cached — a health
dashboard must be fresh. The heavy sub-engines it calls are themselves
fingerprint-cached, so the cost is bounded.

---

# SECTION E — FILE-SERVING & EXPORT ENDPOINTS

## E1 · File-serving (4 routes)

| Route | Serves from | Guards | Audit row |
|---|---|---|---|
| `/admin/backups/download/<filename>` | `backups/database/` | `secure_filename` + containment | ✓ `Database Backup Download` |
| `/admin/datasets/<key>/export` | the dataset file | key validity + existence | ✓ `CSV Export` |
| `/admin/datasets/<key>/rejected/<filename>` | `backups/datasets/<key>/` | containment | ✓ `Rejected Rows Download` |
| `/admin/ml/eda/<filename>` | `eda_output/` | `.png` suffix + containment | — |
| `/admin/model-understanding/figure/<name>` | `comparison_output/` | `.png` suffix + containment | — |
| `/admin/system-excellence/doc/<name>` | project root | **7-file whitelist** + containment | — |
| `/admin/ml/eda-report` | `EDA_REPORT.md` | `?download=1` toggles attachment | — |

## E2 · Export endpoints (14 routes)

Every export generates its text **from an already-computed payload**. No model
is re-run. Each writes exactly one audit row.

| Module | Kinds | Route pattern |
|---|---|---|
| Model Understanding | `summary`, `evaluation`, `training`, `metrics_csv` | `/admin/model-understanding/<track>/export/<kind>` (× 3 tracks) |
| Prediction Intelligence | `report`, `csv` | `/admin/prediction-intelligence/<pid>/export/<kind>` |
| Research Validation | `research_summary`, `dataset_summary`, `model_summary`, `validation_summary`, `prediction_summary`, `experiment_history`, `thesis_defense` | `/admin/research-validation/export/<kind>` |
| System Excellence | `release_report`, `health_csv` | `/admin/system-excellence/export/<kind>` |

**Implementation note.** All four export handlers follow the same pattern: build
the text → `log_action(...)` → write to `tempfile.gettempdir()` → `send_file(...,
as_attachment=True, max_age=0)`. An invalid `kind` returns **404** before any
work is done.

---

# SECTION F — MUTATION ENDPOINTS

Ten POST routes. These are the **only** routes that change state.

| Route | Function | Writes | Audit action |
|---|---|---|---|
| `POST /login` | `auth.login` | session | `Login` (Success or Failed) |
| `POST /predict` | `main.predict_view` | 1 row in `predictions` | — |
| `POST /admin/users/add` | `users_add` | `users` | `User Add` |
| `POST /admin/users/<uid>/edit` | `users_edit` | `users` | `User Edit` |
| `POST /admin/users/<uid>/reset-password` | `users_reset_password` | `users` | `User Password Reset` |
| `POST /admin/users/<uid>/toggle-status` | `users_toggle_status` | `users` | `User Activate` / `User Deactivate` |
| `POST /admin/users/<uid>/delete` | `users_delete` | `users` | `User Delete` |
| `POST /admin/datasets/<key>/import` | `dataset_import` | CSV + backup + state | `CSV Import` |
| `POST /admin/datasets/<key>/rows/add` | `dataset_row_add` | CSV + backup | `Dataset Record Add` |
| `POST /admin/datasets/<key>/rows/<rid>/edit` | `dataset_row_edit` | CSV + backup | `Dataset Record Edit` |
| `POST /admin/datasets/<key>/rows/<rid>/delete` | `dataset_row_delete` | CSV + backup | `Dataset Record Delete` |
| `POST /admin/backups/create` | `backups_create` | `.db` snapshot | `Database Backup` |
| `POST /admin/backups/restore` | `backups_restore` | **replaces the database** | `Database Restore` |
| `POST /admin/ml/run/<task>` | `ml_run` | models, JSONs, `model_versions` | `ML Task Start` + `ML Task Finish` |

*(`/logout` is a GET but also clears the session and writes an audit row.)*

---

## 10. Cross-Reference Tables

### 10.1 Which page reads which database table

| Table | Read by | Written by |
|---|---|---|
| `predictions` | Dashboard · History · Analytics (map) · Prediction Intelligence · Research Validation · System Excellence | **Predict** only |
| `users` | Login · every request (`load_logged_in_user`) · User Management · System Excellence | **User Management** · `_init_db()` seeding |
| `audit_log` | Audit Log · Model Understanding (training duration) · System Excellence | **Almost every action** via `log_action()` |
| `model_versions` | ML Management · Dataset Management (status) · Model Understanding · Data Preparation · Research Validation · System Excellence | **ML Management** only |

### 10.2 Which page reads which file

| File | Read by |
|---|---|
| `data/processed/features.csv` | Analytics · Dashboard (fallback) · Dataset Management · Dataset Intelligence · EDA · Data Preparation · Prediction Intelligence |
| `data/processed/mango_training.csv` | same set (mango) |
| `data/processed/eggplant_training.csv` | same set (eggplant) |
| `data/raw/Weather Data.csv` | Dataset Management · Dataset Intelligence · EDA · Data Preparation · `analytics._weather_file_humidity()` |
| `models/evaluation_results.json` | Dashboard · ML Management · Model Understanding · System Excellence |
| `models/crop_models_report.json` | Dashboard · ML Management · Model Understanding · System Excellence |
| `models/training_ranges.json` | Predict (OOD) · Prediction Intelligence · System Excellence |
| `models/model_comparison.json` | Model Understanding (Rice comparison) |
| `models/rf_params.json` | Model Understanding (RF hyperparameters) |
| `static/gis/balanga_barangays.geojson` | Predict · History · Analytics (`get_barangays()`) |
| `static/gis/flood_*.geojson` | Analytics map overlays |

### 10.3 Cache invalidation triggers

| Action | Invalidates |
|---|---|
| Dataset import or row edit | `analytics._crop_records_cache`, `_crop_provenance_cache`, `_weather_hum_cache`, `predict_crops._CACHE` — via `datasets._invalidate_caches()`; plus every fingerprint-keyed engine cache |
| ML task completion | the same set — via `mlops._clear_prediction_caches()` |
| Model retrain | every engine keyed on active versions (Data Preparation, Model Understanding, Prediction Intelligence, Research Validation) |
| New prediction | Research Validation (keyed partly on prediction count) |

---

## 11. The File & Database Dependency Map

```
                  ┌──────────────── predictions.db ────────────────┐
                  │ predictions │ users │ audit_log │ model_versions │
                  └───────┬──────────┬────────┬─────────────┬──────┘
   WRITES:                │          │        │             │
     POST /predict ───────┘          │        │             │
     /admin/users/* ─────────────────┘        │             │
     (nearly everything) ─────────────────────┘             │
     POST /admin/ml/run/<task> ─────────────────────────────┘
     POST /admin/backups/restore ── replaces the whole file

                  ┌──────────── data/ (managed CSVs) ────────────┐
   WRITES:        │ features.csv · mango_training · eggplant_    │
     Dataset Mgmt │ training · Weather Data.csv                  │
     (import / add / edit / delete)                              │
     ML Mgmt (preprocess, features tasks)                        │
                  └──────────────────┬──────────────────────────┘
                                     │ trained by
                  ┌──────────────────▼──────────────────────────┐
   WRITES:        │ models/*.pkl  +  models/*.json              │
     ML Mgmt      │ (train_rice · train_crops · evaluate ·       │
                  │  features → encoder artifacts)               │
                  └──────────────────┬──────────────────────────┘
                                     │ consumed by
              POST /predict · POST /api/predict · Analytics ML Outlook
```

**Nine of the thirteen admin pages touch none of these boxes.** That is the
sentence to lead with when asked about system integrity.

---

## 12. Thesis Defense Notes

### 12.1 Facts worth memorising from this reference

| Fact | Value |
|---|---|
| Total routes | **58** |
| Admin routes | **46 of 58** |
| Rendered pages | **21** |
| Pages that can write | **4** (Dataset Management, ML Management, User Management, Backup & Restore) |
| Mutation endpoints | **14** (including login and logout) |
| Export endpoints | **14** |
| Path-hardened file routes | **6** |
| Whitelisted documents | **7** |
| `/api/predict` writes to the database | **No** |

### 12.2 Questions this reference answers instantly

**Q: "How many pages can modify your data?"**
> Four. Dataset Management writes the CSVs, ML Management writes the models and
> version registry, User Management writes the users table, and Backup & Restore
> replaces the database. Every other admin page is read-only, and each engine's
> docstring states that guarantee explicitly.

**Q: "Does your API save predictions?"**
> No, and that is deliberate. `POST /api/predict` runs the identical dispatch
> logic but never calls `_save_prediction`. It is a read-only inference endpoint
> for integration and testing; the web form is the only path that creates a
> record.

**Q: "How do you prevent path traversal on your file downloads?"**
> Two layers on every file-serving route: Werkzeug's `secure_filename`, then an
> explicit containment check comparing the resolved directory against the
> intended one. Some routes add a suffix check, and the documentation route adds a
> seven-file whitelist. I tested `../` traversal against every one of them and got
> 404 each time.

**Q: "What happens if someone requests an invalid resource?"**
> Everything invalid returns 404 before any work is done — unknown dataset keys,
> invalid model tracks, nonexistent prediction ids, unknown export kinds,
> non-whitelisted documents. I have a verified table of twelve such cases.

**Q: "How does the system avoid showing stale analysis?"**
> Every analysis engine computes a cache signature from the dataset SHA-256
> fingerprints plus the active model versions, and where relevant the prediction
> count. Any import, edit, retrain or new prediction changes that signature and
> the cache invalidates itself. There is no manual cache-busting anywhere. The one
> deliberate exception is System Excellence, which recomputes live because a
> health dashboard must be fresh.

### 12.3 How to use this reference during the defense

- Keep it open on a second screen. When a panelist names a page, you have its
  purpose, backend, files, database tables and error messages in one card.
- The **Cross-Reference Tables** (Section 10) answer "what happens if I change
  X?" questions instantly.
- The **Dependency Map** (Section 11) is the single diagram to sketch on a
  whiteboard if asked how the system fits together.

---

## Part 4 Checklist

Confirm you can locate, within ten seconds:

- [ ] Any route's endpoint name and HTTP methods
- [ ] Which pages write to which database table
- [ ] Which file a given page reads
- [ ] The exact error message for a schema-mismatch import
- [ ] The cache key for any analysis engine
- [ ] Which endpoints return 404 and why
- [ ] The difference between `/predict` and `/api/predict`
- [ ] The four pages that can write anything
- [ ] The six path-hardened file routes
- [ ] The 14 export endpoints and their `kind` values

---

*Part 4 of 13 — PestDSS Developer Training Guide*
*Next: `05_Backend_Architecture.md` — internals: blueprints, engines, the ML
pipeline, caching, shared components and the design system.*
