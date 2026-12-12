"""Deterministic action policy and risk classification for Jarvis.

Classifies all actions into risk tiers, enforces approval requirements for
high-risk operations, and provides a strict approval gate that prevents
unauthorized or altered execution.
"""

from __future__ import annotations

import re
import time
import os
import math
import uuid
import threading
from copy import deepcopy
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from enum import Enum


class RiskLevel(str, Enum):
    LOW = "LOW"
    MODERATE = "MODERATE"
    HIGH = "HIGH"


@dataclass(frozen=True)
class PolicyEvaluation:
    allowed: bool
    risk_level: RiskLevel
    reason: str
    requires_approval: bool = False
    action: str = ""
    arguments: dict = field(default_factory=dict)


@dataclass
class PendingApproval:
    tool_name: str
    arguments: dict
    created_at: float
    description: str = ""
    request_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    context: dict = field(default_factory=dict)
    expires_at: float = 0.0
    confirmed: bool = False


# Low-risk tools: autonomous execution allowed
_LOW_RISK_TOOLS = {
    "browser_open",
    "browser_search",
    "browser_playing",
    "browser_close",
    "launch_application",
    "open_path",
    "open_website",
    "search_youtube",
    "search_web",
    "list_windows",
    "wait_for_window",
    "find_files",
    "create_folder",
    "take_screenshot",
    "save_routine",
    "list_routines",
    "adjust_volume",
    "set_routine_schedule",
    "clear_routine_schedule",
}

# Moderate-risk tools: autonomous execution with strict target validation safeguards
_MODERATE_RISK_TOOLS = {
    "browser_click_result",
    "play_youtube",
    "write_clipboard",
    "read_clipboard",
    "read_file",
    "search_code",
    "locate_element",
    "ask_screen",
    "run_routine",
    "delete_routine",
    "click_and_verify",
    "click_at",
    "type_text",
    "send_shortcut",
    "move_path",
    "copy_path",
    "rename_path",
}

# High-risk tools: explicit user approval strictly required before execution
_HIGH_RISK_TOOLS = {
    "close_application",
    "send_email",
    "send_message",
    "send_whatsapp_message",
    "delete_file",
    "overwrite_file",
    "submit_form",
    "purchase_product",
    "publish_content",
    "change_security_settings",
    "execute_transaction",
}

# Shortcuts that are destructive or can close windows / cause work loss
_DESTRUCTIVE_SHORTCUTS = {
    "alt+f4",
    "ctrl+w",
    "ctrl+q",
    "ctrl+shift+w",
}

_pending_approval: PendingApproval | None = None
_approval_lock = threading.RLock()
_execution_scope = ContextVar("jarvis_execution_scope", default="direct")
_authorization_id = ContextVar("jarvis_authorization_id", default=None)


def interaction_operation(label):
    """UI labels describe a requested effect, NEVER grant user authorization.

    Unknown/compound labels have no generic safe interpretation. Adapters must
    reject them rather than guessing from a substring or model risk assertion.
    """
    label = " ".join((label or "").casefold().split()).strip("&")
    operations = {
        "send": "send_message", "send message": "send_message", "send email": "send_message",
        "buy": "purchase", "buy now": "purchase", "purchase": "purchase",
        "place order": "purchase", "pay": "purchase",
        "submit": "submit_form", "submit form": "submit_form",
        "upload": "upload", "upload file": "upload",
        "share": "share", "share file": "share",
        "delete": "delete", "delete file": "delete", "remove": "delete",
        "publish": "publish", "save": "save", "save changes": "save",
        "install": "install", "allow": "grant_permission", "authorize": "grant_permission",
        "cancel": "dismiss", "back": "navigate", "search": "search",
        "play": "play", "pause": "pause",
    }
    return operations.get(label)


