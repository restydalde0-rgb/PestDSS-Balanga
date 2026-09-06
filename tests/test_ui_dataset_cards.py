"""Browser smoke tests for the Dataset Management cards page.

WHY THIS FILE EXISTS
--------------------
``static/js/admin_datasets.js`` serves two templates from one DOMContentLoaded
listener. It used to skip the record-table half with a bare ``return`` in the
middle of that listener, which exited the callback entirely — so every handler
below the return (Remove Dataset, the snapshot "Show all" toggle, the restore
confirmation) silently never registered on the cards page. Nothing threw, the
console stayed empty, and the rest of the suite passed: those tests POST to the
Flask routes directly and never load a page's JavaScript, so a button wired to
nothing looks identical to a button that works.

These tests drive a REAL browser against a REAL server, so a handler that is
never attached fails here.

SAFETY CONTRACT
---------------
Dataset removal and restore are destructive, and the app under test reads the
LIVE CSVs under data/ (only the database is redirected, by tests/conftest.py).
So:
  * every mutating dataset URL is aborted at the network layer before it can
    reach the server — a regression that lets a form submit cannot delete or
    overwrite a dataset, it just fails the test;
  * the typed-confirmation test never clicks the enabled submit button;
  * the live CSVs are hashed before and after and asserted byte-identical.
"""
import hashlib
import os
import socket
import threading
import uuid

import pytest

playwright_api = pytest.importorskip(
    'playwright.sync_api', reason='playwright is not installed')

# Anything that would change a dataset on disk. Aborted in the browser, so the
# request never reaches Flask even if a handler regresses.
BLOCKED_URLS = ('**/admin/datasets/*/remove', '**/admin/datasets/*/restore',
                '**/admin/datasets/*/import', '**/admin/datasets/*/rows/**')


def _free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


