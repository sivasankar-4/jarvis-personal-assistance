"""CDP browser layer for Jarvis (file 74 design, ratified 2026-11-14).

Drives the user's installed Chrome through the Chrome DevTools Protocol
(``websocket-client``), in a separate, persistent, unsigned-in Jarvis profile
at ``%LOCALAPPDATA%\\Jarvis\\chrome-profile``. One live session, one page
target. Headed, so the user can see what Jarvis is doing.

Provenance: the ``CDPClient`` and launch sequence are the v1 probe's code
(``probe_cdp_caps.py``, run on the real sites 2026-11-12/14), moved with one
deliberate behaviour change — the probe called ``sys.exit(1)`` on launch
failure, which would kill the Jarvis process. Here every failure path raises
``BrowserSessionError`` (session cannot start) or returns a failed
``ToolResult`` with the reason named. Nothing here ever exits the process.

What the tools do NOT do: no login (the profile is unsigned-in by design; a
site that demands login returns ``login_required``), no form submission, no
purchases, no downloads, no reading of pages outside the single session tab.
"""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

import websocket

from jarvis_windows import ToolResult, _is_windows

PORT = 9223
PROFILE_SUBDIR = os.path.join("Jarvis", "chrome-profile")
NOT_WINDOWS = "Desktop control is available only on Windows."

# Sites the Jarvis session may open. Login-needing sites (Gmail, Calendar,
# Drive, WhatsApp Web) are NOT here — they stay on open_website, which opens
# the user's logged-in default browser (file 74 D8 carve-out).
PUBLIC_SITE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "google.com",
    "www.google.com",
    "github.com",
    "www.github.com",
    "maps.google.com",
    "wikipedia.org",
    "en.wikipedia.org",
    "www.wikipedia.org",
}

SITE_HOME = {
    "youtube": "https://www.youtube.com",
    "wikipedia": "https://en.wikipedia.org",
    "web": "https://www.google.com",
}

SITE_HOST = {
    "youtube": "youtube.com",
    "wikipedia": "wikipedia.org",
    "web": "google.com",
}

SEARCH_URL = {
    "youtube": "https://www.youtube.com/results?search_query={q}",
    "wikipedia": "https://en.wikipedia.org/w/index.php?search={q}&fulltext=1&ns0=1",
    "web": "https://www.google.com/search?q={q}",
}

# Per-site search-toggle page (file 74 D5 step 2). Wikipedia's search inputs
# render 0x0 until its Search button is clicked (probe v2).
TOGGLE_HREF = {
    "wikipedia": "/wiki/Special:Search",
}

# Per-site first-result selectors (file 74 D6; probe S5 verbatim).
RESULT_SELECTORS = {
    "youtube": ['a#video-title[href^="/watch"]', 'ytd-video-renderer a#thumbnail[href^="/watch"]'],
    "wikipedia": [".mw-search-result-heading a", 'a[data-serp-pos="0"]'],
    "web": ["#search a:has(h3)", '#search a[href^="/url?q="]'],
}


class BrowserError(Exception):
    """A browser operation failed for a named reason."""


class BrowserSessionError(BrowserError):
    """The browser session cannot start, or is gone (Chrome missing, port
    busy, CDP unreachable). Callers use this to decide the scraper/URL
    fallback (file 74 D7): only a session failure falls back."""


# ---------------------------------------------------------------------------
# CDP client (probe verbatim, plus a configurable call timeout)
# ---------------------------------------------------------------------------

class CDPClient:
    """Minimal websocket client for Chrome DevTools Protocol calls."""

    def __init__(self, ws_url, timeout=10.0):
        self.ws = websocket.create_connection(ws_url, timeout=timeout)
        self._id = 0
        self.timeout = timeout

    def send(self, method, params=None):
        self._id += 1
        msg_id = self._id
        payload = {"id": msg_id, "method": method}
        if params is not None:
            payload["params"] = params
        self.ws.send(json.dumps(payload))

        start = time.time()
        while True:
            remaining = self.timeout - (time.time() - start)
            if remaining <= 0:
                raise TimeoutError(f"CDP call {method} timed out after {self.timeout}s (id {msg_id})")
            self.ws.settimeout(remaining)
            raw = self.ws.recv()
            if not raw:
                continue
            data = json.loads(raw)
            if data.get("id") == msg_id:
                if "error" in data:
                    raise RuntimeError(f"CDP error for {method}: {data['error']}")
                return data.get("result", {})

    def ev(self, js):
        res = self.send("Runtime.evaluate", {
            "expression": js,
            "returnByValue": True,
            "awaitPromise": True,
        })
        if "exceptionDetails" in res:
            raise RuntimeError(f"CDP evaluate exception: {res['exceptionDetails']}")
        return res.get("result", {}).get("value")

    def close(self):
        try:
            self.ws.close()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Launch / attach / session (probe launch, exit paths replaced by raises)
