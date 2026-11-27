#!/usr/bin/env python3
"""Prints Nagare's extension ID: the Chromium one, or Firefox's with --gecko.

Chromium derives the ID from the "key" in manifest.json: it hashes the DER-encoded
public key with SHA-256 and spells the first 32 hex digits with the letters a-p
(0 -> a, ..., f -> p). Firefox reads browser_specific_settings.gecko.id, which the
Firefox bundle's manifest carries and the repository keeps in the Firefox overlay.
"""

import argparse
import base64
import binascii
import hashlib
import json
import sys
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parent.parent
DEFAULT_MANIFEST = REPO_DIR / "extension" / "manifest.json"
FIREFOX_OVERLAY = REPO_DIR / "packaging" / "firefox" / "manifest.overlay.json"


def chromium_id(public_key_der: bytes) -> str:
    digest = hashlib.sha256(public_key_der).hexdigest()[:32]
    return "".join(chr(ord("a") + int(digit, 16)) for digit in digest)


def read_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        sys.exit(f"{path}: impossibile leggere il file ({error})")
    return data if isinstance(data, dict) else {}


def public_key(manifest: dict, path: Path) -> bytes:
    key = manifest.get("key")
    if not isinstance(key, str):
        sys.exit(f'{path}: manca la chiave pubblica "key"')
    try:
        return base64.b64decode(key, validate=True)
    except binascii.Error:
        sys.exit(f'{path}: "key" non è base64 valido')


def gecko_id(manifest: dict) -> str | None:
    settings = manifest.get("browser_specific_settings")
    gecko = settings.get("gecko") if isinstance(settings, dict) else None
    value = gecko.get("id") if isinstance(gecko, dict) else None
    return value if isinstance(value, str) else None


def firefox_id(manifest: dict, path: Path) -> str:
    found = gecko_id(manifest)
    if found is None and FIREFOX_OVERLAY.is_file():
        found = gecko_id(read_json(FIREFOX_OVERLAY))
    if found is None:
        sys.exit(f"{path}: manca l'ID di Firefox (browser_specific_settings.gecko.id)")
    return found


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Stampa l'ID dell'estensione: quello dei browser Chromium o, con --gecko, quello di Firefox.")
    parser.add_argument("--gecko", action="store_true", help="stampa l'ID di Firefox")
    parser.add_argument("manifest", nargs="?", type=Path, default=DEFAULT_MANIFEST,
                        help="percorso di manifest.json (predefinito: extension/manifest.json)")
    args = parser.parse_args()
    manifest = read_json(args.manifest)
    if args.gecko:
        print(firefox_id(manifest, args.manifest))
    else:
        print(chromium_id(public_key(manifest, args.manifest)))


if __name__ == "__main__":
    main()
