#!/usr/bin/env bash
# Instalator Pulse dla Linuxa: sam wykrywa Arch / Debian / Ubuntu
set -euo pipefail
cd "$(dirname "$0")"
if command -v pacman >/dev/null 2>&1; then
  echo "==> Arch Linux – buduję paczkę pacmana"
  sudo pacman -S --needed --noconfirm base-devel
  (cd packaging/arch && makepkg -sif --noconfirm)
elif command -v apt-get >/dev/null 2>&1; then
  echo "==> Debian/Ubuntu – buduję paczkę .deb"
  DEB="$(bash packaging/debian/build-deb.sh)"
  sudo apt-get update
  sudo apt-get install -y "$DEB"
else
  echo "Nieobsługiwana dystrybucja. Odpal ręcznie: python3 pulse.py"; exit 1
fi
echo
echo "✅ Gotowe! Pulse jest w menu aplikacji (albo wpisz: pulse-music)"
