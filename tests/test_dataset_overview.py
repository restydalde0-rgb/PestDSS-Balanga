"""The one-pipeline overview of Dataset Management (app/dataset_overview.py)
and the cleaning breakdown it shows (dataset_validation._corrections).

Pure functions on small fakes; the batch file goes to tmp_path. Nothing here
imports, trains or reads a live model.
"""
import pandas as pd
import pytest

from app import dataset_overview as ov
from app import dataset_validation as dv
from app import datasets as ds


# ── What cleaning changed ────────────────────────────────────────────────────

def test_corrections_name_each_kind_and_column():
    original = pd.DataFrame({'Pest': [' Stem Borer', 'stem borer', 'Stem Borer'],
                             'Month': ['March', '4', '5'],
                             'temp': ['25', '26.5', '27'],
                             'note': ['a ', 'b', 'c']})
    work = pd.DataFrame({'Pest': ['Stem Borer', 'Stem Borer', 'Stem Borer'],
                         'Month': [3.0, 4.0, 5.0],
                         'temp': [25.0, 26.5, 27.0],
                         'note': ['a', 'b', 'c']})
    numeric = {'Month': (1, 12, ''), 'temp': (0, 60, '')}
    kept = pd.Series([True, True, True]).values
    out = {c['kind']: c for c in dv._corrections(original, work, kept, numeric, False)}
    assert out['spaces']['columns'] == {'Pest': 1, 'note': 1}
    assert out['labels']['columns'] == {'Pest': 1}
    assert out['months']['columns'] == {'Month': 1}
    assert out['numbers']['columns'] == {'Month': 2, 'temp': 2}   # 4 -> 4.0, 25 -> 25.0
    assert [c['kind'] for c in dv._corrections(original, work, kept, numeric, False)] == \
        ['spaces', 'labels', 'months', 'numbers']


def test_rejected_rows_are_not_counted_as_cleaned():
    original = pd.DataFrame({'note': [' x', ' y']})
    work = pd.DataFrame({'note': ['x', 'y']})
    out = dv._corrections(original, work, pd.Series([True, False]).values, {}, False)
    assert out == [{'kind': 'spaces', 'cells': 1, 'columns': {'note': 1}}]


def test_the_import_summary_carries_the_breakdown():
    raw = pd.read_csv(ds.DATASETS['mango']['path'], dtype=str, keep_default_na=False).head(5)
    raw.loc[0, 'Pest'] = ' ' + raw.loc[0, 'Pest'].upper()
    _, _, summary = dv.clean_and_validate('mango', raw)
    kinds = {c['kind']: c for c in summary['corrections']}
    assert kinds['labels']['columns'] == {'Pest': 1}


def test_cleaning_lines_for_the_page():
    lines = ov._cleaning({'corrections': [
        {'kind': 'numbers', 'cells': 7, 'columns': {'temp': 2, 'humidity': 5}}]})
    assert lines[0]['text'].startswith('numbers written the same way')
    assert lines[0]['columns'] == 'humidity (5), temp (2)'
    assert ov._cleaning({}) == []


# ── The last import ──────────────────────────────────────────────────────────

def test_batch_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr(ds, 'STATE_DIR', str(tmp_path / 'state'))
    assert ov.last_batch() is None
    ov.record_batch([('rice', 'r.csv'), ('weather', 'w.csv')], 'admin')
    b = ov.last_batch()
    assert b['keys'] == ['rice', 'weather'] and b['by'] == 'admin'
    assert b['files'][0] == {'key': 'rice', 'filename': 'r.csv'}


# ── One crop's state, and the strip ──────────────────────────────────────────

def _view(key, cls='succeeded', fc='succeeded', at='2026-10-07T14:00:00', why=None):
    return {'key': key, 'outcomes': [
        {'system': 'classifier', 'state': cls, 'text': 'model text', 'at': at, 'why': why or []},
        {'system': 'forecast', 'state': fc, 'text': 'forecast text', 'at': at, 'why': []}],
        'stages': [], 'links': []}


def test_a_crop_whose_turn_has_not_come_is_waiting():
    batch = {'at': '2026-10-07T15:00:00', 'keys': ['rice', 'mango']}
    holder = {'crop': 'rice'}
    state = ov._crop_state(_view('mango'), batch, holder, 'classifier')
    assert state[0] == 'waiting'
    # Its run finished after the import started: it is done, not waiting.
    done = ov._crop_state(_view('mango', at='2026-10-07T15:02:00'), batch, holder, 'classifier')
    assert done[0] == 'succeeded'
    # No pipeline running: never "waiting".
    assert ov._crop_state(_view('mango'), batch, None, 'classifier')[0] == 'succeeded'


