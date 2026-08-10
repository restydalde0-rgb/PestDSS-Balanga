/*
 * predict_review.js
 * -----------------
 * Prediction Review — the confirmation modal on the Predict page.
 *
 * WHAT THIS DOES
 *   Intercepts the first submit of #predictForm, summarises the request from the
 *   values ALREADY in the form, and shows them for confirmation. Pressing
 *   Generate Prediction in the modal hands the same, untouched form back to the
 *   browser, which posts exactly what it would have posted without this file.
 *
 * WHAT THIS DOES NOT DO
 *   It never writes to a form field, never calls an API, never predicts, and
 *   never blocks a prediction. The out-of-range notice is informational only —
 *   the confirm button is never disabled. If this script fails to load or the
 *   data island is missing, the page submits exactly as it did before.
 *
 * WHERE THE FACTS COME FROM (no rule is redefined here)
 *   required fields  → the browser's own validation. A `submit` event only fires
 *                      after it passes, so "all required fields completed" is a
 *                      fact at the moment this runs, not a re-implemented check.
 *   season           → wet_months from feature_engineering.WET_SEASON_START/END
 *   training ranges  → ood_check / models/training_ranges.json (same artifact,
 *                      labels and units as the post-prediction warning)
 *   weather source   → the mode radios + hidden provenance inputs that
 *                      predict_weather.js already maintains
 *
 * Contains no Jinja: the project convention keeps executable script regions
 * free of template syntax so editor validation stays clean.
 */
