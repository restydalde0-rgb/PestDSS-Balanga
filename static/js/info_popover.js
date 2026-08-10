/* ============================================================================
 * info_popover.js — the Information Popover system.
 *
 * WHAT IT DOES
 *   Any element anywhere in the app that carries data-help="<key>" gets a short
 *   contextual explanation on hover, keyboard focus or tap. Explanations come
 *   from GET /api/help (app/help_registry.py) — never from the markup — so a new
 *   topic needs ONE registry entry and ONE attribute, and no change to this file.
 *
 * WHAT IT DOES NOT DO
 *   It reads nothing but the help registry, changes no page state, submits
 *   nothing, and never blocks an interaction. If the fetch fails, the key is
 *   unknown, or this script is absent, every element behaves exactly as it does
 *   without it.
 *
 * DESIGN NOTES
 *   * ONE popover element is created lazily and reused for every anchor.
 *   * ONE delegated listener set on document, so markup injected later by the
 *     dashboard / EDA / analytics renderers is covered with no re-initialisation.
 *   * Desktop: hover or focus, with a short grace period so the pointer can
 *     travel into the popover to scroll it. Mobile (<576px): tap opens a bottom
 *     sheet, which is readable where a floating box would be cramped.
 *   * Language follows the app's existing switch (localStorage 'pestdss-lang').
 *
 * Contains no Jinja: the project convention keeps executable script regions free
 * of template syntax so editor validation stays clean.
 * ========================================================================== */
