"""Progress lines of the child processes: yt-dlp's (see the templates in formats.py) and ffmpeg's."""

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass

from .formats import DOWNLOAD_PREFIX, FILE_PREFIX, POSTPROCESS_PREFIX, json_object, whole_number

# yt-dlp postprocessors worth naming; the others (metadata, moving the file...) take a moment.
_POSTPROCESS_DETAILS = {"Merger": "merge", "ExtractAudio": "extract"}


@dataclass(frozen=True)
class Progress:
    """Job fields carried by one yt-dlp progress line."""
    stage: str  # "download" | "postprocess"
    detail: str | None
    progress: float | None
    speed: int | None
    eta: int | None


def parse_progress(line: str) -> Progress | None:
    """The job fields of a download or postprocess line; None for any other line."""
    if line.startswith(DOWNLOAD_PREFIX):
        record = json_object(line[len(DOWNLOAD_PREFIX):])
        return _download_progress(record) if record else None
    if line.startswith(POSTPROCESS_PREFIX):
        record = json_object(line[len(POSTPROCESS_PREFIX):])
        return _postprocess_progress(record) if record else None
    return None


def parse_final_path(line: str) -> str | None:
    """The path of a finished file, printed once per file after it reached the output folder."""
    if not line.startswith(FILE_PREFIX):
        return None
    try:
        path = json.loads(line[len(FILE_PREFIX):])
    except ValueError:
        return None
    return path if isinstance(path, str) and path else None


def _download_progress(record: dict) -> Progress | None:
    progress = record.get("progress")
    status = progress.get("status") if isinstance(progress, dict) else None
    if status not in ("downloading", "finished"):
        return None
    detail = _item_detail(record) or ("audio" if record.get("vcodec") == "none" else "video")
    if status == "finished":
        return Progress("download", detail, 1.0, None, None)
    return Progress("download", detail, _fraction(progress), whole_number(progress.get("speed")),
                    whole_number(progress.get("eta")))


def _postprocess_progress(record: dict) -> Progress | None:
    progress = record.get("progress")
    if not isinstance(progress, dict) or progress.get("status") != "started":
        return None
    detail = _item_detail(record) or _POSTPROCESS_DETAILS.get(progress.get("postprocessor"))
    return Progress("postprocess", detail, None, None, None)


def _item_detail(record: dict) -> str | None:
    """ "2/3" while downloading the items of a multi-item post. """
    index, count = whole_number(record.get("index")), whole_number(record.get("count"))
    return f"{index}/{count}" if index and count and count > 1 else None


def _fraction(progress: dict) -> float | None:
    done = whole_number(progress.get("downloaded_bytes"))
    total = whole_number(progress.get("total_bytes")) or whole_number(progress.get("total_bytes_estimate"))
    if done is None or not total:  # fragmented downloads may only count fragments
        done, total = whole_number(progress.get("fragment_index")), whole_number(progress.get("fragment_count"))
    return min(done / total, 1.0) if done is not None and total else None


class FfmpegProgress:
    """Collects the key=value lines of `ffmpeg -progress`; each block ends with a "progress=" line."""

    def __init__(self, duration: float | None):
        self._duration = duration
        self._values: dict[str, str] = {}

    def feed(self, line: str) -> tuple[float | None, int | None] | None:
        """(progress, eta) at the end of a block; None for the lines inside it."""
        key, _, value = line.partition("=")
        if key.strip() != "progress":
            self._values[key.strip()] = value.strip()
            return None
        return ffmpeg_progress(self._values, self._duration)


def ffmpeg_progress(values: Mapping[str, str], duration: float | None) -> tuple[float | None, int | None]:
    """Fraction done and seconds left; speed is how many media seconds ffmpeg handles per second."""
    done = float_or_none(values.get("out_time_us"))
    if not duration or done is None:
        return None, None
    done = max(done / 1_000_000, 0.0)
    speed = float_or_none(values.get("speed", "").removesuffix("x"))
    eta = round(max(duration - done, 0.0) / speed) if speed and speed > 0 else None
    return min(done / duration, 1.0), eta


def float_or_none(value: object) -> float | None:
    """A finite number from ffmpeg or ffprobe text, which reads "N/A" while it is unknown."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None
