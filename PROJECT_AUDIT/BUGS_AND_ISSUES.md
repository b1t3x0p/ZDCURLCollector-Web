# Bugs, Performance & Reliability Issues — ZDCURLCollector

Findings are prioritized by severity and backed by verified source code and runtime log evidence.

---

## High Severity Bugs & Broken Features

### 1. Cross-Run Deduplication Wiped Out Before Scheduled, Manual & CLI Runs
- **Evidence**:
  - `app/telegram_bot/scheduler.py:92` (`run_scrape_cycle`): calls `clear_sent_posts_cache()`.
  - `app/telegram_bot/ui_api.py:349` (`background_scrape_and_post`): calls `clear_sent_posts_cache()`.
  - `scrape_brands_one_by_one.py:37` (`run_one_by_one`): calls `clear_sent_posts_cache()`.
  - `app/telegram_bot/dedup.py:129-138`: `clear_sent_posts_cache()` deletes `data/sent_posts.json`.
- **Impact**: Scheduled bot cycles (`run_telegram_bot.py`), manual UI scrapes, and CLI scrapes erase all prior sent history at the start of every run, causing already-posted URLs to be re-posted to Telegram repeatedly. Meanwhile `background_upload_and_post()` does **not** clear the cache, causing inconsistent behavior across workflows.

### 2. `Dockerfile --workers 2` Breaks `/api/status/{run_id}` Polling
- **Evidence**: `Dockerfile:71` (`CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "8000", "--workers", "2"]`) vs. `app/telegram_bot/ui_api.py:25` (`active_runs: dict[str, dict] = {}`).
- **Impact**: `active_runs` is stored in each worker's local RAM. When running in Docker with 2 workers, `POST /api/scrape-and-post` or `/api/upload-and-post` updates Worker A's dict while `GET /api/status/{run_id}` polling frequently hits Worker B and fails with `404 Scraping run not found`, breaking the Web UI.

### 3. `background_upload_and_post` Lacks `try/except`, `setup_run_logging`, and Error Status Handling
- **Evidence**: `app/telegram_bot/ui_api.py:491-619` vs. `background_scrape_and_post` (`339-460`).
- **Impact**:
  - Any unhandled exception inside `background_upload_and_post` (e.g., disk error saving report, unexpected Playwright/Telegram error) leaves `active_runs[run_id]["status"] == "running"` forever, causing the Web UI to poll `/api/status/{run_id}` indefinitely.
  - Upload runs do not create per-run log files in `logs/YYYY-MM-DD/`.

### 4. `max_posts` Hardcoded to `1` in Both UI & Backend
- **Evidence**:
  - `app/telegram_bot/ui_api.py:341,493`: Both `background_scrape_and_post` and `background_upload_and_post` overwrite `max_posts = 1`.
  - `static/index.html:696,738,973,1032`: Hides `#max-posts-manual` and `#max-posts-upload` inputs (`display: none`) and hardcodes `const maxPosts = 1`.
- **Impact**: API callers passing `max_posts > 1` to `/api/scrape-and-post` or `/api/upload-and-post` silently receive at most 1 post per profile.

### 5. Facebook URL Query Stripping Corrupts `permalink.php` & `photo/` Post Links
- **Evidence**: `app/scrapers/facebook.py:122` (`clean_url = abs_url.split("?")[0]`) vs. `app/telegram_bot/dedup.py:58-61` (`Keep query parameters ONLY for Facebook where fbid/set is required`).
- **Impact**: In the local Playwright Facebook fallback (`_scrape_fb_page`), URLs like `https://www.facebook.com/permalink.php?story_fbid=...&id=...` or `https://www.facebook.com/photo/?fbid=...` are stripped to `https://www.facebook.com/permalink.php` or `https://www.facebook.com/photo/`, producing broken/non-unique post URLs.

### 6. Missing Active Facebook Persistent Profiles & Cookie File
- **Evidence**: `sessions/profiles/facebook/` is empty; `sessions/facebook_session.json` does not exist; profiles `acc_1..acc_7`, `default`, and `facebook_session.json` were moved into `sessions/profiles/FBBBACKUPP PRIOFILESS/`.
- **Impact**: Whenever Apify (`scrape_facebook` primary) fails, times out, or runs out of credits, the local Playwright fallback runs unauthenticated and is likely blocked by Facebook login walls.

### 7. Broken `venv` Python Binaries in Current Workspace
- **Evidence**: `venv/bin/python` and `venv/bin/python3.13` are `0` bytes; `venv/bin/python3` is a broken symlink to `/home/b1t3x0p/Downloads/le-jsurl/usr/bin/python3`.
- **Impact**: `./check_sessions.sh`, `./login_helper.sh`, and direct `./venv/bin/python` calls fail immediately until `venv` is recreated (which `run_project.sh:14-17` detects and rebuilds automatically if run).

---

## Medium Severity Bugs, Concurrency & Logic Issues

### 8. `TelegramAlertHandler` Async Re-entrancy Hazard & Unbounded Task Spawning
- **Evidence**: `app/telegram_bot/bot.py:473-495`.
- **Detail**: `self._local.is_sending = True` is reset in `finally:` immediately after `loop.create_task(send_admin_message(msg))` (before the coroutine runs). If `send_admin_message` logs a warning/error (e.g., `"All Telegram sending attempts failed"` or proxy timeout warnings), `TelegramAlertHandler.emit()` fires again asynchronously, potentially creating an alert storm/infinite feedback loop on network outages. There is also no deduplication/throttling or task reference tracking.

