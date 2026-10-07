/* Farm Map & Cropping Calendar (templates/farm_map.html).
 *
 * Draws the anonymised RSBSA parcels (fetched behind login from
 * /farm-map/parcels.geojson) coloured by crop, with crop / barangay / month
 * filters, a popup per parcel, the barangay table, and the cropping calendar.
 *
 * Everything the popups and the calendar say is built here from the page's
 * embedded JSON (#farmCtx), in the language the site is shown in. Static text
 * uses data-i18n (main.js); the dynamic text uses FM below, and redraws when
 * main.js announces a language change ('pestdss:language').
 */
(function () {
  'use strict';

  var ctxEl = document.getElementById('farmCtx');
  if (!ctxEl) return;
  var CTX = JSON.parse(ctxEl.textContent);
  var URLS = JSON.parse(document.getElementById('farmUrls').textContent);

  // ── Colours (validated: CVD ΔE ≥ 14 across all pairs; every crop is also
  //    named in the legend, the popups and the table, so colour is never the
  //    only clue) ──────────────────────────────────────────────────────────────
  var CROP_COLORS = { Rice: '#18794e', Mango: '#e8890c', Eggplant: '#7048e8' };
  var OTHER_COLOR = '#8a9490';
  var MODELED = ['Rice', 'Mango', 'Eggplant'];
  // Crops the current dataset has no rows for (page context).
  function noData(crop) { return ((CTX && CTX.no_data) || []).indexOf(crop) !== -1; }

  // ── Text ───────────────────────────────────────────────────────────────────
  var FM = {
    en: {
      months: ['January', 'February', 'March', 'April', 'May', 'June', 'July',
               'August', 'September', 'October', 'November', 'December'],
      mon: ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'],
      crops: {},
      tenure: { 'Tenant': 'tenant', 'Registered owner': 'registered owner', 'Lessee': 'lessee',
                'Others': 'others', 'Unrecorded': 'unrecorded' },
      parcel: 'Parcel', farmerParcel: 'farmer\'s parcel no. {n}',
      also: 'also {crop}', area: '{ha} ha', barangay: 'Barangay',
      cycle: ['1st crop', '2nd crop', '3rd crop'],
      planted: 'planted {p}, harvested {h}', noDates: 'No planting months recorded.',
      usual: 'Pests usually seen in {month}', usualAny: 'Pests usually seen this month ({month})',
      refNote: 'model reference data',
      preds: 'Saved predictions for {crop} in {bgy}', predsLine: '{n} saved, {high} high severity; most often {pest}',
      predsMonth: 'for {month}', predsNone: 'None saved yet.',
      noModel: 'The system has no pest model for this crop.',
      noData: 'There is no {crop} data in the current dataset, so no pest model is active for it.',
      legendNoData: 'no data',
      floodZone: 'In the {y}-year flood zone', floodNone: 'Outside the mapped flood zones',
      other: 'Other crops', legendParcels: '{n} parcels',
      loading: 'Loading parcels…', loaded: 'Showing {shown} of {total} parcels.',
      failed: 'The parcel map could not be loaded. Reload the page to try again.',
      calSummary: '<strong>{crop}</strong>: {n} parcels, {ha} ha. Planting peaks in <strong>{pp}</strong>, harvest in <strong>{ph}</strong>.',
      calSeasons: 'Crop cycles by season planted — wet season: <strong>{w}</strong> ({wha} ha); dry season: <strong>{d}</strong> ({dha} ha).',
      calSmall: 'Only {n} parcels grow this crop, so the calendar shows just those farms.',
      rowPlanted: 'Planted', rowStanding: 'In the field', rowHarvested: 'Harvested',
      rowPests: 'Pests usually seen', rowSeason: 'Season', wet: 'Wet', dry: 'Dry',
      cellTip: '{row} in {month}: {ha} ha ({n} parcels)', cellTipHa: '{row} in {month}: {ha} ha',
      cycleRow: '{name} — in the field'
    },
    fil: {
      months: ['Enero', 'Pebrero', 'Marso', 'Abril', 'Mayo', 'Hunyo', 'Hulyo',
               'Agosto', 'Setyembre', 'Oktubre', 'Nobyembre', 'Disyembre'],
      mon: ['Ene', 'Peb', 'Mar', 'Abr', 'May', 'Hun', 'Hul', 'Ago', 'Set', 'Okt', 'Nob', 'Dis'],
      crops: { Rice: 'Palay', Mango: 'Mangga', Eggplant: 'Talong', Corn: 'Mais', Coconut: 'Niyog',
               Camote: 'Kamote', Banana: 'Saging', Squash: 'Kalabasa', Tomato: 'Kamatis',
               'String beans': 'Sitaw', Calamansi: 'Kalamansi', 'Chili (labuyo)': 'Siling labuyo',
               'Long chili': 'Siling haba' },
      tenure: { 'Tenant': 'kasama/tenant', 'Registered owner': 'rehistradong may-ari', 'Lessee': 'umuupa',
                'Others': 'iba pa', 'Unrecorded': 'walang tala' },
      parcel: 'Parsela', farmerParcel: 'parsela blg. {n} ng magsasaka',
      also: 'kasama ang {crop}', area: '{ha} ektarya', barangay: 'Barangay',
      cycle: ['Unang tanim', 'Ikalawang tanim', 'Ikatlong tanim'],
      planted: 'itinanim {p}, inani {h}', noDates: 'Walang naitalang buwan ng pagtatanim.',
      usual: 'Mga pesteng karaniwang nakikita tuwing {month}', usualAny: 'Mga pesteng karaniwang nakikita ngayong buwan ({month})',
      refNote: 'datos na sanggunian ng modelo',
      preds: 'Mga naitalang prediksyon para sa {crop} sa {bgy}', predsLine: '{n} naitala, {high} mataas ang tindi; kadalasang {pest}',
      predsMonth: 'para sa {month}', predsNone: 'Wala pang naitala.',
      noModel: 'Walang modelo ng peste ang sistema para sa pananim na ito.',
      noData: 'Walang datos ng {crop} sa kasalukuyang dataset, kaya walang aktibong modelo ng peste para dito.',
      legendNoData: 'walang datos',
      floodZone: 'Nasa lugar na binabaha minsan sa {y} taon', floodNone: 'Labas sa mga nakamapang lugar ng baha',
      other: 'Ibang pananim', legendParcels: '{n} parsela',
      loading: 'Nilo-load ang mga parsela…', loaded: 'Ipinapakita ang {shown} sa {total} na parsela.',
      failed: 'Hindi ma-load ang mapa ng parsela. I-reload ang pahina para subukang muli.',
      calSummary: '<strong>{crop}</strong>: {n} parsela, {ha} ektarya. Pinakamaraming nagtatanim tuwing <strong>{pp}</strong>, nag-aani tuwing <strong>{ph}</strong>.',
      calSeasons: 'Mga tanim ayon sa panahon ng pagtatanim — tag-ulan: <strong>{w}</strong> ({wha} ektarya); tag-araw: <strong>{d}</strong> ({dha} ektarya).',
      calSmall: '{n} parsela lamang ang may ganitong pananim, kaya ang kalendaryo ay para lamang sa mga bukid na iyon.',
      rowPlanted: 'Itinanim', rowStanding: 'Nasa bukid', rowHarvested: 'Inani',
      rowPests: 'Karaniwang peste', rowSeason: 'Panahon', wet: 'Tag-ulan', dry: 'Tag-araw',
      cellTip: '{row} tuwing {month}: {ha} ektarya ({n} parsela)', cellTipHa: '{row} tuwing {month}: {ha} ektarya',
      cycleRow: '{name} — nasa bukid'
    }
  };

  function lang() {
    try { return localStorage.getItem('pestdss-lang') === 'fil' ? 'fil' : 'en'; }
    catch (e) { return 'en'; }
  }
  function T() { return FM[lang()]; }
  function fmt(s, v) {
    return String(s).replace(/\{(\w+)\}/g, function (_, k) { return v[k] === undefined ? '' : v[k]; });
  }
  function esc(s) {
    return String(s === null || s === undefined ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }
  function cropName(c) {
    var t = T().crops[c];
    return t ? t + ' (' + c + ')' : c;
  }
  function num(x, dp) { return (Math.round(x * Math.pow(10, dp)) / Math.pow(10, dp)).toLocaleString(); }
  function colorOf(crop) { return CROP_COLORS[crop] || OTHER_COLOR; }

  // ── Filters ────────────────────────────────────────────────────────────────
  var $crop = document.getElementById('fmCrop');
  var $bgy = document.getElementById('fmBarangay');
  var $month = document.getElementById('fmMonth');

  function monthsInField(p, h) {
    if (!(p >= 1 && p <= 12 && h >= 1 && h <= 12)) return [];
    var out = [p], m = p;
    while (m !== h) { m = m % 12 + 1; out.push(m); }
    return out;
  }
  function inField(props, month) {
    return (props.cycles || []).some(function (c) { return monthsInField(c[0], c[1]).indexOf(month) !== -1; });
  }
  function matches(props) {
    var crop = $crop.value, bgy = $bgy.value, month = +$month.value;
    if (crop === 'other' && MODELED.indexOf(props.crop) !== -1) return false;
    if (crop !== 'all' && crop !== 'other' && props.crop !== crop) return false;
    if (bgy && props.barangay !== bgy) return false;
    if (month && !inField(props, month)) return false;
    return true;
  }

  // ── Map ────────────────────────────────────────────────────────────────────
  var map = null, parcelLayer = null, bgyLayer = null, bases = {}, bgyBounds = {};
  var status = document.getElementById('fmStatus');

  function styleFor(feature) {
    var p = feature.properties, on = matches(p), modeled = MODELED.indexOf(p.crop) !== -1;
    return {
      color: on ? '#1d2723' : '#9aa39f', weight: on ? 0.8 : 0.4,
      fillColor: colorOf(p.crop),
      fillOpacity: on ? (modeled ? 0.8 : 0.55) : 0.08,
      opacity: on ? 0.9 : 0.35
    };
  }

  function initMap() {
    if (!window.L || !document.getElementById('farmMap')) return;
    map = L.map('farmMap', { scrollWheelZoom: false, preferCanvas: true }).setView([14.66, 120.5], 13);
    bases.map = L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19, attribution: '&copy; OpenStreetMap contributors'
    }).addTo(map);
    bases.sat = L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}', {
      maxZoom: 19, attribution: 'Imagery &copy; Esri, Maxar, Earthstar Geographics'
    });
    document.querySelectorAll('input[name="fmBase"]').forEach(function (r) {
      r.addEventListener('change', function () {
        var want = document.querySelector('input[name="fmBase"]:checked').value;
        Object.keys(bases).forEach(function (k) {
          if (k === want) bases[k].addTo(map); else map.removeLayer(bases[k]);
        });
        if (bgyLayer) bgyLayer.setStyle(bgyStyle());
      });
    });

    fetch(URLS.barangays).then(function (r) { return r.json(); }).then(function (gj) {
      bgyLayer = L.geoJSON(gj, {
        style: bgyStyle, interactive: false,
        onEachFeature: function (f, lyr) { bgyBounds[f.properties.name] = lyr.getBounds(); }
      }).addTo(map);
      bgyLayer.bringToBack();
    }).catch(function () {});

    status.textContent = T().loading;
    fetch(URLS.parcels, { credentials: 'same-origin' }).then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.json();
    }).then(function (gj) {
      parcelLayer = L.geoJSON(gj, {
        style: styleFor,
        onEachFeature: function (f, lyr) {
          lyr.on('click', function (e) {
            L.popup({ maxWidth: 320 }).setLatLng(e.latlng).setContent(popupFor(f.properties)).openOn(map);
          });
        }
      }).addTo(map);
      try { map.fitBounds(parcelLayer.getBounds(), { padding: [12, 12] }); } catch (e) {}
      if ($bgy.value) zoomToBarangay($bgy.value); else refresh();
    }).catch(function () {
      status.textContent = T().failed;
      status.classList.add('text-danger');
    });
    setTimeout(function () { try { map.invalidateSize(); } catch (e) {} }, 250);
  }

  // ── Flood hazard overlays (lazy: ~1.4 MB, fetched only when switched on) ──
  var FLOOD_COLORS = { 5: '#1971c2', 25: '#4dabf7', 100: '#a5d8ff' };
  var floodLayers = {};
  function syncFloodNote() {
    var any = Object.keys(floodLayers).some(function (k) { return map && map.hasLayer(floodLayers[k]); });
    var note = document.getElementById('fmFloodNote');
    if (note) note.classList.toggle('d-none', !any);
  }
  function bindFloods() {
    document.querySelectorAll('#fmFloods input[data-years]').forEach(function (cb) {
      var years = cb.getAttribute('data-years'), url = URLS['flood' + years];
      if (!url) { cb.disabled = true; return; }
      cb.addEventListener('change', function () {
        if (!map) return;
        if (!cb.checked) {
          if (floodLayers[years]) map.removeLayer(floodLayers[years]);
          syncFloodNote();
          return;
        }
        if (floodLayers[years]) { floodLayers[years].addTo(map).bringToBack(); syncFloodNote(); return; }
        cb.disabled = true;
        fetch(url).then(function (r) { return r.json(); }).then(function (gj) {
          cb.disabled = false;
          floodLayers[years] = L.geoJSON(gj, { interactive: false,
            style: { color: FLOOD_COLORS[years], weight: 1, fillColor: FLOOD_COLORS[years], fillOpacity: 0.3 } });
          if (cb.checked) floodLayers[years].addTo(map).bringToBack();
          syncFloodNote();
        }).catch(function () { cb.disabled = false; cb.checked = false; });
      });
    });
  }

  function bgyStyle() {
    var sat = document.getElementById('fmBaseSat') && document.getElementById('fmBaseSat').checked;
    return { color: sat ? '#ffffff' : '#0d2a4d', weight: 1.5, fill: false, dashArray: '4 3', opacity: 0.8 };
  }

  function refresh() {
    if (!parcelLayer) return;
    var shown = 0, total = 0, bounds = null;
    parcelLayer.eachLayer(function (lyr) {
      total += 1;
      lyr.setStyle(styleFor(lyr.feature));
      if (matches(lyr.feature.properties)) {
        shown += 1;
        if (lyr.feature.properties.barangay === $bgy.value) {
          bounds = bounds ? bounds.extend(lyr.getBounds()) : L.latLngBounds(lyr.getBounds().getSouthWest(), lyr.getBounds().getNorthEast());
        }
      }
    });
    status.classList.remove('text-danger');
    status.textContent = fmt(T().loaded, { shown: shown.toLocaleString(), total: total.toLocaleString() });
    return bounds;
  }

  function zoomToBarangay(name) {
    if (!map) return;
    var b = refresh();
    if (!b && name && bgyBounds[name]) b = bgyBounds[name];
    if (b) { try { map.fitBounds(b, { padding: [20, 20], maxZoom: 16 }); } catch (e) {} }
    else if (!name && parcelLayer) { try { map.fitBounds(parcelLayer.getBounds(), { padding: [12, 12] }); } catch (e) {} }
  }

  [$crop, $month].forEach(function (el) { el.addEventListener('change', refresh); });
  $bgy.addEventListener('change', function () { zoomToBarangay($bgy.value); });

  // ── Popup ──────────────────────────────────────────────────────────────────
  function popupFor(p) {
    var t = T(), month = +$month.value || (new Date().getMonth() + 1);
    var h = '<div class="fm-popup">';
    h += '<h6><span class="fm-swatch me-1" style="background:' + colorOf(p.crop) + '"></span>' + esc(cropName(p.crop)) + '</h6>';
    if (p.other_crop) h += '<div class="fm-muted">' + esc(fmt(t.also, { crop: cropName(p.other_crop) })) + '</div>';
    h += '<div>' + esc(t.barangay) + ' ' + esc(p.barangay) + ' · ' +
         esc(fmt(t.area, { ha: p.area_ha === null ? '—' : num(p.area_ha, 2) })) + '</div>';
    h += '<div class="fm-muted">' + esc(t.parcel) + ' #' + esc(p.pid) +
         (p.parcel_no ? ' · ' + esc(fmt(t.farmerParcel, { n: p.parcel_no })) : '') + '</div>';
    h += '<div class="fm-muted"><i class="bi bi-water me-1"></i>' +
         esc(p.flood_yr ? fmt(t.floodZone, { y: p.flood_yr }) : t.floodNone) + '</div>';

    if ((p.cycles || []).length) {
      h += '<ul>';
      p.cycles.forEach(function (c, i) {
        h += '<li><strong>' + esc(t.cycle[i] || '') + ':</strong> ' +
             esc(fmt(t.planted, { p: t.months[c[0] - 1], h: t.months[c[1] - 1] })) + '</li>';
      });
      h += '</ul>';
    } else {
      h += '<div class="fm-muted">' + esc(t.noDates) + '</div>';
    }

    if (MODELED.indexOf(p.crop) === -1) {
      h += '<div class="fm-muted">' + esc(t.noModel) + '</div>';
      return h + '</div>';
    }
    if (noData(p.crop)) {
      // One dataset: no rows for this crop, so no pest model is active for it.
      h += '<div class="fm-muted">' + esc(fmt(t.noData, { crop: cropName(p.crop) })) + '</div>';
      return h + '</div>';
    }
    var usual = ((CTX.usual || {})[p.crop] || {})[String(month)] || [];
    if (usual.length) {
      var head = +$month.value ? t.usual : t.usualAny;
      h += '<div class="mt-1"><strong>' + esc(fmt(head, { month: t.months[month - 1] })) + '</strong> ' +
           '<span class="fm-muted">(' + esc(t.refNote) + ')</span><ul>';
      usual.forEach(function (u) { h += '<li>' + esc(u.pest) + ' — ' + esc(u.share) + '%</li>'; });
      h += '</ul></div>';
    }
    var cells = ((CTX.predictions || {})[p.barangay] || {})[p.crop] || {};
    var picked = +$month.value ? [cells[String(month)]] : Object.keys(cells).map(function (k) { return cells[k]; });
    var count = 0, high = 0, pests = {};
    picked.forEach(function (c) {
      if (!c) return;
      count += c.count; high += c.high;
      Object.keys(c.pests).forEach(function (k) { pests[k] = (pests[k] || 0) + c.pests[k]; });
    });
    var title = fmt(t.preds, { crop: cropName(p.crop), bgy: p.barangay }) +
                (+$month.value ? ' ' + fmt(t.predsMonth, { month: t.months[month - 1] }) : '');
    h += '<div class="mt-1"><strong>' + esc(title) + '</strong><div>';
    if (count) {
      var top = Object.keys(pests).sort(function (a, b) { return pests[b] - pests[a]; })[0];
      h += esc(fmt(t.predsLine, { n: count, high: high, pest: top }));
    } else {
      h += '<span class="fm-muted">' + esc(t.predsNone) + '</span>';
    }
    return h + '</div></div></div>';
  }

  // ── Legend & table ─────────────────────────────────────────────────────────
  function renderLegend() {
    var el = document.getElementById('fmLegend'); if (!el) return;
    var t = T(), crops = (CTX.overview || {}).crops || [], other = 0, html = '';
    crops.forEach(function (c) {
      if (MODELED.indexOf(c.crop) !== -1) {
        html += '<span class="d-inline-flex align-items-center gap-1"><span class="fm-swatch" style="background:' +
                colorOf(c.crop) + '"></span>' + esc(cropName(c.crop)) + ' <span class="text-muted">· ' +
                esc(fmt(t.legendParcels, { n: c.parcels })) +
                (noData(c.crop) ? ' · ' + esc(t.legendNoData) : '') + '</span></span>';
      } else { other += c.parcels; }
    });
    html += '<span class="d-inline-flex align-items-center gap-1"><span class="fm-swatch" style="background:' +
            OTHER_COLOR + '"></span>' + esc(t.other) + ' <span class="text-muted">· ' +
            esc(fmt(t.legendParcels, { n: other })) + '</span></span>';
    el.innerHTML = html;
  }

  function renderTenure() {
    var t = T();
    document.querySelectorAll('#fmTable .fm-tenure').forEach(function (td) {
      var shares = [];
      try { shares = JSON.parse(td.getAttribute('data-tenure') || '[]'); } catch (e) {}
      td.textContent = shares.slice(0, 2).map(function (s) { return s[1] + '% ' + (t.tenure[s[0]] || s[0].toLowerCase()); }).join(', ');
    });
  }

  document.querySelectorAll('#fmTable tbody tr').forEach(function (tr) {
    function go() {
      $bgy.value = tr.getAttribute('data-barangay');
      zoomToBarangay($bgy.value);
      document.getElementById('farmMap').scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
    tr.addEventListener('click', go);
    tr.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); go(); } });
  });

  // ── Cropping calendar ──────────────────────────────────────────────────────
  var calCrop = null;
  function hexToRgb(hex) {
    var n = parseInt(hex.slice(1), 16);
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  }
  function heatCell(value, max, color, tip, count) {
    if (!value) return '<td title="' + esc(tip) + '">·</td>';
    var a = 0.15 + 0.85 * (value / max), rgb = hexToRgb(color);
    var strong = a > 0.55 ? ' cal-strong' : '';
    return '<td class="' + strong.trim() + '" style="background:rgba(' + rgb.join(',') + ',' + a.toFixed(2) + ')" title="' +
           esc(tip) + '">' + esc(num(value, value < 10 ? 1 : 0)) + '</td>';
  }

  function renderCalendar() {
    var table = document.getElementById('calTable'); if (!table) return;
    var t = T(), cal = (CTX.calendars || {})[calCrop];
    if (!cal) { table.innerHTML = ''; return; }
    var color = colorOf(calCrop), nowMonth = new Date().getMonth() + 1;

    var s = fmt(t.calSummary, {
      crop: esc(cropName(calCrop)), n: cal.parcels, ha: num(cal.area_ha, 1),
      pp: cal.peak_planting ? t.months[cal.peak_planting - 1] : '—',
      ph: cal.peak_harvest ? t.months[cal.peak_harvest - 1] : '—'
    });
    var sw = cal.seasons || {};
    s += '<br>' + fmt(t.calSeasons, {
      w: (sw.Wet || {}).cycles || 0, wha: num((sw.Wet || {}).area_ha || 0, 1),
      d: (sw.Dry || {}).cycles || 0, dha: num((sw.Dry || {}).area_ha || 0, 1)
    });
    if (cal.parcels < 20) s += '<br><span class="text-muted">' + esc(fmt(t.calSmall, { n: cal.parcels })) + '</span>';
    document.getElementById('calSummary').innerHTML = s;

    var head = '<thead><tr><th class="cal-row"></th>';
    t.mon.forEach(function (m, i) {
      head += '<th scope="col"' + (i + 1 === nowMonth ? ' aria-current="date"' : '') + '>' + esc(m) + '</th>';
    });
    head += '</tr></thead>';

    var rows = '';
    // Season band
    rows += '<tr class="cal-season"><th class="cal-row" scope="row">' + esc(t.rowSeason) + '</th>';
    for (var m = 1; m <= 12; m++) {
      var wet = m >= 6 && m <= 11;
      rows += '<td class="' + (wet ? 'cal-wet' : 'cal-dry') + '">' + esc(wet ? t.wet : t.dry) + '</td>';
    }
    rows += '</tr>';

    // Rows that measure the same thing share one colour scale, so a small
    // 3rd-crop row never looks as intense as the main one: planted and
    // harvested share a scale, and every "in the field" row shares another.
    function maxOf(lists) {
      return Math.max.apply(null, [].concat.apply([0.0001], lists));
    }
    var flowMax = maxOf([cal.all.planted, cal.all.harvested]);
    var fieldMax = maxOf([cal.all.standing]);
    function row(label, values, counts, max) {
      var r = '<tr><th class="cal-row" scope="row">' + esc(label) + '</th>';
      values.forEach(function (v, i) {
        var tip = counts ? fmt(t.cellTip, { row: label, month: t.months[i], ha: num(v, 2), n: counts[i] })
                         : fmt(t.cellTipHa, { row: label, month: t.months[i], ha: num(v, 2) });
        r += heatCell(v, max, color, tip);
      });
      return r + '</tr>';
    }
    rows += row(t.rowPlanted, cal.all.planted, cal.all.planted_n, flowMax);
    rows += row(t.rowStanding, cal.all.standing, null, fieldMax);
    rows += row(t.rowHarvested, cal.all.harvested, cal.all.harvested_n, flowMax);
    (cal.cycles || []).forEach(function (c, i) {
      if (cal.cycles.length > 1) rows += row(fmt(t.cycleRow, { name: t.cycle[i] || c.name }), c.standing, null, fieldMax);
    });

    var usual = (CTX.usual || {})[calCrop];
    var pestNote = document.getElementById('calPestNote');
    if (usual) {
      rows += '<tr><th class="cal-row" scope="row">' + esc(t.rowPests) + '</th>';
      for (var mm = 1; mm <= 12; mm++) {
        var top = (usual[String(mm)] || [])[0];
        rows += top ? '<td class="cal-pest" title="' + esc(top.pest + ' — ' + top.share + '%') + '">' +
                      esc(top.pest) + '<br><span class="text-muted">' + esc(top.share) + '%</span></td>'
                    : '<td class="cal-pest">·</td>';
      }
      rows += '</tr>';
    }
    if (pestNote) pestNote.classList.toggle('d-none', !usual);
    table.innerHTML = head + '<tbody>' + rows + '</tbody>';
    // Mark the current month's column.
    table.querySelectorAll('tbody tr').forEach(function (tr) {
      var td = tr.children[nowMonth]; if (td) td.classList.add('cal-now');
    });
  }

  function setCalCrop(crop) {
    calCrop = crop;
    document.querySelectorAll('#calCrops .crop-pill').forEach(function (b) {
      var on = b.getAttribute('data-crop') === crop;
      b.classList.toggle('active', on);
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
      b.style.background = on ? colorOf(crop) : '';
      b.style.borderColor = on ? colorOf(crop) : '';
    });
    renderCalendar();
  }
  document.querySelectorAll('#calCrops .crop-pill').forEach(function (b) {
    b.addEventListener('click', function () { setCalCrop(b.getAttribute('data-crop')); });
  });
  var firstPill = document.querySelector('#calCrops .crop-pill');

  // The map is drawn while its tab is visible; recompute its size when the
  // user comes back to it from the calendar.
  var mapTab = document.getElementById('tab-map');
  if (mapTab) mapTab.addEventListener('shown.bs.tab', function () { if (map) map.invalidateSize(); });
  if (location.hash === '#calendar' && window.bootstrap) {
    try { new bootstrap.Tab(document.getElementById('tab-calendar')).show(); } catch (e) {}
  }

  function renderAll() {
    renderLegend();
    renderTenure();
    if (calCrop) renderCalendar();
    if (map) { map.closePopup(); refresh(); }
  }
  document.addEventListener('pestdss:language', renderAll);

  // "Open in Farm Map" from the Predict page passes the prediction's
  // barangay, crop and month; preselect them (only values the lists offer).
  function applyQuery() {
    var q = new URLSearchParams(location.search);
    function pick(sel, value) {
      if (value && [].some.call(sel.options, function (o) { return o.value === value; })) sel.value = value;
    }
    pick($bgy, q.get('barangay'));
    pick($crop, q.get('crop'));
    pick($month, q.get('month'));
  }

  var started = false;
  function start() {
    if (started) return;
    started = true;
    applyQuery();
    initMap();
    bindFloods();
    renderLegend();
    renderTenure();
    if (firstPill) setCalCrop(firstPill.getAttribute('data-crop'));
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();

  // Exposed for tests (tests/test_farm_map.py runs these under node).
  window.__farmMap = { monthsInField: monthsInField, inField: inField, fmt: fmt };
})();
