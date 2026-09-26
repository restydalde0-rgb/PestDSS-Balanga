"""RBAC, CSRF and cross-page regression checks.

Covers required cases 15, 16, 20, plus the project-wide CSRF rollout.
"""
import pytest

# Forecast Model Management was folded into Dataset Management. What is left
# of its routes: the old page address (a redirect) and Restore, used by the
# forecast version history there. Everything else was removed with the page.
FORECAST_GET = [
    '/admin/forecast',
]

FORECAST_POST = [
    '/admin/forecast/version/1/restore',
]

#: Removed with the page: manual runs, the approval steps, the detailed
#: analysis data, exports and artifact downloads.
REMOVED_FORECAST_ROUTES = [
    ('get', '/admin/forecast/forecast_rice/data'),
    ('get', '/admin/forecast/status'),
    ('get', '/admin/forecast/forecast_rice/export/readiness'),
    ('get', '/admin/forecast/version/1/artifact/forecast_output.json'),
    ('post', '/admin/forecast/forecast_rice/validate'),
    ('post', '/admin/forecast/forecast_rice/run'),
    ('post', '/admin/forecast/version/1/approve'),
    ('post', '/admin/forecast/version/1/reject'),
    ('post', '/admin/forecast/version/1/activate'),
]

# Every state-changing endpoint that existed before this feature.
EXISTING_MUTATIONS = [
    # Inert: these posts are asserted to be REJECTED for a missing CSRF token,
    # so the request never reaches credential checking.
    ('/login', {'username': 'admin', 'password': 'not-checked-csrf-rejects-first'}),
    ('/predict', {'crop_type': 'Rice', 'barangay': 'Central', 'month': '7',
                  'temp': '28', 'tempmax': '32', 'tempmin': '24',
                  'humidity': '80', 'rainfall': '150', 'growth_stage': 'Heading'}),
    ('/admin/users/add', {'fullname': 'X', 'username': 'zz',
                          'password': 'pw123456', 'role': 'user'}),
    ('/admin/users/1/edit', {'fullname': 'X', 'username': 'admin', 'role': 'admin'}),
    ('/admin/users/1/reset-password', {'password': 'newpass123'}),
    ('/admin/users/2/toggle-status', {}),
    ('/admin/users/2/delete', {}),
    ('/admin/datasets/rice/rows/add', {'Year': '2024'}),
    ('/admin/datasets/rice/rows/1/edit', {'Year': '2024'}),
    ('/admin/datasets/rice/rows/1/delete', {}),
    ('/admin/datasets/rice/import', {}),
    ('/admin/backups/create', {}),
    ('/admin/backups/restore', {}),
    ('/admin/ml/run/eda', {}),
]

ALL_PAGES = [
    '/', '/analytics', '/predict', '/dashboard', '/history', '/crop-intelligence',
    '/admin/users', '/admin/datasets', '/admin/dataset-intelligence', '/admin/eda',
    # /admin/ml is gone: ML Management was folded into /admin/datasets, and the
    # old address redirects (tests/test_models_on_dataset_page.py).
    # /admin/forecast is gone too: folded into /admin/datasets (redirects).
    '/admin/data-preparation',
    '/admin/model-understanding', '/admin/prediction-intelligence',
    '/admin/research-validation', '/admin/system-excellence', '/admin/backups',
    '/admin/audit',
]


def _rejected(client, resp):
    """A CSRF rejection is a 400 (JSON callers) or a flash+redirect (forms)."""
    if resp.status_code == 400:
        return True
    if resp.status_code in (302, 303):
        body = client.get('/', follow_redirects=True).get_data(as_text=True)
        return 'Security check failed' in body
    return False


# ── 15. Agriculture Staff cannot access forecasting admin endpoints ──────────

@pytest.mark.parametrize('path', FORECAST_GET)
def test_staff_cannot_read_forecast_admin_endpoints(staff_client, path):
    """CASE 15."""
    assert staff_client.get(path).status_code == 403


@pytest.mark.parametrize('path', FORECAST_POST)
def test_staff_cannot_mutate_forecast_versions(staff_client, path):
    """CASE 15: refused even WITH a valid CSRF token — hiding buttons is not the
    control; the blueprint guard is."""
    resp = staff_client.post(path, data={'csrf_token': staff_client.csrf})
    assert resp.status_code == 403


def test_staff_status_endpoint_returns_json_not_html(staff_client):
    """The 1 Hz poller must never receive an HTML error page. (The forecast
    poller went with its page; the training console's poller remains.)"""
    resp = staff_client.get('/admin/ml/status')
    assert resp.status_code == 403
    assert resp.is_json
    assert resp.get_json()['status'] == 'error'


