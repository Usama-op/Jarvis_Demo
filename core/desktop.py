"""Windows window focus and global activation hotkeys (standard library `ctypes` only).

Mirrors the Jarvis desktop app: a second launch brings the running window forward, and
Ctrl+Alt+D or Ctrl+Alt+L brings it forward and starts voice. Does nothing on other systems.
"""
from __future__ import annotations

import sys
import threading
from typing import Callable

WINDOW_TITLES = ("J.A.R.V.I.S. \u2014 V12 Demo", "F.R.I.D.A.Y. \u2014 V12 Demo")
# (label, virtual key, action). Ctrl+Alt+D / L start voice with whoever is active; J and F start voice
# with that assistant; M mutes the voice; S stops it talking.
HOTKEYS = (
    ("Ctrl+Alt+D", 0x44, "voice"),
    ("Ctrl+Alt+L", 0x4C, "voice"),
    ("Ctrl+Alt+J", 0x4A, "jarvis"),
    ("Ctrl+Alt+F", 0x46, "friday"),
    ("Ctrl+Alt+M", 0x4D, "mute"),
    ("Ctrl+Alt+S", 0x53, "stop"),
)
PUSH_TO_TALK_CHORD = ("ctrl", "space")  # hold to talk, release to send (same idea as Mark-LVIII)
_VK = {"ctrl": 0x11, "shift": 0x10, "alt": 0x12, "space": 0x20}

_MOD_ALT, _MOD_CONTROL, _MOD_NOREPEAT = 0x0001, 0x0002, 0x4000
_WM_HOTKEY, _SW_RESTORE = 0x0312, 9


def is_our_title(title: str) -> bool:
    return str(title or "").startswith(WINDOW_TITLES)


def focus_window() -> bool:
    """Bring the app window to the front. Returns False when there is none."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        found = []
        enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def visit(hwnd, _param):
            if user32.IsWindowVisible(hwnd):
                buf = ctypes.create_unicode_buffer(256)
                user32.GetWindowTextW(hwnd, buf, 256)
                if is_our_title(buf.value):
                    found.append(hwnd)
                    return False
            return True

        user32.EnumWindows(enum_proc(visit), 0)
        if not found:
            return False
        if user32.IsIconic(found[0]):
            user32.ShowWindow(found[0], _SW_RESTORE)
        user32.SetForegroundWindow(found[0])
        return True
    except Exception:
        return False


def start_hotkeys(on_press: Callable[[str], None]) -> bool:
    """Listen for the activation hotkeys on a background thread. `on_press(action)` gets the hotkey's action."""
    if sys.platform != "win32":
        return False

    def listen() -> None:
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.WinDLL("user32", use_last_error=True)
            registered = 0
            actions = {}
            for index, (label, key, action) in enumerate(HOTKEYS, start=1):
                if user32.RegisterHotKey(None, index, _MOD_CONTROL | _MOD_ALT | _MOD_NOREPEAT, key):
                    registered += 1
                    actions[index] = action
                else:
                    print(f"[Jarvis] Hotkey {label} is already used by another program.")
            if not registered:
                return
            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == _WM_HOTKEY:
                    on_press(actions.get(int(msg.wParam), "voice"))
        except Exception as exc:
            print(f"[Jarvis] Hotkeys unavailable: {exc}")

    threading.Thread(target=listen, daemon=True, name="jarvis-hotkeys").start()
    return True


class PushToTalk:
    """Hold Ctrl+Space anywhere in Windows to talk; release to send.

    `RegisterHotKey` only reports a press, and push-to-talk also needs the release, so this polls
    `GetAsyncKeyState` about 30 times a second from one small thread (the approach Mark-LVIII uses).
    Never raises; on other systems it simply stays off and the page falls back to its own in-window keys.
    """

    POLL_HZ = 30.0
    DEBOUNCE_S = 0.06

    def __init__(self, on_change: Callable[[bool], None], chord=PUSH_TO_TALK_CHORD) -> None:
        self._on_change = on_change
        self._chord = tuple(chord)
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.held = False

    @staticmethod
    def supported() -> bool:
        return sys.platform == "win32"

    def start(self) -> bool:
        if not self.supported() or any(k not in _VK for k in self._chord):
            return False
        self.stop()
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="jarvis-push-to-talk")
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.0)
        self._set(False)

    def _set(self, held: bool) -> None:
        if held == self.held:
            return
        self.held = held
        try:
            self._on_change(held)
        except Exception:
            pass  # a listener fault must never kill the watcher

    def _loop(self) -> None:
        import time

        try:
            import ctypes

            user32 = ctypes.WinDLL("user32", use_last_error=True)
            codes = [_VK[k] for k in self._chord]
            down_since = 0.0
            while not self._stop.is_set():
                down = all(user32.GetAsyncKeyState(c) & 0x8000 for c in codes)
                now = time.monotonic()
                if down:
                    down_since = down_since or now
                    if now - down_since >= self.DEBOUNCE_S:
                        self._set(True)
                else:
                    down_since = 0.0
                    self._set(False)
                self._stop.wait(1.0 / self.POLL_HZ)
        except Exception as exc:
            print(f"[Jarvis] Push-to-talk unavailable: {exc}")
        finally:
            self._set(False)
