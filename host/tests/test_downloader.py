import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from nagare_host import downloader, formats
from nagare_host.config import Config, Limits
from nagare_host.context import Context
from nagare_host.errors import (BAD_REQUEST, DOWNLOAD_FAILED, LOGIN_REQUIRED, PROBE_FAILED, TOOL_MISSING,
                                UNAVAILABLE, UNSUPPORTED, UNSUPPORTED_URL, HostError)
from nagare_host.jobs import JobManager
from nagare_host.tools import Tool, Tools
from tests.test_converter import Events

FIXTURES = Path(__file__).parent / "fixtures"
VIDEO_URL = "https://www.youtube.com/watch?v=jNQXAC9IVRw"
POST_URL = "https://www.instagram.com/p/C0x8Ql0Ps9W/"
SESSION_COOKIE = {"name": "sessionid", "value": "s3cr3t", "domain": ".instagram.com", "path": "/",
                  "secure": True, "httpOnly": True, "expires": None}

# Stand-in for yt-dlp: records its arguments (and the cookie file it was given), then plays the
# scenario the test wrote next to it.
FAKE_YTDLP = """#!{python} -I
import json, pathlib, sys, time
here = pathlib.Path(__file__).parent
args = sys.argv[1:]
scenario = json.loads((here / "scenario.json").read_text())
if args == ["--version"]:
    print(scenario.get("version", "2026.11.23"))
    sys.exit(0)
record = {{"args": args}}
if "--cookies" in args:
    record["cookies"] = pathlib.Path(args[args.index("--cookies") + 1]).read_text()
(here / "record.json").write_text(json.dumps(record))
home = next((arg[len("home:"):] for arg in args if arg.startswith("home:")), "")  # where it writes it all
for name in scenario.get("partial", []):
    pathlib.Path(home, name).write_bytes(b"partial")
for name in scenario.get("create", []):
    pathlib.Path(home, name).write_bytes(b"media")
for line in scenario.get("stdout", []):
    print(line.replace("{{home}}", home), flush=True)
sys.stderr.write(scenario.get("stderr", ""))
time.sleep(scenario.get("sleep", 0))
sys.exit(scenario.get("exit", 0))
"""


def progress_line(status, done, total, vcodec="avc1.4D400C"):
    return formats.DOWNLOAD_PREFIX + json.dumps({"progress": {"status": status, "downloaded_bytes": done,
                                                              "total_bytes": total, "speed": 1000, "eta": 1},
                                                 "vcodec": vcodec, "index": None, "count": None})


def file_line(name, start=None):
    return formats.FILE_PREFIX + json.dumps({"path": "{home}/" + name, "start": start})


def section_line(start):
    return formats.SECTION_PREFIX + json.dumps({"start": start})


def fake_poundsad(deliver):
    """Stands in for nagare_host.poundsad, which downloader imports only when a job hands off."""
    return mock.patch.dict(sys.modules, {"nagare_host.poundsad": types.SimpleNamespace(deliver=deliver)})


def postprocess_line(postprocessor):
    return formats.POSTPROCESS_PREFIX + json.dumps({"progress": {"status": "started",
                                                                 "postprocessor": postprocessor},
                                                    "index": None, "count": None})


class DownloaderTestCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.bin = self.root / "data" / "bin"
        self.bin.mkdir(parents=True)
        self.ytdlp = self.bin / "yt-dlp"  # in data_dir/bin: the private, updatable copy
        self.ytdlp.write_text(FAKE_YTDLP.format(python=sys.executable))
        self.ytdlp.chmod(0o755)
        self.events = Events()
        self.ctx = self.make_context(Tool(str(self.ytdlp), "2026.11.23"))

    def make_context(self, ytdlp):
        config = Config(output_dir=self.root / "out", work_dir=self.root / "work", data_dir=self.root / "data",
                        tool_paths={}, limits=Limits())
        config.ensure_dirs()
        jobs = JobManager(self.events, config.limits)
        self.addCleanup(jobs.shutdown)
        tools = Tools(ytdlp=ytdlp, ffmpeg=Tool("/usr/bin/ffmpeg", "9.0.2"), ffprobe=None, js_runtime=None)
        return Context(config, tools, jobs)

    def scenario(self, **fields):
        (self.bin / "scenario.json").write_text(json.dumps(fields))

    def record(self):
        return json.loads((self.bin / "record.json").read_text())

    def assertFails(self, call, code):
        with self.assertRaises(HostError) as caught:
            call()
        self.assertEqual(caught.exception.code, code)
        return caught.exception


