#!/usr/bin/env python3
"""Builds Nagare's distribution bundles, one per browser, in dist/.

nagare-<version>-<browser>.tar.gz holds the single folder nagare-<version>-<browser>/:
the extension for that browser, the native host, the installer preset to that browser
(install/browser), tools/extension-id.py and a LEGGIMI.md filled from
packaging/LEGGIMI.md.in. Firefox gets the manifest variant made with
packaging/firefox/manifest.overlay.json, and nagare-<version>-firefox.xpi both in its
bundle and in dist/. See docs/ARCHITECTURE.md, «Browser supportati e distribuzione».

Entries are sorted and carry fixed owners, modes and times (SOURCE_DATE_EPOCH when
set), so the same sources give the same archives.
"""

import argparse
import gzip
import io
import json
import os
import re
import stat
import sys
import tarfile
import time
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import NoReturn

REPO_DIR = Path(__file__).resolve().parent.parent
MANIFEST = "extension/manifest.json"
FIREFOX_OVERLAY = "packaging/firefox/manifest.overlay.json"
TEMPLATE = "packaging/LEGGIMI.md.in"
FIREFOX_ID = "{3da2637c-4642-4243-9707-7aa5f11a6a36}"

# Repository paths every bundle carries at the same place; folders go whole.
SOURCES = ("LICENSE", "extension", "host/nagare-host", "host/nagare_host", "install", "tools/extension-id.py")
# Files inside those folders that the installer or the host launcher open by name.
REQUIRED = (
    MANIFEST, "host/nagare_host/main.py",
    "install/install.sh", "install/uninstall.sh", "install/common.sh", "install/relay.py",
    "install/systemd/nagare-host.socket", "install/systemd/nagare-host@.service",
)

ZIP_EPOCH = 315532800  # 1980-01-01 00:00:00 UTC: a zip entry cannot be older
VERSION = re.compile(r"[0-9]+(?:\.[0-9]+){0,3}")
PLACEHOLDER = re.compile(r"@([A-Z_]+)@")

CHROMIUM_STEPS = """\
1. Apri `@EXTENSIONS_PAGE@`.
2. Attiva **Modalità sviluppatore** (*Developer mode*).
3. Scegli **@LOAD_BUTTON@** (*Load unpacked*)
   e seleziona la cartella `~/.local/share/nagare/extension`, dove l'installer ha copiato
   l'estensione (il percorso esatto lo mostra l'installer alla fine). È una cartella nascosta:
   nella finestra di scelta premi Ctrl+H oppure scrivi il percorso.

@BROWSER@ legge l'estensione da quella cartella, che l'installer aggiorna ogni volta che lo
esegui. La cartella di questo pacchetto invece non serve più: puoi cancellarla."""

FIREFOX_STEPS = """\
Firefox tiene in modo permanente solo i componenti aggiuntivi firmati da Mozilla: senza firma
l'estensione resta caricata fino alla chiusura del browser.

**Per provarla subito:**

1. Apri `about:debugging#/runtime/this-firefox`.
2. Scegli **Carica componente aggiuntivo temporaneo…** (*Load Temporary Add-on…*) e seleziona
   `~/.local/share/nagare/extension/manifest.json`, la copia fatta dall'installer.

**Per installarla in modo permanente** firmala una volta su addons.mozilla.org come componente
aggiuntivo «non in elenco»: la firma è automatica e l'estensione non viene pubblicata. Il file da
firmare è `@BUNDLE@.xpi`, in questa cartella: tienila finché non hai installato il file firmato,
poi puoi cancellarla.

1. Accedi a <https://addons.mozilla.org/developers/> con un account Mozilla.
2. Invia un nuovo componente aggiuntivo (*Submit a New Add-on*), scegli la distribuzione «per
   conto tuo» (*On your own*) e carica `@BUNDLE@.xpi`.
3. Al termine della verifica automatica scarica il file `.xpi` firmato.
4. In `about:addons` apri il menu con l'ingranaggio, scegli **Installa componente aggiuntivo da
   file…** (*Install Add-on From File…*) e seleziona il file firmato.

Firma il file così com'è: il componente locale autorizza solo l'ID scritto nel suo manifest.
Firefox Flatpak (`org.mozilla.firefox`) è supportato in via sperimentale."""

CHROMIUM_UPDATE = """\
estrai il nuovo pacchetto, esegui il suo `bash install/install.sh` e premi
  **Ricarica** nel popup di Nagare. Se finora @BROWSER@ caricava Nagare dalla cartella `extension`
  di un pacchetto precedente alla 1.2.0, toglila da `@EXTENSIONS_PAGE@` e carica invece
  `~/.local/share/nagare/extension` come al punto 3 (l'installer lo ricorda). Poi puoi cancellare
  le cartelle dei pacchetti."""

