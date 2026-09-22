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
    """(row, readiness, has_eda, pending_count) for the newest candidate."""
    pending = mlops.pending_candidates(track)
    if not pending:
        return None, None, False, 0
    row = pending[0]
    vdir = model_restore.version_dir(row)
    readiness = mlops.read_readiness(vdir) or None
    has_eda = bool(mlops.read_eda_snapshot(vdir))
    return row, readiness, has_eda, len(pending)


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
                  'state': 'skipped', 'detail': 'not recorded for this candidate'}
        eda = ({'key': 'eda', 'label': 'EDA Snapshot', 'state': 'done',
                'detail': 'stored with the candidate'} if has_eda else
               {'key': 'eda', 'label': 'EDA Snapshot', 'state': 'skipped',
                'detail': 'not available for this candidate'})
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
            text = ('Training %s — the result will be staged as a candidate '
                    'for your review.' % crop)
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
        text = 'Candidate %s is ready for review.' % cand['version_label']
        if pending_count > 1:
            text = text[:-1] + ' (+%d older).' % (pending_count - 1)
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
    links = []
    if state == LINE_RUNNING and holder.get('purpose') != 'import':
        links.append({'key': 'watch', 'label': 'Watch live progress',
                      'icon': 'bi-activity',
                      'href': '/admin/ml#runConsole'})
    if cand:
        if has_eda:
            links.append({'key': 'eda', 'label': 'View EDA snapshot',
                          'icon': 'bi-clipboard-data',
                          'href': '/admin/ml/version/%d/eda' % cand['id']})
        links.append({'key': 'review', 'label': 'Review candidate',
                      'icon': 'bi-check2-square',
                      'href': '/admin/ml#pendingCard'})

    return {
        'key': key,
        'track': track,
        'running': state == LINE_RUNNING,
        'line': line,
        'stages': _stages(state, holder, notice_parts, readiness, has_eda,
                          bool(cand)),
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
