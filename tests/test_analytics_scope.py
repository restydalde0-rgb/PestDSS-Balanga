"""Trends & Forecast scope separation and empty-state behaviour.

Covers the contract between the approved (versioned, backtested, crop-level)
Statistical Activity Projection and the exploratory, filter-driven projection:

  * "All Crops" never resolves to Rice, computes nothing crop-specific, and is
    answered with a per-crop comparison instead of a merged forecast.
  * A missing approved version produces an explicit empty state, never a blank
    chart.
  * An active version is served in full, per crop.
  * A pest filter keeps the crop-level approved version but labels it as such.
  * A thin pest scope is never broadened without an explicit confirmation.

Every test runs against the temporary database and the sandbox artifact
directory established in tests/conftest.py. No live prediction record, dataset,
model artifact or active version is read for writing or modified.
"""
import time

import pytest

from app import forecast_ops as ops

# Their own frozen Rice table, never the live one: the forecast subprocess
# reads its input from disk, and production data must not decide whether
# these tests pass. See conftest.sandboxed_rice_table.
pytestmark = pytest.mark.usefixtures('sandboxed_rice_table')

API = '/api/analytics/crop-modules'
CROPS = ('Rice', 'Mango', 'Eggplant')
TRACKS = {'Rice': 'forecast_rice', 'Mango': 'forecast_mango',
          'Eggplant': 'forecast_eggplant'}


# ── Helpers ──────────────────────────────────────────────────────────────────

def _wait_for_job(timeout=600):
    start = time.time()
    while ops.get_status()['running']:
        if time.time() - start > timeout:
            pytest.fail('forecast run did not finish within the timeout')
        time.sleep(0.3)
    return ops.get_status()['last_result']


def _assert_sandbox(sandbox_dir):
    """Refuse to run a lifecycle unless artifacts are redirected to the sandbox.

    conftest's autouse _sandbox_versions fixture monkeypatches VERSIONS_DIR, but a
    lifecycle run writes real files, so the redirect is verified here rather than
    assumed. Guards against a fixture-ordering regression silently dropping real
    artifacts into models/versions/.
    """
    import os
    live = os.path.abspath(os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        'models', 'versions'))
    current = os.path.abspath(ops.VERSIONS_DIR)
    assert current != live, (
        'REFUSING TO RUN: forecast artifacts would be written to the live '
        f'directory {live}')
    assert current == os.path.abspath(str(sandbox_dir)), (
        f'forecast artifacts are not redirected to the test sandbox: {current}')


def _activate(track, sandbox_dir):
    """Run the real lifecycle for one track: fit → backtest → approve → activate."""
    _assert_sandbox(sandbox_dir)
    ok, msg = ops.start_backtest(track, 'pytest')
    assert ok, msg
    result = _wait_for_job()
    assert result['status'] == 'Success', result['detail']
    version = ops.list_versions(track)[0]
    ok, msg = ops.approve(version['id'], 'pytest', note='scope tests')
    assert ok, msg
    ok, msg = ops.activate(version['id'], 'pytest')
    assert ok, msg
    return ops.active_version(track)


@pytest.fixture
def no_versions(app):
    """Temporarily leave every track without an ACTIVE version.

    Deactivates rather than deletes, so the expensive activated versions built by
    the active_all fixture survive and are restored on teardown. Touches only the
    temporary test database.
    """
    from app.db import get_db
    from app import forecast_active
    conn = get_db()
    saved = [r[0] for r in conn.execute(
        "SELECT id FROM forecast_versions WHERE active = 1")]
    conn.execute("UPDATE forecast_versions SET active = 0")
    conn.commit()
    conn.close()
    forecast_active.invalidate()
    yield
    conn = get_db()
    for vid in saved:
        conn.execute("UPDATE forecast_versions SET active = 1 WHERE id = ?", (vid,))
    conn.commit()
    conn.close()
    forecast_active.invalidate()


_ACTIVATED = {}


@pytest.fixture
def active_all(app, sandbox_dir):
    """One active approved version per crop, built by the real lifecycle.

    Function-scoped so the autouse sandbox redirect is guaranteed to be in place,
    but memoised: the three backtests run once per session and later tests reuse
    the already-active versions.
    """
    for crop, track in TRACKS.items():
        row = ops.active_version(track)
        if row is None:
            row = _activate(track, sandbox_dir)
        _ACTIVATED[crop] = row
    return dict(_ACTIVATED)


# ── 1-2. Main filters drive the exploratory projection ───────────────────────

