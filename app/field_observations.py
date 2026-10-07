"""Field observations: real pest and disease sightings from the field.

WHY THIS EXISTS
Every model in the system is trained almost entirely on GENERATED records
(Rice: 2 real of 1,797). The only way to make the scores mean something about
real fields is real records. This is the way in for them:

  * a printable blank form (app/field_form_pdf.py) a technician takes to the
    field -- possibly what the panel meant by "forms template";
  * an entry page where that paper form is typed in, or filled in directly;
  * "Add to training data" (administrators), which appends the sighting to the
    crop's dataset as a REAL record (is_real = 1) through the very same
    validated path as Dataset Management's Add Record -- then the crop's
    "Retrain now" button puts it to use.

PRIVACY
No farmer or landowner name and no RSBSA number is asked for or stored. The
place is the barangay plus, optionally, the Farm Map parcel number (the
anonymised pid), which identifies nobody.

WEATHER
A training record needs that month's temperature, humidity and rainfall. The
observer may enter them (e.g. from a weather station reading). If they are left
blank, the system's historical monthly weather is used when it covers that
month -- which today ends in 2024. A sighting with neither is still saved and
listed; it simply cannot become a training record until its weather is filled
in. Nothing is invented.
"""
import os
from datetime import date, datetime

from app.db import get_db

SEVERITIES = ('Low', 'Moderate', 'High')
SEVERITY_CODE = {'Low': 0, 'Moderate': 1, 'High': 2}
CROPS = ('Rice', 'Mango', 'Eggplant')
WEATHER_FIELDS = ('temp', 'tempmax', 'tempmin', 'humidity', 'rainfall')
SOURCE = 'Field observation form (PestDSS)'

#: Same bounds the dataset validator applies, so a value accepted here is not
#: then rejected on the way into the dataset.
_BOUNDS = {
    'temp': (10.0, 45.0), 'tempmax': (10.0, 50.0), 'tempmin': (5.0, 40.0),
    'humidity': (0.0, 100.0), 'rainfall': (0.0, 2500.0),
    'area_ha': (0.0, 10000.0), 'count_value': (0.0, 100000.0),
}
TEXT_LIMIT = 500


class ObservationError(ValueError):
    """A submitted observation that cannot be saved; message is user-facing."""


def options(crop):
    """The choices the form offers for a crop: pests, growth stages,
    barangays and the Agriculture Office's action thresholds."""
    from app import dataset_validation as dv
    from app import routes
    key = crop.lower()
    stages = list(dv.STAGE_MAP_OF[key].keys())
    thresholds = {r['pest']: r['population_threshold']
                  for r in routes.OUTBREAK_RECORDS.values()
                  if r['crop'] == crop and r.get('population_threshold')}
    return {'crop': crop, 'pests': list(dv.valid_pests(key)), 'stages': stages,
            'barangays': routes.get_barangays(), 'thresholds': thresholds}


def all_options():
    return {c: options(c) for c in CROPS}


def _num(form, field, required=False):
    raw = str(form.get(field) or '').strip()
    if not raw:
        if required:
            raise ObservationError('%s is required.' % field.replace('_', ' ').capitalize())
        return None
    try:
        value = float(raw)
    except ValueError:
        raise ObservationError('%s must be a number.' % field.replace('_', ' ').capitalize())
    lo, hi = _BOUNDS[field]
    if not lo <= value <= hi:
        raise ObservationError('%s must be between %g and %g.'
                               % (field.replace('_', ' ').capitalize(), lo, hi))
    return value


def _text(form, field):
    value = str(form.get(field) or '').strip()
    return value[:TEXT_LIMIT] or None


