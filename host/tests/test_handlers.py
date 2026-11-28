import unittest
from unittest import mock

from nagare_host import handlers
from nagare_host.handlers import HANDLERS

# Every type of docs/PROTOCOL.md except those the service worker answers itself.
HOST_TYPES = {"host.hello", "media.probe", "media.download", "convert.begin", "convert.chunk",
              "convert.commit", "job.cancel", "folder.open", "tools.update", "poundsad.status", "poundsad.send"}


class HandlersTest(unittest.TestCase):
    def test_table_covers_the_protocol(self):
        self.assertEqual(set(HANDLERS), HOST_TYPES)

    def test_handlers_resolve_at_first_use(self):
        missing = handlers._lazy("no_such_module", "handle")  # building the table imports nothing
        with self.assertRaises(ModuleNotFoundError):
            missing(None, {})
        with mock.patch("nagare_host.core_handlers.handle_cancel", return_value={"ok": 1}) as cancel:
            self.assertEqual(HANDLERS["job.cancel"]("ctx", {"jobId": "j1"}), {"ok": 1})
        cancel.assert_called_once_with("ctx", {"jobId": "j1"})


if __name__ == "__main__":
    unittest.main()
