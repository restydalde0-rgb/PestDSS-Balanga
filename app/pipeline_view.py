"""What the automated pipeline is doing for each crop -- a display model.

READ-ONLY. This module decides nothing and changes nothing: it gathers facts
the pipeline has already recorded and turns them into what one Dataset
Management card should show. Every field it returns is derived from state some
other module owns and wrote.

WHY IT EXISTS
-------------
Phase 3 made a dataset import start its own training run, which then passes a
readiness gate, takes an EDA snapshot and stages a candidate for review. All of
that was visible on ML Management and nowhere else -- so an administrator who
had just imported on Dataset Management saw "Import Dataset" go grey and
nothing more. This is the view that tells them what is happening to the file
they just uploaded, on the page where they uploaded it.

ONE BUILDER, TWO RENDERERS
--------------------------
The page renders the first paint through Jinja; admin_datasets.js repaints it
from the pipeline-status endpoint while a run is in flight. Both read the
output of crop_view() and neither computes anything of its own, so the server's
first paint and the JavaScript's repaint cannot come to disagree about what a
state means.

EVERY SOURCE IS CROSS-PROCESS, DELIBERATELY
-------------------------------------------
  * running  -- the pipeline LOCK (a file), not mlops._job
  * blocked  -- the dataset state file (datasets.training_block_notice)
  * candidate -- the model_versions table (mlops.pending_candidates)

mlops._job is per worker process under uWSGI. The Import button was keyed off
the lock in Stage 4 for exactly that reason, and a status line fed by the job
slot would disagree with the button beside it whenever a run was on another
worker. Everything here agrees with that button by construction.
"""
from app import datasets as ds
from app import mlops, model_restore, pipeline_lock
from app import pipeline_runs as pr

# ── States, tones, icons ──────────────────────────────────────────────────────
#
# The tones and icons are the dataset stepper's OWN state map
# (templates/admin_datasets.html `stage_style`), so the status line introduces
# no second visual language onto the page: running is info + hourglass, a
# refusal is danger, a finished candidate is success.

LINE_RUNNING = 'running'
LINE_BLOCKED = 'blocked'
LINE_CANDIDATE = 'candidate'

_TONE = {LINE_RUNNING: 'info', LINE_BLOCKED: 'danger',
         LINE_CANDIDATE: 'success'}
_ICON = {LINE_RUNNING: 'bi-hourglass-split', LINE_BLOCKED: 'bi-x-circle-fill',
         LINE_CANDIDATE: 'bi-check-circle-fill'}

#: The prefix training_readiness.assess() puts on every refusal reason.
BLOCKED_PREFIX = 'Training was not started: '

#: The joiner assess() uses between failed checks. The gate's own messages are
#: kept free of it (training_readiness, the per-class message), so it separates
#: reasons unambiguously -- unless a pest class NAME itself contains it, which
#: is the one honest limitation of reading this back from a string.
REASON_JOINER = '; '

#: The reassurance that a refusal changed nothing. It used to live in a
#: separate yellow box on the card; that box duplicated the status line, so it
#: was removed and its one sentence of its own moved here.
BLOCKED_NOTE = ('The dataset itself was not changed and the deployed model is '
                'unaffected. Fix the data and start the training run again.')

#: Detail shown on both new stepper rows while a run is in flight. The lock is
#: the only cross-process signal and it says "training" without distinguishing
#: the gate (about a second) from the snapshot (seconds) from the fit (minutes),
#: so the two rows are shown as one honest span rather than a precise phase
#: this page cannot actually see.
IN_PROGRESS_DETAIL = 'part of the current training run'


# ── The outcome strip (Phase 4 Stage 4) ───────────────────────────────────────
#
# One row per system, stacked: what the CLASSIFIER did, and what the FORECAST
# did. Both read app/pipeline_runs.py, which Stage 2 made the durable record of
# every run -- so a forecast that produced nothing is visible here instead of
# only inside a run folder nothing points at.
#
# THREE TONES, AND WHY "NOT PRODUCED" IS NOT RED
# A forecast that could not be produced is a statement about the DATA, not a
# fault: Rice's current table triggers it on every upload. Red for both would
# teach people that red on this card means nothing. So: green for a package
# that is ready to review, amber for "no forecast was produced", red for a
# blocked or failed run.

