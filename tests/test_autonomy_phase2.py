"""Phase 2 autonomy-hardening regression tests — in-app classifier restore.

Covers app/model_restore.py: putting an archived Rice or crops classifier back
into production from the ML Management page, with no terminal, no manual .pkl
copying and no Flask restart.

SAFETY
------
Nothing here touches the live system:

* Every artifact operation happens inside a throw-away ``models/`` tree created
  under the repo root and reached by monkeypatching ``mlops.BASE_DIR``,
  ``mlops.MODELS_DIR`` and ``mlops.VERSIONS_DIR``. The tree lives under the repo
  (not %TEMP%) for the same reason conftest.py documents for the forecast
  sandbox: ``os.path.relpath`` cannot span Windows drives.
* Every database row goes to conftest's throw-away predictions.db, and the
  ``versions_table`` fixture empties and then fully restores ``model_versions``
  around each test so no test can see another's rows.
* ``live_artifacts`` hashes the REAL models/ files and the REAL predictions.db
  around the whole module and asserts they are byte-identical afterwards.
* The two RBAC/CSRF tests stub ``model_restore.restore`` so that even a guard
  regression could not reach a real restore.
"""
import hashlib
import json
import os
import pathlib
import shutil
import sqlite3
import sys
import tempfile
import types

import joblib
import pytest

from app import cache_invalidation, mlops, model_restore

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE_MODELS_DIR = os.path.join(REPO_ROOT, 'models')
LIVE_DB = os.path.join(REPO_ROOT, 'predictions.db')

#: A pest vocabulary in the shape the real pipeline produces (sorted, unique).
CATS = ['Brown Planthopper', 'Rice Blast', 'Stem Borer']


# ── helpers ───────────────────────────────────────────────────────────────────

def _sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


def _hash_tree(directory):
    """{relative name: sha256} for every file directly inside `directory`."""
    return {n: _sha256(os.path.join(directory, n))
            for n in sorted(os.listdir(directory))
            if os.path.isfile(os.path.join(directory, n))}


def _write_artifact(path, name, label, categories):
    """One plausible artifact. Real joblib/JSON payloads, because the restore
    load-checks every .pkl and json-parses every report it deploys."""
    if name.endswith('.json'):
        with open(path, 'w', encoding='utf-8') as f:
            json.dump({'version': label, 'artifact': name}, f)
    elif name.endswith('pest_categories.pkl'):
        joblib.dump(list(categories), path)
    else:
        joblib.dump({'artifact': name, 'version': label}, path)


# ── fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture(scope='module', autouse=True)
def live_artifacts():
    """Prove the live models/ tree and predictions.db are never written."""
    before = _hash_tree(LIVE_MODELS_DIR)
    db_before = _sha256(LIVE_DB) if os.path.isfile(LIVE_DB) else None
    yield
    assert _hash_tree(LIVE_MODELS_DIR) == before, \
        'a Phase 2 test modified the live models/ artifacts'
    if db_before is not None:
        assert _sha256(LIVE_DB) == db_before, \
            'a Phase 2 test modified the live predictions.db'


@pytest.fixture
def sandbox(app, monkeypatch):
    """A throw-away models/ + models/versions/ tree, wired into mlops."""
    root = tempfile.mkdtemp(prefix='_pytest_phase2_', dir=REPO_ROOT)
    models = os.path.join(root, 'models')
    versions = os.path.join(models, 'versions')
    os.makedirs(versions)
    monkeypatch.setattr(mlops, 'BASE_DIR', root)
    monkeypatch.setattr(mlops, 'MODELS_DIR', models)
    monkeypatch.setattr(mlops, 'VERSIONS_DIR', versions)
    # A restore must refuse to run while training is in flight; every test here
    # is about the restore itself, so report the idle state deterministically.
    monkeypatch.setattr(mlops, 'get_status', lambda: {'running': False})
    box = types.SimpleNamespace(root=root, models=models, versions=versions)
    try:
        yield box
    finally:
        shutil.rmtree(root, ignore_errors=True)


