# COMPLETE DEFENSE CODE MAP — PestDASHBOARD
**Pest & Crop Disease Outbreak Prediction DSS — Balanga City, Bataan**

> Every file, function, and line number below was verified against the live codebase
> (the `backups/` folder is ignored — it is old snapshots, not production).
> Production app entry point: **`wsgi.py`** → `app/__init__.py:create_app()` → `app/routes.py`.

---

## 0. ONE-GLANCE ARCHITECTURE

```
Browser (templates/predict.html  <form method="POST">)
   │  action="{{ url_for('main.predict_view') }}"
   ▼
app/routes.py :: predict_view()           [line 911]   ← Flask route
   │  request.form[...]                    [lines 918-928]
   │  validation (humidity, temp, crop)    [lines 930-939]
   ▼
   ├── Rice     → src/predict.py :: predict()              [line 322]  Decision Tree
   ├── Mango    → src/predict_crops.py :: predict_mango_ml()    [line 112]  Random Forest
   └── Eggplant → src/predict_crops.py :: predict_eggplant_ml() [line 188]  Random Forest
        │
        │  build feature vector  (feature_engineering.build_inference_row / _build_crop_row)
        │  joblib.load(*.pkl)    (model artifacts in models/)
        │  model.predict(X)  +  model.predict_proba(X)
        ▼
   result dict {predicted_pest, severity, confidence, advice, explanation, ...}
   │  pest_taxonomy.attach_outbreak_type(result)   [routes.py:965]   (Pest vs Disease label)
   │  _save_prediction(...)  → predictions.db        [routes.py:989]
   ▼
render_template('predict.html', result=result)      [routes.py:1002]
   ▼
Browser renders "Predicted Outbreak Assessment"
```

---

## 1. FRONTEND → BACKEND CONNECTION

### 1a. The prediction form (the main live demo)
| What | File | Line | Exact code |
|---|---|---|---|
| HTML form open | `templates/predict.html` | 36 | `<form method="POST" action="{{ url_for('main.predict_view') }}" id="predictForm">` |
| Crop select | `templates/predict.html` | 43 | `<select name="crop_type" id="cropType">` |
| Barangay select | `templates/predict.html` | 63 | `<select name="barangay">` |
| Month | `templates/predict.html` | 76 | `<select name="month">` |
| Temp / Max / Min | `templates/predict.html` | 89, 98, 104 | `name="temp"`, `name="tempmax"`, `name="tempmin"` |
| Humidity | `templates/predict.html` | 116 | `name="humidity"` |
| Rainfall | `templates/predict.html` | 126 | `name="rainfall"` |
| Growth stage | `templates/predict.html` | 137 | `name="growth_stage"` (filled dynamically by JS, line 480) |
| Submit | `templates/predict.html` | 142 | `<button type="submit">Generate Prediction</button>` |

### 1b. All `url_for(...)` route bindings (navigation)
`templates/base.html` lines 34–70 bind the nav bar to routes:
`main.index`, `main.predict_view`, `main.crop_intelligence`, `main.dashboard`,
`main.analytics_view`, `main.history`, `main.about`.

Other forms (GET filters):
- `templates/dashboard.html:19` → `action="{{ url_for('main.dashboard') }}"` (barangay/crop filter)
- `templates/history.html:24` → `action="{{ url_for('main.history') }}"` (crop/barangay/severity filter)

### 1c. JavaScript `fetch()` calls (Analytics page only)
| File | Line | Calls route | Purpose |
|---|---|---|---|
| `static/js/analytics_dashboard.js` | 413 | `POST /api/predict` (`GIS.predictApiUrl`) | ML Outlook — re-runs trained model client-side, read-only |
| `static/js/analytics_dashboard.js` | 729 | `GET /api/analytics/crop-modules` | per-crop forecast + risk outlook |
| `static/js/analytics_dashboard.js` | 543, 549, 581 | static `.geojson` files | Leaflet GIS map layers |

API URLs are injected in `templates/analytics.html` lines 1350–1351
(`url_for('main.api_predict')`, `url_for('main.api_crop_modules')`).