def test_exploratory_projection_follows_the_main_filters(admin_client):
    """CASES 1-2: Trend Direction and Seasonal Projection follow crop + pest.

    The endpoint that feeds both is the ONLY source of the exploratory blocks, so
    a changed filter must change the scope it reports back.
    """
    base = admin_client.get(f'{API}?crop=Rice').get_json()['forecast']
    assert base['scope']['effective_filters']['crop'] == 'Rice'

    mango = admin_client.get(f'{API}?crop=Mango').get_json()['forecast']
    assert mango['scope']['effective_filters']['crop'] == 'Mango'
    assert mango['meta']['crop'] == 'Mango'

    # Both modules are produced from the same filtered series.
    for key in ('lr_forecast', 'sarima_forecast'):
        assert key in base and key in mango

    # A month filter is reported as dropped-with-a-reason, never applied silently.
    filtered = admin_client.get(f'{API}?crop=Rice&month=July').get_json()['forecast']
    labels = [d['filter'] for d in filtered['scope'].get('dropped', [])]
    assert 'Month' in labels


def test_no_duplicate_crop_controls_inside_the_projection_tabs(admin_client):
    """The tabs must not grow their own crop / outbreak selects.

    Duplicating them would let the exploratory output drift out of sync with the
    filter zone it claims to reflect, so the filter ids must appear exactly once.
    """
    html = admin_client.get('/analytics').get_data(as_text=True)
    for fid in ('id="f-crop"', 'id="f-otype"', 'id="f-pest"'):
        assert html.count(fid) == 1, f'{fid} is duplicated on the page'


# ── 6. All Crops: comparison, never a combined forecast ──────────────────────

def test_all_crops_does_not_resolve_to_rice(admin_client):
    """CASE 6 (core): "All Crops" must not silently become Rice."""
    payload = admin_client.get(f'{API}?crop=All').get_json()
    assert payload['crop'] == 'All'
    assert payload['scope_mode'] == 'all_crops'
    assert payload['forecast']['requires_crop'] is True
    assert payload['forecast']['available'] is False
    assert payload['risk_outlook']['requires_crop'] is True
    assert payload['risk_outlook']['available'] is False
    assert payload['package'] is None
    assert payload['package_state'] == 'requires_crop'
    # No crop-specific series or model output leaked into the response.
    assert 'lr_forecast' not in payload['forecast']
    assert 'sarima_forecast' not in payload['forecast']
    assert 'rows' not in payload['risk_outlook']


def test_omitting_the_crop_parameter_also_means_all_crops(admin_client):
    """A bare request must not default to a crop either."""
    payload = admin_client.get(API).get_json()
    assert payload['crop'] == 'All'
    assert payload['scope_mode'] == 'all_crops'


def test_an_unknown_crop_falls_back_to_all_not_to_rice(admin_client):
    payload = admin_client.get(f'{API}?crop=Banana').get_json()
    assert payload['crop'] == 'All'


def test_all_crops_returns_one_comparison_entry_per_crop(admin_client):
    """CASE 6: three cards, not one merged forecast."""
    cmp_ = admin_client.get(f'{API}?crop=All').get_json()['comparison']
    assert set(cmp_) == set(CROPS)
    for crop in CROPS:
        assert cmp_[crop]['crop'] == crop
        assert 'available' in cmp_[crop]
    # Nothing that could be read as a combined all-crop total.
    assert 'All' not in cmp_
    assert '_combined' not in cmp_


def test_comparison_card_reports_no_approved_forecast_when_inactive(
        admin_client, no_versions):
    cmp_ = admin_client.get(f'{API}?crop=All').get_json()['comparison']
    for crop in CROPS:
        assert cmp_[crop]['available'] is False
        assert cmp_[crop]['state'] == 'No approved forecast'


# ── 9. Empty approved-forecast state ─────────────────────────────────────────

def test_no_active_version_reports_an_explicit_empty_state(admin_client, no_versions):
    """CASE 9."""
    for crop in CROPS:
        payload = admin_client.get(f'{API}?crop={crop}').get_json()
        assert payload['package'] is None
        assert payload['package_state'] == 'none'
        assert payload['package_scope'] is None
        assert payload['forecast_source'] == 'live_exploratory'
        # The historical/exploratory analytics remain available.
        assert payload['forecast']['available'] is True


def test_the_empty_state_card_is_rendered_on_the_page(admin_client):
    html = admin_client.get('/analytics').get_data(as_text=True)
    assert 'No Approved Forecast Available' in html
    assert ('Historical analytics are available, but an administrator has not yet '
            'activated' in html)
    assert 'View Exploratory Projection' in html


