"""One cross-process lock for everything that writes a crop dataset or models/.

WHY A FILE, NOT A threading.Lock
--------------------------------
Every lock this app had was a ``threading.Lock`` (datasets._write_lock,
mlops._lock, forecast_ops._lock), which only serialises threads inside ONE
process. Under uWSGI the app can run as several worker processes, and then
"one training job at a time" and "no import while training" hold only per
worker. A file created with O_CREAT|O_EXCL is exclusive across processes on
every platform, because the operating system -- not Python -- decides who
created it first.

WHAT IT PROTECTS
----------------
Any write to a crop training CSV (rice/mango/eggplant) or to models/: dataset
import, record-level edits, dataset restore/remove, training, evaluation, model
restore, model removal. The weather dataset feeds no model and is exempt.

It closes two concrete holes that existed before it:
  * the dataset fingerprint recorded for a training run used to be taken when
    the run FINISHED; an import landing mid-run was stored against a model
    trained on the previous file, so the model read "Current" while it was
    stale. (Stage 2 additionally moved the capture to the START of the run --
    mlops._launch -- so the two no longer depend on the lock alone.)
  * forecast_ops._ml_busy_conflict keyed on a task attribute no task has set
    since the Feature Engineering task was removed, so it could never fire.

STALENESS -- AND THE WINDOWS TRAP
---------------------------------
A holder refreshes ``heartbeat_at`` every HEARTBEAT_SECONDS while it works. A
lock is stale when its heartbeat is older than STALE_AFTER, or when it was
written on this host by a process that is provably dead. The liveness probe is
per-platform on purpose: on POSIX ``os.kill(pid, 0)`` merely checks, but on
Windows CPython implements ``os.kill`` with TerminateProcess -- "checking" a pid
that way KILLS it. psutil is not a dependency, so Windows uses ctypes
(OpenProcess + GetExitCodeProcess). Anything that cannot be determined is
treated as ALIVE: a lock is never broken on a guess.
"""
import json
import os
import socket
import uuid
from datetime import datetime

from src import paths as P

#: The lock file. Module-level so tests can redirect it (tests/conftest.py).
LOCK_PATH = os.path.join(P.MODELS_DIR, '_pipeline.lock')

#: How often a long-running holder refreshes its heartbeat.
HEARTBEAT_SECONDS = 30

#: A lock whose heartbeat is older than this is stale (20 missed heartbeats).
STALE_AFTER = 10 * 60

#: Every purpose a holder may declare. Shown in refusal messages.
PURPOSES = {
    'import':          'importing a dataset',
    'record_edit':     'editing dataset records',
    'dataset_restore': 'restoring a dataset',
    'dataset_remove':  'removing a dataset',
    'train':           'training a model',
    # Phase 4 Stage 3: the forecast phase of an upload-triggered pipeline. Its
    # own purpose so a refusal during that phase says what is happening NOW
    # rather than showing the 'import' or 'train' label the run started with.
    'forecast':        'forecasting',
    'evaluate':        'evaluating a model',
    'model_restore':   'restoring a model version',
    'model_remove':    'removing a model',
    'forecast_remove': 'removing a forecast',
}

#: Managed datasets that feed a model. Writes to anything else are unlocked.
LOCKED_DATASETS = frozenset(P.CROP_TABLE_FILE)            # rice, mango, eggplant

_TIME_FMT = '%Y-%m-%dT%H:%M:%S'


class PipelineBusy(Exception):
    """The lock is held by someone else. ``holder`` is its parsed contents."""

    def __init__(self, holder):
        self.holder = holder or {}
        super().__init__(describe(self.holder))


def describe(holder):
    """Plain-language refusal, safe to flash."""
    if not holder:
        return ('Another operation is in progress. Wait for it to finish; '
                'nothing was changed.')
    what = PURPOSES.get(holder.get('purpose'), 'another operation')
    crop = holder.get('crop')
    who = holder.get('owner') or 'another administrator'
    when = (holder.get('started_at') or '').replace('T', ' ')
    return ('%s is in progress%s (started %s by %s). Wait for it to finish, '
            'then try again. Nothing was changed.'
            % (what[0].upper() + what[1:],
               ' for %s' % crop.title() if crop else '',
               when or 'recently', who))


def _now():
    return datetime.now().strftime(_TIME_FMT)


def _current_user():
    """The signed-in administrator, when called inside a request."""
    try:
        from flask import g, has_request_context
        if has_request_context() and getattr(g, 'user', None):
            return g.user['username']
    except Exception:                                          # noqa: BLE001
        pass
    return 'system'


