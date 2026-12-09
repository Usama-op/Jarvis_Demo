"""Shared Gemini client for typed chat, speech and voice.

WHY THIS FILE MATTERS (the "key is right but nothing answers" bug)
    google-genai 3.x talks to API version `v1` unless told otherwise, but the Live voice
    endpoint (`BidiGenerateContent`) and the newest models only exist on `v1beta`. A client
    built with just `api_key=...` therefore connects, then fails every voice session.
    Every client in this app is built here so the version is always set.

Typed chat and speech reuse one client (keeps the HTTPS connection open, so each message skips
a new TLS handshake). Voice sessions create their own client and close it with the session.
"""
from __future__ import annotations

import threading
from typing import Any, Callable, Optional

from google import genai
from google.genai import types

API_VERSION = "v1beta"

_lock = threading.Lock()
_cache: dict = {"key": None, "client": None}


def make_client(api_key: str) -> Any:
    """Build a Gemini client pinned to the API version Live voice needs."""
    try:
        return genai.Client(api_key=api_key, http_options=types.HttpOptions(api_version=API_VERSION))
    except TypeError:  # very old SDKs without HttpOptions: fall back to the plain client
        return genai.Client(api_key=api_key)


def get_client(factory: Optional[Callable[..., Any]], api_key: str) -> Any:
    """Return the cached client, rebuilding it only when the API key (or factory) changes.

    Pass `make_client` (or None) for the real thing; tests pass their own factory.
    """
    build = factory or make_client
    with _lock:
        ident = (build, getattr(genai, "Client", None), api_key)  # SDK swapped (tests) -> rebuild
        if _cache["key"] != ident:
            _cache["client"] = build(api_key=api_key)
            _cache["key"] = ident
        return _cache["client"]
