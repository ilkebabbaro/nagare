import json
import logging
import os
import shutil
import socket
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from nagare_host import jobs, poundsad
from nagare_host.config import Config, Limits
from nagare_host.context import Context
from nagare_host.errors import BAD_REQUEST, NOT_FOUND, POUNDSAD_CLOSED, POUNDSAD_REFUSED, TIMEOUT, Cancelled, HostError
from nagare_host.jobs import JobManager
from nagare_host.poundsad import sound_name
from nagare_host.poundsad_client import PoundSadClient
from nagare_host.tools import Tools

from .fake_poundsad import FakePoundSad

CLIP = "Me at the zoo [jNQXAC9IVRw] 640x360 [clip 00m01s-00m05s].mp4"


class SoundNameTest(unittest.TestCase):
    def test_title(self):
        self.assertEqual(sound_name("Me at the zoo [jNQXAC9IVRw].mp3", "Me at the zoo"), "Me at the zoo")

    def test_clip_range_from_the_file_name(self):
        self.assertEqual(sound_name(CLIP, "Me at the zoo"), "Me at the zoo · 00m01s–00m05s")
        self.assertEqual(sound_name("x [clip 59m59s-1h02m03s] (1).opus", "Live"), "Live · 59m59s–1h02m03s")
        self.assertEqual(sound_name("x [clip 10h00m00s-23h59m59s].wav", "Live"), "Live · 10h00m00s–23h59m59s")

    def test_only_a_trailing_clip_tag_counts(self):
        for name in ("Song [clip 00m01s-00m05s] remix.mp3", "Song [clip 1m-2m].mp3", "Song[clip 00m01s-00m05s].mp3"):
            with self.subTest(name=name):
                self.assertEqual(sound_name(name, "Song"), "Song")

    def test_without_a_title_the_file_stem(self):
        for title in (None, "", "   ", "\x07\n"):
            with self.subTest(title=title):
                self.assertEqual(sound_name(CLIP, title), CLIP.removesuffix(".mp4"))
        self.assertEqual(sound_name("a" * 200 + ".mp3", None), "a" * 119 + "…")

    def test_at_most_120_characters_keeping_the_range(self):
        name = sound_name(CLIP, "T" * 300)
        self.assertEqual(len(name), 120)
        self.assertTrue(name.endswith("T… · 00m01s–00m05s"), name)
        self.assertEqual(sound_name("a.mp3", "T" * 120), "T" * 120)
        self.assertEqual(sound_name("a.mp3", "T" * 121), "T" * 119 + "…")
        exact = "T" * (120 - len(" · 00m01s–00m05s"))
        self.assertEqual(sound_name(CLIP, exact), exact + " · 00m01s–00m05s")

    def test_cleaned_like_poundsad(self):
        self.assertEqual(sound_name("a.mp3", "  Uno\x07\tdue\n tre \ud800"), "Uno due tre")


