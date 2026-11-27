"""The host's own requests: host.hello, job.cancel and folder.open."""

from pathlib import Path

from . import PROTOCOL_VERSION, __version__, desktop
from .context import Context
from .tools import is_private
from .validation import get_file_name, get_str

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
    """Shows the named file selected in the file manager; otherwise opens the output folder."""
    name = get_file_name(payload, "file", required=False)
    file = _output_file(ctx.config.output_dir, name) if name else None
    if file:
        desktop.reveal(file)
    else:
        ctx.config.ensure_dirs()
        desktop.open_folder(ctx.config.output_dir)
    return {}


def _output_file(output_dir: Path, name: str) -> Path | None:
    """output_dir/name if it exists and stays inside output_dir: a symbolic link may point anywhere."""
    path = output_dir / name
    if path.resolve().is_relative_to(output_dir.resolve()) and path.exists():
        return path
    return None
