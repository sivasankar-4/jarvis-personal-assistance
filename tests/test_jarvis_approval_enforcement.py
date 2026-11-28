"""Authorization integration tests. All external effects are mocked."""

from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest

import jarvis_brain as brain
import jarvis_policy as policy
import jarvis_tasks as tasks
import jarvis_tools as tools
import jarvis_windows as windows


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    policy.clear_pending_approval()
    monkeypatch.setenv("JARVIS_APPROVAL_TTL_SECONDS", "60")
    monkeypatch.setattr(tasks, "task_manager", tasks.TaskManager())
    monkeypatch.setattr(brain, "_history", [])
    monkeypatch.setattr(brain, "_get_api_key", lambda: None)
    monkeypatch.setattr(windows, "audit_action", Mock())
    monkeypatch.setattr(windows, "observe_windows", lambda: [
        windows.WindowInfo(10, 20, "notepad.exe", "Notepad", "Note", True)
    ])
    effect = Mock(return_value=windows.ToolResult(True, "Closed."))
    monkeypatch.setattr(windows, "close_application", effect)
    yield effect
    policy.clear_pending_approval()


def request(name="close_application", args=None):
    args = {"name": "Notepad"} if args is None else args
    result = tools.execute_tool(name, args)
    assert not result.ok
    pending = policy.get_pending_approval()
    assert pending is not None
    return pending


def confirm(pending):
    assert policy.confirm_pending_approval("yes", pending.request_id)


def dispatch(pending, name=None, args=None):
    with policy.authorization_scope(pending.request_id):
        return tools.execute_tool(name or pending.tool_name,
                                  pending.arguments if args is None else args, approved=True)


def test_valid_conversational_confirmation(isolated):
    request()
    assert brain.think("yes close the Notepad application") == "Closed."
    isolated.assert_called_once_with(name="Notepad")
    assert not policy.has_pending_approval()


def test_boolean_bypass_missing_unconfirmed_and_without_request_identity(isolated):
    assert not tools.execute_tool("close_application", {"name": "Notepad"}, approved=True).ok
    pending = request()
    assert not dispatch(pending).ok
    pending = request()
    confirm(pending)
    assert not tools.execute_tool("close_application", pending.arguments, approved=True).ok
    isolated.assert_not_called()


def test_expiration_and_repetition_do_not_refresh_deadline(monkeypatch, isolated):
    clock = [100.0]
    monkeypatch.setattr(policy.time, "monotonic", lambda: clock[0])
    monkeypatch.setenv("JARVIS_APPROVAL_TTL_SECONDS", "5")
    pending = request()
    clock[0] = 104
    assert request().expires_at == 105
    confirm(pending)
    clock[0] = 105
    assert not dispatch(pending).ok
    assert not policy.has_pending_approval()
    isolated.assert_not_called()


@pytest.mark.parametrize("ttl", ["0", "-1", "nan", "inf", "invalid"])
def test_invalid_ttl_fails_closed(ttl, monkeypatch, isolated):
    monkeypatch.setenv("JARVIS_APPROVAL_TTL_SECONDS", ttl)
    assert not tools.execute_tool("close_application", {"name": "Notepad"}).ok
    assert not policy.has_pending_approval()
    isolated.assert_not_called()


def test_argument_tampering_and_action_substitution(isolated):
    pending = request()
    confirm(pending)
    assert not dispatch(pending, args={"name": "Calculator"}).ok
    pending = request()
    confirm(pending)
    assert not dispatch(pending, name="send_shortcut", args={"shortcut": "alt+f4"}).ok
    assert not policy.has_pending_approval()
    isolated.assert_not_called()


def test_pending_copies_cannot_mutate_authorization(isolated):
    args = {"name": "Notepad"}
    pending = request(args=args)
    args["name"] = "Calculator"
    pending.arguments["name"] = "Calculator"
    pending.context["scope"] = "other"
    pending.confirmed = True
    actual = policy.get_pending_approval()
    assert actual.arguments == {"name": "Notepad"}
    assert not actual.confirmed
    confirm(actual)
    assert not dispatch(pending).ok
    isolated.assert_not_called()


@pytest.mark.parametrize("text", ["yes maybe", "yes?", "yes if it is safe", "sure I guess",
                                  "yes close Calculator", "yes do it and delete everything",
                                  "yes not now", "yes awesome"])
def test_ambiguous_or_altered_confirmations_never_execute(text, isolated):
    pending = request()
    assert not policy.confirm_pending_approval(text, pending.request_id)
    brain.think(text)
    isolated.assert_not_called()
    assert not policy.has_pending_approval()


def test_cancellation_and_unrelated_request(isolated):
    pending = request()
    confirm(pending)
    brain.think("no cancel that")
    assert not dispatch(pending).ok
    pending = request()
    brain.think("What is an algorithm?")
    assert not policy.has_pending_approval()
    assert not dispatch(pending).ok
    isolated.assert_not_called()


