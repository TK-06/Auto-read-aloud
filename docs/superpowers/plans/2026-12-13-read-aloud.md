# Read Aloud Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Highlight text anywhere, press Win+Y, and hear Kokoro's `am_puck` read it offline; Win+Y again pauses/resumes.

**Architecture:** A hidden Python process (`speaker`) keeps Kokoro loaded, owns playback state, and listens on `127.0.0.1:47321`. An AutoHotkey v2 script owns the Win+Y hotkey: it copies the selection, POSTs it to the speaker, restores the clipboard, and starts the speaker if it is not running. One Startup-folder shortcut launches the AHK script.

**Tech Stack:** Python (via `uv`), `kokoro-onnx`, `onnxruntime`, `sounddevice`, `numpy`, `pytest`; AutoHotkey v2 (already installed at `C:\Program Files\AutoHotkey\v2\AutoHotkey64.exe`).

**Spec:** `DESIGN.md`

**Git:** remote `origin` = https://github.com/TK-06/Auto-read-aloud.git, branch `main`. The user allowed committing and pushing freely in this repo: each task ends with a commit and `git push` (where a step says "Ready for the user to commit", commit and push instead).

## Global Constraints

- Hotkey: **Win+Y** (`#y`), global.
- Voice `am_puck`, `lang="en-us"`, speed `1.0`.
- Model files `kokoro-v1.0.onnx` and `voices-v1.0.bin` from
  `https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/`, stored in `models/` (git-ignored).
- Speaker binds `127.0.0.1` only, port `47321`.
- Do not modify any existing script in `Documents\AutoHotkey\` or `.local\bin\`.
- The user's clipboard must be restored after every press.

## Review Focus

1. **Win key still held when Ctrl+C is sent**: sending `^c` while Win is down becomes Win+Ctrl+C (the Windows colour-filter toggle). The AHK script must wait for Win to be released (with a timeout) before copying. Manual check in Task 4.
2. **Pressing in a terminal with nothing selected**: in Windows Terminal, Ctrl+C with no selection interrupts the running program (for example, Claude Code). Use `^+c` (Windows Terminal's copy) when the active exe is `WindowsTerminal.exe`. Manual check in Task 4.
3. **Text that cleans to nothing** (only code fences, only symbols): treat it as empty, not as a crash. Test in Task 1.
4. **Fast double press / new text while synthesis is still running**: the old sentences must not play after the new text starts. Test in Task 2 (`test_replace_drops_old_audio`).
5. **Speaker not running or still loading**: the hotkey shows a tooltip, starts the speaker, and does not hang the keyboard. Manual check in Task 4.

---

### Task 1: Project setup and text preparation

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `speaker/__init__.py`, `speaker/textprep.py`
- Test: `tests/test_textprep.py`

**Interfaces:**
- Produces: `clean_markdown(text: str) -> str`, `split_sentences(text: str) -> list[str]` in `speaker/textprep.py`.

- [ ] **Step 1: Scaffold.** `pyproject.toml` with `requires-python = ">=3.12"`, dependencies `kokoro-onnx`, `sounddevice`, `numpy`, dev group `pytest`. `.gitignore`: `.venv/`, `models/`, `__pycache__/`, `*.log`, `.pytest_cache/`. Run `uv sync`. Expected: installs without error.

- [ ] **Step 2: Write failing tests** in `tests/test_textprep.py`:

```python
from speaker.textprep import clean_markdown, split_sentences

def test_strips_emphasis_headings_code_and_bullets():
    md = "# Title\n\n**Bold** and *it* and `code`.\n- one\n- two\n1. three"
    assert clean_markdown(md) == "Title.\n\nBold and it and code.\none.\ntwo.\nthree."

def test_links_keep_label_only():
    assert clean_markdown("See [the docs](https://x.y/z).") == "See the docs."

def test_code_fence_dropped():
    assert clean_markdown("Before.\n```py\nx = 1\n```\nAfter.") == "Before.\nAfter."

def test_only_symbols_cleans_to_empty():
    assert clean_markdown("```\n```\n---\n**") == ""

