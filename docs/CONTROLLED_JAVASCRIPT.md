# Controlled JavaScript browser capability — 2026-11-18

Module 05 / Task 05 extends the existing application adapter. It maps to the
Module 05 browser adapter and shared contract items, supported by Modules 06,
09 and 10. These broad checklist items remain unchecked. The acceptance
evidence below applies to the controlled JavaScript capability.

## Architecture and use

The existing BrowserAdapter, worker, application interface, tab/document
identities and tool gateway are reused. Ordinary managed tabs retain
JavaScript disabled. Each approved
`javascript_context` operation creates a fresh, nonpersistent, anonymous
JavaScript-enabled BrowserContext; it never upgrades an existing session or
imports an ordinary Chrome profile, cookies or credentials.

Trusted startup configuration `JARVIS_JS_ALLOWED_ORIGINS` is a JSON array of
exact HTTPS origins, for example `["https://example.com"]`. Empty or malformed
configuration leaves JavaScript unavailable. Tool calls cannot edit this
configuration. The direct command `enable javascript for https://example.com`
requests approval; it does not itself grant permission. Multiple origins use
commas. The confirmation describes the origins, lifetime and allowed network
methods. The context initially opens a blank tab; navigation requires its own
exact browser approval.

The capability defaults to 300 seconds. Trusted construction can configure a
lifetime from 1 to 3600 seconds. Origins, lifetime and development loopback
policy are included in the approval snapshot. Existing single-use, expiration,
request scope and document/element validation remain enforced at execution.
The context has its own timer and closes at expiry or cancellation. Resume
waits for revocation; an absent/revoking context cannot fall back to static
policy. Existing static tabs survive JavaScript cancellation and expiry.

## Supported surface and enforcement

- Explicitly granted origins can serve HTML, JavaScript, styles, images, fonts,
  media and JSON/plain-text GET/HEAD resources. Unsupported URL parameters,
  credentials in URLs, sensitive URL markers, private resolved addresses,
  redirects and unexpected response types fail closed.
- Context-level routing covers managed pages and rejects unmanaged pages,
  subframes, workers and unsupported methods/resources. Top-level navigation
  requires a one-use URL permit from the approved adapter operation.
- Each script capability owns a sandboxed Chromium process. Its context is
  offline. Process-wide controls disable QUIC and DNS prefetch, prevent
  native hostname resolution, and configure a single unresolvable proxy with
  implicit local-address exceptions removed. Playwright delivers approved
  responses to the page using route fulfillment. This allows script rendering
  while regular Chromium URL loading has no working path to the destination.
  Browser-only proxying would still require validating the proxy's actual
  outbound connection. Using the existing route handler for that connection
  also retains the existing method, resource, navigation and response checks.
- For every approved document or subresource, the Python transport validates
  the resolver's entire address list, connects to a numeric address from that
  list, and checks the socket peer. HTTPS uses the original hostname and
  certificate verification. The transport does not follow redirects. The
  handler checks approval lifetime and revocation and cancels in-flight
  fetches when closing the capability. Browser cookies, authorization headers
  and request bodies are excluded. Response headers use an allowlist.
  Server CSP is preserved and strengthened with restrictive CSP and permissions
  policy. Service workers and WebSockets are blocked. No host bindings, internal
  tool bridge, Node APIs or file access are exposed to page scripts.
- Chromium sandboxing is explicitly enabled. CSP blocks frames, workers,
  objects, forms and popups. Native Chromium permission and download controls
  deny permissions/downloads. Init-script restrictions on WebRTC, WebTransport
  and file pickers provide additional protection, not an independent sandbox.
- Approved navigation, observed link navigation, scrolling and explicit tab
  operations reuse document validation and outcome checks. Generic button
  activation, form entry/selection and playback effects are unsupported in
  JavaScript contexts. They are rejected rather than claiming transaction or
  playback verification. Script-rendered labels remain untrusted observations.
- Observations omit form values, raw HTML, cookies and storage. Known form
  values copied into labels, titles or links are filtered, alongside existing
  sensitive-field/URL filtering. No browser authentication state is exported
  to conversation memory or audit payloads.

## Security and compatibility limitations

The enforced boundary covers supported web requests in the managed JavaScript
process. It relies on the installed Chromium implementation, system resolver,
kernel peer information, routing and TLS trust store. It does not establish
containment after compromise of Chromium or the host, or attest where a
remote service forwards a request. Production policy excludes local addresses.
Loopback acceptance is injected only into local tests.

Origin approval authorizes anonymous script execution and permitted GET/HEAD
traffic for its lifetime. A remote server could misuse GET for state changes;
method filtering cannot establish business semantics. No purchase, payment,
message, upload, share, deletion or submission workflow is supported. Only
reviewed public read-only origins are appropriate for this experimental scope.

Pattern and known-value redaction cannot identify every arbitrary secret in
hostile page text, or a value copied and removed before observation. Page DOM
and browser-side measurements are untrusted and are not transaction evidence.
Do not enter credentials or sensitive information manually in these contexts.
There is no authenticated session support, storage export, ordinary-profile
attachment, or verified JavaScript playback support.

Many modern sites need redirects, arbitrary query parameters, POST, workers,
frames, authentication or WebSockets and will not work with this policy.
Blocked navigation can leave Chromium's error document; further observation
then fails closed. Cancel/resume and explicitly authorize a fresh capability
to recover. Per-request limits do not constitute a context-wide resource
quota. Pages that use the browser's online status as a prerequisite for
rendering may show their offline UI.

## Inspection and changed files