def _read():
    try:
        with open(LOCK_PATH, 'r', encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        # Exists but unreadable (mid-write, truncated). Report it as held with
        # no detail: never treat a lock we cannot read as free.
        return {}


def _write_atomic(path, payload):
    tmp = '%s.%s.tmp' % (path, uuid.uuid4().hex[:8])
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(payload, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


# -- process liveness --------------------------------------------------------

def _pid_alive(pid):
    """True / False when certain, None when it cannot be determined.

    NEVER os.kill on Windows: CPython's os.kill there calls TerminateProcess.
    """
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return None
    if pid <= 0:
        return None
    if os.name == 'nt':
        return _pid_alive_windows(pid)
    try:
        os.kill(pid, 0)                   # POSIX: signal 0 only checks
    except ProcessLookupError:
        return False
    except PermissionError:
        return True                       # exists, owned by someone else
    except OSError:
        return None
    return True


def _pid_alive_windows(pid):
    try:
        import ctypes
        from ctypes import wintypes
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        ERROR_INVALID_PARAMETER = 87      # no such process
        kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel32.OpenProcess.restype = wintypes.HANDLE
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION,
                                      False, pid)
        if not handle:
            return (False if ctypes.get_last_error() == ERROR_INVALID_PARAMETER
                    else None)            # e.g. access denied: can't tell
        try:
            code = wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return None
            return code.value == STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    except Exception:                                          # noqa: BLE001
        return None


def is_stale(holder, now=None):
    """Heartbeat too old, or a provably-dead process on this host."""
    if not holder:
        return False                      # unreadable: treat as held
    now = now or datetime.now()
    try:
        beat = datetime.strptime(holder.get('heartbeat_at')
                                 or holder.get('started_at'), _TIME_FMT)
    except (TypeError, ValueError):
        beat = None
    if beat is not None and (now - beat).total_seconds() > STALE_AFTER:
        return True
    if holder.get('host') == socket.gethostname():
        return _pid_alive(holder.get('pid')) is False
    return False


# -- public API ----------------------------------------------------------------

def status():
    """The current holder's record, or None when free (stale counts as free)."""
    holder = _read()
    if holder is None or is_stale(holder):
        return None
    return holder


def acquire(purpose, crop=None, owner=None):
    """Take the lock. Returns a token for release()/heartbeat().

    Raises PipelineBusy when it is held and not stale. A stale lock is moved
    aside to ``_pipeline.lock.stale-<time>`` (kept for the record, never
    silently deleted) and acquisition is retried exactly once.
    """
    if purpose not in PURPOSES:
        raise ValueError('unknown lock purpose %r' % purpose)
    token = uuid.uuid4().hex
    record = {'version': 1, 'token': token, 'purpose': purpose, 'crop': crop,
              'owner': owner or _current_user(), 'host': socket.gethostname(),
              'pid': os.getpid(), 'started_at': _now(), 'heartbeat_at': _now()}
    os.makedirs(os.path.dirname(LOCK_PATH), exist_ok=True)
    for attempt in (1, 2):
        try:
            fd = os.open(LOCK_PATH, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            holder = _read()
            if attempt == 1 and holder is not None and is_stale(holder):
                try:
                    os.replace(LOCK_PATH, '%s.stale-%s' % (
                        LOCK_PATH, datetime.now().strftime('%Y%m%d_%H%M%S')))
                except OSError:
                    pass
                continue
            raise PipelineBusy(holder)
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(record, f)
            f.flush()
            os.fsync(f.fileno())
        return token
    raise PipelineBusy(_read())


def release(token):
    """Remove the lock only if `token` still owns it. Returns True if removed."""
    holder = _read()
    if not holder or holder.get('token') != token:
        return False
    try:
        os.remove(LOCK_PATH)
        return True
    except FileNotFoundError:
        return False


def relabel(token, purpose, crop=None):
    """Change what a held lock SAYS it is doing. Returns True if rewritten.

    Token-checked and atomic, exactly like release() and heartbeat(): a caller
    that no longer owns the lock cannot rewrite it.

    WHY THIS EXISTS
    A dataset import hands its lock straight to the training run it starts
    (app/admin.dataset_import), so one lock covers both phases and no window
    opens between them for another write to slip through. But `purpose` is what
    describe() turns into the refusal message everyone else sees -- so without
    this, anyone refused during the training phase would be told "Importing a
    dataset is in progress", which stopped being true minutes ago and badly
    understates how long they should expect to wait. The lock should say what is
    happening now, not what started it.
    """
    if purpose not in PURPOSES:
        raise ValueError('unknown lock purpose %r' % purpose)
    holder = _read()
    if not holder or holder.get('token') != token:
        return False
    holder['purpose'] = purpose
    if crop is not None:
        holder['crop'] = crop
    holder['heartbeat_at'] = _now()
    try:
        _write_atomic(LOCK_PATH, holder)
        return True
    except OSError:
        return False


def heartbeat(token):
    """Refresh heartbeat_at if `token` still owns the lock."""
    holder = _read()
    if not holder or holder.get('token') != token:
        return False
    holder['heartbeat_at'] = _now()
    try:
        _write_atomic(LOCK_PATH, holder)
        return True
    except OSError:
        return False


class held:
    """``with held('record_edit', crop='rice'):`` -- acquire, run, release.

    Raises PipelineBusy on entry when busy. Pass ``token=`` to run inside a
    lock the caller already holds (a later stage hands an import's lock to the
    training it starts); then nothing is acquired or released here.
    """

    def __init__(self, purpose, crop=None, owner=None, token=None):
        self.purpose, self.crop, self.owner = purpose, crop, owner
        self.given = token
        self.token = None

    def __enter__(self):
        if self.given:
            holder = _read()
            if not holder or holder.get('token') != self.given:
                raise PipelineBusy(holder)
            return self.given
        self.token = acquire(self.purpose, self.crop, self.owner)
        return self.token

    def __exit__(self, *exc):
        if self.token:
            release(self.token)
        return False
