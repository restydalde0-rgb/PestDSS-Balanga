"""Phase 3, Stage 2: training stages a candidate; a human approves it.

WHAT CHANGED, AND WHAT THESE TESTS PIN
--------------------------------------
Training used to deploy. A successful run overwrote models/ and flipped
model_versions.active in the same breath, so the classifier serving public
predictions changed before anyone had seen a metric.

Now:
  * the five artifact-writing scripts resolve their output directory through
    src/paths.models_out(), which the training subprocess redirects with
    PESTDSS_MODELS_OUT -- so a run writes into its own candidate directory and
    opens nothing in models/ for writing;
  * build_training_ranges stages only the candidate crop's block, and REFUSES
    to write a one-crop document over the deployed three-crop one;
  * a finished run is registered with active = 0 and status = 'candidate';
  * approval goes through model_restore's verified deployment path, writing the
    review in the same transaction as the active pointer;
  * reject and delete are the other two decisions.

SAFETY
------
Every models/ tree, every database and every dataset path in this module is a
sandbox under tmp_path or a _pytest_* directory inside the repo. Nothing here
trains a model, runs the pipeline, or touches a live file -- and it does not
rely on the features under test to keep it that way, which is the lesson of the
Stage 1 incident. tests/conftest.py hashes every live file before and after the
session as an independent check.
"""
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
import types

import joblib
import pytest

from app import mlops, model_restore, model_review
from app import forecast_ops as fops
from app import schema_migrations as sm
from src import paths as P

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CROPS = ('mango', 'eggplant')


# ══════════════════════════════════════════════════════ fixtures

@pytest.fixture(autouse=True)
def _nothing_here_can_reach_a_live_path(tmp_path, monkeypatch):
    """Three independent muzzles, applied to EVERY test in this module.

    WHY ALL THREE, AND WHY UNCONDITIONALLY
    A test that proves a guard works must not depend on that guard to stay
    safe. The first draft of this module had exactly that defect and it bit
    during the mutation checks: test_manual_training_cannot_opt_out_of_review
    called start_task() with no sandbox, so when the mutation disabled the
    "training always produces a candidate" refusal, start_task did what it is
    supposed to do and launched a REAL Eggplant training subprocess against the
    live data -- writing 16MB of artifacts into the live models/versions/ tree.
    (The deployed models survived only because the candidate redirect this very
    stage adds sent the output elsewhere; nothing about the TEST prevented it.)
    Same lesson as Stage 1, learned again: A TEST MUST NEVER RELY ON THE FEATURE
    IT IS TESTING TO PROTECT LIVE DATA.

    So, regardless of what any test does or what any mutation disables:

    1. PESTDSS_MODELS_OUT is cleared, so no value leaks in from the environment
       or out of one test into the next.
    2. paths.MODELS_DIR -- the "deployed" directory every write site falls back
       to -- points at tmp_path. A redirect that fails open therefore writes to
       a sandbox, not to models/.
    3. mlops cannot start a process at all. Tests that need to observe a launch
       replace this with their own recording stub (see _run_task); everything
       else gets a loud failure instead of a real training run.
    """
    monkeypatch.delenv(P.MODELS_OUT_ENV, raising=False)

    deployed = tmp_path / '_deployed_sandbox'
    deployed.mkdir(exist_ok=True)
    monkeypatch.setattr(P, 'MODELS_DIR', str(deployed))

    import subprocess as _sp

    def _refuse(*_a, **_k):
        raise AssertionError(
            'a test in this module tried to launch a real subprocess. Training '
            'is never run here: stub mlops.subprocess explicitly if the launch '
            'itself is what is under test.')

    monkeypatch.setattr(mlops, 'subprocess',
                        types.SimpleNamespace(Popen=_refuse,
                                              STDOUT=_sp.STDOUT,
                                              TimeoutExpired=_sp.TimeoutExpired))

    # Phase 4 Stage 3 extends this muzzle to the FORECAST subprocess too. The
    # classifier worker now chains a forecast on upload-triggered runs, so a
    # mutation of that chaining condition could launch a real forecast from any
    # test here that runs the worker thread. Same lesson as Phase 3's two
    # live-data incidents: a test must never rely on the logic under test.
    def _refuse_forecast(*_a, **_k):
        raise AssertionError(
            'a test in this module tried to launch a real FORECAST subprocess. '
            'Chaining is tested by observing the call, never by forecasting.')

    monkeypatch.setattr(fops, 'subprocess',
                        types.SimpleNamespace(Popen=_refuse_forecast,
                                              STDOUT=_sp.STDOUT,
                                              TimeoutExpired=_sp.TimeoutExpired))
    yield


def test_the_module_sandbox_actually_blocks_a_launch(box):
    """The muzzle above is load-bearing, so it is checked rather than trusted."""
    with pytest.raises(AssertionError, match='real subprocess'):
        mlops.subprocess.Popen(['echo', 'hi'])
    assert os.path.abspath(P.MODELS_DIR) != os.path.abspath(
        os.path.join(REPO_ROOT, 'models'))


@pytest.fixture
def box(tmp_path, monkeypatch):
    """A complete sandbox: models/, versions/, a registry database, no live paths."""
    root = tempfile.mkdtemp(prefix='_pytest_s2_', dir=REPO_ROOT)
    models = os.path.join(root, 'models')
    versions = os.path.join(models, 'versions')
    os.makedirs(versions)
    db = str(tmp_path / 'reg.db')
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    conn.execute(sm.model_versions_ddl())
    sm.add_review_columns(conn)
    conn.commit()
    for mod, attr, val in ((mlops, 'BASE_DIR', root),
                           (mlops, 'MODELS_DIR', models),
                           (mlops, 'VERSIONS_DIR', versions),
                           (mlops, 'ML_LOG_DIR', os.path.join(root, 'logs')),
                           (mlops, 'ML_RUN_BACKUP_DIR', os.path.join(root, 'bk')),
                           (mlops, 'DB_PATH', db),
                           (model_restore, 'DB_PATH', db),
                           (model_review, 'DB_PATH', db)):
        monkeypatch.setattr(mod, attr, val)
    monkeypatch.setattr(mlops, 'get_status', lambda: {'running': False})
    monkeypatch.setattr(mlops, '_current_dataset_fingerprints',
                        lambda t: {t: 'FP-%s' % t})
    monkeypatch.setattr(mlops, '_clear_prediction_caches', lambda: None)
    monkeypatch.setattr(mlops, 'log_action', lambda *a, **k: None)
    monkeypatch.setattr(model_restore, 'log_action', lambda *a, **k: None)
    monkeypatch.setattr(model_review, 'log_action', lambda *a, **k: None)

    # mlops._job is a MODULE GLOBAL, and the tests below deliberately drive runs
    # to failure. Left behind, _job['last_result'] makes model_status() report
    # "Training Failed" for that track in every later test file -- which is
    # exactly what happened: two tests in tests/test_per_crop_consumers.py
    # started failing only when the whole suite ran, never on their own.
    # Snapshotted and restored rather than reset, so a future key is covered
    # without anyone remembering to add it here.
    job_before = dict(mlops._job)
    try:
        yield types.SimpleNamespace(root=root, models=models,
                                    versions=versions, db=db, conn=conn)
    finally:
        deadline = time.time() + 15
        while mlops._job['running'] and time.time() < deadline:
            time.sleep(0.05)
        mlops._job.clear()
        mlops._job.update(job_before)
        conn.close()
        shutil.rmtree(root, ignore_errors=True)