def validate(form):
    """A clean observation dict from submitted form fields, or ObservationError."""
    crop = str(form.get('crop') or '').strip()
    if crop not in CROPS:
        raise ObservationError('Choose the crop.')
    opts = options(crop)

    raw_date = str(form.get('observed_on') or '').strip()
    try:
        observed = datetime.strptime(raw_date, '%Y-%m-%d').date()
    except ValueError:
        raise ObservationError('Enter the date of the observation.')
    if observed > date.today():
        raise ObservationError('The observation date cannot be in the future.')
    if observed.year < 2000:
        raise ObservationError('The observation date is too far in the past.')

    barangay = str(form.get('barangay') or '').strip()
    if barangay not in opts['barangays']:
        raise ObservationError('Choose the barangay.')
    stage = str(form.get('growth_stage') or '').strip()
    if stage not in opts['stages']:
        raise ObservationError('Choose the growth stage for %s.' % crop)
    pest = str(form.get('pest') or '').strip()
    if pest not in opts['pests']:
        raise ObservationError('Choose the pest or disease seen on the %s.' % crop.lower())
    severity = str(form.get('severity') or '').strip()
    if severity not in SEVERITIES:
        raise ObservationError('Choose how severe it is (Low, Moderate or High).')

    pid_raw = str(form.get('parcel_pid') or '').strip().lstrip('#')
    parcel_pid = None
    if pid_raw:
        if not pid_raw.isdigit():
            raise ObservationError('The Farm Map parcel number must be a whole number.')
        parcel_pid = int(pid_raw)

    weather = {f: _num(form, f) for f in WEATHER_FIELDS}
    given = [f for f in WEATHER_FIELDS if weather[f] is not None]
    if given and len(given) != len(WEATHER_FIELDS):
        raise ObservationError('Enter all five weather readings, or leave all of them '
                               'blank to use the historical monthly weather.')
    if given and weather['tempmax'] < weather['tempmin']:
        raise ObservationError('Maximum temperature must not be below the minimum.')

    return {
        'observed_on': observed.isoformat(), 'crop': crop, 'barangay': barangay,
        'parcel_pid': parcel_pid, 'growth_stage': stage, 'pest': pest,
        'severity': severity,
        'count_value': _num(form, 'count_value'), 'count_unit': _text(form, 'count_unit'),
        'area_ha': _num(form, 'area_ha'),
        'action_taken': _text(form, 'action_taken'), 'notes': _text(form, 'notes'),
        **weather,
    }


_COLUMNS = ('observed_on', 'crop', 'barangay', 'parcel_pid', 'growth_stage', 'pest',
            'severity', 'count_value', 'count_unit', 'area_ha', 'temp', 'tempmax',
            'tempmin', 'humidity', 'rainfall', 'action_taken', 'notes', 'observer')


def save(clean, observer):
    """Insert a validated observation; returns its id."""
    row = dict(clean, observer=observer)
    conn = get_db()
    try:
        cur = conn.execute(
            'INSERT INTO field_observations (%s) VALUES (%s)'
            % (', '.join(_COLUMNS), ', '.join('?' for _ in _COLUMNS)),
            [row.get(c) for c in _COLUMNS])
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


def get(obs_id):
    conn = get_db()
    try:
        row = conn.execute('SELECT * FROM field_observations WHERE id = ?', (obs_id,)).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def recent(crop=None, limit=50):
    conn = get_db()
    try:
        if crop in CROPS:
            rows = conn.execute('SELECT * FROM field_observations WHERE crop = ? '
                                'ORDER BY observed_on DESC, id DESC LIMIT ?', (crop, limit))
        else:
            rows = conn.execute('SELECT * FROM field_observations '
                                'ORDER BY observed_on DESC, id DESC LIMIT ?', (limit,))
        out = [dict(r) for r in rows]
    finally:
        conn.close()
    for o in out:
        o['weather_source'] = weather_source(o)
    return out


def counts():
    """{'total', 'added', 'waiting'} for the page header."""
    conn = get_db()
    try:
        total = conn.execute('SELECT COUNT(*) FROM field_observations').fetchone()[0]
        added = conn.execute('SELECT COUNT(*) FROM field_observations '
                             'WHERE added_to_dataset_at IS NOT NULL').fetchone()[0]
    finally:
        conn.close()
    return {'total': total, 'added': added, 'waiting': total - added}


def _historical_weather(observed_on):
    """That month's NASA POWER weather for Balanga (the system's built-in
    weather reference), fetching a newer finished month from NASA once if
    needed. None when NASA does not have the month."""
    from app import weather_reference as wr
    d = datetime.strptime(observed_on, '%Y-%m-%d').date()
    try:
        wr.ensure_months([(d.year, d.month)])
    except Exception:                                           # noqa: BLE001
        pass
    vals = wr.month_values(d.year, d.month)
    if not vals:
        return None
    return {f: vals[f] for f in WEATHER_FIELDS}


