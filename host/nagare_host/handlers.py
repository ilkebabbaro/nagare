"""The request types the host answers, each resolved to its handler at first use."""

import importlib
from collections.abc import Callable, Mapping
from types import MappingProxyType

from .context import Context

Handler = Callable[[Context, dict], dict]


def _lazy(module: str, function: str) -> Handler:
    """Imports the handler when first called, so a broken media module only breaks its own types."""

    def handler(ctx: Context, payload: dict) -> dict:
        return getattr(importlib.import_module(f".{module}", __package__), function)(ctx, payload)

    return handler


HANDLERS: Mapping[str, Handler] = MappingProxyType({
    "host.hello": _lazy("core_handlers", "handle_hello"),
    "job.cancel": _lazy("core_handlers", "handle_cancel"),
    "folder.open": _lazy("core_handlers", "handle_folder_open"),
    "media.probe": _lazy("downloader", "handle_probe"),
    "media.download": _lazy("downloader", "handle_download"),
    "tools.update": _lazy("downloader", "handle_tools_update"),
    "convert.begin": _lazy("converter", "handle_begin"),
    "convert.chunk": _lazy("converter", "handle_chunk"),
    "convert.commit": _lazy("converter", "handle_commit"),
    "poundsad.status": _lazy("poundsad", "handle_status"),
    "poundsad.send": _lazy("poundsad", "handle_send"),
})
