# Jarvis V12 — Public Demo

Lightweight **Python + HTML** voice and text AI assistant powered by **Google Gemini** (`google-genai`), featuring dual switchable assistant identities (**J.A.R.V.I.S.** & **F.R.I.D.A.Y.**) and essential Windows / YouTube controls.

> **Full Version & Developer Contact**
> This repository contains the trimmed public demo edition built strictly in **Python + HTML**. For the release version, contact the developer:
> https://usama.42web.io

---

## Included Demo Capabilities

- **Gemini AI Conversation (Text & Voice)**
  - Text conversation via `POST /api/chat` (`gemini-4-hydrogen` with `gemini-3.8-flash` fallback).
  - Full-duplex 24 kHz PCM voice conversation over `WS /live` (`gemini-4-live` with `gemini-3.8-live` fallback).
  - Replies to typed messages are spoken with Gemini TTS (`gemini-3.8-flash-tts`, fallback `gemini-3.8-flash-lite-tts`). This is one extra API call per reply; **VOICE: MUTED** turns it off.
  - Barge-in interruption, turn-sequence tracking, and secret-redacted error handling.
- **Two Switchable Assistant Identities**
  - **J.A.R.V.I.S.** — Male assistant identity, Gemini `Charon` voice, Cyan Arc Reactor 2D Canvas HUD.
  - **F.R.I.D.A.Y.** — Female assistant identity, Gemini `Aoede` voice, Rose/Gold Harmonic Core 2D Canvas HUD.
- **Approved Windows Controls**
  - `open_app`: Open installed Windows desktop applications safely (PATH, App Paths registry, Start Menu `.lnk`, allowlisted OS URI schemes; no `shell=True`).
  - `close_app`: Two-stage close (`WM_CLOSE` then verified `taskkill`) with self-process protection.
  - `lock_pc`: Lock Windows workstation immediately via `LockWorkStation()`.
  - `volume_control`: Get, set (0–100%), step up/down, mute, and unmute master speaker volume.
  - `brightness_control`: Get, set (0–100%), step up/down display brightness via `screen-brightness-control` or built-in Windows WMI fallback.
- **YouTube Playback**
  - `youtube_play`: Resolve and play matching YouTube videos or validated `youtube.com` / `youtu.be` URLs, plus active-window `pause`, `resume`, and `toggle_fullscreen` controls.
- **Demo Scope Guardrails**
  - Requests for unsupported automation respond naturally with the demo notice and developer repository link without interrupting normal conversation.

---

## Architecture

| Layer | Technology |
|---|---|
| Backend Server & WebSocket | Python 3.10+, FastAPI, Uvicorn, WebSockets (`127.0.0.1` loopback-only) |
| Gemini Integration | Official `google-genai` SDK (Text + Live WebSocket sessions) |
| User Interface | Single self-contained `web/index.html` (HTML5 + embedded styling + minimal Canvas/Audio/WebSocket script, zero frameworks or build step) |
| Window Mode | Microsoft Edge / Google Chrome `--app` window with default browser fallback |

---

## Project Structure

