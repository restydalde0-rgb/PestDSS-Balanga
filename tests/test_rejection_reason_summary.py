"""Why rows were rejected, on the page -- not only in a downloadable file.

WHAT THIS ADDED
  * datasets.rejection_reasons(): the rejected rows grouped by reason, most
    common first, each with a count and an example line number from the
    UPLOADED file. A file with thousands of rejected rows is usually ONE
    systematic mistake, and learning that used to mean downloading the report
    and opening a spreadsheet.
  * The reading appears in the import dry run and on the dataset card after a
    real import, from the same server-side summary. The full report is
    unchanged and still one click away -- this explains the number beside it.

TRUNCATION IS DECLARED. `shown` and `total_reasons` are both reported, so a
list of the five most common reasons out of twelve says so rather than quietly
hiding seven.

SANDBOX -- IN FROM THE FIRST LINE
The autouse fixture redirects every managed dataset, its state directory and
its backup root into tmp_path, with the live CSVs COPIED in, before any test
can assert anything. Nothing here touches a live path; tests/conftest.py hashes
every live file and the live predictions.db around the session as the outer
check.
"""
import io
import os
import shutil

import pandas as pd
import pytest

from app import datasets as ds

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEY = 'mango'


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    live_dir = tmp_path / 'datasets'
    live_dir.mkdir()
    for key, meta in ds.DATASETS.items():
        dest = live_dir / os.path.basename(meta['path'])
        if os.path.exists(meta['path']):
            shutil.copy2(meta['path'], dest)
        monkeypatch.setitem(ds.DATASETS[key], 'path', str(dest))
    monkeypatch.setattr(ds, 'BACKUP_ROOT', str(tmp_path / 'ds_backups'))
    monkeypatch.setattr(ds, 'STATE_DIR', str(tmp_path / 'ds_state'))
    monkeypatch.setattr(ds, '_invalidate_caches', lambda: None)
    live_processed = os.path.join(REPO_ROOT, 'data', 'processed')
    assert not os.path.abspath(ds.DATASETS[KEY]['path']).startswith(
        os.path.abspath(live_processed))
    return tmp_path


class _Upload:
    def __init__(self, text, filename='upload.csv'):
        self.stream = io.BytesIO(text.encode('utf-8'))
        self.filename = filename


def _rejected(reasons, rows=None):
    """A rejected-rows frame shaped exactly as clean_and_validate builds one."""
    rows = rows or list(range(2, 2 + len(reasons)))
    return pd.DataFrame({'_row_number': rows, '_reason': reasons,
                         '_suggestion': [''] * len(reasons)})


# ── the grouping ──────────────────────────────────────────────────────────────

def test_rows_are_grouped_by_reason_most_common_first():
    out = ds.rejection_reasons(_rejected(
        ['Unknown pest', 'Bad month', 'Unknown pest', 'Unknown pest', 'Bad month']))
    assert [r['reason'] for r in out['reasons']] == ['Unknown pest', 'Bad month']
    assert [r['count'] for r in out['reasons']] == [3, 2]
    assert out['total_rows'] == 5 and out['total_reasons'] == 2


def test_every_rejected_row_is_accounted_for():
    """THE GUARD on the arithmetic: the counts must sum to the rows rejected,
    or the page is quietly losing some."""
    reasons = ['A'] * 7 + ['B'] * 3 + ['C']
    out = ds.rejection_reasons(_rejected(reasons))
    assert sum(r['count'] for r in out['reasons']) == out['total_rows'] == 11


def test_the_example_row_is_a_row_that_really_was_rejected():
    """THE OTHER GUARD. An example that points at a valid row would send
    someone to the wrong line of their file."""
    frame = _rejected(['Bad month', 'Unknown pest', 'Bad month'],
                      rows=[4, 9, 12])
    out = ds.rejection_reasons(frame)
    by_reason = {r['reason']: r for r in out['reasons']}
    real_rows = set(frame['_row_number'].tolist())
    for reason, entry in by_reason.items():
        assert entry['example_row'] in real_rows
        # ...and belonging to THAT reason, not merely to some rejected row.
        rows_for_reason = set(
            frame.loc[frame['_reason'] == reason, '_row_number'].tolist())
        assert entry['example_row'] in rows_for_reason
    assert by_reason['Bad month']['example_row'] == 4
    assert by_reason['Unknown pest']['example_row'] == 9


def test_a_truncated_list_says_that_it_is_truncated():
    reasons = []
    for i in range(12):
        reasons += ['Reason %02d' % i] * (12 - i)     # descending counts
    out = ds.rejection_reasons(_rejected(reasons))
    assert out['shown'] == ds.REASON_SUMMARY_LIMIT == 5
    assert out['total_reasons'] == 12
    assert out['shown'] < out['total_reasons']
    # The counts SHOWN no longer sum to the total, which is exactly why the
    # totals are reported separately rather than inferred from the list.
    assert sum(r['count'] for r in out['reasons']) < out['total_rows']


def test_one_systematic_mistake_reads_as_one_line():
    """The case this exists for: 3,000 rows, one reason."""
    out = ds.rejection_reasons(_rejected(['Unknown pest'] * 3000))
    assert out['total_reasons'] == 1 and out['shown'] == 1
    assert out['reasons'][0]['count'] == 3000


