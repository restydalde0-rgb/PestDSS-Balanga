"""A date range on the Dashboard, through the one filter builder.

WHAT THIS ADDED
  * parse_date_range(): both ends optional and independent; a date that is not
    real, or a range that ends before it starts, is REFUSED and named rather
    than quietly dropped -- a page that ignores half of what you asked for and
    says nothing is how someone reads the wrong rows and believes them.
  * _dashboard_filter_sql() carries the range, so the charts, the tiles, the
    Barangay Risk Overview, the crop-risk tile AND the live poller all describe
    the same rows. They could not disagree before; they still cannot.

SANDBOX -- IN FROM THE FIRST LINE
Everything here reads, renders, or writes to the session's throw-away database
(conftest sets PESTDSS_DB_PATH before app is imported and aborts the run if it
ever resolves to the live predictions.db). Rows are written under one barangay
reserved for this module and deleted afterwards. Nothing trains, forecasts,
imports or touches a live file; tests/conftest.py hashes every live file and
the live predictions.db around the session as the independent check.
"""
import os
import re

import pytest

from app import routes
from app.db import DB_PATH, get_db

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE_DB = os.path.join(REPO_ROOT, 'predictions.db')

#: This module's own corner of the predictions table.
BGY = 'Camacho'


@pytest.fixture(autouse=True)
def _never_the_live_database(app):
    assert os.path.abspath(DB_PATH) != os.path.abspath(LIVE_DB)
    yield
    conn = get_db()
    conn.execute('DELETE FROM predictions WHERE barangay = ?', (BGY,))
    conn.commit()
    conn.close()


def _add(created_at, crop='Rice', severity='High', pest='Rice Blast'):
    conn = get_db()
    cur = conn.execute(
        'INSERT INTO predictions (created_at, crop_type, barangay, month, temp, '
        'tempmax, tempmin, humidity, growth_stage, predicted_pest, severity, '
        'confidence, rainfall) '
        'VALUES (?, ?, ?, 7, 30, 33, 26, 80, ?, ?, ?, 0.9, 120)',
        (created_at, crop, BGY, 'Vegetative', pest, severity))
    conn.commit()
    rid = cur.lastrowid
    conn.close()
    return rid


def _count(client, **params):
    qs = '&'.join('%s=%s' % (k, v) for k, v in params.items())
    return client.get('/api/dashboard-status?' + qs).get_json()


# ── the parser ────────────────────────────────────────────────────────────────

def test_a_good_range_is_taken_as_given():
    assert routes.parse_date_range('2026-09-01', '2026-09-22') == (
        '2026-09-01', '2026-09-22', [])


def test_each_end_is_optional_and_independent():
    assert routes.parse_date_range('2026-09-01', None)[:2] == ('2026-09-01', None)
    assert routes.parse_date_range('', '2026-09-22')[:2] == (None, '2026-09-22')
    assert routes.parse_date_range(None, None) == (None, None, [])


@pytest.mark.parametrize('bad', ['nonsense', '22-09-2026', '2026/09/22', '2026-9-2'])
def test_a_malformed_date_is_refused_and_named(bad):
    date_from, date_to, problems = routes.parse_date_range(bad, None)
    assert (date_from, date_to) == (None, None)
    assert problems and bad in problems[0]


def test_a_date_that_does_not_exist_is_refused():
    _f, _t, problems = routes.parse_date_range('2026-02-31', None)
    assert problems and 'no such date' in problems[0]


def test_a_reversed_range_is_refused_whole():
    """Not half-applied: applying only the 'from' would silently widen the set
    in the opposite direction to what was asked for."""
    date_from, date_to, problems = routes.parse_date_range('2026-09-30',
                                                           '2026-09-01')
    assert (date_from, date_to) == (None, None)
    assert problems and 'after the "to" date' in problems[0]


# ── the SQL builder ───────────────────────────────────────────────────────────

def test_the_builder_adds_both_ends_and_keeps_the_other_filters():
    where, params = routes._dashboard_filter_sql('Ibayo', 'Rice',
                                                 '2026-09-01', '2026-09-22')
    assert where == ('WHERE barangay = ? AND crop_type = ? AND '
                     'date(created_at) >= ? AND date(created_at) <= ?')
    assert params == ['Ibayo', 'Rice', '2026-09-01', '2026-09-22']


def test_the_builder_applies_nothing_it_refused():
    assert routes._dashboard_filter_sql('All', 'All', '2026-09-30',
                                        '2026-09-01') == ('', [])
    assert routes._dashboard_filter_sql('All', 'All', 'nonsense', None) == ('', [])


# ── end to end ────────────────────────────────────────────────────────────────

