"""Safe, verified Windows application launcher (`open_app`).

Launches applications strictly without `shell=True` using:
1. Focusing an already-running window when present.
2. Executable resolution via PATH (`shutil.which`) and Windows App Paths registry.
3. Start Menu `.lnk` shortcut matching.
4. Explicit safe OS URI schemes (`ms-settings:`, `calculator:`, `spotify:`, `steam:`).
"""
from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, Optional

from core import app_identity
from core.identities import UNSUPPORTED_FEATURE_RESPONSE

_SYSTEM = platform.system()
_UNSAFE_NAME_RE = re.compile(r"[;&|`$><\r\n\x00]")
_URL_LIKE_RE = re.compile(r"^(?:https?://|[a-z0-9\-]+\.(?:com|org|net|io|ai|dev|co|gov|edu)(?:/|$|\?))", re.IGNORECASE)
_ALLOWED_URI_SCHEMES = {"ms-settings", "calculator", "spotify", "steam"}
# Programs that act on the session or machine as soon as they start.
_BLOCKED_PROGRAMS = {"logoff", "shutdown", "tsdiscon", "tscon", "rwinsta", "psshutdown", "slidetoshutdown"}
_BLOCKED_MESSAGE = UNSUPPORTED_FEATURE_RESPONSE


def _is_blocked(name_or_path: str) -> bool:
    base = re.split(r"[\\/]", str(name_or_path).strip().lower())[-1].rstrip(". ")
    return re.sub(r"\.(?:exe|com|lnk)$", "", base).rstrip(". ") in _BLOCKED_PROGRAMS


def _is_launchable(path: str) -> bool:
    """Only real executables; the one script allowed is VS Code's `code.cmd`."""
    p = Path(path)
    suffix = p.suffix.lower()
    return not _is_blocked(path) and (suffix in (".exe", ".com") or (suffix == ".cmd" and p.stem.lower() == "code"))


def _validate_app_name(raw: str) -> tuple[Optional[str], Optional[str]]:
    name = str(raw or "").strip()
    if not name:
        return None, "Please specify an application name to open."
    if len(name) > 120 or _UNSAFE_NAME_RE.search(name):
        return None, "Invalid application name: disallowed characters detected."
    if "\\" in name or "/" in name or ".." in name:
        return None, "Invalid application name: file paths are not allowed."
    if _URL_LIKE_RE.match(name):
        return None, "open_app only launches installed desktop apps, not website URLs."
    if ":" in name:
        scheme = name.split(":", 1)[0].lower()
        if scheme not in _ALLOWED_URI_SCHEMES:
            return None, "Invalid application name: unsupported URI scheme."
    return name, None


def _lookup_app_paths_windows(exe_or_name: str) -> Optional[str]:
    if _SYSTEM != "Windows":
        return None
    try:
        import winreg
        candidates = [exe_or_name]
        if not exe_or_name.lower().endswith(".exe"):
            candidates.append(f"{exe_or_name}.exe")
        subkey_base = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"
        for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            for cand in candidates:
                try:
                    with winreg.OpenKey(root, f"{subkey_base}\\{cand}") as k:
                        val, _ = winreg.QueryValueEx(k, "")
                        if val and Path(val.strip('"')).is_file():
                            return val.strip('"')
                except OSError:
                    continue
    except Exception:
        pass
    return None


def _find_start_menu_shortcut(spoken: str) -> Optional[Path]:
    if _SYSTEM != "Windows":
        return None
    target = app_identity.fold(spoken)
    if not target:
        return None

    dirs = []
    for env_var, tail in (
        ("APPDATA", Path("Microsoft") / "Windows" / "Start Menu" / "Programs"),
        ("PROGRAMDATA", Path("Microsoft") / "Windows" / "Start Menu" / "Programs"),
    ):
        base = os.environ.get(env_var, "").strip()
        if base:
            p = Path(base) / tail
            if p.is_dir():
                dirs.append(p)

    best_partial: Optional[Path] = None
    for root in dirs:
        try:
            for lnk in root.rglob("*.lnk"):
                stem_fold = app_identity.fold(lnk.stem)
                if stem_fold == target:
                    return lnk
                if len(target) >= 4 and best_partial is None and "uninstall" not in stem_fold and (target in stem_fold or stem_fold in target):
                    best_partial = lnk
        except Exception:
            continue
    return best_partial