FIREFOX_UPDATE = """\
estrai il nuovo pacchetto ed esegui il suo `bash install/install.sh`; poi
  firma e installa il suo `.xpi` come al punto 3. Un componente aggiuntivo temporaneo caricato da
  `~/.local/share/nagare/extension` si aggiorna invece con **Ricarica** nel popup di Nagare."""


@dataclass(frozen=True)
class File:
    data: bytes
    executable: bool = False


@dataclass(frozen=True)
class Browser:
    label: str               # the name install.sh prints
    page: str                # where the user removes the extension
    flatpak: str             # Flatpak application ID
    native_hosts: str        # host manifest folders, as in docs/ARCHITECTURE.md
    flatpak_hosts: str
    steps: str               # LEGGIMI.md: how to load the extension
    update: str              # LEGGIMI.md: how to update it
    load_button: str = ""    # Chromium: "Load unpacked" as the browser says it in Italian


BROWSERS = {
    "chrome": Browser(
        label="Chrome", page="chrome://extensions", flatpak="com.google.Chrome",
        native_hosts="~/.config/{google-chrome,google-chrome-beta,google-chrome-unstable}/NativeMessagingHosts",
        flatpak_hosts="~/.var/app/com.google.Chrome/config/google-chrome/NativeMessagingHosts",
        steps=CHROMIUM_STEPS, update=CHROMIUM_UPDATE,
        load_button="Carica estensione non pacchettizzata"),
    "edge": Browser(
        label="Edge", page="edge://extensions", flatpak="com.microsoft.Edge",
        native_hosts="~/.config/{microsoft-edge,microsoft-edge-beta,microsoft-edge-dev}/NativeMessagingHosts",
        flatpak_hosts="~/.var/app/com.microsoft.Edge/config/microsoft-edge/NativeMessagingHosts",
        steps=CHROMIUM_STEPS, update=CHROMIUM_UPDATE,
        load_button="Carica decompressa"),
    "opera": Browser(
        label="Opera", page="opera://extensions", flatpak="com.opera.Opera",
        native_hosts="~/.config/{opera,opera-beta,opera-developer,google-chrome}/NativeMessagingHosts",
        flatpak_hosts="~/.var/app/com.opera.Opera/config/{opera,google-chrome}/NativeMessagingHosts",
        steps=CHROMIUM_STEPS, update=CHROMIUM_UPDATE,
        load_button="Carica estensione decompressa"),
    "brave": Browser(
        label="Brave", page="brave://extensions", flatpak="com.brave.Browser",
        native_hosts="~/.config/BraveSoftware/Brave-Browser/NativeMessagingHosts",
        flatpak_hosts="~/.var/app/com.brave.Browser/config/BraveSoftware/Brave-Browser/NativeMessagingHosts",
        steps=CHROMIUM_STEPS, update=CHROMIUM_UPDATE,
        load_button="Carica estensione non pacchettizzata"),
    "firefox": Browser(
        label="Firefox", page="about:addons", flatpak="org.mozilla.firefox",
        native_hosts="~/.mozilla/native-messaging-hosts",
        flatpak_hosts="~/.var/app/org.mozilla.firefox/.mozilla/native-messaging-hosts",
        steps=FIREFOX_STEPS, update=FIREFOX_UPDATE),
}


def fail(message: str) -> NoReturn:
    sys.exit(f"✗ {message}")


def is_junk(name: str) -> bool:
    """Hidden files, Python caches and editor backups never belong in a bundle."""
    return name.startswith(".") or name == "__pycache__" or name.endswith((".pyc", "~"))


def is_signing_material(name: str) -> bool:
    """The private key lives in keys/ and Chromium writes keys as .pem: neither ever ships."""
    return "keys" in name.split("/")[:-1] or name.lower().endswith(".pem")


def walk(folder: Path) -> Iterator[str]:
    """Repository paths of the files under folder, in name order; links are never entered."""
    for path in sorted(folder.iterdir()):
        if is_junk(path.name):
            continue
        if path.is_dir() and not path.is_symlink():
            yield from walk(path)
        else:
            yield path.relative_to(REPO_DIR).as_posix()


