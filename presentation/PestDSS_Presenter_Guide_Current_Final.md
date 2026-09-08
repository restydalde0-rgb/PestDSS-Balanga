# PestDSS Teacher/Defense Presenter Guide — Current Final

Current-state basis: refreshed documentation plus current managed CSV, registry and artifact inspection on 2026-09-08, after the Rice dataset cut to 2024 and the Rice retrain. This guide follows the same 28-part order as the final presentation.

## Defense operating rules

- Use a prepared Agriculture Staff account first, then sign out and use a prepared administrator account. Never reveal passwords.
- Keep a known safe prediction scenario ready. Submitting the normal `/predict` form creates one saved prediction; announce this before clicking the final confirmation.
- Do not run classifier training, forecast backtesting, classifier restore, user deletion, or database restore merely to prove that the controls exist. Open confirmation views, explain safeguards, then cancel unless the defense plan explicitly authorizes a state change.
- Describe predictions as decision support, forecasts as monthly project observation-frequency projections, confidence as class probability, OOD as a reliability warning, and MASE as error.
- Git/GitHub is developer source/version backup only. It is not part of PestDSS operations.

## Current facts to memorize

- Architecture: 3 blueprints; 2 auth routes, 11 main routes, 62 admin routes, 1 static route; 76 total.
- Database: 224 predictions, 2 users, 472 audit rows, 23 classifier-version rows, 8 forecast-version rows.
- Managed datasets: Rice 1,797 × 21 covering 2014–2024; Mango 836 × 21; Eggplant 613 × 21; Weather Reference 15 × 33.
- Current `is_real` composition derived from the managed CSVs: Rice 2 real / 1,795 generated; Mango 5 / 831; Eggplant 4 / 609.
- Active classifiers: `rice_v20260907_211002` for Rice; `crops_v20260907_034724_preremoval` for the shared Mango/Eggplant track.
- Active forecasts: Rice `forecast_rice_v20260907_211038`, Mango `forecast_mango_v20260803_230818`, Eggplant `forecast_eggplant_v20260813_162828`. All three read dataset Current.
- Latest verified suite: 311 passed across 9 test modules.

## 1. Login / roles

**1. WHAT PAGE TO OPEN**  
Open `/login` in a clean browser window. Keep both a prepared Agriculture Staff account and a prepared administrator account available without displaying credentials.

**2. WHAT TO CLICK**  
Sign in first as Agriculture Staff. Open the account menu to show the signed-in identity and role. After the staff walkthrough, use Logout, return to `/login`, and sign in as administrator. Do not demonstrate failed-password attempts unless the panel specifically asks, because every attempt is audited.

**3. WHAT TO POINT AT**  
Point to the CSRF-protected sign-in form, the role-aware navigation, the account menu, and the absence of the Administration menu for staff. After administrator login, point to the Administration menu and its extra modules.

**4. WHAT TO SAY**  
“Authentication determines who is logged in. Authorization determines what that account may access. Passwords are stored as one-way hashes. Every request reloads the account from SQLite, so a deleted or deactivated account loses access even if an old session cookie remains. Main pages require an active account; all 62 admin rules require the administrator role.”

Agriculture Staff navigation: Home, Predict, Dashboard, Trends & Forecast, Crop Intelligence, History, About, Logout. The administrator receives all staff functions plus Dataset Management, Dataset Intelligence, Data Understanding / EDA, Data Preparation, ML Management, Classifier Restore Version, Model Understanding, Forecast Model Management, Prediction Intelligence, Research Validation, System Excellence, User Management, Backup & Restore, and Audit Log.

**5. WHAT NOT TO CLAIM**  
Do not say that hiding a menu item is the security control. The server-side route guard is the control; the menu is only the visible role-aware interface. Do not expose or describe stored password hashes as decryptable passwords.

**6. POSSIBLE TEACHER QUESTION**  
“If an administrator deactivates a user who is already logged in, does the old browser session continue working?”

**7. RECOMMENDED ANSWER**  
“No. `load_logged_in_user` reloads the current user row on every request. If the row is missing or inactive, the session is cleared and login is required again.”

## 2. Home

**1. WHAT PAGE TO OPEN**  
Open `/` after Agriculture Staff login.

**2. WHAT TO CLICK**  
Use the Home navigation link. Briefly hover over or point to the primary actions such as starting a prediction, opening the dashboard, and viewing system information. If the onboarding/help control is visible, open it and close it after showing that help is available inside the application.

**3. WHAT TO POINT AT**  
Point to the localized decision-support purpose, monitored crops, CRISP-DM orientation, and direct paths to prediction and monitoring. Also point to the bilingual/contextual help controls if available.

**4. WHAT TO SAY**  
“PestDSS is a localized Balanga City decision-support system for Rice, Mango, and Eggplant. Its staff workflow begins with submitted conditions, produces a pest/disease class and separate severity, saves normal form predictions, and then exposes monitoring, historical intelligence, and governed forecasts. It supports agricultural judgment; it does not replace field inspection.”

**5. WHAT NOT TO CLAIM**  
Do not describe the Home page as a model-training page or a live surveillance feed. Do not say the system independently confirms biological outbreaks.

**6. POSSIBLE TEACHER QUESTION**  
“Why call it a decision-support system instead of an automatic diagnosis system?”

**7. RECOMMENDED ANSWER**  
“The outputs are predictions from project data and models. The interface adds confidence, explanation, advice, provenance, and reliability warnings, but final field interpretation remains with qualified staff.”

## 3. Predict

**1. WHAT PAGE TO OPEN**  
Open `/predict`.

**2. WHAT TO CLICK**  
Select a crop, barangay, month, and growth stage. Demonstrate Manual Input, or click Current Weather/Historical Weather only to pre-fill editable weather fields. Enter or review mean, maximum, and minimum temperature, humidity, and rainfall. Click the prediction submission control once the scenario is complete; this opens the review step before persistence.

