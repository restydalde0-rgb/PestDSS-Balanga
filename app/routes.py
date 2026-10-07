"""
routes.py
---------
Flask route definitions for the Pest DSS web application.
Prediction backends (verified from the deployed estimators; see
CURRENT_PROJECT_MANIFEST.md):
  * Rice     — Machine Learning, Decision Tree   (predict.py)
  * Mango    — Machine Learning, Random Forest    (predict_crops.predict_mango_ml)
  * Eggplant — Machine Learning, Random Forest    (predict_crops.predict_eggplant_ml)
Mango/Eggplant degrade gracefully to the rule-based expert system (rule_based.py)
if a model cannot be loaded or a prediction fails.
Plus a Crop Intelligence module (Rice, Mango, Eggplant) from official Balanga City records.
"""

import os
import re
import sys
import json
from datetime import datetime

import joblib
import pandas as pd
from flask import (Blueprint, flash, g, jsonify, redirect, render_template,
                   request, send_file, session, url_for)

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

from predict       import predict as rice_predict, GROWTH_STAGE_ORDER, SEVERITY_LABELS
from predict_crops  import predict_mango_ml, predict_eggplant_ml
from pest_taxonomy  import attach_outbreak_type, crop_outbreaks  # factual Pest/Disease taxonomy (NOT prediction logic)
import analytics  # descriptive trends + demonstration forecasting (separate module)
from src import paths as P  # single source of truth for managed data locations
# The SHARED database helper. app/db.py resolves DB_PATH once from
# PESTDSS_DB_PATH (see the note there on why it is read at import time); this
# module used to declare its own path literal instead, so every page below read
# the real predictions.db even when the process had been redirected elsewhere.
from app.db import get_db, log_action
# Optional weather PRE-FILL for the Predict form. Convenience + provenance only —
# it fills editable inputs and never participates in the ML pipeline.
from app import weather_service
# Post-inference transparency metadata (which engine / model version answered).
# Read-only and derived after the fact — it never reaches a model.
from app import model_metadata

main = Blueprint('main', __name__)


@main.before_request
def _require_login():
    """Every DSS page requires a signed-in account (any role).

    API endpoints answer with JSON 401 instead of an HTML redirect so
    client-side fetch() callers can handle expiry cleanly.
    """
    if g.get('user') is not None:
        return None
    if request.path.startswith('/api/'):
        return jsonify({'status': 'error',
                        'message': 'Authentication required'}), 401
    return redirect(url_for('auth.login', next=request.path))


BASE_DIR      = os.path.dirname(os.path.dirname(__file__))
MODELS_DIR    = os.path.join(BASE_DIR, 'models')
PROCESSED_DIR = os.path.join(BASE_DIR, 'data', 'processed')

MONTH_NAMES = [
    '', 'January', 'February', 'March', 'April', 'May', 'June',
    'July', 'August', 'September', 'October', 'November', 'December'
]

BARANGAYS = [
    'Tenejero', 'Ibayo', 'Cupang Proper', 'Bagong Silang', 'San Jose',
    'Camacho', 'Central', 'Tortugas', 'Puerto Rivas Ibaba', 'Puerto Rivas Itaas',
]

CROP_TYPES = ['Rice', 'Mango', 'Eggplant']

GROWTH_STAGES_BY_CROP = {
    'Rice':     ['Vegetative', 'Tillering', 'Booting', 'Heading', 'Flowering', 'Ripening'],
    'Mango':    ['Vegetative', 'Flowering', 'Fruiting', 'Harvesting'],
    'Eggplant': ['Transplanting', 'Vegetative', 'Flowering', 'Fruiting', 'Harvesting'],
}

# ── Monthly climate normals — City of Balanga (NASA POWER, 1991–2020) ────────
# The 30-year average of each calendar month, computed from the system's NASA
# POWER daily weather for Balanga (data/raw/weather ds/nasa_power_balanga_daily.csv,
# app/weather_reference): rainfall = average monthly total, temperatures and
# humidity = average of the monthly means. tests/test_weather_reference.py
# recomputes these from that file, so they cannot drift from it.

CLIMATE_NORMALS = {
    1:  {'month': 'January',   'rainfall':  27.5, 'max_temp': 28.8, 'min_temp': 23.0, 'mean_temp': 25.4, 'humidity': 79.5},
    2:  {'month': 'February',  'rainfall':  29.5, 'max_temp': 29.9, 'min_temp': 23.3, 'mean_temp': 26.1, 'humidity': 75.5},
    3:  {'month': 'March',     'rainfall':  29.4, 'max_temp': 31.5, 'min_temp': 24.4, 'mean_temp': 27.5, 'humidity': 71.5},
    4:  {'month': 'April',     'rainfall':  39.3, 'max_temp': 33.0, 'min_temp': 26.1, 'mean_temp': 29.2, 'humidity': 68.6},
    5:  {'month': 'May',       'rainfall': 169.5, 'max_temp': 31.7, 'min_temp': 27.0, 'mean_temp': 29.1, 'humidity': 74.4},
    6:  {'month': 'June',      'rainfall': 325.4, 'max_temp': 29.9, 'min_temp': 26.8, 'mean_temp': 28.2, 'humidity': 81.3},
    7:  {'month': 'July',      'rainfall': 444.1, 'max_temp': 28.6, 'min_temp': 26.3, 'mean_temp': 27.4, 'humidity': 84.8},
    8:  {'month': 'August',    'rainfall': 524.2, 'max_temp': 28.3, 'min_temp': 26.2, 'mean_temp': 27.2, 'humidity': 86.3},
    9:  {'month': 'September', 'rainfall': 397.8, 'max_temp': 28.4, 'min_temp': 26.0, 'mean_temp': 27.1, 'humidity': 85.8},
    10: {'month': 'October',   'rainfall': 211.7, 'max_temp': 29.1, 'min_temp': 25.6, 'mean_temp': 27.2, 'humidity': 83.4},
    11: {'month': 'November',  'rainfall': 122.5, 'max_temp': 29.1, 'min_temp': 24.9, 'mean_temp': 26.7, 'humidity': 84.1},
    12: {'month': 'December',  'rainfall': 102.7, 'max_temp': 28.6, 'min_temp': 24.0, 'mean_temp': 25.9, 'humidity': 83.3},
}
#: Old name, kept so existing callers keep working; the values are NASA's.
PAGASA_MONTHLY = CLIMATE_NORMALS
NORMALS_LABEL = 'NASA POWER 1991–2020 averages for Balanga'

# ── Official Balanga City Agriculture Office outbreak records ─────────────────
# Source: Balanga City Agriculture Office document (balanga_outbreak_records.xlsx)
# These are REAL government records, not ML-generated data.

OUTBREAK_RECORDS = {
    'rice_stem_borer': {
        'crop': 'Rice', 'pest': 'Stem Borer',
        'population_threshold': '2 insects / sq.m.',
        'typical_season': 'Wet Season',
        'color': 'success',
        'records': [
            {'period': 'WS-2021', 'area_has': 31.0},
            {'period': 'WS-2022', 'area_has': 42.0},
            {'period': 'WS-2023', 'area_has': 26.0},
            {'period': 'WS-2024', 'area_has': 24.0},
            {'period': 'WS-2025', 'area_has': 15.0},
        ],
    },
    'rice_bug': {
        'crop': 'Rice', 'pest': 'Rice Bug',
        'population_threshold': '3–4 insects / sq.m.',
        'typical_season': 'Wet Season',
        'color': 'success',
        'records': [
            {'period': 'WS-2021', 'area_has': 16.0},
            {'period': 'WS-2022', 'area_has': 23.0},
            {'period': 'WS-2023', 'area_has': 51.0},
            {'period': 'WS-2024', 'area_has': 42.0},
            {'period': 'WS-2025', 'area_has': 17.0},
        ],
    },
    'eggplant_fruit_borer': {
        'crop': 'Eggplant', 'pest': 'Fruit Borer',
        'population_threshold': '6 larvae / plant',
        'typical_season': 'Dry Season',
        'color': 'purple',
        'records': [
            {'period': 'Jan–May 2022',       'area_has': 4.0},
            {'period': 'Oct 2022–Jan 2023',  'area_has': 3.0},
            {'period': 'Jan–Apr 2024',       'area_has': 6.0},
            {'period': 'Oct 2024–Jan 2025',  'area_has': 5.0},
        ],
    },
    'mango_hoppers': {
        'crop': 'Mango', 'pest': 'Mango Hoppers',
        'population_threshold': '51 insects / flower panicle',
        'typical_season': 'Dry Season',
        'color': 'warning',
        'records': [
            {'period': 'Nov–Dec 2021',      'area_has': 15.0},
            {'period': 'Nov–Dec 2022',      'area_has': 18.0},
            {'period': 'Jan–Feb 2023',      'area_has': 21.0},
            {'period': 'Nov–Dec 2024 (A)',  'area_has': 17.0},
            {'period': 'Nov–Dec 2024 (B)',  'area_has': 14.0},
        ],
    },
}


#: Month names as the outbreak periods write them, including the abbreviations
#: the records actually use.
_MONTH_NUM = {m.lower()[:3]: i for i, m in enumerate(MONTH_NAMES) if m}

#: "WS-2021" / "DS-2022" -- a whole season, named outright.
_SEASON_CODE_RE = re.compile(r'^(WS|DS)-(\d{4})$', re.I)
#: "Jan-May 2022" -- two months inside one year.
_MONTH_RANGE_RE = re.compile(
    r'^([A-Za-z]{3,9})\s*[-–]\s*([A-Za-z]{3,9})\s+(\d{4})$')
#: "Oct 2022-Jan 2023" -- a range that crosses a year boundary.
_CROSS_YEAR_RE = re.compile(
    r'^([A-Za-z]{3,9})\s+(\d{4})\s*[-–]\s*([A-Za-z]{3,9})\s+(\d{4})$')
#: A trailing "(A)" / "(B)" distinguishes two records of the same period.
_SUFFIX_RE = re.compile(r'\s*\([A-Za-z0-9]+\)\s*$')

#: Balanga's wet season, the same rule the observation records use
#: (analytics.build_crop_records: 'Wet' if 6 <= month <= 11 else 'Dry').
SEASON_WET, SEASON_DRY = 'Wet', 'Dry'


def _season_of_month(month):
    return SEASON_WET if 6 <= month <= 11 else SEASON_DRY


def parse_outbreak_period(period):
    """(year, season) for one official outbreak record's period string.

    The records are written the way the Agriculture Office writes them, in four
    shapes: "WS-2021", "Jan-May 2022", "Oct 2022-Jan 2023" and "Nov-Dec 2024
    (A)". A filter cannot guess at those in the browser, so they are parsed
    here, once, and each record carries its own year and season.

    A RANGE THAT CROSSES A YEAR is filed under the year it STARTS -- "Oct
    2022-Jan 2023" is 2022 -- which is also the order the chart already draws
    them in. Its season likewise comes from the month it starts.

    Returns (None, None) for anything unrecognised: an unparsed record stays
    visible under "All years" rather than vanishing from the page.
    """
    text = _SUFFIX_RE.sub('', str(period or '').strip())

    m = _SEASON_CODE_RE.match(text)
    if m:
        return int(m.group(2)), (SEASON_WET if m.group(1).upper() == 'WS'
                                 else SEASON_DRY)

    m = _CROSS_YEAR_RE.match(text)
    if m:
        start = _MONTH_NUM.get(m.group(1).lower()[:3])
        if start:
            return int(m.group(2)), _season_of_month(start)
        return None, None

    m = _MONTH_RANGE_RE.match(text)
    if m:
        start = _MONTH_NUM.get(m.group(1).lower()[:3])
        if start:
            return int(m.group(3)), _season_of_month(start)
    return None, None


def outbreak_records_with_periods(records):
    """`records` with each record's year and season attached, as NEW objects.

    A DEEP copy on purpose. OUTBREAK_RECORDS is a module global shared by every
    request in the process; writing the parsed fields into it would be a
    per-request mutation of state the next visitor also reads.
    """
    out = {}
    for key, series in records.items():
        rows = []
        for row in series.get('records') or []:
            year, season = parse_outbreak_period(row.get('period'))
            fresh = dict(row)
            fresh['year'] = year
            fresh['season'] = season
            rows.append(fresh)
        fresh_series = dict(series)
        fresh_series['records'] = rows
        fresh_series['years'] = sorted({r['year'] for r in rows
                                        if r['year'] is not None})
        out[key] = fresh_series
    return out


def outbreak_years_by_crop(records):
    """{crop slug: [years]} across every series that crop's chart draws."""
    years = {}
    for series in records.values():
        slug = str(series.get('crop') or '').lower()
        for row in series.get('records') or []:
            if row.get('year') is not None:
                years.setdefault(slug, set()).add(row['year'])
    return {slug: sorted(found) for slug, found in years.items()}


def _get_pagasa_advisory(month: int) -> str:
    """A short seasonal advisory for the month, quoting Balanga's 1991–2020
    NASA POWER average rainfall. The season is decided by the month (wet
    June–November, dry December–May, with May and December as the turns),
    the same seasons the rest of the system uses."""
    d = CLIMATE_NORMALS.get(month, {})
    if not d:
        return ''
    rainfall = d['rainfall']
    month_name = d['month']
    if month in (7, 8, 9):
        return (
            f'{month_name} is in Balanga\'s PEAK WET SEASON. '
            f'Average rainfall is {rainfall} mm (NASA POWER, 1991–2020) — '
            'conditions strongly favor Brown Planthopper, Leaf Folder, and fungal disease outbreaks.'
        )
    if month in (6, 10, 11):
        return (
            f'{month_name} is in Balanga\'s WET SEASON ({rainfall} mm average rainfall). '
            'Keep field monitoring frequent.'
        )
    if month in (5, 12):
        return (
            f'{month_name} is transitioning between seasons ({rainfall} mm avg rainfall). '
            'Monitor for stem borer activity and green leafhoppers (tungro vector).'
        )
    return (
        f'{month_name} is in Balanga\'s DRY SEASON ({rainfall} mm avg rainfall). '
        'Low rainfall reduces fungal disease risk, but insect pests remain active.'
    )


