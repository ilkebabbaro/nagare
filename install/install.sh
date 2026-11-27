#!/usr/bin/env bash
# Installs Nagare's local component (the native host) for Opera, native and/or
# Flatpak. Re-running it updates the installation in place. It never uses sudo.
#
# Development aid: NAGARE_SKIP_SYSTEM=1 prints the systemctl and flatpak commands
# that change the system instead of running them, so the script can be tried
# with HOME and XDG_* pointing to a scratch directory.
set -euo pipefail

REPO_DIR=$(realpath "$(dirname "${BASH_SOURCE[0]}")/..")
HOST_NAME=com.nagare.host
FLATPAK_APP=com.opera.Opera

CONFIG_HOME=${XDG_CONFIG_HOME:-$HOME/.config}
DATA_HOME=${XDG_DATA_HOME:-$HOME/.local/share}
DATA_DIR=$DATA_HOME/nagare
HOST_DIR=$DATA_DIR/host
BIN_DIR=$DATA_DIR/bin
CONFIG_FILE=$CONFIG_HOME/nagare/host.json
UNIT_DIR=$CONFIG_HOME/systemd/user
FLATPAK_HOME=$HOME/.var/app/$FLATPAK_APP
RELAY_DIR=$FLATPAK_HOME/data/nagare
EXTENSION_DIR=$REPO_DIR/extension

# Browser profiles whose NativeMessagingHosts folder Opera may read. Some Opera
# builds read Chrome's: harmless, the manifest only authorizes Nagare's ID.
NATIVE_PROFILES=(
  "$CONFIG_HOME/opera" "$CONFIG_HOME/opera-beta" "$CONFIG_HOME/opera-developer"
  "$CONFIG_HOME/google-chrome"
)
# Opera Flatpak sees XDG_CONFIG_HOME as ~/.var/app/com.opera.Opera/config.
FLATPAK_PROFILES=("$FLATPAK_HOME/config/opera" "$FLATPAK_HOME/config/google-chrome")

YTDLP_RELEASE=https://github.com/yt-dlp/yt-dlp/releases/latest/download
DENO_RELEASE=https://github.com/denoland/deno/releases/latest/download
DENO_ARCHIVE=deno-x86_64-unknown-linux-gnu.zip

TARGET=auto
ASSUME_YES=0
FETCH_TOOLS=1

usage() {
  cat <<'EOF'
Uso: install/install.sh [--target auto|native|flatpak|all] [--yes] [--no-deps]

Installa il componente locale di Nagare per Opera. Rieseguirlo aggiorna
l'installazione.

  --target T   auto (predefinito: rileva Opera), native, flatpak oppure all
  --yes        risponde sì a ogni domanda
  --no-deps    non scarica yt-dlp né deno
  --help       mostra questo aiuto
EOF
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

# Asks a yes/no question that defaults to yes; --yes answers it without asking.
confirm() {
  local answer
  if ((ASSUME_YES)); then return 0; fi
  read -r -p "$1 [S/n] " answer || return 1
  [[ -z $answer || $answer == [SsYy]* ]]
}

# Prints a command that changes the system exactly as a shell reads it, then runs it.
system() {
  printf '  $'
  printf ' %q' "$@"
  printf '\n'
  if [[ ${NAGARE_SKIP_SYSTEM:-} != 1 ]]; then "$@"; fi
}

parse_args() {
  while (($#)); do
    case $1 in
      --target)
        (($# > 1)) || die "--target richiede un valore: auto, native, flatpak o all."
        TARGET=$2
        shift
        ;;
      --yes) ASSUME_YES=1 ;;
      --no-deps) FETCH_TOOLS=0 ;;
      --help) usage; exit 0 ;;
      *) usage >&2; exit 2 ;;
    esac
    shift
  done
  case $TARGET in
    auto | native | flatpak | all) ;;
    *) die "--target non valido: $TARGET (usa auto, native, flatpak o all)." ;;
  esac
}

check_python() {
  python3 -I -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null \
    || die "Serve Python 3.11 o più recente (comando python3)."
  ok "$(python3 -V)"
}

