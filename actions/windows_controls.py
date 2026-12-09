"""Approved Windows system controls: Lock PC, Volume Control, Brightness Control.

Strictly retains only the approved Windows controls from Jarvis V12:
- lock_pc: Locks Windows workstation immediately via `LockWorkStation()`.
- volume_control: Get, set (0-100), increase, decrease, mute/unmute system master volume.
- brightness_control: Get, set (0-100), increase, decrease display brightness.

Never exposes shutdown, restart, sleep, hibernate, sign_out, or arbitrary commands.
"""
from __future__ import annotations

import ctypes
import subprocess
import sys
from contextlib import contextmanager
from typing import Any, Dict, Optional

_IS_WINDOWS = sys.platform == "win32"


@contextmanager
def _com_context():
    """Initialize COM cleanly inside worker threads so pycaw never fails."""
    initialized = False
    if _IS_WINDOWS:
        try:
            import pythoncom
            pythoncom.CoInitialize()
            initialized = True
        except Exception:
            pass
    try:
        yield
    finally:
        if initialized:
            try:
                import pythoncom
                pythoncom.CoUninitialize()
            except Exception:
                pass


def _clamp_pct(raw: Any) -> Optional[int]:
    try:
        val = int(round(float(raw)))
        return max(0, min(100, val))
    except (TypeError, ValueError):
        return None


# ── 1. Lock Windows PC ───────────────────────────────────────────────────────

def lock_pc(parameters: Optional[Dict[str, Any]] = None) -> str:
    """Lock the Windows PC workstation."""
    if not _IS_WINDOWS:
        return "Locking the workstation is only supported on Windows."
    try:
        ok = ctypes.windll.user32.LockWorkStation()
        if ok:
            return "Workstation locked."
        return "Windows could not lock the workstation."
    except Exception as exc:
        return f"Failed to lock workstation: {exc}"


LOCK_PC_TOOL: Dict[str, Any] = {
    "name": "lock_pc",
    "description": "Locks the Windows PC screen immediately.",
    "parameters": {
        "type": "OBJECT",
        "properties": {},
    },
    "handler": lock_pc,
}


# ── 2. System Volume Control ─────────────────────────────────────────────────

def _with_endpoint_volume(fn):
    """Run `fn(endpoint)` with thread-local COM init and explicit COM ref cleanup before CoUninitialize."""
    if not _IS_WINDOWS:
        return None
    with _com_context():
        speakers = None
        iface = None
        vol = None
        try:
            from pycaw.pycaw import AudioUtilities
            speakers = AudioUtilities.GetSpeakers()
            if hasattr(speakers, "EndpointVolume"):
                return fn(speakers.EndpointVolume)
            from ctypes import POINTER, cast
            from comtypes import CLSCTX_ALL
            from pycaw.pycaw import IAudioEndpointVolume
            iface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            vol = cast(iface, POINTER(IAudioEndpointVolume))
            return fn(vol)
        except Exception:
            return None
        finally:
            vol = None
            iface = None
            speakers = None


def _get_volume() -> Optional[int]:
    return _with_endpoint_volume(lambda ep: round(ep.GetMasterVolumeLevelScalar() * 100))


def _set_volume(pct: int) -> bool:
    target = max(0.0, min(1.0, pct / 100.0))

    def _op(ep) -> bool:
        ep.SetMasterVolumeLevelScalar(target, None)
        return True

    return bool(_with_endpoint_volume(_op))


def _set_mute(mute: bool) -> bool:
    flag = 1 if mute else 0

    def _op(ep) -> bool:
        ep.SetMute(flag, None)
        return True

    return bool(_with_endpoint_volume(_op))


def _vk_tap(vk_code: int, count: int = 1) -> None:
    if not _IS_WINDOWS:
        return
    user32 = ctypes.windll.user32
    for _ in range(count):
        user32.keybd_event(vk_code, 0, 0, 0)
        user32.keybd_event(vk_code, 0, 2, 0)


