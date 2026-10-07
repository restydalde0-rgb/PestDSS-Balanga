"""ML Management lives inside Dataset Management -- one page for the pipeline.

WHAT CHANGED
At the administrator's request the ML Management page was folded into Dataset
Management. Kept, and moved: the live training console, the model scores
table, and the version history with rollback. Removed: the Awaiting Approval
panel (training now goes live on its own), the per-crop Train / Remove buttons
(imports and restores train; removing a dataset takes its model down), and the
advanced tools. A dataset whose records were edited gets one "Retrain now"
button on its card, running the same automated pipeline.

WHAT IS TESTED
  1. /admin/ml sends old links to the model section; nothing links to it.
  2. The Dataset Management page carries the moved sections and none of the
     removed ones; a candidate in the history is restorable from there.
  3. "Retrain now": shown only for a changed crop dataset, one lock handed to
     training with trigger 'retrain', refusals release the lock.
  4. The card's status lines say whether the new model/forecast is LIVE, and
     the stepper keeps its facts after a successful run.
  5. The page script carries no approval code and reports success as live.

SANDBOX -- IN FROM THE FIRST LINE
Real subprocesses are refused. `box` redirects models/, versions/ and the
registry into a throw-away tree; training is never started for real here.
Lock and job-state files are per-test (conftest), which hashes every live
file around the session.
"""
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess as _sp
import tempfile
import types

import joblib
import pytest

from app import datasets as ds
from app import forecast_ops as fops
from app import mlops, model_restore, model_review
from app import pipeline_lock
from app import pipeline_runs as pr
from app import pipeline_view
from app import schema_migrations as sm
from src import paths as P

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE_DB = os.path.join(REPO_ROOT, 'predictions.db')
TEMPLATES = os.path.join(REPO_ROOT, 'templates')
ADMIN_ML_JS = os.path.join(REPO_ROOT, 'static', 'js', 'admin_ml.js')


@pytest.fixture(autouse=True)
def _nothing_here_can_reach_a_live_path(tmp_path, monkeypatch):
    monkeypatch.delenv(P.MODELS_OUT_ENV, raising=False)
    deployed = tmp_path / '_deployed_sandbox'
    deployed.mkdir(exist_ok=True)
    monkeypatch.setattr(P, 'MODELS_DIR', str(deployed))

    def _refuse(*_a, **_k):
        raise AssertionError('a test in this module tried to launch a real '
                             'subprocess')

    for mod in (mlops, fops):
        monkeypatch.setattr(mod, 'subprocess',
                            types.SimpleNamespace(Popen=_refuse,
                                                  STDOUT=_sp.STDOUT,
                                                  TimeoutExpired=_sp.TimeoutExpired))
    assert os.path.abspath(mlops.DB_PATH) != os.path.abspath(LIVE_DB)
    yield


@pytest.fixture
def box(tmp_path, monkeypatch):
    root = tempfile.mkdtemp(prefix='_pytest_dspage_', dir=REPO_ROOT)
    models = os.path.join(root, 'models')
    versions = os.path.join(models, 'versions')
    os.makedirs(versions)
    db = str(tmp_path / 'reg.db')
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    conn.execute(sm.model_versions_ddl())
    sm.add_review_columns(conn)
    conn.commit()
    for mod, attr, val in ((mlops, 'BASE_DIR', root),
                           (mlops, 'MODELS_DIR', models),
                           (mlops, 'VERSIONS_DIR', versions),
                           (mlops, 'DB_PATH', db),
                           (model_restore, 'DB_PATH', db),
                           (model_review, 'DB_PATH', db)):
        monkeypatch.setattr(mod, attr, val)
    monkeypatch.setattr(mlops, 'log_action', lambda *a, **k: None)
    try:
        yield types.SimpleNamespace(root=root, models=models, versions=versions,
                                    db=db, conn=conn)
    finally:
        conn.close()
        shutil.rmtree(root, ignore_errors=True)