# ── 3-5, 10. Active approved forecast, per crop ──────────────────────────────

@pytest.mark.parametrize('crop', CROPS)
def test_each_crop_loads_its_own_active_forecast(admin_client, active_all, crop):
    """CASES 3, 4, 5: Rice/Mango/Eggplant each load THEIR version, not another's."""
    payload = admin_client.get(f'{API}?crop={crop}').get_json()
    pkg = payload['package']
    assert pkg is not None, f'no package served for {crop}'
    assert payload['package_state'] == 'active'
    assert pkg['crop'] == crop
    assert pkg['track'] == TRACKS[crop]
    assert pkg['version_label'] == active_all[crop]['version_label']
    assert pkg['version_label'].startswith(TRACKS[crop])


@pytest.mark.parametrize('crop', CROPS)
def test_the_active_forecast_is_complete(admin_client, active_all, crop):
    """CASE 10: every field the Active Approved state must display is present."""
    pkg = admin_client.get(f'{API}?crop={crop}').get_json()['package']
    for key in ('crop', 'scope', 'method', 'version_label', 'dataset_status',
                'backtest_folds', 'primary_metric', 'primary_metric_value',
                'mae', 'rmse', 'smape', 'mase', 'coverage80', 'coverage95',
                'horizon', 'view_horizon', 'historical_backtesting',
                'field_validation', 'validation_status', 'readiness_summary',
                'hist_labels', 'hist_values', 'labels', 'point',
                'lo80', 'hi80', 'lo95', 'hi95', 'annual_view',
                'scouting_calendar', 'limitations'):
        assert key in pkg, f'{crop}: missing approved-forecast field {key}'

    assert pkg['method']
    assert pkg['mase'] is not None
    assert pkg['dataset_status'] in ('Current', 'Stale')
    assert pkg['historical_backtesting'] == 'Completed'
    assert pkg['field_validation'] == 'Not yet available'

    rs = pkg['readiness_summary']
    for key in ('crop', 'scope', 'coverage', 'n_months', 'n_active_months',
                'records_used', 'field_validation'):
        assert key in rs, f'{crop}: missing readiness field {key}'

    # Point forecast and both intervals are populated and correctly nested.
    n = len(pkg['point'])
    assert n > 0
    for key in ('lo80', 'hi80', 'lo95', 'hi95', 'labels'):
        assert len(pkg[key]) == n
    for i in range(n):
        assert pkg['lo95'][i] <= pkg['lo80'][i] <= pkg['point'][i]
        assert pkg['point'][i] <= pkg['hi80'][i] <= pkg['hi95'][i]

    assert pkg['annual_view'], f'{crop}: annual summary is empty'
    assert pkg['scouting_calendar'], f'{crop}: scouting calendar is empty'


def test_comparison_cards_report_the_active_versions(admin_client, active_all):
    cmp_ = admin_client.get(f'{API}?crop=All').get_json()['comparison']
    for crop in CROPS:
        card = cmp_[crop]
        assert card['available'] is True
        assert card['method']
        assert card['version_label'] == active_all[crop]['version_label']
        assert card['projected_total'] is not None
        assert card['peak_month']
        assert card['dataset_status'] in ('Current', 'Stale')
        assert (card['primary_metric_value'] is not None
                or card['mase'] is not None)
    # Still three separate cards — no merged figure is produced.
    totals = [cmp_[c]['projected_total'] for c in CROPS]
    assert len(totals) == 3


# ── 7. Pest-specific: approved crop-level + exploratory pest-specific ────────

def test_a_pest_filter_keeps_the_crop_level_version_and_labels_it(
        admin_client, active_all):
    """CASE 7: the two scopes are presented separately, never conflated."""
    payload = admin_client.get(
        f'{API}?crop=Rice&pest=Brown%20Planthopper').get_json()

    # Approved side: still served, explicitly crop-level.
    pkg = payload['package']
    assert pkg is not None
    assert payload['pest_filter_active'] is True
    assert payload['package_scope'] == 'crop_level'
    label = payload['package_scope_label']
    assert label == ('Approved crop-level forecast — all recorded Rice pests '
                     'and diseases')
    assert 'Brown Planthopper' not in label

    # Exploratory side: the pest-specific scope, in its own block.
    requested = {r['label']: r['value'] for r in payload['forecast']['scope']['requested']}
    assert requested['Pest'] == 'Brown Planthopper'

    # The approved package is crop-level and carries no pest-specific claim.
    assert 'Brown Planthopper' not in str(pkg.get('scope'))