```text
Jarvis_V12_Demo/
├── app.py                     # FastAPI entrypoint, loopback guard, Edge/Chrome --app launcher, quits with the window
├── create_shortcut.py         # Windows Desktop + Start Menu shortcut (no console window, generated icon)
├── requirements.txt           # Minimal runtime Python dependencies
├── .env.example               # Environment variables template
├── .gitignore                 # Excludes .env, caches, logs, and local config
├── README.md
├── CHANGELOG.md
├── TEST_REPORT.md
├── core/
│   ├── __init__.py
│   ├── app_identity.py        # Windows process & window identity resolution
│   ├── config.py              # Env & user-local (~/.jarvis_v12_demo/config.json) config
│   ├── gemini_errors.py       # Error classification & API key redaction
│   ├── gemini_live.py         # WS /live full-duplex Gemini Live WebSocket bridge
│   ├── gemini_text.py         # Text chat pipeline with bounded approved tool loop
│   ├── gemini_tts.py          # Gemini TTS for typed replies (Charon / Aoede)
│   ├── identities.py          # Jarvis (Charon) & Friday (Aoede) + demo limitation rules
│   └── turn_tracker.py        # Interruption & response turn-sequence tracker
├── actions/
│   ├── __init__.py
│   ├── registry.py            # Strict 6-tool allowlist & unsupported tool rejection
│   ├── open_app.py            # Safe Windows app launcher
│   ├── close_app.py           # Graceful/verified Windows app closer
│   ├── windows_controls.py    # lock_pc, volume_control, brightness_control
│   └── youtube.py             # YouTube playback & active-window controls
├── web/
│   └── index.html             # Single-file HTML5 HUD (Arc Reactor + Friday HUD + voice/text UI)
└── tests/
    ├── __init__.py
    ├── test_demo_backend.py         # Unit & integration tests (HTTP, WS, tools, safety)
    └── test_cleanup_and_frontend.py # Python-and-HTML-only, hygiene, AST, DOM wiring & XSS checks
```

---

## Install and Run (Windows, one paste)

Open **PowerShell**, paste the whole block and press **Enter**. It installs Python and Git if they are missing (through `winget`), downloads the project, installs the packages and starts the app. Paste it again later to update and relaunch.

```powershell
& {
  $ErrorActionPreference = "Stop"
  function Refresh-Path { $env:Path = [Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [Environment]::GetEnvironmentVariable("Path","User") }
  function Test-Py { try { python -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)" 2>$null; return $LASTEXITCODE -eq 0 } catch { return $false } }
  if (-not (Get-Command git -ErrorAction SilentlyContinue)) { winget install -e --id Git.Git --accept-source-agreements --accept-package-agreements; Refresh-Path }
  if (-not (Test-Py)) { winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements; Refresh-Path }
  if (-not (Test-Py)) { throw "Python 3.10+ not found. Close PowerShell, open it again and paste this block once more." }
  $repo = Join-Path $HOME "Usama-web"
  if (Test-Path (Join-Path $repo ".git")) { git -C $repo pull --ff-only } else { git clone https://github.com/Usama-op/Usama-web.git $repo }
  if ($LASTEXITCODE -ne 0) { throw "Could not download the repository." }
  $app = @($repo, (Join-Path $repo "Jarvis_V12_Demo")) | Where-Object { Test-Path (Join-Path $_ "core\gemini_live.py") } | Select-Object -First 1
  if (-not $app) { throw "Jarvis demo files are not in the repository yet." }
  Set-Location $app
  if (-not (Test-Path ".venv\Scripts\python.exe")) { python -m venv .venv }
  if (-not (Test-Path ".env")) { Copy-Item ".env.example" ".env" }
  & ".\.venv\Scripts\python.exe" -m pip install -r requirements.txt
  if ($LASTEXITCODE -ne 0) { throw "Package installation failed." }
  & ".\.venv\Scripts\python.exe" create_shortcut.py
  & ".\.venv\Scripts\python.exe" app.py
}
```

After setup, start Jarvis from the **Jarvis V12 Demo** shortcut on your Desktop or in the Start Menu. It opens straight into the app window with no console, and **closing the window quits Jarvis** (a reload does not). If you move the folder, run `create_shortcut.py` again.

If port 8000 is taken by another program, Jarvis picks the next free port automatically. Output from a no-console launch is written to `~/.jarvis_v12_demo/jarvis.log`.

On first launch, paste your [Gemini API key](https://aistudio.google.com/apikey) into **Settings**.

If you downloaded the ZIP instead, open PowerShell inside the `Jarvis_V12_Demo` folder and paste:

```powershell
python -m venv .venv; .\.venv\Scripts\python.exe -m pip install -r requirements.txt; .\.venv\Scripts\python.exe create_shortcut.py; .\.venv\Scripts\python.exe app.py
```

Command-line options: `--port N`, `--no-browser` (server only), `--keep-running` (do not quit when the window closes).

---

## Running Tests

```powershell
pip install pytest httpx
python -m pytest tests -v
```
.
