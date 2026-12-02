# ZDCURLCollector — Platform Repair Report

## Summary of Implemented Code Repairs

1. **Centralized Global Config (`app/utils/config.py`) — FIXED & VERIFIED**
   - Unified environment settings, scraping/concurrency bounds, Telegram credentials, proxy paths, and dynamic Apify token discovery (`APIFY_TOKEN`, `APIFY_TOKEN_<N>`, `APIFY_TOKEN_BACKUP`, `APIFY_TOKENS`, `APIFY_LINKEDIN_TOKEN`, `APIFY_INSTAGRAM_TOKEN`).
   - Provides secret-free `get_integration_inventory()`.

2. **Multi-Token Apify Failover (`app/utils/apify_client.py`) — FIXED & VERIFIED**
   - Executes `run_apify_actor_dataset()` via `Authorization: Bearer <token>` and fails over cleanly on `401`, `402` (quota/credits exhausted), `403`, and `429` across all configured tokens without exposing token values.

3. **Pinterest Repair (`app/scrapers/pinterest.py`, `playwright_base.py`) — FIXED**
   - Added fast Tier 1 HTTP RSS pre-flight (`/<user>/feed.rss`, `/<user>/<board>.rss`) with XML `< 2 MB` and `<!ENTITY` / `<!DOCTYPE` XXE guard.
   - Switched strategy to `direct_first`, tightened timeouts (`25s` goto, `max_retries=2`), added early `_is_login_redirect()`, added `PINTEREST_SESS`/`PINTEREST_SESSION_B64` support, and canonicalized output links to `https://www.pinterest.com/pin/<id>/`.

4. **LinkedIn Repair (`app/scrapers/linkedin.py`, `session_manager.py`) — FIXED**
   - Added in-memory cloud cookie loading (`LINKEDIN_LI_AT`, `LINKEDIN_JSESSIONID`, `LINKEDIN_SESSION_B64`) without bundling `sessions/` in Git/Docker.
   - Wired Tier 2 Apify fallback (`APIFY_LINKEDIN_TOKEN` -> Apify token pool) and Tier 3 guest company page HTML fallback, plus clear actionable sanitized errors if cloud authwall blocks anonymous requests.

5. **Instagram, Facebook, YouTube & Pipeline Delivery (`instagram.py`, `facebook.py`, `youtube.py`, `ui_api.py`, `static/index.html`) — FIXED & VERIFIED**
   - Added Instagram Apify fallback (`_scrape_instagram_apify`).
   - Enforced `normalize_post_url()` across all collected posts.
   - Eliminated false-positive `"1 sent"` in `_deliver_brand_results()`: `posts_sent` and `mark_sent()` execute strictly after `send_brand_message()` returns `True`.
   - Upgraded `static/index.html` with live integration health cards (`CONNECTED`, `DISCONNECTED`, `AUTHENTICATION_FAILED`, `SUCCEEDED`, `FAILED`, `NOT_TESTED`), sanitized `r.error` display, and clickable `target="_blank" rel="noopener noreferrer"` links.

6. **Playwright Process Safety (`playwright_base.py`) — VERIFIED**
   - Shielded `page/context/browser.close()` with `asyncio.wait_for(..., timeout=5.0)` inside `finally:` to prevent leaked Chromium instances inside 512 MB Render containers.