def test_the_approved_package_is_identical_with_and_without_a_pest_filter(
        admin_client, active_all):
    """The crop-level version must not change when a pest is selected.

    If it did, it would in effect be presenting itself as pest-specific.
    """
    plain = admin_client.get(f'{API}?crop=Rice').get_json()['package']
    filtered = admin_client.get(
        f'{API}?crop=Rice&pest=Stem%20Borer').get_json()['package']
    assert plain['version_label'] == filtered['version_label']
    assert plain['point'] == filtered['point']
    assert plain['mase'] == filtered['mase']


# ── 8. Insufficient pest history never broadens silently ─────────────────────

@pytest.mark.parametrize('pest', ['Brown Planthopper', 'Bacterial Leaf Blight',
                                  'Rice Tungro', 'Leaf Folder'])
def test_a_thin_pest_scope_is_never_broadened_silently(admin_client, pest):
    """CASE 8: the exploratory scope is only widened after an explicit click."""
    forecast = admin_client.get(
        f'{API}?crop=Rice&pest={pest.replace(" ", "%20")}').get_json()['forecast']
    sc = forecast['scope']
    assert sc['badge'] in ('original', 'expanded', 'insufficient',
                           'needs_confirmation')
    if sc['badge'] == 'needs_confirmation':
        # Nothing is produced, and the widened basis is only offered.
        assert forecast['lr_forecast']['available'] is False
        assert forecast['lr_forecast']['needs_confirmation'] is True
        assert forecast['sarima_forecast']['needs_confirmation'] is True
        assert sc['broaden_to']
        # The requested pest is still what was asked for.
        requested = {r['label']: r['value'] for r in sc['requested']}
        assert requested['Pest'] == pest
    elif sc['badge'] == 'expanded':
        # Auto-broadening is allowed only for filters that cannot apply to a
        # monthly series (Month / Year / Barangay), and each is disclosed.
        for dropped in sc.get('dropped', []):
            assert dropped['filter'] in ('Month', 'Year', 'Barangay')
            assert dropped['reason']


def test_the_consent_gate_actually_fires_and_then_broadens(admin_client):
    """CASE 8 end-to-end on a scope that is genuinely too thin.

    Eggplant + Aphids has 122 monthly periods but only 9 active months, below the
    12-active-month minimum, so it is the real trigger for the gate rather than a
    hypothetical one.
    """
    url = f'{API}?crop=Eggplant&pest=Aphids'
    gated = admin_client.get(url).get_json()['forecast']
    assert gated['scope']['badge'] == 'needs_confirmation'
    assert gated['lr_forecast']['available'] is False
    assert gated['sarima_forecast']['available'] is False
    assert gated['scope']['broaden_to']

    confirmed = admin_client.get(url + '&confirm_broaden=1').get_json()['forecast']
    assert confirmed['scope']['badge'] != 'needs_confirmation'
    assert confirmed['scope']['effective_filters']['pest'] == 'All'
    assert confirmed['lr_forecast']['available'] is True


def test_the_gate_does_not_suppress_the_approved_crop_level_version(
        admin_client, active_all):
    """A gated exploratory scope must not blank the approved section too.

    The approved version is crop-level and unaffected by the pest filter, so it
    stays visible while the exploratory projection waits for consent.
    """
    payload = admin_client.get(f'{API}?crop=Eggplant&pest=Aphids').get_json()
    assert payload['forecast']['scope']['badge'] == 'needs_confirmation'
    assert payload['package'] is not None
    assert payload['package_scope'] == 'crop_level'
    assert ('all recorded Eggplant pests and diseases'
            in payload['package_scope_label'])


# ── 11-12. RBAC on Manage Forecast Model ─────────────────────────────────────

def test_staff_cannot_reach_forecast_model_management(staff_client):
    """CASE 11. The forecast controls now live on Dataset Management, which
    staff cannot open; the old page address is refused to them too."""
    assert staff_client.get('/admin/forecast').status_code == 403
    assert staff_client.get('/admin/datasets').status_code == 403


def test_staff_never_receive_the_manage_forecast_markup(staff_client):
    """CASE 11: including inside the new empty-state card."""
    html = staff_client.get('/analytics').get_data(as_text=True)
    assert staff_client.get('/analytics').status_code == 200
    assert 'Manage Forecasts' not in html
    assert '/admin/datasets#forecasts' not in html
    # The alternative action is still offered.
    assert 'View Exploratory Projection' in html


