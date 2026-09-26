// ML Management page — live execution console, step timeline, timers, and
// real results rendering.
//
// Nothing here is simulated: steps advance only when the real subprocess log
// (streamed via /admin/ml/status) contains each script's own marker lines,
// timestamps are the actual arrival time of each log line, and every value in
// the results panel comes from /admin/ml/results/<task>, which reads the
// artifacts the pipeline scripts themselves wrote (PNGs, CSVs, metrics JSON).

// How many consecutive polls may report "not running" without a result for
// this run before the page stops waiting and says it cannot tell.
const ML_UNKNOWN_POLL_LIMIT = 5;

/**
 * What one /admin/ml/status poll means for the run this page is watching.
 *
 * Pure, and outside the DOMContentLoaded listener on purpose: it holds the
 * rule this page got wrong, so it is tested directly under node
 * (tests/test_ml_job_status_cross_process.py) instead of through a browser.
 *
 * THE RULE: "not running" is NOT the same as "finished". The page used to end
 * the run the moment a poll said not running, with whatever result it found --
 * and an empty one fell through to "Operation failed". Under several uWSGI
 * workers a poll could reach one that was not running the job and knew
 * nothing about it, so a run that was training correctly was announced as
 * failed. A run is finished only when a result FOR THIS RUN (same run_id) is
 * in hand; anything else is "wait", and after ML_UNKNOWN_POLL_LIMIT polls,
 * "unknown" -- said as such, never guessed as success or failure.
 *
 * @param {{running: boolean, runId: ?string, unknownPolls: number}} watch
 * @param {object} data  the status payload
 * @returns {{action: string, result?: object}}
 *   'running' | 'idle' (not watching anything) | 'finish' | 'wait' | 'unknown'
 */
function mlPollDecision(watch, data) {
  if (data && data.running) return { action: 'running' };
  if (!watch.running) return { action: 'idle' };
  const lr = data ? data.last_result : null;
  // A result with no id for this run is only trusted when the page has no id
  // to compare (it reattached from a server render without one).
  if (lr && lr.status && (!watch.runId || lr.run_id === watch.runId)) {
    return { action: 'finish', result: lr };
  }
  return {
    action: (watch.unknownPolls + 1 >= ML_UNKNOWN_POLL_LIMIT) ? 'unknown' : 'wait',
  };
}