def _artifact(path, name, marker):
    """A realistic-enough artifact: real JSON for reports, real pickles else."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if name.endswith('.json'):
        if name == 'evaluation_results.json':
            payload = {'pest_model': {'accuracy': 0.8, 'f1_score': 0.8,
                                      'cross_validation': {'mean_accuracy': 0.8}},
                       'severity_model': {'accuracy': 0.7, 'f1_score': 0.7,
                                          'cross_validation': {'mean_accuracy': 0.7}}}
        else:
            crop = name.split('_', 1)[0]
            payload = {'note': marker, crop: {
                'pest_model': {'accuracy': 0.9, 'f1_score': 0.9,
                               'cross_validation': {'mean_accuracy': 0.9}},
                'severity_model': {'accuracy': 0.6, 'f1_score': 0.6,
                                   'cross_validation': {'mean_accuracy': 0.6}}}}
        with io.open(path, 'w', encoding='utf-8') as f:
            json.dump(payload, f)
    else:
        joblib.dump({'name': name, 'marker': marker}, path)


def _envelope(path, crop_name, partial=True, extra=()):
    """A training-envelope document, partial (one crop) or complete."""
    ranges = {crop_name: {'n_rows': 10, 'features': {'temp': {'min': 20, 'max': 30,
                                                              'p01': 21, 'p99': 29}}}}
    for name in extra:
        ranges[name] = {'n_rows': 5, 'features': {'temp': {'min': 1, 'max': 2,
                                                           'p01': 1, 'p99': 2}}}
    payload = {'note': 'n', 'input_features': ['temp'], 'ranges': ranges}
    if partial:
        payload[mlops.RANGES_PARTIAL_KEY] = crop_name
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with io.open(path, 'w', encoding='utf-8') as f:
        json.dump(payload, f)


def make_candidate(box, track, marker='cand', complete=True, envelope=True):
    """Build a candidate package on disk exactly as a staged run would, and
    register it. Returns (version_id, label, candidate_dir)."""
    label = mlops.new_candidate_label(track)
    cand = mlops.candidate_dir(label)
    os.makedirs(cand, exist_ok=True)
    names = list(mlops.TRACK_FILES[track])
    if not complete:
        names = names[:-1]
    for n in names + list(mlops.COMPANION_FILES.get(track, [])):
        _artifact(os.path.join(cand, n), n, marker)
    if envelope:
        _envelope(os.path.join(cand, mlops.RANGES_FILE),
                  mlops.RANGES_CROP_NAME[track])
    mlops._register_candidate(track, label, cand, 'pytest',
                              {track: 'FP-%s' % track})
    vid = box.conn.execute(
        'SELECT id FROM model_versions WHERE version_label = ?',
        (label,)).fetchone()[0]
    return vid, label, cand


def deploy_version(box, track, label='%s_vOLD', marker='live', metrics=None):
    """An already-deployed (active) version, with its package in models/."""
    label = label % track if '%s' in label else label
    d = os.path.join(box.versions, label)
    os.makedirs(d, exist_ok=True)
    for n in mlops.TRACK_FILES[track] + list(mlops.COMPANION_FILES.get(track, [])):
        _artifact(os.path.join(d, n), n, marker)
        _artifact(os.path.join(box.models, n), n, marker)
    rel = os.path.relpath(d, box.root).replace(os.sep, '/')
    cur = box.conn.execute(
        'INSERT INTO model_versions (track, version_label, archive_dir, '
        'metrics_json, trained_by, active, dataset_fingerprint, status) '
        'VALUES (?, ?, ?, ?, ?, 1, ?, ?)',
        (track, label, rel, json.dumps(metrics or {}), 'pytest',
         json.dumps({track: 'FP-%s' % track}), 'approved'))
    box.conn.commit()
    return cur.lastrowid, label, d


def row(box, vid):
    return dict(box.conn.execute(
        'SELECT * FROM model_versions WHERE id = ?', (vid,)).fetchone())


def test_the_fixture_restores_the_global_job_slot(box):
    """mlops._job outlives a test. A failed run left in it makes model_status()
    report "Training Failed" for that track everywhere afterwards, which is how
    two unrelated test files started failing only in a full-suite run."""
    mlops._job['last_result'] = {'task': 'train_mango', 'status': 'Failed'}
    # The box fixture's teardown restores it; the assertion below runs in the
    # NEXT test, which is why this pair exists rather than one self-check.


def test_the_global_job_slot_was_actually_restored():
    assert (mlops._job.get('last_result') or {}).get('status') != 'Failed',         'the previous test leaked a failed run into the module-global job slot'


# ═══════════════════════════════════════ 1. the PESTDSS_MODELS_OUT redirect

def test_models_out_defaults_to_the_deployed_directory():
    assert os.path.abspath(P.models_out()) == os.path.abspath(P.MODELS_DIR)


def test_models_out_follows_the_environment(monkeypatch, tmp_path):
    monkeypatch.setenv(P.MODELS_OUT_ENV, str(tmp_path / 'cand'))
    assert P.models_out() == str(tmp_path / 'cand')


@pytest.mark.parametrize('blank', ['', '   '])
def test_a_blank_redirect_is_treated_as_unset(monkeypatch, blank):
    """An emptied variable must not scatter .pkl files into the CWD."""
    monkeypatch.setenv(P.MODELS_OUT_ENV, blank)
    assert os.path.abspath(P.models_out()) == os.path.abspath(P.MODELS_DIR)


def test_models_out_is_resolved_per_call_not_captured(monkeypatch, tmp_path):
    """Capturing it into a module constant would make the redirect depend on
    import order -- the whole reason every site calls a function."""
    first = P.models_out()
    monkeypatch.setenv(P.MODELS_OUT_ENV, str(tmp_path / 'later'))
    assert P.models_out() != first


@pytest.mark.parametrize('module_name', [
    'train_model', 'evaluate_model', 'train_crop_rf', 'feature_engineering',
])
def test_every_writer_module_resolves_through_models_out(module_name, monkeypatch,
                                                         tmp_path):
    """All four keep NO module-level models directory, and their helper follows
    the environment. A surviving constant is how this redirect would silently
    stop working for one script."""
    mod = __import__('src.%s' % module_name, fromlist=['_models_out'])
    assert not hasattr(mod, 'MODELS_DIR'), (
        '%s still has a module-level MODELS_DIR; a candidate run would write '
        'the deployed directory through it' % module_name)
    monkeypatch.setenv(P.MODELS_OUT_ENV, str(tmp_path / 'out'))
    assert mod._models_out() == str(tmp_path / 'out')


def test_feature_engineering_writes_label_artifacts_to_the_redirect(monkeypatch,
                                                                    tmp_path):
    """The label artifacts and the model fitted against them must move together
    or predictions are silently mislabelled."""
    from src import feature_engineering as fe
    out = tmp_path / 'cand'
    monkeypatch.setenv(P.MODELS_OUT_ENV, str(out))
    fe.save_label_artifacts({'BPH': 0, 'Tungro': 1}, ['BPH', 'Tungro'])
    fe.save_severity_audit({'method': 't'})
    assert (out / 'pest_label_map.pkl').exists()
    assert (out / 'pest_categories.pkl').exists()
    assert (out / 'severity_thresholds.pkl').exists()


def test_build_training_ranges_stages_only_the_named_crop(monkeypatch, tmp_path):
    from src import build_training_ranges as btr
    out = tmp_path / 'cand'
    monkeypatch.setenv(P.MODELS_OUT_ENV, str(out))
    # Only Mango's table exists, and only Mango is asked for.
    payload = btr.run('mango')
    assert payload[btr.PARTIAL_KEY] == 'Mango'
    assert set(payload['ranges']) <= {'Mango'}
    written = json.load(io.open(out / 'training_ranges.json', encoding='utf-8'))
    assert written[btr.PARTIAL_KEY] == 'Mango'
    assert 'Rice' not in written['ranges'] and 'Eggplant' not in written['ranges']


def test_a_partial_envelope_is_refused_over_the_deployed_document(monkeypatch,
                                                                  tmp_path):
    """THE GUARD. training_ranges.json covers all three crops and ood_check
    degrades SILENTLY when a block is missing, so writing a one-crop document
    to the deployed file would quietly delete two crops' reliability warnings.

    SANDBOXED, and that is not incidental. The condition being tested is
    "models_out() resolves to the deployed directory", so the obvious way to
    write this test is to let it run against the real one -- which means that
    if the guard is broken (or a mutation check disables it, which is what
    mutation checks are for) the test itself destroys the live envelope. That
    is precisely what happened in Stage 1. So MODELS_DIR is redirected to a
    sandbox for the duration, the guard's own comparison is satisfied against
    that sandbox, and a broken guard can only ever damage tmp_path.
    """
    from src import build_training_ranges as btr
    fake_models = tmp_path / 'deployed'
    fake_models.mkdir()
    live = fake_models / 'training_ranges.json'
    _envelope(str(live), 'Mango', partial=False, extra=('Rice', 'Eggplant'))
    before = live.read_bytes()
    monkeypatch.setattr(P, 'MODELS_DIR', str(fake_models))

    # No redirect set, so models_out() resolves to the (sandboxed) deployed
    # directory -- exactly the combination the guard must refuse.
    assert os.path.abspath(P.models_out()) == os.path.abspath(str(fake_models))
    with pytest.raises(ValueError, match='refusing'):
        btr.run('mango')

    assert live.read_bytes() == before, \
        'the refused partial write touched the deployed document'


def test_a_complete_envelope_is_still_allowed_over_the_deployed_document(
        monkeypatch, tmp_path):
    """The guard is about PARTIAL documents only -- run() with no crop is what
    the command-line pipeline calls and must keep working."""
    from src import build_training_ranges as btr
    monkeypatch.setenv(P.MODELS_OUT_ENV, str(tmp_path / 'out'))
    payload = btr.run()
    assert btr.PARTIAL_KEY not in payload


def test_the_dispatcher_passes_the_crop_only_when_redirected(monkeypatch, tmp_path):
    """A hand-run from the CLI has no redirect and must rebuild the WHOLE
    document; a candidate run stages one crop."""
    sys.path.insert(0, os.path.join(REPO_ROOT, 'scripts'))
    sys.path.insert(0, os.path.join(REPO_ROOT, 'src'))
    import run_admin_task as rat
    seen = []
    fake = types.SimpleNamespace(run=lambda crop=None: seen.append(crop))
    monkeypatch.setitem(sys.modules, 'build_training_ranges', fake)

    rat._refresh_training_ranges('mango')           # no redirect set
    monkeypatch.setenv(P.MODELS_OUT_ENV, str(tmp_path / 'cand'))
    rat._refresh_training_ranges('mango')           # staged

    assert seen == [None, 'mango']


# ═══════════════════════════════════════ 2-3. staging, and no auto-activation

def test_manual_training_cannot_opt_out_of_review(box):
    """THE GUARD. No path deploys a model without approval, so candidate=False
    on a training task is refused rather than quietly honoured.

    Takes `box` even though a refusal should touch nothing: if the guard is
    broken, start_task proceeds, and _launch creates a candidate directory and
    a log BEFORE it ever reaches the subprocess. Those have to land in the
    sandbox. This is the test that caused the incident described on the
    autouse fixture above, and this argument is the fix.
    """
    for task in sorted(mlops.STAGED_TASKS):
        ok, msg = mlops.start_task(task, 'pytest', candidate=False)
        assert ok is False
        assert 'candidate' in msg.lower() and 'approval' in msg.lower()
    # A refusal claims nothing: no job slot, no directory, no log.
    assert mlops._job['running'] is False
    assert not os.listdir(box.versions)


def test_every_training_task_stages_and_no_other_does():
    assert mlops.STAGED_TASKS == {'train_rice', 'train_mango', 'train_eggplant'}
    for task in mlops.STAGED_TASKS:
        assert mlops.TASKS[task]['train_track']
        assert task not in mlops.TASK_OUTPUTS, (
            'a staged task overwrites no deployed file, so it has nothing to '
            'back up')
        assert task not in mlops.TASK_VERIFY


def test_a_registered_candidate_is_not_deployed(box):
    vid, label, cand = make_candidate(box, 'mango')
    r = row(box, vid)
    assert r['status'] == 'candidate'
    assert r['active'] == 0
    assert mlops.active_versions().get('mango') is None, \
        'registering a candidate activated it'
    # The archive IS the training output -- nothing was copied out of models/.
    assert os.path.isdir(cand)
    assert not os.listdir(box.models) or 'versions' in os.listdir(box.models)


def test_registering_a_candidate_records_the_fingerprint_it_was_given(box):
    """Captured when the run STARTED. Recording it at the end would date it to
    a moment after the lock is released, so an import landing in between would
    be stamped onto a model trained from the previous file."""
    label = mlops.new_candidate_label('mango')
    cand = mlops.candidate_dir(label)
    os.makedirs(cand)
    mlops._register_candidate('mango', label, cand, 'pytest',
                              {'mango': 'FP-AT-START'})
    vid = box.conn.execute('SELECT id FROM model_versions WHERE version_label = ?',
                           (label,)).fetchone()[0]
    assert json.loads(row(box, vid)['dataset_fingerprint']) == {
        'mango': 'FP-AT-START'}


def test_a_candidate_does_not_retire_the_legacy_shared_version(box):
    """_retire_legacy_if_superseded runs on ACTIVATION, not on registration: an
    unapproved candidate has superseded nothing."""
    box.conn.execute(
        'INSERT INTO model_versions (track, version_label, archive_dir, '
        "metrics_json, trained_by, active) VALUES ('crops', 'crops_v1', "
        "'models/versions/crops_v1', '{}', 'pytest', 1)")
    box.conn.commit()
    make_candidate(box, 'mango')
    make_candidate(box, 'eggplant')
    assert mlops.active_versions().get('crops') is not None, \
        'candidates retired the legacy version before anybody approved them'


# ── the subprocess environment ────────────────────────────────────────────────

class _RecordingPopen:
    """Captures the env a launch would hand the training subprocess."""

    def __init__(self, sink):
        self.sink = sink

    def __call__(self, *args, **kwargs):
        self.sink.append(kwargs.get('env') or {})
        return types.SimpleNamespace(wait=lambda timeout=None: 0)


def _run_task(box, monkeypatch, task):
    envs = []
    monkeypatch.setattr(mlops, 'subprocess',
                        types.SimpleNamespace(Popen=_RecordingPopen(envs),
                                              STDOUT=-2))
    monkeypatch.setattr(mlops.interpreter, 'resolve',
                        lambda: types.SimpleNamespace(path=sys.executable,
                                                      source='t'))
    ok, msg = mlops.start_task(task, 'pytest')
    deadline = time.time() + 15
    while mlops._job['running'] and time.time() < deadline:
        time.sleep(0.02)
    return ok, msg, envs


def test_a_staged_run_points_the_subprocess_at_its_candidate_directory(
        box, monkeypatch):
    ok, msg, envs = _run_task(box, monkeypatch, 'train_mango')
    assert ok, msg
    assert len(envs) == 1
    out = envs[0].get(P.MODELS_OUT_ENV)
    assert out, 'the training subprocess was not redirected'
    assert os.path.abspath(out).startswith(os.path.abspath(box.versions)), out
    assert os.path.abspath(out) != os.path.abspath(box.models)


def test_a_non_staged_run_has_the_redirect_removed(box, monkeypatch):
    """Inherited from the parent environment, a stale value would send a plain
    Evaluate's results into some previous candidate's directory."""
    monkeypatch.setenv(P.MODELS_OUT_ENV, os.path.join(box.versions, 'stale'))
    _artifact(os.path.join(box.models, 'test_split.pkl'), 'test_split.pkl', 'live')
    _artifact(os.path.join(box.models, 'evaluation_results.json'),
              'evaluation_results.json', 'live')
    ok, msg, envs = _run_task(box, monkeypatch, 'evaluate')
    assert ok, msg
    assert P.MODELS_OUT_ENV not in envs[0], \
        'a stale redirect survived into a non-staged run'


# ── verification of the staged package ────────────────────────────────────────

def test_verification_requires_the_full_required_artifact_set(box):
    """STRICTER THAN THE OLD MANIFEST, deliberately: the candidate directory IS
    the archive, and model_restore refuses an archive missing any required file,
    so a candidate that passed without one could never be approved."""
    label = mlops.new_candidate_label('eggplant')
    cand = mlops.candidate_dir(label)
    os.makedirs(cand)
    start = time.time() - 1
    # Everything except the pest forest, which train_crop_rf omits when the
    # table has a single pest class. The old TASK_VERIFY let this through.
    for n in mlops.TRACK_FILES['eggplant']:
        if n == 'eggplant_pest_rf.pkl':
            continue
        _artifact(os.path.join(cand, n), n, 'c')
    _envelope(os.path.join(cand, mlops.RANGES_FILE), 'Eggplant')

    ok, problem, _facts = mlops._verify_candidate('eggplant', cand, start)

    assert ok is False
    assert 'eggplant_pest_rf.pkl' in problem
    assert 'eggplant_pest_rf.pkl' in model_restore.required_files('eggplant')


def test_verification_accepts_a_complete_fresh_package(box):
    _vid, _label, cand = make_candidate(box, 'mango')
    ok, problem, facts = mlops._verify_candidate('mango', cand, time.time() - 5)
    assert ok, problem
    assert facts['Artifacts staged'] == len(mlops.TRACK_FILES['mango'])
    assert facts['Training envelope staged'] == 'Mango'


def test_verification_rejects_a_stale_file(box):
    _vid, _label, cand = make_candidate(box, 'mango')
    # start_ts far in the future: nothing was written by "this run".
    ok, problem, _ = mlops._verify_candidate('mango', cand, time.time() + 600)
    assert ok is False
    assert 'not written by this run' in problem


def test_verification_rejects_a_truncated_report(box):
    _vid, _label, cand = make_candidate(box, 'mango')
    with io.open(os.path.join(cand, 'mango_model_report.json'), 'w',
                 encoding='utf-8') as f:
        f.write('{"mango": ')
    ok, problem, _ = mlops._verify_candidate('mango', cand, time.time() - 5)
    assert ok is False
    assert 'not valid JSON' in problem


def test_verification_rejects_a_wrong_crop_envelope(box):
    """The block approval will merge. A Mango candidate carrying Eggplant's
    envelope would overwrite the wrong crop's reliability ranges."""
    _vid, _label, cand = make_candidate(box, 'mango', envelope=False)
    _envelope(os.path.join(cand, mlops.RANGES_FILE), 'Eggplant')
    ok, problem, _ = mlops._verify_candidate('mango', cand, time.time() - 5)
    assert ok is False
    assert 'Mango-only envelope' in problem or 'not a Mango' in problem