def volume_control(parameters: Optional[Dict[str, Any]] = None) -> str:
    """Get, set, step, or mute/unmute Windows master volume."""
    params = parameters or {}
    action = str(params.get("action", "get")).strip().lower()
    raw_level = params.get("level")

    if not _IS_WINDOWS:
        return "Volume control is only supported on Windows in this demo."

    if action in ("get", "status", "current"):
        cur = _get_volume()
        return f"Master volume is {cur}%." if cur is not None else "Could not read master volume."

    if action in ("mute", "silence"):
        if _set_mute(True):
            return "System audio muted."
        _vk_tap(0xAD, 1)  # VK_VOLUME_MUTE
        return "Toggled system audio mute."

    if action == "unmute":
        if _set_mute(False):
            return "System audio unmuted."
        _vk_tap(0xAD, 1)
        return "Toggled system audio mute."

    if action in ("up", "increase", "louder"):
        step = _clamp_pct(raw_level) if raw_level is not None else 10
        cur = _get_volume()
        if cur is not None:
            target = min(100, cur + (step or 10))
            if _set_volume(target):
                return f"Master volume increased to {target}%."
        _vk_tap(0xAF, 5)  # VK_VOLUME_UP
        return "Increased master volume."

    if action in ("down", "decrease", "quieter", "lower"):
        step = _clamp_pct(raw_level) if raw_level is not None else 10
        cur = _get_volume()
        if cur is not None:
            target = max(0, cur - (step or 10))
            if _set_volume(target):
                return f"Master volume decreased to {target}%."
        _vk_tap(0xAE, 5)  # VK_VOLUME_DOWN
        return "Decreased master volume."

    if action == "set":
        pct = _clamp_pct(raw_level)
        if pct is None:
            return "Please provide a valid volume level between 0 and 100."
        if _set_volume(pct):
            return f"Master volume set to {pct}%."
        return "Failed to set master volume."

    return "Unknown volume action. Use: get, set, up, down, mute, or unmute."


VOLUME_TOOL: Dict[str, Any] = {
    "name": "volume_control",
    "description": "Controls Windows master speaker volume (get, set 0-100, up, down, mute, unmute).",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "get | set | up | down | mute | unmute",
            },
            "level": {
                "type": "INTEGER",
                "description": "Target percentage (0-100) for 'set', or step size for 'up'/'down'.",
            },
        },
        "required": ["action"],
    },
    "handler": volume_control,
}


# ── 3. Display Brightness Control ────────────────────────────────────────────

def _get_brightness() -> Optional[int]:
    if not _IS_WINDOWS:
        return None
    try:
        import screen_brightness_control as sbc
        val = sbc.get_brightness()
        if isinstance(val, list) and val:
            return int(val[0])
        if isinstance(val, (int, float)):
            return int(val)
    except Exception:
        pass

    try:
        res = subprocess.run(
            [
                "powershell", "-NoProfile", "-Command",
                "(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness).CurrentBrightness",
            ],
            capture_output=True, text=True, timeout=4,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        out = res.stdout.strip().splitlines()[0].strip() if res.stdout.strip() else ""
        if out.isdigit():
            return max(0, min(100, int(out)))
    except Exception:
        pass
    return None


def _set_brightness(pct: int) -> bool:
    if not _IS_WINDOWS:
        return False
    pct = max(0, min(100, int(pct)))
    try:
        import screen_brightness_control as sbc
        sbc.set_brightness(pct)
        return True
    except Exception:
        pass

    try:
        res = subprocess.run(
            [
                "powershell", "-NoProfile", "-Command",
                f"(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods).WmiSetBrightness(1, {pct})",
            ],
            capture_output=True, text=True, timeout=4,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return res.returncode == 0
    except Exception:
        return False


def brightness_control(parameters: Optional[Dict[str, Any]] = None) -> str:
    """Get, set, increase, or decrease screen brightness on Windows."""
    params = parameters or {}
    action = str(params.get("action", "get")).strip().lower()
    raw_level = params.get("level")

    if not _IS_WINDOWS:
        return "Brightness control is only supported on Windows in this demo."

    if action in ("get", "status", "current"):
        cur = _get_brightness()
        return (
            f"Display brightness is {cur}%."
            if cur is not None
            else "Display brightness reading is not supported on this monitor."
        )

    if action in ("up", "increase", "brighter"):
        step = _clamp_pct(raw_level) if raw_level is not None else 10
        cur = _get_brightness()
        if cur is None:
            return "Display brightness control is not supported on this monitor."
        target = min(100, cur + (step or 10))
        if _set_brightness(target):
            return f"Display brightness increased to {target}%."
        return "Failed to adjust display brightness."

    if action in ("down", "decrease", "dim", "dimmer", "lower"):
        step = _clamp_pct(raw_level) if raw_level is not None else 10
        cur = _get_brightness()
        if cur is None:
            return "Display brightness control is not supported on this monitor."
        target = max(0, cur - (step or 10))
        if _set_brightness(target):
            return f"Display brightness decreased to {target}%."
        return "Failed to adjust display brightness."

    if action == "set":
        pct = _clamp_pct(raw_level)
        if pct is None:
            return "Please provide a valid brightness level between 0 and 100."
        if _set_brightness(pct):
            return f"Display brightness set to {pct}%."
        return "Failed to set display brightness (internal laptop/DDC-CI display required)."

    return "Unknown brightness action. Use: get, set, up, or down."


BRIGHTNESS_TOOL: Dict[str, Any] = {
    "name": "brightness_control",
    "description": "Controls Windows display brightness (get, set 0-100, up, down).",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "get | set | up | down",
            },
            "level": {
                "type": "INTEGER",
                "description": "Target percentage (0-100) for 'set', or step size for 'up'/'down'.",
            },
        },
        "required": ["action"],
    },
    "handler": brightness_control,
}