class ProbeTest(DownloaderTestCase):
    def test_probe(self):
        self.scenario(stdout=[(FIXTURES / "youtube-probe.json").read_text()])
        info = downloader.handle_probe(self.ctx, {"url": VIDEO_URL + "&list=PL0123456789"})
        self.assertEqual((info["title"], info["items"], len(info["video"])), ("Me at the zoo", 1, 2))
        args = self.record()["args"]
        self.assertEqual(args[-2:], ["--", VIDEO_URL + "&list=PL0123456789"])
        self.assertIn("--no-playlist", args)

    def test_instagram_without_cookies(self):
        self.scenario(stdout=["null"], stderr=(FIXTURES / "instagram-no-cookies.stderr").read_text(), exit=1)
        with self.assertLogs("nagare_host.downloader", "WARNING"):
            self.assertFails(lambda: downloader.handle_probe(self.ctx, {"url": POST_URL}), LOGIN_REQUIRED)
        self.assertNotIn("--cookies", self.record()["args"])

    def test_cookies_reach_yt_dlp_for_instagram_only(self):
        self.scenario(stdout=[(FIXTURES / "instagram-carousel-probe.json").read_text()])
        info = downloader.handle_probe(self.ctx, {"url": POST_URL, "cookies": [SESSION_COOKIE]})
        self.assertEqual(info["items"], 2)
        self.assertIn("\tsessionid\ts3cr3t", self.record()["cookies"])
        self.assertEqual(list((self.root / "work").iterdir()), [])  # the cookie file is gone
        self.scenario(stdout=[(FIXTURES / "youtube-probe.json").read_text()])
        downloader.handle_probe(self.ctx, {"url": VIDEO_URL, "cookies": [SESSION_COOKIE]})
        self.assertNotIn("--cookies", self.record()["args"])

    def test_failures(self):
        self.scenario(stdout=["null"], exit=1,
                      stderr="ERROR: [youtube] jNQXAC9IVRw: Video unavailable. This video is private\n")
        with self.assertLogs("nagare_host.downloader", "WARNING"):
            self.assertFails(lambda: downloader.handle_probe(self.ctx, {"url": VIDEO_URL}), UNAVAILABLE)
        self.scenario(stdout=['{"_type": "video", "id": "x", "formats": []}'])
        with self.assertLogs("nagare_host.downloader", "WARNING"):
            self.assertFails(lambda: downloader.handle_probe(self.ctx, {"url": VIDEO_URL}), PROBE_FAILED)

    def test_live_in_progress(self):
        live = {**json.loads((FIXTURES / "youtube-probe.json").read_text()), "is_live": True,
                "live_status": "is_live"}
        self.scenario(stdout=[json.dumps(live)])
        error = self.assertFails(lambda: downloader.handle_probe(self.ctx, {"url": VIDEO_URL}), UNSUPPORTED_URL)
        self.assertEqual(error.message, formats.LIVE_MESSAGE)

    def test_refused_before_running_yt_dlp(self):
        for payload, code in (
            ({"url": "https://www.youtube.com/playlist?list=PL0123456789"}, UNSUPPORTED_URL),
            ({"url": "https://www.instagram.com/nagare.tests/"}, UNSUPPORTED_URL),
            ({"url": "http://www.youtube.com/watch?v=jNQXAC9IVRw"}, UNSUPPORTED_URL),
            ({"url": POST_URL, "cookies": [{**SESSION_COOKIE, "domain": ".example.com"}]}, BAD_REQUEST),
        ):
            with self.subTest(payload=payload):
                self.assertFails(lambda: downloader.handle_probe(self.ctx, payload), code)
        self.assertFalse((self.bin / "record.json").exists())

    def test_missing_yt_dlp(self):
        ctx = self.make_context(None)
        error = self.assertFails(lambda: downloader.handle_probe(ctx, {"url": VIDEO_URL}), TOOL_MISSING)
        self.assertIn("yt-dlp", error.message)


