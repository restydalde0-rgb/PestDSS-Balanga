# Defense Code Connectivity Map

**PestDASHBOARD — Pest & Crop-Disease Outbreak DSS, Balanga City, Bataan**
Every path below was traced against the **current** source. Each arrow names the
**file · function · exact line numbers · what happens · what is called next**.
Open the cited file at the cited line during the defense.

> Companion to the older `DEFENSE_CODE_MAP.md`. This version is the debugger-level,
> line-numbered trace the panel asked for.

---

## Quick file index (what lives where)

| Layer | File | Role |
|---|---|---|
| App factory | `app/__init__.py` | Flask app, **creates `predictions` table**, registers routes |
| Routes | `app/routes.py` (1295 lines) | All HTTP endpoints + DB helpers + dashboard/analytics builders |
| Rice inference | `src/predict.py` (416) | Decision Tree pest + severity |
| Crop inference | `src/predict_crops.py` (292) | Mango / Eggplant Random Forest (+ rule fallback) |
| Shared transforms | `src/feature_engineering.py` (242) | `build_inference_row()` — single source of feature logic |
| Analytics | `src/analytics.py` (1020) | Descriptive trends + LR + SARIMA + per-crop forecast modules |
| Taxonomy | `src/pest_taxonomy.py` (173) | Pest/Disease label (post-inference, not prediction) |
| Preprocess | `src/data_preprocessing.py` (275) | raw CSV → `merged_data.csv` |
| Train (Rice) | `src/train_model.py` (155) | Decision Trees → `*.pkl` |
| Evaluate | `src/evaluate_model.py` (228) | metrics → `evaluation_results.json` |
| Train (crops) | `src/train_crop_rf.py` | RF → `crop_models_report.json` + `*_rf.pkl` |
| Orchestrators | `run_pipeline.py`, `run_rf_pipeline.py` | run the 4 CRISP-DM phases |
| Front-end JS | `static/js/main.js`, `analytics_dashboard.js`, `crop_intelligence.js` | charts, i18n, API calls |

---

# 1. PREDICTION FLOW (Rice / Mango / Eggplant)

### Step-by-step execution path

```
templates/predict.html : line 36
  <form method="POST" action="{{ url_for('main.predict_view') }}" id="predictForm">
        │  (fields: crop_type, barangay, month, temp, tempmax, tempmin,
        │           humidity, rainfall, growth_stage — lines 44–138)
        ▼
app/routes.py : predict_view()                          lines 923–1022
  @main.route('/predict', methods=['GET','POST'])       line 923
  if request.method == 'POST':                           line 928
        ▼
  request.form  →  python vars                           lines 930–940
        ▼
  VALIDATION (raises ValueError on bad input)            lines 942–951
     0≤humidity≤100 · tempmax≥tempmin · rainfall≥0
     · crop in CROP_TYPES · barangay in get_barangays()
        ▼
  CROP BRANCH                                            lines 957–967
     ├─ 'Rice'      → rice_predict(...)                  line 958
     ├─ 'Mango'     → predict_mango_ml(...)              line 965
     └─ 'Eggplant'  → predict_eggplant_ml(...)           line 967
```

`rice_predict` is imported at **routes.py:26** (`from predict import predict as rice_predict`).
`predict_mango_ml` / `predict_eggplant_ml` at **routes.py:27**.

### 1a. Rice branch → `src/predict.py`

```
src/predict.py : predict()                              lines 322–406
        ▼
  _load_models()                                         line 345  → defined 307–319
     joblib.load('pest_model.pkl')                       line 315
     joblib.load('severity_model.pkl')                   line 316
     joblib.load('pest_categories.pkl')                  line 317
     joblib.load('feature_cols.pkl')                     line 318
        ▼
  build_inference_row(month,temp,tempmax,tempmin,        line 347
                      humidity,rainfall,growth_stage)
     → imported at predict.py:25 from feature_engineering
        ▼
  X = X[feature_cols]   (enforce training column order)  line 348
        ▼
  PEST  : pest_model.predict(X)[0]                        line 351
          pest_model.predict_proba(X)[0]                  line 352
          top_pests (sorted top-3)                        lines 356–362
        ▼
  SEV   : sev_model.predict(X)[0]                         line 365
          sev_model.predict_proba(X)[0]                   line 366
          SEVERITY_LABELS{0:Low,1:Moderate,2:High}        line 31 / 367
        ▼
  advice = _get_pest_advice(...)                          line 371  (203–204)
  explanation = _build_explanation(...)                  line 372  (207–304)
  ood = check_inputs('Rice', {...})                       line 379  (ood_check.py)
        ▼
  return dict{predicted_pest, pest_confidence, top_pests, line 382–406
              severity, severity_confidence, risk_color,
              advice, explanation, ood_*, input_summary}
```

