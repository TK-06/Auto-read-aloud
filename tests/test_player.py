import logging
import time

import numpy as np

from speaker.player import Player

RATE = 24000


def fake_synth(sentence: str) -> np.ndarray:
    return np.full(len(sentence) * 10, 0.5, np.float32)


def drain(player: Player, block: int = 64, limit: int = 100_000) -> np.ndarray:
    """Read frames until the player goes idle; return everything read."""
    chunks = []
    for _ in range(limit):
        if player.state == "idle":
            break
        frames = player.read_frames(block)
        if not frames.any():
            time.sleep(0.001)  # synth thread is still preparing the next sentence
        chunks.append(frames)
    return np.concatenate(chunks) if chunks else np.zeros(0, np.float32)


def test_idle_empty_returns_empty():
    p = Player(fake_synth, RATE)
    assert p.handle("") == "empty"
    assert p.state == "idle"


def test_start_then_pause_then_resume():
    p = Player(fake_synth, RATE)
    assert p.handle("Hello. World.") == "started"
    assert p.wait_synth_idle(2)
    assert np.any(p.read_frames(10))
    assert p.handle("") == "paused"
    assert p.state == "paused"
    assert not np.any(p.read_frames(10))
    assert p.handle("Hello. World.") == "resumed"
    assert np.any(p.read_frames(10))


def test_paused_new_text_restarts():
    p = Player(fake_synth, RATE)
    p.handle("Hello.")
    p.wait_synth_idle(2)
    p.handle("")
    assert p.handle("Different.") == "started"
    assert p.state == "playing"


def test_replace_drops_old_audio():
    def synth(sentence: str) -> np.ndarray:
        value = 0.5 if "old" in sentence else 0.9
        return np.full(len(sentence) * 10, value, np.float32)

    p = Player(synth, RATE)
    p.handle("old one. old two.")
    p.handle("")
    p.handle("new.")
    assert p.wait_synth_idle(2)
    audio = drain(p)
    assert audio.size
    assert np.all(audio[audio != 0] == np.float32(0.9))


def test_finishes_to_idle():
    p = Player(fake_synth, RATE)
    p.handle("Hi.")
    assert p.wait_synth_idle(2)
    audio = drain(p)
    assert p.state == "idle"
    assert np.count_nonzero(audio) == len("Hi.") * 10


def _seconds_synth(calls: list, seconds: float):
    def synth(sentence: str) -> np.ndarray:
        calls.append(sentence)
        return np.full(int(RATE * seconds), 0.5, np.float32)

    return synth


def _numbered(count: int) -> str:
    return " ".join(f"Sentence {i}." for i in range(count))


def test_synthesis_stays_about_30_seconds_ahead():
    calls = []
    p = Player(_seconds_synth(calls, 10), RATE)
    p.handle(_numbered(20))
    time.sleep(0.5)  # nothing is reading audio
    assert len(calls) == 3
    drain(p, block=RATE)
    assert len(calls) == 20


def test_short_sentences_are_all_prepared_ahead():
    calls = []
    p = Player(_seconds_synth(calls, 1), RATE)
    p.handle(_numbered(20))  # 20 s of audio: all of it fits in the buffer
    assert p.wait_synth_idle(2)
    assert len(calls) == 20


def test_synthesis_restarts_before_a_long_clip_ends():
    calls = []
    p = Player(_seconds_synth(calls, 40), RATE)
    p.handle(_numbered(3))
    time.sleep(0.3)
    assert len(calls) == 1
    p.read_frames(15 * RATE)  # 25 s of the first clip are left
    time.sleep(0.3)
    assert len(calls) == 2


def test_no_synthesis_while_paused():
    calls = []
    p = Player(_seconds_synth(calls, 10), RATE)
    p.handle(_numbered(6))
    p.handle("")  # pause straight away
    time.sleep(0.3)
    paused_calls = len(calls)
    time.sleep(0.3)
    assert len(calls) == paused_calls <= 3


def test_running_out_of_audio_is_logged_without_the_text(caplog):
    def synth(sentence: str) -> np.ndarray:
        if "Secret" in sentence:
            time.sleep(0.3)
        return np.full(100, 0.5, np.float32)

    caplog.set_level(logging.INFO)
    p = Player(synth, RATE)
    p.handle("One. Secret two.")
    drain(p)
    assert "first audio after" in caplog.text
    assert "ran out of audio" in caplog.text
    assert "Secret" not in caplog.text


def test_no_dry_log_when_audio_is_ready_in_time(caplog):
    caplog.set_level(logging.INFO)
    p = Player(fake_synth, RATE)
    p.handle("One. Two.")
    assert p.wait_synth_idle(2)
    drain(p)
    assert "ran out of audio" not in caplog.text


def test_markdown_only_text_is_empty():
    p = Player(fake_synth, RATE)
    assert p.handle("```\n```") == "empty"
