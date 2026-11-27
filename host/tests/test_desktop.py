import subprocess
import unittest
from pathlib import Path
from unittest import mock

from nagare_host import desktop
from nagare_host.errors import TIMEOUT, UNSUPPORTED, HostError
from nagare_host.proc import Captured

PROGRAMS = {"gdbus": "/usr/bin/gdbus", "xdg-open": "/usr/bin/xdg-open"}


class DesktopTest(unittest.TestCase):
    """Every command is mocked: no window ever opens during the tests."""

    def setUp(self):
        self.programs = dict(PROGRAMS)
        self.run_capture = self.patch("nagare_host.desktop.proc.run_capture", return_value=Captured(0, b"()\n", ""))
        self.popen = self.patch("nagare_host.desktop.subprocess.Popen")
        self.popen.return_value.wait.return_value = 0
        self.patch("nagare_host.desktop.find_program", side_effect=self.programs.get)

    def patch(self, target, **kwargs):
        patcher = mock.patch(target, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_reveal_over_dbus(self):
        desktop.reveal(Path("/home/u/Scaricati/Nagare/it's \\ odd.mp4"))
        args = self.run_capture.call_args.args[0]
        self.assertEqual(args[:9], ["/usr/bin/gdbus", "call", "--session", "--dest", "org.freedesktop.FileManager1",
                                    "--object-path", "/org/freedesktop/FileManager1", "--method",
                                    "org.freedesktop.FileManager1.ShowItems"])
        self.assertEqual(args[9:], ["['file:///home/u/Scaricati/Nagare/it%27s%20%5C%20odd.mp4']", '""'])
        self.popen.assert_not_called()

    def test_open_folder_over_dbus(self):
        desktop.open_folder(Path("/home/u/Scaricati/Nagare"))
        self.assertEqual(self.run_capture.call_args.args[0][8], "org.freedesktop.FileManager1.ShowFolders")
        self.popen.assert_not_called()

    def test_falls_back_to_xdg_open(self):
        failures = [Captured(1, b"", "Error: ServiceUnknown"), HostError(TIMEOUT, "x"), OSError("no exec")]
        for failure in failures:
            with self.subTest(failure=failure):
                self.run_capture.side_effect = [failure]
                self.popen.reset_mock()
                with self.assertLogs("nagare_host.desktop", "INFO"):
                    desktop.reveal(Path("/home/u/Nagare/a.mp4"))
                self.assertEqual(self.popen.call_args.args[0], ["/usr/bin/xdg-open", "/home/u/Nagare"])
                kwargs = self.popen.call_args.kwargs
                self.assertEqual((kwargs["stdin"], kwargs["stdout"], kwargs["stderr"]), (subprocess.DEVNULL,) * 3)

    def test_without_gdbus(self):
        del self.programs["gdbus"]
        desktop.open_folder(Path("/home/u/Nagare"))
        self.run_capture.assert_not_called()
        self.assertEqual(self.popen.call_args.args[0], ["/usr/bin/xdg-open", "/home/u/Nagare"])

    def test_xdg_open_still_running_counts_as_success(self):
        self.run_capture.return_value = Captured(1, b"", "no service")
        self.popen.return_value.wait.side_effect = subprocess.TimeoutExpired("xdg-open", 5)
        with self.assertLogs("nagare_host.desktop", "INFO"):
            desktop.open_folder(Path("/home/u/Nagare"))

    def test_unsupported(self):
        self.run_capture.return_value = Captured(1, b"", "no service")
        self.popen.return_value.wait.return_value = 4
        with self.assertLogs("nagare_host.desktop", "INFO"), self.assertRaises(HostError) as caught:
            desktop.open_folder(Path("/home/u/Nagare"))
        self.assertEqual(caught.exception.code, UNSUPPORTED)
        del self.programs["xdg-open"]
        with self.assertLogs("nagare_host.desktop", "INFO"), self.assertRaises(HostError) as caught:
            desktop.open_folder(Path("/home/u/Nagare"))
        self.assertEqual(caught.exception.code, UNSUPPORTED)


if __name__ == "__main__":
    unittest.main()