def test_verification_rejects_a_missing_envelope(box):
    _vid, _label, cand = make_candidate(box, 'mango', envelope=False)
    ok, problem, _ = mlops._verify_candidate('mango', cand, time.time() - 5)
    assert ok is False
    assert mlops.RANGES_FILE in problem


# ── a failed run leaves nothing behind ────────────────────────────────────────

def test_discard_candidate_removes_the_directory(box):
    _vid, _label, cand = make_candidate(box, 'mango')
    mlops._discard_candidate(cand)
    assert not os.path.exists(cand)


@pytest.mark.parametrize('bad', ['', None])
def test_discard_candidate_ignores_an_empty_path(box, bad):
    mlops._discard_candidate(bad)          # must not raise


def test_discard_candidate_refuses_outside_the_versions_tree(box):
    """THE GUARD on a recursive delete. Not a suspicion about today's caller --
    a guard against a future one."""
    outside = os.path.join(box.root, 'not_versions')
    os.makedirs(outside)
    open(os.path.join(outside, 'keep.txt'), 'w').close()

    mlops._discard_candidate(outside)
    mlops._discard_candidate(box.versions)      # the root itself, too

    assert os.path.isfile(os.path.join(outside, 'keep.txt'))
    assert os.path.isdir(box.versions)


def test_a_worker_crash_leaves_no_orphan_candidate_directory(box, monkeypatch):
    """An exception escaping the worker must not leave a package behind.

    An orphan directory has no version row pointing at it, so no page can see
    it and nothing can clean it up -- while on disk it is indistinguishable
    from a real archive.
    """
    class _Broken:
        def wait(self, timeout=None):
            raise RuntimeError('worker blew up')

    import subprocess as _sp
    monkeypatch.setattr(mlops, 'subprocess',
                        types.SimpleNamespace(Popen=lambda *a, **k: _Broken(),
                                              STDOUT=_sp.STDOUT,
                                              TimeoutExpired=_sp.TimeoutExpired))
    monkeypatch.setattr(mlops.interpreter, 'resolve',
                        lambda: types.SimpleNamespace(path=sys.executable,
                                                      source='t'))
    ok, msg = mlops.start_task('train_mango', 'pytest')
    assert ok, msg
    deadline = time.time() + 15
    while mlops._job['running'] and time.time() < deadline:
        time.sleep(0.02)

    assert mlops._job['last_result']['status'] == 'Failed'
    assert os.listdir(box.versions) == [],         'a crashed run left an orphan candidate directory'
    assert mlops.pending_candidates() == []


