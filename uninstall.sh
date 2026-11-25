#!/usr/bin/env bash
# Usuwa Pulse (Twoja muzyka w ~/.local/share/pulse zostaje)
if command -v pacman >/dev/null 2>&1; then sudo pacman -R pulse-music
else sudo apt-get remove -y pulse-music; fi