# Option D split (refined C): the resolved operation decides the lane, never
# the tool name. Consequential operations keep the full approval gate;
# ordinary operations execute with target revalidation and no spoken prompt.
# Any operation in neither set fails closed.
CONSEQUENTIAL_OPERATIONS = {
    "send_message", "purchase", "submit_form", "upload", "share", "delete",
    "publish", "install", "grant_permission", "save",
}
ORDINARY_OPERATIONS = {
    "dismiss", "navigate", "search", "play", "pause", "edit_text",
    "select_text", "copy_text", "switch_window", "activate_control",
}


def interaction_lane(operation):
    """'consequential', 'ordinary', or None (unknown: fail closed)."""
    if operation in CONSEQUENTIAL_OPERATIONS:
        return "consequential"
    if operation in ORDINARY_OPERATIONS:
        return "ordinary"
    return None


@contextmanager
def authorization_scope(request_id):
    """Bind one trusted confirmation dispatch to its original request identity."""
    token = _authorization_id.set(request_id)
    try:
        yield
    finally:
        _authorization_id.reset(token)


@contextmanager
def execution_scope(scope):
    token = _execution_scope.set(scope)
    try:
        yield
    finally:
        _execution_scope.reset(token)


def execution_context():
    return {"scope": _execution_scope.get()}


def _approval_ttl():
    try:
        value = float(os.environ.get("JARVIS_APPROVAL_TTL_SECONDS", "60"))
        return value if math.isfinite(value) and value > 0 else 0.0
    except ValueError:
        return 0.0


def _current_pending():
    global _pending_approval
    if _pending_approval and time.monotonic() >= _pending_approval.expires_at:
        _pending_approval = None
    return _pending_approval


def classify_risk(tool_name: str, arguments: dict | None = None) -> RiskLevel:
    """Classify an action into a deterministic risk tier. Fails closed (HIGH)."""
    arguments = arguments or {}
    tool_lower = (tool_name or "").strip().lower()

    # Destructive shortcuts close windows or terminate workflows
    if tool_lower == "send_shortcut":
        shortcut = str(arguments.get("shortcut", "")).lower().replace(" ", "")
        if shortcut in _DESTRUCTIVE_SHORTCUTS:
            return RiskLevel.HIGH
        return RiskLevel.MODERATE

    if tool_lower in _LOW_RISK_TOOLS:
        return RiskLevel.LOW

    if tool_lower in _MODERATE_RISK_TOOLS:
        return RiskLevel.MODERATE

    if tool_lower in _HIGH_RISK_TOOLS:
        return RiskLevel.HIGH

    # Missing or ambiguous policy information must fail closed
    return RiskLevel.HIGH


def set_pending_approval(tool_name: str, arguments: dict, description: str = "", *, context=None) -> bool:
    """Request confirmation, replacing obsolete requests without carrying consent."""
    global _pending_approval
    context = execution_context() if context is None else context
    with _approval_lock:
        pending = _current_pending()
        if pending and (pending.tool_name, pending.arguments, pending.context) == (tool_name, arguments, context):
            return True  # Repetition cannot extend the original deadline.
        _pending_approval = None
        ttl = _approval_ttl()
        if not ttl:
            return False
        now = time.monotonic()
        _pending_approval = PendingApproval(
            tool_name, deepcopy(arguments), now, description,
            context=deepcopy(context), expires_at=now + ttl,
        )
        return True


def get_pending_approval() -> PendingApproval | None:
    with _approval_lock:
        return deepcopy(_current_pending())


def clear_pending_approval(request_id=None) -> None:
    """Optional identity prevents cleanup of a newly requested next step."""
    global _pending_approval
    with _approval_lock:
        if request_id is None or (_pending_approval and _pending_approval.request_id == request_id):
            _pending_approval = None


def has_pending_approval() -> bool:
    return get_pending_approval() is not None


