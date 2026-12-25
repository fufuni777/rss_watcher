"""從 Hacker News 列出近期的 Claude 相關文章，輸出 JSON 給 Claude 篩選。

    python fetch_articles.py fetch  --state hn_state.json    # 列出還沒看過的文章
    python fetch_articles.py commit --state hn_state.json    # 信寄出後，才標記為已看過

這裡只用分數和網址做初步過濾，有沒有技術價值由 Claude 讀過原文後判斷。
"""
import argparse
import json
import sys
import time
import urllib.parse
from urllib.parse import urlsplit

from fetch_updates import commit, http_get, load_state, plain, save_state

API = "https://hn.algolia.com/api/v1/search_by_date?"
QUERIES = ["Claude", "Anthropic"]
MIN_POINTS = 10
SKIP_HOSTS = {  # 社群短文、影片、圖片與對話分享，通常讀不到完整文章
    "twitter.com", "x.com", "reddit.com", "youtube.com", "youtu.be", "claude.ai", "files.catbox.moe", "imgur.com",
}


def search(query, since):
    params = {
        "query": query,
        "tags": "story",
        "numericFilters": f"created_at_i>{int(since)},points>={MIN_POINTS}",
        "restrictSearchableAttributes": "title,url",
        "hitsPerPage": 100,
    }
    return json.loads(http_get(API + urllib.parse.urlencode(params)))["hits"]


def host_of(url):
    return (urlsplit(url).hostname or "").removeprefix("www.")


def collect(hits, seen):
    """去除重複、看過的和不適合的文章，分數高的排前面。同一篇文章只留分數最高的一則。"""
    articles, urls = [], set()
    for hit in sorted(hits, key=lambda h: -(h.get("points") or 0)):
        url = hit.get("url") or ""
        key = url.split("#")[0].rstrip("/") or hit["objectID"]
        if key in urls or key in seen or host_of(url) in SKIP_HOSTS:
            continue
        urls.add(key)
        discussion = f"https://news.ycombinator.com/item?id={hit['objectID']}"
        articles.append({
            "id": key,
            "title": hit["title"],
            "link": url or discussion,
            "discussion": discussion,
            "points": hit.get("points") or 0,
            "comments": hit.get("num_comments") or 0,
            "published": hit["created_at"],
            "text": plain(hit.get("story_text")),
        })
    return articles


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["fetch", "commit"])
    parser.add_argument("--state", required=True)
    parser.add_argument("--lookback-hours", type=float, default=72)
    args = parser.parse_args()

    state, now = load_state(args.state), time.time()
    if args.action == "commit":
        print(f"已標記 {commit(state, now)} 篇為已看過")
    else:
        try:
            hits = [h for q in QUERIES for h in search(q, now - args.lookback_hours * 3600)]
        except (OSError, ValueError, KeyError) as exc:
            print(f"無法取得 Hacker News 文章：{exc}", file=sys.stderr)
            return 1
        articles = collect(hits, state["seen"])
        state["pending"] = {a["id"]: now for a in articles}
        print(json.dumps({"articles": articles}, ensure_ascii=False, indent=2))
    save_state(args.state, state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