### 1b. Mango branch → `src/predict_crops.py`

```
src/predict_crops.py : predict_mango_ml()               lines 112–183
  try:                                                    line 118
     _load('mango_pest_rf.pkl')                           line 119  (_load 73–80)
     _load('mango_severity_rf.pkl')                       line 120
     _load('mango_pest_categories.pkl')                   line 121
     X = _build_crop_row(...MANGO_STAGES)                 line 123  (92–107)
         └─ uses feature_engineering.classify_humidity /
            classify_season (imported line 43)
     pest_model.predict / predict_proba                   lines 126–127
     sev_model.predict  / predict_proba                   lines 136–137
     advice/seasonal/explanation from rule_based.py       lines 141–144
     ood = check_inputs('Mango', {...})                   line 146
     return {... 'model_backend':'rf', 'is_ml':True ...}  lines 149–176
  except Exception:                                        line 177
     result = _rule_mango(...)  ← rule_based.py fallback  line 178
     result['model_backend']='rule_fallback'              line 181
```
Eggplant is identical shape → `predict_eggplant_ml()` **lines 188–264** (multi-class
pest RF `eggplant_pest_rf.pkl` + `eggplant_severity_rf.pkl`).

### 1c. Back in the route — enrich, persist, render

```
app/routes.py : predict_view()  (after the branch)
        ▼
  result['crop_type'/'barangay'/'month_name']            lines 969–971
        ▼
  attach_outbreak_type(result)                            line 977
     → pest_taxonomy.py:148  labels predicted class
       as 'Pest' | 'Disease' (PRESENTATION ONLY)
        ▼
  result['pagasa_advisory'] = _get_pagasa_advisory(month) line 980  (133–160)
  result['pagasa_month']    = PAGASA_MONTHLY[month]       line 981
        ▼
  i18n keys (advice_key / seasonal_key / pagasa_key)      lines 984–999
        ▼
  _save_prediction(crop_type,…,predicted_pest,           lines 1001–1007
                   severity, pest_confidence)
     → routes.py:171  INSERT INTO predictions
        ▼
  render_template('predict.html', result=result, …)       lines 1014–1022
        ▼
templates/predict.html  renders:
   • Predicted Outbreak Assessment card    lines 219–266
   • Top Pest/Disease probabilities        lines 330–344  (proba-bar data-pct)
   • "Why this prediction?" explainability lines 357–377
   • Input summary                         lines 379–430
        ▼
static/js/main.js  applies i18n + bar widths
   predict.html inline <script>            lines 463–537
     proba-bar widths from data-pct         lines 466–468
     growth-stage cascade by crop           lines 470–533
```

**Why this connection exists:** the route is the single controller; it validates,
dispatches to the correct model module, attaches non-predictive metadata
(taxonomy, PAGASA, advice), logs the result to SQLite, then renders. The model
files (`predict.py`, `predict_crops.py`) never touch HTTP or the DB — clean
separation.

---

# 2. DASHBOARD FLOW

```
GET /dashboard
        ▼
app/routes.py : dashboard()                              lines 1025–1101
  barangay_filter = request.args.get('barangay','All')   line 1027
  crop_filter     = request.args.get('crop','All')       line 1028
```

| Dashboard element | Source function (routes.py) | Reads from | Lines |
|---|---|---|---|
| Evaluation metrics (Rice) | `load_evaluation()` | `models/evaluation_results.json` | call **1030**, def **289–294** |
| Mango/Eggplant RF metrics | `load_crop_models()` | `models/crop_models_report.json` | call **1031**, def **297–333** |
| KPI charts (monthly/pest/sev) | `_load_db_chart_data()` | **`predictions.db`** | call **1032**, def **185–253** |
| Training-data fallback | `_load_training_chart_data()` | `data/processed/features.csv` | call **1038**, def **256–286** |
| Feature importance (3 crops) | `fi_by_crop` assembly | eval JSON + crop report | **1042–1057** |
| PAGASA climate chart | `_build_pagasa_chart_data()` | `PAGASA_MONTHLY` (routes.py:59) | call **1059**, def **336–343** |
| Government outbreak records | `_build_outbreak_summary()` | `OUTBREAK_RECORDS` (routes.py:78) | call **1060**, def **459–476** |
| Per-barangay latest risk | `_barangay_risk_summary()` | **`predictions.db`** (JOIN MAX(id)) | call **1061**, def **346–363** |
| Farmer insights | `_build_dashboard_insights()` | already-loaded data (no DB) | call **1062**, def **479–544** |

### Execution detail

