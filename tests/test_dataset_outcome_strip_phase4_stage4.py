"""Phase 4 Stage 4: the outcome strip on Dataset Management.

WHAT THIS STAGE ADDED
  * pipeline_view.outcomes(): one row per system -- Classifier, Forecast --
    built from the pipeline_runs rows Stage 2 made durable. Green for a package
    ready to review, AMBER for "no forecast was produced" (a statement about
    the data, which Rice triggers on every upload), red for blocked or failed.
  * Two more stepper rows, from the same rows, so the strip and the stepper
    cannot disagree.
  * A blocked or failed classifier keeps its reasons on the row behind a Why?
    toggle; a forecast that produced nothing links OUT to the panel Stage 2
    built, at its stable anchor #fm-last_not_produced.

SANDBOX -- IN FROM THE FIRST LINE
  * Every test here reads or renders. Nothing trains, forecasts or imports:
    the autouse fixture muzzles BOTH engines' subprocess before any assertion,
    and points mlops/forecast_ops at a tmp_path database, so the rows under
    test are ones the test itself wrote.
  * The dataset state dir and backup root are redirected too, because
    pipeline_view reads the training-block notice from the dataset state.
  * tests/conftest.py hashes every live file and the live predictions.db
    around the session as the independent check.
"""
import os
import re
import sqlite3
import subprocess as _sp
import types

import pytest

from app import datasets as ds
from app import forecast_ops as fops
from app import mlops
from app import pipeline_lock
from app import pipeline_runs as pr
from app import pipeline_view as pv
from src import paths as P

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE_DB = os.path.join(REPO_ROOT, 'predictions.db')
TRACK = 'rice'
FTRACK = 'forecast_rice'


@pytest.fixture(autouse=True)
def _sandbox(tmp_path, monkeypatch):
    """Applied to every test before it can assert anything."""
    monkeypatch.delenv(P.MODELS_OUT_ENV, raising=False)
    deployed = tmp_path / '_deployed_sandbox'
    deployed.mkdir(exist_ok=True)
    monkeypatch.setattr(P, 'MODELS_DIR', str(deployed))

    def _refuse(*_a, **_k):
        raise AssertionError('a display test tried to launch a real process')

    for mod in (mlops, fops):
        monkeypatch.setattr(mod, 'subprocess',
                            types.SimpleNamespace(Popen=_refuse,
                                                  STDOUT=_sp.STDOUT,
                                                  TimeoutExpired=_sp.TimeoutExpired))
    monkeypatch.setattr(ds, 'STATE_DIR', str(tmp_path / 'ds_state'))
    monkeypatch.setattr(ds, 'BACKUP_ROOT', str(tmp_path / 'ds_backups'))
    monkeypatch.setattr(mlops, 'VERSIONS_DIR', str(tmp_path / 'versions'))
    # No candidate rows: the strip must not depend on the model registry.
    monkeypatch.setattr(mlops, 'pending_candidates', lambda track=None: [])
    # Neither engine may be pointed at the live database, whichever database a
    # test then chooses below.
    assert os.path.abspath(mlops.DB_PATH) != os.path.abspath(LIVE_DB)
    assert os.path.abspath(fops.DB_PATH) != os.path.abspath(LIVE_DB)
    yield


@pytest.fixture
def runs_db(tmp_path, monkeypatch):
    """A throw-away database holding ONLY pipeline_runs, for the rows under
    test. Requested explicitly, never autouse: the two route tests render a
    whole card and need the session database's other tables (conftest's), and
    admin_client itself loads /admin/forecast while logging in."""
    db = str(tmp_path / 'runs.db')
    sqlite3.connect(db).close()
    monkeypatch.setattr(mlops, 'DB_PATH', db)
    monkeypatch.setattr(fops, 'DB_PATH', db)
    assert os.path.abspath(db) != os.path.abspath(LIVE_DB)
    return types.SimpleNamespace(db=db)


def test_the_module_sandbox_holds():
    with pytest.raises(AssertionError, match='real process'):
        mlops.subprocess.Popen(['echo'])
    with pytest.raises(AssertionError, match='real process'):
        fops.subprocess.Popen(['echo'])