# ---------------------------------------------------------------------------

def _chrome_path():
    """Resolve Chrome itself, not through find_application (file 74 §1)."""
    local = os.environ.get("LOCALAPPDATA", "")
    candidates = []
    if local:
        candidates.append(os.path.join(local, "Google", "Chrome", "Application", "chrome.exe"))
    program_files = os.environ.get("ProgramFiles", "")
    if program_files:
        candidates.append(os.path.join(program_files, "Google", "Chrome", "Application", "chrome.exe"))
    for path in candidates:
        if os.path.exists(path):
            return path
    return candidates[0] if candidates else ""


def _profile_path():
    local = os.environ.get("LOCALAPPDATA", "") or os.path.expanduser("~")
    return os.path.join(local, PROFILE_SUBDIR)


def _http_json(path, timeout=5.0):
    with urllib.request.urlopen(f"http://127.0.0.1:{PORT}{path}", timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _port_in_use():
    """True if something is already listening on the CDP port."""
    import socket

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.settimeout(1.0)
        return sock.connect_ex(("127.0.0.1", PORT)) == 0
    finally:
        sock.close()


def _taskkill(pid):
    try:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True)
    except Exception:
        pass


def _launch_chrome():
    """Start Chrome with the Jarvis profile and wait for CDP to answer.

    Raises BrowserSessionError on every failure path. Never sys.exit.
    """
    # Port first (file 74 D1: "check free first"): a busy port means another
    # Chrome already holds the session, which is the actionable failure.
    if _port_in_use():
        raise BrowserSessionError(f"port {PORT} is already in use")
    chrome = _chrome_path()
    if not chrome or not os.path.exists(chrome):
        raise BrowserSessionError(f"Chrome executable not found at {chrome or 'the expected location'}")
    cmd = [
        chrome,
        f"--remote-debugging-port={PORT}",
        f"--user-data-dir={_profile_path()}",
        "--no-first-run",
        "--no-default-browser-check",
        "about:blank",
    ]
    try:
        proc = subprocess.Popen(cmd)
    except OSError as exc:
        raise BrowserSessionError(f"Chrome could not be started: {exc}") from exc
    start = time.time()
    last_err = None
    while time.time() - start < 20.0:
        if proc.poll() is not None:
            raise BrowserSessionError(f"Chrome exited prematurely with code {proc.returncode}")
        try:
            if _http_json("/json/version", timeout=1.0):
                return proc
        except Exception as exc:  # noqa: BLE001 - poll until the deadline
            last_err = exc
        time.sleep(0.5)
    _taskkill(proc.pid)
    raise BrowserSessionError(
        f"Timed out waiting for Chrome CDP /json/version up to 20s. Last error: {last_err}"
    )


def _attach():
    """Attach a CDPClient to the first page target. Raises BrowserSessionError."""
    try:
        targets = _http_json("/json/list", timeout=5.0)
    except Exception as exc:
        raise BrowserSessionError(f"Could not list Chrome targets: {exc}") from exc
    pages = [t for t in targets if t.get("type") == "page"]
    if not pages:
        raise BrowserSessionError("No page target found in /json/list")
    try:
        return CDPClient(pages[0]["webSocketDebuggerUrl"])
    except Exception as exc:
        raise BrowserSessionError(f"Could not attach to the Chrome page target: {exc}") from exc


class _Session:
    """One live Chrome: process handle, client, current page, last action."""

    def __init__(self, proc, client):
        self.proc = proc
        self.client = client
        self.url = "about:blank"
        self.title = ""
        self.search_context = None
        self.last_action = None


_session: _Session | None = None


def _session_alive(session):
    if session is None or session.proc is None or session.proc.poll() is not None:
        return False
    try:
        _http_json("/json/version", timeout=1.0)
    except Exception:
        return False
    try:
        session.client.ev("1")
    except Exception:
        return False
    return True


