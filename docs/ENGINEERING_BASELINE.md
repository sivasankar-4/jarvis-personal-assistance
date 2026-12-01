# JARVIS engineering baseline

Assessment date: 2026-11-15 (Asia/Calcutta).

Follow-up: [Module 09 / Task 01 approval enforcement](APPROVAL_ENFORCEMENT.md)
implements the approval-lifecycle recommendation below and records a complete
529-test passing run. The findings below remain the original dated baseline;
consult the follow-up for resolved issues and remaining scope.

Further follow-up: [Task 02 consequential interaction authorization](CONSEQUENTIAL_AUTHORIZATION.md)
adds constrained native semantic target binding and checks at the effect.

## Scope and acceptance criteria

This delivery establishes the standing contract and a source-based baseline.
It does not implement the entire IPOS vision or change runtime behavior.

- Preserve the supplied contract verbatim in `PRODUCT_CONTRACT.md`.
- Make it discoverable to future repository work through root `AGENTS.md`.
- Map existing components to the intended architecture and identify gaps.
- Run the existing regression suite and record actual results.
- Recommend a bounded next task with acceptance criteria.

## Inspected source

Inspection covered relevant interfaces and execution paths, not a complete
line-by-line audit of every module:

| Intended subsystem | Existing source and observed behavior | Gap |
| --- | --- | --- |
| Intelligence Core | `jarvis_brain.py`: provider fallback, bounded conversation history, tool calls, memory commands; `jarvis_planner.py`: deterministic requests and grounded clicks | No durable, structured cross-application reference context |
| Runtime and orchestration | `jarvis_tasks.py`: plan validation, dependencies, approval pauses, reports; `jarvis_loop.py`: bounded observation/action loop | Task manager is in memory; GUI loop is separate from managed task lifecycle |
| Computer context | `jarvis_windows.py`: window observations; `jarvis_uia.py`: bounded name matching; `jarvis_vision.py`: screenshots and element location | No dedicated context store with application/session/result-list identities and freshness |
| Computer use and adapters | `jarvis_tools.py`: typed registry and policy boundary; `jarvis_windows.py`: Windows and filesystem actions; `jarvis_actions.py`: intent routing | No general adapter capability contract or structured browser tab/DOM session engine observed |
| Persistence and memory | `jarvis_memory.py`: approved SQLite personal memory; `jarvis_routines.py`: SQLite routines and schedules | Routines and personal memory do not provide task checkpoint or application-session recovery |
| Security | `jarvis_policy.py`: risk tiers and pending approvals; `jarvis_tools.py`: argument validation; `jarvis_windows.py`: target checks and audit log | Approval enforcement, scopes, revocation, and untrusted-content isolation need further work |
| Verification and recovery | `jarvis_tasks.py`: tool-specific checks; `jarvis_loop.py`: fresh screenshot questions; Windows click-change detection | Dispatch or visual change is sometimes labeled verified without proving the requested outcome; no general recovery protocol |
| Interfaces | `jarvis_voice.py`: transcription, speech and speech interruption; `jarvis_workplace.html`: HUD polling `/api/state` | Speech interruption does not establish cancellation of in-flight task execution; HUD endpoint not validated |
| Evaluation | Existing `tests/` suite covers routing, policy, tasks, memory, UIA, vision, Windows, routines, and voice | Passing unit tests do not establish live cross-application reliability or security completeness |

Also inspected `README.md`, `requirements.txt`, `.gitignore`, and relevant
security/code-inspection tests. Existing README claims such as WhatsApp
automation exceed the inspected implementation: the message helper explicitly
reports automated sending as unsupported.

## Priority findings

1. **Approval enforcement is incomplete.** `execute_tool(..., approved=True)`
   passes a Boolean to policy and executes without consuming an exact pending
   approval. `consume_approval` exists but is not called on that path.
   `created_at` is recorded without an expiration check. Pending arguments are
   shallow-copied and the pending object is returned directly. Existing helper
   tests alone cannot prove end-to-end protection.
