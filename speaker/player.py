"""Playback state for the read-aloud speaker.

One shortcut drives everything through ``Player.handle``:
idle + text -> start, playing -> pause, paused + same/empty text -> resume,
paused + new text -> start the new text, idle + nothing -> "empty".

Sentences are synthesized on a background thread; the audio callback pulls
samples with ``read_frames``.
"""

import collections
import logging
import queue
import threading
import time
from typing import Callable

import numpy as np

from speaker.textprep import clean_markdown, split_sentences

log = logging.getLogger(__name__)

AHEAD_SECONDS = 30  # synthesized audio kept ready ahead of playback


class Player:
    def __init__(self, synth: Callable[[str], np.ndarray], sample_rate: int):
        self.sample_rate = sample_rate
        self._synth = synth
        self._cond = threading.Condition()
        self._state = "idle"
        self._generation = 0
        self._text = ""
        self._chunks: collections.deque[np.ndarray] = collections.deque()
        self._offset = 0  # samples already played from self._chunks[0]
        self._pending = 0  # sentences of the current text not yet synthesized
        # Only for the log: when a new text was started, and since when playback
        # has been waiting for the next sentence.
        self._started_at: float | None = None
        self._dry_since: float | None = None
        self._jobs: queue.Queue[tuple[int, str]] = queue.Queue()
        threading.Thread(target=self._synth_loop, name="synth", daemon=True).start()

    @property
    def state(self) -> str:
        with self._cond:
            return self._state

    def handle(self, text: str) -> str:
        cleaned = clean_markdown(text or "")
        with self._cond:
            if self._state == "playing":
                self._state = "paused"
                self._started_at = self._dry_since = None  # a pause is not a wait
                return "paused"
            if self._state == "paused" and (not cleaned or cleaned == self._text):
                self._state = "playing"
                self._cond.notify_all()  # wake the synth thread
                return "resumed"
            if not cleaned:
                return "empty"
            self._start(cleaned)
            return "started"

    def _start(self, cleaned: str) -> None:
        # Caller holds self._cond.
        self._generation += 1
        self._chunks.clear()
        self._offset = 0
        self._started_at = time.monotonic()
        self._dry_since = None
        self._text = cleaned
        sentences = split_sentences(cleaned)
        self._pending = len(sentences)
        for sentence in sentences:
            self._jobs.put((self._generation, sentence))
        self._state = "playing"
        self._cond.notify_all()

    def read_frames(self, n: int) -> np.ndarray:
        out = np.zeros(n, np.float32)
        with self._cond:
            if self._state != "playing":
                return out
            filled = 0
            while filled < n and self._chunks:
                head = self._chunks[0]
                take = min(n - filled, len(head) - self._offset)
                out[filled:filled + take] = head[self._offset:self._offset + take]
                filled += take
                self._offset += take
                if self._offset >= len(head):
                    self._chunks.popleft()
                    self._offset = 0
            if self._buffered_seconds() < AHEAD_SECONDS:
                self._cond.notify_all()  # room for the synth thread
            if (filled < n and not self._chunks and self._pending > 0
                    and self._started_at is None and self._dry_since is None):
                self._dry_since = time.monotonic()  # logged later, not in the audio callback
            if not self._chunks and self._pending == 0:
                self._state = "idle"
                self._text = ""
        return out

    def _buffered_seconds(self) -> float:
        # Caller holds self._cond.
        return (sum(map(len, self._chunks)) - self._offset) / self.sample_rate

    def wait_synth_idle(self, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        with self._cond:
            while self._pending > 0:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._cond.wait(remaining)
            return True

    def _synth_loop(self) -> None:
        while True:
            generation, sentence = self._jobs.get()
            with self._cond:
                # Stay a limited time ahead of playback, and do no work while
                # paused, so long selections do not fill memory or CPU. Counting
                # sentences instead ran dry after a few short lines.
                while generation == self._generation and (
                    self._state == "paused" or self._buffered_seconds() >= AHEAD_SECONDS
                ):
                    self._cond.wait()
                if generation != self._generation:
                    continue  # text was replaced; drop stale work
            try:
                audio = np.asarray(self._synth(sentence), dtype=np.float32).reshape(-1)
            except Exception:
                log.exception("synthesis failed for %r", sentence)
                audio = None
            with self._cond:
                if generation != self._generation:
                    continue
                message = None
                if audio is not None and audio.size:
                    self._chunks.append(audio)
                    now = time.monotonic()
                    if self._started_at is not None:
                        message = ("first audio after %.1f s", now - self._started_at)
                    elif self._dry_since is not None:
                        message = ("ran out of audio; waited %.1f s", now - self._dry_since)
                    self._started_at = self._dry_since = None
                self._pending -= 1
                self._cond.notify_all()
            if message:
                log.info(*message)
