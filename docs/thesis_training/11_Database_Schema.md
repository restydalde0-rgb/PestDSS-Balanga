# Part 11 — Database Schema

The complete database design of PestDSS Bataan, documented from the live database rather
than from an intended design. Every table name, column name, type, default and constraint
below was read out of `predictions.db` with `sqlite_master` and `PRAGMA table_info`, and
cross-checked against the code that creates it.

---

## Table of Contents

1. [What the schema is, and the engine that holds it](#1-what-the-schema-is-and-the-engine-that-holds-it)
2. [How the schema is created and migrated](#2-how-the-schema-is-created-and-migrated)
3. [Table-by-table description](#3-table-by-table-description)
   - [3.1 `predictions`](#31-predictions)
   - [3.2 `users`](#32-users)
   - [3.3 `audit_log`](#33-audit_log)
   - [3.4 `model_versions`](#34-model_versions)
   - [3.5 `sqlite_sequence`](#35-sqlite_sequence)
4. [Relationships and how they support the workflow](#4-relationships-and-how-they-support-the-workflow)
5. [Keys, constraints and indexes](#5-keys-constraints-and-indexes)
6. [What is deliberately NOT in the database](#6-what-is-deliberately-not-in-the-database)
7. [The schema diagram](#7-the-schema-diagram)
8. [Design evaluation and known limitations](#8-design-evaluation-and-known-limitations)
9. [How to verify this chapter yourself](#9-how-to-verify-this-chapter-yourself)
10. [Part 11 Checklist](#part-11-checklist)

---

## 1. What the schema is, and the engine that holds it

A **database schema** is the formal description of how stored data is organised — the
tables that exist, the columns in each, the type of value each column holds, and the rules
that constrain them. It is the structure that guarantees a prediction saved today can
still be read and understood months later.

### 1.1 The engine

| Property | Value |
|---|---|
| Engine | **SQLite 3** |
| Storage | a single file, `predictions.db`, at the project root |
| Accessed through | Python's standard-library `sqlite3` module |
| Object-relational mapper | **none** — SQL is written directly |
| Migration framework | **none** — migrations are guarded `ALTER TABLE` statements in code |
| Connection factory | `get_db()` — `app/db.py:16-19` |
| Path definition | `DB_PATH` — `app/__init__.py:10`, `app/db.py:13` |

**The system does not use MySQL.** It does not use PostgreSQL, SQL Server, MongoDB, or any
ORM such as SQLAlchemy or Django's models layer.

### 1.2 Why SQLite was the right choice here

- **Deployment scale matches the tool.** PestDSS serves one local government unit's
  agriculture office. SQLite handles a single-writer workload of this size comfortably; the
  live database is about 80 KB.
- **No server administration.** There is no database service to install, secure, start or
  keep running. The application opens a file.
- **Backup is a file copy.** The system's Backup and Restore feature works precisely
  because the entire database is one file — it uses SQLite's online backup API
  (`app/admin.py:715-726`) to take a consistent snapshot while the app is running.
- **Portability.** The database moves with the project folder, which matters for a thesis
  system that must be demonstrated on different machines.

**The honest trade-off:** SQLite serialises writes and is not intended for many
simultaneous writers across a network. If PestDSS were extended to serve several
municipalities concurrently, a client-server engine would be the correct migration. That
is recorded as future work in Part 13 §10, not as a present deficiency.

### 1.3 What the database is for

| Purpose | Table | What would be lost without it |
|---|---|---|
| **Prediction** | `predictions` | Forecasts would be read once and lost; no trend analysis, no dashboard, no history. |
| **Administration** | `users` | No access control; anyone could reach administrative functions. |
| **Traceability** | `audit_log` | No accountability for who changed data, trained a model, or restored a backup. |
| **Research** | `model_versions` | No way to state which model produced a result, or to reproduce it. |

---

## 2. How the schema is created and migrated

All schema definition lives in one function, `_init_db()` at **`app/__init__.py:19-130`**.
It is called by `create_app()` (`:152`) on every application start, and again immediately
after a database restore (`app/admin.py:811-812`).

Two properties make this safe to run repeatedly:

1. Every table is created with `CREATE TABLE IF NOT EXISTS`.
2. Every later column addition is guarded by first reading the existing column set with
   `PRAGMA table_info` and only issuing `ALTER TABLE ... ADD COLUMN` if the column is
   absent.

### 2.1 The migration history

The schema grew as the system grew. Four groups of columns were added after the original
design, all still visible in the code:

| Migration | Columns added | Code | Reason |
|---|---|---|---|
| 1 | `rainfall` | `app/__init__.py:42-43` | Rainfall became a user-entered model input. |
| 2 | `predicted_by` | `:46-47` | Authentication was added; predictions needed an owner. |
| 3 | 11 weather-provenance columns | `:57-71` | The Predict page gained three weather input modes and had to record which was used. |
| 4 | `model_versions.dataset_fingerprint` | `:112-114` | The system needed to state truthfully whether a deployed model still matched its dataset. |

Rows saved before a migration keep `NULL` in the new columns and are displayed as "—" in
the interface rather than as blanks or zeros.

### 2.2 The account seed

`_init_db()` finishes by guaranteeing the system cannot lock itself out
(`app/__init__.py:116-128`): it counts active administrators and, only if there are none,
creates one. This also self-heals a restored backup that predates authentication. The
default administrator username and the environment variable that overrides its password
are documented in `AUTH_RBAC_IMPLEMENTATION_REPORT.md`; no credential values are reproduced
in this thesis documentation.

---

## 3. Table-by-table description

Four application tables exist. Row counts are given as at the audit date, 2026-07-29.

---

### 3.1 `predictions`

**Purpose.** One row for every prediction the system has produced. This is the operational
heart of the database: it records what was asked, what the model answered, who asked, and
where the weather numbers came from. It is the source for the History page, the Dashboard
charts, the Trends analysis, and the administrator's Prediction Intelligence module.

| Property | Value |
|---|---|
| Primary key | `id` — INTEGER, AUTOINCREMENT |
| Columns | 26 |
| Rows at audit | 113 |
| Created by | `app/__init__.py:21-38`, extended at `:42-71` |
| Written by | `_save_prediction()` — `app/routes.py:337-372` (INSERT only) |
| Foreign keys | none |
| Indexes | none |

**Important fields, grouped by role:**

| Group | Fields | Notes |
|---|---|---|
| Identity | `id`, `created_at` | `created_at` defaults to `CURRENT_TIMESTAMP`. |
| Where and when | `crop_type`, `barangay`, `month` | `crop_type` is Rice, Mango or Eggplant; `barangay` is one of Balanga's 25 barangays; both are validated server-side against whitelists (`app/routes.py:1137-1138`). |
| Model inputs | `temp`, `tempmax`, `tempmin`, `humidity`, `rainfall`, `growth_stage` | The six values the user supplies. These, and only these, reach the model. |
| Model outputs | `predicted_pest`, `severity`, `confidence` | `severity` is Low, Moderate or High. `confidence` is the pest probability as a percentage. |
| Accountability | `predicted_by` | The username of the account that ran the prediction. |
| Weather provenance | `weather_source`, `weather_mode`, `weather_retrieved_at`, `weather_reference_date`, `weather_reference_year`, `weather_reference_month`, `weather_modified_by_user`, `rainfall_aggregation_type`, `rainfall_period_start`, `rainfall_period_end`, `rainfall_is_partial` | Eleven columns of transparency metadata. |

**A point of research integrity worth stating explicitly.** The eleven provenance columns
record *where the environmental values came from* — typed by hand, fetched from Visual
Crossing, or read from the historical dataset. **None of them is a model feature.** The
prediction is computed only from the six input values; supplying the same six numbers from
a different source produces an identical prediction. The code says so at
`app/__init__.py:52-56`, and the provenance is deliberately assembled *after* the model has
already returned its answer (`app/routes.py:1194-1202`).

**How it supports the workflow.** A staff member submits the Predict form; the result is
displayed and simultaneously written here. From that moment the row feeds History (what was
predicted, where, by whom), the Dashboard (monthly and severity distributions), the Trends
page, and the administrator's per-prediction explanation module. Nothing in the system ever
updates or deletes a prediction row — there is no such code path — so the record is
append-only by construction.

---

### 3.2 `users`

**Purpose.** One row per account permitted to log in, defining who they are, what role they
hold, and whether the account is currently usable.

| Property | Value |
|---|---|
| Primary key | `id` — INTEGER, AUTOINCREMENT |
| Columns | 7 |
| Rows at audit | 2 |
| Created by | `app/__init__.py:73-85` |
| Written by | `app/admin.py:89` (add), `:129` (edit), `:148` (password reset), `:174` (activate/deactivate), `:198` (delete) |
| Unique constraint | `username`, case-insensitive |
| Indexes | one, implicit, from the UNIQUE constraint |

**Fields:**

| Field | Type | Constraint | Description |
|---|---|---|---|
| `id` | INTEGER | PK, AUTOINCREMENT | Internal identifier. |
| `fullname` | TEXT | NOT NULL | The person's display name. |
| `username` | TEXT | NOT NULL, UNIQUE COLLATE NOCASE | Login name. Case-insensitive, so `Admin` and `admin` cannot both exist. |
| `password_hash` | TEXT | NOT NULL | A one-way hash of the password, produced by `werkzeug.security.generate_password_hash`. The password itself is never stored and cannot be recovered from this value. |
| `role` | TEXT | NOT NULL, default `user`, CHECK IN (`admin`, `user`) | Determines access. |
| `status` | TEXT | NOT NULL, default `active`, CHECK IN (`active`, `inactive`) | Deactivation is preferred over deletion, because it preserves history. |
| `created_at` | TIMESTAMP | default CURRENT_TIMESTAMP | When the account was made. |

**How it supports the workflow.** Every request re-reads the account rather than trusting
the session cookie (`load_logged_in_user()`, `app/auth.py:21-37`). If the row has been
deleted or its `status` changed to `inactive`, the session is cleared immediately. An
administrator can therefore revoke access instantly, without waiting for the session to
expire. The `role` value drives the two access guards described in Part 13 §2.

**Safeguard.** The system refuses to remove or deactivate the last remaining active
administrator (`_count_other_active_admins`, `app/admin.py:39`), and re-seeds one if a
restored backup contains none.

---

### 3.3 `audit_log`

**Purpose.** One row per significant action, forming the system's accountability trail.

| Property | Value |
|---|---|
| Primary key | `id` — INTEGER, AUTOINCREMENT |
| Columns | 7 |
| Rows at audit | 321 |
| Created by | `app/__init__.py:86-96` |
| Written by | `log_action()` — `app/db.py:22-43`, the single writer in the whole system |
| Foreign keys | none |

**Fields:**

| Field | Type | Constraint | Description |
|---|---|---|---|
| `id` | INTEGER | PK | Internal identifier. |
| `created_at` | TIMESTAMP | default CURRENT_TIMESTAMP | When the action occurred. |
| `username` | TEXT | — | Who performed it. Falls back to `system` for background jobs and `anonymous` outside a login. |
| `action` | TEXT | NOT NULL | What was done, e.g. `Login`, `CSV Import`, `Database Restore`, `ML Task Start: …`. |
| `target` | TEXT | — | What it was done to, e.g. a dataset key or a username. |
| `status` | TEXT | NOT NULL, default `Success` | `Success` or `Failed`. Failed logins are recorded too. |
| `details` | TEXT | — | Free-text context. |

**A deliberate design property.** Auditing must never break the action being audited, so
`log_action()` swallows database errors after a best-effort write (`app/db.py:42-43`). A
failure to log will not roll back a successful user operation.

**How it supports the workflow.** Beyond accountability, this table carries a second duty
the schema does not make obvious: it is the **only durable record of training history**.
When an administrator runs a training task, the system writes `ML Task Start: <label>` and
later `ML Task Finish: <label>`. The Model Understanding and Research Validation modules
reconstruct the training timeline by pairing these rows
(`app/model_analysis.py:530-555`). There is no separate jobs table — see §6.

---

### 3.4 `model_versions`

**Purpose.** One row per archived model set, recording what was trained, by whom, from
which dataset, with what results, and which version is currently active. This is the
system's model registry and the backbone of its reproducibility claim.

| Property | Value |
|---|---|
| Primary key | `id` — INTEGER, AUTOINCREMENT |
| Columns | 9 |
| Rows at audit | 13 |
| Created by | `app/__init__.py:97-108`, extended at `:112-114` |
| Written by | `_archive_version()` — `app/mlops.py:302-309` |
| Constraint | `track` CHECK IN (`rice`, `crops`) |

**Fields:**

| Field | Type | Constraint | Description |
|---|---|---|---|
| `id` | INTEGER | PK | Internal identifier. |
| `created_at` | TIMESTAMP | default CURRENT_TIMESTAMP | When the version was archived. |
| `track` | TEXT | NOT NULL, CHECK IN (`rice`, `crops`) | Which model group. Rice trains alone; mango and eggplant train together as `crops`. |
| `version_label` | TEXT | NOT NULL | Human-readable identifier, e.g. `rice_v20260727_013709`. |
| `archive_dir` | TEXT | NOT NULL | Where the archived copy of the model files was placed, e.g. `models\versions\rice_v20260727_013709`. |
| `metrics_json` | TEXT | — | A JSON summary of accuracy, precision, recall, F1 and cross-validation for each sub-model. |
| `trained_by` | TEXT | — | Username of the administrator who ran the training. |
| `active` | INTEGER | NOT NULL, default 0 | `1` for the version currently deployed for that track. The previous row is set to `0` before the new one is inserted (`app/mlops.py:302`), so exactly one row per track is active. |
| `dataset_fingerprint` | TEXT | — | JSON holding a SHA-256 prefix of the training CSV, e.g. `{"rice": "7a55c2bd5e864cf6"}`. |

**An important naming distinction.** `track` holds only `rice` or `crops`. Mango and
eggplant appear as separate *tracks* in the administrator interface, but in the database
they share the `crops` value because they are trained in a single operation. A reader
comparing the interface to the database needs this to avoid concluding a value is missing.

**How it supports the workflow.** Three things depend on this table:

1. **Version identification.** The Predict page's transparency card names the model version
   that produced a result by reading the active row for the crop's track.
2. **Staleness detection.** `dataset_fingerprint` is compared against a freshly computed
   fingerprint of the dataset on disk (`app/mlops.py:343-355`). If they differ, the
   interface reports "Needs Retraining" instead of silently serving a model trained on
   data that no longer exists. If a version predates the fingerprint column, the value is
   `NULL` and the system reports "Current" rather than guessing.
3. **Reproducibility.** `archive_dir` points to a stored copy of the entire model set, so a
   past result can be traced to the exact files that produced it.

---

### 3.5 `sqlite_sequence`

This name appears in the database file but is **not part of the application design**.
SQLite creates and maintains it automatically to track the highest value issued for each
`AUTOINCREMENT` primary key. No PestDSS code reads or writes it. It is mentioned here only
so that a reader who lists the tables is not left wondering about a fifth name.

---

## 4. Relationships and how they support the workflow

### 4.1 The relationships that exist

| # | From | To | Type | Enforced by the DB? |
|---|---|---|---|---|
| 1 | `predictions.predicted_by` | `users.username` | one-to-many | **No** — logical reference |
| 2 | `audit_log.username` | `users.username` | one-to-many | **No** — logical reference |
| 3 | `model_versions.trained_by` | `users.username` | one-to-many | **No** — logical reference |
| 4 | `predictions.crop_type` | `model_versions.track` | many-to-one, via a mapping | **No** — logical reference |

Relationship 4 is indirect: `crop_type` holds `Rice`, `Mango` or `Eggplant`, and the
application maps these onto tracks with `TRACK_OF` (`app/datasets.py:38`) —
`Rice → rice`, `Mango → crops`, `Eggplant → crops`.

There are **no one-to-one relationships** and **no many-to-many relationships** in this
schema. There are no junction tables.

### 4.2 Why there are no foreign keys

`PRAGMA foreign_key_list` returns nothing for all four tables. This is a design decision,
not an oversight, and it follows from what the tables are for:

`predictions`, `audit_log` and `model_versions` are **historical records**. They describe
things that happened. The account that caused them may legitimately cease to exist — a
staff member leaves the office, a test account is cleaned up. If a foreign key were
declared:

- with `ON DELETE CASCADE`, deleting a user would erase their prediction history and their
  audit entries — destroying precisely the evidence the system exists to keep;
- with `ON DELETE RESTRICT`, a former employee's account could never be removed at all.

Storing the username as plain text avoids both. The record continues to read "predicted by
`staff1`" even after `staff1` is gone, which is the correct historical statement. The same
reasoning is recorded in Part 5 §5 of this documentation set.

**The cost of this choice, stated honestly:** the database cannot prevent a typo or a
username that never existed from being written into `predicted_by`. In practice these
values are never user-supplied — they are taken from the authenticated session
(`app/routes.py:1218`) — so the risk is contained by the application rather than by the
schema. A reader should understand this as a trade of referential enforcement for
historical durability, made knowingly.

### 4.3 How the relationships support the workflow

| Workflow question | Answered using |
|---|---|
| Who produced this forecast? | `predictions.predicted_by`, displayed in the History page |
| What has been done to this system, and by whom? | `audit_log`, displayed in the Audit Log page with filters and pagination |
| Which model produced this result? | the `active` row of `model_versions` for the crop's track |
| Is the deployed model still valid for the current data? | `model_versions.dataset_fingerprint` vs a freshly computed dataset fingerprint |
| Can this result be reproduced? | `model_versions.archive_dir` → the archived model files |
| When was each model trained, and did it succeed? | paired `ML Task Start:` / `ML Task Finish:` rows in `audit_log` |

---

## 5. Keys, constraints and indexes

### 5.1 Primary keys

All four tables use `id INTEGER PRIMARY KEY AUTOINCREMENT`. In SQLite this column is an
alias for the internal row identifier, and `AUTOINCREMENT` additionally guarantees that a
value is never reused after a row is deleted — which matters for `audit_log`, where a
reused identifier could make the trail ambiguous.

### 5.2 Constraints

| Table | Constraint | Effect |
|---|---|---|
| `users` | `username` UNIQUE COLLATE NOCASE | Two accounts cannot differ only by letter case. |
| `users` | `role` CHECK IN (`admin`, `user`) | Only the two defined roles can be stored. |
| `users` | `status` CHECK IN (`active`, `inactive`) | Only the two defined states can be stored. |
| `model_versions` | `track` CHECK IN (`rice`, `crops`) | Prevents an undefined model track. |
| `users` | NOT NULL on `fullname`, `username`, `password_hash`, `role`, `status` | An account cannot be half-formed. |
| `audit_log` | NOT NULL on `action`, `status` | A log entry must say what happened and whether it worked. |
| `model_versions` | NOT NULL on `track`, `version_label`, `archive_dir` | A version must be identifiable and locatable. |

The `predictions` table carries **no NOT NULL and no CHECK constraints**. Validation for
predictions happens in the application before the insert — crop and barangay are checked
against whitelists, humidity is range-checked, `tempmax ≥ tempmin` is enforced
(`app/routes.py:1129-1138`). Placing this in the application allows a specific, translatable
error message to be shown to the user, which a database constraint violation could not
provide.

### 5.3 Defaults

| Table | Column | Default |
|---|---|---|
| all four | `created_at` | `CURRENT_TIMESTAMP` |
| `users` | `role` | `user` — least privilege unless an administrator grants more |
| `users` | `status` | `active` |
| `audit_log` | `status` | `Success` |
| `model_versions` | `active` | `0` — a new row is not deployed until explicitly marked |

### 5.4 Indexes

**The project contains no `CREATE INDEX` statement.** The only index in the database is
`sqlite_autoindex_users_1`, which SQLite creates automatically to enforce the UNIQUE
constraint on `users.username`.

This is adequate at the current scale — the largest table holds 321 rows, and SQLite scans
that in well under a millisecond. It is recorded as a scaling consideration rather than a
defect: if `predictions` grew into the hundreds of thousands, indexes on `created_at`,
`crop_type` and `barangay` would benefit the History filters and the Dashboard aggregates.
That is listed as future work in Part 13 §10.

---

## 6. What is deliberately NOT in the database

A reader who assumes everything the system remembers is in a table will misread the
architecture. The following are real, persistent stores — but they are **files**, not
tables.

| What | Where it actually lives | Why not a table |
|---|---|---|
| The four training datasets | `data/processed/features.csv`, `mango_training.csv`, `eggplant_training.csv`, `data/raw/Weather Data.csv` | They are research data, edited and versioned as files, and consumed by pandas. |
| Trained models | `models/*.pkl` (joblib) | Serialized Python objects; some are over 10 MB. |
| Model metrics | `models/evaluation_results.json`, `models/crop_models_report.json` | Written by training scripts that run outside the web app. |
| Out-of-distribution envelope | `models/training_ranges.json` | Derived from the datasets, regenerated when they change. |
| Archived model versions | `models/versions/<label>/` | Copies of whole model sets. The *pointer* is in `model_versions.archive_dir`. |
| Dataset import state | `data/processed/_dataset_state/<key>.json` | Last-import summary per dataset. |
| Training run logs | `logs/ml/<task>_<timestamp>.log` | Full stdout of the training subprocess. |
| Backups | `backups/database/`, `backups/datasets/`, `backups/ml_runs/` | Snapshot copies. |
| Generated report exports | the operating system's temporary folder, then streamed to the browser | Not retained; only the fact of the export is logged. |

**Three specific things that do not exist as tables, despite appearing in the interface:**

1. **There is no `datasets` table.** Dataset management operates on CSV files through a
   Python registry, `DATASETS` at `app/datasets.py:42-104`. Adding or editing a "record"
   in the admin interface edits a CSV row.
2. **There is no jobs or tasks table.** A running training job is held in a single
   in-memory variable (`app/mlops.py:146-157`) which is lost if the application restarts.
   Durable training history is reconstructed from `audit_log`, as described in §3.3.
3. **There is no exports table.** Generating a report writes one `audit_log` row; the file
   itself is temporary.

This division is intentional: **the database holds the operational record of the system in
use; the filesystem holds the research material.** Naming a nonexistent table such as
`Weather_Data`, `Historical_Data`, `Model_Metadata` or `Prediction_Results` would
misrepresent the system, so no such table is claimed anywhere in this documentation.

---

## 7. The schema diagram

Source files live in [`diagrams/`](diagrams/):

| File | Use |
|---|---|
| `database_schema.mmd` | Main-chapter diagram — four tables, key fields, relationships. |
| `database_schema_full.mmd` | Appendix diagram — every column, plus the "not tables" note. |
| `database_schema.png` / `.svg` | Rendered output for the thesis document. |

![PestDSS database schema](diagrams/database_schema.png)

**How to read it.** Solid boxes are tables. The header of each box is the exact table name
as it exists in SQLite. **Every relationship line is dashed and labelled "logical (no FK)"**
because no foreign keys are declared — the reference is real and maintained by the
application, but the database does not enforce it. Crow's-foot ends mark the "many" side.

Mermaid is the editable source; Graphviz produces the print image. See
[`diagrams/README.md`](diagrams/README.md) for the re-rendering commands.

---

## 8. Design evaluation and known limitations

Stated plainly, so the design is presented as a set of reasoned trade-offs rather than as
flawless.

**What the design does well**

- The four tables map cleanly onto the four things the system must remember, with no
  redundancy between them.
- The prediction record is append-only by construction — no code updates or deletes a row —
  which is the right property for a research record.
- Provenance is separated from features, and the code says so, so a reader can verify that
  the weather source cannot influence a prediction.
- The dataset fingerprint lets the system state honestly whether a deployed model is still
  valid, instead of assuming it is.

**Limitations**

1. **No foreign keys.** Referential integrity depends on the application. Justified in §4.2,
   but it is a real trade-off.
2. **No indexes.** Fine at present scale; would need attention if the data grew by orders
   of magnitude.
3. **`dataset_fingerprint` stores JSON in a TEXT column.** It is not normalised, so it
   cannot be queried per-dataset in SQL. It is read and parsed in Python instead.
4. **The `crops` track is shared.** Mango and eggplant cannot be versioned independently;
   retraining one retrains both.
5. **Severity confidence is not persisted.** Only the pest confidence is stored, so the
   History page cannot show how confident the severity estimate was, nor distinguish a
   model result from a rule-based fallback after the fact. See Part 15 §10.
6. **The oldest `model_versions` rows have no fingerprint,** because they predate that
   column. The system treats an unknown fingerprint as "Current" rather than raising a
   false alarm — a defensible choice, but it means those rows cannot be validated.

---

## 9. How to verify this chapter yourself

Every claim above is reproducible. From the project root:

```bash
# List the tables and their exact CREATE statements
python -c "import sqlite3; [print(r[0]) for r in sqlite3.connect('predictions.db').execute(\"SELECT sql FROM sqlite_master WHERE type='table'\")]"

# Columns, types, NOT NULL flags, defaults and primary keys for one table
python -c "import sqlite3; [print(r) for r in sqlite3.connect('predictions.db').execute('PRAGMA table_info(predictions)')]"

# Confirm there are no foreign keys
python -c "import sqlite3; c=sqlite3.connect('predictions.db'); [print(t, c.execute(f'PRAGMA foreign_key_list({t})').fetchall()) for t in ('predictions','users','audit_log','model_versions')]"

# List every index
python -c "import sqlite3; [print(r) for r in sqlite3.connect('predictions.db').execute(\"SELECT name, tbl_name FROM sqlite_master WHERE type='index'\")]"

# Current row counts
python -c "import sqlite3; c=sqlite3.connect('predictions.db'); [print(t, c.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]) for t in ('predictions','users','audit_log','model_versions')]"
```

These commands are read-only. They are the same ones used to produce this chapter.

---

## Part 11 Checklist

- [x] Defined what a database schema is in the PestDSS context — §1
- [x] Named the actual engine, SQLite 3, and ruled out MySQL and any ORM — §1.1
- [x] Justified the engine choice and stated its trade-off — §1.2
- [x] Explained the purpose of the database — §1.3
- [x] Documented how the schema is created and migrated — §2
- [x] Described all four tables: purpose, PK, fields, types, defaults, constraints — §3
- [x] Stated row counts as at the audit date, not as fixed properties — §3
- [x] Documented every relationship and labelled each as logical, not enforced — §4.1
- [x] Explained why no foreign keys exist, and the cost of that choice — §4.2
- [x] Mapped relationships to the workflow questions they answer — §4.3
- [x] Documented keys, constraints, defaults and the single index — §5
- [x] Listed what is stored in files rather than tables, and named no fictional table — §6
- [x] Provided the schema diagram with honest relationship labelling — §7
- [x] Evaluated the design and listed its limitations — §8
- [x] Gave reproducible verification commands — §9
