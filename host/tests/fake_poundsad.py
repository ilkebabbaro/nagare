"""A stand-in for PoundSad's import socket (soundboard/import_server.py upstream), for the tests.

Same socket path, permissions, framing, checks, error codes, id echo and ordering as the real
server, without Qt: hello is answered at once by the connection's thread, while imports go to a
single worker thread and are answered when their copy is in place (so responses may come out of
order). The messages are Italian, like a PoundSad with an Italian interface. Failures can be
switched on to exercise the client: a refusal, a slow copy, a dropped connection, a reply that is
not JSON, a success whose "sound" is not an object, a slow hello.

As a process, for manual end-to-end checks (SIGINT or SIGTERM stops it):

    python3 host/tests/fake_poundsad.py --runtime-dir DIR --sound-dir DIR
"""

import argparse
import errno
import itertools
import json
import os
import signal
import socket
import stat
import struct
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

if __package__ in (None, ""):  # run as a script: make nagare_host importable
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nagare_host.poundsad_client import MAX_LINE, PROTOCOL_VERSION, socket_path  # noqa: E402

APP_NAME = "PoundSad"
MAX_BYTES = 4 * 1024 ** 3
MAX_PENDING = 32
MAX_NAME_CHARS = 120
MAX_SOURCE_CHARS = 40
MODES = ("copy", "move", "link")
OPS = ("hello", "import")
# What PoundSad's config.SUPPORTED_MEDIA_EXTS is expected to hold: audio plus video containers.
EXTENSIONS = frozenset({".3gp", ".aac", ".aif", ".aiff", ".avi", ".flac", ".m4a", ".m4v", ".mka", ".mkv",
                        ".mov", ".mp3", ".mp4", ".mpeg", ".mpg", ".oga", ".ogg", ".ogv", ".opus", ".wav",
                        ".weba", ".webm", ".wma", ".wmv"})
FAILURES = (None, "refuse", "close", "garbage", "malformed")


