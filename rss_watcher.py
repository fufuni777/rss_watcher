import hashlib
import feedparser
import smtplib
from email.message import EmailMessage
import os
from dotenv import load_dotenv
from collections import defaultdict
from datetime import datetime  # 新增此行

# 切換工作目錄為目前程式所在目錄
os.chdir(os.path.dirname(os.path.abspath(__file__)))

# log 檔案大小上限為 10MB
LOG_PATH = "rss_watcher.log"
MAX_LOG_SIZE = 10 * 1024 * 1024  # 10MB

# 如果 log 檔案超過限制，先刪除
if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > MAX_LOG_SIZE:
    os.remove(LOG_PATH)

# 讀取 .env 設定
load_dotenv()

EMAIL_TO = os.getenv('EMAIL_TO')
SMTP_SERVER = os.getenv('SMTP_SERVER')
SMTP_PORT = int(os.getenv('SMTP_PORT', 465))
SMTP_USERNAME = os.getenv('SMTP_USERNAME')
SMTP_PASSWORD = os.getenv('SMTP_PASSWORD')

RSS_LIST_FILE = 'rss_list.txt'
HASH_DIR = 'hashes'

# 確保 hashes 資料夾存在
os.makedirs(HASH_DIR, exist_ok=True)

def log(msg):
    print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}")

def load_hashes(file_path):
    if os.path.exists(file_path):
        with open(file_path, 'r') as f:
            return set(line.strip() for line in f)
    return set()

def save_hashes(file_path, hash_set):
    with open(file_path, 'w') as f:
        for h in hash_set:
            f.write(h + '\n')

def send_html_email(subject: str, html_body: str):
    msg = EmailMessage()
    msg['Subject'] = subject
    msg['From'] = SMTP_USERNAME
    msg['To'] = EMAIL_TO
    msg.set_content("Your email client does not support HTML content.")
    msg.add_alternative(html_body, subtype='html')

    with smtplib.SMTP_SSL(SMTP_SERVER, SMTP_PORT) as server:
        server.login(SMTP_USERNAME, SMTP_PASSWORD)
        server.send_message(msg)

def extract_category_from_url(rss_url: str) -> str:
    parts = rss_url.replace("https://", "").split("/")
    if 'rss.xml' in parts:
        parts.remove('rss.xml')
    for p in reversed(parts):
        if p and not p.startswith("www") and p != 'rss':
            return p.lower()
    return 'uncategorized'

def check_all_rss():
    if not os.path.exists(RSS_LIST_FILE):
        print(f"RSS list file '{RSS_LIST_FILE}' not found.")
        return

    with open(RSS_LIST_FILE, 'r') as f:
        rss_urls = [line.strip() for line in f if line.strip()]

    updates = []
    valid_hash_files = set()

    for rss_url in rss_urls:
        try:
            log(f"🔍 Checking: {rss_url}")
            feed = feedparser.parse(rss_url)
            entries = feed.entries[:5]  # 檢查前 5 篇文章
            hash_filename = f"hash_multi_{hashlib.md5(rss_url.encode()).hexdigest()}.txt"
            hash_file = os.path.join(HASH_DIR, hash_filename)
            valid_hash_files.add(hash_filename)

            saved_hashes = load_hashes(hash_file)
            new_hashes = set()

            for entry in entries:
                uid = entry.link + entry.published
                uid_hash = hashlib.md5(uid.encode()).hexdigest()

                if uid_hash not in saved_hashes:
                    title = entry.title
                    link = entry.link
                    summary = entry.get("description") or entry.get("summary", "(No summary)")
                    category = extract_category_from_url(rss_url)
                    updates.append({
                        'title': title,
                        'link': link,
                        'summary': summary,
                        'source': rss_url,
                        'category': category
                    })
                    new_hashes.add(uid_hash)

            if new_hashes:
                save_hashes(hash_file, saved_hashes.union(new_hashes))
            else:
                log("✅ No new articles.")
        except Exception as e:
            log(f"⚠️ Error checking {rss_url}: {e}")

    # Email 組裝與寄送
    if updates:
        subject = f"📰 {len(updates)} New Article(s) from Your RSS Feeds"

        categorized = defaultdict(list)
        for u in updates:
            categorized[u['category']].append(u)

        html_parts = ['<h2>🗞️ RSS Feed Updates (Grouped by Category)</h2>']
        for category, items in categorized.items():
            html_parts.append(f'<h3>{category.capitalize()}</h3><ul>')
            for u in items:
                html_parts.append(f"""
                    <li style="margin-bottom: 20px;">
                        <strong><a href="{u['link']}" target="_blank">{u['title']}</a></strong><br>
                        <div style="font-size: 14px;">{u['summary']}</div>
                        <div style="font-size: 12px; color: #888;">Source: {u['source']}</div>
                    </li>
                """)
            html_parts.append('</ul>')

        html_body = '\n'.join(html_parts)
        send_html_email(subject, html_body)
        log("✅ Email with updates sent.")
    else:
        log("✅ No updates found.")

    # 清理不再使用的舊 hash 檔案
    for filename in os.listdir(HASH_DIR):
        if filename.startswith("hash_multi_") and filename.endswith(".txt"):
            if filename not in valid_hash_files:
                try:
                    os.remove(os.path.join(HASH_DIR, filename))
                    log(f"🧹 Removed outdated hash file: {filename}")
                except Exception as e:
                    log(f"⚠️ Failed to remove {filename}: {e}")

if __name__ == '__main__':
    check_all_rss()
