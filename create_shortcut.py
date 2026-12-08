"""Create "Jarvis V12 Demo" shortcuts (Desktop and Start Menu) on Windows.

Run once:  python create_shortcut.py

The shortcut starts Jarvis with `pythonw.exe`, so no console window appears, and uses a
generated arc-reactor icon. Jarvis quits by itself when its window is closed.
If you move the folder, run this script again.
"""
from __future__ import annotations

import os
import struct
import subprocess
import sys
import zlib
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parent
SHORTCUT_NAME = "Jarvis V12 Demo"

# Paths travel in environment variables, so no quoting or injection problems.
_SCRIPT = (
    "$ErrorActionPreference='Stop';"
    "$shell=New-Object -ComObject WScript.Shell;"
    "$folders=@([Environment]::GetFolderPath('Desktop'),[Environment]::GetFolderPath('Programs'));"
    "foreach($f in $folders){"
    "if(-not $f -or -not (Test-Path $f)){continue};"
    "$lnk=$shell.CreateShortcut((Join-Path $f ($env:JARVIS_NAME + '.lnk')));"
    "$lnk.TargetPath=$env:JARVIS_TARGET;"
    "$lnk.Arguments=$env:JARVIS_ARGS;"
    "$lnk.WorkingDirectory=$env:JARVIS_DIR;"
    "$lnk.WindowStyle=1;"
    "$lnk.Description='Jarvis V12 Demo - voice and text AI assistant';"
    "if($env:JARVIS_ICON -and (Test-Path $env:JARVIS_ICON)){$lnk.IconLocation=$env:JARVIS_ICON + ',0'};"
    "$lnk.Save()}"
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


def main() -> int:
    if sys.platform != "win32":
        print("Desktop shortcuts are only created on Windows.")
        return 1
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    icon = ensure_icon()
    env = dict(
        os.environ,
        JARVIS_NAME=SHORTCUT_NAME,
        JARVIS_TARGET=str(_launcher_python()),
        JARVIS_ARGS=f'"{ROOT / "app.py"}"',
        JARVIS_DIR=str(ROOT),
        JARVIS_ICON=str(icon) if icon else "",
    )
    result = subprocess.run(["powershell", "-NoProfile", "-Command", _SCRIPT], env=env)
    if result.returncode != 0:
        print("Could not create the shortcut.")
        return 1
    print(f"Shortcut '{SHORTCUT_NAME}' created on your Desktop and in the Start Menu.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
