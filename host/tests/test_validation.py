import unittest

from nagare_host.errors import BAD_REQUEST, UNSUPPORTED_URL, HostError
from nagare_host.validation import (
    MediaUrl, Section, get_bool, get_enum, get_file_name, get_int, get_list, get_sections, get_str, safe_filename,
    validate_media_url,
)


class FieldGetterTest(unittest.TestCase):
    def assertBadRequest(self, call, field):
        with self.assertRaises(HostError) as caught:
            call()
        self.assertEqual(caught.exception.code, BAD_REQUEST)
        self.assertIn(f"«{field}»", caught.exception.message)

    def test_get_str(self):
        self.assertEqual(get_str({"a": "x"}, "a", max_len=5), "x")
        self.assertEqual(get_str({}, "a", max_len=5, required=False, default="d"), "d")
        self.assertEqual(get_str({"a": None}, "a", max_len=5, required=False), None)
        self.assertBadRequest(lambda: get_str({}, "a", max_len=5), "a")
        self.assertBadRequest(lambda: get_str({"a": None}, "a", max_len=5), "a")
        self.assertBadRequest(lambda: get_str({"a": 3}, "a", max_len=5), "a")
        self.assertBadRequest(lambda: get_str({"a": "toolong"}, "a", max_len=5), "a")

    def test_get_int(self):
        self.assertEqual(get_int({"h": 1080}, "h", min_value=144, max_value=4320), 1080)
        self.assertEqual(get_int({}, "h", min_value=1, max_value=2, required=False, default=2), 2)
        for bad in (True, 1080.0, "1080", 143, 4321):
            self.assertBadRequest(lambda: get_int({"h": bad}, "h", min_value=144, max_value=4320), "h")
        self.assertBadRequest(lambda: get_int({}, "h", min_value=1, max_value=2), "h")

    def test_get_bool(self):
        self.assertIs(get_bool({"b": True}, "b"), True)
        self.assertIs(get_bool({}, "b", default=True), True)
        self.assertBadRequest(lambda: get_bool({"b": 1}, "b"), "b")

    def test_get_enum(self):
        self.assertEqual(get_enum({"m": "audio"}, "m", ("video", "audio")), "audio")
        self.assertEqual(get_enum({}, "m", ("video",), required=False, default="video"), "video")
        self.assertBadRequest(lambda: get_enum({"m": "other"}, "m", ("video", "audio")), "m")
        self.assertBadRequest(lambda: get_enum({"m": ["video"]}, "m", ("video",)), "m")

    def test_get_list(self):
        self.assertEqual(get_list({"c": [1, 2]}, "c", max_items=2), [1, 2])
        self.assertEqual(get_list({}, "c", max_items=2), [])
        self.assertBadRequest(lambda: get_list({"c": [1, 2, 3]}, "c", max_items=2), "c")
        self.assertBadRequest(lambda: get_list({"c": {}}, "c", max_items=2), "c")
        self.assertBadRequest(lambda: get_list({}, "c", max_items=2, required=True), "c")

    def test_get_file_name(self):
        for name in ("Me at the zoo.mp4", "流れ.m4a", "a..b.mp4", ".hidden", "x" * 255):
            self.assertEqual(get_file_name({"file": name}, "file"), name)
        self.assertIsNone(get_file_name({}, "file", required=False))
        for bad in ("", ".", "..", "a/b.mp4", "../x.mp4", "/etc/passwd", "a\\b", "a\x00b", "a\nb",
                    "clip\u202e4pm.exe", 5, "x" * 256):
            with self.subTest(bad=bad):
                self.assertBadRequest(lambda: get_file_name({"file": bad}, "file"), "file")


