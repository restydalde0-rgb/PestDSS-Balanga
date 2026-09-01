# PestDSS — Repository Verification Report

**Date of verification:** 2026-09-01
**Verified against:** `PestDSS_Architecture_Handoff.md` (produced 2026-08-31; 3,161 lines, 238,797 bytes)
**Repository:** `B:\PestDASHBOARD`
**Mode:** read-only audit. No file in the project was created, edited or deleted except this
report and `PestDSS_CoreSource.md`. No training, preprocessing, feature engineering,
forecasting, backup, restore, activation, import or migration was run. `create_app()` was
never called and the Flask app was never started. `pytest` was invoked with
`--collect-only` only. The database was opened as `file:predictions.db?mode=ro`.

**Evidence tags:** `[CODE path:line]` · `[DB]` · `[ARTIFACT]` · `[DATA]` · `[DOC]` · `[filesystem]`

**Headline:** the handoff is accurate. Nothing in the repository has changed since it was
written. All sixteen Section 26 discrepancies are **STILL TRUE**, and all six spot-checks in
Section 4 are **CONFIRMED**. Three errors in the handoff itself are recorded in Section 5.2.

---

## 1. Current repository state

### 1.1 git HEAD — unchanged

```
$ git rev-parse HEAD
1518c85a36e868a965893d4deaae15bb38bc1ab2
```

**HEAD is still `1518c85`.** Confirmed. `[filesystem]`

### 1.2 `git log --oneline -5`

```
1518c85 Refresh current architecture and defense presentation
bb7920d Add autonomous classifier version restore
a23c81c Harden autonomous dataset lifecycle and cache handling
faeed01 Initial commit: PestDSS Bataan — pest & crop disease outbreak DSS
```

Four commits total — the handoff's count is correct. The list is short because the history
is short, not because output was truncated.

### 1.3 `git status --short`

```
 M data/processed/features.csv
 M models/evaluation_results.json
 M models/pest_model.pkl
 M models/severity_model.pkl
 M models/severity_thresholds.pkl
 M models/test_split.pkl
?? PestDSS_Full_System_Inspection_Report.md
?? models/versions/forecast_eggplant_v20260813_162828/
?? models/versions/forecast_rice_v20260823_200132/
```

**Identical, file for file, to the working tree the handoff recorded** — 6 modified, 3
untracked. `[filesystem]`

> After this audit ran, two further untracked files exist:
> `PestDSS_Verification_2026-09-01.md` (this file) and `PestDSS_CoreSource.md`. They are the
> only things the audit added to the tree.

### 1.4 Newest modification anywhere in the working tree

The most recently modified non-`.git` file in the repository is `predictions.db`, dated
**2026-08-23 23:08**. No file in the project has been touched on or after 2026-08-30.
`[filesystem]`

**Consequence: the repository is byte-frozen relative to the handoff.** Any handoff claim
that was true on 2026-08-31 is still true today unless the handoff itself got it wrong.

---

## 2. Live database (read-only)

`PRAGMA integrity_check` = **ok**. `[DB]`

### 2.1 Row counts

| Table | Rows | `sqlite_sequence` | Columns |
|---|---|---|---|
| `users` | **2** | 4 | 7 |
| `predictions` | **118** | 160 | 26 |
| `model_versions` | **15** | 16 | 9 |
| `audit_log` | **386** | 386 | 7 |
| `forecast_versions` | **6** | 6 | **61** |

All five counts match the handoff exactly. The deletion gaps it inferred are confirmed:
2 deleted users, **42 deleted predictions** (160 issued − 118 present), and `model_versions`
id 8 deleted. `[DB]`

`audit_log` status split: **366 Success / 20 Failed** — matches the handoff. `[DB]`

Tables present: `audit_log`, `forecast_versions`, `model_versions`, `predictions`, `users`
(plus `sqlite_sequence`). Indexes present: `ix_forecast_track_created`, `ux_forecast_active`,
`sqlite_autoindex_forecast_versions_1`, `sqlite_autoindex_users_1` — four, as stated. `[DB]`

### 2.2 Active rows in `model_versions`

Two rows carry `active = 1`, one per track:

| id | track | version_label | dataset_fingerprint |
|---|---|---|---|
| **7** | `crops` | `crops_v20260717_131248` | **NULL** |
| **15** | `rice` | `rice_v20260813_162305` | `{"rice": "39be80e74f96d316"}` |

`[DB]`

The handoff's point stands and matters for the defence: **the active `crops` row has a NULL
fingerprint**, so the Mango/Eggplant dataset↔model match is not machine-verifiable.

Full fingerprint column, all 15 rows: ids 1–7 NULL (pre-fingerprint era); id 9
`1e85a81498a4f138`; id 10 `87b009d0630e12fd`; id 11 `7a55c2bd5e864cf6`; id 12
`64a294d307edc437`; id 13 `1e85a81498a4f138`; id 14 `7a55c2bd5e864cf6`; ids 15 and 16 both
`39be80e74f96d316`. `[DB]`

Non-active rows: 1, 2, 3, 4, 5, 6, 9, 10, 11, 12, 13, 14 and **16**
(`rice_v20260823_194531`). id 8 does not exist.

### 2.3 All rows in `forecast_versions`

