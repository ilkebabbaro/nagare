#!/usr/bin/env bash
# Removes everything install/install.sh created, for every browser. Downloaded
# and converted media stay where they are.
#
# Development aid: NAGARE_SKIP_SYSTEM=1 prints the systemctl and flatpak commands
# that change the system instead of running them (see install.sh).
set -euo pipefail

REPO_DIR=$(realpath "$(dirname "${BASH_SOURCE[0]}")/..")
# shellcheck source=install/common.sh
source "$REPO_DIR/install/common.sh"

usage() {
  cat <<'EOF'
Uso: install/uninstall.sh

Rimuove Nagare da tutti i browser: componente locale, estensione copiata,
manifest, relay, unità systemd, permessi Flatpak, strumenti privati e
configurazione. I file scaricati restano dove sono.
EOF
}

# Stopping the socket also removes every nagare.sock (RemoveOnStop=yes).
remove_units() {
  [[ -e $UNIT_DIR/nagare-host.socket ]] || return 0
  system systemctl --user --quiet disable --now nagare-host.socket
  rm -f "$UNIT_DIR/nagare-host.socket" "$UNIT_DIR/nagare-host@.service"
  system systemctl --user daemon-reload
  ok "Unità systemd rimosse"
}

remove_manifests() { # FOLDER...
  local dir
  for dir in "$@"; do
    if [[ -e $dir/$HOST_NAME.json ]]; then
      rm -f "$dir/$HOST_NAME.json"
      ok "Manifest rimosso: $(tilde "$dir")/$HOST_NAME.json"
    fi
  done
}

# The remove_* steps below read the browser_info of the current browser.
remove_relay() {
  local relay
  relay=$(relay_dir "$FLATPAK_APP")
  if [[ -e $relay ]]; then
    rm -rf "$relay"
    ok "Relay rimosso: $(tilde "$relay")"
  fi
}

# Removes Nagare's own grants only: the one on EXTENSION_DIR and the one Nagare 1.1
# made on the folder it was run from. flatpak records each as a negated entry.
remove_extension_access() {
  local folder folders
  command -v flatpak >/dev/null || return 0
  mapfile -t folders < <(old_extension_grants "$FLATPAK_APP")
  if has_read_only_grant "$FLATPAK_APP" "$EXTENSION_DIR"; then folders+=("$EXTENSION_DIR"); fi
  for folder in "${folders[@]}"; do
    system flatpak override --user "--nofilesystem=$folder" "$FLATPAK_APP"
    ok "$BROWSER_LABEL Flatpak non legge più $folder"
  done
}

remove_browser() { # BROWSER
  browser_info "$1"
  remove_manifests "${NATIVE_HOST_DIRS[@]}" "${FLATPAK_HOST_DIRS[@]}"
  remove_relay
  remove_extension_access
}

remove_files() {
  rm -rf "$DATA_DIR" "${CONFIG_FILE%/*}" "$CACHE_HOME/nagare"
  ok "Rimossi componente locale, estensione, strumenti privati, configurazione e cache"
}

# Removes FOLDER and then each parent left empty, up to HOME. rmdir refuses
# anything that still has content.
prune_empty() { # FOLDER
  local dir=$1
  while [[ $dir == "$HOME"/* ]]; do
    if [[ -d $dir ]]; then rmdir "$dir" 2>/dev/null || return 0; fi
    dir=${dir%/*}
  done
}

# install.sh creates folders for browsers that may never have run: drop the ones
# now empty.
prune_folders() {
  local browser dir
  for browser in "${BROWSERS[@]}"; do
    browser_info "$browser"
    for dir in "${NATIVE_HOST_DIRS[@]}" "${FLATPAK_HOST_DIRS[@]}" "$(relay_dir "$FLATPAK_APP")"; do
      prune_empty "$dir"
    done
  done
  prune_empty "$UNIT_DIR"
}

main() {
  local browser
  case ${1:-} in
    "") ;;
    --help) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
  esac
  remove_units
  for browser in "${BROWSERS[@]}"; do remove_browser "$browser"; done
  remove_files
  prune_folders
  cat <<'EOF'

Nagare è stato rimosso da tutti i browser; i file scaricati e convertiti restano dove sono.
Togli anche l'estensione dalla pagina delle estensioni di ogni browser.
EOF
}

main "$@"
