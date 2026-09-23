"""The Dashboard keeps itself current: no button, no manual refresh.

WHAT THIS ADDED
  * GET /api/dashboard-status -- count + newest id for the ACTIVE filter, so
    the page can ask "has anything changed for MY filter?" and reload once when
    the answer is yes.
  * static/js/dashboard_live.js -- applies the filter on change (the Apply
    Filter button stays for no-JS) and runs that poll.

WHY A RELOAD RATHER THAN A REPAINT: the page derives insight tiles, severity
KPIs, a recommendation, the Barangay Risk Overview and the recent table in
Jinja. Repainting those in JavaScript would be a second renderer for the same
facts -- the thing templates/_ds_pipeline.html exists to prevent -- and would
let fresh charts sit beside stale tiles.

SANDBOX -- IN FROM THE FIRST LINE
Every test here reads or renders, and writes only to the session's throw-away
database (conftest sets PESTDSS_DB_PATH before app is imported and aborts the
run if it ever resolves to the live predictions.db). The rows each test asserts
on are rows it inserted itself, under a barangay/crop pair no other test uses.
Nothing trains, forecasts, imports or touches a live file; tests/conftest.py
hashes every live file AND the live predictions.db around the session as the
independent check.
"""
import os
import re
import sqlite3

import pytest

from app.db import DB_PATH, get_db

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE_DB = os.path.join(REPO_ROOT, 'predictions.db')

#: This module's own corner of the predictions table. Every row it writes uses
#: this barangay, so its assertions cannot be disturbed by rows another test
#: left behind, and its own rows disturb nobody else.
BGY = 'Tortugas'
CROP = 'Eggplant'


@pytest.fixture(autouse=True)
def _never_the_live_database(app):
    """Before any assertion: the database under test is the throw-away one."""
    assert os.path.abspath(DB_PATH) != os.path.abspath(LIVE_DB)
    yield
    conn = get_db()
    conn.execute('DELETE FROM predictions WHERE barangay = ?', (BGY,))
    conn.commit()
    conn.close()


def _add_prediction(crop=CROP, barangay=BGY, pest='Fruit Borer',
                    severity='High', month=7):
    conn = get_db()
    cur = conn.execute(
        'INSERT INTO predictions (crop_type, barangay, month, temp, tempmax, '
        'tempmin, humidity, growth_stage, predicted_pest, severity, '
        'confidence, rainfall) '
        'VALUES (?, ?, ?, 30, 33, 26, 80, ?, ?, ?, 0.9, 120)',
        (crop, barangay, month, 'Fruiting', pest, severity))
    conn.commit()
    rid = cur.lastrowid
    conn.close()
    return rid


def _status(client, **params):
    qs = '&'.join('%s=%s' % (k, v) for k, v in params.items())
    resp = client.get('/api/dashboard-status' + ('?' + qs if qs else ''))
    return resp, resp.get_json()


# ── the endpoint ──────────────────────────────────────────────────────────────

def test_status_reports_the_count_and_newest_id(staff_client):
    rid = _add_prediction()
    resp, body = _status(staff_client, barangay=BGY)
    assert resp.status_code == 200
    assert body['ok'] is True
    assert body['count'] == 1 and body['latest_id'] == rid


def test_status_honours_the_filter_it_is_given(staff_client):
    """THE GUARD. A poll that counted every row would reload a filtered page
    because something unrelated was saved."""
    mine = _add_prediction(crop=CROP, barangay=BGY)
    _add_prediction(crop='Rice', barangay=BGY, pest='Rice Blast')

    _, both = _status(staff_client, barangay=BGY)
    _, mine_only = _status(staff_client, barangay=BGY, crop=CROP)
    _, elsewhere = _status(staff_client, barangay='Ibayo')

    assert both['count'] == 2
    assert mine_only['count'] == 1 and mine_only['latest_id'] == mine
    assert elsewhere['count'] == 0 and elsewhere['latest_id'] == 0


def test_status_matches_what_the_page_was_rendered_from(staff_client):
    """The page compares itself against this endpoint, so the two must agree
    about the same filter -- they read through one SQL builder."""
    _add_prediction()
    html = staff_client.get('/dashboard?barangay=%s' % BGY).get_data(as_text=True)
    form = re.search(r'id="dashFilterForm"(.*?)>', html, re.S).group(1)
    rendered_count = int(re.search(r'data-count="(\d+)"', form).group(1))
    rendered_latest = int(re.search(r'data-latest-id="(\d+)"', form).group(1))

    _, body = _status(staff_client, barangay=BGY)
    assert (rendered_count, rendered_latest) == (body['count'], body['latest_id'])


def test_a_new_prediction_changes_what_the_poll_reports(staff_client):
    _add_prediction()
    _, before = _status(staff_client, barangay=BGY)
    _add_prediction()
    _, after = _status(staff_client, barangay=BGY)
    assert after['count'] == before['count'] + 1
    assert after['latest_id'] > before['latest_id']


def test_a_deleted_prediction_changes_it_too(staff_client):
    """Count as well as newest id: a row removed leaves the id alone."""
    keep = _add_prediction()
    drop = _add_prediction()
    _, before = _status(staff_client, barangay=BGY)
    conn = get_db()
    conn.execute('DELETE FROM predictions WHERE id = ?', (drop,))
    conn.commit()
    conn.close()
    _, after = _status(staff_client, barangay=BGY)
    assert before['count'] == 2 and after['count'] == 1
    assert after['latest_id'] == keep


def test_an_expired_session_gets_json_not_a_login_page(anon_client):
    """A poller running once every 20 seconds must never be fed HTML."""
    resp = anon_client.get('/api/dashboard-status')
    assert resp.status_code == 401
    assert resp.is_json and resp.get_json()['status'] == 'error'


def test_the_endpoint_writes_nothing(staff_client):
    _add_prediction()
    conn = sqlite3.connect(DB_PATH)
    before = conn.execute('SELECT COUNT(*) FROM predictions').fetchone()[0]
    conn.close()
    _status(staff_client, barangay=BGY)
    _status(staff_client)
    conn = sqlite3.connect(DB_PATH)
    after = conn.execute('SELECT COUNT(*) FROM predictions').fetchone()[0]
    conn.close()
    assert after == before


# ── the page and its script ───────────────────────────────────────────────────

def test_the_page_carries_what_the_poller_needs(staff_client):
    _add_prediction()
    html = staff_client.get('/dashboard?barangay=%s' % BGY).get_data(as_text=True)
    assert 'id="dashFilterForm"' in html
    assert 'data-status-url="/api/dashboard-status"' in html
    assert 'js/dashboard_live.js' in html
    # The button stays: the page must still work without JavaScript.
    assert 'Apply Filter' in html


def test_the_script_applies_the_filter_and_polls_that_filter():
    js = open(os.path.join(REPO_ROOT, 'static', 'js', 'dashboard_live.js'),
              encoding='utf-8').read()
    # Applies on change, for selects and (Stage 2) date inputs.
    assert "addEventListener('change'" in js and 'form.submit()' in js
    # Polls with the page's own filter, not a bare URL.
    assert 'new FormData(form)' in js
    # Reloads only on a real difference, and gives up on a lost session.
    assert 'renderedCount' in js and 'renderedLatest' in js
    assert 'location.reload()' in js
    assert 'r.status === 401' in js