| id | track | version_label | approval_status | activation_status | active | champion_method |
|---|---|---|---|---|---|---|
| 1 | `forecast_rice` | `forecast_rice_v20260730_225736` | approved | superseded | 0 | `linear_trend` |
| 2 | `forecast_rice` | `forecast_rice_v20260730_231332` | approved | superseded | 0 | `linear_trend` |
| 3 | `forecast_rice` | `forecast_rice_v20260730_231850` | approved | **superseded** | 0 | `linear_trend` |
| 4 | `forecast_mango` | `forecast_mango_v20260803_230818` | approved | **active** | **1** | `linear_trend` |
| 5 | `forecast_eggplant` | `forecast_eggplant_v20260813_162828` | approved | **active** | **1** | `linear_trend` |
| 6 | `forecast_rice` | `forecast_rice_v20260823_200132` | approved | **active** | **1** | `linear_trend` |

`[DB]`

Three active packages, one per track, as `ux_forecast_active` enforces. Every version ever
created chose `linear_trend` as champion — the handoff is correct.

Primary metric (MASE) per version, for quoting: ids 1–3 all **0.7470**; id 4 (Mango)
**0.7998**; id 5 (Eggplant) **0.8686**; id 6 (Rice, live) **0.8407**. `[DB]`

### 2.4 `predictions` grouped by `crop_type`

| crop_type | rows |
|---|---|
| Rice | **55** |
| Mango | **47** |
| Eggplant | **15** |
| **Corn** | **1** |

Total 118. Date range **2026-05-01 10:10:35 → 2026-08-23 15:08:03**. `[DB]`

The single **`Corn`** row is confirmed present. `Corn` is not in
`CROP_TYPES = ['Rice', 'Mango', 'Eggplant']` `[CODE app/routes.py:72]` and no model exists
for it. Why the row is there is **Not confirmed from repository.**

### 2.5 Most recent activity — context for the frozen state

The last audit row is id 386, `2026-08-23 14:35:10`, `Prediction Report Export`. The last
state-changing operations were, in order: a `Classifier Restore Succeeded` to
`rice_v20260813_162305` at 11:54:21, then the forecast validate → backtest → approve →
activate chain for `forecast_rice_v20260823_200132` between 12:01:29 and 12:01:47.
**Nothing has been done to the system since 2026-08-23.** `[DB]`

Top audit actions: Login 183, CSV Import 19, Logout 17, Research Report Export 11, Forecast
Dataset Validation 11, CSV Export 10, `ML Task Start: Train Rice Model (Decision Tree)` 9,
`ML Task Finish: Train Rice Model (Decision Tree)` 9. Start and Finish counts match — no
orphaned runs. `[DB]`

---

## 3. Section 26 "Important Discrepancies" — all sixteen re-checked

**Summary: 16 STILL TRUE · 0 NOW FIXED · 0 WAS WRONG.** Three rows carry a citation
correction or a sharpening worth knowing before a panel presses — rows 8, 12 and 13.

---

### Row 1 — RBAC mechanism · **STILL TRUE**

`login_required` is defined at `[CODE app/auth.py:51]` and `admin_required` at
`[CODE app/auth.py:64]`. A repository-wide grep for `@login_required` and `@admin_required`
across all `*.py` returns **zero occurrences**. Neither decorator is applied to any route.

Enforcement is entirely by blueprint hooks: `[CODE app/routes.py:42]` `@main.before_request`
→ `_require_login`, and `[CODE app/admin.py:32]` `@admin.before_request`. The app-wide user
loader is registered at `[CODE app/__init__.py:335]` — `app.before_request(load_logged_in_user)`.

`DEFENSE_CODE_MAP.md:11` still answers "Where is login/session handling?" with
"`app/auth.py:login`, `logout`, `load_logged_in_user`, `login_required`, `admin_required`"
`[DOC]` — naming two functions that guard nothing.

**Defence line:** enforcement is the two `before_request` hooks, which is *stronger* than
decorators because a new route cannot forget to opt in. Do not name the decorators.

---

### Row 2 — Rice dataset size in `EDA_REPORT.md` · **STILL TRUE**

`EDA_REPORT.md:11` — "**Total records:** 467 rows × 21 columns". `EDA_REPORT.md:12` — "2
real … + 465 synthetic … = **467 total**". The descriptive-statistics table at
`EDA_REPORT.md:60-74` carries `467` in the count column for every variable. `[DOC]`

Live: `data/processed/features.csv` has **2,205 rows × 21 columns**. `[DATA]`

The column count (21) is right; the row count is wrong by a factor of 4.72. Every mean, std
and quantile in that table was computed on the 467-row file and is stale too — the report
gives `temp` min 25.3; the live file's `temp` min is **19.21**.

---

### Row 3 — Rice production algorithm · **STILL TRUE**

`MODEL_COMPARISON_REPORT.md:6` — "**Decision Tree (production) remains the deployed model.**"
`:18` — "the production decision are unchanged — the Rice Decision Tree stays in production."
`[DOC]`

Loaded from the live pkl files `[ARTIFACT]`:

* `models/pest_model.pkl` → `DecisionTreeClassifier`; `max_depth=6`, `min_samples_split=4`,
  `min_samples_leaf=2`, `class_weight=None`, `random_state=42`
* `models/severity_model.pkl` → **`RandomForestClassifier`**; `n_estimators=300`,
  `max_depth=None`, `min_samples_split=4`, `min_samples_leaf=2`, `class_weight='balanced'`,
  `random_state=42`

Corroborated in source: `[CODE src/train_model.py:11]` — "severity model — Random Forest
(best CV 0.655 vs DT 0.644…)"; `[CODE src/train_model.py:155]` — `train_severity_model`
docstring, "a Random Forest (SEVERITY_ALGORITHM), promoted…"; `[CODE src/train_model.py:170]`
prints "severity_model saved (Random Forest; …)".

