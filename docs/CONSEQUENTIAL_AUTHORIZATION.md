# Module 09 / Task 02 — Consequential interaction authorization

Delivery date: 2026-11-16. Builds on Task 01's approval records and trusted user
confirmation path. This delivery implements a deliberately restricted native
UI Automation path, not universal application or browser authorization.

## Scope and acceptance criteria

- A mouse coordinate, keystroke, model response, or UI label cannot grant consent.
- A supported native interaction must have an identifiable application, window,
  control, semantic operation, and readable, unambiguous operation arguments.
- Pending approval binds to those identities, the input arguments, and observed
  state; Task 01's expiration, request identity and single-use checks remain.
- Changed, missing, ambiguous, inaccessible or unsupported targets fail closed.
- The native primitive revalidates immediately before the effect. Verified
  button activation uses UIA Invoke on that exact control, with no fallback to
  sending global mouse input or Enter to an application's default button.
- Focused authorization/adapter regressions and the full suite must run. Mocked
  acceptance evidence is separate from live application validation.

## Implementation and architectural decisions

The existing registry, policy and UI Automation adapter remain the boundaries.
No package dependency was added and the approval subsystem was not replaced.

`jarvis_policy.interaction_operation` maps a closed set of native control labels
to operations such as send, purchase, submit, upload, share, delete, publish,
save, install and grant permission. Unknown or compound labels are rejected.
Labels describe a proposed effect; they never confirm it.

The UIA adapter checks the foreground process ID, creation time and executable;
window handle and runtime identity; target runtime ID, process, handle,
automation ID, control type and rectangle; and a digest of the accessible native
form state. It rejects cross-process targets, duplicate controls, unreadable or
password fields, incomplete trees and unsupported control types. It records
checkbox/radio state and edit/combo values in the digest. Form values and file
contents are not retained in approval context.

Operation-specific fields are mandatory: for example, Send requires recipient
and message, Purchase requires item, merchant, amount and currency, and Share
requires file/item, recipient/audience and permission. These are conservative
native-form conventions, not adapters certified for named commercial products.
File-backed upload/share/delete/save requires one existing absolute file path;
identity and content digest are included in the binding. The generic file limit
is 10 MiB. The UI tree limit is 256 controls and eight levels, with a traversal
budget of three seconds. Unknown state is not treated as empty state.

Every supported generic UI input now requires explicit confirmation, including
otherwise benign input. Static mechanical risk classifications remain for
compatibility; they cannot bypass the stricter interaction check at dispatch.
This is an intentional restriction until application-specific adapters can
prove a narrower operation safe. Existing vision location remains observational
and cannot bypass the structured target check.

Task execution pauses on dynamically discovered approval requirements. Its
approval prompt describes the actual semantic target, and resumption uses the
same task/step scope. Failed final verification consumes the approval; retries
require a new request. Final native-effect hooks also recheck the existing
delete-file and close-application bindings. Expiration is checked at the effect,
including after a final UI snapshot.

## Files inspected and changed

Inspected: `AGENTS.md`, product contract, baseline, checklist, Task 01 report;
policy, registry, task orchestration, planner, GUI loop, Windows primitives,
UIA and vision code; existing mouse, keyboard, click, task, authorization,
dispatch, UIA, vision and provider-fallback tests; installed pywinauto interface
definitions used by the adapter.

Runtime files changed for Task 02:

- `jarvis_policy.py`: semantic operation classification.
- `jarvis_uia.py`: strict snapshots, argument/resource binding and exact invocation.
- `jarvis_tools.py`: mandatory semantic authorization and final-effect scopes.
- `jarvis_windows.py`: checks inside native input, deletion and application-close effects.
- `jarvis_tasks.py`: dynamic approval pauses and target-specific prompts.

