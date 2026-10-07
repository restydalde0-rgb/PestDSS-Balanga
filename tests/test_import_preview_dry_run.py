"""Check a CSV before importing it: a dry run that writes nothing.

WHAT THIS ADDED
  * datasets.preview_import() -- the SAME parse and the same
    dataset_validation.clean_and_validate the real import runs, so the verdict
    is the real one and not a second opinion, with every step that leaves a
    trace left out: no backup, no atomic write, no verification, no cache
    invalidation, no dataset-state file, no rejected-rows CSV.
  * POST /admin/datasets/<key>/preview, answering JSON in every outcome.
  * "Check file first" in the import modal. Import stays its own deliberate
    click: nothing is imported because someone looked at a file.

IT TAKES NO PIPELINE LOCK, on purpose: a dry run changes nothing, so it can
neither corrupt a run in flight nor be worth blocking one for -- and a run in
flight is exactly when someone wants to check the next file.

SANDBOX -- IN FROM THE FIRST LINE
The autouse fixture redirects every managed dataset, its state directory and
its backup root into tmp_path, with the live CSVs COPIED in, before any test
can assert anything. The pipeline lock file is per-test (conftest). No test
here writes a live path, and the central assertion below is an independent
hash of the dataset, its state and its backups taken around every dry run.
tests/conftest.py hashes every live file and the live predictions.db around
the session as the outer check.
"""
import hashlib
import io
import os
import shutil

import pandas as pd
import pytest

from app import datasets as ds
from app import pipeline_lock

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE_DB = os.path.join(REPO_ROOT, 'predictions.db')
KEY = 'mango'


@pytest.fixture(autouse=True)
def sandbox(tmp_path, monkeypatch):
    """Every dataset, its state and its snapshots live in tmp_path."""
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
    assert os.path.abspath(ds.DATASETS[KEY]['path']) != os.path.abspath(
        os.path.join(REPO_ROOT, 'data', 'processed'))
    return tmp_path


def _fingerprint(root):
    """Hash of every file under the sandbox: the dataset, its state, its
    backups. The independent check that a dry run really wrote nothing."""
    out = {}
    for dirpath, _dirs, names in os.walk(root):
        for name in sorted(names):
            path = os.path.join(dirpath, name)
            with open(path, 'rb') as f:
                out[os.path.relpath(path, root)] = hashlib.sha256(
                    f.read()).hexdigest()
    return out


class _Upload:
    """The minimal FileStorage surface preview_import and prepare_import use."""

    def __init__(self, text, filename='upload.csv'):
        self.stream = io.BytesIO(text.encode('utf-8'))
        self.filename = filename


def _valid_csv(rows=3):
    """`rows` valid Mango rows, taken from the dataset's own current contents so
    the column set is right by construction rather than by transcription."""
    df = pd.read_csv(ds.DATASETS[KEY]['path']).head(rows)
    return df.to_csv(index=False)


def _csv_with_bad_rows(good=2, bad=2):
    df = pd.read_csv(ds.DATASETS[KEY]['path']).head(good + bad)
    if 'Pest' in df.columns:
        df.loc[df.index[good:], 'Pest'] = 'Not A Real Pest'
    return df.to_csv(index=False)


# ── the dry run writes nothing ────────────────────────────────────────────────

def test_a_dry_run_changes_nothing_on_disk(sandbox):
    """THE GUARD. Hashed before and after, so this holds whatever the function
    does internally -- it does not trust preview_import to police itself."""
    before = _fingerprint(sandbox)
    result = ds.preview_import(KEY, _Upload(_valid_csv()))
    after = _fingerprint(sandbox)

    assert result['ok'] is True
    assert after == before, 'the dry run wrote something'


def test_a_dry_run_of_a_broken_file_changes_nothing_either(sandbox):
    """The failure paths are where a real import writes its refusal state."""
    before = _fingerprint(sandbox)
    ds.preview_import(KEY, _Upload('not,a,valid\nfile,at,all\n'))
    ds.preview_import(KEY, _Upload('completely unreadable'))
    assert _fingerprint(sandbox) == before


def test_a_dry_run_writes_no_rejected_rows_report(sandbox):
    """The real import saves one; a check must not litter the backup folder."""
    ds.preview_import(KEY, _Upload(_csv_with_bad_rows()))
    backups = ds.BACKUP_ROOT
    assert not os.path.isdir(backups) or os.listdir(backups) == []


def test_a_dry_run_takes_no_pipeline_lock(sandbox):
    """Checking a file while a run holds the lock is exactly when someone wants
    to, so the dry run neither waits nor refuses."""
    token = pipeline_lock.acquire('train', crop=KEY, owner='someone-else')
    try:
        result = ds.preview_import(KEY, _Upload(_valid_csv()))
        assert result['ok'] is True
        assert pipeline_lock.status()['token'] == token, \
            'the dry run disturbed the lock'
    finally:
        pipeline_lock.release(token)


def test_a_dry_run_does_not_block_the_lock_either(sandbox):
    """And it holds nothing itself: a run may start the moment it is done."""
    ds.preview_import(KEY, _Upload(_valid_csv()))
    assert pipeline_lock.status() is None


# ── the verdict is the real one ───────────────────────────────────────────────

