"""Demo v1 update: v1beta client, shared memory between assistants, greetings, emotions, shortcuts."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import create_app
from core import gemini_client, gemini_live, greetings, identities, memory
from core.emotion import EMOTIONS, SET_EMOTION_TOOL, detect_emotion, voice_style
from core.relationship import detect_affect


@pytest.fixture()
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("JARVIS_DEMO_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("JARVIS_ALLOW_TESTSERVER", "1")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    return tmp_path


def test_client_is_pinned_to_v1beta(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = {}
    monkeypatch.setattr(gemini_client.genai, "Client", lambda **kw: seen.update(kw) or SimpleNamespace())
    gemini_client.make_client("k")
    assert seen["http_options"].api_version == "v1beta"


@pytest.mark.parametrize("text,kind", [
    ("you look so beautiful today", "flirty"),
    ("will you be my girlfriend 😘", "flirty"),
    ("I love you", "affectionate"),
    ("what is a date in python?", None),
    ("open chrome", None),
])
def test_detect_affect(text: str, kind) -> None:
    assert detect_affect(text) == kind


def test_other_assistant_sees_flirting_and_asks_once(env: Path) -> None:
    memory.add_turn("user", "you look so beautiful today", persona="friday")
    memory.add_turn("model", "Stop it, you.", persona="friday")
    block = memory.other_conversation_block("jarvis")
    assert "beautiful" in block and "[flirty]" in block
    assert "NOTICE" in identities.build_system_instruction("jarvis")
    hello = greetings.switch_greeting("jarvis", "Sir")
    assert "Friday" in hello["reply"] and hello["reply"].endswith("?")
    assert memory.pending_curiosity("jarvis") is None  # asked once only
    assert "NOTICE" not in identities.build_system_instruction("jarvis")
    assert "beautiful" in identities.build_system_instruction("jarvis")  # still visible when asked


def test_friday_sees_jarvis_chat(env: Path) -> None:
    memory.add_turn("user", "I love you man", persona="jarvis")
    assert "love you" in memory.other_conversation_block("friday")
    assert "Jarvis" in greetings.switch_greeting("friday", "Boss")["reply"]


def test_sharing_off_hides_other_conversation(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    memory.add_turn("user", "you look so beautiful today", persona="friday")
    monkeypatch.setattr(memory, "get_share_memory", lambda: False)
    assert memory.other_conversation_block("jarvis") == ""
    assert memory.pending_curiosity("jarvis") is None
    assert "beautiful" not in identities.build_system_instruction("jarvis")


def test_new_emotions() -> None:
    for name in ("laughing", "serious", "crying", "angry", "loving", "flirty"):
        assert name in EMOTIONS and voice_style(name)
        assert name in SET_EMOTION_TOOL["parameters"]["properties"]["emotion"]["enum"]
    assert detect_emotion("haha that is so funny") == "laughing"


def test_live_config_plain_drops_tuning(env: Path) -> None:
    full = gemini_live._build_live_config("friday")
    plain = gemini_live._build_live_config("friday", plain=True)
    assert full.session_resumption is not None and full.realtime_input_config is not None
    assert plain.session_resumption is None and plain.realtime_input_config is None
    assert "LIVE VOICE RULES" in plain.system_instruction


def test_persona_and_endpoints(env: Path) -> None:
    assert "girlfriend" in identities.get_identity("friday").persona_prompt
    c = TestClient(create_app(port=8000))
    cfg = c.get("/api/config").json()
    assert cfg["shareMemory"] is True and "chord" in cfg["pushToTalk"]
    assert c.post("/api/config/pushtotalk", json={"enabled": True}).json()["enabled"] is True
    assert c.post("/api/memory/shared", json={"enabled": False}).json()["shared"] is False
    assert c.post("/api/diagnose").json()["checks"][0]["hint"]  # no key -> helpful hint
    c.post("/api/activation") if False else None
    assert {"count", "action", "ptt"} <= set(c.get("/api/activation").json())