def read_file(name: str) -> File:
    """Reads a regular file of the repository; links and special files never ship."""
    if is_signing_material(name):
        fail(f"{name}: è materiale di firma e non va mai in un pacchetto")
    path = REPO_DIR / name
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        fail(f"manca {name}")
    if not stat.S_ISREG(mode):
        fail(f"{name}: non è un file regolare (link simbolici e file speciali restano fuori)")
    return File(path.read_bytes(), executable=bool(mode & stat.S_IXUSR))


def read_sources() -> dict[str, File]:
    """What every bundle carries, by repository path; stops if a needed file is missing."""
    files = {}
    for source in SOURCES:
        path = REPO_DIR / source
        names = walk(path) if path.is_dir() and not path.is_symlink() else [source]
        files |= {name: read_file(name) for name in names}
    missing = [name for name in REQUIRED if name not in files]
    if missing:
        fail(f"mancano file necessari: {', '.join(missing)}")
    return files


def parse_object(data: bytes, name: str) -> dict:
    """A JSON object, or a stop that names the file and the reason."""
    try:
        value = json.loads(data)
    except ValueError as error:
        fail(f"{name}: JSON non valido ({error})")
    if not isinstance(value, dict):
        fail(f"{name}: serve un oggetto JSON")
    return value


def read_version(manifest: File) -> str:
    """The extension version, which also names the bundles."""
    version = parse_object(manifest.data, MANIFEST).get("version")
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        fail(f"{MANIFEST}: versione non valida: {version!r}")
    return version


def build_time() -> int:
    """The time on every entry: SOURCE_DATE_EPOCH when set, otherwise the zip epoch."""
    value = os.environ.get("SOURCE_DATE_EPOCH") or str(ZIP_EPOCH)
    if not re.fullmatch(r"[0-9]+", value):
        fail(f"SOURCE_DATE_EPOCH non valido: {value!r} (serve un numero intero di secondi)")
    return max(int(value), ZIP_EPOCH)


def merge_patch(target: object, patch: object) -> object:
    """RFC 7386 JSON Merge Patch: objects merge, null deletes a key, anything else replaces."""
    if not isinstance(patch, dict):
        return patch
    merged = dict(target) if isinstance(target, dict) else {}
    for key, value in patch.items():
        if value is None:
            merged.pop(key, None)
        else:
            merged[key] = merge_patch(merged.get(key), value)
    return merged


def object_at(value: dict, *keys: str) -> dict:
    """The object reached by following keys, or {} as soon as one step is not an object."""
    for key in keys:
        value = value.get(key)
        if not isinstance(value, dict):
            return {}
    return value


def check_firefox_manifest(manifest: dict, worker: object) -> None:
    """Stops unless the manifest has the shape Firefox needs: the rules agreed with the
    overlay's owner, the background script being the Chromium service worker."""
    background = object_at(manifest, "background")
    gecko = object_at(manifest, "browser_specific_settings", "gecko")
    problems = [message for message, failed in (
        ("c'è ancora key", "key" in manifest),
        ("c'è ancora minimum_chrome_version", "minimum_chrome_version" in manifest),
        ("c'è ancora background.service_worker", "service_worker" in background),
        (f"background.scripts deve essere {json.dumps([worker])}", background.get("scripts") != [worker]),
        ('background.type deve essere "module"', background.get("type") != "module"),
        (f'browser_specific_settings.gecko.id deve essere "{FIREFOX_ID}"', gecko.get("id") != FIREFOX_ID),
    ) if failed]
    if problems:
        fail(f"manifest per Firefox non valido ({FIREFOX_OVERLAY}): {'; '.join(problems)}")


def firefox_manifest(chromium_manifest: File) -> bytes:
    """The repository manifest with the Firefox overlay applied, checked."""
    chromium = parse_object(chromium_manifest.data, MANIFEST)
    overlay = parse_object(read_file(FIREFOX_OVERLAY).data, FIREFOX_OVERLAY)
    manifest = merge_patch(chromium, overlay)
    check_firefox_manifest(manifest, object_at(chromium, "background").get("service_worker"))
    return (json.dumps(manifest, indent=2, ensure_ascii=False) + "\n").encode()


def fill(text: str, values: dict[str, str], source: str) -> str:
    """Replaces every @NAME@ in text; an unknown name stops the build."""
    unknown = sorted(set(PLACEHOLDER.findall(text)) - values.keys())
    if unknown:
        fail(f"{source}: segnaposto sconosciuti: {', '.join(unknown)}")
    return PLACEHOLDER.sub(lambda match: values[match[1]], text)


