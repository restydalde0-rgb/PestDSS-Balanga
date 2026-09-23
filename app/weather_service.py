"""
weather_service.py
------------------
The single orchestration seam between the Predict page and the weather
providers.

WHY A SEAM
----------
The route must never care which provider answered, and must never break when
one fails. ``get_weather()`` therefore:

  * normalizes both providers onto ONE contract,
  * rounds every value to the precision of the form fields,
  * and owns graceful failure -- it returns ``{'ok': False, 'error': ...,
    'fallback': 'manual'}`` for ANY provider problem and never raises to the
    caller.

Because a failure degrades to Manual entry, a prediction can always be made:
the DSS never depends on the network.

RESEARCH INTEGRITY
------------------
This module produces form pre-fill values and provenance metadata only. It is
not imported by any training, evaluation or prediction code, and the weather
mode is never handed to a model. See ``app/weather_providers.py``.

CONTRACT
--------
Success::

    {'ok': True,
     'values': {'temp': .., 'tempmax': .., 'tempmin': .., 'humidity': ..,
                'rainfall': .. or None},
     'meta':   {'weather_source', 'weather_mode', 'provider',
                'weather_retrieved_at', 'weather_reference_date',
                'weather_reference_year', 'weather_reference_month',
                'rainfall_aggregation_type', 'rainfall_period_start',
                'rainfall_period_end', 'rainfall_is_partial',
                'reference_label', 'notes': [...]}}

Failure::

    {'ok': False, 'error': '<friendly message>', 'fallback': 'manual'}
"""

from app.weather_providers import (
    HistoricalProvider,
    VisualCrossingProvider,
    WeatherProviderError,
    VALUE_FIELDS,
)

# Modes the UI may request. 'manual' is handled entirely in the browser (the
# user types the values) and is never routed to a provider.
#: 'current' (live Visual Crossing retrieval) was removed from the Predict
#: form. The adapter itself is left in app/weather_providers.py, unreferenced,
#: pending a separate decision; dropping the mode here is what makes it
#: unreachable -- get_weather('current') now returns the ordinary friendly
#: refusal rather than calling out to the network.
SUPPORTED_MODES = ('historical',)

# The five form fields are all shown to one decimal place.
_PRECISION = 1

_HISTORICAL = HistoricalProvider()
_CURRENT    = VisualCrossingProvider()


def available_years() -> list:
    """Years the Historical mode may offer -- exactly those FULLY covered by
    the current training dataset.

    Strictly bounded by the file so the UI can never request a year for which
    no validated record exists.
    """
    return _HISTORICAL.available_years()


def _round_values(values: dict) -> dict:
    """Round to the form's precision; keep ``None`` (blank field) as ``None``."""
    out = {}
    for field in VALUE_FIELDS:
        v = values.get(field)
        out[field] = None if v is None else round(float(v), _PRECISION)
    return out


def _fail(message: str) -> dict:
    return {'ok': False, 'error': message, 'fallback': 'manual'}


def get_weather(mode: str, **kwargs) -> dict:
    """Retrieve pre-fill weather for ``mode``; never raises.

    ``mode='current'``     -> kwargs: ``reference_date='YYYY-MM-DD'``
    ``mode='historical'``  -> kwargs: ``year=int, month=int``
    """
    mode = (mode or '').strip().lower()
    if mode not in SUPPORTED_MODES:
        return _fail(
            'Unknown weather source. Please enter the values manually.'
        )

    provider = _CURRENT if mode == 'current' else _HISTORICAL

    try:
        raw = provider.fetch(**kwargs)
    except WeatherProviderError as exc:
        return _fail(str(exc))
    except Exception as exc:                    # defensive: never break Predict
        return _fail(
            f'Weather data could not be retrieved ({exc}). Please enter the '
            f'values manually.'
        )

    return {
        'ok':     True,
        'values': _round_values(raw['values']),
        'meta':   raw['meta'],
    }
