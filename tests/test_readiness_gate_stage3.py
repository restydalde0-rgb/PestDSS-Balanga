"""Phase 3, Stage 3: the readiness gate and the per-candidate EDA snapshot.

WHAT THIS STAGE ADDED
---------------------
  * app/training_readiness.py -- blocking checks that decide whether a crop may
    enter training at all, plus warnings recorded for whoever approves the
    candidate. Runs in the worker thread, after the lock is held and the
    fingerprint is recorded, before the subprocess starts.
  * An EDA snapshot taken while the lock is held and stored with the candidate,
    so the approval page profiles the rows the model was actually fitted on
    rather than the dataset as it stands today.
  * A blocked run: STATUS_BLOCKED (not 'Failed'), no candidate, the reasons
    named in the console and on the dataset card.

SAFETY -- WRITTEN IN FROM THE FIRST LINE, NOT ADDED AFTER
---------------------------------------------------------
Stage 1 and Stage 2 each shipped a test that reached live data, both times
because the test trusted the feature it was testing. Stage 2's cost a real
16MB Eggplant training run against the live tables when a mutation check
switched its guard off.

So this module is sandboxed before it asserts anything. The autouse fixture
below clears PESTDSS_MODELS_OUT, redirects paths.MODELS_DIR into tmp_path, and
replaces mlops.subprocess with one that REFUSES to start a process -- and those
apply to every test here regardless of what any mutation disables. Real dataset
rows are COPIED into the sandbox when a test wants realistic data; nothing reads
a live path for writing. tests/conftest.py hashes every live file around the
session as the independent check.
"""
import io
import json
import os
import shutil
import sqlite3
import subprocess as _sp
import sys
import tempfile
import time
import types

import pandas as pd
import pytest

from app import datasets as ds
from app import mlops, model_restore, model_review
from app import forecast_ops as fops
from app import schema_migrations as sm
from app import training_readiness as tr
from src import paths as P

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

TRACKS = ('rice', 'mango', 'eggplant')


# ══════════════════════════════════════════════════════ sandbox

