import json
import os
import subprocess
import sys
from pathlib import Path

from . import __version__
from .config import AppConfig, get_config_path, load_config, save_config

BG = "#12141c"
CARD = "#1b1f2b"
FIELD = "#252a38"
FG = "#e8ecf4"
MUTED = "#98a2b3"
ACCENT = "#00c9e0"
ACCENT_DARK = "#081418"
DANGER = "#ff477e"
GREEN = "#2ecc71"


def _get_autostart_path() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    return base / "autostart" / "audio-wall.desktop"


def _resolve_launcher_command() -> str:
    exe = Path(sys.executable).resolve()
    if str(exe).startswith("/opt/audio-wall") and Path("/usr/bin/audio-wall").exists():
        return "/usr/bin/audio-wall"
    local_bin = Path.home() / ".local" / "bin" / "audio-wall"
    if local_bin.exists():
        return str(local_bin)
    return "audio-wall"


def _set_autostart(enabled: bool) -> None:
    path = _get_autostart_path()
    if enabled:
        path.parent.mkdir(parents=True, exist_ok=True)
        cmd = _resolve_launcher_command()
        path.write_text(
            f"""[Desktop Entry]
Type=Application
Name=Audio Wall
Comment=Müziğe duyarlı çoklu monitör kenar ışığı
Exec={cmd}
Icon=audio-wall
Terminal=false
X-GNOME-Autostart-enabled=true
X-GNOME-Autostart-Delay=3
""",
            encoding="utf-8",
        )
    else:
        if path.exists():
            path.unlink()


def _detect_monitors() -> list[dict]:
    try:
        out = subprocess.check_output(
            [sys.executable, "-m", "audio_wall", "--list-monitors", "--json"],
            text=True,
            timeout=6,
            stderr=subprocess.DEVNULL,
        )
        data = json.loads(out)
        if isinstance(data, list):
            return data
    except (subprocess.SubprocessError, OSError, ValueError):
        pass
    return []


