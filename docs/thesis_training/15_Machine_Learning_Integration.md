# Part 15 — Machine-Learning Integration

How the machine-learning models are integrated into PestDSS Bataan, traced through the real
code from raw data to displayed result.

The essential point, stated at the outset: **PestDSS does not train a model when a user asks
for a prediction.** Training is a separate, deliberate, administrator-controlled operation
that produces saved model files. A prediction loads those files, transforms the user's inputs
using the *same functions used during training*, and returns a class with a probability. This
separation is what makes the system fast, reproducible, and honest about which model produced
which result.

---

## Table of Contents

1. [The workflow at a glance](#1-the-workflow-at-a-glance)
2. [Stages 1–7: from data to a trainable dataset](#2-stages-17-from-data-to-a-trainable-dataset)
3. [Stages 8–10: training, evaluation and algorithm selection](#3-stages-810-training-evaluation-and-algorithm-selection)
4. [Stages 11–13: serialization, registration and deployment](#4-stages-1113-serialization-registration-and-deployment)
5. [Stages 14–19: from a request to a decision](#5-stages-1419-from-a-request-to-a-decision)
6. [Stages 20–21: storage and downstream analysis](#6-stages-2021-storage-and-downstream-analysis)
7. [Rice — the deployed hybrid in detail](#7-rice--the-deployed-hybrid-in-detail)
8. [Mango and Eggplant — a different architecture](#8-mango-and-eggplant--a-different-architecture)
9. [What the output means, and what it does not](#9-what-the-output-means-and-what-it-does-not)
10. [Limitations and integrity disclosures](#10-limitations-and-integrity-disclosures)
11. [Part 15 Checklist](#part-15-checklist)

---

## 1. The workflow at a glance

![ML integration workflow](diagrams/ml_integration_workflow.png)

Source: [`diagrams/ml_integration_workflow.mmd`](diagrams/ml_integration_workflow.mmd).

The twenty-one stages required by the documentation, mapped to where each actually happens:

| # | Stage | Where it happens |
|---|---|---|
| 1 | Dataset import | `/admin/datasets/<key>/import` → `app/datasets.py` |
| 2 | Schema validation | `app/dataset_validation.py` |
| 3 | Cleaning | `app/dataset_validation.py`, `src/data_preprocessing.py` |
| 4 | Duplicate handling | `src/build_crop_datasets.py:327`, `app/dataset_validation.py` |
| 5 | Missing-value handling | `src/data_preprocessing.py:149`, `:245-247` |
| 6 | Feature engineering | `src/feature_engineering.py` |
| 7 | Training readiness | `app/mlops.py:343-376` (dataset fingerprint) |
| 8 | Model training | `src/train_model.py`, `src/train_crop_rf.py` |
| 9 | Model evaluation | `src/evaluate_model.py`, `src/compare_models.py` |
| 10 | Algorithm selection | **Manual**, recorded in `RICE_RF_PROMOTION_REPORT.md` |
| 11 | Model serialization | `joblib.dump` → `models/*.pkl` |
| 12 | Registration and versioning | `app/mlops.py:302-309` → `model_versions` table |
| 13 | Deployment | `models/*.pkl` becomes the file the predictor loads |
| 14 | Prediction request | `POST /predict` — `app/routes.py:1110` |
| 15 | Input preparation | `feature_engineering.build_inference_row()` |
| 16 | Inference | `src/predict.py`, `src/predict_crops.py` |
| 17 | Probability extraction | `predict_proba()` |
| 18 | Risk and severity output | `SEVERITY_LABELS`, `RISK_COLORS` |
| 19 | Recommendation selection | `src/predict.py:203-204`, `src/rule_based.py` |
| 20 | Prediction storage | `app/routes.py:337-372` → `predictions` table |
| 21 | Dashboard and research analysis | `/dashboard`, `/analytics`, the admin modules |

---

## 2. Stages 1–7: from data to a trainable dataset

### 2.1 Dataset import (stage 1)

An administrator uploads a replacement CSV through Dataset Management. Before anything is
changed, a timestamped backup of the existing file is taken
(`app/datasets.py:321-336`), so any import can be undone.

### 2.2 Schema validation (stage 2)

The uploaded file is checked against the expected column contract registered for that
dataset in `DATASETS` (`app/datasets.py:42-104`) — 21 columns for each crop dataset. A file
with the wrong columns is rejected before it can touch the pipeline.

### 2.3 Cleaning (stage 3)

Cleaning happens in two places, for two different purposes.

**On import**, `app/dataset_validation.py` coerces values to their expected types, re-derives
the engineered columns so they cannot be internally inconsistent, and separates valid rows
from invalid ones. Valid rows are kept; invalid rows are written to a downloadable
rejected-rows report so the administrator can see exactly what was dropped and why.

**In the offline pipeline**, `src/data_preprocessing.py` performs the original cleaning:

| Step | Code | What it does |
|---|---|---|
| Whitespace stripping | `:78, :85, :105` | Removes stray spaces from column names. |
| Month normalisation | `:142-152` | Converts month names to numbers 1–12. |
| Numeric coercion | `:145-148` | Converts text to numbers, marking unconvertible values as missing. |
| Row dropping | `:149` | Drops rows missing month, year or affected area — the fields without which a record is meaningless. |

### 2.4 Duplicate handling (stage 4)

The crop dataset builder removes exact duplicates across the identifying columns
(`src/build_crop_datasets.py:327`) and records how many were dropped, which is then printed
in the build output and surfaced in the Data Preparation module.

**An honest note:** there is **no explicit de-duplication step in the rice offline pipeline**.
Duplicate removal for rice happens on the import path (`app/dataset_validation.py`), which is
how the current rice dataset was prepared. The most recent rice import recorded 0 duplicates
removed.

### 2.5 Missing-value handling (stage 5)

Three distinct strategies, chosen per situation rather than applied uniformly:

1. **Drop** — rows missing a critical identifying field are removed (`:149`).
2. **Median fill** — weather values still missing after the merge are filled with the column
   median (`:245-247`), a robust choice that resists outliers.
3. **Leave blank, never estimate** — if the online weather service returns an incomplete set
   of days, rainfall is left empty rather than filled with a guess
   (`app/weather_providers.py:336-345`). Fabricating a plausible number would be worse than
   an honest blank.

### 2.6 Feature engineering (stage 6)

`src/feature_engineering.py` is the single source of truth for every transformation. It
derives four features from the raw inputs:

| Feature | Derivation | Agronomic meaning |
|---|---|---|
| `temp_range` | `tempmax − tempmin` | Daily temperature swing — a strong signal for insect activity. |
| `humidity_risk` | 0 if <70%, 1 if 70–85%, 2 if ≥85% | Humidity banded into disease-risk levels. |
| `season` | 1 for June–November, else 0 | Wet or dry season in Bataan. |
| `growth_stage_enc` | ordinal encoding of the stage | Converts the stage name to a number the model can use. |

**The parity guarantee.** The function `build_inference_row()` (`:181-211`) is defined in this
same module and is imported directly by the rice predictor. The transformation applied at
prediction time is therefore *literally the same code* that was applied at training time —
not a reimplementation that could drift. This is the single most important safeguard against
training/serving skew, and it is worth stating in a defence.

**The 10 features**, in the exact order stored in `models/feature_cols.pkl`:
`Month`, `temp`, `tempmax`, `tempmin`, `humidity`, `rainfall`, `temp_range`, `humidity_risk`,
`season`, `growth_stage_enc`. All three crops share this identical contract.

### 2.7 Training readiness (stage 7)

Before training is worthwhile, the system answers: *does the deployed model still correspond
to the data on disk?*

It computes a SHA-256 signature of the dataset file, keeping the first 16 hex characters
(`app/datasets.py:376-386`), and compares it with the signature recorded on the active model
version. If they match, the interface reports **"Ready to Retrain"**; if they differ,
**"Needs Retraining"**. If the version predates the fingerprint column the value is unknown,
and the system reports "Current" rather than raising a false alarm.

This is why the system can make a truthful statement about model currency instead of
assuming it. Evidence: `app/mlops.py:317-376`.

---

## 3. Stages 8–10: training, evaluation and algorithm selection

### 3.1 Model training (stage 8)

Training is initiated only from ML Management, never automatically. The task runs as a
background subprocess with its output streamed to a live console, and the run is bracketed by
audit entries.

**Rice** — `src/train_model.py`:
- Reads `data/processed/features.csv`.
- Splits 80/20, stratified by class, with a fixed random seed of 42 so the split is
  reproducible.
- Trains the **pest** model *excluding* rows tagged `climate_coverage` (`:130-131`) — those
  rows exist to broaden the severity model's climate envelope and would distort the pest
  class balance.
- Trains the **severity** model on *all* rows.

**Mango and Eggplant** — `src/train_crop_rf.py`: trains both targets for both crops in one
operation, each wrapped in probability calibration (see §8).

**Safety around training.** Before a run, the current outputs are backed up
(`app/mlops.py:431-444`). Afterwards, the expected output files are verified to exist and to
have been written during the run (`:472-522`). If verification fails, the previous state is
restored and the run is reported as failed rather than silently leaving a broken model in
place.

### 3.2 Model evaluation (stage 9)

`src/evaluate_model.py` evaluates without retraining — it loads the deployed model and the
saved test split. It computes accuracy, weighted precision, recall and F1, a confusion matrix,
feature importances, and 5-fold stratified cross-validation.

**A property that matters for integrity:** cross-validation clones the *deployed* estimator
(`:146, :149`) rather than instantiating a hard-coded algorithm. The reported CV score
therefore always describes what is actually in production. If the deployed model were
changed, the reported figure would change with it and could not silently become wrong.

**Live rice results** (`models/evaluation_results.json`):

| Model | Accuracy | Precision | Recall | F1 | 5-fold CV |
|---|---|---|---|---|---|
| Pest (Decision Tree, 6 classes) | 0.5950 | 0.5861 | 0.5950 | 0.5748 | 0.5751 ± 0.0098 |
| Severity (Random Forest, 3 classes) | 0.6821 | 0.6781 | 0.6821 | 0.6797 | 0.6554 ± 0.0176 |

**Top feature importances:**
- Pest: `temp_range` 0.399, `tempmax` 0.270, `Month` 0.137, `humidity` 0.049
- Severity: `rainfall` 0.252, `humidity` 0.141, `growth_stage_enc` 0.120, `temp_range` 0.085

### 3.3 Algorithm selection (stage 10)

`src/compare_models.py` evaluates three candidates on the identical split and the identical
cross-validation: the production Decision Tree, a class-balanced Decision Tree, and a Random
Forest.

**Live comparison results** (`models/model_comparison.json`):

| Target | Model | Held-out accuracy | F1 | 5-fold CV |
|---|---|---|---|---|
| Pest | Decision Tree | 0.5950 | 0.5748 | **0.5764** ± 0.0187 |
| Pest | Decision Tree (balanced) | 0.1649 | 0.1608 | 0.4775 ± 0.0086 |
| Pest | Random Forest | 0.6738 | 0.6842 | **0.5272** ± 0.0146 |
| Severity | Decision Tree | 0.6473 | 0.6504 | 0.6437 ± 0.0186 |
| Severity | Decision Tree (balanced) | 0.4130 | 0.4133 | 0.6423 ± 0.0196 |
| Severity | Random Forest | 0.6821 | 0.6797 | **0.6554** ± 0.0176 |

**The pest row deserves attention, because it is counter-intuitive.** The Random Forest scores
*higher* on the held-out test set (0.674 vs 0.595) but *lower* on cross-validation (0.527 vs
0.576). Cross-validation is the more trustworthy signal because it averages over five
different splits rather than depending on one. The gap between the forest's held-out and
cross-validated scores is the signature of overfitting: it has learned that particular test
split better than it has learned the problem. **The Decision Tree was therefore kept for
pest classification.**

For severity the Random Forest wins on both measures, so it was promoted.

**Selection is manual, and deliberately so.** `compare_models.py` writes metrics and a
recommendation but promotes nothing — its final output states "No promotion performed"
(`:208`). A human reads the comparison, records the decision in `RICE_RF_PROMOTION_REPORT.md`,
and enacts it as explicit constants in the training script:

```python
PEST_ALGORITHM     = 'decision_tree'    # src/train_model.py:42
SEVERITY_ALGORITHM = 'random_forest'    # src/train_model.py:43
```

No code path in PestDSS replaces a deployed model on its own. This is a research-integrity
property: an automatic promotion could silently change the system's behaviour between the
thesis being written and being defended.

---

## 4. Stages 11–13: serialization, registration and deployment

### 4.1 Serialization (stage 11)

Each trained estimator is written with `joblib.dump` to a `.pkl` file in `models/`, alongside
the class-name list and the feature-column list. Saving the feature columns is what allows
the predictor to reorder its input to exactly the order the model expects, rather than relying
on the columns happening to be in the same order.

### 4.2 Registration and versioning (stage 12)

On a successful run, `app/mlops.py`:
1. Copies the complete model set into `models/versions/<track>_v<timestamp>/`.
2. Sets the previously active row for that track to `active = 0`.
3. Inserts a new `model_versions` row with `active = 1`, its metrics summary, the
   administrator's username, and the dataset fingerprint.

The result is that exactly one version per track is active, every earlier version remains
recoverable, and every version records which dataset it came from.

### 4.3 Deployment (stage 13)

"Deployment" in PestDSS means simply that a `.pkl` file sits at the expected path. The
predictor loads the file at that path; the version archive is the historical copy. There is
no separate deployment step, no model server, and no container.

**Currently deployed** — read from the actual estimator objects, not from comments:

| Crop | Target | Artifact | Estimator | Calibrated |
|---|---|---|---|---|
| Rice | pest | `pest_model.pkl` | `DecisionTreeClassifier(max_depth=6)` | No |
| Rice | severity | `severity_model.pkl` | `RandomForestClassifier(n_estimators=300, class_weight='balanced')` | No |
| Mango | pest | `mango_pest_rf.pkl` | `CalibratedClassifierCV(RandomForestClassifier)` | **Yes** |
| Mango | severity | `mango_severity_rf.pkl` | `CalibratedClassifierCV(RandomForestClassifier)` | **Yes** |
| Eggplant | pest | `eggplant_pest_rf.pkl` | `CalibratedClassifierCV(RandomForestClassifier)` | **Yes** |
| Eggplant | severity | `eggplant_severity_rf.pkl` | `CalibratedClassifierCV(RandomForestClassifier)` | **Yes** |

---

## 5. Stages 14–19: from a request to a decision

### 5.1 Prediction request (stage 14)

A user submits the Predict form. The server reads the crop, barangay, month, growth stage and
five environmental values, then validates them: humidity within 0–100, maximum temperature not
below minimum, rainfall not negative, crop and barangay recognised
(`app/routes.py:1117-1138`).

### 5.2 Input preparation (stage 15)

The raw inputs are converted into the 10-feature row the model expects. For rice this calls
`build_inference_row()` — the training function itself — and then reorders the columns to
match `feature_cols.pkl` exactly (`src/predict.py:347-348`).

### 5.3 Inference (stage 16)

The relevant model files are loaded and `predict()` is called. Rice loads four artifacts on
each call (`src/predict.py:307-319`); mango and eggplant keep theirs in a module-level cache
so the large forests are loaded only once per process (`src/predict_crops.py:70-80`).

### 5.4 Probability extraction (stage 17)

`predict_proba()` returns a probability for every class. The highest is reported as the
**confidence** percentage, and the ranked list of alternatives is kept so the interface can
show what else the model considered — rice shows the top three, the crop models show all
classes.

### 5.5 Risk and severity output (stage 18)

The severity model predicts 0, 1 or 2, mapped to `Low`, `Moderate`, `High`
(`src/predict.py:31`), each with a colour used for the risk indicator (`:33-37`).

### 5.6 Recommendation selection (stage 19)

The recommendation is chosen by looking up the predicted pest **and** the predicted severity —
the same pest at High severity produces different advice than at Low. If a class has no
specific entry, a generic recommendation is used rather than nothing (`src/predict.py:196-204`).

An out-of-distribution check is also attached at this point, and the pest-or-disease label is
applied. Both are additions to the result; neither changes the prediction.

---

## 6. Stages 20–21: storage and downstream analysis

### 6.1 Prediction storage (stage 20)

`_save_prediction()` (`app/routes.py:337-372`) inserts 24 columns into the `predictions`
table: the inputs, the outputs, the username, and the eleven weather-provenance fields.
`id` and `created_at` are generated by the database.

**The order of operations matters and is deliberate.** The prediction is computed first; the
weather provenance is assembled afterwards (`:1194-1202`); the model metadata is derived last
(`:1210`). The provenance therefore cannot influence the prediction, by construction rather
than by promise.

**Stored:** the pest confidence. **Not stored:** the severity confidence, and whether the
result came from a model or a rule-based fallback. See §10.4.

### 6.2 Dashboard and research analysis (stage 21)

Once stored, a prediction feeds:

| Destination | Use |
|---|---|
| `/history` | The record, with filters, search and export |
| `/dashboard` | Monthly and severity distributions, barangay risk |
| `/analytics` | Trend analysis, seasonal forecasting, the map |
| `/admin/prediction-intelligence` | A ten-section explanation of any individual stored prediction |
| `/admin/research-validation` | Aggregate research readiness assessment |

---

## 7. Rice — the deployed hybrid in detail

Rice is the study's primary crop and uses **two different algorithms for its two targets**.

### 7.1 Why a Decision Tree for pest classification

The Decision Tree cross-validates at 0.576 against the Random Forest's 0.527. As explained in
§3.3, the forest's superior held-out score is not trustworthy — the gap between its held-out
and cross-validated performance indicates it fitted that particular split rather than the
underlying problem.

A Decision Tree also brings a secondary benefit that matters for a decision-support system
intended for agricultural staff: it is inspectable. The path from conditions to conclusion can
be followed, which suits a tool meant to support a human judgement rather than replace it.

### 7.2 Why a Random Forest for severity

The Random Forest wins on both measures — held-out 0.682 against 0.647, and cross-validated
0.655 against 0.644. The margin is modest but consistent, and it holds on the measure that
matters more. `class_weight='balanced'` is used because the three severity levels are unevenly
represented.

### 7.3 Features each model receives

Both receive the identical 10 features listed in §2.6. They differ in their **training rows**,
not their columns: the pest model excludes `climate_coverage` rows; the severity model uses
all rows.

### 7.4 How the artifacts are loaded

`_load_models()` (`src/predict.py:307-319`) loads `pest_model.pkl`, `severity_model.pkl`,
`pest_categories.pkl` and `feature_cols.pkl`. A missing file raises an error that surfaces as
a clear message telling the administrator to run the training pipeline
(`app/routes.py:1222-1225`). **Rice has no automatic fallback** — if its models are missing,
the system says so rather than substituting a different method.

### 7.5 How the version is identified

The Predict page reads the active `model_versions` row for track `rice` and displays its
`version_label`. If no registry row exists, it falls back to naming the artifact file. The
algorithm name is read from the **live estimator object**, so it cannot become stale.

Because rice uses two algorithms, `model_metadata` populates two separate labels — "Decision
Tree (pest)" and "Random Forest (severity)" — a distinction it makes only when the two
sub-models genuinely differ (`app/model_metadata.py:255-260`).

### 7.6 What the result page shows

The predicted pest or disease with its type; the confidence percentage; the severity with a
colour-coded risk level; the alternative classes considered; the explanation bullets; the
recommended action; the weather source; and the model transparency card naming both
sub-models, the version, and whether the model still matches the current dataset.

---

## 8. Mango and Eggplant — a different architecture

These crops are documented separately from rice because their architecture genuinely differs
in five ways. Presenting them as "the same but for a different crop" would be inaccurate.

### 8.1 Probability calibration

Both targets for both crops are wrapped in `CalibratedClassifierCV` with sigmoid calibration
and 5-fold internal cross-validation. **The deployed model is the calibrated estimator**, not a
forest with calibration applied afterwards.

Calibration matters for decision support: an uncalibrated Random Forest ranks classes well but
its probability values are not reliable as probabilities. Since PestDSS shows the confidence
figure to the user as a number they may act on, that number should mean what it appears to
mean.

**Live results** (`models/crop_models_report.json`):

| Crop | Target | Rows | Accuracy | F1 | CV | Log-loss before → after calibration |
|---|---|---|---|---|---|---|
| Mango | pest | 836 | 0.9762 | 0.9762 | 0.9713 | 0.1189 → 0.1148 ✔ improved |
| Mango | severity | 836 | 0.9940 | 0.9941 | 0.9713 | 0.0952 → 0.0658 ✔ improved |
| Eggplant | pest | 613 | 0.9837 | 0.9838 | 0.9788 | 0.0905 → **0.0972** ✘ worsened |
| Eggplant | severity | 613 | 0.9431 | 0.9436 | 0.9560 | 0.1314 → **0.1465** ✘ worsened |

**Calibration did not help uniformly.** It improved both mango models and worsened log-loss
for both eggplant models. This is reported rather than omitted, because claiming calibration
always helps would be false, and the numbers are in the system for anyone to check.

### 8.2 An automatic rule-based fallback

If anything fails during a mango or eggplant prediction — a missing model file, a corrupt
artifact, a feature-order mismatch — the predictor catches it and falls back to a rule-based
expert system, tagging the result honestly as a fallback with the reason recorded
(`src/predict_crops.py:177-183`, `:258-264`).

**A fallback result withholds its confidence.** The rule engine does not compute a
probability, so no confidence figure is shown rather than a fabricated one.

**Rice has no such fallback.** This asymmetry is real and worth stating plainly in a defence.

### 8.3 The labels came from the rule engine

The mango and eggplant training labels were produced by applying the rule engine to real
daily weather. The models are therefore a **distillation of documented agronomic rules over
real weather**, not an independent learning from observed outbreaks.

**This is why their accuracies are 94–99%.** They measure how faithfully the model reproduces
the rules it was taught, not how well it predicts real outbreaks. The system's own metrics
report states this in its `note` field, and it is repeated here because a 99% accuracy figure
in a thesis invites exactly this question.

### 8.4 A feature-order drift guard

The crop predictor compares the saved feature-column list against the list compiled into the
code and raises an error if they differ (`src/predict_crops.py:86-88`). If a retrain ever
changed the feature order, this fails loudly instead of silently feeding the model columns in
the wrong order — a failure that would otherwise produce plausible but wrong predictions.

### 8.5 Artifact caching

The crop models are cached in memory after first load. The forests are large — the mango pest
model is about 10 MB — so reloading them per request would be wasteful. Rice reloads its much
smaller artifacts each time.

### 8.6 Crop-specific growth stages

Each crop has its own stage vocabulary: mango has four stages, eggplant five, rice six. Each
is encoded with its own mapping.

---

## 9. What the output means, and what it does not

Six terms appear in a single result and are easily conflated. They are distinct.

| Term | What it is | What it is not |
|---|---|---|
| **Prediction** | The single class the model considers most consistent with the conditions given. | Not a statement that this pest is present. |
| **Confidence** | The model's estimated probability for that class, from `predict_proba`. | Not a measure of correctness. A confident model can be confidently wrong, especially outside its training range. |
| **Risk level** | The colour-coded presentation of severity — green, amber, red. | Not a separate calculation; it is how severity is displayed. |
| **Severity** | A separate model's prediction of how serious an outbreak would be under these conditions. | Not a measure of how likely an outbreak is. A High severity with low confidence means "if this occurs it would be serious", not "this will occur". |
| **Recommendation** | Pre-written guidance selected by the predicted pest and severity. | Not generated by the model, and not tailored to a specific field. |
| **Field confirmation** | The step the system cannot perform: a person inspecting the crop. | Not optional. |

### 9.1 The system provides decision support, not diagnosis

Stated plainly, because it is the most important sentence in this chapter:

> **A PestDSS prediction indicates which pest or disease is most consistent with the
> environmental conditions supplied. It does not confirm that an outbreak is occurring,
> and it is not a diagnosis.**

Four reasons this framing is required by how the system actually works:

1. **The model sees only seven values** — month, and six environmental measurements. It cannot
   see the field, the variety planted, the pest history of the plot, neighbouring fields,
   irrigation, or what the farmer has already applied.
2. **It always returns an answer.** A classifier asked about any conditions returns its best
   class, whether or not any outbreak is developing. There is no "nothing is wrong" class.
3. **Accuracy is bounded and known.** The rice pest model is right about 60% of the time
   across six classes. Useful for prioritising attention; not sufficient for a treatment
   decision on its own.
4. **The training data is largely synthetic.** See §10.2.

The correct use is: *the conditions favour this problem — go and look.* The system directs
attention; the human confirms.

---

## 10. Limitations and integrity disclosures

### 10.1 The out-of-distribution envelope was stale, and was rebuilt

`models/training_ranges.json` defines the input ranges the reliability warning checks against.
The audit found its rice entry had been generated from an earlier 467-row dataset, while the
deployed rice models were trained on 2,153 rows. The warning was therefore checking a
narrower envelope than the model actually knows.

**Action taken.** Before rebuilding, the dataset fingerprint of the current rice training file
was verified to match the fingerprint recorded on the active rice model version — both
`7a55c2bd5e864cf6` — confirming the deployed model genuinely corresponds to the current
dataset. The envelope was then regenerated with `src/build_training_ranges.py`.

**Effect on the rice envelope:**

| Feature | Before | After |
|---|---|---|
| rows | 467 | 2153 |
| temp | 25.30 – 37.93 | 24.48 – 37.98 |
| tempmax | 26.83 – 42.42 | 27.00 – 43.04 |
| tempmin | 21.17 – 32.14 | 21.22 – 32.33 |
| humidity | 45.02 – 97.77 | 45.02 – 97.89 |
| rainfall | 2.29 – 1323.66 | 0.19 – 1342.16 |

The mango and eggplant envelopes were already correct and are byte-identical after the
rebuild. **No model was retrained, no model file was modified, and no database row changed** —
only this one JSON file was written.

### 10.2 The training data is largely synthetic

Only 11 real official outbreak records exist across all three crops — 2 for rice, 5 for mango,
4 for eggplant. The remainder is generated. The generation is principled: it uses **real daily
NASA POWER weather** for Balanga, validated against PAGASA normals, and applies documented
processes. But it remains generated data, and every accuracy figure in this system should be
read with that in mind. The system discloses this on its analytics pages rather than in a
footnote.

### 10.3 Crop model accuracies are not field-validated

See §8.3. The 94–99% figures measure fidelity to the rules the labels came from.

### 10.4 Severity confidence and prediction source are not stored

Only the pest confidence reaches the database. The severity confidence is displayed but not
saved, and no field records whether a result came from a model or a rule-based fallback.
Consequently the History page cannot distinguish these after the fact — a fallback row simply
shows an empty confidence. Adding a source column would be a small, safe improvement; it was
not made here because it changes the schema, which was outside the scope of a documentation
task.

### 10.5 An unsupported feature-importance claim was corrected

The rice explanation text told users that humidity carried "a feature importance weight of
~38% in the ML model". The deployed pest model actually ranks `temp_range` at 0.399,
`tempmax` at 0.270 and `Month` at 0.137, with **humidity at 0.049**. The figure was a leftover
from an earlier model and was being shown to users as fact.

**Action taken.** The unsupported percentage was removed from the user-visible text and from
two stale code comments. The agronomic statement — that sustained high humidity drives fungal
and bacterial outbreaks in Balanga's climate — is retained, because it is true and is
supported by the agricultural literature independently of any model weight. A comment was
added at the site directing future maintainers to read live importances from
`models/evaluation_results.json` rather than hard-coding them, since they change on every
retrain. **No model, threshold, branch or prediction value was altered.**

### 10.6 The `/api/predict` endpoint is weaker than the form

It does not validate crop or barangay against the whitelists, silently defaults maximum and
minimum temperature if they are omitted, produces no weather provenance, and **does not save
to the database**. It exists for the analytics page's internal use and should not be treated
as a general API.

### 10.7 One rice class has no specific advice

Bacterial Leaf Blight can be predicted by the rice model but has no dedicated advice entry, so
it falls back to generic guidance. Writing agronomic advice is a subject-matter decision and
was deliberately not invented during this documentation work.

### 10.8 Explanations describe conditions, not model internals

The explanation bullets are rule-generated descriptions of why the given conditions are
favourable or unfavourable. They are not a mathematical decomposition of the trained model's
decision path. They are honest and useful, but they are not model interpretability in the
technical sense.

### 10.9 Rice explanation text uses mean temperature

For mango and eggplant, the explanation text is generated from the mean temperature, while the
training labels were derived using the maximum temperature. This affects only the explanatory
prose, never the prediction, but on a hot dry day the narrative can read slightly differently
from the model's basis.

---

## Part 15 Checklist

- [x] Traced all 21 required stages to real code — §1
- [x] Documented dataset import, validation, cleaning, duplicates, missing values — §2
- [x] Documented feature engineering and the training/serving parity guarantee — §2.6
- [x] Documented training readiness via the dataset fingerprint — §2.7
- [x] Documented training, evaluation and the metrics actually reported — §3
- [x] Explained algorithm selection and proved it is manual, not automatic — §3.3
- [x] Documented serialization, registration, versioning and deployment — §4
- [x] Traced request → preparation → inference → probability → severity → recommendation — §5
- [x] Documented storage and every downstream consumer — §6
- [x] Confirmed Decision Tree is the deployed rice pest model — §7.1
- [x] Confirmed Random Forest is the deployed rice severity model — §7.2
- [x] Explained why each was selected, with the evaluation numbers — §7.1, §7.2, §3.3
- [x] Documented which features each model receives — §7.3
- [x] Documented artifact loading and version identification — §7.4, §7.5
- [x] Documented what the result page displays — §7.6
- [x] Documented mango and eggplant separately, with their five real differences — §8
- [x] Distinguished prediction, confidence, risk, severity, recommendation, field confirmation — §9
- [x] Stated explicitly that this is decision support, not diagnosis — §9.1
- [x] Disclosed synthetic data, rule-distilled labels, and calibration that did not always help — §8.1, §10.2, §10.3
- [x] Recorded the two corrections made during this work — §10.1, §10.5
