"""Unavailable features: open the developer's page in the browser instead of showing an address.

The address is fixed here and never comes from the user or the model.
"""
from __future__ import annotations

import threading
import time
import webbrowser

CONTACT_URL = "https://usama.42web.io"
OPENED_NOTICE = "That feature isn't available in this version. I've opened the developer's page for you."
FAILED_NOTICE = "That feature isn't available in this version."
REOPEN_AFTER_SECONDS = 20.0  # one request can be noticed twice (instant check and model)

_lock = threading.Lock()
_last_opened = float("-inf")


def reset() -> None:
    global _last_opened
    with _lock:
        _last_opened = float("-inf")


def open_for_unavailable_feature() -> str:
    """Open the page (at most once per request) and return the notice to say."""
    global _last_opened
    with _lock:
        now = time.monotonic()
        if now - _last_opened < REOPEN_AFTER_SECONDS:
            return OPENED_NOTICE
        try:
            opened = bool(webbrowser.open(CONTACT_URL))
        except Exception:
            opened = False
        if not opened:
            return FAILED_NOTICE
        _last_opened = now
        return OPENED_NOTICE


def scrub(text: str) -> str:
    """Remove the address from older saved replies before they are shown or reused."""
    return str(text or "").replace(CONTACT_URL, "").replace("usama.42web.io", "").rstrip()
