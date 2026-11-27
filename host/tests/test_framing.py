import io
import json
import struct
import unittest

from nagare_host.framing import FrameError, MessageError, encode_message, read_message, write_frame


def frame(body: bytes) -> bytes:
    return struct.pack("=I", len(body)) + body


class ReadTest(unittest.TestCase):
    def read(self, data: bytes, max_bytes: int = 1024):
        return read_message(io.BytesIO(data), max_bytes=max_bytes)

    def test_reads_messages_in_native_byte_order(self):
        stream = io.BytesIO(frame(b'{"id":"1","type":"host.hello"}') + frame('{"t":"流"}'.encode()))
        self.assertEqual(read_message(stream, max_bytes=1024), {"id": "1", "type": "host.hello"})
        self.assertEqual(read_message(stream, max_bytes=1024), {"t": "流"})
        self.assertIsNone(read_message(stream, max_bytes=1024))  # clean end between frames

    def test_broken_framing(self):
        for data in (b"\x05\x00", frame(b'{"a":1}')[:-1]):
            with self.subTest(data=data), self.assertRaises(FrameError):
                self.read(data)

    def test_oversized_frame_is_refused_before_reading_it(self):
        stream = io.BytesIO(struct.pack("=I", 2048) + b"x" * 2048)
        with self.assertRaises(FrameError):
            read_message(stream, max_bytes=1024)
        self.assertEqual(stream.tell(), 4)

    def test_bad_bodies_keep_the_stream_in_sync(self):
        stream = io.BytesIO(frame(b"\xff\xfe") + frame(b"{nope") + frame(b"[1]") + frame(b"") + frame(b"{}"))
        for _ in range(4):
            with self.assertRaises(MessageError):
                read_message(stream, max_bytes=1024)
        self.assertEqual(read_message(stream, max_bytes=1024), {})


class WriteTest(unittest.TestCase):
    def test_encodes_ascii_json(self):
        data = encode_message({"title": "流れ", "odd": "\ud800"}, max_bytes=1024)
        (length,) = struct.unpack("=I", data[:4])
        self.assertEqual(length, len(data) - 4)
        self.assertTrue(data[4:].isascii())
        self.assertEqual(json.loads(data[4:]), {"title": "流れ", "odd": "\ud800"})

    def test_refuses_what_the_browser_could_not_take(self):
        for message in ({"x": "a" * 100}, {"progress": float("nan")}, {"path": object()}):
            with self.subTest(message=message), self.assertRaises(ValueError):
                encode_message(message, max_bytes=64)

    def test_write_flushes(self):
        stream = io.BufferedWriter(io.BytesIO())
        write_frame(stream, b"abc")
        self.assertEqual(stream.raw.getvalue(), b"abc")


if __name__ == "__main__":
    unittest.main()