def test_split_sentences():
    assert split_sentences("Hi there. How are you? Fine!\nNext line") == \
        ["Hi there.", "How are you?", "Fine!", "Next line"]

def test_split_keeps_decimals_and_eg():
    assert split_sentences("It costs 3.5 dollars, e.g. cheap.") == ["It costs 3.5 dollars, e.g. cheap."]

def test_long_sentence_is_chunked():
    parts = split_sentences("word " * 120)
    assert all(len(p) <= 300 for p in parts) and len(parts) >= 2
```

- [ ] **Step 3: Run** `uv run pytest tests/test_textprep.py -v`. Expected: FAIL (module missing).

- [ ] **Step 4: Implement** `speaker/textprep.py`. Regex based. Headings and list items without end punctuation get a trailing `.` so the voice pauses; code fences are removed whole; horizontal rules removed. `split_sentences` splits on `.?!` followed by whitespace and on newlines, does not split on decimals or `e.g.`/`i.e.`, and chunks any piece over 300 characters at the last space before 300.

- [ ] **Step 5: Run** `uv run pytest tests/test_textprep.py -v`. Expected: all PASS. Ready for the user to commit.

---

### Task 2: Player state machine

**Files:**
- Create: `speaker/player.py`
- Test: `tests/test_player.py`

**Interfaces:**
- Consumes: `clean_markdown`, `split_sentences` (Task 1).
- Produces: `class Player(synth: Callable[[str], numpy.ndarray], sample_rate: int)` with
  - `handle(text: str) -> str` returning one of `"started" | "paused" | "resumed" | "empty"`,
  - `read_frames(n: int) -> numpy.ndarray` (float32, shape `(n,)`, zeros when idle/paused; called from the audio callback),
  - `state` property: `"idle" | "playing" | "paused"`,
  - `wait_synth_idle(timeout: float) -> bool` (test helper: True once the synth thread has queued everything for the current text).

Rules (from the spec): idle + text → started; playing + anything → paused; paused + empty or same cleaned text → resumed; paused + different text → started (old audio dropped); idle + empty → empty. Synthesis runs on a background thread, one sentence ahead; a generation counter makes stale sentences from replaced text get discarded. When all queued audio has been read, state returns to `idle`.

- [ ] **Step 1: Write failing tests** in `tests/test_player.py` using a fake synth `lambda s: np.full(len(s) * 10, 0.5, np.float32)` and `sample_rate=24000`:
  - `test_idle_empty_returns_empty`: `handle("")` → `"empty"`, state `"idle"`.
  - `test_start_then_pause_then_resume`: `handle("Hello. World.")` → `"started"`; after `wait_synth_idle(2)`, `read_frames(10)` is non-zero; `handle("")` → `"paused"`; `read_frames(10)` is all zeros; `handle("Hello. World.")` → `"resumed"`; `read_frames(10)` non-zero.
  - `test_paused_new_text_restarts`: start "Hello.", pause, `handle("Different.")` → `"started"`.
  - `test_replace_drops_old_audio`: synth fake returns `0.5` for text containing "old" and `0.9` otherwise; `handle("old one. old two.")`, pause, `handle("new.")`, `wait_synth_idle(2)`; every non-zero sample read until idle equals `0.9`.
  - `test_finishes_to_idle`: start "Hi.", read frames until all audio consumed; state is `"idle"`.
  - `test_markdown_only_text_is_empty`: `handle("```\n```")` → `"empty"`.

- [ ] **Step 2: Run** `uv run pytest tests/test_player.py -v`. Expected: FAIL.

- [ ] **Step 3: Implement** `speaker/player.py` per the Interfaces block. Use a `threading.Lock` around state; a `collections.deque` of numpy chunks; a daemon synth thread fed by a `queue.Queue` of `(generation, sentence)`.

- [ ] **Step 4: Run** `uv run pytest -v`. Expected: all PASS. Ready for the user to commit.

---

### Task 3: Speaker process (server, audio, model)

**Files:**
- Create: `speaker/server.py`, `speaker/main.py`, `scripts/download_models.py`
- Test: `tests/test_server.py`

**Interfaces:**
- Consumes: `Player` (Task 2).
- Produces: HTTP on `127.0.0.1:47321`: `GET /health` → `200 "ok"`; `POST /toggle` with UTF-8 body text → `200` body = `Player.handle` result. `make_server(player, port: int) -> ThreadingHTTPServer` in `speaker/server.py`. Entry point `python -m speaker.main` (loads model, opens `sounddevice.OutputStream(samplerate=24000, channels=1, dtype="float32")` whose callback calls `player.read_frames`, serves forever, logs to `read-aloud.log`).

- [ ] **Step 1: Write failing test** `tests/test_server.py`: start `make_server(Player(fake_synth, 24000), 0)` on a thread, then `GET /health` → `"ok"`; `POST /toggle` body `"Hello."` → `"started"`; `POST /toggle` body `""` → `"paused"`; the server's bound address is `127.0.0.1`.

- [ ] **Step 2: Run** `uv run pytest tests/test_server.py -v`. Expected: FAIL.

- [ ] **Step 3: Implement** `server.py`, `main.py` (synth = `Kokoro(models/kokoro-v1.0.onnx, models/voices-v1.0.bin).create(text, voice="am_puck", speed=1.0, lang="en-us")[0]`), and `scripts/download_models.py` (downloads both files into `models/` if missing, prints sizes).

- [ ] **Step 4: Run** `uv run pytest -v`. Expected: all PASS.

- [ ] **Step 5: Manual check.** `uv run python scripts/download_models.py`, then `uv run python -m speaker.main`, then in another shell `curl.exe -s -X POST --data "This is Puck. Testing one two three." http://127.0.0.1:47321/toggle`. Expected: prints `started` and Puck speaks. Ready for the user to commit.

