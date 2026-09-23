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

  var historicalPanel = document.getElementById('wsrcHistoricalPanel');
  var statusBox       = document.getElementById('wsrcStatus');

  var yearSelect      = document.getElementById('weatherYear');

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
  // Rainfall is a MONTHLY total for the model. The month-to-date wording existed
  // for one source only -- the online Current Weather option, which pre-filled a
  // part-month sum -- and went with it. Historical Reference always loads a full
  // month, and a typed value is whatever the user says it is, so the label has
  // one form again. The 'predict-label-rainfall-mtd' string and the partial-sum
  // note stay in the codebase: predictions saved before the removal still carry
  // rainfall_is_partial, and the result and History pages still render it.
  function setRainfallLabel() {
    if (!rainfallLabel) return;
    rainfallLabel.setAttribute('data-i18n', 'predict-label-rainfall');
    rainfallLabel.innerHTML = t('predict-label-rainfall', 'Rainfall (mm)');
    if (partialNote) partialNote.classList.add('d-none');
    if (rainfallHelp) rainfallHelp.classList.remove('d-none');
  }

  // ── Mode switching ─────────────────────────────────────────────────────────
  // Two sources now: type the values, or load a validated historical month. The
  // online Current Weather option is gone, and with it the month⇆date sync, the
  // fetch-on-month-change and the future-month guidance that only that option
  // needed. The prediction Month is once again just the prediction Month.
  function applyMode(mode, keepStatus) {
    if (historicalPanel) historicalPanel.classList.toggle('d-none', mode !== 'historical');
    if (mode === 'manual') {
      // Manual claims no provenance, so drop anything a previous fetch left.
      clearProvenance();
      setRainfallLabel();
    }
    if (!keepStatus) clearStatus();
  }

  for (var i = 0; i < radios.length; i++) {
    radios[i].addEventListener('change', function () { applyMode(this.value); });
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

    setRainfallLabel();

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
  // Restore the panel that matches the mode re-rendered after a POST.
  applyMode(selectedMode(), true);
})();