### 1d. Flask routes that receive the requests — `app/routes.py`
| Route | Method | Function | Line |
|---|---|---|---|
| `/` | GET | `index()` | 858 |
| `/predict` | GET/POST | `predict_view()` | 911 |
| `/dashboard` | GET | `dashboard()` | 1013 |
| `/analytics` | GET | `analytics_view()` | 863 |
| `/crop-intelligence` | GET | `crop_intelligence()` | 1067 |
| `/history` | GET | `history()` | 1088 |
| `/about` | GET | `about()` | 1083 |
| `/api/predict` | POST | `api_predict()` | 1172 |
| `/api/analytics/crop-modules` | GET | `api_crop_modules()` | 1214 |

Blueprint registered in `app/__init__.py:52-53` (`app.register_blueprint(main)`).

---

## 2. PREDICTION PIPELINE (exact locations)

| Stage | File | Function | Lines |
|---|---|---|---|
| **Receive user inputs** | `app/routes.py` | `predict_view()` | 918–928 (`request.form[...]`) |
| **Validation** | `app/routes.py` | `predict_view()` | 930–939 (humidity 0–100, tempmax≥tempmin, rainfall≥0, crop/barangay membership) |
| **Crop dispatch** | `app/routes.py` | `predict_view()` | 945–955 |
| **Feature engineering (Rice)** | `src/feature_engineering.py` | `build_inference_row()` | 181–211 |
| **Feature engineering (Mango/Eggplant)** | `src/predict_crops.py` | `_build_crop_row()` | 92–107 |
| **Feature vector ordered to training cols** | `src/predict.py` | `predict()` | 347–348 (`X = X[feature_cols]`) |
| **Model loading (Rice)** | `src/predict.py` | `_load_models()` | 307–319 (`joblib.load`) |
| **Model loading (Mango/Eggplant)** | `src/predict_crops.py` | `_load()` (cached) | 73–80 (`joblib.load`) |
| **`model.predict()` (Rice)** | `src/predict.py` | `predict()` | 351 (pest), 365 (severity) |
| **`predict_proba()` (Rice)** | `src/predict.py` | `predict()` | 352 (pest), 366 (severity) |
| **`model.predict()` (Mango)** | `src/predict_crops.py` | `predict_mango_ml()` | 126 (pest), 136 (severity) |
| **`predict_proba()` (Mango)** | `src/predict_crops.py` | `predict_mango_ml()` | 127, 137 |
| **`model.predict()` (Eggplant)** | `src/predict_crops.py` | `predict_eggplant_ml()` | 207 (pest), 217 (severity) |
| **`predict_proba()` (Eggplant)** | `src/predict_crops.py` | `predict_eggplant_ml()` | 208, 218 |
| **Build result dict** | `src/predict.py` / `predict_crops.py` | return blocks | 382–406 / 149–176 / 230–257 |
| **Attach Pest/Disease taxonomy** | `app/routes.py` → `src/pest_taxonomy.py` | `attach_outbreak_type()` | 965 → 148 |
| **Save to DB** | `app/routes.py` | `_save_prediction()` | 989 → 171 |
| **Return to browser** | `app/routes.py` | `render_template('predict.html')` | 1002 |

**Preprocessing parity guarantee (defense gold):** `predict.py` imports
`build_inference_row` from the SAME `feature_engineering.py` used in training — there is
no duplicated transform logic (`predict.py:25`, comment at `predict.py:8-11`).
For crops, `_build_crop_row` validates the live feature order against
`crop_feature_cols.pkl` (`predict_crops.py:83-89`) so drift cannot pass silently.

---

## 3. MACHINE LEARNING COMPONENTS

### 3a. Algorithm per crop
| Crop | Algorithm | Production inference file | Trained by |
|---|---|---|---|
| **Rice** | Decision Tree (pest + severity) | `src/predict.py` | `src/train_model.py` |
| **Mango** | Random Forest, calibrated (pest + severity) | `src/predict_crops.py:predict_mango_ml` | `src/train_crop_rf.py` |
| **Eggplant** | Random Forest, calibrated (pest + severity) | `src/predict_crops.py:predict_eggplant_ml` | `src/train_crop_rf.py` |

Mango/Eggplant **fall back** to the rule-based expert system (`src/rule_based.py`)
if a model fails to load — `predict_crops.py:177-183` (mango), `258-264` (eggplant).
Every result is tagged `model_backend` = `'rf'` or `'rule_fallback'`.

