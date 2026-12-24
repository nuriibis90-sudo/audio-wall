import argparse
import json
import math
import os
import signal
import subprocess
import threading
import time
from pathlib import Path

import numpy as np

from . import __version__
from .audio import AudioState, AudioWorker
from .colors import ColorState, ColorWorker, parse_palette
from .config import VALID_MODES, ensure_default_config, load_config
from .monitors import list_monitors
from .shaders import FRAGMENT_SHADER, VERTEX_SHADER
from .x11 import apply_x11_window_mode, sync_x11_geometry


def get_pid_file() -> Path:
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime:
        return Path(runtime) / "audio-wall.pid"
    cache = Path.home() / ".cache" / "audio-wall"
    cache.mkdir(parents=True, exist_ok=True)
    return cache / "audio-wall.pid"


def _is_audio_wall_pid(pid: int) -> bool:
    if pid <= 0 or pid == os.getpid():
        return False
    cmdline_path = Path(f"/proc/{pid}/cmdline")
    if not cmdline_path.exists():
        return False
    try:
        cmdline = cmdline_path.read_bytes().decode("utf-8", errors="ignore")
        if "--settings" in cmdline or "--list-monitors" in cmdline or "--music" in cmdline or "music_bridge" in cmdline or "music_window" in cmdline:
            return False
        return "audio_wall" in cmdline or "audio-wall" in cmdline
    except OSError:
        return False


