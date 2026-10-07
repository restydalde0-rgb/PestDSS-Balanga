"""The consumers of the Mango/Eggplant split, and the gap before each crop's
first independent training.

WHY THIS FILE EXISTS
--------------------
Commit 63c2a3f split Mango and Eggplant into independent tracks and gave each its
own required files: <crop>_feature_cols.pkl and <crop>_model_report.json. Only a
per-crop training run writes them. So on every existing deployment, from the
moment the split ships until each crop is retrained on its own, those files do
not exist -- while the shared legacy crop_feature_cols.pkl and
crop_models_report.json still do, and inference still works.

63c2a3f did not account for that at the ARTIFACT layer. missing_required()
reported the two per-crop files missing, track_state() said 'unavailable', and
model_status('mango') returned "Model Unavailable" for a model that was deployed
and answering predictions. test_the_63c2a3f_defect_* is the regression guard,
and it is mutation-checked: with src.paths.LEGACY_ARTIFACT_OF emptied it fails
with exactly "Model Unavailable".

Everything else here covers the rules that follow from that gap:
  * removal is REFUSED during it (a snapshot would have to be assembled from the
    shared legacy files -- a crops-wide report filed as one crop's own);
  * the legacy 'crops' track can never be removed at all (its files share names
    with the independent per-crop models);
  * a legacy crops_v* version cannot be RESTORED once either crop has its own
    version (it would overwrite that crop's deployed forests);
  * restoring a per-crop version retires the legacy pointer exactly as training
    does;
  * every display surface declares a shared version as shared.

SAFETY: every database is a throw-away in tmp_path and every models/ tree is a
sandbox. No model is trained. The live predictions.db and models/ are never
written.
"""
import json
import os
import shutil
import sqlite3
import tempfile
import types

import joblib
import pytest

from app import datasets as ds
from app import mlops, model_removal, model_restore
from app import schema_migrations as sm
from src import paths as P

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CROPS = ('mango', 'eggplant')
FP = {'mango': 'FP-MANGO', 'eggplant': 'FP-EGG'}

#: Exactly the per-crop file set on disk right after the split: each crop's
#: forests and categories, plus the legacy shared contract and report -- and
#: NOT the per-crop feature contract or report, which only a per-crop run writes.
GAP_FILES = [
    'mango_pest_rf.pkl', 'mango_severity_rf.pkl', 'mango_pest_categories.pkl',
    'eggplant_pest_rf.pkl', 'eggplant_severity_rf.pkl',
    'eggplant_pest_categories.pkl',
    P.LEGACY_CROP_FEATURE_COLS_FILE, P.LEGACY_CROP_REPORT_FILE,
]


def _write_artifact(path, name, label):
    """A real, loadable payload -- restore load-checks every .pkl and parses
    every .json it deploys."""
    if name.endswith('.json'):
        crop = next((c for c in CROPS if name.startswith(c)), None)
        payload = {'version': label}
        if crop:
            payload[crop] = {'n_rows': 1}
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(payload, f)
    elif name.endswith('pest_categories.pkl'):
        joblib.dump(['Anthracnose', 'Fruit Fly'], path)
    elif name.endswith('feature_cols.pkl'):
        joblib.dump(['Month'], path)
    else:
        joblib.dump({'artifact': name, 'version': label}, path)


