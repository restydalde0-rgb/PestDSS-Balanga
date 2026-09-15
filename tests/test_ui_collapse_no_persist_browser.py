"""Demo-safety regression: the reference panel is NEVER remembered open.

THE FAILURE THIS GUARDS
-----------------------
static/js/ui_common.js remembers every Bootstrap collapse's open/closed state
in sessionStorage, per page, and re-applies it on load. Crop Intelligence hides
a crop's government records + intervention guide inside a collapsed panel
(``#<slug>GovRef``) when that crop's observation dataset is absent. Without an
opt-out, opening that panel ONCE during a rehearsal would make it load open on
every later visit in the same tab — "hidden by default" would silently fail
live. The opt-out (``data-ui-persist="false"``) must also cover collapses
INSIDE the panel (the records table, the guide), whose events bubble.

Driven in a real headless Chrome/Edge through tests/cdp_browser.py (stdlib
DevTools client — no Playwright/Selenium). The page is served by the test
application on a loopback port, against the suite's throw-away database, with
the Rice dataset pointed at a missing file inside tmp.

SKIPS (never fails) when no Chromium-family browser is installed, the browser
cannot start, or Bootstrap/Chart.js cannot be loaded from the CDN (offline).
test_crop_intelligence_gating.py::test_no_persist_opt_out_is_wired_statically
still runs in that case.
"""
import json
import os
import sys
import threading

import pytest

import cdp_browser

STORE = "JSON.parse(sessionStorage.getItem('p8-collapse:/crop-intelligence') || '{}')"


def _is_open(element_id):
    return ("(function(){var e=document.getElementById(%s);"
            "return e ? e.classList.contains('show') : null;})()" % json.dumps(element_id))


def _chart_width(canvas_id):
    return ("(function(){var c=document.getElementById(%s);"
            "var ch=c&&window.Chart&&Chart.getChart(c);return ch?ch.width:-1;})()"
            % json.dumps(canvas_id))


def _click(selector):
    return ("(function(){var b=document.querySelector(%s);if(!b)return false;"
            "b.click();return true;})()" % json.dumps(selector))


def _wait_open(browser, element_id):
    # 'show' is added when the transition ENDS, i.e. once shown.bs.collapse has
    # fired and ui_common.js's handlers have run.
    return browser.wait_for("(function(){var e=document.getElementById(%s);"
                            "return !!e && e.classList.contains('show') && "
                            "!e.classList.contains('collapsing');})()"
                            % json.dumps(element_id), timeout=10)


