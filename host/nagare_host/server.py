"""The request loop: reads frames, runs handlers, writes responses and job events."""

import logging
import threading
import time
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from typing import BinaryIO

from . import framing
from .config import Limits
from .context import Context
from .errors import BAD_REQUEST, INTERNAL, INTERNAL_MESSAGE, HostError
from .handlers import Handler

log = logging.getLogger(__name__)

MAX_ID_LENGTH = 64
# Run on the reader thread, in arrival order: chunks are quick and must never be reordered.
INLINE_TYPES = frozenset({"convert.chunk"})
# A probe may take minutes: leave room so that hello and cancel never queue behind probes.
REQUEST_WORKERS = 8


class Server:
    def __init__(self, handlers: Mapping[str, Handler], reader: BinaryIO, writer: BinaryIO, limits: Limits):
        self._handlers = handlers
        self._reader = reader
        self._writer = writer
        self._limits = limits
        self._write_lock = threading.Lock()
        self._requests = ThreadPoolExecutor(REQUEST_WORKERS, thread_name_prefix="request")

    def serve(self, context: Context) -> int:
        """Answers requests until the browser closes the stream; returns the exit status."""
        try:
            return self._read_loop(context)
        finally:
            context.jobs.shutdown()
            self._requests.shutdown(cancel_futures=True)  # nobody is left to read the answers

    def send_job_event(self, job: dict) -> None:
        """The JobManager's emit callback. Never raises: a lost event must not break a job."""
        try:
            frame = framing.encode_message({"event": "job", "job": job}, max_bytes=self._limits.max_outgoing_frame)
        except ValueError as error:
            log.error("event for job %s not sent: %s", job.get("id"), error)
            return
        self._write(frame)

    def _read_loop(self, context: Context) -> int:
        while True:
            try:
                message = framing.read_message(self._reader, max_bytes=self._limits.max_incoming_frame)
            except framing.MessageError as error:
                log.warning("message ignored: %s", error)
                continue
            except (framing.FrameError, OSError) as error:
                log.error("closing the connection: %s", error)
                return 1
            if message is None:
                log.info("the browser closed the connection")
                return 0
            self._dispatch(context, message)

    def _dispatch(self, context: Context, message: dict) -> None:
        request_id = message.get("id")
        if not isinstance(request_id, str) or len(request_id) > MAX_ID_LENGTH:
            log.warning("message without a valid id ignored")  # there is no way to answer it
            return
        kind = message.get("type")
        payload = message.get("payload", {})
        if not isinstance(kind, str) or not isinstance(payload, dict):
            self._send_error(request_id, HostError(BAD_REQUEST, "Richiesta non valida."))
        elif kind not in self._handlers:
            self._send_error(request_id, HostError(BAD_REQUEST, "Tipo di richiesta sconosciuto."))
        elif kind in INLINE_TYPES:
            self._handle(context, request_id, kind, payload)
        else:
            self._requests.submit(self._handle, context, request_id, kind, payload)

    def _handle(self, context: Context, request_id: str, kind: str, payload: dict) -> None:
        """Runs one handler and sends its one response, whatever happens."""
        started = time.monotonic()
        try:
            result = self._handlers[kind](context, payload)
            if not isinstance(result, dict):
                raise TypeError(f"the handler returned {type(result).__name__}, not dict")
        except HostError as error:
            log.info("%s %s: %s", kind, request_id, error.code)
            self._send_error(request_id, error)
        except Exception:
            log.exception("%s %s failed", kind, request_id)
            self._send_error(request_id, HostError(INTERNAL, INTERNAL_MESSAGE))
        else:
            log.debug("%s %s answered in %.0f ms", kind, request_id, (time.monotonic() - started) * 1000)
            self._send({"id": request_id, "ok": True, "result": result})

    def _send_error(self, request_id: str, error: HostError) -> None:
        self._send({"id": request_id, "ok": False, "error": {"code": error.code, "message": error.message}})

    def _send(self, response: dict) -> None:
        try:
            frame = framing.encode_message(response, max_bytes=self._limits.max_outgoing_frame)
        except ValueError as error:
            log.error("response to %s replaced by INTERNAL: %s", response["id"], error)
            internal = {"id": response["id"], "ok": False, "error": {"code": INTERNAL, "message": INTERNAL_MESSAGE}}
            frame = framing.encode_message(internal, max_bytes=self._limits.max_outgoing_frame)
        self._write(frame)

    def _write(self, frame: bytes) -> None:
        try:
            with self._write_lock:  # frames from different threads must never interleave
                framing.write_frame(self._writer, frame)
        except OSError as error:
            log.info("cannot write to the browser: %s", error)  # it is gone; the reader sees EOF next
