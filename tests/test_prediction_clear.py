"""Clear Predictions — the per-crop export-verify-delete admin action.

WHAT IS AND IS NOT A DISCRIMINATOR HERE
---------------------------------------
T2, T4 and T7 are discriminators: each fails against a plausible wrong
implementation, and each was demonstrated failing before the code existed.

  T2  fails if invalidate_prediction_caches is not called
  T4  fails if the scope list is built from routes.CROP_TYPES
  T7  fails if the delete runs before the export is verified

T1, T3, T5, T6 and T8 are REGRESSION GUARDS, not discriminators. They assert
correctness of behaviour that simply did not exist before this change, so
"failing before the fix" means only "404, the route is absent", which proves
nothing about the assertion. They are here to keep the behaviour true, not to
prove it arrived.

SAFETY
------
conftest redirects PESTDSS_DB_PATH to a throw-away database and aborts the run
if it ever resolves to the real predictions.db. Exports are redirected to a
tmp_path per test, so nothing is written under the repo's backups/ tree. The
predictions table is snapshotted and restored around every test.
"""
import hashlib
import json
import os
import re

import pytest

from app import cache_invalidation as ci
from app import prediction_analysis as pa
from app import prediction_clear as pc
from app import research_analysis as ra
from app.db import get_db


_INSERT = """
    INSERT INTO predictions
      (crop_type, barangay, month, temp, tempmax, tempmin, humidity, rainfall,
       growth_stage, predicted_pest, severity, confidence, predicted_by)
    VALUES (?, ?, ?, 29.0, 33.0, 24.0, 82.0, ?, ?, ?, ?, ?, 'admin')
"""


@pytest.fixture
def predictions(app):
    """Own the predictions table for one test, then restore it exactly."""
    conn = get_db()
    cols = [r[1] for r in conn.execute('PRAGMA table_info(predictions)')]
    saved = [tuple(r) for r in conn.execute(
        'SELECT %s FROM predictions' % ', '.join(cols))]
    conn.execute('DELETE FROM predictions')
    conn.commit()

    class _Rows:
        def add(self, crop, barangay='Central', pest='Brown Planthopper',
                severity='High', month=7, rainfall=150.0,
                growth_stage='Heading', confidence=91.0):
            conn.execute(_INSERT, (crop, barangay, month, rainfall,
                                   growth_stage, pest, severity, confidence))
            conn.commit()
            return conn.execute('SELECT MAX(id) FROM predictions').fetchone()[0]

        def count(self, crop=None):
            if crop is None:
                return conn.execute(
                    'SELECT COUNT(*) FROM predictions').fetchone()[0]
            return conn.execute(
                'SELECT COUNT(*) FROM predictions WHERE crop_type = ?',
                (crop,)).fetchone()[0]

    try:
        yield _Rows()
    finally:
        conn.execute('DELETE FROM predictions')
        conn.executemany(
            'INSERT INTO predictions (%s) VALUES (%s)'
            % (', '.join(cols), ', '.join('?' * len(cols))), saved)
        conn.commit()
        conn.close()


@pytest.fixture(autouse=True)
def _export_sandbox(tmp_path, monkeypatch):
    """Send every export to tmp_path — never the repo's backups/ tree."""
    monkeypatch.setattr(pc, 'EXPORT_ROOT', str(tmp_path / 'predictions'))
    yield


@pytest.fixture(autouse=True)
def _isolate_caches():
    pa._cache.clear()
    ra._cache.clear()
    yield
    pa._cache.clear()
    ra._cache.clear()


@pytest.fixture
def audit():
    """Audit rows for this action written DURING this test, newest first.

    audit_log is append-only and shared across the session, so the high-water
    id is captured at setup and everything earlier is ignored. Without that,
    `len(rows) == 1` would count rows written by whichever tests ran first and
    would pass or fail depending on ordering.
    """
    conn = get_db()
    floor = conn.execute('SELECT COALESCE(MAX(id), 0) FROM audit_log').fetchone()[0]
    conn.close()

    def _read(crop=None):
        c = get_db()
        sql = ("SELECT username, action, target, status, details, created_at "
               "FROM audit_log WHERE action = ? AND id > ?")
        params = [pc.AUDIT_ACTION, floor]
        if crop is not None:
            sql += ' AND target = ?'
            params.append(crop)
        sql += ' ORDER BY id DESC'
        rows = [dict(r) for r in c.execute(sql, params).fetchall()]
        c.close()
        return rows
    return _read


