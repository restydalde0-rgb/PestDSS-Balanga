"""Exploratory forecast horizon on Trends & Forecast.

The exploratory (filter-driven, unapproved) projection is a SEPARATE analysis
from the administrator-approved forecast package. These tests pin that
separation down as a contract:

  * a selected horizon of N months produces exactly N projected points, in both
    the Trend Direction (Linear Regression) and the Seasonal Projection (SARIMA)
    module, and in the monthly table and the yearly summary cards that are
    rendered from them;
  * the default is 12 months — a request that names no horizon must never fall
    back to the 60-month research view;
  * the approved package is byte-identical whatever the exploratory horizon is,
    and its own horizon is never copied into the exploratory analysis;
  * the crop and pest filters keep working at every horizon.

Runs against the temporary database and the sandbox artifact directory from
tests/conftest.py. Nothing is retrained and no version is created or modified.
"""
import pytest

from src import analytics
# The approved-package assertions need an ACTIVE approved version per crop. The
# fixture that builds one through the real lifecycle already exists; it is
# memoised and reuses whatever the scope-separation module already activated in
# the shared temporary database, so importing it costs nothing extra.
from tests.test_analytics_scope import active_all  # noqa: F401

# Their own frozen Rice table, never the live one: the forecast subprocess
# reads its input from disk, and production data must not decide whether
# these tests pass. See conftest.sandboxed_rice_table.
pytestmark = pytest.mark.usefixtures('sandboxed_rice_table')

API = '/api/analytics/crop-modules'
HORIZONS = (12, 24, 36, 60)
CROPS = ('Rice', 'Mango', 'Eggplant')


def _forecast(client, **params):
    qs = '&'.join(f'{k}={v}' for k, v in params.items())
    payload = client.get(f'{API}?{qs}').get_json()
    assert payload['status'] == 'success'
    return payload


# ── The horizon governs the number of projected points ───────────────────────

@pytest.mark.parametrize('horizon', HORIZONS)
def test_the_selected_horizon_produces_exactly_that_many_points(
        admin_client, horizon):
    """12 → 12 points, 24 → 24, 36 → 36, 60 → 60, in BOTH modules."""
    fc = _forecast(admin_client, crop='Rice', exp_horizon=horizon)['forecast']
    assert fc['meta']['horizon_months'] == horizon
    assert fc['meta']['fcast_months'] == horizon

    for key in ('lr_forecast', 'sarima_forecast'):
        module = fc[key]
        assert module['available'] is True, f'{key} unavailable at {horizon}m'
        assert module['periods'] == horizon
        # fcast_values feeds the chart, fcast_labels the monthly table: both must
        # stop at the horizon, or the table would outrun the chart.
        assert len(module['fcast_values']) == horizon
        assert len(module['fcast_labels']) == horizon

    # SARIMA's interval bounds are drawn point-for-point against the projection.
    sa = fc['sarima_forecast']
    assert len(sa['lower']) == horizon
    assert len(sa['upper']) == horizon


@pytest.mark.parametrize('horizon', HORIZONS)
def test_the_yearly_summary_cards_match_the_selected_horizon(
        admin_client, horizon):
    """The annual roll-up covers the horizon window and nothing beyond it."""
    fc = _forecast(admin_client, crop='Rice', exp_horizon=horizon)['forecast']
    start_year = fc['meta']['fcast_start_year']
    end_year = fc['meta']['fcast_end_year']

    for key in ('lr_forecast', 'sarima_forecast'):
        annual = fc[key]['fcast_annual']
        years = [a['year'] for a in annual]
        assert years == sorted(years)
        assert years[0] == start_year
        assert years[-1] == end_year
        # Every projected month is accounted for by exactly one year card.
        assert sum(1 for _ in annual) == len(set(years))


def test_twelve_months_stops_at_december_of_the_first_forecast_year(admin_client):
    """The operational default is one clean calendar year, not a partial run."""
    fc = _forecast(admin_client, crop='Rice', exp_horizon=12)['forecast']
    meta = fc['meta']
    assert meta['fcast_months'] == 12
    assert meta['fcast_end'].startswith('Dec')
    assert meta['fcast_start_year'] == meta['fcast_end_year']
    # One yearly summary card, because the window is one calendar year.
    for key in ('lr_forecast', 'sarima_forecast'):
        assert len(fc[key]['fcast_annual']) == 1
        assert fc[key]['fcast_labels'][-1] == meta['fcast_end']


# ── The default is 12, never the research horizon ────────────────────────────

