// Dataset Management pages.
// - admin_datasets.html: wires the shared Import CSV modal (data-* attrs).
// - dataset_view.html: builds the Add/Edit record modal dynamically from the
//   column list JSON island, so one generic template serves every dataset.

// ── Page sections ───────────────────────────────────────────────────────────
// This ONE file serves two templates, so it is split into two functions rather
// than one flat listener.
//
// It used to be flat, with `if (!colsEl) return;` in the middle to skip the
// record-table code on the cards page. That return exited the DOMContentLoaded
// callback itself, so every handler written BELOW it silently never registered
// on the cards page — Remove Dataset, the snapshot "Show all" toggle and the
// restore confirmation were all dead, with an empty console, because a plain
// return throws nothing. Which page a handler belongs to must not depend on
// where it happens to sit in a shared callback.
//
// So: put a cards-page handler in wireDatasetCards, a record-page handler in
// wireRecordTable, and do NOT reintroduce a top-level return in the listener.

// ---- Dataset cards page (admin_datasets.html) ------------------------------
function wireDatasetCards() {
  // ---- Import modal (dataset cards page) ----
  // Display only: the POST target and payload are unchanged. The wording adapts
  // to what the card already knows — whether this dataset currently holds
  // records (a replacement) or is empty/missing (a first import).
  document.querySelectorAll('.ds-import-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      const { key, label, records, exists, columns } = btn.dataset;
      document.getElementById('importForm').action = `/admin/datasets/${key}/import`;
      document.getElementById('importLabel').textContent = label;

      const ctx = document.getElementById('importContext');
      const hasData = exists === '1';
      if (hasData) {
        ctx.className = 'mb-3 small ds-modal-context is-replace';
        ctx.innerHTML =
          `<i class="bi bi-arrow-repeat me-1"></i><strong>Replacing an existing dataset.</strong> `
          + `${Number(records).toLocaleString()} records are in use now. They stay live `
          + `until the new file passes every check, and the current version is backed up first.`;
      } else {
        ctx.className = 'mb-3 small ds-modal-context is-first';
        ctx.innerHTML =
          '<i class="bi bi-stars me-1"></i><strong>First import.</strong> '
          + 'This dataset is currently empty, so there is nothing to replace.';
      }

      document.getElementById('importHint').textContent =
        `The file must have exactly ${columns} columns, in the documented order — `
        + 'export the current dataset first if you want a template.';

      // Keep the file input clean between openings (a stale selection here
      // would silently re-submit the previous file).
      const file = document.getElementById('importFile');
      if (file) file.value = '';
      // ...and with it any verdict about the file that is no longer chosen.
      clearImportPreview();
      const checkBtn = document.getElementById('importCheckBtn');
      if (checkBtn) checkBtn.dataset.key = key;

      new bootstrap.Modal(document.getElementById('importModal')).show();
    });
  });

  // ---- Restore from backup (dataset cards page) ----
  // "Show all" reveals the snapshots past the first ten. Purely a display
  // toggle: every row is already rendered server-side, so nothing is fetched.
  document.querySelectorAll('.js-snap-more').forEach((btn) => {
    btn.addEventListener('click', () => {
      const wrap = document.getElementById(btn.dataset.target);
      if (!wrap) return;
      const extras = wrap.querySelectorAll('.ds-snap-extra');
      const hidden = extras.length && extras[0].classList.contains('d-none');
      extras.forEach((li) => li.classList.toggle('d-none', !hidden));
      btn.textContent = hidden ? btn.dataset.less : btn.dataset.more;
    });
  });

  // ---- Remove dataset (typed confirmation) ----
  // The Remove button is destructive, so the modal requires the dataset's name
  // to be typed before the submit button enables. The same comparison runs
  // server-side in admin.dataset_remove, so this is a usability guard, not the
  // security boundary.
  const removeModalEl = document.getElementById('removeModal');
  if (removeModalEl) {
    const removeForm = document.getElementById('removeForm');
    const confirmInput = document.getElementById('removeConfirm');
    const submitBtn = document.getElementById('removeSubmit');
    const hint = document.getElementById('removeHint');
    let expected = '';

    const syncSubmit = () => {
      const typed = confirmInput.value.trim();
      const ok = typed.toLowerCase() === expected.toLowerCase();
      submitBtn.disabled = !ok;
      if (!typed) {
        hint.textContent = 'The name must match exactly.';
        hint.className = 'form-text';
      } else if (ok) {
        hint.textContent = 'Name matches.';
        hint.className = 'form-text text-success';
      } else {
        hint.textContent = 'That does not match the dataset name yet.';
        hint.className = 'form-text text-danger';
      }
    };

    confirmInput.addEventListener('input', syncSubmit);

    document.querySelectorAll('.ds-remove-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        const { key, label, records, snapshots } = btn.dataset;
        expected = label;
        removeForm.action = '/admin/datasets/' + key + '/remove';
        document.getElementById('removeLabel').textContent = label;
        document.getElementById('removeExpect').textContent = label;
        const n = parseInt(snapshots, 10) || 0;
        document.getElementById('removeContext').textContent =
          label + ' currently holds ' + records + ' records. ' +
          (n
            ? 'It already has ' + n + ' backup' + (n === 1 ? '' : 's') +
              '; one more is taken now, of the file as it stands.'
            : 'It has no backups yet, so the snapshot taken now will be its first.');
        confirmInput.value = '';
        syncSubmit();
        new bootstrap.Modal(removeModalEl).show();
      });
    });
  }

  // Confirm before restoring. The snapshot is named by DATE, SIZE and the
  // collision marker in its filename, because several snapshots can share the
  // same second and would otherwise be indistinguishable in this dialog.
  document.querySelectorAll('.js-restore-form').forEach((form) => {
    form.addEventListener('submit', (ev) => {
      const d = form.dataset;
      const ok = window.confirm(
        'Restore ' + d.label + ' from the backup taken ' + d.when + '?\n\n' +
        'Backup file: ' + d.file + '\n' +
        'Size: ' + d.size + ' KB\n\n' +
        'This replaces the dataset currently in use. The current file is ' +
        'saved as a new backup first, so this can be undone.');
      if (!ok) ev.preventDefault();
    });
  });

  wireImportPreview();
}

