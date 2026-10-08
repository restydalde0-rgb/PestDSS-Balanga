"""The built-in weather reference (app/weather_reference): every day of NASA
POWER weather for Balanga from 1991, kept up to date from NASA.

What is pinned here:
  * a month is built from EVERY day of it, or not offered at all;
  * 2014-2024 agree to the decimal with the training weather (weather_data.csv),
    so the model gets weather on its own scale;
  * the 1991-2020 climate averages the pages show are computed from this file;
  * a NASA file / NASA answer for another place, or a failed download, changes
    nothing;
  * an import fills only EMPTY weather cells, with that month's values;
  * nothing a user sees still says PAGASA.

Writes go to tmp_path only (weather_reference.DAILY_PATH is pointed there);
tests/conftest.py blocks every NASA download and hashes every live file.
"""
import calendar
import io
import os
import re
from datetime import date, timedelta

import pandas as pd
import pytest

from app import weather_reference as wr

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _power_csv(days, lat=14.676, lon=120.536, fill=None):
    """A NASA POWER daily CSV, header block and all, for these dates."""
    head = ['-BEGIN HEADER-', 'NASA/POWER Source Native Resolution Daily Data',
            'Location: latitude  %s   longitude %s' % (lat, lon),
            '-END HEADER-', 'YEAR,DOY,T2M,T2M_MAX,T2M_MIN,RH2M,PRECTOTCORR']
    rows = []
    for d in days:
        v = (-999, -999, -999, -999, -999) if fill and d in fill else (27.0, 31.0, 24.0, 80.0, 2.0)
        rows.append('%d,%d,%s,%s,%s,%s,%s' % ((d.year, d.timetuple().tm_yday) + v))
    return '\n'.join(head + rows) + '\n'


def _days(start, end):
    out, d = [], start
    while d <= end:
        out.append(d)
        d += timedelta(days=1)
    return out


@pytest.fixture
def ref(tmp_path, monkeypatch):
    """The reference pointed at an empty file in tmp_path."""
    path = str(tmp_path / 'nasa_daily.csv')
    monkeypatch.setattr(wr, 'DAILY_PATH', path)
    return path


# ── The real file (read only) ────────────────────────────────────────────────

class TestTheFile:
    def test_every_day_from_1991_with_no_gaps(self):
        d = wr.read_daily()
        assert d['datetime'].min().date() == date(1991, 1, 1)
        full = pd.date_range(d['datetime'].min(), d['datetime'].max())
        assert len(full) == len(d)                             # no missing day
        assert int(d[list(wr.PARAMS)].isna().sum().sum()) == 0

    def test_2014_to_2024_match_the_training_weather(self):
        m = wr.monthly()
        old = pd.read_csv(os.path.join(REPO, 'data', 'raw', 'weather_data.csv'))
        j = m.merge(old, on=['Year', 'Month'], suffixes=('_n', '_o'))
        assert len(j) == 132
        for c in wr.FIELDS:
            assert ((j[c + '_n'] - j[c + '_o']).abs() < 0.001).all(), c

    def test_a_month_is_built_from_every_day(self):
        v = wr.month_values(2016, 2)                           # leap year
        assert v['days'] == 29 and v['first'] == date(2016, 2, 1) and v['last'] == date(2016, 2, 29)
        d = wr.read_daily()
        feb = d[(d['datetime'].dt.year == 2016) & (d['datetime'].dt.month == 2)]
        assert v['rainfall'] == round(feb['PRECTOTCORR'].sum(), 1)
        assert v['temp'] == round(feb['T2M'].mean(), 1)

    def test_the_climate_averages_shown_are_computed_from_it(self):
        from app import routes
        m = wr.monthly()
        n = m[(m['Year'] >= 1991) & (m['Year'] <= 2020)]
        g = n.groupby('Month').mean(numeric_only=True)
        for month, row in routes.CLIMATE_NORMALS.items():
            assert row['rainfall'] == round(g.loc[month, 'rainfall'], 1), month
            assert row['max_temp'] == round(g.loc[month, 'tempmax'], 1), month
            assert row['min_temp'] == round(g.loc[month, 'tempmin'], 1), month
            assert row['mean_temp'] == round(g.loc[month, 'temp'], 1), month
        assert routes.PAGASA_MONTHLY is routes.CLIMATE_NORMALS   # old name, same values


