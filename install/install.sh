#!/usr/bin/env bash
# Installs Nagare's local component (the native host) for Opera, Chrome, Edge,
# Brave and Firefox, native and/or Flatpak. Re-running it updates the
# installation in place. It never uses sudo.
#
# Development aid: NAGARE_SKIP_SYSTEM=1 prints the systemctl and flatpak commands
# that change the system instead of running them, so the script can be tried
# with HOME and XDG_* pointing to a scratch directory.
set -euo pipefail

REPO_DIR=$(realpath "$(dirname "${BASH_SOURCE[0]}")/..")
# shellcheck source=install/common.sh
source "$REPO_DIR/install/common.sh"

YTDLP_RELEASE=https://github.com/yt-dlp/yt-dlp/releases/latest/download
DENO_RELEASE=https://github.com/denoland/deno/releases/latest/download
DENO_ARCHIVE=deno-x86_64-unknown-linux-gnu.zip

BROWSER_REQUEST=
TARGET=auto
ASSUME_YES=0
FETCH_TOOLS=1

usage() {
  cat <<'EOF'
Uso: install/install.sh [--browser B] [--target T] [--yes] [--no-deps]

Installa il componente locale di Nagare. Rieseguirlo aggiorna l'installazione.

  --browser B  opera, chrome, edge, brave, firefox, all oppure auto (i browser
               installati); più valori separati da virgole. Predefinito: il
               browser del pacchetto (install/browser), altrimenti auto
  --target T   per ogni browser: auto (predefinito: le versioni trovate),
               native, flatpak oppure all
  --yes        risponde sì a ogni domanda
  --no-deps    non scarica yt-dlp né deno
  --help       mostra questo aiuto
EOF
}

# Asks a yes/no question that defaults to yes; --yes answers it without asking.
confirm() {
  local answer
  if ((ASSUME_YES)); then return 0; fi
  read -r -p "$1 [S/n] " answer || return 1
  [[ -z $answer || $answer == [SsYy]* ]]
}

