# Recommended Fixes — ZDCURLCollector (Prioritized Action Plan)

> Per audit instructions, **no changes have been applied**. Below is the exact fix sequence recommended before starting new feature development.

---

## Priority 0 — Immediate Environment & Security Remediation

1. **Rebuild `venv` and Install Playwright Chromium**:
   - Remove corrupted `venv/` and recreate using a single consistent Python 3.12 or 3.13 interpreter (e.g., `python3.12` from `uv` or system Python with matching compiled wheels), reinstall `requirements.txt`, and run `playwright install chromium`.
2. **Revoke & Remove Hardcoded Secrets + Silence `httpx` Token Logging**:
   - Rotate the exposed `TELEGRAM_BOT_TOKEN` and `APIFY_TOKEN`.
   - Remove fallback token literal in `app/scrapers/facebook.py:183` (pass token via `Authorization: Bearer` header, not query string) and delete hardcoded tokens in `scratch/test_apify.py`, `scratch/test_apify_fb.py`, and `sessions/find_fast_tg_proxy.py`.
   - Add `logging.getLogger("httpx").setLevel(logging.WARNING)` and `logging.getLogger("httpcore").setLevel(logging.WARNING)` in `app/main.py` and `run_telegram_bot.py`, and purge old log files containing the token.
   - Remove `COPY .env* ./` from `Dockerfile:52` and add `.dockerignore`.
3. **Protect Publicly Exposed Endpoints (`ngrok` / API)**:
   - Add API key / Basic / Bearer authentication middleware in `app/main.py` before exposing via `ngrok`, restrict `CORSMiddleware` `allow_origins` to explicit origins (with `allow_credentials=False`), and validate platform URLs via `urllib.parse.urlparse(url).hostname` allowlist in `app/utils/platform_detector.py` to close SSRF.
   - Escape DOM insertions in `static/index.html` (`textContent` instead of `innerHTML`) and validate URL schemes (`http:`/`https:`).

---

## Priority 1 — Restore Core Pipeline Reliability

4. **Fix Cross-Run Deduplication**:
   - Remove `clear_sent_posts_cache()` from `app/telegram_bot/scheduler.py:92`, `app/telegram_bot/ui_api.py:349`, and `scrape_brands_one_by_one.py:37` (or gate behind an explicit `--fresh` / `force_rescan=True` flag). Add file locking (`fcntl` or `asyncio.Lock`) in `app/telegram_bot/dedup.py`.
5. **Fix `background_upload_and_post` Error Handling & Logging**:
   - Wrap `app/telegram_bot/ui_api.py:491-619` in `try/except/finally`, set `active_runs[run_id]["status"] = "failed"` and `error = str(e)` on exception, and attach `setup_run_logging("file")` / `teardown_run_logging(handler)`.
6. **Fix `Dockerfile` Multi-Worker Conflict & `max_posts` Overrides**:
   - Set `--workers 1` in `Dockerfile:71` (or move `active_runs` to SQLite/Redis).
   - Remove hardcoded `max_posts = 1` overrides in `ui_api.py:341,493` and `static/index.html:973,1032`.
7. **Restore Facebook Fallback Sessions & Fix Query Param Stripping**:
   - Restore or re-capture active Facebook profiles into `sessions/profiles/facebook/` (or `sessions/facebook_session.json`) and update `app/scrapers/facebook.py:122` to preserve `fbid`, `story_fbid`, `id`, and `v` query parameters instead of `abs_url.split("?")[0]`.

---

## Priority 2 — Fix Bot, Retries & Cleanup

8. **Fix `TelegramAlertHandler` Re-entrancy**:
   - Suppress alerts emitted from `app.telegram_bot.bot` / `httpx` inside `TelegramAlertHandler.emit()`, add per-message cooldown/deduplication, and track background tasks cleanly.
9. **Fix Retry Amplification & `run_telegram_bot.py` Proxy Support**:
   - Eliminate outer `5x` retry loop in `ui_api.py:scrape_single_url` for Playwright platforms (or pass `max_retries=1` to `run_playwright_scrape`).
   - Add proxy configuration option to `ApplicationBuilder` in `run_telegram_bot.py:90`.
10. **Clean Up Packaging & Dead Code**:
    - Guard `app/tools/detect_channel.py:116` with `if __name__ == "__main__":`.
    - Align `bot.py:format_brand_message` with `scrape_brands_one_by_one.py` (`no_recent_posts` / `all_duplicates`) or remove unused `message` mutations.
    - Remove/archive `main.py` (root), `app/utils/retry.py`, `package.json`, and fix `build.bat` / `installer.iss` / `ZDCURLCollector.spec`.
