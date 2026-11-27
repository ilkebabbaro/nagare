"""Pure helpers around yt-dlp: command lines, the MediaInfo summary, progress lines, error messages."""

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple
from urllib.parse import parse_qs, urlsplit

from .errors import (DOWNLOAD_FAILED, LOGIN_REQUIRED, NO_SPACE, PROBE_FAILED, UNAVAILABLE,
                     UNSUPPORTED_URL, HostError)
from .tools import JsRuntime
from .validation import MediaUrl

VIDEO_CONTAINERS = ("mp4", "mkv")
AUDIO_FORMATS = ("mp3", "m4a", "opus", "flac", "wav")
MIN_HEIGHT, MAX_HEIGHT = 144, 4320

OUTPUT_TEMPLATE = "%(title).150B [%(id)s].%(ext)s"
SINGLE_MEDIA_MESSAGE = "Indirizzo non supportato: apri un singolo video o post."

# Machine-readable stdout lines: a prefix, then JSON. The "|null" defaults keep the JSON valid
# when a field is missing (yt-dlp would print "NA").
DOWNLOAD_PREFIX = "nagare-download "
POSTPROCESS_PREFIX = "nagare-postprocess "
FILE_PREFIX = "nagare-file "
_ITEM_FIELDS = '"index": %(info.playlist_index|null)j, "count": %(info.n_entries|null)j'
DOWNLOAD_TEMPLATE = ("download:" + DOWNLOAD_PREFIX
                     + '{"progress": %(progress)j, "vcodec": %(info.vcodec|null)j, ' + _ITEM_FIELDS + "}")
POSTPROCESS_TEMPLATE = "postprocess:" + POSTPROCESS_PREFIX + '{"progress": %(progress)j, ' + _ITEM_FIELDS + "}"
FILE_TEMPLATE = "after_move:" + FILE_PREFIX + "%(filepath)j"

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


def video_selection(height: int, container: str) -> list[str]:
    """Streams at the chosen height or the best one below it; the smallest ones if all are taller."""
    selector = f"bv*[height<={height}]+ba/b[height<={height}]/wv*+ba/w"
    # For mp4, height comes before codec: H.264 and AAC win only among streams of the same height.
    sort = ["-S", "lang,height,vcodec:h264,acodec:aac"] if container == "mp4" else []
    return ["-f", selector, *sort, "--merge-output-format", container, "--remux-video", container]


def audio_selection(audio_format: str) -> list[str]:
    codec = _AUDIO_SOURCE_CODECS.get(audio_format)
    selector = f"ba[acodec^={codec}]/ba/b" if codec else "ba/b"
    return ["-f", selector, "-x", "--audio-format", audio_format, "--audio-quality", "0"]


