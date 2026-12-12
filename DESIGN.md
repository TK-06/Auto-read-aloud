# Read Aloud — design

Approved 2026-12-13.

## Intent

Highlight text anywhere on screen (most often a long Claude answer in the Claude
desktop app or Claude Code), press one shortcut, and hear it read aloud, so the
user can keep working instead of reading. Must work offline and be available
every time Windows starts, like the user's other AutoHotkey tools.

## Goals

- Global shortcut **Win+Y** works in every app.
- Voice: Kokoro `am_puck` (American male), fully offline.
- Speech starts within about a second, even for long text.
- One shortcut for everything:
  - nothing playing, text highlighted: read it
  - playing: pause
  - paused, same text or nothing highlighted: resume
  - paused, new text highlighted: read the new text
  - nothing playing, nothing highlighted: tooltip "nothing highlighted"
- The user's clipboard is restored after the shortcut copies the selection.
- Markdown symbols (`**`, `#`, backticks, list dashes, link syntax) are stripped
  before speaking.
- Starts automatically at login.

## Non-goals

- Thai or other non-English text (Kokoro has no Thai voice).
- Reading images or text that cannot be selected.
- On-screen controls, speed/voice settings UI (speed fixed at 1.0; voice is a
  constant in the code).

## Anti-goals

- Anything reachable from the network: the speaker listens on 127.0.0.1 only.
- Clobbering the user's clipboard.
- Touching the existing `claude-read-aloud.ahk` (Alt+R), `alt-alt-screenshot.ahk`
  or `spotify-next-rshift.ahk`.

## Approaches considered

1. **AutoHotkey shortcut + background Python Kokoro speaker (chosen).**
   AutoHotkey handles the hotkey and copying, as in the user's other tools; a
   Python process keeps the model loaded so speech starts instantly. Costs one
   background process (~300–500 MB RAM) and a one-time ~340 MB model download.
2. All-in-one Python app (hotkey, copy, speech). One process, but Python global
   hotkeys are less reliable than AutoHotkey and it would not match the user's
   existing setup.
3. Load Kokoro on every press. Nothing in the background, but 3–5 s delay per
   press. Rejected.

## Design

- **Speaker** (`speaker/`): Python, run with `uv`, using `kokoro-onnx`
  (no PyTorch), `onnxruntime` and `sounddevice`. Model files
  `kokoro-v1.0.onnx` and `voices-v1.0.bin` downloaded once into `models/`
  (git-ignored). Runs hidden with `pythonw`, holds the playback state, and
  exposes a tiny HTTP endpoint on `127.0.0.1` that receives the copied text
  and decides start / pause / resume / replace.
  Text is cleaned of Markdown, split into sentences, and synthesized one
  sentence ahead of playback.
- **Hotkey** (`read-aloud.ahk`): AutoHotkey v2. On Win+Y: save clipboard,
  send Ctrl+C, wait briefly for the copy, send the text (possibly empty) to the
  speaker, restore the clipboard, show a tooltip if the speaker reports
  "nothing highlighted" or is not running.
- **Startup**: one shortcut in the user's Startup folder that launches both.

## Left to the builder

Port number, sentence-splitting details, exact Markdown rules, how the AHK
script starts the speaker if it is not running.
