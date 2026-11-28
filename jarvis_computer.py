"""Unified computer-use engine for JARVIS.

Drives the observe -> act -> verify loop using canonical actions.
Providers supply intelligence; adapters supply execution.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from jarvis_llm import LLMClient, get_client
from jarvis_observation import Observation, merge_observations
from jarvis_action import (
    CanonicalAction,
    PreparedAction,
    ActionKind,
    ElementRef,
    ApplicationAdapter,
    verify_postcondition,
)
from jarvis_tools import execute_tool
from jarvis_policy import evaluate, consume_approval
from jarvis_tools import request_tool_approval
from jarvis_windows import ToolResult
from jarvis_tasks import TaskStep, StepStatus


@dataclass
class ComputerUseStep:
    """A single step in the computer-use loop."""
    iteration: int
    action: CanonicalAction
    observation_before: Observation
    prepared: PreparedAction | None = None
    result: ToolResult | None = None
    observation_after: Observation | None = None
    verified: bool = False
    error: str | None = None


@dataclass
class ComputerUseReport:
    """Final report from a computer-use session."""
    goal: str
    steps: list[ComputerUseStep]
    outcome: str  # "COMPLETED" | "FAILED" | "PARTIAL" | "STUCK"
    reason: str
    total_steps: int
    verified_steps: int
    duration_seconds: float


class CancellationToken:
    """Thread-safe cancellation token for the computer-use loop."""

    def __init__(self):
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    @property
    def is_cancelled(self) -> bool:
        return self._cancelled

    def check(self):
        if self._cancelled:
            raise ComputerUseCancelled("Computer use was cancelled")


class ComputerUseCancelled(Exception):
    """Raised when the computer-use loop is cancelled."""
    pass


class ComputerUseEngine:
    """Main computer-use engine orchestrating observe -> act -> verify."""

    def __init__(
        self,
        provider: str | None = None,
        adapters: dict[str, ApplicationAdapter] | None = None,
        max_steps: int = 10,
    ):
        self.provider_name = provider
        self.client: LLMClient = get_client(provider)
        self.adapters = adapters or {}
        self.max_steps = max_steps
        self._active_adapter: ApplicationAdapter | None = None

    def _select_adapter(self, observation: Observation) -> ApplicationAdapter:
        """Select the appropriate adapter based on the observation."""
        app = observation.application.lower()

        # Check for exact match first
        if app in self.adapters:
            return self.adapters[app]

        # Fallback: check for partial matches
        for name, adapter in self.adapters.items():
            if name in app or app in name:
                return adapter

        # Default to first available adapter
        if self.adapters:
            return next(iter(self.adapters.values()))

        raise ValueError(f"No adapter available for application: {observation.application}")

    def _build_system_prompt(self, goal: str) -> str:
        """Build the system prompt for the computer-use loop."""
        return f"""You are JARVIS, a computer-use agent. Your goal: {goal}

You operate by choosing a single canonical action per step. Available action kinds:
- click: click an element (target required)
- double_click: double-click an element (target required)
- right_click: right-click an element (target required)
- type: type text into an element (target + value required)
- key: press a key/shortcut (value required, e.g., "enter", "ctrl+c")
- scroll: scroll a page (value: "up", "down", "top", "bottom")
- drag: drag from one element to another (target + value for destination)
- select: select an option (target + value required)
- open: open an application or website (kind: "app" or "website", value required)
- close: close an application or tab
- navigate: navigate to a URL (value required)
- switch_tab: switch to a tab (target required)
- new_tab: open a new tab with URL (value required)
- close_tab: close the current tab
- fill: fill a form field (target + value required)
- hover: hover over an element (target required)

RESPONSE FORMAT (exactly one JSON object, no other text):
{{
  "action": "click",
  "target": {{"id": "elem_123", "document_id": "doc_456"}},
  "value": "",
  "modifiers": []
}}

For actions without element target, omit "target" or set to null.
For type/fill: include "value" with the text.
For key: include "value" with the key (e.g., "enter", "ctrl+c").
For open: include "kind" ("app" or "website") and "value" (app name or URL).
For scroll: include "value" ("up", "down", "top", "bottom").
For navigate: include "value" with URL.

SPECIAL RESPONSES:
- {{"done": true, "evidence": "..."}} — Goal achieved, provide evidence
- {{"stuck": "..."}} — Cannot proceed, explain why

STRATEGY:
1. If the goal needs an app/website not open, use "open" first.
2. Observe the current state, pick the single next action.
3. Prefer exact element targets from the observation.
4. If an action fails verification, try a different approach.
5. Never repeat the same failed action.

