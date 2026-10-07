"""Historical Monthly Reference: the built-in NASA POWER file first, then the
CURRENT training dataset for newer years.

The dataset-source tests below switch the built-in file off (fixture
`no_fixed`) so they test that source alone; the tests at the end cover the
fixed-first order, which is what keeps the reference working after the
one-dataset Remove takes the dataset away.

THE PROBLEM IT FIXES
The reference read a fixed file (data/raw/weather_data.csv, 2014-2024) that no
upload ever changed, so a 2025 dataset could be in use while the dropdown still
stopped at 2024. One source of truth now: the managed Rice training table.

WHAT A MONTH'S VALUES ARE. That table carries per-observation weather, not one
row per month, so each value is the MEAN of that month's rows. Rainfall
included -- it is a mean of the recorded values, NOT a validated monthly total,
and the provenance says 'dataset_monthly_mean' rather than reusing the old
'monthly_total' label that would overclaim it.

FULL MONTHS ONLY: a year is offered only when all twelve months are present.

SANDBOX -- IN FROM THE FIRST LINE
Every test redirects the Rice dataset into tmp_path (a COPY, or a small frame
written there) before any assertion, so the live table is never read for a
result this module asserts on and never written at all. tests/conftest.py
hashes every live file and the live predictions.db around the session as the
independent check.
"""
import os

import pandas as pd
import pytest

from app import datasets as ds
from app import weather_providers as wp
from app import weather_service

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEY = 'rice'
COLS = ('Year', 'Month') + wp.VALUE_FIELDS


@pytest.fixture(autouse=True)
def rice_table(tmp_path, monkeypatch, request):
    """Point the Rice dataset at a table this module owns, and hand tests a
    writer for it. Nothing here can read or write the live file. The other
    crops point nowhere (the reference reads every crop), and unless a test
    asks for `fixed_on`, the built-in reference file is switched off."""
    path = tmp_path / 'features.csv'
    monkeypatch.setitem(ds.DATASETS[KEY], 'path', str(path))
    for other in ('mango', 'eggplant'):
        monkeypatch.setitem(ds.DATASETS[other], 'path', str(tmp_path / ('%s.csv' % other)))
    if 'fixed_on' not in request.fixturenames:
        monkeypatch.setattr(wp.HistoricalProvider, 'fixed_path', str(tmp_path / 'no_fixed.csv'))
    live = os.path.abspath(os.path.join(REPO_ROOT, 'data', 'processed'))
    assert not os.path.abspath(str(path)).startswith(live)

    def write(rows):
        pd.DataFrame(rows, columns=list(COLS)).to_csv(path, index=False)
        return path
    write.path = path
    return write


def _year(year, months=range(1, 13), per_month=2, temp=27.0, rain=10.0):
    rows = []
    for m in months:
        for i in range(per_month):
            rows.append({'Year': year, 'Month': m, 'temp': temp + i,
                         'tempmax': temp + 4 + i, 'tempmin': temp - 4 + i,
                         'humidity': 75.0 + i, 'rainfall': rain + i})
    return rows


# ── which years are offered ───────────────────────────────────────────────────

def test_years_come_from_the_current_dataset(rice_table):
    rice_table(_year(2024) + _year(2025))
    assert weather_service.available_years() == [2024, 2025]


def test_a_new_upload_changes_the_years_with_no_restart(rice_table):
    """THE POINT OF THE CHANGE: importing 2026 makes 2026 selectable."""
    rice_table(_year(2024))
    assert weather_service.available_years() == [2024]
    rice_table(_year(2024) + _year(2026))
    assert weather_service.available_years() == [2024, 2026]


def test_the_dataset_path_is_read_at_call_time(rice_table, tmp_path,
                                               monkeypatch):
    """Not cached at import: the registry is consulted on every call, so a
    dataset that moves (or is removed and restored) is followed."""
    rice_table(_year(2024))
    assert weather_service.available_years() == [2024]

    moved = tmp_path / 'moved' / 'features.csv'
    moved.parent.mkdir()
    pd.DataFrame(_year(2027), columns=list(COLS)).to_csv(moved, index=False)
    monkeypatch.setitem(ds.DATASETS[KEY], 'path', str(moved))
    assert weather_service.available_years() == [2027]


