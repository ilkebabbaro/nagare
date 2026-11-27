"""Child processes: no shell, never on the protocol channel, stopped as a whole process group."""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import threading
import time
import weakref
from collections import deque
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO, TYPE_CHECKING

from .errors import TIMEOUT, HostError

if TYPE_CHECKING:
    from .jobs import Job

log = logging.getLogger(__name__)

STDERR_TAIL_LINES = 50
# Lines are read in bounded pieces, so memory stays bounded whatever a child prints.
_MAX_STDOUT_LINE = 1024 * 1024
_MAX_STDERR_LINE = 8 * 1024

# Every child still referenced somewhere, so the host can stop them all when it exits.
_children: weakref.WeakSet[subprocess.Popen] = weakref.WeakSet()
_children_lock = threading.Lock()


def spawn(args: Sequence[str], *, cwd: Path | None = None) -> subprocess.Popen[bytes]:
    """Starts a child with its own pipes, in a new session so it leads its own process group."""
    child = subprocess.Popen(
        list(args),
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,  # lets terminate() reach helpers too: yt-dlp runs ffmpeg
        close_fds=True,
    )
    with _children_lock:
        _children.add(child)
    return child


def terminate(proc: subprocess.Popen, *, grace: float = 3.0) -> None:
    """SIGTERM to the child's process group, then SIGKILL if the child outlives `grace` seconds."""
    _stop([proc], grace)


def terminate_all(*, grace: float = 1.0) -> None:
    """Stops every child still running, all against one deadline: the host is exiting."""
    with _children_lock:
        children = list(_children)
    _stop(children, grace)


def _stop(children: Iterable[subprocess.Popen], grace: float) -> None:
    # Only unreaped children are signalled: once reaped, their group id may belong to someone else.
    running = [child for child in children if child.poll() is None]
    for child in running:
        _signal_group(child, signal.SIGTERM)
    deadline = time.monotonic() + grace
    for child in running:
        try:
            child.wait(timeout=max(0.0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            _signal_group(child, signal.SIGKILL)


def _signal_group(child: subprocess.Popen, signum: int) -> None:
    try:
        os.killpg(child.pid, signum)  # the child's pid is its group id (start_new_session)
    except ProcessLookupError:
        pass  # the whole group is already gone


@dataclass(frozen=True)
class Captured:
    returncode: int
    stdout: bytes
    stderr: str


def run_capture(args: Sequence[str], *, timeout: float, max_stdout: int = 64 * 1024**2) -> Captured:
    """Runs a child to completion; HostError(TIMEOUT) if it takes longer than `timeout` seconds.

    A child printing more than `max_stdout` bytes is stopped, so the caller sees a failed returncode.
    """
    child = spawn(args)
    stderr = _Tail(child.stderr)
    stdout = _Collector(child, max_stdout)
    try:
        returncode = child.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        terminate(child)
        raise HostError(TIMEOUT, "L'operazione ha richiesto troppo tempo.") from None
    return Captured(returncode, stdout.result(), stderr.text())


@dataclass(frozen=True)
class Streamed:
    returncode: int
    stderr_tail: str  # last ~50 lines of stderr


def run_streaming(job: Job, args: Sequence[str], on_line: Callable[[str], None], *,
                  cwd: Path | None = None) -> Streamed:
    """Runs a child for `job`, calling on_line for each stdout line; canceling the job stops the child."""
    child = spawn(args, cwd=cwd)
    stderr = _Tail(child.stderr)
    job.attach(child)
    try:
        with child.stdout as pipe:
            while raw := pipe.readline(_MAX_STDOUT_LINE):
                on_line(raw.decode("utf-8", "replace").rstrip("\r\n"))
        returncode = child.wait()
    except BaseException:
        terminate(child)  # on_line failed: the child must not keep running unobserved
        raise
    finally:
        job.detach(child)
    return Streamed(returncode, stderr.text())


class _Tail:
    """Drains a pipe on a thread, keeping only its last lines, so the child never blocks on a full pipe."""

    def __init__(self, pipe: IO[bytes]):
        self._lines: deque[str] = deque(maxlen=STDERR_TAIL_LINES)
        self._thread = threading.Thread(target=self._drain, args=(pipe,), daemon=True)
        self._thread.start()

    def _drain(self, pipe: IO[bytes]) -> None:
        with pipe:
            while raw := pipe.readline(_MAX_STDERR_LINE):
                # splitlines() also breaks on \r, which ffmpeg uses to redraw its status line.
                text = raw.decode("utf-8", "replace")
                self._lines.extend(line for line in text.splitlines() if line.strip())

    def text(self) -> str:
        self._thread.join()
        return "\n".join(self._lines)


class _Collector:
    """Reads a child's stdout on a thread, stopping the child once it exceeds `limit` bytes."""

    def __init__(self, child: subprocess.Popen, limit: int):
        self._chunks: list[bytes] = []
        self._thread = threading.Thread(target=self._read, args=(child, limit), daemon=True)
        self._thread.start()

    def _read(self, child: subprocess.Popen, limit: int) -> None:
        size = 0
        with child.stdout as pipe:
            while chunk := pipe.read1(64 * 1024):
                size += len(chunk)
                if size > limit:
                    log.warning("%s printed more than %d bytes: stopped", child.args[0], limit)
                    terminate(child)
                    return
                self._chunks.append(chunk)

    def result(self) -> bytes:
        self._thread.join()
        return b"".join(self._chunks)
