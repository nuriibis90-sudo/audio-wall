from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path

from . import __version__

LRCLIB_BASE = "https://lrclib.net/api"
USER_AGENT = f"AudioWall/{__version__} (https://github.com/nuriibis90-sudo/audio-wall)"
MISS_CACHE_TTL_SECONDS = 86400  # 24 saat

_LRC_TIME_RE = re.compile(r"\[(\d{1,3}):(\d{2})(?:[.:](\d{1,3}))?\]")
_CLEAN_SUFFIX_RE = re.compile(
    r"\s*(?:\([^)]*(?:remaster|live|acoustic|radio edit|bonus|version|feat\.?|ft\.?)[^)]*\)"
    r"|\[[^\]]*(?:remaster|live|acoustic|radio edit|bonus|version|feat\.?|ft\.?)[^\]]*\]"
    r"|-\s*(?:\d{4}\s*)?(?:remaster(?:ed)?|live|acoustic|single version|radio edit).*)$",
    re.IGNORECASE,
)


@dataclass
class LyricLine:
    time: float
    text: str


@dataclass
class LyricsResult:
    status: str  # "synced" | "plain" | "instrumental" | "not_found" | "error"
    artist: str
    title: str
    duration: float
    lines: list[LyricLine]
    source: str = "lrclib"
    cached_at: float = 0.0


def _normalize_text(value: str) -> str:
    return " ".join(value.strip().lower().split())


def _clean_title(title: str) -> str:
    cleaned = _CLEAN_SUFFIX_RE.sub("", title).strip()
    return cleaned or title.strip()


def get_cache_dir() -> Path:
    base = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache"))
    return base / "audio-wall" / "lyrics"


def _cache_path(artist: str, title: str, duration: float) -> Path:
    norm_artist = _normalize_text(artist)
    norm_title = _normalize_text(title)
    dur_bucket = int(round(duration)) if duration > 0 else 0
    raw_key = f"{norm_artist}|{norm_title}|{dur_bucket}"
    digest = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:24]
    return get_cache_dir() / f"{digest}.json"


def _load_cache(path: Path) -> LyricsResult | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    status = str(data.get("status", ""))
    cached_at = float(data.get("cached_at", 0.0) or 0.0)
    if status == "error":
        return None
    if status == "not_found" and (time.time() - cached_at) > MISS_CACHE_TTL_SECONDS:
        return None
    raw_lines = data.get("lines", [])
    lines = [
        LyricLine(time=float(item["time"]), text=str(item["text"]))
        for item in raw_lines
        if isinstance(item, dict) and "time" in item and "text" in item
    ]
    return LyricsResult(
        status=status or "not_found",
        artist=str(data.get("artist", "")),
        title=str(data.get("title", "")),
        duration=float(data.get("duration", 0.0) or 0.0),
        lines=lines,
        source=str(data.get("source", "lrclib")),
        cached_at=cached_at,
    )