Tests added: `tests/test_jarvis_consequential_actions.py`, `tests/conftest.py`.
Tests updated: `tests/test_jarvis_approval_enforcement.py`,
`tests/test_jarvis_mouse.py`, `tests/test_jarvis_click_verify.py`,
`tests/test_jarvis_tool_contract.py`.
Documentation added: this report. Baseline, checklist and Task 01 report link
to this delivery. Other existing uncommitted changes belong to earlier work.

## Validation evidence

Initial focused run exposed four older dispatch expectations; these were
updated to require semantic authorization rather than accept raw coordinates
or a Boolean approval flag. Adapter state is supplied explicitly in tests.

Final focused security/adapter/vision run: **178 passed, 9 subtests passed**, in
50.72 seconds. It includes valid semantic approvals, changed process/window/
document/control identity, changed recipient/body/checkbox/file contents,
ambiguous and missing controls, unsupported pages, untrusted instructions,
replay, expiration, dynamic task pause/resume, and changes immediately before
native input or file deletion. Exact native invocation is tested independently
from mocked high-level dispatch.

Earlier full-suite attempts stalled in implicit live UIA access and did not
produce a completed result. A diagnostic seven-test vision run passed in 73.13
seconds; its timeout traceback identified native dependency loading through
`pywinauto.base_wrapper`. The unit-test fixture now disables implicit live UIA
backend creation. Adapter tests supply their own fake desktops; matching,
snapshot validation, policy and effect guards are still exercised. No test is
skipped by this fixture. This is unit-test isolation, not a fix for live UIA
startup latency.

Final complete suite:

```text
.venv\Scripts\python.exe -m pytest -q -o faulthandler_timeout=60
585 passed, 3 warnings, 116 subtests passed in 145.26s
```

No remaining test failures. The three warnings concern deprecated `aifc`,
`audioop` and Pillow `getdata`. The previously intermittent voice timing test
passed in this run; its permanent resolution is not claimed. `git diff --check`
reported no whitespace errors (only line-ending notices). No live application
transaction or destructive desktop acceptance test was performed; effects use
test doubles and file tests use temporary test files.

The constrained native authorization path passes its automated acceptance
cases. This does not mark broader application coverage or Module 09 complete.

## Unsupported actions and remaining risks

- Browser pages, embedded web documents and terminal commands are blocked on
  the generic input path. There is no verified URL/tab/navigation identity or
  command-context adapter yet. Browser message sending, checkout, form upload
  and sharing are therefore unsupported, even after a user says yes.
- Right/double clicks, ambiguous/default buttons, unknown shortcut effects
  (including paste and save shortcuts), virtualized controls, inaccessible
  fields, complex documents and incomplete forms are blocked. File-backed UI
  operations on directories, relative paths, new files or files over 10 MiB need
  a dedicated adapter. Remote-service file/object identity is not implemented.
- Native form support depends on faithful UIA metadata and the explicit field
  conventions above. Tests prove the contract using fake forms, not that any
  particular messaging or purchasing application satisfies it. Hidden backend
  state, malicious applications and opaque cached payloads are outside this
  generic adapter's guarantees.
- Final checks and OS/application effects are not atomic transactions. External
  state can still change after the last observation. Exact UIA Invoke avoids
  coordinate/default-button substitution, but cannot lock another application's
  business state. A dispatched effect cannot be undone by revoking an already
  consumed approval.
- The three-second traversal budget cannot interrupt a blocking native import,
  COM property read or Invoke call. Process isolation/watchdogs and shared
  cancellation remain follow-up work.
- Direct Python primitive APIs remain trusted internal interfaces, not a
  sandbox. Full prompt-injection isolation, recursive audit redaction, precise
  process-targeted application closing, and reliable business-outcome
  verification are not completed here. A visual change is not proof that a
  message was delivered or a purchase succeeded.

Recommended next implementation: one application-specific browser/desktop
adapter with stable document identity, typed consequential arguments and
postcondition evidence, plus a controlled live acceptance scenario. Keep broad
Module 09 checklist items unchecked until their full requirements are verified.
