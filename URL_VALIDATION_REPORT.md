# URL Validation & Dashboard Rendering Report

## Findings Audited (Instagram, Facebook, YouTube, Pinterest, LinkedIn)
1. **Why Instagram & Facebook Had Different URLs:** Expected behavior. A brand run scrapes distinct source URLs (e.g., `instagram.com/<brand>/` -> `instagram.com/reel/<shortcode>/` and `facebook.com/<page>/` -> `facebook.com/reel/<id>/` or `/posts/...`). Each platform produces its own canonical domain and post identifier.
2. **YouTube `"No new posts found"` Classification:** YouTube (`yt-dlp`) extracts `/shorts` (falling back to `/videos`). Items older than 4 days (`is_recent_post()`) or already in `data/sent_posts.json` are excluded, resulting in `status="success", posts_sent=0`. Previously, the dashboard hid `0 sent` rows in mixed results or lacked an explanation.
3. **Lack of Post-Scrape Canonical Verification:** Extracted post URLs were not cross-checked against their expected platform domain before delivery/rendering.
4. **False-Positive Success Risk:** `ui_api.py` previously set `posts_sent` before confirming `send_brand_message(...)` returned `True`.

## Files Changed
- `app/utils/platform_detector.py` (`is_valid_platform_post_url`)
- `app/scrapers/instagram.py`, `app/scrapers/facebook.py`, `app/scrapers/youtube.py`, `app/scrapers/pinterest.py`, `app/scrapers/linkedin.py`
- `app/telegram_bot/ui_api.py` (`_deliver_brand_results`, structured `status_detail`, `source_url`, error redaction)
- `static/index.html` (`renderResults()` clickable link & error display)

## Fixes Implemented
- Added `is_valid_platform_post_url(url, expected_platform)` enforcing `http`/`https`, non-root path, no credentials, IP/localhost exclusion, and exact `detect_platform(url) == expected_platform` across all scrapers and `_process_brand_urls()`.
- Canonicalized Pinterest pins to `https://www.pinterest.com/pin/<id>/`, LinkedIn updates to `https://www.linkedin.com/...` without tracking query params, Facebook URLs keeping only meaningful query keys (`fbid`, `story_fbid`, `id`, `v`, `set`, `multi_permalinks`), and Instagram links to `https://www.instagram.com/(p|reel)/<shortcode>/`.
- Updated `static/index.html` `renderResults()` so every processed platform displays:
  - `✅ N sent` + clickable `<a href target="_blank" rel="noopener noreferrer">`
  - `ℹ️ No new posts found` + reason (`No recent posts found (older than 4 days)` / `Latest posts were already sent previously` / `No posts found on profile`)
  - `❌ Failed` + sanitized `r.error` message (never exposing tokens/cookies)
- Confirmed `mark_sent()` and `posts_sent > 0` occur strictly **after** `send_brand_message()` returns `True`, preventing duplicate publishing or lost retries.

## Verification Result
- `test_canonical_url_validation`, `test_partial_success_youtube_no_new_and_telegram_failure_retry_safety`, `test_dashboard_clickable_links_and_error_rendering`: **PASSED**.
- Full test suite: **44/44 passed**.
