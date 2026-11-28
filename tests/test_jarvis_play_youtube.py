"""play_youtube / search_youtube / search_web on the CDP chain (file 74 D7).

The CDP tools are mocked at the jarvis_browser seam; assertions are on the
payloads play_youtube returns (method, url, playing), not on call counts.
The 55ff4b2 scraper path is tested only as the session-failure fallback.
"""
import ctypes
import types

import pytest

import jarvis_browser as browser
import jarvis_tools as tools
import jarvis_windows as windows


def _ok(message="ok", **data):
    return windows.ToolResult(True, message, data)


def _session_failed():
    return windows.ToolResult(False, "Chrome executable not found",
                              {"stage": "session", "reason": "session"})


def _patch_cdp(monkeypatch, playing=True):
    monkeypatch.setattr(browser, "browser_open",
                        lambda url: _ok("Opened YouTube.", url="https://www.youtube.com",
                                        title="YouTube", settled=True))
    monkeypatch.setattr(browser, "browser_search",
                        lambda query, site: _ok(f"Searching {site} for {query}.",
                                                url="https://www.youtube.com/results?search_query=lofi",
                                                method="typed", site=site, query=query,
                                                matches=12))
    monkeypatch.setattr(browser, "browser_click_result",
                        lambda index=0: _ok("Clicked result 0.",
                                            url_before="https://www.youtube.com/results?search_query=lofi",
                                            url_after="https://www.youtube.com/watch?v=AAAAAAAAAAA",
                                            title="Video - YouTube",
                                            href="/watch?v=AAAAAAAAAAA"))
    monkeypatch.setattr(browser, "browser_playing",
                        lambda: _ok("Video is playing.", playing=playing, t=7.30,
                                    readyState=4, ad=False))


# ---------------------------------------------------------------------------
# CDP chain (D7)
# ---------------------------------------------------------------------------

def test_play_youtube_cdp_chain(monkeypatch):
    _patch_cdp(monkeypatch)
    result = tools.play_youtube("lofi")
    assert result.ok
    assert result.data["method"] == "cdp"
    assert result.data["url"] == "https://www.youtube.com/watch?v=AAAAAAAAAAA"
    assert result.data["playing"] is True
    assert "lofi" in result.message


@pytest.mark.parametrize("query", ["first", "the first video", "first video"])
def test_play_youtube_first_uses_play_first_result(monkeypatch, query):
    expected = _ok("Playing the first video.", method="cdp",
                   url="https://www.youtube.com/watch?v=AAAAAAAAAAA", playing=True)
    monkeypatch.setattr(browser, "play_first_result", lambda: expected)
    assert tools.play_youtube(query) is expected


@pytest.mark.parametrize("query", ["", "   ", None])
def test_empty_query_rejected(query):
    assert not tools.play_youtube(query).ok
    assert not tools.search_youtube(query).ok
    assert not tools.search_web(query).ok


def test_play_youtube_not_playing_fails_honestly(monkeypatch):
    _patch_cdp(monkeypatch, playing=False)
    result = tools.play_youtube("lofi")
    assert not result.ok
    assert result.data["reason"] == "unconfirmed"
    assert result.data["method"] == "cdp"
    # No fallback: the session worked, the video just is not playing.
    assert "stage" not in result.data


def test_play_youtube_search_failure_returned(monkeypatch):
    _patch_cdp(monkeypatch)
    monkeypatch.setattr(browser, "browser_search",
                        lambda query, site: windows.ToolResult(
                            False, "Search box could not be found.",
                            {"reason": "search_box_missing"}))
    result = tools.play_youtube("lofi")
    assert not result.ok
    assert result.data["reason"] == "search_box_missing"


# ---------------------------------------------------------------------------
# Scraper fallback — only when the session cannot start (D7)
# ---------------------------------------------------------------------------

def _patch_scraper(monkeypatch, ask_answer="YES, a video is playing."):
    monkeypatch.setattr(browser, "browser_open", lambda url: _session_failed())
    monkeypatch.setattr(tools, "_first_youtube_video",
                        lambda query: {"video_id": "AAAAAAAAAAA",
                                       "title": "lofi hip hop radio",
                                       "url": "https://www.youtube.com/watch?v=AAAAAAAAAAA"})
    monkeypatch.setattr(windows, "open_website",
                        lambda url: _ok("Opened YouTube.", url=url))
    monkeypatch.setattr("jarvis_vision.ask_screen",
                        lambda *args, **kwargs: _ok(ask_answer))
    monkeypatch.setattr(tools.time, "sleep", lambda seconds: None)


