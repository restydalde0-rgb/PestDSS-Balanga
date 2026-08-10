// Dataset Intelligence page (admin_dataset_intelligence.html).
// A read-only dataset HEALTH report answering one question: is this dataset
// ready for model training? One dataset at a time via the chip selector; its
// analysis is fetched from GET /admin/datasets/<key>/profile and rendered into
// the single #diSections container. Every number comes from the server-side
// profiler (app/dataset_profile.py) — nothing is estimated here. The readiness
// verdict, limitations and recommended actions are DERIVED, in the browser,
// purely from that payload (no new metric is invented).
//
// Scope boundary: descriptive statistics, distributions, correlation, outliers,
// class balance and seasonality belong to Data Understanding (eda_dashboard.js)
// and are only cross-linked from here.
document.addEventListener('DOMContentLoaded', () => {
  const root = document.getElementById('diRoot');
  if (!root) return;   // not on the Intelligence page

  const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July',
    'August', 'September', 'October', 'November', 'December'];

  // ── Small DOM helpers ──────────────────────────────────────────────────────
  function chip(text, cls) {
    const el = document.createElement('span');
    el.className = `badge ${cls || 'bg-secondary-subtle text-secondary border'}`;
    el.textContent = text;
    return el;
  }

  function fillChips(container, values, cls) {
    if (!container) return;
    container.replaceChildren();
    if (values === null || values === undefined) {
      container.appendChild(chip('N/A', 'bg-light text-muted border'));
      return;
    }
    if (!values.length) {
      container.appendChild(chip('None recorded', 'bg-light text-muted border'));
      return;
    }
    values.forEach((v) => container.appendChild(chip(String(v), cls)));
  }

  function barClass(pct) {
    if (pct >= 95) return 'bg-success';
    if (pct >= 80) return 'bg-warning';
    return 'bg-danger';
  }

  function fmt(v) {
    return (v === null || v === undefined || v === '') ? '—' : String(v);
  }

  function button(href, label, cls, icon) {
    const a = document.createElement('a');
    a.href = href;
    a.className = `btn btn-sm ${cls} d-inline-flex align-items-center gap-1`;
    const i = document.createElement('i');
    i.className = `bi ${icon}`;
    a.appendChild(i);
    a.appendChild(document.createTextNode(' ' + label));
    return a;
  }

  // ── Render the profiler payload onto the static markup ─────────────────────
  function render(scope, data) {
    const p = data.profile;

    // Profile tiles.
    scope.querySelectorAll('[data-intel]').forEach((el) => {
      el.textContent = fmt(p[el.dataset.intel]);
    });
    const brgyEl = scope.querySelector('[data-intel="n_barangays"]');
    if (brgyEl && p.n_barangays === null) brgyEl.textContent = 'N/A';
    const pestEl = scope.querySelector('[data-intel="n_pest_classes"]');
    if (pestEl && p.n_pest_classes === null) pestEl.textContent = 'N/A';

    // Quality bars (reset previous colour before re-applying on dataset switch).
    ['completeness', 'validity', 'consistency', 'uniqueness'].forEach((k) => {
      const pct = data.quality[k];
      const label = scope.querySelector(`[data-intel-pct="${k}"]`);
      if (label) label.textContent = `${pct}%`;
      const bar = scope.querySelector(`[data-intel-bar="${k}"]`);
      if (bar) {
        bar.style.width = `${pct}%`;
        bar.classList.remove('bg-success', 'bg-warning', 'bg-danger');
        bar.classList.add(barClass(pct));
        bar.setAttribute('role', 'progressbar');
        bar.setAttribute('aria-valuenow', String(pct));
        bar.setAttribute('aria-valuemin', '0');
        bar.setAttribute('aria-valuemax', '100');
      }
    });
    // Coverage chips.
    const c = data.coverage;
    fillChips(scope.querySelector('[data-intel-chips="years"]'), c.years,
      'bg-success-subtle text-success border border-success');
    fillChips(scope.querySelector('[data-intel-chips="months"]'),
      c.months === null ? null : c.months.map((m) => MONTHS[m - 1] || m),
      'bg-info-subtle text-info border border-info');
    fillChips(scope.querySelector('[data-intel-chips="pests"]'), c.pests,
      'bg-danger-subtle text-danger border border-danger');
    fillChips(scope.querySelector('[data-intel-chips="stages"]'), c.stages,
      'bg-warning-subtle text-warning border border-warning');
    fillChips(scope.querySelector('[data-intel-chips="barangays"]'), c.barangays,
      'bg-primary-subtle text-primary border border-primary');
    fillChips(scope.querySelector('[data-intel-chips="varieties"]'), c.varieties,
      'bg-secondary-subtle text-secondary border border-secondary');
    const note = scope.querySelector('.ds-intel-brgy-note');
    if (note) {
      const show = c.barangay_note === 'official_records'
        && ((c.barangays || []).length || (c.varieties || []).length);
      note.classList.toggle('d-none', !show);
    }

    // Descriptive statistics are NOT rendered here — Data Understanding owns
    // them (EDA section 2), in full, for every numeric column.

    // Column dictionary.
    const tbody = scope.querySelector('[data-intel-dict]');
    if (tbody) {
      tbody.replaceChildren();
      data.dictionary.forEach((col) => {
        const tr = document.createElement('tr');
        const cells = [['code', col.name], ['strong', col.friendly],
          ['span', col.description], ['span', col.dtype], null, null];
        cells.forEach((cell, i) => {
          const td = document.createElement('td');
          if (i === 4) {
            td.appendChild(chip(col.required ? 'Yes' : 'No',
              col.required ? 'bg-success-subtle text-success border border-success'
                           : 'bg-light text-muted border'));
          } else if (i === 5) {
            const b = chip(col.ml_used ? 'Yes' : 'No',
              col.ml_used ? 'bg-info-subtle text-info border border-info'
                          : 'bg-light text-muted border');
            b.title = col.ml_role;
            td.appendChild(b);
            const role = document.createElement('div');
            role.className = 'text-muted ds-intel-role';
            role.textContent = col.ml_role;
            td.appendChild(role);
          } else {
            const node = document.createElement(cell[0]);
            node.textContent = cell[1];
            td.appendChild(node);
          }
          tr.appendChild(td);
        });
        tbody.appendChild(tr);
      });
    }
  }

  // ── Health sections rendered from the payload ─────────────────────────────
  // Each answers a readiness question: did it pass validation, what is missing,
  // what is duplicated — and what that means for training.

  function el(tag, cls, html) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (html !== undefined && html !== null) n.innerHTML = html;
    return n;
  }
  function esc(v) {
    return String(v === null || v === undefined ? '' : v)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  }
  function verdict(tone, icon, title, detail) {
    return el('div', `next-action tone-${tone}`,
      `<i class="bi ${icon} na-icon"></i><div><strong>${esc(title)}</strong> — ${detail}</div>`);
  }
  function impact(html) {
    return el('div', 'di-impact small mt-2',
      `<i class="bi bi-arrow-return-right me-1"></i>${html}`);
  }

  // 3 · Validation Status — outcome of the import pipeline + a live re-check.
  function renderValidation(data) {
    const box = document.getElementById('di-validation-body');
    if (!box) return;
    const v = data.validation;
    box.replaceChildren();

    const failed = (v.status || '').toLowerCase().includes('fail');
    const invalid = v.invalid_rows_now || 0;
    if (failed) {
      box.appendChild(verdict('danger', 'bi-x-octagon', 'Last import rejected',
        esc(v.error || 'The uploaded file did not pass validation, so the previous dataset is still in use.')));
    } else if (invalid > 0) {
      box.appendChild(verdict('warning', 'bi-exclamation-triangle',
        `${invalid} row(s) no longer pass validation`,
        'These were edited after the import, or the rules changed. Training is not blocked, but those rows are unreliable.'));
    } else {
      box.appendChild(verdict('success', 'bi-check-circle', 'Passing validation',
        'Every row in the file on disk satisfies the same rules the importer enforces.'));
    }

    const tiles = [
      ['Live rule check', invalid === 0 ? 'All rows pass' : `${invalid} row(s) fail`],
      ['Rules applied', esc(v.checked_rules)],
      ['Rows rejected at import', v.ran ? fmt(v.rows_rejected) : 'No import on record'],
      ['Last import', v.ran ? esc(v.summary_updated) : '—']
    ];
    const row = el('div', 'row g-2 small mt-1');
    tiles.forEach((t) => {
      row.appendChild(el('div', 'col-sm-6 col-lg-3',
        `<div class="border rounded p-2 h-100 bg-light"><div class="text-muted">${esc(t[0])}</div>`
        + `<div class="fw-bold">${t[1]}</div></div>`));
    });
    box.appendChild(row);

    // The import pipeline's own stage results (same source as Dataset Management).
    if (v.stages && v.stages.length) {
      const ICON = {
        done: ['success', 'bi-check-circle-fill'],
        current: ['warning', 'bi-arrow-right-circle-fill'],
        failed: ['danger', 'bi-x-circle-fill'],
        skipped: ['secondary', 'bi-dash-circle'],
        running: ['info', 'bi-hourglass-split'],
        pending: ['secondary', 'bi-circle']
      };
      const list = el('ol', 'ds-pipe mt-1');
      v.stages.forEach((st) => {
        const style = ICON[st.state] || ICON.pending;
        list.appendChild(el('li', `ds-stage is-${st.state}`,
          `<i class="bi ${style[1]} ds-stage-icon text-${style[0]}"></i>`
          + `<div class="ds-stage-body"><div class="ds-stage-label">${esc(st.label)}</div>`
          + `<div class="ds-stage-detail">${esc(st.detail)}</div></div>`));
      });
      box.appendChild(el('div', 'fw-semibold small text-muted mt-3 mb-1',
        '<i class="bi bi-list-check me-1"></i>Import pipeline result'));
      box.appendChild(list);
    }
    if (v.ran && v.summary_current === false) {
      box.appendChild(el('div', 'form-text mt-2',
        '<i class="bi bi-info-circle me-1"></i>The file changed after that import, so the import '
        + 'counts are history — the live rule check above describes the file in use now.'));
    }
    if (v.rows_rejected) {
      box.appendChild(impact('Rejected rows were saved as a downloadable report — get it from '
        + `<a href="${esc(root.dataset.diManage)}">Dataset Management</a>, fix them, and import again.`));
    }
  }

  // 5 · Completeness & Missing Values — which blanks actually block training.
  function renderMissing(data) {
    const box = document.getElementById('di-completeness-body');
    if (!box) return;
    const m = data.missing;
    const q = data.quality;
    box.replaceChildren();

    if (m.n_blocking > 0) {
      box.appendChild(verdict('danger', 'bi-x-octagon',
        `${m.n_blocking} required column(s) have blanks`,
        'A row with a blank required value cannot be used for training — the importer rejects it. '
        + 'Fill or remove those rows, then import again.'));
    } else if (m.n_affected > 0) {
      box.appendChild(verdict('success', 'bi-check-circle', 'No blocking gaps',
        `Completeness is ${q.completeness}% on the required columns. The blanks below sit in `
        + 'optional columns, which is expected — nothing stops training.'));
    } else {
      box.appendChild(verdict('success', 'bi-check-circle', 'Complete',
        'No blank cells in any column.'));
    }

    if (m.affected.length) {
      const t = el('table', 'table table-sm align-middle small mb-0');
      t.appendChild(el('thead', 'table-light',
        '<tr><th>Column</th><th>Role</th><th class="text-end">Blank cells</th>'
        + '<th class="text-end">%</th><th>Impact on training</th></tr>'));
      const tb = el('tbody');
      m.affected.forEach((c) => {
        tb.appendChild(el('tr', c.blocking ? 'table-warning' : null,
          `<td><code>${esc(c.column)}</code></td>`
          + `<td>${c.required
            ? '<span class="badge bg-success-subtle text-success border border-success">Required</span>'
            : '<span class="badge bg-light text-muted border">Optional</span>'}</td>`
          + `<td class="text-end">${fmt(c.missing)}</td>`
          + `<td class="text-end">${fmt(c.pct)}%</td>`
          + `<td class="text-muted">${c.blocking
            ? 'Blocks these rows — they fail validation'
            : 'None — not a required column and not a model input'}</td>`));
      });
      t.appendChild(tb);
      const wrap = el('div', 'table-responsive mt-3');
      wrap.appendChild(t);
      box.appendChild(wrap);
      box.appendChild(el('div', 'form-text mt-2',
        'Blank cells in the file as it stands. Only the contract-required columns affect the '
        + 'completeness score and training.'));
    }
  }

  // 6 · Duplicate Records — identical rows, what they cost, what to do.
  function renderDuplicates(data) {
    const box = document.getElementById('di-duplicates-body');
    if (!box) return;
    const d = data.duplicates;
    box.replaceChildren();

    if (!d.duplicate_rows) {
      box.appendChild(verdict('success', 'bi-check-circle', 'No duplicates',
        'Every row is unique, so no observation is double-counted during training.'));
      return;
    }
    box.appendChild(verdict('warning', 'bi-exclamation-triangle',
      `${d.duplicate_rows} duplicate row(s)`,
      `${d.duplicate_pct}% of the dataset exactly repeats another row. Duplicates give those `
      + 'observations extra weight during training and can appear on both sides of the '
      + 'train/test split, flattering the accuracy figures.'));

    if (d.sample_rows.length) {
      const t = el('table', 'table table-sm table-bordered small mb-0');
      t.appendChild(el('thead', 'table-light',
        '<tr>' + d.sample_columns.map((c) => `<th>${esc(c)}</th>`).join('') + '</tr>'));
      const tb = el('tbody');
      d.sample_rows.forEach((r) => {
        tb.appendChild(el('tr', null,
          d.sample_columns.map((c) => `<td>${esc(r[c])}</td>`).join('')));
      });
      t.appendChild(tb);
      const wrap = el('div', 'table-responsive mt-2');
      wrap.appendChild(t);
      box.appendChild(el('div', 'small text-muted mt-3',
        'Sample of the matched rows (first columns shown):'));
      box.appendChild(wrap);
    }
    box.appendChild(impact('Re-importing the file clears exact duplicates automatically — the '
      + 'import pipeline de-duplicates before it writes. Open '
      + `<a href="${esc(root.dataset.diManage)}">Dataset Management</a> to import a corrected file.`));
  }

  // ── Derived interpretations (from the payload only) ────────────────────────
  function readiness(data) {
    const q = data.quality;
    const p = data.profile;
    const weather = data.key === 'weather';
    const issues = [];
    if (q.invalid_rows > 0) issues.push(`${q.invalid_rows} row(s) fail validation`);
    if (p.missing_required > 0) {
      issues.push(`${p.missing_required} missing value(s) in required columns`);
    }

    let tone; let label; let detail;
    const clean = q.validity >= 99 && q.completeness >= 99
      && q.invalid_rows === 0 && p.missing_required === 0;
    const okay = q.validity >= 90 && q.completeness >= 95 && q.invalid_rows === 0;

    if (clean || (okay && issues.length === 0)) {
      tone = 'success';
      label = 'Ready';
      detail = weather
        ? 'This dataset passes the quality checks and is ready to power analytics.'
        : 'This dataset passes the quality checks and is ready for model training.';
    } else if (issues.length === 0) {
      tone = 'warning';
      label = 'Ready with notes';
      detail = 'Usable, but some quality scores are below target — review the sections below.';
    } else {
      tone = 'warning';
      label = 'Needs attention';
      detail = `Resolve before relying on this dataset: ${issues.join('; ')}.`;
    }
    if ((p.prepared_status || '').toLowerCase().includes('fail')) {
      tone = 'danger';
      label = 'Not ready';
      detail = 'The last import failed validation — fix the file and import it again from Dataset Management.';
    }
    return { tone, label, detail };
  }

  function renderReadiness(data) {
    const box = document.getElementById('di-readiness-body');
    if (!box) return;
    const r = readiness(data);
    box.replaceChildren();
    const na = document.createElement('div');
    na.className = `next-action tone-${r.tone}`;
    const icon = document.createElement('i');
    icon.className = 'bi na-icon ' + (r.tone === 'success' ? 'bi-check-circle'
      : r.tone === 'danger' ? 'bi-x-octagon' : 'bi-exclamation-triangle');
    const txt = document.createElement('div');
    const strong = document.createElement('strong');
    strong.textContent = `${r.label} — `;
    txt.appendChild(strong);
    txt.appendChild(document.createTextNode(r.detail));
    na.appendChild(icon);
    na.appendChild(txt);
    box.appendChild(na);
  }

  // What this dataset cannot support, as a training input. Interpretation
  // caveats for the STATISTICS (small sample, class imbalance, association vs
  // causation) belong to Data Understanding and are not repeated here.
  function limitations(data) {
    const p = data.profile;
    const out = [];
    if (data.key === 'weather') {
      out.push('Weather is an analytics-only dataset — it is not a direct training input to the ML models.');
    }
    const total = (p.real_records || 0) + (p.synthetic_records || 0);
    if (p.synthetic_records > 0) {
      const pct = total ? Math.round((100 * p.synthetic_records) / total) : 0;
      out.push(pct >= 50
        ? `${pct}% of rows are synthetic (augmented) — interpret model performance with this in mind.`
        : `${p.synthetic_records} of ${total} rows are synthetic (augmented).`);
    }
    if (data.key !== 'weather') {
      out.push('No barangay column — outbreaks are modelled at city level. Barangay detail exists only in the small official records file, so the model cannot localise a prediction.');
      out.push('Soil type, irrigation, cultivar resistance and fertiliser history are not captured, so the model cannot use them however predictive they may be.');
    }
    if (data.coverage && data.coverage.barangay_note === 'official_records') {
      out.push('Barangay and crop-variety coverage comes only from the official government records — the training rows do not track locations.');
    }
    if (p.total_rows < 60) {
      out.push(`Small dataset (${p.total_rows} rows) — coverage and statistical power are limited.`);
    }
    if (!out.length) out.push('No material limitations detected from the current file.');
    return out;
  }

  function renderLimitations(data) {
    const box = document.getElementById('di-limitations-body');
    if (!box) return;
    box.replaceChildren();
    const ul = document.createElement('ul');
    ul.className = 'mb-0 small';
    limitations(data).forEach((t) => {
      const li = document.createElement('li');
      li.textContent = t;
      ul.appendChild(li);
    });
    box.appendChild(ul);
  }

  function renderRecommend(data, activeChip) {
    const box = document.getElementById('di-recommend-body');
    if (!box) return;
    box.replaceChildren();
    const r = readiness(data);
    const wrap = document.createElement('div');
    wrap.className = 'd-flex flex-wrap gap-2';

    if (r.tone === 'success') {
      wrap.appendChild(button(root.dataset.diPrep, 'Proceed to Data Preparation',
        'btn-success', 'bi-arrow-right-circle'));
    } else {
      wrap.appendChild(button(activeChip.dataset.diView, 'Resolve in Dataset Management',
        'btn-warning', 'bi-tools'));
    }
    wrap.appendChild(button(root.dataset.diManage, 'Open Dataset Management',
      'btn-outline-success', 'bi-database-gear'));
    wrap.appendChild(button(root.dataset.diEda,
      'Explore its patterns in Data Understanding',
      'btn-outline-info', 'bi-search'));
    box.appendChild(wrap);
    box.appendChild(el('div', 'form-text mt-2',
      'This page answers whether the dataset is fit to train on. For what the data '
      + '<em>says</em> — statistics, distributions, correlation, outliers, seasonality — '
      + 'use Data Understanding.'));
  }

  // ── Page controller ────────────────────────────────────────────────────────
  const chips = [...document.querySelectorAll('#diSwitch [data-di-key]')];
  const sections = document.getElementById('diSections');
  const loading = document.getElementById('diLoading');
  const errBox = document.getElementById('diError');

  function load(activeChip) {
    sections.classList.add('d-none');
    errBox.classList.add('d-none');
    loading.classList.remove('d-none');
    fetch(activeChip.dataset.diProfile)
      .then((res) => { if (!res.ok) throw new Error(`HTTP ${res.status}`); return res.json(); })
      .then((data) => {
        loading.classList.add('d-none');
        if (!data.exists) throw new Error(data.error || 'Dataset file not found.');
        render(sections, data);
        renderReadiness(data);
        renderValidation(data);
        renderMissing(data);
        renderDuplicates(data);
        renderLimitations(data);
        renderRecommend(data, activeChip);
        sections.classList.remove('d-none');
        if (window.bootstrap && bootstrap.Tooltip) {
          sections.querySelectorAll('[data-bs-toggle="tooltip"]').forEach((el) => {
            if (!bootstrap.Tooltip.getInstance(el)) new bootstrap.Tooltip(el);
          });
        }
      })
      .catch((err) => {
        loading.classList.add('d-none');
        errBox.textContent = `Could not analyze this dataset (${err.message}). `
          + 'Pick the dataset again to retry.';
        errBox.classList.remove('d-none');
      });
  }

  function select(activeChip) {
    chips.forEach((c) => c.classList.toggle('active', c === activeChip));
    load(activeChip);
  }

  chips.forEach((c) => c.addEventListener('click', () => select(c)));

  const wantKey = new URLSearchParams(location.search).get('dataset');
  const initial = chips.find((c) => c.dataset.diKey === wantKey) || chips[0];
  if (initial) select(initial);
});
