# Part 8 of 15 — CRISP-DM Alignment

> **PestDSS Developer Training Guide — Part 8 of 15**
> Current-state refresh: 2026-08-15.

CRISP-DM is an iterative research method, not the same numbering as Autonomy Hardening Phase 1/2.

| CRISP-DM phase | PestDSS implementation | Evidence |
|---|---|---|
| Business Understanding | localized Balanga crop-risk questions, user roles, decision-support scope | Home/About, research documentation |
| Data Understanding | quality, completeness, coverage, distributions, seasonality, provenance | Dataset Intelligence, `eda_analysis`, Crop Intelligence |
| Data Preparation | validation, canonicalization, derived features, target/label construction, leakage exclusion | `datasets`, `dataset_validation`, `feature_engineering`, Data Preparation page |
| Modeling | Rice DT/RF; Mango/Eggplant calibrated RF; forecast candidates | `train_model`, `train_crop_rf`, `forecasting` |
| Evaluation | held-out/CV reports; OOD; rolling forecast backtest/MASE; stored evidence | evaluation JSON, Model Understanding, forecast packages |
| Deployment | verified classifier auto-deploy/archive, classifier Restore Version, approved forecast activation, prediction UI/API | `mlops`, `model_restore`, `forecast_ops`, routes/templates |

## Business and scientific scope

The system predicts a likely pest/disease class and separate severity under submitted environmental/crop-stage conditions. It supports decisions; it does not confirm a biological diagnosis. Forecasting projects record frequency in project data; it does not claim field outbreak counts.

## Data Understanding versus Data Preparation

Understanding pages are read-only and explain what exists. Dataset Management is the only operational managed-data mutation surface. Preparation applies fixed contracts, type/category rules, rejected-row evidence, and deterministic derivation. Rice preparation is side-effect free with respect to deployed artifacts, ensuring the Data Preparation phase cannot silently become Deployment.

## Modeling and evaluation

Classifier algorithms are evaluated through stored reports. OOD compares a request with training envelopes but does not override classification. Forecast candidate evaluation uses rolling-origin held-out history and MASE. MASE is a comparative error scale; backtest validation is not future field validation.

## Deployment governance

Classifier deployment and forecast deployment are intentionally different:

- classifier training verifies then auto-deploys and archives;
- classifier rollback is an explicit administrator Restore Version;
- forecast backtest produces an inactive candidate;
- forecast approval and activation are separate actions;
- forecast restore activates a previously approved package.

This separation is a strong defense answer: governance follows the risk and artifact type rather than forcing unrelated models into one state machine.

## Monitoring and iteration

Dataset fingerprints identify when evidence changed. Phase 1 immediately marks classifier Needs Retraining and forecast Needs Revalidation, and clears stale caches. Version history retains older packages and their original fingerprints. Phase 2 lets administrators restore classifiers safely without editing files. Dashboard, History, Prediction Intelligence, Research Validation, System Excellence, and Audit close the monitoring loop.

## Limitations to disclose

- generated observations supplement sparse field anchors; high model fidelity is not equivalent to independent field validation;
- shared crops classifier has a legacy NULL fingerprint;
- Rice forecast currently needs revalidation after its dataset change;
- weather autonomy and independent Mango/Eggplant classifier tracks remain future work.

*Part 8 of 15 — PestDSS Developer Training Guide*
