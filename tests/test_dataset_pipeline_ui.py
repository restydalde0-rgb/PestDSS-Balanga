"""Dataset Management shows what the Phase 3 pipeline is doing for each crop.

A PRESENTATION CHANGE ONLY. Nothing here tests pipeline, lock, training or
candidate behaviour -- Phase 3 Stages 1-4 own and test all of that. This module
tests that app/pipeline_view.py reads the state those stages already recorded
and that the card renders it faithfully: one status line, the two stepper rows
Phase 3 added, and links that appear only when relevant.

The one pipeline-file change in this task is a single character of message
wording in app/training_readiness.py (a semicolon inside the per-class detail
became an em dash). It is tested here because it is what makes the status
line's reason-splitting honest; see test_no_blocking_message_contains_the_joiner.

SAFETY -- SANDBOXED FROM THE FIRST LINE
The autouse fixtures clear PESTDSS_MODELS_OUT, point paths.MODELS_DIR at
tmp_path, forbid mlops from starting any process, and move every dataset, the
dataset state directory, the registry database and the versions tree into a
throw-away directory before a single assertion runs. tests/conftest.py also
sandboxes the pipeline lock per test and hashes every live file around the
session as the independent check.
"""
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess as _sp
import tempfile
import types

import pandas as pd
import pytest

from app import datasets as ds
from app import mlops, model_restore, pipeline_lock, pipeline_view
from app import forecast_ops as fops
from app import schema_migrations as sm
from app import training_readiness as tr
from src import paths as P

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# ══════════════════════════════════════════════════════ sandbox

@pytest.fixture(autouse=True)
def _nothing_here_can_reach_a_live_path(tmp_path, monkeypatch):
    """Applied to EVERY test here, before any assertion."""
    monkeypatch.delenv(P.MODELS_OUT_ENV, raising=False)
    deployed = tmp_path / '_deployed_sandbox'
    deployed.mkdir(exist_ok=True)
    monkeypatch.setattr(P, 'MODELS_DIR', str(deployed))

    def _refuse(*_a, **_k):
        raise AssertionError('a display test tried to launch a real process')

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


@pytest.fixture(autouse=True)
def box(tmp_path, monkeypatch):
    """Datasets, their state, the registry and the versions tree, all sandboxed."""
    root = tempfile.mkdtemp(prefix='_pytest_ui_', dir=REPO_ROOT)
    data = os.path.join(root, 'data')
    versions = os.path.join(root, 'models', 'versions')
    os.makedirs(data)
    os.makedirs(versions)
    for key, meta in ds.DATASETS.items():
        dest = os.path.join(data, os.path.basename(meta['path']))
        if os.path.exists(meta['path']):
            shutil.copy2(meta['path'], dest)
        monkeypatch.setitem(ds.DATASETS[key], 'path', dest)
    monkeypatch.setattr(ds, 'STATE_DIR', os.path.join(root, 'ds_state'))
    monkeypatch.setattr(ds, 'BACKUP_ROOT', os.path.join(root, 'ds_backups'))

    db = str(tmp_path / 'reg.db')
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    conn.execute(sm.model_versions_ddl())
    sm.add_review_columns(conn)
    conn.commit()
    for mod, attr, val in ((mlops, 'BASE_DIR', root),
                           (mlops, 'MODELS_DIR', os.path.join(root, 'models')),
                           (mlops, 'VERSIONS_DIR', versions),
                           (mlops, 'DB_PATH', db),
                           (model_restore, 'DB_PATH', db)):
        monkeypatch.setattr(mod, attr, val)
    try:
        yield types.SimpleNamespace(root=root, versions=versions, conn=conn)
    finally:
        conn.close()
        holder = pipeline_lock.status()
        if holder:
            pipeline_lock.release(holder.get('token'))
        shutil.rmtree(root, ignore_errors=True)


def test_the_module_sandbox_is_in_place():
    with pytest.raises(AssertionError, match='real process'):
        mlops.subprocess.Popen(['echo'])
    assert os.path.abspath(P.MODELS_DIR) != os.path.abspath(
        os.path.join(REPO_ROOT, 'models'))
    # The dataset state directory -- where block notices live -- is the sandbox,
    # not data/processed/_dataset_state.
    assert '_pytest_ui_' in ds.STATE_DIR
    assert '_pytest_ui_' in ds.DATASETS['rice']['path']


