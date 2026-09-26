"""The 'features' and 'preprocess' ML Management tasks are gone, for good.

WHY THESE TESTS EXIST
---------------------
"Run Feature Engineering" rebuilt data/processed/features.csv from
data/processed/merged_data.csv. features.csv IS the managed Rice Training
Dataset (src/paths.py CROP_TABLE), and merged_data.csv is written only by the
offline raw-data scripts -- nothing an administrator imports ever reaches it.
So the button silently replaced whatever had just been imported with a rebuild
of an unrelated, usually months-stale file. It did exactly that three times in
this repository: logs/ml/features_20260717_125757.log,
features_20260717_130933.log and features_20260726_032428.log each record
"Loading merged dataset (467 rows)" followed by a 467-row overwrite of a much
larger live dataset.

It was never a missing feature with a bug. The feature engineering that matters
already runs automatically on every import --
app.dataset_validation.prepare() -> feature_engineering.derive_features() (the
PURE half: identical transforms, writing no file and no model artifact) -- and
src.train_model.load_features() reads exactly that output. The button was a
redundant duplicate whose only distinct behaviour was the destructive part.

'preprocess' was removed in the same change: it produced merged_data.csv, which
after the above has no reader anywhere in the running application, while its
label and position kept teaching the "preprocessing is pipeline step 1, run it
before training" mental model that caused the incidents.

These tests are the standing guard.
test_the_task_catalogs_are_exactly_what_we_expect() in particular pins the exact
task key sets, so re-adding either task fails loudly rather than silently
restoring a one-click path to data loss.

NOTHING HERE RUNS A PIPELINE, A TRAINING JOB OR A SUBPROCESS. The source-text
tests read files as text; the route tests assert refusal and monkeypatch
subprocess.Popen so that any launch attempt fails the test.
"""
import io
import os
import pathlib
import sys

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]

REMOVED_TASKS = ('features', 'preprocess')

#: Exactly the tasks that may exist. Adding one here is a deliberate decision;
#: 'features' or 'preprocess' reappearing is the regression this file guards.
#:
#: Phase 2 replaced the combined 'train_crops' task with independent
#: 'train_mango' and 'train_eggplant' ones. That is a genuine change to the
#: catalog, not a weakening of this guard: the set is still exact, and this file
#: still fails loudly if either removed task comes back.
EXPECTED_TASKS = frozenset({'eda', 'train_rice', 'train_mango', 'train_eggplant',
                            'evaluate'})

#: Directories whose source text must not advertise the removed buttons.
SCAN_DIRS = ('app', 'src', 'scripts', 'templates', 'static/js')
SCAN_SUFFIXES = ('.py', '.js', '.html')


def _source_files():
    for name in SCAN_DIRS:
        root = REPO_ROOT / name
        if not root.is_dir():
            continue
        for path in root.rglob('*'):
            if '__pycache__' in path.parts:
                continue
            if path.is_file() and path.suffix in SCAN_SUFFIXES:
                yield path


def _read(path):
    return io.open(path, encoding='utf-8', errors='replace').read()


# -- 1. The task is gone from the execution catalog ---------------------------

@pytest.mark.parametrize('task', REMOVED_TASKS)
def test_task_is_absent_from_the_mlops_catalog(task):
    from app import mlops
    assert task not in mlops.TASKS
    assert task not in mlops.TASK_OUTPUTS
    assert task not in mlops.TASK_VERIFY


@pytest.mark.parametrize('task', REMOVED_TASKS)
def test_task_is_absent_from_the_admin_page_grouping(task):
    # The advanced-tools grouping itself is gone (ML Management was folded
    # into Dataset Management without it), so no task can be offered there.
    from app import admin
    assert not hasattr(admin, '_ML_ADVANCED_TASKS')


@pytest.mark.parametrize('task', REMOVED_TASKS)
def test_task_is_absent_from_the_cli_dispatcher(task):
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        '_run_admin_task_probe', REPO_ROOT / 'scripts' / 'run_admin_task.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)      # module-level code only adjusts sys.path
    assert task not in mod.TASKS


