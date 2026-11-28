# Browser routing and conversational context — CDP

Status: rewritten 2026-11-28 (branch task-docs-cdp). Supersedes the
2026-11-17 Playwright routing doc. Design: file 74 D8/D9. Implementation:
task-cdp-browser @ fc60ea8.

## The routing layers

A browser request reaches the CDP session through three layers, in order:
intents (`jarvis_intents.py`), planner (`jarvis_planner.py`), multi-step
parser (`jarvis_tasks.py`). The brain's direct tool-calling is a fourth
path (`TOOL_SCHEMAS`, `jarvis_tools.py:807-824`). See
BROWSER_ADAPTER.md for the session and the five tools themselves.

### 1. Multi-step parser (`jarvis_tasks.py`, file 74 D8)

`_parse_direct_part` routes by site (`jarvis_tasks.py:270-296`):

| Spoken form | Route |
|---|---|
| "open `<url>`" for a public-site URL (`is_public_site`, `jarvis_browser.py:662`) | `browser_open` |
| "open `<url>`" for any other URL | `open_website` (default browser) |
| "open youtube / google / github / maps / wikipedia" (SITES names) | `browser_open` |
| "open whatsapp" | `launch_application` (installed Store app) |
| "open gmail / calendar / drive" | `open_website` — login-needing sites stay on the default browser because the Jarvis profile is unsigned-in |
| "open `<anything else>`" | `launch_application` |

The DOM-automation refusal pattern ("browser DOM automation is not
supported yet") was deleted — browser DOM work is supported now.

Context tracking (`jarvis_tasks.py:356-369`): `search_youtube` /
`play_youtube` set context `"youtube"`; `browser_open` / `open_website`
set context by reverse SITES lookup (or `"youtube"` for youtube.com URLs);
`launch_application` sets context to the app name. A
`search_youtube` / `play_youtube` step with context `"youtube"` drops a
preceding `browser_open` / `open_website` YouTube step (pop rule), so
"open YouTube and play lofi" plans to a single `[play_youtube{lofi}]` step.

### 2. Planner (`jarvis_planner.py`)

- "enable javascript for ..." → "JavaScript is already enabled in the
  browser." The user's real Chrome runs JS; there is no separate script
  capability to enable.
- "observe browser" / "show browser" → `browser_status().message`: one line
  (current URL + title) or an honest no-session report.
- "close browser" → `browser_close`.
- "open the first / second / third / Nth result" →
  `browser_click_result(N-1)`.
- "open `<url>`" → `browser_open` for public sites, `open_website`
  otherwise (`jarvis_planner.py:100-106`).
- "open youtube" / "open your tube" / "you tube" → `browser_open` YouTube;
  "open youtube and search / play `<q>`" → `search_youtube` /
  `play_youtube`.

### 3. Intents (`jarvis_intents.py`)

- "open `<url>` in a new tab" → `browser_open` in the current tab (one
  page target; multi-tab is out of scope).
- "play the first video" / "play it" → `play_youtube{"first"}` →
  `play_first_result` (click result 0 + verify playing).
- "why did you / what did you / did you ... (tab / video / open / play /
  browser)" → `explain_last_action()`: a factual one-liner about the last
  recorded browser action, never invented.
- `youtube_intent`: "navigate" → `browser_open` YouTube; "play" →
  `play_youtube`; "search" → `search_youtube`. "open YouTube and search /
  play ..." returns `None` so the validated multi-step task path handles it
  (`jarvis_intents.py:89-91`).
- Latest/trending requests get a clarification question (upload order /
  trending rankings cannot be verified).

### Brain context (`jarvis_brain.py:509`)

The brain's system prompt gets one line from
`jarvis_browser.conversation_context()`: "Browser session open at
`<url>` (`<title>`)." — or `""` when no session. It never starts a
browser, never exports page content, labels, or history. Fresh temporary
context only; observations are untrusted data and do not enter personal
memory.

## `play_youtube`: CDP chain with scraper fallback (file 74 D7)

