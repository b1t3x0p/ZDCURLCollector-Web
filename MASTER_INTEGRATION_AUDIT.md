# ZDCURLCollector — Master Integration Audit

**Audit Date:** 2026-12-02  
**Live Service:** `https://zdcurlcollector-kgb3.onrender.com` (`GET /health` -> `HTTP 200 OK`)

---

## Integration Architecture & Status Classification

| Integration / Layer | Classification | Current State & Source |
|---|---|---|
| Centralized Global Config (`app/utils/config.py`) | **FIXED & VERIFIED** | Single authoritative accessor for auth, Telegram, dynamic numbered Apify pool (`APIFY_TOKEN`, `APIFY_TOKEN_2..N`, `APIFY_TOKEN_BACKUP`, `APIFY_TOKENS`, `APIFY_LINKEDIN_TOKEN`, `APIFY_INSTAGRAM_TOKEN`), proxies, and scraping bounds. |
| URL Validation & Normalization (`app/utils/platform_detector.py`) | **FIXED & VERIFIED** | Unified `detect_platform()`, `is_valid_platform_post_url()`, and `normalize_post_url()` enforcing HTTPS, tracking removal, meaningful key preservation, malformed `%ZZ` rejection, and SSRF protection. |
| Live Health & Telemetry (`app/utils/health.py`, `GET /api/integrations/health`) | **FIXED & VERIFIED** | Protected diagnostic endpoint reporting `CONNECTED`, `DISCONNECTED`, `AUTHENTICATION_FAILED`, `RUNNING`, `SUCCEEDED`, `FAILED`, `NOT_TESTED` cleanly without exposing secrets. |
| Telegram Bot API (`app/telegram_bot/bot.py`) | **VERIFIED** | Non-destructive `getMe` succeeded (`@sanghviscrapper_bot`, `CONNECTED`); direct + capped proxy failover active; message posting mocked in tests cleanly. |
| Apify API Pool (`app/utils/apify_client.py`) | **VERIFIED & FIXED** | Live `/v2/users/me` verified `3/3` pool tokens active in `.env`; automatic failover on `401/402/403/429` implemented and tested across Facebook, LinkedIn, and Instagram. |
| Instagram (`app/scrapers/instagram.py`) | **VERIFIED & FIXED** | Canonical `/p/` & `/reel/` URL normalization + Apify fallback added alongside local session profiles. |
| Facebook (`app/scrapers/facebook.py`) | **VERIFIED & FIXED** | Apify token-pool primary + Playwright fallback + meaningful permalink query preservation (`fbid`, `story_fbid`, `id`, `v`, `set`). |
| YouTube (`app/scrapers/youtube.py`) | **VERIFIED** | `yt-dlp` `/shorts` + `/videos` fallback + explicit `no_recent_posts` / `already_sent` telemetry classification. |
| Pinterest (`app/scrapers/pinterest.py`) | **FIXED** | Added <1s HTTP RSS pre-flight (`/<user>/feed.rss`, XXE guard), `direct_first` strategy, early `/login` check, and `PINTEREST_SESS` env support. Live cloud scrape **NOT_TESTED** post-push. |
| LinkedIn (`app/scrapers/linkedin.py`) | **FIXED** | Added `LINKEDIN_LI_AT` / `LINKEDIN_SESSION_B64` env injection, `APIFY_LINKEDIN_TOKEN` / Apify pool fallback, and public company HTML fallback. Live cloud scrape **NOT_TESTED** post-push. |
| Dashboard Health & Error UI (`static/index.html`) | **FIXED & VERIFIED** | Added Integrations & Platform Health panel (`CONNECTED` / `SUCCEEDED` / `FAILED` / `NOT_TESTED`), sanitized `r.error` rendering, and clickable `target="_blank" rel="noopener noreferrer"` links. |
| Remote Render Env Update & Push | **REQUIRES_APPROVAL** | Code is ready locally (50/50 tests + Docker pass); awaiting explicit approval before pushing new commit, updating Render env vars, or redeploying. |
