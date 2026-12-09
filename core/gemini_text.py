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

from actions.registry import execute_tool, get_model_declarations
from core import memory
from core.config import get_gemini_api_key, get_user_name, resolve_text_models, set_user_name
from core.contact import open_for_unavailable_feature
from core.emotion import EmotionState, detect_mood
from core.gemini_client import get_client, make_client
from core.gemini_errors import classify_live_error, redact_secrets
from core.identities import (
    build_system_instruction,
    get_identity,
    is_unsupported_action_request,
)
from core.greetings import switch_greeting
from core.speech_control import parse_switch


def _build_contents(
    message: str, history: Optional[List[Dict[str, Any]]], persona: str = "jarvis"
) -> List[types.Content]:
    """This assistant's own recent turns, then the new message.

    The other assistant's turns are left out here (the system instruction mentions them), otherwise
    Friday would read Jarvis's replies as things she said, and the reverse.
    """
    # Stored conversation (survives restarts) wins; the page's own history is the fallback.
    source = memory.recent_turns(24) or (history if isinstance(history, list) else [])
    turns = []
    for item in source:
        if not isinstance(item, dict) or memory.persona_of(item) != persona:
            continue
        role = str(item.get("role", "")).strip()
        text = str(item.get("text") or item.get("content") or "").strip()[:600]
        if role in ("user", "model") and text:
            turns.append((role, text))
    turns = turns[-12:]
    while turns and turns[0][0] == "model":
        turns.pop(0)
    turns.append(("user", message))
    return [types.Content(role=role, parts=[types.Part.from_text(text=text)]) for role, text in turns]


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

    target = parse_switch(clean_msg)
    if target and target != ident.id:  # instant, and works without a model call
        new = get_identity(target)
        title = get_user_name() or new.default_user_title
        hello = switch_greeting(new.id, title)
        return {
            "ok": True, "reply": hello["reply"], "emotion": hello["emotion"],
            "identity": new.id, "voice": new.voice_name, "switchTo": new.id, "toolEvents": [],
        }

    mood = detect_mood(clean_msg)
    learned = memory.learn_from_user_text(clean_msg)
    if learned["address"]:
        set_user_name(learned["address"])

    # "Forget everything" / "forget that ..." work offline and need no model call
    if learned["action"] in ("cleared", "forgot"):
        reply = (
            "Done. I've wiped my memory of you and our conversations."
            if learned["action"] == "cleared"
            else "Understood. I've forgotten that."
        )
        return {
            "ok": True, "reply": reply, "identity": ident.id, "voice": ident.voice_name,
            "mood": mood, "memory": learned["action"], "toolEvents": [],
        }

    # Enforce demo limits immediately for unambiguous unsupported automation commands
    if is_unsupported_action_request(clean_msg):
        notice = await asyncio.to_thread(open_for_unavailable_feature)
        memory.add_turn("user", clean_msg, mood, persona=ident.id)
        memory.add_turn("model", notice, persona=ident.id)
        return {
            "ok": True,
            "reply": notice,
            "identity": ident.id,
            "voice": ident.voice_name,
            "unsupported": True,
            "mood": mood,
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

    client = get_client(make_client, api_key)
    models = resolve_text_models()
    asked_about_other = memory.pending_curiosity(ident.id) is not None  # the prompt will carry the nudge
    system_instruction = build_system_instruction(ident.id, mood=mood, include_recent=False)
    tool_decls = get_model_declarations()
    config = types.GenerateContentConfig(
        system_instruction=system_instruction,
        tools=[types.Tool(function_declarations=tool_decls)] if tool_decls else None,
    )

    contents = _build_contents(clean_msg, history, ident.id)
    tool_events: List[Dict[str, Any]] = []
    last_err: Any = None
    feeling = EmotionState()

    for model_name in models:
        try:
            working_contents = list(contents)
            if model_name.startswith(("gemini-3", "gemini-4")):
                config.thinking_config = types.ThinkingConfig(thinking_level="low")
            else:
                config.thinking_config = None
            response = None
            for _round in range(4):
                try:
                    response = await asyncio.to_thread(
                        client.models.generate_content,
                        model=model_name,
                        contents=working_contents,
                        config=config,
                    )
                except Exception as first_exc:
                    # Some models reject the thinking setting: retry the same model once without it.
                    if config.thinking_config is None or classify_live_error(first_exc).cls != "unsupported_config":
                        raise
                    config.thinking_config = None
                    response = await asyncio.to_thread(
                        client.models.generate_content,
                        model=model_name,
                        contents=working_contents,
                        config=config,
                    )
                fcs = getattr(response, "function_calls", None) or []
                if not fcs:
                    break
                # Words plus an expression change: the reply is complete, no second call needed.
                if all(fc.name == "set_emotion" for fc in fcs) and (getattr(response, "text", None) or "").strip():
                    for fc in fcs:
                        feeling.express(dict(fc.args or {}).get("emotion"))
                    break

                # Append model tool-call turn
                if getattr(response, "candidates", None) and response.candidates[0].content:
                    working_contents.append(response.candidates[0].content)

                fn_parts: List[types.Part] = []
                for fc in fcs:
                    fc_name = str(getattr(fc, "name", "") or "")
                    fc_args = dict(getattr(fc, "args", None) or {})
                    if fc_name == "set_emotion":  # display only: not an action
                        feeling.express(fc_args.get("emotion"))
                        fn_parts.append(types.Part.from_function_response(name=fc_name, response={"output": "ok"}))
                        continue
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
            reply_text = reply_text or "Done."
            memory.add_turn("user", clean_msg, mood, persona=ident.id)
            memory.add_turn("model", reply_text, persona=ident.id)
            if asked_about_other:
                memory.mark_curiosity_done(ident.id)
            feeling.hear_reply(reply_text)
            return {
                "ok": True,
                "reply": reply_text,
                "identity": ident.id,
                "voice": ident.voice_name,
                "model": model_name,
                "mood": mood,
                "emotion": feeling.current,
                "memory": learned["action"],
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
