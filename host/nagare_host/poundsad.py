"""poundsad.status, poundsad.send and the automatic send of a finished job to PoundSad.

PoundSad is a Linux soundboard that, while open, listens on a local UNIX socket; the talking is
done by poundsad_client.py, its reference client copied as-is. Nagare never starts PoundSad: when
it is closed the files simply stay in the output folder.
"""

import contextlib
import logging
import os
import re
import shutil
import socket
import stat
import tempfile
import threading
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Protocol

from . import __version__
from .context import Context
from .core_handlers import output_file
from .errors import NOT_FOUND, POUNDSAD_CLOSED, POUNDSAD_REFUSED, POUNDSAD_UNEXPECTED_MESSAGE, TIMEOUT, HostError
from .poundsad_client import IMPORT_TIMEOUT_S, PoundSadClient, PoundSadError, PoundSadNotRunning
from .validation import get_file_name, get_str

log = logging.getLogger(__name__)

DESKTOP_FILE = "soundboard.desktop"
MAX_NAME = 120  # PoundSad cuts longer names: cutting here keeps the clip range visible
CLIENT = f"nagare/{__version__}"
SOURCE = "Nagare"
HELLO_TIMEOUT = 5.0  # seconds after connecting; with the client's 2 s connect, within the SW's 10 s
SEND_TIMEOUT = IMPORT_TIMEOUT_S  # per file: PoundSad answers once its copy is in place
TURN_POLL = 0.1  # seconds: how often a job waiting for its turn checks for a cancel

GONE_MESSAGE = "Il file non è più nella cartella di Nagare."

# " [clip 01m23s-02m10s]" before the extension, maybe followed by the " (1)" of a name clash.
_CLIP = re.compile(r" \[clip ((?:\d{1,2}h)?\d{2}m\d{2}s)-((?:\d{1,2}h)?\d{2}m\d{2}s)\](?: \(\d+\))?$")
# The folders of an absolute path in a message: "/a/b/" of "/a/b/c.mp3", up to a space; not "e/o".
_FOLDERS = re.compile(r"(?<![\w.~/\\-])(?:/[^\s/]+)*/(?=[^\s/])")
# What a failed send may raise: a refusal, a socket error, a file name JSON cannot carry.
_FAILURES = (PoundSadError, OSError, UnicodeError)
# One file at a time goes to PoundSad, across jobs and manual sends: its 300 s are for the copy.
_turn = threading.Lock()


class _Job(Protocol):
    @property
    def cancelled(self) -> bool: ...
    def update(self, **changes) -> None: ...
    def on_cancel(self, fn: Callable[[], None]) -> Callable[[], None]: ...


def handle_status(ctx: Context, payload: dict) -> dict:
    version, running = None, False
    try:
        with PoundSadClient() as client:
            hello = client.request("hello", timeout=HELLO_TIMEOUT, client=CLIENT)
        running = True
        version = hello.get("app_version") if isinstance(hello.get("app_version"), str) else None
    except PoundSadNotRunning:
        pass
    except (PoundSadError, OSError) as error:
        log.info("PoundSad did not answer hello: %r", error)
    return {"installed": running or is_installed(), "running": running, "version": version}


def handle_send(ctx: Context, payload: dict) -> dict:
    name = get_file_name(payload, "file")
    title = get_str(payload, "title", max_len=300, required=False)
    path = output_file(ctx.config.output_dir, name)
    if path is None or not path.is_file():
        raise HostError(NOT_FOUND, GONE_MESSAGE)
    with _turn, _handed(ctx, path) as handed:
        try:
            with PoundSadClient() as client:
                sound = _send(client, handed, title)
        except _FAILURES as error:
            raise _host_error(error, files=1, paths=(path, handed)) from error
    return {"sound": {"name": sound}}


