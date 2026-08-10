/* ============================================================================
 * model_understanding_dashboard.js — client renderer for the Model Understanding
 * module (CRISP-DM Phase 4: Modeling).
 *
 * Fetches the read-only JSON produced by app/model_analysis.py
 * (GET /admin/model-understanding/<track>/data) and draws the sixteen sections
 * with Chart.js plus HTML/CSS confusion-matrix grids and a pipeline strip.
 * Pure presentation — every number comes from the backend. Canvases are appended
 * to the DOM BEFORE new Chart() so none paint at 0×0.
 * ========================================================================== */
(function () {
  'use strict';

  var root = document.getElementById('muRoot');
  if (!root) { return; }

  var figureBase = root.getAttribute('data-mu-figure-base');
  var SEV_COLOR = { Low: '#198754', Moderate: '#ffc107', High: '#dc3545' };
  var PALETTE = ['#198754', '#0d6efd', '#fd7e14', '#dc3545', '#6610f2',
                 '#0dcaf0', '#20c997', '#6c757d', '#d63384', '#198038'];
  var GREEN = '#198754', BLUE = '#0d6efd';

  var charts = {};
  var currentTrack = 'rice';
  var subFilter = 'pest';   // 'pest' | 'severity' — the sub-model toggle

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
  function pct(v) { return (v === null || v === undefined) ? '—' : (v * 100).toFixed(1) + '%'; }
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
    var s = sectionEl(a);
    var body = s ? s.querySelector('[data-section-body]') : null;
    if (body) {
      body.innerHTML = '<div class="alert alert-light border mb-0 text-muted">' +
        '<i class="bi bi-slash-circle me-2"></i>' + esc(reason || 'Not available for this model.') + '</div>';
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
  function table(headers, aligns) {
    var t = el('table', 'table table-sm align-middle mb-0');
    t.appendChild(el('thead', 'table-light', '<tr>' + headers.map(function (h, i) {
      return '<th class="' + (aligns && aligns[i] === 'r' ? 'text-end' : '') + '">' + h + '</th>';
    }).join('') + '</tr>'));
    t.appendChild(el('tbody'));
    return t;
  }
  function wrapTable(t) { var w = el('div', 'table-responsive'); w.appendChild(t); return w; }

  // Sub-model toggle (Pest / Severity) used by several sections.
  function subToggle(onChange) {
    var wrap = el('div', 'btn-group btn-group-sm mu-subtoggle mb-2');
    [['pest', 'Pest Model'], ['severity', 'Severity Model']].forEach(function (o) {
      var b = el('button', 'btn btn-outline-success' + (subFilter === o[0] ? ' active' : ''), o[1]);
      b.addEventListener('click', function () {
        if (subFilter === o[0]) { return; }
        subFilter = o[0];
        onChange();
      });
      wrap.appendChild(b);
    });
    return wrap;
  }

  var GRID = { plugins: { legend: { display: false } }, responsive: true, maintainAspectRatio: false };

  // ── 1. Overview ─────────────────────────────────────────────────────────────
  function rOverview(d) {
    var b = bodyOf('overview'); b.innerHTML = '';
    var tiles = [
      ['Algorithm', esc(d.algorithm), 'bi-diagram-2', 'text-success'],
      ['Training dataset', esc(d.training_dataset), 'bi-database'],
      ['Training records', fmt(d.training_records), 'bi-list-ol'],
      ['Model version', '<code class="small">' + esc(d.model_version || '—') + '</code>', 'bi-tag'],
      ['Status', esc(d.status), 'bi-flag'],
      ['Training date', esc(d.training_date), 'bi-calendar-check'],
      ['Trained by', esc(d.trained_by || '—'), 'bi-person'],
      ['Training duration', esc(d.training_duration || '—'), 'bi-stopwatch'],
      ['Model size', esc(d.model_size), 'bi-hdd'],
      ['Previous version', '<code class="small">' + esc(d.previous_version || '—') + '</code>', 'bi-clock-history'],
    ];
    var row = el('div', 'row g-2');
    tiles.forEach(function (t) {
      var col = el('div', 'col-6 col-md-4 col-lg-3');
      col.appendChild(tile(t[0], t[1], t[2], t[3]));
      row.appendChild(col);
    });
    b.appendChild(row);
    b.appendChild(el('div', 'small text-muted mt-2', '<i class="bi bi-bullseye me-1"></i>' + esc(d.purpose)));
    if (d.model_track_note) {
      b.appendChild(el('div', 'small text-muted mt-1', '<i class="bi bi-info-circle me-1"></i>' + esc(d.model_track_note)));
    }
    setBadge('overview', d.algorithm, 'success');
  }

  // ── 2. Why this algorithm ───────────────────────────────────────────────────
  function rWhy(d) {
    var b = bodyOf('why'); b.innerHTML = '';
    b.appendChild(el('div', 'alert alert-light border',
      '<i class="bi bi-lightbulb text-success me-2"></i>' + esc(d.why)));
    var row = el('div', 'row g-3');
    var adv = el('div', 'col-md-6 mu-why-col');
    adv.appendChild(el('div', 'small fw-semibold text-success mb-1', '<i class="bi bi-check-circle me-1"></i>Advantages'));
    adv.appendChild(el('ul', 'mu-adv', (d.advantages || []).map(function (x) { return '<li>' + esc(x) + '</li>'; }).join('')));
    var lim = el('div', 'col-md-6 mu-why-col');
    lim.appendChild(el('div', 'small fw-semibold text-warning mb-1', '<i class="bi bi-exclamation-triangle me-1"></i>Limitations'));
    lim.appendChild(el('ul', 'mu-lim', (d.limitations || []).map(function (x) { return '<li>' + esc(x) + '</li>'; }).join('')));
    row.appendChild(adv); row.appendChild(lim);
    b.appendChild(row);
    b.appendChild(el('div', 'row g-2 mt-1',
      '<div class="col-md-6"><div class="eda-tile"><div class="eda-tile-lbl">Interpretability</div><div class="small">' + esc(d.interpretability) + '</div></div></div>' +
      '<div class="col-md-6"><div class="eda-tile"><div class="eda-tile-lbl">Best suited when</div><div class="small">' + esc(d.suitable_when) + '</div></div></div>'));
    setBadge('why', d.algorithm, 'secondary');
  }

  // ── 3. Training configuration ───────────────────────────────────────────────
  function rConfig(d) {
    var b = bodyOf('config'); b.innerHTML = '';
    var kv = [
      ['Algorithm', esc(d.algorithm)],
      ['Train/Test split', esc(d.train_test_split)],
      ['Random state', d.random_state],
      ['Cross-validation', d.cv_folds + '-fold — ' + esc(d.cv_strategy)],
      ['Targets', (d.targets || []).map(function (t) { return '<code>' + esc(t) + '</code>'; }).join(' ')],
      ['Training features (' + d.n_features + ')', (d.features || []).map(function (t) { return '<code>' + esc(t) + '</code>'; }).join(' ')],
      ['Engineered features', (d.engineered_features || []).map(function (t) { return '<code>' + esc(t) + '</code>'; }).join(' ')],
      ['Calibration', esc(d.calibration || 'None')],
      ['Source module', '<code>' + esc(d.source_module) + '</code>'],
    ];
    var t = el('table', 'table table-sm mb-3 mu-config-tbl');
    var tb = el('tbody');
    kv.forEach(function (r) { tb.appendChild(el('tr', null, '<th>' + r[0] + '</th><td>' + (r[1] === undefined ? '—' : r[1]) + '</td>')); });
    t.appendChild(tb); b.appendChild(wrapTable(t));
    // Hyperparameters
    b.appendChild(el('div', 'small fw-semibold text-muted mb-1', 'Hyperparameters'));
    Object.keys(d.hyperparameters || {}).forEach(function (mk) {
      var hp = d.hyperparameters[mk];
      var chips = Object.keys(hp).map(function (k) {
        return '<span class="badge bg-success-subtle text-success border border-success me-1 mb-1">' + esc(k) + ' = ' + esc(hp[k] === null ? 'None' : hp[k]) + '</span>';
      }).join('');
      b.appendChild(el('div', 'mb-2', '<div class="small text-muted">' + esc(mk.replace(/_/g, ' ')) + '</div>' + chips));
    });
    setBadge('config', d.n_features + ' features', 'secondary');
  }

  // ── 4. Pipeline ─────────────────────────────────────────────────────────────
  function rPipeline(d) {
    var b = bodyOf('pipeline'); b.innerHTML = '';
    var strip = el('div', 'dp-pipeline');
    d.stages.forEach(function (name, i) {
      var active = i === d.active_index;
      var node = el('div', 'dp-stage' + (active ? '' : ''));
      if (active) { node.style.borderColor = '#198754'; node.style.background = '#e9f7ef'; }
      node.innerHTML = '<div class="dp-stage-name">' + (i + 1) + '. ' + esc(name) + '</div>' +
        (active ? '<span class="badge bg-success-subtle text-success border border-success dp-stage-badge mt-1">active</span>' : '');
      strip.appendChild(node);
    });
    b.appendChild(strip);
    b.appendChild(note(d.note));
    setBadge('pipeline', 'CRISP-DM', 'secondary');
  }

  // ── 5. Feature importance ───────────────────────────────────────────────────
  function rImportance(d) {
    var b = bodyOf('importance'); b.innerHTML = '';
    if (!d.available) { unavailable('importance'); return; }
    b.appendChild(subToggle(function () { rImportance(d); }));
    var m = d.models[subFilter];
    if (!m) { b.appendChild(el('div', 'text-muted', 'No feature importance for this sub-model.')); return; }
    b.appendChild(chartBox('muFI'));
    b.appendChild(el('div', 'small text-muted mt-2',
      'Most influential: <strong>' + esc(m.top) + '</strong> · least: <strong>' + esc(m.least) + '</strong>.'));
    b.appendChild(note(d.note));
    makeChart('muFI', {
      type: 'bar',
      data: { labels: m.features.map(function (f) { return f.feature; }),
        datasets: [{ data: m.features.map(function (f) { return f.importance; }),
          backgroundColor: m.features.map(function (_, i) { return i === 0 ? '#146c43' : GREEN; }), borderRadius: 4 }] },
      options: Object.assign({}, GRID, { indexAxis: 'y', scales: { x: { beginAtZero: true, title: { display: true, text: 'importance' } } } })
    });
    // Distinguish the algorithm behind each sub-model (Rice: pest = Decision Tree,
    // severity = Random Forest) so the panel is never ambiguous about which model
    // these importances belong to.
    setBadge('importance', m.algorithm ? (subFilter + ' · ' + m.algorithm) : subFilter, 'secondary');
  }

  // ── 6. Confusion matrix ─────────────────────────────────────────────────────
  function cmColor(v, max) {
    if (!v) { return '#f8faf9'; }
    var a = Math.min(v / (max || 1), 1);
    return 'rgba(25,135,84,' + (0.12 + 0.7 * a).toFixed(3) + ')';
  }
  function rConfusion(d) {
    var b = bodyOf('confusion'); b.innerHTML = '';
    if (!d.available) { unavailable('confusion'); return; }
    b.appendChild(subToggle(function () { rConfusion(d); }));
    var m = d.models[subFilter];
    if (!m) { b.appendChild(el('div', 'text-muted', 'No confusion matrix for this sub-model.')); return; }
    var max = Math.max.apply(null, m.matrix.map(function (r) { return Math.max.apply(null, r); }));
    var wrap = el('div', 'mu-cm-wrap');
    var t = el('table', 'mu-cm');
    var thead = el('thead');
    var hr = el('tr');
    hr.appendChild(el('th', 'corner', ''));
    hr.appendChild(el('th', 'colhdr', '<span class="mu-cm-axis">predicted →</span>'));
    m.labels.forEach(function (l) { hr.appendChild(el('th', 'colhdr', esc(l))); });
    thead.appendChild(hr); t.appendChild(thead);
    var tb = el('tbody');
    m.matrix.forEach(function (row, i) {
      var tr = el('tr');
      if (i === 0) {
        var axis = el('th', 'rowhdr mu-cm-axis'); axis.setAttribute('rowspan', m.matrix.length); axis.innerHTML = 'true ↓'; tr.appendChild(axis);
      }
      tr.appendChild(el('th', 'rowhdr', esc(m.labels[i])));
      row.forEach(function (v, j) {
        var td = el('td', i === j ? 'diag' : null, String(v));
        td.style.backgroundColor = i === j ? cmColor(v, max) : (v ? 'rgba(220,53,69,' + (0.08 + 0.5 * Math.min(v / (max || 1), 1)).toFixed(3) + ')' : '#fff');
        tr.appendChild(td);
      });
      tb.appendChild(tr);
    });
    t.appendChild(tb); wrap.appendChild(t); b.appendChild(wrap);
    // Per-class TP/FP/TN/FN
    var pt = table(['Class', 'TP', 'FP', 'FN', 'TN'], ['', 'r', 'r', 'r', 'r']);
    var ptb = pt.querySelector('tbody');
    m.per_class.forEach(function (r) {
      ptb.appendChild(el('tr', null, '<td>' + esc(r.label) + '</td>' +
        '<td class="text-end text-success">' + r.tp + '</td>' +
        '<td class="text-end text-danger">' + r.fp + '</td>' +
        '<td class="text-end text-warning">' + r.fn + '</td>' +
        '<td class="text-end text-muted">' + r.tn + '</td>'));
    });
    b.appendChild(el('div', 'small fw-semibold text-muted mt-3 mb-1', 'Per-class TP / FP / FN / TN (derived from the matrix)'));
    b.appendChild(wrapTable(pt));
    b.appendChild(note(d.note));
    setBadge('confusion', subFilter, 'secondary');
  }

  // ── 7. Performance ──────────────────────────────────────────────────────────
  function rPerformance(d) {
    var b = bodyOf('performance'); b.innerHTML = '';
    if (!d.available) { unavailable('performance'); return; }
    b.appendChild(subToggle(function () { rPerformance(d); }));
    var m = d.models[subFilter];
    if (!m) { b.appendChild(el('div', 'text-muted', 'No metrics for this sub-model.')); return; }
    var row = el('div', 'row g-2 mb-3');
    [['Accuracy', m.accuracy], ['Precision (weighted)', m.precision_weighted],
     ['Recall (weighted)', m.recall_weighted], ['F1 (weighted)', m.f1_weighted]].forEach(function (t) {
      var col = el('div', 'col-6 col-md-3'); col.appendChild(tile(t[0], pct(t[1]), 'bi-speedometer2', 'text-success')); row.appendChild(col);
    });
    b.appendChild(row);
    var pt = table(['Class', 'Precision', 'Recall', 'F1', 'Support'], ['', 'r', 'r', 'r', 'r']);
    var ptb = pt.querySelector('tbody');
    m.per_class.forEach(function (r) {
      ptb.appendChild(el('tr', null, '<td>' + esc(r.label) + '</td>' +
        '<td class="text-end">' + pct(r.precision) + '</td>' +
        '<td class="text-end">' + pct(r.recall) + '</td>' +
        '<td class="text-end">' + pct(r.f1) + '</td>' +
        '<td class="text-end">' + r.support + '</td>'));
    });
    ptb.appendChild(el('tr', 'table-light fw-semibold', '<td>Macro avg</td>' +
      '<td class="text-end">' + pct(m.macro.precision) + '</td><td class="text-end">' + pct(m.macro.recall) + '</td><td class="text-end">' + pct(m.macro.f1) + '</td><td></td>'));
    ptb.appendChild(el('tr', 'table-light fw-semibold', '<td>Weighted avg</td>' +
      '<td class="text-end">' + pct(m.weighted.precision) + '</td><td class="text-end">' + pct(m.weighted.recall) + '</td><td class="text-end">' + pct(m.weighted.f1) + '</td><td></td>'));
    pt.querySelector('tbody'); b.appendChild(wrapTable(pt));
    // glossary
    var g = d.glossary;
    b.appendChild(el('div', 'small text-muted mt-2',
      Object.keys(g).map(function (k) { return '<div><strong>' + esc(k) + ':</strong> ' + esc(g[k]) + '</div>'; }).join('')));
    setBadge('performance', pct(m.accuracy) + ' acc', 'success');
  }

  // ── 8. Cross-validation ─────────────────────────────────────────────────────
  function rCV(d) {
    var b = bodyOf('cross_validation'); b.innerHTML = '';
    if (!d.available) { unavailable('cross_validation'); return; }
    b.appendChild(subToggle(function () { rCV(d); }));
    var m = d.models[subFilter];
    if (!m) { b.appendChild(el('div', 'text-muted', 'No cross-validation for this sub-model.')); return; }
    var row = el('div', 'row g-2 mb-2');
    [['Mean accuracy', pct(m.mean)], ['Std dev', pct(m.std)],
     ['95% CI', m.ci_95_low != null ? pct(m.ci_95_low) + ' – ' + pct(m.ci_95_high) : '—'],
     ['Folds', m.n_folds]].forEach(function (t) {
      var col = el('div', 'col-6 col-md-3'); col.appendChild(tile(t[0], t[1], 'bi-shuffle')); row.appendChild(col);
    });
    b.appendChild(row);
    b.appendChild(chartBox('muCV'));
    b.appendChild(el('div', 'small text-muted mt-1', 'Strategy: ' + esc(m.strategy)));
    b.appendChild(note(d.note));
    var labels = m.fold_scores.map(function (_, i) { return 'Fold ' + (i + 1); });
    makeChart('muCV', {
      type: 'bar',
      data: { labels: labels, datasets: [{ data: m.fold_scores, backgroundColor: BLUE, borderRadius: 4 }] },
      options: Object.assign({}, GRID, { scales: { y: { beginAtZero: true, max: 1, title: { display: true, text: 'accuracy' } } },
        plugins: { legend: { display: false },
          annotation: undefined } })
    });
    setBadge('cross_validation', pct(m.mean), 'primary');
  }

  // ── 9. Overfitting ──────────────────────────────────────────────────────────
  function rOverfitting(d) {
    var b = bodyOf('overfitting'); b.innerHTML = '';
    if (!d.available) { unavailable('overfitting'); return; }
    b.appendChild(subToggle(function () { rOverfitting(d); }));
    var m = d.models[subFilter];
    if (!m) { b.appendChild(el('div', 'text-muted', 'No data for this sub-model.')); return; }
    var cls = /Healthy/.test(m.verdict) ? 'mu-verdict-healthy' : /under/i.test(m.verdict) ? 'mu-verdict-under' : 'mu-verdict-warn';
    b.appendChild(el('div', 'mb-2', '<span class="badge mu-verdict ' + cls + '"><i class="bi bi-activity me-1"></i>' + esc(m.verdict) + '</span>'));
    var row = el('div', 'row g-2 mb-2');
    [['Test accuracy', pct(m.test_accuracy)], ['CV mean', pct(m.cv_mean)],
     ['Gap (test − CV)', (m.gap >= 0 ? '+' : '') + pct(m.gap)], ['CV std', pct(m.cv_std)]].forEach(function (t) {
      var col = el('div', 'col-6 col-md-3'); col.appendChild(tile(t[0], t[1], 'bi-graph-up')); row.appendChild(col);
    });
    b.appendChild(row);
    b.appendChild(el('div', 'small text-muted', esc(m.explanation)));
    b.appendChild(note(d.disclosure));
    setBadge('overfitting', m.verdict, cls === 'mu-verdict-healthy' ? 'success' : 'warning');
  }

  // ── 10. Comparison ──────────────────────────────────────────────────────────
  function rComparison(d) {
    var b = bodyOf('comparison'); b.innerHTML = '';
    if (!d.available) { unavailable('comparison', d.reason); return; }
    if (d.kind === 'crops') {
      b.appendChild(el('div', 'alert alert-light border', '<i class="bi bi-info-circle me-2"></i>' + esc(d.note)));
      Object.keys(d.calibration || {}).forEach(function (km) {
        var c = d.calibration[km];
        var t = table(['Calibration (' + km + ')', 'Before', 'After'], ['', 'r', 'r']);
        var tb = t.querySelector('tbody');
        tb.appendChild(el('tr', null, '<td>Log-loss</td><td class="text-end">' + fmt(c.log_loss_before) + '</td><td class="text-end text-success">' + fmt(c.log_loss_after) + '</td>'));
        tb.appendChild(el('tr', null, '<td>Brier score</td><td class="text-end">' + fmt(c.brier_before) + '</td><td class="text-end text-success">' + fmt(c.brier_after) + '</td>'));
        b.appendChild(el('div', 'small fw-semibold text-muted mt-2 mb-1', 'Method: ' + esc(c.method)));
        b.appendChild(wrapTable(t));
      });
      setBadge('comparison', 'RF + calibration', 'secondary');
      return;
    }
    // Rice 3-way
    var pending = [];
    ['pest', 'severity'].forEach(function (km) {
      var block = d.comparison[km];
      if (!block) { return; }
      b.appendChild(el('div', 'small fw-semibold text-muted mt-2 mb-1', km.charAt(0).toUpperCase() + km.slice(1) + ' model — 3-way comparison'));
      var t = table(['Model', 'Accuracy', 'F1', 'CV mean', 'CV std'], ['', 'r', 'r', 'r', 'r']);
      var tb = t.querySelector('tbody');
      block.models.forEach(function (mm) {
        tb.appendChild(el('tr', null, '<td>' + esc(mm.name) + '</td>' +
          '<td class="text-end">' + pct(mm.accuracy) + '</td>' +
          '<td class="text-end">' + pct(mm.f1) + '</td>' +
          '<td class="text-end">' + pct(mm.cv_mean) + '</td>' +
          '<td class="text-end">' + pct(mm.cv_std) + '</td>'));
      });
      b.appendChild(wrapTable(t));
      var cid = 'muCmp_' + km;
      b.appendChild(chartBox(cid));
      pending.push({ cid: cid, block: block });
      if (block.recommendation) {
        b.appendChild(el('div', 'p-2 px-3 mt-1 rounded eda-insight small', '<i class="bi bi-hand-thumbs-up text-success me-1"></i>' + esc(block.recommendation)));
      }
    });
    if (d.figures && d.figures.length) {
      b.appendChild(el('div', 'small fw-semibold text-muted mt-3 mb-1', 'Comparison figures (generated by the pipeline)'));
      var frow = el('div', 'row g-2');
      d.figures.forEach(function (f) {
        var col = el('div', 'col-md-6 col-lg-4');
        var url = figureBase.replace('__NAME__', encodeURIComponent(f.name));
        col.appendChild(el('div', 'mu-fig', '<img loading="lazy" src="' + url + '" alt="' + esc(f.caption) + '"><div class="mu-fig-cap">' + esc(f.caption) + '</div>'));
        frow.appendChild(col);
      });
      b.appendChild(frow);
    }
    if (d.note) { b.appendChild(note(d.note)); }
    pending.forEach(function (p) {
      makeChart(p.cid, {
        type: 'bar',
        data: { labels: p.block.models.map(function (m) { return m.name; }),
          datasets: [
            { label: 'Accuracy', data: p.block.models.map(function (m) { return m.accuracy; }), backgroundColor: GREEN },
            { label: 'CV mean', data: p.block.models.map(function (m) { return m.cv_mean; }), backgroundColor: BLUE }] },
        options: Object.assign({}, GRID, { plugins: { legend: { display: true, position: 'bottom' } },
          scales: { y: { beginAtZero: true, max: 1 } } })
      });
    });
    setBadge('comparison', '3-way', 'secondary');
  }

  // ── 11. Version history ─────────────────────────────────────────────────────
  function rVersions(d) {
    var b = bodyOf('versions'); b.innerHTML = '';
    if (!d.available) { unavailable('versions'); return; }
    var tl = el('div', 'mu-timeline');
    d.versions.forEach(function (v) {
      var item = el('div', 'mu-tl-item' + (v.active ? ' active' : ''));
      var fp = Object.keys(v.fingerprint || {}).map(function (k) { return k + ':' + String(v.fingerprint[k]).slice(0, 8); }).join(' ');
      var met = v.metrics || {};
      var metStr = '';
      // metrics is nested {track:{pest:{...},severity:{...}}}
      Object.keys(met).forEach(function (tk) {
        var mt = met[tk];
        if (mt && mt.pest) { metStr += 'pest ' + pct(mt.pest.accuracy) + ' · '; }
        if (mt && mt.severity) { metStr += 'severity ' + pct(mt.severity.accuracy); }
        if (mt && mt.mango) { metStr += 'mango pest ' + pct((mt.mango.pest || {}).accuracy) + ' · eggplant pest ' + pct((mt.eggplant || {}).pest ? mt.eggplant.pest.accuracy : null); }
      });
      item.innerHTML = '<div class="mu-tl-ver">' + esc(v.version) + (v.active ? ' <span class="badge bg-success">active</span>' : '') + '</div>' +
        '<div class="small text-muted">' + esc(v.created_at) + ' · by ' + esc(v.trained_by || '—') + '</div>' +
        (metStr ? '<div class="small">' + metStr + '</div>' : '') +
        (fp ? '<div class="small text-muted"><i class="bi bi-fingerprint me-1"></i><code>' + esc(fp) + '</code></div>' : '');
      tl.appendChild(item);
    });
    b.appendChild(tl);
    setBadge('versions', d.versions.length + ' version(s)', 'secondary');
  }

  // ── 12. Training history ────────────────────────────────────────────────────
  function rTrainingHistory(d) {
    var b = bodyOf('training_history'); b.innerHTML = '';
    if (!d.available) { unavailable('training_history', 'No training events recorded in the audit log yet.'); return; }
    var t = table(['Finished', 'Status', 'Duration', 'By', 'Details'], []);
    var tb = t.querySelector('tbody');
    d.events.forEach(function (e) {
      var sc = e.status === 'Success' ? 'success' : 'danger';
      // Rows recovered under a retired task name keep an honest provenance tag.
      var legacy = e.legacy_label
        ? ' <span class="badge bg-secondary-subtle text-secondary border border-secondary" ' +
          'title="Audit row logged under the earlier task name">' + esc(e.legacy_label) + '</span>'
        : '';
      tb.appendChild(el('tr', null, '<td class="small">' + esc(e.finished) + '</td>' +
        '<td><span class="badge bg-' + sc + '-subtle text-' + sc + ' border border-' + sc + '">' + esc(e.status) + '</span></td>' +
        '<td>' + esc(e.duration || '—') + '</td>' +
        '<td class="small">' + esc(e.by) + '</td>' +
        '<td class="small text-muted">' + esc(e.details || '—') + legacy + '</td>'));
    });
    b.appendChild(wrapTable(t));
    b.appendChild(note(d.note));
    setBadge('training_history', d.events.length + ' run(s)', 'secondary');
  }

  // ── 13. Limitations ─────────────────────────────────────────────────────────
  function rLimitations(d) {
    var b = bodyOf('limitations'); b.innerHTML = '';
    d.items.forEach(function (it) {
      b.appendChild(el('div', 'p-3 mb-2 rounded eda-limitation',
        '<div><i class="bi bi-exclamation-triangle text-warning me-2"></i><strong>' + esc(it.title) + '</strong></div>' +
        '<div class="small text-muted mt-1">' + esc(it.detail) + '</div>'));
    });
    setBadge('limitations', d.items.length + ' item(s)', 'warning');
  }

  // ── 14. Insights ────────────────────────────────────────────────────────────
  function rInsights(d) {
    var b = bodyOf('insights'); b.innerHTML = '';
    d.items.forEach(function (txt) {
      b.appendChild(el('div', 'p-2 px-3 mb-2 rounded eda-insight', '<i class="bi bi-lightbulb text-success me-2"></i>' + esc(txt)));
    });
    b.appendChild(note('Generated from the computed metrics above — written for the thesis defence.'));
    setBadge('insights', d.items.length + ' insight(s)', 'success');
  }

  // ── 15. Export ──────────────────────────────────────────────────────────────
  function rExport(d) {
    var b = bodyOf('export'); b.innerHTML = '';
    b.appendChild(el('p', 'small text-muted', 'Download a report generated from the metrics above. No model is regenerated.'));
    var kinds = [
      ['summary', 'Model Summary (Markdown)', 'bi-file-earmark-text'],
      ['evaluation', 'Evaluation Report (Markdown)', 'bi-clipboard-data'],
      ['training', 'Training Report (Markdown)', 'bi-journal-text'],
      ['metrics_csv', 'Per-class Metrics (CSV)', 'bi-filetype-csv'],
    ];
    var wrap = el('div', 'd-flex flex-wrap gap-2');
    kinds.forEach(function (k) {
      var a = el('a', 'btn btn-outline-success btn-sm', '<i class="bi ' + k[2] + ' me-1"></i>' + k[1]);
      a.href = '/admin/model-understanding/' + currentTrack + '/export/' + k[0];
      a.setAttribute('download', '');
      wrap.appendChild(a);
    });
    b.appendChild(wrap);
    b.appendChild(note('PDF export is not available (the project has no PDF generator); Markdown and CSV are provided.'));
    setBadge('export', '4 formats', 'secondary');
  }

  // ── 16. Help ────────────────────────────────────────────────────────────────
  function rHelp(d) {
    var b = bodyOf('help'); b.innerHTML = '';
    var dl = el('dl', 'mu-help row');
    d.terms.forEach(function (t) {
      dl.appendChild(el('dt', 'col-sm-3', esc(t[0])));
      dl.appendChild(el('dd', 'col-sm-9', esc(t[1])));
    });
    b.appendChild(dl);
    setBadge('help', d.terms.length + ' terms', 'secondary');
  }

  // ── Orchestration ───────────────────────────────────────────────────────────
  var RENDERERS = {
    overview: rOverview, why: rWhy, config: rConfig, pipeline: rPipeline,
    importance: rImportance, confusion: rConfusion, performance: rPerformance,
    cross_validation: rCV, overfitting: rOverfitting, comparison: rComparison,
    versions: rVersions, training_history: rTrainingHistory, limitations: rLimitations,
    insights: rInsights, export: rExport, help: rHelp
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
        if (window.console) { console.error('Model-understanding section "' + key + '" failed:', e); }
      }
    });
  }

  var loading = document.getElementById('muLoading');
  var errBox = document.getElementById('muError');
  var sections = document.getElementById('muSections');

  function load(url, track) {
    currentTrack = track;
    subFilter = 'pest';
    loading.classList.remove('d-none');
    errBox.classList.add('d-none');
    sections.classList.add('d-none');
    fetch(url, { headers: { 'X-Requested-With': 'XMLHttpRequest' } })
      .then(function (r) { if (!r.ok) { throw new Error('HTTP ' + r.status); } return r.json(); })
      .then(function (payload) {
        if (!payload.exists) { throw new Error(payload.error || 'Model report not found.'); }
        loading.classList.add('d-none');
        sections.classList.remove('d-none');
        render(payload);
      })
      .catch(function (e) {
        loading.classList.add('d-none');
        errBox.textContent = 'Could not load model analysis: ' + e.message;
        errBox.classList.remove('d-none');
      });
  }

  var buttons = Array.prototype.slice.call(document.querySelectorAll('#muSwitch [data-mu-key]'));
  buttons.forEach(function (btn) {
    btn.addEventListener('click', function () {
      buttons.forEach(function (x) { x.classList.remove('active'); });
      btn.classList.add('active');
      load(btn.getAttribute('data-mu-url'), btn.getAttribute('data-mu-key'));
    });
  });

  document.querySelectorAll('.eda-jumpnav a[href^="#"]').forEach(function (a) {
    a.addEventListener('click', function (ev) {
      var target = document.querySelector(a.getAttribute('href'));
      if (target) { ev.preventDefault(); target.scrollIntoView({ behavior: 'smooth', block: 'start' }); }
    });
  });

  if (buttons.length) { load(buttons[0].getAttribute('data-mu-url'), buttons[0].getAttribute('data-mu-key')); }
})();
