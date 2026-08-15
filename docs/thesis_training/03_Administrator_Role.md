# Part 3 of 15 — Administrator Role

> **PestDSS Developer Training Guide — Part 3 of 15**
> Current-state refresh: 2026-08-15.

Administrators have all Agriculture Staff capabilities plus operational, research, and governance tools. Every admin route is protected by `app/admin.py:_require_admin` and app-wide CSRF on state-changing methods.

## Recommended operating sequence

1. Check Dataset Management status.
2. Use Dataset Intelligence and Data Understanding before modifying data.
3. Import/add/edit/delete only through Dataset Management.
4. Confirm immediate classifier/forecast status changes.
5. Train the affected classifier in ML Management when justified.
6. Review Model Understanding and version history.
7. Restore an older classifier only when its archived evidence is preferable.
8. Validate/backtest/approve/activate forecasts separately.
9. Review Prediction Intelligence, Research Validation, System Excellence, and Audit.

## Administration modules

| Module | Main purpose | Mutates operational state? |
|---|---|---|
| Dataset Management | validated import, row CRUD, export, rejected reports, status | yes for import/CRUD |
| Dataset Intelligence | quality, completeness, duplicates, coverage, dictionary | no |
| Data Understanding (EDA) | dynamic statistics and research plots for four datasets | no |
| Data Preparation | explain cleaning, derivation, selection, leakage exclusions, readiness | no |
| ML Management | run verified training/evaluation, monitor logs/results, inspect versions, Restore Version | training/restore yes |
| Model Understanding | stored metrics, matrices, feature importance, history, limitations | no; export adds temp file/audit |
| Forecast Model Management | validate, backtest, approve/reject, activate/restore | lifecycle actions yes |
| Prediction Intelligence | explain stored predictions without rerunning models | no; export adds temp file/audit |
| Research Validation | aggregate current evidence and export reports | no; export adds temp file/audit |
| System Excellence | health/config/data/docs/readiness checks | no; export adds temp file/audit |
| User Management | add/edit/reset/status/delete accounts | yes |
| Backup & Restore | consistent SQLite snapshot and validated safe replacement | yes |
| Audit Log | filter action history | no |

## Dataset Management

The four managed keys are Rice, Mango, Eggplant, and Weather. The import pipeline is:

```text
parse → exact schema → type/category validation → canonicalization
→ rejected-row report → derived fields → backup → atomic write
→ post-write verification → alias-aware cache invalidation
→ fingerprint/status → audit/UI
```

Row add/edit/delete follows the same validation, backup, re-derivation, atomic-write, and invalidation rules. Rice preparation does not write deployed model artifacts; only training persists classifier labels/models. The UI distinguishes “Last import attempt failed” from an unusable active dataset.

## Classifier training

There are two training tracks:

- `rice` for the Rice pest/severity package;
- `crops` for Mango and Eggplant together.

A verified successful run writes the deployed artifacts, archives a version, registers the newest row active, keeps the prior archive, clears caches, and audits completion. This is automatic deployment after verification. Do not look for an Approve or Activate button; those controls belong to forecasting, not classifiers.

## Restore Version

Model Version History offers the action for non-active packages whose required artifacts pass preflight. Dataset badges mean:

- **Current Dataset** — stored fingerprints equal current managed files;
- **Dataset Changed — Retraining Recommended** — usable archive, different data;
- **Dataset Match Unverified** — legacy NULL, invalid metadata, or key mismatch.

On confirmation, `POST /admin/ml/version/<id>/restore` checks the version, track, job conflict, path containment, required files, non-empty content, JSON parseability, checksum deployment, and estimator loading. It snapshots deployed files first, then transactionally switches one active pointer. Failure restores files and DB state. Audit actions are `Classifier Restore Started`, `Classifier Restore Succeeded`, and `Classifier Restore Failed`.

Old Rice archives may omit `pest_label_map.pkl`. Absence alone is not rejection. The system reconstructs only from that archive’s restored sorted categories when exact; otherwise it discloses unverified metadata. It never reads the current dataset for that reconstruction and never rewrites the historical archive.

## Forecast governance

Forecasts are separate from classifiers:

1. Validate Dataset (read-only readiness).
2. Fit & Backtest candidates.
3. Review the recommended MASE champion and evidence package.
4. Approve or reject.
5. Activate an approved version.
6. Restore an older approved version through the same verified activation path.

The active row is protected by `ux_forecast_active`. Classifier `model_versions` has no equivalent partial unique index; classifier Restore verifies exactly one active row inside `BEGIN IMMEDIATE`.

## Users, backups, and audit

Never deactivate/delete the last active administrator; code blocks lockout operations. Password reset stores a new hash, never plaintext. Database restore validates SQLite health and required schema, refuses an upload that would remove all active administrators, snapshots the current DB, swaps safely, and rolls back on failure.

Audit Log is the authoritative operational trail for login, dataset actions, ML tasks, classifier restore, forecast lifecycle, users, backups, downloads, and report exports.

## Current cautions

- Shared crops classifier lineage is unverified until a future in-app retrain records Mango and Eggplant fingerprints.
- Rice forecast needs revalidation after the current Rice dataset change.
- Mango/Eggplant classifier training is not independently granular.
- There is no archive pruning UI.
- Operational historical-weather autonomy is not yet Phase-3 complete.

*Part 3 of 15 — PestDSS Developer Training Guide*
