"""Linux-deployment portability guards (Change 4).

Two defects that are INVISIBLE ON WINDOWS and would silently degrade the app on
the Linux host the project is being deployed to:

1. ``forecast_versions.archive_dir`` is written by ``os.path.relpath``, so rows
   created on Windows carry backslashes. On POSIX, ``os.path.join`` treats
   ``models\\versions\\X`` as a single FILENAME rather than a path, the
   ``commonpath`` containment check fails, and ``get_active_package()`` returns
   None — the approved, backtested MASE panel vanishes with no error, showing
   only "No approved forecast version is active for this scope".

   Windows accepts '/' and '\\' interchangeably at the syscall level, which is
   exactly why the bug cannot be reproduced end-to-end on a Windows developer
   machine. The discriminating tests here therefore drive the resolver with
   ``pathmod=posixpath`` to get TRUE POSIX string semantics on any host.

2. ``src.analytics.sarima_forecast`` imported statsmodels outside any
   try/except and above its own length guard. Two unguarded call sites
   (app/routes.py:1425 via build_all, app/routes.py:1329 via
   build_forecast_modules) meant ANY statsmodels import failure — a missing
   wheel for the deploy environment, a missing system library — returned 500 for
   the WHOLE /analytics page, taking down the approved forecast comparison
   (which does not use statsmodels at all) along with the one exploratory panel
   that actually failed.

Nothing here trains, retrains, runs a pipeline, or touches the live database:
the forecast rows are inserted directly into the throw-away database from
tests/conftest.py and the artifacts are written to the conftest sandbox.
"""
import json
import os
import posixpath
import shutil
import sys

import pytest

from app import forecast_active
from app import forecast_ops as ops
from src import paths as P

TRACK = 'forecast_rice'
CROP = 'Rice'
LABEL = 'forecast_rice_vpytest_portability'

#: A backslash built without escapes, so the intent stays readable everywhere.
BS = chr(92)

#: MASE of the real active Rice package, used as the value that must survive.
PKG_MASE = 0.7491
PKG_FOLDS = 9


# ── Artifact + row helpers ───────────────────────────────────────────────────

def _payload():
    """A minimal but structurally real forecast_output.json.

    Twelve monthly points with 80/95 bounds and a one-year annual rollup — the
    shape app.forecast_active._build/_slice/_horizon_window consume.
    """
    labels = ['%s 2025' % m for m in
              ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
               'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec')]
    point = [12.0, 11.0, 13.0, 15.0, 18.0, 22.0,
             26.0, 28.0, 24.0, 19.0, 15.0, 13.0]
    return {
        'crop': CROP,
        'scope': 'All recorded Rice pests and diseases',
        'method_label': 'Linear Trend with Monthly Seasonality',
        'default_horizon': 12,
        'approved_horizons': [12, 24, 36, 60],
        'generated_at': '2026-09-08T20:05:00',
        'facts': {'coverage_label': '2014-01 – 2024-12', 'n_months': 132,
                  'n_active_months': 132, 'n_zero_months': 0,
                  'total_records': 268},
        'provenance': {'n_real': 2, 'n_synth': 266},
        'forecast': {
            'horizon': 12,
            'hist_labels': ['Dec 2024'], 'hist_values': [14.0],
            'labels': labels,
            'dates': ['2025-%02d-01' % (i + 1) for i in range(12)],
            'point': point,
            'lo80': [v - 3 for v in point], 'hi80': [v + 3 for v in point],
            'lo95': [v - 5 for v in point], 'hi95': [v + 5 for v in point],
            'supports_intervals': True,
        },
        'annual': {'12': [{'year': 2025, 'total': 216, 'mean': 18.0,
                           'peak_month': 'August', 'peak_value': 28,
                           'n_months': 12, 'partial_year': False,
                           'status': 'Demonstration projection',
                           'range_low': 180, 'range_high': 252,
                           'range_label': '180–252',
                           'range_basis': 'test fixture'}]},
        'limitations': ['Test fixture package.'],
    }