// ---- Check file first (dry run) ----
//
// Asks the server what an import WOULD do, and shows it. The endpoint writes
// nothing: no backup, no dataset, no state file, no rejected-rows report, and
// it takes no pipeline lock. So this can be pressed as often as you like, and
// Import remains its own deliberate click -- nothing is imported because you
// looked at it.
function clearImportPreview() {
  const box = document.getElementById('importPreview');
  if (!box) return;
  box.className = 'mt-2 d-none';
  box.innerHTML = '';
}

function showImportPreview(tone, html) {
  const box = document.getElementById('importPreview');
  if (!box) return;
  box.className = `mt-2 alert alert-${tone} py-2 px-3 small mb-0`;
  box.innerHTML = html;
}

function wireImportPreview() {
  const btn = document.getElementById('importCheckBtn');
  if (!btn || btn.dataset.wired === '1') return;
  btn.dataset.wired = '1';

  btn.addEventListener('click', async () => {
    const key = btn.dataset.key;
    const input = document.getElementById('importFile');
    const file = input && input.files && input.files[0];
    if (!key || !file) {
      showImportPreview('warning', 'Choose a CSV file first, then check it.');
      return;
    }

    const body = new FormData();
    body.append('file', file);
    btn.disabled = true;
    showImportPreview('light border', 'Checking the file…');
    try {
      const doFetch = window.PestCSRF ? window.PestCSRF.fetch : fetch;
      const resp = await doFetch(`/admin/datasets/${key}/preview`, {
        method: 'POST', body, credentials: 'same-origin',
      });
      const data = await resp.json();
      renderImportPreview(data);
    } catch (e) {
      showImportPreview('warning',
        'The file could not be checked just now. You can still import it — '
        + 'the import runs the same validation and changes nothing until it passes.');
    } finally {
      btn.disabled = false;
    }
  });
}

