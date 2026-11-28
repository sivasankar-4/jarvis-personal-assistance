"""CDP browser layer tests (file 74 D10).

The CDP transport is mocked at the seam: a fake CDPClient returning canned
Runtime.evaluate values and a fake /json/version + /json/list over HTTP.
Assertions are on payloads (URLs, methods, playing state), not call counts.
One real-seam check per hardware seam is the v1+v2 probe runs on the real
sites, not this file.
"""
import json
import urllib.error
import urllib.parse

import pytest

import jarvis_browser as browser
from jarvis_browser import BrowserSessionError
import jarvis_tasks as tasks
import jarvis_windows


# ---------------------------------------------------------------------------
# Fake CDP transport
# ---------------------------------------------------------------------------

class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def read(self):
        return json.dumps(self._payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeProc:
    def __init__(self, pid=4242):
        self.pid = pid

    def poll(self):
        return None


class FakeCDPClient:
    """Canned CDP: navigation, typing, clicking, and video reads."""

    def __init__(self, ws_url, timeout=10.0):
        self.ws_url = ws_url
        self.timeout = timeout
        self.sent = []
        self.url = "about:blank"
        self.title = ""
        self.anchors = [8]
        self._anchor_idx = 0
        self.inputs = []
        self.inputs_after_toggle = []
        self.toggled = False
        self.toggle = None
        self.results = []
        self.match_count = 0
        self.video_states = []
        self._video_idx = 0
        self.typed_text = ""
        self.closed = False

    # -- transport ------------------------------------------------------
    def send(self, method, params=None):
        self.sent.append((method, params or {}))
        if method == "Page.navigate":
            self._navigate_to(params["url"])
            return {}
        if method == "Input.dispatchMouseEvent":
            x, y = params.get("x"), params.get("y")
            if params.get("type") == "mousePressed":
                self._click_at(x, y)
            return {}
        if method == "Input.insertText":
            self.typed_text = params.get("text", "")
            return {}
        if method == "Input.dispatchKeyEvent":
            if params.get("type") == "keyDown" and params.get("key") == "Enter":
                self._submit()
            return {}
        return {}

    def ev(self, js):
        if js == "1":
            return 1
        if "document.readyState" in js:
            return "complete"
        if "location.href" in js:
            return self.url
        if "document.title" in js:
            return self.title
        if "document.querySelectorAll('a').length" in js:
            # anchors=None means "still loading": an ever-increasing count
            # that never stabilises across two reads.
            if self.anchors is None:
                value = self._anchor_idx + 1
            else:
                # Past the end of the list, hold the last value (settled).
                value = self.anchors[min(self._anchor_idx, len(self.anchors) - 1)]
            self._anchor_idx += 1
            return value
        if "shadowRoot" in js:
            return self.inputs_after_toggle if self.toggled else self.inputs
        if "searchHref" in js:
            return self.toggle
        if "scrollIntoView" in js:
            return list(self.results)
        if "let n = 0" in js:
            return self.match_count
        if "querySelector('video')" in js:
            if not self.video_states:
                return None
            value = self.video_states[min(self._video_idx, len(self.video_states) - 1)]
            self._video_idx += 1
            return value
        return None

    def close(self):
        self.closed = True

    # -- fake page behaviour ---------------------------------------------
    def _navigate_to(self, url):
        if url == "https://mail.google.com":
            # Google redirects an unsigned-in profile to its sign-in page.
            self.url = "https://accounts.google.com/signin"
            self.title = "Sign in - Google Accounts"
            return
        self.url = url
        if "youtube.com" in url:
            self.title = "YouTube"
        elif "wikipedia.org" in url:
            self.title = "Wikipedia"
        elif "google.com" in url:
            self.title = "Google"
        else:
            self.title = "Page"

    def _click_at(self, x, y):
        if self.toggle and (x, y) == (self.toggle["x"], self.toggle["y"]):
            self.toggled = True
            return
        for result in self.results:
            if (x, y) == (result["x"], result["y"]):
                href = result.get("href", "")
                self.url = urllib.parse.urljoin(self.url, href)
                if "youtube.com" in self.url:
                    self.title = "Video - YouTube"
                return

    def _submit(self):
        text = urllib.parse.quote_plus(self.typed_text)
        if "youtube.com" in self.url:
            self.url = f"https://www.youtube.com/results?search_query={text}"
            self.title = "YouTube"
        elif "wikipedia.org" in self.url:
            self.url = f"https://en.wikipedia.org/w/index.php?search={text}&fulltext=1&ns0=1"
            self.title = "Wikipedia"
        elif "google.com" in self.url:
            self.url = f"https://www.google.com/search?q={text}"
            self.title = "Google"


def _youtube_box(x=468, y=28):
    return {"tag": "input", "type": "text", "name": "search_query", "role": "",
            "aria": "Search", "placeholder": "", "x": x, "y": y, "w": 381, "h": 24,
            "visible": True}


def _collapsed_box():
    return {"tag": "input", "type": "search", "name": "search", "role": "",
            "aria": "", "placeholder": "", "x": 0, "y": 0, "w": 0, "h": 0,
            "visible": False}


@pytest.fixture
def fake_transport(monkeypatch, tmp_path):
    """A live CDP session backed by the fake transport; no Chrome, no network."""
    clients = []
    state = {"version_answers": False, "popen_calls": 0, "taskkill_calls": []}
    fake_chrome = tmp_path / "chrome.exe"
    fake_chrome.write_bytes(b"")  # so os.path.exists() passes for the fake path

    def fake_client(ws_url, timeout=10.0):
        client = FakeCDPClient(ws_url, timeout)
        clients.append(client)
        return client

    def fake_urlopen(url, timeout=5.0):
        if url.endswith("/json/version"):
            if not state["version_answers"]:
                raise urllib.error.URLError("connection refused")
            return FakeResponse({"Browser": "Chrome/120.0.0.0", "Protocol-Version": "1.3"})
        if url.endswith("/json/list"):
            return FakeResponse([{"type": "page", "url": "about:blank",
                                  "webSocketDebuggerUrl": "ws://127.0.0.1:9223/devtools/page/ABC"}])
        raise urllib.error.URLError("unknown path")

    def fake_popen(cmd, **kwargs):
        state["popen_calls"] += 1
        state["version_answers"] = True
        return FakeProc()

    def fake_run(cmd, **kwargs):
        state["taskkill_calls"].append(cmd)
        return None

    monkeypatch.setattr(browser, "CDPClient", fake_client)
    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    monkeypatch.setattr(browser, "_is_windows", lambda: True)
    monkeypatch.setattr(browser, "_chrome_path", lambda: str(fake_chrome))
    monkeypatch.setattr(browser, "_port_in_use", lambda: False)
    monkeypatch.setattr("subprocess.Popen", fake_popen)
    monkeypatch.setattr("subprocess.run", fake_run)
    monkeypatch.setattr(browser.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(browser, "_session", None)
    session = browser.ensure_session()
    client = clients[0]
    yield {"client": client, "session": session, "state": state}
    browser._session = None


# ---------------------------------------------------------------------------
# Settle wait (D4)
# ---------------------------------------------------------------------------

def test_settle_waits_for_stable_anchor_count(fake_transport):
    client = fake_transport["client"]
    client.anchors = [3, 5, 5]
    result = browser.browser_open("https://www.youtube.com")
    assert result.ok
    assert result.data["settled"] is True
    assert result.data["url"] == "https://www.youtube.com"
    assert result.data["title"] == "YouTube"


def test_settle_proceeds_with_warning_when_unstable(fake_transport):
    client = fake_transport["client"]
    # anchors=None: the page keeps loading, two reads never agree, so the
    # settle wait runs to its 3 s deadline and proceeds with warning.
    client.anchors = None
    result = browser.browser_open("https://www.youtube.com")
    assert result.ok  # proceeds WITH A WARNING, not a hard fail (D4)
    assert result.data["settled"] is False


# ---------------------------------------------------------------------------
# Search-box finder (D5)
# ---------------------------------------------------------------------------

def test_search_types_into_visible_box(fake_transport):
    client = fake_transport["client"]
    client.inputs = [_youtube_box()]
    client.match_count = 12
    result = browser.browser_search("lofi", "youtube")
    assert result.ok
    assert result.data["method"] == "typed"
    assert result.data["url"] == "https://www.youtube.com/results?search_query=lofi"
    assert result.data["matches"] == 12
    assert result.data["site"] == "youtube"


def test_search_toggle_path_wikipedia(fake_transport):
    client = fake_transport["client"]
    client.inputs = [_collapsed_box()]
    client.inputs_after_toggle = [{
        "tag": "input", "type": "search", "name": "search", "role": "",
        "aria": "", "placeholder": "", "x": 400, "y": 40, "w": 300, "h": 30,
        "visible": True}]
    client.toggle = {"x": 724, "y": 33, "href": "/wiki/Special:Search"}
    result = browser.browser_search("lofi", "wikipedia")
    assert result.ok
    assert result.data["method"] == "typed"
    assert result.data["finder"] == "toggle_then_found"
    assert "search=lofi" in result.data["url"]
    assert client.toggled is True


def test_find_search_box_reports_collapsed(fake_transport):
    client = fake_transport["client"]
    client.inputs = [_collapsed_box()]
    status, box = browser._find_search_box(client)
    assert status == "collapsed"
    assert box is None


def test_search_direct_url_fallback_when_no_box(fake_transport):
    client = fake_transport["client"]
    client.inputs = []
    result = browser.browser_search("lofi", "youtube")
    assert result.ok
    assert result.data["method"] == "direct_url"
    assert result.data["finder"] == "missing"
    assert result.data["url"] == "https://www.youtube.com/results?search_query=lofi"


def test_search_toggle_still_collapsed_uses_direct_url(fake_transport):
    client = fake_transport["client"]
    client.inputs = [_collapsed_box()]
    client.inputs_after_toggle = [_collapsed_box()]
    client.toggle = {"x": 724, "y": 33, "href": "/wiki/Special:Search"}
    result = browser.browser_search("lofi", "wikipedia")
    assert result.ok
    assert result.data["method"] == "direct_url"
    assert result.data["finder"] == "toggle_then_collapsed"


def test_search_unknown_site_rejected(fake_transport):
    assert not browser.browser_search("lofi", "bing").ok


# ---------------------------------------------------------------------------
# Click result + playing (D6)
# ---------------------------------------------------------------------------

def _results_page(fake_transport):
    client = fake_transport["client"]
    client.inputs = [_youtube_box()]
    searched = browser.browser_search("lofi", "youtube")
    assert searched.ok
    client.results = [
        {"selector": 'a#video-title[href^="/watch"]', "href": "/watch?v=AAAAAAAAAAA",
         "x": 100, "y": 200},
        {"selector": 'a#video-title[href^="/watch"]', "href": "/watch?v=BBBBBBBBBBB",
         "x": 100, "y": 400},
    ]
    client.match_count = 2
    return client


def test_click_result_changes_url(fake_transport):
    client = _results_page(fake_transport)
    result = browser.browser_click_result(1)
    assert result.ok
    assert result.data["url_before"] == "https://www.youtube.com/results?search_query=lofi"
    assert result.data["url_after"] == "https://www.youtube.com/watch?v=BBBBBBBBBBB"
    assert result.data["href"] == "/watch?v=BBBBBBBBBBB"


def test_click_result_no_results(fake_transport):
    _results_page(fake_transport)
    client = fake_transport["client"]
    client.results = []
    assert not browser.browser_click_result(0).ok


def test_playing_requires_advancing_clock(fake_transport):
    client = _results_page(fake_transport)
    browser.browser_click_result(0)
    client.video_states = [
        {"paused": False, "t": 4.29, "rs": 4, "src": "https://video", "ad": False},
        {"paused": False, "t": 7.30, "rs": 4, "src": "https://video", "ad": False},
    ]
    playing = browser.browser_playing()
    assert playing.ok and playing.data["playing"] is True
    assert playing.data["t"] == 7.30
    # Frozen clock is not playing.
    client.video_states = [
        {"paused": False, "t": 4.29, "rs": 4, "src": "https://video", "ad": False},
        {"paused": False, "t": 4.29, "rs": 4, "src": "https://video", "ad": False},
    ]
    client._video_idx = 0
    frozen = browser.browser_playing()
    assert frozen.ok and frozen.data["playing"] is False


def test_playing_reports_ad(fake_transport):
    client = _results_page(fake_transport)
    browser.browser_click_result(0)
    client.video_states = [
        {"paused": False, "t": 1.0, "rs": 4, "src": "https://video", "ad": True},
        {"paused": False, "t": 4.0, "rs": 4, "src": "https://video", "ad": True},
    ]
    playing = browser.browser_playing()
    assert playing.data["playing"] is True
    assert playing.data["ad"] is True
    assert "ad" in playing.message


def test_playing_no_video(fake_transport):
    _results_page(fake_transport)
    client = fake_transport["client"]
    client.video_states = [None, None]
    playing = browser.browser_playing()
    assert playing.ok and playing.data["playing"] is False
    assert playing.data["reason"] == "no_video"


def test_play_first_result(fake_transport):
    client = _results_page(fake_transport)
    client.video_states = [
        {"paused": False, "t": 2.0, "rs": 4, "src": "https://video", "ad": False},
        {"paused": False, "t": 5.0, "rs": 4, "src": "https://video", "ad": False},
    ]
    result = browser.play_first_result()
    assert result.ok
    assert result.data["method"] == "cdp"
    assert result.data["url"] == "https://www.youtube.com/watch?v=AAAAAAAAAAA"


# ---------------------------------------------------------------------------
# Session lifecycle (D3)
# ---------------------------------------------------------------------------

def test_session_reuse_does_not_relaunch(fake_transport):
    first = browser.ensure_session()
    second = browser.ensure_session()
    assert first is second
    assert fake_transport["state"]["popen_calls"] == 1


def test_browser_close_taskkills_tree(fake_transport):
    result = browser.browser_close()
    assert result.ok and result.data["closed"] is True
    calls = fake_transport["state"]["taskkill_calls"]
    assert calls and calls[0][:4] == ["taskkill", "/F", "/T", "/PID"]
    assert browser._session is None


def test_browser_close_no_session(fake_transport, monkeypatch):
    browser._session = None
    monkeypatch.setattr(browser, "_live_session", lambda: None)
    result = browser.browser_close()
    assert result.ok and result.data["closed"] is True
    assert fake_transport["state"]["taskkill_calls"] == []


def test_browser_status_reports_session(fake_transport):
    browser.browser_open("https://www.youtube.com")
    status = browser.browser_status()
    assert status.ok
    assert "https://www.youtube.com" in status.message


def test_explain_last_action(fake_transport):
    assert browser.explain_last_action() == "I have no recorded browser action yet."
    browser.browser_open("https://www.youtube.com")
    assert "opened https://www.youtube.com" in browser.explain_last_action()


def test_conversation_context_never_starts_browser(fake_transport, monkeypatch):
    browser._session = None
    monkeypatch.setattr(browser, "_live_session", lambda: None)
    assert browser.conversation_context() == ""
    assert fake_transport["state"]["popen_calls"] == 1  # no relaunch


# ---------------------------------------------------------------------------
# Launch failures: raise, never sys.exit (D1)
# ---------------------------------------------------------------------------

def test_launch_failure_raises_not_exits(monkeypatch):
    monkeypatch.setattr(browser, "_is_windows", lambda: True)
    monkeypatch.setattr(browser, "_chrome_path", lambda: "")
    monkeypatch.setattr(browser, "_session", None)
    monkeypatch.setattr(browser, "_port_in_use", lambda: False)
    with pytest.raises(BrowserSessionError, match="Chrome executable not found"):
        browser.ensure_session()
    result = browser.browser_open("https://www.youtube.com")
    assert not result.ok and result.data["stage"] == "session"


def test_port_busy_fails_honestly(monkeypatch):
    monkeypatch.setattr(browser, "_is_windows", lambda: True)
    monkeypatch.setattr(browser, "_chrome_path", lambda: r"C:\fake\chrome.exe")
    monkeypatch.setattr(browser, "_session", None)
    monkeypatch.setattr(browser, "_port_in_use", lambda: True)
    monkeypatch.setattr("urllib.request.urlopen", lambda url, timeout=5.0: (_ for _ in ()).throw(
        urllib.error.URLError("connection refused")))
    with pytest.raises(BrowserSessionError, match="port 9223 is already in use"):
        browser.ensure_session()


def test_open_website_login_required(fake_transport):
    result = browser.browser_open("https://mail.google.com")
    assert not result.ok
    assert result.data["reason"] == "login_required"


def test_non_windows_refuses(monkeypatch):
    monkeypatch.setattr(browser, "_is_windows", lambda: False)
    monkeypatch.setattr(browser, "_session", None)
    result = browser.browser_open("https://www.youtube.com")
    assert not result.ok
    assert "only on Windows" in result.message


# ---------------------------------------------------------------------------
# Verification branches (D9) — payloads, not dispatch
# ---------------------------------------------------------------------------

def _step(tool, arguments):
    return tasks.TaskStep(step_id="step_1", description=tool, tool_name=tool,
                          arguments=arguments)


def test_verify_browser_open_host_match(fake_transport):
    browser.browser_open("https://www.youtube.com")
    result = browser.browser_open("https://www.youtube.com")
    status, _ = tasks.verify_step_result(_step("browser_open", {"url": "https://www.youtube.com"}), result)
    assert status == "VERIFIED"


def test_verify_browser_open_wrong_host(fake_transport):
    result = browser.browser_open("https://www.youtube.com")
    status, _ = tasks.verify_step_result(
        _step("browser_open", {"url": "https://www.github.com"}), result)
    assert status == "FAILED"


def test_verify_browser_search_results_url(fake_transport):
    client = fake_transport["client"]
    client.inputs = [_youtube_box()]
    result = browser.browser_search("english songs", "youtube")
    status, _ = tasks.verify_step_result(
        _step("browser_search", {"query": "english songs", "site": "youtube"}), result)
    assert status == "VERIFIED"


def test_verify_browser_click_result_url_changed(fake_transport):
    _results_page(fake_transport)
    result = browser.browser_click_result(0)
    status, _ = tasks.verify_step_result(_step("browser_click_result", {"index": 0}), result)
    assert status == "VERIFIED"


def test_verify_browser_playing(fake_transport):
    client = _results_page(fake_transport)
    browser.browser_click_result(0)
    client.video_states = [
        {"paused": False, "t": 2.0, "rs": 4, "src": "https://video", "ad": False},
        {"paused": False, "t": 5.0, "rs": 4, "src": "https://video", "ad": False},
    ]
    result = browser.browser_playing()
    status, evidence = tasks.verify_step_result(_step("browser_playing", {}), result)
    assert status == "VERIFIED"
    assert evidence == "Video is playing."


def test_verify_open_website_dispatch_only():
    result = jarvis_windows.ToolResult(True, "Opened YouTube.", {"url": "https://www.youtube.com"})
    status, evidence = tasks.verify_step_result(
        _step("open_website", {"url": "https://www.youtube.com"}), result)
    assert status == "VERIFIED"
    assert "dispatch only" in evidence
