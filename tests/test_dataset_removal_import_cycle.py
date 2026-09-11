"""Import into a REMOVED dataset — the removal/import/restore lifecycle.

THE BUG THIS PINS
-----------------
``datasets.prepare_import`` takes a snapshot before it writes::

    admin.py:426    summary = ds.prepare_import(key, file)
    datasets.py     bak = backup(key)
    datasets.py     shutil.copy2(ds['path'], dest)
                    -> FileNotFoundError: [WinError 2]

``backup()`` copies the LIVE dataset aside. After a removal there is no live
file, so the copy raised and the import died at its first step — before parsing
had even reached a write. Every import into a removed dataset failed, not just a
re-import of the same file, which left an administrator whose only remaining
copy was the removal snapshot with exactly one working way back.

``backup()`` now reports an absent source as None instead of raising, and the
callers branch on it. These tests drive the real functions over a sandboxed copy
of the dataset paths, so they exercise the same code the admin routes call.

SANDBOXING
----------
``DATASETS[key]['path']``, ``BACKUP_ROOT`` and ``STATE_DIR`` are redirected into
pytest's tmp_path for every test here, so no real CSV, snapshot folder or state
file is read or written. Cache invalidation is replaced with a counter — the
tests assert it still happens, without reaching into the live analytics caches.
No model is trained and no pipeline task is started.
"""
import io
import json
import os
import unittest.mock as mock

import pytest

from app import dataset_restore as dr
from app import dataset_validation as dv
from app import datasets as ds

KEY = 'eggplant'


# ── Sandbox ──────────────────────────────────────────────────────────────────

@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    """Redirect one dataset's file, snapshot folder and state dir into tmp_path.

    ``backup()``, ``_state_path()`` and ``dataset_restore.snapshot_dir()`` all
    read these module globals at CALL time, so patching them is enough to
    contain every write these tests make.
    """
    live = tmp_path / 'live' / 'eggplant_dataset.csv'
    live.parent.mkdir(parents=True)
    monkeypatch.setitem(ds.DATASETS[KEY], 'path', str(live))
    monkeypatch.setattr(ds, 'BACKUP_ROOT', str(tmp_path / 'backups'))
    monkeypatch.setattr(ds, 'STATE_DIR', str(tmp_path / 'state'))

    calls = []
    monkeypatch.setattr(ds, '_invalidate_caches', lambda: calls.append(1))
    return {'live': live, 'root': tmp_path, 'invalidations': calls}


class _Upload:
    """The two attributes prepare_import uses from a Werkzeug FileStorage."""

    def __init__(self, text, filename='upload.csv'):
        self.stream = io.BytesIO(text.encode('utf-8'))
        self.filename = filename


def _csv(n_rows=3, temp_base=27.0):
    """A valid eggplant CSV, built from the live vocabularies rather than from
    hard-coded labels, so it cannot drift out of step with the taxonomy."""
    cols = ds.DATASETS[KEY]['expected_columns']
    pest = sorted(dv.valid_pests(KEY))[0]
    stage = sorted(dv.STAGE_MAP_OF[KEY])[0]
    crop = dv.CROP_OF[KEY]

    lines = [','.join(cols)]
    for i in range(n_rows):
        temp = temp_base + i
        row = {
            'Year': '2024', 'Month': str((i % 12) + 1),
            'temp': f'{temp:.1f}', 'tempmax': f'{temp + 4:.1f}',
            'tempmin': f'{temp - 4:.1f}', 'humidity': '80', 'rainfall': '12.5',
            'temp_range': '', 'humidity_risk': '', 'season': '',
            'growth_stage_enc': '', 'Growth_Stage': stage, 'Crop': crop,
            'Pest': pest, 'severity': '1', 'Area_Affected': '3.5',
            'is_real': '1', 'source': '', 'label_source': '',
            'synthetic_reason': '', 'generation_method': '',
        }
        lines.append(','.join(row[c] for c in cols))
    return '\n'.join(lines) + '\n'


def _seed(sandbox):
    """Put a dataset in place the way an ordinary import would."""
    summary = ds.prepare_import(KEY, _Upload(_csv()))
    assert summary['committed'], summary
    assert sandbox['live'].is_file()
    return summary


def _state(key=KEY):
    with open(ds._state_path(key), 'r', encoding='utf-8') as f:
        return json.load(f)


def _snapshots():
    return dr.list_snapshots(KEY)['snapshots']


# ── backup() contract ────────────────────────────────────────────────────────

def test_backup_returns_none_when_the_dataset_file_is_absent(sandbox):
    """The exact call that raised FileNotFoundError now reports the absence."""
    assert not sandbox['live'].exists()
    assert ds.backup(KEY) is None


