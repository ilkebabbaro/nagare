import base64
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from nagare_host import converter
from nagare_host.config import Config, Limits
from nagare_host.context import Context
from nagare_host.errors import (BAD_REQUEST, CONVERT_FAILED, NO_SPACE, NOT_FOUND, TOO_LARGE, UPLOAD_INVALID,
                                HostError)
from nagare_host.jobs import FINAL_STATUSES, JobManager
from nagare_host.tools import Tool, Tools

FFMPEG = shutil.which("ffmpeg")
FFPROBE = shutil.which("ffprobe")
needs_ffmpeg = unittest.skipUnless(FFMPEG and FFPROBE, "ffmpeg and ffprobe are needed")


class Events:
    """Collects job snapshots like the server would send them."""

    def __init__(self):
        self._lock = threading.Lock()
        self._events = []

    def __call__(self, snapshot):
        with self._lock:
            self._events.append(snapshot)

    def of(self, job_id):
        with self._lock:
            return [event for event in self._events if event["id"] == job_id]

    def final(self, job_id, timeout=60.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            events = self.of(job_id)
            if events and events[-1]["status"] in FINAL_STATUSES:
                return events[-1]
            time.sleep(0.02)
        raise AssertionError(f"job {job_id} did not finish: {self.of(job_id)[-1:]}")


def b64(data):
    return base64.b64encode(data).decode("ascii")


class ConverterTestCase(unittest.TestCase):
    limits = Limits(chunk_bytes=64 * 1024)

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        config = Config(output_dir=self.root / "out", work_dir=self.root / "work", data_dir=self.root / "data",
                        tool_paths={}, limits=self.limits)
        config.ensure_dirs()
        self.events = Events()
        jobs = JobManager(self.events, self.limits)
        self.addCleanup(jobs.shutdown)
        tools = Tools(ytdlp=None, ffmpeg=Tool(FFMPEG or "/missing/ffmpeg", None),
                      ffprobe=Tool(FFPROBE or "/missing/ffprobe", None), js_runtime=None)
        self.ctx = Context(config, tools, jobs)

    def begin(self, name="clip.mkv", size=100, target="mp4", quality="medium", **extra):
        return converter.handle_begin(self.ctx, {"name": name, "size": size, "target": target, "quality": quality,
                                                 **extra})

    def upload(self, data, **begin_fields):
        begun = self.begin(size=len(data), **begin_fields)
        job_id, chunk = begun["jobId"], begun["chunkSize"]
        for offset in range(0, len(data), chunk):
            reply = converter.handle_chunk(self.ctx, {"jobId": job_id, "offset": offset,
                                                      "data": b64(data[offset:offset + chunk])})
            self.assertEqual(reply, {"received": min(offset + chunk, len(data))})
        return job_id

    def convert(self, path, target, quality="medium"):
        job_id = self.upload(path.read_bytes(), name=path.name, target=target, quality=quality)
        self.assertEqual(converter.handle_commit(self.ctx, {"jobId": job_id}), {})
        return self.events.final(job_id)

    def leftovers(self):
        hidden = [path.name for path in (self.root / "out").iterdir() if path.name.startswith(".")]
        return hidden + [path.name for path in (self.root / "work").iterdir()]

    def assertFails(self, call, code):
        with self.assertRaises(HostError) as caught:
            call()
        self.assertEqual(caught.exception.code, code)
        return caught.exception


def probe(path):
    output = subprocess.run([FFPROBE, "-v", "error", "-show_entries",
                             "format=format_name:stream=codec_type,codec_name,width,height", "-of", "json",
                             str(path)], capture_output=True, check=True).stdout
    report = json.loads(output)
    return report["format"]["format_name"], {stream["codec_type"]: stream for stream in report["streams"]}


@needs_ffmpeg
class ConversionTest(ConverterTestCase):
    @classmethod
    def setUpClass(cls):
        inputs = tempfile.TemporaryDirectory()
        cls.addClassCleanup(inputs.cleanup)
        cls.inputs = Path(inputs.name)
        run = [FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin"]
        # Odd dimensions on purpose: most targets need even ones.
        subprocess.run([*run, "-f", "lavfi", "-i", "testsrc2=d=1:s=321x241:r=25", "-f", "lavfi", "-i", "sine=d=1",
                        "-c:v", "libx264", "-c:a", "aac", str(cls.inputs / "clip.mkv")], check=True)
        # An audio file with cover art: the picture is a video stream, but not a video.
        cover = cls.inputs / "cover.png"
        subprocess.run([*run, "-f", "lavfi", "-i", "testsrc2=s=64x64", "-frames:v", "1", str(cover)], check=True)
        subprocess.run([*run, "-f", "lavfi", "-i", "sine=d=1", "-i", str(cover), "-map", "0", "-map", "1",
                        "-c:v", "mjpeg", "-disposition:v", "attached_pic", str(cls.inputs / "song.mp3")],
                       check=True)
        assert converter.parse_ffprobe(subprocess.run(
            [FFPROBE, "-v", "error", "-show_entries", "format=duration:stream=codec_type", "-of", "json",
             str(cls.inputs / "song.mp3")], capture_output=True, check=True).stdout).duration > 0.9

    def test_video_to_every_video_target(self):
        expected = {"mp4": ("mp4", "h264", "aac"), "mkv": ("matroska", "h264", "aac"),
                    "webm": ("webm", "vp9", "opus"), "mov": ("mov", "h264", "aac"),
                    "avi": ("avi", "mpeg4", "mp3")}
        for target, (container, video, audio) in expected.items():
            with self.subTest(target=target):
                final = self.convert(self.inputs / "clip.mkv", target)
                self.assertEqual(final["status"], "done", final["error"])
                self.assertEqual(final["file"], f"clip.{target}")
                format_name, streams = probe(self.root / "out" / final["file"])
                self.assertIn(container, format_name)
                self.assertEqual(streams["video"]["codec_name"], video)
                self.assertEqual((streams["video"]["width"], streams["video"]["height"]), (320, 240))
                self.assertEqual(streams["audio"]["codec_name"], audio)
        self.assertEqual(self.leftovers(), [])

    def test_video_to_every_audio_target(self):
        expected = {"mp3": "mp3", "m4a": "aac", "ogg": "vorbis", "opus": "opus", "flac": "flac",
                    "wav": "pcm_s16le"}
        for target, audio in expected.items():
            with self.subTest(target=target):
                final = self.convert(self.inputs / "clip.mkv", target, quality="low")
                self.assertEqual(final["status"], "done", final["error"])
                _, streams = probe(self.root / "out" / f"clip.{target}")
                self.assertEqual(list(streams), ["audio"])
                self.assertEqual(streams["audio"]["codec_name"], audio)

    def test_progress_and_names_that_never_overwrite(self):
        first = self.convert(self.inputs / "clip.mkv", "mp4")
        job_id = self.upload((self.inputs / "clip.mkv").read_bytes(), name="clip.mkv", target="mp4")
        uploaded = self.ctx.jobs.get(job_id).snapshot()
        self.assertEqual((uploaded["status"], uploaded["stage"], uploaded["progress"]), ("running", "upload", 1.0))
        converter.handle_commit(self.ctx, {"jobId": job_id})
        second = self.events.final(job_id)
        self.assertEqual((first["file"], second["file"]), ("clip.mp4", "clip (1).mp4"))
        statuses = [event["status"] for event in self.events.of(job_id)]
        self.assertEqual(statuses[0], "running")
        self.assertIn("queued", statuses)  # commit hands the job to the convert pool
        self.assertEqual((second["stage"], second["progress"]), ("convert", 1.0))

    def test_files_and_poundsad_hand_off(self):
        final = self.convert(self.inputs / "clip.mkv", "mp3")
        self.assertEqual((final["file"], final["files"], final["poundsad"]), ("clip.mp3", ["clip.mp3"], None))
        calls = []

        def deliver(ctx, job, paths, title):
            calls.append((paths, title, job.snapshot()["status"], job.snapshot()["files"]))
            job.update(stage="send", detail="poundsad")
            job.update(poundsad={"ok": True, "count": 1})

        fake = types.SimpleNamespace(deliver=deliver)
        with mock.patch.dict(sys.modules, {"nagare_host.poundsad": fake}):
            job_id = self.upload((self.inputs / "clip.mkv").read_bytes(), name="My clip.v2.mkv", target="mp3",
                                 poundsad=True)
            converter.handle_commit(self.ctx, {"jobId": job_id})
            final = self.events.final(job_id)
        # The title PoundSad gets is the source name without its extension.
        self.assertEqual(calls, [([self.root / "out" / "My clip.v2.mp3"], "My clip.v2", "running",
                                   ["My clip.v2.mp3"])])
        self.assertEqual((final["status"], final["stage"], final["poundsad"]),
                         ("done", "send", {"ok": True, "count": 1}))

    def test_a_broken_poundsad_module_breaks_only_the_hand_off(self):
        with mock.patch.dict(sys.modules, {"nagare_host.poundsad": None}), self.assertLogs("nagare_host.publish"):
            job_id = self.upload((self.inputs / "clip.mkv").read_bytes(), name="clip.mkv", target="mp3",
                                 poundsad=True)
            converter.handle_commit(self.ctx, {"jobId": job_id})
            final = self.events.final(job_id)
        self.assertEqual((final["status"], final["error"], final["file"]), ("done", None, "clip.mp3"))
        self.assertEqual((final["poundsad"]["ok"], final["poundsad"]["error"]["code"]), (False, "POUNDSAD_REFUSED"))

    def test_stray_requests_after_the_commit_leave_the_conversion_alone(self):
        data = (self.inputs / "clip.mkv").read_bytes()
        job_id = self.upload(data, name="clip.mkv", target="mkv")
        converter.handle_commit(self.ctx, {"jobId": job_id})
        self.assertFails(lambda: converter.handle_commit(self.ctx, {"jobId": job_id}), UPLOAD_INVALID)
        self.assertFails(lambda: converter.handle_chunk(
            self.ctx, {"jobId": job_id, "offset": len(data), "data": b64(b"x")}), UPLOAD_INVALID)
        self.assertEqual(self.events.final(job_id)["status"], "done")

    def test_links_planted_in_the_output_folder_are_not_followed(self):
        private = self.root / "private.mp4"
        private.write_bytes(b"private")
        (self.root / "out" / "clip.mp4").symlink_to(private)
        final = self.convert(self.inputs / "clip.mkv", "mp4")
        self.assertEqual((final["status"], final["file"]), ("done", "clip (1).mp4"))
        self.assertEqual(private.read_bytes(), b"private")

    def test_output_is_bounded_by_free_space(self):
        # A small file can grow a lot: one second of MP3 is about 88 KB of WAV.
        free = mock.Mock(free=converter.SPACE_MARGIN + 60_000)
        with (mock.patch.object(converter.shutil, "disk_usage", return_value=free),
              mock.patch.object(converter.proc, "run_streaming", wraps=converter.proc.run_streaming) as ffmpeg):
            final = self.convert(self.inputs / "song.mp3", "wav")
        args = ffmpeg.call_args.args[1]
        self.assertEqual(args[args.index("-fs") + 1], "60000")  # ffmpeg stops writing there
        self.assertEqual(final["error"]["code"], NO_SPACE)
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(list((self.root / "out").iterdir()), [])

    def test_audio_only_file_to_video_target(self):
        final = self.convert(self.inputs / "song.mp3", "mp4")
        self.assertEqual(final["status"], "error")
        self.assertEqual(final["error"]["code"], CONVERT_FAILED)
        self.assertIn("non contiene video", final["error"]["message"])
        self.assertEqual(self.convert(self.inputs / "song.mp3", "ogg")["status"], "done")
        self.assertEqual(self.leftovers(), [])

    def test_unreadable_files(self):
        garbage = self.inputs / "garbage.mp4"
        garbage.write_bytes(os.urandom(200_000))
        truncated = self.inputs / "truncated.mp4"
        subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-i",
                        str(self.inputs / "clip.mkv"), "-c", "copy", str(truncated)], check=True)
        truncated.write_bytes(truncated.read_bytes()[:4000])
        for path in (garbage, truncated):
            with self.subTest(path=path.name):
                final = self.convert(path, "mkv")
                self.assertEqual(final["status"], "error")
                self.assertEqual(final["error"]["code"], CONVERT_FAILED)
        self.assertEqual(self.leftovers(), [])

    def test_playlist_files_are_not_followed(self):
        # Without the demuxer whitelist, concat would read this file next to the upload.
        shutil.copy(self.inputs / "clip.mkv", self.root / "work" / "neighbour.mkv")
        crafted = self.inputs / "crafted.mkv"
        crafted.write_text("ffconcat version 1.0\nfile neighbour.mkv\n")
        final = self.convert(crafted, "mp4")
        self.assertEqual(final["status"], "error", "the neighbouring file was read")
        self.assertEqual(final["error"]["code"], CONVERT_FAILED)
        self.assertEqual(list((self.root / "out").iterdir()), [])

    def test_cancel_while_converting(self):
        long_clip = self.inputs / "long.mkv"
        subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-f", "lavfi", "-i",
                        "testsrc2=d=30:s=640x480:r=30", "-c:v", "libx264", "-preset", "ultrafast",
                        str(long_clip)], check=True)
        job_id = self.upload(long_clip.read_bytes(), name="long.mkv", target="webm")
        converter.handle_commit(self.ctx, {"jobId": job_id})
        deadline = time.monotonic() + 30
        while not any(event["stage"] == "convert" and event["progress"] for event in self.events.of(job_id)):
            self.assertLess(time.monotonic(), deadline, "no conversion progress")
            time.sleep(0.02)
        self.ctx.jobs.cancel(job_id)
        self.assertEqual(self.events.final(job_id)["status"], "canceled")
        self.assertEqual(self.leftovers(), [])
        self.assertEqual(list((self.root / "out").iterdir()), [])


