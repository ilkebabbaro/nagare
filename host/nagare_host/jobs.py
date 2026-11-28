"""Jobs: downloads and conversions, their state and events, the worker pools that run them."""

import functools
import logging
import secrets
import subprocess
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from .config import Limits
from .errors import INTERNAL, INTERNAL_MESSAGE, NOT_FOUND, Cancelled, HostError
from .proc import terminate, terminate_all

log = logging.getLogger(__name__)

KINDS = ("download", "convert")
QUEUED, RUNNING, DONE, ERROR, CANCELED = "queued", "running", "done", "error", "canceled"
FINAL_STATUSES = (DONE, ERROR, CANCELED)

_FIELDS = frozenset({"title", "stage", "detail", "progress", "speed", "eta", "file", "files", "poundsad"})
# Changes the UI must show at once; progress, speed and eta are throttled.
_IMMEDIATE_FIELDS = frozenset({"title", "stage", "detail", "file", "files", "poundsad"})
EVENT_INTERVAL = 0.25  # seconds: at most 4 progress events per second per job
SHUTDOWN_GRACE = 1.0  # seconds: Chromium kills the host 2 s after closing the pipe


class Job:
    """One download or conversion, shared by its worker, the request threads and the reader."""

    def __init__(self, job_id: str, kind: str, title: str, status: str, emit: Callable[[dict], None]):
        self.id = job_id
        self.kind = kind
        self.data: dict = {}
        self._emit = emit
        self._lock = threading.Lock()
        self._state = {"title": title, "status": status, "stage": None, "detail": None,
                       "progress": None, "speed": None, "eta": None, "file": None, "files": [],
                       "poundsad": None, "error": None}
        self._created_at = self._updated_at = _now_ms()
        self._last_event = 0.0
        self._cancelled = False
        self._submitted = False
        self._started = False  # taken by a pool worker
        self._processes: set[subprocess.Popen] = set()
        self._cleanups: list[Callable[[], None]] | None = []  # None once they have run
        self._cancel_hooks: list[Callable[[], None]] = []

    def update(self, **changes) -> None:
        unknown = changes.keys() - _FIELDS
        if unknown:
            raise ValueError(f"unknown job fields: {', '.join(sorted(unknown))}")
        if "files" in changes:
            changes["files"] = list(changes["files"])  # snapshots share it: never the caller's list
        with self._lock:
            if self._state["status"] in FINAL_STATUSES:
                return  # a late progress line must not reopen a finished job
            changed = {key: value for key, value in changes.items() if self._state[key] != value}
            if not changed:
                return
            self._state.update(changed)
            self._updated_at = _now_ms()
            if changed.keys() & _IMMEDIATE_FIELDS or time.monotonic() - self._last_event >= EVENT_INTERVAL:
                self._emit_locked()

    def snapshot(self) -> dict:
        with self._lock:
            return self._snapshot_locked()

    @property
    def cancelled(self) -> bool:
        return self._cancelled

    def raise_if_cancelled(self) -> None:
        if self._cancelled:
            raise Cancelled()

    def attach(self, proc: subprocess.Popen) -> None:
        with self._lock:
            if not self._cancelled:
                self._processes.add(proc)
                return
        terminate(proc)  # canceled while the process was starting

    def detach(self, proc: subprocess.Popen) -> None:
        with self._lock:
            self._processes.discard(proc)

    def on_cancel(self, fn: Callable[[], None]) -> Callable[[], None]:
        """Runs fn once when the job is canceled, or right away if it already is; returns its remover.

        For work that terminating processes cannot reach, such as a blocking socket read. fn runs in
        the canceling thread, outside the job's lock, after cancelled has become true.
        """
        with self._lock:
            if not self._cancelled:
                self._cancel_hooks.append(fn)
                return functools.partial(self._remove_cancel_hook, fn)
        _call_each([fn], "cancel hook")
        return _nothing

    def add_cleanup(self, fn: Callable[[], None]) -> None:
        with self._lock:
            if self._cleanups is not None:
                self._cleanups.append(fn)
                return
        _run_cleanups([fn])  # the job has already ended: clean up right away

    def _remove_cancel_hook(self, fn: Callable[[], None]) -> None:
        with self._lock:
            if fn in self._cancel_hooks:
                self._cancel_hooks.remove(fn)

    # The methods below belong to JobManager.

    def _announce(self) -> None:
        with self._lock:
            self._emit_locked()

    def _mark_submitted(self) -> bool:
        """Queues the job for a worker; False when it has already ended (e.g. canceled while uploading)."""
        with self._lock:
            if self._state["status"] in FINAL_STATUSES:
                return False
            if self._submitted:
                raise RuntimeError(f"job {self.id} submitted twice")
            self._submitted = True
            if self._state["status"] != QUEUED:  # an upload-phase job waits for a worker too
                self._set_status_locked(QUEUED)
            return True

    def _mark_started(self) -> bool:
        """Called by the worker; False when the job was canceled while queued."""
        with self._lock:
            if self._cancelled or self._state["status"] in FINAL_STATUSES:
                return False
            self._started = True
            self._set_status_locked(RUNNING)
            return True

    def _request_cancel(self) -> tuple[bool, list[subprocess.Popen]]:
        """Flags the job and runs its cancel hooks; returns whether it must end now (no worker runs
        it) and the processes to stop."""
        with self._lock:
            if self._state["status"] in FINAL_STATUSES:
                return False, []
            self._cancelled = True
            hooks, self._cancel_hooks = self._cancel_hooks, []
            finish_now, processes = not self._started, list(self._processes)
        _call_each(hooks, "cancel hook")
        return finish_now, processes

    def _finish(self, status: str, error: HostError | None = None) -> None:
        """Ends the job exactly once: final state, then the cleanups, then the final event."""
        with self._lock:
            if self._state["status"] in FINAL_STATUSES:
                return
            self._state.update(status=status, speed=None, eta=None,
                               error=None if error is None else {"code": error.code, "message": error.message})
            self._updated_at = _now_ms()
            cleanups, self._cleanups = self._cleanups, None
        _run_cleanups(cleanups)
        # Emitted after the cleanups: once the UI sees the job ended, its temporary files are gone.
        with self._lock:
            self._emit_locked()

    def _set_status_locked(self, status: str) -> None:
        self._state["status"] = status
        self._updated_at = _now_ms()
        self._emit_locked()

    def _snapshot_locked(self) -> dict:
        return {"id": self.id, "kind": self.kind, **self._state,
                "createdAt": self._created_at, "updatedAt": self._updated_at}

    def _emit_locked(self) -> None:
        # Emitting under the job's lock keeps its events in order: the final one is always last.
        self._last_event = time.monotonic()
        self._emit(self._snapshot_locked())


