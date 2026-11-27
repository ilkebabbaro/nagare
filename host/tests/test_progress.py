import json
import unittest

from nagare_host import formats, progress


def download_line(fields, vcodec="avc1.4D400C", index=None, count=None):
    return formats.DOWNLOAD_PREFIX + json.dumps(
        {"progress": fields, "vcodec": vcodec, "index": index, "count": count})


def postprocess_line(postprocessor, status="started", index=None, count=None):
    return formats.POSTPROCESS_PREFIX + json.dumps(
        {"progress": {"status": status, "postprocessor": postprocessor}, "index": index, "count": count})


class YtDlpProgressTest(unittest.TestCase):
    def test_downloading_video(self):
        line = download_line({"status": "downloading", "downloaded_bytes": 108270, "total_bytes": 433081,
                              "speed": 3145728.4, "eta": 36.6, "filename": "/w/j1/Me [x].f133.mp4"})
        self.assertEqual(progress.parse_progress(line),
                         progress.Progress("download", "video", 108270 / 433081, 3145728, 37))

    def test_estimates_and_fragments(self):
        estimate = download_line({"status": "downloading", "downloaded_bytes": 50,
                                  "total_bytes_estimate": 200.0, "speed": None, "eta": None})
        self.assertEqual(progress.parse_progress(estimate).progress, 0.25)
        fragments = download_line({"status": "downloading", "downloaded_bytes": 10,
                                   "fragment_index": 3, "fragment_count": 12})
        self.assertEqual(progress.parse_progress(fragments).progress, 0.25)
        unknown = download_line({"status": "downloading", "downloaded_bytes": 10})
        self.assertIsNone(progress.parse_progress(unknown).progress)

    def test_audio_part_and_finished(self):
        line = download_line({"status": "finished", "downloaded_bytes": 309288, "total_bytes": 309288,
                              "speed": 6493016.7}, vcodec="none")
        self.assertEqual(progress.parse_progress(line), progress.Progress("download", "audio", 1.0, None, None))

    def test_items_of_a_multi_item_post(self):
        line = download_line({"status": "downloading", "downloaded_bytes": 1, "total_bytes": 4},
                             index=2, count=3)
        self.assertEqual(progress.parse_progress(line).detail, "2/3")
        self.assertEqual(progress.parse_progress(postprocess_line("Merger", index=2, count=3)).detail, "2/3")
        single = download_line({"status": "downloading", "downloaded_bytes": 1, "total_bytes": 4},
                               index=1, count=1)
        self.assertEqual(progress.parse_progress(single).detail, "video")

    def test_postprocessing(self):
        self.assertEqual(progress.parse_progress(postprocess_line("Merger")),
                         progress.Progress("postprocess", "merge", None, None, None))
        self.assertEqual(progress.parse_progress(postprocess_line("ExtractAudio")).detail, "extract")
        self.assertIsNone(progress.parse_progress(postprocess_line("MoveFiles")).detail)
        self.assertIsNone(progress.parse_progress(postprocess_line("Merger", status="finished")))

    def test_other_lines_are_ignored(self):
        for line in ("[download] Destination: /w/j1/Me [x].f133.mp4",
                     "[Merger] Merging formats into \"/w/j1/Me [x].mp4\"",
                     formats.DOWNLOAD_PREFIX + "{not json",
                     formats.DOWNLOAD_PREFIX + "[1, 2]",
                     download_line({"status": "error"}),
                     download_line("NA"),
                     ""):
            with self.subTest(line=line):
                self.assertIsNone(progress.parse_progress(line))
                self.assertIsNone(progress.parse_final_path(line))

    def test_final_path(self):
        self.assertEqual(progress.parse_final_path(formats.FILE_PREFIX + '"/out/Me at the zoo [x].mp4"'),
                         "/out/Me at the zoo [x].mp4")
        self.assertEqual(progress.parse_final_path(formats.FILE_PREFIX + '"/out/\\u6d41 [x].mp3"'),
                         "/out/流 [x].mp3")
        self.assertIsNone(progress.parse_final_path(formats.FILE_PREFIX + "NA"))
        self.assertIsNone(progress.parse_final_path(formats.FILE_PREFIX + '""'))


class FfmpegProgressTest(unittest.TestCase):
    def test_ffmpeg_progress(self):
        self.assertEqual(progress.ffmpeg_progress({"out_time_us": "5000000", "speed": "2.5x"}, 20.0), (0.25, 6))
        self.assertEqual(progress.ffmpeg_progress({"out_time_us": "N/A", "speed": "N/A"}, 20.0), (None, None))
        self.assertEqual(progress.ffmpeg_progress({"out_time_us": "5000000", "speed": "N/A"}, None), (None, None))
        self.assertEqual(progress.ffmpeg_progress({"out_time_us": "25000000", "speed": "0x"}, 20.0), (1.0, None))
        self.assertEqual(progress.ffmpeg_progress({"out_time_us": "-23220"}, 20.0), (0.0, None))

    def test_blocks_of_lines(self):
        reader = progress.FfmpegProgress(duration=10.0)
        block = ["frame=12", "out_time_us=2500000", "out_time=00:00:02.500000", "speed= 5.0x"]
        self.assertEqual([reader.feed(line) for line in block], [None] * 4)
        self.assertEqual(reader.feed("progress=continue"), (0.25, 2))
        self.assertEqual(reader.feed("out_time_us=10000000"), None)
        self.assertEqual(reader.feed("progress=end"), (1.0, 0))

    def test_float_or_none(self):
        self.assertEqual(progress.float_or_none("19.000000"), 19.0)
        for value in ("N/A", "", None, "nan", "inf"):
            self.assertIsNone(progress.float_or_none(value))


if __name__ == "__main__":
    unittest.main()
