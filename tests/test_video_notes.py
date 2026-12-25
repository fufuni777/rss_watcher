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
        self.count = self.enterContext(mock.patch.object(vn, "count_tokens", return_value=50_000))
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

    def test_waits_only_when_the_last_minute_would_go_over(self):
        records = [{"time": 1000, "input_tokens": 100_000}, {"time": 1030, "input_tokens": 100_000}]
        self.assertEqual(vn.cooldown_seconds([], 200_000, 1031), 0)
        self.assertEqual(vn.cooldown_seconds(records, 20_000, 1031), 0)
        self.assertEqual(vn.cooldown_seconds(records, 100_000, 1031), 34)
        self.assertEqual(vn.cooldown_seconds(records, 200_000, 1031), 64)
        self.assertEqual(vn.cooldown_seconds(records, 200_000, 2000), 0)

    def test_long_video_is_split_below_the_limit(self):
        parts = vn.split_video(URL, 500_000)
        self.assertEqual(len(parts), 3)
        self.assertTrue(all(tokens < vn.TOKENS_PER_MINUTE for _, tokens in parts))
        clips = [body["contents"][0]["parts"][0]["videoMetadata"] for body, _ in parts]
        self.assertEqual(clips[0]["endOffset"], clips[1]["startOffset"])
        self.assertNotIn("endOffset", clips[2])
        self.count.return_value = 300_000
        done = [stream(("a", False, "STOP")), stream(("b", False, "STOP"))]
        self.assertEqual(self.call(*done)[0], "a\n\nb")

    def test_usage_line_adds_up_videos(self):
        response = {"usageMetadata": {
            "promptTokenCount": vn.TOKENS_PER_SECOND_OF_VIDEO * 600, "totalTokenCount": 60000}}
        records = [vn.usage_of(response, url) for url in ("a", "b", "b")]
        self.assertIn("2 部影片，約 30 分鐘，180,000 tokens", vn.usage_line(records))


if __name__ == "__main__":
    unittest.main()
