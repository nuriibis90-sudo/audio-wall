from __future__ import annotations

import argparse
import hmac
import json
import math
import secrets
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .audio import AudioState, AudioWorker
from .colors import ColorState, ColorWorker, parse_palette
from .config import load_config
from .lyrics import USER_AGENT, LyricsResult, fetch_lyrics

_DELIM = "|||AW|||"
_META_FORMAT = _DELIM.join(
    [
        "{{status}}",
        "{{artist}}",
        "{{title}}",
        "{{album}}",
        "{{mpris:length}}",
        "{{mpris:artUrl}}",
        "{{mpris:trackid}}",
    ]
)
_ALLOWED_CONTROLS = frozenset({"play-pause", "next", "previous"})
_ALLOWED_STATIC = frozenset({"index.html", "style.css", "app.js"})
_MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
}
_MAX_ART_BYTES = 5 * 1024 * 1024
_MAX_BODY_BYTES = 4096


def _smooth_step(current: float, target: float, dt: float, attack_tau: float, release_tau: float) -> float:
    tau = attack_tau if target > current else release_tau
    alpha = 1.0 - math.exp(-dt / max(tau, 1e-4))
    return current + (target - current) * alpha


def _rgb_to_hex(vec) -> str:
    r = int(round(max(0.0, min(1.0, float(vec[0]))) * 255))
    g = int(round(max(0.0, min(1.0, float(vec[1]))) * 255))
    b = int(round(max(0.0, min(1.0, float(vec[2]))) * 255))
    return f"#{r:02x}{g:02x}{b:02x}"


