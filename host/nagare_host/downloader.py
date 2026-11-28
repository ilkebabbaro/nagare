"""media.probe, media.download and tools.update: yt-dlp run as a child process."""

import contextlib
import dataclasses
import logging
import shutil
from pathlib import Path

from . import formats, proc, progress, ytdlp_errors
from .context import Context
from .cookies import Cookie, cookie_file, parse_cookies
from .errors import DOWNLOAD_FAILED, PROBE_FAILED, UNSUPPORTED, UNSUPPORTED_URL, HostError
from .jobs import Job
from .publish import publish, send_to_poundsad
from .tools import is_private, read_version
from .validation import MediaUrl, Section, get_bool, get_enum, get_int, get_sections, get_str, validate_media_url

log = logging.getLogger(__name__)

UPDATE_TIMEOUT = 120  # seconds: yt-dlp -U downloads a whole release


def handle_probe(ctx: Context, payload: dict) -> dict:
    media = _single_media(payload)
    cookies = _cookies(payload, media)
    ctx.config.ensure_dirs()
    with _cookie_path(ctx, cookies) as cookie_path:
        captured = proc.run_capture(formats.probe_args(_base_args(ctx, cookie_path), media.url),
                                    timeout=ctx.config.limits.probe_timeout_seconds)
    info = formats.json_object(captured.stdout)
    # A multi-item post prints its videos even when some items (photos) failed.
    summary = formats.summarize(info, media) if info else None
    if summary is None or not (summary["video"] or summary["audio"]):
        log.warning("yt-dlp probe failed (exit status %s): %s", captured.returncode,
                    ytdlp_errors.error_lines(captured.stderr) or "nothing to download")
        raise ytdlp_errors.classify_error(captured.stderr, PROBE_FAILED)
    return summary


def handle_download(ctx: Context, payload: dict) -> dict:
    media = _single_media(payload)
    sections = get_sections(payload, "sections")
    if get_enum(payload, "mode", ("video", "audio")) == "video":
        height = get_int(payload, "height", min_value=formats.MIN_HEIGHT, max_value=formats.MAX_HEIGHT)
        container = get_enum(payload, "container", formats.VIDEO_CONTAINERS, required=False, default="mp4")
        selection = formats.video_selection(height, container, clips=bool(sections))
    else:
        audio_format = get_enum(payload, "audioFormat", formats.AUDIO_FORMATS, required=False, default="mp3")
        selection = formats.audio_selection(audio_format, clips=bool(sections))
    title = get_str(payload, "title", max_len=300, required=False)
    request = _Request(media.url, selection, sections, _cookies(payload, media),
                       poundsad=get_bool(payload, "poundsad"), title=title)
    ctx.tools.require("ytdlp")  # TOOL_MISSING now, rather than after waiting in the queue
    ctx.tools.require("ffmpeg")
    job = ctx.jobs.create("download", title or media.url)
    ctx.jobs.submit(job, lambda job: _download(ctx, job, request), pool="download")
    return {"jobId": job.id}


def handle_tools_update(ctx: Context, payload: dict) -> dict:
    ytdlp = ctx.tools.require("ytdlp")
    if not is_private(ytdlp, ctx.config):
        raise HostError(UNSUPPORTED, "Questo yt-dlp è del sistema: aggiornalo con il gestore dei pacchetti.")
    updated = proc.run_capture([ytdlp.path, "--ignore-config", "-U"], timeout=UPDATE_TIMEOUT)
    version = read_version(ytdlp.path) if updated.returncode == 0 else None
    if version is None:
        log.warning("yt-dlp -U failed (exit status %s): %s", updated.returncode,
                    ytdlp_errors.error_lines(updated.stderr))
        raise HostError(DOWNLOAD_FAILED, "Aggiornamento di yt-dlp non riuscito: riprova più tardi.")
    # Tools are discovered once at startup: the new version is known only from here.
    return {"version": version}


@dataclasses.dataclass(frozen=True)
class _Request:
    url: str
    selection: list[str]
    sections: list[Section]  # [] for the whole video
    cookies: list[Cookie]
    poundsad: bool
    title: str | None  # as the user saw it; None when the job shows the URL instead


def _download(ctx: Context, job: Job, request: _Request) -> None:
    ctx.config.ensure_dirs()
    job_dir = ctx.config.work_dir / job.id  # yt-dlp's only folder, deleted whatever happens
    job_dir.mkdir(mode=0o700)
    job.add_cleanup(lambda: shutil.rmtree(job_dir, ignore_errors=True))
    names: list[tuple[str, str]] = []  # (name in job_dir, published name), in the order they came out
    clips = progress.SectionProgress(request.sections) if request.sections else None

    def on_line(line: str) -> None:
        if (final := progress.parse_final_file(line)) is not None:
            name = Path(final.path).name  # only the name: the file must be in job_dir
            section = clips.find(final.start) if clips else None
            names.append((name, formats.clip_name(name, section) if section else name))
        elif (update := clips.feed(line) if clips else progress.parse_progress(line)) is not None:
            job.update(**dataclasses.asdict(update))

    with _cookie_path(ctx, request.cookies) as cookie_path:
        args = formats.download_args(_base_args(ctx, cookie_path), request.url, request.selection,
                                     job_dir=job_dir, sections=request.sections)
        result = proc.run_streaming(job, args, on_line)
    job.raise_if_cancelled()
    if not names:
        if result.returncode == formats.REJECTED_EXIT_STATUS:  # stopped by LIVE_FILTER
            raise HostError(UNSUPPORTED_URL, formats.LIVE_MESSAGE)
        log.warning("yt-dlp download failed (exit status %s): %s", result.returncode,
                    ytdlp_errors.error_lines(result.stderr_tail) or "no file")
        raise ytdlp_errors.classify_error(result.stderr_tail, DOWNLOAD_FAILED)
    if result.returncode != 0:  # e.g. the photos of a mixed post: the videos did arrive
        log.warning("yt-dlp finished with errors: %s", ytdlp_errors.error_lines(result.stderr_tail))
    published = [publish(job_dir / name, ctx.config.output_dir, final) for name, final in names]
    job.data["path"] = str(published[0])  # a multi-item post shows its first file
    job.update(progress=1.0, file=published[0].name, files=[path.name for path in published])
    # From here the job ends done, even if canceled: its files exist.
    if request.poundsad:
        send_to_poundsad(ctx, job, published, request.title)


def _single_media(payload: dict) -> MediaUrl:
    media = validate_media_url(payload.get("url"))
    if not formats.is_single_media(media):
        raise HostError(UNSUPPORTED_URL, formats.SINGLE_MEDIA_MESSAGE)
    return media


def _cookies(payload: dict, media: MediaUrl) -> list[Cookie]:
    # The extension sends cookies only with Instagram URLs; they never reach YouTube.
    return parse_cookies(payload) if media.site == "instagram" else []


def _cookie_path(ctx: Context, cookies: list[Cookie]) -> contextlib.AbstractContextManager[Path | None]:
    return cookie_file(cookies, ctx.config.work_dir) if cookies else contextlib.nullcontext()


def _base_args(ctx: Context, cookie_path: Path | None) -> list[str]:
    return formats.base_args(ctx.tools.require("ytdlp").path, ctx.tools.require("ffmpeg").path,
                             ctx.tools.js_runtime, cookie_path)
