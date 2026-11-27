import json
import os
import stat
import tempfile
import unittest
from pathlib import Path

from nagare_host.config import Config, Limits, load_config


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
                     '{"tools": {"jsRuntime": {"name": "perl", "path": "/usr/bin/perl"}}}'):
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


if __name__ == "__main__":
    unittest.main()
