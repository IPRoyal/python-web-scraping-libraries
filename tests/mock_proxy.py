"""A tiny local HTTP proxy for offline tests.

It answers plain-HTTP proxy requests itself (it never connects anywhere) and
asks for credentials with a 407 when they're missing. For URLs it has a page
for (the captured books.toscrape.com pages), it sends that page with the same
Content-Type the real site sends. For any other URL it echoes what it received
as JSON, so tests can check the client's proxy settings.

CONNECT (how clients reach HTTPS sites) gets the same 407 without
credentials. With credentials, ``CONNECT echo.test:443`` opens a tunnel that
sends back whatever it receives, and any other CONNECT gets a 502. So the
scraping tests use plain-HTTP URLs, and the relay tests use echo.test.
"""

from __future__ import annotations

import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Dict, Optional


class _Handler(BaseHTTPRequestHandler):
    server_version = "MockProxy/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # keep test output quiet
        pass

    def _authenticate(self) -> bool:
        """Record the request and return True, or send a 407 and return False."""
        auth = self.headers.get("Proxy-Authorization")
        if self.server.require_auth and not auth:
            with self.server.lock:
                self.server.challenges += 1
            self.send_response(407)
            self.send_header("Proxy-Authenticate", 'Basic realm="mock"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return False
        username = password = None
        if auth:
            scheme, _, encoded = auth.partition(" ")
            decoded = base64.b64decode(encoded).decode("utf-8") if scheme == "Basic" else ""
            username, _, password = decoded.partition(":")
        record = {"method": self.command, "url": self.path, "username": username, "password": password}
        with self.server.lock:
            self.server.seen.append(record)
        self._record = record
        return True

    def do_CONNECT(self):
        if not self._authenticate():
            return
        if self.path != "echo.test:443":
            self._send(502, b"", "text/plain")
            return
        self.send_response(200, "Connection established")
        self.end_headers()
        self.close_connection = True
        while True:
            data = self.connection.recv(65536)
            if not data:
                break
            self.connection.sendall(data)

    def do_GET(self):
        if not self._authenticate():
            return
        record = self._record

        if self.server.fail_with:
            self._send(self.server.fail_with, b"", "text/plain")
        elif self.path in self.server.pages:
            # The real site sends "text/html" with no charset.
            self._send(200, self.server.pages[self.path], "text/html")
        else:
            self._send(200, json.dumps(record).encode(), "application/json")

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class MockProxy:
    def __init__(
        self,
        pages: Optional[Dict[str, bytes]] = None,
        *,
        require_auth: bool = True,
        fail_with: Optional[int] = None,
    ) -> None:
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.server.daemon_threads = True
        self.server.seen = []
        self.server.lock = threading.Lock()
        self.server.pages = dict(pages or {})
        self.server.require_auth = require_auth
        self.server.fail_with = fail_with
        self.server.challenges = 0
        self.port = self.server.server_address[1]
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def seen(self) -> list:
        return self.server.seen

    @property
    def challenges(self) -> int:
        """How many requests got a 407 because they had no credentials."""
        return self.server.challenges

    def urls_seen(self) -> list:
        return [record["url"] for record in self.seen]

    def url(self, username: Optional[str] = None, password: Optional[str] = None) -> str:
        if username is None:
            return f"http://127.0.0.1:{self.port}"
        return f"http://{username}:{password}@127.0.0.1:{self.port}"

    def __enter__(self) -> "MockProxy":
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self.server.shutdown()
        self.server.server_close()
