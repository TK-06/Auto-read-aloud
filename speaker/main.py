"""Background speaker: keeps Kokoro loaded and plays text sent by the hotkey script.

Run with:  .venv\\Scripts\\pythonw.exe -m speaker.main   (from the repo folder)
"""

import logging
import sys
from pathlib import Path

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

log = logging.getLogger("read-aloud")


def main() -> None:
    logging.basicConfig(
        filename=ROOT / "read-aloud.log",
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        run()
    except Exception:
        log.exception("speaker crashed")
        sys.exit(1)


def run() -> None:
    import sounddevice as sd
    from kokoro_onnx import Kokoro

    from speaker.player import Player
    from speaker.server import PORT, make_server

    if not MODEL_FILE.exists() or not VOICES_FILE.exists():
        raise SystemExit("Model files missing: run  uv run python scripts/download_models.py")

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

    def callback(outdata, frames, time_info, status) -> None:
        outdata[:, 0] = player.read_frames(frames)

    server = make_server(player, PORT)
    with sd.OutputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=callback):
        log.info("listening on 127.0.0.1:%d with voice %s", PORT, VOICE)
        server.serve_forever()


if __name__ == "__main__":
    main()