class UploadHandlersTest(ConverterTestCase):
    def test_begin(self):
        begun = self.begin(name="../../Holiday\n.MOV", size=10)
        self.assertEqual(begun["chunkSize"], 64 * 1024)
        job = self.ctx.jobs.get(begun["jobId"])
        snapshot = job.snapshot()
        self.assertEqual((snapshot["kind"], snapshot["status"], snapshot["stage"]), ("convert", "running", "upload"))
        self.assertEqual(snapshot["title"], "Holiday .MOV")
        self.assertEqual([path.name.startswith("upload-") for path in (self.root / "work").iterdir()], [True])

    def test_invalid_begin(self):
        self.assertFails(lambda: self.begin(size=self.limits.max_upload_bytes + 1), TOO_LARGE)
        self.assertFails(lambda: self.begin(size=0), BAD_REQUEST)
        self.assertFails(lambda: self.begin(target="gif"), BAD_REQUEST)
        self.assertFails(lambda: self.begin(quality="best"), BAD_REQUEST)
        self.assertFails(lambda: self.begin(poundsad=1), BAD_REQUEST)
        with mock.patch.object(converter.shutil, "disk_usage", return_value=mock.Mock(free=10**6)):
            self.assertFails(lambda: self.begin(size=10**6), NO_SPACE)
        self.assertEqual(list((self.root / "work").iterdir()), [])

    def test_a_rejected_chunk_ends_the_job(self):
        job_id = self.begin(size=8)["jobId"]
        converter.handle_chunk(self.ctx, {"jobId": job_id, "offset": 0, "data": b64(b"1234")})
        error = self.assertFails(lambda: converter.handle_chunk(
            self.ctx, {"jobId": job_id, "offset": 0, "data": b64(b"1234")}), UPLOAD_INVALID)
        final = self.events.final(job_id)
        self.assertEqual(final["error"], {"code": UPLOAD_INVALID, "message": error.message})
        self.assertEqual(self.leftovers(), [])

    def test_commit_needs_every_byte(self):
        job_id = self.begin(size=8)["jobId"]
        converter.handle_chunk(self.ctx, {"jobId": job_id, "offset": 0, "data": b64(b"1234")})
        self.assertFails(lambda: converter.handle_commit(self.ctx, {"jobId": job_id}), UPLOAD_INVALID)
        self.assertEqual(self.events.final(job_id)["status"], "error")

    def test_cancel_while_uploading(self):
        job_id = self.begin(size=8)["jobId"]
        self.ctx.jobs.cancel(job_id)
        self.assertEqual(self.events.final(job_id)["status"], "canceled")
        self.assertEqual(self.leftovers(), [])
        self.assertFails(lambda: converter.handle_chunk(
            self.ctx, {"jobId": job_id, "offset": 0, "data": b64(b"1234")}), UPLOAD_INVALID)

    def test_wrong_jobs(self):
        self.assertFails(lambda: converter.handle_chunk(
            self.ctx, {"jobId": "j000000000000", "offset": 0, "data": "AAAA"}), NOT_FOUND)
        download = self.ctx.jobs.create("download", "Me at the zoo")
        self.assertFails(lambda: converter.handle_commit(self.ctx, {"jobId": download.id}), UPLOAD_INVALID)


