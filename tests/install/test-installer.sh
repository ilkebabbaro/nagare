#!/usr/bin/env bash
# Tests install/install.sh and install/uninstall.sh in throwaway fake homes, never the real one:
# HOME and every XDG_* point into a temporary folder and NAGARE_SKIP_SYSTEM=1 prints the systemctl
# and flatpak commands that change something instead of running them. Fake Flatpak grants are
# written as override files, which `flatpak override --show` reads (so flatpak must be installed).
#
#   bash tests/install/test-installer.sh        (exit status 0 when every check passes)
set -uo pipefail

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
RUN=$(mktemp -d "${TMPDIR:-/tmp}/nagare-installer-test.XXXXXX")
trap 'rm -rf "$RUN"' EXIT
command -v flatpak >/dev/null || { echo "flatpak is needed to read the fake grants" >&2; exit 2; }
mkdir -p "$RUN/fakebin"
for tool in ffmpeg ffprobe; do printf '#!/bin/sh\nexit 0\n' >"$RUN/fakebin/$tool"; chmod +x "$RUN/fakebin/$tool"; done

FAILS=0
pass() { printf 'PASS %s\n' "$1"; }
fail() { printf 'FAIL %s\n' "$1"; FAILS=$((FAILS + 1)); }
check() { # DESCRIPTION COMMAND...
  local what=$1; shift
  if "$@"; then pass "$what"; else fail "$what"; fi
}
has() { grep -Fq -- "$2" "$1"; }
lacks() { ! grep -Fq -- "$2" "$1"; }

# Runs a script with HOME and every XDG_* in the fake home H.
in_home() { # H SCRIPT ARGS...
  local h=$1; shift
  env -i PATH="$RUN/fakebin:/usr/bin:/bin" LANG=C.UTF-8 TERM=dumb \
    HOME="$h" XDG_CONFIG_HOME="$h/.config" XDG_DATA_HOME="$h/.local/share" \
    XDG_CACHE_HOME="$h/.cache" XDG_STATE_HOME="$h/.local/state" XDG_RUNTIME_DIR="$h/run" \
    XDG_DATA_DIRS="$h/xdg-data-dirs" XDG_CONFIG_DIRS="$h/xdg-config-dirs" \
    NAGARE_SKIP_SYSTEM=1 bash "$@"
}

overrides() { printf '%s/.local/share/flatpak/overrides/%s' "$1" "$2"; }
set_override() { # H APP LINE
  mkdir -p "$(dirname "$(overrides "$1" "$2")")"
  printf '[Context]\nfilesystems=%s\n' "$3" >"$(overrides "$1" "$2")"
}

# The installed copy equals SOURCE, files 0644 or 0755, folders 0755, nothing writable by others.
check_tree() { # H SOURCE LABEL
  local ext=$1/.local/share/nagare/extension
  check "$3: copy equals source" diff -r "$2" "$ext"
  check "$3: no file writable by group/others" test -z "$(find "$ext" -perm /022)"
  check "$3: folders 0755" test -z "$(find "$ext" -type d ! -perm 0755)"
  check "$3: files readable by all" test -z "$(find "$ext" -type f ! -perm -0444)"
  check "$3: no staging leftovers" test -z "$(find "$1/.local/share/nagare" -maxdepth 1 -name '.install.*')"
}

# After uninstall nothing of Nagare is left: only the fake flatpak overrides remain.
check_clean() { # H LABEL
  local left
  left=$(find "$1" -mindepth 1 ! -path "$1/.local/share/flatpak*" ! -path "$1/.local/share" ! -path "$1/.local" \
    ! -path "$1/old*" ! -path "$1/other*")
  check "$2: uninstall leaves nothing" test -z "$left"
  [[ -z $left ]] || printf '  left: %s\n' $left
}