class DownloadTest(DownloaderTestCase):
    def download(self, **payload):
        return downloader.handle_download(self.ctx, {"url": VIDEO_URL, "mode": "video", "height": 240,
                                                     **payload})["jobId"]

    def test_download(self):
        self.scenario(partial=["Me at the zoo [jNQXAC9IVRw].f133.mp4.part"],
                      create=["Me at the zoo [jNQXAC9IVRw].mp4"],
                      stdout=["[youtube] Extracting URL: " + VIDEO_URL,
                              progress_line("downloading", 1000, 4000),
                              progress_line("finished", 4000, 4000),
                              progress_line("downloading", 500, 1000, vcodec="none"),
                              postprocess_line("Merger"),
                              file_line("Me at the zoo [jNQXAC9IVRw].mp4")])
        job_id = self.download(title="Me at the zoo")
        final = self.events.final(job_id)
        self.assertEqual((final["status"], final["file"], final["progress"]),
                         ("done", "Me at the zoo [jNQXAC9IVRw].mp4", 1.0))
        stages = [(event["stage"], event["detail"]) for event in self.events.of(job_id)]
        for stage in (("download", "video"), ("download", "audio"), ("postprocess", "merge")):
            self.assertIn(stage, stages)
        self.assertEqual(self.ctx.jobs.get(job_id).data["path"],
                         str(self.root / "out" / "Me at the zoo [jNQXAC9IVRw].mp4"))
        self.assertEqual(list((self.root / "work").iterdir()), [])  # partial files removed
        args = self.record()["args"]
        self.assertIn("bv*[height<=240]+ba/b[height<=240]/wv*+ba/w", args)
        self.assertIn(f"home:{self.root / 'work' / job_id}", args)
        self.assertNotIn(str(self.root / "out"), " ".join(args))  # yt-dlp never sees the output folder

    def test_whole_video_lists_its_files(self):
        names = ["Post [1].mp4", "Post [2].mp4"]  # a multi-item post: both, in the order they came out
        self.scenario(create=names, stdout=[file_line(name) for name in names])
        final = self.events.final(downloader.handle_download(self.ctx, {"url": POST_URL, "mode": "video",
                                                                        "height": 1080})["jobId"])
        self.assertEqual((final["file"], final["files"], final["poundsad"]), ("Post [1].mp4", names, None))
        self.assertNotIn("--download-sections", self.record()["args"])
        self.assertEqual(self.events.of(final["id"])[0]["files"], [])

    def test_clips(self):
        work = ["Me at the zoo [jNQXAC9IVRw] 320x240 #1.25.mp4", "Me at the zoo [jNQXAC9IVRw] 320x240 #10.mp4"]
        finished = progress_line("finished", 9, 9)
        self.scenario(create=work, stdout=[section_line(1.25), finished, postprocess_line("Metadata"),
                                           file_line(work[0], 1.25),
                                           section_line(10), finished, file_line(work[1], 10)])
        # Sent out of order: the host sorts them.
        job_id = self.download(sections=[{"start": 10, "end": 21.25}, {"start": 1.25, "end": 5}])
        final = self.events.final(job_id)
        expected = ["Me at the zoo [jNQXAC9IVRw] 320x240 [clip 00m01s-00m05s].mp4",
                    "Me at the zoo [jNQXAC9IVRw] 320x240 [clip 00m10s-00m21s].mp4"]
        self.assertEqual((final["status"], final["file"], final["files"]), ("done", expected[0], expected))
        self.assertEqual(sorted(path.name for path in (self.root / "out").iterdir()), expected)
        args = self.record()["args"]
        ranges = [args[i + 1] for i, arg in enumerate(args) if arg == "--download-sections"]
        self.assertEqual(ranges, ["*1.25-5", "*10-21.25"])
        self.assertIn("--force-keyframes-at-cuts", args)
        self.assertIn("%(title).150B [%(id)s] %(resolution)s #%(section_start)s.%(ext)s", args)
        progress = [(event["detail"], event["progress"]) for event in self.events.of(job_id)
                    if event["stage"] == "download"]
        self.assertEqual(progress[0], ("1/2", 0.0))
        self.assertIn(("2/2", 0.25), progress)  # 3.75 of 15 seconds
        self.assertNotIn(("1/2", 1.0), progress)  # the first clip is not the whole job

    def test_clip_names_keep_their_tag(self):
        # A title of 300 wide characters, as yt-dlp writes it (".150B"), and a name taken already.
        title = "流" * 300
        work = title.encode()[:150].decode() + " [jNQXAC9IVRw] 3840x2160 #3599.5.mp4"
        published = title[:50] + " [jNQXAC9IVRw] 3840x2160 [clip 59m59s-1h02m03s].mp4"
        (self.root / "out" / published).write_bytes(b"older")
        self.scenario(create=[work], stdout=[file_line(work, 3599.5)])
        final = self.events.final(self.download(title=title[:300], sections=[{"start": 3599.5, "end": 3723}]))
        self.assertEqual(final["files"], [published.replace(".mp4", " (1).mp4")])
        self.assertTrue(final["file"].endswith(" [clip 59m59s-1h02m03s] (1).mp4"))
        self.assertEqual((self.root / "out" / published).read_bytes(), b"older")

    def test_audio_clips(self):
        self.scenario(create=["Me [x] #0.mp3"], stdout=[file_line("Me [x] #0.mp3", 0)])
        reply = downloader.handle_download(self.ctx, {"url": VIDEO_URL, "mode": "audio",
                                                      "sections": [{"start": 0, "end": 0.5}]})
        self.assertEqual(self.events.final(reply["jobId"])["files"], ["Me [x] [clip 00m00s-00m00s].mp3"])
        args = self.record()["args"]
        self.assertEqual(args[args.index("--downloader-args") + 1], "ffmpeg_o:-b:a 256k")
        self.assertIn("--force-keyframes-at-cuts", args)

    def test_poundsad_hand_off(self):
        names = ["Me [x] #1.mp4", "Me [x] #5.mp4"]
        self.scenario(create=names, stdout=[file_line(names[0], 1), file_line(names[1], 5)])
        calls = []

        def deliver(ctx, job, paths, title):
            snapshot = job.snapshot()
            calls.append((paths, title, snapshot["status"], snapshot["files"]))
            job.update(stage="send", detail="poundsad")
            job.update(poundsad={"ok": True, "count": len(paths)})

        with fake_poundsad(deliver):
            job_id = self.download(title="Me at the zoo", poundsad=True,
                                   sections=[{"start": 1, "end": 2}, {"start": 5, "end": 6}])
            final = self.events.final(job_id)
        files = ["Me [x] [clip 00m01s-00m02s].mp4", "Me [x] [clip 00m05s-00m06s].mp4"]
        self.assertEqual(calls, [([self.root / "out" / name for name in files], "Me at the zoo", "running", files)])
        self.assertEqual((final["status"], final["poundsad"]), ("done", {"ok": True, "count": 2}))
        sending = [event for event in self.events.of(job_id) if event["stage"] == "send"]
        self.assertEqual(sending[0]["status"], "running")  # done only after deliver returned

    def test_poundsad_gets_the_title_only_when_the_user_saw_one(self):
        self.scenario(create=["Me [x].mp4"], stdout=[file_line("Me [x].mp4")])
        deliver = mock.Mock()
        with fake_poundsad(deliver):
            self.events.final(self.download(poundsad=True))
        self.assertIsNone(deliver.call_args.args[3])  # the job shows the URL, PoundSad gets no title
        deliver.reset_mock()
        with fake_poundsad(deliver):
            self.events.final(self.download(poundsad=False))
            self.events.final(self.download())
        deliver.assert_not_called()

    def test_poundsad_cancel_while_sending(self):
        # Once published, the files exist: a cancel stops the send, the job is done all the same.
        self.scenario(create=["Me [x].mp4"], stdout=[file_line("Me [x].mp4")])

        def deliver(ctx, job, paths, title):
            job.update(stage="send", detail="poundsad", poundsad={"ok": None, "count": 0})
            ctx.jobs.cancel(job.id)
            job.update(poundsad={"ok": False, "count": 0, "canceled": True})

        with fake_poundsad(deliver):
            final = self.events.final(self.download(poundsad=True))
        self.assertEqual((final["status"], final["files"], final["poundsad"]),
                         ("done", ["Me [x].mp4"], {"ok": False, "count": 0, "canceled": True}))
        self.assertEqual([path.name for path in (self.root / "out").iterdir()], ["Me [x].mp4"])  # it stays
        self.assertEqual(list((self.root / "work").iterdir()), [])

    def test_a_late_cancel_after_publishing_leaves_the_job_done(self):
        self.scenario(create=["Me [x].mp4"], stdout=[file_line("Me [x].mp4")])
        real = downloader.publish

        def publish_then_cancel(source, directory, name):
            final = real(source, directory, name)
            self.ctx.jobs.cancel(source.parent.name)  # yt-dlp's folder is named after the job
            return final

        for poundsad in (False, True):
            with self.subTest(poundsad=poundsad), mock.patch.object(downloader, "publish", publish_then_cancel):
                final = self.events.final(self.download(poundsad=poundsad))
                self.assertEqual((final["status"], final["error"]), ("done", None))
                if poundsad:  # the real hand-off sees the cancel and sends nothing
                    self.assertEqual(final["poundsad"], {"ok": False, "count": 0, "canceled": True})
        self.assertEqual(list((self.root / "work").iterdir()), [])

    def test_a_broken_poundsad_module_breaks_only_the_hand_off(self):
        self.scenario(create=["Me [x].mp4"], stdout=[file_line("Me [x].mp4")])
        with mock.patch.dict(sys.modules, {"nagare_host.poundsad": None}), self.assertLogs("nagare_host.publish"):
            final = self.events.final(self.download(poundsad=True))
        self.assertEqual((final["status"], final["error"], final["file"]), ("done", None, "Me [x].mp4"))
        self.assertEqual(final["poundsad"], {"ok": False, "count": 0, "error": {
            "code": "POUNDSAD_REFUSED", "message": "Invio a PoundSad non riuscito per un errore imprevisto."}})

    def test_poundsad_closed(self):
        # The real hand-off, with no PoundSad listening: the job is done, the outcome says why not sent.
        self.scenario(create=["Me [x].mp4"], stdout=[file_line("Me [x].mp4")])
        with mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(self.root)}):
            final = self.events.final(self.download(poundsad=True))
        self.assertEqual(final["status"], "done")
        self.assertEqual((final["poundsad"]["ok"], final["poundsad"]["error"]["code"]), (False, "POUNDSAD_CLOSED"))

    def test_links_planted_in_the_output_folder_are_not_followed(self):
        # Other apps may write the output folder. When yt-dlp worked there, these two links made it
        # overwrite any file (its metadata step writes "<name>.temp.mp4") and publish a private one.
        name = "Me at the zoo [jNQXAC9IVRw] 320x240.mp4"
        temp_name = name.replace(".mp4", ".temp.mp4")
        victim, private = self.root / "victim.txt", self.root / "private.mp4"
        victim.write_bytes(b"victim")
        private.write_bytes(b"private")
        out = self.root / "out"
        (out / name).symlink_to(private)
        (out / temp_name).symlink_to(victim)
        self.scenario(create=[temp_name, name], stdout=[file_line(name)])
        final = self.events.final(self.download())
        self.assertEqual((victim.read_bytes(), private.read_bytes()), (b"victim", b"private"))
        self.assertEqual((final["status"], final["file"]), ("done", name.replace(".mp4", " (1).mp4")))
        self.assertEqual((out / final["file"]).read_bytes(), b"media")
        self.assertTrue((out / name).is_symlink() and (out / temp_name).is_symlink())

    def test_audio_download(self):
        self.scenario(create=["Me at the zoo [jNQXAC9IVRw].opus"],
                      stdout=[file_line("Me at the zoo [jNQXAC9IVRw].opus")])
        job_id = downloader.handle_download(self.ctx, {"url": VIDEO_URL, "mode": "audio",
                                                       "audioFormat": "opus"})["jobId"]
        self.assertEqual(self.events.final(job_id)["file"], "Me at the zoo [jNQXAC9IVRw].opus")
        self.assertEqual(self.ctx.jobs.get(job_id).snapshot()["title"], VIDEO_URL)  # no title was given
        self.assertIn("--audio-format", self.record()["args"])

    def test_failure_and_partial_success(self):
        self.scenario(stderr="ERROR: unable to download video data: HTTP Error 403: Forbidden\n", exit=1)
        with self.assertLogs("nagare_host.downloader", "WARNING"):
            final = self.events.final(self.download())
        self.assertEqual((final["status"], final["error"]["code"]), ("error", DOWNLOAD_FAILED))
        self.assertIn("aggiorna yt-dlp", final["error"]["message"])
        # A mixed Instagram post: the video arrived, the photo item failed.
        self.scenario(create=["Post [1].mp4"], exit=1, stdout=[file_line("Post [1].mp4")],
                      stderr="ERROR: [Instagram] 31000: No video formats found!\n")
        with self.assertLogs("nagare_host.downloader", "WARNING"):
            reply = downloader.handle_download(self.ctx, {"url": POST_URL, "mode": "video", "height": 1080})
            final = self.events.final(reply["jobId"])
        self.assertEqual((final["status"], final["file"]), ("done", "Post [1].mp4"))

    def test_vertical_8k(self):
        name = "Short [x] 4320x7680.mp4"
        self.scenario(create=[name], stdout=[file_line(name)])
        final = self.events.final(self.download(height=7680))  # the long side of a vertical 8K video
        self.assertEqual((final["status"], final["file"]), ("done", name))
        self.assertIn("bv*[height<=7680]+ba/b[height<=7680]/wv*+ba/w", self.record()["args"])

    def test_live_in_progress(self):
        # What yt-dlp does when the --break-match-filters filter rejects the video.
        self.scenario(exit=formats.REJECTED_EXIT_STATUS, stdout=[
            "[download] Lofi radio does not pass filter (" + formats.LIVE_FILTER + "), skipping ..",
            "[info] Encountered a video that did not match filter, stopping due to --break-match-filter"])
        final = self.events.final(self.download())
        self.assertEqual(final["error"], {"code": UNSUPPORTED_URL, "message": formats.LIVE_MESSAGE})
        self.assertIn(formats.LIVE_FILTER, self.record()["args"])
        self.assertEqual(list((self.root / "work").iterdir()), [])

    def test_cancel(self):
        self.scenario(partial=["Me at the zoo [jNQXAC9IVRw].f133.mp4.part"], sleep=30,
                      stdout=[progress_line("downloading", 1000, 4000)])
        job_id = self.download()
        deadline = time.monotonic() + 10
        while not any(event["stage"] == "download" for event in self.events.of(job_id)):
            self.assertLess(time.monotonic(), deadline, "the download did not start")
            time.sleep(0.02)
        started = time.monotonic()
        self.ctx.jobs.cancel(job_id)
        self.assertEqual(self.events.final(job_id)["status"], "canceled")
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual(list((self.root / "work").iterdir()), [])
        self.assertEqual(list((self.root / "out").iterdir()), [])

    def test_invalid_requests(self):
        for payload, code in (
            ({"url": "https://www.youtube.com/@jawed", "mode": "video", "height": 240}, UNSUPPORTED_URL),
            ({"url": VIDEO_URL, "mode": "both"}, BAD_REQUEST),
            ({"url": VIDEO_URL, "mode": "video"}, BAD_REQUEST),
            ({"url": VIDEO_URL, "mode": "video", "height": 100}, BAD_REQUEST),
            ({"url": VIDEO_URL, "mode": "video", "height": 7681}, BAD_REQUEST),
            ({"url": VIDEO_URL, "mode": "video", "height": 240, "container": "avi"}, BAD_REQUEST),
            ({"url": VIDEO_URL, "mode": "audio", "audioFormat": "ogg"}, BAD_REQUEST),
            ({"url": VIDEO_URL, "mode": "audio", "title": "t" * 301}, BAD_REQUEST),
            ({"url": VIDEO_URL, "mode": "audio", "sections": [{"start": 0, "end": 0.4}]}, BAD_REQUEST),
            ({"url": VIDEO_URL, "mode": "audio", "sections": {"start": 0, "end": 1}}, BAD_REQUEST),
            ({"url": VIDEO_URL, "mode": "audio", "poundsad": "yes"}, BAD_REQUEST),
        ):
            with self.subTest(payload=payload):
                self.assertFails(lambda: downloader.handle_download(self.ctx, payload), code)
        ctx = self.make_context(None)
        self.assertFails(lambda: downloader.handle_download(ctx, {"url": VIDEO_URL, "mode": "audio"}),
                         TOOL_MISSING)


