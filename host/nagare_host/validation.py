"""Validation of request payloads: typed field getters, the media URL allowlist, safe file names."""

import math
import unicodedata
from collections.abc import Collection
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

from .errors import BAD_REQUEST, UNSUPPORTED_URL, HostError

MAX_URL_LENGTH = 2048

# Allowed hosts, from docs/PROTOCOL.md ("Limiti").
SITE_BY_HOST = {
    "youtube.com": "youtube",
    "www.youtube.com": "youtube",
    "m.youtube.com": "youtube",
    "music.youtube.com": "youtube",
    "youtu.be": "youtube",
    "youtube-nocookie.com": "youtube",
    "www.youtube-nocookie.com": "youtube",
    "instagram.com": "instagram",
    "www.instagram.com": "instagram",
}

# Bidirectional overrides and isolates can make a name display with a different extension.
_BIDI_CONTROLS = frozenset("‪‫‬‭‮⁦⁧⁨⁩")


def get_str(payload: dict, key: str, *, max_len: int, required: bool = True,
            default: str | None = None) -> str | None:
    value = _value(payload, key, required)
    if value is None:
        return default
    if not isinstance(value, str):
        raise _invalid(key, "deve essere un testo")
    if len(value) > max_len:
        raise _invalid(key, "è troppo lungo")
    return value


def get_int(payload: dict, key: str, *, min_value: int, max_value: int, required: bool = True,
            default: int | None = None) -> int | None:
    value = _value(payload, key, required)
    if value is None:
        return default
    # bool is a subclass of int: true and false must not pass as 1 and 0.
    if not isinstance(value, int) or isinstance(value, bool):
        raise _invalid(key, "deve essere un numero intero")
    if not min_value <= value <= max_value:
        raise _invalid(key, f"deve essere tra {min_value} e {max_value}")
    return value


def get_bool(payload: dict, key: str, *, default: bool = False) -> bool:
    value = _value(payload, key, required=False)
    if value is None:
        return default
    if not isinstance(value, bool):
        raise _invalid(key, "deve essere vero o falso")
    return value


def get_enum(payload: dict, key: str, choices: Collection[str], *, required: bool = True,
             default: str | None = None) -> str | None:
    value = _value(payload, key, required)
    if value is None:
        return default
    if not isinstance(value, str) or value not in choices:
        raise _invalid(key, "ha un valore non valido")
    return value


def get_list(payload: dict, key: str, *, max_items: int, required: bool = False) -> list:
    value = _value(payload, key, required)
    if value is None:
        return []
    if not isinstance(value, list):
        raise _invalid(key, "deve essere un elenco")
    if len(value) > max_items:
        raise _invalid(key, "ha troppi elementi")
    return value


@dataclass(frozen=True)
class Section:
    """A clip of a video, in seconds from its start, rounded to the millisecond."""
    start: float
    end: float


MAX_SECTIONS = 10
MAX_SECTION_END = 86400  # seconds: 24 hours
MIN_SECTION_LENGTH = 0.5  # seconds


def get_sections(payload: dict, key: str) -> list[Section]:
    """The clips of DownloadRequest.sections, sorted by start; [] means the whole video."""
    sections = []
    for item in get_list(payload, key, max_items=MAX_SECTIONS):
        if not isinstance(item, dict):
            raise _invalid(key, "deve contenere spezzoni con inizio e fine")
        start, end = _seconds(item.get("start")), _seconds(item.get("end"))
        if start is None or end is None:
            raise _invalid(key, "ha un inizio o una fine non numerici")
        if not 0 <= start < end <= MAX_SECTION_END:
            raise _invalid(key, "ha uno spezzone fuori dalle 24 ore o che finisce prima di iniziare")
        # Rounded again: 1.7 - 1.2 is 0.49999999999999994 as a float.
        if round(end - start, 3) < MIN_SECTION_LENGTH:
            raise _invalid(key, "ha uno spezzone più corto di mezzo secondo")
        sections.append(Section(start, end))
    sections.sort(key=lambda section: section.start)
    # Touching clips are fine: the end of one may be the start of the next.
    if any(after.start < before.end for before, after in zip(sections, sections[1:])):
        raise _invalid(key, "ha spezzoni che si sovrappongono")
    return sections


