"""Capability-based adapter contract for JARVIS computer-use engine.

Application state is not conversation memory. Adapters expose observations
and execute prepared actions with verified bindings.
"""
from __future__ import annotations

from typing import Protocol, runtime_checkable
from jarvis_windows import ToolResult
from jarvis_observation import Observation
from jarvis_action import CanonicalAction, PreparedAction


@runtime_checkable
class ApplicationAdapter(Protocol):
    """Extended adapter protocol with observation/action support."""

    def observe(self) -> Observation: ...
    def capabilities(self) -> set[str]: ...
    def prepare(self, action: CanonicalAction, observation: Observation) -> PreparedAction: ...
    def execute(self, prepared: PreparedAction) -> ToolResult: ...
    def cancel(self) -> None: ...
    def close(self) -> None: ...
