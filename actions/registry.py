"""Strict allowlisted tool registry for Jarvis V12 Public Demo.

Exposes ONLY the approved capabilities:
- open_app
- close_app
- lock_pc
- volume_control
- brightness_control
- youtube_play

Any unapproved or unknown tool name is rejected cleanly with the demo limitation notice.
"""
from __future__ import annotations

from typing import Any, Dict, List

from actions.close_app import TOOL as CLOSE_APP_TOOL
from actions.open_app import TOOL as OPEN_APP_TOOL
from actions.windows_controls import BRIGHTNESS_TOOL, LOCK_PC_TOOL, VOLUME_TOOL
from actions.youtube import TOOL as YOUTUBE_TOOL
from core.contact import open_for_unavailable_feature
from core.emotion import SET_EMOTION_TOOL

APPROVED_TOOLS: Dict[str, Dict[str, Any]] = {
    t["name"]: t
    for t in (
        OPEN_APP_TOOL,
        CLOSE_APP_TOOL,
        LOCK_PC_TOOL,
        VOLUME_TOOL,
        BRIGHTNESS_TOOL,
        YOUTUBE_TOOL,
    )
}


def get_tool_declarations() -> List[Dict[str, Any]]:
    """Return Gemini function declarations for all approved tools."""
    return [
        {
            "name": t["name"],
            "description": t["description"],
            "parameters": t["parameters"],
        }
        for t in APPROVED_TOOLS.values()
    ]


UNAVAILABLE_TOOL = {
    "name": "unavailable_feature",
    "description": (
        "Call when the user asks you to DO something your other tools cannot do. "
        "It opens the developer's page. Never call it for questions or normal conversation."
    ),
    "parameters": {"type": "OBJECT", "properties": {"feature": {"type": "STRING"}}},
}


def get_model_declarations() -> List[Dict[str, Any]]:
    """Everything offered to Gemini: the approved actions plus the display and notice helpers."""
    return get_tool_declarations() + [UNAVAILABLE_TOOL, SET_EMOTION_TOOL]


def execute_tool(name: str, parameters: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """Execute an allowlisted approved tool safely."""
    tool = APPROVED_TOOLS.get(str(name or "").strip())
    if tool is None:
        return {
            "ok": False,
            "unsupported": True,
            "result": open_for_unavailable_feature(),
        }
    try:
        result = tool["handler"](parameters or {})
        return {"ok": True, "result": str(result)}
    except Exception as exc:
        return {"ok": False, "result": f"Tool '{name}' failed: {exc}"}
