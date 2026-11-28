import json
import unittest
from pathlib import Path

from nagare_host import formats
from nagare_host.errors import UNSUPPORTED_URL, HostError
from nagare_host.tools import JsRuntime
from nagare_host.validation import MediaUrl, Section, validate_media_url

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

    def test_lives_in_progress_are_refused(self):
        video = fixture("youtube-probe.json")
        for fields in ({"is_live": True, "live_status": "is_live"}, {"is_live": True},
                       {"live_status": "is_live"}, {"is_live": False, "live_status": "is_upcoming"}):
            with self.subTest(fields=fields), self.assertRaises(HostError) as caught:
                formats.summarize({**video, **fields}, YOUTUBE)
            self.assertEqual((caught.exception.code, caught.exception.message),
                             (UNSUPPORTED_URL, formats.LIVE_MESSAGE))

    def test_ended_lives_are_fine(self):
        video = fixture("youtube-probe.json")
        for fields in ({"is_live": False, "was_live": True, "live_status": "was_live"},
                       {"live_status": "post_live"}, {"live_status": "not_live"}):
            with self.subTest(fields=fields):
                self.assertEqual(formats.summarize({**video, **fields}, YOUTUBE)["items"], 1)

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
                     formats.download_args(base, url, formats.audio_selection("mp3"), job_dir=Path("/w/j1"))):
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
            "-o", "%(title).150B [%(id)s] %(resolution)s.%(ext)s",
        ])

    def test_mkv_takes_the_best_codec(self):
        self.assertEqual(formats.video_selection(720, "mkv"), [
            "-f", "bv*[height<=720]+ba/b[height<=720]/wv*+ba/w",
            "--merge-output-format", "mkv", "--remux-video", "mkv",
            "-o", formats.VIDEO_OUTPUT,
        ])

    def test_audio_prefers_a_source_that_needs_no_re_encoding(self):
        expected = {"mp3": "ba[acodec^=mp3]/ba/b", "m4a": "ba[acodec^=mp4a]/ba/b",
                    "opus": "ba[acodec^=opus]/ba/b", "flac": "ba/b", "wav": "ba/b"}
        for audio_format, selector in expected.items():
            with self.subTest(audio_format=audio_format):
                self.assertEqual(formats.audio_selection(audio_format),
                                 ["-f", selector, "-x", "--audio-format", audio_format, "--audio-quality", "0",
                                  "-o", "%(title).150B [%(id)s].%(ext)s"])

    def test_download_args(self):
        args = formats.download_args(["yt-dlp"], "https://youtu.be/x", ["-f", "ba/b"], job_dir=Path("/work/j1"))
        self.assertEqual(args[:9], ["yt-dlp", "--no-playlist", "--flat-playlist",
                                    "--break-match-filters", formats.LIVE_FILTER, "-f", "ba/b",
                                    "--embed-metadata", "--no-overwrites"])
        self.assertNotIn("-o", args)  # the name comes with the selection
        self.assertEqual(args[args.index("--print") + 1], formats.FILE_TEMPLATE)
        # One folder for everything, the private one: no temp: path, no output folder.
        self.assertEqual([arg for arg in args if arg.startswith(("home:", "temp:"))], ["home:/work/j1"])
        self.assertIn("--no-quiet", args)  # --print would otherwise imply --quiet
        templates = [args[i + 1] for i, arg in enumerate(args) if arg == "--progress-template"]
        self.assertEqual(templates, [formats.DOWNLOAD_TEMPLATE, formats.POSTPROCESS_TEMPLATE])

    def test_clips(self):
        sections = [Section(0.0, 4.5), Section(83.4, 130.9), Section(3600.125, 3723.0)]
        selection = formats.video_selection(240, "mp4", clips=True)
        args = formats.download_args(["yt-dlp"], "https://youtu.be/x", selection, job_dir=Path("/work/j1"),
                                     sections=sections)
        ranges = [args[i + 1] for i, arg in enumerate(args) if arg == "--download-sections"]
        self.assertEqual(ranges, ["*0-4.5", "*83.4-130.9", "*3600.125-3723"])  # plain decimals for yt-dlp
        self.assertIn("--force-keyframes-at-cuts", args)
        prints = [args[i + 1] for i, arg in enumerate(args) if arg == "--print"]
        self.assertEqual(prints, [formats.SECTION_TEMPLATE, formats.FILE_TEMPLATE])
        self.assertEqual(args[-2:], ["--", "https://youtu.be/x"])
        self.assertEqual(args[args.index("-o") + 1],
                         "%(title).150B [%(id)s] %(resolution)s #%(section_start)s.%(ext)s")
        whole = formats.download_args(["yt-dlp"], "https://youtu.be/x", ["-f", "ba/b"], job_dir=Path("/w"))
        for option in ("--download-sections", "--force-keyframes-at-cuts", formats.SECTION_TEMPLATE):
            self.assertNotIn(option, whole)

    def test_audio_clips_are_re_encoded_at_a_high_bitrate(self):
        self.assertEqual(formats.audio_selection("mp3", clips=True), [
            "-f", "ba[acodec^=mp3]/ba/b", "-x", "--audio-format", "mp3", "--audio-quality", "0",
            "--downloader-args", "ffmpeg_o:-b:a 256k", "-o", "%(title).150B [%(id)s] #%(section_start)s.%(ext)s"])
        self.assertNotIn("--downloader-args", formats.video_selection(720, "mkv", clips=True))

    def test_clip_name(self):
        cases = {
            ("Me at the zoo [jNQXAC9IVRw] 640x360 #1.25.mp4", 1.25, 5.999):
                "Me at the zoo [jNQXAC9IVRw] 640x360 [clip 00m01s-00m05s].mp4",
            ("Me [x] #83.4.mp3", 83.4, 130.9): "Me [x] [clip 01m23s-02m10s].mp3",
            ("Live #1 [x] 1920x1080 #3599.5.mkv", 3599.5, 3723.0):
                "Live #1 [x] 1920x1080 [clip 59m59s-1h02m03s].mkv",
            ("Day [x] #0.m4a", 0.0, 86400.0): "Day [x] [clip 00m00s-24h00m00s].m4a",
            ("no marker [x].opus", 2.0, 3.0): "no marker [x] [clip 00m02s-00m03s].opus",
        }
        for (name, start, end), expected in cases.items():
            with self.subTest(name=name):
                self.assertEqual(formats.clip_name(name, Section(start, end)), expected)

    def test_a_long_title_gives_way_to_the_clip_tag(self):
        tag = " [clip 59m59s-1h02m03s].mp4"
        name = formats.clip_name("流" * 300 + " [x] 1920x1080 #3599.5.mp4", Section(3599.5, 3723.0))
        self.assertTrue(name.endswith("流" + tag), name)
        self.assertLessEqual(len(name.encode("utf-8")), formats.MAX_CLIP_NAME_BYTES)
        self.assertEqual(name.encode("utf-8").decode("utf-8"), name)  # cut on a character boundary
        # What yt-dlp really writes (".150B" titles) keeps all of it.
        title = "流" * 50
        self.assertEqual(formats.clip_name(f"{title} [jNQXAC9IVRw] 3840x2160 #1.25.mp4", Section(1.25, 5.0)),
                         f"{title} [jNQXAC9IVRw] 3840x2160 [clip 00m01s-00m05s].mp4")

    def test_clip_timestamp(self):
        cases = {0: "00m00s", 59.999: "00m59s", 60: "01m00s", 83.9: "01m23s", 3599.999: "59m59s",
                 3600: "1h00m00s", 3723.5: "1h02m03s", 36000: "10h00m00s", 86400: "24h00m00s"}
        for seconds, expected in cases.items():
            with self.subTest(seconds=seconds):
                self.assertEqual(formats.clip_timestamp(seconds), expected)


if __name__ == "__main__":
    unittest.main()