class RequestError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class _Conn:
    def __init__(self, sock: socket.socket):
        self.sock = sock
        self.alive = True
        self._lock = threading.Lock()

    def send(self, obj: dict) -> None:
        self.send_raw(json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\n")

    def send_raw(self, data: bytes) -> None:
        with self._lock:
            if not self.alive:
                return
            try:
                self.sock.sendall(data)
            except OSError:
                self.alive = False

    def drop(self) -> None:
        with self._lock:
            self.alive = False
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass


class FakePoundSad:
    """Listens on the import socket of the current $XDG_RUNTIME_DIR (or ``path``)."""

    def __init__(self, sound_dir: Path, *, version: str = "0.1.0", path: str | None = None,
                 max_bytes: int = MAX_BYTES):
        self.sound_dir = Path(sound_dir)
        self.version = version
        self.path = path if path is not None else socket_path()
        self.max_bytes = max_bytes
        # Knobs for the tests, read when each request arrives.
        self.failure: str | None = None       # one of FAILURES, for imports
        self.refusal = ("io_error", "Impossibile salvare il file: errore simulato")
        self.fail_from = 0                    # the first imports that still succeed
        self.import_delay = 0.0               # seconds before an import is answered
        self.delay_from = 0                   # the first imports answered without the delay
        self.hello_delay = 0.0
        # What happened, for the tests' assertions.
        self.requests: list[dict] = []
        self.sounds: list[dict] = []
        self.received: list[dict] = []        # each import's path as found when it arrived
        self.arrivals = threading.Semaphore(0)  # released once per import that arrives
        self.most_pending = 0                 # the most imports ever waiting at once
        self.connections = 0
        self._imports = itertools.count()
        self._listener: socket.socket | None = None
        self._conns: set[_Conn] = set()
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="fake-poundsad")
        self._pending = 0
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> "FakePoundSad":
        if not self.path:
            raise RuntimeError("no usable $XDG_RUNTIME_DIR")
        directory = os.path.dirname(self.path)
        os.makedirs(directory, mode=0o700, exist_ok=True)
        os.chmod(directory, 0o700)
        if os.path.lexists(self.path):
            os.unlink(self.path)  # tests always start from a dead socket
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listener.bind(self.path)
        os.chmod(self.path, 0o600)
        listener.listen(16)
        listener.settimeout(0.1)
        self._listener = listener
        self._spawn(self._accept_loop)
        return self

    def stop(self) -> None:
        """Like PoundSad quitting: the socket file is removed and connections are dropped."""
        if self._stop.is_set():
            return
        self._stop.set()
        for thread in self._threads[:1]:  # the accept loop owns the listener
            thread.join(5)
        if self._listener is not None:
            self._listener.close()
        try:
            os.unlink(self.path)
        except OSError:
            pass
        with self._lock:
            conns = list(self._conns)
        for conn in conns:
            conn.drop()
        self._pool.shutdown(wait=True, cancel_futures=True)
        for thread in self._threads[1:]:
            thread.join(5)

    def __enter__(self) -> "FakePoundSad":
        return self.start()

    def __exit__(self, *exc) -> None:
        self.stop()

    def _spawn(self, target, *args) -> None:
        thread = threading.Thread(target=target, args=args, daemon=True)
        self._threads.append(thread)
        thread.start()

    def _accept_loop(self) -> None:
        while not self._stop.is_set():
            try:
                sock, _ = self._listener.accept()
            except TimeoutError:
                continue
            except OSError:
                return
            if _peer_uid(sock) != os.getuid():
                sock.close()
                continue
            sock.settimeout(None)
            conn = _Conn(sock)
            with self._lock:
                self._conns.add(conn)
                self.connections += 1
            self._spawn(self._serve, conn)

    def _serve(self, conn: _Conn) -> None:
        buf = bytearray()
        try:
            while conn.alive:
                try:
                    chunk = conn.sock.recv(65536)
                except OSError:
                    break
                if not chunk:
                    break
                buf.extend(chunk)
                while b"\n" in buf:
                    raw, _, rest = bytes(buf).partition(b"\n")
                    buf[:] = rest
                    if raw.strip():
                        self._handle_line(conn, raw)
                    if not conn.alive:
                        return
                if len(buf) > MAX_LINE:
                    conn.send(_error(None, RequestError("bad_request", "Richiesta troppo lunga (oltre 64 KiB)")))
                    conn.drop()
                    return
        finally:
            conn.alive = False
            with self._lock:
                self._conns.discard(conn)
            conn.sock.close()

    # ------------------------------------------------------------------ requests
    def _handle_line(self, conn: _Conn, raw: bytes) -> None:
        rid = None
        try:
            try:
                msg = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                raise RequestError("bad_request", "La richiesta non è un JSON valido") from None
            if not isinstance(msg, dict):
                raise RequestError("bad_request", "La richiesta non è un oggetto JSON")
            self.requests.append(msg)
            rid = msg.get("id")
            if rid is not None and (isinstance(rid, bool) or not isinstance(rid, (str, int))):
                rid = None
                raise RequestError("bad_request", "Campo non valido «id»")
            v = msg.get("v")
            if v != PROTOCOL_VERSION or isinstance(v, bool):
                raise RequestError("unsupported_version", f"Versione del protocollo non supportata: {v!r} "
                                   f"(questo {APP_NAME} parla la {PROTOCOL_VERSION})")
            op = msg.get("op")
            if op == "hello":
                time.sleep(self.hello_delay)
                conn.send(self._hello(rid))
            elif op == "import":
                self._start_import(conn, rid, msg)
            else:
                raise RequestError("unknown_op", f"Operazione sconosciuta: {op!r}")
        except RequestError as err:
            conn.send(_error(rid, err))

    def _hello(self, rid) -> dict:
        out = {"v": PROTOCOL_VERSION, "ok": True, "op": "hello", "app": APP_NAME,
               "app_version": self.version, "protocol": PROTOCOL_VERSION, "ops": list(OPS),
               "modes": list(MODES), "extensions": sorted(EXTENSIONS),
               "max_bytes": self.max_bytes, "max_line": MAX_LINE}
        if rid is not None:
            out["id"] = rid
        return out

    def _start_import(self, conn: _Conn, rid, msg: dict) -> None:
        if self._stop.is_set():
            raise RequestError("shutting_down", f"{APP_NAME} si sta chiudendo")
        path = msg.get("path")
        if not isinstance(path, str) or not path or "\0" in path:
            raise RequestError("bad_request", "Campo non valido «path»")
        if not os.path.isabs(path):
            raise RequestError("bad_request", f"Il percorso deve essere assoluto: {path}")
        mode = msg.get("mode", "copy")
        if mode not in MODES:
            raise RequestError("bad_request", "Campo non valido «mode»")
        if not isinstance(msg.get("show", False), bool):
            raise RequestError("bad_request", "Campo non valido «show»")
        name = _clean_text(msg.get("name"), MAX_NAME_CHARS)
        _clean_text(msg.get("source"), MAX_SOURCE_CHARS)
        with self._lock:
            if self._pending >= MAX_PENDING:
                raise RequestError("busy", "Troppi file in attesa: riprova tra poco")
            self._pending += 1
            self.most_pending = max(self.most_pending, self._pending)
        self.received.append({"path": path, "symlink": os.path.islink(path),
                              "regular": os.path.isfile(path) and not os.path.islink(path)})
        self.arrivals.release()
        self._pool.submit(self._work, conn, rid, os.path.normpath(path), name, mode, next(self._imports))

    def _work(self, conn: _Conn, rid, path: str, name: str | None, mode: str, index: int) -> None:
        try:
            self._answer(conn, rid, path, name, mode, index)
        finally:
            with self._lock:
                self._pending -= 1

    def _answer(self, conn: _Conn, rid, path: str, name: str | None, mode: str, index: int) -> None:
        if index >= self.delay_from:
            self._stop.wait(self.import_delay)  # cut short by stop()
        failure = self.failure if index >= self.fail_from else None
        if failure == "close":
            conn.drop()
            return
        if failure == "garbage":
            conn.send_raw(b"<html>not json</html>\n")
            return
        if failure == "malformed":
            conn.send({"v": PROTOCOL_VERSION, "ok": True, "op": "import", "id": rid, "sound": "x"})
            return
        try:
            if failure == "refuse":
                raise RequestError(*self.refusal)
            final = self._place(path, mode)
        except RequestError as err:
            conn.send(_error(rid, err))
            return
        except OSError as exc:
            conn.send(_error(rid, _os_error(exc, path)))
            return
        sound = {"id": uuid.uuid4().hex, "name": name or Path(path).stem, "path": final}
        self.sounds.append(sound)
        out = {"v": PROTOCOL_VERSION, "ok": True, "op": "import", "sound": sound}
        if rid is not None:
            out["id"] = rid
        conn.send(out)

    def _place(self, src: str, mode: str) -> str:
        try:
            st = os.stat(src)
        except FileNotFoundError:
            raise RequestError("not_found", f"File non trovato: {src}") from None
        if not stat.S_ISREG(st.st_mode):
            raise RequestError("not_a_file", f"Non è un file normale: {src}")
        ext = os.path.splitext(src)[1].lower()
        if ext not in EXTENSIONS:
            raise RequestError("unsupported_type", f"Formato non supportato: {ext or '(nessuna estensione)'}")
        if st.st_size == 0:
            raise RequestError("empty_file", f"Il file è vuoto: {src}")
        if st.st_size > self.max_bytes:
            raise RequestError("too_large", f"Il file è troppo grande ({st.st_size} byte, il limite è "
                                            f"{self.max_bytes} byte)")
        if not os.access(src, os.R_OK):
            raise RequestError("permission_denied", f"Permesso negato: {src}")
        if mode == "link" or _is_within(src, self.sound_dir):
            return src
        os.makedirs(self.sound_dir, exist_ok=True)
        target = _unique_target(self.sound_dir, os.path.basename(src))
        part = target.with_name(target.name + ".part")
        try:
            with open(src, "rb") as fin, open(part, "xb") as fout:
                while chunk := fin.read(1024 * 1024):
                    fout.write(chunk)
            os.link(part, target)  # never overwrites
            os.unlink(part)
        except BaseException:
            part.unlink(missing_ok=True)
            raise
        if mode == "move":
            os.unlink(src)
        return str(target)


