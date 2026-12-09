"""Python Gemini Live WebSocket bridge (`/live`) for Jarvis V12 Public Demo.

FastAPI WebSocket proxy streaming directly to Gemini Live via `google-genai`
(`client.aio.live.connect`):
- Binary 24 kHz 16-bit LE PCM uplink and downlink (zero base64 overhead on server).
- Jarvis (`Charon`) and Friday (`Aoede`) voice & persona configurations.
- Per-turn sequence tracking (`TurnTracker`) for instant local stop/mute & barge-in.
- Allowlisted approved tool execution (open_app, close_app, lock_pc, volume_control,
  brightness_control, youtube_play) with demo-limitation enforcement.
"""
from __future__ import annotations

import asyncio
import base64
import json
import time
from typing import Any, Dict, Optional

from fastapi import WebSocket, WebSocketDisconnect
from google import genai
from google.genai import types

from actions.registry import execute_tool, get_model_declarations
from core import memory
from core.config import get_active_identity_id, get_gemini_api_key, resolve_live_models, set_user_name
from core.contact import open_for_unavailable_feature
from core.gemini_client import make_client
from core.emotion import EmotionState, detect_mood
from core.gemini_errors import classify_live_error, redact_secrets
from core.identities import (
    build_system_instruction,
    get_identity,
    is_unsupported_action_request,
)
from core.speech_control import parse_command, parse_switch, settle_seconds
from core.turn_tracker import TurnTracker


async def _send_json(ws: WebSocket, payload: Dict[str, Any]) -> None:
    try:
        await ws.send_text(json.dumps(payload))
    except Exception:
        pass


LIVE_RULES = (
    "\n\nLIVE VOICE RULES:\n"
    "- The user is always speaking directly to you in this conversation. Answer every time they speak; never stay silent "
    "because you think the speech was meant for someone else.\n"
    "- Speak naturally and briefly, with real emotion in your voice (laugh, sigh, whisper, soften) exactly as your "
    "personality and the moment call for.\n"
)


def _build_live_config(
    identity_id: str, resume_handle: Optional[str] = None, plain: bool = False
) -> types.LiveConnectConfig:
    """Live session settings. `plain=True` drops every optional tuning field (a safe retry if Google rejects setup)."""
    ident = get_identity(identity_id)
    tool_decls = get_model_declarations()
    kwargs: Dict[str, Any] = dict(
        response_modalities=[types.Modality.AUDIO],
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=ident.voice_name)
            )
        ),
        system_instruction=build_system_instruction(ident.id) + LIVE_RULES,
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        tools=[types.Tool(function_declarations=tool_decls)] if tool_decls else None,
    )
    if not plain:
        kwargs.update(
            realtime_input_config=types.RealtimeInputConfig(
                automatic_activity_detection=types.AutomaticActivityDetection(
                    disabled=False,
                    start_of_speech_sensitivity=types.StartSensitivity.START_SENSITIVITY_HIGH,
                    end_of_speech_sensitivity=types.EndSensitivity.END_SENSITIVITY_HIGH,
                    prefix_padding_ms=60,
                    silence_duration_ms=450,  # quick turn-taking
                )
            ),
            session_resumption=types.SessionResumptionConfig(handle=resume_handle),
            context_window_compression=types.ContextWindowCompressionConfig(
                sliding_window=types.SlidingWindow()
            ),
        )
    return types.LiveConnectConfig(**kwargs)


