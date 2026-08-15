# Part 12 of 15 — Data Dictionary (Main Chapter)

> **PestDSS Developer Training Guide — Part 12 of 15**
> Current-state refresh: 2026-08-15.

This selective dictionary explains fields central to system behavior. The appendix lists every column.

## Predictions

| Field/group | Meaning |
|---|---|
| `crop_type` | Rice, Mango, or Eggplant |
| `barangay` | location metadata; never classifier input |
| `month`, `temp`, `tempmax`, `tempmin`, `humidity`, `rainfall`, `growth_stage` | raw request inputs |
| `predicted_pest` | model-selected pest/disease class |
| `severity` | separately predicted Low/Moderate/High |
| `confidence` | pest class probability; NULL/withheld on rule fallback |
| `predicted_by` | username that saved the prediction |
| `weather_*`, `rainfall_*` | provenance only, attached after inference |

Derived classifier inputs (`temp_range`, `humidity_risk`, `season`, `growth_stage_enc`) are constructed at inference and are not persisted in `predictions`.

## Users and audit

| Field | Meaning |
|---|---|
| `password_hash` | one-way Werkzeug hash |
| `role` | `admin` or Agriculture Staff `user` |
| `status` | `active` or `inactive`; rechecked each request |
| `audit_log.action` | human-readable action name |
| `audit_log.status` | Success or Failed |
| `audit_log.details` | bounded operational context; not a secret store |

## Classifier versions

| Field | Meaning |
|---|---|
| `track` | `rice` or shared `crops` |
| `version_label` | archive/version identity |
| `archive_dir` | contained relative path under classifier versions |
| `metrics_json` | evaluation summary captured at training |
| `active` | deployed registry pointer for that classifier track |
| `dataset_fingerprint` | JSON mapping dataset keys to 16-hex SHA-256 prefixes; NULL means Unverified |

No unique index enforces the classifier pointer. Restore enforces and verifies it transactionally.

## Forecast versions

| Group | Important fields | Meaning |
|---|---|---|
| Identity | `track`, `crop`, `version_label`, `archive_dir` | package identity/location |
| Dataset | `dataset_key/file/fingerprint`, `series_fingerprint`, row/provenance counts | exact evidence lineage |
| Series | `series_start/end`, `n_months`, active/zero months, `forecast_scope` | monthly observation series shape |
| Readiness | `readiness_status/json` | whether/why backtest is defensible |
| Backtest | design, candidates, metrics, diagnostics, valid folds | held-out historical evidence |
| Champion | method/reason/runner-up/delta, MAE/RMSE/sMAPE/MASE/coverage | comparison result; MASE is error |
| Final | horizon/start/end, validation, limitations/warnings | final package contract |
| Lifecycle | run/approval/activation status, actors/timestamps, `active` | explicit governance |

## Managed dataset common fields

| Field | Meaning / model use |
|---|---|
| `Year` | provenance/time analysis; not classifier feature |
| `Month` | classifier feature |
| `Pest` | pest/disease target label |
| `Growth_Stage` | raw categorical stage |
| `Area_Affected` | evidence/analysis field; excluded from prediction to avoid leakage |
| `severity` | severity target |
| `is_real`, `source`, `label_source`, `synthetic_reason`, `generation_method` | provenance, not classifier inputs |
| `temp`, `tempmax`, `tempmin`, `humidity`, `rainfall` | raw environmental features |
| `temp_range` | `tempmax - tempmin` |
| `humidity_risk` | derived categorical risk encoding |
| `season` | wet/dry encoding derived from month |
| `growth_stage_enc` | ordinal stage encoding |
| `pest_label` | deterministic Rice class index; training target representation |

## Artifact terms

- deployed artifact: file under `models/` read by prediction;
- classifier archive: package under `models/versions/<track>_v...` used by Restore Version;
- forecast package: evidence/fitted object under `models/versions/forecast_*`;
- active row: database pointer; files alone do not create registry state;
- fingerprint: 16-hex prefix of SHA-256 over file bytes, not a quality score.

*Part 12 of 15 — PestDSS Developer Training Guide*