class PoundSadTestCase(unittest.TestCase):
    """A private $XDG_RUNTIME_DIR, data dirs and home: the real PoundSad and desktop are never seen."""

    def setUp(self):
        # Short on purpose: a UNIX socket path must stay under 108 bytes.
        self.root = Path(tempfile.mkdtemp(prefix="nps-", dir="/tmp" if os.path.isdir("/tmp") else None))
        self.addCleanup(shutil.rmtree, self.root, True)
        runtime = self.root / "run"
        runtime.mkdir(mode=0o700)
        env = mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(runtime), "HOME": str(self.root / "home"),
                                           "XDG_DATA_HOME": str(self.root / "data-home"),
                                           "XDG_DATA_DIRS": f"{self.root}/share1:{self.root}/share2"})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("SOUNDBOARD_INSTANCE_ID", None)
        self.sounds = self.root / "Musica" / "soundboard"
        self.config = Config(output_dir=self.root / "Scaricati" / "Nagare", work_dir=self.root / "work",
                             data_dir=self.root / "nagare-data", tool_paths={}, limits=Limits())
        self.config.ensure_dirs()
        self.ctx = Context(config=self.config, tools=Tools(None, None, None, None),
                           jobs=JobManager(lambda snapshot: None, Limits()))
        self.addCleanup(self.ctx.jobs.shutdown)
        # The module's log goes here instead of the test output.
        self.logs: list[str] = []
        handler = logging.Handler(logging.DEBUG)
        handler.emit = lambda record: self.logs.append(record.getMessage())
        logger = logging.getLogger("nagare_host.poundsad")
        logger.addHandler(handler)
        self.addCleanup(logger.removeHandler, handler)
        for patch in (mock.patch.object(logger, "propagate", False), mock.patch.object(logger, "level", logging.DEBUG)):
            patch.start()
            self.addCleanup(patch.stop)

    def fake(self, **options) -> FakePoundSad:
        server = FakePoundSad(self.sounds, **options).start()
        self.addCleanup(server.stop)
        return server

    def output(self, name: str, data: bytes = b"ID3 audio") -> Path:
        path = self.config.output_dir / name
        path.write_bytes(data)
        return path

    def imports(self, server: FakePoundSad) -> list[dict]:
        return [r for r in server.requests if r.get("op") == "import"]


class FakeServerTest(PoundSadTestCase):
    """The fake answers like PoundSad's own tests (tests/test_import_server.py upstream) expect."""

    def exchange(self, server, lines: list[bytes], expect: int) -> list[dict]:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(5)
            sock.connect(server.path)
            for line in lines:
                sock.sendall(line)
            buf, out = b"", []
            while len(out) < expect and (chunk := sock.recv(65536)):
                buf += chunk
                while b"\n" in buf and len(out) < expect:
                    line, buf = buf.split(b"\n", 1)
                    out.append(json.loads(line))
        return out

    def test_socket_and_permissions(self):
        server = self.fake()
        self.assertEqual(server.path, os.path.join(os.environ["XDG_RUNTIME_DIR"], "poundsad", "import.sock"))
        self.assertEqual(os.stat(os.path.dirname(server.path)).st_mode & 0o777, 0o700)
        self.assertEqual(os.lstat(server.path).st_mode & 0o777, 0o600)
        server.stop()
        self.assertFalse(os.path.exists(server.path))

    def test_protocol_errors(self):
        server = self.fake()
        resp = self.exchange(server, [
            b'{"v":1,"op":"import","id":"a","path":"relativo/file.mp3"}\n', b'not json\n', b'[1,2]\n',
            b'{"v":2,"op":"hello","id":"b"}\n', b'{"v":1,"op":"delete","id":"c"}\n',
            b'{"v":1,"op":"import","id":"d","path":"/x.mp3","mode":"rename"}\n',
            b'{"v":1,"op":"import","id":"e","path":"/x.mp3","show":"yes"}\n',
            b'{"v":1,"op":"import","id":"f","path":"/x.mp3","name":5}\n',
            b'{"v":1,"op":"import","id":{"x":1},"path":"/x.mp3"}\n', b'\n', b'{"v":1,"op":"hello","id":7}\n',
        ], expect=10)
        self.assertEqual([(r.get("id"), r["error"]["code"] if not r["ok"] else "ok") for r in resp],
                         [("a", "bad_request"), (None, "bad_request"), (None, "bad_request"),
                          ("b", "unsupported_version"), ("c", "unknown_op"), ("d", "bad_request"),
                          ("e", "bad_request"), ("f", "bad_request"), (None, "bad_request"), (7, "ok")])
        self.assertTrue(all(r["v"] == 1 for r in resp))
        resp = self.exchange(server, [b"x" * (64 * 1024 + 10)], expect=2)
        self.assertEqual([r["error"]["code"] for r in resp], ["bad_request"])  # then it hangs up

    def test_hello_before_a_slow_import(self):
        server = self.fake()
        server.import_delay = 0.3
        clip = self.output("Clip.mp3")
        resp = self.exchange(server, [(json.dumps({"v": 1, "op": "import", "id": "i", "path": str(clip)}) + "\n").encode(),
                                      b'{"v":1,"op":"hello","id":"h"}\n'], expect=2)
        self.assertEqual([r["id"] for r in resp], ["h", "i"])

    def test_never_overwrites(self):
        self.fake()
        clip = self.output("Clip.mp3")
        with PoundSadClient() as client:
            first, second = client.import_file(str(clip)), client.import_file(str(clip), name=" Due\x07 ")
        self.assertEqual((Path(first["path"]).name, Path(second["path"]).name, second["name"]),
                         ("Clip.mp3", "Clip (2).mp3", "Due"))
        self.assertEqual([p.name for p in self.sounds.iterdir() if p.name.endswith(".part")], [])


