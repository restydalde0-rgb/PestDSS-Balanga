# PestDSS Diagram Sources

**Current-state refresh:** 2026-08-15.

Mermaid `.mmd` files are authoritative. Graphviz `.dot` companions are kept semantically in sync and generate the committed print-ready PNG/SVG files.

| Diagram | Current content |
|---|---|
| `database_schema.mmd` / `.dot` | all five application tables; logical no-FK relations; forecast partial unique index; explicit absence of a classifier partial unique index |
| `database_schema_full.mmd` | every current DB column, including 61 forecast columns and 11 weather-provenance fields |
| `ml_integration_workflow.mmd` / `.dot` | Phase-1 dataset/cache lifecycle, verified classifier auto-deploy, Phase-2 Restore Version and rollback, inference, and separate forecast approval/activation |

Render from this directory:

```powershell
dot -Tpng database_schema.dot -o database_schema.png
dot -Tsvg database_schema.dot -o database_schema.svg
dot -Tpng ml_integration_workflow.dot -o ml_integration_workflow.png
dot -Tsvg ml_integration_workflow.dot -o ml_integration_workflow.svg
```

Dashed database edges must remain logical: SQLite declares no foreign keys. Do not add a classifier unique-active index to the diagram; none exists. Do not draw classifier approval/activation after training; verified classifier success auto-deploys. Forecast approval/activation remains explicit.

SVG is preferred for thesis print; PNG is supplied for consumers that cannot use SVG.