def test_a_failed_run_records_no_version_and_keeps_nothing(box, monkeypatch):
    """A non-zero exit: the package is thrown away, the registry is untouched,
    and models/ was never opened for writing in the first place."""
    import subprocess as _sp
    monkeypatch.setattr(
        mlops, 'subprocess',
        types.SimpleNamespace(
            Popen=lambda *a, **k: types.SimpleNamespace(
                wait=lambda timeout=None: 1),
            STDOUT=_sp.STDOUT, TimeoutExpired=_sp.TimeoutExpired))
    monkeypatch.setattr(mlops.interpreter, 'resolve',
                        lambda: types.SimpleNamespace(path=sys.executable,
                                                      source='t'))
    before = sorted(os.listdir(box.models))

    ok, msg = mlops.start_task('train_mango', 'pytest')
    assert ok, msg
    deadline = time.time() + 15
    while mlops._job['running'] and time.time() < deadline:
        time.sleep(0.02)

    assert mlops._job['last_result']['status'] == 'Failed'
    assert os.listdir(box.versions) == []
    assert box.conn.execute(
        'SELECT COUNT(*) FROM model_versions').fetchone()[0] == 0
    assert sorted(os.listdir(box.models)) == before


# ═══════════════════════════════════════ 4-6. approve, reject, delete

