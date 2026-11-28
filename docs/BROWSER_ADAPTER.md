# Browser adapter: CDP (Chrome DevTools Protocol)

Status: rewritten 2026-11-28 (branch task-docs-cdp). Supersedes the
2026-11-16 Playwright managed-browser adapter doc — that design was
deleted in task-cdp-browser @ fc60ea8. Design: file 74
(74_BROWSER_LAYER_DESIGN.md, ratified by the user 2026-11-14).
Implementation: `jarvis_browser.py` on task-cdp-browser @ fc60ea8.

## What it is

Jarvis drives the user's installed Chrome through the Chrome DevTools
Protocol (`websocket-client`), in a separate, persistent, unsigned-in Jarvis
profile. One live session, one page target, headed so the user can see what
Jarvis is doing. There is no managed browser, no bundled Chromium, no
Playwright, no separate JavaScript-capability context.

## Session: launch, attach, one live Chrome

- Chrome is resolved directly (`jarvis_browser.py:154`):
  `%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe`, then Program
  Files. It is NOT resolved through `find_application` (file 74 §1).
- Port 9223 (`jarvis_browser.py:36`). Profile:
  `%LOCALAPPDATA%\Jarvis\chrome-profile` (`jarvis_browser.py:37`, `:169`).
- `_launch_chrome` (`jarvis_browser.py:198`): checks the port is free first;
  a busy port raises `BrowserSessionError` ("port 9223 is already in use").
  Launches Chrome with `--remote-debugging-port=9223`,
  `--user-data-dir=<profile>`, `--no-first-run`,
  `--no-default-browser-check`, `about:blank`, then polls
  `http://127.0.0.1:9223/json/version` up to 20 s and taskkills the tree on
  timeout. Every failure path raises `BrowserSessionError`. Nothing here ever
  calls `sys.exit` — the v1 probe did, and that behaviour was deliberately
  removed in the move.
- `_attach` (`jarvis_browser.py:239`): the first `type=page` target from
  `GET /json/list`.
- `ensure_session` (`jarvis_browser.py:283`): attach-or-launch. Reuses the
  live session while `_session_alive` (`jarvis_browser.py:269`: process
  alive + `/json/version` answers + a probe evaluate succeeds); otherwise
  attaches to an already-listening Chrome, else launches fresh. Jarvis never
  relaunches Chrome per command — the tab stays up across "open YouTube",
  "search lofi", "play".
- `_close_session` (`jarvis_browser.py:329`): closes the websocket, then
  `taskkill /F /T` on the Chrome tree the session started. No Chrome process
  is left running after `browser_close`.
- `CDPClient` (`jarvis_browser.py:102`): minimal websocket client — `send`
  (id-matched, 10 s timeout), `ev` (`Runtime.evaluate`, `returnByValue`,
  `awaitPromise`), `close`.

## Settle wait (file 74 D4)

After every navigation, `_settle` (`jarvis_browser.py:375`) waits for
`document.readyState == "complete"` (0.3 s poll, 15 s cap) AND then polls
until the anchor count is stable across two consecutive reads 0.5 s apart
(3 s max). If the count never stabilises, it proceeds with
`settled=False` — a warning, not a hard fail. `readyState` alone is not
enough: YouTube renders its search box asynchronously after "complete"
(probe v2, 2026-11-14).

## Finding the search box (file 74 D5)

`_find_search_box` (`jarvis_browser.py:476`) inventories every
`input`/`textarea` in the document with deep shadow-root traversal and
returns the first visible match for the search set (`type="search"`,
`role="searchbox"`/`"combobox"`, `name="q"`/`"search"`/`"search_query"`,
`aria-label`/`placeholder` containing "earch"). Three outcomes:

1. `found` — a visible search input (YouTube matches here).
2. `collapsed` — matches exist but all render 0x0 (the Wikipedia pattern).
   `_find_search_toggle` (`jarvis_browser.py:513`) then clicks the visible
   search toggle (Wikipedia: `a[href="/wiki/Special:Search"]`) and re-runs
   step 1.
3. `missing` — nothing matches. `browser_search` falls back to the direct
   search URL (`jarvis_browser.py:68`: YouTube
   `/results?search_query=<q>`, Wikipedia `/w/index.php?search=<q>`,
   Google `/search?q=<q>`) and reports `method: "direct_url"`.

Typing is the probe's S3 verbatim (`jarvis_browser.py:406`): click the box
centre, `Input.insertText`, Enter keyDown/keyUp (vk 13), poll up to 15 s
for the URL to change AND `readyState == "complete"`.

## Result clicking and playback (probe S5/S6)

- `_find_result` / `_click_result` (`jarvis_browser.py:584`, `:598`):
  per-site selectors (`jarvis_browser.py:81`: YouTube
  `a#video-title[href^="/watch"]`,
  `ytd-video-renderer a#thumbnail[href^="/watch"]`; Wikipedia
  `.mw-search-result-heading a`, `a[data-serp-pos="0"]`; Google
  `#search a:has(h3)`, `#search a[href^="/url?q="]`),
  `scrollIntoView` centre, visibility check, 5 s retry loop, click at the
  centre, poll up to 15 s for the URL to change.