**3. WHAT TO POINT AT**  
Point to the crop selector; barangay selector; month and growth stage; the six raw user values; weather mode/provenance information; and the fact that pre-filled values remain editable. Point out that the available weather point is not claimed as exact barangay measurement.

**4. WHAT TO SAY**  
“The six raw numeric/time inputs are month, mean temperature, maximum temperature, minimum temperature, humidity, and rainfall, plus the selected growth stage. The backend derives temperature range, humidity risk, season, and growth-stage encoding. The estimator receives exactly ten ordered features: Month, temp, tempmax, tempmin, humidity, rainfall, temp_range, humidity_risk, season, growth_stage_enc.”

“Barangay is localization metadata. Weather source, mode, reference, retrieval time, edit status, and rainfall period are provenance metadata attached after inference. Neither category enters the classifier feature frame.”

**5. WHAT NOT TO CLAIM**  
Do not say barangay or the weather-provider name is an ML feature. Do not say weather pre-fill chooses the prediction. Do not say Area Affected is an inference input; it is excluded because it is unavailable at prediction time and creates leakage risk.

**6. POSSIBLE TEACHER QUESTION**  
“Why collect barangay if it does not enter the model?”

**7. RECOMMENDED ANSWER**  
“It localizes the saved record for history, dashboard summaries, and GIS/context. Keeping it outside the model also avoids implying unsupported barangay-specific predictive learning.”

## 4. Prediction review

**1. WHAT PAGE TO OPEN**  
Stay on `/predict` with a completed form and the review modal open.

**2. WHAT TO CLICK**  
Click the form’s Generate/Review control to open the modal. Expand or inspect the summary and any training-range warning. For a read-only demonstration, click Cancel after explaining it. For the planned saved-prediction demonstration, click the final confirmation once and announce that it will create one database row.

**3. WHAT TO POINT AT**  
Point to the summarized crop, location, month, weather, and growth-stage values; any OOD/training-range warning; and the final confirmation boundary between review and model execution/persistence.

**4. WHAT TO SAY**  
“This is the human review checkpoint. The server still performs its own validation: supported crop and barangay, valid month and stage, humidity range, non-negative rainfall, and consistent maximum/mean/minimum temperatures. An OOD message means a submitted condition is outside recorded training ranges. It annotates reliability but does not replace or override the estimator.”

**5. WHAT NOT TO CLAIM**  
Do not say the review modal itself saves or predicts. Do not say OOD automatically switches to a rule result. Do not imply that a warning proves the final class is wrong.

**6. POSSIBLE TEACHER QUESTION**  
“What happens if the user edits a weather value after it was fetched?”

**7. RECOMMENDED ANSWER**  
“The edited numeric value is what enters the feature vector. The system separately records provenance and modification details so the result remains explainable.”

## 5. Prediction result

**1. WHAT PAGE TO OPEN**  
Show the rendered result after a successful normal `/predict` submission.

**2. WHAT TO CLICK**  
Expand result details, model/data/weather disclosure, explanation, advice, probability display, taxonomy, and reliability information as available. Use the link to Dashboard or History only after the result has been explained.

**3. WHAT TO POINT AT**  
Point to predicted pest/disease, separately predicted severity, class probability/confidence, model method/version, dataset relationship, weather provenance, OOD warning, explanation, and management advice. For Mango/Eggplant, point to the method tag showing whether calibrated ML or fallback answered.

**4. WHAT TO SAY**  
“Rice pest classification uses a Decision Tree and Rice severity uses a Random Forest. Mango and Eggplant pest and severity use calibrated Random Forests. Their rule module is an automatic failure fallback only when the crop ML artifacts cannot load or inference fails. Confidence is a model class probability; it is not field accuracy. A normal form prediction is saved with actor and provenance, then becomes available to Dashboard, History, Prediction Intelligence, Research Validation, and Audit-related evidence.”

**5. WHAT NOT TO CLAIM**  
Do not call the output a confirmed field diagnosis. Do not call confidence agricultural accuracy. Do not describe rule logic as the normal Mango/Eggplant model.

**6. POSSIBLE TEACHER QUESTION**  
“Does the fallback silently pretend to be the machine-learning model?”

**7. RECOMMENDED ANSWER**  
“No. The method is tagged. On fallback, confidence is withheld because it would not represent a calibrated model probability.”

## 6. Dashboard

**1. WHAT PAGE TO OPEN**  
Open `/dashboard`.

**2. WHAT TO CLICK**  
Apply one crop or barangay filter, then clear it. Expand Outbreak Intelligence and Model Performance. If a map or barangay control is available, select one item to show scoped display behavior.

**3. WHAT TO POINT AT**  
Point to saved-prediction totals, crop/severity distributions, barangay summaries, model evidence, filter scope, empty/zero handling, and any disclosed fallback to prepared summaries when saved predictions are insufficient.

**4. WHAT TO SAY**  
“The dashboard primarily summarizes saved operational predictions. It does not rerun the classifier just to draw a chart. Where a prepared-data fallback is used for an empty view, the interface discloses that source. Barangay appears here as localization and monitoring context even though it is not a classifier input.”

**5. WHAT NOT TO CLAIM**  
Do not describe dashboard counts as independently confirmed outbreaks. Do not interpret a lack of saved records as proof that pests were absent.

**6. POSSIBLE TEACHER QUESTION**  
“Are dashboard numbers training data, prediction records, or official surveillance?”

**7. RECOMMENDED ANSWER**  
“The normal operational source is the saved `predictions` table. If a view lacks saved records and uses prepared summaries, the UI states that fallback. Neither should be relabeled as official field surveillance.”

## 7. History

**1. WHAT PAGE TO OPEN**  
Open `/history`.

**2. WHAT TO CLICK**  
Filter by crop, barangay, or severity; apply the filter; clear it; move through pagination if multiple pages exist. Demonstrate CSV or spreadsheet export only if exporting a local file is acceptable in the defense environment.

**3. WHAT TO POINT AT**  
Point to creation time, crop, barangay, submitted conditions, predicted pest/disease, severity, confidence, predicted-by identity, and filter/pagination controls.

