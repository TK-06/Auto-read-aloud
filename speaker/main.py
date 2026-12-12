"""Background speaker: keeps Kokoro loaded and plays text sent by the hotkey script.

Run with:  .venv\\Scripts\\pythonw.exe -m speaker.main   (from the repo folder)
"""

import logging
import sys
import threading
import time
from pathlib import Path
from typing import Callable

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models"
MODEL_FILE = MODELS / "kokoro-v1.0.onnx"
VOICES_FILE = MODELS / "voices-v1.0.bin"

VOICE = "am_puck"
SPEED = 1.0
LANG = "en-us"
SAMPLE_RATE = 24000
GAP_SECONDS = 0.2  # silence between sentences
STALL_SECONDS = 2.0  # no audio callback for this long while playing = dead stream

log = logging.getLogger("read-aloud")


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
        self._stream = None
        self._open()

    def _callback(self, outdata, frames, time_info, status) -> None:
        self._last_callback = self._clock()
        try:
            outdata[:, 0] = self._read_frames(frames)
        except Exception:
            outdata.fill(0)
            log.exception("audio callback failed")

    def _open(self) -> None:
        self._stream = self._factory(self._callback)
        self._last_callback = self._clock()

    def check(self) -> None:
        stalled = (
            self._get_state() == "playing"
            and self._clock() - self._last_callback > STALL_SECONDS
        )
        if getattr(self._stream, "active", False) and not stalled:
            return
        log.warning("audio stream %s; reopening", "stalled" if stalled else "stopped")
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

    # Bind first: if another speaker already owns the port this fails at once,
    # before a second copy of the model is loaded.
    server = make_server(None, PORT)
    threading.Thread(target=server.serve_forever, name="http", daemon=True).start()

    log.info("loading Kokoro model")
    kokoro = Kokoro(str(MODEL_FILE), str(VOICES_FILE))
    gap = np.zeros(int(SAMPLE_RATE * GAP_SECONDS), np.float32)

    def synth(sentence: str) -> np.ndarray:
        audio, _ = kokoro.create(sentence, voice=VOICE, speed=SPEED, lang=LANG)
        audio = np.asarray(audio, np.float32)
        peak = float(np.abs(audio).max()) if audio.size else 0.0
        if peak > 0.95:  # Kokoro can exceed 1.0, which would distort
            audio *= 0.95 / peak
        return np.concatenate([audio, gap])

    player = Player(synth, SAMPLE_RATE)

    def open_stream(callback):
        stream = sd.OutputStream(
            samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=callback
        )
        stream.start()
        return stream

    output = AudioOutput(player.read_frames, lambda: player.state, open_stream)
    server.player = player
    log.info("listening on 127.0.0.1:%d with voice %s", PORT, VOICE)
    while True:
        time.sleep(1)
        output.check()


if __name__ == "__main__":
    main()
