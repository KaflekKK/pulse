#!/usr/bin/env bash
# Kopiuje Pulse do katalogu docelowego (wspólne dla .deb i Archa)
#   stage.sh <DESTDIR>
set -euo pipefail
SRC="$(cd "$(dirname "$0")/../.." && pwd)"
D="$1"
install -d "$D/opt/pulse-music"
cp -r "$SRC"/{app.py,pulse.py,discord_rpc.py,static,assets} "$D/opt/pulse-music/"
find "$D/opt/pulse-music" -name '__pycache__' -prune -exec rm -rf {} +
install -Dm755 "$SRC/packaging/linux/pulse-music"         "$D/usr/bin/pulse-music"
install -Dm644 "$SRC/packaging/linux/pulse-music.desktop" "$D/usr/share/applications/pulse-music.desktop"
install -Dm644 "$SRC/assets/pulse-256.png" "$D/usr/share/icons/hicolor/256x256/apps/pulse-music.png"
install -Dm644 "$SRC/assets/pulse-512.png" "$D/usr/share/icons/hicolor/512x512/apps/pulse-music.png"
install -Dm644 "$SRC/assets/pulse.svg"     "$D/usr/share/icons/hicolor/scalable/apps/pulse-music.svg"
