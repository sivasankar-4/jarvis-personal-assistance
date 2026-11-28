# Voice → browser: how a spoken request reaches the CDP browser

Status: rewritten 2026-11-28 (branch task-docs-cdp). Supersedes the
2026-11-18 investigation of the Playwright managed browser. Implementation:
task-cdp-browser @ fc60ea8.

## The path a spoken request takes

1. `listen_loop` calls `capture_command`: the recognizer listens through
   the selected microphone and `transcribe_audio` returns a transcript.
2. `handle_recognized_text` rejects unusable or duplicate input, strips the
   wake word, and calls `jarvis_brain.think`.
3. `think` routes: pending-approval gate → memory commands → "cancel task"
   → multi-step orchestrator → `plan_direct_desktop_request`
   (`jarvis_planner.py`) → `try_action` → cloud LLM (one tool round). The
   intents layer (`jarvis_intents.route`) resolves YouTube requests before
   the general planner.
4. A browser request lands on one of the five CDP tools (`browser_open` /
   `browser_search` / `browser_click_result` / `browser_playing` /
   `browser_close`) or on `play_youtube` / `search_youtube` / `search_web`
   (`jarvis_tools.py`). See BROWSER_ROUTING_CONTEXT.md for the routing
   table and BROWSER_ADAPTER.md for the session.
5. The tool drives the CDP session and returns a `ToolResult`; `think()`
   speaks the message verbatim.

## Failure modes now (what you will actually see)

- No session / Chrome missing / port busy / CDP unreachable → the tool
  returns `ok=False` with `data: {"stage": "session"}` and a named reason
  (e.g. "port 9223 is already in use", "Chrome executable not found").
  `play_youtube` and `search_youtube` / `search_web` fall back to the
  scraper / URL-dispatch paths only on this stage; any other failure is
  returned honestly.
- Login wall → `browser_open` returns `ok=False`,
  `reason: "login_required"` (`accounts.google.com` / `google.com/signin`).
  Login-needing sites (Gmail, Calendar, Drive) are routed to `open_website`
  instead, which opens the user's logged-in default browser.
- "No browser session is open." → `browser_click_result` /
  `browser_playing` / `browser_close` without a session. They never launch
  one; only `browser_open` / `browser_search` call `ensure_session`.
- Launch failure never kills Jarvis: every failure path raises
  `BrowserSessionError`, which the tools convert to a failed `ToolResult`.
  (The v1 probe called `sys.exit(1)` on launch failure; that behaviour was
  deliberately removed in the move.)

## What changed vs the 2026-11-18 doc

- The old trace `execute_tool("open_website") → jarvis_windows.open_website
  → jarvis_browser.request_navigation → get_adapter().observe()` no longer
  exists: `request_navigation`, `get_adapter` and `observe()` are gone.
  `open_website` is a ShellExecuteW dispatch to the default browser again.
- The old failure "Browser observation unavailable or interrupted" came
  from the deleted `BrowserAdapter._start` discarding its launch exception.
  That failure mode is gone with the adapter.
- The Edge fallback is gone: a separate Playwright launch reproduced
  `BrowserType.launch: spawn UNKNOWN` for bundled Chromium, and a managed
  Edge launch (157.0.4341.60) worked around it. The CDP design resolves
  Chrome directly (`%LOCALAPPDATA%` → Program Files,
  `jarvis_browser.py:154`) and launches the user's real Chrome; there is no
  bundled Chromium and no Edge fallback.
- "Browser action verified" / "one tab with the same session and tab IDs"
  belonged to the managed-browser observation model. The CDP equivalents
  are the D9 verification evidence strings (BROWSER_ROUTING_CONTEXT.md)
  and the session's recorded last action (`explain_last_action`).

## Superseded evidence (history, NOT current evidence)

The 2026-11-18 doc's live runs — the headed Edge launch, "Open YouTube" /
"Open your tube" verified in one tab, the 702-test / 116-subtest suite
pass, the 22-test focused voice/browser run — were evidence for the
deleted Playwright design. They are recorded here only so nobody mistakes
them for evidence about the CDP layer. Current evidence is the mocked suite
(`tests/test_jarvis_browser.py` 30 + `tests/test_jarvis_play_youtube.py`
19, all passing; full suite 631/28/4 on task-cdp-browser @ fc60ea8) plus the
v1/v2 probe runs on the real sites (2026-11-12/14). Live voice→browser
proof is the Dec 7 gate (file 80).

## Diagnostic guidance that still holds

If a spoken browser request misbehaves: compare the displayed transcript
to what was spoken and note the exact reply. That distinguishes recognition
from downstream intent handling without retaining microphone recordings.
(Kept from the 2026-11-18 doc; still valid.)

## SCOPE-OPEN

The 2026-11-18 doc framed this work as Module 05 (static browser adapter)
with its Module 11 voice entry point, inside the 15-module, 111-item
program (`docs/PROJECT_CHECKLIST.md`). That scope is NOT ratified: the user
has not decided between total computer use (the Dec 9 finish line) and the
111-item program, and the decision is still his. This doc describes only
the voice→browser path as built; it makes no claim about the wider program.
