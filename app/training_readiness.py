"""Training Readiness gate — decide whether a crop may enter training at all.

WHY THIS EXISTS
---------------
Stage 2 made training stage a candidate for review instead of deploying. That
fixed the "an unreviewed model went live" problem, but not the one before it: a
training run still STARTED on any dataset at all, discovered the problem inside
scikit-learn, and surfaced it as a stack trace in the run console minutes later.

The failures are predictable from the table alone. ``train_test_split(...,
stratify=y)`` needs at least two rows of every class. ``CalibratedClassifierCV(
cv=5)`` needs five rows of every class on the 80% training side. A single-class
target cannot be classified at all. Each of those is arithmetic on a value_counts
-- so it is checked here, before the subprocess starts, and reported as a
sentence naming the class that is short.

MODELLED ON src.forecasting.assess_readiness
--------------------------------------------
Same shape deliberately: hard checks that decide whether the run may proceed,
soft warnings that qualify how much the result should be trusted, and the full
reasoning returned either way so a surface can always show WHY rather than just
a badge. The forecast subsystem proved that shape; this is the classifier side
of it.

BLOCKING VS WARNING, AND WHY THE LINE IS WHERE IT IS
----------------------------------------------------
A check BLOCKS only when training could not produce a usable model -- every
blocking rule here corresponds to an exception scikit-learn would raise, or to a
model that cannot make the prediction it is for (a single severity class means
the severity model has nothing to discriminate).

Everything else WARNS. A warning never stops a run: it is recorded on the
candidate so the person approving it sees what the training data looked like.
Blocking on "the dataset got 60% smaller" would substitute this module's
judgement for the administrator's, and the administrator is the one who knows
whether that was intentional.

WHAT A BLOCKED RUN DOES NOT DO
------------------------------
It does not touch the deployed model, create a candidate, or undo the dataset
import that triggered it. The import is a separate, already-committed action;
refusing to TRAIN on a table is not a reason to throw the table away.
"""
import math
import os

from src import paths as P

# ── States ────────────────────────────────────────────────────────────────────

READY = 'Ready to Train'
READY_WARN = 'Ready with Warnings'
BLOCKED = 'Blocked'

#: Rows of a class needed for a stratified 80/20 split to put at least one on
#: each side. scikit-learn raises outright below this.
MIN_PER_CLASS_SPLIT = 2

#: Rows of a class needed by the Mango/Eggplant production estimator, which is
#: a RandomForest wrapped in CalibratedClassifierCV(cv=5). The calibrator
#: re-splits the 80% training side five ways and needs one row of every class in
#: each fold, so it needs 5 on that side: ceil(5 / 0.8) = 7. Verified
#: empirically against scikit-learn 1.8.0 -- 6 can fail depending on how the
#: split allocates, 7 always clears.
MIN_PER_CLASS_CALIBRATED = 7

#: Absolute row floor per track, a plain backstop BELOW the derived per-class
#: floors above. It exists to catch a truncated or half-written file, which
#: shows up as "too few rows" long before it shows up as "too few of one class".
#:
#: The numbers are derived, not round guesses. Mango and Eggplant need 7 rows of
#: each of 5 pest classes = 35, and the same table must also satisfy 3 severity
#: classes; 60 leaves headroom for the 80/20 split without ever approaching what
#: the real tables hold (836 and 613). Rice needs only 2 per class across 6 pest
#: classes, but its table is the feature-engineering output of the whole
#: pipeline; 50 is comfortably below the 1797 it actually has and far above
#: anything that could be called a complete import.
MIN_ROWS = {'rice': 50, 'mango': 60, 'eggplant': 60}

#: Rice excludes these rows from PEST checks. They exist to teach the
#: weather->severity relationship over a wider environmental envelope, and
#: src/train_model.train_pest_model drops them for exactly that reason -- so the
#: gate must count what the trainer will actually see, not what is in the file.
COVERAGE_REASON = 'climate_coverage'

# ── Warning thresholds ────────────────────────────────────────────────────────

WARN_REJECT_PCT = 10.0        # rejected rows in the last import
WARN_SIZE_CHANGE_PCT = 50.0   # growth or shrink vs the active version
WARN_MIN_MONTHS = 12          # a full seasonal cycle
WARN_METRIC_DROP = 0.05       # 5 points, on the 0-1 metric scale


def _check(key, label, ok, detail, blocking=True):
    """One readiness check. Same record shape as forecasting._check."""
    return {'key': key, 'label': label, 'ok': bool(ok), 'detail': detail,
            'blocking': bool(blocking)}


def _counts(series):
    """{value: rows} for a target column, as plain ints."""
    return {k: int(v) for k, v in series.value_counts().items()}