```
load_evaluation()                                        routes.py 289–294
   open(models/evaluation_results.json) → json.load      lines 292–293
        ▼ (produced offline by evaluate_model.py:219–221)

load_crop_models()                                       routes.py 297–333
   open(models/crop_models_report.json)                  line 303
   _m() pulls accuracy/precision/recall/f1/cv            lines 306–318
   mango_pest_fi / eggplant_pest_fi feature importance   lines 325,332

_load_db_chart_data(barangay,crop)                       routes.py 185–253
   conn = _get_db()  (sqlite3.connect, Row factory)      line 186 → 165–168
   SELECT month,COUNT(*) GROUP BY month                  lines 197–201   → monthlyChart
   SELECT predicted_pest,COUNT(*) GROUP BY pest          lines 203–207   → pestChart
   SELECT severity,COUNT(*) GROUP BY severity            lines 209–213   → KPI cards
   SELECT * ORDER BY created_at DESC LIMIT 10            lines 215–218   → Recent table
   SELECT COUNT(*)                                        lines 220–222   → total_count
        ▼
   if total_count == 0 → _load_training_chart_data()     routes.py 1037–1040
        ▼
render_template('dashboard.html', …)                     routes.py 1075–1101
   monthly_data/pest_data/sev_data → json.dumps          lines 1080–1083
        ▼
templates/dashboard.html
   <canvas id="monthlyChart">                             line 340
   <canvas id="pestChart">                                line 352
   <canvas id="fiChart">                                  line 617
   <script> const monthlyData = {{ monthly_data|safe }}   line 629
        ▼
   new Chart(monthlyChart) line   line 638  (line chart)
   new Chart(pestChart) doughnut  line 664
   new Chart(fiChart) bar         line 707  (lazy, on panel expand)
```

**Why:** the dashboard is read-only aggregation. Live KPIs come from
`predictions.db`; if it's empty the page degrades to the training CSV
(`using_training_data=True`, routes.py:1036–1039). Model metrics are read from
pre-computed JSON so the page never retrains at request time.

---

# 3. TRENDS & FORECAST (`/analytics`)

```
GET /analytics
        ▼
app/routes.py : analytics_view()                         lines 875–920
  data       = analytics.build_all(min_end_year=2028)    line 882
  dt_outlook = _build_dt_outbreak_outlook()              line 883   (def 547–666)
  executive  = _build_executive_summary(data, dt_outlook) line 884  (def 778–865)
  crop_records     = analytics.build_crop_records()       line 891
  crop_provenance  = analytics.crop_provenance()          line 892
  gis_barangays    = _load_gis_barangay_names()           line 893
  barangay_history = _barangay_prediction_history()       line 894   (def 412–456, reads predictions.db)
        ▼
  render_template('analytics.html', …, crop_outbreaks=crop_outbreaks()) lines 898–920
```

### Inside `analytics.build_all()`  →  `src/analytics.py` lines 757–810

```
load_features()                                          line 758  (def 164–180)
   reads data/processed/features.csv                     FEATURES_CSV (line 53)
   _canonicalize() column aliases                        line 171   (124–161)
        ▼
s   = _monthly_series(df)                                line 769   (def 451–461)
fut = _forecast_window(s, min_end_year)                  line 770   (def 476–491)
        ▼  (Module 1 — descriptive)
historical_trend(df)                                     line 802   (def 511–528)
monthly_pattern(df)                                      line 803   (def 531–546)
seasonal_pattern(df)                                     line 804   (def 549–578)
pest_frequency(df)                                       line 805   (def 581–598)
month_pest_heatmap(df)                                   line 806   (def 601–620)
        ▼  (Module 2 / 4 — forecasting)
linear_regression_forecast(s, fut)                       line 807   (def 625–694, sklearn LinearRegression line 654)
sarima_forecast(s, fut)                                  line 808   (def 699–752, SARIMAX(1,1,0)(1,1,0)[12] line 722)
        ▼
returns {cards, meta, provenance, historical, monthly,   lines 797–810
         seasonal, frequency, heatmap, lr_forecast,
         sarima_forecast}
```

### Decision-Tree 12-month outlook — `_build_dt_outbreak_outlook()` routes.py 547–666

```
df = analytics.load_features()                           line 569
for m in 1..12:                                           line 587
   monthly climatological means (temp/rainfall…)          lines 592–602
   r = rice_predict(m,temp,…,growth_stage)                line 605  ← REUSES src/predict.py
   risk = r['severity'] → outbreak Yes/No                 lines 608–609
returns labels/pests/sev/risk_counts/most_likely_pest    lines 646–666
```

### Template render + client charts