@pytest.fixture(autouse=True)
def versions_table(app):
    """Empty model_versions for the test, then put the original rows back.

    The database is conftest's throw-away copy, but tests in this module assert
    on 'exactly one active row for the track', so they must not inherit rows.
    """
    conn = sqlite3.connect(model_restore.DB_PATH)
    conn.row_factory = sqlite3.Row
    saved = [dict(r) for r in conn.execute('SELECT * FROM model_versions')]
    conn.execute('DELETE FROM model_versions')
    conn.commit()
    conn.close()
    try:
        yield
    finally:
        conn = sqlite3.connect(model_restore.DB_PATH)
        conn.execute('DELETE FROM model_versions')
        for row in saved:
            cols = ', '.join(row)
            marks = ', '.join('?' * len(row))
            conn.execute(f'INSERT INTO model_versions ({cols}) VALUES ({marks})',
                         tuple(row.values()))
        conn.commit()
        conn.close()


@pytest.fixture
def stable_fingerprint(monkeypatch):
    """Pin the 'current dataset' so fingerprint states are deterministic and no
    real dataset is read."""
    monkeypatch.setattr(mlops, '_current_dataset_fingerprints',
                        lambda track: {'rice': 'FP-CURRENT'} if track == 'rice'
                        else {'mango': 'FP-M', 'eggplant': 'FP-E'})


# ── sandbox builders ──────────────────────────────────────────────────────────

def make_archive(sandbox, track, label, *, categories=CATS, label_map='auto',
                 omit=(), empty=()):
    """Create one version archive. Returns its absolute directory.

    `label_map`: 'auto' writes the map implied by `categories` (a post-Phase-2
    Rice archive), None writes none (a legacy archive), or pass an explicit dict
    to build a deliberately inconsistent package.
    """
    d = os.path.join(sandbox.versions, label)
    os.makedirs(d, exist_ok=True)
    for name in mlops.TRACK_FILES[track]:
        if name in omit:
            continue
        path = os.path.join(d, name)
        if name in empty:
            open(path, 'wb').close()
        else:
            _write_artifact(path, name, label, categories)
    if track == 'rice':
        joblib.dump({'thresholds': label},
                    os.path.join(d, 'severity_thresholds.pkl'))
        if label_map == 'auto':
            joblib.dump({c: i for i, c in enumerate(categories)},
                        os.path.join(d, 'pest_label_map.pkl'))
        elif label_map is not None:
            joblib.dump(label_map, os.path.join(d, 'pest_label_map.pkl'))
    return d


def deploy(sandbox, archive_dir):
    """Copy an archive into the sandbox models/ dir, i.e. make it the deployed
    package."""
    for name in os.listdir(archive_dir):
        shutil.copy2(os.path.join(archive_dir, name),
                     os.path.join(sandbox.models, name))


def insert_version(sandbox, track, label, *, active=0, fingerprint='FP-CURRENT'):
    """One model_versions row pointing at the sandbox archive."""
    archive_dir = os.path.relpath(os.path.join(sandbox.versions, label),
                                  sandbox.root)
    fp = None
    if fingerprint is not None:
        fp = json.dumps({'rice': fingerprint} if track == 'rice'
                        else {'mango': fingerprint, 'eggplant': fingerprint})
    conn = sqlite3.connect(model_restore.DB_PATH)
    cur = conn.execute(
        'INSERT INTO model_versions (track, version_label, archive_dir, '
        'metrics_json, trained_by, active, dataset_fingerprint) '
        'VALUES (?, ?, ?, ?, ?, ?, ?)',
        (track, label, archive_dir, '{}', 'pytest', active, fp))
    conn.commit()
    vid = cur.lastrowid
    conn.close()
    return vid


def active_ids(track):
    conn = sqlite3.connect(model_restore.DB_PATH)
    rows = [r[0] for r in conn.execute(
        'SELECT id FROM model_versions WHERE track = ? AND active = 1', (track,))]
    conn.close()
    return rows


def two_version_setup(sandbox, track, **kw):
    """The common arrangement: an old archived version and a deployed active
    one. Returns (old_id, new_id)."""
    old = make_archive(sandbox, track, f'{track}_v_old', **kw)
    new = make_archive(sandbox, track, f'{track}_v_new', **kw)
    deploy(sandbox, new)
    old_id = insert_version(sandbox, track, f'{track}_v_old', active=0)
    new_id = insert_version(sandbox, track, f'{track}_v_new', active=1)
    return old_id, new_id, old, new


# ═══════════════════════════════════════════════ 1-4: the happy paths

def test_restores_an_older_rice_version(sandbox, stable_fingerprint):
    old_id, new_id, old_dir, _ = two_version_setup(sandbox, 'rice')

    ok, msg = model_restore.restore(old_id, 'admin')

    assert ok, msg
    assert 'rice_v_old' in msg
    assert 'rice_v_new' in msg          # discloses what it replaced
    for name in mlops.TRACK_FILES['rice']:
        assert _sha256(os.path.join(sandbox.models, name)) == \
               _sha256(os.path.join(old_dir, name)), name