@pytest.fixture
def box(tmp_path, monkeypatch):
    """Sandbox models/ + versions/ and a throw-away registry, wired into mlops,
    model_restore and model_removal. Under the repo so os.path.relpath works
    (Windows cannot take a relative path across drives)."""
    root = tempfile.mkdtemp(prefix='_pytest_percrop_', dir=REPO_ROOT)
    models = os.path.join(root, 'models')
    versions = os.path.join(models, 'versions')
    os.makedirs(versions)
    db = str(tmp_path / 'registry.db')
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    conn.execute(sm.model_versions_ddl())
    conn.commit()

    monkeypatch.setattr(mlops, 'BASE_DIR', root)
    monkeypatch.setattr(mlops, 'MODELS_DIR', models)
    monkeypatch.setattr(mlops, 'VERSIONS_DIR', versions)
    monkeypatch.setattr(mlops, 'DB_PATH', db)
    monkeypatch.setattr(model_restore, 'DB_PATH', db)
    monkeypatch.setattr(model_removal, 'DB_PATH', db)
    monkeypatch.setattr(model_removal, 'STATE_DIR',
                        os.path.join(models, '_model_state'))
    monkeypatch.setattr(mlops, 'get_status', lambda: {'running': False})
    monkeypatch.setattr(ds, 'fingerprint', lambda key: FP.get(key, 'FP-RICE'))
    monkeypatch.setattr(mlops, '_current_dataset_fingerprints',
                        lambda track: {k: FP.get(k, 'FP-RICE')
                                       for k in mlops.TRACK_DATASETS.get(track, [])})
    ns = types.SimpleNamespace(root=root, models=models, versions=versions,
                               db=db, conn=conn)
    try:
        yield ns
    finally:
        conn.close()
        shutil.rmtree(root, ignore_errors=True)


def deploy(box, names, label='deployed'):
    for n in names:
        _write_artifact(os.path.join(box.models, n), n, label)


def archive(box, track, label):
    d = os.path.join(box.versions, label)
    os.makedirs(d, exist_ok=True)
    for n in mlops.TRACK_FILES[track]:
        _write_artifact(os.path.join(d, n), n, label)
    return os.path.relpath(d, box.root).replace(os.sep, '/')


def add_row(box, track, label, active, fp=None, archive_dir=None):
    fp = fp if fp is not None else {k: FP.get(k, 'FP-RICE')
                                   for k in mlops.TRACK_DATASETS[track]}
    cur = box.conn.execute(
        'INSERT INTO model_versions (track, version_label, archive_dir, '
        'metrics_json, trained_by, active, dataset_fingerprint) '
        'VALUES (?, ?, ?, ?, ?, ?, ?)',
        (track, label, archive_dir or 'models/versions/%s' % label, '{}',
         'pytest', active, json.dumps(fp)))
    box.conn.commit()
    return cur.lastrowid


def active_labels(box):
    return {r['track']: r['version_label'] for r in box.conn.execute(
        'SELECT track, version_label FROM model_versions WHERE active = 1')}


@pytest.fixture
def gap(box):
    """The state of every deployment right after the split."""
    deploy(box, GAP_FILES, 'crops_vLEGACY')
    add_row(box, 'crops', 'crops_vLEGACY', 1)
    return box


# ── 1. the 63c2a3f defect ─────────────────────────────────────────────────────

@pytest.mark.parametrize('crop', CROPS)
def test_the_63c2a3f_defect_gap_crop_is_present_not_missing(gap, crop):
    assert model_removal.missing_required(crop) == []
    assert model_removal.track_state(crop) == model_removal.STATE_PRESENT
    assert sorted(model_removal.served_by_legacy(crop)) == sorted(
        [P.CROP_FEATURE_COLS_FILE[crop], P.CROP_REPORT_FILE[crop]])


@pytest.mark.parametrize('crop', CROPS)
def test_the_63c2a3f_defect_model_status_is_active(gap, crop):
    """The regression. Without the legacy-equivalence rule this returned
    'Model Unavailable' for a model that was deployed and predicting."""
    assert mlops.model_status(crop) == 'Active'


def test_a_genuinely_missing_file_is_still_missing(gap):
    """Equivalence must not hide a real absence: a per-crop forest has no
    legacy equivalent."""
    os.remove(os.path.join(gap.models, 'mango_pest_rf.pkl'))
    assert 'mango_pest_rf.pkl' in model_removal.missing_required('mango')
    assert mlops.model_status('mango') == model_removal.STATUS_UNAVAILABLE


def test_an_empty_legacy_file_does_not_count(gap):
    open(os.path.join(gap.models, P.LEGACY_CROP_FEATURE_COLS_FILE), 'wb').close()
    assert P.CROP_FEATURE_COLS_FILE['mango'] in \
        model_removal.missing_required('mango')


