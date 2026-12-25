"""用 Gemini API 觀看公開的 YouTube 影片，輸出詳細筆記給 Claude 整理重點。

    python video_notes.py https://www.youtube.com/watch?v=...   # 取得一部影片的筆記
    python video_notes.py --usage                               # 印出這次執行的總用量

API 金鑰從環境變數 GEMINI_API_KEY 讀取，不會印出或寫入檔案。
失敗時結束代碼為 1，並印出原因。每部影片最多花 9 分鐘。
會自動排隊並間隔時間，避免超過免費版每分鐘的 token 上限；每日額度用完時不重試。
"""
import fcntl
import http.client
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

MODELS = ["gemini-3.8-flash", "gemini-3.6-flash"]  # 第一個忙線時改用下一個，兩者都有免費額度
API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent?alt=sse"
ATTEMPTS_PER_MODEL = 2
RETRY_WAIT_SECONDS = 20


class GiveUp(ValueError):
    """重試也沒有用的錯誤。"""

USAGE_LOG = Path("/tmp/gemini_usage.jsonl")
LOCK_FILE = Path("/tmp/gemini.lock")
TOKENS_PER_MINUTE = 250_000  # 免費版每分鐘的輸入上限
TOKENS_PER_SECOND_OF_VIDEO = 95  # 低解析度下實測約 93 到 96，用來估計影片長度
MAX_SECONDS_PER_VIDEO = 540
PROMPT = """Take detailed notes on what is actually said and shown in this video, in English.
Use only the video itself. Do not use outside knowledge and do not guess.
Include, each with a [mm:ss] timestamp:
1. The main question or thesis.
2. Every key argument in order, with the reasoning and examples given for it.
3. All important numbers, statistics, names, rankings and tools, exactly as stated.
4. Conclusions, recommendations, and any caveats the speaker admits.
Write "unclear" where something cannot be made out. Skip sponsor segments and greetings."""


def build_request(url, model):
    body = {
        "contents": [{"parts": [{"file_data": {"file_uri": url}}, {"text": PROMPT}]}],
        "generationConfig": {"mediaResolution": "MEDIA_RESOLUTION_LOW"},
    }
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise ValueError("沒有設定環境變數 GEMINI_API_KEY")
    return urllib.request.Request(
        API.format(model=model),
        data=json.dumps(body).encode("utf-8"),
        headers={"x-goog-api-key": key, "Content-Type": "application/json"},
        method="POST",
    )


def merge_stream(lines, deadline=float("inf")):
    """把串流回傳的片段合併成一份完整回應。串流能避免長時間沒有資料而被中斷連線。"""
    text, merged = [], {}
    for line in lines:
        if time.time() > deadline:
            raise TimeoutError("超過單部影片的時間上限")
        line = line.decode("utf-8").strip()
        if not line.startswith("data:"):
            continue
        chunk = json.loads(line[5:])
        merged.update({k: chunk[k] for k in ("usageMetadata", "promptFeedback") if k in chunk})
        for candidate in (chunk.get("candidates") or [])[:1]:
            parts = candidate.get("content", {}).get("parts", [])
            text += [p.get("text", "") for p in parts if not p.get("thought")]
            merged["finishReason"] = candidate.get("finishReason") or merged.get("finishReason")
    merged["text"] = "".join(text).strip()
    return merged


def extract_notes(response):
    if not response["text"] or response.get("finishReason") != "STOP":
        raise ValueError(
            f"沒有取得完整筆記（finishReason={response.get('finishReason')}，{response.get('promptFeedback', {})}）")
    return response["text"]


def usage_of(response):
    usage = response.get("usageMetadata", {})
    prompt = usage.get("promptTokenCount", 0)
    return {
        "time": time.time(),
        "input_tokens": prompt,
        "tokens": usage.get("totalTokenCount", 0),
        "minutes": prompt / TOKENS_PER_SECOND_OF_VIDEO / 60,
    }


def read_usage():
    lines = USAGE_LOG.read_text(encoding="utf-8").splitlines() if USAGE_LOG.exists() else []
    return [json.loads(line) for line in lines]


def usage_line(records):
    minutes = sum(r["minutes"] for r in records)
    tokens = sum(r["tokens"] for r in records)
    return f"今日 Gemini 用量：處理 {len(records)} 部影片，約 {minutes:.0f} 分鐘，{tokens:,} tokens"


def cooldown_seconds(records, now):
    """距離上一部影片還要等多久，才不會超過每分鐘上限。"""
    if not records:
        return 0
    last = records[-1]
    minutes = max(1, math.ceil(last["input_tokens"] / TOKENS_PER_MINUTE))
    return max(0, last["time"] + minutes * 60 + 5 - now)


def quota_wait_seconds(body):
    """每分鐘上限回傳要等的秒數；每日額度或無法判斷時回傳 None。"""
    if re.search(r"per ?day", body, re.I) or not re.search(r"per ?minute", body, re.I):
        return None
    match = re.search(r"retry in ([\d.]+)s", body) or re.search(r'"retryDelay": *"([\d.]+)s"', body)
    return min(float(match.group(1)) if match else 60, 90) + 5


def request_once(url, model, deadline):
    """回傳（筆記, 重試前要等的秒數, 問題）。"""
    timeout = max(1, min(120, deadline - time.time()))
    try:
        with urllib.request.urlopen(build_request(url, model), timeout=timeout) as res:
            response = merge_stream(res, deadline)
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        problem = f"{model} HTTP {exc.code}：{body[:600]}"
        if exc.code == 429:
            wait = quota_wait_seconds(body)
            if wait is None:
                raise GiveUp("額度用完，不重試。" + problem) from exc
            return None, wait, problem
        if exc.code not in (500, 503):
            raise GiveUp(problem) from exc
        return None, RETRY_WAIT_SECONDS, problem
    except (OSError, http.client.HTTPException) as exc:
        return None, RETRY_WAIT_SECONDS, f"{model} 連線中斷或逾時：{exc}"
    with USAGE_LOG.open("a", encoding="utf-8") as log:
        log.write(json.dumps(usage_of(response)) + "\n")
    return extract_notes(response), 0, None


def get_notes(url):
    """依序處理影片；忙線、逾時、斷線或每分鐘上限會等待後重試，再換下一個模型。"""
    with LOCK_FILE.open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        deadline = time.time() + MAX_SECONDS_PER_VIDEO
        wait = cooldown_seconds(read_usage(), time.time())
        problem = "超過單部影片的時間上限"
        for model in [m for m in MODELS for _ in range(ATTEMPTS_PER_MODEL)]:
            if time.time() + wait >= deadline:
                break
            time.sleep(wait)
            notes, wait, problem = request_once(url, model, deadline)
            if notes:
                return notes
        raise GiveUp(problem)


def main():
    if sys.argv[1:] == ["--usage"]:
        print(usage_line(read_usage()))
        return 0
    if len(sys.argv) != 2 or not re.match(r"https://www\.youtube\.com/(watch\?v=|shorts/)[\w-]{11}$", sys.argv[1]):
        print(__doc__, file=sys.stderr)
        return 1
    try:
        print(get_notes(sys.argv[1]))
        return 0
    except ValueError as exc:
        print(f"無法取得影片內容：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
