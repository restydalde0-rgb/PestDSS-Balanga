"""Forecast accuracy in plain words: the Monthly Average candidate, Wet / Dry
season totals scored in the backtest, the lowest possible monthly error, and
where they are shown (Dataset Management -> Forecasts, the Outlook year report).

SANDBOX. Every series is synthetic. The page test uses a throw-away forecast
registry and version folders in tmp_path; nothing reads or writes models/.
"""
import io
import json
import math
import os
import sqlite3
import types

import numpy as np
import pandas as pd
import pytest

from app import forecast_ops as fops
from app import forecast_quality as fq
from src import forecasting as F


def _series(values, start='2015-01-01'):
    idx = pd.date_range(start, periods=len(values), freq='MS')
    s = pd.Series(np.asarray(values, dtype=float), index=idx)
    s.index.freq = 'MS'
    return s


# ── Monthly Average candidate ────────────────────────────────────────────────

class TestMonthlyAverage:
    def test_is_registered_and_competes(self):
        c = F.CANDIDATES['monthly_average']
        assert c.supports_intervals and not c.is_baseline
        assert c.min_months == F.MIN_MONTHS
        assert 'monthly_average' in {x['key'] for x in F.list_candidates()}

    def test_forecast_is_the_recent_five_year_month_average(self):
        # Eight years: the first three at level 100, the last five at a
        # month-dependent level. Only the last five may count.
        old = [100.0] * 36
        recent = [float(m) for _ in range(5) for m in range(1, 13)]
        s = _series(old + recent)
        cand = F.CANDIDATES['monthly_average']
        fit = cand.fit(s)
        idx = pd.date_range('2023-01-01', periods=12, freq='MS')
        fc = cand.predict(fit, 12, index=idx)
        assert np.allclose(fc.point, np.arange(1, 13))
        assert fit.meta['window_months'] == 60

    def test_shorter_history_uses_what_there_is(self):
        s = _series([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12] * 2
                    + [3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14])
        fit = F.CANDIDATES['monthly_average'].fit(s)
        fc = F.CANDIDATES['monthly_average'].predict(
            fit, 1, index=pd.date_range('2018-01-01', periods=1, freq='MS'))
        assert fc.point[0] == pytest.approx((1 + 1 + 3) / 3)

    def test_intervals_widen_with_noise(self, series_good):
        cand = F.CANDIDATES['monthly_average']
        idx = pd.date_range('2024-01-01', periods=12, freq='MS')
        calm = cand.predict(cand.fit(series_good), 12, index=idx)
        noisy_s = series_good + np.random.default_rng(7).normal(0, 4, len(series_good))
        noisy = cand.predict(cand.fit(noisy_s), 12, index=idx)
        assert np.all(noisy.hi80 - noisy.lo80 > calm.hi80 - calm.lo80)

    def test_rejects_short_history(self):
        with pytest.raises(ValueError):
            F.CANDIDATES['monthly_average'].fit(_series(range(20)))


# ── Season totals ────────────────────────────────────────────────────────────

class TestSeasonTotals:
    def test_only_complete_seasons_by_calendar_year(self):
        idx = pd.date_range('2025-03-01', periods=24, freq='MS')   # Mar 2025 .. Feb 2027
        rows = F.season_totals(idx, np.ones(24))
        # 2025 Dry is missing Jan-Feb; 2026 both complete; 2027 incomplete.
        assert [(r['season'], r['year']) for r in rows] == [
            ('Wet', 2025), ('Dry', 2026), ('Wet', 2026)]
        assert all(r['point'] == 6 for r in rows)

    def test_dry_is_jan_to_may_plus_december(self):
        idx = pd.date_range('2026-01-01', periods=12, freq='MS')
        point = np.arange(1, 13, dtype=float)
        dry, wet = F.season_totals(idx, point, actual=point * 2)
        assert dry['season'] == 'Dry' and dry['point'] == 1 + 2 + 3 + 4 + 5 + 12
        assert wet['point'] == sum(range(6, 12)) and wet['actual'] == 2 * wet['point']

    def test_range_adds_monthly_widths_in_quadrature_and_floors_counts(self):
        idx = pd.date_range('2026-01-01', periods=12, freq='MS')
        point = np.full(12, -1.0)                 # raw negatives count as 0
        rows = F.season_totals(idx, point, point - 2, point + 2)
        assert rows[0]['point'] == 0
        assert rows[0]['hi80'] == pytest.approx(math.sqrt(6 * 4))
        assert rows[0]['lo80'] == 0

    def test_backtest_scores_season_totals(self, series_good):
        bt = F.run_backtest(series_good, F.design_backtest(len(series_good)))
        for key, r in bt['results'].items():
            m = r['metrics']
            ok = [f for f in r['folds'] if f.get('ok')]
            assert m['season_n'] == sum(len(f['seasons']) for f in ok), key
            assert m['season_n'] == 2 * len(ok)        # Jan-Dec windows: both seasons
            assert m['season_mae'] >= 0 and 0 <= m['season_coverage80'] <= 1
        f0 = bt['results']['monthly_average']['folds'][0]
        s = f0['seasons'][0]
        valid = series_good[f0['valid_start']:f0['valid_end']]
        dry = valid[~valid.index.month.isin(F.WET_MONTHS)].sum()
        assert s['season'] == 'Dry' and s['actual'] == pytest.approx(dry)


