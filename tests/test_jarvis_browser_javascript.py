"""Controlled JS integration tests on two loopback origins, never live accounts."""
import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import jarvis_browser as browser
import jarvis_policy as policy
import jarvis_tools as tools
from jarvis_browser_policy import JavaScriptPolicy, origin
from test_jarvis_browser import authorize, request


@pytest.fixture(scope="module")
def sites():
    hits = []
    servers = []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            hits.append((self.server.server_port, "POST", self.path, self.headers.get("Cookie", "")))
            self.send_response(200)
            self.end_headers()

        def do_GET(self):
            hits.append((self.server.server_port, "GET", self.path, self.headers.get("Cookie", "")))
            remote = f"http://127.0.0.1:{servers[1].server_port}"
            content_type, body, status = "text/html", b"", 200
            if self.path == "/app.js":
                content_type = "application/javascript"
                body = b"document.querySelector('button').textContent='Dynamic ready'; window.scriptLoaded=true;"
            elif self.path == "/data":
                content_type, body = "application/json", b'{"ok":true}'
            elif self.path == "/download":
                content_type, body = "application/octet-stream", b"blocked download"
            elif self.path == "/redirect":
                status = 302
            elif self.path == "/auto":
                body = b"<script>location.href='/unapproved';</script><button>Auto page</button>"
            elif self.path == "/redirect-asset":
                body = b"<script>fetch('/redirect').then(()=>window.asset='loaded',()=>window.asset='blocked')</script>"
            else:
                body = f'''<!doctype html><title>JS fixture</title>
                <button>Static label</button><a href="/next">Next page</a>
                <input type="password" value="opaqueCredential"><input name="token" value="PRIVATE_TOKEN">
                <button>opaqueCredential</button><a href="{remote}/outside">Outside</a>
                <script src="/app.js"></script><script>
                window.ready=Promise.allSettled([
                  fetch('/data').then(r=>r.json()).then(v=>window.dataLoaded=v.ok),
                  fetch('/post',{{method:'POST',body:'blocked'}}),
                  fetch('{remote}/leak'),
                ]).then(()=>window.done=true);
                </script>'''.encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Set-Cookie", "session=PRIVATE_CREDENTIAL; Path=/")
            if self.path == "/download":
                self.send_header("Content-Disposition", "attachment; filename=test.bin")
            if status == 302:
                self.send_header("Location", remote + "/redirected")
            self.end_headers()
            self.wfile.write(body)
    for _ in range(2):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        servers.append(server)
    threads = [threading.Thread(target=s.serve_forever, daemon=True) for s in servers]
    for thread in threads:
        thread.start()
    yield [f"http://127.0.0.1:{s.server_port}" for s in servers], hits
    for server in servers:
        server.shutdown()
        server.server_close()
    for thread in threads:
        thread.join(3)


@pytest.fixture
def adapter(monkeypatch, sites):
    origins, _ = sites
    instance = browser.BrowserAdapter(headless=True, timeout_ms=5000,
        javascript_policy=JavaScriptPolicy(frozenset(origins), allow_loopback=True))
    monkeypatch.setattr(browser, "_adapter", instance)
    monkeypatch.setattr(tools.jarvis_windows, "audit_action", lambda *a, **k: None)
    policy.clear_pending_approval()
    yield instance
    instance.close()
    policy.clear_pending_approval()


def enable(adapter, sites, both=False):
    origins, _ = sites
    value = json.dumps(origins if both else origins[:1])
    result = authorize(request(adapter, "javascript_context", value))
    assert result.ok, result.message
    return result.data


def load(adapter, sites, path="/"):
    result = authorize(request(adapter, "navigate", sites[0][0] + path))
    assert result.ok, result.message
    return result.data


def test_separate_contexts_scripts_privacy_and_host_api(adapter, sites):
    static = load(adapter, sites)
    async def inspect():
        page = adapter._pages[adapter._active]
        return await page.evaluate("({script:!!window.scriptLoaded,node:typeof process,require:typeof require})")
    assert adapter._run(inspect())["script"] is False
    enabled = enable(adapter, sites)
    assert enabled["context_id"] != static["context_id"]
    assert enabled["javascript_enabled"] is True
    load(adapter, sites)
    async def ready():
        page = adapter._pages[adapter._active]
        await page.wait_for_function("window.done === true")
        return await page.evaluate("({data:window.dataLoaded, peer:typeof RTCPeerConnection, picker:typeof showOpenFilePicker, cookie:document.cookie})")
    assert adapter._run(ready()) == {"data": True, "peer": "undefined", "picker": "undefined", "cookie": ""}
    assert adapter._run(inspect()) == {"script": True, "node": "undefined", "require": "undefined"}
    observed = adapter.observe().data
    assert "Dynamic ready" in str(observed)
    assert "opaqueCredential" not in str(observed)
    assert "PRIVATE_TOKEN" not in str(observed)
    assert observed["document_id"] == adapter.observe().data["document_id"]
    switched = authorize({"action": "switch_tab", "tab_id": static["tab_id"],
                          "document_id": static["document_id"], "element_id": "", "value": ""})
    assert switched.ok and not switched.data["javascript_enabled"]
    assert adapter._run(inspect())["script"] is False


