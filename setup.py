"""One-time setup for Jarvis. Then start it with:  python app.py

    python setup.py               create the environment, install packages, add the shortcut
    python setup.py --reinstall   rebuild the environment from scratch

Safe to run again: packages are reinstalled only when requirements.txt changes.
This is an installer script, not a setuptools package file.
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


class SetupError(Exception):
    pass


def venv_python(root: Path) -> Path:
    if sys.platform == "win32":
        return root / ".venv" / "Scripts" / "python.exe"
    return root / ".venv" / "bin" / "python"


def run(cmd: list, root: Path, failure: str) -> None:
    if subprocess.run([str(c) for c in cmd], cwd=root).returncode != 0:
        raise SetupError(failure)


def ensure_environment(root: Path, reinstall: bool = False) -> None:
    """Create the virtual environment and install packages only when something changed."""
    python = venv_python(root)
    venv = root / ".venv"
    healthy = python.is_file() and subprocess.run([str(python), "-c", "import pip"]).returncode == 0
    if reinstall or not healthy:
        print("[1/3] Creating the Python environment ...")
        shutil.rmtree(venv, ignore_errors=True)
        run([sys.executable, "-m", "venv", venv], root, "Could not create the Python environment.")
    stamp = venv / "requirements.sha256"
    wanted = hashlib.sha256((root / "requirements.txt").read_bytes()).hexdigest()
    if stamp.is_file() and stamp.read_text() == wanted:
        print("[2/3] Packages already up to date.")
        return
    print("[2/3] Installing packages (first run takes a few minutes) ...")
    run([python, "-m", "pip", "install", "--disable-pip-version-check", "--prefer-binary",
         "-r", "requirements.txt"], root, "Package installation failed. Check your internet and run setup again.")
    stamp.write_text(wanted)


def finish(root: Path) -> None:
    env_file, example = root / ".env", root / ".env.example"
    if not env_file.exists() and example.is_file():
        shutil.copyfile(example, env_file)
    if sys.platform == "win32":
        print("[3/3] Checking the Desktop shortcut ...")
        if subprocess.run([str(venv_python(root)), str(root / "create_shortcut.py")], cwd=root).returncode != 0:
            print("      Shortcut was not created; Jarvis still works.")
    print("Setup complete. Start Jarvis with:  python app.py")


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="Set up Jarvis.")
    parser.add_argument("--reinstall", action="store_true")
    args = parser.parse_args(argv)
    try:
        if sys.version_info < (3, 10):
            raise SetupError("Python 3.10 or newer is required.")
        ensure_environment(ROOT, args.reinstall)
        finish(ROOT)
        return 0
    except SetupError as exc:
        print(f"\nSetup failed: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
