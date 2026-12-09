"""Lightweight emotion sensing and tone guidance (no extra API calls, no ML dependencies).

`detect_mood` reads the user's words (and punctuation / capitalisation) and returns one of MOODS.
`tone_guidance` tells the assistant how to answer so it sounds attentive rather than scripted.
Live voice additionally hears the user's tone directly through Gemini; this module covers text,
transcripts, and the mood chip shown in the interface.
"""
from __future__ import annotations

import re
import time
from typing import Dict, List, Optional, Pattern

MOODS = ("happy", "excited", "sad", "stressed", "angry", "tired", "neutral")

_NEGATORS = {"not", "no", "never", "dont", "don't", "isn't", "isnt", "aint", "ain't", "wasn't", "wasnt", "hardly"}

_LEXICON: Dict[str, List[str]] = {
    "happy": [
        "happy", "glad", "great", "good", "awesome", "wonderful", "thanks", "thank", "love", "loved", "nice",
        "perfect", "amazing", "fantastic", "pleased", "grateful", "enjoy", "enjoyed", "fun", "cheers", "yay",
    ],
    "excited": [
        "excited", "thrilled", "cant wait", "can't wait", "stoked", "pumped", "hyped", "incredible", "wow", "omg",
    ],
    "sad": [
        "sad", "unhappy", "depressed", "down", "lonely", "miss", "cry", "crying", "heartbroken", "hopeless",
        "grief", "grieving", "upset", "hurt", "disappointed", "worthless", "empty",
    ],
    "stressed": [
        "stressed", "stress", "overwhelmed", "anxious", "anxiety", "worried", "worry", "nervous", "panic",
        "deadline", "pressure", "scared", "afraid", "too much", "cant cope", "can't cope", "burnt out", "burned out",
    ],
    "angry": [
        "angry", "furious", "hate", "annoyed", "annoying", "mad", "pissed", "irritated", "frustrated",
        "frustrating", "useless", "stupid", "terrible", "awful", "sick of", "fed up",
    ],
    "tired": [
        "tired", "exhausted", "sleepy", "drained", "worn out", "no sleep", "sleepless", "fatigued", "yawn", "bored",
    ],
}

_PATTERNS: Dict[str, List[Pattern[str]]] = {
    mood: [re.compile(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])") for w in words] for mood, words in _LEXICON.items()
}
_EMOJI = {
    "happy": "😀😁😊🙂😄❤️👍🙏",
    "excited": "🎉🤩🥳🔥",
    "sad": "😢😭😞☹️💔",
    "stressed": "😰😨😬😟",
    "angry": "😠😡🤬",
    "tired": "😴🥱",
}

_TONE: Dict[str, str] = {
    "happy": "The user sounds happy. Match their warmth with a light, upbeat tone.",
    "excited": "The user sounds excited. Share the energy, keep it lively and enthusiastic.",
    "sad": "The user sounds sad. Be gentle, kind and unhurried; acknowledge the feeling first, don't rush to fix it.",
    "stressed": "The user sounds stressed or anxious. Be calm and steady, keep answers short and clear, and offer one small next step.",
    "angry": "The user sounds frustrated or angry. Stay calm and respectful, acknowledge the frustration briefly, don't argue, and fix the problem.",
    "tired": "The user sounds tired. Keep it brief, soft and easy to follow.",
    "neutral": "",
}

EMOTION_RULES = (
    "EMOTIONAL INTELLIGENCE:\n"
    "- Notice how the user feels from their words (and, in voice, from their tone) and answer like an attentive companion: "
    "warm, natural, with brief acknowledgement of feelings when they are clear. Never lecture and never over-dramatise.\n"
    "- Let your own delivery carry feeling: a little pleasure at good news, calm concern at bad news, dry humour when things are light. "
    "Keep it subtle and in character.\n"
    "- You are an AI assistant. Express care and personality, but never claim to be human or to have a body.\n"
    "- If the user seems to be in real distress or mentions harming themselves, respond with care, take it seriously, "
    "and encourage them to reach out to someone they trust or a local emergency or crisis line.\n"
)


def detect_mood(text: str) -> str:
    """Return the dominant mood of `text`, or "neutral" when nothing stands out."""
    raw = str(text or "")
    t = raw.lower()
    if not t.strip():
        return "neutral"
    words = re.findall(r"[a-z']+", t)
    scores: Dict[str, float] = {m: 0.0 for m in _PATTERNS}
    for mood, patterns in _PATTERNS.items():
        for pat in patterns:
            for m in pat.finditer(t):
                before = re.findall(r"[a-z']+", t[max(0, m.start() - 24):m.start()])[-2:]
                negated = any(w in _NEGATORS for w in before)
                if negated:
                    if mood == "happy":
                        scores["sad"] += 1.0  # "not good" leans sad
                    continue
                scores[mood] += 1.0
    for mood, marks in _EMOJI.items():
        scores[mood] += sum(raw.count(ch) for ch in marks if ch not in "\ufe0f") * 1.0
    if raw.count("!") >= 2:
        scores["excited"] += 0.5
        scores["angry"] += 0.5 if scores["angry"] else 0.0
    letters = [c for c in raw if c.isalpha()]
    if len(letters) >= 8 and sum(c.isupper() for c in letters) / len(letters) > 0.7:
        scores["angry"] += 1.0
    if not words:
        return "neutral"
    best = max(scores, key=lambda k: scores[k])
    return best if scores[best] >= 1.0 else "neutral"


