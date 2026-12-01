# Browser routing and conversational context — 2026-11-17

Scope: Modules 05 and 06, supporting 02, 09, 10 and 11. No entire module is
marked complete. Follow AGENTS.md and PRODUCT_CONTRACT.md.

## Investigation and root causes

Inspected the product contract, engineering baseline, checklist, browser
adapter, tool registry, Windows effects, action fallback, planner, brain,
intent state, task orchestration and associated browser/voice/security tests.

- No `play_video` function or registered action exists in this checkout. The
  equivalent legacy path was `play_youtube`: it fetched YouTube HTML through
  a separate HTTP request, extracted a video independently of the visible
  search results, opened it through Windows, and used screenshot-model YES/NO
  answers to claim playback. It had no managed source tab/document identity.
- `open_website` used ShellExecuteW, leaving tab selection to the ordinary
  browser. Search helpers, planner commands, routines and legacy actions all
  reached that path. Browser application launches also used ordinary profiles.
- Legacy action messages sometimes said a site opened without inspecting the
  returned failure/approval result. Task verification treated URL dispatch as
  verified navigation. Paused aliases could otherwise resolve a new target
  when resumed instead of executing the originally approved request.
- There was no structured browser effect history or retained video selection
  for corrections. Questions were left to conversational history, which does
  not establish an actual browser action.
- The previous clarification state retained greetings and bare answers and
  repeatedly returned the same unsupported-capability explanation.

## Implementation and changed files

- **jarvis_browser.py:** extends the existing adapter, with no second browser
  controller. Observed video links are resolved in the current document;
  selection keeps its source element/tab/document identity across navigation.
  Same-tab is the default; explicit new-tab and correction requests bind to
  the retained selection and current destination document. Stale/changed
  elements and changed destination context fail closed.
- Native media playback is checked against one exact video element, stable
  document/URL and media source, ready/paused/ended state, and an advancing
  media clock. Approval expiration and cancellation are checked before play.
  An opened destination without verified playback returns failure for a play
  request, with separate navigation/playback evidence.
- A bounded in-memory effect history records actual results, tab behavior and
  opaque selected-result identity. Explanations use that evidence, never a
  guessed previous command. No action history is persisted to personal memory.
- **jarvis_windows.py:** website opens enter managed navigation; browser app
  aliases/executables select the dedicated managed browser. Local HTML/web
  shortcuts are rejected rather than opening an unmanaged browser. Ordinary
  desktop application and file-manager paths remain separate.
- **jarvis_tools.py:** removes the independent YouTube fetch/parse and screenshot
  playback path. Compatibility helpers route to managed observations and exact
  browser approvals. Schemas describe current supported behavior. Browser
  aliases omit observation/request content from audit metadata.
- **jarvis_tasks.py:** stores the exact browser request when an alias pauses for
  approval and resumes it under the existing task scope. Browser steps require
  verified evidence instead of treating dispatch as success.
- **jarvis_actions.py:** propagates actual approval/failure messages and stops
  compound fallback at a pending browser action.
- **jarvis_intents.py:** handles first-video commands, explicit new tabs,
  same-tab corrections, and previous-action questions. Greetings, cancellation
  and unrelated input clear stale clarification. Users can explicitly switch
  to ordinary search and supply a topic without replaying unsupported messages.

All browser mutations still enter `browser_action` and its existing single-use,
expiring approval mechanism. Legacy tool risk classifications are unchanged;
they no longer bypass the adapter's stricter effect boundary. JavaScript remains
disabled. A narrow URL allowlist supports only YouTube search/video and Google
search parameters; arbitrary query state, fragments, credentials, additional
parameters and sensitive-pattern values remain rejected. Observed URLs still
omit query strings. No ordinary Chrome-profile attachment is implemented.

Tests changed/added: test_jarvis_browser.py, test_jarvis_play_youtube.py,
test_jarvis_browser_conversation.py, test_jarvis_voice_action_reliability.py,
test_compound_commands.py, test_jarvis_actions.py, test_jarvis_m1_security.py,
test_jarvis_voice_reliability.py and test_jarvis_windows_tools.py. Old playback
tests asserting the removed HTTP/screenshot implementation were replaced with
managed routing and privacy tests. Existing navigation-message mocks now return
and assert real ToolResult messages; desktop launch timeout coverage uses
Notepad because Chrome intentionally selects the managed adapter.

## Validation and limitations

Initial focused browser/routing run: **40 passed in 82.25 seconds**. This used
real headless Chromium and local HTTP fixtures. Native media tests play a local
synthetic WAV through a video element to verify media-clock behavior; they do
not establish live YouTube video playback. Conversation tests use mocked effects.
First full run: **643 passed, 2 failed, 116 subtests passed, 3 warnings in
351.98 seconds**. Both failures were local navigation in existing privacy and
document-replacement tests. Their isolated rerun passed: **2 passed in 28.86
seconds**, without timeout or security changes. The failures did not reproduce;
their exact underlying cause is not established. An earlier attempt to run
that diagnostic was not executed because automatic approval review was
unavailable due to a usage limit; it succeeded after the user resumed work.
Final complete regression command:
`.venv\Scripts\python.exe -m pytest -q --tb=short --show-capture=no`

**645 passed, 116 subtests passed, 3 warnings in 175.27 seconds**. No remaining
test failures. The warnings concern existing aifc/audioop and Pillow getdata
deprecations. Approval, privacy, adapter and desktop regressions passed.
`git diff --check` reported no whitespace errors, only Windows line-ending
notices. No timeout or authorization rule was relaxed to obtain this result.

Dynamic YouTube pages may expose no usable results or native player with
JavaScript disabled. Such cases fail honestly. No authenticated YouTube,
advertisement-versus-content classification, DRM player, iframe player or
live microphone acceptance is claimed. Arbitrary third-party video result
layouts are unsupported; recognized results are observed YouTube watch links
on a results page or same-origin direct media links. Exact-label lookup must
be unique; first-result selection uses their observed DOM order.

The selected result is retained only in the current managed session. Manual
navigation or closing the selected tab invalidates corrections; an automatic
fallback to an unrelated search/tab is never attempted. Failed or uncertain
effects are not automatically retried. Server-side effects of GET navigation
cannot be inferred or rolled back. Existing privacy filtering still cannot
prove arbitrary text contains no unmarked secret. Ordinary file associations
for non-web documents are outside managed browser automation.

Recommended next task: repeat the reported phrases in a supervised managed
session, then add a narrowly scoped verified site capability before extending
dynamic YouTube support. Do not enable JavaScript globally to mask limitations.
