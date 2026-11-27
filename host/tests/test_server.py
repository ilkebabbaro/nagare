import json
import os
import struct
import threading
import unittest

from nagare_host import framing
from nagare_host.config import Limits
from nagare_host.context import Context
from nagare_host.errors import BAD_REQUEST, INTERNAL, INTERNAL_MESSAGE, HostError
from nagare_host.server import Server


class FakeJobs:
    def __init__(self):
        self.shut_down = threading.Event()

    def shutdown(self):
        self.shut_down.set()


class Connection:
    """A server running on a thread, talked to through pipes like the browser does."""

    def __init__(self, test, handlers, limits=Limits()):
        to_host, self._input = os.pipe()
        from_host, to_test = os.pipe()
        self._server_files = [os.fdopen(to_host, "rb"), os.fdopen(to_test, "wb")]
        self.output = os.fdopen(from_host, "rb")
        self.server = Server(handlers, *self._server_files, limits)
        self.jobs = FakeJobs()
        self.exit_status = None
        self.thread = threading.Thread(target=self._serve, name="reader")
        self.thread.start()
        test.addCleanup(self.close)

    def _serve(self):
        self.exit_status = self.server.serve(Context(config=None, tools=None, jobs=self.jobs))

    def send(self, message):
        self.send_raw(json.dumps(message).encode())

    def send_raw(self, body: bytes, length: int | None = None):
        os.write(self._input, struct.pack("=I", len(body) if length is None else length) + body)

    def receive(self):
        return framing.read_message(self.output, max_bytes=1024**2)

    def close_input(self):
        if self._input is not None:
            os.close(self._input)
            self._input = None

    def close(self):
        """Ends the connection like the browser does; returns the server's exit status."""
        self.close_input()
        self.output.close()  # a write still pending then fails instead of blocking forever
        self.thread.join(10)
        for file in self._server_files:
            file.close()
        return self.exit_status


def echo(ctx, payload):
    return {"payload": payload, "thread": threading.current_thread().name}


