"""Mango and Eggplant are independent model tracks.

WHAT CHANGED
------------
They used to be one 'crops' track: one training button, one shared artifact set,
one model_versions row covering both. Now each crop has its own dataset, its own
training task, its own artifacts and its own version. Nothing trains them
together, and no UI element may imply it does.

THE PART THAT NEEDED PROVING
----------------------------
A per-crop track has no version of its own until somebody retrains it, and the
naive reading of that gap is dangerous rather than merely untidy. With no
fallback:

    dataset_fingerprint_for('mango')  -> None
    dataset_state('mango')            -> 'unverified'
    dataset_matches_model('mango')    -> None
    datasets.dataset_status('mango')  -> 'Current'      (never-cry-wolf rule)
    model_status('mango')             -> 'Active'

...which renders identically to a genuinely verified model, AND stops an edit to
the Mango dataset from ever marking the model stale, because the comparison it
relies on is unavailable. The staleness signal would disappear silently for as
long as the retrain was delayed.

The fingerprint is not actually missing: the legacy crops_v* row records BOTH
crops under their own keys, because _current_dataset_fingerprints('crops')
walked TRACK_DATASETS['crops']. So the fallback reads a fact the system already
stored. test_legacy_fingerprint_fallback_* below is the proof, and
test_an_edited_dataset_is_still_reported_stale_during_the_gap is the regression
this whole design exists to prevent.

SAFETY: no model is fitted here. The training-orchestration tests replace the
per-crop trainers with stubs, because what needs testing is which artifacts a
run writes -- the fitting code itself was lifted verbatim and is unchanged.
Every database is a throw-away built in tmp_path.
"""
import importlib.util
import json
import os
import sqlite3

import pytest

from app import datasets as ds
from app import mlops
from app import schema_migrations as sm

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CROPS = ('mango', 'eggplant')


