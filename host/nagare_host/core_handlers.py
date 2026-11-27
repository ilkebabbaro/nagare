"""The host's own requests: host.hello, job.cancel and folder.open."""

from pathlib import Path

from . import PROTOCOL_VERSION, __version__, desktop
from .context import Context
from .errors import HostError
from .tools import is_private
from .validation import get_str

_MAX_JOB_ID = 64


def handle_hello(ctx: Context, payload: dict) -> dict:
    tools = ctx.tools
    return {
        "version": __version__,
        "protocol": PROTOCOL_VERSION,
        "outputDir": str(ctx.config.output_dir),
        "tools": {
            "ytdlp": {"available": tools.ytdlp is not None,
                      "version": tools.ytdlp.version if tools.ytdlp else None,
                      "updatable": is_private(tools.ytdlp, ctx.config)},
            "ffmpeg": {"available": tools.ffmpeg is not None,
                       "version": tools.ffmpeg.version if tools.ffmpeg else None},
            "ffprobe": {"available": tools.ffprobe is not None},
            "jsRuntime": {"available": tools.js_runtime is not None,
                          "name": tools.js_runtime.name if tools.js_runtime else None},
        },
    }


def handle_cancel(ctx: Context, payload: dict) -> dict:
    ctx.jobs.cancel(get_str(payload, "jobId", max_len=_MAX_JOB_ID))
    return {}


def handle_folder_open(ctx: Context, payload: dict) -> dict:
    """Shows the job's file selected in the file manager; otherwise opens the output folder."""
    job_id = get_str(payload, "jobId", max_len=_MAX_JOB_ID, required=False)
    file = _job_file(ctx, job_id) if job_id else None
    if file:
        desktop.reveal(file)
    else:
        ctx.config.ensure_dirs()
        desktop.open_folder(ctx.config.output_dir)
    return {}


def _job_file(ctx: Context, job_id: str) -> Path | None:
    """The job's final file, only if it still exists inside the output folder."""
    try:
        path = ctx.jobs.get(job_id).data.get("path")
    except HostError:
        return None  # e.g. a job of an earlier connection, still listed by the extension
    if not isinstance(path, (str, Path)):
        return None
    resolved = Path(path).resolve()
    if resolved.is_relative_to(ctx.config.output_dir.resolve()) and resolved.exists():
        return resolved
    return None