**4. WHAT TO SAY**  
“History reads saved normal-form predictions. The row preserves the original inputs, outputs, actor, and weather provenance. This gives operational traceability without rerunning the model, so later model changes do not rewrite past decisions.”

**5. WHAT NOT TO CLAIM**  
Do not claim History is the original agricultural source dataset. Do not imply that exporting a table retrains or changes any model.

**6. POSSIBLE TEACHER QUESTION**  
“If a classifier version is restored later, do old prediction rows change?”

**7. RECOMMENDED ANSWER**  
“No. Existing rows remain historical records. The next prediction uses the currently deployed/restored artifacts; old rows are not recomputed.”

## 8. Trends & Forecast

**1. WHAT PAGE TO OPEN**  
Open `/analytics`.

**2. WHAT TO CLICK**  
Use the Rice, Mango, and Eggplant crop shortcuts. Move between Records, Historical Patterns, ML Outlook, Approved Projection, Exploratory Projection, and Notes. Apply one exploratory filter or horizon, then return to the approved crop-level package. Expand package details and limitations.

**3. WHAT TO POINT AT**  
Point to the separation between descriptive history, classifier-based risk outlook, exploratory filtered projections, and active approved forecast packages. Show each crop’s active package and the dataset-state badge.

**4. WHAT TO SAY**  
“All three crops have active approved forecasts, and all three currently show dataset Current. Rice uses `forecast_rice_v20260907_211038`, Linear Trend + Monthly Seasonality, fitted over 2014–2024 and projecting 2025 through 2029. Mango uses `forecast_mango_v20260803_230818`. Eggplant uses `forecast_eggplant_v20260813_162828`. Read each package’s MASE off its own card rather than from memory; today they are 0.7491, 0.7998 and 0.8686.”

“Activation and dataset currency answer different questions. Active describes the approved registry pointer; the dataset badge describes whether the package fingerprint still matches the managed file on disk. An active forecast may remain served while that relationship goes stale. All three packages read Current today because each was fitted from the file now in place; if a managed CSV changes afterwards, the badge turns to Needs Revalidation and PestDSS keeps serving the approved package with that warning visible.”

“MASE is an error metric. Below 1 means the model’s scaled historical-backtest error was lower than the seasonal-naive baseline. It is not a percentage score. The forecast target is monthly project observation frequency.”

**5. WHAT NOT TO CLAIM**  
Do not convert the Rice MASE into a percentage accuracy. Do not describe the target as guaranteed outbreaks, affected hectares, or confirmed future field cases. Do not merge approved and exploratory projections into one lifecycle.

**6. POSSIBLE TEACHER QUESTION**  
“What happens to an active forecast if the managed dataset changes after approval?”

**7. RECOMMENDED ANSWER**  
“It stays approved and active and keeps being served, but its dataset badge changes to Needs Revalidation, because the stored fingerprint no longer matches the managed file. PestDSS shows that warning rather than silently withdrawing the package, until an administrator intentionally revalidates and governs a replacement. All three crops read Current today; the Rice package was refitted after the Rice dataset was cut to 2024.”

## 9. Crop Intelligence

**1. WHAT PAGE TO OPEN**  
Open `/crop-intelligence`.

**2. WHAT TO CLICK**  
Use the Climate, Rice, Mango, Eggplant, and Transparency shortcuts. Expand one crop’s documented records, heatmap, and management section.

**3. WHAT TO POINT AT**  
Point to crop-specific historical observations, climate context, pest/disease taxonomy, month patterns, source/transparency statements, and the distinction between context and current prediction.

**4. WHAT TO SAY**  
“Crop Intelligence organizes documented historical/project observations and agronomic context. It helps staff interpret patterns, but it is separate from submitting a new classifier request and separate from the governed forecast registry.”

**5. WHAT NOT TO CLAIM**  
Do not present the historical heatmap as a live outbreak map. Do not say every generated observation is an independently confirmed field case.

**6. POSSIBLE TEACHER QUESTION**  
“How should the real/generated composition affect interpretation?”

**7. RECOMMENDED ANSWER**  
“The managed datasets transparently mark provenance. Current counts are Rice 2 real and 1,795 generated, Mango 5 and 831, Eggplant 4 and 609. Generated observations expand coverage around sparse field anchors, so model fit does not substitute for independent field validation.”

## 10. Admin overview

**1. WHAT PAGE TO OPEN**  
After administrator login, open the Administration dropdown from any page.

**2. WHAT TO CLICK**  
Open the dropdown and move through the menu without executing state-changing controls. Start with Dataset Management, then explain the intended flow through data understanding, modeling, evidence, governance, users, recovery, and audit.

**3. WHAT TO POINT AT**  
Point to the administrator-only modules and the fact that the same account still has every staff page. Relate the UI to the architecture: 3 blueprints and 76 routes—2 auth, 11 main, 62 admin, and 1 static.

**4. WHAT TO SAY**  
“The administrator is not a different application. It is an authorized role inside the same Flask system. The server has three blueprints: auth, main, and admin. Operational state spans SQLite plus managed CSVs and verified model packages. The live database contains 224 predictions, 2 users, 472 audit rows, 23 classifier-version rows, and 8 forecast-version rows.”

“Autonomous does not mean uncontrolled retraining and deployment. It means the normal operational data, model, forecast, recovery, security, and administrative workflows can be completed inside PestDSS without developer terminal commands, manual model-file copying, unnecessary Flask restart, or Git operations. Intentional administrator decisions remain appropriate.”

**5. WHAT NOT TO CLAIM**  
Do not include Git in the operational architecture. Do not say every administrator page mutates data; the analysis/evidence pages are read-only except audited temporary exports.

**6. POSSIBLE TEACHER QUESTION**  
“Why is autonomy compatible with administrator confirmation?”

**7. RECOMMENDED ANSWER**  
“Autonomy removes developer-only operational dependencies. It does not remove governance. High-impact changes still require authenticated, authorized, intentional actions.”