# -- 2. The engine refuses it, without side effects ---------------------------

@pytest.mark.parametrize('task', REMOVED_TASKS)
def test_start_task_refuses_and_claims_nothing(task, monkeypatch):
    """A refused task must not claim the job slot or launch anything.

    mlops.start_task checks membership BEFORE resolving an interpreter or
    taking a rollback snapshot, so the refusal is genuinely side-effect free.
    """
    from app import mlops

    def _boom(*args, **kwargs):
        pytest.fail('start_task launched a subprocess for a removed task')

    monkeypatch.setattr(mlops.subprocess, 'Popen', _boom)
    ok, msg = mlops.start_task(task, 'pytest')
    assert ok is False
    assert msg == 'Unknown task.'
    assert mlops.get_status()['running'] is False


@pytest.mark.parametrize('task', REMOVED_TASKS)
def test_task_results_returns_none(task):
    from app import mlops
    assert mlops.task_results(task) is None


# -- 3. The HTTP surface ------------------------------------------------------

@pytest.mark.parametrize('task', REMOVED_TASKS)
def test_results_route_404s(admin_client, task):
    assert admin_client.get('/admin/ml/results/%s' % task).status_code == 404


@pytest.mark.parametrize('task', REMOVED_TASKS)
def test_run_route_launches_nothing(admin_client, task, monkeypatch):
    """POSTing the old task id is refused.

    It is a redirect + flash rather than a 404 because admin.ml_run is generic
    over mlops.TASKS. What matters is that no subprocess starts and no job is
    claimed.
    """
    from app import mlops

    def _boom(*args, **kwargs):
        pytest.fail('the run route launched a subprocess for a removed task')

    monkeypatch.setattr(mlops.subprocess, 'Popen', _boom)
    resp = admin_client.post('/admin/ml/run/%s' % task,
                             data={'csrf_token': admin_client.csrf})
    assert resp.status_code in (302, 303)
    assert mlops.get_status()['running'] is False


def test_the_ml_page_offers_no_button_for_either_task(admin_client):
    html = admin_client.get('/admin/ml').get_data(as_text=True)
    assert 'Run Feature Engineering' not in html
    assert 'Run Data Preprocessing' not in html
    for task in REMOVED_TASKS:
        assert '/admin/ml/run/%s' % task not in html


# -- 4. No code path can still reach the destructive rebuild ------------------

def test_the_cli_dispatcher_cannot_call_the_rebuild_entry_points():
    """scripts/run_admin_task.py is the ONLY module mlops executes. If it cannot
    name run_feature_engineering / run_preprocessing, no in-app action can reach
    them."""
    text = _read(REPO_ROOT / 'scripts' / 'run_admin_task.py')
    assert 'run_feature_engineering' not in text
    assert 'run_preprocessing' not in text
    assert '_load_merged' not in text


def test_nothing_locates_merged_data_csv_any_more():
    """merged_data.csv has no reader left in the running application.

    The sharp check is the path constant. src.paths.MERGED_CSV existed so that
    app-side code could locate the file; with both tasks gone, nothing outside
    paths.py itself names it. The two standalone orchestrators
    (src/data_preprocessing.py, src/feature_engineering.py __main__) use their
    own local literals and are unaffected.

    Deliberately NOT a scan for the plain string 'merged_data.csv': the
    remaining mentions under app/ are prose -- an explanatory comment and the
    Data Preparation lineage display -- and a test that cannot tell prose from
    a read would either fail on documentation or be silenced with an allow-list
    broad enough to hide a real reintroduction.
    """
    definition = REPO_ROOT / 'src' / 'paths.py'
    offenders = [str(p.relative_to(REPO_ROOT)) for p in _source_files()
                 if p != definition and 'MERGED_CSV' in _read(p)]
    assert offenders == [], \
        'merged_data.csv is still being located by: %s' % offenders


# -- 5. Standing anti-regression guard ----------------------------------------