**Rice is a hybrid: pest = Decision Tree, severity = Random Forest.**
`RICE_RF_PROMOTION_REPORT.md` supersedes `MODEL_COMPARISON_REPORT.md` on this point.

---

### Row 4 — Dataset size in `MODEL_COMPARISON_REPORT.md` · **STILL TRUE**

`MODEL_COMPARISON_REPORT.md:5` — "numbers regenerated on the causal-severity dataset, 268
rows"; `:61` — "`data/processed/features.csv` — 268 records, 5 Rice pests, years 2019–2023";
`:82` — "all 268 rows across folds". `[DOC]`

Live `features.csv` = **2,205 rows, 6 Rice pests** — Brown Planthopper 682, Leaf Folder 472,
Rice Blast 445, Stem Borer 289, Rice Tungro 198, Bacterial Leaf Blight 119. `[DATA]`

The report's dated note at `:13` flags itself as "a **historical snapshot**", which helps,
but its row count is stale by 8.2× and it describes a **5-class** problem where the deployed
model is **6-class**.

The row also cites `pest_data.csv` = 467. That file was not re-counted in this pass:
**Not confirmed from repository.**

---

### Row 5 — `forecast_versions` column count · **STILL TRUE**

`PRAGMA table_info(forecast_versions)` returns **61** columns. `[DB]`

The handoff's number is the correct one. If any project document says 60 or 73, it is wrong.

---

### Row 6 — Live database counts in the two presentation documents · **STILL TRUE**

`PestDSS_Full_System_Inspection_Report.md:21` — "2 users, 114 predictions, 368 audit rows,
14 classifier-version rows, and 5 forecast-version rows"; repeated in its summary table at
`:1179`. `[DOC]`

`presentation/PestDSS_Presenter_Guide_Current_Final.md:16` — "114 predictions, 2 users, 368
audit rows, 14 classifier-version rows, 5 forecast-version rows"; the same numbers are baked
into the spoken scripts at `:250` and `:586`. `[DOC]`

Live: **118 / 386 / 15 / 6.** `[DB]`

**This is the highest-risk item on the list**, because the presenter guide is what gets
memorised and spoken aloud. Four of the five numbers in that sentence are wrong.

The `.pptx` and `.pdf` in `presentation/` were not opened in this audit — whether the slides
carry the same stale numbers is **Not confirmed from repository.**

---

### Row 7 — Active Rice forecast · **STILL TRUE**

`PestDSS_Full_System_Inspection_Report.md:25` and `:1188`, and
`presentation/PestDSS_Presenter_Guide_Current_Final.md:20`, `:200`, `:448` all name
`forecast_rice_v20260730_231850` as the active Rice forecast, with **MASE 0.7470** and status
"Needs Revalidation". `[DOC]`

Live `[DB]`: that row (id 3) is `activation_status = 'superseded'`, `active = 0`. The active
Rice package is **`forecast_rice_v20260823_200132`** (id 6), `active = 1`, **MASE 0.8407**,
dataset fingerprint `39be80e74f96d316` — which matches the active Rice classifier's
fingerprint, so it is *not* stale.

