import tempfile
import unittest
from pathlib import Path
from unittest import mock

from nagare_host import core_handlers
from nagare_host.config import Config, Limits
from nagare_host.context import Context
from nagare_host.errors import BAD_REQUEST, NOT_FOUND, HostError
from nagare_host.jobs import JobManager
from nagare_host.tools import JsRuntime, Tool, Tools


class HandlerTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.config = Config(output_dir=root / "Scaricati" / "Nagare", work_dir=root / "work",
                             data_dir=root / "data", tool_paths={}, limits=Limits())
        self.jobs = JobManager(lambda snapshot: None, Limits())
        self.addCleanup(self.jobs.shutdown)

    def context(self, tools=Tools(None, None, None, None)):
        return Context(config=self.config, tools=tools, jobs=self.jobs)


class CoreHandlersTest(HandlerTestCase):
    def test_hello(self):
        tools = Tools(ytdlp=Tool(str(self.config.data_dir / "bin" / "yt-dlp"), "2026.11.23"),
                      ffmpeg=Tool("/usr/bin/ffmpeg", "9.0.2"), ffprobe=Tool("/usr/bin/ffprobe", None),
                      js_runtime=JsRuntime("deno", "/x/deno"))
        self.assertEqual(core_handlers.handle_hello(self.context(tools), {}), {
            "version": "1.0.0",
            "protocol": 1,
            "outputDir": str(self.config.output_dir),
            "tools": {
                "ytdlp": {"available": True, "version": "2026.11.23", "updatable": True},
                "ffmpeg": {"available": True, "version": "9.0.2"},
                "ffprobe": {"available": True},
                "jsRuntime": {"available": True, "name": "deno"},
            },
        })

    def test_hello_without_tools(self):
        self.assertEqual(core_handlers.handle_hello(self.context(), {})["tools"], {
            "ytdlp": {"available": False, "version": None, "updatable": False},
            "ffmpeg": {"available": False, "version": None},
            "ffprobe": {"available": False},
            "jsRuntime": {"available": False, "name": None},
        })
        system_ytdlp = Tools(Tool("/usr/bin/yt-dlp", "1"), None, None, None)
        self.assertIs(core_handlers.handle_hello(self.context(system_ytdlp), {})["tools"]["ytdlp"]["updatable"],
                      False)

    def test_cancel(self):
        job = self.jobs.create("convert", "clip.mov", status="running")
        self.assertEqual(core_handlers.handle_cancel(self.context(), {"jobId": job.id}), {})
        self.assertEqual(job.snapshot()["status"], "canceled")
        for payload, code in (({"jobId": "j000000000000"}, NOT_FOUND), ({}, BAD_REQUEST), ({"jobId": 5}, BAD_REQUEST)):
            with self.subTest(payload=payload), self.assertRaises(HostError) as caught:
                core_handlers.handle_cancel(self.context(), payload)
            self.assertEqual(caught.exception.code, code)


@mock.patch("nagare_host.core_handlers.desktop")
class FolderOpenTest(HandlerTestCase):
    def open(self, payload):
        return core_handlers.handle_folder_open(self.context(), payload)

    def test_reveals_the_named_file(self, desktop):
        self.config.ensure_dirs()
        (self.config.output_dir / "Me at the zoo.mp4").write_bytes(b"")
        (self.config.output_dir / "inner.mp4").symlink_to(self.config.output_dir / "Me at the zoo.mp4")
        self.assertEqual(self.open({"file": "Me at the zoo.mp4"}), {})
        self.open({"file": "inner.mp4"})  # a link that stays inside the folder is fine
        self.assertEqual(desktop.reveal.call_args_list, [mock.call(self.config.output_dir / "Me at the zoo.mp4"),
                                                         mock.call(self.config.output_dir / "inner.mp4")])
        desktop.open_folder.assert_not_called()

    def test_opens_the_output_folder_otherwise(self, desktop):
        outside = Path(self._tmp.name) / "secret.txt"
        outside.write_text("x")
        self.config.ensure_dirs()
        (self.config.output_dir / "escape.mp4").symlink_to(outside)
        cases =[{}, {"file": None}, {"file": "gone.mp4"}, {"file": "escape.mp4"}]
        for payload in cases:
            self.open(payload)
        desktop.reveal.assert_not_called()
        self.assertEqual(desktop.open_folder.call_args_list, [mock.call(self.config.output_dir)] * len(cases))

    def test_creates_the_output_folder_to_show_it(self, desktop):
        self.open({})
        self.assertTrue(self.config.output_dir.is_dir())
        desktop.open_folder.assert_called_once_with(self.config.output_dir)

    def test_rejects_anything_but_a_bare_name(self, desktop):
        for name in ("../secret.txt", "/etc/passwd", "a/b.mp4", "..", ".", "a\x00b", 3):
            with self.subTest(name=name), self.assertRaises(HostError) as caught:
                self.open({"file": name})
            self.assertEqual(caught.exception.code, BAD_REQUEST)
        desktop.reveal.assert_not_called()
        desktop.open_folder.assert_not_called()


if __name__ == "__main__":
    unittest.main()
