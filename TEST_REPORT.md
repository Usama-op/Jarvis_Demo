# Test Report — Jarvis V12 Public Demo

Date: December 8, 2026. Environment: Linux, Python 3.12.3, real `fastapi`, `uvicorn`, `websockets` and `google-genai` installed. This report covers the current code only.

## Passed

| Check | Result | Scope |
|---|---|---|
| Pytest, full suite | **55 passed** | HTTP routes, `/live` bridge (Gemini mocked), `/api/chat`, `/api/tts`, config and identities, demo-limit classifier, turn tracker, launch/close safety, Windows controls (mocked), YouTube validation, loopback host/origin guard, launcher lifecycle, port fallback, no-console streams, shortcut script (mocked), icon format, banner placement, hygiene and XSS checks. |
| Browser script syntax (`node --check`) | Pass | |
| Page script in jsdom (canvas, audio, WebSocket and network stubbed) | Pass, no errors | Banner is the first element in the window; typed message round trip; tool results shown; links get `rel="noopener noreferrer"`; double-Enter ignored and text kept; identity switch; mute; heartbeat and close beacon sent. |
| Real server, started with `app.py` | Pass | `/` and `/health` serve; foreign Host and Origin rejected (403); window close makes the process exit by itself after the grace period; a reload keeps it running; no deprecation warnings in the log. |
| Generated icon | Pass | Valid 256x256 ICO with an embedded PNG, opened and inspected. |

## Failed

None.

## Not tested

| Check | Reason |
|---|---|
| Visual rendering of the new top banner in Edge or Chrome | No browser available in the test environment; the layout is verified structurally (first element, in normal page flow), not by screenshot |
| Real Gemini calls: `gemini-4-live`, `gemini-4-hydrogen`, `gemini-3.8-flash-tts` | No API key. Model names are the project's configured defaults and are not verified here |
| Gemini following the demo notice for requests the instant check does not catch | No API key |
| Real microphone, speakers and voice quality | No audio hardware |
| Windows: shortcut creation and icon display, `pythonw` launch, open/close apps, lock, volume, brightness, YouTube playback and keys | Not a Windows machine |
| One-paste PowerShell installer | Not a Windows machine |

## Run the full suite on Windows

```powershell
.\.venv\Scripts\python.exe -m pip install pytest httpx
.\.venv\Scripts\python.exe -m pytest tests -v
```
