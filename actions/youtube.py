"""YouTube video playback control for Jarvis V12 Public Demo.

Supports:
- Resolving top matching non-Shorts video on YouTube and opening it in the default browser.
- Direct validated YouTube URLs (`youtube.com`, `youtu.be`).
- Active-window playback controls: play, play_fullscreen, pause ('k'), resume ('k'), and toggle_fullscreen ('f').
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from typing import Any, Dict, Optional
from urllib.parse import quote_plus, urlparse

try:
    import requests
    _REQUESTS_OK = True
except ImportError:
    _REQUESTS_OK = False

_IS_WINDOWS = sys.platform == "win32"
_YT_VIDEO_FILTER = "EgIQAQ%3D%3D"
_ALLOWED_YT_HOSTS = {
    "youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be",
}
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}
GENERIC_MUSIC_TERMS = {
    "", "music", "songs", "song", "some music", "a song", "video",
    "something", "anything", "something good", "good music", "popular music", "hits",
}


def is_valid_youtube_url(url: str) -> bool:
    try:
        parsed = urlparse(str(url or "").strip())
        if parsed.scheme not in ("http", "https"):
            return False
        return (parsed.hostname or "").lower() in _ALLOWED_YT_HOSTS
    except Exception:
        return False


def _clean_query(raw_query: str, fullscreen_param: bool = False) -> tuple[str, bool]:
    q = (raw_query or "").strip()
    is_fs = bool(fullscreen_param)

    for pat in (r"\b(?:in|on|at|with|to)?\s*full[\s-]*screen\b", r"\b(?:in|on|at|with|to)?\s*fullscreen\b"):
        if re.search(pat, q, re.IGNORECASE):
            is_fs = True
            q = re.sub(pat, " ", q, flags=re.IGNORECASE)

    q = re.sub(r"\b(?:on|in|from|via|at)?\s*youtube\b", " ", q, flags=re.IGNORECASE)
    q = re.sub(
        r"^(?:please\s+)?(?:could\s+you\s+|can\s+you\s+)?(?:play|watch|put\s+on|listen\s+to|search\s+for|open|stream)\s+",
        " ", q, flags=re.IGNORECASE,
    )
    q = re.sub(r"\s+", " ", q).strip()
    q = re.sub(r"^(?:for|to|on|in|at|from)\s+", "", q, flags=re.IGNORECASE).strip()

    if q.lower() in GENERIC_MUSIC_TERMS or not q:
        q = "popular music hits"
    return q, is_fs


def _scrape_top_video(query: str) -> Optional[Dict[str, str]]:
    if not _REQUESTS_OK:
        return None
    search_url = f"https://www.youtube.com/results?search_query={quote_plus(query)}&sp={_YT_VIDEO_FILTER}"
    try:
        r = requests.get(search_url, headers=_HEADERS, timeout=8)
        html = r.text
        match = re.search(r"var ytInitialData = (\{.*?\});</script>", html) or re.search(
            r"ytInitialData\s*=\s*(\{.+?\});", html
        )
        if match:
            try:
                data = json.loads(match.group(1))
                sections = (
                    data.get("contents", {})
                    .get("twoColumnSearchResultsRenderer", {})
                    .get("primaryContents", {})
                    .get("sectionListRenderer", {})
                    .get("contents", [])
                )
                for sec in sections:
                    for it in sec.get("itemSectionRenderer", {}).get("contents", []):
                        vr = it.get("videoRenderer")
                        if vr and "videoId" in vr:
                            vid = vr["videoId"]
                            if f"/shorts/{vid}" in html:
                                continue
                            title = vr.get("title", {}).get("runs", [{}])[0].get("text", "") or query
                            return {
                                "id": vid,
                                "url": f"https://www.youtube.com/watch?v={vid}",
                                "title": title,
                            }
            except Exception:
                pass

        for vid in re.findall(r'"videoId"\s*:\s*"([A-Za-z0-9_-]{11})"', html):
            if f"/shorts/{vid}" not in html:
                return {"id": vid, "url": f"https://www.youtube.com/watch?v={vid}", "title": query}
    except Exception:
        pass
    return None


def _open_url(url: str) -> None:
    if not is_valid_youtube_url(url):
        raise ValueError("Refused non-YouTube URL.")
    if _IS_WINDOWS:
        try:
            os.startfile(url)  # noqa: S606 - strictly validated YouTube HTTPS URL
            return
        except Exception:
            pass
    webbrowser.open(url)


def _find_youtube_window() -> Optional[int]:
    if not _IS_WINDOWS:
        return None
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        yt_hwnds: list[int] = []

        def enum_cb(hwnd, _):
            if user32.IsWindowVisible(hwnd):
                length = user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buf = ctypes.create_unicode_buffer(length + 1)
                    user32.GetWindowTextW(hwnd, buf, length + 1)
                    if "youtube" in buf.value.lower():
                        yt_hwnds.append(hwnd)
            return True

        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows(WNDENUMPROC(enum_cb), 0)
        return yt_hwnds[0] if yt_hwnds else None
    except Exception:
        return None


def _send_youtube_key(vk_code: int) -> bool:
    if not _IS_WINDOWS:
        return False
    try:
        import ctypes
        user32 = ctypes.windll.user32
        hwnd = _find_youtube_window()
        if not hwnd:
            return False
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, 9)
        user32.SetForegroundWindow(hwnd)
        time.sleep(0.08)
        if user32.GetForegroundWindow() != hwnd:
            return False  # focus refused: the key would go to another window
        scan = user32.MapVirtualKeyW(vk_code, 0)
        user32.keybd_event(vk_code, scan, 0, 0)
        time.sleep(0.06)
        user32.keybd_event(vk_code, scan, 2, 0)
        return True
    except Exception:
        return False


def youtube_play(parameters: Optional[Dict[str, Any]] = None) -> str:
    """Play, pause, resume, or toggle fullscreen for YouTube videos."""
    params = parameters or {}
    action = str(params.get("action", "play")).strip().lower()
    raw_query = str(params.get("query", "")).strip()
    raw_url = str(params.get("url", "")).strip()
    fs_param = bool(params.get("fullscreen", False)) or action == "play_fullscreen"

    if action in ("pause", "resume", "unpause"):
        ok = _send_youtube_key(0x4B)  # 'k'
        if ok:
            return "Paused YouTube playback." if action == "pause" else "Resumed YouTube playback."
        return "Could not reach an active YouTube window."

    if action in ("toggle_fullscreen", "fullscreen"):
        if _send_youtube_key(0x46):  # 'f'
            return "Toggled YouTube fullscreen."
        return "Could not reach an active YouTube window."

    if action not in ("play", "play_fullscreen"):
        return f"Unknown YouTube action '{action}'. Use: play, play_fullscreen, pause, resume, toggle_fullscreen."

    if raw_url:
        if not is_valid_youtube_url(raw_url):
            return "Only valid YouTube URLs (youtube.com or youtu.be) are allowed."
        _open_url(raw_url)
        return "Playing the requested YouTube video."

    clean_q, is_fs = _clean_query(raw_query, fs_param)
    top = _scrape_top_video(clean_q)
    if top:
        _open_url(top["url"])
        if is_fs and _IS_WINDOWS:
            def _fs_later():
                time.sleep(2.5)
                _send_youtube_key(0x46)
            threading.Thread(target=_fs_later, daemon=True, name="yt-fullscreen").start()
        return f"Now playing: {top['title']} on YouTube" + (" in fullscreen." if is_fs else ".")

    search_url = f"https://www.youtube.com/results?search_query={quote_plus(clean_q)}&sp={_YT_VIDEO_FILTER}"
    _open_url(search_url)
    return f"Opened YouTube search for '{clean_q}'."


TOOL: Dict[str, Any] = {
    "name": "youtube_play",
    "description": (
        "Plays music or videos on YouTube in the user's browser and controls playback "
        "(play, play_fullscreen, pause, resume, toggle_fullscreen)."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "play | play_fullscreen | pause | resume | toggle_fullscreen (default: play)",
            },
            "query": {
                "type": "STRING",
                "description": "Song name, artist, or video search query.",
            },
            "url": {
                "type": "STRING",
                "description": "Optional direct YouTube video URL.",
            },
            "fullscreen": {
                "type": "BOOLEAN",
                "description": "True if the user requested fullscreen playback.",
            },
        },
        "required": [],
    },
    "handler": youtube_play,
}