def _clear(client, crop, confirm=None, expected_rows=None):
    """POST the clear form the way the modal does — CSRF token included.

    CSRFProtect is active in the test app (conftest does not disable it), so a
    POST without the token is rejected before the route runs and would silently
    look like "nothing happened".
    """
    data = {'csrf_token': getattr(client, 'csrf', None)}
    if confirm is not False:          # the dialog's button sends this
        data['confirmed'] = 'yes'
    if expected_rows is not None:
        data['expected_rows'] = str(expected_rows)
    return client.post('/admin/predictions/%s/clear' % crop,
                       data=data, follow_redirects=True)


# ── T1 — the Dashboard genuinely empties ─────────────────────────────────────

def test_t1_dashboard_is_empty_for_the_cleared_crop(admin_client, predictions):
    """REGRESSION GUARD. Change 1's empty state is what appears after a clear."""
    predictions.add('Rice', barangay='Tortugas', pest='Brown Planthopper')
    predictions.add('Rice', barangay='Tortugas', pest='Rice Blast')

    resp = _clear(admin_client, 'Rice', expected_rows=2)
    assert resp.status_code == 200

    html = admin_client.get('/dashboard?crop=Rice').get_data(as_text=True)

    # Change 1's copy, with the crop named.
    assert 'No saved predictions for Rice.' in html
    assert 'The Dashboard shows prediction history.' in html

    # Nothing leaked in from any other source.
    monthly = json.loads(re.search(r'const\s+monthlyData\s*=\s*(\{.*?\});',
                                   html, re.S).group(1))
    pest = json.loads(re.search(r'const\s+pestData\s*=\s*(\{.*?\});',
                                html, re.S).group(1))
    assert monthly['labels'] == [] and monthly['values'] == []
    assert pest['labels'] == [] and pest['values'] == []

    # A crop filter is active, so the scope line is the FILTERED variant
    # (dashboard.html renders the "Computed over all N" wording only when both
    # filters are 'All'). Assert the one the page actually shows.
    scope = re.search(
        r'Computed over the filtered records only\s*\(\s*All Barangays\s*/\s*'
        r'Rice\s*\S\s*(\d+)\s*record', html)
    assert scope, 'the filtered scope line is missing'
    assert scope.group(1) == '0'

    sev = [int(v) for v in re.findall(r'sev-kpi-value">\s*(\d+)\s*<', html)]
    assert sev == [0, 0, 0]


def test_t1b_dashboard_empty_state_names_the_barangay_too(admin_client,
                                                          predictions):
    """REGRESSION GUARD. Change 1's two-clause copy still composes after a clear."""
    predictions.add('Rice', barangay='Ibayo')
    _clear(admin_client, 'Rice', expected_rows=1)

    html = admin_client.get(
        '/dashboard?crop=Rice&barangay=Ibayo').get_data(as_text=True)
    assert 'No saved predictions for Rice in Ibayo.' in html


# ── T2 — Prediction Intelligence reports the row absent ──────────────────────

def test_t2_prediction_intelligence_reports_the_cleared_row_absent(
        admin_client, predictions):
    """DISCRIMINATOR. Fails if the clear does not invalidate the cache.

    The payload is deliberately loaded BEFORE the clear so the cache is warm —
    which is the only state in which this can fail.
    """
    pid = predictions.add('Rice', barangay='Tortugas',
                          pest='Brown Planthopper')

    before = pa.get_prediction_intelligence(pid)
    assert before['exists'] is True
    assert pid in pa._cache, 'the cache was not warm; this test proves nothing'
    bullet = before['sections']['explanation']['bullets'][0]

    _clear(admin_client, 'Rice', expected_rows=1)

    after = pa.get_prediction_intelligence(pid)
    assert after['exists'] is False, (
        'Prediction Intelligence is still serving a cleared prediction')
    assert 'Brown Planthopper' not in json.dumps(after, ensure_ascii=False)
    assert bullet not in json.dumps(after, ensure_ascii=False)

    # And through the HTTP surface an administrator actually uses.
    assert admin_client.get(
        '/admin/prediction-intelligence/%d/data' % pid).status_code == 404


