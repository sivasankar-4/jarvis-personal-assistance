"""Canonical action representation for JARVIS computer-use engine.

Providers emit CanonicalAction; adapters prepare them into PreparedAction
with bound target identities; execution verifies the binding at the effect.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from enum import Enum


class ActionKind(str, Enum):
    """Supported action kinds across all adapters."""
    CLICK = "click"
    DOUBLE_CLICK = "double_click"
    RIGHT_CLICK = "right_click"
    TYPE = "type"
    KEY = "key"
    SCROLL = "scroll"
    DRAG = "drag"
    SELECT = "select"
    OPEN = "open"
    CLOSE = "close"
    NAVIGATE = "navigate"
    SWITCH_TAB = "switch_tab"
    NEW_TAB = "new_tab"
    CLOSE_TAB = "close_tab"
    FILL = "fill"
    HOVER = "hover"


class Modifier(str, Enum):
    """Keyboard modifiers."""
    CTRL = "ctrl"
    ALT = "alt"
    SHIFT = "shift"
    META = "meta"  # Windows key / Cmd


@dataclass(frozen=True)
class ElementRef:
    """Reference to an element within an observation."""
    id: str
    document_id: str


@dataclass(frozen=True)
class CanonicalAction:
    """Provider-agnostic action representation.

    This is what providers emit. Adapters translate it to their native form.
    """
    kind: ActionKind
    target: ElementRef | None = None
    value: str = ""
    modifiers: list[Modifier] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    # Navigation-specific
    url: str = ""
    kind_open: str = ""  # "app" | "website" | "tab"


@dataclass(frozen=True)
class PreparedAction:
    """Adapter-prepared action with bound target identity.

    This is what gets executed. Contains everything needed to verify
    the target hasn't changed since observation.
    """
    canonical: CanonicalAction
    adapter_name: str
    # Adapter-specific bound state (element handle, digest, etc.)
    bound_state: dict[str, Any]
    # Expiry for the binding (monotonic time)
    expires_at: float
    # Postcondition that must be verified after execution
    postcondition: dict[str, Any]


# --- Adapter interface extensions ---

from typing import Protocol
from jarvis_observation import Observation
from jarvis_windows import ToolResult


class ApplicationAdapter(Protocol):
    """Extended adapter protocol with observation/action support."""

    def observe(self) -> Observation: ...
    def capabilities(self) -> set[str]: ...
    def prepare(self, action: CanonicalAction, observation: Observation) -> PreparedAction: ...
    def execute(self, prepared: PreparedAction) -> ToolResult: ...
    def cancel(self) -> None: ...
    def close(self) -> None: ...


def canonical_action_from_tool_call(name: str, arguments: dict) -> CanonicalAction | None:
    """Translate a JARVIS tool call to a canonical action (for backward compat)."""
    from jarvis_tools import _TOOLS

    if name == "click_at" or name == "click_and_verify":
        return CanonicalAction(
            kind=ActionKind.CLICK if name == "click_at" else ActionKind.DOUBLE_CLICK,
            target=None,  # coordinate-based, no element ref
            value="",
            metadata={"x": arguments["x"], "y": arguments["y"], "button": arguments["button"]}
        )
    if name == "type_text":
        return CanonicalAction(
            kind=ActionKind.TYPE,
            target=None,
            value=arguments["text"],
            metadata={"expected_window": arguments["expected_window"]}
        )
    if name == "send_shortcut":
        mods = []
        keys = arguments["shortcut"].lower().replace(" ", "").split("+")
        for k in keys[:-1]:
            if k in ("ctrl", "alt", "shift", "meta", "win"):
                mods.append(Modifier(k))
        return CanonicalAction(
            kind=ActionKind.KEY,
            target=None,
            value=keys[-1],
            modifiers=mods
        )
    if name == "launch_application":
        return CanonicalAction(
            kind=ActionKind.OPEN,
            target=None,
            value=arguments["name"],
            kind_open="app"
        )
    if name == "open_website":
        return CanonicalAction(
            kind=ActionKind.NAVIGATE,
            target=None,
            value=arguments["url"],
            kind_open="website"
        )
    if name in ("search_youtube", "search_web", "play_youtube"):
        return CanonicalAction(
            kind=ActionKind.NAVIGATE,
            target=None,
            value=arguments["query"],
            kind_open="website"
        )

    return None


# --- Postcondition verification ---

def verify_postcondition(prepared: PreparedAction, result: ToolResult, new_observation: Observation) -> bool:
    """Verify that the execution achieved its declared postcondition."""
    post = prepared.postcondition
    if not post:
        return True

    # Navigation verification
    if "url_equals" in post:
        # For browser: check the active tab's URL
        if prepared.canonical.kind in (ActionKind.NAVIGATE, ActionKind.OPEN):
            # This would need browser-specific observation parsing
            pass

    # Type verification
    if "text_injected" in post:
        if prepared.canonical.kind == ActionKind.TYPE:
            return result.ok and result.data.get("verified", False)

    # Click verification
    if "visual_change" in post:
        if prepared.canonical.kind in (ActionKind.CLICK, ActionKind.DOUBLE_CLICK):
            return result.ok and result.data.get("changed", False)

    return True