def candidate(box, track='mango', warnings=None, readiness=True, eda=True,
              label=None):
    """A pending candidate as Stages 2-3 would leave it: a row plus side-cars."""
    label = label or '%s_v2026092%d' % (track, len(os.listdir(box.versions)))
    vdir = os.path.join(box.versions, label)
    os.makedirs(vdir)
    if readiness:
        with io.open(os.path.join(vdir, mlops.READINESS_FILE), 'w',
                     encoding='utf-8') as f:
            json.dump({'status': 'Ready to Train', 'checks_passed': 7,
                       'checks_total': 7,
                       'warnings': [{'key': 'k%d' % i, 'text': w}
                                    for i, w in enumerate(warnings or [])]}, f)
    if eda:
        with io.open(os.path.join(vdir, mlops.EDA_SNAPSHOT_FILE), 'w',
                     encoding='utf-8') as f:
            json.dump({'exists': True, 'key': track}, f)
    cur = box.conn.execute(
        'INSERT INTO model_versions (track, version_label, archive_dir, '
        "metrics_json, trained_by, active, status) VALUES (?, ?, ?, '{}', "
        "'pytest', 0, 'candidate')",
        (track, label, os.path.relpath(vdir, box.root).replace(os.sep, '/')))
    box.conn.commit()
    return cur.lastrowid, label


def blocked_reason(df_track='eggplant'):
    """A REAL refusal reason, produced by the gate itself, not hand-written."""
    rows = [{'Pest': c, 'severity': j % 3, 'Month': j % 12 + 1, 'Year': 2020,
             'is_real': 0} for c in 'abcde' for j in range(13)]
    df = pd.DataFrame(rows)
    df = df[~((df.Pest == 'e') & (df.index % 13 >= 6))]
    report = tr.assess(df_track, df)
    assert report['status'] == tr.BLOCKED
    return report


# ═══════════════════════════════════════ 1. splitting a refusal reason

def test_an_ordinary_crop_block_splits_into_its_real_reasons():
    """The regression that made this task touch the gate's wording at all.

    The per-class message used to read '... has 6 row(s); 7 needed'. With the
    reasons also joined by '; ', the most common crop refusal split into a
    stray '7 needed' presented as a reason of its own -- with perfectly normal
    class names."""
    report = blocked_reason()
    parts = pipeline_view.split_reason(report['reason'])
    assert parts == [f['detail'] for f in report['failed']]
    assert not any(re.fullmatch(r'\d+ needed', p) for p in parts), parts


def test_no_blocking_message_contains_the_joiner():
    """THE GUARD for the wording fix. Every blocking check the gate can fail is
    driven to failure with plain class names, and each detail must survive the
    round trip as exactly one reason. Re-introduce '; ' into any blocking
    message and this fails."""
    tiny = pd.DataFrame([{'Pest': 'only', 'severity': 1, 'Month': 1,
                          'Year': 2020, 'is_real': 0}])
    many = pd.DataFrame([{'Pest': 'c%d' % i, 'severity': i % 3, 'Month': 1,
                          'Year': 2020, 'is_real': 0}
                         for i in range(30) for _ in range(2)])
    # tiny: fails the row floor, the class count and the per-class floor.
    # many (30 classes x 2 rows): passes those but fails the held-out split.
    # Together every kind of blocking message is produced at least once.
    for track, df in (('rice', tiny), ('eggplant', tiny), ('rice', many)):
        report = tr.assess(track, df)
        assert report['failed'], 'fixture no longer blocks for %s' % track
        details = [f['detail'] for f in report['failed']]
        for d in details:
            assert pipeline_view.REASON_JOINER not in d, (
                'a blocking message contains the reason joiner: %r' % d)
        assert pipeline_view.split_reason(report['reason']) == details
    kinds = {c.split('_', 1)[1] for c in
             [k for tk, df in (('rice', tiny), ('rice', many))
              for k in [f.get('key', '') for f in tr.assess(tk, df)['checks']
                        if not f['ok'] and f['blocking']]] if '_' in c}
    assert {'classes', 'per_class', 'split'} <= kinds, kinds


def test_the_prefix_is_removed_once_and_restored_on_the_line(box):
    reason = blocked_reason()['reason']
    assert reason.startswith(pipeline_view.BLOCKED_PREFIX)
    ds.note_training_blocked('eggplant', reason)
    line = pipeline_view.crop_view('eggplant')['line']
    assert line['text'].startswith(pipeline_view.BLOCKED_PREFIX)
    assert line['text'].count(pipeline_view.BLOCKED_PREFIX) == 1


