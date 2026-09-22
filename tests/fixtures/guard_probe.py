"""Inner session for tests/test_live_guard_positive_control.py. NOT a test module.

Its name does not match test_*.py, so a normal run never collects it; the
positive-control test runs it in its own pytest subprocess, where the real
tests/conftest.py -- and therefore the real live-file guard -- applies to it.

With GUARD_PROBE_DIR set, the one test here creates that directory under the
live models/versions/ and writes one file into it, then deliberately leaves it
behind: the guard only looks at the session's end, so the directory must still
exist then. The outer test removes it once this session has exited.

Without GUARD_PROBE_DIR it writes nothing, which is the clean baseline.
"""
import os
import pathlib

import pytest

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]
VERSIONS = REPO_ROOT / 'models' / 'versions'


def test_probe():
    name = os.environ.get('GUARD_PROBE_DIR')
    if name is None:
        return                              # clean baseline: touch nothing
    if not os.environ.get('GUARD_PROBE_OUTER'):
        pytest.skip('only runs inside the positive-control subprocess')
    target = VERSIONS / name
    assert target.parent == VERSIONS and not target.exists()
    target.mkdir()
    (target / 'run.log').write_text('guard positive control\n', encoding='utf-8')