def test_staff_can_view_the_approved_forecast(staff_client):
    """Staff are read-only on forecasts, not blind to them."""
    assert staff_client.get('/analytics').status_code == 200
    resp = staff_client.get('/api/analytics/crop-modules?crop=Rice')
    assert resp.status_code == 200
    assert resp.get_json()['status'] == 'success'


def test_admin_only_link_is_not_rendered_for_staff(staff_client):
    html = staff_client.get('/analytics').get_data(as_text=True)
    assert 'Manage Forecasts' not in html


def test_admin_sees_the_manage_link(admin_client):
    html = admin_client.get('/analytics').get_data(as_text=True)
    assert 'Manage Forecasts' in html
    assert '/admin/datasets#forecasts' in html


# ── 16. Anonymous users are redirected or rejected consistently ──────────────

@pytest.mark.parametrize('path', FORECAST_GET)
def test_anonymous_is_redirected_from_forecast_pages(anon_client, path):
    """CASE 16."""
    resp = anon_client.get(path)
    assert resp.status_code == 302
    assert '/login' in resp.headers.get('Location', '')


def test_anonymous_polling_endpoint_gets_json_401(anon_client):
    """CASE 16: JSON for JSON callers, redirect for page callers."""
    resp = anon_client.get('/admin/ml/status')
    assert resp.status_code == 401
    assert resp.is_json
    assert resp.get_json()['status'] == 'error'


@pytest.mark.parametrize('path', FORECAST_POST)
def test_anonymous_cannot_mutate(anon_client, path):
    resp = anon_client.post(path, data={})
    assert resp.status_code in (302, 400, 401)
    assert resp.status_code != 200


# ── Server-side validation of user-supplied identifiers ──────────────────────

@pytest.mark.parametrize('method,path', REMOVED_FORECAST_ROUTES)
def test_the_removed_forecast_routes_are_gone(admin_client, method, path):
    """Removed with Forecast Model Management: no manual run, no approval
    step, no detailed-analysis data. (Track and filename validation lived in
    these routes and went with them.)"""
    if method == 'post':
        resp = admin_client.post(path, data={'csrf_token': admin_client.csrf})
    else:
        resp = admin_client.get(path)
    assert resp.status_code in (404, 405), path


def test_the_old_forecast_page_lands_on_the_forecasts_section(admin_client):
    resp = admin_client.get('/admin/forecast')
    assert resp.status_code in (301, 302, 303)
    assert resp.headers['Location'].endswith('/admin/datasets#forecasts')


# ── Project-wide CSRF ─────────────────────────────────────────────────────────

@pytest.mark.parametrize('path,data', EXISTING_MUTATIONS)
def test_existing_mutations_reject_a_missing_csrf_token(admin_client, path, data):
    """Every pre-existing state-changing endpoint is now protected."""
    resp = admin_client.post(path, data=data)
    assert _rejected(admin_client, resp), f'{path} is not CSRF-protected'


@pytest.mark.parametrize('path', FORECAST_POST)
def test_forecast_mutations_reject_a_missing_csrf_token(admin_client, path):
    resp = admin_client.post(path, data={})
    assert _rejected(admin_client, resp), f'{path} is not CSRF-protected'


def test_json_api_mutation_rejects_missing_token_and_accepts_the_header(admin_client):
    body = {'crop_type': 'Rice', 'barangay': 'Central', 'month': 7, 'temp': 28,
            'tempmax': 32, 'tempmin': 24, 'humidity': 80, 'rainfall': 150,
            'growth_stage': 'Heading'}
    resp = admin_client.post('/api/predict', json=body)
    assert resp.status_code == 400
    assert resp.get_json()['code'] == 'csrf'

    resp = admin_client.post('/api/predict', json=body,
                             headers={'X-CSRFToken': admin_client.csrf})
    assert resp.status_code == 200


def test_csrf_error_message_leaks_nothing_sensitive(admin_client):
    resp = admin_client.post('/api/predict', json={})
    blob = resp.get_data(as_text=True).lower()
    for banned in ('password', 'secret', 'traceback', 'file "', 'session['):
        assert banned not in blob


def test_login_page_carries_a_token(anon_client):
    # Kept separate from the admin-side check: nesting two test_client contexts
    # in one test pops the wrong Flask request context.
    assert 'name="csrf_token"' in anon_client.get('/login').get_data(as_text=True)


def test_every_admin_form_page_carries_a_token(admin_client):
    for path in ('/predict', '/admin/users', '/admin/datasets', '/admin/backups'):
        html = admin_client.get(path).get_data(as_text=True)
        assert 'csrf' in html.lower(), f'no CSRF token on {path}'