parse_args() {
  while (($#)); do
    case $1 in
      --browser)
        (($# > 1)) || die "--browser richiede un valore: opera, chrome, edge, brave, firefox, all o auto."
        BROWSER_REQUEST+=${BROWSER_REQUEST:+,}$2
        shift
        ;;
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

# The has_* checks read the browser_info of the current browser.
has_native() {
  local program marker
  for program in "${BROWSER_COMMANDS[@]}"; do
    if command -v "$program" >/dev/null; then return 0; fi
  done
  for marker in "${BROWSER_MARKERS[@]}"; do
    if [[ -e $marker ]]; then return 0; fi
  done
  return 1
}

has_flatpak() {
  command -v flatpak >/dev/null && flatpak info "$FLATPAK_APP" >/dev/null 2>&1
}

select_browsers() { # BROWSER...
  local browser
  for browser in "$@"; do
    if [[ " ${SELECTED[*]} " != *" $browser "* ]]; then SELECTED+=("$browser"); fi
  done
}

select_installed_browsers() {
  local browser
  for browser in "${BROWSERS[@]}"; do
    browser_info "$browser"
    if has_native || has_flatpak; then select_browsers "$browser"; fi
  done
}

# Sets SELECTED from --browser, else from install/browser (bundles ship one), else
# from the browsers installed.
choose_browsers() {
  local request=$BROWSER_REQUEST word words
  if [[ -z $request && -f $REPO_DIR/install/browser ]]; then
    read -r request <"$REPO_DIR/install/browser" || true
  fi
  IFS=', ' read -r -a words <<<"${request:-auto}"
  SELECTED=()
  for word in "${words[@]}"; do
    case $word in
      opera | chrome | edge | brave | firefox) select_browsers "$word" ;;
      all) select_browsers "${BROWSERS[@]}" ;;
      auto) select_installed_browsers ;;
      *) die "Browser non valido: $word (usa opera, chrome, edge, brave, firefox, all o auto)." ;;
    esac
  done
  ((${#SELECTED[@]})) \
    || die "Nessun browser supportato trovato: indica quale con --browser (opera, chrome, edge, brave o firefox)."
  ok "Browser: ${SELECTED[*]}"
}

# Sets TARGETS for the current browser: --target, or the versions installed.
choose_targets() {
  case $TARGET in
    native | flatpak) TARGETS=("$TARGET") ;;
    all) TARGETS=(native flatpak) ;;
    auto)
      TARGETS=()
      if has_native; then TARGETS+=(native); fi
      if has_flatpak; then TARGETS+=(flatpak); fi
      if ((${#TARGETS[@]} == 0)); then
        TARGETS=(native flatpak)
        warn "$BROWSER_LABEL non trovato: preparo sia la versione nativa sia quella Flatpak."
      fi
      ;;
  esac
}

extension_id() { # [--gecko]
  python3 -I "$REPO_DIR/tools/extension-id.py" "$@" "$EXTENSION_DIR/manifest.json"
}

# Firefox has its own ID; the Chromium browsers share the one fixed by the key.
read_extension_ids() {
  local browser
  for browser in "${SELECTED[@]}"; do
    if [[ $browser == firefox ]]; then
      GECKO_ID=$(extension_id --gecko) || die "Questa estensione non è per Firefox: usa il pacchetto per Firefox."
    else
      CHROMIUM_ID=$(extension_id) || die "Questa estensione è quella per Firefox: per $browser usa il suo pacchetto."
    fi
  done
  if [[ -n ${CHROMIUM_ID:-} ]]; then ok "ID dell'estensione per Chromium: $CHROMIUM_ID"; fi
  if [[ -n ${GECKO_ID:-} ]]; then ok "ID dell'estensione per Firefox: $GECKO_ID"; fi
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

# Prints the manifest that lets only Nagare's extension start HOST_PATH from BROWSER.
host_manifest() { # HOST_PATH BROWSER
  python3 -I - "$HOST_NAME" "$1" "$2" "${CHROMIUM_ID:-}" "${GECKO_ID:-}" <<'EOF'
import json
import sys

name, path, browser, chromium_id, gecko_id = sys.argv[1:]
manifest = {
    "name": name,
    "description": "Nagare: download e conversioni con yt-dlp e ffmpeg",
    "path": path,
    "type": "stdio",
}
# Firefox names extensions by ID, Chromium browsers by origin.
if browser == "firefox":
    manifest["allowed_extensions"] = [gecko_id]
else:
    manifest["allowed_origins"] = [f"chrome-extension://{chromium_id}/"]
print(json.dumps(manifest, indent=2))
EOF
}

write_manifests() { # HOST_PATH BROWSER FOLDER...
  local manifest=$WORK_DIR/$HOST_NAME.json dir
  host_manifest "$1" "$2" >"$manifest"
  shift 2
  for dir in "$@"; do
    # A profile the browser has not created yet gets the mode the browser would give it.
    mkdir -p -m 0700 "${dir%/*}"
    mkdir -p "$dir"
    install -m 0644 "$manifest" "$dir/$HOST_NAME.json"
    ok "Manifest: $(tilde "$dir")/$HOST_NAME.json"
  done
}

# The relay runs inside the browser's sandbox, next to the socket systemd creates for it.
install_relay() { # RELAY_DIR
  mkdir -p "$1"
  chmod 0700 "$1"
  install -m 0755 "$REPO_DIR/install/relay.py" "$1/relay.py"
  ok "Relay: $(tilde "$1")/relay.py"
}

# "Load unpacked" needs read access to the extension, which lives outside the sandbox.
grant_extension_access() {
  command -v flatpak >/dev/null || return 0
  if confirm "Consento a $BROWSER_LABEL Flatpak di leggere $EXTENSION_DIR (sola lettura)?"; then
    system flatpak override --user "--filesystem=$EXTENSION_DIR:ro" "$FLATPAK_APP"
    ok "$BROWSER_LABEL Flatpak può leggere l'estensione (dal prossimo avvio del browser)"
  fi
}

configure_flatpak() { # BROWSER
  local relay
  # systemd refuses these characters in an executable path, however they are escaped.
  [[ $HOST_DIR != *[\"\'\\[:cntrl:]]* ]] \
    || die "$BROWSER_LABEL Flatpak: systemd non accetta virgolette, apostrofi o barre rovesciate nel percorso $HOST_DIR."
  relay=$(relay_dir "$FLATPAK_APP")
  install_relay "$relay"
  write_manifests "$relay/relay.py" "$1" "${FLATPAK_HOST_DIRS[@]}"
  grant_extension_access
  if [[ $1 == firefox ]]; then warn "Firefox Flatpak è sperimentale: questa configurazione non è ancora stata provata."; fi
}

configure_browser() { # BROWSER
  local target
  browser_info "$1"
  choose_targets
  for target in "${TARGETS[@]}"; do
    case $target in
      native) write_manifests "$HOST_DIR/nagare-host" "$1" "${NATIVE_HOST_DIRS[@]}" ;;
      flatpak) configure_flatpak "$1" ;;
    esac
  done
}

# Flatpak browsers configured by this run or an earlier one: those with a relay.
configured_flatpak_apps() {
  local browser
  for browser in "${BROWSERS[@]}"; do
    browser_info "$browser"
    if [[ -f $(relay_dir "$FLATPAK_APP")/relay.py ]]; then printf '%s\n' "$FLATPAK_APP"; fi
  done
}

# Quotes a value for a systemd unit line: the quotes keep spaces, \ and " are
# escaped, and %% stops a % from starting a specifier.
unit_quote() { # VALUE
  local value=${1//\\/\\\\}
  value=${value//\"/\\\"}
  printf '"%s"' "${value//\%/%%}"
}

# Copies the socket unit with one ListenStream= line per Flatpak app. %h is the
# home of the user manager, where relay_dir() points as well.
write_socket_unit() { # FLATPAK_APP...
  local line app
  while IFS= read -r line; do
    if [[ $line != ListenStream=* ]]; then
      printf '%s\n' "$line"
      continue
    fi
    for app in "$@"; do
      printf 'ListenStream=%%h/.var/app/%s/data/nagare/nagare.sock\n' "$app"
    done
  done <"$REPO_DIR/install/systemd/nagare-host.socket" >"$UNIT_DIR/nagare-host.socket"
  chmod 0644 "$UNIT_DIR/nagare-host.socket"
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

# One socket unit listens for every Flatpak browser configured so far.
install_units() {
  local apps
  mapfile -t apps < <(configured_flatpak_apps)
  ((${#apps[@]})) || return 0
  mkdir -p "$UNIT_DIR"
  write_socket_unit "${apps[@]}"
  write_service_unit
  system systemctl --user daemon-reload
  system systemctl --user --quiet enable nagare-host.socket
  # restart, not start: a socket that is already listening picks up changed units.
  system systemctl --user restart nagare-host.socket
  ok "systemd: nagare-host.socket in ascolto per ${apps[*]}"
}

print_next_steps() {
  local browser
  printf "\nFatto. Ora carica l'estensione:\n"
  for browser in "${SELECTED[@]}"; do
    browser_info "$browser"
    if [[ $browser != firefox ]]; then
      printf '  %-8s %s → modalità sviluppatore → carica %s come estensione decompressa\n' \
        "$BROWSER_LABEL" "$BROWSER_PAGE" "$EXTENSION_DIR"
    elif [[ -f $REPO_DIR/packaging/firefox/manifest.overlay.json ]]; then
      # In the repository the manifest is the Chromium one; bundles ship Firefox's.
      printf '  %-8s crea il pacchetto con «python3 tools/build-dist.py» e carica quello per Firefox da dist/ (vedi README)\n' \
        "$BROWSER_LABEL"
    else
      printf '  %-8s %s → «Carica componente aggiuntivo temporaneo…» → %s/manifest.json\n' \
        "$BROWSER_LABEL" "$BROWSER_PAGE" "$EXTENSION_DIR"
      printf "  %-8s per tenerla anche dopo il riavvio installa l'XPI firmato (vedi LEGGIMI.md)\n" ""
    fi
  done
}

main() {
  local browser
  parse_args "$@"
  # Everything belongs to the user: root would leave files the user cannot update.
  ((EUID != 0)) || die "Esegui install.sh come utente normale, senza sudo."
  check_python
  check_ffmpeg
  choose_browsers
  read_extension_ids

  mkdir -p "$DATA_DIR"
  WORK_DIR=$(mktemp -d "$DATA_DIR/.install.XXXXXX")
  trap 'rm -rf "$WORK_DIR"' EXIT

  # yt-dlp does the downloads; deno runs the JavaScript that YouTube requires.
  ensure_tool yt-dlp "Nagare non potrà scaricare nulla"
  ensure_tool deno "YouTube potrebbe non funzionare"
  install_host
  write_config
  for browser in "${SELECTED[@]}"; do configure_browser "$browser"; done
  install_units
  print_next_steps
}

main "$@"