Audit row 384 records the activation: "`forecast_rice: forecast_rice_v20260730_231850 ->
forecast_rice_v20260823_200132; method linear_trend, dataset fingerprint 39be80e74f96d316`"
at 2026-08-23 12:01:47. `[DB]`

Both the version label **and** the MASE in the presenter guide are wrong, and the "Needs
Revalidation" caveat no longer applies. The current position is *better* than the scripted
one — a rehearsed answer would understate the system.

---

### Row 8 — `train_random_forest.py` docstring · **STILL TRUE** (citation correction)

The sentence is at `[CODE src/train_random_forest.py:33-36]`, not line 36 alone:

```
The production inference path (predict.py) keeps using the Decision Tree until a
Random Forest comparison artifacts are not auto-promoted; current deployment
and promotion history are documented in CURRENT_PROJECT_MANIFEST.md and
RICE_RF_PROMOTION_REPORT.md.
```

Two observations the handoff did not make:

1. **The sentence is grammatically broken** — "keeps using the Decision Tree until a Random
   Forest comparison artifacts are not auto-promoted" is the residue of a half-finished edit.
   A panel member reading the source will notice.
2. It *does* point the reader at `RICE_RF_PROMOTION_REPORT.md`, which is the correct
   document — so the docstring is misleading, not unsourced.

The substantive claim is confirmed: `[CODE src/train_random_forest.py:48]` imports
`RICE_RF_KWARGS` from `train_model`; `[CODE src/train_model.py:55]` defines it under the
banner "SINGLE SOURCE OF TRUTH … so the evaluation candidate and the promoted production
model can never drift apart"; and `[CODE src/train_model.py:114-120]` `_fit_random_forest`
consumes it to train the **deployed** severity model, called at
`[CODE src/train_model.py:168]`. True for pest, false for severity.

---

### Row 9 — Balanced-DT comparison result · **STILL TRUE, now proven rather than inferred**

`models/model_comparison.json` records `decision_tree_balanced.pest_model.accuracy = 0.1649`
and `cross_validation.mean_accuracy = 0.4775`. `[ARTIFACT]`
`MODEL_COMPARISON_REPORT.md:179` phrases the conclusion as balancing having "slightly
**lowered** its CV mean (0.6086 → 0.5897)". `[DOC]`

The handoff *inferred* that 0.1649 comes from a class mismatch. **This audit confirms it
directly** `[ARTIFACT]`:

* `models/pest_model_dt_balanced.pkl` → `classes_ = [0 1 2 3 4]` — **five classes**. File
  dated 2026-06-18 04:11.
* `models/test_split.pkl` → `y_pest` has `unique = [0 1 2 3 4 5]` — **six classes**. File
  dated 2026-08-23 19:45.
* `model_comparison.json` lists **six** `pest_classes`, Bacterial Leaf Blight first.

The stored confusion matrix is the signature of an off-by-one label shift: its **entire last
column is zero** (the balanced model can never emit class 5), and each row's mass sits one
column left of where the production DT's matrix puts it — true-class-3 has 43 in column 3 for
the production DT and 42 in column **2** for the balanced DT.

`[CODE src/compare_models.py:164]` loads `pest_model_dt_balanced.pkl` from disk and scores it
against the split, with no class-set check.

**Defence line:** quote **CV 0.4775 vs 0.5764**, and say the held-out 0.1649 is an artifact
of a stale 5-class comparison pkl scored against the current 6-class split. The conclusion
(don't promote the balanced DT) is unaffected; the held-out number is not evidence for it.

---

### Row 10 — OOD envelope · **STILL TRUE** (quantified in §4.1)

`models/training_ranges.json:13` — Rice `"n_rows": 2153`; Rice `temp` `min: 24.48`,
`humidity` `max: 97.89`. File dated **2026-07-29 00:40**, tracked in git and unmodified since
`faeed01`. `[ARTIFACT]`

Live `features.csv` (dated 2026-08-13 16:22): **2,205 rows**, `temp` min **19.21**,
`humidity` max **98.21**. `[DATA]`

The envelope predates the dataset by two weeks and 52 rows.

---

### Row 11 — `.env.example` · **STILL TRUE**

`[CODE .env.example:4]` — "**THIS FILE IS REFERENCE ONLY. IT IS NOT LOADED BY THE
APPLICATION.**"; `:6-7` — "This project does NOT use python-dotenv and does NOT read a `.env`
file at startup."

A repository-wide grep for `dotenv` across `*.py`, `*.txt`, `*.cfg` and `*.toml` returns
**zero hits**. The banner is accurate — the file is genuinely self-correcting. `[filesystem]`

---

### Row 12 — `AUTH_RBAC_DEVELOPER_AUDIT.md` line anchors · **STILL TRUE, and the drift is now larger than the document admits**

`AUTH_RBAC_DEVELOPER_AUDIT.md:8` self-flags: "`mlops.py` grew from 665 to **759 lines**, so
anchors after `_archive_version` there are shifted by roughly +90; grep the function name."
`[DOC]`

Live: `app/mlops.py` is **796 lines**, not 759. `_archive_version` is at
`[CODE app/mlops.py:284]`. The document's own correction is itself out of date by a further
37 lines. `[CODE]`

A second self-flag at `AUTH_RBAC_DEVELOPER_AUDIT.md:740` warns that `admin_ml.js` anchors are
shifted by "+55".

**Defence line:** treat every line number in that document as indicative. Grep the symbol.

---

### Row 13 — Weather aggregation · **STILL TRUE**, but the handoff cites the wrong file

The *implementation* is exactly as the handoff describes, and it is well commented
`[CODE app/weather_providers.py:313-318]`:

```
# Same rule as src/build_weather_dataset.py, which builds the training
# file: mean of daily mean temp, mean of daily max, mean of daily min,
# mean humidity, SUMMED precipitation. Using the mean of the daily
# extremes (not the absolute extremes) is what keeps temp_range equal
# to the diurnal range the models were trained on.
```

with `[CODE app/weather_providers.py:341]` — `'tempmax': self._mean(tmaxs) …`.

**Correction to the handoff:** the misleading "maximum temperature" wording is *not* in
`weather_providers.py`. That module's docstring never calls `tempmax` a maximum. The wording
lives in four other places:

* `[CODE src/predict.py:336]` — "`tempmax` : Maximum temperature in °C"
* `[CODE src/ood_check.py:27]` — `'tempmax': 'maximum temperature'` — this string is what the
  user-facing OOD warning renders
* `[CODE static/js/admin_datasets.js:109]` and `:132` — `label: 'Maximum Temperature (°C)'`
* UI label "Max Temp (°C)" at `[CODE templates/predict.html:194]` and
  `[CODE static/js/main.js:292]`

The discrepancy stands — the field is documented and labelled as a maximum everywhere a user
or reader sees it, and computed as a mean of daily maxima. But if you cite
`weather_providers.py` as the source of the wrong wording, a panel checking that file will
find the *correct* comment there.

---

### Row 14 — Fallback rule temperature · **STILL TRUE**

`[CODE src/rule_based.py:255-256]` — `predict_mango`'s docstring: "The caller passes the
**daytime-high** temperature as ``temp`` (the rule describes field heat)." The thresholds it
drives are at `[CODE src/rule_based.py:278, 281]` (`temp < 33`, `temp >= 31`), and for
eggplant at `[CODE src/rule_based.py:505, 510]` (`temp >= 31`, `temp >= 28`).

The fallback callers pass the 24-hour mean:

* `[CODE src/predict_crops.py:181]` — `result = _rule_mango(month, temp, humidity, growth_stage)`
* `[CODE src/predict_crops.py:262]` — `result = _rule_eggplant(month, temp, humidity, growth_stage)`

`tempmax` is in scope at both call sites — `predict_mango_ml`
`[CODE src/predict_crops.py:115]` and `predict_eggplant_ml`
`[CODE src/predict_crops.py:191]` both take it — and is simply not passed.

**Scope, stated precisely:** this affects the **degraded path only**. It runs when a crop
`.pkl` fails to load or predict. On the normal ML path the model receives `temp`, `tempmax`
and `tempmin` as separate features, correctly.

One adjacent observation: `_build_mango_explanation` is also called with `temp` on the healthy
ML path `[CODE src/predict_crops.py:146]`, so the *explanation prose* already describes the
mean while its thresholds `[CODE src/rule_based.py:208-221]` were authored for the max. That
is presentation text, not a prediction, but it is the same mismatch one layer up.

---

### Row 15 — Frontend Jinja-in-script convention · **STILL TRUE**, exact lines confirmed

The convention is asserted at `[CODE templates/base.html:7]` — "the 'no Jinja inside
executable `<script>`' rule still holds" — and at `PHASE8_UX_REFINEMENT_REPORT.md:10` and
`:96` ("zero VS Code Problems / no Jinja in validated regions"). `[DOC]`

Live violations, all inside `{% block scripts %}<script>` `[CODE]`:

* `templates/dashboard.html:630-633` — four interpolations: `{{ monthly_data | safe }}`,
  `{{ pest_data | safe }}`, `{{ fi_data | safe }}`, `{{ fi_by_crop | tojson }}`
* `templates/predict.html:834` — `const GROWTH_STAGES = {{ growth_stages_by_crop | safe }};`
* `templates/predict.html:841-842` — `const savedCrop = "{{ request.form.get('crop_type', '') }}";`
  and `const savedStage = "{{ request.form.get('growth_stage', '') }}";`
* `templates/eggplant.html:383-384` — `{{ outbreak_records_json | safe }}` and
  `{{ pagasa_chart_data | safe }}`

Eight interpolations across three templates.

**Sharpening on the security half of this row.** The handoff rates `predict.html:841` as
"Low–Medium … interpolates user-controlled form data into a JS string literal". Two facts
bound the risk, and you should have both ready:

1. Jinja autoescaping is **on** — no `autoescape=False` and no `select_jinja_autoescape`
   override exists anywhere in `app/` `[CODE]`, so Flask's default (escape `.html`) applies.
   `<`, `>`, `"`, `'` and `&` are entity-encoded, and HTML entities are **not** decoded inside
   a `<script>` element, so a payload cannot terminate the string literal or the script block.