def test_once_trained_on_its_own_the_crop_no_longer_leans_on_legacy(gap):
    deploy(gap, [P.CROP_FEATURE_COLS_FILE['mango'], P.CROP_REPORT_FILE['mango']])
    assert model_removal.served_by_legacy('mango') == []
    assert model_removal.served_by_legacy('eggplant') != []


# ── 2. removal ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize('crop', CROPS)
def test_removal_is_refused_during_the_gap(gap, crop):
    before = sorted(os.listdir(gap.models))
    rows_before = gap.conn.execute('SELECT COUNT(*) FROM model_versions').fetchone()[0]

    ok, message, info = model_removal.remove(crop, 'pytest')

    assert ok is False and info is None
    assert 'Train %s first' % crop.title() in message
    assert 'crops_vLEGACY' in message
    assert 'Nothing was changed' in message
    assert sorted(os.listdir(gap.models)) == before, 'a file was touched'
    assert gap.conn.execute(
        'SELECT COUNT(*) FROM model_versions').fetchone()[0] == rows_before, \
        'a snapshot row was written for a refused removal'
    assert not [d for d in os.listdir(gap.versions) if 'preremoval' in d], \
        'a snapshot archive was fabricated from shared legacy files'


def test_the_legacy_track_can_never_be_removed(gap):
    ok, message, _ = model_removal.remove('crops', 'pytest')
    assert ok is False
    assert 'legacy' in message.lower()
    files = sorted(n for n in os.listdir(gap.models)
                   if os.path.isfile(os.path.join(gap.models, n)))
    assert files == sorted(GAP_FILES)


def test_the_legacy_route_is_refused(gap, admin_client):
    """The URL is reachable (the label still names history rows), so the refusal
    has to hold at the engine, not just by hiding the button. Runs against the
    SANDBOX models/ -- a regression here must not be able to delete real files."""
    before = sorted(os.listdir(gap.models))
    resp = admin_client.post('/admin/ml/crops/remove', data={
        'csrf_token': admin_client.csrf,
        'confirmed': 'yes'})
    assert resp.status_code in (302, 303)
    assert sorted(os.listdir(gap.models)) == before
    assert active_labels(gap) == {'crops': 'crops_vLEGACY'}


def test_removal_proceeds_once_the_crop_has_its_own_files(gap):
    deploy(gap, [P.CROP_FEATURE_COLS_FILE['mango'], P.CROP_REPORT_FILE['mango']],
           'mango_vOWN')
    add_row(gap, 'mango', 'mango_vOWN', 1)

    ok, message, info = model_removal.remove('mango', 'pytest')

    assert ok, message
    # Only Mango's files went; Eggplant's and the shared legacy ones stay.
    left = set(os.listdir(gap.models))
    assert not [f for f in left if f.startswith('mango_')]
    assert {'eggplant_pest_rf.pkl', P.LEGACY_CROP_FEATURE_COLS_FILE,
            P.LEGACY_CROP_REPORT_FILE} <= left


def test_ui_tracks_exclude_the_legacy_track():
    assert model_removal.ui_tracks() == ['rice', 'mango', 'eggplant']


# ── 3. restore ────────────────────────────────────────────────────────────────

def test_legacy_restore_is_refused_once_a_crop_has_its_own_version(box):
    deploy(box, GAP_FILES)
    old = add_row(box, 'crops', 'crops_vOLD', 0,
                  archive_dir=archive(box, 'crops', 'crops_vOLD'))
    add_row(box, 'crops', 'crops_vLEGACY', 1)
    add_row(box, 'mango', 'mango_vOWN', 1)
    before = {n: open(os.path.join(box.models, n), 'rb').read()
              for n in os.listdir(box.models)
              if os.path.isfile(os.path.join(box.models, n))}

    ok, message = model_restore.restore(old, 'pytest')

    assert ok is False
    assert 'Mango already has an independently trained version' in message
    assert 'Nothing was changed' in message
    after = {n: open(os.path.join(box.models, n), 'rb').read()
             for n in os.listdir(box.models)
             if os.path.isfile(os.path.join(box.models, n))}
    assert after == before, 'deployed files were overwritten'
    assert active_labels(box) == {'crops': 'crops_vLEGACY', 'mango': 'mango_vOWN'}


