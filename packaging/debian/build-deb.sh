#!/usr/bin/env bash
# Buduje paczkę .deb (Debian 11/12/13, Ubuntu 22.04+, Mint, Pop!_OS...)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
VER="$(grep -oP 'VERSION = "\K[^"]+' "$ROOT/app.py")"
BUILD="$(mktemp -d)"
bash "$ROOT/packaging/linux/stage.sh" "$BUILD"
install -d "$BUILD/DEBIAN"
SIZE="$(du -sk "$BUILD" | cut -f1)"
cat > "$BUILD/DEBIAN/control" <<CTRL
Package: pulse-music
Version: $VER
Section: sound
Priority: optional
Architecture: all
Installed-Size: $SIZE
Maintainer: Kaflek <kaflek@kaflek.pl>
Depends: python3 (>= 3.9), python3-flask, python3-mutagen, python3-gi, gir1.2-gtk-3.0, gir1.2-webkit2-4.1 | gir1.2-webkit2-4.0, gstreamer1.0-plugins-good, gstreamer1.0-libav, yt-dlp
Description: Pulse - wlasny Spotify bez reklam
 Odtwarzacz muzyki: pobieranie z YouTube, wlasne pliki mp3/ogg/flac,
 playlisty, teksty piosenek i Discord Rich Presence.
CTRL
cat > "$BUILD/DEBIAN/postinst" <<'POST'
#!/bin/sh
set -e
command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true
command -v update-desktop-database >/dev/null && update-desktop-database -q /usr/share/applications || true
POST
chmod 755 "$BUILD/DEBIAN/postinst"
mkdir -p "$ROOT/dist"
OUT="$ROOT/dist/pulse-music_${VER}_all.deb"
dpkg-deb --root-owner-group --build "$BUILD" "$OUT" >/dev/null
rm -rf "$BUILD"
echo "$OUT"