function renderImportPreview(data) {
  const esc = (s) => String(s === null || s === undefined ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

  if (!data || data.ok !== true) {
    // A structural refusal is the same one the import itself would give, so it
    // is reported as a refusal, not as a hiccup.
    showImportPreview('danger',
      '<strong>This file would be rejected.</strong>'
      + `<div class="mt-1">${esc((data && data.error) || 'The file could not be read.')}</div>`
      + '<div class="text-muted mt-1">Nothing was changed — this was only a check.</div>');
    return;
  }

  const n = (v) => Number(v || 0).toLocaleString();
  const lines = [
    `<div><strong>${n(data.uploaded_rows)}</strong> rows in the file.</div>`,
    `<div><strong>${n(data.would_keep)}</strong> would be kept, `
    + `<strong>${n(data.would_reject)}</strong> would be rejected.</div>`,
  ];
  if (data.rows_corrected) {
    lines.push(`<div>${n(data.rows_corrected)} would be cleaned up `
      + '(spacing, label spelling, number formats).</div>');
  }
  if (!data.would_commit) {
    lines.unshift('<strong>This file would be rejected: no valid rows.</strong>');
  }
  // WHY they would be rejected, grouped. Same reading the card shows after a
  // real import, from the same server-side summary.
  const rr = data.rejection_reasons;
  if (rr && rr.reasons && rr.reasons.length) {
    const items = rr.reasons.map((r) => {
      const eg = r.example_row ? ` <span class="text-muted">· e.g. row ${esc(r.example_row)}</span>` : '';
      return `<li><strong>${n(r.count)}</strong> ${esc(r.reason)}${eg}</li>`;
    }).join('');
    lines.push(`<div class="mt-1">Why rows would be rejected:</div><ul class="mb-0">${items}</ul>`);
    if (rr.total_reasons > rr.shown) {
      lines.push(`<div class="text-muted">Showing the ${n(rr.shown)} most common of `
        + `${n(rr.total_reasons)} reasons.</div>`);
    }
  }
  lines.push('<div class="text-muted mt-1">Nothing has changed yet. '
    + 'Press Import to apply it.</div>');
  showImportPreview(data.would_commit ? 'success' : 'danger', lines.join(''));
}

// ---- Record table (dataset_view.html) --------------------------------------
function wireRecordTable() {
  // Local guard, and it must STAY local: returning here skips this page section
  // only. The cards page has no #dataset-columns island, so this is the normal
  // path there, not an error.
  const colsEl = document.getElementById('dataset-columns');
  if (!colsEl) return;

  const columns = JSON.parse(colsEl.textContent);
  const rows    = JSON.parse(document.getElementById('dataset-rows').textContent);
  const config  = JSON.parse(document.getElementById('dataset-config').textContent);
  const rowByIdx = Object.fromEntries(rows.map((r) => [String(r.idx), r]));

  const modalEl   = document.getElementById('rowModal');
  const form      = document.getElementById('rowForm');
  const sectionsEl = document.getElementById('rowSections');
  const title     = document.getElementById('rowModalTitle');
  const subtitle  = document.getElementById('rowModalSubtitle');
  const saveBtn   = document.getElementById('rowSaveBtn');

  // ---- Presentation config -------------------------------------------------
  // These option lists MIRROR the Python source of truth for display only — no
  // backend contract is changed here (inputs still submit col_<i> values, and
  // the server re-derives all generated features on save):
  //   Pests   -> src/pest_taxonomy.CROP_OUTBREAKS  (Pest + Disease per crop)
  //   Stages  -> feature_engineering.GROWTH_STAGE_ORDER / build_crop_datasets
  //              MANGO_STAGES / EGGPLANT_STAGES
  const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July',
    'August', 'September', 'October', 'November', 'December'];
  const STAGES = {
    rice:     ['Vegetative', 'Tillering', 'Booting', 'Heading', 'Flowering', 'Ripening'],
    mango:    ['Vegetative', 'Flowering', 'Fruiting', 'Harvesting'],
    eggplant: ['Transplanting', 'Vegetative', 'Flowering', 'Fruiting', 'Harvesting'],
  };
  const PESTS = {
    rice:     ['Bacterial Leaf Blight', 'Brown Planthopper', 'Leaf Folder',
               'Rice Blast', 'Rice Tungro', 'Stem Borer'],
    mango:    ['Anthracnose', 'Fruit Fly', 'Mealybugs', 'Powdery Mildew', 'Sooty Mold'],
    eggplant: ['Aphids', 'Bacterial Wilt', 'Cercospora Leaf Spot', 'Fruit Borer',
               'Phomopsis Blight'],
  };
  const SEVERITY = [['0', 'Low'], ['1', 'Moderate'], ['2', 'High']];
  const CROP_LABEL = { rice: 'Rice', mango: 'Mango', eggplant: 'Eggplant' };
  const IS_CROP = Object.prototype.hasOwnProperty.call(CROP_LABEL, config.key);

  // Section catalogue (rendered in this order; empty sections are skipped).
  const SECTIONS = [
    { id: 'basic',    title: 'Basic Information',  icon: 'bi-info-circle' },
    { id: 'weather',  title: 'Weather Information', icon: 'bi-cloud-sun' },
    { id: 'meta',     title: 'Dataset Metadata',   icon: 'bi-tag' },
    { id: 'generated', title: 'Generated Features', icon: 'bi-cpu', readonly: true,
      note: 'These values are generated automatically when a dataset is imported (and re-derived when you save a record) — they cannot be edited here.' },
    { id: 'identification', title: 'Identification', icon: 'bi-card-text' },
    { id: 'wtemp',    title: 'Temperature',        icon: 'bi-thermometer-half' },
    { id: 'moisture', title: 'Moisture',           icon: 'bi-droplet' },
    { id: 'wind',     title: 'Wind',               icon: 'bi-wind' },
    { id: 'other',    title: 'Additional Fields',  icon: 'bi-three-dots', collapsible: true },
  ];

  // Field descriptors for the ML training datasets (rice / mango / eggplant).
  const CROP_FIELDS = {
    Year:         { label: 'Year', section: 'basic', type: 'number', required: true, help: 'Calendar year of the record.' },
    Month:        { label: 'Month', section: 'basic', type: 'month', required: true },
    Pest:         { label: 'Pest / Disease', section: 'basic', type: 'pest', required: true, help: 'Observed pest or disease.' },
    Growth_Stage: { label: 'Growth Stage', section: 'basic', type: 'stage', required: true, help: 'Crop development stage.' },
    Area_Affected:{ label: 'Area Affected (ha)', section: 'basic', type: 'number', min: 0, help: 'Estimated affected area in hectares.' },
    severity:     { label: 'Severity', section: 'basic', type: 'severity', required: true, help: 'Historical outbreak severity.' },
    Crop:         { label: 'Crop', section: 'basic', type: 'crop' },
    temp:         { label: 'Temperature (°C)', section: 'weather', type: 'number' },
    tempmax:      { label: 'Maximum Temperature (°C)', section: 'weather', type: 'number' },
    tempmin:      { label: 'Minimum Temperature (°C)', section: 'weather', type: 'number' },
    humidity:     { label: 'Humidity (%)', section: 'weather', type: 'number', min: 0, max: 100, help: 'Relative humidity (0–100%).' },
    rainfall:     { label: 'Rainfall (mm)', section: 'weather', type: 'number', min: 0, help: 'Monthly rainfall total in millimetres.' },
    is_real:      { label: 'Real Historical Data', section: 'meta', type: 'toggle', help: 'Is this a real recorded observation?' },
    source:       { label: 'Source', section: 'meta', type: 'text', help: 'Where the record came from.' },
    label_source: { label: 'Label Source', section: 'meta', type: 'text', help: 'How the pest / severity label was assigned.' },
    generation_method: { label: 'Generation Method', section: 'meta', type: 'text' },
    synthetic_reason:  { label: 'Synthetic Data Reason', section: 'meta', type: 'text', help: 'Left blank for real records.' },
    temp_range:       { label: 'Temp Range (°C)', section: 'generated', type: 'generated' },
    humidity_risk:    { label: 'Humidity Risk', section: 'generated', type: 'generated' },
    season:           { label: 'Season', section: 'generated', type: 'generated' },
    growth_stage_enc: { label: 'Growth Stage Encoding', section: 'generated', type: 'generated' },
    pest_label:       { label: 'Pest Label', section: 'generated', type: 'generated' },
  };

  // Friendly labels for the analytics-only Weather dataset (33 columns); any
  // column without an entry falls back to a prettified label in "Additional".
  const WEATHER_FIELDS = {
    name:        { label: 'Location', section: 'identification', type: 'text' },
    datetime:    { label: 'Date', section: 'identification', type: 'text', help: 'Format: YYYY-MM-DD' },
    conditions:  { label: 'Conditions', section: 'identification', type: 'text' },
    description: { label: 'Description', section: 'identification', type: 'text' },
    tempmax:     { label: 'Maximum Temperature', section: 'wtemp', type: 'number' },
    tempmin:     { label: 'Minimum Temperature', section: 'wtemp', type: 'number' },
    temp:        { label: 'Temperature', section: 'wtemp', type: 'number' },
    feelslikemax:{ label: 'Feels Like (Max)', section: 'wtemp', type: 'number' },
    feelslikemin:{ label: 'Feels Like (Min)', section: 'wtemp', type: 'number' },
    feelslike:   { label: 'Feels Like', section: 'wtemp', type: 'number' },
    humidity:    { label: 'Humidity (%)', section: 'moisture', type: 'number', min: 0, max: 100 },
    dew:         { label: 'Dew Point', section: 'moisture', type: 'number' },
    precip:      { label: 'Precipitation', section: 'moisture', type: 'number', min: 0 },
    precipcover: { label: 'Precipitation Cover', section: 'moisture', type: 'number' },
    windspeed:   { label: 'Wind Speed', section: 'wind', type: 'number' },
    windgust:    { label: 'Wind Gust', section: 'wind', type: 'number' },
    winddir:     { label: 'Wind Direction', section: 'wind', type: 'number' },
    // Long-tail fields — friendly labels, kept in the collapsible "Additional".
    precipprob:  { label: 'Precipitation Probability', section: 'other', type: 'number' },
    preciptype:  { label: 'Precipitation Type', section: 'other', type: 'text' },
    snow:        { label: 'Snow', section: 'other', type: 'number' },
    snowdepth:   { label: 'Snow Depth', section: 'other', type: 'number' },
    sealevelpressure: { label: 'Sea Level Pressure', section: 'other', type: 'number' },
    cloudcover:  { label: 'Cloud Cover', section: 'other', type: 'number' },
    visibility:  { label: 'Visibility', section: 'other', type: 'number' },
    solarradiation: { label: 'Solar Radiation', section: 'other', type: 'number' },
    solarenergy: { label: 'Solar Energy', section: 'other', type: 'number' },
    uvindex:     { label: 'UV Index', section: 'other', type: 'number' },
    severerisk:  { label: 'Severe Risk', section: 'other', type: 'number' },
    sunrise:     { label: 'Sunrise', section: 'other', type: 'text' },
    sunset:      { label: 'Sunset', section: 'other', type: 'text' },
    moonphase:   { label: 'Moon Phase', section: 'other', type: 'number' },
    icon:        { label: 'Icon', section: 'other', type: 'text' },
    stations:    { label: 'Stations', section: 'other', type: 'text' },
  };

  function prettify(name) {
    return name
      .replace(/([a-z])([A-Z])/g, '$1 $2')
      .replace(/[_-]+/g, ' ')
      .replace(/\b\w/g, (c) => c.toUpperCase());
  }

  function descriptorFor(col) {
    if (IS_CROP && CROP_FIELDS[col]) return CROP_FIELDS[col];
    if (!IS_CROP && WEATHER_FIELDS[col]) return WEATHER_FIELDS[col];
    return { label: prettify(col), section: IS_CROP ? 'meta' : 'other', type: 'text' };
  }

  // ---- Input builders ------------------------------------------------------

  function el(tag, cls, attrs) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (attrs) Object.entries(attrs).forEach(([k, v]) => n.setAttribute(k, v));
    return n;
  }

  function buildControl(col, i, d, value) {
    const name = `col_${i}`;
    const id = `fld_${i}`;
    const v = value != null ? value : '';

    if (d.type === 'month') {
      const s = el('select', 'form-select form-select-sm', { name, id });
      s.appendChild(new Option('— Select month —', ''));
      MONTHS.forEach((mn, k) => {
        const opt = new Option(`${k + 1} — ${mn}`, String(k + 1));
        if (String(v) === String(k + 1)) opt.selected = true;
        s.appendChild(opt);
      });
      return s;
    }
    if (d.type === 'stage') {
      const s = el('select', 'form-select form-select-sm', { name, id });
      s.appendChild(new Option('— Select stage —', ''));
      (STAGES[config.key] || []).forEach((st) => {
        const opt = new Option(st, st);
        if (v === st) opt.selected = true;
        s.appendChild(opt);
      });
      return s;
    }
    if (d.type === 'severity') {
      const s = el('select', 'form-select form-select-sm', { name, id });
      s.appendChild(new Option('— Select severity —', ''));
      SEVERITY.forEach(([val, lab]) => {
        const opt = new Option(`${val} — ${lab}`, val);
        if (String(v) === val) opt.selected = true;
        s.appendChild(opt);
      });
      return s;
    }
    if (d.type === 'pest') {
      const wrap = el('div');
      const input = el('input', 'form-control form-control-sm',
        { name, id, list: `${id}_list`, autocomplete: 'off', placeholder: 'Type to search…' });
      input.value = v;
      const dl = el('datalist', null, { id: `${id}_list` });
      (PESTS[config.key] || []).forEach((p) => dl.appendChild(new Option(p, p)));
      wrap.append(input, dl);
      return wrap;
    }
    if (d.type === 'toggle') {
      const group = el('div', 'btn-group btn-group-sm ds-toggle', { role: 'group' });
      const on = String(v) === '1';
      [['1', 'Yes', 'success'], ['0', 'No', 'secondary']].forEach(([val, lab, color], k) => {
        const rid = `${id}_${val}`;
        const radio = el('input', 'btn-check', { type: 'radio', name, id: rid, value: val });
        // Default to "No" on Add (no value yet); reflect data on Edit.
        if ((value == null && val === '0') || (value != null && (on ? val === '1' : val === '0'))) {
          radio.checked = true;
        }
        const label = el('label', `btn btn-outline-${color}`, { for: rid });
        label.textContent = lab;
        group.append(radio, label);
      });
      return group;
    }
    if (d.type === 'crop') {
      const input = el('input', 'form-control form-control-sm ds-readonly',
        { name, id, readonly: 'readonly' });
      input.value = value != null ? v : (CROP_LABEL[config.key] || '');
      return input;
    }
    if (d.type === 'generated') {
      const input = el('input', 'form-control form-control-sm ds-generated',
        { name, id, readonly: 'readonly', placeholder: 'Auto-generated', tabindex: '-1' });
      input.value = v;
      return input;
    }
    // default: free-text (numbers are validated as text to preserve exact values)
    const input = el('input', 'form-control form-control-sm',
      { type: 'text', name, id, autocomplete: 'off' });
    input.value = v;
    if (d.type === 'number') input.setAttribute('inputmode', 'decimal');
    return input;
  }

  function buildField(col, i, d, value) {
    const wrap = el('div', 'col-md-6 ds-field');
    const label = el('label', 'form-label fw-semibold small mb-1', { for: `fld_${i}` });
    label.textContent = d.label;
    if (d.required) label.appendChild(el('span', 'text-danger ms-1')).textContent = '*';
    wrap.appendChild(label);
    wrap.appendChild(buildControl(col, i, d, value));
    if (d.help) {
      const help = el('div', 'form-text ds-help');
      help.textContent = d.help;
      wrap.appendChild(help);
    }
    wrap.appendChild(el('div', 'invalid-feedback d-block ds-error'));
    return wrap;
  }

  // ---- Validation (client-side; the server remains authoritative) ----------

  function fieldError(d, raw) {
    const val = (raw == null ? '' : String(raw)).trim();
    if (d.required && val === '') return 'This field is required.';
    if (val === '') return '';                       // optional + empty is fine
    if (d.type === 'number') {
      if (isNaN(Number(val))) return 'Must be a number.';
      const n = Number(val);
      if (d.min != null && n < d.min) return `Cannot be less than ${d.min}.`;
      if (d.max != null && n > d.max) return `Must be between ${d.min ?? 0} and ${d.max}.`;
    }
    return '';
  }

  function currentValue(i) {
    const node = form.querySelector(`[name="col_${i}"]:checked`)
      || form.querySelector(`[name="col_${i}"]`);
    return node ? node.value : '';
  }

  let fieldIndex = [];   // [{i, col, d}] for the currently open record

  function validateAll() {
    let ok = true;
    fieldIndex.forEach(({ i, d }) => {
      const control = form.querySelector(`#fld_${i}`) || form.querySelector(`[name="col_${i}"]`);
      const box = control && control.closest('.ds-field');
      if (!box) return;
      let msg = fieldError(d, currentValue(i));
      // cross-field: tempmax must be >= tempmin (when both present & numeric)
      if (!msg && (d.label || '').startsWith('Maximum Temperature')) {
        const tmin = fieldIndex.find((f) => (f.d.label || '').startsWith('Minimum Temperature'));
        const a = Number(currentValue(i));
        const b = tmin ? Number(currentValue(tmin.i)) : NaN;
        if (!isNaN(a) && !isNaN(b) && a < b) msg = 'Maximum must be ≥ minimum temperature.';
      }
      const errEl = box.querySelector('.ds-error');
      const input = box.querySelector('.form-control, .form-select');
      if (msg) {
        ok = false;
        if (input) input.classList.add('is-invalid');
        if (errEl) errEl.textContent = msg;
      } else {
        if (input) input.classList.remove('is-invalid');
        if (errEl) errEl.textContent = '';
      }
    });
    saveBtn.disabled = !ok;
    return ok;
  }

  // ---- Assemble the sectioned form -----------------------------------------

  function buildForm(values) {
    sectionsEl.replaceChildren();
    fieldIndex = [];
    const buckets = {};
    columns.forEach((col, i) => {
      const d = descriptorFor(col);
      (buckets[d.section] = buckets[d.section] || []).push({ col, i, d });
      fieldIndex.push({ col, i, d });
    });

    SECTIONS.forEach((sec) => {
      const items = buckets[sec.id];
      if (!items || !items.length) return;
      const card = el('div', 'card border ds-section mb-3');
      const header = el('div', 'card-header bg-white d-flex align-items-center gap-2');
      header.appendChild(el('i', `bi ${sec.icon} text-success`));
      header.appendChild(el('span', 'fw-bold')).textContent = sec.title;
      if (sec.collapsible) {
        const btn = el('button', 'btn btn-sm btn-link text-muted ms-auto p-0',
          { type: 'button', 'data-bs-toggle': 'collapse', 'data-bs-target': `#sec_${sec.id}` });
        btn.textContent = `${items.length} fields`;
        header.appendChild(btn);
      }
      card.appendChild(header);
      const bodyWrap = el('div', sec.collapsible ? 'collapse' : '', { id: `sec_${sec.id}` });
      const body = el('div', 'card-body');
      if (sec.note) {
        const note = el('div', 'alert alert-light border small d-flex align-items-start gap-2 mb-3 ds-section-note');
        note.appendChild(el('i', 'bi bi-magic text-success mt-1'));
        note.appendChild(el('span')).textContent = sec.note;
        body.appendChild(note);
      }
      const grid = el('div', 'row g-3');
      items.forEach(({ col, i, d }) => grid.appendChild(buildField(col, i, d, values ? values[i] : null)));
      body.appendChild(grid);
      bodyWrap.appendChild(body);
      card.appendChild(bodyWrap);
      sectionsEl.appendChild(card);
    });

    // Live validation
    sectionsEl.querySelectorAll('input, select').forEach((n) => {
      n.addEventListener('input', validateAll);
      n.addEventListener('change', validateAll);
    });
    validateAll();
  }

  function openRowModal(mode, idx) {
    if (mode === 'add') {
      title.textContent = 'Add Record';
      subtitle.textContent = `${config.label || ''}`.trim();
      form.action = `/admin/datasets/${config.key}/rows/add`;
      buildForm(null);
    } else {
      const row = rowByIdx[String(idx)];
      if (!row) return;
      title.textContent = `Edit Record #${idx + 1}`;
      subtitle.textContent = `${config.label || ''}`.trim();
      form.action = `/admin/datasets/${config.key}/rows/${idx}/edit?page=${config.page}`;
      buildForm(row.values);
    }
    new bootstrap.Modal(modalEl).show();
  }

  // Block submit if client validation fails (server still validates too).
  form.addEventListener('submit', (ev) => {
    if (!validateAll()) {
      ev.preventDefault();
      const firstBad = sectionsEl.querySelector('.is-invalid');
      if (firstBad) firstBad.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  });

  const addBtn = document.getElementById('addRowBtn');
  if (addBtn) addBtn.addEventListener('click', () => openRowModal('add'));

  document.querySelectorAll('.row-edit-btn').forEach((btn) => {
    btn.addEventListener('click', () =>
      openRowModal('edit', parseInt(btn.dataset.rowIdx, 10)));
  });

  document.querySelectorAll('.row-delete-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      const idx = parseInt(btn.dataset.rowIdx, 10);
      document.getElementById('deleteRowForm').action =
        `/admin/datasets/${config.key}/rows/${idx}/delete?page=${config.page}`;
      document.getElementById('deleteRowNum').textContent = `#${idx + 1}`;
      new bootstrap.Modal(document.getElementById('deleteRowModal')).show();
    });
  });
}

