"""Pure helpers around yt-dlp: its command lines, and the MediaInfo summary of what a video offers."""

import json
import re
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import NamedTuple
from urllib.parse import parse_qs, urlsplit

from .errors import UNSUPPORTED_URL, HostError
from .tools import JsRuntime
from .validation import MediaUrl, Section

VIDEO_CONTAINERS = ("mp4", "mkv")
AUDIO_FORMATS = ("mp3", "m4a", "opus", "flac", "wav")
MIN_HEIGHT, MAX_HEIGHT = 144, 7680  # 7680: the long side of a vertical 8K video

# Video names carry the resolution ("1280x720"), so another resolution of the same video is a new
# file rather than the one already downloaded. Audio names differ by their extension already.
VIDEO_OUTPUT = "%(title).150B [%(id)s] %(resolution)s.%(ext)s"
AUDIO_OUTPUT = "%(title).150B [%(id)s].%(ext)s"
# A clip is first named "<name> #<start>.<ext>", unique in the job folder (clips never share a
# start), then published as "<name> [clip 01m23s-02m10s].<ext>" (docs/PROTOCOL.md, Spezzoni).
CLIP_MARKER = " #"
_CLIP_OUTPUT_SUFFIX = CLIP_MARKER + "%(section_start)s.%(ext)s"
MAX_CLIP_NAME_BYTES = 240  # of the 255 a file name may take: " (N)" may still be added
# ffmpeg cuts webm audio by stream copy only at its clusters, seconds away from the asked start:
# audio clips are re-encoded too, at a bitrate high enough for the final conversion not to suffer.
_CLIP_AUDIO_ARGS = "ffmpeg_o:-b:a 256k"
SINGLE_MEDIA_MESSAGE = "Indirizzo non supportato: apri un singolo video o post."

# A live in progress never ends: refused by the probe, and by yt-dlp itself when downloading (a
# media.download may come without a fresh probe). Ended lives (was_live, post_live) are fine.
LIVE_MESSAGE = "Le dirette non si possono scaricare mentre sono in corso."
LIVE_FILTER = "!is_live & live_status!=?is_live & live_status!=?is_upcoming"  # "?": unknown passes
# yt-dlp's exit status when a --break-match-filters filter rejects a video.
REJECTED_EXIT_STATUS = 101

# Machine-readable stdout lines, parsed by progress.py: a prefix, then JSON. The "|null" defaults
# keep the JSON valid when a field is missing (yt-dlp would print "NA").
DOWNLOAD_PREFIX = "nagare-download "
POSTPROCESS_PREFIX = "nagare-postprocess "
FILE_PREFIX = "nagare-file "
SECTION_PREFIX = "nagare-section "
_ITEM_FIELDS = '"index": %(info.playlist_index|null)j, "count": %(info.n_entries|null)j'
DOWNLOAD_TEMPLATE = ("download:" + DOWNLOAD_PREFIX
                     + '{"progress": %(progress)j, "vcodec": %(info.vcodec|null)j, ' + _ITEM_FIELDS + "}")
POSTPROCESS_TEMPLATE = "postprocess:" + POSTPROCESS_PREFIX + '{"progress": %(progress)j, ' + _ITEM_FIELDS + "}"
FILE_TEMPLATE = "after_move:" + FILE_PREFIX + '{"path": %(filepath)j, "start": %(section_start|null)j}'
# Printed as each clip starts: ffmpeg, which cuts it, reports no progress until it is done.
SECTION_TEMPLATE = "before_dl:" + SECTION_PREFIX + '{"start": %(section_start|null)j}'

