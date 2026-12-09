"""End-to-end backend, API, WebSocket, and Windows action tests for Jarvis V12 Public Demo."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

DEMO_ROOT = Path(__file__).resolve().parent.parent
if str(DEMO_ROOT) not in sys.path:
    sys.path.insert(0, str(DEMO_ROOT))

from actions import close_app as close_app_mod  # noqa: E402
from actions import open_app as open_app_mod  # noqa: E402
from actions import registry as registry_mod  # noqa: E402
from actions import windows_controls as win_ctrl_mod  # noqa: E402
from actions import youtube as youtube_mod  # noqa: E402
from app import create_app  # noqa: E402
from core import config as cfg_mod  # noqa: E402
from core import gemini_errors as err_mod  # noqa: E402
from core import gemini_live as live_mod  # noqa: E402
from core import gemini_text as text_mod  # noqa: E402
from core import gemini_tts as tts_mod  # noqa: E402
from core import identities as id_mod  # noqa: E402
from core import turn_tracker as tt_mod  # noqa: E402


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolate config directory and environment secrets for every test."""
    monkeypatch.setenv("JARVIS_DEMO_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("JARVIS_ALLOW_TESTSERVER", "1")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_LIVE_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_LIVE_FALLBACK_MODEL", raising=False)
    return tmp_path


@pytest.fixture()
def client(isolated_env: Path) -> TestClient:
    app = create_app(port=8000)
    return TestClient(app)


# ── 1. Server Health, Loopback Security, Config & Identities ────────────────


def test_health_and_root_ui(client: TestClient) -> None:
    res = client.get("/health")
    assert res.status_code == 200
    health = res.json()
    assert health["status"] == "online"
    assert health["app"] == "Jarvis V12 Public Demo"
    assert health["identity"] == "jarvis"
    assert health["voice"] == "Charon"

    assert client.get("/api/tools").status_code == 404
    assert client.post("/api/execute", json={"name": "lock_pc"}).status_code in (404, 405)
    tool_names = set(client.get("/api/config").json()["approvedTools"])
    assert tool_names == {
        "open_app",
        "close_app",
        "lock_pc",
        "volume_control",
        "brightness_control",
        "youtube_play",
    }

    root = client.get("/")
    assert root.status_code == 200
    assert "hudCanvas" in root.text
    assert "J.A.R.V.I.S." in root.text