---

### Task 4: Hotkey, auto-start, README

**Files:**
- Create: `read-aloud.ahk`, `README.md`
- Create (outside repo, on the user's machine): `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\read-aloud.lnk` → AutoHotkey64.exe with `read-aloud.ahk`.

**Interfaces:**
- Consumes: the HTTP endpoints from Task 3; speaker launched as `<repo>\.venv\Scripts\pythonw.exe -m speaker.main` with working dir `<repo>`.

- [ ] **Step 1: Implement** `read-aloud.ahk` (v2, `#SingleInstance Force`):
  - On load: if `GET /health` fails, `Run` the speaker hidden.
  - `#y::`: `KeyWait("LWin", "T1")`, `KeyWait("RWin", "T1")`; save `ClipboardAll()`; clear `A_Clipboard`; send `^+c` if `WinActive("ahk_exe WindowsTerminal.exe")` else `^c`; `ClipWait(0.4)`; POST the text (empty if nothing copied) to `/toggle` via `WinHttp.WinHttpRequest.5.1` with a 3 s timeout; restore the clipboard in a `finally`.
  - Result `"empty"` → tooltip "Nothing highlighted" for 1.5 s. Request failure → tooltip "Starting the speaker, try again in a few seconds" and launch the speaker.
  - Read the body as UTF-8 (set `Content-Type: text/plain; charset=utf-8`).

- [ ] **Step 2: Startup shortcut.** Create `read-aloud.lnk` in the Startup folder with PowerShell `WScript.Shell` (target AutoHotkey64.exe, argument the full path of `read-aloud.ahk`).

- [ ] **Step 3: Manual end-to-end checks** (run the AHK script):
  1. Highlight a paragraph in a browser, press Win+Y: Puck reads it; the clipboard still holds what it held before.
  2. Win+Y while reading: pauses. Win+Y again: resumes where it stopped.
  3. While paused, highlight different text, Win+Y: reads the new text.
  4. Win+Y with nothing highlighted while idle: "Nothing highlighted" tooltip.
  5. In Windows Terminal running Claude Code, with nothing selected, press Win+Y: Claude Code is not interrupted.
  6. Windows colour filter (grayscale) did not toggle in any of the above.
  7. Stop the speaker process, press Win+Y: tooltip shows, the speaker starts, and the next press works.

- [ ] **Step 4: README.md**: what it does, Win+Y behaviour, one-time setup (`uv sync`, `uv run python scripts/download_models.py`, create the Startup shortcut), how to change the voice/hotkey, Thai not supported. Ready for the user to commit.
