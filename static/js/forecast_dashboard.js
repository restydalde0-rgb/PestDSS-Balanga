/* ============================================================================
 * forecast_dashboard.js — client renderer for Forecast Model Management.
 *
 * Fetches the read-only JSON produced by app/forecast_sections.py
 * (GET /admin/forecast/<track>/data) and draws the fifteen sections, plus the
 * live run console driven by GET /admin/forecast/status.
 *
 * Pure presentation: every number comes from the backend. All mutations go
 * through the hidden POST forms in admin_forecast.html so they inherit the
 * project-wide CSRF token — this file never POSTs directly.
 * ========================================================================== */
(function () {
  'use strict';

  var root = document.getElementById('fmRoot');
  if (!root) { return; }

  var STATUS_URL = root.getAttribute('data-fm-status-url');
  var ARTIFACT_BASE = root.getAttribute('data-fm-artifact-base');
  var EXPORT_BASE = root.getAttribute('data-fm-export-base');

  var GREEN = '#198754', BLUE = '#0d6efd', ORANGE = '#fd7e14', RED = '#dc3545';
  var PALETTE = [GREEN, BLUE, ORANGE, RED, '#6610f2', '#0dcaf0'];

  var charts = {};
  var currentTrack = null;
  var currentData = null;
  var pollTimer = null;
  var renderedLines = 0;
  var CFG = readJSON('fm-config-data') || {};
  var INIT = readJSON('fm-init-data') || {};

  function readJSON(id) {
    var n = document.getElementById(id);
    if (!n) { return null; }
    try { return JSON.parse(n.textContent); } catch (e) { return null; }
  }

  /* ── DOM helpers (mirrors model_understanding_dashboard.js) ─────────────── */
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
  function pct(v, dp) {
    if (v === null || v === undefined) { return '—'; }
    return (v * 100).toFixed(dp === undefined ? 1 : dp) + '%';
  }
  function sectionEl(a) { return document.querySelector('.eda-section[data-section="' + a + '"]'); }
  function bodyOf(a) {
    var s = sectionEl(a);
    return s ? s.querySelector('[data-section-body]') : null;
  }
  function setBadge(a, text, kind) {
    var s = sectionEl(a); if (!s) { return; }
    var b = s.querySelector('[data-section-badge]'); if (!b) { return; }
    if (!text) { b.classList.add('d-none'); return; }
    b.className = 'badge ms-2 bg-' + (kind || 'light') +
      (kind ? '-subtle text-' + kind + ' border border-' + kind : ' text-muted');
    b.textContent = text; b.classList.remove('d-none');
  }
  function unavailable(a, reason) {
    var body = bodyOf(a);
    if (body) {
      body.innerHTML = '<div class="alert alert-light border mb-0 text-muted">' +
        '<i class="bi bi-slash-circle me-2"></i>' +
        esc(reason || 'Not available for this track.') + '</div>';
    }
    setBadge(a, 'N/A', 'secondary');
  }
  function note(text) {
    return el('p', 'eda-note mt-2 mb-0',
      '<i class="bi bi-info-circle me-1"></i>' + esc(text));
  }
  function tile(lbl, val, icon, cls) {
    return el('div', 'eda-tile',
      '<div class="eda-tile-lbl"><i class="bi ' + icon + ' me-1"></i>' + esc(lbl) + '</div>' +
      '<div class="eda-tile-val ' + (cls || '') + '">' + val + '</div>');
  }
  function tileRow() { return el('div', 'eda-tiles'); }
  function table(headers, aligns) {
    var t = el('table', 'table table-sm align-middle mb-0');
    t.appendChild(el('thead', 'table-light', '<tr>' + headers.map(function (h, i) {
      return '<th class="' + (aligns && aligns[i] === 'r' ? 'text-end' : '') + '">' + h + '</th>';
    }).join('') + '</tr>'));
    t.appendChild(el('tbody'));
    return t;
  }
  function wrapTable(t) { var w = el('div', 'table-responsive'); w.appendChild(t); return w; }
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
  function checkList(checks) {
    var ul = el('ul', 'fm-checks list-unstyled mb-0');
    (checks || []).forEach(function (c) {
      var icon = c.ok ? 'bi-check-circle-fill text-success'
                      : 'bi-x-circle-fill text-danger';
      ul.appendChild(el('li', 'fm-check',
        '<i class="bi ' + icon + ' me-2"></i><strong>' + esc(c.label) +
        '</strong><div class="text-muted small ms-4">' + esc(c.detail) + '</div>'));
    });
    return ul;
  }
  function warnList(items, getter) {
    var ul = el('ul', 'mb-0 small');
    (items || []).forEach(function (w) {
      ul.appendChild(el('li', null, esc(getter ? getter(w) : w)));
    });
    return ul;
  }

  /* ── Mutation helpers — always via the CSRF-bearing hidden forms ────────── */
  function submitValidate(track) {
    var f = document.getElementById('fmValidateForm');
    f.action = '/admin/forecast/' + encodeURIComponent(track) + '/validate';
    document.getElementById('fmValidateComposition').value =
      (document.getElementById('fmComposition') || {}).value || 'all';
    f.submit();
  }
  function submitRun(track) {
    var f = document.getElementById('fmRunForm');
    f.action = '/admin/forecast/' + encodeURIComponent(track) + '/run';
    function val(inputId, hiddenId) {
      var i = document.getElementById(inputId);
      document.getElementById(hiddenId).value = i ? i.value : '';
    }
    document.getElementById('fmRunComposition').value =
      (document.getElementById('fmComposition') || {}).value || 'all';
    val('fmCfgMinTrain', 'fmRunMinTrain');
    val('fmCfgHorizon', 'fmRunHorizon');
    val('fmCfgStep', 'fmRunStep');
    val('fmCfgMaxFolds', 'fmRunMaxFolds');
    val('fmCfgMinFolds', 'fmRunMinFolds');
    val('fmCfgForecastHorizon', 'fmRunForecastHorizon');
    f.submit();
  }
  function submitAction(path, vid, track, note) {
    var f = document.getElementById('fmActionForm');
    f.action = '/admin/forecast/version/' + encodeURIComponent(vid) + '/' + path;
    document.getElementById('fmActionTrack').value = track || '';
    document.getElementById('fmActionNote').value = note || '';
    f.submit();
  }
  function artifactUrl(vid, name) {
    return ARTIFACT_BASE.replace('__ID__', encodeURIComponent(vid))
                        .replace('__NAME__', encodeURIComponent(name));
  }
  function exportUrl(track, kind) {
    return EXPORT_BASE.replace('__TRACK__', encodeURIComponent(track))
                      .replace('__KIND__', encodeURIComponent(kind));
  }
  function downloadLink(href, label, icon) {
    var a = el('a', 'btn btn-sm btn-outline-secondary',
      '<i class="bi ' + (icon || 'bi-download') + ' me-1"></i>' + esc(label));
    a.href = href; a.setAttribute('download', '');
    return a;
  }

  /* ── Section renderers ─────────────────────────────────────────────────── */

  function rDataset(d) {
    var b = bodyOf('dataset'); b.innerHTML = '';
    var t = tileRow();
    t.appendChild(tile('Forecast state', esc(d.state), 'bi-flag',
      'text-' + (d.state_tone || 'secondary')));
    t.appendChild(tile('Dataset', esc(d.dataset_file || '—'), 'bi-file-earmark-spreadsheet'));
    t.appendChild(tile('Records', fmt(d.dataset_rows), 'bi-list-ol'));
    t.appendChild(tile('Dataset fingerprint', '<code class="small">' +
      esc(d.dataset_fingerprint || '—') + '</code>', 'bi-fingerprint'));
    b.appendChild(t);
    b.appendChild(el('p', 'mt-3 mb-1', '<strong>Scope:</strong> ' + esc(d.scope)));
    b.appendChild(el('p', 'mb-1', '<strong>Target:</strong> ' + esc(d.target)));
    b.appendChild(el('div', 'alert alert-light border small mt-2 mb-0',
      '<i class="bi bi-info-circle me-2"></i>' + esc(d.target_note)));
    if (d.fingerprint_match === false) {
      b.appendChild(el('div', 'alert alert-warning small mt-2 mb-0',
        '<i class="bi bi-exclamation-triangle me-2"></i><strong>Dataset updated — ' +
        'forecast revalidation required.</strong> Historical charts use the latest ' +
        'dataset. The statistical projection currently shown to users was generated ' +
        'using the previous approved forecast version.'));
    }
    b.appendChild(el('div', 'next-action mt-3 mb-0',
      '<i class="bi bi-arrow-right-circle na-icon"></i><div><strong>What to do next:</strong> ' +
      esc(d.next_action) + '</div>'));
    var na = document.getElementById('fmNextAction');
    if (na) { na.textContent = d.next_action; }
    setBadge('dataset', d.state, d.state_tone);
  }

  function rSeries(d) {
    var b = bodyOf('series'); b.innerHTML = '';
    if (!d.available) { return unavailable('series', d.reason); }
    var f = d.facts;
    var t = tileRow();
    t.appendChild(tile('Monthly periods', fmt(f.n_months), 'bi-calendar3'));
    t.appendChild(tile('Active months', fmt(f.n_active_months), 'bi-calendar-check'));
    t.appendChild(tile('Zero-filled months', fmt(f.n_zero_months), 'bi-calendar-x',
      f.n_zero_months > 0 ? 'text-warning' : ''));
    t.appendChild(tile('Records used', fmt(f.total_records), 'bi-list-ol'));
    t.appendChild(tile('Coverage', esc(f.coverage_label), 'bi-arrows-expand'));
    b.appendChild(t);
    b.appendChild(el('p', 'text-muted small mt-3 mb-2', esc(d.method)));
    b.appendChild(el('div', 'alert alert-light border small mb-3',
      '<i class="bi bi-exclamation-circle me-2"></i>' + esc(d.zero_note)));
    b.appendChild(chartBox('fmSeriesChart'));
    b.appendChild(note('Series fingerprint: ' + (d.series_fingerprint || '—') +
      ' · saved as ' + d.artifact));
    makeChart('fmSeriesChart', {
      type: 'line',
      data: {
        labels: d.series.map(function (p) { return p.month; }),
        datasets: [{
          label: 'Recorded observations / month',
          data: d.series.map(function (p) { return p.value; }),
          borderColor: GREEN, backgroundColor: 'rgba(25,135,84,.12)',
          fill: true, tension: .25, pointRadius: 0, borderWidth: 2
        }]
      },
      options: {
        responsive: true, maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: { y: { beginAtZero: true, title: { display: true, text: 'Records / month' } } }
      }
    });
    setBadge('series', f.n_months + ' months', 'secondary');
  }

  function rReadiness(d) {
    var b = bodyOf('readiness'); b.innerHTML = '';
    if (!d.available) { return unavailable('readiness', d.reason); }
    var tone = d.status === 'Ready for Backtesting' ? 'success'
             : d.status === 'Ready with Warnings' ? 'warning' : 'danger';
    b.appendChild(el('div', 'alert alert-' + tone + ' mb-3',
      '<strong>' + esc(d.status) + '</strong><div class="small mt-1">' +
      esc(d.reason) + '</div>'));

    var f = d.facts;
    var t = tileRow();
    t.appendChild(tile('Historical coverage', esc(f.coverage_label), 'bi-calendar-range'));
    t.appendChild(tile('Monthly periods', fmt(f.n_months), 'bi-calendar3'));
    t.appendChild(tile('Active months', fmt(f.n_active_months), 'bi-calendar-check'));
    t.appendChild(tile('Records used', fmt(f.total_records), 'bi-list-ol'));
    t.appendChild(tile('Blocking checks', d.checks_passed + ' / ' + d.checks_total,
      'bi-clipboard-check'));
    t.appendChild(tile('Field validation', esc(d.field_validation), 'bi-patch-question',
      'text-muted'));
    b.appendChild(t);

    b.appendChild(el('h6', 'fw-bold mt-4 mb-2', 'Checks'));
    b.appendChild(checkList(d.checks));

    b.appendChild(el('h6', 'fw-bold mt-4 mb-2', 'Warnings'));
    if ((d.warnings || []).length) {
      var wrap = el('div', 'alert alert-warning mb-0');
      wrap.appendChild(warnList(d.warnings, function (w) { return w.text; }));
      b.appendChild(wrap);
    } else {
      b.appendChild(el('p', 'text-muted small mb-0', 'None.'));
    }

    /* Composition selector + stage-1/2 buttons live here, where the decision
       is actually made. */
    var actions = el('div', 'd-flex flex-wrap align-items-end gap-2 mt-4');
    var sel = el('div', null,
      '<label class="form-label small mb-1" for="fmComposition">Data composition</label>' +
      '<select class="form-select form-select-sm" id="fmComposition"></select>');
    actions.appendChild(sel);
    var bValidate = el('button', 'btn btn-sm btn-outline-success',
      '<i class="bi bi-clipboard-check me-1"></i>Validate Forecast Dataset');
    bValidate.type = 'button';
    bValidate.addEventListener('click', function () { submitValidate(currentTrack); });
    actions.appendChild(bValidate);
    var bRun = el('button', 'btn btn-sm btn-success',
      '<i class="bi bi-play-circle me-1"></i>Fit &amp; Backtest Candidates');
    bRun.type = 'button';
    bRun.disabled = !d.can_backtest;
    bRun.title = d.can_backtest ? '' : 'Readiness must pass before backtesting.';
    bRun.addEventListener('click', function () { submitRun(currentTrack); });
    actions.appendChild(bRun);
    actions.appendChild(downloadLink(exportUrl(currentTrack, 'readiness'),
      'Readiness Report', 'bi-file-earmark-text'));
    b.appendChild(actions);

    var s = sel.querySelector('#fmComposition');
    (CFG.compositions || [['all', 'All project observations']]).forEach(function (c) {
      var o = el('option', null, esc(c[1])); o.value = c[0]; s.appendChild(o);
    });
    setBadge('readiness', d.status, tone);
  }

  function rComposition(d) {
    var b = bodyOf('composition'); b.innerHTML = '';
    if (!d.available) { return unavailable('composition', d.reason); }
    var t = tileRow();
    t.appendChild(tile('Real field anchors', fmt(d.n_real), 'bi-award'));
    t.appendChild(tile('Generated observations', fmt(d.n_synth), 'bi-cpu'));
    t.appendChild(tile('Total records', fmt(d.n_total), 'bi-list-ol'));
    t.appendChild(tile('Real share', d.real_pct + '%', 'bi-percent',
      d.real_pct < 5 ? 'text-warning' : ''));
    b.appendChild(t);

    var tb = table(['Composition view', 'Monthly periods', 'Active months',
                    'Records', 'Coverage', 'Forecastable'], ['l', 'r', 'r', 'r', 'l', 'l']);
    var body = tb.querySelector('tbody');
    (d.views || []).forEach(function (v) {
      var tr = el('tr');
      tr.innerHTML =
        '<td>' + esc(v.label) + '</td>' +
        '<td class="text-end">' + fmt(v.n_months) + '</td>' +
        '<td class="text-end">' + fmt(v.n_active_months) + '</td>' +
        '<td class="text-end">' + fmt(v.total_records) + '</td>' +
        '<td class="small">' + esc(v.coverage) + '</td>' +
        '<td>' + (v.forecastable
          ? '<span class="badge bg-success-subtle text-success border border-success">Yes</span>'
          : '<span class="badge bg-secondary-subtle text-secondary border border-secondary">No</span>' +
            '<div class="text-muted small mt-1">' + esc(v.note || '') + '</div>') + '</td>';
      body.appendChild(tr);
    });
    b.appendChild(el('h6', 'fw-bold mt-4 mb-2', 'Composition views'));
    b.appendChild(wrapTable(tb));
    b.appendChild(note(d.note));
    setBadge('composition', d.n_real + ' real / ' + d.n_total, 'secondary');
  }

  function rCandidates(d) {
    var b = bodyOf('candidates'); b.innerHTML = '';
    if (!d.available) { return unavailable('candidates', d.reason); }
    var tb = table(['Method', 'Family', 'Complexity', 'Intervals', 'Min months', 'Role'],
                   ['l', 'l', 'r', 'l', 'r', 'l']);
    var body = tb.querySelector('tbody');
    (d.candidates || []).forEach(function (c) {
      var tr = el('tr');
      tr.innerHTML =
        '<td><strong>' + esc(c.label) + '</strong>' +
        '<div class="text-muted small">' + esc(c.description) + '</div></td>' +
        '<td class="small">' + esc(c.family) + '</td>' +
        '<td class="text-end">' + c.complexity + '</td>' +
        '<td>' + (c.supports_intervals ? '80% + 95%' : '—') + '</td>' +
        '<td class="text-end">' + c.min_months + '</td>' +
        '<td>' + (c.is_baseline
          ? '<span class="badge bg-primary-subtle text-primary border border-primary">MASE baseline</span>'
          : '<span class="text-muted small">candidate</span>') + '</td>';
      body.appendChild(tr);
    });
    b.appendChild(wrapTable(tb));
    b.appendChild(note(d.extensible_note));
    setBadge('candidates', (d.candidates || []).length + ' methods', 'secondary');
  }

  function rBacktestCfg(d) {
    var b = bodyOf('backtest_cfg'); b.innerHTML = '';
    if (!d.available) { return unavailable('backtest_cfg', d.reason); }
    b.appendChild(el('p', 'text-muted small mb-3', esc(d.scheme_note)));

    var grid = el('div', 'row g-2 mb-3');
    [['fmCfgMinTrain', 'min_train', 'Minimum training window (months)'],
     ['fmCfgHorizon', 'horizon', 'Validation horizon (months)'],
     ['fmCfgStep', 'step', 'Step size (months)'],
     ['fmCfgMaxFolds', 'max_folds', 'Maximum folds'],
     ['fmCfgMinFolds', 'min_folds', 'Minimum folds']].forEach(function (row) {
      var bounds = (d.bounds || {})[row[1]] || {};
      var col = el('div', 'col-6 col-lg-4');
      col.innerHTML =
        '<label class="form-label small mb-1" for="' + row[0] + '">' + esc(row[2]) + '</label>' +
        '<input type="number" class="form-control form-control-sm" id="' + row[0] + '"' +
        ' value="' + ((d.defaults || {})[row[1]] || '') + '"' +
        ' min="' + (bounds.min || '') + '" max="' + (bounds.max || '') + '" />' +
        '<div class="form-text small">Allowed ' + bounds.min + '–' + bounds.max + '</div>';
      grid.appendChild(col);
    });
    var hcol = el('div', 'col-6 col-lg-4');
    hcol.innerHTML = '<label class="form-label small mb-1" for="fmCfgForecastHorizon">' +
      'Forecast horizon (months)</label>' +
      '<select class="form-select form-select-sm" id="fmCfgForecastHorizon"></select>' +
      '<div class="form-text small">Uncertainty increases with the horizon.</div>';
    grid.appendChild(hcol);
    b.appendChild(grid);
    var hsel = hcol.querySelector('#fmCfgForecastHorizon');
    (CFG.horizons || [12, 24, 36, 60]).forEach(function (h) {
      var o = el('option', null, h + ' months' +
        (h === 12 ? ' (default)' : h === 60 ? ' (research demonstration only)' : ''));
      o.value = h; if (h === 60) { o.selected = true; }
      hsel.appendChild(o);
    });

    b.appendChild(el('div', 'alert alert-light border small',
      '<i class="bi bi-shield-check me-2"></i>' + esc(d.validation_note)));

    if (d.preview && d.preview.feasible) {
      var p = d.preview;
      var t = tileRow();
      t.appendChild(tile('Folds', fmt(p.n_folds) + (p.capped ? ' of ' + p.n_folds_possible : ''),
        'bi-layers'));
      t.appendChild(tile('Validation horizon', p.horizon + ' months', 'bi-arrow-right'));
      t.appendChild(tile('Min training window', p.min_train + ' months', 'bi-rulers'));
      t.appendChild(tile('Design tier', esc(p.tier), 'bi-diagram-2'));
      b.appendChild(el('h6', 'fw-bold mt-3 mb-2', 'Design preview for the current dataset'));
      b.appendChild(t);
      b.appendChild(note(p.note));
      var ft = table(['Fold', 'Train', 'Validate'], ['r', 'l', 'l']);
      var fb = ft.querySelector('tbody');
      (p.folds || []).forEach(function (f) {
        fb.appendChild(el('tr', null,
          '<td class="text-end">' + f.fold + '</td>' +
          '<td class="small">months 1–' + f.train_months + '</td>' +
          '<td class="small">months ' + (f.valid_start + 1) + '–' + f.valid_end + '</td>'));
      });
      b.appendChild(wrapTable(ft));
    } else if (d.preview) {
      b.appendChild(el('div', 'alert alert-warning small mb-0', esc(d.preview.reason)));
    }
    setBadge('backtest_cfg', 'Advanced', 'secondary');
  }

  function rConsole(d) {
    var b = bodyOf('console'); b.innerHTML = '';
    if (!d.available) { return unavailable('console', d.reason); }
    var wrap = el('div');
    wrap.innerHTML =
      '<div class="d-flex align-items-center gap-2 mb-2">' +
      '  <span class="badge bg-secondary" id="fmRcStatus">Idle</span>' +
      '  <span class="text-muted small" id="fmRcMeta"></span>' +
      '  <span class="ms-auto text-muted small" id="fmRcTimer"></span>' +
      '</div>' +
      '<pre class="ml-console" id="fmRcLog" aria-live="polite"></pre>';
    b.appendChild(wrap);
    if (d.last_result) {
      var lr = d.last_result;
      var tone = lr.status === 'Success' ? 'success' : 'danger';
      b.appendChild(el('div', 'alert alert-' + tone + ' small mt-2 mb-0',
        '<strong>Last run: ' + esc(lr.status) + '</strong> (' + esc(lr.label) + ')' +
        '<div class="mt-1">' + esc(lr.detail || '') + '</div>' +
        '<div class="text-muted mt-1">Finished ' + esc(lr.finished_at || '—') +
        (lr.elapsed_seconds ? ' · ' + lr.elapsed_seconds + 's' : '') + '</div>'));
    }
    b.appendChild(note(d.note));
    renderedLines = 0;
    setBadge('console', d.running ? 'Running' : 'Idle', d.running ? 'info' : 'secondary');
  }

  function rLastNotProduced(d) {
    var a = 'last_not_produced';
    var b = bodyOf(a); b.innerHTML = '';
    if (!d.available) { return unavailable(a, d.reason); }
    if (!d.run) {
      b.appendChild(el('div', 'alert alert-light border small mb-0',
        '<i class="bi bi-check-circle me-2"></i>' + esc(d.note)));
      setBadge(a, 'None', 'secondary');
      return;
    }
    var r = d.run;
    var html = '<strong>' + esc(r.outcome_label) + '</strong> — ' + esc(r.stage_text) +
      '<div class="mt-2">' + esc(r.reason || '') + '</div>';
    var items = [];
    (r.failed_checks || []).forEach(function (c) {
      items.push('<li><strong>' + esc(c.label) + ':</strong> ' + esc(c.detail) + '</li>');
    });
    (r.excluded || []).forEach(function (x) {
      items.push('<li><strong>' + esc(x.label || x.key) + ':</strong> ' + esc(x.reason) + '</li>');
    });
    (r.problems || []).forEach(function (p) { items.push('<li>' + esc(p) + '</li>'); });
    if (items.length) { html += '<ul class="mb-0 mt-2">' + items.join('') + '</ul>'; }
    html += '<div class="text-muted mt-2">' + esc(r.run_label || '') +
      ' · finished ' + esc(r.finished_at || '—') +
      (r.started_by ? ' · started by ' + esc(r.started_by) : '') +
      (r.trigger ? ' · ' + esc(r.trigger) : '') +
      (r.exit_code !== null && r.exit_code !== undefined ? ' · exit code ' + esc(r.exit_code) : '') +
      '</div>';
    b.appendChild(el('div', 'alert alert-' + r.tone + ' small mb-2', html));
    if (d.later_success) {
      b.appendChild(el('div', 'alert alert-light border small mb-2',
        '<i class="bi bi-info-circle me-2"></i>A later run (' +
        esc(d.later_success.run_label) + ', finished ' +
        esc(d.later_success.finished_at) + ') did produce a forecast.'));
    }
    b.appendChild(note(d.note));
    setBadge(a, r.outcome_label, r.tone);
  }

  function rComparison(d) {
    var b = bodyOf('comparison'); b.innerHTML = '';
    if (!d.available) { return unavailable('comparison', d.reason); }
    if (d.primary_metric_explanation) {
      b.appendChild(el('div', 'alert alert-light border small mb-3',
        '<i class="bi bi-info-circle me-2"></i><strong>' + esc(d.primary_metric) +
        '.</strong> ' + esc(d.primary_metric_explanation)));
    }
    var tb = table(['Method', 'MASE', 'sMAPE', 'MAE', 'RMSE', '80% cov', '95% cov',
                    'Valid folds', 'Failed'],
                   ['l', 'r', 'r', 'r', 'r', 'r', 'r', 'r', 'r']);
    var body = tb.querySelector('tbody');
    (d.rows || []).forEach(function (r, i) {
      var tr = el('tr', i === 0 ? 'table-success' : '');
      var beats = r.mase !== null && r.mase !== undefined && r.mase < 1.0;
      tr.innerHTML =
        '<td><strong>' + esc(r.label) + '</strong>' + (i === 0
          ? ' <span class="badge bg-success">Recommended</span>' : '') + '</td>' +
        '<td class="text-end ' + (beats ? 'text-success fw-semibold' : 'text-danger') + '">' +
          fmt(r.mase) + '</td>' +
        '<td class="text-end">' + (r.smape === null || r.smape === undefined
          ? '—' : r.smape.toFixed(1) + '%') + '</td>' +
        '<td class="text-end">' + fmt(r.mae) + '</td>' +
        '<td class="text-end">' + fmt(r.rmse) + '</td>' +
        '<td class="text-end">' + pct(r.coverage80) + '</td>' +
        '<td class="text-end">' + pct(r.coverage95) + '</td>' +
        '<td class="text-end">' + fmt(r.valid_folds) + '</td>' +
        '<td class="text-end ' + (r.failed_folds ? 'text-danger' : '') + '">' +
          fmt(r.failed_folds) + '</td>';
      body.appendChild(tr);
    });
    b.appendChild(wrapTable(tb));
    b.appendChild(chartBox('fmMaseChart'));

    if ((d.excluded || []).length) {
      b.appendChild(el('h6', 'fw-bold mt-3 mb-2', 'Excluded from ranking'));
      var ul = el('ul', 'small mb-0');
      d.excluded.forEach(function (e) {
        ul.appendChild(el('li', null, '<strong>' + esc(e.label) + '</strong> — ' + esc(e.reason)));
      });
      b.appendChild(ul);
    }
    var acts = el('div', 'd-flex flex-wrap gap-2 mt-3');
    acts.appendChild(downloadLink(exportUrl(currentTrack, 'comparison'),
      'Candidate Comparison (CSV)', 'bi-filetype-csv'));
    acts.appendChild(downloadLink(exportUrl(currentTrack, 'backtest'),
      'Backtest Report', 'bi-file-earmark-text'));
    b.appendChild(acts);

    var rows = (d.rows || []).filter(function (r) {
      return r.mase !== null && r.mase !== undefined;
    });
    makeChart('fmMaseChart', {
      type: 'bar',
      data: {
        labels: rows.map(function (r) { return r.label; }),
        datasets: [{
          label: 'MASE (lower is better)',
          data: rows.map(function (r) { return r.mase; }),
          backgroundColor: rows.map(function (r) {
            return r.mase < 1.0 ? GREEN : RED;
          })
        }]
      },
      options: {
        indexAxis: 'y', responsive: true, maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              afterLabel: function (ctx) {
                return ctx.parsed.x < 1.0
                  ? 'Beats the Seasonal Naive baseline'
                  : 'Does NOT beat the Seasonal Naive baseline';
              }
            }
          }
        },
        scales: { x: { beginAtZero: true, title: { display: true, text: 'MASE (1.0 = Seasonal Naive)' } } }
      }
    });
    setBadge('comparison', (d.rows || []).length + ' candidates', 'secondary');
  }

  function rDiagnostics(d) {
    var b = bodyOf('diagnostics'); b.innerHTML = '';
    if (!d.available) { return unavailable('diagnostics', d.reason); }
    var diag = d.diagnostics || {};
    var tb = table(['Diagnostic', 'Value'], ['l', 'l']);
    var body = tb.querySelector('tbody');
    Object.keys(diag).forEach(function (k) {
      if (k === 'aic_note' || k === 'residuals' || k === 'validation_periods') { return; }
      var v = diag[k];
      if (v && typeof v === 'object') { v = JSON.stringify(v); }
      body.appendChild(el('tr', null,
        '<td class="small">' + esc(k.replace(/_/g, ' ')) + '</td>' +
        '<td class="small">' + esc(v) + '</td>'));
    });
    b.appendChild(wrapTable(tb));

    var res = diag.residuals || {};
    if (Object.keys(res).length) {
      b.appendChild(el('h6', 'fw-bold mt-3 mb-2', 'Residual diagnostics'));
      var rt = tileRow();
      rt.appendChild(tile('Residual mean', fmt(res.residual_mean), 'bi-dash-circle'));
      rt.appendChild(tile('Residual std', fmt(res.residual_std), 'bi-arrows-expand'));
      rt.appendChild(tile('Lag-1 autocorrelation', fmt(res.residual_acf1), 'bi-arrow-repeat'));
      if (res.aic !== null && res.aic !== undefined) {
        rt.appendChild(tile('AIC', fmt(res.aic), 'bi-calculator'));
      }
      b.appendChild(rt);
      if (res.ljung_box && res.ljung_box.valid) {
        b.appendChild(el('div', 'alert alert-light border small mt-2 mb-0',
          '<strong>Ljung–Box (' + res.ljung_box.lags + ' lags):</strong> p = ' +
          res.ljung_box.p_value + '. ' + esc(res.ljung_box.interpretation)));
      }
    }
    if (d.aic_note) { b.appendChild(note(d.aic_note)); }
    if ((d.validation || {}).checks) {
      b.appendChild(el('h6', 'fw-bold mt-3 mb-2', 'Forecast output validation'));
      b.appendChild(checkList(d.validation.checks));
    }
    var dacts = el('div', 'mt-3');
    dacts.appendChild(downloadLink(exportUrl(currentTrack, 'diagnostics'),
      'Forecast Diagnostics', 'bi-file-earmark-text'));
    b.appendChild(dacts);
    setBadge('diagnostics', 'Technical', 'secondary');
  }

  function rChampion(d) {
    var b = bodyOf('champion'); b.innerHTML = '';
    if (!d.available) { return unavailable('champion', d.reason); }
    var tone = d.beats_baseline ? 'success' : 'warning';
    b.appendChild(el('div', 'alert alert-' + tone + ' mb-3',
      '<div class="fs-5 fw-bold mb-1">Recommended method: ' + esc(d.champion_label) + '</div>' +
      '<div class="small"><strong>Reason:</strong> ' + esc(d.reason) + '</div>'));

    var t = tileRow();
    t.appendChild(tile('MASE (primary)', fmt(d.primary_metric_value), 'bi-trophy',
      d.beats_baseline ? 'text-success' : 'text-danger'));
    t.appendChild(tile('sMAPE', d.metrics.smape === null || d.metrics.smape === undefined
      ? '—' : d.metrics.smape.toFixed(1) + '%', 'bi-percent'));
    t.appendChild(tile('MAE', fmt(d.metrics.mae), 'bi-dash-circle'));
    t.appendChild(tile('RMSE', fmt(d.metrics.rmse), 'bi-graph-up'));
    t.appendChild(tile('80% coverage', d.coverage80_pct === null ? '—' : d.coverage80_pct + '%',
      'bi-bounding-box'));
    t.appendChild(tile('95% coverage', d.coverage95_pct === null ? '—' : d.coverage95_pct + '%',
      'bi-bounding-box-circles'));
    t.appendChild(tile('Confidence', esc(d.confidence), 'bi-patch-check',
      d.confidence === 'Strong' ? 'text-success' : 'text-warning'));
    b.appendChild(t);

    b.appendChild(el('p', 'mt-3 mb-1', '<strong>Runner-up:</strong> ' +
      esc(d.runner_up || 'none')));
    b.appendChild(el('p', 'mb-1', '<strong>Performance difference:</strong> ' +
      esc(d.delta_text || '—')));
    if (d.primary_metric_explanation) {
      b.appendChild(el('div', 'alert alert-light border small mt-2',
        '<i class="bi bi-question-circle me-2"></i>' + esc(d.primary_metric_explanation)));
    }
    if ((d.confidence_reasons || []).length) {
      b.appendChild(el('h6', 'fw-bold mt-3 mb-2', 'Why the recommendation is not "Strong"'));
      var wrap = el('div', 'alert alert-warning mb-0');
      wrap.appendChild(warnList(d.confidence_reasons));
      b.appendChild(wrap);
    }
    if (d.tie_rule_fired) {
      b.appendChild(note('The simpler method was selected inside a practical tie ' +
        '(within 5% on MASE).'));
    }
    b.appendChild(el('div', 'alert alert-info small mt-3 mb-0',
      '<i class="bi bi-hand-index me-2"></i>' + esc(d.approval_note)));
    setBadge('champion', d.champion_label, tone);
  }

  function rApproval(d) {
    var b = bodyOf('approval'); b.innerHTML = '';
    if (!d.available) { return unavailable('approval', d.reason); }

    var strip = el('div', 'fm-stages mb-3');
    (d.workflow || []).forEach(function (w) {
      strip.appendChild(el('div', 'fm-stage' + (w.done ? ' is-done' : ''),
        '<span class="fm-stage-num">' + w.step + '</span><div>' + esc(w.label) + '</div>'));
    });
    b.appendChild(strip);

    if (d.pending) {
      var p = d.pending;
      var box = el('div', 'card border mb-3');
      box.innerHTML =
        '<div class="card-body">' +
        '<div class="fw-bold mb-2">Pending candidate: <code>' + esc(p.version_label) + '</code></div>' +
        '<div class="small text-muted mb-2">Method ' + esc(p.champion_method) +
        ' · MASE ' + fmt(p.primary_metric_value) +
        ' · validation ' + esc(p.validation_status) +
        ' · approval <strong>' + esc(p.approval_status) + '</strong></div>' +
        (p.failure_reason ? '<div class="alert alert-danger small mb-2">' +
          esc(p.failure_reason) + '</div>' : '') +
        '</div>';
      var acts = el('div', 'd-flex flex-wrap gap-2 px-3 pb-3');
      var bApprove = el('button', 'btn btn-sm btn-success',
        '<i class="bi bi-check2-circle me-1"></i>Approve Recommended Model');
      bApprove.type = 'button'; bApprove.disabled = !p.can_approve;
      bApprove.addEventListener('click', function () {
        submitAction('approve', p.id, currentTrack);
      });
      var bActivate = el('button', 'btn btn-sm btn-primary',
        '<i class="bi bi-broadcast me-1"></i>Activate Selected Model');
      bActivate.type = 'button'; bActivate.disabled = !p.can_activate;
      bActivate.title = p.can_activate ? ''
        : 'Approve this candidate before it can be activated.';
      bActivate.addEventListener('click', function () {
        submitAction('activate', p.id, currentTrack);
      });
      var bReject = el('button', 'btn btn-sm btn-outline-danger',
        '<i class="bi bi-x-circle me-1"></i>Reject');
      bReject.type = 'button'; bReject.disabled = !p.can_approve;
      bReject.addEventListener('click', function () {
        submitAction('reject', p.id, currentTrack);
      });
      acts.appendChild(bApprove); acts.appendChild(bActivate); acts.appendChild(bReject);
      box.appendChild(acts);
      b.appendChild(box);
    } else {
      b.appendChild(el('p', 'text-muted small', 'No pending candidate. Run '
        + 'Fit &amp; Backtest Candidates to produce one.'));
    }

    b.appendChild(el('h6', 'fw-bold mt-3 mb-2', 'Safety rules enforced by the server'));
    b.appendChild(warnList(d.rules));
    setBadge('approval', d.state, d.state_tone);
  }

  function rActive(d) {
    var b = bodyOf('active'); b.innerHTML = '';
    if (!d.available) { return unavailable('active', d.reason); }
    if (d.stale) {
      b.appendChild(el('div', 'alert alert-warning mb-3',
        '<strong>Dataset updated — forecast revalidation required.</strong>' +
        '<div class="small mt-1">Historical charts use the latest dataset. The ' +
        'statistical projection below was generated using the previous approved ' +
        'forecast version.</div>'));
    }
    var t = tileRow();
    t.appendChild(tile('Active method', esc(d.method_label || d.method), 'bi-cpu'));
    t.appendChild(tile('Version', '<code class="small">' + esc(d.version_label) + '</code>',
      'bi-tag'));
    t.appendChild(tile('Rolling folds', fmt(d.n_valid_folds), 'bi-layers'));
    t.appendChild(tile('MASE', fmt(d.primary_metric_value), 'bi-trophy'));
    t.appendChild(tile('Horizon', d.horizon_months + ' months', 'bi-arrow-right'));
    t.appendChild(tile('Coverage', esc(d.coverage), 'bi-calendar-range'));
    t.appendChild(tile('Validation', esc(d.validation_status), 'bi-clipboard-check'));
    t.appendChild(tile('Field validation', esc(d.field_validation), 'bi-patch-question',
      'text-muted'));
    b.appendChild(t);

    var tb = table(['Property', 'Value'], ['l', 'l']);
    var body = tb.querySelector('tbody');
    [['Dataset file', d.dataset_file],
     ['Dataset fingerprint (at approval)', d.dataset_fingerprint],
     ['Dataset fingerprint (now)', d.current_fingerprint],
     ['Series fingerprint', d.series_fingerprint],
     ['Monthly periods', d.n_months],
     ['Active months', d.n_active_months],
     ['Zero-filled months', d.n_zero_months],
     ['Real field anchors', d.n_real],
     ['Generated observations', d.n_generated],
     ['Readiness at approval', d.readiness_status],
     ['Created by', d.created_by],
     ['Approved by', (d.approved_by || '—') + ' · ' + (d.approved_at || '—')],
     ['Activated by', (d.activated_by || '—') + ' · ' + (d.activated_at || '—')],
     ['Engine version', d.engine_version]].forEach(function (r) {
      body.appendChild(el('tr', null,
        '<td class="small">' + esc(r[0]) + '</td><td class="small">' + fmt(r[1]) + '</td>'));
    });
    b.appendChild(el('h6', 'fw-bold mt-3 mb-2', 'Provenance'));
    b.appendChild(wrapTable(tb));

    if ((d.annual || []).length) {
      b.appendChild(el('h6', 'fw-bold mt-3 mb-2', 'Projected annual totals (12-month default)'));
      var at = table(['Year', 'Estimated observation frequency', 'Likely range',
                      'Peak month', 'Status'], ['l', 'r', 'l', 'l', 'l']);
      var ab = at.querySelector('tbody');
      d.annual.forEach(function (a) {
        ab.appendChild(el('tr', null,
          '<td>' + a.year + (a.partial_year ? ' <span class="text-muted small">(partial)</span>' : '') + '</td>' +
          '<td class="text-end">' + fmt(a.total) + ' records</td>' +
          '<td>' + esc(a.range_label || '—') + '</td>' +
          '<td>' + esc(a.peak_month) + '</td>' +
          '<td class="text-muted small">' + esc(a.status) + '</td>'));
      });
      b.appendChild(wrapTable(at));
    }

    var acts = el('div', 'd-flex flex-wrap gap-2 mt-3');
    acts.appendChild(downloadLink(exportUrl(currentTrack, 'active_summary'),
      'Active Forecast Summary', 'bi-file-earmark-text'));
    acts.appendChild(downloadLink(exportUrl(currentTrack, 'package'),
      'Full Forecast Package', 'bi-box-seam'));
    b.appendChild(acts);
    setBadge('active', d.method_label || d.method, d.stale ? 'warning' : 'success');
  }

  function rHistory(d) {
    var b = bodyOf('history'); b.innerHTML = '';
    if (!d.available) { return unavailable('history', d.reason); }
    var tb = table(['Version', 'Created', 'Method', 'MASE', 'Folds', 'Approval',
                    'Activation', 'Artifacts', ''],
                   ['l', 'l', 'l', 'r', 'r', 'l', 'l', 'l', 'l']);
    var body = tb.querySelector('tbody');
    (d.rows || []).forEach(function (v) {
      var tr = el('tr', v.active ? 'table-success' : '');
      var actCell = el('td');
      if (v.active) {
        actCell.innerHTML = '<span class="badge bg-success">Active</span>';
      } else if (v.can_restore) {
        var btn = el('button', 'btn btn-sm btn-outline-primary',
          '<i class="bi bi-arrow-counterclockwise me-1"></i>Restore');
        btn.type = 'button';
        btn.addEventListener('click', function () {
          submitAction('restore', v.id, currentTrack);
        });
        actCell.appendChild(btn);
      } else {
        actCell.innerHTML = '<span class="text-muted small">—</span>';
      }
      tr.innerHTML =
        '<td><code class="small">' + esc(v.version_label) + '</code>' +
        '<div class="text-muted small">by ' + esc(v.created_by || '—') + '</div></td>' +
        '<td class="small">' + esc(v.created_at) + '</td>' +
        '<td class="small">' + esc(v.method || '—') + '</td>' +
        '<td class="text-end">' + fmt(v.primary_metric_value) + '</td>' +
        '<td class="text-end">' + fmt(v.n_valid_folds) + '</td>' +
        '<td class="small">' + esc(v.approval_status) + '</td>' +
        '<td class="small">' + esc(v.activation_status) + '</td>' +
        '<td>' + (v.artifacts_present
          ? '<a class="small" href="' + artifactUrl(v.id, 'forecast_output.json') +
            '" download>output</a> · <a class="small" href="' +
            artifactUrl(v.id, 'run.log') + '" download>log</a>'
          : '<span class="text-danger small">missing</span>') + '</td>';
      tr.appendChild(actCell);
      body.appendChild(tr);
    });
    b.appendChild(wrapTable(tb));
    b.appendChild(note(d.note));
    setBadge('history', d.count + ' versions', 'secondary');
  }

  function rLimitations(d) {
    var b = bodyOf('limitations'); b.innerHTML = '';
    if (!d.available) { return unavailable('limitations', d.reason); }
    b.appendChild(el('div', 'alert alert-warning mb-3',
      '<i class="bi bi-exclamation-triangle me-2"></i>' + esc(d.target_disclaimer)));
    var ul = el('ul', 'mb-3');
    (d.items || []).forEach(function (i) { ul.appendChild(el('li', 'mb-1', esc(i))); });
    b.appendChild(ul);
    b.appendChild(el('div', 'alert alert-light border mb-0',
      '<strong>Defence-safe statement.</strong><br />' + esc(d.defense_statement)));
    setBadge('limitations', (d.items || []).length + ' noted', 'warning');
  }

  var RENDERERS = {
    dataset: rDataset, series: rSeries, readiness: rReadiness,
    composition: rComposition, candidates: rCandidates,
    backtest_cfg: rBacktestCfg, console: rConsole,
    last_not_produced: rLastNotProduced, comparison: rComparison,
    diagnostics: rDiagnostics, champion: rChampion, approval: rApproval,
    active: rActive, history: rHistory, limitations: rLimitations
  };

  /* ── Assembly ──────────────────────────────────────────────────────────── */

  function render(payload) {
    destroyAll();
    currentData = payload;
    Object.keys(RENDERERS).forEach(function (key) {
      var section = (payload.sections || {})[key];
      if (!section) { return unavailable(key, 'No data for this section.'); }
      // One failing renderer must never blank the whole page.
      try {
        RENDERERS[key](section);
      } catch (e) {
        unavailable(key, 'Could not render this section: ' + e.message);
      }
    });
  }

  function load(url, track) {
    currentTrack = track;
    document.getElementById('fmLoading').classList.remove('d-none');
    document.getElementById('fmSections').classList.add('d-none');
    document.getElementById('fmError').classList.add('d-none');
    fetch(url, { headers: { 'X-Requested-With': 'XMLHttpRequest' } })
      .then(function (r) {
        if (!r.ok) { throw new Error('HTTP ' + r.status); }
        return r.json();
      })
      .then(function (payload) {
        if (!payload || !payload.exists) { throw new Error('No data for this track.'); }
        render(payload);
        document.getElementById('fmLoading').classList.add('d-none');
        document.getElementById('fmSections').classList.remove('d-none');
        scrollToHashOnce();
      })
      .catch(function (e) {
        document.getElementById('fmLoading').classList.add('d-none');
        var err = document.getElementById('fmError');
        err.textContent = 'Could not load forecast analysis: ' + e.message;
        err.classList.remove('d-none');
      });
  }

  // Sections render after the page loads, so the browser's own jump to a
  // #fm-<anchor> fragment finds nothing. Honour it once, after the first
  // render, and open the section if it starts collapsed. This is what makes
  // links such as ?track=forecast_rice#fm-last_not_produced work.
  var hashHandled = false;
  function scrollToHashOnce() {
    if (hashHandled) { return; }
    hashHandled = true;
    var h = location.hash || '';
    if (h.indexOf('#fm-') !== 0) { return; }
    var target = document.getElementById(h.slice(1));
    if (!target) { return; }
    var body = target.querySelector('.collapse');
    if (body && !body.classList.contains('show') && window.bootstrap) {
      window.bootstrap.Collapse.getOrCreateInstance(body, { toggle: false }).show();
    }
    setTimeout(function () {
      target.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }, 50);
  }

  /* ── Live run console polling ──────────────────────────────────────────── */

  function feedLog(tail) {
    var pre = document.getElementById('fmRcLog');
    if (!pre) { return; }
    var lines = (tail || '').split('\n').filter(function (l) { return l.trim(); });
    if (lines.length < renderedLines) { renderedLines = 0; pre.textContent = ''; }
    for (var i = renderedLines; i < lines.length; i++) {
      var div = document.createElement('div');
      div.className = 'ml-console-line';
      div.textContent = lines[i];
      pre.appendChild(div);
    }
    renderedLines = lines.length;
    pre.scrollTop = pre.scrollHeight;
  }

  function poll() {
    fetch(STATUS_URL, { credentials: 'same-origin' })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (s) {
        if (!s) { return; }
        var badge = document.getElementById('fmRcStatus');
        var meta = document.getElementById('fmRcMeta');
        var timer = document.getElementById('fmRcTimer');
        var running = s.running && s.track === currentTrack;
        if (badge) {
          badge.textContent = running
            ? (s.phase === 'verifying' ? 'Verifying outputs' : 'Running')
            : 'Idle';
          badge.className = 'badge bg-' + (running ? 'info' : 'secondary');
        }
        if (meta) {
          meta.textContent = running
            ? (s.label || '') + ' · started ' + (s.started_at || '') +
              ' by ' + (s.started_by || '')
            : '';
        }
        if (timer && running && s.elapsed_seconds !== null) {
          timer.textContent = s.elapsed_seconds + 's elapsed';
        } else if (timer) { timer.textContent = ''; }
        if (s.log_tail && (running || s.track === currentTrack)) {
          feedLog(s.log_tail);
        }
        setBadge('console', running ? 'Running' : 'Idle', running ? 'info' : 'secondary');
        // Reload the sections once a run for this track finishes.
        if (!s.running && poll._wasRunning) {
          poll._wasRunning = false;
          var btn = document.querySelector('#fmSwitch [data-fm-key="' + currentTrack + '"]');
          if (btn) { load(btn.getAttribute('data-fm-url'), currentTrack); }
        }
        if (s.running) { poll._wasRunning = true; }
        // Poll fast while a job runs, slowly when idle.
        schedulePoll(s.running ? 1000 : 5000);
      })
      .catch(function () { schedulePoll(5000); });
  }

  function schedulePoll(ms) {
    if (pollTimer) { clearTimeout(pollTimer); }
    pollTimer = setTimeout(poll, ms);
  }

  /* ── Wire-up ───────────────────────────────────────────────────────────── */

  document.querySelectorAll('#fmSwitch [data-fm-key]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      document.querySelectorAll('#fmSwitch [data-fm-key]').forEach(function (b) {
        b.classList.remove('active');
      });
      btn.classList.add('active');
      load(btn.getAttribute('data-fm-url'), btn.getAttribute('data-fm-key'));
    });
  });

  document.querySelectorAll('[data-fm-open]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      var track = btn.getAttribute('data-fm-open');
      var sw = document.querySelector('#fmSwitch [data-fm-key="' + track + '"]');
      if (sw) { sw.click(); }
      var anchor = btn.getAttribute('data-fm-scroll') || 'readiness';
      setTimeout(function () {
        var target = document.getElementById('fm-' + anchor);
        if (target) { target.scrollIntoView({ behavior: 'smooth', block: 'start' }); }
      }, 350);
    });
  });

  document.querySelectorAll('.eda-jumpnav [data-jump]').forEach(function (a) {
    a.addEventListener('click', function (ev) {
      ev.preventDefault();
      var target = document.getElementById('fm-' + a.getAttribute('data-jump'));
      if (target) { target.scrollIntoView({ behavior: 'smooth', block: 'start' }); }
    });
  });

  // Preselect the track named in ?track=, else the first one.
  var params = new URLSearchParams(location.search);
  var wanted = params.get('track');
  var first = document.querySelector('#fmSwitch [data-fm-key="' + wanted + '"]')
           || document.querySelector('#fmSwitch [data-fm-key]');
  if (first) {
    document.querySelectorAll('#fmSwitch [data-fm-key]').forEach(function (b) {
      b.classList.remove('active');
    });
    first.classList.add('active');
    load(first.getAttribute('data-fm-url'), first.getAttribute('data-fm-key'));
  }
  if (INIT && INIT.running) { poll._wasRunning = true; }
  schedulePoll(1000);
})();
