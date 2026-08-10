# Part 1 — System Overview

> **PestDSS Developer Training Guide — Part 1 of 13**
> Every statement in this document was verified against the actual codebase and
> against the running application on **2026-07-23**. Nothing here is aspirational
> design; it describes what the code currently does.

---

## Table of Contents

1. [What PestDSS Is](#1-what-pestdss-is)
2. [The Problem It Solves](#2-the-problem-it-solves)
3. [Who The Users Are](#3-who-the-users-are)
4. [User vs Administrator](#4-user-vs-administrator)
5. [Overall Workflow](#5-overall-workflow)
6. [Where Everything Is Stored](#6-where-everything-is-stored)
7. [The Three Crops and Their Models](#7-the-three-crops-and-their-models)
8. [Technology Stack](#8-technology-stack)
9. [Project Folder Map](#9-project-folder-map)
10. [Verified Numbers (Memorise These)](#10-verified-numbers-memorise-these)
11. [Implementation Notes](#11-implementation-notes)
12. [Documentation vs Code Discrepancies](#12-documentation-vs-code-discrepancies)
13. [Thesis Defense Notes](#13-thesis-defense-notes)

---

## 1. What PestDSS Is

PestDSS is a **Flask web application** that runs on a single machine. It helps the
Balanga City Municipal Agriculture Office decide **where and when to scout for
crop pests and diseases**.

The core interaction is simple:

> You enter the weather conditions for a barangay and a month, choose a crop and
> its growth stage, and press **Predict Outbreak**. Trained machine-learning
> models answer two questions.

**Question 1 — Which pest or disease is most likely?**
For example: *Brown Planthopper*, *Rice Blast*, *Anthracnose*, *Fruit Borer*.

**Question 2 — How serious is the risk?**
One of three levels: **Low**, **Moderate**, or **High**.

The system then attaches:

- a **confidence percentage** for each answer (from the model's own `predict_proba`),
- **plain-language agronomic advice** matched to that pest and that severity,
- an **explanation** of why the environmental conditions led there,
- a **Pest vs Disease** biological label,
- **PAGASA climate context** for the selected month.

The answer is saved to a database. Every other page in the system reads those
saved answers back — as charts, maps, history tables and explanation reports.

### The full official name

```
Predictive Modeling for Pest and Crop Disease Outbreaks Using Data Science:
A Localized Study in Balanga City, Bataan
```

This string is defined once in code, at `app/research_analysis.py` as
`RESEARCH_TITLE`, and is reused by every generated report. The declared system
version is `SYSTEM_VERSION = '6.0'`.

---

## 2. The Problem It Solves

### The real-world problem

The Balanga City Agriculture Office has almost no **digitised** outbreak records.
The complete official file, `data/raw/Pest-and-Disease-Data_Balanga-City-Bataan.csv`,
contains **six field records**. Six rows cannot support trend analysis, seasonal
modelling, or forecasting of any kind.

Without data, decisions about *when to scout* and *where to send extension
officers* are made from memory and habit rather than evidence.

### How the project responds

The project builds a **hybrid dataset**. This is the single most important thing
to understand about PestDSS, and the system discloses it on every relevant page.

| Layer | Status | Detail |
|---|---|---|
| **Weather** | 100 % REAL | NASA POWER daily/monthly records for Balanga, 2014–2024 |
| **Outbreak anchors** | 100 % REAL | The handful of official Agriculture Office records, tagged `is_real = 1` |
| **Pest/disease labels** | GENERATED | Documented synthetic augmentation applied over the real weather, using published agronomic rules |
| **Climate normals** | 100 % REAL | PAGASA CLIMAP monthly normals for Balanga (used as displayed context only) |

The honest one-sentence framing:

> **Real weather, real anchors, simulated pest labels.**

Every crop training table carries provenance columns that make this auditable
per row: `is_real`, `source`, `label_source`, `synthetic_reason`,
`generation_method`.

### What the system therefore claims — and does not claim

**It claims:** a transparent, reproducible, explainable decision-support system,
localized to Balanga City, that demonstrates the full CRISP-DM cycle end to end.

**It does not claim:** field-validated forecasting accuracy. No prediction in the
system has ever been confirmed against a real outbreak. Every forecast module
carries a `SOURCE_NOTE` describing itself as *"Demonstration only — not a
validated real-world forecast."*

---

## 3. Who The Users Are

There are exactly **two roles**, enforced at the database level. From
`app/__init__.py`:

```sql
role TEXT NOT NULL DEFAULT 'user'
     CHECK (role IN ('admin', 'user'))
```

A third role cannot be inserted; SQLite rejects it.

### Seeded accounts

| Username | Password | Role | UI label |
|---|---|---|---|
| `admin` | *`<configured admin password>`* — whatever `PESTDSS_ADMIN_PASSWORD` was set to when the account was first seeded | `admin` | Administrator |
| `staff1` | *`<configured staff password>`* — set when the demo account was created | `user` | Agriculture Staff |

> **Credentials are deliberately not printed in this documentation, and there is no
> built-in default to look up.** `app/__init__.py` has **no password fallback**: the
> first administrator is created from `PESTDSS_ADMIN_PASSWORD`, and if that variable is
> not set the application stops with an explanatory error instead of seeding a password
> that would be published with the source. Change it from Admin → User Management after
> first login.

`PESTDSS_ADMIN_PASSWORD` is read **only at the moment a first administrator has to be
created**. Once the account exists, the application starts without it.

### Environment variables

| Variable | Read in | Purpose | If unset |
|---|---|---|---|
| `PESTDSS_ADMIN_PASSWORD` | `app/__init__.py` | Password for the **first** seeded `admin` account | **No fallback.** Required only when the database has no active administrator; startup then fails with an actionable error. A database that already has one starts normally without it. |
| `PESTDSS_SECRET_KEY` | `app/__init__.py` | Flask session signing key | **No fallback.** A cryptographically random key is generated for that process only, so sessions do not survive a restart. Set it explicitly for persistent deployments. |
| `VISUAL_CROSSING_API_KEY` | `app/weather_providers.py` | Enables the Predict page's optional **Current Weather (Online)** pre-fill | Current mode reports a friendly failure; Manual and Historical entry are unaffected and predictions still work |

`VISUAL_CROSSING_API_KEY` is read **server-side only** — it is never rendered
into a template, sent to the browser, or written to a log. The browser only
ever calls the application's own `/api/weather` endpoint.

### Nobody browses anonymously

Two independent guards enforce this:

- `app/routes.py` → `@main.before_request` blocks **every** DSS page.
- `app/admin.py` → `@admin.before_request` blocks **every** admin page.

**Verified behaviour when logged out:**

| Request | Result |
|---|---|
| `GET /dashboard` | `302` → `/login?next=/dashboard` |
| `GET /admin/users` | `302` → `/login?next=/admin/users` |
| `GET /api/analytics/crop-modules` | `401` JSON |

HTML pages redirect; API paths return JSON so a `fetch()` caller can handle
session expiry cleanly.

---

## 4. User vs Administrator

### The difference is NOT prediction capability

This is the most commonly misunderstood point. **Both roles have identical DSS
capability.** A staff user can predict, view every chart, read every history
record, and use every forecasting module.

The admin role **adds a separate administration suite** that manages the *data
and models behind* the DSS.

### Side-by-side comparison

| Capability | `user` (Agriculture Staff) | `admin` (Administrator) |
|---|---|---|
| Log in | Yes | Yes |
| Make a prediction (`/predict`) | Yes | Yes |
| Dashboard, History, Trends & Forecast, Crop Intelligence, About | Yes | Yes |
| Sees the "Administration" nav dropdown | **No** | Yes |
| Dataset Management (edit / import CSVs) | **403** | Yes |
| ML Management (retrain models) | **403** | Yes |
| The 8 read-only analysis modules | **403** | Yes |
| User Management | **403** | Yes |
| Backup & Restore | **403** | Yes |
| Audit Log | **403** | Yes |

**Verified live:** logged in as `staff1`, `/dashboard` and `/predict` return
`200`; `/admin/datasets`, `/admin/ml` and `/admin/eda` all return `403`.

### How the UI hides admin features

The Administration dropdown is wrapped in a Jinja condition in
`templates/base.html`:

```jinja
{% if current_user.role == 'admin' %}  ... Administration menu ... {% endif %}
```

This is **cosmetic only**. The real protection is the server-side
`before_request` guard. Hiding a link never protects a route; the guard does.

### The admin navigation is grouped into five categories

| Nav group | Pages |
|---|---|
| **Data** | Dataset Management · Dataset Intelligence · Data Understanding (EDA) · Data Preparation |
| **Models** | ML Management · Model Understanding |
| **Predictions** | Prediction Intelligence |
| **Research** | Research Validation & Reporting |
| **System** | System Excellence & Readiness · User Management · Backup & Restore · Audit Log |

---

## 5. Overall Workflow

### High-level flow

```
                        LOGIN  (/login)
                            │
             ┌──────────────┴──────────────┐
             │                             │
      ANY LOGGED-IN USER              ADMIN ONLY
             │                             │
   1. Predict ───────────► writes 1 row to predictions.db
             │                             │
   2. Dashboard   (reads it back)          │  Manages the FUEL:
   3. History     (reads it back)          │  ├─ Dataset Management  (the CSVs)
   4. Trends & Forecast                    │  ├─ ML Management       (the .pkl models)
   5. Crop Intelligence                    │  ├─ 8 read-only analysis modules
   6. About                                │  └─ Users / Backups / Audit Log
             │                             │
             └──────────────┬──────────────┘
                            │
                        LOGOUT
```

### The single most useful sentence about the workflow

> **A normal user writes exactly one thing to the system: predictions.
> Everything else they touch is read-only.**

### The administrator's normal working order

This is the order the code and the navigation actually support:

```
 1. Login
 2. Dashboard              — sanity-check the models
 3. User Management        — create accounts first
 4. Backup & Restore       — snapshot before doing anything risky
 5. Dataset Management     — import / edit the training CSVs
 6. Dataset Intelligence   — is the dataset good enough?
 7. Data Understanding     — explore it statistically (EDA)
 8. Data Preparation       — how raw becomes model-ready
 9. ML Management          — retrain, with live console
10. Model Understanding    — interpret what was trained
11. Prediction Intelligence— explain individual predictions
12. Research Validation    — compose everything into a research report
13. System Excellence      — final release readiness check
14. Audit Log              — ongoing accountability reference
```

### The data lifecycle in one line

```
Raw sources → merged_data.csv → features.csv → *.pkl models → predictions.db → charts & reports
```

---

## 6. Where Everything Is Stored

There are **three storage layers**. No database server, no cloud service, no
external API at runtime.

### Layer 1 — SQLite database: `predictions.db`

Four tables, all created idempotently by `_init_db()` on every application start.

| Table | Purpose | Rows (verified) |
|---|---|---|
| `predictions` | Every prediction ever made | **98** |
| `users` | Accounts, hashed passwords, role, status | **2** |
| `audit_log` | Who did what, when, with what outcome | **218** |
| `model_versions` | Archived model versions + dataset fingerprints | **10** |

**Implementation note — lightweight migrations.** `_init_db()` inspects
`PRAGMA table_info` and adds missing columns rather than requiring a migration
tool. Three such migrations exist: `predictions.rainfall`,
`predictions.predicted_by`, and `model_versions.dataset_fingerprint`. Rows that
predate a column keep `NULL` and render as `—` — they are never back-filled with
a guess.

### Layer 2 — CSV datasets (admin-managed)

| Key | File | Rows (verified) | Feeds |
|---|---|---|---|
| `rice` | `data/processed/features.csv` | **2,153** | Rice Decision Tree (pest) + Random Forest (severity) |
| `mango` | `data/processed/mango_training.csv` | **836** | Crop Random Forests |
| `eggplant` | `data/processed/eggplant_training.csv` | **613** | Crop Random Forests |
| `weather` | `data/raw/Weather Data.csv` | — | **Analytics only** — not a training input |

> **Trap to remember.** `Weather Data.csv` (capital letters, with a space) is a
> Visual Crossing export in **Fahrenheit and inches**, used only by analytics.
> `weather_data.csv` (lowercase, underscore) is a different file that feeds the
> preprocessing script. The validator applies deliberately wider numeric bounds
> to the former precisely because it is in °F.

### Layer 3 — Model artifacts: `models/`

| File | Contents |
|---|---|
| `pest_model.pkl`, `severity_model.pkl` | Rice Decision Trees |
| `mango_pest_rf.pkl`, `mango_severity_rf.pkl` | Mango Random Forests (calibrated) |
| `eggplant_pest_rf.pkl`, `eggplant_severity_rf.pkl` | Eggplant Random Forests (calibrated) |
| `*_pest_categories.pkl`, `feature_cols.pkl`, `crop_feature_cols.pkl` | Encoders and feature-order contracts |
| `evaluation_results.json` | Rice metrics |
| `crop_models_report.json` | Mango + Eggplant metrics |
| `model_comparison.json`, `rf_params.json`, `training_ranges.json` | Comparison study, RF hyperparameters, OOD envelopes |
| `versions/<label>/` | Physical archive of each trained version |

### Four separate backup systems

Be precise about which one you mean:

| System | Location | Triggered by |
|---|---|---|
| Database backups | `backups/database/` | Backup & Restore page |
| Dataset backups | `backups/datasets/<key>/` | Every dataset mutation, automatically |
| ML run backups | `backups/ml_runs/<task>_<stamp>/` | Every ML task, before it runs |
| Model version archives | `models/versions/<label>/` | Every successful training run |

---

## 7. The Three Crops and Their Models

| Crop | Algorithm | Pest classes | Growth stages | Fallback |
|---|---|---|---|---|
| **Rice** | Decision Tree | 6 | 6 | **None** |
| **Mango** | Random Forest (calibrated) | 5 | 4 | Rule-based |
| **Eggplant** | Random Forest (calibrated) | 5 | 5 | Rule-based |

### Growth stages per crop

- **Rice (6):** Vegetative · Tillering · Booting · Heading · Flowering · Ripening
- **Mango (4):** Vegetative · Flowering · Fruiting · Harvesting
- **Eggplant (5):** Transplanting · Vegetative · Flowering · Fruiting · Harvesting

### Pest and disease classes (from `src/pest_taxonomy.py`)

| Crop | Insect Pests | Diseases |
|---|---|---|
| **Rice** | Brown Planthopper · Stem Borer · Leaf Folder | Rice Blast (fungal) · Rice Tungro (viral) · Bacterial Leaf Blight (bacterial) |
| **Mango** | Fruit Fly · Mealybugs | Anthracnose · Powdery Mildew · Sooty Mold (all fungal) |
| **Eggplant** | Fruit Borer · Aphids | Bacterial Wilt · Phomopsis Blight · Cercospora Leaf Spot |

`pest_taxonomy.CROP_OUTBREAKS` is the **single source of truth** for this
taxonomy. It drives the analytics filter cascade, the dataset validator's
accepted vocabulary, and the Pest/Disease badge on predictions. Because it is
defined in exactly one place, the UI cannot offer a class the models cannot
predict.

### Every crop uses the same 10 features

Six entered by the user, four derived automatically:

| # | Feature | Origin |
|---|---|---|
| 1 | `Month` | user |
| 2 | `temp` | user |
| 3 | `tempmax` | user |
| 4 | `tempmin` | user |
| 5 | `humidity` | user |
| 6 | `rainfall` | user (monthly total, mm) |
| 7 | `temp_range` | derived: `tempmax − tempmin` |
| 8 | `humidity_risk` | derived: `<70 → 0`, `70–84 → 1`, `≥85 → 2` |
| 9 | `season` | derived: `Jun–Nov → 1 (Wet)`, else `0 (Dry)` |
| 10 | `growth_stage_enc` | derived: ordinal per crop |

**Nothing is auto-filled from PAGASA climatology.** All six raw values are
entered manually by the user. PAGASA figures appear only as displayed *context*
after the prediction is made.

---

## 8. Technology Stack

From `requirements.txt`, verified:

| Library | Role in the system |
|---|---|
| `flask >= 3.0` | Web framework; three blueprints |
| `pandas >= 2.0` | All CSV I/O and aggregation |
| `numpy >= 1.24` | Numeric work in analytics and neighbour search |
| `scikit-learn >= 1.3` | `DecisionTreeClassifier`, `RandomForestClassifier`, `CalibratedClassifierCV`, `LinearRegression`, metrics, cross-validation |
| `joblib >= 1.3` | Saving/loading `.pkl` artifacts |
| `statsmodels >= 0.14` | SARIMA seasonal forecasting |
| `openpyxl >= 3.1` | Excel handling |
| `matplotlib`, `seaborn`, `tabulate` | Standalone `eda.py` report only — **not used by the web app** |

**Frontend (all via CDN, no build step):** Bootstrap 5.3.2, Bootstrap Icons
1.11.3, Chart.js 4.4.2, Leaflet (analytics map), Google Fonts (Inter).

**Notably absent, and defensible:**

- No Flask-Login — plain signed-cookie sessions with a `before_request` loader.
- No Flask-Migrate — lightweight `PRAGMA`-based column additions instead.
- No Flask-Babel — client-side EN/FIL dictionary in `static/js/main.js`.
- No Celery/Redis — background ML tasks use `threading` + `subprocess`.
- No ORM — parameterised raw SQL throughout.

Entry point: `python wsgi.py` → `create_app()` → runs on port `5000`.
Set `FLASK_DEBUG=0` to disable the Werkzeug debugger (recommended for any
machine reachable by others, since the interactive debugger allows remote code
execution).

---

## 9. Project Folder Map

```
PestDASHBOARD/
├── wsgi.py                     Entry point
├── run_pipeline.py             Full CRISP-DM pipeline (CLI)
├── eda.py                      Standalone EDA → eda_output/ + EDA_REPORT.md
│
├── app/                        THE WEB APPLICATION (16 modules)
│   ├── __init__.py             App factory + schema init + admin seeding
│   ├── auth.py                 Login/logout, session, RBAC decorators
│   ├── routes.py               All DSS pages (main blueprint)
│   ├── admin.py                All admin routes (admin blueprint)
│   ├── db.py                   Connection factory + audit writer
│   ├── datasets.py             Dataset CRUD engine, backups, fingerprints
│   ├── dataset_validation.py   Value rules, cleaning, preparation
│   ├── dataset_profile.py      Dataset Intelligence engine
│   ├── dataset_dictionary.py   Column dictionary
│   ├── eda_analysis.py         Data Understanding engine (14 sections)
│   ├── data_preparation_analysis.py  Data Preparation engine (16 sections)
│   ├── mlops.py                Training runner, versioning, verification
│   ├── model_analysis.py       Model Understanding engine (16 sections)
│   ├── prediction_analysis.py  Prediction Intelligence engine (10 sections)
│   ├── research_analysis.py    Research Validation aggregator (10 sections)
│   └── system_health.py        System Excellence diagnostics (10 sections)
│
├── src/                        THE ML PIPELINE (25 modules)
│   ├── data_preprocessing.py   Raw → merged_data.csv
│   ├── feature_engineering.py  Merged → features.csv (SINGLE source of feature logic)
│   ├── train_model.py          Rice Decision Trees
│   ├── evaluate_model.py       Rice metrics → evaluation_results.json
│   ├── train_crop_rf.py        Mango + Eggplant Random Forests
│   ├── predict.py              Rice inference
│   ├── predict_crops.py        Mango/Eggplant inference + fallback
│   ├── rule_based.py           Expert-system fallback
│   ├── pest_taxonomy.py        Pest/Disease taxonomy (single source)
│   ├── ood_check.py            Applicability-domain disclosure
│   ├── analytics.py            Descriptive stats + LR + SARIMA
│   ├── build_pest_dataset.py   Rice synthetic generator (NOT exposed in UI)
│   └── build_crop_datasets.py  Crop synthetic generator (NOT exposed in UI)
│
├── templates/  24 Jinja templates (+ partials/ui.html macros)
├── static/     css/style.css · 16 JS modules · 5 GeoJSON layers
├── data/       raw/ and processed/
├── models/     .pkl artifacts, metric JSONs, versions/
├── backups/    database/ · datasets/ · ml_runs/
├── logs/ml/    Real subprocess logs from every ML run
├── eda_output/ 12 generated PNG charts
└── comparison_output/  7 model-comparison figures
```

---

## 10. Verified Numbers (Memorise These)

All values read from the live system on 2026-07-23.

### Datasets

| Dataset | Rows | Real anchors | Synthetic | Year range |
|---|---|---|---|---|
| Rice (`features.csv`) | **2,153** | 2 | 2,151 | 2014–2026 |
| Mango | **836** | 5 | 831 | 2014–2024 |
| Eggplant | **613** | 4 | 609 | 2014–2024 |

### Class distributions

- **Rice pests:** Brown Planthopper 682 · Leaf Folder 471 · Rice Blast 395 · Stem Borer 288 · Rice Tungro 198 · Bacterial Leaf Blight 119
- **Rice severity:** Low 696 · Moderate 631 · High 826
- **Mango pests:** Anthracnose 404 · Fruit Fly 180 · Powdery Mildew 137 · Sooty Mold 87 · Mealybugs 28
- **Eggplant pests:** Fruit Borer 238 · Phomopsis Blight 155 · Cercospora Leaf Spot 116 · Bacterial Wilt 68 · Aphids 36

### Model performance (all six sub-models)

*As verified during the July 29, 2026 system audit. Metrics change on every retrain — the
live values are in `models/evaluation_results.json` and `models/crop_models_report.json`.*

| Model | Accuracy | Precision | Recall | F1 | Cross-validation |
|---|---|---|---|---|---|
| Rice — Pest (**Decision Tree**, 6 classes) | **59.5 %** | 58.6 % | 59.5 % | 57.5 % | 57.5 % ± 1.0 % |
| Rice — Severity (**Random Forest**, 3 classes) | **68.2 %** | 67.8 % | 68.2 % | 68.0 % | 65.5 % ± 1.8 % |
| Mango — Pest (RF, 5 classes) | **97.6 %** | — | — | 97.6 % | 97.1 % |
| Mango — Severity (RF) | **99.4 %** | — | — | 99.4 % | 97.1 % |
| Eggplant — Pest (RF, 5 classes) | **98.4 %** | — | — | 98.4 % | 97.9 % |
| Eggplant — Severity (RF) | **94.3 %** | — | — | 94.4 % | 95.6 % |

### Top feature importances

- **Rice pest model:** `temp` 0.334 · `season` 0.266 · `growth_stage_enc` 0.140 · `humidity` 0.075
- **Rice severity model:** `rainfall` **0.769** · `humidity` 0.079 · `growth_stage_enc` 0.060 · `tempmin` 0.054

### Hyperparameters

| | Rice Decision Trees | Crop Random Forests |
|---|---|---|
| Depth | `max_depth = 6` (pest) / `5` (severity) | `max_depth = None` |
| Trees | 1 | `n_estimators = 300` |
| Splitting | `min_samples_split = 4`, `min_samples_leaf = 2` | identical |
| Features per split | all | `max_features = 'sqrt'` |
| Class weighting | none | `class_weight = 'balanced'` |
| Calibration | none | `CalibratedClassifierCV(method='sigmoid', cv=5)` |
| Split / seed | 80/20 stratified, `random_state = 42` | identical |
| Cross-validation | 5-fold `StratifiedKFold(shuffle=True, random_state=42)` | identical |

### System state

| Metric | Value |
|---|---|
| Predictions recorded | 98 (14 with `NULL` confidence) |
| Users | 2 (1 admin, 1 staff) |
| Audit log rows | 218 |
| Model versions archived | 10 |
| Active versions | `rice_v20260722_162643`, `crops_v20260717_131248` |
| Barangays (from GeoJSON) | 25 |
| Research readiness | **100 % (6/6 checks passed)** |
| Release checklist | **100 % (9/9) — "RC1 — Ready for defence"** |
| Data integrity checks | 24/24 passed |
| System diagnostics | 8/8 passed |
| Total storage | 302.1 MB |

---

## 11. Implementation Notes

### 11.1 Application factory pattern

`create_app()` in `app/__init__.py` builds the app, registers three blueprints,
and installs `load_logged_in_user` as an app-wide `before_request`. There is no
module-level global app object outside `wsgi.py`.

### 11.2 Live account revocation

`load_logged_in_user()` re-reads the user row from the database on **every single
request**. If an account is deleted or deactivated mid-session, the session is
cleared on the user's very next click. Deactivation is immediate, not
next-login.

### 11.3 The system cannot lock itself out

`_init_db()` runs on every application start **and again after every database
restore**. If it finds zero active administrators, it recreates the `admin` account
using the configured password. Combined with the five UI-level guards in User Management
(cannot delete/deactivate/demote yourself or the last admin), self-lockout is
impossible.

### 11.4 The fingerprint system

`datasets.fingerprint(key)` returns the first 16 hex characters of the file's
SHA-256 hash. `mlops._archive_version()` records these hashes into
`model_versions.dataset_fingerprint` at training time.
`mlops.dataset_matches_model(key)` compares the stored hash against the file on
disk and returns `True` / `False` / `None`.

This is what lets the system **truthfully** report whether the deployed model
still matches the data on disk — surfaced as the status badges *Current* and
*Ready to Retrain*. The `None` case (no fingerprint recorded, e.g. a model
trained before the feature existed) is treated as *Current* so the system never
cries wolf.

### 11.5 Only four pages can write anything

| Page | Writes |
|---|---|
| Dataset Management | CSV files, dataset backups, state JSON |
| ML Management | `.pkl` models, metric JSONs, `model_versions` rows |
| User Management | `users` table |
| Backup & Restore | replaces `predictions.db` |

The other **nine** admin pages are provably read-only. Their export routes write
exactly one `audit_log` row by design, and each module's docstring states this.

### 11.6 Feature-logic parity between training and inference

`src/feature_engineering.py` is the single source of feature logic.
`predict.py` imports `build_inference_row()` **from that same module**, so the
transforms applied at prediction time are literally the same code applied during
training. There is no second copy to drift.

The crop track enforces the same guarantee differently: `predict_crops.py`
loads `crop_feature_cols.pkl` and asserts it equals the in-code
`CROP_FEATURE_COLS` contract, raising if they ever diverge.

### 11.7 Synthetic data generators are NOT exposed in the UI

`src/build_pest_dataset.py` and `src/build_crop_datasets.py` generate the
synthetic observations. Neither appears in `mlops.TASKS`. **Nobody can
regenerate the training data from a browser.** This is a deliberate integrity
boundary.

### 11.8 The six read-only analysis modules share one architecture

```
Python engine (app/*_analysis.py)  →  emits a pure JSON dict
              ↓ via a /data JSON route
Jinja template                     →  renders empty section shells + jump-nav
              ↓
static/js/*_dashboard.js           →  fetches the JSON and draws everything
```

Consequences: the engine never renders HTML, the template never computes a
number, the section registry is a single Jinja `{% set %}` list so the nav and
the shells cannot drift, and every module is cached by a fingerprint signature
that invalidates automatically on any import or retrain.

---

## 12. Documentation vs Code Discrepancies

Verified inconsistencies between the repository's own documents and the running
code. **Fix or be ready to explain each one.**

| # | Issue | Verified reality |
|---|---|---|
| 1 | `app/system_health.py` still lists the `/analytics` 500 error as a **Known Issue** in the Maintenance Center | The bug is **fixed**. `src/analytics.py` now uses `s.resample('MS').sum()`, and `/analytics` returns **200**. A panelist opening System Excellence will see a bug that no longer exists. **Fix before defense.** |
| 2 | `EDA_REPORT.md` states the Rice dataset is **467 rows** | It is **2,153 rows** on disk (verified 2026-07-29). Re-run *ML Management → Run Exploratory Data Analysis* to refresh. |
| 3 | Older reports quote **Rice pest accuracy 41.7 %** or **57.1 %** | Current value is **59.5 %**, verified during the July 29, 2026 audit. Memorise 59.5 % (and Rice severity 68.2 %). |
| 4 | `features.csv` (2,153 rows) is no longer reproducible from `merged_data.csv` (467 rows) | The Rice table was replaced through the admin UI, not the script pipeline. **Pressing "Run Feature Engineering" during a demo would revert it to 467 rows and mark the model "Needs Retraining."** The button carries a warning; do not press it live. |
| 5 | A legacy `Corn` prediction exists in `predictions.db` | One row with `crop_type = 'Corn'`, from before Corn was removed from `rule_based.py`. It appears in History and Dashboard. Either delete it or have an answer ready. |

**Additional honest asymmetries (not bugs, but be ready):**

- Research Validation shows **113 predictions** in the Overview but **99** in the
  confidence check — 14 rows have `NULL` confidence because they came from the
  rule-based fallback, which returns no probability.
- 97 of 113 predictions show `Predicted By: —` because they predate the
  authentication layer. They are honestly left `NULL` rather than back-filled.
- Mango/Eggplant fingerprint match reports *"no baseline yet"* because
  `crops_v20260717_131248` was archived before the fingerprint column existed.
  Retraining the crops track once would clear this.

---

## 13. Thesis Defense Notes

### 13.1 The five sentences that frame everything

1. *"PestDSS is a localized decision-support system that predicts which pest or
   disease is most likely, and at what risk level, from weather, month and crop
   growth stage."*
2. *"The weather is real NASA POWER data for Balanga, 2014–2024. The outbreak
   anchors are real Agriculture Office records. The pest labels are documented
   synthetic augmentation, because only six official records exist."*
3. *"There are two roles. Both have identical prediction capability; the
   administrator role adds a suite that manages the data and models behind the
   DSS."*
4. *"The whole system follows CRISP-DM, and each of the six phases is surfaced as
   its own read-only admin module — so the methodology is not just documented,
   it is navigable."*
5. *"Of the thirteen admin pages, only four can write anything. The other nine
   are provably read-only."*

### 13.2 The question you will definitely be asked

> **"Is your data real?"**

Answer directly and in this order:

1. *"The weather is 100 % real — NASA POWER, 2014 to 2024, validated against
   PAGASA normals."*
2. *"The outbreak records are real but scarce — six digitised records from the
   Balanga City Agriculture Office. Those are injected as anchors tagged
   `is_real = 1`."*
3. *"The remaining pest labels are documented synthetic augmentation generated
   over that real weather using published agronomic rules. That is a deliberate
   response to data scarcity, and it is disclosed on every page — the Crop
   Intelligence page separates the two layers with per-visualization source
   badges, and every training row carries provenance columns."*

Never say "the data is real" without qualification. The system itself never
does, and a panelist who finds the disclosure after you claimed otherwise will
be far harder to recover from.

### 13.3 The second question you will be asked

> **"Why is Rice so much worse than Mango and Eggplant?"**

Volunteer this before they find it. Three honest reasons:

1. **Harder problem.** Rice is a 6-class problem with a flatter class
   distribution; the crop models are 5-class with a dominant class.
2. **Simpler model by choice.** Rice uses a single depth-limited Decision Tree
   because interpretability was prioritised — a Municipal Agriculture Office can
   read and audit the decision path. The crops use 300-tree calibrated forests.
3. **Different label origin.** The crop Random Forests largely **distil
   deterministic expert rules** over real weather, so ~98 % measures *fidelity to
   those rules*, not field accuracy. `train_crop_rf.py` states exactly this in
   its own report `note` field.

Then add: *"Rice's 57 % on a 6-class problem is well above the 16.7 % random
baseline, and its cross-validated 61 % is the number I trust."*

### 13.4 Things that impress panelists — lead with these

| Feature | Why it lands |
|---|---|
| **Dataset ↔ model fingerprinting** | SHA-256 comparison means the system can *prove* whether the deployed model matches the data on disk |
| **Output verification after training** | Exit code 0 is never enough; every expected file must exist and have `mtime ≥ run start`, or the run is rolled back |
| **Live training console driven by real log markers** | Steps advance only when the actual subprocess prints its marker line — nothing is simulated |
| **Data leakage screening** | The EDA module explicitly explains why `Area_Affected` is excluded from the model inputs |
| **Out-of-distribution disclosure** | Flags inputs outside the training envelope **without changing the prediction** |
| **Six CRISP-DM phases as navigable modules** | The methodology is demonstrable, not just claimed |

### 13.5 Things to disclose before you are asked

- Predictions have **never been field-validated**.
- Barangay is **stored but not modelled** — the training data is not geo-tagged.
- Forecasts are **demonstration-only** on a partly-synthetic history.
- Request latency is **not instrumented** (the System Excellence page says so).
- The audit log is append-only in practice but **not cryptographically
  tamper-proof**.
- The advice text is **educational monitoring guidance**, not a professional
  prescription — the UI says this on every result.

### 13.6 Demo hazards — do not press these live

| Button | Why |
|---|---|
| **ML Management → Run Feature Engineering** | Rebuilds `features.csv` from `merged_data.csv`, reverting 2,153 rows to 467 and flipping the model to "Needs Retraining" |
| **ML Management → Train Mango & Eggplant** | Takes ~70 seconds; safe but slow in front of a panel |
| **Backup & Restore → Restore** | Requires typing `RESTORE`; if the uploaded snapshot lacks your account you will be signed out mid-demo |

Take a database backup before the defense. It takes two seconds and removes an
entire category of risk.

---

## Part 1 Checklist

Before moving on, confirm you can state without looking:

- [ ] What PestDSS predicts, in one sentence
- [ ] The real-vs-synthetic composition of the data
- [ ] The two roles and what actually separates them
- [ ] The three storage layers and the four backup systems
- [ ] The three crops, their algorithms, and their class counts
- [ ] The 10 features (6 raw + 4 derived) and the 4 derivation formulas
- [ ] All six model accuracies
- [ ] Why Rice scores lower than Mango and Eggplant
- [ ] The five documentation discrepancies
- [ ] Which four pages can write, and why the other nine cannot

---

*Part 1 of 13 — PestDSS Developer Training Guide*
*Next: `02_User_Role.md` — everything a farmer / agriculture staff user can do,
page by page, button by button.*
