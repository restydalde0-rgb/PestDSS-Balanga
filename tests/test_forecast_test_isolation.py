"""The forecast tests read their own Rice table, never the live one.

conftest.sandboxed_rice_table moves the forecast's INPUT into a sandbox on both
sides of the process boundary. These tests check that it really does -- above
all that the forecast SUBPROCESS, which computes its paths afresh and cannot
see a monkeypatch, recorded the sandboxed table and not production data.

Passing forecast tests are not proof of that on their own: they passed for
months while silently reading the live file, and only failed once that file
changed. The proof has to be a fingerprint comparison.
"""
import os
import subprocess
import sys
import time

from app import cache_invalidation as ci
from app import datasets as ds
from app import forecast_ops as ops
from src import forecasting as F

# Computed here, NOT imported from tests.conftest: importing conftest as a module
# re-executes it under a second name, which reassigns PESTDSS_DB_PATH and the
# admin password mid-suite and drags a second copy of every fixture into this
# file (see the note in tests/test_ui_dataset_cards.py).
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FORECAST_RICE_FIXTURE = os.path.join(REPO_ROOT, 'tests', 'fixtures',
                                     'forecast_rice_features.csv')
LIVE_RICE = os.path.join(REPO_ROOT, 'data', 'processed', 'features.csv')


def _analytics_modules():
    return ci._loaded(ci._ANALYTICS_ALIASES)


def test_in_process_readers_point_at_the_sandbox(sandboxed_rice_table):
    table = str(sandboxed_rice_table)
    assert ds.DATASETS['rice']['path'] == table
    mods = _analytics_modules()
    assert mods, 'no analytics module is loaded'
    for mod in mods:
        assert mod.CROP_TRAINING_CSV['Rice'] == table, mod.__name__
        assert mod.FEATURES_CSV == table, mod.__name__
    assert os.path.abspath(table) != os.path.abspath(LIVE_RICE)


def test_the_sandbox_holds_the_frozen_fixture(sandboxed_rice_table):
    assert (F.file_fingerprint(str(sandboxed_rice_table))
            == F.file_fingerprint(str(FORECAST_RICE_FIXTURE)))


def test_the_forecast_subprocess_reads_the_sandbox_not_production(
        app, sandbox_dir, sandboxed_rice_table):
    """THE GUARD. A real backtest, in a real subprocess, must record the
    fingerprint of the sandboxed table. Recording the live one would mean the
    subprocess escaped the sandbox -- exactly how these tests used to depend on
    production data without anyone noticing."""
    fixture_fp = F.file_fingerprint(str(FORECAST_RICE_FIXTURE))
    live_fp = F.file_fingerprint(LIVE_RICE) if os.path.exists(LIVE_RICE) else None

    ok, msg = ops.start_backtest('forecast_rice', 'pytest')
    assert ok, msg
    start = time.time()
    while ops.get_status()['running'] and time.time() - start < 600:
        time.sleep(0.3)
    result = ops.get_status()['last_result']
    assert result['status'] == 'Success', result['detail']

    recorded = ops.list_versions('forecast_rice')[0]['dataset_fingerprint']
    assert recorded == fixture_fp, (
        'the forecast subprocess recorded %s, not the sandboxed fixture %s'
        % (recorded, fixture_fp))
    if live_fp and live_fp != fixture_fp:
        assert recorded != live_fp, 'the forecast subprocess read production data'


def _run_wrapper(env_value):
    """Invoke the generated wrapper directly, with nothing to forecast into."""
    env = dict(os.environ)
    env.pop('PESTDSS_TEST_RICE_TABLE', None)
    if env_value is not None:
        env['PESTDSS_TEST_RICE_TABLE'] = env_value
    return subprocess.run([sys.executable, ops.RUNNER, 'forecast_rice',
                           os.devnull], env=env, capture_output=True, text=True,
                          timeout=120)


def test_the_wrapper_refuses_to_fall_back_when_the_variable_is_missing(
        sandboxed_rice_table):
    """A wrapper that quietly used the live table when unconfigured would put
    the tests right back where they started."""
    proc = _run_wrapper(None)
    assert proc.returncode != 0
    assert 'PESTDSS_TEST_RICE_TABLE' in proc.stderr


def test_the_wrapper_refuses_the_live_table_outright(sandboxed_rice_table):
    proc = _run_wrapper(LIVE_RICE)
    assert proc.returncode != 0
    assert 'refusing' in (proc.stderr + proc.stdout)


def test_entering_the_sandbox_discards_records_built_from_live_data(request):
    """analytics caches its descriptive records per process. Records parsed
    from the live table before the fixture must not be served inside it."""
    from src import analytics
    analytics.build_crop_records()                      # populate from LIVE
    assert analytics._crop_records_cache is not None

    request.getfixturevalue('sandboxed_rice_table')

    for mod in _analytics_modules():
        assert mod._crop_records_cache is None, mod.__name__