def _launch_windows(app_name: str, spoken: str) -> tuple[bool, str]:
    # 1. Safe URI schemes (only allowlisted schemes)
    scheme, sep, _rest = app_name.partition(":")
    if sep and scheme.lower() in _ALLOWED_URI_SCHEMES:
        try:
            os.startfile(app_name)  # noqa: S606 - allowlisted URI scheme
            return True, "uri"
        except Exception as exc:
            return False, f"Failed to open {app_name}: {exc}"

    # 2. Executable on PATH
    resolved = shutil.which(app_name)
    if resolved and _is_launchable(resolved):
        try:
            subprocess.Popen([resolved], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True, "path"
        except Exception as exc:
            return False, f"Failed to launch {app_name}: {exc}"

    # 3. Windows App Paths registry
    reg_exe = _lookup_app_paths_windows(app_name) or _lookup_app_paths_windows(spoken)
    if reg_exe and _is_launchable(reg_exe):
        try:
            subprocess.Popen([reg_exe], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True, "registry"
        except Exception as exc:
            return False, f"Failed to launch {app_name}: {exc}"

    # 4. Start Menu shortcut (.lnk)
    lnk = _find_start_menu_shortcut(spoken) or _find_start_menu_shortcut(app_name)
    if lnk is not None:
        try:
            os.startfile(str(lnk))  # noqa: S606 - verified .lnk in Start Menu
            return True, "shortcut"
        except Exception as exc:
            return False, f"Failed to launch shortcut for {spoken}: {exc}"

    return False, f"Could not find '{spoken}' on PATH, App Paths, or Start Menu."


def open_app(parameters: Optional[Dict[str, Any]] = None) -> str:
    """Open an application safely and verify when possible."""
    raw = str((parameters or {}).get("app_name") or "").strip()
    spoken, err = _validate_app_name(raw)
    if err or not spoken:
        return err or "Please specify an application name to open."
    if _is_blocked(spoken) or _is_blocked(app_identity.launcher_name(spoken)):
        return _BLOCKED_MESSAGE

    if _SYSTEM != "Windows":
        return f"Opening desktop apps is only supported on Windows in this demo (requested '{spoken}')."

    # Already running? Focus its window instead of launching a duplicate.
    existing = app_identity.running(spoken, include_self=True)
    for candidate in existing[:6]:
        if app_identity.focus(candidate):
            return f"{candidate.label} is already open — brought it to the front."

    launcher = app_identity.launcher_name(spoken)
    before = app_identity.snapshot()
    ok, detail = _launch_windows(launcher, spoken)
    if not ok and launcher.lower() != spoken.lower():
        ok, detail = _launch_windows(spoken, spoken)

    if not ok:
        return detail

    if detail == "uri":
        return f"Opened {spoken}."

    appeared = app_identity.wait_for_launch(spoken, before, timeout=2.5, poll=0.2)
    if appeared is not None:
        return f"Opened {appeared.label}."
    return f"Requested {spoken} to open."


TOOL: Dict[str, Any] = {
    "name": "open_app",
    "description": (
        "Opens a desktop application on Windows (for example Notepad, Calculator, Chrome, "
        "VS Code, File Explorer, Settings, Spotify, Terminal). Do NOT use this to open web pages "
        "or YouTube videos — use youtube_play for YouTube."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "app_name": {
                "type": "STRING",
                "description": "Name of the application to open (e.g. 'Notepad', 'Calculator', 'Chrome').",
            }
        },
        "required": ["app_name"],
    },
    "handler": open_app,
}
