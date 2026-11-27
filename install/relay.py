#!/usr/bin/python3
"""Native messaging relay for Flatpak browsers.

The browser runs this script inside its sandbox, where yt-dlp and ffmpeg are
out of reach. It copies bytes between the browser's stdin/stdout and the
nagare.sock next to it, which the nagare-host.socket user unit serves from
outside the sandbox. Standard library only: it runs on the Flatpak runtime's Python.
"""

import functools
import os
import socket
import sys
import threading
from collections.abc import Callable

SOCKET_NAME = "nagare.sock"
CHUNK_BYTES = 64 * 1024


def connect() -> socket.socket:
    # The socket lives next to this script; a relative address also stays clear
    # of the 108-byte limit on UNIX socket paths.
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.connect(SOCKET_NAME)
    except OSError:
        sys.exit("nagare-host.socket non attivo: esegui install/install.sh")
    return sock


def write_stdout(data: bytes) -> None:
    view = memoryview(data)
    while view:
        view = view[os.write(sys.stdout.fileno(), view):]


def pump(read: Callable[[int], bytes], write: Callable[[bytes], None],
         closed: threading.Event) -> None:
    try:
        while chunk := read(CHUNK_BYTES):
            write(chunk)
    except OSError:
        pass  # a reset or broken pipe only means the other side has gone
    finally:
        closed.set()


def main() -> None:
    sock = connect()
    closed = threading.Event()
    # Raw file descriptors, not sys.stdin/sys.stdout: buffered streams still held
    # by a daemon thread can abort the interpreter at exit.
    directions = (
        (functools.partial(os.read, sys.stdin.fileno()), sock.sendall),
        (sock.recv, write_stdout),
    )
    for read, write in directions:
        threading.Thread(target=pump, args=(read, write, closed), daemon=True).start()
    closed.wait()


if __name__ == "__main__":
    main()