def test_the_default_horizon_is_twelve_months(admin_client):
    """No horizon named → the operational view, never the 60-month one."""
    fc = _forecast(admin_client, crop='Rice')['forecast']
    assert fc['meta']['horizon_months'] == 12
    assert fc['lr_forecast']['periods'] == 12
    assert fc['sarima_forecast']['periods'] == 12


@pytest.mark.parametrize('bad', ['', '0', '18', '120', 'sixty', '-12', '60.5'])
def test_an_unusable_horizon_falls_back_to_twelve_not_to_sixty(admin_client, bad):
    fc = _forecast(admin_client, crop='Rice', exp_horizon=bad)['forecast']
    assert fc['meta']['horizon_months'] == 12
    assert fc['lr_forecast']['periods'] == 12


def test_the_horizon_helper_rejects_everything_outside_the_allowed_set():
    assert analytics.EXPLORATORY_HORIZONS == HORIZONS
    assert analytics.DEFAULT_EXPLORATORY_HORIZON == 12
    for value in HORIZONS:
        assert analytics.clean_exploratory_horizon(value) == value
        assert analytics.clean_exploratory_horizon(str(value)) == value
    for value in (None, '', 0, 18, 61, -1, 'abc', 12.5, [], {}):
        assert analytics.clean_exploratory_horizon(value) == 12


# ── The approved package is a separate analysis ──────────────────────────────

def test_the_exploratory_horizon_never_changes_the_approved_forecast(
        admin_client, active_all):
    """Requirement: the two are separate analyses with separate provenance."""
    baseline = _forecast(admin_client, crop='Rice', exp_horizon=12)['package']
    assert baseline is not None
    for horizon in HORIZONS:
        pkg = _forecast(admin_client, crop='Rice', exp_horizon=horizon)['package']
        assert pkg == baseline, (
            f'the approved package changed when the exploratory horizon '
            f'became {horizon} months')


def test_the_approved_horizon_is_not_copied_into_the_exploratory_projection(
        admin_client, active_all):
    """Selecting a 60-month approved view must leave the exploratory view at 12."""
    payload = _forecast(admin_client, crop='Rice', horizon=60)
    assert payload['forecast']['meta']['horizon_months'] == 12
    assert payload['forecast']['lr_forecast']['periods'] == 12


def test_the_exploratory_horizon_is_not_copied_into_the_approved_package(
        admin_client, active_all):
    """And the reverse: a 60-month exploratory view must not restate the package."""
    plain = _forecast(admin_client, crop='Rice')['package']
    wide = _forecast(admin_client, crop='Rice', exp_horizon=60)['package']
    assert wide['view_horizon'] == plain['view_horizon']
    assert wide['point'] == plain['point']


# ── Filters keep working at every horizon ───────────────────────────────────

@pytest.mark.parametrize('crop', CROPS)
@pytest.mark.parametrize('horizon', HORIZONS)
def test_the_crop_filter_still_works_at_every_horizon(admin_client, crop, horizon):
    fc = _forecast(admin_client, crop=crop, exp_horizon=horizon)['forecast']
    assert fc['meta']['crop'] == crop
    assert fc['scope']['effective_filters']['crop'] == crop
    assert fc['lr_forecast']['periods'] == horizon


@pytest.mark.parametrize('horizon', HORIZONS)
def test_the_pest_filter_still_works_at_every_horizon(admin_client, horizon):
    fc = _forecast(admin_client, crop='Rice', pest='Brown%20Planthopper',
                   exp_horizon=horizon)['forecast']
    requested = {r['label']: r['value'] for r in fc['scope']['requested']}
    assert requested['Pest'] == 'Brown Planthopper'
    if fc['lr_forecast']['available']:
        assert fc['lr_forecast']['periods'] == horizon


@pytest.mark.parametrize('horizon', HORIZONS)
def test_the_consent_gate_is_unaffected_by_the_horizon(admin_client, horizon):
    """A thin scope is still gated, and still broadens only on confirmation."""
    gated = _forecast(admin_client, crop='Eggplant', pest='Aphids',
                      exp_horizon=horizon)['forecast']
    assert gated['scope']['badge'] == 'needs_confirmation'
    assert gated['lr_forecast']['available'] is False

    confirmed = _forecast(admin_client, crop='Eggplant', pest='Aphids',
                          confirm_broaden=1, exp_horizon=horizon)['forecast']
    assert confirmed['lr_forecast']['available'] is True
    assert confirmed['lr_forecast']['periods'] == horizon