def _dispatcher():
    spec = importlib.util.spec_from_file_location(
        '_rat_probe', os.path.join(REPO_ROOT, 'scripts', 'run_admin_task.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ── 1. the registry ───────────────────────────────────────────────────────────

@pytest.mark.parametrize('crop', CROPS)
def test_each_crop_is_its_own_track(crop):
    assert crop in mlops.TRACK_FILES
    assert crop in mlops.TRACK_DATASETS
    assert crop in mlops.COMPANION_FILES
    assert mlops.valid_track(crop) is True
    assert mlops.TRACK_DATASETS[crop] == [crop], \
        'a per-crop track trains from exactly its own dataset'


@pytest.mark.parametrize('crop', CROPS)
def test_each_crop_owns_its_feature_contract_and_report(crop):
    """The point of the split: one crop's archive must restore without
    depending on the other crop's training run."""
    files = mlops.TRACK_FILES[crop]
    assert '%s_feature_cols.pkl' % crop in files
    assert '%s_model_report.json' % crop in files
    assert 'crop_feature_cols.pkl' not in files
    assert 'crop_models_report.json' not in files
    other = 'eggplant' if crop == 'mango' else 'mango'
    assert not [f for f in files if f.startswith(other)], \
        'a per-crop track must not carry the other crop%s files' % "'s"


def test_the_legacy_crops_track_is_retained_untouched():
    """Historical crops_v* archives must stay readable and restorable, and
    model_restore refuses a track it cannot resolve in TRACK_FILES."""
    assert 'crops' in mlops.TRACK_FILES
    assert mlops.valid_track('crops') is True
    assert mlops.LEGACY_TRACKS == frozenset({'crops'})
    assert set(mlops.TRACK_FILES['crops']) == {
        'mango_pest_rf.pkl', 'mango_severity_rf.pkl', 'mango_pest_categories.pkl',
        'eggplant_pest_rf.pkl', 'eggplant_severity_rf.pkl',
        'eggplant_pest_categories.pkl',
        'crop_feature_cols.pkl', 'crop_models_report.json'}


def test_datasets_map_each_crop_to_its_own_track():
    assert ds.TRACK_OF['mango'] == 'mango'
    assert ds.TRACK_OF['eggplant'] == 'eggplant'
    assert ds.TRACK_OF['rice'] == 'rice'


# ── 2. the tasks ──────────────────────────────────────────────────────────────

def test_there_is_no_combined_training_task_any_more():
    assert 'train_crops' not in mlops.TASKS
    assert 'train_crops' not in mlops.TASK_OUTPUTS
    assert 'train_crops' not in mlops.TASK_VERIFY
    assert 'train_crops' not in _dispatcher().TASKS
    assert 'crops' not in {t['train_track'] for t in mlops.TASKS.values()}


@pytest.mark.parametrize('crop', CROPS)
def test_each_crop_has_its_own_training_task(crop):
    task = 'train_%s' % crop
    assert mlops.TASKS[task]['train_track'] == crop
    assert task in _dispatcher().TASKS
    # A training task writes only into its own candidate directory, so it has no
    # entry in either manifest -- there is no deployed file for it to overwrite,
    # back up or check the freshness of. Verification is _verify_candidate's job.
    assert task in mlops.STAGED_TASKS
    assert task not in mlops.TASK_OUTPUTS
    assert task not in mlops.TASK_VERIFY
    # Only this crop's artifacts are required of it. The shared OOD envelope is
    # staged per crop now (a partial document), so it names no other crop either.
    other = 'eggplant' if crop == 'mango' else 'mango'
    assert not [f for f in mlops.TRACK_FILES[crop] if other in f]


def test_no_task_label_implies_the_crops_are_trained_together():
    for task, spec in mlops.TASKS.items():
        blob = '%s %s %s' % (spec['label'], spec['description'],
                             spec.get('warning') or '')
        assert not ('Mango' in blob and 'Eggplant' in blob), \
            '%s still names both crops: %r' % (task, spec['label'])


def test_the_dispatcher_and_the_catalog_agree():
    assert set(mlops.TASKS) == set(_dispatcher().TASKS)


def test_the_old_combined_route_is_refused(admin_client, monkeypatch):
    def _boom(*a, **k):
        pytest.fail('the removed combined task launched a subprocess')

    monkeypatch.setattr(mlops.subprocess, 'Popen', _boom)
    resp = admin_client.post('/admin/ml/run/train_crops',
                             data={'csrf_token': admin_client.csrf})
    assert resp.status_code in (302, 303)
    assert mlops.get_status()['running'] is False
    assert admin_client.get('/admin/ml/results/train_crops').status_code == 404


# ── 3. the legacy fallback ────────────────────────────────────────────────────

MANGO_FP = 'FP-MANGO'
EGG_FP = 'FP-EGG'


@pytest.fixture
def registry(tmp_path, monkeypatch):
    """A throw-away model_versions holding only a legacy active crops row."""
    path = str(tmp_path / 'registry.db')
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute(sm.model_versions_ddl())
    conn.execute(
        'INSERT INTO model_versions (track, version_label, archive_dir, '
        'metrics_json, trained_by, active, dataset_fingerprint) '
        "VALUES ('crops', 'crops_vLEGACY', 'models/versions/crops_vLEGACY', "
        "'{}', 'admin', 1, ?)",
        (json.dumps({'mango': MANGO_FP, 'eggplant': EGG_FP}),))
    conn.commit()
    monkeypatch.setattr(mlops, 'DB_PATH', path)
    try:
        yield conn, path
    finally:
        conn.close()


def _add_version(conn, track, label, fp, active=1):
    conn.execute(
        'INSERT INTO model_versions (track, version_label, archive_dir, '
        'metrics_json, trained_by, active, dataset_fingerprint) '
        'VALUES (?, ?, ?, ?, ?, ?, ?)',
        (track, label, 'models/versions/%s' % label, '{}', 'pytest', active,
         json.dumps(fp)))
    conn.commit()


@pytest.mark.parametrize('crop', CROPS)
def test_resolve_active_falls_back_to_the_legacy_row(registry, crop):
    row, is_legacy = mlops.resolve_active(crop)
    assert row is not None
    assert row['version_label'] == 'crops_vLEGACY'
    assert is_legacy is True, 'the fallback must be declared, never silent'


@pytest.mark.parametrize('crop', CROPS)
def test_resolve_active_prefers_the_crops_own_version(registry, crop):
    conn, _ = registry
    _add_version(conn, crop, '%s_vOWN' % crop, {crop: 'FP-OWN'})
    row, is_legacy = mlops.resolve_active(crop)
    assert row['version_label'] == '%s_vOWN' % crop
    assert is_legacy is False


def test_resolve_active_reports_nothing_when_there_is_nothing(registry):
    conn, _ = registry
    conn.execute("UPDATE model_versions SET active = 0")
    conn.commit()
    assert mlops.resolve_active('mango') == (None, False)
    assert mlops.resolve_active('rice') == (None, False)


@pytest.mark.parametrize('crop,expected', [('mango', MANGO_FP),
                                           ('eggplant', EGG_FP)])
def test_legacy_fingerprint_fallback_returns_only_this_crops_key(
        registry, crop, expected):
    """Handing back the whole two-crop dict would make
    model_restore.version_dataset_state's set(stored) == set(current) check fail,
    reporting 'unverified' for the very case the fallback exists to fix."""
    got = mlops.dataset_fingerprint_for(crop)
    assert got == {crop: expected}


def test_legacy_fingerprint_fallback_yields_to_a_real_version(registry):
    conn, _ = registry
    _add_version(conn, 'mango', 'mango_vOWN', {'mango': 'FP-NEW'})
    assert mlops.dataset_fingerprint_for('mango') == {'mango': 'FP-NEW'}


def test_rice_has_no_fallback(registry):
    assert 'rice' not in mlops.LEGACY_TRACK_OF
    assert mlops.dataset_fingerprint_for('rice') is None


# ── 4. the regression the fallback exists to prevent ──────────────────────────

@pytest.fixture
def gap(registry, monkeypatch):
    """The gap state: the legacy row is deployed, neither crop retrained yet."""
    monkeypatch.setattr(ds, 'fingerprint',
                        lambda key: {'mango': MANGO_FP,
                                     'eggplant': EGG_FP}.get(key, 'FP-OTHER'))
    return registry


@pytest.mark.parametrize('crop', CROPS)
def test_a_matching_dataset_is_verified_during_the_gap(gap, crop, monkeypatch):
    """Not merely 'unverified-and-assumed-fine' -- actually compared."""
    from src import forecasting as F
    assert mlops.dataset_state(crop) == F.DATASET_MATCH_CURRENT
    assert mlops.dataset_matches_model(crop) is True


@pytest.mark.parametrize('crop', CROPS)
def test_an_edited_dataset_is_still_reported_stale_during_the_gap(
        gap, crop, monkeypatch):
    """THE regression. Without the fingerprint fallback this returns
    'unverified' -> treated as Current -> the model never reads as stale, and an
    administrator edits the dataset with no indication a retrain is needed."""
    from src import forecasting as F
    monkeypatch.setattr(ds, 'fingerprint', lambda key: 'FP-EDITED')
    assert mlops.dataset_state(crop) == F.DATASET_MATCH_CHANGED
    assert mlops.dataset_matches_model(crop) is False


# ── 5. retiring the legacy pointer ────────────────────────────────────────────

def _active(conn):
    return {r['track'] for r in
            conn.execute('SELECT track FROM model_versions WHERE active = 1')}


def test_the_legacy_row_stays_active_while_one_crop_still_needs_it(registry):
    conn, _ = registry
    _add_version(conn, 'mango', 'mango_vOWN', {'mango': 'FP'})
    mlops._retire_legacy_if_superseded(conn, 'mango')
    conn.commit()
    assert 'crops' in _active(conn), \
        'Eggplant is still served by the shared version'
    assert _active(conn) == {'crops', 'mango'}


def test_the_legacy_row_is_retired_once_both_crops_have_their_own(registry):
    conn, _ = registry
    _add_version(conn, 'mango', 'mango_vOWN', {'mango': 'FP'})
    _add_version(conn, 'eggplant', 'eggplant_vOWN', {'eggplant': 'FP'})
    mlops._retire_legacy_if_superseded(conn, 'eggplant')
    conn.commit()
    assert _active(conn) == {'mango', 'eggplant'}, \
        'the shared row claims to be deployed for two crops that have moved on'


def test_retiring_never_fires_for_a_track_with_no_legacy(registry):
    conn, _ = registry
    before = _active(conn)
    mlops._retire_legacy_if_superseded(conn, 'rice')
    conn.commit()
    assert _active(conn) == before


def test_the_legacy_row_is_never_reactivated(registry):
    """Retirement is one-way: this helper only ever clears a flag."""
    conn, _ = registry
    conn.execute("UPDATE model_versions SET active = 0 WHERE track = 'crops'")
    _add_version(conn, 'mango', 'mango_vOWN', {'mango': 'FP'})
    _add_version(conn, 'eggplant', 'eggplant_vOWN', {'eggplant': 'FP'})
    mlops._retire_legacy_if_superseded(conn, 'mango')
    conn.commit()
    assert 'crops' not in _active(conn)


# ── 6. training orchestration (no model is fitted) ────────────────────────────

@pytest.fixture
def fake_training(tmp_path, monkeypatch):
    """Replace the per-crop trainers with stubs that write a marker artifact.

    What needs testing is WHICH artifacts a run produces. The fitting code was
    lifted verbatim into _train_mango/_train_eggplant and is unchanged, so
    actually fitting two calibrated forests here would cost minutes and prove
    nothing new.
    """
    from src import train_crop_rf as tcr
    models = tmp_path / 'models'
    models.mkdir()
    # Redirected through the real mechanism (src/paths.models_out) rather than
    # by patching a module constant: the constant is gone, because a training
    # run resolves its output directory per call so a candidate run can be sent
    # somewhere other than models/. Setting the variable exercises the same path
    # an actual candidate run takes.
    monkeypatch.setenv('PESTDSS_MODELS_OUT', str(models))
    monkeypatch.setattr(tcr, '_load_table', lambda crop: {'crop': crop})

    def _stub(crop):
        def _train(table):
            open(os.path.join(str(models), '%s_pest_rf.pkl' % crop), 'wb').close()
            return {'n_rows': 1, 'pest_model': {'accuracy': 1.0}}
        return _train

    monkeypatch.setattr(tcr, '_TRAINER', {c: _stub(c) for c in CROPS})
    return tcr, models


@pytest.mark.parametrize('crop', CROPS)
def test_training_one_crop_writes_only_that_crops_artifacts(fake_training, crop):
    tcr, models = fake_training
    tcr.run(crop)
    written = set(os.listdir(str(models)))
    other = 'eggplant' if crop == 'mango' else 'mango'
    assert '%s_feature_cols.pkl' % crop in written
    assert '%s_model_report.json' % crop in written
    assert not [f for f in written if f.startswith(other)]
    # The legacy shared artifacts belong to a combined run only.
    assert 'crop_feature_cols.pkl' not in written
    assert 'crop_models_report.json' not in written


@pytest.mark.parametrize('crop', CROPS)
def test_a_per_crop_report_is_keyed_by_its_crop(fake_training, crop):
    """Same shape as the combined report, so a reader falling back to the legacy
    file needs a different filename, not a different code path."""
    tcr, models = fake_training
    tcr.run(crop)
    with open(os.path.join(str(models), '%s_model_report.json' % crop)) as f:
        payload = json.load(f)
    assert crop in payload
    assert 'feature_cols' in payload and 'note' in payload
    other = 'eggplant' if crop == 'mango' else 'mango'
    assert other not in payload


def test_a_combined_run_still_writes_the_legacy_artifacts(fake_training):
    """run_rf_pipeline.py calls run() with no arguments and documents that it
    produces crop_models_report.json."""
    tcr, models = fake_training
    tcr.run()
    written = set(os.listdir(str(models)))
    assert 'crop_feature_cols.pkl' in written
    assert 'crop_models_report.json' in written
    for crop in CROPS:
        assert '%s_feature_cols.pkl' % crop in written
        assert '%s_model_report.json' % crop in written


def test_an_unknown_crop_is_refused(fake_training):
    tcr, _ = fake_training
    with pytest.raises(ValueError, match='unknown crop'):
        tcr.run('durian')


def test_run_pipeline_helper_still_imports_run_with_no_arguments():
    """run_rf_pipeline.py does `from train_crop_rf import run` and calls it bare;
    a required parameter would break that standalone pipeline."""
    import inspect
    from src import train_crop_rf as tcr
    sig = inspect.signature(tcr.run)
    assert sig.parameters['crop'].default is None


# ── 7. the console markers the step timeline keys on ──────────────────────────

def test_the_console_markers_are_preserved():
    """static/js/admin_ml.js advances its step timeline only when these exact
    strings appear in the streamed log."""
    import io
    src = io.open(os.path.join(REPO_ROOT, 'src', 'train_crop_rf.py'),
                  encoding='utf-8').read()
    for marker in ('[Mango] training', '[Eggplant] training',
                   '[CropRF] Saved models'):
        assert marker in src, 'console step marker lost: %r' % marker
