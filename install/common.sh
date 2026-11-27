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
BIN_DIR=$DATA_DIR/bin
CONFIG_FILE=$CONFIG_HOME/nagare/host.json
UNIT_DIR=$CONFIG_HOME/systemd/user
EXTENSION_DIR=$REPO_DIR/extension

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
