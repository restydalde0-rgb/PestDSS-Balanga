# Part 10 — Prototype System / Dashboard Development

This part is the thesis chapter on the developed prototype. It answers, in order, the
eight items required by the instructor's slides, and points to Parts 11–15 where each item
is documented in full.

Everything in Parts 10–15 was written from an audit of the running system: the source
code, the live SQLite database, and the deployed model files. No table, field, feature or
technology is described here unless it was verified to exist. Where something is stored in
a file rather than a database table, that is stated plainly rather than presented as a
table.

---

## Table of Contents

1. [Scope and how this chapter was produced](#1-scope-and-how-this-chapter-was-produced)
2. [The database schema and its purpose](#2-the-database-schema-and-its-purpose)
3. [The database schema diagram](#3-the-database-schema-diagram)
4. [Description of every major table](#4-description-of-every-major-table)
5. [Table relationships and how they support the workflow](#5-table-relationships-and-how-they-support-the-workflow)
6. [Data dictionary](#6-data-dictionary)
7. [System features](#7-system-features)
8. [Tools used for development](#8-tools-used-for-development)
9. [How the machine-learning models are integrated](#9-how-the-machine-learning-models-are-integrated)
10. [Summary of the prototype](#10-summary-of-the-prototype)
11. [Limitations of the prototype](#11-limitations-of-the-prototype)
12. [Part 10 Checklist](#part-10-checklist)

---

## 1. Scope and how this chapter was produced

The prototype is **PestDSS Bataan**, a web-based decision-support system for predicting
pest and disease outbreak risk for rice, mango and eggplant in Balanga City, Bataan. It is
a Flask application that serves an agriculture-staff interface and an administrator
interface, backed by trained machine-learning models and a SQLite database.

This documentation was produced by inspecting the system directly rather than by
describing an intended design:

| Evidence source | What was taken from it |
|---|---|
| `predictions.db` via `sqlite_master` and `PRAGMA` | table names, columns, types, keys, constraints, indexes |
| `app/__init__.py::_init_db()` | the schema-creation and migration code |
| The deployed `models/*.pkl` files | the actual estimator class for each crop and target |
| `models/evaluation_results.json`, `models/crop_models_report.json` | the reported accuracy and cross-validation figures |
| `app/`, `src/`, `templates/`, `static/js/` | routes, services, features, frontend behaviour |
| `requirements.txt`, `templates/base.html` | the technologies actually used and their versions |

Two documented values were found to be wrong during the audit and were corrected as part
of this work. They are listed in [Section 11](#11-limitations-of-the-prototype) and
recorded in `AUTH_RBAC_IMPLEMENTATION_REPORT.md` §30.

---

## 2. The database schema and its purpose

**Full chapter: [Part 11 — Database Schema](11_Database_Schema.md).**

A database schema is the formal definition of how a system's stored information is
organised: which tables exist, what columns each has, what type of value each column
holds, and what rules constrain them. In PestDSS the schema is the contract between the
prediction service and everything that has to remember what happened.

The database engine is **SQLite 3**, a single file named `predictions.db` at the project
root, accessed through Python's built-in `sqlite3` module. There is no MySQL, no
PostgreSQL and no object-relational mapper. SQLite was appropriate because the DSS is a
single-node deployment for one local government unit: it needs no separate database
server, no network configuration and no separate administrator account, and the whole
database can be backed up by copying one file — which is exactly what the system's
Backup and Restore feature does.

The database exists to serve four distinct needs:

| Need | Table | Why it must persist |
|---|---|---|
| **Prediction** | `predictions` | Every forecast is kept so risk can be reviewed over time rather than read once and lost. |
| **Administration** | `users` | Controls who may log in and what they are permitted to do. |
| **Traceability** | `audit_log` | Records who did what and when, so any change to the system can be accounted for. |
| **Research** | `model_versions` | Records which model produced which results, so the study's findings can be reproduced. |

Note what is **not** in the database. The training datasets are CSV files, the trained
models are `.pkl` files, the evaluation metrics are `.json` files, and training run logs
are text files. The database stores the *operational record of the system in use*; the
filesystem stores the *research material*. Part 11 explains this division and why it was
chosen.

---

## 3. The database schema diagram

**Diagram files: [`diagrams/database_schema.mmd`](diagrams/database_schema.mmd) (main),
[`diagrams/database_schema_full.mmd`](diagrams/database_schema_full.mmd) (appendix).
Rendered: `diagrams/database_schema.png` and `.svg`.**

![PestDSS database schema](diagrams/database_schema.png)

The diagram shows the four tables, their primary keys, their important fields, and the
references between them.

**Every relationship line is dashed**, because PestDSS declares **no foreign keys**. The
references are real and are maintained by the application, but they are not enforced by
the database. This is shown honestly rather than drawn as if constraints existed. Section
5 explains why the system was built this way.

The diagram is maintained as Mermaid source so it can be edited as text alongside the
code. A Graphviz version is kept in step with it purely to produce print-quality images —
see [`diagrams/README.md`](diagrams/README.md).

---

## 4. Description of every major table

**Full descriptions: [Part 11 §3](11_Database_Schema.md#3-table-by-table-description).**

The database contains exactly four application tables. A fifth name, `sqlite_sequence`,
appears in the file but is created and used by SQLite itself to track `AUTOINCREMENT`
counters; it is not part of the application design.

| Table | Purpose in one sentence | Rows at audit |
|---|---|---|
| `predictions` | One row per prediction the system has produced, including the inputs given, the result returned, and where the weather values came from. | 113 |
| `users` | One row per account that can log into the system, with its role and whether it is currently active. | 2 |
| `audit_log` | One row per significant action taken in the system, forming the accountability trail. | 321 |
| `model_versions` | One row per trained model set that has been archived, recording which one is currently active. | 13 |

Row counts are stated as *at the time of the audit* (2026-07-29) and will grow with normal
use. They are given to show the system holds real accumulated data, not as fixed
properties of the design.

---

## 5. Table relationships and how they support the workflow

**Full explanation: [Part 11 §4](11_Database_Schema.md#4-relationships-and-how-they-support-the-workflow).**

There are four meaningful relationships in the system, and all of them are **logical
references** rather than database-enforced foreign keys:

| From | To | Cardinality | Carried by |
|---|---|---|---|
| `predictions.predicted_by` | `users.username` | one user → many predictions | the username text |
| `audit_log.username` | `users.username` | one user → many log entries | the username text |
| `model_versions.trained_by` | `users.username` | one user → many trained versions | the username text |
| `predictions.crop_type` | `model_versions.track` | one model track → many predictions | `Rice → rice`, `Mango`/`Eggplant → crops` |

**Why no foreign keys.** The three tables that reference a user are *historical records*.
If an account is deleted — a staff member leaves, a test account is removed — the
predictions that account produced and the audit entries recording its actions must
survive. A foreign key with cascading deletion would erase exactly the evidence the system
exists to preserve, and a restrictive foreign key would make it impossible to remove a
former employee's account at all. Storing the username as text means the record keeps
saying "this was done by `staff1`" even after `staff1` no longer exists. This decision was
already recorded in Part 5 of this documentation set and is confirmed here.

**How the relationships support the workflow.** They make four questions answerable:

1. *Who produced this forecast?* — `predictions.predicted_by`, shown in the History page.
2. *What has been done to this system, by whom?* — `audit_log`, shown in the Audit Log page.
3. *Which model produced this result, and was it current?* — `model_versions.active` for
   the crop's track, together with `dataset_fingerprint`, which lets the system state
   whether the deployed model still matches the dataset on disk.
4. *Can this result be reproduced?* — `model_versions.archive_dir` points to a stored copy
   of the exact model files that were active.

---

## 6. Data dictionary

**Main chapter: [Part 12 — Data Dictionary](12_Data_Dictionary_Main.md).
Complete version: [Appendix — Full Data Dictionary](appendix/Full_Data_Dictionary.md).**

The data dictionary is split in two, as the slides require:

- **Part 12** documents the tables and fields a reader needs in order to follow the system:
  how a prediction is recorded, how an account is described, how a model version is
  identified, and how an action is logged. It is deliberately short enough to read.
- **The appendix** documents *everything* that persists: all four database tables in full,
  the column contracts of the four managed CSV datasets, and the JSON and PKL artifact
  registry. Files are clearly labelled as files so they are never mistaken for tables.

No password, password hash, secret key or API key appears in either document. The
`password_hash` field is described by purpose only, and no example value is given for it.

---

## 7. System features

**Full chapter: [Part 13 — System Features](13_System_Features.md).**

The prototype provides, in summary:

- **Access control** — login with two roles, Agriculture Staff and Administrator, with
  permissions enforced on the server for every request.
- **Prediction** — outbreak-risk prediction for rice, mango and eggplant, from month,
  barangay, growth stage and five environmental values, with three ways to supply the
  weather (typed manually, fetched from an online service, or read from the historical
  dataset), a pre-submission review step, and an out-of-range reliability warning.
- **Results and history** — a decision-support result page showing the predicted pest or
  disease, its confidence, the severity, the reasons, and the recommended action; plus a
  searchable, filterable, exportable history of all past predictions.
- **Dashboards and analysis** — an operational dashboard, a Trends and Forecast page with
  an interactive barangay map, and a Crop Intelligence page of historical patterns.
- **Administration** — nine administrator modules covering datasets, data understanding,
  data preparation, model training, model understanding, prediction analysis, research
  validation, system readiness, user management, the audit log, and backup and restore.
- **Support features** — contextual help popovers throughout, and Filipino translations
  for the farmer-facing content.

Part 13 documents each feature with what it does, who may use it, why it is useful, how it
connects to the workflow, and where in the code it lives. Features that are *not* built
are confined to a clearly separated "Future Enhancements" section.

---

## 8. Tools used for development

**Full chapter: [Part 14 — Development Tools](14_Development_Tools.md).**

| Layer | Technology |
|---|---|
| Language | Python 3.14 |
| Web framework | Flask 3, with Jinja2 templating and Werkzeug security helpers |
| Database | SQLite 3, through Python's standard-library `sqlite3` module |
| Data handling | pandas, NumPy |
| Machine learning | scikit-learn; joblib for saving and loading models |
| Statistics | statsmodels (seasonal forecasting on the analytics page) |
| Analysis output | matplotlib, seaborn, tabulate (standalone EDA script) |
| Spreadsheet export | openpyxl |
| Frontend | HTML5, CSS3, plain JavaScript — no build step and no framework |
| Frontend libraries | Bootstrap 5.3.2, Bootstrap Icons 1.11.3, Chart.js 4.4.2, Leaflet 1.9.4 |
| External data | NASA POWER, PAGASA CLIMAP, Visual Crossing Timeline API |
| Diagrams | Mermaid (source), Graphviz (rendering) |
| Environment | Visual Studio Code; Claude Code as an AI programming assistant |

Part 14 explains the role each of these plays *inside PestDSS* rather than defining them
generically, and states explicitly which commonly assumed technologies are **not** used —
including MySQL, Django, Streamlit, Power BI, Tableau and Looker Studio.

---

## 9. How the machine-learning models are integrated

**Full chapter: [Part 15 — Machine-Learning Integration](15_Machine_Learning_Integration.md).**

![PestDSS ML integration workflow](diagrams/ml_integration_workflow.png)

In summary, the models are integrated as **saved artifacts loaded on demand by the Flask
prediction service**, not as code that trains at request time. Training happens separately
and deliberately, under administrator control, and produces `.pkl` files. A prediction
loads those files, transforms the user's inputs using the *same* functions used during
training, and returns a class and a probability.

The deployed models are:

| Crop | Pest / disease model | Severity model |
|---|---|---|
| **Rice** | Decision Tree | Random Forest |
| **Mango** | Random Forest (probability-calibrated) | Random Forest (probability-calibrated) |
| **Eggplant** | Random Forest (probability-calibrated) | Random Forest (probability-calibrated) |

Rice deliberately uses two different algorithms because the evaluation supported different
choices for the two targets: the Decision Tree cross-validated better for identifying
*which* pest, while the Random Forest cross-validated better for *how severe*. That
decision was made by reading the comparison results, not by any automatic promotion — no
code in the system replaces a deployed model on its own.

Mango and eggplant are documented separately from rice in Part 15, because their
architecture genuinely differs: their models are probability-calibrated, and they have an
automatic rule-based fallback if the model cannot be loaded, which rice does not have.

Part 15 also states clearly what the output is and is not: it is **decision support, not a
guaranteed diagnosis**. It indicates which outbreak is most consistent with the given
conditions and how confident the model is; it does not confirm that an outbreak is
occurring. Field confirmation remains necessary.

---

## 10. Summary of the prototype

The prototype is complete and operating as an integrated system:

- 61 routes are registered and reachable.
- Four database tables hold 113 predictions, 2 accounts, 321 audit entries and 13 archived
  model versions.
- Six trained model files are deployed across three crops, each with a recorded version and
  a fingerprint linking it to the dataset it was trained on.
- Every prediction is stored with its inputs, its result, the account that produced it, and
  the provenance of the weather values used.
- Nine administrator modules expose the full CRISP-DM cycle — business understanding
  through deployment — as inspectable pages rather than as claims in a document.

---

## 11. Limitations of the prototype

Stated here so that the chapter is not read as claiming more than the system does. Fuller
treatment appears in Part 13 §9 and Part 15 §10.

1. **Rice model accuracy is modest.** The rice pest model reaches 59.5% accuracy across six
   classes (cross-validated 57.5%). This is an honest result for a six-way classification
   with limited real outbreak records, and it is reported as such throughout the system
   rather than rounded up.
2. **The mango and eggplant accuracies are not field-validated.** Their high figures
   (94–99%) measure how faithfully the models reproduce the documented agronomic rules
   their training labels came from — not agreement with observed outbreaks. The system's
   own metrics report states this, and Part 15 repeats it.
3. **The training data is largely synthetic.** Only a small number of real official
   outbreak records exist; the datasets are augmented from real weather. This is disclosed
   on the analytics pages and in Part 15.
4. **Confidence is not stored for severity.** Only the pest confidence is written to the
   database, so the History page cannot distinguish a model-produced row from a
   rule-fallback row after the fact.
5. **Two documentation defects were found and corrected during this work**: an outdated
   `predictions` table description in Part 5, and an unsupported "~38% feature importance"
   figure shown to users in the rice explanation text. Both are described in Part 15 §10.
6. **The out-of-distribution envelope was stale and has been rebuilt.** It had been
   generated from an earlier, smaller rice dataset. It was regenerated during this work
   after verifying that the current dataset still matches the deployed model; see
   Part 15 §10.1.

---

## Part 10 Checklist

- [x] Explained what a database schema is in the context of PestDSS — §2, Part 11 §1
- [x] Stated the actual database engine (SQLite 3, not MySQL) — §2
- [x] Explained the purpose of the database — §2
- [x] Produced a database schema diagram from the real schema — §3, `diagrams/`
- [x] Described every major table — §4, Part 11 §3
- [x] Explained table relationships and how they support the workflow — §5, Part 11 §4
- [x] Labelled logical references honestly instead of inventing foreign keys — §5
- [x] Produced a main-chapter data dictionary — Part 12
- [x] Produced a complete appendix data dictionary — `appendix/Full_Data_Dictionary.md`
- [x] Documented the implemented system features — Part 13
- [x] Documented the development tools actually used — Part 14
- [x] Explained how the ML models are integrated — Part 15
- [x] Produced an ML integration workflow diagram — §9, `diagrams/`
- [x] Separated implemented functionality from limitations and future work — §11, Part 13 §9–10
- [x] Excluded passwords, hashes, keys and secrets from all documents — verified in Part 12
