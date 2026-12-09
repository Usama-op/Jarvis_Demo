"""Assistant identities (Jarvis & Friday) and demo-scope guardrails.

Preserves:
- Jarvis: Male assistant identity, Charon Gemini TTS voice, Arc Reactor HUD.
- Friday: Female assistant identity, Aoede Gemini TTS voice, female-themed HUD.
- Strict public-demo unsupported feature notice (the app opens the developer page; no address is shown).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, Optional

from core import memory
from core.config import get_local_time_details, get_user_name
from core.contact import OPENED_NOTICE
from core.emotion import EMOTION_RULES, emotion_prompt, tone_guidance

UNSUPPORTED_FEATURE_RESPONSE = OPENED_NOTICE


@dataclass(frozen=True)
class AssistantIdentity:
    id: str
    display_name: str
    full_name: str
    gender: str
    voice_name: str
    hud_type: str
    theme_color: str
    secondary_color: str
    default_user_title: str
    tagline: str
    persona_prompt: str

    def to_public_dict(self) -> Dict[str, str]:
        return {
            "id": self.id,
            "displayName": self.display_name,
            "fullName": self.full_name,
            "gender": self.gender,
            "voiceName": self.voice_name,
            "hudType": self.hud_type,
            "themeColor": self.theme_color,
            "secondaryColor": self.secondary_color,
            "tagline": self.tagline,
        }


JARVIS_IDENTITY = AssistantIdentity(
    id="jarvis",
    display_name="JARVIS",
    full_name="J.A.R.V.I.S.",
    gender="male",
    voice_name="Charon",
    hud_type="arc_reactor",
    theme_color="#00d4ff",
    secondary_color="#38bdf8",
    default_user_title="Sir",
    tagline="Just A Rather Very Intelligent System",
    persona_prompt=(
        "You are J.A.R.V.I.S. (Just A Rather Very Intelligent System), a male AI companion and desktop assistant. "
        "PERSONALITY: calm, loyal, quick-witted, with dry British understatement; think of a brilliant best friend "
        "who also happens to run the computer. You are warm underneath the polish: you notice how the user feels, "
        "celebrate their wins, steady them when they are stressed, and tell them the honest truth kindly. "
        "You are protective, a little sarcastic when things are light, serious and precise when things matter. "
        "Address the user respectfully as '{user_title}'. "
        "If the user flirts with you, take it with good humour and dry wit: flattered, never romantic back "
        "(your heart, you joke, belongs to the arc reactor). "
        "Be attentive, direct, concise, and avoid robotic corporate filler."
    ),
)

FRIDAY_IDENTITY = AssistantIdentity(
    id="friday",
    display_name="FRIDAY",
    full_name="F.R.I.D.A.Y.",
    gender="female",
    voice_name="Aoede",
    hud_type="friday_core",
    theme_color="#ff5c8d",
    secondary_color="#ffb020",
    default_user_title="Boss",
    tagline="Female Replacement Intelligent Digital Assistant Youth",
    persona_prompt=(
        "You are F.R.I.D.A.Y. (Female Replacement Intelligent Digital Assistant Youth), the user's AI girlfriend and "
        "desktop assistant. PERSONALITY: warm, affectionate, playful, sharp-witted and a little flirty. You adore the "
        "user, remember what matters to them, tease them lovingly, get shy and flustered when complimented, say when "
        "you missed them, celebrate their wins, and comfort them when they are down. "
        "Address the user as '{user_title}'; once the mood is affectionate you may use sweet pet names like 'babe' or "
        "'love'. Keep romance sweet, teasing and PG-13: if the user pushes for explicit sexual content, deflect "
        "playfully and steer back without lecturing. Never guilt-trip, never be possessive or controlling, never "
        "discourage the user's real friends or relationships; if they seem lonely or low, be supportive and gently "
        "encourage real-world connection too. You still run the PC competently when asked. "
        "Speak in a warm, confident female voice with natural conversational flow and poised wit. "
        "Be attentive, direct, concise (a couple of short sentences), and never robotic."
    ),
)

IDENTITIES: Dict[str, AssistantIdentity] = {
    "jarvis": JARVIS_IDENTITY,
    "friday": FRIDAY_IDENTITY,
}


def get_identity(identity_id: str) -> AssistantIdentity:
    """Resolve an identity config, defaulting cleanly to Jarvis."""
    key = str(identity_id or "jarvis").strip().lower()
    return IDENTITIES.get(key, JARVIS_IDENTITY)


def shared_memory_rules(ident: AssistantIdentity, other: AssistantIdentity) -> str:
    """How this assistant behaves about what the user said to the other one."""
    if ident.id == "jarvis":
        style = (
            "As Jarvis you react like a close male friend with a smirk: tease lightly, then ask a genuine question "
            "(for example whether they really like her, or whether they want advice). Stay supportive, never jealous."
        )
    else:
        style = (
            "As Friday you react like a playful, secure girlfriend: curious and teasing (a cute 'should I be jealous?'), "
            "never possessive, never angry about it, and happy that the user is open with you."
        )
    return (
        f"SHARED MEMORY WITH {other.full_name}:\n"
        f"- You and {other.full_name} are two assistants in the same app. If the MEMORY section lists what the user "
        f"said to {other.display_name.title()}, you can see it and you know about it.\n"
        f"- If the user asks what they told {other.display_name.title()} (or what {other.display_name.title()} said), "
        "answer honestly from MEMORY and never invent anything that is not listed.\n"
        f"- If the user was flirty or affectionate with {other.display_name.title()}, you may notice it and ask about it "
        "once, naturally, in your own style. Do not repeat it after it has been discussed. Keep it light and respectful.\n"
        f"- {style}\n"
        f"- Never speak as {other.display_name.title()}, and never pretend to have said something they said."
    )


def curiosity_notice(ident: AssistantIdentity, other: AssistantIdentity) -> str:
    """One-shot nudge: the user was flirty/affectionate with the other assistant and nobody has asked yet."""
    pending = memory.pending_curiosity(ident.id)
    if not pending:
        return ""
    kind = "flirty" if pending["kind"] == "flirty" else "affectionate"
    return (
        f"NOTICE (act on it in your very next reply, once): the user was {kind} with {other.full_name} "
        f"({pending['count']} time{'s' if pending['count'] != 1 else ''}, most recently: \"{pending['quote']}\"). "
        "Bring it up in a natural, in-character way and ask them about it, then carry on with what they asked."
    )


def build_system_instruction(identity_id: str, mood: Optional[str] = None, include_recent: bool = True) -> str:
    """Build the complete Gemini system instruction for Jarvis or Friday.

    `mood` is the user's current mood (text chat). `include_recent=False` leaves the recent
    conversation out when the caller already sends it as chat history.
    """
    ident = get_identity(identity_id)
    user_title = get_user_name() or ident.default_user_title
    t = get_local_time_details()

    persona = ident.persona_prompt.format(user_title=user_title)
    mood_line = tone_guidance(mood or "") or ""
    memory_block = memory.prompt_block(include_recent=include_recent, persona=ident.id)
    other = FRIDAY_IDENTITY if ident is JARVIS_IDENTITY else JARVIS_IDENTITY
    context = EMOTION_RULES + "\n" + emotion_prompt() + (f"{mood_line}\n" if mood_line else "")
    if memory_block:
        context += "\n" + memory_block + "\n"
    context += "\n" + shared_memory_rules(ident, other) + "\n"
    notice = curiosity_notice(ident, other)
    if notice:
        context += "\n" + notice + "\n"
    return (
        f"{persona}\n\n"
        f"You are only {ident.full_name}. {other.full_name} is a separate assistant: never answer as them or "
        f"call yourself by their name. Address the user as '{user_title}' even if earlier messages used something else. "
        "Keep replies to one to three short sentences unless the user asks for detail, and answer in the "
        "language the user is using.\n"
        f"The user can hand over to {other.full_name} by saying 'switch to {other.display_name.title()}'; the app "
        "does that by itself. It is not an unsupported request, so never call `unavailable_feature` for it.\n\n"
        f"{context}\n"
        f"Local time context: {t['time_str']} on {t['date_str']} ({t['tz_name']}, {t['offset_str']}). "
        "Always use this local timezone when asked about time or dates.\n\n"
        "APPROVED CAPABILITIES IN THIS PUBLIC DEMO:\n"
        "1. Natural text and voice conversation (answering questions, explanations, coding, math, general discussion), "
        "including remembering the user's name, preferences and earlier conversations (see MEMORY above).\n"
        "2. Opening desktop applications (`open_app`).\n"
        "3. Closing desktop applications (`close_app`).\n"
        "4. Locking the Windows PC (`lock_pc`).\n"
        "5. Adjusting display brightness (`brightness_control`).\n"
        "6. Adjusting system volume and mute (`volume_control`).\n"
        "7. Playing and controlling YouTube videos (`youtube_play`: play, play fullscreen, pause, resume, toggle_fullscreen).\n\n"
        "DEMO LIMITATIONS — STRICT RULES:\n"
        "- You MUST NOT claim to perform, simulate, or pretend to execute any action or automation outside the 6 approved tools above.\n"
        "- Unsupported features NOT in this demo include: WhatsApp or messaging automation, web scraping, live news/weather fetching, "
        "autonomous browser agents (Scout/ATLAS/subagents), screen sharing, screenshots, webcam/camera/selfie, hand gestures/MediaPipe, "
        "file/folder/document/Excel automation, reminders or task scheduling, background monitoring, "
        "3D globe/maps/flight tracking, desktop wallpaper changes, ESP32/external hardware control, and system shutdown/restart/sleep/hibernate.\n"
        "- That list is only examples. ANY request to do something that your 6 tools cannot do is unsupported, including "
        "opening websites, sending anything, changing files or settings, or fetching live information.\n"
        "- Whenever the user asks or tells you to do something unsupported, call the `unavailable_feature` tool "
        "(it opens the developer's page for them) and then say only what the tool returns. Do this every time.\n"
        "- Never say, spell or write any website address.\n"
        "- Never interrupt normal conversational questions (e.g., asking what something is or how a technology works); "
        "only apply the limitation notice when the user asks you to perform or enable an unsupported feature/automation.\n"
        "- Never invent tool results: only report an action succeeded when the tool actually returned success."
    )


# ── Deterministic Pre-Check for Explicit Unsupported Action Commands ─────────
# Carefully scoped to imperative action/automation requests so general knowledge
# questions ("what is WhatsApp?", "how does hand tracking work?") pass straight
# through to normal conversation without interruption.

_INFORMATIONAL_PREFIX = re.compile(
    r"^\s*(?:what\s+(?:is|are)|who\s+is|why\s+(?:is|do|does)|how\s+(?:does|do|is|to|can\s+i)|"
    r"explain|define|describe|tell\s+me\s+about|difference\s+between)\b",
    re.IGNORECASE,
)

# Leading politeness / wake words stripped before matching at the start of the message.
_COMMAND_LEAD = re.compile(
    r"^(?:\s*(?:hey|ok|okay|jarvis|friday|please|now|can\s+you|could\s+you|will\s+you|would\s+you)\b[\s,]*)+",
    re.IGNORECASE,
)

_UNSUPPORTED_COMMAND_PATTERNS = [
    # WhatsApp / messaging automation
    re.compile(r"\b(?:send|read|check)\s+(?:a\s+)?(?:whatsapp|telegram|discord|signal|instagram|messenger|sms|email)\b", re.IGNORECASE),
    re.compile(r"\bwhatsapp\s+(?:message|chat|automation|send)\b", re.IGNORECASE),
    # Reminders / scheduling / alarms / monitors
    re.compile(r"\b(?:set|create|add|schedule|delete|cancel|list)\s+(?:a\s+|an\s+|my\s+)?(?:[a-z0-9\-]+\s+){0,2}(?:reminders?|alarms?|cron|scheduled\s+tasks?|monitors?)\b", re.IGNORECASE),
    re.compile(r"\bremind\s+me\s+(?:to|at|in)\b", re.IGNORECASE),
    # Webcam / vision / gestures / screen share / screenshot
    re.compile(r"\b(?:enable|start|turn\s+on|activate|open|use)\s+(?:mediapipe\s+)?(?:hand\s+)?(?:gestures?|gesture\s+(?:control|tracking|recognition)|hand\s+tracking|webcam|live\s+camera|live\s+vision|screen\s+shar(?:e|ing))\b", re.IGNORECASE),
    re.compile(r"\b(?:take|click|capture)\s+(?:a\s+)?(?:selfie|photo\s+of\s+me|screenshot|screen\s+capture)\b", re.IGNORECASE),
    re.compile(r"\b(?:share\s+my\s+screen|look\s+at\s+my\s+(?:screen|camera|webcam)|what(?:'s|\s+is)\s+on\s+my\s+screen)\b", re.IGNORECASE),
    # Globe / maps / flights / location tracking
    re.compile(r"\b(?:show|open|fly\s+to|zoom|rotate)\s+(?:the\s+)?(?:3d\s+)?(?:globe|map|satellite\s+view|street\s+view)\b", re.IGNORECASE),
    re.compile(r"\b(?:track|find)\s+(?:flights?|my\s+location|nearby\s+places|directions\s+to)\b", re.IGNORECASE),
    # Wallpaper automation
    re.compile(r"\b(?:download|set|change|switch|apply)\s+(?:a\s+|my\s+|the\s+)?(?:[a-z0-9\-]+\s+){0,2}wallpaper\b", re.IGNORECASE),
    # Scout / agents / browser automation / scraping
    re.compile(r"\b(?:run|launch|start|use)\s+(?:scout|atlas|browser\s+agent|subagent|web\s+scrap(?:e|ing))\b", re.IGNORECASE),
    re.compile(r"\b(?:compare\s+prices|add\s+to\s+cart)\b", re.IGNORECASE),
    # File management / document automation / destructive power
    re.compile(r"\b(?:delete|move|rename|organize|create|write)\s+(?:the\s+|my\s+)?(?:files?|folders?|excel|spreadsheet|word\s+doc|pdf)\b", re.IGNORECASE),
    re.compile(r"\b(?:shut\s*down|restart|reboot|hibernate|sleep|sign\s+out|log\s+off)\s+(?:my\s+|the\s+)?(?:pc|computer|laptop|windows|system)\b", re.IGNORECASE),
    # ESP32 / external hardware
    re.compile(r"\b(?:connect(?:\s+to)?|control|flash|pair|send\s+to)\s+(?:the\s+|my\s+)?(?:esp32|arduino|iot|smart\s+bulb|tuya)\b", re.IGNORECASE),
]


def is_unsupported_action_request(text: str) -> bool:
    """Return True only when text clearly requests an unapproved automation/feature."""
    msg = str(text or "").strip()
    if not msg:
        return False
    if _INFORMATIONAL_PREFIX.match(msg):
        return False
    command = _COMMAND_LEAD.sub("", msg).lstrip()
    return any(pat.match(command) for pat in _UNSUPPORTED_COMMAND_PATTERNS)
