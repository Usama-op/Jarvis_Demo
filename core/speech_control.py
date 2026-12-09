"""Spoken "stop", "mute", "unmute" and "switch to Friday / Jarvis" commands.

The WHOLE utterance must be a command plus harmless filler, so "stop by the store",
"don't stop" or "can you mute the tv for me" never trigger it.
"""
from __future__ import annotations

import re
from typing import List, Optional

_FILLER = {
    "please", "pls", "ok", "okay", "hey", "hi", "now", "right", "just", "thanks", "thank", "you",
    "sir", "boss", "the", "all", "talking", "speaking", "response", "reply", "answer", "it",
}
_NAMES = {
    "jarvis", "friday", "jarviss", "jarvisse", "jarves", "jarviz", "jarvus", "jervis", "jarvice",
}
_NEGATIONS = {"dont", "not", "never", "no"}
_MAX_TOKENS = 5

_STOP = {
    "stop", "halt", "enough", "quiet", "silence", "stop speaking", "stop talking", "stop reading",
    "shut up", "be quiet", "be silent", "cancel", "cancel response", "cancel reply",
}
_MUTE = {"mute", "mute voice", "mute yourself", "mute audio", "mute sound"}
_UNMUTE = {"unmute", "unmute voice", "unmute yourself", "unmute audio", "unmute sound"}
_STRONG = {"shut up", "be quiet", "be silent", "stop speaking", "stop talking", "cancel response", "cancel reply"}
_KEEP_AFTER = {"speaking": "stop", "talking": "stop", "response": "cancel", "reply": "cancel"}
_SWITCH = re.compile(
    r"(?:(?:hey|ok|okay|please|now|jarvis|friday|can you|could you|will you|would you) )*"
    r"(?:switch(?: me)?(?: over| back)? to|change(?: back)? to|go back to|activate|"
    r"(?:let me |i want to |can i )?(?:talk|speak) (?:to|with)) (jarvis|friday)(?: please| now| mode| instead)*"
)
_SUMMON = re.compile(r"(?:hey|wake up) (jarvis|friday)|(jarvis|friday) (?:are you there|you there|wake up|come online)")


def _tokens(text: str) -> List[str]:
    cleaned = str(text or "").lower().replace("'", "").replace("\u2019", "")
    return re.findall(r"[a-z0-9]+", cleaned)


def _phrase(text: str) -> Optional[str]:
    tokens = _tokens(text)
    if not tokens or len(tokens) > _MAX_TOKENS or _NEGATIONS.intersection(tokens):
        return None
    core = [t for t in tokens if t not in _NAMES]
    kept = [
        t for i, t in enumerate(core)
        if t not in _FILLER or (i > 0 and _KEEP_AFTER.get(t) == core[i - 1])
    ]
    return " ".join(kept)


def parse_command(transcript: str) -> Optional[str]:
    """Return "stop", "mute", "unmute" or None."""
    phrase = _phrase(transcript)
    if phrase in _UNMUTE:
        return "unmute"
    if phrase in _MUTE:
        return "mute"
    return "stop" if phrase in _STOP else None


def _spoken(text: str) -> str:
    return " ".join("jarvis" if t in _NAMES and t != "friday" else t for t in _tokens(text))


def parse_switch(transcript: str) -> Optional[str]:
    """Return "jarvis" or "friday" when the whole utterance asks for that assistant, else None."""
    said = _spoken(transcript)
    match = _SWITCH.fullmatch(said) or _SUMMON.fullmatch(said)
    return next(g for g in match.groups() if g) if match else None


def settle_seconds(transcript: str) -> float:
    """Quiet time needed before acting: single words may be the start of a longer sentence."""
    if _SUMMON.fullmatch(_spoken(transcript)):
        return 0.9  # "Hey Friday ... open Notepad" is one request, not a bare call
    return 0.2 if _phrase(transcript) in _STRONG else 0.35
