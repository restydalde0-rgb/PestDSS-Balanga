/*
 * predict_weather.js
 * ------------------
 * Weather Data Source behaviour for the Predict page.
 *
 * WHAT THIS DOES
 *   Switches between the three ways of filling the five environmental inputs
 *   (Manual / Current Weather online / Historical Monthly Reference), calls
 *   GET /api/weather for the two assisted modes, writes the returned numbers
 *   into the ORDINARY, still-editable form fields, and carries the provenance
 *   through in hidden inputs.
 *
 * WHAT THIS DOES NOT DO
 *   It does not predict anything and it does not change how the form is
 *   submitted. The user still presses Generate Prediction, and the server
 *   still reads the same five fields it always did. A network failure only
 *   means the fields stay empty for manual typing — a prediction is never
 *   blocked by the network.
 *
 * Contains no Jinja: the project convention keeps executable script regions
 * free of template syntax so editor validation stays clean.
 */
(function () {
  'use strict';

  var panel = document.getElementById('weatherSourcePanel');
  if (!panel) return;                       // not the Predict page

  // ── Elements ───────────────────────────────────────────────────────────────
  var radios          = panel.querySelectorAll('input[name="weather_mode"]');
  var currentPanel    = document.getElementById('wsrcCurrentPanel');
  var historicalPanel = document.getElementById('wsrcHistoricalPanel');
  var statusBox       = document.getElementById('wsrcStatus');
  var dateInput       = document.getElementById('weatherDate');
  var yearSelect      = document.getElementById('weatherYear');
  var currentBtn      = document.getElementById('wsrcCurrentBtn');
  var historicalBtn   = document.getElementById('wsrcHistoricalBtn');
  var monthSelect     = document.getElementById('monthSelect');
  var barangaySelect  = document.querySelector('[name="barangay"]');

  var rainfallLabel   = document.getElementById('rainfallLabel');
  var rainfallHelp    = document.getElementById('rainfallHelp');
  var partialNote     = document.getElementById('rainfallPartialNote');

  // The five editable fields a provider may pre-fill.
  var VALUE_IDS = ['temp', 'tempmax', 'tempmin', 'humidity', 'rainfall'];

  // Hidden provenance inputs, keyed by the meta field they carry.
  var META_INPUTS = {
    weather_retrieved_at:      document.getElementById('wmRetrievedAt'),
    weather_reference_date:    document.getElementById('wmReferenceDate'),
    weather_reference_year:    document.getElementById('wmReferenceYear'),
    weather_reference_month:   document.getElementById('wmReferenceMonth'),
    rainfall_aggregation_type: document.getElementById('wmRainAgg'),
    rainfall_period_start:     document.getElementById('wmRainStart'),
    rainfall_period_end:       document.getElementById('wmRainEnd'),
    rainfall_is_partial:       document.getElementById('wmRainPartial')
  };
  var snapshotInput = document.getElementById('wmSnapshot');

  // ── Small helpers ──────────────────────────────────────────────────────────
  function t(key, fallback) {
    var s = (typeof getI18n === 'function') ? getI18n(key) : '';
    return s || fallback;
  }

  function selectedMode() {
    for (var i = 0; i < radios.length; i++) {
      if (radios[i].checked) return radios[i].value;
    }
    return 'manual';
  }

  function field(id) { return document.getElementById(id); }

  function showStatus(kind, message) {
    if (!statusBox) return;
    var icon = (kind === 'error' || kind === 'warn') ? 'bi-exclamation-triangle-fill'
             : kind === 'busy'  ? 'bi-hourglass-split'
             : kind === 'info'  ? 'bi-info-circle-fill'
             :                    'bi-check-circle-fill';
    // "warn" is a blocked-action notice rather than a failure, so it gets the
    // boxed alert treatment: it must stay readable next to the controls it is
    // talking about instead of reading as one more line of muted help text.
    var tone = kind === 'warn'  ? 'alert alert-warning py-2 px-2 mb-0'
             : kind === 'error' ? 'text-danger'
             : kind === 'busy'  ? 'text-muted'
             : kind === 'info'  ? 'text-primary'
             :                    'text-success';
    statusBox.className = 'mt-2 small ' + tone;
    statusBox.innerHTML = '<i class="bi ' + icon + ' me-1"></i>' + message;
  }

  function clearStatus() {
    if (!statusBox) return;
    statusBox.className = 'mt-2 small d-none';
    statusBox.innerHTML = '';
  }

  function setMetaInputs(meta) {
    Object.keys(META_INPUTS).forEach(function (key) {
      var el = META_INPUTS[key];
      if (!el) return;
      var v = meta ? meta[key] : null;
      el.value = (v === null || v === undefined) ? '' : String(v);
    });
  }

  function clearProvenance() {
    setMetaInputs(null);
    if (snapshotInput) snapshotInput.value = '';
  }

  // ── Rainfall labelling ─────────────────────────────────────────────────────
  // Rainfall is a MONTHLY total for the model. When Current mode pre-fills a
  // month-to-date sum the label says so explicitly, so nobody mistakes a
  // part-month figure for a full one.
  function setRainfallLabel(mode, isPartial) {
    if (!rainfallLabel) return;
    var mtd = (mode === 'current' && isPartial);
    var key = mtd ? 'predict-label-rainfall-mtd' : 'predict-label-rainfall';
    var fallback = mtd
      ? 'Rainfall from the 1st of the month to the selected date (mm)'
      : 'Rainfall (mm)';
    rainfallLabel.setAttribute('data-i18n', key);
    rainfallLabel.innerHTML = t(key, fallback);

    if (partialNote) partialNote.classList.toggle('d-none', !mtd);
    if (rainfallHelp) rainfallHelp.classList.toggle('d-none', mtd);
  }

  // ── Month ⇆ Date synchronisation (Current Weather) ─────────────────────────
  // The MONTH selector is the primary control. In Current mode the weather Date
  // is derived from the selected month so the prediction month and the retrieved
  // weather month can never drift — while every field stays manually editable.
  function todayParts() {
    var d = new Date();
    return { y: d.getFullYear(), m: d.getMonth() + 1, d: d.getDate() };
  }
  function daysInMonth(year, month) {           // month is 1-12
    return new Date(year, month, 0).getDate();
  }
  function isoOf(y, m, d) {
    return y + '-' + ('0' + m).slice(-2) + '-' + ('0' + d).slice(-2);
  }
  // Today's day within the selected month of the CURRENT year, clamped to that
  // month's last valid day. Returns null for a month later than the current one
  // (no online data exists yet — the caller shows guidance instead of fetching).
  // NOTE: the locals here are deliberately NOT called `t` — that name belongs to
  // the i18n helper above, and shadowing it breaks every message in this scope.
  function dateForSelectedMonth(month) {
    var now = todayParts();
    if (!month || month > now.m) return null;
    return isoOf(now.y, month, Math.min(now.d, daysInMonth(now.y, month)));
  }

  // A month later than the current one has no online weather yet.
  function isFutureMonth(month) {
    return !!month && month > todayParts().m;
  }

  // Fetch Current weather for whatever date is in the picker (used by the button,
  // by a Month change, and after the user hand-picks a historical date).
  function fetchCurrent() {
    var d = dateInput ? dateInput.value : '';
    if (!d) {
      // Pressing Get Weather while a future month is selected must repeat the
      // real reason, not the generic "choose a date" line.
      if (monthSelect && isFutureMonth(parseInt(monthSelect.value, 10))) {
        showFutureMonthWarning();
      } else {
        showStatus('error', t('predict-wsrc-need-date', 'Please choose a date first.'));
      }
      return;
    }
    // The date drives the Month, on every fetch path. Without this, pressing Get
    // Weather while a future month is selected would load a different month's
    // weather than the one being predicted for.
    var parts = d.split('-');
    if (monthSelect && parts.length === 3) {
      monthSelect.value = String(parseInt(parts[1], 10));
    }
    var url = '/api/weather?mode=current&date=' + encodeURIComponent(d);
    if (barangaySelect && barangaySelect.value) {
      url += '&barangay=' + encodeURIComponent(barangaySelect.value);
    }
    request(url, 'current', currentBtn);
  }

  // A future month is selected: no fetch, no silent substitution of another
  // month's data, and nothing left over from the previously selected month —
  // the stale "Weather loaded" line and its provenance both go, replaced by one
  // visible warning. The date picker and Get Weather stay enabled so the user
  // can pick a valid past date (which auto-fetches) or type values by hand.
  function showFutureMonthWarning() {
    clearProvenance();                   // nothing fetched ⇒ claim no source
    setRainfallLabel('manual', false);   // drop any month-to-date wording
    if (dateInput) dateInput.value = '';  // the old date belongs to another month
    showStatus('warn', t('predict-wsrc-future-month',
      'Online weather is only available up to today. Select a valid past date '
      + 'using the calendar, or enter the weather values manually.'));
  }

  // Drive the Current-mode date from the selected month, then auto-fetch.
  function syncCurrentToMonth() {
    if (!monthSelect) { fetchCurrent(); return; }
    var now = todayParts();
    var m = parseInt(monthSelect.value, 10);
    if (!m) { monthSelect.value = String(now.m); m = now.m; } // default to current month
    if (isFutureMonth(m)) { showFutureMonthWarning(); return; }
    var iso = dateForSelectedMonth(m);
    if (iso && dateInput) { dateInput.value = iso; }         // programmatic → no change event
    fetchCurrent();
  }

  // ── Mode switching ─────────────────────────────────────────────────────────
  function applyMode(mode, keepStatus) {
    if (currentPanel)    currentPanel.classList.toggle('d-none', mode !== 'current');
    if (historicalPanel) historicalPanel.classList.toggle('d-none', mode !== 'historical');
    if (mode === 'manual') {
      // Manual claims no provenance, so drop anything a previous fetch left.
      clearProvenance();
      setRainfallLabel('manual', false);
    }
    if (!keepStatus) clearStatus();
  }

  for (var i = 0; i < radios.length; i++) {
    radios[i].addEventListener('change', function () {
      applyMode(this.value);
      // Selecting Current Weather immediately syncs the date to the chosen month
      // and fetches (or, for a future month, explains the limit).
      if (this.value === 'current') syncCurrentToMonth();
    });
  }

  // Month is the primary control: changing it while Current Weather is active
  // re-derives the date and refetches for the newly selected month.
  if (monthSelect) {
    monthSelect.addEventListener('change', function () {
      if (selectedMode() === 'current') syncCurrentToMonth();
    });
  }

  // Keep the weather date and the prediction month coherent: hand-picking a date
  // sets the Month the prediction is made for, and — in Current mode — auto-fetches
  // that date (this is how a future-month selection is satisfied: the user picks a
  // valid past date and the weather loads). Programmatic date changes in
  // syncCurrentToMonth do not dispatch 'change', so there is no double fetch.
  if (dateInput && monthSelect) {
    dateInput.addEventListener('change', function () {
      var parts = (this.value || '').split('-');
      if (parts.length === 3) monthSelect.value = String(parseInt(parts[1], 10));
      if (selectedMode() === 'current') fetchCurrent();
    });
  }

  // ── Applying a successful retrieval ────────────────────────────────────────
  function applyPayload(payload, mode) {
    var values = payload.values || {};
    var meta   = payload.meta   || {};
    var blanks = [];

    VALUE_IDS.forEach(function (id) {
      var el = field(id);
      if (!el) return;
      var v = values[id];
      if (v === null || v === undefined) {
        // Never estimate: an unavailable value is left blank for the user.
        el.value = '';
        blanks.push(id);
      } else {
        el.value = v;
      }
    });

    setMetaInputs(meta);
    // The snapshot is what the provider returned. The server re-derives the
    // "was it edited?" flag by diffing the submitted values against it.
    if (snapshotInput) snapshotInput.value = JSON.stringify(values);

    setRainfallLabel(mode, meta.rainfall_is_partial === 1);

    if (mode === 'historical' && monthSelect && meta.weather_reference_month) {
      monthSelect.value = String(meta.weather_reference_month);
    }

    var label = meta.reference_label || '';
    if (blanks.indexOf('rainfall') !== -1) {
      showStatus('error', t('predict-wsrc-no-rain',
        'Weather loaded, but daily rainfall was incomplete — please enter the monthly rainfall total manually.'));
    } else {
      showStatus('ok', t('predict-wsrc-loaded', 'Weather loaded') +
        (label ? ' — ' + label : '') + '.');
    }
  }

  // ── Failure → fall back to Manual, never block the prediction ──────────────
  function fallBackToManual(message) {
    var manualRadio = document.getElementById('wsrcManual');
    if (manualRadio) {
      manualRadio.checked = true;
      applyMode('manual', true);
    }
    showStatus('error', message || t('predict-wsrc-failed',
      'Unable to retrieve weather data. Please enter the values manually.'));
  }

  // ── Retrieval ──────────────────────────────────────────────────────────────
  function request(url, mode, button) {
    if (button) button.disabled = true;
    showStatus('busy', t('predict-wsrc-loading', 'Retrieving weather…'));

    fetch(url, { headers: { 'Accept': 'application/json' } })
      .then(function (res) { return res.json(); })
      .then(function (payload) {
        if (payload && payload.ok) {
          applyPayload(payload, mode);
        } else {
          fallBackToManual((payload && payload.error) || null);
        }
      })
      .catch(function () { fallBackToManual(null); })
      .then(function () { if (button) button.disabled = false; });
  }

  if (currentBtn) {
    currentBtn.addEventListener('click', function () { fetchCurrent(); });
  }

  if (historicalBtn) {
    historicalBtn.addEventListener('click', function () {
      var y = yearSelect  ? yearSelect.value  : '';
      var m = monthSelect ? monthSelect.value : '';
      if (!y || !m) {
        showStatus('error', t('predict-wsrc-need-year-month',
          'Please choose both a Month (above) and a Reference Year.'));
        return;
      }
      var url = '/api/weather?mode=historical&year=' + encodeURIComponent(y) +
                '&month=' + encodeURIComponent(m);
      if (barangaySelect && barangaySelect.value) {
        url += '&barangay=' + encodeURIComponent(barangaySelect.value);
      }
      request(url, 'historical', historicalBtn);
    });
  }

  // ── Initial state ──────────────────────────────────────────────────────────
  // Default the date picker to today and stop future dates being chosen.
  if (dateInput) {
    var today = new Date();
    var iso = today.getFullYear() + '-' +
              ('0' + (today.getMonth() + 1)).slice(-2) + '-' +
              ('0' + today.getDate()).slice(-2);
    dateInput.max = iso;
    if (!dateInput.value) dateInput.value = iso;
  }

  // Restore the panel that matches the mode re-rendered after a POST.
  var initialMode = selectedMode();
  applyMode(initialMode, true);
  if (initialMode === 'current' && META_INPUTS.rainfall_is_partial) {
    setRainfallLabel('current', META_INPUTS.rainfall_is_partial.value === '1');
  }
  if (initialMode === 'current' && META_INPUTS.weather_reference_date &&
      META_INPUTS.weather_reference_date.value && dateInput) {
    dateInput.value = META_INPUTS.weather_reference_date.value;
  }
})();
