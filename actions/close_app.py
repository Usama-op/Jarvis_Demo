"""Verified, safe application closing (`close_app`).

Preserves Jarvis V12's two-stage graceful close (WM_CLOSE -> validated taskkill
with shell=False) and strict self/protected-process safeguards.
"""
from __future__ import annotations

import platform
import re
import subprocess
import time
from typing import Any, Dict, List, Optional

from core import app_identity

try:
    import psutil
    _PSUTIL_OK = True
except ImportError:
    _PSUTIL_OK = False

_SYSTEM = platform.system()
_SAFE_EXE_RE = re.compile(r"^[A-Za-z0-9._ -]+\.exe$")
_UNSAFE_NAME_RE = re.compile(r"[;&|`$><\r\n\x00]")

user32 = None
if _SYSTEM == "Windows":
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32

PROTECTED_PROCESSES = {
    "system", "system idle process", "registry", "smss.exe", "csrss.exe",
    "wininit.exe", "services.exe", "lsass.exe", "svchost.exe", "fontdrvhost.exe",
    "winlogon.exe", "dwm.exe", "explorer.exe", "python.exe", "pythonw.exe",
    "conhost.exe",
}

CURATED_APPS: Dict[str, Dict[str, Any]] = {
    "notepad": {"process": "notepad.exe", "label": "Notepad"},
    "calculator": {"process": "CalculatorApp.exe", "label": "Calculator"},
    "calc": {"process": "CalculatorApp.exe", "label": "Calculator"},
    "file explorer": {"process": "explorer.exe", "label": "File Explorer", "skip_kill": True},
    "explorer": {"process": "explorer.exe", "label": "File Explorer", "skip_kill": True},
    "task manager": {"process": "Taskmgr.exe", "label": "Task Manager"},
    "taskmgr": {"process": "Taskmgr.exe", "label": "Task Manager"},
    "settings": {"process": "SystemSettings.exe", "label": "Settings"},
    "command prompt": {"process": "cmd.exe", "label": "Command Prompt"},
    "cmd": {"process": "cmd.exe", "label": "Command Prompt"},
    "powershell": {"process": "powershell.exe", "label": "PowerShell"},
    "terminal": {"process": "WindowsTerminal.exe", "label": "Terminal"},
    "wt": {"process": "WindowsTerminal.exe", "label": "Terminal"},
    "paint": {"process": "mspaint.exe", "label": "Paint"},
    "mspaint": {"process": "mspaint.exe", "label": "Paint"},
    "chrome": {"process": "chrome.exe", "label": "Google Chrome"},
    "google chrome": {"process": "chrome.exe", "label": "Google Chrome"},
    "edge": {"process": "msedge.exe", "label": "Microsoft Edge"},
    "msedge": {"process": "msedge.exe", "label": "Microsoft Edge"},
    "firefox": {"process": "firefox.exe", "label": "Firefox"},
    "brave": {"process": "brave.exe", "label": "Brave Browser"},
    "opera": {"process": "opera.exe", "label": "Opera"},
    "spotify": {"process": "Spotify.exe", "label": "Spotify"},
    "vscode": {"process": "Code.exe", "label": "Visual Studio Code"},
    "vs code": {"process": "Code.exe", "label": "Visual Studio Code"},
    "code": {"process": "Code.exe", "label": "Visual Studio Code"},
    "visual studio code": {"process": "Code.exe", "label": "Visual Studio Code"},
    "vlc": {"process": "vlc.exe", "label": "VLC Media Player"},
    "youtube": {"process": None, "label": "YouTube"},
}


def _get_visible_windows() -> List[Dict[str, Any]]:
    if _SYSTEM != "Windows" or not user32:
        return []
    windows: List[Dict[str, Any]] = []

    def enum_cb(hwnd, _extra):
        if user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buff = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buff, length + 1)
                title = buff.value.strip()
                if title and title not in ("Program Manager", "Default IME", "MSCTFIME UI"):
                    pid = wintypes.DWORD()
                    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                    pname = ""
                    if _PSUTIL_OK:
                        try:
                            pname = psutil.Process(pid.value).name()
                        except Exception:
                            pass
                    windows.append({
                        "hwnd": hwnd,
                        "title": title,
                        "pid": pid.value,
                        "process": pname,
                    })
        return True

    try:
        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows(WNDENUMPROC(enum_cb), 0)
    except Exception:
        pass
    return windows


def _pids_for_image(process_name: str) -> List[int]:
    """PIDs with exactly this image name, excluding Jarvis and the processes that started it."""
    if not _PSUTIL_OK or not process_name:
        return []
    target = process_name.lower().strip()
    protected = app_identity._chain_pids()
    try:
        return [
            p.info["pid"] for p in psutil.process_iter(["pid", "name"])
            if (p.info.get("name") or "").lower() == target and p.info.get("pid") not in protected
        ]
    except Exception:
        return []


def _is_process_running(process_name: str) -> bool:
    return bool(_pids_for_image(process_name))