def _write_artifact(sandbox_dir):
    """Create <sandbox>/<LABEL>/forecast_output.json, return its repo-relative
    directory spelled with the host's native separator."""
    vdir = os.path.join(str(sandbox_dir), LABEL)
    os.makedirs(vdir, exist_ok=True)
    with open(os.path.join(vdir, 'forecast_output.json'), 'w',
              encoding='utf-8') as f:
        json.dump(_payload(), f)
    repo_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return vdir, os.path.relpath(vdir, repo_root)


@pytest.fixture
def package_row(app, sandbox_dir):
    """Install an ACTIVE Rice forecast row whose archive_dir spelling the test
    chooses, and restore the previous active pointer afterwards.

    A partial unique index (ux_forecast_active) allows only one active row per
    track, so any pre-existing active version is stood down for the duration and
    put back at teardown.
    """
    from app.db import get_db

    vdir, native_rel = _write_artifact(sandbox_dir)

    conn = get_db()
    prev = conn.execute(
        'SELECT id FROM forecast_versions WHERE track = ? AND active = 1',
        (TRACK,)).fetchone()
    prev_id = prev[0] if prev else None
    conn.execute('UPDATE forecast_versions SET active = 0 WHERE track = ?',
                 (TRACK,))
    conn.commit()
    conn.close()

    created = []

    def install(archive_dir):
        """(Re)point the active row at `archive_dir`, exactly as stored."""
        conn = get_db()
        conn.execute('DELETE FROM forecast_versions WHERE version_label = ?',
                     (LABEL,))
        conn.execute(
            """INSERT INTO forecast_versions
               (track, crop, version_label, archive_dir, champion_method,
                dataset_file, dataset_fingerprint, n_valid_folds,
                primary_metric, primary_metric_value, mase, mae, rmse, smape,
                coverage80, coverage95, confidence, validation_status,
                readiness_status, run_status, approval_status,
                activation_status, active)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,
                       'backtested','approved','activated',1)""",
            (TRACK, CROP, LABEL, archive_dir, 'linear_trend',
             'features.csv', 'pytest-fingerprint', PKG_FOLDS,
             'MASE', PKG_MASE, PKG_MASE, 3.71, 4.59, 28.21,
             0.8426, 0.9444, 'Strong', 'passed', 'Ready with Warnings'))
        conn.commit()
        conn.close()
        created.append(LABEL)
        # The package cache keys on (id, label, mtime); a new row id is enough
        # to miss it, but clear explicitly so spelling changes can never be
        # served from a previous case's entry.
        forecast_active.invalidate()

    yield type('PackageRow', (), {
        'install': staticmethod(install),
        'vdir': vdir,
        'native_rel': native_rel,
    })

    conn = get_db()
    conn.execute('DELETE FROM forecast_versions WHERE version_label = ?',
                 (LABEL,))
    if prev_id is not None:
        conn.execute('UPDATE forecast_versions SET active = 1 WHERE id = ?',
                     (prev_id,))
    conn.commit()
    conn.close()
    forecast_active.invalidate()
    shutil.rmtree(vdir, ignore_errors=True)


# ── Part 1a — POSIX path semantics (the discriminating tests) ────────────────
#
# These call the shared resolver with pathmod=posixpath, so they exercise real
# POSIX string behaviour regardless of the host running pytest. This is the only
# way to make the archive_dir bug fail a test on a Windows machine.

POSIX_BASE = '/srv/pestdss'
POSIX_ROOT = '/srv/pestdss/models/versions'
POSIX_LABEL = 'forecast_rice_v20260908_200556'


def test_posix_resolution_accepts_forward_slash_row():
    """REGRESSION GUARD: a row already stored POSIX-style keeps resolving.

    Rows written on a Linux host are correct as-is. Normalisation must not
    disturb them.
    """
    got = P.resolve_versioned_dir(
        POSIX_BASE, 'models/versions/' + POSIX_LABEL, POSIX_ROOT,
        pathmod=posixpath)
    assert got == POSIX_ROOT + '/' + POSIX_LABEL