class IdleUploadTest(ConverterTestCase):
    limits = Limits(upload_idle_seconds=1)

    def test_an_idle_upload_fails(self):
        job_id = self.begin(size=8)["jobId"]
        final = self.events.final(job_id, timeout=5)
        self.assertEqual(final["error"]["code"], UPLOAD_INVALID)
        self.assertEqual(self.leftovers(), [])


class PureFunctionsTest(unittest.TestCase):
    def test_parse_ffprobe(self):
        report = {"streams": [{"codec_type": "video", "disposition": {"attached_pic": 0}},
                              {"codec_type": "audio"}], "format": {"duration": "19.0"}}
        self.assertEqual(converter.parse_ffprobe(json.dumps(report).encode()),
                         converter.MediaFacts(19.0, has_video=True, has_audio=True))
        cover = {"streams": [{"codec_type": "audio"}, {"codec_type": "video", "disposition": {"attached_pic": 1}}],
                 "format": {"duration": "N/A"}}
        self.assertEqual(converter.parse_ffprobe(json.dumps(cover).encode()),
                         converter.MediaFacts(None, has_video=False, has_audio=True))
        self.assertIsNone(converter.parse_ffprobe(b"not json"))
        self.assertIsNone(converter.parse_ffprobe(b"[]"))


if __name__ == "__main__":
    unittest.main()
