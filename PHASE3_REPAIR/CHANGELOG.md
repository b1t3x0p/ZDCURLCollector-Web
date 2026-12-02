# Phase 3 Repair Changelog — ZDCURLCollector

Baseline backup: `backups/pre_phase3_20261202_120700/` (and broken venv archived at `backups/venv_broken_pre_phase3/`).

---

## 1. Environment & Playwright Repair
- Replaced broken `venv/` (0-byte `python`/`python3.13`, dangling symlink) with a clean Python `3.12.14` virtual environment (`venv/`) containing all `requirements.txt` packages + `pytest`.
- Installed Playwright Chromium `131.0.6778.33` (`~/.cache/ms-playwright/chromium-1148` & `chromium_headless_shell-1148`).
- Verified `./check_sessions.sh`, `./venv/bin/python`, `app.main`, and headless Chromium launch.

## 2. Security Hardening
- **`app/utils/security.py`** *(new)*: Added `require_api_auth` (enforces `API_AUTH_TOKEN` via `Bearer` or `X-API-Key` using `hmac.compare_digest`; when unset, allows loopback-only requests and rejects external/`X-Forwarded-For` traffic with `401`) and `get_allowed_origins()`.
- **`app/utils/platform_detector.py`**: Replaced unanchored substring regexes with strict `urllib.parse.urlparse` scheme (`http`/`https`), credential rejection, private/loopback IP rejection, and anchored hostname allowlisting to prevent SSRF.
- **`app/scrapers/facebook.py`**: Removed hardcoded fallback `APIFY_TOKEN` literal; moved Apify authentication from URL query `?token=` to `Authorization: Bearer` header.
- **`scratch/test_apify.py`, `scratch/test_apify_fb.py`, `sessions/find_fast_tg_proxy.py`**: Removed hardcoded Apify and Telegram Bot token literals; loaded from environment variables via `dotenv`.
- **`app/telegram_bot/bot.py`**: Silenced `httpx` and `httpcore` loggers to `WARNING` in `setup_telegram_log_handler()` so `TELEGRAM_BOT_TOKEN` in Telegram API URLs is never logged to disk.
- **`app/main.py`**: Replaced wildcard CORS (`*` + `allow_credentials=True`) with explicit `ALLOWED_ORIGINS` (`allow_credentials=False`); protected `/recent-posts`, `/api/*`, and `/output/{filename}` (with path-traversal validation); sanitized unhandled `500` error responses; updated lifespan session check to recognize persistent profiles.
- **`static/index.html`**: Eliminated DOM XSS (`innerHTML` -> `document.createElement` + `.textContent` + `isSafeHttpUrl` scheme check), added session-based `API_AUTH_TOKEN` prompt/headers, added dynamic `/health` status badge check, and exposed `max_posts` numeric inputs (`1–50`).
- **`app/scrapers/pinterest.py`**: Fixed Strategy C `page.evaluate` JS template interpolation by passing `board_username` as a parameter; removed unused `extract_username` import.
- **`app/tools/check_sessions.py` & `audit_profiles.py`**: Redacted partial cookie value output to `[SET]` and fixed hardcoded `sys.path` in `audit_profiles.py`.
- **`Dockerfile`, `.dockerignore`, `.gitignore`, `.env.example`**: Removed `COPY .env* ./` from `Dockerfile`, changed `--workers 2` to `--workers 1`, and added `.dockerignore`, `.gitignore`, and `.env.example`.

## 3. Pipeline, Scraper, Bot, Scheduler & Packaging Fixes
- **`app/telegram_bot/dedup.py`**: Added `threading.Lock`, POSIX `fcntl.flock`, and atomic `os.replace` writes; implemented `prune_old(days=30)`.
- **`app/telegram_bot/scheduler.py`**: Removed automatic `clear_sent_posts_cache()` call so cross-run deduplication persists across scheduled runs; added `is_recent_post` filter, `prune_old(days=30)`, and skipped inter-profile sleep after the final profile.
- **`app/telegram_bot/ui_api.py`**:
  - Removed automatic `clear_sent_posts_cache()` and hardcoded `max_posts = 1` overrides in `background_scrape_and_post` and `background_upload_and_post`.
  - Extracted shared `_process_brand_urls` helper; wrapped `background_upload_and_post` in `try/except/finally` with `setup_run_logging("file")` and `"failed"` status assignment on error.
  - Added `MAX_UPLOAD_BYTES` (10 MB) and `ManualScrapeRequest` bounds (`max_posts` 1..50, `urls` <= 500).
  - Eliminated `5 * 6 = 30` multiplicative Playwright retries in `scrape_single_url` (`max_attempts = 1` for Playwright platforms).
  - Improved `add_active_run` eviction to drop completed/failed jobs before running ones.
- **`scrape_brands_one_by_one.py`**: Removed automatic `clear_sent_posts_cache()` (now opt-in via `--clear-cache` CLI flag).
- **`app/telegram_bot/bot.py`**: Fixed `TelegramAlertHandler` recursion hazard (ignores `app.telegram_bot.bot`, `httpx`, `httpcore`, `telegram` loggers; adds 60s per-message cooldown; tracks background tasks); updated `format_brand_message` to render `⚠️ Not posted from last 4 days` when `result.message == "no_recent_posts"`.
- **`run_telegram_bot.py`**: Added `_build_polling_application()` with direct-first then `proxy/working_tg_proxies.txt` failover.
- **`app/scrapers/facebook.py`**: Added `_clean_facebook_url()` to preserve `fbid`, `story_fbid`, `id`, `v`, `set`, `multi_permalinks` while stripping tracking parameters.
- **`app/scrapers/youtube.py`**: Replaced unreachable fallback with `/shorts` -> `/videos` fallback (updating `channel_url` so video URLs stay `/watch?v=...`).
- **`app/utils/proxy_manager.py` & `app/utils/session_manager.py`**: Added thread locks and deduplication.
- **`app/utils/date_parser.py`**: Fixed `is_recent_post` lower bound (`-1 <= delta.days <= 4`) and docstring accuracy.
- **`app/tools/detect_channel.py`**: Guarded `asyncio.run(poll_for_channel())` with `if __name__ == "__main__":`.
- **`main.py`, `run.py`, `ZDCURLCollector.spec`, `build.bat`**: Delegated root `main.py` to `app.main:app`, added `--install-browsers` support in `run.py`, removed unlisted `'webview'` from `.spec`, and updated `build.bat` error hint.

## 4. Automated Regression Suite
- Added **`tests/test_regression_suite.py`** (`26` test cases covering environment, Playwright, SSRF, auth, CORS, XSS, hardcoded secrets, token logging, Facebook permalinks/Apify Bearer header, YouTube fallback, ProxyManager, persistent dedup, `max_posts` propagation, upload error recovery, scheduler, Docker config, and E2E `.xlsx` -> report flow).
