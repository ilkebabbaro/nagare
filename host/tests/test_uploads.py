import base64
import errno
import stat
import tempfile
import threading
import time
import unittest
from pathlib import Path

from nagare_host.errors import NO_SPACE, UPLOAD_INVALID, HostError
from nagare_host.uploads import Upload, base64_length


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


class UploadTestCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    def make_upload(self, size=10, chunk_bytes=4):
        upload = Upload(self.directory, size, chunk_bytes)
        self.addCleanup(upload.discard)
        return upload

    def assertRejected(self, call, code=UPLOAD_INVALID):
        with self.assertRaises(HostError) as caught:
            call()
        self.assertEqual(caught.exception.code, code)
        return caught.exception


class ChunkTest(UploadTestCase):
    def test_chunks_in_order(self):
        upload = self.make_upload()
        self.assertEqual(stat.S_IMODE(upload.path.stat().st_mode), 0o600)
        self.assertEqual(upload.write(0, b64(b"0123")), 4)
        self.assertEqual(upload.write(4, b64(b"4567")), 8)
        self.assertEqual(upload.write(8, b64(b"89")), 10)
        upload.finish()
        self.assertEqual(upload.path.read_bytes(), b"0123456789")

    def test_offset_must_match_what_was_received(self):
        upload = self.make_upload()
        upload.write(0, b64(b"0123"))
        self.assertRejected(lambda: upload.write(0, b64(b"0123")))  # repeated
        self.assertRejected(lambda: upload.write(6, b64(b"6789")))  # skipped ahead
        self.assertEqual(upload.received, 4)

    def test_invalid_chunks(self):
        upload = self.make_upload()
        for data in ("not base64!", "QUJD=", "QUJDRA", "QUJ DRA==", "ÀÉ", "", b64(b"01234")):
            with self.subTest(data=data):
                self.assertRejected(lambda: upload.write(0, data))
        self.assertEqual(upload.received, 0)

    def test_never_past_the_announced_size(self):
        upload = self.make_upload(size=5)
        upload.write(0, b64(b"0123"))
        self.assertRejected(lambda: upload.write(4, b64(b"45")))

    def test_commit_needs_every_byte(self):
        upload = self.make_upload()
        upload.write(0, b64(b"0123"))
        self.assertRejected(upload.finish)
        self.assertTrue(upload.receiving)
        upload.write(4, b64(b"4567"))
        upload.write(8, b64(b"89"))
        upload.finish()
        self.assertFalse(upload.receiving)
        self.assertRejected(lambda: upload.write(10, b64(b"x")))  # nothing after the commit
        self.assertRejected(upload.finish)

    def test_discard_deletes_the_file(self):
        upload = self.make_upload()
        upload.write(0, b64(b"0123"))
        upload.discard()
        upload.discard()  # idempotent
        self.assertFalse(upload.path.exists())
        self.assertRejected(lambda: upload.write(4, b64(b"4567")))

    def test_full_disk(self):
        class FullDisk:
            def write(self, data):
                raise OSError(errno.ENOSPC, "No space left on device")

            def close(self):
                self.write(b"buffered bytes")

        upload = self.make_upload(size=4)
        upload._file.close()
        upload._file = FullDisk()
        self.assertRejected(lambda: upload.write(0, b64(b"0123")), code=NO_SPACE)
        upload.received = 4  # as if the bytes had reached the buffer, not the disk
        self.assertRejected(upload.finish, code=NO_SPACE)
        self.assertTrue(upload.receiving)  # not complete: the job must end with the error

    def test_base64_length(self):
        self.assertEqual(base64_length(1024 * 1024), len(b64(bytes(1024 * 1024))))
        self.assertEqual(base64_length(1), 4)


class WatchdogTest(UploadTestCase):
    def watch(self, upload, idle):
        fired = threading.Event()
        calls = []
        upload.watch(idle, lambda: (calls.append(1), fired.set()))
        return fired, calls

    def test_an_idle_upload_expires_once(self):
        upload = self.make_upload()
        fired, calls = self.watch(upload, 0.2)
        self.assertTrue(fired.wait(2))
        time.sleep(0.3)
        self.assertEqual(calls, [1])
        self.assertFalse(upload.receiving)
        self.assertRejected(lambda: upload.write(0, b64(b"0123")))
        self.assertRejected(upload.finish)

    def test_chunks_keep_it_alive(self):
        upload = self.make_upload(size=40)
        fired, _ = self.watch(upload, 0.3)
        for offset in range(0, 20, 4):
            time.sleep(0.1)
            upload.write(offset, b64(b"abcd"))
        self.assertFalse(fired.is_set())
        self.assertTrue(fired.wait(2))

    def test_commit_and_discard_stop_it(self):
        complete = self.make_upload(size=4)
        complete.write(0, b64(b"abcd"))
        fired_complete, _ = self.watch(complete, 0.2)
        complete.finish()
        discarded = self.make_upload()
        fired_discarded, _ = self.watch(discarded, 0.2)
        discarded.discard()
        time.sleep(0.4)
        self.assertFalse(fired_complete.is_set())
        self.assertFalse(fired_discarded.is_set())


if __name__ == "__main__":
    unittest.main()
