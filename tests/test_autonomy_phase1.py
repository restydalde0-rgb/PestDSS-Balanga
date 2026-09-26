"""Phase 1 autonomy-hardening regression tests.

Covers the three operational defects fixed in this phase:

  1. Analytics caches were cleared on only ONE of the two module objects that
     src/analytics.py is loaded under, so Forecast Model Management served
     pre-mutation data until Flask was restarted.
  2. Rice dataset preparation regenerated models/pest_categories.pkl and
     models/pest_label_map.pkl — artifacts the DEPLOYED classifier reads at
     inference time — turning a data operation into a production model mutation.
  3. A rejected import left the dataset permanently reported as
     'Validation Failed' even though the file in use was never touched.

SAFETY
------
Every mutation in this module happens against a COPY of a dataset inside pytest's
tmp_path, reached by monkeypatching app.datasets' path constants. The live CSVs,
the live models/ artifacts and the live predictions.db are only ever READ.
`deployed_artifacts` hashes the real models/ files before and after the sandbox
import specifically to prove they were not written.
"""
import hashlib
import io
import os
import pathlib
import re
import shutil
import sys
import tempfile

import pandas as pd
import pytest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODELS_DIR = os.path.join(REPO_ROOT, 'models')
LIVE_RICE_CSV = os.path.join(REPO_ROOT, 'data', 'processed', 'features.csv')

#: Artifacts the deployed Rice classifier depends on. A dataset operation must
#: not write ANY of these.
DEPLOYED_RICE_ARTIFACTS = (
    'pest_model.pkl', 'severity_model.pkl', 'pest_categories.pkl',
    'pest_label_map.pkl', 'feature_cols.pkl', 'severity_thresholds.pkl',
)


def _sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(65536), b''):
            h.update(chunk)
    return h.hexdigest()


class _Upload:
    """Minimal stand-in for a Werkzeug FileStorage (prepare_import reads
    `.stream` only)."""

    def __init__(self, text, filename='upload.csv'):
        self.stream = io.BytesIO(text.encode('utf-8'))
        self.filename = filename


# ── Fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture
def tmp_path():
    """Module-local replacement for pytest's builtin tmp_path.

    pytest's default basetemp is ``%TEMP%/pytest-of-<user>``, which this
    environment refuses to create (the account name contains a space and the
    directory is ACL-protected — WinError 5).

    Created under the repo root rather than %TEMP% because app.datasets calls
    ``os.path.relpath(dataset_path, BASE_DIR)``, which raises on Windows when
    the two paths sit on different drives — the same constraint conftest.py
    documents for the forecast sandbox.
    """
    path = pathlib.Path(tempfile.mkdtemp(prefix='_pytest_phase1_',
                                         dir=REPO_ROOT))
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


@pytest.fixture
def deployed_artifacts():
    """Hashes of the live Rice model artifacts, captured before the test."""
    return {name: _sha256(os.path.join(MODELS_DIR, name))
            for name in DEPLOYED_RICE_ARTIFACTS
            if os.path.exists(os.path.join(MODELS_DIR, name))}


@pytest.fixture
def rice_sandbox(tmp_path, monkeypatch):
    """A writable COPY of the Rice dataset, with app.datasets pointed at it.

    Returns a namespace with the sandbox path so tests can assert on bytes.
    """
    from app import datasets as ds

    sandbox_csv = tmp_path / 'features.csv'
    shutil.copy2(LIVE_RICE_CSV, sandbox_csv)

    monkeypatch.setitem(ds.DATASETS['rice'], 'path', str(sandbox_csv))
    monkeypatch.setattr(ds, 'BACKUP_ROOT', str(tmp_path / 'backups'))
    monkeypatch.setattr(ds, 'STATE_DIR', str(tmp_path / 'state'))
    return sandbox_csv


@pytest.fixture
def changed_rice_csv():
    """A VALID Rice upload whose pest vocabulary differs from the deployed one.

    Dropping a pest class is the exact scenario that used to corrupt inference:
    it shrinks pest_categories.pkl while the deployed Decision Tree still emits
    the old class ids. Returns (csv_text, dropped_pest).
    """
    df = pd.read_csv(LIVE_RICE_CSV, dtype=str, keep_default_na=False)
    pests = sorted(df['Pest'].unique())
    assert len(pests) > 2, 'fixture needs a multi-class Rice dataset'
    dropped = pests[0]
    kept = df[df['Pest'] != dropped]
    # Keep it small but still multi-class and non-empty for every kept pest.
    sample = kept.groupby('Pest', group_keys=False).head(25)
    assert len(sample) > 0
    return sample.to_csv(index=False), dropped


