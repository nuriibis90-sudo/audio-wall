(function () {
  "use strict";

  const TOKEN = new URLSearchParams(window.location.search).get("token") || "";
  const AUTH_HEADERS = { "X-AudioWall-Token": TOKEN };

  function init() {
    const rootStyle = document.documentElement.style;
    const body = document.body;

    const elTitle = document.getElementById("track-title");
    const elArtist = document.getElementById("track-artist");
    const elAlbum = document.getElementById("track-album");
    const elArtImg = document.getElementById("art-img");
    const elArtPh = document.getElementById("art-placeholder");
    const elProgBar = document.getElementById("progress-bar");
    const elProgFill = document.getElementById("progress-fill");
    const elTimeCur = document.getElementById("time-cur");
    const elTimeDur = document.getElementById("time-dur");
    const elBtnPlay = document.getElementById("btn-play");
    const elBtnPrev = document.getElementById("btn-prev");
    const elBtnNext = document.getElementById("btn-next");
    const elIconPlay = document.getElementById("icon-play");
    const elIconPause = document.getElementById("icon-pause");
    const elBtnMode = document.getElementById("btn-mode");
    const elModeLabel = document.getElementById("mode-label");
    const elIconMini = document.getElementById("mode-icon-mini");
    const elIconLarge = document.getElementById("mode-icon-large");
    const elBtnPin = document.getElementById("btn-pin");
    const elLyricsVp = document.getElementById("lyrics-viewport");
    const elLyricsList = document.getElementById("lyrics-list");
    const elLyricsBadge = document.getElementById("lyrics-badge");
    const elBtnResync = document.getElementById("btn-resync");

    let uiMode = "large";
    let pinned = false;
    let pollInFlight = false;
    let lyricsInFlight = false;

    let lastTrackKey = "";
    let lastArtVersion = -1;
    let lastLyricsVersion = -1;

    let trackStatus = "Stopped";
    let trackDuration = 0;
    let basePos = 0;
    let basePosAt = performance.now();
    let isAd = false;

    let lyricsStatus = "empty";
    let lyricLines = [];
    let lyricNodes = [];
    let activeIdx = -1;
    let userScrollUntil = 0;
    let isProgrammaticScroll = false;
    let progScrollTimer = null;

    function postNative(payload) {
      try {
        if (window.webkit && window.webkit.messageHandlers && window.webkit.messageHandlers.audioWall) {
          window.webkit.messageHandlers.audioWall.postMessage(JSON.stringify(payload));
        }
      } catch (_err) {}
    }

    function formatTime(sec) {
      if (!Number.isFinite(sec) || sec < 0) return "0:00";
      const s = Math.floor(sec);
      const m = Math.floor(s / 60);
      const r = s % 60;
      return m + ":" + String(r).padStart(2, "0");
    }

    function getInterpolatedPos() {
      let p = basePos;
      if (trackStatus === "Playing") {
        p += Math.max(0, (performance.now() - basePosAt) / 1000);
      }
      if (trackDuration > 0) {
        p = Math.min(p, trackDuration);
      }
      return Math.max(0, p);
    }

    function updatePadding() {
      const pad = Math.max(70, Math.round(elLyricsVp.clientHeight * 0.38));
      elLyricsList.style.paddingTop = pad + "px";
      elLyricsList.style.paddingBottom = pad + "px";
    }

    if (typeof ResizeObserver !== "undefined") {
      new ResizeObserver(updatePadding).observe(elLyricsVp);
    } else {
      window.addEventListener("resize", updatePadding);
    }
    updatePadding();

    function setUiMode(mode, notifyNative) {
      uiMode = mode === "mini" ? "mini" : "large";
      body.classList.toggle("mode-mini", uiMode === "mini");
      body.classList.toggle("mode-large", uiMode === "large");
      elModeLabel.textContent = uiMode === "mini" ? "Büyük" : "Mini";
      elIconMini.style.display = uiMode === "mini" ? "none" : "";
      elIconLarge.style.display = uiMode === "mini" ? "" : "none";
      if (notifyNative) {
        postNative({ cmd: "set_mode", mode: uiMode });
      }
      setTimeout(function () {
        updatePadding();
        scrollToActive(true);
      }, 120);
    }

    window.__setAudioWallMode = function (mode) {
      setUiMode(mode, false);
    };

    elBtnMode.addEventListener("click", function () {
      setUiMode(uiMode === "mini" ? "large" : "mini", true);
    });

    elBtnPin.addEventListener("click", function () {
      pinned = !pinned;
      elBtnPin.classList.toggle("active", pinned);
      postNative({ cmd: "toggle_pin", pinned: pinned });
    });

    async function sendControl(action) {
      try {
        await fetch("/api/control", {
          method: "POST",
          headers: Object.assign({ "Content-Type": "application/json" }, AUTH_HEADERS),
          body: JSON.stringify({ action: action }),
        });
        setTimeout(pollState, 120);
      } catch (_err) {}
    }

    async function seekTo(position) {
      if (isAd || !Number.isFinite(position)) return;
      const target = Math.max(0, trackDuration > 0 ? Math.min(position, trackDuration - 0.1) : position);
      basePos = target;
      basePosAt = performance.now();
      userScrollUntil = 0;
      elBtnResync.style.display = "none";
      updateActiveLine(target, true);

      try {
        await fetch("/api/seek", {
          method: "POST",
          headers: Object.assign({ "Content-Type": "application/json" }, AUTH_HEADERS),
          body: JSON.stringify({ position: target }),
        });
      } catch (_err) {}
    }

    elBtnPlay.addEventListener("click", function () { sendControl("play-pause"); });
    elBtnPrev.addEventListener("click", function () { sendControl("previous"); });
    elBtnNext.addEventListener("click", function () { sendControl("next"); });

    elProgBar.addEventListener("click", function (ev) {
      if (trackDuration <= 0 || isAd) return;
      const rect = elProgBar.getBoundingClientRect();
      const ratio = Math.max(0, Math.min(1, (ev.clientX - rect.left) / Math.max(1, rect.width)));
      seekTo(ratio * trackDuration);
    });

    elLyricsVp.addEventListener("wheel", function () {
      if (lyricsStatus === "synced") {
        userScrollUntil = performance.now() + 4000;
        elBtnResync.style.display = "";
      }
    }, { passive: true });

    elLyricsVp.addEventListener("scroll", function () {
      if (isProgrammaticScroll || lyricsStatus !== "synced") return;
      if (performance.now() < userScrollUntil + 100) {
        elBtnResync.style.display = "";
      }
    }, { passive: true });

    elBtnResync.addEventListener("click", function () {
      userScrollUntil = 0;
      elBtnResync.style.display = "none";
      scrollToActive(false);
    });

    function scrollToActive(instant) {
      if (lyricsStatus !== "synced" || activeIdx < 0 || !lyricNodes[activeIdx]) return;
      const el = lyricNodes[activeIdx];
      const targetTop = el.offsetTop - elLyricsVp.clientHeight / 2 + el.offsetHeight / 2;
      isProgrammaticScroll = true;
      elLyricsVp.scrollTo({
        top: Math.max(0, targetTop),
        behavior: instant ? "auto" : "smooth",
      });
      if (progScrollTimer) clearTimeout(progScrollTimer);
      progScrollTimer = setTimeout(function () {
        isProgrammaticScroll = false;
      }, instant ? 40 : 480);
    }

    function renderStateMessage(kind, title, sub, showRetry) {
      elLyricsList.innerHTML = "";
      lyricNodes = [];
      activeIdx = -1;
      elBtnResync.style.display = "none";
      elLyricsBadge.style.display = "none";

      const wrap = document.createElement("div");
      wrap.className = "lyrics-state";

      if (kind === "loading") {
        const bars = document.createElement("div");
        bars.className = "pulse-bars";
        for (let i = 0; i < 3; i++) {
          bars.appendChild(document.createElement("span"));
        }
        wrap.appendChild(bars);
      }

      const t = document.createElement("div");
      t.className = "state-title";
      t.textContent = title;
      wrap.appendChild(t);

      if (sub) {
        const s = document.createElement("div");
        s.className = "state-sub";
        s.textContent = sub;
        wrap.appendChild(s);
      }

      if (showRetry) {
        const btn = document.createElement("button");
        btn.className = "retry-btn";
        btn.textContent = "Tekrar Dene";
        btn.addEventListener("click", function () {
          fetchLyrics(true);
        });
        wrap.appendChild(btn);
      }

      elLyricsList.appendChild(wrap);
    }

    function renderLyrics(data) {
      lyricsStatus = data.status || "empty";
      lyricLines = Array.isArray(data.lines) ? data.lines : [];
      lyricNodes = [];
      activeIdx = -1;

      if (isAd) {
        renderStateMessage("info", "Reklam oynatılıyor", "Şarkı başladığında sözler otomatik yüklenecek", false);
        return;
      }
      if (lyricsStatus === "loading") {
        renderStateMessage("loading", "Sözler aranıyor...", "LRCLIB üzerinden senkronize metin kontrol ediliyor", false);
        return;
      }
      if (lyricsStatus === "instrumental") {
        renderStateMessage("info", "Enstrümantal parça", "Bu şarkıda söz bulunmuyor", false);
        return;
      }
      if (lyricsStatus === "not_found") {
        renderStateMessage("info", "Söz bulunamadı", "Bu parça için LRCLIB kaydı henüz yok", true);
        return;
      }
      if (lyricsStatus === "error") {
        renderStateMessage("info", "Bağlantı hatası", "Sözler alınamadı, internet bağlantınızı kontrol edin", true);
        return;
      }
      if (lyricsStatus === "empty" || lyricLines.length === 0) {
        renderStateMessage("info", "Müzik bekleniyor", "Bir şarkı çaldığınızda sözler burada akacak", false);
        return;
      }

      elLyricsList.innerHTML = "";
      const frag = document.createDocumentFragment();
      const synced = lyricsStatus === "synced";

      elLyricsBadge.style.display = synced ? "none" : "";
      if (!synced) {
        elLyricsBadge.textContent = "Düz metin (senkron yok)";
      }

      for (let i = 0; i < lyricLines.length; i++) {
        const line = lyricLines[i];
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = synced ? "lyric-line dist-far" : "lyric-line plain-line";
        btn.textContent = line.text || "";
        if (synced) {
          btn.addEventListener("click", (function (node, ts) {
            return function () {
              node.classList.add("seeking");
              setTimeout(function () { node.classList.remove("seeking"); }, 220);
              seekTo(ts);
            };
          })(btn, Number(line.time) || 0));
        }
        lyricNodes.push(btn);
        frag.appendChild(btn);
      }

      elLyricsList.appendChild(frag);
      updatePadding();
      if (synced) {
        updateActiveLine(getInterpolatedPos(), true);
      } else {
        elLyricsVp.scrollTo({ top: 0, behavior: "auto" });
      }
    }

    function findActiveIndex(pos) {
      if (!lyricLines.length) return -1;
      let idx = -1;
      for (let i = 0; i < lyricLines.length; i++) {
        if (Number(lyricLines[i].time) <= pos + 0.08) {
          idx = i;
        } else {
          break;
        }
      }
      return idx;
    }

    function updateActiveLine(pos, forceScroll) {
      if (lyricsStatus !== "synced" || !lyricNodes.length) return;
      const newIdx = findActiveIndex(pos);

      if (newIdx !== activeIdx) {
        activeIdx = newIdx;
        for (let i = 0; i < lyricNodes.length; i++) {
          const node = lyricNodes[i];
          node.classList.remove("active", "dist-1", "dist-2", "dist-far");
          if (i === activeIdx) {
            node.classList.add("active");
          } else {
            const d = activeIdx < 0 ? i + 1 : Math.abs(i - activeIdx);
            if (d === 1) node.classList.add("dist-1");
            else if (d === 2) node.classList.add("dist-2");
            else node.classList.add("dist-far");
          }
        }
        if (forceScroll || performance.now() > userScrollUntil) {
          elBtnResync.style.display = "none";
          scrollToActive(false);
        }
      }

      if (activeIdx >= 0 && lyricNodes[activeIdx]) {
        const start = Number(lyricLines[activeIdx].time) || 0;
        const rawNext =
          activeIdx + 1 < lyricLines.length
            ? Number(lyricLines[activeIdx + 1].time)
            : trackDuration > start
              ? trackDuration
              : start + 5.0;
        const span = Math.max(0.4, Math.min(rawNext - start, 10.0));
        const pct = Math.max(0, Math.min(100, ((pos - start) / span) * 100));
        lyricNodes[activeIdx].style.setProperty("--p", pct.toFixed(1) + "%");
      }
    }

    async function fetchLyrics(refresh) {
      if (lyricsInFlight) return;
      lyricsInFlight = true;
      try {
        const url = refresh ? "/api/lyrics?refresh=1" : "/api/lyrics";
        const res = await fetch(url, { headers: AUTH_HEADERS });
        if (res.ok) {
          const data = await res.json();
          lastLyricsVersion = data.version;
          renderLyrics(data);
        }
      } catch (_err) {
      } finally {
        lyricsInFlight = false;
      }
    }

    async function pollState() {
      if (pollInFlight) return;
      pollInFlight = true;
      try {
        const res = await fetch("/api/state", { headers: AUTH_HEADERS });
        if (!res.ok) return;
        const st = await res.json();
        const tr = st.track || {};
        const col = Array.isArray(st.colors) ? st.colors : [];
        const aud = st.audio || {};
        const lyr = st.lyrics || {};

        if (col.length >= 3) {
          rootStyle.setProperty("--c1", col[0]);
          rootStyle.setProperty("--c2", col[1]);
          rootStyle.setProperty("--c3", col[2]);
        }
        rootStyle.setProperty("--bass", String(Math.min(1.5, Math.max(0, Number(aud.bass) || 0))));
        rootStyle.setProperty("--mid", String(Math.min(1.5, Math.max(0, Number(aud.mid) || 0))));
        rootStyle.setProperty("--high", String(Math.min(1.5, Math.max(0, Number(aud.high) || 0))));

        isAd = Boolean(tr.is_ad);
        trackStatus = tr.status || "Stopped";
        trackDuration = Number(tr.duration) || 0;
        basePos = Number(tr.position) || 0;
        basePosAt = performance.now();

        const isPlaying = trackStatus === "Playing";
        elIconPlay.style.display = isPlaying ? "none" : "";
        elIconPause.style.display = isPlaying ? "" : "none";

        if (tr.key) {
          elTitle.textContent = isAd ? "Reklam" : (tr.title || "Bilinmeyen Parça");
          elArtist.textContent = isAd ? "Spotify" : (tr.artist || "");
          elAlbum.textContent = isAd ? "" : (tr.album || "");
        } else {
          elTitle.textContent = "Müzik bekleniyor";
          elArtist.textContent = "Spotify veya bir oynatıcı başlatın";
          elAlbum.textContent = "";
        }

        if (tr.art_version !== lastArtVersion) {
          lastArtVersion = tr.art_version;
          if (tr.has_art) {
            elArtImg.src = "/api/art?token=" + encodeURIComponent(TOKEN) + "&v=" + tr.art_version;
            elArtImg.style.display = "";
            elArtPh.style.display = "none";
          } else {
            elArtImg.style.display = "none";
            elArtPh.style.display = "flex";
          }
        }

        if (tr.key !== lastTrackKey) {
          lastTrackKey = tr.key || "";
          userScrollUntil = 0;
          elBtnResync.style.display = "none";
          elLyricsVp.scrollTo({ top: 0, behavior: "auto" });
        }

        if (lyr.version !== lastLyricsVersion) {
          lastLyricsVersion = lyr.version;
          fetchLyrics(false);
        }
      } catch (_err) {
      } finally {
        pollInFlight = false;
      }
    }

    function frameLoop() {
      const pos = getInterpolatedPos();
      elTimeCur.textContent = formatTime(pos);
      elTimeDur.textContent = formatTime(trackDuration);
      const pct = trackDuration > 0 ? Math.min(100, (pos / trackDuration) * 100) : 0;
      elProgFill.style.width = pct.toFixed(2) + "%";
      updateActiveLine(pos, false);
      requestAnimationFrame(frameLoop);
    }

    renderStateMessage("info", "Müzik bekleniyor", "Bir şarkı çaldığınızda sözler burada akacak", false);
    pollState();
    setInterval(pollState, 100);
    requestAnimationFrame(frameLoop);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();

(function () {
  "use strict";

  function parseHex(hex, fallback) {
    if (typeof hex !== "string") return fallback;
    const h = hex.trim().replace(/^#/, "");
    if (!/^[0-9a-fA-F]{6}$/.test(h)) return fallback;
    return [
      parseInt(h.slice(0, 2), 16),
      parseInt(h.slice(2, 4), 16),
      parseInt(h.slice(4, 6), 16),
    ];
  }

  function startEdgeGlow() {
    let canvas = document.getElementById("edge-canvas");
    if (!canvas) {
      canvas = document.createElement("canvas");
      canvas.id = "edge-canvas";
      canvas.className = "edge-canvas";
      canvas.setAttribute("aria-hidden", "true");
      document.body.appendChild(canvas);
    }
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let cw = 220;
    let ch = 144;
    let img = ctx.createImageData(cw, ch);
    let data = img.data;

    function syncCanvasSize() {
      const w = Math.max(1, window.innerWidth || 1040);
      const h = Math.max(1, window.innerHeight || 680);
      const maxDim = 220;
      const nextW = w >= h ? maxDim : Math.max(96, Math.round((maxDim * w) / h));
      const nextH = h > w ? maxDim : Math.max(96, Math.round((maxDim * h) / w));
      if (nextW !== cw || nextH !== ch || canvas.width !== cw || canvas.height !== ch) {
        cw = nextW;
        ch = nextH;
        canvas.width = cw;
        canvas.height = ch;
        img = ctx.createImageData(cw, ch);
        data = img.data;
      }
    }

    syncCanvasSize();
    window.addEventListener("resize", syncCanvasSize);

    const root = document.documentElement;
    let c1 = [0, 230, 255];
    let c2 = [255, 41, 133];
    let c3 = [125, 77, 255];
    let bass = 0;
    let mid = 0;
    let high = 0;
    const t0 = performance.now();

    function lerpVec(a, b, k) {
      a[0] += (b[0] - a[0]) * k;
      a[1] += (b[1] - a[1]) * k;
      a[2] += (b[2] - a[2]) * k;
    }

    function tick(now) {
      const st = root.style;
      lerpVec(c1, parseHex(st.getPropertyValue("--c1"), c1), 0.08);
      lerpVec(c2, parseHex(st.getPropertyValue("--c2"), c2), 0.08);
      lerpVec(c3, parseHex(st.getPropertyValue("--c3"), c3), 0.08);

      const tBass = Math.min(1.2, Math.max(0, parseFloat(st.getPropertyValue("--bass")) || 0));
      const tMid = Math.min(1.2, Math.max(0, parseFloat(st.getPropertyValue("--mid")) || 0));
      const tHigh = Math.min(1.2, Math.max(0, parseFloat(st.getPropertyValue("--high")) || 0));
      bass += (tBass - bass) * 0.22;
      mid += (tMid - mid) * 0.18;
      high += (tHigh - high) * 0.2;

      const t = (now - t0) * 0.001;
      const scale = Math.min(cw, ch);
      const baseW = 0.014;
      const bassW = 0.020 * Math.min(1.0, bass);
      const midW = 0.012 * (0.25 + Math.min(1.0, mid));
      const maxReach = (baseW + bassW + midW) * 1.65;
      const brightness = Math.min(1.35, 0.92 + bass * 0.30 + high * 0.22);

      data.fill(0);

      for (let y = 0; y < ch; y++) {
        const v = (y + 0.5) / ch;
        const dy = Math.min(y + 0.5, ch - (y + 0.5)) / scale;
        const rowOffset = y * cw * 4;

        for (let x = 0; x < cw; x++) {
          const dx = Math.min(x + 0.5, cw - (x + 0.5)) / scale;
          if (dx > maxReach && dy > maxReach) continue;

          const d = 1.0 / Math.sqrt(1.0 / (dx * dx + 0.000004) + 1.0 / (dy * dy + 0.000004));
          if (d > maxReach) continue;

          const u = (x + 0.5) / cw;
          const ang = Math.atan2(v - 0.5, u - 0.5);
          const wave = 0.5 + 0.5 * Math.sin(ang * 4.0 + t * 1.45) * Math.cos(ang * 3.0 - t * 0.95);
          const localW = Math.max(0.008, baseW + bassW + midW * wave);
          const norm = d / localW;
          const glow = Math.exp(-Math.pow(norm, 1.65) * 2.2);
          if (glow < 0.015) continue;

          const w1 = 0.55 + 0.45 * Math.sin(ang + t * 0.72);
          const w2 = 0.55 + 0.45 * Math.sin(ang + 2.0944 + t * 0.58);
          const w3 = 0.55 + 0.45 * Math.sin(ang + 4.1888 - t * 0.66);
          const ws = w1 + w2 + w3;

          const idx = rowOffset + x * 4;
          data[idx] = Math.min(255, ((c1[0] * w1 + c2[0] * w2 + c3[0] * w3) / ws) * brightness);
          data[idx + 1] = Math.min(255, ((c1[1] * w1 + c2[1] * w2 + c3[1] * w3) / ws) * brightness);
          data[idx + 2] = Math.min(255, ((c1[2] * w1 + c2[2] * w2 + c3[2] * w3) / ws) * brightness);
          data[idx + 3] = Math.min(255, glow * (155 + bass * 65 + high * 25));
        }
      }

      ctx.putImageData(img, 0, 0);
      requestAnimationFrame(tick);
    }

    requestAnimationFrame(tick);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", startEdgeGlow);
  } else {
    startEdgeGlow();
  }
})();
