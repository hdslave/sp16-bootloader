#!/bin/sh
# All tests of the launcher on this PC:  tests/run.sh [FOLDER FOR THE BUILD]
# test_session.py needs root for a mount namespace of its own, and so do the tests on a real FAT32 stick in the other two.
# Elsewhere they are skipped, and say so.
# One after the other: the menu ends every process that is named like the unit's own software, those of test_session.py, too.
set -e
here=$(cd "$(dirname "$0")" && pwd)
out=${1:-$(mktemp -d)}
export ASAN_OPTIONS=detect_leaks=0
export SANITIZE="-fsanitize=address,undefined -fno-sanitize-recover=undefined"
if [ "$(id -u)" = 0 ]; then root=
elif sudo -n true 2>/dev/null; then root="sudo -E"
else root=no; fi
# shellcheck disable=SC2086
as_root() { if [ "$root" = no ]; then "$@"; else $root "$@"; fi; }
"$here/../build.sh" host "$out/bootmenu"
SANITIZE="" "$here/../build.sh" host "$out/plain" # as in README.md: the compiler finds other faults without them
"${CC:-gcc}" -std=gnu99 -Wall -I"$here/../src" "$here/test-panel.c" -o "$out/test-panel" -lpthread
"$out/test-panel"
"${CC:-gcc}" -std=gnu99 -D_GNU_SOURCE -Wall $SANITIZE -I"$here/../src" "$here/test-screen.c" -o "$out/test-screen"
"$out/test-screen"
"${CC:-gcc}" -std=gnu99 -D_GNU_SOURCE -Wall $SANITIZE "$here/test-vhs.c" -o "$out/test-vhs" -lm
"$out/test-vhs"
as_root python3 "$here/test_updates.py" "$out/bootmenu"
as_root python3 "$here/test_menu.py" "$out/bootmenu"
python3 "$here/test_wait.py" "$out/bootmenu"
python3 "$here/test_table.py" "$out/bootmenu"
python3 "$here/test_image.py"
if [ "$root" = no ]; then echo "SKIPPED test_session.py: it needs root"
else as_root python3 "$here/test_session.py" "$out/bootmenu"; fi
