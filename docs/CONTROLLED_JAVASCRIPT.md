# Controlled JavaScript browser capability — SUPERSEDED

Status: superseded 2026-11-28 (branch task-docs-cdp). Do not implement
from this doc.

The capability described here — `javascript_context` operations, the
`JARVIS_JS_ALLOWED_ORIGINS` allowlist, fresh nonpersistent JavaScript-enabled
BrowserContexts, Playwright network/egress controls
(`jarvis_browser_egress.py`, h11), and the 300-second lifetime — belonged to
the Playwright managed-browser design. That whole design was deleted in
task-cdp-browser @ fc60ea8 (`jarvis_browser.py`,
`jarvis_browser_egress.py`, `jarvis_browser_policy.py` and
`tests/test_jarvis_browser_javascript.py` all deleted; playwright + h11
removed from `requirements.txt`).

The CDP browser drives the user's installed Chrome, where JavaScript
already runs. There is no JavaScript-capability tool, no origins allowlist,
and no egress module. "enable javascript for ..." is answered with
"JavaScript is already enabled in the browser." (`jarvis_planner.py`). The
current design is `docs/BROWSER_ADAPTER.md`.

The test counts and fixture runs in the old version of this doc (698 tests,
670 passed / 1 failed, real headless Chromium,
`tests/fixtures/egress-test-only.pem`) are evidence for the deleted design
only. (The fixture file itself still exists in the tree as a leftover; it
is referenced by nothing — the egress tests that used it were deleted.)
