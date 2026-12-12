"""Deterministic UI Automation element lookup (TASK-027E).

Returns the centre point of a uniquely matched named element, or None
when there is no confident match. Every failure degrades to None so the
caller can fall back to vision; this module never raises.
"""

import re
import time
import unicodedata
import hashlib
import json
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy

_MAX_DEPTH = 8
_TIME_BUDGET = 3.0
_TRAILING_HINTS = (" button", " icon")

# The coordinate locator below remains observational. Input uses the stricter
# bounded snapshot path at the end of this module; it never falls back to vision.
INTERACTION_TOOLS = {"click_at", "click_and_verify", "type_text", "send_shortcut"}
_effect_binding = ContextVar("jarvis_uia_effect_binding", default=None)
_effect_validator = ContextVar("jarvis_native_effect_validator", default=None)


def _normalise(text):
    cleaned = "".join(ch for ch in text if unicodedata.category(ch) not in ("Cf", "Cc"))
    return re.sub(r"\s+", " ", cleaned).strip().lower()


def _normalise_query(description):
    query = _normalise(description)
    if query.startswith("the "):
        query = query[4:]
    for hint in _TRAILING_HINTS:
        if query.endswith(hint):
            query = query[: -len(hint)]
            break
    return query.strip()


def _match_level(name, query):
    """0 exact; 1 name contains query at a word boundary; 2 query contains name; else None."""
    if not name or not query:
        return None
    if name == query:
        return 0
    if re.search(r"(?<!\w)" + re.escape(query) + r"(?!\w)", name):
        return 1
    if re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", query):
        return 2
    return None


def _get_desktop():
    from pywinauto import Desktop

    return Desktop(backend="uia")


def _screen_size():
    """(width, height) of the primary display in physical pixels, or None."""
    try:
        import ctypes
        import jarvis_windows
        
        user32 = ctypes.windll.user32
        width = int(user32.GetSystemMetrics(0))
        height = int(user32.GetSystemMetrics(1))
        if width > 0 and height > 0:
            return (width, height)
    except Exception:
        pass
    return None


def _foreground_window(desktop):
    try:
        import ctypes

        hwnd = ctypes.windll.user32.GetForegroundWindow()
        if not hwnd:
            return None
        return desktop.window(handle=hwnd).wrapper_object()
    except Exception:
        return None


def _scope_roots(desktop, target):
    foreground = _foreground_window(desktop)
    if target == "active_window":
        return [foreground] if foreground is not None else []
    try:
        windows = desktop.windows()
    except Exception:
        windows = []
    tray = None
    for window in windows:
        try:
            if window.element_info.class_name == "Shell_TrayWnd":
                tray = window
                break
        except Exception:
            continue
    roots = []
    seen = set()
    for candidate in [tray, foreground] + list(windows):
        if candidate is None:
            continue
        try:
            handle = candidate.element_info.handle
        except Exception:
            handle = None
        if handle is not None:
            if handle in seen:
                continue
            seen.add(handle)
        roots.append(candidate)
    return roots


