# Portions adapted from Mark LVI (MARK 56 - JARVIS) by FatihMakes,
# https://github.com/FatihMakes/Mark-LVI - licensed CC BY-NC 4.0
# (NonCommercial). Modified for Jarvis. See THIRD_PARTY_NOTICES.md.
"""Windows process and window identity resolution for safe app launching and closing."""
from __future__ import annotations

import os
import platform
import re
import sys
import time
import unicodedata
from dataclasses import dataclass, field
from typing import Optional

try:
    import psutil
    _PSUTIL = True
except ImportError:
    psutil = None  # type: ignore[assignment]
    _PSUTIL = False

_OS = platform.system()
_PUNCT = re.compile(r"[^\w]|_", re.UNICODE)


def fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", str(text or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return _PUNCT.sub("", text).casefold()


ALIASES: dict[str, str] = {
    "chrome": "chrome",
    "google chrome": "chrome",
    "firefox": "firefox",
    "edge": "msedge",
    "microsoft edge": "msedge",
    "brave": "brave",
    "opera": "opera",
    "spotify": "Spotify",
    "vlc": "vlc",
    "vscode": "code",
    "vs code": "code",
    "visual studio code": "code",
    "code": "code",
    "terminal": "wt",
    "cmd": "cmd.exe",
    "command prompt": "cmd.exe",
    "powershell": "powershell.exe",
    "notepad": "notepad.exe",
    "explorer": "explorer.exe",
    "file explorer": "explorer.exe",
    "task manager": "taskmgr.exe",
    "settings": "ms-settings:",
    "calculator": "calc.exe",
    "calc": "calc.exe",
    "paint": "mspaint.exe",
}


def _contains_word(phrase: str, word: str) -> bool:
    start = phrase.find(word)
    while start != -1:
        end = start + len(word)
        before_ok = start == 0 or not phrase[start - 1].isalnum()
        after_ok = end == len(phrase) or not phrase[end].isalnum()
        if before_ok and after_ok:
            return True
        start = phrase.find(word, start + 1)
    return False


def launcher_name(spoken: str) -> str:
    key = (spoken or "").lower().strip()
    if not key:
        return spoken
    if key in ALIASES:
        return ALIASES[key]
    for alias in sorted(ALIASES, key=len, reverse=True):
        if _contains_word(key, alias):
            return ALIASES[alias]
    return spoken


def spelling_variants(spoken: str) -> list[str]:
    out: list[str] = []
    for candidate in (spoken, launcher_name(spoken)):
        folded = fold(candidate)
        if folded and folded not in out:
            out.append(folded)
    return out


_OWN_EXES: Optional[set[str]] = None


def _chain_pids() -> set[int]:
    """This process and its ancestors. Children are apps we launched, so they stay closable."""
    pids = {os.getpid()}
    if not _PSUTIL:
        return pids
    try:
        me = psutil.Process(os.getpid())
        parent, seen = me.parent(), set()
        while parent is not None and parent.pid not in seen and parent.pid > 1:
            seen.add(parent.pid)
            pids.add(parent.pid)
            try:
                parent = parent.parent()
            except Exception:
                break
    except Exception:
        pass
    return pids


def own_exes(chain: Optional[set[int]] = None) -> set[str]:
    global _OWN_EXES
    if _OWN_EXES is not None:
        return _OWN_EXES
    if not _PSUTIL:
        _OWN_EXES = set()
        return _OWN_EXES
    found: set[str] = set()
    if sys.executable:
        found.add(os.path.normcase(sys.executable))
    for pid in (chain or _chain_pids()):
        try:
            exe = psutil.Process(pid).exe()
            if exe:
                found.add(os.path.normcase(exe))
        except Exception:
            continue
    _OWN_EXES = found
    return _OWN_EXES


def _own_stem() -> str:
    return fold(os.path.splitext(os.path.basename(sys.executable or ""))[0])