def test_a_candidate_is_offered_on_the_restore_path(box):
    """POLICY CHANGE (approval removed): a version left as a candidate -- its
    automatic activation failed, or it predates the change -- can only be put
    live from the version history now, so it is restorable there."""
    vid, label, _ = make_candidate(box, 'mango')
    r = [v for v in mlops.list_versions() if v['id'] == vid][0]
    assert r['restorable'] is True
    assert r['restore_blocked_reason'] is None
    assert r['is_candidate'] is True


def test_the_plain_restore_path_activates_a_candidate_and_records_who(box):
    """THE GUARD, at the engine: restoring a candidate deploys it AND writes the
    decision (approved, by whoever restored it) beside the active pointer --
    never a deployment with no record of the decision."""
    deploy_version(box, 'mango')
    vid, label, _ = make_candidate(box, 'mango', marker='new')

    ok, msg = model_restore.restore(vid, 'admin')

    assert ok is True, msg
    r = row(box, vid)
    assert r['active'] == 1
    assert r['status'] == 'approved'
    assert r['reviewed_by'] == 'admin'
    assert 'version history' in (r['review_note'] or '')


def test_the_plain_restore_path_activates_a_rejected_version_too(box):
    deploy_version(box, 'mango')
    vid, _label, _ = make_candidate(box, 'mango')
    model_review.reject(vid, 'admin', note='no')
    ok, msg = model_restore.restore(vid, 'admin')
    assert ok is True, msg
    assert row(box, vid)['status'] == 'approved'
    assert row(box, vid)['active'] == 1


def test_approve_deploys_and_records_the_review_together(box):
    old_id, old_label, _ = deploy_version(box, 'mango', marker='old')
    vid, label, cand = make_candidate(box, 'mango', marker='new')

    ok, msg = model_review.approve(vid, 'alice', note='looks good')

    assert ok, msg
    r = row(box, vid)
    assert r['active'] == 1
    assert r['status'] == 'approved'
    assert r['reviewed_by'] == 'alice'
    assert r['reviewed_at'], 'no review timestamp was written'
    assert r['review_note'] == 'looks good'
    assert row(box, old_id)['active'] == 0
    # The artifacts actually moved.
    deployed = joblib.load(os.path.join(box.models, 'mango_pest_rf.pkl'))
    assert deployed['marker'] == 'new'


def test_approval_leaves_no_half_state_when_the_deployment_fails(box):
    """The review and the active pointer commit together or not at all. A
    version deployed with no record of who approved it -- or approved but not
    deployed -- would be unreadable afterwards."""
    deploy_version(box, 'mango', marker='old')
    vid, _label, cand = make_candidate(box, 'mango', marker='new')
    # Break the package after registration, the way a disk fault would.
    os.remove(os.path.join(cand, 'mango_pest_rf.pkl'))

    ok, msg = model_review.approve(vid, 'alice', note='n')

    assert ok is False
    r = row(box, vid)
    assert r['status'] == 'candidate', 'a failed approval recorded a review'
    assert r['reviewed_by'] is None
    assert r['active'] == 0
    assert joblib.load(os.path.join(box.models,
                                    'mango_pest_rf.pkl'))['marker'] == 'old'


