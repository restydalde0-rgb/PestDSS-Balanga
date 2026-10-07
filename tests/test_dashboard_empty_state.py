"""Dashboard empty state: prediction panels blank, everything else survives.

WHAT THESE TESTS DEFEND
-----------------------
The Dashboard used to substitute the Rice training table (data/processed/
features.csv) for the prediction log whenever the FILTERED prediction count was
zero. Three things were wrong with that:

  * the substituted severity counts reached `insights.severity_counts` and
    `insights.active_high_alerts`, so the page rendered a non-zero "Active
    High-Risk Alerts" figure directly beside the sentence "Computed over all 0
    logged predictions";
  * the substitution ignored the crop filter, so `?crop=Mango` with no Mango
    records showed Rice training data under a Mango filter chip;
  * the disclosure banner said "Charts below reflect historical training data",
    which covered the two charts but not the KPI tiles fed from the same data.

A test that only asserts "the empty Dashboard shows nothing" passes against the
OLD code too whenever the fixture has no training CSV — it proves nothing. So
every assertion below is written against the SPECIFIC values the old fallback
injected from the real, populated features.csv, which is present in this repo:

    pest labels     Brown Planthopper / Leaf Folder / Rice Blast /
                    Stem Borer / Rice Tungro / Bacterial Leaf Blight
    severity counts Low 606, Moderate 527, High 664
    monthly values  6.5, 13.37, 11.7, 21.09, 15.81, 39.59, 50.36,
                    52.77, 61.19, 36.98, 36.73, 10.41

Those numbers are read from the CSV at run time rather than hard-coded, so the
tests keep their teeth if the prepared table is ever regenerated.

SAFETY
------
conftest redirects PESTDSS_DB_PATH to a throw-away database before `app` is
imported, and pytest_sessionstart aborts the run if it ever resolves to the real
predictions.db. The fixtures here still snapshot and restore the `predictions`
table around every test, because other modules in the suite POST to /predict and
/api/predict and would otherwise leak rows into these counts. Nothing here reads
or writes the live database, data/processed/, or models/.
"""
import json
import re

import pytest

from app.db import get_db
from src import paths as P


# ── helpers ───────────────────────────────────────────────────────────────────

def _json_const(html, name):
    """Parse one `const <name> = {...};` blob out of the rendered dashboard."""
    m = re.search(r'const\s+' + re.escape(name) + r'\s*=\s*(\{.*?\});',
                  html, re.S)
    assert m, 'const %s not found in the rendered dashboard' % name
    return json.loads(m.group(1))


def _severity_kpis(html):
    """The three Severity Distribution card values, as ints (Low, Mod, High)."""
    vals = re.findall(r'sev-kpi-value">\s*(\d+)\s*<', html)
    assert len(vals) == 3, 'expected 3 severity KPI cards, found %r' % (vals,)
    return [int(v) for v in vals]


def _active_high_alerts(html):
    """The Active High-Risk Alerts tile value.

    Located by its own label rather than by ordinal position, so a reordered or
    newly added tile cannot make this silently read a different number.
    """
    for chunk in html.split('insight-card'):
        if 'High-Risk Alerts' in chunk or 'High-Risk Records' in chunk:
            m = re.search(r'insight-value[^>]*>\s*(\d+)\s*<', chunk)
            assert m, 'alerts tile found but carried no numeric value'
            return int(m.group(1))
    raise AssertionError('Active High-Risk Alerts tile not found')


def _training_fallback_values():
    """What the OLD fallback would have injected, read from the real CSV.

    Skips rather than passes when the prepared table is absent: without it the
    old code path could not have fired, so these tests would prove nothing.
    """
    import os
    import pandas as pd
    path = P.rice_table()
    if not os.path.exists(path):
        pytest.skip('data/processed/features.csv absent — the old fallback '
                    'could not have fired, so this test cannot discriminate')
    df = pd.read_csv(path)
    if df.empty:
        pytest.skip('data/processed/features.csv is empty — same reason')
    sev_map = {0: 'Low', 1: 'Moderate', 2: 'High'}
    sev_counts = {sev_map.get(int(k), str(k)): int(v)
                  for k, v in df['severity'].value_counts().items()}
    monthly = df.groupby('Month')['Area_Affected'].mean()
    return {
        'pests': [str(p) for p in df['Pest'].value_counts().index],
        'severity': sev_counts,
        'monthly_values': [round(float(v), 2) for v in monthly],
    }