OUTCOME_TONE = {
    pr.OUTCOME_SUCCEEDED:    'success',
    pr.OUTCOME_NOT_PRODUCED: 'warning',
    pr.OUTCOME_BLOCKED:      'danger',
    pr.OUTCOME_FAILED:       'danger',
}
OUTCOME_ICON = {
    pr.OUTCOME_SUCCEEDED:    'bi-check-circle-fill',
    pr.OUTCOME_NOT_PRODUCED: 'bi-exclamation-triangle-fill',
    pr.OUTCOME_BLOCKED:      'bi-x-circle-fill',
    pr.OUTCOME_FAILED:       'bi-x-circle-fill',
}

#: The stepper state each outcome maps to, for the two rows added below.
OUTCOME_STAGE_STATE = {
    pr.OUTCOME_SUCCEEDED:    'done',
    pr.OUTCOME_NOT_PRODUCED: 'notproduced',
    pr.OUTCOME_BLOCKED:      'failed',
    pr.OUTCOME_FAILED:       'failed',
}

SYSTEM_LABEL = {pr.SYSTEM_CLASSIFIER: 'Classifier', pr.SYSTEM_FORECAST: 'Forecast'}

#: Shown instead of a row's outcome while this crop's pipeline is running.
RUNNING_TEXT = {
    pr.SYSTEM_CLASSIFIER: ('Training now — the new model goes live '
                           'automatically when it finishes.'),
    pr.SYSTEM_FORECAST: 'Runs after the classifier, in the same pipeline run.',
}

#: No row at all yet. Not an error, and deliberately not "ready": nothing has
#: run, so there is nothing to report.
NEVER_RUN_TEXT = {
    pr.SYSTEM_CLASSIFIER: 'No training run recorded yet.',
    pr.SYSTEM_FORECAST: 'No forecast run recorded yet.',
}

#: The forecast track for a classifier track. Forecast rows are keyed by it.
FORECAST_TRACK = 'forecast_%s'


def forecast_track(track):
    return FORECAST_TRACK % track


def _latest_run(system, track):
    """The newest pipeline_runs row for one system, or None.

    Each system is read through the module that WRITES it, so a test that
    sandboxes one engine's database sees its own rows here too.
    """
    from app import forecast_ops as fops
    db = mlops.DB_PATH if system == pr.SYSTEM_CLASSIFIER else fops.DB_PATH
    try:
        return pr.latest(db, system, track)
    except Exception:                                           # noqa: BLE001
        return None


def _outcome_row(system, track, run, running):
    """One row of the outcome strip: {system, label, tone, icon, text, ...}."""
    row = {'system': system, 'label': SYSTEM_LABEL[system], 'track': track,
           'why': [], 'link': None, 'at': None, 'trigger': None}
    if running:
        row.update(state='running', tone='info', icon='bi-hourglass-split',
                   text=RUNNING_TEXT[system])
        return row
    if not run:
        row.update(state='none', tone='secondary', icon='bi-circle',
                   text=NEVER_RUN_TEXT[system])
        return row

    outcome = run.get('outcome')
    reason = (run.get('reason') or '').strip()
    details = run.get('details') or {}
    row.update(state=outcome,
               tone=OUTCOME_TONE.get(outcome, 'secondary'),
               icon=OUTCOME_ICON.get(outcome, 'bi-circle'),
               at=run.get('finished_at'),
               trigger=run.get('run_trigger'))

    if system == pr.SYSTEM_CLASSIFIER:
        if outcome == pr.OUTCOME_SUCCEEDED:
            # A successful run activates its own result (no approval step), so
            # say whether it IS live now -- read from the registry, not
            # assumed: a later rollback makes an older version live again.
            # Fail-safe: this strip must render even when the registry cannot
            # be read, and then it claims neither "live" nor "not live".
            ref = run.get('version_ref')
            try:
                live = (mlops.active_versions().get(track)
                        or {}).get('version_label')
                known = True
            except Exception:                                   # noqa: BLE001
                live, known = None, False
            if ref and known and live == ref:
                row['text'] = '%s trained and is now the live model.' % ref
            elif ref and known and live:
                row['text'] = ('%s trained; the live model is now %s.'
                               % (ref, live))
            elif ref and known:
                row['text'] = '%s trained but is not live.' % ref
            elif ref:
                row['text'] = '%s trained.' % ref
            else:
                row['text'] = 'A new model was trained.'
        elif outcome == pr.OUTCOME_BLOCKED:
            row['text'] = 'Training was blocked by the readiness gate.'
            # Every failed check, behind the row's own Why? toggle. The gate
            # records them individually, so they are listed rather than
            # re-split out of one sentence.
            row['why'] = [c.get('detail') or c.get('label')
                          for c in details.get('failed_checks') or []] or (
                              [reason] if reason else [])
        else:
            row['text'] = 'The training run failed.'
            row['why'] = [reason] if reason else []
    else:
        if outcome == pr.OUTCOME_SUCCEEDED:
            from app import forecast_ops as fops
            try:
                active = (fops.active_version(track)
                          if fops.valid_track(track) else None)
                known = True
            except Exception:                                   # noqa: BLE001
                active, known = None, False
            if not known:
                row['text'] = 'A new forecast was produced.'
            elif active and str(active.get('id')) == str(run.get('version_ref')):
                row['text'] = 'The new forecast is live.'
            else:
                row['text'] = 'A forecast was produced but is not live.'
                row['link'] = {'label': 'Details', 'href': '#forecasts'}
        elif outcome == pr.OUTCOME_NOT_PRODUCED:
            row['text'] = 'No forecast was produced from this data.'
        else:
            row['text'] = 'The forecast run failed.'
        if outcome != pr.OUTCOME_SUCCEEDED:
            # The reason, on the row's own Why? toggle, plus a link to the
            # Forecasts section of this same page (the Forecast Model
            # Management page it used to open was folded in here).
            row['why'] = [reason] if reason else []
            row['link'] = {'label': 'Forecasts', 'href': '#forecasts'}
    return row