def test_a_single_reason_and_an_empty_one():
    assert pipeline_view.split_reason('could not read the rice training table: '
                                      'disk gone') == [
        'could not read the rice training table: disk gone']
    assert pipeline_view.split_reason('') == []
    assert pipeline_view.split_reason(None) == []


def test_a_class_name_containing_the_joiner_degrades_readably(box):
    """The one honest limitation of reading reasons back from a string.

    A pest class whose NAME contains '; ' is cut inside that name. This proves
    exactly what happens -- readable but imperfect, never broken or misleading:
      * no text is lost: the fragments rejoin to the original, in order;
      * the count and the word "needed" stay together, so no fragment is the
        misleading bare "N needed" the old wording produced;
      * the cut really does fall inside the quoted name (pinned, so a change
        in behaviour is noticed rather than assumed);
      * the status line still opens with a sentence a person can read.
    """
    odd = 'Leaf; Blight'
    rows = ([{'Pest': 'common', 'severity': j % 3, 'Month': j % 12 + 1,
              'Year': 2020, 'is_real': 0} for j in range(60)]
            + [{'Pest': odd, 'severity': 1, 'Month': 3, 'Year': 2020,
                'is_real': 0}])
    report = tr.assess('rice', pd.DataFrame(rows))
    assert report['status'] == tr.BLOCKED
    body = report['reason'][len(pipeline_view.BLOCKED_PREFIX):]

    parts = pipeline_view.split_reason(report['reason'])

    assert pipeline_view.REASON_JOINER.join(parts) == body, 'text was lost'
    assert all(p.strip() for p in parts), 'an empty fragment was produced'
    assert not any(re.fullmatch(r'\d+ needed', p) for p in parts), parts
    assert any('2 needed' in p and 'row(s)' in p for p in parts), parts
    assert any(p.endswith('"Leaf') for p in parts), (
        'expected the cut inside the class name; behaviour changed: %r' % parts)

    ds.note_training_blocked('rice', report['reason'])
    line = pipeline_view.crop_view('rice')['line']
    assert line['text'].startswith(
        pipeline_view.BLOCKED_PREFIX + 'Smallest class "Leaf')
    assert line['more'], 'the rest of the reason must still be reachable'


def _phase3_states(view):
    """The two rows Phase 3 added, by key.

    Keyed rather than positional: Phase 4 Stage 4 appends a Classifier and a
    Forecast row to the same list, and these tests are about the readiness
    gate and the EDA snapshot only. The new rows have their own tests in
    tests/test_dataset_outcome_strip_phase4_stage4.py.
    """
    by_key = {s['key']: s['state'] for s in view['stages']}
    return [by_key['readiness'], by_key['eda']]


# ═══════════════════════════════════════ 2. the status line, by state

def test_an_idle_card_has_no_line_and_no_links(box):
    view = pipeline_view.crop_view('mango')
    assert view['line'] is None
    assert view['links'] == []
    assert _phase3_states(view) == ['pending', 'pending']


def test_weather_has_no_pipeline_view(box):
    assert pipeline_view.crop_view('weather') is None


def test_training_for_this_crop_shows_the_running_line(box):
    token = pipeline_lock.acquire('train', crop='mango', owner='admin')
    view = pipeline_view.crop_view('mango', holder=pipeline_lock.status())
    assert view['running'] is True
    assert view['line']['kind'] == 'running'
    assert view['line']['tone'] == 'info'
    assert 'Training Mango' in view['line']['text']
    assert [l['key'] for l in view['links']] == ['watch']
    pipeline_lock.release(token)


def test_both_new_stepper_rows_show_one_honest_span_while_training(box):
    """The lock says 'training' without distinguishing the gate from the
    snapshot from the fit, so neither row claims a precise phase."""
    token = pipeline_lock.acquire('train', crop='mango', owner='admin')
    view = pipeline_view.crop_view('mango', holder=pipeline_lock.status())
    stages = [s for s in view['stages'] if s['key'] in ('readiness', 'eda')]
    assert _phase3_states(view) == ['running', 'running']
    assert all(s['detail'] == pipeline_view.IN_PROGRESS_DETAIL for s in stages)
    pipeline_lock.release(token)


