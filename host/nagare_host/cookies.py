"""Instagram cookies sent by the extension: validation, and a private Netscape cookie file for yt-dlp.

Cookie values are secrets: nothing here logs them or puts them in an error message.
"""

import os
import re
import shutil
import tempfile
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .errors import BAD_REQUEST, HostError
from .validation import get_bool, get_list, get_str

MAX_COOKIES = 200
# Session cookies come without an expiry: a near-future one makes them ordinary cookies, so they
# never depend on how a cookie jar treats session cookies ("discard" ones may be skipped).
SESSION_LIFETIME = 24 * 3600

_DOMAIN = re.compile(r"\.?(?:[a-z0-9-]+\.)*instagram\.com")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")  # tab and newline would break the file's columns and lines


@dataclass(frozen=True)
class Cookie:
    name: str
    value: str
    domain: str
    path: str
    secure: bool
    http_only: bool
    expires: int | None  # epoch seconds; None for a session cookie


def parse_cookies(payload: dict) -> list[Cookie]:
    """The optional `cookies` field of media.probe and media.download (docs/PROTOCOL.md)."""
    return [_parse_cookie(item) for item in get_list(payload, "cookies", max_items=MAX_COOKIES)]


def _parse_cookie(item: object) -> Cookie:
    if not isinstance(item, dict):
        raise _invalid()
    name = get_str(item, "name", max_len=256)
    value = get_str(item, "value", max_len=4096)
    domain = get_str(item, "domain", max_len=253).lower()
    path = get_str(item, "path", max_len=1024, required=False, default="/")
    if not name or _CONTROL.search(name + value + path) or not path.startswith("/"):
        raise _invalid()
    if not _DOMAIN.fullmatch(domain):
        raise _invalid()
    return Cookie(name, value, domain, path, secure=get_bool(item, "secure"),
                  http_only=get_bool(item, "httpOnly"), expires=_expires(item.get("expires")))


def _expires(value: object) -> int | None:
    if value is None:
        return None
    # Chromium reports expirationDate in seconds with a fraction: accept it, keep whole seconds.
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= 2**53:
        raise _invalid()
    return int(value)


def _invalid() -> HostError:
    return HostError(BAD_REQUEST, "Cookie di Instagram non validi.")


def to_netscape(cookies: Sequence[Cookie], *, now: float) -> str:
    """The cookies.txt format read by yt-dlp: one tab-separated line per cookie."""
    lines = ["# Netscape HTTP Cookie File"]
    for cookie in cookies:
        expires = cookie.expires if cookie.expires is not None else int(now) + SESSION_LIFETIME
        lines.append("\t".join((
            ("#HttpOnly_" if cookie.http_only else "") + cookie.domain,
            # A leading dot means "this domain and its subdomains"; the loader asserts the flag agrees.
            "TRUE" if cookie.domain.startswith(".") else "FALSE",
            cookie.path,
            "TRUE" if cookie.secure else "FALSE",
            str(expires),
            cookie.name,
            cookie.value,
        )))
    return "\n".join(lines) + "\n"


@contextmanager
def cookie_file(cookies: Sequence[Cookie], directory: Path) -> Iterator[Path]:
    """A cookie file readable only by this user, deleted as soon as the yt-dlp run is over."""
    private_dir = Path(tempfile.mkdtemp(prefix="cookies-", dir=directory))  # created with mode 0700
    try:
        path = private_dir / "cookies.txt"
        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
            file.write(to_netscape(cookies, now=time.time()))
        yield path
    finally:
        # yt-dlp writes the cookie jar back on exit: removing the folder removes every copy.
        shutil.rmtree(private_dir, ignore_errors=True)
