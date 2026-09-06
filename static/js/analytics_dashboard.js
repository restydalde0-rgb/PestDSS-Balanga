/* PestDSS Balanga — Interactive Analytics Decision-Support engine.
 *
 * Pure client-side. Reads JSON data islands embedded by analytics.html and
 * recomputes every HISTORICAL chart/insight from the FILTERED records (never
 * fabricates anything). The "Machine Learning Outlook" calls the existing,
 * read-only /api/predict endpoint — it does NOT retrain or modify any model.
 * The GIS map renders official boundary GeoJSON + flood overlays and colours
 * barangays only from GENUINE logged prediction history.
 */
(function () {
  'use strict';

  // ── Data islands ────────────────────────────────────────────────────────────
  function readJSON(id, fallback) {
    var el = document.getElementById(id);
    if (!el) return fallback;
    try { return JSON.parse(el.textContent); } catch (e) { return fallback; }
  }
  var RECORDS  = readJSON('records-data', []);
  var BGYHIST  = readJSON('barangay-history-data', {});
  var GIS      = readJSON('gis-config', {});
  // Central Crop → Outbreak Type → Specific taxonomy (single source for the cascade).
  var TAXONOMY = readJSON('taxonomy-data', {});

  // Flat name → 'Pest' | 'Disease' lookup, derived once from the central taxonomy
  // so every chart/insight can label a class and the Outbreak-Type filter works.
  var PEST_TYPE = (function () {
    var map = {};
    Object.keys(TAXONOMY).forEach(function (crop) {
      ['Pest', 'Disease'].forEach(function (cat) {
        (TAXONOMY[crop][cat] || []).forEach(function (n) { map[n] = cat; });
      });
    });
    return map;
  })();
  function outbreakTypeOf(pest) { return PEST_TYPE[pest] || 'Pest'; }
  // The set of specific outbreaks valid for a (crop, outbreakType) selection.
  function outbreaksFor(crop, otype) {
    var crops = (crop && crop !== 'All') ? [crop] : Object.keys(TAXONOMY);
    var cats  = (otype && otype !== 'All') ? [otype] : ['Pest', 'Disease'];
    var out = [];
    crops.forEach(function (c) {
      if (!TAXONOMY[c]) return;
      cats.forEach(function (cat) { (TAXONOMY[c][cat] || []).forEach(function (n) {
        if (out.indexOf(n) === -1) out.push(n);
      }); });
    });
    return out;
  }

  var MONTHS = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
  var MONTHS_FULL = ['January','February','March','April','May','June','July',
                     'August','September','October','November','December'];
  /* Shown on every projection panel (approved package, trend, seasonal) so the
   * status of these numbers travels with them. Plain text only: it is written
   * into a title="..." attribute, so it must never contain a double quote. */
  var DEMO_TIP = 'This forecast is for evaluation and demonstration, ' +
                 'not operational deployment.';

  var SEV_LABEL = ['Low','Moderate','High'];
  var SEV_COLOR = { Low: '#198754', Moderate: '#ffc107', High: '#dc3545', '—': '#adb5bd' };
  var PALETTE = ['#198754','#0d6efd','#fd7e14','#dc3545','#6610f2','#0dcaf0','#20c997','#6c757d','#d63384'];
  var $ = function (id) { return document.getElementById(id); };

  var charts = {};   // live Chart.js instances, destroyed before re-render

  // ── Helpers ─────────────────────────────────────────────────────────────────
  function uniqueSorted(arr) {
    return Array.from(new Set(arr)).filter(function (v) { return v != null && v !== '—'; }).sort();
  }
  function mean(nums) {
    var v = nums.filter(function (n) { return typeof n === 'number' && !isNaN(n); });
    if (!v.length) return null;
    return v.reduce(function (a, b) { return a + b; }, 0) / v.length;
  }
  function mode(arr) {
    var c = {}, best = null, bestN = -1;
    arr.forEach(function (x) {
      if (x == null || x === '—') return;
      c[x] = (c[x] || 0) + 1;
      if (c[x] > bestN) { bestN = c[x]; best = x; }
    });
    return best;
  }
  function sevLabelFromAvg(avg) {
    if (avg == null) return '—';
    return SEV_LABEL[Math.round(avg)] || '—';
  }
  function fmt(n, d) { return (n == null) ? '—' : Number(n).toFixed(d == null ? 1 : d); }

  // ── Filter state ────────────────────────────────────────────────────────────
  // Season is DERIVED from Month (Jun–Nov = Wet, Dec–May = Dry); there is no
  // separate Season control (Section 1). When Month = All, season = All so both
  // seasons are naturally included — no functionality lost.
  function seasonForMonth(monthVal) {
    if (monthVal === 'All') return 'All';
    var m = parseInt(monthVal, 10);
    return (m >= 6 && m <= 11) ? 'Wet' : 'Dry';
  }
  function currentFilters() {
    var month = $('f-month').value;
    return {
      crop:     $('f-crop').value,
      otype:    $('f-otype') ? $('f-otype').value : 'All',
      barangay: $('f-barangay').value,
      month:    month,
      season:   seasonForMonth(month),
      year:     $('f-year').value,
      pest:     $('f-pest').value
    };
  }
  // Barangay is NOT a dimension of the historical modelling records (records are
  // not geo-tagged), so it filters the MAP / prediction history only — never the
  // synthetic charts. Honest by design; surfaced in the UI note.
  function filterRecords(f) {
    return RECORDS.filter(function (r) {
      if (f.crop   !== 'All' && r.crop !== f.crop) return false;
      if (f.otype  && f.otype !== 'All' && outbreakTypeOf(r.pest) !== f.otype) return false;
      if (f.season !== 'All' && r.season !== f.season) return false;
      if (f.month  !== 'All' && String(r.month) !== f.month) return false;
      if (f.year   !== 'All' && String(r.year) !== f.year) return false;
      if (f.pest   !== 'All' && r.pest !== f.pest) return false;
      return true;
    });
  }

  // ── Populate filter dropdowns ───────────────────────────────────────────────
  function fillSelect(sel, values, allLabel) {
    sel.innerHTML = '';
    var o = document.createElement('option'); o.value = 'All'; o.textContent = allLabel; sel.appendChild(o);
    values.forEach(function (v) {
      var op = document.createElement('option');
      op.value = v.value; op.textContent = v.label;
      sel.appendChild(op);
    });
  }
  function buildFilterOptions() {
    fillSelect($('f-crop'), uniqueSorted(RECORDS.map(function (r) { return r.crop; }))
      .map(function (c) { return { value: c, label: c }; }), 'All Crops');
    fillSelect($('f-barangay'), (GIS.barangays || [])
      .map(function (b) { return { value: b, label: b }; }), 'All Barangays');
    fillSelect($('f-month'), MONTHS.map(function (m, i) { return { value: String(i + 1), label: MONTHS_FULL[i] }; }), 'All Months');
    fillSelect($('f-year'), uniqueSorted(RECORDS.map(function (r) { return r.year; }))
      .map(function (y) { return { value: String(y), label: String(y) }; }), 'All Years');
    // Crop → Outbreak Type → Specific Outbreak cascade (from the central taxonomy).
    rebuildOutbreakCascade(true);
    // Compare-mode month pickers
    [['cmp-a', 7], ['cmp-b', 10]].forEach(function (pair) {
      var sel = $(pair[0]); sel.innerHTML = '';
      MONTHS_FULL.forEach(function (m, i) {
        var op = document.createElement('option'); op.value = String(i + 1); op.textContent = m;
        if (i + 1 === pair[1]) op.selected = true; sel.appendChild(op);
      });
    });
  }

  // Rebuild the Outbreak-Type and Specific-Outbreak dropdowns from the central
  // taxonomy whenever Crop (or Outbreak Type) changes, so only VALID combinations
  // are ever offered (invalid pairs like Rice + a mango disease can never appear).
  // ``resetDown`` forces the dependent selects back to "All" (used on crop change).
  function rebuildOutbreakCascade(resetDown) {
    var crop  = $('f-crop') ? $('f-crop').value : 'All';
    var otSel = $('f-otype'), pSel = $('f-pest');
    if (!otSel || !pSel) return;
    var prevOt = resetDown ? 'All' : otSel.value;
    var prevP  = resetDown ? 'All' : pSel.value;

    // Outbreak Type options: only the types that exist for the chosen crop.
    var types = [];
    var crops = (crop && crop !== 'All') ? [crop] : Object.keys(TAXONOMY);
    ['Pest', 'Disease'].forEach(function (cat) {
      if (crops.some(function (c) { return TAXONOMY[c] && (TAXONOMY[c][cat] || []).length; })) types.push(cat);
    });
    fillSelect(otSel, types.map(function (t) { return { value: t, label: t }; }), 'All Types');
    otSel.value = (types.indexOf(prevOt) !== -1) ? prevOt : 'All';

    // Specific Outbreak options: valid classes for (crop, chosen type).
    var specifics = outbreaksFor(crop, otSel.value).sort();
    fillSelect(pSel, specifics.map(function (p) {
      return { value: p, label: p + ' · ' + outbreakTypeOf(p) };
    }), 'All Outbreaks');
    pSel.value = (specifics.indexOf(prevP) !== -1) ? prevP : 'All';
  }

  // ── Chart factory ───────────────────────────────────────────────────────────
  function makeChart(id, config) {
    if (!window.Chart) return;
    if (charts[id]) { charts[id].destroy(); }
    var el = $(id); if (!el) return;
    charts[id] = new Chart(el, config);
  }

  function renderPestFrequency(recs) {
    var pests = uniqueSorted(recs.map(function (r) { return r.pest; }));
    var counts = pests.map(function (p) { return recs.filter(function (r) { return r.pest === p; }).length; });
    var order = pests.map(function (p, i) { return [p, counts[i]]; }).sort(function (a, b) { return b[1] - a[1]; });
    makeChart('dynPestChart', {
      type: 'bar',
      data: { labels: order.map(function (o) { return o[0]; }),
        datasets: [{ label: 'Observations', data: order.map(function (o) { return o[1]; }),
          backgroundColor: order.map(function (_, i) { return PALETTE[i % PALETTE.length]; }), borderRadius: 5, maxBarThickness: 46 }] },
      options: { responsive: true, maintainAspectRatio: false, indexAxis: 'y',
        plugins: { legend: { display: false }, tooltip: { callbacks: { label: function (c) { return c.parsed.x + ' observations'; } } } },
        scales: { x: { beginAtZero: true, title: { display: true, text: 'Number of observations' } }, y: { grid: { display: false } } } }
    });
  }

  function renderMonthly(recs) {
    var counts = MONTHS.map(function (_, i) { return recs.filter(function (r) { return r.month === i + 1; }).length; });
    var maxI = counts.indexOf(Math.max.apply(null, counts));
    makeChart('dynMonthlyChart', {
      type: 'bar',
      data: { labels: MONTHS, datasets: [{ label: 'Observations', data: counts,
        backgroundColor: counts.map(function (_, i) { return i === maxI ? '#146c43' : '#4c9a78'; }), borderRadius: 5, maxBarThickness: 34 }] },
      options: { responsive: true, maintainAspectRatio: false,
        plugins: { legend: { display: false }, tooltip: { callbacks: { label: function (c) { return c.parsed.y + ' observations'; } } } },
        scales: { x: { grid: { display: false } }, y: { beginAtZero: true, title: { display: true, text: 'Observations' } } } }
    });
  }

  function renderYearly(recs) {
    var years = uniqueSorted(recs.map(function (r) { return r.year; }));
    var counts = years.map(function (y) { return recs.filter(function (r) { return r.year === y; }).length; });
    makeChart('dynYearlyChart', {
      type: 'line',
      data: { labels: years, datasets: [{ label: 'Observations', data: counts, borderColor: '#0d6efd',
        backgroundColor: 'rgba(13,110,253,.12)', borderWidth: 2.5, tension: .3, fill: true, pointRadius: 4 }] },
      options: { responsive: true, maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: { x: { grid: { display: false } }, y: { beginAtZero: true, title: { display: true, text: 'Observations per year' } } } }
    });
  }

  function renderWetDry(recs) {
    var wet = recs.filter(function (r) { return r.season === 'Wet'; });
    var dry = recs.filter(function (r) { return r.season === 'Dry'; });
    makeChart('dynWetDryChart', {
      type: 'bar',
      data: { labels: ['Wet (Jun–Nov)', 'Dry (Dec–May)'],
        datasets: [{ label: 'Observations', data: [wet.length, dry.length],
          backgroundColor: ['#0d6efd', '#fd7e14'], borderRadius: 6, maxBarThickness: 80 }] },
      options: { responsive: true, maintainAspectRatio: false,
        plugins: { legend: { display: false }, tooltip: { callbacks: { afterLabel: function (c) {
          var set = c.dataIndex === 0 ? wet : dry;
          return 'Avg severity: ' + sevLabelFromAvg(mean(set.map(function (r) { return r.severity; })));
        } } } },
        scales: { x: { grid: { display: false } }, y: { beginAtZero: true, title: { display: true, text: 'Observations' } } } }
    });
  }

  function renderHeatmap(recs) {
    var pests = uniqueSorted(recs.map(function (r) { return r.pest; }));
    var grid = {}, maxV = 0;
    pests.forEach(function (p) {
      grid[p] = MONTHS.map(function (_, i) {
        var n = recs.filter(function (r) { return r.pest === p && r.month === i + 1; }).length;
        if (n > maxV) maxV = n; return n;
      });
    });
    var html = '<table class="hm-table mb-0"><thead><tr><th class="text-start">Pest</th>';
    MONTHS.forEach(function (m) { html += '<th>' + m + '</th>'; });
    html += '<th class="text-end">Total</th></tr></thead><tbody>';
    if (!pests.length) {
      html += '<tr><td colspan="14" class="text-muted text-center py-3">No records match the current filters.</td></tr>';
    }
    pests.forEach(function (p) {
      var rowTotal = grid[p].reduce(function (a, b) { return a + b; }, 0);
      html += '<tr><td class="text-start fw-semibold pe-2">' + p + '</td>';
      grid[p].forEach(function (v, i) {
        if (v > 0) {
          var t = maxV ? Math.sqrt(v / maxV) : 0;
          var hue = Math.round(50 - 50 * t), light = Math.round(94 - 50 * t);
          var strong = t > 0.55 ? ' hm-strong' : '';
          html += '<td class="hm-cell' + strong + '" style="background:hsl(' + hue + ',88%,' + light + '%)" title="' +
            p + ' · ' + MONTHS_FULL[i] + ' · ' + v + ' obs">' + v + '</td>';
        } else {
          html += '<td class="hm-cell hm-zero" title="' + p + ' · ' + MONTHS_FULL[i] + ' · 0 obs">·</td>';
        }
      });
      html += '<td class="hm-cell hm-total text-end">' + rowTotal + '</td></tr>';
    });
    html += '</tbody></table>';
    var box = $('dynHeatmap'); if (box) box.innerHTML = html;
    var leg = $('dynHeatmapMax'); if (leg) leg.textContent = maxV + ' obs';
  }

  // ── Historical Outlook + Farmer Insights + Executive Summary ────────────────
  function plainRecommendation(crop, pest, sevLabel, season, avgHum) {
    var bits = [];
    if (sevLabel === 'High') bits.push('Records show frequent high-severity ' + pest + ' here — scout fields now and confirm against action thresholds before treating.');
    else if (sevLabel === 'Moderate') bits.push('Moderate ' + pest + ' pressure on record — scout weekly and prepare preventive measures.');
    else bits.push('Mostly low-severity records for ' + pest + ' — maintain routine weekly monitoring.');
    if (season === 'Wet') bits.push('Wet-season conditions favour faster pest build-up; increase monitoring frequency.');
    if (avgHum != null && avgHum >= 85) bits.push('Average humidity is high (' + fmt(avgHum) + '%), which favours fungal/bacterial disease — improve canopy airflow.');
    return bits.join(' ');
  }

  function renderInsights(recs, f) {
    var domPest = mode(recs.map(function (r) { return r.pest; })) || '—';
    var avgSev  = mean(recs.map(function (r) { return r.severity; }));
    var sevLabel = sevLabelFromAvg(avgSev);
    var avgRain = mean(recs.map(function (r) { return r.rainfall; }));
    var avgHum  = mean(recs.map(function (r) { return r.humidity; }));
    var domStage = mode(recs.map(function (r) { return r.growth_stage; })) || '—';
    var seasonCtx = f.season !== 'All' ? f.season
      : (recs.filter(function (r) { return r.season === 'Wet'; }).length > recs.length / 2 ? 'Wet' : 'Dry');

    // Historical Outlook panel
    setText('ho-pest', domPest);
    setText('ho-sev', sevLabel);
    setText('ho-stage', domStage);
    setText('ho-rain', avgRain == null ? '—' : fmt(avgRain, 0) + ' mm');
    setText('ho-hum', avgHum == null ? '—' : fmt(avgHum) + '%');

    // Farmer Insights panel
    setText('fi-pest', domPest);
    setText('fi-sev', sevLabel);
    setText('fi-rain', avgRain == null ? '—' : fmt(avgRain, 0) + ' mm');
    setText('fi-hum', avgHum == null ? '—' : fmt(avgHum) + '%');
    setText('fi-stage', domStage);
    setText('fi-count', recs.length);
    setText('fi-rec', recs.length ? plainRecommendation(f.crop, domPest, sevLabel, seasonCtx, avgHum)
      : 'No records match the current filters — widen the selection to see decision-support guidance.');

    // Dynamic executive narrative
    var sel = [];
    if (f.crop !== 'All') sel.push(f.crop);
    if (f.otype && f.otype !== 'All') sel.push(f.otype + 's');
    if (f.month !== 'All') sel.push(MONTHS_FULL[parseInt(f.month, 10) - 1]);
    if (f.season !== 'All') sel.push(f.season + ' season');
    if (f.year !== 'All') sel.push(f.year);
    if (f.pest !== 'All') sel.push(f.pest);
    var scope = sel.length ? sel.join(', ') : 'all available records';
    var narrative;
    if (!recs.length) {
      narrative = 'No observations match the current selection (' + scope + '). Try widening the filters.';
    } else {
      var wetN = recs.filter(function (r) { return r.season === 'Wet'; }).length;
      var seasonTrend = wetN > recs.length / 2 ? 'concentrated in the wet season' : 'spread across the dry season';
      narrative = 'In the selected records (' + scope + ', ' + recs.length + ' observations), ' +
        '<strong>' + domPest + '</strong> was the most observed pest or disease, average severity was <strong>' +
        sevLabel + '</strong>, and activity was ' + seasonTrend +
        (avgHum != null ? ' with average humidity around <strong>' + fmt(avgHum) + '%</strong>.' : '.');
    }
    var nEl = $('exec-narrative'); if (nEl) nEl.innerHTML = narrative;
    setText('exec-count', recs.length);
    setText('exec-pest', domPest);
    setText('exec-sev', sevLabel);
    setText('exec-rain', avgRain == null ? '—' : fmt(avgRain, 0) + ' mm');
    setText('exec-hum', avgHum == null ? '—' : fmt(avgHum) + '%');
  }
  function setText(id, v) { var el = $(id); if (el) el.textContent = v; }

  // ── Machine Learning Outlook (existing models, read-only API) ───────────────
  function representativeConditions(recs) {
    return {
      month: parseInt(mode(recs.map(function (r) { return String(r.month); })) || '7', 10),
      temp: mean(recs.map(function (r) { return r.temp; })),
      tempmax: mean(recs.map(function (r) { return r.tempmax; })),
      tempmin: mean(recs.map(function (r) { return r.tempmin; })),
      humidity: mean(recs.map(function (r) { return r.humidity; })),
      rainfall: mean(recs.map(function (r) { return r.rainfall; })),
      growth_stage: mode(recs.map(function (r) { return r.growth_stage; }))
    };
  }
  function runMLOutlook(f) {
    // Models are per-crop and each was trained on its own dataset, so "All Crops"
    // has no single model to query. It is answered with an explicit prompt rather
    // than by silently substituting Rice.
    if (!f.crop || f.crop === 'All') {
      setHTML('ml-meta', 'Awaiting a crop selection.');
      setHTML('ml-body',
        '<div class="alert alert-light border mb-0">' +
          '<div class="fw-semibold mb-1"><i class="bi bi-signpost-split me-1"></i>Select a crop to view this analysis.</div>' +
          '<div class="small text-muted mb-2">The machine-learning outlook queries the crop\'s own ' +
            'trained model (Rice → Decision Tree; Mango / Eggplant → Random Forest). ' +
            'Each crop uses a different dataset, historical period, and model, so there is no ' +
            'combined all-crop prediction.</div>' +
          '<div class="d-flex flex-wrap gap-2">' +
            '<button type="button" class="btn btn-sm btn-outline-primary js-pick-crop" data-crop="Rice" data-scroll-to="#t-ml">View Rice</button>' +
            '<button type="button" class="btn btn-sm btn-outline-primary js-pick-crop" data-crop="Mango" data-scroll-to="#t-ml">View Mango</button>' +
            '<button type="button" class="btn btn-sm btn-outline-primary js-pick-crop" data-crop="Eggplant" data-scroll-to="#t-ml">View Eggplant</button>' +
          '</div>' +
        '</div>');
      return;
    }
    var crop = f.crop;
    var cropRecs = RECORDS.filter(function (r) { return r.crop === crop; });
    // Full filtered subset for THIS crop, honouring the Pest filter too — no
    // silent dropping of the Pest selection (Parts 2 & 10).
    var subFull = filterRecords({ crop: crop, otype: f.otype, season: f.season, month: f.month, year: f.year, pest: f.pest, barangay: 'All' });
    var pestActive = f.pest && f.pest !== 'All';

    // ── Impossible / empty combination (Part 10) ──────────────────────────────
    // An active Pest filter with zero records for this crop (e.g. Eggplant +
    // Fruit Fly, or a pest absent in the chosen Month/Year). Never silently
    // rebase to all records — explain why, then offer an EXPLICIT broaden.
    if (pestActive && !subFull.length) {
      var pestExistsForCrop = cropRecs.some(function (r) { return r.pest === f.pest; });
      var reason = pestExistsForCrop
        ? '<strong>' + f.pest + '</strong> has no observations for <strong>' + crop +
          '</strong> under the current Month/Year selection.'
        : '<strong>' + f.pest + '</strong> is not recorded for <strong>' + crop +
          '</strong> — it is not a ' + crop + ' pest or disease in this dataset.';
      setHTML('ml-meta', 'No compatible historical records for the selected filters.');
      setHTML('ml-body',
        '<div class="alert alert-warning border mb-0">' +
          '<div class="fw-semibold mb-1"><i class="bi bi-exclamation-triangle-fill me-1"></i>No historical records match your selected filters.</div>' +
          '<div class="small mb-2"><strong>Reason:</strong> ' + reason +
            ' A machine-learning outlook needs representative historical conditions, so it cannot ' +
            'be generated for this exact combination — and no records are invented to fill the gap.</div>' +
          '<div class="small mb-2 text-muted">You may clear the Pest / Disease filter to use all ' +
            crop + ' observations, or choose a different crop.</div>' +
          '<button type="button" class="btn btn-sm btn-warning" id="ml-broaden">' +
            '<i class="bi bi-arrows-angle-expand me-1"></i>Broaden Analysis (clear Pest / Disease filter)</button>' +
        '</div>');
      var bb = $('ml-broaden');
      if (bb) bb.addEventListener('click', function () { var p = $('f-pest'); if (p) p.value = 'All'; render(); });
      return;
    }

    var usedPestScope = pestActive && subFull.length > 0;
    var sub = subFull.length ? subFull : cropRecs;
    var c = representativeConditions(sub);
    if (c.temp == null || c.humidity == null || c.growth_stage == null) {
      setHTML('ml-body', '<div class="text-muted small">Not enough numeric records to derive representative conditions for ' + crop + '.</div>');
      return;
    }
    var modelName = crop === 'Rice' ? 'Decision Tree' : 'Random Forest';
    var scopeNote = usedPestScope
      ? 'records filtered to <strong>' + f.pest + '</strong>'
      : 'all recorded <strong>' + crop + '</strong> observations' + (pestActive ? ' (Pest filter not applied — see basis below)' : '');
    setHTML('ml-meta', 'Crop <strong>' + crop + '</strong> · model <strong>' + modelName +
      '</strong> · representative month <strong>' + MONTHS_FULL[c.month - 1] + '</strong> · ' +
      'temp ' + fmt(c.temp) + '°C · humidity ' + fmt(c.humidity) + '% · rainfall ' + fmt(c.rainfall, 0) + ' mm · ' +
      'basis: ' + scopeNote + ' (' + sub.length + ' obs)');
    setHTML('ml-body', '<div class="text-muted small"><span class="spinner-border spinner-border-sm me-2"></span>Querying the existing trained ' + modelName + '…</div>');

    // PestCSRF.fetch attaches the X-CSRFToken header on unsafe methods; the app
    // enables Flask-WTF CSRFProtect globally, so a bare fetch() would 400 here.
    (window.PestCSRF ? window.PestCSRF.fetch : fetch)(GIS.predictApiUrl || '/api/predict', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        crop_type: crop, barangay: 'Central', month: c.month,
        temp: round1(c.temp), tempmax: round1(c.tempmax != null ? c.tempmax : c.temp + 4),
        tempmin: round1(c.tempmin != null ? c.tempmin : c.temp - 4),
        humidity: round1(c.humidity), rainfall: round1(c.rainfall != null ? c.rainfall : 0),
        growth_stage: c.growth_stage
      })
    }).then(function (r) { return r.json(); }).then(function (j) {
      if (!j || j.status !== 'success') { setHTML('ml-body', '<div class="text-danger small">Model query failed: ' + ((j && j.message) || 'unknown error') + '</div>'); return; }
      renderMLResult(j.result, crop, modelName, c, sub.length, usedPestScope, f.pest);
    }).catch(function (e) {
      setHTML('ml-body', '<div class="text-danger small">Could not reach the prediction service (' + e + ').</div>');
    });
  }

  // Render the ML Outlook result with a full self-explanation (Parts 8 & 9):
  // what the prediction is based on, why this class was chosen, and the
  // factual Pest-vs-Disease taxonomy of the model-selected class.
  function renderMLResult(res, crop, modelName, c, nObs, usedPestScope, pestFilter) {
    var sevBadge = { Low: 'success', Moderate: 'warning text-dark', High: 'danger' }[res.severity] || 'secondary';
    var conf = res.pest_confidence != null ? res.pest_confidence + '%' : '—';
    var typeDetail = res.outbreak_type_detail || 'Pest / Disease';
    var typeIcon = res.outbreak_type_icon || 'bi-bug';
    var agent = res.outbreak_agent ? ' <span class="text-muted">(' + res.outbreak_agent + ')</span>' : '';

    // "Why this class": read the model's own probability ranking (top_pests).
    var tops = (res.top_pests || []).filter(function (t) { return t.probability != null; });
    var whyHtml = '';
    if (tops.length) {
      var lead = tops[0];
      var rivals = tops.slice(1).filter(function (t) { return t.probability > 0; });
      whyHtml = 'Among the ' + crop + ' classes the model compared under these representative ' +
        'conditions, <strong>' + lead.pest + '</strong> had the highest probability (' +
        lead.probability + '%)' +
        (rivals.length ? ', ahead of ' + rivals.map(function (t) { return t.pest + ' (' + t.probability + '%)'; }).join(', ') : '') + '.';
    }

    var basis =
      '<div class="ml-basis small mt-3">' +
        '<div class="fw-semibold mb-1"><i class="bi bi-info-circle me-1"></i>What this prediction is based on</div>' +
        '<ul class="mb-1 ps-3">' +
          '<li>Representative monthly climate for <strong>' + crop + '</strong> in <strong>' + MONTHS_FULL[c.month - 1] +
            '</strong> (' + (usedPestScope ? f_label(pestFilter) + ' records only' : 'all ' + crop + ' records') +
            ', ' + nObs + ' observations): temp ' + fmt(c.temp) + '°C, humidity ' + fmt(c.humidity) +
            '%, rainfall ' + fmt(c.rainfall, 0) + ' mm.</li>' +
          '<li>Historical seasonal distribution (the busiest month for these records sets the representative month).</li>' +
          '<li>The existing trained <strong>' + modelName + '</strong> — used exactly as trained. <strong>No retraining</strong> and no rule overrides; the class and probabilities are the model\'s own <code>predict</code> / <code>predict_proba</code> output.</li>' +
        '</ul>' +
        (whyHtml ? '<div class="mb-1"><strong>Why ' + res.predicted_pest + '?</strong> ' + whyHtml + '</div>' : '') +
        '<div class="text-muted">This is an illustrative Machine-Learning Output for planning, not a guarantee that an outbreak will occur.</div>' +
      '</div>';

    var ood = (res.ood_warning && res.ood_message)
      ? '<div class="alert alert-warning border mt-3 mb-0 small"><i class="bi bi-exclamation-triangle me-1"></i>' + res.ood_message + '</div>'
      : '';

    setHTML('ml-body',
      '<div class="row g-3">' +
        '<div class="col-6 col-lg-3"><div class="ml-tile"><div class="ml-l">Predicted Outbreak</div><div class="ml-v">' + res.predicted_pest + '</div>' +
          '<div class="small mt-1"><i class="bi ' + typeIcon + ' me-1"></i>' + typeDetail + agent + '</div></div></div>' +
        '<div class="col-6 col-lg-3"><div class="ml-tile"><div class="ml-l">Model Confidence</div><div class="ml-v">' + conf + '</div></div></div>' +
        '<div class="col-6 col-lg-3"><div class="ml-tile"><div class="ml-l">Severity / Risk</div><div class="ml-v"><span class="badge bg-' + sevBadge + '">' + res.severity + '</span></div></div></div>' +
        '<div class="col-6 col-lg-3"><div class="ml-tile"><div class="ml-l">Model</div><div class="ml-v" style="font-size:1rem">' + modelName + '</div></div></div>' +
      '</div>' +
      basis +
      (res.advice ? '<div class="alert alert-light border mt-3 mb-0 small"><i class="bi bi-clipboard-check text-success me-1"></i><strong>Recommendation:</strong> ' + res.advice + '</div>' : '') +
      ood);
  }
  function f_label(v) { return (v && v !== 'All') ? v : 'all'; }
  function round1(n) { return Math.round(n * 10) / 10; }
  function setHTML(id, h) { var el = $(id); if (el) el.innerHTML = h; }

  /* Attach Bootstrap tooltips to marks inside a container that was just
   * re-rendered. ui_common.js sweeps [data-bs-toggle="tooltip"] once on
   * DOMContentLoaded; the forecast panels are rebuilt by setHTML() on every
   * filter change, so their marks arrive long after that sweep has run and
   * would otherwise stay dead. Same pattern as dataset_intelligence.js. */
  function initTooltipsIn(id) {
    var el = $(id);
    if (!el || !(window.bootstrap && bootstrap.Tooltip)) return;
    el.querySelectorAll('[data-bs-toggle="tooltip"]').forEach(function (node) {
      if (!bootstrap.Tooltip.getInstance(node)) { new bootstrap.Tooltip(node); }
    });
  }

  // ── Compare mode (Month A vs Month B, within current crop/season/year) ──────
  function renderCompare(f) {
    var a = parseInt($('cmp-a').value, 10), b = parseInt($('cmp-b').value, 10);
    function subset(m) {
      return RECORDS.filter(function (r) {
        if (f.crop !== 'All' && r.crop !== f.crop) return false;
        if (f.year !== 'All' && String(r.year) !== f.year) return false;
        return r.month === m;
      });
    }
    var ra = subset(a), rb = subset(b);
    function stat(recs) {
      return {
        n: recs.length, pest: mode(recs.map(function (r) { return r.pest; })) || '—',
        sev: sevLabelFromAvg(mean(recs.map(function (r) { return r.severity; }))),
        rain: mean(recs.map(function (r) { return r.rainfall; })),
        hum: mean(recs.map(function (r) { return r.humidity; })),
        stage: mode(recs.map(function (r) { return r.growth_stage; })) || '—'
      };
    }
    var sa = stat(ra), sb = stat(rb);
    function diff(x, y, unit, d) {
      if (x == null || y == null) return '<span class="text-muted">—</span>';
      var dd = y - x, arrow = dd > 0 ? '▲' : (dd < 0 ? '▼' : '▬');
      var cls = dd > 0 ? 'text-danger' : (dd < 0 ? 'text-success' : 'text-muted');
      return '<span class="' + cls + '">' + arrow + ' ' + fmt(Math.abs(dd), d) + (unit || '') + '</span>';
    }
    var rows = [
      ['Observations', sa.n, sb.n, (sb.n - sa.n >= 0 ? '+' : '') + (sb.n - sa.n)],
      ['Most observed pest or disease', sa.pest, sb.pest, ''],
      ['Average severity', sa.sev, sb.sev, ''],
      ['Average rainfall', fmt(sa.rain, 0) + ' mm', fmt(sb.rain, 0) + ' mm', diff(sa.rain, sb.rain, ' mm', 0)],
      ['Average humidity', fmt(sa.hum) + '%', fmt(sb.hum) + '%', diff(sa.hum, sb.hum, '%', 1)],
      ['Dominant growth stage', sa.stage, sb.stage, '']
    ];
    var html = '<table class="table table-sm align-middle mb-0"><thead class="table-light"><tr><th>Metric</th><th>' +
      MONTHS_FULL[a - 1] + '</th><th>' + MONTHS_FULL[b - 1] + '</th><th>Change (A→B)</th></tr></thead><tbody>';
    rows.forEach(function (r) {
      html += '<tr><td class="text-muted">' + r[0] + '</td><td class="fw-semibold">' + r[1] + '</td><td class="fw-semibold">' + r[2] + '</td><td>' + r[3] + '</td></tr>';
    });
    html += '</tbody></table>';
    setHTML('cmp-table', html);
  }

  // ── GIS map ─────────────────────────────────────────────────────────────────
  var mapObj = null, floodLayers = {}, bgyLayers = {}, bgyGroup = null;
  function initMap() {
    if (!window.L || !$('gisMap')) return;
    mapObj = L.map('gisMap', { scrollWheelZoom: false }).setView([14.68, 120.53], 12);
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 18, attribution: '&copy; OpenStreetMap contributors'
    }).addTo(mapObj);
    setTimeout(function () { try { mapObj.invalidateSize(); } catch (e) {} }, 250);

    // City outline
    if (GIS.cityUrl) {
      fetch(GIS.cityUrl).then(function (r) { return r.json(); }).then(function (gj) {
        L.geoJSON(gj, { style: { color: '#0d2a4d', weight: 2.5, fill: false, dashArray: '4 3' } }).addTo(mapObj);
      }).catch(function () {});
    }
    // Barangay polygons coloured by GENUINE latest prediction (or grey = no record)
    if (GIS.barangaysUrl) {
      fetch(GIS.barangaysUrl).then(function (r) { return r.json(); }).then(function (gj) {
        var layer = L.geoJSON(gj, {
          style: styleBarangay,
          onEachFeature: function (feat, lyr) {
            bgyLayers[feat.properties.name] = lyr;
            lyr.bindPopup(popupForBarangay(feat.properties.name));
            lyr.on('click', function () {
              showBarangayPanel(feat.properties.name);
              try { mapObj.fitBounds(lyr.getBounds(), { maxZoom: 14 }); } catch (e) {}
            });
            lyr.on('mouseover', function () { lyr.setStyle({ weight: 2.5, fillOpacity: .75 }); });
            lyr.on('mouseout', function () { if (lyr !== window.__selectedBgy) layer.resetStyle(lyr); });
          }
        }).addTo(mapObj);
        bgyGroup = layer;
        try { mapObj.fitBounds(layer.getBounds(), { padding: [10, 10] }); } catch (e) {}
        // Honour a barangay already chosen in the filter at first paint.
        var fb = $('f-barangay') && $('f-barangay').value;
        if (fb && fb !== 'All') focusBarangay(fb);
      }).catch(function () {});
    }
    // Flood overlays (toggleable) — decision-support context, never fed to a
    // model. Lazy-loaded on first toggle so the ~1.4 MB of hazard GeoJSON is only
    // fetched when a farmer actually asks for it (performance).
    var floods = [['flood5Url', '5yr', '#74c0fc'], ['flood25Url', '25yr', '#4dabf7'], ['flood100Url', '100yr', '#1971c2']];
    floods.forEach(function (fl) {
      var url = GIS[fl[0]]; var cb = $('flood-' + fl[1]);
      if (!url || !cb) return;
      cb.addEventListener('change', function () {
        if (cb.checked) {
          if (floodLayers[fl[1]]) { floodLayers[fl[1]].addTo(mapObj); updateFloodNote(); return; }
          cb.disabled = true;
          fetch(url).then(function (r) { return r.json(); }).then(function (gj) {
            cb.disabled = false;
            if (!gj.features || !gj.features.length) { cb.checked = false; return; }
            floodLayers[fl[1]] = L.geoJSON(gj, { style: { color: fl[2], weight: 1, fillColor: fl[2], fillOpacity: .35 } });
            if (cb.checked) floodLayers[fl[1]].addTo(mapObj);
            updateFloodNote();
          }).catch(function () { cb.disabled = false; cb.checked = false; });
        } else if (floodLayers[fl[1]]) {
          mapObj.removeLayer(floodLayers[fl[1]]); updateFloodNote();
        }
      });
    });
  }
  function styleBarangay(feat) {
    var h = BGYHIST[feat.properties.name];
    var sev = h && h.latest ? h.latest.severity : null;
    return { color: '#495057', weight: 1, fillColor: SEV_COLOR[sev] || SEV_COLOR['—'], fillOpacity: .55 };
  }
  function popupForBarangay(name) {
    var h = BGYHIST[name];
    if (!h || !h.latest) {
      return '<strong>' + name + '</strong><br><span class="text-muted small">No prediction records available.</span>';
    }
    var L0 = h.latest;
    return '<strong>' + name + '</strong><br>' +
      '<span class="small">Latest: <strong>' + L0.crop + ' · ' + L0.pest + '</strong></span><br>' +
      '<span class="small">Risk: <strong>' + L0.severity + '</strong> · ' + L0.created_at + '</span><br>' +
      '<span class="small text-muted">' + h.recommendation + '</span>';
  }
  function showBarangayPanel(name) {
    var h = BGYHIST[name];
    var html = '<div class="fw-bold mb-1"><i class="bi bi-geo-alt-fill text-danger me-1"></i>' + name + '</div>';
    if (!h || !h.latest) {
      html += '<div class="alert alert-secondary small mb-0"><i class="bi bi-info-circle me-1"></i>' +
        'No prediction records available for this barangay yet. ' +
        '<span class="text-muted">Barangay-level history appears here once predictions are logged for it — no figures are fabricated.</span></div>';
    } else {
      var L0 = h.latest;
      html += '<div class="small mb-2">Latest prediction: <strong>' + L0.crop + ' — ' + L0.pest +
        '</strong> · <span class="badge bg-' + ({ Low: 'success', Moderate: 'warning text-dark', High: 'danger' }[L0.severity] || 'secondary') + '">' +
        L0.severity + '</span> <span class="text-muted">(' + L0.created_at + ')</span></div>';
      html += '<div class="small text-muted mb-2">' + h.recommendation + '</div>';
      html += '<div class="small fw-semibold mb-1">Recorded predictions (' + h.count + ')</div><div class="table-responsive" style="max-height:180px;overflow:auto"><table class="table table-sm mb-0"><thead><tr><th>When</th><th>Crop</th><th>Pest</th><th>Risk</th></tr></thead><tbody>';
      h.predictions.slice(0, 12).forEach(function (p) {
        html += '<tr><td class="small text-muted">' + p.created_at + '</td><td class="small">' + p.crop + '</td><td class="small">' + p.pest + '</td><td class="small">' + p.severity + '</td></tr>';
      });
      html += '</tbody></table></div>';
    }
    setHTML('bgyPanel', html);
  }
  // Highlight + zoom to a barangay chosen in the filter (Step 9).
  function focusBarangay(name) {
    var lyr = bgyLayers[name];
    if (!lyr || !mapObj) return;
    if (window.__selectedBgy && bgyGroup) bgyGroup.resetStyle(window.__selectedBgy);
    lyr.setStyle({ weight: 3, color: '#0a2540', fillOpacity: .8 });
    if (lyr.bringToFront) lyr.bringToFront();
    window.__selectedBgy = lyr;
    try { mapObj.fitBounds(lyr.getBounds(), { maxZoom: 14, padding: [20, 20] }); } catch (e) {}
    lyr.openPopup();
  }
  function updateFloodNote() {
    var any = Object.keys(floodLayers).some(function (k) { return mapObj.hasLayer(floodLayers[k]); });
    var note = $('floodNote');
    if (note) note.style.display = any ? '' : 'none';
  }

  // ── Per-crop ML Risk Outlook + Forecast modules (read-only API) ─────────────
  // Sections 3/14/15 follow the Crop filter by re-running the EXISTING trained
  // models / statistical functions on the selected crop's own records via
  // /api/analytics/crop-modules. No model is retrained — the endpoint only calls
  // the already-trained Decision Tree (Rice) / Random Forest (Mango·Eggplant) and
  // the existing Linear-Regression / SARIMA functions. Charts live in a separate
  // registry so they survive the historical-filter re-renders untouched.
  var cropCharts = {};
  function makeCropChart(id, config) {
    if (!window.Chart) return;
    if (cropCharts[id]) { cropCharts[id].destroy(); }
    var el = $(id); if (!el) return;
    cropCharts[id] = new Chart(el, config);
  }
  var SEV_RISK_COLOR = { 1: '#198754', 2: '#ffc107', 3: '#dc3545' };
  var BADGE_FOR = { Low: 'success', Moderate: 'warning text-dark', High: 'danger' };

  // Forecast region shading plugin (self-contained; the Trend/Seasonal charts are
  // now drawn here client-side rather than server-side).
  var forecastRegion = {
    id: 'forecastRegion',
    beforeDatasetsDraw: function (chart, args, opts) {
      if (!opts || opts.startIndex == null) return;
      var ctx = chart.ctx, area = chart.chartArea, x = chart.scales.x;
      var xa = x.getPixelForValue(opts.startIndex - 1), xb = x.getPixelForValue(opts.startIndex);
      if (xa == null || xb == null || isNaN(xa) || isNaN(xb)) return;
      var xPos = (xa + xb) / 2;
      ctx.save();
      ctx.fillStyle = opts.fill || 'rgba(13,110,253,.05)';
      ctx.fillRect(xPos, area.top, area.right - xPos, area.bottom - area.top);
      ctx.strokeStyle = opts.lineColor || 'rgba(108,117,125,.7)';
      ctx.lineWidth = 1.5; ctx.setLineDash([5, 4]);
      ctx.beginPath(); ctx.moveTo(xPos, area.top); ctx.lineTo(xPos, area.bottom); ctx.stroke();
      ctx.setLineDash([]);
      if (opts.label) {
        ctx.font = '600 11px Inter, sans-serif';
        var w = ctx.measureText(opts.label).width + 12, lx = xPos + 6;
        if (lx + w > area.right) lx = xPos - 6 - w;
        ctx.fillStyle = opts.labelBg || 'rgba(108,117,125,.92)';
        if (ctx.roundRect) { ctx.beginPath(); ctx.roundRect(lx, area.top + 4, w, 18, 4); ctx.fill(); }
        else ctx.fillRect(lx, area.top + 4, w, 18);
        ctx.fillStyle = '#fff'; ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
        ctx.fillText(opts.label, lx + 6, area.top + 13);
      }
      ctx.restore();
    }
  };
  function fcInt(v) { return (v == null) ? '—' : Math.round(Number(v)); }

  // The forecast follows Crop + Pest (the only filters that can validly subset a
  // monthly time series); Month/Year/Barangay are reported in the scope panel.
  // Re-fetch whenever any of these change so the scope panel stays accurate.
  var _lastFcKey = null;
  var _lastFcCrop = null, _lastFcFilters = null, _fcConfirm = false;
  function maybeFetchCropModules(f) {
    // The crop is passed through EXACTLY as selected, including 'All'. This used
    // to coerce 'All' to 'Rice', which silently presented Rice results under an
    // "All Crops" filter. Each crop has its own dataset, historical period and
    // trained model, so 'All' is answered with a comparison plus an explicit
    // "select a crop" state instead of a substituted crop.
    var crop = (f.crop && f.crop !== 'All') ? f.crop : 'All';
    var key = [crop, f.pest, f.month, f.year, f.barangay].join('|');
    if (key === _lastFcKey) {
      // Nothing will be refetched, so no deferred scroll can be flushed later;
      // drop it rather than let it fire on an unrelated future response. The
      // immediate scroll in selectCrop already ran, and with no layout change
      // there is nothing for it to lose a race against.
      _pendingScroll = null;
      return;
    }
    _lastFcKey = key;
    _fcConfirm = false;          // any filter change resets prior broaden consent
    _lastFcCrop = crop; _lastFcFilters = f;
    fetchCropModules(crop, f, false);
  }
  // Called by the [Broaden Analysis] button — re-runs the SAME selection with the
  // user's explicit consent to widen the Pest filter to all of the crop's classes.
  function confirmBroadenForecast() {
    _fcConfirm = true;
    if (_lastFcCrop && _lastFcFilters) fetchCropModules(_lastFcCrop, _lastFcFilters, true);
  }
  var _fcHorizon = null;          // user-selected horizon for the approved package
  /* Exploratory horizon — a SEPARATE analysis from the approved package above.
   * It is never seeded from `_fcHorizon` (and never seeds it): the approved
   * version ships its own versioned horizon, so copying one into the other would
   * make an exploratory projection read as the approved forecast. It starts at
   * the 12-month operational default on every page open and only ever holds
   * another value because the user picked one in this session. */
  var EXP_HORIZON_DEFAULT = 12;
  var _expHorizon = EXP_HORIZON_DEFAULT;
  function fetchCropModules(crop, f, confirm) {
    var url = GIS.cropModulesUrl;
    if (!url) return;
    f = f || {};
    var qs = '?crop=' + encodeURIComponent(crop) +
             '&pest=' + encodeURIComponent(f.pest || 'All') +
             '&month=' + encodeURIComponent(f.month || 'All') +
             '&year=' + encodeURIComponent(f.year || 'All') +
             '&barangay=' + encodeURIComponent(f.barangay || 'All') +
             '&confirm_broaden=' + (confirm ? '1' : '0') +
             '&exp_horizon=' + encodeURIComponent(_expHorizon) +
             (_fcHorizon ? '&horizon=' + encodeURIComponent(_fcHorizon) : '');
    if (crop !== 'All') {
      setHTML('risk-meta', '<span class="text-muted small"><span class="spinner-border spinner-border-sm me-2"></span>Querying the existing trained model for ' + crop + '…</span>');
      setText('fc-scope-detail', 'Building the projection…');
    }
    fetch(url + qs)
      .then(function (r) { return r.json(); })
      .then(function (j) {
        if (!j || j.status !== 'success') {
          setHTML('risk-meta', '<span class="text-danger small">Could not load the risk outlook for ' + crop + '.</span>');
          return;
        }
        if (j.scope_mode === 'all_crops') {
          renderAllCropsScope(j);
          flushPendingScroll();
          return;
        }
        setCropScopeVisibility(true);
        renderRiskOutlook(j.risk_outlook || {}, crop);
        renderForecastModules(j.forecast || {}, crop);
        renderForecastPackage(j.package, crop, j.exploratory_note, j);
        flushPendingScroll();
      })
      .catch(function () {
        _pendingScroll = null;
        setHTML('risk-meta', '<span class="text-danger small">Could not reach the analytics service.</span>');
      });
  }

  /* ══════════════════════════════════════════════════════════════════════════
   * SCOPE MODE — "All Crops" vs one crop
   * Trend Direction, Seasonal Projection and the ML Risk Outlook each need one
   * crop. Under "All Crops" they are replaced by an explicit "select a crop"
   * card (never by Rice), and the approved section shows one comparison card per
   * crop. The historical/descriptive charts, heatmap, GIS map and exports are
   * untouched: combining recorded observations for description is valid and is
   * already labelled as such.
   * ════════════════════════════════════════════════════════════════════════ */
  function show(id, visible) {
    var el = document.getElementById(id);
    if (el) el.classList.toggle('d-none', !visible);
  }

  function setCropScopeVisibility(hasCrop) {
    show('risk-requires-crop', !hasCrop);
    show('risk-card', hasCrop);
    show('exploratory-requires-crop', !hasCrop);
    show('exploratory-card', hasCrop);
    show('fc-scope-card', hasCrop);
  }

  function renderAllCropsScope(j) {
    setCropScopeVisibility(false);
    // No crop-specific model or series is evaluated, so tear down any chart left
    // over from a previous single-crop selection rather than leaving stale pixels.
    ['riskChart', 'riskDonut', 'lrChart', 'sarimaChart'].forEach(function (id) {
      if (cropCharts[id]) { cropCharts[id].destroy(); cropCharts[id] = null; }
    });
    if (_fcpkgChart) { _fcpkgChart.destroy(); _fcpkgChart = null; }
    setText('fcpkg-crop-label', 'All Crops — comparison only');
    setText('lr-crop-label', 'no crop selected');
    setText('sa-crop-label', 'no crop selected');
    setText('risk-crop-label', 'no crop selected');
    setText('risk-model-label', 'per-crop model');
    show('fcpkg-wrap', false);
    show('fcpkg-empty', false);
    show('fcpkg-scope-note', false);
    show('fcpkg-approved-badge', false);
    renderComparisonCards(j.comparison || {});
    show('fcpkg-compare', true);
  }

  var COMPARE_ORDER = ['Rice', 'Mango', 'Eggplant'];

  function renderComparisonCards(cmp) {
    var html = COMPARE_ORDER.map(function (crop) {
      var c = cmp[crop] || { available: false };
      if (!c.available) {
        return '<div class="col-12 col-md-4"><div class="fcc-card fcc-none">' +
          '<div class="d-flex align-items-center justify-content-between mb-2">' +
            '<span class="fcc-crop">' + esc(crop) + '</span>' +
            '<span class="badge bg-secondary">No approved forecast</span></div>' +
          '<p class="small text-muted mb-2">No administrator-approved, backtested ' +
            'forecast version is active for ' + esc(crop) + ', so no projected pest ' +
            'and disease reporting volume is shown for it here. The exploratory ' +
            'projection further down the page is not an approved version.</p>' +
          '<button type="button" class="btn btn-sm btn-outline-secondary js-pick-crop" ' +
            'data-crop="' + esc(crop) + '" data-scroll-to="#t-projection">View Details</button>' +
          '</div></div>';
      }
      var rows = [
        ['Active method', c.method],
        ['Active version', c.version_label],
        ['Peak month', c.peak_month],
        [(c.primary_metric || 'MASE') + ' (backtest)', metricNum(
          c.primary_metric_value === null || c.primary_metric_value === undefined
            ? c.mase : c.primary_metric_value)],
        ['Dataset status', c.dataset_status],
        ['Historical coverage', c.coverage]
      ].map(function (p) {
        return '<div class="fcc-row"><span class="fcc-l">' + esc(p[0]) + '</span>' +
          '<span class="fcc-v">' + esc(p[1] === null || p[1] === undefined ? '—' : p[1]) +
          '</span></div>';
      }).join('');
      return '<div class="col-12 col-md-4"><div class="fcc-card' +
        (c.stale ? ' fcc-stale' : '') + '">' +
        '<div class="d-flex align-items-center justify-content-between mb-2">' +
          '<span class="fcc-crop">' + esc(crop) + '</span>' +
          '<span class="badge bg-' + (c.stale ? 'warning text-dark' : 'success') + '">' +
            esc(c.state || 'Active') + '</span></div>' +
        '<div class="mb-1"><div class="fcc-head-val">' + fcNum(c.projected_total) + '</div>' +
          '<div class="small text-muted">projected records over the next ' +
          esc(c.view_horizon || 12) + ' months</div></div>' +
        '<div class="small text-muted mb-2">Likely range: <strong>' +
          esc(c.range_label || 'not available') + '</strong></div>' +
        rows +
        '<button type="button" class="btn btn-sm btn-outline-primary mt-2 js-pick-crop" ' +
          'data-crop="' + esc(crop) + '" data-scroll-to="#t-projection">View Details</button>' +
        '</div></div>';
    }).join('');
    setHTML('fcpkg-compare-cards', html);
  }

  /* Apply a crop from a quick-select / View Details button.
   * Month, Year and Barangay are preserved; the outbreak-type and specific-outbreak
   * filters are reset because they are crop-dependent and would otherwise carry an
   * impossible combination into the new crop (rebuildOutbreakCascade(true) is the
   * same reset the Crop <select> itself performs). */
  function selectCrop(crop, scrollSelector) {
    var sel = $('f-crop');
    if (!sel) return;
    var found = false;
    for (var i = 0; i < sel.options.length; i++) {
      if (sel.options[i].value === crop) { found = true; break; }
    }
    if (!found) return;
    sel.value = crop;
    rebuildOutbreakCascade(true);
    // Scrolling has to wait for the crop-modules response: switching crop swaps a
    // short "select a crop" card for a full projection, and the resulting layout
    // shift cancels an in-flight smooth scroll, leaving the page where it was.
    _pendingScroll = scrollSelector || null;
    render();
    scrollToSection(scrollSelector);   // immediate feedback; repeated once rendered
  }

  var _pendingScroll = null;

  function flushPendingScroll() {
    if (!_pendingScroll) return;
    var selector = _pendingScroll;
    _pendingScroll = null;
    // Two passes, deliberately. The first runs once the new markup has been laid
    // out; the second re-asserts the position after Chart.js has sized its
    // canvases, which changes the height of everything above the target and would
    // otherwise leave the first scroll overshooting by ~1000px.
    requestAnimationFrame(function () {
      requestAnimationFrame(function () {
        scrollToSection(selector);
        setTimeout(function () { scrollToSection(selector); }, 500);
      });
    });
  }

  function scrollToSection(selector) {
    if (!selector) return;
    var target = document.querySelector(selector);
    if (target) target.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  /* ══════════════════════════════════════════════════════════════════════════
   * APPROVED FORECAST PACKAGE (Statistical Activity Projection)
   * Rendered from the ACTIVE APPROVED forecast version. Exactly one of three
   * states is ever visible: the full package, the "No Approved Forecast
   * Available" status card, or (under All Crops) the comparison cards. No empty
   * chart, monthly table, readiness panel or annual card is ever rendered.
   * ════════════════════════════════════════════════════════════════════════ */
  var _fcpkgChart = null;

  function renderForecastPackage(pkg, crop, exploratoryNote, resp) {
    var wrap = document.getElementById('fcpkg-wrap');
    var badge = document.getElementById('fcpkg-approved-badge');
    if (!wrap) return;
    resp = resp || {};
    show('fcpkg-compare', false);

    if (!pkg || !pkg.available) {
      wrap.classList.add('d-none');
      if (_fcpkgChart) { _fcpkgChart.destroy(); _fcpkgChart = null; }
      show('fcpkg-empty', true);
      show('fcpkg-scope-note', false);
      if (badge) badge.classList.add('d-none');
      setText('fcpkg-crop-label', crop + ' — no approved forecast version is active');
      setText('fcpkg-empty-note', exploratoryNote ||
        'No approved forecast version is active for this crop, so no projected ' +
        'pest and disease reporting volume is shown here. The exploratory ' +
        'projection below is not an approved version.');
      return;
    }
    show('fcpkg-empty', false);
    wrap.classList.remove('d-none');
    if (badge) badge.classList.remove('d-none');
    setText('fcpkg-crop-label', crop + ' — all recorded pests and diseases');

    // Crop-level disclosure. An approved version is ALWAYS crop-level, so when a
    // specific pest or disease is filtered we say so explicitly here; the
    // pest-specific projection is produced separately in the exploratory section.
    if (resp.pest_filter_active && resp.package_scope_label) {
      setText('fcpkg-scope-note-text', resp.package_scope_label +
        '. The pest-specific projection for your filter is in the Exploratory ' +
        'Filtered Projection section below.');
      show('fcpkg-scope-note', true);
    } else {
      show('fcpkg-scope-note', false);
    }

    // Stale-dataset disclosure
    var stale = document.getElementById('fcpkg-stale');
    if (stale) {
      if (pkg.stale && pkg.stale_notice) {
        stale.innerHTML = '<i class="bi bi-exclamation-triangle me-1"></i><strong>' +
          'Dataset updated — forecast revalidation required.</strong> ' +
          esc(pkg.stale_notice.replace(/^Dataset updated[^.]*\.\s*/, ''));
        stale.classList.remove('d-none');
      } else {
        stale.classList.add('d-none');
      }
    }

    // ── Readiness summary ────────────────────────────────────────────────
    var rs = pkg.readiness_summary || {};
    var rsHtml = [
      ['Crop', rs.crop], ['Scope', rs.scope],
      ['Historical coverage', rs.coverage],
      ['Monthly periods', rs.n_months], ['Active months', rs.n_active_months],
      ['Records used', fcNum(rs.records_used)],
      ['Real field anchors', rs.n_real], ['Generated observations', fcNum(rs.n_generated)],
      ['Forecast status', rs.status], ['Field validation', rs.field_validation]
    ].map(function (p) {
      return '<div class="col-6 col-md-4 col-xl-3"><span class="text-muted">' +
        esc(p[0]) + ':</span> <strong>' + esc(p[1] === null || p[1] === undefined ? '—' : p[1]) +
        '</strong></div>';
    }).join('');
    setHTML('fcpkg-readiness', rsHtml);

    // ── Version / validation strip ───────────────────────────────────────
    function chip(label, value, tone) {
      return '<span class="badge bg-' + (tone || 'light') +
        (tone ? '-subtle text-' + tone + ' border border-' + tone : ' text-dark border') +
        '">' + esc(label) + ': <strong>' + esc(value) + '</strong></span>';
    }
    var meta = [
      chip('Active forecasting method', pkg.method_label || pkg.method, 'primary'),
      chip('Forecast version', pkg.version_label),
      chip('Dataset status', pkg.dataset_status, pkg.stale ? 'warning' : 'success'),
      chip('Historical coverage', rs.coverage || '—'),
      chip('Historical backtesting', pkg.historical_backtesting || '—', 'success'),
      chip('Rolling folds', pkg.backtest_folds === null ? '—' : pkg.backtest_folds),
      chip('Primary backtest ' + (pkg.primary_metric || 'MASE'),
           metricNum(pkg.primary_metric_value === null || pkg.primary_metric_value === undefined
             ? pkg.mase : pkg.primary_metric_value), 'primary'),
      // Supporting metrics — the primary metric alone does not describe interval
      // quality, so the coverage figures are shown next to it rather than buried.
      chip('MAE', metricNum(pkg.mae, 2)),
      chip('RMSE', metricNum(pkg.rmse, 2)),
      chip('sMAPE', pkg.smape === null || pkg.smape === undefined
           ? '—' : metricNum(pkg.smape, 1) + '%'),
      // coverage80/95 are stored as 0–1 fractions by forecasting.fold_metrics,
      // so they are scaled here rather than printed raw.
      chip('80% interval coverage', pkg.coverage80 === null || pkg.coverage80 === undefined
           ? '—' : metricNum(pkg.coverage80 * 100, 1) + '%'),
      chip('95% interval coverage', pkg.coverage95 === null || pkg.coverage95 === undefined
           ? '—' : metricNum(pkg.coverage95 * 100, 1) + '%'),
      chip('Forecast horizon', (pkg.view_horizon || pkg.default_horizon) + ' months'),
      chip('Validation status', pkg.validation_status || '—',
           pkg.validation_status === 'passed' ? 'success' : 'secondary'),
      chip('Field-outcome validation', pkg.field_validation || 'Not yet available', 'secondary')
    ].join(' ');
    setHTML('fcpkg-meta', meta);

    // ── Horizon selector ─────────────────────────────────────────────────
    var hsel = document.getElementById('fcpkg-horizon');
    if (hsel && !hsel.dataset.built) {
      (pkg.approved_horizons || [12, 24, 36, 60]).forEach(function (h) {
        var o = document.createElement('option');
        o.value = h;
        o.textContent = h + ' months' +
          (h === 12 ? ' (default)' : h === 60 ? ' (research only)' : '');
        hsel.appendChild(o);
      });
      hsel.dataset.built = '1';
      hsel.addEventListener('change', function () {
        _fcHorizon = hsel.value;
        _lastFcKey = null;                        // force a refetch
        if (_lastFcCrop) fetchCropModules(_lastFcCrop, _lastFcFilters, _fcConfirm);
      });
    }
    if (hsel) hsel.value = String(pkg.view_horizon || pkg.default_horizon || 12);

    /* Escalating caveat for the longest approved horizon. Gated on the SERVER's
     * view_horizon (a number, already clamped to approved_horizons and to the
     * package's own length) rather than on hsel.value — which is a string, and
     * which the user can move before the refetch lands. The approved selector's
     * research option is 60; anything at or beyond it gets the caution. The
     * static sentence under the chart stays visible at every horizon. */
    var fcHorizonShown = Number(pkg.view_horizon || pkg.default_horizon || 12);
    show('fcpkg-horizon-caution', fcHorizonShown >= 60);

    // ── Annual cards (always with a range, never a bare total) ───────────
    var annual = pkg.annual_view || [];
    setHTML('fcpkg-annual', annual.map(function (a) {
      return '<div class="col-12 col-md-6 col-xl-4"><div class="border rounded-3 p-3 h-100">' +
        '<div class="fw-bold fs-5">' + esc(a.year) +
        (a.partial_year ? ' <span class="text-muted small fw-normal">(partial year)</span>' : '') +
        '</div>' +
        '<div class="small text-muted">Estimated observation frequency</div>' +
        '<div class="fs-4 fw-semibold text-primary">' + fcNum(a.total) + ' records</div>' +
        '<div class="small">Likely range: <strong>' + esc(a.range_label || '—') + '</strong></div>' +
        '<div class="small">Busiest month: <strong>' + esc(fullMonth(a.peak_month)) + '</strong></div>' +
        '<div class="small text-muted mt-1" data-bs-toggle="tooltip" title="' + DEMO_TIP +
        '"><i class="bi bi-info-circle me-1"></i>' +
        esc(a.status) + '</div>' +
        '</div></div>';
    }).join(''));
    initTooltipsIn('fcpkg-annual');

    // ── Month-by-month table ─────────────────────────────────────────────
    setHTML('fcpkg-table-body', (pkg.labels || []).map(function (l, i) {
      function rng(lo, hi) {
        if (!lo || !hi || lo[i] === null || hi[i] === null) return '—';
        return fcNum(lo[i]) + '–' + fcNum(hi[i]);
      }
      return '<tr><td>' + esc(l) + '</td>' +
        '<td class="text-end">' + fcNum(pkg.point[i]) + '</td>' +
        '<td class="text-end text-muted small">' + rng(pkg.lo80, pkg.hi80) + '</td>' +
        '<td class="text-end text-muted small">' + rng(pkg.lo95, pkg.hi95) + '</td></tr>';
    }).join(''));

    // ── Scouting calendar ────────────────────────────────────────────────
    var TONE = { high: 'danger', moderate: 'warning', low: 'success' };
    setHTML('fcpkg-scouting', (pkg.scouting_calendar || []).map(function (m) {
      var tone = TONE[m.tone] || 'secondary';
      return '<div class="col-12 col-md-6 col-xl-4">' +
        '<div class="border rounded-3 p-2 h-100 border-start border-' + tone + ' border-3">' +
        '<div class="d-flex align-items-center gap-2">' +
        '<strong>' + esc(m.month) + ' ' + esc(m.year) + '</strong>' +
        '<span class="badge bg-' + tone + '-subtle text-' + tone + ' border border-' + tone +
        ' ms-auto">' + esc(m.direction) + '</span></div>' +
        '<div class="small text-muted mt-1">Projected activity: <strong>' +
        esc(m.direction) + '</strong> (' + fcNum(m.projected) + ' records)</div>' +
        (m.ml_risk ? '<div class="small text-muted">ML risk outlook: <strong>' +
          esc(m.ml_risk) + '</strong></div>' : '') +
        '<div class="small text-muted">' + esc(m.season) + '</div>' +
        '<div class="small mt-1"><i class="bi bi-binoculars me-1"></i>' +
        esc(m.action) + '</div>' +
        '</div></div>';
    }).join(''));

    // ── Limitations ──────────────────────────────────────────────────────
    setHTML('fcpkg-limitations', (pkg.limitations || []).map(function (l) {
      return '<li>' + esc(l) + '</li>';
    }).join(''));

    drawForecastFanChart(pkg);
  }

  function fcNum(v) {
    if (v === null || v === undefined) return '—';
    var n = Number(v);
    if (!isFinite(n)) return '—';
    return Math.round(n).toLocaleString();
  }

  /* The scope-fallback reason built by analytics.build_forecast_modules contains
   * deliberate <strong> emphasis, but it also interpolates the `pest` query
   * argument, which is attacker-controllable via a crafted URL. So the string is
   * escaped in full and only that one known tag is restored — emphasis survives,
   * injected markup does not. */
  function escKeepStrong(s) {
    return esc(s)
      .replace(/&lt;strong&gt;/g, '<strong>')
      .replace(/&lt;\/strong&gt;/g, '</strong>')
      // The backend string already contains "&amp;", so escaping turns it into
      // "&amp;amp;" and it would render as visible "&amp;". Collapse only that
      // double-encoding; a literal "&" typed by an attacker stays escaped.
      .replace(/&amp;(amp|lt|gt|quot|#39);/g, '&$1;');
  }

  // Error metrics (MASE, sMAPE, MAE, RMSE, interval coverage) must NOT be rounded
  // to whole numbers the way record counts are: MASE 0.747 rounded to "1" would
  // read as "no better than the seasonal-naive baseline" when it is in fact 25%
  // better. Three decimals matches the precision the backtest stores.
  function metricNum(v, dp) {
    if (v === null || v === undefined || v === '') return '—';
    var n = Number(v);
    if (!isFinite(n)) return '—';
    return n.toFixed(dp === undefined ? 3 : dp);
  }

  // Escape backend-supplied strings before they reach innerHTML. Version labels,
  // fingerprints and limitation text all originate server-side, but they are
  // still data, not markup.
  function esc(s) {
    return String(s === null || s === undefined ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function drawForecastFanChart(pkg) {
    var canvas = document.getElementById('fcpkgChart');
    if (!canvas || typeof Chart === 'undefined') return;
    if (_fcpkgChart) { _fcpkgChart.destroy(); _fcpkgChart = null; }

    // Show a trailing slice of history so the seam is visible without squashing
    // the projection.
    var HIST = 36;
    var hl = pkg.hist_labels || [], hv = pkg.hist_values || [];
    var start = Math.max(0, hl.length - HIST);
    var histLabels = hl.slice(start), histValues = hv.slice(start);
    var n = histLabels.length, m = (pkg.labels || []).length;
    var labels = histLabels.concat(pkg.labels || []);
    var pad = new Array(n).fill(null);

    function fut(arr) { return arr ? pad.concat(arr) : null; }
    var histLine = histValues.concat(new Array(m).fill(null));
    var point = fut(pkg.point);
    // Stitch the seam so the projection visually continues the history.
    if (n > 0 && point) point[n - 1] = histValues[n - 1];

    var ds = [];
    if (pkg.lo95 && pkg.hi95) {
      ds.push({ label: '95% range (lower)', data: fut(pkg.lo95), borderColor: 'transparent',
                backgroundColor: 'transparent', pointRadius: 0, fill: false });
      ds.push({ label: '95% range', data: fut(pkg.hi95), borderColor: 'transparent',
                backgroundColor: 'rgba(13,110,253,.10)', pointRadius: 0, fill: '-1' });
    }
    if (pkg.lo80 && pkg.hi80) {
      ds.push({ label: '80% range (lower)', data: fut(pkg.lo80), borderColor: 'transparent',
                backgroundColor: 'transparent', pointRadius: 0, fill: false });
      ds.push({ label: '80% range', data: fut(pkg.hi80), borderColor: 'transparent',
                backgroundColor: 'rgba(13,110,253,.22)', pointRadius: 0, fill: '-1' });
    }
    ds.push({ label: 'Recorded observations', data: histLine, borderColor: '#198754',
              backgroundColor: 'rgba(25,135,84,.10)', borderWidth: 2, pointRadius: 0,
              tension: .25, fill: true });
    ds.push({ label: 'Projected central estimate', data: point, borderColor: '#0d6efd',
              backgroundColor: 'rgba(13,110,253,0)', borderWidth: 2.5, pointRadius: 0,
              tension: .25, fill: false });

    _fcpkgChart = new Chart(canvas, {
      type: 'line',
      plugins: [forecastRegion],
      data: { labels: labels, datasets: ds },
      options: {
        responsive: true, maintainAspectRatio: false,
        interaction: { mode: 'index', intersect: false },
        plugins: {
          legend: {
            labels: { filter: function (i) { return !/\(lower\)/i.test(i.text); } }
          },
          tooltip: {
            callbacks: {
              label: function (ctx) {
                if (/\(lower\)/i.test(ctx.dataset.label)) return null;
                return ctx.dataset.label + ': ' +
                  (ctx.parsed.y === null ? '—' : Math.round(ctx.parsed.y) + ' records');
              }
            }
          },
          forecastRegion: { startIndex: n, label: 'Forecast starts here' }
        },
        scales: {
          y: { beginAtZero: true,
               title: { display: true, text: 'Records / month' } },
          x: { ticks: { maxRotation: 60, autoSkip: true, maxTicksLimit: 16 } }
        }
      }
    });
  }

  function renderRiskOutlook(ro, crop) {
    setText('risk-crop-label', crop);
    if (!ro || !ro.available) {
      setText('risk-model-label', 'trained model');
      setHTML('risk-meta', '<span class="text-muted small"><i class="bi bi-info-circle me-1"></i>No 12-month risk outlook is available for ' + crop + ' (insufficient historical records).</span>');
      setHTML('risk-count-cards', '');
      setHTML('risk-table-body', '<tr><td colspan="5" class="text-muted text-center py-3">No outlook available.</td></tr>');
      setText('risk-source', '');
      setHTML('risk-takeaway', '');
      if (cropCharts.riskChart) { cropCharts.riskChart.destroy(); delete cropCharts.riskChart; }
      if (cropCharts.riskDonut) { cropCharts.riskDonut.destroy(); delete cropCharts.riskDonut; }
      return;
    }
    setText('risk-model-label', ro.model || 'trained model');

    // Metric pills
    var meta = '';
    if (ro.avg_confidence != null) {
      meta += '<span class="metric-pill"><i class="bi bi-speedometer2 text-info me-1"></i>Avg. model confidence: <strong>' + ro.avg_confidence + '%</strong></span>';
    }
    meta += '<span class="metric-pill"><i class="bi bi-bug text-danger me-1"></i>Most likely pest or disease: <strong>' + (ro.most_likely_pest || '—') + '</strong></span>';
    if (ro.growth_stage) {
      meta += '<span class="metric-pill"><i class="bi bi-flower1 text-success me-1"></i>Growth stage held at: <strong>' + ro.growth_stage + '</strong></span>';
    }
    if (ro.humidity_source) {
      meta += '<span class="metric-pill"><i class="bi bi-droplet-half text-primary me-1"></i>Weather source: <strong>' + ro.humidity_source + '</strong></span>';
    }
    setHTML('risk-meta', meta);

    // Risk-count summary cards
    var rc = ro.risk_counts || {}, rg = ro.risk_groups || {};
    function card(level, cls, badge, icon, label) {
      var months = (rg[level] && rg[level].length) ? rg[level].join(', ') : '— none —';
      return '<div class="col-12 col-md-4"><div class="rs-card rs-' + cls + ' p-3 h-100">' +
        '<div class="d-flex justify-content-between align-items-center mb-1">' +
        '<span class="badge bg-' + badge + '"><i class="bi bi-' + icon + ' me-1"></i>' + level + ' Risk</span>' +
        '<span class="rs-count">' + (rc[level] || 0) + '</span></div>' +
        '<div class="text-muted small">' + label + '</div>' +
        '<div class="rs-months mt-1 small">' + months + '</div></div></div>';
    }
    setHTML('risk-count-cards',
      card('High', 'high', 'danger', 'exclamation-octagon-fill', 'High-likelihood months (conditions favor outbreak)') +
      card('Moderate', 'mod', 'warning text-dark', 'exclamation-triangle-fill', 'Moderate-likelihood months (monitor closely)') +
      card('Low', 'low', 'success', 'check-circle-fill', 'Low-likelihood months (conditions not favorable)'));

    // Risk-level bar through the year
    makeCropChart('riskChart', {
      type: 'bar',
      data: { labels: ro.labels || [], datasets: [{
        label: 'Risk level', data: ro.sev_values || [], borderRadius: 4, maxBarThickness: 40,
        backgroundColor: (ro.sev_values || []).map(function (v) { return SEV_RISK_COLOR[v] || '#6c757d'; }) }] },
      options: { responsive: true, maintainAspectRatio: false,
        plugins: { legend: { display: false }, tooltip: { callbacks: { label: function (c) {
          return (ro.sev_labels[c.dataIndex] || '—') + ' risk — ' + (ro.pests[c.dataIndex] || '—') +
                 ' (outbreak: ' + (ro.outbreak_flags[c.dataIndex] || '—') + ')'; } } } },
        scales: { x: { grid: { display: false } },
          y: { beginAtZero: true, max: 3, title: { display: true, text: 'Risk level' },
               ticks: { stepSize: 1, callback: function (v) { return { 1: 'Low', 2: 'Moderate', 3: 'High' }[v] || ''; } } } } }
    });

    // Risk distribution donut
    makeCropChart('riskDonut', {
      type: 'doughnut',
      data: { labels: ['High', 'Moderate', 'Low'], datasets: [{
        data: [rc.High || 0, rc.Moderate || 0, rc.Low || 0],
        backgroundColor: ['#dc3545', '#ffc107', '#198754'], borderColor: '#fff', borderWidth: 2 }] },
      options: { responsive: true, maintainAspectRatio: false, cutout: '60%',
        plugins: { legend: { position: 'bottom', labels: { boxWidth: 12, font: { size: 11 } } },
          tooltip: { callbacks: { label: function (c) {
            return c.label + ': ' + c.parsed + ' month' + (c.parsed === 1 ? '' : 's'); } } } } }
    });

    // Month-by-month table
    var body = '';
    (ro.rows || []).forEach(function (r) {
      var badge = BADGE_FOR[r.risk] || 'secondary';
      var occ = r.outbreak === 'Yes'
        ? '<span class="occ-yes"><i class="bi bi-exclamation-circle"></i> Favorable</span>'
        : '<span class="occ-no"><i class="bi bi-dash-circle"></i> Not favorable</span>';
      var riskCls = r.risk === 'High' ? 'risk-high' : (r.risk === 'Moderate' ? 'risk-mod' : 'risk-low');
      var conf = (r.confidence != null)
        ? '<div class="conf-wrap" title="How sure the model is about this prediction">' +
          '<div class="conf-bar"><div class="conf-fill ' + riskCls + '" style="width:' + r.confidence + '%"></div></div>' +
          '<span class="conf-num">' + r.confidence + '%</span></div>'
        : '<span class="text-muted small">—</span>';
      body += '<tr><td class="fw-semibold">' + r.month + '</td><td>' + r.pest + '</td>' +
        '<td class="text-center">' + occ + '</td>' +
        '<td class="text-center"><span class="badge bg-' + badge + '">' + r.risk + '</span></td>' +
        '<td class="text-end">' + conf + '</td></tr>';
    });
    setHTML('risk-table-body', body || '<tr><td colspan="5" class="text-muted text-center py-3">No monthly rows.</td></tr>');

    setText('risk-source', ro.source || '');

    // Plain-language takeaway
    var takeaway;
    if (rg.High && rg.High.length) {
      takeaway = 'The highest-likelihood months are ' + rg.High.join(', ') + ', when conditions most favor a ' +
        (ro.most_likely_pest || 'pest or disease') + ' outbreak in ' + crop + '. Scout those months most closely.';
    } else if (rg.Moderate && rg.Moderate.length) {
      takeaway = 'No month reaches High likelihood for ' + crop + ' — conditions stay Low to Moderate, peaking in ' +
        rg.Moderate.join(', ') + '. Maintain routine monitoring with extra attention those months.';
    } else {
      takeaway = 'Conditions stay at Low likelihood across the year for ' + crop + ' — maintain routine weekly monitoring.';
    }
    setHTML('risk-takeaway', '<i class="bi bi-lightbulb-fill me-1"></i><strong>Key takeaway:</strong> ' + takeaway);
  }

  // Trend Direction (Linear Regression) + Seasonal Projection (SARIMA) on MONTHLY
  // OBSERVATION FREQUENCY (records/month) for every crop — same metric, never
  // Area_Affected. Rendered client-side from the crop-modules endpoint so the
  // modules follow the Crop + Pest filters, with a transparent Forecast Scope
  // panel. No model is retrained and no runtime synthetic data is generated.
  function renderForecastScope(fc, crop) {
    var sc = (fc && fc.scope) || {};
    var badgeCls = { original: 'success', expanded: 'warning text-dark', insufficient: 'danger', needs_confirmation: 'warning text-dark' };
    var badgeTxt = { original: 'Original scope', expanded: 'Expanded scope', insufficient: 'Insufficient data', needs_confirmation: 'Confirmation needed' };
    var b = sc.badge || 'expanded';
    var badge = $('fc-scope-badge');
    if (badge) { badge.className = 'badge bg-' + (badgeCls[b] || 'secondary'); badge.textContent = badgeTxt[b] || '—'; }

    // ── Explicit broaden prompt (Part 2): no silent widening of the Pest filter ──
    if (b === 'needs_confirmation') {
      var detail = $('fc-scope-detail');
      if (detail) {
        detail.innerHTML =
          '<div class="alert alert-warning border mb-0">' +
            '<div class="fw-semibold mb-1"><i class="bi bi-exclamation-triangle-fill me-1"></i>Insufficient monthly history for this outbreak-specific projection.</div>' +
            '<div class="small mb-2">' + escKeepStrong((fc.lr_forecast && fc.lr_forecast.reason) || 'This selection is too thin to forecast.') + '</div>' +
            '<div class="small mb-2 text-muted">The crop-level basis would be <strong>' + esc(sc.broaden_to || crop) + '</strong>. Your scope is never changed without this confirmation.</div>' +
            '<button type="button" class="btn btn-sm btn-warning" id="fc-broaden"><i class="bi bi-arrows-angle-expand me-1"></i>Use ' + esc(crop) + ' Crop-Level Forecast</button>' +
          '</div>';
        var fb = $('fc-broaden');
        if (fb) fb.addEventListener('click', confirmBroadenForecast);
      }
      var eff = $('fc-scope-effective');
      if (eff) eff.textContent = 'Basis: ' + (sc.effective || '—') +
        (sc.n_active != null ? ' · ' + sc.n_active + ' active months / ' + sc.n_months + ' total' : '');
      return;   // skip the normal scope detail render until the user confirms
    }
    setText('fc-scope-effective',
      'Basis: ' + (sc.effective || '—') +
      (sc.n_active != null ? ' · ' + sc.n_active + ' active months / ' + sc.n_months + ' total' : ''));

    var req = (sc.requested || []).filter(function (r) { return r.value && r.value !== 'All'; })
      .map(function (r) { return r.label + ' = ' + r.value; });
    var html = '<div><strong>Requested filters:</strong> ' + (req.length ? req.join(', ') : 'Crop = ' + crop + ' (no extra filters)') + '</div>';
    html += '<div class="mt-1"><strong>Projection uses:</strong> ' +
      (sc.effective_filters
        ? (sc.effective_filters.crop + (sc.effective_filters.pest && sc.effective_filters.pest !== 'All'
            ? ' · ' + sc.effective_filters.pest : ' · all pests and diseases'))
        : crop) +
      ' — monthly observation frequency (records/month).</div>';
    if (sc.dropped && sc.dropped.length) {
      html += '<div class="mt-1 text-secondary"><i class="bi bi-arrows-angle-expand me-1"></i>Broadened automatically (no synthetic data created): ' +
        sc.dropped.map(function (d) { return '<strong>' + d.filter + (d.value && d.value !== 'All' ? ' (' + d.value + ')' : '') + '</strong> — ' + d.reason; }).join('; ') + '.</div>';
    }
    // Academic-honesty disclosure: real vs synthetic vs total observations for this
    // crop's training/analytics table (objective: full transparency on every page).
    var pv = (fc && fc.provenance) || {};
    if (pv.n_total != null) {
      html += '<div class="mt-1 text-secondary"><i class="bi bi-shield-check me-1"></i>' +
        'Dataset for ' + crop + ': <strong>' + fcInt(pv.n_real) + '</strong> real field observation' +
        (pv.n_real === 1 ? '' : 's') + ' + <strong>' + fcInt(pv.n_synth) +
        '</strong> synthetic (rule-labelled over real NASA POWER weather) = <strong>' +
        fcInt(pv.n_total) + '</strong> total observations' +
        (pv.year_range ? ' (' + pv.year_range + ')' : '') + '.</div>';
    }
    setHTML('fc-scope-detail', html);
  }

  /* ── Plain-language forecast helpers ──────────────────────────────────────
   * PRESENTATION ONLY. Nothing below recomputes, rescales or re-rounds a
   * forecast value; every helper reads what the API already returned.
   * ──────────────────────────────────────────────────────────────────────── */

  /* Expand a "Mmm" / "Mmm YYYY" label to the full month name. The server emits
   * MONTH_ABBR for the exploratory series and MONTH_FULL for the approved
   * package; this brings the two into line CLIENT-SIDE so src/analytics.py, the
   * stored forecast versions and the markdown exports stay byte-identical.
   * Anything unrecognised passes straight through. */
  function fullMonth(label) {
    var raw = String(label === null || label === undefined ? '' : label).trim();
    if (!raw) return raw;
    var parts = raw.split(/\s+/);
    var i = MONTHS.indexOf(parts[0]);
    if (i === -1) return raw;
    parts[0] = MONTHS_FULL[i];
    return parts.join(' ');
  }

  /* A percentage rendered at the precision it deserves: one decimal while it is
   * small enough for the decimal to carry information, whole numbers above. */
  function pctText(v) {
    return (v < 10 ? Math.round(v * 10) / 10 : Math.round(v)) + '%';
  }

  /* Derive the busy scouting window FROM THE PROJECTION, never hardcoded:
   * average every calendar month across the horizon, then take the contiguous
   * (wrap-around) run of months around the peak that sits at or above the
   * horizon average. Returns null when the horizon does not cover a full year
   * or when the run spans almost the whole year — in that case it carries no
   * planning information and the caller omits the sentence rather than print a
   * window that is not in the data. */
  function _busyWindow(labels, values) {
    var sum = [], cnt = [], k;
    for (k = 0; k < 12; k++) { sum.push(0); cnt.push(0); }
    (labels || []).forEach(function (lab, i) {
      var mi = MONTHS.indexOf(String(lab).split(/\s+/)[0]);
      var v = parseFloat((values || [])[i]);
      if (mi === -1 || !isFinite(v)) return;
      sum[mi] += v; cnt[mi] += 1;
    });
    var prof = [];
    for (k = 0; k < 12; k++) { if (!cnt[k]) return null; prof.push(sum[k] / cnt[k]); }
    var mean = prof.reduce(function (a, b) { return a + b; }, 0) / 12;
    var peakIdx = 0;
    for (k = 1; k < 12; k++) { if (prof[k] > prof[peakIdx]) peakIdx = k; }
    if (!(prof[peakIdx] >= mean)) return null;
    var start = peakIdx, end = peakIdx, span = 1;
    while (span < 12 && prof[(start + 11) % 12] >= mean) { start = (start + 11) % 12; span++; }
    while (span < 12 && prof[(end + 1) % 12] >= mean) { end = (end + 1) % 12; span++; }
    if (span >= 11) return null;
    return span === 1 ? MONTHS_FULL[peakIdx]
                      : MONTHS_FULL[start] + '–' + MONTHS_FULL[end];
  }

  /* Join a list into readable prose: "A", "A and B", "A, B and C". */
  function _prose(list) {
    if (list.length <= 1) return list[0] || '';
    return list.slice(0, -1).join(', ') + ' and ' + list[list.length - 1];
  }

  function _annualCards(annual, highlightYears, allYears) {
    annual = annual || []; highlightYears = highlightYears || [];
    var out = '';
    annual.forEach(function (a) {
      if (!allYears && highlightYears.indexOf(a.year) === -1) return;   // SARIMA: key years only
      var key = highlightYears.indexOf(a.year) !== -1;
      out += '<div class="col-6 col-lg"><div class="year-card' + (key ? ' key-year' : '') + ' p-3 h-100">' +
        '<div class="d-flex justify-content-between align-items-baseline">' +
        '<span class="yc-year">' + a.year + '</span>' +
        (key ? '<span class="badge bg-danger" style="font-size:.6rem;">key year</span>'
             : '<span class="badge bg-light text-dark border" style="font-size:.6rem;">forecast</span>') +
        '</div>' +
        '<div class="text-muted small mt-2">Projected observations</div>' +
        '<div class="yc-val">' + fcInt(a.total) + ' <span class="fs-6 fw-normal text-muted">records</span></div>' +
        '<div class="text-muted small mt-1">Busiest month: <strong>' + fullMonth(a.peak_month) + '</strong> · avg ' + fcInt(a.mean) + ' records/month</div>' +
        '<div class="text-muted small mt-1" data-bs-toggle="tooltip" title="' + DEMO_TIP +
        '"><i class="bi bi-info-circle me-1"></i>Demonstration projection</div>' +
        '</div></div>';
    });
    return out;
  }

  function renderLR(lr, meta, crop) {
    var avail = $('lr-available'), un = $('lr-unavailable');
    if (!lr || !lr.available) {
      if (avail) avail.classList.add('d-none');
      if (un) { un.classList.remove('d-none'); un.innerHTML = '<i class="bi bi-info-circle me-1"></i>' + (lr && lr.reason ? lr.reason : 'Trend projection unavailable for the current selection — there are too few pest and disease observation records to read a trend from.'); }
      if (cropCharts.lrChart) { cropCharts.lrChart.destroy(); delete cropCharts.lrChart; }
      return;
    }
    if (avail) avail.classList.remove('d-none');
    if (un) un.classList.add('d-none');
    setHTML('lr-annual', _annualCards(lr.fcast_annual, meta.highlight_years, true));
    initTooltipsIn('lr-annual');
    setHTML('lr-pills',
      '<span class="metric-pill">Average change: <strong>' + lr.trend_per_month + '</strong> records/month per month</span>' +
      '<span class="metric-pill">Forecast length: <strong>' + lr.periods + '</strong> months</span>');
    setHTML('lr-tech',
      '<span class="metric-pill">Method: <strong>Linear Regression</strong> (trend + seasonal terms)</span>' +
      '<span class="metric-pill">In-sample R²: <strong>' + lr.r2_insample + '</strong></span>');
    setText('lr-table-range', '(' + (meta.fcast_start_year || '') + '–' + (meta.fcast_end_year || '') + ')');
    var body = '';
    (lr.fcast_labels || []).forEach(function (lab, i) {
      body += '<tr><td>' + lab + '</td><td class="text-end fw-semibold text-primary">' + fcInt(lr.fcast_values[i]) + '</td></tr>';
    });
    setHTML('lr-table-body', body);
    // -- Trend takeaway ---------------------------------------------------
    // The previous test was `trend_per_month > 0 / < 0 / === 0`. A slope is
    // never EXACTLY zero on real data, so the level branch was unreachable and
    // a drift of a fraction of a record per month was announced as an upward
    // trend. Judge the trend by MAGNITUDE instead: the drift over one year, as
    // a percentage of the mean of the recorded series. Below FLAT_PCT the
    // movement is not worth acting on and we say so.
    //
    // Presentation only — trend_per_month and every projected value are
    // printed exactly as the API returned them.
    var FLAT_PCT = 10;
    var peak = fullMonth((lr.peak_label || '').split(' ')[0]) || 'the same month';
    var hist = lr.hist_values || [];
    var baselineMean = hist.length
      ? hist.reduce(function (a, b) { return a + (parseFloat(b) || 0); }, 0) / hist.length
      : 0;
    // A FIXED 12-month window, never lr.periods. The slope is a property of the
    // recorded data; the horizon dropdown is a viewing choice. Multiplying by the
    // selected horizon made the same slope read "roughly level, 2%" at 12 months
    // and "gradually upward, 13%" at 60 — a verdict that came from the UI rather
    // than the data. Expressed per year, it is the same number at every horizon.
    var drift = Math.abs((parseFloat(lr.trend_per_month) || 0) * 12);
    var driftPct = baselineMean > 0 ? (drift / baselineMean) * 100 : null;
    var busy = _busyWindow(lr.fcast_labels, lr.fcast_values);
    var scouting = busy ? ' Plan scouting and staffing for ' + busy + '.' : '';
    var rhythm = ' What matters is the seasonal rhythm: activity peaks around ' +
      peak + ' every year.' + scouting;
    var lead;
    if (driftPct === null) {
      lead = crop + ' pest and disease reporting keeps a clear seasonal rhythm.' +
        ' Activity peaks around ' + peak + ' every year.' + scouting;
    } else if (driftPct < FLAT_PCT) {
      lead = crop + ' pest and disease reporting has stayed roughly level over the record — ' +
        'it drifts about ' + pctText(driftPct) + ' per year, too small to act on.' + rhythm;
    } else {
      lead = crop + ' pest and disease reporting trends gradually ' +
        (lr.trend_per_month > 0 ? 'upward' : 'downward') + ' over the record — ' +
        'it drifts about ' + pctText(driftPct) + ' per year.' + rhythm;
    }
    setHTML('lr-takeaway',
      '<i class="bi bi-lightbulb-fill me-1"></i><strong>Key takeaway:</strong> ' + lead);

    var n = lr.hist_values.length, m = lr.fcast_values.length;
    var labels = lr.hist_labels.concat(lr.fcast_labels);
    var histLine = lr.hist_values.concat(new Array(m).fill(null));
    var fitLine = lr.fitted_values.concat(new Array(m).fill(null));
    var fcLine = new Array(n).fill(null).concat(lr.fcast_values);
    if (n > 0) fcLine[n - 1] = lr.hist_values[n - 1];
    makeCropChart('lrChart', {
      type: 'line', plugins: [forecastRegion],
      data: { labels: labels, datasets: [
        { label: 'Recorded Observations', data: histLine, borderColor: '#198754', backgroundColor: 'rgba(25,135,84,.10)', borderWidth: 2, tension: .25, pointRadius: 1.5, fill: true },
        { label: 'Trend Line', data: fitLine, borderColor: '#0d6efd', borderDash: [6, 4], borderWidth: 2, pointRadius: 0, tension: .25, fill: false },
        { label: 'Future Projection', data: fcLine, borderColor: '#fd7e14', borderWidth: 2.5, pointRadius: 2, pointBackgroundColor: '#fd7e14', tension: .25, fill: false } ] },
      options: { responsive: true, maintainAspectRatio: false, interaction: { mode: 'index', intersect: false },
        plugins: { legend: { position: 'bottom', labels: { boxWidth: 12, font: { size: 11 } } },
          tooltip: { callbacks: { label: function (c) { return c.dataset.label + ': ' + (c.parsed.y == null ? '—' : c.parsed.y + ' records'); } } },
          forecastRegion: { startIndex: n, label: 'Forecast starts here', fill: 'rgba(253,126,20,.06)', labelBg: 'rgba(253,126,20,.92)' } },
        scales: { x: { ticks: { maxTicksLimit: 12, autoSkip: true, font: { size: 10 } }, grid: { display: false } },
          y: { beginAtZero: true, title: { display: true, text: 'Observation Frequency (records/month)' } } } }
    });
  }

  function renderSARIMA(sa, meta, crop) {
    var avail = $('sa-available'), un = $('sa-unavailable');
    setText('sa-title-range', '(' + (meta.fcast_start || '') + ' → ' + (meta.fcast_end || '') + ')');
    if (!sa || !sa.available) {
      if (avail) avail.classList.add('d-none');
      if (un) { un.classList.remove('d-none'); un.innerHTML = '<i class="bi bi-info-circle me-1"></i>' + (sa && (sa.reason || sa.error) ? (sa.reason || sa.error) : 'Seasonal projection unavailable for the current selection — there are too few pest and disease observation records to read a seasonal pattern from.'); }
      if (cropCharts.sarimaChart) { cropCharts.sarimaChart.destroy(); delete cropCharts.sarimaChart; }
      return;
    }
    if (avail) avail.classList.remove('d-none');
    if (un) un.classList.add('d-none');
    // All years in the selected horizon — the horizon is now an explicit user
    // choice, so both tabs summarise exactly the window that was asked for
    // (key years are still badged, they are just no longer the only cards).
    setHTML('sa-annual', _annualCards(sa.fcast_annual, meta.highlight_years, true));
    initTooltipsIn('sa-annual');
    // -- Long-horizon compounding caveat ---------------------------------
    // A differenced SARIMA has no long-run mean, so a mild recent uptrend
    // compounds without bound: past ~24 months the later year cards can climb
    // well beyond anything the record contains. Nothing is clamped, hidden or
    // recomputed here -- the note only tells the reader how to read numbers
    // that are printed exactly as the model produced them. The ceiling is read
    // from the recorded series the panel already holds rather than hardcoded,
    // so it cannot go stale if the dataset changes.
    var histMax = (sa.hist_values || []).reduce(function (mx, v) {
      var n = parseFloat(v);
      return isFinite(n) && n > mx ? n : mx;
    }, 0);
    setText('sa-hist-max', fcInt(histMax));
    show('sa-longhorizon', _expHorizon > 24 && histMax > 0);
    setHTML('sa-pills', '<span class="metric-pill">Forecast length: <strong>' + sa.periods + '</strong> months</span>');
    setHTML('sa-tech',
      '<span class="metric-pill">Model: SARIMAX <strong>' + sa.order + '</strong></span>' +
      '<span class="metric-pill">AIC: <strong>' + sa.aic + '</strong></span>');
    // -- Month-by-month table, with low-confidence rows flagged ------------
    // PURE PRESENTATION. Every estimate and every bound is printed exactly as
    // the model produced it; no row is hidden, reordered or rewritten. A row is
    // flagged when its lower bound sits on the zero floor (the interval ran
    // negative and src/analytics.py clipped it) or when the interval is more
    // than twice the estimate itself — either way the month cannot carry a
    // specific count.
    var body = '', narrow = [], anyZeroFloor = false, nFlagged = 0;
    (sa.fcast_labels || []).forEach(function (lab, i) {
      var lo = parseFloat(sa.lower[i]), hi = parseFloat(sa.upper[i]);
      var mid = parseFloat(sa.fcast_values[i]);
      var zeroFloor = lo === 0;
      var wide = isFinite(mid) && mid > 0 && (hi - lo) / mid > 2;
      var lowConf = zeroFloor || wide;
      if (zeroFloor) anyZeroFloor = true;
      if (lowConf) {
        nFlagged += 1;
      } else {
        var mn = fullMonth(String(lab).split(' ')[0]);
        if (narrow.indexOf(mn) === -1) narrow.push(mn);
      }
      body += '<tr' + (lowConf ? ' class="fc-low-conf"' : '') + '><td>' + lab +
        '</td><td class="text-end fw-semibold text-danger">' + fcInt(sa.fcast_values[i]) +
        '</td><td class="text-end text-muted small">' + fcInt(sa.lower[i]) + '–' + fcInt(sa.upper[i]) +
        (lowConf ? ' <span class="badge bg-light text-secondary border fw-normal fc-flag">wide range</span>' : '') +
        '</td></tr>';
    });
    setHTML('sa-table-body', body);

    // The guidance sentence is derived from the flags above rather than fixed
    // text, because the crop, pest and horizon filters change which months
    // qualify — a hardcoded month name would be wrong on the next selection.
    var nRows = (sa.fcast_labels || []).length;
    var vague = " — treat them as 'pest and disease activity continues at a " +
      "low-to-moderate level', not as specific counts.";
    var guidance;
    if (!nRows) {
      guidance = '';
    } else if (!nFlagged) {
      guidance = 'Every projected month has a narrow enough range to plan against.';
    } else if (!narrow.length) {
      guidance = 'No month in this projection has a narrow enough range to plan against. ' +
        'They all carry wide uncertainty' + vague;
    } else {
      guidance = 'Only ' + (narrow.length > 4
          ? narrow.length + ' of the ' + nRows + ' projected months have'
          : _prose(narrow) + (narrow.length === 1 ? ' has' : ' have')) +
        ' a narrow enough range to plan against. The other months carry wide uncertainty' + vague;
    }
    setHTML('sa-range-guidance', guidance);
    show('sa-zero-note', anyZeroFloor);
    var peak = fullMonth((sa.peak_label || '').split(' ')[0]) || 'mid-year';
    setHTML('sa-takeaway', '<i class="bi bi-lightbulb-fill me-1"></i><strong>Key takeaway:</strong> ' +
      'The projection suggests ' + crop + ' observation frequency would keep its seasonal pattern, tending to peak around ' +
      peak + ' each year — useful for planning when to prepare, not a guarantee.');

    var n = sa.hist_values.length, m = sa.fcast_values.length;
    var labels = sa.hist_labels.concat(sa.fcast_labels);
    var histLine = sa.hist_values.concat(new Array(m).fill(null));
    var fcLine = new Array(n).fill(null).concat(sa.fcast_values);
    var upper = new Array(n).fill(null).concat(sa.upper);
    var lower = new Array(n).fill(null).concat(sa.lower);
    if (n > 0) { var last = sa.hist_values[n - 1]; fcLine[n - 1] = last; upper[n - 1] = last; lower[n - 1] = last; }
    makeCropChart('sarimaChart', {
      type: 'line', plugins: [forecastRegion],
      data: { labels: labels, datasets: [
        { label: 'Recorded Observations', data: histLine, borderColor: '#198754', backgroundColor: 'rgba(25,135,84,.10)', borderWidth: 2, tension: .25, pointRadius: 1.5, fill: true },
        { label: 'Likely range', data: upper, borderColor: 'rgba(220,53,69,.35)', borderWidth: 1, borderDash: [3, 3], pointRadius: 0, backgroundColor: 'rgba(220,53,69,.12)', fill: '+1', tension: .25 },
        { label: 'Lower range', data: lower, borderColor: 'rgba(220,53,69,.35)', borderWidth: 1, borderDash: [3, 3], pointRadius: 0, fill: false, tension: .25 },
        { label: 'Future Projection', data: fcLine, borderColor: '#dc3545', borderWidth: 2.5, tension: .25, pointRadius: 1.5, pointBackgroundColor: '#dc3545' } ] },
      options: { responsive: true, maintainAspectRatio: false, interaction: { mode: 'index', intersect: false },
        plugins: { legend: { position: 'bottom', labels: { boxWidth: 12, font: { size: 11 }, filter: function (item) { return !/lower/i.test(item.text); } } },
          tooltip: { callbacks: { label: function (c) { return c.dataset.label + ': ' + (c.parsed.y == null ? '—' : c.parsed.y + ' records'); } } },
          forecastRegion: { startIndex: n, label: 'Forecast starts here', fill: 'rgba(220,53,69,.05)', labelBg: 'rgba(220,53,69,.9)' } },
        scales: { x: { ticks: { maxTicksLimit: 12, autoSkip: true, font: { size: 10 } }, grid: { display: false } },
          y: { beginAtZero: true, title: { display: true, text: 'Observation Frequency (records/month)' } } } }
    });
  }

  function renderForecastModules(fc, crop) {
    renderForecastScope(fc, crop);
    var meta = (fc && fc.meta) || {};
    setText('lr-crop-label', crop);
    setText('sa-crop-label', crop);
    renderExpHorizonNote(meta);
    renderLR((fc && fc.lr_forecast) || {}, meta, crop);
    renderSARIMA((fc && fc.sarima_forecast) || {}, meta, crop);
  }

  /* ── Exploratory horizon control ───────────────────────────────────────────
   * One selector for BOTH tabs. Bootstrap only toggles the panes' visibility —
   * neither tab refetches or re-renders on show — so the selected horizon
   * survives switching between Trend Direction and Seasonal Projection with no
   * extra bookkeeping. */
  function expHorizonCaution() {
    show('exp-horizon-caution', _expHorizon > 12);
  }

  function renderExpHorizonNote(meta) {
    // The window actually returned, so the badge can never disagree with the
    // rendered points (e.g. a scope with a shorter usable history).
    var el = document.getElementById('exp-horizon-range');
    if (!el) return;
    if (meta && meta.fcast_start && meta.fcast_end) {
      el.textContent = meta.fcast_months + ' months · ' +
        meta.fcast_start + ' → ' + meta.fcast_end;
    } else {
      el.textContent = _expHorizon + ' months';
    }
  }

  function initExpHorizon() {
    var sel = document.getElementById('exp-horizon');
    if (!sel) return;
    // Requirement: a previous 60-month choice is NEVER silently retained across
    // page opens. Browsers restore <select> values on reload/back-forward, so the
    // default is re-asserted explicitly rather than trusted to the markup.
    _expHorizon = EXP_HORIZON_DEFAULT;
    sel.value = String(EXP_HORIZON_DEFAULT);
    expHorizonCaution();
    sel.addEventListener('change', function () {
      var v = parseInt(sel.value, 10);
      _expHorizon = (v === 12 || v === 24 || v === 36 || v === 60)
        ? v : EXP_HORIZON_DEFAULT;
      sel.value = String(_expHorizon);
      expHorizonCaution();
      renderExpHorizonNote(null);
      // Only the exploratory horizon changed; the filters did not. The fetch key
      // is cleared so maybeFetchCropModules' dedupe does not swallow the refetch,
      // and any confirmed broaden consent is carried over rather than re-asked.
      _lastFcKey = null;
      if (_lastFcCrop) fetchCropModules(_lastFcCrop, _lastFcFilters, _fcConfirm);
    });
  }

  // ── Master render ───────────────────────────────────────────────────────────
  function render() {
    var f = currentFilters();
    var recs = filterRecords(f);
    setText('filter-count', recs.length);
    renderPestFrequency(recs);
    renderMonthly(recs);
    renderYearly(recs);
    renderWetDry(recs);
    renderHeatmap(recs);
    renderInsights(recs, f);
    renderCompare(f);
    runMLOutlook(f);
    maybeFetchCropModules(f);
    // Barangay note: if a barangay is chosen, focus the map + panel on it.
    if (f.barangay !== 'All') { showBarangayPanel(f.barangay); focusBarangay(f.barangay); }
    else if (window.__selectedBgy && bgyGroup) { bgyGroup.resetStyle(window.__selectedBgy); window.__selectedBgy = null; }
  }

  function resetFilters() {
    ['f-crop', 'f-otype', 'f-barangay', 'f-month', 'f-year', 'f-pest'].forEach(function (id) {
      var el = $(id); if (el) el.value = 'All';
    });
    rebuildOutbreakCascade(true);
    render();
  }

  // ── Export (filtered records only) ──────────────────────────────────────────
  function filteredForExport() { return filterRecords(currentFilters()); }
  // Export the filtered OBSERVATION records (each row is one recorded observation;
  // the dataset's metric is observation frequency, so no Area_Affected column is
  // exported — consistent with the unified forecasting methodology).
  function toCSV(rows) {
    var cols = ['crop', 'year', 'month', 'pest', 'season', 'severity_label', 'temp', 'humidity', 'rainfall', 'growth_stage'];
    var lines = [cols.join(',')];
    rows.forEach(function (r) {
      lines.push(cols.map(function (c) {
        var v = r[c]; if (v == null) v = '';
        v = String(v); return /[",\n]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v;
      }).join(','));
    });
    return lines.join('\n');
  }
  function download(name, content, type) {
    var blob = new Blob([content], { type: type });
    var a = document.createElement('a');
    a.href = URL.createObjectURL(blob); a.download = name;
    document.body.appendChild(a); a.click(); document.body.removeChild(a);
  }
  function exportCSV() { download('balanga_pest_analytics_filtered.csv', toCSV(filteredForExport()), 'text/csv'); }
  function exportXLS() {
    // Excel-readable HTML table (.xls) — no external library, matches the History page approach.
    var rows = filteredForExport();
    var cols = ['crop', 'year', 'month', 'pest', 'season', 'severity_label', 'temp', 'humidity', 'rainfall', 'growth_stage'];
    var h = '<table border="1"><tr>' + cols.map(function (c) { return '<th>' + c + '</th>'; }).join('') + '</tr>';
    rows.forEach(function (r) { h += '<tr>' + cols.map(function (c) { return '<td>' + (r[c] == null ? '' : r[c]) + '</td>'; }).join('') + '</tr>'; });
    h += '</table>';
    download('balanga_pest_analytics_filtered.xls', h, 'application/vnd.ms-excel');
  }

  // ── Wire up ─────────────────────────────────────────────────────────────────
  document.addEventListener('DOMContentLoaded', function () {
    if (!$('f-crop')) return;   // interactive panel not on page
    buildFilterOptions();
    initExpHorizon();           // before the first render, so the first fetch uses 12
    $('btn-apply').addEventListener('click', render);
    $('btn-reset').addEventListener('click', resetFilters);
    // Crop drives the whole cascade; Outbreak Type drives the Specific list.
    $('f-crop').addEventListener('change', function () { rebuildOutbreakCascade(true); render(); });
    if ($('f-otype')) $('f-otype').addEventListener('change', function () { rebuildOutbreakCascade(false); render(); });
    ['f-barangay', 'f-month', 'f-year', 'f-pest'].forEach(function (id) {
      $(id).addEventListener('change', render);
    });
    $('cmp-a').addEventListener('change', function () { renderCompare(currentFilters()); });
    $('cmp-b').addEventListener('change', function () { renderCompare(currentFilters()); });
    if ($('btn-export-csv')) $('btn-export-csv').addEventListener('click', exportCSV);
    if ($('btn-export-xls')) $('btn-export-xls').addEventListener('click', exportXLS);

    // Crop quick-select — used by the "select a crop" cards and by every
    // comparison card's View Details button. Delegated, because the comparison
    // cards are re-created on each fetch.
    document.addEventListener('click', function (ev) {
      var btn = ev.target.closest ? ev.target.closest('.js-pick-crop') : null;
      if (!btn) return;
      ev.preventDefault();
      selectCrop(btn.getAttribute('data-crop'), btn.getAttribute('data-scroll-to'));
    });
    // Scroll only — changes no filter.
    if ($('btn-view-exploratory')) {
      $('btn-view-exploratory').addEventListener('click', function () {
        scrollToSection('#t-exploratory');
      });
    }

    initMap();
    render();
  });
})();
