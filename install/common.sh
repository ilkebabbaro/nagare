# Shared by install.sh and uninstall.sh: folders, the browser matrix and output
# helpers. The matrix mirrors docs/ARCHITECTURE.md («Browser supportati e
# distribuzione»). The script that sources this file sets REPO_DIR first; the
# variables here are read there (hence SC2034).
# shellcheck shell=bash disable=SC2034

HOST_NAME=com.nagare.host
BROWSERS=(opera chrome edge brave firefox)

CONFIG_HOME=${XDG_CONFIG_HOME:-$HOME/.config}
DATA_HOME=${XDG_DATA_HOME:-$HOME/.local/share}
CACHE_HOME=${XDG_CACHE_HOME:-$HOME/.cache}
DATA_DIR=$DATA_HOME/nagare
HOST_DIR=$DATA_DIR/host
# The copy the browser loads, next to the host (docs/PROTOCOL.md, «Aggiornamento
# dell'estensione»). SOURCE_EXTENSION_DIR is the one this copy of Nagare carries.
EXTENSION_DIR=$DATA_DIR/extension
BIN_DIR=$DATA_DIR/bin
CONFIG_FILE=$CONFIG_HOME/nagare/host.json
UNIT_DIR=$CONFIG_HOME/systemd/user
SOURCE_EXTENSION_DIR=$REPO_DIR/extension

# Sets what Nagare needs to know about one browser:
#   BROWSER_LABEL, BROWSER_PAGE   name and extensions page, for messages
#   BROWSER_COMMANDS              programs of a native install
#   BROWSER_MARKERS               files a native install writes once it has run
#                                 (install.sh creates empty profile folders itself)
#   NATIVE_HOST_DIRS              where the native browser reads host manifests
#   FLATPAK_APP, FLATPAK_HOST_DIRS  the same for the Flatpak app
browser_info() { # BROWSER
  local app_home
  case $1 in
    opera)
      BROWSER_LABEL=Opera
      BROWSER_PAGE=opera://extensions
      BROWSER_COMMANDS=(opera opera-beta opera-developer)
      BROWSER_MARKERS=("$CONFIG_HOME"/{opera,opera-beta,opera-developer}/"Local State")
      # Some Opera builds read Chrome's folder: harmless, the manifest only authorizes Nagare.
      NATIVE_HOST_DIRS=("$CONFIG_HOME"/{opera,opera-beta,opera-developer,google-chrome}/NativeMessagingHosts)
      FLATPAK_APP=com.opera.Opera
      app_home=$HOME/.var/app/$FLATPAK_APP
      FLATPAK_HOST_DIRS=("$app_home"/config/{opera,google-chrome}/NativeMessagingHosts)
      ;;
    chrome)
      BROWSER_LABEL=Chrome
      BROWSER_PAGE=chrome://extensions
      BROWSER_COMMANDS=(google-chrome google-chrome-stable google-chrome-beta google-chrome-unstable)
      BROWSER_MARKERS=("$CONFIG_HOME"/{google-chrome,google-chrome-beta,google-chrome-unstable}/"Local State")
      NATIVE_HOST_DIRS=("$CONFIG_HOME"/{google-chrome,google-chrome-beta,google-chrome-unstable}/NativeMessagingHosts)
      FLATPAK_APP=com.google.Chrome
      app_home=$HOME/.var/app/$FLATPAK_APP
      FLATPAK_HOST_DIRS=("$app_home/config/google-chrome/NativeMessagingHosts")
      ;;
    edge)
      BROWSER_LABEL=Edge
      BROWSER_PAGE=edge://extensions
      BROWSER_COMMANDS=(microsoft-edge microsoft-edge-stable microsoft-edge-beta microsoft-edge-dev)
      BROWSER_MARKERS=("$CONFIG_HOME"/{microsoft-edge,microsoft-edge-beta,microsoft-edge-dev}/"Local State")
      NATIVE_HOST_DIRS=("$CONFIG_HOME"/{microsoft-edge,microsoft-edge-beta,microsoft-edge-dev}/NativeMessagingHosts)
      FLATPAK_APP=com.microsoft.Edge
      app_home=$HOME/.var/app/$FLATPAK_APP
      FLATPAK_HOST_DIRS=("$app_home/config/microsoft-edge/NativeMessagingHosts")
      ;;
    brave)
      BROWSER_LABEL=Brave
      BROWSER_PAGE=brave://extensions
      BROWSER_COMMANDS=(brave-browser brave-browser-stable)
      BROWSER_MARKERS=("$CONFIG_HOME/BraveSoftware/Brave-Browser/Local State")
      NATIVE_HOST_DIRS=("$CONFIG_HOME/BraveSoftware/Brave-Browser/NativeMessagingHosts")
      FLATPAK_APP=com.brave.Browser
      app_home=$HOME/.var/app/$FLATPAK_APP
      FLATPAK_HOST_DIRS=("$app_home/config/BraveSoftware/Brave-Browser/NativeMessagingHosts")
      ;;
    firefox)
      BROWSER_LABEL=Firefox
      BROWSER_PAGE="about:debugging#/runtime/this-firefox"
      BROWSER_COMMANDS=(firefox)
      BROWSER_MARKERS=("$HOME/.mozilla/firefox/profiles.ini")
      NATIVE_HOST_DIRS=("$HOME/.mozilla/native-messaging-hosts")
      FLATPAK_APP=org.mozilla.firefox
      app_home=$HOME/.var/app/$FLATPAK_APP
      FLATPAK_HOST_DIRS=("$app_home/.mozilla/native-messaging-hosts")
      ;;
  esac
}

