"""A finished training run's candidate appears without a page reload.

THE BUG
Once the job slot was fixed, a Mango/Eggplant retrain on the live site ran to
"Trained successfully. The candidate is awaiting your approval" -- and the
Awaiting Approval panel, with its Approve button, was nowhere on the page. It
appeared only after a manual refresh. The panel (and the tile's "Candidate
awaiting approval" note) were drawn once, by the server, at page load; the
page repainted the tables when a run finished but never those two.

THE FIX, AND WHAT IS TESTED
  * The panel moved into its own template, templates/_ml_pending.html. The
    page includes it for the first paint; GET /admin/ml/pending renders the
    same file alone, and admin_ml.js swaps it in when a run ends. One
    template, so the live repaint cannot differ from what a refresh shows --
    tested by comparing the two renders of the same queue.
  * The tile note is kept in step with the readiness payload the page already
    polls (mlops.training_readiness()['pending_candidate']).

SANDBOX -- IN FROM THE FIRST LINE
Real subprocesses are refused for both engines; `box` redirects models/,
versions/ and the registry database into a throw-away tree. Candidates are
written into that tree only. The job-state mirror and pipeline lock are
per-test (conftest); conftest hashes every live file around the session.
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

import pytest

from app import forecast_ops as fops
from app import mlops, model_restore, model_review
from app import schema_migrations as sm
from src import paths as P

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE_DB = os.path.join(REPO_ROOT, 'predictions.db')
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
    root = tempfile.mkdtemp(prefix='_pytest_pending_', dir=REPO_ROOT)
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


def _candidate(box, track='mango'):
    """A staged candidate package in the sandbox, registered for review --
    what a finished training run leaves behind."""
    label = mlops.new_candidate_label(track)
    cand = mlops.candidate_dir(label)
    assert os.path.abspath(cand).startswith(os.path.abspath(box.versions))
    os.makedirs(cand, exist_ok=True)
    for name in (list(mlops.TRACK_FILES[track])
                 + list(mlops.COMPANION_FILES.get(track, []))):
        path = os.path.join(cand, name)
        with io.open(path, 'w', encoding='utf-8') as f:
            if name.endswith('.json'):
                json.dump({'marker': 'cand'}, f)
            else:
                f.write('cand:%s' % name)
    mlops._register_candidate(track, label, cand, 'pytest',
                              {track: 'FP-%s' % track})
    vid = box.conn.execute('SELECT id FROM model_versions WHERE version_label = ?',
                           (label,)).fetchone()[0]
    return vid, label


def _squash(html):
    return re.sub(r'\s+', ' ', html).strip()


def _slot_of(page_html):
    """The contents of <div id="pendingSlot"> on the full page."""
    start = page_html.index('<div id="pendingSlot">') + len('<div id="pendingSlot">')
    end = page_html.index('id="readinessCard"', start)
    chunk = page_html[start:end]
    chunk = chunk[:chunk.rindex('</div>')]           # the slot's own close
    return chunk


# ══════════════════════════════════════════════ the endpoint

def test_the_endpoint_shows_a_candidate_as_soon_as_it_exists(admin_client, box):
    """THE GUARD. What the page fetches when a run ends must contain the new
    candidate and its Approve button -- the thing that used to need a reload.
    (admin_client first: logging in renders a page that reads the real test
    database before `box` redirects the registry.)"""
    before = admin_client.get('/admin/ml/pending')
    assert before.status_code == 200
    assert 'pendingCard' not in before.get_data(as_text=True)

    vid, label = _candidate(box, 'mango')

    html = admin_client.get('/admin/ml/pending').get_data(as_text=True)
    assert 'id="pendingCard"' in html
    assert label in html
    assert 'ml-approve-btn' in html and 'data-vid="%d"' % vid in html
    assert 'ml-reject-btn' in html


def test_the_live_repaint_matches_what_a_refresh_shows(admin_client, box):
    """One template, two renderers: the panel in the full page and the panel
    the endpoint returns are the same markup for the same queue."""
    _candidate(box, 'mango')
    _candidate(box, 'eggplant')
    page = admin_client.get('/admin/ml').get_data(as_text=True)
    panel = admin_client.get('/admin/ml/pending').get_data(as_text=True)
    assert 'id="pendingCard"' in panel
    assert _squash(_slot_of(page)) == _squash(panel)


def test_the_slot_is_on_the_page_even_when_nothing_waits(admin_client, box):
    """The first candidate needs somewhere to go."""
    page = admin_client.get('/admin/ml').get_data(as_text=True)
    assert '<div id="pendingSlot">' in page
    assert 'id="pendingCard"' not in page


def test_the_endpoint_sends_a_signed_out_visitor_to_login(anon_client):
    anon = anon_client.get('/admin/ml/pending')
    assert anon.status_code in (302, 303)
    assert '/login' in anon.headers['Location']


def test_the_endpoint_refuses_a_non_administrator(staff_client):
    assert staff_client.get('/admin/ml/pending').status_code == 403


def test_the_tile_note_has_its_data_in_the_payload_the_page_polls(box):
    """The tile note is repainted from training_readiness(), which the status
    poll already carries -- so it must name the new candidate."""
    _, label = _candidate(box, 'mango')
    rd = mlops.training_readiness()
    assert rd['mango']['pending_candidate'] == label


# ══════════════════════════════════════════════ the page script

def _js():
    return io.open(ADMIN_ML_JS, encoding='utf-8').read()


def _fn(js, name):
    start = js.index('function %s(' % name)
    nxt = js.find('\n  function ', start + 10)
    nxt_async = js.find('\n  async function ', start + 10)
    ends = [i for i in (nxt, nxt_async) if i != -1]
    return js[start:min(ends)] if ends else js[start:]


def test_a_finished_run_repaints_the_panel():
    js = _js()
    # finishRun -> refreshReadiness -> refreshPending, on every way a run ends.
    assert 'refreshPending();' in _fn(js, 'refreshReadiness')
    for end in ('finishRun', 'showStatusUnknown', 'showNotStarted'):
        assert 'refreshReadiness();' in _fn(js, end), end


def test_the_repaint_uses_the_server_template_and_rebinds_its_buttons():
    body = _fn(_js(), 'refreshPending')
    assert "fetch('/admin/ml/pending'" in body
    assert "$('pendingSlot')" in body
    # Never paste the login page into the panel when the session has ended.
    assert 'res.redirected' in body
    # Swapped-in buttons are new elements: without this, Approve does nothing.
    assert 'bindReviewButtons();' in body


def test_the_tile_note_is_repainted_with_the_cards():
    js = _js()
    assert 'renderPendingNote(el, rd.pending_candidate);' in _fn(js, 'renderReadiness')
    note = _fn(js, 'renderPendingNote')
    assert 'data-pending-candidate' in note
    assert 'note.remove()' in note        # and removed once approved/rejected