2. `{{ … | safe }}` on the other six interpolations explicitly *disables* that escaping — but
   those values are server-built JSON, not form input.

So the convention violation is real and countable; the specific XSS at `predict.html:841` is
**mitigated by autoescaping**, not by design. State the first plainly. If pressed on the
second, the honest answer is "escaped by default, but not deliberately defended."

Note that `templates/eggplant.html` is dead code — see §4.5 — so its two violations are
unreachable.

---

### Row 16 — Severity DT baseline · **STILL TRUE**

`[CODE src/train_dt_balanced.py:40]` — `DTB_SEV_KWARGS = dict(max_depth=5, …)`, with the
comment at `:19`: "Same per-target depth — pest max_depth=6, severity max_depth=5
(production)." `[CODE src/compare_models.py:55]` — `DT_SEV_KWARGS = dict(max_depth=5, …)`,
used at `:181`.

`src/train_model.py` trains the severity model with `_fit_random_forest`
`[CODE src/train_model.py:114-120]`, called at `:168`. `_fit_decision_tree`
`[CODE src/train_model.py:99]` is called **only** from `train_pest_model`
`[CODE src/train_model.py:146]`, with `max_depth=6`. **No severity Decision Tree is trained
anywhere in the production pipeline.**

The comparison's severity baseline mirrors a model that no longer exists.

---

## 4. Targeted spot-checks

**All six: CONFIRMED.**

### 4.1 `training_ranges.json` vs `features.csv` — **CONFIRMED**

| | `models/training_ranges.json` (2026-07-29 00:40) | `data/processed/features.csv` (2026-08-13 16:22) |
|---|---|---|
| Rice rows | **2,153** `[ARTIFACT :13]` | **2,205** `[DATA]` |
| `temp` min | **24.48** | **19.21** |
| `humidity` max | 97.89 | **98.21** |
| `tempmax` | 27.00 – 43.04 | 27.00 – 43.04 (identical) |
| `tempmin` | 21.22 – 32.33 | 21.22 – 32.33 (identical) |
| `rainfall` | 0.19 – 1342.16 | 0.19 – 1342.16 (identical) |

Both claims in the question are confirmed: `n_rows = 2153` and `temp` min `24.48` against a
live file of 2,205 rows with `temp` min 19.21. `models/training_ranges.json` was never
rebuilt after the 2026-08-13 dataset upload. `[filesystem]`

**Quantified impact.** `[CODE src/ood_check.py:70]` flags a feature when
`val < spec['min'] or val > spec['max']` — hard min/max, not `p01`/`p99` (which are stored
but unused). Replaying the stale Rice envelope over the live training file:

* `temp` below 24.48 → **51 rows**
* `humidity` above 97.89 → **1 row**
* `tempmax`, `tempmin`, `rainfall` → 0 rows
* **Union: 51 of 2,205 rows — 2.3% — of the model's own training data would be flagged
  "outside the climate ranges represented in the training data."**

Only `temp` and `humidity` are affected, and only 2.3% of rows — a smaller blast radius than
the 52-row count gap suggests. The failure is a **false positive** (an in-distribution input
warned about), never a false negative, and `[CODE src/ood_check.py:10-15]` states explicitly
that the flag never overrides the model. The prediction itself is unaffected.

