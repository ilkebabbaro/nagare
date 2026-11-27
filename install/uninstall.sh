#!/usr/bin/env bash
# Removes everything install/install.sh created. Downloaded and converted media
# stay where they are.
#
# Development aid: NAGARE_SKIP_SYSTEM=1 prints the systemctl and flatpak commands
# that change the system instead of running them (see install.sh).
set -euo pipefail

REPO_DIR=$(realpath "$(dirname "${BASH_SOURCE[0]}")/..")
HOST_NAME=com.nagare.host
FLATPAK_APP=com.opera.Opera

CONFIG_HOME=${XDG_CONFIG_HOME:-$HOME/.config}
DATA_DIR=${XDG_DATA_HOME:-$HOME/.local/share}/nagare
CACHE_DIR=${XDG_CACHE_HOME:-$HOME/.cache}/nagare
UNIT_DIR=$CONFIG_HOME/systemd/user
FLATPAK_HOME=$HOME/.var/app/$FLATPAK_APP
EXTENSION_DIR=$REPO_DIR/extension

# Every profile install.sh may have written a manifest into, native and Flatpak.
PROFILES=(
  "$CONFIG_HOME/opera" "$CONFIG_HOME/opera-beta" "$CONFIG_HOME/opera-developer"
  "$CONFIG_HOME/google-chrome"
  "$FLATPAK_HOME/config/opera" "$FLATPAK_HOME/config/google-chrome"
)

usage() {
  cat <<'EOF'
Uso: install/uninstall.sh

Rimuove il componente locale di Nagare, i manifest, le unità systemd, gli
strumenti privati e la configurazione. I file scaricati restano dove sono.
EOF
}

ok() { printf '✓ %s\n' "$1"; }

# Shortens a path for display.
tilde() { printf '%s' "${1/#"$HOME/"/"~/"}"; }

# Prints a command that changes the system exactly as a shell reads it, then runs it.
system() {
  printf '  $'
  printf ' %q' "$@"
  printf '\n'
  if [[ ${NAGARE_SKIP_SYSTEM:-} != 1 ]]; then "$@"; fi
}

# Stopping the socket also removes nagare.sock (RemoveOnStop=yes).
remove_units() {
  [[ -e $UNIT_DIR/nagare-host.socket ]] || return 0
  system systemctl --user --quiet disable --now nagare-host.socket
  rm -f "$UNIT_DIR/nagare-host.socket" "$UNIT_DIR/nagare-host@.service"
  system systemctl --user daemon-reload
  ok "Unità systemd rimosse"
}

remove_manifests() {
  local profile manifest
  for profile in "${PROFILES[@]}"; do
    manifest=$profile/NativeMessagingHosts/$HOST_NAME.json
    if [[ -e $manifest ]]; then
      rm -f "$manifest"
      ok "Manifest rimosso: $(tilde "$manifest")"
    fi
  done
}

# Removes Nagare's own grant only; flatpak records it as a negated entry.
remove_extension_access() {
  local overrides
  command -v flatpak >/dev/null || return 0
  overrides=$(flatpak override --user --show "$FLATPAK_APP" 2>/dev/null) || return 0
  [[ $overrides == *"$EXTENSION_DIR:ro"* ]] || return 0
  system flatpak override --user "--nofilesystem=$EXTENSION_DIR" "$FLATPAK_APP"
  ok "Opera Flatpak non legge più $EXTENSION_DIR"
}

remove_files() {
  rm -rf "$DATA_DIR" "$CONFIG_HOME/nagare" "$CACHE_DIR" "$FLATPAK_HOME/data/nagare"
  ok "Rimossi componente locale, relay, strumenti privati, configurazione e cache"
}

# Folders install.sh created where nothing else lives (a browser that never ran,
# no other Flatpak app or user unit) are now empty: drop them. rmdir refuses
# anything that still has content.
remove_empty_dirs() {
  local profile
  for profile in "${PROFILES[@]}"; do
    rmdir "$profile/NativeMessagingHosts" "$profile" 2>/dev/null || true
  done
  rmdir "$FLATPAK_HOME/config" "$FLATPAK_HOME/data" "$FLATPAK_HOME" "$HOME/.var/app" "$HOME/.var" \
    "$UNIT_DIR" "${UNIT_DIR%/*}" 2>/dev/null || true
}

main() {
  case ${1:-} in
    "") ;;
    --help) usage; exit 0 ;;
    *) usage >&2; exit 2 ;;
  esac
  remove_units
  remove_manifests
  remove_extension_access
  remove_files
  remove_empty_dirs
  cat <<'EOF'

Nagare è stato rimosso; i file scaricati e convertiti restano dove sono.
Togli anche l'estensione da opera://extensions.
EOF
}

main "$@"