def read_running_pid() -> int | None:
    pid_file = get_pid_file()
    if not pid_file.exists():
        return None
    try:
        pid = int(pid_file.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None
    if _is_audio_wall_pid(pid):
        return pid
    return None


def stop_existing_instance(timeout: float = 3.0) -> bool:
    pid = read_running_pid()
    if pid is None:
        return False
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return False

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _is_audio_wall_pid(pid):
            return True
        time.sleep(0.05)

    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    return True


def write_pid_file() -> None:
    get_pid_file().write_text(str(os.getpid()), encoding="utf-8")


def clear_pid_file() -> None:
    pid_file = get_pid_file()
    try:
        if pid_file.exists() and pid_file.read_text(encoding="utf-8").strip() == str(os.getpid()):
            pid_file.unlink()
    except OSError:
        pass


def smooth_step_value(current: float, target: float, dt: float, attack_tau: float, release_tau: float) -> float:
    tau = attack_tau if target > current else release_tau
    alpha = 1.0 - math.exp(-dt / max(tau, 1e-4))
    return current + (target - current) * alpha


def open_config() -> None:
    path = ensure_default_config()
    print(f"Ayar dosyası: {path}")
    if os.environ.get("DISPLAY"):
        try:
            subprocess.Popen(
                ["xdg-open", str(path)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError:
            pass


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="audio-wall",
        description="Tüm monitörler için müziğe duyarlı GLSL kenar ışığı",
    )
    parser.add_argument("--mode", choices=VALID_MODES, help="Çalışma modu: desktop, overlay veya window")
    parser.add_argument("--opaque", action="store_true", help="Şeffaf arka plan yerine koyu arka plan kullan")
    parser.add_argument("--no-album-colors", action="store_true", help="Albüm kapağı rengi çekmeyi devre dışı bırak")
    parser.add_argument("--settings", action="store_true", help="Görsel ayarlar penceresini aç")
    parser.add_argument("--music", action="store_true", help="Müzik Modu penceresini aç")
    parser.add_argument("--music-mode", choices=("large", "mini"), default="large", help="Müzik Modu başlangıç görünümü")
    parser.add_argument("--list-monitors", action="store_true", help="Algılanan monitörleri listele")
    parser.add_argument("--json", action="store_true", help="--list-monitors çıktısını JSON olarak ver")
    parser.add_argument("--stop", action="store_true", help="Arka planda çalışan audio-wall örneğini durdur")
    parser.add_argument("--status", action="store_true", help="Çalışma durumunu göster")
    parser.add_argument("--config", action="store_true", help="config.toml dosyasını oluştur ve aç")
    parser.add_argument("--version", action="store_true", help="Sürüm bilgisini göster")
    args = parser.parse_args()

    if args.version:
        print(f"audio-wall {__version__}")
        return
    if args.settings:
        from .settings_gui import run_settings_gui
        run_settings_gui()
        return
    if args.music:
        sys_py = "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else "python3"
        src_root = str(Path(__file__).resolve().parent.parent)
        env = os.environ.copy()
        existing_pp = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = f"{src_root}:{existing_pp}" if existing_pp else src_root
        os.execvpe(
            sys_py,
            [sys_py, "-m", "audio_wall.music_window", "--mode", args.music_mode],
            env,
        )
    if args.list_monitors:
        mons = list_monitors()
        if args.json:
            print(json.dumps(mons, ensure_ascii=False))
        else:
            if not mons:
                print("Hiçbir monitör algılanamadı.")
            for m in mons:
                tag = " [Ana]" if m["primary"] else ""
                print(f"{m['index']}: {m['name']} ({m['width']}x{m['height']}){tag}")
        return
    if args.config:
        open_config()
        return
    if args.status:
        pid = read_running_pid()
        print(f"Çalışıyor (PID: {pid})" if pid else "Çalışmıyor")
        return
    if args.stop:
        stopped = stop_existing_instance()
        print("audio-wall durduruldu." if stopped else "Çalışan bir örnek bulunamadı.")
        return

    import glfw
    import moderngl

    cfg = load_config()
    if args.mode:
        cfg.mode = args.mode
    if args.opaque:
        cfg.opaque = True
    if args.no_album_colors:
        cfg.use_album_colors = False

    mode = cfg.mode
    transparent = (mode in ("overlay", "desktop")) and (not cfg.opaque)

    stop_existing_instance()

    if hasattr(glfw, "PLATFORM_X11") and hasattr(glfw, "init_hint"):
        glfw.init_hint(glfw.PLATFORM, glfw.PLATFORM_X11)

    if not glfw.init():
        raise RuntimeError("GLFW başlatılamadı.")

    targets: list[tuple[tuple[int, int] | None, int, int]] = []
    if mode == "window":
        targets.append((None, 1280, 720))
    else:
        all_monitors = glfw.get_monitors()
        if not all_monitors:
            glfw.terminate()
            raise RuntimeError("Hiçbir monitör algılanamadı.")
        if isinstance(cfg.monitors, list):
            monitors = [all_monitors[i] for i in cfg.monitors if 0 <= i < len(all_monitors)]
            if not monitors:
                monitors = all_monitors
        else:
            monitors = all_monitors

        for mon in monitors:
            mx, my = glfw.get_monitor_pos(mon)
            vid = glfw.get_video_mode(mon)
            targets.append(((mx, my), vid.size.width, vid.size.height))

    glfw.window_hint(glfw.CONTEXT_VERSION_MAJOR, 3)
    glfw.window_hint(glfw.CONTEXT_VERSION_MINOR, 3)
    glfw.window_hint(glfw.OPENGL_PROFILE, glfw.OPENGL_CORE_PROFILE)

    if mode == "window":
        glfw.window_hint(glfw.DECORATED, glfw.TRUE)
        glfw.window_hint(glfw.VISIBLE, glfw.TRUE)
        glfw.window_hint(glfw.TRANSPARENT_FRAMEBUFFER, glfw.FALSE)
    else:
        glfw.window_hint(glfw.DECORATED, glfw.FALSE)
        glfw.window_hint(glfw.RESIZABLE, glfw.FALSE)
        glfw.window_hint(glfw.VISIBLE, glfw.FALSE)
        glfw.window_hint(glfw.FOCUS_ON_SHOW, glfw.FALSE)
        glfw.window_hint(glfw.TRANSPARENT_FRAMEBUFFER, glfw.TRUE if transparent else glfw.FALSE)
        glfw.window_hint(glfw.FLOATING, glfw.TRUE if mode == "overlay" else glfw.FALSE)

    stop_event = threading.Event()

    def handle_signal(_signum, _frame) -> None:
        stop_event.set()

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)

    write_pid_file()
    views = []
    audio_worker = None
    color_worker = None
    quad = np.array([-1.0, -1.0, 1.0, -1.0, -1.0, 1.0, 1.0, 1.0], dtype="f4")

    try:
        for idx, (pos, width, height) in enumerate(targets):
            win = glfw.create_window(width, height, f"Audio Wall {idx + 1}", None, None)
            if not win:
                raise RuntimeError(f"Monitör {idx + 1} için OpenGL penceresi oluşturulamadı.")

            if mode != "window" and pos is not None:
                apply_x11_window_mode(win, mode)
                glfw.set_window_pos(win, pos[0], pos[1])
                glfw.show_window(win)
                glfw.set_window_pos(win, pos[0], pos[1])
                sync_x11_geometry(win, mode, pos[0], pos[1], width, height)
                if transparent and not glfw.get_window_attrib(win, glfw.TRANSPARENT_FRAMEBUFFER):
                    print(f"Uyarı (Monitör {idx + 1}): Şeffaf framebuffer açılamadı (kompozitör kapalı olabilir).")

            glfw.make_context_current(win)
            glfw.swap_interval(1 if idx == 0 else 0)

            ctx = moderngl.create_context()
            ctx.disable(moderngl.BLEND)
            prog = ctx.program(vertex_shader=VERTEX_SHADER, fragment_shader=FRAGMENT_SHADER)
            prog["u_transparent"].value = 1 if transparent else 0
            prog["u_base_width"].value = float(cfg.edge_base_width)
            prog["u_bass_width"].value = float(cfg.edge_bass_width)
            prog["u_intensity"].value = float(cfg.glow_intensity)
            vbo = ctx.buffer(quad.tobytes())
            vao = ctx.vertex_array(prog, [(vbo, "2f", "in_pos")])

            views.append({"window": win, "ctx": ctx, "prog": prog, "vbo": vbo, "vao": vao})

        fallback_palette = parse_palette(cfg.default_palette)
        audio_state = AudioState()
        color_state = ColorState(fallback_palette)

        audio_worker = AudioWorker(audio_state, cfg, stop_event)
        color_worker = ColorWorker(color_state, cfg, fallback_palette, stop_event)
        audio_worker.start()
        color_worker.start()

        smooth_bass = 0.0
        smooth_mid = 0.0
        smooth_high = 0.0
        cur_colors = [c.copy() for c in fallback_palette]

        start_time = time.monotonic()
        last_time = start_time
        last_active_time = start_time

        print(f"audio-wall {__version__} | mod={mode} | monitör={len(views)} | şeffaf={transparent}")
        while not stop_event.is_set():
            glfw.poll_events()
            should_close = False
            for entry in views:
                w = entry["window"]
                if (
                    glfw.window_should_close(w)
                    or glfw.get_key(w, glfw.KEY_ESCAPE) == glfw.PRESS
                    or glfw.get_key(w, glfw.KEY_Q) == glfw.PRESS
                ):
                    should_close = True
                    break
            if should_close:
                break

            now = time.monotonic()
            dt = min(max(now - last_time, 1e-4), 0.1)
            last_time = now

            t_bass, t_mid, t_high = audio_state.read()
            smooth_bass = smooth_step_value(smooth_bass, t_bass, dt, cfg.attack_tau, cfg.release_tau)
            smooth_mid = smooth_step_value(smooth_mid, t_mid, dt, cfg.attack_tau, cfg.release_tau)
            smooth_high = smooth_step_value(smooth_high, t_high, dt, cfg.attack_tau, cfg.release_tau)

            target_colors = color_state.read()
            c_alpha = 1.0 - math.exp(-dt / cfg.color_lerp_tau)
            for i in range(3):
                cur_colors[i] = cur_colors[i] + (target_colors[i] - cur_colors[i]) * c_alpha

            elapsed = float(now - start_time)
            c1 = tuple(float(x) for x in cur_colors[0])
            c2 = tuple(float(x) for x in cur_colors[1])
            c3 = tuple(float(x) for x in cur_colors[2])

            for entry in views:
                w = entry["window"]
                ctx = entry["ctx"]
                prog = entry["prog"]

                glfw.make_context_current(w)
                fb_w, fb_h = glfw.get_framebuffer_size(w)
                ctx.viewport = (0, 0, max(fb_w, 1), max(fb_h, 1))

                prog["u_resolution"].value = (float(max(fb_w, 1)), float(max(fb_h, 1)))
                prog["u_time"].value = elapsed
                prog["u_bass"].value = float(smooth_bass)
                prog["u_mid"].value = float(smooth_mid)
                prog["u_high"].value = float(smooth_high)
                prog["u_color1"].value = c1
                prog["u_color2"].value = c2
                prog["u_color3"].value = c3

                ctx.clear(0.0, 0.0, 0.0, 0.0)
                entry["vao"].render(moderngl.TRIANGLE_STRIP)
                glfw.swap_buffers(w)

            energy = max(smooth_bass, smooth_mid, smooth_high)
            if energy >= cfg.silence_threshold:
                last_active_time = now
            elif (now - last_active_time) >= cfg.idle_after_seconds:
                stop_event.wait(1.0 / cfg.idle_fps)
    finally:
        stop_event.set()
        if audio_worker is not None:
            audio_worker.stop()
        if color_worker is not None:
            color_worker.stop()
        for entry in views:
            glfw.make_context_current(entry["window"])
            entry["vao"].release()
            entry["vbo"].release()
            entry["prog"].release()
            entry["ctx"].release()
        glfw.terminate()
        clear_pid_file()
