# Voice-to-action reliability — 2026-11-17

Scope maps to Modules 01 (intent), 02 (turn orchestration), 06 (temporary
clarification context), 10 (verification/reliability) and 11 (voice). No broad
module checklist item is marked complete by this change.

## Investigation

Read AGENTS.md, PRODUCT_CONTRACT.md, ENGINEERING_BASELINE.md and the module
checklist, then traced jarvis_voice.py through jarvis_brain.py,
jarvis_planner.py, jarvis_actions.py, jarvis_tasks.py and jarvis_tools.py.
Inspected browser execution and existing voice/STT/compound-command tests.

Source-confirmed defects:

1. The legacy YouTube regex accepted `find me the latest`, captured `me the
   latest`, and dispatched it as a query. Compound fallback opened the site
   before validating the remaining instruction. The planner lacked a semantic
   distinction between ordinary search, newest uploads and trending content.
2. There was no explicit clarification state or shared reasoning-turn guard.
   Interrupt follow-ups called the brain directly instead of the normal input
   gate. Cloud speech checked cancellation before synthesis, but not after a
   delayed response. `speak()` cleared worker state after its ten-second join
   even if the worker was still alive. These are concrete late-response paths;
   the exact live incident cannot be uniquely attributed without a recording
   or event trace.
3. The legacy fallback opened YouTube for any unmatched sentence containing
   its name, even if opening the homepage did not satisfy the request.
4. Greetings/thanks and punctuation could reach a history-conditioned model
   with action tools. Tool execution lacked a current-turn action gate and
   allowed up to three model tool calls. Dispatch exceptions could be treated
   as provider failures and retried through another model.
5. Recognition discarded confidence metadata, accepted punctuation, and had
   no capture-identity deduplication. History could therefore turn meaningless
   new input into another request for an earlier action.

## Changes

- Added jarvis_intents.py: explicit navigation/search/play/latest/trending
  classification and a 60-second clarification record containing the original
  request. Social turns preserve live clarification without executing it;
  completion, cancellation, unrelated commands and expiry transition it out.
- Modified jarvis_brain.py: reject meaningless input before reasoning,
  serialize turns, route semantic clarification before task planning, suppress
  model action tools for non-action turns, dispatch at most one model tool
  request, and report uncertain dispatch without automatic provider retry.
- Modified jarvis_actions.py: correct `find me` parsing, intercept latest and
  trending intents before compound side effects, and remove the arbitrary
  YouTube-mention-to-homepage fallback.
- Modified jarvis_voice.py: punctuation/empty and available-confidence gates,
  Whisper segment metadata and Google confidence handling, capture fingerprints
  for duplicate delivery, serialized reasoning/response handling, shared gate
  for interrupt follow-ups, and cancellation epochs for stale cloud audio.
- Added tests/test_jarvis_voice_action_reliability.py; updated the existing
  STT request-contract tests in tests/test_jarvis_stt_whisper.py.
- Existing policy, browser target validation, approvals and risk classifications
  are unchanged. Multiple explicit steps still use the task orchestrator;
  one utterance is not reinterpreted as several independent model requests.

## Limitations

Newest-upload ordering and current trending rankings are not implemented by
the existing constrained browser adapter. Such requests now preserve intent
and explain that limitation, offering an explicit ordinary search instead of
claiming completion. No authenticated YouTube activity was performed.

Tests use fake recognizer/provider responses and mocked tool effects, plus the
existing real local Chromium regression tests. They do not establish live
microphone accuracy. Recognition providers that omit confidence cannot have
unknown confidence measured here. Duplicate fingerprints identify the same
audio payload, not two acoustically different recordings of the same speech.
The single-assistant process keeps these fingerprints only in memory.

Clarification support is bounded to these YouTube intents; unrestricted
cross-application intent resolution remains roadmap work. Input serialization
prevents overlapping response dispatch but does not make a slow network request
instant or establish hardware playback latency guarantees.

Recommended next task: instrument capture/turn IDs and action outcomes without
transcript content, then repeat the five scenarios in a supervised live voice
test; add a verified site adapter before claiming newest/trending results.

## Actual validation

Initial focused run: 47 passed, 3 failed. The failures came from capture test
doubles without audio-byte access; fingerprint extraction now tolerates such
inputs while real AudioData supplies stable capture bytes.

- Updated focused run (voice reliability, voice capture/playback and Whisper
  contracts): **47 passed, 2 warnings in 40.14 seconds**.
- First full run: **616 passed, 3 failed, 116 subtests passed, 3 warnings in
  576.24 seconds**. One existing browser startup test failed; two compound
  YouTube tests exposed bypass of the existing task orchestrator. Restored the
  orchestrator route for explicit open-and-search/play commands. No security
  assertion or browser timeout was weakened.
- Final complete command:
  `.venv\Scripts\python.exe -m pytest -q --tb=short --show-capture=no`
  **621 passed, 116 subtests passed, 3 warnings in 128.78 seconds**.
  No remaining test failures. The warnings are existing aifc/audioop and Pillow
  deprecations. All browser and approval security regression tests passed.
- `git diff --check`: no whitespace errors; Windows line-ending notices only.

The automated regression cases pass. A supervised live microphone/browser
retest remains necessary before claiming the reported live experience has
been independently reproduced and resolved on the user's hardware.
