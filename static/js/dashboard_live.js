/* ============================================================================
 * dashboard_live.js — keeps the Dashboard current without a manual refresh.
 *
 * TWO SMALL THINGS, BOTH ABOUT NOT MAKING PEOPLE PRESS THINGS:
 *
 *   1. Changing Barangay, Crop (or the date range) applies the filter on its
 *      own. The Apply Filter button stays exactly where it was, so the page
 *      still works with JavaScript off.
 *
 *   2. The page asks a tiny endpoint whether anything changed FOR ITS OWN
 *      FILTER, and reloads once when the answer is yes.
 *
 * WHY A RELOAD RATHER THAN REPAINTING IN PLACE
 * The Dashboard renders far more than its charts: insight tiles, severity
 * KPIs, a recommendation, the Barangay Risk Overview, the recent table -- all
 * derived in Jinja. Repainting those here would mean a second copy of that
 * rendering in JavaScript, which is what this project avoids everywhere else
 * (templates/_ds_pipeline.html says it plainly: one renderer, so there is only
 * one copy to drift). Reloading keeps Jinja the only renderer, and means the
 * page can never show fresh charts beside stale tiles.
 *
 * It reloads ONLY when the numbers it was rendered from have actually changed,
 * so a page nobody is feeding sits still and a reader is never interrupted for
 * nothing.
 * ========================================================================== */
(function () {
  'use strict';

  var form = document.getElementById('dashFilterForm');
  if (!form) { return; }                       // not the dashboard

  /* ── 1. apply the filter on change ─────────────────────────────────────── */
  form.querySelectorAll('select, input[type="date"]').forEach(function (el) {
    el.addEventListener('change', function () { form.submit(); });
  });

  /* ── 2. reload when this filter's data changes ─────────────────────────── */
  var url = form.getAttribute('data-status-url');
  if (!url) { return; }

  // What the server rendered this page from. Compared, never displayed.
  var renderedCount = Number(form.getAttribute('data-count'));
  var renderedLatest = Number(form.getAttribute('data-latest-id'));
  if (!isFinite(renderedCount) || !isFinite(renderedLatest)) { return; }

  var INTERVAL_MS = 20000;
  var state = document.getElementById('dashLiveState');
  var timer = null;

  function say(text, tone) {
    if (!state) { return; }
    state.className = 'ms-2 small text-' + (tone || 'muted');
    state.textContent = text;
  }

  function stop(text, tone) {
    if (timer) { window.clearTimeout(timer); timer = null; }
    if (text) { say(text, tone); }
  }

  // The poll carries the page's OWN filter, so a Rice-filtered page is not
  // reloaded because a Mango prediction was saved.
  function statusUrl() {
    var params = new URLSearchParams(new FormData(form));
    return url + '?' + params.toString();
  }

  function poll() {
    fetch(statusUrl(), { headers: { 'X-Requested-With': 'XMLHttpRequest' },
                         credentials: 'same-origin' })
      .then(function (r) {
        // A lost session will not come back by asking again every 20 seconds.
        if (r.status === 401 || r.status === 403) {
          stop('Sign in again to keep this page updating.', 'muted');
          return null;
        }
        if (!r.ok) { throw new Error('HTTP ' + r.status); }
        return r.json();
      })
      .then(function (payload) {
        if (!payload || !payload.ok) { return; }
        if (Number(payload.count) !== renderedCount ||
            Number(payload.latest_id) !== renderedLatest) {
          stop('New predictions — updating…', 'success');
          window.location.reload();
          return;
        }
        timer = window.setTimeout(poll, INTERVAL_MS);
      })
      .catch(function () {
        // A transient failure must not freeze the page on stale numbers
        // forever, nor spin: try again on the normal schedule.
        timer = window.setTimeout(poll, INTERVAL_MS);
      });
  }

  timer = window.setTimeout(poll, INTERVAL_MS);
})();
