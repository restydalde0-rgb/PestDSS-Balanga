"""Dataset Intelligence — reusable column dictionary (CRISP-DM Data Understanding).

Single source of per-column metadata (friendly name, description, data type,
required flag, ML usage) for the Dataset Intelligence panels. Reuses — never
duplicates — the project's existing contracts:

  * ``app.datasets.DATASETS``            — authoritative column list & order.
  * ``app.dataset_validation``           — numeric bounds (``_CROP_NUMERIC`` /
    ``_WEATHER_NUMERIC``), ``DERIVED_COLS``, ``PROVENANCE_COLS``,
    ``OPTIONAL_NUMERIC`` (which columns may be blank).
  * ``train_model.FEATURE_COLS``         — the 10 features the Rice Decision
    Trees consume.
  * ``predict_crops.CROP_FEATURE_COLS``  — the 10 features the Mango/Eggplant
    Random Forests consume (identical list, validated against the .pkl at load).

Nothing here is hardcoded in templates: the admin route serialises
``get_dictionary(key)`` into the Dataset Intelligence JSON payload.
"""
from app import dataset_validation as dv
from app.datasets import DATASETS

# src/ is on sys.path (dataset_validation ensures it before these imports).
from train_model import FEATURE_COLS as _RICE_FEATURES          # noqa: E402
from predict_crops import CROP_FEATURE_COLS as _CROP_FEATURES   # noqa: E402


# ── ML usage (from the training/inference contracts, not re-declared) ────────

ML_FEATURES_OF = {
    'rice':     list(_RICE_FEATURES),
    'mango':    list(_CROP_FEATURES),
    'eggplant': list(_CROP_FEATURES),
    'weather':  [],
}

# Prediction targets per track (rice trains on the encoded pest_label; the crop
# Random Forests encode the Pest string at train time).
ML_TARGETS_OF = {
    'rice':     ['pest_label', 'severity'],
    'mango':    ['Pest', 'severity'],
    'eggplant': ['Pest', 'severity'],
    'weather':  [],
}

# Columns that are not fed to the model directly but are the SOURCE of an
# encoded feature/target (column -> encoded counterpart).
ENCODED_SOURCE_OF = {
    'rice':     {'Growth_Stage': 'growth_stage_enc', 'Pest': 'pest_label'},
    'mango':    {'Growth_Stage': 'growth_stage_enc'},
    'eggplant': {'Growth_Stage': 'growth_stage_enc'},
    'weather':  {},
}


# ── Friendly names / descriptions / data types ───────────────────────────────
# (friendly, dtype, description) — aligned with the field labels already shown
# in the record editor (static/js/admin_datasets.js).