_INSERT = """
    INSERT INTO predictions
      (crop_type, barangay, month, temp, tempmax, tempmin, humidity, rainfall,
       growth_stage, predicted_pest, severity, confidence, predicted_by,
       created_at)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""


def _insert(conn, crop, barangay, month, pest, severity, created_at):
    conn.execute(_INSERT, (crop, barangay, month, 29.0, 33.0, 24.0, 80.0, 120.0,
                           'Vegetative', pest, severity, 88.0, 'admin',
                           created_at))


# ── fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture
def predictions(app):
    """Own the `predictions` table for the duration of one test.

    Snapshots every existing row, empties the table, hands the test a helper to
    add rows, then restores the snapshot exactly — including ids, so nothing
    that recorded an id before this test can be invalidated by it.
    """
    conn = get_db()
    cols = [r[1] for r in conn.execute('PRAGMA table_info(predictions)')]
    saved = [tuple(r) for r in conn.execute(
        'SELECT %s FROM predictions' % ', '.join(cols))]
    conn.execute('DELETE FROM predictions')
    conn.commit()

    class _Rows:
        def add(self, crop, barangay='Central', month=7,
                pest='Brown Planthopper', severity='High',
                created_at='2026-07-15 08:00:00'):
            _insert(conn, crop, barangay, month, pest, severity, created_at)
            conn.commit()

    try:
        yield _Rows()
    finally:
        conn.execute('DELETE FROM predictions')
        placeholders = ', '.join('?' * len(cols))
        conn.executemany(
            'INSERT INTO predictions (%s) VALUES (%s)'
            % (', '.join(cols), placeholders), saved)
        conn.commit()
        conn.close()


# ── T1 ────────────────────────────────────────────────────────────────────────

def test_t1_zero_predictions_does_not_borrow_the_rice_training_table(
        admin_client, predictions):
    """Zero rows, populated features.csv on disk: the charts stay empty.

    The second half is the part that discriminates — it names the exact values
    the old code injected and requires their absence.
    """
    expected_absent = _training_fallback_values()

    html = admin_client.get('/dashboard').get_data(as_text=True)

    monthly = _json_const(html, 'monthlyData')
    pest = _json_const(html, 'pestData')

    # The prediction-derived charts are genuinely empty.
    assert monthly.get('labels') == [], monthly
    assert monthly.get('values') == [], monthly
    assert pest.get('labels') == [], pest
    assert pest.get('values') == [], pest

    # And specifically NOT the training data the fallback used to supply.
    for pest_name in expected_absent['pests']:
        assert pest_name not in pest.get('labels', []), (
            '%r came from the Rice training table, not from a prediction'
            % pest_name)
    for value in expected_absent['monthly_values']:
        assert value not in monthly.get('values', []), (
            '%r is a training-table monthly mean' % value)

    # The y-axis label the fallback set is gone with it.
    assert 'Training Data' not in (monthly.get('ylabel') or '')
    assert 'Area Affected' not in (monthly.get('ylabel') or '')


# ── T2 ────────────────────────────────────────────────────────────────────────

def test_t2_mango_filter_never_shows_rice_data(admin_client, predictions):
    """crop=Mango with zero Mango rows and Rice rows present.

    The old fallback ignored the crop filter entirely and always read the Rice
    table, so the page showed Rice pests under a Mango chip.
    """
    expected_absent = _training_fallback_values()

    predictions.add('Rice', pest='Rice Blast', severity='High')
    predictions.add('Rice', pest='Stem Borer', severity='Moderate')

    html = admin_client.get('/dashboard?crop=Mango').get_data(as_text=True)

    monthly = _json_const(html, 'monthlyData')
    pest = _json_const(html, 'pestData')

    assert pest.get('labels') == [], (
        'Mango filter returned data while no Mango prediction exists: %r' % pest)
    assert monthly.get('values') == [], monthly

    # Neither the training table nor the live Rice rows may leak through.
    for pest_name in expected_absent['pests'] + ['Rice Blast', 'Stem Borer']:
        assert pest_name not in pest.get('labels', []), (
            '%r is Rice data rendered under a Mango filter' % pest_name)

    # The page still declares the filter it is honouring.
    assert 'Mango' in html


# ── T3 ────────────────────────────────────────────────────────────────────────

def test_t3_zero_rows_cannot_produce_nonzero_alerts_or_severity(
        admin_client, predictions):
    """The self-contradiction case.

    The old page printed "Computed over all 0 logged predictions" beside an
    Active High-Risk Alerts value of 664, taken from the training table.
    """
    expected_absent = _training_fallback_values()

    html = admin_client.get('/dashboard').get_data(as_text=True)

    # The page agrees with itself about how many records it is describing.
    m = re.search(r'Computed over all (\d+) logged prediction', html)
    assert m, 'the "computed over" scope line is missing'
    assert m.group(1) == '0'

    assert _active_high_alerts(html) == 0
    assert _severity_kpis(html) == [0, 0, 0]

    # Specifically not the training-table counts (Low 606 / Mod 527 / High 664).
    training = expected_absent['severity']
    assert _active_high_alerts(html) != training.get('High'), (
        'active_high_alerts still equals the training-table High count')
    assert _severity_kpis(html) != [training.get('Low'),
                                    training.get('Moderate'),
                                    training.get('High')]


# ── T4 ────────────────────────────────────────────────────────────────────────

def test_t4_populated_dashboard_is_unchanged(admin_client, predictions):
    """Regression guard: with rows present the panels render exactly as before."""
    predictions.add('Rice', barangay='Central', month=7,
                    pest='Brown Planthopper', severity='High')
    predictions.add('Rice', barangay='Central', month=7,
                    pest='Brown Planthopper', severity='High')
    predictions.add('Mango', barangay='Ibayo', month=3,
                    pest='Mango Fruit Fly', severity='Low')

    html = admin_client.get('/dashboard').get_data(as_text=True)

    monthly = _json_const(html, 'monthlyData')
    pest = _json_const(html, 'pestData')

    assert monthly['labels'] == ['March', 'July']
    assert monthly['values'] == [1, 2]
    assert monthly['ylabel'] == 'Prediction Count'

    assert pest['labels'] == ['Brown Planthopper', 'Mango Fruit Fly']
    assert pest['values'] == [2, 1]

    assert _active_high_alerts(html) == 2
    assert _severity_kpis(html) == [1, 0, 2]      # Low 1, Moderate 0, High 2

    m = re.search(r'Computed over all (\d+) logged prediction', html)
    assert m and m.group(1) == '3'

    # The recent-predictions table renders rather than the empty-state card.
    assert 'Recent Predictions' in html
    assert 'Brown Planthopper' in html


# ── T5 ────────────────────────────────────────────────────────────────────────

def test_t5_non_prediction_panels_survive_an_empty_prediction_log(
        admin_client, predictions):
    """A panel goes empty when ITS OWN source is empty, never a neighbour's.

    None of the four below reads a prediction row, so all four must render
    unchanged at zero predictions.
    """
    html = admin_client.get('/dashboard').get_data(as_text=True)

    # 1. Official government outbreak records (hardcoded OUTBREAK_RECORDS).
    assert 'Official Outbreak Intelligence' in html
    assert 'Real Government Data' in html

    # 2. Climate context (the wet-season advisory, NASA POWER 1991-2020).
    assert 'NASA POWER, 1991' in html
    assert 'wet season' in html
    assert 'PAGASA' not in html

    # 3. Model performance figures (read from the JSON metric reports).
    assert 'Model Performance' in html
    assert 'modelPerformance' in html

    # 4. Global feature importance (read from the same reports).
    assert 'Feature Importance' in html
    assert 'fiChart' in html
    fi_by_crop = _json_const(html, 'fiByCrop')
    assert fi_by_crop, 'feature importance vanished with the predictions'


# ── T6 ────────────────────────────────────────────────────────────────────────

def test_t6_dashboard_reads_the_redirected_database(admin_client, predictions):
    """PESTDSS_DB_PATH must govern what the Dashboard reads.

    Before app/routes.py imported the shared helper it declared its own
    DB_PATH literal with no environment lookup, so this page read the real
    predictions.db no matter where the process had been redirected. This test
    is only meaningful because that literal is gone.
    """
    from app import db as app_db
    from app import routes

    # BEHAVIOUR FIRST. The structural assertions at the end of this test are
    # only a description of the fix; this half is the fix. Asserted before them
    # on purpose, so a regression fails on what the page actually did rather
    # than on the shape of the module.
    predictions.add('Eggplant', barangay='Tenejero', month=5,
                    pest='Eggplant Fruit and Shoot Borer', severity='Moderate')

    html = admin_client.get('/dashboard').get_data(as_text=True)

    m = re.search(r'Computed over all (\d+) logged prediction', html)
    assert m, 'the "computed over" scope line is missing'
    assert m.group(1) == '1', (
        'the Dashboard reported %s records for a test database holding 1 — '
        'it is reading a different database' % m.group(1))

    pest = _json_const(html, 'pestData')
    assert pest['labels'] == ['Eggplant Fruit and Shoot Borer'], (
        'the pest chart shows %r, which cannot have come from the one row this '
        'test wrote to the redirected database' % (pest.get('labels'),))

    # Structural: the private path and private connector are gone for good.
    assert not hasattr(routes, 'DB_PATH'), (
        'app/routes.py declares its own DB_PATH again')
    assert routes.get_db is app_db.get_db


# ── T7 ────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize('query, expected', [
    ('',
     'No saved predictions. The Dashboard shows prediction history.'),
    ('?crop=Eggplant',
     'No saved predictions for Eggplant. The Dashboard shows prediction history.'),
    ('?barangay=Ibayo',
     'No saved predictions in Ibayo. The Dashboard shows prediction history.'),
    ('?crop=Eggplant&barangay=Ibayo',
     'No saved predictions for Eggplant in Ibayo. '
     'The Dashboard shows prediction history.'),
])
def test_t7_empty_state_names_exactly_the_active_filters(
        admin_client, predictions, query, expected):
    """The empty-state sentence states what is empty — no more, no less.

    The copy is assembled from two independent optional clauses, so all four
    filter combinations are asserted here rather than only the one a developer
    happened to open. A sentence that named the crop while a barangay filter was
    also active would understate what the page is describing, which is the same
    fault the training-data fallback had.
    """
    html = admin_client.get('/dashboard' + query).get_data(as_text=True)

    m = re.search(r'bi-inbox[^>]*></i>\s*(.*?)\s*<a\s', html, re.S)
    assert m, 'the empty-state card did not render'
    text = re.sub(r'\s+', ' ', m.group(1)).strip()
    assert text == expected
