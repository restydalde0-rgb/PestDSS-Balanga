/* ──────────────────────────────────────────────────────────────────────────
 * crop_intelligence.js — Historical Intelligence Dashboard renderer.
 *
 * Mirrors the visual language of analytics_dashboard.js (share bars, month ×
 * class heatmap, Chart.js) but for the REFERENCE page: it describes already-
 * documented history, it does not predict.
 *
 * Two data layers, both read from JSON islands written by the template:
 *   • Official Government Records (ci-gov-data) — the real outbreak records,
 *     rendered as compact "Official Outbreak Records" charts (primary evidence).
 *   • Project Observation Dataset (ci-records-data) — the documented hybrid
 *     observations reused from analytics.build_crop_records(), grouped by the
 *     factual Pest/Disease taxonomy (ci-taxonomy-data) to surface the COMPLETE
 *     pest+disease catalog per crop (Most Active Pests/Diseases, Monthly
 *     Occurrence calendar, the DSS answer strip).
 *
 * Nothing is computed that the datasets don't already contain — pure client-side
 * descriptive aggregation. No model is involved.
 * ────────────────────────────────────────────────────────────────────────── */
(function () {
  'use strict';

  // Slugify a class name into an Information Popover key ("Stem Borer" ->
  // "stem_borer"). Mirrors app.help_registry.help_key; the explanation text
  // itself is never duplicated here.
  function helpKey(name) {
    return String(name || '').trim().toLowerCase()
      .replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '');
  }

  var $ = function (id) { return document.getElementById(id); };
  function readJSON(id) {
    var el = $(id);
    try { return el ? JSON.parse(el.textContent) : null; } catch (e) { return null; }
  }

  var GOV    = readJSON('ci-gov-data')        || {};
  var RECS   = readJSON('ci-records-data')     || [];
  var TAX    = readJSON('ci-taxonomy-data')    || {};
  var PROV   = readJSON('ci-provenance-data')  || {};
  var PAGASA = readJSON('ci-pagasa-data')      || {};
  // Per-crop observation-dataset availability, written by the route. Without it
  // an absent dataset and a genuinely empty one are indistinguishable here:
  // both arrive as zero records, and every "—" below would be a shrug rather
  // than a statement. Default to available so a missing island degrades to the
  // page's normal wording instead of inventing a removal.
  var AVAIL  = readJSON('ci-availability-data') || {};

  // Is this crop's observation dataset on disk? Unknown crop -> assume yes.
  function absent(crop) {
    var a = AVAIL[crop];
    return !!(a && a.available === false);
  }
  // "Dataset removed" / "Dataset unavailable" — the route picks the wording.
  function absentLabel(crop) {
    var a = AVAIL[crop];
    return (a && a.label) || 'Dataset unavailable';
  }
  function absentSub(crop) {
    var a = AVAIL[crop];
    return (a && a.sub) || 'Observation dataset unavailable';
  }

  var MONTHS      = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  var MONTHS_FULL = ['January', 'February', 'March', 'April', 'May', 'June',
                     'July', 'August', 'September', 'October', 'November', 'December'];
  var CROPS = [
    { name: 'Rice',     slug: 'rice',     govKeys: ['rice_stem_borer', 'rice_bug'], govType: 'line' },
    { name: 'Mango',    slug: 'mango',    govKeys: ['mango_hoppers'],               govType: 'bar'  },
    { name: 'Eggplant', slug: 'eggplant', govKeys: ['eggplant_fruit_borer'],        govType: 'bar'  }
  ];

  // ── Small stats helpers (same spirit as analytics_dashboard.js) ────────────
  function setText(id, v) { var el = $(id); if (el) el.textContent = v; }

  // Write a tile's value AND its subtitle. The subtitle is the sibling
  // .ci-ans-s, so a tile can say WHY it is blank instead of only showing "—".
  function setTile(id, value, sub, isAbsent) {
    var el = $(id);
    if (!el) return;
    el.textContent = value;
    el.classList.toggle('is-absent', !!isAbsent);
    if (sub) {
      var s = el.parentElement && el.parentElement.querySelector('.ci-ans-s');
      if (s) s.textContent = sub;
    }
  }
  function mean(arr) {
    var v = arr.filter(function (x) { return x != null && !isNaN(x); });
    return v.length ? v.reduce(function (a, b) { return a + b; }, 0) / v.length : null;
  }
  function sevLabelFromAvg(a) {
    if (a == null) return '—';
    return a >= 1.6 ? 'High' : a >= 0.8 ? 'Moderate' : 'Low';
  }
  function rankCounts(items) {
    var m = {};
    items.forEach(function (k) { if (k != null) m[k] = (m[k] || 0) + 1; });
    return Object.keys(m).map(function (k) { return { key: k, n: m[k] }; })
      .sort(function (a, b) { return b.n - a.n || a.key.localeCompare(b.key); });
  }

  // Build a class → 'Pest' | 'Disease' lookup for a crop from the taxonomy island.
  function categoryMap(crop) {
    var groups = TAX[crop] || {}, out = {};
    (groups.Pest    || []).forEach(function (p) { out[p] = 'Pest'; });
    (groups.Disease || []).forEach(function (d) { out[d] = 'Disease'; });
    return out;
  }

  // ── Ranking / share bars (Trends pest-damage bar styling) ──────────────────
  function renderShareBars(containerId, ranked, total, kind, crop) {
    var box = $(containerId);
    if (!box) return;
    if (!ranked.length) {
      // "No documented pest records." is a claim that none were ever recorded.
      // When the dataset is simply gone that claim is false, so say which it is.
      box.innerHTML = '<div class="ci-ans-s fst-italic">' +
        (absent(crop) ? absentLabel(crop) + ' — no ' + kind +
                        ' records can be shown.'
                      : 'No documented ' + kind + ' records.') + '</div>';
      return;
    }
    var maxN = ranked[0].n;
    var html = '';
    ranked.forEach(function (r, i) {
      var w = maxN ? Math.round((r.n / maxN) * 100) : 0;
      var share = total ? Math.round((r.n / total) * 100) : 0;
      var topCls = i === 0 ? ' top' : '';
      // The class name carries an Information Popover key so a reader can look
      // the pest or disease up in place. helpKey() only slugifies — the text
      // itself lives in app/help_registry.py.
      html += '<div class="pbar-row">' +
        '<div class="pbar-name"><span class="help-term" data-help="' + helpKey(r.key) + '">'
        + r.key + '</span></div>' +
        '<div class="pbar-track"><div class="pbar-fill ' + kind + topCls + '" style="width:' + w + '%"></div></div>' +
        '<div class="pbar-val"><strong>' + r.n + '</strong> · ' + share + '%</div></div>';
    });
    box.innerHTML = html;
  }

  // ── Month × class occurrence heatmap (port of analytics renderHeatmap) ─────
  function renderHeatmap(containerId, maxId, recs, crop) {
    var box = $(containerId);
    if (!box) return;
    var classes = rankCounts(recs.map(function (r) { return r.pest; })).map(function (x) { return x.key; });
    var grid = {}, sevSum = {}, maxV = 0;
    classes.forEach(function (p) {
      grid[p] = MONTHS.map(function () { return 0; });
      sevSum[p] = MONTHS.map(function () { return []; });
    });
    recs.forEach(function (r) {
      var p = r.pest, mi = r.month - 1;
      if (grid[p] === undefined || mi < 0 || mi > 11) return;
      grid[p][mi]++;
      if (r.severity != null) sevSum[p][mi].push(r.severity);
      if (grid[p][mi] > maxV) maxV = grid[p][mi];
    });
    var html = '<table class="hm-table mb-0"><thead><tr><th class="text-start">Pest / Disease</th>';
    MONTHS.forEach(function (m) { html += '<th>' + m + '</th>'; });
    html += '<th class="text-end">Total</th></tr></thead><tbody>';
    if (!classes.length) {
      html += '<tr><td colspan="14" class="text-muted text-center py-3">' +
        (absent(crop) ? absentLabel(crop) + ' — no occurrences can be shown.'
                      : 'No documented occurrences.') + '</td></tr>';
    }
    classes.forEach(function (p) {
      var rowTotal = grid[p].reduce(function (a, b) { return a + b; }, 0);
      html += '<tr><td class="text-start fw-semibold pe-2">' + p + '</td>';
      grid[p].forEach(function (v, i) {
        if (v > 0) {
          var t = maxV ? Math.sqrt(v / maxV) : 0;
          var hue = Math.round(50 - 50 * t), light = Math.round(94 - 50 * t);
          var strong = t > 0.55 ? ' hm-strong' : '';
          var avg = sevSum[p][i].length ? sevLabelFromAvg(mean(sevSum[p][i])) : '—';
          html += '<td class="hm-cell' + strong + '" style="background:hsl(' + hue + ',88%,' + light + '%)" title="' +
            p + ' · ' + MONTHS_FULL[i] + ' · ' + v + ' obs · avg severity ' + avg + '">' + v + '</td>';
        } else {
          html += '<td class="hm-cell hm-zero" title="' + p + ' · ' + MONTHS_FULL[i] + ' · 0 obs">·</td>';
        }
      });
      html += '<td class="hm-cell hm-total text-end">' + rowTotal + '</td></tr>';
    });
    html += '</tbody></table>';
    box.innerHTML = html;
    setText(maxId, absent(crop) ? '—' : maxV + ' obs');
  }

  // ── DSS answer strip (the six questions, answered from observation data) ───
  function renderAnswerStrip(crop, slug, recs, catOf) {
    // No dataset means these four questions have no answer to compute — which
    // is a different thing from "nothing was active", and the tile must say so.
    if (absent(crop)) {
      var lbl = absentLabel(crop), sb = absentSub(crop);
      ['pest', 'disease', 'months', 'season'].forEach(function (k) {
        setTile('ci-ans-' + k + '-' + slug, lbl, sb, true);
      });
      return;
    }
    var pests    = recs.filter(function (r) { return catOf[r.pest] === 'Pest'; });
    var diseases = recs.filter(function (r) { return catOf[r.pest] === 'Disease'; });
    var topPest    = rankCounts(pests.map(function (r) { return r.pest; }))[0];
    var topDisease = rankCounts(diseases.map(function (r) { return r.pest; }))[0];

    var monthRank = rankCounts(recs.map(function (r) { return r.month; }));
    var peakMonths = monthRank.slice(0, 2)
      .filter(function (x) { return x.n > 0; })
      .map(function (x) { return MONTHS[parseInt(x.key, 10) - 1]; });

    var wet = recs.filter(function (r) { return r.season === 'Wet'; }).length;
    var dry = recs.length - wet;
    var seasonTxt = recs.length
      ? (wet === dry ? 'Mixed' : (wet > dry ? 'Wet' : 'Dry') + ' (' +
          Math.round(100 * Math.max(wet, dry) / recs.length) + '%)')
      : '—';

    setText('ci-ans-pest-'    + slug, topPest    ? topPest.key    : '—');
    setText('ci-ans-disease-' + slug, topDisease ? topDisease.key : '—');
    setText('ci-ans-months-'  + slug, peakMonths.length ? peakMonths.join(' · ') : '—');
    setText('ci-ans-season-'  + slug, seasonTxt);
  }

  // ── Source provenance label (real / synthetic / total + year range) ────────
  function renderProvenance(crop, slug) {
    var el = $('ci-prov-' + slug);
    if (!el) return;
    // An absent dataset leaves no provenance row, and the template's default
    // badge text ("Project Observation Dataset") would then sit above an empty
    // panel implying the dataset is behind it. Label the state instead.
    if (absent(crop)) {
      el.textContent = 'Project Observation Dataset · ' + absentLabel(crop).toLowerCase();
      return;
    }
    var p = PROV[crop];
    if (!p) return;
    el.textContent = 'Project Observation Dataset · ' + p.n_total + ' obs' +
      (p.year_range ? ' (' + p.year_range + ')' : '');
  }

  // ── Official government outbreak records (compact, primary evidence) ───────
  //
  // FILTERABLE BY YEAR AND SEASON. Every record carries a `year` and a `season`
  // parsed SERVER-SIDE (app.routes.parse_outbreak_period): the periods are
  // written four different ways ("WS-2021", "Jan–May 2022", "Oct 2022–Jan
  // 2023", "Nov–Dec 2024 (A)") and guessing at those here would be exactly the
  // kind of invention this page exists not to do.
  //
  // The filter never mutates GOV: the records are the page's own copy of data
  // shared by every visitor, and each redraw filters into a NEW array.
  var govCharts = {};
  var govFilters = {};

  function govRecordsFor(crop) {
    var f = govFilters[crop.slug] || {};
    return crop.govKeys.map(function (k) { return GOV[k]; }).filter(Boolean)
      .map(function (s) {
        var rows = (s.records || []).filter(function (r) {
          if (f.from && (r.year === null || r.year < f.from)) { return false; }
          if (f.to && (r.year === null || r.year > f.to)) { return false; }
          if (f.season && r.season !== f.season) { return false; }
          return true;
        });
        return { pest: s.pest, records: rows };
      });
  }

  function renderGovRecords(crop) {
    var canvas = $('ci-govchart-' + crop.slug);
    if (!canvas || !window.Chart) return;
    var series = govRecordsFor(crop);
    if (!series.length) return;
    if (govCharts[crop.slug]) { govCharts[crop.slug].destroy(); delete govCharts[crop.slug]; }

    var labels = (series[0].records || []).map(function (r) { return r.period; });
    // An empty selection says so. An empty chart looks like "no outbreaks
    // happened", which is a different and much stronger claim.
    var empty = canvas.parentNode.parentNode.querySelector('[data-ci-empty="' + crop.slug + '"]');
    if (!labels.length) {
      if (!empty) {
        empty = document.createElement('div');
        empty.className = 'alert alert-light border small mb-0';
        empty.setAttribute('data-ci-empty', crop.slug);
        canvas.parentNode.parentNode.insertBefore(empty, canvas.parentNode);
      }
      empty.textContent = 'No official records for the selected years or season. '
        + 'The records themselves are unchanged — only this view is narrowed.';
      empty.classList.remove('d-none');
      canvas.parentNode.classList.add('d-none');
      return;
    }
    if (empty) { empty.classList.add('d-none'); }
    canvas.parentNode.classList.remove('d-none');
    var palette = ['#198754', '#dc3545', '#fd7e14', '#6f42c1'];
    var govColor = { rice: '#198754', mango: '#fd7e14', eggplant: '#6f42c1' }[crop.slug] || '#198754';

    var datasets = series.map(function (s, i) {
      var c = crop.govType === 'line' ? palette[i % palette.length] : govColor;
      return {
        label: (s.pest || 'Area') + ' (ha)',
        data: (s.records || []).map(function (r) { return r.area_has; }),
        backgroundColor: crop.govType === 'line' ? 'transparent' : c,
        borderColor: c,
        borderWidth: crop.govType === 'line' ? 2.5 : 1,
        tension: 0.3,
        pointRadius: crop.govType === 'line' ? 4 : 0,
        borderRadius: crop.govType === 'bar' ? 5 : 0,
        maxBarThickness: 46,
        fill: false
      };
    });

    govCharts[crop.slug] = new Chart(canvas, {
      type: crop.govType,
      data: { labels: labels, datasets: datasets },
      options: {
        responsive: true, maintainAspectRatio: false,
        plugins: {
          legend: { display: datasets.length > 1, position: 'top', labels: { boxWidth: 12, font: { size: 11 } } },
          tooltip: { callbacks: { label: function (c) { return c.dataset.label + ': ' + c.parsed.y + ' ha'; } } }
        },
        scales: {
          x: { grid: { display: false } },
          y: { beginAtZero: true, title: { display: true, text: 'Hectares affected (ha)' } }
        }
      }
    });
  }

  // ── Climate charts (NASA POWER 1991-2020 averages — shared environmental driver) ─────
  //
  // One month range drives BOTH charts: they are two views of the same twelve
  // months, and filtering them apart would invite comparing a rainfall window
  // against a different temperature one. Filters into new arrays; the climate data is
  // never modified.
  var climateCharts = {};
  var monthFilter = {};

  function monthSlice(values) {
    var from = monthFilter.from || 1;
    var to = monthFilter.to || 12;
    return (values || []).filter(function (_v, i) {
      return (i + 1) >= from && (i + 1) <= to;
    });
  }

  function renderClimate() {
    if (!window.Chart || !PAGASA.labels) return;
    Object.keys(climateCharts).forEach(function (k) {
      climateCharts[k].destroy(); delete climateCharts[k];
    });
    var rc = $('pagasaRainfallChart');
    if (rc) {
      climateCharts.rain = new Chart(rc, {
        type: 'bar',
        data: {
          labels: monthSlice(PAGASA.labels),
          datasets: [{
            label: 'Rainfall (mm)', data: monthSlice(PAGASA.rainfall), borderWidth: 1, borderRadius: 4,
            maxBarThickness: 34, borderColor: 'rgba(13,202,240,0.9)',
            backgroundColor: monthSlice(PAGASA.rainfall).map(function (v) {
              return v >= 400 ? 'rgba(13,202,240,0.82)' : v >= 100 ? 'rgba(13,202,240,0.45)' : 'rgba(255,193,7,0.70)';
            })
          }]
        },
        options: {
          responsive: true, maintainAspectRatio: false,
          plugins: { legend: { display: false }, tooltip: { callbacks: { label: function (c) { return c.parsed.y.toFixed(0) + ' mm avg'; } } } },
          scales: { x: { grid: { display: false } }, y: { beginAtZero: true, title: { display: true, text: 'mm/month (avg)' } } }
        }
      });
    }
    var tc = $('pagasaTempChart');
    if (tc) {
      climateCharts.temp = new Chart(tc, {
        type: 'line',
        data: {
          labels: monthSlice(PAGASA.labels),
          datasets: [
            { label: 'Max °C', data: monthSlice(PAGASA.max_temp), borderColor: 'rgba(220,53,69,0.85)', tension: 0.4, fill: false, pointRadius: 3 },
            { label: 'Min °C', data: monthSlice(PAGASA.min_temp), borderColor: 'rgba(13,202,240,0.85)', tension: 0.4, fill: false, pointRadius: 3 }
          ]
        },
        options: {
          responsive: true, maintainAspectRatio: false,
          plugins: { legend: { position: 'top', labels: { boxWidth: 12, font: { size: 11 } } } },
          scales: { x: { grid: { display: false } }, y: { title: { display: true, text: '°C' } } }
        }
      });
    }
  }

  // ── Filter controls ────────────────────────────────────────────────────────
  //
  // Both filters narrow the VIEW only. Nothing is refetched, nothing is
  // recomputed on the server, and neither GOV nor the climate data is modified -- a
  // filter that edited those would hide records from every later visitor in
  // this process, which is the bug app.routes avoids by copying them.
  function num(value) {
    var n = parseInt(value, 10);
    return isFinite(n) ? n : null;
  }

  function setState(row, text) {
    var el = row.querySelector('[data-ci-role="state"]');
    if (!el) { return; }
    if (text) { el.textContent = text; el.classList.remove('d-none'); }
    else { el.textContent = ''; el.classList.add('d-none'); }
  }

  function wireGovFilters() {
    document.querySelectorAll('[data-ci-gov-filter]').forEach(function (row) {
      var slug = row.getAttribute('data-ci-gov-filter');
      var crop = CROPS.filter(function (c) { return c.slug === slug; })[0];
      if (!crop) { return; }

      function apply() {
        var from = num(row.querySelector('[data-ci-role="from"]').value);
        var to = num(row.querySelector('[data-ci-role="to"]').value);
        var season = row.querySelector('[data-ci-role="season"]').value || '';
        // A backwards range is refused rather than silently swapped: the page
        // says what it did instead of quietly answering a different question.
        if (from && to && from > to) {
          setState(row, 'From ' + from + ' is after To ' + to + ' — range not applied.');
          govFilters[slug] = { season: season || null };
        } else {
          govFilters[slug] = { from: from, to: to, season: season || null };
          var bits = [];
          if (from || to) { bits.push((from || 'earliest') + '–' + (to || 'latest')); }
          if (season) { bits.push(season.toLowerCase() + ' season'); }
          setState(row, bits.length ? 'Showing ' + bits.join(', ') : '');
        }
        renderGovRecords(crop);
      }

      row.querySelectorAll('select').forEach(function (sel) {
        sel.addEventListener('change', apply);
      });
      var reset = row.querySelector('[data-ci-role="reset"]');
      if (reset) {
        reset.addEventListener('click', function () {
          row.querySelectorAll('select').forEach(function (s) { s.value = ''; });
          apply();
        });
      }
    });
  }

  function wireMonthFilter() {
    var row = document.querySelector('[data-ci-month-filter]');
    if (!row) { return; }

    function apply() {
      var from = num(row.querySelector('[data-ci-role="from"]').value);
      var to = num(row.querySelector('[data-ci-role="to"]').value);
      if (from && to && from > to) {
        setState(row, 'From month is after To month — range not applied.');
        monthFilter = {};
      } else {
        monthFilter = { from: from, to: to };
        var names = PAGASA.labels || [];
        setState(row, (from || to)
          ? 'Showing ' + (names[(from || 1) - 1] || from || 'Jan') + '–' +
            (names[(to || 12) - 1] || to || 'Dec')
          : '');
      }
      renderClimate();
    }

    row.querySelectorAll('select').forEach(function (sel) {
      sel.addEventListener('change', apply);
    });
    var reset = row.querySelector('[data-ci-role="reset"]');
    if (reset) {
      reset.addEventListener('click', function () {
        row.querySelectorAll('select').forEach(function (s) { s.value = ''; });
        apply();
      });
    }
  }

  // ── Boot ───────────────────────────────────────────────────────────────────
  function init() {
    if (window.Chart) {
      Chart.defaults.font.family = "'Inter', system-ui, sans-serif";
      Chart.defaults.color = '#495057';
      Chart.defaults.plugins.tooltip.backgroundColor = 'rgba(33,37,41,.93)';
      Chart.defaults.plugins.tooltip.padding = 10;
    }

    renderClimate();

    // Header stat: total documented pest+disease classes across all crops.
    // The subtitle said "Across all 3 crops" unconditionally, which stops being
    // true the moment one dataset is absent — the count is then over the crops
    // that are left, and a bare "—" looks like a broken number rather than a
    // removal. Both halves are now derived from what is actually on disk.
    var allClasses = {};
    RECS.forEach(function (r) { if (r.pest && r.pest !== '—') allClasses[r.pest] = 1; });
    var gone    = CROPS.filter(function (c) { return absent(c.name); });
    var nClass  = Object.keys(allClasses).length;
    var present = CROPS.length - gone.length;
    if (!present) {
      // A page-wide statement, so it must not borrow one crop's wording: say
      // "removed" only when every absent dataset was actually removed.
      var allRemoved = gone.every(function (c) {
        return (AVAIL[c.name] || {}).state === 'removed';
      });
      setTile('ci-stat-classes',
              allRemoved ? 'Datasets removed' : 'Datasets unavailable',
              'No observation dataset remains', true);
    } else if (gone.length) {
      setTile('ci-stat-classes', nClass,
              'Across ' + present + ' of 3 crops · ' +
              gone.map(function (c) { return c.name; }).join(', ') + ' absent',
              false);
    } else {
      setTile('ci-stat-classes', nClass, 'Across all 3 crops', false);
    }

    CROPS.forEach(function (crop) {
      var recs  = RECS.filter(function (r) { return r.crop === crop.name; });
      var catOf = categoryMap(crop.name);
      var total = recs.length;

      var pestRank    = rankCounts(recs.filter(function (r) { return catOf[r.pest] === 'Pest'; })
                          .map(function (r) { return r.pest; }));
      var diseaseRank = rankCounts(recs.filter(function (r) { return catOf[r.pest] === 'Disease'; })
                          .map(function (r) { return r.pest; }));

      renderShareBars('ci-pests-'    + crop.slug, pestRank,    total, 'pest',    crop.name);
      renderShareBars('ci-diseases-' + crop.slug, diseaseRank, total, 'disease', crop.name);
      renderHeatmap('ci-heatmap-' + crop.slug, 'ci-heatmap-max-' + crop.slug, recs, crop.name);
      renderAnswerStrip(crop.name, crop.slug, recs, catOf);
      renderProvenance(crop.name, crop.slug);
      renderGovRecords(crop);
    });

    // Wired after the first draw, so a control can only ever redraw a chart
    // that already exists.
    wireGovFilters();
    wireMonthFilter();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
