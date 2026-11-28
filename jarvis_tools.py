"""Validated registry of desktop tools available to Jarvis planning."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
import re
import time
import urllib.parse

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
            "description": "Request navigation in the existing active managed browser tab. Requires exact approval; never opens the default browser.",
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
            "description": "Open a YouTube results page for an explicit search query.",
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
            "description": "Request playback of an observed managed video result: query must be 'first' or an exact observed label. Uses the current tab and requires approval. Never performs an independent search; playback may be unverifiable.",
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
            "description": "Search the web using Google for an explicit search query.",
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


def search_youtube(query: str) -> jarvis_windows.ToolResult:
    if not isinstance(query, str) or not query.strip():
        return jarvis_windows.ToolResult(False, "Please say what you want to search for on YouTube.")
    safe_query = query.strip()
    url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote_plus(safe_query)
    result = jarvis_windows.open_website(url)
    if result.ok:
        return jarvis_windows.ToolResult(True, f"Searching YouTube for {safe_query}.", result.data)
    return result


def search_web(query: str) -> jarvis_windows.ToolResult:
    if not isinstance(query, str) or not query.strip():
        return jarvis_windows.ToolResult(False, "Please say what you want to search for.")
    safe_query = query.strip()
    url = "https://www.google.com/search?q=" + urllib.parse.quote_plus(safe_query)
    result = jarvis_windows.open_website(url)
    if result.ok:
        return jarvis_windows.ToolResult(True, f"Searching Google for {safe_query}.", result.data)
    return result


def play_youtube(query: str) -> jarvis_windows.ToolResult:
    """Resolve the current managed result; never fetch an independent result list."""
    if not isinstance(query, str) or not query.strip():
        return jarvis_windows.ToolResult(False, "Please name a current video result.")
    return jarvis_browser.request_video(query)


def computer_use(goal: str, max_steps: int = 10) -> jarvis_windows.ToolResult:
    """Execute a multi-step computer task through the observe-act-verify loop."""
    if not isinstance(goal, str) or not goal.strip():
        return jarvis_windows.ToolResult(False, "Please provide a goal for computer use.")
    if not isinstance(max_steps, int) or max_steps < 1 or max_steps > 20:
        return jarvis_windows.ToolResult(False, "max_steps must be between 1 and 20.")

    try:
        from jarvis_computer import run_computer_use, CancellationToken
        from jarvis_browser import get_adapter as get_browser_adapter
        import jarvis_windows

        # Build adapters dict
        adapters = {}

        # Browser adapter
        try:
            browser_adapter = get_browser_adapter()
            adapters["managed_chromium"] = browser_adapter
            adapters["chrome"] = browser_adapter
            adapters["edge"] = browser_adapter
        except Exception:
            pass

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
    "browser_observe": (jarvis_browser.observe_browser, {}),
    "browser_action": (jarvis_browser.browser_action, {"request": dict}),
    "browser_control": (jarvis_browser.browser_control, {"command": str}),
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
    {"type": "function", "function": {"name": "browser_observe",
     "description": "Observe only JARVIS's dedicated managed browser. Returns untrusted labels and session-local tab/document/element IDs, never form values.",
     "parameters": {"type": "object", "properties": {}, "required": [], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "browser_action",
     "description": "Request an exact managed-browser action using IDs from the latest observation. All actions require direct user confirmation. javascript_context creates a NEW temporary context, using value as a JSON list of locally configured origins; never upgrades existing tabs. Its scope allows scripts and read requests only. Generic submissions, payments and messaging are unsupported. Click follows an observed hyperlink; it does not execute onclick handlers.",
     "parameters": {"type": "object", "properties": {"request": {"type": "object",
       "properties": {k: {"type": "string"} for k in ("action", "tab_id", "document_id", "element_id", "value")},
       "required": ["action", "tab_id", "document_id", "element_id", "value"], "additionalProperties": False}},
       "required": ["request"], "additionalProperties": False}}},
    {"type": "function", "function": {"name": "browser_control",
     "description": "Cancel, resume, or close only JARVIS's managed browser.",
     "parameters": {"type": "object", "properties": {"command": {"type": "string", "enum": ["cancel", "resume", "close"]}},
       "required": ["command"], "additionalProperties": False}}},
])



def _approval_context(name, payload):
    """Fresh local context; never accept context supplied by model arguments."""
    context = jarvis_policy.execution_context()
    if name == "browser_action":
        context["browser"] = jarvis_browser.get_adapter().prepare(payload["request"])
    elif name in jarvis_uia.INTERACTION_TOOLS:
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
    elif "browser" in context:
        request = payload["request"]
        description = (f"managed browser {request['action']}, tab {request['tab_id']}, "
                       f"document {request['document_id']}, element {request['element_id'] or 'none'}, "
                       f"argument {json.dumps(request['value'])}")
        if request["action"] == "javascript_context":
            capability = context["browser"]["requested_javascript_capability"]
            description = (f"create a separate JavaScript-enabled context for {json.dumps(capability['origins'])} "
                           f"for {capability['lifetime_seconds']} seconds, allowing scripts and GET/HEAD requests. "
                           "Downloads, popups, forms and new browser permissions remain blocked")
    else:
        description = description or (f"close {payload['name']}" if name == "close_application" else f"execute {name}")
    if not jarvis_policy.set_pending_approval(name, payload, description, context=context):
        return _authorization_failure(name, "Approval configuration is invalid; action blocked.")
    result = _authorization_failure(name, f"Action '{name}' requires your confirmation before execution.", pending=True)
    if "interaction" in context or "browser" in context:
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
    if name == "browser_action":
        if not approved:
            return request_tool_approval(name, payload)
        result = _TOOLS[name][0](**payload)
        jarvis_windows.audit_action(name, jarvis_windows.ToolResult(result.ok, result.message),
                                   risk_level="HIGH", approval_status="APPROVED" if result.ok else "NOT_APPROVED")
        return result
    if name in jarvis_uia.INTERACTION_TOOLS:
        # Static mechanical risk is insufficient: the adapter must establish the
        # semantic effect. Every supported generic UI effect requires consent.
        evaluation = jarvis_policy.PolicyEvaluation(
            False, jarvis_policy.RiskLevel.HIGH, "Semantic interaction requires exact consent.",
            requires_approval=True, action=name, arguments=payload,
        )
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
        try:
            with jarvis_uia.effect_scope(name, payload, context["interaction"]), jarvis_uia.verification_scope(deadline_check):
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
                    if name in {"browser_observe", "open_website", "search_youtube", "search_web", "play_youtube"} else result)
    jarvis_windows.audit_action(name, audit_result, risk_level=evaluation.risk_level.value,
                               approval_status="APPROVED" if protected else "AUTONOMOUS")
    return result
