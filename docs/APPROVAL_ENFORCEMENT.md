# Module 09 / Task 01 — Approval enforcement

Date: 2026-11-15. Status: implemented; requested automated acceptance criteria
passed. This is a bounded approval-enforcement delivery, not completion of the
entire Security & Permission Gateway.

Follow-up: [Task 02](CONSEQUENTIAL_AUTHORIZATION.md) extends this lifecycle to
constrained native UI interactions. The remaining-limits section below records
the state at Task 01 delivery; consult Task 02 for subsequent changes.

## Implementation

- `jarvis_policy.py`: approval records carry a unique request identity,
  isolated arguments/context, a monotonic deadline and a separate confirmed
  state. Confirmation uses a closed phrase grammar. Lock-protected consumption
  requires the matching request identity, exact arguments, execution context,
  confirmation and an unexpired deadline. Consumption clears the record even
  when the attempted authorization fails. Records are process-local and are
  never restored after restart.
- `jarvis_tools.py`: the registry validates and copies arguments before policy
  checks. `approved=True` is only a request to consume authorization; it cannot
  grant it. Immediately before protected dispatch, the boundary captures fresh
  context and consumes matching consent. Missing/invalid authorization blocks
  the effect. Unknown/malformed requests invalidate pending consent. New
  protected requests replace obsolete requests with unconfirmed records;
  unrelated unprotected dispatches invalidate pending consent.
- `jarvis_brain.py`: trusted user confirmation binds the dispatch to the
  original approval identity. Ambiguous confirmations do not execute. Unrelated
  requests invalidate pending approval and cancel a task paused for it. Expired
  or revoked task approvals cannot leave a waiting task blocking new work.
  Identity-specific cleanup preserves the next step's pending approval.
- `jarvis_tasks.py`: task approval requests use the same validated registry
  request path. Request and execution share task-instance/step context. Direct
  task resume cannot manufacture consent.

Existing risk classifications and tool signatures are preserved. No dependency
was added. Policy evaluation remains advisory for planning; authorization is
enforced by the registry at dispatch.

## Execution context and configuration

Approval binds to direct-command or task-instance/step scope and its unique
request identity. Context is obtained locally, not from model-supplied fields:

- File deletion: resolved path, device/file identity, size and modification time.
- Destructive shortcuts: foreground window handle, process ID/name and title.
- Application closing: visible desktop window handle/process identity set.
  Any change to that set invalidates consent conservatively.

Unavailable desktop/file context blocks the request or execution. A future
protected tool without a context provider fails closed.

`JARVIS_APPROVAL_TTL_SECONDS` configures the lifetime at request creation
(default: **60 seconds**). It must be a finite positive number; invalid values
disable new approvals. Repeating an identical request does not extend its
deadline. Changing configuration does not retroactively extend existing records.
Cancellation/revocation clears pending consent. A new request always requires
fresh confirmation after invalidation.

Only trusted user-input handling may invoke confirmation/authorization helpers;
these helpers are not model tools. Tests and internal callers that formerly
passed `approved=True` alone must request, explicitly confirm, and dispatch in
the original authorization scope.

## Inspected and changed files

Inspected: `AGENTS.md`, `docs/PRODUCT_CONTRACT.md`,
`docs/ENGINEERING_BASELINE.md`, policy, registry, brain, tasks, Windows primitives,
routine validation, and relevant security, tool-contract, task, delete-file and
voice-interruption tests.

Modified runtime files: `jarvis_policy.py`, `jarvis_tools.py`,
`jarvis_brain.py`, `jarvis_tasks.py`.

Added: `tests/test_jarvis_approval_enforcement.py` and this report.
Updated tests: `tests/test_jarvis_m1_security.py`,
`tests/test_jarvis_delete_file.py`, `tests/test_jarvis_tool_contract.py`.
Updated documentation: the baseline and project checklist link to this report.

Older tests that assumed a Boolean bypass or preservation across unrelated
requests were updated to use the real confirmation lifecycle and the requested
invalidation behavior. External effects in the new tests are mocked.

## Actual validation

Initial focused run: 54 passed, 7 failed. Failures exposed older expectations
for direct Boolean authorization, context-free pending records, and preservation
of obsolete approvals. These expectations were updated as described above.

Focused approval/security/task/delete/dispatch run after implementation:
**90 passed**, 10.34 seconds.

Final complete suite, including the subsequent fail-closed empty-desktop check
and expired-task cleanup:

```text
.venv\Scripts\python.exe -m pytest -q
529 passed, 3 warnings, 116 subtests passed in 65.44s
```

Acceptance cases cover valid conversational approval, expiration, configured
deadlines, argument tampering, action substitution, cancellation, replay,
replacement, unrelated conversation/tool requests, ambiguous confirmations,
direct registry and task-resume bypass attempts, context changes, concurrent
consumption, and two consecutive consequential task steps.

No remaining test failures in the final run. Warnings concern deprecated
`aifc`, `audioop`, and Pillow `getdata`. The historical voice timing failure
passed this time; no voice fix or permanent resolution is claimed.

## Remaining security limits and next dependency

- This is an in-process registry boundary, not isolation from arbitrary trusted
  Python code that can call Windows primitives or modify policy internals.
- Existing moderate-risk click/type/shortcut classifications are unchanged.
  Semantic consequences such as clicking Send or Buy still need scoped action
  authorization. Prompt-injection isolation is not completed by this change.
- Context snapshots are not atomic OS transactions. State can change after the
  last check and before the OS effect. File metadata does not prove unchanged
  directory contents; desktop window sets do not identify hidden processes or
  browser document identity. Application closing still uses its existing
  name-based implementation. Unrelated window changes can require reapproval.
- Clearing consent prevents future consumption; it cannot undo an effect already
  dispatched. Shared cancellation propagation and safe recovery remain separate
  work. An invalidated approval requires a fresh request, not automatic replay.
- No live destructive-action, microphone or cross-application acceptance test
  was performed. Existing audit redaction and broader permission scopes still
  need the follow-up work identified in the baseline.

Recommended next task: bind consequential operations to precise application,
process/window/document or file targets, then revalidate those targets in the
adapter at the point of effect. Add shared cancellation checks across task and
GUI loops before expanding autonomous action coverage.