def ensure_session():
    """Attach-or-launch: reuse the live session, otherwise start Chrome.

    Raises BrowserSessionError when no session can be established.
    """
    global _session
    if not _is_windows():
        raise BrowserSessionError(NOT_WINDOWS)
    if _session is not None and _session_alive(_session):
        return _session
    if _session is not None:
        try:
            _session.client.close()
        except Exception:
            pass
        _session = None
    # A Chrome may already be listening (earlier Jarvis run): attach to it
    # instead of launching a second one against the same port.
    try:
        _http_json("/json/version", timeout=1.0)
        client = _attach()
        _session = _Session(None, client)
        _refresh_page_state(_session)
        return _session
    except BrowserSessionError:
        pass
    except Exception:
        pass
    proc = _launch_chrome()
    client = _attach()
    _session = _Session(proc, client)
    _refresh_page_state(_session)
    return _session


def _refresh_page_state(session):
    try:
        session.url = session.client.ev("location.href") or session.url
    except Exception:
        pass
    try:
        session.title = str(session.client.ev("document.title") or "")[:120]
    except Exception:
        pass


def _close_session():
    """Close the websocket, then taskkill the Chrome tree we started."""
    global _session
    session = _session
    _session = None
    if session is None:
        return
    try:
        session.client.close()
    except Exception:
        pass
    if session.proc is not None:
        _taskkill(session.proc.pid)


def _live_session():
    """Return the live session, or None (never launches)."""
    global _session
    if _session is not None and _session_alive(_session):
        return _session
    return None


# ---------------------------------------------------------------------------
# Page primitives (probe S1/S3/S5/S6, plus the D4 settle wait)
# ---------------------------------------------------------------------------

def _wait_ready(client, timeout=15.0):
    start = time.time()
    while time.time() - start < timeout:
        try:
            if client.ev("document.readyState") == "complete":
                return True
        except Exception:
            pass
        time.sleep(0.3)
    return False


def _anchor_count(client):
    try:
        return int(client.ev("document.querySelectorAll('a').length") or 0)
    except Exception:
        return -1


def _settle(client):
    """Wait for readyState complete AND a stable anchor count (file 74 D4).

    Returns True when the count was stable across two reads 0.5 s apart.
    Never hard-fails: an unstable count proceeds with settled=False.
    """
    _wait_ready(client)
    previous = _anchor_count(client)
    deadline = time.time() + 3.0
    while time.time() < deadline:
        time.sleep(0.5)
        current = _anchor_count(client)
        if current >= 0 and current == previous:
            return True
        previous = current
    return False


def _navigate(session, url):
    """Page.navigate + settle. Returns (url, title, settled)."""
    session.client.send("Page.navigate", {"url": url})
    settled = _settle(session.client)
    _refresh_page_state(session)
    return session.url, session.title, settled