def test_backup_still_snapshots_a_present_dataset(sandbox):
    _seed(sandbox)
    before = len(_snapshots())

    name = ds.backup(KEY)

    assert name is not None
    saved = os.path.join(dr.snapshot_dir(KEY), name)
    assert os.path.isfile(saved)
    with open(saved, 'rb') as a, open(sandbox['live'], 'rb') as b:
        assert a.read() == b.read(), 'snapshot must be byte-identical'
    assert len(_snapshots()) == before + 1


def test_restore_active_tolerates_a_none_backup_name(sandbox):
    """A None must not be interpolated into a path — it is "nothing to undo"."""
    ds._restore_active(KEY, None)
    assert not sandbox['live'].exists()


# ── The reported failure ─────────────────────────────────────────────────────

def test_import_into_a_removed_dataset_succeeds(sandbox):
    _seed(sandbox)
    ok, _, snapshot = dr.remove(KEY)
    assert ok and snapshot
    assert not sandbox['live'].exists()

    summary = ds.prepare_import(KEY, _Upload(_csv(n_rows=4)))

    assert summary['committed'] is True
    assert summary['final_row_count'] == 4
    assert sandbox['live'].is_file()


def test_import_into_a_removed_dataset_claims_no_backup(sandbox):
    """The success message must not name a snapshot that was never written."""
    _seed(sandbox)
    assert dr.remove(KEY)[0]

    summary = ds.prepare_import(KEY, _Upload(_csv()))

    assert summary['backup'] is None
    assert summary['backed_up'] is False


def test_a_normal_import_still_takes_a_backup(sandbox):
    """The present-file path is unchanged: snapshot taken, and it holds the
    PREVIOUS contents, not the newly imported ones."""
    _seed(sandbox)
    with open(sandbox['live'], 'rb') as f:
        previous = f.read()

    summary = ds.prepare_import(KEY, _Upload(_csv(n_rows=5, temp_base=30.0)))

    assert summary['committed'] and summary['backed_up'] is True
    assert summary['backup'] is not None
    saved = os.path.join(dr.snapshot_dir(KEY), summary['backup'])
    with open(saved, 'rb') as f:
        assert f.read() == previous
    with open(sandbox['live'], 'rb') as f:
        assert f.read() != previous


def test_import_into_a_removed_dataset_clears_the_removal_record(sandbox):
    """The card must read Current/Ready to Retrain again, never Removed."""
    _seed(sandbox)
    assert dr.remove(KEY)[0]
    assert ds.dataset_status(KEY) == 'Removed'
    assert _state().get('removed_at')

    ds.prepare_import(KEY, _Upload(_csv()))

    state = _state()
    assert 'removed_at' not in state
    assert 'removed_snapshot' not in state
    assert ds.dataset_status(KEY) != 'Removed'
    assert ds.get_meta(KEY)['removed_at'] is None


def test_import_into_a_removed_dataset_invalidates_caches(sandbox):
    _seed(sandbox)
    assert dr.remove(KEY)[0]
    sandbox['invalidations'].clear()

    ds.prepare_import(KEY, _Upload(_csv()))

    assert sandbox['invalidations'], 'caches must be invalidated as usual'


# ── Failed import into a removed slot ────────────────────────────────────────

def test_a_rejected_import_leaves_a_removed_dataset_removed(sandbox):
    """No previous file means nothing to roll back to, so a failed write must
    clear what it wrote rather than leave a broken file standing in for the
    removal — otherwise the card flips from 'Removed' (restore the snapshot) to
    'Validation Failed' (import a valid CSV) and hides the way back."""
    _seed(sandbox)
    assert dr.remove(KEY)[0]

    def _boom(key, clean_df, source_name=None):
        raise RuntimeError('prepare exploded')

    with mock.patch.object(dv, 'prepare', _boom):
        with pytest.raises(RuntimeError):
            ds.prepare_import(KEY, _Upload(_csv()))

    assert not sandbox['live'].exists(), 'no half-written file may survive'
    assert _state().get('removed_at'), 'the removal record must stand'
    assert ds.dataset_status(KEY) == 'Removed'


def test_a_schema_rejection_on_a_removed_dataset_does_not_crash(sandbox):
    """The schema gate aborts before backup() is reached; it must still report a
    clean rejection rather than a traceback, and the removal must survive."""
    _seed(sandbox)
    assert dr.remove(KEY)[0]

    with pytest.raises(ds.DatasetError):
        ds.prepare_import(KEY, _Upload('not,the,right,columns\n1,2,3,4\n'))

    assert ds.dataset_status(KEY) == 'Removed'


# ── The full cycle ───────────────────────────────────────────────────────────

