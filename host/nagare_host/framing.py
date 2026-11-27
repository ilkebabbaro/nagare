"""Native-messaging frames: a 32-bit length in native byte order, then a UTF-8 JSON object."""

import json
import struct
from typing import BinaryIO

_HEADER = struct.Struct("=I")  # Chromium writes the length in the machine's own byte order


class FrameError(Exception):
    """The byte stream broke the framing: the connection cannot go on."""


class MessageError(ValueError):
    """A complete frame whose body is not a UTF-8 JSON object; the stream is still in sync."""


def read_message(stream: BinaryIO, *, max_bytes: int) -> dict | None:
    """The next message, or None when the stream ends cleanly between frames."""
    header = _read_exactly(stream, _HEADER.size)
    if not header:
        return None
    if len(header) < _HEADER.size:
        raise FrameError("the stream ended inside a frame header")
    (length,) = _HEADER.unpack(header)
    if length > max_bytes:
        raise FrameError(f"incoming frame of {length} bytes is over the {max_bytes} byte limit")
    body = _read_exactly(stream, length)
    if len(body) < length:
        raise FrameError("the stream ended inside a frame")
    try:
        message = json.loads(body.decode("utf-8"))
    except ValueError as error:  # UnicodeDecodeError and JSONDecodeError alike
        raise MessageError(f"the frame is not UTF-8 JSON: {error}") from None
    if not isinstance(message, dict):
        raise MessageError("the frame is not a JSON object")
    return message


def encode_message(message: dict, *, max_bytes: int) -> bytes:
    """The complete frame for a message; ValueError if it is too large or cannot be JSON."""
    try:
        # ASCII output is always encodable, even with lone surrogates; NaN is not valid JSON.
        text = json.dumps(message, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    except TypeError as error:
        raise ValueError(f"the message cannot be encoded: {error}") from None
    body = text.encode("ascii")
    if len(body) > max_bytes:
        raise ValueError(f"outgoing frame of {len(body)} bytes is over the {max_bytes} byte limit")
    return _HEADER.pack(len(body)) + body


def write_frame(stream: BinaryIO, frame: bytes) -> None:
    stream.write(frame)
    stream.flush()


def _read_exactly(stream: BinaryIO, size: int) -> bytes:
    """Up to size bytes: fewer only when the stream ends."""
    data = bytearray()
    while len(data) < size:
        chunk = stream.read(size - len(data))
        if not chunk:
            break
        data += chunk
    return bytes(data)
