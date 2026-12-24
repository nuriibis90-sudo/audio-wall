#!/usr/bin/env bash
set -euo pipefail

if [ -x "$HOME/.local/bin/audio-wall" ]; then
    "$HOME/.local/bin/audio-wall" --stop || true
fi

rm -rf "$HOME/.local/share/audio-wall"
rm -f "$HOME/.local/bin/audio-wall"
rm -f "$HOME/.local/share/applications/audio-wall.desktop"
rm -f "$HOME/.local/share/applications/audio-wall-settings.desktop"
rm -f "$HOME/.local/share/applications/audio-wall-music.desktop"
rm -f "$HOME/.config/autostart/audio-wall.desktop"
rm -f "$HOME/.local/share/icons/hicolor/scalable/apps/audio-wall.svg"

if [ "${1:-}" = "--purge" ]; then
    rm -rf "$HOME/.config/audio-wall"
    echo "audio-wall ve ayar dosyaları tamamen kaldırıldı."
else
    echo "audio-wall kaldırıldı (ayarların ~/.config/audio-wall/ altında korundu; silmek için --purge ekle)."
fi
