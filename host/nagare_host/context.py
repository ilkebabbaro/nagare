"""The context every handler receives."""

from dataclasses import dataclass

from .config import Config
from .jobs import JobManager
from .tools import Tools


@dataclass(frozen=True)
class Context:
    config: Config
    tools: Tools
    jobs: JobManager
