import os
import sys
import time
import unittest

from nagare_host import proc
from nagare_host.errors import TIMEOUT, HostError

PY = [sys.executable, "-I", "-c"]


def gone(pid: int, timeout: float = 3.0) -> bool:
    """True once pid has exited (a zombie waiting for its reaper counts as exited)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with open(f"/proc/{pid}/stat") as stat:
                if stat.read().rsplit(")", 1)[1].split()[0] == "Z":
                    return True
        except FileNotFoundError:
            return True
        time.sleep(0.02)
    return False


class FakeJob:
    def __init__(self):
        self.attached = []
        self.detached = []

    def attach(self, child):
        self.attached.append(child)

    def detach(self, child):
        self.detached.append(child)


class SpawnTest(unittest.TestCase):
    def test_isolated_from_the_protocol_channel(self):
        script = "import os, sys; print(sys.stdin.read() == '', os.getsid(0) == os.getpid())"
        child = proc.spawn(PY + [script])
        out, err = child.communicate(timeout=10)
        self.assertEqual(out.split(), [b"True", b"True"])  # stdin is /dev/null; own session

    def test_terminate_stops_the_whole_group(self):
        child = proc.spawn(["sh", "-c", "sleep 30 & echo $!; wait"])
        grandchild = int(child.stdout.readline())
        proc.terminate(child, grace=2)
        self.assertTrue(gone(child.pid))
        self.assertTrue(gone(grandchild))
        child.stdout.close()
        child.stderr.close()
        child.wait()

    def test_terminate_kills_a_child_ignoring_sigterm(self):
        child = proc.spawn(PY + ["import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN);"
                                 " print('ready', flush=True); time.sleep(30)"])
        child.stdout.readline()
        started = time.monotonic()
        proc.terminate(child, grace=0.3)
        self.assertEqual(child.wait(timeout=5), -9)
        self.assertLess(time.monotonic() - started, 3)
        child.stdout.close()
        child.stderr.close()

    def test_terminate_all(self):
        children = [proc.spawn(["sleep", "30"]) for _ in range(3)]
        proc.terminate_all(grace=1)
        for child in children:
            self.assertEqual(child.wait(timeout=5), -15)
            child.stdout.close()
            child.stderr.close()


class RunCaptureTest(unittest.TestCase):
    def test_captures(self):
        captured = proc.run_capture(PY + ["import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)"],
                                    timeout=10)
        self.assertEqual(captured, proc.Captured(3, b"out\n", "err"))

    def test_timeout(self):
        started = time.monotonic()
        with self.assertRaises(HostError) as caught:
            proc.run_capture(["sleep", "30"], timeout=0.3)
        self.assertEqual(caught.exception.code, TIMEOUT)
        self.assertLess(time.monotonic() - started, 5)

    def test_output_limit_stops_the_child(self):
        with self.assertLogs("nagare_host.proc", "WARNING"):
            captured = proc.run_capture(PY + ["import sys\nwhile True: sys.stdout.write('x' * 65536)"],
                                        timeout=10, max_stdout=200_000)
        self.assertLess(captured.returncode, 0)
        self.assertLessEqual(len(captured.stdout), 200_000)


class RunStreamingTest(unittest.TestCase):
    def test_lines_and_bounded_stderr_tail(self):
        script = ("import sys\n"
                  "for i in range(300): print('noise', i, file=sys.stderr)\n"
                  "print('a'); print('b\\r'); print('', end='last')")
        job, lines = FakeJob(), []
        streamed = proc.run_streaming(job, PY + [script], lines.append)
        self.assertEqual(streamed.returncode, 0)
        self.assertEqual(lines, ["a", "b", "last"])
        tail = streamed.stderr_tail.splitlines()
        self.assertEqual(len(tail), proc.STDERR_TAIL_LINES)
        self.assertEqual(tail[-1], "noise 299")
        self.assertEqual(job.attached, job.detached)
        self.assertEqual(len(job.attached), 1)

    def test_failing_callback_stops_the_child(self):
        job = FakeJob()

        def explode(line):
            raise ValueError(line)

        with self.assertRaises(ValueError):
            proc.run_streaming(job, ["sh", "-c", "echo first; exec sleep 30"], explode)
        child = job.attached[0]
        self.assertEqual(child.wait(timeout=5), -15)
        self.assertEqual(job.detached, [child])

    def test_cwd(self):
        lines = []
        proc.run_streaming(FakeJob(), ["pwd"], lines.append, cwd="/")
        self.assertEqual(lines, ["/"])


if __name__ == "__main__":
    unittest.main()
