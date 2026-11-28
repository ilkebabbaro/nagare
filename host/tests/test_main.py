import json
import os
import signal
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HOST_DIR = Path(__file__).resolve().parents[1]
LAUNCHER = HOST_DIR / "nagare-host"


def frame(message: dict) -> bytes:
    body = json.dumps(message).encode()
    return struct.pack("=I", len(body)) + body


class LauncherTest(unittest.TestCase):
    """The real launcher in a child process, with HOME in a temporary folder."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.env = {"HOME": self._tmp.name, "PATH": "/usr/bin:/bin"}

    def start(self, *command):
        host = subprocess.Popen(list(command) or [sys.executable, "-I", str(LAUNCHER), "chrome-extension://x/"],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                env=self.env, cwd=HOST_DIR)
        self.addCleanup(host.stderr.close)
        self.addCleanup(host.stdout.close)
        return host

    def request(self, host, message: dict) -> dict:
        host.stdin.write(frame(message))
        host.stdin.flush()
        (length,) = struct.unpack("=I", host.stdout.read(4))
        return json.loads(host.stdout.read(length))

    def test_answers_then_exits_cleanly_at_end_of_stream(self):
        host = self.start()
        hello = self.request(host, {"id": "1", "type": "host.hello"})
        self.assertEqual((hello["id"], hello["ok"], hello["result"]["protocol"]), ("1", True, 2))
        self.assertEqual(hello["result"]["outputDir"], f"{self._tmp.name}/Downloads/Nagare")
        # The channel was moved off fds 0 and 1, so stray prints and children cannot reach it.
        self.assertEqual(os.readlink(f"/proc/{host.pid}/fd/0"), "/dev/null")
        self.assertEqual(os.readlink(f"/proc/{host.pid}/fd/1"), os.readlink(f"/proc/{host.pid}/fd/2"))
        self.assertEqual(self.request(host, {"id": "2", "type": "jobs.clear"})["error"]["code"], "BAD_REQUEST")
        host.stdin.close()
        self.assertEqual(host.wait(timeout=10), 0)
        self.assertTrue(Path(self._tmp.name, ".cache/nagare/work").is_dir())

    def test_sigterm_is_an_orderly_exit(self):
        host = self.start()
        self.request(host, {"id": "1", "type": "host.hello"})
        host.send_signal(signal.SIGTERM)
        self.assertEqual(host.wait(timeout=10), 0)
        host.stdin.close()

    def test_runs_as_a_module(self):
        host = self.start(sys.executable, "-m", "nagare_host")
        self.assertIs(self.request(host, {"id": "1", "type": "host.hello"})["ok"], True)
        host.stdin.close()
        self.assertEqual(host.wait(timeout=10), 0)


if __name__ == "__main__":
    unittest.main()
