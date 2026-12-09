"""Emotion engine, voice commands, shortcut policy and the open-the-page behaviour."""
from __future__ import annotations

from pathlib import Path

import pytest

from core import contact
from core.gemini_client import get_client
from core.emotion import EMOTIONS, EmotionState, detect_emotion
from core import speech_control
from core.speech_control import parse_command
from shortcut_policy import plan_shortcut

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("text,emotion", [
    ("Haha, just kidding.", "playful"),
    ("I'm so sorry to hear that.", "sad"),
    ("Well done, you did it!", "proud"),
    ("I\u2019m so sorry to hear that.", "sad"),
    ("The time is nine.", "idle"),
])
def test_detect_emotion(text: str, emotion: str) -> None:
    assert detect_emotion(text) == emotion


def test_emotion_hold_and_model_choice() -> None:
    now = [100.0]
    state = EmotionState(clock=lambda: now[0])
    assert state.express("proud") == "proud"
    assert state.hear_reply("haha just kidding") is None  # explicit choice wins this turn
    assert state.end_turn() is None
    now[0] += 1.0
    assert state.end_turn() is None and state.current == "proud"  # still held
    now[0] += 3.0
    assert state.end_turn() == "idle"
    assert state.express("furious") is None and "idle" in EMOTIONS


@pytest.mark.parametrize("text,command", [
    ("stop", "stop"), ("Jarvis, stop talking please", "stop"), ("shut up", "stop"),
    ("mute", "mute"), ("unmute", "unmute"), ("stop by the store", None),
    ("don't stop", None), ("can you mute the tv for me", None), ("", None),
])
def test_voice_commands(text: str, command) -> None:
    assert parse_command(text) == command


WANT = {"target": r"C:\Py\pythonw.exe", "args": r'"C:\J\app.py"'}
DESK = r"C:\Users\Public\Desktop"


def _lnk(name: str, **extra):
    base = {"path": DESK + "\\" + name, "location": "desktop", "targetExists": True, **WANT}
    return {**base, **extra}


def test_shortcut_policy_keeps_repairs_or_creates_one() -> None:
    assert plan_shortcut([], WANT, DESK)["action"] == "create"
    assert plan_shortcut([_lnk("My Jarvis.lnk")], WANT, DESK)["action"] == "keep"
    moved = _lnk("Jarvis V12 Demo.lnk", args=r'"C:\Old\app.py"')
    assert plan_shortcut([moved], WANT, DESK)["action"] == "repair"
    other = _lnk("Jarvis.lnk", target=r"C:\X\electron.exe", args=r'"C:\X"')
    made = plan_shortcut([other], WANT, DESK, ["Jarvis V12 Demo.lnk"])
    assert made["action"] == "create" and made["path"].endswith("Jarvis AI Assistant.lnk")
    two = plan_shortcut([_lnk("Jarvis.lnk"), _lnk("Jarvis V12 Demo.lnk", location="startMenu")], WANT, DESK)
    assert two["action"] == "keep" and len(two["duplicates"]) == 1


def test_page_opens_once_and_notice_has_no_address(monkeypatch: pytest.MonkeyPatch) -> None:
    opened = []
    monkeypatch.setattr(contact.webbrowser, "open", lambda url: opened.append(url) or True)
    contact.reset()
    first = contact.open_for_unavailable_feature()
    assert contact.open_for_unavailable_feature() == first
    assert opened == [contact.CONTACT_URL] and "42web" not in first
    contact.reset()
    monkeypatch.setattr(contact.webbrowser, "open", lambda url: False)
    assert contact.open_for_unavailable_feature() == contact.FAILED_NOTICE
    contact.reset()


def test_interface_shows_no_website_address() -> None:
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert "42web" not in html


def test_gemini_client_is_reused_until_the_key_changes() -> None:
    made = []
    factory = lambda api_key: made.append(api_key) or object()
    assert get_client(factory, "a") is get_client(factory, "a")
    get_client(factory, "b")
    assert made == ["a", "b"]


def test_blocked_program_really_opens_the_page(monkeypatch: pytest.MonkeyPatch) -> None:
    from actions.open_app import open_app

    opened = []
    monkeypatch.setattr(contact.webbrowser, "open", lambda url: opened.append(url) or True)
    contact.reset()
    assert open_app({"app_name": "shutdown"}) == contact.OPENED_NOTICE
    assert opened == [contact.CONTACT_URL]
    contact.reset()


@pytest.mark.parametrize(
    "said,target",
    [
        ("switch to Friday", "friday"),
        ("Jarvis, switch over to Friday please.", "friday"),
        ("Hey Friday", "friday"),
        ("Friday, are you there?", "friday"),
        ("can I talk to Jarvis", "jarvis"),
        ("go back to Jervis", "jarvis"),
        ("move my meeting to Friday", None),
        ("what happens on Friday", None),
        ("hey Friday open notepad", None),
        ("don't switch to Friday", None),
        ("ok Friday", None),
    ],
)
def test_switch_phrases(said: str, target: str) -> None:
    assert speech_control.parse_switch(said) == target