# ── Reading and writing (tmp file) ───────────────────────────────────────────

class TestLoadAndUpdate:
    def test_a_month_with_a_missing_day_is_left_out(self, ref, tmp_path):
        f = tmp_path / 'dl.csv'
        days = _days(date(2020, 1, 1), date(2020, 2, 29))
        f.write_text(_power_csv(days, fill={date(2020, 2, 10)}))
        wr.load_file(str(f))
        m = wr.monthly()
        assert list(zip(m['Year'], m['Month'])) == [(2020, 1)]
        assert wr.month_values(2020, 2) is None

    def test_another_place_is_refused(self, ref, tmp_path):
        f = tmp_path / 'dl.csv'
        f.write_text(_power_csv(_days(date(2020, 1, 1), date(2020, 1, 31)), lat=10.3, lon=123.9))
        with pytest.raises(wr.WeatherReferenceError, match='not Balanga'):
            wr.load_file(str(f))
        assert not os.path.exists(ref)

    def test_loading_again_adds_only_new_days(self, ref, tmp_path):
        f = tmp_path / 'dl.csv'
        f.write_text(_power_csv(_days(date(2020, 1, 1), date(2020, 1, 31))))
        assert wr.load_file(str(f)).startswith('31 days added')
        f.write_text(_power_csv(_days(date(2020, 1, 15), date(2020, 2, 29))))
        assert wr.load_file(str(f)).startswith('29 days added, 17 updated')
        assert len(wr.read_daily()) == 60

    def test_update_from_nasa_adds_the_newer_days(self, ref, tmp_path, monkeypatch):
        f = tmp_path / 'dl.csv'
        f.write_text(_power_csv(_days(date(2020, 1, 1), date(2020, 1, 31))))
        wr.load_file(str(f))
        asked = {}

        def fake(start, end, timeout=60):
            asked.update(start=start, end=end)
            return wr.parse_power_csv(_power_csv(_days(start, date(2020, 2, 29))))
        monkeypatch.setattr(wr, 'fetch_from_nasa', fake)
        res = wr.update_from_nasa(today=date(2020, 3, 5))
        assert res['ok'] and res['added'] == 29
        assert asked == {'start': date(2020, 2, 1), 'end': date(2020, 3, 4)}
        assert wr.month_values(2020, 2)['days'] == 29

    def test_a_failed_download_changes_nothing(self, ref, tmp_path):
        f = tmp_path / 'dl.csv'
        f.write_text(_power_csv(_days(date(2020, 1, 1), date(2020, 1, 31))))
        wr.load_file(str(f))
        before = open(ref, 'rb').read()
        res = wr.update_from_nasa(today=date(2020, 3, 5))      # conftest: NASA blocked
        assert res['ok'] is False and 'switched off' in res['message']
        assert open(ref, 'rb').read() == before

    def test_an_automatic_update_happens_once_and_only_when_needed(self, ref, tmp_path, monkeypatch):
        f = tmp_path / 'dl.csv'
        f.write_text(_power_csv(_days(date(2020, 1, 1), date(2020, 1, 31))))
        wr.load_file(str(f))
        calls = []
        monkeypatch.setattr(wr, 'update_from_nasa', lambda **k: calls.append(k) or
                            wr._last_try.update(ok=False, at=__import__('time').time()))
        assert wr.ensure_months([(2020, 1)]) is None             # held already
        assert wr.ensure_months([(2099, 1)]) is None             # in the future
        wr.ensure_months([(2020, 2)])
        wr.ensure_months([(2020, 3)])                            # not retried right after a failure
        assert len(calls) == 1


# ── Import fills empty weather ───────────────────────────────────────────────