@pytest.fixture(scope='module')
def live(app, tmp_path_factory):
    """Serve the app on loopback with Rice absent; yield (browser, base_url)."""
    exe = cdp_browser.find_browser()
    if not exe:
        pytest.skip('no Chrome/Edge/Chromium installed for the browser test')

    from werkzeug.serving import make_server
    from app import datasets as ds

    mp = pytest.MonkeyPatch()
    tmp = tmp_path_factory.mktemp('no_persist')
    missing = str(tmp / 'absent_rice.csv')
    mp.setattr(ds, 'STATE_DIR', str(tmp / 'state'))
    mp.setitem(ds.DATASETS['rice'], 'path', missing)
    for name in ('analytics', 'src.analytics'):
        mod = sys.modules.get(name)
        if mod is not None:
            mp.setitem(mod.CROP_TRAINING_CSV, 'Rice', missing)
            mp.setattr(mod, '_crop_records_cache', None)
            mp.setattr(mod, '_crop_provenance_cache', None)

    server = make_server('127.0.0.1', 0, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = 'http://127.0.0.1:%d' % server.server_port

    browser = None
    try:
        try:
            browser = cdp_browser.Browser(exe)
        except cdp_browser.BrowserUnavailable as exc:
            pytest.skip('browser could not be started: %s' % exc)

        browser.goto(base + '/login')
        browser.js("document.getElementById('username').value = 'admin';"
                   "document.getElementById('password').value = %s;"
                   "document.getElementById('loginForm').submit(); true"
                   % json.dumps(os.environ['PESTDSS_ADMIN_PASSWORD']))
        assert browser.wait_for("location.pathname !== '/login' && "
                                "document.readyState === 'complete'"), 'login failed'

        browser.goto(base + '/crop-intelligence')
        if not browser.wait_for('!!(window.bootstrap && window.Chart)', timeout=25):
            pytest.skip('Bootstrap/Chart.js not loaded from the CDN (offline?)')
        yield browser, base
    finally:
        if browser is not None:
            browser.close()
        server.shutdown()
        mp.undo()


def _fresh_page(browser, base):
    browser.goto(base + '/crop-intelligence')
    browser.js("sessionStorage.clear(); true")
    browser.reload()
    assert browser.wait_for('!!(window.bootstrap && window.Chart)', timeout=25)
    assert browser.wait_for(_chart_width('ci-govchart-mango') + ' > 0', timeout=15), \
        'charts never rendered'


def test_reference_panel_open_then_reload_stays_collapsed(live):
    browser, base = live
    _fresh_page(browser, base)

    # Loaded collapsed, with the government chart already built inside it.
    assert browser.js(_is_open('riceGovRef')) is False
    assert browser.js(_chart_width('ci-govchart-rice')) != -1, 'rice gov chart not built'
    width_hidden = browser.js(_chart_width('ci-govchart-rice'))

    # Open the panel, then the guide inside it; plus a CONTROL collapse outside
    # any opted-out region, which must still be remembered.
    assert browser.js(_click('[data-bs-target="#riceGovRef"]'))
    assert _wait_open(browser, 'riceGovRef'), 'toggle did not open the panel'
    width_shown = browser.wait_for(_chart_width('ci-govchart-rice') + ' > 0 && '
                                   + _chart_width('ci-govchart-rice'), timeout=10)
    assert width_shown, 'government chart still 0px wide after reveal'
    assert width_hidden <= 0 < width_shown, (width_hidden, width_shown)

    assert browser.js(_click('[data-bs-target="#riceMgmt"]'))
    assert _wait_open(browser, 'riceMgmt')
    assert browser.js(_click('[data-bs-target="#mangoMgmt"]'))
    assert _wait_open(browser, 'mangoMgmt')

    # The claim itself first: reload, and what the reader SEES.
    browser.reload()
    assert browser.wait_for('!!(window.bootstrap && window.Chart)', timeout=25)
    assert browser.wait_for(_is_open('mangoMgmt'), timeout=5), \
        'control collapse did not re-open: persistence itself is broken, test is vacuous'
    assert browser.js(_is_open('riceGovRef')) is False, 'panel re-opened after reload'
    assert browser.js(_is_open('riceGovRef') + " === false && "
                      "document.querySelector('[data-bs-target=\"#riceGovRef\"]')"
                      ".getAttribute('aria-expanded') === 'false'"), 'toggle reads expanded'
    assert browser.js(_is_open('riceMgmt')) is False, 'guide re-opened after reload'

    # Then why: nothing about the panel was written to sessionStorage.
    stored = browser.js(STORE)
    assert 'riceGovRef' not in stored and 'riceMgmt' not in stored, stored
    assert stored.get('mangoMgmt') is True, 'control collapse was not remembered'


def test_stale_stored_state_cannot_open_the_panel(live):
    """A key saved before the opt-out existed (e.g. an earlier rehearsal) is
    ignored AND purged, for the panel and for collapses inside it."""
    browser, base = live
    _fresh_page(browser, base)
    browser.js("sessionStorage.setItem('p8-collapse:/crop-intelligence', JSON.stringify("
               "{riceGovRef: true, riceMgmt: true, riceRecords: true, mangoMgmt: true})); true")
    browser.reload()
    assert browser.wait_for('!!(window.bootstrap && window.Chart)', timeout=25)
    assert browser.wait_for(_is_open('mangoMgmt'), timeout=5)
    for element_id in ('riceGovRef', 'riceMgmt', 'riceRecords'):
        assert browser.js(_is_open(element_id)) is False, element_id
    stored = browser.js(STORE)
    assert set(stored) == {'mangoMgmt'}, stored
