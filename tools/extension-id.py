#!/usr/bin/env python3
"""Prints the extension ID that Chromium derives from the "key" in manifest.json.

Chromium hashes the DER-encoded public key with SHA-256 and spells the first
32 hex digits with the letters a-p (0 -> a, ..., f -> p).
"""

import argparse
import base64
import binascii
import hashlib
import json
import sys
from pathlib import Path

DEFAULT_MANIFEST = Path(__file__).resolve().parent.parent / "extension" / "manifest.json"


def extension_id(public_key_der: bytes) -> str:
    digest = hashlib.sha256(public_key_der).hexdigest()[:32]
    return "".join(chr(ord("a") + int(digit, 16)) for digit in digest)


def read_public_key(manifest_path: Path) -> bytes:
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        sys.exit(f"{manifest_path}: impossibile leggere il manifest ({error})")
    key = manifest.get("key") if isinstance(manifest, dict) else None
    if not isinstance(key, str):
        sys.exit(f'{manifest_path}: manca la chiave pubblica "key"')
    try:
        return base64.b64decode(key, validate=True)
    except binascii.Error:
        sys.exit(f'{manifest_path}: "key" non è base64 valido')


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Stampa l'ID dell'estensione ricavato dalla chiave pubblica in manifest.json.")
    parser.add_argument("manifest", nargs="?", type=Path, default=DEFAULT_MANIFEST,
                        help="percorso di manifest.json (predefinito: extension/manifest.json)")
    args = parser.parse_args()
    print(extension_id(read_public_key(args.manifest)))


if __name__ == "__main__":
    main()
