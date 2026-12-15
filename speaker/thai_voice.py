"""Thai speech. Kokoro has no Thai voice, so Thai text goes to the Thai voice
built into Windows (Microsoft Pattara), which also works offline."""

import asyncio
import io
import logging
import wave
from typing import Callable

import numpy as np

log = logging.getLogger(__name__)

# Pattara comes out about 3 dB quieter than Kokoro; boost it to match.
THAI_GAIN = 1.4


def wav_to_float(data: bytes, rate: int) -> np.ndarray:
    """Decode 16-bit PCM WAV bytes to mono float32 samples at ``rate``."""
    with wave.open(io.BytesIO(data)) as w:
        if w.getsampwidth() != 2:
            raise ValueError(f"expected 16-bit audio, got {8 * w.getsampwidth()}-bit")
        src_rate, channels = w.getframerate(), w.getnchannels()
        frames = w.readframes(w.getnframes())
    audio = np.frombuffer(frames, "<i2").astype(np.float32) / 32768.0
    audio = audio.reshape(-1, channels).mean(axis=1)
    if src_rate != rate and audio.size:
        count = round(audio.size * rate / src_rate)
        positions = np.linspace(0, audio.size - 1, count)
        audio = np.interp(positions, np.arange(audio.size), audio)
    return audio.astype(np.float32)


def load_thai_voice(rate: int) -> Callable[[str], np.ndarray] | None:
    """Return a function that speaks Thai text, or None if Windows has no Thai voice."""
    try:
        from winrt.windows.media.speechsynthesis import SpeechSynthesizer
        from winrt.windows.storage.streams import DataReader
    except ImportError:
        log.warning("Windows speech packages missing; Thai text will be skipped")
        return None

    voices = [v for v in SpeechSynthesizer.all_voices if v.language.lower().startswith("th")]
    if not voices:
        log.warning("no Thai voice installed in Windows; Thai text will be skipped")
        return None
    synthesizer = SpeechSynthesizer()
    synthesizer.voice = voices[0]

    async def wav_bytes(text: str) -> bytes:
        stream = await synthesizer.synthesize_text_to_stream_async(text)
        reader = DataReader(stream.get_input_stream_at(0))
        await reader.load_async(stream.size)
        return bytes(memoryview(reader.read_buffer(stream.size)))

    def speak(text: str) -> np.ndarray:
        return wav_to_float(asyncio.run(wav_bytes(text)), rate) * THAI_GAIN

    log.info("Thai voice: %s", voices[0].display_name)
    return speak