# Same shapes as isMediaPage() in extension/shared/protocol.js: one video, or one post.
_YOUTUBE_VIDEO_PATH = re.compile(r"/(?:shorts|live|embed)/[\w-]{6,}", re.ASCII)
_INSTAGRAM_POST_PATH = re.compile(r"(?:/[\w.]+)?/(?:p|reels?|tv)/[\w-]+|/stories/[\w.]+/\d+", re.ASCII)
# The image hosts that the CSP of the extension pages allows (docs/PROTOCOL.md, MediaInfo).
_THUMBNAIL_HOST = re.compile(r"i\.ytimg\.com|[a-z0-9.-]+\.(?:cdninstagram\.com|fbcdn\.net)")

# Source codec preferred for each audio format: when it matches, yt-dlp copies instead of re-encoding.
_AUDIO_SOURCE_CODECS = {"mp3": "mp3", "m4a": "mp4a", "opus": "opus"}


def is_single_media(media: MediaUrl) -> bool:
    """True for one video or post; playlists, channels and profiles would download everything they list."""
    parts = urlsplit(media.url)
    if media.site == "instagram":
        return _INSTAGRAM_POST_PATH.match(parts.path) is not None
    if parts.hostname == "youtu.be":
        return len(parts.path) > 1
    if parts.path == "/watch":
        return "v" in parse_qs(parts.query)
    return _YOUTUBE_VIDEO_PATH.match(parts.path) is not None


# ---- Command lines ---------------------------------------------------------------------------

def base_args(ytdlp: str, ffmpeg: str, js_runtime: JsRuntime | None, cookies: Path | None) -> list[str]:
    """Options of every yt-dlp run. The user's yt-dlp configuration is never loaded."""
    args = [ytdlp, "--ignore-config", "--color", "never", "--ffmpeg-location", ffmpeg]
    if js_runtime is not None:
        args += ["--js-runtimes", f"{js_runtime.name}:{js_runtime.path}"]
    if cookies is not None:
        args += ["--cookies", str(cookies)]
    return args


def probe_args(base: list[str], url: str) -> list[str]:
    # --flat-playlist: a list of links (playlist, channel, profile) is never resolved video by video.
    return [*base, "-J", "--skip-download", "--no-playlist", "--flat-playlist", "--", url]


def video_selection(height: int, container: str, *, clips: bool = False) -> list[str]:
    """Streams at the chosen height or the best one below it (the smallest if all are taller), and the name."""
    selector = f"bv*[height<={height}]+ba/b[height<={height}]/wv*+ba/w"
    # For mp4, height comes before codec: H.264 and AAC win only among streams of the same height.
    sort = ["-S", "lang,height,vcodec:h264,acodec:aac"] if container == "mp4" else []
    return ["-f", selector, *sort, "--merge-output-format", container, "--remux-video", container,
            "-o", _output(VIDEO_OUTPUT, clips)]


def audio_selection(audio_format: str, *, clips: bool = False) -> list[str]:
    codec = _AUDIO_SOURCE_CODECS.get(audio_format)
    selector = f"ba[acodec^={codec}]/ba/b" if codec else "ba/b"
    clip_args = ["--downloader-args", _CLIP_AUDIO_ARGS] if clips else []
    return ["-f", selector, "-x", "--audio-format", audio_format, "--audio-quality", "0", *clip_args,
            "-o", _output(AUDIO_OUTPUT, clips)]


def _output(template: str, clips: bool) -> str:
    return template.removesuffix(".%(ext)s") + _CLIP_OUTPUT_SUFFIX if clips else template


def section_args(sections: Sequence[Section]) -> list[str]:
    """One file per clip, cut where asked: without forced keyframes a cut falls on the keyframe
    before (video) or on a webm cluster (audio), up to seconds away."""
    if not sections:
        return []
    ranges = [arg for section in sections
              for arg in ("--download-sections", f"*{_seconds_text(section.start)}-{_seconds_text(section.end)}")]
    return [*ranges, "--force-keyframes-at-cuts", "--print", SECTION_TEMPLATE]


def _seconds_text(seconds: float) -> str:
    """83.4 -> "83.4", 5.0 -> "5": plain decimals, never an exponent."""
    return f"{seconds:.3f}".rstrip("0").rstrip(".")


