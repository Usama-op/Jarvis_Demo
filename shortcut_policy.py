"""One launcher shortcut, ever (ported from the Jarvis desktop app).

Pure decision logic, no filesystem:
- A shortcut that already belongs to this app is used and preserved. It is rewritten in place
  only when it is stale (the folder moved). It is never deleted, renamed or duplicated.
- Only when none exists is ONE shortcut created, on the Desktop.
- Shortcuts of other programs are never touched. Extra ones of ours are only reported.
"""
from __future__ import annotations

import ntpath
from typing import Any, Dict, Iterable, List

NEW_NAME = "Jarvis V12 Demo.lnk"
FALLBACK_NAME = "Jarvis AI Assistant.lnk"
KNOWN_NAMES = ("jarvis v12 demo", "jarvis ai assistant", "jarvis", "j.a.r.v.i.s.", "j.a.r.v.i.s")
_LOCATION_RANK = {"desktop": 0, "startMenu": 1, "other": 2, "startup": 3}


def _path(value: Any) -> str:
    return ntpath.normpath(str(value)).lower() if value else ""


def _args(value: Any) -> str:
    return str(value or "").replace('"', "").strip().lower()


def _name(path: Any) -> str:
    base = ntpath.basename(str(path or "")).lower()
    return base[:-4] if base.endswith(".lnk") else base


def classify(candidate: Dict[str, Any], want: Dict[str, str]) -> str:
    """Return "current", "stale" or "foreign"."""
    same_target = _path(candidate.get("target")) != "" and _path(candidate.get("target")) == _path(want["target"])
    if same_target and _args(candidate.get("args")) == _args(want["args"]):
        return "current"
    if _name(candidate.get("path")) not in KNOWN_NAMES:
        return "foreign"
    ours_args = _args(candidate.get("args")).endswith("app.py")
    if same_target and ours_args:
        return "stale"
    if candidate.get("targetExists") is False and ours_args:
        return "stale"
    return "foreign"


def plan_shortcut(
    candidates: Iterable[Dict[str, Any]],
    want: Dict[str, str],
    desktop_dir: str,
    taken_names: Iterable[str] = (),
) -> Dict[str, Any]:
    """Decide: keep, repair or create. Returns {"action", "path", "duplicates"}."""
    mine: List[Dict[str, Any]] = []
    for c in candidates:
        kind = classify(c, want)
        if kind != "foreign":
            mine.append(dict(c, kind=kind))
    mine.sort(key=lambda m: (_LOCATION_RANK.get(m.get("location"), 9), m["kind"] != "current"))
    if not mine:
        taken = {str(n).lower() for n in taken_names}
        name = next((n for n in (NEW_NAME, FALLBACK_NAME) if n.lower() not in taken), None)
        if name is None:
            return {"action": "none", "path": "", "duplicates": []}
        return {"action": "create", "path": ntpath.join(desktop_dir, name), "duplicates": []}
    return {
        "action": "keep" if mine[0]["kind"] == "current" else "repair",
        "path": mine[0]["path"],
        "duplicates": [m["path"] for m in mine[1:]],
    }
