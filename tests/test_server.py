import threading
import urllib.error
import urllib.request

import numpy as np
import pytest

from speaker.player import Player
from speaker.server import CLIENT_HEADER, make_server


def fake_synth(sentence: str) -> np.ndarray:
    return np.full(len(sentence) * 10, 0.5, np.float32)


def request(port: int, path: str, body: str | None = None, header: bool = True) -> str:
    data = body.encode("utf-8") if body is not None else None
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data)
    if data is not None:
        req.add_header("Content-Type", "text/plain; charset=utf-8")
    if header:
        req.add_header(CLIENT_HEADER, "1")
    with urllib.request.urlopen(req, timeout=5) as resp:
        return resp.read().decode("utf-8")


@pytest.fixture
def serve():
    servers = []

    def start(player):
        server = make_server(player, 0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return server

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def test_health_and_toggle(serve):
    server = serve(Player(fake_synth, 24000))
    host, port = server.server_address[:2]
    assert host == "127.0.0.1"
    assert request(port, "/health") == "ok"
    assert request(port, "/toggle", "Hello.") == "started"
    assert request(port, "/toggle", "") == "paused"
    assert request(port, "/toggle", "") == "resumed"


def test_toggle_decodes_utf8(serve):
    player = Player(fake_synth, 24000)
    port = serve(player).server_address[1]
    assert request(port, "/toggle", "Café — naïve “quotes”.") == "started"
    assert player._text == "Café — naïve “quotes”."


def test_toggle_without_client_header_is_refused(serve):
    port = serve(Player(fake_synth, 24000)).server_address[1]
    with pytest.raises(urllib.error.HTTPError) as err:
        request(port, "/toggle", "Hello.", header=False)
    assert err.value.code == 403


def test_loading_until_player_is_set(serve):
    server = serve(None)
    port = server.server_address[1]
    assert request(port, "/health") == "loading"
    assert request(port, "/toggle", "Hello.") == "loading"
    server.player = Player(fake_synth, 24000)
    assert request(port, "/health") == "ok"
    assert request(port, "/toggle", "Hello.") == "started"


def test_second_server_on_same_port_fails(serve):
    port = serve(None).server_address[1]
    with pytest.raises(OSError):
        make_server(None, port)


def test_bad_content_length_is_400(serve):
    import http.client

    port = serve(Player(fake_synth, 24000)).server_address[1]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    conn.putrequest("POST", "/toggle")
    conn.putheader(CLIENT_HEADER, "1")
    conn.putheader("Content-Length", "abc")
    conn.endheaders()
    assert conn.getresponse().status == 400