def test_play_youtube_scraper_fallback_on_session_failure(monkeypatch):
    _patch_scraper(monkeypatch)
    result = tools.play_youtube("lofi")
    assert result.ok
    assert result.data["method"] == "scraper_fallback"
    assert result.data["video_id"] == "AAAAAAAAAAA"
    assert result.data["playing"] is True


def test_play_youtube_scraper_fallback_unconfirmed(monkeypatch):
    _patch_scraper(monkeypatch, ask_answer="NO, no video is playing.")
    result = tools.play_youtube("lofi")
    assert not result.ok
    assert result.data["reason"] == "unconfirmed"
    assert result.data["method"] == "scraper_fallback"


def test_play_youtube_scraper_fallback_no_video_id(monkeypatch):
    monkeypatch.setattr(browser, "browser_open", lambda url: _session_failed())
    monkeypatch.setattr(tools, "_first_youtube_video", lambda query: None)
    monkeypatch.setattr(windows, "open_website",
                        lambda url: _ok("Opened YouTube.", url=url,
                                        method="url_dispatch_fallback"))
    result = tools.play_youtube("lofi")
    assert not result.ok
    assert result.data["reason"] == "no_video_id"


# ---------------------------------------------------------------------------
# search_youtube / search_web (D7)
# ---------------------------------------------------------------------------

def test_search_youtube_cdp(monkeypatch):
    _patch_cdp(monkeypatch)
    result = tools.search_youtube("lofi beats")
    assert result.ok
    assert result.data["method"] == "typed"
    assert result.data["site"] == "youtube"


def test_search_web_cdp(monkeypatch):
    monkeypatch.setattr(browser, "browser_search",
                        lambda query, site: _ok("Searching Google.",
                                                url="https://www.google.com/search?q=science",
                                                method="typed", site=site,
                                                query=query, matches=9))
    result = tools.search_web("science")
    assert result.ok
    assert result.data["method"] == "typed"
    assert "google.com/search" in result.data["url"]


def test_search_youtube_fallback_on_session_failure(monkeypatch):
    monkeypatch.setattr(browser, "browser_search",
                        lambda query, site: _session_failed())
    monkeypatch.setattr(windows, "open_website",
                        lambda url: _ok("Opened YouTube.", url=url))
    result = tools.search_youtube("lofi beats")
    assert result.ok
    assert result.data["method"] == "url_dispatch_fallback"
    assert result.data["url"] == "https://www.youtube.com/results?search_query=lofi+beats"


def test_search_youtube_other_failure_has_no_fallback(monkeypatch):
    monkeypatch.setattr(browser, "browser_search",
                        lambda query, site: windows.ToolResult(
                            False, "Search box could not be found.",
                            {"reason": "search_box_missing"}))
    result = tools.search_youtube("lofi beats")
    assert not result.ok
    assert result.data["reason"] == "search_box_missing"


# ---------------------------------------------------------------------------
# open_website: default-browser dispatch (file 74 D8 carve-out)
# ---------------------------------------------------------------------------

def test_open_website_uses_default_browser(monkeypatch):
    calls = []

    def fake_shell_execute(*args):
        calls.append(args)
        return 42  # > 32: Windows accepted the request

    monkeypatch.setattr(windows, "_is_windows", lambda: True)
    monkeypatch.setattr(ctypes, "windll",
                        types.SimpleNamespace(shell32=types.SimpleNamespace(
                            ShellExecuteW=fake_shell_execute)), raising=False)
    result = windows.open_website("https://www.youtube.com/watch?v=AAAAAAAAAAA")
    assert result.ok
    assert result.message == "Opened YouTube."
    assert result.data["url"] == "https://www.youtube.com/watch?v=AAAAAAAAAAA"
    assert calls and calls[0][2] == "https://www.youtube.com/watch?v=AAAAAAAAAAA"


def test_open_website_rejects_bad_url():
    assert not windows.open_website("not a url").ok
    assert not windows.open_website("ftp://example.com/file").ok


def test_open_website_non_windows_refuses(monkeypatch):
    monkeypatch.setattr(windows, "_is_windows", lambda: False)
    assert not windows.open_website("https://www.youtube.com").ok
