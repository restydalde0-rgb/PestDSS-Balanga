/* ============================================================================
 * ui_common.js — Phase 8 shared UX helpers (presentation only)
 * Loaded once from base.html on every page. Adds NO data fetching and changes
 * NO page logic. Three concerns:
 *   1. Remember expand/collapse state per-session (so a page reopens the way
 *      the user left it while they stay in the session) — except collapses
 *      inside a data-ui-persist="false" region, which always load as rendered.
 *   2. Resize Chart.js canvases when a collapsed section is first expanded
 *      (charts rendered inside a hidden container otherwise size to 0 width).
 *   3. Initialise Bootstrap tooltips for any [data-bs-toggle="tooltip"].
 * ========================================================================== */
(function () {
  'use strict';

  /* ---- 1. Per-session collapse memory ------------------------------------ */
  var STORE_KEY = 'p8-collapse:' + location.pathname;

  /* Opt-out: a collapse marked data-ui-persist="false" — or nested anywhere
   * inside one — is never remembered and never restored. Used where "closed on
   * every load" is the point (Crop Intelligence's hidden reference panels):
   * opening one once, e.g. in a rehearsal, must not make it load open for the
   * rest of that tab's session. Descendants are covered because Bootstrap's
   * collapse events bubble, so a table or guide inside the panel would
   * otherwise be remembered on its own. */
  function noPersist(el) {
    return !!(el && el.closest && el.closest('[data-ui-persist="false"]'));
  }

  function loadState() {
    try { return JSON.parse(sessionStorage.getItem(STORE_KEY) || '{}'); }
    catch (e) { return {}; }
  }
  function saveState(s) {
    try { sessionStorage.setItem(STORE_KEY, JSON.stringify(s)); }
    catch (e) { /* storage unavailable — degrade silently */ }
  }
  function esc(id) {
    return (window.CSS && CSS.escape) ? CSS.escape(id) : id.replace(/[^\w-]/g, '\\$&');
  }

  function applySavedState() {
    var state = loadState();
    var purged = false;
    Object.keys(state).forEach(function (id) {
      var el = document.getElementById(id);
      if (!el || !el.classList.contains('collapse')) return;
      // Ignore AND forget a key saved before the element opted out (or saved
      // on a visit where it sat outside an opted-out panel).
      if (noPersist(el)) { delete state[id]; purged = true; return; }
      var toggle = document.querySelector('[data-bs-target="#' + esc(id) + '"]');
      if (state[id]) {
        el.classList.add('show');
        if (toggle) { toggle.setAttribute('aria-expanded', 'true'); toggle.classList.remove('collapsed'); }
      } else {
        el.classList.remove('show');
        if (toggle) { toggle.setAttribute('aria-expanded', 'false'); toggle.classList.add('collapsed'); }
      }
    });
    if (purged) saveState(state);
  }

  document.addEventListener('shown.bs.collapse', function (e) {
    if (noPersist(e.target)) return;
    if (e.target && e.target.id) { var s = loadState(); s[e.target.id] = true; saveState(s); }
  });
  document.addEventListener('hidden.bs.collapse', function (e) {
    if (noPersist(e.target)) return;
    if (e.target && e.target.id) { var s = loadState(); s[e.target.id] = false; saveState(s); }
  });

  /* ---- 2. Resize charts revealed inside a just-opened section ------------- */
  document.addEventListener('shown.bs.collapse', function (e) {
    if (!e.target || !window.Chart || !Chart.getChart) return;
    e.target.querySelectorAll('canvas').forEach(function (cv) {
      var ch = Chart.getChart(cv);
      if (ch) { ch.resize(); }
    });
  });

  /* ---- 3. Tooltips ------------------------------------------------------- */
  function initTooltips() {
    if (!(window.bootstrap && bootstrap.Tooltip)) return;
    document.querySelectorAll('[data-bs-toggle="tooltip"]').forEach(function (el) {
      if (!bootstrap.Tooltip.getInstance(el)) { new bootstrap.Tooltip(el); }
    });
  }

  function ready(fn) {
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', fn);
    } else { fn(); }
  }

  /* ---- 4. CSRF token access for fetch() mutations ------------------------- */
  /* The app enables Flask-WTF CSRFProtect globally, so every POST/PUT/PATCH/
   * DELETE needs a token. Server-rendered forms carry a hidden field; anything
   * sent with fetch() must send the X-CSRFToken header instead — including
   * bodiless POSTs, where a hidden form field would never be transmitted.
   *
   * window.PestCSRF.fetch() is a drop-in replacement for fetch() that attaches
   * the header and same-origin credentials on unsafe methods only, so callers
   * do not have to remember. GET requests pass through untouched.
   */
  var SAFE_METHODS = ['GET', 'HEAD', 'OPTIONS', 'TRACE'];

  function token() {
    var el = document.querySelector('meta[name="csrf-token"]');
    return el ? el.getAttribute('content') : '';
  }

  window.PestCSRF = {
    token: token,
    /* Attach the token to an existing headers object/dict. */
    headers: function (base) {
      var h = base || {};
      h['X-CSRFToken'] = token();
      return h;
    },
    /* Append the token to a FormData body (for multipart submissions). */
    appendTo: function (formData) {
      formData.append('csrf_token', token());
      return formData;
    },
    fetch: function (url, opts) {
      var o = opts ? Object.assign({}, opts) : {};
      var method = (o.method || 'GET').toUpperCase();
      if (SAFE_METHODS.indexOf(method) === -1) {
        o.headers = Object.assign({}, o.headers || {}, { 'X-CSRFToken': token() });
        if (!o.credentials) { o.credentials = 'same-origin'; }
      }
      return window.fetch(url, o);
    }
  };

  ready(function () {
    applySavedState();
    initTooltips();
  });
})();
