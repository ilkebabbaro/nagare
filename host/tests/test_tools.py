import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from nagare_host import tools
from nagare_host.config import Config, Limits
from nagare_host.errors import TOOL_MISSING, HostError
from nagare_host.tools import JsRuntime, Tool, Tools, discover_tools, find_program, is_private, read_version


class ToolsTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.config = self.make_config({})
        # Keep discovery hermetic: no real program from /usr/bin and friends.
        patcher = mock.patch.object(tools, "_usual_dirs", return_value=[])
        patcher.start()
        self.addCleanup(patcher.stop)

    def make_config(self, tool_paths):
        return Config(output_dir=self.root / "out", work_dir=self.root / "work", data_dir=self.root / "data",
                      tool_paths=tool_paths, limits=Limits())

    def program(self, directory: str, name: str, script: str = "echo 1.0") -> str:
        path = self.root / directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"#!/bin/sh\n{script}\n")
        path.chmod(0o755)
        return str(path)

    def env(self, *path_dirs: str) -> dict:
        return {"HOME": str(self.root / "home"), "PATH": os.pathsep.join(path_dirs)}


class DiscoveryTest(ToolsTestCase):
    def test_finds_tools_and_reads_versions(self):
        # Stubs accept only the flag the real program accepts: `ffmpeg --version` exits 8.
        ytdlp = self.program("data/bin", "yt-dlp", '[ "$*" = --version ] && echo 2026.11.23 || exit 2')
        ffmpeg = self.program("usr", "ffmpeg", '[ "$*" = -version ] || exit 8\n'
                                               'echo "ffmpeg version 9.0.2 Copyright (c) 2000-2026"; echo more')
        ffprobe = self.program("usr", "ffprobe")
        found = discover_tools(self.config, self.env(str(self.root / "usr")))
        self.assertEqual(found, Tools(ytdlp=Tool(ytdlp, "2026.11.23"), ffmpeg=Tool(ffmpeg, "9.0.2"),
                                      ffprobe=Tool(ffprobe, None), js_runtime=None))

    def test_search_order(self):
        configured = self.program("custom", "yt-dlp", "echo configured")
        self.program("data/bin", "yt-dlp", "echo private")
        self.program("path1", "yt-dlp", "echo path")
        self.program("path1", "ffmpeg")
        later = self.program("path2", "ffmpeg")
        self.program("path2", "ffprobe", "")
        os.chmod(self.root / "path1" / "ffmpeg", 0o644)  # not executable: skipped
        env = self.env(str(self.root / "path1"), str(self.root / "path2"))

        self.assertEqual(discover_tools(self.make_config({"ytdlp": configured}), env).ytdlp.version, "configured")
        found = discover_tools(self.config, env)
        self.assertEqual(found.ytdlp.version, "private")
        self.assertEqual(found.ffmpeg.path, later)
        (self.root / "data/bin/yt-dlp").unlink()
        self.assertEqual(discover_tools(self.config, env).ytdlp.version, "path")

    def test_relative_path_entries_are_ignored(self):
        self.program("cwd", "ffmpeg")
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.root / "cwd")
        found = discover_tools(self.config, self.env("", ".", "cwd"))
        self.assertIsNone(found.ffmpeg)

    def test_unreadable_versions(self):
        self.program("usr", "yt-dlp", "exit 1")
        self.program("usr", "ffmpeg", "true")  # prints nothing
        with self.assertLogs("nagare_host.tools", "WARNING"):
            found = discover_tools(self.config, self.env(str(self.root / "usr")))
        self.assertEqual((found.ytdlp.version, found.ffmpeg.version), (None, None))

    def test_version_timeout(self):
        self.program("usr", "yt-dlp", "exec sleep 30")
        with mock.patch.object(tools, "_VERSION_TIMEOUT", 0.2), self.assertLogs("nagare_host.tools", "WARNING"):
            found = discover_tools(self.config, self.env(str(self.root / "usr")))
        self.assertIsNotNone(found.ytdlp)
        self.assertIsNone(found.ytdlp.version)

    def test_js_runtime_priority(self):
        node = self.program("usr", "node")
        env = self.env(str(self.root / "usr"))
        self.assertEqual(discover_tools(self.config, env).js_runtime, JsRuntime("node", node))
        deno = self.program("home/.deno/bin", "deno")
        with mock.patch.object(tools, "_usual_dirs", return_value=[self.root / "home/.deno/bin"]):
            self.assertEqual(discover_tools(self.config, env).js_runtime, JsRuntime("deno", deno))
            # A runtime chosen in host.json wins over a discovered one of higher priority.
            self.assertEqual(discover_tools(self.make_config({"node": node}), env).js_runtime,
                             JsRuntime("node", node))

    def test_unsandboxed_runtimes_are_never_used(self):
        self.program("usr", "bun")
        self.program("usr", "qjs")
        self.assertIsNone(discover_tools(self.config, self.env(str(self.root / "usr"))).js_runtime)


