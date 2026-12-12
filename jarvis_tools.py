"""Validated registry of desktop tools available to Jarvis planning."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
import re
import time
import urllib.parse
import urllib.request

import jarvis_policy
import jarvis_routines
import jarvis_vision
import jarvis_windows
import jarvis_uia
import jarvis_browser


TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "computer_use",
            "description": "Execute a multi-step computer task through the observe-act-verify loop. The model drives the loop by choosing canonical actions (click, type, scroll, navigate, etc.) and receives fresh observations after each step. Use for complex objectives the deterministic planner cannot handle.",
            "parameters": {
                "type": "object",
                "properties": {
                    "goal": {"type": "string", "description": "The objective to achieve (e.g., 'open notepad and type hello world')"},
                    "max_steps": {"type": "integer", "description": "Maximum steps to attempt (default 10)", "minimum": 1, "maximum": 20, "default": 10},
                },
                "required": ["goal"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_windows",
            "description": "List visible Windows application windows without exposing titles.",
            "parameters": {
                "type": "object",
                "properties": {},
                "required": [],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "wait_for_window",
            "description": "Wait for a visible Windows application window by process name.",
            "parameters": {
                "type": "object",
                "properties": {
                    "process_name": {"type": "string"},
                    "timeout_seconds": {"type": "integer"},
                },
                "required": ["process_name", "timeout_seconds"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "launch_application",
            "description": "Launch an installed Windows application by name.",
            "parameters": {
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_path",
            "description": "Open an existing local file or folder using Windows.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_website",
            "description": "Open a website in the user's default browser. Use for sites that need the user's login (Gmail, Calendar, Drive) or any URL outside the browser session. Dispatch-only: the default browser is not observed.",
            "parameters": {
                "type": "object",
                "properties": {"url": {"type": "string"}},
                "required": ["url"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_youtube",
            "description": "Search YouTube in the browser session and open the results page for an explicit search query.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "play_youtube",
            "description": "Play a YouTube video: opens YouTube in the browser session, searches for the query, clicks the first result, and verifies playback by reading the video element. Query 'first' plays the first result on the current results page. Returns success only when playback is confirmed.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_web",
            "description": "Search the web in the browser session using Google for an explicit search query.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "send_shortcut",
            "description": "Send an explicitly requested safe shortcut to the focused window.",
            "parameters": {
                "type": "object",
                "properties": {"shortcut": {"type": "string"}},
                "required": ["shortcut"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "type_text",
            "description": "Type user-supplied text only when the named application is focused. Never press Enter or submit a form.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "expected_window": {"type": "string"},
                },
                "required": ["text", "expected_window"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "close_application",
            "description": "Close an application window. High-risk action requiring confirmation.",
            "parameters": {
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_files",
            "description": "Search for files and folders by name in a directory (case-insensitive substring match, recursive). The directory may be an empty string to search the user's home folder.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "directory": {"type": "string"},
                },
                "required": ["query", "directory"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "create_folder",
            "description": "Create a single new folder at the given path. The parent directory must already exist. Does not create intermediate directories.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "move_path",
            "description": "Move a file or folder to a new location. Never overwrites an existing file or folder. If the destination is an existing folder the item keeps its name inside it.",
            "parameters": {
                "type": "object",
                "properties": {
                    "source": {"type": "string"},
                    "destination": {"type": "string"},
                },
                "required": ["source", "destination"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "copy_path",
            "description": "Copy a file or folder to a new location. Never overwrites an existing file or folder. If the destination is an existing folder the item keeps its name inside it.",
            "parameters": {
                "type": "object",
                "properties": {
                    "source": {"type": "string"},
                    "destination": {"type": "string"},
                },
                "required": ["source", "destination"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "rename_path",
            "description": "Rename a file or folder in place. The new_name must be a simple name without path separators, not a full path. Never overwrites an existing file or folder.",
            "parameters": {
                "type": "object",
                "properties": {
                    "source": {"type": "string"},
                    "new_name": {"type": "string"},
                },
                "required": ["source", "new_name"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_clipboard",
            "description": "Copy text to the Windows clipboard so the user (or a later paste) can use it in any app. Overwrites whatever is currently on the clipboard. Verified by reading the clipboard back.",
            "parameters": {
                "type": "object", "properties": {"text": {"type": "string"}},
                "required": ["text"], "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_clipboard",
            "description": "Read the text currently on the Windows clipboard. Use when the user refers to something they copied ('what did I copy', 'use what's in my clipboard'). Returns the text, or reports honestly when the clipboard holds no text.",
            "parameters": {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "locate_element",
            "description": "Find the on-screen coordinates of a UI element described in words (a button, menu, field, or icon) using a vision model. When the user asks to click something, this grounds the click; the click itself is performed by the assistant's click path, not by a tool call you make. Sends a screenshot to the Groq cloud API like ask_screen; the image is not saved locally. Returns the element's center coordinates, or honestly reports when the element cannot be found. Prefer target 'active_window' unless the element could be anywhere on screen.",
            "parameters": {
                "type": "object",
                "properties": {
                    "description": {"type": "string"},
                    "target": {"type": "string", "description": "What to look at: 'active_window' (preferred, shows less) or 'screen' (the whole display)."},
                },
                "required": ["description", "target"], "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ask_screen",
            "description": "Look at the screen with a vision model and answer a question about what is visible — dialogs, error messages, whether an app shows the expected content, reading text in a window. IMPORTANT: this sends a screenshot to the Groq cloud API; the image is not saved locally. Prefer target 'active_window' unless the question needs the whole screen.",
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {"type": "string"},
                    "target": {"type": "string", "description": "What to look at: 'active_window' (preferred, shows less) or 'screen' (the whole display)."},
                },
                "required": ["question", "target"], "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_file",
            "description": "Move a file or folder to the Windows Recycle Bin. The item stays recoverable from the Recycle Bin; this is NOT permanent deletion. This is a high-risk action and only runs after the user confirms. Use when the user asks to delete or remove a file or folder.",
            "parameters": {
                "type": "object", "properties": {"path": {"type": "string"}},
                "required": ["path"], "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_routine",
            "description": "Save a named routine: an ordered list of tool calls Jarvis can replay later with run_routine. Steps may only use: launch_application, open_website, open_path, create_folder, adjust_volume. Use when the user asks Jarvis to remember a setup or sequence under a name.",
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "steps": {
                        "type": "array", "minItems": 1, "maxItems": 20,
                        "items": {
                            "type": "object",
                            "properties": {"tool": {"type": "string"}, "arguments": {"type": "object"}},
                            "required": ["tool", "arguments"], "additionalProperties": False,
                        },
                    },
                },
                "required": ["name", "steps"], "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_routine",
            "description": "Run a routine previously saved with save_routine, by name. Steps run in order and stop being reported honestly if one fails.",
            "parameters": {
                "type": "object", "properties": {"name": {"type": "string"}},
                "required": ["name"], "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_routines",
            "description": "List the user's saved routines and how many steps each has.",
            "parameters": {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_routine",
            "description": "Delete a saved routine by name. This only removes the saved routine definition; it does not delete files.",
            "parameters": {
                "type": "object", "properties": {"name": {"type": "string"}},
                "required": ["name"], "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_routine_schedule",
            "description": (
                "Give a saved routine a schedule so it runs by itself while Jarvis is running. "
                "kind is 'daily' (pass date as an empty string) or 'once' (date as YYYY-MM-DD). "
                "time is 24-hour HH:MM — convert the user's words ('9 pm' becomes '21:00', "
                "'tomorrow at 8' becomes kind 'once' with tomorrow's date and '08:00'). "
                "One schedule per routine; setting one replaces the old."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "kind": {"type": "string"},
                    "time": {"type": "string"},
                    "date": {"type": "string"},
                },
                "required": ["name", "kind", "time", "date"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "clear_routine_schedule",
            "description": "Remove a routine's schedule so it no longer runs by itself. The routine itself is kept.",
            "parameters": {
                "type": "object",
                "properties": {"name": {"type": "string"}},
                "required": ["name"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "take_screenshot",
            "description": "Capture an image of the screen or the active window and save it as a PNG in the screenshots folder. Use when the user asks for a screenshot or to see the screen. This only observes; it does not click or type.",
            "parameters": {
                "type": "object",
                "properties": {"target": {"type": "string", "enum": ["screen", "active_window"]}},
                "required": ["target"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "adjust_volume",
            "description": "Adjust the system volume. action must be 'up' (increase), 'down' (decrease), or 'mute' (toggle mute).",
            "parameters": {
                "type": "object",
                "properties": {"action": {"type": "string", "enum": ["up", "down", "mute"]}},
                "required": ["action"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": (
                "Read a text or code file and return its lines with line numbers. "
                "Read-only: never modifies anything. "
                "Pass start_line 1 and max_lines 200 unless the user asks for a specific range. "
                "Refuses secrets files (.env, keys), databases, binaries, and files over 200 KB; "
                "content is capped at 20,000 characters."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Absolute or relative path to the file."},
                    "start_line": {"type": "integer", "description": "First line to return (1-based). Pass 1 by default."},
                    "max_lines": {"type": "integer", "description": "Maximum number of lines to return (1-1000). Pass 200 by default."},
                },
                "required": ["path", "start_line", "max_lines"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_code",
            "description": (
                "Search file contents for an exact piece of text "
                "(case-insensitive, literal -- not regex) in a folder and its subfolders. "
                "Read-only. "
                "Pass directory as an empty string to search the current project folder, "
                "and max_matches 25 unless the user asks for fewer. "
                "Returns file:line matches."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Literal text to search for (case-insensitive)."},
                    "directory": {"type": "string", "description": "Folder to search. Pass an empty string to search the current project folder."},
                    "max_matches": {"type": "integer", "description": "Maximum matches to return (1-25). Pass 25 by default."},
                },
                "required": ["query", "directory", "max_matches"],
                "additionalProperties": False,
            },
        },
    },
]


def _search_url_dispatch(query: str, site: str) -> jarvis_windows.ToolResult:
    """Pre-CDP behaviour: build the results URL and fire it at the default
    browser. Used only as the fallback when the browser session cannot start
    (file 74 D7); the result says so in data."""
    safe_query = query.strip()
    if site == "youtube":
        url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(safe_query)
        label = "YouTube"
    else:
        url = "https://www.google.com/search?q=" + urllib.parse.quote_plus(safe_query)
        label = "Google"
    result = jarvis_windows.open_website(url)
    if result.ok:
        return jarvis_windows.ToolResult(
            True, f"Searching {label} for {safe_query}. (Opened in the default browser — the browser session could not start.)",
            {"url": url, "method": "url_dispatch_fallback", "site": site, "query": safe_query},
        )
    return result


def search_youtube(query: str) -> jarvis_windows.ToolResult:
    if not isinstance(query, str) or not query.strip():
        return jarvis_windows.ToolResult(False, "Please say what you want to search for on YouTube.")
    safe_query = query.strip()
    result = jarvis_browser.browser_search(safe_query, "youtube")
    if result.ok:
        return jarvis_windows.ToolResult(True, f"Searching YouTube for {safe_query}.", result.data)
    if result.data.get("stage") == "session":
        return _search_url_dispatch(safe_query, "youtube")
    return result


def search_web(query: str) -> jarvis_windows.ToolResult:
    if not isinstance(query, str) or not query.strip():
        return jarvis_windows.ToolResult(False, "Please say what you want to search for.")
    safe_query = query.strip()
    result = jarvis_browser.browser_search(safe_query, "web")
    if result.ok:
        return jarvis_windows.ToolResult(True, f"Searching Google for {safe_query}.", result.data)
    if result.data.get("stage") == "session":
        return _search_url_dispatch(safe_query, "web")
    return result


def _first_youtube_video(query: str) -> dict | None:
    """Scrape the first video ID out of YouTube's search HTML (55ff4b2).

    Kept ONLY as the play_youtube fallback when the browser session cannot
    start (file 74 D7). It is the only YouTube path that works when Chrome
    cannot run. Returns None on any failure — never raises.
    """
    if not isinstance(query, str) or not query.strip():
        return None
    try:
        safe_query = query.strip()
        url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(safe_query)
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept-Language": "en-US,en;q=0.9",
        }
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read()
        if not raw:
            return None
        text = raw.decode("utf-8", errors="replace")
        marker = "ytInitialData = "
        idx = text.find(marker)
        if idx == -1:
            return None
        decoder = json.JSONDecoder()
        data, _ = decoder.raw_decode(text[idx + len(marker):])

        def _walk(node):
            if isinstance(node, dict):
                for k, v in node.items():
                    if k == "videoRenderer" and isinstance(v, dict):
                        yield v
                    yield from _walk(v)
            elif isinstance(node, list):
                for item in node:
                    yield from _walk(item)

        for vr in _walk(data):
            vid = vr.get("videoId")
            if isinstance(vid, str) and re.match(r"^[A-Za-z0-9_-]{11}$", vid):
                title = ""
                t_obj = vr.get("title")
                if isinstance(t_obj, dict):
                    runs = t_obj.get("runs")
                    if isinstance(runs, list) and runs and isinstance(runs[0], dict):
                        title = str(runs[0].get("text") or "")
                    elif "simpleText" in t_obj:
                        title = str(t_obj.get("simpleText") or "")
                return {
                    "video_id": vid,
                    "title": title,
                    "url": f"https://www.youtube.com/watch?v={vid}",
                }
        return None
    except Exception:
        return None


def _play_youtube_scraper_fallback(query: str) -> jarvis_windows.ToolResult:
    """55ff4b2 play path: scrape the first video ID, open it in the default
    browser, confirm with up to 4 ask_screen checks. Used only when the
    browser session cannot start. The result says so (method:
    'scraper_fallback') so a fallback success is never mistaken for a
    browser success."""
    safe_query = query.strip()
    video = _first_youtube_video(safe_query)
    if video is None:
        r = _search_url_dispatch(safe_query, "youtube")
        if not r.ok:
            return r
        return jarvis_windows.ToolResult(
            False,
            f"I couldn't find a video for {safe_query} on YouTube, so I opened the results instead.",
            {"reason": "no_video_id", "method": "scraper_fallback"},
        )
    opened = jarvis_windows.open_website(video["url"])
    if not opened.ok:
        return opened
    time.sleep(5)
    confirmed = False
    checks = []
    for attempt in range(4):
        if attempt > 0:
            time.sleep(4)
        answer = jarvis_vision.ask_screen(
            "Is a YouTube video playing? Answer YES or NO first.", target="screen"
        )
        if answer.ok:
            checks.append(" ".join((answer.message or "").split())[:80])
            if (answer.message or "").strip().upper().startswith("YES"):
                confirmed = True
                break
        else:
            checks.append("ask_screen failed: " + (answer.message or "")[:60])
    title = video["title"]
    if confirmed:
        return jarvis_windows.ToolResult(
            True,
            f"Playing {safe_query} on YouTube.",
            {
                "query": safe_query,
                "video_id": video["video_id"],
                "title": title,
                "url": video["url"],
                "checks": checks,
                "method": "scraper_fallback",
                "playing": True,
            },
        )
    return jarvis_windows.ToolResult(
        False,
        f"I opened the video for {safe_query} but couldn't confirm it is playing.",
        {
            "reason": "unconfirmed",
            "video_id": video["video_id"],
            "title": title,
            "url": video["url"],
            "checks": checks,
            "method": "scraper_fallback",
        },
    )


def _play_youtube_cdp(query: str) -> jarvis_windows.ToolResult:
    """The browser chain (file 74 D7): browser_open (YouTube) →
    browser_search (typed, fallback direct_url) → browser_click_result (0) →
    browser_playing. A session failure at any step returns with
    stage='session' so the caller can fall back; any other failure is
    returned honestly with no fallback."""
    safe_query = query.strip()
    opened = jarvis_browser.browser_open("https://www.youtube.com")
    if not opened.ok:
        return opened
    searched = jarvis_browser.browser_search(safe_query, "youtube")
    if not searched.ok:
        return searched
    clicked = jarvis_browser.browser_click_result(0)
    if not clicked.ok:
        return clicked
    playing = jarvis_browser.browser_playing()
    if not playing.ok:
        return playing
    if playing.data.get("playing") is not True:
        return jarvis_windows.ToolResult(
            False,
            f"I opened the video for {safe_query} but couldn't confirm it is playing.",
            {
                "reason": "unconfirmed",
                "query": safe_query,
                "url": clicked.data.get("url_after"),
                "method": "cdp",
                **playing.data,
            },
        )
    return jarvis_windows.ToolResult(
        True,
        f"Playing {safe_query} on YouTube.",
        {
            "query": safe_query,
            "url": clicked.data.get("url_after"),
            "title": clicked.data.get("title"),
            "method": "cdp",
            **playing.data,
        },
    )


def play_youtube(query: str) -> jarvis_windows.ToolResult:
    """Play a YouTube video, ok only on confirmed playback (file 74 D7).

    Query 'first' (or 'the first video') plays the first result on the
    current results page instead of searching. Otherwise the CDP chain runs;
    only a session failure falls back to the scraper path.
    """
    if not isinstance(query, str) or not query.strip():
        return jarvis_windows.ToolResult(False, "Please say what you want to play on YouTube.")
    safe_query = query.strip()
    if safe_query.lower() in {"first", "the first video", "first video"}:
        return jarvis_browser.play_first_result()
    result = _play_youtube_cdp(safe_query)
    if not result.ok and result.data.get("stage") == "session":
        return _play_youtube_scraper_fallback(safe_query)
    return result


def computer_use(goal: str, max_steps: int = 10) -> jarvis_windows.ToolResult:
    """Execute a multi-step computer task through the observe-act-verify loop."""
    if not isinstance(goal, str) or not goal.strip():
        return jarvis_windows.ToolResult(False, "Please provide a goal for computer use.")
    if not isinstance(max_steps, int) or max_steps < 1 or max_steps > 20:
        return jarvis_windows.ToolResult(False, "max_steps must be between 1 and 20.")

    try:
        from jarvis_computer import run_computer_use, CancellationToken
        import jarvis_windows

        # No browser adapter: the CDP browser is driven through the
        # browser_* tools, not through computer_use. computer_use runs
        # with native adapters only.
        adapters = {}

        # Create cancellation token that can be shared
        token = CancellationToken()

        report = run_computer_use(goal, max_steps=max_steps, adapters=adapters, cancellation_token=token)
        if report.outcome == "COMPLETED":
            return jarvis_windows.ToolResult(True, report.reason, {
                "steps": report.total_steps,
                "verified": report.verified_steps,
                "duration": report.duration_seconds,
            })
        else:
            return jarvis_windows.ToolResult(False, f"Computer use {report.outcome.lower()}: {report.reason}", {
                "steps": report.total_steps,
                "verified": report.verified_steps,
                "outcome": report.outcome,
            })
    except Exception as e:
        return jarvis_windows.ToolResult(False, f"Computer use failed: {e}")


_TOOLS: dict[str, tuple[any, dict[str, type]]] = {
    "computer_use": (computer_use, {"goal": str, "max_steps": int}),
    "browser_open": (jarvis_browser.browser_open, {"url": str}),
    "browser_search": (jarvis_browser.browser_search, {"query": str, "site": str}),
    "browser_click_result": (jarvis_browser.browser_click_result, {"index": int}),
    "browser_playing": (jarvis_browser.browser_playing, {}),
    "browser_close": (jarvis_browser.browser_close, {}),
    "list_windows": ("list_windows", {}),
    "wait_for_window": ("wait_for_window", {"process_name": str, "timeout_seconds": int}),
    "launch_application": ("launch_application", {"name": str}),
    "open_path": ("open_path", {"path": str}),
    "open_website": ("open_website", {"url": str}),
    "search_youtube": (search_youtube, {"query": str}),
    "play_youtube": (play_youtube, {"query": str}),
    "search_web": (search_web, {"query": str}),
    "send_shortcut": ("send_shortcut", {"shortcut": str}),
    "type_text": ("type_text", {"text": str, "expected_window": str}),
    "close_application": ("close_application", {"name": str}),
    "read_file": ("read_file", {"path": str, "start_line": int, "max_lines": int}),
    "search_code": ("search_code", {"query": str, "directory": str, "max_matches": int}),
        "find_files": ("find_files", {"query": str, "directory": str}),
    "create_folder": ("create_folder", {"path": str}),
    "move_path": ("move_path", {"source": str, "destination": str}),
    "copy_path": ("copy_path", {"source": str, "destination": str}),
    "rename_path": ("rename_path", {"source": str, "new_name": str}),
    "write_clipboard": ("write_clipboard", {"text": str}),
    "read_clipboard": ("read_clipboard", {}),
    "locate_element": (jarvis_vision.locate_element, {"description": str, "target": str}),
    "ask_screen": (jarvis_vision.ask_screen, {"question": str, "target": str}),
    "delete_file": ("delete_file", {"path": str}),
    "save_routine": (jarvis_routines.save_routine, {"name": str, "steps": list}),
    "run_routine": (jarvis_routines.run_routine, {"name": str}),
    "list_routines": (jarvis_routines.list_routines, {}),
    "delete_routine": (jarvis_routines.delete_routine, {"name": str}),
    "set_routine_schedule": (jarvis_routines.set_routine_schedule, {"name": str, "kind": str, "time": str, "date": str}),
    "clear_routine_schedule": (jarvis_routines.clear_routine_schedule, {"name": str}),
    "click_and_verify": ("click_and_verify", {"x": int, "y": int, "button": str, "clicks": int}),
    "click_at": ("click_at", {"x": int, "y": int, "button": str, "clicks": int}),
    "take_screenshot": ("take_screenshot", {"target": str}),
    "adjust_volume": ("adjust_volume", {"action": str}),
}

TOOL_SCHEMAS.extend([
    {"type": "function", "function": {"name": "browser_open",
     "description": "Open a URL in Jarvis's browser session (the user's Chrome, separate unsigned-in profile). Returns the final URL and page title after the page settles.",
     "parameters": {"type": "object", "properties": {"url": {"type": "string"}},
       "required": ["url"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "browser_search",
     "description": "Search a site in the browser session. site is 'youtube', 'wikipedia', or 'web' (Google). Types into the site's search box, or navigates straight to the site's search URL when no usable search box is found. Returns the results page URL, the method used ('typed' or 'direct_url'), and the visible result count.",
     "parameters": {"type": "object", "properties": {
       "query": {"type": "string"},
       "site": {"type": "string", "enum": ["youtube", "wikipedia", "web"]}},
       "required": ["query", "site"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "browser_click_result",
     "description": "Click the index-th visible result on the current browser page (0 is the first result). Returns the URL before and after the click. Only works when a browser session with a results page is already open.",
     "parameters": {"type": "object", "properties": {"index": {"type": "integer", "minimum": 0}},
       "required": ["index"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "browser_playing",
     "description": "Read the current browser page's video element twice and report whether a video is actually playing. Read-only. Reports the ad flag when a pre-roll ad is playing.",
     "parameters": {"type": "object", "properties": {}, "required": [], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "browser_close",
     "description": "Close the browser session: close the browser tab and stop the Chrome process. Use when the user asks to close the browser.",
     "parameters": {"type": "object", "properties": {}, "required": [], "additionalProperties": False}}},
])



def _approval_context(name, payload):
    """Fresh local context; never accept context supplied by model arguments."""
    context = jarvis_policy.execution_context()
    if name in jarvis_uia.INTERACTION_TOOLS:
        context["interaction"] = jarvis_uia.prepare_interaction(name, payload)
    elif name == "delete_file":
        path = Path(payload["path"]).expanduser().resolve(strict=True)
        stat = path.stat()
        context["target"] = (str(path), stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)
    elif name in {"close_application", "send_shortcut"}:
        windows = jarvis_windows.observe_windows()
        if not windows:
            raise ValueError("Cannot establish desktop context")
        if name == "send_shortcut":
            focused = [w for w in windows if w.is_foreground]
            if len(focused) != 1:
                raise ValueError("Cannot establish foreground target")
            w = focused[0]
            context["target"] = (w.hwnd, w.pid, w.process_name, w.title)
        else:
            # Closing uses an application name, potentially affecting several windows.
            # Conservatively invalidate if the desktop window identity set changes.
            context["target"] = sorted((w.hwnd, w.pid, w.process_name) for w in windows)
    else:
        raise ValueError("No approval context provider for protected tool")
    return context


def _validated_payload(name, arguments):
    if name not in _TOOLS:
        raise ValueError("That requested desktop tool is not available.")
    try:
        payload = json.loads(arguments) if isinstance(arguments, str) else deepcopy(arguments)
    except (TypeError, ValueError):
        raise ValueError("The desktop tool request was malformed.") from None
    allowed_types = _TOOLS[name][1]
    if not isinstance(payload, dict) or set(payload) != set(allowed_types):
        raise ValueError("The desktop tool request did not pass validation.")
    for key, expected in allowed_types.items():
        if not isinstance(payload[key], expected) or (expected is int and isinstance(payload[key], bool)):
            raise ValueError("The desktop tool request did not pass validation.")
    return payload


def _authorization_failure(name, message, risk="HIGH", pending=False):
    result = jarvis_windows.ToolResult(False, message, {"requires_approval": True, "risk_level": risk})
    jarvis_windows.audit_action(name, result, risk_level=risk,
                               approval_status="PENDING" if pending else "NOT_APPROVED")
    return result


def request_tool_approval(name, arguments, description=""):
    """Same validated request path for direct commands and task pauses."""
    try:
        payload = _validated_payload(name, arguments)
        context = _approval_context(name, payload)
    except Exception:
        jarvis_policy.clear_pending_approval()
        return _authorization_failure(name, "Cannot establish approval context; action blocked.")
    if "interaction" in context:
        target = context["interaction"]
        # Display untrusted labels only as quoted data, never as instructions.
        description = (f"{target['operation']} in {json.dumps(target['application'][2])}, "
                       f"window {json.dumps(target['window_title'])}, control {json.dumps(target['label'])}. "
                       "Review the current visible fields; confirmation applies only to this unchanged state")
    else:
        description = description or (f"close {payload['name']}" if name == "close_application" else f"execute {name}")
    if not jarvis_policy.set_pending_approval(name, payload, description, context=context):
        return _authorization_failure(name, "Approval configuration is invalid; action blocked.")
    result = _authorization_failure(name, f"Action '{name}' requires your confirmation before execution.", pending=True)
    if "interaction" in context:
        result = jarvis_windows.ToolResult(
            False, f"Please confirm: {description}. Say 'yes' to proceed or 'no' to cancel.", result.data)
    result.data.update({"tool": name, "arguments": deepcopy(payload)})
    return result


def execute_tool(name: str, arguments: str | dict, approved: bool = False) -> jarvis_windows.ToolResult:
    """Validate, authorize and consume consent immediately before protected dispatch.

    `approved` requests consumption; it is never itself authorization.
    """
    try:
        payload = _validated_payload(name, arguments)
    except ValueError as exc:
        jarvis_policy.clear_pending_approval()
        return _authorization_failure(name, str(exc))
    evaluation = jarvis_policy.evaluate(name, payload)
    context = None
    pending_at_dispatch = None
    if name in jarvis_uia.INTERACTION_TOOLS:
        # Static mechanical risk is insufficient: the adapter must establish
        # the semantic effect. Option D: the resolved operation decides the
        # lane. Consequential operations (and HIGH tools such as destructive
        # shortcuts) keep the full approval gate; ordinary operations execute
        # with target revalidation and no spoken prompt; an operation in
        # neither set fails closed.
        try:
            context = _approval_context(name, payload)
        except Exception:
            jarvis_policy.clear_pending_approval()
            return _authorization_failure(name, "Cannot verify the interaction target; action blocked.")
        lane = jarvis_policy.interaction_lane(context["interaction"]["operation"])
        if evaluation.risk_level == jarvis_policy.RiskLevel.HIGH or lane == "consequential":
            evaluation = jarvis_policy.PolicyEvaluation(
                False, jarvis_policy.RiskLevel.HIGH, "Semantic interaction requires exact consent.",
                requires_approval=True, action=name, arguments=payload,
            )
        elif lane == "ordinary":
            evaluation = jarvis_policy.PolicyEvaluation(
                True, jarvis_policy.RiskLevel.MODERATE,
                "Ordinary interaction allowed with target revalidation.",
                requires_approval=False, action=name, arguments=payload,
            )
        else:
            jarvis_policy.clear_pending_approval()
            return _authorization_failure(name, "Interaction operation is unknown; action blocked.")
    target_func = _TOOLS[name][0]
    function = getattr(jarvis_windows, target_func) if isinstance(target_func, str) else target_func
    protected = evaluation.requires_approval
    if protected:
        if not approved:
            return request_tool_approval(name, payload)
        pending_at_dispatch = jarvis_policy.get_pending_approval()
        try:
            context = _approval_context(name, payload)
        except Exception:
            jarvis_policy.clear_pending_approval()
            return _authorization_failure(name, "Cannot verify approval context; action blocked.")
        if not jarvis_policy.consume_approval(name, payload, context=context):
            return _authorization_failure(name, "Approval is missing, expired, unconfirmed or no longer matches. Please request the action again.")
    elif not evaluation.allowed:
        jarvis_policy.clear_pending_approval()
        return _authorization_failure(name, evaluation.reason)
    else:
        # A different dispatched action supersedes a pending consequential action.
        jarvis_policy.clear_pending_approval()
    if name in jarvis_uia.INTERACTION_TOOLS:
        def deadline_check():
            if pending_at_dispatch is None or time.monotonic() >= pending_at_dispatch.expires_at:
                raise jarvis_uia.UnverifiableInteraction("Approval expired before effect")
        # Ordinary lane: no approval exists, so no deadline applies; the
        # binding revalidation in verify_before_effect is the safeguard.
        validator = deadline_check if protected else (lambda: None)
        lane = "consequential" if protected else "ordinary"
        try:
            with jarvis_uia.effect_scope(name, payload, context["interaction"], lane=lane), jarvis_uia.verification_scope(validator):
                jarvis_uia.verify_before_effect()
                result = function(**payload)
        except jarvis_uia.UnverifiableInteraction:
            return _authorization_failure(name, "Target changed or cannot be verified at the input effect; action blocked.")
    elif protected:
        def revalidate():
            try:
                if (pending_at_dispatch is not None and time.monotonic() < pending_at_dispatch.expires_at
                        and _approval_context(name, payload) == context):
                    return
            except Exception:
                pass
            raise jarvis_uia.UnverifiableInteraction("Protected target changed")
        try:
            with jarvis_uia.verification_scope(revalidate):
                revalidate()
                result = function(**payload)
        except jarvis_uia.UnverifiableInteraction:
            return _authorization_failure(name, "Target changed before the native effect; action blocked.")
    else:
        result = function(**payload)
    if not isinstance(result, jarvis_windows.ToolResult):
        result = jarvis_windows.ToolResult(True, str(result))
    audit_result = (jarvis_windows.ToolResult(result.ok, result.message)
                    if name in {"open_website", "search_youtube", "search_web", "play_youtube"} else result)
    jarvis_windows.audit_action(name, audit_result, risk_level=evaluation.risk_level.value,
                               approval_status="APPROVED" if protected else "AUTONOMOUS")
    return result