```
templates/analytics.html
   JSON island #analytics-data  {{ {historical,monthly,…}|tojson }}  lines 1099–1109
   JSON island #taxonomy-data   {{ crop_outbreaks|tojson }}          line 1113
   JSON island #records-data    {{ crop_records|tojson }}            line 1114
   JSON island #gis-config (predictApiUrl, cropModulesUrl)           lines 1116–1127
        ▼
   <script> ANALYTICS = JSON.parse(#analytics-data)                  line 1132
        ▼
   <script src="…/analytics_dashboard.js">                           line 1337
```

### `static/js/analytics_dashboard.js`

```
readJSON('records-data' / 'gis-config' / 'taxonomy-data') lines 19–23
DOMContentLoaded → buildFilterOptions + wire filters       lines 1107–1121
render()                                                   lines 1047–1063
   renderPestFrequency/Monthly/Yearly/WetDry/Heatmap       lines 1051–1055
   runMLOutlook(f)         → POST /api/predict             line 1058 (fetch at 413)
   maybeFetchCropModules(f) → GET /api/analytics/crop-modules line 1059
        ▼
fetchCropModules(crop,f,confirm)                           lines 717–742
   fetch(GIS.cropModulesUrl + qs)                          line 729
        ▼
app/routes.py : api_crop_modules()                         lines 1266–1295
   analytics.build_forecast_modules(crop,pest,…)           line 1288 (analytics.py 840–999)
   _build_risk_outlook(crop)                               line 1291 (routes.py 669–775)
   return jsonify({forecast, risk_outlook})                line 1292
        ▼
   renderRiskOutlook + renderForecastModules               lines 736–737
   new Chart(riskChart / riskDonut / lrChart / sarimaChart)  cropCharts[id] line 660
```

**Why:** `/analytics` is deliberately **separate from the classification
pipeline** (analytics.py docstring lines 1–40). It is demonstration forecasting
on the hybrid history. The Crop filter re-runs the *existing* statistical
functions / trained models through `/api/analytics/crop-modules` — **no
retraining at request time** (route docstring lines 1268–1272).

---

# 4. CROP INTELLIGENCE (`/crop-intelligence`)

```
GET /crop-intelligence
        ▼
app/routes.py : crop_intelligence()                       lines 1104–1132
   outbreak_summary = _build_outbreak_summary()            line 1120  (def 459–476)
   render_template('crop_intelligence.html',               lines 1121–1132
       outbreak_records = OUTBREAK_RECORDS,   ← routes.py:78  (REAL gov records)
       pagasa_monthly   = PAGASA_MONTHLY,     ← routes.py:59  (REAL PAGASA normals)
       crop_records     = analytics.build_crop_records(),  line 1128
       crop_provenance  = analytics.crop_provenance(),     line 1129
       crop_outbreaks   = crop_outbreaks(),                line 1130
       pagasa_chart_data= _build_pagasa_chart_data())      line 1131
        ▼
templates/crop_intelligence.html — JSON islands            lines 611–615
   #ci-gov-data        {{ outbreak_records|tojson }}        line 611
   #ci-records-data    {{ crop_records|tojson }}            line 612
   #ci-taxonomy-data   {{ crop_outbreaks|tojson }}          line 613
   #ci-provenance-data {{ crop_provenance|tojson }}         line 614
   #ci-pagasa-data     {{ pagasa_chart_data|tojson }}       line 615
   <script src="…/crop_intelligence.js">                    line 616
        ▼
static/js/crop_intelligence.js
   GOV    = readJSON('ci-gov-data')                         line 29
   RECS   = readJSON('ci-records-data')                     line 30
   TAX    = readJSON('ci-taxonomy-data')                    line 31
   PROV   = readJSON('ci-provenance-data')                  line 32
   PAGASA = readJSON('ci-pagasa-data')                      line 33
   CROPS  [{rice,mango,eggplant} + govKeys]                 lines 38–41
        ▼
   renderGovRecords(crop)  → new Chart(ci-govchart-*)       def from line 173
   PAGASA rainfall/temp charts (pagasaRainfallChart/        from line 216
                                pagasaTempChart)
   DOMContentLoaded → init                                  line 296
```

**Why:** this is the **historical / reference** counterpart to `/analytics`.
Two disclosed layers: (1) official Balanga City Agriculture Office records
(`OUTBREAK_RECORDS`, hard government evidence), (2) the project observation
dataset reused from analytics. **No model is loaded or trained here**
(route docstring lines 1106–1119).

---

# 5. DATASET → ML PIPELINE (training side)

Orchestrated by `run_pipeline.py` (Rice / Decision Tree) and `run_rf_pipeline.py`
(crops / Random Forest).

