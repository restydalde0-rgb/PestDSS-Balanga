"""Filters on Crop Intelligence: years and season, and a month range.

WHAT THIS ADDED
  * parse_outbreak_period() -- the official records are written four different
    ways ("WS-2021", "Jan-May 2022", "Oct 2022-Jan 2023", "Nov-Dec 2024 (A)"),
    so each record's year and season are parsed SERVER-SIDE. Guessing at those
    strings in the browser would be invention, which is the one thing this page
    exists not to do.
  * outbreak_records_with_periods() -- attaches them to COPIES. OUTBREAK_RECORDS
    is a module global shared by every request in the process.
  * A year/season control above each government-record chart (per crop: the
    three cover different years) and one month range for both PAGASA charts.

A RANGE THAT CROSSES A YEAR is filed under the year it STARTS: "Oct 2022-Jan
2023" is 2022, matching the order the chart already draws.

SANDBOX -- IN FROM THE FIRST LINE
Everything here parses constants, or renders a page read-only. No database row,
no dataset, no model, no subprocess: the page reads the crop tables through the
analytics cache, and these tests never write. tests/conftest.py hashes every
live file and the live predictions.db around the session as the independent
check that the render stayed read-only.
"""
import copy
import os
import re

import pytest

from app import routes

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE_DB = os.path.join(REPO_ROOT, 'predictions.db')


@pytest.fixture(autouse=True)
def _read_only_and_never_live(app):
    """Before any assertion: this module writes nothing, and the untouched
    module-global records are restored afterwards whatever a test did."""
    from app.db import DB_PATH
    assert os.path.abspath(DB_PATH) != os.path.abspath(LIVE_DB)
    pristine = copy.deepcopy(routes.OUTBREAK_RECORDS)
    yield
    assert routes.OUTBREAK_RECORDS == pristine, \
        'a test mutated the shared OUTBREAK_RECORDS'


# ── the parser ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize('period,expected', [
    ('WS-2021', (2021, 'Wet')),
    ('WS-2025', (2025, 'Wet')),
    ('DS-2022', (2022, 'Dry')),
    ('Jan–May 2022', (2022, 'Dry')),           # starts in January
    ('Nov–Dec 2021', (2021, 'Wet')),           # starts in November
    ('Jan–Feb 2023', (2023, 'Dry')),
    ('Oct 2022–Jan 2023', (2022, 'Wet')),      # crosses: filed under the start
    ('Nov–Dec 2024 (A)', (2024, 'Wet')),       # the (A)/(B) suffix is ignored
    ('Nov–Dec 2024 (B)', (2024, 'Wet')),
    ('Oct 2024–Jan 2025', (2024, 'Wet')),
])
def test_every_period_shape_parses(period, expected):
    assert routes.parse_outbreak_period(period) == expected


def test_a_hyphen_reads_the_same_as_an_en_dash():
    """The records use an en dash; a hyphen typed by hand must not silently
    become an unparsed record."""
    assert routes.parse_outbreak_period('Jan-May 2022') == (2022, 'Dry')
    assert routes.parse_outbreak_period('Oct 2022-Jan 2023') == (2022, 'Wet')


@pytest.mark.parametrize('period', ['', None, 'garbage', '2021', 'Smarch–Apr 2022'])
def test_an_unrecognised_period_is_admitted_not_invented(period):
    """(None, None) keeps the record visible under "all years" rather than
    dropping it from a page whose whole point is the record existing."""
    assert routes.parse_outbreak_period(period) == (None, None)


def test_every_real_record_in_the_page_actually_parses():
    """THE GUARD on the parser. Not a sample: every record the page ships."""
    unparsed = [(key, row['period'])
                for key, series in routes.OUTBREAK_RECORDS.items()
                for row in series['records']
                if routes.parse_outbreak_period(row['period']) == (None, None)]
    assert unparsed == [], 'these official records do not parse: %s' % unparsed


# ── attaching them without touching the shared records ────────────────────────

def test_the_parsed_fields_are_attached_to_copies():
    """THE GUARD on the shared state. OUTBREAK_RECORDS is read by every request
    in this process; writing into it would leak one render into the next."""
    enriched = routes.outbreak_records_with_periods(routes.OUTBREAK_RECORDS)
    assert enriched['rice_stem_borer']['records'][0]['year'] == 2021
    source = routes.OUTBREAK_RECORDS['rice_stem_borer']['records'][0]
    assert 'year' not in source and 'season' not in source
    assert (enriched['rice_stem_borer']['records'][0] is not source)

    # Mutating the copy must not reach the source either.
    enriched['rice_stem_borer']['records'][0]['area_has'] = -999
    assert routes.OUTBREAK_RECORDS['rice_stem_borer']['records'][0]['area_has'] != -999