echo "== A: repository, upgrade from 1.1 (old grants), then update, then uninstall"
H=$RUN/home-a
mkdir -p "$H/.local/share/nagare/host" "$H/old-bundle/extension" "$H/other/extension"
echo old >"$H/.local/share/nagare/host/nagare-host"
cp "$REPO/extension/manifest.json" "$H/old-bundle/extension/"          # an old Nagare bundle
printf '{"name":"altra","version":"1"}\n' >"$H/other/extension/manifest.json"  # someone else's
set_override "$H" com.opera.Opera "$REPO/extension:ro;$H/old-bundle/extension:ro;$H/other/extension:ro;/unrelated:ro;!/negated/extension;$H/gone/extension:ro;"
in_home "$H" "$REPO/install/install.sh" --browser opera,firefox --target all --yes --no-deps >"$RUN/a1.out" 2>&1
check "A1 exit 0" test $? -eq 0
O=$RUN/a1.out; EXT=$H/.local/share/nagare/extension
check_tree "$H" "$REPO/extension" A1
check "A1 grants fixed folder" has "$O" "\$ flatpak override --user --filesystem=$EXT:ro com.opera.Opera"
check "A1 removes repo grant" has "$O" "\$ flatpak override --user --nofilesystem=$REPO/extension com.opera.Opera"
check "A1 removes old bundle grant" has "$O" "--nofilesystem=$H/old-bundle/extension com.opera.Opera"
check "A1 keeps someone else's grant" lacks "$O" "--nofilesystem=$H/other/extension"
check "A1 keeps unrelated grant" lacks "$O" "--nofilesystem=/unrelated"
check "A1 warns about vanished grant" has "$O" "--nofilesystem=$H/gone/extension com.opera.Opera"
check "A1 moved message" has "$O" "cartella fissa, $EXT"
check "A1 load line" has "$O" "carica $EXT come estensione decompressa"
check "A1 future updates" has "$O" "«git pull»"
check "A1 restart Flatpak" has "$O" "Chiudi e riapri prima Opera, Firefox Flatpak"
check "A1 repo Firefox line" has "$O" "crea il pacchetto"
check "A1 no delete hint in repo" lacks "$O" "ora si può cancellare"
INODE=$(stat -c %i "$EXT")

# The grant now exists for real; a stray file, a changed file and a stale staging folder.
set_override "$H" com.opera.Opera "$EXT:ro;!$REPO/extension;!$H/old-bundle/extension;$H/other/extension:ro;"
set_override "$H" org.mozilla.firefox "$EXT:ro;"
echo stray >"$EXT/stray.js"; mkdir -p "$EXT/oldfolder"; echo x >"$EXT/oldfolder/x"
echo changed >"$EXT/manifest.json"
mkdir -p "$H/.local/share/nagare/.install.abcdef/extension"
in_home "$H" "$REPO/install/install.sh" --browser opera,firefox --target all --yes --no-deps >"$RUN/a2.out" 2>&1
check "A2 exit 0" test $? -eq 0
O=$RUN/a2.out
check_tree "$H" "$REPO/extension" A2
check "A2 same folder inode" test "$(stat -c %i "$EXT")" = "$INODE"
check "A2 no new grant" lacks "$O" "--filesystem="
check "A2 no removal" lacks "$O" "--nofilesystem"
check "A2 already granted" has "$O" "può già leggere"
check "A2 update message" has "$O" "premi «Ricarica» nel popup"
check "A2 no moved message" lacks "$O" "cartella fissa"
check "A2 no restart" lacks "$O" "Chiudi e riapri"

set_override "$H" com.opera.Opera "$EXT:ro;$REPO/extension:ro;$H/other/extension:ro;"
in_home "$H" "$REPO/install/uninstall.sh" >"$RUN/a3.out" 2>&1
check "A3 exit 0" test $? -eq 0
O=$RUN/a3.out
check "A3 removes fixed grant" has "$O" "--nofilesystem=$EXT com.opera.Opera"
check "A3 removes old grant" has "$O" "--nofilesystem=$REPO/extension com.opera.Opera"
check "A3 removes firefox grant" has "$O" "--nofilesystem=$EXT org.mozilla.firefox"
check "A3 keeps other grant" lacks "$O" "--nofilesystem=$H/other/extension"
check_clean "$H" A3

