/* ============================================================================
 * system_excellence_dashboard.js — client renderer for the System Excellence &
 * Deployment Readiness dashboard (Phase 7, Release Candidate).
 *
 * Fetches the read-only JSON produced by app/system_health.py
 * (GET /admin/system-excellence/data) and draws the ten sections with Chart.js
 * plus HTML/CSS health cards, checklists and a maintenance list.
 * Pure presentation — every number comes from the backend. Canvases are appended
 * to the DOM BEFORE new Chart() so none paint at 0×0.
 * ========================================================================== */
(function () {
  'use strict';

  var root = document.getElementById('sxRoot');
  if (!root) { return; }

  var DATA_URL = root.getAttribute('data-sx-data-url');
  var DOC_BASE = root.getAttribute('data-sx-doc-base');
  var EXPORT_BASE = root.getAttribute('data-sx-export-base');
  var GREEN = '#198754', BLUE = '#0d6efd', ORANGE = '#fd7e14', RED = '#dc3545';
  var PALETTE = ['#198754', '#0d6efd', '#fd7e14', '#dc3545', '#6610f2', '#0dcaf0', '#20c997', '#6c757d'];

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
  function chartBox(id) {
    var w = el('div', 'eda-chart-box');
    var c = el('canvas'); c.id = id; w.appendChild(c); return w;
  }
  function makeChart(id, config) {
    var c = document.getElementById(id); if (!c) { return; }
    if (charts[id]) { charts[id].destroy(); }
    charts[id] = new Chart(c, config);
  }
  function statusStyle(st) {
    return st === 'Healthy' || st === 'Passed' ? 'success'
      : st === 'Warning' ? 'warning' : st === 'Failed' ? 'danger' : 'secondary';
  }
  function statusIcon(st) {
    return st === 'Healthy' || st === 'Passed' ? 'bi-check-circle-fill text-success'
      : st === 'Warning' ? 'bi-exclamation-triangle-fill text-warning'
      : st === 'Failed' ? 'bi-x-circle-fill text-danger' : 'bi-dash-circle text-muted';
  }
  function wrapTable(t) { var w = el('div', 'table-responsive'); w.appendChild(t); return w; }

  var GRID = { plugins: { legend: { display: false } }, responsive: true, maintainAspectRatio: false };

  // ── 1. Health overview ──────────────────────────────────────────────────────
  function rHealth(d) {
    var b = bodyOf('health'); b.innerHTML = '';
    var style = d.overall === 'Healthy' ? 'ok' : d.overall === 'Warning' ? 'warn' : 'fail';
    var hero = el('div', 'sx-hero ' + style + ' p-4 mb-3');
    hero.innerHTML = '<div class="row align-items-center g-2"><div class="col"><div class="fs-5 fw-bold">Overall system health: ' + esc(d.overall) + '</div>' +
      '<div class="small opacity-75">' + d.healthy + ' of ' + d.total + ' checks healthy</div></div>' +
      '<div class="col-auto"><i class="bi bi-heart-pulse" style="font-size:2.4rem"></i></div></div>';
    b.appendChild(hero);
    var row = el('div', 'row g-2');
    d.cards.forEach(function (c) {
      var col = el('div', 'col-6 col-md-4 col-lg-3');
      col.appendChild(el('div', 'sx-card ' + esc(c.status),
        '<div class="sx-group-lbl">' + esc(c.group) + '</div>' +
        '<div class="sx-card-name"><i class="bi ' + statusIcon(c.status) + ' sx-dot ' + esc(c.status) + ' me-1"></i>' + esc(c.name) + '</div>' +
        '<div class="sx-card-detail">' + esc(c.detail) + '</div>'));
      row.appendChild(col);
    });
    b.appendChild(row);
    setBadge('health', d.overall, statusStyle(d.overall));
  }

  // ── 2. Performance ──────────────────────────────────────────────────────────
  function rPerformance(d) {
    var b = bodyOf('performance'); b.innerHTML = '';
    var row = el('div', 'row g-2 mb-3');
    d.dataset_load_ms.forEach(function (x) {
      var col = el('div', 'col-6 col-md-3');
      col.appendChild(el('div', 'eda-tile', '<div class="eda-tile-lbl"><i class="bi bi-hdd me-1"></i>' + esc(x.dataset) + ' load</div>' +
        '<div class="eda-tile-val">' + fmt(x.ms) + ' <span class="fs-6 text-muted">ms</span></div>'));
      row.appendChild(col);
    });
    b.appendChild(row);
    // Training durations
    if (d.training && d.training.length) {
      b.appendChild(el('div', 'small fw-semibold text-muted mb-1', 'Training duration history'));
      var t = el('table', 'table table-sm mb-2');
      t.appendChild(el('thead', 'table-light', '<tr><th>Task</th><th>Finished</th><th class="text-end">Duration</th><th>Status</th></tr>'));
      var tb = el('tbody');
      d.training.forEach(function (e) {
        var sc = e.status === 'Success' ? 'success' : 'danger';
        tb.appendChild(el('tr', null, '<td class="small">' + esc(e.task) + '</td><td class="small">' + esc(e.finished) + '</td>' +
          '<td class="text-end">' + (e.duration_s != null ? e.duration_s + 's' : '—') + '</td>' +
          '<td><span class="badge bg-' + sc + '-subtle text-' + sc + ' border border-' + sc + '">' + esc(e.status) + '</span></td>'));
      });
      t.appendChild(tb); b.appendChild(wrapTable(t));
    }
    // Growth charts
    var grow = el('div', 'row g-3');
    var c1 = el('div', 'col-md-6'); c1.appendChild(el('div', 'small fw-semibold text-muted mb-1', 'Prediction growth (by month)')); c1.appendChild(chartBox('sxPredGrow')); grow.appendChild(c1);
    var c2 = el('div', 'col-md-6'); c2.appendChild(el('div', 'small fw-semibold text-muted mb-1', 'Version growth (by month)')); c2.appendChild(chartBox('sxVerGrow')); grow.appendChild(c2);
    b.appendChild(grow);
    b.appendChild(note(d.request_latency_note));
    makeChart('sxPredGrow', { type: 'line', data: { labels: d.prediction_growth.labels, datasets: [{ data: d.prediction_growth.counts, borderColor: BLUE, backgroundColor: 'rgba(13,110,253,.1)', fill: true, tension: .25, pointRadius: 2 }] }, options: Object.assign({}, GRID, { scales: { y: { beginAtZero: true } } }) });
    makeChart('sxVerGrow', { type: 'bar', data: { labels: d.version_growth.labels, datasets: [{ data: d.version_growth.counts, backgroundColor: GREEN, borderRadius: 4 }] }, options: Object.assign({}, GRID, { scales: { y: { beginAtZero: true } } }) });
    setBadge('performance', d.avg_dataset_load_ms + ' ms avg', 'secondary');
  }

  // ── generic checklist renderer (integrity / diagnostics) ────────────────────
  function renderChecklist(anchor, d, scoreLabel) {
    var b = bodyOf(anchor); b.innerHTML = '';
    b.appendChild(el('div', 'mb-2', '<span class="badge bg-' + statusStyle(d.overall) + ' fs-6">' + esc(d.overall) +
      ' · ' + d.passed + '/' + d.total + ' passed</span>'));
    var box = el('div', 'border rounded p-2');
    d.checks.forEach(function (c) {
      box.appendChild(el('div', 'sx-check',
        '<span class="sx-check-icon"><i class="bi ' + statusIcon(c.status) + '"></i></span>' +
        '<span><strong>' + esc(c.name) + '</strong> <span class="badge bg-light text-muted ms-1">' + esc(c.status) + '</span>' +
        '<div class="small text-muted">' + esc(c.detail) + '</div></span>'));
    });
    b.appendChild(box);
    if (d.note) { b.appendChild(note(d.note)); }
    setBadge(anchor, d.passed + '/' + d.total, statusStyle(d.overall));
  }

  // ── 5. Deployment ───────────────────────────────────────────────────────────
  function rDeployment(d) {
    var b = bodyOf('deployment'); b.innerHTML = '';
    b.appendChild(el('div', 'mb-2', '<span class="badge bg-' + statusStyle(d.overall) + ' fs-6">Deployment readiness: ' + d.score_pct + '%</span>' +
      (d.research_readiness != null ? ' <span class="badge bg-light text-muted fs-6">Research readiness: ' + d.research_readiness + '%</span>' : '')));
    var box = el('div', 'border rounded p-2');
    d.checks.forEach(function (c) {
      box.appendChild(el('div', 'sx-check',
        '<span class="sx-check-icon"><i class="bi ' + statusIcon(c.status) + '"></i></span>' +
        '<span><strong>' + esc(c.name) + '</strong> <div class="small text-muted">' + esc(c.detail) + '</div></span>'));
    });
    b.appendChild(box);
    setBadge('deployment', d.score_pct + '%', statusStyle(d.overall));
  }

  // ── 6. Documentation ────────────────────────────────────────────────────────
  function rDocumentation(d) {
    var b = bodyOf('documentation'); b.innerHTML = '';
    var box = el('div', 'border rounded p-2 mb-3');
    d.docs.forEach(function (doc) {
      var viewUrl = DOC_BASE.replace('__NAME__', encodeURIComponent(doc.name));
      var row = el('div', 'sx-doc-row');
      row.innerHTML = '<div><i class="bi bi-journal-text text-success me-2"></i><strong>' + esc(doc.title) + '</strong>' +
        '<div class="small text-muted"><code>' + esc(doc.name) + '</code> · ' + esc(doc.size) + ' · ' + esc(doc.modified) + '</div></div>' +
        '<div class="text-nowrap">' +
        (doc.exists ? '<a class="btn btn-sm btn-outline-success" target="_blank" href="' + viewUrl + '"><i class="bi bi-eye"></i></a> ' +
          '<a class="btn btn-sm btn-outline-secondary" href="' + viewUrl + '?download=1" download><i class="bi bi-download"></i></a>'
          : '<span class="badge bg-danger-subtle text-danger border border-danger">missing</span>') + '</div>';
      box.appendChild(row);
    });
    b.appendChild(box);
    b.appendChild(el('div', 'small fw-semibold text-muted mb-1', 'Guides that live inside a module'));
    var t = el('table', 'table table-sm mb-0');
    var tb = el('tbody');
    d.in_app.forEach(function (m) { tb.appendChild(el('tr', null, '<th class="w-25">' + esc(m[0]) + '</th><td class="small">' + esc(m[1]) + '</td>')); });
    t.appendChild(tb); b.appendChild(wrapTable(t));
    b.appendChild(note(d.note));
    setBadge('documentation', d.docs.length + ' docs', 'secondary');
  }

  // ── 7. Maintenance ──────────────────────────────────────────────────────────
  function rMaintenance(d) {
    var b = bodyOf('maintenance'); b.innerHTML = '';
    if (d.known_issues.length) {
      b.appendChild(el('div', 'small fw-semibold text-muted mb-1', 'Known issues'));
      d.known_issues.forEach(function (it) {
        b.appendChild(el('div', 'sx-issue', '<div><i class="bi bi-exclamation-triangle text-warning me-2"></i><strong>' + esc(it.title) + '</strong> <span class="badge bg-warning text-dark ms-1">' + esc(it.status) + '</span></div>' +
          '<div class="small text-muted mt-1">' + esc(it.detail) + '</div>' +
          '<div class="small mt-1"><span class="text-success">Recommended fix:</span> ' + esc(it.fix) + '</div>'));
      });
    }
    var row = el('div', 'row g-3 mt-1');
    var pc = el('div', 'col-md-6');
    pc.appendChild(el('div', 'small fw-semibold text-muted mb-1', 'Pending improvements'));
    d.pending.forEach(function (it) { pc.appendChild(el('div', 'sx-issue pending', '<strong class="small">' + esc(it.title) + '</strong><div class="small text-muted">' + esc(it.detail) + '</div>')); });
    var rc = el('div', 'col-md-6');
    rc.appendChild(el('div', 'small fw-semibold text-muted mb-1', 'Resolved'));
    d.resolved.forEach(function (it) { rc.appendChild(el('div', 'sx-issue resolved', '<strong class="small">' + esc(it.title) + '</strong><div class="small text-muted">' + esc(it.detail) + '</div>')); });
    row.appendChild(pc); row.appendChild(rc);
    b.appendChild(row);
    if (d.system_warnings && d.system_warnings.length) {
      b.appendChild(el('div', 'alert alert-warning mt-3 mb-0 small', '<i class="bi bi-exclamation-triangle me-2"></i>Active warnings: ' + d.system_warnings.map(esc).join(', ')));
    } else {
      b.appendChild(el('div', 'alert alert-success mt-3 mb-0 small', '<i class="bi bi-check-circle me-2"></i>No active system warnings.'));
    }
    b.appendChild(el('div', 'small fw-semibold text-muted mt-3 mb-1', 'Technical debt (accepted)'));
    b.appendChild(el('ul', 'small text-muted mb-0', d.technical_debt.map(function (x) { return '<li>' + esc(x) + '</li>'; }).join('')));
    setBadge('maintenance', d.known_issues.length + ' known', d.known_issues.length ? 'warning' : 'success');
  }

  // ── 8. Metrics ──────────────────────────────────────────────────────────────
  function rMetrics(d) {
    var b = bodyOf('metrics'); b.innerHTML = '';
    var defs = [
      ['sxMhist', 'Prediction history (by month)', 'line', d.prediction_history, BLUE],
      ['sxMtrain', 'Training history (by month)', 'bar', d.training_history, GREEN],
      ['sxMcrop', 'Prediction crop distribution', 'bar', d.crop_distribution, null],
      ['sxMsev', 'Prediction severity distribution', 'bar', d.severity_distribution, null],
      ['sxMstore', 'Storage usage (MB, by folder)', 'doughnut', d.storage, null]
    ];
    var row = el('div', 'row g-3');
    var pending = [];
    defs.forEach(function (df) {
      var col = el('div', 'col-md-6');
      col.appendChild(el('div', 'small fw-semibold text-muted mb-1', df[1]));
      col.appendChild(chartBox(df[0]));
      row.appendChild(col);
      pending.push(df);
    });
    b.appendChild(row);
    pending.forEach(function (df) {
      var id = df[0], type = df[2], data = df[3], color = df[4];
      if (!data || !data.labels) { return; }
      if (type === 'doughnut') {
        makeChart(id, { type: 'doughnut', data: { labels: data.labels, datasets: [{ data: data.counts, backgroundColor: data.labels.map(function (_, i) { return PALETTE[i % PALETTE.length]; }), borderColor: '#fff', borderWidth: 2 }] }, options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { position: 'bottom' } } } });
      } else if (type === 'line') {
        makeChart(id, { type: 'line', data: { labels: data.labels, datasets: [{ data: data.counts, borderColor: color, backgroundColor: 'rgba(13,110,253,.1)', fill: true, tension: .25, pointRadius: 2 }] }, options: Object.assign({}, GRID, { scales: { y: { beginAtZero: true } } }) });
      } else {
        makeChart(id, { type: 'bar', data: { labels: data.labels, datasets: [{ data: data.counts, backgroundColor: color || data.labels.map(function (_, i) { return PALETTE[i % PALETTE.length]; }), borderRadius: 4 }] }, options: Object.assign({}, GRID, { scales: { y: { beginAtZero: true } } }) });
      }
    });
    setBadge('metrics', 'live', 'secondary');
  }

  // ── 9. Thesis defense ───────────────────────────────────────────────────────
  function rThesis(d) {
    var b = bodyOf('thesis'); b.innerHTML = '';
    if (!d.available) { b.appendChild(el('div', 'text-muted', 'Thesis summary unavailable.')); setBadge('thesis', 'N/A', 'secondary'); return; }
    if (d.problem_statement) {
      b.appendChild(el('div', 'p-3 rounded eda-limitation mb-3', '<strong>Problem statement.</strong> ' + esc(d.problem_statement)));
    }
    var dl = el('dl', 'rv-thesis mb-0');
    (d.items || []).forEach(function (it) {
      dl.appendChild(el('dt', null, esc(it[0])));
      dl.appendChild(el('dd', null, esc(it[1])));
    });
    b.appendChild(dl);
    setBadge('thesis', 'defence-ready', 'success');
  }

  // ── 10. Release checklist ───────────────────────────────────────────────────
  function rRelease(d) {
    var b = bodyOf('release'); b.innerHTML = '';
    var style = d.score_pct === 100 ? 'ok' : d.score_pct >= 80 ? 'warn' : 'fail';
    var hero = el('div', 'sx-hero ' + style + ' p-4 mb-3');
    hero.innerHTML = '<div class="row align-items-center g-2"><div class="col"><div class="fs-5 fw-bold">' + esc(d.rc_status) + '</div>' +
      '<div class="small opacity-75">' + d.passed + ' of ' + d.total + ' release checks passed</div></div>' +
      '<div class="col-auto text-end"><div class="sx-score">' + d.score_pct + '%</div></div></div>';
    b.appendChild(hero);
    var box = el('div', 'border rounded p-2 mb-3');
    d.checks.forEach(function (c) {
      box.appendChild(el('div', 'sx-check',
        '<span class="sx-check-icon"><i class="bi ' + statusIcon(c.status) + '"></i></span>' +
        '<span><strong>' + esc(c.name) + ' verified</strong> <div class="small text-muted">' + esc(c.detail) + '</div></span>'));
    });
    b.appendChild(box);
    // Export buttons
    var wrap = el('div', 'd-flex flex-wrap gap-2');
    [['release_report', 'Release Report (Markdown)', 'bi-file-earmark-text'],
     ['health_csv', 'Health Checks (CSV)', 'bi-filetype-csv']].forEach(function (k) {
      var a = el('a', 'btn btn-outline-success btn-sm', '<i class="bi ' + k[2] + ' me-1"></i>' + k[1]);
      a.href = EXPORT_BASE.replace('__KIND__', encodeURIComponent(k[0]));
      a.setAttribute('download', '');
      wrap.appendChild(a);
    });
    b.appendChild(wrap);
    setBadge('release', d.score_pct + '%', statusStyle(d.score_pct === 100 ? 'Healthy' : 'Warning'));
  }

  // ── Orchestration ───────────────────────────────────────────────────────────
  var RENDERERS = {
    health: rHealth, performance: rPerformance,
    integrity: function (d) { renderChecklist('integrity', d); },
    diagnostics: function (d) { renderChecklist('diagnostics', d); },
    deployment: rDeployment, documentation: rDocumentation, maintenance: rMaintenance,
    metrics: rMetrics, thesis: rThesis, release: rRelease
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
        if (window.console) { console.error('System section "' + key + '" failed:', e); }
      }
    });
  }

  var loading = document.getElementById('sxLoading');
  var errBox = document.getElementById('sxError');
  var sections = document.getElementById('sxSections');

  function load() {
    loading.classList.remove('d-none');
    errBox.classList.add('d-none');
    sections.classList.add('d-none');
    fetch(DATA_URL, { headers: { 'X-Requested-With': 'XMLHttpRequest' } })
      .then(function (r) { if (!r.ok) { throw new Error('HTTP ' + r.status); } return r.json(); })
      .then(function (payload) {
        loading.classList.add('d-none');
        sections.classList.remove('d-none');
        render(payload);
      })
      .catch(function (e) {
        loading.classList.add('d-none');
        errBox.textContent = 'Could not load system diagnostics: ' + e.message;
        errBox.classList.remove('d-none');
      });
  }

  var refreshBtn = document.getElementById('sxRefresh');
  if (refreshBtn) { refreshBtn.addEventListener('click', load); }

  document.querySelectorAll('.eda-jumpnav a[href^="#"]').forEach(function (a) {
    a.addEventListener('click', function (ev) {
      var target = document.querySelector(a.getAttribute('href'));
      if (target) { ev.preventDefault(); target.scrollIntoView({ behavior: 'smooth', block: 'start' }); }
    });
  });

  load();
})();
