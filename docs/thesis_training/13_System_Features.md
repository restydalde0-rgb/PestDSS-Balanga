# Part 13 — System Features

The features actually implemented in PestDSS Bataan. Every entry below was verified against
the source code before being included, and each carries a code reference so it can be
checked. Anything not built is confined to §10, "Future Enhancements", and is clearly
labelled as not implemented.

The system registers **61 routes**. Two roles exist: **Agriculture Staff** (`user`) and
**Administrator** (`admin`).

---

## Table of Contents

1. [How to read this chapter](#1-how-to-read-this-chapter)
2. [Access and security](#2-access-and-security)
3. [The prediction workflow](#3-the-prediction-workflow)
4. [Results and decision support](#4-results-and-decision-support)
5. [Records and monitoring](#5-records-and-monitoring)
6. [Analysis and intelligence](#6-analysis-and-intelligence)
7. [Administration — the CRISP-DM modules](#7-administration--the-crisp-dm-modules)
8. [System support features](#8-system-support-features)
9. [Known limitations](#9-known-limitations)
10. [Future enhancements — NOT implemented](#10-future-enhancements--not-implemented)
11. [Part 13 Checklist](#part-13-checklist)

---

## 1. How to read this chapter

Each feature is documented with four things:

- **What it does** — the behaviour, described concretely.
- **Who can use it** — Agriculture Staff, Administrator, or both.
- **Why it is useful** — the problem it solves for the user.
- **How it connects** — where it sits in the overall workflow.

A code reference in the form `file:line` is given so any claim can be checked. Features are
grouped by the order a user meets them, not by the order they were built.

---

## 2. Access and security

### 2.1 Login

**What it does.** Authenticates a user against the `users` table. The password is checked
by hashing what was typed and comparing it to the stored one-way hash — the stored value is
never reversed. Failed attempts, inactive-account attempts and successful logins are all
recorded in the audit trail.
**Who.** Everyone; it is the entry point to the whole system.
**Why useful.** The system holds agricultural records and can retrain models; it must know
who is acting.
**How it connects.** On success the username is written into the session, and from then on
every prediction that person makes is stamped with it.
**Evidence.** `app/auth.py:84` (route), `:96` (password check), `:110` (session cleared
before identity is set, preventing session fixation), `:116` (audit).

### 2.2 Role-based access control

**What it does.** Enforces two roles. Agriculture Staff reach the prediction and analysis
pages; Administrators additionally reach every `/admin/…` page. Enforcement is not per-route
but per-blueprint: a single guard runs before *every* request in each area, so a new page
cannot accidentally be left unprotected.
**Who.** Applied to everyone automatically.
**Why useful.** Retraining a model or restoring a database must not be reachable by a
general user.
**How it connects.** Gates the whole administrator half of the system.
**Evidence.** `app/routes.py:41-53` (staff guard), `app/admin.py:24-34` (administrator
guard; unauthorised users receive HTTP 403). Requests to `/api/…` receive a JSON error
rather than an HTML login page, so browser scripts can handle expiry cleanly.

### 2.3 Live session revalidation

**What it does.** On every single request the system re-reads the account from the database
instead of trusting the session cookie. If the account has been deleted or set to
`inactive`, the session is cleared immediately.
**Who.** Applied automatically.
**Why useful.** An administrator can revoke access instantly. Without this, a deactivated
user would keep working until their cookie expired — up to 30 days.
**How it connects.** Makes the `status` field in §2.4 meaningful in real time.
**Evidence.** `app/auth.py:21-37`, registered at `app/__init__.py:158`.

### 2.4 User management

**What it does.** Administrators can add accounts, edit names and roles, reset passwords,
activate or deactivate accounts, and delete them.
**Who.** Administrator.
**Why useful.** Staff turnover is normal; access must be manageable without editing the
database by hand.
**How it connects.** Every action writes an audit entry.
**Evidence.** `app/admin.py:55` (list), `:70` (add), `:106` (edit), `:139` (reset password),
`:157` (activate/deactivate), `:184` (delete).
**Safeguard.** The system refuses to remove or deactivate the last active administrator
(`app/admin.py:39`), and re-creates one if a restored backup contains none
(`app/__init__.py:116-128`). The system cannot lock itself out.

---

## 3. The prediction workflow

### 3.1 Outbreak prediction for three crops

**What it does.** Predicts the most likely pest or disease and its expected severity for
**Rice, Mango or Eggplant**, from the month, growth stage and five environmental values.
**Who.** Agriculture Staff and Administrator.
**Why useful.** It is the system's purpose — turning weather conditions into an actionable
early warning.
**How it connects.** The centre of the workflow; everything else either feeds it or reports
on it.
**Evidence.** `app/routes.py:1110` (route), `:1147-1157` (dispatch to the right model per
crop).

### 3.2 Barangay-level input

**What it does.** The user selects one of Balanga's **25 barangays**. The list is derived
from the project's mapping data, and the submitted value is validated against it on the
server.
**Who.** Both roles.
**Why useful.** Lets results be located, filtered and mapped, so an officer can see which
areas are at risk.
**How it connects.** Feeds the barangay risk map on the dashboard and the History filters.
**Important distinction:** the barangay **locates** the prediction; it is **not** a model
input and does not influence the result.
**Evidence.** `app/routes.py:578` (list), `:561` (source), `:1137-1138` (validation).

### 3.3 Three weather input modes

**What it does.** Offers three ways to supply the environmental values:

| Mode | Behaviour |
|---|---|
| **Manual** (default) | The user types all five values. |
| **Current** | Fetches recent conditions from the Visual Crossing Timeline API for Balanga and fills the form. |
| **Historical** | Reads a chosen year and month from the project's own monthly weather dataset (2014–2024). |

**Who.** Both roles.
**Why useful.** Staff can assess a real current situation, replay a historical month, or
explore a hypothetical scenario, without leaving the page.
**How it connects.** Whichever mode is used, the *same* five values reach the *same* model.
The mode is recorded as provenance so a reader knows where the numbers came from.
**Evidence.** `templates/predict.html:99,107,115` (the three options),
`app/routes.py:1479` (`/api/weather`), `app/weather_service.py`, `app/weather_providers.py`,
`static/js/predict_weather.js`.

**Three integrity properties worth stating:**

1. **The weather mode never reaches a model.** It is metadata, assembled after the
   prediction has been computed (`app/routes.py:1194-1202`).
2. **Rainfall is never estimated.** If the online service returns an incomplete set of days,
   the rainfall field is left blank rather than filled with a guess
   (`app/weather_providers.py:336-345`).
3. **Historical mode does not substitute.** If the requested year and month are not in the
   dataset, it reports that plainly instead of quietly returning a different year
   (`app/weather_providers.py:162-169`).

### 3.4 Prediction review before submission

**What it does.** Intercepts the first submission and shows a summary of everything entered,
so the user can confirm or go back and correct it.
**Who.** Both roles.
**Why useful.** Environmental values are easy to mistype, and a wrong decimal point produces
a confidently wrong forecast. This is the last chance to notice.
**How it connects.** Sits between the form and the prediction service; the submitted data is
unchanged by it.
**Evidence.** `static/js/predict_review.js`, loaded at `templates/predict.html:909`; the
display data comes from `model_metadata.prediction_review_meta()` (`app/routes.py:1243`).

### 3.5 Server-side input validation

**What it does.** Independently of the browser, the server checks that humidity is between
0 and 100, that maximum temperature is not below minimum, that rainfall is not negative, and
that the crop and barangay are recognised values.
**Who.** Applied automatically.
**Why useful.** Browser validation can be bypassed; the model must never receive impossible
inputs.
**How it connects.** Runs before any model is loaded.
**Evidence.** `app/routes.py:1129-1138`.

### 3.6 Out-of-distribution warning

**What it does.** Compares the submitted values against the range of values the model was
actually trained on. If something falls outside that range, the result is shown with a
visible reliability warning.
**Who.** Both roles.
**Why useful.** A model asked about conditions it has never seen will still answer
confidently. This tells the user when that is happening.
**How it connects.** Attached to the result, then displayed above it.
**Critically:** the warning **never overrides the model**. The prediction is still produced
and shown; only a caution is added. This is stated in the code itself.
**Evidence.** `src/ood_check.py:10-14` (the non-override statement), `:46-89` (the check),
`src/predict.py:379`, `src/predict_crops.py:146,227`, displayed at
`templates/predict.html:310-315`. Ranges come from `models/training_ranges.json`.

---

## 4. Results and decision support

### 4.1 The prediction result

**What it does.** Presents the predicted pest or disease, whether it is classed as a pest or
a disease, the model's confidence, the severity with a colour-coded risk level, the
alternative classes the model also considered, a plain-language explanation, and a
recommended action.
**Who.** Both roles.
**Why useful.** A bare class name is not decision support. The confidence tells staff how
firm the answer is; the explanation lets them sanity-check it against what they can see in
the field; the recommendation tells them what to do next.
**Evidence.** `templates/predict.html:348-355` (severity), `:366-376` (pest and confidence),
`:390` (advice), `:557-564` (alternatives), `:583-593` (explanation).

### 4.2 Explanation of the reasoning

**What it does.** Generates plain-language statements about why the conditions are or are
not favourable — the humidity band, the temperature level, the daily temperature range, the
season, the rainfall level, and the vulnerability of the selected growth stage.
**Who.** Both roles.
**Why useful.** It makes the system checkable rather than an oracle. A farmer who disagrees
with the reasoning can weigh it against field observation.
**How it connects.** Built from the same inputs the model used.
**Evidence.** `src/predict.py:207-304` (rice); `src/rule_based.py:171,466` (mango and
eggplant).
**Honest limitation:** these bullets are rule-written descriptions of the conditions, not a
mathematical decomposition of the model's decision. They explain *the situation*, not the
tree's internal path. See §9.4.

### 4.3 Recommended action

**What it does.** Selects a specific recommendation based on the predicted pest and the
severity — a different action for Low, Moderate and High.
**Who.** Both roles.
**Why useful.** Converts a prediction into something a farmer can act on.
**Evidence.** `src/predict.py:41-135` (rice advice by pest and severity),
`app/routes.py:587-597` (severity-level action note), `src/rule_based.py` (mango, eggplant).

### 4.4 Model transparency card

**What it does.** Shows, alongside the result, which algorithm produced it, which model
version, and whether the deployed model still matches the current dataset. For rice it names
both sub-models separately, because rice uses two different algorithms.
**Who.** Both roles.
**Why useful.** It is the difference between "the computer says Stem Borer" and a
traceable, defensible result.
**How it connects.** Reads the model registry for version information.
**Notable property:** the algorithm name is read from the **live model file**, not written
into the page as text. If the deployed model changed, the label would change with it and
could not silently become wrong.
**Evidence.** `app/model_metadata.py:140-191` (the resolver), `:196-291` (the card data).

---

## 5. Records and monitoring

### 5.1 Prediction history

**What it does.** Lists every stored prediction, newest first, 20 per page, filterable by
crop, barangay and severity, with summary statistics for the filtered set. Includes a
client-side text search and buttons to export to CSV and Excel.
**Who.** Both roles.
**Why useful.** Turns isolated forecasts into a record that can be reviewed, reported and
handed to decision-makers.
**How it connects.** Reads the `predictions` table directly.
**Evidence.** `app/routes.py:1370` (route), `:1395-1398` (query), `:1401-1422` (statistics),
`templates/history.html:124` (search), `:128,131` (exports).
**Limitation:** the export covers the rows currently displayed, not the entire filtered
result set. See §9.2.

### 5.2 Dashboard

**What it does.** Presents an operational overview: prediction counts, distribution by month
and severity, per-crop model performance figures, feature importance for each crop, a
barangay risk summary, and seasonal advisory context.
**Who.** Both roles.
**Why useful.** Gives an at-a-glance picture of the situation and of how well the models are
performing, without reading raw records.
**How it connects.** Aggregates the `predictions` table and reads the stored metric reports.
**Evidence.** `app/routes.py:1246-1331`; metrics loaded at `:476-481` and `:484-520`;
live algorithm labels at `:1285-1286`.
**Design property:** when the database has no predictions yet, the charts fall back to
showing the training data distribution rather than displaying an empty page
(`app/routes.py:1257-1261`).

---

## 6. Analysis and intelligence

### 6.1 Trends and Forecast

**What it does.** An interactive analysis page: filterable trend charts, a linear-regression
trend line, a seasonal (SARIMA) forecast, a decision-tree outlook, a month-by-class heatmap,
wet/dry season comparison, and a scenario comparison mode.
**Who.** Both roles.
**Why useful.** Moves from "what is the risk today" to "how does risk behave across the
year", which is what planning requires.
**Evidence.** `app/routes.py:1062-1105`, `static/js/analytics_dashboard.js`.
**Disclosure built into the page:** it presents forecasts as scenarios on a largely
synthetic dataset and says so on the page itself, rather than presenting them as validated
predictions.

### 6.2 Interactive barangay map

**What it does.** A Leaflet map of Balanga's barangay boundaries with flood-hazard overlays
(5-, 25- and 100-year), which can be cross-referenced with predicted risk.
**Who.** Both roles.
**Why useful.** Risk is geographic; a map communicates it in a way a table cannot.
**Evidence.** `static/js/analytics_dashboard.js:534-535`, GeoJSON in `static/gis/`.

### 6.3 Crop Intelligence

**What it does.** A historical view per crop, drawing on two clearly separated sources:
official government outbreak records, and the project's own observation dataset. Each
visualisation carries a badge naming its source.
**Who.** Both roles.
**Why useful.** Lets a reader see which conclusions rest on official records and which rest
on generated data — an integrity feature as much as an analytical one.
**Evidence.** `app/routes.py:1334-1362`, `static/js/crop_intelligence.js`.

---

## 7. Administration — the CRISP-DM modules

Nine administrator modules, each corresponding to a phase of the CRISP-DM methodology. All
are **Administrator only**. Modules marked *read-only* compute and display; they never
modify data or models.

### 7.1 Dataset Management

**What it does.** Lists the four managed datasets with their record counts and status;
allows browsing, adding, editing and deleting rows; importing a replacement CSV; exporting;
and downloading a report of rejected rows.
**Why useful.** Lets the datasets be maintained without a developer or a database tool.
**How it connects.** Feeds everything downstream — changing a dataset marks its model as
needing retraining.
**Evidence.** `app/admin.py:214,238,278,294,311,328,368,402`.

### 7.2 Dataset validation and preparation

**What it does.** On import, checks the file against the expected column contract, coerces
types, removes duplicates, re-derives the engineered columns, and separates valid rows from
invalid ones — keeping the valid rows and producing a downloadable report of what was
rejected and why. A backup is taken before any change.
**Why useful.** A single malformed row can corrupt a training run. This makes the failure
visible and recoverable instead of silent.
**Evidence.** `app/dataset_validation.py`, `prepare()` at `:285`; backups at
`app/datasets.py:321-336`; rejected reports at `:455-464`.

### 7.3 Dataset Intelligence *(read-only)*

**What it does.** A per-dataset health report: profile, completeness, quality checks,
coverage, statistics, and a column dictionary.
**Why useful.** Answers "is this dataset fit to train on?" before time is spent training.
**Evidence.** `app/admin.py:227,391`; engines `app/dataset_profile.py`,
`app/dataset_dictionary.py`.

### 7.4 Data Understanding — EDA *(read-only)*

**What it does.** An interactive exploratory data analysis across 14 computed sections per
dataset, including distributions and a correlation heatmap.
**Why useful.** The CRISP-DM Data Understanding phase, made inspectable rather than asserted.
**Evidence.** `app/admin.py:418,425`; engine `app/eda_analysis.py`.

### 7.5 Data Preparation *(read-only)*

**What it does.** Documents the actual preparation pipeline in 16 sections: the pipeline map,
cleaning steps, the feature-engineering registry, feature selection, target definition,
leakage checks, readiness and lineage.
**Why useful.** Makes the preparation reproducible and defensible, which is exactly what a
thesis panel asks about.
**Evidence.** `app/admin.py:442,448`; engine `app/data_preparation_analysis.py`.

### 7.6 ML Management

**What it does.** The only place models are trained. Offers six tasks (EDA, preprocessing,
feature engineering, train rice, train crops, evaluate) with a live console, a step timeline
and timers driven by real log output. Takes a backup before every run, verifies the expected
outputs afterwards, and restores the previous state if the run fails.
**Why useful.** Training is the highest-risk operation in the system; this makes it
observable and reversible.
**How it connects.** On success, archives the model set and registers a new active version.
**Evidence.** `app/admin.py:844,870,878,886`; engine `app/mlops.py`; backup at
`app/mlops.py:431-444`; verification at `:472-522`.

### 7.7 Model Understanding *(read-only)*

**What it does.** 16 sections per model track: metrics, per-class performance, confusion
matrices, feature importances, hyperparameters, training history and comparison results.
**Why useful.** Supports the Evaluation phase and answers panel questions about why a model
performs as it does.
**Evidence.** `app/admin.py:482,494,505,520`; engine `app/model_analysis.py`.

### 7.8 Prediction Intelligence *(read-only)*

**What it does.** Takes any stored prediction and explains it in 10 sections — the inputs,
the applicable feature importances, the model's reliability for that class, and the nearest
comparable records in the training data.
**Why useful.** Lets a specific past result be defended in detail.
**Critical property:** it never loads a model file and never re-runs a prediction. It
explains the stored record using stored evidence, so opening it cannot change anything.
**Evidence.** `app/admin.py:546,552,560,572`; engine `app/prediction_analysis.py`.

### 7.9 Research Validation *(read-only)*

**What it does.** Aggregates the outputs of the other modules into a research readiness
assessment across six validation checks.
**Why useful.** Consolidates the thesis evidence in one place.
**Evidence.** `app/admin.py:604,610,619`; engine `app/research_analysis.py`.

### 7.10 System Excellence *(read-only)*

**What it does.** A deployment-readiness report across 10 sections: health checks, database
integrity, configuration, documentation inventory and release status.
**Why useful.** Confirms the system is in a demonstrable state before a defence.
**Evidence.** `app/admin.py:644,650,658,672`; engine `app/system_health.py`.

### 7.11 Audit Log

**What it does.** A filterable, paginated view of every recorded action.
**Why useful.** The accountability record, readable without database tools.
**Evidence.** `app/admin.py:925`.

### 7.12 Backup and restore

**What it does.** Creates a consistent snapshot of the database while the application is
running, lists and downloads existing backups, and restores an uploaded database file after
validating that it is a genuine SQLite database containing the expected structure. A
pre-restore snapshot is taken automatically, and the restore requires typing a confirmation.
**Why useful.** The safety net for every other administrative operation.
**Evidence.** `app/admin.py:729,734,747,789`; validation at `:759-780`; snapshot at
`:715-726` using SQLite's online backup API.

### 7.13 Report exports

**What it does.** Generates downloadable reports from the Model Understanding, Prediction
Intelligence, Research Validation and System Excellence modules, in Markdown or CSV.
**Why useful.** Produces evidence that can be pasted into the thesis document.
**Evidence.** `app/admin.py:520,572,619,672`. Each export writes an audit entry.

---

## 8. System support features

### 8.1 Contextual help popovers

**What it does.** Any element marked with a help key shows an explanatory popover on demand,
served from a central registry. The system defines **60 help topics**.
**Who.** Both roles.
**Why useful.** Terms like "cross-validation", "calibration" and "confusion matrix" appear
throughout the interface; agricultural staff should not need a statistics background to read
their own dashboard.
**Evidence.** `app/routes.py:1454-1477` (`/api/help`, with caching), registry
`app/help_registry.py`, client `static/js/info_popover.js`.

### 8.2 Bilingual farmer-facing content

**What it does.** An English/Filipino toggle. **29 of the 60 help topics carry a Filipino
translation**, along with the interface text on farmer-facing pages.
**Who.** Both roles.
**Why useful.** The intended users are local agricultural staff and farmers in Bataan.
**Evidence.** `static/js/main.js:18` (dictionary), `:1489-1535` (the swap engine);
`app/routes.py:1189-1191` (translation keys for generated advice).
**Scope, stated honestly:** the Filipino coverage is for *farmer-facing* content —
prediction, results, history, dashboard, about. The administrative and statistical modules
remain in English by deliberate decision, recorded at `app/help_registry.py:18-20`. This is
a scoping choice, not an incomplete translation.

### 8.3 Programmatic API

**What it does.** Provides `/api/predict`, `/api/weather`, `/api/help` and
`/api/analytics/crop-modules` as JSON endpoints. All require a valid session.
**Why useful.** Lets the analytics page compute model outlooks without page reloads.
**Evidence.** `app/routes.py:1514,1479,1454,1556`.
**Limitation:** `/api/predict` is a lighter path than the form — it does not validate crop
or barangay against the whitelists, defaults maximum and minimum temperature if omitted, and
**does not save to the database**. It is for internal page use, not a public API. See §9.5.

---

## 9. Known limitations

Stated so that the feature list is not read as a claim of completeness.

**9.1 Prediction confidence is only partly stored.** The database keeps the pest confidence
but not the severity confidence, and does not record whether a result came from a model or a
rule-based fallback. The History page therefore cannot distinguish these after the fact; a
fallback row simply shows an empty confidence.

**9.2 History export covers the current page only.** The CSV and Excel buttons gather the
rows visible in the table, so an export after filtering returns the displayed page, not the
whole filtered set.

**9.3 Frontend libraries load from a CDN.** Bootstrap, Chart.js and Leaflet are loaded from
the internet rather than bundled. The application will run offline but will lose its styling
and charts. This matters for a defence in a room without reliable internet, and is worth
preparing for.

**9.4 Explanations describe conditions, not model internals.** The explanation bullets are
generated by rules over the same inputs, not derived from the trained model's decision path.
They are honest descriptions of why conditions are favourable, not a mathematical
attribution.

**9.5 The JSON prediction endpoint is weaker than the form.** See §8.3.

**9.6 One rice class has no specific advice.** Bacterial Leaf Blight is a class the rice
model can predict, but it has no dedicated advice entry, so it falls back to generic
guidance. Writing agronomic advice is a subject-matter decision and was deliberately not
invented for this documentation.

**9.7 Generated report exports are not cleaned up.** Exported reports are written to the
operating system's temporary folder and streamed to the browser; the temporary files are
never deleted.

**9.8 One orphaned template exists.** `templates/eggplant.html` is not served by any route
and is not included by any other template. It is a legacy artifact, left in place rather
than deleted during a documentation task.

---

## 10. Future enhancements — NOT implemented

Nothing in this section exists in the system. It is recorded as future work only.

1. **Field outcome recording** — letting staff record what was actually observed after a
   prediction, so accuracy against reality could be measured. This is the single most
   valuable addition the system could receive, because it would convert the models from
   rule-distilled to field-validated.
2. **A client-server database** — if PestDSS were extended beyond one municipality, SQLite's
   single-writer model would need replacing.
3. **Database indexes** — not needed at the present scale, but appropriate if predictions
   grew into the hundreds of thousands.
4. **Full-set history export** — exporting the entire filtered result rather than the
   displayed page.
5. **Bundled frontend libraries** — removing the CDN dependency for offline operation.
6. **Independent model versioning for mango and eggplant** — they currently share one track
   and must be retrained together.
7. **Severity confidence and prediction-source persistence** — storing enough to
   distinguish a model result from a fallback in history.
8. **Filipino translation of the administrative modules** — currently English by design.

---

## Part 13 Checklist

- [x] Verified every listed feature against source code before including it
- [x] Gave what it does, who can use it, why it is useful, and how it connects — throughout
- [x] Provided a code reference for every feature
- [x] Documented authentication and role-based access control — §2
- [x] Documented prediction for all three crops, with their real differences — §3.1
- [x] Documented barangay input and clarified it is not a model input — §3.2
- [x] Documented all three weather modes and their integrity properties — §3.3
- [x] Documented the review modal, validation and out-of-distribution warning — §3.4–3.6
- [x] Documented results, explanation, recommendation and the transparency card — §4
- [x] Documented history, dashboard, analytics, crop intelligence — §5, §6
- [x] Documented all administrator modules and marked which are read-only — §7
- [x] Documented help popovers and stated the true bilingual scope — §8
- [x] Listed no unimplemented feature as implemented — §10 is clearly separated
- [x] Recorded known limitations honestly — §9
