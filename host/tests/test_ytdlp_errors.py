import unittest
from pathlib import Path

from nagare_host import ytdlp_errors
from nagare_host.errors import (DOWNLOAD_FAILED, LOGIN_REQUIRED, NO_SPACE, PROBE_FAILED, UNAVAILABLE,
                                UNSUPPORTED_URL)

FIXTURES = Path(__file__).parent / "fixtures"


class ErrorTest(unittest.TestCase):
    def classify(self, error_line, code=PROBE_FAILED):
        return ytdlp_errors.classify_error("WARNING: something harmless\n" + error_line + "\n", code)

    def assertClassified(self, error_line, code, phase=PROBE_FAILED):
        error = self.classify(error_line, phase)
        self.assertEqual(error.code, code, error_line)
        self.assertTrue(error.message.endswith("."), error.message)

    def test_instagram_without_cookies(self):
        stderr = (FIXTURES / "instagram-no-cookies.stderr").read_text(encoding="utf-8")
        error = ytdlp_errors.classify_error(stderr, PROBE_FAILED)
        self.assertEqual(error.code, LOGIN_REQUIRED)
        self.assertIn("«Consenti accesso»", error.message)  # the button that shares the cookies

    def test_login_required(self):
        for line in (
            "ERROR: [youtube] jNQXAC9IVRw: Sign in to confirm you’re not a bot. Use --cookies-from-browser "
            "or --cookies for the authentication.",
            "ERROR: [youtube] jNQXAC9IVRw: Sign in to confirm your age. This video may be inappropriate "
            "for some users. Use --cookies-from-browser or --cookies for the authentication.",
            "ERROR: [Instagram] C0x8Ql0Ps9W: This content is only available for registered users who "
            "follow this account. Use --cookies, --cookies-from-browser, --username and --password",
            "ERROR: [Instagram] C0x8Ql0Ps9W: The webpage request was redirected to the login page.",
        ):
            self.assertClassified(line, LOGIN_REQUIRED)

    def test_unavailable(self):
        for line in (
            "ERROR: [youtube] jNQXAC9IVRw: Private video. Sign in if you've been granted access to this "
            "video. Use --cookies-from-browser or --cookies for the authentication.",
            "ERROR: [youtube] jNQXAC9IVRw: Video unavailable. This video has been removed by the uploader",
            # Wording yt-dlp 2026.11 prints for an id that does not exist (seen in the end-to-end run).
            "ERROR: [youtube] aaaaaaaaaaa: This video is unavailable",
            "ERROR: [youtube] jNQXAC9IVRw: Video unavailable. This video is no longer available because "
            "the YouTube account associated with this video has been terminated.",
            "ERROR: [youtube] jNQXAC9IVRw: Join this channel to get access to members-only content like "
            "this video, and other exclusive perks.",
            "ERROR: [youtube] jNQXAC9IVRw: The uploader has not made this video available in your country",
            "ERROR: [youtube] jNQXAC9IVRw: Premieres in 2 hours",
            "ERROR: [youtube] jNQXAC9IVRw: This video is DRM protected",
            "ERROR: [Instagram] C0x8Ql0Ps9W: There is no video in this post",
        ):
            self.assertClassified(line, UNAVAILABLE)

    def test_phase_codes(self):
        missing_format = ("ERROR: [youtube] jNQXAC9IVRw: Requested format is not available. "
                          "Use --list-formats for a list of available formats")
        self.assertClassified(missing_format, PROBE_FAILED)
        self.assertClassified(missing_format, DOWNLOAD_FAILED, phase=DOWNLOAD_FAILED)
        network = ("ERROR: [youtube] jNQXAC9IVRw: Unable to download webpage: <urlopen error [Errno -3] "
                   "Temporary failure in name resolution>")
        self.assertIn("rete", self.classify(network).message)
        rate_limited = "ERROR: [youtube] x: Unable to download webpage: HTTP Error 429: Too Many Requests"
        self.assertIn("Troppe richieste", self.classify(rate_limited, DOWNLOAD_FAILED).message)

    def test_every_network_wording(self):
        # One line per alternative of the network rule: a line matching several of them at once
        # would keep passing if any single alternative were dropped (found by mutation testing).
        for line in (
            "ERROR: [youtube] x: Unable to download webpage: HTTP Error 502: Bad Gateway",
            "ERROR: [youtube] x: Unable to download API page: HTTP Error 500: Internal Server Error",
            "ERROR: [youtube] x: <urlopen error [Errno 101]>",
            "ERROR: [youtube] x: TransportError: read failed",
            "ERROR: [youtube] x: The read operation timed out",
            "ERROR: [youtube] x: [Errno -3] Temporary failure in name resolution",
            "ERROR: [youtube] x: [Errno 101] Network is unreachable",
            "ERROR: [youtube] x: [Errno 111] Connection refused",
            "ERROR: [youtube] x: [Errno 104] Connection reset by peer",
        ):
            with self.subTest(line=line):
                error = self.classify(line, DOWNLOAD_FAILED)
                self.assertEqual(error.code, DOWNLOAD_FAILED)
                self.assertIn("rete", error.message)

    def test_specific_codes(self):
        forbidden = self.classify("ERROR: unable to download video data: HTTP Error 403: Forbidden")
        self.assertEqual(forbidden.code, DOWNLOAD_FAILED)
        self.assertIn("aggiorna yt-dlp", forbidden.message)
        self.assertClassified("ERROR: unable to write data: [Errno 28] No space left on device", NO_SPACE,
                              phase=DOWNLOAD_FAILED)
        self.assertClassified("ERROR: Unsupported URL: https://www.youtube.com/feed/history", UNSUPPORTED_URL)

    def test_only_error_lines_count(self):
        stderr = ("WARNING: [youtube] Sign in to confirm you’re not a bot\n"
                  "ERROR: [youtube] jNQXAC9IVRw: something new\n")
        self.assertEqual(ytdlp_errors.classify_error(stderr, DOWNLOAD_FAILED).code, DOWNLOAD_FAILED)
        self.assertEqual(ytdlp_errors.classify_error("", PROBE_FAILED).message, "Analisi non riuscita.")


if __name__ == "__main__":
    unittest.main()