### 3b. Model artifacts (`models/` directory)
| File | Loaded by | What it is |
|---|---|---|
| `pest_model.pkl` | predict.py:315 | Rice pest Decision Tree |
| `severity_model.pkl` | predict.py:316 | Rice severity Decision Tree |
| `pest_categories.pkl` | predict.py:317 | Rice class-index → name |
| `feature_cols.pkl` | predict.py:318 | Rice feature order |
| `mango_pest_rf.pkl` / `mango_severity_rf.pkl` | predict_crops.py:119,120 | Mango RFs |
| `mango_pest_categories.pkl` | predict_crops.py:121 | Mango classes |
| `eggplant_pest_rf.pkl` / `eggplant_severity_rf.pkl` | predict_crops.py:201,200 | Eggplant RFs |
| `eggplant_pest_categories.pkl` | predict_crops.py:202 | Eggplant classes |
| `crop_feature_cols.pkl` | predict_crops.py:85 | shared crop feature order |
| `evaluation_results.json` | routes.py:289 (`load_evaluation`) | Rice DT metrics (dashboard) |
| `crop_models_report.json` | routes.py:297 (`load_crop_models`) | Mango/Eggplant RF metrics |

### 3c. Training scripts
| Script | Builds | Key code |
|---|---|---|
| `src/train_model.py` | Rice DT models | `DecisionTreeClassifier` at line 67; `FEATURE_COLS` line 33; `train_pest_model` line 77 (max_depth=6), `train_severity_model` line 105 (max_depth=5); 80/20 stratified split lines 94, 113 |
| `src/train_crop_rf.py` | Mango/Eggplant RFs | `_make_estimator()` line 62 (`CalibratedClassifierCV(RandomForestClassifier)`); `_train_target()` line 132; per-crop runs lines 193–219 |
| `src/train_random_forest.py` | Rice RF (comparison only, NOT served) | `RF_KWARGS` line 56 (n_estimators=300, class_weight='balanced'); shared by crop RFs via import `train_crop_rf.py:52` |
| `src/feature_engineering.py` | features.csv + encoders | `run_feature_engineering()` line 216 |
| `src/data_preprocessing.py` | merged_data.csv | `run_preprocessing()` line 254 |
| `run_pipeline.py` | full Rice pipeline orchestrator | `main()` line 32 (4 CRISP-DM phases) |

### 3d. Feature importance code
| Model | File | Function | Line |
|---|---|---|---|
| Rice DT | `src/evaluate_model.py` | `_feature_importance()` | 101–107 |
| Mango/Eggplant RF | `src/train_crop_rf.py` | `_importance()` | 116–129 (handles calibrated estimator) |

### 3e. Cross-validation code
| Model | File | Function | Line | Strategy |
|---|---|---|---|---|
| Rice DT | `src/evaluate_model.py` | `_run_cross_validation()` | 110–172 | 5-fold `StratifiedKFold` + 95% CI |
| Mango/Eggplant RF | `src/train_crop_rf.py` | `_cv()` | 99–113 | 5-fold `StratifiedKFold` of the calibrated estimator |

### 3f. Evaluation metrics (LIVE values from the JSON reports)
**Rice — Decision Tree** (`models/evaluation_results.json`):
- Pest model: held-out acc **0.417**, F1 0.402, **5-fold CV 0.546 ± 0.073**.
  Top features: humidity 0.35, tempmin 0.29, tempmax 0.17.
- Severity model: held-out acc **0.638**, F1 0.616, **5-fold CV 0.649 ± 0.026**.
  Top features: **rainfall 0.80**, growth_stage 0.06, tempmax 0.06.

**Mango — Random Forest** (`models/crop_models_report.json`, 836 rows, 5 real anchors):
- Pest: acc **0.976**, F1 0.976, CV 0.971 ± 0.007. Classes: Anthracnose, Fruit Fly, Mealybugs, Powdery Mildew, Sooty Mold. Top feature: humidity 0.23.
- Severity: acc **0.994**, CV 0.971 ± 0.018. Top feature: humidity 0.34.

**Eggplant — Random Forest** (613 rows, 4 real anchors):
- Pest: acc **0.984**, F1 0.984, CV 0.979 ± 0.010. Classes: Aphids, Bacterial Wilt, Cercospora Leaf Spot, Fruit Borer, Phomopsis Blight. Top feature: Month 0.21.
- Severity: acc **0.943**, CV 0.956 ± 0.014. Top feature: season 0.19.