# ── Lowest possible error ────────────────────────────────────────────────────

class TestLowestPossible:
    @pytest.mark.parametrize('lam', [0.0, 0.4, 1.0, 3.7, 13.6, 40.0])
    def test_poisson_mad_matches_the_sum(self, lam):
        brute = sum(abs(k - lam) * math.exp(-lam + k * math.log(lam) - math.lgamma(k + 1))
                    for k in range(400)) if lam else 0.0
        assert fq.poisson_mad(lam) == pytest.approx(brute, rel=1e-9, abs=1e-12)

    def test_floor_uses_each_calendar_months_average(self):
        values = [2.0 if d.month in (1, 2, 3, 4, 5, 6) else 10.0
                  for d in pd.date_range('2015-01-01', periods=48, freq='MS')]
        dates = [str(d.date()) for d in pd.date_range('2015-01-01', periods=48, freq='MS')]
        expect = (fq.poisson_mad(2.0) + fq.poisson_mad(10.0)) / 2
        assert fq.lowest_possible_mae(dates, values) == pytest.approx(expect)

    def test_too_short_or_mismatched_is_none(self):
        assert fq.lowest_possible_mae(['2020-01-01'] * 10, [1.0] * 10) is None
        assert fq.lowest_possible_mae(['2020-01-01'] * 30, [1.0] * 29) is None

    def test_old_backtests_have_no_season_score(self):
        assert fq.season_test({'results': {'linear_trend': {'metrics': {'mae': 3}}}},
                              'linear_trend') is None
        assert fq.season_test({}, 'linear_trend') is None
        good = {'results': {'x': {'metrics': {'season_n': 18, 'season_mae': 10.4,
                                              'season_mean_actual': 82.0,
                                              'season_coverage80': 14 / 18}}}}
        t = fq.season_test(good, 'x')
        assert t['pct'] == 13 and t['held'] == 14 and t['n'] == 18


# ── Where it is shown ────────────────────────────────────────────────────────

@pytest.fixture
def fdb(tmp_path, monkeypatch):
    src = sqlite3.connect(fops.DB_PATH)
    ddl = [r[0] for r in src.execute(
        "SELECT sql FROM sqlite_master WHERE tbl_name = 'forecast_versions' "
        "AND sql IS NOT NULL")]
    src.close()
    db = str(tmp_path / 'fc.db')
    conn = sqlite3.connect(db)
    for statement in ddl:
        conn.execute(statement)
    conn.commit()
    monkeypatch.setattr(fops, 'DB_PATH', db)
    monkeypatch.setattr(fops, 'BASE_DIR', str(tmp_path))
    monkeypatch.setattr(fops, 'VERSIONS_DIR', str(tmp_path / 'versions'))
    monkeypatch.setattr(fops, 'current_dataset_fingerprint', lambda t: 'FP')
    yield types.SimpleNamespace(conn=conn, root=tmp_path)
    conn.close()


def _live_version(f, s, track='forecast_mango', method='monthly_average', seasons=True):
    label = track + '_vTEST'
    rel = 'versions/' + label
    d = os.path.join(str(f.root), rel)
    os.makedirs(d, exist_ok=True)
    final = F.final_fit(s, method, horizon=60)
    bt = F.run_backtest(s, F.design_backtest(len(s)), candidate_keys=[method])
    if not seasons:                                  # a version made before 1.1.0
        for k in list(bt['results'][method]['metrics']):
            if k.startswith('season_'):
                del bt['results'][method]['metrics'][k]
    for name, obj in (('forecast_output.json',
                       {'method_label': F.CANDIDATES[method].label,
                        'forecast': {k: v for k, v in final.items() if k != 'model'}}),
                      ('backtest_results.json', bt)):
        with io.open(os.path.join(d, name), 'w', encoding='utf-8') as fh:
            json.dump(obj, fh, default=float)
    mae = bt['results'][method]['metrics']['mae']
    f.conn.execute(
        "INSERT INTO forecast_versions (track, crop, version_label, archive_dir, "
        "champion_method, primary_metric_value, mae, approval_status, active, "
        "activation_status, validation_status, run_status, created_at, "
        "dataset_fingerprint) VALUES (?,?,?,?,?,0.8,?,'approved',1,'active',"
        "'passed','backtested','2026-09-30 10:00:00','FP')",
        (track, fops.track_crop(track), label, rel, method, mae))
    f.conn.commit()
    return final, bt


