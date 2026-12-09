<p align="center">
  <img src="docs/images/banner.svg" alt="Jarvis V12: voice and text AI assistant" width="100%">
</p>

<p align="center">
  <a href="https://github.com/Usama-op/Jarvis-V12/actions/workflows/tests.yml"><img src="https://github.com/Usama-op/Jarvis-V12/actions/workflows/tests.yml/badge.svg" alt="tests"></a>
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/Windows-10%20%7C%2011-0078D4" alt="Windows 10 and 11">
  <img src="https://img.shields.io/badge/Powered%20by-Google%20Gemini-8E75B2" alt="Google Gemini">
  <img src="https://img.shields.io/badge/Licence-All%20rights%20reserved-lightgrey" alt="All rights reserved">
</p>

<p align="center">
  <b>Talk to your PC. It listens, answers, remembers you and shows how it feels.</b><br>
  Two switchable personas, one Python server, one HTML page. No Node, no frameworks, no build step.
</p>

<p align="center">
  <a href="#-quick-start">Quick start</a> ·
  <a href="#-windows-setup-guide">Windows guide</a> ·
  <a href="#-what-it-can-do">Features</a> ·
  <a href="#-emotion-engine">Emotions</a> ·
  <a href="#-how-it-works">How it works</a> ·
  <a href="#-privacy-and-safety">Privacy</a> ·
  <a href="#-help">Help</a> ·
  <a href="#-contributors">Contributors</a>
</p>

---

## 🚀 Quick start

Open **Command Prompt** (press **Win**, type `cmd`, press **Enter**), paste this one line and press **Enter**:

```bat
git clone https://github.com/Usama-op/Jarvis-V12.git && cd Jarvis-V12 && python setup.py && python app.py
```