def test_legacy_restore_is_still_allowed_during_the_gap(box):
    """Before either crop moves on, a legacy restore replaces like with like."""
    deploy(box, GAP_FILES)
    old = add_row(box, 'crops', 'crops_vOLD', 0,
                  archive_dir=archive(box, 'crops', 'crops_vOLD'))
    add_row(box, 'crops', 'crops_vLEGACY', 1)

    ok, message = model_restore.restore(old, 'pytest')

    assert ok, message
    assert active_labels(box) == {'crops': 'crops_vOLD'}


def test_restoring_a_per_crop_version_retires_the_legacy_pointer(box):
    """Same rule as training: the moment every crop the shared row covered has
    its own version, the shared row stops claiming to be deployed -- in the
    same transaction."""
    deploy(box, GAP_FILES)
    deploy(box, [P.CROP_FEATURE_COLS_FILE[c] for c in CROPS]
           + [P.CROP_REPORT_FILE[c] for c in CROPS])
    # Eggplant has moved on; Mango has no active version of its own, only an
    # archived one -- so the shared row is still (correctly) Mango's pointer.
    add_row(box, 'crops', 'crops_vLEGACY', 1)
    add_row(box, 'eggplant', 'eggplant_vOWN', 1)
    target = add_row(box, 'mango', 'mango_vOLD', 0,
                     archive_dir=archive(box, 'mango', 'mango_vOLD'))
    assert active_labels(box) == {'crops': 'crops_vLEGACY',
                                  'eggplant': 'eggplant_vOWN'}

    ok, message = model_restore.restore(target, 'pytest')

    assert ok, message
    assert active_labels(box) == {'mango': 'mango_vOLD',
                                  'eggplant': 'eggplant_vOWN'}


# ── 4. display surfaces declare a shared version as shared ────────────────────

@pytest.mark.parametrize('crop', CROPS)
def test_training_readiness_names_the_legacy_version(gap, crop):
    r = mlops.training_readiness()
    assert 'crops' not in r, 'the legacy track has no tile'
    assert r[crop]['legacy_version'] == 'crops_vLEGACY'
    assert r['rice']['legacy_version'] is None


def test_training_readiness_drops_the_note_once_the_crop_moves_on(gap):
    add_row(gap, 'mango', 'mango_vOWN', 1)
    r = mlops.training_readiness()
    assert r['mango']['legacy_version'] is None
    assert r['eggplant']['legacy_version'] == 'crops_vLEGACY'


@pytest.mark.parametrize('crop', CROPS)
def test_the_predict_card_labels_the_version_as_shared(gap, crop):
    from app import model_metadata
    details = model_metadata.build_prediction_details(
        {'crop_type': crop.title(), 'model_backend': 'rf', 'is_ml': True})
    assert details['model_version'] == 'crops_vLEGACY'
    assert details['model_version_kind'] == 'legacy_shared'


def test_model_understanding_history_includes_legacy_rows_flagged(gap):
    from app import model_analysis as ma
    add_row(gap, 'mango', 'mango_vOWN', 1)
    rows = {v['version_label']: v['shared'] for v in ma._versions_for('mango')}
    assert rows == {'mango_vOWN': False, 'crops_vLEGACY': True}
    assert {v['version_label'] for v in ma._versions_for('rice')} == set()


def test_training_labels_are_read_from_the_task_catalog():
    """_train_events pairs audit rows on the exact action string; restating it
    would let the two drift and orphan every new run."""
    from app import model_analysis as ma
    for crop in CROPS:
        assert ma._TRAIN_ACTION[crop] == mlops.TASKS['train_%s' % crop]['label']