def download_args(base: list[str], url: str, selection: list[str], *, job_dir: Path,
                  sections: Sequence[Section] = ()) -> list[str]:
    """yt-dlp works only in the job's private folder (home, and so temp): the output folder may
    hold links planted by other apps, which yt-dlp would follow. The host publishes the result."""
    return [
        *base, "--no-playlist", "--flat-playlist", "--break-match-filters", LIVE_FILTER, *selection,
        *section_args(sections),
        "--embed-metadata", "--no-overwrites",
        "-P", f"home:{job_dir}",
        # --print implies --quiet, which would send the postprocess lines to stderr.
        "--no-quiet", "--newline",
        "--progress-template", DOWNLOAD_TEMPLATE,
        "--progress-template", POSTPROCESS_TEMPLATE,
        "--print", FILE_TEMPLATE,
        "--", url,
    ]


def clip_name(work_name: str, section: Section) -> str:
    """The published name of a clip that yt-dlp wrote as "<name> #<start>.<ext>"."""
    path = Path(work_name)
    # The last marker is the one yt-dlp added: a title may hold " #" too.
    base = path.stem.rpartition(CLIP_MARKER)[0] or path.stem
    tag = f" [clip {clip_timestamp(section.start)}-{clip_timestamp(section.end)}]{path.suffix}"
    # The tag must stay whole (PoundSad names a clip's sound after it): the base gives way instead,
    # cut on a character boundary, leaving room for the " (N)" of a name clash.
    room = max(MAX_CLIP_NAME_BYTES - len(tag.encode("utf-8")), 1)
    base = base.encode("utf-8")[:room].decode("utf-8", "ignore").rstrip() or "clip"
    return base + tag


def clip_timestamp(seconds: float) -> str:
    """83.9 -> "01m23s", 3723 -> "1h02m03s": whole seconds, truncated."""
    hours, rest = divmod(int(seconds), 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}h{minutes:02d}m{secs:02d}s" if hours else f"{minutes:02d}m{secs:02d}s"


# ---- MediaInfo -------------------------------------------------------------------------------

def json_object(data: str | bytes) -> dict | None:
    """The JSON object in data; None for anything else, such as the "null" of a failed yt-dlp -J."""
    try:
        value = json.loads(data)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def summarize(info: dict, media: MediaUrl) -> dict:
    """MediaInfo of docs/PROTOCOL.md: a few fields, no stream URLs, no format list."""
    entries = _media_entries(info)
    if any(entry.get("is_live") is True or entry.get("live_status") in ("is_live", "is_upcoming")
           for entry in entries):  # the same rule as LIVE_FILTER
        raise HostError(UNSUPPORTED_URL, LIVE_MESSAGE)
    first = entries[0] if entries else {}
    return {
        "url": media.url,
        "site": media.site,
        "id": _text(info.get("id"), 64),
        "title": _text(info.get("title")) or _text(info.get("id"), 64) or media.url[:300],
        "uploader": _text(info.get("uploader") or info.get("channel")),
        "duration": whole_number(first.get("duration")) if len(entries) == 1 else None,
        "thumbnail": _thumbnail(info.get("thumbnail") or first.get("thumbnail")),
        "items": len(entries),
        "video": _video_options(entries),
        "audio": any(_has_audio(f) for entry in entries for f in _usable_formats(entry)),
    }


def _media_entries(info: dict) -> list[dict]:
    """The videos behind a probe: the result itself, or the items of a multi-item post."""
    if info.get("_type") not in ("playlist", "multi_video"):
        return [info]
    # Items that failed (e.g. the photos of a mixed Instagram post) are null.
    entries = [entry for entry in info.get("entries") or () if isinstance(entry, dict)]
    if any(entry.get("_type") in ("url", "url_transparent") for entry in entries):
        raise HostError(UNSUPPORTED_URL, SINGLE_MEDIA_MESSAGE)
    return entries