def test_a_partially_covered_year_is_not_offered(rice_table):
    """Eleven months is not a year. Offering it would quietly answer for a
    month the dataset has no rows for."""
    rice_table(_year(2024) + _year(2025, months=range(1, 12)))
    assert weather_service.available_years() == [2024]


def test_no_dataset_means_no_years_rather_than_an_error(rice_table):
    rice_table(_year(2025))
    os.remove(rice_table.path)          # the dataset was removed from the system
    assert weather_service.available_years() == []


# ── what a month returns ──────────────────────────────────────────────────────

def test_values_are_the_mean_of_that_months_rows(rice_table):
    rice_table(_year(2025, per_month=2, temp=20.0, rain=4.0))
    payload = weather_service.get_weather('historical', year=2025, month=3)
    assert payload['ok'] is True
    # per_month=2 writes temp and temp+1 -> mean is temp + 0.5
    assert payload['values']['temp'] == 20.5
    assert payload['values']['rainfall'] == 4.5


def test_the_provenance_does_not_claim_a_validated_monthly_total(rice_table):
    """THE HONESTY GUARD. The old label described a validated NASA POWER
    monthly total; these are means of uploaded rows."""
    rice_table(_year(2025))
    meta = weather_service.get_weather('historical', year=2025, month=1)['meta']
    assert meta['rainfall_aggregation_type'] == 'dataset_monthly_mean'
    assert meta['weather_mode'] == 'historical'
    joined = ' '.join(meta['notes'])
    assert 'not a validated monthly total' in joined
    assert 'training dataset' in joined
    assert 'PAGASA' not in joined and 'NASA' not in joined


def test_a_year_the_dataset_lacks_is_refused_not_substituted(rice_table):
    rice_table(_year(2025))
    payload = weather_service.get_weather('historical', year=2014, month=1)
    assert payload['ok'] is False
    assert '2014 is not available' in payload['error']
    assert payload['fallback'] == 'manual'


def test_a_partially_covered_year_is_refused_for_its_present_months_too(rice_table):
    """January exists, but 2025 is not a fully covered year -- so it is refused
    rather than answering for the months that happen to be there."""
    rice_table(_year(2024) + _year(2025, months=[1, 2, 3]))
    payload = weather_service.get_weather('historical', year=2025, month=1)
    assert payload['ok'] is False


def test_a_missing_weather_column_is_reported_not_guessed(rice_table):
    frame = pd.DataFrame(_year(2025)).drop(columns=['rainfall'])
    frame.to_csv(rice_table.path, index=False)
    payload = weather_service.get_weather('historical', year=2025, month=1)
    assert payload['ok'] is False
    # The explicit check, not an incidental KeyError whose text happens to
    # contain the column name -- that is what let this assertion pass with the
    # check removed, and its mutation MISSED.
    assert 'does not carry the weather columns' in payload['error']
    assert 'rainfall' in payload['error']


def test_an_absent_dataset_is_reported_cleanly(rice_table):
    rice_table(_year(2025))
    os.remove(rice_table.path)
    payload = weather_service.get_weather('historical', year=2025, month=1)
    assert payload['ok'] is False and payload['fallback'] == 'manual'
    assert 'training dataset is not available' in payload['error']


# ── the pages ─────────────────────────────────────────────────────────────────

def test_the_form_offers_the_dataset_years(staff_client, rice_table):
    rice_table(_year(2025) + _year(2026))
    html = staff_client.get('/predict').get_data(as_text=True)
    block = html[html.index('id="weatherYear"'):][:400]
    assert '2025' in block and '2026' in block


def test_the_note_names_both_sources(staff_client, rice_table):
    rice_table(_year(2025))
    html = staff_client.get('/predict').get_data(as_text=True)
    note = html[html.index('predict-wsrc-historical-note'):][:900]
    assert 'built-in NASA POWER monthly reference' in note
    assert 'all twelve months' in note


