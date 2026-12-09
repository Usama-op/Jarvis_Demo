import pytest

from core import contact


@pytest.fixture(autouse=True)
def _no_real_browser(monkeypatch: pytest.MonkeyPatch):
    contact.reset()
    monkeypatch.setattr(contact.webbrowser, "open", lambda url: True)