def test_subresources_and_cross_origin_fail_closed(adapter, sites):
    sites[1].clear()
    enable(adapter, sites)
    load(adapter, sites)
    async def ready():
        await adapter._pages[adapter._active].wait_for_function("window.done === true")
    adapter._run(ready())
    hits = sites[1]
    assert any(hit[2] == "/app.js" for hit in hits)
    assert any(hit[2] == "/data" for hit in hits)
    assert not any(hit[1] == "POST" or hit[2] == "/leak" or hit[3] for hit in hits)
    with pytest.raises(browser.BrowserRejected):
        adapter.prepare(request(adapter, "navigate", sites[0][1] + "/outside"))


def test_navigation_redirect_popup_and_download_denied(adapter, sites):
    enable(adapter, sites)
    load(adapter, sites)
    async def attempt():
        page = adapter._pages[adapter._active]
        before = len(page.context.pages)
        await page.evaluate("window.open('/popup'); try {new WebSocket('ws://127.0.0.1:9/blocked')} catch(e) {}")
        await asyncio.sleep(.15)
        permissions = await page.evaluate("navigator.permissions.query({name:'geolocation'}).then(p=>p.state)")
        return before, len(page.context.pages), permissions
    assert adapter._run(attempt()) == (1, 1, "denied")
    sites[1].clear()
    assert not authorize(request(adapter, "navigate", sites[0][0] + "/redirect")).ok
    assert not any(hit[2] == "/redirected" for hit in sites[1])
    # A blocked navigation can leave Chromium's error document. It must not be
    # treated as an authorized origin; start a newly approved capability.
    assert not adapter.observe().ok
    adapter.cancel()
    adapter.resume()
    enable(adapter, sites)
    assert not authorize(request(adapter, "navigate", sites[0][0] + "/download")).ok
    assert not any(hit[2] == "/popup" for hit in sites[1])


def test_script_navigation_without_approval_is_blocked(adapter, sites):
    enable(adapter, sites)
    sites[1].clear()
    assert not authorize(request(adapter, "navigate", sites[0][0] + "/auto")).ok
    async def settle():
        await asyncio.sleep(.2)
    adapter._run(settle())
    assert not any(hit[2] == "/unapproved" for hit in sites[1])


def test_subresource_redirect_stops_even_with_both_origins_granted(adapter, sites):
    enable(adapter, sites, both=True)
    sites[1].clear()
    load(adapter, sites, "/redirect-asset")
    async def result():
        page = adapter._pages[adapter._active]
        await page.wait_for_function("window.asset !== undefined")
        return await page.evaluate("window.asset")
    assert adapter._run(result()) == "blocked"
    assert any(hit[2] == "/redirect" for hit in sites[1])
    assert not any(hit[2] == "/redirected" for hit in sites[1])


def test_cancel_revokes_js_and_static_context_survives(adapter, sites):
    original = adapter.observe().data
    enable(adapter, sites)
    load(adapter, sites)
    adapter.cancel()
    adapter.resume()
    observed = adapter.observe()
    assert observed.ok and observed.data["tab_id"] == original["tab_id"]
    assert not adapter._js_contexts
    assert not observed.data["javascript_enabled"]


def test_no_consent_no_context_and_stale_identity(adapter, sites):
    req = request(adapter, "javascript_context", json.dumps(sites[0][:1]))
    assert not adapter.execute(req).ok
    assert not tools.execute_tool("browser_action", {"request": req}, approved=True).ok
    assert not adapter._js_contexts
    enable(adapter, sites)
    data = load(adapter, sites)
    req = request(adapter, "scroll", "down", observation=data)
    load(adapter, sites, "/next")
    with pytest.raises(browser.BrowserRejected):
        adapter.prepare(req)
    field = next(e for e in adapter.observe().data["elements"] if e["role"] == "button")
    with pytest.raises(browser.BrowserRejected):
        adapter.prepare(request(adapter, "fill", "text", field["id"]))


def test_expiry_closes_context(adapter, sites):
    adapter._javascript_policy = JavaScriptPolicy(frozenset(sites[0]), lifetime_seconds=1, allow_loopback=True)
    enable(adapter, sites)
    async def expired():
        for _ in range(30):
            if not adapter._js_contexts and all(c == "static" for c in adapter._page_contexts.values()):
                return True
            await asyncio.sleep(.1)
        return False
    assert adapter._run(expired())
    assert not adapter.observe().data["javascript_enabled"]


def test_authorized_cross_origin_tabs_and_single_use(adapter, sites):
    enabled = enable(adapter, sites, both=True)
    first = load(adapter, sites)
    req = request(adapter, "new_tab", sites[0][1] + "/outside")
    result = authorize(req)
    assert result.ok
    assert result.data["context_id"] == enabled["context_id"]
    assert result.data["tab_id"] != first["tab_id"]
    assert result.data["document_id"] != first["document_id"]
    assert not adapter.execute(req).ok
    switched = authorize({"action": "switch_tab", "tab_id": first["tab_id"],
        "document_id": first["document_id"], "element_id": "", "value": ""})
    assert switched.ok and switched.data["javascript_enabled"]


