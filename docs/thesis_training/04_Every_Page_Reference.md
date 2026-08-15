# Part 4 of 15 — Every Page Reference

> **PestDSS Developer Training Guide — Part 4 of 15**
> Current-state refresh: 2026-08-15. The app currently registers 73 URL rules.

## Public/authentication

| URL | Methods | Purpose |
|---|---|---|
| `/login` | GET, POST | sign in; POST audits success/failure |
| `/logout` | GET | clear session; audit when signed in |
| `/static/<path:filename>` | GET | CSS/JS/GIS delivery |

## Authenticated staff pages/APIs

| URL | Methods | Purpose / persistence |
|---|---|---|
| `/` | GET | Home |
| `/predict` | GET, POST | prediction form/result; POST saves |
| `/dashboard` | GET | saved-prediction and model summary |
| `/analytics` | GET | Trends & Forecast page |
| `/api/analytics/crop-modules` | GET | approved + exploratory scoped modules; no write |
| `/crop-intelligence` | GET | historical intelligence |
| `/history` | GET | saved-prediction history |
| `/about` | GET | study/system scope |
| `/api/predict` | POST | JSON inference; does not save |
| `/api/weather` | GET | weather pre-fill/provenance only |
| `/api/help` | GET | contextual-help registry |

## Administrator pages and endpoints

| Family | GET routes | POST routes |
|---|---|---|
| Users | `/admin/users` | add; `<uid>/edit`; reset-password; toggle-status; delete |
| Datasets | page, `<key>`, export, profile, rejected report, status | `<key>/import`; rows add/edit/delete |
| Dataset Intelligence | `/admin/dataset-intelligence` | none |
| EDA | `/admin/eda`, `/admin/eda/<key>/data` | none |
| Data Preparation | page, `/<key>/data` | none |
| ML | page, status, results, EDA artifact/report | `/admin/ml/run/<task>`; `/admin/ml/version/<vid>/restore` |
| Model Understanding | page, data, figure, export | none |
| Forecast | page, data, status, artifact, export | validate, run, approve, reject, activate, restore |
| Prediction Intelligence | page, list, data, export | none |
| Research Validation | page, data, export | none |
| System Excellence | page, data, doc, export | none |
| Backups | page, download | create, restore |
| Audit | `/admin/audit` | none |

Exact Phase-2 route: `POST /admin/ml/version/<int:vid>/restore`, endpoint `admin.ml_restore_version`, active administrator + CSRF required.

## Page-specific truth

### Predict

Reads deployed classifier artifacts and optional weather pre-fill sources. A normal form POST persists one row. The JSON API does not. Barangay/provenance remain metadata; OOD is advisory.

### Dashboard and History

These read the 26-column predictions table. Dashboard may fall back to prepared training summaries when there are no saved predictions, and discloses that fallback.

### Trends & Forecast

The page combines descriptive history, on-demand exploratory projections, classifier-based risk outlook, and separately governed active approved forecast packages. These families retain distinct scope, horizon, and provenance.

### ML Management

Training tasks are background subprocesses with status/result polling. Verified successful classifier training deploys automatically and archives/registers the version. Restore Version is an explicit administrator action; no training occurs during restore.

### Forecast Management

Validate creates no version. Backtest creates a draft inactive candidate package. Approve does not activate. Activate requires approved evidence. Restore is only for previously approved packages.

### Read-only research pages

Dataset Intelligence, EDA, Data Preparation, Model Understanding, Prediction Intelligence, Research Validation, and System Excellence do not mutate datasets/models/predictions/version pointers merely by viewing. Some GET export/download routes create a temporary response file and append an audit row.

## Common status/error meanings

| Message/status | Meaning |
|---|---|
| Current | managed file matches the active recorded classifier fingerprint, or legacy status cannot prove a mismatch |
| Ready to Retrain | dataset changed or was explicitly edited since classifier baseline |
| Needs Retraining | classifier track has at least one changed managed dataset |
| Needs Revalidation | active forecast package fingerprint differs from current dataset |
| Last import attempt failed | uploaded candidate was rejected; active file can remain healthy |
| Validation Failed | active managed file is missing/unreadable/empty/off-contract |
| Dataset Match Unverified | version row has no trustworthy fingerprint; not a confirmed match |
| Restore unavailable | archive missing, unsafe, incomplete, empty, or unparsable |

When Rice artifacts are missing, operational messaging directs an administrator to ML Management—never to run a terminal pipeline.

*Part 4 of 15 — PestDSS Developer Training Guide*
