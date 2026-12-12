import logging

import pytest

from speaker import main as speaker_main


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
