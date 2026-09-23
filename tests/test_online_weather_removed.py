"""The "Current Weather (Online)" option is gone from the Predict form.

WHAT THIS REMOVED
  * The radio option and its Date / Get Weather controls.
  * The mode=current branch of /api/weather, and 'current' from WEATHER_MODES
    and weather_service.SUPPORTED_MODES.
  * The month-to-date rainfall wording and the month-date sync that existed for
    that option alone.

WHAT IT DELIBERATELY KEPT
  * WEATHER_SOURCE_LABELS['current'] and every rendering path for it: 30 saved
    predictions carry weather_source='Visual Crossing' / weather_mode='current',
    and History and the prediction-details card must go on showing them
    correctly. A removal that quietly rewrote the past would be worse than the
    option itself.
  * app/weather_providers.py, unreferenced but not deleted -- a separate
    decision. Dropping the mode is what makes it unreachable.

SANDBOX -- IN FROM THE FIRST LINE
Every test reads, renders, or writes one row to the session's throw-away
database (conftest sets PESTDSS_DB_PATH before app is imported and aborts the
run if it ever resolves to the live predictions.db). The row is written under a
barangay reserved for this module and deleted afterwards. Nothing here calls a
weather provider: the point of the change is that nothing can.
"""
import os

import pytest

from app import routes, weather_service
from app.db import DB_PATH, get_db

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE_DB = os.path.join(REPO_ROOT, 'predictions.db')

BGY = 'Tenejero'


@pytest.fixture(autouse=True)
def _never_the_live_database(app):
    assert os.path.abspath(DB_PATH) != os.path.abspath(LIVE_DB)
    yield
    conn = get_db()
    conn.execute('DELETE FROM predictions WHERE barangay = ?', (BGY,))
    conn.commit()
    conn.close()


def _save_visual_crossing_row():
    """A prediction exactly as the removed option used to save one."""
    conn = get_db()
    cur = conn.execute(
        'INSERT INTO predictions (crop_type, barangay, month, temp, tempmax, '
        'tempmin, humidity, growth_stage, predicted_pest, severity, '
        'confidence, rainfall, weather_source, weather_mode, '
        'weather_retrieved_at, weather_reference_date, '
        'rainfall_aggregation_type, rainfall_is_partial, '
        'weather_modified_by_user) '
        "VALUES (?, ?, 7, 31, 34, 27, 82, 'Vegetative', 'Rice Blast', 'High', "
        "0.91, 140, 'Visual Crossing', 'current', '2026-07-15T09:00:00', "
        "'2026-07-15', 'month_to_date', 1, 0)",
        ('Rice', BGY))
    conn.commit()
    rid = cur.lastrowid
    conn.close()
    return rid


# ── the option is gone ────────────────────────────────────────────────────────

def test_the_form_offers_two_sources_not_three(staff_client):
    html = staff_client.get('/predict').get_data(as_text=True)
    assert 'value="manual"' in html
    assert 'value="historical"' in html
    assert 'value="current"' not in html
    assert 'id="wsrcCurrent"' not in html
    assert 'Current Weather (Online)' not in html


def test_the_forms_current_weather_controls_are_gone(staff_client):
    html = staff_client.get('/predict').get_data(as_text=True)
    for gone in ('id="wsrcCurrentPanel"', 'id="weatherDate"', 'id="wsrcCurrentBtn"',
                 'predict-wsrc-fetch', 'predict-wsrc-current-note'):
        assert gone not in html, '%s is still on the page' % gone
    # The historical option keeps everything it had.
    assert 'id="wsrcHistoricalPanel"' in html and 'id="weatherYear"' in html


def test_current_is_no_longer_an_accepted_mode():
    assert routes.WEATHER_MODES == ('manual', 'historical')
    assert weather_service.SUPPORTED_MODES == ('historical',)


def test_the_api_answers_the_removed_mode_cleanly(staff_client):
    """A 200 with ok=false, exactly like any other unknown source -- never a
    500, and never a live call."""
    resp = staff_client.get('/api/weather?mode=current&date=2026-09-01')
    assert resp.status_code == 200
    body = resp.get_json()
    assert body['ok'] is False
    assert body['fallback'] == 'manual'
    assert 'manually' in body['error']


