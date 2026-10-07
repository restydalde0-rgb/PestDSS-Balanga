"""The Balanga City Pest & Disease Outlook report (Reports menu).

Covers the report builder (app/outlook_report.py), the PDF (app/outlook_pdf.py)
and the three pages (/reports, /reports/outlook, /reports/outlook.pdf).

Every prediction this file needs is inserted into the throw-away test database
with a 2031 timestamp -- a year no other test writes -- and deleted afterwards.
The live forecast is replaced by a fake through monkeypatch; nothing here
trains, runs a forecast or touches a live file.
"""
import re
from io import BytesIO

import pytest

from app import outlook_report as orp

TEST_YEAR = 2031


# ── Fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture
def saved_predictions(app):
    """Predictions for July 2031 (and two decoys) in the test database."""
    from app.db import get_db
    rows = [
        # July 2031 -- counted in a July 2031 report
        ('%d-07-03 08:00:00' % TEST_YEAR, 'Rice', 'Tenejero', 7, 'Rice Blast', 'High'),
        ('%d-07-04 08:00:00' % TEST_YEAR, 'Rice', 'Tenejero', 7, 'Rice Blast', 'Moderate'),
        ('%d-07-05 08:00:00' % TEST_YEAR, 'Rice', 'Tenejero', 7, 'Brown Planthopper', 'Low'),
        ('%d-07-06 08:00:00' % TEST_YEAR, 'Rice', 'Cupang Proper', 7, 'Brown Planthopper', 'High'),
        ('%d-07-06 09:00:00' % TEST_YEAR, 'Rice', 'Cupang Proper', 7, 'Brown Planthopper', 'High'),
        ('%d-07-07 08:00:00' % TEST_YEAR, 'Mango', 'Bagumbayan', 7, 'Anthracnose', 'High'),
        # Decoys: another month of the same year, and the same month a year later
        ('%d-08-01 08:00:00' % TEST_YEAR, 'Rice', 'Puerto Rivas', 8, 'Stem Borer', 'Low'),
        ('%d-07-01 08:00:00' % (TEST_YEAR + 1), 'Rice', 'Ibayo', 7, 'Rice Bug', 'High'),
    ]
    conn = get_db()
    for r in rows:
        conn.execute("INSERT INTO predictions (created_at, crop_type, barangay, "
                     "month, predicted_pest, severity) VALUES (?,?,?,?,?,?)", r)
    conn.commit()
    conn.close()
    try:
        yield rows
    finally:
        conn = get_db()
        conn.execute("DELETE FROM predictions WHERE strftime('%Y', created_at) IN (?, ?)",
                     (str(TEST_YEAR), str(TEST_YEAR + 1)))
        conn.commit()
        conn.close()


def _fake_forecast(years=(2031, 2032)):
    labels = ['%s %d' % (m, y) for y in years for m in orp._MONTH_ABBR]
    return {'labels': labels,
            'point': [float(10 + i % 12) for i in range(len(labels))],
            'lo80': [4.0] * len(labels), 'hi80': [20.0] * len(labels),
            'method_label': 'Seasonal Naive', 'version_label': 'forecast_rice_vTEST'}


@pytest.fixture
def rice_forecast(monkeypatch):
    fake = _fake_forecast()
    monkeypatch.setattr(orp, '_active_forecast',
                        lambda crop: fake if crop == 'Rice' else None)
    return fake


def _crop(report, name):
    return next(c for c in report['crops'] if c['crop'] == name)


def _build(*args, **kw):
    return orp.build(*args, **kw)


# ── Request parsing ───────────────────────────────────────────────────────────

