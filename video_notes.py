"""用 Gemini API 觀看公開的 YouTube 影片，輸出詳細筆記給 Claude 整理重點。

    python video_notes.py https://www.youtube.com/watch?v=...

API 金鑰由 Claude 雲端環境的 Network secret 自動加到請求裡；在其他地方執行時，
請設定環境變數 GEMINI_API_KEY。失敗時結束代碼為 1，並印出原因。
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

MODEL = "gemini-3.8-flash"
API = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
PROMPT = """Take detailed notes on what is actually said and shown in this video, in English.
Use only the video itself. Do not use outside knowledge and do not guess.
Include, each with a [mm:ss] timestamp:
1. The main question or thesis.
2. Every key argument in order, with the reasoning and examples given for it.
3. All important numbers, statistics, names, rankings and tools, exactly as stated.
4. Conclusions, recommendations, and any caveats the speaker admits.
Write "unclear" where something cannot be made out. Skip sponsor segments and greetings."""


def build_request(url):
    body = {
        "contents": [{"parts": [{"file_data": {"file_uri": url}}, {"text": PROMPT}]}],
        "generationConfig": {"mediaResolution": "MEDIA_RESOLUTION_LOW"},
    }
    key = os.environ.get("GEMINI_API_KEY", "provided-by-network-secret")
    return urllib.request.Request(
        API,
        data=json.dumps(body).encode("utf-8"),
        headers={"x-goog-api-key": key, "Content-Type": "application/json"},
        method="POST",
    )


def extract_notes(response):
    candidate = (response.get("candidates") or [{}])[0]
    parts = candidate.get("content", {}).get("parts", [])
    text = "".join(p.get("text", "") for p in parts if not p.get("thought")).strip()
    reason = candidate.get("finishReason")
    if not text or reason not in (None, "STOP"):
        raise ValueError(f"沒有取得完整筆記（finishReason={reason}，{response.get('promptFeedback', {})}）")
    return text


def get_notes(url, tries=3):
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(build_request(url), timeout=170) as res:
                return extract_notes(json.load(res))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:1000]
            if exc.code not in (429, 500, 503) or attempt == tries - 1:
                raise ValueError(f"HTTP {exc.code}：{detail}") from exc
            time.sleep(15 * (attempt + 1))


def main():
    if len(sys.argv) != 2 or not re.match(r"https://www\.youtube\.com/(watch\?v=|shorts/)[\w-]{11}$", sys.argv[1]):
        print(__doc__, file=sys.stderr)
        return 1
    try:
        print(get_notes(sys.argv[1]))
        return 0
    except (ValueError, urllib.error.URLError, TimeoutError) as exc:
        print(f"無法取得影片內容：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
