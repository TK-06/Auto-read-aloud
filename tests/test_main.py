import ctypes
import logging
import sys
import threading

import numpy as np
import pytest

from speaker import main as speaker_main


def _recorder(calls, lang, value, length):
    def speak(text):
        calls.append((lang, text))
        return np.full(length, value, np.float32)

    return speak


def test_synth_sends_thai_and_english_to_their_own_voices():
    calls = []
    synth = speaker_main.make_synth(
        _recorder(calls, "en", 0.5, 10), _recorder(calls, "th", 0.25, 5), gap_samples=3
    )
    audio = synth("ผมใช้ Claude ทุกวัน")
    assert sorted(calls) == sorted([("th", "ผมใช้"), ("en", "Claude"), ("th", "ทุกวัน")])
    assert len(audio) == 5 + 10 + 5 + 3
    assert (audio[:5] == 0.25).all() and (audio[5:15] == 0.5).all()  # spoken in order
    assert (audio[15:20] == 0.25).all()
    assert not audio[-3:].any()  # silence gap at the end


def test_synth_limits_loud_audio():
    synth = speaker_main.make_synth(
        _recorder([], "en", 2.0, 10), None, gap_samples=0
    )
    assert np.abs(synth("Loud")).max() <= 0.95 + 1e-6


def test_synth_skips_thai_when_windows_has_no_thai_voice():
    calls = []
    synth = speaker_main.make_synth(_recorder(calls, "en", 0.5, 10), None, gap_samples=3)
    assert calls == [] and synth("สวัสดี").size == 0
    synth("สวัสดี Claude")
    assert calls == [("en", "Claude")]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_run_at_full_speed_turns_off_windows_throttling():
    assert speaker_main.run_at_full_speed() is True

    class State(ctypes.Structure):
        _fields_ = [("Version", ctypes.c_ulong), ("ControlMask", ctypes.c_ulong), ("StateMask", ctypes.c_ulong)]

    k32 = ctypes.WinDLL("kernel32")
    k32.GetCurrentProcess.restype = ctypes.c_void_p
    k32.GetProcessInformation.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong]
    k32.GetPriorityClass.argtypes = [ctypes.c_void_p]
    process = k32.GetCurrentProcess()
    state = State(1, 0, 0)
    assert k32.GetProcessInformation(process, 4, ctypes.byref(state), ctypes.sizeof(state))
    assert state.ControlMask & 1 and not state.StateMask & 1  # speed throttling off
    assert k32.GetPriorityClass(process) == 0x8000  # above normal


def test_missing_model_is_logged(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(speaker_main, "MODEL_FILE", tmp_path / "missing.onnx")
    caplog.set_level(logging.INFO)
    with pytest.raises(SystemExit):
        speaker_main.main()
    assert "Model files missing" in caplog.text


class FakeStream:
    def __init__(self):
        self.active = True
        self.closed = False

    def close(self):
        self.closed = True


def test_audio_output_reopens_dead_stream():
    made = []

    def factory(callback):
        made.append(FakeStream())
        return made[-1]

    out = speaker_main.AudioOutput(lambda n: None, lambda: "idle", factory, clock=lambda: 0.0)
    assert len(made) == 1
    out.check()
    assert len(made) == 1  # healthy: nothing happens
    made[0].active = False
    out.check()
    assert len(made) == 2 and made[0].closed


def test_audio_output_reopens_stalled_stream_while_playing():
    made = []
    now = [0.0]

    def factory(callback):
        made.append(FakeStream())
        return made[-1]

    state = ["playing"]
    out = speaker_main.AudioOutput(lambda n: None, lambda: state[0], factory, clock=lambda: now[0])
    now[0] = 1.0
    out.check()
    assert len(made) == 1  # within the 2 s grace period
    now[0] = 3.5
    out.check()
    assert len(made) == 2  # no callback for > 2 s while playing
    state[0] = "paused"
    now[0] = 10.0
    out.check()
    assert len(made) == 2  # paused streams are not "stalled"


def test_thai_parts_of_a_sentence_are_fetched_at_the_same_time():
    together = threading.Barrier(3, timeout=2)  # breaks unless all 3 are in flight

    def thai(text):
        together.wait()
        return np.full(len(text), 0.25, np.float32)

    synth = speaker_main.make_synth(_recorder([], "en", 0.5, 10), thai, gap_samples=0)
    audio = synth("ก Claude ขข Python คคค")
    assert len(audio) == 1 + 10 + 2 + 10 + 3


def test_stall_log_says_how_long_and_reports_glitches(caplog):
    now = [0.0]
    callbacks = []

    def factory(callback):
        callbacks.append(callback)
        return FakeStream()

    out = speaker_main.AudioOutput(
        lambda n: np.zeros(n, np.float32), lambda: "playing", factory, clock=lambda: now[0]
    )
    callbacks[0](np.zeros((4, 1), np.float32), 4, None, "output underflow")
    now[0] = 2.5
    out.check()
    assert "output underflow" in caplog.text
    assert "no callback for 2.5 s" in caplog.text