class TestParseRequest:
    def test_month_report(self):
        assert orp.parse_request({'period': 'month', 'year': '2026', 'month': '7',
                                  'lang': 'fil'}) == ('month', 2026, 7, 'fil')

    def test_year_report_has_no_month(self):
        assert orp.parse_request({'period': 'year', 'year': '2025',
                                  'month': '7'}) == ('year', 2025, None, 'en')

    @pytest.mark.parametrize('args', [
        {'period': 'week'}, {'lang': 'es'}, {'year': 'abc'}, {'year': '1999'},
        {'year': '2101'}, {'period': 'month', 'month': '13'},
        {'period': 'month', 'month': '0'}, {'period': 'month', 'month': 'x'},
    ])
    def test_rejects_bad_input(self, args):
        with pytest.raises(orp.ReportRequestError):
            orp.parse_request(args)


# ── The builder ───────────────────────────────────────────────────────────────

class TestMonthReport:
    def test_every_crop_and_section_present(self, app, saved_predictions):
        with app.app_context():
            r = _build('month', TEST_YEAR, 7, 'en')
        assert [c['crop'] for c in r['crops']] == ['Rice', 'Mango', 'Eggplant']
        for c in r['crops']:
            for section in ('usual', 'official', 'forecast', 'predictions', 'actions'):
                assert section in c
        assert r['period_label'] == 'July %d' % TEST_YEAR
        assert r['season'] == 'Wet'
        assert r['filename'] == 'Balanga_Pest_Outlook_%d-07_en.pdf' % TEST_YEAR

    def test_weather_is_the_nasa_average_for_the_month(self, app):
        with app.app_context():
            r = _build('month', TEST_YEAR, 7, 'en')
        assert '444 mm' in r['weather']['text']          # NASA POWER 1991-2020 July: 444.1
        assert '28.6' in r['weather']['text']            # average daily max
        assert 'PAGASA' not in str(r)

    def test_predictions_only_for_that_month_and_year(self, app, saved_predictions):
        with app.app_context():
            rice = _crop(_build('month', TEST_YEAR, 7, 'en'), 'Rice')['predictions']
        assert rice['total'] == 5                        # decoys excluded
        names = [row['barangay'] for row in rice['rows']]
        assert 'Puerto Rivas' not in names and 'Ibayo' not in names

    def test_barangay_breakdown(self, app, saved_predictions):
        with app.app_context():
            rows = _crop(_build('month', TEST_YEAR, 7, 'en'), 'Rice')['predictions']['rows']
        by = {row['barangay']: row for row in rows}
        assert by['Tenejero'] == {'barangay': 'Tenejero', 'count': 3, 'high': 1,
                                  'top_pest': 'Rice Blast'}
        assert by['Cupang Proper']['count'] == 2 and by['Cupang Proper']['high'] == 2
        # Most high-severity predictions first
        assert rows[0]['barangay'] == 'Cupang Proper'

    def test_prediction_scope_is_stated(self, app, saved_predictions):
        with app.app_context():
            rice = _crop(_build('month', TEST_YEAR, 7, 'en'), 'Rice')['predictions']
        assert rice['scope'] == 'Predictions for July saved during %d.' % TEST_YEAR

    def test_actions_follow_most_predicted_pest(self, app, saved_predictions):
        with app.app_context():
            item = _crop(_build('month', TEST_YEAR, 7, 'en'), 'Rice')['actions']['items'][0]
        assert item['pest'] == 'Brown Planthopper'        # 3 of 5 predictions
        assert item['severity'] == 'High'                 # its most common severity
        assert 'most predicted' in item['basis']
        assert item['advice']

    def test_without_predictions_actions_use_usual_pest(self, app):
        with app.app_context():
            r = _build('month', TEST_YEAR, 7, 'en')
        eggplant = _crop(r, 'Eggplant')
        assert eggplant['predictions']['total'] == 0
        assert eggplant['predictions']['empty']
        item = eggplant['actions']['items'][0]
        assert item['pest'] == eggplant['usual']['top'][0]['pest']
        assert 'most often seen' in item['basis']

    def test_official_records_are_same_season(self, app):
        with app.app_context():
            off = _crop(_build('month', TEST_YEAR, 7, 'en'), 'Rice')['official']
        periods = [row['period'] for p in off['pests'] for row in p['rows']]
        assert periods and all(p.startswith('WS-') for p in periods)
        stem = next(p for p in off['pests'] if p['pest'] == 'Stem Borer')
        assert stem['threshold'] == '2 insects / sq.m.'
        assert stem['trend'].startswith('Falling: 15 ha')  # WS-2025 15 vs WS-2024 24

    def test_usual_is_labelled_model_reference_data(self, app):
        with app.app_context():
            usual = _crop(_build('month', TEST_YEAR, 7, 'en'), 'Rice')['usual']
        assert usual['available']
        assert 1 <= len(usual['top']) <= 3
        assert usual['model_ref'].startswith('Model reference data:')
        assert sum(usual['severity_mix'].values()) in (99, 100, 101)


