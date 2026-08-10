# Part 14 — Development Tools

The technologies actually used to build PestDSS Bataan. Every entry was verified against
the project — its dependency file, its imports, its templates, or the running interpreter.
Each is described by **the role it plays inside PestDSS**, not by a generic definition.

§9 lists the technologies commonly assumed to be present that are **not** used, so the
chapter cannot be misread.

---

## Table of Contents

1. [Summary table](#1-summary-table)
2. [Programming language](#2-programming-language)
3. [Web framework and server-side stack](#3-web-framework-and-server-side-stack)
4. [Database](#4-database)
5. [Data handling and machine learning](#5-data-handling-and-machine-learning)
6. [Frontend technologies](#6-frontend-technologies)
7. [External data sources and services](#7-external-data-sources-and-services)
8. [Development environment and supporting tools](#8-development-environment-and-supporting-tools)
9. [Technologies NOT used](#9-technologies-not-used)
10. [Dependency and versioning notes](#10-dependency-and-versioning-notes)
11. [Part 14 Checklist](#part-14-checklist)

---

## 1. Summary table

Versions are those verified in the development environment on 2026-07-29. The project's
`requirements.txt` specifies minimums rather than pins — see §10.

| Layer | Technology | Version verified | Declared in `requirements.txt` |
|---|---|---|---|
| Language | Python (CPython) | 3.14.3 | — |
| Web framework | Flask | 3.1.3 | `flask>=3.0.0` |
| Templating | Jinja2 | 3.1.6 | via Flask |
| Security / WSGI utilities | Werkzeug | 3.1.8 | via Flask |
| Database | SQLite | 3.50.4 engine, via Python's `sqlite3` | standard library |
| Data handling | pandas | 3.0.2 | `pandas>=2.0.0` |
| Numerics | NumPy | 2.4.4 | `numpy>=1.24.0` |
| Machine learning | scikit-learn | 1.8.0 | `scikit-learn>=1.3.0` |
| Model persistence | joblib | 1.5.3 | `joblib>=1.3.0` |
| Statistical forecasting | statsmodels | 0.14.6 | `statsmodels>=0.14.0` |
| Plotting (EDA script) | matplotlib | 3.11.0 | `matplotlib>=3.7.0` |
| Statistical plots (EDA script) | seaborn | 0.13.2 | `seaborn>=0.12.0` |
| Markdown tables (EDA script) | tabulate | 0.10.0 | `tabulate>=0.9.0` |
| Spreadsheet export | openpyxl | 3.1.5 | `openpyxl>=3.1.0` |
| UI framework | Bootstrap | 5.3.2 | CDN |
| Icons | Bootstrap Icons | 1.11.3 | CDN |
| Charts | Chart.js | 4.4.2 | CDN |
| Maps | Leaflet | 1.9.4 | CDN |
| Typeface | Inter | — | Google Fonts CDN |
| Diagrams | Mermaid (source), Graphviz 12.2.1 (rendering) | — | — |

---

## 2. Programming language

### Python 3.14.3

**Role in PestDSS.** The entire server side is Python: the Flask application, the database
access layer, the dataset construction and validation pipeline, the model training and
evaluation scripts, and all nine administrator analysis engines. Python was the appropriate
choice because it is the language in which the machine-learning ecosystem the study depends
on — scikit-learn, pandas, NumPy — is written, which means the same language handles the
research pipeline and the web application without any bridge between them.

**How this was verified.** The interpreter reports 3.14.3, and every compiled bytecode file
in the project carries the `cpython-314` tag.

**Standard-library modules used directly**, worth noting because they avoid extra
dependencies:

| Module | Used for |
|---|---|
| `sqlite3` | All database access. No ORM. |
| `urllib.request` | Calling the Visual Crossing weather API — no HTTP library was added. |
| `hashlib` | SHA-256 dataset fingerprints for the retraining check. |
| `subprocess`, `threading` | Running training tasks in the background with a live log. |
| `csv`, `json`, `os`, `shutil` | Dataset reading, reports, backups. |

---

## 3. Web framework and server-side stack

### Flask 3.1.3

**Role in PestDSS.** Flask handles routing, authentication, prediction requests,
administration pages, the JSON API, and the communication between the browser interface and
the machine-learning services. Specifically:

- **Routing** — 61 routes across three blueprints: `auth` (login/logout), `main` (prediction,
  dashboard, analytics, history, API) and `admin` (all administrative modules).
- **Blueprints** — the grouping mechanism that makes role enforcement structural: one guard
  is registered per blueprint, so every route inside inherits it and no page can be
  accidentally left unprotected.
- **Sessions** — signed cookies carrying the logged-in identity, with a 30-day lifetime.
- **Request handling** — reading the prediction form, validating it, calling the predictor,
  and rendering the result.
- **File streaming** — serving dataset exports, backups, generated reports and diagram
  figures as downloads.
- **Error handling** — a custom 403 page, with JSON responses instead of HTML for `/api/…`
  routes.

Flask was appropriate because PestDSS needs a small, explicit web layer around an existing
research pipeline. A larger framework would have imposed an ORM and a project structure the
system does not need — the database is four tables accessed with direct SQL.

**Evidence.** `app/__init__.py` (application factory), `app/routes.py`, `app/admin.py`,
`app/auth.py`.

### Jinja2 3.1.6

**Role.** Renders every HTML page from templates in `templates/`, with `base.html` providing
the shared layout and each page extending it. Reusable interface components are defined as
Jinja macros in `templates/partials/`.

**A project convention worth recording:** Jinja is deliberately kept out of executable
`<script>` blocks and inline styles. Data reaches JavaScript through JSON data islands and
`data-` attributes instead. This keeps the editor's HTML, CSS and JavaScript validators
working on every file, rather than being disabled to tolerate template syntax.

### Werkzeug 3.1.8

**Role.** Two specific jobs, both security-related:

- `generate_password_hash` and `check_password_hash` — one-way password hashing and
  verification. Passwords are never stored in a recoverable form.
- `secure_filename` — sanitising uploaded file names before they touch the filesystem, used
  in dataset import and database restore.

Werkzeug arrives as a Flask dependency and is not listed separately in `requirements.txt`,
although the project imports it directly. This is noted in §10.

---

## 4. Database

### SQLite 3.50.4, through Python's `sqlite3` module

**Role in PestDSS.** Stores the four things the system must remember: predictions, user
accounts, the audit trail, and the model version registry. The entire database is one file,
`predictions.db`, at the project root.

**Why SQLite is the right tool here.** PestDSS is a single-node deployment for one local
government agriculture office. SQLite requires no database server, no network configuration,
no separate credentials, and no ongoing administration. Two system features depend directly
on the single-file design:

- **Backup** copies one file, using SQLite's online backup API so the snapshot is consistent
  even while the application is running.
- **Restore** validates an uploaded file is a genuine SQLite database with the expected
  structure, then replaces the live file atomically.

**Access pattern.** SQL is written directly. There is no object-relational mapper —
no SQLAlchemy, no Django models, no Peewee. With four tables and straightforward queries, an
ORM would add a layer without removing work.

**Evidence.** `app/db.py:16-19`, schema at `app/__init__.py:19-130`.

---

## 5. Data handling and machine learning

### pandas 3.0.2

**Role.** The workhorse of the data pipeline. Reads the CSV datasets; performs the cleaning
steps (type coercion, dropping rows with missing critical values, median filling, duplicate
removal); merges pest observations with monthly weather on year and month; computes the
engineered features; and assembles the feature matrix passed to scikit-learn. It is also
used by every administrator analysis module to compute the profiles, EDA sections and
preparation reports shown in the interface.

### NumPy 2.4.4

**Role.** The numeric foundation beneath pandas and scikit-learn. Used directly for
array operations in dataset generation and in computing metrics from stored confusion
matrices.

### scikit-learn 1.8.0

**Role.** The machine-learning library the study is built on. Specifically:

| Component | Used for |
|---|---|
| `DecisionTreeClassifier` | The **deployed rice pest model**. |
| `RandomForestClassifier` | The **deployed rice severity model**, and the base estimator for both crop models. |
| `CalibratedClassifierCV` | Wraps the mango and eggplant forests so their probabilities are meaningful, not just ranked. |
| `train_test_split` | The 80/20 held-out split, stratified by class, with a fixed random seed. |
| `StratifiedKFold`, `cross_val_score` | 5-fold cross-validation — the figures the algorithm choice was based on. |
| `accuracy_score`, `precision/recall/f1`, `confusion_matrix`, `classification_report`, `log_loss`, `brier_score_loss` | The evaluation metrics reported in the dashboard and Model Understanding. |
| `clone` | Cross-validating a copy of the *deployed* estimator, so reported CV always reflects what is actually in production. |

### joblib 1.5.3

**Role.** Saves each trained model to a `.pkl` file and loads it at prediction time. This is
what makes the models *deployed artifacts* rather than code that retrains on every request:
training happens once, deliberately; a prediction just loads a file. joblib is used in
preference to plain `pickle` because it handles the large NumPy arrays inside a Random Forest
efficiently — the mango pest model is about 10 MB.

### statsmodels 0.14.6

**Role.** Provides the SARIMA seasonal forecasting model on the Trends and Forecast page.
It is used for time-series analysis of prediction patterns only, and plays no part in pest
classification.

### matplotlib 3.11.0, seaborn 0.13.2, tabulate 0.10.0

**Role.** Used by the standalone `eda.py` script, which generates static exploratory
analysis images into `eda_output/` and writes `EDA_REPORT.md`. They are **not** used by the
web application: the interactive EDA module in the administrator area computes its data
server-side and draws it in the browser with Chart.js. seaborn degrades gracefully if absent.

### openpyxl 3.1.5

**Role.** Enables spreadsheet-format export of prediction history, so records can be handed
to staff who work in Excel.

---

## 6. Frontend technologies

### HTML5, CSS3 and plain JavaScript

**Role.** The entire interface. There is **no build step, no bundler, no transpiler and no
JavaScript framework** — no React, Vue, Angular, TypeScript, webpack or npm. The project has
no `package.json` and no `node_modules`. Every script in `static/js/` is a plain `.js` file
loaded directly by the browser.

This is a deliberate simplification: the interface is server-rendered by Jinja, and
JavaScript is used for interactivity on top of it. It means the project can be run by anyone
with Python installed, with no front-end toolchain to set up — which matters for a thesis
system that must be demonstrated and handed over.

**CSS.** One stylesheet, `static/css/style.css` (about 1,400 lines), organised around CSS
custom properties for the colour system and typography.

**JavaScript.** 19 files, each owning one page or concern — the weather-source switcher, the
prediction review modal, the analytics dashboard, the map, the six administrator module
renderers, the language toggle, and the help popovers.

### Bootstrap 5.3.2 and Bootstrap Icons 1.11.3

**Role.** The interface framework: the grid that makes pages usable on a phone in the field
as well as on a desktop, plus cards, tables, modals, badges, alerts and the collapsible
sections used for progressive disclosure across the administrator modules. The icon set
provides the visual language for crops, severity levels and module types.

**Loaded from a CDN**, at `templates/base.html:9` (CSS), `:11` (icons) and `:317` (JavaScript
bundle).

### Chart.js 4.4.2

**Role.** Every chart in the system — the dashboard's monthly and severity distributions,
feature-importance bars, the analytics trend and forecast lines, the seasonal comparison, the
confusion-matrix and per-class metric visualisations in Model Understanding, and the EDA
distributions. Loaded globally at `templates/base.html:318`.

### Leaflet 1.9.4

**Role.** The interactive barangay map on the Trends and Forecast page, rendering Balanga's
barangay boundaries and the 5-, 25- and 100-year flood-hazard overlays from GeoJSON files in
`static/gis/`. Loaded only on the analytics page (`templates/analytics.html:1338-1339`), not
globally, because no other page needs it.

### Inter (Google Fonts)

**Role.** The interface typeface, chosen for legibility of numeric data at small sizes.
Loaded at `templates/base.html:14`.

> **A deployment caveat worth recording.** All four libraries and the typeface load from
> content delivery networks. Nothing is bundled locally. The application runs without
> internet access, but loses its styling, charts and map. For a defence in a room with
> unreliable internet, this should be tested in advance. It is listed as future work in
> Part 13 §10.

---

## 7. External data sources and services

### NASA POWER

**Role.** The source of the real daily weather record for Balanga from 2014 to 2024 —
temperature, humidity and precipitation. This is the factual foundation the training
datasets are built on: the synthetic observation rows are generated *over real weather days*
rather than from invented weather.

### PAGASA CLIMAP

**Role.** Philippine monthly climate normals for Balanga, used to validate the NASA POWER
aggregates. The comparison is written to a validation report, so the claim that the weather
data is realistic is checkable rather than asserted.

### Visual Crossing Timeline API

**Role.** Supplies current conditions for the Predict page's "Current" weather mode. Called
server-side with Python's standard-library `urllib` — no HTTP client library was added to
the project.

**Details that matter for reproducibility:**

- Requires an API key supplied through the environment variable `VISUAL_CROSSING_API_KEY`.
  The key is read on the server and never sent to the browser. **No key value appears in the
  project or in this documentation.**
- Responses are cached in memory for 15 minutes, so repeated predictions do not repeatedly
  call the service.
- Monthly values are aggregated using the same rule as the training dataset builder — mean of
  daily values for temperature and humidity, sum for rainfall — so a fetched value is
  comparable with a historical one.
- If the service is unavailable, the page falls back to manual entry rather than failing.

**Evidence.** `app/weather_providers.py:211-392`.

---

## 8. Development environment and supporting tools

### Visual Studio Code

**Role.** The development environment. One project convention is shaped by it: template code
avoids putting Jinja syntax inside `<style>` and `<script>` blocks so that VS Code's built-in
HTML, CSS and JavaScript validators keep working on every file, rather than being disabled to
tolerate template syntax.

### Graphviz 12.2.1

**Role.** Renders the thesis diagrams in Part 11 and Part 15 to print-ready PNG and SVG. The
Mermaid files are the editable source; the Graphviz files are kept in step with them purely
to produce images without adding a Node toolchain to the project. See
[`diagrams/README.md`](diagrams/README.md).

### Mermaid

**Role.** The diagram source format — text-based, so diagrams live alongside the code and are
edited and reviewed like code. Note that the Mermaid command-line renderer is **not**
installed in this project; the `.mmd` files are viewed in VS Code or at mermaid.live, which
is why the Graphviz companions exist.

### Claude Code

**Role.** An AI programming assistant used during development for code review, refactoring,
documentation drafting and system auditing. It is recorded here for transparency about how
the system was built. It is a development-time tool only: no AI service is called by PestDSS
at runtime, and none is required to run it.

### Version control — a limitation to state plainly

**The project is not under Git.** There is no `.git` directory. Versioning is done manually:

- `backups/<feature>_<date>/` — snapshots of source code taken before significant changes.
- `models/versions/<label>/` — archived model sets, indexed by the `model_versions` table.
- `backups/database/`, `backups/datasets/` — data snapshots taken before modifications.

This works and has preserved the project's history, but it lacks what real version control
provides: line-level diffs, branching, and the ability to see exactly what changed between
two points. Adopting Git would be a straightforward improvement and is recommended for any
continuation of this work.

---

## 9. Technologies NOT used

Listed explicitly so this chapter cannot be misread, and because several are commonly assumed
to be present in systems of this kind.

| Technology | Status | Note |
|---|---|---|
| **MySQL** | **Not used** | The system uses SQLite. No MySQL driver is imported and no MySQL connection exists anywhere in the codebase. |
| PostgreSQL, SQL Server, MongoDB | Not used | — |
| SQLAlchemy or any ORM | Not used | SQL is written directly. |
| **Django** | Not used | The framework is Flask. |
| **Streamlit** | Not used | The interface is a Flask application with Jinja templates. |
| **Power BI, Tableau, Looker Studio** | Not used | All dashboards are built in-system with Chart.js. No external BI tool is involved at any point. |
| React, Vue, Angular, TypeScript | Not used | Plain JavaScript, no build step. |
| Node.js / npm as a project dependency | Not used | No `package.json`, no `node_modules`. Frontend libraries load from CDNs. |
| jQuery | Not used | — |
| `requests` | Not used | The weather API is called with the standard library's `urllib`. |
| TensorFlow, PyTorch, Keras, XGBoost | Not used | The models are scikit-learn Decision Trees and Random Forests. No deep learning is involved. |
| Docker | Not used | The application is run directly with Python. |
| Celery or any task queue | Not used | Training runs in a background thread within the application process. |
| Git | Not used | See §8. |

---

## 10. Dependency and versioning notes

Three properties of the project's dependency management, recorded honestly.

**10.1 `requirements.txt` specifies minimums, not pins.** Every entry uses `>=`. This means
`pip install -r requirements.txt` today would install the newest compatible releases, which
may differ from the versions the system was developed and tested against. The verified
versions are in §1. For a reproducible deployment, those should be pinned with `==`.

**10.2 Werkzeug is imported directly but not declared.** The project uses
`werkzeug.security` and `werkzeug.utils` explicitly, but relies on Flask to bring Werkzeug
in as a transitive dependency. Adding it to `requirements.txt` would make the dependency
honest.

**10.3 There is no lock file and no virtual-environment specification** committed with the
project — no `Pipfile.lock`, no `poetry.lock`, no `environment.yml`. Combined with 10.1, this
means the exact environment is not currently reproducible from the repository alone. This is
a documentation and packaging gap rather than a functional defect, and is worth closing
before the system is handed over.

**The complete `requirements.txt`, as it stands:**

```
flask>=3.0.0
pandas>=2.0.0
numpy>=1.24.0
scikit-learn>=1.3.0
joblib>=1.3.0
openpyxl>=3.1.0
statsmodels>=0.14.0
matplotlib>=3.7.0   # EDA plots (eda.py) — standalone, not used by the web app
seaborn>=0.12.0     # EDA heatmaps (eda.py) — optional, degrades gracefully
tabulate>=0.9.0     # Markdown tables in EDA_REPORT.md (eda.py)
```

---

## Part 14 Checklist

- [x] Listed only technologies verified to be present in the project
- [x] Explained each technology's role **inside PestDSS**, not generically — §2–§8
- [x] Verified versions from the running environment, not from memory — §1
- [x] Documented Python, Flask, HTML, CSS, JavaScript, Bootstrap, Chart.js — §2, §3, §6
- [x] Documented pandas, NumPy, scikit-learn, joblib — §5
- [x] Documented SQLite as the actual database, with no MySQL claim — §4, §9
- [x] Documented the Visual Crossing API without exposing any key — §7
- [x] Documented VS Code, Graphviz, Mermaid and Claude Code — §8
- [x] Explicitly ruled out Django, Streamlit, Power BI, Tableau, Looker Studio, MySQL — §9
- [x] Disclosed that the project is not under version control — §8
- [x] Disclosed the CDN dependency and its offline implication — §6
- [x] Disclosed the dependency-pinning and reproducibility gaps — §10