def test_capability_approval_rejects_policy_change(adapter, sites):
    req = request(adapter, "javascript_context", json.dumps(sites[0][:1]))
    assert not tools.execute_tool("browser_action", {"request": req}).ok
    pending = policy.get_pending_approval()
    assert pending and policy.confirm_pending_approval("yes", pending.request_id)
    adapter._javascript_policy = JavaScriptPolicy(frozenset(sites[0]),
        lifetime_seconds=600, allow_loopback=True)
    with policy.authorization_scope(pending.request_id):
        assert not tools.execute_tool("browser_action", {"request": req}, approved=True).ok
    assert not adapter._js_contexts


def test_revoking_context_cannot_fall_back_to_static(adapter, sites):
    enabled = enable(adapter, sites)
    async def check():
        state = adapter._js_contexts.pop(enabled["context_id"])
        try:
            with pytest.raises(browser.BrowserRejected):
                adapter._js_state(enabled["tab_id"])
            with pytest.raises(browser.BrowserRejected):
                await adapter._new_page(enabled["context_id"])
        finally:
            adapter._js_contexts[enabled["context_id"]] = state
    adapter._run(check())


def test_private_dns_is_rejected_before_fetch(adapter, sites, monkeypatch):
    enable(adapter, sites)
    async def private_dns(*args, **kwargs):
        return [(2, 1, 6, "", ("192.168.1.20", 443))]
    monkeypatch.setattr(adapter._loop, "getaddrinfo", private_dns)
    sites[1].clear()
    assert not authorize(request(adapter, "navigate", sites[0][0] + "/private")).ok
    assert not any(hit[2] == "/private" for hit in sites[1])


def test_native_network_cannot_reach_fixture_without_transport(adapter, sites):
    from playwright.async_api import Error

    enable(adapter, sites)
    load(adapter, sites)  # Positive control on the very same reachable server.

    async def native_request():
        page = adapter._pages[adapter._active]
        context = page.context
        assert not await page.evaluate("navigator.onLine")
        await context.unroute_all(behavior="wait")
        for online in (False, True):
            # Independently check the Chromium process policy when offline
            # emulation is disabled by this trusted test harness.
            await context.set_offline(not online)
            with pytest.raises(Error) as error:
                await page.goto(sites[0][0] + "/native-network-check")
            assert any(code in str(error.value) for code in (
                "ERR_INTERNET_DISCONNECTED", "ERR_PROXY_CONNECTION_FAILED",
                "ERR_NAME_NOT_RESOLVED", "ERR_TUNNEL_CONNECTION_FAILED"))
    adapter._run(native_request())
    assert not any(hit[2] == "/native-network-check" for hit in sites[1])


def test_cancel_stops_inflight_resource(adapter, sites, monkeypatch):
    import jarvis_browser_egress as egress
    started, stopped = threading.Event(), threading.Event()
    original = egress.fetch_pinned

    async def controlled_fetch(**kwargs):
        if kwargs["url"].endswith("/data"):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()
        return await original(**kwargs)

    monkeypatch.setattr(egress, "fetch_pinned", controlled_fetch)
    enable(adapter, sites)
    load(adapter, sites)
    assert started.wait(3)
    adapter.cancel()
    adapter.resume()
    assert stopped.is_set()
    assert not adapter.observe().data["javascript_enabled"]


@pytest.mark.parametrize("url", ["http://example.com", "https://127.0.0.1", "https://[fd00::1]", "https://localhost", "file:///tmp/a", "https://user:pass@example.com", "https://example.com/path", "https://example.com?x=1"])
def test_invalid_origin_cannot_be_granted(url):
    with pytest.raises(ValueError):
        JavaScriptPolicy(frozenset([url])).capability(json.dumps([url]))


@pytest.mark.parametrize("method,resource,url", [
    ("POST", "fetch", "https://example.com/api"),
    ("GET", "document", "https://evil.example/a"),
    ("GET", "script", "file:///private"),
    ("GET", "websocket", "wss://example.com/a"),
    ("GET", "fetch", "https://example.com/api?token=hidden"),
    ("GET", "other", "https://example.com/worker.js"),
])
def test_request_policy_denies(method, resource, url):
    p = JavaScriptPolicy(frozenset(["https://example.com"]))
    assert not p.request_allowed(url, method, resource, p.origins)


def test_config_default_is_disabled(monkeypatch):
    monkeypatch.delenv("JARVIS_JS_ALLOWED_ORIGINS", raising=False)
    assert not JavaScriptPolicy.from_environment().origins
    monkeypatch.setenv("JARVIS_JS_ALLOWED_ORIGINS", '["https://example.com"]')
    assert JavaScriptPolicy.from_environment().origins == frozenset(["https://example.com"])
    assert origin("https://example.com:443/path") == "https://example.com"