Then open **Settings** and paste your free [Gemini API key](https://aistudio.google.com/apikey). Next time, just double-click the **Desktop shortcut**.

New to this, or something went wrong? Follow the step-by-step guide below.

## 🪟 Windows setup guide

Works on **Windows 10 and 11**. Allow about 5 minutes and an internet connection.

### Step 1 · Check what you have

In Command Prompt, run:

```bat
git --version
python --version
```

Both must print a version number. Python must be **3.10 or newer**. If either says *not recognised*, or `python` opens the Microsoft Store, do Step 2.

### Step 2 · Install Git and Python (once)

```bat
winget install -e --id Git.Git
winget install -e --id Python.Python.3.12 --override "/passive PrependPath=1"
```

Then **close Command Prompt and open a new one**, so Windows finds the new programs. Run the two checks from Step 1 again.

<sub>No `winget`? Install [Git](https://git-scm.com/download/win) and [Python](https://www.python.org/downloads/windows/) by hand. In the Python installer, tick **Add python.exe to PATH**.</sub>

### Step 3 · Get Jarvis

Pick a folder you will keep, such as your user folder, then run:

```bat
cd %USERPROFILE%
git clone https://github.com/Usama-op/Jarvis-V12.git
cd Jarvis-V12
```

<sub>No Git? Click **Code → Download ZIP** on GitHub, extract it, and open Command Prompt inside the extracted folder.</sub>

### Step 4 · Set up

```bat
python setup.py
```

This takes a minute or two. It creates a private environment in `.venv`, installs the packages, copies `.env.example` to `.env` and adds one **Desktop shortcut**. It never changes your system Python.

### Step 5 · Start it

```bat
python app.py
```

A Jarvis window opens. Closing the window quits the app.

### Step 6 · Add your API key and allow the microphone

1. Get a free key at [aistudio.google.com/apikey](https://aistudio.google.com/apikey).
2. In Jarvis, open **Settings**, paste the key and save. The badge changes to **ACTIVE**.
3. Click the microphone button. If Windows asks, allow microphone access. If it was blocked, open **Settings → Privacy & security → Microphone** and switch on access for desktop apps.
4. Say *"Hello"*, or type a message. Try **FRIDAY** with the switch at the top.

### Everyday use

| I want to… | Do this |
|---|---|
| Start Jarvis | Double-click the **Desktop shortcut** (no console window) |
| Start voice from anywhere | **Ctrl+Alt+D** or **Ctrl+Alt+L** while Jarvis is running |
| Talk to one assistant | **Ctrl+Alt+J** (Jarvis) or **Ctrl+Alt+F** (Friday) |
| Push-to-talk | Turn it on in **Settings → Shortcuts**, then hold **Ctrl+Space**, speak, release |
| Check why it doesn't answer | **Settings → Connection test** |
| Update | Close Jarvis, then `cd %USERPROFILE%\Jarvis-V12 && git pull && python setup.py && python app.py` |
| Fix a broken install | `python setup.py --reinstall` |
| Move the folder | Move it, then run `python setup.py` once to repair the shortcut |
| Uninstall | Delete the `Jarvis-V12` folder and the Desktop shortcut. To erase memory and your saved key too, delete `%USERPROFILE%\.jarvis_v12_demo` |

<details>
<summary><b>Common Windows problems</b></summary>

| Problem | Fix |
|---|---|
| `python` is not recognised, or opens the Microsoft Store | Do Step 2, then open a **new** Command Prompt. If it still opens the Store, turn off *App execution aliases* for Python in **Settings → Apps → Advanced app settings** |
| `git clone` says the folder already exists | `cd Jarvis-V12 && git pull`, then `python setup.py` |
| `pip` fails or times out during setup | Check your internet connection, VPN or proxy, then run `python setup.py --reinstall` |
| Antivirus or SmartScreen warns about the shortcut | The shortcut only runs `pythonw.exe app.py` from this folder. Allow it, or start with `python app.py` instead |
| The window is blank or does not open | Run `python app.py --no-browser` and open the address it prints in Edge or Chrome |
| No voice, or the microphone is silent | Allow the microphone (Step 6), choose the right input device in Windows **Sound** settings, and check the API key |
| Key is correct but nothing answers | Run **Settings → Connection test**. Update the SDK with `pip install -U "google-genai>=3.2.0"` (this app talks to API version `v1beta`, which Live voice needs) |
| Hotkey does nothing | Another program may be using that key combination |
| Port 8000 busy | Jarvis picks the next free port by itself |
| Something else | Read `%USERPROFILE%\.jarvis_v12_demo\jarvis.log` |

</details>

## 🖥️ Two personas

| J.A.R.V.I.S. | F.R.I.D.A.Y. |
|:---:|:---:|
| <img src="docs/images/jarvis.png" alt="Jarvis interface" width="100%"> | <img src="docs/images/friday.png" alt="Friday interface" width="100%"> |
| Calm, loyal, dry-witted male friend (`Charon`), cyan HUD | Warm, playful, flirty girlfriend (`Aoede`), rose and gold HUD |

**They remember each other.** Jarvis and Friday share one private memory. Flirt with Friday and Jarvis can see it, and will tease you and ask *"Do you actually like her?"* once. Be sweet to Jarvis and Friday asks if she should be jealous. Ask either *"What did I tell Friday?"* and you get an honest answer. Switch this off in **Settings → Memory** to keep each conversation private. Friday's romance stays sweet and PG-13, and she is never possessive.

<sub>Interface previews with sample conversations.</sub>

## ✨ What it can do

| | Feature | Try saying |
|---|---|---|
| 🎙️ | **Live voice chat** you can interrupt | *"What should I cook tonight?"* |
| ⌨️ | **Typed chat** with spoken replies | just type |
| 🚪 | **Open and close apps** | *"Open Notepad"* · *"Close Chrome"* |
| 🔊 | **Volume and brightness** | *"Set volume to 40%"* · *"Brightness down"* |
| 🔒 | **Lock the PC** | *"Lock my computer"* |
| ▶️ | **YouTube** play, pause, full screen | *"Play lofi on YouTube"* |
| 🧠 | **Memory** across restarts | *"Remember that I take my coffee black"* |
| 🤫 | **Voice commands** | *"Stop"* · *"Mute"* · *"Unmute"* · *"Switch to Friday"* |

**Shortcuts** (global on Windows while the app runs; closing the window quits the app):

| Keys | Action |
|---|---|
| Ctrl+Alt+D / Ctrl+Alt+L | Bring window forward and start voice |
| Ctrl+Alt+J / Ctrl+Alt+F | Talk to Jarvis / Friday |
| Ctrl+Alt+M / Ctrl+Alt+S | Mute voice / stop talking |
| Hold Ctrl+Space | Push-to-talk (optional, same idea as Mark-LVIII) |
| In the window: Esc, Ctrl+1, Ctrl+2, Ctrl+M, `/` | Stop, switch assistant, mute, focus the message box |

Ask for an automation that this demo doesn't have and it opens the developer's page for you.

## 🎭 Emotion engine

<img src="docs/images/emotions.gif" alt="The HUD changing colour with each emotion" align="right" width="260">

The assistant chooses an expression as it talks, with the words of its reply as a backup. The HUD changes **colour and pace**, and shows `FEELING: …`.

🔵 neutral · 😊 happy · 🤩 excited · 🤔 curious · 💭 thinking · 🏆 proud<br>
😢 sad · ❓ confused · ⚡ surprised · 😳 embarrassed · 😜 playful<br>
😂 laughing · 😐 serious · 😭 crying · 😠 angry · 🥰 loving · 😘 flirty<br>
😨 scared · 😴 sleepy · 😏 smug · 😟 worried · 🙏 grateful · 😑 bored · 💪 determined

In voice the model really laughs, sighs, whispers or sounds choked up. Typed replies are spoken in the matching style.

It also senses **your** mood from your words (and your tone, in voice) and adapts: calmer when you're stressed, brighter when you're happy. It never claims to be human.

<br clear="right">

## 🧩 How it works

```mermaid
flowchart LR
    You([You]) -->|voice or text| UI["web/index.html<br/>HUD and chat"]
    UI <-->|"HTTP and WebSocket<br/>127.0.0.1 only"| App["app.py<br/>FastAPI server"]
    App <--> Gemini[("Google Gemini<br/>Live, Text, TTS")]
    App --> Tools["actions/<br/>6 approved tools"]
    Tools --> PC["Windows and YouTube"]
    App --> Mind["Emotion engine<br/>and local memory"]
```

| Job | Model | Fallback |
|---|---|---|
| Live voice | `gemini-4-live` | `gemini-3.8-live` |
| Typed chat | `gemini-4-hydrogen` | `gemini-3.8-flash` |
| Spoken replies | `gemini-3.8-flash-tts` | `gemini-3.8-flash-lite-tts` |

Spoken replies to typed messages cost one extra API call each. **VOICE: MUTED** turns them off.

## 🔐 Privacy and safety

- The server listens on your own machine only (`127.0.0.1`).
- Your messages, voice audio and remembered context are sent to **Google Gemini** to produce replies.
- Memory (up to 300 messages and 50 facts) is a file on your PC: `~/.jarvis_v12_demo/memory.json`. Say *"forget everything"* or use **Settings → Memory**.
- A key saved in Settings stays in your user folder. `.env` is never committed.
- The model can only run the six approved tools. Shutdown and log-off programs are blocked.

## 🛠️ Help

<details>
<summary><b>Troubleshooting</b></summary>

See **Common Windows problems** in the [Windows setup guide](#-windows-setup-guide).

</details>

<details>
<summary><b>Configuration</b></summary>

Copy `.env.example` to `.env` (setup does this) to set `GEMINI_API_KEY`, `PORT` or to override any model.

`app.py` options: `--port N`, `--no-browser`, `--keep-running`.
</details>

<details>
<summary><b>Project layout</b></summary>

```text
app.py              Start here: server, app window, lifecycle
setup.py            Environment, packages, shortcut
create_shortcut.py  One Windows launcher shortcut
shortcut_policy.py  Keep / repair / create rules
core/               Gemini pipelines, emotion, memory, voice commands, hotkeys
actions/            The six approved tools
web/index.html      The whole interface
tests/              Test suite
docs/images/        Pictures used on this page
```
</details>

<details>
<summary><b>Run the tests</b></summary>

```bat
python setup.py
.venv\Scripts\python.exe -m pip install pytest httpx
.venv\Scripts\python.exe -m pytest tests
```
</details>

## 🤝 Contributors

| | Who | Role |
|---|---|---|
| 👤 | **[Usama](https://github.com/Usama-op)** | Creator and maintainer: idea, design direction, testing, release |
| 🤖 | **Claude** (Anthropic) | AI pair programmer: wrote and tested the Python server, the HTML interface, the emotion engine port, the conversation pipelines, `setup.py` and these docs, working from Usama's requests |

Claude's work was reviewed and run by Usama. To credit Claude on a commit, add this line to the end of the commit message:

```text
Co-Authored-By: Claude <noreply@anthropic.com>
```

Want to help? Open an issue or a pull request on GitHub, and run the tests first (see **Run the tests** above).

## 📄 Licence, credits and contact

Copyright © 2026 Usama. All rights reserved. Personal, non-commercial evaluation use is permitted: see [LICENSE](LICENSE). Third-party material and its terms are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

This is a limited public demo. For the release version, or for support, visit **<https://usama.42web.io>** (see [SUPPORT.md](SUPPORT.md)).

<sub>An independent project, not affiliated with or endorsed by Google, Microsoft or Marvel.</sub>