def test_the_task_catalogs_are_exactly_what_we_expect():
    """The guard that stops either task quietly coming back."""
    from app import mlops
    assert set(mlops.TASKS) == set(EXPECTED_TASKS)
    assert set(mlops.TASK_OUTPUTS) <= set(EXPECTED_TASKS)
    assert set(mlops.TASK_VERIFY) <= set(EXPECTED_TASKS)


def test_no_source_file_advertises_the_removed_buttons():
    labels = ('Run Feature Engineering', 'Run Data Preprocessing')
    offenders = []
    for path in _source_files():
        text = _read(path)
        for label in labels:
            if label in text:
                offenders.append('%s: %r' % (path.relative_to(REPO_ROOT), label))
    assert offenders == [], 'removed button labels still present: %s' % offenders


# -- 6. The removal did not over-reach ----------------------------------------

def test_the_remaining_tasks_still_work():
    from app import mlops
    for task in sorted(EXPECTED_TASKS):
        assert task in mlops.TASKS
        assert mlops.TASKS[task]['label']
        assert mlops.task_results(task) is not None


def test_feature_engineering_module_is_untouched():
    """run_feature_engineering() itself STAYS -- run_pipeline.py calls it. Only
    the in-app button was removed."""
    sys.path.insert(0, str(REPO_ROOT / 'src'))
    import feature_engineering as fe
    assert callable(fe.derive_features)
    assert callable(fe.run_feature_engineering)


def test_run_pipeline_still_has_its_four_phases():
    """The standalone CRISP-DM orchestrator must keep working."""
    text = _read(REPO_ROOT / 'run_pipeline.py')
    for name in ('run_preprocessing', 'run_feature_engineering',
                 'run_training', 'run_evaluation'):
        assert name in text, 'run_pipeline.py lost %s' % name


def test_the_dataset_card_still_reports_its_own_feature_stage():
    """app.datasets.pipeline_stages has a stage ALSO keyed 'features'. It is a
    different thing -- it reports the dv.prepare step the import really ran --
    and it must survive the removal of the mlops task with the same name."""
    from app import datasets as ds
    meta = ds.get_meta('rice')
    keys = [s['key'] for s in ds.pipeline_stages(meta)]
    assert 'features' in keys


# -- 7. The documentation corrections -----------------------------------------

def test_research_checklist_no_longer_prescribes_the_dangerous_run_order():
    text = _read(REPO_ROOT / 'app' / 'research_analysis.py')
    assert 'Preprocess → Feature Engineering' not in text
    assert 'derive_features' in text


def test_data_preparation_reports_the_real_rice_preparation_module():
    text = _read(REPO_ROOT / 'app' / 'data_preparation_analysis.py')
    stale = 'feature_engineering.run_feature_engineering (+ dataset_validation.prepare)'
    assert stale not in text
    assert 'derive_features' in text


def test_data_preparation_does_not_advertise_a_removed_workflow():
    text = _read(REPO_ROOT / 'app' / 'data_preparation_analysis.py')
    assert 'Rice full-rebuild pipeline (ML Management tasks)' not in text


def test_train_model_error_message_names_a_real_recovery_path(monkeypatch):
    """load_features()'s "dataset missing" message used to send the
    administrator to the very button that caused the loss."""
    sys.path.insert(0, str(REPO_ROOT / 'src'))
    import train_model
    monkeypatch.setattr(train_model, 'PROCESSED_DIR',
                        os.path.join(str(REPO_ROOT), '_no_such_dir_'))
    with pytest.raises(FileNotFoundError) as exc:
        train_model.load_features()
    msg = str(exc.value)
    assert 'Run Feature Engineering' not in msg
    assert 'Dataset Management' in msg


def test_dataset_validation_docstring_names_the_pure_helper():
    text = _read(REPO_ROOT / 'app' / 'dataset_validation.py')
    head = text[:text.index('import ')]
    assert 'derive_features' in head
    assert 'run_feature_engineering' not in head