def _detect_image_mime(data: bytes) -> str | None:
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _download_art(art_url: str, timeout: float = 5.0) -> tuple[bytes, str] | None:
    if not art_url:
        return None
    parsed = urllib.parse.urlparse(art_url)
    data: bytes | None = None

    if parsed.scheme == "file":
        local_path = Path(urllib.request.url2pathname(parsed.path))
        try:
            if local_path.is_file() and local_path.stat().st_size <= _MAX_ART_BYTES:
                data = local_path.read_bytes()
        except OSError:
            return None
    elif parsed.scheme in ("http", "https"):
        req = urllib.request.Request(art_url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read(_MAX_ART_BYTES + 1)
                if len(raw) <= _MAX_ART_BYTES:
                    data = raw
        except (urllib.error.URLError, TimeoutError, OSError):
            return None
    else:
        return None

    if not data:
        return None
    mime = _detect_image_mime(data)
    if not mime:
        return None
    return data, mime


def _run_playerctl(args: list[str], timeout: float = 2.0) -> str | None:
    try:
        return subprocess.check_output(
            ["playerctl", *args],
            text=True,
            stderr=subprocess.DEVNULL,
            timeout=timeout,
        ).strip()
    except (subprocess.SubprocessError, OSError):
        return None


def _pick_active_player(preferred: str) -> str | None:
    raw = _run_playerctl(["-l"])
    if not raw:
        return None
    players = [line.strip() for line in raw.splitlines() if line.strip()]
    if not players:
        return None

    pref = preferred.strip().lower()

    def is_pref(name: str) -> bool:
        low = name.lower()
        return bool(pref) and (low == pref or low.startswith(pref + "."))

    statuses: dict[str, str] = {}
    for name in players:
        statuses[name] = (_run_playerctl(["-p", name, "status"]) or "").strip()

    for name in players:
        if is_pref(name) and statuses.get(name) == "Playing":
            return name
    for name in players:
        if statuses.get(name) == "Playing":
            return name
    for name in players:
        if is_pref(name):
            return name
    return players[0]


class MusicBridge:
    def __init__(self, ui_dir: Path | None = None) -> None:
        self.cfg = load_config()
        self.ui_dir = (ui_dir or (Path(__file__).resolve().parent / "music_ui")).resolve()
        self.token = secrets.token_urlsafe(24)

        self._fallback_palette = parse_palette(self.cfg.default_palette)
        self._audio_state = AudioState()
        self._color_state = ColorState(self._fallback_palette)
        self._stop_event = threading.Event()
        self._lock = threading.Lock()

        self._audio_worker = AudioWorker(self._audio_state, self.cfg, self._stop_event)
        self._color_worker = ColorWorker(
            self._color_state, self.cfg, self._fallback_palette, self._stop_event
        )

        self._player = ""
        self._track_key = ""
        self._artist = ""
        self._title = ""
        self._album = ""
        self._duration = 0.0
        self._status = "Stopped"
        self._last_pos = 0.0
        self._last_pos_ts = time.monotonic()
        self._is_ad = False

        self._art_url = ""
        self._art_bytes = b""
        self._art_mime = ""
        self._art_version = 0

        self._lyrics: LyricsResult | None = None
        self._lyrics_loading = False
        self._lyrics_version = 0

        self._colors_hex = [_rgb_to_hex(c) for c in self._fallback_palette]
        self._bass = 0.0
        self._mid = 0.0
        self._high = 0.0

        self._httpd: ThreadingHTTPServer | None = None
        self._threads: list[threading.Thread] = []
        self.port = 0

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/?token={urllib.parse.quote(self.token)}"

    def start(self) -> str:
        self._audio_worker.start()
        self._color_worker.start()

        handler = self._make_handler()
        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.port = int(self._httpd.server_address[1])

        for name, target in (
            ("aw-bridge-http", self._httpd.serve_forever),
            ("aw-bridge-audio", self._audio_loop),
            ("aw-bridge-player", self._player_loop),
        ):
            t = threading.Thread(target=target, name=name, daemon=True)
            t.start()
            self._threads.append(t)
        return self.url

    def stop(self) -> None:
        self._stop_event.set()
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        self._audio_worker.stop()
        self._color_worker.stop()
        for t in self._threads:
            t.join(timeout=1.5)
        self._threads.clear()

    def _audio_loop(self) -> None:
        cur_colors = [c.copy() for c in self._fallback_palette]
        smooth_bass = 0.0
        smooth_mid = 0.0
        smooth_high = 0.0
        last_time = time.monotonic()

        while not self._stop_event.is_set():
            now = time.monotonic()
            dt = min(max(now - last_time, 1e-4), 0.1)
            last_time = now

            t_bass, t_mid, t_high = self._audio_state.read()
            smooth_bass = _smooth_step(
                smooth_bass, t_bass, dt, self.cfg.attack_tau, self.cfg.release_tau
            )
            smooth_mid = _smooth_step(
                smooth_mid, t_mid, dt, self.cfg.attack_tau, self.cfg.release_tau
            )
            smooth_high = _smooth_step(
                smooth_high, t_high, dt, self.cfg.attack_tau, self.cfg.release_tau
            )

            target_colors = self._color_state.read()
            c_alpha = 1.0 - math.exp(-dt / max(self.cfg.color_lerp_tau, 0.05))
            for i in range(3):
                cur_colors[i] = cur_colors[i] + (target_colors[i] - cur_colors[i]) * c_alpha

            hex_colors = [_rgb_to_hex(c) for c in cur_colors]
            with self._lock:
                self._bass = float(smooth_bass)
                self._mid = float(smooth_mid)
                self._high = float(smooth_high)
                self._colors_hex = hex_colors

            self._stop_event.wait(0.04)

    def _trigger_lyrics_fetch(
        self,
        track_key: str,
        artist: str,
        title: str,
        album: str,
        duration: float,
        use_cache: bool = True,
    ) -> None:
        with self._lock:
            self._lyrics_loading = True
            self._lyrics_version += 1

        def worker() -> None:
            res = fetch_lyrics(
                artist=artist,
                title=title,
                duration=duration,
                album=album,
                use_cache=use_cache,
            )
            with self._lock:
                if self._track_key == track_key:
                    self._lyrics = res
                    self._lyrics_loading = False
                    self._lyrics_version += 1

        threading.Thread(target=worker, daemon=True, name="aw-lyrics-fetch").start()

    def _trigger_art_fetch(self, track_key: str, art_url: str) -> None:
        def worker() -> None:
            loaded = _download_art(art_url)
            with self._lock:
                if self._track_key != track_key or self._art_url != art_url:
                    return
                if loaded is not None:
                    self._art_bytes, self._art_mime = loaded
                else:
                    self._art_bytes = b""
                    self._art_mime = ""
                self._art_version += 1

        threading.Thread(target=worker, daemon=True, name="aw-art-fetch").start()

    def _player_loop(self) -> None:
        while not self._stop_event.is_set():
            player = _pick_active_player(self.cfg.preferred_player)
            if not player:
                with self._lock:
                    self._player = ""
                    self._status = "Stopped"
                    if self._track_key:
                        self._track_key = ""
                        self._artist = ""
                        self._title = ""
                        self._album = ""
                        self._duration = 0.0
                        self._last_pos = 0.0
                        self._last_pos_ts = time.monotonic()
                        self._art_url = ""
                        self._art_bytes = b""
                        self._art_mime = ""
                        self._art_version += 1
                        self._lyrics = None
                        self._lyrics_loading = False
                        self._lyrics_version += 1
                self._stop_event.wait(0.6)
                continue

            raw_meta = _run_playerctl(["-p", player, "metadata", "--format", _META_FORMAT])
            raw_pos = _run_playerctl(["-p", player, "position"])
            if not raw_meta:
                self._stop_event.wait(0.4)
                continue

            parts = raw_meta.split(_DELIM)
            while len(parts) < 7:
                parts.append("")
            status, artist, title, album, length_raw, art_url, track_id = (
                p.strip() for p in parts[:7]
            )

            try:
                duration = float(length_raw) / 1_000_000.0 if length_raw else 0.0
            except ValueError:
                duration = 0.0

            pos_val: float | None = None
            if raw_pos:
                try:
                    pos_val = max(0.0, float(raw_pos))
                except ValueError:
                    pos_val = None

            is_ad = (":ad:" in track_id.lower()) or (
                not artist and title.lower() in ("advertisement", "reklam")
            )
            track_key = f"{artist}|{title}|{int(round(duration))}" if (artist or title) else ""
            now = time.monotonic()

            fetch_lyrics_args = None
            fetch_art_args = None

            with self._lock:
                self._player = player
                self._status = status or "Stopped"
                self._is_ad = is_ad
                if pos_val is not None:
                    self._last_pos = pos_val
                    self._last_pos_ts = now

                if track_key != self._track_key:
                    self._track_key = track_key
                    self._artist = artist
                    self._title = title
                    self._album = album
                    self._duration = duration
                    self._lyrics = None
                    self._lyrics_version += 1
                    if track_key and not is_ad:
                        fetch_lyrics_args = (track_key, artist, title, album, duration)
                    else:
                        self._lyrics_loading = False
                elif duration > 0 and abs(duration - self._duration) > 0.5:
                    self._duration = duration

                if art_url != self._art_url:
                    self._art_url = art_url
                    if art_url:
                        fetch_art_args = (track_key, art_url)
                    else:
                        self._art_bytes = b""
                        self._art_mime = ""
                        self._art_version += 1

            if fetch_lyrics_args is not None:
                self._trigger_lyrics_fetch(*fetch_lyrics_args)
            if fetch_art_args is not None:
                self._trigger_art_fetch(*fetch_art_args)

            self._stop_event.wait(0.35)

    def get_state(self) -> dict:
        now = time.monotonic()
        with self._lock:
            pos = self._last_pos
            if self._status == "Playing":
                pos += max(0.0, now - self._last_pos_ts)
            if self._duration > 0:
                pos = min(pos, self._duration)

            lyrics_status = (
                "loading"
                if self._lyrics_loading
                else (self._lyrics.status if self._lyrics is not None else "empty")
            )
            return {
                "track": {
                    "key": self._track_key,
                    "player": self._player,
                    "artist": self._artist,
                    "title": self._title,
                    "album": self._album,
                    "duration": round(self._duration, 3),
                    "position": round(pos, 3),
                    "status": self._status,
                    "is_ad": self._is_ad,
                    "has_art": bool(self._art_bytes),
                    "art_version": self._art_version,
                },
                "colors": list(self._colors_hex),
                "audio": {
                    "bass": round(self._bass, 4),
                    "mid": round(self._mid, 4),
                    "high": round(self._high, 4),
                },
                "lyrics": {
                    "status": lyrics_status,
                    "loading": self._lyrics_loading,
                    "version": self._lyrics_version,
                },
            }

    def get_lyrics_payload(self, refresh: bool = False) -> dict:
        fetch_args = None
        with self._lock:
            if refresh and self._track_key and not self._is_ad:
                fetch_args = (
                    self._track_key,
                    self._artist,
                    self._title,
                    self._album,
                    self._duration,
                )
            elif self._lyrics is not None:
                return {
                    "status": self._lyrics.status,
                    "loading": self._lyrics_loading,
                    "version": self._lyrics_version,
                    "lines": [asdict(line) for line in self._lyrics.lines],
                }
            else:
                return {
                    "status": "loading" if self._lyrics_loading else "empty",
                    "loading": self._lyrics_loading,
                    "version": self._lyrics_version,
                    "lines": [],
                }

        if fetch_args is not None:
            self._trigger_lyrics_fetch(*fetch_args, use_cache=False)
        return {
            "status": "loading",
            "loading": True,
            "version": self._lyrics_version,
            "lines": [],
        }

    def get_art(self) -> tuple[bytes, str] | None:
        with self._lock:
            if not self._art_bytes or not self._art_mime:
                return None
            return self._art_bytes, self._art_mime

    def seek(self, position: float) -> tuple[bool, str]:
        if not math.isfinite(position):
            return False, "Geçersiz konum."
        with self._lock:
            player = self._player
            duration = self._duration
            is_ad = self._is_ad
        if not player or is_ad:
            return False, "Atlanabilir aktif şarkı yok."
        target = max(0.0, float(position))
        if duration > 0:
            target = min(target, max(0.0, duration - 0.1))
        res = _run_playerctl(["-p", player, "position", f"{target:.2f}"])
        if res is None:
            return False, "Oynatıcı seek komutunu kabul etmedi."
        with self._lock:
            self._last_pos = target
            self._last_pos_ts = time.monotonic()
        return True, f"{target:.2f}"

    def control(self, action: str) -> tuple[bool, str]:
        if action not in _ALLOWED_CONTROLS:
            return False, "Geçersiz kontrol komutu."
        with self._lock:
            player = self._player
        if not player:
            return False, "Aktif oynatıcı yok."
        res = _run_playerctl(["-p", player, action])
        if res is None:
            return False, "Oynatıcı komutu çalıştıramadı."
        return True, action

    def _make_handler(self):
        bridge = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, _format: str, *_args) -> None:
                return

            def _is_authorized(self, query: dict[str, list[str]]) -> bool:
                provided = self.headers.get("X-AudioWall-Token") or (
                    query.get("token", [""])[0]
                )
                return bool(provided) and hmac.compare_digest(provided, bridge.token)

            def _send_json(self, payload: dict, code: int = HTTPStatus.OK) -> None:
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _send_bytes(
                self, body: bytes, mime: str, code: int = HTTPStatus.OK
            ) -> None:
                self.send_response(code)
                self.send_header("Content-Type", mime)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                parsed = urllib.parse.urlparse(self.path)
                query = urllib.parse.parse_qs(parsed.query)
                path = parsed.path

                if not self._is_authorized(query):
                    self._send_json({"error": "unauthorized"}, HTTPStatus.FORBIDDEN)
                    return

                if path == "/" or path == "/index.html":
                    target = bridge.ui_dir / "index.html"
                    if target.is_file():
                        html = target.read_text(encoding="utf-8")
                        self._send_bytes(
                            html.encode("utf-8"), _MIME_TYPES[".html"]
                        )
                    else:
                        msg = (
                            "<!doctype html><meta charset='utf-8'>"
                            "<body style='background:#111;color:#eee;font-family:sans-serif;padding:24px'>"
                            "<h2>Audio Wall Music Bridge hazır</h2>"
                            "<p>Arayüz dosyaları 4. adımda eklenecek.</p></body>"
                        )
                        self._send_bytes(msg.encode("utf-8"), _MIME_TYPES[".html"])
                    return

                if path.startswith("/static/"):
                    filename = path.removeprefix("/static/")
                    if filename not in _ALLOWED_STATIC:
                        self._send_json({"error": "not_found"}, HTTPStatus.NOT_FOUND)
                        return
                    target = (bridge.ui_dir / filename).resolve()
                    if target.parent != bridge.ui_dir or not target.is_file():
                        self._send_json({"error": "not_found"}, HTTPStatus.NOT_FOUND)
                        return
                    mime = _MIME_TYPES.get(target.suffix, "application/octet-stream")
                    self._send_bytes(target.read_bytes(), mime)
                    return

                if path == "/api/state":
                    self._send_json(bridge.get_state())
                    return

                if path == "/api/lyrics":
                    refresh = query.get("refresh", ["0"])[0] == "1"
                    self._send_json(bridge.get_lyrics_payload(refresh=refresh))
                    return

                if path == "/api/art":
                    art = bridge.get_art()
                    if art is None:
                        self._send_json({"error": "no_art"}, HTTPStatus.NOT_FOUND)
                        return
                    self._send_bytes(art[0], art[1])
                    return

                self._send_json({"error": "not_found"}, HTTPStatus.NOT_FOUND)

            def do_POST(self) -> None:
                parsed = urllib.parse.urlparse(self.path)
                query = urllib.parse.parse_qs(parsed.query)
                if not self._is_authorized(query):
                    self._send_json({"error": "unauthorized"}, HTTPStatus.FORBIDDEN)
                    return

                try:
                    length = int(self.headers.get("Content-Length", "0") or "0")
                except ValueError:
                    self._send_json({"error": "bad_length"}, HTTPStatus.BAD_REQUEST)
                    return
                if length < 0 or length > _MAX_BODY_BYTES:
                    self._send_json({"error": "payload_too_large"}, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
                    return

                raw_body = self.rfile.read(length) if length > 0 else b"{}"
                try:
                    payload = json.loads(raw_body.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    self._send_json({"error": "invalid_json"}, HTTPStatus.BAD_REQUEST)
                    return
                if not isinstance(payload, dict):
                    self._send_json({"error": "invalid_json"}, HTTPStatus.BAD_REQUEST)
                    return

                if parsed.path == "/api/seek":
                    raw_pos = payload.get("position")
                    if not isinstance(raw_pos, (int, float)):
                        self._send_json({"error": "missing_position"}, HTTPStatus.BAD_REQUEST)
                        return
                    ok, msg = bridge.seek(float(raw_pos))
                    self._send_json(
                        {"ok": ok, "message": msg},
                        HTTPStatus.OK if ok else HTTPStatus.BAD_REQUEST,
                    )
                    return

                if parsed.path == "/api/control":
                    action = str(payload.get("action", "")).strip()
                    ok, msg = bridge.control(action)
                    self._send_json(
                        {"ok": ok, "message": msg},
                        HTTPStatus.OK if ok else HTTPStatus.BAD_REQUEST,
                    )
                    return

                self._send_json({"error": "not_found"}, HTTPStatus.NOT_FOUND)

        return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="Audio Wall Müzik Modu yerel köprüsü")
    parser.add_argument("--self-test", action="store_true", help="Kısa test çalıştırıp çık")
    args = parser.parse_args()

    bridge = MusicBridge()
    url = bridge.start()
    print(f"Köprü çalışıyor: {url}")

    if args.self_test:
        try:
            time.sleep(2.5)
            state = bridge.get_state()
            lyrics = bridge.get_lyrics_payload()
            print("STATE:", json.dumps(state, ensure_ascii=False))
            print(
                f"LYRICS: status={lyrics['status']} | loading={lyrics['loading']} | satır={len(lyrics['lines'])}"
            )
            for line in lyrics["lines"][:3]:
                print(f"  [{line['time']:6.2f}s] {line['text']}")
        finally:
            bridge.stop()
        return

    stop_ev = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop_ev.set())
    signal.signal(signal.SIGTERM, lambda *_: stop_ev.set())
    try:
        stop_ev.wait()
    finally:
        bridge.stop()


if __name__ == "__main__":
    main()