# Prints where a tool is: Nagare's private copy first, then PATH.
find_tool() {
  if [[ -x $BIN_DIR/$1 ]]; then
    printf '%s\n' "$BIN_DIR/$1"
  else
    command -v "$1"
  fi
}

check_ffmpeg() {
  if ! find_tool ffmpeg >/dev/null || ! find_tool ffprobe >/dev/null; then
    die "Servono ffmpeg e ffprobe. Installali e riesegui lo script:" \
      "Bazzite / Fedora Atomic   brew install ffmpeg" \
      "Fedora                    sudo dnf install ffmpeg-free" \
      "Debian / Ubuntu           sudo apt install ffmpeg"
  fi
  ok "ffmpeg: $(find_tool ffmpeg)"
  ok "ffprobe: $(find_tool ffprobe)"
}

read_extension_id() {
  EXTENSION_ID=$(python3 -I "$REPO_DIR/tools/extension-id.py" "$EXTENSION_DIR/manifest.json")
  ok "ID dell'estensione: $EXTENSION_ID"
}

has_native_opera() {
  local channel
  for channel in opera opera-beta opera-developer; do
    if command -v "$channel" >/dev/null || [[ -d $CONFIG_HOME/$channel ]]; then return 0; fi
  done
  return 1
}

has_flatpak_opera() {
  command -v flatpak >/dev/null && flatpak info "$FLATPAK_APP" >/dev/null 2>&1
}

choose_targets() {
  case $TARGET in
    native | flatpak) TARGETS=("$TARGET") ;;
    all) TARGETS=(native flatpak) ;;
    auto)
      TARGETS=()
      if has_native_opera; then TARGETS+=(native); fi
      if has_flatpak_opera; then TARGETS+=(flatpak); fi
      if ((${#TARGETS[@]} == 0)); then
        TARGETS=(native flatpak)
        warn "Opera non trovato: preparo sia Opera nativo sia Opera Flatpak."
      fi
      ;;
  esac
}

# Asks whether to fetch a missing tool; --no-deps declines without asking.
offer_download() {
  ((FETCH_TOOLS)) && confirm "$1 non trovato. Scarico la release ufficiale in $(tilde "$BIN_DIR")?"
}

# Downloads over HTTPS only (TLS 1.2 or newer, redirects included).
fetch() { # URL FILE
  curl --proto '=https' --tlsv1.2 -fsSL -o "$2" "$1" || die "Download non riuscito: $1"
}

verify_sha256() { # FILE EXPECTED_DIGEST
  local actual
  # Through stdin: sha256sum escapes the output line of a file name with a backslash.
  actual=$(sha256sum <"$1")
  [[ ${2,,} == "${actual%% *}" ]] || die "${1##*/}: SHA-256 diverso da quello della release, file scartato."
}

# Python's zipfile stands in for unzip, which not every system has.
extract_zip() { # ARCHIVE DIR
  if command -v unzip >/dev/null; then
    unzip -q "$1" -d "$2"
  else
    python3 -I -m zipfile -e "$1" "$2"
  fi
}

# Moves a verified download into the private bin folder. WORK_DIR is on the same
# file system, so the old copy is replaced in a single step.
install_tool() { # FILE
  mkdir -p "$BIN_DIR"
  chmod 0755 "$1"
  mv -f "$1" "$BIN_DIR/"
}

download_ytdlp() {
  local dir=$WORK_DIR/yt-dlp
  mkdir "$dir"
  fetch "$YTDLP_RELEASE/yt-dlp" "$dir/yt-dlp"
  fetch "$YTDLP_RELEASE/SHA2-256SUMS" "$dir/SHA2-256SUMS"
  verify_sha256 "$dir/yt-dlp" "$(awk '$2 == "yt-dlp" { print $1 }' "$dir/SHA2-256SUMS")"
  install_tool "$dir/yt-dlp"
}

download_deno() {
  local dir=$WORK_DIR/deno
  mkdir "$dir"
  fetch "$DENO_RELEASE/$DENO_ARCHIVE" "$dir/$DENO_ARCHIVE"
  fetch "$DENO_RELEASE/$DENO_ARCHIVE.sha256sum" "$dir/$DENO_ARCHIVE.sha256sum"
  verify_sha256 "$dir/$DENO_ARCHIVE" \
    "$(grep -m 1 -oiE '\b[0-9a-f]{64}\b' "$dir/$DENO_ARCHIVE.sha256sum")"
  extract_zip "$dir/$DENO_ARCHIVE" "$dir/unpacked"
  install_tool "$dir/unpacked/deno"
}

download() { # NAME
  case $1 in
    yt-dlp) download_ytdlp ;;
    deno) download_deno ;;
  esac
}