class TestImportFill:
    def _rows(self):
        import sys
        sys.path.insert(0, os.path.join(REPO, 'src'))
        from app import datasets as ds
        return pd.read_csv(ds.DATASETS['rice']['path'], dtype=str, keep_default_na=False).head(5)

    def test_only_empty_cells_are_filled(self):
        from app import dataset_validation as dv
        df = self._rows()
        y, m = int(df.loc[0, 'Year']), int(df.loc[0, 'Month'])
        df.loc[0, ['temp', 'humidity']] = ''
        df.loc[1, 'rainfall'] = 'heavy'
        clean, rej, summary = dv.clean_and_validate('rice', df)
        nasa = wr.month_values(y, m)
        assert clean.loc[0, 'temp'] == nasa['temp'] and clean.loc[0, 'humidity'] == nasa['humidity']
        assert summary['weather_filled'] == 1
        kinds = {c['kind']: c for c in summary['corrections']}
        assert kinds['weather']['columns'] == {'temp': 1, 'humidity': 1}
        assert list(rej['_row_number']) == [3]                   # 'heavy' is still rejected

    def test_a_month_nasa_lacks_is_rejected_with_the_reason(self):
        from app import dataset_validation as dv
        df = self._rows()
        df.loc[0, 'Year'] = '2099'
        df.loc[0, 'temp'] = ''
        _, rej, _ = dv.clean_and_validate('rice', df)
        assert 'NASA weather for 2099-' in rej.iloc[0]['_reason']


# ── Dataset Management ───────────────────────────────────────────────────────

class TestAdmin:
    def test_the_panel(self, admin_client):
        html = admin_client.get('/admin/datasets').get_data(as_text=True)
        assert 'id="weatherRefRow"' in html
        row = re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', ' ', html.split('id="weatherRefRow"')[1].split('</form>')[0]))
        assert 'Weather data from NASA, 1991 to ' in row and 'Last updated' in row
        assert 'Update from NASA' in html and 'Load NASA file' in html

    def test_update_says_when_nasa_cannot_be_reached(self, admin_client, ref):
        r = admin_client.post('/admin/weather/update', data={'csrf_token': admin_client.csrf},
                              follow_redirects=True)
        assert 'could not be updated from NASA' in r.get_data(as_text=True)

    def test_load_a_nasa_file(self, admin_client, ref):
        body = _power_csv(_days(date(2020, 1, 1), date(2020, 1, 31))).encode()
        r = admin_client.post('/admin/weather/load', data={'csrf_token': admin_client.csrf,
                                                           'file': (io.BytesIO(body), 'nasa.csv')},
                              content_type='multipart/form-data', follow_redirects=True)
        assert '31 days added' in r.get_data(as_text=True)
        assert wr.month_values(2020, 1)['days'] == 31

    def test_staff_cannot(self, staff_client, ref):
        r = staff_client.post('/admin/weather/update', data={'csrf_token': getattr(staff_client, 'csrf', '')})
        assert r.status_code in (302, 403)
        assert not os.path.exists(ref)


# ── Field observations use the same weather ─────────────────────────────────

def test_field_observation_weather_is_nasas_month():
    from app import field_observations as fo
    got = fo._historical_weather('2019-08-15')
    nasa = wr.month_values(2019, 8)
    assert got == {f: nasa[f] for f in fo.WEATHER_FIELDS}


# ── No PAGASA left anywhere a user can see ───────────────────────────────────

def _visible(html):
    html = re.sub(r'<(script|style)[^>]*>.*?</\1>', ' ', html, flags=re.S)
    html = re.sub(r'<!--.*?-->', ' ', html, flags=re.S)
    return re.sub(r'<[^>]+>', ' ', html)


@pytest.mark.parametrize('url', ['/', '/about', '/predict', '/dashboard', '/crop-intelligence',
                                 '/analytics', '/field-observations', '/history', '/farm-map',
                                 '/reports/outlook?period=month&year=2024&month=7&lang=en',
                                 '/reports/outlook?period=year&year=2024&lang=fil'])
def test_no_page_says_pagasa(admin_client, url):
    r = admin_client.get(url)
    assert r.status_code == 200
    assert 'PAGASA' not in _visible(r.get_data(as_text=True)).upper(), url


def test_no_translation_says_pagasa():
    js = open(os.path.join(REPO, 'static', 'js', 'main.js'), encoding='utf-8').read()
    values = re.findall(r"^\s*'[^']+'\s*:\s*(['\"])(.*?)\1,?\s*$", js, flags=re.M)
    assert values
    assert not [v for _, v in values if 'pagasa' in v.lower()]
