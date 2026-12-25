import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import video_notes as vn


class NotesTest(unittest.TestCase):
    def test_returns_text_without_thoughts(self):
        parts = [{"text": "thinking", "thought": True}, {"text": "notes"}]
        response = {"candidates": [{"content": {"parts": parts}, "finishReason": "STOP"}]}
        self.assertEqual(vn.extract_notes(response), "notes")

    def test_empty_or_truncated_answer_is_an_error(self):
        cut = {"candidates": [{"content": {"parts": [{"text": "half"}]}, "finishReason": "MAX_TOKENS"}]}
        for response in ({}, cut):
            with self.assertRaises(ValueError):
                vn.extract_notes(response)


if __name__ == "__main__":
    unittest.main()
