"""用 Gemini API 觀看公開的 YouTube 影片，輸出詳細筆記給 Claude 整理重點。

    python video_notes.py https://www.youtube.com/watch?v=...   # 取得一部影片的筆記
    python video_notes.py --usage                               # 印出這次執行的總用量

API 金鑰從環境變數 GEMINI_API_KEY 讀取，不會印出或寫入檔案。
失敗時結束代碼為 1，並印出原因。額度用完（HTTP 429）時不會重試。
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

MODEL = "gemini-3.8-flash"
API = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
USAGE_LOG = Path("/tmp/gemini_usage.jsonl")
AUDIO_TOKENS_PER_SECOND = 32  # Gemini 文件公布的換算，用來估計影片長度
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
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise ValueError("沒有設定環境變數 GEMINI_API_KEY")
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


def usage_of(response):
    usage = response.get("usageMetadata", {})
    audio = sum(d.get("tokenCount", 0) for d in usage.get("promptTokensDetails", []) if d.get("modality") == "AUDIO")
    return {"minutes": audio / AUDIO_TOKENS_PER_SECOND / 60, "tokens": usage.get("totalTokenCount", 0)}


def usage_line(records):
    minutes = sum(r["minutes"] for r in records)
    tokens = sum(r["tokens"] for r in records)
    return f"今日 Gemini 用量：處理 {len(records)} 部影片，約 {minutes:.0f} 分鐘，{tokens:,} tokens"


def get_notes(url, tries=3):
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(build_request(url), timeout=170) as res:
                response = json.load(res)
            with USAGE_LOG.open("a", encoding="utf-8") as log:
                log.write(json.dumps(usage_of(response)) + "\n")
            return extract_notes(response)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:1000]
            if exc.code not in (500, 503) or attempt == tries - 1:
                raise ValueError(f"HTTP {exc.code}：{detail}") from exc
            time.sleep(15 * (attempt + 1))


def main():
    if sys.argv[1:] == ["--usage"]:
        lines = USAGE_LOG.read_text(encoding="utf-8").splitlines() if USAGE_LOG.exists() else []
        print(usage_line([json.loads(line) for line in lines]))
        return 0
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