**Defence line:** "The applicability-domain envelope was built on 2026-07-29 from 2,153 rows;
the dataset grew to 2,205 on 2026-08-13. It is a disclosure layer, not a gate — the model
still predicts. It over-warns on about 2% of in-distribution inputs and never under-warns."

### 4.2 `PEST_SPECIFIC_ADVICE` has no `'Bacterial Leaf Blight'` key — **CONFIRMED**

`PEST_SPECIFIC_ADVICE` spans `[CODE src/predict.py:41-135]` and holds exactly **five** keys,
each with `Low` / `Moderate` / `High`:

`Brown Planthopper`, `Rice Blast`, `Stem Borer`, `Rice Tungro`, `Leaf Folder`

A grep for `Bacterial Leaf Blight` across `src/predict.py` returns **zero hits**.

The live model predicts **six** classes: `models/pest_label_map.pkl` =
`{'Bacterial Leaf Blight': 0, 'Brown Planthopper': 1, 'Leaf Folder': 2, 'Rice Blast': 3,
'Rice Tungro': 4, 'Stem Borer': 5}`, and `models/pest_model.pkl` has
`classes_ = [0 1 2 3 4 5]`. `[ARTIFACT]`

Behaviour on the missing key is a **graceful fallback, not a crash**
`[CODE src/predict.py:204]`:

```python
return PEST_SPECIFIC_ADVICE.get(pest, {}).get(severity, _GENERIC_ADVICE[severity])
```

`_GENERIC_ADVICE` `[CODE src/predict.py:196-200]` has all three severity keys, so a Bacterial
Leaf Blight prediction returns generic severity-scaled advice. BLB is 119 of 2,205 training
rows (5.4%) `[DATA]`, so this is reachable in a live demo.

**Defence line:** "Bacterial Leaf Blight was added to the classifier in the class-expansion
pass; its bespoke advice text was not written, so it falls back to generic severity-scaled
advice. The prediction and severity are the model's; only the prose is generic."

### 4.3 `app/routes.py` declares its own `DB_PATH`, ignoring `PESTDSS_DB_PATH` — **CONFIRMED**

`[CODE app/routes.py:60]`:

```python
DB_PATH       = os.path.join(BASE_DIR, 'predictions.db')
```

No `os.environ` lookup. Consumed at `[CODE app/routes.py:190]` inside `_get_db()`:
`conn = sqlite3.connect(DB_PATH)`.

Contrast `[CODE app/db.py:21]` and `[CODE app/__init__.py:13]`, which both read the variable:

```python
DB_PATH   = os.environ.get('PESTDSS_DB_PATH') or os.path.join(_BASE_DIR, 'predictions.db')
```

`app/db.py:14-18` documents the intent — "PESTDSS_DB_PATH redirects every … `DB_PATH` (a
value binding, not an attribute lookup), so the redirection has …". `app/routes.py` does not
participate.

**Why this has not shown up as a test failure.** `tests/conftest.py:28` sets the variable and
`:52` raises if the live DB is touched — but the `main` blueprint's own reads and writes go
to the real `predictions.db` regardless. This is the most concrete *latent* defect surfaced
by this audit: a future test exercising a `main` route's DB path would read and write the
live database. **Not fixed, per the freeze.**

### 4.4 `src/predict.py::_load_models()` has no cache — **CONFIRMED**

`[CODE src/predict.py:311-324]`. The function existence-checks four artifacts, then calls
`joblib.load` **four times, unconditionally**, on every invocation. There is no module-level
dict, no `global`, no `functools.lru_cache`. It is called at `[CODE src/predict.py:350]`, the
first statement of `predict()` — so **every Rice prediction re-reads all four files from
disk**, including `models/severity_model.pkl` at **14.5 MB** (a 300-tree Random Forest).
`[ARTIFACT]`

The asymmetry is real: `[CODE src/predict_crops.py:69-83]` implements exactly the cache Rice
lacks — `_CACHE = {}` with the comment "Lazy model cache so the .pkl files are read once per
process, not per request." Mango and Eggplant load once; Rice loads every time.

**Silver lining worth knowing:** because Rice re-reads from disk, a classifier restore or
retrain takes effect on the very next Rice prediction with no cache invalidation needed. The
crop path needs `app/cache_invalidation.py` precisely because it caches. The missing cache is
a performance cost that buys a correctness property — a defensible framing, not an excuse.

### 4.5 `templates/eggplant.html` is unreachable — **CONFIRMED**

A repository-wide grep for the literal string `eggplant.html` across all `*.py`, `*.html` and
`*.js` files returns **zero hits**. `[filesystem]`

Every `render_template` call in the project was enumerated — 7 in `app/routes.py`, 14 in
`app/admin.py`, 1 in `app/auth.py`, 1 in `app/__init__.py`, 23 total — and all pass a
**string literal**; none is computed from a variable, so no dynamic path could reach it.
`app/routes.py` renders only `index.html`, `analytics.html`, `predict.html`, `dashboard.html`,
`crop_intelligence.html`, `about.html` and `history.html`. `[CODE]`

No template `{% include %}`, `{% extends %}` or `{% import %}` references it either.
`templates/eggplant.html` is dead code, and its two Jinja-in-script violations (Row 15) are
consequently unreachable.

### 4.6 `pytest` collects 301 tests — **CONFIRMED**

```
$ python -m pytest --collect-only -q
…
301 tests collected in 0.61s
```