class ReadVersionTest(ToolsTestCase):
    def test_one_parser_for_every_tool(self):
        # (program, the only flag it accepts, first line it prints); the FFmpeg tools reject --version.
        cases = (("yt-dlp", "--version", "2026.11.23"),
                 ("ffmpeg", "-version", "ffmpeg version 9.0.2 Copyright (c) 2000-2026"),
                 ("ffprobe", "-version", "ffprobe version n7.1-12-gabcdef Copyright (c) 2007-2026"))
        for name, flag, line in cases:
            path = self.program("usr", name, f'[ "$*" = {flag} ] && printf "%s\\nmore\\n" "{line}" || exit 8')
            with self.subTest(name=name):
                self.assertEqual(read_version(path, flag=flag), line.split()[2] if " version " in line else line)

    def test_wrong_flag_gives_none(self):
        ffmpeg = self.program("usr", "ffmpeg", '[ "$*" = -version ] && echo "ffmpeg version 9.0.2" || exit 8')
        with self.assertLogs("nagare_host.tools", "WARNING"):
            self.assertIsNone(read_version(ffmpeg))

    def test_failures_give_none(self):
        for script in ("exit 1", "true", 'echo "   "'):
            with self.subTest(script=script), self.assertLogs("nagare_host.tools", "WARNING"):
                self.assertIsNone(read_version(self.program("usr", "tool", script)))
        with self.assertLogs("nagare_host.tools", "WARNING"):
            self.assertIsNone(read_version(str(self.root / "missing")))


class SearchPathTest(unittest.TestCase):
    def test_usual_places_follow_path(self):
        dirs = tools._search_path({"HOME": "/home/u", "PATH": "/opt/bin::rel"}, Path("/data/bin")).split(os.pathsep)
        self.assertEqual(dirs, ["/data/bin", "/opt/bin", "/home/u/.local/bin", "/home/linuxbrew/.linuxbrew/bin",
                                "/home/u/.deno/bin", "/usr/local/bin", "/usr/bin"])

    def test_find_program(self):
        self.assertEqual(find_program("sh", {"HOME": "/nonexistent", "PATH": ""}), "/usr/bin/sh")


class ToolsApiTest(ToolsTestCase):
    def test_require(self):
        found = Tools(ytdlp=Tool("/x/yt-dlp", "1"), ffmpeg=None, ffprobe=None, js_runtime=None)
        self.assertEqual(found.require("ytdlp"), Tool("/x/yt-dlp", "1"))
        for name in ("ffmpeg", "ffprobe"):
            with self.assertRaises(HostError) as caught:
                found.require(name)
            self.assertEqual(caught.exception.code, TOOL_MISSING)
            self.assertIn(name, caught.exception.message)

    def test_is_private(self):
        private = self.program("data/bin", "yt-dlp")
        system = self.program("usr", "yt-dlp")
        (self.root / "data/bin/link").symlink_to(system)
        self.assertTrue(is_private(Tool(private, None), self.config))
        self.assertFalse(is_private(Tool(system, None), self.config))
        self.assertFalse(is_private(Tool(str(self.root / "data/bin/link"), None), self.config))
        self.assertFalse(is_private(None, self.config))


if __name__ == "__main__":
    unittest.main()
