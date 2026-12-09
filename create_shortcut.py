"""Make sure Jarvis has exactly ONE Windows launcher shortcut.

Run once:  python create_shortcut.py

An existing Jarvis shortcut is kept (or repaired if the folder moved); otherwise one is created
on the Desktop. It starts Jarvis with `pythonw.exe`, so no console window appears.
"""
from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
import zlib
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parent

# Paths travel in environment variables, so no quoting or injection problems.
_SCAN = (
    "$ErrorActionPreference='Stop';"
    "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
    "$shell=New-Object -ComObject WScript.Shell;"
    "$known=$env:JARVIS_KNOWN -split '\\|';"
    "$desk=[Environment]::GetFolderPath('Desktop');"
    "$places=@(@('desktop',$desk),@('startMenu',[Environment]::GetFolderPath('Programs')),"
    "@('startup',[Environment]::GetFolderPath('Startup')));"
    "$found=@();"
    "foreach($p in $places){if(-not $p[1] -or -not (Test-Path $p[1])){continue};"
    "foreach($f in Get-ChildItem -LiteralPath $p[1] -Filter '*.lnk' -File){"
    "if($p[0] -ne 'desktop' -and $known -notcontains $f.BaseName.ToLower()){continue};"
    "try{$l=$shell.CreateShortcut($f.FullName);"
    "$found+=@{path=$f.FullName;location=$p[0];target=[string]$l.TargetPath;args=[string]$l.Arguments;"
    "targetExists=[bool]($l.TargetPath -and (Test-Path -LiteralPath $l.TargetPath))}}catch{}}};"
    "$taken=@(Get-ChildItem -LiteralPath $desk -File | ForEach-Object {$_.Name});"
    "@{desktop=$desk;candidates=$found;taken=$taken} | ConvertTo-Json -Depth 4 -Compress"
)
_SAVE = (
    "$ErrorActionPreference='Stop';"
    "$lnk=(New-Object -ComObject WScript.Shell).CreateShortcut($env:JARVIS_LNK);"
    "$lnk.TargetPath=$env:JARVIS_TARGET;"
    "$lnk.Arguments=$env:JARVIS_ARGS;"
    "$lnk.WorkingDirectory=$env:JARVIS_DIR;"
    "$lnk.WindowStyle=1;"
    "$lnk.Description='Jarvis - voice and text AI assistant';"
    "if($env:JARVIS_ICON -and (Test-Path -LiteralPath $env:JARVIS_ICON)){$lnk.IconLocation=$env:JARVIS_ICON + ',0'};"
    "$lnk.Save()"
)


def _png(size: int, pixels: bytearray) -> bytes:
    """Encode raw RGBA bytes as a PNG using only the standard library."""
    rows = b"".join(b"\x00" + bytes(pixels[y * size * 4:(y + 1) * size * 4]) for y in range(size))

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows, 9))
        + chunk(b"IEND", b"")
    )


def _mix(base: tuple, target: tuple, k: float) -> tuple:
    return tuple(int(b + (t - b) * k) for b, t in zip(base, target))


def make_icon_bytes(size: int = 256) -> bytes:
    """Arc-reactor style icon (dark disc, cyan rings, bright core) as a PNG-in-ICO file."""
    px = bytearray(size * size * 4)
    c = (size - 1) / 2.0
    cyan = (0, 212, 255)
    for y in range(size):
        for x in range(size):
            r = (((x - c) ** 2 + (y - c) ** 2) ** 0.5) / (size / 2.0)
            if r > 0.985:
                continue  # transparent corners
            rgb = (4, 9, 18)
            for centre, half, strength in ((0.90, 0.035, 1.0), (0.66, 0.03, 0.8), (0.44, 0.025, 0.6)):
                d = abs(r - centre)
                if d < half:
                    rgb = _mix(rgb, cyan, (1 - d / half) * strength)
            if r < 0.30:
                rgb = _mix(rgb, (210, 248, 255), (1 - r / 0.30) ** 1.4)
            elif r < 0.40:
                rgb = _mix(rgb, cyan, (0.40 - r) / 0.10 * 0.35)
            i = (y * size + x) * 4
            px[i:i + 4] = bytes((*rgb, 255))
    png = _png(size, px)
    dim = 0 if size >= 256 else size  # 0 means 256 in the ICO directory
    header = struct.pack("<HHH", 0, 1, 1)
    entry = struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(png), 22)
    return header + entry + png


def ensure_icon() -> Optional[Path]:
    """Write the icon next to the user config (never inside the repository)."""
    try:
        from core.config import get_config_dir

        path = get_config_dir() / "jarvis.ico"
        if not path.is_file():
            path.write_bytes(make_icon_bytes())
        return path
    except Exception:
        return None


def _launcher_python() -> Path:
    """Prefer the project's virtualenv; use pythonw.exe so no console window opens."""
    for cand in (ROOT / ".venv" / "Scripts" / "pythonw.exe", Path(sys.executable).with_name("pythonw.exe")):
        if cand.is_file():
            return cand
    venv_python = ROOT / ".venv" / "Scripts" / "python.exe"
    return venv_python if venv_python.is_file() else Path(sys.executable)


def _powershell(script: str, env: dict, capture: bool = False):
    return subprocess.run(
        ["powershell", "-NoProfile", "-Command", script],
        env=env, capture_output=capture, text=True, encoding="utf-8", errors="replace",
    )


def main() -> int:
    if sys.platform != "win32":
        print("Desktop shortcuts are only created on Windows.")
        return 1
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from shortcut_policy import KNOWN_NAMES, plan_shortcut

    want = {"target": str(_launcher_python()), "args": f'"{ROOT / "app.py"}"'}
    scan = _powershell(_SCAN, dict(os.environ, JARVIS_KNOWN="|".join(KNOWN_NAMES)), capture=True)
    try:
        if scan.returncode != 0:
            raise ValueError("scan failed")
        found = json.loads(scan.stdout.strip().lstrip("\ufeff"))
        desktop = found["desktop"]
    except (ValueError, KeyError, TypeError, AttributeError):
        print("Could not read the existing shortcuts; nothing was changed.")
        return 1

    plan = plan_shortcut(found.get("candidates") or [], want, desktop, found.get("taken") or [])
    if plan["action"] == "none":
        print("Both shortcut names are taken by other programs; nothing was changed.")
        return 1
    if plan["action"] != "keep":
        icon = ensure_icon()
        env = dict(
            os.environ,
            JARVIS_LNK=plan["path"],
            JARVIS_TARGET=want["target"],
            JARVIS_ARGS=want["args"],
            JARVIS_DIR=str(ROOT),
            JARVIS_ICON=str(icon) if icon else "",
        )
        if _powershell(_SAVE, env).returncode != 0:
            print("Could not save the shortcut.")
            return 1
    verb = {"keep": "already correct", "repair": "updated", "create": "created"}[plan["action"]]
    print(f"Shortcut {verb}: {plan['path']}")
    for extra in plan["duplicates"]:
        print(f"Another Jarvis shortcut exists (left untouched): {extra}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
