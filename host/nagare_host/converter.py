"""convert.begin, convert.chunk, convert.commit: a file arrives in chunks, then ffmpeg converts it."""

import functools
import itertools
import json
import logging
import math
import os
import shutil
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from . import presets, proc
from .config import Config
from .context import Context
from .errors import CONVERT_FAILED, NO_SPACE, TOO_LARGE, UPLOAD_INVALID, HostError
from .jobs import Job
from .uploads import Upload, base64_length
from .validation import get_enum, get_int, get_str, safe_filename

log = logging.getLogger(__name__)

# Free space kept on top of the upload and of its converted copy.
SPACE_MARGIN = 256 * 1024**2
# ffmpeg and ffprobe read only the uploaded file, through common media demuxers: playlist-like
# ones (concat, hls, image2...) could make a crafted file read other local files.
INPUT_FORMATS = ("mov,matroska,avi,asf,flv,mpeg,mpegts,mp3,ogg,flac,wav,w64,aiff,caf,aac,ac3,eac3,"
                 "dts,truehd,amr,ape,wv,tta,dsf,dv,mxf,rm,gif")
_INPUT_GUARD = ("-protocol_whitelist", "file", "-format_whitelist", INPUT_FORMATS)
_UNREADABLE_MESSAGE = "File non riconosciuto: forse è danneggiato o in un formato non supportato."


def handle_begin(ctx: Context, payload: dict) -> dict:
    name = safe_filename(get_str(payload, "name", max_len=1024))
    size = get_int(payload, "size", min_value=1, max_value=2**63 - 1)
    target = get_enum(payload, "target", presets.TARGETS)
    quality = get_enum(payload, "quality", presets.QUALITIES, required=False, default="high")
    limits = ctx.config.limits
    if size > limits.max_upload_bytes:
        raise HostError(TOO_LARGE, f"Il file supera il limite di {limits.max_upload_bytes // 1024**3} GiB.")
    ctx.tools.require("ffmpeg")  # now, rather than after a long upload
    ctx.tools.require("ffprobe")
    ctx.config.ensure_dirs()
    _check_free_space(ctx.config, size)
    upload = Upload(ctx.config.work_dir, size, limits.chunk_bytes)
    try:
        job = ctx.jobs.create("convert", name, status="running")
    except BaseException:
        upload.discard()
        raise
    job.add_cleanup(upload.discard)
    job.data.update(upload=upload, name=name, target=target, quality=quality)
    job.update(stage="upload", progress=0.0)
    idle = limits.upload_idle_seconds
    upload.watch(idle, lambda: ctx.jobs.fail(
        job, HostError(UPLOAD_INVALID, f"Caricamento interrotto: nessun dato per {idle} secondi.")))
    return {"jobId": job.id, "chunkSize": limits.chunk_bytes}


def handle_chunk(ctx: Context, payload: dict) -> dict:
    job, upload = _upload_job(ctx, payload)
    offset = get_int(payload, "offset", min_value=0, max_value=upload.size)
    data = get_str(payload, "data", max_len=base64_length(ctx.config.limits.chunk_bytes))
    try:
        received = upload.write(offset, data)
    except HostError as error:
        _end_upload(ctx, job, upload, error)
        raise
    job.update(progress=received / upload.size)
    return {"received": received}


def handle_commit(ctx: Context, payload: dict) -> dict:
    job, upload = _upload_job(ctx, payload)
    try:
        upload.finish()
    except HostError as error:
        _end_upload(ctx, job, upload, error)
        raise
    job.update(stage="convert", progress=None)
    ctx.jobs.submit(job, functools.partial(_convert, ctx), pool="convert")
    return {}


def _upload_job(ctx: Context, payload: dict) -> tuple[Job, Upload]:
    job = ctx.jobs.get(get_str(payload, "jobId", max_len=64))
    upload = job.data.get("upload")
    if job.kind != "convert" or upload is None:
        raise HostError(UPLOAD_INVALID, "Questa attività non riceve file.")
    return job, upload


def _end_upload(ctx: Context, job: Job, upload: Upload, error: HostError) -> None:
    """A refused chunk or commit ends an upload in progress: the client cannot resume it.

    Once the upload is over (committed, canceled, expired), a stray request is only refused:
    it must not touch the job, which may be converting.
    """
    if upload.receiving:
        ctx.jobs.fail(job, error)


def _check_free_space(config: Config, size: int) -> None:
    """Room for the upload in work_dir, and for a converted copy of about the same size in output_dir."""
    work, output = config.work_dir, config.output_dir
    if work.stat().st_dev == output.stat().st_dev:
        needs = [(work, 2 * size)]
    else:
        needs = [(work, size), (output, size)]
    for directory, needed in needs:
        if shutil.disk_usage(directory).free < needed + SPACE_MARGIN:
            raise HostError(NO_SPACE, "Spazio su disco insufficiente per questo file.")


# ---- Conversion ------------------------------------------------------------------------------

@dataclass(frozen=True)
class MediaFacts:
    duration: float | None  # seconds
    has_video: bool  # cover art does not count
    has_audio: bool


