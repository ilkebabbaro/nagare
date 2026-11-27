import json
import unittest
from pathlib import Path

from nagare_host import formats
from nagare_host.errors import (DOWNLOAD_FAILED, LOGIN_REQUIRED, NO_SPACE, PROBE_FAILED, UNAVAILABLE,
                                UNSUPPORTED_URL, HostError)
from nagare_host.tools import JsRuntime
from nagare_host.validation import MediaUrl, validate_media_url

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


YOUTUBE = MediaUrl("https://www.youtube.com/watch?v=jNQXAC9IVRw", "youtube")
INSTAGRAM = MediaUrl("https://www.instagram.com/p/CsynthPost1/", "instagram")


class SummaryTest(unittest.TestCase):
    def test_real_youtube_probe(self):
        info = formats.summarize(fixture("youtube-probe.json"), YOUTUBE)
        self.assertEqual(info, {
            "url": YOUTUBE.url,
            "site": "youtube",
            "id": "jNQXAC9IVRw",
            "title": "Me at the zoo",
            "uploader": "jawed",
            "duration": 19,
            "thumbnail": fixture("youtube-probe.json")["thumbnail"],
            "items": 1,
            # The best format at each height (av01 395, vp9 278) plus the best audio (opus 251).
            "video": [
                {"height": 240, "fps": 15, "label": "240p", "size": 223779 + 252182},
                {"height": 144, "fps": 15, "label": "144p", "size": 185292 + 252182},
            ],
            "audio": True,
        })

    def test_heights_fps_and_sizes(self):
        info = formats.summarize(fixture("youtube-hd-probe.json"), YOUTUBE)
        self.assertEqual(info["video"], [
            {"height": 2160, "fps": 60, "label": "2160p60", "size": None},  # its only format has no size
            {"height": 1080, "fps": 60, "label": "1080p60", "size": 70000000 + 3500000},
            {"height": 720, "fps": 60, "label": "720p60", "size": 41000000 + 3500000},
            {"height": 360, "fps": 30, "label": "360p", "size": 15000000},  # already carries audio
        ])  # no 1440: DRM only; no 90: storyboard
        self.assertEqual(info["duration"], 212)
        self.assertTrue(info["audio"])

    def test_instagram_multi_item_post(self):
        info = formats.summarize(fixture("instagram-carousel-probe.json"), INSTAGRAM)
        self.assertEqual(info["items"], 2)  # the failed photo item is null
        self.assertEqual(info["title"], "Post by nagare.tests")
        self.assertEqual(info["uploader"], "Nagare Tests")
        self.assertIsNone(info["duration"])
        self.assertTrue(info["thumbnail"].startswith("https://scontent.cdninstagram.com/"))
        self.assertEqual(info["video"], [
            # Both items have 1080: video plus audio for the first, a progressive file for the second.
            {"height": 1080, "fps": 30, "label": "1080p", "size": 4000000 + 200000 + 2000000},
            {"height": 720, "fps": None, "label": "720p", "size": None},
            {"height": 640, "fps": None, "label": "640p", "size": None},
        ])
        self.assertTrue(info["audio"])  # unknown audio codec counts as audio

    def test_lists_of_links_are_not_a_single_post(self):
        profile = {"_type": "playlist", "id": "someone", "entries": [
            {"_type": "url", "url": "https://www.instagram.com/p/A1/"},
            {"_type": "url", "url": "https://www.instagram.com/p/B2/"},
        ]}
        with self.assertRaises(HostError) as caught:
            formats.summarize(profile, INSTAGRAM)
        self.assertEqual(caught.exception.code, UNSUPPORTED_URL)

    def test_vertical_videos_are_named_after_the_short_side(self):
        short = {"id": "x", "formats": [
            {"format_id": "136", "vcodec": "avc1", "acodec": "none", "width": 720, "height": 1280, "fps": 60},
            {"format_id": "137", "vcodec": "avc1", "acodec": "none", "width": 1080, "height": 1920, "fps": 30},
        ]}
        options = formats.summarize(short, YOUTUBE)["video"]
        # height stays the real one: media.download sends it back for the selector.
        self.assertEqual([(option["height"], option["label"]) for option in options],
                         [(1920, "1080p"), (1280, "720p60")])

    def test_one_option_per_label(self):
        # A portrait and a landscape video in one post both offer "1080p".
        post = {"_type": "playlist", "id": "C1", "entries": [
            {"id": "1", "formats": [{"vcodec": "avc1", "width": 1080, "height": 1920, "filesize": 3}]},
            {"id": "2", "formats": [{"vcodec": "avc1", "width": 1920, "height": 1080, "filesize": 2}]},
        ]}
        self.assertEqual(formats.summarize(post, INSTAGRAM)["video"],
                         [{"height": 1920, "fps": None, "label": "1080p", "size": None}])

    def test_thumbnails_only_from_the_hosts_the_pages_may_load(self):
        allowed = ("https://i.ytimg.com/vi/x/hqdefault.jpg",
                   "https://scontent-mxp1-1.cdninstagram.com/v/t51/x.jpg?stp=dst-jpg&oh=00_x",
                   "https://instagram.fmxp1-1.fna.fbcdn.net/v/t51/x.jpg")
        refused = ("http://i.ytimg.com/vi/x/hqdefault.jpg", "https://example.com/x.jpg",
                   "https://i.ytimg.com.example.com/x.jpg", "https://cdninstagram.com/x.jpg",
                   "https://i.ytimg.com:8443/x.jpg", "https://user@i.ytimg.com/x.jpg",
                   "https://I.YTIMG.COM/x.jpg", "https://i.ytimg.com/a b.jpg", "javascript:alert(1)", 42)
        for thumbnail in (*allowed, *refused):
            with self.subTest(thumbnail=thumbnail):
                info = formats.summarize({"id": "x", "thumbnail": thumbnail, "formats": []}, YOUTUBE)
                self.assertEqual(info["thumbnail"], thumbnail if thumbnail in allowed else None)

    def test_short_texts(self):
        info = formats.summarize({"id": "x", "title": "  " + "t" * 400, "formats": []}, YOUTUBE)
        self.assertEqual(info["title"], "t" * 300)
        self.assertIsNone(info["uploader"])
        self.assertEqual(info["video"], [])
        self.assertFalse(info["audio"])

    def test_summary_has_no_stream_urls(self):
        text = json.dumps(formats.summarize(fixture("youtube-probe.json"), YOUTUBE))
        self.assertNotIn("googlevideo", text)
        self.assertLess(len(text), 2048)

    def test_json_object(self):
        self.assertEqual(formats.json_object(b'{"id": "x"}'), {"id": "x"})
        self.assertIsNone(formats.json_object(b"null\n"))  # what yt-dlp -J prints when it fails
        self.assertIsNone(formats.json_object(b""))
        self.assertIsNone(formats.json_object(b"\xff not json"))
        self.assertIsNone(formats.json_object("[1, 2]"))