```
data/raw/pest_data.csv  +  data/raw/weather_data.csv
   (pest_data.csv = hybrid: real anchors is_real=1 + synthetic;
    weather_data.csv = REAL NASA POWER 2014–2024)
        ▼
run_pipeline.py : main()                                  lines 32–56
        ▼
[Phase 1] run_preprocessing()                             run_pipeline.py:39
   src/data_preprocessing.py : run_preprocessing()         lines 254–271
      load_pest_data()                                     line 261 (74–79)
      load_weather_data()                                  line 262 (98–137)
      preprocess_pest()                                    line 264 (142–152)
      aggregate_weather()                                  line 265 (155–176)
      merge_datasets()                                     line 266 (220–249)
      → data/processed/merged_data.csv                     lines 268–269
        ▼
[Phase 2] run_feature_engineering(merged)                 run_pipeline.py:42
   src/feature_engineering.py : run_feature_engineering()  lines 216–237
      add_temp_range / add_humidity_risk / add_season      lines 223–225
      add_severity (causal or quantile)                    line 226 (108–154)
      encode_growth_stage / encode_pest_label              lines 227–228
      → data/processed/features.csv  (+ pest_categories.pkl,
        pest_label_map.pkl, severity_thresholds.pkl)       lines 230–232
        ▼
[Phase 3] run_training()                                  run_pipeline.py:45
   src/train_model.py : run_training()                     lines 126–150
      FEATURE_COLS (10 features incl. rainfall)            lines 33–44
      joblib.dump(FEATURE_COLS → feature_cols.pkl)         line 137
      train_pest_model()  DecisionTree depth=6             lines 77–102 (fit 98)
         → models/pest_model.pkl                           line 99
      train_severity_model() DecisionTree depth=5          lines 105–121 (fit 117)
         → models/severity_model.pkl                       line 118
      → models/test_split.pkl                              lines 143–149
        ▼
[Phase 4] run_evaluation()                                run_pipeline.py:48
   src/evaluate_model.py : run_evaluation()                lines 177–224
      _load_artifacts()                                    line 182 (41–61)
      _compute_metrics() acc/prec/rec/f1/confusion         lines 193–202 (66–98)
      _feature_importance()                                lines 209,214 (101–107)
      _run_cross_validation() 5-fold StratifiedKFold       line 204 (110–172)
      → models/evaluation_results.json                     lines 219–221
        ▼
INFERENCE consumes the artifacts
   src/predict.py:_load_models() joblib.load(*.pkl)        lines 307–319
        ▼
   PREDICTION dict → app/routes.py _save_prediction()      lines 171–182
        ▼
   predictions.db  (INSERT)                                line 174
        ▼
   Dashboard _load_db_chart_data()                         routes.py 185–253
   History route SELECT                                    routes.py 1148–1183
   Analytics build_crop_records()                          analytics.py 235–286 (reads features.csv, not DB)
```

**Crops (Random Forest)** — `run_rf_pipeline.py` (steps documented lines 10–13):
`build_crop_datasets.py` → `data/processed/{mango,eggplant}_training.csv` →
`train_crop_rf.py:run()` (lines 163+) reads those CSVs (171–172), trains
RandomForest wrapped in `CalibratedClassifierCV` (lines 62–65), and dumps
`mango_pest_rf.pkl` (195), `mango_severity_rf.pkl` (196),
`eggplant_pest_rf.pkl` (217), `eggplant_severity_rf.pkl` (219),
`crop_feature_cols.pkl` (174), and `crop_models_report.json` (239–241).

---

# 6. FEATURE-ENGINEERING PARITY (train == inference)

**The claim:** training and inference build features with the *same code*, so
there is no train/serve skew.

### Training builds the feature columns
```
src/feature_engineering.py : run_feature_engineering()    lines 216–237
   add_temp_range()      df['temp_range']=tempmax-tempmin  lines 90–93
   add_humidity_risk()   df['humidity_risk']=classify_humidity  lines 96–99
   add_season()          df['season']=classify_season      lines 102–105
   encode_growth_stage() growth_stage_enc=encode_growth_stage_value lines 157–160
```
The DataFrame-level transforms call the **atomic functions**:
`classify_humidity` (lines 56–68), `classify_season` (71–76),
`encode_growth_stage_value` (79–85).

### Inference builds ONE row with the SAME atomic functions
```
src/feature_engineering.py : build_inference_row()        lines 181–211
   'temp_range':       tempmax - tempmin                   line 206
   'humidity_risk':    classify_humidity(humidity)         line 207  ← SAME fn as training (line 98)
   'season':           classify_season(month)              line 208  ← SAME fn as training (line 104)
   'growth_stage_enc': encode_growth_stage_value(stage)    line 209  ← SAME fn as training (line 159)
```

### Proof they are identical
* **Same module, same functions.** `add_humidity_risk` (line 98) and
  `build_inference_row` (line 207) both call `classify_humidity` — *one*
  definition (lines 56–68). No duplicated formula.