@pytest.mark.parametrize('crop', CROPS)
def test_pre_split_runs_appear_in_both_crops_histories(crop):
    from app import model_analysis as ma
    labels = ma._train_action_labels(crop)
    assert labels[0] == mlops.TASKS['train_%s' % crop]['label']
    assert 'Train Mango & Eggplant Models (Random Forest)' in labels


def test_public_pages_see_only_live_tracks():
    from app import routes
    assert set(routes._model_removal_states()) <= {'rice', 'mango', 'eggplant'}


def test_system_health_never_reports_the_legacy_track():
    from app import system_health as sh
    assert sh.LIVE_TRACKS == ('rice', 'mango', 'eggplant')


# ── 5. the pages ──────────────────────────────────────────────────────────────

def test_each_crop_has_its_own_card_and_no_shared_track(admin_client):
    # The ML Management training tiles were removed when that page was folded
    # into Dataset Management: each crop's pipeline starts from its own dataset
    # card (import, restore, Retrain now). The legacy shared track stays gone.
    html = admin_client.get('/admin/datasets').get_data(as_text=True)
    for key in ('rice', 'mango', 'eggplant'):
        assert 'data-ds-row="%s"' % key in html and 'data-ov-row="%s"' % key in html
    assert '/admin/ml/run/train_crops' not in html
    assert 'data-readiness-track="crops"' not in html
    assert 'Remove crop models (Mango &amp; Eggplant)' not in html


def test_the_dashboard_renders(admin_client):
    assert admin_client.get('/').status_code == 200


# ── 6. inference ──────────────────────────────────────────────────────────────

@pytest.fixture
def inference_box(tmp_path, monkeypatch):
    import sys
    sys.path.insert(0, os.path.join(REPO_ROOT, 'src'))
    import predict_crops as pc
    monkeypatch.setattr(pc, 'MODELS_DIR', str(tmp_path))
    monkeypatch.setattr(pc, '_CACHE', {})
    return pc, tmp_path


@pytest.mark.parametrize('crop', CROPS)
def test_inference_falls_back_to_the_legacy_contract_in_the_gap(inference_box, crop):
    pc, d = inference_box
    joblib.dump(pc.CROP_FEATURE_COLS, str(d / P.LEGACY_CROP_FEATURE_COLS_FILE))
    assert pc._resolve_artifact(P.CROP_FEATURE_COLS_FILE[crop]) == \
        P.LEGACY_CROP_FEATURE_COLS_FILE
    assert pc._feature_cols(crop) == pc.CROP_FEATURE_COLS


@pytest.mark.parametrize('crop', CROPS)
def test_inference_prefers_the_crops_own_contract(inference_box, crop):
    pc, d = inference_box
    joblib.dump(['WRONG'], str(d / P.LEGACY_CROP_FEATURE_COLS_FILE))
    joblib.dump(pc.CROP_FEATURE_COLS, str(d / P.CROP_FEATURE_COLS_FILE[crop]))
    assert pc._resolve_artifact(P.CROP_FEATURE_COLS_FILE[crop]) == \
        P.CROP_FEATURE_COLS_FILE[crop]
    assert pc._feature_cols(crop) == pc.CROP_FEATURE_COLS


def test_inference_names_the_crops_own_file_when_nothing_exists(inference_box):
    pc, _ = inference_box
    with pytest.raises(FileNotFoundError, match='mango_feature_cols.pkl'):
        pc._feature_cols('mango')


def test_inference_and_status_share_one_equivalence_map():
    """"Is Mango deployed?" and "can Mango be loaded?" must never disagree, so
    both resolve through src.paths.LEGACY_ARTIFACT_OF."""
    import sys
    sys.path.insert(0, os.path.join(REPO_ROOT, 'src'))
    import predict_crops as pc
    assert pc._paths.LEGACY_ARTIFACT_OF == P.LEGACY_ARTIFACT_OF
    assert model_removal.P.LEGACY_ARTIFACT_OF is P.LEGACY_ARTIFACT_OF
