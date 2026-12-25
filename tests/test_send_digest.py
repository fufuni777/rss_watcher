import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import send_digest as sd


class RequestTest(unittest.TestCase):
    def test_request_has_one_recipient_and_idempotency_key(self):
        req = sd.build_request("a@example.com", "主旨", "<p>hi</p>", "2026-01-10")
        body = json.loads(req.data)
        self.assertEqual(body["to"], ["a@example.com"])
        self.assertEqual(body["subject"], "主旨")
        self.assertEqual(req.get_header("Idempotency-key"), "digest-2026-01-10")


if __name__ == "__main__":
    unittest.main()