def leggimi(template: str, name: str, root: str, version: str) -> str:
    """LEGGIMI.md for one browser's bundle."""
    browser = BROWSERS[name]
    values = {
        "VERSION": version, "BUNDLE": root, "BROWSER": browser.label,
        "EXTENSIONS_PAGE": browser.page, "LOAD_BUTTON": browser.load_button,
        "FLATPAK_APP": browser.flatpak, "NATIVE_HOSTS": browser.native_hosts,
        "FLATPAK_HOSTS": browser.flatpak_hosts,
    }
    values["LOAD_STEPS"] = fill(browser.steps, values, f"passi per {name}")
    values["UPDATE_STEPS"] = fill(browser.update, values, f"aggiornamento per {name}")
    return fill(template, values, TEMPLATE)


def tar_member(path: str, file: File | None, mtime: int) -> tuple[tarfile.TarInfo, io.BytesIO | None]:
    """A tar entry with a fixed time, owned by uid 0 with no user name (TarInfo's defaults);
    no file makes a folder."""
    info = tarfile.TarInfo(path)
    info.mtime = mtime
    if file is None:
        info.type, info.mode = tarfile.DIRTYPE, 0o755
        return info, None
    info.mode = 0o755 if file.executable else 0o644
    info.size = len(file.data)
    return info, io.BytesIO(file.data)


def tar_gz(root: str, files: dict[str, File], mtime: int) -> bytes:
    """The files as a .tar.gz inside root/, with every folder, in path order."""
    members = {f"{root}/{name}": file for name, file in files.items()}
    folders = {str(parent) for path in members for parent in PurePosixPath(path).parents} - {"."}
    buffer = io.BytesIO()
    # No file name and no time in the gzip header, as with gzip -n.
    with gzip.GzipFile(filename="", mode="wb", fileobj=buffer, mtime=0) as packed:
        with tarfile.open(fileobj=packed, mode="w", format=tarfile.PAX_FORMAT) as tar:
            for path in sorted(folders | members.keys(), key=lambda path: path.split("/")):
                tar.addfile(*tar_member(path, members.get(path), mtime))
    return buffer.getvalue()


def xpi(files: dict[str, File], mtime: int) -> bytes:
    """The bundle's extension folder as an .xpi: a zip with manifest.json at its root."""
    stamp = time.gmtime(mtime)[:6]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in sorted(files):
            if name.startswith("extension/"):
                info = zipfile.ZipInfo(name.removeprefix("extension/"), stamp)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = (stat.S_IFREG | 0o644) << 16
                archive.writestr(info, files[name].data)
    return buffer.getvalue()


def build(name: str, version: str, sources: dict[str, File], template: str,
          mtime: int) -> dict[str, bytes]:
    """One browser's outputs by file name: its bundle and, for Firefox, the .xpi."""
    root = f"nagare-{version}-{name}"
    files = sources | {
        "install/browser": File(f"{name}\n".encode()),
        "LEGGIMI.md": File(leggimi(template, name, root, version).encode()),
    }
    outputs = {}
    if name == "firefox":
        files[MANIFEST] = File(firefox_manifest(sources[MANIFEST]))
        outputs[f"{root}.xpi"] = xpi(files, mtime)
        files[f"{root}.xpi"] = File(outputs[f"{root}.xpi"])
    outputs[f"{root}.tar.gz"] = tar_gz(root, files, mtime)
    return outputs


def write_output(path: Path, data: bytes) -> None:
    """Writes next to the target, then renames: a failed build never leaves half a file."""
    partial = path.with_name(f".{path.name}.partial")
    partial.write_bytes(data)
    partial.replace(path)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Crea i pacchetti di Nagare, uno per browser: nagare-<versione>-<browser>.tar.gz "
                    "e, per Firefox, anche nagare-<versione>-firefox.xpi.")
    parser.add_argument("--browser", nargs="+", action="extend", choices=tuple(BROWSERS),
                        metavar="NOME",
                        help=f"browser da impacchettare: {', '.join(BROWSERS)} (predefinito: tutti)")
    parser.add_argument("--out", type=Path, default=REPO_DIR / "dist", metavar="CARTELLA",
                        help="dove scrivere i pacchetti (predefinito: dist/ nel progetto)")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    # Everything is read and built before anything is written.
    sources = read_sources()
    version = read_version(sources[MANIFEST])
    template = read_file(TEMPLATE).data.decode()
    mtime = build_time()
    outputs = {}
    for name in BROWSERS:
        if name in (args.browser or BROWSERS):
            outputs |= build(name, version, sources, template, mtime)
    args.out.mkdir(parents=True, exist_ok=True)
    for file_name, data in outputs.items():
        write_output(args.out / file_name, data)
        print(f"✓ {args.out / file_name}")


if __name__ == "__main__":
    main()