# ── 1. Cache invalidation reaches BOTH module objects ─────────────────────────

def _load_both_analytics():
    """Import src/analytics.py under both names and return the two objects."""
    src_path = os.path.join(REPO_ROOT, 'src')
    if src_path not in sys.path:
        sys.path.insert(0, src_path)
    if REPO_ROOT not in sys.path:
        sys.path.insert(0, REPO_ROOT)
    import analytics                       # noqa: F401  (module 'analytics')
    from src import analytics as src_analytics
    return analytics, src_analytics


def test_analytics_is_loaded_under_two_distinct_module_objects():
    """The defect's precondition. If this ever fails because the imports were
    unified, the cache helper still works — but this test documents why it
    exists."""
    top, src_mod = _load_both_analytics()
    assert top is not src_mod, (
        'analytics and src.analytics unexpectedly resolved to one object; '
        'the alias list in app/cache_invalidation.py can be simplified.')
    assert sys.modules.get('analytics') is top
    assert sys.modules.get('src.analytics') is src_mod


@pytest.mark.parametrize('attr', ['_crop_records_cache',
                                  '_crop_provenance_cache',
                                  '_weather_hum_cache'])
def test_clear_analytics_caches_clears_every_alias(attr):
    from app import cache_invalidation

    top, src_mod = _load_both_analytics()
    setattr(top, attr, ['stale-top'])
    setattr(src_mod, attr, ['stale-src'])

    touched = cache_invalidation.clear_analytics_caches()

    assert getattr(top, attr) is None
    assert getattr(src_mod, attr) is None, (
        f'src.analytics.{attr} survived invalidation — Forecast Management '
        'would keep serving pre-mutation data until Flask restarts')
    assert touched >= 2


def test_dataset_mutation_clears_both_caches_without_restart(rice_sandbox):
    """End-to-end: the public entry point app.datasets uses must leave BOTH
    copies empty, so the next read re-parses from disk in the same process."""
    from app import datasets as ds

    top, src_mod = _load_both_analytics()
    for mod in (top, src_mod):
        mod._crop_records_cache = ['stale']
        mod._crop_provenance_cache = {'stale': True}
        mod._weather_hum_cache = {1: 99.9}

    ds._invalidate_caches()

    for mod, label in ((top, 'analytics'), (src_mod, 'src.analytics')):
        assert mod._crop_records_cache is None, f'{label} records cache stale'
        assert mod._crop_provenance_cache is None, f'{label} provenance stale'
        assert mod._weather_hum_cache is None, f'{label} humidity cache stale'


def test_model_cache_invalidation_clears_crop_artifact_cache():
    from app import cache_invalidation

    src_path = os.path.join(REPO_ROOT, 'src')
    if src_path not in sys.path:
        sys.path.insert(0, src_path)
    import predict_crops

    predict_crops._CACHE['sentinel.pkl'] = object()
    cache_invalidation.invalidate_model_caches()
    assert predict_crops._CACHE == {}


# ── 2. Rice preparation must not touch deployed classifier artifacts ──────────

def test_rice_import_does_not_mutate_deployed_artifacts(
        deployed_artifacts, rice_sandbox, changed_rice_csv):
    """A–C–D of the required proof: snapshot, import a valid CHANGED Rice
    dataset, deployed artifact hashes unchanged, dataset marked for retraining."""
    from app import datasets as ds

    csv_text, dropped = changed_rice_csv
    assert deployed_artifacts, 'expected deployed Rice artifacts to exist'

    summary = ds.prepare_import('rice', _Upload(csv_text))

    assert summary['committed'] is True
    assert summary['final_row_count'] > 0

    # C — every deployed artifact is byte-identical.
    for name, before in deployed_artifacts.items():
        after = _sha256(os.path.join(MODELS_DIR, name))
        assert after == before, (
            f'models/{name} was rewritten by a DATASET import — dataset '
            'preparation must never mutate deployed model artifacts')

    # The prepared sandbox file really did change its pest vocabulary, so this
    # was a genuine test of the hazard and not a no-op import.
    prepared = pd.read_csv(rice_sandbox)
    assert dropped not in set(prepared['Pest'].unique())

    # D — the dataset now asks to be retrained.
    assert ds.dataset_status('rice') == 'Ready to Retrain'


