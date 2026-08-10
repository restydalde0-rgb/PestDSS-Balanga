/* ============================================================================
 * research_validation_dashboard.js — client renderer for the Research Validation
 * & Reporting module (CRISP-DM Phase 6, final research layer).
 *
 * Fetches the read-only JSON produced by app/research_analysis.py
 * (GET /admin/research-validation/data) and draws the ten research sections with
 * Chart.js plus HTML/CSS timelines, a reproducibility pipeline strip and cards.
 * Pure presentation — every number comes from the backend. Canvases are appended
 * to the DOM BEFORE new Chart() so none paint at 0×0.
 * ========================================================================== */
(function () {
  'use strict';

  // Information Popover mark. The explanation text lives in
  // app/help_registry.py — this only points at a key.
  function HELP(key) {
    return '<span class="help-dot" data-help="' + key
      + '" aria-label="Explain this metric">&#9432;</span>';
  }

  var root = document.getElementById('rvRoot');
  if (!root) { return; }

  var EXPORT_BASE = root.getAttribute('data-rv-export-base'); // contains __KIND__
  var GREEN = '#198754', BLUE = '#0d6efd', ORANGE = '#fd7e14';

  var charts = {};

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
        : v.toLocaleString(undefined, { maximumFractionDigits: 2 });
    }
    return esc(v);
  }
  function pctv(v) { return (v === null || v === undefined) ? '—' : v + '%'; }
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
  function tile(lbl, val, icon, cls) {
    return el('div', 'eda-tile',
      '<div class="eda-tile-lbl"><i class="bi ' + icon + ' me-1"></i>' + esc(lbl) + '</div>' +
      '<div class="eda-tile-val ' + (cls || '') + '">' + val + '</div>');
  }
  function wrapTable(t) { var w = el('div', 'table-responsive'); w.appendChild(t); return w; }

  var GRID = { plugins: { legend: { display: false } }, responsive: true, maintainAspectRatio: false };

  // ── 1. Overview ─────────────────────────────────────────────────────────────
  function rOverview(d) {
    var b = bodyOf('overview'); b.innerHTML = '';
    var hero = el('div', 'rv-hero p-4 mb-3');
    hero.innerHTML =
      '<div class="row align-items-center g-3">' +
      '<div class="col-md-8"><div class="rv-title mb-1">' + esc(d.research_title) + '</div>' +
      '<div class="rv-badge d-inline-block me-1"><i class="bi bi-geo-alt me-1"></i>' + esc(d.study_area) + '</div>' +
      '<div class="rv-badge d-inline-block me-1"><i class="bi bi-diagram-3 me-1"></i>' + esc(d.methodology) + '</div>' +
      '<div class="rv-badge d-inline-block"><i class="bi bi-flag me-1"></i>' + esc(d.research_status) + '</div></div>' +
      '<div class="col-md-4 text-md-end"><div class="rv-score">' + d.overall_readiness + '%</div>' +
      '<div class="rv-title">Overall research readiness · System v' + esc(d.system_version) + '</div></div></div>';
    b.appendChild(hero);
    var tiles = [
      ['Datasets', fmt(d.datasets), 'bi-database'],
      ['Crops modelled', (d.crops_modelled || []).join(', '), 'bi-flower1'],
      ['Predictions on record', fmt(d.prediction_count), 'bi-cpu'],
      ['Training runs', fmt(d.training_count), 'bi-arrow-repeat'],
      ['Rice model last trained', esc((d.last_training || {}).rice), 'bi-calendar-check'],
      ['Crops model last trained', esc((d.last_training || {}).crops), 'bi-calendar-check'],
    ];
    var row = el('div', 'row g-2');
    tiles.forEach(function (t) {
      var col = el('div', 'col-6 col-md-4'); col.appendChild(tile(t[0], t[1], t[2])); row.appendChild(col);
    });
    b.appendChild(row);
    // Active model versions
    var av = d.active_model_versions || {};
    b.appendChild(el('div', 'small text-muted mt-2', 'Active model versions: ' +
      Object.keys(av).map(function (k) { return '<code>' + esc(av[k]) + '</code>'; }).join(' · ')));
    setBadge('overview', d.overall_readiness + '% ready', d.overall_readiness >= 85 ? 'success' : 'warning');
  }

  // ── 2. Provenance ───────────────────────────────────────────────────────────
  function rProvenance(d) {
    var b = bodyOf('provenance'); b.innerHTML = '';
    if (!d.available) { b.appendChild(el('div', 'text-muted', 'No datasets.')); return; }
    var row = el('div', 'row g-3');
    d.datasets.forEach(function (ds) {
      var col = el('div', 'col-md-6');
      var card = el('div', 'rv-prov');
      var pests = (ds.pests || []).slice(0, 8).map(function (p) { return '<span class="rv-chip">' + esc(p) + '</span>'; }).join('');
      var brgy = (ds.barangays || []).length ? (ds.barangays.length + ' barangay(s)') : 'city-level';
      card.innerHTML =
        '<div class="d-flex justify-content-between align-items-start mb-1"><strong>' + esc(ds.label) + '</strong>' +
        '<span class="badge bg-light text-muted">' + fmt(ds.rows) + ' rows</span></div>' +
        '<div class="small text-muted mb-1">' + esc(ds.category) + '</div>' +
        '<div class="small mb-1"><i class="bi bi-calendar-range me-1"></i>' + esc(ds.date_coverage) +
        ' · <i class="bi bi-geo-alt me-1"></i>' + esc(brgy) +
        (ds.n_pest_classes != null ? ' · ' + ds.n_pest_classes + ' classes' : '') + '</div>' +
        '<div class="small mb-1">Real / synthetic: <strong>' + fmt(ds.real_records) + '</strong> / <strong>' + fmt(ds.synthetic_records) + '</strong>' +
        ' · validity ' + pctv(ds.validity) + '</div>' +
        (pests ? '<div class="mb-1">' + pests + '</div>' : '') +
        '<div class="rv-fp"><i class="bi bi-fingerprint me-1"></i>' + esc(ds.fingerprint || '—') + '</div>';
      col.appendChild(card); row.appendChild(col);
    });
    b.appendChild(row);
    b.appendChild(note(d.note));
    setBadge('provenance', d.datasets.length + ' datasets', 'secondary');
  }

  // ── 3. Experiment history ───────────────────────────────────────────────────
  function rExperiments(d) {
    var b = bodyOf('experiments'); b.innerHTML = '';
    if (!d.available) { b.appendChild(el('div', 'text-muted', 'No versions.')); return; }
    var tl = el('div', 'mu-timeline');
    d.versions.forEach(function (v) {
      var item = el('div', 'mu-tl-item' + (v.active ? ' active' : ''));
      item.innerHTML = '<div class="mu-tl-ver">' + esc(v.version) + (v.active ? ' <span class="badge bg-success">active</span>' : '') + '</div>' +
        '<div class="small text-muted">' + esc(v.created_at) + ' · ' + esc(v.track) + ' · by ' + esc(v.trained_by || '—') +
        (v.duration ? ' · ' + esc(v.duration) : '') + '</div>' +
        (v.accuracy != null ? '<div class="small">primary accuracy ' + pctv(v.accuracy) + '</div>' : '');
      tl.appendChild(item);
    });
    b.appendChild(tl);
    b.appendChild(note(d.note));
    setBadge('experiments', d.versions.length + ' versions', 'secondary');
  }

  // ── 4. Model comparison ─────────────────────────────────────────────────────
  function rComparison(d) {
    var b = bodyOf('comparison'); b.innerHTML = '';
    if (!d.available) { b.appendChild(el('div', 'text-muted', 'No models.')); return; }
    b.appendChild(chartBox('rvCmp'));
    var t = el('table', 'table table-sm align-middle mb-0 mt-3');
    t.appendChild(el('thead', 'table-light',
      '<tr><th>Crop</th><th>Algorithm</th>' +
      '<th class="text-end">Accuracy' + HELP('accuracy') + '</th>' +
      '<th class="text-end">Precision' + HELP('precision') + '</th>' +
      '<th class="text-end">Recall' + HELP('recall') + '</th>' +
      '<th class="text-end">F1' + HELP('f1_score') + '</th>' +
      '<th class="text-end">CV mean' + HELP('cross_validation') + '</th>' +
      '<th>Confusion' + HELP('confusion_matrix') + '</th></tr>'));
    var tb = el('tbody');
    d.models.forEach(function (m) {
      tb.appendChild(el('tr', null,
        '<td><strong>' + esc(m.crop) + '</strong></td>' +
        '<td><span class="badge bg-success-subtle text-success border border-success">' + esc(m.algorithm) + '</span></td>' +
        '<td class="text-end">' + pctv(m.accuracy) + '</td>' +
        '<td class="text-end">' + pctv(m.precision) + '</td>' +
        '<td class="text-end">' + pctv(m.recall) + '</td>' +
        '<td class="text-end">' + pctv(m.f1) + '</td>' +
        '<td class="text-end">' + pctv(m.cv_mean) + ' ± ' + pctv(m.cv_std) + '</td>' +
        '<td class="small">' + esc(m.cm_summary) + '</td>'));
    });
    t.appendChild(tb); b.appendChild(wrapTable(t));
    // Strengths / weaknesses
    var row = el('div', 'row g-3 mt-1');
    d.models.forEach(function (m) {
      var col = el('div', 'col-md-4');
      col.innerHTML = '<div class="small fw-semibold text-muted mb-1">' + esc(m.crop) + '</div>' +
        '<div class="small"><span class="text-success">Strengths:</span> ' + (m.strengths || []).map(esc).join('; ') + '</div>' +
        '<div class="small"><span class="text-warning">Weaknesses:</span> ' + (m.weaknesses || []).map(esc).join('; ') + '</div>';
      row.appendChild(col);
    });
    b.appendChild(row);
    b.appendChild(note(d.note));
    makeChart('rvCmp', {
      type: 'bar',
      data: { labels: d.models.map(function (m) { return m.crop; }),
        datasets: [
          { label: 'Accuracy', data: d.models.map(function (m) { return m.accuracy; }), backgroundColor: GREEN },
          { label: 'CV mean', data: d.models.map(function (m) { return m.cv_mean; }), backgroundColor: BLUE }] },
      options: Object.assign({}, GRID, { plugins: { legend: { display: true, position: 'bottom' } },
        scales: { y: { beginAtZero: true, max: 100, title: { display: true, text: '%' } } } })
    });
    setBadge('comparison', d.models.length + ' models', 'secondary');
  }

  // ── 5. Reproducibility ──────────────────────────────────────────────────────
  function rReproducibility(d) {
    var b = bodyOf('reproducibility'); b.innerHTML = '';
    var strip = el('div', 'dp-pipeline mb-3');
    d.stages.forEach(function (name, i) {
      var node = el('div', 'dp-stage');
      node.innerHTML = '<div class="dp-stage-name">' + (i + 1) + '. ' + esc(name) + '</div>';
      strip.appendChild(node);
    });
    b.appendChild(strip);
    // Fingerprints + versions
    var fp = d.dataset_fingerprints || {};
    var t = el('table', 'table table-sm mb-3');
    var tb = el('tbody');
    Object.keys(fp).forEach(function (k) {
      tb.appendChild(el('tr', null, '<th class="w-25">' + esc(k) + ' fingerprint</th><td><code>' + esc(fp[k] || '—') + '</code></td>'));
    });
    var av = d.active_model_versions || {};
    Object.keys(av).forEach(function (k) {
      tb.appendChild(el('tr', null, '<th>' + esc(k) + ' model version</th><td><code>' + esc(av[k]) + '</code></td>'));
    });
    t.appendChild(tb); b.appendChild(wrapTable(t));
    b.appendChild(el('div', 'small fw-semibold text-muted mb-1', 'How to reproduce'));
    b.appendChild(el('ul', 'small text-muted mb-0', d.checklist.map(function (x) { return '<li>' + esc(x) + '</li>'; }).join('')));
    b.appendChild(note(d.note));
    setBadge('reproducibility', 'traceable', 'secondary');
  }

  // ── 6. Validation ───────────────────────────────────────────────────────────
  function rValidation(d) {
    var b = bodyOf('validation'); b.innerHTML = '';
    var ICON = { Passed: 'bi-check-circle-fill text-success', Warning: 'bi-exclamation-triangle-fill text-warning',
                 Failed: 'bi-x-circle-fill text-danger' };
    var style = d.score_pct >= 85 ? 'success' : d.score_pct >= 60 ? 'warning' : 'danger';
    b.appendChild(el('div', 'mb-3', '<span class="badge bg-' + style + ' fs-6">Overall readiness: ' + d.score_pct + '% (' + d.passed + '/' + d.scored + ' checks passed)</span>'));
    var box = el('div', 'border rounded p-2');
    d.checks.forEach(function (c) {
      box.appendChild(el('div', 'rv-check',
        '<span class="rv-check-icon"><i class="bi ' + (ICON[c.status] || 'bi-dot') + '"></i></span>' +
        '<span><strong>' + esc(c.name) + '</strong> <span class="badge bg-light text-muted ms-1">' + esc(c.status) + '</span>' +
        '<div class="small text-muted">' + esc(c.detail) + '</div></span>'));
    });
    b.appendChild(box);
    b.appendChild(note(d.note));
    setBadge('validation', d.score_pct + '%', style);
  }

  // ── 7. Limitations ──────────────────────────────────────────────────────────
  function rLimitations(d) {
    var b = bodyOf('limitations'); b.innerHTML = '';
    d.items.forEach(function (it) {
      b.appendChild(el('div', 'p-3 mb-2 rounded eda-limitation',
        '<div><i class="bi bi-exclamation-triangle text-warning me-2"></i><strong>' + esc(it.title) + '</strong></div>' +
        '<div class="small text-muted mt-1">' + esc(it.detail) + '</div>'));
    });
    b.appendChild(note(d.note));
    setBadge('limitations', d.items.length + ' items', 'warning');
  }

  // ── 8. Contributions ────────────────────────────────────────────────────────
  function rContributions(d) {
    var b = bodyOf('contributions'); b.innerHTML = '';
    b.appendChild(el('div', 'p-3 rounded eda-insight mb-3', '<i class="bi bi-award text-success me-2"></i>' + esc(d.paragraph)));
    b.appendChild(el('ul', 'mb-0', d.bullets.map(function (x) { return '<li>' + esc(x) + '</li>'; }).join('')));
    setBadge('contributions', d.bullets.length + ' contributions', 'success');
  }

  // ── 9. Reports (export) ─────────────────────────────────────────────────────
  function rReports(d) {
    var b = bodyOf('reports'); b.innerHTML = '';
    b.appendChild(el('p', 'small text-muted', 'Download a research report. No model is re-run.'));
    var labels = {
      research_summary: ['Research Summary', 'bi-file-earmark-text', 'Markdown'],
      dataset_summary: ['Dataset Summary', 'bi-database', 'Markdown'],
      model_summary: ['Model Summary', 'bi-diagram-2', 'Markdown'],
      validation_summary: ['Validation Summary', 'bi-shield-check', 'Markdown'],
      prediction_summary: ['Prediction Summary', 'bi-cpu', 'CSV'],
      experiment_history: ['Experiment History', 'bi-clock-history', 'CSV'],
      thesis_defense: ['Thesis Defense Summary', 'bi-mortarboard', 'Markdown']
    };
    var row = el('div', 'row g-2');
    (d.kinds || []).forEach(function (k) {
      var meta = labels[k] || [k, 'bi-download', ''];
      var col = el('div', 'col-md-6 col-lg-4');
      var a = el('a', 'btn btn-outline-success btn-sm w-100 rv-report-btn',
        '<i class="bi ' + meta[1] + ' me-1"></i>' + meta[0] + ' <span class="badge bg-light text-muted ms-1">' + meta[2] + '</span>');
      a.href = EXPORT_BASE.replace('__KIND__', encodeURIComponent(k));
      a.setAttribute('download', '');
      col.appendChild(a); row.appendChild(col);
    });
    b.appendChild(row);
    b.appendChild(note('PDF export is not available (the project has no PDF generator); Markdown and CSV are provided.'));
    setBadge('reports', (d.kinds || []).length + ' reports', 'secondary');
  }

  // ── 10. Thesis defense ──────────────────────────────────────────────────────
  function rThesis(d) {
    var b = bodyOf('thesis'); b.innerHTML = '';
    var dl = el('dl', 'rv-thesis mb-0');
    d.items.forEach(function (it) {
      dl.appendChild(el('dt', null, esc(it[0])));
      dl.appendChild(el('dd', null, esc(it[1])));
    });
    b.appendChild(dl);
    setBadge('thesis', 'defence-ready', 'success');
  }

  // ── Orchestration ───────────────────────────────────────────────────────────
  var RENDERERS = {
    overview: rOverview, provenance: rProvenance, experiments: rExperiments,
    comparison: rComparison, reproducibility: rReproducibility, validation: rValidation,
    limitations: rLimitations, contributions: rContributions, reports: rReports, thesis: rThesis
  };

  function render(payload) {
    Object.keys(charts).forEach(function (k) { charts[k].destroy(); });
    charts = {};
    var s = payload.sections || {};
    Object.keys(RENDERERS).forEach(function (key) {
      var data = s[key];
      if (!data) { return; }
      try { RENDERERS[key](data); }
      catch (e) {
        var b = bodyOf(key);
        if (b) { b.innerHTML = '<div class="text-danger small">Could not render this section.</div>'; }
        if (window.console) { console.error('Research section "' + key + '" failed:', e); }
      }
    });
  }

  var loading = document.getElementById('rvLoading');
  var errBox = document.getElementById('rvError');
  var sections = document.getElementById('rvSections');

  fetch('/admin/research-validation/data', { headers: { 'X-Requested-With': 'XMLHttpRequest' } })
    .then(function (r) { if (!r.ok) { throw new Error('HTTP ' + r.status); } return r.json(); })
    .then(function (payload) {
      loading.classList.add('d-none');
      sections.classList.remove('d-none');
      render(payload);
    })
    .catch(function (e) {
      loading.classList.add('d-none');
      errBox.textContent = 'Could not load the research report: ' + e.message;
      errBox.classList.remove('d-none');
    });

  document.querySelectorAll('.eda-jumpnav a[href^="#"]').forEach(function (a) {
    a.addEventListener('click', function (ev) {
      var target = document.querySelector(a.getAttribute('href'));
      if (target) { ev.preventDefault(); target.scrollIntoView({ behavior: 'smooth', block: 'start' }); }
    });
  });
})();
