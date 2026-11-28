# Module 05 / Task 01: managed browser adapter

Date: 2026-11-16. Scope: Module 05 adapter contract and browser interaction,
supporting Module 06 temporary context, Module 09 authorization and Module 10
verification. Broad roadmap items remain unchecked; this is a constrained
managed-browser implementation, not universal website support.

## Architecture and inspected sources

Inspected AGENTS.md, PRODUCT_CONTRACT.md, ENGINEERING_BASELINE.md,
PROJECT_CHECKLIST.md, requirements.txt, jarvis_tools.py, jarvis_policy.py,
jarvis_brain.py, jarvis_planner.py, jarvis_tasks.py, jarvis_uia.py,
jarvis_windows.py and the existing security/dispatch tests. No shared adapter
protocol existed in these execution paths. The installed Playwright 1.65.2
dependency is reused and pinned; Chromium's matching runtime is also required
(`python -m playwright install chromium`). No Selenium/CDP profile attachment
or separate authorization service was introduced.

Created jarvis_adapters.py, jarvis_browser.py, tests/test_jarvis_browser.py and
this report. Modified jarvis_tools.py, jarvis_policy.py, jarvis_planner.py,
jarvis_brain.py, jarvis_tasks.py, requirements.txt,
tests/test_jarvis_tool_contract.py, tests/conftest.py and PROJECT_CHECKLIST.md for this task.
Other existing worktree changes belong to earlier engineering tasks.

## Implemented behavior

- A small structural ApplicationAdapter protocol returns existing ToolResult
  objects. One worker owns async Playwright; synchronous callers may use it
  across voice/application threads.
- A dedicated ephemeral Chromium context retains tabs during the process
  session. It does not attach to ordinary Chrome, existing tabs or profiles.
- Tab/document IDs are session-local. Document and documentElement handles
  detect navigation, reload and root replacement. Each observation refreshes
  element IDs; actions use exact node handles rather than ambiguous labels.
- DOM observations expose bounded visible controls, roles, filtered labels,
  title, redacted URL, origin and IDs. They do not export HTML, input values,
  cookies, storage or authentication state. Sensitive fields are excluded.
- Navigation, observed-link following, tab creation/switching/closing,
  nonsensitive plain-text entry, native select options and vertical scrolling
  have explicit postconditions. An unverified outcome is a failure, not a
  successful task. Link following is navigation, not arbitrary onclick.
- All browser mutations require existing exact, expiring, single-use approval.
  Approval binds validated arguments, execution scope, browser session, tab,
  document, URL digest and element-state digest. The adapter independently
  consumes authorization and revalidates before dispatch. A Boolean alone is
  insufficient. Target failures invalidate pending approval.
- Browser observation/control/action tools use the existing registry. Fresh
  observations enter temporary conversation context as untrusted data; they
  do not enter personal memory. The deterministic planner resolves numbered
  links from the most recent managed observation.
- Cancellation stops further dispatch and cancels waiting operations. Resume
  is explicit. Shutdown closes the dedicated browser and worker. Operations
  have bounded waits; uncertain effects are reported rather than retried.

## Acceptance and verification

Real headless Chromium tests run against loopback HTTP fixtures, not production
accounts. They cover lifecycle, navigation, tab switching/closing, document
replacement, observations, sequential reference resolution, fill/select/scroll,
stale nodes, direct authorization bypass, unsupported buttons, changed arguments,
expiry, cancellation, changed documents/windows and disabled page scripts.
Existing approval tests cover the confirmation grammar and request lifecycle.

- Initial browser run: 10 passed, 1 startup failure; startup allowance increased.
- Expanded focused browser run: **17 passed in 149.74 seconds**.
- First complete regression run: **590 passed, 6 failed, 116 subtests passed,
  3 warnings in 263.74 seconds**. Failures were in voice playback tests; five
  expected local speech mocks while cloud speech was selectable, and one
  exceeded a timing threshold under concurrent load.
- Voice diagnostic with `JARVIS_TTS_ENGINE=local`: **48 passed, 2 warnings in
  19.09 seconds**. No voice production code changed.
- Intermediate full run with global local speech selection: **599 passed,
  3 failed, 116 subtests passed, 3 warnings in 232.37 seconds**. Two failures
  explicitly expected Orpheus; one was the existing 250ms voice timing check
  (266ms observed). Test fixtures now select local speech for local-playback
  test modules and Orpheus for its own mocked test module, avoiding dependence
  on the user's configured speech service. No test is skipped.
- Final audit privacy/dispatch focused check: **4 passed in 5.50 seconds**.
- First run with per-module speech isolation: **600 passed, 3 failed,
  116 subtests passed, 3 warnings in 282.75 seconds**. All 18 browser tests
  passed. The three failures identified two further voice interruption modules
  requiring local playback mocks; the fixture now covers all voice modules,
  while preserving the explicit Orpheus tests.
- Final complete regression command:
  `.venv\Scripts\python.exe -m pytest -q --tb=short --show-capture=no`
  **603 passed, 116 subtests passed, 3 warnings in 181.66 seconds**. All 18
  browser tests passed. No remaining test failures. Warnings concern existing
  aifc/audioop and Pillow getdata deprecations. The existing timing-sensitive
  voice test passed; no permanent timing fix is claimed.
- `git diff --check`: no whitespace errors; Windows line-ending notices only.

The constrained implementation passes its automated tests. The broader task
and checklist remain unchecked because dynamic application coverage and a
comprehensive sensitive-data guarantee are not implemented.

## Limitations and remaining risks

- JavaScript is disabled deliberately: page event handlers cannot turn field
  editing into hidden submission. Dynamic applications, login flows, generic
  buttons, messaging, payments, purchasing, uploads and form submission are
  unsupported. Query/fragment navigation is also unsupported.
- Selected managed tab context is tracked; it is not system-wide foreground
  browser/window detection. No persistent profile or restart recovery exists.
- Observation covers a bounded control list, not a complete accessibility tree
  or arbitrary article extraction. Frames, shadow-tree discovery, drag/drop,
  rich editors, text-range selection and generalized result ranking are absent.
- Privacy uses conservative field metadata and text-pattern filtering. It
  cannot prove arbitrary prose or URL paths contain no unmarked secret. Use
  only nonsensitive pages; comprehensive sensitive-data classification remains
  an unresolved security requirement, not a verified guarantee.
- Browser/network effects already dispatched cannot be rolled back by cancel.
  A navigation URL can have server-side effects; approval binds the exact URL,
  but the adapter does not infer a site's business semantics or prove server
  state. External/manual browser mutations can race the final preflight.
- Tests validate real local Chromium behavior and mocked existing desktop
  adapters. No live authenticated website, production transaction, voice
  hardware or headful user-session validation is claimed.

Recommended next task: introduce a narrowly scoped site capability contract
with trusted semantic operations, privacy rules and independently verifiable
postconditions before enabling dynamic pages or consequential transactions.
