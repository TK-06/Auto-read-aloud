import io
import wave

import numpy as np
import pytest

from speaker.thai_voice import load_thai_voice, wav_to_float


def _wav(samples: np.ndarray, rate: int, channels: int = 1) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(samples.astype("<i2").tobytes())
    return buf.getvalue()


def test_wav_is_converted_to_float_and_resampled():
    audio = wav_to_float(_wav(np.full(1600, 16384), 16000), 24000)
    assert audio.dtype == np.float32
    assert len(audio) == 2400  # 0.1 s at 24 kHz
    assert np.allclose(audio, 0.5)


def test_stereo_wav_is_mixed_to_mono():
    left_right = np.tile([16384, 0], 100)  # 100 stereo frames
    audio = wav_to_float(_wav(left_right, 24000, channels=2), 24000)
    assert len(audio) == 100 and np.allclose(audio, 0.25)


def test_windows_thai_voice_speaks():
    speak = load_thai_voice(24000)
    if speak is None:
        pytest.skip("no Thai voice installed in Windows")
    audio = speak("สวัสดีครับ")
    assert audio.dtype == np.float32
    assert len(audio) > 24000 * 0.3  # at least a fraction of a second
    assert np.abs(audio).max() > 0.05  # not silence
