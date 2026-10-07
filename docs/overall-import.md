# Overall dataset import

Dataset Management now accepts one `.xlsx` workbook containing Rice, Mango and
Eggplant sheets. Download the blank template on that page. Enter base values and
provenance; engineered feature columns are filled by the server. An optional
Weather sheet can use the existing Weather CSV column contract and units.

Every sheet is checked before any active dataset is replaced. A missing crop,
invalid schema, unreadable workbook, or crop with no valid rows rejects the
package. Invalid rows in an otherwise usable sheet are excluded using the same
validator and downloadable rejection report as existing CSV imports.

After validation, each crop is processed sequentially under one pipeline lock:
snapshot previous dataset, clean and derive features, commit and verify data,
save EDA, train/evaluate/version/activate classifiers, and fit/backtest/version/
activate forecasts. Existing readiness gates and activation policy are retained.
Weather is analytics-only. Each stage's outcomes are shown in the run summary.

This is not an all-crops transaction. If a crop fails after processing begins,
completed crops remain committed and other crops continue. Valid imported data
is retained if training fails. Previous verified models and forecasts follow the
existing retention policy; a forecast blocked for insufficient history is not
presented as refreshed. No data is generated to bypass readiness gates.

Dataset snapshots remain in the existing per-crop Restore interface. Existing
model and forecast version history and removal/restore routes are unchanged.
Run state and EDA snapshots are saved under `backups/overall_imports/<run-id>`.
The redirected page URL retains the run ID so progress survives a page refresh.
Worker interruption is reported explicitly. Automatic resume or retry is not
implemented: review crop outcomes and existing snapshots before resubmitting.

The workbook is limited to 16 MiB, with a 64 MiB expanded ZIP-size check. All
routes require administrator access, and the POST uses existing CSRF protection.
Background execution uses the application's current threaded worker mechanism;
the host must permit background threads and remain running during processing.