def test_the_dry_run_counts_what_the_real_import_then_does(sandbox):
    """THE OTHER GUARD. A preview that disagreed with the import would be worse
    than no preview: it would be a promise the import breaks."""
    csv_text = _csv_with_bad_rows(good=3, bad=2)
    preview = ds.preview_import(KEY, _Upload(csv_text))
    summary = ds.prepare_import(KEY, _Upload(csv_text))

    assert preview['ok'] is True
    assert preview['uploaded_rows'] == summary['uploaded_rows']
    assert preview['would_keep'] == summary['final_row_count']
    assert preview['would_reject'] == summary['rows_rejected']
    assert preview['would_commit'] is bool(summary['committed'])


def test_a_wrong_column_structure_is_refused_the_same_way(sandbox):
    """The real import raises DatasetError for this; the preview reports the
    same sentence rather than inventing a friendlier one."""
    bad = pd.read_csv(ds.DATASETS[KEY]['path']).head(2)
    bad = bad.drop(columns=[bad.columns[0]])
    preview = ds.preview_import(KEY, _Upload(bad.to_csv(index=False)))

    assert preview['ok'] is False and preview['stage'] == 'schema'
    with pytest.raises(ds.DatasetError) as raised:
        ds.prepare_import(KEY, _Upload(bad.to_csv(index=False)))
    assert preview['error'] == str(raised.value)


def test_a_file_with_no_valid_rows_says_it_would_be_rejected(sandbox):
    df = pd.read_csv(ds.DATASETS[KEY]['path']).head(3)
    if 'Pest' in df.columns:
        df['Pest'] = 'Not A Real Pest'
    preview = ds.preview_import(KEY, _Upload(df.to_csv(index=False)))
    assert preview['ok'] is True
    assert preview['would_keep'] == 0
    assert preview['would_commit'] is False


@pytest.mark.parametrize('content', ['', '   '])
def test_an_unreadable_file_is_reported_not_raised(sandbox, content):
    """Reported, never raised: the browser asks with fetch() and must get a
    verdict back, not a 500.

    An EMPTY upload is the case that genuinely fails pandas' parse. An earlier
    version of this test used binary noise, which pandas happily reads as a
    one-column CSV -- so the parse branch was never exercised and its mutation
    check MISSED."""
    preview = ds.preview_import(KEY, _Upload(content))
    assert preview['ok'] is False
    assert preview['stage'] == 'parse', preview
    assert 'not a readable CSV' in preview['error']


# ── the route ─────────────────────────────────────────────────────────────────

def test_the_route_returns_the_verdict_as_json(admin_client, sandbox):
    data = {'file': (io.BytesIO(_valid_csv().encode('utf-8')), 'ok.csv'),
            'csrf_token': admin_client.csrf}
    resp = admin_client.post('/admin/datasets/%s/preview' % KEY, data=data,
                             content_type='multipart/form-data')
    assert resp.status_code == 200
    body = resp.get_json()
    assert body['ok'] is True and body['would_commit'] is True
    assert body['dataset'] == KEY


def test_the_route_changes_nothing_either(admin_client, sandbox):
    before = _fingerprint(sandbox)
    data = {'file': (io.BytesIO(_csv_with_bad_rows().encode('utf-8')), 'x.csv'),
            'csrf_token': admin_client.csrf}
    admin_client.post('/admin/datasets/%s/preview' % KEY, data=data,
                      content_type='multipart/form-data')
    assert _fingerprint(sandbox) == before


def test_the_route_refuses_an_empty_upload(admin_client, sandbox):
    resp = admin_client.post('/admin/datasets/%s/preview' % KEY,
                             data={'csrf_token': admin_client.csrf},
                             content_type='multipart/form-data')
    assert resp.status_code == 400
    assert resp.get_json()['ok'] is False


def test_the_route_is_admin_only(staff_client, anon_client, sandbox):
    for client in (staff_client, anon_client):
        resp = client.post('/admin/datasets/%s/preview' % KEY,
                           data={}, content_type='multipart/form-data')
        assert resp.status_code in (302, 401, 403)


def test_an_unknown_dataset_is_404(admin_client, sandbox):
    resp = admin_client.post('/admin/datasets/not-a-dataset/preview',
                             data={'csrf_token': admin_client.csrf},
                             content_type='multipart/form-data')
    assert resp.status_code == 404


# ── the modal ─────────────────────────────────────────────────────────────────

def test_the_modal_checks_the_files_before_the_import(admin_client, sandbox):
    """The one Import Datasets modal: picking files runs the dry run (the
    verdict box sits above Import), and Import starts disabled."""
    html = admin_client.get('/admin/datasets').get_data(as_text=True)
    modal = html.split('id="importModal"')[1]
    assert 'id="importPreview"' in modal
    assert modal.index('id="importPreview"') < modal.index('id="importSubmit"')
    assert 'data-check-url="/admin/datasets/import-all/check"' in modal
    submit = modal.split('id="importSubmit"')[1].split('>')[0]
    assert 'disabled' in submit


def test_the_script_checks_without_importing():
    js = open(os.path.join(REPO_ROOT, 'static', 'js', 'admin_datasets.js'),
              encoding='utf-8').read()
    wire = js[js.index('function wireImportAll'):js.index('function renderImportCheck')]
    # The check posts to the dry-run URL and never submits the import form.
    assert 'form.dataset.checkUrl' in wire and '.submit()' not in wire
    # Import is enabled only by a check that passed...
    assert "submit.disabled = !(data && data.ok === true)" in wire
    # ...and a new selection disables it again before checking.
    change = wire[wire.index("addEventListener('change'"):]
    assert change.index('submit.disabled = true') < change.index('doFetch(')
    # A verdict is cleared when the modal reopens, so it can never describe
    # files that are no longer selected.
    assert 'clearImportPreview()' in js