def _seed(db, system, track, outcome, **kw):
    return pr.record(db, system=system, track=track, outcome=outcome, **kw)


def _rows(track=TRACK, running=False):
    return {r['system']: r for r in pv.outcomes(track, running=running)}


# ══════════════════════════════════════════════ 1. the rows themselves

def test_both_systems_get_a_row_even_with_nothing_recorded(runs_db):
    rows = pv.outcomes(TRACK)
    assert [r['system'] for r in rows] == ['classifier', 'forecast']
    assert [r['label'] for r in rows] == ['Classifier', 'Forecast']
    for r in rows:
        assert r['state'] == 'none' and r['tone'] == 'secondary'
        assert 'No' in r['text'] and r['why'] == [] and r['link'] is None


def test_a_successful_run_is_green_and_names_its_version(runs_db):
    # This database holds only pipeline_runs, so whether the version is live
    # cannot be read -- and the row says neither (live/not-live wording is in
    # tests/test_models_on_dataset_page.py). Approval was removed, so it no
    # longer says "ready for review".
    _seed(runs_db.db, pr.SYSTEM_CLASSIFIER, TRACK, pr.OUTCOME_SUCCEEDED,
          version_ref='rice_v20260923_014004')
    row = _rows()['classifier']
    assert row['tone'] == 'success'
    assert row['text'] == 'rice_v20260923_014004 trained.'
    assert row['why'] == [] and row['link'] is None


def test_a_blocked_classifier_is_red_and_keeps_its_reasons_on_the_row(runs_db):
    _seed(runs_db.db, pr.SYSTEM_CLASSIFIER, TRACK, pr.OUTCOME_BLOCKED,
          reason='Training was not started: too few rows',
          details={'failed_checks': [
              {'key': 'min_rows', 'label': 'Enough rows', 'detail': 'only 5 rows'},
              {'key': 'per_class', 'label': 'Rows per class',
               'detail': 'Rice Blast has 1 row'}]})
    row = _rows()['classifier']
    assert row['tone'] == 'danger' and row['state'] == 'blocked'
    assert row['text'] == 'Training was blocked by the readiness gate.'
    assert row['why'] == ['only 5 rows', 'Rice Blast has 1 row']
    assert row['link'] is None, 'the classifier keeps its reasons on the row'


def test_a_forecast_that_produced_nothing_is_amber_not_red(runs_db):
    """THE POINT OF THE THIRD TONE. Rice triggers this on every upload; red for
    both would teach people that red on this card means nothing."""
    _seed(runs_db.db, pr.SYSTEM_FORECAST, FTRACK, pr.OUTCOME_NOT_PRODUCED,
          stage='readiness', reason='Insufficient History: 36 months')
    row = _rows()['forecast']
    assert row['tone'] == 'warning', 'not produced must not be red'
    assert row['text'] == 'No forecast was produced from this data.'


def test_a_failed_forecast_is_red(runs_db):
    _seed(runs_db.db, pr.SYSTEM_FORECAST, FTRACK, pr.OUTCOME_FAILED,
          stage='crash', reason='Traceback ...')
    assert _rows()['forecast']['tone'] == 'danger'


def test_the_forecast_row_links_to_the_panel_at_its_stable_anchor(runs_db):
    _seed(runs_db.db, pr.SYSTEM_FORECAST, FTRACK, pr.OUTCOME_NOT_PRODUCED,
          reason='too short')
    link = _rows()['forecast']['link']
    assert link['label'] == 'Why?'
    assert link['href'] == ('/admin/forecast?track=forecast_rice'
                            '#fm-last_not_produced')

    from app import forecast_sections as fsec
    assert fsec.LAST_NOT_PRODUCED_ANCHOR == 'last_not_produced', \
        'the strip links at an anchor the forecast page no longer reserves'


def test_a_successful_forecast_needs_no_why_link(runs_db):
    _seed(runs_db.db, pr.SYSTEM_FORECAST, FTRACK, pr.OUTCOME_SUCCEEDED)
    row = _rows()['forecast']
    assert row['tone'] == 'success' and row['link'] is None
    assert row['text'] == 'A new forecast was produced.'