_CROP_META = {
    'Year':          ('Year', 'integer',
                      'Calendar year of the observation.'),
    'Month':         ('Month', 'integer (1–12)',
                      'Month of the observation.'),
    'Pest':          ('Pest / Disease', 'category',
                      'Observed pest or disease (canonical taxonomy name).'),
    'Growth_Stage':  ('Growth Stage', 'category',
                      'Crop development stage at observation time.'),
    'Area_Affected': ('Area Affected (ha)', 'decimal',
                      'Affected area in hectares — recorded only on real '
                      'anchor rows; synthetic rows leave it blank.'),
    'severity':      ('Severity', 'category (0/1/2)',
                      'Outbreak severity label: 0 = Low, 1 = Moderate, '
                      '2 = High.'),
    'Crop':          ('Crop', 'category',
                      'Crop this training record belongs to.'),
    'temp':          ('Temperature (°C)', 'decimal',
                      'Mean temperature for the period (real NASA POWER '
                      'weather).'),
    'tempmax':       ('Maximum Temperature (°C)', 'decimal',
                      'Maximum temperature for the period.'),
    'tempmin':       ('Minimum Temperature (°C)', 'decimal',
                      'Minimum temperature for the period.'),
    'humidity':      ('Humidity (%)', 'decimal',
                      'Relative humidity (0–100%).'),
    'rainfall':      ('Rainfall (mm)', 'decimal',
                      'Rainfall total in millimetres.'),
    'is_real':       ('Real Historical Data', 'flag (0/1)',
                      '1 = real recorded observation, 0 = synthetic '
                      'augmentation row.'),
    'source':        ('Source', 'text',
                      'Where the record came from (data provenance).'),
    'label_source':  ('Label Source', 'text',
                      'How the pest / severity label was assigned.'),
    'synthetic_reason': ('Synthetic Data Reason', 'text',
                      'Why the synthetic row exists; blank on real records.'),
    'generation_method': ('Generation Method', 'text',
                      'Generator that produced the synthetic row.'),
    'temp_range':    ('Temp Range (°C)', 'decimal — derived',
                      'tempmax − tempmin; re-derived during Prepare Dataset.'),
    'humidity_risk': ('Humidity Risk', 'flag — derived',
                      'High-humidity risk indicator derived from humidity.'),
    'season':        ('Season', 'flag — derived',
                      'Wet/dry season indicator derived from Month.'),
    'growth_stage_enc': ('Growth Stage Encoding', 'integer — derived',
                      'Ordinal encoding of Growth_Stage.'),
    'pest_label':    ('Pest Label', 'integer — derived',
                      'Encoded pest class the Rice models are trained on.'),
}

# Weather = Visual Crossing daily export for Balanga City. US units (°F, inches,
# mph) — analytics-only, never a training input.
_WEATHER_META = {
    'name':          ('Location', 'text', 'Station / place name of the observation.'),
    'datetime':      ('Date', 'date (YYYY-MM-DD)', 'Observation date.'),
    'tempmax':       ('Maximum Temperature (°F)', 'decimal', 'Daily maximum temperature.'),
    'tempmin':       ('Minimum Temperature (°F)', 'decimal', 'Daily minimum temperature.'),
    'temp':          ('Temperature (°F)', 'decimal', 'Daily mean temperature.'),
    'feelslikemax':  ('Feels Like Max (°F)', 'decimal', 'Maximum apparent temperature.'),
    'feelslikemin':  ('Feels Like Min (°F)', 'decimal', 'Minimum apparent temperature.'),
    'feelslike':     ('Feels Like (°F)', 'decimal', 'Mean apparent temperature.'),
    'dew':           ('Dew Point (°F)', 'decimal', 'Dew point temperature.'),
    'humidity':      ('Humidity (%)', 'decimal', 'Relative humidity (0–100%).'),
    'precip':        ('Precipitation (in)', 'decimal', 'Daily precipitation total in inches.'),
    'precipprob':    ('Precipitation Probability (%)', 'decimal', 'Chance of precipitation.'),
    'precipcover':   ('Precipitation Cover (%)', 'decimal', 'Share of the day with precipitation.'),
    'preciptype':    ('Precipitation Type', 'text', 'Kind of precipitation (e.g. rain); may be blank.'),
    'snow':          ('Snow (in)', 'decimal', 'Snowfall — always 0 in Balanga.'),
    'snowdepth':     ('Snow Depth (in)', 'decimal', 'Snow depth — always 0 in Balanga.'),
    'windgust':      ('Wind Gust (mph)', 'decimal', 'Maximum wind gust.'),
    'windspeed':     ('Wind Speed (mph)', 'decimal', 'Mean wind speed.'),
    'winddir':       ('Wind Direction (°)', 'decimal', 'Wind direction in degrees.'),
    'sealevelpressure': ('Sea Level Pressure (mb)', 'decimal', 'Atmospheric pressure at sea level.'),
    'cloudcover':    ('Cloud Cover (%)', 'decimal', 'Share of the sky covered by cloud.'),
    'visibility':    ('Visibility (mi)', 'decimal', 'Horizontal visibility.'),
    'solarradiation': ('Solar Radiation (W/m²)', 'decimal', 'Solar radiation intensity.'),
    'solarenergy':   ('Solar Energy (MJ/m²)', 'decimal', 'Total solar energy.'),
    'uvindex':       ('UV Index', 'decimal', 'Ultraviolet index.'),
    'severerisk':    ('Severe Risk', 'decimal', 'Severe-weather risk score.'),
    'sunrise':       ('Sunrise', 'datetime', 'Local sunrise time.'),
    'sunset':        ('Sunset', 'datetime', 'Local sunset time.'),
    'moonphase':     ('Moon Phase', 'decimal (0–1)', 'Lunar phase fraction.'),
    'conditions':    ('Conditions', 'text', 'Short weather condition summary.'),
    'description':   ('Description', 'text', 'Longer weather description.'),
    'icon':          ('Icon', 'text', 'Condition icon identifier.'),
    'stations':      ('Stations', 'text', 'Reporting weather stations.'),
}