(function () {
  'use strict';

  var ENDPOINT = '/api/help';
  var CACHE_KEY = 'pestdss-help';
  var OPEN_DELAY = 120;      // ms before a hover opens
  var CLOSE_DELAY = 150;     // ms grace to move the pointer into the popover
  var MOBILE_MAX = 575;      // px — below this a bottom sheet is used
  var EDGE = 8;              // px viewport margin

  var registry = null;       // {version, topics}
  var loading = null;        // in-flight fetch promise
  var pop = null;            // the single popover element
  var backdrop = null;       // mobile sheet backdrop
  var anchor = null;         // element the popover currently describes
  var openTimer = null;
  var closeTimer = null;
  var seq = 0;

  function isMobile() { return window.innerWidth <= MOBILE_MAX; }

  function lang() {
    try { return localStorage.getItem('pestdss-lang') || 'en'; }
    catch (e) { return 'en'; }
  }

  function esc(v) {
    return String(v === null || v === undefined ? '' : v)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  // ── Registry loading (once per session) ────────────────────────────────────
  function readCache() {
    try {
      var raw = sessionStorage.getItem(CACHE_KEY);
      return raw ? JSON.parse(raw) : null;
    } catch (e) { return null; }
  }

  function writeCache(data) {
    try { sessionStorage.setItem(CACHE_KEY, JSON.stringify(data)); }
    catch (e) { /* storage full or unavailable — degrade silently */ }
  }

  function loadRegistry() {
    if (registry) { return Promise.resolve(registry); }
    if (loading) { return loading; }

    var cached = readCache();
    if (cached && cached.topics) {
      registry = cached;
      // Revalidate quietly in the background so a deploy refreshes the copy.
      fetch(ENDPOINT, { credentials: 'same-origin' })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (d) {
          if (d && d.version && d.version !== registry.version) {
            registry = d; writeCache(d);
          }
        })
        .catch(function () { /* offline — keep the cached copy */ });
      return Promise.resolve(registry);
    }

    loading = fetch(ENDPOINT, { credentials: 'same-origin' })
      .then(function (r) {
        if (!r.ok) { throw new Error('HTTP ' + r.status); }
        return r.json();
      })
      .then(function (d) {
        registry = d; writeCache(d); loading = null;
        return registry;
      })
      .catch(function (err) {
        loading = null;
        if (window.console) { console.warn('Help registry unavailable:', err); }
        return null;
      });
    return loading;
  }

  // ── Topic resolution (language-aware) ──────────────────────────────────────
  function topicFor(key) {
    if (!registry || !registry.topics) { return null; }
    var base = registry.topics[key];
    if (!base) { return null; }
    if (lang() === 'fil' && base.fil) {
      // Translated fields override; untranslated ones fall back to English.
      var merged = {};
      Object.keys(base).forEach(function (k) { if (k !== 'fil') { merged[k] = base[k]; } });
      Object.keys(base.fil).forEach(function (k) { merged[k] = base.fil[k]; });
      return merged;
    }
    return base;
  }

  // ── Markup ─────────────────────────────────────────────────────────────────
  function render(topic) {
    var html = '<div class="info-pop-head">';
    if (topic.eyebrow) {
      html += '<div class="info-pop-eyebrow">'
        + (topic.icon ? '<i class="bi ' + esc(topic.icon) + ' me-1"></i>' : '')
        + esc(topic.eyebrow) + '</div>';
    }
    html += '<div class="info-pop-title">' + esc(topic.title) + '</div>';
    if (topic.subtitle) {
      html += '<div class="info-pop-sub">' + esc(topic.subtitle) + '</div>';
    }
    html += '</div>';

    if (topic.description) {
      html += '<p class="info-pop-desc">' + esc(topic.description) + '</p>';
    }

    (topic.blocks || []).forEach(function (b) {
      html += '<div class="info-pop-block">';
      if (b.label) { html += '<div class="info-pop-label">' + esc(b.label) + '</div>'; }
      if (b.items && b.items.length) {
        html += '<ul>' + b.items.map(function (i) {
          return '<li>' + esc(i) + '</li>';
        }).join('') + '</ul>';
      }
      if (b.text) { html += '<p>' + esc(b.text) + '</p>'; }
      html += '</div>';
    });

    if (topic.note) {
      html += '<div class="info-pop-note">' + esc(topic.note) + '</div>';
    }
    return html;
  }

  function ensureElements() {
    if (pop) { return; }
    pop = document.createElement('div');
    pop.className = 'info-pop';
    pop.id = 'infoPopover';
    pop.setAttribute('role', 'tooltip');
    pop.setAttribute('aria-hidden', 'true');
    // Keep the popover open while the pointer is inside it (long content scrolls).
    pop.addEventListener('mouseenter', function () { clearTimeout(closeTimer); });
    pop.addEventListener('mouseleave', function () { scheduleClose(); });
    document.body.appendChild(pop);

    backdrop = document.createElement('div');
    backdrop.className = 'info-pop-backdrop';
    backdrop.addEventListener('click', close);
    document.body.appendChild(backdrop);
  }

  // ── Positioning ────────────────────────────────────────────────────────────
  function position(el) {
    if (isMobile()) { return; }                 // sheet is CSS-positioned
    var r = el.getBoundingClientRect();
    var pw = pop.offsetWidth;
    var ph = pop.offsetHeight;
    var vw = document.documentElement.clientWidth;
    var vh = document.documentElement.clientHeight;

    // Prefer below; flip above when there is not enough room underneath.
    var below = r.bottom + 10;
    var above = r.top - ph - 10;
    var top = (below + ph <= vh - EDGE || above < EDGE) ? below : above;
    pop.classList.toggle('is-above', top === above);

    // Centre on the anchor, then clamp inside the viewport.
    var left = r.left + (r.width / 2) - (pw / 2);
    left = Math.max(EDGE, Math.min(left, vw - pw - EDGE));

    pop.style.top = (top + window.scrollY) + 'px';
    pop.style.left = (left + window.scrollX) + 'px';
  }

  // ── Open / close ───────────────────────────────────────────────────────────
  function open(el, key) {
    var topic = topicFor(key);
    if (!topic) { return; }                     // unknown key → do nothing at all
    ensureElements();

    anchor = el;
    pop.innerHTML = render(topic);
    pop.classList.toggle('info-pop-sheet', isMobile());
    pop.setAttribute('aria-hidden', 'false');
    pop.style.top = '';
    pop.style.left = '';
    pop.classList.add('is-open');
    if (isMobile()) { backdrop.classList.add('is-open'); }

    el.setAttribute('aria-describedby', 'infoPopover');
    el.setAttribute('data-help-open', '1');
    position(el);
  }

  function close() {
    clearTimeout(openTimer);
    clearTimeout(closeTimer);
    if (!pop) { return; }
    pop.classList.remove('is-open');
    pop.setAttribute('aria-hidden', 'true');
    if (backdrop) { backdrop.classList.remove('is-open'); }
    if (anchor) {
      anchor.removeAttribute('aria-describedby');
      anchor.removeAttribute('data-help-open');
      anchor = null;
    }
  }

  function scheduleClose() {
    clearTimeout(closeTimer);
    closeTimer = setTimeout(close, CLOSE_DELAY);
  }

  function scheduleOpen(el, key) {
    clearTimeout(closeTimer);
    clearTimeout(openTimer);
    var mine = ++seq;
    openTimer = setTimeout(function () {
      loadRegistry().then(function () {
        if (mine === seq) { open(el, key); }
      });
    }, OPEN_DELAY);
  }

  // ── Anchor discovery ───────────────────────────────────────────────────────
  function anchorOf(target) {
    if (!target || !target.closest) { return null; }
    var el = target.closest('[data-help]');
    if (!el) { return null; }
    var key = el.getAttribute('data-help');
    return key ? { el: el, key: key } : null;   // empty key = not marked up
  }

  // Make a non-interactive anchor reachable by keyboard the first time it is met.
  function makeFocusable(el) {
    if (el.hasAttribute('data-help-ready')) { return; }
    el.setAttribute('data-help-ready', '1');
    var tag = el.tagName;
    var focusable = tag === 'A' || tag === 'BUTTON' || tag === 'INPUT'
      || tag === 'SELECT' || tag === 'TEXTAREA' || el.hasAttribute('tabindex');
    if (!focusable) { el.setAttribute('tabindex', '0'); }
    if (!el.hasAttribute('aria-label') && !focusable) {
      el.setAttribute('role', 'button');
    }
  }

  // Sweep the document so every mark is in the tab order from the outset.
  //
  // makeFocusable() on its own only ever ran from a pointer event, and focusin
  // cannot fire on a <span> that is not focusable yet — so without this sweep a
  // keyboard-only user could never reach a single ⓘ, and the focus-to-open path
  // above would be dead code for exactly the people who need it. Marks arrive
  // later too (EDA, Crop Intelligence and Research Validation render theirs from
  // JSON), hence the observer rather than a one-off pass at startup.
  function sweep() {
    document.querySelectorAll('[data-help]').forEach(makeFocusable);
  }

  // setTimeout, not requestAnimationFrame: a background tab pauses rAF, so marks
  // rendered while the tab is hidden would stay outside the tab order until it
  // was looked at again — and a page opened in a background tab is exactly how a
  // keyboard user gets there.
  var sweepQueued = false;
  function queueSweep() {
    if (sweepQueued) { return; }
    sweepQueued = true;
    setTimeout(function () { sweepQueued = false; sweep(); }, 0);
  }

  function startSweeping() {
    sweep();
    if (!window.MutationObserver) { return; }
    new MutationObserver(function (records) {
      for (var i = 0; i < records.length; i++) {
        if (records[i].addedNodes.length) { queueSweep(); return; }
      }
    }).observe(document.documentElement, { childList: true, subtree: true });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', startSweeping);
  } else {
    startSweeping();
  }

  // ── Delegated events ───────────────────────────────────────────────────────
  document.addEventListener('mouseover', function (e) {
    if (isMobile()) { return; }
    var hit = anchorOf(e.target);
    if (!hit) { return; }
    makeFocusable(hit.el);
    if (hit.el === anchor) { clearTimeout(closeTimer); return; }
    scheduleOpen(hit.el, hit.key);
  });

  document.addEventListener('mouseout', function (e) {
    if (isMobile()) { return; }
    var hit = anchorOf(e.target);
    if (!hit) { return; }
    clearTimeout(openTimer);
    seq++;                                       // cancel a pending open
    scheduleClose();
  });

  // Keyboard: focus opens, blur closes. Works with no pointer at all.
  //
  // Only KEYBOARD focus may open. A pointer or touch also focuses the mark, and
  // if that focus opened the popover the click arriving milliseconds later would
  // read it as "already open" and toggle it straight back shut — so a tap would
  // do nothing at all, which is the only way to reach this help on a touch
  // screen. :focus-visible is exactly the "focus that deserves a visible
  // response" signal, so pointer focus falls through to the click handler below
  // and keyboard focus still opens with no click at all.
  function focusIsFromKeyboard(el) {
    try { return el.matches(':focus-visible'); }
    catch (err) { return true; }          // no :focus-visible → keep opening
  }

  document.addEventListener('focusin', function (e) {
    var hit = anchorOf(e.target);
    if (!hit) { return; }
    makeFocusable(hit.el);
    if (!focusIsFromKeyboard(hit.el)) { return; }
    loadRegistry().then(function () { open(hit.el, hit.key); });
  });

  document.addEventListener('focusout', function (e) {
    if (anchorOf(e.target)) { scheduleClose(); }
  });

  // Tap (mobile) / click: toggle, and never let the popover swallow a real action.
  //
  // Bound to WINDOW in the CAPTURE phase on purpose, and both halves matter.
  // Bootstrap 5 registers its data-api handlers with EventHandler.on(document,
  // …, selector, fn), and for a DELEGATED handler that ends up as
  // addEventListener(type, fn, /* useCapture */ true) — so Bootstrap listens on
  // document during capture, and bootstrap.js loads before this file. Capturing
  // on document would therefore still be second in line, and stopPropagation()
  // never cancels listeners already bound to the SAME node. Window is the first
  // node in the capture path, so stopping here is the only way a ⓘ inside a
  // collapse header can ask for help without toggling the section it sits in.
  window.addEventListener('click', function (e) {
    var hit = anchorOf(e.target);
    if (!hit) {
      if (anchor && pop && !pop.contains(e.target)) { close(); }
      return;
    }
    makeFocusable(hit.el);

    // A dedicated ⓘ mark is its own control. It is often placed INSIDE another
    // one (a collapse header, a table heading, a link), so it must not let that
    // host control fire as well — otherwise asking for help also toggles the
    // section it sits in.
    var isDot = hit.el.classList && hit.el.classList.contains('help-dot');
    if (isDot) {
      e.preventDefault();
      e.stopPropagation();
      if (hit.el === anchor) { close(); return; }
      loadRegistry().then(function () { open(hit.el, hit.key); });
      return;
    }

    // Any other anchor keeps its own behaviour on desktop; only the mobile
    // tap-to-explain path intercepts.
    if (isMobile()) {
      var interactive = hit.el.closest('a[href], button');
      if (!interactive || interactive === hit.el) { e.preventDefault(); }
      if (hit.el === anchor) { close(); return; }
      loadRegistry().then(function () { open(hit.el, hit.key); });
    }
  }, true);

  // A help mark inside a collapse header must not activate it with the keyboard
  // either — Enter/Space on the ⓘ opens the explanation and stops there. Bound
  // to window for the same ordering reason as the click handler above.
  window.addEventListener('keydown', function (e) {
    if (e.key !== 'Enter' && e.key !== ' ' && e.key !== 'Spacebar') { return; }
    var el = e.target;
    if (!el || !el.classList || !el.classList.contains('help-dot')) { return; }
    e.preventDefault();
    e.stopPropagation();
    var key = el.getAttribute('data-help');
    if (!key) { return; }
    if (el === anchor) { close(); return; }
    loadRegistry().then(function () { open(el, key); });
  }, true);

  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && anchor) {
      var el = anchor;
      close();
      if (el && el.focus) { el.focus(); }
    }
  });

  // Reposition or dismiss when the page moves underneath the popover.
  window.addEventListener('scroll', function () {
    if (!anchor) { return; }
    if (isMobile()) { return; }                  // sheet is fixed to the viewport
    close();
  }, { passive: true });

  window.addEventListener('resize', function () {
    if (anchor) { close(); }
  });
})();