def _target_checks(prefix, label, counts, n_rows, min_per_class):
    """The three arithmetic facts a classifier target must satisfy.

    `counts` is {class: rows} for the rows the trainer will actually see, which
    for Rice's pest target is NOT the whole file (see COVERAGE_REASON).
    """
    out = []
    k = len(counts)

    out.append(_check(
        f'{prefix}_classes', f'{label}: at least 2 classes', k >= 2,
        f'{k} class(es): {", ".join(str(c) for c in sorted(counts))}' if k
        else 'No usable target values'))

    if counts:
        worst, worst_n = min(counts.items(), key=lambda kv: kv[1])
        ok = worst_n >= min_per_class
        out.append(_check(
            f'{prefix}_per_class',
            f'{label}: at least {min_per_class} rows in every class', ok,
            # An em dash, NOT a semicolon. assess() joins every failed check's
            # detail with '; ' into the one reason string the dataset card
            # persists and later splits back apart, so a detail may not contain
            # that joiner itself. This message used to, which made the most
            # common crop block split into a stray "7 needed" fragment shown as
            # a reason of its own.
            f'Smallest class "{worst}" has {worst_n} row(s) — '
            f'{min_per_class} needed' if not ok
            else f'Smallest class "{worst}" has {worst_n} rows'))
    else:
        out.append(_check(
            f'{prefix}_per_class',
            f'{label}: at least {min_per_class} rows in every class', False,
            'No rows to count'))

    # The held-out side of a stratified 80/20 split must be able to hold one row
    # of every class, or train_test_split refuses.
    test_size = math.ceil(0.2 * n_rows)
    ok = bool(k) and test_size >= k
    out.append(_check(
        f'{prefix}_split', f'{label}: held-out split can cover every class', ok,
        f'20% of {n_rows} rows = {test_size} held out for {k} class(es)'
        + ('' if ok else ' — too few to represent each class once')))
    return out


def _coverage(df):
    """(distinct months, distinct years) present in the table."""
    months = years = 0
    if 'Month' in df.columns:
        months = int(df['Month'].dropna().nunique())
    if 'Year' in df.columns:
        years = int(df['Year'].dropna().nunique())
    return months, years


def assess(track, df, rejected_pct=None, active=None):
    """Decide whether `track` may train on `df`. Returns the full reasoning.

    `rejected_pct`  share of rows the last import rejected, or None if unknown.
    `active`        {'n_rows', 'n_years'} recorded for the deployed version, or
                    None. Missing values are SKIPPED rather than guessed: a
                    comparison against a number nobody recorded would be a
                    warning invented out of nothing.
    """
    checks, warnings_out = [], []

    def warn(key, text):
        warnings_out.append({'key': key, 'text': text})

    n_rows = int(len(df))
    floor = MIN_ROWS.get(track, 50)

    # ── Blocking: the file itself ────────────────────────────────────────────
    enough = n_rows >= floor
    checks.append(_check(
        'min_rows', f'At least {floor} rows in the training table', enough,
        f'{n_rows} rows' + ('' if enough else f' — fewer than the {floor} '
                            f'needed for {track.title()}')))

    # ── Blocking: the targets ────────────────────────────────────────────────
    # Rice's pest model trains on a SUBSET of the file; its severity model
    # trains on all of it. Counting both against the whole table would pass a
    # pest class that only exists in the excluded coverage rows.
    if track == 'rice':
        pest_df = df
        if 'synthetic_reason' in df.columns:
            pest_df = df[df['synthetic_reason'] != COVERAGE_REASON]
        per_class = MIN_PER_CLASS_SPLIT
    else:
        pest_df = df
        per_class = MIN_PER_CLASS_CALIBRATED

    if 'Pest' in df.columns:
        checks.extend(_target_checks(
            'pest', 'Pest target', _counts(pest_df['Pest']), len(pest_df),
            per_class))
    else:
        checks.append(_check('pest_classes', 'Pest target: at least 2 classes',
                             False, 'No Pest column in the training table'))

    if 'severity' in df.columns:
        checks.extend(_target_checks(
            'severity', 'Severity target', _counts(df['severity']), n_rows,
            per_class))
    else:
        checks.append(_check('severity_classes',
                             'Severity target: at least 2 classes', False,
                             'No severity column in the training table'))

    # ── Warnings ─────────────────────────────────────────────────────────────
    if rejected_pct is not None and rejected_pct > WARN_REJECT_PCT:
        warn('rejected_rows',
             f'{rejected_pct:.1f}% of the rows in the last import were rejected. '
             f'The model will be trained on what survived validation.')

    prev_rows = (active or {}).get('n_rows')
    if prev_rows:
        change = 100.0 * (n_rows - prev_rows) / prev_rows
        if abs(change) > WARN_SIZE_CHANGE_PCT:
            warn('size_change',
                 f'The training table is {abs(change):.0f}% '
                 f'{"larger" if change > 0 else "smaller"} than the one the '
                 f'deployed version was trained on ({n_rows} rows vs '
                 f'{prev_rows}).')

    # Real-row share is ALWAYS reported, warning or not: these models largely
    # distil validated expert rules over real weather, and how much
    # field-confirmed data sits underneath is the single most important caveat
    # at a thesis defence. Stating it only when it is bad would let a reader
    # assume the silence meant plenty.
    if 'is_real' in df.columns:
        n_real = int(df['is_real'].fillna(0).astype(bool).sum())
        pct = (100.0 * n_real / n_rows) if n_rows else 0.0
        checks.append(_check(
            'real_share', 'Field-confirmed records in the training table', True,
            f'{n_real} of {n_rows} rows ({pct:.1f}%) are real field-confirmed '
            f'records; the rest are generated observations.', blocking=False))
        if n_real == 0:
            warn('no_real',
                 'No field-confirmed records at all — every row is a generated '
                 'observation. Accuracy reflects fidelity to the documented '
                 'rules, not independent field validation.')

    months, years = _coverage(df)
    if months and months < WARN_MIN_MONTHS:
        warn('short_months',
             f'The table covers only {months} of 12 calendar months. Seasonal '
             f'behaviour the model never saw cannot be predicted.')
    prev_years = (active or {}).get('n_years')
    if prev_years and years and years < prev_years:
        warn('fewer_years',
             f'The table spans {years} year(s); the deployed version was '
             f'trained on {prev_years}. Some history has been dropped.')

    # ── Verdict ──────────────────────────────────────────────────────────────
    blocking = [c for c in checks if c['blocking']]
    failed = [c for c in blocking if not c['ok']]
    if failed:
        status = BLOCKED
        reason = ('Training was not started: '
                  + '; '.join(c['detail'] for c in failed))
    elif warnings_out:
        status = READY_WARN
        reason = (f'All {len(blocking)} blocking checks passed, with '
                  f'{len(warnings_out)} warning(s) recorded for the approver.')
    else:
        status = READY
        reason = f'All {len(blocking)} blocking checks passed with no warnings.'

    return {
        'track': track,
        'status': status,
        'reason': reason,
        'can_train': status != BLOCKED,
        'checks': checks,
        'checks_passed': sum(1 for c in blocking if c['ok']),
        'checks_total': len(blocking),
        'failed': [{'label': c['label'], 'detail': c['detail']} for c in failed],
        'warnings': warnings_out,
        # Recorded so the NEXT run can compare against it. The crop reports
        # carry n_rows but evaluation_results.json does not, so without this
        # the size and coverage warnings could never fire for Rice.
        'n_rows': n_rows,
        'n_months': months,
        'n_years': years,
    }


