"""Background speaker: keeps Kokoro loaded and plays text sent by the hotkey script.

Run with:  .venv\\Scripts\\pythonw.exe -m speaker.main   (from the repo folder)
"""

import logging
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

import numpy as np

from speaker.textprep import split_by_script

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models"
MODEL_FILE = MODELS / "kokoro-v1.0.onnx"
VOICES_FILE = MODELS / "voices-v1.0.bin"

VOICE = "am_puck"
SPEED = 1.2  # speaking pace for every voice; 1.0 is normal
LANG = "en-us"
SAMPLE_RATE = 24000
GAP_SECONDS = 0.2  # silence between sentences
STALL_SECONDS = 2.0  # no audio callback for this long while playing = dead stream

log = logging.getLogger("read-aloud")

Speak = Callable[[str], np.ndarray]


def run_at_full_speed() -> bool:
    """Stop Windows from slowing this process down.

    Windows treats a windowless background process as unimportant and runs it
    in "efficiency mode", which made synthesis about twice as slow: speech
    started late and paused between sentences. Returns True on success.
    """
    if sys.platform != "win32":
        return False
    import ctypes

    class ThrottlingState(ctypes.Structure):
        _fields_ = [
            ("Version", ctypes.c_ulong),
            ("ControlMask", ctypes.c_ulong),
            ("StateMask", ctypes.c_ulong),
        ]

    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p
    kernel32.SetProcessInformation.argtypes = [
        ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong
    ]
    kernel32.SetPriorityClass.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
    process = kernel32.GetCurrentProcess()
    # Version 1, we control execution speed (0x1), and its throttling is off (0).
    state = ThrottlingState(1, 0x1, 0)
    process_power_throttling = 4
    unthrottled = kernel32.SetProcessInformation(
        process, process_power_throttling, ctypes.byref(state), ctypes.sizeof(state)
    )
    above_normal = kernel32.SetPriorityClass(process, 0x8000)
    return bool(unthrottled and above_normal)


def make_synth(english: Speak, thai: Speak | None, gap_samples: int) -> Speak:
    """Build the sentence synthesizer: Thai runs go to the Thai voice, the rest
    to Kokoro, joined into one clip with a short silence after it."""
    gap = np.zeros(gap_samples, np.float32)
    pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="thai")

    def synth(sentence: str) -> np.ndarray:
        parts = []
        runs = split_by_script(sentence)
        # Thai comes from a server, about 1 s per request: ask for all of this
        # sentence's parts at once instead of one after another.
        fetching = {
            i: pool.submit(thai, piece)
            for i, (lang, piece) in enumerate(runs)
            if lang == "th" and thai is not None
        }
        for i, (lang, piece) in enumerate(runs):
            if lang == "th" and thai is None:
                continue
            audio = fetching[i].result() if lang == "th" else english(piece)
            audio = np.asarray(audio, np.float32).reshape(-1)
            peak = float(np.abs(audio).max()) if audio.size else 0.0
            if peak > 0.95:  # Kokoro can exceed 1.0, which would distort
                audio = audio * (0.95 / peak)
            parts.append(audio)
        if not parts:
            return np.zeros(0, np.float32)
        return np.concatenate([*parts, gap])

    return synth


class AudioOutput:
    """Owns the sound-card stream and reopens it if it dies or stalls
    (device unplugged, Bluetooth dropped, error in the callback)."""

    def __init__(
        self,
        read_frames: Callable[[int], np.ndarray],
        get_state: Callable[[], str],
        stream_factory: Callable[[Callable], object],
        clock: Callable[[], float] = time.monotonic,
    ):
        self._read_frames = read_frames
        self._get_state = get_state
        self._factory = stream_factory
        self._clock = clock
        self._last_callback = clock()
        self._last_check = clock()
        self._in_callback = False
        self._glitches = 0
        self._last_glitch = ""
        self._stream = None
        self._open()

    def _callback(self, outdata, frames, time_info, status) -> None:
        self._last_callback = self._clock()
        if status:  # noted here, logged by check(): no file writes in the callback
            self._glitches += 1
            self._last_glitch = str(status)
        self._in_callback = True
        try:
            outdata[:, 0] = self._read_frames(frames)
        except Exception:
            outdata.fill(0)
            log.exception("audio callback failed")
        finally:
            self._in_callback = False

    def _open(self) -> None:
        self._stream = self._factory(self._callback)
        self._last_callback = self._clock()

    def check(self) -> None:
        now = self._clock()
        since_check, self._last_check = now - self._last_check, now
        silent_for = now - self._last_callback
        if self._glitches:
            log.warning("audio glitches: %d (last: %s)", self._glitches, self._last_glitch)
            self._glitches = 0
        stalled = self._get_state() == "playing" and silent_for > STALL_SECONDS
        active = getattr(self._stream, "active", False)
        if active and not stalled:
            return
        # A late previous check means the whole process was frozen; a callback
        # still running means it is stuck in our code; neither means the device.
        log.warning(
            "audio stream %s; reopening (no callback for %.1f s, stream active=%s, "
            "callback running=%s, previous check %.1f s ago)",
            "stalled" if stalled else "stopped",
            silent_for, active, self._in_callback, since_check,
        )
        try:
            self._stream.close()
        except Exception:
            log.exception("closing audio stream failed")
        try:
            self._open()
        except Exception:
            log.exception("reopening audio stream failed; will retry")


def main() -> None:
    logging.basicConfig(
        filename=ROOT / "read-aloud.log",
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        run()
    except BaseException:
        # pythonw has no console, so the log is the only place an error shows.
        log.exception("speaker stopped")
        raise


def run() -> None:
    if not MODEL_FILE.exists() or not VOICES_FILE.exists():
        raise SystemExit("Model files missing: run  uv run python scripts/download_models.py")

    import sounddevice as sd
    from kokoro_onnx import Kokoro

    from speaker.player import Player
    from speaker.server import PORT, make_server
    from speaker.thai_voice import load_thai_voice

    if run_at_full_speed():
        log.info("Windows power throttling off")
    else:
        log.warning("could not turn off Windows power throttling; speech may be slow")

    # Bind first: if another speaker already owns the port this fails at once,
    # before a second copy of the model is loaded.
    server = make_server(None, PORT)
    threading.Thread(target=server.serve_forever, name="http", daemon=True).start()

    log.info("loading Kokoro model")
    kokoro = Kokoro(str(MODEL_FILE), str(VOICES_FILE))

    def english(text: str) -> np.ndarray:
        return kokoro.create(text, voice=VOICE, speed=SPEED, lang=LANG)[0]

    synth = make_synth(english, load_thai_voice(SAMPLE_RATE, SPEED), int(SAMPLE_RATE * GAP_SECONDS))
    player = Player(synth, SAMPLE_RATE)

    def open_stream(callback):
        stream = sd.OutputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=callback
        )
        stream.start()
        log.info("audio output: %s", sd.query_devices(stream.device)["name"])
        return stream

    output = AudioOutput(player.read_frames, lambda: player.state, open_stream)
    server.player = player
    log.info("listening on 127.0.0.1:%d with voice %s", PORT, VOICE)
    while True:
        time.sleep(1)
        output.check()


if __name__ == "__main__":
    main()