def _search_scope(root, query, deadline):
    """Centre point of the unique best match under root, else None."""
    size = _screen_size()
    best_level = None
    best_point = None
    tied = False
    stack = [(root, 0)]
    while stack:
        if time.monotonic() > deadline:
            return None
        element, depth = stack.pop()
        try:
            info = element.element_info
            name = _normalise(info.name or "")
            if name:
                level = _match_level(name, query)
                if level is not None:
                    rect = info.rectangle
                    if rect.right > rect.left and rect.bottom > rect.top:
                        point = ((rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2)
                        if size is not None and not (0 <= point[0] < size[0] and 0 <= point[1] < size[1]):
                            pass  # off-screen (minimized/cloaked window): not a candidate
                        elif best_level is None or level < best_level:
                            best_level, best_point, tied = level, point, False
                        elif level == best_level:
                            tied = True
            if depth < _MAX_DEPTH:
                stack.extend((child, depth + 1) for child in element.children())
        except Exception:
            continue
    if best_point is not None and not tied:
        return best_point
    return None


def find_element_point(description, target):
    """(x, y) of the unique best UIA name match, or None. Never raises."""
    try:
        query = _normalise_query(description)
        if not query:
            return None
        desktop = _get_desktop()
        roots = _scope_roots(desktop, target)
        for _attempt in range(2):
            deadline = time.monotonic() + _TIME_BUDGET
            for root in roots:
                point = _search_scope(root, query, deadline)
                if point is not None:
                    return point
            if time.monotonic() <= deadline:
                break
        return None
    except Exception:
        return None


class UnverifiableInteraction(ValueError):
    """No trustworthy, unambiguous input target is available."""


def _process_identity(pid):
    import psutil
    from pathlib import Path
    process = psutil.Process(pid)
    return (pid, process.create_time(), str(Path(process.exe()).resolve()))


def _element_record(element):
    info = element.element_info
    runtime = tuple(info.runtime_id)
    if not runtime or not info.control_type:
        raise UnverifiableInteraction("Missing UI identity")
    rect = info.rectangle
    if info._element.CurrentIsPassword:
        raise UnverifiableInteraction("Sensitive control in input scope")
    record = {
        "runtime": runtime, "handle": info.handle, "pid": info.process_id,
        "automation_id": info.automation_id, "type": info.control_type,
        "name": info.name, "rect": (rect.left, rect.top, rect.right, rect.bottom),
        "enabled": bool(element.is_enabled()), "visible": bool(element.is_visible()),
    }
    # Snapshot argument-bearing controls. Failure to read is not an empty value.
    if info.control_type in {"Edit", "ComboBox"}:
        if not record["visible"]:
            raise UnverifiableInteraction("Hidden argument-bearing control")
        record["value"] = element.iface_value.CurrentValue
        record["read_only"] = bool(element.iface_value.CurrentIsReadOnly)
    if info.control_type == "CheckBox":
        record["toggle"] = element.iface_toggle.CurrentToggleState
    if info.control_type == "RadioButton":
        record["selected"] = bool(element.iface_selection_item.CurrentIsSelected)
    if info.control_type == "Document":
        record["value"] = element.iface_text.DocumentRange.GetText(65537)
    if len(json.dumps(record)) > 65536:
        raise UnverifiableInteraction("UI state exceeds verification limit")
    return record


def _file_fingerprint(value, deadline):
    """Bind simple native file operations to one existing local file's bytes.

    Directories, relative paths, remote items and large files need a dedicated
    file/application adapter. Never retain the file contents in approval state.
    """
    from pathlib import Path
    path = Path(value)
    if not path.is_absolute() or not path.is_file():
        raise UnverifiableInteraction("A verified absolute local file is required")
    path = path.resolve(strict=True)
    before = path.stat()
    if before.st_size > 10 * 1024 * 1024:
        raise UnverifiableInteraction("File exceeds generic verification limit")
    digest = hashlib.sha256()
    read = 0
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(65536), b""):
            read += len(chunk)
            if read > 10 * 1024 * 1024 or time.monotonic() >= deadline:
                raise UnverifiableInteraction("File verification limit exceeded")
            digest.update(chunk)
    after = path.stat()
    identity = lambda stat: (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns)
    if identity(before) != identity(after):
        raise UnverifiableInteraction("File changed during verification")
    return (str(path), identity(after), digest.hexdigest())


