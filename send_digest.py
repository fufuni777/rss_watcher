"""用 Resend 寄出摘要。

    python send_digest.py --to 收件信箱 --subject 主旨 --html digest.html --key 2026-01-10

API 金鑰由 Claude 雲端環境的 Network secret 自動加到請求裡；在其他地方執行時，
請設定環境變數 RESEND_API_KEY。相同的 --key 在 24 小時內重送，Resend 只會寄出一次。
"""
import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

API = "https://api.resend.com/emails"
SENDER = "資訊摘要 <onboarding@resend.dev>"


def build_request(to, subject, html, key):
    body = {"from": SENDER, "to": [to], "subject": subject, "html": html}
    token = os.environ.get("RESEND_API_KEY", "provided-by-network-secret")
    return urllib.request.Request(
        API,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "rss-watcher/1.0",
            "Idempotency-Key": f"digest-{key}",
        },
        method="POST",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--to", required=True)
    parser.add_argument("--subject", required=True)
    parser.add_argument("--html", required=True, help="HTML 檔案路徑")
    parser.add_argument("--key", required=True, help="這封信的唯一代號，例如日期")
    args = parser.parse_args()

    html = Path(args.html).read_text(encoding="utf-8")
    if not html.strip():
        print("信件內容是空的，沒有寄出", file=sys.stderr)
        return 1
    try:
        with urllib.request.urlopen(build_request(args.to, args.subject, html, args.key), timeout=30) as res:
            print("已寄出，id：" + json.load(res)["id"])
            return 0
    except urllib.error.HTTPError as exc:
        print(f"寄信失敗 HTTP {exc.code}：{exc.read().decode('utf-8', 'replace')}", file=sys.stderr)
    except (urllib.error.URLError, TimeoutError) as exc:
        print(f"寄信失敗：{exc}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