> ⚠️ Honesty point you should volunteer: the high RF accuracy reflects **fidelity to
> the documented expert rules over real NASA POWER weather**, not independent field
> validation. This is stated in `crop_models_report.json` `note` and `train_crop_rf.py:20-26`.
> The Rice DT's modest pest accuracy is the honest reality of a small, imbalanced real-anchored dataset.

### 3g. Metrics computation code
`src/evaluate_model.py:_compute_metrics()` lines 66–98 →
`accuracy_score, precision_score, recall_score, f1_score, confusion_matrix, classification_report`.
For RF: `src/train_crop_rf.py:_heldout()` lines 88–96, plus `log_loss` + Brier calibration
quality at lines 141–148.

---

## 4. DATA FLOW (the exact path, with line numbers)

```
templates/predict.html  (form, name="crop_type" ... name="rainfall")
        │  POST  action=url_for('main.predict_view')          predict.html:36
        ▼
app/routes.py :: predict_view()                                routes.py:911
        │  request.form['crop_type'] ... ['rainfall']          routes.py:918-928
        │  validation                                          routes.py:930-939
        ▼
   ── Rice ──────────────────────────────────────────────
   src/predict.py :: predict()                                 predict.py:322
        │  build_inference_row(...)                            feature_engineering.py:181
        │  X = X[feature_cols]                                 predict.py:348
        │  joblib.load(pest_model.pkl, severity_model.pkl)     predict.py:315-316
        │  pest_model.predict(X) / predict_proba(X)            predict.py:351-352
        │  sev_model.predict(X)  / predict_proba(X)            predict.py:365-366
        │  return {predicted_pest, severity, confidence, ...}  predict.py:382
   ── Mango / Eggplant ──────────────────────────────────
   src/predict_crops.py :: predict_mango_ml / predict_eggplant_ml   :112 / :188
        │  _build_crop_row(...)                                predict_crops.py:92
        │  joblib.load(mango_*_rf.pkl)  [cached _load]         predict_crops.py:73
        │  pest_model.predict / predict_proba                  predict_crops.py:126-127
        │  sev_model.predict  / predict_proba                  predict_crops.py:136-137
        │  return result dict                                  predict_crops.py:149
        ▼
   result dict  (back in predict_view)
        │  result['crop_type'/'barangay'/'month_name']         routes.py:957-959
        │  attach_outbreak_type(result)  → pest_taxonomy.py    routes.py:965 → :148
        │  _get_pagasa_advisory(month)                         routes.py:968
        │  _save_prediction(...) → predictions.db              routes.py:989
        ▼
render_template('predict.html', result=result, ...)            routes.py:1002
        ▼
Browser: "Predicted Outbreak Assessment" card                  predict.html:210-287
```

---

## 5. DATABASE CONNECTIONS

**Engine:** SQLite (file `predictions.db`, currently **91 rows**). No MySQL.

| Concern | File | Function | Line |
|---|---|---|---|
| DB path | `app/__init__.py` | module const | 7 (`DB_PATH`) |
| **Schema / table create + migration** | `app/__init__.py` | `_init_db()` | 10–36 (CREATE TABLE `predictions`; adds `rainfall` column) |
| Connection helper | `app/routes.py` | `_get_db()` | 165–168 (`sqlite3.connect`, `row_factory=Row`) |
| **CREATE (store prediction)** | `app/routes.py` | `_save_prediction()` | 171–182 (parameterised INSERT) |
| READ — dashboard charts | `app/routes.py` | `_load_db_chart_data()` | 185–253 |
| READ — barangay risk | `app/routes.py` | `_barangay_risk_summary()` | 339–356 |
| READ — barangay history (map) | `app/routes.py` | `_barangay_prediction_history()` | 405–449 |
| READ — history page (filter + paginate + stats) | `app/routes.py` | `history()` | 1096–1131 |

**Table columns** (`predictions`): id, created_at, crop_type, barangay, month, temp,
tempmax, tempmin, humidity, rainfall, growth_stage, predicted_pest, severity, confidence.

All queries use `?` parameter binding (no string-formatted user values) — safe from SQL injection.

---

## 6. DASHBOARD CONNECTIONS  (`/dashboard` → `dashboard()` routes.py:1013)