def _native_snapshot(name, payload):
    """Return semantic identity plus exact accessible state, never consent.

    No browser DOM adapter exists yet. Reject browsers, embedded web documents,
    consoles and unknown document providers rather than treating a title as a URL.
    """
    import jarvis_policy
    import jarvis_windows
    from pathlib import Path

    desktop = _get_desktop()
    root = _foreground_window(desktop)
    if root is None:
        raise UnverifiableInteraction("No foreground application")
    root_record = _element_record(root)
    app = _process_identity(root_record["pid"])
    exe = Path(app[2]).name.casefold()
    if exe in {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe",
               "iexplore.exe", "msedgewebview2.exe", "cmd.exe", "powershell.exe",
               "pwsh.exe", "windowsterminal.exe", "wsl.exe", "bash.exe",
               "conhost.exe", "openconsole.exe"}:
        raise UnverifiableInteraction("Browser/terminal input needs a dedicated semantic adapter")
    if "chrome" in root.element_info.class_name.casefold():
        raise UnverifiableInteraction("Embedded browser input is unsupported")
    deadline = time.monotonic() + _TIME_BUDGET
    stack = [(root, 0)]
    records, elements = [], []
    while stack:
        element, depth = stack.pop()
        if len(records) >= 256 or time.monotonic() >= deadline:
            raise UnverifiableInteraction("Incomplete UI snapshot")
        record = _element_record(element)
        if record["pid"] != root_record["pid"]:
            raise UnverifiableInteraction("Cross-process UI content requires a dedicated adapter")
        if record["type"] not in {"Window", "Pane", "Group", "Text", "Button", "Edit",
                                  "ComboBox", "CheckBox", "RadioButton", "TitleBar",
                                  "Separator", "ToolBar", "StatusBar"}:
            # Unknown/virtualized document controls can conceal relevant state.
            raise UnverifiableInteraction("Control state requires a dedicated adapter")
        records.append(record)
        elements.append(element)
        children = element.children()
        if children and depth >= _MAX_DEPTH:
            raise UnverifiableInteraction("Incomplete UI subtree")
        stack.extend((child, depth + 1) for child in reversed(children))
    runtimes = [r["runtime"] for r in records]
    if len(set(runtimes)) != len(runtimes):
        raise UnverifiableInteraction("Ambiguous UI runtime identity")

    if name in {"click_at", "click_and_verify"}:
        if payload["button"] != "left" or payload["clicks"] != 1:
            raise UnverifiableInteraction("Right/double click semantics are not supported by this adapter")
        hit = desktop.from_point(payload["x"], payload["y"])
        if hit.element_info.process_id != root_record["pid"]:
            raise UnverifiableInteraction("Hit-tested control belongs to another application")
        selected_id = tuple(hit.element_info.runtime_id)
    else:
        focused = [r["runtime"] for e, r in zip(elements, records) if e.has_keyboard_focus()]
        if len(focused) != 1:
            raise UnverifiableInteraction("Missing or ambiguous focused control")
        selected_id = focused[0]
    matches = [r for r in records if r["runtime"] == selected_id]
    if len(matches) != 1:
        raise UnverifiableInteraction("Target is not in the foreground application")
    selected = matches[0]
    if not selected["enabled"] or not selected["visible"]:
        raise UnverifiableInteraction("Target is disabled or hidden")

    if name == "type_text":
        if selected["type"] != "Edit" or selected["read_only"] or not selected["handle"]:
            raise UnverifiableInteraction("Typing requires a native writable edit target")
        if not jarvis_windows.verify_window_target(payload["expected_window"], root_record["name"]):
            raise UnverifiableInteraction("Typing target does not match requested application")
        if jarvis_windows._find_edit_control(root_record["handle"]) != selected["handle"]:
            raise UnverifiableInteraction("Native insertion target differs from focused edit")
        operation = "edit_text"
    elif name == "send_shortcut" and payload["shortcut"].lower().replace(" ", "") != "enter":
        key = payload["shortcut"].lower().replace(" ", "")
        operations = {"ctrl+a": "select_text", "ctrl+c": "copy_text", "tab": "navigate",
                      "escape": "dismiss", "alt+tab": "switch_window",
                      "alt+f4": "close_window", "ctrl+w": "close_document"}
        operation = operations.get(key)
        if operation is None:
            raise UnverifiableInteraction("Shortcut effect/arguments cannot be established")
    elif name in {"click_at", "click_and_verify"} and selected["type"] != "Button":
        # Option D ordinary lane: a non-Button hit target (window, tab, list
        # item, edit field) is ordinary by nature — activating or focusing it
        # cannot send, buy, submit or delete. The consequential step is the
        # later Send/Buy click, which keeps the full gate. Enter keeps the
        # Button requirement below: it can activate a default button.
        operation = "activate_control"
    else:
        if selected["type"] != "Button":
            raise UnverifiableInteraction("Activation requires an identifiable native button")
        # Physical Enter can activate a default button different from the focused
        # control. Require an exact UIA Invoke target for both click and Enter.
        selected_element = elements[records.index(selected)]
        if selected_element.iface_invoke is None:
            raise UnverifiableInteraction("Control has no exact invocation interface")
        operation = jarvis_policy.interaction_operation(selected["name"])
        if operation is None:
            raise UnverifiableInteraction("Control operation is unknown or ambiguous")
        peers = [r for r in records if r["type"] == "Button" and
                 _normalise(r["name"]) == _normalise(selected["name"]) and r["visible"]]
        if len(peers) != 1:
            raise UnverifiableInteraction("More than one matching control")

    # Generic buttons alone do not establish what is being sent/bought/shared.
    # Support only native forms exposing every required argument unambiguously.
    required_fields = {
        "send_message": ({"recipient", "to"}, {"message", "body"}),
        "purchase": ({"product", "item"}, {"merchant"}, {"amount", "total"}, {"currency"}),
        "submit_form": ({"destination", "recipient"}, {"form data"}),
        "upload": ({"file", "file path"}, {"destination"}),
        "share": ({"file", "item"}, {"recipient", "audience"}, {"permission", "access"}),
        "delete": ({"file", "file path", "item"},),
        "publish": ({"destination"}, {"content"}),
        "save": ({"file", "file path"},),
        "install": ({"package"}, {"publisher"}),
        "grant_permission": ({"permission"}, {"recipient", "application"}),
    }
    for alternatives in required_fields.get(operation, ()):
        fields = [r for r in records if r["type"] in {"Edit", "ComboBox"}
                  and _normalise(r["name"]) in alternatives]
        if len(fields) != 1 or not str(fields[0].get("value", "")).strip():
            raise UnverifiableInteraction("Operation arguments are missing or ambiguous")
        if operation in {"upload", "share", "delete", "save"} and alternatives.intersection({"file", "file path", "item"}):
            fields[0]["resource_fingerprint"] = _file_fingerprint(fields[0]["value"], deadline)

    final_root = _foreground_window(desktop)
    if final_root is None or (final_root.element_info.handle, tuple(final_root.element_info.runtime_id)) != (root_record["handle"], root_record["runtime"]):
        raise UnverifiableInteraction("Foreground changed during observation")

    # Do not retain form values, recipient/message text or document contents in
    # pending approvals/audits. The digest binds all observed argument-bearing state.
    digest = hashlib.sha256(json.dumps(records, sort_keys=True).encode("utf-8")).hexdigest()
    # The target's own value-bearing state, hashed (never retained raw), so
    # the ordinary lane can block when the field being typed into changed
    # without binding unrelated window state.
    target_state = {k: selected[k] for k in ("value", "toggle", "selected", "read_only")
                    if k in selected}
    target_state_digest = hashlib.sha256(
        json.dumps(target_state, sort_keys=True).encode("utf-8")).hexdigest()
    return {
        "application": app, "window": (root_record["handle"], root_record["runtime"]),
        "document": {"kind": "native_window", "identity": root_record["runtime"]},
        "element": {k: selected[k] for k in ("runtime", "handle", "pid", "automation_id", "type", "rect")},
        "operation": operation, "state_digest": digest,
        "target_state_digest": target_state_digest,
        "label": selected["name"], "window_title": root_record["name"],
    }