def test_rice_prepared_labels_are_deterministic_and_self_consistent(
        rice_sandbox, changed_rice_csv):
    """The prepared file must carry an encoding that training can reproduce
    exactly — alphabetical over the file's own pest values."""
    from app import datasets as ds

    csv_text, _dropped = changed_rice_csv
    ds.prepare_import('rice', _Upload(csv_text))

    prepared = pd.read_csv(rice_sandbox)
    expected = {p: i for i, p in enumerate(sorted(prepared['Pest'].unique()))}
    actual = {p: int(v.iloc[0]) for p, v in
              prepared.groupby('Pest')['pest_label']}
    assert actual == expected

    # And the deterministic rule the trainer uses agrees, so training the
    # prepared file reproduces this mapping.
    sys.path.insert(0, os.path.join(REPO_ROOT, 'src'))
    import feature_engineering as fe
    _df, pest_map, _cats = fe.derive_pest_labels(prepared)
    assert pest_map == expected


def test_derive_features_writes_no_model_artifact(deployed_artifacts):
    """The pure transform used by dataset preparation is side-effect free."""
    sys.path.insert(0, os.path.join(REPO_ROOT, 'src'))
    import feature_engineering as fe

    df = pd.read_csv(LIVE_RICE_CSV, dtype=str, keep_default_na=False).head(50)
    for col in ('tempmax', 'tempmin', 'humidity', 'Month', 'severity'):
        df[col] = pd.to_numeric(df[col], errors='coerce')

    out = fe.derive_features(df)

    assert 'pest_label' in out.columns and 'temp_range' in out.columns
    for name, before in deployed_artifacts.items():
        assert _sha256(os.path.join(MODELS_DIR, name)) == before, (
            f'feature_engineering.derive_features wrote models/{name}')


def test_dataset_preparation_declares_no_artifact_side_effects():
    """Rice must no longer be in SELF_PERSISTS — the flag that declared
    'prepare() writes model artifacts'."""
    from app import dataset_validation as dv
    assert 'rice' not in dv.SELF_PERSISTS


def test_deployed_rice_artifacts_are_internally_consistent():
    """E — the live model and its label mapping still agree with each other.

    Read-only: this is the invariant the old prepare() could silently break.
    """
    import joblib

    cats = list(joblib.load(os.path.join(MODELS_DIR, 'pest_categories.pkl')))
    pest_model = joblib.load(os.path.join(MODELS_DIR, 'pest_model.pkl'))
    feature_cols = list(joblib.load(os.path.join(MODELS_DIR, 'feature_cols.pkl')))

    assert cats, 'pest_categories.pkl is empty'
    assert max(int(c) for c in pest_model.classes_) < len(cats), (
        'the deployed pest model can emit a class id with no name in '
        'pest_categories.pkl — inference would raise or mislabel')
    assert pest_model.n_features_in_ == len(feature_cols)

    pmap = joblib.load(os.path.join(MODELS_DIR, 'pest_label_map.pkl'))
    assert {v: k for k, v in pmap.items()} == dict(enumerate(cats)), (
        'pest_label_map.pkl and pest_categories.pkl disagree')


def test_training_owns_the_label_artifacts():
    """run_training must be the thing that writes the encoder artifacts, so a
    model and its label mapping are always produced together. Static check —
    this test never trains."""
    import inspect
    sys.path.insert(0, os.path.join(REPO_ROOT, 'src'))
    import train_model

    source = inspect.getsource(train_model.run_training)
    assert 'save_label_artifacts' in source
    assert 'derive_pest_labels' in source


# ── 3. A rejected import must not condemn the active dataset ─────────────────

def test_failed_schema_import_leaves_active_dataset_valid(rice_sandbox):
    from app import datasets as ds

    before_bytes = rice_sandbox.read_bytes()

    with pytest.raises(ds.DatasetError):
        ds.prepare_import('rice', _Upload('not,the,right,columns\n1,2,3\n'))

    # The active file was never touched...
    assert rice_sandbox.read_bytes() == before_bytes
    # ...so it must not be reported as invalid.
    assert ds.dataset_status('rice') != 'Validation Failed'

    meta = ds.get_meta('rice')
    assert meta['import_failed'] is True, 'the rejected upload must be reported'
    assert meta['import_error']
    assert meta['active_file_problem'] is None


