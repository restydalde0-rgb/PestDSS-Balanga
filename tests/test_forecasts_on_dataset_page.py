"""Forecast Model Management lives inside Dataset Management.

WHAT CHANGED
At the administrator's request the Forecast Model Management page was folded
into Dataset Management, keeping three things: each crop's live forecast
(method, version, backtest MASE), the reason when a crop's data produced no
forecast, and the forecast version history with rollback. The page's detailed
analysis, manual Validate / Fit & Backtest runs and the Approve / Reject /
Activate steps were removed: forecasts come only from the automated pipeline
(import, restore, Retrain now) and go live on their own.

WHAT IS TESTED
  1. The page and its script are gone; nothing links to them.
  2. The Forecasts section shows each crop's live forecast and, when the
     newest run produced none, why -- and not an older reason after a success.
  3. The version history: which versions are restorable, and Restore puts a
     never-approved version live WITH the decision recorded.
  4. The section repaints itself when a run ends (no reload), and the page
     still renders when the forecast registry cannot be read.

SANDBOX -- IN FROM THE FIRST LINE
Nothing forecasts or trains here. The forecast registry is a throw-away
database built from the app's own schema; version folders live in tmp_path.
Lock and job-state files are per-test (conftest), which hashes every live
file around the session.
"""
import io
import json
import os
import sqlite3
import subprocess as _sp
import types

import pytest

from app import forecast_ops as fops
from app import forecast_sections as fsec
from app import mlops
from app import pipeline_runs as pr

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE_DB = os.path.join(REPO_ROOT, 'predictions.db')
TEMPLATES = os.path.join(REPO_ROOT, 'templates')
ADMIN_ML_JS = os.path.join(REPO_ROOT, 'static', 'js', 'admin_ml.js')


@pytest.fixture(autouse=True)
def _no_process_may_start(monkeypatch):
    def _refuse(*_a, **_k):
        raise AssertionError('a test in this module tried to launch a process')
    for mod in (mlops, fops):
        monkeypatch.setattr(mod, 'subprocess',
                            types.SimpleNamespace(Popen=_refuse,
                                                  STDOUT=_sp.STDOUT,
                                                  TimeoutExpired=_sp.TimeoutExpired))
    assert os.path.abspath(fops.DB_PATH) != os.path.abspath(LIVE_DB)
    yield


@pytest.fixture
def fdb(tmp_path, monkeypatch):
    """A forecast registry with the real forecast_versions schema, plus
    pipeline_runs, in a throw-away database. Version folders in tmp_path."""
    src = sqlite3.connect(fops.DB_PATH)
    ddl = [r[0] for r in src.execute(
        "SELECT sql FROM sqlite_master WHERE tbl_name = 'forecast_versions' "
        "AND sql IS NOT NULL")]
    src.close()
    db = str(tmp_path / 'fc.db')
    conn = sqlite3.connect(db)
    for statement in ddl:
        conn.execute(statement)
    pr.ensure_table(conn)
    conn.commit()
    monkeypatch.setattr(fops, 'DB_PATH', db)
    monkeypatch.setattr(fops, 'BASE_DIR', str(tmp_path))
    # version_dir() confines every archive to VERSIONS_DIR -- point it here.
    monkeypatch.setattr(fops, 'VERSIONS_DIR', str(tmp_path / 'versions'))
    monkeypatch.setattr(fops, 'log_action', lambda *a, **k: None)
    monkeypatch.setattr(fops, 'current_dataset_fingerprint', lambda t: 'FP')
    yield types.SimpleNamespace(conn=conn, db=db, root=tmp_path)
    conn.close()


def _fv(f, label, track='forecast_mango', approval='approved', active=0,
        activation='never', validation='passed', run_status='backtested',
        mase=0.8, created='2026-09-20 10:00:00', with_dir=True):
    rel = 'versions/' + label
    if with_dir:
        d = os.path.join(str(f.root), rel)
        os.makedirs(d, exist_ok=True)
        with io.open(os.path.join(d, 'forecast_output.json'), 'w',
                     encoding='utf-8') as fh:
            json.dump({'method_label': 'Linear Trend'}, fh)
    f.conn.execute(
        "INSERT INTO forecast_versions (track, crop, version_label, archive_dir, "
        "champion_method, primary_metric_value, approval_status, active, "
        "activation_status, validation_status, run_status, created_at, "
        "dataset_fingerprint) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'FP')",
        (track, fops.track_crop(track), label, rel, 'linear_trend', mase,
         approval, active, activation, validation, run_status, created))
    f.conn.commit()
    return f.conn.execute('SELECT id FROM forecast_versions WHERE '
                          'version_label = ?', (label,)).fetchone()[0]


