# Model Comparison Report — Decision Tree vs Random Forest (with Fairness Experiment)

**Project:** Pest Outbreak Decision Support System — City of Balanga, Bataan
**Crop / task:** Rice — pest-type classification and outbreak-severity classification
**Date:** 2026-06-18 (numbers regenerated on the causal-severity dataset, 268 rows)
**Status:** Random Forest and a balanced Decision Tree implemented and evaluated under identical conditions; **Decision Tree (production) remains the deployed model.**
**Generated artifacts:** `models/model_comparison.json` (raw metrics) · `comparison_output/*.png` (figures)

> This report is intended for thesis-defense presentation. Every number below is
> reproduced directly from `models/model_comparison.json`, produced by
> `src/compare_models.py`. Figures are produced by `src/plot_model_comparison.py`.

> 📌 **Dataset-version note (2026-06-23).** The metrics in this report reflect the **268-row,
> 5-class** Rice snapshot that `models/model_comparison.json` was last generated on (before the
> 2026-06-19d expansion). The Rice training table is now **467 rows with 6 classes** (Bacterial
> Leaf Blight added); `model_comparison.json` has **not** been regenerated for the 6-class set, so
> the DT-vs-RF numbers here are a **historical snapshot**. The **methodology and the production
> decision are unchanged — the Rice Decision Tree stays in production.** Current 6-class Rice DT
> metrics (pest held-out **0.417**, severity **0.638**) are in **`MODEL_RETRAIN_REPORT.md`** and
> `models/evaluation_results.json`; the higher Rice-pest CV cited below (0.6086) is the pre-BLB
> value. To refresh this report on the current data, re-run `python run_rf_pipeline.py`.

---

## 1. Objective

The system originally used a **Decision Tree** classifier for Rice pest and severity
prediction. The Decision Tree is transparent and easy to explain — ideal for a
decision-support tool — but it can be sensitive to small changes in the training data.
**Random Forest**, an ensemble that averages many decision trees, is a common, more
robust upgrade and the natural "future-proof" architecture.

We compared the algorithms to answer a defensible question:

> *On the project's current dataset and under identical experimental conditions, does
> Random Forest actually outperform the existing Decision Tree — enough to justify
> replacing the production model?*

**Fairness extension (this revision).** Because the Random Forest used
`class_weight='balanced'` while the production Decision Tree does not, a reviewer could
argue the comparison was asymmetric. We therefore added a **third model — a Decision
Tree with `class_weight='balanced'`** — so the effect of class balancing is isolated and
the comparison is symmetric. The three models compared are:

1. **Decision Tree (production)** — current deployed configuration
2. **Decision Tree (balanced)** — production config **+ `class_weight='balanced'`**
3. **Random Forest (balanced)** — `class_weight='balanced'`

The Decision Tree baseline is preserved; a model is **only promoted if demonstrably better**.

---

## 2. Experimental Setup

All three models were trained and evaluated under **identical conditions** (same data,
features, split, random seed, cross-validation, metrics). The only intentional
differences are the algorithm family and each model's hyperparameters (Section 3).

| Item | Specification |
|---|---|
| **Dataset** | `data/processed/features.csv` — 268 records, 5 Rice pests, years 2019–2023 |
| **Weather provenance** | Real **NASA POWER** monthly observations (2014–2024) for Balanga, built from every day of each month (Build B) |
| **Preprocessing** | `src/data_preprocessing.py` — clean pest records, aggregate weather per (Year, Month), left-join, median gap-fill + documented humidity fallback → `merged_data.csv` |
| **Feature engineering** | `src/feature_engineering.py` — `temp_range`, `humidity_risk`, `season`, `growth_stage_enc`, `rainfall` (real monthly total); targets `severity` (**causally generated** latent cause; `Area_Affected` is its downstream effect) and `pest_label` |
| **Input features (10, identical for all)** | `Month, temp, tempmax, tempmin, humidity, rainfall, temp_range, humidity_risk, season, growth_stage_enc` |
| **Targets** | Pest: 5 classes; Severity: 3 classes (Low, Moderate, High) |
| **Train–test split** | 80 / 20 **stratified** on the target → **214 train / 54 test** |
| **`random_state`** | **42** (split, all three models, and CV) |
| **Cross-validation** | **5-fold `StratifiedKFold`**, `shuffle=True`, `random_state=42`, scoring = accuracy |
| **Evaluation metrics** | Accuracy, weighted Precision, weighted Recall, weighted F1-score, confusion matrix, 5-fold CV mean ± std |

