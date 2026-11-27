"""Start-up: logging, the protocol channel, configuration and tools, then the request loop."""

import logging
import os
import signal
import sys
from typing import BinaryIO

from . import __version__
from .config import load_config, sweep_work_dir
from .context import Context
from .handlers import HANDLERS
from .jobs import JobManager
from .server import Server
from .tools import discover_tools

log = logging.getLogger(__name__)


def main() -> int:
    _keep_logs_off_the_channel()
    _configure_logging()
    reader, writer = _take_protocol_channel()
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, _exit_on_signal)
    config = load_config()
    try:
        config.ensure_dirs()
        sweep_work_dir(config.work_dir)
    except OSError as error:
        log.warning("cannot prepare the folders: %s", error)
    server = Server(HANDLERS, reader, writer, config.limits)
    jobs = JobManager(server.send_job_event, config.limits)
    context = Context(config=config, tools=discover_tools(config), jobs=jobs)
    log.info("Nagare host %s ready, saving to %s", __version__, config.output_dir)
    return server.serve(context)


def _keep_logs_off_the_channel() -> None:
    """Silences stderr when it is the protocol channel, e.g. a socket unit without StandardError=journal."""
    try:
        shared = os.path.sameopenfile(1, 2) and not os.isatty(2)
    except OSError:  # no stderr at all
        shared = True
    if shared:
        _point_to_devnull(2)


def _configure_logging() -> None:
    level = logging.getLevelNamesMapping().get(os.environ.get("NAGARE_LOG", "").upper(), logging.INFO)
    logging.basicConfig(level=level, stream=sys.stderr, datefmt="%H:%M:%S",
                        format="%(asctime)s %(levelname)s %(module)s: %(message)s")


def _take_protocol_channel() -> tuple[BinaryIO, BinaryIO]:
    """Moves the channel off fds 0 and 1, so neither a stray print nor a child can ever touch it."""
    reader = os.fdopen(os.dup(0), "rb")  # dup() makes descriptors that children do not inherit
    writer = os.fdopen(os.dup(1), "wb")
    _point_to_devnull(0)
    os.dup2(2, 1)  # anything printed by mistake ends up in the log
    return reader, writer


def _point_to_devnull(fd: int) -> None:
    devnull = os.open(os.devnull, os.O_RDWR)
    if devnull != fd:  # os.open reuses fd itself when it was closed
        os.dup2(devnull, fd)
        os.close(devnull)


def _exit_on_signal(signum: int, frame: object) -> None:
    """Turns SIGTERM and SIGINT into a normal exit, so the jobs are canceled and cleaned up."""
    for other in (signal.SIGTERM, signal.SIGINT):
        signal.signal(other, signal.SIG_IGN)  # a second signal must not cut the shutdown short
    raise SystemExit(0)
