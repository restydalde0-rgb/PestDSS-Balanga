# Part 11 of 15 — Database Schema

> **PestDSS Developer Training Guide — Part 11 of 15**
> Reverified from `predictions.db` with SQLite `mode=ro` on 2026-08-15.

## Engine and ownership

PestDSS uses SQLite 3 in root `predictions.db`. `app/__init__.py:_init_db` creates/migrates the schema; `app/db.py` resolves the path and provides connection/audit helpers. `PESTDSS_DB_PATH` redirects the whole process for tests/sandboxes.

## Current tables

| Application table | Rows | Columns | Writer |
|---|---:|---:|---|
| `predictions` | 114 | 26 | `routes._save_prediction` |
| `users` | 2 | 7 | user admin routes; first-admin seed |
| `audit_log` | 368 | 7 | `db.log_action` |
| `model_versions` | 14 | 9 | `mlops._archive_version`; restore pointer transaction |
| `forecast_versions` | 5 | 61 | `forecast_ops` lifecycle |

`sqlite_sequence` is internal AUTOINCREMENT bookkeeping, not an application table.

## Key constraints

- all five tables use `INTEGER PRIMARY KEY AUTOINCREMENT`;
- `users.username` is unique and case-insensitive;
- `users.role` is checked against `admin|user`;
- `users.status` is checked against `active|inactive`;
- `model_versions.track` is checked against `rice|crops`;
- `forecast_versions.version_label` is unique;
- forecast lifecycle enum values are validated in Python, not CHECK constraints.

## Indexes

| Index | Table | Purpose |
|---|---|---|
| `sqlite_autoindex_users_1` | users | username uniqueness |
| forecast version-label autoindex | forecast_versions | unique version label |
| `ux_forecast_active` | forecast_versions | unique track only where `active=1` |
| `ix_forecast_track_created` | forecast_versions | track/version-history ordering |

There is no partial unique index on `model_versions`. Classifier Restore Version uses one `BEGIN IMMEDIATE` transaction and verifies exactly one active row for the selected track before commit.

## Relationships

The database declares no foreign keys, views, or triggers. Diagram edges are logical:

- `predictions.predicted_by` → `users.username`;
- `audit_log.username` → `users.username`;
- `model_versions.trained_by` → `users.username`;
- forecast creator/approver/activator → username;
- crop type → classifier/forecast track in Python;
- archive directory fields → contained relative filesystem package paths.

The historical record survives user deletion because those username references are plain text.

## `predictions`

Inputs/result: `created_at`, crop, barangay, month, mean/max/min temperature, humidity, rainfall, growth stage, predicted class, severity, confidence. `predicted_by` records actor. Eleven weather fields record source/mode/retrieval/reference/edit/rainfall-period provenance. Provenance and barangay never become classifier inputs.

## `users`

Stores fullname, unique username, password hash, two-valued role/status, creation time. Plaintext passwords are never stored. Active user rows are reloaded every request.

## `audit_log`

Stores username, Title Case action, target, Success/Failed status, and details. Classifier restore actions are `Classifier Restore Started`, `Classifier Restore Succeeded`, `Classifier Restore Failed`.

## `model_versions`

Stores two classifier tracks, version label, relative archive, metrics JSON, trainer, active integer, and per-dataset fingerprint JSON. Active means registry/deployment pointer, not forecast approval. NULL fingerprints are Unverified, not current.

## `forecast_versions`

Stores identity; dataset/series provenance; monthly-series facts; readiness; backtest design/candidates/metrics/diagnostics; champion and error/coverage metrics; final horizon/validation/limitations; and lifecycle approval/activation fields. It is separate because forecast evidence and governance differ fundamentally from classifier training.

## Live active state

- classifiers: one active Rice row and one active shared-crops row;
- forecasts: one active approved row for each Rice, Mango, Eggplant track;
- Rice forecast fingerprint differs from current Rice and needs revalidation;
- Mango/Eggplant forecast fingerprints match;
- shared crops classifier fingerprint is legacy NULL/unverified.

## Files that are not tables

Managed CSVs, deployed PKLs/JSON, classifier archives, forecast packages, logs, backups, dataset state, generated reports, and GIS are filesystem stores. Do not call them database tables in the defense.

See `diagrams/database_schema.mmd`, `database_schema_full.mmd`, and the appendix for exact fields.

*Part 11 of 15 — PestDSS Developer Training Guide*