def tone_guidance(mood: str) -> str:
    return _TONE.get(mood or "neutral", "")


# ── Assistant emotion engine (ported from Leorian) ──────────────────────────
# Two sources: the model states its feeling with the `set_emotion` tool (most accurate), and the
# words of its reply are scored as a fallback. An expression is held for a moment so one flat
# sentence does not erase it.

EMOTIONS = (
    "idle", "happy", "excited", "curious", "thinking", "proud",
    "sad", "confused", "surprised", "embarrassed", "playful",
    # added in the demo v1 update
    "laughing", "serious", "crying", "angry", "loving", "flirty",
    "scared", "sleepy", "smug", "worried", "grateful", "bored", "determined",
)

# How each expression should SOUND. Live voice models can really laugh, sigh or whisper when told
# to; typed replies pass this to the speech model as a style note.
VOICE_STYLE: Dict[str, str] = {
    "happy": "warmly and cheerfully",
    "excited": "with bright, fast excitement",
    "curious": "with curious, rising interest",
    "thinking": "slowly and thoughtfully",
    "proud": "with warm pride",
    "sad": "softly and sadly, a little slower",
    "confused": "puzzled and hesitant",
    "surprised": "with sudden surprise",
    "embarrassed": "shyly, a little flustered",
    "playful": "playfully, with a teasing smile in the voice",
    "laughing": "laughing as you speak, with a light giggle",
    "serious": "in a calm, firm, serious tone",
    "crying": "tearfully, with a trembling, choked-up voice",
    "angry": "sharply, with controlled anger",
    "loving": "tenderly and affectionately, soft and close",
    "flirty": "in a low, teasing, flirtatious voice",
    "scared": "nervously, quick and shaky",
    "sleepy": "sleepily, slow with a yawn",
    "smug": "with a smug, amused smirk in the voice",
    "worried": "with gentle worry and concern",
    "grateful": "sincerely and gratefully",
    "bored": "flatly, with a bored sigh",
    "determined": "with focused determination",
}
EMOTION_HOLD_SECONDS = 2.5

# Multi-word phrases score far more reliably than single common words. Order breaks ties.
_EMOTION_PHRASES: Dict[str, List[str]] = {
    "playful": ["haha", "hehe", "lol", "teasing", "just kidding", "giggl", "tease you", "wink wink"],
    "happy": ["so happy", "so glad", "delighted", "wonderful", "i love that", "makes me smile", "that's lovely", "so sweet"],
    "excited": ["so excited", "can't wait", "awesome", "amazing", "incredible", "yay", "this is huge", "so cool"],
    "curious": ["i wonder", "curious about", "intriguing", "tell me more", "fascinating", "i'd love to know", "what if"],
    "thinking": ["let me think", "let's see", "hmm,", "hmm ", "processing that", "give me a moment", "considering"],
    "proud": ["proud of you", "you did it", "impressive", "well done", "great job", "nailed it"],
    "sad": ["i'm sorry to hear", "so sorry", "that's sad", "unfortunate", "heartbreaking", "that's rough", "my condolences"],
    "surprised": ["oh my", "no way", "can't believe", "whoa", "wait, really", "seriously?!", "that's shocking"],
    "embarrassed": ["oops", "my bad", "so embarrassing", "silly me", "blushing", "that's awkward"],
    "confused": ["i'm confused", "not sure i understand", "wait, what", "that's puzzling", "i'm a bit lost", "hmm, that's odd"],
}
_EMOTION_PHRASES.update({
    "laughing": ["haha", "hahaha", "lmao", "that's hilarious", "i'm laughing", "cracking up", "so funny", "*laughs*", "(laughs)", "[laughs]"],
    "serious": ["let's be serious", "seriously though", "this is important", "listen carefully", "be careful", "i mean it", "pay attention"],
    "crying": ["i'm crying", "tears", "*cries*", "(cries)", "[cries]", "*sobs*", "breaks my heart", "i can't stop crying", "sniff"],
    "angry": ["that makes me angry", "i'm furious", "how dare", "that's unacceptable", "i'm so mad", "enough!", "that's not okay"],
    "loving": ["i love you", "love you too", "miss you", "my dear", "sweetheart", "darling", "you mean a lot to me", "i adore", "so precious"],
    "flirty": ["flirt", "cheeky", "you charmer", "handsome", "gorgeous", "stop it, you", "you're making me blush", "naughty", "wink", "you're trouble", "smooth talker"],
    "scared": ["that's scary", "i'm scared", "i'm afraid", "frightening", "yikes", "terrifying", "creepy"],
    "sleepy": ["so sleepy", "yawn", "*yawns*", "getting sleepy", "good night", "time for bed", "sleep well"],
    "smug": ["told you so", "obviously", "of course i did", "naturally", "i knew it", "easy for me"],
    "worried": ["i'm worried", "i'm concerned", "are you okay", "are you alright", "take care of yourself", "that worries me"],
    "grateful": ["thank you so much", "i appreciate", "grateful", "means a lot", "thanks for trusting"],
    "bored": ["so boring", "i'm bored", "*sighs*", "(sighs)", "same old", "meh"],
    "determined": ["let's do this", "i won't give up", "on it", "consider it done", "we've got this", "full speed"],
})
_EMOTION_PATTERNS = {
    name: [re.compile(r"(?<![a-z])" + re.escape(phrase)) for phrase in phrases]
    for name, phrases in _EMOTION_PHRASES.items()
}

