"""Local, private memory for Jarvis / Friday: conversation history and facts about the user.

Everything lives in one JSON file in the user config folder (`~/.jarvis_v12_demo/memory.json`).
Nothing is sent anywhere except as context in the normal Gemini request. The user can turn memory
off or erase it at any time (Settings, or by saying "forget everything").

- `turns`: the latest conversation turns from text *and* voice, each tagged with the assistant that
  took part, so Jarvis and Friday never mistake the other's replies for their own.
- `facts`: short statements the user asked to be remembered or volunteered ("my name is ...").
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.config import get_config_dir, get_memory_enabled, get_share_memory
from core.contact import scrub
from core.relationship import detect_affect

MAX_TURNS = 300
MAX_FACTS = 50
MAX_TURN_CHARS = 1500
MAX_FACT_CHARS = 160
_LOCK = threading.RLock()
_CACHE: Dict[str, Any] = {"key": None, "data": None}
_ASSISTANTS = {"jarvis": "J.A.R.V.I.S.", "friday": "F.R.I.D.A.Y."}
_SHORT = {"jarvis": "Jarvis", "friday": "Friday"}


def other_of(persona: str) -> str:
    return "friday" if persona == "jarvis" else "jarvis"


def persona_of(turn: Dict[str, Any]) -> str:
    """Turns saved before they were tagged came from Jarvis, the default assistant."""
    return turn.get("persona") if turn.get("persona") in _ASSISTANTS else "jarvis"


def _path() -> Path:
    return get_config_dir() / "memory.json"


def _empty() -> Dict[str, Any]:
    return {"version": 2, "turns": [], "facts": [], "bonds": {}}


def _load() -> Dict[str, Any]:
    path = _path()
    try:
        st = path.stat()
    except OSError:
        return _empty()
    key = (str(path), st.st_mtime_ns, st.st_size)
    if _CACHE["key"] == key and _CACHE["data"] is not None:
        return _CACHE["data"]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("bad memory file")
        data.setdefault("turns", [])
        data.setdefault("facts", [])
        data.setdefault("bonds", {})
    except Exception:
        data = _empty()
    _CACHE["key"], _CACHE["data"] = key, data
    return data


def _save(data: Dict[str, Any]) -> None:
    path = _path()
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)
    try:
        st = path.stat()
        _CACHE["key"], _CACHE["data"] = (str(path), st.st_mtime_ns, st.st_size), data
    except OSError:
        _CACHE["key"] = None


def enabled() -> bool:
    return get_memory_enabled()


# ── Conversation turns ───────────────────────────────────────────────────────

def add_turn(role: str, text: str, mood: Optional[str] = None, persona: str = "jarvis", affect: Optional[str] = None) -> None:
    """Remember one conversation turn (`role` is "user" or "model").

    A user turn that is flirty or affectionate is tagged (`affect`) and counted in the bond with the
    assistant it was said to, so the other assistant can notice it later.
    """
    clean = re.sub(r"\s+", " ", str(text or "")).strip()[:MAX_TURN_CHARS]
    if role not in ("user", "model") or not clean or not enabled():
        return
    with _LOCK:
        data = _load()
        now = int(time.time())
        turn: Dict[str, Any] = {"role": role, "text": clean, "ts": now, "persona": persona}
        if mood and role == "user":
            turn["mood"] = mood
        if role == "user":
            kind = affect if affect in ("flirty", "affectionate") else detect_affect(clean)
            if kind:
                turn["affect"] = kind
                bond = data.setdefault("bonds", {}).setdefault(persona, {})
                bond[kind] = int(bond.get(kind, 0)) + 1
                bond["last_ts"] = now
                bond["last_kind"] = kind
        data["turns"] = (list(data["turns"]) + [turn])[-MAX_TURNS:]
        _save(data)


def bond(persona: str) -> Dict[str, Any]:
    """Tally of flirty / affectionate things the user said to `persona`."""
    if not enabled():
        return {}
    with _LOCK:
        return dict(_load().get("bonds", {}).get(persona, {}))


def pending_curiosity(persona: str) -> Optional[Dict[str, Any]]:
    """Has the user been flirty/affectionate with the OTHER assistant since `persona` last asked about it?

    Returns {"other", "kind", "count", "ts", "quote"} or None (also None when sharing is off).
    """
    if not enabled() or not get_share_memory():
        return None
    other = other_of(persona)
    with _LOCK:
        data = _load()
        asked_at = int(data.get("bonds", {}).get(persona, {}).get("asked_ts", 0))
        hits = [
            t for t in data["turns"]
            if t.get("role") == "user" and persona_of(t) == other and t.get("affect") and int(t.get("ts", 0)) > asked_at
        ]
        if not hits:
            return None
        last = hits[-1]
        kinds = {t["affect"] for t in hits}
        return {
            "other": other,
            "kind": "flirty" if "flirty" in kinds else "affectionate",
            "count": len(hits),
            "ts": int(last["ts"]),
            "quote": scrub(last["text"])[:140],
        }


def mark_curiosity_done(persona: str) -> None:
    """`persona` has now asked about it; do not ask again until something new happens."""
    if not enabled():
        return
    with _LOCK:
        data = _load()
        data.setdefault("bonds", {}).setdefault(persona, {})["asked_ts"] = int(time.time())
        _save(data)


def recent_turns(limit: int = 12) -> List[Dict[str, Any]]:
    if not enabled():
        return []
    with _LOCK:
        return [dict(t, text=scrub(t["text"])) for t in _load()["turns"][-max(0, limit):]]


def last_mood(max_age_s: int = 12 * 3600) -> Optional[str]:
    """Mood of the user's most recent turn, if it was recent and not neutral."""
    for t in reversed(recent_turns(20)):
        if t["role"] == "user" and t.get("mood"):
            fresh = time.time() - int(t.get("ts", 0)) <= max_age_s
            return t["mood"] if fresh and t["mood"] != "neutral" else None
    return None