def _convert(ctx: Context, job: Job) -> None:
    upload: Upload = job.data["upload"]
    target = job.data["target"]
    ffmpeg = ctx.tools.require("ffmpeg").path
    facts = _probe(ctx, upload.path)
    if presets.is_video(target) and not facts.has_video:
        raise HostError(CONVERT_FAILED, "Il file non contiene video: scegli un formato audio.")
    if not presets.is_video(target) and not facts.has_audio:
        raise HostError(CONVERT_FAILED, "Il file non contiene audio da convertire.")
    output_args = presets.output_args(target, job.data["quality"], _encoders(ffmpeg))

    ctx.config.ensure_dirs()
    partial = ctx.config.output_dir / f".{job.id}.part"  # hidden until it is complete
    job.add_cleanup(lambda: partial.unlink(missing_ok=True))
    reader = _ProgressReader(job, facts.duration)
    result = proc.run_streaming(job, [
        ffmpeg, "-hide_banner", "-nostdin", "-loglevel", "error", "-nostats", "-progress", "pipe:1",
        *_INPUT_GUARD, "-i", str(upload.path), *output_args, "-n", str(partial),
    ], reader.on_line)
    job.raise_if_cancelled()
    if result.returncode != 0:
        log.warning("ffmpeg failed for job %s: %s", job.id, result.stderr_tail)
        if "No space left on device" in result.stderr_tail:
            raise HostError(NO_SPACE, "Spazio su disco esaurito.")
        raise HostError(CONVERT_FAILED, "Conversione non riuscita: il file potrebbe essere danneggiato.")

    final = publish(partial, ctx.config.output_dir, Path(job.data["name"]).stem, target)
    job.data["path"] = str(final)
    job.update(progress=1.0, file=final.name)


def _probe(ctx: Context, path: Path) -> MediaFacts:
    ffprobe = ctx.tools.require("ffprobe").path
    captured = proc.run_capture([
        ffprobe, "-v", "error", *_INPUT_GUARD,
        "-show_entries", "format=duration:stream=codec_type:stream_disposition=attached_pic",
        "-of", "json", str(path),
    ], timeout=ctx.config.limits.probe_timeout_seconds, max_stdout=1024**2)
    facts = parse_ffprobe(captured.stdout) if captured.returncode == 0 else None
    if facts is None or not (facts.has_video or facts.has_audio):
        raise HostError(CONVERT_FAILED, _UNREADABLE_MESSAGE)
    return facts


def parse_ffprobe(stdout: bytes) -> MediaFacts | None:
    try:
        report = json.loads(stdout)
    except ValueError:
        return None
    if not isinstance(report, dict):
        return None
    streams = [stream for stream in report.get("streams") or () if isinstance(stream, dict)]
    format_info = report.get("format") if isinstance(report.get("format"), dict) else {}
    duration = _number(format_info.get("duration"))
    return MediaFacts(
        duration=duration if duration and duration > 0 else None,
        has_video=any(stream.get("codec_type") == "video"
                      and not (stream.get("disposition") or {}).get("attached_pic") for stream in streams),
        has_audio=any(stream.get("codec_type") == "audio" for stream in streams),
    )


@functools.cache
def _encoders(ffmpeg: str) -> frozenset[str]:
    """The encoders of this ffmpeg build, read once per host process (a failure is retried)."""
    captured = proc.run_capture([ffmpeg, "-hide_banner", "-encoders"], timeout=30, max_stdout=1024**2)
    if captured.returncode != 0:
        raise HostError(CONVERT_FAILED, "ffmpeg non risponde: impossibile preparare la conversione.")
    return presets.parse_encoders(captured.stdout.decode("utf-8", "replace"))


class _ProgressReader:
    """Collects the key=value lines of `ffmpeg -progress`; each block ends with a "progress=" line."""

    def __init__(self, job: Job, duration: float | None):
        self._job = job
        self._duration = duration
        self._values: dict[str, str] = {}

    def on_line(self, line: str) -> None:
        key, _, value = line.partition("=")
        if key.strip() == "progress":
            progress, eta = ffmpeg_progress(self._values, self._duration)
            self._job.update(progress=progress, eta=eta)
        else:
            self._values[key.strip()] = value.strip()


def ffmpeg_progress(values: Mapping[str, str], duration: float | None) -> tuple[float | None, int | None]:
    """Fraction done and seconds left; speed is how many media seconds ffmpeg handles per second."""
    done = _number(values.get("out_time_us"))
    if not duration or done is None:
        return None, None
    done = max(done / 1_000_000, 0.0)
    speed = _number(values.get("speed", "").removesuffix("x"))
    eta = round(max(duration - done, 0.0) / speed) if speed and speed > 0 else None
    return min(done / duration, 1.0), eta


def _number(value: object) -> float | None:
    try:
        number = float(value)  # ffmpeg writes "N/A" while it does not know
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def publish(partial: Path, directory: Path, stem: str, ext: str) -> Path:
    """Names the finished file "<stem>.<ext>", or "<stem> (1).<ext>"... never replacing a file."""
    for index in itertools.count():
        final = directory / (f"{stem}.{ext}" if index == 0 else f"{stem} ({index}).{ext}")
        try:
            # O_EXCL claims the name atomically; the rename then replaces only this empty claim.
            # Unlike os.link, it also works where hard links do not (FAT and exFAT drives).
            os.close(os.open(final, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644))
        except FileExistsError:
            continue
        try:
            os.replace(partial, final)
        except OSError:
            final.unlink(missing_ok=True)
            raise
        return final
