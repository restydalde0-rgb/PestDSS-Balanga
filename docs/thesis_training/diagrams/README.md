# Diagrams — PestDSS Bataan

Source files for the thesis diagrams in Parts 10–15.

## Which file is authoritative

| Format | Files | Role |
|---|---|---|
| **Mermaid `.mmd`** | `database_schema.mmd`, `database_schema_full.mmd`, `ml_integration_workflow.mmd` | **Source of truth.** Edit these first. |
| Graphviz `.dot` | `database_schema.dot`, `ml_integration_workflow.dot` | Rendering companions, kept in sync by hand. |
| `.png` / `.svg` | generated | Print-ready output for the thesis document. |

If you change a diagram, edit the `.mmd` first, then mirror the change into the matching
`.dot`, then re-render. The `.dot` files carry a header comment saying the same thing.

## Re-rendering the PNG and SVG

Graphviz is installed locally (`dot` is on `PATH`). From this folder:

```bash
dot -Tpng database_schema.dot          -o database_schema.png
dot -Tsvg database_schema.dot          -o database_schema.svg
dot -Tpng ml_integration_workflow.dot  -o ml_integration_workflow.png
dot -Tsvg ml_integration_workflow.dot  -o ml_integration_workflow.svg
```

Use the **SVG** when inserting into Word or LaTeX — it stays sharp at any print size.
Use the PNG only where SVG is not accepted.

Note for `ml_integration_workflow.dot`: it uses `splines=polyline`, not `splines=ortho`.
Graphviz silently discards edge labels under `ortho`, which removed the "on any inference
exception" and "needs retraining" labels. Do not change it back.

## Viewing the Mermaid files

The Mermaid CLI (`mmdc`) is **not** installed in this project, and no Node build step
exists. To view or export the `.mmd` files:

- paste the file contents into <https://mermaid.live>, or
- open the file in VS Code with a Mermaid preview extension, or
- view it on any Markdown host that renders Mermaid.

This is why the Graphviz companions exist: they give print-ready images without adding a
Node toolchain to the project.

## What each diagram shows

**`database_schema.mmd`** — main-chapter entity-relationship diagram. The four tables with
their most important fields. Used in Part 11.

**`database_schema_full.mmd`** — appendix version. Every column of every table, including
all 11 weather-provenance columns, plus a note block listing the stores that are *not*
tables. Used in the appendix data dictionary.

**`ml_integration_workflow.mmd`** — the end-to-end machine-learning workflow, from data
sources through training, evaluation, manual algorithm selection, versioning, inference and
storage, to the dashboards. Used in Part 15.

## Reading the relationship lines

Every relationship in both schema diagrams is drawn **dashed** and labelled
*"logical (no FK)"*. This is deliberate and accurate: the PestDSS database declares no
foreign-key constraints. `predictions.predicted_by`, `audit_log.username` and
`model_versions.trained_by` all reference `users.username` as plain text maintained by the
application, so that removing a user account can never orphan a prediction or truncate the
audit trail. Do not redraw these as solid lines.