class SingleMediaTest(unittest.TestCase):
    def test_single_videos_and_posts(self):
        for url in ("https://www.youtube.com/watch?v=jNQXAC9IVRw",
                    "https://www.youtube.com/watch?v=jNQXAC9IVRw&list=PL0123456789",
                    "https://music.youtube.com/watch?v=jNQXAC9IVRw",
                    "https://youtu.be/jNQXAC9IVRw",
                    "https://www.youtube.com/shorts/abcdefghijk",
                    "https://www.youtube.com/live/abcdefghijk",
                    "https://www.youtube-nocookie.com/embed/abcdefghijk",
                    "https://www.instagram.com/p/C0x8Ql0Ps9W/",
                    "https://www.instagram.com/reel/C0x8Ql0Ps9W/",
                    "https://www.instagram.com/nagare.tests/p/C0x8Ql0Ps9W/",
                    "https://www.instagram.com/stories/nagare.tests/3100000000000000001/"):
            with self.subTest(url=url):
                self.assertTrue(formats.is_single_media(validate_media_url(url)))

    def test_playlists_channels_and_profiles(self):
        for url in ("https://www.youtube.com/playlist?list=PL0123456789",
                    "https://www.youtube.com/@jawed",
                    "https://www.youtube.com/channel/UC4QobU6STFB0P71PMvOGN5A",
                    "https://www.youtube.com/watch",
                    "https://www.youtube.com/",
                    "https://youtu.be/",
                    "https://www.instagram.com/nagare.tests/",
                    "https://www.instagram.com/stories/nagare.tests/",
                    "https://www.instagram.com/explore/"):
            with self.subTest(url=url):
                self.assertFalse(formats.is_single_media(validate_media_url(url)))