document.addEventListener('DOMContentLoaded', () => {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const consoleCard = $('runConsole');
  if (!consoleCard) return;

  // ---------------------------------------------------------------- helpers

  function h(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = text;
    return node;
  }

  function pct(v, digits = 1) {
    return (v === null || v === undefined) ? '—' : (v * 100).toFixed(digits) + '%';
  }

  function fmtClock(totalSeconds) {
    const s = Math.max(0, Math.floor(totalSeconds));
    const mm = String(Math.floor(s / 60)).padStart(2, '0');
    const ss = String(s % 60).padStart(2, '0');
    return `${mm}:${ss}`;
  }

  function nowStamp() {
    return new Date().toLocaleTimeString('en-GB', { hour12: false });
  }

  function prettifyPng(name) {
    // "01_yearly_trend.png" -> "Yearly Trend"
    return name.replace(/\.png$/i, '').replace(/^\d+_/, '').replace(/_/g, ' ')
      .replace(/\b\w/g, (c) => c.toUpperCase());
  }

  // -------------------------------------------------- live algorithm names
  // Written by the server from model_metadata.track_algorithms() — the one
  // resolver for algorithm labels. Read here so the JS-rendered badges and
  // result headings match the server-rendered ones instead of hardcoding a
  // second copy that drifts (the version badge used to say "Rice (DT)" in JS
  // and "Rice (DT + RF)" in the template for the very same row).
  let ALGOS = {};
  try {
    const el = $('ml-algo-data');
    if (el) ALGOS = JSON.parse(el.textContent) || {};
  } catch (e) { ALGOS = {}; }

  // Badge styling for the dataset-fingerprint states model_restore reports.
  // Must match _DS_BADGE in app/admin.py — the server renders the first paint,
  // this renders every repaint after a training run.
  const DS_BADGE = {
    current: 'bg-success-subtle text-success border border-success',
    changed: 'bg-warning-subtle text-warning border border-warning',
    unverified: 'bg-secondary-subtle text-secondary border border-secondary',
  };

  // Badge styling for the review states. Must match _STATUS_BADGE in
  // app/admin.py, same reason as DS_BADGE above. The 'null' key is the
  // pre-review rows, whose status really is NULL -- not a missing value.
  const STATUS_BADGE = {
    candidate: 'bg-info-subtle text-info border border-info',
    approved: 'bg-success-subtle text-success border border-success',
    rejected: 'bg-danger-subtle text-danger border border-danger',
    null: 'bg-secondary-subtle text-secondary border border-secondary',
  };

  function algo(track, kind, fallback) {
    const a = ALGOS[track];
    return (a && a[kind]) || fallback;
  }

  // DISPLAY titles for the run console. The backend labels in mlops.TASKS are
  // deliberately NOT renamed — Model Understanding and the audit log match on
  // those exact strings — so the friendly wording lives here, next to the UI
  // that shows it. Unmapped tasks fall through to the backend label.
  const DISPLAY_TITLES = {
    train_rice:     'Training Rice Prediction Models',
    train_mango:    'Training Mango Prediction Models',
    train_eggplant: 'Training Eggplant Prediction Models',
  };

  function displayTitle(task, label) {
    return DISPLAY_TITLES[task] || label || task;
  }

  // -------------------------------------------------- step definitions
  // Each regex is a marker the corresponding script REALLY prints (verified
  // against logs/ml/*.log). A step is marked done the moment its marker
  // appears in the streamed log — never on a timer.

  const FINISH_RE = /\[AdminTask\] Task ".*" completed successfully/;

  // Tasks that stage a candidate instead of deploying. Mirrors
  // mlops.STAGED_TASKS; kept as a literal because this file has no other
  // server-state dependency and one poll payload is not worth adding one.
  const STAGED_TASKS = new Set(['train_rice', 'train_mango', 'train_eggplant']);

  // Keyed on the exact lines app/mlops.py's _preflight writes. Matching the
  // OUTCOME line rather than the announcement ("Readiness:" not "Readiness
  // check:") so a step only ticks over once it actually finished.
  const GATE_STEPS = [
    { label: 'Readiness check', re: /\[Pipeline\] Readiness: / },
    { label: 'EDA snapshot', re: /\[Pipeline\] EDA snapshot (stored|skipped)/ },
  ];

  const TASK_STEPS = {
    eda: {
      pre: [
        { label: 'Loading dataset', re: /^\s*LOAD\s*$/ },
        { label: 'Computing statistics', re: /^\s*AGGREGATE\s*$/ },
        { label: 'Generating charts', re: /^\s*PLOTS\s*$/ },
      ],
      dynamic: {
        re: /\[plot\]\s+(\S+\.png)/,
        label: (m) => `Generated ${prettifyPng(m[1])}`,
      },
      post: [
        { label: 'Generating Markdown report', re: /\[report\] wrote/ },
        { label: 'Script finished', re: FINISH_RE },
      ],
    },
    train_rice: {
      pre: [
        { label: 'Loading Rice dataset', re: /\[Train\] Dataset:/ },
        { label: 'Training pest Decision Tree', re: /\[Train\] pest_model saved/ },
        { label: 'Training severity Random Forest', re: /\[Train\] severity_model saved/ },
        { label: 'Evaluating pest model', re: /Pest Prediction Model/ },
        { label: 'Evaluating severity model', re: /Severity Prediction Model/ },
        { label: 'Running 5-fold cross-validation', re: /\[CV\] Pest model/ },
        { label: 'Saving evaluation results', re: /\[Evaluate\] Results saved/ },
      ],
      post: [{ label: 'Script finished', re: FINISH_RE }],
    },
    // One crop per run. The markers are the exact strings src/train_crop_rf.py
    // prints (pinned by tests/test_per_crop_tracks.py).
    train_mango: {
      pre: [
        { label: 'Training Mango Random Forests', re: /\[Mango\] training/ },
        { label: 'Saving model & metrics report', re: /\[CropRF\] Saved models/ },
      ],
      post: [{ label: 'Script finished', re: FINISH_RE }],
    },
    train_eggplant: {
      pre: [
        { label: 'Training Eggplant Random Forests', re: /\[Eggplant\]/ },
        { label: 'Saving model & metrics report', re: /\[CropRF\] Saved models/ },
      ],
      post: [{ label: 'Script finished', re: FINISH_RE }],
    },
    evaluate: {
      pre: [
        { label: 'Loading trained models', re: /\[AdminTask\] Starting task: evaluate/ },
        { label: 'Evaluating pest model', re: /Pest Prediction Model/ },
        { label: 'Evaluating severity model', re: /Severity Prediction Model/ },
        { label: 'Running 5-fold cross-validation', re: /\[CV\]/ },
        { label: 'Saving evaluation_results.json', re: /\[Evaluate\] Results saved/ },
      ],
      post: [{ label: 'Script finished', re: FINISH_RE }],
    },
  };

  const TRAIN_TASKS = { train_rice: 'rice', train_mango: 'mango', train_eggplant: 'eggplant' };

  // ---------------------------------------------------------------- state

  const state = {
    task: null,
    label: null,
    running: false,
    steps: [],          // {label, re?, status: 'pending'|'active'|'done'|'failed', server?}
    dynamicAt: 0,       // insertion index for dynamic steps
    dynamicSeen: 0,
    renderedLines: 0,
    startedTs: null,
    clientStart: null,
    timerId: null,
    pollId: null,
    runId: null,        // the run this page started or reattached to
    unknownPolls: 0,    // consecutive "not running, no result for this run"
  };

  // ------------------------------------------------------------ console UI

  function setBadge(text, cls) {
    const badge = $('rcStatus');
    badge.className = 'badge ' + cls;
    badge.textContent = text;
  }

  function buildSteps(task) {
    const def = TASK_STEPS[task] || { pre: [], post: [] };
    // The readiness gate and the EDA snapshot run in the Python worker BEFORE
    // the subprocess starts, and write their own [Pipeline] lines into the same
    // log the subprocess then appends to. They lead the timeline because that
    // is the order they happen in -- and because a blocked run stops here, so
    // the step that failed is the first one on screen.
    state.steps = (STAGED_TASKS.has(task) ? GATE_STEPS : [])
      .concat(def.pre)
      .map((s) => ({ ...s, status: 'pending' }));
    state.dynamicAt = state.steps.length;
    state.dynamicSeen = 0;
    def.post.forEach((s) => state.steps.push({ ...s, status: 'pending' }));
    state.steps.push({ label: 'Verifying generated outputs', status: 'pending', server: 'verify' });
    // A training run ends in a candidate, not a deployment. The last step says
    // so, because the console is the last thing an administrator watches and
    // "Finished successfully" alone reads as "the new model is live".
    if (STAGED_TASKS.has(task)) {
      state.steps.push({ label: 'Candidate ready for review', status: 'pending',
        server: 'candidate' });
    }
    renderSteps();
  }

  function renderSteps() {
    const ul = $('rcSteps');
    ul.replaceChildren();
    let firstPending = true;
    state.steps.forEach((step) => {
      const li = h('li', 'ml-step d-flex align-items-start gap-2 ' + step.status);
      let icon;
      if (step.status === 'done') {
        icon = h('i', 'bi bi-check-circle-fill text-success');
      } else if (step.status === 'failed') {
        icon = h('i', 'bi bi-x-circle-fill text-danger');
      } else if (state.running && firstPending && step.status !== 'done') {
        icon = h('span', 'spinner-border spinner-border-sm text-success');
        step.status = 'active';
        firstPending = false;
      } else {
        icon = h('i', 'bi bi-circle text-secondary opacity-50');
      }
      if (step.status === 'active') firstPending = false;
      li.append(icon, h('span', 'small', step.label));
      ul.appendChild(li);
    });
    updateProgress();
  }

  function updateProgress() {
    const total = state.steps.length;
    const done = state.steps.filter((s) => s.status === 'done').length;
    const bar = $('rcProgressBar');
    let percent = total ? Math.round((done / total) * 100) : 0;
    if (state.running) percent = Math.max(4, Math.min(percent, 96));
    bar.style.width = percent + '%';
    bar.setAttribute('aria-valuenow', String(percent));
    $('rcStepCount').textContent = `${done}/${total} steps`;
    const active = state.steps.find((s) => s.status === 'active');
    if (active) $('rcStepLabel').textContent = active.label + '…';
  }

  function appendLogLine(text) {
    const log = $('rcLog');
    const line = h('div', 'ml-console-line');
    line.append(h('span', 'ml-console-ts', `[${nowStamp()}] `), h('span', null, text));
    log.appendChild(line);
    if ($('rcAutoscroll').getAttribute('aria-pressed') === 'true') {
      log.scrollTop = log.scrollHeight;
    }
  }

  function feedLog(tail) {
    if (!tail) return;
    const lines = tail.replace(/\r\n/g, '\n').split('\n');
    if (lines.length && lines[lines.length - 1] === '') lines.pop();
    if (lines.length < state.renderedLines) {
      // A different (new) log file — reset the console.
      $('rcLog').replaceChildren();
      state.renderedLines = 0;
    }
    const fresh = lines.slice(state.renderedLines);
    state.renderedLines = lines.length;
    if (!fresh.length) return;

    const def = TASK_STEPS[state.task] || {};
    fresh.forEach((line) => {
      appendLogLine(line);
      // dynamic per-chart steps (EDA)
      if (def.dynamic) {
        const m = line.match(def.dynamic.re);
        if (m) {
          state.steps.splice(state.dynamicAt + state.dynamicSeen, 0,
            { label: def.dynamic.label(m), status: 'done', dynamic: true });
          state.dynamicSeen += 1;
        }
      }
      // static marker steps — a matched marker also completes everything
      // above it (the log is strictly sequential).
      state.steps.forEach((step, idx) => {
        if (step.re && step.status !== 'done' && step.re.test(line)) {
          for (let i = 0; i <= idx; i += 1) {
            if (!state.steps[i].server && state.steps[i].status !== 'done') {
              state.steps[i].status = 'done';
            }
          }
        }
      });
    });
    renderSteps();
  }

  function startTimer() {
    stopTimer();
    state.timerId = setInterval(() => {
      let elapsed;
      if (state.startedTs) elapsed = Date.now() / 1000 - state.startedTs;
      if (elapsed === undefined || elapsed < 0 || Number.isNaN(elapsed)) {
        elapsed = state.clientStart ? (Date.now() - state.clientStart) / 1000 : 0;
      }
      $('rcTimer').replaceChildren(
        h('i', 'bi bi-stopwatch me-1'), document.createTextNode(fmtClock(elapsed)));
    }, 500);
  }

  function stopTimer() {
    if (state.timerId) { clearInterval(state.timerId); state.timerId = null; }
  }

  function showConsole(task, label) {
    state.task = task;
    state.label = label;
    state.running = true;
    state.unknownPolls = 0;
    state.renderedLines = 0;
    state.clientStart = Date.now();
    consoleCard.classList.remove('d-none');
    $('resultsPanel').classList.add('d-none');
    $('rcError').classList.add('d-none');
    $('rcLog').replaceChildren();
    $('rcTitle').textContent = displayTitle(task, label);
    $('rcMeta').textContent = '';
    const bar = $('rcProgressBar');
    bar.classList.add('progress-bar-animated', 'progress-bar-striped', 'bg-success');
    bar.classList.remove('bg-danger');
    bar.style.width = '0%';
    setBadge('Running…', 'bg-warning text-dark ml-badge-pulse');
    const slot = $('lastResultSlot');
    if (slot) slot.replaceChildren();
    buildSteps(task);
    startTimer();
    consoleCard.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  function setButtonsDisabled(disabled) {
    // A restore rewrites models/ in place, exactly as the training scripts do —
    // it must not be offered while a run is in flight (the engine refuses it
    // anyway; this stops the administrator reaching a guaranteed refusal).
    document.querySelectorAll(
      '.ml-restore-btn, .ml-approve-btn, .ml-reject-btn, .ml-delete-btn'
    ).forEach((b) => {
      b.disabled = disabled;
    });
    document.querySelectorAll('.ml-run-btn').forEach((b) => {
      b.disabled = disabled;
      // Model-Training buttons carry their own contextual label (managed by
      // renderReadiness); only relabel the generic Advanced-tools buttons, and
      // restore the label the TEMPLATE gave them rather than assuming 'Run'.
      if (!disabled && !b.closest('[data-readiness-track]')) {
        const span = h('span', null, b.dataset.restLabel || 'Run');
        span.setAttribute('data-i18n', 'ml-run-btn');
        b.replaceChildren(h('i', 'bi bi-play-fill me-1'), span);
      }
    });
  }

  // ---- Training-readiness card (dataset ↔ model status, live) ----

  // Kept in step with the ds_style / model_style maps in admin_ml.html: this is
  // the same badge, repainted by the poll, so a status styled in one and not the
  // other would change colour on its own a second after the page loads.
  const MODEL_STYLE = {
    Active:             ['success', 'bi-check-circle-fill'],
    'Needs Retraining': ['warning', 'bi-arrow-repeat'],
    'Dataset Removed':  ['danger',  'bi-trash3'],
    Training:           ['info',    'bi-hourglass-split'],
    'Training Failed':  ['danger',  'bi-x-circle-fill'],
  };
  const DS_STYLE = {
    Current:               ['secondary', 'bi-check2-circle'],
    'Ready to Retrain':    ['warning',   'bi-arrow-repeat'],
    'Validation Failed':   ['danger',    'bi-x-octagon'],
    Removed:               ['danger',    'bi-trash3'],
    'Ready for Analytics': ['primary',   'bi-graph-up'],
    Modified:              ['info',      'bi-pencil-square'],
  };

  function renderReadiness(readiness) {
    if (!readiness) return;
    Object.entries(readiness).forEach(([track, rd]) => {
      const el = document.querySelector(`[data-readiness-track="${track}"]`);
      if (!el) return;
      const mEl = el.querySelector('[data-readiness-model]');
      if (mEl) {
        const [c, ic] = MODEL_STYLE[rd.model_status] || ['secondary', 'bi-question-circle'];
        mEl.className = `badge bg-${c}-subtle text-${c} border border-${c} ms-auto`;
        mEl.replaceChildren(h('i', `bi ${ic} me-1`), document.createTextNode(rd.model_status));
      }
      const dw = el.querySelector('[data-readiness-datasets]');
      if (dw) {
        dw.replaceChildren();
        (rd.datasets || []).forEach((d) => {
          const [c, ic] = DS_STYLE[d.status] || ['secondary', 'bi-check2-circle'];
          const s = h('span', `badge bg-${c}-subtle text-${c} border border-${c}`);
          s.append(document.createTextNode(d.label.split(' ')[0] + ': '),
            h('i', `bi ${ic} mx-1`), document.createTextNode(d.status));
          dw.appendChild(s);
        });
      }
      const btn = el.querySelector('.ml-run-btn');
      if (btn) {
        btn.disabled = state.running;
        if (!state.running) {
          btn.className = 'btn btn-sm w-100 fw-semibold ml-run-btn '
            + (rd.needs_retrain ? 'btn-warning' : 'btn-outline-success');
          // Labels come from the template (data-train-label / data-retrain-label)
          // so the server's first paint and this repaint can never disagree.
          const label = rd.needs_retrain
            ? (btn.dataset.retrainLabel || 'Retrain now')
            : (btn.dataset.trainLabel   || 'Train / Re-run');
          btn.replaceChildren(h('i', 'bi bi-cpu me-1'),
            document.createTextNode(label));
        }
      }
      renderPendingNote(el, rd.pending_candidate);
    });
  }

  // The tile's "Candidate awaiting approval" note, kept in step with the
  // readiness payload. Server-rendered only, it appeared after a reload and
  // not when the run that created the candidate finished. Same markup as the
  // template (admin_ml.html, data-pending-candidate).
  function renderPendingNote(tile, label) {
    let note = tile.querySelector('[data-pending-candidate]');
    if (!label) {
      if (note) note.remove();
      return;
    }
    if (!note) {
      note = h('div', 'alert alert-info py-2 px-3 small mb-0 mt-2');
      note.setAttribute('data-pending-candidate', '');
      const anchor = tile.querySelector('[data-legacy-version]')
        || tile.querySelector(':scope > p.text-muted.small:last-child')
        || null;
      const parent = anchor ? anchor.parentNode : tile;
      parent.insertBefore(note, anchor);
    }
    const link = h('a', 'd-block mt-1 fw-semibold', 'Review it →');
    link.href = '#pendingCard';
    note.replaceChildren(
      h('i', 'bi bi-hourglass-split me-1'),
      document.createTextNode('Candidate awaiting approval: '),
      h('code', null, label),
      document.createTextNode('. The deployed model is unchanged until it is approved.'),
      link);
  }

  // Repaint the Awaiting Approval panel from the server's own template
  // (GET /admin/ml/pending renders _ml_pending.html, the file the page
  // includes). Called when a run ends, so a new candidate -- and its Approve
  // button -- appears without a reload.
  async function refreshPending() {
    const slot = $('pendingSlot');
    if (!slot) return;
    try {
      const res = await fetch('/admin/ml/pending', { credentials: 'same-origin' });
      // A redirect means the session ended (the login page): never paste
      // that into the panel.
      if (!res.ok || res.redirected) return;
      slot.innerHTML = await res.text();
    } catch (e) {
      return;   // the next page load draws it
    }
    bindReviewButtons();
    // The swapped-in panel arrives in the template's language; re-apply the
    // one the administrator picked (static/js/main.js).
    try {
      if (typeof applyLanguage === 'function') {
        applyLanguage(localStorage.getItem('pestdss-lang') || 'en');
      }
    } catch (e) { /* storage unavailable: English stays */ }
  }

  function markRunningButton(form) {
    const btn = form.querySelector('.ml-run-btn');
    if (btn) {
      btn.replaceChildren(
        h('span', 'spinner-border spinner-border-sm me-2'),
        h('span', null, 'Running…'));
    }
  }

  // ---------------------------------------------------------------- polling

  async function poll() {
    let data;
    try {
      const res = await fetch('/admin/ml/status', { credentials: 'same-origin' });
      if (!res.ok) return;
      data = await res.json();
    } catch (e) {
      return; // transient network error; keep polling
    }

    renderReadiness(data.readiness);

    const decision = mlPollDecision(state, data);
    if (decision.action === 'running') {
      state.unknownPolls = 0;
      if (!state.running || state.task !== data.task) {
        showConsole(data.task, data.label);
        setButtonsDisabled(true);
      }
      if (data.run_id) state.runId = data.run_id;
      state.startedTs = data.started_ts || state.startedTs;
      $('rcMeta').textContent =
        `started ${data.started_at || ''} by ${data.started_by || ''}`;
      feedLog(data.log_tail);
      if (data.phase === 'verifying') {
        setBadge('Verifying outputs…', 'bg-info text-dark ml-badge-pulse');
        const v = state.steps.find((s) => s.server === 'verify');
        if (v && v.status === 'pending') { v.status = 'active'; renderSteps(); }
      }
    } else if (decision.action === 'finish') {
      feedLog(data.log_tail);
      finishRun(decision.result);
    } else if (decision.action === 'wait') {
      state.unknownPolls += 1;
    } else if (decision.action === 'unknown') {
      showStatusUnknown();
    }
  }

  function startPolling() {
    if (state.pollId) clearInterval(state.pollId);
    state.pollId = setInterval(poll, 1000);
    poll();
  }

  function stopPolling() {
    if (state.pollId) { clearInterval(state.pollId); state.pollId = null; }
  }

  // ------------------------------------------------------------- finishing

  // One last repaint of the Model Training cards once the page stops polling.
  // Without it the clicked card's button kept its "Running…" spinner after the
  // run ended: the final poll repainted the cards while the run still counted
  // as running here, and then polling stopped for good.
  async function refreshReadiness() {
    try {
      const res = await fetch('/admin/ml/status', { credentials: 'same-origin' });
      if (!res.ok) return;
      const data = await res.json();
      renderReadiness(data.readiness);
    } catch (e) { /* the next page load repaints them */ }
    refreshPending();
  }

  function finishRun(lr) {
    state.running = false;
    stopPolling();
    stopTimer();
    refreshReadiness();
    if (lr.elapsed_seconds !== undefined && lr.elapsed_seconds !== null) {
      $('rcTimer').replaceChildren(
        h('i', 'bi bi-stopwatch me-1'),
        document.createTextNode(fmtClock(lr.elapsed_seconds)));
    }
    const bar = $('rcProgressBar');
    bar.classList.remove('progress-bar-animated');

    if (lr.status === 'Blocked') {
      // Not a failure: nothing was trained and nothing was touched. The bar
      // goes neutral rather than red, and the reasons are named rather than
      // summarised as "something went wrong".
      const active = state.steps.find((s) => s.status === 'active' || s.status === 'pending');
      if (active) { active.status = 'failed'; }
      renderSteps();
      bar.style.width = '100%';
      bar.classList.add('bg-warning');
      bar.classList.remove('bg-success');
      $('rcStepLabel').textContent =
        'Blocked before training started. The deployed model is unchanged.';
      setBadge('Blocked', 'bg-warning text-dark');
      renderBlocked(lr);
      return;
    }
    if (lr.status === 'Success') {
      state.steps.forEach((s) => { s.status = 'done'; });
      renderSteps();
      bar.style.width = '100%';
      if (STAGED_TASKS.has(state.task)) {
        // Deliberately NOT "Finished successfully". The run succeeded and
        // changed nothing that serves predictions; saying only the former
        // invites the reader to supply the latter.
        $('rcStepLabel').textContent =
          'Trained successfully. The candidate is awaiting your approval — the '
          + 'deployed model is unchanged.';
        setBadge('Awaiting approval', 'bg-info text-dark');
      } else {
        $('rcStepLabel').textContent = 'Finished successfully.';
        setBadge('Finished ✓', 'bg-success');
      }
      loadResults(state.task, lr);
    } else {
      const active = state.steps.find((s) => s.status === 'active' || s.status === 'pending');
      if (active) active.status = 'failed';
      renderSteps();
      bar.classList.remove('bg-success');
      bar.classList.add('bg-danger');
      // 'Interrupted' comes from app/job_state.py: the worker running the job
      // stopped mid-run (a reload, a restart). Named as that, not as a failure
      // of the training itself.
      const interrupted = lr.status === 'Interrupted';
      $('rcStepLabel').textContent = interrupted
        ? 'Interrupted before it finished.' : 'Operation failed.';
      setBadge(interrupted ? 'Interrupted' : 'Failed ✗', 'bg-danger');
      const err = $('rcError');
      err.replaceChildren(
        h('i', 'bi bi-x-circle-fill me-2'),
        h('strong', null, `${lr.label || state.label} failed. `),
        h('span', null, lr.detail || 'See the console log above for details.'));
      err.classList.remove('d-none');
      const wrap = $('rcLogWrap');
      if (wrap && !wrap.classList.contains('show')) wrap.classList.add('show');
    }
    setButtonsDisabled(false);
  }

  // The page lost track of the run: polls kept saying "not running" without a
  // result for it. Said as exactly that. Guessing "failed" here is the bug this
  // replaced -- the run was usually fine and still going on another worker.
  function showStatusUnknown() {
    state.running = false;
    stopPolling();
    stopTimer();
    refreshReadiness();
    const bar = $('rcProgressBar');
    bar.classList.remove('progress-bar-animated', 'bg-success', 'bg-danger');
    bar.classList.add('bg-secondary');
    $('rcStepLabel').textContent =
      'Status unavailable — this page could not confirm how the run ended.';
    setBadge('Status unknown', 'bg-secondary');
    const err = $('rcError');
    err.replaceChildren(
      h('i', 'bi bi-question-circle-fill me-2'),
      h('strong', null, 'Not a failure report. '),
      h('span', null, 'The run itself is not affected. Reload the page in a '
        + 'moment to see its result — a finished candidate appears under '
        + 'Awaiting Approval.'));
    err.classList.remove('d-none');
    setButtonsDisabled(false);
  }

  // A click the server refused (another run in progress, dataset not ready).
  // Shown from the server's own message for THIS click; nothing ran, so there
  // is no result to wait for.
  function showNotStarted(message) {
    state.running = false;
    stopPolling();
    stopTimer();
    refreshReadiness();
    const bar = $('rcProgressBar');
    bar.classList.remove('progress-bar-animated', 'bg-success', 'bg-danger');
    bar.classList.add('bg-warning');
    bar.style.width = '100%';
    $('rcStepLabel').textContent = 'Not started. The deployed model is unchanged.';
    setBadge('Not started', 'bg-warning text-dark');
    const err = $('rcError');
    err.replaceChildren(
      h('i', 'bi bi-exclamation-triangle-fill me-2'),
      h('span', null, message || 'The run was not started.'));
    err.classList.remove('d-none');
    setButtonsDisabled(false);
  }

  // ------------------------------------------------------- results loading

  async function loadResults(task, lr) {
    let res;
    try {
      const r = await fetch(`/admin/ml/results/${task}`, { credentials: 'same-origin' });
      if (!r.ok) return;
      res = await r.json();
    } catch (e) {
      return;
    }
    renderResults(task, res, lr || (res.last_result || {}));
    refreshTables(res);
    if (TRAIN_TASKS[task] && lr && lr.version) {
      animateVersionUpdate(lr, res);
    }
  }

  function chip(icon, label, value) {
    const div = h('div', 'ml-chip');
    div.append(h('i', 'bi ' + icon + ' me-1'));
    div.append(h('span', 'text-muted', label + ': '));
    div.append(h('strong', null, String(value)));
    return div;
  }

  function renderResults(task, res, lr) {
    const panel = $('resultsPanel');
    const summary = $('resSummary');
    const body = $('resBody');
    summary.replaceChildren();
    body.replaceChildren();

    $('resFinishedAt').textContent = lr.finished_at ? `finished ${lr.finished_at}` : '';
    $('resVerified').classList.toggle('d-none',
      !(lr.status === 'Success' && lr.verified && Object.keys(lr.verified).length));

    if (lr.elapsed_seconds !== undefined && lr.elapsed_seconds !== null) {
      summary.appendChild(chip('bi-stopwatch', 'Execution Time', `${lr.elapsed_seconds}s`));
    }
    Object.entries(lr.verified || {}).forEach(([k, v]) => {
      summary.appendChild(chip('bi-patch-check', k, v));
    });
    if (lr.version) summary.appendChild(chip('bi-layers', 'New Version', lr.version));
    if (lr.backup_dir) summary.appendChild(chip('bi-safe', 'Pre-run Backup', lr.backup_dir));

    if (task === 'eda') renderEda(res, body);
    else if (task === 'train_rice' || task === 'evaluate') renderRiceReport(task, res, body, summary);
    // renderCropsReport skips any crop section the report lacks, so a
    // single-crop report renders just that crop.
    else if (task === 'train_mango' || task === 'train_eggplant') renderCropsReport(res, body);

    panel.classList.remove('d-none');
    panel.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  // ---- EDA gallery (every PNG auto-detected server-side) ----

  function renderEda(res, body) {
    const charts = res.charts || [];
    const head = h('h6', 'fw-bold mb-3');
    head.append(h('i', 'bi bi-images text-success me-2'),
      h('span', null, `EDA Results — ${charts.length} charts generated`));
    body.appendChild(head);

    const row = h('div', 'row g-3 mb-4');
    charts.forEach((c) => {
      const col = h('div', 'col-md-6 col-xl-4');
      const card = h('div', 'card border shadow-sm h-100 ml-chart-card');
      card.appendChild(h('div', 'card-header bg-white small fw-bold', prettifyPng(c.name)));
      const link = h('a');
      link.href = `/admin/ml/eda/${encodeURIComponent(c.name)}`;
      link.target = '_blank';
      link.rel = 'noopener';
      const img = h('img', 'card-img-bottom ml-chart-img');
      img.src = `/admin/ml/eda/${encodeURIComponent(c.name)}?t=${Math.round(c.mtime || 0)}`;
      img.alt = prettifyPng(c.name);
      img.loading = 'lazy';
      link.appendChild(img);
      card.appendChild(link);
      card.appendChild(h('div', 'card-footer bg-white text-muted small',
        `${c.name} · ${c.size_kb} KB · ${c.modified}`));
      col.appendChild(card);
      row.appendChild(col);
    });
    body.appendChild(row);

    if (res.report) {
      const btns = h('div', 'd-flex flex-wrap gap-2');
      const dl = h('a', 'btn btn-success btn-sm fw-semibold');
      dl.href = '/admin/ml/eda-report?download=1';
      dl.append(h('i', 'bi bi-download me-1'), h('span', null, 'Download EDA Report'));
      const open = h('a', 'btn btn-outline-success btn-sm fw-semibold');
      open.href = '/admin/ml/eda-report';
      open.target = '_blank';
      open.rel = 'noopener';
      open.append(h('i', 'bi bi-box-arrow-up-right me-1'), h('span', null, 'Open Full Report'));
      btns.append(dl, open);
      body.appendChild(btns);
      body.appendChild(h('p', 'text-muted small mt-2 mb-0',
        `EDA_REPORT.md · ${res.report.size_kb} KB · updated ${res.report.modified}`));
    }
  }

  // ---- Model metrics sections (shared by rice / crops / evaluate) ----

  function metricBadges(m) {
    const wrap = h('div', 'd-flex flex-wrap gap-2 mb-3');
    [['Accuracy', m.accuracy], ['Precision', m.precision],
     ['Recall', m.recall], ['F1 Score', m.f1_score]].forEach(([k, v]) => {
      const b = h('div', 'ml-metric');
      b.appendChild(h('div', 'fs-5 fw-bold', pct(v)));
      b.appendChild(h('div', 'text-muted small', k));
      wrap.appendChild(b);
    });
    const cv = m.cross_validation || {};
    if (cv.mean_accuracy !== undefined) {
      const b = h('div', 'ml-metric');
      const std = cv.std !== undefined ? ` ± ${(cv.std * 100).toFixed(1)}` : '';
      b.appendChild(h('div', 'fs-5 fw-bold', pct(cv.mean_accuracy) + std));
      b.appendChild(h('div', 'text-muted small', `${cv.n_folds || 5}-fold CV`));
      wrap.appendChild(b);
    }
    return wrap;
  }

  function confusionTable(cm, labels) {
    const respWrap = h('div', 'table-responsive mb-3');
    const table = h('table', 'table table-bordered table-sm ml-cm mb-0');
    const thead = h('thead');
    const hr = h('tr');
    hr.appendChild(h('th', 'small text-muted', 'Actual \\ Predicted'));
    (labels || cm.map((_, i) => `Class ${i}`)).forEach((l) => {
      hr.appendChild(h('th', 'small', l));
    });
    thead.appendChild(hr);
    table.appendChild(thead);
    const tbody = h('tbody');
    cm.forEach((rowVals, r) => {
      const tr = h('tr');
      tr.appendChild(h('th', 'small', (labels && labels[r]) || `Class ${r}`));
      const rowMax = Math.max(1, ...rowVals);
      rowVals.forEach((v, c) => {
        const td = h('td', 'text-center small', String(v));
        if (v > 0) {
          const alpha = 0.15 + 0.5 * (v / rowMax);
          td.style.backgroundColor = (r === c)
            ? `rgba(25, 135, 84, ${alpha.toFixed(2)})`
            : `rgba(220, 53, 69, ${(alpha * 0.6).toFixed(2)})`;
        }
        tr.appendChild(td);
      });
      tbody.appendChild(tr);
    });
    table.appendChild(tbody);
    respWrap.appendChild(table);
    return respWrap;
  }

  function importanceBars(fi) {
    const wrap = h('div', 'mb-2');
    const max = Math.max(...fi.map((f) => f.importance), 0.0001);
    fi.forEach((f) => {
      const row = h('div', 'd-flex align-items-center gap-2 mb-1');
      row.appendChild(h('span', 'ml-fi-name small text-muted', f.feature));
      const barWrap = h('div', 'ml-fi-bar-wrap flex-grow-1');
      const bar = h('div', 'ml-fi-bar');
      bar.style.width = `${Math.max(1, (f.importance / max) * 100)}%`;
      barWrap.appendChild(bar);
      row.appendChild(barWrap);
      row.appendChild(h('span', 'small fw-semibold ml-fi-val', f.importance.toFixed(3)));
      wrap.appendChild(row);
    });
    return wrap;
  }

  function modelSection(title, m, cmLabels, extra) {
    const sec = h('div', 'mb-4 pb-3 border-bottom');
    const head = h('h6', 'fw-bold mb-3');
    head.append(h('i', 'bi bi-cpu text-success me-2'), h('span', null, title));
    sec.appendChild(head);
    if (extra) sec.appendChild(extra);
    sec.appendChild(metricBadges(m));
    if (m.confusion_matrix && m.confusion_matrix.length) {
      sec.appendChild(h('div', 'small fw-bold text-muted mb-1', 'Confusion Matrix (held-out test set)'));
      sec.appendChild(confusionTable(m.confusion_matrix, cmLabels));
    }
    if (m.feature_importance && m.feature_importance.length) {
      sec.appendChild(h('div', 'small fw-bold text-muted mb-1', 'Feature Importance'));
      sec.appendChild(importanceBars(m.feature_importance));
    }
    return sec;
  }

  function downloadJsonButton(obj, filename, label) {
    const btn = h('button', 'btn btn-outline-success btn-sm fw-semibold');
    btn.type = 'button';
    btn.append(h('i', 'bi bi-download me-1'), h('span', null, label));
    btn.addEventListener('click', () => {
      const blob = new Blob([JSON.stringify(obj, null, 2)], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      a.click();
      URL.revokeObjectURL(url);
    });
    return btn;
  }

  function renderRiceReport(task, res, body, summary) {
    const rpt = res.report || {};
    if (res.dataset_rows) {
      summary.appendChild(chip('bi-table', 'Training Dataset Records', res.dataset_rows));
    }
    const labels = res.labels || {};
    if (rpt.pest_model) {
      body.appendChild(modelSection(
        `Rice — Pest Model (${algo('rice', 'pest', 'Decision Tree')})`,
        rpt.pest_model, labels.pest));
    }
    if (rpt.severity_model) {
      body.appendChild(modelSection(
        `Rice — Severity Model (${algo('rice', 'severity', 'Random Forest')})`,
        rpt.severity_model, labels.severity));
    }
    const btns = h('div', 'd-flex flex-wrap gap-2');
    btns.appendChild(downloadJsonButton(rpt, 'evaluation_results.json',
      'Download Metrics (evaluation_results.json)'));
    body.appendChild(btns);
    if (res.report_file) {
      body.appendChild(h('p', 'text-muted small mt-2 mb-0',
        `models/evaluation_results.json · updated ${res.report_file.modified}`));
    }
  }

  function renderCropsReport(res, body) {
    const rpt = res.report || {};
    ['mango', 'eggplant'].forEach((crop) => {
      const c = rpt[crop];
      if (!c) return;
      const cropTitle = crop.charAt(0).toUpperCase() + crop.slice(1);
      const info = h('div', 'd-flex flex-wrap gap-2 mb-2');
      info.appendChild(chip('bi-table', 'Dataset rows', c.n_rows));
      if (c.pest_model) {
        info.appendChild(chip('bi-columns-gap', 'Train / Test',
          `${c.pest_model.n_train} / ${c.pest_model.n_test}`));
      }
      body.appendChild(h('h5', 'fw-bold mt-2 mb-2', `${cropTitle} (Random Forest)`));
      body.appendChild(info);
      if (c.pest_model) {
        body.appendChild(modelSection(`${cropTitle} — Pest Model`,
          c.pest_model, c.pest_classes));
      }
      if (c.severity_model) {
        body.appendChild(modelSection(`${cropTitle} — Severity Model`,
          c.severity_model, c.severity_classes));
      }
    });
    const btns = h('div', 'd-flex flex-wrap gap-2');
    btns.appendChild(downloadJsonButton(rpt, 'crop_models_report.json',
      'Download Metrics (crop_models_report.json)'));
    body.appendChild(btns);
  }

  // -------------------------------------------- refresh dependent sections

  function refreshTables(res) {
    // Current Model Performance
    const tbody = $('metricsTbody');
    if (tbody && res.metrics_table) {
      tbody.replaceChildren();
      if (!res.metrics_table.length) {
        const tr = h('tr');
        const td = h('td', 'text-center text-muted py-4',
          'No evaluation reports found. Run the pipeline first.');
        td.colSpan = 6;
        tr.appendChild(td);
        tbody.appendChild(tr);
      }
      res.metrics_table.forEach(([name, m]) => {
        const tr = h('tr');
        tr.appendChild(h('td', 'ps-3 fw-semibold', name));
        [m.accuracy, m.precision, m.recall, m.f1].forEach((v) => {
          tr.appendChild(h('td', null, pct(v)));
        });
        const cvTd = h('td');
        if (m.cv_mean !== null && m.cv_mean !== undefined) {
          cvTd.append(document.createTextNode(pct(m.cv_mean)));
          if (m.cv_std !== null && m.cv_std !== undefined) {
            cvTd.append(h('span', 'text-muted', ` ± ${(m.cv_std * 100).toFixed(1)}`));
          }
        } else {
          cvTd.textContent = '—';
        }
        tr.appendChild(cvTd);
        tbody.appendChild(tr);
      });
    }
    // Last-trained stamps
    if (res.last_trained) {
      if ($('ltRice')) $('ltRice').textContent = res.last_trained.rice;
      if ($('ltMango')) $('ltMango').textContent = res.last_trained.mango;
      if ($('ltEggplant')) $('ltEggplant').textContent = res.last_trained.eggplant;
    }
    renderVersions(res.versions || []);
  }

  function renderVersions(versions, highlightLabel) {
    const tbody = $('versionsTbody');
    if (!tbody) return;
    $('versionsTableWrap').classList.toggle('d-none', !versions.length);
    $('versionsEmpty').classList.toggle('d-none', !!versions.length);
    tbody.replaceChildren();
    versions.forEach((v) => {
      const tr = h('tr');
      if (highlightLabel && v.version_label === highlightLabel) {
        tr.className = 'ml-version-new';
      }
      const tdV = h('td', 'ps-3');
      tdV.appendChild(h('code', 'small', v.version_label));
      tr.appendChild(tdV);
      const tdT = h('td');
      // Must match the server-rendered badges in templates/admin_ml.html.
      const TRACK_BADGE = {
        rice:     ['bg-success-subtle text-success border border-success', () => `Rice (${algo('rice', 'badge', '—')})`],
        mango:    ['bg-warning-subtle text-warning border border-warning', () => `Mango (${algo('mango', 'badge', '—')})`],
        eggplant: ['bg-info-subtle text-info border border-info', () => `Eggplant (${algo('eggplant', 'badge', '—')})`],
      };
      const tb = TRACK_BADGE[v.track];
      tdT.appendChild(tb
        ? h('span', 'badge ' + tb[0], tb[1]())
        : h('span', 'badge bg-secondary-subtle text-secondary border border-secondary',
            'Mango & Eggplant (shared, pre-split)'));
      tr.appendChild(tdT);
      tr.appendChild(h('td', 'text-muted', v.created_at));
      const tdBy = h('td');
      tdBy.append(h('i', 'bi bi-person-fill text-muted me-1'),
        document.createTextNode(v.trained_by || '—'));
      tr.appendChild(tdBy);
      const parts = [];
      Object.entries(v.metrics || {}).forEach(([group, mm]) => {
        Object.entries(mm || {}).forEach(([sub, m]) => {
          if (m && m.accuracy !== null && m.accuracy !== undefined) {
            parts.push(`${group} ${sub}: ${pct(m.accuracy)}`);
          }
        });
      });
      tr.appendChild(h('td', 'text-muted', parts.length ? parts.join(' · ') : '—'));
      const tdS = h('td');
      tdS.appendChild(v.active
        ? h('span', 'badge bg-success', 'Active')
        : h('span', 'badge bg-secondary-subtle text-secondary border border-secondary', 'Archived'));
      if (v.review_status_label) {
        tdS.appendChild(h('span',
          `badge ${STATUS_BADGE[v.review_status] || STATUS_BADGE.null} d-block mt-1 fw-normal`,
          v.review_status_label));
      }
      if (v.dataset_state) {
        tdS.appendChild(h('span',
          `badge ${DS_BADGE[v.dataset_state] || DS_BADGE.unverified} d-block mt-1 fw-normal`,
          v.dataset_state_label || ''));
      }
      tr.appendChild(tdS);
      tr.appendChild(restoreCell(v));
      tbody.appendChild(tr);
    });
    bindRestoreButtons();
    bindDeleteButtons();
  }

  // Mirrors the Action cell in templates/admin_ml.html. The two renderers must
  // stay in lockstep: this one takes over the whole table after a training run.
  function restoreCell(v) {
    const td = h('td', 'pe-3 text-end');
    if (v.active) {
      td.appendChild(h('span', 'text-muted small', 'Deployed'));
      return td;
    }
    if (v.restorable) {
      const btn = h('button', 'btn btn-outline-success btn-sm fw-semibold ml-restore-btn');
      btn.type = 'button';
      btn.dataset.vid = v.id;
      btn.dataset.label = v.version_label;
      btn.dataset.datasetState = v.dataset_state || 'unverified';
      btn.append(h('i', 'bi bi-arrow-counterclockwise me-1'),
        document.createTextNode('Restore Version'));
      td.appendChild(btn);
    } else if (v.is_candidate) {
      // Approval happens in the panel at the top, where the comparison is.
      const a = h('a', 'btn btn-outline-info btn-sm fw-semibold');
      a.href = '#pendingCard';
      a.append(h('i', 'bi bi-hourglass-split me-1'),
        document.createTextNode('Review'));
      td.appendChild(a);
    } else {
      const off = h('button', 'btn btn-outline-secondary btn-sm');
      off.type = 'button';
      off.disabled = true;
      off.title = v.restore_blocked_reason || 'This version cannot be restored.';
      off.setAttribute('data-bs-toggle', 'tooltip');
      off.append(h('i', 'bi bi-slash-circle me-1'),
        document.createTextNode('Unavailable'));
      td.appendChild(off);
    }
    if (v.deletable) {
      const del = h('button', 'btn btn-outline-danger btn-sm ml-delete-btn ms-1');
      del.type = 'button';
      del.dataset.vid = v.id;
      del.dataset.label = v.version_label;
      del.dataset.status = v.review_status_label || '';
      del.title = 'Delete this version permanently';
      del.append(h('i', 'bi bi-trash3'),
        h('span', 'visually-hidden', 'Delete version'));
      td.appendChild(del);
    }
    return td;
  }

  // The restore itself is a normal CSRF-bearing form POST, not a fetch: it is a
  // page action whose result arrives as a flash message, exactly like every
  // other mutation in the admin area.
  function bindRestoreButtons() {
    document.querySelectorAll('.ml-restore-btn').forEach((btn) => {
      if (btn.dataset.bound === '1') return;
      btn.dataset.bound = '1';
      btn.addEventListener('click', () => {
        const form = $('restoreVersionForm');
        if (!form) return;
        form.action = `/admin/ml/version/${encodeURIComponent(btn.dataset.vid)}/restore`;
        const label = $('restoreVersionLabel');
        if (label) label.textContent = btn.dataset.label || '';
        const state = btn.dataset.datasetState;
        const warn = $('restoreVersionWarn');
        const unver = $('restoreVersionUnverified');
        if (warn) warn.classList.toggle('d-none', state !== 'changed');
        if (unver) unver.classList.toggle('d-none', state !== 'unverified');
        new bootstrap.Modal($('restoreVersionModal')).show();
      });
    });
  }

  // Approve, Reject and Delete are ordinary CSRF-bearing form POSTs, like the
  // restore above and every other admin mutation: the outcome arrives as a
  // flash message the administrator reads, not as a status code.
  function bindReviewButtons() {
    document.querySelectorAll('.ml-approve-btn').forEach((btn) => {
      if (btn.dataset.bound === '1') return;
      btn.dataset.bound = '1';
      btn.addEventListener('click', () => {
        const form = $('approveVersionForm');
        if (!form) return;
        form.action = `/admin/ml/version/${encodeURIComponent(btn.dataset.vid)}/approve`;
        const label = $('approveVersionLabel');
        if (label) label.textContent = btn.dataset.label || '';
        const state = btn.dataset.datasetState;
        const warn = $('approveVersionWarn');
        if (warn) warn.classList.toggle('d-none', state !== 'changed');
        const note = $('approveVersionNote');
        if (note) note.value = '';
        new bootstrap.Modal($('approveVersionModal')).show();
      });
    });
    document.querySelectorAll('.ml-reject-btn').forEach((btn) => {
      if (btn.dataset.bound === '1') return;
      btn.dataset.bound = '1';
      btn.addEventListener('click', () => {
        const form = $('rejectVersionForm');
        if (!form) return;
        form.action = `/admin/ml/version/${encodeURIComponent(btn.dataset.vid)}/reject`;
        const label = $('rejectVersionLabel');
        if (label) label.textContent = btn.dataset.label || '';
        const note = $('rejectVersionNote');
        if (note) note.value = '';
        new bootstrap.Modal($('rejectVersionModal')).show();
      });
    });
  }

  // Delete asks the administrator to TYPE the version label. The same check
  // runs server-side in admin.ml_delete_version, so this is not merely a
  // browser-side courtesy -- and unlike a model removal, a deleted version has
  // nothing left to restore from.
  function bindDeleteButtons() {
    const modalEl = $('deleteVersionModal');
    if (!modalEl) return;
    const form = $('deleteVersionForm');
    const input = $('deleteVersionConfirm');
    const submit = $('deleteVersionSubmit');
    if (input && input.dataset.bound !== '1') {
      input.dataset.bound = '1';
      const check = () => {
        const want = ($('deleteVersionExpect').textContent || '').trim();
        submit.disabled =
          input.value.trim().toLowerCase() !== want.toLowerCase();
      };
      input.addEventListener('input', check);
      modalEl.addEventListener('shown.bs.modal', () => { input.focus(); });
    }
    document.querySelectorAll('.ml-delete-btn').forEach((btn) => {
      if (btn.dataset.bound === '1') return;
      btn.dataset.bound = '1';
      btn.addEventListener('click', () => {
        if (!form) return;
        const label = btn.dataset.label || '';
        form.action = `/admin/ml/version/${encodeURIComponent(btn.dataset.vid)}/delete`;
        $('deleteVersionLabel').textContent = label;
        $('deleteVersionExpect').textContent = label;
        $('deleteVersionStatus').textContent = btn.dataset.status || '';
        if (input) input.value = '';
        if (submit) submit.disabled = true;
        new bootstrap.Modal(modalEl).show();
      });
    });
  }

  // A blocked run gets its OWN result panel: the specific checks that failed,
  // not a generic error. The gate knows exactly which class was short and by
  // how much, and throwing that away at the last step would leave the
  // administrator to guess from a stack trace that does not exist.
  function renderBlocked(lr) {
    const slot = $('lastResultSlot');
    if (!slot) return;
    const box = h('div', 'alert alert-warning mb-0');
    box.appendChild(h('div', 'fw-semibold mb-2',
      'Training was not started — the dataset did not pass the readiness check.'));

    const failed = ((lr.readiness || {}).failed) || [];
    if (failed.length) {
      const ul = h('ul', 'mb-2 ps-3');
      failed.forEach((f) => {
        const li = h('li');
        li.append(h('strong', null, f.label + ': '),
          document.createTextNode(f.detail || ''));
        ul.appendChild(li);
      });
      box.appendChild(ul);
    } else if (lr.detail) {
      box.appendChild(h('div', 'small mb-2', lr.detail));
    }

    box.appendChild(h('div', 'small text-muted',
      'Nothing was changed: no model was trained, no candidate was created, and '
      + 'the imported dataset is still in place. Fix the data and run this again.'));
    slot.replaceChildren(box);
  }

  function animateVersionUpdate(lr, res) {
    // Staged display of the archive steps that ALREADY happened server-side
    // (the version row and active flag are real; only the reveal is staged).
    const anim = $('versionAnim');
    if (!anim) return;
    anim.classList.remove('d-none');
    const say = (t) => { anim.textContent = t; };
    say(`Adding new version ${lr.version}…`);
    setTimeout(() => say('Archiving previous version…'), 700);
    setTimeout(() => {
      say('Setting active version…');
      renderVersions(res.versions || [], lr.version);
    }, 1400);
    setTimeout(() => say('Version history updated ✓'), 2100);
    setTimeout(() => anim.classList.add('d-none'), 5000);
    $('versionsCard').scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }

  // ------------------------------------------------------------ wire-up

  bindRestoreButtons();   // server-rendered rows; renderVersions re-binds repaints
  bindReviewButtons();    // Approve / Reject in the Awaiting Approval panel
  bindDeleteButtons();

  document.querySelectorAll('.ml-run-form').forEach((form) => {
    form.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      setButtonsDisabled(true);
      markRunningButton(form);
      showConsole(form.dataset.task, form.dataset.label);
      // No id until the server names this run: a result left over from an
      // earlier run must not be accepted as this click's outcome.
      state.runId = null;
      try {
        // CSRFProtect is enabled app-wide. This POST previously sent no body at
        // all, so the form's hidden csrf_token field was never transmitted —
        // send the form data (which carries it) AND the X-CSRFToken header, so
        // the request succeeds even if one path is unavailable. The route reads
        // its task from the URL, so the added body changes no behaviour.
        //
        // X-Requested-With asks the route for JSON: did THIS click start a
        // run, and under which id (app/admin.py ml_run).
        const doFetch = window.PestCSRF ? window.PestCSRF.fetch : fetch;
        const res = await doFetch(form.action, {
          method: 'POST',
          credentials: 'same-origin',
          headers: { 'X-Requested-With': 'fetch' },
          body: new FormData(form)
        });
        const out = await res.json();
        if (out && out.ok === false) {
          showNotStarted(out.message);
          return;
        }
        if (out && out.run_id) state.runId = out.run_id;
      } catch (e) {
        // No usable answer (network error, an older server returning HTML):
        // fall through — polling will surface the true state, and without an
        // id the poll rule still refuses to read "not running" as "failed".
      }
      startPolling();
    });
  });

  const autoscrollBtn = $('rcAutoscroll');
  autoscrollBtn.addEventListener('click', () => {
    const on = autoscrollBtn.getAttribute('aria-pressed') === 'true';
    autoscrollBtn.setAttribute('aria-pressed', on ? 'false' : 'true');
    autoscrollBtn.classList.toggle('active', !on);
  });
  autoscrollBtn.classList.add('active');

  const viewLast = $('viewLastRunBtn');
  if (viewLast) {
    viewLast.addEventListener('click', () => loadResults(viewLast.dataset.task, null));
  }

  // Page loaded while a job is already running (e.g. refresh mid-run).
  let init = {};
  try {
    init = JSON.parse($('ml-init-data').textContent || '{}');
  } catch (e) { /* ignore */ }
  if (init.running) {
    showConsole(init.task, init.label);
    state.runId = init.run_id || null;
    state.startedTs = init.started_ts || null;
    setButtonsDisabled(true);
    startPolling();
  }
});

// ── Model removal + version-list disclosure ──────────────────────────────────
//
// A SEPARATE DOMContentLoaded listener, deliberately. The listener above opens
// with `if (!consoleCard) return;`, so anything appended inside it is dead on
// any render where #runConsole is absent. That exact shape shipped a
// non-functional button on Dataset Management twice. These handlers own their
// own listener so no unrelated early return can reach them.
document.addEventListener('DOMContentLoaded', () => {
  'use strict';

  // -- Typed-confirmation remove modal ---------------------------------------
  const modalEl = document.getElementById('removeModelModal');
  if (modalEl) {
    const form = document.getElementById('removeModelForm');
    const input = document.getElementById('removeModelConfirm');
    const submit = document.getElementById('removeModelSubmit');
    const hint = document.getElementById('removeModelHint');
    let expected = '';

    // The button stays disabled until the typed name matches. The server
    // repeats this check, so this is a courtesy, not the guard.
    const sync = () => {
      const typed = input.value.trim();
      const ok = typed.toLowerCase() === expected.toLowerCase();
      submit.disabled = !ok;
      if (!typed) {
        hint.textContent = 'The name must match exactly.';
        hint.className = 'form-text';
      } else if (ok) {
        hint.textContent = 'Name matches — removal can proceed.';
        hint.className = 'form-text text-success';
      } else {
        hint.textContent = 'That does not match the model name.';
        hint.className = 'form-text text-danger';
      }
    };
    input.addEventListener('input', sync);

    document.querySelectorAll('.ml-remove-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        const { track, label, files, count } = btn.dataset;
        expected = label;
        form.action = '/admin/ml/' + track + '/remove';
        document.getElementById('removeModelLabel').textContent = label;
        document.getElementById('removeModelExpect').textContent = label;
        document.getElementById('removeModelContext').textContent =
          label + ' currently deploy ' + count + ' artifact' +
          (count === '1' ? '' : 's') +
          '. All of them are snapshotted, then removed together.';
        const list = document.getElementById('removeModelFiles');
        list.textContent = '';
        (files || '').split(',').forEach((name) => {
          const t = name.trim();
          if (!t) return;
          const li = document.createElement('li');
          const code = document.createElement('code');
          code.textContent = t;
          li.appendChild(code);
          list.appendChild(li);
        });
        input.value = '';
        sync();
        new bootstrap.Modal(modalEl).show();
      });
    });
  }

  // -- Version history: ten rows, then Show all ------------------------------
  const more = document.getElementById('mlVersionsMore');
  if (more) {
    more.addEventListener('click', () => {
      const extra = document.querySelectorAll('.ml-version-extra');
      const hidden = extra.length && extra[0].classList.contains('d-none');
      extra.forEach((row) => row.classList.toggle('d-none', !hidden));
      more.textContent = hidden ? more.dataset.less : more.dataset.more;
    });
  }
});
