(() => {
  'use strict';
  const root = document.getElementById('overallProgress');
  if (!root || !root.dataset.statusUrl) return;
  async function poll() {
    try {
      const response = await fetch(root.dataset.statusUrl, {credentials: 'same-origin'});
      if (!response.ok) {
        root.textContent = 'Unable to read this import run. Refresh after signing in as an administrator.';
        return;
      }
      const run = await response.json();
      root.replaceChildren();
      const summary = document.createElement('p');
      summary.textContent = `${run.status}: ${run.message} (Run ${run.id})`;
      root.append(summary);
      for (const [crop, entry] of Object.entries(run.crops)) {
        const line = document.createElement('p');
        const data = entry.dataset;
        const parts = [`${crop}: ${entry.stage}`];
        if (data) parts.push(`Dataset: ${data.committed ? 'imported' : 'failed'}, ${data.final_row_count} rows, ${data.rows_rejected} rejected`, `Snapshot: ${data.backup || 'no previous dataset'}`);
        if (entry.eda) parts.push(`EDA: ${entry.eda}`);
        for (const type of ['classifier', 'forecast']) {
          if (entry[type]) parts.push(`${type}: ${entry[type].status || entry[type].outcome || 'unknown'} — ${entry[type].detail || entry[type].reason || ''}`);
        }
        if (entry.error) parts.push(entry.error);
        line.textContent = parts.join(' · ');
        root.append(line);
      }
      if (run.status === 'running') window.setTimeout(poll, 2000);
    } catch (_) {
      root.textContent = 'Connection interrupted. Reconnecting to the import progress…';
      window.setTimeout(poll, 5000);
    }
  }
  poll();
})();
