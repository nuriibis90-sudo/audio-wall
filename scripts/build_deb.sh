#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"

if ! command -v dpkg-deb >/dev/null 2>&1; then
    echo "Hata: dpkg-deb bulunamadı (Debian/Ubuntu/Mint sistemi gerekir)."
    exit 1
fi

VERSION="$(python3 -c 'import tomllib, pathlib; print(tomllib.loads(pathlib.Path("'"$ROOT_DIR"'/pyproject.toml").read_text())["project"]["version"])')"
PKG_NAME="audio-wall"
STAGE="$ROOT_DIR/build/${PKG_NAME}_${VERSION}_all"
OUT="$ROOT_DIR/dist/${PKG_NAME}_${VERSION}_all.deb"

rm -rf "$STAGE"
mkdir -p "$ROOT_DIR/dist" \
         "$STAGE/DEBIAN" \
         "$STAGE/opt/audio-wall" \
         "$STAGE/usr/bin" \
         "$STAGE/usr/share/applications" \
         "$STAGE/usr/share/icons/hicolor/scalable/apps"

cp -r "$ROOT_DIR/src" "$STAGE/opt/audio-wall/src"
cp -r "$ROOT_DIR/assets" "$STAGE/opt/audio-wall/assets"
cp "$ROOT_DIR/requirements.txt" "$STAGE/opt/audio-wall/requirements.txt"
cp "$ROOT_DIR/pyproject.toml" "$STAGE/opt/audio-wall/pyproject.toml"
cp "$ROOT_DIR/config.example.toml" "$STAGE/opt/audio-wall/config.example.toml"
cp "$ROOT_DIR/assets/audio-wall.svg" "$STAGE/usr/share/icons/hicolor/scalable/apps/audio-wall.svg"

cat << 'EOF_USRBIN' > "$STAGE/usr/bin/audio-wall"
#!/usr/bin/env bash
export PYTHONPATH="/opt/audio-wall/src${PYTHONPATH:+:$PYTHONPATH}"
exec /opt/audio-wall/.venv/bin/python -m audio_wall "$@"
EOF_USRBIN
chmod 0755 "$STAGE/usr/bin/audio-wall"

cat << 'EOF_DEB_DESK' > "$STAGE/usr/share/applications/audio-wall.desktop"
[Desktop Entry]
Type=Application
Name=Audio Wall
Comment=Müziğe duyarlı çoklu monitör kenar ışığı
Exec=/usr/bin/audio-wall
Icon=audio-wall
Terminal=false
Categories=AudioVideo;Graphics;
StartupNotify=false
Actions=MusicMode;SettingsWindow;DesktopMode;OverlayMode;StopApp;

[Desktop Action MusicMode]
Name=Müzik Modu
Exec=/usr/bin/audio-wall --music

[Desktop Action SettingsWindow]
Name=Ayarlar Penceresi
Exec=/usr/bin/audio-wall --settings

[Desktop Action DesktopMode]
Name=Duvar Kağıdı Modu
Exec=/usr/bin/audio-wall --mode desktop

[Desktop Action OverlayMode]
Name=Overlay (Ambilight) Modu
Exec=/usr/bin/audio-wall --mode overlay

[Desktop Action StopApp]
Name=Durdur
Exec=/usr/bin/audio-wall --stop
EOF_DEB_DESK

cat << 'EOF_DEB_SDESK' > "$STAGE/usr/share/applications/audio-wall-settings.desktop"
[Desktop Entry]
Type=Application
Name=Audio Wall Ayarları
Comment=Monitör seçimi, mod ve görünüm ayarları
Exec=/usr/bin/audio-wall --settings
Icon=audio-wall
Terminal=false
Categories=AudioVideo;Settings;
StartupNotify=false
EOF_DEB_SDESK

cat << 'EOF_DEB_MDESK' > "$STAGE/usr/share/applications/audio-wall-music.desktop"
[Desktop Entry]
Type=Application
Name=Audio Wall Müzik Modu
Comment=Senkronize şarkı sözleri, albüm kapağı ve kenar ışığı
Exec=/usr/bin/audio-wall --music
Icon=audio-wall
Terminal=false
Categories=AudioVideo;Audio;Player;
StartupNotify=false
EOF_DEB_MDESK

cat << EOF_CTRL > "$STAGE/DEBIAN/control"
Package: ${PKG_NAME}
Version: ${VERSION}
Section: graphics
Priority: optional
Architecture: all
Depends: python3 (>= 3.11), python3-venv, python3-tk, python3-gi, gir1.2-gtk-3.0, gir1.2-webkit2-4.1 | gir1.2-webkit2-4.0, pulseaudio-utils, playerctl, libgl1, libglfw3, x11-utils
Maintainer: Nuri Baran İbiş
Description: Music-reactive multi-monitor edge glow wallpaper for Linux X11
 Captures system audio via PipeWire/PulseAudio loopback and extracts
 dominant colors from MPRIS players (such as Spotify) to render smooth
 GLSL edge glow waves across selected monitors, including a settings GUI
 and an animated synced-lyrics Music Mode window powered by LRCLIB.
EOF_CTRL

cat << 'EOF_POSTINST' > "$STAGE/DEBIAN/postinst"
#!/usr/bin/env bash
set -e
if [ "$1" = "configure" ]; then
    APP_DIR="/opt/audio-wall"
    if [ ! -d "$APP_DIR/.venv" ]; then
        python3 -m venv "$APP_DIR/.venv"
    fi
    "$APP_DIR/.venv/bin/pip" install --no-cache-dir -r "$APP_DIR/requirements.txt"
    command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database /usr/share/applications || true
    command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -f -t /usr/share/icons/hicolor || true
fi
EOF_POSTINST

cat << 'EOF_POSTRM' > "$STAGE/DEBIAN/postrm"
#!/usr/bin/env bash
set -e
if [ "$1" = "remove" ] || [ "$1" = "purge" ]; then
    rm -rf /opt/audio-wall/.venv
    find /opt/audio-wall -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true
    command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database /usr/share/applications || true
fi
EOF_POSTRM

chmod 0755 "$STAGE/DEBIAN" "$STAGE/DEBIAN/postinst" "$STAGE/DEBIAN/postrm"

dpkg-deb --build --root-owner-group "$STAGE" "$OUT"
echo ""
echo ".deb paketi hazır: $OUT"
