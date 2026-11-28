"""The local relay adds the upstream proxy's credentials (used for Selenium)."""

import socket

import pytest
import requests

from conftest import PASSWORD, START_URL, USERNAME
from proxy_config import ProxyConfigError
from proxy_relay import ProxyRelay


def test_plain_http_goes_upstream_with_credentials(mock_proxy, proxy_url):
    with ProxyRelay(proxy_url) as relay:
        # The client talks to the relay without any credentials.
        response = requests.get(START_URL, proxies={"http": relay.url}, timeout=10)
    assert response.status_code == 200
    assert b"A Light in the Attic" in response.content
    assert mock_proxy.seen[0]["username"] == USERNAME
    assert mock_proxy.seen[0]["password"] == PASSWORD
    assert mock_proxy.challenges == 0


def test_connect_tunnel_carries_credentials_and_bytes(mock_proxy, proxy_url):
    with ProxyRelay(proxy_url) as relay:
        with socket.create_connection((relay.host, relay.port), timeout=10) as sock:
            sock.sendall(b"CONNECT echo.test:443 HTTP/1.1\r\nHost: echo.test:443\r\n\r\n")
            reply = b""
            while b"\r\n\r\n" not in reply:
                reply += sock.recv(4096)
            assert reply.startswith(b"HTTP/1.1 200")
            sock.sendall(b"hello through the tunnel")
            assert sock.recv(4096) == b"hello through the tunnel"
    assert mock_proxy.seen[0]["method"] == "CONNECT"
    assert mock_proxy.seen[0]["username"] == USERNAME
    assert mock_proxy.seen[0]["password"] == PASSWORD


def test_client_credentials_are_replaced(mock_proxy, proxy_url):
    with ProxyRelay(proxy_url) as relay:
        stale = relay.url.replace("http://", "http://someone:else@")
        requests.get(START_URL, proxies={"http": stale}, timeout=10)
    assert mock_proxy.seen[0]["username"] == USERNAME


def test_upstream_without_credentials(mock_proxy):
    with ProxyRelay(mock_proxy.url()) as relay:
        response = requests.get(START_URL, proxies={"http": relay.url}, timeout=10)
    assert response.status_code == 407


def test_socks5_upstream_is_refused():
    with pytest.raises(ProxyConfigError, match="HTTP proxies only"):
        ProxyRelay("socks5://user:pass@geo.iproyal.com:32325")
