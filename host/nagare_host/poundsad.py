"""poundsad.status, poundsad.send and the automatic send of a finished job to PoundSad.

PoundSad is a Linux soundboard that, while open, listens on a local UNIX socket; the talking is
done by poundsad_client.py, its reference client copied as-is. Nagare never starts PoundSad: when
it is closed the files simply stay in the output folder.
"""

import logging
import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Protocol

from . import __version__
from .context import Context
from .core_handlers import output_file
from .errors import NOT_FOUND, POUNDSAD_CLOSED, POUNDSAD_REFUSED, TIMEOUT, HostError
from .poundsad_client import IMPORT_TIMEOUT_S, PoundSadClient, PoundSadError, PoundSadNotRunning
from .validation import get_file_name, get_str

log = logging.getLogger(__name__)

DESKTOP_FILE = "soundboard.desktop"
MAX_NAME = 120  # PoundSad cuts longer names: cutting here keeps the clip range visible
CLIENT = f"nagare/{__version__}"
SOURCE = "Nagare"
HELLO_TIMEOUT = 5.0  # seconds after connecting; with the client's 2 s connect, within the SW's 10 s
SEND_TIMEOUT = IMPORT_TIMEOUT_S  # per file: PoundSad answers once its copy is in place

# " [clip 01m23s-02m10s]" before the extension, maybe followed by the " (1)" of a name clash.
_CLIP = re.compile(r" \[clip ((?:\d{1,2}h)?\d{2}m\d{2}s)-((?:\d{1,2}h)?\d{2}m\d{2}s)\](?: \(\d+\))?$")
# What a failed send may raise: a refusal, a socket error, a file name JSON cannot carry.
_FAILURES = (PoundSadError, OSError, UnicodeError)


class _Job(Protocol):
    def update(self, **changes) -> None: ...
    def raise_if_cancelled(self) -> None: ...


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
        raise HostError(NOT_FOUND, "Il file non è più nella cartella di Nagare.")
    try:
        with PoundSadClient() as client:
            sound = _send(client, path, title)
    except _FAILURES as error:
        raise _host_error(error, files=1) from error
    return {"sound": {"name": sound}}


def deliver(ctx: Context, job: _Job, paths: list[Path], title: str | None) -> None:
    """Sends a finished job's files in order on one connection; the outcome goes in job.poundsad.

    PoundSad's failures never raise: the files are in the output folder anyway. Only a cancel does.
    """
    count = len(paths)
    job.update(stage="send", detail="poundsad", progress=0.0)
    if not paths:
        job.update(poundsad={"ok": True, "count": 0})
        return
    try:
        with PoundSadClient() as client:
            for index, path in enumerate(paths):
                job.raise_if_cancelled()
                _send(client, path, title)
                job.update(progress=(index + 1) / count)
    except _FAILURES as error:
        failure = _host_error(error, files=count)
        job.update(poundsad={"ok": False, "error": {"code": failure.code, "message": failure.message}})
        return
    job.update(poundsad={"ok": True, "count": count})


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
    log.debug("PoundSad keeps %s at %s", path.name, sound.get("path"))
    return sound.get("name") if isinstance(sound.get("name"), str) else name


def _host_error(error: Exception, *, files: int) -> HostError:
    """The protocol's error for one of _FAILURES (the checks go from the most specific class)."""
    if isinstance(error, PoundSadNotRunning):
        log.info("PoundSad is closed: %s", error.message)
        where = "il file è rimasto" if files == 1 else "i file sono rimasti"
        return HostError(POUNDSAD_CLOSED, f"PoundSad è chiuso: {where} nella cartella di Nagare.")
    if isinstance(error, PoundSadError) and error.code != "bad_response":
        # A refusal: PoundSad's message is already translated. Unknown codes count as io_error,
        # which needs nothing special here.
        log.warning("PoundSad refused the file: %s", error)
        return HostError(POUNDSAD_REFUSED, error.message.strip() or "PoundSad ha rifiutato il file.")
    if isinstance(error, TimeoutError):
        log.warning("PoundSad did not answer in time: %r", error)
        return HostError(TIMEOUT, "PoundSad non ha risposto in tempo.")
    # bad_response, a dropped connection, a name that cannot be encoded...
    log.warning("cannot talk to PoundSad: %r", error)
    return HostError(POUNDSAD_REFUSED, "Non è stato possibile comunicare con PoundSad.")


def _printable(text: str) -> str:
    # PoundSad drops what is not printable; doing it here (as spaces, so a tab or a line break still
    # separates words) makes the length counted here the final one.
    return " ".join("".join(char if char.isprintable() else " " for char in text).split())


def _shorten(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"