## 11. Dataset Management

**1. WHAT PAGE TO OPEN**  
Open `/admin/datasets` and, if useful, open one dataset detail page.

**2. WHAT TO CLICK**  
Select Rice, Mango, Eggplant, and Weather cards to show status. Open a dataset detail view. Open the Import Dataset modal, explain the fixed contract and rejected-row report, then cancel. Point to Add/Edit/Delete, Export, and the card-level Remove/Restore controls without mutating live data. If a rejected report exists, show its separate download control.

**3. WHAT TO POINT AT**  
Point to row/column counts, fingerprints, Current/Needs Retraining/Needs Revalidation/Dataset Removed badges, last-import status, validation status, backup/export controls, and the distinct message for a rejected candidate upload versus an invalid active file.

**4. WHAT TO SAY**  
“The four managed datasets are Rice 1,797 × 21, Mango 836 × 21, Eggplant 613 × 21, and Weather Reference 15 × 33. Supporting pipeline files are `pest_data.csv` 467 × 16 and `merged_data.csv` 467 × 16.”

“From the current managed CSV fields, Rice contains 2 real and 1,795 generated rows across 2014–2024; Mango 5 real and 831 generated; Eggplant 4 real and 609 generated. These exact counts were derived from the current files, not carried forward from an older deck.”

“Phase 1 made import and row CRUD safe and immediately visible: exact schema, validation, canonicalization, rejected-row evidence, deterministic derivation, backup, atomic write, verification, alias-aware cache invalidation, new fingerprint/status, and audit. A rejected upload never replaces the healthy active file.”

**5. WHAT NOT TO CLAIM**  
Do not infer data quality from row count alone. Do not call generated rows official field observations. Do not say an import automatically retrains a classifier or rebuilds a forecast.

**6. POSSIBLE TEACHER QUESTION**  
“Why can an import fail while the dataset card remains healthy?”

**7. RECOMMENDED ANSWER**  
“Validation occurs before replacement. The failed candidate is recorded separately, while the verified active file remains unchanged. The UI distinguishes the last attempt from active-file validity.”

## 12. Dataset Intelligence

**1. WHAT PAGE TO OPEN**  
Open `/admin/dataset-intelligence`.

**2. WHAT TO CLICK**  
Switch among Rice, Mango, Eggplant, and Weather. Expand Overview, Readiness, Validation, Quality, Completeness, Duplicates, Coverage, Dictionary, Limitations, and Recommendations.

**3. WHAT TO POINT AT**  
Point to schema compliance, missing values, duplicates, temporal/category coverage, provenance fields, fingerprint, and the column dictionary’s explicit model-use classification.

**4. WHAT TO SAY**  
“This is a read-only data-understanding page. It profiles the current managed file and explains each field. It does not import, edit, train, predict, or move a version pointer. The dictionary makes the feature boundary explicit: Month and environmental/derived features enter classification; barangay, Year, Area Affected, and provenance do not.”

**5. WHAT NOT TO CLAIM**  
Do not describe this page as a cleansing or training action. Do not interpret completeness as proof of representative field sampling.

**6. POSSIBLE TEACHER QUESTION**  
“Why separate Dataset Intelligence from Dataset Management?”

**7. RECOMMENDED ANSWER**  
“The separation makes read-only understanding distinct from mutation. Staff can inspect quality and readiness before deciding whether an intentional managed-data change is justified.”

## 13. Data Understanding / EDA

**1. WHAT PAGE TO OPEN**  
Open `/admin/eda`.

**2. WHAT TO CLICK**  
Select each managed dataset tab. Expand summary, distributions, categorical counts, time patterns, relationships, and limitations. Use the Rice view to discuss month-by-pest patterns, then switch to Weather to demonstrate that the page is not limited to classifier training tables.

**3. WHAT TO POINT AT**  
Point to dynamic statistics and charts generated from the selected current managed file, axes/units, sample size, missing/duplicate summaries, and disclosed limitations.

**4. WHAT TO SAY**  
“EDA supports CRISP-DM Data Understanding. It describes patterns and relationships in the current data. A heatmap or correlation is evidence for investigation, not proof of causation. Viewing EDA is read-only and never executes training or changes a model package.”

**5. WHAT NOT TO CLAIM**  
Do not claim a visually strong pattern proves causality. Do not imply an EDA chart is an active approved forecast.

**6. POSSIBLE TEACHER QUESTION**  
“How do you prevent EDA from leaking targets into inference?”

**7. RECOMMENDED ANSWER**  
“EDA may examine target relationships for research, but the deployed classifier contract is separately fixed to ten inference-available fields. Area Affected and target/provenance fields are excluded from the estimator input.”

## 14. Data Preparation

**1. WHAT PAGE TO OPEN**  
Open `/admin/data-preparation`.

**2. WHAT TO CLICK**  
Switch among crop datasets and expand cleaning, canonicalization, derived features, label/target handling, leakage exclusions, readiness, and limitations. Use the links back to Dataset Management and forward to ML Management to explain the operating sequence.

**3. WHAT TO POINT AT**  
Point to deterministic derived fields, Rice label construction, the ten-feature order, excluded fields, and dataset readiness/fingerprint results.

**4. WHAT TO SAY**  
“Phase 1 separated Rice dataset preparation from deployed classifier artifacts. Dataset preparation derives table fields and deterministic Rice labels, but it does not overwrite deployed estimators, categories, or label-map files. Training owns artifact persistence. This prevents a data-view action from silently becoming deployment.”

**5. WHAT NOT TO CLAIM**  
Do not say opening this page runs preprocessing, training, or file mutation. Do not say deterministic label encoding makes the labels biologically validated.

**6. POSSIBLE TEACHER QUESTION**  
“What changed technically to prevent preparation from silently changing the model?”

**7. RECOMMENDED ANSWER**  
“Preparation calls pure feature derivation and keeps the set of self-persisted deployment artifacts empty. Only the verified training workflow writes the classifier artifacts.”

## 15. ML Management

