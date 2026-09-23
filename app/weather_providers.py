"""
weather_providers.py
--------------------
Weather retrieval providers for the Predict page's optional "pre-fill" input
methods.

SCOPE / RESEARCH INTEGRITY
--------------------------
Nothing in this module is part of the machine-learning pipeline. A provider
only produces five NUMBERS that are written into an editable HTML form which
the user still reviews and submits by hand. The models, their feature
contract (``feature_engineering.build_inference_row``) and the ``predict*()``
signatures are untouched, and the weather MODE is never passed to any
predictor. The provider output is therefore convenience + provenance
metadata, never a model input path.

PROVIDERS
---------
``HistoricalProvider``
    Reads the project's own ``data/raw/weather_data.csv`` (132 rows,
    Year 2014-2024 x Month). That file is already in the model's exact scale:
    degrees Celsius and MONTHLY TOTAL millimetres of rain (real NASA POWER
    daily observations aggregated by ``src/build_weather_dataset.py`` and
    validated against the PAGASA CLIMAP normals). Strict: a (year, month) that
    is not in the file is an error -- there is NO PAGASA fallback and no
    silent substitution.

``VisualCrossingProvider``
    Live retrieval from the Visual Crossing Timeline API, chosen because it
    matches the provenance of the existing ``data/raw/Weather Data.csv``. Uses
    the standard-library ``urllib`` (the same approach as
    ``src/fetch_nasa_power.py``) so the project gains NO new dependency. The
    API key is read from the ``VISUAL_CROSSING_API_KEY`` environment variable,
    server-side only.

RAINFALL (the critical scale question)
--------------------------------------
Rainfall is the #1 Rice-severity feature and the models were trained on
MONTHLY TOTALS. A single day's rain must therefore never land in that field.
    * Historical -> the CSV's monthly total, used as-is.
    * Current    -> the SUM of daily precipitation from the 1st of the selected
                    month up to the selected date (month-to-date), labelled as
                    a partial-month total in the UI. If the API's daily
                    coverage is incomplete the value is left BLANK (None) and
                    the user is asked to type it -- it is never estimated.
"""

import csv
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from calendar import monthrange
from datetime import date, datetime, timezone

_BASE_DIR    = os.path.dirname(os.path.dirname(__file__))
#: NOT the managed "Weather Dataset" (data/raw/Weather Data.csv, with the
#: space), which Dataset Management owns and which feeds analytics. This is the
#: fixed monthly reference file the preprocessing pipeline also reads. The two
#: are deliberately separate -- see AUTH_RBAC_DEVELOPER_AUDIT.md 6.4 -- and the
#: near-identical names are the only thing about them that is alike: removing
#: the managed dataset does not affect Historical Monthly Reference.
WEATHER_CSV  = os.path.join(_BASE_DIR, 'data', 'raw', 'weather_data.csv')

# City of Balanga, Bataan -- the same municipal anchor point used for the
# NASA POWER training record (src/fetch_nasa_power.py). One point serves the
# whole city; this is disclosed in the UI as "nearest available weather data,
# not exact barangay-level measurements".
BALANGA_LAT = 14.6760
BALANGA_LON = 120.5360

VISUAL_CROSSING_URL = (
    'https://weather.visualcrossing.com/VisualCrossingWebServices'
    '/rest/services/timeline'
)
VC_TIMEOUT_SECONDS = 10
VC_CACHE_TTL       = 900          # 15 minutes, per the approved plan
_VC_CACHE          = {}           # {(lat, lon, start, end): (expires_at, payload)}

MONTH_NAMES = [
    '', 'January', 'February', 'March', 'April', 'May', 'June',
    'July', 'August', 'September', 'October', 'November', 'December'
]

VALUE_FIELDS = ('temp', 'tempmax', 'tempmin', 'humidity', 'rainfall')


class WeatherProviderError(Exception):
    """Raised by a provider when weather cannot be produced.

    The service layer converts this into a structured ``ok: False`` answer;
    it never reaches the route as an exception.
    """


class WeatherProvider:
    """Base class -- a provider turns request arguments into the normalized
    contract ``{'values': {...5 fields...}, 'meta': {...provenance...}}``."""

    name = 'provider'

    def fetch(self, **kwargs) -> dict:          # pragma: no cover - interface
        raise NotImplementedError


# ─────────────────────────────────────────────────────────────────────────────
# Historical Monthly Reference — local, offline, validated
# ─────────────────────────────────────────────────────────────────────────────

