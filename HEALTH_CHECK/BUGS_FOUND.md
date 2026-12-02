# Bugs & Reliability Issues Found — ZDCURLCollector

All bugs below were directly verified from source files and Phase 1–10 test executions.

---

## Critical / Blocker Issues

1. **Broken Virtual Environment (`venv/`)** — *Runtime Blocker*
   - **Evidence**: `venv/bin/python` and `venv/bin/python3.13` are `0` bytes; `venv/bin/python3` is a dangling symlink to `/home/b1t3x0p/Downloads/le-jsurl/usr/bin/python3`. Running `./check_sessions.sh` or `./venv/bin/python run.py` fails with `Permission denied` (exit `126`). Meanwhile host Python is `3.14.7`, incompatible with Python `3.13` C extensions (`greenlet._greenlet`, `pydantic_core`) in `venv/lib/python3.13/site-packages`.
   - **Files**: `venv/bin/*`, `venv/pyvenv.cfg`, `check_sessions.sh`, `login_helper.sh`.

2. **Missing Playwright Chromium Binary** — *Runtime Blocker*
   - **Evidence**: `~/.cache/ms-playwright` does not exist on the host, preventing Playwright scrapers (`instagram`, `linkedin`, `pinterest`, `facebook` fallback) and `app/main.py` lifespan startup check from launching headless Chromium.
   - **Files**: `app/main.py:56-67`, `app/scrapers/playwright_base.py:245-330`.

3. **Hardcoded Tokens & Plaintext Bot Token Logging** — *Critical Security Bug*
   - **Evidence**: Hardcoded Apify token in `app/scrapers/facebook.py:183`, `scratch/test_apify.py:7`, `scratch/test_apify_fb.py:6`; hardcoded Telegram Bot token in `sessions/find_fast_tg_proxy.py:7`. Additionally, `httpx` logs `INFO` requests containing the full `https://api.telegram.org/bot<TOKEN>/...` URL to `telegram_bot.log`, `fastapi.log`, and `logs/2026-06-25/25junemanual1.log:40`.
   - **Files**: `app/scrapers/facebook.py:183,187`, `app/main.py:24`, `run_telegram_bot.py:23`, `sessions/find_fast_tg_proxy.py:7`.

4. **Unauthenticated Public Endpoints + SSRF Regex + `Dockerfile` Secret Baking** — *Critical Security Bug*
   - **Evidence**: `run_project.sh:119` exposes port `8000` via `ngrok` with zero auth; `app/utils/platform_detector.py:9-49` uses unanchored regexes (`http://127.0.0.1:8080/?instagram.com/` matched `"instagram"` in Phase 3 test); `Dockerfile:52` runs `COPY .env* ./`.

---

## High Severity Bugs

5. **Cross-Run Deduplication Wiped Before Every Scheduled, Manual & CLI Run**
   - **Evidence**: `clear_sent_posts_cache()` deletes `data/sent_posts.json` in `app/telegram_bot/scheduler.py:92`, `app/telegram_bot/ui_api.py:349`, and `scrape_brands_one_by_one.py:37`. Confirmed in Phase 4 test: previously sent URL became `is_new=True` after `run_scrape_cycle()`.

6. **`Dockerfile --workers 2` Breaks `/api/status/{run_id}` Polling**
   - **Evidence**: `Dockerfile:71` launches 2 Uvicorn workers, while `app/telegram_bot/ui_api.py:25` stores `active_runs` in process-local RAM.

7. **`background_upload_and_post` Missing `try/except/finally` & Run Logging**
   - **Evidence**: `app/telegram_bot/ui_api.py:491-619`. Confirmed in Phase 6 test: raising `RuntimeError` inside `background_upload_and_post` left `active_runs[run_id]["status"] == "running"` forever. Also omits `setup_run_logging()`.

8. **Facebook Active Persistent Profiles & Session File Missing**
   - **Evidence**: `sessions/profiles/facebook/` is empty and `sessions/facebook_session.json` does not exist (`sessions/profiles/FBBBACKUPP PRIOFILESS/` holds the archived profiles).

9. **Facebook Local Fallback Strips Query Parameters From Permalink URLs**
   - **Evidence**: `app/scrapers/facebook.py:122` (`clean_url = abs_url.split("?")[0]`). Confirmed in Phase 3 test: `/permalink.php?story_fbid=999&id=111` became `https://www.facebook.com/permalink.php`.

10. **`TelegramAlertHandler` Async Re-entrancy Loop Hazard**
    - **Evidence**: `app/telegram_bot/bot.py:473-495` resets `_local.is_sending = False` before `loop.create_task(send_admin_message(msg))` runs. Confirmed in Phase 5 mocked failover test: `logger.warning` at `bot.py:166` triggered a second recursive `_send_message_with_fallback` attempt!

11. **DOM XSS in Web Dashboard (`static/index.html`)**
    - **Evidence**: `static/index.html:1093-1102,1115,1129-1142` injects `post_url`, `platform`, `brand`, and `filename` into `innerHTML` without escaping.

---

## Medium & Low Severity Bugs / Performance & Packaging Issues

12. **`max_posts` Hardcoded to `1`** in `app/telegram_bot/ui_api.py:341,493` and `static/index.html:696,738,973,1032`.
13. **Multiplicative Retry Amplification**: `ui_api.py:79` (5 retries) × `playwright_base.py:236` (`max(3, num_profiles)` = 6 for Instagram) = up to **30 Chromium launches** per failing URL.
14. **`scrape_brands_one_by_one.py` <-> `bot.py` Warning Mismatch**: `bot.py:117-136` ignores `message="no_recent_posts"` / `"all_duplicates"` and returns `""` when `posts` is empty (confirmed in Phase 5 test).
15. **`run_telegram_bot.py:90` Polling Has No Proxy Failover** (unlike `_send_message_with_fallback`).
16. **Unsynchronized `data/sent_posts.json` I/O & Naive `active_runs` Eviction**: `dedup.py:93-112` lacks file locking; `ui_api.py:29-33` evicts oldest 10 keys even if still running.
17. **Hardcoded Sleeps & Sequential Browser Restarts**: `playwright_base.py` launches/closes Chromium per URL with 3.5–7.5s extra sleeps; `scheduler.py:131` sleeps 60–120s even after the final profile; `ui_api.py:575,605` sleeps 10–18s/URL + 15–30s/brand.
18. **`app/tools/detect_channel.py:116` Import-Time Side Effect**: Calls `asyncio.run(poll_for_channel())` without `if __name__ == "__main__":`.
19. **Broken Packaging Files**: `build.bat` references missing `.env.example` and `setup.bat`; `installer.iss` passes unsupported `--install-browsers` to `run.py`; `ZDCURLCollector.spec` includes unlisted `webview`.
20. **Unused / Dead Code**: `main.py` (root), `app/utils/retry.py`, `playwright_base.py:106-184`, `dedup.py:68-90`, `youtube.py:78-84`, `package.json`, and unused `.env` keys (`APIFY_TOKEN_BACKUP`, `APIFY_TOKEN_2`, `APIFY_LINKEDIN_TOKEN`).