# ── Required columns (mirrors validation: what an upload must supply) ────────
# Crops: everything except derived (re-generated at Prepare), provenance (kept
# verbatim, never required) and optional numerics (Area_Affected). Weather:
# only the date is required (all numerics are optional, analytics-only).

def _crop_required(key):
    cols = set(DATASETS[key]['expected_columns'])
    return (cols - dv.DERIVED_COLS[key] - dv.PROVENANCE_COLS
            - dv.OPTIONAL_NUMERIC)


REQUIRED_OF = {
    'rice':     _crop_required('rice'),
    'mango':    _crop_required('mango'),
    'eggplant': _crop_required('eggplant'),
    'weather':  {'datetime'},
}

# Columns expected to be non-blank in the PREPARED file on disk (used for the
# completeness score): required inputs plus derived columns, which Prepare
# always fills. Optional/provenance columns are legitimately blank.
COMPLETENESS_COLS_OF = {
    key: (REQUIRED_OF[key] | dv.DERIVED_COLS.get(key, set()))
    for key in DATASETS
}
COMPLETENESS_COLS_OF['weather'] = {'name', 'datetime'}


def _range_note(key, col):
    bounds = (dv._WEATHER_NUMERIC if key == 'weather'
              else dv._CROP_NUMERIC).get(col)
    if not bounds:
        return ''
    low, high = bounds[0], bounds[1]
    return (f' Valid range: {low}–{high}.' if high is not None
            else f' Valid range: ≥ {low}.')


def get_dictionary(key):
    """Ordered column dictionary for a managed dataset.

    Returns a list of dicts: name, friendly, description, dtype, required,
    ml_used, ml_role — one per expected column, in file order.
    """
    meta_map = _WEATHER_META if key == 'weather' else _CROP_META
    features = set(ML_FEATURES_OF[key])
    targets = set(ML_TARGETS_OF[key])
    encoded = ENCODED_SOURCE_OF[key]
    required = REQUIRED_OF[key]

    out = []
    for col in DATASETS[key]['expected_columns']:
        friendly, dtype, desc = meta_map.get(
            col, (col.replace('_', ' ').title(), 'text', ''))
        desc += _range_note(key, col)

        if col in features:
            role, used = 'Model feature', True
        elif col in targets:
            role, used = 'Prediction target', True
        elif col in encoded:
            role, used = f'Encoded into {encoded[col]}', True
        elif col in dv.PROVENANCE_COLS:
            role, used = 'Provenance (transparency)', False
        elif col == 'Area_Affected':
            role, used = 'Data preparation', False
            desc += (' Used during Prepare to anchor severity thresholds — '
                     'not a model input.')
        elif key == 'weather':
            role, used = 'Analytics only', False
        else:
            role, used = 'Context', False

        out.append({
            'name': col,
            'friendly': friendly,
            'description': desc.strip(),
            'dtype': dtype,
            'required': col in required,
            'ml_used': used,
            'ml_role': role,
        })
    return out
