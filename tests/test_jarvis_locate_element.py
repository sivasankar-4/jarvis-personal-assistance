"""Tests for grounded visual UI element location and confirmation."""

import io
import json
import os
import re
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from PIL import Image

import jarvis_policy
import jarvis_tasks
import jarvis_tools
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

        # Determine which reply to use based on user message content
        if '"marker": <int>' in user_content:
            # SoM locate call - return marker
            reply = self.replies.pop(0) if self.replies else '{"marker": 1}'
        elif "Reply with ONLY the word YES or NO" in user_content:
            # Confirmation call (both cell confirm and refine confirm)
            reply = self.replies.pop(0) if self.replies else "YES"
        elif "Find the center" in user_content:
            # Coarse locate call
            reply = self.replies.pop(0) if self.replies else '{"x": 500, "y": 500}'
        elif '"marker": <int>' in user_content:
            # SoM locate call (alternative phrasing)
            reply = self.replies.pop(0) if self.replies else '{"marker": 1}'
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


class LocateElementTests(unittest.TestCase):
    def setUp(self):
        self.environment = patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}, clear=False)
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def _locate(self, image, origin, locate_reply, description="the Save button", target="screen", confirm_reply="YES", refine_reply=None, refine_confirm_reply="YES", cell_confirm_reply="YES"):
        replies = [locate_reply, confirm_reply]
        if target == "screen":
            if refine_reply is None:
                refine_reply = '{"marker": 15}'
            # Screen target needs: coarse_locate, cell_confirm, refine_locate, refine_confirm, final_refine_confirm
            replies = [locate_reply, cell_confirm_reply, refine_reply, refine_confirm_reply, refine_confirm_reply]
        else:
            # active_window uses coarse path: coarse_locate, confirm
            replies = [locate_reply, confirm_reply]
        client = _FakeClient(replies)
        with patch("jarvis_vision.os.name", "nt"), patch("jarvis_vision._capture_with_origin", return_value=(image, origin)), patch("jarvis_vision.get_client", return_value=client):
            result = jarvis_vision.locate_element(description, target)
        return result, client

    def test_screen_coordinates_corrected(self):
        # Marker 72 on 1280x720 -> candidate (900, 540). Crop origin (660, 300).
        # Refine marker 15 on 480x480 -> (100, 60). Final point: (760, 360).
        result, client = self._locate(Image.new("RGB", (1920, 1080)), (0, 0), '{"marker": 72}', refine_reply='{"marker": 15}')
        self.assertTrue(result.ok)
        self.assertEqual((result.data["x"], result.data["y"]), (760, 360))
        self.assertTrue(result.data["confirmed"])
        self.assertIn("(760, 360)", result.message)
        # calls[0] is the coarse SoM locate, now a vision() call: its
        # question must name the element.
        self.assertIn("vision", client.calls[0])
        self.assertIn("the Save button", client.calls[0]["vision"])

    def test_active_window_origin_added(self):
        result, _ = self._locate(Image.new("RGB", (800, 600)), (100, 50), '{"x": 500, "y": 250}', target="active_window")
        self.assertTrue(result.ok)
        self.assertEqual((result.data["x"], result.data["y"]), (500, 250))

    def test_not_found_skips_confirmation(self):
        # Both attempts return absent; call_count = 2 (one locate per attempt, no confirm on absent)
        client = _FakeClient(['{"marker": -1}', '{"marker": -1}'])
        image = Image.new("RGB", (100, 100))
        with patch("jarvis_vision.os.name", "nt"), patch("jarvis_vision._capture_with_origin", return_value=(image, (0, 0))), patch("jarvis_vision.get_client", return_value=client):
            result = jarvis_vision.locate_element("the Save button", "screen")
        self.assertFalse(result.ok)
        self.assertIn("couldn't find", result.message)
        self.assertEqual(len(client.calls), 2)

    def test_prose_wrapped_json(self):
        result, _ = self._locate(Image.new("RGB", (1920, 1080)), (0, 0), 'At {"marker": 72}.', refine_reply='{"marker": 15}')
        self.assertTrue(result.ok)
        self.assertEqual((result.data["x"], result.data["y"]), (760, 360))

    def test_garbage_answer_fails(self):
        result, _ = self._locate(Image.new("RGB", (100, 100)), (0, 0), "near the top")
        self.assertFalse(result.ok)
        self.assertNotIn("x", result.data)

    def test_clamped_to_image(self):
        # Marker 144 -> candidate (1860, 1020). Crop origin (1440, 600).
        # Refine marker 144 -> (460, 460). Final: (1900, 1060).
        result, _ = self._locate(Image.new("RGB", (1920, 1080)), (0, 0), '{"marker": 144}', refine_reply='{"marker": 144}')
        self.assertTrue(result.ok)
        self.assertEqual((result.data["x"], result.data["y"]), (1900, 1060))

    def test_confirm_rejects_hallucination(self):
        # Both attempts: locate found, confirm NO -> retry, attempt 2 same -> final unconfirmed
        client = _FakeClient(['{"marker": 72}', "NO", '{"marker": 72}', "NO"])
        image = Image.new("RGB", (1920, 1080))
        with patch("jarvis_vision.os.name", "nt"), patch("jarvis_vision._capture_with_origin", return_value=(image, (0, 0))), patch("jarvis_vision.get_client", return_value=client):
            result = jarvis_vision.locate_element("the Print button", "screen")
        self.assertFalse(result.ok)
        self.assertIn("couldn't confirm", result.message)
        self.assertNotIn("x", result.data)

    def test_confirm_garbage_rejected(self):
        # Both attempts: garbage confirm -> not confirmed -> retry; attempt 2 same -> final unconfirmed
        client = _FakeClient(['{"marker": 72}', "It looks like it.", '{"marker": 72}', "It looks like it."])
        image = Image.new("RGB", (100, 100))
        with patch("jarvis_vision.os.name", "nt"), patch("jarvis_vision._capture_with_origin", return_value=(image, (0, 0))), patch("jarvis_vision.get_client", return_value=client):
            result = jarvis_vision.locate_element("the Save button", "screen")
        self.assertFalse(result.ok)

    def test_confirm_call_failure_rejected(self):
        # Both attempts: confirm raises -> not confirmed -> retry; attempt 2 same -> final unconfirmed
        client = _FakeClient(['{"marker": 72}', RuntimeError("offline"), '{"marker": 72}', RuntimeError("offline")])
        image = Image.new("RGB", (100, 100))
        with patch("jarvis_vision.os.name", "nt"), patch("jarvis_vision._capture_with_origin", return_value=(image, (0, 0))), patch("jarvis_vision.get_client", return_value=client):
            result = jarvis_vision.locate_element("the Save button", "screen")
        self.assertFalse(result.ok)
        self.assertNotIn("x", result.data)

    def test_confirmation_request_content(self):
        result, client = self._locate(Image.new("RGB", (1920, 1080)), (0, 0), '{"marker": 72}', refine_reply='{"marker": 15}')
        self.assertTrue(result.ok)
        # calls[0] = coarse SoM locate (vision); calls[1] = cell confirm (vision)
        locate_call, confirm_call = client.calls[0], client.calls[1]
        self.assertIn("vision", locate_call)
        self.assertIn("the Save button", locate_call["vision"])
        self.assertIn("vision", confirm_call)
        self.assertIn("red rectangle", confirm_call["vision"])
        self.assertIn("the Save button", confirm_call["vision"])
        self.assertIn("YES", confirm_call["vision"])
        first_bytes = locate_call["image_bytes"]
        self.assertNotEqual(first_bytes, confirm_call["image_bytes"])

    def test_marker_drawn(self):
        result, client = self._locate(Image.new("RGB", (1920, 1080)), (0, 0), '{"marker": 72}', refine_reply='{"marker": 15}')
        self.assertTrue(result.ok)
        # calls[1] = cell confirm (vision); its image carries the red rectangle
        marked_bytes = client.calls[1]["image_bytes"]
        with Image.open(io.BytesIO(marked_bytes)) as marked:
            self.assertTrue(any(red > 180 and green < 90 and blue < 90 for red, green, blue in marked.convert("RGB").getdata()))

    def test_bad_target_and_empty_description(self):
        client = MagicMock()
        with patch("jarvis_vision.get_client", return_value=client):
            self.assertFalse(jarvis_vision.locate_element("Save", "desktop").ok)
            self.assertFalse(jarvis_vision.locate_element("  ", "screen").ok)
        client.assert_not_called()

    def test_capture_failure(self):
        client = MagicMock()
        with patch("jarvis_vision.os.name", "nt"), patch("jarvis_vision._capture_with_origin", return_value=None), patch("jarvis_vision.get_client", return_value=client):
            self.assertFalse(jarvis_vision.locate_element("Save", "screen").ok)
        client.assert_not_called()

    def test_missing_key(self):
        with patch.dict(os.environ, {"GROQ_API_KEY": ""}), patch("jarvis_vision.KEYFILE", "missing-key-file"), patch("jarvis_vision.os.name", "nt"), patch("jarvis_vision._capture_with_origin", return_value=(Image.new("RGB", (10, 10)), (0, 0))):
            result = jarvis_vision.locate_element("Save", "screen")
        self.assertFalse(result.ok)
        self.assertIn("key", result.message.lower())

    def test_policy_moderate(self):
        self.assertEqual(jarvis_policy.classify_risk("locate_element"), jarvis_policy.RiskLevel.MODERATE)

    def test_plan_step_refused(self):
        step = jarvis_tasks.TaskStep("find", "Find", "locate_element", {"description": "Save", "target": "screen"})
        self.assertFalse(jarvis_tasks.validate_plan([step])[0])

    def test_execute_tool_wiring(self):
        client = _FakeClient(['{"marker": 72}', "YES", '{"marker": 15}', "YES"])
        with patch("jarvis_vision.os.name", "nt"), patch("jarvis_vision._capture_with_origin", return_value=(Image.new("RGB", (1920, 1080)), (0, 0))), patch("jarvis_vision.get_client", return_value=client), patch("jarvis_windows.audit_action"):
            result = jarvis_tools.execute_tool("locate_element", {"description": "the SAVE button", "target": "screen"})
        self.assertTrue(result.ok)
        self.assertIn("x", result.data)
        self.assertIn("y", result.data)

    def test_crop_geometry_centre_candidate_refine(self):
        # Marker 72 -> (900, 540). Crop 480x480 around it: (660, 300).
        # Refine marker 15 -> (100, 60). Final point: (760, 360).
        result, client = self._locate(
            Image.new("RGB", (1920, 1080)),
            (0, 0),
            '{"marker": 72}',
            refine_reply='{"marker": 15}',
            refine_confirm_reply="YES",
        )
        self.assertTrue(result.ok)
        # Verify refine payload image is 480x480
        crop_bytes = client.calls[2]["image_bytes"]
        with Image.open(io.BytesIO(crop_bytes)) as crop_img:
            self.assertEqual(crop_img.size, (480, 480))
        self.assertEqual((result.data["x"], result.data["y"]), (760, 360))

    def test_corner_clamp(self):
        # Marker 144 -> candidate (1860, 1020). Crop origin (1440, 600).
        # Refine marker 1 -> (20, 20). Final point: (1460, 620).
        result, client = self._locate(
            Image.new("RGB", (1920, 1080)),
            (0, 0),
            '{"marker": 144}',
            refine_reply='{"marker": 1}',
            refine_confirm_reply="YES",
        )
        self.assertTrue(result.ok)
        crop_bytes = client.calls[2]["image_bytes"]
        with Image.open(io.BytesIO(crop_bytes)) as crop_img:
            self.assertEqual(crop_img.size, (480, 480))
        self.assertEqual((result.data["x"], result.data["y"]), (1460, 620))

    def test_refine_negative_coordinates_unconfirmed(self):
        # refine {-1} -> unconfirmed, no x/y in data
        result, _ = self._locate(
            Image.new("RGB", (1920, 1080)),
            (0, 0),
            '{"marker": 72}',
            refine_reply='{"marker": -1}',
        )
        self.assertFalse(result.ok)
        self.assertNotIn("x", result.data)
        self.assertNotIn("y", result.data)
        self.assertIn("couldn't confirm", result.message)

    def test_crop_confirm_no_unconfirmed(self):
        # crop-confirm NO -> unconfirmed
        result, _ = self._locate(
            Image.new("RGB", (1920, 1080)),
            (0, 0),
            '{"marker": 72}',
            refine_reply='{"marker": 15}',
            refine_confirm_reply="NO",
        )
        self.assertFalse(result.ok)
        self.assertNotIn("x", result.data)
        self.assertNotIn("y", result.data)
        self.assertIn("couldn't confirm", result.message)

    def test_refine_yes_carries_refined_point(self):
        # Marker 72 -> candidate (900, 540). Crop origin (660, 300).
        # Refine marker 1 -> (20, 20). Refined point: (680, 320) != (900, 540).
        result, _ = self._locate(
            Image.new("RGB", (1920, 1080)),
            (0, 0),
            '{"marker": 72}',
            refine_reply='{"marker": 1}',
            refine_confirm_reply="YES",
        )
        self.assertTrue(result.ok)
        self.assertEqual((result.data["x"], result.data["y"]), (680, 320))
        self.assertNotEqual((result.data["x"], result.data["y"]), (900, 540))
        self.assertTrue(result.data["confirmed"])

    def test_active_window_target_no_refine(self):
        # active_window -> exactly 2 model calls, no refine
        result, client = self._locate(
            Image.new("RGB", (800, 600)),
            (100, 50),
            '{"x": 500, "y": 250}',
            target="active_window",
            confirm_reply="YES",
        )
        self.assertTrue(result.ok)
        self.assertEqual(len(client.calls), 2)


