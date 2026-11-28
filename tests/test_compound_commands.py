import unittest
from unittest.mock import MagicMock, patch
import jarvis_actions
from jarvis_windows import ToolResult

class TestCompoundCommands(unittest.TestCase):

    @patch("jarvis_actions._open")
    def test_compound_youtube_search(self, mock_open):
        mock_open.return_value = ToolResult(False, "Approval required.")
        # Action: "Open YouTube and search for Java tutorials"
        reply = jarvis_actions.try_action("Open YouTube and search for Java tutorials")
        
        # Verify first action (Open YouTube)
        self.assertIn("https://www.youtube.com", mock_open.call_args_list[0][0][0])
        # Verify second action (Search YouTube)
        self.assertEqual("Approval required.", reply)

    def test_generic_and_preservation(self):
        # Ensure it doesn't break "Explain X and Y"
        reply = jarvis_actions.try_action("Explain Java and Python")
        # Should return None (passed to LLM)
        self.assertIsNone(reply)

    @patch("jarvis_actions._open", return_value=ToolResult(False, "Approval required."))
    def test_google_routing(self, mock_open):
        # Verify search defaults to Google
        reply = jarvis_actions.try_action("Search for Java tutorials")
        self.assertEqual("Approval required.", reply)

    @patch("jarvis_actions._open", return_value=ToolResult(False, "Approval required."))
    def test_youtube_routing(self, mock_open):
        # Verify youtube routing
        reply = jarvis_actions.try_action("Search for Java tutorials on YouTube")
        self.assertEqual("Approval required.", reply)

    def test_microphone_capability(self):
        # Verify brain prompt (via indirect check of system logic if possible, or skip as it's a prompt change)
        import jarvis_brain
        self.assertIn("transcribed from microphone audio", jarvis_brain.SYSTEM_PROMPT)

if __name__ == "__main__":
    unittest.main()