def _find_target_windows(label: str, process_name: Optional[str] = None) -> List[Dict[str, Any]]:
    """Windows to close. Known apps match by process or exact title, never by loose title text."""
    q = label.lower().strip()
    protected = app_identity._chain_pids()
    windows = [w for w in _get_visible_windows() if w.get("pid") not in protected]
    image = (process_name or "").lower()
    if image and image not in PROTECTED_PROCESSES:
        return [w for w in windows if w["process"].lower() == image or w["title"].lower() == q]
    exact = [w for w in windows if q == w["title"].lower() or q in (w["process"].lower(), w["process"].lower().removesuffix(".exe"))]
    if exact or len(q) < 4:
        return exact
    return [w for w in windows if q in w["title"].lower() or q in w["process"].lower()]


def _wait_for_close(label: str, process_name: Optional[str], timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _find_target_windows(label, process_name) and not (process_name and _is_process_running(process_name)):
            return True
        time.sleep(0.25)
    return False


def _run_taskkill(process_image: str, force: bool = False) -> tuple[bool, bool]:
    """Run taskkill cleanly without shell=True. Returns (ok, access_denied)."""
    if not _SAFE_EXE_RE.match(process_image):
        return False, False
    if process_image.lower() in PROTECTED_PROCESSES:
        return False, True
    pids = _pids_for_image(process_image)
    if not pids:
        return False, False
    cmd = ["taskkill"]
    for pid in pids:
        cmd += ["/PID", str(pid)]
    if force:
        cmd.append("/F")
    flags = subprocess.CREATE_NO_WINDOW if _SYSTEM == "Windows" else 0
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=8, creationflags=flags)
        out_l = ((r.stdout or "") + " " + (r.stderr or "")).lower()
        denied = r.returncode != 0 and "access is denied" in out_l
        return r.returncode == 0, denied
    except Exception:
        return False, False


def close_application(app_name: str, force: bool = False) -> str:
    raw = str(app_name or "").strip()
    if not raw:
        return "Please specify an application name to close."
    if len(raw) > 120 or _UNSAFE_NAME_RE.search(raw):
        return "Invalid application name."

    norm = raw.lower()
    entry = CURATED_APPS.get(norm)
    if not entry and len(norm) >= 4:
        for k, v in CURATED_APPS.items():
            if app_identity._contains_word(norm, k):
                entry = v
                break

    label = entry["label"] if entry else raw
    process_image = entry.get("process") if entry else None

    if process_image and process_image.lower() in PROTECTED_PROCESSES and not (entry and entry.get("skip_kill")):
        return f"{label} is a protected system process and cannot be terminated."

    target_windows = _find_target_windows(label, process_image)

    is_running = bool(target_windows) or (bool(process_image) and _is_process_running(process_image))
    if not is_running and not entry and _PSUTIL_OK:
        wanted = norm.removesuffix(".exe")
        protected = app_identity._chain_pids()
        for p in psutil.process_iter(["pid", "name"]):
            pname = (p.info.get("name") or "")
            if (
                pname.lower().removesuffix(".exe") == wanted
                and pname.lower() not in PROTECTED_PROCESSES
                and p.info.get("pid") not in protected
            ):
                process_image = pname
                is_running = True
                break

    if not is_running:
        return f"{label} doesn't appear to be open or running right now."

    # Stage 1: Polite WM_CLOSE
    closed_via_window = False
    if target_windows and _SYSTEM == "Windows" and user32:
        for win in target_windows:
            try:
                user32.PostMessageW(win["hwnd"], 0x0010, 0, 0)
                closed_via_window = True
            except Exception:
                pass
        if _wait_for_close(label, process_image, timeout=3.0):
            return f"Closed {label}."

    # Stage 2: Verified process termination (shell=False)
    if process_image and not (entry and entry.get("skip_kill")):
        if process_image.lower() in PROTECTED_PROCESSES:
            return f"{label} is protected and was not terminated."
        _, denied = _run_taskkill(process_image, force=force)
        if _wait_for_close(label, process_image, timeout=2.5):
            return f"Closed {label}."
        if denied:
            return f"{label} requires administrator privileges to close."
        if not force:
            return f"{label} is still open (it may have unsaved work). Ask to force close it if you want."

    if closed_via_window:
        return f"Sent close request to {label}."
    return f"Attempted to close {label}, but could not confirm it exited."


def close_app(parameters: Optional[Dict[str, Any]] = None) -> str:
    params = parameters or {}
    app_name = str(
        params.get("app_name") or params.get("name") or params.get("application") or ""
    ).strip()
    force = bool(params.get("force", False))
    return close_application(app_name, force=force)


TOOL: Dict[str, Any] = {
    "name": "close_app",
    "description": (
        "Closes an open desktop application (e.g. Notepad, Chrome, Calculator, Spotify, VS Code, or browser window playing YouTube). "
        "Verifies the application is actually running before reporting closure."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "app_name": {
                "type": "STRING",
                "description": "Name of the application to close.",
            },
            "force": {
                "type": "BOOLEAN",
                "description": "Optional: force close if the app does not respond to a normal close.",
            },
        },
        "required": ["app_name"],
    },
    "handler": close_app,
}
