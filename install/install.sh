#!/usr/bin/env bash
# Installs Nagare's local component (the native host) for Opera, Chrome, Edge,
# Brave and Firefox, native and/or Flatpak, and copies the extension next to it,
# to the folder the browser loads it from. Re-running it updates the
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
DENO_ARCHIVE='deno-x86_64-unknown-linux-gnu.zip'

BROWSER_REQUEST=
TARGET=auto
ASSUME_YES=0
FETCH_TOOLS=1
# What this run found and did, for the final message.
UPDATE=0         # the extension folder was already there
MOVED=0          # the browser loaded the extension from another folder until now
OLD_GRANTS=0     # a Flatpak browser still had Nagare 1.1's grant on that folder
EXTENSION_KEPT=0 # a Firefox bundle left the Chromium copy in place
RESTART=()       # Flatpak browsers that need a restart to read the extension

usage() {
  cat <<'EOF'
Uso: install/install.sh [--browser B] [--target T] [--yes] [--no-deps]

Installa il componente locale di Nagare e copia l'estensione nella cartella da
cui la carica il browser. Rieseguirlo aggiorna l'installazione.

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

# This copy of Nagare must stay out of the folders the installer replaces and the
# uninstaller removes, or it would copy onto itself.
check_source() {
  local data
  data=$(realpath -m "$DATA_DIR")
  if [[ $REPO_DIR/ == "$data"/* ]]; then
    die "Questa copia di Nagare è dentro $(tilde "$DATA_DIR"), la cartella che l'installer gestisce." \
      "Estrai il pacchetto altrove, per esempio nella home, ed esegui l'installer da lì."
  fi
  if [[ $data/ == "$SOURCE_EXTENSION_DIR"/* || $data/ == "$REPO_DIR/host"/* ]]; then
    die "$DATA_DIR è dentro questa copia di Nagare: imposta XDG_DATA_HOME altrove."
  fi
}

# Creates DATA_DIR and WORK_DIR, the scratch folder that goes away on exit. A lock
# keeps two installers apart, so the leftovers of an interrupted run can go.
prepare_data_dir() {
  local lock
  mkdir -p "$DATA_DIR"
  if command -v flock >/dev/null; then
    exec {lock}>"$DATA_DIR/.lock"
    flock -n "$lock" || die "Un'altra installazione di Nagare è in corso: aspetta che finisca e riprova."
  fi
  rm -rf "$DATA_DIR"/.install.??????
  WORK_DIR=$(mktemp -d "$DATA_DIR/.install.XXXXXX")
  trap 'rm -rf "$WORK_DIR"' EXIT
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
  python3 -I "$REPO_DIR/tools/extension-id.py" "$@" "$SOURCE_EXTENSION_DIR/manifest.json"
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

# Succeeds when the extension in FOLDER is the Chromium one: only that has a "key".
is_chromium_extension() { # FOLDER
  python3 -I "$REPO_DIR/tools/extension-id.py" "$1/manifest.json" >/dev/null 2>&1
}

# Copies the extension to EXTENSION_DIR, the folder the browser loads it from.
#
# A Flatpak browser reads that folder through a bind mount made when it starts,
# and the mount follows the folder itself: swapping in a new folder would leave a
# running browser on the old one, emptied once deleted, and «Ricarica» would load
# nothing. So the folder stays and only its content changes: the new copy is built
# in WORK_DIR, a sibling on the same file system, then each file is renamed over
# the old one and the files the new version dropped go last. A file is never seen
# half-written, and the copy is mixed only for the few milliseconds the renames
# take; a run interrupted in between is completed by the next one.
install_extension() {
  local staging=$WORK_DIR/extension found
  if [[ -L $EXTENSION_DIR || (-e $EXTENSION_DIR && ! -d $EXTENSION_DIR) ]]; then
    die "$EXTENSION_DIR non è una cartella: spostalo o cancellalo e riprova."
  fi
  # The Chromium browsers need their copy; a Firefox bundle has the .xpi instead.
  if [[ -d $EXTENSION_DIR ]] && is_chromium_extension "$EXTENSION_DIR" \
    && ! is_chromium_extension "$SOURCE_EXTENSION_DIR"; then
    warn "$(tilde "$EXTENSION_DIR") resta quella per Opera, Chrome, Edge e Brave, che la caricano da lì: per Firefox usa l'XPI di questo pacchetto."
    EXTENSION_KEPT=1
    return 0
  fi
  # Hidden files and editor backups stay out, as in the bundles (tools/build-dist.py).
  local junk=(\( -name '.*' -o -name '*~' -o -name __pycache__ -o -name '*.pyc' \))
  found=$(find "$SOURCE_EXTENSION_DIR" -mindepth 1 "${junk[@]}" -prune \
    -o \( \( ! -type f ! -type d \) -o -iname '*.pem' \) -print -quit)
  [[ -z $found ]] \
    || die "$found: l'estensione può contenere solo file regolari e mai una chiave privata (.pem)."
  cp -R "$SOURCE_EXTENSION_DIR" "$staging"
  find "$staging" -mindepth 1 "${junk[@]}" -prune -exec rm -rf {} +
  chmod -R u=rwX,go=rX "$staging"
  python3 -I - "$staging" "$EXTENSION_DIR" <<'EOF'
import os
import shutil
import sys
from pathlib import Path

staging, target = (Path(arg) for arg in sys.argv[1:])
if not target.exists():
    staging.rename(target)  # a first installation: the whole folder in one step
    sys.exit()


def remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    elif path.exists() or path.is_symlink():
        path.unlink()


kept = set()
for root, folders, files in os.walk(staging):
    relative = Path(root).relative_to(staging)
    for name in folders:
        kept.add(relative / name)
        path = target / relative / name
        if path.is_symlink() or not path.is_dir():
            remove(path)
            path.mkdir()
        path.chmod(0o755)
    for name in files:
        kept.add(relative / name)
        path = target / relative / name
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        os.replace(Path(root) / name, path)  # atomic: old file or new file, never half

for root, folders, files in os.walk(target, topdown=False):
    relative = Path(root).relative_to(target)
    for name in folders + files:
        if relative / name not in kept:
            remove(Path(root) / name)
target.chmod(0o755)
EOF
  ok "Estensione: $(tilde "$EXTENSION_DIR")"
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
    # A profile the browser has not created yet gets the mode the browser would give it; only that
    # deepest folder needs it, the ones above it (~/.config, ~/.var/app/...) already exist.
    # shellcheck disable=SC2174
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

# "Load unpacked" needs read access to the extension, which lives outside the
# sandbox. Nagare 1.1 granted the folder it was run from: once the new grant is
# there, that one goes.
grant_extension_access() {
  local folder old
  command -v flatpak >/dev/null || return 0
  mapfile -t old < <(old_extension_grants "$FLATPAK_APP")
  if ((${#old[@]})); then OLD_GRANTS=1; fi
  if has_read_only_grant "$FLATPAK_APP" "$EXTENSION_DIR"; then
    ok "$BROWSER_LABEL Flatpak può già leggere $(tilde "$EXTENSION_DIR")"
  elif confirm "Consento a $BROWSER_LABEL Flatpak di leggere $EXTENSION_DIR (sola lettura)?"; then
    system flatpak override --user "--filesystem=$EXTENSION_DIR:ro" "$FLATPAK_APP"
    ok "$BROWSER_LABEL Flatpak può leggere l'estensione (dal prossimo avvio del browser)"
    RESTART+=("$BROWSER_LABEL")
  else
    return 0
  fi
  for folder in "${old[@]}"; do
    system flatpak override --user "--nofilesystem=$folder" "$FLATPAK_APP"
    ok "$BROWSER_LABEL Flatpak non legge più $folder, da cui le versioni precedenti caricavano l'estensione"
  done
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

# How to load the extension, for each browser chosen. Sets SHOWN when a step
# names EXTENSION_DIR.
print_browser_steps() {
  local browser folder
  SHOWN=0
  for browser in "${SELECTED[@]}"; do
    browser_info "$browser"
    if [[ $browser != firefox ]]; then
      printf '  %-8s %s → modalità sviluppatore → carica %s come estensione decompressa\n' \
        "$BROWSER_LABEL" "$BROWSER_PAGE" "$EXTENSION_DIR"
      SHOWN=1
    elif [[ -f $REPO_DIR/packaging/firefox/manifest.overlay.json ]]; then
      # In the repository the manifest is the Chromium one; bundles ship Firefox's.
      printf '  %-8s crea il pacchetto con «python3 tools/build-dist.py» e carica quello per Firefox da dist/ (vedi README)\n' \
        "$BROWSER_LABEL"
    else
      folder=$EXTENSION_DIR SHOWN=1
      if ((EXTENSION_KEPT)); then folder=$SOURCE_EXTENSION_DIR SHOWN=0; fi
      printf '  %-8s %s → «Carica componente aggiuntivo temporaneo…» → %s/manifest.json\n' \
        "$BROWSER_LABEL" "$BROWSER_PAGE" "$folder"
      if ((UPDATE && !MOVED)); then
        # A signed .xpi does not come from the folder: «Ricarica» cannot update it.
        printf "  %-8s con l'XPI firmato: firma e installa l'XPI nuovo di questo pacchetto (vedi LEGGIMI.md)\n" ""
      else
        printf "  %-8s per tenerla anche dopo il riavvio installa l'XPI firmato (vedi LEGGIMI.md)\n" ""
      fi
    fi
  done
}

print_next_steps() {
  local browser chromium=0 bundle=0 restart
  for browser in "${SELECTED[@]}"; do
    if [[ $browser != firefox ]]; then chromium=1; fi
  done
  if [[ -f $REPO_DIR/install/browser ]]; then bundle=1; fi
  if ((EXTENSION_KEPT)); then
    printf "\nFatto. Ora carica l'estensione:\n"
  elif ((MOVED)); then
    printf "\nFatto. Da questa versione il browser carica Nagare da una cartella fissa, %s.\n" "$EXTENSION_DIR"
    printf "Togli la Nagare caricata finora dalla pagina delle estensioni e carica questa:\n"
  elif ((UPDATE)); then
    printf '\nFatto. Estensione aggiornata in %s.\n' "$EXTENSION_DIR"
    printf "Se Nagare è già caricata da lì, premi «Ricarica» nel popup; altrimenti caricala:\n"
  else
    printf "\nFatto. Ora carica l'estensione:\n"
  fi
  print_browser_steps
  if ((${#RESTART[@]})); then
    restart=${RESTART[*]}
    printf 'Chiudi e riapri prima %s Flatpak: il permesso di lettura vale dal prossimo avvio.\n' "${restart// /, }"
  fi
  if ((EXTENSION_KEPT || (UPDATE && !MOVED))); then return 0; fi
  if ((SHOWN)); then
    printf "La cartella è nascosta: nella finestra di scelta premi Ctrl+H oppure scrivi il percorso.\n"
  fi
  if ((bundle)); then
    printf "\nPer aggiornare in futuro basta estrarre il nuovo pacchetto, eseguire il suo install/install.sh"
  else
    printf '\nPer aggiornare in futuro basta «git pull», rieseguire install/install.sh'
  fi
  if ((chromium)); then
    printf " e premere «Ricarica» nel popup di Nagare.\n"
  else
    printf " e installare l'XPI nuovo, firmato.\n"
  fi
  if ((bundle && chromium)); then
    printf 'Questa cartella (%s) ora si può cancellare: per disinstallare basta install/uninstall.sh di un pacchetto di Nagare.\n' \
      "$(tilde "$REPO_DIR")"
  fi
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

  check_source
  prepare_data_dir
  if [[ -d $EXTENSION_DIR ]]; then UPDATE=1; fi
  # An older installation without the extension folder loaded it from elsewhere.
  if ((!UPDATE)) && [[ -e $HOST_DIR ]]; then MOVED=1; fi

  # yt-dlp does the downloads; deno runs the JavaScript that YouTube requires.
  ensure_tool yt-dlp "Nagare non potrà scaricare nulla"
  ensure_tool deno "YouTube potrebbe non funzionare"
  install_host
  install_extension
  write_config
  for browser in "${SELECTED[@]}"; do configure_browser "$browser"; done
  install_units
  if ((OLD_GRANTS)); then MOVED=1; fi
  print_next_steps
}

main "$@"
