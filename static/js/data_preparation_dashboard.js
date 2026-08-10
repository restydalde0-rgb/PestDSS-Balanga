/* ============================================================================
 * data_preparation_dashboard.js — client renderer for the Data Preparation &
 * Feature Engineering module (CRISP-DM Phase 3).
 *
 * Fetches the read-only JSON produced by app/data_preparation_analysis.py
 * (GET /admin/data-preparation/<key>/data) and draws the sixteen sections with
 * Chart.js (already loaded by base.html) plus HTML/CSS pipeline & lineage
 * diagrams. Pure presentation — every number comes from the backend payload.
 * Canvases are appended to the DOM BEFORE new Chart() so none paint at 0×0.
 * ========================================================================== */
(function () {
  'use strict';

  var root = document.getElementById('prepRoot');
  if (!root) { return; }

  var SEV_COLOR = { Low: '#198754', Moderate: '#ffc107', High: '#dc3545' };
  var PALETTE = ['#198754', '#0d6efd', '#fd7e14', '#dc3545', '#6610f2',
                 '#0dcaf0', '#20c997', '#6c757d', '#d63384', '#198038'];
  var GREEN = '#198754', BLUE = '#0d6efd', GREY = '#adb5bd';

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
  function orDash(v, note) {
    if (v === null || v === undefined) {
      return '<span class="text-muted fst-italic">' + esc(note || 'Not tracked') + '</span>';
    }
    return fmt(v);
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
  function unavailable(a, reason) {
    var s = sectionEl(a);
    if (s) {
      var body = s.querySelector('[data-section-body]');
      if (body && reason) {
        body.innerHTML = '<div class="alert alert-light border mb-0 text-muted">' +
          '<i class="bi bi-slash-circle me-2"></i>' + esc(reason) + '</div>';
        setBadge(a, 'Not applicable', 'secondary');
        return;
      }
      s.classList.add('d-none');
    }
    var jump = document.querySelector('.eda-jumpnav a[data-jump="' + a + '"]');
    if (jump && !reason) { jump.classList.add('d-none'); }
  }
  function showSection(a) {
    var s = sectionEl(a); if (s) { s.classList.remove('d-none'); }
    var jump = document.querySelector('.eda-jumpnav a[data-jump="' + a + '"]');
    if (jump) { jump.classList.remove('d-none'); }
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
  function wrapTable(t, cls) {
    var w = el('div', cls || 'table-responsive'); w.appendChild(t); return w;
  }

  var GRID = { plugins: { legend: { display: false } }, responsive: true, maintainAspectRatio: false };

  var STATUS_STYLE = {
    'Not prepared': 'secondary', 'Validation required': 'danger',
    'Prepared but outdated': 'warning', 'Prepared and current': 'success',
    'Ready for training / current': 'success', 'Prepared (analytics-only)': 'info',
    'Blocked by critical issues': 'danger',
  };

  // ── 1. Overview ─────────────────────────────────────────────────────────────
  function rOverview(d) {
    var b = bodyOf('overview'); b.innerHTML = '';
    var style = STATUS_STYLE[d.readiness_label] || 'secondary';
    b.appendChild(el('div', 'mb-3',
      '<span class="badge bg-' + style + ' fs-6"><i class="bi bi-flag me-1"></i>' + esc(d.readiness_label) + '</span>' +
      (d.model_status ? ' <span class="badge bg-light text-muted fs-6">Model: ' + esc(d.model_status) + '</span>' : '')));
    var tiles = [
      ['Purpose', esc(d.dataset_purpose), 'bi-bullseye'],
      ['Source file', '<code>' + esc(d.source_file) + '</code>', 'bi-file-earmark'],
      ['Source category', esc(d.source_category), 'bi-tags'],
      ['Prepared rows', fmt(d.prepared_rows), 'bi-list-ol'],
      ['Prepared columns', fmt(d.prepared_columns), 'bi-layout-three-columns'],
      ['Model features', fmt(d.n_features), 'bi-sliders'],
      ['Targets', fmt(d.n_targets), 'bi-bullseye'],
      ['Real / Synthetic', fmt(d.real_records) + ' / ' + fmt(d.synthetic_records), 'bi-database'],
      ['Completeness', d.completeness == null ? '—' : d.completeness + '%', 'bi-check2-square'],
      ['Validity', d.validity == null ? '—' : d.validity + '%', 'bi-patch-check'],
      ['Version identifier', '<code class="small">' + esc(d.fingerprint || '—') + '</code>', 'bi-fingerprint'],
      ['Last modified', esc(d.last_modified), 'bi-clock-history'],
    ];
    var row = el('div', 'row g-2');
    tiles.forEach(function (t) {
      var col = el('div', 'col-6 col-md-4 col-lg-3');
      col.appendChild(tile(t[0], t[1], t[2]));
      row.appendChild(col);
    });
    b.appendChild(row);
    var mm = d.matches_latest_fingerprint;
    b.appendChild(el('div', 'small mt-2 ' + (mm === false ? 'text-warning' : 'text-muted'),
      '<i class="bi ' + (mm === true ? 'bi-check-circle text-success' : mm === false ? 'bi-exclamation-triangle' : 'bi-dash-circle') + ' me-1"></i>' +
      (mm === true ? 'The prepared file matches the fingerprint the active model was trained from.' :
       mm === false ? 'The dataset changed since the model was trained — a retrain is recommended.' :
       'No stored fingerprint to compare (weather trains no model, or no baseline recorded yet).')));
    setBadge('overview', d.readiness_label, style);
  }

  // ── 2. Pipeline ─────────────────────────────────────────────────────────────
  function rPipeline(d) {
    var b = bodyOf('pipeline'); b.innerHTML = '';
    b.appendChild(el('div', 'small text-muted mb-2',
      'Prepare module: <code>' + esc(d.prepare_module) + '</code>'));
    var strip = el('div', 'dp-pipeline');
    d.stages.forEach(function (s, i) {
      var na = s.status !== 'Active';
      var node = el('div', 'dp-stage' + (na ? ' na' : ''));
      var badge = na
        ? '<span class="badge bg-secondary-subtle text-secondary border border-secondary dp-stage-badge">N/A</span>'
        : '<span class="badge bg-success-subtle text-success border border-success dp-stage-badge">Active</span>';
      var rows = (s.affected_rows !== null && s.affected_rows !== undefined)
        ? ('<div class="dp-stage-cols"><i class="bi bi-list-ol me-1"></i>' + fmt(s.affected_rows) + ' rows</div>')
        : (s.affected_rows_note && s.affected_rows_note !== '—'
            ? '<div class="dp-stage-cols text-muted fst-italic">' + esc(s.affected_rows_note) + '</div>' : '');
      node.innerHTML =
        '<div class="d-flex justify-content-between align-items-start"><span class="dp-stage-name">' + (i + 1) + '. ' + esc(s.name) + '</span>' + badge + '</div>' +
        '<div class="small text-muted mt-1">' + esc(s.purpose) + '</div>' +
        '<div class="dp-stage-src mt-1"><i class="bi bi-code-slash me-1"></i>' + esc(s.source) + '</div>' +
        '<div class="dp-stage-cols">' + esc((s.affected_columns || []).join(', ')) + '</div>' + rows +
        (s.reason ? '<div class="small text-muted fst-italic mt-1">' + esc(s.reason) + '</div>' : '');
      strip.appendChild(node);
    });
    b.appendChild(strip);
    b.appendChild(note('Only stages that truly exist in the codebase are shown; row counts come from the last recorded import (or "Not tracked" when none).'));
    setBadge('pipeline', d.stages.filter(function (s) { return s.status === 'Active'; }).length + ' active stages', 'secondary');
  }

  // ── 3. Raw vs Prepared ──────────────────────────────────────────────────────
  function rRawPrepared(d) {
    var b = bodyOf('raw_prepared'); b.innerHTML = '';
    var p = d.prepared, raw = d.raw;
    if (raw.tracked) {
      var row = el('div', 'row g-2 mb-3');
      [['Uploaded', raw.uploaded_rows, 'bi-upload'], ['Cleaned', raw.rows_corrected, 'bi-eraser'],
       ['Duplicates removed', raw.duplicates_removed, 'bi-files'], ['Rejected', raw.rows_rejected, 'bi-x-octagon'],
       ['Final rows', raw.final_row_count, 'bi-check2-circle']].forEach(function (t) {
        var col = el('div', 'col'); col.appendChild(tile(t[0], fmt(t[1]), t[2])); row.appendChild(col);
      });
      b.appendChild(row);
      b.appendChild(chartBox('dpRawPrep'));
      b.appendChild(note(d.note));
      makeChart('dpRawPrep', {
        type: 'bar',
        data: { labels: ['Uploaded', 'Rejected', 'Duplicates removed', 'Final (prepared)'],
          datasets: [{ data: [raw.uploaded_rows, raw.rows_rejected, raw.duplicates_removed, raw.final_row_count],
            backgroundColor: [GREY, '#dc3545', '#fd7e14', GREEN], borderRadius: 4 }] },
        options: Object.assign({}, GRID, { scales: { y: { beginAtZero: true } } })
      });
    } else {
      b.appendChild(el('div', 'alert alert-light border',
        '<i class="bi bi-info-circle me-2"></i>' + esc(d.note)));
    }
    // Prepared-side profile tiles (always available)
    var grid = el('div', 'row g-2 mt-1');
    [['Prepared rows', p.prepared_rows, 'bi-list-ol'], ['Columns', p.prepared_columns, 'bi-layout-three-columns'],
     ['Numeric cols', p.numeric_columns, 'bi-123'], ['Categorical cols', p.categorical_columns, 'bi-alphabet'],
     ['Missing cells', p.missing_cells, 'bi-question-octagon'], ['Duplicate rows', p.duplicate_rows, 'bi-files'],
     ['Excluded cols', p.excluded_columns, 'bi-funnel'], ['Engineered features', p.engineered_features, 'bi-magic']].forEach(function (t) {
      var col = el('div', 'col-6 col-md-3'); col.appendChild(tile(t[0], fmt(t[1]), t[2])); grid.appendChild(col);
    });
    b.appendChild(el('div', 'small fw-semibold text-muted mt-3 mb-1', 'Prepared table profile (live)'));
    b.appendChild(grid);
    setBadge('raw_prepared', raw.tracked ? 'import recorded' : 'not tracked', raw.tracked ? 'success' : 'secondary');
  }

  // ── 4. Cleaning ─────────────────────────────────────────────────────────────
  function rCleaning(d) {
    var b = bodyOf('cleaning'); b.innerHTML = '';
    var t = table(['Transformation', 'Column', 'Rule', 'Kind', 'Affected', 'Before → After', 'Reason'], []);
    var tb = t.querySelector('tbody');
    d.actions.forEach(function (a) {
      tb.appendChild(el('tr', null,
        '<td class="fw-semibold">' + esc(a.transform) + '</td>' +
        '<td><code>' + esc(a.column) + '</code></td>' +
        '<td class="small text-muted">' + esc(a.rule) + '</td>' +
        '<td><span class="dp-kind dp-kind-' + esc(a.kind) + '">' + esc(a.kind) + '</span></td>' +
        '<td>' + (a.affected == null ? '<span class="text-muted fst-italic small">' + esc(a.affected_note || 'Not tracked') + '</span>' : fmt(a.affected)) + '</td>' +
        '<td class="small"><code>' + esc(a.before) + '</code> → <code>' + esc(a.after) + '</code></td>' +
        '<td class="small text-muted">' + esc(a.reason) + '</td>'));
    });
    b.appendChild(wrapTable(t));
    b.appendChild(note(d.tracked ? 'Affected counts are from the last recorded import.'
      : 'No import has been recorded, so exact affected counts show "Not tracked by the current pipeline". Rules are still exact.'));
    setBadge('cleaning', d.actions.length + ' actions', 'secondary');
  }

  // ── 5. Missing ──────────────────────────────────────────────────────────────
  function rMissing(d) {
    var b = bodyOf('missing'); b.innerHTML = '';
    var lg = d.legend;
    b.appendChild(el('div', 'd-flex flex-wrap gap-2 mb-2 small',
      Object.keys(lg).map(function (k) {
        return '<span class="badge bg-light text-dark border" title="' + esc(lg[k]) + '">' + esc(k.replace(/_/g, ' ')) + '</span>';
      }).join('')));
    var t = table(['Column', 'Missing', '%', 'Treatment', 'Kind'], ['', 'r', 'r', '', '']);
    var tb = t.querySelector('tbody');
    d.columns.forEach(function (c) {
      tb.appendChild(el('tr', c.missing > 0 ? 'table-warning' : null,
        '<td><code>' + esc(c.column) + '</code></td>' +
        '<td class="text-end">' + fmt(c.missing) + '</td>' +
        '<td class="text-end">' + fmt(c.pct) + '%</td>' +
        '<td class="small">' + esc(c.treatment) + '</td>' +
        '<td><span class="dp-kind dp-kind-' + esc(c.kind) + '">' + esc(c.kind) + '</span></td>'));
    });
    b.appendChild(wrapTable(t));
    if (d.affected.length) {
      b.appendChild(el('div', 'small fw-semibold text-muted mt-3 mb-1', 'Columns with missing values (%)'));
      b.appendChild(chartBox('dpMissing'));
      makeChart('dpMissing', {
        type: 'bar',
        data: { labels: d.affected.map(function (c) { return c.column; }),
          datasets: [{ data: d.affected.map(function (c) { return c.pct; }),
            backgroundColor: '#fd7e14', borderRadius: 4 }] },
        options: Object.assign({}, GRID, { indexAxis: 'y', scales: { x: { beginAtZero: true, title: { display: true, text: '% missing' } } } })
      });
    }
    b.appendChild(note(d.note));
    setBadge('missing', d.n_affected + ' column(s)', d.n_affected ? 'warning' : 'success');
  }

  // ── 6. Duplicates ───────────────────────────────────────────────────────────
  function rDuplicates(d) {
    var b = bodyOf('duplicates'); b.innerHTML = '';
    var row = el('div', 'row g-2 mb-2');
    [['Exact duplicates', d.exact_duplicates, 'bi-files'], ['Exact %', d.exact_pct + '%', 'bi-percent'],
     ['Key-field duplicates', d.key_duplicates, 'bi-key']].forEach(function (t) {
      var col = el('div', 'col-6 col-md-4'); col.appendChild(tile(t[0], fmt(t[1]), t[2])); row.appendChild(col);
    });
    b.appendChild(row);
    b.appendChild(el('div', 'small text-muted mb-2', 'Key fields checked: ' +
      (d.key_fields.length ? d.key_fields.map(function (f) { return '<code>' + esc(f) + '</code>'; }).join(', ') : '—')));
    b.appendChild(el('div', 'p-2 px-3 rounded eda-insight small', '<i class="bi bi-shield-check text-success me-2"></i>' + esc(d.retention_reason)));
    b.appendChild(note(d.removed_note));
    setBadge('duplicates', d.exact_duplicates + ' exact', d.exact_duplicates ? 'warning' : 'success');
  }

  // ── 7. Dtypes ───────────────────────────────────────────────────────────────
  function rDtypes(d) {
    var b = bodyOf('dtypes'); b.innerHTML = '';
    var t = table(['Column', 'Raw (as read)', 'Prepared type', 'Contract type', 'Invalid', 'Example'], []);
    var tb = t.querySelector('tbody');
    d.columns.forEach(function (c) {
      tb.appendChild(el('tr', null,
        '<td><code>' + esc(c.column) + '</code></td>' +
        '<td class="small text-muted">' + esc(c.raw_type) + '</td>' +
        '<td><span class="badge bg-light text-dark border">' + esc(c.prepared_type) + '</span></td>' +
        '<td class="small">' + esc(c.contract_type) + '</td>' +
        '<td>' + (c.invalid_conversions == null ? '—' : (c.invalid_conversions > 0 ? '<span class="text-danger">' + c.invalid_conversions + '</span>' : '0')) + '</td>' +
        '<td class="small"><code>' + esc(c.example) + '</code></td>'));
    });
    b.appendChild(wrapTable(t));
    b.appendChild(note(d.note));
    setBadge('dtypes', d.columns.length + ' columns', 'secondary');
  }

  // ── 8. Feature registry ─────────────────────────────────────────────────────
  function rFeatureRegistry(d) {
    if (!d.available) { unavailable('feature_registry', d.reason); return; }
    var b = bodyOf('feature_registry'); b.innerHTML = '';
    // Lineage diagram
    var lin = el('div', 'dp-lineage mb-3');
    d.features.forEach(function (f) {
      var srcs = (f.sources || []).map(function (s) { return '<span class="dp-lineage-src">' + esc(s) + '</span>'; }).join('<span class="dp-lineage-arrow">+</span>');
      lin.appendChild(el('div', 'dp-lineage-row',
        srcs + '<span class="dp-lineage-arrow"><i class="bi bi-arrow-right"></i></span>' +
        '<span class="dp-lineage-out">' + esc(f.feature) + '</span>' +
        '<span class="small text-muted ms-1">' + esc(f.formula) + '</span>'));
    });
    b.appendChild(el('div', 'small fw-semibold text-muted mb-1', 'Feature lineage'));
    b.appendChild(lin);
    var t = table(['Feature', 'Source(s)', 'Formula / rule', 'Purpose', 'Type', 'Training', 'Limitation'], []);
    var tb = t.querySelector('tbody');
    d.features.forEach(function (f) {
      tb.appendChild(el('tr', null,
        '<td><code>' + esc(f.feature) + '</code></td>' +
        '<td class="small">' + esc((f.sources || []).join(', ')) + '</td>' +
        '<td class="small">' + esc(f.formula) + '</td>' +
        '<td class="small text-muted">' + esc(f.purpose) + '</td>' +
        '<td class="small">' + esc(f.dtype) + '</td>' +
        '<td>' + (f.used_for_training ? '<span class="badge bg-success-subtle text-success border border-success">Yes</span>' : '<span class="badge bg-secondary-subtle text-secondary border border-secondary">No</span>') + '</td>' +
        '<td class="small text-muted">' + esc(f.limitation) + '</td>'));
    });
    b.appendChild(wrapTable(t));
    setBadge('feature_registry', d.features.length + ' features', 'success');
  }

  // ── 9. Selection ────────────────────────────────────────────────────────────
  function rSelection(d) {
    if (!d.available) { unavailable('selection', d.reason); return; }
    var b = bodyOf('selection'); b.innerHTML = '';
    // Feature-role doughnut
    b.appendChild(el('div', 'row g-3'));
    var top = el('div', 'row g-3 align-items-center');
    var chartCol = el('div', 'col-md-4'); chartCol.appendChild(chartBox('dpRoles'));
    var legendCol = el('div', 'col-md-8');
    legendCol.innerHTML = '<div class="small fw-semibold text-muted mb-1">Column roles</div>' +
      '<div class="d-flex flex-wrap gap-2">' +
      '<span class="badge bg-primary-subtle text-primary border border-primary">Included features: ' + d.included.length + '</span>' +
      '<span class="badge bg-danger-subtle text-danger border border-danger">Targets: ' + d.targets.length + '</span>' +
      '<span class="badge bg-secondary-subtle text-secondary border border-secondary">Excluded / metadata: ' + d.excluded.length + '</span></div>';
    top.appendChild(chartCol); top.appendChild(legendCol);
    b.appendChild(top);

    function group(title, arr, showAvail) {
      b.appendChild(el('div', 'small fw-semibold text-muted mt-3 mb-1', title));
      var headers = showAvail ? ['Column', 'Role', 'Source', 'Leakage risk', 'At prediction time']
                              : ['Column', 'Role / reason', 'Source', 'Leakage risk'];
      var t = table(headers, []);
      var tb = t.querySelector('tbody');
      arr.forEach(function (e) {
        var avail = e.available_at_prediction;
        var availCell = avail === true ? '<span class="badge bg-success-subtle text-success border border-success">Yes</span>'
          : avail === false ? '<span class="badge bg-secondary-subtle text-secondary border border-secondary">No</span>' : '—';
        var leak = e.leakage_risk || '—';
        var leakCls = /High/.test(leak) ? 'danger' : 'success';
        tb.appendChild(el('tr', null,
          '<td><code>' + esc(e.column) + '</code></td>' +
          '<td class="small">' + esc(e.reason || e.role) + '</td>' +
          '<td class="small text-muted">' + esc(e.source || '—') + '</td>' +
          '<td><span class="badge bg-' + leakCls + '-subtle text-' + leakCls + ' border border-' + leakCls + '">' + esc(leak) + '</span></td>' +
          (showAvail ? '<td>' + availCell + '</td>' : '')));
      });
      b.appendChild(wrapTable(t));
    }
    group('Included model features', d.included, true);
    group('Target variable(s)', d.targets, false);
    group('Excluded / metadata columns', d.excluded, false);
    b.appendChild(note(d.note));

    makeChart('dpRoles', {
      type: 'doughnut',
      data: { labels: ['Features', 'Targets', 'Excluded'],
        datasets: [{ data: [d.included.length, d.targets.length, d.excluded.length],
          backgroundColor: [BLUE, '#dc3545', GREY], borderColor: '#fff', borderWidth: 2 }] },
      options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { position: 'bottom' } } }
    });
    setBadge('selection', d.included.length + ' features', 'secondary');
  }

  // ── 10. Target ──────────────────────────────────────────────────────────────
  function rTarget(d) {
    if (!d.available) { unavailable('target', d.reason); return; }
    var b = bodyOf('target'); b.innerHTML = '';
    var pending = [];
    d.targets.forEach(function (t, i) {
      var card = el('div', 'mb-3');
      card.appendChild(el('div', 'd-flex align-items-center gap-2 mb-1',
        '<span class="badge bg-danger-subtle text-danger border border-danger"><i class="bi bi-bullseye me-1"></i>' + esc(t.name) + '</span>' +
        '<span class="badge bg-light text-dark border">' + esc(t.source_kind) + '</span>'));
      card.appendChild(el('div', 'small text-muted mb-2', esc(t.rule)));
      if (t.distribution && t.distribution.labels && t.distribution.labels.length) {
        var cid = 'dpTarget_' + i;
        card.appendChild(chartBox(cid));
        var isSev = /severity/i.test(t.name);
        pending.push({ cid: cid, isSev: isSev, dist: t.distribution });
      }
      b.appendChild(card);
    });
    b.appendChild(note(d.note));
    pending.forEach(function (p) {
      makeChart(p.cid, {
        type: 'bar',
        data: { labels: p.dist.labels, datasets: [{ data: p.dist.counts,
          backgroundColor: p.isSev ? p.dist.labels.map(function (l) { return SEV_COLOR[l] || GREEN; })
            : p.dist.labels.map(function (_, i) { return PALETTE[i % PALETTE.length]; }), borderRadius: 4 }] },
        options: Object.assign({}, GRID, { indexAxis: p.dist.labels.length > 5 ? 'y' : 'x', scales: { x: { beginAtZero: true }, y: { beginAtZero: true } } })
      });
    });
    setBadge('target', d.targets.length + ' target(s)', 'danger');
  }

  // ── 11. Encoding ────────────────────────────────────────────────────────────
  function rEncoding(d) {
    if (!d.available) { unavailable('encoding', d.reason); return; }
    var b = bodyOf('encoding'); b.innerHTML = '';
    var t = table(['Column', 'Strategy', 'Detail'], []);
    var tb = t.querySelector('tbody');
    d.encodings.forEach(function (e) {
      tb.appendChild(el('tr', null,
        '<td><code>' + esc(e.column) + '</code></td>' +
        '<td><span class="badge bg-info-subtle text-info border border-info">' + esc(e.strategy) + '</span></td>' +
        '<td class="small text-muted">' + esc(e.detail) + '</td>'));
    });
    b.appendChild(wrapTable(t));
    b.appendChild(el('div', 'alert alert-light border mt-3 mb-0',
      '<i class="bi bi-info-circle me-2 text-success"></i><strong>Scaling: not applied.</strong> ' + esc(d.scaling_note)));
    b.appendChild(el('div', 'small text-muted mt-2', '<i class="bi bi-dot"></i>One-hot encoding: ' + esc(d.onehot)));
    setBadge('encoding', 'no scaling', 'info');
  }

  // ── 12. Preview ─────────────────────────────────────────────────────────────
  function rPreview(d) {
    if (!d.available) { unavailable('preview', d.reason); return; }
    var b = bodyOf('preview'); b.innerHTML = '';
    if (d.empty) {
      b.appendChild(el('div', 'alert alert-light border mb-0 text-muted', '<i class="bi bi-inbox me-2"></i>No rows in the prepared file.'));
      return;
    }
    b.appendChild(el('div', 'small text-muted mb-2', 'Showing first ' + d.shown + ' of ' + fmt(d.total_rows) + ' rows (read-only).'));
    b.appendChild(el('div', 'd-flex flex-wrap gap-2 mb-2 small',
      '<span class="dp-role-badge dp-badge-feature">feature</span>' +
      '<span class="dp-role-badge dp-badge-target">target</span>' +
      '<span class="dp-role-badge dp-badge-engineered">engineered</span>' +
      '<span class="dp-role-badge dp-badge-metadata">metadata</span>' +
      '<span class="dp-role-badge dp-badge-base">base</span>'));
    var t = el('table', 'table table-sm table-bordered mb-0');
    var head = '<tr>' + d.columns.map(function (c) {
      return '<th class="small"><code>' + esc(c.name) + '</code><br><span class="dp-role-badge dp-badge-' + esc(c.badge) + '">' + esc(c.badge) + '</span></th>';
    }).join('') + '</tr>';
    t.appendChild(el('thead', 'table-light', head));
    var tb = el('tbody');
    d.rows.forEach(function (r) {
      tb.appendChild(el('tr', null, d.columns.map(function (c) {
        return '<td class="small">' + esc(r[c.name]) + '</td>';
      }).join('')));
    });
    t.appendChild(tb);
    b.appendChild(wrapTable(t, 'dp-preview-wrap'));
    setBadge('preview', fmt(d.total_rows) + ' rows', 'secondary');
  }

  // ── 13. Readiness ───────────────────────────────────────────────────────────
  function rReadiness(d) {
    var b = bodyOf('readiness'); b.innerHTML = '';
    var ICON = { Passed: 'bi-check-circle-fill text-success', Warning: 'bi-exclamation-triangle-fill text-warning',
                 Failed: 'bi-x-circle-fill text-danger', 'Not applicable': 'bi-dash-circle text-muted' };
    if (d.score_pct != null) {
      var scoreStyle = d.score_pct >= 85 ? 'success' : d.score_pct >= 60 ? 'warning' : 'danger';
      b.appendChild(el('div', 'mb-3',
        '<span class="badge bg-' + scoreStyle + ' fs-6">Readiness: ' + d.score_pct + '% (' + d.passed + '/' + d.scored + ' checks passed)</span>'));
    }
    var box = el('div', 'border rounded p-2');
    d.checks.forEach(function (c) {
      box.appendChild(el('div', 'dp-check',
        '<span class="dp-check-icon"><i class="bi ' + (ICON[c.status] || 'bi-dot') + '"></i></span>' +
        '<span><strong>' + esc(c.name) + '</strong> <span class="badge bg-light text-muted ms-1">' + esc(c.status) + '</span>' +
        '<div class="small text-muted">' + esc(c.detail) + '</div></span>'));
    });
    b.appendChild(box);
    b.appendChild(note(d.note));
    var failed = d.checks.filter(function (c) { return c.status === 'Failed'; }).length;
    setBadge('readiness', failed ? failed + ' failed' : (d.score_pct != null ? d.score_pct + '%' : 'ok'), failed ? 'danger' : 'success');
  }

  // ── 14. Warnings ────────────────────────────────────────────────────────────
  function rWarnings(d) {
    var b = bodyOf('warnings'); b.innerHTML = '';
    if (!d.items.length) {
      b.appendChild(el('div', 'alert alert-success mb-0', '<i class="bi bi-check-circle me-2"></i>No preparation warnings.'));
    }
    d.items.forEach(function (it) {
      var cls = it.severity === 'warning' ? 'eda-limitation' : 'eda-insight';
      var icon = it.severity === 'warning' ? 'bi-exclamation-triangle text-warning' : 'bi-info-circle text-success';
      b.appendChild(el('div', 'p-3 mb-2 rounded ' + cls,
        '<div><i class="bi ' + icon + ' me-2"></i><strong>' + esc(it.title) + '</strong></div>' +
        '<div class="small text-muted mt-1">' + esc(it.detail) + '</div>'));
    });
    b.appendChild(note(d.note));
    setBadge('warnings', d.items.length + ' item(s)', 'warning');
  }

  // ── 15. Lineage ─────────────────────────────────────────────────────────────
  function rLineage(d) {
    var b = bodyOf('lineage'); b.innerHTML = '';
    var rows = [
      ['Raw identity', '<code>' + esc(d.raw_identity) + '</code>'],
      ['Raw fingerprint', '<code>' + esc(d.raw_fingerprint || '—') + '</code>'],
      ['Prepared identity', '<code>' + esc(d.prepared_identity) + '</code>'],
      ['Prepared fingerprint', '<code>' + esc(d.prepared_fingerprint || '—') + '</code>'],
      ['Preparation timestamp', esc(d.preparation_timestamp)],
      ['Preparation status', esc(d.preparation_status)],
      ['Preparation module', '<code>' + esc(d.preparation_module) + '</code>'],
      ['Feature-engineering module', '<code>' + esc(d.feature_engineering_module) + '</code>'],
      ['Associated model version', d.model_version ? '<code>' + esc(d.model_version) + '</code>' : '<span class="text-muted">none recorded</span>'],
      ['Model stored fingerprint', d.model_stored_fingerprint ? '<code>' + esc(d.model_stored_fingerprint) + '</code>' : '—'],
      ['Retrain required', d.retrain_required === true ? '<span class="text-warning">Yes</span>' : d.retrain_required === false ? '<span class="text-success">No</span>' : '—'],
    ];
    var t = el('table', 'table table-sm mb-0');
    var tb = el('tbody');
    rows.forEach(function (r) { tb.appendChild(el('tr', null, '<th class="w-25">' + r[0] + '</th><td>' + r[1] + '</td>')); });
    t.appendChild(tb);
    b.appendChild(wrapTable(t));
    if (d.upstream) {
      b.appendChild(el('div', 'small fw-semibold text-muted mt-3 mb-1', esc(d.upstream.label)));
      var chain = el('div', 'dp-chain');
      d.upstream.chain.forEach(function (node, i) {
        if (i) { chain.appendChild(el('span', 'dp-lineage-arrow', '<i class="bi bi-arrow-right"></i>')); }
        chain.appendChild(el('span', 'dp-chain-node', '<code>' + esc(node) + '</code>'));
      });
      b.appendChild(chain);
      b.appendChild(el('div', 'small text-muted mt-1', esc(d.upstream.note)));
    }
    b.appendChild(note(d.note));
    setBadge('lineage', d.retrain_required ? 'retrain required' : 'traced', d.retrain_required ? 'warning' : 'secondary');
  }

  // ── 16. Summary ─────────────────────────────────────────────────────────────
  function rSummary(d) {
    var b = bodyOf('summary'); b.innerHTML = '';
    var rows = [
      ['What was prepared', esc(d.what_prepared)],
      ['Major transformations', esc(d.major_transforms)],
      ['Features produced', (d.features_produced || []).map(function (f) { return '<code>' + esc(f) + '</code>'; }).join(' ')],
      ['Target', esc(d.target)],
      ['Ready for training?', '<span class="badge bg-' + (STATUS_STYLE[d.ready] || 'secondary') + '">' + esc(d.ready) + '</span>'],
      ['Top limitations', (d.top_limitations || []).length ? (d.top_limitations || []).map(function (l) { return esc(l); }).join(' · ') : '—'],
    ];
    var t = el('table', 'table table-sm mb-0');
    var tb = el('tbody');
    rows.forEach(function (r) { tb.appendChild(el('tr', null, '<th class="w-25">' + r[0] + '</th><td>' + r[1] + '</td>')); });
    t.appendChild(tb);
    b.appendChild(wrapTable(t));
    b.appendChild(note('Generated from the computed facts above — not hardcoded.'));
    setBadge('summary', 'defence-ready', 'success');
  }

  // ── Orchestration ───────────────────────────────────────────────────────────
  var RENDERERS = {
    overview: rOverview, pipeline: rPipeline, raw_prepared: rRawPrepared, cleaning: rCleaning,
    missing: rMissing, duplicates: rDuplicates, dtypes: rDtypes, feature_registry: rFeatureRegistry,
    selection: rSelection, target: rTarget, encoding: rEncoding, preview: rPreview,
    readiness: rReadiness, warnings: rWarnings, lineage: rLineage, summary: rSummary
  };

  function render(payload) {
    destroyAll();
    document.querySelectorAll('.eda-section').forEach(function (s) { showSection(s.dataset.section); });
    var s = payload.sections || {};
    Object.keys(RENDERERS).forEach(function (key) {
      var data = s[key];
      if (!data) { unavailable(key); return; }
      try { RENDERERS[key](data); }
      catch (e) {
        var b = bodyOf(key);
        if (b) { b.innerHTML = '<div class="text-danger small">Could not render this section.</div>'; }
        if (window.console) { console.error('Data-preparation section "' + key + '" failed:', e); }
      }
    });
  }

  var loading = document.getElementById('prepLoading');
  var errBox = document.getElementById('prepError');
  var sections = document.getElementById('prepSections');

  function load(url) {
    loading.classList.remove('d-none');
    errBox.classList.add('d-none');
    sections.classList.add('d-none');
    fetch(url, { headers: { 'X-Requested-With': 'XMLHttpRequest' } })
      .then(function (r) { if (!r.ok) { throw new Error('HTTP ' + r.status); } return r.json(); })
      .then(function (payload) {
        if (!payload.exists) { throw new Error(payload.error || 'Dataset not found.'); }
        // Reveal the container BEFORE rendering so Chart.js measures canvases at real size.
        loading.classList.add('d-none');
        sections.classList.remove('d-none');
        render(payload);
      })
      .catch(function (e) {
        loading.classList.add('d-none');
        errBox.textContent = 'Could not load preparation analysis: ' + e.message;
        errBox.classList.remove('d-none');
      });
  }

  var buttons = Array.prototype.slice.call(document.querySelectorAll('#prepSwitch [data-prep-key]'));
  buttons.forEach(function (btn) {
    btn.addEventListener('click', function () {
      buttons.forEach(function (x) { x.classList.remove('active'); });
      btn.classList.add('active');
      load(btn.getAttribute('data-prep-url'));
    });
  });

  document.querySelectorAll('.eda-jumpnav a[href^="#"]').forEach(function (a) {
    a.addEventListener('click', function (ev) {
      var target = document.querySelector(a.getAttribute('href'));
      if (target) { ev.preventDefault(); target.scrollIntoView({ behavior: 'smooth', block: 'start' }); }
    });
  });

  if (buttons.length) { load(buttons[0].getAttribute('data-prep-url')); }
})();
