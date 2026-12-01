"""Real managed Chromium tests against local HTTP pages; no external transactions."""
import asyncio
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import jarvis_browser as browser
import jarvis_policy as policy
import jarvis_tools as tools
from jarvis_adapters import ApplicationAdapter


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/tone.wav":
            import io, wave
            buffer = io.BytesIO()
            with wave.open(buffer, "wb") as output:
                output.setnchannels(1)
                output.setsampwidth(2)
                output.setframerate(8000)
                output.writeframes(b'\x00\x00' * 8000 * 5)
            self.send_response(200)
            self.send_header("Content-Type", "audio/wav")
            self.end_headers()
            self.wfile.write(buffer.getvalue())
            return
        body = b'''<!doctype html><title>Local test page</title>
        <a href="/first">First result</a><a href="/second">Second result</a>
        <a href="/video.mp4">First video</a><a href="/missing.mp4">Missing player</a>
        <input aria-label="Search" type="text"><input type="password" value="PRIVATE_PASSWORD">
        <input name="token" value="PRIVATE_TOKEN"><button>Send</button>
        <select aria-label="Color"><option value="red">Red</option><option value="blue">Blue</option></select>
        <div style="height:3000px">Local fixture</div>'''
        if self.path == "/video.mp4":
            body = b'<!doctype html><title>Native media fixture</title><video controls muted src="/tone.wav"></video>'
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture(scope="module")
def site():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()
    thread.join(timeout=3)


@pytest.fixture
def adapter(monkeypatch):
    instance = browser.BrowserAdapter(headless=True, timeout_ms=3000)
    monkeypatch.setattr(browser, "_adapter", instance)
    monkeypatch.setattr(tools.jarvis_windows, "audit_action", lambda *args, **kwargs: None)
    policy.clear_pending_approval()
    yield instance
    instance.close()
    policy.clear_pending_approval()


def request(adapter, action, value="", element_id="", observation=None):
    observed = observation or adapter.observe().data
    return {"action": action, "tab_id": observed["tab_id"], "document_id": observed["document_id"],
            "element_id": element_id, "value": value}


def authorize(req):
    result = tools.execute_tool("browser_action", {"request": req})
    assert not result.ok
    pending = policy.get_pending_approval()
    assert pending is not None, result.message
    assert policy.confirm_pending_approval("yes", pending.request_id)
    with policy.authorization_scope(pending.request_id):
        return tools.execute_tool("browser_action", {"request": req}, approved=True)


def navigate(adapter, site):
    result = authorize(request(adapter, "navigate", site + "/"))
    assert result.ok, result.message
    return result.data


def test_lifecycle_identity_navigation(adapter, site):
    assert isinstance(adapter, ApplicationAdapter)
    initial = adapter.observe()
    assert initial.ok, initial.message
    assert initial.data["application"] == "managed_chromium"
    data = navigate(adapter, site)
    assert data["document_id"] != initial.data["document_id"]
    assert data["origin"] == site
    assert data["document_id"] == adapter.observe().data["document_id"]
    adapter.close()
    adapter.close()
    assert not adapter.observe().ok


def test_privacy_and_sequential_reference(adapter, site):
    data = navigate(adapter, site)
    assert "PRIVATE_PASSWORD" not in str(data)
    assert "PRIVATE_TOKEN" not in str(data)
    assert not any(e["label"] == "Send" and e.get("authorized") for e in data["elements"])
    req = adapter.reference(2)
    result = authorize(req)
    assert result.ok
    assert result.data["url"] == site + "/second"
    assert not adapter.execute(req).ok


def test_document_replacement_and_stale_target(adapter, site):
    data = navigate(adapter, site)
    req = adapter.reference(1)
    async def replace():
        page = adapter._pages[adapter._active]
        await page.reload()
    adapter._run(replace())
    with pytest.raises(browser.BrowserRejected):
        adapter.prepare(req)
    assert adapter.observe().data["document_id"] != data["document_id"]


