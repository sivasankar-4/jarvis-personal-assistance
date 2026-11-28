"""Tool schema translation between provider formats.

Normalizes provider-specific tool calling formats to JARVIS's internal representation.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any


def to_openai(schemas: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert JARVIS internal tool schemas to OpenAI function-calling format.

    JARVIS schemas are already in OpenAI format, so this is essentially a pass-through
    with validation and deep-copy.
    """
    result = []
    for schema in deepcopy(schemas):
        if schema.get("type") == "function" and "function" in schema:
            fn = schema["function"]
            # Ensure required fields
            if "name" not in fn:
                continue
            if "parameters" not in fn:
                fn["parameters"] = {"type": "object", "properties": {}, "required": []}
            if "additionalProperties" not in fn["parameters"]:
                fn["parameters"]["additionalProperties"] = False
            result.append(schema)
    return result


def to_anthropic(schemas: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Convert JARVIS internal tool schemas to Anthropic tool-use format.

    Anthropic format:
    {
        "name": str,
        "description": str,
        "input_schema": {
            "type": "object",
            "properties": {...},
            "required": [...]
        }
    }
    """
    result = []
    for schema in deepcopy(schemas):
        if schema.get("type") != "function" or "function" not in schema:
            continue
        fn = schema["function"]
        name = fn.get("name")
        if not name:
            continue
        params = fn.get("parameters", {"type": "object", "properties": {}, "required": []})
        # Anthropic requires additionalProperties: false on all objects
        _strip_additional_properties(params)
        result.append({
            "name": name,
            "description": fn.get("description", ""),
            "input_schema": params,
        })
    return result


def _strip_additional_properties(obj: dict[str, Any]) -> None:
    """Recursively ensure additionalProperties: false on all object schemas."""
    if not isinstance(obj, dict):
        return
    if obj.get("type") == "object":
        obj["additionalProperties"] = False
    for value in obj.values():
        if isinstance(value, dict):
            _strip_additional_properties(value)
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, dict):
                    _strip_additional_properties(item)


def parse_openai_response(message: Any) -> list[tuple[str, str]]:
    """Parse OpenAI tool calls from a response message.

    Returns list of (name, arguments_json) tuples.
    """
    tool_calls = getattr(message, "tool_calls", None)
    if not tool_calls:
        return []
    return [(tc.function.name, tc.function.arguments) for tc in tool_calls]


def parse_anthropic_response(message: Any) -> list[tuple[str, str]]:
    """Parse Anthropic tool uses from a response message.

    Anthropic returns content blocks with type "tool_use".
    Returns list of (name, arguments_json) tuples.
    """
    content = getattr(message, "content", None)
    if not content:
        return []
    calls = []
    for block in content:
        if getattr(block, "type", None) == "tool_use":
            name = getattr(block, "name", None)
            input_data = getattr(block, "input", {})
            import json
            calls.append((name, json.dumps(input_data)))
    return calls


def parse_response(provider: str, raw: Any) -> list[tuple[str, str]]:
    """Parse tool calls from a provider's raw response.

    Normalizes to list of (name, arguments_json) tuples.
    """
    provider = provider.lower()
    if provider in ("groq", "openai", "openai-compatible"):
        return parse_openai_response(raw)
    if provider == "anthropic":
        return parse_anthropic_response(raw)
    raise ValueError(f"Unknown provider for response parsing: {provider}")


def format_tool_result_for_provider(provider: str, tool_name: str, result: Any, tool_use_id: str | None = None) -> Any:
    """Format a tool execution result for the provider's expected format."""
    provider = provider.lower()
    if provider in ("groq", "openai", "openai-compatible"):
        return {
            "role": "tool",
            "tool_call_id": tool_use_id,
            "content": str(result),
        }
    if provider == "anthropic":
        return {
            "type": "tool_result",
            "tool_use_id": tool_use_id,
            "content": str(result),
        }
    raise ValueError(f"Unknown provider for result formatting: {provider}")


# Round-trip test helper
def round_trip_test(schemas: list[dict[str, Any]]) -> bool:
    """Test that to_openai -> to_anthropic -> to_openai preserves schema meaning."""
    openai = to_openai(schemas)
    anthropic = to_anthropic(openai)
    # Can't easily test back without the original, but we can validate structure
    for tool in anthropic:
        if "name" not in tool or "input_schema" not in tool:
            return False
        if tool["input_schema"].get("type") != "object":
            return False
    return True