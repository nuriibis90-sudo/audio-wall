#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$HOME/.local/share/audio-wall"
BIN_DIR="$HOME/.local/bin"
APPS_DIR="$HOME/.local/share/applications"
ICON_DIR="$HOME/.local/share/icons/hicolor/scalable/apps"
CONFIG_DIR="$HOME/.config/audio-wall"
AUTOSTART_DIR="$HOME/.config/autostart"
ENABLE_AUTOSTART=0

for arg in "$@"; do
    case "$arg" in
        --autostart) ENABLE_AUTOSTART=1 ;;
        *) echo "Bilinmeyen seçenek: $arg (kullanım: ./install.sh [--autostart])"; exit 1 ;;
    esac
done

MISSING_PKGS=()
if command -v apt-get >/dev/null 2>&1; then
    command -v pactl >/dev/null 2>&1 || MISSING_PKGS+=(pulseaudio-utils)
    command -v parec >/dev/null 2>&1 || MISSING_PKGS+=(pulseaudio-utils)
    command -v playerctl >/dev/null 2>&1 || MISSING_PKGS+=(playerctl)
    command -v python3 >/dev/null 2>&1 || MISSING_PKGS+=(python3)
    python3 -m venv --help >/dev/null 2>&1 || MISSING_PKGS+=(python3-venv)
    python3 -c "import tkinter" >/dev/null 2>&1 || MISSING_PKGS+=(python3-tk)
elif command -v dnf >/dev/null 2>&1; then
    command -v pactl >/dev/null 2>&1 || MISSING_PKGS+=(pulseaudio-utils)
    command -v parec >/dev/null 2>&1 || MISSING_PKGS+=(pulseaudio-utils)
    command -v playerctl >/dev/null 2>&1 || MISSING_PKGS+=(playerctl)
    command -v python3 >/dev/null 2>&1 || MISSING_PKGS+=(python3)
    python3 -c "import tkinter" >/dev/null 2>&1 || MISSING_PKGS+=(python3-tkinter)
fi

if ! /usr/bin/python3 -c "import gi; gi.require_version('Gtk', '3.0'); gi.require_version('Gdk', '3.0'); gi.require_version('WebKit2', '4.1')" >/dev/null 2>&1 \
   && ! /usr/bin/python3 -c "import gi; gi.require_version('Gtk', '3.0'); gi.require_version('Gdk', '3.0'); gi.require_version('WebKit2', '4.0')" >/dev/null 2>&1; then
    MISSING_PKGS+=(python3-gi gir1.2-gtk-3.0)
    if command -v apt-cache >/dev/null 2>&1 && apt-cache show gir1.2-webkit2-4.1 >/dev/null 2>&1; then
        MISSING_PKGS+=(gir1.2-webkit2-4.1)
    else
        MISSING_PKGS+=(gir1.2-webkit2-4.0)
    fi
fi

if [ "${#MISSING_PKGS[@]}" -gt 0 ]; then
    echo "Eksik sistem paketleri kuruluyor: ${MISSING_PKGS[*]}"
    if command -v apt-get >/dev/null 2>&1; then
        sudo apt-get update
        sudo apt-get install -y "${MISSING_PKGS[@]}" libgl1-mesa-dev libglfw3 x11-utils
    elif command -v dnf >/dev/null 2>&1; then
        sudo dnf install -y "${MISSING_PKGS[@]}" mesa-libGL-devel glfw xdpyinfo xprop
    else
        echo "Lütfen şu paketleri dağıtımınızın paket yöneticisiyle kurun: ${MISSING_PKGS[*]}"
        exit 1
    fi
fi

mkdir -p "$APP_DIR" "$BIN_DIR" "$APPS_DIR" "$ICON_DIR" "$CONFIG_DIR"

rm -rf "$APP_DIR/src" "$APP_DIR/assets"
cp -r "$SCRIPT_DIR/src" "$APP_DIR/src"
cp -r "$SCRIPT_DIR/assets" "$APP_DIR/assets"
cp "$SCRIPT_DIR/requirements.txt" "$APP_DIR/requirements.txt"
cp "$SCRIPT_DIR/pyproject.toml" "$APP_DIR/pyproject.toml"
cp "$SCRIPT_DIR/config.example.toml" "$APP_DIR/config.example.toml"