def test_both_languages_say_the_same_thing():
    js = open(os.path.join(REPO_ROOT, 'static', 'js', 'main.js'),
              encoding='utf-8').read()
    for key in ("'predict-wsrc-historical-note':",
                "'predict-wsrc-historical-desc':",
                "'result-wsrc-dataset-note':"):
        assert js.count(key) == 2, '%s is missing from a language' % key
    for chunk in js.split("'predict-wsrc-historical-note':")[1:]:
        line = chunk.split('\n')[0]
        assert 'dataset' in line.lower() and 'NASA POWER' in line


def test_a_new_prediction_records_the_honest_aggregation_type():
    """What gets SAVED: a year from the dataset is a monthly mean; a year from
    the built-in reference is a validated monthly total."""
    from app import routes
    meta = routes._build_weather_meta(
        {'weather_mode': 'historical', 'weather_reference_year': '2030',
         'weather_reference_month': '1'}, {})
    assert meta['weather_mode'] == 'historical'
    assert meta['rainfall_aggregation_type'] == 'dataset_monthly_mean'


def test_a_built_in_year_is_saved_as_a_monthly_total(fixed_on):
    from app import routes
    meta = routes._build_weather_meta(
        {'weather_mode': 'historical', 'weather_reference_year': '2020',
         'weather_reference_month': '7'}, {})
    assert meta['rainfall_aggregation_type'] == 'monthly_total'


def test_an_older_prediction_keeps_its_own_description():
    """A row saved when the reference WAS the validated file still describes
    itself truthfully; only new rows get the new wording."""
    page = open(os.path.join(REPO_ROOT, 'templates', 'predict.html'),
                encoding='utf-8').read()
    assert "wm.rainfall_aggregation_type == 'dataset_monthly_mean'" in page
    assert 'result-wsrc-dataset-note' in page
    assert 'result-wsrc-historical-note' in page


# ── the built-in reference comes first ───────────────────────────────────────

@pytest.fixture
def fixed_on():
    """The real built-in file (read only)."""
    assert os.path.exists(wp.WEATHER_CSV)
    return wp.WEATHER_CSV


def test_the_built_in_years_survive_the_dataset_being_removed(rice_table, fixed_on):
    """THE POINT: after the one-dataset Remove there is no training data at
    all, and Predict's reference still offers 2014-2024."""
    rice_table(_year(2025))
    os.remove(rice_table.path)
    years = weather_service.available_years()
    assert years[0] == 2014 and years[-1] == 2024
    payload = weather_service.get_weather('historical', year=2020, month=7)
    assert payload['ok'] is True
    assert payload['meta']['rainfall_aggregation_type'] == 'monthly_total'
    assert 'NASA POWER' in payload['meta']['notes'][0]


def test_the_built_in_values_win_for_their_years(rice_table, fixed_on):
    fixed = pd.read_csv(fixed_on)
    row = fixed[(fixed.Year == 2020) & (fixed.Month == 7)].iloc[0]
    rice_table(_year(2020, temp=99.0, rain=999.0))          # a dataset that disagrees
    values = weather_service.get_weather('historical', year=2020, month=7)['values']
    assert values['temp'] == round(float(row['temp']), 2)
    assert values['rainfall'] == round(float(row['rainfall']), 2)


def test_the_dataset_adds_newer_years(rice_table, fixed_on):
    rice_table(_year(2025, temp=30.0, rain=7.0))
    assert weather_service.available_years()[-1] == 2025
    meta = weather_service.get_weather('historical', year=2025, month=2)['meta']
    assert meta['rainfall_aggregation_type'] == 'dataset_monthly_mean'


def test_every_crop_counts_for_newer_years(rice_table, tmp_path, fixed_on):
    rice_table(_year(2024, months=range(1, 13)))
    pd.DataFrame(_year(2026), columns=list(COLS)).to_csv(tmp_path / 'mango.csv', index=False)
    assert 2026 in weather_service.available_years()


def test_the_built_in_file_is_read_by_the_reference():
    provider_source = open(os.path.join(REPO_ROOT, 'app', 'weather_providers.py'),
                           encoding='utf-8').read()
    historical = provider_source[provider_source.index('class HistoricalProvider'):
                                 provider_source.index('class VisualCrossingProvider')]
    assert 'fixed_path = WEATHER_CSV' in historical