**1. WHAT PAGE TO OPEN**  
Open `/admin/ml`.

**2. WHAT TO CLICK**  
Show the Rice training control and the shared Mango & Eggplant training control. Open the current status/results area and Model Version History. If the Advanced Tools section is present, expand it only to distinguish research/developer-oriented tasks from the normal two-track training controls. Do not start a live training job during the defense.

**3. WHAT TO POINT AT**  
Point to Needs Retraining/current-dataset status, live job console/status, last verified result, the active version badges, version fingerprints, the per-track Remove model control and its Model Removed status, and the separate tracks: `rice` and shared `crops`.

**4. WHAT TO SAY**  
“The active Rice classifier is `rice_v20260907_211002`, trained after the Rice dataset was cut to 2024. There are 19 registered Rice versions, and the active version’s dataset fingerprint matches the current managed Rice dataset. The active shared-crops classifier is `crops_v20260907_034724_preremoval` with 4 registered versions. Its `_preremoval` suffix is not a special kind of model: removing a track archives its artifacts as an ordinary version first, and this row is the snapshot that Restore Version put back. Its Mango and Eggplant fingerprints are NULL, so the dataset relationship is Unverified, not confirmed current.”

“Rice uses a Decision Tree for pest class and Random Forest for severity. Mango and Eggplant use calibrated Random Forests for pest and severity. Successful classifier training follows train → evaluate → verify → archive/register → deploy. The verified output is deployed automatically; the classifier lifecycle does not use the forecast candidate/approval/activation state machine.”

**5. WHAT NOT TO CLAIM**  
Do not say Mango and Eggplant currently have verified classifier dataset matches. Do not present the shared crops training control as independently selectable per crop. Do not describe classifier training as waiting for a separate candidate approval step.

**6. POSSIBLE TEACHER QUESTION**  
“Why do Mango and Eggplant show Unverified if their models are active?”

**7. RECOMMENDED ANSWER**  
“Active identifies the deployed registry row. Dataset Match Unverified means the legacy row did not record trustworthy per-dataset fingerprints. The models remain usable, but lineage cannot be claimed until a future in-app shared-crops retrain records the fingerprints.”

## 16. Classifier Version History / Restore

**1. WHAT PAGE TO OPEN**  
Stay on `/admin/ml` and scroll to Model Version History.

**2. WHAT TO CLICK**  
Choose an inactive compatible version and click Restore Version to open the confirmation modal. Point to the target track/version and dataset-state disclosure, then cancel. Only submit if a separately authorized restore rehearsal has a verified rollback plan.

**3. WHAT TO POINT AT**  
Point to the inactive/active status, Current Dataset / Dataset Changed / Dataset Match Unverified badge, archive availability including the snapshots written by Remove model, disabled states during training or unsafe archives, CSRF-bearing confirmation, and the active row after a successful restore.

**4. WHAT TO SAY**  
“Phase 2 is complete for both Rice and the shared crops track. The administrator selects an older version; preflight verifies the row, track, inactive state, no training conflict, archive containment, and required non-empty/parseable artifacts. PestDSS snapshots current deployed artifacts, replaces files safely, verifies hashes and serialized loads, settles a legacy Rice label map from restored categories when exact, then uses `BEGIN IMMEDIATE` to deactivate the prior track version, activate the target, verify exactly one active row, and commit. Caches are invalidated, the action is audited, and the next prediction reads the restored artifacts.”

“If any file or database phase fails, PestDSS restores previous files, removes introduced files, rolls back pointer state, clears caches, and audits failure. There is no partial unique index on `model_versions`; the exactly-one-active invariant is verified inside the transaction.”

“Audit actions are Classifier Restore Started, Classifier Restore Succeeded, and Classifier Restore Failed. Removal records Model Removed, and the managed-data equivalents are Dataset Removed and Dataset Restore.”

**5. WHAT NOT TO CLAIM**  
Do not say restore retrains the model. Do not say current dataset contents reconstruct a legacy Rice map. Do not invent a database index or a separate classifier activation screen.

**6. POSSIBLE TEACHER QUESTION**  
“How do you prevent a half-restored classifier if the database update fails after file copying?”

**7. RECOMMENDED ANSWER**  
“The workflow snapshots the currently deployed track before replacement. A later failure restores those files, removes files introduced by the target package, rolls back the database transaction, clears caches, and leaves the prior active pointer intact.”

## 17. Model Understanding

**1. WHAT PAGE TO OPEN**  
Open `/admin/model-understanding`.

**2. WHAT TO CLICK**  
Switch among Rice, Mango, and Eggplant. Expand stored performance, confusion matrix, feature importance, configuration, version history, limitations, and comparison sections. Use Export only if a temporary report download is acceptable.

**3. WHAT TO POINT AT**  
Point to stored evaluation evidence, estimator type, feature importance, class-level errors, version metadata, dataset relationship, and limitations. Emphasize that the page reads existing reports rather than fitting a new model.

**4. WHAT TO SAY**  
“Model Understanding turns stored evaluation and version evidence into an interpretable review. Feature importance indicates how a fitted model used inputs; it does not prove causal agronomy. The page also exposes algorithm/version/data limitations so teachers can connect a displayed metric to the deployed artifact.”

**5. WHAT NOT TO CLAIM**  
Do not equate held-out or cross-validation performance with independent field validation. Do not infer biological causality from feature importance.

**6. POSSIBLE TEACHER QUESTION**  
“Why is a high internal evaluation score not enough?”

**7. RECOMMENDED ANSWER**  
“The crop datasets contain many generated observations around sparse real anchors. Internal evaluation measures consistency within that evidence distribution; external field validation is still required for stronger generalization claims.”

## 18. Forecast Model Management

**1. WHAT PAGE TO OPEN**  
Open `/admin/forecast`.

**2. WHAT TO CLICK**  
Switch among Rice, Mango, and Eggplant. Open the Active Models and Version History views. Point to Validate Dataset, Fit & Backtest, Approve, Reject, Activate, Restore Previous Version, artifact download, and report export. Do not run or change lifecycle state during the defense.

