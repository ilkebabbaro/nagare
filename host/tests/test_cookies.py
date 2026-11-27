import http.cookiejar
import stat
import tempfile
import time
import unittest
from pathlib import Path

from nagare_host.cookies import SESSION_LIFETIME, Cookie, cookie_file, parse_cookies, to_netscape
from nagare_host.errors import BAD_REQUEST, HostError

SESSION_ID = {"name": "sessionid", "value": "s3cr3t%3Avalue", "domain": ".instagram.com", "path": "/",
              "secure": True, "httpOnly": True, "expires": 1795736000}


def cookie(**changes):
    return {**SESSION_ID, **changes}


class ParseTest(unittest.TestCase):
    def test_valid_cookies(self):
        cookies = parse_cookies({"cookies": [
            SESSION_ID,
            {"name": "csrftoken", "value": "abc", "domain": "www.instagram.com", "expires": 1795736000.75},
            {"name": "rur", "value": "", "domain": "instagram.com", "expires": None},
        ]})
        self.assertEqual(cookies, [
            Cookie("sessionid", "s3cr3t%3Avalue", ".instagram.com", "/", True, True, 1795736000),
            Cookie("csrftoken", "abc", "www.instagram.com", "/", False, False, 1795736000),
            Cookie("rur", "", "instagram.com", "/", False, False, None),
        ])

    def test_absent_means_none(self):
        self.assertEqual(parse_cookies({}), [])
        self.assertEqual(parse_cookies({"cookies": None}), [])

    def test_invalid_cookies(self):
        cases = {
            "too many": [SESSION_ID] * 201,
            "not an object": ["sessionid=x"],
            "other site": [cookie(domain=".youtube.com")],
            "look-alike site": [cookie(domain="instagram.com.example.org")],
            "suffix trick": [cookie(domain="evil.com#.instagram.com")],
            "tab in value": [cookie(value="a\tb")],
            "newline in name": [cookie(name="a\nb")],
            "empty name": [cookie(name="")],
            "long name": [cookie(name="n" * 257)],
            "long value": [cookie(value="v" * 4097)],
            "relative path": [cookie(path="p")],
            "text expiry": [cookie(expires="tomorrow")],
            "boolean expiry": [cookie(expires=True)],
            "negative expiry": [cookie(expires=-1)],
            "text flag": [cookie(secure="yes")],
            "not a list": "sessionid=x",
        }
        for case, cookies in cases.items():
            with self.subTest(case), self.assertRaises(HostError) as caught:
                parse_cookies({"cookies": cookies})
            self.assertEqual(caught.exception.code, BAD_REQUEST)
            self.assertNotIn("s3cr3t", caught.exception.message)  # values never reach messages


class NetscapeTest(unittest.TestCase):
    def test_format(self):
        cookies = [Cookie("sessionid", "v1", ".instagram.com", "/", True, True, 1795736000),
                   Cookie("csrftoken", "v2", "www.instagram.com", "/api", False, False, None)]
        self.assertEqual(to_netscape(cookies, now=1_000_000.9).splitlines(), [
            "# Netscape HTTP Cookie File",
            "#HttpOnly_.instagram.com\tTRUE\t/\tTRUE\t1795736000\tsessionid\tv1",
            f"www.instagram.com\tFALSE\t/api\tFALSE\t{1_000_000 + SESSION_LIFETIME}\tcsrftoken\tv2",
        ])

    def test_the_file_loads_with_every_cookie(self):
        # yt-dlp's cookie jar is built on MozillaCookieJar, whose loader checks the subdomain flag.
        next_month = int(time.time()) + 30 * 24 * 3600
        cookies = parse_cookies({"cookies": [
            cookie(expires=next_month),
            cookie(name="ds_user_id", domain="www.instagram.com", httpOnly=False, expires=None),
        ]})
        with tempfile.TemporaryDirectory() as directory, cookie_file(cookies, Path(directory)) as path:
            jar = http.cookiejar.MozillaCookieJar()
            jar.load(str(path))  # strict defaults: session ("discard") and expired cookies are skipped
        loaded = {item.name: item for item in jar}
        self.assertEqual(sorted(loaded), ["ds_user_id", "sessionid"])
        self.assertTrue(loaded["sessionid"].has_nonstandard_attr(http.cookiejar.HTTPONLY_ATTR))
        self.assertFalse(loaded["ds_user_id"].has_nonstandard_attr(http.cookiejar.HTTPONLY_ATTR))
        self.assertTrue(loaded["sessionid"].secure)
        self.assertFalse(loaded["ds_user_id"].domain_initial_dot)
        self.assertFalse(loaded["ds_user_id"].discard)


class CookieFileTest(unittest.TestCase):
    def test_private_while_used_then_deleted(self):
        cookies = parse_cookies({"cookies": [SESSION_ID]})
        with tempfile.TemporaryDirectory() as directory:
            with cookie_file(cookies, Path(directory)) as path:
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
                self.assertIn("\tsessionid\ts3cr3t%3Avalue", path.read_text(encoding="utf-8"))
            self.assertFalse(path.exists())
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_deleted_when_the_run_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(RuntimeError), cookie_file([], Path(directory)) as path:
                path.with_name("cookies.txt.tmp").write_text("written back by yt-dlp")
                raise RuntimeError("yt-dlp failed")
            self.assertEqual(list(Path(directory).iterdir()), [])


if __name__ == "__main__":
    unittest.main()
