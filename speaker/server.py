"""Tiny local HTTP API for the hotkey script. Listens on 127.0.0.1 only."""

import logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from speaker.player import Player

log = logging.getLogger("read-aloud.server")

HOST = "127.0.0.1"
PORT = 47321
MAX_BODY = 2_000_000  # bytes; far more than any selection worth reading


def make_server(player: Player, port: int = PORT) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def _reply(self, code: int, body: str) -> None:
            data = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            if self.path == "/health":
                self._reply(200, "ok")
            else:
                self._reply(404, "not found")

        def do_POST(self) -> None:
            if self.path != "/toggle":
                self._reply(404, "not found")
                return
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                self._reply(413, "too large")
                return
            text = self.rfile.read(length).decode("utf-8", errors="replace")
            result = player.handle(text)
            log.info("toggle: %d chars -> %s", len(text), result)
            self._reply(200, result)

        def log_message(self, format: str, *args) -> None:  # keep the log quiet
            pass

    return ThreadingHTTPServer((HOST, port), Handler)
