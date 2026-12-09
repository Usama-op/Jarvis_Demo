"""Memory and emotion features: persistence, learning, forgetting, prompts, API, privacy."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any, List

import pytest
from fastapi.testclient import TestClient

from app import create_app
from core import gemini_text as text_mod
from core import identities as id_mod
from core import memory
from core.emotion import detect_mood, tone_guidance


@pytest.fixture()
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("JARVIS_DEMO_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("JARVIS_ALLOW_TESTSERVER", "1")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    return tmp_path


@pytest.fixture()
def client(env: Path) -> TestClient:
    return TestClient(create_app(port=8000))


def _fake_gemini(monkeypatch: pytest.MonkeyPatch, seen: List[Any], reply: str = "Noted.") -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSyMockedKeyForMemoryTest123")

    def generate_content(*, model: str, contents: Any, config: Any) -> Any:
        seen.append({"contents": contents, "system": config.system_instruction})
        return SimpleNamespace(function_calls=[], candidates=[], text=reply)

    monkeypatch.setattr(text_mod.genai, "Client", lambda api_key: SimpleNamespace(models=SimpleNamespace(generate_content=generate_content)))


# ── Emotion ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    "text,mood",
    [
        ("I'm so stressed, the deadline is tomorrow and I can't cope", "stressed"),
        ("this is USELESS!! I hate it", "angry"),
        ("thanks, that was awesome", "happy"),
        ("I'm not good today", "sad"),
        ("wow can't wait!!", "excited"),
        ("I'm exhausted", "tired"),
        ("open notepad", "neutral"),
        ("I'm not happy", "sad"),
        ("", "neutral"),
    ],
)
def test_detect_mood(text: str, mood: str) -> None:
    assert detect_mood(text) == mood


def test_tone_guidance_only_for_real_moods() -> None:
    assert "calm" in tone_guidance("stressed").lower()
    assert tone_guidance("neutral") == ""


# ── Memory store ─────────────────────────────────────────────────────────────

def test_turns_survive_restart_and_are_capped(env: Path) -> None:
    memory.add_turn("user", "hello there", "happy")
    memory.add_turn("model", "Hello!")
    memory._CACHE["key"] = None  # simulate a fresh process
    assert [t["text"] for t in memory.recent_turns(5)] == ["hello there", "Hello!"]
    for i in range(memory.MAX_TURNS + 25):
        memory.add_turn("user", f"msg {i}")
    assert len(memory._load()["turns"]) == memory.MAX_TURNS
    assert memory.recent_turns(1)[0]["text"] == f"msg {memory.MAX_TURNS + 24}"


def test_learning_commands_and_facts(env: Path) -> None:
    assert memory.learn_from_user_text("Please remember that I take my coffee black.")["action"] == "remembered"
    memory.learn_from_user_text("my name is Sam and I like jazz music")
    out = memory.learn_from_user_text("call me Boss")
    assert out["address"] == "Boss"
    known = " | ".join(memory.facts()).lower()
    assert "coffee black" in known and "name is sam" in known and "likes jazz music" in known
    assert memory.learn_from_user_text("call me back later")["address"] is None  # not a name
    assert memory.learn_from_user_text("remember that I take my coffee black")["facts"] == []  # no duplicates

    assert memory.learn_from_user_text("forget that coffee black")["action"] == "forgot"
    assert "coffee" not in " ".join(memory.facts()).lower()
    memory.add_turn("user", "secret chat")
    assert memory.learn_from_user_text("okay, forget everything")["action"] == "cleared"
    assert memory.facts() == [] and memory.recent_turns(5) == []


def test_memory_off_saves_and_uses_nothing(env: Path) -> None:
    from core.config import set_memory_enabled

    set_memory_enabled(False)
    memory.add_turn("user", "should not be stored")
    assert memory.learn_from_user_text("remember that the sky is blue")["action"] is None
    assert memory.facts() == [] and memory.recent_turns(5) == [] and memory.prompt_block() == ""
    assert not (env / "memory.json").exists()


def test_corrupt_memory_file_recovers(env: Path) -> None:
    (env / "memory.json").write_text("{not json", encoding="utf-8")
    assert memory.recent_turns(3) == []
    memory.add_turn("user", "works again")
    assert memory.recent_turns(1)[0]["text"] == "works again"


def test_prompt_contains_memory_mood_and_respects_include_recent(env: Path) -> None:
    memory.learn_from_user_text("my name is Sam")
    memory.add_turn("user", "I had a rough day", "sad")
    memory.add_turn("model", "I'm sorry to hear that.")
    full = id_mod.build_system_instruction("jarvis")
    assert "name is Sam" in full and "rough day" in full and "last seemed sad" in full
    assert "EMOTIONAL INTELLIGENCE" in full
    facts_only = id_mod.build_system_instruction("jarvis", mood="stressed", include_recent=False)
    assert "name is Sam" in facts_only and "rough day" not in facts_only
    assert "stressed" in facts_only.lower()
    assert "persistent memory databases" not in full


def test_stored_text_cannot_break_the_prompt_budget(env: Path) -> None:
    for i in range(40):
        memory.add_turn("user", "x" * 1400)
    assert len(memory.prompt_block()) < 3600


# ── Text chat + API ──────────────────────────────────────────────────────────

def test_chat_remembers_across_requests_and_reports_mood(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: List[Any] = []
    _fake_gemini(monkeypatch, seen, "Of course, Sam.")
    first = client.post("/api/chat", json={"message": "my name is Sam, I'm so stressed about work", "identity": "jarvis"}).json()
    assert first["ok"] and first["mood"] == "stressed" and first["memory"] == "remembered"
    assert "stressed" in seen[0]["system"].lower() and "name is Sam" in seen[0]["system"]

    client.post("/api/chat", json={"message": "what did I just say?", "identity": "jarvis"})
    history = [c.parts[0].text for c in seen[1]["contents"]]
    assert any("stressed about work" in h for h in history) and "Of course, Sam." in history  # server-side history, no client history sent


def test_each_assistant_only_owns_its_own_replies(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: List[Any] = []
    _fake_gemini(monkeypatch, seen, "Right away, Sir.")
    client.post("/api/chat", json={"message": "the launch code word is kestrel", "identity": "jarvis"})
    client.post("/api/chat", json={"message": "what did I tell him?", "identity": "friday"})
    friday = seen[1]
    assert [c.parts[0].text for c in friday["contents"]] == ["what did I tell him?"]  # nothing "she" never said
    assert "kestrel" in friday["system"] and "J.A.R.V.I.S.: Right away, Sir." in friday["system"]
    assert "You are only F.R.I.D.A.Y." in friday["system"]
    assert [t["persona"] for t in client.get("/api/memory").json()["turns"]] == ["jarvis", "jarvis", "friday", "friday"]


def test_history_starts_with_the_user_and_untagged_turns_belong_to_jarvis(env: Path) -> None:
    old = [{"role": "model", "text": "orphan reply"}, {"role": "user", "text": "hello"}, {"role": "model", "text": "hi"}]
    assert [c.parts[0].text for c in text_mod._build_contents("next", old, "jarvis")] == ["hello", "hi", "next"]
    assert [c.parts[0].text for c in text_mod._build_contents("next", old, "friday")] == ["next"]


def test_typed_switch_hands_over_without_a_model_call(client: TestClient) -> None:
    body = client.post("/api/chat", json={"message": "Switch to Friday, please", "identity": "jarvis"}).json()
    assert body["ok"] and body["switchTo"] == "friday" and body["voice"] == "Aoede"
    assert "F.R.I.D.A.Y." in body["reply"] and "Boss" in body["reply"]


def test_chat_forget_everything_works_without_api_key(client: TestClient) -> None:
    memory.add_turn("user", "old chat")
    memory.add_fact("The user likes tea")
    body = client.post("/api/chat", json={"message": "Forget everything", "identity": "jarvis"}).json()
    assert body["ok"] and body["memory"] == "cleared" and "forgotten" in body["reply"].lower() or "wiped" in body["reply"].lower()
    assert memory.facts() == [] and memory.recent_turns(3) == []


def test_memory_routes(client: TestClient) -> None:
    memory.add_fact("The user likes tea")
    memory.add_turn("user", "hi")
    snap = client.get("/api/memory").json()
    assert snap["enabled"] is True and snap["facts"] == ["The user likes tea"] and snap["turns"][0]["text"] == "hi"
    assert client.post("/api/memory/enabled", json={"enabled": False}).json()["enabled"] is False
    assert client.get("/api/memory").json()["facts"] == []  # off means unused
    client.post("/api/memory/enabled", json={"enabled": True})
    assert client.post("/api/memory/clear").json()["facts"] == []
    assert client.get("/api/memory", headers={"Host": "evil.com"}).status_code == 403


def test_license_support_and_privacy_files() -> None:
    root = Path(__file__).resolve().parent.parent
    lic = (root / "LICENSE").read_text(encoding="utf-8")
    assert "Usama" in lic and "All rights reserved" in lic and "https://usama.42web.io" in lic
    assert "usama.42web.io" in (root / "SUPPORT.md").read_text(encoding="utf-8")
    assert "usama.42web.io" in (root / "README.md").read_text(encoding="utf-8")
    ignore = (root / ".gitignore").read_text(encoding="utf-8")
    assert ".env" in ignore and "memory.json" in ignore
