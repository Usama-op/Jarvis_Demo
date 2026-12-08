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

from actions.registry import execute_tool, get_tool_declarations
from core.config import get_active_identity_id, get_gemini_api_key, resolve_live_models
from core.gemini_errors import classify_live_error, redact_secrets
from core.identities import (
    UNSUPPORTED_FEATURE_RESPONSE,
    build_system_instruction,
    get_identity,
    is_unsupported_action_request,
)
from core.turn_tracker import TurnTracker


async def _send_json(ws: WebSocket, payload: Dict[str, Any]) -> None:
    try:
        await ws.send_text(json.dumps(payload))
    except Exception:
        pass


def _build_live_config(identity_id: str, resume_handle: Optional[str] = None) -> types.LiveConnectConfig:
    ident = get_identity(identity_id)
    tool_decls = get_tool_declarations()
    return types.LiveConnectConfig(
        response_modalities=[types.Modality.AUDIO],
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=ident.voice_name)
            )
        ),
        system_instruction=build_system_instruction(ident.id),
        realtime_input_config=types.RealtimeInputConfig(
            automatic_activity_detection=types.AutomaticActivityDetection(
                disabled=False,
                start_of_speech_sensitivity=types.StartSensitivity.START_SENSITIVITY_HIGH,
                end_of_speech_sensitivity=types.EndSensitivity.END_SENSITIVITY_HIGH,
                prefix_padding_ms=60,
                silence_duration_ms=600,  # allow a natural mid-sentence pause
            )
        ),
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        session_resumption=types.SessionResumptionConfig(handle=resume_handle),
        context_window_compression=types.ContextWindowCompressionConfig(
            sliding_window=types.SlidingWindow()
        ),
        tools=[types.Tool(function_declarations=tool_decls)] if tool_decls else None,
    )


async def handle_live_websocket(
    websocket: WebSocket, identity_param: Optional[str] = None, resume_handle: Optional[str] = None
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

    client = genai.Client(api_key=api_key)
    live_plan = resolve_live_models()
    model_candidates = live_plan["models"]
    live_config = _build_live_config(ident.id, resume_handle)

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
        candidate_cm = None
        try:
            candidate_cm = client.aio.live.connect(model=model_name, config=live_config)
            session = await asyncio.wait_for(candidate_cm.__aenter__(), timeout=12.0)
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
            print(f"[Jarvis Live] Connect failed ({model_name}, {ce.cls}): {redact_secrets(str(exc))[:240]}")
            if not ce.try_next_model:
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
                if ctrl_type == "cancel_response":
                    res = tracker.cancel(time.monotonic() * 1000.0)
                    await _send_json(websocket, {"type": "cancel_ack", **res})
                    continue

                if payload.get("text"):
                    user_text = str(payload["text"]).strip()
                    if not user_text:
                        continue
                    tracker.on_user_input(time.monotonic() * 1000.0)
                    if is_unsupported_action_request(user_text):
                        prompt_text = (
                            f"The user asked: {user_text}\n"
                            "This requests an unsupported demo feature. "
                            f"Reply aloud with this exact notice:\n{UNSUPPORTED_FEATURE_RESPONSE}"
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
                                    await _send_json(
                                        websocket,
                                        {"type": "transcription", "role": "model", "text": part.text},
                                    )

                        in_tx = getattr(sc, "input_transcription", None)
                        if in_tx and getattr(in_tx, "text", None):
                            tracker.on_user_input(time.monotonic() * 1000.0)
                            await _send_json(
                                websocket,
                                {"type": "transcription", "role": "user", "text": in_tx.text},
                            )

                        out_tx = getattr(sc, "output_transcription", None)
                        if out_tx and getattr(out_tx, "text", None):
                            await _send_json(
                                websocket,
                                {"type": "transcription", "role": "model", "text": out_tx.text},
                            )

                        if getattr(sc, "interrupted", False):
                            boundary = tracker.on_boundary()
                            await _send_json(websocket, {"type": "interrupted", "next": boundary["next"]})

                        if getattr(sc, "turn_complete", False):
                            boundary = tracker.on_boundary()
                            await _send_json(websocket, {"type": "turnComplete", "next": boundary["next"]})

                    tool_call = getattr(message, "tool_call", None)
                    if tool_call and getattr(tool_call, "function_calls", None):
                        responses = []
                        for call in tool_call.function_calls:
                            call_id = getattr(call, "id", None)
                            call_name = str(getattr(call, "name", "") or "")
                            call_args = dict(getattr(call, "args", None) or {})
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
        try:
            await cm.__aexit__(None, None, None)
        except Exception:
            pass
        await _close_client()
        try:
            await websocket.close()
        except Exception:
            pass
