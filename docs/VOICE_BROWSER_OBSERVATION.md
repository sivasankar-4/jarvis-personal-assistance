# Windows voice-to-browser investigation

Scope covers the Module 05 static browser adapter and its Module 11 voice
entry point. Evidence was collected on the Windows PC with its configured
virtual environment, Realtek microphone array and installed Edge channel.

## Reproduction and execution trace

Before edits, submitting “Open YouTube” at the real recognized-text entry
point twice returned “Browser observation unavailable or interrupted.”
After the first attempt the adapter had no browser, zero tabs, and its
cancellation flag was false. A separate Playwright launch with the same
headed, sandboxed settings reproduced `BrowserType.launch: spawn UNKNOWN`
for bundled Chromium. A managed Edge launch succeeded (157.0.4341.60).
The Windows reason underneath the spawn error was not established.

1. `listen_loop` calls `capture_command`. Its recognizer listens through the
   selected microphone and `transcribe_audio` returns a transcript.
2. `handle_recognized_text` rejects unusable or duplicate input.
   `_handle_recognized_text` strips the wake word and calls `jarvis_brain.think`.
3. `_think_turn` first checks pending authorization. For a new “Open YouTube”
   request, `jarvis_intents.route → youtube_intent` resolves the website
   **before** the general desktop planner. The original “open your tube” missed
   this rule and matched the planner's generic named-application launch.
4. `execute_tool("open_website") → jarvis_windows.open_website →
   jarvis_browser.request_navigation → get_adapter().observe()`.
   `BrowserAdapter.observe → _run(_observe()) → _start` attempted startup.
   The old catch in `_start` discarded the launch exception, and the outer
   catch in `observe` returned the same generic response for every failure.
   The tool message returned directly through intent resolution to speech.
5. On successful startup, observation supplies the current session, tab and
   document to the protected browser action. The confirmation turn uses the
   existing gateway. Fresh observation verifies the destination. The voice
   entry point, tool dispatch and observation use the same adapter singleton.

## Changes and evidence

- `jarvis_browser.py` retries the installed Edge channel for two specific
  bundled headed Windows launch failures. Edge uses a fresh Playwright
  profile with the same sandbox and disabled JavaScript. Errors retain their
  cause. Diagnostics distinguish startup, cancellation, timeout and page
  observation and log safe exception types, session IDs and tab counts.
  Disconnection creates a fresh session identity, singleton creation is
  synchronized, and root navigation verification accepts the browser's
  canonical trailing slash.
- `jarvis_intents.py` and `jarvis_planner.py` recognize only the complete
  navigation targets “your tube” and “you tube” as aliases. The route still
  requires exact browser approval.
- `jarvis_brain.py` and `jarvis_intents.py` handle a bare goodbye locally and
  replace a narrow set of unsolicited standalone provider sign-offs with a
  request for clarification. The voice loop exits on keyboard interruption.
  No local speech classifier matched arbitrary utterances to a shutdown.
  The original anomalous utterance, its transcript and its provider response
  were unavailable as a matched set. The configured conversational path can
  include earlier turns. Background speech, transcription error and history
  influence remain unproven for that incident.
- In the first bounded microphone capture the recognizer returned speech
  outside the allowed test phrases. The harness dispatched nothing. On the
  next run the user spoke after audible cues and the configured recognizer
  returned “Open YouTube” and “Yes.” The production turn handler and approval
  gateway returned **Browser action verified**. A fresh observation reported
  **https://www.youtube.com**. The harness supplied the spoken cues and read
  the result. It did not run the continuous interrupt listener.
- A second Windows integration run passed “Open YouTube” and “Open your tube”
  through the recognized-text entry point, with exact test confirmations.
  Both actions verified in **one tab with the same session and tab IDs**.
  This alias and repetition run used real headed Chromium via Edge and
  injected transcripts. It did not remeasure recognition accuracy.
- `tests/test_jarvis_voice_browser_diagnostics.py` covers both aliases,
  nonmatching names, unrelated speech, farewell questions, and cancellation
  diagnostics. The real-site and microphone checks above ran separately.

Next live diagnostic if the farewell recurs: compare the displayed transcript
to what was spoken and note the exact reply. This distinguishes recognition
from downstream intent handling without retaining microphone recordings.

## Regression results

The complete suite passed 702 tests and 116 subtests in 401.01 seconds,
with 3 existing deprecation warnings and zero failures. During that run,
diagnostic routing to the voice logger and the corresponding sign-off guard
for degraded provider responses were finalized. With those edits present,
the focused voice/browser suite passed 22 tests in 3.76 seconds (2 warnings)
and the provider fallback/intelligence suite passed 9 tests in 8.06 seconds.