@pytest.fixture(autouse=True)
def _nothing_here_can_reach_a_live_path(tmp_path, monkeypatch):
    """Applied to EVERY test in this module, before it can assert anything.

    See the module docstring: the previous two stages each learned the same
    lesson the expensive way. A test that proves a guard works must not depend
    on that guard to stay safe.
    """
    monkeypatch.delenv(P.MODELS_OUT_ENV, raising=False)
    deployed = tmp_path / '_deployed_sandbox'
    deployed.mkdir(exist_ok=True)
    monkeypatch.setattr(P, 'MODELS_DIR', str(deployed))

    def _refuse(*_a, **_k):
        raise AssertionError(
            'a test in this module tried to launch a real subprocess. The '
            'readiness gate is tested on frames, never by training anything.')

    monkeypatch.setattr(mlops, 'subprocess',
                        types.SimpleNamespace(Popen=_refuse, STDOUT=_sp.STDOUT,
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


def test_the_module_sandbox_blocks_a_launch_and_hides_live_models():
    """Load-bearing, so checked rather than trusted."""
    with pytest.raises(AssertionError, match='real subprocess'):
        mlops.subprocess.Popen(['echo', 'hi'])
    assert os.path.abspath(P.MODELS_DIR) != os.path.abspath(
        os.path.join(REPO_ROOT, 'models'))


@pytest.fixture
def box(tmp_path, monkeypatch):
    """models/, versions/, a registry database and a dataset state dir, all
    sandboxed; the real crop tables COPIED in so the gate sees real shapes."""
    root = tempfile.mkdtemp(prefix='_pytest_s3_', dir=REPO_ROOT)
    models = os.path.join(root, 'models')
    versions = os.path.join(models, 'versions')
    os.makedirs(versions)
    data = os.path.join(root, 'data')
    os.makedirs(data)

    for key, meta in ds.DATASETS.items():
        dest = os.path.join(data, os.path.basename(meta['path']))
        if os.path.exists(meta['path']):
            shutil.copy2(meta['path'], dest)
        monkeypatch.setitem(ds.DATASETS[key], 'path', dest)
    monkeypatch.setattr(ds, 'STATE_DIR', os.path.join(root, 'ds_state'))
    monkeypatch.setattr(ds, 'BACKUP_ROOT', os.path.join(root, 'ds_backups'))
    monkeypatch.setattr(ds, '_invalidate_caches', lambda: None)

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
    monkeypatch.setattr(mlops, '_clear_prediction_caches', lambda: None)
    monkeypatch.setattr(mlops, 'log_action', lambda *a, **k: None)

    job_before = dict(mlops._job)
    try:
        yield types.SimpleNamespace(root=root, models=models, data=data,
                                    versions=versions, db=db, conn=conn)
    finally:
        deadline = time.time() + 15
        while mlops._job['running'] and time.time() < deadline:
            time.sleep(0.05)
        mlops._job.clear()
        mlops._job.update(job_before)
        conn.close()
        shutil.rmtree(root, ignore_errors=True)


def frame(per_class, classes=('a', 'b', 'c'), sev=(0, 1, 2), coverage=0,
          real=0, months=12, years=3):
    """A synthetic training table with exactly the shape a test needs."""
    rows = []
    for c in classes:
        for j in range(per_class):
            rows.append({
                'Pest': c,
                'severity': sev[j % len(sev)],
                'Month': (j % months) + 1,
                'Year': 2020 + (j % years),
                'is_real': 0,
                'synthetic_reason': 'seasonal',
            })
    df = pd.DataFrame(rows)
    for i in range(min(coverage, len(df))):
        df.loc[i, 'synthetic_reason'] = tr.COVERAGE_REASON
    for i in range(min(real, len(df))):
        df.loc[i, 'is_real'] = 1
    return df


def real_frame(track):
    """The genuine table, read from the sandbox copy."""
    return pd.read_csv(ds.DATASETS[track]['path'])


# ═══════════════════════════════════════ 1. the gate passes real data

@pytest.mark.parametrize('track', TRACKS)
def test_every_real_crop_table_passes_the_gate(box, track):
    """A gate that fires on the data the project actually has is a gate nobody
    will keep. All three tables must clear it with room to spare."""
    report = tr.assess(track, real_frame(track))
    assert report['can_train'] is True, report['reason']
    assert report['status'] != tr.BLOCKED
    assert report['checks_passed'] == report['checks_total']


@pytest.mark.parametrize('track', TRACKS)
def test_the_real_tables_clear_the_row_backstop_by_a_wide_margin(box, track):
    """The backstop catches a truncated file, not a small real one."""
    n = len(real_frame(track))
    assert n > 5 * tr.MIN_ROWS[track], (
        '%s has %d rows against a floor of %d -- if that margin ever narrows '
        'the floor is the wrong number' % (track, n, tr.MIN_ROWS[track]))


# ═══════════════════════════════════════ 2. blocking checks

def test_a_single_pest_class_blocks():
    report = tr.assess('rice', frame(40, classes=('only',)))
    assert report['status'] == tr.BLOCKED
    assert any('Pest target' in f['label'] for f in report['failed'])


def test_a_single_severity_class_blocks():
    """Approved explicitly: a severity model with one class has nothing to
    discriminate, so it is not a model."""
    df = frame(40)
    df['severity'] = 1
    report = tr.assess('rice', df)
    assert report['status'] == tr.BLOCKED
    assert any('Severity target' in f['label'] for f in report['failed'])


def test_rice_needs_two_rows_per_pest_class():
    df = pd.concat([frame(30, classes=('a', 'b')), frame(1, classes=('rare',))])
    report = tr.assess('rice', df)
    assert report['status'] == tr.BLOCKED
    assert any('rare' in f['detail'] for f in report['failed'])


@pytest.mark.parametrize('crop', ('mango', 'eggplant'))
def test_the_crops_need_seven_rows_per_class_for_calibration(crop):
    """CalibratedClassifierCV(cv=5) needs 5 rows of every class on the 80%
    training side: ceil(5 / 0.8) = 7. Six can fail; seven always clears."""
    six = tr.assess(crop, frame(6, classes=('a', 'b', 'c', 'd', 'e')))
    assert six['status'] == tr.BLOCKED
    assert any('7 needed' in f['detail'] for f in six['failed'])

    seven = tr.assess(crop, frame(14, classes=('a', 'b', 'c', 'd', 'e')))
    assert seven['can_train'] is True, seven['reason']


def test_rice_tolerates_two_per_class_where_the_crops_would_not():
    """The floors differ because the estimators differ -- Rice's models are a
    plain tree and forest, with no calibration wrapper."""
    df = frame(30, classes=('a', 'b', 'c'))
    assert tr.assess('rice', df)['can_train'] is True
    assert tr.MIN_PER_CLASS_SPLIT < tr.MIN_PER_CLASS_CALIBRATED


@pytest.mark.parametrize('track,floor', [('rice', 50), ('mango', 60),
                                         ('eggplant', 60)])
def test_the_absolute_row_backstop_blocks_a_truncated_table(track, floor):
    assert tr.MIN_ROWS[track] == floor
    report = tr.assess(track, frame(3, classes=('a', 'b', 'c')))
    assert report['status'] == tr.BLOCKED
    assert any('fewer than the %d' % floor in f['detail']
               for f in report['failed'])


def test_the_held_out_split_must_be_able_to_cover_every_class():
    """train_test_split(stratify=y) refuses when 20% cannot hold one row of
    each class, and that is arithmetic -- knowable before the run."""
    # 60 rows, 30 classes of 2: the test side is 12, far short of 30.
    df = frame(2, classes=tuple('c%d' % i for i in range(30)))
    report = tr.assess('rice', df)
    assert report['status'] == tr.BLOCKED
    assert any('split' in f['label'].lower() or 'held-out' in f['label']
               for f in report['failed'])


def test_a_missing_target_column_blocks_rather_than_crashes():
    df = frame(40).drop(columns=['Pest'])
    report = tr.assess('rice', df)
    assert report['status'] == tr.BLOCKED
    assert any('No Pest column' in f['detail'] for f in report['failed'])


# ── the Rice coverage-row exclusion ──────────────────────────────────────────

def test_rice_pest_checks_exclude_the_climate_coverage_rows():
    """train_model.train_pest_model drops them, so the gate must count what the
    trainer will actually see. Counting the whole file would pass a pest class
    that exists ONLY in the excluded rows."""
    df = pd.concat([
        frame(30, classes=('a', 'b')),
        # 'ghost' exists ONLY in a coverage row, and only one of them. Counted,
        # it is a 1-row pest class and Rice blocks (it needs 2). Excluded, it is
        # not a pest class at all and the table is fine. Passing is therefore
        # the proof that the exclusion actually happened.
        frame(1, classes=('ghost',), coverage=1),
    ], ignore_index=True)

    report = tr.assess('rice', df)

    assert report['can_train'] is True, (
        'a pest class present only in excluded coverage rows was counted: %s'
        % report['reason'])
    pest = [c for c in report['checks'] if c['key'] == 'pest_classes'][0]
    assert 'ghost' not in pest['detail'], pest['detail']
    assert '2 class' in pest['detail']


def test_rice_severity_checks_use_every_row_including_coverage():
    """The severity model trains on ALL rows -- excluding coverage there would
    invent a shortage that does not exist."""
    df = frame(30, classes=('a', 'b'), coverage=20)
    report = tr.assess('rice', df)
    sev = [c for c in report['checks'] if c['key'] == 'severity_split'][0]
    assert str(len(df)) in sev['detail'], sev['detail']


def test_the_crops_do_not_exclude_coverage_rows():
    """Only Rice's trainer drops them; train_crop_rf fits on the whole table."""
    df = frame(14, classes=('a', 'b', 'c', 'd', 'e'), coverage=30)
    assert tr.assess('mango', df)['can_train'] is True


# ═══════════════════════════════════════ 3. warnings never block

def test_warnings_do_not_block():
    df = frame(30, classes=('a', 'b', 'c'), months=3)
    report = tr.assess('rice', df, rejected_pct=80.0,
                       active={'n_rows': 100000, 'n_years': 99})
    assert report['can_train'] is True
    assert report['status'] == tr.READY_WARN
    assert len(report['warnings']) >= 3


def test_a_high_rejection_ratio_warns():
    report = tr.assess('rice', frame(30), rejected_pct=25.0)
    assert any(w['key'] == 'rejected_rows' for w in report['warnings'])
    assert not any(w['key'] == 'rejected_rows'
                   for w in tr.assess('rice', frame(30),
                                      rejected_pct=5.0)['warnings'])


def test_an_unknown_rejection_ratio_warns_about_nothing():
    """No import through the page is the normal state for a table the
    preparation scripts produced -- not a problem to warn about."""
    report = tr.assess('rice', frame(30), rejected_pct=None)
    assert not any(w['key'] == 'rejected_rows' for w in report['warnings'])


@pytest.mark.parametrize('prev,expect', [
    (30, True),     # 90 vs 30 = +200%, well beyond the threshold
    (50, True),     # 90 vs 50 =  +80%
    (60, False),    # 90 vs 60 =  +50% exactly -- the rule is BEYOND 50%
    (70, False),    # 90 vs 70 =  +29%
])
def test_a_large_size_change_against_the_active_version_warns(prev, expect):
    report = tr.assess('rice', frame(30), active={'n_rows': prev})
    got = any(w['key'] == 'size_change' for w in report['warnings'])
    assert got is expect, '90 rows against a recorded %d' % prev


def test_no_active_version_means_no_size_comparison():
    """A comparison against a number nobody recorded would be invented."""
    report = tr.assess('rice', frame(30), active=None)
    assert not any(w['key'] == 'size_change' for w in report['warnings'])


def test_the_real_row_share_is_always_reported():
    """Always shown, warning or not: how much field-confirmed data sits under
    these models is the single most important caveat at a defence."""
    report = tr.assess('rice', frame(30, real=5))
    check = [c for c in report['checks'] if c['key'] == 'real_share'][0]
    assert check['blocking'] is False
    assert '5 of 90' in check['detail']
    assert not any(w['key'] == 'no_real' for w in report['warnings'])


def test_zero_real_rows_warns():
    report = tr.assess('rice', frame(30, real=0))
    assert any(w['key'] == 'no_real' for w in report['warnings'])


def test_short_month_coverage_warns():
    report = tr.assess('rice', frame(30, months=4))
    assert any(w['key'] == 'short_months' for w in report['warnings'])
    assert not any(w['key'] == 'short_months'
                   for w in tr.assess('rice', frame(30, months=12))['warnings'])


def test_losing_years_against_the_active_version_warns():
    report = tr.assess('rice', frame(30, years=2), active={'n_years': 11})
    assert any(w['key'] == 'fewer_years' for w in report['warnings'])
    assert not any(w['key'] == 'fewer_years'
                   for w in tr.assess('rice', frame(30, years=11),
                                      active={'n_years': 11})['warnings'])


def test_a_metric_drop_warns_and_a_small_move_does_not():
    big = {'rows': [{'name': 'Mango — Pest', 'metric': 'Accuracy',
                     'delta': -0.09, 'baseline': 0.90, 'candidate': 0.81}]}
    small = {'rows': [{'name': 'Mango — Pest', 'metric': 'Accuracy',
                       'delta': -0.01, 'baseline': 0.90, 'candidate': 0.89}]}
    assert len(tr.metric_warnings(big)) == 1
    assert '9.0 points' in tr.metric_warnings(big)[0]['text']
    assert tr.metric_warnings(small) == []
    assert tr.metric_warnings(None) == []


def test_an_improvement_never_warns():
    up = {'rows': [{'name': 'x', 'metric': 'Accuracy', 'delta': 0.2,
                    'baseline': 0.7, 'candidate': 0.9}]}
    assert tr.metric_warnings(up) == []


# ═══════════════════════════════════════ 4. the gate inside a run

def _stub_launch(box, monkeypatch, popen):
    monkeypatch.setattr(mlops, 'subprocess',
                        types.SimpleNamespace(Popen=popen, STDOUT=_sp.STDOUT,
                                              TimeoutExpired=_sp.TimeoutExpired))
    monkeypatch.setattr(mlops.interpreter, 'resolve',
                        lambda: types.SimpleNamespace(path=sys.executable,
                                                      source='t'))


def _run(task='train_mango'):
    ok, msg = mlops.start_task(task, 'pytest')
    deadline = time.time() + 20
    while mlops._job['running'] and time.time() < deadline:
        time.sleep(0.02)
    return ok, msg


def _truncate(box, key, rows):
    """Leave `key`'s sandboxed table with too few rows to train on."""
    path = ds.DATASETS[key]['path']
    pd.read_csv(path).head(rows).to_csv(path, index=False)


def test_a_blocked_run_never_starts_the_subprocess(box, monkeypatch):
    """The whole point of a gate: the refusal costs no training time."""
    launched = []
    _stub_launch(box, monkeypatch, lambda *a, **k: launched.append(1))
    _truncate(box, 'mango', 5)

    ok, _msg = _run('train_mango')

    assert ok is True, 'the task starts; the WORKER blocks it'
    assert launched == [], 'a blocked run launched the training subprocess'
    assert mlops._job['last_result']['status'] == mlops.STATUS_BLOCKED


def test_a_blocked_run_creates_no_candidate(box, monkeypatch):
    _stub_launch(box, monkeypatch, lambda *a, **k: None)
    _truncate(box, 'mango', 5)

    _run('train_mango')

    assert os.listdir(box.versions) == [], 'a blocked run left a candidate dir'
    assert box.conn.execute(
        'SELECT COUNT(*) FROM model_versions').fetchone()[0] == 0
    assert mlops.pending_candidates() == []


def test_a_blocked_run_is_not_reported_as_a_training_failure(box, monkeypatch):
    """STATUS_BLOCKED, not 'Failed'. model_status() reads last_result, and
    'Failed' there would make a healthy untouched model read Training Failed."""
    _stub_launch(box, monkeypatch, lambda *a, **k: None)
    _truncate(box, 'mango', 5)

    _run('train_mango')

    assert mlops._job['last_result']['status'] == 'Blocked'
    assert mlops._job['last_result']['status'] != 'Failed'
    assert mlops.model_status('mango') != 'Training Failed'


def test_a_blocked_run_names_its_reasons(box, monkeypatch):
    _stub_launch(box, monkeypatch, lambda *a, **k: None)
    _truncate(box, 'mango', 5)

    _run('train_mango')

    last = mlops._job['last_result']
    assert last['readiness']['status'] == tr.BLOCKED
    assert last['readiness']['failed'], 'no failed checks were carried through'
    assert 'rows' in last['detail']


def test_a_blocked_run_leaves_the_dataset_alone(box, monkeypatch):
    """Refusing to TRAIN on a table is not a reason to throw the table away."""
    _stub_launch(box, monkeypatch, lambda *a, **k: None)
    _truncate(box, 'mango', 5)
    path = ds.DATASETS['mango']['path']
    before = io.open(path, 'rb').read()

    _run('train_mango')

    assert io.open(path, 'rb').read() == before


def test_a_blocked_run_writes_the_dataset_card_notice(box, monkeypatch):
    _stub_launch(box, monkeypatch, lambda *a, **k: None)
    _truncate(box, 'mango', 5)

    _run('train_mango')

    notice = ds.training_block_notice('mango')
    assert notice and 'rows' in notice['reason']
    assert notice['at']
    # And it is NOT the dataset's status: the file itself is fine.
    assert (ds.read_state('mango') or {}).get('last_status') != 'Blocked'


def test_the_notice_is_cleared_once_a_run_gets_past_the_gate(box, monkeypatch):
    ds.note_training_blocked('mango', 'an older refusal')
    assert ds.training_block_notice('mango') is not None
    _stub_launch(box, monkeypatch,
                 lambda *a, **k: types.SimpleNamespace(
                     wait=lambda timeout=None: 1))       # fails AFTER the gate

    _run('train_mango')

    assert ds.training_block_notice('mango') is None


def test_clearing_a_notice_that_is_not_there_is_harmless(box):
    ds.clear_training_blocked('mango')
    assert ds.training_block_notice('mango') is None


# ═══════════════════════════════════════ 5. the EDA snapshot

def test_the_snapshot_is_stored_with_the_candidate(box, monkeypatch):
    _stub_launch(box, monkeypatch,
                 lambda *a, **k: types.SimpleNamespace(
                     wait=lambda timeout=None: 1))       # fail after the gate
    monkeypatch.setattr('app.eda_analysis.get_eda',
                        lambda key: {'exists': True, 'key': key,
                                     'sections': {'overview': {'n': 1}}})
    seen = {}
    real_discard = mlops._discard_candidate

    def _capture(path):
        if path and os.path.isdir(path):
            seen['files'] = sorted(os.listdir(path))
        return real_discard(path)

    monkeypatch.setattr(mlops, '_discard_candidate', _capture)

    _run('train_mango')

    assert mlops.EDA_SNAPSHOT_FILE in seen.get('files', []), seen


def test_a_snapshot_failure_warns_but_does_not_block(box, monkeypatch):
    """Approved explicitly: the snapshot is a descriptive artifact, not a
    correctness gate. Losing a chart payload must not discard a good model."""
    launched = []

    def _popen(*a, **k):
        launched.append(1)
        return types.SimpleNamespace(wait=lambda timeout=None: 1)

    _stub_launch(box, monkeypatch, _popen)

    def _boom(key):
        raise RuntimeError('snapshot exploded')

    monkeypatch.setattr('app.eda_analysis.get_eda', _boom)

    _run('train_mango')

    assert launched, 'a snapshot failure stopped the training run'
    assert mlops._job['last_result']['status'] != mlops.STATUS_BLOCKED


def test_the_snapshot_is_taken_after_the_gate_not_before(box, monkeypatch):
    """A blocked run creates no candidate, so a snapshot taken first would
    belong to nothing."""
    calls = []
    _stub_launch(box, monkeypatch, lambda *a, **k: None)
    monkeypatch.setattr('app.eda_analysis.get_eda',
                        lambda key: calls.append(key) or {'exists': True})
    _truncate(box, 'mango', 5)

    _run('train_mango')

    assert calls == [], 'the EDA snapshot ran for a run that was blocked'


def test_reading_a_snapshot_from_a_version_with_none_is_empty(box):
    assert mlops.read_eda_snapshot(None) == {}
    assert mlops.read_eda_snapshot(box.versions) == {}


# ═══════════════════════════════════════ 6. the readiness record

def _candidate_with_readiness(box, track='mango', report=None):
    label = mlops.new_candidate_label(track)
    cand = mlops.candidate_dir(label)
    os.makedirs(cand, exist_ok=True)
    mlops.write_readiness(cand, report or tr.assess(track, real_frame(track)))
    mlops._register_candidate(track, label, cand, 'pytest', {track: 'FP'})
    vid = box.conn.execute(
        'SELECT id FROM model_versions WHERE version_label = ?',
        (label,)).fetchone()[0]
    return vid, label, cand


def test_the_readiness_record_round_trips(box):
    vid, _label, cand = _candidate_with_readiness(box)
    stored = mlops.read_readiness(cand)
    assert stored['status'] in (tr.READY, tr.READY_WARN)
    assert stored['n_rows'] > 0
    assert 'checks' in stored


def test_the_side_cars_are_not_part_of_the_deployable_package(box):
    """In TRACK_FILES they would make every pre-Stage-3 archive unrestorable,
    and they are not artifacts a model needs to run."""
    for track in TRACKS:
        assert mlops.READINESS_FILE not in mlops.TRACK_FILES[track]
        assert mlops.EDA_SNAPSHOT_FILE not in mlops.TRACK_FILES[track]
        assert mlops.READINESS_FILE not in mlops.COMPANION_FILES[track]
        assert mlops.EDA_SNAPSHOT_FILE not in mlops.COMPANION_FILES[track]


def test_a_candidate_without_a_readiness_record_still_reads(box):
    """Every candidate from Stage 2 is in that state."""
    label = mlops.new_candidate_label('mango')
    cand = mlops.candidate_dir(label)
    os.makedirs(cand)
    assert mlops.read_readiness(cand) == {}


def test_active_training_facts_are_skipped_when_never_recorded(box):
    """Invented baselines are worse than absent ones."""
    assert tr.active_training_facts('mango') is None


def test_active_training_facts_come_from_the_stored_record(box):
    vid, _label, _cand = _candidate_with_readiness(box)
    box.conn.execute('UPDATE model_versions SET active = 1 WHERE id = ?', (vid,))
    box.conn.commit()

    facts = tr.active_training_facts('mango')

    assert facts and facts['n_rows'] == len(real_frame('mango'))


# ═══════════════════════════════════════ 7. the EDA snapshot page

def test_the_snapshot_route_serves_the_stored_payload(admin_client, box):
    vid, _label, cand = _candidate_with_readiness(box)
    mlops._write_json_at(cand, mlops.EDA_SNAPSHOT_FILE,
                         {'exists': True, 'key': 'mango',
                          'sections': {'overview': {'n_rows': 836}}})

    r = admin_client.get('/admin/ml/version/%d/eda/data' % vid)

    assert r.status_code == 200
    assert r.get_json()['sections']['overview']['n_rows'] == 836


def test_a_version_without_a_snapshot_reports_it_as_absent(admin_client, box):
    """`exists: False` is the renderer's own contract, so the page degrades to
    its error banner instead of blank sections."""
    vid, _label, _cand = _candidate_with_readiness(box)

    payload = admin_client.get(
        '/admin/ml/version/%d/eda/data' % vid).get_json()

    assert payload['exists'] is False
    assert 'no exploratory snapshot' in payload['error'].lower()


def test_an_unknown_version_is_404(admin_client, box):
    assert admin_client.get('/admin/ml/version/987654/eda').status_code == 404
    assert admin_client.get(
        '/admin/ml/version/987654/eda/data').status_code == 404


def test_the_snapshot_page_renders_and_reuses_the_existing_renderer(
        admin_client, box):
    vid, label, _cand = _candidate_with_readiness(box)

    html = admin_client.get('/admin/ml/version/%d/eda' % vid).get_data(
        as_text=True)

    assert label in html
    # The exact DOM eda_dashboard.js drives itself from.
    for hook in ('edaLoading', 'edaError', 'edaSections', 'edaSwitch',
                 'data-eda-url', 'js/eda_dashboard.js'):
        assert hook in html, hook
    assert 'stored snapshot' in html


def test_the_snapshot_page_says_it_is_pinned_not_live(admin_client, box):
    """The one thing a reviewer must not be shown is today's dataset described
    as the one a model trained on days ago."""
    vid, _label, _cand = _candidate_with_readiness(box)
    html = admin_client.get('/admin/ml/version/%d/eda' % vid).get_data(
        as_text=True)
    assert 'not the dataset as' in html.replace('\n', ' ')


# ═══════════════════════════════════════ 8. shared shells + the page

def test_the_eda_registry_is_shared_not_duplicated():
    """eda_dashboard.js keys its renderers on these anchors, so the JS, the
    jump-nav and the section shells have to agree. A Jinja include cannot
    export a {% set %}, which is why the registry lives in Python."""
    from app import admin as admin_mod
    js = io.open(os.path.join(REPO_ROOT, 'static', 'js', 'eda_dashboard.js'),
                 encoding='utf-8').read()
    anchors = [a for a, _n, _i, _t in admin_mod._EDA_SECTIONS]
    assert len(anchors) == len(set(anchors))
    for anchor in anchors:
        assert "'%s'" % anchor in js or '"%s"' % anchor in js, anchor
    shells = io.open(os.path.join(REPO_ROOT, 'templates', '_eda_shells.html'),
                     encoding='utf-8').read()
    assert 'eda_sections' in shells
    for tpl in ('admin_eda.html', 'admin_ml_eda.html'):
        body = io.open(os.path.join(REPO_ROOT, 'templates', tpl),
                       encoding='utf-8').read()
        assert '_eda_shells.html' in body, tpl
        assert 'set eda_sections' not in body, \
            '%s re-declares the registry instead of sharing it' % tpl


def test_the_data_understanding_page_still_renders(admin_client):
    """The shells moved into an include; the page they came from must survive."""
    html = admin_client.get('/admin/eda').get_data(as_text=True)
    assert 'edaSections' in html and 'edaSwitch' in html
    assert 'Dataset Snapshot' in html


def test_the_console_has_the_gate_steps_and_a_blocked_branch():
    js = io.open(os.path.join(REPO_ROOT, 'static', 'js', 'admin_ml.js'),
                 encoding='utf-8').read()
    assert 'Readiness check' in js
    assert 'EDA snapshot' in js
    assert "'Blocked'" in js
    assert 'renderBlocked' in js
    # Keyed on the lines mlops actually writes. They appear in the JS as REGEX
    # literals, so the brackets are backslash-escaped there.
    assert r'\[Pipeline\] Readiness: ' in js
    assert r'\[Pipeline\] EDA snapshot' in js


def test_the_log_markers_the_console_keys_on_are_the_ones_mlops_writes():
    """Two files, one contract. A reworded log line silently stops a console
    step ever ticking over."""
    py = io.open(os.path.join(REPO_ROOT, 'app', 'mlops.py'),
                 encoding='utf-8').read()
    assert "'[Pipeline] Readiness: %s" in py
    assert "'[Pipeline] EDA snapshot stored" in py
    assert "'[Pipeline] EDA snapshot skipped" in py


def test_the_approval_panel_shows_warnings_and_the_profile_link():
    # The panel lives in its own template since the page learned to repaint it
    # when a run finishes (templates/_ml_pending.html); the page includes it.
    page = io.open(os.path.join(REPO_ROOT, 'templates', 'admin_ml.html'),
                   encoding='utf-8').read()
    assert "{% include '_ml_pending.html' %}" in page
    tpl = io.open(os.path.join(REPO_ROOT, 'templates', '_ml_pending.html'),
                  encoding='utf-8').read()
    assert 'c.warnings' in tpl
    assert 'ml_version_eda' in tpl
    assert 'Readiness at training time' in tpl


def test_the_dataset_card_surfaces_a_block(box):
    """The refusal reaches the dataset card -- through the pipeline status line.

    This used to assert the literal text of a separate yellow block box in
    admin_datasets.html. That box duplicated the status line added in the
    Dataset Management UI pass and was removed (approved), so the assertion now
    follows the block to where it is actually reported: the status line built
    by app/pipeline_view from the same persisted notice.
    """
    from app import pipeline_view
    ds.note_training_blocked('mango', 'Training was not started: too few rows')
    line = pipeline_view.crop_view('mango')['line']
    assert line['kind'] == 'blocked'
    assert line['text'].startswith('Training was not started')
    assert 'not changed' in line['note']
    tpl = io.open(os.path.join(REPO_ROOT, 'templates', 'admin_datasets.html'),
                  encoding='utf-8').read()
    assert 'data-training-blocked' not in tpl, 'the duplicate box came back'


# ═══════════════════════════════════════ 9. eda.py is untouched and separate

def test_the_manual_eda_report_is_a_separate_mechanism():
    """eda.py writes eda_output/*.png + EDA_REPORT.md through matplotlib for the
    'eda' admin task. app/eda_analysis.get_eda builds JSON for the dashboard and
    is what the snapshot stores. They share no code and no output path, so this
    stage duplicates nothing."""
    eda_py = io.open(os.path.join(REPO_ROOT, 'eda.py'), encoding='utf-8').read()
    assert 'eda_analysis' not in eda_py
    assert mlops.EDA_SNAPSHOT_FILE not in eda_py
    assert 'eda' not in mlops.STAGED_TASKS
    assert 'eda' not in mlops.LOCKING_TASKS


#: Every place eda.py names the Rice algorithms. Stage 1 fixed one of these;
#: Stage 3 found and fixed two more that had survived because only the first
#: was pinned. All are checked together now so a fourth cannot appear unnoticed.
_EDA_ALGORITHM_CLAIMS = 4


def test_eda_py_describes_the_rice_models_as_the_hybrid_they_are():
    """Rice is a Decision Tree for PEST and a Random Forest for SEVERITY.

    eda.py generates EDA_REPORT.md, which is read as documentation of what the
    project actually deploys -- so a stale algorithm name there is a false claim
    about the system, not a typo. Stage 1 corrected one such line; Stage 3 found
    two more that had survived precisely because only the first was pinned by a
    test. All of them are pinned now, against src/train_model, which is the
    single source of truth for which estimator serves which target.
    """
    eda_py = io.open(os.path.join(REPO_ROOT, 'eda.py'), encoding='utf-8').read()
    from src import train_model

    # The contract these claims have to match.
    assert train_model.PEST_ALGORITHM == 'decision_tree'
    assert train_model.SEVERITY_ALGORITHM == 'random_forest'

    # Every mention names BOTH estimators in the same breath. Two of the four
    # wrap the line after "a Random", so both spellings are counted.
    claims = (eda_py.count('a Decision Tree for pest, a Random Forest')
              + eda_py.count("a Decision Tree for pest, a Random '"))
    assert claims == _EDA_ALGORITHM_CLAIMS, (
        'expected %d hybrid algorithm claims in eda.py, found %d'
        % (_EDA_ALGORITHM_CLAIMS, claims))


@pytest.mark.parametrize('stale, why', [
    ('the Decision Tree is trained',
     'eda.py:19 named one model as the owner of a table BOTH Rice models '
     'train on'),
    ('Rice Decision Trees',
     'eda.py:586 called the Rice pair Decision Trees; severity is a Random '
     'Forest'),
    ('Rice Decision Tree models',
     'a plausible regression of the same claim'),
])
def test_no_stale_rice_algorithm_claim_survives_in_eda_py(stale, why):
    """The exact phrasings that were wrong, kept as named regressions.

    Asserting only that the CORRECT phrasing exists would let a fourth wrong
    one be added beside it. These say which specific sentences must not return.
    """
    eda_py = io.open(os.path.join(REPO_ROOT, 'eda.py'), encoding='utf-8').read()
    assert stale not in eda_py, why


def test_the_module_sandbox_blocks_a_forecast_launch():
    """The forecast muzzle is load-bearing, so it is checked, not trusted."""
    with pytest.raises(AssertionError, match='real FORECAST'):
        fops.subprocess.Popen(['echo', 'hi'])
