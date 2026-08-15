# Part 9 of 15 — Thesis Defense Guide

> **PestDSS Developer Training Guide — Part 9 of 15**
> Current-state refresh: 2026-08-15. Do not run training, forecasts, or restore merely for a defense demonstration.

## One-minute explanation

“PestDSS Bataan is a localized, role-protected decision-support system. It uses a Decision Tree for Rice pest class, a Random Forest for Rice severity, and calibrated Random Forests for Mango/Eggplant pest and severity. All models consume the same 10 weather/time/stage features; barangay and weather source are metadata. Predictions include probabilities, explanation, advice, and OOD reliability, and normal form predictions are saved for monitoring. Forecasting is separate: it projects monthly project observation frequency, compares three statistical methods by rolling historical MASE, and requires administrator approval and activation.”

## Architecture questions

**Why Flask and SQLite?** The prototype needs server-side validation/security, operational persistence, and a lightweight localized deployment without a separate DB server. SQLite carries users, predictions, audit, and version pointers; large/tabular/model artifacts stay in filesystem formats suited to them.

**Why no foreign keys?** Usernames in predictions/audit/version history are logical historical attribution. Deleting a user must not erase or orphan evidence. Application logic maintains these relationships.

**Where is one-active enforcement?** Forecasts have `ux_forecast_active`. Classifier restore has no partial unique index; it uses `BEGIN IMMEDIATE`, deactivates one track, activates the target, verifies count=1, then commits.

## Modeling questions

**What are the exact inputs?** `Month`, mean/max/min temperature, humidity, rainfall, temperature range, humidity risk, season, growth-stage encoding.

**Is barangay used by ML?** No. It is location metadata stored with a saved result and used in dashboards/GIS.

**Does online weather choose the result?** No. It only pre-fills editable values. Provenance is built after inference.

**What does OOD do?** It warns when inputs exceed stored training ranges. It never replaces the output.

**Why rules for Mango/Eggplant?** They are failure fallback only. Normal deployed inference uses calibrated RF artifacts and tags whether ML or fallback answered.

## Lifecycle questions

**Does classifier training need approval?** No. Verified success auto-deploys and archives/registers the package. Do not claim an Approve/Activate classifier workflow.

**How does classifier Restore Version work?** An administrator selects an older compatible archive. The engine verifies track/job/path/artifacts, snapshots deployed files, performs safe replacement, checks hashes and serialized loads, handles legacy Rice labels from restored categories only, switches the active pointer in a `BEGIN IMMEDIATE` transaction, clears caches, and audits. Failure restores both files and DB state.

**What do dataset badges mean?** Current means fingerprint equality; Changed means an older dataset and retraining recommended; Unverified means NULL/untrustworthy metadata and is not a confirmed match.

**Why no restart after data/model change?** Phase 1 centralized cache invalidation across both possible module aliases plus forecast packages.

**How are failed imports reported?** The candidate upload failure is recorded separately; since it never replaces the active file, the active file can remain healthy.

## Forecast questions

**What is forecast?** Monthly project observation frequency.

**What is MASE?** Mean Absolute Scaled Error relative to a seasonal-naive scale. Lower is better; below 1 beats that scale on average. It is not accuracy.

**Are forecasts and analytics the same?** No. Approved crop-level packages are registry-governed and versioned. Exploratory filtered projections are computed on demand and keep their own scope/horizon/provenance.

**What is active now?** Rice, Mango, and Eggplant each have an approved active package. Rice needs revalidation because its current dataset fingerprint changed; Mango/Eggplant match.

## Security questions

- Password hashes: Werkzeug.
- CSRF: global Flask-WTF, hidden form token or JS header.
- RBAC: 11 main routes require login; 59 admin routes require admin.
- Inactive account: user row reloaded every request; session cleared.
- Restore access: admin-only POST with CSRF.
- Audit: `app/db.py:log_action`; classifier names are Title Case.

## Safe demonstration order

1. Sign in as Agriculture Staff; show role-limited nav.
2. Open Predict and explain inputs/review/OOD without submitting if preserving state.
3. Show Dashboard, History, Crop Intelligence, Trends & Forecast.
4. Sign in as administrator; show Dataset statuses and failed-import/active-file distinction.
5. Show ML version history and Restore Version button **without clicking it**.
6. Explain training auto-deploy versus forecast approval/activation.
7. Show Forecast Management current rows, Research Validation, System Excellence, Audit.
8. Use the diagrams and `DEFENSE_CODE_MAP.md` for implementation questions.

## Honesty statements to volunteer

- Predictions are decision support, not field diagnosis.
- Generated observations and sparse real anchors limit external validity.
- Forecasts target dataset records, not guaranteed outbreaks.
- OOD/confidence/MASE are reliability/error evidence, not certainty.
- The shared crops registry row has unverified legacy dataset lineage.
- Git is not an operational requirement.

*Part 9 of 15 — PestDSS Developer Training Guide*
