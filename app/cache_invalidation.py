"""Runtime cache invalidation — one place, both module identities.

WHY THIS MODULE EXISTS
----------------------
``src/`` has no ``__init__.py`` and is also inserted on ``sys.path`` (see
``app/routes.py``), so the same source file can be imported under TWO different
module names, producing TWO independent module objects with TWO independent sets
of cache globals:

    app/routes.py            -> ``import analytics``          (module 'analytics')
    app/forecast_ops.py      -> ``from src import analytics`` (module 'src.analytics')
    app/forecast_sections.py -> ``from src import analytics``
    src/forecasting.py       -> ``from src import analytics``  (build_series)

``analytics is src.analytics`` is False. Before this module existed, both
``datasets._invalidate_caches()`` and ``mlops._clear_prediction_caches()`` did a
bare ``import analytics`` and cleared only the top-level copy — so after a
dataset import the public pages refreshed but Forecast Model Management kept
serving the pre-import series, month counts and provenance until the Flask
process was restarted.

Rather than force a repo-wide import-path refactor (which would touch every
forecast module), this helper clears the caches on EVERY loaded alias of each
module. It is deliberately:

  * ``sys.modules``-only — it never imports a module that is not already loaded.
    A module that was never imported cannot be holding a stale cache, and
    importing pandas-heavy modules just to clear nothing would be wasteful.
  * total — it never raises. Cache invalidation runs at the end of a successful
    mutation; a failure to clear a cache must not turn a completed, verified
    dataset write into an error response.

If the import paths are ever unified, delete the alias tuples below and this
module keeps working unchanged.
"""
import contextlib
import sys

#: Every name under which src/analytics.py may be loaded.
_ANALYTICS_ALIASES = ('analytics', 'src.analytics')

#: Every name under which src/predict_crops.py may be loaded.
_PREDICT_CROPS_ALIASES = ('predict_crops', 'src.predict_crops')

#: The prediction-derived engines. Unlike the two tuples above these have
#: exactly ONE identity each: they live under app/, which has an __init__.py,
#: and only src/ is ever placed on sys.path. They are spelled as alias tuples
#: anyway so they go through the same _loaded() path as everything else here —
#: and so that moving either module would be a one-line change rather than a
#: rewrite.
_PREDICTION_ANALYSIS_ALIASES = ('app.prediction_analysis',)
_RESEARCH_ANALYSIS_ALIASES = ('app.research_analysis',)

#: Module-level cache globals in analytics.py that a data change invalidates.
_ANALYTICS_CACHES = ('_crop_records_cache', '_crop_provenance_cache',
                     '_weather_hum_cache')


def _loaded(aliases):
    """Yield the already-imported module objects for the given names.

    Deduplicated by identity: if a future refactor makes both aliases resolve to
    the same object, it is cleared once rather than twice.
    """
    seen = []
    for name in aliases:
        mod = sys.modules.get(name)
        if mod is not None and not any(mod is s for s in seen):
            seen.append(mod)
    return seen


def clear_analytics_caches():
    """Null the descriptive-analytics caches on every loaded alias.

    Returns the number of module objects touched (used by the regression tests
    to prove both copies were reached, not just the first one found).
    """
    n = 0
    for mod in _loaded(_ANALYTICS_ALIASES):
        for attr in _ANALYTICS_CACHES:
            if hasattr(mod, attr):
                try:
                    setattr(mod, attr, None)
                except Exception:                           # noqa: BLE001
                    continue
        n += 1
    return n


def clear_model_caches():
    """Drop the lazily-cached crop model artifacts on every loaded alias.

    Rice needs no equivalent: ``src.predict._load_models()`` re-reads its .pkl
    files on every call, so a retrained Rice model is live immediately.
    """
    n = 0
    for mod in _loaded(_PREDICT_CROPS_ALIASES):
        cache = getattr(mod, '_CACHE', None)
        if isinstance(cache, dict):
            try:
                cache.clear()
            except Exception:                               # noqa: BLE001
                continue
        n += 1
    return n


def clear_forecast_package_cache(crop=None):
    """Drop the cached approved-forecast package(s).

    Called after a dataset change so the page recomputes ``stale`` and starts
    disclosing that the projection came from the previous approved dataset
    version — the approved forecast itself deliberately stays live.
    """
    try:
        from app import forecast_active
        forecast_active.invalidate(crop)
        return True
    except Exception:                                       # noqa: BLE001
        return False