def _version(box, track, label, status, active=0):
    d = os.path.join(box.versions, label)
    os.makedirs(d, exist_ok=True)
    for name in (list(mlops.TRACK_FILES[track])
                 + list(mlops.COMPANION_FILES.get(track, []))):
        path = os.path.join(d, name)
        if name.endswith('.pkl'):
            joblib.dump({'marker': label}, path)
        else:
            with io.open(path, 'w', encoding='utf-8') as f:
                json.dump({'marker': label}, f)
    box.conn.execute(
        "INSERT INTO model_versions (track, version_label, archive_dir, "
        "metrics_json, trained_by, active, dataset_fingerprint, status) "
        "VALUES (?, ?, ?, '{}', 'pytest', ?, '{}', ?)",
        (track, label, os.path.relpath(d, box.root).replace(os.sep, '/'),
         active, status))
    box.conn.commit()
    return box.conn.execute('SELECT id FROM model_versions WHERE version_label=?',
                            (label,)).fetchone()[0]


# ══════════════════════════════════════════════ 1. the old page

def test_the_old_ml_page_address_lands_on_the_model_section(admin_client):
    resp = admin_client.get('/admin/ml')
    assert resp.status_code in (301, 302, 303)
    assert resp.headers['Location'].endswith('/admin/datasets#models')


def test_no_template_links_to_the_old_page_any_more():
    found = []
    for dirpath, _dirs, files in os.walk(TEMPLATES):
        for name in files:
            if name.endswith('.html'):
                text = io.open(os.path.join(dirpath, name), encoding='utf-8').read()
                if "admin.ml_page" in text:
                    found.append(name)
    assert found == []
    assert not os.path.exists(os.path.join(TEMPLATES, 'admin_ml.html'))
    assert not os.path.exists(os.path.join(TEMPLATES, '_ml_pending.html'))


def test_the_menu_has_no_ml_management_entry(admin_client):
    html = admin_client.get('/admin/datasets').get_data(as_text=True)
    assert 'data-i18n="nav-ml"' not in html


# ══════════════════════════════════════════════ 2. the merged page

def test_the_dataset_page_carries_the_moved_sections(admin_client):
    """THE GUARD for the merge: everything the administrator kept is here."""
    html = admin_client.get('/admin/datasets').get_data(as_text=True)
    for marker in ('id="runConsole"', 'id="resultsPanel"', 'id="lastResultSlot"',
                   'id="models"', 'id="metricsCard"', 'id="versionsCard"',
                   'id="restoreVersionModal"', 'id="deleteVersionModal"',
                   'id="ml-init-data"', 'id="ml-algo-data"', 'js/admin_ml.js'):
        assert marker in html, marker
    # The console sits right under the pipeline strip, above the results: an
    # import redirects back here.
    assert (html.index('id="dsOverviewPipeline"') < html.index('id="runConsole"')
            < html.index('id="dsResultsCard"'))
    # Models and forecasts are tabs of that card.
    assert html.index('id="dsTabModels"') < html.index('id="models"')
    assert html.index('id="dsTabForecasts"') < html.index('id="forecasts"')


def test_the_removed_sections_are_gone(admin_client):
    html = admin_client.get('/admin/datasets').get_data(as_text=True)
    for marker in ('pendingCard', 'approveVersionModal', 'rejectVersionModal',
                   'readinessCard', 'advancedCard', 'removeModelModal',
                   'ml-run-form', 'Awaiting Approval'):
        assert marker not in html, marker


def test_a_candidate_in_the_history_can_be_restored(admin_client, box):
    """With no approval panel, the version history is how a version whose
    automatic activation did not happen gets put live."""
    vid = _version(box, 'mango', 'mango_vLEFTOVER', 'candidate')
    html = admin_client.get('/admin/datasets').get_data(as_text=True)
    table = html[html.index('id="versionsCard"'):]
    row = table[table.index('mango_vLEFTOVER'):]
    row = row[:row.index('</tr>')]
    assert 'ml-restore-btn' in row and 'data-vid="%d"' % vid in row


# ══════════════════════════════════════════════ 3. Retrain now

