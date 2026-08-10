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
import sys

#: Every name under which src/analytics.py may be loaded.
_ANALYTICS_ALIASES = ('analytics', 'src.analytics')

#: Every name under which src/predict_crops.py may be loaded.
_PREDICT_CROPS_ALIASES = ('predict_crops', 'src.predict_crops')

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