def _row(f, vid):
    f.conn.row_factory = sqlite3.Row
    try:
        return dict(f.conn.execute('SELECT * FROM forecast_versions WHERE id=?',
                                   (vid,)).fetchone())
    finally:
        f.conn.row_factory = None


# ══════════════════════════════════════════════ 1. the page is gone

def test_the_page_and_its_script_are_gone():
    assert not os.path.exists(os.path.join(TEMPLATES, 'admin_forecast.html'))
    assert not os.path.exists(os.path.join(REPO_ROOT, 'static', 'js',
                                           'forecast_dashboard.js'))
    for dirpath, _d, files in os.walk(TEMPLATES):
        for name in files:
            if name.endswith('.html'):
                text = io.open(os.path.join(dirpath, name), encoding='utf-8').read()
                assert 'admin.forecast_page' not in text, name


def test_the_menu_has_no_forecast_entry(admin_client):
    html = admin_client.get('/admin/datasets').get_data(as_text=True)
    assert 'data-i18n="nav-forecast"' not in html


# ══════════════════════════════════════════════ 2. the section

def test_the_section_shows_each_crops_live_forecast(admin_client, fdb):
    """THE GUARD for the merge: the live forecast, per crop, on this page."""
    _fv(fdb, 'forecast_mango_vLIVE', active=1, activation='active', mase=0.749)
    html = admin_client.get('/admin/datasets').get_data(as_text=True)
    assert 'id="forecasts"' in html
    row = html[html.index('data-fc-crop="forecast_mango"'):]
    row = row[:row.index('</tr>')]
    assert 'forecast_mango_vLIVE' in row
    assert 'Linear Trend' in row and '0.749' in row and 'Live' in row
    rice = html[html.index('data-fc-crop="forecast_rice"'):]
    assert 'No live forecast' in rice[:rice.index('</tr>')]


def test_the_section_says_why_the_newest_run_produced_nothing(admin_client,
                                                              fdb):
    _fv(fdb, 'forecast_rice_vOLD', track='forecast_rice', active=1,
        activation='active')
    pr.record(fdb.db, system=pr.SYSTEM_FORECAST, track='forecast_rice',
              outcome=pr.OUTCOME_NOT_PRODUCED, stage='readiness',
              reason='Year-over-year counts do not vary, so MASE is undefined.',
              details={'failed_checks': [{'label': 'Backtest feasible',
                                          'detail': 'zero seasonal variation'}]})
    html = admin_client.get('/admin/datasets').get_data(as_text=True)
    why = html[html.index('data-fc-why="forecast_rice"'):]
    why = why[:why.index('</tr>')]
    assert 'Not produced' in why
    assert 'MASE is undefined' in why and 'zero seasonal variation' in why
    assert 'The live forecast above was kept.' in why


def test_an_old_reason_is_not_shown_after_a_later_success(fdb):
    pr.record(fdb.db, system=pr.SYSTEM_FORECAST, track='forecast_mango',
              outcome=pr.OUTCOME_NOT_PRODUCED, reason='too short')
    pr.record(fdb.db, system=pr.SYSTEM_FORECAST, track='forecast_mango',
              outcome=pr.OUTCOME_SUCCEEDED, reason='ok')
    mango = next(c for c in fsec.dataset_page()['crops']
                 if c['track'] == 'forecast_mango')
    assert mango['why'] is None


def test_the_page_still_renders_when_the_registry_cannot_be_read(admin_client,
                                                                 monkeypatch):
    def _boom():
        raise sqlite3.OperationalError('no such table: forecast_versions')
    monkeypatch.setattr(fsec, 'dataset_page', _boom)
    resp = admin_client.get('/admin/datasets')
    assert resp.status_code == 200
    assert 'forecast registry could not be read' in resp.get_data(as_text=True)


# ══════════════════════════════════════════════ 3. version history