# ── Weather provenance (transparency metadata — NEVER a model feature) ────────
#
# The Predict form offers three ways to FILL the five environmental inputs:
# type them (manual), retrieve them live (current), or load a validated
# historical month (historical). Whichever is used, the user reviews and
# submits the same editable fields, and the model sees only those five numbers.
# The helpers below merely record which method was used, so a reader of the
# History table or the thesis appendix can see where a row's numbers came from.

#: How the Predict form may fill the five environmental inputs. 'current' --
#: live retrieval from Visual Crossing -- was removed from the UI; the LABEL for
#: it stays below because 30 saved predictions carry it and the History table
#: and the prediction-details card must go on rendering them correctly.
WEATHER_MODES = ('manual', 'historical')

WEATHER_SOURCE_LABELS = {
    'manual':     'Manual Input',
    'current':    'Visual Crossing',
    'historical': 'Historical Dataset',
}

#: How a stored row's rainfall figure was aggregated. 'month_to_date' belongs to
#: the removed live-retrieval path and is never written again; it stays named
#: here because saved rows carry it and the result card still reads it.
#: 'month_to_date' belongs to the removed live-retrieval path and is never
#: written again; 'monthly_total' was the old fixed reference file's real
#: monthly total, also no longer written. Historical now serves
#: 'dataset_monthly_mean' -- the mean of the uploaded rows for that month --
#: and is named separately rather than borrowing a label that would overclaim
#: it. All three stay listed because saved rows carry them.
_RAINFALL_AGG_TYPES = ('month_to_date', 'monthly_total', 'dataset_monthly_mean')

# The five values a provider can pre-fill, used for the "was it edited?" diff.
_WEATHER_VALUE_FIELDS = ('temp', 'tempmax', 'tempmin', 'humidity', 'rainfall')


def _iso_date_or_none(value):
    """Accept only a well-formed YYYY-MM-DD string; anything else -> None."""
    value = (value or '').strip()
    try:
        return datetime.strptime(value, '%Y-%m-%d').date().isoformat()
    except ValueError:
        return None


def _int_or_none(value, lo=None, hi=None):
    try:
        n = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    if lo is not None and n < lo:
        return None
    if hi is not None and n > hi:
        return None
    return n


def _weather_values_edited(form, submitted):
    """Was any PRE-FILLED value changed before submission?

    The browser posts ``weather_snapshot`` — a JSON copy of exactly what the
    provider returned — so the flag is re-derived here from the snapshot rather
    than trusted from the client. Returns 1, 0, or None when no snapshot is
    available to compare against.
    """
    try:
        snapshot = json.loads(form.get('weather_snapshot') or '')
    except (TypeError, ValueError):
        snapshot = None
    if not isinstance(snapshot, dict) or not snapshot:
        return None

    for field in _WEATHER_VALUE_FIELDS:
        original  = snapshot.get(field)
        entered   = submitted.get(field)
        if original is None:
            # A field the provider left blank (e.g. incomplete daily rainfall)
            # counts as edited once the user supplies a number.
            if entered is not None:
                return 1
            continue
        try:
            if entered is None or abs(float(original) - float(entered)) > 1e-6:
                return 1
        except (TypeError, ValueError):
            return 1
    return 0


def _crops_without_data():
    """Crops whose data is not in the current dataset (the one-dataset
    import holds only the crops its file had). Their option is greyed out on
    Predict and a prediction for them is refused with a plain reason."""
    from app import datasets as ds
    out = []
    for ct in CROP_TYPES:
        meta = ds.DATASETS.get(ct.lower())
        if meta and not os.path.exists(meta['path']):
            out.append(ct)
    return out


def _build_weather_meta(form, submitted):
    """Derive the 11 provenance columns from the submitted form.

    Defensive by design: if a non-manual mode arrives without the provenance
    that mode requires (for example the user switched to Current but never
    pressed Get Current Weather), the row is recorded as Manual Input rather
    than claiming a source it cannot substantiate.
    """
    mode = (form.get('weather_mode') or 'manual').strip().lower()
    if mode not in WEATHER_MODES:
        mode = 'manual'

    ref_year       = _int_or_none(form.get('weather_reference_year'), 1900, 2999)
    ref_month      = _int_or_none(form.get('weather_reference_month'), 1, 12)

    if mode == 'historical' and not (ref_year and ref_month):
        mode = 'manual'

    meta = {
        'weather_source':            WEATHER_SOURCE_LABELS[mode],
        'weather_mode':              mode,
        'weather_retrieved_at':      None,
        'weather_reference_date':    None,
        'weather_reference_year':    None,
        'weather_reference_month':   None,
        'weather_modified_by_user':  None,
        'rainfall_aggregation_type': 'manual',
        'rainfall_period_start':     None,
        'rainfall_period_end':       None,
        'rainfall_is_partial':       None,
    }
    if mode == 'manual':
        # Nothing was pre-filled, so there is nothing to have been edited.
        return meta

    meta['weather_modified_by_user'] = _weather_values_edited(form, submitted)

    # Historical is the only pre-filling source left. The 'current' branch that
    # stood here recorded a live retrieval's timestamp, reference date and
    # month-to-date rainfall window; with the option gone from WEATHER_MODES it
    # had become unreachable, so it went rather than sitting here looking live.
    # Nothing about STORED rows changes: WEATHER_SOURCE_LABELS keeps its
    # 'current' entry, and every reader of the 30 saved Visual Crossing rows --
    # History, the prediction-details card, model_metadata -- reads the columns
    # those rows already carry.
    # A month the NASA POWER reference holds is a real monthly total; a month
    # it does not have came from the training dataset and is the mean of that
    # month's rows (app/weather_providers.HistoricalProvider).
    try:
        from app.weather_providers import HistoricalProvider
        fixed = (ref_month is not None
                 and int(ref_month) in HistoricalProvider()._fixed_months(ref_year))
    except Exception:                                           # noqa: BLE001
        fixed = False
    meta.update({
        'weather_reference_year':    ref_year,
        'weather_reference_month':   ref_month,
        'rainfall_aggregation_type': 'monthly_total' if fixed else 'dataset_monthly_mean',
    })
    return meta


