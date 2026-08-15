# Part 7 of 15 — Button by Button

> **PestDSS Developer Training Guide — Part 7 of 15**
> Current-state refresh: 2026-08-15.

## Staff controls

| Control | Calls | What changes |
|---|---|---|
| Sign In | POST `/login` | session + audit |
| Logout | GET `/logout` | clears session + audit |
| Current Weather | GET `/api/weather?mode=current` | form pre-fill only |
| Historical Weather | GET `/api/weather?mode=historical` | form pre-fill only |
| Review / Generate Prediction | POST `/predict` | runs models and inserts one prediction |
| Dashboard filters | GET `/dashboard?...` | URL/view only |
| History filters/paging | GET `/history?...` | URL/view only |
| Trends filters/horizon | GET `/api/analytics/crop-modules?...` | read-only computation |
| Help | GET `/api/help` | cached help JSON |

Weather buttons do not predict. The review modal does not persist. Only completed `POST /predict` saves. `/api/predict` is an inference endpoint but deliberately does not save.

## Dataset Management

| Control | Route/engine | Effect |
|---|---|---|
| Import Dataset | POST `/admin/datasets/<key>/import` → `prepare_import` | validates, rejects/corrects, backs up, atomically replaces, verifies, invalidates, fingerprints, audits |
| Add Record | POST `.../rows/add` → `add_row` | validates/rederives, backup + atomic write + status/audit |
| Edit Record | POST `.../rows/<rid>/edit` → `edit_row` | same safety path |
| Delete Record | POST `.../rows/<rid>/delete` → `delete_row` | same safety path |
| Export CSV | GET `.../export` | downloads active file + audit; no data change |
| Download Rejected Rows | GET `.../rejected/<filename>` | contained report download + audit |
| Open Dataset Intelligence/EDA/Preparation | GET | analysis only |

A failed import is not proof the active file is corrupt. It is recorded separately and leaves the active file untouched.

## ML Management

| Control | Route | Effect |
|---|---|---|
| Train Rice | POST `/admin/ml/run/train_rice` | verified Rice training/evaluation, auto-deploy, archive/register |
| Train Mango & Eggplant | POST `/admin/ml/run/train_crops` | shared-track verified training, auto-deploy, archive/register |
| Advanced EDA/preprocess/features/evaluate | POST `/admin/ml/run/<task>` | developer/advanced pipeline task with declared outputs |
| Restore Version | POST `/admin/ml/version/<vid>/restore` | explicit safe classifier restore; no training |
| View results/status | GET `/admin/ml/results/...`, `/status` | read-only polling |

Restore Version is disabled for the active row, while training runs, or when an archive is incomplete/unsafe. The action snapshot/verifies/transactionally switches the package. It never exposes classifier Approve or Activate controls because classifier training already deploys after verification.

## Forecast Model Management

| Control | Route | Effect |
|---|---|---|
| Validate Dataset | POST `/admin/forecast/<track>/validate` | readiness + audit; no package/version |
| Fit & Backtest | POST `/admin/forecast/<track>/run` | background package/candidate creation; not active |
| Approve Recommended Model | POST `/admin/forecast/version/<vid>/approve` | approved but still inactive |
| Reject | POST `.../reject` | rejected state; cannot reject active |
| Activate Selected Model | POST `.../activate` | verified transactional active pointer |
| Restore Previous Version | POST `.../restore` | verified activation of previously approved package |
| Download Artifact/Export | GET | response + audit; no model execution |

Forecast approval/activation does not apply to classifiers. Validate/backtest/approve/activate/restore must never be demonstrated as though they forecast confirmed field cases.

## Users

Add/Edit/Reset Password/Activate-Deactivate/Delete all use POST, CSRF, role validation, lockout safeguards, hashing for passwords, and audit. The last active administrator cannot be removed or deactivated.

## Backup & Restore

| Control | Effect |
|---|---|
| Create Backup | SQLite backup API to `backups/database` + audit |
| Download | contained filename + audit |
| Restore Database | upload validation, schema/admin-safety check, safety snapshot, replace/rollback, audit |

Database restore is unrelated to classifier Restore Version. One replaces the SQLite operational store; the other replaces selected deployed classifier artifacts and the `model_versions` pointer.

## Analysis/report controls

Dataset Intelligence, EDA, Data Preparation, Model Understanding, Prediction Intelligence, Research Validation, and System Excellence section toggles and selectors only change the view. Report Export buttons generate a temporary Markdown/CSV file and append an audit row; they do not retrain or modify source evidence.

## Safety shorthand

- Button says **Train** → may write deployed classifier artifacts.
- Button says classifier **Restore Version** → restores archived classifier, no fitting.
- Forecast **Backtest** → creates inactive candidate evidence.
- Forecast **Approve** → does not activate.
- Forecast **Activate/Restore** → changes served forecast pointer.
- Dataset **Import/Add/Edit/Delete** → changes a managed CSV and readiness.
- View/filter/expand → read-only unless it is an audited export/download.

*Part 7 of 15 — PestDSS Developer Training Guide*
