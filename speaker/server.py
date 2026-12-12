"""Tiny local HTTP API for the hotkey script. Listens on 127.0.0.1 only.

The server starts before the model is loaded (``player`` is None meanwhile),
so a second speaker fails to bind at once instead of loading a second model,
and the hotkey script can tell "loading" apart from "not running".
"""

import logging
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from speaker.player import Player

log = logging.getLogger("read-aloud.server")

HOST = "127.0.0.1"
PORT = 47321
MAX_BODY = 2_000_000  # bytes; far more than any selection worth reading
# Browsers cannot send a custom header cross-origin without a CORS preflight,
# which this server never approves, so web pages cannot drive the speaker.
CLIENT_HEADER = "X-Read-Aloud"


class SpeakerServer(ThreadingHTTPServer):
    allow_reuse_address = False  # Windows SO_REUSEADDR would let a 2nd speaker bind
    daemon_threads = True

    def __init__(self, address, handler, player: Player | None):
        self.player = player
        super().__init__(address, handler)

    def server_bind(self) -> None:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class Handler(BaseHTTPRequestHandler):
    server: SpeakerServer

    def _reply(self, code: int, body: str) -> None:
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        if self.path == "/health":
            self._reply(200, "ok" if self.server.player else "loading")
        else:
            self._reply(404, "not found")

    def do_POST(self) -> None:
        if self.path != "/toggle":
            self._reply(404, "not found")
            return
        if self.headers.get(CLIENT_HEADER) != "1":
            self._reply(403, "forbidden")
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self._reply(400, "bad length")
            return
        if length < 0:
            self._reply(400, "bad length")
            return
        if length > MAX_BODY:
            self._reply(413, "too large")
            return
        text = self.rfile.read(length).decode("utf-8", errors="replace")
        player = self.server.player
        if player is None:
            self._reply(200, "loading")
            return
        result = player.handle(text)
        log.info("toggle: %d chars -> %s", len(text), result)
        self._reply(200, result)

    def log_message(self, format: str, *args) -> None:  # keep the log quiet
        pass


def make_server(player: Player | None, port: int = PORT) -> SpeakerServer:
    return SpeakerServer((HOST, port), Handler, player)
