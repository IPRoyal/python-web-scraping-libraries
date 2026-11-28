"""A local proxy relay that adds proxy credentials for a browser.

Chrome's ``--proxy-server`` flag takes a host and port but no username or
password. The relay listens on 127.0.0.1 without a password and forwards each
connection to the upstream proxy with a Proxy-Authorization header, so
Selenium can use a proxy that needs credentials:

    with ProxyRelay("http://user:pass_country-us@geo.iproyal.com:12321") as relay:
        options.add_argument(f"--proxy-server={relay.url}")

It handles HTTPS (CONNECT tunnels) and plain HTTP. The upstream must be an
HTTP proxy. Only programs on this machine can reach the relay.
"""

from __future__ import annotations

import base64
import selectors
import socket
import threading
from typing import Optional
from urllib.parse import urlsplit

from proxy_config import ProxyConfigError, split_proxy_url

_MAX_HEAD = 64 * 1024
# Hop-by-hop headers the relay replaces: its own credentials go in, and plain
# HTTP requests are sent with Connection: close so each one gets the header.
_DROP_HEADERS = (b"proxy-authorization", b"proxy-connection", b"connection")


class ProxyRelay:
    def __init__(self, upstream_url: str, host: str = "127.0.0.1", port: int = 0, idle_timeout: float = 60) -> None:
        server, username, password = split_proxy_url(upstream_url)
        parts = urlsplit(server)
        if parts.scheme != "http":
            raise ProxyConfigError("the relay forwards to HTTP proxies only (not SOCKS5)")
        self.upstream = (parts.hostname, parts.port)
        self._auth = b""
        if username is not None:
            token = base64.b64encode(f"{username}:{password}".encode("utf-8"))
            self._auth = b"Proxy-Authorization: Basic " + token + b"\r\n"
        self.idle_timeout = idle_timeout
        self._listener = socket.create_server((host, port))
        self.host, self.port = self._listener.getsockname()[:2]
        self._thread: Optional[threading.Thread] = None
        self._running = False

    @property
    def url(self) -> str:
        """The address to give the browser, e.g. http://127.0.0.1:53124."""
        return f"http://{self.host}:{self.port}"

    def start(self) -> "ProxyRelay":
        self._running = True
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._running = False
        self._listener.close()

    def __enter__(self) -> "ProxyRelay":
        return self.start()

    def __exit__(self, *exc) -> None:
        self.stop()

    def _accept_loop(self) -> None:
        while self._running:
            try:
                client, _addr = self._listener.accept()
            except OSError:
                return
            threading.Thread(target=self._handle, args=(client,), daemon=True).start()

    def _rewrite_head(self, head: bytes) -> bytes:
        request_line, *header_lines = head.split(b"\r\n")
        is_connect = request_line.upper().startswith(b"CONNECT ")
        kept = [
            line
            for line in header_lines
            if line and line.split(b":", 1)[0].strip().lower() not in _DROP_HEADERS
        ]
        if not is_connect:
            kept.append(b"Connection: close")
        out = request_line + b"\r\n" + b"".join(line + b"\r\n" for line in kept)
        return out + self._auth + b"\r\n"

    def _handle(self, client: socket.socket) -> None:
        upstream = None
        try:
            client.settimeout(self.idle_timeout)
            buffer = b""
            while b"\r\n\r\n" not in buffer:
                chunk = client.recv(65536)
                if not chunk or len(buffer) > _MAX_HEAD:
                    return
                buffer += chunk
            head, _, rest = buffer.partition(b"\r\n\r\n")
            upstream = socket.create_connection(self.upstream, timeout=self.idle_timeout)
            upstream.sendall(self._rewrite_head(head) + rest)
            self._pipe(client, upstream)
        except OSError:
            pass
        finally:
            for sock in (client, upstream):
                if sock is not None:
                    try:
                        sock.close()
                    except OSError:
                        pass

    def _pipe(self, a: socket.socket, b: socket.socket) -> None:
        """Copy bytes both ways until one side closes or goes idle."""
        peer = {a: b, b: a}
        with selectors.DefaultSelector() as selector:
            selector.register(a, selectors.EVENT_READ)
            selector.register(b, selectors.EVENT_READ)
            while True:
                events = selector.select(timeout=self.idle_timeout)
                if not events:
                    return
                for key, _events in events:
                    data = key.fileobj.recv(65536)
                    if not data:
                        return
                    peer[key.fileobj].sendall(data)
