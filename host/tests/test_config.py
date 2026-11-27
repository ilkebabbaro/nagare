import json
import os
import stat
import tempfile
import time
import unittest
from pathlib import Path

from nagare_host.config import STALE_WORK_SECONDS, Config, Limits, load_config, sweep_work_dir


class LoadConfigTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def write(self, relative: str, text: str) -> Path:
        path = self.home / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def executable(self, relative: str) -> str:
        path = self.write(relative, "#!/bin/sh\n")
        path.chmod(0o755)
        return str(path)

    def test_defaults(self):
        config = load_config({"HOME": str(self.home)})
        self.assertEqual(config.output_dir, self.home / "Downloads" / "Nagare")
        self.assertEqual(config.work_dir, self.home / ".cache" / "nagare" / "work")
        self.assertEqual(config.data_dir, self.home / ".local" / "share" / "nagare")
        self.assertEqual(config.tool_paths, {})
        self.assertEqual(config.limits, Limits())

    def test_xdg_variables(self):
        env = {"HOME": str(self.home), "XDG_DOWNLOAD_DIR": "/srv/dl", "XDG_CACHE_HOME": "/c",
               "XDG_DATA_HOME": "/d", "XDG_CONFIG_HOME": "relative/is/ignored"}
        config = load_config(env)
        self.assertEqual(config.output_dir, Path("/srv/dl/Nagare"))
        self.assertEqual(config.work_dir, Path("/c/nagare/work"))
        self.assertEqual(config.data_dir, Path("/d/nagare"))

    def test_user_dirs_file(self):
        self.write(".config/user-dirs.dirs",
                   '# written by xdg-user-dirs-update\n'
                   'XDG_DESKTOP_DIR="$HOME/Scrivania"\n'
                   'XDG_DOWNLOAD_DIR="$HOME/Scaricati"\n')
        config = load_config({"HOME": str(self.home)})
        self.assertEqual(config.output_dir, self.home / "Scaricati" / "Nagare")

    def test_user_dirs_file_escapes_and_absolute_paths(self):
        self.write("cfg/user-dirs.dirs", 'XDG_DOWNLOAD_DIR="$HOME/My\\ \\"Files\\""\n')
        env = {"HOME": str(self.home), "XDG_CONFIG_HOME": str(self.home / "cfg")}
        self.assertEqual(load_config(env).output_dir, self.home / 'My "Files"' / "Nagare")
        self.write("cfg/user-dirs.dirs", 'XDG_DOWNLOAD_DIR="/mnt/data"\nXDG_DOWNLOAD_DIR="relative"\n')
        self.assertEqual(load_config(env).output_dir, Path("/mnt/data/Nagare"))

    def test_host_json(self):
        ytdlp = self.executable("bin/yt-dlp")
        deno = self.executable("bin/deno")
        self.write("bin/not-executable", "")
        self.write(".config/nagare/host.json", json.dumps({
            "outputDir": "/srv/video",
            "tools": {
                "ytdlp": ytdlp,
                "ffmpeg": "relative/ffmpeg",
                "ffprobe": str(self.home / "bin/not-executable"),
                "jsRuntime": {"name": "deno", "path": deno},
                "other": "/usr/bin/true",
            },
            "unknown": 1,
        }))
        with self.assertLogs("nagare_host.config", "WARNING") as logs:
            config = load_config({"HOME": str(self.home)})
        self.assertEqual(config.output_dir, Path("/srv/video"))
        self.assertEqual(config.tool_paths, {"ytdlp": ytdlp, "deno": deno})
        self.assertEqual(len(logs.records), 4)  # ffmpeg, ffprobe, other, unknown

    def test_bad_host_json_is_ignored(self):
        for text in ("{not json", "[]", '{"outputDir": "~/Video"}', '{"tools": [1]}',
                     '{"tools": {"jsRuntime": {"name": "perl", "path": "/usr/bin/perl"}}}',
                     # yt-dlp runs these without a sandbox: refused like any unknown runtime.
                     '{"tools": {"jsRuntime": {"name": "bun", "path": "/usr/bin/true"}}}',
                     '{"tools": {"jsRuntime": {"name": "quickjs", "path": "/usr/bin/true"}}}'):
            with self.subTest(text=text):
                self.write(".config/nagare/host.json", text)
                with self.assertLogs("nagare_host.config", "WARNING"):
                    config = load_config({"HOME": str(self.home)})
                self.assertEqual(config.output_dir, self.home / "Downloads" / "Nagare")
                self.assertEqual(config.tool_paths, {})


class EnsureDirsTest(unittest.TestCase):
    def test_creates_and_tightens(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = Config(output_dir=root / "out" / "Nagare", work_dir=root / "cache" / "work",
                            data_dir=root / "data", tool_paths={}, limits=Limits())
            config.ensure_dirs()
            self.assertTrue(config.output_dir.is_dir())
            self.assertEqual(stat.S_IMODE(config.work_dir.stat().st_mode), 0o700)
            config.work_dir.chmod(0o755)
            config.ensure_dirs()  # idempotent, and tightens a loose work folder
            self.assertEqual(stat.S_IMODE(config.work_dir.stat().st_mode), 0o700)
            mask = os.umask(0)
            os.umask(mask)
            self.assertEqual(stat.S_IMODE(config.output_dir.stat().st_mode), 0o755 & ~mask)


class SweepWorkDirTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.work = self.root / "work"
        self.work.mkdir()
        self.outside = self.root / "keep.txt"  # what planted links point to: must survive
        self.outside.write_text("user data")

    def age(self, *paths: Path) -> None:
        """Makes entries look untouched for longer than the limit (after creating their contents)."""
        old = time.time() - STALE_WORK_SECONDS - 60
        for path in paths:
            os.utime(path, (old, old), follow_symlinks=False)

    def test_removes_only_stale_entries(self):
        w = self.work
        (w / "upload-old").write_text("x")
        (w / "cookies-old").mkdir()
        (w / "cookies-old" / "cookies.txt").write_text("sessionid")
        (w / "job-old").mkdir()
        (w / "job-old" / "link").symlink_to(self.outside)
        (w / "link-old").symlink_to(self.outside)
        (w / "upload-recent").write_text("x")
        (w / "job-busy").mkdir()
        (w / "job-busy" / "part").write_text("x")  # still being written by a live host
        self.age(w / "upload-old", w / "cookies-old/cookies.txt", w / "cookies-old", w / "job-old/link",
                 w / "job-old", w / "link-old", w / "job-busy")

        with self.assertLogs("nagare_host.config", "INFO") as logs:
            self.assertEqual(sweep_work_dir(w), 4)
        self.assertEqual(sorted(path.name for path in w.iterdir()), ["job-busy", "upload-recent"])
        self.assertTrue((w / "job-busy" / "part").exists())
        self.assertEqual(self.outside.read_text(), "user data")
        self.assertEqual(logs.output, ["INFO:nagare_host.config:removed 4 stale entries from the work folder"])

    def test_nothing_stale_logs_nothing(self):
        (self.work / "upload-recent").write_text("x")
        with self.assertNoLogs("nagare_host.config"):
            self.assertEqual(sweep_work_dir(self.work), 0)

    def test_a_linked_work_folder_is_not_swept(self):
        target = self.root / "elsewhere"
        target.mkdir()
        (target / "old").write_text("x")
        self.age(target / "old")
        (self.root / "linked-work").symlink_to(target)
        with self.assertLogs("nagare_host.config", "WARNING"):
            self.assertEqual(sweep_work_dir(self.root / "linked-work"), 0)
        self.assertTrue((target / "old").exists())


if __name__ == "__main__":
    unittest.main()