(function () {
  'use strict';

  var form = document.getElementById('predictForm');
  var modalEl = document.getElementById('predictReviewModal');
  var confirmBtn = document.getElementById('reviewConfirmBtn');
  if (!form || !modalEl || !confirmBtn) return;        // not the Predict page
  if (!window.bootstrap || !bootstrap.Modal) return;   // never block submitting

  var MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July',
    'August', 'September', 'October', 'November', 'December'];

  // ── Display-only metadata island (fails soft) ───────────────────────────────
  var META = { wet_months: [], ranges: {} };
  try {
    var island = document.getElementById('predict-review-data');
    if (island) {
      var parsed = JSON.parse(island.textContent);
      META.wet_months = parsed.wet_months || [];
      META.ranges = parsed.ranges || {};
    }
  } catch (e) {
    if (window.console) { console.warn('Prediction review metadata unavailable:', e); }
  }

  // ── Helpers ────────────────────────────────────────────────────────────────
  function t(key, fallback) {
    var s = (typeof getI18n === 'function') ? getI18n(key) : '';
    return s || fallback;
  }
  function $(id) { return document.getElementById(id); }
  function slot(name) { return modalEl.querySelector('[data-review="' + name + '"]'); }
  function esc(v) {
    return String(v === null || v === undefined ? '' : v)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }
  function val(el) { return el && el.value !== undefined ? String(el.value).trim() : ''; }

  // Selected option's visible text (crop / barangay / growth stage carry their
  // label in the option, which is what a reviewer expects to see).
  function selectedText(el) {
    if (!el || el.selectedIndex < 0) return '';
    var opt = el.options[el.selectedIndex];
    return opt ? opt.textContent.trim() : '';
  }
  function setText(name, text) {
    var el = slot(name);
    if (el) el.textContent = text || '—';
  }
  function num(v) {
    var n = parseFloat(v);
    return isNaN(n) ? null : n;
  }
  // "2026-08-26" → "August 26, 2026" (kept local: no date library on this page).
  function prettyDate(iso) {
    var p = String(iso || '').split('-');
    if (p.length !== 3) return '';
    var m = parseInt(p[1], 10);
    var d = parseInt(p[2], 10);
    var y = parseInt(p[0], 10);
    if (!m || !d || !y || m < 1 || m > 12) return '';
    return MONTHS[m - 1] + ' ' + d + ', ' + y;
  }

  // ── Field readers (READ ONLY — nothing here assigns to a form field) ────────
  function readMode() {
    var checked = form.querySelector('input[name="weather_mode"]:checked');
    return checked ? checked.value : 'manual';
  }

  function weatherSourceLabel(mode) {
    if (mode === 'current') {
      return t('review-wsrc-current', 'Current Weather (Visual Crossing)');
    }
    if (mode === 'historical') {
      return t('review-wsrc-historical', 'Historical Monthly Reference');
    }
    return t('review-wsrc-manual', 'Manual Input');
  }

  // Effective date of the weather actually in the fields, from the provenance
  // predict_weather.js recorded. Manual entry has no date by definition.
  function weatherDateLabel(mode) {
    if (mode === 'current') {
      var iso = val($('wmReferenceDate')) || val($('weatherDate'));
      return prettyDate(iso) || '—';
    }
    if (mode === 'historical') {
      var y = val($('wmReferenceYear'));
      var m = parseInt(val($('wmReferenceMonth')), 10);
      if (y && m >= 1 && m <= 12) return MONTHS[m - 1] + ' ' + y;
      return y || '—';
    }
    return t('review-wdate-manual', 'Manual Input — no source date');
  }

  // ── Sections ───────────────────────────────────────────────────────────────
  function renderEnvironment() {
    var box = slot('env');
    if (!box) return;
    var items = [
      ['review-env-temp', 'Temperature', val($('temp')), '°C'],
      ['review-env-humidity', 'Humidity', val($('humidity')), '%'],
      ['review-env-rainfall', 'Rainfall', val($('rainfall')), ' mm'],
      ['review-env-tempmax', 'Max Temp', val($('tempmax')), '°C'],
      ['review-env-tempmin', 'Min Temp', val($('tempmin')), '°C']
    ];
    box.innerHTML = items.map(function (it) {
      var value = it[2] === '' ? '—' : esc(it[2]) + it[3];
      return '<span class="review-chip"><span class="rc-lbl">' + esc(t(it[0], it[1]))
        + '</span><span class="rc-val">' + value + '</span></span>';
    }).join('');

    var partial = slot('partial');
    if (partial) {
      var isPartial = val($('wmRainPartial'));
      var on = (readMode() === 'current')
        && isPartial !== '' && isPartial !== '0' && isPartial.toLowerCase() !== 'false';
      partial.classList.toggle('d-none', !on);
    }
  }

  // Same comparison ood_check.check_inputs makes server-side, against the same
  // ranges — run here only so the user sees it BEFORE submitting. Month is
  // skipped exactly as it is there.
  function outOfRange(crop) {
    var ranges = META.ranges[crop];
    if (!ranges) return null;                 // unknown crop → make no claim
    var flagged = [];
    Object.keys(ranges).forEach(function (feat) {
      var input = $(feat);
      if (!input) return;
      var v = num(input.value);
      if (v === null) return;
      var spec = ranges[feat];
      if (v < spec.min || v > spec.max) {
        flagged.push({ label: spec.label, value: v, min: spec.min, max: spec.max,
          unit: spec.unit });
      }
    });
    return flagged;
  }

  function renderStatus(crop) {
    var list = slot('status');
    if (!list) return;
    var rows = [];

    // The submit event fired, so native validation has already passed.
    rows.push('<li class="ok"><i class="bi bi-check-circle-fill"></i><span>'
      + esc(t('review-ok-fields', 'All required fields completed')) + '</span></li>');

    var flagged = outOfRange(crop);
    if (flagged === null) {
      // No envelope recorded for this crop — say nothing rather than guess.
    } else if (!flagged.length) {
      rows.push('<li class="ok"><i class="bi bi-check-circle-fill"></i><span>'
        + esc(t('review-ok-ranges',
          'Environmental values are within the expected training ranges'))
        + '</span></li>');
    } else {
      var detail = flagged.map(function (f) {
        return esc(f.label) + ' (' + esc(f.value) + esc(f.unit) + '; '
          + esc(t('review-warn-trained', 'trained range')) + ' '
          + esc(f.min) + '–' + esc(f.max) + esc(f.unit) + ')';
      }).join('; ');
      rows.push('<li class="warn"><i class="bi bi-exclamation-triangle-fill"></i><span>'
        + esc(t('review-warn-ranges',
          'One or more values are outside the training range. Prediction confidence may be reduced.'))
        + ' <span class="rs-detail">' + detail + '</span></span></li>');
    }
    list.innerHTML = rows.join('');
  }

  function populate() {
    var cropEl = $('cropType');
    var crop = val(cropEl);
    var monthEl = $('monthSelect');
    var month = parseInt(val(monthEl), 10);

    setText('crop', selectedText(cropEl));
    setText('barangay', selectedText(form.querySelector('[name="barangay"]')));
    setText('month', selectedText(monthEl));
    setText('stage', selectedText($('growthStage')));

    var wet = META.wet_months.indexOf(month) >= 0;
    setText('season', month
      ? (wet ? t('review-season-wet', 'Wet Season')
             : t('review-season-dry', 'Dry Season'))
      : '—');

    var mode = readMode();
    setText('wsrc', weatherSourceLabel(mode));
    setText('wdate', weatherDateLabel(mode));

    renderEnvironment();
    renderStatus(crop);
  }

  // ── Submit interception ────────────────────────────────────────────────────
  var modal = new bootstrap.Modal(modalEl);

  form.addEventListener('submit', function (ev) {
    if (form.dataset.reviewConfirmed === '1') return;   // confirmed — let it post
    ev.preventDefault();
    try {
      populate();
    } catch (e) {
      // A rendering fault must never trap the user: submit as before.
      if (window.console) { console.error('Prediction review failed to render:', e); }
      form.dataset.reviewConfirmed = '1';
      form.submit();
      return;
    }
    modal.show();
  });

  confirmBtn.addEventListener('click', function () {
    form.dataset.reviewConfirmed = '1';
    modal.hide();
    // Native submit: does not re-fire the listener above, and posts the form
    // exactly as it stands — no value was touched by this module.
    form.submit();
  });

  // "Back to Edit" leaves the flag untouched (it is only ever set on confirm),
  // so the next submit is reviewed again against the values as they then stand.
})();
