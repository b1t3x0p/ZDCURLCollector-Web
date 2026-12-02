# ZDCURLCollector — Live Production Platform Failure Root Cause Audit

**Live URL Checked:** `https://zdcurlcollector-kgb3.onrender.com/health` -> `HTTP 200 {"status":"ok","message":"Social Scraper API is running"}`  
**Pipeline Clarifier:** ZDCURLCollector scrapes social profile feeds and delivers new canonical post URLs to Telegram + Dashboard (`"1 sent"` = 1 new post scraped and confirmed delivered to Telegram; `"No new posts found"` = scrape succeeded with 0 unsent posts inside the 4-day recency window).

---

## 1. Summary by Platform

| Platform | Observed Symptom | Exact Root Cause | Status |
|---|---|---|---|
| **Instagram** | `1 sent` | Public/Playwright scrape extracted 1 recent canonical URL and sent to Telegram. Note: URL differs from Facebook because each platform returns its own distinct post/reel permalink (verified expected). | **Verified + URL Hardened** |
| **Facebook** | `1 sent` | Apify (`APIFY_TOKEN`) extracted 1 recent post and sent to Telegram cleanly without needing container cookies. | **Verified + URL Hardened** |
| **Pinterest** | `Failed` (opaque `"❌ Failed"`) | (1) Playwright timed out hitting the `120s` per-URL ceiling on Render `0.1 CPU`: `pinterest.py` spent `40s+5s+8s` per strategy across Strategies A/B/C/D and `MAX_RETRIES=3`; (2) no fast HTTP RSS pre-flight existed; (3) login redirects were not detected early; (4) `static/index.html` hid `r.error`, displaying only `"❌ Failed"`. | **Fixed & Unit/Docker Verified** |
| **LinkedIn** | `Failed` (opaque `"❌ Failed"`) | (1) `.dockerignore` rightly excludes `sessions/` from the Docker image and Render Free has no Persistent Disk (`sessions_count: 0` inside container); (2) Playwright hit `/authwall` / `/login` with zero cookies and raised `ValueError`; (3) `session_manager.py` had no env-var cookie injection (`LINKEDIN_LI_AT` / `LINKEDIN_SESSION_B64`); (4) `linkedin.py` never wired `APIFY_LINKEDIN_TOKEN` / public fallback. | **Fixed & Unit/Docker Verified** |
| **YouTube** | `No new posts found` | `yt-dlp` extraction succeeded (`status="success"`), then `ui_api.py` filtered out older videos (`> 4 days` via `is_recent_post()`) or already-sent links (`data/sent_posts.json`). Dashboard previously gave no reason and hid `0 sent` cards in mixed runs. | **Verified + UX/Reason Clarity Fixed** |

---

## 2. Pipeline Reliability & Reporting Bugs Also Fixed
1. **False-Positive `"1 sent"` Risk (`app/telegram_bot/ui_api.py`):** Previously `result["posts_sent"]` was populated *before* `send_brand_message(...)` returned. If Telegram failed, the dashboard still reported `"1 sent"`. Fixed via shared `_deliver_brand_results()` helper: `posts_sent` is set and `mark_sent()` runs **only** after Telegram returns `True`.
2. **Shielded Playwright Teardown (`app/scrapers/playwright_base.py`):** Wrapped `page.close()`, `context.close()`, and `browser.close()` in `asyncio.wait_for(asyncio.shield(...), timeout=5.0)` so cancelled/timed-out Chromium instances cannot orphan processes inside 512 MB Render containers.
3. **Opaque Error Display (`static/index.html`):** Failed platform cards now display sanitized `r.error` explanations (`result-error`), and `posts_sent === 0` cards show `ℹ️ No new posts found` with exact reason (`no_recent_posts`, `already_sent`, `no_posts_found`).