* **`predict.py` imports the inference builder directly:**
  `from feature_engineering import build_inference_row, …` — **predict.py:25**.
  Called at **predict.py:347**.
* **Crops too:** `predict_crops.py` imports `classify_humidity, classify_season`
  at **predict_crops.py:43** and uses them in `_build_crop_row` (**lines 102–105**).
* **Column order locked:** training persists `FEATURE_COLS`
  (train_model.py:33–44) → `feature_cols.pkl` (line 137). Inference reloads it
  (predict.py:318) and reindexes `X = X[feature_cols]` (**predict.py:348**), so
  the model always sees columns in training order.

`feature_engineering.py` module docstring states this explicitly: *"the single
source of truth for feature logic. Both the training pipeline AND predict.py
import from here"* (lines 4–9).

---

# 7. HTML → FLASK → PYTHON → DATA → RENDER (per page)

| Page | Template | Route (routes.py) | Python/data source | Render-back |
|---|---|---|---|---|
| Home | `index.html` | `index()` **870–872** | — | `render_template('index.html')` 872 |
| Predict | `predict.html` (form **36**) | `predict_view()` **923–1022** | `predict.py` / `predict_crops.py` → `predictions.db` (INSERT **174**) | `render_template('predict.html')` **1014** |
| Dashboard | `dashboard.html` (canvases **340/352/617**) | `dashboard()` **1025–1101** | `evaluation_results.json`, `crop_models_report.json`, `predictions.db` | `render_template` **1075** |
| Analytics | `analytics.html` (islands **1099–1127**) | `analytics_view()` **875–920** | `analytics.build_all()` → `features.csv`; `/api/analytics/crop-modules` | `render_template` **898** |
| Crop Intel | `crop_intelligence.html` (islands **611–615**) | `crop_intelligence()` **1104–1132** | `OUTBREAK_RECORDS` **78**, `PAGASA_MONTHLY` **59**, `build_crop_records()` | `render_template` **1121** |
| History | `history.html` (table **141**, filter form **24**) | `history()` **1140–1221** | `predictions.db` SELECT **1165** | `render_template('history.html')` **1207** |
| About | `about.html` | `about()` **1135–1137** | static (i18n in main.js) | `render_template` **1137** |
| API (JSON) | — | `api_predict()` **1224–1263** | same models as Predict | `jsonify` **1261** |

---

# 8. DATABASE CONNECTION (`predictions.db`)

### Table creation
```
app/__init__.py : _init_db()                              lines 10–36
   sqlite3.connect(DB_PATH)                                line 11
   CREATE TABLE IF NOT EXISTS predictions (…)              lines 12–29
     id, created_at, crop_type, barangay, month, temp,
     tempmax, tempmin, humidity, rainfall, growth_stage,
     predicted_pest, severity, confidence
   migration: ADD COLUMN rainfall if missing              lines 32–34
   called from create_app()                               line 50
```

### Connection helper (shared by every read/write)
```
app/routes.py : _get_db()                                 lines 165–168
   sqlite3.connect(DB_PATH); row_factory = sqlite3.Row
```

### INSERT (the only writer)
```
app/routes.py : _save_prediction()                        lines 171–182
   INSERT INTO predictions (crop_type,…,confidence)        lines 174–180
   VALUES (?,?,…)  ← parameterised (no SQL injection)
   conn.commit(); conn.close()                             lines 181–182
   Called by predict_view()  →  routes.py:1001
   (api_predict does NOT write — read-only JSON)
```

### SELECT readers

| Reader | Purpose | SQL | Lines |
|---|---|---|---|
| `_load_db_chart_data()` | Dashboard charts | `SELECT month,COUNT(*) GROUP BY month`; pest; severity; `SELECT * … LIMIT 10`; `COUNT(*)` | **197–222** |
| `_barangay_risk_summary()` | Dashboard map/risk | `SELECT … INNER JOIN (SELECT barangay,MAX(id) … GROUP BY barangay)` | **349–358** |
| `_barangay_prediction_history()` | Analytics GIS popups | `SELECT barangay,crop_type,month,predicted_pest,severity,confidence,created_at … ORDER BY id DESC` | **423–426** |
| `history()` | History page (paged + filtered) | `SELECT * … {WHERE} ORDER BY id DESC LIMIT ? OFFSET ?` + stats | **1161–1183** |

History also computes filtered stats:
`SELECT COUNT(*)` (1161), `SELECT severity,COUNT(*) GROUP BY severity` (1171),
top pest (1175), top barangay (1179).