**Class distributions (relevant to the fairness experiment).** Both targets are
**naturally imbalanced**. The **pest** target — Brown Planthopper 91, Leaf Folder 61,
Rice Blast 53, Stem Borer 37, Rice Tungro 26 — so `class_weight='balanced'` can change
behaviour. The **severity** target is now **causally generated** and right-skewed
(Low 144 / Moderate 76 / High 48), so it is **no longer balanced by construction** (the
earlier 60/60/60 was an artifact of the retired quantile method); `class_weight='balanced'`
therefore changes the severity Decision Tree too — and, as the results show, slightly
**hurts** it.

**Why two evaluation lenses?** The held-out test set has only **54 rows**, so a single
split is high-variance. The **5-fold cross-validation** (all 268 rows across folds) is
the more reliable estimate and is the **primary** decision signal.

---

## 3. Model Configuration

### Model 1 — Decision Tree (production baseline) — `src/train_model.py`
```python
DecisionTreeClassifier(
    max_depth = 6,          # pest model   (severity model uses max_depth = 5)
    min_samples_split = 4,
    min_samples_leaf  = 2,
    random_state = 42,
)
```
Deployed configuration; loaded by `src/predict.py`. **Not altered** for this study.

### Model 2 — Decision Tree (balanced) — `src/train_dt_balanced.py`
```python
DecisionTreeClassifier(
    max_depth = 6,                 # pest   (severity = 5)  — same as production
    min_samples_split = 4,
    min_samples_leaf  = 2,
    class_weight = 'balanced',     # the ONLY difference vs production
    random_state = 42,
)
```
Evaluation-only candidate (`pest_model_dt_balanced.pkl`, `severity_model_dt_balanced.pkl`).
Isolates the effect of class balancing on the *same* algorithm.

### Model 3 — Random Forest (balanced) — `src/train_random_forest.py`
```python
RandomForestClassifier(
    n_estimators = 300,
    max_depth = None,
    min_samples_split = 4,
    min_samples_leaf  = 2,
    max_features = 'sqrt',
    class_weight = 'balanced',
    random_state = 42,
    n_jobs = -1,
)
```
Evaluation-only candidate (`pest_model_rf.pkl`, `severity_model_rf.pkl`).

> **Symmetry achieved:** Models 2 and 3 both use `class_weight='balanced'`, so any
> remaining difference between them reflects the **algorithm** (single tree vs ensemble),
> not the balancing strategy. Data, features, split, `random_state`, and CV are identical
> across all three.

---

## 4. Evaluation Results

### 4.1 Pest classification (5 classes — imbalanced target)

| Metric | Decision Tree (production) | Decision Tree (balanced) | Random Forest (balanced) |
|---|---|---|---|
| Accuracy (held-out) | 0.5556 | 0.5556 | **0.5926** |
| Precision (weighted) | 0.5618 | 0.5815 | **0.6005** |
| Recall (weighted) | 0.5556 | 0.5556 | **0.5926** |
| F1-score (weighted) | 0.5475 | 0.5562 | **0.5944** |
| **5-fold CV mean** | 0.6086 | 0.5897 | **0.6159** |
| **5-fold CV std** | 0.0609 | **0.0338** | 0.0545 |

![Pest held-out metrics](comparison_output/fig1_pest_metrics.png)

### 4.2 Severity classification (3 classes — balanced target)

