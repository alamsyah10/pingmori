import socket

import pytest

from pingmori.security import parse_target, public_ip


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "http://user:pass@example.com",
        "http://example.com:8080",
        "https://example.com/#x",
        "http://a\\b",
        "http://x\r\n",
    ],
)
def test_bad_urls(url):
    with pytest.raises(ValueError):
        parse_target(url)


@pytest.mark.parametrize(
    "ip",
    [
        "127.0.0.1",
        "10.0.0.1",
        "169.254.169.254",
        "::1",
        "::ffff:127.0.0.1",
        "224.0.0.1",
        "100.64.0.1",
    ],
)
def test_blocked_ips(monkeypatch, ip):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **kw: [(0, 0, 0, "", (ip, 80))])
    with pytest.raises(ValueError):
        public_ip("example.com", 80)


def test_public_ip(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **kw: [(0, 0, 0, "", ("8.8.8.8", 80))])
    assert public_ip("example.com", 80) == "8.8.8.8"
