"""Gemini text conversation handler for Jarvis V12 Public Demo (`POST /api/chat`).

Supports:
- Text-based conversation with Jarvis or Friday identity persona.
- Approved tool execution (open_app, close_app, lock_pc, volume_control, brightness_control, youtube_play).
- Strict public-demo unsupported feature handling.
- Model fallback only on model-level errors and full secret redaction.
"""
from __future__ import annotations

import asyncio
from typing import Any, Dict, List, Optional

from google import genai
from google.genai import types

from actions.registry import execute_tool, get_tool_declarations
from core.config import get_gemini_api_key, resolve_text_models
from core.gemini_errors import classify_live_error, redact_secrets
from core.identities import (
    UNSUPPORTED_FEATURE_RESPONSE,
    build_system_instruction,
    get_identity,
    is_unsupported_action_request,
)


def _build_contents(message: str, history: Optional[List[Dict[str, Any]]]) -> List[types.Content]:
    contents: List[types.Content] = []
    if isinstance(history, list):
        for item in history[-8:]:
            if not isinstance(item, dict):
                continue
            role = str(item.get("role", "")).strip()
            text = str(item.get("text") or item.get("content") or "").strip()
            if role in ("user", "model") and text:
                contents.append(types.Content(role=role, parts=[types.Part.from_text(text=text)]))
    contents.append(types.Content(role="user", parts=[types.Part.from_text(text=message)]))
    return contents


async def generate_text_reply(
    message: str,
    identity_id: str = "jarvis",
    history: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Generate a text reply from Gemini, executing approved tools when requested."""
    clean_msg = str(message or "").strip()
    ident = get_identity(identity_id)

    if not clean_msg:
        return {
            "ok": False,
            "error": "Message cannot be empty.",
            "identity": ident.id,
            "voice": ident.voice_name,
        }

    # Enforce demo limits immediately for unambiguous unsupported automation commands
    if is_unsupported_action_request(clean_msg):
        return {
            "ok": True,
            "reply": UNSUPPORTED_FEATURE_RESPONSE,
            "identity": ident.id,
            "voice": ident.voice_name,
            "unsupported": True,
            "toolEvents": [],
        }

    api_key = get_gemini_api_key()
    if not api_key:
        return {
            "ok": False,
            "error": "NO_API_KEY",
            "reply": "Gemini API key is not configured. Open Settings to add your API key.",
            "identity": ident.id,
            "voice": ident.voice_name,
            "toolEvents": [],
        }

    client = genai.Client(api_key=api_key)
    models = resolve_text_models()
    system_instruction = build_system_instruction(ident.id)
    tool_decls = get_tool_declarations()
    config = types.GenerateContentConfig(
        system_instruction=system_instruction,
        tools=[types.Tool(function_declarations=tool_decls)] if tool_decls else None,
    )

    contents = _build_contents(clean_msg, history)
    tool_events: List[Dict[str, Any]] = []
    last_err: Any = None

    try:
        for model_name in models:
            try:
                working_contents = list(contents)
                if model_name.startswith(("gemini-3", "gemini-4")):
                    config.thinking_config = types.ThinkingConfig(thinking_level="low")
                else:
                    config.thinking_config = None
                response = None
                for _round in range(3):
                    response = await asyncio.to_thread(
                        client.models.generate_content,
                        model=model_name,
                        contents=working_contents,
                        config=config,
                    )
                    fcs = getattr(response, "function_calls", None) or []
                    if not fcs:
                        break

                    # Append model tool-call turn
                    if getattr(response, "candidates", None) and response.candidates[0].content:
                        working_contents.append(response.candidates[0].content)

                    fn_parts: List[types.Part] = []
                    for fc in fcs:
                        fc_name = str(getattr(fc, "name", "") or "")
                        fc_args = dict(getattr(fc, "args", None) or {})
                        exec_out = await asyncio.to_thread(execute_tool, fc_name, fc_args)
                        tool_events.append({
                            "name": fc_name,
                            "args": fc_args,
                            "ok": exec_out["ok"],
                            "result": exec_out["result"],
                        })
                        fn_parts.append(
                            types.Part.from_function_response(
                                name=fc_name,
                                response={"output": exec_out["result"]},
                            )
                        )
                    working_contents.append(types.Content(role="user", parts=fn_parts))

                reply_text = (getattr(response, "text", None) or "").strip()
                if not reply_text and tool_events:
                    reply_text = tool_events[-1]["result"]
                return {
                    "ok": True,
                    "reply": reply_text or "Done.",
                    "identity": ident.id,
                    "voice": ident.voice_name,
                    "model": model_name,
                    "toolEvents": tool_events,
                }
            except Exception as exc:
                last_err = exc
                ce = classify_live_error(exc)
                # Falling back after a tool ran would run the action a second time.
                if not ce.try_next_model or tool_events:
                    return {
                        "ok": False,
                        "errorClass": ce.cls,
                        "error": ce.message,
                        "reply": ce.message,
                        "identity": ident.id,
                        "voice": ident.voice_name,
                        "toolEvents": tool_events,
                    }

        ce = classify_live_error(last_err)
        return {
            "ok": False,
            "errorClass": ce.cls,
            "error": redact_secrets(ce.message),
            "reply": redact_secrets(ce.message),
            "identity": ident.id,
            "voice": ident.voice_name,
            "toolEvents": tool_events,
        }
    finally:
        try:
            client.close()
        except Exception:
            pass