| Metric | Decision Tree (production) | Decision Tree (balanced) | Random Forest (balanced) |
|---|---|---|---|
| Accuracy (held-out) | **0.6481** | 0.5000 | 0.5556 |
| Precision (weighted) | **0.6623** | 0.5312 | 0.5833 |
| Recall (weighted) | **0.6481** | 0.5000 | 0.5556 |
| F1-score (weighted) | **0.6486** | 0.4864 | 0.5567 |
| **5-fold CV mean** | **0.6532** | 0.6158 | 0.6006 |
| **5-fold CV std** | 0.0360 | **0.0284** | 0.0412 |

![Severity held-out metrics](comparison_output/fig2_severity_metrics.png)

> Note the **two Decision Tree columns now differ** for severity. Under the causally
> generated (right-skewed 144/76/48) target, `class_weight='balanced'` is no longer a
> no-op — it pulls the tree toward the minority High class and **lowers** both held-out
> accuracy (0.648 → 0.500) and cross-validation mean (0.653 → 0.616). The production
> (unbalanced) Decision Tree is the strongest severity model.

### 4.3 Cross-validation (primary decision signal)

![5-fold CV 3-way comparison](comparison_output/fig3_cv_comparison.png)

**Reading the results.**
- **Pest:** the three models are **statistically indistinguishable** on the reliable CV
  signal — Decision Tree (production) 0.6086 ± 0.0609, Random Forest 0.6159 ± 0.0545,
  balanced Decision Tree 0.5897 ± 0.0338. The Random Forest is *numerically* a hair higher
  but well inside one standard deviation, so there is **no clear winner**. Balancing the
  Decision Tree slightly **lowered** its CV mean (0.6086 → 0.5897). With no demonstrable
  gain, the transparent production Decision Tree is kept.
- **Severity:** the Decision Tree (production) has the **highest** CV accuracy
  (0.6532 ± 0.0360), ahead of the balanced Decision Tree (0.6158 ± 0.0284) and the
  Random Forest (0.6006 ± 0.0412), and it also wins every held-out metric by a wide
  margin. The Decision Tree is the clear best.

Automated verdicts written to `model_comparison.json`:
- **Pest:** *"Accuracy comparable; no clear winner. Keep the Decision Tree baseline."* (class_weight on the DT: reduced CV by −0.019.)
- **Severity:** *"Decision Tree is better even under balancing (best DT CV 0.653 vs RF 0.601). Keep the Decision Tree."* (class_weight on the DT: reduced CV by −0.037.)

---

## 5. Interpretation

**Why did the Decision Tree perform better here?**

- **The dataset is small.** With 268 records (214 train / 54 test) and as few as 26
  records for the rarest pest, performance estimates are inherently unstable.
- **Random Forest generally benefits from larger datasets.** Its strength — averaging
  hundreds of de-correlated trees over bootstrap samples and random feature subsets —
  needs enough data for that diversity to pay off. On this tiny dataset, the extra
  randomness adds **more variance than signal**, shown by the higher CV standard deviation.
- **The Decision Tree generalised better under the current conditions** — a single,
  modestly-pruned tree captured the dominant climate-driven patterns with far less
  variance.

**Does adding class balancing change the conclusion? (the fairness question)**

**No.** The experiment shows two clear, defensible effects:

1. **On the severity model, balancing slightly hurt the Decision Tree.** The severity
   target is now **causally generated** and right-skewed (144/76/48), so it is no longer
   balanced by construction. Forcing `class_weight='balanced'` pulled the tree toward the
   rare High class and **lowered** held-out accuracy (0.648 → 0.500) and the
   cross-validation mean (0.653 → 0.616); the confusion matrices also differ (see
   Appendix A). The unbalanced production tree stays the best severity model.
2. **On the pest model, balancing also slightly *hurt* generalisation.** Giving the
   minority pests (Tungro, Stem Borer) more weight nudged held-out precision/F1 up a little
   (0.562 → 0.582 precision; 0.548 → 0.556 F1) but **lowered the cross-validation mean**
   from 0.6086 to 0.5897 — trading majority-class accuracy for minority recall without a
   net generalisation gain on this small dataset.

