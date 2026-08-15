# Appendix — Full Data Dictionary

**Current-state refresh:** 2026-08-15. Database fields were rederived with SQLite `mode=ro`; managed CSV fields come from `app.datasets.DATASETS` and the current files.

## A. SQLite application tables

### `predictions` — 26 columns

| Column | Type | Meaning |
|---|---|---|
| `id` | INTEGER PK | saved prediction identity |
| `created_at` | TIMESTAMP | insertion time, default current timestamp |
| `crop_type` | TEXT | Rice/Mango/Eggplant |
| `barangay` | TEXT | location metadata, not model input |
| `month` | INTEGER | 1–12 model input |
| `temp` | REAL | mean temperature input |
| `tempmax` | REAL | maximum temperature input |
| `tempmin` | REAL | minimum temperature input |
| `humidity` | REAL | relative humidity input |
| `growth_stage` | TEXT | raw stage input |
| `predicted_pest` | TEXT | predicted class |
| `severity` | TEXT | Low/Moderate/High output |
| `confidence` | REAL | pest probability; may be NULL on rule fallback |
| `rainfall` | REAL | rainfall model input |
| `predicted_by` | TEXT | logical username reference |
| `weather_source` | TEXT | Manual Input/Visual Crossing/Historical Dataset provenance |
| `weather_mode` | TEXT | manual/current/historical provenance |
| `weather_retrieved_at` | TEXT | provider retrieval timestamp |
| `weather_reference_date` | TEXT | current-mode selected date |
| `weather_reference_year` | INTEGER | historical reference year |
| `weather_reference_month` | INTEGER | historical reference month |
| `weather_modified_by_user` | INTEGER | 1 if pre-filled values were edited |
| `rainfall_aggregation_type` | TEXT | manual/month-to-date/monthly-total provenance |
| `rainfall_period_start` | TEXT | rainfall interval start |
| `rainfall_period_end` | TEXT | rainfall interval end |
| `rainfall_is_partial` | INTEGER | 1 for partial-month sum |

The weather fields are transparency/audit metadata only. `temp_range`, `humidity_risk`, `season`, and `growth_stage_enc` are constructed transiently for inference and are not stored here.

### `users` — 7 columns

| Column | Type / constraint | Meaning |
|---|---|---|
| `id` | INTEGER PK | account identity |
| `fullname` | TEXT NOT NULL | display name |
| `username` | TEXT NOT NULL UNIQUE COLLATE NOCASE | login/logical audit identity |
| `password_hash` | TEXT NOT NULL | Werkzeug one-way hash |
| `role` | TEXT NOT NULL CHECK admin/user | authorization role |
| `status` | TEXT NOT NULL CHECK active/inactive | live access state |
| `created_at` | TIMESTAMP | creation time |

### `audit_log` — 7 columns

| Column | Type | Meaning |
|---|---|---|
| `id` | INTEGER PK | event identity |
| `created_at` | TIMESTAMP | event time |
| `username` | TEXT | actor, or system/anonymous fallback |
| `action` | TEXT NOT NULL | Title Case human-readable action |
| `target` | TEXT | affected entity/version/path key |
| `status` | TEXT NOT NULL | Success/Failed, default Success |
| `details` | TEXT | bounded context/error evidence |

Classifier restore names are exactly `Classifier Restore Started`, `Classifier Restore Succeeded`, and `Classifier Restore Failed`.

### `model_versions` — 9 columns

| Column | Type / constraint | Meaning |
|---|---|---|
| `id` | INTEGER PK | classifier version identity |
| `created_at` | TIMESTAMP | registration time |
| `track` | TEXT NOT NULL CHECK rice/crops | classifier track |
| `version_label` | TEXT NOT NULL | package label |
| `archive_dir` | TEXT NOT NULL | relative contained archive path |
| `metrics_json` | TEXT | stored evaluation summary |
| `trained_by` | TEXT | logical username reference |
| `active` | INTEGER NOT NULL default 0 | deployed registry pointer |
| `dataset_fingerprint` | TEXT | JSON mapping dataset key → SHA-256 prefix; NULL is Unverified |