def test_approve_refuses_anything_that_is_not_a_candidate(box):
    active_id, _l, _d = deploy_version(box, 'mango')
    ok, msg = model_review.approve(active_id, 'alice')
    assert ok is False
    assert 'already the deployed' in msg


def test_approve_refuses_a_pre_review_version(box):
    """A NULL-status row was deployed by the run that made it. Approving it
    would claim a review of something that was never a proposal."""
    d = os.path.join(box.versions, 'mango_vLEGACY')
    os.makedirs(d)
    for n in mlops.TRACK_FILES['mango']:
        _artifact(os.path.join(d, n), n, 'legacy')
    cur = box.conn.execute(
        'INSERT INTO model_versions (track, version_label, archive_dir, '
        "metrics_json, trained_by, active) VALUES ('mango', 'mango_vLEGACY', ?, "
        "'{}', 'pytest', 0)",
        (os.path.relpath(d, box.root).replace(os.sep, '/'),))
    box.conn.commit()
    ok, msg = model_review.approve(cur.lastrowid, 'alice')
    assert ok is False
    assert 'Restore Version' in msg


# ── the training-envelope merge ───────────────────────────────────────────────

def test_approval_merges_only_its_own_crop_into_the_envelope(box):
    """One document, three crops. Approving Mango must leave Rice and Eggplant
    exactly as they were -- nobody reviewed those."""
    deploy_version(box, 'mango', marker='old')
    live = os.path.join(box.models, mlops.RANGES_FILE)
    _envelope(live, 'Mango', partial=False, extra=('Rice', 'Eggplant'))
    before = json.load(io.open(live, encoding='utf-8'))
    vid, _label, cand = make_candidate(box, 'mango', marker='new', envelope=False)
    _envelope(os.path.join(cand, mlops.RANGES_FILE), 'Mango')

    ok, msg = model_review.approve(vid, 'alice')

    assert ok, msg
    after = json.load(io.open(live, encoding='utf-8'))
    assert after['ranges']['Rice'] == before['ranges']['Rice']
    assert after['ranges']['Eggplant'] == before['ranges']['Eggplant']
    assert after['ranges']['Mango']['n_rows'] == 10
    assert mlops.RANGES_PARTIAL_KEY not in after, \
        'the partial marker leaked into the deployed document'


def test_a_mismatched_envelope_is_reported_and_not_applied(box):
    deploy_version(box, 'mango', marker='old')
    live = os.path.join(box.models, mlops.RANGES_FILE)
    _envelope(live, 'Mango', partial=False, extra=('Rice', 'Eggplant'))
    before = io.open(live, 'rb').read()
    vid, _label, cand = make_candidate(box, 'mango', envelope=False)
    _envelope(os.path.join(cand, mlops.RANGES_FILE), 'Eggplant')

    ok, msg = model_review.approve(vid, 'alice')

    assert ok, 'an envelope problem must not undo the activation'
    assert 'Eggplant' in msg and 'not applied' in msg
    assert io.open(live, 'rb').read() == before


def test_an_archive_without_an_envelope_merges_nothing_and_says_nothing(box):
    """Every version archived before Stage 2 is in this state, and restoring
    one has always left the envelope alone."""
    old_id, old_label, old_dir = deploy_version(box, 'mango', marker='old')
    new_id, _l, _d = deploy_version(box, 'mango', label='mango_vNEW',
                                    marker='new')
    box.conn.execute('UPDATE model_versions SET active = 0 WHERE id = ?',
                     (old_id,))
    box.conn.commit()
    live = os.path.join(box.models, mlops.RANGES_FILE)
    _envelope(live, 'Mango', partial=False, extra=('Rice',))
    before = io.open(live, 'rb').read()

    ok, msg = model_restore.restore(old_id, 'admin')

    assert ok, msg
    assert io.open(live, 'rb').read() == before
    assert 'envelope' not in msg.lower()


# ── reject ────────────────────────────────────────────────────────────────────

def test_reject_records_the_decision_and_keeps_the_files(box):
    vid, label, cand = make_candidate(box, 'mango')
    staged = sorted(os.listdir(cand))

    ok, msg = model_review.reject(vid, 'bob', note='accuracy dropped')

    assert ok, msg
    r = row(box, vid)
    assert r['status'] == 'rejected'
    assert r['reviewed_by'] == 'bob'
    assert r['review_note'] == 'accuracy dropped'
    assert r['active'] == 0
    assert sorted(os.listdir(cand)) == staged, 'reject deleted the package'


def test_reject_refuses_the_deployed_version(box):
    active_id, _l, _d = deploy_version(box, 'mango')
    ok, msg = model_review.reject(active_id, 'bob')
    assert ok is False
    assert 'deployed classifier' in msg
    assert row(box, active_id)['active'] == 1


def test_a_rejected_candidate_can_still_be_approved(box):
    """Rejecting is a judgement, not a deletion -- changing your mind is the
    reason the files are kept."""
    deploy_version(box, 'mango', marker='old')
    vid, _label, _ = make_candidate(box, 'mango', marker='new')
    model_review.reject(vid, 'bob', note='hasty')

    ok, msg = model_review.approve(vid, 'alice', note='on reflection')

    assert ok, msg
    r = row(box, vid)
    assert r['status'] == 'approved' and r['active'] == 1
    assert r['reviewed_by'] == 'alice'


def test_a_rejected_candidate_leaves_the_review_queue(box):
    vid, _label, _ = make_candidate(box, 'mango')
    assert [c['id'] for c in mlops.pending_candidates()] == [vid]
    model_review.reject(vid, 'bob')
    assert mlops.pending_candidates() == []


# ── delete ────────────────────────────────────────────────────────────────────

def test_delete_refuses_the_active_version(box):
    """THE GUARD. The active version's archive is the only copy that can be put
    back after a bad restore; deleting it would strand the .pkl files in
    models/ with nothing to recover from."""
    active_id, _label, d = deploy_version(box, 'mango')

    ok, msg = model_review.delete(active_id, 'admin')

    assert ok is False
    assert 'cannot be deleted' in msg
    assert os.path.isdir(d)
    assert row(box, active_id)['active'] == 1


def test_delete_removes_the_archive_and_the_row(box):
    vid, label, cand = make_candidate(box, 'mango')

    ok, msg = model_review.delete(vid, 'admin')

    assert ok, msg
    assert not os.path.exists(cand)
    assert box.conn.execute('SELECT COUNT(*) FROM model_versions WHERE id = ?',
                            (vid,)).fetchone()[0] == 0