def weather_for(obs):
    """(weather dict, 'entered' | 'historical') or (None, None)."""
    if all(obs.get(f) is not None for f in WEATHER_FIELDS):
        return {f: obs[f] for f in WEATHER_FIELDS}, 'entered'
    try:
        hist = _historical_weather(obs['observed_on'])
    except Exception:                                           # noqa: BLE001
        hist = None
    return (hist, 'historical') if hist else (None, None)


def weather_source(obs):
    return weather_for(obs)[1]


def dataset_form(obs, weather):
    """The obs as Dataset Management's Add Record form (col_<i> fields)."""
    from app import datasets as ds
    key = obs['crop'].lower()
    d = datetime.strptime(obs['observed_on'], '%Y-%m-%d').date()
    values = {
        'Year': d.year, 'Month': d.month, 'Pest': obs['pest'],
        'Growth_Stage': obs['growth_stage'],
        'Area_Affected': obs['area_ha'] if obs.get('area_ha') is not None else '',
        'severity': SEVERITY_CODE[obs['severity']],
        'is_real': 1, 'source': SOURCE, 'label_source': '', 'synthetic_reason': '',
        'generation_method': 'field_observation', 'Crop': obs['crop'],
        **weather,
    }
    cols = ds.DATASETS[key]['expected_columns']
    return {'col_%d' % i: ('' if values.get(c) is None else str(values.get(c, '')))
            for i, c in enumerate(cols)}


def add_to_dataset(obs_id, username):
    """Append the observation to its crop's training dataset as a real record.

    Returns (ok, message). Uses datasets.add_row -- the same validated, locked,
    backed-up path as Add Record -- so the record lands exactly as one typed on
    the dataset page would.
    """
    from app import datasets as ds
    obs = get(obs_id)
    if not obs:
        return False, 'That observation no longer exists.'
    if obs.get('added_to_dataset_at'):
        return False, 'This observation is already in the training data.'
    if not os.path.isfile(ds.DATASETS[obs['crop'].lower()]['path']):
        return False, ('There is no %s data in the current dataset, so there is no %s '
                       'training data to add this to. Import a dataset that includes '
                       '%s rows first.' % (obs['crop'], obs['crop'], obs['crop']))
    weather, _source = weather_for(obs)
    if weather is None:
        return False, ('No weather for %s: the historical weather does not cover that '
                       'month. Edit the observation to add the five weather readings, '
                       'then try again.' % obs['observed_on'][:7])
    try:
        ds.add_row(obs['crop'].lower(), dataset_form(obs, weather))
    except ds.DatasetError as exc:
        return False, str(exc)
    conn = get_db()
    try:
        conn.execute('UPDATE field_observations SET added_to_dataset_at = CURRENT_TIMESTAMP, '
                     'added_by = ? WHERE id = ?', (username, obs_id))
        conn.commit()
    finally:
        conn.close()
    return True, ('Added to the %s training data as a real field record. Retrain the %s '
                  'model from Dataset Management to use it.' % (obs['crop'], obs['crop']))


def update_weather(obs_id, form):
    """Fill in (or correct) the five weather readings of a saved observation."""
    weather = {f: _num(form, f, required=True) for f in WEATHER_FIELDS}
    if weather['tempmax'] < weather['tempmin']:
        raise ObservationError('Maximum temperature must not be below the minimum.')
    conn = get_db()
    try:
        cur = conn.execute(
            'UPDATE field_observations SET temp=?, tempmax=?, tempmin=?, humidity=?, '
            'rainfall=? WHERE id = ? AND added_to_dataset_at IS NULL',
            [weather[f] for f in WEATHER_FIELDS] + [obs_id])
        conn.commit()
        return cur.rowcount == 1
    finally:
        conn.close()


CSV_COLUMNS = ('id', 'observed_on', 'crop', 'barangay', 'parcel_pid', 'growth_stage',
               'pest', 'severity', 'count_value', 'count_unit', 'area_ha', 'temp',
               'tempmax', 'tempmin', 'humidity', 'rainfall', 'action_taken', 'notes',
               'observer', 'created_at', 'added_to_dataset_at')


def to_csv(rows):
    import csv
    import io
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(CSV_COLUMNS)
    for r in rows:
        w.writerow(['' if r.get(c) is None else r.get(c) for c in CSV_COLUMNS])
    return buf.getvalue()