# ── T3 — other crops untouched ───────────────────────────────────────────────

def test_t3_other_crops_are_untouched(admin_client, predictions):
    """REGRESSION GUARD. Clearing Rice leaves Mango and Eggplant intact."""
    predictions.add('Rice', pest='Brown Planthopper')
    mango_pid = predictions.add('Mango', barangay='Ibayo',
                                pest='Mango Fruit Fly', month=3,
                                growth_stage='Flowering')
    egg_pid = predictions.add('Eggplant', barangay='Tenejero',
                              pest='Eggplant Fruit and Shoot Borer',
                              month=5, growth_stage='Fruiting')

    mango_before = pa.get_prediction_intelligence(mango_pid)

    _clear(admin_client, 'Rice', expected_rows=1)

    assert predictions.count('Rice') == 0
    assert predictions.count('Mango') == 1
    assert predictions.count('Eggplant') == 1

    # Prediction Intelligence still correct for both.
    assert pa.get_prediction_intelligence(mango_pid)['exists'] is True
    assert pa.get_prediction_intelligence(egg_pid)['exists'] is True
    assert pa.get_prediction_intelligence(mango_pid) is mango_before, (
        'a Rice clear evicted Mango from the cache')

    # And still on the Dashboard.
    html = admin_client.get('/dashboard?crop=Mango').get_data(as_text=True)
    pest = json.loads(re.search(r'const\s+pestData\s*=\s*(\{.*?\});',
                                html, re.S).group(1))
    assert pest['labels'] == ['Mango Fruit Fly']


# ── T4 — the Corn scope ──────────────────────────────────────────────────────

def test_t4_corn_is_reachable_and_clearable(admin_client, predictions):
    """DISCRIMINATOR. Fails if the scope list comes from routes.CROP_TYPES.

    'Corn' exists in the table and is absent from that constant, so a UI built
    from the constant can never clear it.
    """
    from app.routes import CROP_TYPES
    assert 'Corn' not in CROP_TYPES, 'premise changed: Corn is now a CROP_TYPE'

    predictions.add('Corn', barangay='Ibayo', pest='Corn Earworm',
                    severity='Moderate', month=3, growth_stage='Maturity')
    predictions.add('Rice')

    # Offered as a scope…
    assert 'Corn' in [s['crop'] for s in pc.scopes()]
    page = admin_client.get('/admin/predictions').get_data(as_text=True)
    assert 'Corn' in page

    # …and actually clearable.
    resp = _clear(admin_client, 'Corn', expected_rows=1)
    assert resp.status_code == 200
    assert predictions.count('Corn') == 0
    assert predictions.count('Rice') == 1


# ── T5 — the export ──────────────────────────────────────────────────────────

