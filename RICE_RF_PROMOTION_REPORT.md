# Rice Model Standardization — Random Forest Promotion (evaluation-gated)

**Date:** 2026-07-25
**Scope:** Rice training pipeline + prediction-transparency metadata only.
**Principle:** Standardize Rice on Random Forest *only where the held-out and
cross-validated evaluation supports it.*

---

## 1. Decision

Rice uses **two** classifiers. The fair 3-way comparison (identical dataset,
preprocessing, feature set, 80/20 `random_state=42` stratified split, and 5-fold
`StratifiedKFold(shuffle=True, random_state=42)` CV — `src/compare_models.py`,
`models/model_comparison.json`) gave a **split verdict on the current dataset**
(2153 rows; pest CV excludes `climate_coverage` rows, mirroring training):

| Sub-model | Winner | Rationale |
|---|---|---|
| **Pest** (headline outbreak class) | **Decision Tree** (unchanged) | DT's 5-fold CV beats **every** RF variant tested (balanced / unbalanced / balanced-subsample). RF's high single-split held-out score is overfitting — its own CV is far lower. |
| **Severity** (Low/Moderate/High) | **Random Forest** (promoted) | RF wins on **both** the held-out split *and* CV, with comparable/lower variance. |

**Outcome — evaluation-honest hybrid:**
`PEST_ALGORITHM = 'decision_tree'`, `SEVERITY_ALGORITHM = 'random_forest'`
(`src/train_model.py`). The Random Forest promoted is byte-for-byte the balanced
RF that was compared (`RICE_RF_KWARGS`, single-sourced; `train_random_forest.py`
imports it), so the deployed model equals the evaluated candidate.

## 2. Comparison table (DT vs RF, current dataset)

### Pest model — Decision Tree retained
| Metric | Decision Tree (production) | Random Forest (balanced) |
|---|---|---|
| Accuracy (held-out) | 0.5950 | 0.6738 |
| Precision (weighted) | 0.5861 | 0.7137 |
| Recall (weighted) | 0.5950 | 0.6738 |
| F1 (weighted) | 0.5748 | 0.6842 |
| **CV mean accuracy (5-fold)** | **0.5751** (std 0.0098) | 0.5272 (std 0.0146) |
| Best RF CV across variants | — | 0.5636 (unbalanced) |

The held-out RF number (0.674) is not reproducible under CV (0.527–0.564). CV,
the more reliable estimator, favors the Decision Tree, which is also fully
auditable. **DT stays.**

### Severity model — Random Forest promoted
| Metric | Decision Tree (previous) | Random Forest (promoted) |
|---|---|---|
| Accuracy (held-out) | 0.6473 | **0.6821** |
| Precision (weighted) | 0.6544 | 0.6781 |
| Recall (weighted) | 0.6473 | 0.6821 |
| F1 (weighted) | 0.6504 | 0.6797 |
| **CV mean accuracy (5-fold)** | 0.6437 (std 0.0186) | **0.6554** (std 0.0176) |

RF is better or comparable on every metric and no less robust. **RF promoted.**

Confusion matrices and per-class metrics are in `models/model_comparison.json`
(comparison) and `models/evaluation_results.json` (live production models).

> #### ⚠ 2026-09-07 — the margin behind this promotion has narrowed
>
> The Rice dataset was truncated at 2024-12 to align its span with the registered
> weather record (`data/raw/weather_data.csv`) and with the Mango/Eggplant tables:
> 2,153 → 1,797 rows. Re-running the same comparison on the cut dataset:
>
> | Metric (severity) | Decision Tree | Random Forest (deployed) |
> |---|---|---|
> | Accuracy (held-out) | **0.6389** | 0.6333 |
> | Precision (weighted) | 0.6446 | 0.6395 |
> | F1 (weighted) | **0.6384** | 0.6351 |
> | CV mean accuracy (5-fold) | 0.6500 (std 0.0207) | **0.6527** (std 0.0286) |
>
> **The RF's CV lead fell from +0.0117 to +0.0027, and the Decision Tree is now
> ahead on held-out accuracy, precision and F1.** The promotion rested on "better
> or comparable on every metric"; that is no longer the case, and +0.003 CV with a
> std of 0.021–0.029 is indistinguishable from a tie.
>
> This is recorded, not acted on. The promotion **stands** and the deployed
> severity model is still the Random Forest. Whether to revisit it is a separate
> decision, deliberately kept out of the dataset-cut change so the two are not
> entangled. Nothing here was re-promoted or reverted.
>
> Related: `src/compare_models.py` was loading `severity_model.pkl` into the slot
> labelled "Decision Tree (production)", so after this promotion its severity
> comparison was reporting the Random Forest's held-out scores under both the DT
> and RF headings. Fixed the same day — the DT column is now resolved by type and
> the deployed algorithm is written per target to `model_comparison.json`
> (`deployed` key). The DT figures in the table above come from the corrected run.