# ── Inputs gathered from the rest of the app ──────────────────────────────────

def rejected_pct(dataset_key):
    """Share of rows the last import of `dataset_key` rejected, or None.

    None means "no import has run through this page", which is the normal state
    for a table produced by the preparation scripts -- not a problem, and not
    something to warn about.
    """
    try:
        from app import datasets as ds_mod
        summary = (ds_mod.read_state(dataset_key) or {}).get('summary') or {}
    except Exception:                                           # noqa: BLE001
        return None
    uploaded = summary.get('uploaded_rows')
    rejected = summary.get('rows_rejected')
    if not uploaded or rejected is None:
        return None
    return 100.0 * float(rejected) / float(uploaded)


def active_training_facts(track):
    """{'n_rows', 'n_years'} for the deployed version of `track`, or None.

    Read from the readiness record this module stored with that version when it
    was trained. Versions predating Stage 3 have none, and the per-crop metrics
    report is used as a fallback for its row count -- it has carried n_rows
    since the crop tracks were split. Rice's report has never carried one, so a
    pre-Stage-3 Rice version simply yields nothing and the comparisons that
    depend on it are skipped rather than invented.
    """
    from app import mlops, model_restore
    row, _is_legacy = mlops.resolve_active(track)
    if not row:
        return None
    version = model_restore.get_version_by_label(row.get('version_label'))
    vdir = model_restore.version_dir(version) if version else None
    if vdir:
        stored = mlops.read_readiness(vdir)
        if stored and stored.get('n_rows'):
            return {'n_rows': stored.get('n_rows'),
                    'n_years': stored.get('n_years')}
        report = mlops._load_json_at(
            vdir, P.CROP_REPORT_FILE.get(track, '')) if track in \
            P.CROP_REPORT_FILE else {}
        n_rows = ((report.get(track) or {}).get('n_rows')
                  if isinstance(report, dict) else None)
        if n_rows:
            return {'n_rows': int(n_rows), 'n_years': None}
    return None


def metric_warnings(comparison):
    """Warnings for a candidate whose metrics fell against the deployed model.

    Post-training, so it is appended to the readiness record after the run
    rather than computed by assess(). A drop is a warning and never a block:
    the administrator decides whether a lower held-out score on a table that
    just changed is a regression or a more honest number.
    """
    out = []
    for r in (comparison or {}).get('rows', []):
        delta = r.get('delta')
        if delta is None or delta >= -WARN_METRIC_DROP:
            continue
        out.append({
            'key': 'metric_drop',
            'text': ('%s %s fell by %.1f points against the deployed version '
                     '(%.4f -> %.4f).'
                     % (r.get('name'), r.get('metric'), abs(delta) * 100,
                        r.get('baseline'), r.get('candidate'))),
        })
    return out
