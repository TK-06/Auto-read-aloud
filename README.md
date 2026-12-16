# Auto Read Aloud

Highlight text anywhere in Windows, press **Win+Y**, and hear it read aloud by
[Kokoro](https://github.com/thewh1teagle/kokoro-onnx) with the `am_puck` voice.
English runs fully offline; Thai uses an online voice (see below).

| You press Win+Y when…                         | It…                     |
|-----------------------------------------------|-------------------------|
| nothing is playing and text is highlighted    | reads it                |
| it is reading                                 | pauses                  |
| it is paused, same text or nothing highlighted | resumes                 |
| it is paused and you highlighted new text     | reads the new text      |
| nothing is playing and nothing is highlighted | shows "Nothing highlighted" |

Markdown symbols (`**`, `#`, backticks, list dashes, links) are removed before
reading, and code blocks are skipped. Your clipboard is restored after each press.
In Windows Terminal (and classic consoles) no keys are sent at all: the selection
is read through UI Automation, because any copy key with nothing selected would
interrupt the running program (for example Claude Code).

Thai is read too. Kokoro has no Thai voice, so Thai text goes to Microsoft's
online **Niwat** voice. Mixed text switches voices mid-sentence.

> **Privacy:** any Thai text you have read aloud is sent to Microsoft's servers.
> English never leaves your computer.

If Niwat cannot be reached (no internet, or Microsoft does not answer), the
offline Thai voice built into Windows (Pattara) reads instead, and Niwat is
tried again after a minute. Niwat is reached through the `edge-tts` package,
which uses the Edge browser's read-aloud service. Microsoft does not officially
offer it, so it could stop working; Pattara would then take over.

The speaker asks Windows not to run it in "efficiency mode". Without that,
Windows ran it at about half speed, so speech started late and paused between
sentences.

## How it works

- `read-aloud.ahk` (AutoHotkey v2) owns the Win+Y shortcut. It copies the
  selection, sends it to the speaker, and restores your clipboard. It starts the
  speaker if it is not running.
- `speaker/` (Python) keeps Kokoro loaded and plays audio (Thai voices are in
  `speaker/thai_voice.py`). It listens only on
  `127.0.0.1:47321`, so nothing outside this computer can reach it.
  Logs go to `read-aloud.log`.

## Setup (one time)

Requires [AutoHotkey v2](https://www.autohotkey.com/) and [uv](https://docs.astral.sh/uv/).

```powershell
uv sync
uv run python scripts/download_models.py   # ~350 MB into models/
```

Start it now by double-clicking `read-aloud.ahk`. To start it at every login,
create a shortcut in the Startup folder (`Win+R`, `shell:startup`) with:

- Target: `"C:\Program Files\AutoHotkey\v2\AutoHotkey64.exe" "<this folder>\read-aloud.ahk"`
- Start in: `<this folder>`

## Customising

- Speed: `SPEED` in `speaker/main.py` (currently 1.2; it applies to Thai too).
- Voice: `VOICE` in `speaker/main.py`
  (other voices: `af_heart`, `am_michael`, `bm_george`, …). Restart the speaker after changing.
- Shortcut: the `#y::` line in `read-aloud.ahk` (`#` = Win, `^` = Ctrl, `+` = Shift, `!` = Alt).

To restart the speaker, end the `pythonw.exe` running `speaker.main` in Task
Manager; the next Win+Y starts it again.

## Tests

```powershell
uv run pytest
```
