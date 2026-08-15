# Part 10 of 15 — Prototype System / Dashboard Development

> **PestDSS Developer Training Guide — Part 10 of 15**
> Current-state refresh: 2026-08-15.

This part summarizes the developed prototype for a thesis chapter and routes detailed evidence to Parts 11–15.

## 1. Database and purpose

PestDSS uses one SQLite file because the localized prototype needs transactional operational state without a separate server. Five application tables store saved predictions, users, audit events, classifier-version pointers, and forecast evidence/lifecycle. CSV datasets and model packages are deliberately separate filesystem stores. See Part 11.

## 2. Schema diagram

`diagrams/database_schema.mmd` is the main source. `database_schema_full.mmd` lists all columns. Graphviz companions generate PNG/SVG. Dashed edges are logical relationships because the database declares no foreign keys.

## 3. Major tables

- `predictions` (26 columns): input/result plus actor and weather provenance.
- `users` (7): identity, password hash, admin/user role, active status.
- `audit_log` (7): action, target, outcome, details.
- `model_versions` (9): Rice/shared-crops classifier archives, metrics, active pointer, dataset fingerprints.
- `forecast_versions` (61): complete forecast provenance, backtest/champion, approval and activation.

## 4. Relationships and workflow

`predictions.predicted_by`, `audit_log.username`, and version creator/trainer fields logically refer to usernames. Crop types map to classifier/forecast tracks in Python. Model rows point to relative archive directories. These are application-managed relationships, not foreign keys.

## 5. Data dictionary

Part 12 contains the main semantic fields. The appendix documents every DB column, managed CSV contract, and model/package artifact. It clearly labels files as files rather than tables.

## 6. System features

Part 13 documents authentication/RBAC, prediction, model transparency/OOD, dashboards/GIS, managed datasets, verified training/auto-deployment, classifier Restore Version, forecast governance, analysis/research modules, backups, audit, responsive UI, and bilingual support.

## 7. Development tools

Part 14 documents Python/Flask, SQLite, pandas/numpy, scikit-learn/joblib, statsmodels, Bootstrap, Chart.js, GeoJSON, Flask-WTF, pytest, and Graphviz. Git is development versioning only.

## 8. ML integration

Part 15 traces data → fixed feature contract → training/evaluation → deployed artifacts → archived versions → restore → inference → stored results. It also separates classifier and statistical forecast lifecycles.

## Current scale

- 73 registered routes across three blueprints plus static.
- 5 application tables.
- 4 managed datasets.
- 2 classifier tracks and 3 forecast tracks.
- 301 collected tests.
- active approved forecasts for Rice, Mango, and Eggplant; Rice needs revalidation after dataset change.

## Prototype limitations

The system is defense-ready as a localized research prototype, not a claim of autonomous field surveillance. Operational long-term weather management, independent Mango/Eggplant classifier tracks, shared-crops fingerprint baseline, Rice forecast revalidation, archive pruning, and multi-worker write coordination remain future work.

*Part 10 of 15 — PestDSS Developer Training Guide*