def confirm_pending_approval(text: str, request_id: str) -> bool:
    """Trusted user-input path only; never expose this as a model tool."""
    with _approval_lock:
        pending = _current_pending()
        if not pending or pending.request_id != request_id:
            return False
        if not is_approval_response(text, pending):
            return False
        pending.confirmed = True
        return True


def consume_approval(tool_name: str, arguments: dict, *, context=None) -> bool:
    """Atomically consume confirmed exact authorization; failures invalidate it."""
    global _pending_approval
    context = execution_context() if context is None else context
    with _approval_lock:
        pending = _current_pending()
        _pending_approval = None
        return bool(pending and pending.confirmed and
                    pending.request_id == _authorization_id.get() and
                    pending.tool_name == tool_name and
                    pending.arguments == arguments and pending.context == context)


def is_approval_response(text: str, pending: PendingApproval | None = None) -> bool:
    """Accept a closed grammar, never prefix/keyword-overlap consent."""
    cleaned = " ".join((text or "").lower().strip().split())
    if "?" in cleaned:
        return False
    cleaned = cleaned.rstrip(".! ").replace(",", "")
    if cleaned in {"yes", "yep", "yeah", "confirm", "proceed", "approve",
                   "yes please", "yes proceed", "yes do it", "do it", "go ahead",
                   "yes go ahead", "confirm it", "yes close it"}:
        return cleaned != "yes close it" or bool(pending and pending.tool_name == "close_application")
    if pending and pending.tool_name == "close_application":
        name = str(pending.arguments.get("name", "")).lower().strip()
        return bool(name) and cleaned in {
            f"yes close {name}", f"yes close the {name} application",
            f"yes close {name} application",
        }
    return False


def is_rejection_response(text: str) -> bool:
    """Check if the user response explicitly cancels the pending action."""
    cleaned = re.sub(r"[^a-z0-9\s]+", " ", (text or "").lower()).strip()
    words = cleaned.split()
    if not words:
        return False
    rejection_tokens = {"no", "cancel", "stop", "abort", "reject", "nevermind", "dont"}
    if any(token in words for token in rejection_tokens) or "never mind" in cleaned:
        return len(words) <= 6
    if cleaned in {"don t do it", "do not do it", "no don t do it", "no do not do it"}:
        return True
    return False


def is_repeating_pending_action(text: str, pending: PendingApproval | None) -> bool:
    if not pending:
        return False
    cleaned = " ".join((text or "").lower().strip().split()).rstrip(".! ")
    if pending.tool_name == "close_application":
        name = str(pending.arguments.get("name", "")).lower().strip()
        return cleaned in {"close application", "close the application", f"close {name}"}
    return cleaned == pending.description.lower().strip()


def evaluate(
    tool_name: str,
    arguments: dict | None = None,
    approved: bool = False,
) -> PolicyEvaluation:
    """Evaluate whether an action is permitted under the policy."""
    args = dict(arguments) if arguments else {}
    risk = classify_risk(tool_name, args)

    if risk == RiskLevel.LOW:
        return PolicyEvaluation(
            allowed=True,
            risk_level=risk,
            reason="Low-risk action allowed to execute autonomously.",
            requires_approval=False,
            action=tool_name,
            arguments=args,
        )

    if risk == RiskLevel.MODERATE:
        return PolicyEvaluation(
            allowed=True,
            risk_level=risk,
            reason="Moderate-risk action allowed with target validation safeguards.",
            requires_approval=False,
            action=tool_name,
            arguments=args,
        )

    # High-risk action
    if approved:
        return PolicyEvaluation(
            allowed=True,
            risk_level=risk,
            reason="High-risk action authorized by explicit user approval.",
            requires_approval=False,
            action=tool_name,
            arguments=args,
        )

    return PolicyEvaluation(
        allowed=False,
        risk_level=risk,
        reason=f"Action '{tool_name}' is classified as HIGH RISK and requires explicit user approval before execution.",
        requires_approval=True,
        action=tool_name,
        arguments=args,
    )
