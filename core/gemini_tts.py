"""Gemini text-to-speech for typed replies (`POST /api/tts`): Charon (Jarvis), Aoede (Friday).

Voice conversations do not use this: Gemini Live already returns speech.
"""
from __future__ import annotations

import asyncio
import base64
import io
import re
import wave
from typing import AsyncIterator

from google import genai
from google.genai import types

from core.config import get_gemini_api_key, resolve_tts_models
from core.gemini_errors import classify_live_error
from core.identities import CONTACT_URL, get_identity

MAX_TTS_CHARS = 1200
SAMPLE_RATE = 24000


class TtsError(Exception):
    """Speech could not be generated; the message is safe to show."""


def speakable_text(text: str) -> str:
    """Drop code blocks, links and markdown marks that sound wrong when read aloud."""
    s = re.sub(r"```.*?(?:```|$)", " The code is on screen. ", str(text or ""), flags=re.DOTALL)
    s = s.replace(CONTACT_URL, "usama dot 42web dot io")
    s = re.sub(r"https?://\S+", "the link on screen", s)
    s = re.sub(r"[*_#`>|]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()[:MAX_TTS_CHARS]


def to_pcm(data: bytes) -> bytes:
    """Return raw 24 kHz 16-bit mono PCM from either a WAV file or already-raw PCM."""
    if data[:4] != b"RIFF":
        return data
    with wave.open(io.BytesIO(data)) as wav:
        if (wav.getframerate(), wav.getsampwidth(), wav.getnchannels()) != (SAMPLE_RATE, 2, 1):
            raise TtsError("Gemini returned an unexpected audio format.")
        return wav.readframes(wav.getnframes())


async def stream_speech(text: str, identity_id: str) -> AsyncIterator[bytes]:
    """Yield PCM chunks as Gemini produces them, so playback can start early."""
    spoken = speakable_text(text)
    if not spoken:
        raise TtsError("Nothing to speak.")
    api_key = get_gemini_api_key()
    if not api_key:
        raise TtsError("No Gemini API key is configured.")

    config = types.GenerateContentConfig(
        response_modalities=["AUDIO"],
        speech_config=types.SpeechConfig(
            voice_config=types.VoiceConfig(
                prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=get_identity(identity_id).voice_name)
            )
        ),
    )
    client = genai.Client(api_key=api_key)
    message = "Gemini returned no audio."
    sent = False
    try:
        for model_name in resolve_tts_models():
            try:
                stream = await asyncio.to_thread(
                    client.models.generate_content_stream, model=model_name, contents=spoken, config=config
                )
                chunks = iter(stream)
                while (response := await asyncio.to_thread(next, chunks, None)) is not None:
                    candidates = getattr(response, "candidates", None) or []
                    content = getattr(candidates[0], "content", None) if candidates else None
                    for part in getattr(content, "parts", None) or []:
                        data = getattr(getattr(part, "inline_data", None), "data", None)
                        if data:
                            sent = True
                            yield to_pcm(base64.b64decode(data) if isinstance(data, str) else data)
                if sent:
                    return
            except TtsError:
                raise
            except Exception as exc:
                ce = classify_live_error(exc)
                message = ce.message
                if sent or not ce.try_next_model:
                    break
        if sent:
            return  # keep what already played
        raise TtsError(message)
    finally:
        try:
            client.close()
        except Exception:
            pass