| Chart (canvas id) | dashboard.html | Backend data source | Route line |
|---|---|---|---|
| Monthly predictions (`monthlyChart`) | 271 / new Chart 644 | `_load_db_chart_data()` → `monthly_data` | 1020, 1046 |
| Pest distribution (`pestChart`) | 283 / 668 | `pest_data` (DB GROUP BY predicted_pest) | 1047 |
| Severity distribution (`sevChart`) | 299 / 688 | `sev_data` | 1048 |
| **Feature importance (`fiChart`)** | 312 / 710 | `evaluation_results.json` → `fi_data` | 1030–1032, 1049 |
| PAGASA rainfall (`pagasaRainfallChart`) | 395 / 732 | `_build_pagasa_chart_data()` | 1034, 1057 |
| PAGASA temp (`pagasaTempChart`) | 409 / 770 | same | 1057 |

**Fallback behaviour:** if `predictions.db` is empty, charts use the training CSV via
`_load_training_chart_data()` (routes.py:256–286) and `using_training_data=True` is shown
in the UI. Model metric cards come from `load_evaluation()` (289) + `load_crop_models()` (297).
Farmer-facing insights composed in `_build_dashboard_insights()` (472–532).

---

## 7. EDA CONNECTIONS

**Standalone, read-only — imports NOTHING from the modelling pipeline** (`eda.py:5-16`).

| Concern | File | Function / Line |
|---|---|---|
| Entry point | `eda.py` | `main()` line 706 |
| Data source (primary) | `eda.py` | `load_primary()` line 132 → `data/processed/features.csv` |
| Data source (real ground-truth) | `eda.py` | `load_real_records()` line 152 → `data/raw/Pest-and-Disease-Data_Balanga-City-Bataan.csv` |
| Reads live feature importances | `eda.py` | `_top_features()` line 110 → `models/evaluation_results.json` |
| Generated images | `eda.py` | `_save()` line 85 → **`eda_output/*.png`** (11 plots, lines 167–333) |
| Report generation | `eda.py` | `build_report()` line 339 → **`EDA_REPORT.md`** |

Plots: `01_yearly_trend` … `11_new_monthly_pest`. Runs with `python eda.py`.

---

## 8. DEFENSE QUESTIONS — file · function · lines · answer

**Q1 — "Show me where the user's input actually reaches your model."**
- File `app/routes.py`, function `predict_view()`, lines **918–928** (`request.form`),
  dispatch **945–955**.
- Answer: *"The POST form posts to `predict_view`. Lines 918–928 read every field from
  `request.form`, lines 930–939 validate them, and lines 945–955 route to the correct
  model. Rice goes to a Decision Tree, Mango and Eggplant to Random Forests."*

**Q2 — "How do you guarantee training and prediction use the same features?"**
- File `src/predict.py` line **25** + `src/feature_engineering.py` `build_inference_row()` **181–211**.
- Answer: *"`predict.py` imports `build_inference_row` from the same
  `feature_engineering.py` the training pipeline uses — there is one source of truth for
  transforms. For the crop RFs I additionally assert the live feature order matches
  `crop_feature_cols.pkl` (`predict_crops.py:83-89`), so drift can't pass silently."*

**Q3 — "Where is `model.predict()` and `predict_proba()`?"**
- Rice: `src/predict.py` lines **351–352** (pest), **365–366** (severity).
- Mango: `src/predict_crops.py` **126–127, 136–137**. Eggplant: **207–208, 217–218**.
- Answer: *"`predict()` gives the class, `predict_proba()` gives the probability vector;
  I take `max(proba)*100` as the confidence shown in the UI."*

**Q4 — "What algorithm does each crop use, and why different ones?"**
- File `app/routes.py` docstring lines **5–9**; configs `train_model.py:67`, `train_crop_rf.py:62`.
- Answer: *"Rice uses a Decision Tree as a transparent, defensible baseline. Mango and
  Eggplant use Random Forests (300 trees, `class_weight='balanced'`, probability-calibrated)
  because they generalise better on the larger crop tables. Crops also degrade to a
  rule-based expert system if a model can't load."*

**Q5 — "Your Rice pest accuracy is only ~42% — defend that."**
- File `models/evaluation_results.json`; CV code `evaluate_model.py:110`.
- Answer: *"That's the honest held-out score on a small, real-anchored, imbalanced
  6-class rice dataset. I report 5-fold cross-validation (0.55 ± 0.07) as the more
  reliable estimate, keep the natural class balance instead of fabricating rows, and the
  severity model — the operationally important output — reaches 0.65 CV with rainfall as
  the dominant feature, which is agronomically correct."*