def _save_cache(path: Path, result: LyricsResult) -> None:
    if result.status == "error":
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(asdict(result), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except OSError:
        pass


def parse_lrc(raw_lrc: str) -> list[LyricLine]:
    parsed: list[LyricLine] = []
    for raw_line in raw_lrc.splitlines():
        matches = list(_LRC_TIME_RE.finditer(raw_line))
        if not matches:
            continue
        text = _LRC_TIME_RE.sub("", raw_line).strip()
        if not text:
            continue
        for match in matches:
            minutes = int(match.group(1))
            seconds = int(match.group(2))
            frac_raw = match.group(3)
            frac = int(frac_raw) / (10 ** len(frac_raw)) if frac_raw else 0.0
            ts = round(minutes * 60 + seconds + frac, 3)
            parsed.append(LyricLine(time=ts, text=text))
    parsed.sort(key=lambda item: item.time)
    return parsed


def parse_plain(raw_plain: str) -> list[LyricLine]:
    return [
        LyricLine(time=0.0, text=line.strip())
        for line in raw_plain.splitlines()
        if line.strip()
    ]


def _http_get_json(
    url: str, params: dict[str, str | int], timeout: float
) -> tuple[object | None, int]:
    query = urllib.parse.urlencode(params)
    full_url = f"{url}?{query}"
    req = urllib.request.Request(full_url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            return json.loads(body), int(resp.status)
    except urllib.error.HTTPError as exc:
        return None, int(exc.code)
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError):
        return None, 0


def _result_from_entry(
    entry: dict, artist: str, title: str, duration: float
) -> LyricsResult | None:
    if entry.get("instrumental") is True:
        return LyricsResult(
            status="instrumental",
            artist=artist,
            title=title,
            duration=duration,
            lines=[],
            cached_at=time.time(),
        )
    synced_raw = entry.get("syncedLyrics")
    if isinstance(synced_raw, str) and synced_raw.strip():
        lines = parse_lrc(synced_raw)
        if lines:
            return LyricsResult(
                status="synced",
                artist=artist,
                title=title,
                duration=duration,
                lines=lines,
                cached_at=time.time(),
            )
    plain_raw = entry.get("plainLyrics")
    if isinstance(plain_raw, str) and plain_raw.strip():
        lines = parse_plain(plain_raw)
        if lines:
            return LyricsResult(
                status="plain",
                artist=artist,
                title=title,
                duration=duration,
                lines=lines,
                cached_at=time.time(),
            )
    return None


def _pick_best_search_entry(items: list, duration: float) -> dict | None:
    candidates: list[tuple[int, float, dict]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        item_dur = item.get("duration")
        dur_diff = (
            abs(float(item_dur) - duration)
            if (duration > 0 and isinstance(item_dur, (int, float)))
            else 0.0
        )
        if duration > 0 and isinstance(item_dur, (int, float)) and dur_diff > 15.0:
            continue
        has_synced = isinstance(item.get("syncedLyrics"), str) and bool(
            item["syncedLyrics"].strip()
        )
        has_plain = isinstance(item.get("plainLyrics"), str) and bool(
            item["plainLyrics"].strip()
        )
        is_inst = item.get("instrumental") is True
        if has_synced:
            rank = 0
        elif is_inst:
            rank = 1
        elif has_plain:
            rank = 2
        else:
            continue
        candidates.append((rank, dur_diff, item))
    if not candidates:
        return None
    candidates.sort(key=lambda tup: (tup[0], tup[1]))
    return candidates[0][2]


def fetch_lyrics(
    artist: str,
    title: str,
    duration: float = 0.0,
    album: str = "",
    timeout: float = 5.0,
    use_cache: bool = True,
) -> LyricsResult:
    clean_artist = artist.strip()
    clean_raw_title = title.strip()
    if not clean_raw_title:
        return LyricsResult(
            status="not_found",
            artist=clean_artist,
            title=clean_raw_title,
            duration=duration,
            lines=[],
            cached_at=time.time(),
        )

    cache_file = _cache_path(clean_artist, clean_raw_title, duration)
    if use_cache:
        cached = _load_cache(cache_file)
        if cached is not None:
            return cached

    had_error = False
    fallback_plain: LyricsResult | None = None

    if clean_artist:
        params: dict[str, str | int] = {
            "artist_name": clean_artist,
            "track_name": clean_raw_title,
        }
        if album.strip():
            params["album_name"] = album.strip()
        if duration > 0:
            params["duration"] = int(round(duration))

        payload, code = _http_get_json(f"{LRCLIB_BASE}/get", params, timeout)
        if code == 200 and isinstance(payload, dict):
            res = _result_from_entry(payload, clean_artist, clean_raw_title, duration)
            if res is not None:
                if res.status in ("synced", "instrumental"):
                    _save_cache(cache_file, res)
                    return res
                fallback_plain = res
        elif code == 0 or code >= 500 or code == 429:
            had_error = True

    simplified_title = _clean_title(clean_raw_title)
    search_pairs: list[tuple[str, str]] = []
    for cand_artist in (
        clean_artist,
        clean_artist.split(",")[0].strip() if "," in clean_artist else "",
    ):
        pair = (cand_artist, simplified_title)
        if pair not in search_pairs and (cand_artist or simplified_title):
            search_pairs.append(pair)

    for q_artist, q_title in search_pairs:
        s_params: dict[str, str | int] = (
            {"track_name": q_title, "artist_name": q_artist}
            if q_artist
            else {"q": q_title}
        )
        payload, code = _http_get_json(f"{LRCLIB_BASE}/search", s_params, timeout)
        if code == 200 and isinstance(payload, list):
            best = _pick_best_search_entry(payload, duration)
            if best is not None:
                res = _result_from_entry(best, clean_artist, clean_raw_title, duration)
                if res is not None:
                    if res.status in ("synced", "instrumental"):
                        _save_cache(cache_file, res)
                        return res
                    if fallback_plain is None:
                        fallback_plain = res
        elif code == 0 or code >= 500 or code == 429:
            had_error = True

    if fallback_plain is not None:
        _save_cache(cache_file, fallback_plain)
        return fallback_plain

    if had_error:
        return LyricsResult(
            status="error",
            artist=clean_artist,
            title=clean_raw_title,
            duration=duration,
            lines=[],
            cached_at=0.0,
        )

    miss = LyricsResult(
        status="not_found",
        artist=clean_artist,
        title=clean_raw_title,
        duration=duration,
        lines=[],
        cached_at=time.time(),
    )
    _save_cache(cache_file, miss)
    return miss


def find_active_line_index(lines: list[LyricLine], position: float) -> int:
    if not lines:
        return -1
    active = -1
    for idx, line in enumerate(lines):
        if line.time <= position + 0.08:
            active = idx
        else:
            break
    return active
