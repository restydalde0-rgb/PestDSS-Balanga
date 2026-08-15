# PestDSS Bataan

PestDSS is a Flask and SQLite decision-support system for pest and crop-disease risk in Balanga City, Bataan. It supports Rice, Mango, and Eggplant prediction; saved-prediction dashboards; historical crop intelligence; exploratory analytics; approved statistical forecasts; and an administrator workflow for datasets, training, classifier restore, forecast governance, users, backups, and audit.

Current classifier design:

| Crop | Pest/disease | Severity |
|---|---|---|
| Rice | Decision Tree | Random Forest |
| Mango | calibrated Random Forest | calibrated Random Forest |
| Eggplant | calibrated Random Forest | calibrated Random Forest |

Mango/Eggplant fall back to the rule-based module only if their ML artifacts fail. Forecasting is a separate statistical subsystem whose candidates are seasonal naive, linear trend with monthly seasonality, and SARIMA. The champion metric is MASE, a scaled error measure—not accuracy—and the target is monthly project observation frequency, not guaranteed outbreaks or field case counts.

For the full current architecture, route map, database snapshot, file inventory, and safety guide, start with [CURRENT_PROJECT_MANIFEST.md](CURRENT_PROJECT_MANIFEST.md).

## Requirements

- Python 3.10 or newer
- `pip` and a virtual environment
- packages in `requirements.txt`
- no external database server; runtime state is SQLite

## Install

```powershell
git clone <your-repository-url>
cd PestDASHBOARD
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

macOS/Linux activation is `source .venv/bin/activate`.

## Environment

| Variable | When needed | Purpose |
|---|---|---|
| `PESTDSS_SECRET_KEY` | recommended for persistent deployments | stable Flask session signing key |
| `PESTDSS_ADMIN_PASSWORD` | only when the database has no active administrator | seeds the first `admin` account |
| `VISUAL_CROSSING_API_KEY` | optional | enables current-weather form pre-fill |
| `PESTDSS_DB_PATH` | tests/sandbox or deliberate alternate deployment | redirects all SQLite connections |
| `FLASK_DEBUG` | optional | controls the development server debugger/reloader |

`.env.example` documents names only. The application does not load `.env` automatically, and no credential is committed.

On a fresh database, startup refuses to invent a published default administrator password. Set `PESTDSS_ADMIN_PASSWORD` before the first start. When an active administrator already exists, that variable is not required. If `PESTDSS_SECRET_KEY` is absent, the app creates a secure process-local key; restart then signs out existing sessions.

## Run

```powershell
python wsgi.py
```

The development server listens on port 5000. Disable debug mode before exposing it beyond a trusted development machine.

## Clean-clone behavior

Git/GitHub is developer source versioning only. It is not an operational dependency and does not activate models, restore files, manage datasets, or hold runtime pointers.

The repository intentionally excludes:

- `predictions.db` — users, password hashes, saved predictions, audit, and version registries;
- `backups/` and `logs/`;
- machine-local dataset state;
- classifier archive duplicates under `models/versions/`.

The app factory creates the current five-table schema on first boot. A clean clone therefore has no prediction history, audit history, classifier version registry, or forecast approval/activation registry.

Classifier artifacts under `models/` are committed for reproducibility and can be loaded by the inference code, but without `model_versions` rows they are not a registered active version and their dataset lineage cannot be asserted from the registry. Successful in-app classifier training verifies, deploys, archives, and registers a new active version automatically.

Committed forecast packages under `models/versions/forecast_*` are research evidence only. `app/forecast_active.py` serves a package only when `forecast_versions` contains an active, approved row pointing to it. A package file by itself is never automatically active.

## Operational workflows

### Prediction

`POST /predict` validates inputs, runs inference, attaches explanation/advice/OOD and provenance metadata, and saves the result. `POST /api/predict` runs inference and returns JSON but deliberately does not save a prediction.

All classifiers use the same 10-feature contract:

```text
Month, temp, tempmax, tempmin, humidity, rainfall,
temp_range, humidity_risk, season, growth_stage_enc
```

Barangay and weather provenance are metadata, not classifier inputs. OOD warnings annotate reliability and never override model output.

### Dataset changes

Use Admin → Dataset Management. Import/add/edit/delete performs validation, canonicalization, re-derivation, backup, atomic write, post-write verification, immediate alias-aware cache invalidation, fingerprint/status refresh, and audit. A failed import attempt is shown separately from an invalid active dataset. No Flask restart, Git command, or terminal instruction is part of this workflow.

### Classifier training and restore

Use Admin → ML Management. Verified successful training auto-deploys and archives the result; classifiers do not have candidate approval or a separate activation button.

Model Version History offers **Restore Version** for a compatible non-active Rice or shared Mango/Eggplant archive. The restore verifies the package, snapshots deployed artifacts, performs safe replacements and estimator-load checks, updates exactly one active pointer in a `BEGIN IMMEDIATE` transaction, clears caches, and audits the result. Failure rolls files and the transaction back. Legacy Rice archives without `pest_label_map.pkl` are handled from their restored categories only; the current dataset is never used to reconstruct old label metadata.

### Forecasts

Use Admin → Forecast Model Management. The lifecycle is readiness → backtest → candidate → approval → activation → active approved package → restore. This explicit governance is forecast-specific and must not be confused with classifier auto-deployment.

## Security

- passwords use Werkzeug one-way hashes;
- sessions reload the live user every request, so inactive/deleted accounts lose access immediately;
- Flask-WTF CSRF protection covers every state-changing method;
- `HttpOnly`, `SameSite=Lax` session cookies;
- role checks are blueprint-wide for all administrator routes;
- significant actions are written to `audit_log`.

## Tests

```powershell
python -m pytest tests -q
python -m pytest --collect-only -q
```

Current collection: 301 tests across eight test modules, with `tests/conftest.py` providing the sandbox. The suite redirects database access away from live `predictions.db`. The last verified full-suite result at the Phase-2 checkpoint is 301 passed.

## Documentation

| Document | Purpose |
|---|---|
| [CURRENT_PROJECT_MANIFEST.md](CURRENT_PROJECT_MANIFEST.md) | authoritative current-state inventory |
| [DEFENSE_CODE_MAP.md](DEFENSE_CODE_MAP.md) | exact code locations for panel questions |
| [DEFENSE_CONNECTIVITY_MAP.md](DEFENSE_CONNECTIVITY_MAP.md) | frontend-to-engine/state connections |
| [PROJECT_ROADMAP.md](PROJECT_ROADMAP.md) | completed work and verified remaining gaps |
| [docs/thesis_training](docs/thesis_training) | 15-part current-system training guide |
| [AUTH_RBAC_DEVELOPER_AUDIT.md](AUTH_RBAC_DEVELOPER_AUDIT.md) | chronological implementation evidence |
| [AUTH_RBAC_IMPLEMENTATION_REPORT.md](AUTH_RBAC_IMPLEMENTATION_REPORT.md) | historical narrative report |

Historical experiment reports retain their original metrics and should not be read as live architecture manifests.