def test_the_order_is_stable_for_the_same_file():
    reasons = ['B', 'A', 'B', 'A', 'C']           # A and B tie at 2
    first = ds.rejection_reasons(_rejected(reasons))
    second = ds.rejection_reasons(_rejected(reasons))
    assert first == second
    assert [r['reason'] for r in first['reasons']] == ['A', 'B', 'C']


def test_nothing_rejected_is_an_empty_summary_not_a_crash():
    for empty in (None, pd.DataFrame()):
        out = ds.rejection_reasons(empty)
        assert out == {'reasons': [], 'shown': 0, 'total_reasons': 0,
                       'total_rows': 0}


def test_a_blank_reason_is_named_rather_than_dropped():
    out = ds.rejection_reasons(_rejected(['', None, 'Bad month']))
    assert out['total_rows'] == 3
    assert sum(r['count'] for r in out['reasons']) == 3
    assert any('without a stated reason' in r['reason'] for r in out['reasons'])


# ── where it appears ──────────────────────────────────────────────────────────

def _csv_with_bad_rows(good=2, bad=3):
    df = pd.read_csv(ds.DATASETS[KEY]['path']).head(good + bad)
    if 'Pest' in df.columns:
        df.loc[df.index[good:], 'Pest'] = 'Not A Real Pest'
    return df.to_csv(index=False)


def test_the_dry_run_reports_the_reasons(sandbox):
    preview = ds.preview_import(KEY, _Upload(_csv_with_bad_rows()))
    rr = preview['rejection_reasons']
    assert rr['total_rows'] == preview['would_reject']
    assert rr['reasons'] and rr['reasons'][0]['count'] >= 1
    assert rr['reasons'][0]['example_row']


def test_a_real_import_records_them_with_its_summary(sandbox):
    summary = ds.prepare_import(KEY, _Upload(_csv_with_bad_rows()))
    rr = summary['rejection_reasons']
    assert rr['total_rows'] == summary['rows_rejected']
    assert sum(r['count'] for r in rr['reasons']) == rr['total_rows']
    # The full report is untouched: this explains it, it does not replace it.
    assert summary['rejected_file']


def test_the_dry_run_and_the_import_agree_about_the_reasons(sandbox):
    csv_text = _csv_with_bad_rows()
    preview = ds.preview_import(KEY, _Upload(csv_text))
    summary = ds.prepare_import(KEY, _Upload(csv_text))
    assert preview['rejection_reasons'] == summary['rejection_reasons']


def test_the_card_shows_them_after_an_import(admin_client, sandbox):
    ds.prepare_import(KEY, _Upload(_csv_with_bad_rows()))
    html = admin_client.get('/admin/datasets').get_data(as_text=True)
    assert 'data-ds-reject-why="%s"' % KEY in html
    assert 'Why rows were rejected' in html
    # The newest import's details open on their own when rows were rejected.
    files = html[html.index('id="dsOverviewFiles"'):html.index('id="dsOverviewDatasets"')]
    assert 'collapse show" id="fd-' in files
    # The download is still offered beside it.
    assert 'Download rejected rows' in html


def _csv_with_many_distinct_problems():
    """One different violation per row, so the summary has to truncate."""
    df = pd.read_csv(ds.DATASETS[KEY]['path']).head(8).astype(str)
    df.loc[df.index[1], 'Pest'] = 'Not A Real Pest'
    df.loc[df.index[2], 'Month'] = '13'
    df.loc[df.index[3], 'severity'] = '9'
    df.loc[df.index[4], 'temp'] = 'hot'
    df.loc[df.index[5], 'Growth_Stage'] = 'Napping'
    df.loc[df.index[6], 'humidity'] = '-5'
    df.loc[df.index[7], 'Year'] = '1700'
    return df.to_csv(index=False)


def test_the_card_declares_truncation_rather_than_hiding_it(admin_client, sandbox):
    """THE GUARD, on the PAGE. Showing the five most common of seven reasons
    without saying so hides two of them -- and an earlier version of this
    module asserted truncation only on the function, so the card hiding the
    notice went unnoticed (its mutation check MISSED)."""
    summary = ds.prepare_import(KEY, _Upload(_csv_with_many_distinct_problems()))
    rr = summary['rejection_reasons']
    assert rr['total_reasons'] > rr['shown'], 'this file should truncate'

    html = admin_client.get('/admin/datasets').get_data(as_text=True)
    assert 'data-ds-reject-why="%s"' % KEY in html
    assert 'most common of' in html
    assert str(rr['total_reasons']) in html
    assert 'the downloadable report has every row' in html


def test_the_card_says_nothing_when_nothing_was_rejected(admin_client, sandbox):
    df = pd.read_csv(ds.DATASETS[KEY]['path']).head(3)
    ds.prepare_import(KEY, _Upload(df.to_csv(index=False)))
    html = admin_client.get('/admin/datasets').get_data(as_text=True)
    assert 'data-ds-reject-why="%s"' % KEY not in html


def test_the_script_renders_the_same_reading_in_the_dry_run():
    js = open(os.path.join(REPO_ROOT, 'static', 'js', 'admin_datasets.js'),
              encoding='utf-8').read()
    assert 'rejection_reasons' in js
    assert 'Why rows would be rejected' in js
    # And declares truncation there too.
    assert 'most common of' in js