@pytest.fixture(scope='module')
def live_server(app):
    """The real WSGI app on a real port, for a real browser to talk to."""
    from werkzeug.serving import make_server
    port = _free_port()
    server = make_server('127.0.0.1', port, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f'http://127.0.0.1:{port}'
    server.shutdown()
    thread.join(timeout=5)


@pytest.fixture(scope='module')
def csv_guard(repo_root):
    """Hash every managed dataset before and after this module runs."""
    from app import datasets as ds

    def snapshot():
        out = {}
        for key, meta in ds.DATASETS.items():
            path = meta['path']
            out[key] = (hashlib.sha256(open(path, 'rb').read()).hexdigest()
                        if os.path.exists(path) else None)
        return out

    before = snapshot()
    yield before
    after = snapshot()
    assert after == before, (
        'A UI test changed a live dataset file. Expected the network guard to '
        'block every mutating request.')


@pytest.fixture(scope='module')
def ui_admin(app):
    """A throw-away administrator owned by this module.

    Deliberately NOT the shared 'admin' account conftest seeds, and deliberately
    not os.environ['PESTDSS_ADMIN_PASSWORD'] either. That variable is not stable
    for the length of a suite run: tests/test_autonomy_phase2.py does
    `from tests.conftest import csrf_token` INSIDE a test function, which
    re-executes conftest under a second module name and reassigns the variable to
    a freshly generated value. The seeded admin keeps its original password, so a
    later login using the environment value fails — determined by nothing but run
    order, which is exactly the flake a browser test must not inherit. Owning the
    account removes the dependency.
    """
    from werkzeug.security import generate_password_hash
    from app.db import get_db

    username = 'ui_smoke_admin'
    password = 'ui-smoke-' + uuid.uuid4().hex[:16]
    conn = get_db()
    conn.execute('DELETE FROM users WHERE username = ?', (username,))
    conn.execute('INSERT INTO users (fullname, username, password_hash, role) '
                 "VALUES (?, ?, ?, 'admin')",
                 ('UI Smoke Admin', username, generate_password_hash(password)))
    conn.commit()
    conn.close()
    yield username, password
    conn = get_db()
    conn.execute('DELETE FROM users WHERE username = ?', (username,))
    conn.commit()
    conn.close()


@pytest.fixture(scope='module')
def page(live_server, csv_guard, ui_admin):
    """A logged-in admin browser on the dataset cards page."""
    username, password = ui_admin
    with playwright_api.sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context()
        for pattern in BLOCKED_URLS:
            ctx.route(pattern, lambda route: route.abort())
        pg = ctx.new_page()

        pg.goto(f'{live_server}/login')
        pg.fill('input[name="username"]', username)
        pg.fill('input[name="password"]', password)
        # The login page carries more than one submit button (the password
        # reveal toggle sits in the same form), so target the first explicitly.
        pg.locator('button[type="submit"]').first.click()
        # Poll the location rather than waiting for a navigation EVENT: the
        # redirect can land before the wait is registered, and the wait would
        # then sit there until it timed out.
        pg.wait_for_function(
            "() => !location.pathname.startsWith('/login')", timeout=15000)

        pg.goto(f'{live_server}/admin/datasets')
        pg.wait_for_load_state('domcontentloaded')
        yield pg
        ctx.close()
        browser.close()


def _open_restore_panel(page, key):
    """Expand a card's "Restore from backup" panel.

    The snapshot list ships collapsed (Bootstrap collapse, id restore-<key>),
    so a test that clicks straight at a snapshot row is clicking something the
    administrator cannot see yet. Opening it first is part of the real flow.
    """
    panel = page.locator(f'#restore-{key}')
    if not panel.is_visible():
        page.locator(f'[data-bs-target="#restore-{key}"]').first.click()
        panel.wait_for(state='visible', timeout=5000)
    return panel


def test_page_has_the_hooks_these_tests_depend_on(page):
    """Guard the guard: if the markup stops rendering these, the tests below
    would pass vacuously."""
    assert page.locator('.ds-remove-btn').count() > 0
    assert page.locator('.js-restore-form').count() > 0
    assert page.locator('.js-snap-more').count() > 0
    assert page.locator('#removeModal').count() == 1


def test_remove_button_opens_the_modal(page):
    """THE regression: a .ds-remove-btn click must reach a handler.

    With the old top-level return this click did nothing at all — no listener
    was ever attached — and the console stayed empty.
    """
    modal = page.locator('#removeModal')
    assert not modal.is_visible(), 'modal should start hidden'

    page.locator('.ds-remove-btn').first.click()
    modal.wait_for(state='visible', timeout=5000)
    assert modal.is_visible()


def test_modal_is_populated_from_the_clicked_button(page):
    """The handler must fill in the dataset it was opened for, not a default."""
    btn = page.locator('.ds-remove-btn').first
    label = btn.get_attribute('data-label')
    key = btn.get_attribute('data-key')

    assert page.locator('#removeLabel').inner_text().strip() == label
    assert page.locator('#removeExpect').inner_text().strip() == label
    assert page.locator('#removeContext').inner_text().strip() != ''
    assert page.get_attribute('#removeForm', 'action').endswith(
        f'/admin/datasets/{key}/remove')


def test_typed_confirmation_is_enforced(page):
    """Submit stays disabled until the dataset name is typed exactly.

    Never clicks the enabled button — this asserts the gate, it does not remove
    anything.
    """
    label = page.locator('.ds-remove-btn').first.get_attribute('data-label')
    submit = page.locator('#removeSubmit')
    confirm = page.locator('#removeConfirm')

    assert submit.is_disabled(), 'submit must start disabled'

    confirm.fill('not the name')
    assert submit.is_disabled(), 'wrong text must not enable submit'
    assert 'does not match' in page.locator('#removeHint').inner_text()

    confirm.fill(label[:-1])
    assert submit.is_disabled(), 'a prefix must not enable submit'

    confirm.fill(label)
    page.wait_for_function(
        "() => !document.getElementById('removeSubmit').disabled", timeout=5000)
    assert submit.is_enabled(), 'the exact name must enable submit'
    assert 'matches' in page.locator('#removeHint').inner_text()

    # Leave the page in a safe state: clear the box, close the modal.
    confirm.fill('')
    assert submit.is_disabled()
    page.locator('#removeModal .btn-close').click()
    page.locator('#removeModal').wait_for(state='hidden', timeout=5000)


def test_snapshot_show_all_toggle_reveals_hidden_rows(page):
    """Second handler that was dead below the old return."""
    more = page.locator('.js-snap-more').first
    target_id = more.get_attribute('data-target')
    _open_restore_panel(page, target_id.replace('restore-', ''))
    target = page.locator(f'#{target_id}')
    extras = target.locator('.ds-snap-extra')
    assert extras.count() > 0, 'need a card with more snapshots than fit'
    assert extras.first.is_hidden(), 'extras should start collapsed'

    more.click()
    extras.first.wait_for(state='visible', timeout=5000)
    assert extras.first.is_visible(), 'Show all must reveal the extra rows'

    more.click()
    extras.first.wait_for(state='hidden', timeout=5000)


def test_restore_confirm_fires_and_dismissing_blocks_the_post(page):
    """Third dead handler: restore must ASK before replacing a dataset.

    Without the handler the form posts straight through with no prompt, which is
    how it behaved on the cards page until now.
    """
    seen = []

    def on_dialog(dialog):
        seen.append(dialog.message)
        dialog.dismiss()

    page.on('dialog', on_dialog)

    submitted = []
    page.on('request', lambda r: submitted.append(r.url)
            if '/restore' in r.url and r.method == 'POST' else None)

    key = page.eval_on_selector(
        '.js-restore-form', "el => el.closest('.collapse').id.replace('restore-', '')")
    _open_restore_panel(page, key)

    form = page.locator(f'#restore-{key} .js-restore-form').first
    label = form.get_attribute('data-label')
    when = form.get_attribute('data-when')
    file_name = form.get_attribute('data-file')

    form.locator('button[type="submit"]').click()
    page.wait_for_timeout(500)
    page.remove_listener('dialog', on_dialog)

    assert seen, 'no confirm dialog appeared — the submit handler never ran'
    message = seen[0]
    assert label in message and when in message and file_name in message, (
        f'the prompt must name what is being restored; got: {message!r}')
    assert not submitted, 'dismissing the confirm must cancel the POST'


def test_import_and_remove_are_both_wired(page):
    """The two buttons sit on either side of the old early return.

    Import worked and Remove did not, purely because of statement order in a
    shared callback. Asserting both in one test states the invariant: every
    cards-page handler is registered, regardless of where it appears in the file.
    """
    page.locator('.ds-import-btn').first.click()
    page.locator('#importModal').wait_for(state='visible', timeout=5000)
    page.locator('#importModal .btn-close').click()
    page.locator('#importModal').wait_for(state='hidden', timeout=5000)

    page.locator('.ds-remove-btn').first.click()
    page.locator('#removeModal').wait_for(state='visible', timeout=5000)
    page.locator('#removeModal .btn-close').click()
    page.locator('#removeModal').wait_for(state='hidden', timeout=5000)
