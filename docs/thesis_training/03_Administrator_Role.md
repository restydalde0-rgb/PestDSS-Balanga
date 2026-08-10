# Part 3 — The Administrator Role

> **PestDSS Developer Training Guide — Part 3 of 13**
> All 13 administration pages, taught in the exact order an administrator should
> normally use them. Verified against the running application on **2026-07-23**
> using the seeded `admin` account.

---

## Table of Contents

1. [How Admin Access Works](#1-how-admin-access-works)
2. [The Real Operational Order](#2-the-real-operational-order)
3. [The Shared Module Architecture](#3-the-shared-module-architecture)
4. [Step 1 — Dashboard (as an administrator)](#step-1--dashboard-as-an-administrator)
5. [Step 2 — User Management](#step-2--user-management--adminusers)
6. [Step 3 — Backup & Restore](#step-3--backup--restore--adminbackups)
7. [Step 4 — Dataset Management](#step-4--dataset-management--admindatasets-)
8. [Step 5 — Dataset Intelligence](#step-5--dataset-intelligence--admindataset-intelligence)
9. [Step 6 — Data Understanding (EDA)](#step-6--data-understanding-eda--adminEDA)
10. [Step 7 — Data Preparation](#step-7--data-preparation--admindata-preparation)
11. [Step 8 — ML Management](#step-8--ml-management--adminml-)
12. [Step 9 — Model Understanding](#step-9--model-understanding--adminmodel-understanding)
13. [Step 10 — Prediction Intelligence](#step-10--prediction-intelligence--adminprediction-intelligence)
14. [Step 11 — Research Validation & Reporting](#step-11--research-validation--reporting--adminresearch-validation)
15. [Step 12 — System Excellence & Deployment Readiness](#step-12--system-excellence--deployment-readiness--adminsystem-excellence)
16. [Step 13 — Audit Log](#step-13--audit-log--adminaudit)
17. [The Write Boundary](#17-the-write-boundary)
18. [Demo Hazards](#18-demo-hazards)
19. [Thesis Defense Notes](#19-thesis-defense-notes)

---

## 1. How Admin Access Works

### One guard, not many

Every route under `/admin/*` is protected by a **single blueprint-level
`before_request`** in `app/admin.py`. There is no per-route decorator that can be
forgotten:

```python
admin = Blueprint('admin', __name__, url_prefix='/admin')

@admin.before_request
def _require_admin():
    """Login check first (redirect to login), role check second (403)."""
    if g.get('user') is None:
        if request.path.startswith('/admin/ml/status'):
            return jsonify({'status': 'error',
                            'message': 'Authentication required'}), 401
        return redirect(url_for('auth.login', next=request.path))
    if g.user['role'] != 'admin':
        abort(403)
    return None
```

Note the order: **login is checked first, role second.** A logged-out visitor is
redirected to login (helpful); a logged-in non-admin gets 403 (correct).

### Verified enforcement

| Request | As `staff1` | Logged out |
|---|---|---|
| `/admin/datasets` | **403** | **302 → /login?next=…** |
| `/admin/ml` | **403** | **302** |
| `/admin/eda` | **403** | **302** |
| `/admin/ml/status` | **403** | **401 JSON** |
| `/admin/users` | **403** | **302** |

### Route count

`/admin` carries **47 of the application's 61 routes**: 13 rendered pages, 13
JSON data endpoints, 14 export endpoints, and 6 mutation endpoints.

### The navigation dropdown

Rendered only when `current_user.role == 'admin'` (`templates/base.html`),
grouped into five headers:

| Group | Pages |
|---|---|
| **Data** | Dataset Management · Dataset Intelligence · Data Understanding (EDA) · Data Preparation |
| **Models** | ML Management · Model Understanding |
| **Predictions** | Prediction Intelligence |
| **Research** | Research Validation & Reporting |
| **System** | System Excellence & Readiness · User Management · Backup & Restore · Audit Log |

**Implementation note.** Hiding the menu is cosmetic. The real protection is the
`before_request` guard. Removing the `{% if %}` would change nothing about
security — the routes would still return 403.

---

## 2. The Real Operational Order

```
 1. Login
 2. Dashboard              — sanity-check the models are what you expect
 3. User Management        — create accounts before anything else
 4. Backup & Restore       — snapshot before doing anything risky
 5. Dataset Management     — import / edit the training CSVs      [WRITES]
 6. Dataset Intelligence   — is the dataset good enough?
 7. Data Understanding     — explore it statistically (EDA)
 8. Data Preparation       — how raw becomes model-ready
 9. ML Management          — retrain, with a live console          [WRITES]
10. Model Understanding    — interpret what was trained
11. Prediction Intelligence— explain individual predictions
12. Research Validation    — compose everything into a report
13. System Excellence      — final release-readiness check
14. Audit Log              — ongoing accountability reference
```

### CRISP-DM mapping

| Step | CRISP-DM phase |
|---|---|
| Dataset Management, Dataset Intelligence | Data Understanding (Phase 2) |
| Data Understanding (EDA) | Data Understanding (Phase 2) |
| Data Preparation | Data Preparation (Phase 3) |
| ML Management, Model Understanding | Modeling (Phase 4) |
| Prediction Intelligence | Evaluation (Phase 5) |
| Research Validation | Deployment / research layer (Phase 6) |
| System Excellence | Engineering release layer (Phase 7) |

### Note on "Analytics"

There is **no admin Analytics page**. `/analytics` (Trends & Forecast) is a
*shared DSS page* available to all logged-in accounts — see Part 2. Administrators
use the same page; it simply appears in the main navigation, not the
Administration dropdown.

---

## 3. The Shared Module Architecture

Seven of the thirteen pages (**Dataset Intelligence, Data Understanding, Data
Preparation, Model Understanding, Prediction Intelligence, Research Validation,
System Excellence**) are built identically. Understanding this once explains all
seven.

```
   ┌──────────────────────────────────────────────────────┐
   │  Python engine — app/<name>_analysis.py              │
   │  emits a plain, JSON-serialisable dict               │
   │  NEVER renders HTML                                  │
   └──────────────────────┬───────────────────────────────┘
                          │  GET /admin/<page>/<key>/data
                          ▼
   ┌──────────────────────────────────────────────────────┐
   │  Jinja template — templates/admin_<name>.html        │
   │  renders ONLY empty section shells + a jump-nav      │
   │  NEVER computes a number                             │
   └──────────────────────┬───────────────────────────────┘
                          │  fetch()
                          ▼
   ┌──────────────────────────────────────────────────────┐
   │  static/js/<name>_dashboard.js                       │
   │  fetches the JSON and draws every chart and table    │
   └──────────────────────────────────────────────────────┘
```

### Three consequences worth stating in a defense

**1. Clean separation of analysis and rendering.** Every engine's docstring says
so explicitly, e.g. *"Analysis engine separated from rendering: emits a
JSON-serialisable dict; static/js/… draws it."*

**2. The section registry cannot drift.** Each template opens with a Jinja
`{% set %}` list of `(anchor, number, icon, title)` tuples that drives **both**
the jump-navigation **and** the section shells. Adding a section in one place
updates both.

```jinja
{% set eda_sections = [
     ('overview',    1, 'bi-clipboard-data', 'Dataset Overview'),
     ('descriptive', 2, 'bi-table',          'Descriptive Statistics'),
     ...
   ] %}
{% set eda_open = ['overview', 'descriptive', 'insights'] %}
```

**3. Caching is automatic and correct.** Each engine computes a **signature** —
dataset SHA-256 fingerprints, plus active model versions, plus (where relevant)
the prediction count. When any of those change, the cache invalidates by itself.
There is no manual cache-busting anywhere.

### Progressive disclosure

Every module opens with roughly **three sections expanded** and the rest
collapsed, plus a *"What to do next"* strip. This was a deliberate UX pass so the
first screen stays readable rather than dumping sixteen sections at once.

---

## Step 1 — Dashboard (as an administrator)

The same page described in Part 2, but read differently.

**As an administrator, use it as your first sanity check:**

| Panel | What you are verifying |
|---|---|
| Model Performance table | The six accuracies match what you expect. If they changed, something was retrained. |
| Last-trained figures | The models on disk are the ones you think they are |
| Feature Importance selector | All three crops expose importances |
| Total prediction count | Whether the DSS is actually being used |

**Expected values, as verified during the July 29, 2026 system audit:** Rice pest 59.5 %
(Decision Tree), Rice severity 68.2 % (Random Forest), Mango pest 97.6 %,
Mango severity 99.4 %, Eggplant pest 98.4 %, Eggplant severity 94.3 %.

If those numbers are different from these, check ML Management → Model Version
History to find out what happened.

---

## Step 2 — User Management — `/admin/users`

### Purpose

Create and control the accounts. Do this **first**, before touching any data.

### When to use it

System setup, onboarding new agriculture staff, revoking access immediately, or
resetting a forgotten password (users cannot do this themselves — by design).

### Files and routes

| Item | Location |
|---|---|
| Page | `admin.users_page` — `GET /admin/users` |
| Add | `admin.users_add` — `POST /admin/users/add` |
| Edit | `admin.users_edit` — `POST /admin/users/<uid>/edit` |
| Reset password | `admin.users_reset_password` — `POST /admin/users/<uid>/reset-password` |
| Toggle status | `admin.users_toggle_status` — `POST /admin/users/<uid>/toggle-status` |
| Delete | `admin.users_delete` — `POST /admin/users/<uid>/delete` |
| Template | `templates/admin_users.html` |
| JavaScript | `static/js/admin_users.js` |

### Outputs

Three statistic cards — **Total**, **Active**, **Admins** — and a table with
columns: Full Name · Username · Role · Status · Created · Actions. Sorted
administrators first:

```sql
SELECT * FROM users ORDER BY role = 'admin' DESC, username
```

### The five buttons

Each opens a **Bootstrap modal first** — there is no one-click destruction.

| Button | Effect | Audit action |
|---|---|---|
| **Add User** | `INSERT INTO users` with a hashed password | `User Add` |
| **Edit** (pencil) | `UPDATE fullname, role` | `User Edit` |
| **Reset Password** (key) | `UPDATE password_hash` | `User Password Reset` |
| **Activate / Deactivate** | `UPDATE status` | `User Activate` / `User Deactivate` |
| **Delete** (trash) | `DELETE FROM users` | `User Delete` |

### Validation

| Rule | Message on failure |
|---|---|
| Full name, username and password all required | *"Full name, username and password are all required."* |
| Password ≥ 6 characters | *"Password must be at least 6 characters long."* |
| Username unique (case-insensitive) | *"Username 'x' is already taken."* — from a caught `sqlite3.IntegrityError`, also written to the audit log as a failed `User Add` |
| Role must be `admin` or `user` | Anything else is silently coerced to `user` |

### The five safety rules

Implemented via `_count_other_active_admins(conn, exclude_id)`:

1. **You cannot delete your own account** — *"You cannot delete your own account."*
2. **You cannot deactivate your own account** — *"You cannot deactivate your own account."*
3. **You cannot change your own role** — enforced server-side even if the form is
   tampered with:
   ```python
   if uid == g.user['id']:
       role = user['role']   # ignore whatever was submitted
   ```
4. **You cannot demote the last active administrator** — *"Cannot demote the last active administrator."*
5. **You cannot delete or deactivate the last active administrator.**

### The sixth guarantee — at the database level

`_init_db()` runs on **every application start** and **again after every database
restore**:

```python
n_admins = conn.execute(
    "SELECT COUNT(*) FROM users WHERE role = 'admin' AND status = 'active'"
).fetchone()[0]
if n_admins == 0:
    conn.execute("INSERT INTO users (…) VALUES ('System Administrator',
                  'admin', <hash>, 'admin')")
```

**The system is mathematically incapable of locking you out.**

### Limitations

- Only two roles. No custom permissions or per-page grants.
- No self-service password change — a user must ask an administrator.
- No email, no 2FA, no password-expiry policy.
- Deleting a user does **not** delete their predictions; those rows keep the
  username string in `predicted_by`.

### Common mistakes

- Expecting a deactivated user to stay signed in. They are signed out on their
  next request.
- Assuming deleting a user removes their audit trail. It does not — the audit log
  is independent and keeps the username as text.

### Relationship to the next page

Once accounts exist, take a **backup** before you begin data work.

---

## Step 3 — Backup & Restore — `/admin/backups`

### Purpose

Protect and recover `predictions.db` — the file that holds predictions, users,
the audit log and the model-version registry.

### When to use it

**Before every risky operation and before your defense.** It takes two seconds
and removes an entire category of risk.

### Files and routes

| Item | Location |
|---|---|
| Page | `admin.backups_page` — `GET /admin/backups` |
| Create | `admin.backups_create` — `POST /admin/backups/create` |
| Download | `admin.backups_download` — `GET /admin/backups/download/<filename>` |
| Restore | `admin.backups_restore` — `POST /admin/backups/restore` |
| Storage | `backups/database/` |
| Template | `templates/admin_backups.html` |
| JavaScript | `static/js/admin_backups.js` |

### Outputs

A **Backup History** table: filename, created date, size in KB — sorted newest
first by modification time.

### Button 1 — "Create Backup"

```python
def _snapshot_db(prefix='backup'):
    os.makedirs(BACKUP_DB_DIR, exist_ok=True)
    stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    dest = os.path.join(BACKUP_DB_DIR, f'predictions_{prefix}_{stamp}.db')
    src = sqlite3.connect(DB_PATH)
    dst = sqlite3.connect(dest)
    with dst:
        src.backup(dst)          # ← official SQLite online-backup API
    ...
```

**Implementation note.** This uses `sqlite3.Connection.backup()`, the official
SQLite online-backup API — **not `shutil.copy`**. That produces a transactionally
consistent snapshot even while the database is being written to. Copying the file
directly could capture a torn write.

Result: `predictions_backup_YYYYMMDD_HHMMSS.db` + one audit row.

### Button 2 — "Download"

`GET /admin/backups/download/<filename>` applies `secure_filename()` **and** an
explicit containment check:

```python
if (os.path.dirname(os.path.abspath(full)) != os.path.abspath(BACKUP_DB_DIR)
        or not os.path.exists(full)):
    abort(404)
```

**Verified:** `/admin/backups/download/../predictions.db` returns **404**.

### Button 3 — "Restore Database" ⚠️

The most dangerous button in the system, and correspondingly the most defended.

```
1. Confirmation modal opens.
   The confirm button stays DISABLED until you type the literal word RESTORE:
       btn.disabled = input.value.trim().toUpperCase() !== 'RESTORE';

2. _validate_sqlite_upload() — THREE checks before anything is replaced:
     a. magic bytes must equal b'SQLite format 3\x00'
     b. PRAGMA integrity_check must return 'ok'
     c. the `predictions` table must exist
   ↳ any failure: temp file deleted, audit row 'Database Restore / Failed',
     the live database is UNTOUCHED

3. Safety snapshot: predictions_pre_restore_<stamp>.db

4. os.replace(tmp_path, DB_PATH)   ← atomic
   The upload was deliberately staged in the SAME directory as the live DB
   so the rename cannot fail across drives.

5. _init_db() re-runs
     → recreates any tables the restored DB lacks
     → reseeds the default administrator if none survives
```

### Error messages

| Condition | Message |
|---|---|
| Not a SQLite file | *"Restore rejected: The uploaded file is not a SQLite database."* |
| Corrupt | *"Restore rejected: Database failed integrity check: …"* |
| Missing table | *"Restore rejected: The database does not contain the required 'predictions' table."* |
| No file chosen | *"Please choose a database file to restore."* |

### Limitations

**This backs up only the SQLite database.** It does not cover the CSVs or the
`.pkl` models. Those have their own separate systems:

| System | Location | Triggered by |
|---|---|---|
| Database backups | `backups/database/` | this page |
| Dataset backups | `backups/datasets/<key>/` | every dataset mutation, automatically |
| ML run backups | `backups/ml_runs/<task>_<stamp>/` | every ML task, before it runs |
| Model version archives | `models/versions/<label>/` | every successful training run |

Be precise about which one you mean.

### Common mistake

Restoring an old snapshot and being surprised at being signed out. If your
account does not exist in that snapshot, your session dies immediately — the
flash message warns about exactly this.

### Relationship to the next page

With a snapshot taken, you can safely modify datasets.

---

## Step 4 — Dataset Management — `/admin/datasets` ⭐

### Purpose

**The only page in the system that can modify a training dataset.**

### When to use it

When new field records arrive, or to correct a bad row.

### Files and routes

| Item | Location |
|---|---|
| Page | `admin.datasets_page` — `GET /admin/datasets` |
| Record browser | `admin.dataset_view` — `GET /admin/datasets/<key>` |
| Add row | `POST /admin/datasets/<key>/rows/add` |
| Edit row | `POST /admin/datasets/<key>/rows/<rid>/edit` |
| Delete row | `POST /admin/datasets/<key>/rows/<rid>/delete` |
| Import | `POST /admin/datasets/<key>/import` |
| Export | `GET /admin/datasets/<key>/export` |
| Rejected rows | `GET /admin/datasets/<key>/rejected/<filename>` |
| Status JSON | `GET /admin/datasets/<key>/status` |
| Profile JSON | `GET /admin/datasets/<key>/profile` |
| Engine | `app/datasets.py` |
| Validator | `app/dataset_validation.py` |
| Templates | `admin_datasets.html`, `dataset_view.html` |
| JavaScript | `static/js/admin_datasets.js` |

### The four managed datasets

| Key | Label | File | Columns | Rows | Track |
|---|---|---|---|---|---|
| `rice` | Rice Training Dataset | `data/processed/features.csv` | 21 | **2,153** | `rice` |
| `mango` | Mango Training Dataset | `data/processed/mango_training.csv` | 21 | **836** | `crops` |
| `eggplant` | Eggplant Training Dataset | `data/processed/eggplant_training.csv` | 21 | **613** | `crops` |
| `weather` | Weather Dataset | `data/raw/Weather Data.csv` | 33 | — | **none** |

### Two traps

**Trap 1 — the Rice dataset is the feature-engineering OUTPUT.**
`features.csv` is not a raw file; it is what `feature_engineering.py` produces.
Editing it edits the model's direct input.

**Trap 2 — `Weather Data.csv` ≠ `weather_data.csv`.**

| File | Units | Used by |
|---|---|---|
| `data/raw/Weather Data.csv` (capital, space) | **Fahrenheit, inches** | Analytics only — badged "Analytics-only" in the UI |
| `data/raw/weather_data.csv` (lowercase, underscore) | Celsius, mm | The preprocessing script |

The validator applies deliberately wider numeric bounds to the managed weather
file precisely because it is in °F:

```python
_WEATHER_NUMERIC = {
    'tempmax':  (0, 140, 'max temperature'),
    'tempmin':  (0, 120, 'min temperature'),
    'temp':     (0, 130, 'temperature'),
    ...
}
```

### The status vocabulary

| Status | Meaning |
|---|---|
| **Current** | The file's SHA-256 matches the fingerprint the active model was trained from |
| **Ready to Retrain** | Fingerprint **mismatch** — the file changed since training |
| **Validation Failed** | The last import was rejected |
| **Ready for Analytics** | The weather-dataset equivalent of "changed" |

### The fingerprint system

This is one of the strongest features in the project.

```
datasets.fingerprint(key)
    → SHA-256 of the file, first 16 hex chars

mlops._archive_version(track, user)
    → records {dataset_key: fingerprint} into
      model_versions.dataset_fingerprint at training time

mlops.dataset_matches_model(key)
    → compares stored vs current
    → True  → 'Current'
    → False → 'Ready to Retrain'
    → None  → cannot determine → treated as 'Current' (never cry wolf)
```

**Verified current state:**

| Dataset | Fingerprint | Status |
|---|---|---|
| rice | `87b009d0630e12fd` | Current |
| mango | `36282ca4032cc540` | Current |
| eggplant | `4d9da59defab99d8` | Current |
| weather | `94ad4f30630d60a0` | Current |

**Implementation note on the `None` case.** The `crops` track was archived
before the fingerprint column existed, so its stored value is `NULL`. Rather than
falsely reporting a mismatch, `dataset_matches_model` returns `None` and callers
treat it as *Current*. System Excellence reports this honestly as *"no baseline
yet."*

### Card buttons

| Button | Route | Effect |
|---|---|---|
| **View / Edit Records** | `GET /admin/datasets/<key>` | Opens the record browser |
| **Export CSV** | `GET /admin/datasets/<key>/export` | Downloads the file + audit `CSV Export` |
| **Import Dataset** | opens a modal → `POST …/import` | The full import pipeline (first import or replacement — detected automatically) |
| **View Dataset Intelligence** | `/admin/dataset-intelligence?dataset=<key>` | Read-only analysis |
| **Continue to Data Preparation** | `/admin/data-preparation` | Next CRISP-DM phase |
| **Download rejected rows** | `GET …/rejected/<file>` | Appears only after a partial import |
| **Open ML Management** | `/admin/ml` | Appears only when status is *Ready to Retrain* |

### ⭐ The "Import Dataset" pipeline (function name: `prepare_import`)

`datasets.prepare_import()` — the most impressive dataset feature in the project.
Twelve stages:

```
 1. Parse the CSV
      pd.read_csv(dtype=str, keep_default_na=False, encoding='utf-8-sig')
      ↑ values round-trip byte-for-byte: 27.5 never becomes 27.500000,
        and blanks stay blank
      ↳ unreadable → DatasetError, file UNTOUCHED

 2. HARD SCHEMA CHECK — column names AND order must match exactly
      ↳ fail → names the missing / unexpected / duplicated / out-of-order
               columns, writes state 'Validation Failed', file UNTOUCHED

 3. clean_and_validate()
      trim whitespace · month name → integer · case-fix categorical labels
      · coerce numerics (invalid → NaN)

 4. Per-row validation
      numeric bounds · tempmax >= tempmin · severity in {0,1,2}
      · Pest in the crop's taxonomy · Growth_Stage in the crop vocabulary
      · Crop label matches the dataset
      ↳ rejected rows receive _row_number / _reason / _suggestion
        (suggestions come from difflib: 'did you mean "Anthracnose"?')

 5. Exact-duplicate removal

 6. Write the rejected-rows CSV → downloadable from the card

 7. If ZERO valid rows survive → ABORT, dataset untouched

 8. backup() — timestamped copy into backups/datasets/<key>/
      (+ for Rice, snapshot the encoder .pkl files for rollback)

 9. prepare() — RE-DERIVE every engineered column

10. _atomic_write() — temp file + os.replace, with a Windows retry loop

11. _verify_prepared() — reopen the file, confirm the exact columns and >= 1 row
      ↳ fail → RESTORE from the backup, restore the artifacts, re-raise

12. _invalidate_caches() + write status + record the new fingerprint
```

### Three things to emphasise about this pipeline

**1. Uploaded engineered columns are ignored and recomputed.**
For Rice, `prepare()` calls the *actual* pipeline function:

```python
if key == 'rice':
    return fe.run_feature_engineering(clean_df.copy())
```

**Zero duplicated transform logic.** A user cannot smuggle in a wrong
`humidity_risk` or a fabricated `season`.

**2. Partial success is allowed and fully disclosed.**
Bad rows are dropped, good rows are kept, and you receive a downloadable report
of exactly what was rejected and why. The card shows summary chips:

> *Uploaded 2,153 · Valid 2,153 · Cleaned 0 · Rejected 0*

**3. Every failure path restores the previous file.**
There is no state in which you end up with a half-written dataset.

### 4b — The record browser — `/admin/datasets/<key>`

**Inputs:** `?page=` (25 rows per page), `?q=` (full-text search across all
columns).

**Three row operations**, all following the same protected sequence:

```
acquire threading.Lock
  → _validate_and_rederive_row()   ← same rules as a bulk import
  → backup()                       ← timestamped copy
  → mutate the DataFrame
  → _atomic_write()
  → _invalidate_caches()
release lock
  → _mark_changed(key)             ← status becomes 'Ready to Retrain'
```

**Implementation note.** Rows carry their **absolute position in the CSV**:

```python
rows = [{'idx': int(i), 'values': list(r)}
        for i, r in zip(chunk.index, chunk.itertuples(index=False))]
```

This means editing works correctly even while a search filter is active — the
edit targets the right record, not the filtered row number.

### Error messages you will see

| Condition | Message |
|---|---|
| Unknown dataset key | **404** |
| File missing | *"Dataset file for 'X' was not found."* + redirect |
| Schema mismatch | *"Upload rejected — the CSV does not match the required column structure (missing columns: …). The existing dataset was not modified."* |
| All rows invalid | *"Import rejected — no valid rows survived validation. N uploaded, N rejected. Open the dataset to download the rejected-rows report."* |
| Invalid single row | *"Record rejected — \<specific reason\>."* |
| Row index gone | *"Record no longer exists (it may have been modified by another administrator)."* |
| Windows file lock | *"The dataset file is currently in use (possibly a download in progress). Please try again."* — after 5 retries at 0.2 s |

### Limitations

- **Single-process file locking.** `threading.Lock` protects against concurrent
  requests in one process, not across multiple workers. Documented as acceptable
  for a single-machine thesis deployment.
- Maximum upload size is 16 MB (`MAX_CONTENT_LENGTH`).
- The weather dataset cannot trigger a retrain — it feeds no model.

### Relationship to the next page

After changing a dataset, verify its quality in **Dataset Intelligence**.

---

## Step 5 — Dataset Intelligence — `/admin/dataset-intelligence`

### Purpose

Answer *"is this dataset good enough?"* with computed, not asserted, numbers.

### When to use it

Immediately after any import or record edit.

### Files and routes

| Item | Location |
|---|---|
| Page | `admin.dataset_intelligence_page` — `GET /admin/dataset-intelligence` |
| Data | `GET /admin/datasets/<key>/profile` |
| Engine | `app/dataset_profile.py` |
| Dictionary | `app/dataset_dictionary.py` |
| Template | `templates/admin_dataset_intelligence.html` |
| JavaScript | `static/js/dataset_intelligence.js` |

Supports a deep link: `?dataset=<key>` (used by the Dataset Management cards).

### The 10 sections

| # | Section | Open by default |
|---|---|---|
| 1 | Overview | ✓ |
| 2 | Training Readiness | ✓ |
| 3 | Data Quality | ✓ |
| 4 | Completeness & Missing | |
| 5 | Duplicate Records | |
| 6 | Temporal & Category Coverage | |
| 7 | Quick Statistics | |
| 8 | Column Dictionary | |
| 9 | Data Limitations | |
| 10 | Recommended Actions | ✓ |

### The four quality scores — all computed

From the engine's own docstring:

| Score | Formula |
|---|---|
| **Completeness** | 1 − blank cells in contract-required columns ÷ expected cells |
| **Validity** | share of rows passing **the same bounds/vocabulary rules the import validator enforces** (reuses `dataset_validation` constants, vectorised, side-effect free) |
| **Consistency** | share of checked categorical/temporal cells matching the canonical vocabularies; derived columns are skipped because they are regenerated at Prepare |
| **Uniqueness** | 1 − exact duplicate rows ÷ total rows |

**Current state: 100 % validity across all three crop tables** — because every
one of them was written *through* the validator.

### The Column Dictionary

`app/dataset_dictionary.py` provides, for each of the 21 columns: friendly name,
data type, required flag, valid range, and **ML role**.

**Implementation note — no re-declaration.** The feature and target lists are
*imported* from the authoritative modules:

```python
from train_model import FEATURE_COLS as _RICE_FEATURES
from predict_crops import CROP_FEATURE_COLS as _CROP_FEATURES

ML_FEATURES_OF = {
    'rice':     list(_RICE_FEATURES),
    'mango':    list(_CROP_FEATURES),
    'eggplant': list(_CROP_FEATURES),
    'weather':  [],
}
```

The UI is **structurally incapable** of claiming a feature the model does not
use.

### Honest disclosures baked into the engine

- **Barangay and Variety** are marked as coming **only** from the official
  government records — `_coverage()` reads them from the real CSV and never
  invents them for training rows.
- **Weather units** are labelled **°F / inches**.
- **Area averages** are computed only over `is_real = 1` rows, because only real
  anchors carry an area — averaging blanks would be wrong.

### Caching

Keyed by the dataset's SHA-256 fingerprint **plus** the real-records file's
modification time. Edit a row → the hash changes → the panel recomputes. No stale
numbers, ever.

### Limitations

- Read-only. To fix anything, go back to Dataset Management.
- Quality thresholds are the project's own; they are not an external standard.

### Relationship to the next page

Once quality passes, explore the data statistically in **Data Understanding**.

---

## Step 6 — Data Understanding (EDA) — `/admin/eda`

*CRISP-DM Phase 2*

### Purpose

Interactive exploratory data analysis, recomputed live from the CSV on disk.

### When to use it

After Dataset Intelligence passes, and before defending your data.

### Files and routes

| Item | Location |
|---|---|
| Page | `admin.eda_page` — `GET /admin/eda` |
| Data | `GET /admin/eda/<key>/data` |
| Engine | `app/eda_analysis.py` |
| Template | `templates/admin_eda.html` |
| JavaScript | `static/js/eda_dashboard.js` (Chart.js + CSS-grid heatmap) |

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

### ⭐ Section 12 — Data Leakage Screening

**This is your defense weapon.** `_s12_leakage()` flags any feature correlating
with `severity` above a threshold, **and always emits this structural note:**

> *"Structural note: in the synthetic generator severity is the latent cause and
> Area_Affected is its downstream effect, so the two are related by construction.
> Area_Affected is NOT used as a model input (it only anchors severity thresholds
> during Prepare), which avoids leakage into the trained models."*

If a panelist asks *"isn't your severity just a relabelling of area affected?"* —
open this section. The system answers for you, and the answer is verifiable:
`Area_Affected` is absent from `FEATURE_COLS`.

### Section 14 — Research Limitations, generated from live data

The engine emits limitation cards computed from the actual dataset, not
hardcoded prose:

- Small dataset
- Class imbalance
- Missing values
- Synthetic augmentation
- Limited geographic resolution
- Unavailable agronomic variables
- Analytics-only weather

### Behaviour with the weather dataset

Selecting `weather` **auto-hides the target-only sections** (8, 10, 12) — a
dataset with no prediction target has no class distribution and no leakage risk.

### Read-only guarantee

The route docstring states it plainly:

> *"A read-only, dynamically-computed exploration of all four managed datasets.
> It never mutates a file, calls prepare(), touches a model or writes to the
> database — it only READS the CSVs."*

### Relationship to the older static EDA

There are **two** EDA facilities, deliberately kept separate:

| | Interactive EDA | Static EDA |
|---|---|---|
| Location | `/admin/eda` | ML Management → "Run Exploratory Data Analysis" |
| Engine | `app/eda_analysis.py` | `eda.py` |
| Output | Live JSON → Chart.js | 12 PNG files in `eda_output/` + `EDA_REPORT.md` |
| Recomputed | On every fingerprint change | Only when you run the task |

**Note:** `EDA_REPORT.md` is currently stale (it reports 467 Rice rows; the file
now has 2,153). Re-run the EDA task to refresh it.

### Limitations

- Correlations describe **observed** statistics only — the page states they are
  not evidence of causation.
- Charts are computed per dataset; there is no cross-dataset comparison view.

### Relationship to the next page

With the data understood, move to **Data Preparation** to see how it becomes
model-ready.

---

## Step 7 — Data Preparation — `/admin/data-preparation`

*CRISP-DM Phase 3*

### Purpose

Explain, in full, **how a raw dataset becomes a model-ready training table**.
Read-only.

### When to use it

Before retraining, and whenever you need to explain feature engineering.

### Files and routes

| Item | Location |
|---|---|
| Page | `admin.data_preparation_page` — `GET /admin/data-preparation` |
| Data | `GET /admin/data-preparation/<key>/data` |
| Engine | `app/data_preparation_analysis.py` |
| Template | `templates/admin_data_preparation.html` |
| JavaScript | `static/js/data_preparation_dashboard.js` |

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
| 8 | **Feature Engineering Registry** | |
| 9 | **Feature Selection & Exclusion** | |
| 10 | **Target Variable Construction** | |
| 11 | Encoding & Scaling | |
| 12 | Prepared Dataset Preview | |
| 13 | **Readiness Assessment** | ✓ |
| 14 | Warnings & Limitations | |
| 15 | Data Lineage & Reproducibility | |
| 16 | Research Summary | ✓ |

### §8 — Feature Engineering Registry

The four engineered features with their **real formulas, imported from
`src/feature_engineering.py`**, not re-typed:

| Feature | Formula | Rationale |
|---|---|---|
| `temp_range` | `tempmax − tempmin` | Large daily swings stress crops, raising fungal vulnerability |
| `humidity_risk` | `< 70 → 0`, `70–84 → 1`, `≥ 85 → 2` | Fungal/bacterial diseases thrive above ~80 % |
| `season` | `Jun–Nov → 1 (Wet)`, else `0 (Dry)` | Bataan climate pattern |
| `growth_stage_enc` | ordinal per crop | Heading and Flowering are highest-risk stages |

### §10 — Target Variable Construction

Explains the two severity modes implemented in `add_severity()`:

**Causal mode (currently in use).** The generator produces `severity` as a
**latent cause**; `Area_Affected` is its downstream **effect**. The column is
passed through as-is.

**Legacy quantile mode (fallback only).** If a dataset carries no `severity`
column, severity is derived from the 33rd/66th percentiles of `Area_Affected`.

**Why this matters — memorise this sentence:**

> *"The old approach was tautological: it defined severity by binning the very
> quantity severity was supposed to explain. The causal generator ended that —
> severity is now the cause and area is the effect."*

An audit record of the method and thresholds is saved to
`models/severity_thresholds.pkl` either way.

### §13 — Readiness Assessment

Eight concrete checks:

| Check | Passes when |
|---|---|
| Schema matches contract | Columns present in the exact expected order |
| Output file readable | The prepared CSV parses |
| Minimum usable rows | ≥ 100 rows (`MIN_TRAIN_ROWS`) |
| Target available | `severity` is present |
| More than one target class | ≥ 2 distinct severity values |
| All training features present | Every feature in `ML_FEATURES_OF` exists |
| **Leakage-safe feature set** | `Area_Affected` is **not** among the features |
| Prepared fingerprint current | The active model matches the file on disk |

**Current state: averaging 92 % readiness across the three crop tables.**

The score note is explicit: *"The summary score is simply passed ÷ applicable
checks — every underlying check is shown above."* No opaque composite.

### Deep links, not duplicate buttons

The "Prepare" and "Retrain" buttons on this page **navigate to Dataset Management
and ML Management**. There is no second write path. The route comment says so:

> *"It never mutates: the 'Prepare'/'Retrain' buttons on the page deep-link to the
> existing Dataset Management / ML Management routes, which keep all their
> confirmation, authorization, fingerprint and audit behaviour."*

### Caching

Keyed by dataset fingerprints **and** active model versions — an import *or* a
retrain invalidates it.

### Relationship to the next page

Once the readiness assessment passes, retrain in **ML Management**.

---

## Step 8 — ML Management — `/admin/ml` ⭐

**The most impressive admin page in the system.**

### Purpose

Run the real pipeline scripts, watch them execute live, and version the results.

### When to use it

Only when a dataset shows **Ready to Retrain**. Retraining is a deliberate,
explicit action — never automatic.

### Files and routes

| Item | Location |
|---|---|
| Page | `admin.ml_page` — `GET /admin/ml` |
| Run | `admin.ml_run` — `POST /admin/ml/run/<task>` |
| Status | `admin.ml_status` — `GET /admin/ml/status` |
| Results | `admin.ml_results` — `GET /admin/ml/results/<task>` |
| EDA image | `GET /admin/ml/eda/<filename>` |
| EDA report | `GET /admin/ml/eda-report` |
| Engine | `app/mlops.py` (759 lines) |
| Dispatcher | `scripts/run_admin_task.py` |
| Template | `templates/admin_ml.html` |
| JavaScript | `static/js/admin_ml.js` |
| Logs | `logs/ml/<task>_<timestamp>.log` |

### Page layout, top to bottom

1. **Run Console** — hidden until a task starts
2. **Run Results** — real artifacts from the finished run
3. **Current Model Performance** — the six-model metric table
4. **Training Readiness** — per-track status and the retrain button
5. **Pipeline Operations** — six task cards
6. **Model Version History** — the archive

### The six tasks

| Task key | Label | Runs | Warning |
|---|---|---|---|
| `eda` | Run Exploratory Data Analysis | `eda.py` | none — read-only |
| `preprocess` | Run Data Preprocessing | `src/data_preprocessing.py` | none |
| `features` | Run Feature Engineering | `src/feature_engineering.py` | ⚠️ *"This OVERWRITES the Rice Training Dataset — any records added or edited manually in Dataset Management will be replaced by the regenerated file. A dataset backup is created first."* |
| `train_rice` | Train Rice Model (Decision Tree) | `train_model.py` + `evaluate_model.py` | ⚠️ replaces the production Rice models |
| `train_crops` | Train Mango & Eggplant Models (Random Forest) | `src/train_crop_rf.py` | ⚠️ replaces the production crop models |
| `evaluate` | Evaluate Rice Models | `src/evaluate_model.py` | none |

**Note on `train_crops`:** the existing script trains both crops together, so
they are retrained as one operation. This is disclosed in the task description
rather than faked as two separate buttons.

### What is deliberately NOT here

`src/build_pest_dataset.py` and `src/build_crop_datasets.py` — the **synthetic
data generators** — are **not** in `mlops.TASKS`. Nobody can regenerate the
training data from a browser. This is an intentional integrity boundary and a
strong defense point.

### What "Run" actually does

```
POST /admin/ml/run/<task>
 │
 ├─ 1. Single-job lock
 │      "Another operation (<label>) is still running. Please wait for it
 │       to finish."
 │
 ├─ 2. Log file created: logs/ml/<task>_<stamp>.log
 │
 ├─ 3. Model rollback snapshot (training tasks only)
 │      → models/versions/_rollback_<track>/
 │
 ├─ 4. Timestamped backup of EVERY output file the task may overwrite
 │      → backups/ml_runs/<task>_<stamp>/  (preserving relative subpaths)
 │
 ├─ 5. If the task rebuilds a managed dataset → dataset backup too
 │
 ├─ 6. Audit row: "ML Task Start: <label>"
 │
 ├─ 7. subprocess.Popen([sys.executable, '-u',
 │                       'scripts/run_admin_task.py', task])
 │      ↑ a REAL separate process — the web app never imports training code
 │
 ├─ 8. proc.wait() → exit code
 │      non-zero → status 'Failed', detail "exit code N — see log …"
 │
 ├─ 9. phase becomes 'verifying' → _verify_outputs(task, start_ts)
 │      every expected file must EXIST and have mtime >= run start
 │      ↑ EXIT CODE 0 ALONE IS NEVER ENOUGH
 │
 ├─ 10a. Verified → _archive_version(track, user)
 │        copies the model files into models/versions/<label>/
 │        UPDATE model_versions SET active = 0 WHERE track = ?
 │        INSERT a new row with active = 1 + dataset fingerprints
 │
 ├─ 10b. Failed → _rollback(track, snapshot) or _restore_outputs(backup)
 │        detail gains " — previous models restored"
 │
 ├─ 11. _clear_prediction_caches()
 │
 └─ 12. Audit row: "ML Task Finish: <label>" with status + detail
```

### ⭐ The live console is genuinely live

`static/js/admin_ml.js` polls `GET /admin/ml/status` **every 1 second**. The file
header states the guarantee:

> *"Nothing here is simulated: steps advance only when the real subprocess log
> (streamed via /admin/ml/status) contains each script's own marker lines,
> timestamps are the actual arrival time of each log line, and every value in the
> results panel comes from /admin/ml/results/\<task\>, which reads the artifacts
> the pipeline scripts themselves wrote."*

Each step in the timeline has a regex matching a marker line the script really
prints:

```javascript
const TASK_STEPS = {
  eda: {
    pre: [
      { label: 'Loading dataset',       re: /^\s*LOAD\s*$/ },
      { label: 'Computing statistics',  re: /^\s*AGGREGATE\s*$/ },
      { label: 'Generating charts',     re: /^\s*PLOTS\s*$/ },
    ], ...
```

**If challenged, open `logs/ml/*.log` and show the marker lines.** There is no
`setTimeout` faking progress anywhere.

### `TASK_OUTPUTS` vs `TASK_VERIFY` — a subtle but important distinction

| Constant | Scope | Drives |
|---|---|---|
| `TASK_OUTPUTS` | **Broad** — includes companion files | The pre-run backup |
| `TASK_VERIFY` | **Narrow** — only files the run itself rewrites | The freshness check |

The code explains why:

> *"Freshness verification checks only the files the run itself rewrites.
> TASK_OUTPUTS above stays broader on purpose: it drives the pre-run backup, which
> must also cover companion files (e.g. pest_categories.pkl belongs to the rice
> track archive but is written by feature engineering, and the eggplant pest files
> are only written when >1 pest class exists)."*

Getting this wrong would cause false failures — a run marked failed for not
touching a file it was never going to touch.

### Training Readiness panel

Per track, from `mlops.training_readiness()`:

| Model status | Badge colour | Meaning |
|---|---|---|
| **Active** | green | Model matches its dataset |
| **Needs Retraining** | orange | A source dataset changed |
| **Training** | blue | A run is in progress for this track |
| **Training Failed** | red | The last run for this track failed |

The button text is context-aware: **"Retrain now"** (orange) when a dataset
changed, otherwise **"Train / Re-run"** (outline).

### Model Version History

From the `model_versions` table — **10 rows currently**. Columns: version label,
models, trained date, trained by, key metrics, Active/Archived badge.

**Active versions:** `rice_v20260722_162643` and `crops_v20260717_131248`.
Physical archives live in `models/versions/<label>/`.

### Run Results panel

After a successful run, `GET /admin/ml/results/<task>` returns the **real
artifacts**:

| Task | Results shown |
|---|---|
| `eda` | 12 chart files with size and modification time, plus the report file |
| `preprocess` | raw pest rows, raw weather rows, output rows, columns, rows removed |
| `features` | rows, columns, **the list of newly created columns**, and the three encoder artifacts |
| `train_rice` / `evaluate` | the full metrics report, class labels for the confusion matrices, dataset row count |
| `train_crops` | the full crop metrics report |

### Error messages

| Condition | Message |
|---|---|
| Job already running | *"Another operation (\<label\>) is still running. Please wait for it to finish."* |
| Unknown task | *"Unknown task."* + redirect (HTTP 302) |
| Non-zero exit | *"exit code N — see log \<file\>"* |
| Verification failure | *"output verification failed: \<problem\>"* + automatic restore |
| Archive failure | *"trained OK but version archive failed: \<error\>"* |

### Limitations

- **One job at a time.** A second request is declined, not queued.
- No cancel button — a running subprocess must finish or the process must be
  killed externally.
- Training is synchronous inside its background thread; there is no distributed
  queue (no Celery/Redis by design).

### Common mistakes

- Expecting a dataset edit to change predictions immediately. It does not — you
  must explicitly retrain. The Dataset Management advisory banner says so.
- Pressing **Run Feature Engineering** casually. See [Demo Hazards](#18-demo-hazards).

### Relationship to the next page

After training, interpret the result in **Model Understanding**.

---

## Step 9 — Model Understanding — `/admin/model-understanding`

*CRISP-DM Phase 4*

### Purpose

Explain each trained model — how it was built, why that algorithm, how it was
trained and evaluated, how reliable it is, and what it cannot do.

### When to use it

After every retrain, and while rehearsing your defense.

### Files and routes

| Item | Location |
|---|---|
| Page | `admin.model_understanding_page` — `GET /admin/model-understanding` |
| Data | `GET /admin/model-understanding/<track>/data` (`rice` \| `mango` \| `eggplant`) |
| Figure | `GET /admin/model-understanding/figure/<name>` |
| Export | `GET /admin/model-understanding/<track>/export/<kind>` |
| Engine | `app/model_analysis.py` |
| Template | `templates/admin_model_understanding.html` |
| JavaScript | `static/js/model_understanding_dashboard.js` |

### The read-only guarantee

From the module docstring:

> *"It **reads** the metric reports the training pipeline already produced and
> derives only the few breakdowns that are not stored (per-class
> precision/recall/F1 from the saved confusion matrices, TP/FP/TN/FN, training
> duration from the audit log, model file sizes). It NEVER trains, retrains, loads
> or scores a model, recomputes an existing metric, or writes to models/data/DB."*

### The 16 sections

| # | Section | Open |
|---|---|---|
| 1 | Model Overview | ✓ |
| 2 | **Why This Algorithm?** | |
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

### §2 — Why This Algorithm? (memorise both answers)

**Decision Tree for Rice:**

> *"A single Decision Tree was chosen for Rice because the Rice table is small and
> the thesis prioritises an interpretable, fully auditable decision path a
> Municipal Agriculture Office can inspect and defend."*

| Advantages | Limitations |
|---|---|
| Fully interpretable — the exact split path can be read and explained | Higher variance — a single tree can change with small data changes |
| No feature scaling required (threshold splits) | Can overfit without a depth limit (bounded here at 5–6) |
| Fast to train and to predict | Weaker on the rarest, hardest multi-class boundaries |
| Handles mixed numeric/ordinal features directly | |

**Random Forest for Mango and Eggplant:**

> *"A Random Forest was chosen for Mango and Eggplant because their tables are
> larger and multi-class, and the ensemble of bootstrapped trees gives more
> stable, better-calibrated probabilities than a single tree, while
> class_weight='balanced' respects the natural class imbalance."*

### §3 — Training Configuration

| | Rice (Decision Tree) | Mango / Eggplant (Random Forest) |
|---|---|---|
| Hyperparameters | `max_depth=6` (pest) / `5` (severity), `min_samples_split=4`, `min_samples_leaf=2`, `random_state=42` | `n_estimators=300`, `max_depth=None`, `min_samples_split=4`, `min_samples_leaf=2`, `max_features='sqrt'`, `class_weight='balanced'`, `random_state=42`, `n_jobs=-1` |
| Calibration | none | `CalibratedClassifierCV(method='sigmoid', cv=5)` |
| Split | 80 % train / 20 % test, stratified | identical |
| Cross-validation | 5-fold `StratifiedKFold(shuffle=True, random_state=42)` | identical |
| Features | the same 10 | the same 10 |
| Source module | `src/train_model.py` | `src/train_crop_rf.py` |

**Implementation note.** The Random Forest hyperparameters are **read from
`models/rf_params.json`**, not hardcoded in the UI. If the training script
changes them, this page changes with it.

### ⭐ §9 — Overfitting Analysis (its honesty is the point)

The pipeline **does not record training accuracy**, so a true train-vs-test gap
is impossible to compute. Rather than fabricate one, the engine uses a
**cross-validation-vs-test proxy** and discloses it:

> *"Training accuracy is not recorded by the pipeline, so this uses a
> cross-validation-vs-test proxy rather than a train-vs-test gap."*

Four verdicts:

| Verdict | Condition |
|---|---|
| **Test split looks optimistic** | gap > 0.12 — trust the CV mean |
| **Possible underfitting / hard problem** | both CV and test < 0.55 |
| **Healthy generalisation** | \|gap\| ≤ 0.07 and CV std ≤ 0.08 |
| **Watch fold variance** | anything else |

**This is exactly what a panel wants to hear:** a system that says *"I cannot
measure that; here is the proxy I use instead."*

### §10 — Model Comparison

**Rice** — a genuine head-to-head from `models/model_comparison.json`
(Decision Tree vs balanced Decision Tree vs Random Forest), plus **seven
pre-rendered figures** from `comparison_output/`:

1. Pest models — accuracy / precision / recall / F1
2. Severity models — same metrics
3. Cross-validation comparison
4. Pest feature importance
5. Severity feature importance
6. Pest confusion matrices
7. Severity confusion matrices

**Mango / Eggplant** — honestly reports *"No head-to-head algorithm comparison is
stored for the crop Random Forests"* and instead shows the **calibration
improvement**:

| Model | Log-loss before → after | Brier before → after |
|---|---|---|
| Mango pest | 0.1189 → 0.1148 | 0.0466 → 0.0406 |
| Mango severity | 0.0952 → 0.0658 | 0.0362 → 0.0212 |
| Eggplant pest | 0.0905 → 0.0972 | 0.0337 → 0.0244 |
| Eggplant severity | 0.1314 → 0.1465 | 0.0610 → 0.0652 |

Note that two of the four log-loss values got slightly *worse* while the Brier
scores improved. The system reports both honestly rather than cherry-picking.

### §15 — Export

Four downloadable reports per track: `summary`, `evaluation`, `training`
(Markdown) and `metrics_csv` (CSV). Generated from already-computed metrics —
**no model is regenerated**. Each writes one audit row (`Model Report Export`).

### Security note on `/figure/<name>`

```python
safe = secure_filename(name)
full = os.path.join(comp_dir, safe)
if (not safe.lower().endswith('.png')
        or os.path.dirname(os.path.abspath(full)) != os.path.abspath(comp_dir)
        or not os.path.exists(full)):
    abort(404)
```

Suffix check + path containment. **Verified:** an arbitrary name returns 404.

### Error conditions

| Condition | Result |
|---|---|
| Invalid track (e.g. `corn`) | **404** |
| Invalid export kind | **404** |
| Non-PNG or traversal on `/figure/` | **404** |

### Caching

Keyed by active model-version labels **plus** primary model-file modification
times, so a retrain invalidates it automatically.

### Relationship to the next page

With the models understood, explain individual predictions in **Prediction
Intelligence**.

---

## Step 10 — Prediction Intelligence — `/admin/prediction-intelligence`

*CRISP-DM Phase 5*

### Purpose

Answer *"why did the model predict this?"* for any prediction **already stored**
in the database.

### When to use it

When asked *"can you explain one specific prediction?"*

### Files and routes

| Item | Location |
|---|---|
| Page | `admin.prediction_intelligence_page` — `GET /admin/prediction-intelligence` |
| Selector list | `GET /admin/prediction-intelligence/list` (optional `?q=`, limit 200) |
| Data | `GET /admin/prediction-intelligence/<pid>/data` |
| Export | `GET /admin/prediction-intelligence/<pid>/export/<kind>` |
| Engine | `app/prediction_analysis.py` |
| Template | `templates/admin_prediction_intelligence.html` |
| JavaScript | `static/js/prediction_intelligence_dashboard.js` |

### Inputs

A searchable selector listing recent predictions. `?q=` searches crop, pest and
barangay. **113 predictions available (as verified during the July 29, 2026 system audit).**

### The 10 sections

| # | Section | Open |
|---|---|---|
| 1 | Prediction Summary | ✓ |
| 2 | Prediction Explanation | ✓ |
| 3 | Feature Contribution | |
| 4 | Prediction Confidence | |
| 5 | **Similar Historical Records** | |
| 6 | **Decision Support** | ✓ |
| 7 | Prediction Reliability | |
| 8 | Prediction Lineage | |
| 9 | Research Notes | |
| 10 | Export | |

### ⭐ The critical guarantee — the model is never re-run

From the module docstring:

> *"100 % READ-ONLY and STRICTLY ADDITIVE. It NEVER trains, re-runs the model
> (no `model.predict`, no `.pkl` load), modifies a prediction/dataset/model, or
> writes to the database (the export route logs one audit row by design)."*

Everything is composed from four **existing** sources:

1. The **stored row** in `predictions`
2. The project's own **pure generator functions**, imported not reimplemented:
   `predict._build_explanation`, `predict._get_pest_advice`,
   `rule_based._build_mango_explanation`, `rule_based._MANGO_PEST_ADVICE`,
   `rule_based._EGGPLANT_PEST_ADVICE`
3. The **stored feature importances** from the metric reports
4. The **prepared training CSVs**, for the neighbour search

### §3 — Feature Contribution (read the disclaimer carefully)

Bars show the model's **global** feature importance; the values beside them are
**this prediction's actual inputs**. The note is explicit:

> *"Bars show the trained model's GLOBAL feature importance; the values beside
> them are this prediction's actual inputs. This is importance × context, not a
> per-prediction attribution."*

**There is no fabricated SHAP or LIME.** If asked *"do you have per-prediction
attribution?"* the honest answer is:

> *"No. We show global importance alongside the actual inputs, and we label it as
> such, rather than inventing an attribution method we did not implement."*

That is a stronger answer than a fake SHAP plot.

### ⭐ §5 — Similar Historical Records (real computation)

A **normalised nearest-neighbour** search over the prepared training table:

```python
SIM_FEATURES = ['temp', 'tempmax', 'tempmin', 'humidity', 'rainfall',
                'Month', 'growth_stage_enc']

stds = {c: (sub[c].std() or 1.0) for c in cols}   # normalise by std
dist = sqrt( Σ ((value − query) / std)² )         # Euclidean in z-space
nearest = sub.nsmallest(k, '_dist')               # top 8
```

Returns each neighbour's year, pest, severity, temperature, humidity, rainfall,
growth stage and a **similarity percentage**, plus an **agreement ratio** — how
many of the eight neighbours carry the same pest as the prediction (e.g. "6/8").

Disclosed honestly:

> *"Similarity is illustrative (the training data is partly synthetic); it is not
> field-proven ground truth."*

### §4 — Prediction Confidence

Three bands, plus an out-of-distribution check against `training_ranges.json`:

| Band | Range | Interpretation |
|---|---|---|
| **High** | ≥ 85 % | "strongly decided on this class … not certainty of the field outcome" |
| **Moderate** | ≥ 60 % | "treat as a leading indicator and confirm in the field" |
| **Low** | < 60 % | "rely on field scouting before acting" |
| **Unknown** | `NULL` | no confidence was recorded (rule-based fallback) |

And the crucial line:

> *"Confidence is the model's own probability for the chosen class; it does not
> measure real-world accuracy, which is reported separately under Prediction
> Reliability."*

### §10 — Export

Markdown report or CSV. One audit row each (`Prediction Report Export`).

### Error conditions

| Condition | Result |
|---|---|
| Nonexistent prediction id | **404** |
| Invalid export kind (e.g. `pdf`) | **404** |

### Caching

Keyed by prediction id **+** dataset fingerprints **+** active model versions.
The prediction row is immutable, but a retrain or dataset change refreshes the
reliability and similar-records context.

### Common gotcha

Predictions made through the rule-based fallback have `confidence = NULL`, so the
band shows **"Unknown."** **14 of the 98 rows are like this.**

### Relationship to the next page

With individual predictions explained, compose everything in **Research
Validation**.

---

## Step 11 — Research Validation & Reporting — `/admin/research-validation`

*CRISP-DM Phase 6*

### Purpose

One page that composes every earlier phase into a single research-validation
view.

### When to use it

**The centrepiece of your defense.** Export the `thesis_defense` report
beforehand.

### Files and routes

| Item | Location |
|---|---|
| Page | `admin.research_validation_page` — `GET /admin/research-validation` |
| Data | `GET /admin/research-validation/data` |
| Export | `GET /admin/research-validation/export/<kind>` — **7 kinds** |
| Engine | `app/research_analysis.py` |
| Template | `templates/admin_research_validation.html` |
| JavaScript | `static/js/research_validation_dashboard.js` |

### It is a pure aggregator

From the docstring:

> *"It is an AGGREGATOR — it introduces no new statistical/model computation. It
> REUSES the existing read-only engines and metric reports and formats /
> summarises / validates their output."*

It calls `dataset_profile` (×4), `data_preparation_analysis` (×3),
`model_analysis` (×3) and `mlops`, then formats the results. Nothing else.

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

### §6 — Research Validation (live values, verified)

| Check | Status | Detail |
|---|---|---|
| Dataset validation | ✅ **Passed** | Average validity **100.0 %** across the three crop training tables |
| Preparation quality | ✅ **Passed** | Average dataset readiness **92 %** |
| Model quality (cross-validation) | ✅ **Passed** | Average cross-validated pest accuracy **85.3 %** — *"Rice is a harder 6-class problem; the crop models score higher."* |
| Prediction confidence | ✅ **Passed** | **84** recorded predictions, average confidence **80.0 %** |
| Model currency | ✅ **Passed** | All active models match their training datasets |
| Local coverage | ✅ **Passed** | Balanga City across Rice, Mango and Eggplant with real NASA POWER weather |

**Overall Readiness: 100 % (6/6) — Research status "Validated — defence-ready."**

The score formula is stated on the page: *"The overall readiness score is passed
÷ total checks; every underlying check is shown."* No opaque composite.

**Note the honest self-criticism** built into the third check — the system
pre-empts the obvious attack on Rice's lower score before a panelist raises it.

### §10 — Thesis Defense Summary (nine pre-written answers)

| Item | Content |
|---|---|
| Research objective | Predict pest and crop-disease outbreaks for Rice, Mango and Eggplant in Balanga City, Bataan to support local agricultural decision-making |
| Methodology | CRISP-DM across six phases, each surfaced as an admin module |
| Dataset | Hybrid tables of real Agriculture Office anchors + documented synthetic augmentation over real NASA POWER (2014–2024) weather |
| Machine learning | An interpretable Decision Tree for Rice and calibrated, class-weighted Random Forests for Mango and Eggplant, each predicting class and severity from 10 engineered features |
| Results | Cross-validated performance per model with confusion matrices and per-class metrics; readiness 100 % (6/6) |
| Validation | Five dimensions each checked and shown transparently — no single opaque score |
| Conclusions | A transparent, reproducible, explainable localized DSS; the crop forests are strong, the 6-class Rice problem is honestly harder at this data size |
| Limitations | Localized scope, scarce real records, synthetic augmentation, weather-only signal, educational decision support |
| Future work | More real field records for rare classes, additional agronomic features (soil / irrigation / cultivar), operational deployment hardening |

**Read this section before your defense. It is literally your script.**

### §9 — Seven exportable reports

`research_summary` · `dataset_summary` · `model_summary` ·
`validation_summary` · `prediction_summary` · `experiment_history` ·
`thesis_defense`

Markdown or CSV. Each writes one audit row (`Research Report Export`).

### Canonical strings defined here

```python
RESEARCH_TITLE = ('Predictive Modeling for Pest and Crop Disease Outbreaks Using '
                  'Data Science: A Localized Study in Balanga City, Bataan')
SYSTEM_VERSION = '6.0'
STUDY_AREA     = 'Balanga City, Bataan, Philippines'
```

### The 98 vs 84 discrepancy

The Overview reports **113 predictions**; the confidence check reports **99**.
This is not a bug: 14 rows have `NULL` confidence because they came from the
rule-based fallback, which returns no probability. Be ready to explain it.

### Caching

Keyed by all dataset fingerprints + active versions + prediction count — it
refreshes on any import, retrain, or new prediction.

### Relationship to the next page

Finish with the engineering readiness check in **System Excellence**.

---

## Step 12 — System Excellence & Deployment Readiness — `/admin/system-excellence`

*Phase 7 — engineering, not machine learning*

### Purpose

Verify the whole platform is healthy, complete, consistent and deployment-ready.

### When to use it

Final pre-defense check. Export the release report.

### Files and routes

| Item | Location |
|---|---|
| Page | `admin.system_excellence_page` — `GET /admin/system-excellence` |
| Data | `GET /admin/system-excellence/data` |
| Doc viewer | `GET /admin/system-excellence/doc/<name>` (whitelisted) |
| Export | `GET /admin/system-excellence/export/<kind>` |
| Engine | `app/system_health.py` |
| Template | `templates/admin_system_excellence.html` |
| JavaScript | `static/js/system_excellence_dashboard.js` |

### The 10 sections

| # | Section | Open |
|---|---|---|
| 1 | **System Health Overview** | ✓ |
| 2 | Performance Dashboard | |
| 3 | Data Integrity | |
| 4 | System Diagnostics | |
| 5 | **Deployment Readiness** | ✓ |
| 6 | Documentation Center | |
| 7 | Maintenance Center | |
| 8 | System Metrics | |
| 9 | Thesis Defense Mode | |
| 10 | **Final Release Checklist** | ✓ |

### Live results (verified)

| Section | Result |
|---|---|
| **Data Integrity** | **Healthy — 24/24 passed** |
| **System Diagnostics** | **Healthy — 8/8 passed** |
| **Deployment Readiness** | **100 % (7/7)** |
| **Final Release Checklist** | **100 % (9/9) — "RC1 — Ready for defence"** |
| Total storage | **302.1 MB** |

**Data Integrity covers:** 4 managed datasets present · 3 prepared tables ·
both model file sets complete · 5 report JSONs parse · 12 EDA PNGs · 7 comparison
PNGs · EDA report · comparison report · fingerprints computable for all four
datasets · version match per crop.

**System Diagnostics covers:** models present and non-empty (*not executed*) ·
datasets readable (header read only) · prediction pipeline files present
(*not run*) · training outputs present · research documentation present ·
fingerprints available · file permissions · configuration (secret key set,
`FLASK_DEBUG` state).

### Two honest "no baseline yet" results

Mango and Eggplant version-match report *"no baseline yet"* because
`crops_v20260717_131248` was archived **before** the `dataset_fingerprint` column
existed, so its stored value is `NULL`. The system reports this truthfully
instead of guessing. **Retraining the crops track once would clear it.**

### Documentation Center

Serves **7 whitelisted** root Markdown files:

| File | Title |
|---|---|
| `AUTH_RBAC_DEVELOPER_AUDIT.md` | Developer Audit / Defense Walkthrough |
| `AUTH_RBAC_IMPLEMENTATION_REPORT.md` | Implementation Report |
| `PROJECT_ROADMAP.md` | Project Roadmap |
| `EDA_REPORT.md` | EDA Report (generated) |
| `MODEL_COMPARISON_REPORT.md` | Model Comparison Report |
| `DEFENSE_CODE_MAP.md` | Defense Code Map |
| `DEFENSE_CONNECTIVITY_MAP.md` | Defense Connectivity Map |

Security: `secure_filename` → whitelist membership → path containment.
**Verified:** a non-whitelisted name returns 404.

It also maps six guides that live **inside** modules rather than as files — for
example *User / Administrator Manual → built into each module + the Help panel*,
and *Glossary → Model Understanding → Help Panel*.

### Explicitly not instrumented

The engine emits a `request_latency_note` stating that per-request timings are
**not persisted**. It is listed under *Pending* in the Maintenance Center. The
system does not pretend to have observability it lacks.

### ⚠️ Known issue that must be fixed

`_s7_maintenance()` still hardcodes:

> *"Analytics (Trends & Forecast) page — Known Issue: The /analytics route can
> raise a pandas monthly-series frequency error."*

**That bug is fixed.** `src/analytics.py` now uses `s.resample('MS').sum()`, and
`/analytics` returns **200**. Move this entry from `known` to `resolved` in
`app/system_health.py` before the defense — otherwise a panelist opening this
page will see a bug that no longer exists.

### Read-only guarantee

> *"Diagnostics-only: file existence/size checks, a read-only DB integrity check
> and row counts, storage sums, a read-only dataset load-timing proxy, and REUSE
> of the already-cached Phase 2–6 engines. No new business logic."*

Grep-verified: no model load, no model execution, no training, no prediction
re-run.

### Relationship to the next page

Use the **Audit Log** as the ongoing record of everything above.

---

## Step 13 — Audit Log — `/admin/audit`

### Purpose

The immutable record of who did what, when, and with what outcome.

### When to use it

To prove a training run happened, to investigate failed logins, or to trace a
dataset change.

### Files and route

| Item | Location |
|---|---|
| Page | `admin.audit_page` — `GET /admin/audit` |
| Writer | `db.log_action()` — `app/db.py` |
| Template | `templates/admin_audit.html` |

### Inputs

Three dropdowns — **Action**, **Username**, **Status** — populated by
`SELECT DISTINCT` from the table itself, so they always reflect real data.
30 rows per page.

### Outputs

Columns: Timestamp · Username · Action · Target · Status · Details.
**321 rows (as verified during the July 29, 2026 system audit).**

### Actions logged

| Category | Actions |
|---|---|
| Authentication | `Login` (Success **and** Failed) · `Logout` |
| Users | `User Add` · `User Edit` · `User Delete` · `User Activate` · `User Deactivate` · `User Password Reset` |
| Datasets | `CSV Import` · `CSV Export` · `Dataset Record Add/Edit/Delete` · `Rejected Rows Download` |
| Database | `Database Backup` · `Database Backup Download` · `Database Restore` |
| ML | `ML Task Start: <label>` · `ML Task Finish: <label>` |
| Exports | `Model Report Export` · `Prediction Report Export` · `Research Report Export` · `System Report Export` |

### Two design details

**1. Auditing can never break the action it audits.**

```python
try:
    conn = get_db()
    conn.execute("INSERT INTO audit_log (…) VALUES (…)")
    conn.commit()
    conn.close()
except sqlite3.Error:
    pass
```

Best-effort by design. A failing audit write must never roll back a successful
user action.

**2. It works outside a request context.** Background training threads have no
Flask `session`, so:

```python
if username is None:
    try:
        username = session.get('username') or 'anonymous'
    except RuntimeError:      # outside a request context
        username = 'system'
```

This is why ML task rows carry the correct username — `mlops` passes it
explicitly.

### Limitations

- Append-only **in practice** but **not cryptographically tamper-proof**. Anyone
  with filesystem access to `predictions.db` could edit it.
- No UI can delete a row.
- No retention policy or automatic purge.
- No export — the log is viewable but not downloadable.

---

## 17. The Write Boundary

**The single most important structural claim about the admin suite.**

### Only four pages can write anything

| Page | What it writes |
|---|---|
| **Dataset Management** | CSV files, dataset backups, state JSON |
| **ML Management** | `.pkl` models, metric JSONs, `model_versions` rows |
| **User Management** | The `users` table |
| **Backup & Restore** | Replaces `predictions.db` |

### Nine pages are provably read-only

Dataset Intelligence · Data Understanding (EDA) · Data Preparation ·
Model Understanding · Prediction Intelligence · Research Validation ·
System Excellence · Audit Log · (plus the dataset status/profile/export JSON
endpoints)

Every one of their engines carries an explicit read-only guarantee in its
docstring, and each was grep-verified: no model load, no `train`, no `predict`,
no file write.

**The single exception, disclosed by design:** the 14 export routes each write
**one** `audit_log` row, because downloading a report is an auditable action.
Each engine states this in its own docstring.

---

## 18. Demo Hazards

**Do not press these live during your defense.**

| Button | Why | Consequence |
|---|---|---|
| **ML Management → Run Feature Engineering** | It rebuilds `features.csv` from `merged_data.csv` | Reverts the Rice dataset from **2,153 rows to 467**, flipping the model to "Needs Retraining" mid-demo |
| **ML Management → Train Mango & Eggplant** | Safe, but slow | ~70 seconds of dead air in front of a panel |
| **Backup & Restore → Restore** | Requires typing `RESTORE` | If the uploaded snapshot lacks your account, you are signed out mid-demo |
| **User Management → Delete** on your own row | Blocked, but noisy | Produces a warning flash you must explain |

### Pre-defense checklist

- [ ] Take a database backup (2 seconds, removes an entire category of risk)
- [ ] Fix the stale Known Issue in `app/system_health.py`
- [ ] Re-run the EDA task to refresh `EDA_REPORT.md` (467 → 2,153 rows)
- [ ] Decide what to do with the legacy `Corn` prediction row
- [ ] Optionally retrain the crops track once to clear "no baseline yet"
- [ ] Make 2–3 fresh predictions so the Dashboard and map have live data

---

## 19. Thesis Defense Notes

### 19.1 The admin demonstration script (8 minutes)

1. **Show the Administration menu** — five groups, thirteen pages. One sentence:
   *"Every CRISP-DM phase is a navigable module, not just a chapter in the
   paper."*
2. **Dataset Management** — point at the four status badges. Explain the
   fingerprint system in one sentence: *"The status is computed by comparing the
   file's SHA-256 against the hash recorded when the model was trained, so the
   system can prove whether the deployed model matches the data on disk."*
3. **Dataset Intelligence** — the four quality scores, all computed. 100 %
   validity.
4. **Data Understanding → §12 Data Leakage Screening** — read the structural
   note aloud. This pre-empts the tautology question.
5. **Data Preparation → §13 Readiness Assessment** — eight checks, including
   "leakage-safe feature set."
6. **ML Management** — do **not** run a task. Instead point at the version
   history, the readiness badges, and explain output verification: *"Exit code
   zero is never enough — every expected file must exist and have been rewritten
   by that run, or the whole run is rolled back."*
7. **Model Understanding → §9 Overfitting Analysis** — read the disclosure aloud.
8. **Prediction Intelligence** — pick a prediction, show §5 Similar Historical
   Records and its agreement ratio, and §3's honest "not a per-prediction
   attribution" note.
9. **Research Validation** — 100 %, 6/6, and the Thesis Defense Summary.
10. **System Excellence** — RC1, 9/9.

### 19.2 Questions you will be asked

**Q: "How do you know the deployed model matches your data?"**
> Every dataset file is hashed with SHA-256. When a model is trained, those
> hashes are recorded into the `model_versions` table alongside the version. The
> status badge on Dataset Management is a live comparison of the stored hash
> against the file on disk. If they diverge, the badge reads "Ready to Retrain"
> and ML Management offers a "Retrain now" button.

**Q: "Could an administrator corrupt the training data?"**
> Not silently. Every mutation takes a timestamped backup first, validates the
> row against the same rules the bulk importer enforces, re-derives every
> engineered column from the authoritative feature module, writes atomically, and
> verifies the result by reopening the file. If any stage fails, the previous
> file is restored. And the synthetic data generators are not exposed in the web
> interface at all.

**Q: "Is the training console real, or an animation?"**
> Real. It polls a status endpoint every second that streams the actual
> subprocess log. Each step advances only when its specific marker string appears
> in that log — the regexes were written against real log files, which are on
> disk under `logs/ml/`. I can open one and show the marker lines.

**Q: "You claim these modules are read-only. How do I know?"**
> Three ways. First, every engine's module docstring states the guarantee
> explicitly. Second, they were grep-verified for model loads, training calls and
> file writes. Third, structurally: the engines emit JSON dicts and never touch
> the filesystem or the database except to read. The only write is one audit row
> per export, which is disclosed in each docstring.

**Q: "Why is there no per-prediction explanation like SHAP?"**
> Because we did not implement one, and inventing an attribution would be
> dishonest. What the system shows instead is the model's global feature
> importance alongside that prediction's actual inputs, explicitly labelled as
> "importance × context, not a per-prediction attribution," plus a genuine
> nearest-neighbour search over the training data with a disclosed agreement
> ratio.

**Q: "What happens if training fails halfway?"**
> The run is caught at three levels. The model files were snapshotted before it
> started, every output file it might overwrite was backed up with its relative
> path preserved, and success is only reported after every expected output is
> verified to exist and to have been rewritten by that run. On failure the
> previous models are restored and the audit row records the reason.

### 19.3 The strongest admin talking points

| Feature | Why it lands |
|---|---|
| **Dataset ↔ model fingerprinting** | Provable answer to "does the model match the data?" |
| **Output verification gates success** | Exit code 0 is never trusted alone |
| **Live console driven by real log markers** | Nothing is simulated; the logs are on disk |
| **Data leakage screening with a structural note** | Pre-empts the tautology attack |
| **Overfitting analysis that admits its own limit** | A CV-vs-test proxy, honestly labelled |
| **Six CRISP-DM phases as navigable modules** | Methodology demonstrated, not just claimed |
| **Nine of thirteen pages provably read-only** | A clean, defensible write boundary |
| **Lockout is mathematically impossible** | Five UI guards plus a database-level reseed |

### 19.4 What to disclose before being asked

- The `crops` track has no dataset fingerprint baseline (trained before the
  feature existed) — the system reports this honestly.
- The System Excellence Known Issue entry is stale and should be corrected.
- `EDA_REPORT.md` is stale at 467 rows.
- File locking is single-process only — acceptable for this deployment,
  documented as technical debt.
- Request latency is not instrumented, and the system says so.
- The audit log is append-only in practice but not tamper-proof.

---

## Part 3 Checklist

Confirm you can do all of the following without notes:

- [ ] Explain the single `before_request` guard and why login is checked before role
- [ ] Recite the 13-step admin working order
- [ ] Explain the shared engine → JSON → JavaScript architecture and its three consequences
- [ ] List the five user-management safety rules and the sixth database-level guarantee
- [ ] Explain why `sqlite3.backup()` is used instead of `shutil.copy`
- [ ] Walk through all twelve stages of the Import Dataset pipeline
- [ ] Explain the fingerprint system, including the `None` case
- [ ] Read the leakage structural note from memory
- [ ] Explain the causal-vs-quantile severity distinction
- [ ] Recite the 12 steps of an ML Management run
- [ ] Explain `TASK_OUTPUTS` vs `TASK_VERIFY`
- [ ] Explain the overfitting proxy and why it is a proxy
- [ ] Explain why there is no SHAP
- [ ] State the six research-validation checks and the current 100 % result
- [ ] Name the four pages that write and the nine that do not
- [ ] Name the three demo hazards

---

*Part 3 of 13 — PestDSS Developer Training Guide*
*Next: `04_Every_Page_Reference.md` — the complete route-by-route reference table
for all 61 routes.*