# Reports where a tool is; when it is missing, offers its official release.
ensure_tool() { # NAME CONSEQUENCE_IF_MISSING
  local path
  if path=$(find_tool "$1"); then
    ok "$1: $(tilde "$path")"
  elif offer_download "$1"; then
    download "$1"
    ok "$1: $(tilde "$BIN_DIR/$1") (scaricato, SHA-256 verificato)"
  else
    warn "$1 mancante: $2. Riesegui install/install.sh per scaricarlo."
  fi
}

# Builds the new host tree aside, then swaps it in: the host folder is never
# half-copied. The old tree lands in WORK_DIR and goes away with it.
install_host() {
  local staging=$WORK_DIR/host
  mkdir "$staging"
  cp "$REPO_DIR/host/nagare-host" "$staging/"
  cp -R "$REPO_DIR/host/nagare_host" "$staging/"
  find "$staging" -name __pycache__ -prune -exec rm -rf {} +
  chmod -R u=rwX,go=rX "$staging"
  chmod 0755 "$staging/nagare-host"
  if [[ -e $HOST_DIR ]]; then mv "$HOST_DIR" "$WORK_DIR/previous-host"; fi
  mv "$staging" "$HOST_DIR"
  ok "Componente locale: $(tilde "$HOST_DIR")"
}

# Records the tool paths in host.json and keeps every other setting, such as outputDir.
write_config() {
  local ytdlp deno
  ytdlp=$(find_tool yt-dlp) || ytdlp=
  deno=$(find_tool deno) || deno=
  mkdir -p "${CONFIG_FILE%/*}"
  python3 -I - "$CONFIG_FILE" "$ytdlp" "$(find_tool ffmpeg)" "$(find_tool ffprobe)" "$deno" <<'EOF'
import json
import sys
from pathlib import Path

path = Path(sys.argv[1])
ytdlp, ffmpeg, ffprobe, deno = sys.argv[2:]
try:
    config = json.loads(path.read_text(encoding="utf-8"))
except FileNotFoundError:
    config = {}
except ValueError:
    config = None
if not isinstance(config, dict):
    sys.exit(f"✗ {path} non è un oggetto JSON valido: correggilo o cancellalo, poi riprova.")

tools = {"ytdlp": ytdlp, "ffmpeg": ffmpeg, "ffprobe": ffprobe}
if deno:
    tools["jsRuntime"] = {"name": "deno", "path": deno}
config["tools"] = {name: value for name, value in tools.items() if value}

partial = path.with_name(path.name + ".tmp")
partial.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
partial.replace(path)
EOF
  ok "Configurazione: $(tilde "$CONFIG_FILE")"
}

# Prints the manifest that lets only Nagare's extension start HOST_PATH.
host_manifest() { # HOST_PATH
  python3 -I - "$HOST_NAME" "$1" "$EXTENSION_ID" <<'EOF'
import json
import sys

name, path, extension_id = sys.argv[1:]
print(json.dumps({
    "name": name,
    "description": "Nagare: download e conversioni con yt-dlp e ffmpeg",
    "path": path,
    "type": "stdio",
    "allowed_origins": [f"chrome-extension://{extension_id}/"],
}, indent=2))
EOF
}

write_manifests() { # HOST_PATH PROFILE...
  local manifest=$WORK_DIR/$HOST_NAME.json profile
  host_manifest "$1" >"$manifest"
  shift
  for profile in "$@"; do
    # A profile Opera has not created yet gets the mode Opera would give it.
    mkdir -p -m 0700 "$profile"
    mkdir -p "$profile/NativeMessagingHosts"
    install -m 0644 "$manifest" "$profile/NativeMessagingHosts/$HOST_NAME.json"
    ok "Manifest: $(tilde "$profile")/NativeMessagingHosts/$HOST_NAME.json"
  done
}

