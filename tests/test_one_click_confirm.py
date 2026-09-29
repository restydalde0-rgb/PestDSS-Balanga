"""One-click confirmation for destructive actions (post-defense request).

Removing a dataset, clearing predictions, deleting a model version, removing
a model and restoring the database used to make the administrator TYPE a name
(or RESTORE). They now open a dialog whose red button confirms in one click.
The server still refuses any POST that did not come from that dialog: the
dialog's form carries a hidden "confirmed" field and nothing is changed
without it.

The actual destructive work is replaced by recorders here (monkeypatch), so
these tests never delete a dataset, model, version or database.
"""
import os

import pytest

from app import admin as admin_mod

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(rel):
    with open(os.path.join(REPO, rel), encoding='utf-8') as fh:
        return fh.read()


# ── The dialogs ───────────────────────────────────────────────────────────────

class TestDialogs:
    @pytest.mark.parametrize('rel', [
        'templates/admin_datasets.html', 'templates/admin_predictions.html',
        'templates/_ml_history.html', 'templates/admin_backups.html',
        'static/js/admin_datasets.js', 'static/js/admin_ml.js', 'static/js/admin_backups.js',
    ])
    def test_no_typing_boxes_left(self, rel):
        text = _read(rel)
        for gone in ('confirm_name', 'to confirm', 'removeConfirm"', 'clearConfirm"',
                     'deleteVersionConfirm', 'restoreConfirmInput', "'RESTORE'"):
            assert gone not in text, (rel, gone)

    def test_dataset_page_dialogs_carry_the_confirmation(self, admin_client):
        html = admin_client.get('/admin/datasets').get_data(as_text=True)
        for form_id in ('removeForm', 'deleteVersionForm'):
            form = html.split('id="%s"' % form_id)[1].split('</form>')[0]
            assert 'name="confirmed" value="yes"' in form, form_id
        assert 'id="removeSubmit" disabled' not in html
        assert 'id="deleteVersionSubmit" disabled' not in html

    def test_predictions_dialog_carries_the_confirmation(self, admin_client):
        html = admin_client.get('/admin/predictions').get_data(as_text=True)
        form = html.split('id="clearForm"')[1].split('</form>')[0]
        assert 'name="confirmed" value="yes"' in form
        assert 'id="clearSubmit" disabled' not in html

    def test_backup_restore_is_confirmed_only_by_the_dialog_button(self, admin_client):
        html = admin_client.get('/admin/backups').get_data(as_text=True)
        form = html.split('id="restoreForm"')[1].split('</form>')[0]
        # Empty until "Yes, restore now" sets it -- the file input alone
        # must not be enough to restore.
        assert 'name="confirmed" value="" id="restoreConfirmed"' in form
        assert "confirmed.value = 'yes'" in _read('static/js/admin_backups.js')


# ── The server still refuses what did not come from a dialog ──────────────────

class TestServer:
    def test_version_delete(self, admin_client, monkeypatch):
        from app import model_review
        calls = []
        monkeypatch.setattr(model_review, 'get_version',
                            lambda vid: {'id': vid, 'version_label': 'rice_vTEST'})
        monkeypatch.setattr(model_review, 'delete',
                            lambda vid, user: calls.append(vid) or (True, 'deleted'))
        url = '/admin/ml/version/7/delete'
        admin_client.post(url, data={'csrf_token': admin_client.csrf})
        assert calls == []
        admin_client.post(url, data={'csrf_token': admin_client.csrf, 'confirmed': 'yes'})
        assert calls == [7]

    def test_model_removal(self, admin_client, monkeypatch):
        from app import model_removal
        calls = []
        monkeypatch.setattr(model_removal, 'remove',
                            lambda track, user: calls.append(track) or (False, 'recorded', None))
        url = '/admin/ml/rice/remove'
        admin_client.post(url, data={'csrf_token': admin_client.csrf, 'confirmed': 'no'})
        assert calls == []
        admin_client.post(url, data={'csrf_token': admin_client.csrf, 'confirmed': 'yes'})
        assert calls == ['rice']

    def test_dataset_remove(self, admin_client, monkeypatch):
        from app import dataset_restore
        calls = []
        monkeypatch.setattr(dataset_restore, 'remove_with_dependents',
                            lambda key, user: calls.append(key) or (False, 'recorded',
                                                                    {'snapshot': None}))
        url = '/admin/datasets/rice/remove'
        r = admin_client.post(url, data={'csrf_token': admin_client.csrf}, follow_redirects=True)
        assert calls == [] and admin_mod.NOT_CONFIRMED in r.get_data(as_text=True)
        admin_client.post(url, data={'csrf_token': admin_client.csrf, 'confirmed': 'yes'})
        assert calls == ['rice']

    def test_backup_restore(self, admin_client, monkeypatch):
        seen = []
        monkeypatch.setattr(admin_mod, '_validate_sqlite_upload',
                            lambda f: seen.append(f) or (_ for _ in ()).throw(ValueError('stop here')))
        r = admin_client.post('/admin/backups/restore', data={'csrf_token': admin_client.csrf},
                              follow_redirects=True)
        assert admin_mod.NOT_CONFIRMED in r.get_data(as_text=True)
        # Confirmed but no file: gets past the confirmation to the file check.
        r = admin_client.post('/admin/backups/restore',
                              data={'csrf_token': admin_client.csrf, 'confirmed': 'yes'},
                              follow_redirects=True)
        assert 'Please choose a database file' in r.get_data(as_text=True)
        assert seen == []

    @pytest.mark.parametrize('value, ok', [('yes', True), ('YES', True), (' yes ', True),
                                           ('', False), ('no', False), ('rice', False)])
    def test_only_yes_confirms(self, app, value, ok):
        with app.test_request_context('/', method='POST', data={'confirmed': value}):
            assert admin_mod._confirmed() is ok