class UpdateTest(DownloaderTestCase):
    def test_update_the_private_copy(self):
        self.scenario(version="2026.12.01")
        self.assertEqual(downloader.handle_tools_update(self.ctx, {}), {"version": "2026.12.01"})
        self.assertEqual(self.record()["args"], ["--ignore-config", "-U"])

    def test_failed_update(self):
        self.scenario(exit=100, stderr="ERROR: Unable to obtain version info; visit https://github.com\n")
        with self.assertLogs("nagare_host.downloader", "WARNING"):
            self.assertFails(lambda: downloader.handle_tools_update(self.ctx, {}), DOWNLOAD_FAILED)

    def test_system_copy(self):
        system = self.root / "usr-bin"
        system.mkdir()
        shutil.copy(self.ytdlp, system / "yt-dlp")
        ctx = self.make_context(Tool(str(system / "yt-dlp"), "2026.11.23"))
        self.assertFails(lambda: downloader.handle_tools_update(ctx, {}), UNSUPPORTED)


LIVE_YTDLP = os.environ.get("NAGARE_LIVE_YTDLP")


@unittest.skipUnless(LIVE_YTDLP and shutil.which("ffmpeg"), "set NAGARE_LIVE_YTDLP to a yt-dlp to run")
class LiveTest(unittest.TestCase):
    """Real yt-dlp, real network. TMPDIR must be a folder that this yt-dlp may write to."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.events = Events()
        self.ctx = self.context(LIVE_YTDLP)

    def context(self, ytdlp):
        config = Config(output_dir=self.root / "out", work_dir=self.root / "work", data_dir=self.root / "data",
                        tool_paths={}, limits=Limits())
        jobs = JobManager(self.events, config.limits)
        self.addCleanup(jobs.shutdown)
        tools = Tools(ytdlp=Tool(ytdlp, None), ffmpeg=Tool(shutil.which("ffmpeg"), None), ffprobe=None,
                      js_runtime=None)
        return Context(config, tools, jobs)

    def test_probe(self):
        info = downloader.handle_probe(self.ctx, {"url": VIDEO_URL})
        self.assertEqual((info["title"], info["uploader"], info["duration"]), ("Me at the zoo", "jawed", 19))
        self.assertIn(240, [option["height"] for option in info["video"]])
        self.assertTrue(info["audio"])

    def test_instagram_without_cookies(self):
        with self.assertRaises(HostError) as caught, self.assertLogs("nagare_host.downloader", "WARNING"):
            downloader.handle_probe(self.ctx, {"url": POST_URL})
        self.assertEqual(caught.exception.code, LOGIN_REQUIRED)

    def test_mp4_and_mp3(self):
        for payload, codecs in (({"mode": "video", "height": 240, "container": "mp4"}, "h264,aac"),
                                ({"mode": "audio", "audioFormat": "mp3"}, "mp3")):
            with self.subTest(payload=payload):
                final = self.events.final(downloader.handle_download(self.ctx, {"url": VIDEO_URL, **payload})["jobId"])
                self.assertEqual(final["status"], "done", final["error"])
                report = json.loads(subprocess.run(
                    ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name", "-of", "json",
                     str(self.root / "out" / final["file"])], capture_output=True, check=True).stdout)
                # Chapters, when the video has some, add a data stream: only audio and video matter here.
                media = [stream["codec_name"] for stream in report["streams"]
                         if stream["codec_type"] in ("video", "audio")]
                self.assertEqual(",".join(media), codecs)
        self.assertEqual(list((self.root / "work").iterdir()), [])

    def test_each_resolution_is_its_own_file(self):
        def download(height):
            reply = downloader.handle_download(self.ctx, {"url": VIDEO_URL, "mode": "video", "height": height})
            final = self.events.final(reply["jobId"])
            self.assertEqual(final["status"], "done", final["error"])
            return final["file"]

        first, other, again = download(240), download(144), download(240)
        self.assertEqual((first, other, again), ("Me at the zoo [jNQXAC9IVRw] 320x240.mp4",
                                                 "Me at the zoo [jNQXAC9IVRw] 192x144.mp4",
                                                 "Me at the zoo [jNQXAC9IVRw] 320x240 (1).mp4"))
        self.assertEqual(sorted(path.name for path in (self.root / "out").iterdir()), sorted((first, other, again)))

    def test_links_planted_in_the_output_folder_are_not_followed(self):
        # The security review's case: yt-dlp would take the link to a private video for the file
        # already downloaded, and its metadata step would remux it through the ".temp.mp4" link.
        name = "Me at the zoo [jNQXAC9IVRw] 320x240.mp4"
        victim, private = self.root / "victim.txt", self.root / "private.mp4"
        victim.write_bytes(b"victim")
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-f", "lavfi", "-i",
                        "testsrc2=d=1:s=320x240", str(private)], check=True)
        private_video = private.read_bytes()
        out = self.root / "out"
        out.mkdir()
        (out / name).symlink_to(private)
        (out / name.replace(".mp4", ".temp.mp4")).symlink_to(victim)
        reply = downloader.handle_download(self.ctx, {"url": VIDEO_URL, "mode": "video", "height": 240})
        final = self.events.final(reply["jobId"])
        self.assertEqual((victim.read_bytes(), private.read_bytes()), (b"victim", private_video))
        self.assertEqual((final["status"], final["file"]), ("done", name.replace(".mp4", " (1).mp4")))

    def test_cancel(self):
        slow = self.root / "slow-yt-dlp"  # slow enough to be canceled halfway
        slow.write_text(f'#!/bin/sh\nexec "{LIVE_YTDLP}" --limit-rate 20K "$@"\n')
        slow.chmod(0o755)
        ctx = self.context(str(slow))
        job_id = downloader.handle_download(ctx, {"url": VIDEO_URL, "mode": "video", "height": 240})["jobId"]
        deadline = time.monotonic() + 60
        while not any(event["progress"] for event in self.events.of(job_id) if event["stage"] == "download"):
            self.assertLess(time.monotonic(), deadline, "the download did not start")
            time.sleep(0.05)
        ctx.jobs.cancel(job_id)
        self.assertEqual(self.events.final(job_id)["status"], "canceled")
        self.assertEqual(list((self.root / "work").iterdir()), [])
        self.assertEqual(list((self.root / "out").iterdir()), [])


if __name__ == "__main__":
    unittest.main()