install_native() {
  write_manifests "$HOST_DIR/nagare-host" "${NATIVE_PROFILES[@]}"
}

# The relay runs inside the sandbox, next to the socket systemd creates for it.
install_relay() {
  mkdir -p "$RELAY_DIR"
  chmod 0700 "$RELAY_DIR"
  install -m 0755 "$REPO_DIR/install/relay.py" "$RELAY_DIR/relay.py"
  ok "Relay: $(tilde "$RELAY_DIR")/relay.py"
}

# Quotes a value for a systemd unit line: the quotes keep spaces, \ and " are
# escaped, and %% stops a % from starting a specifier.
unit_quote() { # VALUE
  local value=${1//\\/\\\\}
  value=${value//\"/\\\"}
  printf '"%s"' "${value//\%/%%}"
}

# Copies the service unit with ExecStart and the XDG folders of this installation.
write_service_unit() {
  local line
  while IFS= read -r line; do
    case $line in
      ExecStart=*) line="ExecStart=$(unit_quote "$HOST_DIR/nagare-host")" ;;
      Environment=*)
        line="Environment=$(unit_quote "XDG_CONFIG_HOME=$CONFIG_HOME") $(unit_quote "XDG_DATA_HOME=$DATA_HOME")"
        ;;
    esac
    printf '%s\n' "$line"
  done <"$REPO_DIR/install/systemd/nagare-host@.service" >"$UNIT_DIR/nagare-host@.service"
  chmod 0644 "$UNIT_DIR/nagare-host@.service"
}

install_units() {
  mkdir -p "$UNIT_DIR"
  install -m 0644 "$REPO_DIR/install/systemd/nagare-host.socket" "$UNIT_DIR/"
  write_service_unit
  system systemctl --user daemon-reload
  system systemctl --user --quiet enable nagare-host.socket
  # restart, not start: a socket that is already listening picks up changed units.
  system systemctl --user restart nagare-host.socket
  ok "systemd: nagare-host.socket in ascolto"
}

# "Load unpacked" needs read access to the extension, which lives outside the sandbox.
grant_extension_access() {
  command -v flatpak >/dev/null || return 0
  if confirm "Consento a Opera Flatpak di leggere $EXTENSION_DIR (sola lettura)?"; then
    system flatpak override --user "--filesystem=$EXTENSION_DIR:ro" "$FLATPAK_APP"
    ok "Opera Flatpak può leggere l'estensione (vale dal prossimo avvio di Opera)"
  fi
}

install_flatpak() {
  # systemd refuses these characters in an executable path, however they are escaped.
  [[ $HOST_DIR != *[\"\'\\[:cntrl:]]* ]] \
    || die "Opera Flatpak: systemd non accetta virgolette, apostrofi o barre rovesciate nel percorso $HOST_DIR."
  install_relay
  write_manifests "$RELAY_DIR/relay.py" "${FLATPAK_PROFILES[@]}"
  install_units
  grant_extension_access
}

print_next_steps() {
  cat <<EOF

Fatto. Ora carica l'estensione in Opera:
  1. apri opera://extensions
  2. attiva «Modalità sviluppatore»
  3. scegli «Carica estensione decompressa» e seleziona $EXTENSION_DIR
EOF
}

main() {
  local target
  parse_args "$@"
  # Everything belongs to the user: root would leave files the user cannot update.
  ((EUID != 0)) || die "Esegui install.sh come utente normale, senza sudo."
  check_python
  check_ffmpeg
  read_extension_id
  choose_targets

  mkdir -p "$DATA_DIR"
  WORK_DIR=$(mktemp -d "$DATA_DIR/.install.XXXXXX")
  trap 'rm -rf "$WORK_DIR"' EXIT

  # yt-dlp does the downloads; deno runs the JavaScript that YouTube requires.
  ensure_tool yt-dlp "Nagare non potrà scaricare nulla"
  ensure_tool deno "YouTube potrebbe non funzionare"
  install_host
  write_config
  for target in "${TARGETS[@]}"; do
    case $target in
      native) install_native ;;
      flatpak) install_flatpak ;;
    esac
  done
  print_next_steps
}

main "$@"