def _error(rid, err: RequestError) -> dict:
    out = {"v": PROTOCOL_VERSION, "ok": False, "error": {"code": err.code, "message": err.message}}
    if rid is not None:
        out["id"] = rid
    return out


def _os_error(exc: OSError, path: str) -> RequestError:
    if exc.errno in (errno.EACCES, errno.EPERM):
        return RequestError("permission_denied", f"Permesso negato: {path}")
    if exc.errno in (errno.ENOSPC, errno.EDQUOT):
        return RequestError("no_space", "Spazio su disco esaurito")
    return RequestError("io_error", f"Impossibile salvare il file: {exc.strerror or exc}")


def _peer_uid(sock: socket.socket) -> int | None:
    try:
        data = sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    except OSError:
        return None
    return struct.unpack("3i", data)[1]


def _clean_text(value, limit: int) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise RequestError("bad_request", "Campo non valido «name/source»")
    text = "".join(ch for ch in value if ch.isprintable()).strip()
    return text[:limit].strip() or None


def _is_within(path: str, directory: Path) -> bool:
    return os.path.realpath(os.path.dirname(path)) == os.path.realpath(directory)


def _unique_target(directory: Path, filename: str) -> Path:
    """directory/filename, or "<stem> (2)<ext>"... (PoundSad's numbering starts at 2)."""
    stem, ext = os.path.splitext(filename)
    for index in itertools.count(1):
        target = directory / (filename if index == 1 else f"{stem} ({index}){ext}")
        if not os.path.lexists(target) and not os.path.lexists(f"{target}.part"):
            return target
    raise AssertionError("unreachable")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fake PoundSad import socket, for tests.")
    parser.add_argument("--runtime-dir", required=True, help="used as $XDG_RUNTIME_DIR")
    parser.add_argument("--sound-dir", required=True, help="PoundSad's sound folder")
    parser.add_argument("--version", default="0.1.0")
    parser.add_argument("--failure", choices=[f for f in FAILURES if f])
    parser.add_argument("--import-delay", type=float, default=0.0)
    args = parser.parse_args(argv)
    os.environ["XDG_RUNTIME_DIR"] = os.path.abspath(args.runtime_dir)
    os.environ.pop("SOUNDBOARD_INSTANCE_ID", None)
    server = FakePoundSad(Path(args.sound_dir), version=args.version)
    server.failure, server.import_delay = args.failure, args.import_delay
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    with server:
        print(f"listening on {server.path}", flush=True)
        stop.wait()
    for sound in server.sounds:
        print(f"added: {sound['name']} -> {sound['path']}", flush=True)
    for received in server.received:
        print(f"received: {json.dumps(received, ensure_ascii=False)}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