Collection is clean — no errors, no warnings, no skipped modules. `[filesystem]`

**This is collection only. No test was executed, so this report makes no claim about whether
they pass.** The last recorded evidence of a passing run lies outside the repository.

---

## 5. Materially changed since 2026-08-31 — and errors in the handoff itself

### 5.1 Changes since the handoff: **none**

The repository is unchanged. `git rev-parse HEAD` is still `1518c85`; `git status --short`
returns the identical 6-modified / 3-untracked set the handoff recorded; and the newest
modification time anywhere in the working tree is `predictions.db` at **2026-08-23 23:08** —
eight days before the handoff was written. The last audit-log row is also 2026-08-23. No
prediction, training run, forecast action, dataset import, restore or backup has occurred.
`[filesystem] [DB]`

**The handoff describes the current system.** Nothing in it is stale for reasons of drift.

### 5.2 Three errors found *in the handoff*

These are the handoff's own mistakes, not repository discrepancies. All three are small; two
are the kind of number a panel checks.

**(a) `models/versions/` holds 21 directories, not 22.** `[filesystem]`

Handoff §24: "`models/versions/` holds **22 directories**: 13 Rice classifier snapshots …, 2
crops snapshots …, and 6 forecast packages". The breakdown and the classification are both
correct — but 13 + 2 + 6 = **21**, and `ls models/versions | wc -l` returns **21**. The stated
total is an arithmetic slip.

The per-directory file counts it gives are right: `rice_v20260813_162305` = 7 files,
`crops_v20260717_131248` = 8 files, `forecast_rice_v20260823_200132` = 12 files.

**(b) `app/mlops.py` is 796 lines, not 759.** `[CODE]`

Handoff §26 row 12 quotes `AUTH_RBAC_DEVELOPER_AUDIT.md:8`'s self-correction ("grew from 665
to 759 lines … shifted by roughly +90") without checking it. The live file is **796** lines,
so the true drift past `_archive_version` (now at `app/mlops.py:284`) is larger than the +90
the audit document claims. The handoff repeated a stale correction as if it were current.

**(c) §26 row 13 cites the wrong file for the "maximum temperature" wording.** `[CODE]`

Detailed under Row 13 above. `weather_providers.py` contains the *correct* explanatory
comment; the misleading wording is in `src/predict.py:336`, `src/ood_check.py:27`,
`static/js/admin_datasets.js:109,132` and the UI labels. The discrepancy is real; the citation
is not.

### 5.3 Handoff claims independently re-verified as correct

Spot-checked because a panel is likely to probe them, and all confirmed
`[DB] [ARTIFACT] [DATA]`:

* **Rice metrics.** Pest held-out accuracy **0.5813** (58.1%), precision 0.5824, recall
  0.5813, F1 0.5657; CV mean 0.5807 ± 0.0201, 95% CI [0.5413, 0.6201]. Severity accuracy
  **0.6893**, precision 0.6927, recall 0.6893, F1 0.6908; CV mean 0.6576 ± 0.0201. Both
  5-fold `StratifiedKFold (shuffle=True, random_state=42)`. From
  `models/evaluation_results.json`.
* **The test-split arithmetic.** `features.csv` = 2,205 rows, of which 762 are
  `synthetic_reason = 'climate_coverage'`. `train_pest_model` excludes those
  `[CODE src/train_model.py:137-138]`, leaving 1,443 → 20% = **289** = the shape of
  `test_split['y_pest']`. Severity uses all 2,205 → 20% = **441** = `y_sev`. Exactly as the
  handoff says.
* **Dataset composition.** 1,389 `causal_observation_process` + 762 `climate_coverage` + 54
  with no reason recorded = 2,205; `is_real` sums to **2**.
* **Schema facts.** `PRAGMA integrity_check` = ok; four indexes; column counts users 7,
  predictions 26, model_versions 9, audit_log 7, forecast_versions 61.
* **The artifact-timestamp anomaly.** `models/pest_model.pkl`, `severity_model.pkl`,
  `feature_cols.pkl`, `pest_categories.pkl`, `pest_label_map.pkl`, `severity_thresholds.pkl`
  and `evaluation_results.json` are all **2026-08-13 16:23**, while `models/test_split.pkl` is
  **2026-08-23 19:45**. Consistent with the handoff's restore-not-retrain reading, which audit
  rows 377–379 corroborate directly (`Classifier Restore Succeeded` → `rice_v20260813_162305`
  at 2026-08-23 11:54:21).

---

## 6. What to correct in your spoken material before the defence

Ordered by how likely a panel is to catch it. **Nothing here has been changed in the
repository.**

| Priority | What to correct | Correct value |
|---|---|---|
| 1 | `presentation/PestDSS_Presenter_Guide_Current_Final.md:16,20,200,250,448,586` — DB counts and the Rice forecast | 118 predictions / 2 users / 386 audit / 15 classifier versions / 6 forecast versions; Rice forecast `forecast_rice_v20260823_200132`, MASE **0.8407**, dataset **Current** — not "Needs Revalidation" |
| 2 | Any slide or answer calling Rice "a Decision Tree" | Rice is **hybrid**: pest = Decision Tree (`max_depth=6`), severity = **Random Forest** (300 trees, `class_weight='balanced'`) |
| 3 | Any figure quoted from `EDA_REPORT.md` | The dataset is **2,205 rows**, not 467. Every statistic in that report's table is from the old file |
| 4 | Any figure quoted from `MODEL_COMPARISON_REPORT.md` | 268 rows and 5 classes → now 2,205 rows and 6 classes |
| 5 | If asked about the balanced-DT 0.1649 | Quote **CV 0.4775 vs 0.5764**; the held-out 0.1649 is a stale 5-class pkl scored against a 6-class split |
| 6 | If asked where RBAC is enforced | The two blueprint `before_request` hooks (`app/routes.py:42`, `app/admin.py:32`) — **not** the decorators, which are applied to nothing |
| 7 | If asked about the OOD warning | Envelope built 2026-07-29 on 2,153 rows; dataset is now 2,205. Over-warns on ~2.3% of in-distribution rows, never under-warns, never overrides the model |