def test_each_row_shows_the_newest_run_of_its_own_system(runs_db):
    _seed(runs_db.db, pr.SYSTEM_CLASSIFIER, TRACK, pr.OUTCOME_FAILED,
          reason='older failure')
    _seed(runs_db.db, pr.SYSTEM_CLASSIFIER, TRACK, pr.OUTCOME_SUCCEEDED,
          version_ref='rice_vNEW')
    _seed(runs_db.db, pr.SYSTEM_FORECAST, FTRACK, pr.OUTCOME_NOT_PRODUCED,
          reason='too short')
    rows = _rows()
    assert rows['classifier']['text'] == 'rice_vNEW trained.'
    assert rows['forecast']['tone'] == 'warning'


def test_another_crops_runs_never_appear_on_this_card(runs_db):
    _seed(runs_db.db, pr.SYSTEM_CLASSIFIER, 'mango', pr.OUTCOME_SUCCEEDED,
          version_ref='mango_v1')
    _seed(runs_db.db, pr.SYSTEM_FORECAST, 'forecast_mango',
          pr.OUTCOME_FAILED, reason='boom')
    rows = _rows(TRACK)
    assert rows['classifier']['state'] == 'none'
    assert rows['forecast']['state'] == 'none'


def test_a_running_pipeline_owns_both_rows(runs_db):
    """While a run is in flight, last time's outcome is stale, and the forecast
    has not had its turn yet."""
    _seed(runs_db.db, pr.SYSTEM_CLASSIFIER, TRACK, pr.OUTCOME_BLOCKED,
          reason='old block')
    rows = _rows(running=True)
    for r in rows.values():
        assert r['state'] == 'running' and r['tone'] == 'info'
    assert 'after the classifier' in rows['forecast']['text']


def test_a_row_carries_its_own_trigger_and_time(runs_db):
    """The two rows are read independently, so a manual forecast beside an
    upload-triggered training must not be presented as one run."""
    _seed(runs_db.db, pr.SYSTEM_CLASSIFIER, TRACK, pr.OUTCOME_SUCCEEDED,
          trigger=pr.TRIGGER_UPLOAD, version_ref='rice_v1')
    _seed(runs_db.db, pr.SYSTEM_FORECAST, FTRACK, pr.OUTCOME_SUCCEEDED,
          trigger=pr.TRIGGER_MANUAL)
    rows = _rows()
    assert rows['classifier']['trigger'] == 'upload'
    assert rows['forecast']['trigger'] == 'manual'
    assert rows['classifier']['at'] and rows['forecast']['at']


def test_a_broken_runs_table_leaves_the_card_renderable(runs_db, monkeypatch):
    """The strip is display. A database problem must not blank a card that
    still has an import summary and a status line to show."""
    def _boom(*_a, **_k):
        raise sqlite3.OperationalError('no such table')
    monkeypatch.setattr(pr, 'latest', _boom)
    rows = pv.outcomes(TRACK)
    assert [r['state'] for r in rows] == ['none', 'none']


# ══════════════════════════════════════════════ 2. the stepper rows

def _stage_rows(view):
    return {st['key']: st for st in view['stages']}


def test_the_stepper_gains_one_row_per_system(runs_db):
    _seed(runs_db.db, pr.SYSTEM_CLASSIFIER, TRACK, pr.OUTCOME_SUCCEEDED,
          version_ref='rice_v1')
    _seed(runs_db.db, pr.SYSTEM_FORECAST, FTRACK, pr.OUTCOME_NOT_PRODUCED,
          reason='too short')
    view = pv.crop_view(TRACK)
    stages = _stage_rows(view)
    assert [st['key'] for st in view['stages']] == [
        'readiness', 'eda', 'classifier', 'forecast']
    assert stages['classifier']['state'] == 'done'
    assert stages['forecast']['state'] == 'notproduced'
    assert stages['forecast']['label'] == 'Forecast'