def _seconds(value: object) -> float | None:
    """A finite JSON number rounded to the millisecond; None for anything else, booleans included."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    try:
        number = float(value)
    except OverflowError:  # an integer too large for a float: out of range anyway
        return math.inf
    # + 0.0 turns -0.0 (from -0.0001, say) into 0.0, which yt-dlp would read as negative.
    return round(number, 3) + 0.0 if math.isfinite(number) else None


def get_file_name(payload: dict, key: str, *, required: bool = True) -> str | None:
    """A bare file name, like Job.file: no folders, no control characters, never "." or ".."."""
    name = get_str(payload, key, max_len=255, required=required)
    if name is not None and (name in ("", ".", "..") or any(_is_unsafe(char) for char in name)):
        raise _invalid(key, "deve essere il nome di un file")
    return name


def _value(payload: dict, key: str, required: bool) -> object:
    """The field's value; None when absent or null, which is an error for required fields."""
    value = payload.get(key)
    if value is None and required:
        raise HostError(BAD_REQUEST, f"Manca il campo «{key}».")
    return value


def _invalid(key: str, reason: str) -> HostError:
    return HostError(BAD_REQUEST, f"Il campo «{key}» {reason}.")


@dataclass(frozen=True)
class MediaUrl:
    url: str
    site: str  # "youtube" | "instagram"


def validate_media_url(raw: object) -> MediaUrl:
    """Accepts only https URLs of the allowed hosts and returns them normalized."""
    if not isinstance(raw, str):
        raise HostError(UNSUPPORTED_URL, "Indirizzo non valido.")
    if len(raw) > MAX_URL_LENGTH:
        raise HostError(UNSUPPORTED_URL, "L'indirizzo è troppo lungo.")
    text = raw.strip()
    # Browsers serialize URLs as printable ASCII; anything else (spaces, control
    # characters, look-alike Unicode hosts) is refused rather than guessed at.
    if not text or not all("!" <= char <= "~" for char in text):
        raise HostError(UNSUPPORTED_URL, "Indirizzo non valido.")
    try:
        parts = urlsplit(text)
    except ValueError:
        raise HostError(UNSUPPORTED_URL, "Indirizzo non valido.") from None
    host = parts.hostname
    # The authority must be the bare host name: no user info, no port.
    if parts.scheme != "https" or host is None or parts.netloc.lower() != host or host not in SITE_BY_HOST:
        raise HostError(UNSUPPORTED_URL, "Sono supportati solo indirizzi https di YouTube e Instagram.")
    url = urlunsplit(("https", host, parts.path or "/", parts.query, ""))
    return MediaUrl(url=url, site=SITE_BY_HOST[host])


def safe_filename(name: str, *, max_bytes: int = 180) -> str:
    """Turns any text into a single path component: never empty or hidden, at most max_bytes of UTF-8."""
    text = "".join(" " if _is_unsafe(char) else char for char in name)
    text = " ".join(text.split()).lstrip(". ").rstrip(". ")
    encoded = text.encode("utf-8")
    if len(encoded) > max_bytes:
        # The cut may fall inside a character: its incomplete bytes are dropped.
        text = encoded[:max_bytes].decode("utf-8", "ignore").rstrip(". ")
    return text or "file"


def _is_unsafe(char: str) -> bool:
    # Cc: NUL and other control characters; Cs: lone surrogates, which cannot be encoded.
    return char in "/\\" or char in _BIDI_CONTROLS or unicodedata.category(char) in ("Cc", "Cs")