class HistoricalProvider(WeatherProvider):
    """Serves one (Year, Month) row of the project's validated weather file."""

    name     = 'Historical Dataset'
    provider = ('Historical Dataset (NASA POWER monthly, PAGASA-validated)')

    def __init__(self, csv_path: str = WEATHER_CSV):
        self.csv_path = csv_path

    # -- internals ----------------------------------------------------------
    def _rows(self) -> list:
        if not os.path.exists(self.csv_path):
            raise WeatherProviderError(
                'The historical weather file is not available on this server.'
            )
        try:
            with open(self.csv_path, newline='', encoding='utf-8-sig') as fh:
                return list(csv.DictReader(fh))
        except OSError as exc:
            raise WeatherProviderError(
                f'The historical weather file could not be read ({exc}).'
            )

    def available_years(self) -> list:
        """Distinct years present in the file -- the ONLY years the UI offers."""
        try:
            rows = self._rows()
        except WeatherProviderError:
            return []
        years = set()
        for r in rows:
            try:
                years.add(int(float(r['Year'])))
            except (KeyError, TypeError, ValueError):
                continue
        return sorted(years)

    # -- contract -----------------------------------------------------------
    def fetch(self, year=None, month=None, **_kwargs) -> dict:
        try:
            year  = int(year)
            month = int(month)
        except (TypeError, ValueError):
            raise WeatherProviderError('Select both a year and a month.')
        if not 1 <= month <= 12:
            raise WeatherProviderError('Month must be between 1 and 12.')

        match = None
        for r in self._rows():
            try:
                if int(float(r['Year'])) == year and int(float(r['Month'])) == month:
                    match = r
                    break
            except (KeyError, TypeError, ValueError):
                continue

        if match is None:
            # STRICT: no PAGASA fallback, no substitution from another year.
            years = self.available_years()
            span  = f'{years[0]}-{years[-1]}' if years else 'unavailable'
            raise WeatherProviderError(
                f'No validated record exists for {MONTH_NAMES[month]} {year}. '
                f'Historical reference covers {span} only.'
            )

        values = {}
        for field in VALUE_FIELDS:
            try:
                values[field] = float(match[field])
            except (KeyError, TypeError, ValueError):
                raise WeatherProviderError(
                    f'The historical record for {MONTH_NAMES[month]} {year} is '
                    f'missing its "{field}" value.'
                )

        return {
            'values': values,
            'meta': {
                'weather_source':   self.name,
                'weather_mode':     'historical',
                'provider':         self.provider,
                'weather_retrieved_at':    None,
                'weather_reference_date':  None,
                'weather_reference_year':  year,
                'weather_reference_month': month,
                # The file stores a real monthly TOTAL -- exactly the scale the
                # models were trained on.
                'rainfall_aggregation_type': 'monthly_total',
                'rainfall_period_start': None,
                'rainfall_period_end':   None,
                'rainfall_is_partial':   None,
                'reference_label': f'{MONTH_NAMES[month]} {year}',
                'notes': [
                    'Real NASA POWER observations aggregated to a monthly record '
                    'and validated against the PAGASA Balanga normals.',
                    'Rainfall is the true monthly total for this month.',
                ],
            },
        }


# ─────────────────────────────────────────────────────────────────────────────
# Current Weather (online) — Visual Crossing only
# ─────────────────────────────────────────────────────────────────────────────