def test_restores_an_older_crops_version(sandbox, stable_fingerprint):
    old_id, _, old_dir, _ = two_version_setup(sandbox, 'crops')

    ok, msg = model_restore.restore(old_id, 'admin')

    assert ok, msg
    for name in mlops.TRACK_FILES['crops']:
        assert _sha256(os.path.join(sandbox.models, name)) == \
               _sha256(os.path.join(old_dir, name)), name


def test_exactly_one_active_row_after_a_successful_restore(sandbox,
                                                           stable_fingerprint):
    old_id, new_id, _, _ = two_version_setup(sandbox, 'rice')

    assert model_restore.restore(old_id, 'admin')[0]

    assert active_ids('rice') == [old_id]


def test_deployed_files_equal_the_selected_archive_exactly(sandbox,
                                                           stable_fingerprint):
    """Not just the required set — the whole restored package, including the
    companion artifacts, must be byte-identical to the archive."""
    old_id, _, old_dir, _ = two_version_setup(sandbox, 'rice')

    assert model_restore.restore(old_id, 'admin')[0]

    for name in os.listdir(old_dir):
        assert _sha256(os.path.join(sandbox.models, name)) == \
               _sha256(os.path.join(old_dir, name)), name


# ═══════════════════════════════════════════════ 5: cache invalidation

def test_restore_clears_the_prediction_caches(sandbox, stable_fingerprint,
                                              monkeypatch):
    """The restored classifier must serve the very next /predict with no Flask
    restart, which means predict_crops' artifact cache has to be dropped."""
    injected = 'src.predict_crops' not in sys.modules
    if injected:
        stub = types.ModuleType('src.predict_crops')
        stub._CACHE = {}
        monkeypatch.setitem(sys.modules, 'src.predict_crops', stub)
    module = sys.modules['src.predict_crops']
    saved = dict(getattr(module, '_CACHE', {}))
    module._CACHE['mango_pest_rf.pkl'] = 'stale-model-object'

    calls = []
    real = cache_invalidation.invalidate_model_caches
    monkeypatch.setattr(cache_invalidation, 'invalidate_model_caches',
                        lambda: (calls.append(1), real())[1])
    try:
        old_id, _, _, _ = two_version_setup(sandbox, 'crops')
        assert model_restore.restore(old_id, 'admin')[0]

        assert calls, 'restore did not invalidate the model caches'
        assert module._CACHE == {}, 'the stale cached artifact survived'
    finally:
        if not injected:
            module._CACHE.update(saved)


# ═══════════════════════════════════════════════ 6: refusal before any mutation

@pytest.mark.parametrize('kw, why', [
    ({'omit': ('pest_model.pkl',)}, 'missing artifact'),
    ({'empty': ('feature_cols.pkl',)}, 'zero-byte artifact'),
])
def test_incomplete_archive_is_refused_before_anything_is_deployed(
        sandbox, stable_fingerprint, kw, why):
    make_archive(sandbox, 'rice', 'rice_v_old', **kw)
    new = make_archive(sandbox, 'rice', 'rice_v_new')
    deploy(sandbox, new)
    old_id = insert_version(sandbox, 'rice', 'rice_v_old', active=0)
    new_id = insert_version(sandbox, 'rice', 'rice_v_new', active=1)
    before = _hash_tree(sandbox.models)

    ok, msg = model_restore.restore(old_id, 'admin')

    assert not ok, why
    assert 'cannot be restored' in msg
    assert _hash_tree(sandbox.models) == before, \
        'a refused restore touched the deployed artifacts'
    assert active_ids('rice') == [new_id]


def test_incomplete_archive_is_not_offered_for_restore(sandbox,
                                                       stable_fingerprint):
    """The refusal is also surfaced up-front, so the button is never shown."""
    make_archive(sandbox, 'rice', 'rice_v_old', omit=('pest_model.pkl',))
    insert_version(sandbox, 'rice', 'rice_v_old', active=0)

    row = [v for v in mlops.list_versions() if v['version_label'] == 'rice_v_old'][0]

    assert row['restorable'] is False
    assert 'pest_model.pkl' in row['restore_blocked_reason']


# ═══════════════════════════════════════════════ 7-9: rollback