class StatusTest(PoundSadTestCase):
    def status(self):
        return poundsad.handle_status(self.ctx, {})

    def test_closed_and_not_installed(self):
        self.assertEqual(self.status(), {"installed": False, "running": False, "version": None})

    def test_installed_from_a_desktop_file(self):
        for base in ("data-home", "share2"):
            with self.subTest(base=base):
                apps = self.root / base / "applications"
                apps.mkdir(parents=True)
                (apps / "soundboard.desktop").write_text("[Desktop Entry]\n")
                self.assertEqual(self.status(), {"installed": True, "running": False, "version": None})
                shutil.rmtree(apps)

    def test_running_means_installed(self):
        server = self.fake(version="0.2.1")
        self.assertEqual(self.status(), {"installed": True, "running": True, "version": "0.2.1"})
        self.assertEqual(server.requests[-1]["op"], "hello")
        self.assertEqual(server.requests[-1]["client"], "nagare/1.1.0")

    def test_a_hello_that_never_comes_is_not_running(self):
        self.fake().hello_delay = 0.6
        with mock.patch.object(poundsad, "HELLO_TIMEOUT", 0.15):
            started = time.monotonic()
            self.assertEqual(self.status()["running"], False)
        self.assertLess(time.monotonic() - started, 0.5)

    def test_no_runtime_dir(self):
        self.fake()
        del os.environ["XDG_RUNTIME_DIR"]
        self.assertEqual(self.status()["running"], False)

    def test_data_dirs_follow_the_xdg_defaults(self):
        dirs = poundsad._data_dirs({"HOME": "/h"})
        self.assertEqual(dirs, [Path("/h/.local/share"), Path("/usr/local/share"), Path("/usr/share")])
        dirs = poundsad._data_dirs({"HOME": "/h", "XDG_DATA_HOME": "rel", "XDG_DATA_DIRS": "/a::b:/c"})
        self.assertEqual(dirs, [Path("/h/.local/share"), Path("/a"), Path("/c")])