def test_delete_leaves_other_versions_alone(box):
    keep_id, _l, keep_dir = deploy_version(box, 'mango')
    vid, _label, cand = make_candidate(box, 'mango')

    model_review.delete(vid, 'admin')

    assert os.path.isdir(keep_dir)
    assert row(box, keep_id)['active'] == 1


def test_delete_refuses_an_archive_dir_outside_the_versions_tree(box):
    """A tampered archive_dir must not turn a delete into a recursive removal
    anywhere on disk. The row still goes; nothing on disk does."""
    outside = os.path.join(box.root, 'elsewhere')
    os.makedirs(outside)
    open(os.path.join(outside, 'precious.txt'), 'w').close()
    cur = box.conn.execute(
        'INSERT INTO model_versions (track, version_label, archive_dir, '
        "metrics_json, trained_by, active, status) VALUES ('mango', "
        "'mango_vEVIL', 'elsewhere', '{}', 'pytest', 0, 'candidate')")
    box.conn.commit()

    ok, _msg = model_review.delete(cur.lastrowid, 'admin')

    assert ok
    assert os.path.isfile(os.path.join(outside, 'precious.txt')), \
        'delete escaped the versions tree'


def test_deletable_matches_the_action(box):
    active_id, _l, _d = deploy_version(box, 'mango')
    cand_id, _l2, _d2 = make_candidate(box, 'mango')
    rows = {v['id']: v for v in mlops.list_versions()}
    assert rows[active_id]['deletable'] is False
    assert rows[cand_id]['deletable'] is True
    assert model_review.deletable(row(box, active_id)) is False
    assert model_review.deletable(row(box, cand_id)) is True


# ═══════════════════════════════════════ 7. the metrics comparison

def _metrics(acc, f1=None, cv=None):
    return {'mango': {'pest': {'accuracy': acc, 'f1': f1 if f1 is not None else acc,
                               'cv_mean': cv if cv is not None else acc}}}


def test_comparison_reports_an_improvement(box):
    deploy_version(box, 'mango', metrics=_metrics(0.70))
    vid, _l, _d = make_candidate(box, 'mango')
    box.conn.execute('UPDATE model_versions SET metrics_json = ? WHERE id = ?',
                     (json.dumps(_metrics(0.90)), vid))
    box.conn.commit()

    cmp = mlops.candidate_comparison(row(box, vid))

    acc = [r for r in cmp['rows'] if r['metric'] == 'Accuracy'][0]
    assert acc['candidate'] == 0.90 and acc['baseline'] == 0.70
    assert acc['delta'] == pytest.approx(0.20)
    assert acc['direction'] == 'up'


def test_comparison_reports_a_regression(box):
    deploy_version(box, 'mango', metrics=_metrics(0.90))
    vid, _l, _d = make_candidate(box, 'mango')
    box.conn.execute('UPDATE model_versions SET metrics_json = ? WHERE id = ?',
                     (json.dumps(_metrics(0.70)), vid))
    box.conn.commit()

    cmp = mlops.candidate_comparison(row(box, vid))

    acc = [r for r in cmp['rows'] if r['metric'] == 'Accuracy'][0]
    assert acc['direction'] == 'down'
    assert acc['delta'] < 0


def test_comparison_calls_a_tiny_move_no_change(box):
    """Held-out accuracy on a few-hundred-row crop table shifts in the third
    decimal between identical runs. Calling that an improvement would teach a
    reviewer to ignore the column."""
    deploy_version(box, 'mango', metrics=_metrics(0.9000))
    vid, _l, _d = make_candidate(box, 'mango')
    box.conn.execute('UPDATE model_versions SET metrics_json = ? WHERE id = ?',
                     (json.dumps(_metrics(0.9010)), vid))
    box.conn.commit()

    cmp = mlops.candidate_comparison(row(box, vid))

    assert all(r['direction'] == 'flat' for r in cmp['rows'])


def test_comparison_with_no_deployed_version_says_so(box):
    vid, _l, _d = make_candidate(box, 'mango')
    box.conn.execute('UPDATE model_versions SET metrics_json = ? WHERE id = ?',
                     (json.dumps(_metrics(0.9)), vid))
    box.conn.commit()

    cmp = mlops.candidate_comparison(row(box, vid))

    assert cmp['baseline_label'] is None
    assert all(r['direction'] == 'new' for r in cmp['rows'])
    assert all(r['baseline'] is None for r in cmp['rows'])


def test_comparison_names_a_legacy_baseline_as_legacy(box):
    """A crop still served by the shared pre-split version is being compared
    against that, and the reviewer has to be told."""
    box.conn.execute(
        'INSERT INTO model_versions (track, version_label, archive_dir, '
        "metrics_json, trained_by, active) VALUES ('crops', 'crops_v1', "
        "'models/versions/crops_v1', ?, 'pytest', 1)",
        (json.dumps(_metrics(0.5)),))
    box.conn.commit()
    vid, _l, _d = make_candidate(box, 'mango')
    box.conn.execute('UPDATE model_versions SET metrics_json = ? WHERE id = ?',
                     (json.dumps(_metrics(0.9)), vid))
    box.conn.commit()

    cmp = mlops.candidate_comparison(row(box, vid))

    assert cmp['baseline_is_legacy'] is True
    assert cmp['baseline_label'] == 'crops_v1'


# ═══════════════════════════════════════ readiness + the page

def test_readiness_reports_the_pending_candidate_without_changing_status(box,
                                                                         monkeypatch):
    """Two different facts. model_status describes the model serving
    predictions, which a candidate has not changed and must not appear to."""
    monkeypatch.setattr(mlops, 'model_status', lambda t: 'Active')
    vid, label, _ = make_candidate(box, 'mango')
    rd = mlops.training_readiness()['mango']
    assert rd['pending_candidate'] == label
    assert rd['pending_candidate_id'] == vid
    assert rd['model_status'] == 'Active'


def test_readiness_has_no_candidate_when_none_is_pending(box, monkeypatch):
    monkeypatch.setattr(mlops, 'model_status', lambda t: 'Active')
    rd = mlops.training_readiness()['mango']
    assert rd['pending_candidate'] is None
    assert rd['pending_count'] == 0