def test_a_running_crop_and_its_forecast():
    v = _view('rice', cls='running', fc='running')
    assert ov._crop_state(v, None, {'crop': 'rice'}, 'classifier')[0] == 'running'
    assert ov._crop_state(v, None, {'crop': 'rice'}, 'forecast')[0] == 'waiting'


def test_reasons_travel_with_the_state():
    v = _view('rice', cls='blocked', why=['Rice Blast has 1 row'])
    assert ov._crop_state(v, None, None, 'classifier')[3] == ['Rice Blast has 1 row']


def _rows(**states):
    base = dict(in_batch=True, is_crop=True, uploaded=10, rejected=0, cleaned=2,
                duplicates=1, eda_state='done', forecast_state='succeeded')
    rows = []
    for key, st in states.items():
        r = dict(base, key=key, label='%s Training Dataset' % key.title(), model_state=st)
        rows.append(r)
    rows.append(dict(base, key='weather', label='Weather Dataset', is_crop=False,
                     model_state=None, eda_state=None, forecast_state=None))
    return rows


def _step(steps, key):
    return next(s for s in steps if s['key'] == key)


def test_the_strip_after_a_clean_import():
    batch = {'at': 'x', 'at_label': 'Oct 07', 'keys': ['rice', 'mango', 'eggplant', 'weather']}
    steps = ov.steps(_rows(rice='succeeded', mango='succeeded', eggplant='succeeded'), batch, None)
    assert [s['key'] for s in steps] == list(ov.STEP_KEYS)
    assert all(s['state'] == 'done' for s in steps)
    assert _step(steps, 'import')['detail'].startswith('4 files')
    assert _step(steps, 'validation')['detail'] == '40 rows checked · 0 rejected'
    assert _step(steps, 'cleaning')['detail'] == '8 rows cleaned · 4 duplicates removed'
    assert _step(steps, 'models')['detail'] == '3 models live.'


def test_the_strip_while_the_second_crop_trains():
    batch = {'at': 'x', 'at_label': '', 'keys': ['rice', 'mango', 'eggplant']}
    rows = _rows(rice='succeeded', mango='running', eggplant='waiting')
    steps = ov.steps(rows, batch, {'crop': 'mango'})
    m = _step(steps, 'models')
    assert m['state'] == 'running' and m['detail'] == 'Training Mango now (2 of 3).'


def test_the_strip_names_a_blocked_crop():
    batch = {'at': 'x', 'at_label': '', 'keys': ['rice', 'mango']}
    rows = [r for r in _rows(rice='blocked', mango='succeeded') if r['key'] != 'weather']
    m = _step(ov.steps(rows, batch, None), 'models')
    assert m['state'] == 'warning' and m['detail'] == '1 of 2 live; not for Rice.'


def test_before_any_import_everything_is_pending():
    steps = ov.steps([], None, None)
    assert all(s['state'] == 'pending' for s in steps)


def test_accuracy_is_read_per_crop(monkeypatch):
    from app import mlops
    monkeypatch.setattr(mlops, 'current_metrics', lambda: [
        ('Rice — Pest Model (Decision Tree)', {'accuracy': 0.55}),
        ('Rice — Severity Model (Random Forest)', {'accuracy': 0.63}),
        ('Mango — Pest Model (Random Forest)', {'accuracy': 0.97})])
    assert ov._accuracy() == {'rice': {'pest': 0.55, 'severity': 0.63}, 'mango': {'pest': 0.97}}


def test_build_never_breaks_on_a_bad_source(monkeypatch):
    from app import pipeline_view
    monkeypatch.setattr(pipeline_view, 'all_views', lambda: 1 / 0)
    out = ov.build()
    assert len(out['rows']) == len(ds.DATASETS) and out['steps']


def test_the_page_script_repaints_the_overview_while_running():
    import os
    js = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           'static', 'js', 'admin_datasets.js'), encoding='utf-8').read()
    assert 'function swapOverview' in js and 'swapOverview(payload.overview)' in js
    body = js[js.index('function swapOverview'):js.index('function swap(key')]
    assert "'dsOverviewPipeline'" in body and "'dsOverviewResults'" in body
    # Remove Dataset buttons are repainted too, so their handler is delegated.
    assert "ev.target.closest('.ds-remove-btn')" in js