def download_args(base: list[str], url: str, selection: list[str], *, temp_dir: Path,
                  output_dir: Path) -> list[str]:
    return [
        *base, "--no-playlist", "--flat-playlist", *selection,
        "--embed-metadata", "--no-overwrites",
        "-P", f"temp:{temp_dir}", "-P", f"home:{output_dir}", "-o", OUTPUT_TEMPLATE,
        # --print implies --quiet, which would send the postprocess lines to stderr.
        "--no-quiet", "--newline",
        "--progress-template", DOWNLOAD_TEMPLATE,
        "--progress-template", POSTPROCESS_TEMPLATE,
        "--print", FILE_TEMPLATE,
        "--", url,
    ]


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
    first = entries[0] if entries else {}
    return {
        "url": media.url,
        "site": media.site,
        "id": _text(info.get("id"), 64),
        "title": _text(info.get("title")) or _text(info.get("id"), 64) or media.url[:300],
        "uploader": _text(info.get("uploader") or info.get("channel")),
        "duration": _whole(first.get("duration")) if len(entries) == 1 else None,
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
        heights[height] = _Height(fps=_highest((_whole(f.get("fps")), previous.fps)),
                                  size=_estimate_size(f, best_audio),
                                  width=_highest((_whole(f.get("width")), previous.width)))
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
    return _whole(f.get("filesize") or f.get("filesize_approx"))


def _whole(value: object) -> int | None:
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


# ---- Progress --------------------------------------------------------------------------------

@dataclass(frozen=True)
class Progress:
    """Job fields carried by one yt-dlp progress line."""
    stage: str  # "download" | "postprocess"
    detail: str | None
    progress: float | None
    speed: int | None
    eta: int | None


# yt-dlp postprocessors worth naming; the others (metadata, moving the file...) take a moment.
_POSTPROCESS_DETAILS = {"Merger": "merge", "ExtractAudio": "extract"}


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
    return Progress("download", detail, _fraction(progress), _whole(progress.get("speed")),
                    _whole(progress.get("eta")))


def _postprocess_progress(record: dict) -> Progress | None:
    progress = record.get("progress")
    if not isinstance(progress, dict) or progress.get("status") != "started":
        return None
    detail = _item_detail(record) or _POSTPROCESS_DETAILS.get(progress.get("postprocessor"))
    return Progress("postprocess", detail, None, None, None)


def _item_detail(record: dict) -> str | None:
    """ "2/3" while downloading the items of a multi-item post. """
    index, count = _whole(record.get("index")), _whole(record.get("count"))
    return f"{index}/{count}" if index and count and count > 1 else None


def _fraction(progress: dict) -> float | None:
    done = _whole(progress.get("downloaded_bytes"))
    total = _whole(progress.get("total_bytes")) or _whole(progress.get("total_bytes_estimate"))
    if done is None or not total:  # fragmented downloads may only count fragments
        done, total = _whole(progress.get("fragment_index")), _whole(progress.get("fragment_count"))
    return min(done / total, 1.0) if done is not None and total else None


# ---- Errors ----------------------------------------------------------------------------------

# yt-dlp "ERROR:" lines -> (code, message). The first matching rule wins; a None code keeps the
# caller's PROBE_FAILED or DOWNLOAD_FAILED. Order matters: "Private video. Sign in if..." must
# stay unavailable, "Requested format is not available" is not a removed video.
_ERROR_RULES = tuple((re.compile(pattern, re.IGNORECASE), code, message) for pattern, code, message in (
    (r"not a bot", LOGIN_REQUIRED, "YouTube chiede di confermare che non sei un bot: riprova più tardi."),
    (r"confirm your age|age-restricted", LOGIN_REQUIRED, "Video con limite d'età: YouTube richiede l'accesso."),
    (r"\[instagram\S*\].*(?:log(?:ged)?[ -]?in|cookies|registered users)", LOGIN_REQUIRED,
     "Instagram richiede l'accesso: entra in Instagram nel browser e consenti l'uso dei cookie."),
    (r"private video|video is private", UNAVAILABLE, "Video privato."),
    (r"members-only", UNAVAILABLE, "Video riservato ai membri del canale."),
    (r"available in your country|geo restriction", UNAVAILABLE, "Contenuto non disponibile nel tuo paese."),
    (r"live event will begin|premieres in", UNAVAILABLE, "La diretta non è ancora iniziata."),
    (r"drm protected", UNAVAILABLE, "Contenuto protetto da DRM."),
    (r"no video in this post|no video formats found", UNAVAILABLE, "Qui non c'è nessun video da scaricare."),
    (r"requested format is not available", None, "Nessun formato scaricabile: aggiorna yt-dlp e riprova."),
    (r"try again later|http error 429", None, "Troppe richieste: riprova più tardi."),
    (r"video unavailable|is not available|has been removed|has been terminated", UNAVAILABLE,
     "Contenuto rimosso o non disponibile."),
    (r"unsupported url", UNSUPPORTED_URL, SINGLE_MEDIA_MESSAGE),
    (r"http error 403", DOWNLOAD_FAILED, "Il server ha rifiutato il download: aggiorna yt-dlp e riprova."),
    (r"no space left on device", NO_SPACE, "Spazio su disco esaurito."),
    (r"unable to download (?:webpage|api)|urlopen error|transporterror|timed out|name resolution"
     r"|network is unreachable|connection (?:refused|reset)", None,
     "Connessione non riuscita: controlla la rete e riprova."),
))
_FALLBACK_MESSAGES = {PROBE_FAILED: "Analisi non riuscita.", DOWNLOAD_FAILED: "Download non riuscito."}


def error_lines(stderr: str) -> str:
    return "\n".join(line for line in stderr.splitlines() if line.startswith("ERROR:"))


def classify_error(stderr: str, code: str) -> HostError:
    """The HostError for a failed run; `code` (PROBE_FAILED or DOWNLOAD_FAILED) unless a rule is more precise."""
    errors = error_lines(stderr)
    for pattern, rule_code, message in _ERROR_RULES:
        if pattern.search(errors):
            return HostError(rule_code or code, message)
    return HostError(code, _FALLBACK_MESSAGES[code])
