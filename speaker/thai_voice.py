"""Thai speech. Kokoro has no Thai voice, so Thai text goes to a Microsoft voice:
Niwat online (sent to Microsoft's servers), or Pattara, the offline voice built
into Windows, when Niwat cannot be reached."""

import asyncio
import io
import logging
import threading
import time
from typing import Callable

import edge_tts
import numpy as np
import soundfile as sf

log = logging.getLogger(__name__)

NIWAT = "th-TH-NiwatNeural"
NIWAT_TIMEOUT_SECONDS = 10.0  # the first request can take 5 s
RETRY_SECONDS = 60.0  # after a failure, stay on the offline voice this long
# Loudness corrections so the Thai voices match Puck.
NIWAT_GAIN = 1.3
PATTARA_GAIN = 1.4

Speak = Callable[[str], np.ndarray]


def percent(speed: float) -> str:
    """1.2 -> "+20%", the form the online voice takes its speed in."""
    return f"{round((speed - 1) * 100):+d}%"


def decode_audio(data: bytes, rate: int) -> np.ndarray:
    """Decode WAV or MP3 bytes to mono float32 samples at ``rate``."""
    audio, src_rate = sf.read(io.BytesIO(data), dtype="float32", always_2d=True)
    audio = audio.mean(axis=1)
    if src_rate != rate and audio.size:
        count = round(audio.size * rate / src_rate)
        positions = np.linspace(0, audio.size - 1, count)
        audio = np.interp(positions, np.arange(audio.size), audio)
    return np.asarray(audio, np.float32)


def trim_silence(audio: np.ndarray, rate: int) -> np.ndarray:
    """Cut the silence both voices pad their clips with (up to 1.5 s), which
    would be heard as a stall wherever Thai meets English."""
    loud = np.flatnonzero(np.abs(audio) > 0.01)
    if not loud.size:
        return audio[:0]
    margin = int(rate * 0.05)
    return audio[max(loud[0] - margin, 0):loud[-1] + 1 + margin]


def _fetch_niwat(text: str, rate: str) -> bytes:
    async def download() -> bytes:
        data = bytearray()
        async for chunk in edge_tts.Communicate(text, NIWAT, rate=rate).stream():
            if chunk["type"] == "audio":
                data += chunk["data"]
        return bytes(data)

    return asyncio.run(asyncio.wait_for(download(), NIWAT_TIMEOUT_SECONDS))


def load_niwat(rate: int, speed: float, fetch: Callable[[str, str], bytes] = _fetch_niwat) -> Speak:
    def speak(text: str) -> np.ndarray:
        return trim_silence(decode_audio(fetch(text, percent(speed)), rate), rate) * NIWAT_GAIN

    return speak


def load_pattara(rate: int, speed: float) -> Speak | None:
    """Return the offline Windows Thai voice, or None if Windows has none."""
    try:
        from winrt.windows.media.speechsynthesis import SpeechSynthesizer
        from winrt.windows.storage.streams import DataReader
    except ImportError:
        log.warning("Windows speech packages missing; no offline Thai voice")
        return None

    voices = [v for v in SpeechSynthesizer.all_voices if v.language.lower().startswith("th")]
    if not voices:
        log.warning("no Thai voice installed in Windows; no offline Thai voice")
        return None
    synthesizer = SpeechSynthesizer()
    synthesizer.voice = voices[0]
    synthesizer.options.speaking_rate = speed

    async def wav_bytes(text: str) -> bytes:
        stream = await synthesizer.synthesize_text_to_stream_async(text)
        reader = DataReader(stream.get_input_stream_at(0))
        await reader.load_async(stream.size)
        return bytes(memoryview(reader.read_buffer(stream.size)))

    one_at_a_time = threading.Lock()  # one synthesizer, several Thai parts

    def speak(text: str) -> np.ndarray:
        with one_at_a_time:
            data = asyncio.run(wav_bytes(text))
        return trim_silence(decode_audio(data, rate), rate) * PATTARA_GAIN

    log.info("offline Thai voice: %s", voices[0].display_name)
    return speak


def with_fallback(
    online: Speak, offline: Speak | None, clock: Callable[[], float] = time.monotonic
) -> Speak:
    """Speak with ``online``; if it fails, use ``offline`` and leave the online
    voice alone for a while, so having no internet does not delay every sentence."""
    failed_at: float | None = None

    def speak(text: str) -> np.ndarray:
        nonlocal failed_at
        if failed_at is None or clock() - failed_at >= RETRY_SECONDS:
            try:
                audio = online(text)
                failed_at = None
                return audio
            except Exception as error:
                failed_at = clock()
                log.warning("online Thai voice failed (%s)", type(error).__name__)
        if offline is None:
            return np.zeros(0, np.float32)
        return offline(text)

    return speak


def load_thai_voice(rate: int, speed: float) -> Speak:
    """Niwat, falling back to Pattara."""
    log.info("Thai voice: %s (online)", NIWAT)
    return with_fallback(load_niwat(rate, speed), load_pattara(rate, speed))
