"""Configuration: XDG folders, limits and the optional host.json."""

import json
import logging
import os
import re
import shutil
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

# JavaScript runtimes for yt-dlp, in order of preference: only those yt-dlp runs sandboxed
# (deno's own sandbox, node with --permission). With bun or quickjs, YouTube's player code
# would run with the user's full rights.
JS_RUNTIMES = ("deno", "node")
_TOOL_KEYS = ("ytdlp", "ffmpeg", "ffprobe")
# Work entries untouched for this long were left by a host that got killed.
STALE_WORK_SECONDS = 24 * 3600

# A user-dirs.dirs line, e.g.  XDG_DOWNLOAD_DIR="$HOME/Scaricati"
_DOWNLOAD_DIR_LINE = re.compile(r'\s*XDG_DOWNLOAD_DIR\s*=\s*"(.*)"\s*')


@dataclass(frozen=True)
class Limits:
    max_upload_bytes: int = 8 * 1024**3
    chunk_bytes: int = 1024 * 1024  # raw bytes per chunk, before base64
    max_incoming_frame: int = 64 * 1024**2
    max_outgoing_frame: int = 1024**2 - 4096  # Chromium refuses host messages of 1 MiB
    download_workers: int = 3
    convert_workers: int = 1
    upload_idle_seconds: int = 120
    probe_timeout_seconds: int = 120


@dataclass(frozen=True)
class Config:
    output_dir: Path
    work_dir: Path
    data_dir: Path
    tool_paths: Mapping[str, str]  # from host.json: "ytdlp", "ffmpeg", "ffprobe" or a JS runtime name
    limits: Limits

    def ensure_dirs(self) -> None:
        """Creates the output folder and the private work folder; cheap enough to call before each job."""
        self.output_dir.mkdir(mode=0o755, parents=True, exist_ok=True)
        self.work_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        # mkdir leaves an existing folder as it is, but temporary files (cookies too) must stay private.
        if self.work_dir.stat().st_mode & 0o077:
            self.work_dir.chmod(0o700)


def sweep_work_dir(work_dir: Path, *, max_age: float = STALE_WORK_SECONDS) -> int:
    """Deletes what killed hosts left in the work folder; returns how many entries went.

    Several hosts may run at once (one per Flatpak connection), so only entries untouched for
    max_age seconds go, and symbolic links are removed, never followed.
    """
    if work_dir.is_symlink():
        log.warning("the work folder is a symbolic link: not swept")
        return 0
    cutoff = time.time() - max_age
    removed = failed = 0
    with os.scandir(work_dir) as entries:
        for entry in entries:
            try:
                if _last_change(entry) >= cutoff:
                    continue
                if entry.is_dir(follow_symlinks=False):
                    shutil.rmtree(entry.path)
                else:
                    os.unlink(entry.path)
                removed += 1
            except FileNotFoundError:
                continue  # another host removed it meanwhile
            except OSError:
                failed += 1
    # Counts only: entry names may tell which media the user handled.
    if removed:
        log.info("removed %d stale entries from the work folder", removed)
    if failed:
        log.warning("could not remove %d stale entries from the work folder", failed)
    return removed


def _last_change(entry: os.DirEntry) -> float:
    """The newest modification time in an entry, looking inside folders without following links."""
    newest = entry.stat(follow_symlinks=False).st_mtime
    if entry.is_dir(follow_symlinks=False):
        for root, dirs, files in os.walk(entry.path):  # os.walk does not follow links by default
            for name in dirs + files:
                newest = max(newest, os.lstat(os.path.join(root, name)).st_mtime)
    return newest


def load_config(env: Mapping[str, str] = os.environ) -> Config:
    """Reads the environment, user-dirs.dirs and host.json, without running any program."""
    home = Path(env.get("HOME") or Path.home())
    config_home = _base_dir(env, "XDG_CONFIG_HOME", home / ".config")
    settings = _read_settings(config_home / "nagare" / "host.json")
    return Config(
        output_dir=_output_dir(settings) or _download_dir(env, home, config_home) / "Nagare",
        work_dir=_base_dir(env, "XDG_CACHE_HOME", home / ".cache") / "nagare" / "work",
        data_dir=_base_dir(env, "XDG_DATA_HOME", home / ".local" / "share") / "nagare",
        tool_paths=_tool_paths(settings),
        limits=Limits(),
    )


def _base_dir(env: Mapping[str, str], name: str, default: Path) -> Path:
    # The XDG spec says relative values must be ignored.
    value = env.get(name, "")
    return Path(value) if os.path.isabs(value) else default


def _download_dir(env: Mapping[str, str], home: Path, config_home: Path) -> Path:
    value = env.get("XDG_DOWNLOAD_DIR", "")
    if os.path.isabs(value):
        return Path(value)
    return _user_dirs_download(config_home / "user-dirs.dirs", home) or home / "Downloads"


def _user_dirs_download(path: Path, home: Path) -> Path | None:
    """XDG_DOWNLOAD_DIR as written by xdg-user-dirs-update; like the shell, the last line wins."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return None
    found = None
    for line in lines:
        match = _DOWNLOAD_DIR_LINE.fullmatch(line)
        if not match:
            continue
        value = match.group(1)
        if value == "$HOME" or value.startswith("$HOME/"):
            value = str(home) + value[len("$HOME"):]
        value = re.sub(r"\\(.)", r"\1", value)  # the rest of the path is shell-escaped
        if os.path.isabs(value):
            found = Path(value)
    return found


def _read_settings(path: Path) -> dict:
    """The optional host.json; a file that cannot be used is logged and ignored."""
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:  # unreadable, not UTF-8 or not JSON
        log.warning("ignoring %s: %s", path, error)
        return {}
    if not isinstance(settings, dict):
        log.warning("ignoring %s: not a JSON object", path)
        return {}
    for key in settings.keys() - {"outputDir", "tools"}:
        log.warning("host.json: unknown key %r ignored", key)
    return settings


def _output_dir(settings: dict) -> Path | None:
    value = settings.get("outputDir")
    if value is None:
        return None
    if isinstance(value, str) and os.path.isabs(value):
        return Path(value)
    log.warning("host.json: outputDir must be an absolute path, ignored")
    return None


def _tool_paths(settings: dict) -> dict[str, str]:
    tools = settings.get("tools", {})
    if not isinstance(tools, dict):
        log.warning("host.json: tools must be an object, ignored")
        return {}
    paths = {}
    for key, value in tools.items():
        if key in _TOOL_KEYS:
            name, path = key, value
        elif key == "jsRuntime" and isinstance(value, dict) and value.get("name") in JS_RUNTIMES:
            name, path = value["name"], value.get("path")
        else:
            log.warning("host.json: tools.%s ignored", key)
            continue
        if _is_executable(path):
            paths[name] = path
        else:
            log.warning("host.json: tools.%s is not an absolute path to an executable, ignored", key)
    return paths


def _is_executable(path: object) -> bool:
    return (isinstance(path, str) and os.path.isabs(path)
            and os.path.isfile(path) and os.access(path, os.X_OK))
