"""Two small honesty fixes found in live testing.

A. THE TWO WEATHER FILES ARE NOT THE SAME FILE
Predict's "Historical Monthly Reference" reads data/raw/weather_data.csv (a
fixed monthly reference, 2014-2024, also read by the preprocessing pipeline).
The managed "Weather Dataset" is data/raw/Weather Data.csv -- with the space --
a daily Visual Crossing export that feeds analytics. The separation is
deliberate (AUTH_RBAC_DEVELOPER_AUDIT.md 6.4), so removing the managed dataset
leaves the Predict option working. Nothing was renamed: the wording now says
so, at every point that implied otherwise.

B. THE FORECAST NOW DISCLOSES A REMOVED DATASET
The classifier has reported 'Dataset Removed' since Phase 2. The forecast said
nothing at all, so a removed dataset left the public projection being served
with no disclosure while the classifier beside it declared the same fact.

SANDBOX -- IN FROM THE FIRST LINE
The dataset-removal tests redirect every managed dataset into tmp_path (live
CSVs COPIED in) before any assertion, so "removed" means a copy is deleted and
never a live file. The rest read constants or render pages. tests/conftest.py
hashes every live file and the live predictions.db around the session as the
independent check.
"""
import os
import shutil

import pytest

from app import datasets as ds
from app import forecast_ops as fops
from app import mlops
from app import weather_providers as wp

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TRACK = 'forecast_rice'
KEY = 'rice'


# ══════════════════════════════════════════ A. the two weather files

def test_the_two_weather_files_are_genuinely_different():
    """The finding itself, pinned: a future edit that pointed one at the other
    would silently change what Predict pre-fills."""
    provider = os.path.abspath(wp.WEATHER_CSV)
    managed = os.path.abspath(ds.DATASETS['weather']['path'])
    assert provider != managed
    assert os.path.basename(provider) == 'weather_data.csv'
    assert os.path.basename(managed) == 'Weather Data.csv'


def test_the_historical_option_does_not_read_the_managed_dataset():
    """Still true, for a new reason. The option used to read a fixed file; it
    now reads the RICE TRAINING dataset (see
    tests/test_historical_reference_live.py). Either way, what it never reads
    is the managed "Weather Dataset" -- which is the confusion this module
    exists to pin."""
    from app import weather_service
    provider = weather_service._HISTORICAL
    assert provider.dataset_key == 'rice'
    assert os.path.abspath(provider._path()) != os.path.abspath(
        ds.DATASETS['weather']['path'])


def test_the_predict_note_names_its_real_source(staff_client):
    """SUPERSEDED AND RE-POINTED. This first asserted the note said "not the
    Weather Dataset in Dataset Management". The option then moved to the
    training dataset, so the note names THAT instead -- which settles the same
    confusion by saying what the source is rather than what it is not."""
    # RE-POINTED AGAIN: the reference now reads the built-in NASA POWER file
    # first (so it survives the one-dataset Remove) and the dataset for newer
    # years; the note names both.
    # RE-POINTED A THIRD TIME: the years follow the current dataset and the
    # values are NASA POWER for that month; the note says both.
    html = staff_client.get('/predict').get_data(as_text=True)
    note = html[html.index('predict-wsrc-historical-note'):][:900]
    assert 'NASA POWER weather for Balanga' in note
    assert 'current dataset' in note


def test_neither_language_names_the_managed_dataset_as_the_source():
    """main.js holds an English and a Filipino dictionary, and the confusion
    this module pins is the managed dataset being taken for the source.

    SUPERSEDED AND RE-POINTED: this first required both languages to NAME the
    Weather Dataset ("not this one"). The option then moved to the training
    dataset and the note names that instead, so the property became the
    reverse -- neither language may present the managed dataset as the source,
    and neither may leave the source unnamed.
    """
    js = open(os.path.join(REPO_ROOT, 'static', 'js', 'main.js'),
              encoding='utf-8').read()
    assert js.count("'predict-wsrc-historical-note':") == 2
    for chunk in js.split("'predict-wsrc-historical-note':")[1:]:
        line = chunk.splitlines()[0]
        assert 'Weather Dataset' not in line, 'a language still names it'
        assert 'dataset' in line.lower(), 'a language names no source at all'



def test_the_weather_dataset_is_not_part_of_dataset_management(admin_client):
    """The one dataset carries its own weather on every row, so the separate
    Weather dataset is no longer imported, listed or removed there."""
    html = admin_client.get('/admin/datasets').get_data(as_text=True)
    assert 'data-ds-row="weather"' not in html
    assert 'data-ov-row="weather"' not in html


def test_removing_the_weather_dataset_leaves_the_option_working(tmp_path,
                                                                monkeypatch):
    """THE POINT OF THE WHOLE FIX, asserted rather than described: the option
    keeps working when the managed dataset is gone."""
    from app import weather_service
    copy = tmp_path / 'Weather Data.csv'
    shutil.copy2(ds.DATASETS['weather']['path'], copy)
    monkeypatch.setitem(ds.DATASETS['weather'], 'path', str(copy))
    os.remove(copy)
    assert not os.path.exists(ds.DATASETS['weather']['path'])

    years = weather_service.available_years()
    assert years, 'the historical reference stopped working'
    payload = weather_service.get_weather('historical', year=years[0], month=1)
    assert payload['ok'] is True


# ══════════════════════════════════════════ B. the forecast disclosure