### 9. Multiplicative Retry Amplification (Up to 30 Browser Launches Per URL)
- **Evidence**: `app/telegram_bot/ui_api.py:79-111` (`max_attempts = 5` in `scrape_single_url`) wraps `scrape_profile()` -> `app/scrapers/playwright_base.py:236` (`actual_retries = max(3, num_profiles)` — currently `6` for Instagram!).
- **Impact**: A single broken/private Instagram URL triggers `5 * 6 = 30` sequential headless Chromium launches, taking several minutes and heavily stressing memory/CPU and proxy rate limits.

### 10. `run_telegram_bot.py` Bot Polling Lacks Proxy Fallback
- **Evidence**: `run_telegram_bot.py:90` (`ApplicationBuilder().token(token).build()`) vs. `app/telegram_bot/bot.py:141-208` (`_send_message_with_fallback`).
- **Impact**: In regions/networks where `api.telegram.org` is blocked directly (which is why `proxy/working_tg_proxies.txt` exists), `run_telegram_bot.py` fails during `application.initialize()` / `start_polling()` even though `send_admin_message` and `send_post_to_channel` have proxy failover.

### 11. `scrape_brands_one_by_one.py` vs. `bot.py:format_brand_message` Contract Mismatch
- **Evidence**: `scrape_brands_one_by_one.py:129,149` sets `scrape_resp.message = "no_recent_posts"` / `"all_duplicates"` and appends empty-`posts` `ScrapeResponse` objects to `all_scrape_responses`. However, `bot.py:117-137` (`format_brand_message`) never inspects `result.message`; if no platform has `len(result.posts) > 0`, it returns `""` (skipping the message), and otherwise omits those platforms completely.
- **Impact**: The documented `"⚠️ Not posted from last 4 days"` warning behavior (described in `PROJECT.md:112`) is only written to `output/*.txt` (`ui_api.py` doesn't even write that; only `scrape_brands_one_by_one.py:131` does) and is never sent to Telegram.

### 12. Windows Packaging & Installer Script Mismatches
- **Evidence**:
  - `build.bat:55` tries to `copy .env.example` (file does not exist in repo) and `build.bat:26` references `setup.bat` (does not exist).
  - `installer.iss:31` executes `ZDCURLCollector.exe --install-browsers`, but `run.py` does not parse CLI arguments or support `--install-browsers`.
  - `ZDCURLCollector.spec:56` lists hiddenimport `'webview'`, which is absent from `requirements.txt`.

### 13. Race Conditions & Unprotected Shared State
- **Evidence**:
  - `app/telegram_bot/dedup.py:93-112`: `mark_sent()` performs unsynchronized read-modify-write on `data/sent_posts.json` across `FastAPI` and `run_telegram_bot.py`.
  - `app/telegram_bot/ui_api.py:29-33`: When `len(active_runs) > 50`, `old_keys = list(active_runs.keys())[:10]` evicts keys by insertion order even if a run is still `"running"`.
  - `app/utils/session_manager.py:76`: `_last_profile_index` dict is mutated without a lock (safe in single-threaded asyncio, unsafe if ever called from threads).

### 14. Import-Time Side Effect in `app/tools/detect_channel.py`
- **Evidence**: `app/tools/detect_channel.py:116` calls `asyncio.run(poll_for_channel())` unconditionally at module top-level (no `if __name__ == "__main__":`). Importing the module immediately starts network polling and overwrites `.env`.

---

## Performance Issues & Dead / Outdated Code

### 15. Sequential Scraping & Hardcoded Sleeps Slow Batch Runs
- **Evidence**:
  - `ui_api.py:575` sleeps `10–18s` per URL + `15–30s` per brand (`605`) inside `background_upload_and_post`.
  - `scheduler.py:131` sleeps `60–120s` per profile (even after the last profile in the list!).
  - `playwright_base.py:340,382` adds `1.5–3.5s` startup sleep + `2.0–4.0s` exit sleep on **every** Playwright launch, plus launching and tearing down a brand-new Chromium process for every single URL instead of reusing a browser instance.

### 16. Unused / Dead / Duplicate Code
- `main.py` (root): Duplicate legacy FastAPI app superseded by `app/main.py`.
- `app/utils/retry.py`: `RateLimiter`, `AsyncRateLimiter`, `retry_sync`, `retry_async` — completely unused.
- `app/telegram_bot/dedup.py:68-90` (`was_sent_in_last_n_minutes`) & `DedupTracker.prune_old` (`pass`): Unused / no-op.
- `app/scrapers/playwright_base.py:106-184` (`simulate_mouse_movement`, `scroll_and_collect`): Unused by any scraper.
- `app/scrapers/youtube.py:78-84`: Unreachable fallback (`if "/shorts" not in channel_url` after `_normalize_youtube_url` guarantees `/shorts`).
- `app/telegram_bot/bot.py`: `build_telegram_message`, `send_telegram_message`, `send_platform_message`, `send_summary_to_channel` are unused in active entry points.
- `package.json`: Unused Node `@playwright/test` config with zero JS tests.
- Historical evidence in `logs/2026-06-25/25junemanual1.log:1-38`: Earlier bug where `clear_sent_posts_cache` was called before being imported in `ui_api.py` (`NameError`, subsequently fixed in current code by importing it at line 19).