def test_retrain_now_appears_only_for_a_changed_dataset(admin_client,
                                                        monkeypatch):
    real = ds.all_meta

    def _meta():
        out = []
        for m in real():
            m = dict(m)
            m['status'] = 'Ready to Retrain' if m['key'] == 'mango' else 'Current'
            out.append(m)
        return out
    monkeypatch.setattr(ds, 'all_meta', _meta)
    html = admin_client.get('/admin/datasets').get_data(as_text=True)
    assert 'data-ds-retrain="mango"' in html
    assert 'data-ds-retrain="rice"' not in html
    assert '/admin/datasets/mango/retrain' in html


@pytest.fixture
def started(monkeypatch):
    calls = []

    def _start(task, username, candidate=True, lock_token=None, run_id=None,
               trigger=None):
        holder = pipeline_lock.status()
        calls.append({'task': task, 'trigger': trigger, 'token': lock_token,
                      'handed_lock': bool(holder)
                      and holder.get('token') == lock_token})
        return True, 'started'
    monkeypatch.setattr(mlops, 'start_task', _start)
    return calls


def test_retrain_now_hands_one_lock_to_the_pipeline(admin_client, started):
    resp = admin_client.post('/admin/datasets/mango/retrain',
                             data={'csrf_token': admin_client.csrf})
    assert resp.status_code in (302, 303)
    assert [c['task'] for c in started] == ['train_mango']
    assert started[0]['trigger'] == pr.TRIGGER_RETRAIN
    assert started[0]['handed_lock']
    assert pipeline_lock.status()['token'] == started[0]['token']
    pipeline_lock.release(started[0]['token'])


def test_retrain_now_refused_to_start_releases_the_lock(admin_client,
                                                        monkeypatch):
    monkeypatch.setattr(mlops, 'start_task',
                        lambda *a, **k: (False, 'Another operation is running.'))
    admin_client.post('/admin/datasets/rice/retrain',
                      data={'csrf_token': admin_client.csrf})
    assert pipeline_lock.status() is None
    with admin_client.session_transaction() as sess:
        text = ' '.join(m for _c, m in sess.get('_flashes', []))
    assert 'Training could not start: Another operation is running.' in text


def test_retrain_now_respects_a_busy_pipeline(admin_client, started):
    other = pipeline_lock.acquire('import', crop='rice', owner='someone')
    try:
        admin_client.post('/admin/datasets/mango/retrain',
                          data={'csrf_token': admin_client.csrf})
    finally:
        pipeline_lock.release(other)
    assert started == []


def test_the_weather_dataset_has_nothing_to_retrain(admin_client, started):
    resp = admin_client.post('/admin/datasets/weather/retrain',
                             data={'csrf_token': admin_client.csrf})
    assert resp.status_code == 404
    assert started == [] and pipeline_lock.status() is None


def test_a_retrain_forecast_goes_live_automatically_too():
    assert pr.TRIGGER_RETRAIN in pr.TRIGGERS
    assert pr.TRIGGER_RETRAIN in fops.AUTO_ACTIVATE_TRIGGERS


# ══════════════════════════════════════════════ 4. what the card says

@pytest.fixture
def runs(box, monkeypatch):
    conn = sqlite3.connect(box.db)
    pr.ensure_table(conn)
    conn.commit()
    conn.close()
    monkeypatch.setattr(fops, 'DB_PATH', box.db)
    return box


def _seed(db, system, track, outcome, **kw):
    pr.record(db, system=system, track=track, outcome=outcome, **kw)


def _classifier_row(track='mango'):
    return pipeline_view.outcomes(track)[0]


def test_a_successful_run_says_its_model_is_live(runs):
    _version(runs, 'mango', 'mango_vNEW', 'approved', active=1)
    _seed(runs.db, pr.SYSTEM_CLASSIFIER, 'mango', pr.OUTCOME_SUCCEEDED,
          version_ref='mango_vNEW', trigger=pr.TRIGGER_UPLOAD)
    row = _classifier_row()
    assert row['text'] == 'mango_vNEW trained and is now the live model.'
    assert 'review' not in row['text'].lower()