if [ ! -d "$APP_DIR/.venv" ]; then
    python3 -m venv "$APP_DIR/.venv"
fi
"$APP_DIR/.venv/bin/pip" install --upgrade pip >/dev/null
"$APP_DIR/.venv/bin/pip" install -r "$APP_DIR/requirements.txt"

cat << 'EOF_WRAP' > "$BIN_DIR/audio-wall"
#!/usr/bin/env bash
export PYTHONPATH="$HOME/.local/share/audio-wall/src${PYTHONPATH:+:$PYTHONPATH}"
exec "$HOME/.local/share/audio-wall/.venv/bin/python" -m audio_wall "$@"
EOF_WRAP
chmod +x "$BIN_DIR/audio-wall"

cp "$SCRIPT_DIR/assets/audio-wall.svg" "$ICON_DIR/audio-wall.svg"

if [ ! -f "$CONFIG_DIR/config.toml" ]; then
    cp "$SCRIPT_DIR/config.example.toml" "$CONFIG_DIR/config.toml"
fi

cat << EOF_DESK > "$APPS_DIR/audio-wall.desktop"
[Desktop Entry]
Type=Application
Name=Audio Wall
Comment=Müziğe duyarlı çoklu monitör kenar ışığı
Exec=$BIN_DIR/audio-wall
Icon=audio-wall
Terminal=false
Categories=AudioVideo;Graphics;
StartupNotify=false
Actions=MusicMode;SettingsWindow;DesktopMode;OverlayMode;StopApp;

[Desktop Action MusicMode]
Name=Müzik Modu
Exec=$BIN_DIR/audio-wall --music

[Desktop Action SettingsWindow]
Name=Ayarlar Penceresi
Exec=$BIN_DIR/audio-wall --settings

[Desktop Action DesktopMode]
Name=Duvar Kağıdı Modu
Exec=$BIN_DIR/audio-wall --mode desktop

[Desktop Action OverlayMode]
Name=Overlay (Ambilight) Modu
Exec=$BIN_DIR/audio-wall --mode overlay

[Desktop Action StopApp]
Name=Durdur
Exec=$BIN_DIR/audio-wall --stop
EOF_DESK

cat << EOF_S_DESK > "$APPS_DIR/audio-wall-settings.desktop"
[Desktop Entry]
Type=Application
Name=Audio Wall Ayarları
Comment=Monitör seçimi, mod ve görünüm ayarları
Exec=$BIN_DIR/audio-wall --settings
Icon=audio-wall
Terminal=false
Categories=AudioVideo;Settings;
StartupNotify=false
EOF_S_DESK

cat << EOF_M_DESK > "$APPS_DIR/audio-wall-music.desktop"
[Desktop Entry]
Type=Application
Name=Audio Wall Müzik Modu
Comment=Senkronize şarkı sözleri, albüm kapağı ve kenar ışığı
Exec=$BIN_DIR/audio-wall --music
Icon=audio-wall
Terminal=false
Categories=AudioVideo;Audio;Player;
StartupNotify=false
EOF_M_DESK

if [ "$ENABLE_AUTOSTART" -eq 1 ]; then
    mkdir -p "$AUTOSTART_DIR"
    cat << EOF_AUTO > "$AUTOSTART_DIR/audio-wall.desktop"
[Desktop Entry]
Type=Application
Name=Audio Wall
Comment=Müziğe duyarlı çoklu monitör kenar ışığı
Exec=$BIN_DIR/audio-wall
Icon=audio-wall
Terminal=false
X-GNOME-Autostart-enabled=true
X-GNOME-Autostart-Delay=3
EOF_AUTO
    echo "Otomatik başlatma etkinleştirildi: $AUTOSTART_DIR/audio-wall.desktop"
fi

command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APPS_DIR" || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -f -t "$HOME/.local/share/icons/hicolor" || true

echo ""
echo "Kurulum tamamlandı (v0.2.1)!"
echo "  Uygulama menüsü: 'Audio Wall', 'Audio Wall Ayarları' ve 'Audio Wall Müzik Modu'"
echo "  Terminalden Müzik Modu: $BIN_DIR/audio-wall --music"