echo "== B: bundles"
DIST=$RUN/dist
python3 "$REPO/tools/build-dist.py" --out "$DIST" >/dev/null || fail "build-dist"
SUMS1=$(cd "$DIST" && sha256sum ./*)
python3 "$REPO/tools/build-dist.py" --out "$DIST" >/dev/null
check "B reproducible archives" test "$SUMS1" = "$(cd "$DIST" && sha256sum ./*)"
VERSION=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["version"])' "$REPO/extension/manifest.json")
mkdir -p "$RUN/bundles"
for b in opera firefox; do tar -xzf "$DIST/nagare-$VERSION-$b.tar.gz" -C "$RUN/bundles"; done
OB=$RUN/bundles/nagare-$VERSION-opera; FB=$RUN/bundles/nagare-$VERSION-firefox
# The LEGGIMI shows the folder literally, with its "~".
# shellcheck disable=SC2088
check "B LEGGIMI points at the fixed folder" has "$OB/LEGGIMI.md" "~/.local/share/nagare/extension"
# shellcheck disable=SC2088
check "B Firefox LEGGIMI" has "$FB/LEGGIMI.md" "~/.local/share/nagare/extension/manifest.json"

H=$RUN/home-b
mkdir -p "$H"
in_home "$H" "$OB/install/install.sh" --target native --yes --no-deps >"$RUN/b1.out" 2>&1
check "B1 exit 0" test $? -eq 0
O=$RUN/b1.out; EXT=$H/.local/share/nagare/extension
check_tree "$H" "$OB/extension" B1
check "B1 fresh message" has "$O" "Ora carica l'estensione"
check "B1 future updates" has "$O" "estrarre il nuovo pacchetto"
check "B1 delete hint" has "$O" "ora si può cancellare"
check "B1 no flatpak" lacks "$O" "flatpak override"
in_home "$H" "$OB/install/install.sh" --target native --yes --no-deps >"$RUN/b2.out" 2>&1
check "B2 exit 0" test $? -eq 0
check_tree "$H" "$OB/extension" B2
check "B2 update message" has "$RUN/b2.out" "premi «Ricarica» nel popup"
in_home "$H" "$FB/install/install.sh" --target native --yes --no-deps >"$RUN/b3.out" 2>&1
check "B3 exit 0" test $? -eq 0
check "B3 Chromium copy kept" diff -r "$OB/extension" "$EXT"
check "B3 warns" has "$RUN/b3.out" "resta quella per Opera"
check "B3 temporary load from bundle" has "$RUN/b3.out" "$FB/extension/manifest.json"
check "B3 no update message" lacks "$RUN/b3.out" "Estensione aggiornata"
check "B3 no Ricarica" lacks "$RUN/b3.out" "Ricarica"
in_home "$H" "$FB/install/uninstall.sh" >"$RUN/b4.out" 2>&1
check "B4 exit 0" test $? -eq 0
check_clean "$H" B4

echo "== D: Firefox bundle alone"
H=$RUN/home-d
mkdir -p "$H"
in_home "$H" "$FB/install/install.sh" --target flatpak --yes --no-deps >"$RUN/d1.out" 2>&1
check "D1 exit 0" test $? -eq 0
EXT=$H/.local/share/nagare/extension
check_tree "$H" "$FB/extension" D1
check "D1 temporary load from fixed folder" has "$RUN/d1.out" "$EXT/manifest.json"
check "D1 no Ricarica promise" lacks "$RUN/d1.out" "Ricarica"
check "D1 xpi update" has "$RUN/d1.out" "installare l'XPI nuovo"
check "D1 grant" has "$RUN/d1.out" "--filesystem=$EXT:ro org.mozilla.firefox"
in_home "$H" "$FB/install/install.sh" --target flatpak --yes --no-deps >"$RUN/d2.out" 2>&1
check "D2 xpi line" has "$RUN/d2.out" "firma e installa l'XPI nuovo"
in_home "$H" "$FB/install/uninstall.sh" >"$RUN/d3.out" 2>&1
check_clean "$H" D3

echo "== C: refuses a copy inside ~/.local/share/nagare"
H=$RUN/home-c
mkdir -p "$H/.local/share/nagare"
tar -xzf "$DIST/nagare-$VERSION-opera.tar.gz" -C "$H/.local/share/nagare"
in_home "$H" "$H/.local/share/nagare/nagare-$VERSION-opera/install/install.sh" --target native --yes --no-deps >"$RUN/c1.out" 2>&1
check "C1 refused" test $? -eq 1
check "C1 message" has "$RUN/c1.out" "la cartella che l'installer gestisce"
check "C1 nothing installed" test ! -e "$H/.local/share/nagare/extension"

printf '\n%s failure(s)\n' "$FAILS"
exit $((FAILS > 0))
