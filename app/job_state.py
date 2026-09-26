"""A background job slot that every worker process can see.

THE BUG THIS CLOSES
-------------------
app.mlops and app.forecast_ops each keep their job slot -- "is a run going,
which one, what did the last one end with" -- in a module-level dict. Under
uWSGI the app can run as several worker processes (app/pipeline_lock.py says
so in its first paragraph), and a module-level dict exists once PER PROCESS.

So the request that pressed "Train" landed on worker A, which started the run
and marked ITS dict running. The page then polled /admin/ml/status once a
second, and any poll answered by worker B read B's dict: not running, no
result. The page took "not running" to mean "just finished", found no result
to show, and reported the run as failed -- with an empty console, because B
did not know where the log was either. Worker A meanwhile finished the run
correctly, and a reload a minute later (served by A) showed the candidate
waiting for approval. The run never failed; the page was asking the wrong
process.

pipeline_view.py already stopped trusting the dict for exactly this reason
("mlops._job is per worker process under uWSGI"). This module gives the job
slot itself the same treatment.

THE DESIGN
----------
The owning process keeps its in-memory dict exactly as before -- it is still
the working copy, and every existing reader inside that process keeps working
-- and MIRRORS every change to a small JSON file beside the pipeline lock.
Readers call merged(): the in-memory copy when this process owns a live run or
knows something newer, otherwise the file.

WHEN THE OWNER DIES
-------------------
A file that says "running" outlives the process that wrote it. If that were the
end of it, a worker killed mid-run (a web-app reload, a memory reaper) would
leave every page reporting "running" forever -- the old stuck-slot bug, now
shared by every process instead of one. So the owner refreshes `heartbeat_ts`
every HEARTBEAT_SECONDS from a daemon thread, which dies with the process. A
"running" record whose heartbeat is older than STALE_AFTER is reported as
INTERRUPTED: not running, and a last result that says plainly that the run
stopped before it finished.

No PID liveness probe, deliberately: web workers are not guaranteed to share a
PID namespace, and a probe that wrongly reports a live worker as dead would
announce a false interruption -- the very class of false report this module
exists to remove. A heartbeat only goes quiet when its process has stopped.
"""
import json
import os
import threading
import time
import uuid

#: How often the owning process refreshes the record while a run is live.
HEARTBEAT_SECONDS = 10

#: A "running" record whose heartbeat is older than this is an interrupted run.
#: Twelve missed heartbeats: a live process never misses that many.
STALE_AFTER = 120

#: The status a stale run is reported with. Not 'Failed': nothing is known to
#: have gone wrong with the run itself, only that its process stopped.
STATUS_INTERRUPTED = 'Interrupted'

INTERRUPTED_DETAIL = (
    'The process running this job stopped before it finished (for example, '
    'the web app was reloaded or restarted during the run). Nothing was '
    'activated: the deployed model is unchanged. Start the run again.')

#: Carried into a synthesised result so it still names the run it describes.
_IDENTITY_KEYS = ('task', 'track', 'label', 'log_path', 'started_by', 'run_id',
                  'version_dir')


def new_run_id():
    return uuid.uuid4().hex


def read(path):
    """The shared record, or None when absent or unreadable.

    Unreadable counts as absent here, unlike the pipeline lock (which treats an
    unreadable lock as held). This file only REPORTS; the lock is what refuses
    overlapping writes. A reader that cannot parse it falls back to its own
    in-memory copy, which is exactly what it reported before this module.
    """
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def write(path, state):
    """Atomically replace the shared record. True on success; never raises.

    Never raising matters: this is called from inside the job slot's own lock
    and from the worker's finally. A full disk must cost the page its
    cross-process view, not strand the slot.
    """
    tmp = '%s.%s.tmp' % (path, uuid.uuid4().hex[:8])
    try:
        os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(state, f, default=str)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        return True
    except (OSError, TypeError, ValueError):
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False


def is_stale(state, now=None):
    """A 'running' record whose owner has stopped refreshing it."""
    if not state or not state.get('running'):
        return False
    beat = state.get('heartbeat_ts') or state.get('updated_ts')
    try:
        beat = float(beat)
    except (TypeError, ValueError):
        return True                      # running, with no heartbeat at all
    return ((now if now is not None else time.time()) - beat) > STALE_AFTER


def interrupted(state):
    """The record a stale run is reported as: finished, with a plain reason."""
    out = dict(state)
    result = {k: state.get(k) for k in _IDENTITY_KEYS if k in state}
    result.update({'status': STATUS_INTERRUPTED,
                   'detail': INTERRUPTED_DETAIL,
                   'finished_at': None,
                   'interrupted': True})
    out.update({'running': False, 'phase': None, 'last_result': result})
    return out


def merged(local, disk, now=None):
    """What any process should report for this job slot.

    `local` is this process's in-memory slot (a copy), `disk` the shared
    record. In order:

      1. This process owns a live run -> its own copy. Nothing is fresher.
      2. No usable shared record -> its own copy (the pre-existing behaviour).
      3. The shared record is not newer than its own copy -> its own copy.
         A tie goes local on purpose: the owner's copy and the record it wrote
         are the same state, and the owner's copy is the one its code mutates.
      4. The shared record says running but its owner stopped beating ->
         reported as interrupted, never as running forever.
      5. Otherwise -> the shared record: another process knows more.
    """
    if local.get('running'):
        return local
    if not disk:
        return local
    if (_ts(disk.get('updated_ts')) or 0) <= (_ts(local.get('updated_ts')) or 0):
        return local
    if disk.get('running') and is_stale(disk, now):
        return interrupted(disk)
    return dict(disk)


def _ts(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def start_heartbeat(beat, interval=None):
    """Call ``beat()`` every `interval` seconds until it returns False.

    A daemon thread, so it dies with its process -- which is the whole point:
    a heartbeat that outlived its process would keep a dead run looking alive.
    `interval` is read at each tick when not given, so tests can shorten
    HEARTBEAT_SECONDS without waiting out a long sleep first.
    """
    def _loop():
        while True:
            time.sleep(interval if interval is not None else HEARTBEAT_SECONDS)
            try:
                if not beat():
                    return
            except Exception:                                   # noqa: BLE001
                return

    t = threading.Thread(target=_loop, daemon=True, name='job-heartbeat')
    t.start()
    return t
