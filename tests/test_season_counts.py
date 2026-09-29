"""Count per season, Wet (Jun-Nov) vs Dry (Dec-May) -- app/season_counts.py,
the Dashboard's "Predictions by Season" card and Crop Intelligence's table.

Predictions used here carry 2031 dates and every query is limited to 2031, so
other tests' predictions can't change the counts; they are deleted afterwards.
"""
import pytest

from app import season_counts as sc

YEAR = '2031'
FROM, TO = '2031-01-01', '2031-12-31'


@pytest.fixture
def predictions(app):
    from app.db import get_db
    rows = [  # (barangay, crop, month, pest, severity)
        ('Tuyo', 'Rice', 7, 'Rice Blast', 'High'),
        ('Tuyo', 'Rice', 8, 'Rice Blast', 'Moderate'),
        ('Tuyo', 'Rice', 11, 'Stem Borer', 'High'),       # November is still Wet
        ('Tuyo', 'Rice', 12, 'Leaf Folder', 'Low'),       # December is Dry
        ('Tuyo', 'Rice', 5, 'Leaf Folder', 'Low'),        # May is Dry
        ('Tanato', 'Mango', 1, 'Anthracnose', 'High'),
    ]
    conn = get_db()
    for r in rows:
        conn.execute("INSERT INTO predictions (created_at, barangay, crop_type, month, "
                     "predicted_pest, severity) VALUES ('2031-06-06 10:00:00',?,?,?,?,?)", r)
    conn.commit()
    conn.close()
    try:
        yield rows
    finally:
        conn = get_db()
        conn.execute("DELETE FROM predictions WHERE strftime('%Y', created_at) = ?", (YEAR,))
        conn.commit()
        conn.close()


class TestSeasonRule:
    def test_matches_the_app(self):
        from app.routes import _season_of_month
        for m in range(1, 13):
            assert sc._season(m) == _season_of_month(m)


class TestPredictions:
    def test_split_under_filters(self, app, predictions):
        with app.app_context():
            out = sc.predictions('Tuyo', 'Rice', FROM, TO)
        assert out['total'] == 5
        wet, dry = out['Wet'], out['Dry']
        assert wet['count'] == 3 and dry['count'] == 2
        assert wet['High'] == 2 and wet['Moderate'] == 1 and wet['Low'] == 0
        assert dry['Low'] == 2
        assert wet['top_pest'] == 'Rice Blast' and dry['top_pest'] == 'Leaf Folder'
        assert wet['share'] == 60 and dry['share'] == 40

    def test_all_crops_all_barangays(self, app, predictions):
        with app.app_context():
            out = sc.predictions('All', 'All', FROM, TO)
        assert out['total'] == 6 and out['Dry']['count'] == 3    # + the January mango

    def test_nothing_matches(self, app, predictions):
        with app.app_context():
            out = sc.predictions('Poblacion', 'Rice', FROM, TO)
        assert out['total'] == 0
        assert out['Wet'] == {'count': 0, 'High': 0, 'Moderate': 0, 'Low': 0,
                              'share': 0, 'top_pest': None}


class TestCrops:
    def test_three_sources_per_crop(self):
        rows = {r['crop']: r for r in sc.crops()}
        assert set(rows) == {'Rice', 'Mango', 'Eggplant'}
        rice = rows['Rice']
        # Every official Rice record is a wet-season (WS-yyyy) record.
        assert rice['official']['Dry']['records'] == 0
        assert rice['official']['Wet']['records'] == 10
        assert rice['official']['Wet']['area_ha'] == 287.0

    def test_observations_cover_the_whole_table(self):
        import pandas as pd
        from app import datasets as ds
        for row in sc.crops():
            obs = row['observations']
            if obs is None:
                continue
            n = len(pd.read_csv(ds.DATASETS[row['crop'].lower()]['path'], usecols=['Month']).dropna())
            assert obs['Wet'] + obs['Dry'] == n

    def test_farm_cycles_match_the_cropping_calendar(self):
        from app import farm_parcels as fp
        if not fp.available():
            pytest.skip('parcel layer not installed')
        for row in sc.crops():
            cal = fp.calendar(row['crop'])['seasons']
            assert row['farm_cycles']['Wet']['cycles'] == cal['Wet']['cycles']

    def test_removed_dataset_is_absent_not_zero(self, tmp_path, monkeypatch):
        from app import datasets as ds
        monkeypatch.setitem(ds.DATASETS['mango'], 'path', str(tmp_path / 'gone.csv'))
        mango = next(r for r in sc.crops() if r['crop'] == 'Mango')
        assert mango['observations'] is None
        assert mango['official'] is not None                     # other sources stay


class TestPages:
    def test_dashboard_card(self, staff_client, predictions):
        html = staff_client.get('/dashboard?barangay=Tuyo&crop=Rice&date_from=%s&date_to=%s'
                                % (FROM, TO)).get_data(as_text=True)
        assert 'id="dashSeasons"' in html
        card = html.split('id="dashSeasons"')[1].split('OFFICIAL OUTBREAK INTELLIGENCE')[0]
        wet = card.split('data-season="Wet"')[1].split('data-season="Dry"')[0]
        assert '>3<' in wet and '60%' in wet and 'Rice Blast' in wet

    def test_dashboard_survives_a_failure(self, staff_client, monkeypatch):
        def boom(*a, **k):
            raise RuntimeError('nope')
        monkeypatch.setattr(sc, 'predictions', boom)
        r = staff_client.get('/dashboard')
        assert r.status_code == 200 and 'id="dashSeasons"' not in r.get_data(as_text=True)

    def test_crop_intelligence_table(self, staff_client):
        html = staff_client.get('/crop-intelligence').get_data(as_text=True)
        assert 'id="ciSeasons"' in html
        table = html.split('id="ciSeasons"')[1].split('SECTION 02')[0]
        for crop in ('Rice', 'Mango', 'Eggplant'):
            assert 'data-crop="%s"' % crop in table