**Where each surface reads:**
* **Dashboard** → `_load_db_chart_data` + `_barangay_risk_summary` (routes.py:1032,1061)
* **History** → inline SELECTs in `history()` (routes.py:1148–1183)
* **Analytics** → `_barangay_prediction_history()` (routes.py:894) for the GIS layer
  *only*; the analytics trend/forecast charts read `features.csv`, **not** the DB
  (`analytics.load_features` / `build_crop_records`).

---

# 9. JAVASCRIPT CONNECTION

### 9a. `main.js` (site-wide)
```
HTML element [data-i18n="key"]
        ▼
static/js/main.js : applyTranslations                     lines 921–928
   document.querySelectorAll('[data-i18n]') → swap innerHTML  lines 922–926
   placeholders [data-i18n-ph]                              lines 927–928
   EN dict ~lines 20–410 · FIL dict ~lines 440–800
```
No API call — pure presentation/i18n. (`predict.html` has its own inline
`<script>` for the growth-stage cascade, lines 463–537.)

### 9b. `analytics_dashboard.js`  (the interactive Trends page)
```
HTML data island #gis-config (predictApiUrl/cropModulesUrl)  analytics.html 1116–1127
        ▼
readJSON('gis-config')                                    js line 21
        ▼
User changes a filter → render()                          js lines 1047–1063
        ├─ runMLOutlook(f)  → fetch(GIS.predictApiUrl,POST) js line 413
        │        ▼
        │   routes.py api_predict()  1224–1263 → jsonify   (uses predict.py/predict_crops.py)
        │        ▼  Chart update (ML outlook)
        └─ maybeFetchCropModules(f) → fetchCropModules()   js line 1059
                 fetch(cropModulesUrl + qs)                js line 729
                       ▼
                 routes.py api_crop_modules() 1266–1295    → jsonify {forecast, risk_outlook}
                       ▼
                 renderForecastModules / renderRiskOutlook  js lines 736–737
                 new Chart(riskChart/riskDonut/lrChart/sarimaChart)  cropCharts[id] js 660
Export: exportCSV/exportXLS (filtered records)            js lines 1095–1104
```

### 9c. `crop_intelligence.js`
```
HTML data islands #ci-gov-data / #ci-records-data / …     crop_intelligence.html 611–615
        ▼
readJSON(...) → GOV/RECS/TAX/PROV/PAGASA                  js lines 29–33
        ▼
init() on DOMContentLoaded                                js line 296
   renderGovRecords → new Chart(ci-govchart-rice/…)       js from line 173
   PAGASA rainfall/temp charts                            js from line 216
```
**No fetch** — everything is server-embedded JSON islands (this page makes zero
API calls; all data is delivered by `crop_intelligence()` at render time).

### 9d. `dashboard.html` inline script (no separate dashboard.js)
```
{{ monthly_data|safe }} / {{ pest_data|safe }} / {{ fi_by_crop|tojson }}  lines 629–632
   new Chart(monthlyChart) 638 · new Chart(pestChart) 664 · new Chart(fiChart) 707
```
**No fetch** — data is rendered inline by the `dashboard()` route.

---

# 10. ONE MASTER CONNECTIVITY MAP

```
┌─────────────────────────── BUILD TIME (offline) ────────────────────────────┐
│                                                                              │
│ data/raw/pest_data.csv            data/raw/weather_data.csv (NASA POWER)     │
│        │                                  │                                  │
│        └───────────┬──────────────────────┘                                  │
│                    ▼                                                          │
│  data_preprocessing.run_preprocessing()        src/data_preprocessing.py 254 │
│        → data/processed/merged_data.csv                          (line 269)   │
│                    ▼                                                          │
│  feature_engineering.run_feature_engineering()  src/feature_engineering.py 216│
│        → data/processed/features.csv  + pest_categories.pkl      (line 232)   │
│                    ▼                                                          │
│  train_model.run_training()                     src/train_model.py 126        │
│        → models/pest_model.pkl (99) severity_model.pkl (118)                  │
│          feature_cols.pkl (137)  test_split.pkl (148)                         │
│                    ▼                                                          │
│  evaluate_model.run_evaluation()                src/evaluate_model.py 177      │
│        → models/evaluation_results.json                          (line 221)   │
│                                                                              │
│  [crops] build_crop_datasets → train_crop_rf.run()  src/train_crop_rf.py 163  │
│        → mango/eggplant *_rf.pkl + crop_models_report.json       (239–241)    │
└──────────────────────────────────────────────────────────────────────────────┘
                                   │  (artifacts on disk)
                                   ▼
┌─────────────────────────── REQUEST TIME (Flask) ────────────────────────────┐
│                                                                              │
│ Browser /predict (form)            templates/predict.html : 36                │
│        ▼                                                                      │
│ routes.predict_view()              app/routes.py 923–1022                     │
│        ├─ Rice  → predict.predict()         src/predict.py 322  (DT .pkl 315) │
│        ├─ Mango → predict_mango_ml()        src/predict_crops.py 112 (RF 119) │
│        └─ Eggplant → predict_eggplant_ml()  src/predict_crops.py 188          │
│        │     each calls build_inference_row()  feature_engineering.py 181     │
│        ▼                                                                      │
│ attach_outbreak_type()             src/pest_taxonomy.py 148  (label only)     │
│        ▼                                                                      │
│ _save_prediction() → INSERT        app/routes.py 171  →  predictions.db (174) │
│        ▼                                                                      │
│ render_template('predict.html')    app/routes.py 1014                         │
│                                                                              │
│ predictions.db  ─────────────┬──────────────┬───────────────┐                │
│        ▼                     ▼              ▼               ▼                 │
│ Dashboard               History         Analytics-GIS   (charts via JS)       │
│ _load_db_chart_data     history()       _barangay_       Chart.js             │
│ routes.py 185           routes.py 1140  prediction_      dashboard.html 638   │
│                                         history() 412                          │
│                                                                              │
│ features.csv ──► analytics.build_all()  src/analytics.py 757 ──► analytics.html│
│                  (+ /api/analytics/crop-modules → build_forecast_modules 840) │
│                                                                              │
│ OUTBREAK_RECORDS + PAGASA_MONTHLY ──► crop_intelligence() routes.py 1104      │
│                  ──► crop_intelligence.js (Chart.js)                          │
└──────────────────────────────────────────────────────────────────────────────┘
```

