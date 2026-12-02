# Live Deployment & Pre-Push Verification Report

**Target Render Service:** `https://zdcurlcollector-kgb3.onrender.com`  
**Audit Date:** 2026-12-02

---

## 1. Current Live Service Check
- `GET https://zdcurlcollector-kgb3.onrender.com/health` -> **`HTTP 200 OK`** (`{"status":"ok","message":"Social Scraper API is running"}`).
- The deployed container currently runs the pre-Phase-5.2 commit (`9fa48d9`). Repairs implemented locally are ready to commit and push upon operator approval.

---

## 2. Pre-Deployment Verification Summary (Post-Repair)

| Verification Gate | Result | Notes |
|---|---|---|
| Bytecode compilation (`compileall`) | **PASSED** | `app/`, `tests/`, `run.py`, `run_telegram_bot.py` (`exit 0`) |
| Automated pytest suite | **PASSED (44/44)** | `test_auth_deployment.py` (11), `test_platform_pipeline.py` (6), `test_regression_suite.py` (27) |
| Production Docker build | **PASSED** | `Dockerfile` (`python:3.12-slim-bookworm`, `requirements.lock.txt`) |
| Docker non-root execution | **PASSED** | `whoami` -> `appuser` |
| Docker `pip check` | **PASSED** | `No broken requirements found.` |
| Docker Chromium launch | **PASSED** | `131.0.6778.33` |
| Docker cloud env session injection | **PASSED** | `-e LINKEDIN_LI_AT=...` -> `linkedin_env_session: True 1` |
| Docker graceful shutdown (`SIGTERM`) | **PASSED** | `docker stop -t 10` -> exit code `0` |
| `data/sent_posts.json` integrity | **PRESERVED** | SHA256 unchanged (`fc5467c618328695a65f48bac50a4fc3a5bc8f8a4f4107441d162bf6651f3a8b`) |
| GitHub push & Render redeploy | **AWAITING OPERATOR APPROVAL** | Local repair changes not pushed yet per Phase 9 rule |

---

## 3. Render Environment Variables Needed for Full All-Platform Live Operation
In **Render Dashboard -> Service -> Environment** (never in Git), add or confirm:
1. Existing required auth & channel vars: `ACCESS_PASSWORD`, `API_AUTH_TOKEN`, `COOKIE_SECURE=true`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHANNEL_ID`, `APIFY_TOKEN`, `MAX_CONCURRENT_BROWSERS=1`.
2. **For LinkedIn on Render Free (no Persistent Disk):** set **`LINKEDIN_LI_AT`** (value of your `li_at` cookie) or base64 **`LINKEDIN_SESSION_B64`** (and/or **`APIFY_LINKEDIN_TOKEN`**).
3. **For Pinterest if RSS/anonymous profile is login-gated:** set **`PINTEREST_SESS`** or **`PINTEREST_SESSION_B64`** (optional; public RSS feeds work without cookies when accessible).
4. **For Instagram if private/rate-limited:** set **`INSTAGRAM_SESSIONID`** or **`INSTAGRAM_SESSION_B64`** (optional).