2. **Low-level actions can have consequential effects.** Generic clicks,
   typing, and most shortcuts are classified moderate without binding the
   semantic effect to an approved application/domain target. A click on a send
   or purchase button needs stronger controls than coordinate validation.
3. **Cancellation is not a universal execution barrier.** `execute_task` and
   `run_gui_loop` lack a shared cancellation check before each action. The
   planner's bare stop/cancel branch returns a cancellation message without
   cancelling a task. Voice speech-stop behavior is a separate mechanism.
4. **Verification overstates some results.** URL dispatch, injected keys, and
   generic successful tool results can become `VERIFIED`. Pixel or foreground
   changes prove a change, not necessarily success of the user's objective.
5. **Context and restart recovery are missing foundations.** History is bounded
   conversation text; task objects and the active task manager are in memory.
   No inspected component provides persistent result-list identity, stale
   reference rejection, or re-observation before resuming after restart.
6. **Untrusted observations and sensitive metadata need stronger boundaries.**
   The loop assembles goal, observation, and transcript into one model message.
   Audit filtering excludes selected top-level keys, but does not recursively
   sanitize arbitrary nested data. Treat these as review priorities, not proof
   that every possible data leak or injection path has been enumerated.

## Architectural decisions

Retain the existing module boundaries and registry. Introduce capabilities
incrementally behind those interfaces. Fix foundational permission enforcement
before adding broader autonomous browser or desktop actions. Add context as a
separate subsystem with explicit observation provenance, stable identities,
freshness, and retention rules; do not repurpose personal memory or transcripts.
Recovery must re-observe external state and never restore old approvals.

## Recommended next implementation task

Harden approval lifecycle enforcement at `jarvis_tools.execute_tool`, preserving
the current conversational approval flow and risk tiers.

Acceptance criteria:

- A high-risk call with `approved=True` but no matching pending action cannot
  execute; matching authorization is consumed atomically once.
- Changed tool/arguments, expired requests, cancellation, and revocation block
  execution. Repeating an identical request cannot extend its lifetime.
- Arguments are isolated from caller mutation; approval lifetime uses a
  monotonic clock and requests are never restored after process restart.
- Task resume and direct conversational confirmation both pass through the
  same enforcement path. A task reaching a second approval pause retains that
  new request rather than clearing it after the first confirmation.
- Unit and integration tests cover missing, mismatched, expired, mutated,
  replayed, and concurrent approvals plus two consecutive consequential steps.
- Existing routing, policy, task, routine, and voice regressions are run and
  failures are reported. Tests use mocked effects and never perform real
  destructive operations.

This task alone will not solve semantic click authorization or state binding.
Follow it with scoped action targets and fresh-state checks, a shared execution
cancellation mechanism, and persistent context/session identities. Then deliver
a narrowly scoped browser adapter with DOM observations and end-to-end evidence,
while retaining and incrementally improving existing Windows/UIA support.

## Validation

- `.venv\Scripts\python.exe -m pytest -q`: **499 passed, 1 failed,
  116 subtests passed, 3 warnings**, 69.69 seconds.
- Failure: `tests/test_jarvis_voice_reliability.py`,
  `VoiceReliabilityAndConciseResponseTests.test_tts_worker_completes_synchronously_with_audible_playback`.
  Measured duration was 0.25 seconds against a strict `< 0.25` assertion.
- Focused rerun of that test: **1 failed, 2 warnings**, 7.18 seconds;
  measured duration was approximately 2.406 seconds. The failure is unresolved;
  the evidence does not justify dismissing it as a one-off timing fluctuation.
- Warnings concern deprecated `aifc`, `audioop`, and Pillow `getdata` usage.
- SHA-256 comparison confirmed `PRODUCT_CONTRACT.md` is byte-identical to
  the user attachment.
- No new tests were added because this delivery changes documentation only.
  No live application, microphone, browser login, or cloud-provider acceptance
  test is claimed. Runtime and test files were not modified.

Created files: `AGENTS.md`, `docs/PRODUCT_CONTRACT.md`, and this report.
The existing voice timing failure needs investigation alongside the proposed
security work; passing tests must not be claimed until it is resolved.