def test_the_range_selects_the_rows_it_says(staff_client):
    _add('2026-08-15 09:00:00')
    inside = _add('2026-09-10 09:00:00')
    _add('2026-09-25 09:00:00')

    assert _count(staff_client, barangay=BGY)['count'] == 3
    picked = _count(staff_client, barangay=BGY, **{'from': '2026-09-01',
                                                   'to': '2026-09-22'})
    assert picked['count'] == 1 and picked['latest_id'] == inside
    assert _count(staff_client, barangay=BGY,
                  **{'from': '2026-09-01'})['count'] == 2
    assert _count(staff_client, barangay=BGY, to='2026-09-01')['count'] == 1


def test_the_last_day_of_the_range_is_included(staff_client):
    """A prediction saved at 23:59 on the 'to' date is inside it -- comparing
    raw timestamps rather than dates would drop the whole final day."""
    _add('2026-09-22 23:59:59')
    assert _count(staff_client, barangay=BGY, to='2026-09-22')['count'] == 1


def test_the_page_and_the_poller_agree_about_the_range(staff_client):
    """THE GUARD. If the poller counted rows the page is not showing, it would
    reload the page forever, or never."""
    _add('2026-09-10 09:00:00')
    _add('2026-09-25 09:00:00')
    url = ('/dashboard?barangay=%s&from=2026-09-01&to=2026-09-22' % BGY)
    html = staff_client.get(url).get_data(as_text=True)
    form = re.search(r'id="dashFilterForm"(.*?)>', html, re.S).group(1)
    rendered = int(re.search(r'data-count="(\d+)"', form).group(1))

    polled = _count(staff_client, barangay=BGY, **{'from': '2026-09-01',
                                                   'to': '2026-09-22'})
    assert rendered == polled['count'] == 1


def test_the_page_shows_the_dates_it_applied(staff_client):
    _add('2026-09-10 09:00:00')
    html = staff_client.get('/dashboard?from=2026-09-01&to=2026-09-22'
                            ).get_data(as_text=True)
    assert 'id="dashFrom"' in html and 'id="dashTo"' in html
    assert 'value="2026-09-01"' in html and 'value="2026-09-22"' in html
    assert 'dashDateProblems' not in html


def test_the_page_says_when_it_refused_a_date(staff_client):
    """The page below is then showing a WIDER set than was asked for."""
    _add('2026-09-10 09:00:00')
    html = staff_client.get('/dashboard?from=2026-09-30&to=2026-09-01'
                            ).get_data(as_text=True)
    assert 'dashDateProblems' in html
    assert 'was not applied' in html
    # Refused means refused: the boxes do not keep values the page ignored.
    form = re.search(r'id="dashFilterForm".*?</form>', html, re.S).group(0)
    assert 'value="2026-09-30"' not in form


def test_every_panel_honours_the_range_not_just_the_charts(staff_client):
    """THE GUARD, asserted THROUGH THE PAGE. The tiles, the Barangay Risk
    Overview and the crop-risk tile read through the same builder, so one date
    range describes the whole page -- charts fresh beside tiles from a wider
    set would be worse than no filter at all.

    Asserted on rendered HTML rather than by calling the helpers directly: a
    helper that accepts a range means nothing if the page forgets to pass it.
    """
    # Newest row and the riskiest crop both sit OUTSIDE the range, so a panel
    # that ignores the range names Mango / High instead of Rice / Low.
    _add('2026-08-20 09:00:00', crop='Mango', severity='High',
         pest='Fruit Fly')
    _add('2026-09-25 09:00:00', crop='Mango', severity='High',
         pest='Fruit Fly')
    _add('2026-09-10 09:00:00', crop='Rice', severity='Low', pest='Rice Blast')

    html = staff_client.get('/dashboard?barangay=%s&from=2026-09-01'
                            '&to=2026-09-22' % BGY).get_data(as_text=True)

    # With a filter active the header reports the filtered set as "N record(s)".
    assert '1 record<' in html, 'the header count ignored the range'

    # Highest-Risk Crop tile (from _crop_risk_summary).
    tile = re.search(r'Highest-Risk Crop', html)
    assert tile, 'the highest-risk crop tile was not rendered'
    before_tile = html[:tile.start()]
    tile_value = re.findall(r'insight-value">([^<]+)<', before_tile)[-1].strip()
    assert tile_value == 'Rice', (
        'the crop-risk tile ignored the date range (showed %r)' % tile_value)

    # Barangay Risk Overview (from _barangay_risk_summary): the newest row
    # INSIDE the range is the Low one.
    overview = html[html.index('barangay'):]
    assert 'Rice Blast' in overview
    assert 'Fruit Fly' not in overview,         'the risk overview named a prediction from outside the range'


def test_the_clear_button_appears_for_a_date_only_filter(staff_client):
    _add('2026-09-10 09:00:00')
    html = staff_client.get('/dashboard?from=2026-09-01').get_data(as_text=True)
    assert 'dash-filter-clear' in html
