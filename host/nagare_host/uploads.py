"""A file to convert, received from the extension chunk by chunk, strictly in order."""

import base64
import contextlib
import errno
import os
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

from .errors import NO_SPACE, UPLOAD_INVALID, HostError

_INACTIVE_MESSAGE = "Il caricamento non è più attivo."


def base64_length(raw_bytes: int) -> int:
    """Length of the base64 text for raw_bytes bytes: the longest `data` a chunk may carry."""
    return 4 * ((raw_bytes + 2) // 3)


class Upload:
    """The bytes received so far, in a temporary file readable only by this user.

    Chunks arrive on the reader thread, commit and cancel on others, the watchdog on its own:
    every change of state happens under one lock.
    """

    def __init__(self, directory: Path, size: int, chunk_bytes: int):
        fd, name = tempfile.mkstemp(prefix="upload-", dir=directory)  # created with mode 0600
        self.path = Path(name)
        self.size = size
        self.received = 0
        self._chunk_bytes = chunk_bytes
        self._file = os.fdopen(fd, "wb")
        self._lock = threading.Lock()
        self._last_activity = time.monotonic()
        self._stopped = threading.Event()  # set once complete, discarded or expired

    @property
    def receiving(self) -> bool:
        return not self._stopped.is_set()

    def write(self, offset: int, data: str) -> int:
        """Appends one base64 chunk, which must start at `offset`; returns the bytes received."""
        chunk = _decode(data, self._chunk_bytes)
        with self._lock:
            if self._stopped.is_set():
                raise HostError(UPLOAD_INVALID, _INACTIVE_MESSAGE)
            if offset != self.received:
                raise HostError(UPLOAD_INVALID, "Blocco fuori sequenza.")
            if self.received + len(chunk) > self.size:
                raise HostError(UPLOAD_INVALID, "Il file è più grande del previsto.")
            with _disk_errors():
                self._file.write(chunk)
            self.received += len(chunk)
            self._last_activity = time.monotonic()
            return self.received

    def finish(self) -> None:
        """Closes the file, which must hold exactly `size` bytes."""
        with self._lock:
            if self._stopped.is_set():
                raise HostError(UPLOAD_INVALID, _INACTIVE_MESSAGE)
            if self.received != self.size:
                raise HostError(UPLOAD_INVALID, "Il file non è arrivato per intero.")
            with _disk_errors():
                self._file.close()  # flushes the last buffered bytes
            self._stopped.set()

    def discard(self) -> None:
        """Stops the watchdog, then closes and deletes the file. Safe to call more than once."""
        with self._lock:
            self._stopped.set()
            with contextlib.suppress(OSError):  # a failing flush does not matter: the file goes
                self._file.close()
        self.path.unlink(missing_ok=True)

    def watch(self, idle_seconds: float, on_idle: Callable[[], None]) -> None:
        """Calls on_idle once, on its own thread, if no chunk arrives for idle_seconds."""
        threading.Thread(target=self._watch, args=(idle_seconds, on_idle),
                         name="upload-watchdog", daemon=True).start()

    def _watch(self, idle_seconds: float, on_idle: Callable[[], None]) -> None:
        while True:
            with self._lock:
                if self._stopped.is_set():
                    return
                remaining = self._last_activity + idle_seconds - time.monotonic()
                if remaining <= 0:
                    self._stopped.set()  # decided under the lock: a late chunk or commit is refused
                    break
            self._stopped.wait(remaining)
        on_idle()


def _decode(data: str, limit: int) -> bytes:
    try:
        chunk = base64.b64decode(data, validate=True)
    except ValueError:  # binascii.Error, or a non-ASCII string
        raise HostError(UPLOAD_INVALID, "Blocco non valido.") from None
    # Only the canonical text: Python 3.11 accepts excess padding ("QUJD=") that 3.13 refuses.
    if base64.b64encode(chunk).decode("ascii") != data:
        raise HostError(UPLOAD_INVALID, "Blocco non valido.")
    if not 0 < len(chunk) <= limit:
        raise HostError(UPLOAD_INVALID, "Blocco di dimensione non valida.")
    return chunk


@contextlib.contextmanager
def _disk_errors() -> Iterator[None]:
    try:
        yield
    except OSError as error:
        if error.errno == errno.ENOSPC:
            raise HostError(NO_SPACE, "Spazio su disco esaurito.") from error
        raise