def test_posix_resolution_accepts_windows_slash_row():
    """THE BUG: a row written on Windows must still resolve on POSIX.

    Without normalisation posixpath.join() yields
    '/srv/pestdss/models\\versions\\<label>' — one filename, not a path — the
    commonpath containment check fails, and the caller returns None. The public
    /analytics MASE panel and admin section 12 both go blank with no error.
    """
    got = P.resolve_versioned_dir(
        POSIX_BASE, 'models' + BS + 'versions' + BS + POSIX_LABEL, POSIX_ROOT,
        pathmod=posixpath)
    assert got == POSIX_ROOT + '/' + POSIX_LABEL, (
        'a Windows-written archive_dir did not resolve under POSIX semantics — '
        'get_active_package() would return None on the Linux host')


def test_posix_resolution_is_spelling_independent():
    """Both spellings must resolve to the SAME absolute directory."""
    fwd = P.resolve_versioned_dir(
        POSIX_BASE, 'models/versions/' + POSIX_LABEL, POSIX_ROOT,
        pathmod=posixpath)
    back = P.resolve_versioned_dir(
        POSIX_BASE, 'models' + BS + 'versions' + BS + POSIX_LABEL, POSIX_ROOT,
        pathmod=posixpath)
    assert fwd == back


@pytest.mark.parametrize('escape', [
    '../../etc',
    '..' + BS + '..' + BS + 'etc',
    'models/versions/../../../etc',
    'models' + BS + 'versions' + BS + '..' + BS + '..' + BS + '..' + BS + 'etc',
])
def test_posix_resolution_still_refuses_traversal(escape):
    """Normalisation must not weaken the containment check.

    It in fact strengthens it: on POSIX a backslash traversal used to be an
    inert filename, and is now recognised as a real escape and refused.
    """
    assert P.resolve_versioned_dir(
        POSIX_BASE, escape, POSIX_ROOT, pathmod=posixpath) is None


def test_posix_resolution_refuses_empty_archive_dir():
    for value in (None, ''):
        assert P.resolve_versioned_dir(
            POSIX_BASE, value, POSIX_ROOT, pathmod=posixpath) is None


# ── Part 1b — end-to-end on the native platform ──────────────────────────────

@pytest.mark.parametrize('spelling', ['posix', 'windows'])
def test_active_package_resolves_both_spellings(package_row, spelling):
    """get_active_package() serves the real MASE for either stored spelling.

    On Windows both already pass (the syscall layer accepts either separator);
    this is the regression guard that the normalisation did not break the native
    path. On Linux the 'windows' case is the one that was returning None.
    """
    rel = package_row.native_rel
    stored = (rel.replace(os.sep, '/') if spelling == 'posix'
              else rel.replace('/', BS).replace(os.sep, BS))
    package_row.install(stored)

    pkg = forecast_active.get_active_package(CROP)
    assert pkg is not None, (
        'archive_dir %r did not resolve — the approved MASE panel would render '
        'as "No approved forecast version is active for this scope"' % stored)
    assert pkg['available'] is True
    assert pkg['primary_metric'] == 'MASE'
    assert pkg['primary_metric_value'] == PKG_MASE
    assert pkg['backtest_folds'] == PKG_FOLDS


@pytest.mark.parametrize('spelling', ['posix', 'windows'])
def test_comparison_summary_carries_mase_for_both_spellings(package_row,
                                                            spelling):
    """The "All Crops" comparison card — what /analytics shows on FIRST load,
    before any crop is picked — must carry the MASE either way."""
    rel = package_row.native_rel
    stored = (rel.replace(os.sep, '/') if spelling == 'posix'
              else rel.replace('/', BS).replace(os.sep, BS))
    package_row.install(stored)

    cmp_ = forecast_active.comparison_summary()
    assert cmp_[CROP]['available'] is True
    assert cmp_[CROP]['primary_metric_value'] == PKG_MASE


# ── Part 1c — write side ─────────────────────────────────────────────────────