**3. WHAT TO POINT AT**  
Point to readiness, dataset fingerprint relationship, continuous monthly series facts, candidate comparison, champion, MASE, validation status, approval status, active flag, horizon, limitations, and version package.

**4. WHAT TO SAY**  
“Forecast governance is intentionally separate from classifier training: validate → backtest → draft candidate → approve → activate → restore. Validate creates no version. Backtest compares Seasonal Naive, Linear Trend + Monthly Seasonality, and SARIMA using rolling historical folds. Approve still leaves the candidate inactive. Activate serves an approved verified package. Restore reuses that verified activation path.”

“All three crops have active approved packages, and all three read dataset Current. Rice: `forecast_rice_v20260907_211038`, backtested over nine expanding-window folds, MASE 0.7491 against a 0.8964 Seasonal Naive baseline, projecting 2025-01 through 2029-12. Mango: `forecast_mango_v20260803_230818`, MASE 0.7998. Eggplant: `forecast_eggplant_v20260813_162828`, MASE 0.8686. Each champion is Linear Trend + Monthly Seasonality. Quote each figure from the package card in front of you, because a refit changes it.”

**5. WHAT NOT TO CLAIM**  
Do not say approval and activation are the same action. Do not call the forecast target field-confirmed outbreaks. Do not treat MASE as a percentage.

**6. POSSIBLE TEACHER QUESTION**  
“Why use a governance lifecycle for forecasts but not for classifier training?”

**7. RECOMMENDED ANSWER**  
“The artifacts have different operational contracts. Classifier training already writes and verifies deployed files, then archives the successful package. Forecasting creates an evidence-rich candidate whose approval and public serving are intentionally separate decisions.”

## 19. Prediction Intelligence

**1. WHAT PAGE TO OPEN**  
Open `/admin/prediction-intelligence`.

**2. WHAT TO CLICK**  
Choose one recorded prediction. Expand input reconstruction, output explanation, nearest prepared records, model/data/weather metadata, reliability, and limitations. Export only if acceptable.

**3. WHAT TO POINT AT**  
Point to the selected saved row identity, original inputs, predicted class/severity/confidence, model/version disclosure, weather provenance, nearest-record comparison, and OOD context.

**4. WHAT TO SAY**  
“Prediction Intelligence explains an already stored prediction. It does not rerun the classifier. That preserves the historical result even after models or datasets change. Nearest-record evidence is contextual similarity, not a new prediction and not proof of causality.”

**5. WHAT NOT TO CLAIM**  
Do not say the page recreates the result with the current active model. Do not present nearest records as field confirmation.

**6. POSSIBLE TEACHER QUESTION**  
“Why avoid rerunning the model on this page?”

**7. RECOMMENDED ANSWER**  
“A historical explanation should describe the saved operational event. Rerunning with a later deployment could produce a different result and would erase traceability.”

## 20. Research Validation

**1. WHAT PAGE TO OPEN**  
Open `/admin/research-validation`.

**2. WHAT TO CLICK**  
Expand the data, model, prediction, forecast, limitations, and conclusion/evidence sections. Use selectors if provided. Show the report export control without implying it creates new scientific evidence.

**3. WHAT TO POINT AT**  
Point to the evidence chain: managed-data provenance and quality, stored model metrics, saved-prediction explanations, forecast backtests, status badges, and declared limitations.

**4. WHAT TO SAY**  
“Research Validation aggregates existing evidence from the data, model, prediction, and forecast analysis services. It helps defend traceability and internal validation. Viewing the page does not train, predict, edit a dataset, or move any version pointer.”

**5. WHAT NOT TO CLAIM**  
Do not call this independent external field validation. Do not claim the exported report is a new experiment.

**6. POSSIBLE TEACHER QUESTION**  
“What type of validation does PestDSS currently provide?”

**7. RECOMMENDED ANSWER**  
“It provides reproducible system, data, model, and historical-backtest evidence inside the project. Independent prospective field validation remains outside the current prototype.”

## 21. System Excellence

**1. WHAT PAGE TO OPEN**  
Open `/admin/system-excellence`.

**2. WHAT TO CLICK**  
Click Refresh. Expand system health, security/configuration, data readiness, model/forecast readiness, database/files, documentation, testing, and limitations. Open only whitelisted documentation links.

**3. WHAT TO POINT AT**  
Point to live file/DB/config checks, version readiness, documentation availability, and transparent warnings. Show that the page reports evidence but does not execute a model.

**4. WHAT TO SAY**  
“System Excellence is a read-only operational diagnostic layer. It aggregates current files, database metadata, configuration, dataset/model/forecast readiness, and documentation. It makes incomplete or stale relationships visible rather than hiding them.”

**5. WHAT NOT TO CLAIM**  
Do not claim every green check proves agricultural accuracy. Do not say Refresh mutates data or repairs warnings automatically.

**6. POSSIBLE TEACHER QUESTION**  
“What is the value of this page if tests already pass?”

**7. RECOMMENDED ANSWER**  
“Tests verify expected behavior in controlled scenarios. System Excellence checks the current operational instance—its live files, registry pointers, datasets, and configuration.”

## 22. User Management

**1. WHAT PAGE TO OPEN**  
Open `/admin/users`.

**2. WHAT TO CLICK**  
Open Add User, Edit, Reset Password, Activate/Deactivate, and Delete confirmations one at a time, then cancel. Do not change the live two-user state during the defense.

**3. WHAT TO POINT AT**  
Point to role and status fields, active/inactive badges, password-reset form, CSRF-protected confirmations, and last-active-administrator safeguards.

**4. WHAT TO SAY**  
“User Management supports administrator and Agriculture Staff accounts. Passwords are hashed, state changes are CSRF protected and audited, and the application refuses to deactivate or delete the last active administrator. Account status is revalidated on every request.”