// ── Pipeline status (cards page only) ───────────────────────────────────────
// Its own function for the reason spelled out at the top of this file: which
// page a handler belongs to must not depend on where it sits in a shared
// callback.
//
// WHAT IT DOES, AND WHAT IT DELIBERATELY DOES NOT
//  * Polls /admin/datasets/pipeline-status ONLY while a pipeline holds the lock
//    (#dsPipelineRoot data-running="1"). An idle page makes no requests at all.
//  * Swaps in markup the SERVER rendered from the same Jinja macros as the first
//    paint. It builds no HTML of its own, so a repaint cannot drift from the
//    page it repaints.
//  * When the lock frees, reloads ONCE. That is the final read: every card
//    settles into candidate-ready or blocked, and the Import buttons and the
//    running banner Stage 4 disabled come back from the server's own render
//    rather than from a second copy of their markup here.
function wirePipelineStatus() {
  const root = document.getElementById('dsPipelineRoot');
  if (!root) return;                       // not the cards page

  // "Show all N reasons" -- delegated, so it keeps working after a repaint
  // replaces the button it was bound to.
  document.addEventListener('click', (ev) => {
    const btn = ev.target.closest('[data-pipe-more]');
    if (!btn) return;
    const list = document.querySelector(
      `[data-pipe-reasons="${btn.dataset.pipeMore}"]`);
    if (!list) return;
    const open = list.classList.toggle('d-none') === false;
    btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    btn.textContent = open ? btn.dataset.less : btn.dataset.more;
  });

  if (root.dataset.running !== '1') return;   // idle: stay silent

  const url = root.dataset.statusUrl;
  const INTERVAL_MS = 5000;
  let timer = null;

  function swap(key, html) {
    const line = document.querySelector(`[data-pipe-line="${key}"]`);
    if (line && html.line) line.outerHTML = html.line;
    // The outcome strip: what each system last produced. Server-rendered from
    // the same macro as the first paint, like everything else swapped here.
    const outcomes = document.querySelector(`[data-pipe-outcomes="${key}"]`);
    if (outcomes && html.outcomes) outcomes.outerHTML = html.outcomes;
    const links = document.querySelector(`[data-pipe-links="${key}"]`);
    if (links && html.links) links.outerHTML = html.links;
    // Only the two Phase 3 rows are replaced; the five import rows are the
    // server's record of the import itself and never change mid-run.
    const card = document.querySelector(`[data-ds-card="${key}"]`);
    const list = card && card.querySelector('.ds-pipe');
    if (list && html.stages) {
      list.querySelectorAll('[data-pipe-extra]').forEach((li) => li.remove());
      list.insertAdjacentHTML('beforeend', html.stages);
    }
  }

  function stop() { if (timer) { clearTimeout(timer); timer = null; } }

  async function poll() {
    let payload;
    try {
      const r = await fetch(url, { headers: { 'X-Requested-With': 'XMLHttpRequest' },
                                   credentials: 'same-origin' });
      // 401/403 arrive as JSON (the route is in _JSON_POLL_PREFIXES). A lost
      // session will not come back by asking again every five seconds.
      if (r.status === 401 || r.status === 403) { stop(); return; }
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      payload = await r.json();
    } catch (e) {
      // A transient failure must not freeze the page on stale text forever,
      // nor spin: try again on the normal schedule.
      timer = setTimeout(poll, INTERVAL_MS);
      return;
    }
    if (!payload.running) {                 // the lock freed: settle once
      stop();
      window.location.reload();
      return;
    }
    Object.entries(payload.crops || {}).forEach(([key, view]) => {
      if (view && view.html) swap(key, view.html);
    });
    timer = setTimeout(poll, INTERVAL_MS);
  }

  timer = setTimeout(poll, INTERVAL_MS);
}

document.addEventListener('DOMContentLoaded', () => {
  wireDatasetCards();
  wireRecordTable();
  wirePipelineStatus();
});
