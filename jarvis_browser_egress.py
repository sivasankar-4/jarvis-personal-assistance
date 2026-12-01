"""Anonymous, single-request HTTP over a freshly validated numeric TCP socket."""

import asyncio
import ipaddress
import socket
import ssl
from urllib.parse import urlsplit

import h11


MAX_BODY = 8 * 1024 * 1024
_RESPONSE_HEADERS = {
    "content-type", "content-security-policy", "permissions-policy",
    "cross-origin-opener-policy", "cross-origin-resource-policy",
    "cross-origin-embedder-policy", "access-control-allow-origin",
    "x-frame-options",
}


def _verify_peer(peer, address, port):
    if (not peer or len(peer) not in (2, 4) or peer[1] != port
            or (len(peer) == 4 and peer[3] != 0)
            or ipaddress.ip_address(peer[0]) != ipaddress.ip_address(address)):
        raise ValueError("Connected peer does not match the approved destination")


async def _connect(host, port, policy, check_active):
    loop = asyncio.get_running_loop()
    records = await loop.getaddrinfo(host, port, family=socket.AF_UNSPEC,
                                     type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
    candidates = []
    for family, kind, proto, _, endpoint in records:
        address = ipaddress.ip_address(endpoint[0])
        expected_family = socket.AF_INET6 if address.version == 6 else socket.AF_INET
        if (family != expected_family or kind != socket.SOCK_STREAM
                or proto != socket.IPPROTO_TCP or endpoint[1] != port
                or (family == socket.AF_INET6 and endpoint[2:] != (0, 0))
                or not policy.address_allowed(str(address))):
            raise ValueError("Invalid or prohibited DNS answer")
        candidates.append((family, address))
    if not candidates:
        raise ValueError("No approved address")

    for family, address in candidates:
        check_active()
        sock = socket.socket(family, socket.SOCK_STREAM)
        try:
            sock.setblocking(False)
            # Only a canonical numeric address reaches the OS connect call.
            endpoint = (str(address), port, 0, 0) if family == socket.AF_INET6 else (str(address), port)
            await loop.sock_connect(sock, endpoint)
            _verify_peer(sock.getpeername(), address, port)
        except OSError:
            sock.close()
            continue
        except BaseException:
            sock.close()
            raise
        return sock, address
    raise ConnectionError("Approved destinations could not be reached")


def _headers(event, resource, policy):
    values = {}
    for key, value in event.headers:
        key, value = key.decode("ascii"), value.decode("latin1")
        if key in values:
            if key == "content-security-policy":
                value = values[key] + ", " + value
            elif key in _RESPONSE_HEADERS or key in {"content-encoding", "content-disposition"}:
                raise ValueError("Ambiguous response header")
        values[key] = value
    if (values.get("content-encoding", "identity").lower() != "identity"
            or not policy.response_allowed(resource, event.status_code, values)):
        raise ValueError("Unsupported response")
    return {k: v for k, v in values.items() if k in _RESPONSE_HEADERS}


async def _receive(reader, protocol, resource, policy, check_active):
    body = bytearray()
    headers = None
    while True:
        check_active()
        event = protocol.next_event()
        if event is h11.NEED_DATA:
            protocol.receive_data(await reader.read(16384))
        elif isinstance(event, h11.Response):
            status = event.status_code
            headers = _headers(event, resource, policy)
        elif isinstance(event, h11.Data):
            if len(body) + len(event.data) > MAX_BODY:
                raise ValueError("Browser resource exceeds size limit")
            body.extend(event.data)
        elif isinstance(event, h11.EndOfMessage) and headers is not None:
            return status, headers, bytes(body)
        else:
            raise ValueError("Unsupported or incomplete HTTP response")


async def fetch_pinned(*, url, method, policy, resource, granted, check_active, timeout):
    if not policy.request_allowed(url, method, resource, granted):
        raise ValueError("Request violates browser policy")
    parsed = urlsplit(url)
    host = parsed.hostname.encode("idna").decode("ascii")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    if parsed.scheme != "https" and not policy.allow_loopback:
        raise ValueError("HTTPS required")
    async with asyncio.timeout(timeout):
        check_active()
        sock, address = await _connect(host, port, policy, check_active)
        writer = None
        try:
            check_active()
            if parsed.scheme != "https" and not address.is_loopback:
                raise ValueError("Plain HTTP is limited to local test fixtures")
            tls = ssl.create_default_context() if parsed.scheme == "https" else None
            if tls and (not tls.check_hostname or tls.verify_mode != ssl.CERT_REQUIRED):
                raise ValueError("Verified TLS is required")
            reader, writer = await asyncio.open_connection(sock=sock, ssl=tls,
                server_hostname=host if tls else None)
            _verify_peer(writer.get_extra_info("peername"), address, port)
            check_active()
            path = parsed.path or "/"
            if parsed.query:
                path += "?" + parsed.query
            protocol = h11.Connection(h11.CLIENT)
            event = h11.Request(method=method, target=path, headers=[
                ("host", parsed.netloc), ("connection", "close"),
                ("accept-encoding", "identity"), ("accept", "*/*")])
            writer.write(protocol.send(event) + protocol.send(h11.EndOfMessage()))
            await writer.drain()
            return await _receive(reader, protocol, resource, policy, check_active)
        finally:
            if writer is None:
                sock.close()
            else:
                writer.transport.abort()