def test_failed_row_validation_import_leaves_active_dataset_valid(rice_sandbox):
    """Every row rejected → nothing committed, and the live dataset is fine."""
    from app import datasets as ds

    cols = ds.DATASETS['rice']['expected_columns']
    bad = pd.DataFrame([{c: '' for c in cols} for _ in range(3)])
    bad['Pest'] = 'Not A Real Pest'
    before_bytes = rice_sandbox.read_bytes()

    summary = ds.prepare_import('rice', _Upload(bad.to_csv(index=False)))

    assert summary['committed'] is False
    assert summary['rows_rejected'] == 3
    assert rice_sandbox.read_bytes() == before_bytes
    assert ds.dataset_status('rice') != 'Validation Failed'
    assert ds.get_meta('rice')['import_failed'] is True


def test_successful_import_clears_the_failed_attempt_banner(
        rice_sandbox, changed_rice_csv):
    from app import datasets as ds

    with pytest.raises(ds.DatasetError):
        ds.prepare_import('rice', _Upload('wrong,columns\n1,2\n'))
    assert ds.get_meta('rice')['import_failed'] is True

    csv_text, _ = changed_rice_csv
    ds.prepare_import('rice', _Upload(csv_text))

    assert ds.get_meta('rice')['import_failed'] is False
    assert ds.dataset_status('rice') == 'Ready to Retrain'


def test_status_still_reports_a_genuinely_broken_active_dataset(rice_sandbox):
    """The fix must not hide real problems: if the file IN USE is off-contract,
    the status is still 'Validation Failed'."""
    from app import datasets as ds

    rice_sandbox.write_text('a,b,c\n1,2,3\n', encoding='utf-8')
    assert ds.dataset_status('rice') == 'Validation Failed'
    assert ds.get_meta('rice')['active_file_problem']

    rice_sandbox.write_text(
        ','.join(ds.DATASETS['rice']['expected_columns']) + '\n',
        encoding='utf-8')
    assert ds.dataset_status('rice') == 'Validation Failed', 'empty file'


def test_rejection_history_is_preserved(rice_sandbox):
    """A rejected upload must remain auditable: summary + rejected-rows report."""
    from app import datasets as ds

    cols = ds.DATASETS['rice']['expected_columns']
    bad = pd.DataFrame([{c: '' for c in cols} for _ in range(2)])
    bad['Pest'] = 'Nonsense Pest'
    ds.prepare_import('rice', _Upload(bad.to_csv(index=False)))

    state = ds.read_state('rice')
    assert state['last_import_status'] == 'Validation Failed'
    assert state['summary']['rows_rejected'] == 2

    meta = ds.get_meta('rice')
    assert meta['rejected_file']
    assert ds.rejected_path('rice', meta['rejected_file']) is not None


# ── 4. Status language appears immediately, without a restart ────────────────

def test_crop_dataset_mutation_marks_needs_retraining_in_process(rice_sandbox,
                                                                 changed_rice_csv):
    """'Needs Retraining' must be visible from the same process that imported."""
    from app import datasets as ds
    from app import mlops

    csv_text, _ = changed_rice_csv
    ds.prepare_import('rice', _Upload(csv_text))

    assert ds.dataset_status('rice') == 'Ready to Retrain'
    assert mlops.model_status('rice') == 'Needs Retraining'
    assert mlops.training_readiness()['rice']['needs_retrain'] is True


def test_dataset_change_does_not_auto_train_or_auto_backtest(rice_sandbox,
                                                             changed_rice_csv):
    """Retraining and backtesting stay intentional administrator actions."""
    from app import datasets as ds
    from app import mlops, forecast_ops

    csv_text, _ = changed_rice_csv
    ds.prepare_import('rice', _Upload(csv_text))

    assert mlops.get_status()['running'] is False
    assert forecast_ops.get_status()['running'] is False


# ── 5. No user-facing message tells anyone to open a terminal ────────────────