# A Flatpak browser's relay.py and its nagare.sock live in the app's own data folder.
relay_dir() { # FLATPAK_APP
  printf '%s\n' "$HOME/.var/app/$1/data/nagare"
}

# Prints the folders the user override of FLATPAK_APP grants read-only, one per
# line. flatpak records a removed grant as !FOLDER, which is not a grant.
read_only_grants() { # FLATPAK_APP
  local overrides line entry entries
  command -v flatpak >/dev/null || return 0
  overrides=$(flatpak override --user --show "$1" 2>/dev/null) || return 0
  while IFS= read -r line; do
    [[ $line == filesystems=* ]] || continue
    IFS=';' read -r -a entries <<<"${line#filesystems=}"
    for entry in "${entries[@]}"; do
      if [[ $entry == /*:ro ]]; then printf '%s\n' "${entry%:ro}"; fi
    done
  done <<<"$overrides"
}

# Succeeds when FLATPAK_APP has the read-only grant on FOLDER.
has_read_only_grant() { # FLATPAK_APP FOLDER
  read_only_grants "$1" | grep -Fqx -- "$2"
}

# Sets NAGARE_IDS to Nagare's extension IDs (Chromium and Firefox), read from this
# copy's manifest and from the installed one.
read_nagare_ids() {
  local manifest flag id
  NAGARE_IDS=()
  for manifest in "$SOURCE_EXTENSION_DIR/manifest.json" "$EXTENSION_DIR/manifest.json"; do
    [[ -f $manifest ]] || continue
    for flag in "" --gecko; do
      if id=$(python3 -I "$REPO_DIR/tools/extension-id.py" ${flag:+"$flag"} "$manifest" 2>/dev/null); then
        NAGARE_IDS+=("$id")
      fi
    done
  done
}

# Succeeds when FOLDER holds an extension with one of Nagare's IDs: the Chromium
# one derived from its "key", or Firefox's browser_specific_settings.gecko.id.
is_nagare_extension() { # FOLDER
  [[ -f $1/manifest.json ]] || return 1
  read_nagare_ids
  ((${#NAGARE_IDS[@]})) || return 1
  python3 -I - "$1/manifest.json" "${NAGARE_IDS[@]}" <<'EOF'
import base64
import binascii
import hashlib
import json
import sys

path, *known = sys.argv[1:]
try:
    with open(path, encoding="utf-8") as file:
        manifest = json.load(file)
except (OSError, ValueError):
    sys.exit(1)
if not isinstance(manifest, dict):
    sys.exit(1)
ids = set()
key = manifest.get("key")
if isinstance(key, str):
    try:
        digest = hashlib.sha256(base64.b64decode(key, validate=True)).hexdigest()[:32]
        ids.add("".join(chr(ord("a") + int(digit, 16)) for digit in digest))
    except binascii.Error:
        pass
settings = manifest.get("browser_specific_settings")
gecko = settings.get("gecko") if isinstance(settings, dict) else None
if isinstance(gecko, dict) and isinstance(gecko.get("id"), str):
    ids.add(gecko["id"])
sys.exit(0 if ids & set(known) else 1)
EOF
}

# Prints the grants Nagare 1.1 made on <folder>/extension, the folder it was run
# from, when the browser loaded the extension from there. A grant counts only when
# it is this copy's own extension folder or it holds Nagare's extension: any other
# grant is never touched. One on a folder that no longer exists cannot be checked,
# so it only gets a warning.
old_extension_grants() { # FLATPAK_APP
  local folder
  while IFS= read -r folder; do
    [[ $folder == */extension && $folder != "$EXTENSION_DIR" ]] || continue
    if [[ $folder == "$SOURCE_EXTENSION_DIR" ]] || is_nagare_extension "$folder"; then
      printf '%s\n' "$folder"
    elif [[ ! -e $folder ]]; then
      warn "$1 può ancora leggere $folder, che non esiste più. Se era la cartella di una vecchia Nagare, togli il permesso con:"
      printf '  flatpak override --user %q %q\n' "--nofilesystem=$folder" "$1" >&2
    fi
  done < <(read_only_grants "$1")
}

ok() { printf '✓ %s\n' "$1"; }
warn() { printf '! %s\n' "$1" >&2; }

# Prints the error, then any hint lines, and stops.
die() {
  printf '✗ %s\n' "$1" >&2
  shift
  if (($#)); then printf '  %s\n' "$@" >&2; fi
  exit 1
}

# Shortens a path for display.
tilde() { printf '%s' "${1/#"$HOME/"/"~/"}"; }

# Prints a command that changes the system exactly as a shell reads it, then runs
# it. NAGARE_SKIP_SYSTEM=1 only prints it (see the header of install.sh).
system() {
  printf '  $'
  printf ' %q' "$@"
  printf '\n'
  if [[ ${NAGARE_SKIP_SYSTEM:-} != 1 ]]; then "$@"; fi
}