def test_which_versions_are_restorable(fdb):
    ok = _row(fdb, _fv(fdb, 'forecast_mango_vDRAFT', approval='draft'))
    live = _row(fdb, _fv(fdb, 'forecast_mango_vLIVE', active=1,
                         activation='active'))
    failed = _row(fdb, _fv(fdb, 'forecast_mango_vBAD', validation='failed'))
    nofiles = _row(fdb, _fv(fdb, 'forecast_mango_vGONE', with_dir=False))
    notrun = _row(fdb, _fv(fdb, 'forecast_mango_vFAIL',
                           run_status='backtest_failed'))
    assert fops.restorable(ok) is True
    for v in (live, failed, nofiles, notrun):
        assert fops.restorable(v) is False, v['version_label']


def test_the_history_offers_restore_only_where_it_can_work(admin_client, fdb):
    draft = _fv(fdb, 'forecast_mango_vDRAFT', approval='draft',
                created='2026-09-21 10:00:00')
    _fv(fdb, 'forecast_mango_vLIVE', active=1, activation='active',
        created='2026-09-22 10:00:00')
    html = admin_client.get('/admin/datasets').get_data(as_text=True)
    card = html[html.index('id="forecastVersionsCard"'):]
    d = card[card.index('data-fc-version="%d"' % draft):]
    assert 'fc-restore-btn' in d[:d.index('</tr>')]
    live = card[card.index('forecast_mango_vLIVE'):]
    assert 'fc-restore-btn' not in live[:live.index('</tr>')]


def test_restoring_a_draft_puts_it_live_and_records_who_decided(admin_client,
                                                                fdb,
                                                                monkeypatch):
    """With no Approve button, the history is the only way to put a version
    that never went live automatically live -- and the decision is written."""
    monkeypatch.setattr(fops, 'verify_package', lambda v: (True, []))
    monkeypatch.setattr(fops, '_invalidate_active_cache', lambda *a: None,
                        raising=False)
    old = _fv(fdb, 'forecast_mango_vOLD', active=1, activation='active')
    draft = _fv(fdb, 'forecast_mango_vDRAFT', approval='draft')
    resp = admin_client.post('/admin/forecast/version/%d/restore' % draft,
                             data={'csrf_token': admin_client.csrf})
    assert resp.status_code in (302, 303)
    assert resp.headers['Location'].endswith('/admin/datasets#forecasts')
    new = _row(fdb, draft)
    assert new['active'] == 1 and new['approval_status'] == 'approved'
    assert new['approved_by'] == 'admin'
    assert 'version history' in (new['approval_note'] or '')
    assert _row(fdb, old)['active'] == 0


def test_a_refused_restore_changes_nothing(fdb):
    bad = _fv(fdb, 'forecast_mango_vBAD', approval='draft', validation='failed')
    ok, msg = fops.restore_any(bad, 'admin')
    assert not ok and 'cannot be restored' in msg
    assert _row(fdb, bad)['approval_status'] == 'draft'
    assert _row(fdb, bad)['active'] == 0


# ══════════════════════════════════════════════ 4. repaint + access

def test_the_section_endpoint_renders_the_same_template(admin_client, fdb):
    _fv(fdb, 'forecast_mango_vLIVE', active=1, activation='active')
    body = admin_client.get('/admin/datasets/forecasts-panel').get_data(
        as_text=True)
    assert body.strip().startswith('<div id="forecasts"')
    assert 'forecast_mango_vLIVE' in body
    page = admin_client.get('/admin/datasets').get_data(as_text=True)
    assert 'forecast_mango_vLIVE' in page


def test_the_section_endpoint_is_admin_only(staff_client):
    assert staff_client.get('/admin/datasets/forecasts-panel').status_code == 403


def test_a_finished_run_repaints_the_forecasts_section():
    js = io.open(ADMIN_ML_JS, encoding='utf-8').read()
    refresh = js[js.index('async function refreshReadiness('):]
    assert 'refreshForecasts();' in refresh[:refresh.index('\n  }\n')]
    body = js[js.index('async function refreshForecasts('):]
    body = body[:body.index('\n  }\n')]
    assert "fetch('/admin/datasets/forecasts-panel'" in body
    assert 'res.redirected' in body
    assert "querySelector('#forecasts')" in body and 'replaceWith' in body
    # Show-all survives the repaint: delegated from the document.
    assert "closest('#fcVersionsMore')" in js