def deliver(ctx: Context, job: _Job, paths: list[Path], title: str | None) -> None:
    """Sends a finished job's files in order on one connection; the outcome goes in job.poundsad.

    Never raises: the files are in the output folder anyway. A cancel interrupts the file in flight
    (PoundSad may still finish that copy) and skips the others.
    """
    count = len(paths)
    if not paths:
        job.update(stage="send", detail="poundsad", progress=0.0, poundsad={"ok": True, "count": 0})
        return
    job.update(stage="send", detail="poundsad", progress=0.0, poundsad={"ok": None, "count": 0})
    sent, handed_paths = 0, []  # handed_paths: for the messages, which name them
    client = PoundSadClient()
    stop_hook = job.on_cancel(lambda: _interrupt(client))
    try:
        for path in paths:
            if not _wait_turn(job):
                break
            try:
                with _handed(ctx, path) as handed:
                    handed_paths.append(handed)
                    client.connect()  # before the check: a cancel from now on reaches its socket
                    if job.cancelled:
                        break
                    _send(client, handed, title)
            finally:
                _turn.release()
            sent += 1
            job.update(progress=sent / count, poundsad={"ok": None, "count": sent})
        outcome = {"ok": True, "count": count} if sent == count else _canceled(sent)
    except Exception as error:
        outcome = _canceled(sent) if job.cancelled else _failed(error, sent, files=count,
                                                                          paths=paths + handed_paths)
    finally:
        stop_hook()
        client.close()
    job.update(poundsad=outcome)


def sound_name(file_name: str, title: str | None) -> str:
    """The name shown in PoundSad: the title, with the clip range when the file is a clip."""
    stem = _printable(Path(file_name).stem) or _printable(file_name)
    text = _printable(title or "")
    if not text:
        return _shorten(stem, MAX_NAME)
    clip = _CLIP.search(stem)
    suffix = f" · {clip[1]}–{clip[2]}" if clip else ""
    return _shorten(text, MAX_NAME - len(suffix)) + suffix


def is_installed(env: Mapping[str, str] = os.environ) -> bool:
    return any((directory / "applications" / DESKTOP_FILE).is_file() for directory in _data_dirs(env))


