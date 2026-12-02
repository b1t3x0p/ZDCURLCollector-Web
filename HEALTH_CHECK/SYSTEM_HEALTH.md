# System Health Summary — ZDCURLCollector

- **Audit Date**: 2026-12-02
- **Workspace**: `/home/b1t3x0p/Desktop/ZDCURLCOLEECTORFINAL`
- **Overall Verdict**: **NOT READY — CRITICAL PIPELINE FAILURE** (out-of-the-box runtime is broken due to corrupted `venv`, missing Playwright Chromium binary, and missing active Facebook session/profiles; application logic itself is **CONDITIONALLY READY — FIX REQUIRED** once environment is repaired and critical pipeline/security defects are addressed).

---

## Subsystem Health Matrix

| Subsystem | Mocked / Static Status | Live Runtime Status | Notes |
|---|---|---|---|
| **Python Virtual Environment (`venv/`)** | N/A | **FAIL** | `venv/bin/python` and `venv/bin/python3.13` are 0-byte non-executable files; `venv/bin/python3` is a broken symlink. `./check_sessions.sh` & `./venv/bin/python run.py` fail with exit code `126` (`Permission denied`). |
| **Playwright & Chromium** | **PASS (Stubbed)** | **FAIL / BLOCKED** | `~/.cache/ms-playwright` does not exist; `greenlet._greenlet` (compiled for Python 3.13) cannot load under host Python 3.14. |
| **Source Code Syntax** | **PASS** (35/35 `.py` files) | N/A | Zero syntax errors across `app/` and root scripts. |
| **Module Imports** | **PARTIAL** | **FAIL** | Under host Python 3.14 + `venv` pure-python path, 15 modules fail to import because `greenlet._greenlet` fails when importing `playwright.async_api`. |
| **YouTube Scraper** | **PASS** | **BLOCKED (Sandbox SSL)** | Mocked `yt-dlp` extraction passes. Live `yt-dlp` call failed in `0.12s` with `[SSL: CERTIFICATE_VERIFY_FAILED]` due to sandbox proxy CA path. |
| **Instagram Scraper** | **PASS** | **NOT TESTED (Blocked by Playwright env)** | Shortcode snowflake decoder & mocked page extraction pass. 6 persistent profiles and active `sessionid` cookie (`until 2027-06-22`) exist on disk. |
| **Facebook Scraper** | **PARTIAL (1 Fail)** | **NOT TESTED (Blocked by env + missing FB sessions)** | Mocked Apify primary passes. Local Playwright fallback strips `?story_fbid=...` query params (`facebook.py:122`), and `sessions/profiles/facebook/` + `sessions/facebook_session.json` are missing. |
| **LinkedIn Scraper** | **PASS** | **NOT TESTED (Blocked by Playwright env)** | URL normalization & mocked 3-strategy extraction pass. `sessions/linkedin_session.json` (`li_at` active until `2027-06-22`) + `default` profile exist. |
| **Pinterest Scraper** | **PASS** | **NOT TESTED (Blocked by Playwright env)** | Subdomain normalization, `/_created/` builder, and mocked extraction pass. |
| **Data Processing Pipeline** | **PARTIAL (1 Fail)** | N/A | Date parser, 4-day recency, TXT/XLSX parsers, and sequential output reports pass. Cross-run dedup **FAILS** because `scheduler.py:92`, `ui_api.py:349`, and `scrape_brands_one_by_one.py:37` wipe `data/sent_posts.json` before each run. |
| **Telegram Pipeline** | **PARTIAL (2 Fails)** | **NOT TESTED (Rule 4: no real TG sends)** | Message formatting, chunking, alert filtering, and config check pass. `format_brand_message` ignores CLI `no_recent_posts` warnings (`bot.py:117-136`), and `TelegramAlertHandler` triggered recursive re-entry during mocked direct-failure failover (`bot.py:166,473-495`). |
| **Web Dashboard & FastAPI API** | **PARTIAL (1 Fail)** | **BLOCKED (`venv` broken)** | `TestClient` tests for `/`, `/health`, `/recent-posts`, `/api/scrape-and-post`, `/api/upload-and-post`, `/api/status/{run_id}`, and `/api/extension/submit` pass with mocked scrapers. `background_upload_and_post` lacks `try/except`, leaving failed jobs stuck `"running"` forever (`ui_api.py:491-619`). |
| **APScheduler Automation** | **PASS** | **NOT TESTED (Rule 7)** | `AsyncIOScheduler` job registration (`max_instances=1`) and graceful shutdown pass. |
| **Proxy & Session Infrastructure** | **PARTIAL** | **NOT TESTED** | `ProxyManager` loads 604 configs and rotates properly. Active Facebook sessions/profiles are missing from `sessions/`. |
| **End-to-End Mocked Pipeline** | **PASS** | **BLOCKED (Env)** | Full mocked flow (brand -> detect -> route -> scrape -> 4d filter -> dedup -> TG format -> report + `sent_posts.json`) passed end-to-end. |

---

## Immediate Blockers to Operational Status

1. **Corrupted `venv/` & Missing Playwright Chromium Binary**: Nothing runs via `./venv/bin/python` (`Permission denied`, 0-byte binary, broken symlink), and `~/.cache/ms-playwright` is absent.
2. **Hardcoded Secrets & Plaintext Bot Token Logging**: Active Apify & Telegram tokens are hardcoded in source/scratch files and logged in plaintext by `httpx` (`logs/2026-06-25/25junemanual1.log`, `telegram_bot.log`).
3. **Cross-Run Deduplication Wiped Out**: `clear_sent_posts_cache()` deletes `data/sent_posts.json` on every scheduled, manual UI, and CLI run.
4. **Missing Active Facebook Sessions**: `sessions/profiles/facebook/` is empty and `sessions/facebook_session.json` is absent (archived in `sessions/profiles/FBBBACKUPP PRIOFILESS/`).
5. **UI/API Reliability & `Dockerfile` Defects**: `background_upload_and_post` has no error wrapper, `max_posts = 1` is hardcoded, and `Dockerfile --workers 2` breaks in-memory `/api/status/{run_id}`.