No partial unique index exists. `model_restore.restore` enforces the selected track’s exactly-one-active invariant in a `BEGIN IMMEDIATE` transaction.

### `forecast_versions` — 61 columns

| Column | Type | Meaning |
|---|---|---|
| `id` | INTEGER PK | version identity |
| `created_at` | TIMESTAMP | row creation time |
| `track` | TEXT NOT NULL | `forecast_rice/mango/eggplant` |
| `crop` | TEXT NOT NULL | human crop label |
| `version_label` | TEXT NOT NULL UNIQUE | package identity |
| `archive_dir` | TEXT NOT NULL | relative package path |
| `engine_version` | TEXT | statistical engine version |
| `created_by` | TEXT | logical username |
| `run_log_path` | TEXT | background log path |
| `dataset_key` | TEXT | managed dataset key |
| `dataset_file` | TEXT | dataset filename/path metadata |
| `dataset_fingerprint` | TEXT | dataset SHA-256 prefix |
| `series_fingerprint` | TEXT | monthly-series SHA-256 prefix |
| `dataset_rows` | INTEGER | source row count at run time |
| `n_real` | INTEGER | real-anchor observations |
| `n_generated` | INTEGER | generated observations |
| `composition` | TEXT | all/generated/real series choice |
| `series_start` | TEXT | first YYYY-MM |
| `series_end` | TEXT | last YYYY-MM |
| `n_months` | INTEGER | continuous series length |
| `n_active_months` | INTEGER | months with records |
| `n_zero_months` | INTEGER | zero-filled no-record months |
| `forecast_scope` | TEXT | crop-level scope disclosure |
| `readiness_status` | TEXT | readiness classification |
| `readiness_json` | TEXT | full readiness evidence |
| `backtest_design_json` | TEXT | rolling-origin configuration/folds |
| `candidates_json` | TEXT | candidate results |
| `metrics_json` | TEXT | aggregate metrics |
| `diagnostics_json` | TEXT | residual/numerical diagnostics |
| `n_valid_folds` | INTEGER | successful held-out folds |
| `champion_method` | TEXT | recommended method key |
| `champion_reason` | TEXT | deterministic selection reason |
| `runner_up_method` | TEXT | second-ranked method |
| `champion_delta` | REAL | MASE advantage over runner-up/baseline context |
| `primary_metric` | TEXT | MASE |
| `primary_metric_value` | REAL | champion MASE |
| `mae` | REAL | mean absolute error |
| `rmse` | REAL | root mean squared error |
| `smape` | REAL | symmetric MAPE percentage |
| `mase` | REAL | mean absolute scaled error |
| `coverage80` | REAL | empirical 80% interval coverage |
| `coverage95` | REAL | empirical 95% interval coverage |
| `confidence` | TEXT | evidence-strength label |
| `horizon_months` | INTEGER | final package horizon |
| `forecast_start` | TEXT | first forecast date |
| `forecast_end` | TEXT | last forecast date |
| `validation_status` | TEXT | package validation result |
| `validation_json` | TEXT | full structural/numerical validation |
| `limitations_json` | TEXT | packaged limitations |
| `warnings_json` | TEXT | packaged warnings |
| `run_status` | TEXT NOT NULL | normally backtested |
| `approval_status` | TEXT NOT NULL | draft/approved/rejected |
| `approved_by` | TEXT | approver username |
| `approved_at` | TIMESTAMP | approval time |
| `approval_note` | TEXT | bounded administrator note |
| `activation_status` | TEXT NOT NULL | never/active/superseded/failed state |
| `activated_by` | TEXT | activator/restorer username |
| `activated_at` | TIMESTAMP | activation time |
| `deactivated_at` | TIMESTAMP | supersession time |
| `failure_reason` | TEXT | activation/package failure evidence |
| `active` | INTEGER NOT NULL | served pointer; one per track via partial unique index |

