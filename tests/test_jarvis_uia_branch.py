"""Tests for UIA branch in locate_element (TASK-027E)."""

import os
import unittest
from unittest.mock import MagicMock, patch

from PIL import Image

import jarvis_vision


class _FakeClient:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def chat(self, messages, tools=None, tool_choice="auto", max_tokens=350, temperature=0.6):
        from jarvis_llm import Message
        self.calls.append({"messages": messages, "tools": tools})
        # Determine response based on the LAST user message content
        user_content = ""
        for msg in reversed(messages):
            if msg.get("role") == "user" and msg.get("content"):
                if isinstance(msg["content"], list):
                    for part in msg["content"]:
                        if part.get("type") == "text":
                            user_content += part.get("text", "")
                elif isinstance(msg["content"], str):
                    user_content += msg["content"]
                break

        if "grid of numbered markers" in user_content:
            reply = self.replies.pop(0) if self.replies else '{"marker": 1}'
        elif "YES or NO" in user_content:
            reply = self.replies.pop(0) if self.replies else "YES"
        elif "Find the center" in user_content:
            reply = self.replies.pop(0) if self.replies else '{"x": 500, "y": 500}'
        else:
            reply = "YES"

        if isinstance(reply, Exception):
            raise reply
        return Message(content=reply, tool_calls=None)

    def vision(self, image_bytes, question, target="screen", max_tokens=300):
        self.calls.append({"vision": question, "image_bytes": image_bytes})
        if self.replies:
            reply = self.replies.pop(0)
        else:
            reply = '{"marker": 1}' if "marker" in question else '{"x": 500, "y": 500}'
        if isinstance(reply, Exception):
            raise reply
        return reply


class JarvisUiaBranchTests(unittest.TestCase):
    def test_07_uia_point_found_short_circuits_vision(self):
        with patch("jarvis_vision.os.name", "nt"), \
             patch("jarvis_uia.find_element_point", return_value=(628, 1050)), \
             patch("jarvis_vision._capture_with_origin", side_effect=RuntimeError("capture called")), \
             patch("jarvis_vision.get_client", side_effect=RuntimeError("client called")):
            result = jarvis_vision.locate_element("the Start button", "screen")

        self.assertTrue(result.ok)
        self.assertEqual(result.data.get("model"), "uia")
        self.assertEqual(result.data.get("x"), 628)
        self.assertEqual(result.data.get("y"), 1050)
        self.assertEqual(result.data.get("target"), "screen")
        self.assertTrue(result.data.get("confirmed"))

    def test_08_uia_none_falls_back_to_vision(self):
        client = _FakeClient(['{"marker": 72}', 'YES', '{"marker": 15}', 'YES'])
        image = Image.new("RGB", (1920, 1080))

        with patch("jarvis_vision.os.name", "nt"), \
             patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}, clear=False), \
             patch("jarvis_uia.find_element_point", return_value=None), \
             patch("jarvis_vision._capture_with_origin", return_value=(image, (0, 0))) as mock_capture, \
             patch("jarvis_vision.get_client", return_value=client) as mock_get_client:
            result = jarvis_vision.locate_element("the Start button", "screen")

        self.assertTrue(mock_capture.called)
        self.assertTrue(mock_get_client.called)
        self.assertTrue(result.ok)
        self.assertNotEqual(result.data.get("model"), "uia")
        self.assertEqual(result.data.get("model"), jarvis_vision._vision_model())


if __name__ == "__main__":
    unittest.main()