def outcomes(track, running=False):
    """The outcome strip for one crop: the classifier row, then the forecast.

    Each row is the NEWEST run of that system, read independently. They are not
    forced to come from one upload: if the last forecast was started by hand
    from Forecast Model Management, saying otherwise would be a lie, so the row
    carries its own trigger and time and the template shows them.
    """
    ftrack = forecast_track(track)
    return [
        _outcome_row(pr.SYSTEM_CLASSIFIER, track,
                     _latest_run(pr.SYSTEM_CLASSIFIER, track), running),
        _outcome_row(pr.SYSTEM_FORECAST, ftrack,
                     _latest_run(pr.SYSTEM_FORECAST, ftrack), running),
    ]


def split_reason(reason):
    """A persisted refusal reason, back as its individual failed checks.

    `reason` is what training_readiness.assess() joined and the dataset state
    file stored. Returns a list, never empty for a non-empty reason.

    READABLE BUT IMPERFECT, by design and not by accident: a pest class whose
    NAME contains the joiner will be split inside that name. No text is lost --
    every fragment still appears, in order -- so the reader sees the whole
    message, just cut in one extra place. The alternative, persisting a
    structured list, would change what the pipeline writes, which this display
    layer does not do.
    """
    text = (reason or '').strip()
    if not text:
        return []
    if text.startswith(BLOCKED_PREFIX):
        text = text[len(BLOCKED_PREFIX):]
    parts = [p.strip() for p in text.split(REASON_JOINER)]
    return [p for p in parts if p] or [text]


def _is_running_for(holder, track):
    """Is the lock held by a run for THIS crop? (holder, not stale)."""
    return bool(holder) and holder.get('crop') == track


def _newest_candidate(track):
    """(row, readiness, has_eda, pending_count) for the newest candidate.

    A candidate now exists only when a run's automatic activation did not
    happen (or for a version older than that change)."""
    # A candidate known to come from a different dataset is not offered: it
    # would put a model live that does not match the data in use (it stays in
    # the version history). Nor is one for a crop with no data at all.
    if track in mlops.crops_without_data():
        return None, None, False, 0
    pending = [r for r in mlops.pending_candidates(track)
               if model_restore.version_dataset_state(r) != 'changed']
    if not pending:
        return None, None, False, 0
    row = pending[0]
    vdir = model_restore.version_dir(row)
    readiness = mlops.read_readiness(vdir) or None
    has_eda = bool(mlops.read_eda_snapshot(vdir))
    return row, readiness, has_eda, len(pending)