class SendTest(PoundSadTestCase):
    def send(self, payload):
        return poundsad.handle_send(self.ctx, payload)

    def assert_error(self, payload, code, message=None):
        with self.assertRaises(HostError) as caught:
            self.send(payload)
        self.assertEqual(caught.exception.code, code)
        if message is not None:
            self.assertEqual(caught.exception.message, message)
        return caught.exception

    def test_copies_the_file_into_poundsad(self):
        server = self.fake()
        self.output(CLIP, b"video bytes")
        self.assertEqual(self.send({"file": CLIP, "title": "Me at the zoo"}),
                         {"sound": {"name": "Me at the zoo · 00m01s–00m05s"}})
        self.assertEqual((self.sounds / CLIP).read_bytes(), b"video bytes")
        self.assertTrue((self.config.output_dir / CLIP).is_file())  # copy: Nagare keeps its file
        request = self.imports(server)[0]
        self.assertEqual({key: request[key] for key in ("path", "mode", "name", "source", "show")},
                         {"path": str(self.config.output_dir / CLIP), "mode": "copy",
                          "name": "Me at the zoo · 00m01s–00m05s", "source": "Nagare", "show": False})

    def test_without_a_title(self):
        self.fake()
        self.output("Clip.mp3")
        self.assertEqual(self.send({"file": "Clip.mp3"}), {"sound": {"name": "Clip"}})

    def test_the_file_must_be_in_the_output_folder(self):
        server = self.fake()
        outside = self.root / "secret.mp3"
        outside.write_bytes(b"x")
        (self.config.output_dir / "escape.mp3").symlink_to(outside)
        (self.config.output_dir / "folder.mp3").mkdir()
        for name in ("gone.mp3", "escape.mp3", "folder.mp3"):
            with self.subTest(name=name):
                self.assert_error({"file": name}, NOT_FOUND)
        for payload in ({}, {"file": "../secret.mp3"}, {"file": "a/b.mp3"}, {"file": "a.mp3", "title": 5}):
            with self.subTest(payload=payload):
                self.assert_error(payload, BAD_REQUEST)
        self.assertEqual(self.imports(server), [])

    def test_poundsad_closed(self):
        self.output("Clip.mp3")
        self.assert_error({"file": "Clip.mp3"}, POUNDSAD_CLOSED,
                          "PoundSad è chiuso: il file è rimasto nella cartella di Nagare.")
        del os.environ["XDG_RUNTIME_DIR"]
        self.assert_error({"file": "Clip.mp3"}, POUNDSAD_CLOSED)

    def test_refusals_keep_poundsad_message(self):
        server = self.fake()
        self.output("Clip.mp3")
        self.output("empty.mp3", b"")
        self.output("notes.txt")
        self.assert_error({"file": "empty.mp3"}, POUNDSAD_REFUSED, f"Il file è vuoto: {self.config.output_dir}/empty.mp3")
        self.assert_error({"file": "notes.txt"}, POUNDSAD_REFUSED, "Formato non supportato: .txt")
        server.failure, server.refusal = "refuse", ("busy", "Troppi file in attesa: riprova tra poco")
        self.assert_error({"file": "Clip.mp3"}, POUNDSAD_REFUSED, "Troppi file in attesa: riprova tra poco")
        server.refusal = ("brand_new_code", " ")  # unknown code, no message: like io_error
        self.assert_error({"file": "Clip.mp3"}, POUNDSAD_REFUSED, "PoundSad ha rifiutato il file.")
        self.assertEqual(list(self.sounds.iterdir()) if self.sounds.exists() else [], [])
        self.assertIn("PoundSad refused the file: busy: Troppi file in attesa: riprova tra poco", self.logs)

    def test_communication_failures(self):
        server = self.fake()
        self.output("Clip.mp3")
        for failure in ("close", "garbage"):
            with self.subTest(failure=failure):
                server.failure = failure
                self.assert_error({"file": "Clip.mp3"}, POUNDSAD_REFUSED,
                                  "Non è stato possibile comunicare con PoundSad.")

    def test_slow_copy_times_out(self):
        self.fake().import_delay = 0.6
        self.output("Clip.mp3")
        with mock.patch.object(poundsad, "SEND_TIMEOUT", 0.15):
            self.assert_error({"file": "Clip.mp3"}, TIMEOUT)

    def test_bugs_are_not_disguised_as_refusals(self):
        self.fake()
        self.output("Clip.mp3")
        with mock.patch.object(poundsad, "sound_name", side_effect=KeyError("bug")), self.assertRaises(KeyError):
            self.send({"file": "Clip.mp3"})


class StubJob:
    def __init__(self, cancel_at: float | None = None):
        self.updates: list[dict] = []
        self.cancel_at = cancel_at
        self.cancelled = False

    def update(self, **changes):
        self.updates.append(changes)
        if self.cancel_at is not None and changes.get("progress") == self.cancel_at:
            self.cancelled = True

    def raise_if_cancelled(self):
        if self.cancelled:
            raise Cancelled()

    def final(self, key):
        return [u[key] for u in self.updates if key in u][-1]