**Q6 — "Are the Random Forests' 97–99% scores real?"**
- File `src/train_crop_rf.py` lines **20–26** + `note` in `crop_models_report.json`.
- Answer: *"I disclose this openly: those RFs distil the validated expert rules over REAL
  NASA POWER weather, so high accuracy means fidelity to documented agronomy, not
  independent field validation. They can be re-fit on more real records with no code change."*

**Q7 — "Where do you store predictions and how?"**
- File `app/__init__.py:_init_db()` **10–36**; `app/routes.py:_save_prediction()` **171–182**.
- Answer: *"SQLite. The table is created at app startup, and every prediction is inserted
  with parameter binding. The dashboard and history pages query this table."*

**Q8 — "The thesis title says Pest AND Disease — where is that distinction made?"**
- File `src/pest_taxonomy.py`, `attach_outbreak_type()` line **148**, called at `routes.py:965`.
- Answer: *"This is a factual biological taxonomy attached AFTER inference — it never
  changes what the model predicted. The model already predicts both insect pests (e.g.
  Brown Planthopper) and diseases (e.g. Rice Blast — fungal, Rice Tungro — viral)."*

**Q9 — "Is the Analytics forecasting the same as your prediction model?"**
- File `src/analytics.py` docstring **1–40**.
- Answer: *"No. Analytics is a separate, demonstration-only descriptive/forecast module
  (Linear Regression, SARIMA) on the historical dataset. It never retrains or touches the
  classification pipeline. The Risk Outlook there just re-calls the already-trained models."*

**Q10 — "What if a model file is missing?"**
- Rice raises `FileNotFoundError` → caught at `routes.py:997`. Crops fall back to rules
  (`predict_crops.py:177-183`).
- Answer: *"Rice shows a clean 'run the pipeline' message; Mango/Eggplant automatically
  fall back to the rule-based expert system and tag the result `rule_fallback` so the path
  is always auditable."*

**Q11 — "How do you handle inputs outside what the model has seen?"**
- File `src/ood_check.py` `check_inputs()` line **46**; called in `predict.py:379`.
- Answer: *"An out-of-distribution check compares inputs to the training envelope
  (`training_ranges.json`) and attaches a reliability warning. It never changes the
  prediction — it's honest disclosure."*

---

## 9. VS CODE SEARCH CHEAT SHEET (Ctrl+Shift+F during defense)

| Type this | Jumps to |
|---|---|
| `def predict_view` | the main Flask route (routes.py:911) |
| `request.form` | where user inputs are read (routes.py:918) |
| `def predict(` | Rice inference entry (predict.py:322) |
| `def predict_mango_ml` | Mango RF inference (predict_crops.py:112) |
| `def predict_eggplant_ml` | Eggplant RF inference (predict_crops.py:188) |
| `.predict(X)` | all model.predict calls |
| `predict_proba` | all confidence computations |
| `joblib.load` | every model load (predict.py:315, predict_crops.py:79) |
| `def _build_crop_row` | crop feature vector (predict_crops.py:92) |
| `def build_inference_row` | Rice feature vector (feature_engineering.py:181) |
| `def _load_models` | Rice artifact loader (predict.py:307) |
| `render_template` | every page return |
| `def _save_prediction` | DB insert (routes.py:171) |
| `def _init_db` | DB schema (app/__init__.py:10) |
| `DecisionTreeClassifier` | Rice training (train_model.py:67) |
| `RandomForestClassifier` | crop training (train_random_forest.py:56) |
| `CalibratedClassifierCV` | RF calibration (train_crop_rf.py:64) |
| `cross_val_score` | CV (evaluate_model.py:142, train_crop_rf.py:106) |
| `feature_importance` | importance code (evaluate_model.py:101) |
| `attach_outbreak_type` | Pest/Disease label (pest_taxonomy.py:148) |
| `def check_inputs` | OOD guard (ood_check.py:46) |
| `FEATURE_COLS` | feature order (train_model.py:33) |
| `def api_predict` | JSON API used by analytics JS (routes.py:1172) |

---

## 10. FINAL DEFENSE NAVIGATION MAP (one page)

