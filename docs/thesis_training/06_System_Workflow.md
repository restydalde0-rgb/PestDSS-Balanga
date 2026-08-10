# Part 6 — The Complete System Workflow

> **PestDSS Developer Training Guide — Part 6 of 13**
> The full lifecycle from a CSV upload to a research report, with **every
> transition explained**: what triggers it, what state changes, what carries
> forward, and what happens when it fails. Verified against the running
> application on **2026-07-23**.

---

## Table of Contents

1. [The Three Lifecycles](#1-the-three-lifecycles)
2. [The Master Workflow Diagram](#2-the-master-workflow-diagram)
3. [Stage-by-Stage Walkthrough](#3-stage-by-stage-walkthrough)
4. [The Two State Machines](#4-the-two-state-machines)
5. [A Complete Worked Example](#5-a-complete-worked-example)
6. [How State Propagates](#6-how-state-propagates)
7. [Failure Paths](#7-failure-paths)
8. [The Audit Trail Through a Full Cycle](#8-the-audit-trail-through-a-full-cycle)
9. [Operational Cadence](#9-operational-cadence)
10. [The Minimal Path](#10-the-minimal-path)
11. [Thesis Defense Notes](#11-thesis-defense-notes)

---

## 1. The Three Lifecycles

PestDSS contains three distinct lifecycles that intersect but run at different
speeds.

### Lifecycle A — The Data & Model Lifecycle (rare, administrator-driven)

Runs when new field records arrive, or when a correction is needed. Might happen
a handful of times per season.

```
CSV upload → validate → prepare → inspect → retrain → verify → version
```

### Lifecycle B — The Prediction Lifecycle (frequent, any user)

Runs every time someone needs a field decision. Could be many times a day.

```
enter conditions → model infers → advice attached → row saved → visible everywhere
```

### Lifecycle C — The Research Lifecycle (periodic, administrator-driven)

Runs when the system must be explained or defended.

```
explain the data → explain the model → explain a prediction → validate → release
```

### How they intersect

```
   LIFECYCLE A  (data & model)
   ┌───────────────────────────────────────────┐
   │  dataset → training → versioned model     │
   └───────────────────┬───────────────────────┘
                       │ the model is the input to…
                       ▼
   LIFECYCLE B  (prediction)                      ┌──────────────────────┐
   ┌───────────────────────────────────────┐      │  predictions.db      │
   │  inputs → model → result → saved row  │─────►│  grows over time     │
   └───────────────────┬───────────────────┘      └──────────┬───────────┘
                       │                                     │
                       │ both feed…                          │
                       ▼                                     ▼
   LIFECYCLE C  (research)
   ┌──────────────────────────────────────────────────────────────────┐
   │  Dataset Intelligence · EDA · Data Preparation                   │
   │  Model Understanding · Prediction Intelligence                   │
   │  → Research Validation → System Excellence → exportable reports  │
   └──────────────────────────────────────────────────────────────────┘
```

**The key insight:** Lifecycle C reads the outputs of A and B but never writes to
them. That is why nine of the thirteen admin pages are read-only.

---

## 2. The Master Workflow Diagram

```
  ┌────────────────────────────────────────────────────────────────────────┐
  │  0. LOGIN                                          audit: Login        │
  └───────────────────────────────┬────────────────────────────────────────┘
                                  ▼
  ┌────────────────────────────────────────────────────────────────────────┐
  │  1. BACKUP            POST /admin/backups/create                       │
  │     predictions_backup_<stamp>.db                   audit: Database Backup│
  └───────────────────────────────┬────────────────────────────────────────┘
                                  ▼
  ┌────────────────────────────────────────────────────────────────────────┐
  │  2. UPLOAD            POST /admin/datasets/<key>/import                │
  │     ├─ parse ─────────► unreadable?  → DatasetError, file untouched   │
  │     ├─ schema check ──► mismatch?    → 'Validation Failed', untouched │
  │     ├─ clean + validate rows                                          │
  │     ├─ write rejected-rows CSV                                        │
  │     ├─ 0 valid rows?  → abort, untouched                              │
  │     ├─ BACKUP the current file → backups/datasets/<key>/              │
  │     ├─ PREPARE (re-derive engineered columns)                         │
  │     ├─ ATOMIC WRITE                                                   │
  │     ├─ VERIFY → fail? → RESTORE + raise                               │
  │     └─ invalidate caches, write state + fingerprint                   │
  │                                                     audit: CSV Import  │
  │     ►►► STATE CHANGE: dataset status → "Ready to Retrain"             │
  └───────────────────────────────┬────────────────────────────────────────┘
                                  ▼
  ┌────────────────────────────────────────────────────────────────────────┐
  │  3. DATASET INTELLIGENCE      GET /admin/datasets/<key>/profile        │
  │     completeness · validity · consistency · uniqueness                 │
  │     ►►► GATE: validity should be ~100 %; fix and re-upload if not      │
  └───────────────────────────────┬────────────────────────────────────────┘
                                  ▼
  ┌────────────────────────────────────────────────────────────────────────┐
  │  4. DATA UNDERSTANDING (EDA)  GET /admin/eda/<key>/data                │
  │     14 sections · §12 leakage screening · §14 limitations              │
  │     ►►► GATE: no unexplained leakage warning                           │
  └───────────────────────────────┬────────────────────────────────────────┘
                                  ▼
  ┌────────────────────────────────────────────────────────────────────────┐
  │  5. DATA PREPARATION          GET /admin/data-preparation/<key>/data   │
  │     16 sections · §13 Readiness Assessment (8 checks)                  │
  │     ►►► GATE: readiness must pass, especially "leakage-safe features"  │
  └───────────────────────────────┬────────────────────────────────────────┘
                                  ▼
  ┌────────────────────────────────────────────────────────────────────────┐
  │  6. TRAINING          POST /admin/ml/run/<train_rice|train_crops>      │
  │     lock → log file → rollback snapshot → output backup                │
  │     → subprocess → exit code → VERIFY OUTPUTS                          │
  │     → success: archive version + record fingerprints                   │
  │     → failure: rollback previous models                                │
  │                        audit: ML Task Start + ML Task Finish           │
  │     ►►► STATE CHANGE: dataset → "Current"; model → "Active"            │
  └───────────────────────────────┬────────────────────────────────────────┘
                                  ▼
  ┌────────────────────────────────────────────────────────────────────────┐
  │  7. MODEL UNDERSTANDING       GET /admin/model-understanding/<track>/data│
  │     16 sections · §7 performance · §9 overfitting · §10 comparison     │
  │     ►►► GATE: metrics acceptable and explainable                       │
  └───────────────────────────────┬────────────────────────────────────────┘
                                  ▼
  ┌────────────────────────────────────────────────────────────────────────┐
  │  8. PREDICTION                POST /predict            (any user)      │
  │     validate → model → advice → OOD → taxonomy → SAVE ROW              │
  │     ►►► STATE CHANGE: predictions.db grows by 1                        │
  └───────────────────────────────┬────────────────────────────────────────┘
                                  ▼
  ┌────────────────────────────────────────────────────────────────────────┐
  │  9. PREDICTION INTELLIGENCE   GET /admin/prediction-intelligence/<id>/data│
  │     10 sections · explanation · contribution · neighbours · reliability│
  └───────────────────────────────┬────────────────────────────────────────┘
                                  ▼
  ┌────────────────────────────────────────────────────────────────────────┐
  │ 10. RESEARCH VALIDATION       GET /admin/research-validation/data      │
  │     aggregates steps 3–9 · 6 checks → overall readiness %             │
  └───────────────────────────────┬────────────────────────────────────────┘
                                  ▼
  ┌────────────────────────────────────────────────────────────────────────┐
  │ 11. REPORTS           14 export endpoints (Markdown / CSV)             │
  │                                       audit: <X> Report Export         │
  └───────────────────────────────┬────────────────────────────────────────┘
                                  ▼
  ┌────────────────────────────────────────────────────────────────────────┐
  │ 12. SYSTEM EXCELLENCE         GET /admin/system-excellence/data        │
  │     integrity 24/24 · diagnostics 8/8 · release checklist 9/9 → RC1    │
  └───────────────────────────────┬────────────────────────────────────────┘
                                  ▼
  ┌────────────────────────────────────────────────────────────────────────┐
  │ 13. AUDIT LOG                 GET /admin/audit                         │
  │     every step above appears here, in order, with status               │
  └────────────────────────────────────────────────────────────────────────┘
```
✻ Brewed for 6m 11s/

---

## 3. Stage-by-Stage Walkthrough

Each stage below is presented as: **what triggers it · what it does · what
changes · what carries forward · why the next stage follows.**

---

### Stage 0 → 1 · Login to Backup

| | Detail |
|---|---|
| **Trigger** | An administrator signs in and intends to change data |
| **What happens** | `POST /admin/backups/create` → `sqlite3.Connection.backup()` writes a consistent snapshot |
| **State change** | A new file in `backups/database/`; one `audit_log` row |
| **Carries forward** | A recovery point covering predictions, users, audit and versions |
| **Why the transition** | The remaining stages modify files and models. This is the only cheap, complete undo. |

**The transition rule.** Nothing forces you to take a backup — it is a
discipline, not a gate. But every subsequent stage has its *own* narrower
backup (dataset backups, ML run backups, rollback snapshots), so this step
covers the one thing they do not: the database.

---

### Stage 1 → 2 · Backup to Upload

| | Detail |
|---|---|
| **Trigger** | New field records arrive, or a correction is needed |
| **Entry point** | Dataset Management → **Import Dataset** |
| **What happens** | The 12-stage `prepare_import()` pipeline (Part 5 §8) |
| **State change** | The CSV is replaced · a dataset backup is written · a rejected-rows CSV may be written · the state JSON is updated · **dataset status becomes `Ready to Retrain`** |
| **Carries forward** | A new SHA-256 fingerprint, which no longer matches the one the active model recorded |
| **Why the transition** | Nothing downstream can be trusted until the file is known-valid and internally consistent |

**The three exit doors of this stage:**

| Exit | Condition | File state |
|---|---|---|
| **Rejected at parse** | Not readable as CSV | Untouched |
| **Rejected at schema** | Column names or order differ | Untouched, status `Validation Failed` |
| **Rejected at validation** | Zero rows survive | Untouched, status `Validation Failed` |
| **Partial success** | Some rows rejected | Replaced with the valid rows; a rejected-rows report is downloadable |
| **Full success** | All rows valid | Replaced; status `Ready to Retrain` |

**The critical property.** *There is no exit that leaves a half-written file.*
Verification runs after the write, and failure restores the backup.

---

### Stage 2 → 3 · Upload to Dataset Intelligence

| | Detail |
|---|---|
| **Trigger** | The import succeeded (fully or partially) |
| **Entry point** | The card's **View Dataset Intelligence** button (`?dataset=<key>`) |
| **What happens** | `dataset_profile.get_profile(key)` computes four quality scores plus coverage, statistics and the column dictionary |
| **State change** | **None** — read-only |
| **Carries forward** | A pass/fail judgement about whether the data is fit to train on |
| **Why the transition** | The import told you *what was rejected*. This tells you *what the surviving data looks like*. |

**The gate.** Validity should be at or near 100 %. If it is not, the correct move
is to go **back** to Dataset Management and fix the source, not forward to
training.

**Why validity is normally 100 %.** Every row in the file was written *through*
the same validator that computes this score. A number below 100 % means the file
was modified outside the application.

---

### Stage 3 → 4 · Dataset Intelligence to EDA

| | Detail |
|---|---|
| **Trigger** | Quality scores are acceptable |
| **Entry point** | Administration → Data Understanding (EDA) |
| **What happens** | `eda_analysis.get_eda(key)` computes 14 sections live from the CSV |
| **State change** | **None** — read-only |
| **Carries forward** | Statistical understanding: distributions, class balance, correlations, outliers, seasonality, **leakage screening**, limitations |
| **Why the transition** | Quality means "the values are legal." EDA answers "are the values *useful*, and is anything suspicious?" |

**The gate — §12 Data Leakage Screening.** Any feature correlating with
`severity` above the threshold is flagged. The structural note about
`Area_Affected` is emitted every time, whether or not a threshold is crossed.

**Do not skip this stage before a defense.** It is where the tautology question is
pre-answered.

---

### Stage 4 → 5 · EDA to Data Preparation

| | Detail |
|---|---|
| **Trigger** | No unexplained leakage warning; distributions understood |
| **Entry point** | Administration → Data Preparation |
| **What happens** | `data_preparation_analysis.get_preparation(key)` computes 16 sections, importing the **real formulas** from `src/feature_engineering.py` |
| **State change** | **None** — read-only |
| **Carries forward** | A formal **Readiness Assessment** (8 checks) that decides whether training is justified |
| **Why the transition** | EDA describes the data as it is. Preparation describes the data **as the model will see it** — after every engineered column is derived. |

**The gate — §13 Readiness Assessment:**

| Check | Must be |
|---|---|
| Schema matches contract | Passed |
| Output file readable | Passed |
| Minimum usable rows (≥ 100) | Passed |
| Target available | Passed |
| More than one target class | Passed |
| All training features present | Passed |
| **Leakage-safe feature set** | **Passed** |
| Prepared fingerprint current | Warning is expected here — the dataset changed since training. **That warning is precisely why you proceed to Stage 6.** |

---

### Stage 5 → 6 · Data Preparation to Training

| | Detail |
|---|---|
| **Trigger** | Readiness passes; the fingerprint check warns that the model is stale |
| **Entry point** | ML Management → **Retrain now** (the button turns orange automatically) |
| **What happens** | The 12-step `mlops.start_task()` sequence |
| **State change** | Models replaced · a new `model_versions` row (previous set `active = 0`) · two `audit_log` rows · **dataset status returns to `Current`** · **model status returns to `Active`** |
| **Carries forward** | New metric JSONs, a new version label, and newly recorded dataset fingerprints |
| **Why the transition** | This is the only step that makes a dataset change affect real predictions |

**The transition is explicit, never automatic.** The Dataset Management advisory
banner states it:

> *"Changes to training datasets do not affect the deployed models until the
> corresponding model is retrained from ML Management. Analytics pages refresh
> immediately."*

That sentence encodes the whole design: **descriptive pages update instantly;
predictive behaviour changes only on a deliberate retrain.**

**What makes the transition safe:**

```
before: rollback snapshot + output backup taken
during: real subprocess, real log, one job at a time
after:  every expected output must exist AND have mtime >= run start
        ↳ pass → archive the version, record fingerprints
        ↳ fail → restore previous models, mark 'Training Failed'
```

---

### Stage 6 → 7 · Training to Model Understanding

| | Detail |
|---|---|
| **Trigger** | The run reported Success and archived a version |
| **Entry point** | ML Management header → **Model Understanding**, or the nav |
| **What happens** | `model_analysis.get_model_understanding(track)` reads the freshly-written metric reports |
| **State change** | **None** — read-only |
| **Carries forward** | A judgement about whether the new model is acceptable and explainable |
| **Why the transition** | Training tells you it finished. This tells you whether the result is any good, and whether you can defend it. |

**The gate.** Compare against the previous version (§11 Model Version History
shows both). Ask:

- Did accuracy move in the expected direction?
- Does §9 Overfitting Analysis still read *Healthy generalisation*?
- Did any class disappear from the confusion matrix?
- Do the feature importances still make agronomic sense?

**Cache note.** This page invalidates automatically — its signature includes the
active version label and the model-file modification times, both of which just
changed.

---

### Stage 7 → 8 · Model Understanding to Prediction

| | Detail |
|---|---|
| **Trigger** | The model is accepted |
| **Entry point** | `/predict` (any user, not just administrators) |
| **What happens** | The prediction pipeline (Part 5 §10) |
| **State change** | **One row inserted into `predictions`** |
| **Carries forward** | A stored prediction with all nine inputs, both outputs, one confidence and the username |
| **Why the transition** | The model only has value once it produces a decision |

**The cache handoff.** The freshly trained `.pkl` files are on disk, but
`predict_crops._CACHE` may still hold the *old* objects in memory. This is why
`mlops._clear_prediction_caches()` runs at the end of every ML task — without it,
the first predictions after a retrain would silently use the previous model.

---

### Stage 8 → 9 · Prediction to Prediction Intelligence

| | Detail |
|---|---|
| **Trigger** | A prediction exists that needs explaining |
| **Entry point** | Administration → Prediction Intelligence → select from the searchable list |
| **What happens** | `prediction_analysis.get_prediction_intelligence(pid)` composes 10 sections from the stored row, the project's own generator functions, the stored importances, and a nearest-neighbour search |
| **State change** | **None** — the model is never re-run |
| **Carries forward** | A defensible answer to *"why did it say that?"* |
| **Why the transition** | A prediction without an explanation is not decision support |

**The critical property of this transition.** The prediction row is
**immutable**. Nothing in this stage can change what was predicted — the module
explains a historical fact, it does not recompute one.

---

### Stage 9 → 10 · Prediction Intelligence to Research Validation

| | Detail |
|---|---|
| **Trigger** | The data, model and predictions have each been examined |
| **Entry point** | Administration → Research Validation & Reporting |
| **What happens** | `research_analysis.get_research_report()` calls the Stage 3, 5 and 7 engines and composes their outputs into 6 validation checks |
| **State change** | **None** |
| **Carries forward** | One overall readiness percentage backed by six individually-visible checks |
| **Why the transition** | The panel needs a single view, but a single *opaque* score would be indefensible. This gives one number **and** shows every component. |

**How each earlier stage feeds a check:**

| Check | Fed by |
|---|---|
| Dataset validation | Stage 3 — `dataset_profile` validity, averaged across the three crop tables |
| Preparation quality | Stage 5 — `data_preparation_analysis` readiness score, averaged |
| Model quality (CV) | Stage 7 — `model_analysis` cross-validation means, averaged |
| Prediction confidence | Stage 8 — the average `confidence` column in `predictions` |
| Model currency | Stage 6 — `mlops.model_status()` for both tracks |
| Local coverage | Static — scope statement |

---

### Stage 10 → 11 · Research Validation to Reports

| | Detail |
|---|---|
| **Trigger** | Validation passes and you need artifacts to submit |
| **Entry point** | §9 Research Reports → seven export buttons |
| **What happens** | `research_analysis.export_report(kind)` renders the already-computed payload as Markdown or CSV |
| **State change** | One `audit_log` row per export (`Research Report Export`) |
| **Carries forward** | Files you can attach to the thesis |
| **Why the transition** | The screen is ephemeral; the report is submittable |

**No model is re-run to produce a report.** The `kind` is validated against a
whitelist tuple before any work is done; an unknown kind returns 404 immediately.

---

### Stage 11 → 12 · Reports to System Excellence

| | Detail |
|---|---|
| **Trigger** | The research layer is complete |
| **Entry point** | Administration → System Excellence & Readiness |
| **What happens** | `system_health.get_system_report()` runs live file, database and configuration diagnostics, then reuses the Stage 3–10 engines |
| **State change** | **None** |
| **Carries forward** | A release verdict: **RC1 — Ready for defence** at 9/9 |
| **Why the transition** | Research validity and *engineering* readiness are different questions. This answers the second. |

**Live results:** Data Integrity **24/24** · Diagnostics **8/8** · Deployment
**7/7** · Release Checklist **9/9** · storage **302.1 MB**.

---

### Stage 12 → 13 · System Excellence to Audit Log

| | Detail |
|---|---|
| **Trigger** | Any time proof is needed that a step actually occurred |
| **Entry point** | Administration → Audit Log |
| **What happens** | Filtered, paginated read of `audit_log` |
| **State change** | **None** |
| **Carries forward** | Evidence |
| **Why the transition** | Every stage above wrote to this table. It is the only place where the whole cycle is visible in chronological order. |

---

## 4. The Two State Machines

### 4.1 Dataset status

Computed by `datasets.dataset_status(key)`.

```
                 ┌──────────────────────────────────┐
                 │                                  │
                 ▼                                  │
        ┌─────────────────┐                         │
   ┌───►│    Current      │◄────────────────────────┤
   │    └────────┬────────┘                         │
   │             │  edit row / import / delete row  │
   │             ▼                                  │
   │    ┌─────────────────────┐                     │
   │    │ Ready to Retrain    │                     │
   │    └────────┬────────────┘                     │
   │             │  successful training              │
   │             └──────────────────────────────────┘
   │
   │    ┌─────────────────────┐
   └────│ Validation Failed   │◄──── bad import (schema or 0 valid rows)
        └─────────────────────┘
              │  successful import
              └──► Ready to Retrain

   weather dataset only:
        Current ──► Ready for Analytics  (any change; never triggers a retrain)
```

**The resolution order in code:**

```python
def dataset_status(key):
    if last_recorded_status == 'Validation Failed':
        return 'Validation Failed'          # 1. a failed import wins
    if key == 'weather':
        return last or 'Current'            # 2. weather has its own vocabulary
    matches = mlops.dataset_matches_model(key)
    if matches is True:   return 'Current'          # 3. fingerprints agree
    if matches is False:  return 'Ready to Retrain' # 4. proven mismatch
    return last or 'Current'                # 5. unknown → never cry wolf
```

**Case 5 matters.** When no fingerprint was ever recorded (a model trained before
the column existed), `dataset_matches_model` returns `None` and the system falls
back to the recorded edit state rather than falsely claiming a mismatch.

### 4.2 Model status

Computed by `mlops.model_status(track)`, in strict priority order:

```
1. Training           — a run for THIS track is currently in progress
2. Training Failed    — the last run for THIS track failed
3. Needs Retraining   — any source dataset is 'Ready to Retrain'
                        OR its fingerprint proves a mismatch
4. Active             — everything agrees
```

```
   ┌──────────┐   start run    ┌────────────┐   verify OK    ┌──────────┐
   │  Active  │───────────────►│  Training  │───────────────►│  Active  │
   └────┬─────┘                └──────┬─────┘                └──────────┘
        │                             │ verify FAIL / exit != 0
        │ dataset changed             ▼
        ▼                      ┌──────────────────┐
   ┌────────────────────┐      │ Training Failed  │
   │ Needs Retraining   │      └────────┬─────────┘
   └────────┬───────────┘               │ successful re-run
            │  start run                ▼
            └──────────────────────► Training → Active
```

### 4.3 How the two machines interact

| Dataset status | Model status | UI consequence |
|---|---|---|
| `Current` | `Active` | Green badges; button reads **Train / Re-run** |
| `Ready to Retrain` | `Needs Retraining` | Orange badges; button reads **Retrain now**; the dataset card shows an **Open ML Management** shortcut |
| any | `Training` | All run buttons disabled; the live console is visible |
| any | `Training Failed` | Red badge; previous models were restored |
| `Validation Failed` | unchanged | The dataset card shows the rejected-rows download |

---

## 5. A Complete Worked Example

This is the **actual history** recorded in the system, reconstructed from the
database and the state files. Use it as your demonstration narrative.

### The Rice retraining cycle of 2026-07-22

**16:25:35 — Backup taken automatically**
The import pipeline wrote `features_20260722_162535.csv` into
`backups/datasets/rice/` before touching anything.

**Import Dataset** — the most recent recorded import (2026-07-27 01:36)
A 2,153-row CSV was uploaded. The recorded summary:

```json
{
  "uploaded_rows": 2153,
  "valid_rows": 2153,
  "rows_corrected": 0,
  "duplicates_removed": 0,
  "rows_rejected": 0,
  "final_row_count": 2153,
  "columns": 21,
  "processing_seconds": 0.95,
  "committed": true,
  "backup": "features_20260727_013659.csv",
  "status": "Ready to Retrain"
}
```

**Read that summary carefully — it tells a story:**
- All 2,153 rows survived validation.
- **Zero rows needed cleaning** on this import — the file already matched the
  expected schema and types. (An earlier import of a smaller file did require
  cleaning on 162 rows; the validator reports whichever applies.)
- Zero duplicates, zero rejections.
- The whole pipeline took **0.95 seconds**.

**State change:** dataset status → `Ready to Retrain`; the Rice model status →
`Needs Retraining`.

**16:26:43 — Training**
`POST /admin/ml/run/train_rice` → `scripts/run_admin_task.py train_rice` →
`train_model.run_training()` then `evaluate_model.run_evaluation()`.

Audit rows written:

```
ML Task Start:  Train Rice Model (Decision Tree)   target=train_rice  Success
ML Task Finish: Train Rice Model (Decision Tree)   target=train_rice  Success
                details: archived as rice_v20260722_162643
```

Version row inserted:

```
id=10  track=rice  version_label=rice_v20260722_162643
       trained_by=admin  active=1
       dataset_fingerprint={"rice": "87b009d0630e12fd"}
```

The previous Rice version (`id=9`, `rice_v20260721_235150`, fingerprint
`1e85a81498a4f138`) was set `active = 0`.

**State change:** dataset status → `Current` (fingerprint now matches); model
status → `Active`.

**16:33:49 — Report exported**

```
Model Report Export   target=rice/summary   Success
```

### What the resulting model looks like

*As verified during the July 29, 2026 system audit.*

| Metric | Rice pest (6 classes, **Decision Tree**) | Rice severity (3 classes, **Random Forest**) |
|---|---|---|
| Accuracy | 59.50 % | 68.21 % |
| Precision | 58.61 % | 67.81 % |
| Recall | 59.50 % | 68.21 % |
| F1 | 57.48 % | 67.97 % |
| 5-fold CV | 57.51 % ± 0.98 % | 65.54 % ± 1.76 % |

Top feature importances:

- **Pest model:** `temp_range` **0.399** · `tempmax` 0.270 · `Month` 0.137 · `humidity` 0.049
- **Severity model:** `rainfall` **0.252** · `humidity` 0.141 · `growth_stage_enc` 0.120 · `temp_range` 0.085

### The one loose end this example leaves

`features.csv` now holds **2,153 rows**, but `merged_data.csv` — the output of the
*script* pipeline — still holds **467**. The dataset was replaced through the
admin UI, not regenerated from raw sources.

**Consequence:** running **ML Management → Run Feature Engineering** would
rebuild `features.csv` from `merged_data.csv` and revert it to 467 rows. The task
card carries an explicit warning about exactly this. **Do not press it during a
demonstration.**

---

## 6. How State Propagates

### 6.1 What updates immediately vs. what needs a retrain

| Change | Updates immediately | Needs a retrain |
|---|---|---|
| Dataset row edited | Analytics · Crop Intelligence · Dataset Intelligence · EDA · Data Preparation · Dashboard fallback charts | **Predictions** |
| Dataset imported | the same set | **Predictions** |
| Model retrained | Dashboard metrics · Model Understanding · ML Management · Research Validation · **Predictions** | — |
| New prediction | Dashboard · History · Analytics map · Prediction Intelligence · Research Validation count | — |
| User added/removed | User Management · nav badge · System Excellence counts | — |

**The banner that states the rule** (Dataset Management):

> *"Changes to training datasets do not affect the deployed models until the
> corresponding model is retrained from ML Management. Analytics pages refresh
> immediately."*

### 6.2 The cache propagation chain

```
Dataset mutation (import / add / edit / delete)
   │
   ├─► datasets._invalidate_caches()
   │      analytics._crop_records_cache    = None
   │      analytics._crop_provenance_cache = None
   │      analytics._weather_hum_cache     = None
   │      predict_crops._CACHE.clear()
   │
   └─► the file's SHA-256 changes
          └─► every fingerprint-keyed engine signature changes
                 └─► Dataset Intelligence, EDA, Data Preparation,
                     Prediction Intelligence, Research Validation
                     all recompute on next request

ML task completion
   │
   ├─► mlops._clear_prediction_caches()   (same four caches)
   │
   └─► the active version label changes
          └─► Model Understanding, Data Preparation,
              Prediction Intelligence, Research Validation recompute

New prediction
   │
   └─► the prediction count changes
          └─► Research Validation recomputes
```

**There is no manual cache-busting anywhere in the codebase.** The keys *are* the
content.

### 6.3 What each stage hands to the next

| From → To | The artifact that carries forward |
|---|---|
| Upload → Dataset Intelligence | the new CSV + its SHA-256 |
| Dataset Intelligence → EDA | a quality verdict |
| EDA → Data Preparation | a statistical understanding + leakage clearance |
| Data Preparation → Training | a readiness verdict + the stale-fingerprint warning |
| Training → Model Understanding | new `.pkl` files, new metric JSONs, a new version row |
| Model Understanding → Prediction | an accepted model |
| Prediction → Prediction Intelligence | an immutable `predictions` row |
| Prediction Intelligence → Research Validation | per-prediction reliability context |
| Research Validation → Reports | a composed payload |
| Reports → System Excellence | evidence files on disk |
| System Excellence → Audit Log | a release verdict |

---

## 7. Failure Paths

### 7.1 Import failures

| Failure | Detection point | Recovery | File state |
|---|---|---|---|
| Unreadable CSV | `pd.read_csv` raises | `DatasetError` flashed | **Untouched** |
| Wrong columns / order | `_schema_error()` | Named diff in the message; status `Validation Failed` | **Untouched** |
| All rows invalid | `final_row_count == 0` | Rejected-rows report offered | **Untouched** |
| Some rows invalid | per-row validation | Valid rows imported; report offered | Replaced with valid rows |
| Prepare raises | inside the lock | `_restore_active()` + `_restore_rice_artifacts()` | **Restored from backup** |
| Verification fails | `_verify_prepared()` | Same restore path | **Restored from backup** |
| Windows file lock | `os.replace` → `PermissionError` | 5 retries at 0.2 s, then a clear message | **Untouched** |

### 7.2 Training failures

| Failure | Detection | Recovery |
|---|---|---|
| Another job running | `_job['running']` | Request declined with the running job's name |
| Non-zero exit code | `proc.wait()` | Status `Failed`; log path in the detail |
| Missing expected output | `_verify_outputs()` | Status `Failed`; **models rolled back** |
| Output not rewritten (stale mtime) | `_verify_outputs()` | Same |
| Metrics JSON has no accuracy | task-specific verification | Same |
| Version archive fails | `_archive_version()` raises | *"trained OK but version archive failed: …"* — models are kept |
| Subprocess cannot start | `OSError` | Status `Failed`; non-training tasks restore from the pre-run backup |

**Two distinct recovery mechanisms:**

| Task type | Mechanism |
|---|---|
| Training tasks (`train_rice`, `train_crops`) | `models/versions/_rollback_<track>/` snapshot restored |
| Non-training tasks (`eda`, `preprocess`, `features`, `evaluate`) | `backups/ml_runs/<task>_<stamp>/` restored, preserving relative paths |

### 7.3 Prediction failures

| Failure | Behaviour |
|---|---|
| Validation error | Message shown; **nothing saved** |
| Rice models missing | *"Rice ML models not found. Please run run_pipeline.py first."* — no fallback exists for Rice |
| Crop models missing/corrupt | **Silent, tagged fallback** to `rule_based`; `model_backend='rule_fallback'`, `is_ml=False`, `fallback_reason=<exception>`; orange badge |
| Feature contract drift | The assertion raises inside the `try` → same tagged fallback |
| `training_ranges.json` missing | OOD check returns "not flagged"; prediction proceeds normally |
| Unknown pest in the taxonomy | Falls back to a neutral *"Pest / Disease"* label; the model output is still shown verbatim |

### 7.4 Restore failures

| Failure | Message | Database state |
|---|---|---|
| Not a SQLite file | *"Restore rejected: The uploaded file is not a SQLite database."* | Untouched |
| Corrupt | *"Restore rejected: Database failed integrity check: …"* | Untouched |
| Missing `predictions` table | *"Restore rejected: The database does not contain the required 'predictions' table."* | Untouched |
| `os.replace` fails | *"Restore failed: … The current database was not replaced."* | Untouched |
| Restored DB lacks your account | Succeeds; you are signed out and the default admin is reseeded | Replaced |

### 7.5 The universal failure principle

Every failure path in the system obeys the same rule:

> **Verify after writing; restore on failure; report the reason; never leave a
> half-written state.**

---

## 8. The Audit Trail Through a Full Cycle

A complete cycle produces this sequence in `audit_log`:

```
Login                                          admin    Success
Database Backup                                admin    Success   predictions_backup_….db
CSV Import                                     admin    Success   2153 imported, 0 cleaned,
                                                                  0 duplicates removed,
                                                                  0 rejected, backup=…,
                                                                  status=Ready to Retrain
ML Task Start: Train Rice Model (Decision Tree)   admin Success   train_rice
ML Task Finish: Train Rice Model (Decision Tree)  admin Success   archived as rice_v2026…
Model Report Export                            admin    Success   rice/summary
Research Report Export                         admin    Success   thesis_defense
System Report Export                           admin    Success   release_report
Logout                                         admin    Success
```

### What is and is not audited

| Audited | Not audited |
|---|---|
| Login (success **and** failure) · Logout | Page views |
| Every user-management action | JSON `/data` endpoint calls |
| Every dataset mutation, import, export | Reading Dataset Intelligence / EDA / etc. |
| Every backup, download, restore | `POST /api/predict` |
| Every ML task, start and finish | Individual predictions via `/predict` |
| Every report export | |

**Design note.** Predictions are not written to the audit log because they are
already a first-class table with their own timestamp and `predicted_by` column.
Duplicating them would be redundant.

**Failure note.** `log_action()` is wrapped in `try/except sqlite3.Error: pass` —
auditing must never break the action it audits.

---

## 9. Operational Cadence

### One-time (system setup)

1. `python wsgi.py` — `_init_db()` creates the schema and seeds `admin`
2. Log in and **change the default password immediately**
3. Create the staff accounts
4. Verify the datasets load and the models are Active
5. Take a baseline database backup

### Rare (when new field data arrives — a few times per season)

Backup → Upload → Dataset Intelligence → EDA → Data Preparation → Retrain →
Model Understanding

### Frequent (daily field use)

Log in → Predict → read the Dashboard / History → act

### Periodic (before a review or defense)

Research Validation → export the reports → System Excellence → check the Audit
Log

### Pre-defense checklist

- [ ] Take a database backup
- [ ] Fix the stale Known Issue in `app/system_health.py`
- [ ] Re-run the EDA task to refresh `EDA_REPORT.md` (467 → 2,153 rows)
- [ ] Decide what to do with the legacy `Corn` prediction row
- [ ] Optionally retrain the crops track once to clear *"no baseline yet"*
- [ ] Make 2–3 fresh predictions so the Dashboard and map have live data
- [ ] Export `thesis_defense` and `release_report`
- [ ] Confirm every status badge reads Current / Active

---

## 10. The Minimal Path

Not every situation needs the full 13-stage cycle.

### "I just want to make a prediction"

```
Login → Predict → read the result
```
Two steps. This is what a staff user does all day.

### "I corrected one wrong value"

```
Login → Dataset Management → View/Edit Records → edit → save
      → ML Management → Retrain now → Model Understanding (verify)
```
The single-row path takes a backup, validates, re-derives and marks
`Ready to Retrain` exactly like a bulk import.

### "I need to explain the system to someone"

```
Login → Research Validation → System Excellence
```
Two pages. Research Validation composes everything; System Excellence proves the
engineering is sound.

### "I need to explain one specific prediction"

```
Login → History (find it) → Prediction Intelligence (select it)
```

### "Something looks wrong"

```
Login → System Excellence (diagnostics) → Audit Log (what changed)
      → ML Management (version history)
```

---

## 11. Thesis Defense Notes

### 11.1 The lifecycle answer in 60 seconds

> *"There are three lifecycles. The data-and-model lifecycle runs rarely: upload,
> validate, prepare, inspect, retrain, verify, version. The prediction lifecycle
> runs constantly: enter conditions, the model infers, the row is saved. The
> research lifecycle runs when the system must be explained: it reads the outputs
> of the first two and composes them into a validation report. The critical rule
> connecting them is that a dataset change updates every descriptive page
> immediately, but changes predictions only after a deliberate retrain — the
> system states that in a banner and enforces it with SHA-256 fingerprints."*

### 11.2 Questions you will be asked

**Q: "Walk me through what happens when you upload new data."**
> Twelve stages. Parse, then a hard schema check that aborts without touching the
> file. Then per-row cleaning and validation, which writes a downloadable
> rejected-rows report with a reason and a spelling suggestion for each bad row.
> If zero rows survive, it aborts. Otherwise it backs up the current file,
> re-derives every engineered column using the actual feature-engineering module,
> writes atomically, then reopens the file and verifies the columns and row count.
> If verification fails it restores the backup and re-raises. Finally it
> invalidates the caches and records a new fingerprint, which flips the status to
> "Ready to Retrain."

**Q: "How does the system know the model is out of date?"**
> SHA-256 fingerprints. The dataset file is hashed; that hash is recorded into the
> `model_versions` table when the model is trained. The status badge is a live
> comparison. If they diverge the badge reads "Ready to Retrain" and the training
> button turns orange and changes its label to "Retrain now." When training
> succeeds, the new fingerprint is recorded and the badge returns to "Current."

**Q: "What if training fails halfway through?"**
> Three protections fire in order. Before the run, the model files are snapshotted
> and every output file the task might overwrite is backed up with its relative
> path preserved. During the run, the subprocess is isolated so a crash cannot
> take the web server down. After the run, success is only reported once every
> expected output is verified to exist and to have been rewritten by that run —
> exit code zero alone is never enough. On failure, the previous models are
> restored and the audit row records why.

**Q: "Why doesn't editing a dataset change predictions immediately?"**
> Because that would be dangerous. A model must be trained on a specific dataset,
> and a half-edited file should never silently alter field advice. So the design
> separates the two: descriptive pages refresh instantly because they read the
> file directly, while predictive behaviour changes only on a deliberate,
> audited, verified retrain. The Dataset Management page states this rule in a
> banner, and the fingerprint system enforces it.

**Q: "Can you show me that a training run actually happened?"**
> Four independent pieces of evidence. The audit log has a Start and a Finish row
> with a timestamp and the username. The `model_versions` table has the archived
> version label and the dataset fingerprint it was trained from. `logs/ml/` has
> the real subprocess log. And `models/versions/<label>/` has the physical copies
> of the model files.

**Q: "What is the shortest path from raw data to a prediction?"**
> Upload, retrain, predict — three actions. Everything between them is
> verification, and all of it is read-only. That is the point: the system makes
> the risky steps few and the inspection steps many.

### 11.3 The five transitions worth memorising

| # | Transition | The rule it encodes |
|---|---|---|
| 1 | Import → `Ready to Retrain` | A dataset change is recorded, not silently applied |
| 2 | `Ready to Retrain` → `Current` | Only a *verified* training run closes the loop |
| 3 | Training success → version archived | Every deployed model is reproducible and reversible |
| 4 | Prediction → immutable row | Explanations describe history; they never recompute it |
| 5 | Read-only stages between every write | Inspection is cheap and frequent; mutation is rare and guarded |

### 11.4 The whiteboard diagram

If asked to sketch the system, draw this:

```
   CSV ──► [validate] ──► features.csv ──► [train] ──► model.pkl
                              │                            │
                              │                            ▼
                              │                      [predict] ──► predictions.db
                              │                            │
                              ▼                            ▼
                   ┌──────────────────────────────────────────────┐
                   │  READ-ONLY ANALYSIS (9 pages, 0 writes)      │
                   │  quality · EDA · preparation · model ·       │
                   │  prediction · research · system health       │
                   └──────────────────────────────────────────────┘

   fingerprint(features.csv) ═══ recorded at train time ═══► status badge
```

Then say: *"Two write paths, nine read-only views, and one fingerprint that
proves they agree."*

---

## Part 6 Checklist

Confirm you can explain, without notes:

- [ ] The three lifecycles and how they intersect
- [ ] All 13 stages in order
- [ ] What triggers each transition and what state it changes
- [ ] The five exit doors of the import stage
- [ ] Both state machines and the priority order within each
- [ ] Why `dataset_matches_model` returning `None` is treated as *Current*
- [ ] The complete 2026-07-22 worked example, including the 162 cleaned rows
- [ ] What updates immediately vs. what needs a retrain, and why
- [ ] The full cache propagation chain
- [ ] Every failure path and its recovery mechanism
- [ ] The universal failure principle in one sentence
- [ ] What is audited and what deliberately is not
- [ ] The four minimal paths
- [ ] The whiteboard diagram

---

*Part 6 of 13 — PestDSS Developer Training Guide*
*Next: `07_Button_By_Button.md` — every interactive control in the system, the
route it calls, the function it runs, and exactly what changes.*
