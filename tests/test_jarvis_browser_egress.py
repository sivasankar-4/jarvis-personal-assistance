"""Local transport regressions. Only the injected fixture policy allows loopback."""
import asyncio
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
from pathlib import Path
import socket
import ssl
import threading

import pytest

from jarvis_browser_egress import fetch_pinned
from jarvis_browser_policy import JavaScriptPolicy


# Self-signed end-entity certificate and disposable key for this local fixture.
TEST_PEM = Path(__file__).parent / "fixtures" / "egress-test-only.pem"


@pytest.fixture
def tls_site(request):
    ip = getattr(request, "param", "127.0.0.1")
    family = socket.AF_INET6 if ":" in ip else socket.AF_INET
    requests = []
    server_names = []

    class Server(ThreadingHTTPServer):
        address_family = family

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            requests.append((self.headers.get("Host"), self.path))
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(TEST_PEM)
    context.set_servername_callback(lambda _sock, name, _ctx: server_names.append(name))
    with Server((ip, 0), Handler) as server:
        server.socket = context.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield ip, server.server_port, requests, server_names
        finally:
            server.shutdown()
            thread.join(3)


def answer(ip, port):
    if ipaddress.ip_address(ip).version == 6:
        return (socket.AF_INET6, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, port, 0, 0))
    return (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, port))


async def fetch(host, port, *, allow_loopback=True):
    origin = f"https://{host}:{port}"
    policy = JavaScriptPolicy(frozenset([origin]), allow_loopback=allow_loopback)
    return await fetch_pinned(url=origin + "/asset", method="GET", resource="fetch",
                              policy=policy, granted=policy.origins,
                              check_active=lambda: None, timeout=3)


@pytest.mark.parametrize("tls_site", ["127.0.0.1", "::1"], indirect=True)
def test_one_resolution_per_fetch_pins_peer_and_verifies_original_hostname(monkeypatch, tls_site):
    ip, port, requests, server_names = tls_site
    context = ssl.create_default_context(cafile=str(TEST_PEM))
    monkeypatch.setattr(ssl, "create_default_context", lambda: context)
    resolutions = []

    async def scenario():
        loop = asyncio.get_running_loop()

        async def resolve(name, requested_port, **_kwargs):
            resolutions.append((name, requested_port))
            # A subsequent resolution belongs to the next request. It must be
            # validated again before connecting or sending another HTTP request.
            return [answer(ip if len(resolutions) == 1 else "192.168.1.20", port)]

        monkeypatch.setattr(loop, "getaddrinfo", resolve)
        status, _, body = await fetch("fixture.test", port)
        assert (status, body) == (200, b"{}")
        assert resolutions == [("fixture.test", port)]
        with pytest.raises(ValueError):
            await fetch("fixture.test", port)

    asyncio.run(scenario())
    assert resolutions == [("fixture.test", port)] * 2
    assert requests == [(f"fixture.test:{port}", "/asset")]
    assert server_names == ["fixture.test"]


@pytest.mark.parametrize("host,trust_fixture", [("mismatch.test", True), ("fixture.test", False)])
def test_tls_validation_precedes_http(monkeypatch, tls_site, host, trust_fixture):
    ip, port, requests, server_names = tls_site
    if trust_fixture:
        context = ssl.create_default_context(cafile=str(TEST_PEM))
        monkeypatch.setattr(ssl, "create_default_context", lambda: context)

    async def scenario():
        async def resolve(name, requested_port, **_kwargs):
            assert (name, requested_port) == (host, port)
            return [answer(ip, port)]
        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)
        with pytest.raises(ssl.SSLCertVerificationError):
            await fetch(host, port)

    asyncio.run(scenario())
    assert server_names == [host]
    assert requests == []


@pytest.mark.parametrize("reported_peer", [None, ("127.0.0.2", 443), ("127.0.0.1", 0)])
def test_peer_must_match_before_http(monkeypatch, tls_site, reported_peer):
    ip, port, requests, server_names = tls_site
    context = ssl.create_default_context(cafile=str(TEST_PEM))
    monkeypatch.setattr(ssl, "create_default_context", lambda: context)
    async def scenario():
        async def resolve(*_args, **_kwargs):
            return [answer(ip, port)]
        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)
        monkeypatch.setattr(socket.socket, "getpeername", lambda _sock: reported_peer)
        with pytest.raises((ValueError, OSError)):
            await fetch("fixture.test", port)
    asyncio.run(scenario())
    assert requests == []
    assert server_names == []


@pytest.mark.parametrize("ip", [
    "0.0.0.0", "127.0.0.1", "10.0.1.1", "169.254.2.1", "100.64.0.1",
    "192.0.2.7", "224.0.0.1", "240.0.0.1", "::", "::1", "fe80::2", "fd00::1",
    "ff02::1", "2001:db8::1", "::ffff:127.0.0.1", "2002:7f00:1::1",
])
def test_rejects_entire_mixed_dns_result_before_connect(monkeypatch, ip):
    async def scenario():
        loop = asyncio.get_running_loop()
        async def resolve(*_args, **_kwargs):
            return [answer("8.8.8.8", 443), answer(ip, 443)]
        async def forbidden_connect(*_args, **_kwargs):
            pytest.fail("Attempted a connection with a prohibited DNS answer")
        monkeypatch.setattr(loop, "getaddrinfo", resolve)
        monkeypatch.setattr(loop, "sock_connect", forbidden_connect)
        with pytest.raises(ValueError):
            await fetch("fixture.test", 443, allow_loopback=False)
    asyncio.run(scenario())
