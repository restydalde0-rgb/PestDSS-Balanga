# Part 12 — Data Dictionary (Main Chapter)

This chapter documents the tables and fields a reader needs in order to understand how
PestDSS works. It is deliberately **selective**: it covers the fields that carry the
system's meaning, not every column.

**The complete dictionary — all four tables in full, the four managed CSV dataset column
contracts, and the model artifact registry — is in
[`appendix/Full_Data_Dictionary.md`](appendix/Full_Data_Dictionary.md).** Every field
omitted here is documented there, and each table below says exactly what was left out.

---

## Table of Contents

1. [How to read this dictionary](#1-how-to-read-this-dictionary)
2. [`predictions` — the prediction record](#2-predictions--the-prediction-record)
3. [`users` — accounts and roles](#3-users--accounts-and-roles)
4. [`model_versions` — the model registry](#4-model_versions--the-model-registry)
5. [`audit_log` — the accountability trail](#5-audit_log--the-accountability-trail)
6. [Value vocabularies](#6-value-vocabularies)
7. [Data protection in this document](#7-data-protection-in-this-document)
8. [Observations from the live data](#8-observations-from-the-live-data)
9. [Part 12 Checklist](#part-12-checklist)

---

## 1. How to read this dictionary

Each table below uses the same columns:

| Column | Meaning |
|---|---|
| **Field** | The exact column name in the database. Names are reproduced exactly, including lower case and underscores. |
| **Type** | The SQLite declared type. SQLite uses *type affinity*: an `INTEGER` column strongly prefers whole numbers, `REAL` decimals, `TEXT` text, and `TIMESTAMP` is stored as text in the form `YYYY-MM-DD HH:MM:SS`. |
| **Key / Constraint** | Primary key, uniqueness, permitted values, or a logical reference to another table. |
| **Required** | Whether a value must be present. "Set by system" means the application always supplies it. |
| **Default** | The value used when none is supplied. |
| **Description** | What the field means, in plain language. |
| **Example** | A realistic value, taken from or modelled on the live database. |
| **Use in workflow** | What the system actually does with the field. |

A note on the word "required": PestDSS enforces most prediction-input rules in the
application rather than in the database, so a field can be practically required while the
database would technically accept a null. Where that is the case it is stated.

---

## 2. `predictions` — the prediction record

One row for every prediction produced. **The 12 most important of its 26 fields are
documented here**; the remaining 10 weather-provenance columns are summarised as a group in
the final row and documented individually in the appendix.

### 2.1 Identity and context

| Field | Type | Key / Constraint | Required | Default | Description | Example | Use in workflow |
|---|---|---|---|---|---|---|---|
| `id` | INTEGER | Primary key, auto-numbered | Set by system | auto | Unique number for this prediction. Never reused, even after deletion. | `155` | Identifies the row in the History page and in the administrator's per-prediction analysis. |
| `created_at` | TIMESTAMP | — | Set by system | current date and time | When the prediction was made. | `2026-07-27 18:34:27` | Orders the history, groups the dashboard charts by month, and drives trend analysis. |
| `crop_type` | TEXT | Validated against a whitelist | Yes | none | Which crop the prediction is for. | `Rice` | Selects which model is loaded. Also filters the History and Dashboard pages. |
| `barangay` | TEXT | Validated against the 25 Balanga barangays | Yes | none | The location the forecast applies to. | `Bagumbayan` | Places the result on the barangay risk map and lets staff filter history by area. **Not a model input** — it locates the result, it does not influence it. |
| `month` | INTEGER | 1–12 | Yes | none | The calendar month being assessed. | `4` | **Is a model input.** Also determines wet or dry season in the explanation. |

### 2.2 The environmental inputs

These six fields — with `month` — are the **only** values that reach the model.

| Field | Type | Key / Constraint | Required | Default | Description | Example | Use in workflow |
|---|---|---|---|---|---|---|---|
| `temp` | REAL | — | Yes | none | Average temperature in °C for the period. | `28.6` | Model input. |
| `tempmax` | REAL | Must be ≥ `tempmin` | Yes | none | Maximum temperature in °C. | `33.4` | Model input, and the source of the derived daily temperature range. |
| `tempmin` | REAL | Must be ≤ `tempmax` | Yes | none | Minimum temperature in °C. | `24.9` | Model input, and the source of the derived temperature range. |
| `humidity` | REAL | 0–100, checked in the application | Yes | none | Relative humidity as a percentage. | `66.6` | Model input; also classified into a Low / Moderate / High risk band for the explanation. |
| `rainfall` | REAL | Must be ≥ 0 | Yes on current rows | none | Rainfall in millimetres for the period. | `7.2` | Model input. The strongest single feature in the rice severity model. |
| `growth_stage` | TEXT | One of the stages defined for that crop | Yes | none | How far the crop has developed. | `Vegetative` | Model input, encoded to a number. Different crops have different stage lists. |

### 2.3 The model's answer

| Field | Type | Key / Constraint | Required | Default | Description | Example | Use in workflow |
|---|---|---|---|---|---|---|---|
| `predicted_pest` | TEXT | One of the classes the model was trained on | Yes | none | The pest or disease most consistent with the given conditions. | `Stem Borer` | Headlines the result page, selects the recommended action, and is counted in the dashboard and trend charts. |
| `severity` | TEXT | `Low`, `Moderate` or `High` | Yes | none | How serious an outbreak would be expected to be under these conditions. | `Low` | Sets the colour-coded risk level and chooses which of the three advice texts is shown. |
| `confidence` | REAL | 0–100; may be empty | No | none | How probable the model considers the predicted class, as a percentage. | `56.8` | Shown beside the prediction so staff can judge how firm it is. **Empty when a rule-based fallback produced the result** — the rule engine does not compute a probability. Only the *pest* confidence is stored; the severity confidence is displayed but not saved. |

### 2.4 Accountability and weather provenance

| Field | Type | Key / Constraint | Required | Default | Description | Example | Use in workflow |
|---|---|---|---|---|---|---|---|
| `predicted_by` | TEXT | Logical reference to `users.username` — not enforced by the database | No | none | The account that produced the prediction. | `admin` | Shown in the History page. Empty on rows created before login was introduced, displayed as "—". |
| `weather_source` | TEXT | `Manual Input`, `Visual Crossing` or `Historical Dataset` | No | none | Where the environmental values came from. | `Visual Crossing` | Displayed on the result and in History so a reader can judge how the inputs were obtained. **Transparency metadata only — it never reaches the model.** |
| *10 further provenance fields* | TEXT / INTEGER | — | No | none | `weather_mode`, `weather_retrieved_at`, `weather_reference_date`, `weather_reference_year`, `weather_reference_month`, `weather_modified_by_user`, `rainfall_aggregation_type`, `rainfall_period_start`, `rainfall_period_end`, `rainfall_is_partial`. | `month_to_date` | Record exactly which date range a fetched value covered, whether the rainfall total was a partial month, and whether the user edited a fetched value. **All are metadata; none is a model feature.** Documented field by field in the appendix. |

> **Research-integrity note.** The provenance fields are assembled *after* the model has
> already returned its prediction (`app/routes.py:1194-1202`). Submitting the same six
> environmental values from a different source produces an identical result. This is
> stated in the schema-creation code itself at `app/__init__.py:52-56`.

---

## 3. `users` — accounts and roles

All 7 fields are shown, because the table is small and every field matters to access
control. `created_at` is the only one not discussed further in the appendix.

| Field | Type | Key / Constraint | Required | Default | Description | Example | Use in workflow |
|---|---|---|---|---|---|---|---|
| `id` | INTEGER | Primary key, auto-numbered | Set by system | auto | Unique account number. | `1` | Used in the account management URLs. |
| `fullname` | TEXT | NOT NULL | Yes | none | The person's display name. | `Demo Agriculture Staff` | Shown in the navigation bar and the user list. |
| `username` | TEXT | NOT NULL, unique, case-insensitive | Yes | none | The login name. `Admin` and `admin` are treated as the same name and cannot both exist. | `staff1` | Used to log in, written into `predicted_by` on predictions and into `username` on audit entries. |
| `password_hash` | TEXT | NOT NULL | Yes | none | **A one-way cryptographic hash of the password, produced by `werkzeug.security.generate_password_hash`.** The password itself is never stored anywhere and cannot be recovered from this value; a login works by hashing what was typed and comparing. | *not shown — see §7* | Compared during login. Never displayed in the interface, never included in any export, and never printed in this documentation. |
| `role` | TEXT | NOT NULL, must be `admin` or `user` | Yes | `user` | The permission level. `user` is Agriculture Staff; `admin` is Administrator. | `user` | Decides whether the administrator area is reachable. Checked on the server for every request. |
| `status` | TEXT | NOT NULL, must be `active` or `inactive` | Yes | `active` | Whether the account may currently log in. | `active` | Setting it to `inactive` ends the person's session on their very next request, without deleting their history. |
| `created_at` | TIMESTAMP | — | Set by system | current date and time | When the account was created. | `2026-07-17 09:14:02` | Shown in the user management list. |

**Why deactivation is preferred to deletion.** Because `predicted_by` and `audit_log.username`
store the username as text rather than as an enforced foreign key, deleting an account
leaves its historical records intact and still attributed. Deactivating is nevertheless the
recommended action, since it also prevents a future account from reusing the same name and
inheriting the appearance of that history.

---

## 4. `model_versions` — the model registry

The four fields that carry the system's reproducibility claim. `id`, `created_at`,
`archive_dir` and `metrics_json` are covered in the appendix.

| Field | Type | Key / Constraint | Required | Default | Description | Example | Use in workflow |
|---|---|---|---|---|---|---|---|
| `track` | TEXT | NOT NULL, must be `rice` or `crops` | Yes | none | Which group of models this version covers. Rice trains on its own; mango and eggplant train together as `crops`. | `rice` | Selects the correct active version when the Predict page reports which model produced a result. |
| `version_label` | TEXT | NOT NULL | Yes | none | The human-readable identifier of the trained set, built from the track and a timestamp. | `rice_v20260727_013709` | Displayed on the Predict page transparency card and in the Model Understanding module, so a result can be tied to a specific training run. |
| `active` | INTEGER | NOT NULL | Set by system | `0` | `1` for the version currently deployed for that track, `0` otherwise. The system sets the previous row to `0` before inserting the new one, so exactly one row per track is ever active. | `1` | Determines which version the interface reports as live. |
| `dataset_fingerprint` | TEXT | — | No | none | A short SHA-256 signature of the dataset file the model was trained from, stored as JSON. | `{"rice": "7a55c2bd5e864cf6"}` | Compared against a freshly computed signature of the dataset on disk. If they differ, the interface reports **"Needs Retraining"** instead of silently serving a model trained on data that has since changed. |

**How the fingerprint works in practice.** When an administrator replaces a dataset, its
signature changes. The next time the Dataset Management or ML Management page loads, the
mismatch is detected and the model is flagged. This is what allows the system to make an
honest statement about whether its deployed models still correspond to its data, rather
than assuming they do. If a version predates the fingerprint column the value is empty, and
the system reports "Current" rather than raising a false alarm.

---

## 5. `audit_log` — the accountability trail

The four fields that make the trail readable. `id`, `target` and `details` are covered in
the appendix.

| Field | Type | Key / Constraint | Required | Default | Description | Example | Use in workflow |
|---|---|---|---|---|---|---|---|
| `created_at` | TIMESTAMP | — | Set by system | current date and time | When the action happened. | `2026-07-27 17:52:20` | Orders the Audit Log page, newest first. |
| `username` | TEXT | Logical reference to `users.username` — not enforced | No | none | Who performed the action. Recorded as `system` for background jobs and `anonymous` when no one is logged in. | `admin` | Answers "who did this". Filterable in the Audit Log page. |
| `action` | TEXT | NOT NULL | Yes | none | What was done. | `CSV Import` | The main label in the Audit Log. Also carries a second duty: entries beginning `ML Task Start:` and `ML Task Finish:` are paired to reconstruct the model training history, because no separate jobs table exists. |
| `status` | TEXT | NOT NULL | Yes | `Success` | Whether the action succeeded. | `Success` | Makes failures visible — a failed login attempt is recorded with `Failed`, not discarded. |

---

## 6. Value vocabularies

The fixed sets of values the system uses. Reproduced from the code, not from memory.

| Field | Permitted values | Source |
|---|---|---|
| `predictions.crop_type` | `Rice`, `Mango`, `Eggplant` | `app/routes.py` `CROP_TYPES` |
| `predictions.severity` | `Low`, `Moderate`, `High` | `src/predict.py` `SEVERITY_LABELS` |
| `predictions.growth_stage` (Rice) | Vegetative, Tillering, Booting, Heading, Flowering, Ripening | `app/routes.py` `GROWTH_STAGES_BY_CROP` |
| `predictions.growth_stage` (Mango) | Vegetative, Flowering, Fruiting, Harvesting | same |
| `predictions.growth_stage` (Eggplant) | Transplanting, Vegetative, Flowering, Fruiting, Harvesting | same |
| `predictions.weather_source` | `Manual Input`, `Visual Crossing`, `Historical Dataset` | `app/routes.py` `WEATHER_SOURCE_LABELS` |
| `predictions.weather_mode` | `manual`, `current`, `historical` | `app/routes.py` `WEATHER_MODES` |
| `users.role` | `admin`, `user` | database CHECK constraint |
| `users.status` | `active`, `inactive` | database CHECK constraint |
| `model_versions.track` | `rice`, `crops` | database CHECK constraint |

**Predicted classes.** `predicted_pest` holds one of the classes the relevant model was
trained on — six for rice, five each for mango and eggplant. The full lists, with which are
classed as pests and which as diseases, are in the appendix and in `src/pest_taxonomy.py`.

---

## 7. Data protection in this document

The following rules were applied throughout this chapter and the appendix:

1. **No password appears anywhere**, in any form, including default or demonstration
   passwords.
2. **No password hash is shown.** `users.password_hash` is documented by purpose only, and
   its Example cell deliberately contains no value. Showing a real hash would disclose both
   the algorithm's output and the account it belongs to.
3. **No API key or secret key appears.** The Visual Crossing key is read from an environment
   variable named `VISUAL_CROSSING_API_KEY`; the *name* is documented because a deployer
   needs it, the *value* is not stored in the project and is not reproduced here.
4. **No personal information is used in examples.** The example names shown are the
   system's own demonstration accounts, not real staff.
5. Example values for predictions are real rows, which is safe: they contain weather
   readings and model outputs, not personal data.

---

## 8. Observations from the live data

Three things a reader will notice if they query the database themselves, explained so they
are not mistaken for errors in this documentation.

**8.1 One prediction row has `crop_type = 'Corn'`.** The live table contains 50 Rice, 47
Mango, 15 Eggplant and **1 Corn** row. Corn is not a supported crop: it is a legacy record
from an early development stage, before the study's scope was fixed at three crops. It
survives because the prediction table is append-only by design — nothing in the system
deletes prediction rows. It is disclosed here rather than quietly removed, since deleting
production records to make documentation tidier would be the wrong action.

**8.2 Most rows have no weather provenance.** 98 of 113 rows have an empty
`weather_source`, because they were created before the three weather modes existed. The 15
rows that do carry provenance used Visual Crossing (13) or the Historical Dataset (2).
Empty values display as "—" rather than as a guessed source.

**8.3 Most rows have no `predicted_by`.** 97 of 113 rows predate the login system. This is
the same append-only property: the history was kept when authentication was added, rather
than being cleared to make the column look complete.

These three observations are the honest state of a system that has grown through
development stages while preserving its records.

---

## Part 12 Checklist

- [x] Documented only the most important tables and fields, as the slide requires — §2–§5
- [x] Signposted every omitted field to the appendix — §2, §3, §4, §5
- [x] Used the exact field names from the live database — throughout
- [x] Gave data type, key/constraint, required, default, description, example and workflow use — throughout
- [x] Wrote descriptions understandable to non-developers — throughout
- [x] Documented `password_hash` by purpose with no value shown — §3, §7
- [x] Excluded all passwords, hashes, API keys and secrets — §7
- [x] Listed the fixed value vocabularies from code, not memory — §6
- [x] Disclosed legacy and incomplete data honestly rather than tidying it away — §8