class TestDatasetPage:
    def test_card_shows_floor_and_seasons(self, admin_client, fdb, series_good):
        final, bt = _live_version(fdb, series_good)
        html = admin_client.get('/admin/datasets').get_data(as_text=True)
        assert html.count('id="forecastQualityCard"') == 1
        card = html.split('id="forecastQualityCard"')[1].split('id="forecastVersionsCard"')[0]
        row = card.split('data-fq-crop="forecast_mango"')[1].split('</tr>')[0]
        floor = fq.lowest_possible_mae(final['hist_dates'], final['hist_values'])
        assert '%.1f' % floor in row
        assert '%.1f' % bt['results']['monthly_average']['metrics']['mae'] in row
        assert 'Monthly Average (recent 5 years)' in row
        first = F.season_totals(pd.DatetimeIndex(final['dates']), final['point_raw'],
                                final['lo80_raw'], final['hi80'])[0]
        assert '%.0f' % first['point'] in row and 'range held in' in row
        assert 'Poisson' in card

    def test_older_version_says_season_score_comes_later(self, admin_client, fdb,
                                                         series_good):
        _live_version(fdb, series_good, seasons=False)
        html = admin_client.get('/admin/datasets/forecasts-panel').get_data(as_text=True)
        assert 'Scored on the next forecast run' in html

    def test_no_live_forecast_no_card(self, admin_client, fdb):
        html = admin_client.get('/admin/datasets').get_data(as_text=True)
        assert 'id="forecastQualityCard"' not in html
        assert 'id="forecastStatusCard"' in html

    def test_a_failure_never_breaks_the_page(self, admin_client, fdb, series_good,
                                             monkeypatch):
        _live_version(fdb, series_good)

        def boom(*a, **k):
            raise RuntimeError('nope')
        monkeypatch.setattr(fq, 'for_version', boom)
        r = admin_client.get('/admin/datasets')
        html = r.get_data(as_text=True)
        assert r.status_code == 200 and 'id="forecastQualityCard"' not in html
        assert 'forecast_mango_vTEST' in html


class TestOutlookReport:
    def _fc(self, s, backtest=True):
        final = F.final_fit(s, 'monthly_average', horizon=60)
        fc = {k: v for k, v in final.items() if k != 'model'}
        fc.update(method_label='Monthly Average (recent 5 years)', version_label='v')
        fc['_backtest'] = (F.run_backtest(s, F.design_backtest(len(s)),
                                          candidate_keys=['monthly_average'])
                           if backtest else {})
        return fc

    def test_year_report_lists_both_seasons_with_the_tested_error(self, series_good,
                                                                 monkeypatch):
        from app import outlook_report as orp
        fc = self._fc(series_good)                       # forecast runs 2024-2028
        monkeypatch.setattr(orp, '_active_forecast', lambda crop: fc)
        out = orp._forecast('Mango', 2025, None, 'en')
        lines = out['seasons']['lines']
        assert len(lines) == 2
        assert lines[0].startswith('Dry season months (January–May and December): about ')
        assert lines[1].startswith('Wet season (June–November): about ')
        assert 'Tested on' in out['seasons']['tested']
        fil = orp._forecast('Mango', 2025, None, 'fil')
        assert fil['seasons']['lines'][1].startswith('Tag-ulan (Hunyo–Nobyembre): mga ')

    def test_no_backtest_scores_no_tested_line(self, series_good, monkeypatch):
        from app import outlook_report as orp
        fc = self._fc(series_good, backtest=False)
        monkeypatch.setattr(orp, '_active_forecast', lambda crop: fc)
        out = orp._forecast('Mango', 2025, None, 'en')
        assert out['seasons']['lines'] and out['seasons']['tested'] is None

    def test_month_report_and_years_outside_have_no_seasons(self, series_good,
                                                            monkeypatch):
        from app import outlook_report as orp
        fc = self._fc(series_good)
        monkeypatch.setattr(orp, '_active_forecast', lambda crop: fc)
        assert 'seasons' not in orp._forecast('Mango', 2025, 7, 'en')
        assert not orp._forecast('Mango', 2031, None, 'en').get('seasons')

    def test_pdf_carries_the_season_lines(self, series_good, monkeypatch):
        pypdf = pytest.importorskip('pypdf')
        from app import outlook_pdf, outlook_report as orp
        fc = self._fc(series_good)
        monkeypatch.setattr(orp, '_active_forecast', lambda crop: fc)
        report = orp.build('year', 2025, lang='en', generated_by='t')
        data = outlook_pdf.render(report)
        text = ' '.join(' '.join(p.extract_text() for p in
                                 pypdf.PdfReader(io.BytesIO(data)).pages).split())
        assert 'Wet season (June–November): about' in text
        assert 'Tested on' in text