def test_all_crops_reports_the_horizon_without_computing_a_projection(admin_client):
    payload = _forecast(admin_client, crop='All', exp_horizon=60)
    assert payload['scope_mode'] == 'all_crops'
    assert payload['exploratory_horizon'] == 60
    assert 'lr_forecast' not in payload['forecast']


# ── The page states the separation and the caution in words ──────────────────

def test_the_page_offers_the_four_horizons_with_the_twelve_month_default(
        admin_client):
    html = admin_client.get('/analytics').get_data(as_text=True)
    assert 'id="exp-horizon"' in html
    assert 'Exploratory Forecast Horizon' in html
    for label in ('12 months — Operational', '24 months — Extended',
                  '36 months — Advanced', '60 months — Research demonstration'):
        assert label in html, f'horizon option missing: {label}'
    # 12 months is pre-selected in the markup as well as re-asserted by the JS.
    assert '<option value="12" selected>' in html
    # A restored browser value must not survive a reload.
    assert 'autocomplete="off"' in html


def test_the_page_explains_the_separation_and_the_uncertainty(admin_client):
    html = admin_client.get('/analytics').get_data(as_text=True)
    assert ('This horizon applies only to the exploratory filtered projection. The'
            in html)
    assert ('administrator-approved forecast above uses its own versioned forecast'
            in html)
    assert ('Longer projections carry greater' in html
            and 'uncertainty. The 60-month view is intended for research demonstration'
            in html)
    # Both sections stay explicitly labelled.
    assert 'Administrator-approved crop-level projection' in html
    assert 'Exploratory filtered projection — not an approved forecast version.' in html


def test_the_selector_lives_inside_the_exploratory_section_only(admin_client):
    """One horizon control per section; the approved one keeps its own."""
    html = admin_client.get('/analytics').get_data(as_text=True)
    assert html.count('id="exp-horizon"') == 1
    assert html.count('id="fcpkg-horizon"') == 1
    # The exploratory control sits after the exploratory heading, so it can never
    # be read as belonging to the approved package above it.
    assert html.index('id="t-exploratory"') < html.index('id="exp-horizon"')
    assert html.index('id="fcpkg-horizon"') < html.index('id="t-exploratory"')


# ---------------------------------------------------------------------------
# Approved panel: escalating 60-month caveat
#
# This caveat was silently lost once already — a copy pass replaced the
# dynamic #fcpkg-uncertainty line under the fan chart with a single static
# sentence, which left the 60-month research view reading exactly like the
# 12-month operational one. These tests pin both halves: the markup exists in
# the approved panel, and the JS gates it on the server's own view_horizon
# rather than on the selector's string value.
# ---------------------------------------------------------------------------

def test_the_approved_panel_carries_the_sixty_month_caveat(admin_client):
    html = admin_client.get('/analytics').get_data(as_text=True)
    assert 'id="fcpkg-horizon-caution"' in html
    for fragment in (
            'This 60-month view is a research',
            'demonstration only. The projection stays flat this far out because the model',
            'regresses toward the long-run average, not because five-year forecasting is',
            'reliable. Use the 12-month view for anything you plan against.'):
        assert fragment in html, f'caveat wording drifted: {fragment}'
    # Hidden by default: 12 months must show nothing extra.
    caution = html[html.index('id="fcpkg-horizon-caution"') - 200:
                   html.index('id="fcpkg-horizon-caution"')]
    assert 'd-none' in caution
    # It is an ADDITION to the static sentence, which stays at every horizon.
    assert 'The shaded areas show the range the true figure is likely to fall in.' in html


def test_the_caveat_lives_in_the_approved_panel_not_the_exploratory_one(admin_client):
    html = admin_client.get('/analytics').get_data(as_text=True)
    assert html.count('id="fcpkg-horizon-caution"') == 1
    # Above the exploratory section, and below the approved horizon selector.
    assert html.index('id="fcpkg-horizon"') < html.index('id="fcpkg-horizon-caution"')
    assert html.index('id="fcpkg-horizon-caution"') < html.index('id="t-exploratory"')


def test_the_caveat_is_gated_on_the_served_horizon_not_the_selector_string():
    """The approved selector emits 12 or 60 (24/36 when the package offers them).

    Its value is a STRING, so a `> 12` style test against it would also fire at
    "24"/"36" and a `=== 60` test would never fire at all. The gate therefore
    reads pkg.view_horizon — an int the server has already clamped.
    """
    js = open('static/js/analytics_dashboard.js', encoding='utf-8').read()
    assert "show('fcpkg-horizon-caution', fcHorizonShown >= 60);" in js
    assert ("var fcHorizonShown = Number(pkg.view_horizon || pkg.default_horizon || 12);"
            in js)
