# Part 15 of 15 — Machine-Learning Integration

> **PestDSS Developer Training Guide — Part 15 of 15**
> Current-state refresh: 2026-08-15.

## Deployed classifier architecture

| Component | Artifact/code |
|---|---|
| Rice pest | Decision Tree, `models/pest_model.pkl`, `src/predict.py` |
| Rice severity | Random Forest, `models/severity_model.pkl` |
| Mango pest/severity | calibrated RFs, `models/mango_*_rf.pkl`, `src/predict_crops.py` |
| Eggplant pest/severity | calibrated RFs, `models/eggplant_*_rf.pkl` |
| Mango/Eggplant failure fallback | `src/rule_based.py` only after ML failure |

The actual serialized estimator types were inspected. Algorithm labels in the UI are resolved from deployed estimators by `app/model_metadata.py`, avoiding stale hard-coded claims.

## Feature contract

```text
Month
temp
tempmax
tempmin
humidity
rainfall
temp_range
humidity_risk
season
growth_stage_enc
```

Rice and crops feature-order PKLs contain this same sequence; each deployed estimator reports 10 features. `feature_engineering.build_inference_row` and `predict_crops._build_crop_row` reproduce training transforms.

Excluded from classifier input:

- Barangay—location metadata;
- Year—historical/provenance context;
- Area_Affected—target leakage risk and unavailable at inference;
- source/real/generated metadata;
- weather source/mode/retrieval metadata;
- prediction history and forecast outputs.

OOD compares submitted raw conditions against `training_ranges.json` and appends a warning. It never changes class probabilities/output.

## Dataset-to-training integration (Phase 1)

Managed crop CSVs have fixed contracts. Dataset Management validates, canonicalizes, rederives, backs up, atomically replaces, verifies, invalidates caches, and fingerprints. Rice uses a deterministic alphabetical pest map inside the prepared data.

Preparation and deployment are separated. `dataset_validation.SELF_PERSISTS` is empty and Rice calls pure `derive_features`; Dataset Management does not overwrite `models/pest_categories.pkl`, `pest_label_map.pkl`, or trained estimators. `train_model.run_training` owns persisted Rice label artifacts and models.

## Training and versioning

```text
managed dataset fingerprint/status
→ administrator starts `train_rice` or shared `train_crops`
→ pre-run artifact backup
→ scripts/run_admin_task.py
→ train + evaluate
→ mlops._verify_outputs
→ deployed files in models/
→ mlops._archive_version
→ model_versions newest active; previous retained
→ cache invalidation + audit
```

This is verified auto-deployment. There is no classifier candidate approval or separate activation route.

## Classifier Restore Version (Phase 2)

The UI action calls `POST /admin/ml/version/<int:vid>/restore` and `model_restore.restore`.

Preflight proves the row exists, track is Rice/shared-crops, target is not active, no training job conflicts, archive resolves beneath `models/versions`, and every required artifact is present, non-empty, and parseable. Deployment snapshots current track files, copies through a temporary name and `os.replace`, compares SHA-256, and loads all serialized estimators. The database phase uses `BEGIN IMMEDIATE`, deactivates only the selected track, activates the target, verifies exactly one active row, then commits.

No partial unique index was added to `model_versions`. Any copy/load/DB failure restores snapshot files, deletes newly introduced files, rolls back the DB transaction, retains the old pointer, clears caches, and audits failure.

### Legacy Rice packages

Missing `pest_label_map.pkl` does not alone reject an old package. The system restores `pest_categories.pkl` and, if it satisfies the original sorted/unique/string contract, reconstructs `{category: index}` from those restored categories. It never uses the current dataset. If exact metadata is not verifiable, the message is `Legacy version — label-map metadata unavailable/unverified`. New Rice archives include the map companion; archives are not retroactively rewritten.

### Dataset disclosure

`version_dataset_state` returns current/changed/unverified. NULL is Unverified. A changed version may still be restored, but the UI recommends retraining and never rewrites its historical fingerprint.

## Inference integration

```text
predict.html → routes.predict_view
→ server validation
→ feature row
→ deployed estimator predict/predict_proba
→ severity + explanation/advice
→ ood_check
→ taxonomy + model_metadata
→ saved predictions row
```

The JSON API ends before persistence. The next prediction after a successful Restore Version reads the restored artifacts because caches are invalidated; Rice loads afresh per call, and both crop module aliases are cleared.

## Statistical forecast integration

Forecasting is not classifier ML integration. `src.forecasting` creates continuous monthly observation-frequency series and compares seasonal naive, linear trend, and SARIMA through rolling historical folds. MASE is the champion error metric. `forecast_ops` creates a draft package/row, then separates administrator approval from activation. `forecast_active` serves only an active approved verified package. Forecast restore uses the same activation path.

The database contains active approved packages for all crops. The current Rice dataset differs from the active Rice forecast package, so status is Needs Revalidation; Mango/Eggplant match.

## Diagram

See `diagrams/ml_integration_workflow.mmd` (authoritative) and its regenerated PNG/SVG. It includes data mutation/caches, verified classifier auto-deployment, classifier Restore Version and rollback, inference, downstream monitoring, and the separate forecast lifecycle.

## Verification

Phase 1: `tests/test_autonomy_phase1.py` (24). Phase 2: `tests/test_autonomy_phase2.py` (40). Current total: 301 collected and last verified passed. Restore tests use sandbox model trees and a throw-away SQLite database; documentation inspection did not execute a live restore.

*Part 15 of 15 — PestDSS Developer Training Guide*
