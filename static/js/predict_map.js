/* Local Impact card on the Predict page (templates/_local_impact.html).
 *
 * After a prediction, zooms a map to the barangay, lights up that crop's
 * RSBSA parcels (bright = in the field in the predicted month, faded = not),
 * outlines the neighbouring barangays, numbers the parcels to inspect first,
 * and writes the area / exposure / history / neighbour / threshold summary.
 *
 * All numbers come from #liData (app/local_impact.py). Text is built here in
 * the site's language and redrawn when main.js announces a language change.
 * Nothing here estimates damage -- see the note on the card.
 */
(function () {
  'use strict';

  var dataEl = document.getElementById('liData');
  if (!dataEl) return;
  var D = JSON.parse(dataEl.textContent);
  var URLS = JSON.parse(document.getElementById('liUrls').textContent);

  var CROP_COLORS = { Rice: '#18794e', Mango: '#e8890c', Eggplant: '#7048e8' };
  var OTHER_COLOR = '#8a9490';

  var TXT = {
    en: {
      months: ['January', 'February', 'March', 'April', 'May', 'June', 'July',
               'August', 'September', 'October', 'November', 'December'],
      crops: {},
      legendIn: '{crop} in the field in {month}', legendOut: '{crop}, not in the field',
      legendOther: 'Other crops', legendInspect: 'Inspect first', legendNeighbour: 'Neighbouring barangays',
      areaHead: 'Area at risk', areaBig: '{ha} ha', areaSub: 'of {crop} in the field in {month} — out of {total} ha in {n} parcels mapped here',
      areaNone: 'No {crop} in the field in {month}', areaNoneSub: '{total} ha of {crop} in {n} parcels are mapped here',
      expHead: 'Exposure window', expBig: '{m} months', expBig1: '1 month', expBig0: 'Harvest month',
      expSub: 'until most of these fields are usually harvested ({month})',
      expEmpty: 'Fields mostly empty', expEmptySub: 'planting usually resumes in {month}',
      floodHead: 'Flood-prone', floodBig: '{f} of {n}',
      floodSub: 'in-field parcels reach the area that floods in a 5-year rain (DENR / Project NOAH)',
      histHead: 'How big it has been before',
      hist: 'Official records: {pest} affected {min}–{max} ha per season over {seasons} seasons ({first} to {latestPeriod}). Latest: {latestHa} ha in {latestPeriod}.',
      histNone: 'No official outbreak record exists for {pest}. The Agriculture Office\'s {crop} records cover: {list}.',
      histNoneAtAll: 'The Agriculture Office has no official outbreak records for {crop}.',
      histScope: 'City-wide records of all farms; they show typical scale, not what will happen here.',
      threshold: 'Action threshold: <strong>{t}</strong> (City Agriculture Office).',
      nbHead: 'Watch the neighbours — {crop}, {month}',
      nbHere: '{bgy} (here): {n} saved before this one, {high} high severity — most often {pest}',
      nbHereNone: '{bgy} (here): this is the first saved prediction for {month}.',
      nbRow: '{bgy}: {n} saved, {high} high severity — most often {pest}',
      nbQuiet: 'No saved predictions yet in: {list}.',
      nbNone: 'No neighbouring barangays found.',
      inspHead: 'Inspect first', inspWhy: 'Flood-prone parcels first, then larger fields.',
      inspItem: 'Parcel {pid} — {ha} ha', inspFlood5: 'in the 5-year flood zone', inspFlood25: 'in the 25-year flood zone',
      inspFlood100: 'in the 100-year flood zone', inspHarvest: 'harvest {month}',
      noParcels: 'No RSBSA farm parcels are mapped in {bgy} yet, so the map shows its boundary only.',
      notGrown: 'No {crop} parcels are mapped in {bgy} ({n} parcels of other crops are).',
      noLayer: 'The farm parcel data is not installed on this server.',
      mapFailed: 'The map could not be loaded.',
      popArea: '{ha} ha', popPlanted: 'planted {p}, harvested {h}', popFlood: 'Flood zone: {y}-year'
    },
    fil: {
      months: ['Enero', 'Pebrero', 'Marso', 'Abril', 'Mayo', 'Hunyo', 'Hulyo',
               'Agosto', 'Setyembre', 'Oktubre', 'Nobyembre', 'Disyembre'],
      crops: { Rice: 'palay', Mango: 'mangga', Eggplant: 'talong' },
      legendIn: '{crop} na nasa bukid tuwing {month}', legendOut: '{crop}, wala sa bukid',
      legendOther: 'Ibang pananim', legendInspect: 'Unang suriin', legendNeighbour: 'Kalapit na barangay',
      areaHead: 'Lawak na nanganganib', areaBig: '{ha} ektarya', areaSub: 'ng {crop} na nasa bukid tuwing {month} — mula sa {total} ektarya sa {n} parselang nakamapa rito',
      areaNone: 'Walang {crop} sa bukid tuwing {month}', areaNoneSub: '{total} ektarya ng {crop} sa {n} parsela ang nakamapa rito',
      expHead: 'Tagal ng panganib', expBig: '{m} buwan', expBig1: '1 buwan', expBig0: 'Buwan ng anihan',
      expSub: 'bago karaniwang anihin ang karamihan sa mga bukid na ito ({month})',
      expEmpty: 'Karamihan ng bukid ay walang tanim', expEmptySub: 'karaniwang nagtatanim muli tuwing {month}',
      floodHead: 'Madaling bahain', floodBig: '{f} sa {n}',
      floodSub: 'na parselang may tanim ang abot ng lugar na binabaha sa ulan na minsan sa 5 taon (DENR / Project NOAH)',
      histHead: 'Gaano kalaki ito dati',
      hist: 'Opisyal na tala: ang {pest} ay nakaapekto sa {min}–{max} ektarya bawat panahon sa loob ng {seasons} panahon ({first} hanggang {latestPeriod}). Pinakabago: {latestHa} ektarya noong {latestPeriod}.',
      histNone: 'Walang opisyal na tala ng outbreak para sa {pest}. Ang tala ng Tanggapan ng Agrikultura para sa {crop} ay tungkol sa: {list}.',
      histNoneAtAll: 'Walang opisyal na tala ng outbreak ang Tanggapan ng Agrikultura para sa {crop}.',
      histScope: 'Tala ng lahat ng bukid sa buong lungsod; ipinapakita nito ang karaniwang laki, hindi ang mangyayari rito.',
      threshold: 'Hangganan bago kumilos: <strong>{t}</strong> (Tanggapan ng Agrikultura ng Lungsod).',
      nbHead: 'Bantayan ang kalapit — {crop}, {month}',
      nbHere: '{bgy} (dito): {n} naitala bago nito, {high} mataas ang tindi — kadalasang {pest}',
      nbHereNone: '{bgy} (dito): ito ang unang naitalang prediksyon para sa {month}.',
      nbRow: '{bgy}: {n} naitala, {high} mataas ang tindi — kadalasang {pest}',
      nbQuiet: 'Wala pang naitalang prediksyon sa: {list}.',
      nbNone: 'Walang nakitang kalapit na barangay.',
      inspHead: 'Unang suriin', inspWhy: 'Unahin ang mga parselang madaling bahain, saka ang mas malalaking bukid.',
      inspItem: 'Parsela {pid} — {ha} ektarya', inspFlood5: 'nasa lugar na binabaha minsan sa 5 taon',
      inspFlood25: 'nasa lugar na binabaha minsan sa 25 taon', inspFlood100: 'nasa lugar na binabaha minsan sa 100 taon',
      inspHarvest: 'anihan {month}',
      noParcels: 'Wala pang nakamapang parsela ng RSBSA sa {bgy}, kaya hangganan lamang nito ang ipinapakita.',
      notGrown: 'Walang nakamapang parsela ng {crop} sa {bgy} (may {n} parsela ng ibang pananim).',
      noLayer: 'Hindi pa naka-install sa server ang datos ng parsela.',
      mapFailed: 'Hindi ma-load ang mapa.',
      popArea: '{ha} ektarya', popPlanted: 'itinanim {p}, inani {h}', popFlood: 'Lugar ng baha: {y} taon'
    }
  };

  function lang() {
    try { return localStorage.getItem('pestdss-lang') === 'fil' ? 'fil' : 'en'; } catch (e) { return 'en'; }
  }
  function T() { return TXT[lang()]; }
  function fmt(s, v) { return String(s).replace(/\{(\w+)\}/g, function (_, k) { return v[k] === undefined ? '' : v[k]; }); }
  function esc(s) {
    return String(s === null || s === undefined ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }
  function cropWord(c) { return T().crops[c] || c; }
  function num(x, dp) {
    if (x === null || x === undefined) return '—';
    var p = Math.pow(10, dp === undefined ? 1 : dp);
    return (Math.round(x * p) / p).toLocaleString();
  }
  function monthName(m) { return m ? T().months[m - 1] : '—'; }
  function color() { return CROP_COLORS[D.crop] || OTHER_COLOR; }

  // ── Summary ────────────────────────────────────────────────────────────────
  function tile(head, big, sub) {
    return '<div class="col-12 col-sm-4"><div class="li-tile h-100">' +
           '<div class="li-tile-head">' + esc(head) + '</div>' +
           '<div class="li-tile-big">' + esc(big) + '</div>' +
           '<div class="li-tile-sub">' + esc(sub) + '</div></div></div>';
  }

  function renderBody() {
    var t = T(), f = D.farms || {}, h = D.history || {}, nb = D.neighbours || {};
    var crop = cropWord(D.crop), month = monthName(D.month), html = '';

    if (!f.available) {
      var msg = f.reason === 'no_parcels_in_barangay' ? t.noParcels : t.noLayer;
      html += '<div class="alert alert-light border small mb-3">' + esc(fmt(msg, { bgy: D.barangay })) + '</div>';
    } else if (f.reason === 'crop_not_grown_here') {
      html += '<div class="alert alert-light border small mb-3">' +
              esc(fmt(t.notGrown, { crop: crop, bgy: D.barangay, n: f.barangay_parcels })) + '</div>';
    } else {
      html += '<div class="row g-2 mb-3">';
      if (f.in_field_parcels) {
        html += tile(t.areaHead, fmt(t.areaBig, { ha: num(f.in_field_area_ha, 1) }),
                     fmt(t.areaSub, { crop: crop, month: month, total: num(f.area_ha, 1), n: f.parcels }));
      } else {
        html += tile(t.areaHead, fmt(t.areaNone, { crop: crop, month: month }),
                     fmt(t.areaNoneSub, { crop: crop, total: num(f.area_ha, 1), n: f.parcels }));
      }
      var e = f.exposure || {};
      if (e.state === 'in_field') {
        var big = e.months_left === 0 ? t.expBig0 : e.months_left === 1 ? t.expBig1 : fmt(t.expBig, { m: e.months_left });
        html += tile(t.expHead, big, fmt(t.expSub, { month: monthName(e.harvest_month) }));
      } else {
        html += tile(t.expHead, t.expEmpty, fmt(t.expEmptySub, { month: monthName(e.next_planting_month) }));
      }
      html += tile(t.floodHead, fmt(t.floodBig, { f: f.flood_parcels || 0, n: f.in_field_parcels || 0 }), t.floodSub);
      html += '</div>';
    }

    // History & threshold
    html += '<h6 class="fw-bold small text-uppercase text-muted mb-1">' + esc(t.histHead) + '</h6><p class="small mb-1">';
    if (h.available) {
      var v = { pest: h.pest, min: num(h.min_ha, 0), max: num(h.max_ha, 0), seasons: h.seasons,
                first: h.first_period, latestPeriod: (h.latest || {}).period, latestHa: num((h.latest || {}).area_has, 0) };
      html += esc(fmt(t.hist, v));
      html += ' <span class="text-muted">' + esc(t.histScope) + '</span>';
    } else if (h.recorded_pests && h.recorded_pests.length) {
      html += esc(fmt(t.histNone, { pest: h.pest, crop: crop, list: h.recorded_pests.join(', ') }));
    } else {
      html += esc(fmt(t.histNoneAtAll, { crop: crop }));
    }
    html += '</p>';
    if (h.threshold) html += '<p class="small mb-3">' + fmt(t.threshold, { t: esc(h.threshold) }) + '</p>';
    else html += '<div class="mb-3"></div>';

    // Neighbours
    html += '<h6 class="fw-bold small text-uppercase text-muted mb-1">' + esc(fmt(t.nbHead, { crop: crop, month: month })) + '</h6><ul class="small mb-3 ps-3">';
    var here = nb.here || {};
    html += '<li>' + esc(here.count
      ? fmt(t.nbHere, { bgy: D.barangay, n: here.count, high: here.high, pest: here.top_pest })
      : fmt(t.nbHereNone, { bgy: D.barangay, month: month })) + '</li>';
    var quiet = [];
    (nb.rows || []).forEach(function (r) {
      if (!r.count) { quiet.push(r.barangay); return; }
      html += '<li' + (r.high ? ' class="fw-semibold"' : '') + '>' +
              esc(fmt(t.nbRow, { bgy: r.barangay, n: r.count, high: r.high, pest: r.top_pest })) + '</li>';
    });
    if (quiet.length) html += '<li class="text-muted">' + esc(fmt(t.nbQuiet, { list: quiet.join(', ') })) + '</li>';
    if (!(nb.rows || []).length) html += '<li class="text-muted">' + esc(t.nbNone) + '</li>';
    html += '</ul>';

    // Inspect first
    if (f.available && (f.inspect || []).length) {
      html += '<h6 class="fw-bold small text-uppercase text-muted mb-1">' + esc(t.inspHead) + '</h6>' +
              '<div class="small text-muted mb-1">' + esc(t.inspWhy) + '</div><ol class="small mb-0 ps-3 li-inspect">';
      f.inspect.forEach(function (p) {
        var bits = [];
        if (p.flood_yr) bits.push(t['inspFlood' + p.flood_yr]);
        if (p.harvest_month) bits.push(fmt(t.inspHarvest, { month: monthName(p.harvest_month) }));
        html += '<li data-pid="' + esc(p.pid) + '" tabindex="0">' + esc(fmt(t.inspItem, { pid: p.pid, ha: num(p.area_ha, 2) })) +
                (bits.length ? ' <span class="text-muted">· ' + esc(bits.join(' · ')) + '</span>' : '') + '</li>';
      });
      html += '</ol>';
    }
    document.getElementById('liBody').innerHTML = html;
    document.querySelectorAll('#liBody .li-inspect li').forEach(function (li) {
      function go() { focusParcel(+li.getAttribute('data-pid')); }
      li.addEventListener('click', go);
      li.addEventListener('keydown', function (ev) { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); go(); } });
    });
  }

  function renderLegend() {
    var t = T(), c = color(), crop = cropWord(D.crop), month = monthName(D.month);
    var sw = function (bg, op, border) {
      return '<span class="li-swatch" style="background:' + bg + ';opacity:' + op + (border ? ';border:' + border : '') + '"></span>';
    };
    document.getElementById('liLegend').innerHTML =
      '<span>' + sw(c, 1) + esc(fmt(t.legendIn, { crop: cap(crop), month: month })) + '</span>' +
      '<span>' + sw(c, 0.3) + esc(fmt(t.legendOut, { crop: cap(crop) })) + '</span>' +
      '<span>' + sw(OTHER_COLOR, 0.4) + esc(t.legendOther) + '</span>' +
      '<span><span class="li-pin li-pin-legend">1</span>' + esc(t.legendInspect) + '</span>' +
      '<span>' + sw('transparent', 1, '2px dashed #0d2a4d') + esc(t.legendNeighbour) + '</span>';
  }
  function cap(s) { return s ? s.charAt(0).toUpperCase() + s.slice(1) : s; }

  // ── Map ────────────────────────────────────────────────────────────────────
  var map = null, parcelLayers = {}, inField = {};
  (((D.farms || {}).pids_in_field) || []).forEach(function (pid) { inField[pid] = true; });

  function focusParcel(pid) {
    var lyr = parcelLayers[pid];
    if (!map || !lyr) return;
    // Open the popup once the zoom has finished, so Leaflet can pan it fully
    // into view instead of cutting it off at the edge.
    map.once('moveend', function () { lyr.openPopup(); });
    map.fitBounds(lyr.getBounds(), { maxZoom: 17, padding: [30, 30] });
  }

  function parcelPopup(p) {
    var t = T(), h = '<div class="small"><strong>' + esc(cap(cropWord(p.crop))) + '</strong> · ' +
            esc(fmt(t.popArea, { ha: num(p.area_ha, 2) })) + '<br>#' + esc(p.pid);
    (p.cycles || []).forEach(function (c) {
      h += '<br>' + esc(fmt(t.popPlanted, { p: monthName(c[0]), h: monthName(c[1]) }));
    });
    if (p.flood_yr) h += '<br>' + esc(fmt(t.popFlood, { y: p.flood_yr }));
    return h + '</div>';
  }

  function initMap() {
    if (!window.L || !document.getElementById('liMap')) return;
    map = L.map('liMap', { scrollWheelZoom: false, preferCanvas: false }).setView([14.66, 120.5], 13);
    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19, attribution: '&copy; OpenStreetMap contributors'
    }).addTo(map);

    var neighbours = ((D.neighbours || {}).names) || [];
    var nbInfo = {};
    (((D.neighbours || {}).rows) || []).forEach(function (r) { nbInfo[r.barangay] = r; });

    fetch(URLS.barangays).then(function (r) { return r.json(); }).then(function (gj) {
      var target = null;
      L.geoJSON(gj, {
        filter: function (f) { var n = f.properties.name; return n === D.barangay || neighbours.indexOf(n) !== -1; },
        style: function (f) {
          return f.properties.name === D.barangay
            ? { color: '#0d2a4d', weight: 3, fillColor: color(), fillOpacity: 0.06 }
            : { color: '#0d2a4d', weight: 1.5, dashArray: '5 4', fillOpacity: 0.02 };
        },
        onEachFeature: function (f, lyr) {
          var n = f.properties.name, r = nbInfo[n];
          if (n === D.barangay) { target = lyr; return; }
          lyr.bindTooltip(esc(n) + (r && r.count ? ' — ' + r.count + (r.high ? ' (' + r.high + ' high)' : '') : ''), { sticky: true });
        }
      }).addTo(map);
      if (target) { try { map.fitBounds(target.getBounds(), { padding: [16, 16] }); } catch (e) {} }
    }).catch(function () {});

    if (!(D.farms || {}).available) return;
    fetch(URLS.parcels, { credentials: 'same-origin' }).then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status); return r.json();
    }).then(function (gj) {
      L.geoJSON(gj, {
        filter: function (f) { return f.properties.barangay === D.barangay; },
        style: function (f) {
          var p = f.properties, mine = p.crop === D.crop;
          if (!mine) return { color: '#6c757d', weight: 0.5, fillColor: OTHER_COLOR, fillOpacity: 0.25 };
          var on = !!inField[p.pid];
          return { color: on ? '#1d2723' : color(), weight: on ? 0.9 : 0.5,
                   fillColor: color(), fillOpacity: on ? 0.8 : 0.22 };
        },
        onEachFeature: function (f, lyr) {
          parcelLayers[f.properties.pid] = lyr;
          lyr.bindPopup(function () { return parcelPopup(f.properties); });
        }
      }).addTo(map);
      ((D.farms || {}).inspect || []).forEach(function (p) {
        if (!p.centre) return;
        L.marker(p.centre, {
          icon: L.divIcon({ className: '', html: '<span class="li-pin">' + p.rank + '</span>', iconSize: [22, 22], iconAnchor: [11, 11] }),
          keyboard: false
        }).on('click', function () { focusParcel(p.pid); }).addTo(map);
      });
    }).catch(function () {
      var el = document.getElementById('liLegend');
      if (el) el.insertAdjacentHTML('afterbegin', '<div class="text-danger mb-1">' + esc(T().mapFailed) + '</div>');
    });
    setTimeout(function () { try { map.invalidateSize(); } catch (e) {} }, 250);
  }

  function renderText() { renderLegend(); renderBody(); }
  document.addEventListener('pestdss:language', function () { renderText(); if (map) map.closePopup(); });

  var started = false;
  function start() {
    if (started) return;
    started = true;
    renderText();
    initMap();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();