def _usable_formats(entry: dict) -> list[dict]:
    """Formats, worst to best as yt-dlp sorts them, without storyboards and DRM-protected ones."""
    return [f for f in entry.get("formats") or ()
            if isinstance(f, dict) and f.get("has_drm") is not True
            and "mhtml" not in (f.get("ext"), f.get("protocol"))]


class _Height(NamedTuple):
    """What one video offers at one height."""
    fps: int | None  # the highest
    size: int | None  # of the best format there, plus the best audio
    width: int | None


def _video_options(entries: list[dict]) -> list[dict]:
    """One option per height, tallest first; a multi-item size is known only if every item has it."""
    per_entry = [_heights(entry) for entry in entries]
    options, labels = [], set()
    for height in sorted({height for heights in per_entry for height in heights}, reverse=True):
        known = [heights[height] for heights in per_entry if height in heights]
        fps = _highest(item.fps for item in known)
        # Named after the short side, like YouTube: a vertical 1080×1920 video is "1080p".
        width = _highest(item.width for item in known) or height
        label = f"{min(width, height)}p{fps if fps and fps > 30 else ''}"
        if label in labels:
            # Items of different orientation can share a label: the taller option, already
            # listed, gives each item its best stream up to that height.
            continue
        labels.add(label)
        sizes = [heights[height].size if height in heights else None for heights in per_entry]
        options.append({"height": height, "fps": fps, "label": label,
                        "size": None if None in sizes else sum(sizes)})
    return options


def _heights(entry: dict) -> dict[int, _Height]:
    formats = _usable_formats(entry)
    audio_only = [f for f in formats if f.get("vcodec") == "none" and _has_audio(f)]
    best_audio = audio_only[-1] if audio_only else None
    heights: dict[int, _Height] = {}
    for f in formats:  # worst to best: the last format seen at a height is the best one there
        height = f.get("height")
        if f.get("vcodec") == "none" or not isinstance(height, int) or height <= 0:
            continue
        previous = heights.get(height, _Height(None, None, None))
        heights[height] = _Height(fps=_highest((whole_number(f.get("fps")), previous.fps)),
                                  size=_estimate_size(f, best_audio),
                                  width=_highest((whole_number(f.get("width")), previous.width)))
    return heights


def _highest(values: Iterable[int | None]) -> int | None:
    return max((value for value in values if value), default=None)


def _estimate_size(video: dict, best_audio: dict | None) -> int | None:
    size = _size(video)
    if size is None or video.get("acodec") != "none" or best_audio is None:
        return size  # unknown, or the format already carries its audio, or there is no audio
    audio_size = _size(best_audio)
    return None if audio_size is None else size + audio_size


def _has_audio(f: dict) -> bool:
    # yt-dlp writes "none" only when it knows there is no audio; None means unknown.
    return f.get("acodec") != "none"


def _size(f: dict) -> int | None:
    return whole_number(f.get("filesize") or f.get("filesize_approx"))


def whole_number(value: object) -> int | None:
    """A non-negative number rounded to an integer (29.97 fps -> 30), else None."""
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value < 2**53:
        return None
    return round(value)


def _text(value: object, limit: int = 300) -> str | None:
    # 300 characters is also the limit of DownloadRequest.title, which the UI fills from here.
    if not isinstance(value, str):
        return None
    return value.strip()[:limit] or None


def _thumbnail(value: object) -> str | None:
    """An https URL that the pages may load; any other address would only be blocked by the CSP."""
    if not isinstance(value, str) or len(value) > 2048 or not re.fullmatch(r"https://[!-~]+", value):
        return None
    try:
        parts = urlsplit(value)
    except ValueError:
        return None
    # The authority must be the bare host name: no user info, no port.
    if parts.netloc != parts.hostname or not _THUMBNAIL_HOST.fullmatch(parts.netloc):
        return None
    return value
