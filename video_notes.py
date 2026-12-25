"""用 Gemini API 觀看公開的 YouTube 影片，輸出詳細筆記給 Claude 整理重點。

    python video_notes.py https://www.youtube.com/watch?v=...   # 取得一部影片的筆記
    python video_notes.py --usage                               # 印出這次執行的總用量

API 金鑰從環境變數 GEMINI_API_KEY 讀取，不會印出或寫入檔案。
失敗時結束代碼為 1，並印出原因。額度用完（HTTP 429）時不會重試。
"""
import http.client
import json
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


def merge_stream(lines):
    """把串流回傳的片段合併成一份完整回應。串流能避免長時間沒有資料而被中斷連線。"""
    text, merged = [], {}
    for line in lines:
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
    audio = sum(d.get("tokenCount", 0) for d in usage.get("promptTokensDetails", []) if d.get("modality") == "AUDIO")
    return {"minutes": audio / AUDIO_TOKENS_PER_SECOND / 60, "tokens": usage.get("totalTokenCount", 0)}


def usage_line(records):
    minutes = sum(r["minutes"] for r in records)
    tokens = sum(r["tokens"] for r in records)
    return f"今日 Gemini 用量：處理 {len(records)} 部影片，約 {minutes:.0f} 分鐘，{tokens:,} tokens"


def get_notes(url):
    """忙線、逾時或斷線時重試，再換下一個模型；其他錯誤（含額度用完）直接放棄。"""
    problem = None
    for model in MODELS:
        for _ in range(ATTEMPTS_PER_MODEL):
            if problem:
                time.sleep(RETRY_WAIT_SECONDS)
            try:
                with urllib.request.urlopen(build_request(url, model), timeout=120) as res:
                    response = merge_stream(res)
            except urllib.error.HTTPError as exc:
                problem = f"{model} HTTP {exc.code}：{exc.read().decode('utf-8', 'replace')[:500]}"
                if exc.code not in (500, 503):
                    raise ValueError(problem) from exc
            except (OSError, http.client.HTTPException) as exc:
                problem = f"{model} 連線中斷或逾時：{exc}"
            else:
                with USAGE_LOG.open("a", encoding="utf-8") as log:
                    log.write(json.dumps(usage_of(response)) + "\n")
                return extract_notes(response)
    raise ValueError(problem)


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
    except ValueError as exc:
        print(f"無法取得影片內容：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
