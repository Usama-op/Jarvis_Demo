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
from core.identities import UNSUPPORTED_FEATURE_RESPONSE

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


def execute_tool(name: str, parameters: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """Execute an allowlisted approved tool safely."""
    tool = APPROVED_TOOLS.get(str(name or "").strip())
    if tool is None:
        return {
            "ok": False,
            "unsupported": True,
            "result": UNSUPPORTED_FEATURE_RESPONSE,
        }
    try:
        result = tool["handler"](parameters or {})
        return {"ok": True, "result": str(result)}
    except Exception as exc:
        return {"ok": False, "result": f"Tool '{name}' failed: {exc}"}