def test_loopback_host_and_origin_protection(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app import _is_request_allowed

    bad_host = client.get("/health", headers={"Host": "evil.example.com:8000"})
    assert bad_host.status_code == 403

    bad_origin = client.post(
        "/api/config/identity",
        json={"identity": "friday"},
        headers={"Origin": "https://evil.example.com"},
    )
    assert bad_origin.status_code == 403

    assert _is_request_allowed("[::1]:8000", "http://[::1]:8000", 8000) is True
    monkeypatch.delenv("JARVIS_ALLOW_TESTSERVER", raising=False)
    assert _is_request_allowed("testserver", "http://testserver", 8000) is False


def test_identity_switching_preserves_charon_and_aoede(client: TestClient) -> None:
    cfg0 = client.get("/api/config").json()
    assert cfg0["identity"] == "jarvis"
    assert cfg0["activeIdentity"]["voiceName"] == "Charon"
    assert cfg0["identities"]["jarvis"]["hudType"] == "arc_reactor"
    assert cfg0["identities"]["friday"]["voiceName"] == "Aoede"
    assert cfg0["identities"]["friday"]["hudType"] == "friday_core"

    sw = client.post("/api/config/identity", json={"identity": "friday"})
    assert sw.status_code == 200
    sw_body = sw.json()
    assert sw_body["identity"] == "friday"
    assert sw_body["activeIdentity"]["voiceName"] == "Aoede"
    assert client.get("/api/config").json()["identity"] == "friday"

    bad = client.post("/api/config/identity", json={"identity": "ultron"})
    assert bad.status_code == 400

    j_prompt = id_mod.build_system_instruction("jarvis")
    f_prompt = id_mod.build_system_instruction("friday")
    assert "J.A.R.V.I.S." in j_prompt
    assert "F.R.I.D.A.Y." in f_prompt
    for prompt in (j_prompt, f_prompt):
        assert "42web" not in prompt and "unavailable_feature" in prompt


def test_model_resolution_defaults(isolated_env: Path) -> None:
    live = cfg_mod.resolve_live_models({})
    assert live["models"] == ["gemini-4-live", "gemini-3.8-live"]
    text = cfg_mod.resolve_text_models({})
    assert text == ["gemini-4-hydrogen", "gemini-3.8-flash"]
    assert cfg_mod.resolve_tts_models({}) == ["gemini-3.8-flash-tts", "gemini-3.8-flash-lite-tts"]


def test_api_key_validation_save_and_redaction(
    client: TestClient,
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_models = MagicMock()
    fake_models.list.return_value = iter([SimpleNamespace(name="models/gemini-3.8-flash")])
    fake_client_ctor = MagicMock(return_value=SimpleNamespace(models=fake_models))
    monkeypatch.setattr("google.genai.Client", fake_client_ctor)

    res = client.post("/api/config/apikey", json={"apiKey": "AIzaSyFakeDemoKey1234567890"})
    assert res.status_code == 200
    assert res.json()["hasApiKey"] is True
    assert res.json()["validated"] is True

    # Placeholder `.env.example` value should never mask UI-saved key or count as configured
    monkeypatch.setenv("GEMINI_API_KEY", "your_gemini_api_key_here")
    assert cfg_mod.get_gemini_api_key() == "AIzaSyFakeDemoKey1234567890"

    cfg = client.get("/api/config").json()
    assert cfg["hasApiKey"] is True
    assert "AIzaSyFakeDemoKey1234567890" not in str(cfg)
    assert cfg_mod.get_gemini_api_key() == "AIzaSyFakeDemoKey1234567890"

    empty_res = client.post("/api/config/apikey", json={"apiKey": "   "})
    assert empty_res.status_code == 400

    redacted = err_mod.redact_secrets("Auth failed for key=AIzaSySecretKey9876543210")
    assert "AIzaSySecretKey9876543210" not in redacted
    ce = err_mod.classify_live_error(Exception("403 API_KEY_INVALID AIzaSySecretKey9876543210"))
    assert ce.cls == "invalid_api_key"
    assert "AIzaSySecretKey9876543210" not in ce.message


# ── 2. Unsupported Feature Guard & Text Chat Pipeline ───────────────────────


@pytest.mark.parametrize(
    "prompt,expected_block",
    [
        ("Send a WhatsApp message to Ali", True),
        ("Please schedule a daily reminder at 9am", True),
        ("Take a screenshot of my screen", True),
        ("Change my desktop wallpaper to space", True),
        ("Enable MediaPipe hand gesture control", True),
        ("Launch Scout research agent to browse Amazon", True),
        ("Connect to my ESP32 relay", True),
        ("What is WhatsApp?", False),
        ("Explain how MediaPipe hand tracking works", False),
        ("Set volume to 45%", False),
        ("Open Notepad", False),
        ("Write python code to delete files", False),
        ("Can you explain how to delete files in Linux?", False),
        ("Is it safe to shut down my computer during an update?", False),
        ("Hey Jarvis, please shut down my computer", True),
    ],
)
def test_unsupported_request_classifier(prompt: str, expected_block: bool) -> None:
    assert id_mod.is_unsupported_action_request(prompt) is expected_block


def test_chat_unsupported_request_returns_exact_notice_without_calling_gemini(
    client: TestClient,
) -> None:
    res = client.post(
        "/api/chat",
        json={"message": "Send a WhatsApp message to John", "identity": "jarvis"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert body["unsupported"] is True
    assert body["reply"] == id_mod.UNSUPPORTED_FEATURE_RESPONSE
    assert "42web" not in body["reply"]


def test_chat_requires_api_key_when_missing(client: TestClient) -> None:
    res = client.post("/api/chat", json={"message": "Hello Jarvis", "identity": "jarvis"})
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is False
    assert body["error"] == "NO_API_KEY"


def test_chat_executes_approved_tool_call_and_rejects_unapproved(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSyMockedKeyForTextTest1234")
    monkeypatch.setattr(win_ctrl_mod, "_set_volume", lambda pct: True)

    calls: List[int] = []

    def fake_generate_content(*, model: str, contents: Any, config: Any) -> Any:
        calls.append(len(contents))
        if len(calls) == 1:
            fc = SimpleNamespace(name="volume_control", args={"action": "set", "level": 35})
            return SimpleNamespace(
                function_calls=[fc],
                candidates=[SimpleNamespace(content=SimpleNamespace(role="model", parts=[]))],
                text="",
            )
        return SimpleNamespace(function_calls=[], candidates=[], text="Volume adjusted to 35%.")

    fake_client = SimpleNamespace(models=SimpleNamespace(generate_content=fake_generate_content))
    monkeypatch.setattr(text_mod.genai, "Client", lambda api_key: fake_client)

    res = client.post("/api/chat", json={"message": "Set volume to 35%", "identity": "friday"})
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert body["identity"] == "friday"
    assert body["voice"] == "Aoede"
    assert body["reply"] == "Volume adjusted to 35%."
    assert len(body["toolEvents"]) == 1
    assert body["toolEvents"][0]["name"] == "volume_control"
    assert body["toolEvents"][0]["ok"] is True

    # Registry strictly rejects unknown tools even if Gemini ever emits one
    blocked = registry_mod.execute_tool("whatsapp_send", {"to": "123"})
    assert blocked["ok"] is False
    assert blocked["result"] == id_mod.UNSUPPORTED_FEATURE_RESPONSE


# ── 3. Gemini Live WebSocket Pipeline & TurnTracker ─────────────────────────


def test_turn_tracker_drops_stale_audio_on_cancel_and_resumes_after_boundary() -> None:
    tracker = tt_mod.TurnTracker()
    out1 = tracker.on_model_output()
    assert out1.send_turn_start is True
    assert out1.forward_audio is True

    cancel = tracker.cancel(now_ms=100.0)
    assert cancel["effect"] == "cancelled_active"
    stale = tracker.on_model_output()
    assert stale.forward_audio is False

    tracker.on_boundary()
    resumed = tracker.on_model_output()
    assert resumed.send_turn_start is True
    assert resumed.forward_audio is True


def test_live_websocket_without_api_key_closes_4001(client: TestClient) -> None:
    with client.websocket_connect("/live?identity=jarvis") as ws:
        msg = ws.receive_json()
        assert msg["type"] == "error"
        assert msg["errorClass"] == "no_api_key"


def test_live_websocket_multiturn_audio_tool_and_voice_configs(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    import json

    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSyMockedLiveKey123456789")
    monkeypatch.setattr(win_ctrl_mod, "_IS_WINDOWS", True)
    monkeypatch.setattr(win_ctrl_mod, "_get_volume", lambda: 62)

    captured_configs: List[Any] = []
    sent_audio_blobs: List[bytes] = []
    sent_tool_responses: List[Any] = []
    uplink_seen = asyncio.Event()

    class FakeLiveSession:
        def __init__(self) -> None:
            self._receive_round = 0

        async def send_realtime_input(self, *, audio: Any = None, **kwargs: Any) -> None:
            if audio is not None:
                sent_audio_blobs.append(audio.data)
                uplink_seen.set()

        async def send_tool_response(self, *, function_responses: Any) -> None:
            sent_tool_responses.extend(function_responses)

        async def receive(self):
            self._receive_round += 1
            if self._receive_round == 1:
                await asyncio.wait_for(uplink_seen.wait(), timeout=2.0)
                # Turn 1: tool call -> audio chunk -> turn complete
                yield SimpleNamespace(
                    tool_call=SimpleNamespace(
                        function_calls=[SimpleNamespace(id="call-1", name="volume_control", args={"action": "get"})]
                    ),
                    server_content=None,
                    go_away=None,
                )
                yield SimpleNamespace(
                    tool_call=None,
                    go_away=None,
                    server_content=SimpleNamespace(
                        model_turn=SimpleNamespace(
                            parts=[
                                SimpleNamespace(
                                    inline_data=SimpleNamespace(data=b"\x01\x02\x03\x04"),
                                    text=None,
                                )
                            ]
                        ),
                        input_transcription=SimpleNamespace(text="What is the volume?"),
                        output_transcription=SimpleNamespace(text="Master volume is 62%."),
                        interrupted=False,
                        turn_complete=True,
                    ),
                )
            elif self._receive_round == 2:
                # Turn 2: verifies the loop continues across turns cleanly
                yield SimpleNamespace(
                    tool_call=None,
                    go_away=None,
                    server_content=SimpleNamespace(
                        model_turn=SimpleNamespace(
                            parts=[
                                SimpleNamespace(
                                    inline_data=SimpleNamespace(data=b"\x05\x06\x07\x08"),
                                    text="secret_thought_token",
                                    thought=True,
                                )
                            ]
                        ),
                        input_transcription=None,
                        output_transcription=SimpleNamespace(text="Standing by."),
                        interrupted=False,
                        turn_complete=True,
                    ),
                )
            # Round 3: empty async generator simulates Gemini session closing cleanly

    class FakeConnectCM:
        async def __aenter__(self) -> FakeLiveSession:
            return FakeLiveSession()

        async def __aexit__(self, exc_type, exc, tb) -> None:
            return None

    class FakeAioLive:
        def connect(self, *, model: str, config: Any) -> FakeConnectCM:
            captured_configs.append((model, config))
            return FakeConnectCM()

    closed_state = {"sync": False, "async": False}

    async def fake_aclose():
        closed_state["async"] = True

    fake_client = SimpleNamespace(
        aio=SimpleNamespace(live=FakeAioLive(), aclose=fake_aclose),
        close=lambda: closed_state.__setitem__("sync", True),
    )
    monkeypatch.setattr(live_mod.genai, "Client", lambda api_key: fake_client)

    with client.websocket_connect("/live?identity=friday") as ws:
        connecting = ws.receive_json()
        assert connecting == {"type": "status", "status": "connecting_gemini"}

        connected = ws.receive_json()
        assert connected["type"] == "status"
        assert connected["status"] == "connected"
        assert connected["identity"] == "friday"
        assert connected["voice"] == "Aoede"

        ws.send_bytes(b"\x10\x20\x30\x40")

        collected_json: List[Dict[str, Any]] = []
        collected_bytes: List[bytes] = []
        while True:
            msg = ws.receive()
            if msg["type"] == "websocket.close":
                break
            if "bytes" in msg and msg["bytes"] is not None:
                collected_bytes.append(msg["bytes"])
            elif "text" in msg and msg["text"] is not None:
                parsed = json.loads(msg["text"])
                collected_json.append(parsed)
                if parsed.get("type") == "status" and parsed.get("status") == "session_closed":
                    break

    assert captured_configs[0][1].speech_config.voice_config.prebuilt_voice_config.voice_name == "Aoede"
    assert any(m.get("type") == "tool_finish" and m.get("name") == "volume_control" and m.get("ok") for m in collected_json)
    assert sum(1 for m in collected_json if m.get("type") == "turnComplete") == 2
    assert len(collected_bytes) == 2
    assert sent_tool_responses and sent_tool_responses[0].response == {"output": "Master volume is 62%."}
    assert b"\x10\x20\x30\x40" in sent_audio_blobs
    assert not any("secret_thought_token" in str(m) for m in collected_json)
    assert closed_state["async"] is True and closed_state["sync"] is True

    # Voice exchanges are remembered (thought tokens are not) and the page is told the user's mood
    from core import memory as memory_mod

    saved = [(t["role"], t["text"]) for t in memory_mod.recent_turns(10)]
    assert ("user", "What is the volume?") in saved
    assert ("model", "Master volume is 62%.") in saved
    assert ("model", "Standing by.") in saved
    assert not any("secret_thought_token" in text for _role, text in saved)
    assert any(m.get("type") == "mood" for m in collected_json)


def test_live_greets_after_a_switch_and_hands_over_on_request(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio
    import json

    from core import contact as contact_mod

    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSyMockedKeyForSwitchTest1234")
    typed: List[str] = []
    answers: List[Any] = []
    opened: List[str] = []
    monkeypatch.setattr(contact_mod.webbrowser, "open", lambda url: opened.append(url) or True)

    class FakeSession:
        rounds = 0

        async def send_realtime_input(self, **kwargs: Any) -> None:
            typed.append(kwargs.get("text"))

        async def send_tool_response(self, function_responses: Any) -> None:
            answers.extend(function_responses)

        async def receive(self):
            self.rounds += 1
            if self.rounds > 1:
                return
            yield SimpleNamespace(go_away=None, tool_call=None, server_content=SimpleNamespace(
                model_turn=None, input_transcription=SimpleNamespace(text="switch to Friday"),
                output_transcription=None, interrupted=False, turn_complete=False))
            call = SimpleNamespace(id="c1", name="unavailable_feature", args={})
            yield SimpleNamespace(go_away=None, server_content=None, tool_call=SimpleNamespace(function_calls=[call]))
            await asyncio.sleep(0.8)  # quiet: the hand-over fires

    class FakeConnect:
        async def __aenter__(self) -> FakeSession:
            return FakeSession()

        async def __aexit__(self, *exc: Any) -> None:
            return None

    async def aclose() -> None:
        return None

    fake = SimpleNamespace(
        aio=SimpleNamespace(live=SimpleNamespace(connect=lambda **kw: FakeConnect()), aclose=aclose),
        close=lambda: None,
    )
    monkeypatch.setattr(live_mod.genai, "Client", lambda api_key: fake)

    seen: List[Dict[str, Any]] = []
    with client.websocket_connect("/live?identity=jarvis&greet=1") as ws:
        while True:
            msg = ws.receive()
            if msg["type"] == "websocket.close":
                break
            if msg.get("text"):
                seen.append(json.loads(msg["text"]))
                if seen[-1].get("status") == "session_closed":
                    break

    assert any(t and "just switched to you" in t for t in typed)
    assert {"type": "switch_identity", "identity": "friday"} in seen
    assert opened == [] and not any(m.get("type") == "tool_start" for m in seen)  # not an "unsupported" request
    assert len(answers) == 1


# ── 4. Approved Windows Controls & YouTube Validation ───────────────────────


def test_open_app_validation_and_safety(monkeypatch: pytest.MonkeyPatch) -> None:
    assert "Please specify an application name" in open_app_mod.open_app({})
    assert "Invalid" in open_app_mod.open_app({"app_name": "notepad && calc"})
    assert "Invalid" in open_app_mod.open_app({"app_name": "calc; whoami"})
    assert "file paths" in open_app_mod.open_app({"app_name": r"\\evil\share\payload.exe"})
    assert "file paths" in open_app_mod.open_app({"app_name": "C:/Windows/System32/cmd.exe"})
    assert "file paths" in open_app_mod.open_app({"app_name": "file:c:/windows/win.ini"})
    assert "unsupported URI scheme" in open_app_mod.open_app({"app_name": "ms-msdt:id"})
    assert "not website URLs" in open_app_mod.open_app({"app_name": "youtube.com"})

    launched: List[str] = []
    monkeypatch.setattr(open_app_mod, "_SYSTEM", "Windows")
    monkeypatch.setattr(open_app_mod.app_identity, "running", lambda spoken, include_self=True: [])
    monkeypatch.setattr(open_app_mod.app_identity, "snapshot", lambda: {})
    monkeypatch.setattr(open_app_mod.app_identity, "wait_for_launch", lambda *a, **kw: None)
    monkeypatch.setattr(
        open_app_mod,
        "_launch_windows",
        lambda app_name, spoken: (launched.append(spoken) or True, "notepad.exe"),
    )
    res = registry_mod.execute_tool("open_app", {"app_name": "Notepad"})
    assert res["ok"] is True
    assert launched == ["Notepad"]


def test_close_app_refuses_not_running_and_self_pid(monkeypatch: pytest.MonkeyPatch) -> None:
    assert "Please specify an application name" in close_app_mod.close_app({})
    monkeypatch.setattr(close_app_mod, "_get_visible_windows", lambda: [])
    monkeypatch.setattr(close_app_mod, "_is_process_running", lambda img: False)
    msg = close_app_mod.close_app({"app_name": "Notepad"})
    assert "doesn't appear to be open" in msg

    # Verify own PID is filtered out and never terminated
    monkeypatch.setattr(
        close_app_mod,
        "_get_visible_windows",
        lambda: [{"hwnd": 123, "title": "Python Demo", "pid": os.getpid(), "process": "python.exe"}],
    )
    msg_self = close_app_mod.close_app({"app_name": "Python"})
    assert "doesn't appear to be open" in msg_self


def test_windows_controls_volume_brightness_and_lock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(win_ctrl_mod, "_IS_WINDOWS", True)
    state = {"vol": 50, "bright": 70, "muted": False, "locked": False}
    monkeypatch.setattr(win_ctrl_mod, "_get_volume", lambda: state["vol"])
    monkeypatch.setattr(win_ctrl_mod, "_set_volume", lambda p: state.__setitem__("vol", p) or True)
    monkeypatch.setattr(win_ctrl_mod, "_set_mute", lambda m: state.__setitem__("muted", m) or True)
    monkeypatch.setattr(win_ctrl_mod, "_get_brightness", lambda: state["bright"])
    monkeypatch.setattr(win_ctrl_mod, "_set_brightness", lambda p: state.__setitem__("bright", p) or True)

    assert "100%" in win_ctrl_mod.volume_control({"action": "set", "level": 150})
    assert "valid volume" in win_ctrl_mod.volume_control({"action": "set", "level": "invalid"})
    assert "0%" in win_ctrl_mod.brightness_control({"action": "set", "level": -5})
    assert "valid brightness" in win_ctrl_mod.brightness_control({"action": "set", "level": "invalid"})

    state["vol"] = 50
    state["bright"] = 70
    assert "50%" in win_ctrl_mod.volume_control({"action": "get"})
    assert "60%" in win_ctrl_mod.volume_control({"action": "up"})
    assert "muted" in win_ctrl_mod.volume_control({"action": "mute"}).lower()
    assert "70%" in win_ctrl_mod.brightness_control({"action": "get"})
    assert "80%" in win_ctrl_mod.brightness_control({"action": "up"})

    fake_user32 = SimpleNamespace(LockWorkStation=lambda: state.__setitem__("locked", True) or 1)
    monkeypatch.setattr(win_ctrl_mod.ctypes, "windll", SimpleNamespace(user32=fake_user32), raising=False)
    lock_msg = win_ctrl_mod.lock_pc({})
    assert state["locked"] is True
    assert "locked" in lock_msg.lower()


def test_youtube_url_validation_and_mocked_play(monkeypatch: pytest.MonkeyPatch) -> None:
    assert youtube_mod.is_valid_youtube_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ") is True
    assert youtube_mod.is_valid_youtube_url("https://youtu.be/dQw4w9WgXcQ") is True
    assert youtube_mod.is_valid_youtube_url("javascript:alert(1)") is False
    assert youtube_mod.is_valid_youtube_url("https://evil.example.com/watch?v=1") is False

    opened: List[str] = []
    monkeypatch.setattr(youtube_mod, "_open_url", lambda url: opened.append(url) or True)
    monkeypatch.setattr(
        youtube_mod,
        "_scrape_top_video",
        lambda q: {"url": "https://www.youtube.com/watch?v=test123", "title": "Test Video"},
    )
    res = youtube_mod.youtube_play({"action": "play", "query": "lofi beats in fullscreen"})
    assert "Now playing: Test Video" in res
    assert "fullscreen" in res.lower()
    assert opened == ["https://www.youtube.com/watch?v=test123"]

    bad = youtube_mod.youtube_play({"action": "play", "url": "https://evil.example.com"})
    assert "Only valid YouTube URLs" in bad

    monkeypatch.setattr(youtube_mod, "_IS_WINDOWS", True)
    monkeypatch.setattr(youtube_mod, "_find_youtube_window", lambda: None)
    assert youtube_mod._send_youtube_key(0x4B) is False
    assert "Could not reach" in youtube_mod.youtube_play({"action": "pause"})


# ── 5. Regression checks for launch / close safety ──────────────────────────


@pytest.mark.parametrize("name", ["logoff", "LogOff.exe", "shutdown", "tsdiscon", "logoff."])
def test_open_app_blocks_session_ending_programs(name: str) -> None:
    assert open_app_mod.open_app({"app_name": name}) == id_mod.UNSUPPORTED_FEATURE_RESPONSE


def test_open_app_does_not_run_scripts() -> None:
    assert open_app_mod._is_launchable("tool.bat") is False
    assert open_app_mod._is_launchable("tool.vbs") is False
    assert open_app_mod._is_launchable("code.cmd") is True
    assert open_app_mod._is_launchable("notepad.exe") is True


def _win(title: str, process: str, pid: int = 999999) -> Dict[str, Any]:
    return {"hwnd": 1, "title": title, "pid": pid, "process": process}


def test_close_app_matching_is_precise(monkeypatch: pytest.MonkeyPatch) -> None:
    windows = [_win("Notepad tips - Google Chrome", "chrome.exe"), _win("a.txt - Notepad", "notepad.exe")]
    monkeypatch.setattr(close_app_mod, "_get_visible_windows", lambda: windows)
    found = close_app_mod._find_target_windows("Notepad", "notepad.exe")
    assert [w["process"] for w in found] == ["notepad.exe"]
    assert close_app_mod._find_target_windows("e") == []


def test_close_app_force_kills_only_when_asked(monkeypatch: pytest.MonkeyPatch) -> None:
    kills: List[bool] = []
    monkeypatch.setattr(close_app_mod, "_get_visible_windows", lambda: [])
    monkeypatch.setattr(close_app_mod, "_is_process_running", lambda img: True)
    monkeypatch.setattr(close_app_mod, "_wait_for_close", lambda *a, **k: False)
    monkeypatch.setattr(close_app_mod, "_run_taskkill", lambda img, force=False: kills.append(force) or (False, False))
    assert "still open" in close_app_mod.close_app({"app_name": "Notepad"})
    assert kills == [False]


def test_tts_text_cleanup_and_wav_unwrap() -> None:
    import io
    import wave

    spoken = tts_mod.speakable_text("**Hi** see https://example.com/x\n```py\nprint(1)\n```")
    assert "http" not in spoken and "print" not in spoken and "*" not in spoken
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(24000)
        wav.writeframes(b"\x01\x02" * 4)
    assert tts_mod.to_pcm(buf.getvalue()) == b"\x01\x02" * 4
    assert tts_mod.to_pcm(b"\x01\x02") == b"\x01\x02"


@pytest.mark.parametrize("identity,voice", [("jarvis", "Charon"), ("friday", "Aoede")])
def test_tts_endpoint_uses_identity_voice(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, identity: str, voice: str
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSyMockedTtsKey1234567890")
    seen: List[str] = []

    def fake_stream(*, model: str, contents: str, config: Any) -> Any:
        seen.append(config.speech_config.voice_config.prebuilt_voice_config.voice_name)
        part = SimpleNamespace(inline_data=SimpleNamespace(data=b"\x01\x02"))
        return [SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=[part]))])]

    fake = SimpleNamespace(models=SimpleNamespace(generate_content_stream=fake_stream), close=lambda: None)
    monkeypatch.setattr(tts_mod.genai, "Client", lambda api_key: fake)
    res = client.post("/api/tts", json={"text": "Hello", "identity": identity})
    assert res.status_code == 200 and res.content == b"\x01\x02"
    assert seen == [voice]


def test_tts_stream_falls_back_and_yields_each_chunk(isolated_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSyMockedTtsKey1234567890")
    tried: List[str] = []

    def chunk(data: bytes) -> Any:
        part = SimpleNamespace(inline_data=SimpleNamespace(data=data))
        return SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=[part]))])

    def fake_stream(*, model: str, contents: str, config: Any) -> Any:
        tried.append(model)
        if len(tried) == 1:
            raise RuntimeError("model is not found")
        return [chunk(b"ab"), chunk(b"cd")]

    fake = SimpleNamespace(models=SimpleNamespace(generate_content_stream=fake_stream), close=lambda: None)
    monkeypatch.setattr(tts_mod.genai, "Client", lambda api_key: fake)

    async def collect() -> List[bytes]:
        return [c async for c in tts_mod.stream_speech("Hello", "jarvis")]

    assert asyncio.run(collect()) == [b"ab", b"cd"]
    assert len(tried) == 2


def test_shortcut_passes_paths_through_environment(isolated_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import create_shortcut

    calls: List[Any] = []

    def fake_run(cmd, env, **kwargs):
        calls.append((cmd, env))
        return SimpleNamespace(returncode=0, stdout='{"desktop": "C:/D", "candidates": [], "taken": []}')

    monkeypatch.setattr(create_shortcut.sys, "platform", "win32")
    monkeypatch.setattr(create_shortcut.subprocess, "run", fake_run)
    assert create_shortcut.main() == 0
    assert len(calls) == 2  # one scan, one save: exactly one shortcut
    cmd, env = calls[1]
    assert env["JARVIS_DIR"] == str(create_shortcut.ROOT)
    assert str(create_shortcut.ROOT) not in " ".join(cmd)
    assert env["JARVIS_ARGS"].startswith('"') and env["JARVIS_ARGS"].endswith('app.py"')
    assert Path(env["JARVIS_ICON"]).is_file()  # icon is generated in the user config dir
    assert str(isolated_env) in env["JARVIS_ICON"]


class _FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_lifecycle_quits_after_window_closes_but_survives_reload() -> None:
    from app import Lifecycle

    clock = _FakeClock()
    life = Lifecycle(clock=clock)
    life.beat()
    clock.now += 60
    assert life.should_exit() is False  # heartbeat keeps it alive indefinitely while seen recently
    life.beat()
    life.bye()
    clock.now += Lifecycle.GRACE_AFTER_BYE - 1
    life.beat()  # reload: the new page says hello within the grace period
    clock.now += Lifecycle.GRACE_AFTER_BYE + 1
    assert life.should_exit() is False
    life.bye()
    clock.now += Lifecycle.GRACE_AFTER_BYE + 0.1
    assert life.should_exit() is True  # window really closed


def test_lifecycle_quits_when_nobody_opens_or_window_vanishes() -> None:
    from app import Lifecycle

    clock = _FakeClock()
    never_opened = Lifecycle(clock=clock)
    clock.now += Lifecycle.STARTUP_GRACE - 1
    assert never_opened.should_exit() is False
    clock.now += 2
    assert never_opened.should_exit() is True

    clock2 = _FakeClock()
    crashed = Lifecycle(clock=clock2)
    crashed.beat()
    clock2.now += Lifecycle.HEARTBEAT_TIMEOUT + 1
    assert crashed.should_exit() is True


def test_heartbeat_and_bye_routes_drive_lifecycle(client: TestClient) -> None:
    life = client.app.state.lifecycle
    assert client.post("/api/heartbeat").json() == {"ok": True}
    assert life._seen is True
    res = client.post("/api/bye")
    assert res.status_code == 204
    assert life._bye_at is not None
    client.post("/api/heartbeat")  # reload cancels the pending quit
    assert life._bye_at is None


def test_pick_port_skips_busy_ports() -> None:
    import socket

    from app import _pick_port

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as busy:
        busy.bind(("127.0.0.1", 0))
        taken = busy.getsockname()[1]
        assert _pick_port("127.0.0.1", taken) != taken


def test_no_console_launch_never_crashes_on_missing_streams(isolated_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import app as app_mod

    monkeypatch.setattr(app_mod.sys, "stdout", None)
    monkeypatch.setattr(app_mod.sys, "stderr", None)
    app_mod._ensure_streams()
    print("pythonw has no console")  # must not raise
    assert (isolated_env / "jarvis.log").is_file()


def test_generated_icon_is_a_valid_ico() -> None:
    import struct

    import create_shortcut

    data = create_shortcut.make_icon_bytes(64)
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    assert (reserved, kind, count) == (0, 1, 1)
    width, height, _c, _r, _planes, bpp, length, offset = struct.unpack("<BBBBHHII", data[6:22])
    assert (width, height, bpp) == (64, 64, 32)
    assert data[offset:offset + 8] == b"\x89PNG\r\n\x1a\n"
    assert len(data) == offset + length


def test_demo_banner_is_a_top_bar_not_an_overlay() -> None:
    html = (DEMO_ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert "demo-watermark" not in html and "DEMO VERSION" not in html
    shell = html.index('<div class="app-shell">')
    bar = html.index('class="demo-bar"')
    header = html.index('<header class="hud-header">')
    assert shell < bar < header  # first thing in the window, above the HUD header
    assert "42web" not in html and 'href="http' not in html


def test_running_copy_is_found_on_its_fallback_port(isolated_env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import app as app_module

    monkeypatch.setattr(app_module, "get_config_dir", lambda: isolated_env)
    monkeypatch.setattr(app_module, "_already_running", lambda url: url.endswith(":8001"))
    assert app_module._find_running("127.0.0.1", 8000) is None
    (isolated_env / "port").write_text("8001", encoding="utf-8")
    assert app_module._find_running("127.0.0.1", 8000) == "http://127.0.0.1:8001"