def test_fill_selection_scroll(adapter, site):
    data = navigate(adapter, site)
    field = next(e for e in data["elements"] if e["label"] == "Search")
    result = authorize(request(adapter, "fill", "hello", field["id"], data))
    assert result.ok
    assert "hello" not in str(result.data)
    data = result.data
    field = next(e for e in data["elements"] if e["role"] == "select")
    assert authorize(request(adapter, "select", "blue", field["id"], data)).ok
    assert authorize(request(adapter, "scroll", "down")).ok


def test_tabs(adapter, site):
    first = navigate(adapter, site)
    second = authorize(request(adapter, "new_tab", site + "/second"))
    assert second.ok
    assert second.data["tab_id"] != first["tab_id"]
    req = {"action": "switch_tab", "tab_id": first["tab_id"], "document_id": first["document_id"], "element_id": "", "value": ""}
    assert authorize(req).ok
    assert adapter.observe().data["tab_id"] == first["tab_id"]
    assert authorize(request(adapter, "close_tab")).ok


def test_transaction_and_boolean_bypass_rejected(adapter, site):
    data = navigate(adapter, site)
    send = next(e for e in data["elements"] if e["label"] == "Send")
    req = request(adapter, "click", element_id=send["id"], observation=data)
    assert not tools.execute_tool("browser_action", {"request": req}).ok
    assert policy.get_pending_approval() is None
    req = request(adapter, "navigate", site + "/other")
    assert not tools.execute_tool("browser_action", {"request": req}, approved=True).ok
    assert not adapter.execute(req).ok


def test_changed_element_rejects_confirmed_action(adapter, site):
    data = navigate(adapter, site)
    req = adapter.reference(1)
    tools.execute_tool("browser_action", {"request": req})
    pending = policy.get_pending_approval()
    async def alter():
        await adapter._pages[adapter._active].locator("a").first.evaluate("e => e.href='/changed'")
    adapter._run(alter())
    policy.confirm_pending_approval("yes", pending.request_id)
    with policy.authorization_scope(pending.request_id):
        assert not tools.execute_tool("browser_action", {"request": req}, approved=True).ok


def test_interruption(adapter, site):
    navigate(adapter, site)
    adapter.cancel()
    assert not adapter.observe().ok
    adapter.resume()
    assert adapter.observe().ok


@pytest.mark.parametrize("change", ["arguments", "expired", "cancelled", "document", "window"])
def test_approval_invalidations(adapter, site, change):
    navigate(adapter, site)
    req = adapter.reference(1)
    tools.execute_tool("browser_action", {"request": req})
    pending = policy.get_pending_approval()
    assert policy.confirm_pending_approval("yes", pending.request_id)
    if change == "arguments":
        req = {**req, "action": "navigate", "value": site + "/other"}
    elif change == "expired":
        policy._pending_approval.expires_at = 0
    elif change == "cancelled":
        adapter.cancel()
        adapter.resume()
    else:
        async def alter():
            page = adapter._pages[adapter._active]
            if change == "document":
                await page.reload()
            else:
                await page.close()
        adapter._run(alter())
    with policy.authorization_scope(pending.request_id):
        assert not adapter.execute(req).ok
    assert policy.get_pending_approval() is None


def test_page_scripts_disabled(adapter, site):
    navigate(adapter, site)
    async def inspect():
        page = adapter._pages[adapter._active]
        await page.set_content('<script>document.title="UNSAFE"</script><title>Safe</title>')
        return await page.title()
    assert adapter._run(inspect()) == "Safe"


@pytest.mark.parametrize("url", ["javascript:alert(1)", "file:///secret", "https://user:pass@example.com/"])
def test_unsafe_url_rejected(url):
    with pytest.raises(browser.BrowserRejected):
        browser.public_url(url)