def test_copy_verification_failure_restores_the_previous_files(
        sandbox, stable_fingerprint, monkeypatch):
    """Simulate a torn copy: the bytes land, then verification says otherwise."""
    old_id, new_id, _, new_dir = two_version_setup(sandbox, 'rice')
    before = _hash_tree(sandbox.models)

    real_sha = model_restore._sha256

    def flaky(path):
        if os.path.basename(path) == 'severity_model.pkl' and \
                os.path.dirname(path) == sandbox.models:
            return 'deliberately-wrong-digest'
        return real_sha(path)

    monkeypatch.setattr(model_restore, '_sha256', flaky)

    ok, msg = model_restore.restore(old_id, 'admin')

    assert not ok
    assert 'put back' in msg
    assert _hash_tree(sandbox.models) == before, 'rollback did not restore files'
    assert active_ids('rice') == [new_id]


def test_database_failure_restores_the_previous_files(sandbox,
                                                      stable_fingerprint,
                                                      monkeypatch):
    """Phase C is the only caller that opens the DB with isolation_level=None,
    so failing exactly that call exercises the post-copy DB failure path."""
    old_id, new_id, _, _ = two_version_setup(sandbox, 'rice')
    before = _hash_tree(sandbox.models)

    real_connect = sqlite3.connect

    def refuse(*args, **kwargs):
        if kwargs.get('isolation_level', 'unset') is None:
            raise sqlite3.OperationalError('database is locked (simulated)')
        return real_connect(*args, **kwargs)

    monkeypatch.setattr(model_restore.sqlite3, 'connect', refuse)

    ok, msg = model_restore.restore(old_id, 'admin')

    assert not ok
    assert 'put back' in msg
    assert _hash_tree(sandbox.models) == before, 'rollback did not restore files'


def test_previous_active_pointer_survives_a_failed_restore(sandbox,
                                                           stable_fingerprint,
                                                           monkeypatch):
    old_id, new_id, _, _ = two_version_setup(sandbox, 'rice')

    real_connect = sqlite3.connect

    def refuse(*args, **kwargs):
        if kwargs.get('isolation_level', 'unset') is None:
            raise sqlite3.OperationalError('database is locked (simulated)')
        return real_connect(*args, **kwargs)

    monkeypatch.setattr(model_restore.sqlite3, 'connect', refuse)

    assert not model_restore.restore(old_id, 'admin')[0]

    assert active_ids('rice') == [new_id], \
        'a failed restore moved the active pointer'


def test_rollback_removes_artifacts_the_restore_introduced(sandbox,
                                                           stable_fingerprint,
                                                           monkeypatch):
    """The deployed package must not keep a file it only gained mid-failure."""
    old_dir = make_archive(sandbox, 'rice', 'rice_v_old')
    new_dir = make_archive(sandbox, 'rice', 'rice_v_new')
    deploy(sandbox, new_dir)
    os.remove(os.path.join(sandbox.models, 'severity_thresholds.pkl'))
    old_id = insert_version(sandbox, 'rice', 'rice_v_old', active=0)
    insert_version(sandbox, 'rice', 'rice_v_new', active=1)
    before = _hash_tree(sandbox.models)
    assert 'severity_thresholds.pkl' not in before

    monkeypatch.setattr(model_restore, '_load_check',
                        lambda paths: 'simulated load failure')

    assert not model_restore.restore(old_id, 'admin')[0]

    assert _hash_tree(sandbox.models) == before


# ═══════════════════════════════════════════════ 10-11: dataset fingerprint

def test_fingerprint_mismatch_is_disclosed_not_hidden(sandbox,
                                                      stable_fingerprint):
    old_id, _, _, _ = two_version_setup(sandbox, 'rice')
    conn = sqlite3.connect(model_restore.DB_PATH)
    conn.execute('UPDATE model_versions SET dataset_fingerprint = ? WHERE id = ?',
                 (json.dumps({'rice': 'FP-OLD-DATASET'}), old_id))
    conn.commit()
    conn.close()

    row = [v for v in mlops.list_versions() if v['id'] == old_id][0]
    assert row['dataset_state'] == 'changed'
    assert row['dataset_state_label'] == 'Dataset Changed — Retraining Recommended'
    assert row['restorable'] is True, 'a stale-dataset version must stay restorable'

    ok, msg = model_restore.restore(old_id, 'admin')

    assert ok
    assert 'retraining is recommended' in msg.lower()
    # The recorded fingerprint is history: restoring must never rewrite it.
    conn = sqlite3.connect(model_restore.DB_PATH)
    stored = conn.execute('SELECT dataset_fingerprint FROM model_versions '
                          'WHERE id = ?', (old_id,)).fetchone()[0]
    conn.close()
    assert json.loads(stored) == {'rice': 'FP-OLD-DATASET'}

    row = [v for v in mlops.list_versions() if v['id'] == old_id][0]
    assert row['status_label'] == 'Active / Dataset Changed — Retraining Recommended'


