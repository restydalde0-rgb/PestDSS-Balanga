"""Forecast lifecycle: fit / approve / activate / restore, dataset change, audit.

Covers required cases 10-14, 17, 18. Every run writes to the sandbox version
directory and the temporary database (see tests/conftest.py) — no live artifact,
prediction record or active version is touched.
"""
import json
import os
import time

import pytest

from app import forecast_ops as ops

# Their own frozen Rice table, never the live one: the forecast subprocess
# reads its input from disk, and production data must not decide whether
# these tests pass. See conftest.sandboxed_rice_table.
pytestmark = pytest.mark.usefixtures('sandboxed_rice_table')

TRACK = 'forecast_rice'


def _wait_for_job(timeout=180):
    start = time.time()
    while ops.get_status()['running']:
        if time.time() - start > timeout:
            pytest.fail('forecast run did not finish within the timeout')
        time.sleep(0.3)
    return ops.get_status()['last_result']


def _audit(action=None):
    from app.db import get_db
    conn = get_db()
    if action:
        rows = conn.execute("SELECT * FROM audit_log WHERE action = ? ORDER BY id",
                            (action,)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM audit_log ORDER BY id").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def _reset_track():
    """Clear this track's registry rows so each test starts from a known state."""
    from app.db import get_db
    conn = get_db()
    conn.execute("DELETE FROM forecast_versions WHERE track = ?", (TRACK,))
    conn.commit()
    conn.close()
    from app import forecast_active
    forecast_active.invalidate()


@pytest.fixture
def fresh_track(app):
    _reset_track()
    yield
    _reset_track()


@pytest.fixture
def candidate(app, fresh_track):
    """One completed backtest run, left as an unapproved draft."""
    ok, msg = ops.start_backtest(TRACK, 'pytest')
    assert ok, msg
    result = _wait_for_job()
    assert result['status'] == 'Success', result['detail']
    version = ops.list_versions(TRACK)[0]
    return version


# ── 10-11. Fit does not activate; activation requires approval ───────────────

def test_fit_does_not_automatically_activate(candidate):
    """CASE 10."""
    assert candidate['approval_status'] == 'draft'
    assert candidate['activation_status'] == 'never'
    assert candidate['active'] == 0
    assert ops.active_version(TRACK) is None
    assert ops.forecast_status(TRACK)['state'] == ops.S_AWAITING_APPROVAL


def test_activation_requires_approval(candidate):
    """CASE 11."""
    ok, msg = ops.activate(candidate['id'], 'pytest')
    assert ok is False
    assert 'not been approved' in msg
    assert ops.active_version(TRACK) is None


def test_approve_then_activate_succeeds(candidate):
    ok, msg = ops.approve(candidate['id'], 'pytest', note='unit test')
    assert ok, msg
    assert 'still NOT active' in msg
    assert ops.active_version(TRACK) is None      # approval alone changes nothing

    ok, msg = ops.activate(candidate['id'], 'pytest')
    assert ok, msg
    active = ops.active_version(TRACK)
    assert active and active['id'] == candidate['id']
    assert active['activation_status'] == 'active'
    assert ops.forecast_status(TRACK)['state'] == ops.S_ACTIVE


# ── 12. Failed activation preserves the previous active forecast ─────────────

def test_failed_activation_preserves_the_previous_active_forecast(candidate,
                                                                 sandbox_dir):
    """CASE 12: fault-injected by removing an artifact from the new package."""
    ops.approve(candidate['id'], 'pytest')
    ops.activate(candidate['id'], 'pytest')
    first_label = ops.active_version(TRACK)['version_label']

    ok, _ = ops.start_backtest(TRACK, 'pytest')
    assert ok
    assert _wait_for_job()['status'] == 'Success'
    second = ops.list_versions(TRACK)[0]
    assert second['id'] != candidate['id']
    ops.approve(second['id'], 'pytest')

    # Sabotage the new package, then try to activate it.
    victim = os.path.join(str(sandbox_dir), second['version_label'],
                          'forecast_output.json')
    os.remove(victim)

    ok, msg = ops.activate(second['id'], 'pytest')
    assert ok is False
    assert 'verification failed' in msg
    assert 'retained' in msg

    still = ops.active_version(TRACK)
    assert still is not None, 'the active forecast was lost'
    assert still['version_label'] == first_label
    # The failure is recorded on the candidate, not the incumbent.
    assert ops.get_version(second['id'])['activation_status'] == 'activation_failed'
    rows = [r for r in _audit('Forecast Version Activation')
            if r['target'] == second['version_label']]
    assert rows and rows[-1]['status'] == 'Failed'


def test_a_failed_run_leaves_no_registry_row(app, fresh_track, monkeypatch):
    """A crashed run must not register a version at all."""
    before = len(ops.list_versions(TRACK))
    monkeypatch.setattr(ops, 'RUNNER',
                        os.path.join(ops.BASE_DIR, 'scripts', 'does_not_exist.py'))
    ok, _ = ops.start_backtest(TRACK, 'pytest')
    assert ok
    result = _wait_for_job()
    assert result['status'] == 'Failed'
    assert 'unchanged' in result['detail']
    assert len(ops.list_versions(TRACK)) == before
    assert any(r['action'] == 'Forecast Run Failure' for r in _audit())


# ── 13-14. Dataset change behaviour ──────────────────────────────────────────

def test_dataset_change_marks_the_track_needs_revalidation(candidate):
    """CASE 13."""
    ops.approve(candidate['id'], 'pytest')
    ops.activate(candidate['id'], 'pytest')
    assert ops.forecast_status(TRACK)['state'] == ops.S_ACTIVE

    from app.db import get_db
    conn = get_db()
    conn.execute("UPDATE forecast_versions SET dataset_fingerprint = 'changed0000000' "
                 "WHERE id = ?", (candidate['id'],))
    conn.commit()
    conn.close()
    from app import forecast_active
    forecast_active.invalidate()

    status = ops.forecast_status(TRACK)
    assert status['state'] == ops.S_NEEDS_REVALIDATION
    assert status['stale'] is True
    assert 'previous approved forecast version' in status['detail']


def test_stale_forecast_is_still_served_with_disclosure(candidate):
    """CASE 14: latest dataset for history, previous approved forecast disclosed."""
    from app import forecast_active
    ops.approve(candidate['id'], 'pytest')
    ops.activate(candidate['id'], 'pytest')

    from app.db import get_db
    conn = get_db()
    conn.execute("UPDATE forecast_versions SET dataset_fingerprint = 'changed0000000' "
                 "WHERE id = ?", (candidate['id'],))
    conn.commit()
    conn.close()
    forecast_active.invalidate()

    pkg = forecast_active.get_active_package('Rice')
    assert pkg is not None, 'the approved forecast must stay live after a change'
    assert pkg['stale'] is True
    assert pkg['dataset_status'] == 'Stale'
    assert 'Historical charts use the latest dataset' in pkg['stale_notice']
    assert 'previous approved forecast version' in pkg['stale_notice']


# ── 17. Restore ───────────────────────────────────────────────────────────────

def test_version_restore_activates_the_selected_previous_version(candidate):
    """CASE 17."""
    ops.approve(candidate['id'], 'pytest')
    ops.activate(candidate['id'], 'pytest')
    first_id = candidate['id']

    ok, _ = ops.start_backtest(TRACK, 'pytest')
    assert ok and _wait_for_job()['status'] == 'Success'
    second = ops.list_versions(TRACK)[0]
    ops.approve(second['id'], 'pytest')
    ops.activate(second['id'], 'pytest')
    assert ops.active_version(TRACK)['id'] == second['id']

    ok, msg = ops.restore(first_id, 'pytest')
    assert ok, msg
    assert ops.active_version(TRACK)['id'] == first_id
    assert ops.get_version(second['id'])['activation_status'] == 'superseded'
    assert any(r['target'] == candidate['version_label']
               for r in _audit('Forecast Version Restore'))


def test_restore_refuses_an_unapproved_version(candidate):
    ok, msg = ops.restore(candidate['id'], 'pytest')
    assert ok is False and 'never approved' in msg


def test_restore_refuses_when_artifacts_are_missing(candidate, sandbox_dir):
    """A hollow pointer must never become active."""
    ops.approve(candidate['id'], 'pytest')
    ops.activate(candidate['id'], 'pytest')
    ok, _ = ops.start_backtest(TRACK, 'pytest')
    assert ok and _wait_for_job()['status'] == 'Success'
    second = ops.list_versions(TRACK)[0]
    ops.approve(second['id'], 'pytest')
    ops.activate(second['id'], 'pytest')

    import shutil
    shutil.rmtree(os.path.join(str(sandbox_dir), candidate['version_label']))
    ok, msg = ops.restore(candidate['id'], 'pytest')
    assert ok is False and 'verification failed' in msg
    assert ops.active_version(TRACK)['id'] == second['id']


def test_only_one_version_can_be_active_per_track(candidate):
    """The partial unique index is the structural guarantee."""
    ops.approve(candidate['id'], 'pytest')
    ops.activate(candidate['id'], 'pytest')
    from app.db import get_db
    conn = get_db()
    n = conn.execute("SELECT COUNT(*) FROM forecast_versions "
                     "WHERE track = ? AND active = 1", (TRACK,)).fetchone()[0]
    conn.close()
    assert n == 1


# ── 18. Audit trail ───────────────────────────────────────────────────────────

def test_audit_rows_are_written_for_all_required_mutations(candidate):
    """CASE 18."""
    ops.validate_dataset(TRACK, username='pytest')
    ops.approve(candidate['id'], 'pytest')
    ops.activate(candidate['id'], 'pytest')

    actions = {r['action'] for r in _audit()}
    for required in ('Forecast Dataset Validation', 'Forecast Backtest Start',
                     'Forecast Backtest Finish', 'Forecast Candidate Approval',
                     'Forecast Version Activation'):
        assert required in actions, f'missing audit action: {required}'

    row = [r for r in _audit('Forecast Version Activation')][-1]
    assert row['username'] == 'pytest'
    assert row['target'] == candidate['version_label']
    assert TRACK in row['details']
    assert 'fingerprint' in row['details']


def test_audit_details_never_contain_secrets(candidate):
    ops.approve(candidate['id'], 'pytest')
    ops.activate(candidate['id'], 'pytest')
    for row in _audit():
        blob = json.dumps(dict(row)).lower()
        for banned in ('password', 'secret_key', 'api_key', 'apikey',
                       'visual_crossing_api_key', 'password_hash'):
            assert banned not in blob, f'{banned} leaked into audit: {row}'


# ── Artifact package ──────────────────────────────────────────────────────────

def test_run_produces_the_complete_artifact_package(candidate, sandbox_dir):
    vdir = os.path.join(str(sandbox_dir), candidate['version_label'])
    for name in ops.REQUIRED_ARTIFACTS:
        path = os.path.join(vdir, name)
        assert os.path.exists(path), f'missing artifact: {name}'
        assert os.path.getsize(path) > 0, f'empty artifact: {name}'
    assert os.path.exists(os.path.join(vdir, 'run.log'))


def test_version_row_records_the_required_metadata(candidate):
    for field in ('track', 'crop', 'version_label', 'archive_dir',
                  'dataset_file', 'dataset_fingerprint', 'series_fingerprint',
                  'n_real', 'n_generated', 'n_months', 'n_active_months',
                  'n_zero_months', 'forecast_scope', 'readiness_status',
                  'champion_method', 'runner_up_method', 'primary_metric',
                  'primary_metric_value', 'mae', 'rmse', 'smape', 'mase',
                  'coverage80', 'coverage95', 'horizon_months',
                  'forecast_start', 'forecast_end', 'validation_status',
                  'created_by', 'created_at', 'approval_status',
                  'activation_status'):
        assert candidate.get(field) is not None, f'version field not recorded: {field}'
    assert candidate['limitations'], 'limitations were not recorded'
    assert candidate['backtest_design']['n_folds'] >= 3


def test_artifact_paths_reject_traversal_and_unlisted_files(candidate):
    assert ops.artifact_path(candidate, 'forecast_output.json') is not None
    for bad in ('../../predictions.db', '..\\..\\predictions.db',
                'secret.txt', '/etc/passwd', 'run.log/../../x'):
        assert ops.artifact_path(candidate, bad) is None, bad


def test_invalid_track_names_are_rejected():
    for bad in ('forecast_bogus', '../etc', '', None, 'rice', 'forecast_rice; DROP'):
        assert ops.valid_track(bad) is False
    assert ops.valid_track('forecast_rice') is True
