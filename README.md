# PestDSS Bataan

A Flask-based **Decision Support System for pest and crop-disease outbreak prediction**,
developed for **Balanga City, Bataan, Philippines**.

The system predicts the likely pest or disease and its severity for **Rice, Mango and
Eggplant** from weather and crop-stage inputs, and presents the result alongside
historical trends, a barangay-level GIS view, and a statistical activity forecast. It
follows the CRISP-DM cycle, and each phase is exposed as an administrator module (Data
Understanding, Data Preparation, Model Understanding, Prediction Intelligence, Research
Validation, System Excellence).

Two model families are in production:

| Crop | Pest / disease classifier | Severity classifier |
|---|---|---|
| Rice | Decision Tree | Random Forest |
| Mango | Random Forest (calibrated) | Random Forest (calibrated) |
| Eggplant | Random Forest (calibrated) | Random Forest (calibrated) |

Forecasting is separate and purely statistical (seasonal-naive, linear trend, SARIMA),
selected by rolling-origin backtest against a MASE baseline.

---

## Requirements

- **Python 3.10 or newer** (developed and tested on 3.14)
- `pip` and a virtual environment
- All Python dependencies are listed in `requirements.txt`

No database server is needed — the application uses SQLite.

## Installation

```bash
git clone <your-repository-url>
cd PestDASHBOARD

python -m venv .venv
# Windows PowerShell
.\.venv\Scripts\Activate.ps1
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```

## Environment Variables

| Variable | Required? | Purpose |
|---|---|---|
| `PESTDSS_SECRET_KEY` | Recommended | Flask session signing key. |
| `PESTDSS_ADMIN_PASSWORD` | Only to seed the first admin | Password for the initial `admin` account. |
| `VISUAL_CROSSING_API_KEY` | Optional | Enables the "Current" weather mode on the Predict page. |
| `PESTDSS_DB_PATH` | Optional | Alternative database path (defaults to `predictions.db`). |
| `FLASK_DEBUG` | Optional | `0` disables the Werkzeug debugger/reloader. Defaults to `1`. |

> **This project does not use `python-dotenv`, and a `.env` file is NOT loaded
> automatically.** A [`.env.example`](.env.example) is provided **for reference only** —
> it documents the variable names and nothing reads it. Set the variables through your
> operating system or shell, or add dotenv support deliberately if you want it.

**PowerShell** (placeholders — substitute your own values, and never commit them):

```powershell
$env:PESTDSS_SECRET_KEY="replace-with-long-random-secret"
$env:PESTDSS_ADMIN_PASSWORD="replace-with-strong-password"
$env:VISUAL_CROSSING_API_KEY="optional-key"
```

**bash / zsh**:

```bash
export PESTDSS_SECRET_KEY="replace-with-long-random-secret"
export PESTDSS_ADMIN_PASSWORD="replace-with-strong-password"
export VISUAL_CROSSING_API_KEY="optional-key"
```

These are set per shell session. To make them persistent, use
`[Environment]::SetEnvironmentVariable(...)` on Windows or your shell profile elsewhere.

## First Run

`app/__init__.py :: _init_db()` runs on every startup and is idempotent: it creates any
missing tables and guarantees at least one active administrator exists.

- **Fresh clone / empty database (no active administrator).**
  `PESTDSS_ADMIN_PASSWORD` **is required.** The application creates the account
  `admin` with that password. If the variable is not set, startup stops with an
  explanatory error rather than seeding a password that is published in the source.
  Change the password from **Admin → User Management** after your first login.

- **Existing database that already has an active administrator.**
  `PESTDSS_ADMIN_PASSWORD` is **not needed to boot** — it is read only at the moment a
  first administrator has to be created.

- **`PESTDSS_SECRET_KEY`.**
  If unset, the app generates a cryptographically random key for that process only. This
  is secure, but sessions do not survive a restart — every restart signs users out.
  Set it explicitly for any persistent deployment.

## Run

```bash
python wsgi.py
```

Then open **http://127.0.0.1:5000**.

`wsgi.py` binds `0.0.0.0:5000`, so the app is also reachable from other machines on the
same network at `http://<your-lan-ip>:5000`. **If you expose it that way, set
`FLASK_DEBUG=0` first** — debug mode allows remote code execution through the interactive
Werkzeug debugger.

Run the test suite with:

```bash
python -m pytest tests/ -q
```

The suite is fully sandboxed: it redirects `PESTDSS_DB_PATH` to a temporary file and
aborts the entire run if it ever resolves to the live `predictions.db`.

## Repository Notes

**Excluded from this repository, on purpose:**

- **`predictions.db`** — operational and private state: real user accounts (password
  hashes), saved prediction records, and the audit log. `_init_db()` recreates every
  table on first run, so a clone works without it.
- **`backups/`** and **`logs/`** — machine-local, and the database backups contain the
  same private records.
- Model *version archives* under `models/versions/<track>_v*` — byte-identical copies of
  artifacts that are already committed in `models/`.

**Committed, on purpose:**

- **The deployed classifier artifacts** in `models/` — so prediction works immediately
  after a clone, with no training run.
- **The datasets** in `data/raw/` and `data/processed/`, for thesis reproducibility.
- **The derived GIS layers** in `static/gis/`. (The multi-gigabyte raw shapefiles they
  were built from are not included; `scripts/prepare_gis.py` documents the derivation.)
- **The stored forecast packages** in `models/versions/forecast_<track>_v*`, for every
  track (Rice, Mango, and any future one) — backtest folds, candidate comparison, metrics
  and the final forecast — as research and reproducibility artifacts.

**About the forecast packages specifically:** forecast packages are committed as
**reproducibility / thesis artifacts, but a clean clone does not consider any of them
active**, because `predictions.db` — and with it the `forecast_versions` table that records
approval and activation — is intentionally not committed. `app/forecast_active.py` serves a
package only when an active, approved row exists in that table, so on a fresh clone the
Trends & Forecast page correctly shows the "no approved forecast" status card for every
crop until an administrator runs, approves and activates a forecast through **Admin →
Forecast Model Management**. The committed files are evidence, not an activation; there is
no automatic reactivation mechanism and none is implied.
`scripts/sandbox_analytics_demo.py` demonstrates an active approved forecast in a fully
isolated sandbox without touching `predictions.db`.

## Documentation

| Document | What it covers |
|---|---|
| [`CURRENT_PROJECT_MANIFEST.md`](CURRENT_PROJECT_MANIFEST.md) | File-by-file manifest, live route/table inventory, and system diagrams. **Start here.** |
| [`docs/thesis_training/`](docs/thesis_training/) | 15-part walkthrough: system overview, roles, every page, backend architecture, workflow, CRISP-DM alignment, defence guide. |
| [`AUTH_RBAC_DEVELOPER_AUDIT.md`](AUTH_RBAC_DEVELOPER_AUDIT.md) | Primary developer record — every change, section by section. |
| [`AUTH_RBAC_IMPLEMENTATION_REPORT.md`](AUTH_RBAC_IMPLEMENTATION_REPORT.md) | Narrative implementation report. |
| [`PROJECT_ROADMAP.md`](PROJECT_ROADMAP.md) | CRISP-DM phase tracker. |
| [`MODEL_COMPARISON_REPORT.md`](MODEL_COMPARISON_REPORT.md) · [`RICE_RF_PROMOTION_REPORT.md`](RICE_RF_PROMOTION_REPORT.md) · [`EDA_REPORT.md`](EDA_REPORT.md) | Model-selection evidence and exploratory analysis. |

---

*Thesis project — Balanga City, Bataan, Philippines.*