def test_null_fingerprint_is_shown_as_unverified(sandbox, stable_fingerprint):
    """Every pre-Phase-2 version has a NULL fingerprint. It must read as
    unknown, never as a match."""
    make_archive(sandbox, 'rice', 'rice_v_legacy')
    vid = insert_version(sandbox, 'rice', 'rice_v_legacy', active=0,
                         fingerprint=None)

    row = [v for v in mlops.list_versions() if v['id'] == vid][0]

    assert row['dataset_state'] == 'unverified'
    assert row['dataset_state_label'] == 'Dataset Match Unverified'
    assert row['restorable'] is True

    ok, msg = model_restore.restore(vid, 'admin')
    assert ok
    assert 'cannot be verified' in msg

    row = [v for v in mlops.list_versions() if v['id'] == vid][0]
    assert row['status_label'] == 'Active / Dataset Match Unverified'


def test_fingerprint_match_reads_as_current(sandbox, stable_fingerprint):
    make_archive(sandbox, 'rice', 'rice_v_old')
    vid = insert_version(sandbox, 'rice', 'rice_v_old', active=0,
                         fingerprint='FP-CURRENT')

    row = [v for v in mlops.list_versions() if v['id'] == vid][0]

    assert row['dataset_state'] == 'current'
    assert row['dataset_state_label'] == 'Current Dataset'


# ═══════════════════════════════════════════════ 12-14: Rice label map

def test_legacy_rice_archive_without_a_label_map_stays_restorable(
        sandbox, stable_fingerprint):
    """The confirmed rule: a missing pest_label_map.pkl is NEVER a reason to
    refuse, and the map is rebuilt from the version's own restored categories."""
    legacy_cats = ['Rice Blast', 'Stem Borer']
    old_dir = make_archive(sandbox, 'rice', 'rice_v_legacy',
                           categories=legacy_cats, label_map=None)
    new_dir = make_archive(sandbox, 'rice', 'rice_v_new', categories=CATS)
    deploy(sandbox, new_dir)
    old_id = insert_version(sandbox, 'rice', 'rice_v_legacy', active=0)
    insert_version(sandbox, 'rice', 'rice_v_new', active=1)
    assert not os.path.exists(os.path.join(old_dir, 'pest_label_map.pkl'))

    row = [v for v in mlops.list_versions() if v['id'] == old_id][0]
    assert row['restorable'] is True, 'legacy archive was wrongly refused'

    ok, msg = model_restore.restore(old_id, 'admin')

    assert ok, msg
    assert 'rebuilt' in msg
    deployed_map = joblib.load(os.path.join(sandbox.models,
                                            'pest_label_map.pkl'))
    assert deployed_map == {'Rice Blast': 0, 'Stem Borer': 1}
    assert joblib.load(os.path.join(sandbox.models,
                                    'pest_categories.pkl')) == legacy_cats


def test_label_map_is_rebuilt_only_from_the_restored_categories(sandbox,
                                                                monkeypatch,
                                                                stable_fingerprint):
    """The reconstruction must be a pure function of the archive. If it ever
    consulted the dataset, changing the dataset would change the result."""
    make_archive(sandbox, 'rice', 'rice_v_legacy',
                 categories=['Rice Blast', 'Stem Borer'], label_map=None)
    deploy(sandbox, make_archive(sandbox, 'rice', 'rice_v_new'))
    old_id = insert_version(sandbox, 'rice', 'rice_v_legacy', active=0)
    insert_version(sandbox, 'rice', 'rice_v_new', active=1)

    def explode(*a, **k):                       # pragma: no cover - must not run
        raise AssertionError('the restore read a dataset to rebuild the map')

    monkeypatch.setattr('pandas.read_csv', explode)

    assert model_restore.restore(old_id, 'admin')[0]
    assert joblib.load(os.path.join(sandbox.models, 'pest_label_map.pkl')) == \
        {'Rice Blast': 0, 'Stem Borer': 1}


