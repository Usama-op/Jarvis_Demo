"""setup.py skips unchanged installs, and `python app.py` moves into the project environment."""
from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("jarvis_setup", ROOT / "setup.py")
setup = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(setup)


def test_packages_install_only_when_requirements_change(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "requirements.txt").write_text("a\n")
    python = setup.venv_python(tmp_path)
    python.parent.mkdir(parents=True)
    python.write_text("")
    calls = []
    monkeypatch.setattr(setup.subprocess, "run", lambda cmd, **kw: calls.append(cmd) or SimpleNamespace(returncode=0))
    installs = lambda: sum("install" in c for c in calls)
    setup.ensure_environment(tmp_path)
    setup.ensure_environment(tmp_path)
    assert installs() == 1
    (tmp_path / "requirements.txt").write_text("b\n")
    setup.ensure_environment(tmp_path)
    assert installs() == 2


def test_app_hands_over_to_the_project_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import app as app_module

    started = []

    def fake_popen(cmd, env):
        started.append((cmd, env))
        return SimpleNamespace(wait=lambda: 7)

    monkeypatch.delenv("JARVIS_IN_VENV", raising=False)
    monkeypatch.setattr(app_module.subprocess, "Popen", fake_popen)
    app_module._use_project_venv(tmp_path)  # no .venv yet: carry on as is
    assert not started
    python = setup.venv_python(tmp_path)
    python.parent.mkdir(parents=True)
    python.write_text("")
    with pytest.raises(SystemExit) as done:
        app_module._use_project_venv(tmp_path)
    assert done.value.code == 7
    cmd, env = started[0]
    assert cmd[0] == str(python) and cmd[1] == str(tmp_path / "app.py") and env["JARVIS_IN_VENV"] == "1"
    monkeypatch.setenv("JARVIS_IN_VENV", "1")  # never loops
    app_module._use_project_venv(tmp_path)
    assert len(started) == 1