def test_remove_import_remove_import_remove_restore(sandbox):
    """remove -> import -> remove -> import -> remove -> restore from snapshot.

    Every step is asserted for success, for the status the card would show, and
    for consistency between the state file and what is actually on disk.
    """
    _seed(sandbox)
    steps = []

    def note(label):
        steps.append((label, ds.dataset_status(KEY),
                      sandbox['live'].is_file(),
                      bool(_state().get('removed_at'))))

    # 1 — remove
    ok, _, snap1 = dr.remove(KEY)
    assert ok and snap1
    note('remove #1')

    # 2 — import into the removed slot
    s = ds.prepare_import(KEY, _Upload(_csv(n_rows=3, temp_base=26.0)))
    assert s['committed'] and s['backup'] is None
    note('import #1')

    # 3 — remove again (the import left something to snapshot this time)
    ok, _, snap2 = dr.remove(KEY)
    assert ok and snap2 and snap2 != snap1
    note('remove #2')

    # 4 — import again
    s = ds.prepare_import(KEY, _Upload(_csv(n_rows=6, temp_base=29.0)))
    assert s['committed'] and s['backup'] is None and s['final_row_count'] == 6
    note('import #2')

    # 5 — remove a third time
    ok, _, snap3 = dr.remove(KEY)
    assert ok and snap3
    note('remove #3')

    # 6 — restore the snapshot taken at step 5
    ok, message = dr.restore(KEY, snap3)
    assert ok, message
    assert 'so this can be undone' not in message, (
        'nothing was overwritten, so no undo snapshot exists to promise')
    note('restore')

    labels = [s[0] for s in steps]
    statuses = dict((s[0], s[1]) for s in steps)
    present = dict((s[0], s[2]) for s in steps)
    removed_flag = dict((s[0], s[3]) for s in steps)

    assert labels == ['remove #1', 'import #1', 'remove #2', 'import #2',
                      'remove #3', 'restore']
    for step in ('remove #1', 'remove #2', 'remove #3'):
        assert statuses[step] == 'Removed', step
        assert present[step] is False, step
        assert removed_flag[step] is True, step
    for step in ('import #1', 'import #2', 'restore'):
        assert statuses[step] != 'Removed', step
        assert statuses[step] != 'Validation Failed', step
        assert present[step] is True, step
        assert removed_flag[step] is False, step

    # The restored file is byte-identical to what was removed at step 5.
    with open(os.path.join(dr.snapshot_dir(KEY), snap3), 'rb') as a, \
            open(sandbox['live'], 'rb') as b:
        assert a.read() == b.read()

    # Every removal left a recoverable copy behind, and the imports added theirs.
    names = [row['filename'] for row in _snapshots()]
    for snap in (snap1, snap2, snap3):
        assert snap in names


def test_restore_is_still_available_after_a_failed_import_cycle(sandbox):
    """The user-facing question: could they get their data back? The removal
    snapshot must still restore cleanly even after an import was attempted."""
    _seed(sandbox)
    with open(sandbox['live'], 'rb') as f:
        original = f.read()
    ok, _, snapshot = dr.remove(KEY)
    assert ok

    ds.prepare_import(KEY, _Upload(_csv(n_rows=2, temp_base=31.0)))
    ok, message = dr.restore(KEY, snapshot)

    assert ok, message
    with open(sandbox['live'], 'rb') as f:
        assert f.read() == original


# ── Other callers of backup() ────────────────────────────────────────────────

@pytest.mark.parametrize('call', [
    lambda: ds.add_row(KEY, {}),
    lambda: ds.edit_row(KEY, 0, {}),
    lambda: ds.delete_row(KEY, 0),
])
def test_record_mutators_report_a_removed_dataset_clearly(sandbox, call):
    """add/edit/delete read the file before backing it up, so they were never
    exposed to the crash — they must keep failing with the readable
    DatasetError rather than a FileNotFoundError."""
    _seed(sandbox)
    assert dr.remove(KEY)[0]

    with pytest.raises(ds.DatasetError):
        call()


def test_remove_refuses_an_already_absent_dataset(sandbox):
    _seed(sandbox)
    assert dr.remove(KEY)[0]

    ok, message, snapshot = dr.remove(KEY)

    assert ok is False and snapshot is None
    assert 'already absent' in message


def test_restore_into_a_removed_dataset_takes_no_safety_snapshot(sandbox):
    """dataset_restore.restore already guarded this path; pin it so the new
    backup() contract cannot quietly change it."""
    _seed(sandbox)
    ok, _, snapshot = dr.remove(KEY)
    assert ok
    before = len(_snapshots())

    ok, message = dr.restore(KEY, snapshot)

    assert ok, message
    assert len(_snapshots()) == before, 'nothing was overwritten to snapshot'
    assert 'saved as' not in message
