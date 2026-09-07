"""
cut_rice_to_2024.py
-------------------
One-off maintenance script: truncate the Rice training dataset
(``data/processed/features.csv``) at 2024-12.

WHY
---
The registered weather record, ``data/raw/weather_data.csv``, ends 2024-12, and
both the Mango and Eggplant tables — and both of their approved forecasts —
already stop there. Rice was the only track running past it: its prepared table
covered 2014–2026, with 2026 populated through December, i.e. months that had
not happened yet.

Of the rows removed, 2025-01…2026-06 do sit on measured NASA POWER weather (from
``data/raw/weather ds/nasa_power_balanga_daily_2025_2026.csv``, a file the
pipeline does not read), while 2026-07…2026-12 carry a per-calendar-month
climatological median rather than any measurement. The cut is therefore an
ALIGNMENT to the registered weather record and to the other two crops, not a
claim that every removed row was unsupported. See MAX_YEAR in
src/build_pest_dataset.py for the generator-side guard that stops the span being
re-extended.

WHAT IT DOES
------------
A pure row subtraction, performed on the file's TEXT: the header and every
retained data line are copied through verbatim, so each surviving row is
byte-identical to the row that was there before. That is what makes the removal
exactly auditable (2,153 -> 1,797) and the rollback exact.

Doing this through pandas would not be byte-exact. A read_csv/to_csv round trip
re-renders floats from their parsed values, which silently rewrites cells like
``temp_range=3.4499999999999997`` as ``3.45`` — numerically identical, but it
destroys the "only rows were removed" guarantee that makes the diff reviewable.
pandas is still used to VALIDATE (contract, counts, class survival); it is just
not used to write.

It reuses ``app.datasets`` for the backup path, the column contract and the
dataset location, so this script cannot disagree with the Dataset Management
flow about where the file lives.

NOT part of the application. Nothing imports it. Run once, from the repo root:

    python scripts/cut_rice_to_2024.py --dry-run     # report only
    python scripts/cut_rice_to_2024.py               # perform the cut
"""
import argparse
import hashlib
import json
import os
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import pandas as pd                                              # noqa: E402
from app import datasets as ds                                   # noqa: E402

MAX_YEAR = 2024
KEY = 'rice'


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dry-run', action='store_true',
                    help='report what would change; write nothing')
    args = ap.parse_args()

    path = ds.DATASETS[KEY]['path']
    expected = ds.DATASETS[KEY]['expected_columns']

    before_sha = sha256(path)
    df = pd.read_csv(path)
    n_before = len(df)

    if list(df.columns) != expected:
        raise SystemExit('ABORT: column contract mismatch; refusing to write.')
    if 'Year' not in df.columns:
        raise SystemExit('ABORT: no Year column.')

    keep = df[df['Year'] <= MAX_YEAR]
    cut = df[df['Year'] > MAX_YEAR]
    n_after, n_cut = len(keep), len(cut)

    print(f'file        : {path}')
    print(f'sha256 before: {before_sha[:16]}  (fingerprint {ds.fingerprint(KEY)})')
    print(f'rows        : {n_before} -> {n_after}   (removing {n_cut})')
    print(f'span        : {int(df.Year.min())}-{int(df.Year.max())} -> '
          f'{int(keep.Year.min())}-{int(keep.Year.max())}')
    print(f'removed by year  : {cut.groupby("Year").size().to_dict()}')
    print(f'removed by reason: '
          f'{cut["synthetic_reason"].fillna("").value_counts().to_dict()}')
    print(f'real anchors kept: {int(pd.to_numeric(keep["is_real"]).sum())} '
          f'/ {int(pd.to_numeric(df["is_real"]).sum())}')

    if n_cut == 0:
        print('\nNothing to do — the dataset already stops at '
              f'{MAX_YEAR}.')
        return
    if n_after == 0:
        raise SystemExit('ABORT: the cut would empty the dataset.')
    # The 6 pest classes must survive, or the label map the trainer derives
    # (alphabetical index over the observed classes) would silently renumber.
    lost = set(df['Pest'].unique()) - set(keep['Pest'].unique())
    if lost:
        raise SystemExit(f'ABORT: the cut would remove pest class(es) {lost}; '
                         'the pest label map would renumber.')

    if args.dry_run:
        print('\n--dry-run: nothing written.')
        return

    backup_name = ds.backup(KEY)
    print(f'\nbackup      : backups/datasets/{KEY}/{backup_name}')

    # ── Text-level filter: retained lines are copied through untouched ──────
    # newline='' so the file's own line endings are preserved exactly rather
    # than being translated on read and re-translated on write.
    with open(path, 'r', encoding='utf-8', newline='') as f:
        lines = f.readlines()
    header, body = lines[0], lines[1:]
    year_idx = header.rstrip('\r\n').split(',').index('Year')
    assert year_idx == 0, 'Year is not the first column; text filter unsafe.'

    kept_lines, dropped = [], 0
    for ln in body:
        if not ln.strip():
            continue
        if int(ln.split(',', 1)[0]) <= MAX_YEAR:
            kept_lines.append(ln)
        else:
            dropped += 1
    assert len(kept_lines) == n_after, f'text filter kept {len(kept_lines)}'
    assert dropped == n_cut, f'text filter dropped {dropped}'

    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8', newline='') as f:
        f.write(header)
        f.writelines(kept_lines)
    os.replace(tmp, path)

    check = pd.read_csv(path)
    assert len(check) == n_after, f'verify failed: {len(check)} != {n_after}'
    assert list(check.columns) == expected, 'verify failed: column drift'
    assert int(check.Year.max()) == MAX_YEAR, 'verify failed: span'
    after_sha = sha256(path)
    print(f'sha256 after : {after_sha[:16]}  (fingerprint {ds.fingerprint(KEY)})')

    # Keep the Dataset Management card honest. This is a maintenance edit, not an
    # import, so it is recorded as one rather than being disguised as a Prepare
    # run: no file was uploaded, nothing was validated or corrected, and the only
    # change is the removal.
    state = ds.read_state(KEY) or {}
    state['last_status'] = 'Ready to Retrain'
    state['updated_at'] = datetime.now().strftime('%b %d, %Y %I:%M %p')
    state['summary'] = {
        'uploaded_rows': None,
        'valid_rows': n_after,
        'rows_corrected': 0,
        'duplicates_removed': 0,
        'rows_rejected': n_cut,
        'final_row_count': n_after,
        'columns': len(expected),
        'processing_seconds': None,
        'rejected_file': None,
        'committed': True,
        'backup': backup_name,
        'output_file': os.path.relpath(path, ROOT),
        'status': 'Ready to Retrain',
        'note': (f'Maintenance edit (scripts/cut_rice_to_2024.py): rows after '
                 f'{MAX_YEAR}-12 removed to align the Rice span with the '
                 f'registered weather record and the Mango/Eggplant tables. '
                 f'{n_cut} row(s) removed; retained rows unchanged.'),
    }
    state['summary_at'] = state['updated_at']
    state['summary_ts'] = datetime.now().timestamp()
    with open(ds._state_path(KEY), 'w', encoding='utf-8') as f:
        json.dump(state, f, indent=2)
    print(f'state       : {os.path.relpath(ds._state_path(KEY), ROOT)} updated '
          "-> 'Ready to Retrain'")

    ds._invalidate_caches()
    print('caches      : invalidated (no-op outside a running app)')
    print(f'\nDONE. {n_before} -> {n_after} rows. '
          'Retrain next: python scripts/run_admin_task.py train_rice')


if __name__ == '__main__':
    main()