Inspected AGENTS.md, PRODUCT_CONTRACT.md, ENGINEERING_BASELINE.md,
PROJECT_CHECKLIST.md, requirements.txt, jarvis_adapters.py, jarvis_browser.py,
jarvis_policy.py, jarvis_tools.py, jarvis_planner.py and associated browser,
approval and consequential-action tests. Existing unrelated work is preserved.

Changes for this task:

- `jarvis_browser.py`: separate capability contexts, lifecycle, routing,
  observation filtering, exact capability binding and revocation safeguards.
- `jarvis_browser_policy.py` (new): immutable origin/request/response policy.
- `jarvis_tools.py`: capability schema and explicit approval description.
- `jarvis_planner.py`: explicit capability request command.
- `tests/test_jarvis_browser_javascript.py` (new): local real-Chromium and policy
  regression tests.
- This report and `docs/PROJECT_CHECKLIST.md`: scope and verification evidence.

## Validation

Tests use real headless Chromium and two local HTTP fixture origins with an
explicit trusted loopback exception. They do not access real accounts, perform
transactions or establish public-site compatibility. Approval controls run
through the existing tool gateway; UI Automation tests use explicit doubles.

Earlier runs before the blocker fixes:

- Initial focused JavaScript run: **20 passed, 2 failed**, 254.95 seconds.
  Two assertions incorrectly expected normal observation after a blocked
  navigation. Tests now require fail-closed behavior and a fresh capability.
- Expanded focused run: **25 passed, 1 failed**, 172.96 seconds. The expiry test
  checked the static tab before context closure finished; it now waits for
  both capability revocation and tab removal.
- Final complete run, `.venv\\Scripts\\python.exe -m pytest -q --tb=short
  --show-capture=no`: **670 passed, 1 failed, 116 subtests passed, 3 warnings**,
  **315.98 seconds**. All **26 JavaScript tests passed** in this full run.
  Output is retained in `../.pytest-regression-results.txt`.
- The failure is
  `tests/test_jarvis_voice_reliability.py::VoiceReliabilityAndConciseResponseTests::test_tts_worker_completes_synchronously_with_audible_playback`:
  measured 0.250 seconds against a strict `< 0.25` assertion. Its focused rerun
  also failed at 0.281 seconds (**1 failed, 2 warnings**, 5.69 seconds).
  Inspection shows that this test includes worker dispatch, engine teardown
  and garbage collection even though playback is mocked. The exact timing
  contribution has not been profiled. Neither voice code nor its assertion
  was changed during that initial implementation.
- Python compilation of changed Python files passed. `git diff --check`
  passed, with existing line-ending conversion notices only.

The three full-suite warnings concern deprecated `aifc`, `audioop` and Pillow
`getdata` APIs. The earlier test session was lost across continuation before
its final result could be recovered; it is not counted as a verified run.

## Blocker fixes and evidence

The old route checked DNS in Python and passed a hostname URL to a second
HTTP client. That client could resolve a different address. The new
`jarvis_browser_egress.py` transport checks all returned IPv4/IPv6 records,
including their family and port. It connects to a numeric endpoint, verifies
the peer before TLS and again before HTTP, keeps the hostname for SNI,
certificate verification and Host, and rechecks the lease before sending.
The Windows IPv6 connect call uses the full four-field socket address.
`jarvis_browser_policy.py` excludes special-purpose address ranges including
transition addresses. `jarvis_browser.py` owns the isolated process and
request lifecycle. `requirements.txt` declares the already installed h11
HTTP/1.1 parser. The transport accepts identity encoding and caps each
response body at 8 MiB.

The local voice timing test reproduced at 0.906 seconds. It measured cold
worker setup and synchronous cleanup along with mocked playback. Profiling
recorded two forced whole-heap collections, one before engine creation
(72.5 ms) and one after playback (66.3 ms). Engine callbacks held a strong
reference back to the engine. `jarvis_voice.py` uses a weak callback reference
and releases the stopped engine on the speech worker without forced collection.
`tests/test_jarvis_voice_reliability.py` checks the playback and cleanup order,
the released reference, and the absence of forced collection. The original
strict 0.25-second assertion still runs. These tests use a simulated speech
engine and do not measure live audio latency.

New network coverage lives in `tests/test_jarvis_browser_egress.py` and
`tests/test_jarvis_browser_javascript.py`, with a disposable TLS identity in
`tests/fixtures/egress-test-only.pem`. Tests use local servers, a controlled
resolver and real sockets, including valid and invalid TLS certificates.
With trusted test code disabling the route handler, the HTTP fixture received
zero native requests both offline and with offline emulation lifted. The
server was reachable via the authorized transport as a positive control.
Cancellation interrupted a pending resource, and a subresource redirect to
another granted origin produced no request to the redirect destination.

Focused runs passed 85 authorization tests (6.12 s), 25 static-browser tests
(156.78 s), 29 JavaScript tests (111.52 s), and 36 transport and voice tests
(10.61 s, two deprecation warnings).

The final complete regression suite passed **698 tests and 116 subtests** in
**521.98 seconds**, with zero failures and three deprecation warnings.
Pytest recorded the run in `.pytest_cache/task05-final.xml`. Task 05 passes
its scoped acceptance criteria. The broader Module 05 roadmap remains open.
The next compatibility check is a supervised smoke test against one reviewed
public HTTPS origin and the installed Windows speech engine.

References: [Playwright network routing](https://playwright.dev/python/docs/network)
and [Chromium proxy configuration, implicit exceptions and fallback](https://chromium.googlesource.com/chromium/src/+/HEAD/net/docs/proxy.md).
Context routing is used instead of page-only routes; service workers are
explicitly blocked because they can bypass normal route interception.
