/* ============================================================================
 * eda_dashboard.js — client renderer for the Data Understanding (EDA) module.
 *
 * Fetches the read-only JSON produced by app/eda_analysis.py
 * (GET /admin/eda/<key>/data) and draws the eleven ANALYTICAL sections with
 * Chart.js (already loaded by base.html) plus a CSS-grid correlation heatmap.
 *
 * Scope: patterns and relationships only. Dataset health — quality scores,
 * validation, missing values, duplicates, column dictionary, readiness — is
 * rendered once by dataset_intelligence.js and only cross-linked from here.
 *
 * Pure presentation: it never computes a statistic itself — every number comes
 * from the backend payload. Charts are recreated on each dataset switch.
 * ========================================================================== */
(function () {
  'use strict';

  var root = document.getElementById('edaRoot');
  if (!root) { return; }

  // Cross-link target (Dataset Intelligence), supplied by the template.
  var DI_URL = root.dataset.edaHealth || '';

  var SEV_COLOR = { Low: '#198754', Moderate: '#ffc107', High: '#dc3545' };
  var PALETTE = ['#198754', '#0d6efd', '#fd7e14', '#dc3545', '#6610f2',
                 '#0dcaf0', '#20c997', '#6c757d', '#d63384', '#198038',
                 '#ffc107', '#495057'];
  var GREEN = '#198754', BLUE = '#0d6efd';

  var charts = {};   // canvasId -> Chart instance (destroyed before recreate)

  // ── DOM helpers ────────────────────────────────────────────────────────────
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
  function fmt(v, d) {
    if (v === null || v === undefined || v === '') { return '—'; }
    if (typeof v === 'number') {
      return Number.isInteger(v) ? v.toLocaleString()
        : v.toLocaleString(undefined, { maximumFractionDigits: d === undefined ? 2 : d });
    }
    return esc(v);
  }
  function bodyOf(anchor) {
    var s = document.querySelector('.eda-section[data-section="' + anchor + '"]');
    return s ? s.querySelector('[data-section-body]') : null;
  }
  function sectionEl(anchor) {
    return document.querySelector('.eda-section[data-section="' + anchor + '"]');
  }
  function setBadge(anchor, text, kind) {
    var s = sectionEl(anchor);
    if (!s) { return; }
    var b = s.querySelector('[data-section-badge]');
    if (!b) { return; }
    if (!text) { b.classList.add('d-none'); return; }
    b.className = 'badge ms-2 bg-' + (kind || 'light') +
      (kind ? '-subtle text-' + kind + ' border border-' + kind : ' text-muted');
    b.textContent = text;
    b.classList.remove('d-none');
  }
  function unavailable(anchor, reason) {
    var s = sectionEl(anchor);
    if (s) { s.classList.add('d-none'); }         // hide N/A sections entirely
    var jump = document.querySelector('.eda-jumpnav a[data-jump="' + anchor + '"]');
    if (jump) { jump.classList.add('d-none'); }
  }
  function showSection(anchor) {
    var s = sectionEl(anchor);
    if (s) { s.classList.remove('d-none'); }
    var jump = document.querySelector('.eda-jumpnav a[data-jump="' + anchor + '"]');
    if (jump) { jump.classList.remove('d-none'); }
  }

  function note(text) {
    return el('p', 'eda-note mt-2 mb-0', '<i class="bi bi-info-circle me-1"></i>' + esc(text));
  }
  function chartBox(id, tall) {
    var wrap = el('div', 'eda-chart-box' + (tall ? ' tall' : ''));
    var c = el('canvas');
    c.id = id;
    wrap.appendChild(c);
    return wrap;
  }
  function makeChart(id, config) {
    var c = document.getElementById(id);
    if (!c) { return; }
    if (charts[id]) { charts[id].destroy(); }
    charts[id] = new Chart(c, config);
  }
  function destroyAll() {
    Object.keys(charts).forEach(function (k) { charts[k].destroy(); });
    charts = {};
  }

  var GRID = { plugins: { legend: { display: false } },
               responsive: true, maintainAspectRatio: false };

  // ── Section 1 — Snapshot ───────────────────────────────────────────────────
  // Analysis context only. Missing cells, duplicate rows and file size are
  // dataset-health facts and are reported once, on Dataset Intelligence.
  function renderOverview(d) {
    var body = bodyOf('overview'); body.innerHTML = '';
    var tiles = [
      ['Rows', fmt(d.total_rows), 'bi-list-ol'],
      ['Columns', fmt(d.total_columns), 'bi-layout-three-columns'],
      ['Numeric columns', fmt(d.n_numeric), 'bi-123'],
      ['Features (ML)', fmt(d.n_features), 'bi-sliders'],
      ['Classes', d.n_classes === null ? 'N/A' : fmt(d.n_classes), 'bi-tags'],
      ['Date coverage', d.date_coverage, 'bi-calendar-range'],
      ['Real / Synthetic', fmt(d.real_records) + ' / ' + fmt(d.synthetic_records), 'bi-database'],
      ['Memory usage', d.memory_usage, 'bi-cpu']
    ];
    var row = el('div', 'row g-2');
    tiles.forEach(function (t) {
      var col = el('div', 'col-6 col-md-4 col-lg-3');
      col.appendChild(el('div', 'eda-tile',
        '<div class="eda-tile-lbl"><i class="bi ' + t[2] + ' me-1"></i>' + esc(t[0]) + '</div>' +
        '<div class="eda-tile-val">' + t[1] + '</div>'));
      row.appendChild(col);
    });
    body.appendChild(row);

    // Data-type composition
    var dt = d.data_types || {};
    var keys = Object.keys(dt);
    if (keys.length) {
      var chips = keys.map(function (k) {
        return '<span class="badge bg-success-subtle text-success border border-success me-1 mb-1">' +
          esc(k) + ': ' + dt[k] + '</span>';
      }).join('');
      body.appendChild(el('div', 'mt-3', '<div class="small text-muted mb-1">Column data types</div>' + chips));
    }
    body.appendChild(el('div', 'text-muted small mt-2',
      (root.dataset.edaSnapshot
        ? '<i class="bi bi-pin-angle me-1"></i>Snapshot taken when this model was trained'
          + ' · training file last modified ' + esc(d.last_modified)
        : '<i class="bi bi-clock-history me-1"></i>Analysed from the file as it stands now'
          + ' · last modified ' + esc(d.last_modified))
      + ' · <a href="' + esc(DI_URL) + '">quality, validation &amp; readiness →</a>'));
    setBadge('overview', d.total_rows + ' rows', 'success');
  }

  // ── Section 2 — Descriptive statistics ─────────────────────────────────────
  function renderDescriptive(d) {
    var body = bodyOf('descriptive'); body.innerHTML = '';
    if (!d.available) { unavailable('descriptive'); return; }
    var cols = ['column', 'count', 'mean', 'median', 'mode', 'min', 'max', 'std', 'variance', 'q1', 'q3', 'iqr'];
    var head = ['Column', 'Count', 'Mean', 'Median', 'Mode', 'Min', 'Max', 'Std', 'Variance', 'Q1', 'Q3', 'IQR'];
    var t = el('table', 'table table-sm table-hover align-middle mb-0');
    t.appendChild(el('thead', 'table-light',
      '<tr>' + head.map(function (h, i) {
        return '<th class="' + (i ? 'text-end' : '') + '">' + esc(h) + '</th>';
      }).join('') + '</tr>'));
    var tb = el('tbody');
    d.columns.forEach(function (r) {
      tb.appendChild(el('tr', null, cols.map(function (c, i) {
        return i === 0 ? '<td><code>' + esc(r[c]) + '</code></td>'
          : '<td class="text-end">' + fmt(r[c]) + '</td>';
      }).join('')));
    });
    t.appendChild(tb);
    var wrap = el('div', 'table-responsive');
    wrap.appendChild(t);
    body.appendChild(wrap);
    setBadge('descriptive', d.columns.length + ' numeric', 'secondary');
  }

  // Sections 3 (missing values) and 4 (duplicates) were REMOVED from this page:
  // they are dataset-health questions, answered once by Dataset Intelligence
  // (dataset_profile._missing_by_column / ._duplicates). Keeping a second
  // rendering here is what made the two pages read as duplicates.

  // ── Section 3 — Feature distributions ──────────────────────────────────────
  function renderDistribution(d) {
    var body = bodyOf('distribution'); body.innerHTML = '';
    if (!d.available) { unavailable('distribution'); return; }
    var row = el('div', 'row g-3');
    var pending = [];   // {cid, config} — built now, drawn after the row is in the DOM
    var idx = 0;
    Object.keys(d.numeric).forEach(function (name) {
      var h = d.numeric[name];
      var col = el('div', 'col-md-6');
      col.appendChild(el('div', 'small fw-semibold text-muted mb-1', esc(name) + ' (histogram)'));
      var cid = 'edaHist_' + (idx++);
      col.appendChild(chartBox(cid));
      row.appendChild(col);
      pending.push({ cid: cid, config: {
        type: 'bar',
        data: { labels: h.labels, datasets: [{ data: h.counts, backgroundColor: BLUE, borderRadius: 3 }] },
        options: Object.assign({}, GRID, { scales: { y: { beginAtZero: true, title: { display: true, text: 'count' } } } })
      } });
    });
    Object.keys(d.categorical).forEach(function (name) {
      var cc = d.categorical[name];
      if (!cc.labels.length) { return; }
      var col = el('div', 'col-md-6');
      col.appendChild(el('div', 'small fw-semibold text-muted mb-1', esc(name) + ' (counts)'));
      var cid = 'edaCat_' + (idx++);
      col.appendChild(chartBox(cid));
      row.appendChild(col);
      var isSev = name === 'Severity';
      pending.push({ cid: cid, config: {
        type: 'bar',
        data: { labels: cc.labels, datasets: [{ data: cc.counts,
          backgroundColor: isSev ? cc.labels.map(function (l) { return SEV_COLOR[l] || GREEN; })
            : cc.labels.map(function (_, i) { return PALETTE[i % PALETTE.length]; }),
          borderRadius: 4 }] },
        options: Object.assign({}, GRID, { scales: { y: { beginAtZero: true, title: { display: true, text: 'records' } } } })
      } });
    });
    body.appendChild(row);   // canvases must be in the document before Chart.js finds them
    pending.forEach(function (p) { makeChart(p.cid, p.config); });
  }

  // ── Section 4 — Correlation (CSS-grid heatmap) ─────────────────────────────
  function corrColor(v) {
    if (v === null || v === undefined) { return '#f1f5f4'; }
    // Diverging red(-1) → white(0) → green(+1), matching the dashboard identity.
    var a = Math.min(Math.abs(v), 1);
    if (v >= 0) { return 'rgba(25,135,84,' + (0.12 + 0.75 * a).toFixed(3) + ')'; }
    return 'rgba(220,53,69,' + (0.12 + 0.75 * a).toFixed(3) + ')';
  }
  function renderCorrelation(d) {
    var body = bodyOf('correlation'); body.innerHTML = '';
    if (!d.available) {
      body.appendChild(el('div', 'text-muted', esc(d.reason || 'Not available.')));
      setBadge('correlation', null); return;
    }
    var wrap = el('div', 'eda-heatmap-wrap');
    var t = el('table', 'eda-heatmap');
    var thead = el('thead');
    var hr = el('tr');
    hr.appendChild(el('th', 'colhdr rowhdr', ''));
    d.labels.forEach(function (l) { hr.appendChild(el('th', 'colhdr', esc(l))); });
    thead.appendChild(hr); t.appendChild(thead);
    var tb = el('tbody');
    d.matrix.forEach(function (rowVals, i) {
      var tr = el('tr');
      tr.appendChild(el('th', 'rowhdr', esc(d.labels[i])));
      rowVals.forEach(function (v) {
        var td = el('td', null, v === null ? '' : v.toFixed(2));
        td.style.backgroundColor = corrColor(v);
        tr.appendChild(td);
      });
      tb.appendChild(tr);
    });
    t.appendChild(tb); wrap.appendChild(t); body.appendChild(wrap);

    function pairList(title, arr, kind) {
      var box = el('div', 'col-md-6');
      var lines = arr.length ? arr.map(function (p) {
        return '<li><code>' + esc(p.a) + '</code> ↔ <code>' + esc(p.b) +
          '</code> <span class="badge bg-' + kind + '-subtle text-' + kind +
          ' border border-' + kind + ' ms-1">r = ' + p.r.toFixed(2) + '</span></li>';
      }).join('') : '<li class="text-muted">none</li>';
      box.appendChild(el('div', 'mt-3', '<div class="small fw-semibold mb-1">' + title + '</div><ul class="mb-0 small">' + lines + '</ul>'));
      return box;
    }
    var prow = el('div', 'row g-3');
    prow.appendChild(pairList('Strongest positive', d.strongest_positive, 'success'));
    prow.appendChild(pairList('Strongest negative', d.strongest_negative, 'danger'));
    body.appendChild(prow);
    body.appendChild(note(d.note));
    setBadge('correlation', d.labels.length + '×' + d.labels.length, 'secondary');
  }

  // ── Section 5 — Outliers ───────────────────────────────────────────────────
  function renderOutliers(d) {
    var body = bodyOf('outliers'); body.innerHTML = '';
    if (!d.available) { unavailable('outliers'); return; }
    var t = el('table', 'table table-sm align-middle mb-0');
    t.appendChild(el('thead', 'table-light',
      '<tr><th>Feature</th><th class="text-end">Min</th><th class="text-end">Q1</th>' +
      '<th class="text-end">Median</th><th class="text-end">Q3</th><th class="text-end">Max</th>' +
      '<th class="text-end">IQR</th><th class="text-end">Outliers</th><th style="width:22%">Spread</th></tr>'));
    var tb = el('tbody');
    d.boxplots.forEach(function (b) {
      var lo = Math.min(b.min, b.lower_fence), hi = Math.max(b.max, b.upper_fence);
      var span = (hi - lo) || 1;
      function pct(x) { return (100 * (x - lo) / span); }
      var track = '<div class="eda-box-track">' +
        '<div class="eda-box-range" style="left:' + pct(b.q1).toFixed(1) + '%;width:' +
        (pct(b.q3) - pct(b.q1)).toFixed(1) + '%"></div>' +
        '<div class="eda-box-median" style="left:' + pct(b.median).toFixed(1) + '%"></div></div>';
      tb.appendChild(el('tr', null,
        '<td><code>' + esc(b.column) + '</code></td>' +
        '<td class="text-end">' + fmt(b.min) + '</td>' +
        '<td class="text-end">' + fmt(b.q1) + '</td>' +
        '<td class="text-end">' + fmt(b.median) + '</td>' +
        '<td class="text-end">' + fmt(b.q3) + '</td>' +
        '<td class="text-end">' + fmt(b.max) + '</td>' +
        '<td class="text-end">' + fmt(b.iqr) + '</td>' +
        '<td class="text-end">' + (b.n_outliers > 0
          ? '<span class="badge bg-danger-subtle text-danger border border-danger">' + b.n_outliers + ' (' + fmt(b.pct_outliers) + '%)</span>'
          : '<span class="text-muted">0</span>') + '</td>' +
        '<td>' + track + '</td>'));
    });
    t.appendChild(tb);
    var wrap = el('div', 'table-responsive'); wrap.appendChild(t); body.appendChild(wrap);
    body.appendChild(note(d.note));
    setBadge('outliers', d.total_outliers + ' outliers', d.total_outliers ? 'warning' : 'success');
  }

  // ── Section 6 — Class distribution ─────────────────────────────────────────
  function renderClassBalance(d) {
    var body = bodyOf('class_balance'); body.innerHTML = '';
    if (!d.available) { unavailable('class_balance'); return; }
    var row = el('div', 'row g-3');
    var pending = [];
    var idx = 0;
    Object.keys(d.blocks).forEach(function (name) {
      var b = d.blocks[name];
      if (!b.labels.length) { return; }
      var col = el('div', 'col-md-6');
      var imb = d.imbalance[name];
      var badge = imb ? ('<span class="badge ms-2 bg-' + (imb.imbalanced ? 'warning text-dark' : 'success-subtle text-success border border-success') +
        '">imbalance ' + imb.ratio + ':1</span>') : '';
      col.appendChild(el('div', 'small fw-semibold text-muted mb-1', esc(name) + badge));
      var cid = 'edaClass_' + (idx++);
      col.appendChild(chartBox(cid));
      if (imb) {
        col.appendChild(el('div', 'small text-muted mt-1',
          'Majority: <strong>' + esc(imb.majority) + '</strong> (' + imb.majority_count +
          ') · Minority: <strong>' + esc(imb.minority) + '</strong> (' + imb.minority_count + ')'));
      }
      row.appendChild(col);
      var isSev = name === 'Severity';
      pending.push({ cid: cid, config: {
        type: 'bar',
        data: { labels: b.labels, datasets: [{ data: b.counts,
          backgroundColor: isSev ? b.labels.map(function (l) { return SEV_COLOR[l] || GREEN; })
            : b.labels.map(function (_, i) { return PALETTE[i % PALETTE.length]; }),
          borderRadius: 4 }] },
        options: Object.assign({}, GRID, { indexAxis: b.labels.length > 5 ? 'y' : 'x',
          scales: { x: { beginAtZero: true }, y: { beginAtZero: true } } })
      } });
    });
    body.appendChild(row);
    pending.forEach(function (p) { makeChart(p.cid, p.config); });
    var anyImb = Object.keys(d.imbalance).some(function (k) { return d.imbalance[k].imbalanced; });
    setBadge('class_balance', anyImb ? 'imbalance flagged' : 'balanced', anyImb ? 'warning' : 'success');
  }

  // ── Section 7 — Seasonal ───────────────────────────────────────────────────
  function renderSeasonal(d) {
    var body = bodyOf('seasonal'); body.innerHTML = '';
    if (!d.available) { unavailable('seasonal'); return; }
    body.appendChild(el('div', 'd-flex flex-wrap gap-2 mb-3',
      '<span class="badge bg-primary-subtle text-primary border border-primary fs-6"><i class="bi bi-cloud-rain me-1"></i>Wet (Jun–Nov): ' + d.wet_count + '</span>' +
      '<span class="badge bg-warning-subtle text-warning border border-warning fs-6"><i class="bi bi-sun me-1"></i>Dry (Dec–May): ' + d.dry_count + '</span>'));
    var row = el('div', 'row g-3');
    var mcol = el('div', 'col-md-6');
    mcol.appendChild(el('div', 'small fw-semibold text-muted mb-1', 'Monthly observation counts'));
    mcol.appendChild(chartBox('edaSeasonMonth'));
    row.appendChild(mcol);
    if (d.yearly_trend) {
      var ycol = el('div', 'col-md-6');
      ycol.appendChild(el('div', 'small fw-semibold text-muted mb-1', 'Yearly observation counts'));
      ycol.appendChild(chartBox('edaSeasonYear'));
      row.appendChild(ycol);
    }
    if (d.season_severity) {
      var scol = el('div', 'col-md-6');
      scol.appendChild(el('div', 'small fw-semibold text-muted mb-1', 'Season × Severity'));
      scol.appendChild(chartBox('edaSeasonSev'));
      row.appendChild(scol);
    }
    if (d.season_pest) {
      var pcol = el('div', 'col-md-6');
      pcol.appendChild(el('div', 'small fw-semibold text-muted mb-1', 'Season × Pest / Disease'));
      pcol.appendChild(chartBox('edaSeasonPest', true));
      row.appendChild(pcol);
    }
    body.appendChild(row);

    var mt = d.monthly_trend;
    var maxI = mt.counts.indexOf(Math.max.apply(null, mt.counts));
    makeChart('edaSeasonMonth', {
      type: 'bar',
      data: { labels: mt.labels, datasets: [{ data: mt.counts,
        backgroundColor: mt.counts.map(function (_, i) { return i === maxI ? '#dc3545' : GREEN; }), borderRadius: 4 }] },
      options: Object.assign({}, GRID, { scales: { y: { beginAtZero: true } } })
    });
    if (d.yearly_trend) {
      makeChart('edaSeasonYear', {
        type: 'line',
        data: { labels: d.yearly_trend.labels, datasets: [{ data: d.yearly_trend.counts,
          borderColor: BLUE, backgroundColor: 'rgba(13,110,253,.10)', fill: true, tension: 0.25, pointRadius: 2 }] },
        options: Object.assign({}, GRID, { scales: { y: { beginAtZero: true } } })
      });
    }
    if (d.season_severity) {
      var ss = d.season_severity;
      makeChart('edaSeasonSev', {
        type: 'bar',
        data: { labels: ss.seasons, datasets: ss.labels.map(function (lbl, j) {
          return { label: lbl, backgroundColor: SEV_COLOR[lbl] || PALETTE[j],
            data: ss.counts.map(function (r) { return r[j]; }) };
        }) },
        options: Object.assign({}, GRID, { plugins: { legend: { display: true, position: 'bottom' } },
          scales: { x: { stacked: true }, y: { stacked: true, beginAtZero: true } } })
      });
    }
    if (d.season_pest) {
      var sp = d.season_pest;
      makeChart('edaSeasonPest', {
        type: 'bar',
        data: { labels: sp.pests, datasets: [
          { label: 'Wet', data: sp.wet, backgroundColor: BLUE },
          { label: 'Dry', data: sp.dry, backgroundColor: '#fd7e14' }] },
        options: Object.assign({}, GRID, { indexAxis: 'y', plugins: { legend: { display: true, position: 'bottom' } },
          scales: { x: { stacked: true, beginAtZero: true }, y: { stacked: true } } })
      });
    }
    setBadge('seasonal', d.wet_count + ' wet / ' + d.dry_count + ' dry', 'primary');
  }

  // ── Section 8 — Crop-specific ─────────────────────────────────────────────
  function renderCropSpecific(d) {
    var body = bodyOf('crop_specific'); body.innerHTML = '';
    if (!d.available) { unavailable('crop_specific'); return; }
    var tiles = el('div', 'row g-2 mb-3');
    function tile(lbl, val, icon, cls) {
      var col = el('div', 'col-6 col-md-3');
      col.appendChild(el('div', 'eda-tile',
        '<div class="eda-tile-lbl"><i class="bi ' + icon + ' me-1"></i>' + esc(lbl) + '</div>' +
        '<div class="eda-tile-val ' + (cls || '') + '">' + val + '</div>'));
      tiles.appendChild(col);
    }
    tile('Crop', esc(d.crop), 'bi-flower1', 'text-success');
    if (d.most_common_pest) { tile('Most common', esc(d.most_common_pest) + ' <span class="fs-6 text-muted">(' + d.most_common_pest_count + ')</span>', 'bi-bug'); }
    (Object.keys(d.weather_summary || {})).forEach(function (k) {
      tile(k, fmt(d.weather_summary[k], 1), 'bi-thermometer-half');
    });
    body.appendChild(tiles);

    var row = el('div', 'row g-3');
    if (d.severity) {
      var sc = el('div', 'col-md-6');
      sc.appendChild(el('div', 'small fw-semibold text-muted mb-1', 'Severity distribution'));
      sc.appendChild(chartBox('edaCropSev'));
      row.appendChild(sc);
    }
    if (d.monthly_trend) {
      var mc = el('div', 'col-md-6');
      mc.appendChild(el('div', 'small fw-semibold text-muted mb-1', 'Monthly outbreak counts'));
      mc.appendChild(chartBox('edaCropMonth'));
      row.appendChild(mc);
    }
    if (d.growth_stage) {
      var gc = el('div', 'col-md-6');
      gc.appendChild(el('div', 'small fw-semibold text-muted mb-1', 'Growth-stage distribution'));
      gc.appendChild(chartBox('edaCropStage'));
      row.appendChild(gc);
    }
    body.appendChild(row);

    if (d.severity) {
      makeChart('edaCropSev', {
        type: 'doughnut',
        data: { labels: d.severity.labels, datasets: [{ data: d.severity.counts,
          backgroundColor: d.severity.labels.map(function (l) { return SEV_COLOR[l] || GREEN; }), borderColor: '#fff', borderWidth: 2 }] },
        options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { position: 'bottom' } } }
      });
    }
    if (d.monthly_trend) {
      makeChart('edaCropMonth', {
        type: 'bar',
        data: { labels: d.monthly_trend.labels, datasets: [{ data: d.monthly_trend.counts, backgroundColor: GREEN, borderRadius: 4 }] },
        options: Object.assign({}, GRID, { scales: { y: { beginAtZero: true } } })
      });
    }
    if (d.growth_stage) {
      makeChart('edaCropStage', {
        type: 'bar',
        data: { labels: d.growth_stage.labels, datasets: [{ data: d.growth_stage.counts,
          backgroundColor: d.growth_stage.labels.map(function (_, i) { return PALETTE[i % PALETTE.length]; }), borderRadius: 4 }] },
        options: Object.assign({}, GRID, { scales: { y: { beginAtZero: true } } })
      });
    }
    setBadge('crop_specific', d.crop, 'success');
  }

  // ── Section 9 — Feature relationships ──────────────────────────────────────
  function renderRelationships(d) {
    var body = bodyOf('relationships'); body.innerHTML = '';
    if (!d.available) { unavailable('relationships'); return; }
    var t = el('table', 'table table-sm align-middle mb-0');
    t.appendChild(el('thead', 'table-light',
      '<tr><th>Feature</th><th class="text-end">r with severity</th>' +
      '<th class="text-end">Mean · Low</th><th class="text-end">Mean · Moderate</th><th class="text-end">Mean · High</th></tr>'));
    var tb = el('tbody');
    d.relationships.forEach(function (r) {
      var rc = (r.corr === null) ? '<span class="text-muted">—</span>'
        : '<span class="badge bg-' + (r.corr >= 0 ? 'success' : 'danger') + '-subtle text-' +
          (r.corr >= 0 ? 'success' : 'danger') + ' border border-' + (r.corr >= 0 ? 'success' : 'danger') + '">' + r.corr.toFixed(2) + '</span>';
      tb.appendChild(el('tr', null,
        '<td>' + esc(r.feature) + '</td>' +
        '<td class="text-end">' + rc + '</td>' +
        '<td class="text-end">' + fmt(r.means_by_severity.Low) + '</td>' +
        '<td class="text-end">' + fmt(r.means_by_severity.Moderate) + '</td>' +
        '<td class="text-end">' + fmt(r.means_by_severity.High) + '</td>'));
    });
    t.appendChild(tb);
    var wrap = el('div', 'table-responsive'); wrap.appendChild(t); body.appendChild(wrap);
    if (d.month_outbreak) {
      body.appendChild(el('div', 'small fw-semibold text-muted mt-3 mb-1', 'Month vs outbreak count'));
      body.appendChild(chartBox('edaRelMonth'));
      makeChart('edaRelMonth', {
        type: 'bar',
        data: { labels: d.month_outbreak.labels, datasets: [{ data: d.month_outbreak.counts, backgroundColor: BLUE, borderRadius: 4 }] },
        options: Object.assign({}, GRID, { scales: { y: { beginAtZero: true } } })
      });
    }
    body.appendChild(note(d.note));
    setBadge('relationships', d.relationships.length + ' features', 'secondary');
  }

  // ── Section 10 — Leakage screening ─────────────────────────────────────────
  function renderLeakage(d) {
    var body = bodyOf('leakage'); body.innerHTML = '';
    if (!d.available) { unavailable('leakage'); return; }
    if (!d.warnings.length) {
      body.appendChild(el('div', 'alert alert-success mb-2',
        '<i class="bi bi-shield-check me-2"></i>No feature exceeded the leakage-correlation threshold.'));
    } else {
      d.warnings.forEach(function (w) {
        var box = el('div', 'p-3 mb-2 rounded eda-warning');
        box.appendChild(el('div', null,
          '<i class="bi bi-exclamation-triangle text-danger me-2"></i><strong>' + esc(w.feature) + '</strong> vs <em>' + esc(w.target) + '</em>' +
          (w.corr !== null ? ' <span class="badge bg-danger-subtle text-danger border border-danger ms-1">r = ' + w.corr + '</span>' : '')));
        box.appendChild(el('div', 'small text-muted mt-1', esc(w.message)));
        body.appendChild(box);
      });
    }
    body.appendChild(note(d.note));
    setBadge('leakage', d.warnings.length + ' note(s)', d.warnings.length ? 'danger' : 'success');
  }

  // ── Section 11 — Research insights ─────────────────────────────────────────
  // Findings first, then the caveats that qualify how they may be read. The
  // separate "Research Limitations" section was folded in here: dataset-health
  // limitations belong to Dataset Intelligence, and the remaining items only
  // make sense next to the findings they qualify.
  function renderInsights(d) {
    var body = bodyOf('insights'); body.innerHTML = '';
    if (!d.available) { unavailable('insights'); return; }
    d.items.forEach(function (txt) {
      body.appendChild(el('div', 'p-2 px-3 mb-2 rounded eda-insight',
        '<i class="bi bi-lightbulb text-success me-2"></i>' + esc(txt)));
    });
    body.appendChild(note('Observations are generated from the computed statistics above — none are hand-written.'));

    var caveats = d.caveats || [];
    if (caveats.length) {
      body.appendChild(el('div', 'fw-semibold small text-muted mt-4 mb-2',
        '<i class="bi bi-exclamation-circle me-1"></i>Caveats for interpretation'));
      caveats.forEach(function (it) {
        body.appendChild(el('div', 'p-3 mb-2 rounded eda-limitation',
          '<div><i class="bi bi-clipboard-x text-warning me-2"></i><strong>' + esc(it.title) + '</strong></div>' +
          '<div class="small text-muted mt-1">' + esc(it.detail) + '</div>'));
      });
      body.appendChild(note('Dataset-health limits (missing values, duplicates, geographic resolution, '
        + 'unavailable agronomic variables) are listed on Dataset Intelligence instead.'));
    }
    setBadge('insights', d.items.length + ' insight(s)', 'success');
  }

  // ── Orchestration ──────────────────────────────────────────────────────────
  // 'missing', 'duplicates' and 'limitations' are intentionally absent — see the
  // note above section 3 and the Insights caveats block.
  var RENDERERS = {
    overview: renderOverview, descriptive: renderDescriptive,
    distribution: renderDistribution, correlation: renderCorrelation,
    outliers: renderOutliers, class_balance: renderClassBalance, seasonal: renderSeasonal,
    crop_specific: renderCropSpecific, relationships: renderRelationships, leakage: renderLeakage,
    insights: renderInsights
  };

  function render(payload) {
    destroyAll();
    // Reset visibility (a previous dataset may have hidden some sections).
    document.querySelectorAll('.eda-section').forEach(function (s) { showSection(s.dataset.section); });
    var s = payload.sections || {};
    Object.keys(RENDERERS).forEach(function (key) {
      var data = s[key];
      if (!data) { unavailable(key); return; }
      try { RENDERERS[key](data); }
      catch (e) { /* one bad section must not blank the page */
        var b = bodyOf(key);
        if (b) { b.innerHTML = '<div class="text-danger small">Could not render this section.</div>'; }
        if (window.console) { console.error('EDA section "' + key + '" failed:', e); }
      }
    });
  }

  var loading = document.getElementById('edaLoading');
  var errBox = document.getElementById('edaError');
  var sections = document.getElementById('edaSections');

  function load(url) {
    loading.classList.remove('d-none');
    errBox.classList.add('d-none');
    sections.classList.add('d-none');
    fetch(url, { headers: { 'X-Requested-With': 'XMLHttpRequest' } })
      .then(function (r) { if (!r.ok) { throw new Error('HTTP ' + r.status); } return r.json(); })
      .then(function (payload) {
        if (!payload.exists) { throw new Error(payload.error || 'Dataset not found.'); }
        // Reveal the container BEFORE rendering so Chart.js measures each canvas
        // at its real size (a canvas created inside display:none paints at 0×0).
        loading.classList.add('d-none');
        sections.classList.remove('d-none');
        render(payload);
      })
      .catch(function (e) {
        loading.classList.add('d-none');
        errBox.textContent = 'Could not load exploratory analysis: ' + e.message;
        errBox.classList.remove('d-none');
      });
  }

  // Dataset switcher wiring
  var buttons = Array.prototype.slice.call(document.querySelectorAll('#edaSwitch [data-eda-key]'));
  buttons.forEach(function (btn) {
    btn.addEventListener('click', function () {
      buttons.forEach(function (b) { b.classList.remove('active'); });
      btn.classList.add('active');
      load(btn.getAttribute('data-eda-url'));
    });
  });

  // Smooth-scroll jump nav (accounts for the sticky header)
  document.querySelectorAll('.eda-jumpnav a[href^="#"]').forEach(function (a) {
    a.addEventListener('click', function (ev) {
      var target = document.querySelector(a.getAttribute('href'));
      if (target) { ev.preventDefault(); target.scrollIntoView({ behavior: 'smooth', block: 'start' }); }
    });
  });

  // Initial load — first dataset button
  if (buttons.length) { load(buttons[0].getAttribute('data-eda-url')); }
})();
