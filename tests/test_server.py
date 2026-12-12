import threading
import urllib.request

import numpy as np

from speaker.player import Player
from speaker.server import make_server


def fake_synth(sentence: str) -> np.ndarray:
    return np.full(len(sentence) * 10, 0.5, np.float32)


def request(port: int, path: str, body: str | None = None) -> str:
    data = body.encode("utf-8") if body is not None else None
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data)
    if data is not None:
        req.add_header("Content-Type", "text/plain; charset=utf-8")
    with urllib.request.urlopen(req, timeout=5) as resp:
        return resp.read().decode("utf-8")


def test_health_and_toggle():
    server = make_server(Player(fake_synth, 24000), 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        host, port = server.server_address[:2]
        assert host == "127.0.0.1"
        assert request(port, "/health") == "ok"
        assert request(port, "/toggle", "Hello.") == "started"
        assert request(port, "/toggle", "") == "paused"
        assert request(port, "/toggle", "") == "resumed"
    finally:
        server.shutdown()
        server.server_close()


def test_toggle_decodes_utf8():
    player = Player(fake_synth, 24000)
    server = make_server(player, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        port = server.server_address[1]
        assert request(port, "/toggle", "Café — naïve “quotes”.") == "started"
        assert player._text == "Café — naïve “quotes”."
    finally:
        server.shutdown()
        server.server_close()