def _cache_lock(mod):
    """The module's cache lock, or a no-op when it has none.

    analytics/predict_crops guard nothing; the two prediction engines guard
    their caches with a threading.Lock. Clearing under that lock is what keeps
    a concurrent request from reading a half-cleared dict.
    """
    lock = getattr(mod, '_lock', None)
    return lock if lock is not None else contextlib.nullcontext()


def clear_prediction_intelligence_cache(crop=None):
    """Drop cached Prediction-Intelligence payloads. Returns entries dropped.

    ``crop=None`` drops every entry; a crop name drops only that crop's,
    matched case-insensitively against the crop recorded in each entry (see
    ``prediction_analysis.get_prediction_intelligence`` for the entry shape).

    WHY THIS IS NEEDED AT ALL
    -------------------------
    That cache is keyed on (pid, dataset fingerprints, active model versions).
    Deleting a prediction row changes none of the three, so without this the
    signature still matches and a deleted prediction keeps rendering in full —
    explanation, confidence, advice — until the process restarts. The system
    would be asserting something is still true after an administrator was told
    it was deleted.

    LOCKING: the engine's `_lock` is non-reentrant. This function only mutates
    the dict inside it and never triggers a recomputation, so it cannot
    deadlock against ``get_prediction_intelligence``, which holds the same lock
    only around its own read and write. Callers must not hold that lock.
    """
    dropped = 0
    for mod in _loaded(_PREDICTION_ANALYSIS_ALIASES):
        cache = getattr(mod, '_cache', None)
        if not isinstance(cache, dict):
            continue
        note = getattr(mod, '_note_cleared', None)
        try:
            with _cache_lock(mod):
                # The bump happens in the SAME critical section as the clear, so
                # a reader that is mid-computation sees both together and skips
                # its write instead of repopulating what we just emptied.
                if callable(note):
                    note(crop)      # the engine normalises the key itself
                if crop is None:
                    dropped += len(cache)
                    cache.clear()
                    continue
                target = str(crop).casefold()
                doomed = [pid for pid, entry in cache.items()
                          if isinstance(entry, tuple) and len(entry) == 3
                          and entry[1] is not None
                          and str(entry[1]).casefold() == target]
                for pid in doomed:
                    cache.pop(pid, None)
                dropped += len(doomed)
        except Exception:                                   # noqa: BLE001
            continue
    return dropped


def clear_research_report_cache():
    """Drop the composed Research Validation report. Returns entries dropped.

    This one already self-invalidates — its signature carries
    ``_prediction_count()``, so any deletion changes it. Cleared explicitly all
    the same: a caller should not have to reason about why COUNT(*) happens to
    rescue it, and that reasoning stops holding the moment the signature is
    edited.
    """
    dropped = 0
    for mod in _loaded(_RESEARCH_ANALYSIS_ALIASES):
        cache = getattr(mod, '_cache', None)
        if not isinstance(cache, dict):
            continue
        try:
            with _cache_lock(mod):
                dropped += len(cache)
                cache.clear()
        except Exception:                                   # noqa: BLE001
            continue
    return dropped


def invalidate_prediction_caches(crop=None):
    """Full invalidation after prediction ROWS are added or removed.

    Pass the crop when a change was scoped to one (what a per-crop clear
    needs); omit it to drop everything. Dataset, model and forecast caches are
    deliberately untouched: deleting a prediction record changes no dataset, no
    estimator and no approved forecast.

    Returns the TOTAL number of cache entries dropped across both engines, so a
    caller has something to record. Read it as information, not as a health
    check: **zero is a perfectly normal result** — it means nothing was cached
    for that crop, which is the usual state unless somebody had the Prediction
    Intelligence page open. A failure cannot be distinguished from an idle
    cache by this number, and nothing should try.
    """
    return (clear_prediction_intelligence_cache(crop)
            + clear_research_report_cache())


def invalidate_dataset_caches():
    """Full invalidation after a managed dataset is imported, added to, edited
    or deleted from. Analytics + crop models + approved-forecast packages."""
    clear_analytics_caches()
    clear_model_caches()
    clear_forecast_package_cache()


def invalidate_model_caches():
    """Invalidation after a training / pipeline run.

    Also clears the analytics caches because pipeline tasks (preprocessing,
    feature engineering) can rewrite the very CSVs analytics reads. The approved
    forecast package is left alone: training a classifier changes no dataset, so
    no forecast becomes stale.
    """
    clear_analytics_caches()
    clear_model_caches()
