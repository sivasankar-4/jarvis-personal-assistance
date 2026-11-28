"""Tests for brain fallback from native tool calling across multiple models and degraded chat."""

import time
import unittest
from unittest.mock import patch

import jarvis_brain
import jarvis_policy


class _FakeClient:
    def __init__(self, script_fn):
        self.script_fn = script_fn
        self.calls = []

    def chat(self, messages, tools=None, tool_choice="auto", max_tokens=350, temperature=0.6):
        from jarvis_llm import Message
        call_info = {
            "has_tools": tools is not None,
            "messages": messages,
            "kwargs": {"tools": tools, "tool_choice": tool_choice, "max_tokens": max_tokens, "temperature": temperature},
        }
        self.calls.append(call_info)
        result = self.script_fn(tools is not None, {})
        if isinstance(result, Exception):
            raise result
        return Message(content=result, tool_calls=None)


class BrainToolFallbackTests(unittest.TestCase):
    def setUp(self):
        jarvis_brain._history = []
        jarvis_brain._client = None
        jarvis_brain._cooldown_until = 0.0

    def tearDown(self):
        jarvis_brain._history = []
        jarvis_brain._client = None

    def _default_patches(self):
        return [
            patch("jarvis_brain._handle_memory_command", return_value=None),
            patch("jarvis_tasks.is_multistep_objective", return_value=False),
            patch("jarvis_planner.plan_direct_desktop_request", return_value=None),
            patch("jarvis_actions.try_action", return_value=None),
            patch("jarvis_brain._get_api_key", return_value="test-key"),
        ]

    def test_second_model_is_tried_with_tools(self):
        """When first model's tools fail, second model is tried with tools."""
        call_count = {"count": 0}

        def script(has_tools, kwargs):
            call_count["count"] += 1
            if call_count["count"] == 1 and has_tools:
                raise RuntimeError("Model 1 tools failed")
            if call_count["count"] == 2 and has_tools:
                return "tools answer"
            raise RuntimeError(f"Unexpected call: count={call_count['count']}, has_tools={has_tools}")

        client = _FakeClient(script)
        jarvis_brain._client = client

        with self._default_patches()[0], self._default_patches()[1], \
             self._default_patches()[2], self._default_patches()[3], \
             self._default_patches()[4], \
             patch("jarvis_policy.has_pending_approval", return_value=False):
            result = jarvis_brain.think("find my notes")

        self.assertEqual(result, "tools answer")
        self.assertEqual(len(client.calls), 2)
        self.assertTrue(client.calls[0]["has_tools"])
        self.assertTrue(client.calls[1]["has_tools"])

    def test_all_models_failing_tools_degrades_honestly(self):
        """When all models fail with tools, degrade to plain chat."""
        call_count = {"count": 0}

        def script(has_tools, kwargs):
            call_count["count"] += 1
            if has_tools:
                raise RuntimeError(f"Model {call_count['count']} tools unavailable")
            return "chat answer"

        client = _FakeClient(script)
        jarvis_brain._client = client

        with self._default_patches()[0], self._default_patches()[1], \
             self._default_patches()[2], self._default_patches()[3], \
             self._default_patches()[4], \
             patch("jarvis_policy.has_pending_approval", return_value=False):
            result = jarvis_brain.think("create folder Documents/Projects")

        self.assertEqual(result, "chat answer")
        no_tools_calls = [c for c in client.calls if not c["has_tools"]]
        self.assertTrue(len(no_tools_calls) > 0)
        system_contents = [
            msg["content"]
            for call in no_tools_calls
            for msg in call["messages"]
            if msg.get("role") == "system"
        ]
        self.assertTrue(
            any("WITHOUT tool access" in content for content in system_contents),
            "Expected 'WITHOUT tool access' substring in degraded chat system messages",
        )
        self.assertTrue(
            any("temporarily unavailable" in content for content in system_contents)
        )
        self.assertTrue(
            any("do NOT say you lack" in content for content in system_contents)
        )

    def test_degraded_chat_failure_uses_local_fallback(self):
        """When degraded chat also fails, use local fallback."""
        def script(has_tools, kwargs):
            raise RuntimeError("All models failed completely")

        client = _FakeClient(script)
        jarvis_brain._client = client

        with self._default_patches()[0], self._default_patches()[1], \
             self._default_patches()[2], self._default_patches()[3], \
             self._default_patches()[4], \
             patch("jarvis_policy.has_pending_approval", return_value=False), \
             patch("jarvis_brain._local_fallback", return_value="local answer"):
            result = jarvis_brain.think("help me with something")

        self.assertEqual(result, "local answer")

    def test_rate_limit_from_tools_call_still_cools_down(self):
        """Rate limit error from tools call triggers cooldown."""
        class RateLimit429(Exception):
            status_code = 429

        def script(has_tools, kwargs):
            raise RateLimit429()

        client = _FakeClient(script)
        jarvis_brain._client = client

        with self._default_patches()[0], self._default_patches()[1], \
             self._default_patches()[2], self._default_patches()[3], \
             self._default_patches()[4], \
             patch("jarvis_policy.has_pending_approval", return_value=False), \
             patch("jarvis_brain._local_fallback", return_value="local answer"):
            result = jarvis_brain.think("check system status")

        self.assertEqual(result, "local answer")
        self.assertGreater(jarvis_brain._cooldown_until, time.time())
        self.assertEqual(len(client.calls), 1)

    def test_pending_approval_still_plain_chat(self):
        """When approval is pending, use plain chat without tools."""
        def script(has_tools, kwargs):
            if not has_tools:
                return "approval answer"
            raise RuntimeError("Tools should not be invoked when approval is pending")

        client = _FakeClient(script)
        jarvis_brain._client = client

        with self._default_patches()[0], self._default_patches()[1], \
             self._default_patches()[2], self._default_patches()[3], \
             self._default_patches()[4], \
             patch("jarvis_policy.has_pending_approval", return_value=True), \
             patch("jarvis_policy.get_pending_approval", return_value=None):
            result = jarvis_brain.think("what is the weather today")

        self.assertEqual(result, "approval answer")
        self.assertTrue(len(client.calls) > 0)
        self.assertTrue(all(not c["has_tools"] for c in client.calls))


if __name__ == "__main__":
    unittest.main()