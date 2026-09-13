"""Prediction-derived cache invalidation.

WHAT THIS DEFENDS
-----------------
``prediction_analysis._cache`` is keyed on (pid, dataset fingerprints, active
model versions). Deleting a prediction row changes none of those three, so the
signature still matches and the cached payload is returned without the database
being consulted at all. A prediction an administrator has been told was deleted
would keep rendering in full — explanation, OOD note, advice — until the Flask
process restarted.

Nothing deletes prediction rows yet. These tests stand in for that by deleting
directly against the throw-away test database, which is exactly what a future
per-crop clear will do between its export step and its audit write.

THE NEGATIVE TEST IS THE LOAD-BEARING ONE
-----------------------------------------
``test_c2_*`` deliberately asserts the STALE behaviour: delete a row, skip
invalidation, and the deleted prediction is still served. Without it,
``test_c1_*`` could pass for a reason that has nothing to do with invalidation
— if the engine happened to read live on every call, C1 would go green while
the invalidation did nothing at all. C2 proves there is a real cache to
invalidate. It therefore passes both before and after this change, by
construction; C1 is the one that could not pass before it.

SAFETY
------
conftest redirects PESTDSS_DB_PATH to a throw-away database before `app` is
imported and aborts the session if it ever resolves to the real
predictions.db. Rows are snapshotted and restored around every test, and both
module caches are emptied before and after each test so nothing leaks between
them or into the rest of the suite.
"""
import json

import pytest

from app import cache_invalidation as ci
from app import prediction_analysis as pa
from app import research_analysis as ra
from app.db import get_db


_INSERT = """
    INSERT INTO predictions
      (crop_type, barangay, month, temp, tempmax, tempmin, humidity, rainfall,
       growth_stage, predicted_pest, severity, confidence, predicted_by)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'admin')
"""


# ── fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture
def predictions(app):
    """Own the `predictions` table for one test, then put it back exactly.

    Other modules in the suite POST to /predict, so the table is not reliably
    empty at the start of a test and must not be left changed at the end.
    """
    conn = get_db()
    cols = [r[1] for r in conn.execute('PRAGMA table_info(predictions)')]
    saved = [tuple(r) for r in conn.execute(
        'SELECT %s FROM predictions' % ', '.join(cols))]
    conn.execute('DELETE FROM predictions')
    conn.commit()

    class _Rows:
        def add(self, crop, barangay, pest, severity='High', month=7,
                temp=29.0, tempmax=33.0, tempmin=24.0, humidity=82.0,
                rainfall=150.0, growth_stage='Heading', confidence=91.0):
            conn.execute(_INSERT, (crop, barangay, month, temp, tempmax,
                                   tempmin, humidity, rainfall, growth_stage,
                                   pest, severity, confidence))
            conn.commit()
            return conn.execute('SELECT MAX(id) FROM predictions').fetchone()[0]

        def delete(self, pid):
            """Stands in for the delete step of a future Clear Predictions."""
            conn.execute('DELETE FROM predictions WHERE id = ?', (pid,))
            conn.commit()

    try:
        yield _Rows()
    finally:
        conn.execute('DELETE FROM predictions')
        conn.executemany(
            'INSERT INTO predictions (%s) VALUES (%s)'
            % (', '.join(cols), ', '.join('?' * len(cols))), saved)
        conn.commit()
        conn.close()


@pytest.fixture(autouse=True)
def _isolate_caches():
    """Empty both prediction-derived caches around every test in this module."""
    pa._cache.clear()
    ra._cache.clear()
    yield
    pa._cache.clear()
    ra._cache.clear()


def _blob(payload):
    """The whole payload as one searchable string.

    ``ensure_ascii=False`` matters: the explanation bullets carry real Unicode
    (≥, °C, en dashes), and the default would escape them to \\uXXXX so a
    substring taken straight from the payload would never match.
    """
    return json.dumps(payload, default=str, ensure_ascii=False)


# ── C1 — positive ─────────────────────────────────────────────────────────────