def run_settings_gui() -> None:
    try:
        import tkinter as tk
        from tkinter import colorchooser, messagebox, ttk
    except ImportError:
        print("Ayarlar penceresi için Tkinter (python3-tk) gerekli.")
        print("Kurmak için terminalde çalıştırın:")
        print("  sudo apt update && sudo apt install -y python3-tk")
        return

    from .app import read_running_pid, stop_existing_instance

    cfg = load_config()
    root = tk.Tk()
    root.title(f"Audio Wall Ayarları (v{__version__})")
    root.geometry("580x610")
    root.minsize(540, 560)
    root.configure(bg=BG)

    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", background=BG, foreground=FG, fieldbackground=FIELD, bordercolor=FIELD)
    style.configure("TFrame", background=BG)
    style.configure("Card.TFrame", background=CARD)
    style.configure("TLabel", background=CARD, foreground=FG, font=("Sans", 10))
    style.configure("Bg.TLabel", background=BG, foreground=FG, font=("Sans", 10))
    style.configure("Muted.TLabel", background=CARD, foreground=MUTED, font=("Sans", 9))
    style.configure("Heading.TLabel", background=CARD, foreground=ACCENT, font=("Sans", 10, "bold"))
    style.configure("Title.TLabel", background=BG, foreground=FG, font=("Sans", 14, "bold"))
    style.configure("TCheckbutton", background=CARD, foreground=FG, font=("Sans", 10))
    style.map("TCheckbutton", background=[("active", CARD)], foreground=[("disabled", MUTED)])
    style.configure("TRadiobutton", background=CARD, foreground=FG, font=("Sans", 10))
    style.map("TRadiobutton", background=[("active", CARD)], foreground=[("disabled", MUTED)])
    style.configure("TNotebook", background=BG, borderwidth=0)
    style.configure("TNotebook.Tab", background=CARD, foreground=MUTED, padding=(14, 7), font=("Sans", 9, "bold"))
    style.map("TNotebook.Tab", background=[("selected", FIELD)], foreground=[("selected", ACCENT)])
    style.configure("TEntry", fieldbackground=FIELD, foreground=FG, insertcolor=FG)
    style.configure("TButton", background=FIELD, foreground=FG, padding=(12, 6), font=("Sans", 9, "bold"), borderwidth=0)
    style.map("TButton", background=[("active", "#32394c")])
    style.configure("Accent.TButton", background=ACCENT, foreground=ACCENT_DARK, padding=(14, 7), font=("Sans", 9, "bold"))
    style.map("Accent.TButton", background=[("active", "#2ae0f5")])
    style.configure("Danger.TButton", background="#381d2a", foreground=DANGER, padding=(12, 7), font=("Sans", 9, "bold"))
    style.map("Danger.TButton", background=[("active", "#4d2336")])
    style.configure("Horizontal.TScale", background=CARD, troughcolor=FIELD)

    # --- Üst Başlık ---
    header = ttk.Frame(root, padding=(18, 14, 18, 8))
    header.pack(fill="x")
    ttk.Label(header, text="Audio Wall Ayarları", style="Title.TLabel").pack(side="left")
    ttk.Label(
        header,
        text=f"v{__version__}",
        background=BG,
        foreground=MUTED,
        font=("Sans", 9),
    ).pack(side="right", pady=(6, 0))

    # --- Sekmeler ---
    notebook = ttk.Notebook(root)
    notebook.pack(fill="both", expand=True, padx=16, pady=(0, 8))

    tab_general = ttk.Frame(notebook, padding=10)
    tab_visual = ttk.Frame(notebook, padding=10)
    tab_audio = ttk.Frame(notebook, padding=10)
    notebook.add(tab_general, text="Genel & Monitör")
    notebook.add(tab_visual, text="Görünüm & Renkler")
    notebook.add(tab_audio, text="Ses & Uyku")

    # Değişkenler
    mode_var = tk.StringVar(value=cfg.mode)
    opaque_var = tk.BooleanVar(value=cfg.opaque)
    mon_all_var = tk.BooleanVar(value=(cfg.monitors == "all"))
    autostart_var = tk.BooleanVar(value=_get_autostart_path().exists())

    base_width_var = tk.DoubleVar(value=cfg.edge_base_width)
    bass_width_var = tk.DoubleVar(value=cfg.edge_bass_width)
    intensity_var = tk.DoubleVar(value=cfg.glow_intensity)
    use_album_var = tk.BooleanVar(value=cfg.use_album_colors)
    player_var = tk.StringVar(value=cfg.preferred_player)
    lerp_var = tk.DoubleVar(value=cfg.color_lerp_tau)

    palette_init = list(cfg.default_palette[:3])
    while len(palette_init) < 3:
        palette_init.append("#00e6ff")
    color_vars = [tk.StringVar(value=c) for c in palette_init]

    bass_gain_var = tk.DoubleVar(value=cfg.bass_gain)
    mid_gain_var = tk.DoubleVar(value=cfg.mid_gain)
    high_gain_var = tk.DoubleVar(value=cfg.high_gain)
    attack_var = tk.DoubleVar(value=cfg.attack_tau)
    release_var = tk.DoubleVar(value=cfg.release_tau)
    silence_var = tk.DoubleVar(value=cfg.silence_threshold)
    idle_sec_var = tk.DoubleVar(value=cfg.idle_after_seconds)
    idle_fps_var = tk.DoubleVar(value=float(cfg.idle_fps))
    sink_var = tk.StringVar(value=cfg.sink_source)

    # --- SEKME 1: GENEL & MONİTÖR ---
    mode_card = ttk.Frame(tab_general, style="Card.TFrame", padding=14)
    mode_card.pack(fill="x", pady=(0, 10))
    ttk.Label(mode_card, text="Çalışma Modu", style="Heading.TLabel").pack(anchor="w", pady=(0, 8))

    for val, text in (
        ("desktop", "Masaüstü (Duvar Kağıdı) — Simgelerin arkasında, şeffaf"),
        ("overlay", "Overlay (Ambilight) — Tüm pencerelerin üstünde, tıklama geçirir"),
        ("window", "Test Penceresi — Normal pencerede önizleme"),
    ):
        ttk.Radiobutton(mode_card, text=text, variable=mode_var, value=val).pack(anchor="w", pady=2)

    ttk.Checkbutton(
        mode_card,
        text="Şeffaf yerine koyu siyah arka plan kullan (opaque)",
        variable=opaque_var,
    ).pack(anchor="w", pady=(10, 0))

    mon_card = ttk.Frame(tab_general, style="Card.TFrame", padding=14)
    mon_card.pack(fill="x", pady=(0, 10))
    mon_top = ttk.Frame(mon_card, style="Card.TFrame")
    mon_top.pack(fill="x", pady=(0, 6))
    ttk.Label(mon_top, text="Monitör Seçimi", style="Heading.TLabel").pack(side="left")

    mon_list_frame = ttk.Frame(mon_card, style="Card.TFrame")
    mon_check_vars: dict[int, tk.BooleanVar] = {}
    mon_widgets: list[ttk.Checkbutton] = []

    def update_monitor_states(*_args) -> None:
        is_window = mode_var.get() == "window"
        all_selected = mon_all_var.get()
        rb_all.configure(state="disabled" if is_window else "normal")
        rb_pick.configure(state="disabled" if is_window else "normal")
        for cb in mon_widgets:
            cb.configure(state="disabled" if (is_window or all_selected) else "normal")

    def populate_monitors() -> None:
        for child in mon_list_frame.winfo_children():
            child.destroy()
        mon_check_vars.clear()
        mon_widgets.clear()

        detected = _detect_monitors()
        if not detected:
            ttk.Label(
                mon_list_frame,
                text="Monitörler algılanamadı. Ekran bağlantısını kontrol edip Yenile'ye basın.",
                style="Muted.TLabel",
            ).pack(anchor="w", pady=4)
            return

        active_set = set(cfg.monitors) if isinstance(cfg.monitors, list) else {m["index"] for m in detected}
        for m in detected:
            idx = int(m["index"])
            primary_tag = " [Ana]" if m.get("primary") else ""
            label = f"Monitör {idx} — {m['name']} ({m['width']}×{m['height']}){primary_tag}"
            var = tk.BooleanVar(value=(idx in active_set))
            cb = ttk.Checkbutton(mon_list_frame, text=label, variable=var)
            cb.pack(anchor="w", pady=2)
            mon_check_vars[idx] = var
            mon_widgets.append(cb)
        update_monitor_states()

    ttk.Button(mon_top, text="Yenile", command=populate_monitors).pack(side="right")

    rb_all = ttk.Radiobutton(
        mon_card,
        text="Tüm bağlı monitörler (önerilen)",
        variable=mon_all_var,
        value=True,
        command=update_monitor_states,
    )
    rb_all.pack(anchor="w", pady=2)

    rb_pick = ttk.Radiobutton(
        mon_card,
        text="Sadece seçtiğim monitörler:",
        variable=mon_all_var,
        value=False,
        command=update_monitor_states,
    )
    rb_pick.pack(anchor="w", pady=(2, 4))

    mon_list_frame.pack(fill="x", padx=(22, 0), pady=(2, 2))
    ttk.Label(
        mon_card,
        text="Not: Test penceresi modunda monitör seçimi uygulanmaz.",
        style="Muted.TLabel",
    ).pack(anchor="w", pady=(6, 0))

    sys_card = ttk.Frame(tab_general, style="Card.TFrame", padding=14)
    sys_card.pack(fill="x")
    ttk.Label(sys_card, text="Sistem", style="Heading.TLabel").pack(anchor="w", pady=(0, 6))
    ttk.Checkbutton(
        sys_card,
        text="Bilgisayar açıldığında otomatik başlat",
        variable=autostart_var,
    ).pack(anchor="w")
    ttk.Label(sys_card, text=f"Ayar dosyası: {get_config_path()}", style="Muted.TLabel").pack(anchor="w", pady=(8, 0))

    # --- Slider Yardımcısı ---
    def add_slider(parent, row: int, label_text: str, var: tk.DoubleVar, lo: float, hi: float, is_int: bool = False) -> None:
        ttk.Label(parent, text=label_text).grid(row=row, column=0, sticky="w", pady=5, padx=(0, 12))
        val_lbl = ttk.Label(parent, width=6, anchor="e", foreground=ACCENT)
        val_lbl.grid(row=row, column=2, sticky="e", pady=5, padx=(10, 0))

        def fmt(v: float) -> str:
            return str(int(round(v))) if is_int else f"{v:.3f}" if hi <= 0.3 else f"{v:.2f}"

        val_lbl.configure(text=fmt(var.get()))

        def on_move(raw_val: str) -> None:
            num = float(raw_val)
            if is_int:
                num = float(int(round(num)))
            var.set(num)
            val_lbl.configure(text=fmt(num))

        scale = ttk.Scale(parent, from_=lo, to=hi, value=var.get(), command=on_move, length=210)
        scale.grid(row=row, column=1, sticky="ew", pady=5)
        parent.columnconfigure(1, weight=1)

    # --- SEKME 2: GÖRÜNÜM & RENKLER ---
    vis_card = ttk.Frame(tab_visual, style="Card.TFrame", padding=14)
    vis_card.pack(fill="x", pady=(0, 10))
    ttk.Label(vis_card, text="Kenar Işığı", style="Heading.TLabel").grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 8))
    add_slider(vis_card, 1, "Taban kalınlık", base_width_var, 0.01, 0.15)
    add_slider(vis_card, 2, "Bas genişlemesi", bass_width_var, 0.0, 0.30)
    add_slider(vis_card, 3, "Parlaklık şiddeti", intensity_var, 0.2, 2.0)

    col_card = ttk.Frame(tab_visual, style="Card.TFrame", padding=14)
    col_card.pack(fill="x")
    ttk.Label(col_card, text="Renkler & Spotify", style="Heading.TLabel").grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 8))
    ttk.Checkbutton(col_card, text="Albüm kapağından renk al (MPRIS / playerctl)", variable=use_album_var).grid(
        row=1, column=0, columnspan=3, sticky="w", pady=(0, 8)
    )
    ttk.Label(col_card, text="Tercih edilen oynatıcı").grid(row=2, column=0, sticky="w", pady=4)
    ttk.Entry(col_card, textvariable=player_var, width=20).grid(row=2, column=1, columnspan=2, sticky="ew", pady=4)
    add_slider(col_card, 3, "Renk geçiş süresi (sn)", lerp_var, 0.1, 3.0)

    ttk.Label(col_card, text="Varsayılan palet:", style="Muted.TLabel").grid(
        row=4, column=0, columnspan=3, sticky="w", pady=(12, 6)
    )
    pal_row = ttk.Frame(col_card, style="Card.TFrame")
    pal_row.grid(row=5, column=0, columnspan=3, sticky="w")

    for i in range(3):
        swatch = tk.Label(pal_row, width=4, height=1, bg=color_vars[i].get(), relief="flat", bd=1)
        swatch.grid(row=0, column=i * 2, padx=(0 if i == 0 else 12, 6))

        def make_picker(idx: int, box: tk.Label):
            def pick() -> None:
                _rgb, hx = colorchooser.askcolor(color=color_vars[idx].get(), title=f"Renk {idx + 1} Seç", parent=root)
                if hx:
                    color_vars[idx].set(hx)
                    box.configure(bg=hx)
            return pick

        ttk.Button(pal_row, text=f"Renk {i + 1}", command=make_picker(i, swatch)).grid(row=0, column=i * 2 + 1)

    # --- SEKME 3: SES & UYKU ---
    aud_card = ttk.Frame(tab_audio, style="Card.TFrame", padding=14)
    aud_card.pack(fill="x", pady=(0, 10))
    ttk.Label(aud_card, text="Frekans Hassasiyeti", style="Heading.TLabel").grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 8))
    add_slider(aud_card, 1, "Bas kazancı", bass_gain_var, 0.5, 6.0)
    add_slider(aud_card, 2, "Mid kazancı", mid_gain_var, 1.0, 10.0)
    add_slider(aud_card, 3, "Tiz kazancı", high_gain_var, 1.0, 16.0)
    add_slider(aud_card, 4, "Yükselme (attack sn)", attack_var, 0.01, 0.20)
    add_slider(aud_card, 5, "Sönümleme (release sn)", release_var, 0.05, 0.80)

    ttk.Label(aud_card, text="Özel ses kaynağı (boş = varsayılan)", style="Muted.TLabel").grid(
        row=6, column=0, columnspan=3, sticky="w", pady=(10, 4)
    )
    ttk.Entry(aud_card, textvariable=sink_var).grid(row=7, column=0, columnspan=3, sticky="ew")

    idle_card = ttk.Frame(tab_audio, style="Card.TFrame", padding=14)
    idle_card.pack(fill="x")
    ttk.Label(idle_card, text="Akıllı Uyku Modu", style="Heading.TLabel").grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 8))
    add_slider(idle_card, 1, "Sessizlik eşiği", silence_var, 0.0, 0.15)
    add_slider(idle_card, 2, "Uyku gecikmesi (sn)", idle_sec_var, 0.5, 15.0)
    add_slider(idle_card, 3, "Uyku FPS", idle_fps_var, 1.0, 30.0, is_int=True)

    # --- ALT DURUM VE AKSİYON ÇUBUĞU ---
    footer = ttk.Frame(root, padding=(16, 8, 16, 14))
    footer.pack(fill="x")

    status_var = tk.StringVar(value="Kontrol ediliyor...")
    status_lbl = tk.Label(footer, textvariable=status_var, bg=BG, fg=MUTED, font=("Sans", 9, "bold"), anchor="w")
    status_lbl.pack(fill="x", pady=(0, 8))

    btn_row = ttk.Frame(footer)
    btn_row.pack(fill="x")

    def refresh_status(schedule: bool = False) -> None:
        pid = read_running_pid()
        if pid:
            status_var.set(f"● Çalışıyor (PID: {pid})")
            status_lbl.configure(fg=GREEN)
        else:
            status_var.set("○ Çalışmıyor")
            status_lbl.configure(fg=MUTED)
        if schedule:
            root.after(2000, lambda: refresh_status(True))

    def collect_and_save() -> bool:
        if mode_var.get() != "window" and not mon_all_var.get():
            selected = [idx for idx, var in mon_check_vars.items() if var.get()]
            if not selected:
                messagebox.showwarning(
                    "Monitör Seçilmedi",
                    "En az bir monitör seçin veya 'Tüm bağlı monitörler' seçeneğini işaretleyin.",
                    parent=root,
                )
                return False
            monitors_val: str | list[int] = sorted(selected)
        else:
            monitors_val = "all"

        new_cfg = AppConfig(
            mode=mode_var.get(),
            opaque=bool(opaque_var.get()),
            monitors=monitors_val,
            rate=cfg.rate,
            chunk=cfg.chunk,
            sink_source=sink_var.get().strip(),
            bass_gain=float(bass_gain_var.get()),
            mid_gain=float(mid_gain_var.get()),
            high_gain=float(high_gain_var.get()),
            attack_tau=float(attack_var.get()),
            release_tau=float(release_var.get()),
            silence_threshold=float(silence_var.get()),
            idle_after_seconds=float(idle_sec_var.get()),
            idle_fps=max(int(round(idle_fps_var.get())), 1),
            use_album_colors=bool(use_album_var.get()),
            preferred_player=player_var.get().strip() or "spotify",
            color_poll_seconds=cfg.color_poll_seconds,
            color_lerp_tau=float(lerp_var.get()),
            default_palette=[v.get().strip() for v in color_vars],
            edge_base_width=float(base_width_var.get()),
            edge_bass_width=float(bass_width_var.get()),
            glow_intensity=float(intensity_var.get()),
        )
        save_config(new_cfg)
        _set_autostart(bool(autostart_var.get()))
        cfg.monitors = new_cfg.monitors
        return True

    def on_save() -> None:
        if collect_and_save():
            status_var.set("✓ Ayarlar kaydedildi (uygulamak için 'Kaydet ve Uygula' basın)")
            status_lbl.configure(fg=ACCENT)

    def on_apply() -> None:
        if not collect_and_save():
            return
        stop_existing_instance()
        subprocess.Popen(
            [sys.executable, "-m", "audio_wall"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=os.environ.copy(),
            start_new_session=True,
        )
        status_var.set("↻ Yeniden başlatılıyor...")
        status_lbl.configure(fg=ACCENT)
        root.after(1100, lambda: refresh_status(False))

    def on_stop() -> None:
        stop_existing_instance()
        status_var.set("○ Durduruldu")
        status_lbl.configure(fg=MUTED)
        root.after(600, lambda: refresh_status(False))

    ttk.Button(btn_row, text="Durdur", style="Danger.TButton", command=on_stop).pack(side="left")
    def on_open_music() -> None:
        sys_py = "/usr/bin/python3" if Path("/usr/bin/python3").exists() else "python3"
        src_root = str(Path(__file__).resolve().parent.parent)
        env = os.environ.copy()
        existing_pp = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = f"{src_root}:{existing_pp}" if existing_pp else src_root
        subprocess.Popen(
            [sys_py, "-m", "audio_wall.music_window"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env,
            start_new_session=True,
        )

    ttk.Button(btn_row, text="Müzik Modu", command=on_open_music).pack(side="left", padx=(8, 0))
    ttk.Button(btn_row, text="Kaydet ve Uygula", style="Accent.TButton", command=on_apply).pack(side="right")
    ttk.Button(btn_row, text="Kaydet", command=on_save).pack(side="right", padx=(0, 8))

    mode_var.trace_add("write", update_monitor_states)
    populate_monitors()
    update_monitor_states()
    refresh_status(True)
    root.mainloop()
