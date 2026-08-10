# Part 9 — The Thesis Defense Guide

> **PestDSS Developer Training Guide — Part 9 of 13**
> The defense playbook: what to prepare, what to say, what to show, in what
> order, and how to recover when something goes wrong. All demo inputs and
> expected outputs below were **executed against the live models** on
> **2026-07-24** — they are real, not illustrative.
>
> *Part 10 is the question bank. This part is about delivery.*

---

## Table of Contents

1. [How to Use This Guide](#1-how-to-use-this-guide)
2. [Preparation Timeline](#2-preparation-timeline)
3. [The Numbers You Must Know Cold](#3-the-numbers-you-must-know-cold)
4. [The Opening Statement](#4-the-opening-statement)
5. [The Demonstration Script](#5-the-demonstration-script)
6. [Verified Demo Inputs and Expected Outputs](#6-verified-demo-inputs-and-expected-outputs)
7. [Presentation Tactics](#7-presentation-tactics)
8. [Vocabulary Discipline](#8-vocabulary-discipline)
9. [Handling Pressure](#9-handling-pressure)
10. [When Something Goes Wrong](#10-when-something-goes-wrong)
11. [What to Have Open](#11-what-to-have-open)
12. [The Closing Statement](#12-the-closing-statement)
13. [The One-Page Cue Card](#13-the-one-page-cue-card)
14. [Prototype / Dashboard Development — the eight slide questions](#14-prototype--dashboard-development--the-eight-slide-questions)

---

## 1. How to Use This Guide

Read it once a week before the defense. Read §3, §6 and §13 the morning of.

**The single most important principle in this document:**

> **Reach every weakness before the panel does.**

Your system already documents its own limitations — in the EDA limitations
section, the leakage note, the overfitting disclosure, the research-limitations
list and the maintenance register. A panelist who *discovers* a limitation has
found a flaw. A panelist who *hears you state it first* has found a researcher.

Nothing about this project needs to be defended by concealment. The honest
version is the stronger version.

---

## 2. Preparation Timeline

### One week before

| Task | Why |
|---|---|
| **Fix the stale Known Issue** in `app/system_health.py` | It still lists the `/analytics` 500 as open; that bug is fixed. A panelist opening System Excellence will see a defect that no longer exists. |
| **Re-run ML Management → Run Exploratory Data Analysis** | Refreshes `EDA_REPORT.md` from 467 rows to the current 2,153 |
| **Decide about the legacy `Corn` prediction row** | One row in `predictions` predates Corn's removal from `rule_based.py`; it will show in History |
| **Optionally retrain the crops track once** | Clears the *"no baseline yet"* fingerprint state on Mango and Eggplant |
| Read Parts 1, 5 and 8 of this guide end to end | Overview, architecture, methodology |
| Rehearse the demonstration script (§5) three times, timed | Muscle memory beats recall under pressure |

### One day before

- [ ] **Take a database backup** — `/admin/backups` → Create Backup. Two seconds.
- [ ] Verify every status badge reads **Current** / **Active**
- [ ] Run the full route check (below) and confirm everything returns 200
- [ ] Export `thesis_defense` and `release_report` and put the files on a USB stick
- [ ] Charge the laptop; test the projector cable
- [ ] Re-read §3 (the numbers) and §8 (vocabulary)

**The route check** — paste this into a terminal in the project folder:

```bash
python - <<'EOF'
import sys, warnings; warnings.filterwarnings('ignore'); sys.path.insert(0,'.')
from app import create_app
c = create_app().test_client()
c.post('/login', data={'username':'admin','password':'<configured admin password>'})
for u in ['/', '/predict', '/dashboard', '/analytics', '/crop-intelligence',
          '/history', '/about', '/admin/datasets', '/admin/dataset-intelligence',
          '/admin/eda', '/admin/data-preparation', '/admin/ml',
          '/admin/model-understanding', '/admin/prediction-intelligence',
          '/admin/research-validation', '/admin/system-excellence',
          '/admin/users', '/admin/backups', '/admin/audit']:
    print(c.get(u).status_code, u)
EOF
```

Every line must read `200`.

### One hour before

- [ ] Start the app: `python wsgi.py`
- [ ] Log in as `admin` in one browser window
- [ ] Log in as `staff1` in a **private/incognito** window (for the RBAC demo)
- [ ] Make **two fresh predictions** so the Dashboard and map show live data
- [ ] Pre-open the tabs listed in §11
- [ ] Read the one-page cue card (§13) once, then put it away

### Five minutes before

Breathe. You know this system better than anyone in the room. The numbers are in
§3; the opening is in §4.

---

## 3. The Numbers You Must Know Cold

If you remember nothing else, remember these.

### Datasets

| Dataset | Rows | Real anchors | Years |
|---|---|---|---|
| Rice | **2,153** | 2 | 2014–2026 |
| Mango | **836** | 5 | 2014–2024 |
| Eggplant | **613** | 4 | 2014–2024 |
| Official records file | **6 rows** | 6 | — |

### Models

*As verified during the July 29, 2026 system audit.*

| Model | Accuracy | Cross-validation |
|---|---|---|
| Rice pest (Decision Tree, 6 classes) | **59.5 %** | 57.5 % ± 1.0 % |
| Rice severity (**Random Forest**, 3 classes) | **68.2 %** | 65.5 % ± 1.8 % |
| Mango pest (Random Forest, 5 classes) | **97.6 %** | 97.1 % |
| Mango severity | **99.4 %** | 97.1 % |
| Eggplant pest (Random Forest, 5 classes) | **98.4 %** | 97.9 % |
| Eggplant severity | **94.3 %** | 95.6 % |

**Random baseline for Rice pest = 16.7 % (1 in 6).** 59.5 % is 3.6× that. Say so
if the number is challenged.

### System

*Counts below were verified during the July 29, 2026 system audit. They grow with
use — re-check them with the snippet in §2 before the defence.*

| Fact | Value |
|---|---|
| Predictions recorded | **113** (14 with `NULL` confidence, from rule fallback) |
| Audit rows | **321** |
| Archived model versions | **13** |
| Barangays (from GeoJSON) | **25** |
| Features per model | **10** (6 raw + 4 derived) |
| Total routes | **61** (47 admin) |
| Read-only analysis sections | **76** across 6 modules |
| Research readiness | **100 % (6/6)** |
| Release checklist | **100 % (9/9) — RC1 Ready for defence** |
| Data integrity | **24/24** |
| Diagnostics | **8/8** |

### Hyperparameters

| | Rice | Crops |
|---|---|---|
| Algorithm | **Decision Tree (pest) + Random Forest (severity)** | Random Forest (300 trees) |
| Depth | 6 (pest DT) / unlimited (severity RF, 300 trees) | unlimited |
| Class weighting | none (pest) / `balanced` (severity) | `balanced` |
| Calibration | none | sigmoid, `cv=5` |
| Split / seed | 80/20 stratified, `random_state=42` | identical |

### The four derived features

| Feature | Formula |
|---|---|
| `temp_range` | `tempmax − tempmin` |
| `humidity_risk` | `<70 → 0`, `70–84 → 1`, `≥85 → 2` |
| `season` | `Jun–Nov → 1 (Wet)`, else `0` |
| `growth_stage_enc` | ordinal per crop |

---

## 4. The Opening Statement

Deliver this in **90 seconds**, before any slide or screen. Practise it until it
is fluent, not memorised-sounding.

> *"Good morning. This is PestDSS — a decision-support system for the Balanga City
> Municipal Agriculture Office.*
>
> *The problem it solves is not 'predict pests.' It is that the office has six
> digitised outbreak records in total. Six. You cannot plan extension visits from
> six rows, so decisions about when and where to scout are made from memory rather
> than evidence.*
>
> *The system answers two questions from conditions a farmer can actually observe
> — month, weather and crop growth stage. Which pest or disease is most likely, and
> at what risk level. It covers Rice, Mango and Eggplant, and sixteen pest and
> disease classes.*
>
> *I want to be direct about the data, because it is the first thing you will ask.
> The weather is one hundred percent real — NASA POWER records for Balanga from
> 2014 to 2024. The outbreak anchors are real, from the Agriculture Office. But
> most of the training labels are documented synthetic augmentation generated over
> that real weather using published agronomic rules. That is a deliberate response
> to data scarcity, every row carries provenance columns saying which it is, and
> the system discloses it on every relevant page.*
>
> *The methodology is CRISP-DM. Rather than describing it in a chapter, each phase
> is a working module in the administration menu — seventy-six read-only analysis
> sections in total. I would like to show you the system rather than talk about
> it."*

### Why this opening works

| Move | Effect |
|---|---|
| Leads with the business problem, not the technology | Frames it as research, not a coding exercise |
| States "six records" early | The scarcity is the finding, not an embarrassment |
| **Volunteers the synthetic data before being asked** | Removes the panel's strongest opening attack |
| Names the methodology and immediately proves it | Converts a claim into a demonstration |
| Ends by offering the screen | Moves from monologue to evidence |

**Never open by apologising for the dataset.** State it as a design decision with
a documented rationale, because that is what it is.

---

## 5. The Demonstration Script

**Total: 12 minutes.** Every step below has been verified to work.

---

### Step 1 · RBAC — 45 seconds

**Do:** Switch to the incognito window logged in as `staff1`. Point at the
navigation bar.

**Say:**
> *"This is a staff account. Notice there is no Administration menu. That hiding
> is cosmetic — the real protection is a server-side guard on the blueprint. If I
> type an admin URL directly, I get a 403."*

**Do:** Type `/admin/datasets` in the address bar. It returns the 403 page.

**Then:** Switch back to the `admin` window.

---

### Step 2 · A prediction — 2 minutes

**Do:** Go to `/predict`. Enter the **Rice wet-season** case from §6.

**Say while the form is open:**
> *"Nine inputs. Six are environmental, and all six are entered manually — nothing
> is auto-filled from climate averages. The growth-stage list changes with the crop
> because each crop has its own phenology."*

**Do:** Press **Predict Outbreak**.

**Say, walking down the result:**
> *"Two model outputs. The risk level — High, at one hundred percent severity
> confidence. And the class — Brown Planthopper, at fifty percent pest confidence.
> The badge says 'Insect Pest'; that is a factual taxonomy label attached after the
> model decides, and it never influences the decision.*
>
> *Below that is the advice for this exact pest-and-severity combination, the
> PAGASA climate context for August, and the full probability breakdown — that is
> the model's own `predict_proba`, not a ranking I invented."*

**Point at the confidence numbers explicitly:**
> *"Fifty percent on a six-class problem is not low confidence — random would be
> sixteen point seven. And confidence is the model's probability for the class it
> chose. It is not an accuracy claim."*

---

### Step 3 · The out-of-distribution disclosure — 1 minute

**This is your best single moment. Do not skip it.**

**Do:** Predict again with the **OOD case** from §6 — the same August conditions
but humidity **40 %**.

**Say:**
> *"Humidity of forty percent in August is outside anything in the training data —
> the recorded range is forty-five to ninety-eight percent. Watch what the system
> does."*

**Do:** Point at the orange banner.

**Say:**
> *"It tells me the input is outside the training envelope and names the exact
> range. But read the last sentence: 'The prediction below is still produced by the
> machine-learning model.' The check is a reliability disclosure, not an override.
> It never changes the class, the severity or the confidence. A system that
> silently corrected the model here would be lying to the user."*

---

### Step 4 · Dataset Intelligence — 1 minute

**Do:** Administration → Dataset Intelligence.

**Say:**
> *"Four quality scores, all computed from the file on disk — completeness,
> validity, consistency, uniqueness. Validity is one hundred percent, and there is
> a reason: it is measured with the same validator that guards imports, so every
> row in the file was written through it. If this ever dropped below a hundred, it
> would mean the file was edited outside the application."*

---

### Step 5 · Leakage screening — 1 minute 30

**Do:** Administration → Data Understanding (EDA) → expand **§12 Data Leakage
Screening**.

**Say — read the structural note aloud, then explain it:**
> *"This is the section I most want you to see, because it answers the hardest
> question about my data before you ask it.*
>
> *In the generator, severity is the latent cause and area affected is its
> downstream effect. They are related by construction. So area affected is not used
> as a model input at all — it only anchors severity thresholds during preparation.*
>
> *An earlier version of this project defined severity by binning area affected
> into thirds. That was tautological: it defined severity using the very quantity
> severity was supposed to explain. The causal generator ended that."*

---

### Step 6 · Readiness — 45 seconds

**Do:** Administration → Data Preparation → **§13 Readiness Assessment**.

**Say:**
> *"Eight checks, including 'leakage-safe feature set' — which passes because area
> affected is not in the feature list. The score is simply passed over applicable,
> and every underlying check stays visible. No opaque composite."*

---

### Step 7 · Model Understanding — 2 minutes

**Do:** Administration → Model Understanding → Rice track.

**Say, at §2:**
> *"Why a Decision Tree for Rice: the table is small and interpretability was the
> priority — a Municipal Agriculture Office can read and audit a single decision
> path. Mango and Eggplant use three-hundred-tree calibrated Random Forests
> because their tables are larger, multi-class, and need stable probabilities."*

**Do:** Expand **§9 Overfitting Analysis**.

**Say:**
> *"This is the section I am proudest of, because of what it admits. The pipeline
> does not record training accuracy, so a true train-versus-test gap is impossible
> to compute. Rather than fabricate one, it uses a cross-validation-versus-test
> proxy and says so in writing. Being unable to measure something is a fact, not a
> flaw — pretending otherwise would be."*

**Do:** Switch to the Mango track and show §10 calibration numbers briefly.

---

### Step 8 · Prediction Intelligence — 1 minute 30

**Do:** Administration → Prediction Intelligence → select the prediction you made
in Step 2.

**Say, at §3:**
> *"We did not implement SHAP or LIME, so we do not display one. What you see is
> the model's global feature importance next to this prediction's actual inputs,
> and it is labelled exactly that — 'importance times context, not a per-prediction
> attribution.' Inventing an attribution method would be worse than admitting its
> absence."*

**Do:** Expand **§5 Similar Historical Records**.

**Say:**
> *"This is a real computation — a nearest-neighbour search over the training
> table with every feature normalised by its own standard deviation. It reports an
> agreement ratio: how many of the eight nearest records carry the same pest. And
> it is disclosed as illustrative, because the training data is partly synthetic."*

---

### Step 9 · Research Validation — 1 minute

**Do:** Administration → Research Validation → **§6**.

**Say:**
> *"Six checks — dataset validity, preparation readiness, model cross-validation,
> prediction confidence, model currency, and coverage. One hundred percent, six of
> six. The formula is printed on the page: passed over total, with every component
> shown. And notice the third check states its own caveat: Rice is a harder
> six-class problem, so the crop models score higher."*

**Do:** Scroll to **§10 Thesis Defense Summary**. Let them see it exists.

---

### Step 10 · System Excellence — 45 seconds

**Do:** Administration → System Excellence → **§10 Final Release Checklist**.

**Say:**
> *"Nine of nine — Release Candidate One, ready for defence. Above it: twenty-four
> of twenty-four integrity checks and eight of eight diagnostics. All of it is
> read-only — the module never loads or executes a model. And the maintenance
> register lists what is still pending, including that request latency is not
> instrumented."*

---

### Optional Step 11 · Audit trail — 30 seconds

Only if asked how you prove any of it happened.

**Do:** Administration → Audit Log.

**Say:**
> *"Two hundred and eighteen rows. Every login, including failures. Every dataset
> change, every training run with a start and finish, every report export. This is
> where I would prove that the version currently deployed was trained when I say it
> was, by whom, and from which dataset fingerprint."*

---

## 6. Verified Demo Inputs and Expected Outputs

**Executed against the live models.** These are the actual results — use them so
you know what to expect and are never surprised on screen.

### Case A — Rice, wet season *(use for Step 2)*

| Input | Value |
|---|---|
| Crop | Rice |
| Barangay | any (try Tenejero) |
| Month | August |
| Average temp | 28.0 |
| Max temp | 30.0 |
| Min temp | 26.0 |
| Humidity | 88 |
| Rainfall | 780 |
| Growth stage | Heading |

**Expected:** **Brown Planthopper** (50.0 % pest confidence) · **High** severity
(100.0 % confidence) · no OOD warning.

**Talking point:** August is Balanga's wettest month at ~780 mm per PAGASA, and
Brown Planthopper is exactly the wet-season class. The model's answer is
agronomically coherent.

---

### Case B — Rice, out-of-distribution *(use for Step 3)*

Identical to Case A, but **humidity = 40**.

**Expected:** **Brown Planthopper** (50.0 %) · **High** · **OOD warning fires** —
*"humidity (40.0 %; trained range 45.02–97.77 %)"*.

**Talking point:** the prediction is unchanged. Only a disclosure was added.

---

### Case C — Rice, dry season *(a good contrast case)*

| Input | Value |
|---|---|
| Month | January · temp 26.3 · max 29.2 · min 23.3 · humidity 73 · rainfall 9.2 · stage Tillering |

**Expected:** **Stem Borer** (100.0 %) · **Low** severity (69.2 %).

**Talking point:** the class flips from a wet-season hopper to the dry-season
borer, and severity drops. The seasonal signal is real, not decorative.

---

### Case D — Mango, dry-season flowering

| Input | Value |
|---|---|
| Month | January · temp 26.3 · max 29.2 · min 23.3 · humidity 70 · rainfall 9.2 · stage Flowering |

**Expected:** **Powdery Mildew** (94.9 %) · **High** severity (92.6 %).

**Talking point:** Powdery Mildew is a *dry*-season flowering disease — unlike
Anthracnose, it needs no free rain. The model separates two fungal diseases by
their moisture requirements.

---

### Case E — Eggplant, dry season

| Input | Value |
|---|---|
| Month | February · temp 26.7 · max 30.0 · min 23.5 · humidity 68 · rainfall 10.9 · stage Fruiting |

**Expected:** **Aphids** (53.5 %) · **Low** severity (88.6 %).

**Talking point:** Aphids occupy the warm-dry, low-humidity niche. Note the
honest asymmetry — 53.5 % class confidence but 88.6 % severity confidence. The
model is less sure *which* pest than *how bad*.

---

### Training envelopes (for OOD questions)

| Crop | temp | humidity | rainfall |
|---|---|---|---|
| Rice | 25.3 – 37.93 | 45.02 – 97.77 | 2.29 – 1323.66 |
| Mango | 23.02 – 37.93 | 47.8 – 97.19 | 1.58 – 1347.41 |
| Eggplant | 23.02 – 37.94 | 45.22 – 97.49 | 0.92 – 1342.3 |

---

## 7. Presentation Tactics

### Tactic 1 — Show, then explain

Click first, talk second. A panel that is reading the screen is not composing an
attack.

### Tactic 2 — Pre-empt every weakness

The sequence is always: **state the limitation → explain the reason → point at
where the system says it.**

> *"No prediction has been field-validated. Nothing here has been confirmed
> against a real outbreak. That is stated in Research Limitations, and it is the
> first item in Future Work."*

### Tactic 3 — Volunteer the lower number

Never let a panelist be the one to notice Rice scores 57 %. Say it yourself,
early, with the explanation attached:

> *"Rice scores fifty-seven percent, and that is the honest number. It is a
> six-class problem against a random baseline of sixteen point seven, using a
> single depth-limited tree chosen for interpretability. The crop models score
> ninety-eight — but those largely distil deterministic expert rules, so their
> accuracy measures fidelity to those rules, not field truth. The training script
> says exactly that in its own report."*

### Tactic 4 — Let the system answer

When a question is about methodology, open the page that answers it. Panelists
trust a running system more than a claim.

| Question about | Open |
|---|---|
| Data quality | Dataset Intelligence |
| Leakage | EDA §12 |
| Feature engineering | Data Preparation §8 |
| Algorithm choice | Model Understanding §2 |
| Overfitting | Model Understanding §9 |
| Explainability | Prediction Intelligence §3 |
| Validity overall | Research Validation §6 |
| Whether anything actually happened | Audit Log |

### Tactic 5 — Use the exact vocabulary

See §8. Precision signals mastery; loose language invites correction.

### Tactic 6 — Give the number, then the meaning

> *"Cross-validated sixty-one percent, plus or minus two point four — which means
> the fold-to-fold variance is small, so that number is stable rather than lucky."*

### Tactic 7 — When you don't know, say so, then bound it

> *"I don't know that offhand. What I can tell you is where it would be measured
> — the confusion matrix in Model Understanding section six — and I can open it
> now."*

Never guess a number. One fabricated figure costs more credibility than ten
honest gaps.

---

## 8. Vocabulary Discipline

The wrong word invites a correction you cannot recover from.

| ❌ Never say | ✅ Say instead | Why |
|---|---|---|
| "The data is real" | "The weather is real; the pest labels are documented synthetic augmentation" | Unqualified, it is false |
| "The system predicts outbreaks" | "The system predicts elevated risk from environmental conditions" | It has never been field-validated |
| "97 % accurate" (unqualified) | "97 % on a held-out split of a partly-synthetic distribution" | Context is the whole point |
| "It forecasts 2028 outbreaks" | "It demonstrates a forecasting capability on the available history" | Every module carries a demonstration-only note |
| "Predicted hectares" | "Projected monthly observation frequency — records per month" | The metric was deliberately changed |
| "Confidence means accuracy" | "Confidence is the model's probability for the class it chose" | The system states this distinction |
| "The model is explainable" | "The Decision Tree path is auditable; the forests report global importance" | Different claims for different models |
| "We use SHAP" | "We show global importance in context and label it as such" | You do not use SHAP |
| "Barangay-level prediction" | "Barangay is recorded and mapped; the records are not geo-tagged" | The model has no spatial input |
| "The system is deployed" | "It is a release candidate — RC1, defence-ready" | Honest positioning |
| "Phase 6 is Research Validation" | "Roadmap Phase 6. CRISP-DM Phase 6 is Deployment — the DSS itself" | Two numbering systems |
| "No limitations" | "Here are six, and the system lists them" | There is no such thing |

### Three phrases worth memorising verbatim

1. *"Real weather, real anchors, simulated pest labels."*
2. *"It is a reliability disclosure, not an override."*
3. *"Severity is the cause; area affected is the effect."*

---

## 9. Handling Pressure

### The four question types, and how to answer each

| Type | Example | Response pattern |
|---|---|---|
| **Factual** | "How many rows?" | Answer immediately with the number. No preamble. |
| **Methodological** | "Why a Decision Tree?" | Give the reason, then open the page that states it. |
| **Challenge** | "Your data is fake." | Agree with the true part, correct the imprecise part, show the disclosure. |
| **Hypothetical** | "What if you had more data?" | Answer concretely, tie it to a real system capability. |

### The challenge response, in three moves

**Move 1 — concede what is true.**
> *"You're right that most of the training rows are generated."*

**Move 2 — correct the imprecision.**
> *"The weather underneath them is real NASA POWER data for Balanga, 2014 to 2024,
> and the outbreak anchors are real Agriculture Office records."*

**Move 3 — show the disclosure.**
> *"And every row carries provenance columns marking which it is. Let me show you
> the composition on the Crop Intelligence page — it separates the two layers with
> source badges on each visualisation."*

Never argue. Concede, clarify, demonstrate.

### If a panelist is wrong

Do not contradict directly. Redirect to the evidence.

> *"That's a fair reading of the label. Let me open the section — the underlying
> figure is computed as follows…"*

### If you are interrupted mid-demo

Stop immediately and answer. Then:

> *"Shall I continue where I left off, or go straight to \<their topic\>?"*

Handing them the choice reads as confidence.

### If a question lands outside your knowledge

> *"That's outside what I measured. What I did measure is \<X\>, and the reason I
> stopped there was \<Y\>. If you'd like, I can show you where that would be
> instrumented."*

### The most dangerous question

> **"So is this actually useful to a real farmer?"**

Do not oversell. The honest answer is stronger:

> *"Not yet as a prescription — and the interface says so, in those words. What it
> is useful for today is prioritising scouting: which barangay, which crop, which
> month deserves attention first. That is a real decision the office makes with no
> evidence at present. Turning it into a prescription would require field
> validation, which is the first item in future work."*

---

## 10. When Something Goes Wrong

### The app will not start

```
python wsgi.py
```
If the port is busy, change it or kill the other process. If a module is missing:
```
pip install -r requirements.txt
```
**Fallback:** you have the exported `thesis_defense` and `release_report`
Markdown files on a USB stick. Present from those.

### A page returns 500

Do not debug live. Say:

> *"That's an error I'll note. The finding it was going to show is \<X\> — let me
> show you the same figure from \<other page\>."*

Almost every number appears in at least two places. Metrics are on both the
Dashboard and Model Understanding. Dataset composition is on Dataset
Intelligence, EDA and Research Validation.

### A prediction returns "Rice ML models not found"

The `.pkl` files are missing. Say:

> *"The Rice models aren't loaded in this session. Note that Mango and Eggplant
> would still work — they fall back to the rule-based expert system and tag the
> result so the runtime path stays auditable. Rice has no fallback by design: it
> returns an explicit error rather than pretending."*

Then demonstrate with Mango instead.

### The prediction shows "Rule Fallback"

Do not hide it — **it is a feature.**

> *"That orange badge means the model artifacts couldn't be loaded, so the system
> degraded to the rule-based expert system the forests were distilled from. The
> result carries `model_backend = rule_fallback` and the exception text, so the
> runtime path is always auditable. The system never silently returns nothing."*

### You accidentally press "Run Feature Engineering"

Stay calm. Say:

> *"That rebuilds the Rice training table from the merged source, which reverts it
> from 2,153 rows to 467 and marks the model as needing retraining. A dataset backup
> was taken automatically before it ran, so it is fully recoverable — but I won't
> restore it now to avoid using your time."*

Then move on. **Do not attempt a live recovery.**

### The demo numbers differ from §3

Someone retrained. Say:

> *"These figures are from a more recent training run than the ones in my
> document. The current values are on screen and in the version history — let me
> read them from there."*

Reading live numbers off the screen is always safe.

### You blank completely

Open **Research Validation §10 — Thesis Defense Summary**. It contains nine
pre-written answers: objective, methodology, dataset, machine learning, results,
validation, conclusions, limitations, future work.

> *"Let me pull up the system's own defense summary — it states this more
> precisely than I would from memory."*

That is not weakness. It is a system that documents itself.

---

## 11. What to Have Open

### Browser tabs, left to right

| # | Tab | Why |
|---|---|---|
| 1 | `/predict` | Your opening demo |
| 2 | `/dashboard` | Metrics at a glance |
| 3 | `/admin/eda` (scrolled to §12) | The leakage answer |
| 4 | `/admin/model-understanding` (Rice) | Algorithm + overfitting |
| 5 | `/admin/prediction-intelligence` | Explainability |
| 6 | `/admin/research-validation` | The 100 % composite |
| 7 | `/admin/system-excellence` | RC1 |
| 8 | Incognito: `staff1` logged in | The RBAC demo |

### Files on the USB stick

- `thesis_defense` export (Markdown)
- `release_report` export (Markdown)
- `EDA_REPORT.md`
- `MODEL_COMPARISON_REPORT.md`
- This training guide, Parts 9, 10 and 13

### On paper

The one-page cue card (§13). Nothing else — reading from notes reads as
uncertainty.

---

## 12. The Closing Statement

When invited to close, take **60 seconds**:

> *"To summarise what this system contributes.*
>
> *It is a localized decision-support system for Balanga City covering three crops
> and sixteen pest and disease classes, built on real NASA POWER weather with
> documented synthetic augmentation to overcome a genuine data-scarcity problem —
> six digitised records.*
>
> *Methodologically, every CRISP-DM phase is a working, inspectable module rather
> than a chapter. Seventy-six read-only analysis sections. Every figure is
> recomputed from the file on disk and cached by its content hash, so the numbers
> cannot go stale.*
>
> *Engineering-wise, dataset-to-model fingerprinting means the system can prove
> whether the deployed model still matches its data. Training is verified rather
> than trusted — exit code zero is never enough; every output must exist and have
> been rewritten by that run, or the whole run rolls back.*
>
> *And it is honest about what it cannot do. No prediction has been field
> validated. The forecasts are demonstrations. The crop accuracies measure fidelity
> to documented expert rules, not field truth. The system states each of those
> before a reader has to ask.*
>
> *What I would do next is straightforward: get real field records for the rare
> classes, add the agronomic variables we could not capture — soil, irrigation,
> cultivar — and validate predictions against actual outbreaks. Thank you."*

### Why this closing works

It restates the contribution, names the methodology proof, gives two engineering
differentiators, **volunteers the limitations**, and ends on concrete future work
rather than a plea.

---

## 13. The One-Page Cue Card

*Print this. Take only this.*

```
════════════════════════════════════════════════════════════════
  PestDSS — DEFENSE CUE CARD
════════════════════════════════════════════════════════════════

OPENING (90s)
  6 records → data scarcity → hybrid dataset
  "Real weather, real anchors, simulated pest labels"
  CRISP-DM = a menu, not a chapter · 76 sections

NUMBERS            (verified 29 Jul 2026 audit)
  Rice 2,153 · Mango 836 · Eggplant 613 · real file = 6 rows
  Rice pest 59.5 % DT  (CV 57.5 ± 1.0)  ← baseline 16.7 %
  Rice sev  68.2 % RF  (CV 65.5 ± 1.8)
  Mango 97.6 / 99.4    Eggplant 98.4 / 94.3
  113 predictions · 321 audit rows · 13 versions · 25 barangays
  10 features (6 raw + 4 derived) · 61 routes · RC1 9/9 · 6/6 100 %

DEMO (12 min)
  1  staff1 → no admin menu → /admin/datasets = 403      45s
  2  Predict: Rice Aug 28/30/26 hum 88 rain 780 Heading   2m
     → Brown Planthopper 50 % · High 100 %
  3  Same but hum 40 → OOD banner fires                   1m
     "reliability disclosure, NOT an override"
  4  Dataset Intelligence → 100 % validity                1m
  5  EDA §12 leakage → read the structural note        1m30
  6  Data Prep §13 readiness (8 checks)                  45s
  7  Model Understanding §2 why · §9 overfitting proxy    2m
  8  Prediction Intelligence §3 no-SHAP · §5 neighbours 1m30
  9  Research Validation §6 → 6/6 100 %                   1m
 10  System Excellence §10 → RC1 9/9                     45s

VOLUNTEER THESE FIRST
  • No prediction has been field-validated
  • Rice 57 % — 6 classes, single tree, chosen for interpretability
  • Crop 98 % = fidelity to expert rules, not field truth
  • Forecasts are demonstration-only
  • Barangay stored + mapped, NOT modelled
  • Latency not instrumented; no CSRF tokens

NEVER SAY
  "the data is real" · "predicts outbreaks" · "predicted hectares"
  "confidence = accuracy" · "we use SHAP" · "no limitations"

IF STUCK
  Research Validation §10 — the system's own defense summary

CLOSE (60s)
  contribution → methodology proof → 2 engineering wins
  → limitations → future work → thank you
════════════════════════════════════════════════════════════════
```

---

## 14. Prototype / Dashboard Development — the eight slide questions

Short, defensible answers to the eight items the instructor's slides require. Each points to
the chapter that documents it in full.

> ### Figures in this guide were re-verified on 2026-07-29
>
> §3 and the §13 cue card were corrected against the live system on that date. The figures
> now in this guide are:
>
> | Figure | Verified value | Source |
> |---|---|---|
> | Rice pest accuracy | **59.5 %** (Decision Tree, CV 57.5 ± 1.0) | `models/evaluation_results.json` |
> | Rice severity accuracy | **68.2 %** (Random Forest, CV 65.5 ± 1.8) | `models/evaluation_results.json` |
> | Predictions stored | **113** | `predictions` table |
> | Audit records | **321** | `audit_log` table |
> | Model versions | **13** | `model_versions` table |
> | Registered routes | **61** | `app.url_map` |
> | Rice training rows | **2,153** | `data/processed/features.csv` |
>
> **Counts grow with use and metrics change on every retrain.** Before the defence, re-run
> the verification snippet in §2 and confirm these still hold. Note in particular that Rice
> severity is now a **Random Forest**, not a Decision Tree — if you are asked which algorithm
> is deployed, Rice uses *both*: a Decision Tree for pest, a Random Forest for severity.

### Q1 — "What is your database schema and what is it for?"

> "Four tables in a SQLite database: `predictions` stores every forecast with its inputs and
> outputs, `users` controls access, `audit_log` records who did what, and `model_versions` is
> the model registry. The database holds the operational record of the system in use. The
> research material — datasets, trained models, metrics — lives in files, not tables."

Full answer: [Part 11 §1 and §3](11_Database_Schema.md).

### Q2 — "Show us the schema diagram."

Open `docs/thesis_training/diagrams/database_schema.png`. Say what the dashed lines mean
before you are asked:

> "Every relationship line is dashed because we declare no foreign keys. The references are
> real and maintained in application code — I'll explain why in a moment — but I've drawn
> them honestly rather than implying constraints the database doesn't enforce."

### Q3 — "Describe your major tables."

One sentence each, in this order: `predictions` (the operational record, 26 columns,
append-only — nothing in the system ever updates or deletes a prediction), `users` (accounts
and the two roles), `audit_log` (accountability, and the only durable record of training
history), `model_versions` (which model is deployed and which dataset it came from).

Full answer: [Part 11 §3](11_Database_Schema.md#3-table-by-table-description).

### Q4 — "Why are there no foreign keys?" *(the most likely follow-up)*

> "Because three of the four tables are historical records. If a staff member leaves and we
> delete their account, a cascading foreign key would erase their prediction history and
> their audit entries — exactly the evidence the system exists to preserve. A restrictive one
> would mean we could never remove the account at all. Storing the username as text means the
> record still correctly says the prediction was made by that person. The trade-off is that
> the database can't enforce the reference, so the application does — the username is taken
> from the authenticated session, never from user input."

Full answer: [Part 11 §4.2](11_Database_Schema.md#42-why-there-are-no-foreign-keys).

### Q5 — "Where is your data dictionary?"

[Part 12](12_Data_Dictionary_Main.md) for the main chapter;
[the appendix](appendix/Full_Data_Dictionary.md) for every field, plus the four CSV dataset
column contracts and the model artifact registry. If asked why the CSVs are in the appendix
rather than presented as tables: *"because they are files, not database tables, and I didn't
want the dictionary to imply otherwise."*

### Q6 — "What features does your system have?"

Lead with the workflow, not a list: login → predict for one of three crops → weather from one
of three sources → review before submitting → result with confidence, severity, explanation
and recommendation → stored to history → visible on the dashboard and trend analysis. Then:
*"and nine administrator modules covering the full CRISP-DM cycle."*

Full answer: [Part 13](13_System_Features.md).

### Q7 — "What tools did you use?"

> "Python and Flask on the server, SQLite for the database, scikit-learn for the models,
> pandas for the data pipeline, and Bootstrap with Chart.js and Leaflet on the front end.
> No MySQL, no BI tool — every dashboard in this system is built inside it."

Full answer: [Part 14](14_Development_Tools.md). Note §9 lists what is *not* used, which is
the faster way to answer "did you use X?"

### Q8 — "How are the models integrated?"

> "Training and prediction are separate. Training runs only when an administrator starts it,
> and it saves model files. A prediction loads those files and transforms the user's inputs
> with the same code that transformed the training data — so there's no drift between
> training and serving. For rice we deploy two different algorithms: a Decision Tree for
> which pest, a Random Forest for how severe."

Full answer: [Part 15](15_Machine_Learning_Integration.md).

### Q8a — "Why a Decision Tree for pest when the Random Forest scored higher?"

This is the strongest question a panel can ask about the modelling, and there is a good
answer:

> "On the single held-out split the forest scored 67.4% against the tree's 59.5%. But
> cross-validated over five splits, the forest drops to 52.7% while the tree holds at 57.6%.
> That gap between held-out and cross-validated performance is the signature of overfitting —
> the forest learned that particular test split better than it learned the problem. We trust
> cross-validation because it averages over five splits instead of depending on one, so we
> kept the tree. For severity the forest wins on both measures, so we promoted it there. The
> comparison is in `models/model_comparison.json` and the decision is recorded in
> `RICE_RF_PROMOTION_REPORT.md` — nothing in the system promotes a model automatically."

### Q9 — "Isn't 59% accuracy too low?"

> "It's six classes, so random guessing is about 17% — we're roughly three and a half times
> that. And the system is decision support, not diagnosis: it tells an officer which problem
> the conditions favour so they know what to look for. It doesn't claim an outbreak is
> occurring. The mango and eggplant models score in the nineties, but I'd rather explain why
> that number is less impressive than it looks — those labels came from agronomic rules, so
> the models are measuring how well they reproduce the rules, not how well they predict real
> outbreaks. Our own metrics report says so."

Full answer: [Part 15 §8.3 and §9.1](15_Machine_Learning_Integration.md).

---

## Part 9 Checklist

- [ ] Opening statement delivered fluently in 90 seconds
- [ ] All numbers in §3 recalled without notes
- [ ] The 10-step demo rehearsed three times, under 12 minutes
- [ ] Demo inputs from §6 memorised, with their expected outputs
- [ ] The vocabulary table in §8 internalised
- [ ] The three-move challenge response practised
- [ ] Every failure recovery in §10 read
- [ ] Cue card printed
- [ ] Database backup taken
- [ ] Stale Known Issue fixed
- [ ] `EDA_REPORT.md` refreshed
- [ ] Route check run — all 200

---

*Part 9 of 13 — PestDSS Developer Training Guide*
*Next: `10_Common_Panel_Questions.md` — the full question bank with model
answers, organised by topic and difficulty.*
