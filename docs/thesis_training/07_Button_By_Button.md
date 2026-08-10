# Part 7 — Button by Button

> **PestDSS Developer Training Guide — Part 7 of 13**
> Every interactive control in the system: what it does, which route it calls,
> which backend function executes, what changes, what gets saved, and — just as
> importantly — **what does NOT change**. Verified against the running
> application on **2026-07-23**.

---

## Table of Contents

1. [How to Read This Document](#1-how-to-read-this-document)
2. [Button Census](#2-button-census)
3. [Global Controls](#3-global-controls-every-page)
4. [Authentication](#4-authentication)
5. [User-Facing Page Buttons](#5-user-facing-page-buttons)
6. [Administration Buttons](#6-administration-buttons)
7. [The Master Button Table](#7-the-master-button-table)
8. [What Does NOT Change](#8-what-does-not-change)
9. [Danger Ranking](#9-danger-ranking)
10. [Client-Side vs Server-Side](#10-client-side-vs-server-side)
11. [Thesis Defense Notes](#11-thesis-defense-notes)

---

## 1. How to Read This Document

Every button entry carries six fields:

| Field | Meaning |
|---|---|
| **What it does** | The user-visible effect, in one sentence |
| **Route** | The HTTP method and URL, or "client-side only" |
| **Backend function** | The Python function that executes |
| **What changes** | Files, database rows, in-memory state |
| **What gets saved** | Persisted artifacts, with names |
| **What does NOT change** | Explicit non-effects — the most important field for a defense |

---

## 2. Button Census

| Category | Count | Writes anything? |
|---|---|---|
| Global controls (navbar, help, language) | 5 | No |
| Authentication | 3 | Session + audit |
| User page controls | 13 | **1 writes** (Predict) |
| Administration controls | 41 | **13 write** |
| **Total interactive controls** | **62** | **14 write** |

**The headline number: of 62 controls, only 14 change persistent state.**

Of those 14, exactly **4** touch machine-learning artifacts or training data.

---

## 3. Global Controls (Every Page)

### 3.1 Navigation links (7 items)

| What it does | Navigates to a DSS page |
|---|---|
| **Route** | `GET /`, `/predict`, `/crop-intelligence`, `/dashboard`, `/analytics`, `/history`, `/about` |
| **Backend function** | The corresponding `main.*` view |
| **What changes** | Nothing |
| **What gets saved** | Nothing |
| **What does NOT change** | No data, no model, no session state |

The active link is highlighted by comparing `request.endpoint` in `base.html`.

### 3.2 Administration dropdown (13 items, admins only)

| What it does | Opens the admin menu, grouped into Data / Models / Predictions / Research / System |
|---|---|
| **Route** | Various `admin.*` pages |
| **Rendered when** | `{% if current_user.role == 'admin' %}` |
| **What does NOT change** | Nothing — the menu is cosmetic. Removing the `{% if %}` would not grant access; the blueprint `before_request` guard does the real work. |

### 3.3 Help button

| What it does | Opens the onboarding modal with a 5-step walkthrough |
|---|---|
| **Route** | Client-side only (`data-bs-toggle="modal"`) |
| **Backend function** | None |
| **What changes** | Nothing |
| **What gets saved** | Nothing |

### 3.4 "Do Not Show Again"

| What it does | Suppresses the onboarding modal on future visits |
|---|---|
| **Route** | Client-side only |
| **Backend function** | None — `static/js/main.js` |
| **What changes** | A `localStorage` key in **your browser** |
| **What gets saved** | Nothing server-side |
| **What does NOT change** | No database row, no user preference record. Clearing browser data resets it. |

### 3.5 EN / FIL language toggle

| What it does | Swaps every translatable string on the page |
|---|---|
| **Route** | Client-side only |
| **Backend function** | `applyLanguage(lang)` in `static/js/main.js` |
| **What changes** | `innerHTML` of `[data-i18n]` elements, placeholders of `[data-i18n-ph]`, severity/season words, and Python-generated advice via `[data-i18n-dynamic]` |
| **What gets saved** | The preference persists in the browser |
| **What does NOT change** | **No server round-trip, no page reload, no database write.** This is a JavaScript dictionary, not server-side internationalisation. A missing Filipino key leaves the English text in place. |

### 3.6 Section collapse / expand (all admin modules)

| What it does | Opens or closes an analysis section |
|---|---|
| **Route** | Client-side only (Bootstrap collapse) |
| **Backend function** | `ui_common.js` listens for `shown.bs.collapse` / `hidden.bs.collapse` |
| **What changes** | The state is remembered in `sessionStorage` under `'p8-collapse:' + location.pathname`; any Chart.js canvas revealed is resized |
| **What does NOT change** | No data is fetched — the JSON payload was already loaded when the page opened |

---

## 4. Authentication

### 4.1 **Sign In**

| Field | Detail |
|---|---|
| **What it does** | Authenticates and starts a session |
| **Route** | `POST /login` |
| **Backend function** | `auth.login` |
| **What changes** | On success: `session['user_id']`, `['username']`, `['role']` are set after `session.clear()` |
| **What gets saved** | **One `audit_log` row — on success AND on failure** |
| **What does NOT change** | No user record is modified. A failed login changes nothing except the audit trail. |

Three outcomes:

| Outcome | Audit row | Flash |
|---|---|---|
| Wrong credentials | `Login / Failed / "Invalid username or password"` | red |
| Account inactive | `Login / Failed / "Account inactive"` | orange |
| Success | `Login / Success` | green |

### 4.2 **Show / hide password** (eye icon)

| Field | Detail |
|---|---|
| **What it does** | Toggles the password field between `type="password"` and `type="text"` |
| **Route** | Client-side only |
| **Backend function** | `static/js/login.js` |
| **What changes** | Nothing beyond the DOM |

### 4.3 **Logout**

| Field | Detail |
|---|---|
| **What it does** | Ends the session immediately |
| **Route** | `GET /logout` |
| **Backend function** | `auth.logout` |
| **What changes** | `session.clear()` |
| **What gets saved** | One `audit_log` row (`Logout`) |
| **What does NOT change** | No user record, no predictions. **There is no confirmation step.** |

---

## 5. User-Facing Page Buttons

---

### 5.1 Predict page

#### ⭐ **Predict Outbreak** — the most important button in the system

| Field | Detail |
|---|---|
| **What it does** | Runs the model and logs the result |
| **Route** | `POST /predict` |
| **Backend function** | `main.predict_view` → `predict.predict()` **or** `predict_crops.predict_mango_ml()` **or** `predict_crops.predict_eggplant_ml()` → `attach_outbreak_type()` → `_save_prediction()` |
| **What changes** | **One row inserted into `predictions`** |
| **What gets saved** | `crop_type`, `barangay`, `month`, `temp`, `tempmax`, `tempmin`, `humidity`, `rainfall`, `growth_stage`, `predicted_pest`, `severity`, `confidence`, `predicted_by`, `created_at` |
| **What does NOT change** | **No model is retrained. No dataset is touched. No `.pkl` is written.** The model is loaded read-only from disk (and cached in memory for the crops). No audit row is written — predictions are their own first-class table. |

**Three important storage details:**

1. The saved `confidence` is `result['pest_confidence']` — **not** the severity
   confidence. Both are displayed on screen; only one is stored.
2. `predicted_by` is `session['username']`.
3. If the prediction came from the **rule-based fallback**, `pest_confidence` is
   `None`, so `confidence` is stored as `NULL`. **14 of the 98 existing rows are
   like this.**

**On any validation error, nothing at all is saved.** `result` stays `None`, the
form redisplays with the message, and no row is inserted.

#### **Crop dropdown change**

| Field | Detail |
|---|---|
| **What it does** | Repopulates the Growth Stage dropdown for the selected crop |
| **Route** | Client-side only |
| **Backend function** | Inline JS reading the `GROWTH_STAGES_BY_CROP` JSON passed by the route |
| **What changes** | The DOM options only |
| **What does NOT change** | Nothing is fetched or saved |

---

### 5.2 Dashboard

#### **Apply Filters**

| Field | Detail |
|---|---|
| **What it does** | Re-renders the dashboard for one barangay and/or one crop |
| **Route** | `GET /dashboard?barangay=<x>&crop=<y>` |
| **Backend function** | `main.dashboard` → `_load_db_chart_data(barangay, crop)` |
| **What changes** | Nothing persistent — a fresh page render |
| **What gets saved** | Nothing |
| **What does NOT change** | No filter preference is stored. Reload the page without the query string and it resets. |

**Edge behaviour worth knowing.** If the filtered count is **0**, the route falls
back to `_load_training_chart_data()` and charts `features.csv` instead, setting
`using_training_data = True`. The page shows a banner saying so. **That is honest
degradation, not a silent substitution.**

#### **Clear** (filters)

| Route | `GET /dashboard` with no query string |
|---|---|
| **What changes** | Nothing |

#### **Feature-importance crop selector** (Rice / Mango / Eggplant)

| Field | Detail |
|---|---|
| **What it does** | Switches the feature-importance chart between crops |
| **Route** | Client-side only |
| **What changes** | The chart re-renders from `fi_by_crop`, already passed by the route |
| **What does NOT change** | No fetch, no recomputation — all three sets were sent with the page |

#### **New Prediction** / **View Crop Intelligence**

Plain navigation links. Nothing changes.

---

### 5.3 Trends & Forecast (`/analytics`)

**Everything on this page is client-side except one API call.**

#### **Apply Filters**

| Field | Detail |
|---|---|
| **What it does** | Recomputes every chart, tile and map layer from the filtered record set |
| **Route** | **Client-side only** — the records were embedded in the page as a JSON data island |
| **Backend function** | `static/js/analytics_dashboard.js` → `render()` |
| **What changes** | The DOM only |
| **What does NOT change** | **No server request, no database query, no saved filter state** |

**One exception:** the **Machine Learning Outlook** panel does call the server —
`GET /api/analytics/crop-modules?crop=<crop>&…`. That endpoint runs the existing
trained models against monthly climatological means. Its docstring states: *"Does
not write to the database."*

#### **Reset**

Restores every filter to *All* and re-renders. Client-side only.

#### **Export CSV** / **Export Excel**

| Field | Detail |
|---|---|
| **What it does** | Downloads the **currently filtered** record set |
| **Route** | Client-side only |
| **Backend function** | `exportCSV()` / `exportXLS()` in `analytics_dashboard.js`, both using `filteredForExport()` |
| **What changes** | A file lands in your Downloads folder |
| **What gets saved** | `balanga_pest_analytics_filtered.csv` or `.xls` |
| **What does NOT change** | **No server request and no audit row.** The Excel export is an HTML table delivered with the `application/vnd.ms-excel` MIME type — no library is bundled. |

#### **Broaden Analysis**

| Field | Detail |
|---|---|
| **What it does** | Re-requests the forecast with the Pest filter dropped |
| **Route** | `GET /api/analytics/crop-modules?…&confirm_broaden=1` |
| **Backend function** | `analytics.build_forecast_modules(..., confirm_broaden=True)` |
| **What changes** | The forecast panels re-render at the broader scope |
| **What does NOT change** | No model is retrained; nothing is saved |

**Why this button exists.** Broadening from *Crop + Pest* to *Crop only*
materially changes the projected series, so it requires explicit consent. Until
`confirm_broaden` is set, the broadened forecast is **not even computed** — the
server returns a transparent prompt instead. The thresholds are
`FORECAST_MIN_MONTHS = 24` and `FORECAST_MIN_ACTIVE = 12`.

#### **Flood overlay checkboxes** (5-year / 25-year / 100-year)

| Field | Detail |
|---|---|
| **What it does** | Toggles a GeoJSON hazard layer on the Leaflet map |
| **Route** | Client-side; the GeoJSON files are static assets |
| **What does NOT change** | No prediction, no data |

#### **Barangay polygon click**

| Field | Detail |
|---|---|
| **What it does** | Opens the barangay details panel |
| **Route** | Client-side — the history was embedded by `_barangay_prediction_history()` |
| **What it shows** | **Genuine logged predictions**, or an explicit "no records" message |
| **What does NOT change** | Nothing. **Barangays with no records are never given fabricated statistics.** |

#### **Jump-nav buttons** (Records · Patterns · ML Outlook · Forecast · Notes)

Anchor scrolling only.

---

### 5.4 Crop Intelligence

#### **Crop jump buttons** (Climate · Rice · Mango · Eggplant · Transparency)

Anchor scrolling. Nothing changes.

#### **Show records** (per outbreak card)

| Field | Detail |
|---|---|
| **What it does** | Expands the real government record rows for that pest |
| **Route** | Client-side (Bootstrap collapse) |
| **What it shows** | Period and hectares from `OUTBREAK_RECORDS` — real Agriculture Office data |
| **What does NOT change** | Nothing. **No model is loaded anywhere on this page.** |

---

### 5.5 History

#### **Filter** (Crop / Barangay / Severity)

| Field | Detail |
|---|---|
| **What it does** | Re-queries the prediction log |
| **Route** | `GET /history?crop=&barangay=&severity=&page=1` |
| **Backend function** | `main.history` — five parameterised SQL queries |
| **What changes** | Nothing persistent |
| **What does NOT change** | No prediction is modified or deleted. **There is no delete button anywhere in the interface.** |

**Note:** the statistics strip is computed over the **full filtered set**, not
just the visible page.

#### **Search this page**

| Field | Detail |
|---|---|
| **What it does** | Filters the visible table rows by text |
| **Route** | Client-side only |
| **Backend function** | Inline JS in `history.html` |
| **What does NOT change** | **It searches only the current page of 20 rows**, not the whole database. Use the dropdown filters for a database-wide narrowing. |

#### **Export CSV** / **Export Excel**

| Field | Detail |
|---|---|
| **What it does** | Downloads the rows **currently displayed** |
| **Route** | Client-side only |
| **Backend function** | Inline JS → `gatherData()` reads the DOM table |
| **What gets saved** | `pest-history-<stamp>.csv` or `.xls` in your Downloads folder |
| **What does NOT change** | No server request, no audit row |

> **Clarification.** These export the **current page view** (up to 20 rows), not
> the entire filtered set. The Analytics page's export behaves differently — it
> exports the full filtered record set. Know which one you are demonstrating.

#### **Pagination**

`GET /history?page=N`. Out-of-range values are clamped to the last page.

---

## 6. Administration Buttons

---

### 6.1 User Management

#### **Add User**

| Field | Detail |
|---|---|
| **What it does** | Creates an account |
| **Route** | `POST /admin/users/add` |
| **Backend function** | `admin.users_add` |
| **What changes** | `INSERT INTO users` with `generate_password_hash(password)` |
| **What gets saved** | The user row + one audit row `User Add` with `details=role=<role>` |
| **What does NOT change** | No session, no existing user, no data |

**Validation:** all three fields required; password ≥ 6 characters; duplicate
username raises `sqlite3.IntegrityError`, which is caught and **also written to
the audit log as a failed `User Add`**.

#### **Edit** (pencil)

| Route | `POST /admin/users/<uid>/edit` |
|---|---|
| **Backend function** | `admin.users_edit` |
| **What changes** | `UPDATE users SET fullname = ?, role = ?` |
| **What gets saved** | Audit row `User Edit` with both new values |
| **What does NOT change** | **The password. And your own role** — the server ignores a submitted role change for your own account: `if uid == g.user['id']: role = user['role']` |

**Blocked:** demoting the last active administrator.

#### **Reset Password** (key)

| Route | `POST /admin/users/<uid>/reset-password` |
|---|---|
| **What changes** | `UPDATE users SET password_hash = ?` |
| **What gets saved** | Audit row `User Password Reset` |
| **What does NOT change** | Role, status, full name. **The user is not signed out** — their session survives until they log out. |

#### **Activate / Deactivate**

| Route | `POST /admin/users/<uid>/toggle-status` |
|---|---|
| **What changes** | `UPDATE users SET status = 'active'|'inactive'` |
| **What gets saved** | Audit row `User Activate` or `User Deactivate` |
| **What does NOT change** | The account is not deleted; their predictions and audit rows remain |

**Immediate effect.** Because `load_logged_in_user()` re-reads the row on every
request, a deactivated user is signed out on their **next click**.

**Blocked:** deactivating yourself, or the last active administrator.

#### **Delete** (trash)

| Route | `POST /admin/users/<uid>/delete` |
|---|---|
| **What changes** | `DELETE FROM users WHERE id = ?` |
| **What gets saved** | Audit row `User Delete` |
| **What does NOT change** | **Their predictions and audit rows survive.** `predicted_by` and `audit_log.username` are plain text, not foreign keys — deleting a user never orphans a record or truncates the audit trail. |

**Blocked:** deleting yourself, or the last active administrator.

---

### 6.2 Backup & Restore

#### **Create Backup**

| Field | Detail |
|---|---|
| **What it does** | Takes a consistent snapshot of the database |
| **Route** | `POST /admin/backups/create` |
| **Backend function** | `admin.backups_create` → `_snapshot_db()` → `sqlite3.Connection.backup()` |
| **What changes** | A new file appears in `backups/database/` |
| **What gets saved** | `predictions_backup_<YYYYMMDD_HHMMSS>.db` + audit row `Database Backup` |
| **What does NOT change** | **The live database is not modified.** No datasets, no models. |

**Implementation note.** This uses the official SQLite online-backup API, not
`shutil.copy`, so the snapshot is transactionally consistent even during writes.

#### **Download** (per row)

| Route | `GET /admin/backups/download/<filename>` |
|---|---|
| **What gets saved** | The file lands in your Downloads folder + audit row `Database Backup Download` |
| **Guards** | `secure_filename` **plus** an explicit path-containment check — `../` returns **404** |

#### ⚠️ **Restore Database** — the most dangerous button in the system

| Field | Detail |
|---|---|
| **What it does** | Replaces the entire live database with an uploaded file |
| **Route** | `POST /admin/backups/restore` |
| **Backend function** | `admin.backups_restore` → `_validate_sqlite_upload()` → `_snapshot_db('pre_restore')` → `os.replace()` → `_init_db()` |
| **What changes** | **Every table: predictions, users, audit log, model versions** |
| **What gets saved** | A safety snapshot `predictions_pre_restore_<stamp>.db` + audit row `Database Restore` |
| **What does NOT change** | **The datasets and the models.** Those live on the filesystem, not in the database. A restore rolls back predictions and users but leaves your CSVs and `.pkl` files exactly as they are. |

**Five protections, in order:**

1. The confirm button stays disabled until you type the literal word `RESTORE`.
2. Magic bytes must equal `SQLite format 3\x00`.
3. `PRAGMA integrity_check` must return `ok`.
4. The `predictions` table must exist.
5. A safety snapshot is taken before `os.replace()`, and `_init_db()` runs
   afterwards to recreate missing tables and reseed the admin if necessary.

Any validation failure deletes the temp file and leaves the live database
**untouched**.

---

### 6.3 Dataset Management

#### ⚠️ **Import Dataset**

| Field | Detail |
|---|---|
| **What it does** | Replaces an entire training dataset through the validation pipeline |
| **Route** | `POST /admin/datasets/<key>/import` |
| **Backend function** | `admin.dataset_import` → `datasets.prepare_import()` → `dataset_validation.clean_and_validate()` → `dataset_validation.prepare()` |
| **What changes** | The CSV on disk · the state JSON · **dataset status → `Ready to Retrain`** · in-memory caches cleared |
| **What gets saved** | A timestamped backup in `backups/datasets/<key>/` · possibly a rejected-rows CSV · the new dataset file · the state JSON · one audit row `CSV Import` |
| **What does NOT change** | **THE MODELS.** This is the single most important non-effect in the system. Predictions continue to use the previously trained model until you explicitly retrain. |

The flash message says so:

> *"Dataset prepared: N valid records saved (M rejected, D duplicates removed).
> Previous version backed up as …. **The affected model is now marked "Needs
> Retraining" — retrain it from ML Management.**"*

**Three exit paths where nothing is written:** unreadable CSV, schema mismatch,
or zero valid rows.

#### **Export CSV**

| Route | `GET /admin/datasets/<key>/export` |
|---|---|
| **What gets saved** | The file downloads + audit row `CSV Export` |
| **What does NOT change** | Nothing on the server |

#### **Download rejected rows**

| Route | `GET /admin/datasets/<key>/rejected/<filename>` |
|---|---|
| **What it shows** | Every rejected row with `_row_number` (as it appeared in your CSV), `_reason`, and `_suggestion` from `difflib` — e.g. *"did you mean 'Anthracnose'?"* |
| **What gets saved** | Audit row `Rejected Rows Download` |

#### **View / Edit Records** · **View Dataset Intelligence** · **Continue to Data Preparation** · **Open ML Management**

Navigation links. Nothing changes.

---

### 6.4 Record Browser (`/admin/datasets/<key>`)

All three mutations follow the identical protected sequence:

```
acquire threading.Lock
  → _validate_and_rederive_row()   (same rules as a bulk import)
  → backup()                       (timestamped copy)
  → mutate the DataFrame
  → _atomic_write()                (temp file + os.replace)
  → _invalidate_caches()
release lock
  → _mark_changed(key)             (status → 'Ready to Retrain')
```

#### **Add Record**

| Route | `POST /admin/datasets/<key>/rows/add` |
|---|---|
| **Backend function** | `datasets.add_row` |
| **What gets saved** | Backup + the updated CSV + audit row `Dataset Record Add` |
| **What does NOT change** | Models, predictions, other rows |

#### **Edit** (per row)

| Route | `POST /admin/datasets/<key>/rows/<rid>/edit` |
|---|---|
| **What does NOT change** | **Your submitted values for derived columns.** `temp_range`, `humidity_risk`, `season` and `growth_stage_enc` are **ignored and recomputed** from the base values. You cannot smuggle in a wrong engineered value. |

**Implementation note.** Rows carry their **absolute CSV index**, so an edit
targets the correct record even while a search filter is active.

#### **Delete Record**

| Route | `POST /admin/datasets/<key>/rows/<rid>/delete` |
|---|---|
| **What does NOT change** | The row survives in the timestamped backup. Deletion is recoverable. |

#### **Search**

| Route | `GET /admin/datasets/<key>?q=<text>` |
|---|---|
| **What it does** | Full-text search across **all columns** of the whole file (not just the page) |

---

### 6.5 The Seven Read-Only Modules

**Dataset Intelligence · Data Understanding (EDA) · Data Preparation · Model
Understanding · Prediction Intelligence · Research Validation · System
Excellence**

| Control | Route | What changes |
|---|---|---|
| Dataset / track / prediction selector | `GET .../<key>/data` | Nothing — a JSON fetch |
| Section expand / collapse | client-side | `sessionStorage` only |
| Jump-nav link | anchor | Nothing |
| **Refresh diagnostics** (System Excellence) | `GET /admin/system-excellence/data` | Nothing — recomputes live |
| Prediction search (`?q=`) | `GET /admin/prediction-intelligence/list?q=` | Nothing |
| Comparison figure | `GET /admin/model-understanding/figure/<name>` | Nothing |
| Documentation viewer | `GET /admin/system-excellence/doc/<name>` | Nothing |

**These modules have no write path at all.** Every engine docstring states the
guarantee, and each was grep-verified for model loads, training calls and file
writes.

#### The 14 export buttons

| Module | Kinds | Route |
|---|---|---|
| Model Understanding | `summary`, `evaluation`, `training`, `metrics_csv` | `/admin/model-understanding/<track>/export/<kind>` |
| Prediction Intelligence | `report`, `csv` | `/admin/prediction-intelligence/<pid>/export/<kind>` |
| Research Validation | `research_summary`, `dataset_summary`, `model_summary`, `validation_summary`, `prediction_summary`, `experiment_history`, `thesis_defense` | `/admin/research-validation/export/<kind>` |
| System Excellence | `release_report`, `health_csv` | `/admin/system-excellence/export/<kind>` |

| Field | Detail |
|---|---|
| **What changes** | A file downloads |
| **What gets saved** | **One audit row per export** — `Model Report Export`, `Prediction Report Export`, `Research Report Export`, or `System Report Export` |
| **What does NOT change** | **No model is re-run and no metric is recomputed.** The text is rendered from an already-computed payload. An invalid `kind` returns 404 before any work happens. |

> **This one audit row is the sole exception to the "nine read-only pages" claim,
> and it is disclosed in every engine docstring.** Downloading a report is an
> auditable action by design.

---

### 6.6 ML Management

#### ⚠️ **Run** — six task buttons

| Field | Detail |
|---|---|
| **What it does** | Executes a pipeline script in a real background subprocess |
| **Route** | `POST /admin/ml/run/<task>` |
| **Backend function** | `admin.ml_run` → `mlops.start_task(task, username)` |
| **What gets saved** | A log file · a pre-run backup · a rollback snapshot (training tasks) · **two audit rows** (`ML Task Start` and `ML Task Finish`) |

**The 12-step sequence:**

```
1.  acquire the lock (refuse if another job is running)
2.  create logs/ml/<task>_<stamp>.log
3.  snapshot the models  → models/versions/_rollback_<track>/   (training only)
4.  back up every output the task may overwrite → backups/ml_runs/<task>_<stamp>/
5.  back up the dataset if the task rebuilds one
6.  audit: ML Task Start
7.  subprocess.Popen([python, -u, scripts/run_admin_task.py, task])
8.  wait for the exit code
9.  phase → 'verifying'; _verify_outputs() (existence AND mtime >= run start)
10. success → _archive_version()  |  failure → _rollback() / _restore_outputs()
11. _clear_prediction_caches()
12. audit: ML Task Finish
```

**Per-task effects:**

| Task | What changes | What does NOT change |
|---|---|---|
| `eda` | 12 PNGs + `EDA_REPORT.md` | Datasets, models, predictions |
| `preprocess` | `merged_data.csv` | `features.csv`, models, predictions |
| `features` | ⚠️ **`features.csv`** + 3 encoder `.pkl` files | The trained models — but the dataset status flips to `Ready to Retrain` |
| `train_rice` | 2 Rice `.pkl` + `evaluation_results.json` + a `model_versions` row | Datasets, predictions, the crop models |
| `train_crops` | 4 crop `.pkl` + `crop_models_report.json` + a `model_versions` row | Datasets, predictions, the Rice model |
| `evaluate` | `evaluation_results.json` | The models themselves — it only re-scores them |

> 🚨 **`features` is the demo hazard.** It rebuilds `features.csv` from
> `merged_data.csv`, reverting the Rice dataset from **2,153 rows to 467** and
> flipping the model to *Needs Retraining*. The card carries an explicit warning.
> **Do not press it during a demonstration.**

**What a training run does NOT change:** existing predictions. Rows already in
`predictions` are historical facts and are never re-scored.

#### **Retrain now** / **Train / Re-run**

The same `POST /admin/ml/run/<task>` route. Only the label and colour differ —
orange **Retrain now** when `readiness[track].needs_retrain` is true, otherwise
an outline **Train / Re-run**.

#### **Auto-scroll** / **Collapse** (console)

Client-side display toggles. Nothing changes.

#### **View Results**

| Route | `GET /admin/ml/results/<task>` |
|---|---|
| **What it shows** | The **real artifacts** the run produced — chart files with sizes and timestamps, CSV row/column counts, newly created columns, the metrics report, the version table |
| **What does NOT change** | Nothing — read-only, safe to call at any time |

#### **Chart thumbnails** / **View EDA report**

`GET /admin/ml/eda/<filename>` and `GET /admin/ml/eda-report`. Read-only file
serving with a `.png` suffix check and path containment.

---

### 6.7 Audit Log

#### **Filter** (Action / User / Status)

| Route | `GET /admin/audit?action=&user=&status=&page=` |
|---|---|
| **What changes** | Nothing |
| **Implementation note** | The dropdown options come from `SELECT DISTINCT` on the table itself, so they always reflect real data |

**There is no delete, edit, or export control on this page.** By design.

---

## 7. The Master Button Table

Sorted by risk, highest first.

| # | Button | Route | Backend function | Writes |
|---|---|---|---|---|
| 1 | **Restore Database** | `POST /admin/backups/restore` | `backups_restore` | **Replaces the whole database** |
| 2 | **Import Dataset** | `POST /admin/datasets/<key>/import` | `prepare_import` | CSV + backup + state |
| 3 | **Run: features** | `POST /admin/ml/run/features` | `start_task` | `features.csv` + encoders |
| 4 | **Run: train_rice** | `POST /admin/ml/run/train_rice` | `start_task` | 2 `.pkl` + JSON + version row |
| 5 | **Run: train_crops** | `POST /admin/ml/run/train_crops` | `start_task` | 4 `.pkl` + JSON + version row |
| 6 | **Delete Record** | `POST .../rows/<rid>/delete` | `delete_row` | CSV + backup |
| 7 | **Delete User** | `POST /admin/users/<uid>/delete` | `users_delete` | `users` row removed |
| 8 | **Edit Record** | `POST .../rows/<rid>/edit` | `edit_row` | CSV + backup |
| 9 | **Add Record** | `POST .../rows/add` | `add_row` | CSV + backup |
| 10 | **Run: preprocess** | `POST /admin/ml/run/preprocess` | `start_task` | `merged_data.csv` |
| 11 | **Run: evaluate** | `POST /admin/ml/run/evaluate` | `start_task` | `evaluation_results.json` |
| 12 | **Run: eda** | `POST /admin/ml/run/eda` | `start_task` | PNGs + `EDA_REPORT.md` |
| 13 | **Deactivate User** | `POST .../toggle-status` | `users_toggle_status` | `users.status` |
| 14 | **Reset Password** | `POST .../reset-password` | `users_reset_password` | `users.password_hash` |
| 15 | **Edit User** | `POST /admin/users/<uid>/edit` | `users_edit` | `users.fullname`, `.role` |
| 16 | **Add User** | `POST /admin/users/add` | `users_add` | new `users` row |
| 17 | **Create Backup** | `POST /admin/backups/create` | `backups_create` | a `.db` snapshot |
| 18 | **Predict Outbreak** | `POST /predict` | `predict_view` | 1 `predictions` row |
| 19 | **Sign In** | `POST /login` | `auth.login` | session + audit |
| 20 | **Logout** | `GET /logout` | `auth.logout` | session + audit |
| 21 | 14 × **Export report** | `GET .../export/<kind>` | `export_report` | 1 audit row each |
| 22 | 3 × **Download** (backup / dataset / rejected) | `GET …` | `send_file` | 1 audit row each |
| — | Everything else (≈ 30 controls) | — | — | **Nothing** |

---

## 8. What Does NOT Change

The most useful table in this document for a defense.

| Action | Explicitly does NOT change |
|---|---|
| Making a prediction | The models · the datasets · any other prediction |
| Editing a dataset | **The models** — predictions keep using the previously trained model |
| Importing a dataset | **The models** · existing predictions |
| Training a model | The datasets · existing predictions (never re-scored) |
| Restoring the database | **The CSVs and the `.pkl` models** — those live on the filesystem |
| Deleting a user | Their predictions · their audit rows (plain text, not foreign keys) |
| Deactivating a user | Anything except their `status` — the account still exists |
| Resetting a password | Role · status · their current session |
| Exporting any report | Any model, metric, dataset or prediction — only an audit row is written |
| Viewing any read-only module | Absolutely nothing |
| Applying any filter | Nothing persistent — no filter preference is ever stored |
| Toggling the language | Nothing server-side |
| Failing a login | Anything except the audit trail |
| A failed import | The dataset file — it is left untouched or restored |
| A failed training run | The previous models — they are rolled back |

### The three sentences to memorise

1. **"Editing a dataset does not change predictions. Only an explicit, verified
   retrain does."**
2. **"Restoring the database does not touch the datasets or the models."**
3. **"Every read-only module writes exactly nothing — except one audit row when
   you download a report, which is disclosed by design."**

---

## 9. Danger Ranking

| Rank | Button | Blast radius | Recoverable? | Protection |
|---|---|---|---|---|
| 🔴 1 | **Restore Database** | All 4 tables | Yes — pre-restore snapshot | Typed `RESTORE` + 3 file validations |
| 🔴 2 | **Run: features** | Reverts the Rice dataset (2,153 → 467 rows) | Yes — dataset backup | An explicit warning on the card |
| 🟠 3 | **Import Dataset** | One whole dataset | Yes — timestamped backup | Schema check + validation + verify-then-restore |
| 🟠 4 | **Run: train_rice / train_crops** | Production models | Yes — rollback snapshot + version archive | Output verification gates success |
| 🟠 5 | **Delete User** | One account | **No** — no undo in the UI | Modal + last-admin guard + self-delete guard |
| 🟡 6 | **Delete Record** | One dataset row | Yes — backup | Modal confirmation |
| 🟡 7 | **Edit Record** | One dataset row | Yes — backup | Validation + re-derivation |
| 🟢 8 | **Predict Outbreak** | Adds one row | **No delete path**, but harmless | Input validation |
| 🟢 9 | Everything else | None | — | — |

### The one genuinely irreversible action

**Deleting a user.** There is no undo in the interface. The only recovery is
restoring a database backup — which is exactly why "take a backup first" is the
standing rule.

*(Predictions also have no delete path, but adding one is additive rather than
destructive.)*

---

## 10. Client-Side vs Server-Side

Knowing which is which prevents wrong claims during a demonstration.

### Purely client-side (no server request at all)

| Control | Page |
|---|---|
| EN / FIL language toggle | every page |
| Help modal + "Do Not Show Again" | every page |
| Section collapse / expand | every admin module |
| Password show/hide | login |
| Crop → Growth Stage repopulation | predict |
| Feature-importance crop selector | dashboard |
| **All Analytics filters** | analytics |
| Analytics Export CSV / Excel | analytics |
| Flood overlay toggles, map interaction | analytics |
| History "Search this page" | history |
| History Export CSV / Excel | history |
| Crop Intelligence record expanders | crop intelligence |
| ML console auto-scroll / collapse | ML management |
| Jump-nav anchors | all modules |

### Server round-trip, but nothing saved

| Control | Route |
|---|---|
| Dashboard filters | `GET /dashboard?…` |
| History filters + pagination | `GET /history?…` |
| Audit filters + pagination | `GET /admin/audit?…` |
| Dataset search + pagination | `GET /admin/datasets/<key>?…` |
| Analytics ML Outlook | `GET /api/analytics/crop-modules` |
| Broaden Analysis | same, with `confirm_broaden=1` |
| Every read-only module's `/data` fetch | `GET /admin/…/data` |
| ML status polling (every 1 s) | `GET /admin/ml/status` |
| Run results | `GET /admin/ml/results/<task>` |

### Server round-trip that writes

The 22 numbered entries in §7.

### The two different export behaviours — do not confuse them

| Page | Exports | Mechanism |
|---|---|---|
| **Analytics** | The **full filtered record set** | `filteredForExport()` over the embedded JSON |
| **History** | Only the **currently displayed page** (≤ 20 rows) | `gatherData()` reads the DOM table |

Both are client-side, produce no audit row, and require no server request.

---

## 11. Thesis Defense Notes

### 11.1 The button answer in 30 seconds

> *"There are 62 interactive controls. Fourteen write persistent state, and only
> four of those touch machine-learning artifacts or training data. Roughly thirty
> are purely client-side and never contact the server. Every destructive action
> takes a timestamped backup first, and every failure path restores it."*

### 11.2 Questions you will be asked

**Q: "What happens if I click the wrong button?"**
> Almost every button is harmless — thirty of the sixty-two never contact the
> server. Of the destructive ones, each takes a backup before acting: dataset
> mutations back up the CSV, ML runs back up both the models and every output
> file, and a database restore takes a safety snapshot before replacing anything.
> The only irreversible action in the interface is deleting a user, and that is
> behind a modal with three separate guards.

**Q: "Can a user accidentally retrain the model?"**
> No. A `user` account gets 403 on every admin route, so the training buttons are
> unreachable. Even for an administrator it is deliberate: a dataset change only
> marks the model "Needs Retraining"; the retrain itself is a separate, explicitly
> labelled button that writes two audit rows.

**Q: "Does clicking Export change anything?"**
> One audit row, and nothing else. The report text is rendered from a payload that
> was already computed — no model is re-run and no metric is recomputed. That one
> audit row is the sole exception to the read-only guarantee on those modules, and
> it is stated in every engine's docstring because downloading a report is an
> auditable action.

**Q: "What is the most dangerous thing in your system?"**
> Restore Database — it replaces all four tables. Which is why it has five
> protections: you must type the literal word RESTORE, the upload must have the
> correct SQLite magic bytes, pass an integrity check, and contain the required
> predictions table, and a safety snapshot is taken before the atomic replace. If
> any validation fails, the temp file is deleted and the live database is never
> touched. Notably, a restore does **not** affect the datasets or the models —
> those live on the filesystem.

**Q: "Why is there no delete button for predictions?"**
> Because a prediction is a record of a decision that was made at a point in time.
> Deleting one would break the audit story and let someone quietly remove an
> inconvenient result. If a row genuinely must go, it requires restoring a
> database backup — which is itself audited.

**Q: "Which buttons should I avoid during your demo?"**
> Two. Run Feature Engineering, because it rebuilds `features.csv` from the older
> `merged_data.csv` and would revert 2,153 rows to 467 mid-demonstration. And
> Restore Database, because if the uploaded snapshot lacks my account I would be
> signed out. Both carry explicit warnings in the interface.

### 11.3 The demo button sequence

Press exactly these, in this order:

1. **Sign In** (as `staff1`, to show the missing admin menu) → **Logout**
2. **Sign In** (as `admin`)
3. **Predict Outbreak** — normal inputs
4. **Predict Outbreak** — an extreme humidity value, to trigger the OOD banner
5. **Apply Filters** on the Dashboard
6. **Apply Filters** on Analytics (client-side — say so)
7. **Export CSV** on Analytics
8. Expand **§12 Data Leakage Screening** in EDA
9. Expand **§13 Readiness Assessment** in Data Preparation
10. Expand **§9 Overfitting Analysis** in Model Understanding
11. Select a prediction in **Prediction Intelligence**
12. **Export** `thesis_defense` from Research Validation
13. **Refresh diagnostics** in System Excellence

**Nothing in that list retrains a model or modifies a dataset.** Only step 3 and
step 4 write anything, and both write a single prediction row.

---

## Part 7 Checklist

Confirm you can answer instantly:

- [ ] How many controls exist, and how many write
- [ ] Which four buttons touch ML artifacts or training data
- [ ] What "Predict Outbreak" saves — and which confidence value
- [ ] Why editing a dataset does not change predictions
- [ ] What a database restore does **not** affect
- [ ] What happens to a deleted user's predictions and audit rows
- [ ] Which derived columns are ignored when you edit a record
- [ ] What an export writes
- [ ] The 12-step sequence behind any ML **Run** button
- [ ] The five protections on Restore Database
- [ ] The one genuinely irreversible action
- [ ] The difference between the Analytics and History export buttons
- [ ] Which controls never contact the server
- [ ] The two buttons to avoid during a demonstration

---

*Part 7 of 13 — PestDSS Developer Training Guide*
*Next: `08_CRISP_DM_Alignment.md` — how each page maps to a CRISP-DM phase, and
how to present that mapping to a panel.*
