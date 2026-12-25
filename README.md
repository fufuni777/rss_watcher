# rss_watcher

定時抓取 YouTube 頻道與 RSS 的新內容，由 Claude 摘要後寄信。

| 檔案 | 用途 |
| --- | --- |
| `sources.txt` | 追蹤清單，每行 `分類 \| 網址`，要增減來源改這裡 |
| `fetch_updates.py` | 抓取新項目並記錄已處理的項目 |
| `fetch_articles.py` | 從 Hacker News 列出 Claude 相關文章，供 Claude 篩選 |
| `video_notes.py` | 用 Gemini API 取得影片實際內容的筆記 |
| `send_digest.py` | 用 Resend 寄出摘要 |
| `DIGEST.md` | Claude 定時任務每次執行的步驟與摘要格式 |
| `rss_watcher.py`、`rss_list.txt` | 原本的版本：在自己的電腦執行，經 SMTP 寄出未摘要的 RSS |

新網域的來源要先在 Claude 雲端環境的網路設定中開放，才抓得到。

測試：`python -m unittest discover -s tests`