async def handle_live_websocket(
    websocket: WebSocket,
    identity_param: Optional[str] = None,
    resume_handle: Optional[str] = None,
    greet: bool = False,
) -> None:
    """Bridge a browser WebSocket client to a Gemini Live session."""
    await websocket.accept()

    api_key = get_gemini_api_key()
    if not api_key:
        await _send_json(
            websocket,
            {
                "type": "error",
                "errorClass": "no_api_key",
                "error": "NO_API_KEY: Configure your Gemini API key in Settings.",
            },
        )
        await websocket.close(code=4001, reason="no_api_key")
        return

    ident = get_identity(identity_param or get_active_identity_id())
    await _send_json(websocket, {"type": "status", "status": "connecting_gemini"})

    client = make_client(api_key)
    live_plan = resolve_live_models()
    model_candidates = live_plan["models"]
    asked_about_other = memory.pending_curiosity(ident.id) is not None  # system prompt carries the nudge

    cm = None
    session = None
    active_model = ""
    last_error: Any = None

    async def _close_client() -> None:
        try:
            await client.aio.aclose()
        except Exception:
            pass
        try:
            client.close()
        except Exception:
            pass

    for model_name in model_candidates:
        # Full tuning first; if Google rejects the setup for this model, retry once with the plain config.
        for plain in (False, True):
            candidate_cm = None
            try:
                live_config = _build_live_config(ident.id, resume_handle if not plain else None, plain=plain)
                candidate_cm = client.aio.live.connect(model=model_name, config=live_config)
                session = await asyncio.wait_for(candidate_cm.__aenter__(), timeout=15.0)
                cm = candidate_cm
                active_model = model_name
                break
            except Exception as exc:
                last_error = exc
                if candidate_cm is not None:
                    try:
                        await candidate_cm.__aexit__(None, None, None)
                    except Exception:
                        pass
                ce = classify_live_error(exc)
                print(
                    f"[Jarvis Live] Connect failed ({model_name}, {'plain' if plain else 'full'} config, "
                    f"{ce.cls}): {redact_secrets(str(exc))[:240]}",
                    flush=True,
                )
                if ce.cls != "unsupported_config" or plain:
                    break  # only a rejected setup is worth retrying on the same model
        if session is not None:
            break
        if not classify_live_error(last_error).try_next_model:
            break

    if session is None or cm is None:
        ce = classify_live_error(last_error)
        await _send_json(
            websocket,
            {
                "type": "error",
                "errorClass": ce.cls,
                "error": f"Gemini Live error: {ce.message}",
            },
        )
        await _close_client()
        await websocket.close(code=1011, reason="gemini_connect_failed")
        return

    tracker = TurnTracker()
    session_closed = False
    user_buf: list = []
    model_buf: list = []
    model_part_buf: list = []
    feeling = EmotionState()
    seen_output_tx = False
    curiosity_pending = asked_about_other
    utterance: list = []  # spoken words since the last quiet moment, for stop/mute commands
    command_task: Optional[asyncio.Task] = None

    async def send_emotion(changed: Optional[str]) -> None:
        if changed:
            await _send_json(websocket, {"type": "emotion", "emotion": changed})

    def other_assistant(text: str) -> Optional[str]:
        target = parse_switch(text)
        return target if target != ident.id else None

    async def hand_over(target: str) -> None:
        res = tracker.cancel(time.monotonic() * 1000.0)  # this assistant stops talking
        await _send_json(websocket, {"type": "cancel_ack", **res})
        await _send_json(websocket, {"type": "switch_identity", "identity": target})

    async def run_command_when_quiet(delay: float) -> None:
        await asyncio.sleep(delay)
        said = "".join(utterance)
        utterance.clear()
        target = other_assistant(said)
        if target:
            await hand_over(target)
            return
        command = parse_command(said)
        if not command:
            return
        if command != "unmute":
            res = tracker.cancel(time.monotonic() * 1000.0)
            await _send_json(websocket, {"type": "cancel_ack", **res})
        await _send_json(websocket, {"type": "speech_control", "command": command})

    def watch_for_command(fragment: str) -> None:
        nonlocal command_task
        utterance.append(fragment)
        if command_task:
            command_task.cancel()
        command_task = asyncio.create_task(run_command_when_quiet(settle_seconds("".join(utterance))))

    async def flush_turn() -> None:
        """Save the finished exchange to memory and tell the page what mood the user sounded in."""
        nonlocal curiosity_pending
        user_text = "".join(user_buf).strip()
        model_text = ("".join(model_buf) or "".join(model_part_buf)).strip()
        user_buf.clear()
        model_buf.clear()
        model_part_buf.clear()
        await send_emotion(feeling.end_turn())
        if not user_text and not model_text:
            return
        mood = detect_mood(user_text) if user_text else "neutral"
        learned = memory.learn_from_user_text(user_text) if user_text else {"action": None, "address": None}
        if learned["address"]:
            set_user_name(learned["address"])
        if learned["action"] in ("cleared", "forgot"):
            await _send_json(websocket, {"type": "memory", "action": learned["action"]})
            return  # nothing from this exchange is kept
        if user_text:
            memory.add_turn("user", user_text, mood, persona=ident.id)
            await _send_json(websocket, {"type": "mood", "mood": mood})
        if model_text:
            memory.add_turn("model", model_text, persona=ident.id)
            if curiosity_pending:  # this assistant has now had its say about the other conversation
                memory.mark_curiosity_done(ident.id)
                curiosity_pending = False
        if learned["action"] == "remembered":
            await _send_json(websocket, {"type": "memory", "action": "remembered"})

    await _send_json(
        websocket,
        {
            "type": "status",
            "status": "connected",
            "model": active_model,
            "usedFallback": active_model != model_candidates[0],
            "identity": ident.id,
            "voice": ident.voice_name,
        },
    )

    async def ws_to_gemini() -> None:
        nonlocal session_closed
        try:
            while not session_closed:
                msg = await websocket.receive()
                mtype = msg.get("type")
                if mtype == "websocket.disconnect":
                    break

                raw_bytes = msg.get("bytes")
                if raw_bytes is not None:
                    await session.send_realtime_input(
                        audio=types.Blob(data=raw_bytes, mime_type="audio/pcm;rate=24000")
                    )
                    continue

                raw_text = msg.get("text")
                if raw_text is None:
                    continue

                try:
                    payload = json.loads(raw_text)
                except json.JSONDecodeError:
                    continue

                if payload.get("audio"):
                    pcm_bytes = base64.b64decode(payload["audio"])
                    await session.send_realtime_input(
                        audio=types.Blob(data=pcm_bytes, mime_type="audio/pcm;rate=24000")
                    )
                    continue

                ctrl_type = payload.get("type")
                if ctrl_type == "audio_end":  # push-to-talk released: finish the turn now instead of waiting for silence
                    try:
                        await session.send_realtime_input(audio_stream_end=True)
                    except Exception:
                        pass
                    continue
                if ctrl_type == "cancel_response":
                    res = tracker.cancel(time.monotonic() * 1000.0)
                    await _send_json(websocket, {"type": "cancel_ack", **res})
                    continue

                if payload.get("text"):
                    user_text = str(payload["text"]).strip()
                    if not user_text:
                        continue
                    target = other_assistant(user_text)
                    if target:
                        await hand_over(target)
                        continue
                    tracker.on_user_input(time.monotonic() * 1000.0)
                    user_buf.append(user_text + " ")
                    if is_unsupported_action_request(user_text):
                        notice = await asyncio.to_thread(open_for_unavailable_feature)
                        prompt_text = (
                            f"The user asked: {user_text}\n"
                            "This is an unsupported demo feature and it has already been handled. "
                            f"Call no tool. Reply aloud with exactly:\n{notice}"
                        )
                    else:
                        prompt_text = user_text
                    await session.send_realtime_input(text=prompt_text)
        except WebSocketDisconnect:
            pass
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            print(f"[Jarvis Live] Uplink error: {redact_secrets(str(exc))[:200]}")

    async def gemini_to_ws() -> None:
        nonlocal session_closed
        try:
            # `session.receive()` ends after each completed turn; loop across turns
            # while messages arrive, and exit if the stream closes with zero messages.
            while not session_closed:
                got_any = False
                async for message in session.receive():
                    got_any = True
                    if session_closed:
                        break

                    if getattr(message, "go_away", None):
                        await _send_json(websocket, {"type": "status", "status": "session_ending"})

                    update = getattr(message, "session_resumption_update", None)
                    if update and getattr(update, "resumable", False) and getattr(update, "new_handle", None):
                        await _send_json(websocket, {"type": "resume_handle", "handle": update.new_handle})

                    sc = getattr(message, "server_content", None)
                    if sc is not None:
                        model_turn = getattr(sc, "model_turn", None)
                        if model_turn and getattr(model_turn, "parts", None):
                            for part in model_turn.parts:
                                inline = getattr(part, "inline_data", None)
                                if inline and getattr(inline, "data", None):
                                    out = tracker.on_model_output()
                                    if out.send_turn_start:
                                        await _send_json(websocket, {"type": "turn_start", "seq": out.seq})
                                    if out.forward_audio:
                                        audio_data = inline.data
                                        if isinstance(audio_data, str):
                                            audio_data = base64.b64decode(audio_data)
                                        await websocket.send_bytes(audio_data)
                                if getattr(part, "text", None) and not getattr(part, "thought", False):
                                    # Native-audio models speak instead; text parts only appear on other models,
                                    # and would duplicate the spoken transcript below.
                                    model_part_buf.append(part.text)
                                    if not model_buf and not seen_output_tx:
                                        await _send_json(
                                            websocket,
                                            {"type": "transcription", "role": "model", "text": part.text},
                                        )

                        in_tx = getattr(sc, "input_transcription", None)
                        if in_tx and getattr(in_tx, "text", None):
                            tracker.on_user_input(time.monotonic() * 1000.0)
                            user_buf.append(in_tx.text)
                            watch_for_command(in_tx.text)
                            await _send_json(
                                websocket,
                                {"type": "transcription", "role": "user", "text": in_tx.text},
                            )

                        out_tx = getattr(sc, "output_transcription", None)
                        if out_tx and getattr(out_tx, "text", None):
                            seen_output_tx = True
                            model_buf.append(out_tx.text)
                            await send_emotion(feeling.hear_reply(out_tx.text))
                            await _send_json(
                                websocket,
                                {"type": "transcription", "role": "model", "text": out_tx.text},
                            )

                        if getattr(sc, "interrupted", False):
                            await flush_turn()
                            boundary = tracker.on_boundary()
                            await _send_json(websocket, {"type": "interrupted", "next": boundary["next"]})

                        if getattr(sc, "turn_complete", False):
                            # A spoken request the model did not flag itself still opens the page (once).
                            if is_unsupported_action_request("".join(user_buf).strip()):
                                await asyncio.to_thread(open_for_unavailable_feature)
                            await flush_turn()
                            boundary = tracker.on_boundary()
                            await _send_json(websocket, {"type": "turnComplete", "next": boundary["next"]})

                    tool_call = getattr(message, "tool_call", None)
                    if tool_call and getattr(tool_call, "function_calls", None):
                        responses = []
                        for call in tool_call.function_calls:
                            call_id = getattr(call, "id", None)
                            call_name = str(getattr(call, "name", "") or "")
                            call_args = dict(getattr(call, "args", None) or {})
                            if call_name == "set_emotion":  # display only: not an action
                                await send_emotion(feeling.express(call_args.get("emotion")))
                                responses.append(
                                    types.FunctionResponse(id=call_id, name=call_name, response={"output": "ok"})
                                )
                                continue
                            if call_name == "unavailable_feature" and other_assistant("".join(user_buf)):
                                responses.append(types.FunctionResponse(
                                    id=call_id, name=call_name, response={"output": "The app is handing over."}
                                ))
                                continue
                            await _send_json(
                                websocket,
                                {"type": "tool_start", "id": call_id, "name": call_name, "args": call_args},
                            )
                            exec_out = await asyncio.to_thread(execute_tool, call_name, call_args)
                            await _send_json(
                                websocket,
                                {
                                    "type": "tool_finish",
                                    "id": call_id,
                                    "name": call_name,
                                    "args": call_args,
                                    "ok": exec_out["ok"],
                                    "result": exec_out["result"],
                                },
                            )
                            responses.append(
                                types.FunctionResponse(
                                    id=call_id,
                                    name=call_name,
                                    response={"output": exec_out["result"]},
                                )
                            )
                        await session.send_tool_response(function_responses=responses)
                if not got_any:
                    break
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            ce = classify_live_error(exc)
            if not session_closed:
                await _send_json(
                    websocket,
                    {"type": "error", "errorClass": ce.cls, "error": f"Gemini Live error: {ce.message}"},
                )
        finally:
            if not session_closed:
                await _send_json(websocket, {"type": "status", "status": "session_closed"})

    if greet:  # just switched in mid-conversation: say hello so the user knows who is listening
        try:
            tracker.on_user_input(time.monotonic() * 1000.0)
            await session.send_realtime_input(
                text=(
                    "The user has just switched to you. Greet them in one short, in-character sentence "
                    "(follow your NOTICE if you have one), then listen."
                )
            )
        except Exception as exc:
            print(f"[Jarvis Live] Greeting failed: {redact_secrets(str(exc))[:200]}")

    uplink_task = asyncio.create_task(ws_to_gemini(), name="jarvis-ws-uplink")
    downlink_task = asyncio.create_task(gemini_to_ws(), name="jarvis-gemini-downlink")

    try:
        done, pending = await asyncio.wait(
            {uplink_task, downlink_task},
            return_when=asyncio.FIRST_COMPLETED,
        )
        session_closed = True
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, *done, return_exceptions=True)
    finally:
        session_closed = True
        if command_task:
            command_task.cancel()
        try:
            await flush_turn()  # keep a half-finished exchange if the session ends mid-turn
        except Exception:
            pass
        try:
            await cm.__aexit__(None, None, None)
        except Exception:
            pass
        await _close_client()
        try:
            await websocket.close()
        except Exception:
            pass