class ServerTest(unittest.TestCase):
    def test_answers_a_request(self):
        connection = Connection(self, {"host.hello": echo})
        connection.send({"id": "1", "type": "host.hello"})
        response = connection.receive()
        self.assertEqual(response["id"], "1")
        self.assertIs(response["ok"], True)
        self.assertEqual(response["result"]["payload"], {})  # payload defaults to {}
        self.assertTrue(response["result"]["thread"].startswith("request"))

    def test_bad_envelopes(self):
        connection = Connection(self, {"host.hello": echo})
        with self.assertLogs("nagare_host.server", "WARNING") as logs:
            connection.send({"type": "host.hello"})  # no id: nothing to answer to
            connection.send({"id": 7, "type": "host.hello"})
            connection.send({"id": "x" * 65, "type": "host.hello"})
            connection.send({"id": "a", "type": "media.unknown"})
            connection.send({"id": "b", "type": 3})
            connection.send({"id": "c", "type": "host.hello", "payload": [1]})
            connection.send({"id": "d", "type": "host.hello", "payload": None})
            connection.send_raw(b"{not json")
            connection.send({"id": "x" * 64, "type": "host.hello"})
            responses = [connection.receive() for _ in range(5)]
        self.assertEqual(len(logs.records), 4)  # three ids, one body
        self.assertEqual([(r["id"], r["error"]["code"]) for r in responses[:4]],
                         [("a", BAD_REQUEST), ("b", BAD_REQUEST), ("c", BAD_REQUEST), ("d", BAD_REQUEST)])
        self.assertEqual(responses[4]["id"], "x" * 64)
        self.assertIs(responses[4]["ok"], True)

    def test_handler_failures(self):
        url_error = {"code": "UNSUPPORTED_URL",
                     "message": "Sono supportati solo indirizzi https di YouTube e Instagram."}

        def expected_failure(ctx, payload):
            raise HostError(url_error["code"], url_error["message"])

        def bug(ctx, payload):
            raise RuntimeError("secret detail")

        handlers = {"media.probe": expected_failure, "media.download": bug,
                    "folder.open": lambda ctx, payload: None, "tools.update": lambda ctx, payload: {"x": "y" * 500}}
        connection = Connection(self, handlers, Limits(max_outgoing_frame=300))
        with self.assertLogs("nagare_host.server") as logs:
            for request_id, kind in enumerate(handlers):
                connection.send({"id": str(request_id), "type": kind})
            responses = sorted((connection.receive() for _ in handlers), key=lambda r: r["id"])
        self.assertEqual(responses[0]["error"], url_error)
        for response in responses[1:]:  # bug, non-dict result, response over the frame limit
            self.assertEqual(response["error"], {"code": INTERNAL, "message": INTERNAL_MESSAGE})
        self.assertIn("secret detail", "\n".join(logs.output))  # the details go to the log only

    def test_chunks_run_inline_and_in_order(self):
        seen = []

        def chunk(ctx, payload):
            seen.append((payload["offset"], threading.current_thread().name))
            return {"received": payload["offset"] + 1}

        connection = Connection(self, {"convert.chunk": chunk})
        for offset in range(20):
            connection.send({"id": str(offset), "type": "convert.chunk", "payload": {"offset": offset}})
        responses = [connection.receive() for _ in range(20)]
        self.assertEqual([r["id"] for r in responses], [str(offset) for offset in range(20)])
        self.assertEqual(seen, [(offset, "reader") for offset in range(20)])

    def test_slow_request_does_not_block_others(self):
        release = threading.Event()

        def slow_probe(ctx, payload):
            release.wait(5)
            return {"probe": True}

        connection = Connection(self, {"media.probe": slow_probe, "job.cancel": lambda ctx, payload: {}})
        connection.send({"id": "probe", "type": "media.probe"})
        connection.send({"id": "cancel", "type": "job.cancel"})
        self.assertEqual(connection.receive()["id"], "cancel")
        release.set()
        self.assertEqual(connection.receive()["id"], "probe")

    def test_events_and_responses_never_interleave(self):
        connection = Connection(self, {"host.hello": echo})
        snapshot = {"id": "j0123456789ab", "status": "running", "progress": 0.5, "title": "流" * 100}

        def emit_many():
            for _ in range(50):
                connection.server.send_job_event(snapshot)

        threads = [threading.Thread(target=emit_many) for _ in range(8)]
        for thread in threads:
            thread.start()
        for request_id in range(20):
            connection.send({"id": str(request_id), "type": "host.hello"})
        messages = [connection.receive() for _ in range(8 * 50 + 20)]
        for thread in threads:
            thread.join()
        self.assertEqual(sum(1 for m in messages if m.get("event") == "job" and m["job"] == snapshot), 400)
        self.assertEqual(sorted(m["id"] for m in messages if "event" not in m), sorted(str(i) for i in range(20)))

    def test_unsendable_event_is_dropped(self):
        connection = Connection(self, {"host.hello": echo})
        with self.assertLogs("nagare_host.server", "ERROR"):
            connection.server.send_job_event({"id": "j1", "progress": float("nan")})
        connection.send({"id": "1", "type": "host.hello"})
        self.assertEqual(connection.receive()["id"], "1")

    def test_end_of_stream_shuts_down(self):
        connection = Connection(self, {"host.hello": echo})
        with self.assertLogs("nagare_host.server", "INFO"):
            self.assertEqual(connection.close(), 0)
        self.assertTrue(connection.jobs.shut_down.is_set())

    def test_framing_violations_close_the_connection(self):
        for length, body in ((64 * 1024**2 + 1, b""), (10, b"{}")):  # oversized, then truncated
            with self.subTest(length=length):
                connection = Connection(self, {"host.hello": echo})
                with self.assertLogs("nagare_host.server", "ERROR"):
                    connection.send_raw(body, length=length)
                    connection.close_input()
                    connection.thread.join(10)
                self.assertEqual(connection.exit_status, 1)
                self.assertTrue(connection.jobs.shut_down.is_set())


if __name__ == "__main__":
    unittest.main()
