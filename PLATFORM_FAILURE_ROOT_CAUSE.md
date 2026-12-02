# ZDCURLCollector — Live Platform Failure Root Cause Report

**Live Application:** `https://zdcurlcollector-kgb3.onrender.com`

---

## Root Cause Analysis Across All 5 Platforms

| Platform | Live Dashboard Output | Exact Root Cause | Status |
|---|---|---|---|
| **Instagram** | `1 sent` | Public/Playwright scrape extracted 1 canonical post URL and delivered to Telegram cleanly. Different URL from Facebook is expected because each platform has its own post URLs. | **VERIFIED / FIXED** (canonical normalization + Apify fallback added) |
| **Facebook** | `1 sent` | Apify (`APIFY_TOKEN`) extracted 1 recent post and delivered cleanly without requiring local Facebook cookies. | **VERIFIED / FIXED** (multi-token Apify pool + strict URL validation added) |
| **Pinterest** | `Failed` | Timed out hitting `120s` limit on Render `0.1 CPU` (`40s` goto across 3 Playwright strategies + `MAX_RETRIES=3`), had no fast public RSS pre-flight, didn't abort early on `/login`, and dashboard UI hid `r.error` behind bare `"❌ Failed"`. | **FIXED** (fast RSS pre-flight, tightened Playwright, `www.pinterest.com` URLs, clear error UI; live Render scrape **NOT_TESTED**) |
| **LinkedIn** | `Failed` | Container has `0` session files (`.dockerignore` excludes `sessions/`, Render Free has no disk), Playwright hit `/authwall`/`/login` immediately (`ValueError`), `session_manager.py` lacked env cookie injection, and `APIFY_LINKEDIN_TOKEN` was unused. | **FIXED** (`LINKEDIN_LI_AT`/`LINKEDIN_SESSION_B64` env cookies + Apify fallback + public guest scan; live Render scrape **NOT_TESTED**) |
| **YouTube** | `No new posts found` | `yt-dlp` extraction succeeded (`status="success"`), then filtered out videos older than 4 days (`is_recent_post()`) or already tracked in `data/sent_posts.json`. UI previously suppressed/under-explained `0 sent` results. | **VERIFIED / FIXED** (explicit `no_recent_posts` / `already_sent` reasons + dashboard visibility) |
| **Telegram Delivery Bug** | Potential false `"1 sent"` | `ui_api.py` previously set `posts_sent` before confirming `send_brand_message()` returned `True`. Fixed via `_deliver_brand_results()` to mark sent & report `posts_sent > 0` **only** after delivery confirmation. | **FIXED & VERIFIED** |
