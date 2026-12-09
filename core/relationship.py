"""How the user relates to each assistant, and what each one may bring up about the other.

Jarvis and Friday share one private memory file. Every remembered turn is tagged with the assistant it
was said to, so either of them can see (and ask about) what the user told the other one. This module:

- spots affectionate / flirty messages in plain text (no extra API call),
- keeps a small per-assistant "bond" tally in memory.json,
- remembers whether the *other* assistant has already asked about it, so nobody nags.
"""
from __future__ import annotations

import re
from typing import Optional

KINDS = ("flirty", "affectionate")

_FLIRTY = [
    r"\byou(?:'re| are| look| looks)\s+(?:so\s+|really\s+|very\s+|too\s+)?(?:beautiful|gorgeous|hot|sexy|cute|pretty|stunning|handsome|attractive|adorable)\b",
    r"\b(?:kiss|kisses|date|flirt|flirting|cuddle|cuddles|snuggle|make out)\b(?:\s+(?:me|you|with))?",
    r"\bbe my (?:girlfriend|boyfriend|valentine|baby|girl|babe|love)\b",
    r"\b(?:marry me|go out with me|wanna date|want to date|take you out)\b",
    r"\bi (?:have a )?(?:crush|thing) (?:on|for) you\b",
    r"\bi (?:like|fancy|want|need) you\b",
    r"\byou(?:'re| are) (?:my|so) (?:type|crush)\b",
    r"\b(?:wink|winks|blush|blushing|cheeky|naughty|tease|teasing)\b",
    r"\bhow(?:'s| is) my (?:favou?rite|beautiful|pretty|cute) (?:girl|lady|assistant)\b",
    r"\b(?:babe|baby|sweetheart|darling|honey|my love|jaan|jaanu|shona|cutie)\b",
    r"[\U0001F618\U0001F60D\U0001F970\U0001F48B\U0001F609\U0001F60F\U0001F617\U0001F619\U0001F61A]",
]
_AFFECTION = [
    r"\bi (?:really |do |just )?(?:love|adore|miss|need) you\b",
    r"\blove you\b",
    r"\b(?:miss(?:ed)? you|thinking (?:of|about) you|you mean (?:so much|a lot|everything) to me)\b",
    r"\b(?:hug|hugs|cuddle|good ?night my|sweet dreams)\b",
    r"\byou(?:'re| are) (?:the best|my (?:everything|best friend|favou?rite)|amazing to me)\b",
    r"[\u2764\U0001F496\U0001F495\U0001F497\U0001F49E\U0001F917\U0001F495]",
]
_FLIRTY_RE = [re.compile(p, re.IGNORECASE) for p in _FLIRTY]
_AFFECTION_RE = [re.compile(p, re.IGNORECASE) for p in _AFFECTION]

# "kiss"/"date" etc. in a question about the word itself ("what is a date in Python?") is not flirting.
_NEUTRAL_CONTEXT = re.compile(
    r"\b(?:what(?:'s| is| are)|how (?:do|does|to)|explain|define|python|datetime|sql|calendar|format)\b", re.IGNORECASE
)


def detect_affect(text: str) -> Optional[str]:
    """Return "flirty", "affectionate" or None for what the user just said."""
    msg = str(text or "").strip()
    if len(msg) < 3:
        return None
    flirt_hits = sum(1 for p in _FLIRTY_RE if p.search(msg))
    love_hits = sum(1 for p in _AFFECTION_RE if p.search(msg))
    if flirt_hits and _NEUTRAL_CONTEXT.search(msg) and flirt_hits < 2:
        flirt_hits = 0
    if flirt_hits:
        return "flirty"
    if love_hits:
        return "affectionate"
    return None
