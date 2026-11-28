from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import time

import pytest
import jarvis_agent_approvals as a


def request(root, path, provider):
    if provider == "claude":
        return {"cwd": str(root), "hook_event_name": "PermissionRequest", "tool_name": "Read",
                "tool_input": {"file_path": str(path)}}
    return {"cwd": str(root), "toolName": "view", "toolArgs": {"path": str(path)}}


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "settings"))
    root = tmp_path / "project"
    root.mkdir()
    for name in ("README.md", "jarvis_demo.py", ".env"):
        (root / name).write_text("fixture")
    service = a.Session(root)
    try:
        yield root, service
    finally:
        service.close()


@pytest.mark.parametrize("provider", ["claude", "copilot"])
def test_unattended_project_reads(tmp_path, monkeypatch, provider):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "settings"))
    source = tmp_path / "jarvis_example.py"
    source.touch()
    secret = tmp_path / ".env"
    secret.touch()
    service = a.Session(tmp_path, unattended_project_reads=True)
    try:
        assert a.hook(provider, request(tmp_path, source, provider), tmp_path)
        assert service.prompt() is None
        assert not a.hook(provider, request(tmp_path, secret, provider), tmp_path)
        event = request(tmp_path, source, provider)
        event["tool_name" if provider == "claude" else "toolName"] = "Edit"
        assert not a.hook(provider, event, tmp_path)
    finally:
        service.close()
    assert not a.hook(provider, request(tmp_path, source, provider), tmp_path)


@pytest.mark.parametrize("provider", ["claude", "copilot"])
def test_routine_and_scope(session, provider):
    root, service = session
    assert a.hook(provider, request(root, root/"README.md", provider), root)
    for path in (root/".env", root.parent/"README.md"):
        assert a.hook(provider, request(root, path, provider), root) == {}
    event = request(root, root/"README.md", provider)
    event["tool_name" if provider == "claude" else "toolName"] = "shell"
    assert a.hook(provider, event, root) == {}
    service.close()
    assert not a.hook(provider, request(root, root/"README.md", provider), root)


@pytest.mark.parametrize("provider,reply,changed,expected", [
    ("claude", "match", False, True), ("copilot", "match", False, True),
    ("claude", "allow", False, False), ("copilot", "cancel", False, False),
    ("claude", "match", True, False)])
def test_one_shot_spoken_review(session, provider, reply, changed, expected):
    root, service = session
    path = root / "jarvis_demo.py"
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(a.hook, provider, request(root, path, provider), root)
        deadline = time.monotonic() + 4
        prompt = service.prompt()
        while not prompt and time.monotonic() < deadline:
            time.sleep(.01)
            prompt = service.prompt()
        assert prompt and provider in prompt and path.name in prompt
        command = "allow " + service.pending["code"] if reply == "match" else reply
        if changed:
            path.write_text("changed file")
        service.answer(command)
        assert bool(future.result(timeout=3)) is expected
        assert service.answer(command) is None