class TestYearReport:
    def test_predictions_cover_every_month_of_the_year(self, app, saved_predictions):
        with app.app_context():
            rice = _crop(_build('year', TEST_YEAR, None, 'en'), 'Rice')['predictions']
        assert rice['total'] == 6                        # July + August, not next year
        assert rice['scope'] == 'Predictions saved during %d.' % TEST_YEAR

    def test_official_records_only_that_year(self, app):
        with app.app_context():
            r = _build('year', 2024, None, 'en')
        rice = _crop(r, 'Rice')['official']
        assert {row['period'] for p in rice['pests'] for row in p['rows']} == {'WS-2024'}

    def test_year_without_records_names_latest(self, app):
        with app.app_context():
            mango = _crop(_build('year', 2025, None, 'en'), 'Mango')['official']
        assert mango['pests'] == []
        assert 'Latest on record: Nov–Dec 2024' in mango['empty']

    def test_usual_splits_by_season(self, app):
        with app.app_context():
            usual = _crop(_build('year', 2024, None, 'en'), 'Rice')['usual']
        assert any(s.startswith('Wet Season:') for s in usual['seasons'])
        assert any(s.startswith('Dry Season:') for s in usual['seasons'])

    def test_weather_is_the_annual_summary(self, app):
        with app.app_context():
            text = _build('year', 2024, None, 'en')['weather']['text']
        assert 'across the year' in text and 'August' in text


class TestForecast:
    def test_month_inside_window(self, app, rice_forecast):
        with app.app_context():
            fc = _crop(_build('month', TEST_YEAR, 7, 'en'), 'Rice')['forecast']
        i = rice_forecast['labels'].index('Jul %d' % TEST_YEAR)
        assert fc['available'] and fc['point'] == rice_forecast['point'][i]
        assert '80% range: 4–20' in fc['text']
        assert 'not whether an outbreak' in fc['note']

    def test_month_outside_window(self, app, rice_forecast):
        with app.app_context():
            fc = _crop(_build('month', 2040, 1, 'en'), 'Rice')['forecast']
        assert not fc['available']
        assert 'outside the live forecast' in fc['text']
        assert 'Jan 2031 to Dec 2032' in fc['text']

    def test_year_sums_its_months(self, app, rice_forecast):
        with app.app_context():
            fc = _crop(_build('year', TEST_YEAR, None, 'en'), 'Rice')['forecast']
        assert fc['months'] == 12
        assert fc['point'] == sum(rice_forecast['point'][:12])

    def test_crop_without_forecast(self, app, rice_forecast):
        with app.app_context():
            fc = _crop(_build('month', TEST_YEAR, 7, 'en'), 'Mango')['forecast']
        assert not fc['available'] and fc['text'] == 'No live forecast for this crop.'