def _last_trained_version(track):
    """(row, readiness, has_eda) for the version the newest SUCCESSFUL
    classifier run produced, or (None, None, False).

    Since approval was removed, a good run's version is activated at once and
    is no longer a candidate -- so the stepper's Readiness/EDA rows read their
    facts from here, or they would fall back to "pending" after every
    successful run."""
    run = _latest_run(pr.SYSTEM_CLASSIFIER, track)
    if not run or run.get('outcome') != pr.OUTCOME_SUCCEEDED:
        return None, None, False
    ref = run.get('version_ref')
    try:
        row = next((v for v in mlops.list_versions()
                    if v.get('version_label') == ref), None) if ref else None
        if row is None:
            return None, None, False
        vdir = model_restore.version_dir(row)
        return (row, mlops.read_readiness(vdir) or None,
                bool(mlops.read_eda_snapshot(vdir)))
    except Exception:                                           # noqa: BLE001
        return None, None, False     # the card still renders without them


def _outcome_stages(rows):
    """Phase 4 Stage 4: one stepper row per system, after the Phase 3 rows.

    The same {key, label, state, detail} shape as every other row, and the
    same facts as the outcome strip above it -- both are built from the same
    pipeline_runs rows, so the strip and the stepper cannot disagree.
    """
    out = []
    for row in rows:
        if row['state'] == 'running':
            state, detail = 'running', IN_PROGRESS_DETAIL
        elif row['state'] == 'none':
            state, detail = 'pending', 'runs automatically after an import'
        else:
            state = OUTCOME_STAGE_STATE.get(row['state'], 'skipped')
            detail = row['text']
        out.append({'key': row['system'], 'label': row['label'],
                    'state': state, 'detail': detail})
    return out


def _stages(state, holder, notice_parts, readiness, has_eda, has_candidate):
    """The two stepper rows Phase 3 added: Readiness Check, EDA Snapshot.

    Same {key, label, state, detail} shape as datasets.pipeline_stages() rows,
    so the template renders them with the loop it already has.
    """
    importing = holder and holder.get('purpose') == 'import'

    if state == LINE_RUNNING and not importing:
        return [
            {'key': 'readiness', 'label': 'Readiness Check',
             'state': 'running', 'detail': IN_PROGRESS_DETAIL},
            {'key': 'eda', 'label': 'EDA Snapshot',
             'state': 'running', 'detail': IN_PROGRESS_DETAIL},
        ]
    if state == LINE_RUNNING:
        detail = 'runs as soon as the import finishes'
        return [
            {'key': 'readiness', 'label': 'Readiness Check',
             'state': 'pending', 'detail': detail},
            {'key': 'eda', 'label': 'EDA Snapshot',
             'state': 'pending', 'detail': detail},
        ]
    if state == LINE_BLOCKED:
        return [
            {'key': 'readiness', 'label': 'Readiness Check', 'state': 'failed',
             'detail': notice_parts[0] if notice_parts else 'did not pass'},
            {'key': 'eda', 'label': 'EDA Snapshot', 'state': 'skipped',
             'detail': 'not taken — training was not started'},
        ]
    if has_candidate:
        if readiness:
            passed = readiness.get('checks_passed')
            total = readiness.get('checks_total')
            rd = {'key': 'readiness', 'label': 'Readiness Check',
                  'state': 'done',
                  'detail': ('%s of %s checks passed' % (passed, total)
                             if passed is not None and total else 'passed')}
        else:
            # A candidate from before the gate existed. It was never checked,
            # so saying it passed would invent a result.
            rd = {'key': 'readiness', 'label': 'Readiness Check',
                  'state': 'skipped', 'detail': 'not recorded for this version'}
        eda = ({'key': 'eda', 'label': 'EDA Snapshot', 'state': 'done',
                'detail': 'stored with the version'} if has_eda else
               {'key': 'eda', 'label': 'EDA Snapshot', 'state': 'skipped',
                'detail': 'not available for this version'})
        return [rd, eda]
    return [
        {'key': 'readiness', 'label': 'Readiness Check', 'state': 'pending',
         'detail': 'runs automatically before training'},
        {'key': 'eda', 'label': 'EDA Snapshot', 'state': 'pending',
         'detail': 'taken automatically before training'},
    ]


