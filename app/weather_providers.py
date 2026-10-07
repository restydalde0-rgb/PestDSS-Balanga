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
    Reads the CURRENT Rice training dataset (formerly the fixed
    ``data/raw/weather_data.csv``, 132 rows,
    Year 2014-2024 x Month). That file is already in the model's exact scale:
    degrees Celsius and MONTHLY TOTAL millimetres of rain (real NASA POWER
    daily observations aggregated by ``src/build_weather_dataset.py`` and
    checked against long-term climate averages). Strict: a (year, month) that
    is not in the file is an error -- there is NO climatology fallback and no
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

import pandas as _pd


def pd_isna(v):
    try:
        return bool(_pd.isna(v))
    except (TypeError, ValueError):
        return False
from datetime import date, datetime, timezone

_BASE_DIR    = os.path.dirname(os.path.dirname(__file__))
#: The fixed monthly reference (NASA POWER, 2014-2024). Historical Monthly
#: Reference reads it FIRST, so it survives the dataset being removed or
#: replaced; the current dataset only adds newer years. The offline dataset
#: builders (src/build_crop_datasets.py, src/build_pest_dataset.py) read it too.
#: It is also NOT the managed "Weather Dataset" (data/raw/Weather Data.csv,
#: with the space), which Dataset Management owns and analytics reads.
WEATHER_CSV  = os.path.join(_BASE_DIR, 'data', 'raw', 'weather_data.csv')
#: The built-in weather reference: every day of NASA POWER weather for
#: Balanga, 1991 onward (app/weather_reference). Historical Monthly Reference
#: reads it first; WEATHER_CSV is the fallback when it is absent. For
#: 2014-2024 the two agree to the decimal (same source, same aggregation).
from app import weather_reference as _wref
REFERENCE_DAILY = _wref.DAILY_PATH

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
    """Serves one (Year, Month) of weather for Predict's Historical Monthly
    Reference.

    TWO SOURCES, IN THIS ORDER
      1. The built-in weather reference (app/weather_reference): every day of
         NASA POWER weather for Balanga from 1991, one month = all its days
         (temperature/humidity averaged, rainfall totalled), kept up to date
         from NASA. No import or removal touches it, so the reference keeps
         working when the dataset is removed or replaced. A month is offered
         only when all its days are there; the current, unfinished year is
         offered for the months it has.
         (Fallback when that file is absent: data/raw/weather_data.csv,
         2014-2024 -- the same figures for those years.)
      2. The current training dataset (every crop), for years the fixed file
         does not have -- e.g. a 2025 dataset. Each value there is the MEAN of
         that month's rows, and the provenance says so.

    FULL MONTHS ONLY. A year is offered only when all twelve months are
    present in one source, so a partly covered year cannot quietly answer for
    months it has no rows for.
    """

    name     = 'Historical Dataset'
    provider = 'Training dataset (monthly mean of uploaded observations)'
    @property
    def fixed_provider(self):
        df = self._fixed()
        if df is None or df.empty:
            return 'NASA POWER weather for Balanga'
        return ('NASA POWER daily weather for Balanga (%d-%d), every day of each '
                'month'
                % (int(df['Year'].min()), int(df['Year'].max())))

    #: Kept for callers that name a dataset; the dataset source now reads
    #: every crop, so this only decides which one is read FIRST.
    dataset_key = 'rice'
    fixed_path = REFERENCE_DAILY

    def __init__(self, dataset_key: str = None):
        if dataset_key:
            self.dataset_key = dataset_key

    # -- internals ----------------------------------------------------------
    def _path(self):
        from app import datasets as ds
        meta = ds.DATASETS.get(self.dataset_key) or {}
        return meta.get('path')

    def _fixed(self):
        """The built-in reference as monthly rows (Year, Month, the five
        fields; the daily reference also gives days/first/last), or None when
        it is absent or unreadable."""
        import pandas as pd
        path = self.fixed_path
        if path == REFERENCE_DAILY and not os.path.exists(path):
            path = WEATHER_CSV                    # older install: monthly file
        if not path or not os.path.exists(path):
            return None
        try:
            head = pd.read_csv(path, nrows=1)
        except Exception:                                       # noqa: BLE001
            return None
        if 'datetime' in head.columns:            # the daily NASA reference
            return _wref.monthly(path)
        try:
            df = pd.read_csv(path)
        except Exception:                                       # noqa: BLE001
            return None
        if any(c not in df.columns for c in ('Year', 'Month') + VALUE_FIELDS):
            return None
        return df

    def _frame(self):
        """Weather columns of the current training dataset (all crops)."""
        import pandas as pd
        from app import datasets as ds
        keys = [self.dataset_key] + [k for k in ('rice', 'mango', 'eggplant')
                                     if k != self.dataset_key]
        frames, missing_cols = [], None
        for key in keys:
            path = (ds.DATASETS.get(key) or {}).get('path')
            if not path or not os.path.exists(path):
                continue
            try:
                df = pd.read_csv(path)
            except Exception as exc:                            # noqa: BLE001
                raise WeatherProviderError(
                    f'The training dataset could not be read ({exc}).'
                )
            missing = [c for c in ('Year', 'Month') + VALUE_FIELDS
                       if c not in df.columns]
            if missing:
                missing_cols = missing
                continue
            frames.append(df[list(('Year', 'Month') + VALUE_FIELDS)])
        if not frames:
            if missing_cols:
                raise WeatherProviderError(
                    'The training dataset does not carry the weather columns '
                    'this reference needs (missing: %s).' % ', '.join(missing_cols)
                )
            raise WeatherProviderError(
                'No dataset is imported, so there are no reference years. '
                'Type the weather values instead, or import a dataset first.'
            )
        return pd.concat(frames, ignore_index=True)

    @staticmethod
    def _full_years(df):
        """Years whose twelve months are ALL present. Nothing else is offered."""
        months = df.groupby('Year')['Month'].apply(
            lambda s: set(int(m) for m in s.dropna().unique()))
        return sorted(int(y) for y, found in months.items()
                      if set(range(1, 13)) <= found)

    def _fixed_years(self):
        """Years the built-in reference offers: every full year, plus the
        current, unfinished one for the complete months it already has."""
        df = self._fixed()
        if df is None or df.empty:
            return []
        years = set(self._full_years(df))
        this_year = date.today().year
        if (df['Year'] == this_year).any():
            years.add(this_year)
        return sorted(years)

    def _fixed_months(self, year):
        df = self._fixed()
        if df is None:
            return []
        return sorted(int(m) for m in df.loc[df['Year'] == year, 'Month'])

    def available_years(self) -> list:
        """The years of the CURRENT DATASET (every crop). Predict's reference
        follows the imported data: a 2020-2025 dataset offers 2020-2025 and
        nothing else; with no dataset there is nothing to offer."""
        try:
            df = self._frame()
        except WeatherProviderError:
            return []
        import pandas as pd
        years = pd.to_numeric(df['Year'], errors='coerce').dropna().astype(int)
        return sorted(set(int(y) for y in years))

    def _fixed_note(self, row):
        if 'days' not in row or pd_isna(row.get('days')):
            return ('From the built-in NASA POWER monthly reference for Balanga, '
                    'built from its daily readings. Rainfall is the month\'s total.')
        return ('Built from %d daily NASA POWER readings for Balanga (%s to %s): '
                'temperature and humidity are their average, rainfall is their total.'
                % (int(row['days']), row['first'].strftime('%d %b %Y'),
                   row['last'].strftime('%d %b %Y')))

    def _fetch_fixed(self, year, month):
        df = self._fixed()
        row = df[(df['Year'].astype('Int64') == year)
                 & (df['Month'].astype('Int64') == month)]
        if row.empty:
            months = self._fixed_months(year)
            last = MONTH_NAMES[months[-1]] if months else None
            raise WeatherProviderError(
                f'{MONTH_NAMES[month]} {year} is not in the NASA weather reference yet'
                + (f' (it has {year} up to {last}). ' if last else '. ')
                + 'NASA publishes a month a few days after it ends; it is added '
                'from NASA automatically, or with Update from NASA on Dataset '
                'Management.')
        values = {f: round(float(row.iloc[0][f]), 2) for f in VALUE_FIELDS}
        return {
            'values': values,
            'meta': {
                'weather_source':   self.name,
                'weather_mode':     'historical',
                'provider':         self.fixed_provider,
                'weather_retrieved_at':    None,
                'weather_reference_date':  None,
                'weather_reference_year':  year,
                'weather_reference_month': month,
                'rainfall_aggregation_type': 'monthly_total',
                'rainfall_period_start': None,
                'rainfall_period_end':   None,
                'rainfall_is_partial':   False,
                'reference_label': f'{MONTH_NAMES[month]} {year}',
                'notes': [self._fixed_note(row.iloc[0])],
            },
        }

    # -- contract -----------------------------------------------------------
    def fetch(self, year=None, month=None, **_kwargs) -> dict:
        try:
            year  = int(year)
            month = int(month)
        except (TypeError, ValueError):
            raise WeatherProviderError('Select both a year and a month.')
        if not 1 <= month <= 12:
            raise WeatherProviderError('Month must be between 1 and 12.')

        years = self.available_years()
        if year not in years:
            if not years:
                self._frame()      # a dataset that IS there says what is wrong with it
                raise WeatherProviderError(
                    'No dataset is imported, so there are no reference years. '
                    'Type the weather values instead, or import a dataset first.')
            raise WeatherProviderError(
                f'{year} is not in the current dataset. Reference years follow '
                f'the dataset: {years[0]}-{years[-1]}.')

        # The numbers: NASA POWER for that month. A finished month NASA has
        # but the system does not yet is fetched once (quiet; not retried for a
        # while if NASA cannot be reached).
        if (self.fixed_path == REFERENCE_DAILY and os.path.exists(REFERENCE_DAILY)
                and month not in self._fixed_months(year)):
            try:
                _wref.ensure_months([(year, month)])
            except Exception:                                   # noqa: BLE001
                pass
        if month in self._fixed_months(year):
            return self._fetch_fixed(year, month)

        # NASA does not have that month (yet): the dataset's own rows for it.
        df = self._frame()
        rows = df[(df['Year'].astype('Int64') == year)
                  & (df['Month'].astype('Int64') == month)]
        if not len(rows):
            raise WeatherProviderError(
                f'{MONTH_NAMES[month]} {year} is not in the NASA weather reference '
                f'yet and the dataset holds no records for it.'
            )

        values = {}
        for field in VALUE_FIELDS:
            import pandas as pd
            series = pd.to_numeric(rows[field], errors='coerce').dropna()
            if not len(series):
                raise WeatherProviderError(
                    f'The {MONTH_NAMES[month]} {year} records carry no usable '
                    f'"{field}" value.'
                )
            values[field] = round(float(series.mean()), 2)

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
                # NOT 'monthly_total': these are means of the uploaded rows.
                # Naming it honestly is the point -- the old label described a
                # validated monthly total this no longer is.
                'rainfall_aggregation_type': 'dataset_monthly_mean',
                'rainfall_period_start': None,
                'rainfall_period_end':   None,
                'rainfall_is_partial':   None,
                'reference_label': f'{MONTH_NAMES[month]} {year}',
                'notes': [
                    'Averaged from the %d %s %d observations in the currently '
                    'uploaded training dataset.'
                    % (len(rows), MONTH_NAMES[month], year),
                    'Rainfall here is the mean of those records, not a '
                    'validated monthly total. Review it before predicting.',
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