- `_check_playing` (`jarvis_browser.py:628`): reads
  `document.querySelector('video')` twice ~3 s apart; playing iff `paused`
  is False and `currentTime` advanced. The `ad` flag (from
  `.ytp-ad-player-overlay` / `.video-ads`) is reported in `data`, never
  hidden.

## Tool surface (file 74 D6)

| Tool | Args | Risk (`jarvis_policy.py`) | Returns (`data`) |
|---|---|---|---|
| `browser_open` | `url: str` | LOW | `url`, `title`, `settled` |
| `browser_search` | `query: str`, `site: str` (`youtube` / `wikipedia` / `web`) | LOW | `url`, `title`, `method` (`typed` / `direct_url`), `finder`, `matches`, `settled`, `site`, `query` |
| `browser_click_result` | `index: int` (default 0) | MODERATE | `url_before`, `url_after`, `title`, `href`, `index` |
| `browser_playing` | — | LOW (read-only) | `playing`, `t`, `ad`, `readyState` |
| `browser_close` | — | LOW | `closed: True` |

Registered in `_TOOLS` (`jarvis_tools.py:766-770`) and `TOOL_SCHEMAS`
(`jarvis_tools.py:807-824`), so the Groq brain can call them directly.

Helpers (not tools): `play_first_result` (`jarvis_browser.py:806`) — click
result 0 + verify playing, used by "play the first video" / "play it";
`browser_status` (`jarvis_browser.py:822`) — one-line session summary for
"observe browser"; `conversation_context` (`jarvis_browser.py:834`) — one
line for the brain's system prompt, `""` when no session, never starts a
browser, never exports page content; `explain_last_action`
(`jarvis_browser.py:846`) — factual one-liner for "why did you..."
questions.

## What the browser layer does NOT do

No login: the profile is unsigned-in by design; a page that demands login
returns `reason: "login_required"` (`browser_open` checks
`accounts.google.com` / `google.com/signin`, `jarvis_browser.py:671`). No
form submission, no purchases, no downloads, no multi-tab sessions (one
page target), no reading of pages outside the single session tab, no use of
the user's logged-in Chrome profile. JavaScript is NOT disabled — the user's
real Chrome runs it (`jarvis_planner.py` answers "enable javascript for
..." with "JavaScript is already enabled in the browser"); there is no
separate script capability to enable and no JS allowlist.

## Verification — what is proven, what is not

Proven (mocked suite, verified first-hand on task-cdp-browser @ fc60ea8,
Linux):

- `tests/test_jarvis_browser.py` (30 tests) +
  `tests/test_jarvis_play_youtube.py` (19 tests): 49 collected, all passing.
  Full suite on the same commit: **631 passed / 28 failed / 4 skipped**
  (663 collected, 116 subtests); the 28 failures are the pre-existing
  non-browser buckets (16 approval-context + 12 platform baseline), zero new
  failures.
- The launch/attach/navigate/type/click/playing chain is proven on the REAL
  sites only by the v1/v2 probes (2026-11-12/14): the YouTube full chain
  passed (typed "lofi", clicked `/watch?v=rFZHOHl-L8A`, video playing, time
  advancing 4.29 → 7.30); Wikipedia via the direct search URL (its search
  inputs render 0x0 until toggled).

NOT proven: the CDP layer as implemented has never run against a real Chrome
— launch, attach, settle, typing, clicking and playback checks are proven
only against the fake transport in the mocked suite. The Dec 7 live gate
(file 80) is the proof. Do not claim live behaviour from the suite.

## SCOPE-OPEN

The 2026-11-16 doc framed this work as Module 05 / Task 01 of a 15-module,
111-item program (`docs/PROJECT_CHECKLIST.md`). That scope is NOT ratified:
the user has not decided between total computer use (the Dec 9 finish line)
and the 111-item program, and the decision is still his. This doc describes
only the browser layer as built; it makes no claim about the wider program.
Do not use it to mark checklist items complete.

## Removed with the Playwright design (do not reintroduce)

- Playwright 1.65.2, bundled Chromium
  (`python -m playwright install chromium`), h11,
  `jarvis_browser_egress.py` (pinned single-request HTTP),
  `jarvis_browser_policy.py` (`JavaScriptPolicy`).
- `browser_observe` / `browser_action` / `browser_control`,
  `request_navigation` / `request_video` / `get_adapter` /
  `observe_browser`, tab/document IDs and element-state digests, DOM
  observations, ephemeral Chromium contexts, the "JavaScript disabled"
  posture, the URL allowlist, and the "no ordinary Chrome-profile
  attachment" claim — the CDP design does the opposite: it drives the user's
  real Chrome in a separate profile.
- The 2026-11-16 test counts (603 passed, 590/6, 599/3, 600/3) and the
  headless-Chromium fixture runs belong to the deleted design and are not
  evidence for this one.
- Note: `jarvis_adapters.py` (23 lines, `ApplicationAdapter` Protocol)
  still exists in the tree but has no importers; `jarvis_computer.py`
  uses the separate `ApplicationAdapter` defined in
  `jarvis_action.py:90`. The browser implements no adapter protocol.
  `computer_use`'s browser-adapter import (`jarvis_tools.py:729`,
  `from jarvis_browser import get_adapter`) now raises `ImportError` inside
  its try/except and is skipped — `computer_use` runs without browser
  support. That import is dead weight carried by the loop, not a live
  browser path.
