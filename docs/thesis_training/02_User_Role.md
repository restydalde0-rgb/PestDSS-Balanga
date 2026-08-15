# Part 2 of 15 — Agriculture Staff Role

> **PestDSS Developer Training Guide — Part 2 of 15**
> Current-state refresh: 2026-08-15.

Agriculture Staff accounts use decision-support and monitoring features. They cannot open any `/admin/...` route; the blueprint guard returns 403 after confirming they are signed in.

## Sign in and session behavior

The login form posts to `/login` with CSRF protection. Passwords are checked against one-way Werkzeug hashes. On success, the old session is cleared before user identity is stored. Every later request reloads the user from SQLite; deactivation or deletion therefore clears access immediately, even if the browser still has an old cookie.

## Navigation

| Page | What staff do | State effect |
|---|---|---|
| Home | open primary DSS actions and system orientation | none |
| Predict | enter crop, barangay, month, weather, growth stage; review and submit | POST saves one prediction |
| Crop Intelligence | examine documented historical crop/pest/disease observations | none |
| Dashboard | view saved-prediction summaries, filters, risk and model evidence | none |
| Trends & Forecast | compare historical/exploratory analysis with active approved crop forecast | none |
| History | filter and inspect saved predictions | none |
| About | read research/system scope | none |
| Help | load contextual definitions | none |
| Logout | clear the session | audit row + session change |

## Predict correctly

1. Select Rice, Mango, or Eggplant.
2. Select a Balanga barangay. This locates the result but does not enter the classifier.
3. Select month and growth stage.
4. Enter or accept editable mean/max/min temperature, humidity, and rainfall.
5. Review the prediction-input modal, including training-range warnings.
6. Submit.

`POST /predict` validates humidity, temperature ordering, non-negative rainfall, supported crop, and known barangay. It builds the 10-feature vector, runs pest and severity models, returns class probabilities, explanation, advice, taxonomy, OOD/reliability, model/version metadata, then saves the prediction.

Weather modes only pre-fill the editable fields:

- Manual Input;
- Current online weather when configured;
- Historical monthly reference from the file-based dataset.

Source/mode/retrieval timestamps and rainfall-period details are stored as provenance after inference. They never become model features. The UI discloses that the available weather point is not exact barangay-level measurement.

## Interpret results safely

- The pest/disease class is the model output, not a confirmed field diagnosis.
- Confidence is a class probability, not field accuracy.
- Severity is a separate classifier output.
- OOD means one or more inputs fall outside recorded training ranges. It warns; it does not substitute another prediction.
- A Mango/Eggplant `rule_fallback` result means the ML artifacts failed and confidence is withheld.
- Advice is educational decision support; field inspection and qualified agricultural judgment remain necessary.

## Trends & Forecast

Approved crop-level packages and exploratory filtered analytics are separate:

- the approved card comes only from an active, approved `forecast_versions` row and verified package;
- exploratory crop/pest/month/year projections are computed on request by analytics code;
- one cannot silently substitute for the other;
- MASE is error relative to a seasonal-naive scaling baseline, not accuracy;
- the target is project observation frequency.

Current state: all three crops have an active approved package, while the Rice package is flagged for revalidation because its dataset fingerprint differs from the current Rice dataset.

## Access failures

- anonymous page request → login redirect;
- anonymous API request → JSON 401;
- Agriculture Staff request to `/admin/...` → 403;
- inactive/deleted account → session cleared and login required;
- expired/missing CSRF on POST → security error asking the user to reload.

*Part 2 of 15 — PestDSS Developer Training Guide*
