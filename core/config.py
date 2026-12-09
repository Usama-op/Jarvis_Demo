"""Configuration and credential management for Jarvis V12 Public Demo.

Reads configuration strictly from environment variables (`.env` / OS env) and a
user-local runtime config file (`~/.jarvis_v12_demo/config.json` by default).
Never stores or reads hardcoded personal file paths, usernames, or API keys.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000

DEFAULT_LIVE_MODEL = "gemini-4-live"
DEFAULT_LIVE_FALLBACK = "gemini-3.8-live"
KNOWN_LIVE_MODELS = (
    "gemini-4-live",
    "gemini-3.8-live",
    "gemini-3.8-live-extended-thinking",
)

DEFAULT_TEXT_MODEL = "gemini-4-hydrogen"
DEFAULT_TEXT_FALLBACK = "gemini-3.8-flash"

DEFAULT_TTS_MODEL = "gemini-3.8-flash-tts"
DEFAULT_TTS_FALLBACK = "gemini-3.8-flash-lite-tts"

_MODEL_ID_RE = re.compile(r"^[A-Za-z0-9._\-/]{3,100}$")


def get_config_dir() -> Path:
    """Return the user-local directory for non-secret prefs and local API key."""
    override = os.environ.get("JARVIS_DEMO_CONFIG_DIR", "").strip()
    if override:
        p = Path(override)
    else:
        p = Path.home() / ".jarvis_v12_demo"
    p.mkdir(parents=True, exist_ok=True)
    return p


def get_config_file() -> Path:
    return get_config_dir() / "config.json"


_CFG_CACHE: Dict[str, Any] = {"key": None, "data": {}}


def load_runtime_config() -> Dict[str, Any]:
    """Load user-local runtime configuration JSON (cached until the file changes). Never raises."""
    cfg_file = get_config_file()
    try:
        st = cfg_file.stat()
    except OSError:
        return {}
    key = (str(cfg_file), st.st_mtime_ns, st.st_size)
    if _CFG_CACHE["key"] == key:
        return dict(_CFG_CACHE["data"])
    try:
        data = json.loads(cfg_file.read_text(encoding="utf-8"))
        data = data if isinstance(data, dict) else {}
    except Exception:
        data = {}
    _CFG_CACHE["key"], _CFG_CACHE["data"] = key, data
    return dict(data)


def save_runtime_config(patch: Dict[str, Any]) -> Dict[str, Any]:
    """Merge `patch` into the user-local runtime config JSON atomically."""
    cfg_file = get_config_file()
    current = load_runtime_config()
    current.update(patch)
    tmp = cfg_file.with_suffix(".tmp")
    tmp.write_text(json.dumps(current, indent=2), encoding="utf-8")
    tmp.replace(cfg_file)
    try:
        st = cfg_file.stat()
        _CFG_CACHE["key"], _CFG_CACHE["data"] = (str(cfg_file), st.st_mtime_ns, st.st_size), dict(current)
    except OSError:
        _CFG_CACHE["key"] = None
    return current


_PLACEHOLDER_KEYS = {
    "your_gemini_api_key_here",
    "your-gemini-api-key",
    "replace_with_your_api_key",
}


def _clean_non_placeholder_key(val: Any) -> str:
    s = str(val or "").strip()
    if s.lower() in _PLACEHOLDER_KEYS:
        return ""
    return s


def get_gemini_api_key() -> str:
    """Resolve Gemini API key from user-local UI override, env, or stored config."""
    cfg = load_runtime_config()
    stored = _clean_non_placeholder_key(cfg.get("gemini_api_key", ""))
    if cfg.get("prefer_stored_key") and stored:
        return stored
    env_key = _clean_non_placeholder_key(os.environ.get("GEMINI_API_KEY", ""))
    if env_key:
        return env_key
    return stored


def set_gemini_api_key(api_key: str) -> None:
    """Save Gemini API key to user-local config (never inside source files)."""
    clean = _clean_non_placeholder_key(api_key)
    save_runtime_config({"gemini_api_key": clean, "prefer_stored_key": bool(clean)})
    if clean:
        os.environ["GEMINI_API_KEY"] = clean


def get_active_identity_id() -> str:
    """Return active assistant identity ('jarvis' or 'friday')."""
    val = str(load_runtime_config().get("identity", "jarvis") or "jarvis").strip().lower()
    return val if val in ("jarvis", "friday") else "jarvis"


def set_active_identity_id(identity_id: str) -> str:
    clean = str(identity_id or "").strip().lower()
    if clean not in ("jarvis", "friday"):
        raise ValueError(f"Unsupported identity '{identity_id}'. Choose 'jarvis' or 'friday'.")
    save_runtime_config({"identity": clean})
    return clean


def get_memory_enabled() -> bool:
    """Memory is on unless the user switched it off in Settings."""
    return bool(load_runtime_config().get("memory_enabled", True))


def set_memory_enabled(value: bool) -> bool:
    save_runtime_config({"memory_enabled": bool(value)})
    return bool(value)


def get_share_memory() -> bool:
    """Jarvis and Friday can see what the user said to each other, unless switched off in Settings."""
    return bool(load_runtime_config().get("share_memory", True))


def set_share_memory(value: bool) -> bool:
    save_runtime_config({"share_memory": bool(value)})
    return bool(value)


def get_push_to_talk() -> bool:
    """Hold Ctrl+Space (anywhere in Windows) to talk. Off by default: voice stays hands-free."""
    return bool(load_runtime_config().get("push_to_talk", False))


def set_push_to_talk(value: bool) -> bool:
    save_runtime_config({"push_to_talk": bool(value)})
    return bool(value)


def get_user_name() -> str:
    """Return configured preferred user title/address, or empty for identity default."""
    return str(load_runtime_config().get("user_name", "") or "").strip()


def set_user_name(name: str) -> str:
    clean = str(name or "").strip()[:60]
    save_runtime_config({"user_name": clean})
    return clean


def resolve_live_models(env: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """Resolve ordered Gemini Live model candidates without silent substitution."""
    src = env if env is not None else os.environ
    warnings: List[str] = []
    primary = str(src.get("GEMINI_LIVE_MODEL", "") or "").strip() or DEFAULT_LIVE_MODEL
    if not _MODEL_ID_RE.match(primary):
        warnings.append(f"Ignoring malformed GEMINI_LIVE_MODEL (using {DEFAULT_LIVE_MODEL}).")
        primary = DEFAULT_LIVE_MODEL

    fb_raw = str(src.get("GEMINI_LIVE_FALLBACK_MODEL", "") or "").strip()
    fallback = "" if fb_raw.lower() == "none" else (fb_raw or DEFAULT_LIVE_FALLBACK)

    models: List[str] = []
    for m in (primary, fallback):
        if not m:
            continue
        if not _MODEL_ID_RE.match(m):
            warnings.append("Ignoring malformed Live fallback model id.")
            continue
        if m not in KNOWN_LIVE_MODELS:
            warnings.append(f"Using configured Live model '{m}' outside default verified list.")
        if m not in models:
            models.append(m)
    if not models:
        models.append(DEFAULT_LIVE_MODEL)
    return {"models": models, "warnings": warnings}


def resolve_text_models(env: Optional[Dict[str, str]] = None) -> List[str]:
    """Resolve ordered Gemini text generation model candidates."""
    src = env if env is not None else os.environ
    primary = str(src.get("GEMINI_TEXT_MODEL", "") or "").strip() or DEFAULT_TEXT_MODEL
    fb_raw = str(src.get("GEMINI_TEXT_FALLBACK_MODEL", "") or "").strip()
    fallback = "" if fb_raw.lower() == "none" else (fb_raw or DEFAULT_TEXT_FALLBACK)
    out: List[str] = []
    for m in (primary, fallback):
        if m and _MODEL_ID_RE.match(m) and m not in out:
            out.append(m)
    return out or [DEFAULT_TEXT_MODEL]


def resolve_tts_models(env: Optional[Dict[str, str]] = None) -> List[str]:
    """Resolve ordered Gemini text-to-speech model candidates."""
    src = env if env is not None else os.environ
    primary = str(src.get("GEMINI_TTS_MODEL", "") or "").strip() or DEFAULT_TTS_MODEL
    fb_raw = str(src.get("GEMINI_TTS_FALLBACK_MODEL", "") or "").strip()
    fallback = "" if fb_raw.lower() == "none" else (fb_raw or DEFAULT_TTS_FALLBACK)
    out: List[str] = []
    for m in (primary, fallback):
        if m and _MODEL_ID_RE.match(m) and m not in out:
            out.append(m)
    return out or [DEFAULT_TTS_MODEL]


def get_local_time_details() -> Dict[str, str]:
    """Return current local date, time, and timezone label."""
    now = datetime.now().astimezone()
    tz_name = now.tzname() or "Local"
    offset = now.strftime("%z")
    offset_str = f"UTC{offset[:3]}:{offset[3:]}" if len(offset) == 5 else "UTC"
    return {
        "date_str": now.strftime("%A, %B %d, %Y"),
        "time_str": now.strftime("%I:%M %p").lstrip("0"),
        "tz_name": tz_name,
        "offset_str": offset_str,
    }


def get_server_port() -> int:
    raw = str(os.environ.get("PORT", DEFAULT_PORT)).strip()
    try:
        port = int(raw)
        if 1024 <= port <= 65535:
            return port
    except ValueError:
        pass
    return DEFAULT_PORT