In the **symmetric** comparison (balanced Decision Tree vs balanced Random Forest), the
two are close on pest CV (0.5897 vs 0.6159) and the Decision Tree leads on severity CV
(0.6158 vs 0.6006). Across both tasks the Random Forest **never clearly beats** the
production Decision Tree.

> **Robustness statement.** The Random Forest does **not** demonstrably outperform the
> production Decision Tree under a symmetric comparison. On pest the two are a statistical
> tie (CV 0.609 vs 0.616, well within one standard deviation); on severity the Decision
> Tree is clearly higher and more stable (CV 0.653 vs 0.601). Class balancing does **not**
> change the recommendation: the Decision Tree stays in production.

---

## 6. Final Decision

- ✅ **Random Forest was implemented successfully** and **a balanced Decision Tree was
  added** for a fair, symmetric comparison.
- ✅ **All three models were evaluated under identical conditions** — same dataset,
  preprocessing, features, 80/20 stratified split, `random_state=42`, 5-fold
  `StratifiedKFold`, and metrics (`src/compare_models.py`).
- ✅ **The Decision Tree was the best or statistically-tied model on the current dataset** —
  a statistical tie on pest CV (and the more transparent model) and the clear winner on
  severity CV — and this holds **even when the comparison is made symmetric with class balancing**.
- ✅ **Therefore the Decision Tree (production configuration) remains the production
  model.** No automatic replacement was performed; `src/predict.py` continues to load the
  production Decision Tree, and the prediction pipeline is unchanged.
- ✅ **Random Forest remains available for future deployment** as larger datasets become
  available. Promotion is a one-step, documented change (swap the artifacts loaded in
  `predict.py`, then re-verify with `src/compare_models.py`).

> **Multi-crop note.** The same Random-Forest infrastructure was extended to **Mango**
> and **Eggplant** (`src/train_crop_rf.py`); there too the **rule-based expert systems
> remain in production** and the RF models are evaluated candidates
> (`models/crop_models_report.json`).

---

## 7. Reproducibility

Reproduce the entire 3-way comparison from a clean checkout (Python 3, deps in
`requirements.txt`). All randomness is fixed with `random_state=42`.

```bash
# 0. (once) install dependencies
pip install -r requirements.txt

# 1. Build the real weather input (NASA POWER daily -> monthly)
python src/build_weather_dataset.py

# 2. Decision Tree production pipeline (preprocess -> features -> train -> evaluate)
python run_pipeline.py

# 3. Train the candidates + run the 3-way comparison
python run_rf_pipeline.py
#    (this runs, in order:)
#      src/train_random_forest.py   -> Random Forest (balanced)
#      src/train_dt_balanced.py     -> Decision Tree (balanced)        [fairness model]
#      src/compare_models.py        -> models/model_comparison.json    [3-way metrics]
#      src/build_crop_datasets.py + src/train_crop_rf.py               [Mango/Eggplant]

# 4. Generate the thesis-quality comparison figures (-> comparison_output/*.png)
python src/plot_model_comparison.py
```

**Key files**

| File | Role |
|---|---|
| `src/train_model.py` | Decision Tree training (production baseline) |
| `src/train_dt_balanced.py` | Decision Tree + `class_weight='balanced'` (fairness candidate) |
| `src/train_random_forest.py` | Random Forest training (candidate) |
| `src/compare_models.py` | 3-way evaluation → `models/model_comparison.json` |
| `src/plot_model_comparison.py` | Figure generation → `comparison_output/*.png` |
| `run_rf_pipeline.py` | One-command orchestrator for the candidate track |
| `models/model_comparison.json` | Machine-readable source of every number in Section 4 |

---

## 8. Appendix

### A. Confusion matrices

Figures (rows = actual class, columns = predicted class), three panels per task:

![Pest confusion matrices](comparison_output/fig6_pest_confusion_matrices.png)

![Severity confusion matrices](comparison_output/fig7_severity_confusion_matrices.png)