def test_unrelated_tool_and_malformed_attempt_invalidate(isolated, monkeypatch):
    monkeypatch.setattr(windows, "list_windows", lambda: windows.ToolResult(True, "Listed"))
    pending = request()
    confirm(pending)
    assert tools.execute_tool("list_windows", {}).ok
    assert not dispatch(pending).ok
    for name, args in [("unknown", {}), ("close_application", "{bad"),
                       ("close_application", {"name": "Notepad", "extra": True})]:
        pending = request()
        confirm(pending)
        assert not tools.execute_tool(name, args, approved=True).ok
        assert not policy.has_pending_approval()
    isolated.assert_not_called()


def test_replacement_and_stale_confirmation_identity(isolated):
    old = request()
    confirm(old)
    new = request(args={"name": "Calculator"})
    assert old.request_id != new.request_id
    assert not policy.confirm_pending_approval("yes", old.request_id)
    assert not policy.get_pending_approval().confirmed
    confirm(new)
    assert dispatch(new).ok
    assert not dispatch(old).ok
    isolated.assert_called_once_with(name="Calculator")


def test_same_action_replay_cannot_consume_new_approval(isolated):
    old = request()
    confirm(old)
    assert dispatch(old).ok
    assert not dispatch(old).ok
    new = request()
    confirm(new)
    assert not dispatch(old).ok
    assert isolated.call_count == 1


def test_concurrent_consumption_executes_once(isolated):
    pending = request()
    confirm(pending)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: dispatch(pending).ok, range(2)))
    assert sorted(results) == [False, True]
    isolated.assert_called_once()


def test_context_change_and_observation_failure(isolated, monkeypatch):
    pending = request()
    confirm(pending)
    monkeypatch.setattr(windows, "observe_windows", lambda: [])
    assert not dispatch(pending).ok
    assert not tools.execute_tool("close_application", {"name": "Notepad"}).ok
    assert not policy.has_pending_approval()
    monkeypatch.setattr(windows, "observe_windows", lambda: [
        windows.WindowInfo(10, 20, "notepad.exe", "Notepad", "Note", True)
    ])
    pending = request()
    confirm(pending)
    monkeypatch.setattr(windows, "observe_windows", Mock(side_effect=OSError("unavailable")))
    assert not dispatch(pending).ok
    isolated.assert_not_called()


def test_task_scope_cannot_authorize_direct_execution(isolated):
    with policy.execution_scope(("task-1", "step-1")):
        pending = request()
    confirm(pending)
    assert not dispatch(pending).ok
    isolated.assert_not_called()


def test_two_consecutive_task_approvals(isolated):
    task = tasks.Task("two", "close two apps", steps=[
        tasks.TaskStep("one", "Close Notepad", "close_application", {"name": "Notepad"}),
        tasks.TaskStep("two", "Close Calculator", "close_application", {"name": "Calculator"}),
    ])
    tasks.task_manager.set_active_task(task)
    tasks.execute_task(task)
    assert task.status == tasks.TaskStatus.WAITING_FOR_APPROVAL
    first = policy.get_pending_approval()
    brain.think("yes")
    assert task.status == tasks.TaskStatus.WAITING_FOR_APPROVAL
    second = policy.get_pending_approval()
    assert second.request_id != first.request_id
    assert not second.confirmed
    assert isolated.call_count == 1
    brain.think("yes")
    assert task.status == tasks.TaskStatus.COMPLETED
    assert not policy.has_pending_approval()
    assert isolated.call_count == 2


def test_direct_task_resume_does_not_grant_consent(isolated):
    task = tasks.Task("task", "close app", steps=[
        tasks.TaskStep("step", "Close Notepad", "close_application", {"name": "Notepad"})
    ])
    tasks.task_manager.set_active_task(task)
    tasks.execute_task(task)
    tasks.task_manager.resume_active_task_with_approval()
    isolated.assert_not_called()
    assert task.status == tasks.TaskStatus.FAILED


def test_file_context_change_and_shortcut_focus_change(tmp_path, monkeypatch):
    path = tmp_path / "file.txt"
    path.write_text("original")
    delete = Mock(return_value=windows.ToolResult(True, "deleted"))
    shortcut = Mock(return_value=windows.ToolResult(True, "sent"))
    monkeypatch.setattr(windows, "delete_file", delete)
    monkeypatch.setattr(windows, "send_shortcut", shortcut)
    pending = request("delete_file", {"path": str(path)})
    confirm(pending)
    path.write_text("changed content")
    assert not dispatch(pending).ok
    monkeypatch.setattr(tools.jarvis_uia, "prepare_interaction", lambda name, args: {
        "operation": "close_window", "application": (20, 1, "notepad.exe"),
        "window_title": windows.observe_windows()[0].title, "label": "close",
        "target": windows.observe_windows()[0].hwnd,
    })
    pending = request("send_shortcut", {"shortcut": "alt+f4"})
    confirm(pending)
    monkeypatch.setattr(windows, "observe_windows", lambda: [
        windows.WindowInfo(11, 21, "other.exe", "Other", "Other", True)
    ])
    assert not dispatch(pending).ok
    delete.assert_not_called()
    shortcut.assert_not_called()


def test_failed_effect_does_not_restore_consumed_approval(isolated):
    isolated.side_effect = OSError("execution failed")
    pending = request()
    confirm(pending)
    with pytest.raises(OSError):
        dispatch(pending)
    assert not policy.has_pending_approval()
    assert not dispatch(pending).ok
    isolated.assert_called_once()