def test_t5_export_matches_what_was_deleted_and_the_recorded_hash(
        admin_client, predictions, audit):
    """REGRESSION GUARD. The file on disk is the rows, and the hash is its hash."""
    predictions.add('Rice', barangay='Tortugas', pest='Brown Planthopper')
    predictions.add('Rice', barangay='Central', pest='Rice Blast',
                    severity='Low', confidence=None, rainfall=None)

    _clear(admin_client, 'Rice', expected_rows=2)

    row = audit('Rice')[0]
    fields = dict(re.findall(r'(\w+)=([^;]+)', row['details']))
    export_rel = fields['export'].strip()
    recorded_hash = fields['sha256'].strip()

    path = os.path.join(pc.BASE_DIR, export_rel.replace('/', os.sep))
    assert os.path.isfile(path), 'the export named in the audit row is missing'

    # The hash in the audit row is the hash of the file on disk.
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            h.update(chunk)
    assert h.hexdigest() == recorded_hash

    with open(path, encoding='utf-8') as f:
        data = json.load(f)

    assert data['crop_type'] == 'Rice'
    assert data['row_count'] == 2 and len(data['rows']) == 2
    assert {r['predicted_pest'] for r in data['rows']} == {
        'Brown Planthopper', 'Rice Blast'}
    assert {r['barangay'] for r in data['rows']} == {'Tortugas', 'Central'}

    # JSON rather than CSV so a NULL is still a NULL in the only surviving copy.
    blast = [r for r in data['rows'] if r['predicted_pest'] == 'Rice Blast'][0]
    assert blast['confidence'] is None
    assert blast['rainfall'] is None

    # Every stored column is present, not just the ones the UI shows.
    conn = get_db()
    cols = [r[1] for r in conn.execute('PRAGMA table_info(predictions)')]
    conn.close()
    assert data['columns'] == cols
    assert set(data['rows'][0]) == set(cols)


# ── T6 — the audit row ───────────────────────────────────────────────────────

def test_t6_audit_row_carries_every_required_field(admin_client, predictions,
                                                   audit):
    """REGRESSION GUARD. The row can answer what was cleared without the file."""
    predictions.add('Rice', barangay='Tortugas', pest='Brown Planthopper')
    predictions.add('Rice', barangay='Central', pest='Rice Blast')

    before = pc.scope('Rice')
    _clear(admin_client, 'Rice', expected_rows=2)

    rows = audit('Rice')
    assert len(rows) == 1, 'expected exactly one audit row for this clear'
    row = rows[0]

    assert row['action'] == 'Predictions Cleared'
    assert row['target'] == 'Rice'
    assert row['status'] == 'Success'
    assert row['username'] == 'admin'
    assert row['created_at']

    fields = dict(re.findall(r'(\w+)=([^;]+)', row['details']))
    assert fields['crop'].strip() == 'Rice'
    assert fields['rows'].strip() == '2'
    assert fields['earliest'].strip() == before['earliest']
    assert fields['latest'].strip() == before['latest']
    assert fields['export'].strip().startswith('backups/predictions/rice/') \
        or 'predictions_rice_' in fields['export']
    assert re.fullmatch(r'[0-9a-f]{64}', fields['sha256'].strip())
    assert fields['actor'].strip() == 'admin'
    assert fields['at'].strip()


def test_t6b_a_refused_confirmation_is_audited_and_deletes_nothing(
        admin_client, predictions, audit):
    """REGRESSION GUARD. A POST that did not come from the dialog leaves a
    Failed row and all rows."""
    predictions.add('Rice')

    resp = _clear(admin_client, 'Rice', confirm=False, expected_rows=1)
    assert resp.status_code == 200

    assert predictions.count('Rice') == 1
    rows = audit('Rice')
    assert len(rows) == 1
    assert rows[0]['status'] == 'Failed'
    assert 'not confirmed' in rows[0]['details']


def test_t6c_a_stale_row_count_is_refused_and_audited(admin_client,
                                                      predictions, audit):
    """REGRESSION GUARD. The count race between screen and submit is caught."""
    predictions.add('Rice')
    predictions.add('Rice')

    # The confirmation screen had been opened when there was only one row.
    resp = _clear(admin_client, 'Rice', expected_rows=1)
    assert resp.status_code == 200

    assert predictions.count('Rice') == 2, 'rows were deleted despite the race'
    rows = audit('Rice')
    assert len(rows) == 1 and rows[0]['status'] == 'Failed'
    assert 'changed while the confirmation was open' in rows[0]['details']


# ── T7 — failure injection ───────────────────────────────────────────────────