def _data_dirs(env: Mapping[str, str]) -> list[Path]:
    """$XDG_DATA_HOME then $XDG_DATA_DIRS, with the defaults of the XDG base directory spec."""
    home = env.get("XDG_DATA_HOME", "")
    dirs = [Path(home) if os.path.isabs(home) else Path(env.get("HOME") or Path.home()) / ".local/share"]
    # Relative entries are invalid for the spec and are ignored.
    dirs += [Path(d) for d in (env.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
             if os.path.isabs(d)]
    return dirs


def _send(client: PoundSadClient, path: Path, title: str | None) -> str:
    name = sound_name(path.name, title)
    log.info("sending %s to PoundSad as %r", path.name, name)
    sound = client.import_file(str(path), name=name, mode="copy", show=False, source=SOURCE,
                               timeout=SEND_TIMEOUT)
    if not isinstance(sound, dict):
        raise PoundSadError("bad_response", f"sound is not an object: {type(sound).__name__}")
    log.debug("PoundSad keeps %s at %s", path.name, sound.get("path"))
    return sound.get("name") if isinstance(sound.get("name"), str) else name


@contextlib.contextmanager
def _handed(ctx: Context, path: Path) -> Iterator[Path]:
    """The path PoundSad gets for path, a file in the output folder, which is not trusted.

    A hard link in a private folder of the work folder: whatever is swapped in the output folder
    later, PoundSad reads this file. Without hard links (another filesystem), the output path
    itself, checked right before sending.
    """
    ctx.config.ensure_dirs()
    private = Path(tempfile.mkdtemp(prefix="poundsad-", dir=ctx.config.work_dir))  # 0700
    try:
        link = private / path.name
        try:
            os.link(path, link, follow_symlinks=False)
        except FileNotFoundError:
            raise HostError(NOT_FOUND, GONE_MESSAGE) from None
        except OSError as error:  # EXDEV, or EPERM where hard links are not supported
            log.info("cannot link %s into the work folder (%s): sending it from the output folder",
                     path.name, os.strerror(error.errno) if error.errno else error)
            link = path
        _require_regular(link)
        yield link
    finally:
        shutil.rmtree(private, ignore_errors=True)


def _require_regular(path: Path) -> None:
    try:
        mode = os.lstat(path).st_mode
    except FileNotFoundError:
        mode = 0
    if not stat.S_ISREG(mode):
        raise HostError(NOT_FOUND, GONE_MESSAGE)


def _wait_turn(job: _Job) -> bool:
    """Takes _turn; False, without it, once the job is canceled."""
    while not _turn.acquire(timeout=TURN_POLL):
        if job.cancelled:
            return False
    if job.cancelled:
        _turn.release()
        return False
    return True


def _interrupt(client: PoundSadClient) -> None:
    """Wakes up a send blocked on PoundSad's answer (run by the canceling thread).

    The client has no API for it: its socket is shut down, which makes the read return at once.
    """
    sock = client._sock  # noqa: SLF001 - poundsad_client.py stays as upstream wrote it
    if sock is not None:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass  # already closed


def _canceled(sent: int) -> dict:
    log.info("send to PoundSad canceled after %d files", sent)
    return {"ok": False, "count": sent, "canceled": True}


def _failed(error: Exception, sent: int, *, files: int, paths: list[Path]) -> dict:
    if isinstance(error, HostError):
        failure = error
    elif isinstance(error, _FAILURES):
        failure = _host_error(error, files=files, paths=paths)
    else:
        log.error("send to PoundSad failed", exc_info=error)
        failure = HostError(POUNDSAD_REFUSED, POUNDSAD_UNEXPECTED_MESSAGE)
    return {"ok": False, "count": sent, "error": {"code": failure.code, "message": failure.message}}


def _host_error(error: Exception, *, files: int, paths=()) -> HostError:
    """The protocol's error for one of _FAILURES (the checks go from the most specific class)."""
    if isinstance(error, PoundSadNotRunning):
        log.info("PoundSad is closed: %s", error.message)
        where = "il file è rimasto" if files == 1 else "i file sono rimasti"
        return HostError(POUNDSAD_CLOSED, f"PoundSad è chiuso: {where} nella cartella di Nagare.")
    if isinstance(error, PoundSadError) and error.code != "bad_response":
        # A refusal: PoundSad's message is already translated. Unknown codes count as io_error,
        # which needs nothing special here.
        log.warning("PoundSad refused the file: %s", error)
        message = strip_paths(error.message, paths).strip()
        return HostError(POUNDSAD_REFUSED, message or "PoundSad ha rifiutato il file.")
    if isinstance(error, TimeoutError):
        log.warning("PoundSad did not answer in time: %r", error)
        return HostError(TIMEOUT, "PoundSad non ha risposto in tempo.")
    # bad_response, a dropped connection, a name that cannot be encoded...
    log.warning("cannot talk to PoundSad: %r", error)
    return HostError(POUNDSAD_REFUSED, "Non è stato possibile comunicare con PoundSad.")


def strip_paths(message: str, known=()) -> str:
    """message with every absolute path reduced to its file name.

    The paths Nagare sent are matched whole, so a name with spaces stays intact; any other path
    loses its folders up to the first space.
    """
    folders = set()
    for path in known:
        for variant in (str(path), os.path.abspath(path), os.path.realpath(path)):
            folders.add(os.path.dirname(variant).rstrip("/") + "/")
    for folder in sorted(folders, key=len, reverse=True):
        if folder != "/":
            message = message.replace(folder, "")
    return _FOLDERS.sub("", message)


def _printable(text: str) -> str:
    # PoundSad drops what is not printable; doing it here (as spaces, so a tab or a line break still
    # separates words) makes the length counted here the final one.
    return " ".join("".join(char if char.isprintable() else " " for char in text).split())


def _shorten(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"
