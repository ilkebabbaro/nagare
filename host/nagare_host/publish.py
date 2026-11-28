"""Moving a finished file from the private work folder into the output folder, and handing it on.

Other apps may write the output folder (Flatpak browsers with xdg-download), so nothing here
follows a link planted there or replaces a file that is already there.
"""

import errno
import itertools
import logging
import os
import shutil
from pathlib import Path
from typing import BinaryIO

from .context import Context
from .errors import NO_SPACE, POUNDSAD_REFUSED, POUNDSAD_UNEXPECTED_MESSAGE, HostError
from .jobs import Job

log = logging.getLogger(__name__)


def publish(source: Path, directory: Path, name: str) -> Path:
    """Moves source to directory/name, or "<stem> (1)<ext>"...: a name that was free a moment ago."""
    stem, ext = Path(name).stem, Path(name).suffix
    for index in itertools.count():
        final = directory / (name if index == 0 else f"{stem} ({index}){ext}")
        try:
            # O_CREAT | O_EXCL claims the name atomically and fails on any existing entry,
            # a symbolic link included, without following it.
            claim = os.fdopen(os.open(final, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644), "wb")
        except FileExistsError:
            continue
        with claim:
            try:
                _move(source, final, claim)
            except BaseException:
                final.unlink(missing_ok=True)
                raise
        return final


def _move(source: Path, final: Path, claim: BinaryIO) -> None:
    try:
        os.replace(source, final)  # a rename replaces only the claimed entry, never a link target
    except OSError as error:
        if error.errno != errno.EXDEV:
            raise
        # Another filesystem: copy into the claimed file through its descriptor, not its name.
        try:
            with open(source, "rb") as data:
                shutil.copyfileobj(data, claim, 1024 * 1024)
            claim.flush()
        except OSError as copy_error:
            if copy_error.errno == errno.ENOSPC:
                raise HostError(NO_SPACE, "Spazio su disco esaurito.") from copy_error
            raise
        source.unlink()


def send_to_poundsad(ctx: Context, job: Job, paths: list[Path], title: str | None) -> None:
    """Hands a job's published files to PoundSad: nothing that goes wrong there fails the job."""
    try:
        from .poundsad import deliver  # here: a broken PoundSad module breaks only the hand-off
        deliver(ctx, job, paths, title)
    except Exception as error:  # deliver itself never raises: an import error, or a bug
        log.error("cannot send job %s to PoundSad", job.id, exc_info=error)
        sent = (job.snapshot()["poundsad"] or {}).get("count") or 0
        job.update(stage="send", detail="poundsad", poundsad={
            "ok": False, "count": sent,
            "error": {"code": POUNDSAD_REFUSED, "message": POUNDSAD_UNEXPECTED_MESSAGE}})