def test_rel_to_base_stores_forward_slashes(sandbox_dir):
    """New rows must be written portable, so the read-side normalisation is a
    self-heal for existing rows rather than a permanent crutch."""
    target = os.path.join(str(sandbox_dir), LABEL)
    stored = ops._rel_to_base(target)
    assert BS not in stored, (
        'archive_dir was stored with a Windows separator (%r); this row would '
        'not resolve on the Linux host' % stored)
    assert '/' in stored


def test_repo_rel_roundtrips_through_from_repo_rel():
    """The write-side spelling must survive the read-side normaliser unchanged
    on the host that produced it."""
    native = os.path.join('models', 'versions', POSIX_LABEL)
    stored = native.replace(os.sep, '/')
    assert P.from_repo_rel(stored) == native
    assert P.from_repo_rel(native) == native
    assert P.from_repo_rel('models' + BS + 'versions' + BS + POSIX_LABEL) == native


# ── Part 2 — statsmodels import failure must not take down /analytics ────────

@pytest.fixture
def no_statsmodels(monkeypatch):
    """Make `from statsmodels.tsa.statespace.sarimax import SARIMAX` raise.

    Setting the entry to None is the import system's own "halted" sentinel, so
    this reproduces a genuinely unimportable statsmodels (missing wheel, missing
    system library, blocked binary) without uninstalling anything. Verified to
    raise whether or not the module was imported earlier in the session.
    """
    monkeypatch.setitem(sys.modules,
                        'statsmodels.tsa.statespace.sarimax', None)
    yield


def test_sarima_forecast_degrades_instead_of_raising(no_statsmodels,
                                                     series_good):
    """The engine function itself must return the unavailable shape."""
    from src import analytics
    import pandas as pd

    fut = pd.date_range('2024-01-01', periods=12, freq='MS')
    out = analytics.sarima_forecast(series_good, fut)
    assert out['available'] is False
    assert out.get('reason'), 'no human-readable reason for the unavailability'


def test_analytics_page_renders_without_statsmodels(admin_client,
                                                    no_statsmodels):
    """THE BUG: /analytics must not 500 because one optional panel cannot load.

    Pre-fix this raises ImportError out of src/analytics.py:791, through
    analytics.build_all (app/routes.py:1425) and
    _build_executive_summary (app/routes.py:1329), neither of which is wrapped.
    """
    resp = admin_client.get('/analytics')
    assert resp.status_code == 200, (
        'a statsmodels import failure returned %s for the whole page, taking '
        'down the approved forecast panel that does not use statsmodels at all'
        % resp.status_code)


def test_crop_modules_keeps_real_mase_without_statsmodels(admin_client,
                                                          package_row,
                                                          no_statsmodels):
    """The approved package — the real MASE — is statsmodels-free and must
    survive, while the exploratory SARIMA panel degrades gracefully."""
    package_row.install(package_row.native_rel.replace(os.sep, '/'))

    resp = admin_client.get('/api/analytics/crop-modules?crop=Rice')
    assert resp.status_code == 200, resp.get_data(as_text=True)[:400]
    body = resp.get_json()
    assert body['status'] == 'success'

    pkg = body['package']
    assert pkg is not None, 'the approved package vanished'
    assert pkg['primary_metric_value'] == PKG_MASE
    assert body['package_state'] == 'active'

    sa = (body['forecast'] or {}).get('sarima_forecast') or {}
    assert sa.get('available') is False
    assert sa.get('reason'), 'the panel gives the user no reason'

    # The Trend Direction panel is pure NumPy and must be unaffected.
    lr = (body['forecast'] or {}).get('lr_forecast') or {}
    assert lr.get('available') is True, (
        'the NumPy-only trend projection was collateral damage')


def test_all_crops_comparison_survives_without_statsmodels(admin_client,
                                                           package_row,
                                                           no_statsmodels):
    """Crop = "All Crops" is the default first load and computes nothing
    crop-specific — it must be completely unaffected."""
    package_row.install(package_row.native_rel.replace(os.sep, '/'))

    resp = admin_client.get('/api/analytics/crop-modules?crop=All')
    assert resp.status_code == 200
    body = resp.get_json()
    assert body['comparison'][CROP]['primary_metric_value'] == PKG_MASE