```
                          ┌─────────────────────────────────────────┐
                          │           wsgi.py  (run app)             │
                          │   → app/__init__.py:create_app()         │
                          │       _init_db()  → predictions.db       │
                          └────────────────────┬────────────────────┘
                                               │ register_blueprint(main)
                                               ▼
   templates/predict.html ──POST──►  app/routes.py :: predict_view()  [911]
   (form, url_for                         │  request.form          [918-928]
    'main.predict_view')                  │  validation            [930-939]
                                          ▼
            ┌──────────────────────────── crop dispatch [945-955] ───────────────────┐
            ▼                                    ▼                                     ▼
   RICE                                  MANGO                                EGGPLANT
   src/predict.py                        src/predict_crops.py                 src/predict_crops.py
   :: predict()  [322]                   :: predict_mango_ml() [112]          :: predict_eggplant_ml() [188]
   Decision Tree                         Random Forest (calibrated)           Random Forest (calibrated)
      │                                       │                                     │
      ├ feature_engineering.build_inference_row()   ├ _build_crop_row() [92]        ├ _build_crop_row() [92]
      ├ joblib.load(pest_model.pkl,                 ├ joblib.load(mango_*_rf.pkl)   ├ joblib.load(eggplant_*_rf.pkl)
      │   severity_model.pkl) [315]                 │   [73 cached]                 │
      ├ model.predict(X)  [351,365]                 ├ predict()/proba [126-137]     ├ predict()/proba [207-218]
      └ predict_proba(X)  [352,366]                 └ (rule_based.py fallback)      └ (rule_based.py fallback)
            │                                    │                                     │
            └──────────────► result dict {predicted_pest, severity, confidence,       │
                                          advice, explanation, top_pests, ...} ◄──────┘
                                          │
            pest_taxonomy.attach_outbreak_type(result)  [routes.py:965 → :148]   (Pest vs Disease)
            ood_check.check_inputs(...)                 [predict.py:379]          (reliability flag)
            _save_prediction(...)  ──► predictions.db   [routes.py:989 → :171]
                                          │
                                          ▼
            render_template('predict.html', result=result)  [routes.py:1002]
                                          │
                                          ▼
            Browser  →  "Predicted Outbreak Assessment"  [predict.html:210-287]

   ───────────────────── SUPPORTING SUBSYSTEMS ─────────────────────
   /dashboard   routes.py:1013 → DB charts + evaluation_results.json + crop_models_report.json
   /history     routes.py:1088 → predictions.db (filter/paginate)
   /analytics   routes.py:863  → src/analytics.py (LR + SARIMA, demo only) + JS fetch /api/predict
   /api/predict routes.py:1172 → same models, JSON (used by analytics_dashboard.js:413)

   ───────────────────── OFFLINE (not in request path) ─────────────────────
   TRAIN Rice:   run_pipeline.py → data_preprocessing.py → feature_engineering.py
                 → train_model.py → evaluate_model.py
   TRAIN crops:  src/build_crop_datasets.py → src/train_crop_rf.py
   EDA:          eda.py → eda_output/*.png + EDA_REPORT.md   (read-only, standalone)
```

### Every important file at a glance
| File | Role |
|---|---|
| `wsgi.py` | app entry |
| `app/__init__.py` | Flask factory + SQLite schema |
| `app/routes.py` | all routes, request handling, DB I/O, dashboard/analytics assembly |
| `src/predict.py` | **Rice** Decision Tree inference |
| `src/predict_crops.py` | **Mango + Eggplant** Random Forest inference (rule fallback) |
| `src/rule_based.py` | expert-system fallback for crops |
| `src/feature_engineering.py` | shared feature transforms (train + inference) |
| `src/data_preprocessing.py` | raw CSV → merged_data.csv |
| `src/train_model.py` | trains Rice Decision Trees |
| `src/train_crop_rf.py` | trains Mango/Eggplant Random Forests |
| `src/train_random_forest.py` | RF hyperparameters (`RF_KWARGS`) |
| `src/evaluate_model.py` | Rice metrics + CV + feature importance → evaluation_results.json |
| `src/pest_taxonomy.py` | factual Pest-vs-Disease labelling (post-inference) |
| `src/ood_check.py` | out-of-distribution reliability flag |
| `src/analytics.py` | descriptive trends + demo forecasts (LR, SARIMA) |
| `eda.py` | standalone EDA → plots + EDA_REPORT.md |
| `templates/predict.html` | prediction form + result UI |
| `templates/dashboard.html` | charts |
| `static/js/analytics_dashboard.js` | GIS + fetch() to /api/predict |
| `predictions.db` | SQLite prediction log |
| `models/*.pkl, *.json` | trained models + metrics |
```
```