def prepare_interaction(name, payload):
    try:
        return _native_snapshot(name, payload)
    except Exception as exc:
        raise UnverifiableInteraction("Cannot verify the application, document, control or operation") from exc


_effect_lane = ContextVar("jarvis_uia_effect_lane", default="consequential")


@contextmanager
def effect_scope(name, payload, binding, lane="consequential"):
    token = _effect_binding.set((name, deepcopy(payload), deepcopy(binding)))
    lane_token = _effect_lane.set(lane)
    try:
        yield
    finally:
        _effect_lane.reset(lane_token)
        _effect_binding.reset(token)


def verify_before_effect(*, edit_handle=None):
    """Called inside the native primitive immediately before input is emitted.

    Direct primitive calls remain trusted internal APIs. Registry calls always
    install a binding; neither a model nor an observed page can supply one.
    """
    validator = _effect_validator.get()
    if validator is not None:
        validator()
    pending = _effect_binding.get()
    if pending is None:
        return
    name, payload, binding = pending
    fresh = prepare_interaction(name, payload)
    if _effect_lane.get() == "ordinary":
        # Option D ordinary lane: lightweight revalidation only. The target
        # must still resolve to the same element (runtime, handle, pid,
        # automation id, type, rect), window, application, operation and
        # label; prepare_interaction itself refuses a disabled, hidden or
        # unverifiable target. Unrelated window state may change freely —
        # no approval exists to rescue a changed target, so any mismatch
        # blocks. The consequential lane keeps full binding equality.
        if any(fresh.get(key) != binding.get(key) for key in
               ("element", "window", "application", "operation", "label",
                "target_state_digest")):
            raise UnverifiableInteraction("Target changed before the input effect")
    elif fresh != binding:
        raise UnverifiableInteraction("Target changed before the input effect")
    if edit_handle is not None and edit_handle != binding["element"]["handle"]:
        raise UnverifiableInteraction("Native edit target changed")
    if validator is not None:
        validator()  # Expiration can occur while the final UI snapshot is read.


@contextmanager
def verification_scope(validator):
    token = _effect_validator.set(validator)
    try:
        yield
    finally:
        _effect_validator.reset(token)


def invoke_bound_button():
    """Invoke the approved native button, never a coordinate/default-button guess.

    False means this is not a bound button activation. Resolution/invocation
    failures raise; the caller must never fall back to unbound mouse/key input.
    """
    pending = _effect_binding.get()
    if pending is None:
        return False
    name, payload, binding = pending
    if name not in {"click_at", "click_and_verify"} and not (
        name == "send_shortcut" and payload["shortcut"].lower().replace(" ", "") == "enter"
    ):
        return False
    if binding["element"]["type"] != "Button":
        # Option D ordinary lane: a non-Button hit target has no exact
        # invocation; revalidate, then let the caller send the coordinate
        # click (post-effect verification still applies there).
        verify_before_effect()
        return False
    try:
        left, top, right, bottom = binding["element"]["rect"]
        element = _get_desktop().from_point((left + right) // 2, (top + bottom) // 2)
        record = _element_record(element)
        if any(record[key] != value for key, value in binding["element"].items()):
            raise UnverifiableInteraction("Invocation target changed")
        invoke = element.iface_invoke
        verify_before_effect()
        invoke.Invoke()
        return True
    except UnverifiableInteraction:
        raise
    except Exception as exc:
        raise UnverifiableInteraction("Exact native invocation unavailable; no fallback input sent") from exc
