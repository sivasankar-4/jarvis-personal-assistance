from unittest.mock import Mock
import pytest
import jarvis_browser as browser
import jarvis_intents as intents
from jarvis_windows import ToolResult


@pytest.fixture(autouse=True)
def clear(monkeypatch):
    monkeypatch.setattr(intents, "pending", None)


@pytest.mark.parametrize("text,new_tab,previous,play", [
    ("Play the first video", False, False, True),
    ("Play the first video in a new tab", True, False, True),
    ("Play it in this tab instead", False, True, True),
    ("Open it in a new tab", True, True, False),
])
def test_corrections_and_new_tabs_are_explicit(monkeypatch, text, new_tab, previous, play):
    request = Mock(return_value=ToolResult(False, "Exact approval required"))
    monkeypatch.setattr(browser, "request_video", request)
    assert intents.route(text, Mock()) == "Exact approval required"
    request.assert_called_once_with("first", new_tab=new_tab, previous=previous, play=play)


def test_question_with_no_history_never_invents_action(monkeypatch):
    monkeypatch.setattr(browser, "_adapter", None)
    execute = Mock()
    assert "no recorded" in intents.route("Why did you open another tab?", execute)
    execute.assert_not_called()


@pytest.mark.parametrize("text", ["Thank you.", "Hello", "cancel", "never mind", "that is interesting"])
def test_clarification_clears_on_unrelated_input(text):
    execute = Mock()
    intents.route("show latest videos", execute)
    reply = intents.route(text, execute)
    assert intents.pending is None
    assert "cannot currently verify" not in (reply or "")
    execute.assert_not_called()


def test_switch_to_ordinary_search_preserves_topic():
    execute = Mock(return_value=ToolResult(False, "Exact approval required"))
    intents.route("show latest videos", execute)
    assert "What should I search" in intents.route("ordinary search", execute)
    assert intents.route("astronomy", execute) == "Exact approval required"
    execute.assert_called_once_with("search_youtube", {"query": "astronomy"})
    assert intents.pending is None


def test_unsupported_answer_is_not_replayed():
    execute = Mock()
    first = intents.route("show latest videos", execute)
    second = intents.route("uploads from a science channel", execute)
    third = intents.route("uploads from a science channel", execute)
    assert first != second and third is None
    execute.assert_not_called()
