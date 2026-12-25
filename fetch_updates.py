"""抓取 sources.txt 裡所有來源的新項目，輸出 JSON 給 Claude 摘要。

    python fetch_updates.py fetch  --state state.json    # 列出新項目，狀態先記為待確認
    python fetch_updates.py commit --state state.json    # 摘要完成後，才標記為已處理

分成兩步是為了讓中途失敗的執行，下次仍會重新列出同一批項目。
"""
import argparse
import calendar
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from html import unescape
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import feedparser

FEED = "https://www.youtube.com/feeds/videos.xml?channel_id="
KEEP_DAYS = 90
MAX_TEXT = 3000


def http_get(url, tries=3):
    """YouTube 的 RSS 偶爾會短暫回 404 或 5xx，所以失敗時會重試。"""
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (rss_watcher)"})
            with urllib.request.urlopen(req, timeout=30) as res:
                return res.read()
        except (urllib.error.URLError, TimeoutError, ConnectionError):
            if attempt == tries - 1:
                raise
            time.sleep(3 * (attempt + 1))


def read_sources(path):
    sources = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        category, sep, url = line.partition("|")
        if not sep:
            category, url = "未分類", line
        source = (category.strip(), url.strip())
        if source not in sources:
            sources.append(source)
    return sources


def feed_url(url, cache):
    """把 YouTube 頻道網址轉成 RSS 網址；其他網址原樣返回。"""
    if not re.match(r"https?://(www\.|m\.)?youtube\.com/", url) or "/feeds/" in url:
        return url
    match = re.search(r"/channel/(UC[\w-]{22})", url)
    if match:
        return FEED + match.group(1)
    if url not in cache:
        page = http_get(url).decode("utf-8", "replace")
        match = re.search(r'"externalId":"(UC[\w-]{22})"', page) or re.search(
            r'rel="canonical" href="https://www\.youtube\.com/channel/(UC[\w-]{22})"', page)
        if not match:
            raise ValueError("找不到頻道 ID，請確認網址")
        cache[url] = match.group(1)
    return FEED + cache[url]


def direct_link(link):
    """Google 快訊的連結是轉址網址，取出真正的目的地。"""
    parts = urlsplit(link)
    if parts.hostname == "www.google.com" and parts.path == "/url":
        return parse_qs(parts.query).get("url", [link])[0]
    return link


def plain(html):
    text = unescape(re.sub(r"<[^>]+>", " ", html or ""))
    return re.sub(r"[ \t]+", " ", text).strip()[:MAX_TEXT]


def parse_items(data, category):
    feed = feedparser.parse(data)
    if feed.bozo and not feed.entries:
        raise ValueError(f"無法解析 RSS：{feed.bozo_exception}")
    items = []
    for entry in feed.entries:
        link = direct_link(entry.get("link", ""))
        uid = entry.get("id") or link
        if not uid:
            continue
        stamp = entry.get("published_parsed") or entry.get("updated_parsed")
        # Google 快訊會把日期填成 1970 年，視為沒有日期，否則會被當成舊項目略過
        published = (calendar.timegm(stamp) if stamp else 0) or None
        items.append({
            "id": uid,
            "category": category,
            "source": feed.feed.get("title", ""),
            "title": plain(entry.get("title", "")),
            "link": link,
            "published": published,
            "is_short": "/shorts/" in link,
            "text": plain(entry.get("summary", "")),
        })
    return items


def load_state(path):
    path = Path(path)
    state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    for key in ("seen", "pending", "channels"):
        state.setdefault(key, {})
    return state


def save_state(path, state):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def fetch(sources, state, lookback_hours, now):
    """回傳 lookback_hours 內、尚未處理過的項目；單一來源失敗不影響其他來源。"""
    new, errors, found = [], [], set()
    cutoff = now - lookback_hours * 3600
    for category, url in sources:
        try:
            items = parse_items(http_get(feed_url(url, state["channels"])), category)
        except Exception as exc:
            errors.append({"source": url, "error": str(exc)})
            continue
        for item in items:
            if item["id"] in state["seen"] or item["id"] in found:
                continue
            if item["published"] is not None and item["published"] < cutoff:
                continue
            found.add(item["id"])
            new.append(item)
    new.sort(key=lambda i: (i["category"], -(i["published"] or 0)))
    state["pending"] = {i["id"]: now for i in new}
    for item in new:
        if item["published"]:
            item["published"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(item["published"]))
    return {"new_items": new, "errors": errors, "sources_checked": len(sources)}


def commit(state, now):
    count = len(state["pending"])
    state["seen"].update(state["pending"])
    state["seen"] = {k: t for k, t in state["seen"].items() if t > now - KEEP_DAYS * 86400}
    state["pending"] = {}
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["fetch", "commit"])
    parser.add_argument("--state", required=True)
    parser.add_argument("--sources", default=str(Path(__file__).with_name("sources.txt")))
    parser.add_argument("--lookback-hours", type=float, default=72)
    args = parser.parse_args()

    state = load_state(args.state)
    if args.action == "commit":
        print(f"已標記 {commit(state, time.time())} 則為已處理")
        save_state(args.state, state)
        return 0
    result = fetch(read_sources(args.sources), state, args.lookback_hours, time.time())
    save_state(args.state, state)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    all_failed = result["sources_checked"] and len(result["errors"]) == result["sources_checked"]
    return 1 if all_failed else 0


if __name__ == "__main__":
    sys.exit(main())