---

## 7. Recommended, not done

Nothing below was performed. The repository is frozen exactly as found. Listed in the order I
would do them **after** the defence, with the one exception noted.

### Would materially change what you can claim

1. **Rebuild `models/training_ranges.json` from the current `features.csv`** (via
   `src/build_training_ranges.py`). Removes the 2.3% false-OOD rate. *Caveat:* it changes live
   behaviour and would need a re-demo, so this is the one item where doing nothing before the
   defence is arguably safer than fixing it — a stale-but-explained envelope is easier to
   defend than an undemoed change.
2. **Correct `presentation/PestDSS_Presenter_Guide_Current_Final.md`** — the six locations in
   §6 row 1. Documentation only, touches no code, and is the highest-value change on this
   list. Also check whether the `.pptx` and `.pdf` in the same folder carry the same numbers;
   this audit did not open them.
3. **Add a `'Bacterial Leaf Blight'` entry to `PEST_SPECIFIC_ADVICE`**
   (`src/predict.py:41-135`). Purely additive — three strings. It closes a gap reachable in a
   live demo, since BLB is 5.4% of the training data.

### Correctness and robustness

4. **Make `app/routes.py:60` read `PESTDSS_DB_PATH`** — or better, delete the local `DB_PATH`
   and `_get_db` and import both from `app/db.py`. Today the `main` blueprint bypasses the
   test-database redirection entirely.
5. **Give `src/predict.py::_load_models()` a cache**, mirroring `src/predict_crops.py:69-83` —
   but *only together with* registering Rice in `app/cache_invalidation.py`, otherwise a
   restore or retrain would silently keep serving the old model. The two changes are a pair;
   doing the first alone is a regression.
6. **Add a class-set assertion at `src/compare_models.py:164`** so a comparison pkl whose
   `classes_` does not match `y_pest` raises instead of producing a meaningless 0.1649.

### Documentation hygiene

7. **Fix the broken sentence at `src/train_random_forest.py:33-36`** and state plainly that
   severity was promoted to RF while pest stayed a DT.
8. **Add a dated "superseded" banner** to `EDA_REPORT.md` and `MODEL_COMPARISON_REPORT.md`
   pointing at the current row counts and at `RICE_RF_PROMOTION_REPORT.md`.
9. **Correct `DEFENSE_CODE_MAP.md:11`** to name the two `before_request` hooks instead of the
   unused decorators.
10. **Update the line-drift note at `AUTH_RBAC_DEVELOPER_AUDIT.md:8`** — `app/mlops.py` is 796
    lines, not 759.
11. **Rename or annotate `tempmax`** at `src/predict.py:336`, `src/ood_check.py:27` and
    `static/js/admin_datasets.js:109,132` to say "mean daily maximum", matching what
    `app/weather_providers.py:313-318` actually computes.

### Housekeeping

12. **Delete `templates/eggplant.html`** — unreachable, and it carries two of the eight
    Jinja-in-script violations.
13. **Pass `tempmax` to `_rule_mango` / `_rule_eggplant`** (`src/predict_crops.py:181, 262`)
    so the fallback rules receive the daytime high their thresholds were authored for. Changes
    only the degraded path.
14. **Investigate the `Corn` prediction row** — either a pre-validation legacy row or an insert
    outside the route. The repository cannot distinguish these.
15. **Delete `flask_stderr.log` / `flask_stdout.log`** from the working tree if still present
    (flagged in handoff §21 and §23; not re-verified in this pass).

---

## 8. Audit method and limits

**What was done.** Read-only `git` inspection; a read-only SQLite connection
(`file:predictions.db?mode=ro`) for every database fact; `grep` / `find` / `sed` over the
source tree; `pandas.read_csv` on `data/processed/features.csv`; `json.load` on
`models/training_ranges.json`, `models/evaluation_results.json` and
`models/model_comparison.json`; `joblib.load` on six `.pkl` files to read `type()`,
`get_params()`, `classes_` and array shapes; `ast.literal_eval` over `src/predict.py` to
enumerate `PEST_SPECIFIC_ADVICE` keys without importing the module; and
`pytest --collect-only`.

**What was deliberately not done.** No `create_app()`, no Flask app start, no HTTP request,
no test execution, no training / preprocessing / feature-engineering / forecasting run, no
backup, restore, activation, import or migration, and no write of any kind to
`predictions.db` or to any project file other than this report and `PestDSS_CoreSource.md`.

**Consequences — what this report cannot tell you.** Whether the 301 collected tests pass.
Whether any route returns 200. Whether the `.pptx` / `.pdf` in `presentation/` carry the same
stale numbers their companion `.md` does. The row count of `data/processed/pest_data.csv`.
Whether `flask_stderr.log` is still in the tree. Why the `Corn` prediction row exists. Each
is marked **"Not confirmed from repository."** where it appears above.

Reproducing any number here requires only read access; every claim carries a file, line,
table or artifact citation.

---

*End of verification report.*