def test_get_requests_are_never_csrf_blocked(admin_client):
    for path in ALL_PAGES:
        assert admin_client.get(path).status_code == 200, path


# ── 20. Existing functionality still works ───────────────────────────────────

@pytest.mark.parametrize('path', ALL_PAGES)
def test_all_pages_still_load_for_an_administrator(admin_client, path):
    """CASE 20."""
    assert admin_client.get(path).status_code == 200


@pytest.mark.parametrize('path', [
    '/api/analytics/crop-modules?crop=Rice',
    '/api/analytics/crop-modules?crop=Mango',
    '/api/analytics/crop-modules?crop=Eggplant',
    '/api/analytics/crop-modules?crop=Rice&pest=Brown%20Planthopper',
    '/api/analytics/crop-modules?crop=Rice&pest=Brown%20Planthopper&confirm_broaden=1',
    '/api/help',
    '/admin/ml/status',
])
def test_read_only_apis_still_respond(admin_client, path):
    """CASE 20: filters, the broaden gate and the ML poller are unaffected."""
    resp = admin_client.get(path)
    assert resp.status_code == 200
    assert resp.is_json


def test_broaden_gate_still_requires_explicit_confirmation(admin_client):
    """The forecast must never silently widen a pest scope."""
    resp = admin_client.get(
        '/api/analytics/crop-modules?crop=Rice&pest=Brown%20Planthopper')
    forecast = resp.get_json()['forecast']
    badge = forecast['scope']['badge']
    assert badge in ('original', 'expanded', 'insufficient', 'needs_confirmation')
    if badge == 'needs_confirmation':
        assert forecast['lr_forecast']['available'] is False
        assert forecast['lr_forecast']['needs_confirmation'] is True


def test_pest_specific_scope_is_never_presented_as_a_pest_specific_version(admin_client):
    """A crop-level approved version must never READ as pest-specific.

    Supersedes the earlier rule that a pest filter suppressed the package
    entirely. Suppressing it removed the only backtested output on the page and
    left an unlabelled exploratory projection in its place. The invariant that
    actually matters is disclosure, so the package is served with an explicit
    crop-level scope while the pest-specific projection is produced separately in
    the exploratory section (`forecast`, whose consent gate is unchanged).
    """
    resp = admin_client.get(
        '/api/analytics/crop-modules?crop=Rice&pest=Brown%20Planthopper')
    payload = resp.get_json()
    assert payload['pest_filter_active'] is True
    if payload['package'] is None:
        # No active version: nothing may claim approved provenance.
        assert payload['package_state'] == 'none'
        assert payload['package_scope'] is None
        assert payload['forecast_source'] == 'live_exploratory'
    else:
        assert payload['package_scope'] == 'crop_level'
        assert 'all recorded Rice pests and diseases' in payload['package_scope_label']
        assert 'Brown Planthopper' not in payload['package_scope_label']
    # The pest-specific projection is the exploratory block, either way.
    assert payload['forecast']['scope']['requested']


def test_legacy_forecast_blocks_are_still_returned(admin_client):
    """Backward compatibility: the original renderers must keep their data."""
    payload = admin_client.get('/api/analytics/crop-modules?crop=Rice').get_json()
    forecast = payload['forecast']
    for key in ('lr_forecast', 'sarima_forecast', 'scope', 'meta', 'provenance'):
        assert key in forecast, f'legacy key dropped from the response: {key}'


def test_model_versions_table_is_untouched(app):
    """The classifier registry must be exactly as it was."""
    from app.db import get_db
    conn = get_db()
    cols = [r[1] for r in conn.execute("PRAGMA table_info(model_versions)")]
    conn.close()
    # The nine original columns, then the four review-workflow columns added
    # by app._init_db (app/schema_migrations.py REVIEW_COLUMNS), all nullable.
    assert cols == ['id', 'created_at', 'track', 'version_label', 'archive_dir',
                    'metrics_json', 'trained_by', 'active', 'dataset_fingerprint',
                    'status', 'reviewed_by', 'reviewed_at', 'review_note']


def test_no_prediction_records_are_created_by_the_forecast_module(app):
    """The forecast lifecycle must never write a prediction row."""
    from app.db import get_db
    from app import forecast_ops as ops
    conn = get_db()
    before = conn.execute("SELECT COUNT(*) FROM predictions").fetchone()[0]
    conn.close()

    ops.validate_dataset('forecast_rice', username='pytest')
    ops.forecast_status('forecast_rice')
    ops.all_track_summaries()

    conn = get_db()
    after = conn.execute("SELECT COUNT(*) FROM predictions").fetchone()[0]
    conn.close()
    assert after == before