`_play_youtube_cdp` (`jarvis_tools.py:658`): `browser_open` (YouTube) →
`browser_search` (typed, fallback `direct_url`) → `browser_click_result(0)`
→ `browser_playing`. Ok only when playing is confirmed. A session failure
at any step returns with `stage="session"` so the caller can fall back; any
other failure is returned honestly with no fallback.

- Query `"first"` / `"the first video"` → `play_first_result` (no search).
- Only a session failure falls back to `_play_youtube_scraper_fallback`
  (`jarvis_tools.py:593`): scrape the first video ID from YouTube search
  HTML (`_first_youtube_video`, `jarvis_tools.py:533`, 55ff4b2-verbatim),
  open it in the default browser, confirm with up to 4 `ask_screen` YES/NO
  checks. Result data says `method: "scraper_fallback"` so a fallback
  success is never mistaken for a browser success.
- `search_youtube` / `search_web` (`jarvis_tools.py:509`, `:521`):
  `browser_search` first; on session failure only,
  `_search_url_dispatch` (`jarvis_tools.py:489`) builds the results URL and
  fires it at the default browser, with
  `method: "url_dispatch_fallback"`.

## Verification (file 74 D9, `jarvis_tasks.py:418`)

`verify_step_result` proves what each browser tool claims — the default
"Operation confirmed by tool result" branch is NOT used for them:

| Tool | VERIFIED only if |
|---|---|
| `browser_open` | final URL's host matches the requested host (`www.` stripped) |
| `browser_search` | returned URL is a results page for the query (contains the encoded query) |
| `browser_click_result` | URL changed after the click |
| `browser_playing` | `data["playing"]` is True (two reads, `t` advancing); `ad=True` is reported as "playing (ad)" |
| `search_youtube` / `search_web` | returned URL is a results page for the query |
| `play_youtube` | `data["playing"]` is True |
| `open_website` | dispatch only — evidence says so plainly ("dispatch only; page not observed") because the default browser is outside the session |

`ok=False` is FAILED, as everywhere. Routing is proven by
`tests/test_jarvis_ec_batch.py` (12 tests, all passing): "open YouTube and
play lofi" → `[play_youtube{lofi}]`, "open YouTube and search english
songs" → `[search_youtube{english songs}]`.

## What is gone (Playwright routing doc)

- Managed-browser observation / tab / document identity: there is no
  `observe()` and no tab/document IDs; the session holds one URL + title +
  last action (`jarvis_browser.py:254-265`).
- `browser_action` and its approval binding (validated arguments, execution
  scope, tab, document, URL digest, element-state digest): gone. Browser
  mutations do not go through `browser_action`; `browser_click_result` is
  MODERATE and `play_youtube` is MODERATE (`jarvis_policy.py:76`); the other
  three CDP tools are LOW.
- The "JavaScript disabled" URL allowlist (YouTube search/video + Google
  search parameters only): gone. The CDP browser runs the user's real Chrome
  with JavaScript; the site set is `PUBLIC_SITE_HOSTS`
  (`jarvis_browser.py:43`) plus the D8 carve-outs above.
- "No ordinary Chrome-profile attachment": the opposite is now true — the
  design attaches to the user's real Chrome (separate Jarvis profile).
- "No action history is persisted to personal memory" still holds, in a
  narrower form: the session keeps only `last_action` (a one-line string) in
  memory for `explain_last_action()`; nothing about the browser is written
  to personal memory.
- The 2026-11-17 test counts (645 passed, 643/2, 40 passed) and the
  headless-Chromium fixture runs belong to the deleted design.

## SCOPE-OPEN

The 2026-11-17 doc framed this work as Modules 05 and 06 (supporting 02,
09, 10, 11) of the 15-module, 111-item program
(`docs/PROJECT_CHECKLIST.md`). That scope is NOT ratified: the user has not
decided between total computer use (the Dec 9 finish line) and the 111-item
program, and the decision is still his. This doc describes only routing and
context as built; it makes no claim about the wider program. Do not use it
to mark checklist items complete.