class TestResilience:
    def test_removed_dataset_is_said_not_hidden(self, app, monkeypatch, tmp_path):
        from app import datasets as ds
        monkeypatch.setitem(ds.DATASETS['mango'], 'path', str(tmp_path / 'gone.csv'))
        with app.app_context():
            r = _build('month', TEST_YEAR, 7, 'en')
        # One dataset: a crop it has no rows for is left out of the report,
        # and the report says so up front rather than hiding it.
        assert 'Mango' not in [c['crop'] for c in r['crops']]
        assert r['absent'] == ['Mango']
        assert any('Mango: not in the current dataset' in g for g in r['glance'])
        assert _crop(r, 'Rice')['usual']['available']     # the rest still builds

    def test_a_failing_section_does_not_break_the_report(self, app, monkeypatch):
        def boom(*a):
            raise RuntimeError('records unreadable')
        monkeypatch.setattr(orp, '_official', boom)
        with app.app_context():
            r = _build('month', TEST_YEAR, 7, 'en')
        off = _crop(r, 'Rice')['official']
        assert off['available'] is False and 'records unreadable' in off['text']
        assert _crop(r, 'Rice')['usual']['available']

    def test_builder_writes_nothing(self, app, saved_predictions):
        from app.db import get_db
        conn = get_db()
        before = conn.execute('SELECT COUNT(*) FROM predictions').fetchone()[0]
        audit = conn.execute('SELECT COUNT(*) FROM audit_log').fetchone()[0]
        conn.close()
        with app.app_context():
            _build('month', TEST_YEAR, 7, 'fil')
            _build('year', TEST_YEAR, None, 'en')
        conn = get_db()
        assert conn.execute('SELECT COUNT(*) FROM predictions').fetchone()[0] == before
        assert conn.execute('SELECT COUNT(*) FROM audit_log').fetchone()[0] == audit
        conn.close()


class TestFilipino:
    def test_both_languages_have_every_sentence(self):
        assert set(orp.TEXT['en']) == set(orp.TEXT['fil'])
        for key in orp.TEXT['en']:
            en_fields = set(re.findall(r'\{(\w+)\}', orp.TEXT['en'][key]))
            fil_fields = set(re.findall(r'\{(\w+)\}', orp.TEXT['fil'][key]))
            assert en_fields == fil_fields, key

    def test_report_is_in_filipino(self, app, saved_predictions):
        with app.app_context():
            r = _build('month', TEST_YEAR, 7, 'fil')
        assert r['period_label'] == 'Hulyo %d' % TEST_YEAR
        assert _crop(r, 'Rice')['display'] == 'Palay (Rice)'
        assert r['glance'][0].startswith('Mga pesteng dapat bantayan sa Palay')
        english = {orp.TEXT['en'][k] for k in orp.TEXT['en']}
        flat = [r['weather']['text']] + r['glance'] + r['notes']
        for c in r['crops']:
            flat += [c['usual'].get('model_ref'), c['usual'].get('severity_text'),
                     c['forecast'].get('text'), c['predictions'].get('scope'),
                     c['official'].get('scope'), c['actions'].get('general')]
        for line in filter(None, flat):
            assert line not in english, line
            assert 'Pests to watch' not in line and 'Predictions for' not in line

    def test_english_only_advice_is_disclosed(self, app, saved_predictions):
        with app.app_context():
            item = _crop(_build('month', TEST_YEAR, 7, 'fil'), 'Rice')['actions']['items'][0]
        assert item['advice'] and 'nasa Ingles' in item['advice_lang']
        with app.app_context():
            item = _crop(_build('month', TEST_YEAR, 7, 'en'), 'Rice')['actions']['items'][0]
        assert item['advice_lang'] == ''


# ── PDF ───────────────────────────────────────────────────────────────────────