def crop_view(key, holder=None):
    """Everything one dataset card shows about the pipeline, or None.

    None for a dataset that feeds no model (weather): it has no pipeline, so
    there is nothing to show -- not an empty state to render.

    `holder` is the current pipeline-lock record, passed in so a page rendering
    several cards reads the lock ONCE and every card agrees about it.
    """
    track = ds.TRACK_OF.get(key)
    if not track:
        return None

    notice = ds.training_block_notice(key)
    notice_parts = split_reason(notice['reason']) if notice else []
    cand, readiness, has_eda, pending_count = _newest_candidate(track)

    # ── Precedence ───────────────────────────────────────────────────────────
    # Running beats everything: a refusal or a candidate from an earlier run is
    # stale while a new one is in flight.
    #
    # Blocked beats candidate, and that ordering is GUARANTEED, not guessed: a
    # run that passes the gate clears any older block notice before it ever
    # registers a candidate (mlops._preflight). So a surviving notice is always
    # the NEWEST gate outcome, and a candidate beside it can only be older.
    if _is_running_for(holder, track):
        state = LINE_RUNNING
    elif notice:
        state = LINE_BLOCKED
    elif cand:
        state = LINE_CANDIDATE
    else:
        state = None

    line = None
    crop = track.title()
    if state == LINE_RUNNING:
        if holder.get('purpose') == 'import':
            text = 'Importing the %s dataset…' % crop
        else:
            text = ('Training %s — the new model goes live automatically when '
                    'it finishes.' % crop)
        line = {'text': text, 'more': []}
    elif state == LINE_BLOCKED:
        first = notice_parts[0] if notice_parts else notice['reason']
        line = {'text': '%s%s.' % (BLOCKED_PREFIX, first.rstrip('.')),
                'more': notice_parts[1:], 'at': notice.get('at'),
                # Carried over from the Stage 3 block box this line replaced.
                # A refusal reads as alarming; this is what makes it not so --
                # nothing was changed, so there is nothing to recover.
                'note': BLOCKED_NOTE}
    elif state == LINE_CANDIDATE:
        # Only when automatic activation did not happen (or for a version
        # from before it existed): the version history can put it live.
        text = ('%s was trained but is not live. Restore it from the model '
                'version history to put it live.' % cand['version_label'])
        if pending_count > 1:
            text = text + ' (+%d older.)' % (pending_count - 1)
        line = {'text': text, 'more': []}
        # A count of readiness notes -- and NO count at all when nothing was
        # recorded. A candidate from before Stage 3 has no readiness.json;
        # showing "0 notes" there would claim a clean bill of health nobody
        # ever issued.
        if readiness is not None:
            n = len(readiness.get('warnings') or [])
            line['notes'] = n
        else:
            line['notes'] = None

    if line is not None:
        line.update(kind=state, tone=_TONE[state], icon=_ICON[state])

    # ── Links: driven by what EXISTS, not by what the line says ──────────────
    # So a candidate still waiting from an earlier run keeps its Review link
    # even while a newer refusal owns the status line.
    # The console and version history are on this same page now (the former
    # ML Management page was folded into Dataset Management).
    links = []
    if state == LINE_RUNNING and holder.get('purpose') != 'import':
        links.append({'key': 'watch', 'label': 'Watch live progress',
                      'icon': 'bi-activity', 'href': '#runConsole'})
    facts_row, facts_eda = cand, has_eda
    if facts_row is None:
        facts_row, readiness, facts_eda = _last_trained_version(track)
        has_eda = facts_eda
    if facts_row is not None and facts_eda:
        links.append({'key': 'eda', 'label': 'View EDA snapshot',
                      'icon': 'bi-clipboard-data',
                      'href': '/admin/ml/version/%d/eda' % facts_row['id']})
    if cand:
        links.append({'key': 'review', 'label': 'Open version history',
                      'icon': 'bi-layers', 'href': '#versionsCard'})

    outcome_rows = outcomes(track, running=state == LINE_RUNNING)
    return {
        'key': key,
        'track': track,
        'running': state == LINE_RUNNING,
        'line': line,
        'outcomes': outcome_rows,
        'stages': (_stages(state, holder, notice_parts, readiness, has_eda,
                           facts_row is not None)
                   + _outcome_stages(outcome_rows)),
        'links': links,
    }


def all_views():
    """{dataset key: crop_view} for every dataset that feeds a model.

    Reads the lock ONCE, so every card on the page is judged against the same
    snapshot of it -- two cards cannot disagree about whether a run is in
    flight because the lock changed between reading them.
    """
    holder = pipeline_lock.status()
    out = {}
    for key in ds.DATASETS:
        view = crop_view(key, holder=holder)
        if view is not None:
            out[key] = view
    return {'running': bool(holder), 'crops': out}