## B. Index and relationship dictionary

- username unique autoindex;
- forecast version-label unique autoindex;
- `ux_forecast_active` partial unique `(track) WHERE active=1`;
- `ix_forecast_track_created(track, created_at DESC)`;
- no explicit classifier active index;
- no declared foreign keys, views, or triggers.

Every user/version/prediction relationship drawn in diagrams is logical and application-maintained.

## C. Managed CSV contracts

### Rice — `data/processed/features.csv` (21 columns)

```text
Year, Month, Pest, Growth_Stage, Area_Affected, severity,
is_real, source, label_source, synthetic_reason, generation_method,
temp, tempmax, tempmin, humidity, rainfall,
temp_range, humidity_risk, season, growth_stage_enc, pest_label
```

### Mango/Eggplant — each 21 columns

```text
Year, Month, temp, tempmax, tempmin, humidity, rainfall,
temp_range, humidity_risk, season, growth_stage_enc,
Growth_Stage, Crop, Pest, severity, Area_Affected,
is_real, source, label_source, synthetic_reason, generation_method
```

### Weather — `data/raw/Weather Data.csv` (33 columns)

```text
name, datetime, tempmax, tempmin, temp, feelslikemax, feelslikemin,
feelslike, dew, humidity, precip, precipprob, precipcover, preciptype,
snow, snowdepth, windgust, windspeed, winddir, sealevelpressure,
cloudcover, visibility, solarradiation, solarenergy, uvindex, severerisk,
sunrise, sunset, moonphase, conditions, description, icon, stations
```

### Managed-field semantics

- `Month`, the five environmental columns, and four derived columns form the 10-feature classifier contract.
- `Pest` and `severity` are targets.
- `pest_label` is Rice’s deterministic class index.
- `Year`, `Area_Affected`, crop label, and provenance fields support research/analytics but are excluded from classifier input.
- `is_real/source/label_source/synthetic_reason/generation_method` disclose composition; they are never ML inputs.

## D. Classifier artifacts

| Track | Required restore artifacts | Companion artifacts |
|---|---|---|
| Rice | `pest_model.pkl`, `severity_model.pkl`, `pest_categories.pkl`, `feature_cols.pkl`, `evaluation_results.json` | `pest_label_map.pkl`, `severity_thresholds.pkl` when archived |
| shared crops | Mango/Eggplant pest+severity PKLs, category PKLs, `crop_feature_cols.pkl`, `crop_models_report.json` | none currently |

Current deployed feature contract is identical across Rice/Mango/Eggplant. Classifier archives are historical package directories; `model_versions` determines registered active state. Legacy Rice archives are not rewritten when a missing map is reconstructed during deployment.

## E. Forecast package artifacts

Current packages contain evidence such as `readiness_report.json`, `forecast_config.json`, `backtest_results.json`, `candidate_comparison.csv`, `forecast_metrics.json`, `diagnostics.json`, `monthly_series.csv`, `forecast_output.json`, `validation.json`, `provenance.json`, and the fitted method object (for current linear champions, `linear_model.pkl`). The package is not served merely because files exist; it needs an active approved registry row.

## F. Other filesystem stores

- `data/processed/_dataset_state/<key>.json`: last managed operation/import-attempt evidence;
- `models/training_ranges.json`: OOD envelope;
- `logs/ml`, `logs/forecast`: subprocess logs;
- `backups/database`, `backups/datasets`, `backups/ml_runs`: recovery copies;
- `static/gis/*.geojson`: map geometry/hazard overlays;
- temporary exports: generated response files, not source tables.

## G. Current live counts and state

At reverification: 114 predictions, 2 users, 368 audit rows, 14 classifier-version rows, 5 forecast-version rows. Rice classifier fingerprint matches current data; shared crops fingerprint is NULL/unverified. Active approved forecasts exist for all crops; Rice needs revalidation, Mango/Eggplant match their datasets.
