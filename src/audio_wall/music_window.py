from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import urllib.parse
from pathlib import Path

_URL_RE = re.compile(r"(http://127\.0\.0\.1:\d+/\?token=[^\s]+)")
_LARGE_SIZE = (1040, 680)
_MINI_SIZE = (370, 520)


def _find_bridge_python() -> str:
    candidates = [
        Path(__file__).resolve().parent.parent.parent / ".venv" / "bin" / "python",
        Path.home() / ".local" / "share" / "audio-wall" / ".venv" / "bin" / "python",
        Path.cwd() / ".venv" / "bin" / "python",
        Path("/opt/audio-wall/.venv/bin/python"),
    ]
    for cand in candidates:
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
    return sys.executable


def _start_bridge() -> tuple[subprocess.Popen[str], str]:
    bridge_py = _find_bridge_python()
    src_root = str(Path(__file__).resolve().parent.parent)
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{src_root}:{existing_pp}" if existing_pp else src_root

    proc = subprocess.Popen(
        [bridge_py, "-u", "-m", "audio_wall.music_bridge"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
    )

    assert proc.stdout is not None
    url = ""
    for _ in range(25):
        line = proc.stdout.readline()
        if not line:
            break
        match = _URL_RE.search(line)
        if match:
            url = match.group(1)
            break

    if not url:
        err = ""
        if proc.stderr is not None:
            try:
                err = proc.stderr.read().strip()
            except OSError:
                err = ""
        if proc.poll() is None:
            proc.terminate()
        raise RuntimeError(f"Müzik köprüsü başlatılamadı.\n{err}".strip())

    return proc, url


def _extract_js_string(payload) -> str:
    if hasattr(payload, "get_js_value"):
        return payload.get_js_value().to_string()
    if hasattr(payload, "to_string"):
        return payload.to_string()
    return str(payload)


def run_music_window(initial_mode: str = "large") -> None:
    import gi

    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("GLib", "2.0")
    try:
        gi.require_version("WebKit2", "4.1")
    except ValueError:
        gi.require_version("WebKit2", "4.0")

    from gi.repository import Gdk, GLib, Gtk, WebKit2

    proc, url = _start_bridge()
    parsed = urllib.parse.urlparse(url)
    allowed_port = parsed.port

    def cleanup_bridge() -> None:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                proc.kill()

    try:
        window = Gtk.Window(title="Audio Wall — Müzik Modu")
        window.set_role("audio-wall-music")
        window.set_size_request(310, 390)
        window.set_position(Gtk.WindowPosition.CENTER)

        if initial_mode == "mini":
            window.set_default_size(*_MINI_SIZE)
            window.set_keep_above(True)
        else:
            window.set_default_size(*_LARGE_SIZE)
            window.set_keep_above(False)

        pinned_manual = False

        ucm = WebKit2.UserContentManager()
        webview = WebKit2.WebView.new_with_user_content_manager(ucm)

        settings = webview.get_settings()
        settings.set_enable_javascript(True)
        settings.set_enable_developer_extras(False)
        if hasattr(WebKit2, "HardwareAccelerationPolicy"):
            settings.set_hardware_acceleration_policy(
                WebKit2.HardwareAccelerationPolicy.ON_DEMAND
            )

        bg_rgba = Gdk.RGBA(0.051, 0.059, 0.090, 1.0)
        if hasattr(webview, "set_background_color"):
            webview.set_background_color(bg_rgba)

        def on_decide_policy(_view, decision, decision_type):
            if decision_type == WebKit2.PolicyDecisionType.NAVIGATION_ACTION:
                nav_action = decision.get_navigation_action()
                uri = nav_action.get_request().get_uri() or ""
                if uri == "about:blank":
                    return False
                u = urllib.parse.urlparse(uri)
                if u.scheme == "http" and u.hostname == "127.0.0.1" and u.port == allowed_port:
                    return False
                decision.ignore()
                return True
            if decision_type == WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION:
                decision.ignore()
                return True
            return False

        def on_js_message(_manager, payload):
            nonlocal pinned_manual
            raw = _extract_js_string(payload)
            try:
                msg = json.loads(raw)
            except (TypeError, json.JSONDecodeError):
                return
            if not isinstance(msg, dict):
                return
            cmd = msg.get("cmd")
            if cmd == "set_mode":
                mode = msg.get("mode")
                if mode == "mini":
                    window.resize(*_MINI_SIZE)
                    window.set_keep_above(True)
                else:
                    window.resize(*_LARGE_SIZE)
                    window.set_keep_above(pinned_manual)
            elif cmd == "toggle_pin":
                pinned_manual = bool(msg.get("pinned", False))
                window.set_keep_above(pinned_manual)

        ucm.connect("script-message-received::audioWall", on_js_message)
        ucm.register_script_message_handler("audioWall")
        webview.connect("decide-policy", on_decide_policy)

        def on_load_changed(_view, load_event):
            if load_event == WebKit2.LoadEvent.FINISHED and initial_mode == "mini":
                webview.evaluate_javascript(
                    "if (window.__setAudioWallMode) window.__setAudioWallMode('mini');",
                    -1,
                    None,
                    None,
                    None,
                    None,
                    None,
                )

        webview.connect("load-changed", on_load_changed)
        window.connect("destroy", Gtk.main_quit)

        def on_signal(*_args):
            window.destroy()
            return False

        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGINT, on_signal)
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, on_signal)

        window.add(webview)
        webview.load_uri(url)
        window.show_all()
        Gtk.main()
    finally:
        cleanup_bridge()


def main() -> None:
    parser = argparse.ArgumentParser(description="Audio Wall Müzik Modu penceresi")
    parser.add_argument(
        "--mode",
        choices=("large", "mini"),
        default="large",
        help="Başlangıç görünümü (large veya mini)",
    )
    args = parser.parse_args()
    run_music_window(initial_mode=args.mode)


if __name__ == "__main__":
    main()