def test_the_import_phase_reads_as_importing(box):
    token = pipeline_lock.acquire('import', crop='mango', owner='admin')
    view = pipeline_view.crop_view('mango', holder=pipeline_lock.status())
    assert view['line']['text'].startswith('Importing the Mango')
    assert _phase3_states(view) == ['pending', 'pending']
    assert view['links'] == [], 'nothing to watch until training starts'
    pipeline_lock.release(token)


def test_a_run_for_another_crop_puts_nothing_on_this_card(box):
    token = pipeline_lock.acquire('train', crop='rice', owner='admin')
    view = pipeline_view.crop_view('mango', holder=pipeline_lock.status())
    assert view['running'] is False
    assert view['line'] is None
    pipeline_lock.release(token)


def test_a_blocked_card_names_its_first_reason_and_keeps_the_rest(box):
    report = blocked_reason()
    ds.note_training_blocked('eggplant', report['reason'])
    view = pipeline_view.crop_view('eggplant')
    line = view['line']
    assert line['kind'] == 'blocked' and line['tone'] == 'danger'
    assert report['failed'][0]['detail'].rstrip('.') in line['text']
    assert line['more'] == [f['detail'] for f in report['failed'][1:]]
    assert _phase3_states(view) == ['failed', 'skipped']


def test_the_blocked_line_carries_the_reassurance(box):
    """Folded in from the Stage 3 block box the status line replaced: a refusal
    changed nothing, so there is nothing to recover."""
    ds.note_training_blocked('eggplant', blocked_reason()['reason'])
    line = pipeline_view.crop_view('eggplant')['line']
    assert line['note'] == pipeline_view.BLOCKED_NOTE
    assert 'not changed' in line['note']


def test_a_blocked_card_states_the_refusal_exactly_once(admin_client, box):
    """THE GUARD for the de-duplication. The card used to say "Training was not
    started" twice -- the new status line and a yellow Stage 3 box -- in two
    different colours. One card, one statement of it."""
    ds.note_training_blocked('mango', blocked_reason('mango')['reason'])
    html = admin_client.get('/admin/datasets').get_data(as_text=True)
    # One page, one statement of it: the overview's details for Mango.
    assert html.count('Training was not started') == 1, (
        'the refusal is stated %d times on the page'
        % html.count('Training was not started'))
    assert 'data-ov-line="mango"' in html
    assert pipeline_view.BLOCKED_NOTE in html
    assert 'data-training-blocked' not in html
    tab = html[html.index('id="dsOverviewDatasets"'):]
    row = tab[tab.index('data-ds-row="mango"'):tab.index('data-ds-row="eggplant"')]
    assert 'data-ov-line="mango"' in row and 'Training was not started' in row


def test_a_candidate_line_counts_its_readiness_notes(box):
    vid, label = candidate(box, warnings=['a', 'b'])
    view = pipeline_view.crop_view('mango')
    assert view['line']['kind'] == 'candidate'
    assert view['line']['tone'] == 'success'
    assert label in view['line']['text']
    assert view['line']['notes'] == 2
    keys = [l['key'] for l in view['links']]
    assert keys == ['eda', 'review']
    eda = [l for l in view['links'] if l['key'] == 'eda'][0]
    assert eda['href'] == '/admin/ml/version/%d/eda' % vid
    assert _phase3_states(view) == ['done', 'done']


def test_a_pre_stage3_candidate_has_no_count_not_zero(box):
    """No readiness.json means no warnings were ever RECORDED. Reporting 0
    would claim a clean bill of health nobody issued."""
    candidate(box, readiness=False, eda=False)
    view = pipeline_view.crop_view('mango')
    assert view['line']['notes'] is None
    readiness_row = next(s for s in view['stages'] if s['key'] == 'readiness')
    assert readiness_row['state'] == 'skipped'
    assert 'not recorded' in readiness_row['detail']
    assert [l['key'] for l in view['links']] == ['review'], \
        'no snapshot link for a candidate without a snapshot'


def test_a_candidate_with_no_warnings_records_zero(box):
    candidate(box, warnings=[])
    assert pipeline_view.crop_view('mango')['line']['notes'] == 0


def test_several_pending_candidates_say_so(box):
    candidate(box, label='mango_v1')
    candidate(box, label='mango_v2')
    text = pipeline_view.crop_view('mango')['line']['text']
    assert 'mango_v2' in text and '(+1 older.)' in text


