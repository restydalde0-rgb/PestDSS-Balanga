/* ============================================================================
 * prediction_intelligence_dashboard.js — client renderer for the Prediction
 * Intelligence module (CRISP-DM Phase 5: Evaluation).
 *
 * Fetches the read-only JSON produced by app/prediction_analysis.py
 * (GET /admin/prediction-intelligence/list  and  /<id>/data) and draws the ten
 * sections with Chart.js plus HTML/CSS meters, a pipeline strip and tables.
 * Pure presentation — every number comes from the backend. Canvases are appended
 * to the DOM BEFORE new Chart() so none paint at 0×0.
 * ========================================================================== */
(function () {
  'use strict';

  var root = document.getElementById('piRoot');
  if (!root) { return; }

  var LIST_URL = root.getAttribute('data-pi-list-url');
  var DATA_BASE = root.getAttribute('data-pi-data-base'); // ends with /0/data
  var SEV_COLOR = { Low: '#198754', Moderate: '#ffc107', High: '#dc3545' };
  var GREEN = '#198754', BLUE = '#0d6efd';

  var charts = {};
  var currentId = null;

  // ── DOM helpers ─────────────────────────────────────────────────────────────
  function el(tag, cls, html) {
    var e = document.createElement(tag);
    if (cls) { e.className = cls; }
    if (html !== undefined && html !== null) { e.innerHTML = html; }
    return e;
  }
  function esc(s) {
    return String(s === null || s === undefined ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }
  function fmt(v) {
    if (v === null || v === undefined || v === '') { return '—'; }
    if (typeof v === 'number') {
      return Number.isInteger(v) ? v.toLocaleString()
        : v.toLocaleString(undefined, { maximumFractionDigits: 4 });
    }
    return esc(v);
  }
  function dataUrl(id) { return DATA_BASE.replace(/\/0\/data$/, '/' + id + '/data'); }
  function bodyOf(a) {
    var s = document.querySelector('.eda-section[data-section="' + a + '"]');
    return s ? s.querySelector('[data-section-body]') : null;
  }
  function sectionEl(a) { return document.querySelector('.eda-section[data-section="' + a + '"]'); }
  function setBadge(a, text, kind) {
    var s = sectionEl(a); if (!s) { return; }
    var b = s.querySelector('[data-section-badge]'); if (!b) { return; }
    if (!text) { b.classList.add('d-none'); return; }
    b.className = 'badge ms-2 bg-' + (kind || 'light') +
      (kind ? '-subtle text-' + kind + ' border border-' + kind : ' text-muted');
    b.textContent = text; b.classList.remove('d-none');
  }
  function unavailable(a, reason) {
    var b = bodyOf(a);
    if (b) {
      b.innerHTML = '<div class="alert alert-light border mb-0 text-muted">' +
        '<i class="bi bi-slash-circle me-2"></i>' + esc(reason || 'Not available for this prediction.') + '</div>';
    }
    setBadge(a, 'N/A', 'secondary');
  }
  function note(text) {
    return el('p', 'eda-note mt-2 mb-0', '<i class="bi bi-info-circle me-1"></i>' + esc(text));
  }
  function chartBox(id, tall) {
    var w = el('div', 'eda-chart-box' + (tall ? ' tall' : ''));
    var c = el('canvas'); c.id = id; w.appendChild(c); return w;
  }
  function makeChart(id, config) {
    var c = document.getElementById(id); if (!c) { return; }
    if (charts[id]) { charts[id].destroy(); }
    charts[id] = new Chart(c, config);
  }
  function destroyAll() {
    Object.keys(charts).forEach(function (k) { charts[k].destroy(); });
    charts = {};
  }
  function tile(lbl, val, icon, cls) {
    return el('div', 'eda-tile',
      '<div class="eda-tile-lbl"><i class="bi ' + icon + ' me-1"></i>' + esc(lbl) + '</div>' +
      '<div class="eda-tile-val ' + (cls || '') + '">' + val + '</div>');
  }
  function wrapTable(t) { var w = el('div', 'table-responsive'); w.appendChild(t); return w; }

  var GRID = { plugins: { legend: { display: false } }, responsive: true, maintainAspectRatio: false };

  // ── 1. Summary ──────────────────────────────────────────────────────────────
  function rSummary(d) {
    var b = bodyOf('summary'); b.innerHTML = '';
    if (d.stale) {
      b.appendChild(el('div', 'pi-stale mb-3', '<i class="bi bi-exclamation-triangle text-warning me-2"></i>' + esc(d.stale_note)));
    }
    b.appendChild(el('div', 'mb-2',
      '<span class="badge bg-' + esc(d.risk_style) + ' fs-6"><i class="bi bi-bug me-1"></i>' + esc(d.predicted_pest) + ' · ' + esc(d.severity) + '</span>'));
    var tiles = [
      ['Crop', esc(d.crop), 'bi-flower1', 'text-success'],
      ['Barangay', esc(d.barangay), 'bi-geo-alt'],
      ['Prediction date', esc(d.prediction_date), 'bi-calendar-check'],
      ['Predicted by', esc(d.predicted_by), 'bi-person'],
      ['Confidence', d.confidence == null ? '—' : d.confidence + '%', 'bi-speedometer2'],
      ['Target', esc(d.target), 'bi-bullseye'],
      ['Algorithm', esc(d.algorithm), 'bi-diagram-2'],
      ['Model version', '<code class="small">' + esc(d.model_version || '—') + '</code>', 'bi-tag'],
      ['Dataset', esc(d.dataset), 'bi-database'],
      ['Dataset fingerprint', '<code class="small">' + esc(d.dataset_fingerprint || '—') + '</code>', 'bi-fingerprint'],
    ];
    var row = el('div', 'row g-2');
    tiles.forEach(function (t) {
      var col = el('div', 'col-6 col-md-4 col-lg-3');
      col.appendChild(tile(t[0], t[1], t[2], t[3]));
      row.appendChild(col);
    });
    b.appendChild(row);
    setBadge('summary', d.severity, d.risk_style);
  }

  // ── 2. Explanation ──────────────────────────────────────────────────────────
  function rExplanation(d) {
    var b = bodyOf('explanation'); b.innerHTML = '';
    if (!d.available) { unavailable('explanation'); return; }
    var ul = el('ul', 'pi-explain', d.bullets.map(function (x) { return '<li>' + esc(x) + '</li>'; }).join(''));
    b.appendChild(ul);
    if (d.seasonal_context) {
      b.appendChild(el('div', 'p-2 px-3 rounded eda-insight small mt-2',
        '<i class="bi bi-cloud-sun text-success me-2"></i>' + esc(d.seasonal_context)));
    }
    b.appendChild(note(d.note));
    setBadge('explanation', d.bullets.length + ' reasons', 'success');
  }

  // ── 3. Feature contribution ─────────────────────────────────────────────────
  function rContribution(d) {
    var b = bodyOf('contribution'); b.innerHTML = '';
    if (!d.available) { unavailable('contribution'); return; }
    b.appendChild(el('div', 'small fw-semibold text-muted mb-1', 'Model feature importance (Pest model)'));
    b.appendChild(chartBox('piFI'));
    // Context values for this prediction
    var ctx = d.context || {};
    var chips = Object.keys(ctx).map(function (k) {
      return '<span class="badge bg-light text-dark border me-1 mb-1">' + esc(k) + ': <span class="pi-ctx-val">' + esc(ctx[k]) + '</span></span>';
    }).join('');
    b.appendChild(el('div', 'mt-3', '<div class="small fw-semibold text-muted mb-1">This prediction\'s inputs</div>' + chips));
    b.appendChild(note(d.note));
    var fi = d.pest_importance;
    makeChart('piFI', {
      type: 'bar',
      data: { labels: fi.map(function (f) { return f.feature; }),
        datasets: [{ data: fi.map(function (f) { return f.importance; }),
          backgroundColor: fi.map(function (_, i) { return i === 0 ? '#146c43' : GREEN; }), borderRadius: 4 }] },
      options: Object.assign({}, GRID, { indexAxis: 'y', scales: { x: { beginAtZero: true, title: { display: true, text: 'importance' } } } })
    });
    setBadge('contribution', fi.length + ' features', 'secondary');
  }

  // ── 4. Confidence ───────────────────────────────────────────────────────────
  function rConfidence(d) {
    var b = bodyOf('confidence'); b.innerHTML = '';
    var conf = d.confidence == null ? 0 : d.confidence;
    var cls = d.band === 'High' ? 'pi-conf-high' : d.band === 'Moderate' ? 'pi-conf-mod' : 'pi-conf-low';
    b.appendChild(el('div', 'mb-1 small fw-semibold text-muted', 'Recorded confidence'));
    var track = el('div', 'pi-conf-track mb-2');
    var fill = el('div', 'pi-conf-fill ' + cls, (d.confidence == null ? '—' : d.confidence + '%'));
    fill.style.width = Math.max(conf, 6) + '%';
    track.appendChild(fill); b.appendChild(track);
    b.appendChild(el('div', 'mb-2', '<span class="badge bg-light text-dark border">' + esc(d.band) + ' confidence</span>'));
    b.appendChild(el('div', 'small text-muted', esc(d.interpretation)));
    // OOD
    if (d.ood && d.ood.length) {
      b.appendChild(el('div', 'p-2 px-3 rounded mt-2 pi-stale',
        '<i class="bi bi-exclamation-triangle text-warning me-2"></i>' + esc(d.ood_note) +
        '<div class="small mt-1">' + d.ood.map(function (o) {
          return '<code>' + esc(o.feature) + '</code> = ' + fmt(o.value) + ' (train range ' + fmt(o.min) + '–' + fmt(o.max) + ')';
        }).join(' · ') + '</div>'));
    } else {
      b.appendChild(el('div', 'small text-success mt-2', '<i class="bi bi-check-circle me-1"></i>' + esc(d.ood_note)));
    }
    b.appendChild(note(d.reliability_note));
    setBadge('confidence', d.band, d.band === 'High' ? 'success' : d.band === 'Low' ? 'danger' : 'warning');
  }

  // ── 5. Similar records ──────────────────────────────────────────────────────
  function rSimilar(d) {
    var b = bodyOf('similar'); b.innerHTML = '';
    if (!d.available) { unavailable('similar', d.reason); return; }
    b.appendChild(el('div', 'small text-muted mb-2',
      'Nearest historical rows in the prepared training table. Agreement with this prediction: <strong>' + esc(d.agreement) + '</strong>.'));
    var t = el('table', 'table table-sm align-middle mb-0');
    t.appendChild(el('thead', 'table-light',
      '<tr><th>Year</th><th>Pest / Disease</th><th>Severity</th><th class="text-end">Temp</th>' +
      '<th class="text-end">Humidity</th><th class="text-end">Rainfall</th><th>Stage</th><th style="width:16%">Similarity</th></tr>'));
    var tb = el('tbody');
    d.records.forEach(function (r) {
      var sc = SEV_COLOR[r.severity] ? '' : '';
      tb.appendChild(el('tr', null,
        '<td>' + fmt(r.year) + '</td>' +
        '<td>' + esc(r.pest) + '</td>' +
        '<td>' + (r.severity ? '<span class="badge bg-' + ({Low:'success',Moderate:'warning',High:'danger'}[r.severity] || 'secondary') + '-subtle text-' + ({Low:'success',Moderate:'warning',High:'danger'}[r.severity] || 'secondary') + ' border">' + esc(r.severity) + '</span>' : '—') + '</td>' +
        '<td class="text-end">' + fmt(r.temp) + '</td>' +
        '<td class="text-end">' + fmt(r.humidity) + '</td>' +
        '<td class="text-end">' + fmt(r.rainfall) + '</td>' +
        '<td class="small">' + esc(r.growth_stage) + '</td>' +
        '<td><div class="d-flex align-items-center gap-2"><div class="pi-sim-bar flex-grow-1"><span style="width:' + r.similarity + '%"></span></div><span class="small">' + r.similarity + '%</span></div></td>'));
    });
    t.appendChild(tb);
    b.appendChild(wrapTable(t));
    b.appendChild(note(d.note));
    setBadge('similar', d.k + ' matches', 'secondary');
  }

  // ── 6. Decision support ─────────────────────────────────────────────────────
  function rDecision(d) {
    var b = bodyOf('decision'); b.innerHTML = '';
    b.appendChild(el('div', 'mb-2',
      '<span class="badge bg-' + esc(d.risk_style) + '"><i class="bi bi-bug me-1"></i>' + esc(d.pest) + ' · ' + esc(d.severity) + '</span>'));
    d.recommendations.forEach(function (r) {
      b.appendChild(el('div', 'pi-rec', '<i class="bi bi-check2-circle text-success me-2"></i>' + esc(r)));
    });
    if (d.expert_guidance) {
      b.appendChild(el('div', 'mt-2', '<div class="small fw-semibold text-muted mb-1">Documented expert guidance</div>' +
        '<div class="small text-muted">' + esc(d.expert_guidance) + '</div>'));
    }
    b.appendChild(el('div', 'pi-disclaimer mt-3', '<i class="bi bi-info-circle me-2"></i>' + esc(d.disclaimer)));
    setBadge('decision', d.recommendations.length + ' actions', d.risk_style);
  }

  // ── 7. Reliability ──────────────────────────────────────────────────────────
  function rReliability(d) {
    var b = bodyOf('reliability'); b.innerHTML = '';
    if (!d.available) { unavailable('reliability', d.reason); return; }
    var t = el('table', 'table table-sm align-middle mb-0');
    t.appendChild(el('thead', 'table-light', '<tr><th>Sub-model</th><th class="text-end">Accuracy</th><th class="text-end">CV mean</th><th class="text-end">CV std</th><th>Assessment</th></tr>'));
    var tb = el('tbody');
    function pct(v) { return v == null ? '—' : (v * 100).toFixed(1) + '%'; }
    Object.keys(d.models).forEach(function (k) {
      var m = d.models[k];
      tb.appendChild(el('tr', null,
        '<td>' + esc(k.charAt(0).toUpperCase() + k.slice(1)) + '</td>' +
        '<td class="text-end">' + pct(m.accuracy) + '</td>' +
        '<td class="text-end">' + pct(m.cv_mean) + '</td>' +
        '<td class="text-end">' + pct(m.cv_std) + '</td>' +
        '<td class="small">' + esc(m.verdict || '—') + '</td>'));
    });
    t.appendChild(tb);
    b.appendChild(wrapTable(t));
    if (d.limitations && d.limitations.length) {
      b.appendChild(el('div', 'small fw-semibold text-muted mt-3 mb-1', 'Model & dataset limitations'));
      b.appendChild(el('ul', 'small text-muted mb-0', d.limitations.map(function (x) { return '<li>' + esc(x) + '</li>'; }).join('')));
    }
    b.appendChild(note(d.note));
    setBadge('reliability', d.algorithm, 'secondary');
  }

  // ── 8. Lineage ──────────────────────────────────────────────────────────────
  function rLineage(d) {
    var b = bodyOf('lineage'); b.innerHTML = '';
    var strip = el('div', 'dp-pipeline');
    d.stages.forEach(function (name, i) {
      var active = i === 4; // "Prediction"
      var node = el('div', 'dp-stage');
      if (active) { node.style.borderColor = '#198754'; node.style.background = '#e9f7ef'; }
      node.innerHTML = '<div class="dp-stage-name">' + (i + 1) + '. ' + esc(name) + '</div>' +
        (active ? '<span class="badge bg-success-subtle text-success border border-success dp-stage-badge mt-1">recorded</span>' : '');
      strip.appendChild(node);
    });
    b.appendChild(strip);
    b.appendChild(el('div', 'small text-muted mt-2',
      'Model version <code>' + esc(d.model_version || '—') + '</code> · dataset fingerprint <code>' + esc(d.dataset_fingerprint || '—') + '</code>'));
    b.appendChild(note(d.note));
    setBadge('lineage', 'CRISP-DM', 'secondary');
  }

  // ── 9. Research notes ───────────────────────────────────────────────────────
  function rResearch(d) {
    var b = bodyOf('research'); b.innerHTML = '';
    b.appendChild(el('div', 'p-3 rounded eda-insight', '<i class="bi bi-mortarboard text-success me-2"></i>' + esc(d.paragraph)));
    setBadge('research', 'academic', 'success');
  }

  // ── 10. Export ──────────────────────────────────────────────────────────────
  function rExport(d) {
    var b = bodyOf('export'); b.innerHTML = '';
    b.appendChild(el('p', 'small text-muted', 'Download a report for this prediction. No model is re-run.'));
    var wrap = el('div', 'd-flex flex-wrap gap-2');
    [['report', 'Prediction Report (Markdown)', 'bi-file-earmark-text'],
     ['csv', 'Prediction Data (CSV)', 'bi-filetype-csv']].forEach(function (k) {
      var a = el('a', 'btn btn-outline-success btn-sm', '<i class="bi ' + k[2] + ' me-1"></i>' + k[1]);
      a.href = '/admin/prediction-intelligence/' + currentId + '/export/' + k[0];
      a.setAttribute('download', '');
      wrap.appendChild(a);
    });
    b.appendChild(wrap);
    b.appendChild(note('PDF export is not available (the project has no PDF generator); Markdown and CSV are provided.'));
    setBadge('export', '2 formats', 'secondary');
  }

  // ── Orchestration ───────────────────────────────────────────────────────────
  var RENDERERS = {
    summary: rSummary, explanation: rExplanation, contribution: rContribution,
    confidence: rConfidence, similar: rSimilar, decision: rDecision,
    reliability: rReliability, lineage: rLineage, research: rResearch, export: rExport
  };

  function render(payload) {
    destroyAll();
    var s = payload.sections || {};
    Object.keys(RENDERERS).forEach(function (key) {
      var data = s[key];
      if (!data) { unavailable(key); return; }
      try { RENDERERS[key](data); }
      catch (e) {
        var b = bodyOf(key);
        if (b) { b.innerHTML = '<div class="text-danger small">Could not render this section.</div>'; }
        if (window.console) { console.error('Prediction-intelligence section "' + key + '" failed:', e); }
      }
    });
  }

  var listBox = document.getElementById('piList');
  var searchBox = document.getElementById('piSearch');
  var loading = document.getElementById('piLoading');
  var emptyBox = document.getElementById('piEmpty');
  var errBox = document.getElementById('piError');
  var sections = document.getElementById('piSections');
  var jumpNav = document.getElementById('piJumpNav');

  function renderList(items) {
    listBox.innerHTML = '';
    if (!items.length) { listBox.appendChild(el('div', 'text-muted small p-3', 'No matching predictions.')); return; }
    items.forEach(function (p) {
      var item = el('div', 'pi-pred-item' + (p.id === currentId ? ' active' : ''));
      item.setAttribute('data-id', p.id);
      var sevCls = { Low: 'success', Moderate: 'warning', High: 'danger' }[p.severity] || 'secondary';
      item.innerHTML = '<div class="d-flex justify-content-between"><span><strong>#' + p.id + '</strong> · ' + esc(p.crop_type) +
        ' — ' + esc(p.predicted_pest) + ' <span class="badge bg-' + sevCls + '-subtle text-' + sevCls + ' border">' + esc(p.severity) + '</span></span>' +
        '<span class="pi-pred-meta">' + esc(p.month_name) + '</span></div>' +
        '<div class="pi-pred-meta">' + esc(p.barangay) + ' · ' + esc(p.created_at) + ' · conf ' + fmt(p.confidence) + '%</div>';
      item.addEventListener('click', function () { select(p.id); });
      listBox.appendChild(item);
    });
  }

  function loadList(q) {
    fetch(LIST_URL + (q ? ('?q=' + encodeURIComponent(q)) : ''), { headers: { 'X-Requested-With': 'XMLHttpRequest' } })
      .then(function (r) { return r.json(); })
      .then(function (data) {
        renderList(data.predictions || []);
        if (currentId === null && data.predictions && data.predictions.length) {
          select(data.predictions[0].id);
        }
      })
      .catch(function () { listBox.innerHTML = '<div class="text-danger small p-3">Could not load predictions.</div>'; });
  }

  function select(id) {
    currentId = id;
    Array.prototype.forEach.call(listBox.querySelectorAll('.pi-pred-item'), function (it) {
      it.classList.toggle('active', parseInt(it.getAttribute('data-id'), 10) === id);
    });
    emptyBox.classList.add('d-none');
    errBox.classList.add('d-none');
    sections.classList.add('d-none');
    jumpNav.classList.add('d-none');
    loading.classList.remove('d-none');
    fetch(dataUrl(id), { headers: { 'X-Requested-With': 'XMLHttpRequest' } })
      .then(function (r) { if (!r.ok) { throw new Error('HTTP ' + r.status); } return r.json(); })
      .then(function (payload) {
        loading.classList.add('d-none');
        sections.classList.remove('d-none');
        jumpNav.classList.remove('d-none');
        render(payload);
      })
      .catch(function (e) {
        loading.classList.add('d-none');
        errBox.textContent = 'Could not load this prediction: ' + e.message;
        errBox.classList.remove('d-none');
      });
  }

  // Debounced search
  var searchTimer = null;
  searchBox.addEventListener('input', function () {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(function () { loadList(searchBox.value.trim()); }, 250);
  });

  // Jump nav
  jumpNav.querySelectorAll('a[href^="#"]').forEach(function (a) {
    a.addEventListener('click', function (ev) {
      var target = document.querySelector(a.getAttribute('href'));
      if (target) { ev.preventDefault(); target.scrollIntoView({ behavior: 'smooth', block: 'start' }); }
    });
  });

  loadList('');
})();
