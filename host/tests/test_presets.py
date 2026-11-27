import unittest

from nagare_host import presets
from nagare_host.errors import CONVERT_FAILED, HostError

ALL_ENCODERS = frozenset({"libx264", "libopenh264", "mpeg4", "libvpx-vp9", "aac", "libopus",
                          "libvorbis", "libmp3lame", "flac", "pcm_s16le"})
VIDEO_FILTER = "scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p"

# Trimmed output of `ffmpeg -hide_banner -encoders` (ffmpeg 9.0.2).
ENCODER_LISTING = """Encoders:
 V..... = Video
 A..... = Audio
 S..... = Subtitle
 ------
 V....D libx264              libx264 H.264 / AVC / MPEG-4 AVC / MPEG-4 part 10 (codec h264)
 V.S..D mpeg4                MPEG-4 part 2
 A....D aac                  AAC (Advanced Audio Coding)
 A....D pcm_s16le            PCM signed 16-bit little-endian
"""


def value_after(args, option):
    return args[args.index(option) + 1]


class TargetsTest(unittest.TestCase):
    def test_targets_match_the_protocol(self):
        video = [name for name in presets.TARGETS if presets.is_video(name)]
        audio = [name for name in presets.TARGETS if not presets.is_video(name)]
        self.assertEqual(video, ["mp4", "mkv", "webm", "mov", "avi"])
        self.assertEqual(audio, ["mp3", "m4a", "ogg", "opus", "flac", "wav"])

    def test_every_target_and_quality(self):
        codecs = {"mp4": ("libx264", "aac", "mp4"), "mkv": ("libx264", "aac", "matroska"),
                  "webm": ("libvpx-vp9", "libopus", "webm"), "mov": ("libx264", "aac", "mov"),
                  "avi": ("mpeg4", "libmp3lame", "avi"), "mp3": (None, "libmp3lame", "mp3"),
                  "m4a": (None, "aac", "ipod"), "ogg": (None, "libvorbis", "ogg"),
                  "opus": (None, "libopus", "opus"), "flac": (None, "flac", "flac"),
                  "wav": (None, "pcm_s16le", "wav")}
        for target, (video, audio, muxer) in codecs.items():
            for quality in presets.QUALITIES:
                with self.subTest(target=target, quality=quality):
                    args = presets.output_args(target, quality, ALL_ENCODERS)
                    self.assertEqual(args[-2:], ["-f", muxer])
                    self.assertEqual(value_after(args, "-c:a"), audio)
                    if video:
                        self.assertEqual(args[:4], ["-map", "0:V:0", "-map", "0:a:0?"])
                        self.assertEqual(value_after(args, "-vf"), VIDEO_FILTER)
                        self.assertEqual(value_after(args, "-c:v"), video)
                    else:
                        self.assertEqual(args[:2], ["-map", "0:a:0"])
                        self.assertNotIn("-c:v", args)
                    self.assertEqual("-movflags" in args, target in ("mp4", "mov"))

    def test_full_argument_lists(self):
        self.assertEqual(presets.output_args("mp4", "high", ALL_ENCODERS), [
            "-map", "0:V:0", "-map", "0:a:0?", "-vf", VIDEO_FILTER,
            "-c:v", "libx264", "-crf", "18", "-c:a", "aac", "-b:a", "256k",
            "-movflags", "+faststart", "-f", "mp4"])
        self.assertEqual(presets.output_args("webm", "medium", ALL_ENCODERS), [
            "-map", "0:V:0", "-map", "0:a:0?", "-vf", VIDEO_FILTER,
            "-c:v", "libvpx-vp9", "-crf", "31", "-b:v", "0", "-row-mt", "1", "-deadline", "good",
            "-cpu-used", "4", "-c:a", "libopus", "-b:a", "128k", "-f", "webm"])
        self.assertEqual(presets.output_args("avi", "low", ALL_ENCODERS), [
            "-map", "0:V:0", "-map", "0:a:0?", "-vf", VIDEO_FILTER,
            "-c:v", "mpeg4", "-q:v", "6", "-tag:v", "XVID", "-c:a", "libmp3lame", "-b:a", "128k",
            "-f", "avi"])
        self.assertEqual(presets.output_args("mp3", "high", ALL_ENCODERS),
                         ["-map", "0:a:0", "-c:a", "libmp3lame", "-q:a", "0", "-f", "mp3"])

    def test_quality_changes_the_rate(self):
        crf = [value_after(presets.output_args("mkv", quality, ALL_ENCODERS), "-crf")
               for quality in presets.QUALITIES]
        self.assertEqual(crf, ["18", "23", "28"])
        vorbis = [value_after(presets.output_args("ogg", quality, ALL_ENCODERS), "-q:a")
                  for quality in presets.QUALITIES]
        self.assertEqual(vorbis, ["8", "6", "4"])

    def test_lossless_targets_ignore_quality(self):
        for target in ("flac", "wav"):
            with self.subTest(target=target):
                high, medium, low = (presets.output_args(target, quality, ALL_ENCODERS)
                                     for quality in presets.QUALITIES)
                self.assertEqual(high, medium)
                self.assertEqual(high, low)


class FallbackTest(unittest.TestCase):
    def test_h264_fallbacks(self):
        without_x264 = ALL_ENCODERS - {"libx264"}
        args = presets.output_args("mp4", "medium", without_x264)
        self.assertEqual(value_after(args, "-c:v"), "libopenh264")
        self.assertEqual(value_after(args, "-b:v"), "4M")
        args = presets.output_args("mov", "medium", without_x264 - {"libopenh264"})
        self.assertEqual(value_after(args, "-c:v"), "mpeg4")
        self.assertEqual(value_after(args, "-q:v"), "4")
        self.assertNotIn("-tag:v", args)  # the XVID tag is for AVI only

    def test_missing_encoders(self):
        for target, missing in (("webm", "libvpx-vp9"), ("mp3", "libmp3lame"), ("opus", "libopus"),
                                ("mp4", "aac")):
            with self.subTest(target=target), self.assertRaises(HostError) as caught:
                presets.output_args(target, "high", ALL_ENCODERS - {missing})
            self.assertEqual(caught.exception.code, CONVERT_FAILED)
            self.assertIn(missing, caught.exception.message)


class EncoderListingTest(unittest.TestCase):
    def test_parse_encoders(self):
        self.assertEqual(presets.parse_encoders(ENCODER_LISTING),
                         {"libx264", "mpeg4", "aac", "pcm_s16le"})
        self.assertEqual(presets.parse_encoders("no listing at all"), frozenset())


if __name__ == "__main__":
    unittest.main()
