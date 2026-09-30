"""Score per pest / severity level against 0.5 (app/class_scores.py), the
evaluation fields it reads, and its card on Dataset Management.

The live reports are only read. The two evaluation writers are exercised on
small fakes in memory -- nothing here trains a model or writes models/.
"""
import os
import sys

import numpy as np
import pytest

from app import class_scores as cs

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, 'src'))


class TestPerClass:
    def test_scores_and_the_line(self):
        block = {'confusion_matrix': [[8, 2, 0],      # A: 8 of 10 caught
                                      [3, 3, 4],      # B: 3 of 10, mostly taken for C
                                      [0, 0, 1]],     # C: rare
                 'class_names': ['A', 'B', 'C'], 'accuracy': 0.57}
        out = cs.per_class(block)
        a, b, c = out['classes']
        assert a['recall'] == 0.8 and a['precision'] == round(8 / 11, 3) and a['passes']
        assert b['recall'] == 0.3 and not b['passes']
        assert b['reason'] == ('confused', {'with': 'C', 'n': 4, 'of': 10})
        assert c['recall'] == 1.0 and c['precision'] == 0.2 and not c['passes']
        assert c['reason'] == ('rare', {'n': 1, 'total': 21})
        assert out['passing'] == 1 and out['count'] == 3 and out['test_cases'] == 21

    def test_both_recall_and_precision_must_reach_half(self):
        block = {'confusion_matrix': [[5, 5], [0, 10]], 'class_names': ['A', 'B']}
        a, b = cs.per_class(block)['classes']
        assert a['recall'] == 0.5 and a['precision'] == 1.0 and a['passes']
        assert b['recall'] == 1.0 and round(b['precision'], 3) == 0.667 and b['passes']

    def test_class_never_predicted(self):
        block = {'confusion_matrix': [[4, 0], [3, 0]], 'class_names': ['A', 'B']}
        b = cs.per_class(block)['classes'][1]
        assert b['precision'] is None and b['recall'] == 0.0 and not b['passes']

    def test_names_must_match_the_matrix(self):
        assert cs.per_class({'confusion_matrix': [[1, 0], [0, 1]]}, ['A', 'B', 'C']) is None
        assert cs.per_class({'confusion_matrix': [[1, 0], [0, 1]]}) is None
        assert cs.per_class({'confusion_matrix': [[1, 0], [0, 1]]}, ['A', 'B'])['count'] == 2

    def test_own_names_win_over_the_fallback(self):
        block = {'confusion_matrix': [[1, 0], [0, 1]], 'class_names': ['X', 'Y']}
        assert [c['name'] for c in cs.per_class(block, ['A', 'B'])['classes']] == ['X', 'Y']


class TestLiveReports:
    def test_every_deployed_model_is_listed(self):
        models = cs.all_models()
        labels = {m['label'] for m in models}
        if not labels:
            pytest.skip('no evaluation reports in models/')
        assert 'Rice — pests & diseases' in labels and 'Rice — severity' in labels
        for m in models:
            if m['scores']:
                assert m['scores']['count'] == len(m['scores']['classes'])
                assert all(0 <= c['recall'] <= 1 for c in m['scores']['classes']
                           if c['recall'] is not None)
        s = cs.summary(models)
        assert 0 <= s['passing'] <= s['count']


class TestEvaluationWriters:
    class _Stub:
        """A 'model' that predicts class 0 for everything."""
        def predict(self, X):
            return np.zeros(len(X), dtype=int)

    def test_rice_evaluation_keeps_every_class(self):
        from evaluate_model import _compute_metrics
        y = np.array([0, 0, 1, 1])                   # class 2 absent from this test
        out = _compute_metrics(self._Stub(), np.zeros((4, 1)), y, label='t',
                               class_names=['A', 'B', 'C'])
        assert out['class_names'] == ['A', 'B', 'C']
        assert np.array(out['confusion_matrix']).shape == (3, 3)
        assert cs.per_class(out)['count'] == 3

    def test_crop_evaluation_keeps_every_class(self):
        from train_crop_rf import _heldout
        y = np.array([0, 1, 1, 0])
        out = _heldout(self._Stub(), np.zeros((4, 1)), y, ['Low', 'Moderate', 'High'])
        assert out['class_names'] == ['Low', 'Moderate', 'High']
        assert np.array(out['confusion_matrix']).shape == (3, 3)
        legacy = _heldout(self._Stub(), np.zeros((4, 1)), y)
        assert 'class_names' not in legacy


class TestPage:
    def test_card_on_dataset_management(self, admin_client):
        html = admin_client.get('/admin/datasets').get_data(as_text=True)
        assert html.count('id="mlScoresPanel"') == 1
        if 'id="classScoresCard"' not in html:
            pytest.skip('no evaluation reports in models/')
        card = html.split('id="classScoresCard"')[1].split('id="versionsCard"')[0]
        assert 'Rice — pests &amp; diseases' in card
        assert 'pass 0.5' in card

    def test_panel_route_serves_the_same_cards(self, admin_client):
        r = admin_client.get('/admin/datasets/model-scores-panel')
        assert r.status_code == 200
        body = r.get_data(as_text=True)
        assert body.count('id="mlScoresPanel"') == 1 and '<html' not in body.lower()

    def test_panel_route_is_admin_only(self, staff_client):
        r = staff_client.get('/admin/datasets/model-scores-panel')
        assert r.status_code in (302, 403)

    def test_a_failure_never_breaks_the_page(self, admin_client, monkeypatch):
        def boom():
            raise RuntimeError('nope')
        monkeypatch.setattr(cs, 'all_models', boom)
        r = admin_client.get('/admin/datasets')
        html = r.get_data(as_text=True)
        assert r.status_code == 200 and 'id="classScoresCard"' not in html
        assert 'id="metricsCard"' in html

    def test_the_page_redraws_the_cards_after_a_run(self):
        js = open(os.path.join(REPO, 'static', 'js', 'admin_ml.js'), encoding='utf-8').read()
        ready = js.split('async function refreshReadiness()')[1].split('\n  }\n')[0]
        assert 'refreshScores();' in ready
        assert "fetch('/admin/datasets/model-scores-panel'" in js
