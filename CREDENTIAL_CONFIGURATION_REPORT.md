# ZDCURLCollector — Credential Configuration Report

**Security Guarantee:** Zero raw tokens, passwords, cookies, or session contents appear in this file.

---

## 1. Local & Project Credential Inventory

| Integration | Variable / Artifact | Present? | Classification | Validation Result |
|---|---|---|---|---|
| Dashboard Auth | `ACCESS_PASSWORD`, `API_AUTH_TOKEN` | **NO** (in local `.env`) | **MISSING (local)** / **REQUIRES_APPROVAL (Render)** | Fail-closed when unset (`HTTP 503`); must remain configured on Render Dashboard (`ACCESS_PASSWORD`, `API_AUTH_TOKEN`, `COOKIE_SECURE=true`). |
| Telegram Bot | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHANNEL_ID`, `TELEGRAM_ADMIN_USER_ID` | **YES** (`.env`) | **VERIFIED** | Read-only `bot.getMe()` succeeded (`@sanghviscrapper_bot`, `CONNECTED`). Previously exposed pre-Phase-3 token in old logs should be rotated at operator convenience. |
| Apify Pool | `APIFY_TOKEN`, `APIFY_TOKEN_2`, `APIFY_TOKEN_BACKUP`, `APIFY_LINKEDIN_TOKEN` *(+ 2 chat tokens supplied)* | **YES** (`.env`) | **VERIFIED** / **REQUIRES_APPROVAL (Rotation)** | Live read-only `/v2/users/me` verified `3/3` pool tokens active locally. Because raw Apify tokens were pasted into chat messages, **rotate them in Apify Console** and save rotated tokens only in `.env` / Render Environment. |
| Instagram | `sessions/instagram_session.json` + 6 profiles; optional `INSTAGRAM_SESSIONID` / `APIFY_INSTAGRAM_TOKEN` | **YES** (disk local) / **MISSING** (Docker image) | **VERIFIED (local)** / **MISSING (cloud env)** | Local `sessionid` active (expires `2027-06-22`). Set `INSTAGRAM_SESSIONID` / `INSTAGRAM_SESSION_B64` in Render only if public/Apify scraping hits private/rate limits. |
| Facebook | Apify primary (`APIFY_TOKEN*`); optional `FACEBOOK_C_USER` + `FACEBOOK_XS` | **YES** (via Apify) | **VERIFIED** | Works cleanly in Docker/Render using Apify token pool without local FB session files. |
| LinkedIn | `sessions/linkedin_session.json` (`li_at`), optional `LINKEDIN_LI_AT`, `LINKEDIN_SESSION_B64`, `APIFY_LINKEDIN_TOKEN` | **YES** (disk local) / **MISSING** (cloud env) | **VERIFIED (local)** / **MISSING (Render env)** | Local `li_at` active (expires `2027-06-22`). Add `LINKEDIN_LI_AT` / `LINKEDIN_SESSION_B64` / `APIFY_LINKEDIN_TOKEN` in Render Dashboard. |
| Pinterest | `sessions/pinterest_session.json` (`_pinterest_sess`); optional `PINTEREST_SESS` | **YES** (disk local) / Public RSS | **VERIFIED (local)** | Local `_pinterest_sess` active (expires `2027-06-10`). RSS works without auth; set `PINTEREST_SESS` if Render hits `/login`. |
| YouTube | None required (`yt-dlp`) | N/A | **VERIFIED** | Requires no API credentials. |
| Proxy Lists | `proxy/proxies_live1.txt`, `proxy/working_tg_proxies.txt`, `PROXY_SERVER` | **YES** (local files) | **VERIFIED** | Free IP:port files on disk; Render falls back cleanly to direct connections if omitted. |
| Render API | `RENDER_API_KEY` | **MISSING** (`.env` / shell) | **REQUIRES_APPROVAL** | Key was pasted in chat rather than stored in `.env`/logs; intentionally not logged or persisted. **Revoke and regenerate** in Render Account Settings -> API Keys. |

---

## 2. Exact Variable Checklist for Render Environment (Manual or Approved Update)
Set inside **Render Dashboard -> `zdcurlcollector-kgb3` -> Environment**:
- **Required Auth:** `ACCESS_PASSWORD`, `API_AUTH_TOKEN`, `COOKIE_SECURE=true`
- **Telegram:** `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHANNEL_ID`, `TELEGRAM_ADMIN_USER_ID`
- **Apify Pool (rotated keys):** `APIFY_TOKEN`, `APIFY_TOKEN_2`, `APIFY_TOKEN_3`, `APIFY_TOKEN_4`, `APIFY_TOKEN_BACKUP`, `APIFY_LINKEDIN_TOKEN`
- **Cloud Scraper Cookies (optional/recommended for LinkedIn):** `LINKEDIN_LI_AT` *(or `LINKEDIN_SESSION_B64`)*, `PINTEREST_SESS`, `INSTAGRAM_SESSIONID`
- **Concurrency & Stability:** `MAX_CONCURRENT_BROWSERS=1`, `MAX_CONCURRENT_JOBS=2`, `MAX_URLS_PER_JOB=25`, `ENABLE_SCHEDULER=false`, `ENABLE_TELEGRAM_POLLING=false`