### Master arrow table (file · function · lines)

| # | From | To | File · Function · Lines |
|---|---|---|---|
| 1 | raw CSVs | merged | `data_preprocessing.run_preprocessing` · 254–271 |
| 2 | merged | features | `feature_engineering.run_feature_engineering` · 216–237 |
| 3 | features | DT models | `train_model.run_training` · 126–150 (dump 99,118,137) |
| 4 | DT models | metrics JSON | `evaluate_model.run_evaluation` · 177–224 (dump 221) |
| 5 | crop CSVs | RF models | `train_crop_rf.run` · 163+ (dump 195,196,217,219; report 241) |
| 6 | form POST | controller | `routes.predict_view` · 923–1022 |
| 7 | controller | Rice DT | `predict.predict` · 322–406 (load 315–318) |
| 8 | controller | crop RF | `predict_crops.predict_mango_ml`/`predict_eggplant_ml` · 112 / 188 |
| 9 | both | features | `feature_engineering.build_inference_row` · 181–211 |
| 10 | result | taxonomy label | `pest_taxonomy.attach_outbreak_type` · 148–167 |
| 11 | result | DB write | `routes._save_prediction` · 171–182 (INSERT 174) |
| 12 | DB | dashboard | `routes._load_db_chart_data` · 185–253 |
| 13 | DB | history | `routes.history` · 1140–1221 (SELECT 1165) |
| 14 | DB | analytics GIS | `routes._barangay_prediction_history` · 412–456 |
| 15 | features | trends/forecast | `analytics.build_all` · 757–810 |
| 16 | filter change | API | `routes.api_crop_modules` · 1266–1295 → `analytics.build_forecast_modules` · 840–999 |
| 17 | gov+PAGASA | crop intel | `routes.crop_intelligence` · 1104–1132 |

---

## Defense cheat-sheet (panel asks → file:line to open)

- *"Where does the form submit?"* → `templates/predict.html:36`
- *"Where is the controller?"* → `app/routes.py:923` (`predict_view`)
- *"Where does Rice run the model?"* → `src/predict.py:351–352` (`predict`/`predict_proba`)
- *"Where is the model loaded?"* → `src/predict.py:315–318` (`_load_models`)
- *"Prove train and inference use the same features"* → `src/feature_engineering.py:98` vs `:207` (both call `classify_humidity`, defined `:56`)
- *"Where is the prediction saved?"* → `app/routes.py:174` (INSERT)
- *"Where does the table get created?"* → `app/__init__.py:12–29`
- *"Where do dashboard charts get their numbers?"* → `app/routes.py:197–222`
- *"Where is the forecast computed?"* → `src/analytics.py:654` (LinearRegression), `:722` (SARIMAX)
- *"Where is the Decision-Tree 12-month outlook?"* → `app/routes.py:605` (reuses `rice_predict`)
- *"Where is Pest vs Disease decided?"* → it is **not predicted** — `src/pest_taxonomy.py:148` only *labels* the model's chosen class
- *"Where are the official government records?"* → `app/routes.py:78` (`OUTBREAK_RECORDS`)
```
```
```

> **Verified against the working tree on 2026-06-26.** Line numbers correspond to
> the files as they currently exist; if a file is edited, re-run the trace.