def test_blocked_outranks_an_older_candidate_but_its_link_survives(box):
    """A surviving block notice is always the newest gate outcome -- a passing
    run clears it before it registers a candidate. So an older candidate beside
    it loses the line, but not its Review link: links follow what exists."""
    candidate(box)
    ds.note_training_blocked('mango', blocked_reason('mango')['reason'])
    view = pipeline_view.crop_view('mango')
    assert view['line']['kind'] == 'blocked'
    assert 'review' in [l['key'] for l in view['links']]


def test_running_outranks_everything(box):
    candidate(box)
    ds.note_training_blocked('mango', blocked_reason('mango')['reason'])
    token = pipeline_lock.acquire('train', crop='mango', owner='admin')
    view = pipeline_view.crop_view('mango', holder=pipeline_lock.status())
    assert view['line']['kind'] == 'running'
    pipeline_lock.release(token)


# ═══════════════════════════════════════ 3. every source is cross-process

def test_running_comes_from_the_lock_not_the_job_slot(box, monkeypatch):
    """mlops._job is per worker process under uWSGI. A run on another worker
    holds the lock but leaves this process's slot empty -- the card must still
    say it is running, or it disagrees with the Import button beside it."""
    monkeypatch.setitem(mlops._job, 'running', False)
    token = pipeline_lock.acquire('train', crop='mango', owner='other-worker')
    assert pipeline_view.all_views()['crops']['mango']['running'] is True
    pipeline_lock.release(token)

    monkeypatch.setitem(mlops._job, 'running', True)
    monkeypatch.setitem(mlops._job, 'task', 'train_mango')
    assert pipeline_view.all_views()['crops']['mango']['running'] is False, \
        'a job slot with no lock must not read as a running pipeline'


def test_all_views_reads_the_lock_once(box, monkeypatch):
    calls = []
    real = pipeline_lock.status
    monkeypatch.setattr(pipeline_lock, 'status',
                        lambda: calls.append(1) or real())
    pipeline_view.all_views()
    assert len(calls) == 1, 'cards could disagree about the same lock'


def test_building_the_view_writes_nothing(box):
    candidate(box, warnings=['w'])
    ds.note_training_blocked('eggplant', blocked_reason()['reason'])

    def snapshot():
        out = {}
        for d, _dirs, files in os.walk(box.root):
            for n in files:
                p = os.path.join(d, n)
                out[p] = io.open(p, 'rb').read()
        return out

    before = snapshot()
    rows = box.conn.execute('SELECT * FROM model_versions').fetchall()
    pipeline_view.all_views()
    assert snapshot() == before
    assert box.conn.execute('SELECT * FROM model_versions').fetchall() == rows


# ═══════════════════════════════════════ 4. the endpoint

def test_the_endpoint_returns_views_and_rendered_fragments(admin_client, box):
    candidate(box, warnings=['a'])
    r = admin_client.get('/admin/datasets/pipeline-status')
    assert r.status_code == 200
    body = r.get_json()
    assert set(body) == {'running', 'crops', 'overview'}
    # The overview parts the page repaints while a run is in flight.
    assert 'id="dsOverviewPipeline"' in body['overview']['pipeline']
    assert 'id="dsOverviewFiles"' in body['overview']['files']
    assert 'id="dsOverviewDatasets"' in body['overview']['datasets']
    assert set(body['crops']) == {'rice', 'mango', 'eggplant'}
    html = body['crops']['mango']['html']
    assert 'data-pipe-line="mango"' in html['line']
    assert 'data-pipe-extra="readiness"' in html['stages']
    assert 'data-pipe-link="review"' in html['links']


def test_the_endpoint_is_not_swallowed_by_the_dataset_view_route(admin_client,
                                                                 box):
    """/datasets/pipeline-status and /datasets/<key> overlap. It must reach the
    JSON endpoint, not a dataset view looking for a dataset called
    'pipeline-status' -- and the dataset view must still work."""
    r = admin_client.get('/admin/datasets/pipeline-status')
    assert r.is_json
    assert admin_client.get('/admin/datasets/rice').status_code == 200


def test_the_endpoint_answers_a_lost_session_in_json(anon_client):
    """In _JSON_POLL_PREFIXES, so a poller whose session expired gets a JSON
    401 it can act on, not an HTML login page fed to r.json()."""
    r = anon_client.get('/admin/datasets/pipeline-status')
    assert r.status_code == 401
    assert r.is_json


