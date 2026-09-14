"""The post-invalidation repopulation race, and the invalidation return value.

THE RACE
--------
``prediction_analysis.get_prediction_intelligence`` computes OUTSIDE its lock —
it must, because `_compute` is slow and holding a non-reentrant lock across it
would serialise every reader. That leaves a window:

    reader   reads the row (it still exists), starts computing
    admin                    DELETEs the rows and COMMITs
    admin                    calls invalidate_prediction_caches(crop=...)
    reader   finishes computing and writes its now-stale payload into the cache

The invalidation ran and did everything right; it simply ran before the write it
needed to beat. The result is the exact failure Change 2 was built to prevent —
a deleted prediction still rendering in full — except now an audit row has
already recorded the clear as successful.

The window is the duration of `_compute` (~0.16s measured), and the app is
single-process but THREADED (wsgi.py runs app.run(), which defaults
threaded=True), so concurrent readers are real rather than theoretical.

The fix is a per-crop clear counter: a payload computed before a clear of its
crop is still returned to the one in-flight request that asked for it — that
request read live data and cannot be retracted — but it is never CACHED, so no
later request can see it. Per-crop rather than global on purpose: a global
counter would also invalidate other crops' signatures and break the guarantee
that a Rice clear leaves Mango served from cache.

These tests drive the interleaving deterministically with events rather than
sleeps, so they neither flake nor depend on machine speed.
"""
import threading

import pytest

from app import cache_invalidation as ci
from app import prediction_analysis as pa
from app import research_analysis as ra
from app.db import get_db


_INSERT = """
    INSERT INTO predictions
      (crop_type, barangay, month, temp, tempmax, tempmin, humidity, rainfall,
       growth_stage, predicted_pest, severity, confidence, predicted_by)
    VALUES (?, ?, 7, 29.0, 33.0, 24.0, 82.0, 150.0, 'Heading', ?, 'High',
            91.0, 'admin')
"""


@pytest.fixture
def predictions(app):
    """Own the predictions table for one test, then restore it exactly."""
    conn = get_db()
    cols = [r[1] for r in conn.execute('PRAGMA table_info(predictions)')]
    saved = [tuple(r) for r in conn.execute(
        'SELECT %s FROM predictions' % ', '.join(cols))]
    conn.execute('DELETE FROM predictions')
    conn.commit()

    class _Rows:
        def add(self, crop, barangay, pest):
            conn.execute(_INSERT, (crop, barangay, pest))
            conn.commit()
            return conn.execute('SELECT MAX(id) FROM predictions').fetchone()[0]

        def delete(self, crop):
            conn.execute('DELETE FROM predictions WHERE crop_type = ?', (crop,))
            conn.commit()

        def count(self):
            return conn.execute('SELECT COUNT(*) FROM predictions').fetchone()[0]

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
    pa._cache.clear()
    ra._cache.clear()
    yield
    pa._cache.clear()
    ra._cache.clear()


def _race_a_reader_against(monkeypatch, pid, admin_action):
    """Run `admin_action()` in the window where a reader has computed but not
    yet cached. Returns the reader's own payload.

    The reader is driven by events, so the interleaving is exact rather than
    timing-dependent, and every wait is bounded so a regression fails the test
    instead of hanging the suite.
    """
    computed = threading.Event()
    may_write = threading.Event()
    real_compute = pa._compute

    def blocking_compute(p):
        out = real_compute(p)
        computed.set()
        assert may_write.wait(20), 'the test never released the reader'
        return out

    monkeypatch.setattr(pa, '_compute', blocking_compute)
    pa._cache.clear()

    box = {}

    def reader():
        try:
            box['payload'] = pa.get_prediction_intelligence(pid)
        except BaseException as exc:                        # noqa: BLE001
            box['error'] = exc

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    try:
        assert computed.wait(20), 'the reader never reached _compute'
        admin_action()
    finally:
        may_write.set()
        thread.join(20)

    assert not thread.is_alive(), 'the reader thread did not finish'
    assert 'error' not in box, box.get('error')
    return box.get('payload')