# ── Facts ────────────────────────────────────────────────────────────────────

def facts() -> List[str]:
    if not enabled():
        return []
    with _LOCK:
        return list(_load()["facts"])


def _clean_fact(text: str) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip(" .,:;!?\"'")
    return s[:MAX_FACT_CHARS]


def add_fact(text: str) -> bool:
    fact = _clean_fact(text)
    if len(fact) < 3 or not enabled():
        return False
    with _LOCK:
        data = _load()
        if any(f.lower() == fact.lower() for f in data["facts"]):
            return False
        data["facts"] = (list(data["facts"]) + [fact])[-MAX_FACTS:]
        _save(data)
        return True


def forget_matching(text: str) -> int:
    needle = _clean_fact(text).lower()
    if len(needle) < 3:
        return 0
    with _LOCK:
        data = _load()
        keep = [f for f in data["facts"] if needle not in f.lower()]
        removed = len(data["facts"]) - len(keep)
        if removed:
            data["facts"] = keep
            _save(data)
        return removed


def clear() -> None:
    """Erase every remembered turn and fact."""
    with _LOCK:
        _save(_empty())


# ── Learning from what the user says ─────────────────────────────────────────

_FORGET_ALL = re.compile(
    r"^\W*(?:(?:hey|ok|okay|please|jarvis|friday)\W+)*(?:forget everything|forget all(?: of)? (?:this|that|it|about me)|"
    r"(?:clear|erase|wipe|delete|reset) (?:your |all |my )?(?:memory|memories)|forget (?:me|our (?:conversations?|chats?)))\b",
    re.IGNORECASE,
)
_FORGET_THAT = re.compile(r"^\W*(?:(?:hey|ok|okay|please|jarvis|friday)\W+)*forget (?:that |about )(.{3,120})$", re.IGNORECASE)
_REMEMBER = re.compile(r"\b(?:remember|note|keep in mind|don't forget|do not forget)(?: that)?\s+(.{3,160})$", re.IGNORECASE)
_NAME = re.compile(r"\bmy name(?:'s| is)\s+([A-Za-z][A-Za-z'\-]{1,29})\b", re.IGNORECASE)
_CALL_ME = re.compile(r"\b(?:call me|address me as)\s+([A-Za-z][A-Za-z'\-]{1,29})\b", re.IGNORECASE)
_NOT_NAMES = {"back", "later", "now", "maybe", "when", "if", "at", "tomorrow", "tonight", "again", "please", "crazy", "lazy"}
_STATEMENTS = [
    (re.compile(r"\bI(?: really)? (like|love|enjoy|prefer|hate|dislike)\s+([^.!?\n]{3,80})", re.IGNORECASE), "The user {0}s {1}"),
    (re.compile(r"\bI live in\s+([^.!?\n]{2,60})", re.IGNORECASE), "The user lives in {0}"),
    (re.compile(r"\bI(?:'m| am) from\s+([^.!?\n]{2,60})", re.IGNORECASE), "The user is from {0}"),
    (re.compile(r"\bI work (as|at|for)\s+([^.!?\n]{2,60})", re.IGNORECASE), "The user works {0} {1}"),
    (re.compile(r"\bmy birthday is\s+([^.!?\n]{3,40})", re.IGNORECASE), "The user's birthday is {0}"),
]