def test_the_endpoint_fragment_matches_the_first_paint(admin_client, box):
    """One renderer. The markup the JS swaps in must be byte-identical to what
    the page rendered for the same state, or a repaint would visibly change a
    card that has not changed."""
    candidate(box, warnings=['a', 'b'])
    page = admin_client.get('/admin/datasets').get_data(as_text=True)
    ov = admin_client.get('/admin/datasets/pipeline-status').get_json()['overview']
    # The pipeline half carries no per-request token, so it must match exactly.
    assert ov['pipeline'].strip() in page


# ═══════════════════════════════════════ 5. the page

def test_the_page_renders_the_three_pieces(admin_client, box):
    candidate(box, warnings=['a', 'b'])
    html = admin_client.get('/admin/datasets').get_data(as_text=True)
    tab = html[html.index('id="dsOverviewDatasets"'):]
    row = tab[tab.index('data-ds-row="mango"'):tab.index('data-ds-row="eggplant"')]
    # A trained version that is not live is said under its row in the
    # Datasets tab, with the EDA snapshot in its Actions menu.
    assert 'data-ov-line="mango"' in row and 'was trained but is not live' in row
    assert '/admin/ml/version/' in row and 'View EDA' in row
    steps = html[html.index('id="dsOverviewPipeline"'):html.index('id="dsResultsCard"')]
    for key in ('import', 'validation', 'cleaning', 'features', 'eda', 'models', 'forecast'):
        assert 'data-ov-step="%s"' % key in steps


def test_an_idle_page_does_not_poll(admin_client, box):
    html = admin_client.get('/admin/datasets').get_data(as_text=True)
    assert 'id="dsPipelineRoot"' in html
    assert 'data-running="0"' in html


def test_a_running_page_polls(admin_client, box):
    token = pipeline_lock.acquire('train', crop='rice', owner='admin')
    try:
        html = admin_client.get('/admin/datasets').get_data(as_text=True)
        assert 'data-running="1"' in html
    finally:
        pipeline_lock.release(token)


def test_zero_notes_never_renders_a_zero(admin_client, box):
    candidate(box, warnings=[])
    html = admin_client.get('/admin/datasets').get_data(as_text=True)
    assert '0 readiness note' not in html


def test_weather_gets_no_pipeline_pieces(admin_client, box):
    html = admin_client.get('/admin/datasets').get_data(as_text=True)
    assert 'data-pipe-line="weather"' not in html
    assert 'data-pipe-links="weather"' not in html


def test_the_stepper_keeps_one_state_map():
    """stage_style moved into the shared partial; the page must import it rather
    than keep a second copy that could drift."""
    page = io.open(os.path.join(REPO_ROOT, 'templates', 'admin_datasets.html'),
                   encoding='utf-8').read()
    ov = io.open(os.path.join(REPO_ROOT, 'templates', '_ds_overview.html'),
                 encoding='utf-8').read()
    # The overview keeps its one state map; the page keeps none of its own.
    assert 'set stage_style' not in page and 'set step_style' not in page
    assert ov.count('set step_style') == 1


# ═══════════════════════════════════════ 6. the JavaScript

def _js():
    return io.open(os.path.join(REPO_ROOT, 'static', 'js',
                                'admin_datasets.js'), encoding='utf-8').read()


def test_the_js_polls_only_while_running_and_settles_with_one_reload():
    js = _js()
    body = js[js.index('function wirePipelineStatus'):]
    assert "root.dataset.running !== '1'" in body
    assert 'window.location.reload()' in body
    assert 'setInterval' not in body, 'a fixed interval would outlive the run'


def test_the_js_builds_no_card_markup_of_its_own():
    """It swaps in server-rendered fragments; it must not grow a second
    renderer."""
    body = _js()[_js().index('function wirePipelineStatus'):]
    assert 'outerHTML = html.line' in body
    assert 'createElement' not in body


def test_the_js_is_wired_as_its_own_function():
    """The file documents a past bug where a stray return in a shared callback
    silently killed every handler below it."""
    js = _js()
    listener = js[js.rindex("document.addEventListener('DOMContentLoaded'"):]
    assert 'wirePipelineStatus();' in listener


def test_the_module_sandbox_blocks_a_forecast_launch():
    """The forecast muzzle is load-bearing, so it is checked, not trusted."""
    with pytest.raises(AssertionError, match='real FORECAST'):
        fops.subprocess.Popen(['echo', 'hi'])
