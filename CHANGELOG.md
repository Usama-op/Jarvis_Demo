# Changelog

## Demo v1 (December 9, 2026)

**Fixed: conversation not working with a correct key**
- Every Gemini client now uses API version `v1beta`. The newest SDK defaults to `v1`, which cannot open Live voice. Requires `google-genai>=3.2.0`.
- If Google rejects a voice session's settings, it retries once with a plain config. Typed chat retries without the thinking setting.
- Voice transcripts no longer show model text twice.
- New **Settings → Connection test** reports text, voice and speech separately, with a plain-words reason.

**Added**
- Friday is now a warm, flirty girlfriend persona (PG-13, never possessive); Jarvis a loyal, dry-witted male friend.
- Shared memory: each assistant sees what you said to the other, spots flirty/affectionate messages and asks about them once. Toggle in Settings.
- 13 new emotions with HUD colours, spoken style and in-voice laughs, sighs and whispers.
- Shortcuts: Ctrl+Alt+J/F/M/S, optional hold-to-talk Ctrl+Space, in-window keys. Hotkeys reach the page instantly over a WebSocket.

## 12.0.1 Friday and conversation fixes (December 9, 2026)

**Fixed (Friday)**
- Friday no longer answers as Jarvis: each saved message now records which assistant took part, and an assistant only sees her/his own replies as chat history. The other one's lines come in as short context.
- The system instruction says who the assistant is, who the other one is, and that handing over is not an unsupported request.
- Switching to Friday during a voice conversation now carries on with her voice (a new session starts and she says hello) instead of just ending the call.
- A reply that arrives after you switch is labelled with the assistant that wrote it; the Settings name box shows your own name, not the default title.

**Docs**
- README: step-by-step Windows setup guide, everyday-use table, Windows problem list and a Contributors section crediting Usama and Claude.

**Added**
- Say or type "switch to Friday" / "switch to Jarvis" / "hey Friday"; works in voice and text, with no model call for typed requests.

**Faster**
- Voice turn-taking waits 450 ms of silence instead of 600 ms.
- Typed chat sends at most 12 of the assistant's own recent turns, starting with a user turn.

## 12.0 public demo (December 8, 2026)

**Added**
- Assistant emotion engine (from Leorian): 11 expressions with HUD colour and motion.
- Spoken "stop", "mute" and "unmute"; Ctrl+Alt+D / Ctrl+Alt+L hotkeys.
- `setup.py` for environment, packages and shortcut; a plain `python app.py` then starts the app.
- Unavailable automation requests open the developer page; no address is shown in the interface.
- Automated tests on GitHub Actions, third-party notices, new README.

**Faster**
- One Gemini connection is reused for typed chat and speech.
- No second model call when a reply only changes the expression.

**Fixed**
- Exactly one launcher shortcut; an existing one is kept or repaired.
- A second launch finds the running copy even on a fallback port.
- Cleanup tests no longer scan `.venv` or `.git`.

**Included from earlier demo builds:** Python + HTML interface, Jarvis and Friday personas, six approved Windows and YouTube tools, live voice, typed chat with spoken replies, local memory and mood sensing.
