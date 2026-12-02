# Pinterest Repair Report

## Original Failure
On live Render (`https://zdcurlcollector-kgb3.onrender.com`), scraping a Pinterest profile displayed **`Failed`** (`❌ Failed`) in the dashboard without further diagnostic detail.

## Exact Root Cause
1. **120s URL Timeout Exhaustion on `0.1 CPU`:** `app/scrapers/pinterest.py` used `40s` `page.goto()` timeouts across Strategies A (`/_created/`), B (base profile + tab click), and C (first board), plus up to `12.5s` scrolling and `MAX_RETRIES=3` in `playwright_base.py` (combined worst case > `400s`), exceeding `SCRAPE_URL_TIMEOUT_SECONDS=120`.
2. **Missing Fast Public Pre-Flight:** Pinterest exposes public RSS feeds (`/<user>/feed.rss`, `/<user>/<board>.rss`) that return pin links, captions, thumbnails, and `pubDate` timestamps in `< 1s` without booting headless Chromium.
3. **Unnecessary Proxy Retry Ordering & Early Login Gate Miss:** `PLATFORM_PROXY_STRATEGY["pinterest"]` used `"proxy_first"`, and `_scrape_pinterest_page` did not fail fast when Pinterest redirected to `/login`.
4. **Canonical Host Handling:** `_pins_to_posts` hardcoded `https://in.pinterest.com/pin/{pin_id}/` instead of canonical `https://www.pinterest.com/pin/{pin_id}/`, and `canonicalize_pin_url` lacked pre-rewrite domain verification.

## Files Changed
- `app/scrapers/pinterest.py`
- `app/scrapers/playwright_base.py`
- `app/utils/session_manager.py`
- `static/index.html`
- `tests/test_platform_pipeline.py`

## Fix Implemented
1. **Tier 1 HTTP RSS Pre-Flight (`_fetch_pinterest_http_fallback`):** Fetches `https://www.pinterest.com/<user>/feed.rss` (or `<board>.rss`) with `httpx.AsyncClient(timeout=12.0)`, validates XML size `< 2 MB` and rejects `<!ENTITY` / `<!DOCTYPE` (XXE protection), parses `<item>` pins + `pubDate`, and canonicalizes URLs.
2. **Tightened Tier 2 Playwright Fallback:** Switched `"pinterest"` to `"direct_first"`, reduced `max_retries=2`, lowered per-navigation timeout to `25s`, added early `_is_login_redirect()` check, and added support for `PINTEREST_SESS` / `PINTEREST_SESSION_B64` environment cookies in `session_manager.py`.
3. **Canonical URLs & Honest Empty Handling:** `canonicalize_pin_url()` verifies `detect_platform(url) == "pinterest"` and outputs `https://www.pinterest.com/pin/<id>/`. Non-login pages with `0` pins return `posts_found=0, message="no_posts_found"` cleanly; failed scrapes surface sanitized `.error` text on the dashboard card.

## Tests Performed & Verification Result
- `tests/test_platform_pipeline.py::test_pinterest_rss_success_and_login_failure`: **PASSED** (verified RSS extraction, `evil.example` rejection, `www.pinterest.com` canonicalization, UTC `pubDate` parsing, XXE `<!DOCTYPE` guard, and `ValueError` login redirect failure).
- Full suite: **44/44 passed**.
- Live Render post-repair scrape: **NOT TESTED** (pending operator approval to push & redeploy to Render).

## Remaining Limitations
- If Pinterest rate-limits/login-gates a profile's public RSS feed **and** blocks unauthenticated datacenter requests in Render, set `PINTEREST_SESS` or `PINTEREST_SESSION_B64` in Render Environment Variables.
