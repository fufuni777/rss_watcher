import io
import os
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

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

    def test_quota_error_is_not_retried(self):
        error = urllib.error.HTTPError(vn.API, 429, "quota", {}, io.BytesIO(b"quota"))
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "k"}), \
                mock.patch.object(vn.urllib.request, "urlopen", side_effect=error) as urlopen:
            with self.assertRaises(ValueError):
                vn.get_notes("https://www.youtube.com/watch?v=aaaaaaaaaaa")
        self.assertEqual(urlopen.call_count, 1)

    def test_usage_line_adds_up_videos(self):
        response = {"usageMetadata": {"totalTokenCount": 60000, "promptTokensDetails": [
            {"modality": "AUDIO", "tokenCount": 32 * 600}, {"modality": "VIDEO", "tokenCount": 40000}]}}
        line = vn.usage_line([vn.usage_of(response)] * 2)
        self.assertIn("2 部影片，約 20 分鐘，120,000 tokens", line)


if __name__ == "__main__":
    unittest.main()