def test_an_unmigrated_database_does_not_break_the_page(box, monkeypatch):
    """A database without the review columns must not take down ML Management.

    pending_candidates() feeds training_readiness(), which feeds the whole page
    AND its one-second status poll. Before this was handled, a model_versions
    table that had not been through add_review_columns turned both into a 500.
    Reporting "nothing pending" hides nothing real -- such a table cannot HOLD a
    candidate, because the column the writer sets does not exist.
    """
    bare = str(box.root) + '/bare.db'
    conn = sqlite3.connect(bare)
    conn.execute(sm.model_versions_ddl())        # no add_review_columns
    conn.commit()
    conn.close()
    monkeypatch.setattr(mlops, 'DB_PATH', bare)

    assert mlops.pending_candidates() == []
    assert mlops.pending_candidates('mango') == []
    rd = mlops.training_readiness()              # must not raise
    assert rd['mango']['pending_candidate'] is None


def test_no_task_still_claims_training_replaces_the_deployed_model():
    """These strings are rendered on the tiles and in the run confirmation. They
    said "Replaces the production X models", which stopped being true the moment
    training started staging a candidate."""
    for task in mlops.STAGED_TASKS:
        spec = mlops.TASKS[task]
        blob = '%s %s' % (spec['description'], spec['warning'] or '')
        assert 'Replaces the production' not in blob
        assert 'candidate' in blob.lower()
        assert 'approv' in blob.lower()


def test_pending_candidates_can_be_scoped_to_one_track(box):
    m_id, _l, _d = make_candidate(box, 'mango')
    e_id, _l2, _d2 = make_candidate(box, 'eggplant')
    assert [c['id'] for c in mlops.pending_candidates('mango')] == [m_id]
    assert [c['id'] for c in mlops.pending_candidates('eggplant')] == [e_id]
    assert {c['id'] for c in mlops.pending_candidates()} == {m_id, e_id}


# ═══════════════════════════════════════ 8. the page and the console

def test_the_model_section_renders_its_history_surfaces(admin_client):
    """ML Management moved into Dataset Management, without the approval step:
    restore and delete remain, approve and reject do not."""
    html = admin_client.get('/admin/datasets').get_data(as_text=True)
    assert 'restoreVersionModal' in html
    assert 'deleteVersionModal' in html
    assert 'deleteVersionConfirm' not in html        # no typing box any more
    form = html.split('id="deleteVersionForm"')[1].split('</form>')[0]
    assert 'name="confirmed" value="yes"' in form
    assert 'approveVersionModal' not in html
    assert 'rejectVersionModal' not in html


def test_a_pending_candidate_carries_everything_the_panel_renders(box):
    """The panel shows a dataset badge and the approve dialog warns when the
    data has moved on since the candidate was trained. Both read fields that
    pending_candidates() does not set -- they come from the shared annotator,
    and a candidate missing them renders a blank badge and a warning that can
    never fire."""
    deploy_version(box, 'mango')
    vid, label, _ = make_candidate(box, 'mango')

    annotated = model_restore.annotate_versions(
        [dict(c) for c in mlops.pending_candidates()])

    assert len(annotated) == 1
    cand = annotated[0]
    for key in ('dataset_state', 'dataset_state_label', 'review_status',
                'review_status_label', 'is_candidate', 'deletable',
                'restorable', 'restore_blocked_reason'):
        assert key in cand, key
    assert cand['dataset_state'] in ('current', 'changed', 'unverified')
    assert cand['review_status_label'] == 'Awaiting Approval'


def test_a_candidate_trained_on_stale_data_is_flagged_for_the_reviewer(box):
    """Approving a model trained on a dataset that has since changed is a
    legitimate decision, but it must never be presented as a match."""
    deploy_version(box, 'mango')
    vid, _label, _ = make_candidate(box, 'mango')
    box.conn.execute(
        'UPDATE model_versions SET dataset_fingerprint = ? WHERE id = ?',
        (json.dumps({'mango': 'FP-FROM-AN-OLDER-TABLE'}), vid))
    box.conn.commit()

    cand = model_restore.annotate_versions([row(box, vid)])[0]

    assert cand['dataset_state'] == 'changed'
    assert 'Retraining Recommended' in cand['dataset_state_label']


def test_the_page_says_training_goes_live_automatically(admin_client):
    """POLICY CHANGE: the approval step was removed, so the page now says what
    happens -- a finished run goes live on its own."""
    html = admin_client.get('/admin/datasets').get_data(as_text=True)
    assert 'There is no second step' not in html
    assert 'goes live automatically' in html or 'go live on their own' in html


def test_the_console_marks_a_training_run_as_live():
    """POLICY CHANGE: a training run activates its own result, so the console
    ends by saying the new model is live -- and no longer mentions review."""
    js = io.open(os.path.join(REPO_ROOT, 'static', 'js', 'admin_ml.js'),
                 encoding='utf-8').read()
    assert 'New model is live' in js
    assert 'Trained successfully. The new model is now live.' in js
    assert 'Candidate ready for review' not in js
    assert 'awaiting your approval' not in js
    for task in ('train_rice', 'train_mango', 'train_eggplant'):
        assert task in js
    assert 'STAGED_TASKS' in js


def test_the_translation_dictionaries_do_not_repaint_the_old_claim():
    """static/js/main.js swaps innerHTML on every [data-i18n] element, using the
    English dictionary as the fallback for every language. So a stale string
    there OVERWRITES the corrected template copy at runtime -- the page would
    render "There is no second step" over the new text on load. Both the
    English and the Tagalog dictionaries have to move with the template.
    """
    js = io.open(os.path.join(REPO_ROOT, 'static', 'js', 'main.js'),
                 encoding='utf-8').read()
    assert 'There is no second step' not in js
    assert 'Walang pangalawang hakbang' not in js
    assert 'and archives a new version' not in js
    # And both languages actually say what happens instead (since approval
    # was removed: a new training run goes live automatically).
    assert 'goes live automatically' in js
    assert 'awtomatiko itong nagiging live' in js
    assert 'awaiting your approval' not in js
    assert 'kandidato' in js


def test_the_js_and_the_server_agree_on_the_status_badges():
    """Two renderers paint this table: the server on first load, admin_ml.js
    after a training run. A drifting badge map is how they start disagreeing."""
    from app import admin as admin_mod
    js = io.open(os.path.join(REPO_ROOT, 'static', 'js', 'admin_ml.js'),
                 encoding='utf-8').read()
    for status, css in admin_mod._STATUS_BADGE.items():
        assert css in js, 'admin_ml.js has no badge styling for %r' % status


def test_the_status_labels_cover_every_stored_status():
    for status in mlops.VERSION_STATUSES:
        assert status in model_restore.STATUS_LABELS
    assert None in model_restore.STATUS_LABELS, \
        'pre-review rows have a NULL status and must still render'


def test_the_module_sandbox_blocks_a_forecast_launch():
    """The forecast muzzle is load-bearing, so it is checked, not trusted."""
    with pytest.raises(AssertionError, match='real FORECAST'):
        fops.subprocess.Popen(['echo', 'hi'])