**Pest — Decision Tree (production)** · order: BPH, Leaf Folder, Blast, Tungro, Stem Borer

| actual \ pred | BPH | LF | Blast | Tungro | SB |
|---|---|---|---|---|---|
| **BPH** | 13 | 5 | 0 | 0 | 0 |
| **LF** | 5 | 5 | 2 | 0 | 0 |
| **Blast** | 2 | 2 | 7 | 0 | 0 |
| **Tungro** | 0 | 0 | 0 | 3 | 2 |
| **SB** | 2 | 0 | 0 | 4 | 2 |

**Pest — Decision Tree (balanced)**

| actual \ pred | BPH | LF | Blast | Tungro | SB |
|---|---|---|---|---|---|
| **BPH** | 11 | 7 | 0 | 0 | 0 |
| **LF** | 4 | 5 | 3 | 0 | 0 |
| **Blast** | 0 | 2 | 9 | 0 | 0 |
| **Tungro** | 0 | 0 | 0 | 3 | 2 |
| **SB** | 0 | 0 | 0 | 6 | 2 |

**Pest — Random Forest (balanced)**

| actual \ pred | BPH | LF | Blast | Tungro | SB |
|---|---|---|---|---|---|
| **BPH** | 13 | 5 | 0 | 0 | 0 |
| **LF** | 5 | 5 | 2 | 0 | 0 |
| **Blast** | 0 | 2 | 9 | 0 | 0 |
| **Tungro** | 0 | 0 | 0 | 2 | 3 |
| **SB** | 0 | 0 | 0 | 5 | 3 |

**Severity — Decision Tree (production)** · order: Low, Moderate, High

| actual \ pred | Low | Mod | High |
|---|---|---|---|
| **Low** | 22 | 7 | 0 |
| **Moderate** | 9 | 6 | 0 |
| **High** | 2 | 1 | 7 |

**Severity — Decision Tree (balanced)** (differs from production — the target is no longer 60/60/60)

| actual \ pred | Low | Mod | High |
|---|---|---|---|
| **Low** | 15 | 6 | 8 |
| **Moderate** | 6 | 3 | 6 |
| **High** | 1 | 0 | 9 |

**Severity — Random Forest (balanced)**

| actual \ pred | Low | Mod | High |
|---|---|---|---|
| **Low** | 17 | 8 | 4 |
| **Moderate** | 5 | 5 | 5 |
| **High** | 1 | 1 | 8 |

### B. Feature importance (3-way)

![Pest feature importance](comparison_output/fig4_pest_feature_importance.png)

![Severity feature importance](comparison_output/fig5_severity_feature_importance.png)

- **Pest:** the production DT concentrates on `humidity` (0.37) and `tempmin` (0.33); the
  balanced DT concentrates *even more* on `humidity` (0.40); the Random Forest spreads
  importance across `tempmax`, `humidity`, `temp`, `tempmin`, `temp_range` (ensemble smoothing).
- **Severity:** all models agree `rainfall` is the strongest driver (DT 0.45, DT-bal 0.35,
  RF 0.21), followed by `Month` and `growth_stage_enc`.

### C. Related generated figures

- `models/evaluation_results.json` — the production Decision Tree's standalone evaluation.
- `EDA_REPORT.md` + `eda_output/*.png` — exploratory data analysis of the same dataset.
- `models/crop_models_report.json` — Mango/Eggplant Random Forest evaluation.

---

*Report generated 2026-06-18 (causal-severity dataset, 268 rows). Numbers are reproduced
verbatim from `models/model_comparison.json`; figures from `comparison_output/`.*

## Post-Phase-2 Clarification — 2026-08-15

This is a historical experiment report; its metrics and conclusions have not
been recalculated. The formerly referenced `PROJECT_STATUS.md` and
`ARCHITECTURE.md` are not current project files. Use
`CURRENT_PROJECT_MANIFEST.md` for the implemented architecture and
`RICE_RF_PROMOTION_REPORT.md` for the later Rice severity promotion record.
