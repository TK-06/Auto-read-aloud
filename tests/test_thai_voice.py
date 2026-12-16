import io

import numpy as np
import pytest
import soundfile as sf

from speaker import thai_voice
from speaker.thai_voice import (
    decode_audio,
    load_niwat,
    load_pattara,
    percent,
    trim_silence,
    with_fallback,
)


def _audio_file(samples: np.ndarray, rate: int, fmt: str = "WAV") -> bytes:
    buf = io.BytesIO()
    sf.write(buf, samples, rate, format=fmt)
    return buf.getvalue()


def test_wav_is_converted_to_float_and_resampled():
    audio = decode_audio(_audio_file(np.full(1600, 0.5, np.float32), 16000), 24000)
    assert audio.dtype == np.float32
    assert len(audio) == 2400  # 0.1 s at 24 kHz
    assert np.allclose(audio, 0.5, atol=1e-3)


def test_stereo_is_mixed_to_mono():
    stereo = np.tile(np.array([0.5, 0.0], np.float32), (100, 1))
    audio = decode_audio(_audio_file(stereo, 24000), 24000)
    assert len(audio) == 100 and np.allclose(audio, 0.25, atol=1e-3)


def test_mp3_is_decoded():
    tone = 0.5 * np.sin(np.linspace(0, 2 * np.pi * 440, 24000)).astype(np.float32)
    audio = decode_audio(_audio_file(tone, 24000, "MP3"), 24000)
    assert abs(len(audio) - 24000) < 3000  # MP3 pads the ends a little
    assert np.abs(audio).max() > 0.3


@pytest.mark.parametrize("speed, expected", [(1.2, "+20%"), (1.0, "+0%"), (0.9, "-10%")])
def test_percent(speed, expected):
    assert percent(speed) == expected


def test_niwat_asks_for_the_chosen_speed_and_decodes_the_reply():
    asked = []

    def fetch(text, rate):
        asked.append((text, rate))
        return _audio_file(np.full(2400, 0.1, np.float32), 24000)

    audio = load_niwat(24000, 1.2, fetch=fetch)("สวัสดี")
    assert asked == [("สวัสดี", "+20%")]
    assert len(audio) == 2400 and audio.dtype == np.float32


def test_fallback_is_used_when_online_voice_fails_and_online_is_retried_later():
    now = [0.0]
    online_calls = []

    def online(text):
        online_calls.append(text)
        raise OSError("no internet")

    speak = with_fallback(online, lambda text: np.ones(3, np.float32), clock=lambda: now[0])
    assert len(speak("ก")) == 3
    now[0] = 10.0
    assert len(speak("ข")) == 3
    assert online_calls == ["ก"]  # not retried right away, so offline stays quick
    now[0] = thai_voice.RETRY_SECONDS + 1
    speak("ค")
    assert online_calls == ["ก", "ค"]


def test_online_voice_is_used_while_it_works():
    offline_calls = []
    speak = with_fallback(
        lambda text: np.ones(5, np.float32), lambda text: offline_calls.append(text)
    )
    assert len(speak("ก")) == 5 and offline_calls == []


def test_windows_thai_voice_speaks():
    speak = load_pattara(24000, 1.0)
    if speak is None:
        pytest.skip("no Thai voice installed in Windows")
    audio = speak("สวัสดีครับ")
    assert audio.dtype == np.float32
    assert len(audio) > 24000 * 0.3  # at least a fraction of a second
    assert np.abs(audio).max() > 0.05  # not silence


def test_windows_thai_voice_follows_speed():
    normal = load_pattara(24000, 1.0)
    if normal is None:
        pytest.skip("no Thai voice installed in Windows")
    text = "สวัสดีครับ นี่คือการทดสอบความเร็วของเสียงภาษาไทย"
    slow_length = len(normal(text))
    assert len(load_pattara(24000, 1.5)(text)) < slow_length * 0.85


def test_silence_around_a_thai_clip_is_trimmed():
    silence = np.zeros(24000, np.float32)
    voice = np.full(2400, 0.3, np.float32)
    trimmed = trim_silence(np.concatenate([silence, voice, silence]), 24000)
    margin = int(24000 * 0.05)
    assert len(trimmed) == len(voice) + 2 * margin


def test_a_silent_clip_trims_to_nothing():
    assert trim_silence(np.zeros(100, np.float32), 24000).size == 0
