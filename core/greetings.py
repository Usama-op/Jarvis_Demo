"""Instant, personality-flavoured hello when the user hands over to Jarvis or Friday in typed chat.

No model call is needed: the line is built from local memory, so switching is immediate and works offline.
If the user was flirty or affectionate with the *other* assistant and nobody has asked about it yet,
the new assistant brings it up (once) in their own style.
"""
from __future__ import annotations

from typing import Dict

from core import memory
from core.identities import AssistantIdentity, get_identity


def switch_greeting(target_id: str, title: str) -> Dict[str, str]:
    """Return {"reply", "emotion"} for the assistant that has just been switched in."""
    new = get_identity(target_id)
    other = get_identity("friday" if new.id == "jarvis" else "jarvis")
    base = f"{new.full_name} online. What do you need, {title}?"
    pending = memory.pending_curiosity(new.id)
    if not pending:
        if new.id == "friday":
            return {"reply": f"Hey you. {base}", "emotion": "happy"}
        return {"reply": base, "emotion": "idle"}

    memory.mark_curiosity_done(new.id)
    if new.id == "jarvis":
        reply = (
            f"{base} I couldn't help noticing how warm you were with Friday just now. "
            "Do you actually like her, or was that just banter?"
        )
        return {"reply": reply, "emotion": "smug"}
    if pending["kind"] == "flirty":
        reply = (
            f"Hey you. {base} Jarvis may have mentioned you were being awfully sweet to him. "
            "Should I be jealous?"
        )
        return {"reply": reply, "emotion": "playful"}
    return {
        "reply": f"Hey you. {base} I heard you were being all affectionate with Jarvis. Tell me everything.",
        "emotion": "curious",
    }