# Patterns that INSTRUCT somebody to leave the app for a shell.
#
# Deliberately phrase-based, not name-based: naming a pipeline module is
# legitimate documentation (templates/about.html carries an architecture table
# of every CRISP-DM module and what it does, which the panel expects). What is
# forbidden is telling a user or administrator to *run* one.
_INSTRUCTION_PATTERNS = (
    re.compile(r'\b(run|execute|launch|invoke)\b[^.]{0,60}?\.py', re.I),
    re.compile(r'\bpython[ \t]+[\w./\\-]+\.py', re.I),
    re.compile(r'\b(command line|command prompt|terminal window|'
               r'open a terminal|in your terminal|in the terminal)\b', re.I),
)

_TAG_RE = re.compile(r'<[^>]+>')


def _visible_text(html):
    """Approximate the text a user actually reads, so an instruction split by
    markup (``Run <code>run_pipeline.py</code>``) is still caught."""
    return _TAG_RE.sub(' ', html)


def _offending(text):
    return [p.pattern for p in _INSTRUCTION_PATTERNS if p.search(text)]


def test_no_template_instructs_the_user_to_run_a_script():
    templates_dir = os.path.join(REPO_ROOT, 'templates')
    problems = []
    for root, _dirs, names in os.walk(templates_dir):
        for name in names:
            if not name.endswith('.html'):
                continue
            path = os.path.join(root, name)
            with open(path, 'r', encoding='utf-8') as f:
                hits = _offending(_visible_text(f.read()))
            if hits:
                problems.append(f'{os.path.relpath(path, REPO_ROOT)}: {hits}')
    assert not problems, 'terminal instructions in rendered templates: ' + \
                         '; '.join(problems)


def test_missing_model_errors_point_at_the_admin_ui(tmp_path, monkeypatch):
    """The exception text that reaches the /predict page must name an in-system
    action, not a script."""
    sys.path.insert(0, os.path.join(REPO_ROOT, 'src'))
    import predict
    import predict_crops

    empty = tmp_path / 'models'
    empty.mkdir()

    monkeypatch.setattr(predict, 'MODELS_DIR', str(empty))
    with pytest.raises(FileNotFoundError) as exc:
        predict._load_models()
    assert not _offending(str(exc.value))
    assert 'ML Management' in str(exc.value)

    monkeypatch.setattr(predict_crops, 'MODELS_DIR', str(empty))
    monkeypatch.setattr(predict_crops, '_CACHE', {})
    with pytest.raises(FileNotFoundError) as exc:
        predict_crops._load('mango_pest_rf.pkl')
    assert not _offending(str(exc.value))
    assert 'ML Management' in str(exc.value)


def test_pipeline_errors_shown_in_the_ml_console_point_at_the_admin_ui(
        tmp_path, monkeypatch):
    """train/evaluate messages land in the admin's live log console."""
    sys.path.insert(0, os.path.join(REPO_ROOT, 'src'))
    import train_model
    import evaluate_model

    monkeypatch.setattr(train_model, 'PROCESSED_DIR', str(tmp_path))
    with pytest.raises(FileNotFoundError) as exc:
        train_model.load_features()
    assert not _offending(str(exc.value))

    # evaluate_model has no module-level MODELS_DIR any more: it resolves its
    # directory per call, so a candidate run can evaluate its own package
    # instead of the deployed one. Redirected through that same mechanism.
    monkeypatch.setenv('PESTDSS_MODELS_OUT', str(tmp_path))
    with pytest.raises(FileNotFoundError) as exc:
        evaluate_model._load_artifacts()
    assert not _offending(str(exc.value))
    assert 'ML Management' in str(exc.value)


def test_predict_route_error_string_has_no_script_instruction():
    """The literal fallback in app/routes.py."""
    with open(os.path.join(REPO_ROOT, 'app', 'routes.py'), 'r',
              encoding='utf-8') as f:
        source = f.read()
    assert 'run run_pipeline.py' not in source
    # ML Management was folded into Dataset Management, where an import or
    # restore retrains the model automatically.
    assert 'Dataset Management and import or restore the Rice dataset' in source


# ── Guard: this module never wrote to the live tree ──────────────────────────

def test_live_rice_dataset_untouched_by_this_module(deployed_artifacts):
    """Belt-and-braces: the real features.csv still parses with the contract."""
    from app import datasets as ds

    df = pd.read_csv(LIVE_RICE_CSV, dtype=str, keep_default_na=False, nrows=5)
    # DATASETS['rice']['path'] is monkeypatched per-test, so read the contract.
    assert list(df.columns) == ds.DATASETS['rice']['expected_columns']
    assert deployed_artifacts, 'deployed artifacts must still be present'
