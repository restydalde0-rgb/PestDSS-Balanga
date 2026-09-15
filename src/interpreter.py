"""Which Python interpreter launches the app's background tasks.

WHY THIS EXISTS
---------------
ML Management training (app/mlops.py) and Forecast Fit & Backtest
(app/forecast_ops.py) do their work in a child process started as
``[<python>, '-u', <runner script>, ...]``. Both used ``sys.executable`` for
``<python>``. That is only correct when the web app is itself running inside a
Python interpreter, as it is under ``python wsgi.py``. Under uWSGI -- which is
how PythonAnywhere serves the app -- Python is embedded in the uwsgi binary and
``sys.executable`` names that binary. The launch became
``uwsgi -u scripts/run_admin_task.py train_rice``, uwsgi rejected ``-u`` in its
own argument parser, and no Python ran at all:

    /usr/local/bin/uwsgi: invalid option -- 'u'
    getopt_long() error

Nothing in a dev-server test can see this, because there ``sys.executable`` IS
an interpreter.

RESOLUTION ORDER
----------------
1. ``PESTDSS_PYTHON`` -- an explicit operator override, the same shape as
   ``PESTDSS_DB_PATH`` (app/db.py). Returned as given: an operator's choice is
   not second-guessed.
2. ``sys.executable``, when it names a Python interpreter.
3. Derived from the RUNNING interpreter's own build configuration:
   ``sysconfig.get_config_var('BINDIR')`` joined with ``pythonX.Y``,
   ``pythonX`` and ``python`` (plus ``EXE``), first one that exists; then
   ``sys._base_executable``. Both are read live on the host, so the result is
   whatever interpreter this process was built from -- the one whose
   site-packages the web app is already importing scikit-learn from. No path
   is assumed.
4. ``shutil.which('python3')``, then ``shutil.which('python')``.

ONE TEST, NO PLATFORM BRANCH
----------------------------
"Names a Python interpreter" is a single check on the file's basename: does it
start with ``python``? ``python.exe``, ``python3`` and ``python3.13`` pass;
``uwsgi`` does not. That is the actual question -- is the thing running me a
Python? -- and it is the same question on Windows and on Linux.

Two details that are easy to get wrong:

* ``sys._base_executable`` goes through that same check. Under an embedding
  host it is populated from the same value as ``sys.executable``, so trusting
  it as a separate fallback would reintroduce the bug one step later.
* The derived directory is ``BINDIR``, not ``sysconfig.get_path('scripts')``.
  On Windows ``scripts`` is the prefix's ``Scripts`` subdirectory, which
  does not contain ``python.exe``; ``BINDIR`` is the directory the
  interpreter itself was installed to on both platforms, and ``EXE``
  supplies ``.exe`` or nothing.

DESIGN CONSTRAINTS
------------------
Standard library only, and no I/O at import time -- resolution happens when
``resolve()`` is called, at the moment a task is launched. This sits beside
src/paths.py rather than inside it because resolving an interpreter has to touch
the filesystem, which that module's contract rules out.

Every probe is injectable, mirroring ``paths.resolve_versioned_dir(pathmod=)``,
so the uWSGI case can be exercised from a Windows developer machine with no
uwsgi binary present. Production always uses the defaults.
"""
import os
import shutil
import sys
import sysconfig
from collections import namedtuple

#: Environment variable an operator sets to name the interpreter explicitly.
ENV_VAR = 'PESTDSS_PYTHON'

#: How a Resolution was reached. Surfaced on the System Excellence page.
SOURCE_ENVIRONMENT = 'environment'
SOURCE_EXECUTABLE = 'sys.executable'
SOURCE_DERIVED = 'derived'
SOURCE_PATH = 'PATH'
SOURCE_UNRESOLVED = 'unresolved'

#: What a launcher returns to the administrator when nothing resolves.
UNRESOLVED_MESSAGE = ('No Python interpreter could be located to run background '
                      'tasks — set PESTDSS_PYTHON to the interpreter path on '
                      'this host.')

#: ``path`` is None exactly when ``source`` is SOURCE_UNRESOLVED.
Resolution = namedtuple('Resolution', ['path', 'source'])

_DEFAULT = object()


def is_python_interpreter(path, pathmod=os.path):
    """Does ``path`` name a Python interpreter, judged by its basename?"""
    if not path:
        return False
    return pathmod.basename(path).lower().startswith('python')


def _derived_candidates(config_var, version_info, base_executable, pathmod):
    candidates = []
    bindir = config_var('BINDIR')
    if bindir:
        exe = config_var('EXE') or ''
        major, minor = version_info[0], version_info[1]
        for name in (f'python{major}.{minor}', f'python{major}', 'python'):
            candidates.append(pathmod.join(bindir, name + exe))
    if is_python_interpreter(base_executable, pathmod):
        candidates.append(base_executable)
    return candidates


def resolve(*, environ=_DEFAULT, executable=_DEFAULT, base_executable=_DEFAULT,
            config_var=_DEFAULT, version_info=_DEFAULT, exists=_DEFAULT,
            which=_DEFAULT, pathmod=os.path):
    """Resolve the interpreter for a background task. Returns a Resolution.

    Every keyword exists for tests; production calls ``resolve()`` bare.
    """
    environ = os.environ if environ is _DEFAULT else environ
    override = (environ.get(ENV_VAR) or '').strip()
    if override:
        return Resolution(override, SOURCE_ENVIRONMENT)

    executable = sys.executable if executable is _DEFAULT else executable
    if is_python_interpreter(executable, pathmod):
        return Resolution(executable, SOURCE_EXECUTABLE)

    config_var = sysconfig.get_config_var if config_var is _DEFAULT else config_var
    version_info = sys.version_info if version_info is _DEFAULT else version_info
    base_executable = (getattr(sys, '_base_executable', None)
                       if base_executable is _DEFAULT else base_executable)
    exists = os.path.isfile if exists is _DEFAULT else exists
    for candidate in _derived_candidates(config_var, version_info,
                                         base_executable, pathmod):
        if exists(candidate):
            return Resolution(candidate, SOURCE_DERIVED)

    which = shutil.which if which is _DEFAULT else which
    for name in ('python3', 'python'):
        found = which(name)
        if found:
            return Resolution(found, SOURCE_PATH)

    return Resolution(None, SOURCE_UNRESOLVED)
