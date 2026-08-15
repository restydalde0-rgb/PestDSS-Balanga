# Part 14 of 15 — Development Tools

> **PestDSS Developer Training Guide — Part 14 of 15**
> Current-state refresh: 2026-08-15.

| Tool/library | Actual PestDSS role |
|---|---|
| Python | server, data/ML/forecast engines, scripts, tests |
| Flask | application factory, blueprints, routing, sessions, templates, JSON/files |
| Flask-WTF | global CSRF protection |
| Werkzeug | password hashing/checking, safe filenames |
| SQLite (`sqlite3`) | users, predictions, audit, classifier and forecast registries |
| pandas | CSV preparation, analytics, feature frames, monthly series |
| NumPy | numerical analysis/metrics/statistics |
| scikit-learn | Decision Tree, Random Forest, calibration, splits/CV/metrics |
| joblib | serialized classifiers, feature orders, categories, forecast fitted object |
| statsmodels | SARIMA and statistical diagnostics |
| Bootstrap 5 | responsive components/layout/modals/navigation |
| Chart.js | browser charts for dashboards/admin analysis |
| GeoJSON/Leaflet-compatible data flow | Balanga/flood spatial layers used in analytics UI |
| Graphviz | print-ready PNG/SVG schema and ML workflow diagrams |
| pytest | sandboxed security, analytics, forecast, autonomy regression suite |
| Git/GitHub | developer source history and collaboration only |

## Runtime entry point

`wsgi.py` calls `app.create_app()` and starts the development server. Environment variables provide the secret key, first-admin password, optional weather API key, optional alternate DB path, and debug setting. `.env.example` is documentation only because `python-dotenv` is not installed/configured.

## Administrator subprocesses

`app.mlops` launches `scripts/run_admin_task.py` for training/pipeline tasks. `app.forecast_ops` launches `scripts/run_forecast_task.py` for forecast backtests/packages. Both maintain in-process one-job state and logs. These scripts are implementation workers behind buttons, not terminal instructions for administrators.

## Offline/developer scripts

`run_pipeline.py`, `run_rf_pipeline.py`, dataset builders, experiments, GIS preparation, demo generator, and static EDA tools may write artifacts. They are useful for development/research reproduction but bypass some operational UI context and should not be presented as normal administrator steps.

## Testing tools

`tests/conftest.py` redirects SQLite to a temporary file and prevents tests from resolving to live `predictions.db`. Current collection is 301 tests across eight modules. Phase 1 adds 24 autonomy tests; Phase 2 adds 40 restore tests.

## Diagram tools

Mermaid `.mmd` files are authoritative diagram sources. Graphviz `.dot` companions are kept in sync and generate PNG/SVG with `dot`. The database diagram distinguishes logical no-FK edges, the forecast partial unique index, and the absence of a classifier partial unique index.

## Deployment caveats

The built-in Flask server/debugger is for development. A persistent deployment should set a stable secret and disable debug. File mutation locks are process-local, so a future multi-worker deployment needs cross-process coordination. Git is not used by the running app.

*Part 14 of 15 — PestDSS Developer Training Guide*
