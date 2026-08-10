# Part 8 — CRISP-DM Alignment

> **PestDSS Developer Training Guide — Part 8 of 13**
> How every page, module and script maps to a CRISP-DM phase — what the
> methodology asks for, what the project actually delivers, which code proves it,
> and how to present that mapping to a panel. Verified against the codebase and
> `PROJECT_ROADMAP.md` on **2026-07-23**.

---

## Table of Contents

1. [What CRISP-DM Is](#1-what-crisp-dm-is)
2. [The Two Numbering Systems — Read This First](#2-the-two-numbering-systems--read-this-first)
3. [Phase 1 — Business Understanding](#3-phase-1--business-understanding)
4. [Phase 2 — Data Understanding](#4-phase-2--data-understanding)
5. [Phase 3 — Data Preparation](#5-phase-3--data-preparation)
6. [Phase 4 — Modeling](#6-phase-4--modeling)
7. [Phase 5 — Evaluation](#7-phase-5--evaluation)
8. [Phase 6 — Deployment](#8-phase-6--deployment)
9. [Beyond CRISP-DM — Phases 7 and 8](#9-beyond-crisp-dm--phases-7-and-8)
10. [The Complete Mapping Table](#10-the-complete-mapping-table)
11. [The Iteration Argument](#11-the-iteration-argument)
12. [Weakest Point Per Phase](#12-weakest-point-per-phase)
13. [How to Present the Mapping](#13-how-to-present-the-mapping)
14. [Likely Panel Questions and Good Answers](#14-likely-panel-questions-and-good-answers)

---

## 1. What CRISP-DM Is

**CRISP-DM** — the Cross-Industry Standard Process for Data Mining — is a
six-phase methodology for data-science projects. It is deliberately iterative:
you are expected to loop back, not march forward once.

```
        ┌──────────────────────┐
        │ 1. BUSINESS          │
        │    UNDERSTANDING     │◄──────────────┐
        └──────────┬───────────┘               │
                   │ ◄─────────────┐           │
                   ▼               │           │
        ┌──────────────────────┐   │           │
        │ 2. DATA              │───┘           │
        │    UNDERSTANDING     │               │
        └──────────┬───────────┘               │
                   ▼                           │
        ┌──────────────────────┐               │
        │ 3. DATA PREPARATION  │◄────┐         │
        └──────────┬───────────┘     │         │
                   ▼                 │         │
        ┌──────────────────────┐     │         │
        │ 4. MODELING          │─────┘         │
        └──────────┬───────────┘               │
                   ▼                           │
        ┌──────────────────────┐               │
        │ 5. EVALUATION        │───────────────┘
        └──────────┬───────────┘
                   ▼
        ┌──────────────────────┐
        │ 6. DEPLOYMENT        │
        └──────────────────────┘
```

**Why this matters for your defense.** Most theses claim CRISP-DM in a
methodology chapter and never mention it again. PestDSS is unusual: the
methodology is **navigable**. Each phase has a dedicated, working admin module
you can open in front of the panel.

That is your single strongest methodological talking point:

> *"The methodology is not documented in a chapter — it is a menu."*

---

## 2. The Two Numbering Systems — Read This First

**This is the one place where you could contradict yourself in front of a panel.
Learn the distinction now.**

The project uses **two different phase numberings**, and they are not the same.

### System A — CRISP-DM's six standard phases

Business Understanding · Data Understanding · Data Preparation · Modeling ·
Evaluation · Deployment.

### System B — the project's own development roadmap (`PROJECT_ROADMAP.md`)

Eight development phases plus a `1b`:

| Roadmap phase | Title | Is it a CRISP-DM phase? |
|---|---|---|
| **1** | Foundation & Business Understanding | ✅ Yes — CRISP-DM 1 (and the core DSS = CRISP-DM 6) |
| **1b** | Authentication, RBAC & Administration Suite | ❌ No — software engineering |
| **2** | Data Understanding (EDA) | ✅ Yes — CRISP-DM 2 |
| **3** | Data Preparation & Feature Engineering | ✅ Yes — CRISP-DM 3 |
| **4** | Modeling & Model Understanding | ✅ Yes — CRISP-DM 4 |
| **5** | Evaluation & Prediction Intelligence | ✅ Yes — CRISP-DM 5 |
| **6** | Research Validation & Reporting | ⚠️ Partly — a validation/reporting layer over phases 2–5 |
| **7** | System Excellence & Deployment Readiness | ❌ No — engineering release readiness |
| **8** | UX Refinement & Design System | ❌ No — presentation |

### The honest statement to make

> *"The roadmap numbers are development milestones, not CRISP-DM phases. Roadmap
> phases 2 through 5 map one-to-one onto CRISP-DM's Data Understanding,
> Preparation, Modeling and Evaluation. Business Understanding and Deployment
> live in roadmap Phase 1 — Deployment is the running DSS itself. Roadmap phases
> 1b, 6, 7 and 8 are additions beyond CRISP-DM: authentication, a research
> reporting layer, engineering readiness, and a design system."*

**The trap to avoid.** The roadmap says *"CRISP-DM cycle complete"* after
Phase 6. A sharp panelist may ask *"where is Deployment, then?"* The answer is
below in §8 — Deployment is the DSS itself, and `src/predict.py` declares it in
its own docstring.

---

## 3. Phase 1 — Business Understanding

### What CRISP-DM asks for

Determine the business objectives, assess the situation, define data-mining
goals, and produce a project plan.

### What the project delivers

| CRISP-DM task | Delivered as |
|---|---|
| Business objectives | The research title and problem statement, defined in code |
| Situation assessment | The data-scarcity finding: only **6 digitised official records** exist |
| Data-mining goals | Predict the pest/disease class **and** the outbreak severity from weather, month and growth stage |
| Project plan | `PROJECT_ROADMAP.md` — 8 phases, all marked complete |

### Where it lives in code

```python
# app/research_analysis.py
RESEARCH_TITLE = ('Predictive Modeling for Pest and Crop Disease Outbreaks Using '
                  'Data Science: A Localized Study in Balanga City, Bataan')
SYSTEM_VERSION = '6.0'
STUDY_AREA     = 'Balanga City, Bataan, Philippines'
```

```python
# app/system_health.py — the problem statement
'Digitised local pest/disease outbreak records for Balanga City are scarce and
 scattered, making timely, data-driven crop-protection decisions difficult for
 the Municipal Agriculture Office.'
```

### Where to show it in the UI

| Page | What it demonstrates |
|---|---|
| `/about` | Thesis Information, System Architecture, the Input–Process–Output model |
| `/` (Home) | System Capabilities and the CRISP-DM diagram |
| **Research Validation §10** | The Thesis Defense Summary's *Research objective* item |
| **System Excellence §9** | Thesis Defense Mode, carrying the problem statement |

### The evidence a panel can verify

- `data/raw/Pest-and-Disease-Data_Balanga-City-Bataan.csv` — **6 rows**. This is
  the situation assessment, on disk.
- `OUTBREAK_RECORDS` in `app/routes.py` — the four real record sets with action
  thresholds (Stem Borer at 2 insects/m², Rice Bug at 3–4/m², Fruit Borer at 6
  larvae/plant, Mango Hoppers at 51 per flower panicle). These are the
  **operational decision rules the office already uses**, which is what makes the
  business objective concrete.

### How to explain it

> *"The business problem is not 'predict pests.' It is that the Municipal
> Agriculture Office has six digitised outbreak records total, so it cannot decide
> when and where to send extension officers on evidence. The data-mining goal
> follows from that: predict both the class and the severity from variables the
> office can actually observe — month, weather and crop growth stage."*

---

## 4. Phase 2 — Data Understanding

### What CRISP-DM asks for

Collect initial data, describe it, explore it, and verify its quality.

### What the project delivers

| CRISP-DM task | Delivered as | Where |
|---|---|---|
| Collect initial data | 4 managed datasets + real NASA POWER weather + PAGASA normals | Dataset Management |
| Describe data | Profile, coverage, column dictionary | **Dataset Intelligence** (10 sections) |
| Explore data | Distributions, correlations, outliers, seasonality, class balance | **Data Understanding / EDA** (14 sections) |
| Verify data quality | 4 computed quality scores + leakage screening | Both modules |

### Two modules, two different questions

| Module | Question it answers |
|---|---|
| **Dataset Intelligence** | *"Is this data legal and complete?"* — completeness, validity, consistency, uniqueness |
| **Data Understanding (EDA)** | *"Is this data useful, and is anything suspicious?"* — distributions, correlations, leakage |

### The four quality scores — all computed, never asserted

| Score | Formula |
|---|---|
| **Completeness** | 1 − blank cells in required columns ÷ expected cells |
| **Validity** | share of rows passing **the same rules the import validator enforces** |
| **Consistency** | share of categorical/temporal cells matching the canonical vocabularies |
| **Uniqueness** | 1 − exact duplicate rows ÷ total rows |

**Current: 100 % validity across all three crop tables** — because every row was
written *through* that validator.

### The 14 EDA sections

Dataset Overview · Descriptive Statistics · Missing Value Analysis · Duplicate
Analysis · Data Distribution · Correlation Analysis · Outlier Analysis · Class
Distribution · Seasonal Analysis · Crop-Specific Analysis · Feature Relationships
· **Data Leakage Screening** · Dataset Insights · **Research Limitations**

### ⭐ The section that wins this phase

**§12 Data Leakage Screening.** It always emits this structural note:

> *"In the synthetic generator severity is the latent cause and Area_Affected is
> its downstream effect, so the two are related by construction. Area_Affected is
> NOT used as a model input (it only anchors severity thresholds during Prepare),
> which avoids leakage into the trained models."*

**Open this section before a panelist asks about it.** It converts the strongest
possible attack on your data into a demonstration of methodological rigour.

### Also in this phase

| Artifact | Note |
|---|---|
| `eda.py` → 12 PNG charts + `EDA_REPORT.md` | The static, script-generated EDA. Two facilities exist deliberately: interactive (live) and static (versioned). |
| §14 Research Limitations | Auto-generated from live data, not hardcoded prose |

### How to explain it

> *"Data Understanding is split into two modules because it asks two different
> questions. Dataset Intelligence measures quality — four scores computed from the
> file, using the same validator that guards imports, which is why validity is
> 100 %. EDA explores the data statistically and screens for leakage. Both
> recompute live from the file on disk, cached by its SHA-256 hash, so the numbers
> can never go stale."*

---

## 5. Phase 3 — Data Preparation

### What CRISP-DM asks for

Select data, clean it, construct new data (derived attributes), integrate data,
and format it.

### What the project delivers

| CRISP-DM task | Delivered as | Where |
|---|---|---|
| Select data | Feature Selection & Exclusion (§9) — 10 features chosen, `Area_Affected` explicitly excluded | Data Preparation |
| Clean data | The 12-stage `prepare_import()` pipeline with rejected-row reports | Dataset Management (executes) + Data Preparation (explains) |
| Construct data | The Feature Engineering Registry (§8) — 4 derived features with their real formulas | Data Preparation |
| Integrate data | `data_preprocessing.py` merges pest records with weather | ML Management → `preprocess` |
| Format data | `feature_engineering.py` produces the final training table | ML Management → `features` |

### The 4 engineered features, with real formulas

The Data Preparation module imports these from `src/feature_engineering.py` —
they are **not re-typed** in the UI:

| Feature | Formula | Agronomic rationale (from the source docstring) |
|---|---|---|
| `temp_range` | `tempmax − tempmin` | Large daily swings stress crops, raising fungal vulnerability |
| `humidity_risk` | `<70 → 0`, `70–84 → 1`, `≥85 → 2` | Fungal/bacterial diseases thrive above ~80 % |
| `season` | `Jun–Nov → 1 (Wet)`, else `0 (Dry)` | Bataan climate pattern |
| `growth_stage_enc` | ordinal per crop | Heading and Flowering are the highest-risk stages |

Plus six raw inputs — `Month`, `temp`, `tempmax`, `tempmin`, `humidity`,
`rainfall` — giving **10 features total**, identical for all three crops.

### ⭐ §10 Target Variable Construction — the tautology answer

`feature_engineering.add_severity()` implements two modes:

| Mode | Behaviour | Status |
|---|---|---|
| **Causal** | The generator produces `severity` as a **latent cause**; `Area_Affected` is its downstream **effect**. Passed through as-is. | **In use** |
| **Legacy quantile** | Severity derived from the 33rd/66th percentiles of `Area_Affected` | Fallback only |

**Memorise this sentence:**

> *"The old approach was tautological — it defined severity by binning the very
> quantity severity was supposed to explain. The causal generator ended that:
> severity is now the cause, and area is the effect."*

An audit record of the method is written to `models/severity_thresholds.pkl`
either way.

### §13 Readiness Assessment — 8 checks

| Check | Threshold |
|---|---|
| Schema matches contract | exact columns, exact order |
| Output file readable | parses |
| Minimum usable rows | ≥ 100 (`MIN_TRAIN_ROWS`) |
| Target available | `severity` present |
| More than one target class | ≥ 2 distinct values |
| All training features present | every feature in `ML_FEATURES_OF` |
| **Leakage-safe feature set** | `Area_Affected` **not** in the features |
| Prepared fingerprint current | active model matches the file on disk |

**Current: averaging 92 % across the three crop tables.**

The score note is explicit: *"passed ÷ applicable checks — every underlying check
is shown above."* No opaque composite.

### §11 Encoding & Scaling — an honest non-answer

The module states plainly that **no scaling is applied**, because tree-based
models split on thresholds and are scale-invariant. Claiming a
standardisation step that does not exist would be a fabrication; saying "none,
and here is why" is stronger.

### How to explain it

> *"Data Preparation is a read-only module that explains the existing pipeline
> rather than adding a second one. Its formulas are imported from the actual
> feature-engineering module, so the page cannot describe a transform the model
> does not use. The two sections that matter most are the Feature Engineering
> Registry, which shows the four derived features and why each exists, and Target
> Variable Construction, which explains why severity is a generated causal label
> rather than a rebinning of area affected."*

---

## 6. Phase 4 — Modeling

> **See also:** [Part 15 — Machine-Learning Integration](15_Machine_Learning_Integration.md)
> documents this phase end to end — training (§3.1), evaluation (§3.2), and the evidence
> behind the algorithm choice (§3.3), including why the Decision Tree was kept for rice pest
> classification despite the Random Forest scoring higher on the held-out split.

### What CRISP-DM asks for

Select a modeling technique, generate a test design, build the model, and assess
the model.

### What the project delivers

| CRISP-DM task | Delivered as |
|---|---|
| Select modeling technique | **§2 Why This Algorithm?** — a written rationale per track |
| Generate test design | **§3 Training Configuration** — 80/20 stratified split, `random_state=42`, 5-fold `StratifiedKFold` |
| Build model | **ML Management** — a real subprocess run with a live console |
| Assess model | **§5–§10** — importance, confusion matrix, performance, cross-validation, overfitting, comparison |

### The two techniques and their written justifications

**Decision Tree for Rice:**

> *"A single Decision Tree was chosen for Rice because the Rice table is small and
> the thesis prioritises an interpretable, fully auditable decision path a
> Municipal Agriculture Office can inspect and defend."*

**Random Forest for Mango and Eggplant:**

> *"A Random Forest was chosen for Mango and Eggplant because their tables are
> larger and multi-class, and the ensemble of bootstrapped trees gives more
> stable, better-calibrated probabilities than a single tree, while
> class_weight='balanced' respects the natural class imbalance."*

This is CRISP-DM's *"Select modeling technique"* task delivered **as a live UI
section**, not a paragraph in a document.

### Test design (§3)

| | Rice | Crops |
|---|---|---|
| Split | 80 / 20 stratified, `random_state=42` | identical |
| Cross-validation | 5-fold `StratifiedKFold(shuffle=True, random_state=42)` | identical |
| Hyperparameters | `max_depth` 6 (pest) / 5 (severity), `min_samples_split=4`, `min_samples_leaf=2` | `n_estimators=300`, `max_features='sqrt'`, `class_weight='balanced'` |
| Calibration | none | `CalibratedClassifierCV(sigmoid, cv=5)` |

**Reproducibility note.** Every random seed is fixed at 42, so a retrain on the
same data reproduces the same model. This is CRISP-DM's reproducibility
requirement, verifiable by simply re-running the task.

### Model assessment — the current numbers

*As verified during the July 29, 2026 system audit.*

| Model | Accuracy | CV mean |
|---|---|---|
| Rice pest (**Decision Tree**, 6 classes) | 59.5 % | 57.5 % ± 1.0 % |
| Rice severity (**Random Forest**, 3 classes) | 68.2 % | 65.5 % ± 1.8 % |
| Mango pest (RF, 5 classes) | 97.6 % | 97.1 % |
| Mango severity (RF) | 99.4 % | 97.1 % |
| Eggplant pest (RF, 5 classes) | 98.4 % | 97.9 % |
| Eggplant severity (RF) | 94.3 % | 95.6 % |

### ⭐ §9 Overfitting Analysis — the honest limitation

The pipeline does not record training accuracy, so a true train-vs-test gap is
impossible. Rather than fabricate one, the module uses a **CV-vs-test proxy** and
discloses it:

> *"Training accuracy is not recorded by the pipeline, so this uses a
> cross-validation-vs-test proxy rather than a train-vs-test gap."*

**This is what CRISP-DM's "assess model" task should look like:** an honest
statement of what can and cannot be measured.

### §10 Model Comparison — a real experiment

For Rice, `models/model_comparison.json` holds a genuine head-to-head between a
Decision Tree, a balanced Decision Tree and a Random Forest, backed by **seven
figures** in `comparison_output/`. That is CRISP-DM's *"assess model"* comparison
task, executed and preserved.

For the crops, the module states honestly that no head-to-head is stored, and
shows the **calibration improvement** instead (log-loss and Brier before/after).

### How to explain it

> *"Modeling is split between doing and understanding. ML Management does it —
> real subprocess, real log, output verification, automatic versioning. Model
> Understanding explains it — sixteen read-only sections covering why the
> algorithm was chosen, how it was configured, how it performs per class, and
> where it is weak. Nothing in Model Understanding trains or even loads a model;
> it reads the metric reports the pipeline already produced."*

---

## 7. Phase 5 — Evaluation

### What CRISP-DM asks for

Evaluate results **against the business objectives**, review the process, and
determine the next steps.

### The important distinction to state out loud

| Phase | Question |
|---|---|
| **Phase 4 assessment** | *"Is the model technically good?"* — accuracy, F1, confusion matrix |
| **Phase 5 evaluation** | *"Does it meet the business objective?"* — is the output actually usable in the field? |

Many students conflate these. Saying it aloud signals that you understand the
methodology.

### What the project delivers

| CRISP-DM task | Delivered as |
|---|---|
| Evaluate results | **Prediction Intelligence** — 10 sections per stored prediction |
| Review process | **Research Validation §5 Reproducibility** and §3 Experiment History |
| Determine next steps | **§7 Limitations** and *Future work* in the Thesis Defense Summary |

### The 10 Prediction Intelligence sections

Prediction Summary · Prediction Explanation · Feature Contribution · Prediction
Confidence · **Similar Historical Records** · **Decision Support** · Prediction
Reliability · Prediction Lineage · Research Notes · Export

### Why this is genuinely Phase 5, not more of Phase 4

The module answers *"can a farmer act on this?"* rather than *"is the F1 high?"*
Its **Decision Support** section reuses the project's own curated agronomic
advice, and its **Confidence** section explicitly separates model probability
from real-world accuracy:

> *"Confidence is the model's own probability for the chosen class; it does not
> measure real-world accuracy, which is reported separately under Prediction
> Reliability."*

### ⭐ The explainability position — no fabricated SHAP

**§3 Feature Contribution** shows the model's *global* feature importance
alongside *this prediction's* actual inputs, and labels it precisely:

> *"Bars show the trained model's GLOBAL feature importance; the values beside
> them are this prediction's actual inputs. This is importance × context, not a
> per-prediction attribution."*

**The strong answer if challenged:**

> *"We did not implement SHAP or LIME, so we do not display one. Inventing an
> attribution method would be worse than admitting its absence. What we do provide
> is global importance in context, plus a genuine nearest-neighbour search over
> the training data with a disclosed agreement ratio."*

### §5 Similar Historical Records — a real evaluation technique

A normalised nearest-neighbour search over 7 features (each divided by its own
standard deviation, Euclidean distance, top 8), reporting a similarity percentage
and an **agreement ratio** — how many neighbours carry the same pest.

Disclosed honestly: *"Similarity is illustrative (the training data is partly
synthetic); it is not field-proven ground truth."*

### Research Validation — the composite

**§6 Research Validation** turns Phase 5 into six named checks:

| Check | Current | Fed by |
|---|---|---|
| Dataset validation | ✅ 100.0 % validity | Phase 2 |
| Preparation quality | ✅ 92 % readiness | Phase 3 |
| Model quality (CV) | ✅ 85.3 % average | Phase 4 |
| Prediction confidence | ✅ 84 predictions, 80.0 % average | Phase 5 |
| Model currency | ✅ all models match their datasets | Phase 4 |
| Local coverage | ✅ Balanga City, 3 crops, real weather | Phase 1 |

**Overall Readiness: 100 % (6/6) — "Validated — defence-ready."**

**The formula is stated on the page:** *"passed ÷ total checks; every underlying
check is shown."* No opaque composite score.

### How to explain it

> *"Phase 5 asks whether the results meet the business objective, not whether the
> metrics are high. Prediction Intelligence answers that per prediction — it
> explains why the model said what it said, finds the most similar historical
> records, and gives field-ready decision support. Research Validation aggregates
> it into six named checks and one readiness percentage, and every underlying
> check stays visible."*

---

## 8. Phase 6 — Deployment

> **See also:** [Part 15 §4](15_Machine_Learning_Integration.md#4-stages-1113-serialization-registration-and-deployment)
> documents what "deployment" concretely means in this system — serialization to `.pkl`,
> registration in the `model_versions` table, and the artifact path the predictor loads —
> together with the full table of what is currently deployed for each crop and target.

### What CRISP-DM asks for

Plan deployment, plan monitoring and maintenance, produce a final report, and
review the project.

### ⚠️ Where Deployment actually lives — the question you must be ready for

**Deployment is not an admin module. Deployment is the running DSS itself.**

The code declares it:

```python
# src/predict.py
"""
predict.py
----------
CRISP-DM Phase: Deployment / Inference
Responsibility: Accept raw user inputs, apply feature transforms,
run both trained models, and return a structured prediction result.
"""
```

```python
# src/predict_crops.py
"""
CRISP-DM Phase: Deployment / Inference  (multi-crop ML track)
"""
```

### What the project delivers

| CRISP-DM task | Delivered as |
|---|---|
| **Plan deployment** | The working Flask application — `/predict`, `/dashboard`, `/history`, `/analytics`, `/crop-intelligence` used by real staff accounts |
| **Plan monitoring & maintenance** | **System Excellence** — health, integrity, diagnostics, a Maintenance Center with known issues, pending work and technical debt |
| **Produce final report** | **14 export endpoints**, including `thesis_defense` and `release_report` |
| **Review project** | **§10 Final Release Checklist** — 9 checks → *RC1 — Ready for defence* |

### The deployment evidence

| Evidence | Value |
|---|---|
| Real usage | **113 predictions** recorded *(as verified during the July 29, 2026 system audit)* |
| Real accounts | 2 users with distinct roles |
| Real operations | **321 audit rows**, **13** archived model versions *(same audit date)* |
| Model versioning | Every deployed model archived with its dataset fingerprint |
| Rollback capability | Failed training restores the previous models automatically |
| Deployment readiness | 7/7 checks passed |
| Release verdict | **RC1 — Ready for defence (9/9)** |

### The monitoring gap — disclose it

The system states plainly that request latency is **not instrumented**
(`request_latency_note` in `system_health.py`, listed under *Pending*). That is
an honest gap in the *"plan monitoring"* task, and volunteering it is stronger
than being caught by it.

### How to explain it

> *"Deployment is not a report — it is the running system. `predict.py` and
> `predict_crops.py` declare CRISP-DM Deployment/Inference in their own
> docstrings, and there are 98 real predictions in the database made through two
> role-separated accounts. The monitoring-and-maintenance task is covered by
> System Excellence, which runs live health, integrity and diagnostic checks and
> maintains a register of known issues, pending work and technical debt. The final
> report task is covered by fourteen export endpoints. What we do not have is
> request-latency instrumentation, and the system says so."*

---

## 9. Beyond CRISP-DM — Phases 7 and 8

Two roadmap phases are **not** CRISP-DM phases. Present them as additions, never
as methodology.

### Roadmap Phase 7 — System Excellence & Deployment Readiness

Software-engineering release readiness. Ten sections; **strictly diagnostics-only**
— grep-verified for absence of `joblib.load`, `.predict`, `.fit` and `run_*`.

| Section | Current |
|---|---|
| Data Integrity | **24/24 passed** |
| System Diagnostics | **8/8 passed** |
| Deployment Readiness | **100 % (7/7)** |
| Final Release Checklist | **100 % (9/9) — RC1 Ready for defence** |

**Position it as:** *"CRISP-DM tells you whether the science is sound. Phase 7
tells you whether the software is shippable. Both matter for a system that a
municipal office is meant to actually use."*

### Roadmap Phase 8 — UX Refinement & Design System

Presentation only, explicitly: *"No route/model/data/RBAC change."*

- A design-token layer appended to `style.css` (neutrals, status pairs, type
  scale, spacing, radii) that *"formalize values already in use, so nothing shifts
  visually"*
- `templates/partials/ui.html` — 7 shared Jinja macros
- `static/js/ui_common.js` — collapse memory, chart resizing, tooltips
- Progressive disclosure across the six CRISP-DM modules (~3 sections open by
  default) plus a *"what to do next"* strip on each
- A WCAG 2.4.7 keyboard focus ring on every interactive element

**Position it as:** *"A decision-support system that a Municipal Agriculture
Office cannot read is not decision support. Phase 8 was a usability pass, and it
changed no route, model or dataset."*

---

## 10. The Complete Mapping Table

### Every page → its phase

| Page / route | CRISP-DM phase | Role |
|---|---|---|
| `/about`, `/` | 1 — Business Understanding | Objectives, architecture, IPO model |
| `/admin/datasets` | 2 — Data Understanding | Collect data (also executes Preparation) |
| `/admin/dataset-intelligence` | **2 — Data Understanding** | Describe + verify quality |
| `/admin/eda` | **2 — Data Understanding** | Explore data |
| `/admin/data-preparation` | **3 — Data Preparation** | Select, clean, construct, format |
| `/admin/ml` | **4 — Modeling** | Build the model |
| `/admin/model-understanding` | **4 — Modeling** | Select technique, test design, assess |
| `/admin/prediction-intelligence` | **5 — Evaluation** | Evaluate results vs. objectives |
| `/admin/research-validation` | 5 → 6 bridge | Review process, produce final report |
| `/predict`, `/dashboard`, `/history` | **6 — Deployment** | The deployed DSS |
| `/analytics`, `/crop-intelligence` | 6 — Deployment | Deployed descriptive/forecast layer |
| `/admin/system-excellence` | 6 + beyond | Monitoring, maintenance, release |
| `/admin/users`, `/admin/backups`, `/admin/audit` | — | Operations (roadmap 1b) |

### Every script → its phase

| Module | Declared phase (from its own docstring) |
|---|---|
| `src/data_preprocessing.py` | *"Data Understanding & Data Preparation"* |
| `src/feature_engineering.py` | *"Data Preparation"* |
| `src/train_model.py` | *"Modeling"* |
| `src/train_crop_rf.py` | *"Modeling + Evaluation"* |
| `src/evaluate_model.py` | *"Evaluation"* |
| `src/predict.py` | *"Deployment / Inference"* |
| `src/predict_crops.py` | *"Deployment / Inference (multi-crop ML track)"* |
| `app/eda_analysis.py` | *"CRISP-DM Data Understanding"* |
| `app/data_preparation_analysis.py` | *"CRISP-DM Phase 3"* |
| `app/model_analysis.py` | *"CRISP-DM Phase 4: Modeling"* |
| `app/prediction_analysis.py` | *"CRISP-DM Phase 5: Evaluation"* |
| `app/research_analysis.py` | *"CRISP-DM Phase 6"* |
| `app/system_health.py` | *"Phase 7, RC1"* (engineering) |

**These declarations are in the source files.** If a panelist doubts the mapping,
open the file and read the docstring.

### The one-page summary

```
 PHASE 1  Business Understanding  →  /about · Home · Research Validation §10
 PHASE 2  Data Understanding      →  Dataset Intelligence (10) · EDA (14)
 PHASE 3  Data Preparation        →  Data Preparation (16)
 PHASE 4  Modeling                →  ML Management + Model Understanding (16)
 PHASE 5  Evaluation              →  Prediction Intelligence (10) · Research Validation (10)
 PHASE 6  Deployment              →  THE DSS ITSELF + System Excellence (10)
 ─────────────────────────────────────────────────────────────────────────
 BEYOND   Engineering readiness   →  System Excellence  (roadmap Phase 7)
 BEYOND   UX & design system      →  Design tokens, macros  (roadmap Phase 8)
```

**76 read-only analysis sections across six modules.**

---

## 11. The Iteration Argument

CRISP-DM is a **cycle**, not a line. A panel may test whether you understand
that. The system supports iteration structurally, and you can prove it.

### The loops the system actually implements

| Loop | Mechanism | Evidence |
|---|---|---|
| **Data Understanding → Data Preparation → back** | A failed readiness check sends you back to Dataset Management | §13 shows which check failed |
| **Data Preparation → Modeling → back** | A dataset change flips status to `Ready to Retrain` | The SHA-256 fingerprint mismatch |
| **Modeling → Evaluation → back to Modeling** | Poor Prediction Intelligence results justify a retrain | Version history preserves both models |
| **Evaluation → Business Understanding** | Limitations feed *Future work* | Research Validation §7 and §10 |
| **Deployment → Data Understanding** | Real predictions accumulate as new evidence | 98 rows in `predictions` |

### The proof that iteration happened

`model_versions` holds **13 archived versions** across two tracks. That is not a
single forward march — it is the loop, executed ten times, with each iteration
preserved and its dataset fingerprint recorded.

**Say this:**

> *"CRISP-DM is iterative, and the version table proves we iterated. Ten archived
> model versions, each with the fingerprint of the dataset it was trained from. If
> a change made things worse, the previous version is still on disk with its
> metrics, so the loop is reversible as well as repeatable."*

---

## 12. Weakest Point Per Phase

Know these before the panel finds them. For each, the honest answer follows.

| Phase | Weakest point | Honest answer |
|---|---|---|
| **1 Business** | No formal signed requirements document from the office | *"The business objective was derived from the office's own outbreak records and their published action thresholds, which are in the system. A formal requirements engagement was out of scope."* |
| **2 Data Understanding** | Only 6 real records; most rows are synthetic | *"That scarcity IS the finding. The augmentation is documented per row with provenance columns, generated over real NASA POWER weather, and disclosed on every page."* |
| **3 Data Preparation** | Severity is a generated label, not a recorded field outcome | *"Correct, and the system says so. It is a causal latent variable, which is why we abandoned the earlier quantile binning of Area_Affected — that was tautological."* |
| **4 Modeling** | Crop accuracy of ~98 % measures fidelity to expert rules, not field truth | *"`train_crop_rf.py` states that in its own report note. The forests distil documented rules over real weather. Rice, which is not rule-distilled, scores 57 % — and that difference is the honest signal."* |
| **5 Evaluation** | No field validation of any prediction | *"None. Nothing has been confirmed against a real outbreak. That is stated in the limitations and is the primary future work item."* |
| **6 Deployment** | Single-machine, no latency instrumentation, no CSRF tokens | *"All three are disclosed in the Maintenance Center or the technical-debt register. The system is a defence-ready release candidate, not a hardened production deployment."* |

**The pattern to notice:** every weakness is already documented *inside the
system*. Your job is to reach it before the panel does.

---

## 13. How to Present the Mapping

### The 45-second opening

> *"The methodology is CRISP-DM, and rather than describing it in a chapter, we
> made each phase a working module. Data Understanding is two modules — Dataset
> Intelligence for quality and EDA for exploration. Data Preparation is one module
> that explains the pipeline using formulas imported from the actual feature
> engineering code. Modeling is split between ML Management, which trains, and
> Model Understanding, which explains. Evaluation is Prediction Intelligence plus
> Research Validation. And Deployment is the DSS itself — 98 real predictions
> through role-separated accounts. Seventy-six read-only analysis sections in
> total."*

### The demonstration order

Follow the phases, not the menu:

1. **`/about`** — Phase 1, the objective
2. **Dataset Intelligence** — Phase 2, quality (100 % validity)
3. **EDA §12** — Phase 2, leakage screening (read the structural note aloud)
4. **Data Preparation §8 and §13** — Phase 3, formulas and readiness
5. **Model Understanding §2 and §9** — Phase 4, rationale and the honest overfitting proxy
6. **Prediction Intelligence §3 and §5** — Phase 5, explanation and neighbours
7. **Research Validation §6 and §10** — the composite and the defense summary
8. **System Excellence §10** — RC1, 9/9

Eight stops, one per phase plus two closers.

### The sentence to end on

> *"Every phase is inspectable, every number is recomputed from the file on disk,
> and every limitation is stated by the system before I state it."*

---

## 14. Likely Panel Questions and Good Answers

**Q: "Why CRISP-DM and not KDD or SEMMA?"**
> CRISP-DM is explicitly iterative and it includes Business Understanding and
> Deployment as first-class phases. Both mattered here: the business problem
> shaped the data-mining goal, since only six digitised records existed; and the
> deliverable is a running system for a municipal office, not a notebook. SEMMA
> starts at Sample and stops at Assess, which would have omitted the two phases
> that carried the most weight in this project.

**Q: "Show me where Data Understanding actually happened."**
> Two modules. Dataset Intelligence computes four quality scores — completeness,
> validity, consistency and uniqueness — using the same validator that guards
> imports, which is why validity reads 100 %. EDA computes fourteen sections live
> from the CSV, including leakage screening. Both are cached by the file's SHA-256
> hash, so the numbers cannot go stale. And there is a static counterpart —
> `eda.py` writes twelve charts and a Markdown report.

**Q: "Your roadmap says Phase 6 is Research Validation, but CRISP-DM's Phase 6 is
Deployment. Which is it?"**
> Two different numbering systems, and I should be clear about that. The roadmap
> numbers are development milestones. CRISP-DM Deployment is the running DSS
> itself — `predict.py` declares "CRISP-DM Phase: Deployment / Inference" in its
> own docstring, and there are 98 real predictions in the database. Research
> Validation is a reporting and validation layer over phases 2 through 5, and
> System Excellence covers CRISP-DM's monitoring-and-maintenance task. Roadmap
> phases 1b, 7 and 8 are additions beyond the methodology.

**Q: "Did you actually iterate, or did you just build it once?"**
> The `model_versions` table has ten archived versions across two tracks, each
> recorded with the dataset fingerprint it was trained from. The most recent Rice
> version was trained on 2026-07-22 immediately after a dataset replacement, and
> the previous version is still on disk with its metrics. The loop is not only
> repeatable, it is reversible.

**Q: "Which phase is your weakest?"**
> Evaluation, and specifically that no prediction has ever been validated against
> a real field outcome. The metrics tell you the model is internally consistent
> with its training distribution; they cannot tell you it is right about Balanga.
> That is stated in the Research Limitations section and it is the first item in
> Future Work.

**Q: "How do I know the modules really implement the phases and are not just
labelled that way?"**
> Three ways. First, the phase declaration is in each source file's docstring —
> open `app/model_analysis.py` and the first line says "CRISP-DM Phase 4:
> Modeling." Second, each module performs the phase's actual tasks: Data
> Preparation imports the real feature formulas from `feature_engineering.py`
> rather than restating them, so it cannot describe a transform the model does not
> use. Third, the numbers are computed live from the files on disk and cached by
> content hash — change a CSV and the module changes with it.

**Q: "Where is the Business Understanding evidence?"**
> Three artifacts. The problem statement is in `system_health.py`. The research
> title and study area are constants in `research_analysis.py`. And the situation
> assessment is on disk: the official records file has six rows, which is the
> entire justification for the hybrid dataset design. The office's own action
> thresholds — two stem borers per square metre, fifty-one hoppers per flower
> panicle — are in the system as well, which is what makes the objective
> operational rather than abstract.

**Q: "Is Phase 7 part of CRISP-DM?"**
> No, and I would not claim it is. CRISP-DM ends at Deployment. Phase 7 is
> software-engineering release readiness — health checks, integrity checks,
> diagnostics, a maintenance register and a release checklist. I include it
> because a decision-support system that a municipal office cannot operate
> reliably has not really been deployed, whatever the methodology says.

---

## Part 8 Checklist

Confirm you can state, without notes:

- [ ] CRISP-DM's six phases, in order
- [ ] The difference between the roadmap numbering and CRISP-DM numbering
- [ ] Where Deployment lives, and which file declares it
- [ ] Which two modules cover Data Understanding, and the different question each answers
- [ ] The four engineered features and their formulas
- [ ] The causal-vs-quantile severity distinction, in one sentence
- [ ] Why the Rice and crop algorithms differ, with both written rationales
- [ ] Why Phase 5 evaluation differs from Phase 4 assessment
- [ ] Why there is no SHAP, and what is shown instead
- [ ] The six research-validation checks and the current 100 %
- [ ] The proof that iteration happened
- [ ] The weakest point of every phase, with its honest answer
- [ ] The 8-stop demonstration order

---

*Part 8 of 13 — PestDSS Developer Training Guide*
*Next: `09_Thesis_Defense_Guide.md` — the full defense playbook: what to say,
what to show, in what order, and how to handle pressure.*