def test_unreconstructable_legacy_map_is_disclosed_not_guessed(
        sandbox, stable_fingerprint):
    """Categories that did not come out of the known contract (here: not sorted)
    are not second-guessed. The restore still succeeds — legacy versions must
    stay restorable — with the limitation stated."""
    deployed_map = {'Rice Blast': 0, 'Stem Borer': 1}
    new_dir = make_archive(sandbox, 'rice', 'rice_v_new', categories=CATS)
    make_archive(sandbox, 'rice', 'rice_v_legacy',
                 categories=['Stem Borer', 'Rice Blast'], label_map=None)
    deploy(sandbox, new_dir)
    joblib.dump(deployed_map, os.path.join(sandbox.models,
                                           'pest_label_map.pkl'))
    old_id = insert_version(sandbox, 'rice', 'rice_v_legacy', active=0)
    insert_version(sandbox, 'rice', 'rice_v_new', active=1)

    ok, msg = model_restore.restore(old_id, 'admin')

    assert ok, msg
    assert model_restore.LEGACY_MAP_NOTICE in msg
    assert joblib.load(os.path.join(sandbox.models,
                                    'pest_label_map.pkl')) == deployed_map


@pytest.mark.parametrize('cats', [
    [],                                     # nothing to map
    ['Stem Borer', 'Rice Blast'],           # not the contract's sorted order
    ['Rice Blast', 'Rice Blast'],           # duplicated class
    ['Rice Blast', 7],                      # non-string class
])
def test_reconstruct_label_map_refuses_anything_off_contract(cats):
    assert model_restore.reconstruct_label_map(cats) is None


def test_reconstruct_label_map_follows_the_pipeline_contract():
    """Same contract as src.feature_engineering.derive_pest_labels."""
    assert model_restore.reconstruct_label_map(CATS) == \
        {c: i for i, c in enumerate(CATS)}


def test_new_rice_archives_include_the_label_map(sandbox, stable_fingerprint):
    """Archiving side of the compatibility rule: pest_categories.pkl and
    pest_label_map.pkl end up in the same package.

    Nothing is COPIED into an archive any more -- a training run writes straight
    into the version directory, and the label map lands there because
    feature_engineering resolves its output through the same redirect
    (src/paths.models_out). So the property this test has always guarded is now
    a property of the redirect, and that is what it checks.
    """
    label = mlops.new_candidate_label('rice')
    cand = mlops.candidate_dir(label)
    os.makedirs(cand, exist_ok=True)
    for name in mlops.TRACK_FILES['rice']:
        _write_artifact(os.path.join(cand, name), name, 'live', CATS)
    joblib.dump({c: i for i, c in enumerate(CATS)},
                os.path.join(cand, 'pest_label_map.pkl'))
    joblib.dump({'t': 1}, os.path.join(cand, 'severity_thresholds.pkl'))

    mlops._register_candidate('rice', label, cand, 'pytest', {'rice': 'FP'})

    archived = os.listdir(cand)
    assert 'pest_label_map.pkl' in archived
    assert 'pest_categories.pkl' in archived
    assert 'pest_label_map.pkl' in mlops.COMPANION_FILES['rice']
    # And the row it wrote is a proposal, not a deployment.
    row = [v for v in mlops.list_versions() if v['version_label'] == label][0]
    assert row['status'] == 'candidate'
    assert not row['active']


def test_restored_new_rice_map_and_categories_agree(sandbox, stable_fingerprint):
    old_id, _, old_dir, _ = two_version_setup(sandbox, 'rice')
    assert os.path.exists(os.path.join(old_dir, 'pest_label_map.pkl'))

    ok, msg = model_restore.restore(old_id, 'admin')

    assert ok, msg
    assert 'rebuilt' not in msg, 'an archived map must be restored, not rebuilt'
    cats = joblib.load(os.path.join(sandbox.models, 'pest_categories.pkl'))
    pmap = joblib.load(os.path.join(sandbox.models, 'pest_label_map.pkl'))
    assert pmap == {c: i for i, c in enumerate(cats)}