def test_years_are_listed_per_crop_not_per_series():
    """Rice draws two series in one chart, and the three crops cover different
    years -- one shared list would offer Mango a year it has no record for."""
    enriched = routes.outbreak_records_with_periods(routes.OUTBREAK_RECORDS)
    years = routes.outbreak_years_by_crop(enriched)
    assert years['rice'] == [2021, 2022, 2023, 2024, 2025]
    assert years['mango'] == [2021, 2022, 2023, 2024]
    assert years['eggplant'] == [2022, 2024]
    assert 2025 not in years['mango'] and 2025 not in years['eggplant']


# ── the page ──────────────────────────────────────────────────────────────────

def test_the_page_renders_a_filter_above_every_government_chart(staff_client):
    html = staff_client.get('/crop-intelligence').get_data(as_text=True)
    for slug in ('rice', 'mango', 'eggplant'):
        assert 'data-ci-gov-filter="%s"' % slug in html
        # The control sits ABOVE its own chart, not somewhere else on the page.
        assert (html.index('data-ci-gov-filter="%s"' % slug)
                < html.index('id="ci-govchart-%s"' % slug))


def test_each_crops_filter_offers_only_its_own_years(staff_client):
    html = staff_client.get('/crop-intelligence').get_data(as_text=True)
    block = re.search(r'data-ci-gov-filter="eggplant".*?</div>\s*</div>\s*</div>',
                      html, re.S).group(0)
    assert '>2022<' in block and '>2024<' in block
    assert '>2025<' not in block, 'eggplant has no 2025 record to offer'


def test_the_page_renders_one_month_range_for_both_climate_charts(staff_client):
    html = staff_client.get('/crop-intelligence').get_data(as_text=True)
    assert html.count('data-ci-month-filter') == 1
    assert (html.index('data-ci-month-filter')
            < html.index('id="pagasaRainfallChart"')
            < html.index('id="pagasaTempChart"'))


def test_the_records_reach_the_page_with_their_years(staff_client):
    """The script filters on these, so their absence would silently disable
    every year and season control on the page."""
    html = staff_client.get('/crop-intelligence').get_data(as_text=True)
    island = re.search(r'id="ci-gov-data">(.*?)</script>', html, re.S).group(1)
    assert '"year": 2021' in island or '&#34;year&#34;: 2021' in island
    assert '"season": "Wet"' in island or '&#34;season&#34;: &#34;Wet&#34;' in island


def test_rendering_the_page_leaves_the_shared_records_untouched(staff_client):
    """Rendered twice: the second visitor must see what the first one saw."""
    first = staff_client.get('/crop-intelligence').get_data(as_text=True)
    second = staff_client.get('/crop-intelligence').get_data(as_text=True)
    assert 'data-ci-gov-filter="rice"' in first
    island_1 = re.search(r'id="ci-gov-data">(.*?)</script>', first, re.S).group(1)
    island_2 = re.search(r'id="ci-gov-data">(.*?)</script>', second, re.S).group(1)
    assert island_1 == island_2


# ── the script's contract ─────────────────────────────────────────────────────

def _js():
    return open(os.path.join(REPO_ROOT, 'static', 'js', 'crop_intelligence.js'),
                encoding='utf-8').read()


def test_the_script_filters_into_new_arrays_and_redraws():
    js = _js()
    # Filters the records it was given, by the parsed fields.
    assert 'govRecordsFor' in js and 'r.season !== f.season' in js
    assert 'r.year < f.from' in js and 'r.year > f.to' in js
    # Destroys before redrawing: Chart.js leaks a canvas otherwise.
    assert 'govCharts[crop.slug].destroy()' in js
    assert 'climateCharts[k].destroy()' in js
    # The month range slices copies of the PAGASA arrays. Asserted on the
    # `data:` and `labels:` lines specifically: an earlier version of this
    # check matched the slice used for the bar COLOURS, so a chart plotting the
    # unfiltered array went unnoticed (its mutation check missed).
    assert 'labels: monthSlice(PAGASA.labels)' in js
    assert 'data: monthSlice(PAGASA.rainfall)' in js
    assert 'data: monthSlice(PAGASA.max_temp)' in js
    assert 'data: monthSlice(PAGASA.min_temp)' in js
    assert 'data: PAGASA.' not in js, 'a climate chart plots an unfiltered array'
    assert 'labels: PAGASA.labels' not in js


def test_the_script_says_so_instead_of_drawing_an_empty_chart():
    """An empty chart reads as "no outbreaks happened", which is a different and
    much stronger claim than "no records in this range"."""
    js = _js()
    assert 'No official records for the selected years or season' in js
    assert 'The records themselves are unchanged' in js


def test_the_script_refuses_a_backwards_range_rather_than_swapping_it():
    js = _js()
    assert 'range not applied' in js
    assert js.count('from > to') >= 2, 'both filters must refuse a backwards range'