def test_administrators_can_reach_forecast_model_management(admin_client):
    """CASE 12. Forecast management is the Forecasts section of Dataset
    Management now (the page was folded in); the old address lands there."""
    assert admin_client.get('/admin/forecast').status_code in (301, 302, 303)
    page = admin_client.get('/admin/datasets').get_data(as_text=True)
    assert 'id="forecasts"' in page
    html = admin_client.get('/analytics').get_data(as_text=True)
    assert 'Manage Forecasts' in html


# ── 13. Existing functionality intact ───────────────────────────────────────

def test_section_titles_and_wording(admin_client):
    html = admin_client.get('/analytics').get_data(as_text=True)
    assert 'Statistical Activity Projection' in html
    assert ('Administrator-approved crop-level projection based on a versioned and'
            in html)
    assert 'Exploratory Filtered Projection' in html
    assert ('On-demand Trend Direction and Seasonal Projection generated from the'
            in html)
    assert 'What is being projected?' in html
    assert ('This section estimates how many pest or disease observation records may'
            in html)
    assert ('Historical backtesting evaluates previous dataset periods. Field '
            'validation' in html)
    assert 'Approved Crop Forecast Comparison' in html
    assert 'Select a crop to view this analysis.' in html
    # The superseded near-duplicate disclaimer is gone.
    assert 'How to read the seasonal outlook below' not in html


def test_jump_navigation_targets_exist(admin_client):
    html = admin_client.get('/analytics').get_data(as_text=True)
    for label, anchor in (('Records', 't-records'),
                          ('Historical Patterns', 't-patterns'),
                          ('ML Outlook', 't-ml'),
                          ('Approved Projection', 't-projection'),
                          ('Exploratory Projection', 't-exploratory'),
                          ('Notes', 'methodNotes')):
        assert f'href="#{anchor}"' in html, f'jump link missing: {label}'
        assert f'id="{anchor}"' in html, f'jump target missing: {anchor}'


def test_existing_page_features_are_still_present(admin_client):
    """CASE 13: charts, ML Outlook, exports and filters. (The GIS map moved to
    the Farm Map page -- see test_trends_page_points_to_the_farm_map.)"""
    html = admin_client.get('/analytics').get_data(as_text=True)
    for element in ('id="dynPestChart"', 'id="dynMonthlyChart"',
                    'id="dynYearlyChart"', 'id="dynWetDryChart"',
                    'id="dynHeatmap"', 'id="ml-body"',
                    'id="riskChart"', 'id="lrChart"', 'id="sarimaChart"',
                    'id="btn-export-csv"', 'id="btn-export-xls"',
                    'id="btn-apply"', 'id="btn-reset"',
                    'id="fcpkgChart"', 'id="fcpkg-table-body"',
                    'id="fcpkg-scouting"', 'id="fcpkg-readiness"'):
        assert element in html, f'page element lost: {element}'


@pytest.mark.parametrize('path', [
    f'{API}?crop=All',
    f'{API}?crop=Rice',
    f'{API}?crop=Mango',
    f'{API}?crop=Eggplant',
    f'{API}?crop=Rice&pest=Brown%20Planthopper',
    f'{API}?crop=Rice&pest=Brown%20Planthopper&confirm_broaden=1',
    f'{API}?crop=Rice&month=July&year=2022&barangay=Central',
    f'{API}?crop=Rice&horizon=24',
])
def test_every_scope_combination_responds(admin_client, path):
    resp = admin_client.get(path)
    assert resp.status_code == 200
    assert resp.is_json
    assert resp.get_json()['status'] == 'success'


def test_staff_can_still_read_the_analytics_api(staff_client):
    for path in (f'{API}?crop=All', f'{API}?crop=Rice'):
        resp = staff_client.get(path)
        assert resp.status_code == 200
        assert resp.get_json()['status'] == 'success'


def test_trends_page_points_to_the_farm_map(admin_client):
    """The barangay map left Trends & Forecast for the Farm Map (parcels, flood
    zones). Its filter, data and Leaflet went with it; a link stays."""
    html = admin_client.get('/analytics').get_data(as_text=True)
    for gone in ('id="gisMap"', 'id="bgyPanel"', 'id="f-barangay"', 'id="floodNote"',
                 'barangay-history-data', 'leaflet.js', 'flood5Url'):
        assert gone not in html, gone
    assert 'href="/farm-map"' in html