def test_c1_invalidation_drops_a_deleted_prediction(predictions):
    """Delete a row, invalidate, and the prediction is genuinely gone."""
    pid = predictions.add('Rice', 'Tortugas', 'Brown Planthopper',
                          humidity=97.5, temp=38.5)

    first = pa.get_prediction_intelligence(pid)
    assert first['exists'] is True
    assert pid in pa._cache, 'the view did not populate the cache'

    # The specific content this prediction produced, not just its row count.
    blob = _blob(first)
    assert 'Brown Planthopper' in blob
    assert first['sections']['explanation']['bullets'], 'no explanation bullets'
    explanation_bullet = first['sections']['explanation']['bullets'][0]
    ood_note = first['sections']['confidence'].get('ood_note')
    advice = first['sections']['decision']['recommendations'][0]
    assert explanation_bullet in blob and advice in blob

    # Steps 3 and 4: the row goes, then the cache is told.
    predictions.delete(pid)
    ci.invalidate_prediction_caches(crop='Rice')

    after = pa.get_prediction_intelligence(pid)
    after_blob = _blob(after)

    assert after['exists'] is False
    assert after.get('error') == 'Prediction not found.'
    assert 'Brown Planthopper' not in after_blob
    assert explanation_bullet not in after_blob, 'the explanation survived'
    assert advice not in after_blob, 'the advice survived'
    if ood_note:
        assert ood_note not in after_blob, 'the OOD note survived'


# ── C2 — negative (the one that proves C1 is not passing by accident) ─────────

def test_c2_without_invalidation_a_deleted_prediction_is_still_served(
        predictions):
    """No invalidation: the engine keeps serving the deleted prediction.

    This asserts the BUG, on purpose. It is what establishes that the cache is
    real and that C1's result is caused by the invalidation rather than by the
    engine reading live.
    """
    pid = predictions.add('Rice', 'Tortugas', 'Brown Planthopper',
                          humidity=97.5, temp=38.5)

    first = pa.get_prediction_intelligence(pid)
    assert first['exists'] is True
    explanation_bullet = first['sections']['explanation']['bullets'][0]
    advice = first['sections']['decision']['recommendations'][0]

    predictions.delete(pid)
    # Step 4 deliberately skipped — no invalidation call.

    after = pa.get_prediction_intelligence(pid)
    after_blob = _blob(after)

    assert after['exists'] is True, (
        'the engine re-read the database on its own; there is no cache here to '
        'invalidate and C1 would prove nothing')
    assert after is first, 'not served from cache'
    assert 'Brown Planthopper' in after_blob
    assert explanation_bullet in after_blob
    assert advice in after_blob

    # And the database really is empty — the content above is cached, not live.
    conn = get_db()
    remaining = conn.execute('SELECT COUNT(*) FROM predictions '
                             'WHERE id = ?', (pid,)).fetchone()[0]
    conn.close()
    assert remaining == 0


# ── C3 — the Research Validation report ──────────────────────────────────────

def test_c3_research_report_cache_is_dropped(predictions):
    """The composed research report is cleared by the same call."""
    predictions.add('Rice', 'Central', 'Rice Blast')

    report = ra.get_research_report()
    assert 'report' in ra._cache, 'the report did not cache'
    assert ra.get_research_report() is report, 'not served from cache'

    ci.invalidate_prediction_caches()

    assert 'report' not in ra._cache, 'the research report survived'
    assert ra.get_research_report() is not report, 'a stale report came back'


# ── C4 — crop scoping ─────────────────────────────────────────────────────────

def test_c4_crop_scoped_invalidation_leaves_other_crops_cached(predictions):
    """Invalidating Rice must not disturb Mango.

    Mango is checked by object identity rather than equality: an equality check
    would also pass if Mango had been silently dropped and recomputed to the
    same value, which is exactly the failure this test exists to catch.
    """
    rice_pid = predictions.add('Rice', 'Central', 'Brown Planthopper')
    mango_pid = predictions.add('Mango', 'Ibayo', 'Mango Fruit Fly',
                                month=3, growth_stage='Flowering')

    rice_first = pa.get_prediction_intelligence(rice_pid)
    mango_first = pa.get_prediction_intelligence(mango_pid)
    assert rice_first['exists'] is True and mango_first['exists'] is True
    assert set(pa._cache) == {rice_pid, mango_pid}

    # The crop is recorded on each entry — that is what makes scoping possible.
    assert pa._cache[rice_pid][1] == 'Rice'
    assert pa._cache[mango_pid][1] == 'Mango'

    dropped = ci.clear_prediction_intelligence_cache(crop='Rice')

    assert dropped == 1, 'expected exactly the one Rice entry to go'
    assert rice_pid not in pa._cache, 'Rice was not invalidated'
    assert mango_pid in pa._cache, 'Mango was invalidated by a Rice-scoped call'
    assert pa.get_prediction_intelligence(mango_pid) is mango_first, (
        'Mango was recomputed — a crop-scoped clear silently dropped it')


