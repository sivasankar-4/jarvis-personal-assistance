"""Playback compatibility routes to observed managed context, never a second search."""
from unittest.mock import Mock
import pytest
import jarvis_tools as tools
import jarvis_windows as windows
import jarvis_browser as browser


@pytest.mark.parametrize("query", ["first", "the first video", "Lofi radio"])
def test_play_routes_observed_reference(monkeypatch, query):
    expected = windows.ToolResult(False, "Awaiting exact approval")
    request = Mock(return_value=expected)
    monkeypatch.setattr(browser, "request_video", request)
    assert tools.play_youtube(query) is expected
    request.assert_called_once_with(query)


@pytest.mark.parametrize("query", ["", "   ", None])
def test_empty_reference_rejected(query):
    assert not tools.play_youtube(query).ok


def test_open_website_never_uses_shell(monkeypatch):
    request = Mock(return_value=windows.ToolResult(False, "Approval required"))
    monkeypatch.setattr(browser, "request_navigation", request)
    assert not windows.open_website("https://example.com/").ok
    request.assert_called_once_with("https://example.com/")


def test_search_retains_managed_approval(monkeypatch):
    request = Mock(return_value=windows.ToolResult(False, "Approval required", {"requires_approval": True}))
    monkeypatch.setattr(browser, "request_navigation", request)
    result = tools.search_youtube("lofi beats")
    assert not result.ok and result.data["requires_approval"]
    request.assert_called_once_with("https://www.youtube.com/results?search_query=lofi+beats")


def test_browser_launch_uses_managed_context(monkeypatch):
    observe = Mock(return_value=windows.ToolResult(True, "Observed managed browser"))
    monkeypatch.setattr(browser, "observe_browser", observe)
    windows.launch_application("chrome")
    observe.assert_called_once()


@pytest.mark.parametrize("url", ["https://www.youtube.com/watch?v=abcDEF_1234", "https://www.youtube.com/results?search_query=lofi", "https://www.google.com/search?q=science"])
def test_public_navigation_allowlist(url):
    assert browser.navigation_url(url) == url


@pytest.mark.parametrize("url", ["https://evil.test/?q=lofi", "https://www.youtube.com/watch?v=abcDEF_1234&token=secret", "https://www.youtube.com/results?search_query=a&search_query=b", "https://www.youtube.com/watch?v=bad", "https://www.youtube.com/results?search_query=password"])
def test_url_state_rejected(url):
    with pytest.raises(browser.BrowserRejected):
        browser.navigation_url(url)