Current goal: {goal}"""

    def _parse_action(self, raw_response: str) -> dict:
        """Parse the model's JSON response."""
        import json
        try:
            return json.loads(raw_response.strip())
        except json.JSONDecodeError:
            # Try to extract JSON from prose
            import re
            match = re.search(r"\{.*\}", raw_response, re.DOTALL)
            if match:
                return json.loads(match.group(0))
            raise ValueError(f"Could not parse action JSON: {raw_response}")

    def _canonical_from_dict(self, data: dict) -> CanonicalAction:
        """Convert parsed dict to CanonicalAction."""
        action_str = data.get("action", "").lower()

        # Map string to ActionKind
        kind_map = {
            "click": ActionKind.CLICK,
            "double_click": ActionKind.DOUBLE_CLICK,
            "right_click": ActionKind.RIGHT_CLICK,
            "type": ActionKind.TYPE,
            "key": ActionKind.KEY,
            "scroll": ActionKind.SCROLL,
            "drag": ActionKind.DRAG,
            "select": ActionKind.SELECT,
            "open": ActionKind.OPEN,
            "close": ActionKind.CLOSE,
            "navigate": ActionKind.NAVIGATE,
            "switch_tab": ActionKind.SWITCH_TAB,
            "new_tab": ActionKind.NEW_TAB,
            "close_tab": ActionKind.CLOSE_TAB,
            "fill": ActionKind.FILL,
            "hover": ActionKind.HOVER,
        }

        kind = kind_map.get(action_str, ActionKind.CLICK)

        # Parse target
        target = None
        target_data = data.get("target")
        if target_data and isinstance(target_data, dict):
            target = ElementRef(
                id=target_data.get("id", ""),
                document_id=target_data.get("document_id", "")
            )

        # Parse modifiers
        modifiers = []
        for m in data.get("modifiers", []):
            from jarvis_action import Modifier
            try:
                modifiers.append(Modifier(m.lower()))
            except ValueError:
                pass

        return CanonicalAction(
            kind=kind,
            target=target,
            value=data.get("value", ""),
            modifiers=modifiers,
            metadata=data.get("metadata", {}),
        )

    def _verify_step(self, step: ComputerUseStep, new_observation: Observation) -> bool:
        """Verify that a step achieved its intended effect."""
        if not step.prepared:
            return False

        # Check postcondition via the adapter's verification
        verified = verify_postcondition(step.prepared, step.result, new_observation)

        # Additional verification: for navigation, check URL changed
        if step.action.kind in (ActionKind.NAVIGATE, ActionKind.OPEN):
            # Could check if the new observation shows the expected URL
            pass

        return verified

    def run(
        self,
        goal: str,
        initial_observation: Observation | None = None,
        cancellation_token: CancellationToken | None = None,
    ) -> ComputerUseReport:
        """Run the computer-use loop for a goal."""
        start_time = time.time()
        token = cancellation_token or CancellationToken()
        steps: list[ComputerUseStep] = []

        # Get initial observation if not provided
        if initial_observation is None:
            # Try to get observation from first available adapter
            for adapter in self.adapters.values():
                try:
                    initial_observation = adapter.observe()
                    break
                except Exception:
                    continue

        if initial_observation is None:
            return ComputerUseReport(
                goal=goal,
                steps=[],
                outcome="FAILED",
                reason="No adapters available for initial observation",
                total_steps=0,
                verified_steps=0,
                duration_seconds=time.time() - start_time,
            )

        current_observation = initial_observation
        system_prompt = self._build_system_prompt(goal)

        for iteration in range(1, self.max_steps + 1):
            token.check()

            # Select adapter for current observation
            try:
                adapter = self._select_adapter(current_observation)
            except ValueError as e:
                return ComputerUseReport(
                    goal=goal,
                    steps=steps,
                    outcome="FAILED",
                    reason=f"No adapter for {current_observation.application}: {e}",
                    total_steps=len(steps),
                    verified_steps=sum(1 for s in steps if s.verified),
                    duration_seconds=time.time() - start_time,
                )

            # Build messages for the model
            messages = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": f"Observation:\n{self._format_observation(current_observation)}\n\nChoose the next action."},
            ]

            # Get action from model
            token.check()
            try:
                response = self.client.chat(messages, max_tokens=500, temperature=0.3)
            except Exception as e:
                return ComputerUseReport(
                    goal=goal,
                    steps=steps,
                    outcome="FAILED",
                    reason=f"Model error: {e}",
                    total_steps=len(steps),
                    verified_steps=sum(1 for s in steps if s.verified),
                    duration_seconds=time.time() - start_time,
                )

            # Parse response
            token.check()
            try:
                parsed = self._parse_action(response.content or "")
            except ValueError as e:
                # Model returned invalid JSON - retry
                continue

            # Check for completion
            if parsed.get("done") is True:
                evidence = parsed.get("evidence", "Goal completed")
                steps.append(ComputerUseStep(
                    iteration=iteration,
                    action=CanonicalAction(kind=ActionKind.CLICK),  # placeholder
                    observation_before=current_observation,
                    verified=True,
                ))
                return ComputerUseReport(
                    goal=goal,
                    steps=steps,
                    outcome="COMPLETED",
                    reason=evidence,
                    total_steps=len(steps),
                    verified_steps=sum(1 for s in steps if s.verified),
                    duration_seconds=time.time() - start_time,
                )

            # Check for stuck
            if "stuck" in parsed:
                return ComputerUseReport(
                    goal=goal,
                    steps=steps,
                    outcome="STUCK",
                    reason=parsed["stuck"],
                    total_steps=len(steps),
                    verified_steps=sum(1 for s in steps if s.verified),
                    duration_seconds=time.time() - start_time,
                )

            # Convert to canonical action
            canonical_action = self._canonical_from_dict(parsed)

            # Prepare action via adapter
            try:
                prepared = adapter.prepare(canonical_action, current_observation)
            except Exception as e:
                # Preparation failed - try different action
                step = ComputerUseStep(
                    iteration=iteration,
                    action=canonical_action,
                    observation_before=current_observation,
                    error=f"Preparation failed: {e}",
                )
                steps.append(step)
                continue

            # Check policy/approval
            eval_result = evaluate("computer_use", {"action": canonical_action})
            if eval_result.requires_approval:
                # Request approval via existing tool gateway
                # For now, skip actions requiring approval in autonomous mode
                step = ComputerUseStep(
                    iteration=iteration,
                    action=canonical_action,
                    observation_before=current_observation,
                    error="Requires approval",
                )
                steps.append(step)
                continue

            # Execute action
            try:
                result = adapter.execute(prepared)
            except Exception as e:
                step = ComputerUseStep(
                    iteration=iteration,
                    action=canonical_action,
                    observation_before=current_observation,
                    prepared=prepared,
                    result=ToolResult(False, f"Execution error: {e}"),
                    error=f"Execution failed: {e}",
                )
                steps.append(step)
                continue

            # Get new observation
            try:
                new_observation = adapter.observe()
            except Exception as e:
                step = ComputerUseStep(
                    iteration=iteration,
                    action=canonical_action,
                    observation_before=current_observation,
                    prepared=prepared,
                    result=result,
                    error=f"Post-observation failed: {e}",
                )
                steps.append(step)
                continue

            # Verify
            verified = self._verify_step(
                ComputerUseStep(
                    iteration=iteration,
                    action=canonical_action,
                    observation_before=current_observation,
                    prepared=prepared,
                    result=result,
                    observation_after=new_observation,
                ),
                new_observation,
            )

            step = ComputerUseStep(
                iteration=iteration,
                action=canonical_action,
                observation_before=current_observation,
                prepared=prepared,
                result=result,
                observation_after=new_observation,
                verified=verified,
            )
            steps.append(step)

            if not verified:
                # Action didn't verify - try different approach next iteration
                pass

            current_observation = new_observation

        # Max steps reached
        return ComputerUseReport(
            goal=goal,
            steps=steps,
            outcome="PARTIAL",
            reason=f"Reached maximum steps ({self.max_steps}) without completion",
            total_steps=len(steps),
            verified_steps=sum(1 for s in steps if s.verified),
            duration_seconds=time.time() - start_time,
        )

    def _format_observation(self, obs: Observation) -> str:
        """Format observation for model consumption."""
        lines = [
            f"Application: {obs.application}",
            f"Window: {obs.window.title} (foreground: {obs.window.is_foreground})",
            f"Document: {obs.document.id} ({obs.document.kind})",
            f"Elements ({len(obs.elements)}):",
        ]
        for i, el in enumerate(obs.elements[:20]):  # Limit for token budget
            lines.append(
                f"  [{i}] {el.role}: \"{el.label}\" "
                f"id={el.id} rect={el.rect} state={el.state}"
            )
        if len(obs.elements) > 20:
            lines.append(f"  ... and {len(obs.elements) - 20} more elements")
        lines.append(f"Provenance: {obs.provenance}, Untrusted: {obs.untrusted}")
        return "\n".join(lines)


def run_computer_use(
    goal: str,
    provider: str | None = None,
    adapters: dict[str, ApplicationAdapter] | None = None,
    max_steps: int = 10,
    cancellation_token: CancellationToken | None = None,
) -> ComputerUseReport:
    """Convenience function to run computer use."""
    engine = ComputerUseEngine(provider=provider, adapters=adapters, max_steps=max_steps)
    return engine.run(goal, cancellation_token=cancellation_token)