def test_observation_labels_are_not_audited(monkeypatch):
    from jarvis_windows import ToolResult
    captured = []
    monkeypatch.setitem(tools._TOOLS, "browser_observe", (lambda: ToolResult(True, "Observed", {"elements": ["private label"]}), {}))
    monkeypatch.setattr(tools.jarvis_windows, "audit_action", lambda name, result, **kwargs: captured.append(result.data))
    assert tools.execute_tool("browser_observe", {}).ok
    assert captured == [{}]


def test_same_tab_playback_preserves_selected_result(adapter, site):
    data = navigate(adapter, site)
    req = adapter.video_request()
    selected = req["element_id"]
    result = authorize(req)
    assert result.ok, result.message
    assert result.data["tab_id"] == data["tab_id"]
    assert len(result.data["tabs"]) == 1
    assert result.data["selected_id"] == selected
    assert result.data["playback_verified"] is True
    assert "existing managed tab" in adapter.explain_last_action()


def test_explicit_new_tab_and_correction_keep_identity(adapter, site):
    data = navigate(adapter, site)
    first = authorize(adapter.video_request(new_tab=True, play=False))
    assert first.ok and first.data["tab_id"] != data["tab_id"]
    selected = first.data["selected_id"]
    assert "new managed tab" in adapter.explain_last_action()
    corrected = authorize(adapter.video_request(previous=True))
    assert corrected.ok, corrected.message
    assert corrected.data["tab_id"] == first.data["tab_id"]
    assert corrected.data["selected_id"] == selected
    assert len(corrected.data["tabs"]) == 2


def test_missing_player_never_claims_playback(adapter, site):
    navigate(adapter, site)
    result = authorize(adapter.video_request("Missing player"))
    assert not result.ok
    assert result.data["navigation_verified"] is True
    assert result.data["playback_verified"] is False
    assert "Playback was not verified" in adapter.explain_last_action()


def test_stale_selection_and_changed_element_rejected(adapter, site):
    navigate(adapter, site)
    req = adapter.video_request()
    async def alter():
        await adapter._elements[req["element_id"]]["handle"].evaluate("e => e.href='/missing.mp4'")
    adapter._run(alter())
    with pytest.raises(browser.BrowserRejected):
        adapter.prepare(req)
    navigate(adapter, site)
    assert authorize(adapter.video_request(play=False)).ok
    navigate(adapter, site)
    with pytest.raises(browser.BrowserRejected):
        adapter.video_request(previous=True)


def test_legacy_navigation_requests_same_tab_approval(adapter, site):
    initial = adapter.observe().data
    result = tools.execute_tool("open_website", {"url": site + "/"})
    assert not result.ok and result.data["requires_approval"]
    pending = policy.get_pending_approval()
    assert pending.tool_name == "browser_action"
    assert pending.arguments["request"]["action"] == "navigate"
    assert pending.arguments["request"]["tab_id"] == initial["tab_id"]


def test_task_resume_executes_frozen_managed_request(adapter, site):
    import jarvis_tasks as tasks
    task = tasks.Task(task_id="managed-test", objective="open local site", steps=[
        tasks.TaskStep(step_id="s1", tool_name="open_website", arguments={"url": site + "/"}, description="Open local page")])
    tasks.execute_task(task)
    assert task.status == tasks.TaskStatus.WAITING_FOR_APPROVAL
    assert task.steps[0].tool_name == "browser_action"
    pending = policy.get_pending_approval()
    policy.confirm_pending_approval("yes", pending.request_id)
    with policy.authorization_scope(pending.request_id):
        tasks.execute_task(task, resume_step_approved=True)
    assert task.status == tasks.TaskStatus.COMPLETED
    assert adapter.observe().data["url"] == site + "/"


def test_question_uses_actual_history_without_dispatch(adapter, site):
    import jarvis_intents as intents
    navigate(adapter, site)
    assert authorize(adapter.video_request(new_tab=True, play=False)).ok
    def forbidden(*args, **kwargs):
        raise AssertionError("A question must not dispatch")
    answer = intents.route("Why did you open another tab?", forbidden)
    assert "new managed tab" in answer
    assert "Playback was not verified" in answer
