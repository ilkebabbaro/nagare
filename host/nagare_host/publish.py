"""Moving a finished file from the private work folder into the output folder.

Other apps may write the output folder (Flatpak browsers with xdg-download), so nothing here
follows a link planted there or replaces a file that is already there.
"""

import errno
import itertools
import os
import shutil
from pathlib import Path
from typing import BinaryIO

from .errors import NO_SPACE, HostError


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