def test_the_stepper_and_the_strip_say_the_same_thing(runs_db):
    """Both are built from the same rows, so this is a property, not a habit."""
    for outcome, expected in ((pr.OUTCOME_SUCCEEDED, 'done'),
                              (pr.OUTCOME_NOT_PRODUCED, 'notproduced'),
                              (pr.OUTCOME_FAILED, 'failed')):
        # Newest row wins, so each pass simply adds one.
        _seed(runs_db.db, pr.SYSTEM_FORECAST, FTRACK, outcome, reason='r')
        view = pv.crop_view(TRACK)
        strip = {r['system']: r for r in view['outcomes']}['forecast']
        stage = _stage_rows(view)['forecast']
        assert stage['state'] == expected
        assert stage['detail'] == strip['text']


def test_a_dataset_that_feeds_no_model_has_no_strip():
    assert pv.crop_view('weather') is None


# ══════════════════════════════════════════════ 3. the rendered card

@pytest.fixture
def session_db(app):
    """The routes render a whole card, which also reads forecast_versions and
    model_versions -- tables a pipeline_runs-only database does not have. So
    the two route tests write their rows into the session's throw-away database
    (conftest's), which both engines already point at."""
    from app.db import DB_PATH as SESSION_DB
    assert os.path.abspath(SESSION_DB) != os.path.abspath(LIVE_DB)
    assert os.path.abspath(mlops.DB_PATH) == os.path.abspath(SESSION_DB)
    assert os.path.abspath(fops.DB_PATH) == os.path.abspath(SESSION_DB)
    return SESSION_DB


def test_the_card_renders_the_strip_and_the_why_link(app, admin_client,
                                                     session_db):
    _seed(session_db, pr.SYSTEM_CLASSIFIER, TRACK, pr.OUTCOME_BLOCKED,
          reason='blocked', details={'failed_checks': [
              {'key': 'per_class', 'label': 'Rows per class',
               'detail': 'Rice Blast has 1 row'}]})
    _seed(session_db, pr.SYSTEM_FORECAST, FTRACK, pr.OUTCOME_NOT_PRODUCED,
          reason='36 months')
    html = admin_client.get('/admin/datasets').get_data(as_text=True)

    assert 'data-pipe-outcomes="rice"' in html
    assert 'ds-outcome-danger' in html and 'ds-outcome-warning' in html
    assert 'Training was blocked by the readiness gate.' in html
    assert 'No forecast was produced from this data.' in html
    assert 'Rice Blast has 1 row' in html
    assert ('/admin/forecast?track=forecast_rice#fm-last_not_produced' in html
            or '/admin/forecast?track=forecast_rice#fm-last_not_produced'
            in html.replace('&amp;', '&'))
    # The Why? toggle reuses the status line's delegated handler, so its button
    # and its list must agree on one key.
    keys = set(re.findall(r'data-pipe-more="([^"]+)"', html))
    lists = set(re.findall(r'data-pipe-reasons="([^"]+)"', html))
    assert 'rice-classifier' in keys and keys <= lists


def test_the_status_endpoint_ships_the_strip_for_the_repaint(app, admin_client,
                                                             session_db):
    """The JS swaps server-rendered markup; a missing key would leave the strip
    frozen at its first paint while a run is in flight."""
    _seed(session_db, pr.SYSTEM_FORECAST, FTRACK, pr.OUTCOME_NOT_PRODUCED,
          reason='36 months')
    payload = admin_client.get('/admin/datasets/pipeline-status').get_json()
    html = payload['crops']['rice']['html']
    assert set(html) >= {'line', 'outcomes', 'stages', 'links'}
    assert 'data-pipe-outcomes="rice"' in html['outcomes']
    assert 'No forecast was produced from this data.' in html['outcomes']
    assert 'data-pipe-extra="forecast"' in html['stages']


def test_the_repaint_replaces_the_strip():
    """The swap must target the strip's own container, or a repaint would drop
    it from the card entirely."""
    js = open(os.path.join(REPO_ROOT, 'static', 'js', 'admin_datasets.js'),
              encoding='utf-8').read()
    assert 'data-pipe-outcomes="${key}"' in js
    assert 'html.outcomes' in js


def test_the_strip_is_admin_only(staff_client, anon_client):
    assert staff_client.get('/admin/datasets').status_code in (302, 403)
    assert anon_client.get('/admin/datasets/pipeline-status').status_code in (
        302, 401)