# ── the race ──────────────────────────────────────────────────────────────────

def test_a_concurrent_read_cannot_repopulate_the_cache_after_a_clear(
        predictions, monkeypatch):
    """A reader that started before the commit must not re-cache the deleted row.

    DISCRIMINATOR. On the code before the per-crop counter, the reader's write
    lands after the invalidation and `exists` comes back True for a row the
    database no longer has.
    """
    pid = predictions.add('Rice', 'Central', 'Brown Planthopper')

    def admin_clears_rice():
        predictions.delete('Rice')
        ci.invalidate_prediction_caches(crop='Rice')

    in_flight = _race_a_reader_against(monkeypatch, pid, admin_clears_rice)

    # The in-flight request read live data before the delete; it is allowed to
    # have been answered. What matters is that nothing AFTER it sees that row.
    assert in_flight is not None
    assert predictions.count() == 0, 'the fixture did not actually delete'

    after = pa.get_prediction_intelligence(pid)
    assert after['exists'] is False, (
        'a deleted prediction is still being served from cache after a clear — '
        'the reader repopulated the cache after invalidation ran')
    assert 'Brown Planthopper' not in str(after)


def test_the_race_fix_is_scoped_to_the_cleared_crop(predictions, monkeypatch):
    """Clearing Rice must not stop Mango's in-flight read from caching.

    The counter has to be per-crop. A global one would close the race but also
    make every concurrent read of every other crop uncacheable during a clear,
    quietly turning a cached page into an uncached one.
    """
    predictions.add('Rice', 'Central', 'Brown Planthopper')
    mango_pid = predictions.add('Mango', 'Ibayo', 'Mango Fruit Fly')

    def admin_clears_rice():
        predictions.delete('Rice')
        ci.invalidate_prediction_caches(crop='Rice')

    in_flight = _race_a_reader_against(monkeypatch, mango_pid, admin_clears_rice)

    assert in_flight['exists'] is True
    assert mango_pid in pa._cache, (
        "a Rice clear stopped a concurrent Mango read from caching — the "
        "counter is global when it should be per-crop")
    assert pa.get_prediction_intelligence(mango_pid) is in_flight, (
        'Mango was not served from cache afterwards')


def test_an_uncontended_read_still_caches_normally(predictions, monkeypatch):
    """With no clear in the window, the write proceeds exactly as before.

    Guards against the fix suppressing ordinary cache writes.
    """
    pid = predictions.add('Rice', 'Central', 'Brown Planthopper')

    in_flight = _race_a_reader_against(monkeypatch, pid, lambda: None)

    assert in_flight['exists'] is True
    assert pid in pa._cache, 'an uncontended read failed to cache'


# ── the return value ──────────────────────────────────────────────────────────

def test_invalidate_prediction_caches_reports_what_it_dropped(predictions):
    """The public entry point must return a count, not None.

    DISCRIMINATOR. It returned None before, so a caller had no signal at all to
    check — which is how the race above went unnoticed while writing the probe.
    """
    rice_pid = predictions.add('Rice', 'Central', 'Brown Planthopper')
    predictions.add('Mango', 'Ibayo', 'Mango Fruit Fly')
    pa.get_prediction_intelligence(rice_pid)
    ra.get_research_report()

    dropped = ci.invalidate_prediction_caches(crop='Rice')

    assert dropped is not None, 'invalidate_prediction_caches returned None'
    assert isinstance(dropped, int)
    # 1 prediction payload + 1 research report.
    assert dropped == 2, dropped


def test_invalidate_returns_zero_when_there_was_nothing_cached(predictions):
    """Zero is a legitimate answer, not a failure — nothing was cached.

    Recorded so a caller does not mistake 0 for an error: a crop nobody has
    opened in Prediction Intelligence has no entries to drop.
    """
    predictions.add('Rice', 'Central', 'Brown Planthopper')

    assert ci.invalidate_prediction_caches(crop='Rice') == 0
