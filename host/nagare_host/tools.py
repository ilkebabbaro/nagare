"""Discovery of the external programs: yt-dlp, ffmpeg, ffprobe and a JavaScript runtime for yt-dlp."""

import logging
import os
import re
import shutil
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from . import proc
from .config import JS_RUNTIMES, Config
from .errors import TOOL_MISSING, HostError

log = logging.getLogger(__name__)

_EXECUTABLES = {"ytdlp": "yt-dlp", "ffmpeg": "ffmpeg", "ffprobe": "ffprobe",
                "deno": "deno", "node": "node", "quickjs": "qjs", "bun": "bun"}
_MISSING_HINTS = {
    "ytdlp": "yt-dlp non è installato. Esegui di nuovo l'installer di Nagare, poi riavvia Opera.",
    "ffmpeg": "ffmpeg non è installato. Installalo dal gestore di pacchetti, poi riavvia Opera.",
    "ffprobe": "ffprobe non è installato: arriva insieme a ffmpeg. Installa ffmpeg, poi riavvia Opera.",
}
_VERSION_TIMEOUT = 4.0  # seconds; both reads must fit in the extension's 10 s wait for host.hello


@dataclass(frozen=True)
class Tool:
    path: str
    version: str | None


@dataclass(frozen=True)
class JsRuntime:
    name: str  # "deno" | "node" | "quickjs" | "bun"
    path: str


@dataclass(frozen=True)
class Tools:
    ytdlp: Tool | None
    ffmpeg: Tool | None
    ffprobe: Tool | None
    js_runtime: JsRuntime | None

    def require(self, name: str) -> Tool:
        """The tool called name ("ytdlp", "ffmpeg", "ffprobe"), or HostError(TOOL_MISSING) saying what to do."""
        hint = _MISSING_HINTS[name]
        tool = getattr(self, name)
        if tool is None:
            raise HostError(TOOL_MISSING, hint)
        return tool


def discover_tools(config: Config, env: Mapping[str, str] = os.environ) -> Tools:
    """Finds the programs once per host process: host.json first, then data_dir/bin, PATH, usual places."""
    search_path = _search_path(env, config.data_dir / "bin")
    ytdlp = _locate("ytdlp", config, search_path)
    ffmpeg = _locate("ffmpeg", config, search_path)
    ffprobe = _locate("ffprobe", config, search_path)
    tools = Tools(
        ytdlp=Tool(ytdlp, _version_line([ytdlp, "--version"])) if ytdlp else None,
        ffmpeg=Tool(ffmpeg, _ffmpeg_version(ffmpeg)) if ffmpeg else None,
        ffprobe=Tool(ffprobe, None) if ffprobe else None,
        js_runtime=_find_js_runtime(config, search_path),
    )
    log.info("found yt-dlp=%s ffmpeg=%s ffprobe=%s js=%s", ytdlp, ffmpeg, ffprobe, tools.js_runtime)
    return tools


def is_private(tool: Tool | None, config: Config) -> bool:
    """True for a copy installed by Nagare in data_dir/bin, which Nagare may therefore replace."""
    if tool is None:
        return False
    return Path(tool.path).resolve().parent == (config.data_dir / "bin").resolve()


def find_program(name: str, env: Mapping[str, str] = os.environ) -> str | None:
    """A system program such as gdbus, looked up like the tools."""
    return shutil.which(name, path=_search_path(env))


def _search_path(env: Mapping[str, str], *first: Path) -> str:
    home = Path(env.get("HOME") or Path.home())
    dirs = [*first, *env.get("PATH", "").split(os.pathsep), *_usual_dirs(home)]
    # Relative entries would resolve against the working directory: never run programs from there.
    return os.pathsep.join(str(path) for path in dirs if os.path.isabs(path))


def _usual_dirs(home: Path) -> list[Path]:
    """Where users and package managers put programs; under systemd --user PATH is minimal."""
    return [home / ".local/bin", Path("/home/linuxbrew/.linuxbrew/bin"), home / ".deno/bin",
            Path("/usr/local/bin"), Path("/usr/bin")]


def _locate(name: str, config: Config, search_path: str) -> str | None:
    return config.tool_paths.get(name) or shutil.which(_EXECUTABLES[name], path=search_path)


def _find_js_runtime(config: Config, search_path: str) -> JsRuntime | None:
    # A runtime chosen in host.json wins over a discovered one of higher priority.
    for name in JS_RUNTIMES:
        if name in config.tool_paths:
            return JsRuntime(name, config.tool_paths[name])
    for name in JS_RUNTIMES:
        path = shutil.which(_EXECUTABLES[name], path=search_path)
        if path:
            return JsRuntime(name, path)
    return None


def _ffmpeg_version(path: str) -> str | None:
    # "ffmpeg version 9.0.2 Copyright (c) 2000-2026 the FFmpeg developers" -> "9.0.2"
    match = re.match(r"ffmpeg version (\S+)", _version_line([path, "-version"]) or "")
    return match.group(1) if match else None


def _version_line(args: list[str]) -> str | None:
    """The first line a program prints for its version, or None when it cannot tell."""
    try:
        captured = proc.run_capture(args, timeout=_VERSION_TIMEOUT, max_stdout=64 * 1024)
    except (OSError, HostError) as error:
        log.warning("cannot read the version of %s: %s", args[0], error)
        return None
    lines = captured.stdout.decode("utf-8", "replace").splitlines()
    if captured.returncode != 0 or not lines or not lines[0].strip():
        log.warning("%s gave no version (exit status %s)", " ".join(args), captured.returncode)
        return None
    return lines[0].strip()[:64]
