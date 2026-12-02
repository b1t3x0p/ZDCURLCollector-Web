# Session & Proxy Health Report — ZDCURLCollector

> **Strict Rule 6 & 8 Compliance**: No cookie values, tokens, or session files were modified or printed.

---

## 1. Proxy Infrastructure Audit

| Test Name | Type | Expected Result | Actual Result | Status | File & Line |
|---|---|---|---|---|---|
| **`ProxyManager` Parsing & Rotation** | Unit (Isolated) | Parses `proxy/proxies_live1.txt`, prepends priority proxies, rotates round-robin | Loaded `604` proxy URLs (302 unique `IP:Port` -> `http://` + `socks5://`); first 4: `['http://84.47.150.125:1080', 'socks5://84.47.150.125:1080', 'http://4.221.164.109:443', 'socks5://103.20.184.66:1111']` | **PASS** | `app/utils/proxy_manager.py:27-81`, `proxy/proxies_live1.txt` |
| **Platform Proxy Strategy Configuration** | Static Audit | Direct vs proxy-first rules per platform | `facebook: never`, `linkedin: never`, `youtube: never`, `instagram: proxy_first`, `pinterest: proxy_first` | **PASS** | `app/scrapers/playwright_base.py:46-52` |
| **Telegram Proxy Failover List** | Static Audit | `proxy/working_tg_proxies.txt` readable | 7 proxy entries present (`http://` & `socks5://`), merged with 7 hardcoded fallbacks in `bot.py:169-187` | **PASS** | `proxy/working_tg_proxies.txt`, `app/telegram_bot/bot.py:169-189` |
| **Live Proxy Connectivity** | Live | Test all 604 proxies externally | Not executed (per Phase 8: no aggressive proxy testing) | **NOT TESTED** | `proxy/proxies_live1.txt` |

---

## 2. Session JSON & Persistent Profile Inventory (Read-Only)

| Platform | Flat Cookie File (`sessions/<platform>_session.json`) | Cookie Expiry Audit (as of `2026-12-02`) | Persistent Profiles (`sessions/profiles/<platform>/`) | Status |
|---|---|---|---|---|
| **Instagram** | Present (`10` cookies, `user_agent` set) | `4` expired auxiliary cookies; critical `sessionid` **ACTIVE** (`until 2027-06-22`) | **6 profiles**: `acc_2`, `acc_3`, `acc_4`, `acc_5`, `default`, `godfather_bittu` | **PASS (Files Present)** |
| **Facebook** | **MISSING** (`sessions/facebook_session.json` not found; backup copy sits in `FBBBACKUPP PRIOFILESS/`) | N/A (missing active file) | **0 active profiles** (`sessions/profiles/facebook/` is empty; `acc_1..acc_7`, `default` moved to `sessions/profiles/FBBBACKUPP PRIOFILESS/`) | **FAIL** |
| **LinkedIn** | Present (`23` cookies, `user_agent` set) | `9` expired auxiliary cookies; critical `li_at` **ACTIVE** (`until 2027-06-22`) | **1 profile**: `default` | **PASS (Files Present)** |
| **Pinterest** | Present (legacy `list` of `7` cookies, no `user_agent`) | `3` expired auxiliary cookies; `_pinterest_sess` **ACTIVE** (`until 2027-06-10`) | **1 profile**: `default` | **PASS (Files Present)** |

> **Important Note**: `playwright_base.py:275` uses persistent profiles whenever `sessions/profiles/<platform>/` is non-empty, ignoring `<platform>_session.json`. Because `greenlet._greenlet` fails to load on Python 3.14 and Playwright Chromium is missing, persistent profile SQLite cookie freshness (`audit_profiles.py`) could not be checked live.