@pytest.fixture
def removable_datasets(tmp_path, monkeypatch):
    """Every managed dataset, copied into tmp_path, so a test may delete one."""
    live_dir = tmp_path / 'datasets'
    live_dir.mkdir()
    for key, meta in ds.DATASETS.items():
        dest = live_dir / os.path.basename(meta['path'])
        if os.path.exists(meta['path']):
            shutil.copy2(meta['path'], dest)
        monkeypatch.setitem(ds.DATASETS[key], 'path', str(dest))
    live_processed = os.path.abspath(os.path.join(REPO_ROOT, 'data', 'processed'))
    assert not os.path.abspath(ds.DATASETS[KEY]['path']).startswith(live_processed)

    def remove(key=KEY):
        os.remove(ds.DATASETS[key]['path'])
    return remove


def test_the_forecast_reports_a_removed_dataset(removable_datasets):
    before = fops.forecast_status(TRACK)
    assert before['state'] != fops.S_DATASET_REMOVED

    removable_datasets()
    after = fops.forecast_status(TRACK)

    assert after['state'] == fops.S_DATASET_REMOVED
    assert after['dataset_removed'] is True
    assert 'no Rice data in the current dataset' in after['detail']


def test_it_is_amber_not_red(removable_datasets):
    """A removed dataset is a fact about the data, not a failed forecast --
    the same distinction Phase 4 drew between 'not produced' and 'failed'."""
    removable_datasets()
    assert fops.forecast_status(TRACK)['tone'] == 'warning'
    assert fops.STATE_TONE[fops.S_DATASET_REMOVED] == 'warning'


def test_it_outranks_what_it_would_otherwise_say(removable_datasets):
    """Above Needs Revalidation and Active: a revalidation would answer a
    CHANGED dataset, but there is nothing left to revalidate against."""
    removable_datasets()
    status = fops.forecast_status(TRACK)
    assert status['state'] not in (fops.S_NEEDS_REVALIDATION, fops.S_ACTIVE,
                                   fops.S_DATASET_UNVERIFIED)


@pytest.fixture
def active_forecast(app):
    """One ACTIVE forecast row for this track, in the session's throw-away
    database, removed afterwards.

    Seeded rather than assumed: without an active forecast the disclosure's
    "still being served" branch never runs, and two mutation checks passed
    against a state the tests never reached.
    """
    import sqlite3
    from app.db import DB_PATH
    label = 'forecast_rice_vDISCLOSURE'
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        'INSERT INTO forecast_versions (track, crop, version_label, '
        'archive_dir, champion_method, approval_status, activation_status, '
        'active, dataset_fingerprint) '
        "VALUES (?, 'Rice', ?, 'models/versions/%s', 'seasonal_naive', "
        "'approved', 'active', 1, 'FP-SEEDED')" % label,
        (TRACK, label))
    conn.commit()
    conn.close()
    try:
        yield label
    finally:
        conn = sqlite3.connect(DB_PATH)
        conn.execute('DELETE FROM forecast_versions WHERE version_label = ?',
                     (label,))
        conn.commit()
        conn.close()


def test_it_still_names_the_forecast_that_is_being_served(removable_datasets,
                                                          active_forecast):
    """The projection does not disappear -- it keeps serving, and the page says
    which version is doing it. Hiding that would be a different lie."""
    assert fops.active_version(TRACK)['version_label'] == active_forecast
    removable_datasets()
    status = fops.forecast_status(TRACK)
    assert status['state'] == fops.S_DATASET_REMOVED
    assert status['active_label'] == active_forecast
    assert status['active_method'] == 'seasonal_naive'
    # Named as the last approved forecast; it is not shown as live (a crop with
    # no data has no active forecast anywhere -- forecast_active).
    assert 'last one approved' in status['detail']


def test_with_no_forecast_at_all_it_says_that_instead(removable_datasets):
    """The other half: nothing is being served, so nothing is claimed."""
    assert fops.active_version(TRACK) is None
    removable_datasets()
    status = fops.forecast_status(TRACK)
    assert status['state'] == fops.S_DATASET_REMOVED
    assert 'No forecast can be validated' in status['detail']
    assert 'active_label' not in status


def test_both_systems_agree_about_the_same_crop(removable_datasets):
    """THE GUARD on the asymmetry this closes: classifier and forecast now
    answer the same question the same way, through one probe."""
    removable_datasets()
    assert mlops.model_status('rice') == 'Dataset Removed'
    assert fops.forecast_status(TRACK)['state'] == fops.S_DATASET_REMOVED


def test_another_crops_removal_does_not_touch_this_one(removable_datasets):
    removable_datasets('mango')
    assert fops.forecast_status(TRACK)['state'] != fops.S_DATASET_REMOVED
    assert fops.forecast_status('forecast_mango')['state'] == fops.S_DATASET_REMOVED


def test_a_broken_probe_leaves_the_page_renderable(monkeypatch):
    """Status is display. An unexpected error must not blank the page: unknown
    reads as 'not removed', which every other branch already handles."""
    def _boom(_key):
        raise RuntimeError('probe exploded')
    monkeypatch.setattr(mlops, 'dataset_state', _boom)
    assert fops._dataset_is_removed(TRACK) is False
    assert fops.forecast_status(TRACK)['state']


def test_the_admin_page_renders_the_new_state(admin_client, removable_datasets):
    # The section builder behind the former Forecast Model Management page
    # (folded into Dataset Management); its JSON route went with the page.
    from app import forecast_sections as fsec
    removable_datasets()
    data = fsec.build(TRACK)
    assert data['state'] == fops.S_DATASET_REMOVED
    assert data['state_tone'] == 'warning'