def learn_from_user_text(text: str) -> Dict[str, Any]:
    """Apply memory commands and pick up simple facts. Returns {"action", "facts", "address"}.

    action is one of: None, "cleared", "forgot", "remembered".
    """
    msg = str(text or "").strip()
    out: Dict[str, Any] = {"action": None, "facts": [], "address": None}
    if not msg or not enabled():
        return out
    if _FORGET_ALL.match(msg):
        clear()
        out["action"] = "cleared"
        return out
    m = _FORGET_THAT.match(msg)
    if m:
        if forget_matching(m.group(1)):
            out["action"] = "forgot"
        return out

    learned: List[str] = []
    m = _REMEMBER.search(msg)
    if m and add_fact(f"User noted: {_clean_fact(m.group(1))}"):
        learned.append(f"User noted: {_clean_fact(m.group(1))}")
    m = _NAME.search(msg)
    if m and m.group(1).lower() not in _NOT_NAMES and add_fact(f"The user's name is {m.group(1)}"):
        learned.append(f"The user's name is {m.group(1)}")
    m = _CALL_ME.search(msg)
    if m and m.group(1).lower() not in _NOT_NAMES:
        out["address"] = m.group(1)
        if add_fact(f"The user likes to be called {m.group(1)}"):
            learned.append(f"The user likes to be called {m.group(1)}")
    for pattern, template in _STATEMENTS:
        m = pattern.search(msg)
        if not m:
            continue
        groups = [g.strip() for g in m.groups()]
        if groups and groups[0].lower() in ("like", "love", "enjoy", "prefer", "hate", "dislike"):
            groups[0] = groups[0].lower()
        fact = template.format(*groups)
        if add_fact(fact):
            learned.append(_clean_fact(fact))
    if learned:
        out["action"] = "remembered"
        out["facts"] = learned
    return out


# ── Prompt context ───────────────────────────────────────────────────────────

def _ago(ts: int) -> str:
    secs = max(0, int(time.time()) - int(ts or 0))
    if secs < 90:
        return "just now"
    if secs < 5400:
        return f"{round(secs / 60)} minutes ago"
    if secs < 129600:
        return f"{round(secs / 3600)} hours ago"
    return f"{round(secs / 86400)} days ago"


def _line(t: Dict[str, Any], persona: str) -> str:
    if t["role"] == "user":
        who = "User"
    else:
        who = "You" if persona_of(t) == persona else _ASSISTANTS[persona_of(t)]
    return f"{who}: {t['text'][:280]}"


def other_conversation_block(persona: str, limit: int = 10) -> str:
    """What the user said to (and heard from) the OTHER assistant, for `persona` to see.

    Empty when memory or sharing is off, or when they have not talked to the other assistant yet.
    """
    if not enabled() or not get_share_memory():
        return ""
    other = other_of(persona)
    turns = [t for t in recent_turns(120) if persona_of(t) == other][-max(0, limit):]
    if not turns:
        return ""
    lines = [
        f"What the user has been saying to {_ASSISTANTS[other]} (you share memory with {_SHORT[other]}, so you can see "
        f"this; last message {_ago(turns[-1]['ts'])}):"
    ]
    for t in turns:
        tag = f" [{t['affect']}]" if t.get("affect") else ""
        who = "User" if t["role"] == "user" else _ASSISTANTS[other]
        lines.append(f"{who}{tag}: {t['text'][:240]}")
    b = bond(other)
    if b.get("flirty") or b.get("affectionate"):
        lines.append(
            f"(Tally with {_SHORT[other]}: {int(b.get('flirty', 0))} flirty and {int(b.get('affectionate', 0))} "
            f"affectionate messages; the latest was {_ago(int(b.get('last_ts', 0)))}.)"
        )
    return "\n".join(lines)


def prompt_block(
    include_recent: bool = True, recent_turns_limit: int = 10, max_chars: int = 3200, persona: str = "jarvis"
) -> str:
    """Memory text for the system instruction (empty when memory is off or empty).

    `include_recent=False` is for callers that send this assistant's own turns as chat history:
    only what was said with the other assistant is listed then.
    """
    if not enabled():
        return ""
    lines: List[str] = []
    known = facts()
    if known:
        lines.append("Known about the user:")
        lines.extend(f"- {f}" for f in known[-MAX_FACTS:])
    if include_recent:
        own = [t for t in recent_turns(120) if persona_of(t) == persona][-recent_turns_limit:]
        if own:
            lines.append(f"Your own recent conversation with the user (oldest first; last message {_ago(own[-1]['ts'])}):")
            lines.extend(_line(t, persona) for t in own)
        mood = last_mood()
        if mood:
            lines.append(f"The user last seemed {mood}.")
    other_block = other_conversation_block(persona, limit=8)
    if other_block:
        lines.append(other_block)
    elif not get_share_memory():
        lines.append(f"You cannot see what the user says to {_ASSISTANTS[other_of(persona)]} (sharing is switched off).")
    if not lines:
        return ""
    body = "\n".join(lines)
    if len(body) > max_chars:
        body = body[-max_chars:]
        body = body[body.find("\n") + 1:]  # never start mid-line
    return (
        "MEMORY (private, stored only on this PC). Use it naturally to stay consistent and personal; "
        "do not recite it unless asked. When the user asks you to remember or forget something, confirm briefly: "
        "the system stores or erases it automatically.\n" + body
    )


def public_snapshot(turn_limit: int = 20) -> Dict[str, Any]:
    """Safe view for the interface."""
    return {
        "enabled": enabled(),
        "shared": get_share_memory(),
        "facts": facts(),
        "turns": [
            {"role": t["role"], "text": t["text"], "ts": t["ts"], "persona": persona_of(t), "affect": t.get("affect")}
            for t in recent_turns(turn_limit)
        ],
    }
