import http.client
import io
import json
import os
import sys
import unittest
import urllib.error
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import video_notes as vn


URL = "https://www.youtube.com/watch?v=aaaaaaaaaaa"


def stream(*chunks):
    lines = []
    for text, thought, reason in chunks:
        candidate = {"content": {"parts": [{"text": text, "thought": thought}]}}
        if reason:
            candidate["finishReason"] = reason
        lines.append("data: " + json.dumps({"candidates": [candidate]}) + "\r\n\r\n")
    return io.BytesIO("".join(lines).encode())


def http_error(code):
    return urllib.error.HTTPError(URL, code, "error", {}, io.BytesIO(b"error"))


class NotesTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, {"GEMINI_API_KEY": "k"}))
        self.enterContext(mock.patch.object(vn, "RETRY_WAIT_SECONDS", 0))
        self.enterContext(mock.patch.object(vn, "USAGE_LOG", Path(self.enterContext(TemporaryDirectory())) / "u"))

    def call(self, *results):
        with mock.patch.object(vn.urllib.request, "urlopen", side_effect=results) as urlopen:
            try:
                return vn.get_notes(URL), urlopen
            except ValueError as exc:
                return exc, urlopen

    def test_stream_is_merged_without_thoughts(self):
        notes, _ = self.call(stream(("thinking", True, None), ("no", False, None), ("tes", False, "STOP")))
        self.assertEqual(notes, "notes")

    def test_empty_or_truncated_answer_is_an_error(self):
        for bad in (stream(), stream(("half", False, "MAX_TOKENS")), stream(("cut", False, None))):
            self.assertIsInstance(self.call(bad)[0], ValueError)

    def test_busy_or_dropped_connection_falls_back_to_next_model(self):
        notes, urlopen = self.call(http_error(503), http.client.RemoteDisconnected("x"), stream(("ok", False, "STOP")))
        self.assertEqual(notes, "ok")
        self.assertIn(vn.MODELS[1], urlopen.call_args.args[0].full_url)

    def test_quota_error_is_not_retried(self):
        result, urlopen = self.call(http_error(429))
        self.assertIsInstance(result, ValueError)
        self.assertEqual(urlopen.call_count, 1)

    def test_usage_line_adds_up_videos(self):
        response = {"usageMetadata": {"totalTokenCount": 60000, "promptTokensDetails": [
            {"modality": "AUDIO", "tokenCount": 32 * 600}, {"modality": "VIDEO", "tokenCount": 40000}]}}
        line = vn.usage_line([vn.usage_of(response)] * 2)
        self.assertIn("2 部影片，約 20 分鐘，120,000 tokens", line)


if __name__ == "__main__":
    unittest.main()