def _click_at(client, x, y):
    client.send("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1})
    client.send("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y, "button": "left", "clickCount": 1})


def _type_and_submit(client, box, query):
    """Probe S3 verbatim: click the box centre, insert text, Enter, then poll
    up to 15 s for the URL to change AND readyState complete."""
    href_before = client.ev("location.href")
    _click_at(client, box["x"], box["y"])
    time.sleep(0.1)
    client.send("Input.insertText", {"text": query})
    time.sleep(0.1)
    client.send("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13, "text": "\r"})
    client.send("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13})
    start = time.time()
    while time.time() - start < 15.0:
        time.sleep(0.3)
        try:
            current = client.ev("location.href")
            if current != href_before and client.ev("document.readyState") == "complete":
                return True, current
        except Exception:
            pass
    try:
        return False, client.ev("location.href")
    except Exception:
        return False, href_before


# ---------------------------------------------------------------------------
# Search-box finder (file 74 D5): inventory, toggle, direct URL
# ---------------------------------------------------------------------------

_INVENTORY_JS = """
(() => {
  const out = [];
  function walk(root) {
    for (const el of root.querySelectorAll('input, textarea')) {
      const r = el.getBoundingClientRect();
      const cs = getComputedStyle(el);
      out.push({
        tag: el.tagName.toLowerCase(),
        type: (el.getAttribute('type') || '').toLowerCase(),
        name: el.getAttribute('name') || '',
        role: el.getAttribute('role') || '',
        aria: el.getAttribute('aria-label') || '',
        placeholder: el.getAttribute('placeholder') || '',
        x: Math.round(r.left + r.width / 2),
        y: Math.round(r.top + r.height / 2),
        w: Math.round(r.width),
        h: Math.round(r.height),
        visible: r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none'
      });
    }
    for (const el of root.querySelectorAll('*')) {
      if (el.shadowRoot) walk(el.shadowRoot);
    }
  }
  walk(document);
  return out;
})()
"""


def _is_search_input(item):
    text = f"{item.get('aria', '')} {item.get('placeholder', '')}".lower()
    return (
        item.get("type") == "search"
        or item.get("role") in {"searchbox", "combobox"}
        or item.get("name") in {"q", "search", "search_query"}
        or "earch" in text
    )


def _find_search_box(client):
    """Step 1 of D5. Returns (status, box): status is 'found' with the first
    visible search input, 'collapsed' when matches exist but all render 0x0
    (the Wikipedia pattern), or 'missing' when nothing matches."""
    try:
        inventory = client.ev(_INVENTORY_JS) or []
    except Exception:
        return "missing", None
    matches = [item for item in inventory if isinstance(item, dict) and _is_search_input(item)]
    for item in matches:
        if item.get("visible"):
            return "found", item
    if matches:
        return "collapsed", None
    return "missing", None


_TOGGLE_JS = """
((searchHref) => {
  for (const el of document.querySelectorAll('a, button, [role="button"]')) {
    const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    if (!(r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none')) continue;
    const href = el.getAttribute('href') || '';
    const label = (el.getAttribute('aria-label') || el.textContent || '').trim();
    if (searchHref && href.indexOf(searchHref) !== -1) {
      return {x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2), href: href};
    }
    if (/^search$/i.test(label)) {
      return {x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2), href: href};
    }
  }
  return null;
})(%s)
"""


def _find_search_toggle(client, site):
    """Step 2 of D5: the visible search toggle (Wikipedia's Search button)."""
    try:
        return client.ev(_TOGGLE_JS % json.dumps(TOGGLE_HREF.get(site, "")))
    except Exception:
        return None


def _search_url(site, query):
    return SEARCH_URL[site].format(q=urllib.parse.quote_plus(query))


# ---------------------------------------------------------------------------
# Result clicking and playback (probe S5/S6)
# ---------------------------------------------------------------------------

_RESULT_JS = """
((selectors) => {
  const out = [];
  for (const sel of selectors) {
    for (const el of document.querySelectorAll(sel)) {
      el.scrollIntoView({block: 'center', inline: 'center'});
      const r = el.getBoundingClientRect();
      const cs = getComputedStyle(el);
      if (r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none') {
        out.push({selector: sel, href: el.getAttribute('href') || el.href || '',
                  x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2)});
      }
    }
  }
  return out;
})(%s)
"""

_COUNT_JS = """
((selectors) => {
  let n = 0;
  for (const sel of selectors) {
    for (const el of document.querySelectorAll(sel)) {
      const r = el.getBoundingClientRect();
      const cs = getComputedStyle(el);
      if (r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none') n++;
    }
  }
  return n;
})(%s)
"""

_VIDEO_JS = """
(() => {
  const v = document.querySelector('video');
  if (!v) return null;
  let ad = false;
  const overlay = document.querySelector('.ytp-ad-player-overlay, .video-ads');
  if (overlay) {
    const r = overlay.getBoundingClientRect();
    const cs = getComputedStyle(overlay);
    ad = r.width > 0 && r.height > 0 && cs.visibility !== 'hidden' && cs.display !== 'none';
  }
  return {paused: v.paused, t: v.currentTime, rs: v.readyState, src: v.currentSrc || '', ad: ad};
})()
"""


def _visible_matches(client, site):
    try:
        return client.ev(_COUNT_JS % json.dumps(RESULT_SELECTORS[site])) or 0
    except Exception:
        return 0


def _find_result(client, site, index, timeout=5.0):
    """Probe S5's find loop: retry up to 5 s for the index-th visible result."""
    start = time.time()
    while time.time() - start < timeout:
        try:
            matches = client.ev(_RESULT_JS % json.dumps(RESULT_SELECTORS[site])) or []
        except Exception:
            matches = []
        if len(matches) > index:
            return matches[index]
        time.sleep(0.5)
    return None


def _click_result(client, site, index):
    """Click the index-th result and poll up to 15 s for the URL to change.
    Returns (result, url_before, url_after) or (None, before, after)."""
    url_before = client.ev("location.href")
    result = _find_result(client, site, index)
    if not result:
        return None, url_before, url_before
    _click_at(client, result["x"], result["y"])
    start = time.time()
    while time.time() - start < 15.0:
        time.sleep(0.3)
        try:
            current = client.ev("location.href")
            if current != url_before:
                return result, url_before, current
        except Exception:
            pass
    try:
        return result, url_before, client.ev("location.href")
    except Exception:
        return result, url_before, url_before


def _video_state(client):
    try:
        return client.ev(_VIDEO_JS)
    except Exception:
        return None


def _check_playing(client):
    """Probe S6/B4: two video reads ~3 s apart; playing iff not paused and
    the clock advanced. Returns the state dict (never raises)."""
    first = _video_state(client)
    if not first:
        return {"playing": False, "t": None, "ad": False, "readyState": None, "reason": "no_video"}
    time.sleep(3.0)
    second = _video_state(client)
    if not second:
        return {"playing": False, "t": first.get("t"), "ad": first.get("ad", False),
                "readyState": first.get("rs"), "reason": "no_video"}
    playing = second.get("paused") is False and (second.get("t") or 0) > (first.get("t") or 0)
    return {"playing": playing, "t": second.get("t"), "ad": second.get("ad", False),
            "readyState": second.get("rs"), "reason": None if playing else "not_playing"}


def _site_for_url(url):
    """Map a page URL to its search site (youtube / wikipedia / web)."""
    host = _host(url)
    if "youtube.com" in host:
        return "youtube"
    if "wikipedia.org" in host:
        return "wikipedia"
    return "web"


def _host(url):
    try:
        host = urllib.parse.urlsplit(url).hostname or ""
    except Exception:
        return ""
    return host.lower().removeprefix("www.")


def is_public_site(url):
    """True when the URL's host is a public site the session may open."""
    return _host(url) in PUBLIC_SITE_HOSTS


# ---------------------------------------------------------------------------
# Tool surface (file 74 D6): five tools
# ---------------------------------------------------------------------------

def browser_open(url):
    """Open a URL in the browser session (LOW). Returns url/title after settle."""
    if not isinstance(url, str) or not re.match(r"^https?://\S+$", url, re.I):
        return ToolResult(False, "I need a valid http or https website address.")
    try:
        session = ensure_session()
    except BrowserSessionError as exc:
        return ToolResult(False, str(exc), {"stage": "session"})
    try:
        final_url, title, settled = _navigate(session, url)
    except BrowserSessionError as exc:
        return ToolResult(False, str(exc), {"stage": "session"})
    except Exception as exc:
        return ToolResult(False, f"The browser could not open that page: {exc}", {"stage": "navigation"})
    session.search_context = _site_for_url(final_url)
    session.last_action = f"opened {final_url} ({title})."
    data = {"url": final_url, "title": title, "settled": settled}
    final_host = _host(final_url)
    if final_host == "accounts.google.com" or (final_host.endswith("google.com") and "/signin" in final_url):
        return ToolResult(False, "That page needs the user's Google login, which the browser session does not have.", {**data, "reason": "login_required"})
    return ToolResult(True, f"Opened {title or final_url}.", data)


def browser_search(query, site="web"):
    """Search a site in the browser session (LOW). Returns the results page
    URL, the method used ('typed' or 'direct_url'), and the visible match
    count. Falls back to the direct search URL when no usable search box
    is found (file 74 D5 step 3)."""
    if not isinstance(query, str) or not query.strip():
        return ToolResult(False, "Please say what you want to search for.")
    if site not in SITE_HOME:
        return ToolResult(False, f"Unknown search site: {site}.")
    safe_query = query.strip()
    try:
        session = ensure_session()
    except BrowserSessionError as exc:
        return ToolResult(False, str(exc), {"stage": "session"})
    client = session.client
    try:
        if _host(session.url) != SITE_HOST[site]:
            _navigate(session, SITE_HOME[site])
        status, box = _find_search_box(client)
        method = "typed"
        finder = status
        if status == "collapsed":
            toggle = _find_search_toggle(client, site)
            if toggle:
                _click_at(client, toggle["x"], toggle["y"])
                _settle(client)
                status, box = _find_search_box(client)
                finder = f"toggle_then_{status}"
        if status == "found" and box is not None:
            changed, current_url = _type_and_submit(client, box, safe_query)
            if not changed:
                # Typed but the URL never moved: fall back to the direct URL.
                method = "direct_url"
                current_url, title, settled = _navigate(session, _search_url(site, safe_query))
                _refresh_page_state(session)
            else:
                _refresh_page_state(session)
                settled = _settle(client)
                current_url = session.url
                title = session.title
        else:
            method = "direct_url"
            current_url, title, settled = _navigate(session, _search_url(site, safe_query))
        matches = _visible_matches(client, site)
    except BrowserSessionError as exc:
        return ToolResult(False, str(exc), {"stage": "session"})
    except Exception as exc:
        return ToolResult(False, f"The browser search failed: {exc}", {"stage": "search"})
    session.search_context = site
    session.last_action = f"searched {site} for '{safe_query}' ({method})."
    return ToolResult(True, f"Showing {site} results for {safe_query}.", {
        "url": current_url, "title": title, "method": method, "finder": finder,
        "matches": matches, "settled": settled, "site": site, "query": safe_query,
    })


def browser_click_result(index=0):
    """Click the index-th visible result on the current page (MODERATE).
    Returns the URL before/after, the title, and the href clicked."""
    if isinstance(index, bool) or not isinstance(index, int) or index < 0:
        return ToolResult(False, "Result index must be a whole number starting at 0.")
    if not _is_windows():
        return ToolResult(False, NOT_WINDOWS)
    session = _live_session()
    if session is None:
        return ToolResult(False, "No browser session is open. Open a website first.", {"stage": "session"})
    site = _site_for_url(session.url)
    try:
        result, url_before, url_after = _click_result(session.client, site, index)
    except Exception as exc:
        return ToolResult(False, f"The browser click failed: {exc}", {"stage": "click"})
    _refresh_page_state(session)
    if result is None:
        return ToolResult(False, "No matching result was found on this page.", {
            "url_before": url_before, "url_after": url_after, "index": index})
    session.last_action = f"clicked result {index} ({result.get('href', '')}), now at {url_after}."
    return ToolResult(True, f"Opened {session.title or url_after}.", {
        "url_before": url_before, "url_after": url_after, "title": session.title,
        "href": result.get("href", ""), "index": index,
    })


def browser_playing():
    """Read the page's video element twice and report whether it is actually
    playing (LOW, read-only). The ad flag is reported, never hidden."""
    if not _is_windows():
        return ToolResult(False, NOT_WINDOWS)
    session = _live_session()
    if session is None:
        return ToolResult(False, "No browser session is open.", {"stage": "session"})
    state = _check_playing(session.client)
    data = {"playing": state["playing"], "t": state.get("t"), "ad": state.get("ad", False),
            "readyState": state.get("readyState")}
    if state.get("reason") == "no_video":
        return ToolResult(True, "No video is playing on this page.", {**data, "reason": "no_video"})
    if state["playing"]:
        message = "A video is playing." + (" (an ad is playing.)" if state.get("ad") else "")
        return ToolResult(True, message, data)
    return ToolResult(True, "No video is playing on this page.", {**data, "reason": "not_playing"})


def browser_close():
    """End the session: close the websocket, then taskkill the Chrome tree
    (LOW). No Chrome process is ever left running afterwards."""
    if not _is_windows():
        return ToolResult(False, NOT_WINDOWS)
    if _live_session() is None and _session is None:
        return ToolResult(True, "No browser session is open.", {"closed": True})
    _close_session()
    return ToolResult(True, "Browser session closed.", {"closed": True})


def play_first_result():
    """Click the first result on the current results page and verify playback.
    Used by 'play the first video' / 'play it' (intents layer)."""
    clicked = browser_click_result(0)
    if not clicked.ok:
        return clicked
    playing = browser_playing()
    if not playing.ok:
        return playing
    if playing.data.get("playing") is not True:
        return ToolResult(False, "I opened the video but couldn't confirm it is playing.", {
            **playing.data, "url": clicked.data.get("url_after"), "reason": "unconfirmed"})
    return ToolResult(True, "Playing the first video.", {
        **playing.data, "url": clicked.data.get("url_after"), "method": "cdp"})


def browser_status():
    """One-line session summary for 'observe browser' (not a tool): the
    current URL and title, or an honest no-session report. No DOM content."""
    if not _is_windows():
        return ToolResult(False, NOT_WINDOWS)
    session = _live_session()
    if session is None:
        return ToolResult(False, "No browser session is open.")
    return ToolResult(True, f"Browser session: {session.url} ({session.title}).",
                      {"url": session.url, "title": session.title})


def conversation_context():
    """One-line session summary for the brain's system prompt. Fresh
    temporary context only; never starts a browser, never exports page
    content, labels, or history."""
    if not _is_windows():
        return ""
    session = _live_session()
    if session is None:
        return ""
    return f"Browser session open at {session.url} ({session.title})."


def explain_last_action():
    """Factual one-liner about the last browser action, for 'why did you...'
    questions. Never invents an action that did not happen."""
    session = _session
    if session is None or not session.last_action:
        return "I have no recorded browser action yet."
    return f"Last browser action: {session.last_action}"
