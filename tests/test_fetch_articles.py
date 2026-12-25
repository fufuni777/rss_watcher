import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import fetch_articles as fa


def hit(number, url, points):
    return {"objectID": str(number), "title": f"t{number}", "url": url, "points": points,
            "num_comments": 1, "created_at": "2026-01-01T00:00:00Z"}


class CollectTest(unittest.TestCase):
    def test_keeps_best_copy_and_skips_seen_and_social_posts(self):
        hits = [
            hit(1, "https://a.com/x", 20), hit(2, "https://a.com/x/#part", 90), hit(3, "https://b.com", 50),
            hit(4, "https://www.reddit.com/r/x", 99), hit(5, "https://x.com/y", 99), hit(6, None, 30),
        ]
        articles = fa.collect(hits, {"https://b.com": 1})
        self.assertEqual([a["discussion"][-1] for a in articles], ["2", "6"])
        self.assertEqual(articles[1]["link"], articles[1]["discussion"])


if __name__ == "__main__":
    unittest.main()
