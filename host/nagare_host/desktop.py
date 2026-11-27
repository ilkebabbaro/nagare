"""Showing files and folders in the desktop's file manager."""

import logging
import subprocess
from pathlib import Path

from . import proc
from .errors import UNSUPPORTED, HostError
from .tools import find_program

log = logging.getLogger(__name__)

_DBUS_TIMEOUT = 15.0  # seconds: D-Bus may have to start the file manager first
_XDG_OPEN_WAIT = 5.0  # seconds before assuming xdg-open stays with the program it started


def reveal(path: Path) -> None:
    """Shows path selected in the file manager, or at least opens the folder holding it."""
    if not _call_file_manager("ShowItems", path):
        _xdg_open(path.parent)


def open_folder(path: Path) -> None:
    if not _call_file_manager("ShowFolders", path):
        _xdg_open(path)


def _call_file_manager(method: str, path: Path) -> bool:
    """Asks the file manager over D-Bus (org.freedesktop.FileManager1); False if nobody answered."""
    gdbus = find_program("gdbus")
    if gdbus is None:
        return False
    # as_uri() percent-encodes quotes and backslashes, so the URI is safe inside the GVariant string.
    args = [gdbus, "call", "--session", "--dest", "org.freedesktop.FileManager1",
            "--object-path", "/org/freedesktop/FileManager1",
            "--method", f"org.freedesktop.FileManager1.{method}", f"['{path.as_uri()}']", '""']
    try:
        result = proc.run_capture(args, timeout=_DBUS_TIMEOUT)
    except (OSError, HostError) as error:
        log.info("no file manager over D-Bus: %s", error)
        return False
    if result.returncode != 0:
        log.info("no file manager over D-Bus: %s", result.stderr)
        return False
    return True


def _xdg_open(folder: Path) -> None:
    xdg_open = find_program("xdg-open")
    if xdg_open is None:
        raise HostError(UNSUPPORTED, "Impossibile aprire la cartella: non trovo un gestore dei file.")
    # xdg-open may stay in the foreground of the program it starts: give it no pipes, and keep it
    # out of proc's registry, so the file manager is never stopped together with the host.
    child = subprocess.Popen([xdg_open, str(folder)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        returncode = child.wait(timeout=_XDG_OPEN_WAIT)
    except subprocess.TimeoutExpired:
        return  # still running: it is showing the folder
    if returncode != 0:
        raise HostError(UNSUPPORTED, "Impossibile aprire la cartella.")