class VisualCrossingProvider(WeatherProvider):
    """Month-to-date aggregation of Visual Crossing daily observations."""

    name     = 'Visual Crossing'
    provider = 'Visual Crossing Timeline API'

    def __init__(self, lat: float = BALANGA_LAT, lon: float = BALANGA_LON):
        self.lat = lat
        self.lon = lon

    # -- internals ----------------------------------------------------------
    @staticmethod
    def _api_key() -> str:
        key = (os.environ.get('VISUAL_CROSSING_API_KEY') or '').strip()
        if not key:
            raise WeatherProviderError(
                'Live weather is not configured on this server '
                '(VISUAL_CROSSING_API_KEY is not set).'
            )
        return key

    def _request_days(self, start: date, end: date) -> list:
        """GET the daily records for [start, end]; cached for VC_CACHE_TTL."""
        cache_key = (self.lat, self.lon, start.isoformat(), end.isoformat())
        hit = _VC_CACHE.get(cache_key)
        if hit and hit[0] > time.time():
            return hit[1]

        key      = self._api_key()
        location = f'{self.lat},{self.lon}'
        url = (
            f'{VISUAL_CROSSING_URL}/{urllib.parse.quote(location)}'
            f'/{start.isoformat()}/{end.isoformat()}?'
            + urllib.parse.urlencode({
                'unitGroup':   'metric',      # VC defaults to F/inches
                'include':     'days',
                'elements':    'datetime,temp,tempmax,tempmin,humidity,precip',
                'contentType': 'json',
                'key':         key,
            })
        )
        try:
            with urllib.request.urlopen(url, timeout=VC_TIMEOUT_SECONDS) as resp:
                payload = json.load(resp)
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise WeatherProviderError(
                    'The live weather service rejected the server credentials.'
                )
            if exc.code == 429:
                raise WeatherProviderError(
                    'The live weather service is rate-limited right now.'
                )
            raise WeatherProviderError(
                f'The live weather service returned an error (HTTP {exc.code}).'
            )
        except urllib.error.URLError as exc:
            raise WeatherProviderError(
                f'The live weather service could not be reached ({exc.reason}).'
            )
        except (ValueError, TimeoutError, OSError) as exc:
            raise WeatherProviderError(
                f'The live weather response could not be read ({exc}).'
            )

        days = payload.get('days') or []
        if not days:
            raise WeatherProviderError(
                'The live weather service returned no daily records.'
            )
        _VC_CACHE[cache_key] = (time.time() + VC_CACHE_TTL, days)
        return days

    @staticmethod
    def _mean(values):
        return sum(values) / len(values) if values else None

    # -- contract -----------------------------------------------------------
    def fetch(self, reference_date=None, **_kwargs) -> dict:
        # -- resolve and bound the selected date ----------------------------
        if isinstance(reference_date, date):
            ref = reference_date
        else:
            try:
                ref = datetime.strptime(str(reference_date), '%Y-%m-%d').date()
            except (TypeError, ValueError):
                raise WeatherProviderError('Select a valid date (YYYY-MM-DD).')

        today = date.today()
        if ref > today:
            raise WeatherProviderError(
                'Select a date on or before today — future weather is not used '
                'for current conditions.'
            )

        start = ref.replace(day=1)
        last_day_of_month = monthrange(ref.year, ref.month)[1]
        # A completed past month whose last day was selected is a FULL month.
        is_full_month = (ref.day == last_day_of_month)

        days = self._request_days(start, ref)

        # -- aggregate daily -> month-to-date -------------------------------
        # Same rule as src/build_weather_dataset.py, which builds the training
        # file: mean of daily mean temp, mean of daily max, mean of daily min,
        # mean humidity, SUMMED precipitation. Using the mean of the daily
        # extremes (not the absolute extremes) is what keeps temp_range equal
        # to the diurnal range the models were trained on.
        temps, tmaxs, tmins, hums, precs = [], [], [], [], []
        for d in days:
            for bucket, field in ((temps, 'temp'), (tmaxs, 'tempmax'),
                                  (tmins, 'tempmin'), (hums, 'humidity')):
                v = d.get(field)
                if isinstance(v, (int, float)):
                    bucket.append(float(v))
            p = d.get('precip')
            if isinstance(p, (int, float)):
                precs.append(float(p))

        if not temps or not hums:
            raise WeatherProviderError(
                'The live weather service returned no usable temperature or '
                'humidity readings for this period.'
            )

        expected_days = (ref - start).days + 1
        precip_complete = (len(precs) == expected_days)

        values = {
            'temp':     self._mean(temps),
            'tempmax':  self._mean(tmaxs) if tmaxs else self._mean(temps),
            'tempmin':  self._mean(tmins) if tmins else self._mean(temps),
            'humidity': self._mean(hums),
            # NEVER estimate a monthly total from incomplete daily data.
            'rainfall': (sum(precs) if precip_complete else None),
        }

        notes = [
            'Aggregated from daily observations for the City of Balanga '
            '(nearest available weather data, not exact barangay-level '
            'measurements).',
        ]
        if not precip_complete:
            notes.append(
                f'Daily rainfall was incomplete ({len(precs)} of {expected_days} '
                f'days returned), so the rainfall field was left blank — please '
                f'enter the monthly rainfall total manually.'
            )
        elif is_full_month:
            notes.append(
                f'The selected date is the last day of {MONTH_NAMES[ref.month]}, '
                f'so this is the complete monthly rainfall total.'
            )
        else:
            notes.append(
                f'Rainfall is the running total from '
                f'{MONTH_NAMES[ref.month]} 1 to {MONTH_NAMES[ref.month]} '
                f'{ref.day} — a PARTIAL month. Review it if you are testing a '
                f'full-month scenario.'
            )

        return {
            'values': values,
            'meta': {
                'weather_source':   self.name,
                'weather_mode':     'current',
                'provider':         self.provider,
                'weather_retrieved_at':
                    datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                'weather_reference_date':  ref.isoformat(),
                'weather_reference_year':  None,
                'weather_reference_month': None,
                'rainfall_aggregation_type':
                    'monthly_total' if is_full_month else 'month_to_date',
                'rainfall_period_start': start.isoformat(),
                'rainfall_period_end':   ref.isoformat(),
                'rainfall_is_partial':   0 if is_full_month else 1,
                'reference_label': ref.strftime('%B %d, %Y'),
                'days_used':       len(days),
                'notes':           notes,
            },
        }
