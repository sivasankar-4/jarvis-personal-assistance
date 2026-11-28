import pytest

import jarvis_browser as browser
import jarvis_intents as intents
import jarvis_planner as planner


@pytest.mark.parametrize("alias", ["your tube", "you tube"])
def test_exact_site_alias_uses_website_gateway(monkeypatch, alias):
    assert intents.youtube_intent("Open " + alias) == ("navigate", "")
    assert intents.youtube_intent("open " + alias + " studio") is None
    monkeypatch.setattr(planner, "execute_tool", lambda name, args: (name, args))
    assert planner.plan_direct_desktop_request("open " + alias) == (
        "open_website", {"url": "https://www.youtube.com"})


def test_unrelated_text_and_farewell_are_distinct():
    assert intents.conversation("I will buy a ticket") is None
    assert intents.unsolicited_signoff("I will buy a ticket", "Goodbye, sir!")
    assert not intents.unsolicited_signoff("How do I say goodbye?", "Goodbye!")
    assert not intents.unsolicited_signoff("hello", "Hello!")
    assert intents.conversation("bye") == "I'll be here if you need me."


def test_cancelled_observation_reports_cause(caplog):
    adapter = browser.BrowserAdapter()
    try:
        adapter.cancel()
        result = adapter.observe()
        assert not result.ok and result.data["stage"] == "cancelled"
        assert "exception=BrowserRejected" in caplog.text
        assert adapter._browser is None
    finally:
        adapter.close()
