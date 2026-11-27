import errno
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from nagare_host.errors import NO_SPACE, HostError
from nagare_host.publish import publish


class PublishTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.work, self.out, self.elsewhere = root / "work", root / "out", root / "elsewhere"
        for folder in (self.work, self.out, self.elsewhere):
            folder.mkdir()
        self.source = self.work / "j1.part"
        self.source.write_bytes(b"new")

    def test_the_requested_name_when_free(self):
        final = publish(self.source, self.out, "clip.mp4")
        self.assertEqual((final, final.read_bytes()), (self.out / "clip.mp4", b"new"))
        self.assertFalse(self.source.exists())

    def test_never_replaces_a_file(self):
        (self.out / "clip.mp4").write_bytes(b"old")
        (self.out / "clip (1).mp4").write_bytes(b"older")
        final = publish(self.source, self.out, "clip.mp4")
        self.assertEqual((final.name, final.read_bytes()), ("clip (2).mp4", b"new"))
        self.assertEqual((self.out / "clip.mp4").read_bytes(), b"old")

    def test_planted_links_are_not_followed(self):
        private = self.elsewhere / "private.mp4"
        private.write_bytes(b"private")
        (self.out / "clip.mp4").symlink_to(private)
        (self.out / "clip (1).mp4").symlink_to(self.elsewhere / "would-be-created.mp4")  # dangling
        final = publish(self.source, self.out, "clip.mp4")
        self.assertEqual(final.name, "clip (2).mp4")
        self.assertFalse(final.is_symlink())
        self.assertEqual(private.read_bytes(), b"private")
        self.assertEqual(sorted(path.name for path in self.elsewhere.iterdir()), ["private.mp4"])
        self.assertTrue((self.out / "clip.mp4").is_symlink())

    def test_another_filesystem(self):
        exdev = OSError(errno.EXDEV, "Invalid cross-device link")
        with mock.patch("nagare_host.publish.os.replace", side_effect=exdev):
            final = publish(self.source, self.out, "clip.mp4")
        self.assertEqual((final.name, final.read_bytes()), ("clip.mp4", b"new"))
        self.assertFalse(final.is_symlink())
        self.assertFalse(self.source.exists())

    def test_a_failure_releases_the_name(self):
        with self.assertRaises(FileNotFoundError):
            publish(self.work / "missing.part", self.out, "clip.mp4")
        exdev = OSError(errno.EXDEV, "Invalid cross-device link")
        full = OSError(errno.ENOSPC, "No space left on device")
        with (mock.patch("nagare_host.publish.os.replace", side_effect=exdev),
              mock.patch("nagare_host.publish.shutil.copyfileobj", side_effect=full),
              self.assertRaises(HostError) as caught):
            publish(self.source, self.out, "clip.mp4")
        self.assertEqual(caught.exception.code, NO_SPACE)
        self.assertEqual(list(self.out.iterdir()), [])
        self.assertTrue(self.source.exists())  # nothing is lost: the job's cleanup removes it


if __name__ == "__main__":
    unittest.main()
