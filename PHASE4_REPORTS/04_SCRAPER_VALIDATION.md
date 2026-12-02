# Phase 4.5 — Scraper Acceptance Tests Report

> **Strict Rule Adherence**: Mocked tests and live integration checks are strictly separated below. No private session profiles or cookies were used for live scraping.

---

## 1. Mocked & Contract Validation

| Scraper | Checks Verified | Observed | Status |
|---|---|---|---|
| **YouTube** (`app/scrapers/youtube.py`) | `/shorts` normalization, `/videos` fallback when `/shorts` empty, `DownloadError` 404 -> `ValueError`, empty entries -> `0` posts | All assertions passed (`YT 404 ValueError OK`, `YT empty OK`, `test_youtube_shorts_with_videos_fallback` passed) | **PASS (Mocked)** |
| **Instagram** (`app/scrapers/instagram.py`) | Shortcode timestamp decode, login redirect -> `ValueError`, query-variant duplicate URL filtering, chronological sorting | `IG login redirect ValueError OK`, `IG duplicate filtering OK` | **PASS (Mocked)** |
| **Facebook** (`app/scrapers/facebook.py`) | Apify `Authorization: Bearer` header (no `?token=` in URL), HTTP 500 -> Playwright fallback, `_clean_facebook_url` preserves `story_fbid`/`id`/`fbid`/`set` & strips trackers | `FB Apify->Playwright fallback & permalink OK`, `test_facebook_apify_bearer_and_permalink_preservation` passed | **PASS (Mocked)** |
| **LinkedIn** (`app/scrapers/linkedin.py`) | Country subdomain normalization, `/authwall` -> `ValueError`, URN extraction | `LI authwall ValueError OK`, regression check passed | **PASS (Mocked)** |
| **Pinterest** (`app/scrapers/pinterest.py`) | Subdomain normalization, `/_created/` routing, parameterized `page.evaluate`, empty page -> `[]` | `PIN empty OK` | **PASS (Mocked)** |
| **Playwright Base** (`app/scrapers/playwright_base.py`) | `max_retries=2` enforced on `TimeoutError`, wraps into `RuntimeError`, closes page/context/browser | `PW_BASE retry limit & timeout wrapping OK: 2` | **PASS (Mocked)** |

---

## 2. Live Integration Status

| Platform | Live Test Attempted? | Status | Exact Reason / Evidence |
|---|---|---|---|
| **YouTube** (`@TRENDSOFINDIAPVTLTD`) | Yes (Read-only public URL) | **BLOCKED** | Failed in `0.27s` with `[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed: unable to get local issuer certificate` caused by host sandbox SSL proxy interception (`SSL_CERT_FILE`). |
| **Instagram** | No | **BLOCKED** | Requires private session profiles (`sessions/profiles/instagram/`) — skipped per Phase 4 Stop Condition ("Do not use private session profiles for live scraping"). |
| **LinkedIn** | No | **BLOCKED** | Requires private session profile/cookies (`sessions/profiles/linkedin/`) — skipped per Phase 4 Stop Condition. |
| **Facebook (Apify & Fallback)** | No | **BLOCKED** | Live Apify consumes external paid quota; local Playwright fallback has `0` active profiles in `sessions/profiles/facebook/` (archived in `FBBBACKUPP PRIOFILESS/`). |
| **Pinterest** | No | **BLOCKED** | External HTTPS traffic traverses sandbox SSL-intercepting proxy (`proxy_first` + proxy CA); requires unproxied/trusted CA environment. |