**5. WHAT NOT TO CLAIM**  
Do not reveal credentials. Do not say administrators can bypass lockout safeguards. Do not call a role label alone sufficient without the server-side guard.

**6. POSSIBLE TEACHER QUESTION**  
“What prevents an administrator from locking the whole system by deleting the final admin?”

**7. RECOMMENDED ANSWER**  
“The mutation route checks for another active administrator and refuses the operation when it would remove the final one.”

## 23. Backup & Restore

**1. WHAT PAGE TO OPEN**  
Open `/admin/backups`.

**2. WHAT TO CLICK**  
Point to Create Backup and existing Download actions. Select no live restore file. Open the Restore Database confirmation, show the required typed confirmation, then cancel.

**3. WHAT TO POINT AT**  
Point to backup timestamps/files, the `.db` upload restriction, confirmation phrase, validation/lockout messaging, and audit behavior.

**4. WHAT TO SAY**  
“Database Backup uses SQLite’s backup API for a consistent snapshot. Restore validates SQLite health and required schema, refuses a database with no active administrator, snapshots the current database, replaces safely, and rolls back on error. This is different from Classifier Restore Version: database restore replaces the operational SQLite store; classifier restore replaces one classifier track’s deployed artifacts and active pointer.”

**5. WHAT NOT TO CLAIM**  
Do not say a database backup contains the managed CSVs or classifier/forecast packages. Do not run database restore without a rehearsed recovery plan.

**6. POSSIBLE TEACHER QUESTION**  
“Why are database and model recovery separate?”

**7. RECOMMENDED ANSWER**  
“They protect different durable stores. SQLite holds users, predictions, audit, and version registries; model and dataset artifacts live on the filesystem with their own backup/version mechanisms.”

## 24. Audit Log

**1. WHAT PAGE TO OPEN**  
Open `/admin/audit`.

**2. WHAT TO CLICK**  
Filter by action, user, and status. Search for login, dataset, training, forecast, backup, export, or classifier restore actions. Clear the filters after showing one result set.

**3. WHAT TO POINT AT**  
Point to timestamp, username, action, target, Success/Failed status, and bounded details. Point to the exact Title Case action names on the real restore records, and to the Model Removed, Dataset Removed and Dataset Restore rows alongside them.

**4. WHAT TO SAY**  
“The audit log is the operational trail for authentication, managed-data mutation, training, classifier restore, forecast governance, users, backups, downloads, and report exports. The current database contains 472 audit rows. Audit is append-oriented evidence; viewing it is read-only.”

**5. WHAT NOT TO CLAIM**  
Do not say every GET request is audited. Do not expose secrets in details. Do not fabricate a successful restore event just for the defense.

**6. POSSIBLE TEACHER QUESTION**  
“What exactly is recorded for classifier restore?”

**7. RECOMMENDED ANSWER**  
“The workflow records Started, Succeeded, or Failed actions with actor, target/version context, status, and bounded details. Failure is recorded after cleanup/rollback handling.”

## 25. Testing / reliability

**1. WHAT PAGE TO OPEN**  
Use the presentation’s testing slide; optionally open System Excellence’s test/documentation section. Keep the verified pytest result available as a static terminal screenshot or report only if requested.

**2. WHAT TO CLICK**  
No operational mutation is needed. If using System Excellence, expand Testing. If showing files, open the `tests` directory and the nine module names without running a long suite mid-defense.

**3. WHAT TO POINT AT**  
Point to the collection breakdown: `test_analytics_scope.py` 39; `test_autonomy_phase1.py` 24; `test_autonomy_phase2.py` 40; `test_exploratory_horizon.py` 48; `test_forecast_engine.py` 28; `test_forecast_lifecycle.py` 17; `test_forecast_rbac.py` 93; `test_security_config.py` 15; `test_ui_dataset_cards.py` 7. Total 311; latest verified result 311 passed. Also point out 9 test modules plus `conftest.py`.

**4. WHAT TO SAY**  
“These tests measure system behavior and reliability: analytics scope, cache invalidation, safe dataset handling, restore rollback, forecast math/lifecycle, authorization, CSRF, and security configuration. The test environment redirects SQLite away from the live database. Passing tests do not establish agricultural field accuracy.”

**5. WHAT NOT TO CLAIM**  
Do not present the test total as an agricultural sample size or accuracy score. Do not say tests eliminate all deployment or field risks.

**6. POSSIBLE TEACHER QUESTION**  
“Which tests most directly support the autonomy claim?”

**7. RECOMMENDED ANSWER**  
“Phase 1 contributes 24 tests around cache, datasets, artifacts, and status; Phase 2 contributes 40 tests around restore success, preflight, rollback, legacy labels, RBAC, CSRF, and audit. The broader forecast/security suites cover related governance.”

## 26. Limitations

**1. WHAT PAGE TO OPEN**  
Use the presentation limitation slide, then optionally open limitations panels in Dataset Intelligence, Model Understanding, Forecast Management, Research Validation, or System Excellence.

**2. WHAT TO CLICK**  
Expand at least one limitations section so the panel sees that constraints are visible inside the system, not only in the oral defense.

**3. WHAT TO POINT AT**  
Point to four current operational gaps: historical-weather management is not yet fully autonomous; shared-crops classifier fingerprints are NULL/Unverified until future in-app retraining; Mango/Eggplant classifier training remains shared; archive-pruning UI is not implemented. Also point to sparse real anchors/generated observations and future multi-worker coordination needs.

**4. WHAT TO SAY**  
“PestDSS is a defense-ready localized prototype, not autonomous field surveillance. Generated observations support coverage but limit external validity: 2 of the 1,797 Rice rows are real field anchors. The remaining operational gaps are visible and do not include forecast staleness—all three crops currently serve an approved active package whose dataset badge reads Current.”

**5. WHAT NOT TO CLAIM**  
Do not hide the shared-crops lineage issue. Do not imply a missing archive-pruning UI prevents normal version restore. Do not claim the current single-process file locks are sufficient for every multi-worker deployment.

**6. POSSIBLE TEACHER QUESTION**  
“Which limitation should be addressed first after the defense?”