def test_after_a_rollback_the_card_names_the_model_that_is_live(runs):
    _version(runs, 'mango', 'mango_vNEW', 'approved', active=0)
    _version(runs, 'mango', 'mango_vOLD', 'approved', active=1)
    _seed(runs.db, pr.SYSTEM_CLASSIFIER, 'mango', pr.OUTCOME_SUCCEEDED,
          version_ref='mango_vNEW', trigger=pr.TRIGGER_UPLOAD)
    assert _classifier_row()['text'] == (
        'mango_vNEW trained; the live model is now mango_vOLD.')


def test_a_running_pipeline_says_it_will_go_live(runs):
    assert 'goes live automatically' in pipeline_view.outcomes(
        'mango', running=True)[0]['text']
    view = pipeline_view.crop_view('mango', holder={'crop': 'mango',
                                                    'purpose': 'train'})
    assert 'goes live automatically' in view['line']['text']
    assert {'key': 'watch', 'label': 'Watch live progress',
            'icon': 'bi-activity', 'href': '#runConsole'} in view['links']


def test_the_forecast_row_says_whether_the_new_forecast_is_live(runs,
                                                                monkeypatch):
    _seed(runs.db, pr.SYSTEM_FORECAST, 'forecast_mango', pr.OUTCOME_SUCCEEDED,
          version_ref='12', trigger=pr.TRIGGER_UPLOAD)
    monkeypatch.setattr(fops, 'active_version', lambda t: {'id': 12})
    assert pipeline_view.outcomes('mango')[1]['text'] == 'The new forecast is live.'
    monkeypatch.setattr(fops, 'active_version', lambda t: {'id': 9})
    row = pipeline_view.outcomes('mango')[1]
    assert row['text'] == 'A forecast was produced but is not live.'
    assert row['link']['href'] == '#forecasts'


def test_the_stepper_keeps_its_facts_after_a_run_goes_live(runs):
    """No candidate is left after a good run (it went live), so the Readiness
    and EDA rows read the live version's record instead of reverting to
    'pending'."""
    vid = _version(runs, 'mango', 'mango_vNEW', 'approved', active=1)
    vdir = os.path.join(runs.versions, 'mango_vNEW')
    with io.open(os.path.join(vdir, mlops.READINESS_FILE), 'w',
                 encoding='utf-8') as f:
        json.dump({'checks_passed': 7, 'checks_total': 7, 'warnings': []}, f)
    with io.open(os.path.join(vdir, mlops.EDA_SNAPSHOT_FILE), 'w',
                 encoding='utf-8') as f:
        json.dump({'rows': 1}, f)
    _seed(runs.db, pr.SYSTEM_CLASSIFIER, 'mango', pr.OUTCOME_SUCCEEDED,
          version_ref='mango_vNEW', trigger=pr.TRIGGER_UPLOAD)

    view = pipeline_view.crop_view('mango', holder=None)
    stages = {s['key']: s for s in view['stages']}
    assert stages['readiness']['state'] == 'done'
    assert stages['readiness']['detail'] == '7 of 7 checks passed'
    assert stages['eda']['state'] == 'done'
    assert any(l['key'] == 'eda' and l['href'].endswith('/%d/eda' % vid)
               for l in view['links'])


def test_a_leftover_candidate_points_at_the_version_history(runs):
    _version(runs, 'mango', 'mango_vSTUCK', 'candidate')
    view = pipeline_view.crop_view('mango', holder=None)
    assert 'mango_vSTUCK was trained but is not live' in view['line']['text']
    assert any(l['href'] == '#versionsCard' for l in view['links'])


# ══════════════════════════════════════════════ 5. the page script

def test_the_page_script_has_no_approval_code_and_reports_live():
    js = io.open(ADMIN_ML_JS, encoding='utf-8').read()
    for gone in ('pendingCard', 'pendingSlot', 'refreshPending',
                 'renderPendingNote', 'bindReviewButtons', 'approveVersion',
                 'rejectVersion', 'removeModelModal', 'Awaiting approval'):
        assert gone not in js, gone
    assert 'Trained successfully. The new model is now live.' in js