def test_the_service_refuses_current_without_calling_out(monkeypatch):
    """THE GUARD that the adapter is unreachable. weather_providers is still in
    the codebase; nothing may route to it."""
    called = []

    def _boom(*_a, **_k):
        called.append(1)
        raise AssertionError('the live weather provider was called')

    from app import weather_providers
    # Every public entry point of the live adapter, so the guard cannot be
    # satisfied by the call simply going through a different method name.
    for attr in ('fetch', 'get', 'retrieve', '__call__'):
        if hasattr(weather_providers.VisualCrossingProvider, attr):
            monkeypatch.setattr(weather_providers.VisualCrossingProvider, attr,
                                _boom, raising=False)
    payload = weather_service.get_weather('current', reference_date='2026-09-01')
    assert payload['ok'] is False and payload['fallback'] == 'manual'
    assert called == [], 'the removed mode still reached the provider'


def test_the_historical_source_still_works(staff_client):
    """The other pre-fill path must be untouched by the removal."""
    resp = staff_client.get('/api/weather?mode=historical&year=2024&month=7')
    assert resp.status_code == 200
    body = resp.get_json()
    assert 'ok' in body
    if body['ok']:
        assert body['values'] and body['meta']['weather_mode'] == 'historical'


def test_a_submitted_current_mode_is_recorded_as_manual(staff_client):
    """Nothing claims a source it did not use: a stale form (or a crafted POST)
    naming the removed mode is recorded as what actually happened -- the values
    the user submitted."""
    meta = routes._build_weather_meta({'weather_mode': 'current',
                                       'weather_reference_date': '2026-09-01'}, {})
    assert meta['weather_mode'] == 'manual'
    assert meta['weather_source'] == 'Manual Input'


# ── the past is preserved ─────────────────────────────────────────────────────

def test_saved_visual_crossing_rows_still_render_in_history(staff_client):
    """THE GUARD on the 30 existing rows. A removal that quietly relabelled
    them would rewrite the record of how those predictions were made."""
    _save_visual_crossing_row()
    html = staff_client.get('/history').get_data(as_text=True)
    assert 'Visual Crossing' in html, 'a saved row lost its weather source'


def test_the_label_for_the_removed_mode_is_still_defined():
    assert routes.WEATHER_SOURCE_LABELS['current'] == 'Visual Crossing'


def test_the_result_card_can_still_describe_a_current_row():
    """The prediction-details card branches on weather_mode == 'current'; those
    branches serve stored rows and must survive the removal."""
    page = open(os.path.join(REPO_ROOT, 'templates', 'predict.html'),
                encoding='utf-8').read()
    assert "wm.weather_mode == 'current'" in page
    assert "pd.weather_mode == 'current'" in page
    assert 'Current Weather (Visual Crossing)' in page


def test_the_result_label_strings_survive():
    js = open(os.path.join(REPO_ROOT, 'static', 'js', 'main.js'),
              encoding='utf-8').read()
    # COUNTED, not merely present: main.js carries an English and a Filipino
    # dictionary, so a key deleted from one is still found by `in`. An earlier
    # version of this check asserted presence and its mutation MISSED.
    for key in ("'result-wsrc-current'", "'review-wsrc-current'",
                "'predict-label-rainfall-mtd'"):
        assert js.count(key) >= 2, '%s is missing from a language' % key
    # ...while the input-side strings for the removed controls are gone.
    assert "'predict-wsrc-current'" not in js
    assert "'predict-wsrc-fetch'" not in js


def test_the_script_no_longer_fetches_live_weather():
    js = open(os.path.join(REPO_ROOT, 'static', 'js', 'predict_weather.js'),
              encoding='utf-8').read()
    assert 'mode=current' not in js
    assert 'fetchCurrent' not in js and 'syncCurrentToMonth' not in js
    # The historical fetch is untouched.
    assert 'mode=historical' in js