SET_EMOTION_TOOL = {
    "name": "set_emotion",
    "description": (
        "Show what you are feeling on the interface. Use it whenever a genuine emotional beat comes up "
        "(good news, something funny, something sad or surprising). It only changes the display."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {"emotion": {"type": "STRING", "enum": list(EMOTIONS)}},
        "required": ["emotion"],
    },
}


def detect_emotion(text: str) -> str:
    """Score the assistant's words; return the strongest emotion or "idle"."""
    lower = str(text or "").lower().replace("\u2019", "'")
    best, best_score = "idle", 0
    for name, patterns in _EMOTION_PATTERNS.items():
        score = sum(1 for pat in patterns if pat.search(lower))
        if score > best_score:
            best, best_score = name, score
    return best


class EmotionState:
    """The assistant's current expression for one conversation."""

    def __init__(self, clock=time.monotonic) -> None:
        self._clock = clock
        self.current = "idle"
        self._changed_at = 0.0
        self._chosen_this_turn = False
        self._text = ""

    def _set(self, emotion: str) -> Optional[str]:
        self._changed_at = self._clock()
        if emotion == self.current:
            return None
        self.current = emotion
        return emotion

    def express(self, emotion: Optional[str]) -> Optional[str]:
        """The model's own choice. Returns the new emotion if it changed."""
        name = str(emotion or "").strip().lower()
        if name not in EMOTIONS:
            return None
        self._chosen_this_turn = True
        return self._set(name)

    def hear_reply(self, chunk: str) -> Optional[str]:
        """Feed reply text as it streams. The model's explicit choice wins for the turn."""
        self._text = (self._text + str(chunk or ""))[-2000:]
        if self._chosen_this_turn:
            return None
        found = detect_emotion(self._text)
        return None if found == "idle" else self._set(found)

    def end_turn(self) -> Optional[str]:
        """Close the turn; fade to idle only if nothing was expressed and the hold has passed."""
        expressed = self._chosen_this_turn or detect_emotion(self._text) != "idle"
        self._text = ""
        self._chosen_this_turn = False
        if not expressed and self._clock() - self._changed_at >= EMOTION_HOLD_SECONDS:
            return self._set("idle")
        return None


def voice_style(emotion: Optional[str]) -> str:
    """How the voice should sound for `emotion` (empty for idle / unknown)."""
    return VOICE_STYLE.get(str(emotion or "").strip().lower(), "")


def emotion_prompt() -> str:
    """Instruction block telling the model to FEEL, SHOW (set_emotion) and SOUND each emotion."""
    names = ", ".join(e for e in EMOTIONS if e != "idle")
    return (
        "EXPRESSING EMOTION (important - you are a character with real expressiveness):\n"
        f"- Call `set_emotion` with the best match from: {names}. Do it whenever your feeling changes, "
        "alongside your spoken or written reply.\n"
        "- In voice, let it really show: laugh out loud when something is funny, sigh when bored or tired, "
        "whisper when being intimate or secretive, sound choked up when sad, firm and slow when serious, "
        "sharp when angry, bright and fast when excited. Use natural sounds (haha, hmm, aww, ahh) sparingly.\n"
        "- In typed replies you may use one brief stage note like *laughs* or *sighs* when it fits.\n"
        "- Match the user's feelings first (comfort when they are sad, celebrate when they win), "
        "then be yourself. Never fake an emotion you have no reason to feel.\n"
    )
