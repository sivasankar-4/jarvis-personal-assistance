"""Unified observation schema for JARVIS computer-use engine.

All adapters (browser, UIA, windows) emit observations in this format.
Providers consume this schema without knowing adapter internals.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
import time


@dataclass(frozen=True)
class WindowRef:
    """Stable reference to a window within an observation."""
    handle: int
    process_id: int
    process_name: str
    title: str
    is_foreground: bool


@dataclass(frozen=True)
class DocumentRef:
    """Stable reference to a document/page within an observation."""
    id: str                    # adapter-local, stable within observation
    kind: str                  # "dom" | "native_window" | "chrome_document"
    identity: str              # opaque identity (runtime_id, document handle, etc.)


@dataclass(frozen=True)
class ElementRef:
    """Stable reference to an element within an observation."""
    id: str                    # adapter-local, stable within observation
    document_id: str           # parent document


@dataclass(frozen=True)
class ObservedElement:
    """A single interactive element observed on screen."""
    id: str                           # stable within this observation
    role: str                         # "button" | "link" | "textbox" | "menu" | "checkbox" | etc.
    label: str                        # human-readable label (redacted for sensitive fields)
    rect: tuple[int, int, int, int]   # (left, top, right, bottom) in screen coordinates
    state: dict[str, Any]             # {"enabled": True, "visible": True, "disabled": False, ...}
    provenance: str                   # "dom" | "uia" | "vision" | "win32"
    element_ref: ElementRef | None = None


@dataclass(frozen=True)
class Observation:
    """Complete observation of the current computer state."""
    application: str                  # "chrome" | "notepad" | "explorer" | "managed_chromium" | etc.
    window: WindowRef
    document: DocumentRef
    elements: list[ObservedElement]
    freshness: float                  # seconds since capture (monotonic)
    provenance: str                   # "dom" | "uia" | "vision" | "win32" | "mixed"
    untrusted: bool                   # True for DOM/visual observations (may contain injection)
    capture_time: float = field(default_factory=time.monotonic)
    metadata: dict[str, Any] = field(default_factory=dict)


def redact_label(label: str) -> str:
    """Redact sensitive patterns from element labels."""
    import re
    if re.search(r"(?i)(password|passwd|token|secret|api.?key|authorization|bearer|@|\b\d{6,}\b)", label):
        return "[redacted]"
    return re.sub(r"[\x00-\x1f]", " ", label)


def merge_observations(*observations: Observation) -> Observation:
    """Merge multiple observations (e.g., browser + windows) into one."""
    if not observations:
        raise ValueError("At least one observation required")
    if len(observations) == 1:
        return observations[0]

    # Use the most recent as base
    base = max(observations, key=lambda o: o.capture_time)
    all_elements = []
    for obs in observations:
        all_elements.extend(obs.elements)

    # Deduplicate by (provenance, id) - keep most recent
    seen = {}
    for el in all_elements:
        key = (el.provenance, el.id)
        if key not in seen or el.capture_time > seen[key].capture_time:
            seen[key] = el

    return Observation(
        application=base.application,
        window=base.window,
        document=base.document,
        elements=list(seen.values()),
        freshness=time.monotonic() - base.capture_time,
        provenance="mixed",
        untrusted=any(o.untrusted for o in observations),
        capture_time=base.capture_time,
        metadata={},
    )