class _TextOnlyFakeClient:
    """Mimics the real text model: chat() cannot carry images.

    GroqClient.chat() hardcodes the text-only gpt-oss-20b model, so any
    locate path still routed through chat() with image_url content is
    broken live even though a permissive fake would pass it. This fake
    raises on image content so such a regression fails loudly instead
    of passing on canned JSON.
    """

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def chat(self, messages, tools=None, tool_choice="auto", max_tokens=350, temperature=0.6):
        for msg in messages:
            content = msg.get("content")
            if isinstance(content, list):
                for part in content:
                    if part.get("type") == "image_url":
                        raise TypeError("chat() cannot carry image_url content: use vision()")
        self.calls.append({"messages": messages, "tools": tools})
        raise AssertionError("chat() must not be called on the locate path")

    def vision(self, image_bytes, question, target="screen", max_tokens=300):
        self.calls.append({"vision": question, "image_bytes": image_bytes})
        if self.replies:
            reply = self.replies.pop(0)
        else:
            reply = '{"marker": 1}' if "marker" in question else '{"x": 500, "y": 500}'
        if isinstance(reply, Exception):
            raise reply
        return reply


class LocateUsesVisionModelTests(unittest.TestCase):
    """Regression: locate must go through vision(), never chat().

    The 62416e0 rewrite left _som_locate and _coarse_locate_attempt on
    client.chat() with image_url content while GroqClient.chat() hardcodes
    the text-only model — the suite stayed green because the old fakes
    accepted image content through chat(). A text-only fake makes that
    regression fail loudly.
    """

    def test_som_locate_uses_vision_not_chat(self):
        client = _TextOnlyFakeClient(['{"marker": 1}'])
        image = Image.new("RGB", (1280, 720))
        outcome, payload = jarvis_vision._som_locate(client, image, "the Save button", 80)
        self.assertEqual(outcome, "found")
        self.assertEqual(payload, (40, 40))
        self.assertEqual(len(client.calls), 1)
        self.assertIn("vision", client.calls[0])

    def test_coarse_locate_uses_vision_not_chat(self):
        client = _TextOnlyFakeClient(['{"x": 500, "y": 500}', "YES"])
        image = Image.new("RGB", (800, 600))
        outcome, payload = jarvis_vision._coarse_locate_attempt(client, image, "the Save button", "active_window")
        self.assertEqual(outcome, "confirmed")
        self.assertEqual(payload, (400, 400))
        self.assertTrue(all("vision" in call for call in client.calls))


if __name__ == "__main__":
    unittest.main()
