"""Historical Monthly Reference on Predict: the YEARS follow the current
dataset, the NUMBERS come from the NASA POWER weather reference.

THE RULE
  * Years offered = the years in the current dataset (every crop). A 2020-2025
    dataset offers 2020-2025 and nothing else; with no dataset there is
    nothing to offer and the form says so.
  * Each month's values = NASA POWER for Balanga in that month (every day of
    the month: temperature/humidity averaged, rainfall totalled) -- the same
    record the dataset's weather was built from, so the model gets weather on
    its own scale.
  * Only when NASA does not have the month (yet) are the dataset's own rows
    used: their mean, labelled 'dataset_monthly_mean', never passed off as a
    monthly total.

SANDBOX -- IN FROM THE FIRST LINE
Every test points the crop datasets into tmp_path before any assertion, so the
live tables are never read for a result asserted on and never written. Tests
that need the NASA reference either read the real file (read only) or switch
it off (`no_nasa`). tests/conftest.py hashes every live file around the
session, and blocks any NASA download.
"""
import os

import pandas as pd
import pytest

from app import datasets as ds
from app import weather_providers as wp
from app import weather_reference as wr
from app import weather_service

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEY = 'rice'
COLS = ('Year', 'Month') + wp.VALUE_FIELDS


@pytest.fixture(autouse=True)
def rice_table(tmp_path, monkeypatch):
    """Point the Rice dataset at a table this module owns, the other crops
    nowhere, and hand tests a writer for it."""
    path = tmp_path / 'features.csv'
    monkeypatch.setitem(ds.DATASETS[KEY], 'path', str(path))
    for other in ('mango', 'eggplant'):
        monkeypatch.setitem(ds.DATASETS[other], 'path', str(tmp_path / ('%s.csv' % other)))
    live = os.path.abspath(os.path.join(REPO_ROOT, 'data', 'processed'))
    assert not os.path.abspath(str(path)).startswith(live)

    def write(rows):
        pd.DataFrame(rows, columns=list(COLS)).to_csv(path, index=False)
        return path
    write.path = path
    return write


@pytest.fixture
def no_nasa(tmp_path, monkeypatch):
    """The NASA reference switched off: only the dataset can answer."""
    monkeypatch.setattr(wp.HistoricalProvider, 'fixed_path', str(tmp_path / 'no_nasa.csv'))


def _year(year, months=range(1, 13), per_month=2, temp=27.0, rain=10.0):
    rows = []
    for m in months:
        for i in range(per_month):
            rows.append({'Year': year, 'Month': m, 'temp': temp + i,
                         'tempmax': temp + 4 + i, 'tempmin': temp - 4 + i,
                         'humidity': 75.0 + i, 'rainfall': rain + i})
    return rows


def _nasa(year, month):
    return wr.month_values(year, month)


# ── which years are offered ───────────────────────────────────────────────────

def test_years_are_the_datasets_years(rice_table):
    rice_table(_year(2020) + _year(2021) + _year(2025))
    assert weather_service.available_years() == [2020, 2021, 2025]


def test_nasa_years_outside_the_dataset_are_not_offered(rice_table):
    """THE POINT OF THE CHANGE: NASA holds 1991 onward, but a 2020-2025
    dataset offers 2020-2025 only."""
    rice_table(_year(2020) + _year(2025))
    years = weather_service.available_years()
    assert 2014 not in years and 1991 not in years and years == [2020, 2025]


def test_a_new_upload_changes_the_years_with_no_restart(rice_table):
    rice_table(_year(2024))
    assert weather_service.available_years() == [2024]
    rice_table(_year(2024) + _year(2026))
    assert weather_service.available_years() == [2024, 2026]


def test_every_crop_counts(rice_table, tmp_path):
    rice_table(_year(2024))
    pd.DataFrame(_year(2019), columns=list(COLS)).to_csv(tmp_path / 'mango.csv', index=False)
    assert weather_service.available_years() == [2019, 2024]


def test_a_year_with_only_some_months_is_offered(rice_table):
    """The year is in the dataset; NASA has all its months, so it can answer."""
    rice_table(_year(2024) + _year(2025, months=[1, 2, 3]))
    assert weather_service.available_years() == [2024, 2025]
    assert weather_service.get_weather('historical', year=2025, month=8)['ok'] is True


def test_no_dataset_means_no_years(rice_table):
    rice_table(_year(2025))
    os.remove(rice_table.path)
    assert weather_service.available_years() == []
    payload = weather_service.get_weather('historical', year=2020, month=7)
    assert payload['ok'] is False and payload['fallback'] == 'manual'
    assert 'No dataset is imported' in payload['error']


def test_a_year_the_dataset_lacks_is_refused(rice_table):
    rice_table(_year(2025))
    payload = weather_service.get_weather('historical', year=2014, month=1)
    assert payload['ok'] is False and payload['fallback'] == 'manual'
    assert '2014 is not in the current dataset' in payload['error']


# ── what a month returns ──────────────────────────────────────────────────────