class ArgumentsTest(unittest.TestCase):
    def test_base_args(self):
        self.assertEqual(formats.base_args("/bin/yt-dlp", "/usr/bin/ffmpeg", None, None),
                         ["/bin/yt-dlp", "--ignore-config", "--color", "never",
                          "--ffmpeg-location", "/usr/bin/ffmpeg"])
        args = formats.base_args("/bin/yt-dlp", "/usr/bin/ffmpeg", JsRuntime("deno", "/opt/deno"),
                                 Path("/work/cookies-1/cookies.txt"))
        self.assertEqual(args[6:], ["--js-runtimes", "deno:/opt/deno", "--cookies", "/work/cookies-1/cookies.txt"])

    def test_the_url_always_follows_the_end_of_options(self):
        base = formats.base_args("yt-dlp", "ffmpeg", None, None)
        url = "https://www.youtube.com/watch?v=-flag-like"
        for args in (formats.probe_args(base, url),
                     formats.download_args(base, url, formats.audio_selection("mp3"),
                                           temp_dir=Path("/w/j1"), output_dir=Path("/out"))):
            self.assertEqual(args[-2:], ["--", url])
            self.assertEqual(args.count(url), 1)

    def test_probe_args(self):
        args = formats.probe_args(["yt-dlp"], "https://youtu.be/x")
        self.assertEqual(args, ["yt-dlp", "-J", "--skip-download", "--no-playlist", "--flat-playlist",
                                "--", "https://youtu.be/x"])

    def test_mp4_prefers_h264_and_aac_at_the_chosen_height(self):
        self.assertEqual(formats.video_selection(1080, "mp4"), [
            "-f", "bv*[height<=1080]+ba/b[height<=1080]/wv*+ba/w",
            "-S", "lang,height,vcodec:h264,acodec:aac",
            "--merge-output-format", "mp4", "--remux-video", "mp4",
        ])

    def test_mkv_takes_the_best_codec(self):
        self.assertEqual(formats.video_selection(720, "mkv"), [
            "-f", "bv*[height<=720]+ba/b[height<=720]/wv*+ba/w",
            "--merge-output-format", "mkv", "--remux-video", "mkv",
        ])

    def test_audio_prefers_a_source_that_needs_no_re_encoding(self):
        expected = {"mp3": "ba[acodec^=mp3]/ba/b", "m4a": "ba[acodec^=mp4a]/ba/b",
                    "opus": "ba[acodec^=opus]/ba/b", "flac": "ba/b", "wav": "ba/b"}
        for audio_format, selector in expected.items():
            with self.subTest(audio_format=audio_format):
                self.assertEqual(formats.audio_selection(audio_format),
                                 ["-f", selector, "-x", "--audio-format", audio_format, "--audio-quality", "0"])

    def test_download_args(self):
        args = formats.download_args(["yt-dlp"], "https://youtu.be/x", ["-f", "ba/b"],
                                     temp_dir=Path("/work/j1"), output_dir=Path("/out"))
        self.assertEqual(args[:7], ["yt-dlp", "--no-playlist", "--flat-playlist", "-f", "ba/b",
                                    "--embed-metadata", "--no-overwrites"])
        for option, value in (("-o", formats.OUTPUT_TEMPLATE), ("--print", formats.FILE_TEMPLATE)):
            self.assertEqual(args[args.index(option) + 1], value)
        self.assertIn("temp:/work/j1", args)
        self.assertIn("home:/out", args)
        self.assertIn("--no-quiet", args)  # --print would otherwise imply --quiet
        templates = [args[i + 1] for i, arg in enumerate(args) if arg == "--progress-template"]
        self.assertEqual(templates, [formats.DOWNLOAD_TEMPLATE, formats.POSTPROCESS_TEMPLATE])


def download_line(progress, vcodec="avc1.4D400C", index=None, count=None):
    return formats.DOWNLOAD_PREFIX + json.dumps(
        {"progress": progress, "vcodec": vcodec, "index": index, "count": count})


def postprocess_line(postprocessor, status="started", index=None, count=None):
    return formats.POSTPROCESS_PREFIX + json.dumps(
        {"progress": {"status": status, "postprocessor": postprocessor}, "index": index, "count": count})