def test_c4b_crop_scoping_is_case_insensitive(predictions):
    pid = predictions.add('Eggplant', 'Tenejero',
                          'Eggplant Fruit and Shoot Borer',
                          month=5, growth_stage='Fruiting')
    pa.get_prediction_intelligence(pid)
    assert pa._cache

    assert ci.clear_prediction_intelligence_cache(crop='eggplant') == 1
    assert pid not in pa._cache


def test_c4c_unknown_crop_drops_nothing(predictions):
    pid = predictions.add('Rice', 'Central', 'Rice Blast')
    pa.get_prediction_intelligence(pid)

    assert ci.clear_prediction_intelligence_cache(crop='Sorghum') == 0
    assert pid in pa._cache, 'an unrelated crop name dropped a live entry'


# ── C5 — the full clear ───────────────────────────────────────────────────────

def test_c5_unscoped_invalidation_clears_every_crop(predictions):
    rice_pid = predictions.add('Rice', 'Central', 'Brown Planthopper')
    mango_pid = predictions.add('Mango', 'Ibayo', 'Mango Fruit Fly',
                                month=3, growth_stage='Flowering')
    pa.get_prediction_intelligence(rice_pid)
    pa.get_prediction_intelligence(mango_pid)
    ra.get_research_report()
    assert len(pa._cache) == 2 and ra._cache

    ci.invalidate_prediction_caches()

    assert pa._cache == {}
    assert ra._cache == {}


# ── Contract guards ───────────────────────────────────────────────────────────

def test_dataset_and_model_caches_are_not_disturbed(predictions, monkeypatch):
    """A prediction row change touches no dataset, estimator or forecast.

    Clearing those too would be a silent performance regression on every page
    that reads them, so the boundary is asserted rather than assumed.
    """
    called = []
    monkeypatch.setattr(ci, 'clear_analytics_caches',
                        lambda: called.append('analytics'))
    monkeypatch.setattr(ci, 'clear_model_caches',
                        lambda: called.append('model'))
    monkeypatch.setattr(ci, 'clear_forecast_package_cache',
                        lambda crop=None: called.append('forecast'))

    ci.invalidate_prediction_caches(crop='Rice')

    assert called == [], 'prediction invalidation reached beyond its own caches'


def test_invalidation_never_raises_when_nothing_is_loaded(monkeypatch):
    """Total, like every other path in this module.

    Invalidation runs at the end of a completed, verified mutation; a failure
    to clear a cache must not turn that into an error response.
    """
    monkeypatch.setattr(ci, '_PREDICTION_ANALYSIS_ALIASES', ('not.loaded',))
    monkeypatch.setattr(ci, '_RESEARCH_ANALYSIS_ALIASES', ('also.not.loaded',))

    assert ci.clear_prediction_intelligence_cache() == 0
    assert ci.clear_research_report_cache() == 0
    ci.invalidate_prediction_caches(crop='Rice')      # must not raise


def test_clearing_does_not_hold_the_engine_lock_during_recompute(predictions):
    """The engine lock is non-reentrant, so clearing must not recompute.

    Acquiring `_lock` here and then clearing would deadlock if the clear path
    ever took the same lock while holding it. Asserting the lock is free
    immediately after a clear is the cheap standing check that the clear
    released it and did no work underneath it.
    """
    pid = predictions.add('Rice', 'Central', 'Brown Planthopper')
    pa.get_prediction_intelligence(pid)

    ci.clear_prediction_intelligence_cache(crop='Rice')

    acquired = pa._lock.acquire(blocking=False)
    try:
        assert acquired, 'the engine lock was still held after a clear'
    finally:
        if acquired:
            pa._lock.release()
