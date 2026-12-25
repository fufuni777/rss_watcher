import calendar
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import fetch_updates as fu

NOW = calendar.timegm((2026, 1, 10, 0, 0, 0))
RSS = b"""<rss version="2.0"><channel><title>T</title>
<item><guid>new</guid><title>New</title><link>https://e.com/shorts/1</link><description>&lt;b&gt;hi&lt;/b&gt;</description><pubDate>Fri, 09 Jan 2026 00:00:00 GMT</pubDate></item>
<item><guid>old</guid><title>Old</title><link>https://e.com/2</link><pubDate>Thu, 01 Jan 2026 00:00:00 GMT</pubDate></item>
</channel></rss>"""


def empty():
    return {"seen": {}, "pending": {}, "channels": {}}


class FetchTest(unittest.TestCase):
    def test_new_items_repeat_until_committed(self):
        state = empty()
        with mock.patch.object(fu, "http_get", return_value=RSS):
            for _ in range(2):
                items = fu.fetch([("AI", "https://e.com/rss")], state, 72, NOW)["new_items"]
                self.assertEqual([i["id"] for i in items], ["new"])
            self.assertEqual(items[0]["text"], "hi")
            self.assertTrue(items[0]["is_short"])
            self.assertEqual(fu.commit(state, NOW), 1)
            self.assertEqual(fu.fetch([("AI", "https://e.com/rss")], state, 72, NOW)["new_items"], [])

    def test_one_broken_source_does_not_stop_others(self):
        def get(url):
            if "bad" in url:
                raise OSError("down")
            return RSS
        with mock.patch.object(fu, "http_get", side_effect=get):
            result = fu.fetch([("A", "https://bad.com"), ("B", "https://e.com")], empty(), 72, NOW)
        self.assertEqual(len(result["errors"]), 1)
        self.assertEqual(len(result["new_items"]), 1)

    def test_youtube_handle_is_resolved_once(self):
        cid = "UC" + "a" * 22
        cache = {}
        with mock.patch.object(fu, "http_get", return_value=f'"externalId":"{cid}"'.encode()) as get:
            for _ in range(2):
                self.assertEqual(fu.feed_url("https://www.youtube.com/@x", cache), fu.FEED + cid)
        self.assertEqual(get.call_count, 1)


class GoogleAlertTest(unittest.TestCase):
    def test_unwraps_link_and_treats_1970_as_undated(self):
        data = b"""<feed xmlns="http://www.w3.org/2005/Atom"><title>Alert</title><entry><id>a1</id>
<title type="html">It&amp;#39;s a hook</title>
<link href="https://www.google.com/url?rct=j&amp;url=https://www.reddit.com/r/ClaudeAI/x/&amp;ct=ga"/>
<published>1970-01-01T00:00:00Z</published></entry></feed>"""
        item = fu.parse_items(data, "Reddit")[0]
        self.assertEqual(item["link"], "https://www.reddit.com/r/ClaudeAI/x/")
        self.assertEqual(item["title"], "It's a hook")
        self.assertIsNone(item["published"])


if __name__ == "__main__":
    unittest.main()
