"""Tests verifying signature and dispatch contracts for all Jarvis tools."""

import inspect
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import jarvis_tools
import jarvis_policy
import jarvis_windows


class ToolContractTests(unittest.TestCase):
    def test_tool_signatures_match_registry_arguments(self):
        """(a) Signature contract: every registered arg must be a parameter of the real callable."""
        for name, (target_func, allowed_types) in jarvis_tools._TOOLS.items():
            func = (
                getattr(jarvis_windows, target_func)
                if isinstance(target_func, str)
                else target_func
            )
            sig = inspect.signature(func)
            for arg_name in allowed_types:
                self.assertIn(
                    arg_name,
                    sig.parameters,
                    f"Tool '{name}' registry specifies argument '{arg_name}', "
                    f"but function '{getattr(func, '__name__', str(func))}' signature lacks it: {sig}",
                )

    def test_tool_dispatch_passes_exact_registry_arguments(self):
        """(b) Dispatch contract: execute_tool dispatches exact argument dict to the callable."""
        original_tools = dict(jarvis_tools._TOOLS)
        try:
            def fake_context(name, payload):
                # Option D: approval is a property of the resolved operation,
                # not the tool name. Interaction tools get a resolvable
                # ordinary target double ("search") and dispatch without a
                # prompt; HIGH tools keep the approval flow below.
                operation = "search" if name in jarvis_tools.jarvis_uia.INTERACTION_TOOLS else "send_message"
                return {"scope": "contract", "interaction": {
                    "operation": operation, "application": (1, 1, "test.exe"),
                    "window_title": "test", "label": "Search",
                }}

            with patch("jarvis_windows.audit_action"), patch("jarvis_tools._approval_context", side_effect=fake_context), patch("jarvis_uia.verify_before_effect"):
                for name, (_target_func, allowed_types) in original_tools.items():
                    received_kwargs = {}

                    def make_stub(recorder):
                        def stub(**kwargs):
                            recorder.update(kwargs)
                            return jarvis_windows.ToolResult(True, "stub")
                        return stub

                    jarvis_tools._TOOLS[name] = (make_stub(received_kwargs), allowed_types)

                    dummy_args = {}
                    for arg_name, arg_type in allowed_types.items():
                        if arg_type is str:
                            dummy_args[arg_name] = "contract"
                        elif arg_type is int:
                            dummy_args[arg_name] = 1
                        elif arg_type is list:
                            dummy_args[arg_name] = []
                        elif arg_type is dict:
                            dummy_args[arg_name] = {}
                        else:
                            dummy_args[arg_name] = "contract"

                    request_id = None
                    if jarvis_policy.classify_risk(name, dummy_args) == jarvis_policy.RiskLevel.HIGH:
                        jarvis_tools.execute_tool(name, dummy_args)
                        request_id = jarvis_policy.get_pending_approval().request_id
                        self.assertTrue(jarvis_policy.confirm_pending_approval("yes", request_id))
                    with jarvis_policy.authorization_scope(request_id):
                        result = jarvis_tools.execute_tool(name, dummy_args, approved=True)
                    self.assertTrue(result.ok, f"execute_tool failed for tool '{name}': {result.message}")
                    self.assertEqual(
                        set(received_kwargs.keys()),
                        set(allowed_types.keys()),
                        f"Stub for '{name}' received keys {set(received_kwargs.keys())}, expected {set(allowed_types.keys())}",
                    )
                    self.assertEqual(received_kwargs, dummy_args)
        finally:
            jarvis_tools._TOOLS = original_tools

    def test_open_path_regression_end_to_end(self):
        """(c) open_path regression: execute_tool('open_path', {'path': tempdir}) invokes real open_path."""
        process_mock = MagicMock(pid=4321)
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch("jarvis_windows._is_windows", return_value=True), \
                 patch("jarvis_windows.subprocess.Popen", return_value=process_mock) as popen_mock, \
                 patch("jarvis_windows.audit_action"):
                result = jarvis_tools.execute_tool("open_path", {"path": temp_dir})

                self.assertTrue(result.ok, f"execute_tool('open_path') failed: {result.message}")
                self.assertIn("Started File Explorer", result.message)
                self.assertEqual(result.data.get("pid"), 4321)
                self.assertEqual(result.data.get("kind"), "folder")
                popen_mock.assert_called_once()


if __name__ == "__main__":
    unittest.main()
