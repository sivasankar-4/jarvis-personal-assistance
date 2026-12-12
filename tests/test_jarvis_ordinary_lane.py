"""Option D (refined C): approval gate kept for consequential operations only.

Ordinary interactions execute with target revalidation and no spoken prompt;
consequential operations and HIGH tools keep the full approval gate; an
operation in neither set fails closed.
"""

import unittest
from unittest.mock import patch

import jarvis_policy
import jarvis_tools
import jarvis_uia
import jarvis_windows


def _binding(operation, element_type="Button", rect=(10, 10, 110, 40)):
    return {
        "application": (1, 1.0, "test.exe"),
        "window": (7, (1, 2)),
        "document": {"kind": "native_window", "identity": (1, 2)},
        "element": {"runtime": (1, 2, 3), "handle": 9, "pid": 1,
                    "automation_id": "btn", "type": element_type, "rect": rect},
        "operation": operation,
        "state_digest": "digest-1",
        "label": "Search",
        "window_title": "Test window",
    }


class OrdinaryLaneDispatchTests(unittest.TestCase):
    def setUp(self):
        jarvis_policy.clear_pending_approval()
        self.operation = "search"

    def tearDown(self):
        jarvis_policy.clear_pending_approval()

    def _execute(self, name, args, approved=False):
        def fake_context(tool_name, payload):
            return {"scope": "direct", "interaction": _binding(self.operation)}

        click = patch("jarvis_windows.click_at",
                      return_value=jarvis_windows.ToolResult(True, "clicked"))
        with patch("jarvis_windows.audit_action"), \
             patch("jarvis_tools._approval_context", side_effect=fake_context), \
             patch("jarvis_uia.verify_before_effect"), click as click_mock:
            result = jarvis_tools.execute_tool(name, args, approved=approved)
        return result, click_mock

    def test_ordinary_click_executes_without_approval(self):
        result, click = self._execute(
            "click_at", {"x": 60, "y": 25, "button": "left", "clicks": 1})
        self.assertTrue(result.ok, result.message)
        click.assert_called_once()
        self.assertFalse(jarvis_policy.has_pending_approval())

    def test_consequential_click_still_requires_approval(self):
        self.operation = "send_message"
        result, click = self._execute(
            "click_at", {"x": 60, "y": 25, "button": "left", "clicks": 1})
        self.assertFalse(result.ok)
        self.assertTrue(result.data.get("requires_approval"))
        click.assert_not_called()
        pending = jarvis_policy.get_pending_approval()
        self.assertIsNotNone(pending)
        self.assertTrue(jarvis_policy.confirm_pending_approval("yes", pending.request_id))
        with jarvis_policy.authorization_scope(pending.request_id):
            result, click = self._execute(
                "click_at", {"x": 60, "y": 25, "button": "left", "clicks": 1},
                approved=True)
        self.assertTrue(result.ok, result.message)
        click.assert_called_once()

    def test_unknown_operation_fails_closed(self):
        self.operation = "test"
        result, click = self._execute(
            "click_at", {"x": 60, "y": 25, "button": "left", "clicks": 1})
        self.assertFalse(result.ok)
        click.assert_not_called()
        self.assertFalse(jarvis_policy.has_pending_approval())

    def test_unverifiable_target_blocks_before_dispatch(self):
        with patch("jarvis_windows.audit_action"), \
             patch("jarvis_tools._approval_context",
                   side_effect=ValueError("unverified target")), \
             patch("jarvis_windows.click_at",
                   return_value=jarvis_windows.ToolResult(True, "clicked")) as click:
            result = jarvis_tools.execute_tool(
                "click_at", {"x": 60, "y": 25, "button": "left", "clicks": 1})
        self.assertFalse(result.ok)
        click.assert_not_called()

    def test_destructive_shortcut_keeps_full_gate(self):
        self.operation = "close_window"
        result, _click = self._execute("send_shortcut", {"shortcut": "alt+f4"})
        self.assertFalse(result.ok)
        self.assertTrue(result.data.get("requires_approval"))
        self.assertTrue(jarvis_policy.has_pending_approval())

    def test_policy_lanes(self):
        self.assertEqual(jarvis_policy.interaction_lane("send_message"), "consequential")
        self.assertEqual(jarvis_policy.interaction_lane("save"), "consequential")
        self.assertEqual(jarvis_policy.interaction_lane("search"), "ordinary")
        self.assertEqual(jarvis_policy.interaction_lane("edit_text"), "ordinary")
        self.assertEqual(jarvis_policy.interaction_lane("activate_control"), "ordinary")
        self.assertIsNone(jarvis_policy.interaction_lane("close_window"))
        self.assertIsNone(jarvis_policy.interaction_lane("unknown"))


class OrdinaryLaneRevalidationTests(unittest.TestCase):
    def test_ordinary_lane_ignores_unrelated_state_change(self):
        binding = _binding("search")
        fresh = _binding("search")
        fresh["state_digest"] = "digest-2"  # unrelated window state moved
        with jarvis_uia.effect_scope("click_at", {"x": 60, "y": 25}, binding, lane="ordinary"), \
             patch("jarvis_uia.prepare_interaction", return_value=fresh):
            jarvis_uia.verify_before_effect()  # must not raise

    def test_ordinary_lane_blocks_moved_target(self):
        binding = _binding("search")
        fresh = _binding("search", rect=(200, 10, 300, 40))
        with jarvis_uia.effect_scope("click_at", {"x": 60, "y": 25}, binding, lane="ordinary"), \
             patch("jarvis_uia.prepare_interaction", return_value=fresh):
            with self.assertRaises(jarvis_uia.UnverifiableInteraction):
                jarvis_uia.verify_before_effect()

    def test_consequential_lane_keeps_full_binding_equality(self):
        binding = _binding("send_message")
        fresh = _binding("send_message")
        fresh["state_digest"] = "digest-2"
        with jarvis_uia.effect_scope("click_at", {"x": 60, "y": 25}, binding), \
             patch("jarvis_uia.prepare_interaction", return_value=fresh):
            with self.assertRaises(jarvis_uia.UnverifiableInteraction):
                jarvis_uia.verify_before_effect()

    def test_non_button_target_revalidates_then_falls_through_to_click(self):
        binding = _binding("activate_control", element_type="Pane")
        with jarvis_uia.effect_scope("click_at", {"x": 60, "y": 25}, binding, lane="ordinary"), \
             patch("jarvis_uia.verify_before_effect") as verify:
            self.assertFalse(jarvis_uia.invoke_bound_button())
        verify.assert_called_once()


if __name__ == "__main__":
    unittest.main()