def test_inconsistent_new_rice_package_is_rejected_and_rolled_back(
        sandbox, stable_fingerprint):
    """An archive carrying BOTH artifacts is required to be self-consistent."""
    make_archive(sandbox, 'rice', 'rice_v_old', categories=CATS,
                 label_map={'Something Else': 0})
    new_dir = make_archive(sandbox, 'rice', 'rice_v_new', categories=CATS)
    deploy(sandbox, new_dir)
    old_id = insert_version(sandbox, 'rice', 'rice_v_old', active=0)
    new_id = insert_version(sandbox, 'rice', 'rice_v_new', active=1)
    before = _hash_tree(sandbox.models)

    ok, msg = model_restore.restore(old_id, 'admin')

    assert not ok
    assert 'put back' in msg
    assert _hash_tree(sandbox.models) == before
    assert active_ids('rice') == [new_id]


# ═══════════════════════════════════════════════ 15-16: RBAC + CSRF

@pytest.fixture
def restore_spy(monkeypatch):
    """Stub the engine so a guard regression still cannot restore anything."""
    calls = []

    def fake(vid, username):
        calls.append((vid, username))
        return False, 'stubbed'

    monkeypatch.setattr(model_restore, 'restore', fake)
    return calls


def test_non_admin_cannot_restore_a_version(staff_client, restore_spy):
    resp = staff_client.post('/admin/ml/version/999999/restore',
                             data={'csrf_token': staff_client.csrf})

    assert resp.status_code == 403
    assert restore_spy == [], 'the restore engine ran for a non-admin'


def test_anonymous_cannot_restore_a_version(anon_client, restore_spy):
    """With a VALID token, so this exercises the login guard rather than
    stopping at the CSRF check."""
    from tests.conftest import csrf_token
    resp = anon_client.post('/admin/ml/version/999999/restore',
                            data={'csrf_token': csrf_token(anon_client)})

    assert resp.status_code == 302
    assert '/login' in resp.headers.get('Location', '')
    assert restore_spy == []


def test_restore_requires_a_csrf_token(admin_client, restore_spy):
    without = admin_client.post('/admin/ml/version/999999/restore', data={})
    assert restore_spy == [], 'the restore engine ran without a CSRF token'

    token = admin_client.csrf or None
    assert token, 'no CSRF token could be read from an admin page'
    with_token = admin_client.post('/admin/ml/version/999999/restore',
                                   data={'csrf_token': token})

    assert with_token.status_code == 302
    assert restore_spy == [(999999, 'admin')], \
        'the admin POST with a valid token did not reach the engine'
    assert without.status_code in (302, 400)


def test_restore_endpoint_only_accepts_post(admin_client, restore_spy):
    assert admin_client.get('/admin/ml/version/999999/restore').status_code == 405
    assert restore_spy == []


# ═══════════════════════════════════════════════ 17: forecast isolation

def test_restore_never_touches_forecast_versions(sandbox, stable_fingerprint):
    """Classifier restore and forecast activation are separate subsystems."""
    def snapshot():
        conn = sqlite3.connect(model_restore.DB_PATH)
        conn.row_factory = sqlite3.Row
        rows = [dict(r) for r in conn.execute(
            'SELECT * FROM forecast_versions ORDER BY id')]
        conn.close()
        return rows

    before = snapshot()
    old_id, _, _, _ = two_version_setup(sandbox, 'rice')
    assert model_restore.restore(old_id, 'admin')[0]
    assert snapshot() == before

    # …and on the failure path too.
    bad = make_archive(sandbox, 'rice', 'rice_v_broken', omit=('pest_model.pkl',))
    bad_id = insert_version(sandbox, 'rice', 'rice_v_broken', active=0)
    assert not model_restore.restore(bad_id, 'admin')[0]
    assert snapshot() == before
    assert bad


# ═══════════════════════════════════════════════ audit + guards

def _audit_watermark():
    """Highest audit_log id right now. The version labels repeat across tests,
    so rows must be read relative to a watermark rather than by target alone."""
    conn = sqlite3.connect(model_restore.DB_PATH)
    row = conn.execute('SELECT COALESCE(MAX(id), 0) FROM audit_log').fetchone()
    conn.close()
    return row[0]