def _windows_by_pid() -> dict[int, list[str]]:
    if _OS != "Windows":
        return {}
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        titles: dict[int, list[str]] = {}
        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _collect(hwnd, _lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            titles.setdefault(int(pid.value), []).append(buf.value)
            return True

        user32.EnumWindows(WNDENUMPROC(_collect), 0)
        return titles
    except Exception:
        return {}


@dataclass
class Match:
    pid: int
    name: str
    score: int
    is_self: bool
    titles: list[str] = field(default_factory=list)

    @property
    def label(self) -> str:
        stem = os.path.splitext(self.name or "")[0]
        return stem or self.name or f"pid {self.pid}"


_EXACT = 100
_PREFIX = 60
_CONTAINS = 30
_TITLE_ONLY = 20
_HAS_WINDOW = 5
_MIN_PARTIAL = 4


def _score(query: str, process_name: str, titles: list[str]) -> int:
    stem = fold(os.path.splitext(process_name or "")[0])
    if not stem:
        return 0
    if stem == query:
        return _EXACT
    if len(query) < _MIN_PARTIAL:
        return 0
    if stem.startswith(query) or query.startswith(stem):
        return _PREFIX
    if query in stem:
        return _CONTAINS
    if any(query in fold(t) for t in titles):
        return _TITLE_ONLY
    return 0


def running(spoken: str, include_self: bool = False) -> list[Match]:
    if not _PSUTIL:
        return []
    queries = spelling_variants(spoken)
    if not queries:
        return []

    chain = _chain_pids()
    ours = own_exes(chain)
    titles_by_pid = _windows_by_pid()
    out: list[Match] = []

    try:
        procs = list(psutil.process_iter(["pid", "name", "exe"]))
    except Exception:
        return []

    for proc in procs:
        try:
            pid = proc.info.get("pid")
            name = proc.info.get("name") or ""
            if not pid or not name:
                continue
            titles = titles_by_pid.get(pid, [])
            best = max((_score(q, name, titles) for q in queries), default=0)
            if best <= 0:
                continue
            if titles:
                best += _HAS_WINDOW
            exe = proc.info.get("exe")
            if exe:
                is_own_binary = os.path.normcase(exe) in ours
            else:
                is_own_binary = fold(os.path.splitext(name)[0]) == _own_stem()
            is_self = pid in chain or is_own_binary
            if is_self and not include_self:
                continue
            out.append(Match(pid=pid, name=name, score=best, is_self=is_self, titles=titles))
        except Exception:
            continue

    out.sort(key=lambda m: (-m.score, m.pid))
    return out


def snapshot() -> set[int]:
    if not _PSUTIL:
        return set()
    try:
        return set(psutil.pids())
    except Exception:
        return set()


def wait_for_launch(spoken: str, before: set[int], timeout: float = 3.0, poll: float = 0.2) -> Optional[Match]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for match in running(spoken):
            if match.pid not in before:
                return match
        time.sleep(poll)
    return None


def _hwnds_for(pid: int) -> list[int]:
    if _OS != "Windows":
        return []
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        found: list[int] = []
        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _collect(hwnd, _lparam):
            if user32.IsWindowVisible(hwnd):
                owner = wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
                if int(owner.value) == pid:
                    found.append(int(hwnd))
            return True

        user32.EnumWindows(WNDENUMPROC(_collect), 0)
        return found
    except Exception:
        return []


def focus(match: Match) -> bool:
    if _OS != "Windows":
        return False
    hwnds = _hwnds_for(match.pid)
    if not hwnds:
        return False
    try:
        import ctypes
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        SW_RESTORE = 9

        def _raise(hwnd) -> bool:
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, SW_RESTORE)
            if user32.SetForegroundWindow(hwnd):
                return True
            fore = user32.GetForegroundWindow()
            if not fore:
                return False
            their = user32.GetWindowThreadProcessId(fore, None)
            ours = kernel32.GetCurrentThreadId()
            if their == ours:
                return False
            if not user32.AttachThreadInput(ours, their, True):
                return False
            try:
                user32.BringWindowToTop(hwnd)
                return bool(user32.SetForegroundWindow(hwnd))
            finally:
                user32.AttachThreadInput(ours, their, False)

        for hwnd in hwnds:
            if _raise(hwnd):
                return True
        return False
    except Exception:
        return False
