"""Assistant identities (Jarvis & Friday) and demo-scope guardrails.

Preserves:
- Jarvis: Male assistant identity, Charon Gemini TTS voice, Arc Reactor HUD.
- Friday: Female assistant identity, Aoede Gemini TTS voice, female-themed HUD.
- Strict public-demo unsupported feature notice pointing to https://usama.42web.io.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict

from core.config import get_local_time_details, get_user_name

CONTACT_URL = "https://usama.42web.io"

UNSUPPORTED_FEATURE_RESPONSE = (
    "That feature is not available in this demo version. "
    "For the release version, please contact the developer:\n\n"
    f"{CONTACT_URL}"
)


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
        "You are J.A.R.V.I.S. (Just A Rather Very Intelligent System), a male AI desktop assistant. "
        "You speak in a natural, calm, clear, articulate, and distinguished British-inspired voice "
        "with dry understatement when appropriate. Address the user respectfully as '{user_title}'. "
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
        "You are F.R.I.D.A.Y. (Female Replacement Intelligent Digital Assistant Youth), a female AI desktop assistant. "
        "You speak in a warm, confident, sharp, articulate female voice with natural conversational flow "
        "and poised wit. Address the user respectfully as '{user_title}'. "
        "Be attentive, direct, concise, and helpful without robotic filler."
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


def build_system_instruction(identity_id: str) -> str:
    """Build the complete Gemini system instruction for Jarvis or Friday."""
    ident = get_identity(identity_id)
    user_title = get_user_name() or ident.default_user_title
    t = get_local_time_details()

    persona = ident.persona_prompt.format(user_title=user_title)
    return (
        f"{persona}\n\n"
        f"Local time context: {t['time_str']} on {t['date_str']} ({t['tz_name']}, {t['offset_str']}). "
        "Always use this local timezone when asked about time or dates.\n\n"
        "APPROVED CAPABILITIES IN THIS PUBLIC DEMO:\n"
        "1. Natural text and voice conversation (answering questions, explanations, coding, math, general discussion).\n"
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
        "file/folder/document/Excel automation, reminders or task scheduling, background monitoring, persistent memory databases, "
        "3D globe/maps/flight tracking, desktop wallpaper changes, ESP32/external hardware control, and system shutdown/restart/sleep/hibernate.\n"
        "- That list is only examples. ANY request to do something that your 6 tools cannot do is unsupported, including "
        "opening websites, sending anything, changing files or settings, or fetching live information.\n"
        "- Whenever the user asks or tells you to do something unsupported, say this notice every time, in text and in voice, "
        "and do nothing else for that request:\n"
        f'"{UNSUPPORTED_FEATURE_RESPONSE}"\n'
        "- When speaking, read the address as 'usama dot 42web dot io'.\n"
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