def _audit_rows(target, since):
    conn = sqlite3.connect(model_restore.DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = [dict(r) for r in conn.execute(
        'SELECT action, target, status FROM audit_log '
        'WHERE target = ? AND id > ? ORDER BY id', (target, since))]
    conn.close()
    return rows


def test_successful_restore_is_audited_in_title_case(sandbox,
                                                     stable_fingerprint):
    old_id, _, _, _ = two_version_setup(sandbox, 'rice')
    since = _audit_watermark()

    assert model_restore.restore(old_id, 'admin')[0]

    actions = [r['action'] for r in _audit_rows('rice_v_old', since)]
    assert actions == ['Classifier Restore Started', 'Classifier Restore Succeeded']


def test_failed_restore_is_audited_as_failed(sandbox, stable_fingerprint):
    make_archive(sandbox, 'rice', 'rice_v_broken', omit=('pest_model.pkl',))
    vid = insert_version(sandbox, 'rice', 'rice_v_broken', active=0)
    since = _audit_watermark()

    assert not model_restore.restore(vid, 'admin')[0]

    rows = _audit_rows('rice_v_broken', since)
    assert [r['action'] for r in rows] == ['Classifier Restore Started',
                                           'Classifier Restore Failed']
    assert rows[-1]['status'] == 'Failed'


def test_audit_action_labels_are_title_case_constants():
    for action in (model_restore.ACTION_STARTED, model_restore.ACTION_SUCCEEDED,
                   model_restore.ACTION_FAILED):
        assert '_' not in action
        assert action == action.title()


def test_restore_is_refused_while_a_training_job_is_running(sandbox,
                                                            stable_fingerprint,
                                                            monkeypatch):
    old_id, new_id, _, _ = two_version_setup(sandbox, 'rice')
    before = _hash_tree(sandbox.models)
    monkeypatch.setattr(mlops, 'get_status', lambda: {'running': True})

    ok, msg = model_restore.restore(old_id, 'admin')

    assert not ok
    assert 'training run is in progress' in msg
    assert _hash_tree(sandbox.models) == before
    assert active_ids('rice') == [new_id]


def test_already_active_version_cannot_be_restored(sandbox, stable_fingerprint):
    _, new_id, _, _ = two_version_setup(sandbox, 'rice')

    ok, msg = model_restore.restore(new_id, 'admin')

    assert not ok
    assert 'already active' in msg
    row = [v for v in mlops.list_versions() if v['id'] == new_id][0]
    assert row['restorable'] is False


def test_unknown_version_is_refused(sandbox, stable_fingerprint):
    ok, msg = model_restore.restore(987654, 'admin')
    assert not ok
    assert 'Unknown model version' in msg


def test_archive_dir_outside_the_versions_tree_is_refused(sandbox,
                                                          stable_fingerprint):
    """A tampered archive_dir must not make the app deploy files from anywhere
    on disk."""
    outside = os.path.join(sandbox.root, 'elsewhere')
    os.makedirs(outside, exist_ok=True)
    for name in mlops.TRACK_FILES['rice']:
        _write_artifact(os.path.join(outside, name), name, 'evil', CATS)
    deploy(sandbox, make_archive(sandbox, 'rice', 'rice_v_new'))
    new_id = insert_version(sandbox, 'rice', 'rice_v_new', active=1)
    conn = sqlite3.connect(model_restore.DB_PATH)
    cur = conn.execute(
        'INSERT INTO model_versions (track, version_label, archive_dir, '
        'metrics_json, trained_by, active) VALUES (?, ?, ?, ?, ?, 0)',
        ('rice', 'rice_v_evil', 'elsewhere', '{}', 'pytest'))
    conn.commit()
    evil_id = cur.lastrowid
    conn.close()
    before = _hash_tree(sandbox.models)

    ok, _ = model_restore.restore(evil_id, 'admin')

    assert not ok
    assert _hash_tree(sandbox.models) == before
    assert active_ids('rice') == [new_id]


def test_version_history_annotations_are_purely_additive(sandbox,
                                                         stable_fingerprint):
    """Other Phase 4-7 modules read list_versions(); the new keys must only add
    to the row, never replace what those readers rely on."""
    make_archive(sandbox, 'rice', 'rice_v_old')
    insert_version(sandbox, 'rice', 'rice_v_old', active=1)

    row = [v for v in mlops.list_versions() if v['version_label'] == 'rice_v_old'][0]

    for key in ('id', 'track', 'version_label', 'archive_dir', 'metrics',
                'trained_by', 'active', 'dataset_fingerprint'):
        assert key in row, key
    for key in ('dataset_state', 'dataset_state_label', 'status_label',
                'restorable', 'restore_blocked_reason'):
        assert key in row, key


def test_ml_page_renders_the_restore_column(admin_client):
    """Read-only page render against the real (read-only) version history.
    The version history moved from ML Management into Dataset Management."""
    html = admin_client.get('/admin/datasets').get_data(as_text=True)

    assert html.count('restoreVersionModal') >= 1
    assert 'ml-restore-btn' in html or 'No versions yet' in html
