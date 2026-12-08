# Changelog — Jarvis V12 Public Demo

Summary of project cleanup, conversion to Python + HTML, optimization, and security hardening for public GitHub release.

## Conversion to Python + HTML

- Consolidated the entire runtime onto a **single-process Python backend** (`app.py`, `core/`, `actions/`) serving a **single self-contained HTML file** (`web/index.html`) directly on `/`.
- Eliminated all separate Node/bundler manifests, heavy UI frameworks, 3D graphics engines, and standalone stylesheet/script/batch asset files so the repository contains strictly **Python (`.py`) + HTML (`.html`)** code alongside standard GitHub templates and docs.
- Added lightweight Microsoft Edge / Google Chrome `--app` window launching with default browser fallback.

## Removed Scope & Modules

- **Removed unapproved automation systems**: messaging automations, autonomous browser agents, web scraping workflows, file/document/spreadsheet automation, reminders, task scheduling, background monitoring, and wallpaper engines.
- **Removed extra agent subsystems**: autonomous planning, research, browser, and verification orchestrators.
- **Removed vision & hardware integrations**: camera modules, live vision, hand gesture pipelines, screen capture/sharing, and microcontroller/IoT integrations.
- **Removed unrelated visual panels & dependencies**: 3D visualization layers, globe/map/flight displays, auxiliary HUD widgets, local persistent memory databases, and redundant abstraction/multi-OS code paths.

## Retained Features & Hardening

- **Assistant Identities**: Preserved **J.A.R.V.I.S.** (`Charon`, Cyan Arc Reactor Canvas HUD) and **F.R.I.D.A.Y.** (`Aoede`, Rose/Gold Harmonic Canvas HUD) with smooth runtime switching.
- **Gemini Live & Text**: Preserved the `google-genai` REST + 24 kHz PCM Live WebSocket architecture with multi-turn `session.receive()` continuation, `part.thought=True` filtering, `TurnTracker` barge-in cancellation, and proper SDK client cleanup.
- **System Controls Hardening**: Enforced shell-free subprocess execution, UNC/file-path and scheme validation in `open_app`, self-PID protection in `close_app`, thread-safe `pythoncom.CoInitialize()`/`CoUninitialize()` cleanup in `windows_controls`, WMI brightness fallback, and active-window verification before sending YouTube playback shortcuts.
- **Security & Demo Guardrails**: Restricted HTTP/WS traffic to loopback origins (`127.0.0.1`, `localhost`, `[::1]`), scrubbed secrets in logs/errors, ignored template placeholder API keys, and enforced natural demo limitation notices linking to `https://github.com/Usama-op/Usama-web.git`.

## Audit fixes and model update (December 8, 2026)

- **Safety:** `open_app` refuses sign-out/shutdown programs (`logoff`, `shutdown`, ...), scripts and uninstall shortcuts. `close_app` matches known apps precisely, ends processes by PID without touching Jarvis's own launcher, and force-kills only when asked.
- **Bugs:** apps opened by Jarvis can be closed gracefully; typed messages are no longer sent to Gemini twice; the microphone is released when voice ends; page-close error fixed; a model fallback no longer repeats a system action; YouTube keys are sent only when YouTube has focus.
- **Demo limit:** the instant refusal now triggers only on direct commands, not on questions or coding requests.
- **Cleanup:** removed unused `/api/execute`, `/api/tools`, `/api/health` and dead code; `--host` is loopback only; one animation loop; plain `uvicorn` dependency.
- **Models:** `gemini-4-live`, `gemini-4-hydrogen`; spoken typed replies with `gemini-3.8-flash-tts`.
- **Seamless conversation:** voice reconnects and resumes when Google ends a connection; idle hang-up raised from 18 seconds to 5 minutes; end-of-speech pause 450 ms to 600 ms; typed-reply speech is streamed; voice turns show separately and are remembered by typed messages.
- **Windows shortcut:** `create_shortcut.py`; launching twice reopens the window.
- **HUD upgrade:** larger Arc Reactor and Friday core with voice-reactive bars and distinct idle, thinking, listening and speaking looks; static rings are cached.
- **Demo notice:** any unsupported request now points to https://usama.42web.io for the release version (replaces the earlier GitHub link), and the address is read aloud.
- **Watermark:** "DEMO VERSION" across the HUD and a corner label with usama.42web.io.

## Debug, optimisation and launch polish (December 8, 2026, second pass)

- **Watermark:** the diagonal "DEMO VERSION" overlay and the floating corner label are replaced by one official demo bar at the very top of the window: a `DEMO` badge and product name on the left, "Full version - usama.42web.io" on the right. It is part of the page layout, so it never covers the HUD, aligns with the header at every window size, follows the active identity colour, and hides its secondary text on narrow windows.
- **Seamless launch:** the window opens only after the server answers (no more connection error flash); the shortcut starts with `pythonw.exe` (no console window); the app quits by itself when its window closes, and survives a reload (heartbeat + short grace period); a second launch just reopens the window.
- **Windows shortcut:** now created on the Desktop and in the Start Menu, with a generated arc-reactor icon (standard library only, stored in the user config folder, nothing binary in the repository) and an absolute script path.
- **Robustness:** a busy port falls back to the next free one; output is logged to `~/.jarvis_v12_demo/jarvis.log` when there is no console (previously `print` would fail under `pythonw`); the uvicorn WebSocket deprecation warning is gone (`ws="auto"`).
- **Chat fix:** pressing Enter while a reply was pending sent a second request and discarded the typed text; it now waits and keeps the text.
- **Tests:** one test assumed it ran on Windows and failed elsewhere; fixed. Added tests for the launcher lifecycle, heartbeat routes, port fallback, no-console streams, icon format and banner placement (55 total).
