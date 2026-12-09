"""One-click connection self-test: text chat, live voice and spoken replies, each checked separately.

When "my key is right but nothing answers", this says exactly which part fails and why, in plain words,
instead of leaving the user to guess. Nothing here is stored; results never contain the API key.
"""
from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, List

from google.genai import types

from core.config import get_gemini_api_key, resolve_live_models, resolve_text_models, resolve_tts_models
from core.gemini_client import API_VERSION, make_client
from core.gemini_errors import classify_live_error, redact_secrets

_HINTS = {
    "invalid_api_key": "Paste a fresh key from aistudio.google.com/apikey in Settings.",
    "no_api_key": "Add your Gemini API key in Settings.",
    "model_not_found": "This model is not available to your key or region. Set another one in .env (see .env.example).",
    "quota_or_rate_limit": "Free-tier quota is used up for now. Wait a minute, or try again later.",
    "permission_denied": "Google denied access: check billing, region or key restrictions in AI Studio.",
    "unsupported_config": "Google rejected the session settings for this model.",
    "network": "Cannot reach Google: check internet, VPN, proxy or firewall.",
    "timeout": "Google did not answer in time: check your connection and try again.",
}


def _row(name: str, ok: bool, model: str = "", ms: int = 0, error: str = "", cls: str = "") -> Dict[str, Any]:
    return {
        "name": name, "ok": ok, "model": model, "ms": ms,
        "error": redact_secrets(error)[:240] if error else "",
        "hint": "" if ok else _HINTS.get(cls, ""),
    }


async def _check_text(client: Any) -> Dict[str, Any]:
    last = ("", "", "")
    for model in resolve_text_models():
        t0 = time.monotonic()
        try:
            res = await asyncio.wait_for(
                asyncio.to_thread(client.models.generate_content, model=model, contents="Reply with the single word OK."),
                timeout=25,
            )
            if (getattr(res, "text", "") or "").strip():
                return _row("Text chat", True, model, int((time.monotonic() - t0) * 1000))
            last = (model, "The model returned an empty reply.", "unknown")
        except Exception as exc:
            ce = classify_live_error(exc)
            last = (model, ce.message, ce.cls)
            if not ce.try_next_model:
                break
    return _row("Text chat", False, last[0], 0, last[1], last[2])


async def _check_live(client: Any) -> Dict[str, Any]:
    last = ("", "", "")
    for model in resolve_live_models()["models"]:
        t0 = time.monotonic()
        cm = None
        try:
            cfg = types.LiveConnectConfig(response_modalities=[types.Modality.AUDIO])
            cm = client.aio.live.connect(model=model, config=cfg)
            await asyncio.wait_for(cm.__aenter__(), timeout=15)
            await cm.__aexit__(None, None, None)
            return _row("Live voice", True, model, int((time.monotonic() - t0) * 1000))
        except Exception as exc:
            ce = classify_live_error(exc)
            last = (model, ce.message, ce.cls)
            if cm is not None:
                try:
                    await cm.__aexit__(None, None, None)
                except Exception:
                    pass
            if not ce.try_next_model:
                break
    return _row("Live voice", False, last[0], 0, last[1], last[2])


async def _check_tts(client: Any) -> Dict[str, Any]:
    last = ("", "", "")
    cfg = types.GenerateContentConfig(
        response_modalities=["AUDIO"],
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name="Aoede"))
        ),
    )
    for model in resolve_tts_models():
        t0 = time.monotonic()
        try:
            res = await asyncio.wait_for(
                asyncio.to_thread(client.models.generate_content, model=model, contents="Hello.", config=cfg), timeout=30
            )
            parts = (res.candidates[0].content.parts or []) if res.candidates else []
            if any(getattr(p, "inline_data", None) for p in parts):
                return _row("Spoken replies", True, model, int((time.monotonic() - t0) * 1000))
            last = (model, "The model returned no audio.", "unknown")
        except Exception as exc:
            ce = classify_live_error(exc)
            last = (model, ce.message, ce.cls)
            if not ce.try_next_model:
                break
    return _row("Spoken replies", False, last[0], 0, last[1], last[2])


async def run_diagnostics() -> Dict[str, Any]:
    """Check text, live voice and speech in parallel and report each one."""
    key = get_gemini_api_key()
    if not key:
        return {"ok": False, "apiVersion": API_VERSION, "checks": [_row("API key", False, error="No API key saved.", cls="no_api_key")]}
    client = make_client(key)
    try:
        checks: List[Dict[str, Any]] = list(await asyncio.gather(_check_text(client), _check_live(client), _check_tts(client)))
    finally:
        try:
            client.close()
        except Exception:
            pass
    try:
        import google.genai as _g

        sdk = getattr(_g, "__version__", "")
    except Exception:
        sdk = ""
    return {"ok": all(c["ok"] for c in checks), "apiVersion": API_VERSION, "sdk": sdk, "checks": checks}