class SectionsTest(unittest.TestCase):
    def sections(self, *items):
        return get_sections({"sections": list(items)}, "sections")

    def assertRefused(self, *items):
        with self.assertRaises(HostError) as caught:
            self.sections(*items)
        self.assertEqual(caught.exception.code, BAD_REQUEST)
        self.assertIn("«sections»", caught.exception.message)
        return caught.exception.message

    def test_absent_or_empty_is_the_whole_video(self):
        self.assertEqual(get_sections({}, "sections"), [])
        self.assertEqual(get_sections({"sections": None}, "sections"), [])
        self.assertEqual(self.sections(), [])

    def test_sorted_by_start_and_rounded_to_the_millisecond(self):
        self.assertEqual(self.sections({"start": 300, "end": 312.25}, {"start": 83.4, "end": 130.9}),
                         [Section(83.4, 130.9), Section(300.0, 312.25)])
        self.assertEqual(self.sections({"start": 1.00049, "end": 2.0004}), [Section(1.0, 2.0)])
        self.assertEqual(self.sections({"start": 1.2344, "end": 1.7346}), [Section(1.234, 1.735)])
        [section] = self.sections({"start": -0.0001, "end": 1})  # -0.0001 rounds to 0, never "-0"
        self.assertEqual(str(section.start), "0.0")
        self.assertIsInstance(self.sections({"start": 0, "end": 1})[0].end, float)

    def test_limits(self):
        self.assertEqual(self.sections({"start": 0, "end": 0.5}), [Section(0.0, 0.5)])
        self.assertEqual(self.sections({"start": 86399.5, "end": 86400}), [Section(86399.5, 86400.0)])
        self.assertEqual(self.sections({"start": 1.2, "end": 1.7}), [Section(1.2, 1.7)])  # 0.4999… as floats
        self.assertEqual(self.sections({"start": 0.9996, "end": 1.4996}), [Section(1.0, 1.5)])  # rounded first
        self.assertEqual(len(self.sections(*({"start": i, "end": i + 1} for i in range(10)))), 10)
        self.assertRefused(*({"start": i, "end": i + 1} for i in range(11)))
        for start, end in ((0, 0.499), (1, 1.4994), (5, 5), (5, 4), (-1, 2), (-0.001, 2), (86399.6, 86400.1),
                           (0, 86401), (0, 10**400), (10**400, 10**401)):
            with self.subTest(start=start, end=end):
                self.assertRefused({"start": start, "end": end})

    def test_numbers_only(self):
        for value in (True, False, None, "1", [1], {"s": 1}, float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value):
                self.assertRefused({"start": value, "end": 5})
                self.assertRefused({"start": 0, "end": value})

    def test_items_must_be_clips(self):
        for item in (1, "0-5", [0, 5], None, {"start": 0}, {"end": 5}, {}):
            with self.subTest(item=item):
                self.assertRefused(item)
        with self.assertRaises(HostError):
            get_sections({"sections": {"start": 0, "end": 5}}, "sections")

    def test_no_overlap_but_touching_is_fine(self):
        self.assertEqual(self.sections({"start": 5, "end": 10}, {"start": 0, "end": 5}),
                         [Section(0.0, 5.0), Section(5.0, 10.0)])
        self.assertEqual(len(self.sections({"start": 5.0004, "end": 10}, {"start": 0, "end": 5})), 2)  # 5.0 both
        message = self.assertRefused({"start": 0, "end": 5}, {"start": 4.999, "end": 10})
        self.assertIn("sovrappongono", message)
        self.assertRefused({"start": 0, "end": 10}, {"start": 2, "end": 3})  # one inside the other
        self.assertRefused({"start": 0, "end": 5}, {"start": 0, "end": 5})


class MediaUrlTest(unittest.TestCase):
    def assertRejected(self, raw):
        with self.assertRaises(HostError) as caught:
            validate_media_url(raw)
        self.assertEqual(caught.exception.code, UNSUPPORTED_URL)

    def test_accepts_allowed_hosts(self):
        self.assertEqual(validate_media_url("https://www.youtube.com/watch?v=jNQXAC9IVRw"),
                         MediaUrl("https://www.youtube.com/watch?v=jNQXAC9IVRw", "youtube"))
        self.assertEqual(validate_media_url("https://youtu.be/jNQXAC9IVRw").site, "youtube")
        self.assertEqual(validate_media_url("https://music.youtube.com/watch?v=x").site, "youtube")
        self.assertEqual(validate_media_url("https://www.instagram.com/p/C0x8Ql0Ps9W/").site, "instagram")

    def test_normalizes(self):
        self.assertEqual(validate_media_url("  HTTPS://WWW.YouTube.com/watch?v=Ab#t=30 ").url,
                         "https://www.youtube.com/watch?v=Ab")
        self.assertEqual(validate_media_url("https://instagram.com").url, "https://instagram.com/")

    def test_rejects(self):
        for raw in (
            None, 42, "", "http://www.youtube.com/watch?v=x", "ftp://youtube.com/",
            "https://evil.com/watch?v=x", "https://youtube.com.evil.com/", "https://www.youtube.com./",
            "https://user@www.youtube.com/", "https://:pw@www.youtube.com/", "https://@youtube.com/",
            "https://www.youtube.com:443/watch?v=x", "https://www.youtube.com:/",
            "https://[::1]/", "https://www.youtube.com/watch?v=a b", "https://www.youtube.com/\x00",
            "https://www.yоutube.com/",  # Cyrillic о
            "www.youtube.com/watch?v=x", "https:www.youtube.com/watch?v=x",
            "https://www.youtube.com/" + "a" * 2048,
        ):
            with self.subTest(raw=raw):
                self.assertRejected(raw)


class SafeFilenameTest(unittest.TestCase):
    def test_cleans(self):
        cases = {
            "Me at the zoo": "Me at the zoo",
            "AC/DC: Live\\Wembley": "AC DC: Live Wembley",
            "  a\tb\n\nc  ": "a b c",
            "..hidden": "hidden",
            ". . .x": "x",
            "name. . ": "name",
            "nul\x00here\x7f": "nul here",
            "clip‮fdp.mp4": "clip fdp.mp4",
            "lone\ud800surrogate": "lone surrogate",
            "日本語 タイトル": "日本語 タイトル",
            "": "file",
            "...": "file",
            "/": "file",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(safe_filename(raw), expected)

    def test_cuts_on_a_character_boundary(self):
        name = safe_filename("流" * 100, max_bytes=10)  # 3 bytes each
        self.assertEqual(name, "流" * 3)
        self.assertEqual(safe_filename("a" * 300), "a" * 180)
        self.assertEqual(safe_filename("abc. def", max_bytes=5), "abc")  # no trailing ". " after the cut


if __name__ == "__main__":
    unittest.main()
