# Part 2 — The User Role (Agriculture Staff)

> **PestDSS Developer Training Guide — Part 2 of 13**
> Everything a normal (non-administrator) account can do, page by page, button by
> button. Verified against the running application on **2026-07-23** using the
> seeded `staff1` account.

---

## Table of Contents

1. [Who This Part Is About](#1-who-this-part-is-about)
2. [The Login Page](#2-the-login-page--login)
3. [Home](#3-home--)
4. [Predict — The Core Page](#4-predict--predict-)
5. [Dashboard](#5-dashboard--dashboard)
6. [Trends & Forecast](#6-trends--forecast--analytics-)
7. [Crop Intelligence](#7-crop-intelligence--crop-intelligence)
8. [History](#8-history--history)
9. [About](#9-about--about)
10. [Logout](#10-logout--logout)
11. [The 403 Page](#11-the-403-page)
12. [Global Features on Every Page](#12-global-features-on-every-page)
13. [Complete Button Summary](#13-complete-button-summary)
14. [Common Mistakes Checklist](#14-common-mistakes-checklist)
15. [Thesis Defense Notes](#15-thesis-defense-notes)

---

## 1. Who This Part Is About

A **user** account (`role = 'user'`, labelled **"Agriculture Staff"** in the
interface) has **full decision-support capability** and **zero administration
capability**.

### What they can reach

| Page | Route | Access |
|---|---|---|
| Login | `/login` | Yes |
| Home | `/` | Yes |
| **Predict** | `/predict` | Yes |
| Dashboard | `/dashboard` | Yes |
| Trends & Forecast | `/analytics` | Yes |
| Crop Intelligence | `/crop-intelligence` | Yes |
| History | `/history` | Yes |
| About | `/about` | Yes |
| Logout | `/logout` | Yes |
| Anything under `/admin/*` | — | **403 Forbidden** |

**Verified live with `staff1`:**

```
200  /dashboard
200  /predict
403  /admin/datasets
403  /admin/ml
403  /admin/eda
403  /admin/ml/status
```

### The one-sentence summary of the user role

> **A user writes exactly one thing to the system — predictions. Everything else
> they touch is read-only.**

### Route and blueprint

All DSS pages live in the `main` blueprint (`app/routes.py`). The blueprint has
a single guard:

```python
@main.before_request
def _require_login():
    if g.get('user') is not None:
        return None
    if request.path.startswith('/api/'):
        return jsonify({'status': 'error',
                        'message': 'Authentication required'}), 401
    return redirect(url_for('auth.login', next=request.path))
```

HTML pages redirect to login and remember where you were going. API paths return
a JSON `401` instead, so a client-side `fetch()` can handle expiry cleanly.

---

## 2. The Login Page — `/login`

### Purpose

Authenticate the account and establish a session. This is the gate for the entire
system — nothing else is reachable without passing it.

### When to use it

At the start of every session, after a logout, and after a database restore
(which may sign you out).

### Files and route

| Item | Location |
|---|---|
| Route | `auth.login` — `app/auth.py`, `GET,POST /login` |
| Template | `templates/login.html` |
| JavaScript | `static/js/login.js` (password show/hide toggle only) |

### Form fields

| Field | Name | Notes |
|---|---|---|
| Username | `username` | Case-**insensitive** lookup (`COLLATE NOCASE`) |
| Password | `password` | Has an eye icon to reveal the text |
| Remember me | `remember` | Checkbox |

There is also a hidden mechanism: if you were redirected here from a protected
page, the form action carries `?next=/that/page`.

### What happens when you press "Sign In"

```
POST /login
 │
 ├─ 1. Read username, password, remember from the form
 │
 ├─ 2. SELECT * FROM users WHERE username = ? COLLATE NOCASE
 │
 ├─ 3. check_password_hash(stored_hash, submitted_password)
 │
 ├─ 4a. NO MATCH
 │      → log_action('Login', status='Failed',
 │                    details='Invalid username or password')
 │      → flash "Invalid username or password." (red)
 │      → redisplay the form
 │
 ├─ 4b. MATCH but status != 'active'
 │      → log_action('Login', status='Failed', details='Account inactive')
 │      → flash "This account has been deactivated. Please contact your
 │                administrator." (orange)
 │
 └─ 4c. SUCCESS
        → session.clear()          ← session-fixation guard, runs FIRST
        → session['user_id'], ['username'], ['role'] = …
        → session.permanent = remember
        → log_action('Login')      ← audit row, status Success
        → flash "Welcome, <Full Name>!" (green)
        → redirect to _safe_next(next) or /dashboard
```

### Expected outputs

| Outcome | Result |
|---|---|
| Success | Redirect to `/dashboard` (or your original destination) + green welcome flash |
| Wrong credentials | Same page, red flash, **audit row written** |
| Deactivated account | Same page, orange flash, **audit row written** |

### Behind the scenes — four security details worth knowing

**1. Failed logins are audited too.** Both failure branches call `log_action`
with `status='Failed'`. You can therefore see brute-force attempts in the Audit
Log.

**2. Session fixation is prevented.** `session.clear()` runs *before* the new
identity is written, so a pre-existing session ID cannot be reused.

**3. Open redirects are blocked.** `_safe_next()` accepts a target only if it
starts with a single `/` and not `//`:

```python
def _safe_next(target):
    if target and target.startswith('/') and not target.startswith('//'):
        return target
    return None
```

`?next=//evil.com` is silently discarded and you land on `/dashboard`.

**4. Session lifetime.**
- "Remember me" checked → `session.permanent = True` → the session lives **30 days**
  (`PERMANENT_SESSION_LIFETIME = timedelta(days=30)`).
- Unchecked → the session dies when the browser closes.

### Live account revocation

`load_logged_in_user()` runs as an app-wide `before_request` on **every single
request**. It re-reads the user row from the database each time:

```python
if user is None or user['status'] != 'active':
    session.clear()
    g.user = None
    return
```

If an administrator deactivates or deletes an account mid-session, that user is
signed out on their **very next click** — not at next login.

### Limitations

| Limitation | Honest framing |
|---|---|
| No rate limiting, no account lockout | Brute force is possible. Out of scope for a single-machine municipal deployment; every attempt is audited. |
| "Forgot password?" is a tooltip, not a feature | Deliberate design: only an administrator can reset a password (User Management → Reset Password). |
| No email verification, no 2FA | Not in scope. |
| Plain Flask signed-cookie sessions | No Flask-Login dependency; `before_request` loads the user. |

### Common mistakes

- Typing the password into the username field — the error message is identical
  either way, by design (it does not reveal whether a username exists).
- Expecting `/` (Home) to work while logged out. It does not; the blueprint guard
  redirects.
- Assuming a deactivated user stays signed in until their session expires. They
  do not.

---

## 3. Home — `/`

### Purpose

Orientation and capability overview. A landing page so the application does not
open directly on a form.

### When to use it

Rarely. In a demonstration, skip it and go straight to Predict.

### Files and route

| Item | Location |
|---|---|
| Route | `main.index` — `app/routes.py`, `GET /` |
| Template | `templates/index.html` |

### Backend processing

Literally one line:

```python
@main.route('/')
def index():
    return render_template('index.html')
```

No database query, no model call, no computation.

### Outputs

Static content only:

- **System Capabilities** — Weather-Based Prediction, Risk Level Assessment,
  Explainable Predictions, Crop Intelligence, PAGASA Climate Data
- **CRISP-DM Methodology** diagram
- **Monitored Pests** list

### Limitations

Purely informational. Nothing on this page reflects live system state — the
counts and descriptions are hardcoded template content.

### Common mistake

Treating this page as evidence of live capability. It is marketing copy; the
Dashboard is the live view.

---

## 4. Predict — `/predict` ⭐

**This is the core page of the entire thesis. Master it first.**

### Purpose

Generate one outbreak prediction and log it. This is the **only page in the whole
system that creates a prediction record**.

### When to use it

Every time a field decision is needed, and at the start of every demonstration
(make 2–3 predictions so the Dashboard, History and map have fresh data).

### Files and route

| Item | Location |
|---|---|
| Route | `main.predict_view` — `app/routes.py`, `GET,POST /predict` |
| Template | `templates/predict.html` |
| Rice inference | `src/predict.py` |
| Crop inference | `src/predict_crops.py` |
| Fallback rules | `src/rule_based.py` |
| Feature logic | `src/feature_engineering.py` |
| OOD check | `src/ood_check.py` |
| Taxonomy | `src/pest_taxonomy.py` |
| Models | `models/*.pkl` |
| OOD envelopes | `models/training_ranges.json` |
| Barangay list | `static/gis/balanga_barangays.geojson` |

### 4.1 The form — nine inputs

| # | Field | Form name | Type | Where the options come from |
|---|---|---|---|---|
| 1 | Crop Type | `crop_type` | dropdown | `CROP_TYPES = ['Rice','Mango','Eggplant']` |
| 2 | Barangay | `barangay` | dropdown | **25 official names** read from the GeoJSON by `get_barangays()` |
| 3 | Month | `month` | dropdown | January–December |
| 4 | Average Temperature (°C) | `temp` | number, step 0.1, min 15, max 45 | you |
| 5 | Maximum Temperature (°C) | `tempmax` | number | you |
| 6 | Minimum Temperature (°C) | `tempmin` | number | you |
| 7 | Humidity (%) | `humidity` | number, min 0, max 100 | you |
| 8 | Rainfall (mm, **monthly total**) | `rainfall` | number | you |
| 9 | Growth Stage | `growth_stage` | dropdown | **changes with the crop** |

### 4.2 Growth stages change with the crop

The dropdown is repopulated client-side from a JSON data island produced by
`GROWTH_STAGES_BY_CROP`:

| Crop | Stages |
|---|---|
| **Rice** | Vegetative · Tillering · Booting · Heading · Flowering · Ripening |
| **Mango** | Vegetative · Flowering · Fruiting · Harvesting |
| **Eggplant** | Transplanting · Vegetative · Flowering · Fruiting · Harvesting |

### 4.3 The Humidity Risk Guide

A small helper panel below the form restates the thresholds the model actually
uses (`feature_engineering.classify_humidity`):

| Humidity | `humidity_risk` value | Level |
|---|---|---|
| below 70 % | 0 | Low |
| 70 – 84 % | 1 | Moderate |
| 85 % and above | 2 | High |

### 4.4 Nothing is auto-filled

**Critical point for the defense.** The code comment in `app/routes.py` is
explicit:

> *"Standardized environmental inputs — all entered manually by the user for every
> crop (NOT auto-filled from PAGASA climatology)."*

PAGASA figures appear **only after** the prediction, as displayed context. If
asked *"does the system cheat by injecting climate averages?"* — no. All six
environmental values come from the user.

### 4.5 What happens when you press "Predict Outbreak"

```
POST /predict
 │
 ├─ STEP 1 — Parse and validate  (app/routes.py)
 │    humidity must be 0–100        else "Humidity must be between 0 and 100."
 │    tempmax must be >= tempmin    else "Max temperature must be ≥ min temperature."
 │    rainfall must be >= 0         else "Rainfall must be ≥ 0 mm."
 │    crop_type must be in CROP_TYPES
 │    barangay must be in get_barangays()
 │    ↳ ANY failure: `error` is set, `result` stays None, NOTHING is saved
 │
 ├─ STEP 2 — Dispatch to the right model
 │    Rice     → predict.predict()                  Decision Tree
 │    Mango    → predict_crops.predict_mango_ml()   Random Forest
 │    Eggplant → predict_crops.predict_eggplant_ml() Random Forest
 │
 ├─ STEP 3 — Inside the predictor
 │    a. build_inference_row()  ← the SAME function used during training
 │         derives temp_range, humidity_risk, season, growth_stage_enc
 │         → 10 features, reordered to match feature_cols.pkl
 │    b. pest_model.predict(X)      → class index
 │       pest_model.predict_proba(X) → probability per class
 │    c. severity_model.predict(X) + predict_proba(X)
 │    d. advice   = curated dict lookup  [pest][severity]
 │    e. explanation = _build_explanation(...) bullets
 │    f. ood_check.check_inputs() vs models/training_ranges.json
 │
 ├─ STEP 4 — attach_outbreak_type(result)
 │    adds outbreak_type ('Pest'|'Disease'), outbreak_type_detail
 │    (e.g. 'Fungal Disease'), outbreak_agent (e.g. 'Pyricularia oryzae'),
 │    and labels every entry in the probability breakdown
 │
 ├─ STEP 5 — _get_pagasa_advisory(month) + PAGASA_MONTHLY[month]
 │
 ├─ STEP 6 — Compute i18n keys for the Filipino translation of dynamic text
 │
 └─ STEP 7 — _save_prediction(...)
      INSERT INTO predictions (crop_type, barangay, month, temp, tempmax,
        tempmin, humidity, rainfall, growth_stage, predicted_pest,
        severity, confidence, predicted_by)
      ↑ predicted_by = session['username']
      ↑ confidence   = result['pest_confidence']   (NOT severity confidence)
```

### 4.6 What you see afterwards — six blocks, top to bottom

#### Block 1 — Out-of-distribution banner (conditional)

Appears only when `ood_warning` is `True`:

> *"Some inputs are outside the climate ranges represented in the training data —
> humidity (45.0 %; trained range 55.0–98.0 %). The prediction below is still
> produced by the machine-learning model, but its reliability may be reduced for
> these out-of-range conditions."*

**The most important sentence in the whole page:** *the prediction is still
produced by the model.* The OOD check is a **disclosure**, never an override. It
never changes the class, the severity, or the confidence.

#### Block 2 — Predicted Outbreak Assessment

Two tiles side by side, plus a recommendation:

| Tile | Contents |
|---|---|
| **Overall Outbreak Risk** | The model's predicted severity (Low/Moderate/High), colour-coded, with the severity model's own confidence |
| **Most Likely Pest or Disease** | The model's predicted class, a **Pest / Disease taxonomy badge** (e.g. "Fungal Disease"), and the pest model's confidence |

Below them:

- **Decision-Support Recommendation** — the curated advice text for that exact
  pest × severity combination
- **Uncertainty disclaimer** — *"This is an advisory machine-learning estimate
  from environmental conditions — it indicates elevated risk, not a guaranteed
  outbreak. Confirm in the field before acting."*

The card header carries a badge: green **"ML Output"** or orange **"Rule
Fallback"**.

#### Block 3 — PAGASA Climate Context

The official monthly normals for the month you chose, from the hardcoded
`PAGASA_MONTHLY` table (source: PAGASA CLIMAP, *City of
Balanga_municipal_monthly.csv*): average rainfall, max temp, min temp, plus a
seasonal advisory sentence.

Advisory thresholds (`_get_pagasa_advisory`):

| Monthly rainfall | Message |
|---|---|
| ≥ 400 mm | "PEAK WET SEASON … conditions strongly favor Brown Planthopper, Leaf Folder, and fungal disease outbreaks." |
| ≥ 100 mm | "MODERATE rainfall … wet season pest pressure is building." |
| ≥ 30 mm | "transitioning between seasons … monitor for stem borer and green leafhoppers." |
| < 30 mm | "DRY SEASON … low rainfall reduces fungal disease risk, but insect pests remain active." |

#### Block 4 — Seasonal Outbreak Context

A pest-specific seasonality note. For example, for Stem Borer:

> *"Stem Borer is the most documented outbreak pest in Balanga City. Official
> Agriculture Office records show wet season (WS) outbreaks every year from
> 2021–2025, with WS-2022 recording the highest area affected (42 HAS)."*

#### Block 5 — Top Pest / Disease Probabilities

The model's raw `predict_proba` output as bars, each annotated with its
Pest/Disease type.

- **Rice** shows the **top 3** classes.
- **Mango / Eggplant** show **all 5** classes, sorted descending.

#### Block 6 — Input Summary

Echoes your nine inputs plus the two derived values the model actually saw:
`temp_range` and `season` (Wet/Dry).

### 4.7 The rule-based fallback

Mango and Eggplant inference is wrapped in `try/except`:

```python
except Exception as e:
    result = _rule_mango(month, temp, humidity, growth_stage)
    result['method']          = 'Rule-Based Expert System (fallback)'
    result['model_backend']   = 'rule_fallback'
    result['is_ml']           = False
    result['fallback_reason'] = str(e)
    return result
```

If a `.pkl` is missing or corrupt, the request is served by `src/rule_based.py` —
the hand-written agronomic rules the Random Forests were distilled from.

**Every result is tagged so the runtime path is auditable:**

| Field | Machine learning | Fallback |
|---|---|---|
| `model_backend` | `'rf'` | `'rule_fallback'` |
| `is_ml` | `True` | `False` |
| `method` | `'Machine Learning (Random Forest)'` | `'Rule-Based Expert System (fallback)'` |
| `fallback_reason` | absent | the exception text |
| UI badge | green "ML Output" | orange "Rule Fallback" |

**Rice has no fallback.** If the Rice models are missing, you get:
*"Rice ML models not found. Please run run_pipeline.py first."*

**Consequence to remember:** rule-based results return
`pest_confidence = None`, so those rows are saved with a `NULL` confidence.
**14 of the 98 rows in the database are like this.** That is why the Research
Validation page reports "84 recorded predictions" while the Overview says 98.

### 4.8 Limitations

| Limitation | Detail |
|---|---|
| One prediction at a time | No batch upload, no CSV import of scenarios |
| **No delete button** | Once saved, a prediction is permanent. Only an administrator restoring a database backup can remove rows. |
| Barangay is stored but **not modelled** | The training data is not geo-tagged. Barangay only affects the map and the History filter — never the prediction. |
| Confidence saved is the **pest** confidence | `result.get('pest_confidence')` goes into the DB, not the severity confidence. Both are displayed on screen; only one is stored. |
| Advice is educational | Explicitly framed as monitoring guidance, not a professional prescription |
| No field validation loop | Nothing confirms whether the prediction was correct |

### 4.9 Common mistakes

1. **Entering rainfall as a daily figure.** The model was trained on **monthly
   totals** on the NASA POWER scale (values up to ~1,300 mm). Entering 5 mm for
   August produces an odd answer and is technically an out-of-distribution input.
2. **Max temperature below min temperature** → rejected with a clear error.
3. **Assuming barangay changes the prediction.** It does not.
4. **Expecting the "Rule Fallback" badge to mean an error occurred silently.** It
   means the models could not load — check `models/` immediately.
5. **Reading the confidence as accuracy.** It is the model's own probability for
   the chosen class, not a measure of real-world correctness.

---

## 5. Dashboard — `/dashboard`

### Purpose

Operational overview: what has been predicted so far, plus how the models
perform.

### When to use it

First page after login. Also the fastest sanity check after any retrain.

### Files and route

| Item | Location |
|---|---|
| Route | `main.dashboard` — `app/routes.py`, `GET /dashboard` |
| Template | `templates/dashboard.html` |
| Metric sources | `models/evaluation_results.json`, `models/crop_models_report.json` |
| Fallback data | `data/processed/features.csv` |

### Inputs

Two URL filters, exposed as dropdowns at the top:

- `?barangay=` — All, or any of the 25 official barangays
- `?crop=` — All, Rice, Mango, Eggplant

### Backend processing

```
1. load_evaluation()      → models/evaluation_results.json   (Rice metrics)
2. load_crop_models()     → models/crop_models_report.json   (crop metrics)
3. _load_db_chart_data(barangay, crop)
     5 parameterised SQL aggregates over `predictions`:
       monthly counts · pest counts · severity counts · recent 10 · total
4. IF total == 0:
     _load_training_chart_data()  → charts features.csv instead
     using_training_data = True   → the page shows a banner saying so
5. _barangay_risk_summary()   → latest prediction per barangay (MAX(id) join)
6. _build_dashboard_insights(...)
7. _build_pagasa_chart_data() + _build_outbreak_summary()
```

### Outputs

**Farmer insight strip** (`_build_dashboard_insights`):

| Metric | How it is computed |
|---|---|
| Most Active Pest | Top entry of the count-descending pest distribution |
| Highest-Risk Barangay | The barangay whose *latest* prediction has the highest severity rank |
| Highest-Risk Crop | The crop with the highest summed severity rank among the recent 10 |
| Active High Alerts | Count of `severity = 'High'` in the filtered set |
| Recommendation | Red if any High, orange if any Moderate, green otherwise |

**Other panels:**

- Recent predictions table (last 10)
- Pest distribution chart
- Severity distribution chart
- **Model Performance table** — all **six** sub-models with accuracy, precision,
  recall, F1 and cross-validation
- **Feature Importance** with a Rice / Mango / Eggplant selector
- **Official Balanga City outbreak records** panel — real government data
- **PAGASA monthly climate chart**
- **Barangay risk list**, sorted High → Moderate → Low, with empty barangays
  behind a "Show all" toggle

### The empty-database fallback

If the filtered prediction count is zero, the page charts `features.csv` instead
and sets `using_training_data = True`. The banner tells you plainly that you are
looking at training data, not predictions. **This is honest degradation, not a
silent substitution.**

### Limitations

- Charts show **prediction activity**, not verified outbreaks. Nobody has
  confirmed any of these in the field.
- "Highest-Risk Barangay" reflects only the *most recent* prediction per
  barangay, not an average.
- Barangays with no predictions are simply absent from the risk data — never
  fabricated.

### Common mistakes

- Reading the pest distribution as an **outbreak** frequency. It is a count of
  *predictions made*, which depends on which scenarios users chose to enter.
- Missing the "training data" banner and quoting those charts as prediction
  results.

---

## 6. Trends & Forecast — `/analytics` ⭐

**The most complex page in the system.**

### Purpose

Explore the historical observation records, and demonstrate forecasting
capability on them.

### When to use it

When asked *"what do the records actually show?"* or *"can the system
forecast?"*.

### Files and route

| Item | Location |
|---|---|
| Route | `main.analytics_view` — `app/routes.py`, `GET /analytics` |
| Template | `templates/analytics.html` (92 KB) |
| Client logic | `static/js/analytics_dashboard.js` |
| Statistics engine | `src/analytics.py` |
| Data | all three crop CSVs |
| Map layers | 5 GeoJSON files in `static/gis/` |
| Live API | `GET /api/analytics/crop-modules` |

### The server does five things before rendering

1. `analytics.build_all(min_end_year=2028)` — descriptive statistics + Linear
   Regression + SARIMA on the Rice table
2. `_build_dt_outbreak_outlook()` — feeds each calendar month's climatological
   means into the **existing** Rice Decision Tree for a 12-month outlook
3. `_build_executive_summary()` — combines the two
4. `analytics.build_crop_records()` — flattens all three crop CSVs into a flat
   JSON list for client-side filtering (**cached per process**)
5. `_barangay_prediction_history()` — real logged predictions keyed to GeoJSON
   polygon names

### Page structure

A jump-navigation strip at the top links to five anchors:
**Records · Patterns · ML Outlook · Forecast · Notes**

#### ① Explore the Records (`#t-records`)

Six filter dropdowns:

| Filter | Behaviour |
|---|---|
| Crop | drives the two below |
| Outbreak Type | Pest / Disease — options follow the crop |
| Specific Outbreak | options follow crop **and** type |
| Barangay | affects the **map only** |
| Month | season is derived automatically |
| Year | |

The Crop → Type → Specific cascade is driven by
`pest_taxonomy.CROP_OUTBREAKS`, so **invalid combinations never appear**.

Buttons: **Apply Filters** · **Reset** · **Export CSV** · **Export Excel**
(all client-side; no server round-trip, nothing saved).

#### ② Filtered Snapshot

Live tiles recomputed in the browser from the filtered records: Observations,
Most Observed Pest / Disease, Average Severity, Avg Rainfall, Avg Humidity, plus
a one-sentence narrative.

#### ③ Historical Analytics group

| Panel | Visible by default |
|---|---|
| Pest / Disease Frequency | Yes |
| Monthly Distribution | Yes |
| Yearly Trend | Collapsed |
| Wet vs Dry Season | Collapsed |
| **When Each Pest or Disease Is Most Active** (heatmap) | Yes, full width |
| Decision Support — Historical Outlook (advice tiles) | Yes |
| **Barangay Map & Flood Hazard Overlays** (Leaflet) | Yes |
| Compare Two Months | Collapsed |

The map draws the 25 barangay polygons and offers three optional flood-hazard
overlays: **5-year**, **25-year**, **100-year**. Clicking a barangay opens a
details panel showing its **genuine logged prediction history** — or an explicit
"no records" message. Nothing is fabricated for empty barangays.

#### ④ Forecast & Prediction group

**Machine Learning Outlook (`#t-ml`)** — 12 rows, one per calendar month, from
the **real trained models**, fetched from `/api/analytics/crop-modules`. Shows
predicted pest, "will an outbreak occur?" (Yes if Moderate/High), risk level,
and the model's own confidence. Also a **System-Wide Outlook** panel.

**Observation-Frequency Forecast (`#t-forecast`)** — two tabs:

| Tab | Method | Detail |
|---|---|---|
| Trend Direction | Linear Regression | trend index + 11 month dummies; reports slope, intercept, equation and in-sample R² |
| Seasonal (SARIMA) | `SARIMAX(1,1,0)(1,1,0)[12]` | first difference + seasonal difference, with 95 % confidence bands and AIC |

Each tab shows annual roll-up cards, a chart, a monthly table, and a plain
takeaway.

#### ⑤ Technical Notes & Methodology (`#methodNotes`)

Full academic disclosure, deliberately placed at the bottom so the records and
charts are reached first.

### Three design decisions that make this page defensible

**1. The forecast target is observation frequency, not hectares.**
`analytics.py` states it as a module constant:

> *"Every crop's Trend & Seasonal Pattern Projection now forecasts MONTHLY
> OBSERVATION FREQUENCY (records per month), never Area_Affected (hectares)."*

Never describe the output as "predicted hectares."

**2. No silent broadening.** If you filter to a pest with too few months of data,
the system **refuses** to forecast and shows a *[Broaden Analysis]* button. It
only widens the scope after the client sends `confirm_broaden=1`. The thresholds
are explicit:

- `FORECAST_MIN_MONTHS = 24` (at least two seasonal cycles)
- `FORECAST_MIN_ACTIVE = 12` (at least 12 months carrying a real observation)

**3. Inapplicable filters are reported, not ignored.** Month, Year and Barangay
cannot validly subset a monthly time series, so they appear in a `dropped` list
with a written reason — for example, *"historical pest records are not geo-tagged
at barangay level."*

### The reader ribbon

A colour legend at the top of the page:

> Green & blue = what the records actually show.
> Orange & red = **demonstration forecasts**, not guaranteed predictions.

Plus five category chips used throughout: **Historical observations · Machine-learning
output · Statistical projection · GIS / flood overlay · Decision-support advice.**

### Limitations

- Forecasts are **demonstration-only**, projected from a partly-synthetic
  history. Every module carries a `SOURCE_NOTE`.
- Charts cannot split by barangay — the records are not geo-tagged.
- The crops cover **different year ranges** (Rice 2019–2024; Mango and Eggplant
  2014–2024). The page states this rather than silently aligning them.
- SARIMA needs at least 24 monthly points; below that it reports unavailable.

### Common mistakes

- Saying *"the system forecasts 2028 outbreaks."* Say instead: *"it demonstrates
  a forecasting capability on the available hybrid history."*
- Expecting the charts to change when you pick a barangay. Only the map does.
- Interpreting a wide SARIMA confidence band as a bug. It is honest uncertainty
  on a short series.

---

## 7. Crop Intelligence — `/crop-intelligence`

### Purpose

The **historical / reference counterpart** to Trends & Forecast. Zero prediction,
zero models loaded.

### When to use it

The moment a panelist asks *"is any of this real data?"* — this is your evidence
page.

### Files and route

| Item | Location |
|---|---|
| Route | `main.crop_intelligence` — `app/routes.py`, `GET /crop-intelligence` |
| Template | `templates/crop_intelligence.html` |
| Client logic | `static/js/crop_intelligence.js` |
| Data | `OUTBREAK_RECORDS` (in `routes.py`) + `analytics.build_crop_records()` |

### Two disclosed data layers

**Layer 1 — Official Government Records (primary).**
Hardcoded in `app/routes.py` as `OUTBREAK_RECORDS`, sourced from the Balanga City
Agriculture Office document `balanga_outbreak_records.xlsx`:

| Crop | Pest | Action threshold | Typical season | Records |
|---|---|---|---|---|
| Rice | Stem Borer | 2 insects / sq.m. | Wet Season | WS-2021 to WS-2025 (31, 42, 26, 24, 15 ha) |
| Rice | Rice Bug | 3–4 insects / sq.m. | Wet Season | WS-2021 to WS-2025 (16, 23, 51, 42, 17 ha) |
| Eggplant | Fruit Borer | 6 larvae / plant | Dry Season | 4 periods, 2022–2025 (4, 3, 6, 5 ha) |
| Mango | Mango Hoppers | 51 insects / flower panicle | Dry Season | 5 periods, 2021–2024 (15, 18, 21, 17, 14 ha) |

**Layer 2 — Project Observation Dataset (enrichment).**
The same `build_crop_records()` and `crop_provenance()` used by Analytics,
grouped by the Pest/Disease taxonomy: Most Active Pests/Diseases, month × class
heatmap, seasonal activity, and a DSS answer strip.

### The critical UI feature: per-visualization source badges

Every chart on this page carries a badge stating which layer it came from. A
panelist can see at a glance which numbers are government records and which are
project observations. **This is the page that makes your data-honesty claim
visible rather than verbal.**

### Backend processing

`_build_outbreak_summary()` computes totals, peak and average hectares per
record set. Everything else is descriptive reuse of data the DSS already holds.
**No model is loaded or trained here.**

### Limitations

- The official records are hardcoded in Python, not read from a managed file.
  They are stable historical facts, but they cannot be edited through the UI.
- The Rice Bug class appears in the government records but is **not** a model
  class — the models do not predict it.

### Common mistake

Conflating the two layers. Always say which one you are pointing at.

---

## 8. History — `/history`

### Purpose

The complete, paginated, filterable log of every prediction ever made.

### When to use it

To show that predictions persist, to find an interesting row to explain, or to
review what a barangay has been assessed for.

### Files and route

| Item | Location |
|---|---|
| Route | `main.history` — `app/routes.py`, `GET /history` |
| Template | `templates/history.html` |

### Inputs

| Filter | Values |
|---|---|
| `?crop=` | All, Rice, Mango, Eggplant |
| `?barangay=` | All, or any of the 25 |
| `?severity=` | All, Low, Moderate, High |
| `?page=` | 20 records per page |

### Backend processing

Five parameterised SQL queries:

1. `COUNT(*)` over the filtered set
2. Paged `SELECT * … ORDER BY id DESC LIMIT 20 OFFSET ?`
3. `GROUP BY severity` for the counts
4. Top pest (`GROUP BY predicted_pest ORDER BY count DESC LIMIT 1`)
5. Top barangay (same pattern)

### Outputs

**Quick statistics — computed over the FULL filtered set, not just the visible
page:**

- Total
- Low / Moderate / High counts
- Top Pest
- Top Barangay

**Table columns:** timestamp · crop · barangay · month · temp · humidity ·
rainfall · growth stage · predicted pest · severity · confidence ·
**Predicted By**.

**Pagination** with page clamping — `?page=999` is clamped to the last page
rather than erroring.

### The `Predicted By` column

Added by a lightweight migration in `_init_db()`. Rows created before the
authentication layer existed keep `NULL` and render as **`—`**.

**In the current database, 97 of 98 rows show `—` and only 1 shows `admin`.**

Honest framing: *"User attribution was added together with the authentication
layer. Pre-authentication rows are left NULL rather than back-filled with a
guess."*

### Limitations

- **Read-only.** No edit, no delete, no export on this page (export lives on the
  Analytics page).
- No date-range filter — only crop, barangay and severity.
- No free-text search.

### Common mistakes

- Expecting a delete button. There isn't one, by design.
- Being surprised by a legacy `Corn` row. One prediction with
  `crop_type = 'Corn'` predates the removal of Corn from `rule_based.py`. Either
  delete it from the database before the defense or be ready to explain it.

---

## 9. About — `/about`

### Purpose

The written academic disclosure, inside the application.

### When to use it

When you would rather the **system** answered a methodology question than you.

### Files and route

| Item | Location |
|---|---|
| Route | `main.about` — `app/routes.py`, `GET /about` |
| Template | `templates/about.html` |

### Contents

- **Thesis Information**
- **System Architecture**
- **Engineered Features** — the 10 model inputs with their rationale
- **Input–Process–Output Model**
- **Technology Stack**

### Backend processing

`render_template('about.html')` only. No database, no computation.

### Limitation

Static content. If the models change, this page does not update automatically —
check it after any significant change.

---

## 10. Logout — `/logout`

### Purpose

End the session.

### What happens when you press it

```
GET /logout
 ├─ log_action('Logout', target=<username>)   ← audit row
 ├─ session.clear()
 ├─ flash "You have been signed out." (blue)
 └─ redirect to /login
```

**No confirmation step** — one click signs you out immediately.

---

## 11. The 403 Page

### When you see it

When a `user` account requests any `/admin/*` route.

### What it shows

`templates/403.html` — a shield icon, the heading *"403 — Access Restricted"*,
the message *"This page is reserved for system administrators of the Municipal
Agriculture Office. If you believe you need access, please contact your
administrator,"* and a single **Back to Dashboard** button.

### Implementation note

The handler is registered app-wide in `app/__init__.py` and is content-aware:

```python
@app.errorhandler(403)
def _forbidden(_err):
    if request.path.startswith('/api/'):
        return jsonify({'status': 'error',
                        'message': 'Administrator access required'}), 403
    return render_template('403.html'), 403
```

API paths get JSON; page requests get HTML.

---

## 12. Global Features on Every Page

### 12.1 The Help / Onboarding modal

A yellow **Help** button in the navigation bar opens a modal with a five-step
walkthrough:

1. Open the Predict Page
2. Select crop and environmental conditions
3. Generate outbreak prediction
4. Review recommendations and risk level
5. Explore Crop Intelligence and Dashboard sections

It has two shortcut buttons (**Go to Predict**, **View Crop Intelligence**) and a
**Do Not Show Again** option stored in the browser's localStorage.

### 12.2 The EN | FIL language toggle

Implemented entirely client-side in `static/js/main.js`:

| Mechanism | Attribute | What it swaps |
|---|---|---|
| Static text | `data-i18n="key"` | `innerHTML` |
| Input placeholders | `data-i18n-ph` | placeholder text |
| Severity words | `data-i18n-sev` | Low / Moderate / High |
| Season words | `data-i18n-season` | Wet / Dry |
| Python-generated text | `data-i18n-dynamic` | advice, seasonal context, PAGASA advisory |

For dynamic strings, `app/routes.py` computes translation keys at prediction
time — for example `advice-bph-high`, `seasonal-blast`, `pagasa-adv-7`.

**Honest limitation:** this is a **JavaScript dictionary, not server-side
internationalisation.** There is no Flask-Babel. If a Filipino key is missing,
the English text simply remains. Say so if pressed.

### 12.3 The navigation bar

Seven links for every logged-in user (Home · Predict · Crop Intelligence ·
Dashboard · Trends & Forecast · History · About), plus the Help button, the
account dropdown showing your full name and a role badge (**Administrator** or
**Agriculture Staff**), and the language toggle.

The **Administration** dropdown appears only for admins — cosmetic hiding on top
of the real server-side guard.

### 12.4 Flash messages

Every action that changes something produces a dismissible Bootstrap alert at the
top of the page, colour-coded: green (success), red (danger), orange (warning),
blue (info).

---

## 13. Complete Button Summary

Every button a user can press, and exactly what it does:

| Button | Route / mechanism | Backend function | Writes anything? |
|---|---|---|---|
| **Sign In** | `POST /login` | `auth.login` | Session + 1 audit row |
| Show/hide password | client-side | `login.js` | No |
| **Predict Outbreak** | `POST /predict` | `main.predict_view` → model → `_save_prediction` | **1 row in `predictions`** |
| Crop dropdown change | client-side | repopulates growth stages | No |
| Dashboard filter (Apply) | `GET /dashboard?barangay=&crop=` | `main.dashboard` | No |
| History filters | `GET /history?crop=&barangay=&severity=&page=` | `main.history` | No |
| History pagination | `GET /history?page=N` | `main.history` | No |
| Analytics **Apply Filters** | client-side JavaScript | `analytics_dashboard.js` | No |
| Analytics **Reset** | client-side JavaScript | `analytics_dashboard.js` | No |
| Analytics **Export CSV / Excel** | client-side JavaScript | browser download | No |
| Analytics **Broaden Analysis** | `GET /api/analytics/crop-modules?confirm_broaden=1` | `analytics.build_forecast_modules` | No |
| Analytics flood-overlay checkboxes | client-side Leaflet | `analytics_dashboard.js` | No |
| Crop Intelligence crop switch | client-side | `crop_intelligence.js` | No |
| Help / Do Not Show Again | client-side | localStorage | No |
| EN / FIL toggle | client-side | `main.js` | No |
| **Logout** | `GET /logout` | `auth.logout` | 1 audit row, clears session |

**Summary: of the 16 interactive controls available to a user, exactly one
writes to the database.**

---

## 14. Common Mistakes Checklist

Print this and check it before a demonstration.

- [ ] Rainfall is a **monthly total in millimetres**, not a daily figure
- [ ] Max temperature must be ≥ min temperature
- [ ] Humidity must be between 0 and 100
- [ ] Barangay does **not** affect the prediction — only the map and filters
- [ ] The confidence stored in the database is the **pest** confidence
- [ ] Predictions **cannot be deleted** from the interface
- [ ] The Dashboard falls back to **training data** when no predictions match
- [ ] Analytics charts do **not** split by barangay
- [ ] "Rule Fallback" means the ML models could not load — check `models/`
- [ ] The forecast metric is **records per month**, not hectares
- [ ] `—` in the Predicted By column means the row predates authentication
- [ ] A legacy `Corn` row exists in History

---

## 15. Thesis Defense Notes

### 15.1 The demonstration script (5 minutes)

1. **Log in as `staff1`** — show the Administration menu is *absent*. One
   sentence: *"Role-based access control is enforced server-side; the hidden menu
   is only cosmetic."*
2. **Predict** — Rice, any barangay, August, temp 28, max 30, min 26,
   humidity 88, rainfall 780, growth stage Heading. Walk through the result
   top-to-bottom: risk, class, taxonomy badge, both confidences, advice,
   probability bars.
3. **Predict again with an extreme input** — humidity 45 in August — to trigger
   the **OOD banner**. Say: *"The model still produced the prediction. This is a
   reliability disclosure, not an override."*
4. **Dashboard** — point at the six-model performance table and the feature
   importance selector.
5. **History** — show the two predictions you just made, at the top, attributed
   to `staff1`.
6. **Crop Intelligence** — point at the official government records and the
   source badges.

### 15.2 Questions you will be asked about the user role

**Q: "Can a normal user change the data or the model?"**
> No. A user account has exactly one write capability: creating a prediction
> record. Every dataset and model operation is behind the admin blueprint's
> `before_request` guard, which returns 403. I can demonstrate that live.

**Q: "Why does the user enter the weather manually? Shouldn't it come from an
API?"**
> A live weather API was deliberately not used, for two reasons. First, the
> office needs to run *scenarios* — "what if next month is this humid?" — not
> only today's conditions. Second, no runtime external dependency means the
> system works offline in the field. The trade-off is that input quality depends
> on the user, which is exactly why the out-of-distribution check exists.

**Q: "What happens if the model files are deleted?"**
> Mango and Eggplant degrade gracefully to the rule-based expert system the
> forests were distilled from, and the result is tagged `rule_fallback` with the
> exception recorded, so the runtime path is auditable. Rice has no fallback by
> design — it returns an explicit error rather than pretending.

**Q: "Is the confidence figure an accuracy?"**
> No. It is the model's own probability for the class it chose. Real-world
> accuracy is reported separately, per model, on the Dashboard and in the Model
> Understanding module. The Prediction Intelligence module states this
> distinction in writing.

**Q: "Why is barangay collected if it isn't used by the model?"**
> Because the *decision* is spatial even though the *model* is not. Barangay
> drives the GIS map, the per-barangay risk panel and the history filter, so the
> office knows where an assessment applies. Claiming spatial modelling would be
> dishonest — the training records are not geo-tagged, and the analytics page
> says so explicitly.

### 15.3 What to volunteer before being asked

- Predictions have **never been field-validated**.
- The advice text is **educational monitoring guidance**, not a prescription.
- Forecasts on the Analytics page are **demonstration-only**.
- 14 predictions have no confidence because they came from the rule-based
  fallback.
- 97 of 113 predictions predate the authentication layer and show `—` for the
  user.

### 15.4 The strongest user-role talking points

| Point | Why it lands |
|---|---|
| **Feature-logic parity** | `predict.py` imports `build_inference_row()` from the *same* module used in training — there is no second copy of the transform logic to drift |
| **OOD disclosure without override** | The system flags unreliable inputs but never silently changes the model's answer |
| **Auditable fallback** | Every result carries `model_backend`, `is_ml` and, on fallback, the exception text |
| **Pest vs Disease taxonomy** | A factual biological label attached *after* the model decides — it never influences the decision |
| **Honest empty states** | Barangays with no records show "no records," never a fabricated statistic |

---

## Part 2 Checklist

Confirm you can do all of the following without notes:

- [ ] Walk through the login flow including both failure branches
- [ ] Name all nine prediction inputs and where each option list comes from
- [ ] Recite the seven steps that run after pressing "Predict Outbreak"
- [ ] Explain the OOD banner in one sentence without overstating it
- [ ] Explain the rule-based fallback and the three fields that tag it
- [ ] Explain why the Dashboard sometimes shows training data
- [ ] State the Analytics forecast metric correctly (records per month)
- [ ] Explain why the Analytics charts cannot split by barangay
- [ ] Point at the two data layers on Crop Intelligence and name each
- [ ] Explain the `—` in the History "Predicted By" column
- [ ] State the one thing a user can write to the system

---

*Part 2 of 13 — PestDSS Developer Training Guide*
*Next: `03_Administrator_Role.md` — all 13 administration pages in the exact
order an administrator should use them.*
