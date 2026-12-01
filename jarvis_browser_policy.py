"""Trusted configuration and fail-closed HTTP policy for optional JavaScript.

This is application policy, not an OS/network sandbox. No page data can edit it.
"""
from dataclasses import dataclass
import ipaddress
import json
import os
import re
from urllib.parse import urlsplit, parse_qs, unquote


# Keep the policy conservative across Python versions, including 3.12.0,
# whose ipaddress registry predates newer special-purpose assignments.
_IPV4_SPECIAL = tuple(map(ipaddress.ip_network, ("192.0.0.0/24", "192.88.99.0/24")))
_IPV6_UNICAST = ipaddress.ip_network("2000::/3")
_IPV6_SPECIAL = tuple(map(ipaddress.ip_network, (
    "2001::/23", "2001:db8::/32", "2002::/16", "3fff::/20",
)))


def origin(url):
    parsed = urlsplit(url)
    if (parsed.scheme not in {"http", "https"} or not parsed.hostname
            or parsed.username is not None or parsed.password is not None
            or parsed.port == 0 or "%" in parsed.netloc
            or "\\" in url or any(ord(c) < 33 for c in url)):
        raise ValueError("Invalid browser origin")
    host = parsed.hostname.encode("idna").decode("ascii").lower()
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    host = f"[{host}]" if ":" in host else host
    suffix = "" if port == (443 if parsed.scheme == "https" else 80) else f":{port}"
    return f"{parsed.scheme}://{host}{suffix}"


@dataclass(frozen=True)
class JavaScriptPolicy:
    origins: frozenset[str] = frozenset()
    lifetime_seconds: float = 300
    # Only injected by trusted test/development code, never a tool parameter.
    allow_loopback: bool = False

    @classmethod
    def from_environment(cls):
        try:
            values = json.loads(os.environ.get("JARVIS_JS_ALLOWED_ORIGINS", "[]"))
            if not isinstance(values, list) or any(not isinstance(v, str) for v in values):
                raise ValueError()
            policy = cls(frozenset(values))
            policy.capability(json.dumps(values))
            return policy
        except (TypeError, ValueError):
            return cls()  # Invalid JS configuration cannot break the static workflow.

    def capability(self, encoded):
        values = json.loads(encoded)
        if (not isinstance(values, list) or not 1 <= len(values) <= 8
                or any(not isinstance(v, str) for v in values)
                or len(set(values)) != len(values)):
            raise ValueError("Specify one to eight exact configured origins")
        for value in values:
            if value not in self.origins or value != origin(value):
                raise ValueError("Origin is not explicitly configured")
            parsed = urlsplit(value)
            loopback = False
            try:
                address = ipaddress.ip_address(parsed.hostname)
            except ValueError:
                address = None
            if address is not None:
                loopback = address.is_loopback
                if not self.address_allowed(str(address)):
                    raise ValueError("Private addresses are unsupported")
            if parsed.scheme != "https" and not (self.allow_loopback and loopback):
                raise ValueError("HTTPS is required")
            if parsed.hostname == "localhost" or parsed.hostname.endswith((".localhost", ".local")):
                raise ValueError("Local hostnames are unsupported")
        if not 1 <= self.lifetime_seconds <= 3600:
            raise ValueError("Invalid capability lifetime")
        return tuple(sorted(values))

    def address_allowed(self, address):
        if "%" in str(address):
            return False
        ip = ipaddress.ip_address(address)
        if ip.is_loopback:
            return self.allow_loopback
        if not ip.is_global or ip.is_reserved or ip.is_multicast:
            return False
        if ip.version == 4:
            return not any(ip in block for block in _IPV4_SPECIAL)
        return ip in _IPV6_UNICAST and not any(ip in block for block in _IPV6_SPECIAL)

    def request_allowed(self, url, method, resource, granted):
        try:
            if origin(url) not in granted or method not in {"GET", "HEAD"}:
                return False
            if resource not in {"document", "script", "stylesheet", "image", "font", "media", "fetch", "xhr"}:
                return False
            parsed = urlsplit(url)
            if parsed.fragment or re.search(r"(?i)(password|passwd|token|secret|api.?key|authorization|bearer)", unquote(url)):
                return False
            query = parse_qs(parsed.query, keep_blank_values=True)
            if set(query) - {"v", "version", "hash", "lang", "page", "limit", "offset", "q", "search_query", "id"}:
                return False
            return all(len(values) == 1 and len(values[0]) <= 400 and "@" not in values[0] for values in query.values())
        except (TypeError, ValueError):
            return False

    def csp(self, granted):
        sources = " ".join(granted)
        return ("default-src 'none'; sandbox allow-scripts allow-same-origin; "
                f"script-src {sources} 'unsafe-inline'; style-src {sources} 'unsafe-inline'; "
                f"img-src {sources}; font-src {sources}; media-src {sources}; connect-src {sources}; "
                "frame-src 'none'; child-src 'none'; worker-src 'none'; object-src 'none'; "
                "base-uri 'none'; form-action 'none'; manifest-src 'none'")

    @staticmethod
    def response_allowed(resource, status, headers):
        if not 200 <= status < 300 or "attachment" in headers.get("content-disposition", "").lower():
            return False
        content = headers.get("content-type", "").split(";")[0].strip().lower()
        if resource == "document":
            return content in {"text/html", "application/xhtml+xml"}
        if resource == "script":
            return content in {"text/javascript", "application/javascript", "application/ecmascript", "text/ecmascript"}
        if resource == "stylesheet":
            return content == "text/css"
        if resource in {"fetch", "xhr"}:
            return content in {"application/json", "text/plain"}
        return content.startswith({"image": "image/", "font": "font/", "media": ("video/", "audio/")}.get(resource, "!"))
