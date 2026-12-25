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


PER_MINUTE = "Generate content input tokens per minute limit exceeded. Please retry in 42.6s."
PER_DAY = '"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier" Please retry in 42.6s.'


def http_error(code, body="error"):
    return urllib.error.HTTPError(URL, code, "error", {}, io.BytesIO(body.encode()))


class NotesTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, {"GEMINI_API_KEY": "k"}))
        tmp = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(mock.patch.object(vn, "USAGE_LOG", tmp / "usage"))
        self.enterContext(mock.patch.object(vn, "LOCK_FILE", tmp / "lock"))
        self.sleep = self.enterContext(mock.patch.object(vn.time, "sleep"))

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

    def test_daily_quota_is_not_retried(self):
        for body in (PER_DAY, "unknown quota"):
            result, urlopen = self.call(http_error(429, body))
            self.assertIsInstance(result, ValueError)
            self.assertEqual(urlopen.call_count, 1)

    def test_per_minute_quota_waits_as_told_then_retries(self):
        notes, _ = self.call(http_error(429, PER_MINUTE), stream(("ok", False, "STOP")))
        self.assertEqual(notes, "ok")
        self.assertAlmostEqual(self.sleep.call_args.args[0], 47.6)

    def test_waits_between_videos_by_token_count(self):
        self.assertEqual(vn.cooldown_seconds([], 1000), 0)
        for tokens, expected in ((130_000, 65), (340_000, 125)):
            self.assertEqual(vn.cooldown_seconds([{"time": 1000, "input_tokens": tokens}], 1000), expected)
        self.assertEqual(vn.cooldown_seconds([{"time": 0, "input_tokens": 1}], 1000), 0)

    def test_usage_line_adds_up_videos(self):
        usage = vn.usage_of({"usageMetadata": {"promptTokenCount": 95 * 600, "totalTokenCount": 60000}})
        self.assertIn("2 部影片，約 20 分鐘，120,000 tokens", vn.usage_line([usage] * 2))


if __name__ == "__main__":
    unittest.main()
