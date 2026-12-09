# Test Report

Date: December 9, 2026. Environment: Linux, no network.

## Passed

- 112 tests. `fastapi` and `google-genai` were not installed, so temporary stand-ins replaced them.
- `git clone`, `cd`, `python setup.py`, `python app.py --help` from a local copy, with an empty requirements list.
- Extra run of the text and voice pipelines: emotion, spoken "stop", opening the developer page.
- Interface in headless Chromium with a mocked server: emotion shown, no address, no script errors.

## Not run

- The tests against the real `fastapi` and `google-genai` packages. GitHub Actions runs them after you push.
- Real Gemini calls, microphone and audio.
- Real package installation, and cloning from GitHub.
- On Windows: the one-line command, shortcut, hotkeys, window focus and the system controls.