def test_the_values_are_nasas_for_that_month(rice_table):
    """The dataset decides the year; NASA gives the numbers -- even when the
    dataset's own rows for that month disagree."""
    rice_table(_year(2020, temp=99.0, rain=999.0))
    payload = weather_service.get_weather('historical', year=2020, month=8)
    nasa = _nasa(2020, 8)
    assert payload['ok'] is True
    assert payload['values']['rainfall'] == nasa['rainfall']
    assert payload['values']['temp'] == nasa['temp']
    meta = payload['meta']
    assert meta['rainfall_aggregation_type'] == 'monthly_total'
    assert 'Built from 31 daily NASA POWER readings' in meta['notes'][0]
    assert 'NASA POWER' in meta['provider']


def test_a_month_nasa_lacks_uses_the_dataset_mean(rice_table, no_nasa):
    rice_table(_year(2025, per_month=2, temp=20.0, rain=4.0))
    payload = weather_service.get_weather('historical', year=2025, month=3)
    assert payload['ok'] is True
    # per_month=2 writes temp and temp+1 -> mean is temp + 0.5
    assert payload['values']['temp'] == 20.5
    assert payload['values']['rainfall'] == 4.5
    meta = payload['meta']
    assert meta['rainfall_aggregation_type'] == 'dataset_monthly_mean'
    joined = ' '.join(meta['notes'])
    assert 'not a validated monthly total' in joined and 'training dataset' in joined


def test_a_month_neither_has_is_refused(rice_table, no_nasa):
    rice_table(_year(2025, months=[1, 2]))
    payload = weather_service.get_weather('historical', year=2025, month=9)
    assert payload['ok'] is False
    assert 'not in the NASA weather reference yet' in payload['error']


def test_a_missing_weather_column_is_reported_not_guessed(rice_table, no_nasa):
    frame = pd.DataFrame(_year(2025)).drop(columns=['rainfall'])
    frame.to_csv(rice_table.path, index=False)
    payload = weather_service.get_weather('historical', year=2025, month=1)
    assert payload['ok'] is False
    assert 'does not carry the weather columns' in payload['error']
    assert 'rainfall' in payload['error']


# ── the pages ─────────────────────────────────────────────────────────────────

def test_the_form_offers_the_dataset_years(staff_client, rice_table):
    rice_table(_year(2021) + _year(2023))
    html = staff_client.get('/predict').get_data(as_text=True)
    block = html[html.index('id="weatherYear"'):][:500]
    assert '2021' in block and '2023' in block and '2014' not in block
    assert 'id="wsrcNoYears"' not in html


def test_the_form_says_when_there_is_no_dataset(staff_client, rice_table):
    rice_table(_year(2025))
    os.remove(rice_table.path)
    html = staff_client.get('/predict').get_data(as_text=True)
    assert 'id="wsrcNoYears"' in html


def test_the_note_names_the_dataset_and_nasa(staff_client, rice_table):
    rice_table(_year(2025))
    html = staff_client.get('/predict').get_data(as_text=True)
    note = html[html.index('data-i18n="predict-wsrc-historical-note"'):][:900]
    assert 'current dataset' in note and 'NASA POWER' in note
    assert 'PAGASA' not in note


def test_both_languages_say_the_same_thing():
    js = open(os.path.join(REPO_ROOT, 'static', 'js', 'main.js'),
              encoding='utf-8').read()
    for key in ("'predict-wsrc-historical-note':",
                "'predict-wsrc-noyears':",
                "'predict-wsrc-historical-desc':",
                "'result-wsrc-dataset-note':"):
        assert js.count(key) == 2, '%s is missing from a language' % key
    for chunk in js.split("'predict-wsrc-historical-note':")[1:]:
        line = chunk.split('\n')[0]
        assert 'dataset' in line.lower() and 'NASA POWER' in line


def test_a_saved_prediction_records_where_its_weather_came_from():
    """A month NASA holds is saved as a real monthly total; one it does not
    hold came from the dataset and is saved as a mean of rows."""
    from app import routes
    meta = routes._build_weather_meta(
        {'weather_mode': 'historical', 'weather_reference_year': '2020',
         'weather_reference_month': '7'}, {})
    assert meta['rainfall_aggregation_type'] == 'monthly_total'
    meta = routes._build_weather_meta(
        {'weather_mode': 'historical', 'weather_reference_year': '2040',
         'weather_reference_month': '1'}, {})
    assert meta['rainfall_aggregation_type'] == 'dataset_monthly_mean'


def test_an_older_prediction_keeps_its_own_description():
    page = open(os.path.join(REPO_ROOT, 'templates', 'predict.html'),
                encoding='utf-8').read()
    assert "wm.rainfall_aggregation_type == 'dataset_monthly_mean'" in page
    assert 'result-wsrc-dataset-note' in page
    assert 'result-wsrc-historical-note' in page


def test_the_reference_reads_the_nasa_daily_file():
    provider_source = open(os.path.join(REPO_ROOT, 'app', 'weather_providers.py'),
                           encoding='utf-8').read()
    historical = provider_source[provider_source.index('class HistoricalProvider'):
                                 provider_source.index('class VisualCrossingProvider')]
    assert 'fixed_path = REFERENCE_DAILY' in historical
    assert wp.REFERENCE_DAILY == wr.DAILY_PATH