class ProgressTest(unittest.TestCase):
    def test_downloading_video(self):
        line = download_line({"status": "downloading", "downloaded_bytes": 108270, "total_bytes": 433081,
                              "speed": 3145728.4, "eta": 36.6, "filename": "/w/j1/Me [x].f133.mp4"})
        self.assertEqual(formats.parse_progress(line),
                         formats.Progress("download", "video", 108270 / 433081, 3145728, 37))

    def test_estimates_and_fragments(self):
        estimate = download_line({"status": "downloading", "downloaded_bytes": 50,
                                  "total_bytes_estimate": 200.0, "speed": None, "eta": None})
        self.assertEqual(formats.parse_progress(estimate).progress, 0.25)
        fragments = download_line({"status": "downloading", "downloaded_bytes": 10,
                                   "fragment_index": 3, "fragment_count": 12})
        self.assertEqual(formats.parse_progress(fragments).progress, 0.25)
        unknown = download_line({"status": "downloading", "downloaded_bytes": 10})
        self.assertIsNone(formats.parse_progress(unknown).progress)

    def test_audio_part_and_finished(self):
        line = download_line({"status": "finished", "downloaded_bytes": 309288, "total_bytes": 309288,
                              "speed": 6493016.7}, vcodec="none")
        self.assertEqual(formats.parse_progress(line), formats.Progress("download", "audio", 1.0, None, None))

    def test_items_of_a_multi_item_post(self):
        line = download_line({"status": "downloading", "downloaded_bytes": 1, "total_bytes": 4},
                             index=2, count=3)
        self.assertEqual(formats.parse_progress(line).detail, "2/3")
        self.assertEqual(formats.parse_progress(postprocess_line("Merger", index=2, count=3)).detail, "2/3")
        single = download_line({"status": "downloading", "downloaded_bytes": 1, "total_bytes": 4},
                               index=1, count=1)
        self.assertEqual(formats.parse_progress(single).detail, "video")

    def test_postprocessing(self):
        self.assertEqual(formats.parse_progress(postprocess_line("Merger")),
                         formats.Progress("postprocess", "merge", None, None, None))
        self.assertEqual(formats.parse_progress(postprocess_line("ExtractAudio")).detail, "extract")
        self.assertIsNone(formats.parse_progress(postprocess_line("MoveFiles")).detail)
        self.assertIsNone(formats.parse_progress(postprocess_line("Merger", status="finished")))

    def test_other_lines_are_ignored(self):
        for line in ("[download] Destination: /w/j1/Me [x].f133.mp4",
                     "[Merger] Merging formats into \"/w/j1/Me [x].mp4\"",
                     formats.DOWNLOAD_PREFIX + "{not json",
                     formats.DOWNLOAD_PREFIX + "[1, 2]",
                     download_line({"status": "error"}),
                     download_line("NA"),
                     ""):
            with self.subTest(line=line):
                self.assertIsNone(formats.parse_progress(line))
                self.assertIsNone(formats.parse_final_path(line))

    def test_final_path(self):
        self.assertEqual(formats.parse_final_path(formats.FILE_PREFIX + '"/out/Me at the zoo [x].mp4"'),
                         "/out/Me at the zoo [x].mp4")
        self.assertEqual(formats.parse_final_path(formats.FILE_PREFIX + '"/out/\\u6d41 [x].mp3"'),
                         "/out/流 [x].mp3")
        self.assertIsNone(formats.parse_final_path(formats.FILE_PREFIX + "NA"))
        self.assertIsNone(formats.parse_final_path(formats.FILE_PREFIX + '""'))


class ErrorTest(unittest.TestCase):
    def classify(self, error_line, code=PROBE_FAILED):
        return formats.classify_error("WARNING: something harmless\n" + error_line + "\n", code)

    def assertClassified(self, error_line, code, phase=PROBE_FAILED):
        error = self.classify(error_line, phase)
        self.assertEqual(error.code, code, error_line)
        self.assertTrue(error.message.endswith("."), error.message)

    def test_instagram_without_cookies(self):
        stderr = (FIXTURES / "instagram-no-cookies.stderr").read_text(encoding="utf-8")
        error = formats.classify_error(stderr, PROBE_FAILED)
        self.assertEqual(error.code, LOGIN_REQUIRED)
        self.assertIn("Instagram", error.message)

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
        self.assertEqual(formats.classify_error(stderr, DOWNLOAD_FAILED).code, DOWNLOAD_FAILED)
        self.assertEqual(formats.classify_error("", PROBE_FAILED).message, "Analisi non riuscita.")


if __name__ == "__main__":
    unittest.main()