class DeliverTest(PoundSadTestCase):
    def files(self, count: int) -> list[Path]:
        return [self.output(f"Clip [clip 00m0{i}s-00m0{i + 1}s].opus", bytes([i + 1])) for i in range(count)]

    def test_sends_every_file_in_order_on_one_connection(self):
        server = self.fake()
        job = StubJob()
        poundsad.deliver(self.ctx, job, self.files(3), "Clip")
        self.assertEqual(job.updates[0], {"stage": "send", "detail": "poundsad", "progress": 0.0})
        self.assertEqual([u["progress"] for u in job.updates if "progress" in u], [0.0, 1 / 3, 2 / 3, 1.0])
        self.assertEqual(job.final("poundsad"), {"ok": True, "count": 3})
        self.assertEqual([r["name"] for r in self.imports(server)],
                         ["Clip · 00m00s–00m01s", "Clip · 00m01s–00m02s", "Clip · 00m02s–00m03s"])
        self.assertEqual(server.connections, 1)
        self.assertEqual(sorted(p.read_bytes() for p in self.sounds.iterdir()), [b"\x01", b"\x02", b"\x03"])
        self.assertIn("sending Clip [clip 00m00s-00m01s].opus to PoundSad as 'Clip · 00m00s–00m01s'", self.logs)

    def test_stops_at_the_first_failure(self):
        server = self.fake()
        server.failure, server.fail_from = "refuse", 1
        job = StubJob()
        poundsad.deliver(self.ctx, job, self.files(3), None)
        self.assertEqual(job.final("poundsad"), {"ok": False, "error": {
            "code": POUNDSAD_REFUSED, "message": "Impossibile salvare il file: errore simulato"}})
        self.assertEqual(len(self.imports(server)), 2)
        self.assertEqual(len(list(self.sounds.iterdir())), 1)

    def test_closed(self):
        job = StubJob()
        poundsad.deliver(self.ctx, job, self.files(2), "Clip")
        self.assertEqual(job.final("poundsad"), {"ok": False, "error": {
            "code": POUNDSAD_CLOSED, "message": "PoundSad è chiuso: i file sono rimasti nella cartella di Nagare."}})

    def test_timeout(self):
        self.fake().import_delay = 0.6
        job = StubJob()
        with mock.patch.object(poundsad, "SEND_TIMEOUT", 0.15):
            poundsad.deliver(self.ctx, job, self.files(1), "Clip")
        self.assertEqual(job.final("poundsad")["error"]["code"], TIMEOUT)

    def test_cancel_between_files(self):
        server = self.fake()
        job = StubJob(cancel_at=1 / 3)
        with self.assertRaises(Cancelled):
            poundsad.deliver(self.ctx, job, self.files(3), "Clip")
        self.assertEqual(len(self.imports(server)), 1)
        self.assertFalse(any("poundsad" in u for u in job.updates))

    def test_nothing_to_send(self):
        job = StubJob()
        poundsad.deliver(self.ctx, job, [], "Clip")
        self.assertEqual(job.final("poundsad"), {"ok": True, "count": 0})

    @unittest.skipUnless("poundsad" in jobs._FIELDS, "Job.poundsad is not in jobs.py yet")
    def test_with_a_real_job(self):
        self.fake()
        job = self.ctx.jobs.create("download", "Clip", status="running")
        poundsad.deliver(self.ctx, job, self.files(2), "Clip")
        snapshot = job.snapshot()
        self.assertEqual((snapshot["stage"], snapshot["detail"], snapshot["poundsad"]),
                         ("send", "poundsad", {"ok": True, "count": 2}))


if __name__ == "__main__":
    unittest.main()
