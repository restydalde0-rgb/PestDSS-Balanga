# Part 6 of 15 — Complete System Workflow

> **PestDSS Developer Training Guide — Part 6 of 15**
> Current-state refresh: 2026-08-15.

## 1. Authentication

```text
GET /login → login form
POST /login → CSRF → user lookup → hash check → active check
→ fresh session → audit → Dashboard
every request → reload user → inactive/missing clears session
```

Main pages require any active account. Admin pages require the administrator role. Logout clears the session and audits the action.

## 2. Saved prediction

```text
Predict form + optional editable weather pre-fill
→ POST /predict
→ validate crop/barangay/month/weather/growth stage
→ construct 10-feature row
→ crop predictor → deployed artifacts → probabilities + severity
→ explanation/advice + taxonomy + OOD
→ post-inference weather/model/version metadata
→ INSERT predictions
→ result page → Dashboard / History / analysis modules
```

`/api/predict` ends at JSON and does not insert. Barangay and weather provenance never enter the feature row. Mango/Eggplant use rules only after an ML failure. OOD never replaces model output.

## 3. Dataset lifecycle (Phase 1)

```text
Import/add/edit/delete
→ exact schema + type/category validation
→ canonicalization + rejected-row evidence
→ deterministic derived fields/labels
→ backup current file
→ atomic replacement
→ parse/columns/non-empty verification
→ alias-aware analytics/model/forecast cache clear
→ new fingerprint
→ classifier Needs Retraining / forecast Needs Revalidation
→ audit + immediate UI
```

There is no restart, terminal, or Git step. A rejected attempted import does not replace the verified active file. The UI can therefore show a failed attempt while the active dataset remains Current or Ready to Retrain.

Rice preparation is data-only. `derive_features` and dataset-local deterministic pest mapping produce the prepared table; persisted deployed label/model artifacts remain unchanged until training.

## 4. Classifier training and auto-deployment

```text
Needs Retraining
→ administrator starts Rice OR shared crops training
→ backup declared current outputs
→ background training/evaluation
→ verify every required output
→ trained output is deployed
→ archive full required/companion package
→ deactivate previous registry row, insert newest active row
→ cache clear → audit → result UI
```

On failure, prior outputs are restored and no successful version is registered. On success, deployment is automatic after verification. Classifiers do not wait for approval or separate activation.

## 5. Classifier Restore Version (Phase 2)

```text
Model Version History
→ compatible older row → Restore Version confirmation
→ POST /admin/ml/version/<id>/restore
→ preflight: exists, rice/crops, inactive, no ML job,
              contained path, required files, non-empty/parseable
→ snapshot currently deployed track files
→ safe temp copy + os.replace
→ archive/deployed SHA-256 equality
→ joblib-load verification
→ Rice map: restored companion OR exact rebuild from restored categories
→ BEGIN IMMEDIATE
→ selected-track active=0 → target active=1
→ require exactly one active → COMMIT
→ cache clear → audit → next prediction uses restored package
```

Failure during files or database pointer work restores snapshot files, deletes introduced files, rolls back the transaction, retains the previous pointer, clears caches, audits failure, and returns a visible error. There is no classifier partial unique index.

Dataset disclosure does not block a usable old version:

- Current Dataset: fingerprints match;
- Dataset Changed: mismatch, retraining recommended;
- Unverified: no trustworthy fingerprint.

## 6. Forecast lifecycle

```text
Validate Dataset (read-only)
→ Fit & Backtest seasonal naive / linear trend / SARIMA
→ MASE champion + evidence package
→ draft inactive forecast_versions row
→ administrator Approve (still inactive)
→ administrator Activate
→ active approved package served
→ older approved package can be Restored
```

Forecast restore reuses package verification and transactional activation. Unlike classifiers, candidate approval and activation are explicit. MASE is error, and the target is monthly observation frequency.

Current state: approved active packages exist for all crops. Mango/Eggplant match their current managed datasets. Rice is still served as its active approved version but carries Needs Revalidation because its fingerprint differs.

## 7. Research/quality workflow

```text
Managed datasets → Dataset Intelligence → EDA → Data Preparation explanation
Stored model reports/version/audit → Model Understanding
Saved predictions + stored evidence → Prediction Intelligence
All above → Research Validation
All above + file/DB/config checks → System Excellence
```

Viewing these modules does not train, predict, import, activate, or restore. Export GETs create temporary report files and an audit entry.

## 8. Backup and recovery

Dataset mutations back up only the affected dataset. ML runs back up declared outputs. Classifier restore creates a temporary deployed-file snapshot. Forecast versions retain immutable packages. Database Backup uses the SQLite backup API. Database Restore validates the upload and active-admin safety, snapshots current DB, replaces safely, and rolls back on error.

These recovery systems are operational. Git history is not used to recover runtime state.

*Part 6 of 15 — PestDSS Developer Training Guide*