**7. RECOMMENDED ANSWER**  
“For evidence quality, expand and independently validate real field observations. For operations, perform a future in-app shared-crops retrain to record Mango/Eggplant fingerprints, then continue weather-management autonomy and independent crop tracks.”

## 27. Overall system workflow

**1. WHAT PAGE TO OPEN**  
Use the final workflow slide while keeping the application available for back-references.

**2. WHAT TO CLICK**  
Trace the workflow verbally from Login → Predict → Review → Result → Dashboard/History/Intelligence. Then trace the administrator loop: Dataset Management → immediate fingerprint/status → classifier training or forecast governance → version history/recovery → evidence pages → System Excellence/Audit.

**3. WHAT TO POINT AT**  
Point to the five boundaries: authorization, managed data, prediction, classifier lifecycle, and forecast lifecycle. Highlight that dataset changes clear caches without restart, classifier restore is rollback-safe, and forecast approval remains intentional.

**4. WHAT TO SAY**  
“Operationally, PestDSS connects the user interface to guarded Flask routes, lifecycle services, scientific engines, and durable SQLite/CSV/model-package state. The prediction path constructs ten features, runs the appropriate estimator, attaches explanation/reliability/provenance, and saves the result. Dataset changes immediately update fingerprints and lifecycle warnings. Verified classifier training auto-deploys; older classifiers can be safely restored. Forecast candidates require validation, backtest evidence, approval, and activation. Monitoring and audit close the loop.”

“No operational arrow passes through Git. No classifier restore action touches forecast tables. No forecast backtest replaces classifier artifacts.”

**5. WHAT NOT TO CLAIM**  
Do not collapse the classifier and forecast state machines. Do not say analysis pages mutate the evidence they display. Do not include developer source-control steps in the operational flow.

**6. POSSIBLE TEACHER QUESTION**  
“Where is the strongest evidence that the system is operational rather than a collection of notebooks?”

**7. RECOMMENDED ANSWER**  
“The guarded in-app lifecycles connect validated UI actions to atomic writes, version registries, verified artifacts, cache invalidation, rollback, and audit. The 311-test suite exercises those system behaviors independently of notebook execution.”

## 28. Closing / contribution

**1. WHAT PAGE TO OPEN**  
Return to the final presentation slide. Keep the Home page available behind it for questions.

**2. WHAT TO CLICK**  
No click is required. Pause on the final contribution statement, then invite questions. If asked for proof, navigate directly to the relevant page rather than repeating the whole demonstration.

**3. WHAT TO POINT AT**  
Point to the four-part contribution: localized decision support; transparent model/reliability evidence; governed data/classifier/forecast recovery; role-protected, audited in-app operations.

**4. WHAT TO SAY**  
“PestDSS contributes an integrated, localized decision-support workflow rather than a standalone prediction script. Agriculture Staff can make and review transparent predictions, monitor saved evidence, and inspect governed forecasts. Administrators can manage data, train and safely restore classifiers, govern forecasts, protect users and the database, and audit the system without developer terminal work. The system remains explicit about sparse field evidence, generated observations, unverified lineage, revalidation, and decision-support limits.”

**5. WHAT NOT TO CLAIM**  
Do not call the prototype finished scientific surveillance. Do not promise automatic correctness. Do not describe autonomy as removal of human governance.

**6. POSSIBLE TEACHER QUESTION**  
“What is the single most defensible contribution?”

**7. RECOMMENDED ANSWER**  
“The strongest contribution is the connection of transparent crop-risk inference to governed operational lifecycles—validated data change, verified deployment, safe classifier restore, approved forecast serving, RBAC, audit, and rollback—inside one localized system.”

## Rapid defense Q&A bank

1. **How many routes?** 76 total: 2 auth, 11 main, 62 admin, 1 static.
2. **How many tables?** Five application tables. `sqlite_sequence` is internal SQLite bookkeeping.
3. **Does the database use foreign keys?** No. Username and track/archive relationships are logical and application-managed so historical attribution survives user deletion.
4. **How is one active version enforced?** Forecasts use `ux_forecast_active`. Classifier restore uses `BEGIN IMMEDIATE` plus an exactly-one-active verification; `model_versions` has no partial unique index.
5. **Exact classifier inputs?** Month, mean/max/min temperature, humidity, rainfall, temperature range, humidity risk, season, and growth-stage encoding.
6. **Is barangay an input?** No; it is stored localization metadata.
7. **Does OOD change the class?** No; it annotates reliability.
8. **What is the fallback?** Rules are used only when Mango/Eggplant ML artifacts cannot load or inference fails.
9. **What does MASE below 1 mean?** Lower scaled historical-backtest error than the seasonal-naive baseline.
10. **Why can an active forecast need revalidation?** Approval/activation state can remain valid while the associated dataset fingerprint later changes.
11. **Why no classifier candidate approval?** Verified successful classifier training already deploys its outputs and archives/registers the package; governance differs from forecasting.
12. **What did Phase 1 deliver?** Immediate no-restart cache/status updates, pure Rice preparation, deterministic labels, safe failed-import distinction, lifecycle warnings, and in-app administrator guidance.
13. **What did Phase 2 deliver?** Safe administrator-controlled classifier version restore for Rice and shared crops with preflight, artifact verification, transactional pointer change, rollback, cache clear, and audit.
14. **What do the 311 tests prove?** Expected system behavior and reliability under controlled test cases—not agricultural field accuracy.

## Final pre-demo checklist

- Confirm both demo accounts are active and roles are correct.
- Confirm the live navigation and database/dashboard counts have not changed since the deck was generated; if they have, state the new live count instead of forcing the slide value.
- Preselect one safe prediction scenario and decide whether creating one new saved record is acceptable.
- Keep restore/training/forecast/user/database confirmation modals demonstrable but unsubmitted.
- Confirm the three forecast packages and their dataset badges remain as documented.
- Keep the final PPTX, this guide, and refreshed documentation open locally.