def _save_prediction(crop_type, barangay, month, temp, tempmax, tempmin,
                     humidity, rainfall, growth_stage, predicted_pest, severity,
                     confidence, predicted_by=None, weather_meta=None):
    """Persist one prediction.

    ``weather_meta`` records HOW the five environmental values reached the
    form (typed manually, retrieved live, or loaded from the validated
    historical file). It is transparency/audit metadata only — it played no
    part in the prediction above and is never read back as a model feature.
    """
    wm = weather_meta or {}
    conn = get_db()
    conn.execute("""
        INSERT INTO predictions
          (crop_type, barangay, month, temp, tempmax, tempmin,
           humidity, rainfall, growth_stage, predicted_pest, severity,
           confidence, predicted_by,
           weather_source, weather_mode, weather_retrieved_at,
           weather_reference_date, weather_reference_year,
           weather_reference_month, weather_modified_by_user,
           rainfall_aggregation_type, rainfall_period_start,
           rainfall_period_end, rainfall_is_partial)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (crop_type, barangay, month, temp, tempmax, tempmin,
          humidity, rainfall, growth_stage, predicted_pest, severity,
          confidence, predicted_by,
          wm.get('weather_source'), wm.get('weather_mode'),
          wm.get('weather_retrieved_at'), wm.get('weather_reference_date'),
          wm.get('weather_reference_year'), wm.get('weather_reference_month'),
          wm.get('weather_modified_by_user'),
          wm.get('rainfall_aggregation_type'), wm.get('rainfall_period_start'),
          wm.get('rainfall_period_end'), wm.get('rainfall_is_partial')))
    conn.commit()
    conn.close()


def _load_db_chart_data(barangay_filter='All', crop_filter='All',
                        date_from=None, date_to=None):
    conn = get_db()

    where, params = _dashboard_filter_sql(barangay_filter, crop_filter,
                                          date_from, date_to)

    monthly_rows = conn.execute(
        f'SELECT month, COUNT(*) as cnt FROM predictions {where} '
        f'GROUP BY month ORDER BY month',
        params
    ).fetchall()

    pest_rows = conn.execute(
        f'SELECT predicted_pest, COUNT(*) as cnt FROM predictions {where} '
        f'GROUP BY predicted_pest ORDER BY cnt DESC',
        params
    ).fetchall()

    sev_rows = conn.execute(
        f'SELECT severity, COUNT(*) as cnt FROM predictions {where} '
        f'GROUP BY severity',
        params
    ).fetchall()

    recent_rows = conn.execute(
        f'SELECT * FROM predictions {where} ORDER BY created_at DESC LIMIT 10',
        params
    ).fetchall()

    total = conn.execute(
        f'SELECT COUNT(*) as cnt FROM predictions {where}', params
    ).fetchone()['cnt']

    conn.close()

    monthly_data = {
        'labels': [MONTH_NAMES[int(r['month'])] for r in monthly_rows],
        'values': [r['cnt'] for r in monthly_rows],
        'ylabel': 'Prediction Count',
    }
    pest_data = {
        'labels': [r['predicted_pest'] for r in pest_rows],
        'values': [r['cnt'] for r in pest_rows],
    }
    sev_order  = ['Low', 'Moderate', 'High']
    sev_lookup = {r['severity']: r['cnt'] for r in sev_rows}
    sev_data   = {
        'labels': [s for s in sev_order if s in sev_lookup],
        'values': [sev_lookup[s] for s in sev_order if s in sev_lookup],
    }

    recent = []
    for row in recent_rows:
        r = dict(row)
        try:
            r['created_at_fmt'] = datetime.fromisoformat(
                r['created_at']
            ).strftime('%b %d, %Y %H:%M')
        except Exception:
            r['created_at_fmt'] = r.get('created_at', '')
        recent.append(r)

    return monthly_data, pest_data, sev_data, recent, total


def load_evaluation():
    path = os.path.join(MODELS_DIR, 'evaluation_results.json')
    if os.path.exists(path):
        with open(path) as f:
            return json.load(f)
    return {}


_PEST_EXCLUDED_CACHE = {}


def pest_training_exclusions() -> dict:
    """How many prepared Rice rows the PEST model deliberately does not see.

    train_model.train_pest_model() drops every `synthetic_reason ==
    'climate_coverage'` row: those rows exist to teach the weather->SEVERITY
    relationship over a wider environmental envelope, and their widened
    within-month variance would dilute the pest<->season signal. That is the real
    reason the pest hold-out is smaller than the severity hold-out, and the
    dashboard states it rather than guessing.

    Read from the prepared dataset and memoised on (mtime, size) so a dashboard
    render never re-parses an unchanged CSV. Returns empty values if the dataset
    or the provenance column is absent - the template then omits the sentence
    instead of printing a stale number.
    """
    path = P.rice_table()
    if not os.path.exists(path):
        return {'available': False}
    try:
        st = os.stat(path)
        key = (st.st_mtime_ns, st.st_size)
        if _PEST_EXCLUDED_CACHE.get('key') == key:
            return _PEST_EXCLUDED_CACHE['value']
        df = pd.read_csv(path, usecols=['synthetic_reason'])
        excluded = int((df['synthetic_reason'] == 'climate_coverage').sum())
        value = {'available': excluded > 0,
                 'excluded_rows': excluded,
                 'total_rows': int(len(df)),
                 'pest_rows': int(len(df)) - excluded}
        _PEST_EXCLUDED_CACHE.update(key=key, value=value)
        return value
    except Exception:
        return {'available': False}


def _report_generated_at(filename: str):
    """Last-modified timestamp of a metric report in models/, or None.

    The reports carry no self-declared generation time, so the file mtime is the
    only honest render-time answer for "when was this measured". Used to disclose
    that the Rice and the Mango/Eggplant feature-importance figures come from two
    separately-generated reports rather than one run.
    """
    path = os.path.join(MODELS_DIR, filename)
    if not os.path.exists(path):
        return None
    try:
        return datetime.fromtimestamp(os.path.getmtime(path))
    except Exception:
        return None


def load_crop_models():
    """Compact Mango/Eggplant Random Forest metrics for the dashboard. Each crop
    is read from its OWN report, falling back to the legacy combined report
    while it has not been retrained on its own (mlops.crop_report). Returns {}
    if neither exists."""
    from app import mlops
    rep = {}
    off = set(mlops.crops_without_data())      # no data → model not active
    for crop in ('mango', 'eggplant'):
        if crop in off:
            continue
        section = mlops.crop_report(crop).get(crop)
        if section:
            rep[crop] = section
    if not rep:
        return {}

    def _m(d):
        cv = d.get('cross_validation', {})
        # precision/recall ARE computed by train_crop_rf.py (weighted average, the
        # same methodology as the Rice evaluate_model.py) — surface them so the
        # dashboard table is consistent across all crops instead of showing "—".
        return {
            'accuracy':  d.get('accuracy'),
            'precision': d.get('precision'),
            'recall':    d.get('recall'),
            'f1':        d.get('f1_score'),
            'cv_mean':   cv.get('mean_accuracy'),
            'cv_std':    cv.get('std'),
        }

    out = {}
    if 'mango' in rep:
        out['mango_pest']     = _m(rep['mango']['pest_model'])
        out['mango_severity'] = _m(rep['mango']['severity_model'])
        out['mango_classes']  = rep['mango'].get('pest_classes', [])
        out['mango_pest_fi']  = rep['mango']['pest_model'].get('feature_importance', [])
    if 'eggplant' in rep:
        out['eggplant_severity'] = _m(rep['eggplant']['severity_model'])
        # Eggplant is now multi-class — surface its pest model + classes when present.
        if 'pest_model' in rep['eggplant']:
            out['eggplant_pest']    = _m(rep['eggplant']['pest_model'])
            out['eggplant_classes'] = rep['eggplant'].get('pest_classes', [])
            out['eggplant_pest_fi'] = rep['eggplant']['pest_model'].get('feature_importance', [])
    return out


def _build_pagasa_chart_data() -> dict:
    """Balanga's monthly climate averages (NASA POWER 1991–2020) for Chart.js."""
    months    = [CLIMATE_NORMALS[m]['month'][:3] for m in range(1, 13)]
    rainfall  = [CLIMATE_NORMALS[m]['rainfall']  for m in range(1, 13)]
    max_temps = [CLIMATE_NORMALS[m]['max_temp']   for m in range(1, 13)]
    min_temps = [CLIMATE_NORMALS[m]['min_temp']   for m in range(1, 13)]
    return {'labels': months, 'rainfall': rainfall,
            'max_temp': max_temps, 'min_temp': min_temps}


#: Which managed dataset backs each crop's observation layer. Rice reads the
#: prepared feature table; Mango/Eggplant read their training tables. Shared by
#: Crop Intelligence and Trends & Forecast, which describe the same three files.
_CROP_DATASET_KEY = {'Rice': 'rice', 'Mango': 'mango', 'Eggplant': 'eggplant'}


def _observation_availability() -> dict:
    """Is each crop's Project Observation Dataset actually on disk right now?

    Crop Intelligence and Trends & Forecast both describe the observation layer
    in prose — "the richest documented crop", "the yearly rhythm seen in past
    records". Every one of those sentences is a claim ABOUT A FILE, so a page
    that makes them has to be able to tell whether that file is still there. The
    computed halves of both pages already degrade on their own
    (``analytics.build_crop_records`` skips a path that does not exist), which is
    exactly what made the prose dangerous: the numbers went blank while the
    sentences kept asserting.

    Presence comes from ``mlops.dataset_state``, the same probe the ML
    Management and Prediction pages use, so this page cannot disagree with them
    about whether a dataset exists. The removed/unavailable distinction comes
    from ``datasets.dataset_status``: an administrator's deliberate removal is
    recoverable from a snapshot, a file that merely vanished is not, and the two
    must not be described with the same words.

    Returns ``{crop: {'available', 'state', 'label', 'sub', 'phrase',
    'note'}}`` — the wording variants are built here rather than in the
    template so 'removed' and 'unavailable' are phrased in one place.
    """
    from app import datasets as ds_mod, mlops

    out = {}
    for crop, key in _CROP_DATASET_KEY.items():
        try:
            missing = mlops.dataset_state(key) == mlops.DATASET_STATE_MISSING
            status = ds_mod.dataset_status(key) if missing else None
        except Exception:                                       # noqa: BLE001
            # Never let a status probe break a read-only reference page. An
            # unknown state is reported as available so the page keeps its
            # normal wording rather than inventing a removal.
            missing, status = False, None
        if not missing:
            out[crop] = {'available': True, 'state': 'present',
                         'label': '', 'sub': '', 'phrase': '', 'note': ''}
            continue
        removed = (status == 'Removed')
        out[crop] = {
            'available': False,
            'state':  'removed' if removed else 'unavailable',
            # Tile value + tile subtitle, so a blank figure reads as a state
            # rather than as a missing number.
            'label':  'No data' if removed else 'Dataset unavailable',
            'sub':    'Not in the current dataset' if removed
                      else 'Observation dataset unavailable',
            # Drops into the middle of a sentence: "the Rice observation
            # dataset <phrase>, so ...".
            'phrase': 'was removed' if removed else 'could not be read',
            'note':   ('There is no %s data in the current dataset. A backup was '
                       'kept — Restore on Dataset Management brings it back.'
                       % crop) if removed else
                      ('The %s observation dataset could not be read, so nothing '
                       'on this page is computed from it.' % crop),
        }
    return out


#: Every reason Crop Intelligence may hide a crop's official government records.
#: Change 7 (administrator suppression) appends 'suppressed'. Nothing that READS
#: the resolver's answer depends on this list: the template branches on
#: `visible` / `toggle_allowed`, and a reason it has no wording for still gets a
#: generic notice.
GOV_HIDE_REASONS = ('dataset_removed',)


def _gov_shown() -> dict:
    """The resolver's answer for a crop whose records are shown normally."""
    return {'visible': True, 'reason': None, 'toggle_allowed': False}


def gov_record_visibility(show_reference=False, *, observation=None) -> dict:
    """Should each crop's government records block be shown on Crop Intelligence?

    The SINGLE source of truth for that question. Called once per request by
    the route, and read by the template's per-crop layout macro; nothing else
    decides it.

    Returns ``{crop: {'visible', 'reason', 'toggle_allowed'}}`` for every crop in
    CROP_TYPES, in that order:

      * visible         render the block open (True) or collapsed (False)
      * reason          None when nothing is hidden, else one of GOV_HIDE_REASONS
      * toggle_allowed  whether the reader may reveal a hidden block. False with
                        visible=False means the block is not sent at all.

    ``show_reference`` is the reveal request for toggleable hiding; the route
    passes False, so hidden-by-default is the only server-rendered state.
    ``observation`` is the route's ``_observation_availability()`` result, passed
    in so the analysis gate and this gate read ONE probe per request (the probe
    hashes every dataset file). Omitted, the resolver probes for itself.

    Inputs today — dataset absence only, deliberate or not:
        dataset present  -> visible=True,           reason=None,              toggle_allowed=False
        dataset absent   -> visible=show_reference, reason='dataset_removed', toggle_allowed=True

    Change 7 adds a suppression input HERE (suppressed -> visible=False,
    reason='suppressed', toggle_allowed=False, overriding the above) and may add
    keys; it must not change this signature or remove these three keys.

    Fails open: if the probe raises, every crop reads as shown — the same
    "unknown degrades to normal" rule as _model_removal_states below.
    """
    try:
        if observation is None:
            observation = _observation_availability()
        out = {}
        for crop in CROP_TYPES:
            state = observation.get(crop) or {}
            if state.get('available', True):
                out[crop] = _gov_shown()
            else:
                out[crop] = {'visible': bool(show_reference),
                             'reason': 'dataset_removed',
                             'toggle_allowed': True}
        return out
    except Exception:                                           # noqa: BLE001
        return {crop: _gov_shown() for crop in CROP_TYPES}


def _model_removal_states() -> dict:
    """``{track: describe(track)}`` for the public pages, never raising.

    The dashboard is the first page an administrator lands on; a status probe
    that throws must not be what takes it down. An unknown state degrades to
    "everything is deployed", which keeps the page's normal wording rather than
    inventing a removal.
    """
    try:
        from app import model_removal
        # Live tracks only. The legacy 'crops' track shares filenames with the
        # independent Mango and Eggplant models, so removing Mango leaves it
        # "unavailable" -- and the dashboard would then raise a second, false
        # "no model deployed" alert for a track nobody can train or remove.
        states = model_removal.all_states()
        return {t: states[t] for t in model_removal.ui_tracks() if t in states}
    except Exception:                                           # noqa: BLE001
        return {}


def _dataset_removal_states() -> dict:
    """Which managed datasets are absent, and how to describe them.

    The dashboard needs this for the same reason the model states are needed:
    Crop Intelligence already declares a removed dataset and the dashboard did
    not, so the two pages disagreed about the same fact. Uses the same
    ``datasets.dataset_status`` probe every other surface uses, and never
    raises — a status probe must not be what takes the landing page down.
    """
    out = {}
    try:
        from app import datasets as ds_mod
        for key, meta in ds_mod.DATASETS.items():
            status = ds_mod.dataset_status(key)
            state = ds_mod.read_state(key)
            out[key] = {
                'key': key,
                'label': meta['label'],
                'available': status not in ('Removed', 'Validation Failed'),
                'status': status,
                'removed': status == 'Removed',
                'removed_at': state.get('removed_at'),
            }
    except Exception:                                           # noqa: BLE001
        return {}
    return out


def _crop_year_coverage(observation=None) -> dict:
    """Which years each crop's records actually cover, read from the datasets.

    Trends & Forecast used to state this as a literal — "Rice 2019–2023;
    Mango/Eggplant 2014–2024" — and the Rice half had been wrong for weeks: the
    prepared Rice table now runs 2014–2026. A hand-maintained figure describing
    a file that a pipeline rewrites is a figure that goes stale silently, so the
    sentence is built here from the data instead.

    The ranges come from ``analytics.crop_provenance()``, which is the same
    cached per-crop summary Crop Intelligence renders, so the two pages cannot
    disagree about coverage. Cost is one cached parse of the three prepared
    tables per process — the page already parses them for
    ``build_crop_records()`` — so this is not a per-request read.

    A crop whose dataset is absent has no coverage to report; rather than
    quietly dropping it (which would leave a sentence that reads as complete),
    it is named as absent. Crops that share a range are grouped so the sentence
    stays short, and the "different years" framing is only used when the ranges
    genuinely differ.

    Returns ``{'note', 'ranges', 'span', 'span_years', 'span_paren'}``.
    ``span`` / ``span_years`` describe the union of the readable crops and back
    the exploratory panel's "the whole N-year record" phrasing. ``span_paren``
    is that span pre-wrapped as `` (2014–2026)`` — or the empty string when
    nothing is readable — so a sentence that merely mentions the coverage in
    passing can drop it cleanly instead of rendering an empty bracket.

    ``observation`` is optional. Without it the absent-crop wording falls back to
    "could not be read", which is why the app-wide context processor omits it:
    that keeps the global cheap (one cached provenance read, no per-request
    dataset probe). A page that needs the removed-vs-unavailable distinction
    passes its own, and the explicit value wins over the global.
    """
    observation = observation or {}
    try:
        prov = analytics.crop_provenance()
    except Exception:                                           # noqa: BLE001
        # A coverage note is a nicety; it must never take the page down.
        prov = {}

    ranges, absent, years = {}, [], []
    for crop in _CROP_DATASET_KEY:
        rng = (prov.get(crop) or {}).get('year_range') or ''
        if rng:
            ranges[crop] = rng
            for part in rng.split('–'):
                try:
                    years.append(int(part))
                except ValueError:
                    pass
        else:
            absent.append(crop)

    # Group crops that share a range, in the fixed Rice/Mango/Eggplant order.
    groups = []
    for crop, rng in ranges.items():
        for g in groups:
            if g['range'] == rng:
                g['crops'].append(crop)
                break
        else:
            groups.append({'range': rng, 'crops': [crop]})

    def _join(items):
        items = list(items)
        if len(items) <= 1:
            return items[0] if items else ''
        return '%s and %s' % (', '.join(items[:-1]), items[-1])

    if not groups:
        note = 'Recorded year coverage is unavailable.'
    elif len(groups) == 1:
        note = '%s %s %s.' % (
            _join(groups[0]['crops']),
            'span' if len(groups[0]['crops']) > 1 else 'spans',
            groups[0]['range'])
    else:
        note = 'Crops span different years (%s).' % '; '.join(
            '%s %s' % (_join(g['crops']), g['range']) for g in groups)

    if absent:
        # Absent crops are grouped by STATE, not listed one sentence each: an
        # administrator who removed all three should read "the Rice, Mango and
        # Eggplant datasets were removed", not the same clause three times. The
        # two states keep the wording _observation_availability already settled
        # on, so "removed" and "unavailable" are never conflated.
        wording = {'removed':     ('has no data in the current dataset',
                                   'have no data in the current dataset'),
                   'unavailable': ('could not be read', 'could not be read')}
        by_state = {}
        for c in absent:
            by_state.setdefault(
                (observation.get(c) or {}).get('state') or 'unavailable',
                []).append(c)
        for state, crops in by_state.items():
            one, many = wording.get(state, wording['unavailable'])
            if state == 'removed':
                note += ' %s %s.' % (_join(crops), many if len(crops) > 1 else one)
            else:
                note += ' The %s dataset%s %s.' % (
                    _join(crops), 's' if len(crops) > 1 else '',
                    many if len(crops) > 1 else one)

    span = ('%d–%d' % (min(years), max(years))
            if years and min(years) != max(years)
            else (str(years[0]) if years else ''))
    return {
        'note':       note,
        'ranges':     ranges,
        # Crops with NO readable range, in the fixed Rice/Mango/Eggplant order.
        # ``ranges`` alone cannot answer "is this span describing everything?" —
        # a template would have to know how many crops there are to find out, and
        # a hardcoded 3 is the same class of stale literal this whole function
        # exists to remove. A page that prints ``span`` as a standalone figure
        # (About's "Dataset Period") checks this to decide whether the figure
        # needs the qualifying note beside it.
        'absent':     absent,
        # True when every readable crop shares one range, so ``span`` describes
        # each of them rather than being a union that no single crop has. Rice ran
        # 2014–2026 while Mango/Eggplant stopped at 2024; a lone "2014–2026" would
        # then have been literally true of the union and false of two crops out of
        # three. Same purpose as ``absent``: it tells a page printing ``span`` on
        # its own whether the figure needs the note beside it.
        'uniform':    len(set(ranges.values())) <= 1,
        'span':       span,
        'span_paren': (' (%s)' % span) if span else '',
        # Inclusive, so 2014–2026 is 13 years — the figure the exploratory
        # panel prints. None when nothing is readable.
        'span_years': (max(years) - min(years) + 1) if years else None,
    }


class _LazyCoverage:
    """``coverage`` for templates that only mention the year span in passing.

    Every page inherits ``base.html``, which publishes the recorded year span as
    a meta tag for ``static/js/main.js``. Computing the coverage eagerly on each
    of those renders would be waste, so this defers the work to first attribute
    access and caches it for the rest of the request. Templates that never touch
    ``coverage`` pay nothing at all.

    Deliberately built per request rather than once per process: the underlying
    ``crop_provenance()`` cache is invalidated when a dataset changes, and a
    long-lived wrapper would pin a stale copy past that invalidation.
    """

    __slots__ = ('_data',)

    def __init__(self):
        self._data = None

    def _resolve(self):
        if self._data is None:
            self._data = _crop_year_coverage()
        return self._data

    def __getattr__(self, name):
        # Only the payload's own keys resolve. Anything else — including the
        # dunders Jinja probes for (__html__, __getitem__ on old-style checks) —
        # must raise AttributeError so those probes fail normally.
        if name.startswith('_'):
            raise AttributeError(name)
        try:
            return self._resolve()[name]
        except KeyError:
            raise AttributeError(name) from None

    def __getitem__(self, key):
        return self._resolve()[key]


@main.app_context_processor
def _inject_coverage():
    """Make the computed dataset year coverage available to every template.

    base.html publishes it as a meta tag, and any page that states the coverage
    in prose reads it from here rather than carrying a literal — the literals are
    exactly what went stale. Lazy, so this costs nothing on a template that does
    not use it, and overridden by any route that passes its own ``coverage``.
    """
    # Crops the current dataset has no rows for (one dataset): every page
    # greys them out the same way. Overridden by a route that passes its own.
    return {'coverage': _LazyCoverage(), 'crops_without_data': _crops_without_data(),
            'weather_span': _weather_span()}


def _weather_span():
    """'January 1991 – September 2026': what the built-in NASA weather
    reference covers (complete months), for the pages that describe it."""
    try:
        from app import weather_reference as wr
        m = wr.monthly()
        if m is None or m.empty:
            return ''
        import calendar as _cal
        f, l = m.iloc[0], m.iloc[-1]
        return '%s %d – %s %d' % (_cal.month_name[int(f['Month'])], int(f['Year']),
                                  _cal.month_name[int(l['Month'])], int(l['Year']))
    except Exception:                                           # noqa: BLE001
        return ''


#: What a dashboard date box accepts. The browser's own date input produces
#: exactly this, and anything else is a typed URL.
_DATE_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')


def parse_date_range(date_from, date_to):
    """(from, to, problems) for the dashboard's date filter.

    A date that is not a real YYYY-MM-DD, or a range that ends before it
    starts, is REFUSED and named in `problems` rather than quietly dropped: a
    page that ignores half of what you asked for, and says nothing, is how
    someone ends up reading the wrong rows and believing them.

    Both ends are optional and independent -- "everything since June" and
    "everything up to June" are both ordinary questions.
    """
    problems = []
    clean = {}
    for label, value in (('from', date_from), ('to', date_to)):
        value = (value or '').strip()
        if not value:
            continue
        if not _DATE_RE.match(value):
            problems.append('The "%s" date must look like YYYY-MM-DD '
                            '(got "%s"), so it was not applied.' % (label, value))
            continue
        try:
            datetime.strptime(value, '%Y-%m-%d')
        except ValueError:
            problems.append('There is no such date as "%s", so the "%s" date '
                            'was not applied.' % (value, label))
            continue
        clean[label] = value
    if 'from' in clean and 'to' in clean and clean['from'] > clean['to']:
        problems.append('The "from" date (%s) is after the "to" date (%s), so '
                        'the date range was not applied.'
                        % (clean['from'], clean['to']))
        clean = {}
    return clean.get('from'), clean.get('to'), problems


def _dashboard_filter_sql(barangay_filter='All', crop_filter='All',
                          date_from=None, date_to=None):
    """Build the WHERE fragment + params shared by every dashboard query.

    Single source of truth for the dashboard filter so the tiles, the charts and
    the Barangay Risk Overview can never disagree about which rows they describe
    (they previously did: three tiles were filtered, one was global, and the
    overview ignored the filter entirely). The date range added here is part of
    that same single source for exactly the same reason -- and the live poller
    (/api/dashboard-status) builds its WHERE here too, so it cannot decide the
    page is stale by counting rows the page is not showing.

    Dates are compared as `date(created_at)`, so a `to` of 2026-09-22 includes
    everything saved that day rather than stopping at midnight.
    """
    clauses, params = [], []
    if barangay_filter and barangay_filter != 'All':
        clauses.append('barangay = ?')
        params.append(barangay_filter)
    if crop_filter and crop_filter != 'All':
        clauses.append('crop_type = ?')
        params.append(crop_filter)
    clean_from, clean_to, _problems = parse_date_range(date_from, date_to)
    if clean_from:
        clauses.append('date(created_at) >= ?')
        params.append(clean_from)
    if clean_to:
        clauses.append('date(created_at) <= ?')
        params.append(clean_to)
    where = ('WHERE ' + ' AND '.join(clauses)) if clauses else ''
    return where, params


def _barangay_risk_summary(barangay_filter='All', crop_filter='All',
                           date_from=None, date_to=None) -> dict:
    """Most recent prediction per barangay WITHIN the active dashboard filter.

    The filter is applied inside the "latest per barangay" subquery, so `latest`
    means "the latest record that matches the filter" — not the latest overall
    record, which could belong to another crop and would silently contradict the
    page header."""
    where, params = _dashboard_filter_sql(barangay_filter, crop_filter,
                                          date_from, date_to)
    conn = get_db()
    rows = conn.execute(f"""
        SELECT p.barangay, p.crop_type, p.predicted_pest, p.severity, p.created_at
        FROM predictions p
        INNER JOIN (
            SELECT barangay, MAX(id) as max_id
            FROM predictions
            {where}
            GROUP BY barangay
        ) latest ON p.id = latest.max_id
        ORDER BY p.barangay
    """, params).fetchall()
    conn.close()
    result = {}
    for row in rows:
        result[row['barangay']] = dict(row)
    return result


def _crop_risk_summary(barangay_filter='All', crop_filter='All',
                       date_from=None, date_to=None) -> dict:
    """Risk score per crop over the WHOLE filtered set (High=3/Moderate=2/Low=1).

    Previously the Highest-Risk Crop tile was derived from the 10 rows of the
    `recent` list, so it described the last ten predictions rather than the
    records the rest of the page is describing."""
    where, params = _dashboard_filter_sql(barangay_filter, crop_filter,
                                          date_from, date_to)
    conn = get_db()
    rows = conn.execute(
        f'SELECT crop_type, severity, COUNT(*) AS cnt FROM predictions {where} '
        f'GROUP BY crop_type, severity', params
    ).fetchall()
    conn.close()
    rank = {'High': 3, 'Moderate': 2, 'Low': 1}
    scores = {}
    for row in rows:
        crop = row['crop_type']
        scores[crop] = scores.get(crop, 0) + rank.get(row['severity'], 0) * row['cnt']
    return scores


def _load_gis_barangay_names() -> list:
    """Official barangay names from the prepared GeoJSON (single source for the
    map + the Barangay filter). Falls back to the app BARANGAYS list if the
    prepared layer is not present yet."""
    path = os.path.join(BASE_DIR, 'static', 'gis', 'balanga_barangays.geojson')
    if not os.path.exists(path):
        return sorted(BARANGAYS)
    try:
        with open(path, encoding='utf-8') as f:
            gj = json.load(f)
        names = [ft.get('properties', {}).get('name')
                 for ft in gj.get('features', [])]
        return sorted(n for n in names if n)
    except Exception:
        return sorted(BARANGAYS)


def get_barangays() -> list:
    """Single source of truth for the barangay dropdowns across Predict, History
    and Analytics: the OFFICIAL barangay names from the prepared GeoJSON (Section
    6 — auto-populated, not hard-coded). Falls back to the legacy hard-coded list
    only if the GeoJSON layer is missing."""
    names = _load_gis_barangay_names()
    return names if names else sorted(BARANGAYS)


def _build_outbreak_summary() -> dict:
    """Build summary stats from OUTBREAK_RECORDS for the dashboard panel."""
    summary = {}
    for key, rec in OUTBREAK_RECORDS.items():
        areas = [r['area_has'] for r in rec['records']]
        summary[key] = {
            'crop':    rec['crop'],
            'pest':    rec['pest'],
            'season':  rec['typical_season'],
            'color':   rec['color'],
            'total_records': len(areas),
            'total_area':    round(sum(areas), 1),
            'peak_area':     max(areas),
            'avg_area':      round(sum(areas) / len(areas), 1),
            'periods':       [r['period'] for r in rec['records']],
            'areas':         areas,
        }
    return summary


def _build_dashboard_insights(pest_data, sev_data, barangay_risk, recent,
                              crop_risk=None, crop_filter='All') -> dict:
    """Compose farmer-oriented, decision-support insights for the dashboard from
    data already loaded by the route (no model calls, no extra DB hits beyond
    what the dashboard view already performs). Everything degrades gracefully
    when the prediction log is empty (training-data view).

    EVERY tile describes the SAME filtered set as the rest of the page:
    `pest_data`/`sev_data` come from the filtered chart query, `barangay_risk`
    from the filtered per-barangay query, and `crop_risk` from the filtered
    per-crop query. Nothing is computed over the whole table, and nothing is
    computed over the 10-row `recent` preview."""
    # Most active pest = top of the (count-desc) pest distribution.
    pest_labels = (pest_data or {}).get('labels', [])
    most_active_pest = pest_labels[0] if pest_labels else '—'

    # Severity counts (Low/Moderate/High) for the immediate-recommendation logic.
    sev_lookup = dict(zip((sev_data or {}).get('labels', []),
                          (sev_data or {}).get('values', [])))
    high_n = int(sev_lookup.get('High', 0))
    mod_n  = int(sev_lookup.get('Moderate', 0))
    low_n  = int(sev_lookup.get('Low', 0))

    # Highest-risk barangay = most recent High (else Moderate) prediction.
    rank = {'High': 3, 'Moderate': 2, 'Low': 1}
    hi_bgy, hi_bgy_sev, hi_bgy_pest = '—', None, None
    best = 0
    for bgy, row in (barangay_risk or {}).items():
        sev = row.get('severity')
        if rank.get(sev, 0) > best:
            best, hi_bgy, hi_bgy_sev, hi_bgy_pest = (
                rank.get(sev, 0), bgy, sev, row.get('predicted_pest'))

    # Highest-risk crop = crop with the highest total risk score across the FULL
    # filtered set (not the 10-row `recent` preview). When the user has already
    # pinned a single crop the tile can only echo the filter, so it is suppressed
    # rather than presented as a finding the page did not establish.
    crop_score  = dict(crop_risk or {})
    single_crop = bool(crop_filter and crop_filter != 'All')
    hi_crop = max(crop_score, key=crop_score.get) if crop_score else '—'

    if high_n:
        rec = ('High-risk predictions are present — scout the affected fields now, '
               'verify against action thresholds, and coordinate with the Balanga '
               'City Agriculture Office before treating.')
        rec_level = 'danger'
    elif mod_n:
        rec = ('Moderate risk detected — increase field scouting to weekly and '
               'prepare preventive measures for the months ahead.')
        rec_level = 'warning'
    else:
        rec = ('No elevated risk in the current records — maintain routine weekly '
               'monitoring, especially as the wet season approaches.')
        rec_level = 'success'

    return {
        'most_active_pest':   most_active_pest,
        'highest_risk_bgy':   hi_bgy,
        'highest_risk_bgy_sev':  hi_bgy_sev,
        'highest_risk_bgy_pest': hi_bgy_pest,
        'highest_risk_crop':  hi_crop,
        # False when a single crop is selected: the tile could only restate
        # the filter, so the template hides it instead.
        'show_highest_risk_crop': not single_crop,
        # Executive metrics for the slimmed dashboard (KPI cards replace the
        # standalone severity chart; the high-alert count drives a live KPI).
        'severity_counts':    {'Low': low_n, 'Moderate': mod_n, 'High': high_n},
        'active_high_alerts': high_n,
        'recommendation':     rec,
        'recommendation_level': rec_level,
        'wet_season_advisory': ('Balanga’s wet season (June–November) brings '
            'about 120–520 mm of rain per month on average (NASA POWER, 1991–2020). '
            'Official records confirm Rice '
            'Stem Borer and Rice Bug outbreaks every wet season — prepare monitoring '
            'and traps before June.'),
    }


def _build_dt_outbreak_outlook(growth_stage: str = 'Heading') -> dict:
    """Module 3 — outbreak risk outlook from the EXISTING Decision Tree.

    Surfaces the already-trained classification model (predict.py) as a 12-month
    outlook answering, per month, "will an outbreak occur, and at what risk
    level?". For each calendar month it feeds the monthly climatological MEAN of
    the processed inputs (temp/humidity) into the unchanged Decision Tree,
    holding growth stage fixed at a peak-vulnerability stage to isolate the
    seasonal climate signal.

    The classification pipeline is NOT modified or retrained — this only calls
    predict(). Reads the dataset through analytics.load_features() so it adapts
    to a replacement dataset with flexible column names, and
    falls back to the monthly climate normals for any weather column the dataset does
    not carry, so the outlook stays functional with partial data.

    "Will an outbreak occur?" is a presentation mapping of the model's risk
    output: Low risk -> No, Moderate/High risk -> Yes (the risk level is shown
    alongside so the severity is never lost).
    """
    from collections import Counter

    df = analytics.load_features()
    if df.empty:
        return {'available': False}

    def _month_val(sub, col, default):
        if col in sub.columns and sub[col].notna().any():
            return float(sub[col].mean())
        return float(default)

    sev_rank = {'Low': 1, 'Moderate': 2, 'High': 3}
    months, pests, sev_labels, sev_values, outbreak_flags = [], [], [], [], []
    confidences = []
    rows = []
    humidity_sources = set()
    # Risk-count summary (satisfies "risk prediction count"): full month names
    # grouped by the outlook level the EXISTING Decision Tree returns.
    risk_groups = {'High': [], 'Moderate': [], 'Low': []}

    for m in range(1, 13):
        sub = df[df['Month'] == m]
        if sub.empty:
            continue
        pg = CLIMATE_NORMALS.get(m, {})
        temp     = _month_val(sub, 'temp',     pg.get('mean_temp', 29.0))
        tempmax  = _month_val(sub, 'tempmax',  pg.get('max_temp', 33.0))
        tempmin  = _month_val(sub, 'tempmin',  pg.get('min_temp', 24.0))
        # rainfall is a first-class model feature: use the processed dataset's
        # monthly mean, falling back to the climate normals so the outlook adapts to
        # replacement/partial datasets without breaking.
        rainfall = _month_val(sub, 'rainfall', pg.get('rainfall', 0.0))
        # Humidity (the model's top feature) is resolved through a documented
        # priority chain — processed dataset → weather file → climatology — so
        # the outlook never breaks and adapts to external weather data.
        humidity, h_src = analytics.resolve_monthly_humidity(m, sub)
        humidity_sources.add(h_src)
        try:
            r = rice_predict(m, temp, tempmax, tempmin, humidity, rainfall, growth_stage)
        except Exception:
            continue
        risk   = r['severity']
        occurs = 'Yes' if risk in ('Moderate', 'High') else 'No'
        # Confidence comes straight from the EXISTING model's predict_proba — no
        # retraining. We surface the severity (risk) confidence as the headline
        # number and keep the pest confidence alongside.
        sev_conf  = r.get('severity_confidence')
        pest_conf = r.get('pest_confidence')
        months.append(MONTH_NAMES[m][:3])
        pests.append(r['predicted_pest'])
        sev_labels.append(risk)
        sev_values.append(sev_rank.get(risk, 0))
        outbreak_flags.append(occurs)
        confidences.append(sev_conf)
        rows.append({
            'month':           MONTH_NAMES[m],
            'month_abbr':      MONTH_NAMES[m][:3],
            'pest':            r['predicted_pest'],
            'outbreak':        occurs,
            'risk':            risk,
            'confidence':      sev_conf,
            'pest_confidence': pest_conf,
        })
        if risk in risk_groups:
            risk_groups[risk].append(MONTH_NAMES[m])

    if not months:
        return {'available': False}

    avg_conf = round(sum(c for c in confidences if c is not None) /
                     len([c for c in confidences if c is not None]), 1) \
        if any(c is not None for c in confidences) else None

    # Most likely outbreak pest = modal predicted pest among the months where an
    # outbreak is flagged (fallback: modal pest across all months).
    outbreak_pests = [r['pest'] for r in rows if r['outbreak'] == 'Yes']
    pool = outbreak_pests or pests
    most_likely_pest = Counter(pool).most_common(1)[0][0] if pool else '—'

    return {
        'available':       True,
        'labels':          months,
        'pests':           pests,
        'sev_labels':      sev_labels,
        'sev_values':      sev_values,
        'outbreak_flags':  outbreak_flags,
        'confidences':     confidences,
        'avg_confidence':  avg_conf,
        'rows':            rows,
        'risk_groups':     risk_groups,
        'risk_counts':     {k: len(v) for k, v in risk_groups.items()},
        'outbreak_count':  len(outbreak_pests),
        'most_likely_pest': most_likely_pest,
        'growth_stage':    growth_stage,
        'humidity_source': ' / '.join(sorted(humidity_sources)) if humidity_sources else '—',
        'source': ('Existing Decision Tree (unchanged) applied to monthly '
                   'climatological means of the processed training inputs. '
                   'Confidence is the model\'s own predict_proba — no retraining. '
                   'Demonstration only.'),
    }


def _build_risk_outlook(crop: str) -> dict:
    """Per-crop 12-month Machine-Learning RISK OUTLOOK (Section 3) — reuses the
    EXISTING trained models, never retrains:

      * Rice     → Decision Tree   (delegates to ``_build_dt_outbreak_outlook``)
      * Mango    → Random Forest    (predict_crops.predict_mango_ml)
      * Eggplant → Random Forest    (predict_crops.predict_eggplant_ml)

    For Mango/Eggplant it feeds each calendar month's CLIMATOLOGICAL MEAN of the
    crop's own historical inputs (temp/humidity/rainfall …) into the unchanged
    Random Forest, holding the growth stage at a peak-vulnerability stage to
    isolate the seasonal climate signal — exactly the rice approach, applied to
    the crop's own data. No model is modified; confidence is the model's own
    predict_proba."""
    from collections import Counter

    if crop in _crops_without_data():
        return {'available': False,
                'reason': ('There is no %s data in the current dataset, so no %s '
                           'model is active. Import a dataset that includes %s '
                           'rows.' % (crop, crop, crop))}

    if crop == 'Rice':
        out = _build_dt_outbreak_outlook()
        out['model'] = 'Decision Tree'
        out['crop'] = 'Rice'
        return out

    predictor = predict_mango_ml if crop == 'Mango' else predict_eggplant_ml
    stage     = 'Flowering' if crop == 'Mango' else 'Fruiting'

    # Monthly climatological means from the crop's own hybrid training records.
    recs = [r for r in analytics.build_crop_records() if r['crop'] == crop]
    if not recs:
        return {'available': False}
    by_month = {}
    for r in recs:
        by_month.setdefault(r['month'], []).append(r)

    def _avg(rows, key, default):
        vals = [x[key] for x in rows if x.get(key) is not None]
        return float(sum(vals) / len(vals)) if vals else float(default)

    sev_rank = {'Low': 1, 'Moderate': 2, 'High': 3}
    labels, pests, sev_labels, sev_values = [], [], [], []
    outbreak_flags, confidences, rows = [], [], []
    risk_groups = {'High': [], 'Moderate': [], 'Low': []}

    for m in range(1, 13):
        sub = by_month.get(m)
        if not sub:
            continue
        pg = CLIMATE_NORMALS.get(m, {})
        temp     = _avg(sub, 'temp',     pg.get('mean_temp', 29.0))
        tempmax  = _avg(sub, 'tempmax',  pg.get('max_temp', 33.0))
        tempmin  = _avg(sub, 'tempmin',  pg.get('min_temp', 24.0))
        humidity = _avg(sub, 'humidity', 80.0)
        rainfall = _avg(sub, 'rainfall', pg.get('rainfall', 0.0))
        try:
            res = predictor(m, temp, tempmax, tempmin, humidity, rainfall, stage)
        except Exception:
            continue
        risk   = res['severity']
        occurs = 'Yes' if risk in ('Moderate', 'High') else 'No'
        conf   = res.get('severity_confidence')
        labels.append(MONTH_NAMES[m][:3])
        pests.append(res['predicted_pest'])
        sev_labels.append(risk)
        sev_values.append(sev_rank.get(risk, 0))
        outbreak_flags.append(occurs)
        confidences.append(conf)
        rows.append({
            'month':           MONTH_NAMES[m],
            'month_abbr':      MONTH_NAMES[m][:3],
            'pest':            res['predicted_pest'],
            'outbreak':        occurs,
            'risk':            risk,
            'confidence':      conf,
            'pest_confidence': res.get('pest_confidence'),
        })
        if risk in risk_groups:
            risk_groups[risk].append(MONTH_NAMES[m])

    if not labels:
        return {'available': False}

    confs = [c for c in confidences if c is not None]
    avg_conf = round(sum(confs) / len(confs), 1) if confs else None
    outbreak_pests = [r['pest'] for r in rows if r['outbreak'] == 'Yes']
    pool = outbreak_pests or pests
    most_likely = Counter(pool).most_common(1)[0][0] if pool else '—'

    return {
        'available':       True,
        'model':           'Random Forest',
        'crop':            crop,
        'labels':          labels,
        'pests':           pests,
        'sev_labels':      sev_labels,
        'sev_values':      sev_values,
        'outbreak_flags':  outbreak_flags,
        'confidences':     confidences,
        'avg_confidence':  avg_conf,
        'rows':            rows,
        'risk_groups':     risk_groups,
        'risk_counts':     {k: len(v) for k, v in risk_groups.items()},
        'outbreak_count':  len(outbreak_pests),
        'most_likely_pest': most_likely,
        'growth_stage':    stage,
        'source': (f'Existing {crop} Random Forest (unchanged) applied to monthly '
                   f'climatological means of the crop\'s hybrid training inputs. '
                   f'Confidence is the model\'s own predict_proba — no retraining.'),
    }


def _build_executive_summary(data: dict, dt_outlook: dict) -> dict:
    """Compose the top-of-page executive summary from the analytics bundle and
    the Decision-Tree outlook. Pure presentation aggregation — no model calls."""
    cards = data.get('cards', {})
    meta  = data.get('meta', {})
    prov  = data.get('provenance', {})
    dt_ok = bool(dt_outlook.get('available'))

    # Forecast figures now come from the unified MONTHLY OBSERVATION FREQUENCY
    # projection (records/month), not Area_Affected. Use the dataset's modelling
    # crop (Rice) so the page-level summary matches the trend module's metric.
    # Reuses the existing statistical functions — no model is trained or touched.
    fcast = analytics.build_forecast_modules('Rice', min_end_year=2028)
    lr    = fcast.get('lr_forecast', {})
    sa    = fcast.get('sarima_forecast', {})
    fmeta = fcast.get('meta', {}) or meta

    # Hybrid-dataset composition for the executive summary — CANONICAL counts of the
    # modelling/analytics table itself (matches the EDA, About page and
    # PROJECT_STATUS): real anchors injected (is_real=1) + synthetic rows = total
    # table. This avoids the earlier double-count (6 source records + 268 table =
    # 274); the 268-row table already contains the 2 anchors. Pure presentation
    # counts from the provenance bundle (no model touched).
    n_real  = int(prov.get('n_real_anchors', 0))
    n_synth = int(prov.get('n_synth_rows', 0))

    rc = dt_outlook.get('risk_counts', {}) if dt_ok else {}
    if rc.get('High'):
        highest_risk = 'High'
    elif rc.get('Moderate'):
        highest_risk = 'Moderate'
    elif dt_ok:
        highest_risk = 'Low'
    else:
        highest_risk = '—'

    if lr.get('available'):
        peak_month, peak_val = lr.get('peak_label', '—'), lr.get('peak_value', 0)
    elif sa.get('available'):
        peak_month, peak_val = sa.get('peak_label', '—'), sa.get('peak_value', 0)
    else:
        peak_month, peak_val = '—', 0

    # ── Highest Predicted Risk Month ──────────────────────────────────────────
    # The single highest point in the whole forecast horizon (peak_month, e.g.
    # "Aug 2028") annotated with the Decision Tree's predicted pest + risk for
    # that calendar month — one consistent, cross-module headline finding.
    hrm_label, hrm_pest, hrm_risk = '—', '—', '—'
    if dt_ok and peak_month and peak_month != '—':
        parts = peak_month.split()
        abbr = parts[0] if parts else ''
        for r in dt_outlook.get('rows', []):
            if r.get('month_abbr') == abbr:
                hrm_pest, hrm_risk = r.get('pest', '—'), r.get('risk', '—')
                break
        # Full month name for presentation (e.g. "August 2028").
        _MONTH_FULL = {m[:3]: m for m in MONTH_NAMES[1:]}
        hrm_label = (f"{_MONTH_FULL.get(abbr, abbr)} {parts[1]}"
                     if len(parts) > 1 else _MONTH_FULL.get(abbr, abbr))

    return {
        'total_records':        cards.get('total_records', 0),
        'ground_truth_records': n_real,
        'synthetic_records':    n_synth,
        'total_dataset':        n_real + n_synth,
        'real_year_range':      prov.get('anchor_year_range', '') or prov.get('real_year_range', ''),
        'synth_year_range':     prov.get('synth_year_range', ''),
        'total_area':          cards.get('total_area', 0),
        'dominant_pest':       cards.get('dominant_pest', '—'),
        'most_likely_pest':    dt_outlook.get('most_likely_pest', '—') if dt_ok else '—',
        # Forecast peak is now an observation-frequency value (records/month).
        'forecast_metric':     'count',
        'peak_forecast_month': peak_month,
        'peak_forecast_value': peak_val,
        'highest_risk':        highest_risk,
        'highest_risk_month':  hrm_label,
        'highest_risk_pest':   hrm_pest,
        'highest_risk_level':  hrm_risk,
        'avg_confidence':      dt_outlook.get('avg_confidence') if dt_ok else None,
        'outbreak_months':     dt_outlook.get('outbreak_count', 0) if dt_ok else 0,
        'forecast_horizon':    f"{fmeta.get('fcast_start', '')} – {fmeta.get('fcast_end', '')}".strip(' –'),
        'forecast_period':     f"{fmeta.get('fcast_start', '')} – {fmeta.get('fcast_end', '')}".strip(' –'),
        'forecast_months':     fmeta.get('fcast_months', 0),
        # Per-year illustrative observation activity (records), not hectares.
        'annual_area':         lr.get('fcast_annual', []) if lr.get('available') else [],
        'highlight_years':     fmeta.get('highlight_years', []),
        'year_range':          cards.get('year_range', ''),
    }


# ── Routes ────────────────────────────────────────────────────────────────────

@main.route('/')
def index():
    return render_template('index.html')


@main.route('/analytics')
def analytics_view():
    """Trends & Patterns (Module 1), Linear-Regression forecast (Module 2),
    Decision-Tree outbreak outlook (Module 3), and SARIMA forecast (Module 4).
    Forecasts continue chronologically from the last historical month through
    at least December 2028, and are demonstration-only on the historical
    dataset — kept separate from the classification pipeline."""
    data = analytics.build_all(min_end_year=2028)
    dt_outlook = _build_dt_outbreak_outlook()
    executive  = _build_executive_summary(data, dt_outlook)

    # ── Interactive layer (client-side filtering / insights) ──────────────────
    # Unified descriptive records across all 3 crops (cached parse). No model is
    # touched; nothing is fabricated. (The barangay map and its per-barangay
    # prediction history moved to the Farm Map page.)
    crop_records      = analytics.build_crop_records()

    # Which crop observation datasets are still on disk, and what years they
    # actually cover. This page asserts both in prose — "the yearly rhythm seen
    # in past records", "Crops span different years (...)" — and both assertions
    # were being made regardless of what was on disk. Same probe Crop
    # Intelligence uses, so the two pages cannot disagree.
    observation = _observation_availability()
    coverage    = _crop_year_coverage(observation)

    # NOTE: the approved forecast package is deliberately NOT resolved here. It
    # is crop-dependent and the crop is a client-side filter, so the page fetches
    # it from /api/analytics/crop-modules once the scope is known (see
    # static/js/analytics_dashboard.js). Resolving 'Rice' server-side was dead
    # work: no template ever referenced it.

    # Pass RAW dicts; the template serialises for JS with Jinja's `| tojson`
    # filter (autoescape-safe) and renders tables/cards server-side directly.
    return render_template(
        'analytics.html',
        available=data.get('available', False),
        meta=data.get('meta', {}),
        provenance=data.get('provenance', {}),
        executive=executive,
        historical=data.get('historical', {}),
        monthly=data.get('monthly', {}),
        seasonal=data.get('seasonal', {}),
        lr_forecast=data.get('lr_forecast', {}),
        sarima_forecast=data.get('sarima_forecast', {}),
        dt_outlook=dt_outlook,
        crop_records=crop_records,
        # Central Crop → Outbreak Type → Specific taxonomy (single source for the
        # filter cascade; only model-predictable classes — see pest_taxonomy.py).
        crop_outbreaks=crop_outbreaks(),
        # Dataset presence + computed year coverage. `observation` drives the
        # per-crop prose; the three roll-ups below are derived here rather than
        # in the template so the wording decisions stay in one place (matching
        # the Crop Intelligence route).
        observation=observation,
        coverage=coverage,
        obs_any=any(v['available'] for v in observation.values()),
        obs_absent=[c for c, v in observation.items() if not v['available']],
        obs_removed=[c for c, v in observation.items()
                     if v['state'] == 'removed'],
    )


@main.route('/predict', methods=['GET', 'POST'])
def predict_view():
    result = None
    error  = None

    if request.method == 'POST':
        try:
            crop_type    = request.form['crop_type']
            barangay     = request.form['barangay']
            month        = int(request.form['month'])
            temp         = float(request.form['temp'])
            humidity     = float(request.form['humidity'])
            growth_stage = request.form['growth_stage']
            # Standardized environmental inputs — all entered manually by the user
            # for every crop (NOT auto-filled from climatology).
            tempmax      = float(request.form['tempmax'])
            tempmin      = float(request.form['tempmin'])
            rainfall     = float(request.form['rainfall'])

            if not (0 <= humidity <= 100):
                raise ValueError('Humidity must be between 0 and 100.')
            if tempmax < tempmin:
                raise ValueError('Max temperature must be ≥ min temperature.')
            if rainfall < 0:
                raise ValueError('Rainfall must be ≥ 0 mm.')
            if crop_type not in CROP_TYPES:
                raise ValueError(f'Unknown crop type: {crop_type}')
            if crop_type in _crops_without_data():
                raise ValueError(
                    f'There is no {crop_type} data in the current dataset, so '
                    f'{crop_type} cannot be predicted. Import a dataset that '
                    f'includes {crop_type} rows (Admin → Dataset Management).')
            if barangay not in get_barangays():
                raise ValueError(f'Unknown barangay: {barangay}')

            # All three crops consume the SAME user-entered environmental inputs
            # (temp / tempmax / tempmin / humidity / rainfall / growth stage).
            # Rice = Decision Tree (pest) + Random Forest (severity); Mango/Eggplant
            # = Random Forest (auto rule-based fallback). rainfall is now a
            # first-class model feature for every crop. This method string is only a
            # FALLBACK label — the Prediction Details card reads the real algorithm
            # of each sub-model from its live estimator (app/model_metadata.py).
            if crop_type == 'Rice':
                result = rice_predict(month, temp, tempmax, tempmin, humidity, rainfall, growth_stage)
                result['method']        = 'Machine Learning (Decision Tree + Random Forest)'
                result['model_backend'] = 'dt'
                result['is_ml']         = True
            elif crop_type == 'Mango':
                # Random Forest (auto-falls back to rule-based on failure; the
                # returned dict carries method / model_backend / is_ml itself).
                result = predict_mango_ml(month, temp, tempmax, tempmin, humidity, rainfall, growth_stage)
            else:
                result = predict_eggplant_ml(month, temp, tempmax, tempmin, humidity, rainfall, growth_stage)

            result['crop_type']  = crop_type
            result['barangay']   = barangay
            result['month_name'] = MONTH_NAMES[month]

            # Annotate the MODEL-SELECTED class with its biological category
            # (Insect Pest vs Fungal/Viral Disease) so the output aligns with the
            # thesis title. This is static taxonomy metadata about the predicted
            # class — it does NOT change which class was predicted or its risk.
            attach_outbreak_type(result)

            # Attach the seasonal advisory for the selected month
            result['pagasa_advisory'] = _get_pagasa_advisory(month)
            result['pagasa_month']    = CLIMATE_NORMALS.get(month, {})

            # Compute i18n keys for client-side FIL translation of dynamic strings
            _ADVICE_SLUG = {
                'Brown Planthopper': 'bph',  'Rice Blast': 'blast',
                'Stem Borer':        'sb',   'Rice Tungro': 'tungro',
                'Leaf Folder':       'lf',   'Anthracnose': 'anthracnose',
                'Fruit Fly':         'fruitfly', 'Mealybugs': 'mealybugs',
                'Fruit Borer':       'eggplant',
                # newly-added model classes (FIL keys fall back to 'generic' if absent)
                'Bacterial Leaf Blight': 'blb', 'Powdery Mildew': 'pmildew',
                'Sooty Mold': 'sootymold', 'Aphids': 'aphids',
                'Bacterial Wilt': 'bwilt', 'Phomopsis Blight': 'phomopsis',
                'Cercospora Leaf Spot': 'cercospora',
            }
            _pest_slug = _ADVICE_SLUG.get(result.get('predicted_pest', ''), 'generic')
            result['advice_key']   = f"advice-{_pest_slug}-{result['severity'].lower()}"
            result['seasonal_key'] = f"seasonal-{_pest_slug}"
            result['pagasa_key']   = f"pagasa-adv-{month}"

            # Weather PROVENANCE. Derived only AFTER the prediction above has
            # been computed, from hidden form fields — deliberately sequenced
            # so it is self-evident that no part of it can influence the model.
            weather_meta = _build_weather_meta(request.form, {
                'temp': temp, 'tempmax': tempmax, 'tempmin': tempmin,
                'humidity': humidity, 'rainfall': rainfall,
            })
            result['weather_meta']  = weather_meta
            result['weather_month_name'] = (
                MONTH_NAMES[weather_meta['weather_reference_month']]
                if weather_meta['weather_reference_month'] else None
            )

            # Prediction PROVENANCE. Which engine produced the result above, from
            # which model version, against which dataset state, and which weather
            # source filled the form — resolved from the tags the predictors
            # themselves attached, the model registry, and the weather provenance
            # just built. Derived LAST, after everything it describes already
            # exists, so it cannot take part in the prediction.
            result['prediction_details'] = model_metadata.build_prediction_details(result)

            # LOCAL IMPACT: what the prediction means for this barangay's farms
            # (RSBSA parcels, exposure window, official records, neighbours).
            # Built after the prediction exists, from it -- it cannot change it
            # -- and never allowed to break the page.
            try:
                from app import local_impact
                result['local_impact'] = local_impact.build(
                    crop_type, barangay, month,
                    result.get('predicted_pest'), result.get('severity'))
            except Exception:                                   # noqa: BLE001
                result['local_impact'] = None

            _save_prediction(
                crop_type, barangay, month, temp, tempmax, tempmin,
                humidity, rainfall, growth_stage,
                result['predicted_pest'],
                result['severity'],
                result.get('pest_confidence'),
                predicted_by=session.get('username'),
                weather_meta=weather_meta,
            )

        except FileNotFoundError:
            error = ('Rice model artifacts are unavailable. Go to '
                     'Admin → Dataset Management and import or restore the Rice dataset.')
        except Exception as e:
            error = str(e)

    return render_template(
        'predict.html',
        result=result,
        error=error,
        months=MONTH_NAMES[1:],
        barangays=get_barangays(),
        crop_types=CROP_TYPES,
        crops_without_data=_crops_without_data(),
        growth_stages_by_crop=json.dumps(GROWTH_STAGES_BY_CROP),
        # Historical reference is offered ONLY for the years that actually exist
        # in data/raw/weather_data.csv — no extrapolation, no substitution.
        weather_years=weather_service.available_years(),
        # Display-only data for the pre-submit Prediction Review modal: the wet
        # -season months and each crop's training envelope, read from the same
        # sources the server itself uses (feature_engineering + ood_check). It
        # is never sent to a model — see model_metadata.prediction_review_meta.
        review_meta=model_metadata.prediction_review_meta(),
        # Lets the result banner say WHY the rule engine answered — a removed
        # model reads differently from a model that failed to load, and the
        # difference matters to whoever has to put it right.
        model_removal=_model_removal_states(),
    )


@main.route('/dashboard')
def dashboard():
    barangay_filter = request.args.get('barangay', 'All')
    crop_filter     = request.args.get('crop', 'All')
    # Refused rather than silently dropped -- `date_problems` is shown on the
    # page, so nobody reads a wider set than they asked for without being told.
    date_from, date_to, date_problems = parse_date_range(
        request.args.get('from'), request.args.get('to'))

    eval_data  = load_evaluation()
    if 'Rice' in _crops_without_data():
        eval_data = {}                          # no Rice data → no Rice model shown
    crop_models = load_crop_models()
    # Rows the PEST model is deliberately not trained on (see the "Why Rice
    # scores lower" note). Derived from the dataset, never hardcoded.
    pest_exclusions = pest_training_exclusions()

    # Provenance of the metric/feature-importance figures. These are READ from two
    # separately-generated JSON reports, not recomputed from the live estimators,
    # so the page discloses which report each crop comes from and when each was
    # written (mtime - the reports carry no self-declared timestamp).
    # One entry per crop, naming the file each crop's figures ACTUALLY came
    # from: its own report once it has been retrained independently, else the
    # legacy combined report it is still served by.
    from src import paths as _P
    fi_reports = {
        'Rice': {'file': 'evaluation_results.json',
                 'generated_at': _report_generated_at('evaluation_results.json')},
    }
    for _crop in ('mango', 'eggplant'):
        _own = _P.CROP_REPORT_FILE[_crop]
        _file = (_own if os.path.exists(os.path.join(MODELS_DIR, _own))
                 else _P.LEGACY_CROP_REPORT_FILE)
        fi_reports[_crop.title()] = {'file': _file,
                                     'generated_at': _report_generated_at(_file)}
    monthly_data, pest_data, sev_data, recent, total_count = _load_db_chart_data(
        barangay_filter, crop_filter, date_from, date_to
    )
    # What this render describes, for the live poller to compare itself against.
    # The newest id, not a timestamp: it is what the poller can read cheaply,
    # and the count beside it catches a row being deleted as well as added.
    latest_prediction_id = recent[0]['id'] if recent else 0

    # No fallback. When the filtered prediction count is zero these stay empty
    # and the page says so. Substituting the Rice training table here used to
    # feed `sev_data` into insights.severity_counts / active_high_alerts, so the
    # page printed a non-zero alert count beside "Computed over all 0 logged
    # predictions" — and it ignored the crop filter, showing Rice rows under a
    # Mango chip. A panel goes empty when ITS OWN source is empty.

    fi_data = []
    if eval_data and 'pest_model' in eval_data:
        fi_data = eval_data['pest_model'].get('feature_importance', [])

    # Feature importance for every crop pest model that exposes it. All three are
    # genuinely computed by their training pipelines (Rice DecisionTree in
    # evaluate_model.py; Mango/Eggplant RandomForest in train_crop_rf.py) — this
    # just surfaces the values that already exist so the dashboard can offer a
    # Rice/Mango/Eggplant selector instead of showing Rice alone.
    fi_by_crop = {}
    if fi_data:
        fi_by_crop['Rice'] = fi_data
    if crop_models.get('mango_pest_fi'):
        fi_by_crop['Mango'] = crop_models['mango_pest_fi']
    if crop_models.get('eggplant_pest_fi'):
        fi_by_crop['Eggplant'] = crop_models['eggplant_pest_fi']

    # Algorithm labels read LIVE from the deployed estimators (single source of
    # truth — model_metadata.track_algorithms). Rice is a hybrid (pest Decision
    # Tree + severity Random Forest); the crops are uniform Random Forest. The
    # template renders these instead of hardcoded strings, so the table always
    # matches whatever models are actually deployed.
    algo_labels = {ck: model_metadata.track_algorithms(ck)
                   for ck in ('rice', 'mango', 'eggplant')}

    pagasa_chart_data  = _build_pagasa_chart_data()
    # One dataset: only the crops in it are shown here (Crop Intelligence keeps
    # the others' official records as reference data).
    _off = _crops_without_data()
    outbreak_summary   = {k: v for k, v in _build_outbreak_summary().items()
                          if v['crop'] not in _off}
    # Every panel below reads the SAME filtered set as the charts above. The
    # Barangay Risk Overview and the Highest-Risk Barangay / Highest-Risk Crop
    # tiles used to bypass the filter, so the page could name a barangay or crop
    # that the header said was not being viewed.
    barangay_risk      = _barangay_risk_summary(barangay_filter, crop_filter,
                                                date_from, date_to)
    crop_risk          = _crop_risk_summary(barangay_filter, crop_filter,
                                            date_from, date_to)
    insights           = _build_dashboard_insights(
        pest_data, sev_data, barangay_risk, recent,
        crop_risk=crop_risk, crop_filter=crop_filter
    )
    # Count per season (WS / DS) under the same filters -- panel request.
    try:
        from app import season_counts
        season_split = season_counts.predictions(barangay_filter, crop_filter,
                                                 date_from, date_to)
    except Exception:                                           # noqa: BLE001
        season_split = None

    # Barangays that currently have a logged prediction, ordered by risk
    # (High → Moderate → Low) so the worst-affected appears first. Empty
    # barangays are rendered behind a "Show all" toggle in the template.
    barangays_all = get_barangays()
    # Barangays IN SCOPE for the active filter. A barangay filter narrows the
    # scope to that one barangay, so the "N of M monitored" badge and the
    # "not yet monitored" list count against the filtered scope instead of
    # subtracting a filtered numerator from an unfiltered denominator.
    if barangay_filter != 'All':
        barangay_scope = ([b for b in barangays_all if b == barangay_filter]
                          or [barangay_filter])
    else:
        barangay_scope = barangays_all
    _sev_rank = {'High': 3, 'Moderate': 2, 'Low': 1}
    _with_data = [(b, barangay_risk[b]) for b in barangay_scope if b in barangay_risk]
    _with_data.sort(key=lambda t: _sev_rank.get(t[1].get('severity'), 0), reverse=True)
    barangay_risk_sorted = [{**risk, 'barangay': b} for b, risk in _with_data]

    return render_template(
        'dashboard.html',
        season_split=season_split,
        eval_data=eval_data,
        crop_models=crop_models,
        pest_exclusions=pest_exclusions,
        fi_reports=fi_reports,
        algo_labels=algo_labels,
        insights=insights,
        monthly_data=json.dumps(monthly_data),
        pest_data=json.dumps(pest_data),
        sev_data=json.dumps(sev_data),
        fi_data=json.dumps(fi_data),
        fi_by_crop=fi_by_crop,
        recent=recent,
        barangay_filter=barangay_filter,
        crop_filter=crop_filter,
        date_from=date_from or '',
        date_to=date_to or '',
        date_problems=date_problems,
        barangays=barangays_all,          # filter dropdown: always the full list
        barangay_scope=barangay_scope,    # panels: only what the filter covers
        crop_types=CROP_TYPES,
        total_count=total_count,
        latest_prediction_id=latest_prediction_id,
        pagasa_chart_data=json.dumps(pagasa_chart_data),
        outbreak_summary=outbreak_summary,
        barangay_risk=barangay_risk,
        barangay_risk_sorted=barangay_risk_sorted,
        total_barangays=len(barangay_scope),
        # Which model tracks are deployed. The metric table and the feature-
        # importance panel are both built from the per-track metric reports, so
        # when a track is removed their rows simply stop existing. Without this
        # the table silently shrinks from six rows to four and says nothing —
        # the reader cannot tell a removed model from one that never existed.
        model_removal=_model_removal_states(),
        # Same question for the training datasets. Crop Intelligence already
        # declares a removed dataset; without this the dashboard stayed silent
        # about the same fact, and the two pages disagreed.
        dataset_removal=_dataset_removal_states(),
    )


@main.route('/crop-intelligence')
def crop_intelligence():
    """Historical Intelligence Dashboard (the reference counterpart to the
    predictive /analytics page). Two data layers, both EXISTING and disclosed:

      1. Official Balanga City Agriculture Office outbreak records (OUTBREAK_RECORDS)
         — the authoritative, real government evidence (primary focus).
      2. The project's documented pest/disease observation dataset, reused from the
         analytics module (build_crop_records / crop_provenance) and grouped by the
         factual Pest/Disease taxonomy (crop_outbreaks) — enrichment that surfaces
         the COMPLETE documented catalog per crop (Most Active Pests/Diseases,
         Monthly Occurrence, Seasonal Activity).

    No model is loaded/trained here and nothing is fabricated — this is pure
    descriptive reuse of data the DSS already holds, with provenance disclosed in
    the page via per-visualization source badges."""
    outbreak_summary = _build_outbreak_summary()
    # ONE presence probe per request, read by both per-crop gates: the analysis
    # content below (answer strip, occurrence column, their JSON islands) and
    # the government-records resolver. Probing twice could let the two gates
    # disagree about the same file, and the probe hashes every dataset.
    observation = _observation_availability()
    gov_visibility = gov_record_visibility(False, observation=observation)
    present = {c for c, v in observation.items() if v['available']}
    # NEW containers only. OUTBREAK_RECORDS and the analytics caches are shared
    # by every request in the process; filtering them in place would hide data
    # from every later visitor until a restart.
    rendered = {c for c, v in gov_visibility.items()
                if v['visible'] or v['toggle_allowed']}
    # Parsed year/season per record, on COPIES -- see
    # outbreak_records_with_periods for why it may not be done in place.
    outbreak_records = outbreak_records_with_periods(
        {k: v for k, v in OUTBREAK_RECORDS.items() if v['crop'] in rendered})
    crop_records = [r for r in analytics.build_crop_records()
                    if r.get('crop') in present]
    crop_provenance = {c: v for c, v in analytics.crop_provenance().items()
                       if c not in observation or c in present}
    return render_template(
        'crop_intelligence.html',
        # Only crops whose block is rendered at all (shown or toggleable). A
        # block the resolver withholds is not in the page source either.
        outbreak_records=outbreak_records,
        outbreak_summary=outbreak_summary,
        pagasa_monthly=CLIMATE_NORMALS,
        # Raw objects serialised in-template via Jinja's autoescape-safe `| tojson`
        # (JSON data-islands) so the executable <script> stays pure JS.
        # Both are limited to crops whose dataset is present: the analysis
        # content they feed is omitted from the response for an absent crop.
        crop_records=crop_records,                     # documented observation layer
        crop_provenance=crop_provenance,               # per-crop real/synth/total + years
        season_table=_season_table(),                  # count per season (WS / DS)
        crop_outbreaks=crop_outbreaks(),               # Crop → {Pest:[...], Disease:[...]}
        # Per-crop government-records visibility (gov_record_visibility).
        gov_visibility=gov_visibility,
        pagasa_chart_data=_build_pagasa_chart_data(),
        # Every year and season the rendered records actually cover, so the
        # filter offers what exists rather than a guessed range.
        # Per CROP, not per series: Rice's chart draws Stem Borer and Rice Bug
        # together, and the three crops cover different years -- one shared list
        # would offer a Mango chart a year it has no record for.
        outbreak_years=outbreak_years_by_crop(outbreak_records),
        outbreak_seasons=[SEASON_DRY, SEASON_WET],
        month_names=MONTH_NAMES[1:],
        # Which observation datasets still exist. Drives both the Jinja prose
        # and (via a JSON island) the client-side tiles, so the sentences and
        # the numbers can never disagree about what is on disk.
        observation=observation,
        # Derived here rather than in the template: whether ANY observation
        # layer is left (the Data Transparency section describes the layer as a
        # whole) and which crops are missing (named in that section's note).
        obs_any=any(v['available'] for v in observation.values()),
        obs_absent=[c for c, v in observation.items() if not v['available']],
        # Only a deliberate removal has a snapshot to offer back, so the
        # restore hint is gated on this rather than on absence in general.
        obs_removed=[c for c, v in observation.items()
                     if v['state'] == 'removed'],
    )


def _season_table():
    """Crop Intelligence's count-per-season table; never breaks the page."""
    try:
        from app import season_counts
        return season_counts.crops()
    except Exception:                                           # noqa: BLE001
        return []


@main.route('/field-observations', methods=['GET', 'POST'])
def field_observations_view():
    """Enter real pest / disease sightings; list them; administrators add them
    to the training data. Open to every signed-in account."""
    from app import field_observations as fo
    form_values, error = {}, None
    if request.method == 'POST':
        form_values = request.form.to_dict()
        try:
            clean = fo.validate(request.form)
            user = g.get('user')
            obs_id = fo.save(clean, observer=user['username'] if user else None)
            log_action('Field Observation Added', target='#%d' % obs_id,
                       details='%s / %s / %s' % (clean['crop'], clean['barangay'], clean['pest']))
            flash('Observation saved.', 'success')
            return redirect(url_for('main.field_observations_view') + '#obsList')
        except fo.ObservationError as exc:
            error = str(exc)
    crop = request.args.get('crop')
    return render_template('field_observations.html',
                           options=fo.all_options(), severities=fo.SEVERITIES,
                           rows=fo.recent(crop), counts=fo.counts(),
                           crop_filter=crop if crop in fo.CROPS else 'All',
                           form_values=form_values, error=error,
                           today=datetime.now().strftime('%Y-%m-%d'))


@main.route('/field-observations/<int:obs_id>/weather', methods=['POST'])
def field_observation_weather(obs_id):
    """Fill in the weather of a saved sighting the historical data cannot cover."""
    from app import field_observations as fo
    try:
        ok = fo.update_weather(obs_id, request.form)
    except fo.ObservationError as exc:
        flash(str(exc), 'warning')
    else:
        flash('Weather saved.' if ok else 'That observation can no longer be changed.',
              'success' if ok else 'warning')
    return redirect(url_for('main.field_observations_view') + '#obsList')


@main.route('/field-observations/<int:obs_id>/add', methods=['POST'])
def field_observation_add(obs_id):
    """Administrators: append a sighting to its crop's training data."""
    from flask import abort
    from app import field_observations as fo
    user = g.get('user')
    if not user or user['role'] != 'admin':
        abort(403)
    ok, message = fo.add_to_dataset(obs_id, user['username'])
    log_action('Field Observation to Dataset', target='#%d' % obs_id,
               status='Success' if ok else 'Failed', details=message[:900])
    flash(message, 'success' if ok else 'warning')
    return redirect(url_for('main.field_observations_view') + '#obsList')


@main.route('/field-observations/form/<crop>.pdf')
def field_observation_form_pdf(crop):
    """The printable blank form for one crop."""
    from io import BytesIO
    from flask import abort
    from app import field_form_pdf, field_observations as fo
    crop = crop.capitalize()
    if crop not in fo.CROPS:
        abort(404)
    data = field_form_pdf.render(fo.options(crop))
    return send_file(BytesIO(data), mimetype='application/pdf', as_attachment=True,
                     download_name='Field_Observation_Form_%s.pdf' % crop)


@main.route('/field-observations.csv')
def field_observations_csv():
    from flask import Response
    from app import field_observations as fo
    body = fo.to_csv(fo.recent(request.args.get('crop'), limit=100000))
    return Response(body, mimetype='text/csv', headers={
        'Content-Disposition': 'attachment; filename=field_observations.csv'})


@main.route('/reports')
def reports_view():
    """Pick a month or year and a language for the localized outlook report.

    Open to every signed-in account -- administrators and staff alike --
    through the blueprint's login gate; the report only reads data.
    """
    from app import outlook_report as orp
    now = datetime.now()
    return render_template('reports.html',
                           years=orp.year_choices(),
                           months=orp.MONTHS['en'],
                           default_year=now.year, default_month=now.month)


def _outlook_or_redirect():
    """(report, None) for the request's period, or (None, redirect response)."""
    from app import outlook_report as orp
    try:
        period, year, month, lang = orp.parse_request(request.args)
    except orp.ReportRequestError as exc:
        flash(str(exc), 'warning')
        return None, redirect(url_for('main.reports_view'))
    user = g.get('user')
    by = None
    if user is not None:
        try:
            by = user['fullname'] or user['username']
        except (KeyError, IndexError, TypeError):
            by = None
    return orp.build(period, year, month, lang, generated_by=by), None


@main.route('/reports/outlook')
def outlook_report_view():
    """The printable Balanga City Pest & Disease Outlook."""
    report, bounce = _outlook_or_redirect()
    if bounce is not None:
        return bounce
    return render_template('outlook_report.html', r=report,
                           pdf_args=request.args.to_dict())


@main.route('/reports/outlook.pdf')
def outlook_report_pdf():
    """The same outlook as a downloadable PDF file."""
    from io import BytesIO
    from app import outlook_pdf
    report, bounce = _outlook_or_redirect()
    if bounce is not None:
        return bounce
    data = outlook_pdf.render(report)
    log_action('Download Outlook Report', target=report['period_label'],
               details='language=%s' % report['lang'])
    return send_file(BytesIO(data), mimetype='application/pdf',
                     as_attachment=True, download_name=report['filename'])


@main.route('/farm-map')
def farm_map_view():
    """RSBSA farm parcels on a map, plus the cropping calendar built from them.

    Signed-in accounts only (the blueprint's login gate), like every DSS page.
    The parcel shapes are fetched from farm_map_parcels below, not embedded,
    so this page stays small.
    """
    from app import farm_parcels
    return render_template('farm_map.html',
                           ctx=farm_parcels.page_context(),
                           available=farm_parcels.available())


#: The compressed parcel layer, keyed by the file's modification time.
_PARCELS_GZ = {}


@main.route('/farm-map/parcels.geojson')
def farm_map_parcels():
    """The anonymised parcel layer, behind login and gzip-compressed.

    It lives in data/gis/ rather than static/ on purpose: static files are
    served to anyone, and farm locations are for signed-in users only.
    """
    import gzip
    from flask import Response, abort
    from app import farm_parcels
    path = farm_parcels.PARCELS_PATH
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        abort(404)
    etag = 'parcels-%d' % int(mtime)
    if request.if_none_match and etag in request.if_none_match:
        return Response(status=304)
    with open(path, 'rb') as fh:
        raw = fh.read()
    gz = 'gzip' in (request.headers.get('Accept-Encoding') or '')
    if gz:
        hit = _PARCELS_GZ.get(path)
        if not hit or hit[0] != mtime:
            hit = (mtime, gzip.compress(raw, 6))
            _PARCELS_GZ[path] = hit
        body = hit[1]
    else:
        body = raw
    resp = Response(body, mimetype='application/geo+json')
    if gz:
        resp.headers['Content-Encoding'] = 'gzip'
    resp.headers['Vary'] = 'Accept-Encoding'
    resp.headers['Cache-Control'] = 'private, max-age=3600'
    resp.set_etag(etag)
    return resp


@main.route('/about')
def about():
    # "Dataset Period" is a standalone factual claim in the thesis table, so this
    # page passes its OWN observation-aware coverage rather than using the global
    # lazy one. The global omits `observation` on purpose (it must stay cheap for
    # every page that only mentions the span in passing), and without it an absent
    # dataset can only be described as "could not be read" — which would call an
    # administrator's deliberate removal a read failure. Trends & Forecast makes
    # the same trade for the same reason; About renders rarely, so the extra probe
    # is not a per-request cost worth avoiding.
    observation = _observation_availability()
    return render_template('about.html',
                           coverage=_crop_year_coverage(observation))


@main.route('/history')
def history():
    crop_filter     = request.args.get('crop', 'All')
    barangay_filter = request.args.get('barangay', 'All')
    severity_filter = request.args.get('severity', 'All')
    page            = max(1, int(request.args.get('page', 1) or 1))
    per_page        = 20

    conn = get_db()
    clauses, params = [], []
    if crop_filter != 'All':
        clauses.append('crop_type = ?')
        params.append(crop_filter)
    if barangay_filter != 'All':
        clauses.append('barangay = ?')
        params.append(barangay_filter)
    if severity_filter != 'All':
        clauses.append('severity = ?')
        params.append(severity_filter)
    where = ('WHERE ' + ' AND '.join(clauses)) if clauses else ''

    total  = conn.execute(
        f'SELECT COUNT(*) as cnt FROM predictions {where}', params
    ).fetchone()['cnt']

    rows = conn.execute(
        f'SELECT * FROM predictions {where} ORDER BY id DESC LIMIT ? OFFSET ?',
        params + [per_page, (page - 1) * per_page]
    ).fetchall()

    # Quick statistics over the FULL filtered set (not just the current page).
    sev_rows = conn.execute(
        f'SELECT severity, COUNT(*) c FROM predictions {where} GROUP BY severity', params
    ).fetchall()
    sev_counts = {r['severity']: r['c'] for r in sev_rows}
    top_pest_row = conn.execute(
        f'SELECT predicted_pest p, COUNT(*) c FROM predictions {where} '
        f'GROUP BY predicted_pest ORDER BY c DESC LIMIT 1', params
    ).fetchone()
    top_bgy_row = conn.execute(
        f'SELECT barangay b, COUNT(*) c FROM predictions {where} '
        f'GROUP BY barangay ORDER BY c DESC LIMIT 1', params
    ).fetchone()
    conn.close()

    stats = {
        'total':    total,
        'low':      sev_counts.get('Low', 0),
        'moderate': sev_counts.get('Moderate', 0),
        'high':     sev_counts.get('High', 0),
        'top_pest':     top_pest_row['p'] if top_pest_row else '—',
        'top_barangay': top_bgy_row['b'] if top_bgy_row else '—',
    }

    records = []
    for row in rows:
        r = dict(row)
        try:
            r['created_at_fmt'] = datetime.fromisoformat(
                r['created_at']
            ).strftime('%b %d, %Y %H:%M')
        except Exception:
            r['created_at_fmt'] = r.get('created_at', '')
        records.append(r)

    total_pages = max(1, (total + per_page - 1) // per_page)

    return render_template(
        'history.html',
        records=records,
        total=total,
        stats=stats,
        page=page,
        total_pages=total_pages,
        per_page=per_page,
        crop_filter=crop_filter,
        barangay_filter=barangay_filter,
        severity_filter=severity_filter,
        barangays=get_barangays(),
        crop_types=CROP_TYPES,
        month_names=MONTH_NAMES,
    )


@main.route('/api/help')
def api_help():
    """Contextual-help registry for the Information Popover component (JSON).

    Presentation only: this returns explanatory TEXT about vocabulary the system
    already uses. It reads no prediction, touches no model and writes nothing.
    Login is enforced by the blueprint's before_request, which answers /api/*
    with a JSON 401 rather than an HTML redirect.

    Cached client-side by ``version``, which is a hash of the content — a deploy
    that changes any wording invalidates the cached copy automatically.
    """
    from app import help_registry

    registry = help_registry.get_registry()
    etag = f'"help-{registry["version"]}"'
    if request.headers.get('If-None-Match') == etag:
        return '', 304, {'ETag': etag, 'Cache-Control': 'private, max-age=3600'}

    response = jsonify(registry)
    response.headers['ETag'] = etag
    response.headers['Cache-Control'] = 'private, max-age=3600'
    return response


@main.route('/api/weather')
def api_weather():
    """Weather PRE-FILL for the Predict form (login required, JSON).

    Params:
      ``mode=historical`` + ``year=YYYY`` + ``month=1..12``

    ``mode=current`` was the live Visual Crossing retrieval. It is no longer
    offered, and now falls through to the same "unknown source, enter manually"
    answer as any other unrecognised mode -- a 200 with ok=false, never a 500.
      ``barangay`` is accepted and echoed back as the location of interest, but
      Balanga is served by a single weather point — disclosed in the UI as
      "nearest available weather data, not exact barangay-level measurements".

    Always answers HTTP 200 with ``{ok: true|false, ...}`` so the browser can
    fall back to Manual entry cleanly. This endpoint is READ-ONLY: it retrieves
    numbers for an editable form and never runs, loads or influences a model.
    """
    mode = (request.args.get('mode') or '').strip().lower()

    if mode == 'historical':
        payload = weather_service.get_weather(
            'historical',
            year=request.args.get('year'),
            month=request.args.get('month'))
    else:
        payload = {'ok': False, 'fallback': 'manual',
                   'error': 'Unknown weather source. '
                            'Please enter the values manually.'}

    if payload.get('ok'):
        payload['barangay'] = request.args.get('barangay') or None
    return jsonify(payload)


@main.route('/api/dashboard-status')
def api_dashboard_status():
    """How many predictions the ACTIVE dashboard filter covers, and which is
    newest. Read-only, tiny, and polled by the page.

    WHY THIS RATHER THAN A FULL DATA ENDPOINT
    The dashboard renders far more than its three charts: insight tiles, the
    severity KPIs, a recommendation, the Barangay Risk Overview and the recent
    table, all derived in Jinja. Shipping those as JSON would mean a second
    renderer for the same facts in JavaScript, which is what this project
    avoids everywhere else (see templates/_ds_pipeline.html). So the page asks
    one question -- "has anything changed for MY filter?" -- and reloads itself
    when the answer is yes. One renderer, and nothing on the page can be fresh
    while the rest of it is stale.

    The filter is honoured here exactly as the page honours it, through the
    same _dashboard_filter_sql builder: a poll that counted every crop would
    reload a Rice-filtered page because a Mango prediction was saved.
    """
    where, params = _dashboard_filter_sql(request.args.get('barangay', 'All'),
                                          request.args.get('crop', 'All'),
                                          request.args.get('from'),
                                          request.args.get('to'))
    conn = get_db()
    try:
        row = conn.execute(
            f'SELECT COUNT(*) AS cnt, COALESCE(MAX(id), 0) AS latest '
            f'FROM predictions {where}', params).fetchone()
    finally:
        conn.close()
    return jsonify({'ok': True, 'count': row['cnt'], 'latest_id': row['latest']})


@main.route('/api/predict', methods=['POST'])
def api_predict():
    try:
        data         = request.get_json()
        crop_type    = data.get('crop_type', 'Rice')
        barangay     = data.get('barangay', 'Central')
        month        = int(data['month'])
        temp         = float(data['temp'])
        humidity     = float(data['humidity'])
        growth_stage = data['growth_stage']

        # Standardized environmental inputs — all from the caller (manual), never
        # substituted with climatology. rainfall is a required model feature
        # for every crop; tempmax/tempmin fall back to temp±4 only if omitted.
        tempmax  = float(data.get('tempmax', temp + 4))
        tempmin  = float(data.get('tempmin', temp - 4))
        rainfall = float(data['rainfall'])

        # Same rule as the Predict page: a crop with no data in the current
        # dataset has no active model, so no prediction is made for it.
        if crop_type in _crops_without_data():
            return jsonify({'status': 'error',
                            'message': ('There is no %s data in the current dataset, so no '
                                        '%s model is active. Import a dataset that includes '
                                        '%s rows.' % (crop_type, crop_type, crop_type))}), 409

        if crop_type == 'Rice':
            result  = rice_predict(month, temp, tempmax, tempmin, humidity, rainfall, growth_stage)
            result['method']        = 'Machine Learning (Decision Tree + Random Forest)'
            result['model_backend'] = 'dt'
            result['is_ml']         = True
        elif crop_type == 'Mango':
            result = predict_mango_ml(month, temp, tempmax, tempmin, humidity, rainfall, growth_stage)
        elif crop_type == 'Eggplant':
            result = predict_eggplant_ml(month, temp, tempmax, tempmin, humidity, rainfall, growth_stage)
        else:
            return jsonify({'status': 'error',
                            'message': f'Unsupported crop type: {crop_type}. Use Rice, Mango, or Eggplant.'}), 400

        result['crop_type']       = crop_type
        result['barangay']        = barangay
        result['month_name']      = MONTH_NAMES[month]
        result['pagasa_advisory'] = _get_pagasa_advisory(month)
        attach_outbreak_type(result)  # factual Pest/Disease label (presentation only)

        return jsonify({'status': 'success', 'result': result})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 400


@main.route('/api/analytics/crop-modules')
def api_crop_modules():
    """Read-only per-crop forecast + risk modules for the Analytics page (Sections
    3/14/15). Lets the Trend Direction, Seasonal Projection and Risk Outlook follow
    the Crop filter WITHOUT retraining or touching prediction logic — it only
    re-runs the existing statistical functions / trained models on the selected
    crop's own historical records. Does not write to the database.

    Two scope modes:
      * crop == 'All'  → NOTHING crop-specific is computed. The exploratory
        projections and the ML Risk Outlook each need one crop (different
        dataset, historical period and trained model per crop), so instead of
        silently substituting Rice the endpoint reports requires_crop and
        returns the per-crop approved-forecast comparison. Raw observation
        counts from the three crop datasets are never merged.
      * a specific crop → the previous behaviour, plus the ACTIVE APPROVED
        package is now returned even when a Pest filter is active. It stays
        crop-level and is labelled as such (package_scope / package_scope_label)
        so a crop-level version can never read as pest-specific."""
    crop = request.args.get('crop', 'All') or 'All'
    if crop not in CROP_TYPES:
        crop = 'All'
    # Forecast filters (Trend & Seasonal Pattern Projection follows these via a
    # transparent hierarchical fallback). The Risk Outlook stays crop-only because
    # it queries the trained ML models per calendar month, not a filtered series.
    pest     = request.args.get('pest', 'All') or 'All'
    month    = request.args.get('month', 'All') or 'All'
    year     = request.args.get('year', 'All') or 'All'
    barangay = request.args.get('barangay', 'All') or 'All'
    # Explicit broaden consent (Part 2): the client sends confirm_broaden=1 only
    # after the user clicks [Broaden Analysis]; otherwise the Pest filter is never
    # silently widened.
    confirm  = str(request.args.get('confirm_broaden', '')).lower() in ('1', 'true', 'yes')
    # Two INDEPENDENT horizons, deliberately never shared:
    #   horizon      → which slice of the ACTIVE APPROVED package to display
    #   exp_horizon  → how far the EXPLORATORY filtered projection runs
    # The approved horizon is never copied into the exploratory analysis (or the
    # reverse): they are separate analyses with separate provenance.
    horizon  = request.args.get('horizon')
    exp_horizon = analytics.clean_exploratory_horizon(request.args.get('exp_horizon'))
    try:
        from app import forecast_active

        # ── Scope mode: All Crops ────────────────────────────────────────────
        # Nothing crop-specific is computed and nothing is merged. The client
        # renders a "select a crop" card for the exploratory projections and the
        # ML Risk Outlook, and the approved comparison cards from `comparison`.
        if crop == 'All':
            requires = {
                'available': False,
                'requires_crop': True,
                'reason': ('Trend Direction, Seasonal Projection and the ML Risk '
                           'Outlook require one crop, because each crop uses a '
                           'different dataset, historical period and trained '
                           'model. Observation counts from different crop '
                           'datasets are never combined.'),
            }
            return jsonify({
                'status': 'success', 'crop': 'All', 'scope_mode': 'all_crops',
                'forecast': dict(requires), 'risk_outlook': dict(requires),
                'package': None, 'package_state': 'requires_crop',
                'package_scope': None, 'package_scope_label': None,
                'pest_filter_active': pest not in ('All', '', None),
                'comparison': forecast_active.comparison_summary(),
                'forecast_source': 'requires_crop',
                'exploratory_note': None,
                'exploratory_horizon': exp_horizon,
            })

        # ── Scope mode: one crop ─────────────────────────────────────────────
        forecast = analytics.build_forecast_modules(
            crop, pest=pest, month=month, year=year, barangay=barangay,
            min_end_year=2028, confirm_broaden=confirm,
            horizon_months=exp_horizon)
        risk     = _build_risk_outlook(crop)

        # ── Approved forecast package (Forecast Model Lifecycle) ─────────────
        # The page serves the ACTIVE APPROVED version instead of re-running model
        # selection on every request. The approved version is always CROP-LEVEL:
        # it covers every recorded pest and disease for the crop. It is therefore
        # still returned when a Pest filter is active — withholding it would hide
        # the only backtested output on the page — but it is returned WITH an
        # explicit crop-level label, and the pest-specific projection is produced
        # separately in the exploratory section (`forecast` below, whose Broaden
        # Analysis consent gate is untouched). A crop-level version must never be
        # presented as pest-specific, which is what package_scope encodes.
        package = forecast_active.get_active_package(crop, horizon=horizon)
        pest_active = pest not in ('All', '', None)
        payload = {'status': 'success', 'crop': crop, 'scope_mode': 'single_crop',
                   'forecast': forecast, 'risk_outlook': risk,
                   'package': package,
                   'package_state': 'active' if package else 'none',
                   'package_scope': 'crop_level' if package else None,
                   'package_scope_label': (
                       'Approved crop-level forecast — all recorded %s pests '
                       'and diseases' % crop if package else None),
                   'pest_filter_active': pest_active,
                   'exploratory_horizon': exp_horizon,
                   'comparison': None,
                   'forecast_source': ('approved_package' if package
                                       else 'live_exploratory'),
                   'exploratory_note': (
                       None if package else
                       'No approved forecast version is active for this scope. '
                       'The projection shown is an exploratory calculation, not '
                       'an approved forecast version.')}
        return jsonify(payload)
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 400