class JobManager:
    """Creates jobs, runs them in bounded worker pools, cancels them."""

    def __init__(self, emit: Callable[[dict], None], limits: Limits):
        self._emit = emit
        self._lock = threading.Lock()
        self._jobs: dict[str, Job] = {}
        self._closed = False
        self._pools = {
            "download": ThreadPoolExecutor(limits.download_workers, thread_name_prefix="download"),
            "convert": ThreadPoolExecutor(limits.convert_workers, thread_name_prefix="convert"),
        }

    def create(self, kind: str, title: str, *, status: str = QUEUED) -> Job:
        if kind not in KINDS or status not in (QUEUED, RUNNING):
            raise ValueError(f"invalid job kind {kind!r} or status {status!r}")
        job = Job("j" + secrets.token_hex(6), kind, title, status, self._emit)
        with self._lock:
            if self._closed:
                raise HostError(INTERNAL, "Nagare si sta chiudendo.")
            self._jobs[job.id] = job
        job._announce()  # a queued job is visible before a worker takes it
        return job

    def submit(self, job: Job, work: Callable[[Job], None], *, pool: str) -> None:
        executor = self._pools[pool]
        if not job._mark_submitted():
            return
        try:
            executor.submit(self._run, job, work)
        except RuntimeError:  # the pools are shut down: the host is exiting
            job._finish(CANCELED)

    def fail(self, job: Job, error: HostError) -> None:
        job._finish(ERROR, error)

    def get(self, job_id: str) -> Job:
        with self._lock:
            job = self._jobs.get(job_id)
        if job is None:
            raise HostError(NOT_FOUND, "Attività non trovata.")
        return job

    def cancel(self, job_id: str) -> None:
        job = self.get(job_id)
        finish_now, processes = job._request_cancel()
        if finish_now:
            job._finish(CANCELED)
        for process in processes:
            terminate(process)

    def shutdown(self) -> None:
        """Cancels every job, stops every child process and waits until all cleanups have run."""
        with self._lock:
            self._closed = True
            jobs = list(self._jobs.values())
        for job in jobs:
            finish_now, _ = job._request_cancel()  # the processes go with terminate_all below
            if finish_now:
                job._finish(CANCELED)
        # One deadline for all children, in-flight requests such as a probe included.
        terminate_all(grace=SHUTDOWN_GRACE)
        for executor in self._pools.values():
            executor.shutdown(wait=True)

    def _run(self, job: Job, work: Callable[[Job], None]) -> None:
        if not job._mark_started():
            return  # canceled while queued: cancel() has already ended it
        try:
            work(job)
        except Exception as error:
            job._finish(*_failure(job, error))
        else:
            job._finish(DONE)


def _failure(job: Job, error: Exception) -> tuple[str, HostError | None]:
    """Final status of a job whose work raised: a cancellation wins over the error it caused."""
    if job.cancelled or isinstance(error, Cancelled):
        return CANCELED, None
    if isinstance(error, HostError):
        return ERROR, error
    log.error("job %s failed", job.id, exc_info=error)
    return ERROR, HostError(INTERNAL, INTERNAL_MESSAGE)


def _run_cleanups(cleanups: list[Callable[[], None]]) -> None:
    _call_each(list(reversed(cleanups)), "job cleanup")


def _call_each(fns: list[Callable[[], None]], what: str) -> None:
    for fn in fns:
        try:
            fn()
        except Exception:
            log.exception("%s failed", what)


def _nothing() -> None:
    pass


def _now_ms() -> int:
    return time.time_ns() // 1_000_000