## 3. Reason for the final algorithm choice

- **"Only if supported by the evaluation"** is honored literally: the pest model
  is *not* switched because the evidence does not support it; the severity model
  *is* switched because the evidence does.
- The visible **Prediction Method** card now names each sub-model honestly —
  *Pest Model: Decision Tree / Severity Model: Random Forest* — driven live by
  the actual estimator class, never hardcoded.
- Cross-validation was weighted over the single held-out split because the latter
  is high-variance on this small, imbalanced table and produced a non-reproducible
  RF pest score.

## 4. Files modified

**Training pipeline**
- `src/train_model.py` — `RandomForestClassifier` import; `RICE_RF_KWARGS`
  (single source of truth); `_fit_random_forest()`; `PEST_ALGORITHM` /
  `SEVERITY_ALGORITHM` constants; `train_severity_model()` now fits RF.
  `_fit_decision_tree()` **retained** (pest model + future comparison).
- `src/train_random_forest.py` — `RF_KWARGS` now imported from
  `train_model.RICE_RF_KWARGS` (candidate ≡ promoted model).
- `src/evaluate_model.py` — `_run_cross_validation()` now `clone()`s the actual
  loaded production estimators (pest DT, severity RF) instead of a hardcoded
  Decision Tree, so the CV block honestly matches what is deployed.

**Prediction transparency / metadata**
- `app/model_metadata.py` — `_severity_artifact()`; `method_pest` /
  `method_severity` surfaced only when the two sub-models differ.
- `templates/predict.html` — Prediction Method row shows both sub-models for a
  hybrid crop, single line otherwise.
- `static/js/main.js` — `result-pd-method-pest` / `result-pd-method-severity`
  i18n keys (EN + FIL).

**Honest labels (non-authoritative fallbacks / admin)**
- `app/routes.py` — Rice fallback method string → *Machine Learning (Decision
  Tree + Random Forest)* on both predict paths.
- `app/mlops.py` — `train_rice` task label + description reflect the hybrid.
- `app/model_analysis.py` — `_TRAIN_ACTION['rice']` kept byte-identical to the
  mlops label (audit pairing); modeling-setup section reports the severity model's
  RF hyperparameters (via existing `_rf_config()`) instead of a DT config.

**No change to:** dataset schema, `features.csv`, Dataset Management, automatic
cleaning, the retrain workflow, the prediction API, prediction history schema,
model versioning, or weather integration.

## 5. Verification (all passed)

- **Artifacts:** `models/pest_model.pkl` → `DecisionTreeClassifier`;
  `models/severity_model.pkl` → `RandomForestClassifier`.
- **Admin retrain (no VS Code):** `python scripts/run_admin_task.py train_rice`
  (identical to the `/admin/ml/run/train_rice` button) completed successfully,
  re-derived both models, refreshed `evaluation_results.json` (pest CV 0.5751,
  severity CV 0.6554), and archived a new **active** `rice` row in
  `model_versions` (`rice_v20260725_031006`), previous versions retained.
- **Prediction Details card (`/predict` form):** renders
  *Pest Model: Decision Tree / Severity Model: Random Forest*, with Model Version,
  Training Dataset = Current, Prediction Engine = Machine Learning.
- **Mango/Eggplant:** still render a single *Random Forest* line (dual display
  only triggers when the sub-models differ).
- **History compatibility:** the `predictions` table stores **no** algorithm/
  method column — the method is derived at render time — so existing rows and new
  rows are structurally identical; no migration. `/history` returns 200.
- **Pages:** `/predict`, `/history`, `/admin/ml`,
  `/admin/model-understanding/rice/data` all return 200; the admin page reports
  *Decision Tree (pest) + Random Forest (severity)* with correct per-model
  hyperparameters.
- **Test-data hygiene:** the two verification predictions created this session
  were deleted (`predictions` back to 102 rows).