class TestPdf:
    def _text(self, data):
        pypdf = pytest.importorskip('pypdf')
        return ' '.join(p.extract_text() for p in pypdf.PdfReader(BytesIO(data)).pages)

    def test_pdf_carries_the_same_content(self, app, saved_predictions, rice_forecast):
        from app import outlook_pdf
        with app.app_context():
            r = _build('month', TEST_YEAR, 7, 'en', generated_by='Staff One')
        data = outlook_pdf.render(r)
        assert data[:4] == b'%PDF'
        text = self._text(data)
        for needle in ('Balanga City Pest & Disease Outlook', 'July %d' % TEST_YEAR,
                       'Rice', 'Mango', 'Eggplant', 'Tenejero', 'Cupang Proper',
                       'Stem Borer', '444 mm', 'Staff One', 'About this report'):
            assert needle in text, needle

    def test_filipino_pdf(self, app):
        from app import outlook_pdf
        with app.app_context():
            r = _build('year', 2024, None, 'fil')
        text = self._text(outlook_pdf.render(r))
        assert 'Palay (Rice)' in text and 'Tungkol sa ulat na ito' in text

    def test_clean_escapes_markup_and_unknown_characters(self):
        from app.outlook_pdf import _clean
        assert _clean('a < b & c') == 'a &lt; b &amp; c'
        assert _clean('≥30°C — ok') == '&gt;=30°C — ok'
        assert _clean('雨') == '?'


# ── Pages ─────────────────────────────────────────────────────────────────────

class TestPages:
    def test_staff_can_open_the_reports_page(self, staff_client):
        r = staff_client.get('/reports')
        assert r.status_code == 200
        body = r.get_data(as_text=True)
        assert 'action="/reports/outlook"' in body
        assert 'formaction="/reports/outlook.pdf"' in body
        assert 'href="/reports"' in body                 # menu link
        assert 'data-i18n="nav-reports"' in body

    def test_staff_report_page(self, staff_client, saved_predictions):
        r = staff_client.get('/reports/outlook?period=month&year=%d&month=7&lang=en'
                             % TEST_YEAR)
        assert r.status_code == 200
        body = r.get_data(as_text=True)
        assert 'Balanga City Pest &amp; Disease Outlook' in body
        assert 'Tenejero' in body and 'window.print()' in body
        assert ('/reports/outlook.pdf?' in body)
        article = body[body.index('<article'):body.index('</article>')]
        assert 'data-i18n' not in article                # site switch can't rewrite it

    def test_admin_filipino_report_page(self, admin_client):
        r = admin_client.get('/reports/outlook?period=year&year=2024&lang=fil')
        assert r.status_code == 200
        body = r.get_data(as_text=True)
        assert 'lang="fil"' in body and 'Palay (Rice)' in body

    def test_pdf_download_is_logged(self, staff_client):
        from app.db import get_db
        r = staff_client.get('/reports/outlook.pdf?period=year&year=2024&lang=en')
        assert r.status_code == 200
        assert r.mimetype == 'application/pdf' and r.data[:4] == b'%PDF'
        assert 'Balanga_Pest_Outlook_2024_en.pdf' in r.headers['Content-Disposition']
        conn = get_db()
        row = conn.execute("SELECT username, target, details FROM audit_log WHERE "
                           "action = 'Download Outlook Report' ORDER BY id DESC LIMIT 1"
                           ).fetchone()
        conn.close()
        assert tuple(row) == ('staff1', '2024', 'language=en')

    @pytest.mark.parametrize('url', ['/reports/outlook?period=month&month=13',
                                     '/reports/outlook.pdf?year=abc',
                                     '/reports/outlook?lang=es'])
    def test_bad_request_goes_back_to_the_form(self, staff_client, url):
        r = staff_client.get(url)
        assert r.status_code == 302 and r.location.endswith('/reports')

    @pytest.mark.parametrize('url', ['/reports', '/reports/outlook?period=year&year=2024',
                                     '/reports/outlook.pdf?period=year&year=2024'])
    def test_signed_out_visitors_are_sent_to_login(self, anon_client, url):
        r = anon_client.get(url)
        assert r.status_code == 302 and '/login' in r.location