def test_t7_export_failure_deletes_nothing_and_claims_nothing(
        admin_client, predictions, audit, monkeypatch):
    """DISCRIMINATOR. Fails if the delete runs before the export is verified."""
    predictions.add('Rice', pest='Brown Planthopper')
    predictions.add('Rice', pest='Rice Blast')

    def unwritable(*a, **k):
        raise OSError('read-only file system (simulated)')

    monkeypatch.setattr(pc, '_write_export', unwritable)

    resp = _clear(admin_client, 'Rice', expected_rows=2)
    assert resp.status_code == 200

    # Nothing deleted.
    assert predictions.count('Rice') == 2

    # And no audit row claims a clear happened.
    rows = audit('Rice')
    assert len(rows) == 1
    assert rows[0]['status'] == 'Failed'
    assert 'could not be written or verified' in rows[0]['details']
    assert not any(r['status'] == 'Success' for r in rows)


def test_t7b_a_verification_mismatch_stops_the_clear(admin_client,
                                                     predictions, audit):
    """DISCRIMINATOR (same ordering property, via the read-back check).

    The export is written truthfully but reports the wrong count on read-back;
    the clear must abort rather than trust it.
    """
    predictions.add('Rice')
    predictions.add('Rice')

    ok, message, info = pc.clear('Rice', username='admin', expected_rows=2)
    assert ok, message
    # Sanity: the happy path really does verify — now break it deliberately.

    predictions.add('Rice')
    real_load = json.load

    def lying_load(fp, *a, **k):
        data = real_load(fp, *a, **k)
        if isinstance(data, dict) and data.get('kind') == \
                'pestdss.predictions.export':
            data['row_count'] = 999
        return data

    import app.prediction_clear as mod
    original = mod.json.load
    mod.json.load = lying_load
    try:
        ok2, message2, _ = mod.clear('Rice', username='admin', expected_rows=1)
    finally:
        mod.json.load = original

    assert ok2 is False
    assert 'does not contain the rows it should' in message2
    assert predictions.count('Rice') == 1, 'rows were deleted despite a bad export'


# ── T8 — datasets, models and Crop Intelligence untouched ────────────────────

def test_t8_datasets_models_and_crop_intelligence_are_untouched(
        admin_client, predictions):
    """REGRESSION GUARD. A predictions clear is not a dataset removal.

    No existing fixture covers this: Change 2's
    test_dataset_and_model_caches_are_not_disturbed guards which CACHES the
    invalidator reaches, not what this action does to files on disk.
    """
    from app import datasets as ds

    predictions.add('Rice', pest='Brown Planthopper')

    fingerprints_before = {k: ds.fingerprint(k)
                           for k in ('rice', 'mango', 'eggplant', 'weather')}
    models_before = sorted(os.listdir(os.path.join(pc.BASE_DIR, 'models')))

    _clear(admin_client, 'Rice', expected_rows=1)

    assert {k: ds.fingerprint(k)
            for k in ('rice', 'mango', 'eggplant', 'weather')} == \
        fingerprints_before, 'a predictions clear altered a training dataset'
    assert sorted(os.listdir(os.path.join(pc.BASE_DIR, 'models'))) == \
        models_before, 'a predictions clear altered the models tree'

    # Crop Intelligence still renders, and still says the dataset is present.
    resp = admin_client.get('/crop-intelligence')
    assert resp.status_code == 200

    # The dataset card still reports the Rice dataset as available.
    meta = ds.get_meta('rice')
    assert meta['exists'] is True


# ── the named trap ───────────────────────────────────────────────────────────

def test_the_clear_path_does_not_call_the_misleadingly_named_mlops_helper():
    """mlops._clear_prediction_caches clears analytics/model caches, not these.

    Pinned as a test because the name is the trap: it reads exactly like the
    function this feature needs and would silently do nothing for it.

    Checked over the AST rather than the source text — the module's own comment
    names the wrong function in order to warn about it, and a substring search
    would match that comment and fail on a correct implementation.
    """
    import ast
    import inspect

    tree = ast.parse(inspect.getsource(pc))
    called = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            if isinstance(fn, ast.Attribute):
                called.add(fn.attr)
            elif isinstance(fn, ast.Name):
                called.add(fn.id)

    assert '_clear_prediction_caches' not in called, (
        'prediction_clear calls mlops._clear_prediction_caches, which clears '
        'analytics and model caches — not prediction caches')
    assert 'invalidate_prediction_caches' in called, (
        'prediction_clear never calls the real prediction-cache invalidator')
