# File-by-File Analysis — ZDCURLCollector

## 1. Root & Entry Points

### `run.py` (23 lines)
- **Purpose**: Primary entry point launching FastAPI (`app.main:app`) via `uvicorn.run` on `0.0.0.0:8000`.
- **Dependencies**: `uvicorn`, `dotenv`.
- **Connections**: Loads `.env`, imports/runs `app.main:app`. Referenced by `run_project.sh`, `Dockerfile`, `ZDCURLCollector.spec`, `scratch/start_servers.sh`.
- **Issues**: Does not handle `--install-browsers` CLI flag expected by `installer.iss`.

### `main.py` (106 lines)
- **Purpose**: Older/minimal FastAPI app exposing only `GET /health` and `POST /recent-posts`.
- **Dependencies**: `fastapi`, `app.models.schemas`, `app.scrapers.router`, `app.utils.platform_detector`, `app.telegram_bot.bot`.
- **Status**: **Outdated / Disconnected**. Not referenced by `run.py`, `run_project.sh`, `Dockerfile`, or `ZDCURLCollector.spec`. Missing static UI, `/output`, `ui_api` router, and Playwright/session startup checks.

### `run_telegram_bot.py` (182 lines)
- **Purpose**: Standalone Telegram bot & APScheduler runner (`--once`, `--detect-channel`, or scheduled loop).
- **Key Functions**: `run_once()`, `run_detect_channel()`, `run_scheduled()`, `start_command()`, `main()`.
- **Dependencies**: `apscheduler`, `python-telegram-bot`, `dotenv`, `app.telegram_bot.bot`, `app.telegram_bot.scheduler`.
- **Issues**: `ApplicationBuilder().token(token).build()` uses direct connection without proxy fallback (fails if Telegram is blocked directly).

### `scrape_brands_one_by_one.py` (215 lines)
- **Purpose**: CLI runner reading `links.txt`, scraping brand URLs sequentially (`max_posts=1`), filtering 4-day recency, posting grouped brand messages to Telegram, and writing `output/<DDmonth>file<N>.txt`.
- **Key Functions**: `run_one_by_one()`.
- **Connections**: Imports `parse_txt_file`, `scrape_single_url`, `setup_run_logging`, `teardown_run_logging`, `save_shared_posts_to_output` from `app.telegram_bot.ui_api`, plus `bot.py`, `dedup.py`, `platform_detector.py`, `date_parser.py`.
- **Issues**: Sets `scrape_resp.message = "no_recent_posts"` / `"all_duplicates"` expecting `bot.py:format_brand_message` to render warning lines, which `format_brand_message` actually ignores and skips. Also calls `clear_sent_posts_cache()`, wiping `data/sent_posts.json` on each run.

### `diagnose.py` (265 lines)
- **Purpose**: 4-phase CLI diagnostic script testing `detect_platform`, cookie JSON files, `data/sent_posts.json`, and live scraping for YouTube, Facebook, and LinkedIn.
- **Key Functions**: `test_platform_detection()`, `test_session_cookies()`, `test_dedup()`, `test_youtube()`, `test_facebook()`, `test_linkedin()`, `main()`.
- **Issues**: Only checks legacy `<platform>_session.json` files (not persistent `sessions/profiles/`), and line 150 message (`if sent <30 min ago`) reflects an older dedup design.

### `audit_profiles.py` (87 lines)
- **Purpose**: Audits persistent Chromium profiles for `instagram` and `facebook` by launching headless contexts and checking for `sessionid` / `c_user`+`xs` cookies.
- **Issues**: Line 8 hardcodes `sys.path.append(str(Path(__file__).resolve().parents[4] / "Desktop" / "ZDCURLCOLEECTORFINAL"))`, which fails if the directory is relocated. Prints cookie value prefixes (`c["value"][:10]`).

### `hook-playwright.py` (5 lines)
- **Purpose**: PyInstaller hook collecting Playwright data files and submodules for Windows packaging.

---

## 2. Core Application (`app/`)

### `app/__init__.py` (6 lines)
- Defines `__version__ = "1.0.0"`.

### `app/main.py` (200 lines)
- **Purpose**: Main FastAPI server configuration, lifespan diagnostics, static mounts (`/static`, `/output`), UI route (`/`), `/health`, and `/recent-posts`.
- **Key Functions**: `lifespan()`, `serve_ui()`, `health_check()`, `recent_posts()`, `global_exception_handler()`.
- **Issues**:
  - Wildcard CORS (`allow_origins=["*"]` with `allow_credentials=True`).
  - No authentication on any route or static `/output` reports.
  - `lifespan` only checks legacy `<platform>_session.json` via `session_exists()`, ignoring `sessions/profiles/`.

### `app/models/schemas.py` (61 lines) & `app/models/__init__.py` (3 lines)
- **Classes**: `ScrapeRequest`, `PostItem`, `ScrapeResponse`, `ErrorResponse`.
- **Issues**: Unused `field_validator` import in `schemas.py:6`.

---

## 3. Scrapers (`app/scrapers/`)

### `app/scrapers/__init__.py` (3 lines) & `app/scrapers/router.py` (63 lines)
- **Purpose**: Routes `platform` to sync (`youtube`) via `loop.run_in_executor` or async (`instagram`, `facebook`, `linkedin`, `pinterest`) scrapers.
- **Key Function**: `scrape_profile(url, platform, max_posts=20)`.
- **Issues**: Docstring mentions "Sync scrapers (Instagram, YouTube)" — outdated since Instagram is async.

### `app/scrapers/playwright_base.py` (433 lines)
- **Purpose**: Shared Playwright execution engine handling persistent vs. cookie-based contexts, stealth JS (`navigator.webdriver`), mouse/scroll simulation, asset blocking (`block_heavy_assets`), proxy strategy, debug screenshots, and retry loop.
- **Key Functions**: `create_stealth_context()`, `simulate_mouse_movement()`, `scroll_and_collect()`, `save_debug_screenshot()`, `_should_use_proxy()`, `run_playwright_scrape()`.
- **Issues**:
  - `simulate_mouse_movement()` and `scroll_and_collect()` are defined here but unused by platform scrapers (each scraper implements its own scroll loop).
  - `run_playwright_scrape` runs `max(3, num_profiles)` retries; combined with `ui_api.py:scrape_single_url` (5 retries), a failing profile can launch Chromium up to 30 times.
  - `add_init_script` masks `navigator.webdriver`, `plugins`, `languages`, `window.chrome` — trivial anti-bot signals, no TLS/canvas/WebGL stealth.

### `app/scrapers/youtube.py` (162 lines)
- **Purpose**: Scrapes YouTube channel Shorts using `yt-dlp`.
- **Key Functions**: `_normalize_youtube_url(url)`, `scrape_youtube(url, max_posts=20)`.
- **Issues**: Hardcodes `/shorts` normalization — cannot scrape regular `/videos` if a channel only posts long-form videos. Fallback at lines 78–84 (`if "/shorts" not in channel_url`) is unreachable because `_normalize_youtube_url` always appends `/shorts`.

### `app/scrapers/instagram.py` (198 lines)
- **Purpose**: Async Playwright scraper for Instagram profiles.
- **Key Functions**: `shortcode_to_id()`, `shortcode_to_timestamp()`, `_scrape_instagram_page()`, `scrape_instagram()`.
- **Connections**: Uses `run_playwright_scrape("instagram", ...)`.
- **Issues**: Scrapes grid `<img alt>` for captions and `a[href*="/p/"], a[href*="/reel/"], a[href*="/reels/"]`; relies on `shortcode_to_timestamp()` (works for standard shortcodes, fails on custom/non-standard IDs). Unused `error_msg` branch (`if not posts: raise` always executes before `error_msg` is reached).

### `app/scrapers/facebook.py` (254 lines)
- **Purpose**: Scrapes Facebook pages/profiles via Apify cloud actor (`apify~facebook-posts-scraper`) primary, falling back to Playwright desktop `_scrape_fb_page()`.
- **Key Functions**: `_scrape_fb_page()`, `scrape_facebook()`.
- **Issues**:
  - **CRITICAL**: Hardcoded fallback `APIFY_TOKEN` literal on line 183 (`os.getenv("APIFY_TOKEN", "").strip() or "..."`).
  - Token passed in URL query string `?token=...`.
  - `_scrape_fb_page` line 122 strips query parameters (`abs_url.split("?")[0]`), breaking `permalink.php?story_fbid=...&id=...` and `photo/?fbid=...` URLs.
  - `sessions/profiles/facebook/` is currently empty (profiles moved to `FBBBACKUPP PRIOFILESS/`) and `sessions/facebook_session.json` is absent, breaking local fallback auth.

### `app/scrapers/linkedin.py` (415 lines)
- **Purpose**: Async Playwright scraper for LinkedIn personal (`/in/`), company (`/company/`), and school (`/school/`) pages.
- **Key Functions**: `_get_linkedin_posts_url()`, `_urn_to_url()`, `_extract_linkedin_sequence_id()`, `_extract_linkedin_post_urls()`, `_scrape_linkedin_page()`, `scrape_linkedin()`.
- **Issues**: `caption` and `thumbnail_url` are always `None`. `page.add_init_script` is called after `page` creation (applies on next navigation, works because `page.goto` follows, though fragile). Relies on fragile DOM selectors/dropdown clicks for descriptive URLs.

### `app/scrapers/pinterest.py` (390 lines)
- **Purpose**: Async Playwright scraper for Pinterest profiles/boards using 4 fallback strategies (`/_created/`, base profile + click Created tab, first board, HTML regex).
- **Key Functions**: `normalize_pinterest_url()`, `_build_created_url()`, `_extract_username_from_url()`, `_scrape_pinterest_page()`, `_dismiss_login_modal()`, `_extract_pins_from_page()`, `_pins_to_posts()`, `scrape_pinterest()`.
- **Issues**:
  - Unused `extract_username` import (line 18).
  - Strategy C (line 120) injects `board_username` directly into JS template string `const username = "{board_username}".toLowerCase();` without escaping.
  - Hardcodes `https://in.pinterest.com/pin/{pin_id}/` when normalizing pin URLs (lines 163, 330).
  - `posted_at` is always `None` (passes `is_recent_post(None)` -> `True`).

---

## 4. Telegram Bot & UI API (`app/telegram_bot/`)

### `app/telegram_bot/bot.py` (514 lines)
- **Purpose**: Telegram Bot formatting, sending with direct-then-proxy fallback, and `TelegramAlertHandler` logging bridge.
- **Key Classes/Functions**: `TelegramAlertHandler`, `get_bot()`, `get_channel_id()`, `format_brand_message()`, `_send_message_with_fallback()`, `build_telegram_message()`, `send_telegram_message()`, `format_single_platform_message()`, `format_post_message()`, `send_brand_message()`, `send_platform_message()`, `send_post_to_channel()`, `send_summary_to_channel()`, `send_admin_message()`, `detect_channel_id()`, `_split_message()`, `setup_telegram_log_handler()`.
- **Issues**:
  - Unused imports: `urlparse, urlunparse` (line 48).
  - Unused helpers: `build_telegram_message`, `send_telegram_message`, `send_platform_message`, `send_summary_to_channel` (in current flow).
  - Hardcoded proxy IP list in `_send_message_with_fallback` (lines 169–177).
  - `TelegramAlertHandler.emit()` resets `_local.is_sending = False` synchronously in `finally:` after `loop.create_task(send_admin_message(msg))`, leaving async execution unprotected from recursive logging loops.
  - `_send_message_with_fallback` instantiates a new `Bot` + `HTTPXRequest` per call and per proxy without connection pooling or alert rate-limiting.

### `app/telegram_bot/dedup.py` (165 lines)
- **Purpose**: Manages `data/sent_posts.json` history for URL deduplication across runs.
- **Key Class/Functions**: `DedupTracker`, `normalize_url()`, `was_sent_in_last_n_minutes()`, `mark_sent()`, `is_new()`, `clear_sent_posts_cache()`.
- **Issues**:
  - `was_sent_in_last_n_minutes()` is unused dead code.
  - `DedupTracker.prune_old()` is a no-op (`pass`).
  - No file locking (`fcntl`/async lock) for concurrent read-modify-write.
  - `clear_sent_posts_cache()` deletes `data/sent_posts.json` and is called before every scheduled/manual/CLI run, defeating cross-run deduplication.

### `app/telegram_bot/scheduler.py` (145 lines)
- **Purpose**: Loads `config/profiles.json` and executes scheduled scrape-and-post cycles.
- **Key Functions**: `load_profiles()`, `scrape_and_post_single()`, `run_scrape_cycle()`.
- **Issues**: Unused import `send_summary_to_channel` (line 14). Calls `clear_sent_posts_cache()` on every cycle (line 92), causing previously posted items to be re-sent every interval! Does not apply `is_recent_post` filter.

### `app/telegram_bot/ui_api.py` (709 lines)
- **Purpose**: FastAPI `/api` router supporting manual scrapes, TXT/XLSX file uploads, run status polling, Chrome extension link ingestion, sequential report writing, and per-run file logging.
- **Key Classes/Functions**: `ManualScrapeRequest`, `ExtensionSubmitRequest`, `add_active_run()`, `get_run_status()`, `scrape_single_url()`, `parse_txt_file()`, `parse_xlsx_file()`, `_get_next_output_filename()`, `setup_run_logging()`, `teardown_run_logging()`, `save_shared_posts_to_output()`, `background_scrape_and_post()`, `scrape_and_post()`, `background_upload_and_post()`, `upload_and_post()`, `extension_submit()`.
- **Issues**:
  - Hardcodes `max_posts = 1` inside both background tasks, ignoring request/form `max_posts`.
  - `background_upload_and_post` lacks `try/except/finally` (stuck `"running"` on error), `setup_run_logging("file")`, and `clear_sent_posts_cache()`.
  - `active_runs` is process-local memory (broken under `Dockerfile --workers 2`) and evicts `[:10]` keys blindly when `len > 50`.
  - Reads entire uploaded file into memory without size limit.
  - Unused import `parse_relative_date` (line 17).
  - `scrape_single_url` retries 5 times on top of `playwright_base.py` retries.

---

## 5. Tools (`app/tools/`)

### `app/tools/login_helper.py` (199 lines)
- **Purpose**: Launches visible (`headless=False`) Chromium persistent context (`sessions/profiles/<platform>/<profile_name>`) for manual login and polls for required auth cookies (`sessionid`, `c_user`/`xs`, `li_at`, `_pinterest_sess`).
- **Issues**: Unused import `save_cookies` (line 21). `check_sessions.py` and `app/main.py` warn to run `login_helper` when `<platform>_session.json` is missing, but `login_helper.py` creates persistent `profiles/` directories rather than `<platform>_session.json`!

### `app/tools/check_sessions.py` (154 lines)
- **Purpose**: Audits `<platform>_session.json` cookie expiration/presence and lists `sessions/profiles/<platform>/` directories.
- **Issues**: Unused imports `sys`, `Path`. Prints cookie value previews (`[:15]`). Does not inspect cookies inside persistent profile SQLite DBs (unlike `audit_profiles.py`).

### `app/tools/import_cookies.py` (150 lines)
- **Purpose**: CLI utility parsing JSON cookie exports (e.g., EditThisCookie) or raw `Cookie:` header strings and saving them via `session_manager.save_session()` to `sessions/<platform>_session.json`.
- **Issues**: Unused import `os`. Note that if persistent profiles exist under `sessions/profiles/<platform>/`, `playwright_base.py` ignores `<platform>_session.json`!

### `app/tools/detect_channel.py` (116 lines)
- **Purpose**: Polls Telegram `get_updates` for 2 minutes to detect channel/supergroup ID and writes `TELEGRAM_CHANNEL_ID=...` directly to `.env`.
- **Issues**: Executes `asyncio.run(poll_for_channel())` at module top-level (line 116) with no `if __name__ == "__main__":` guard — importing it immediately executes network polling.

---

## 6. Utilities (`app/utils/`)

### `app/utils/__init__.py` (14 lines)
- Exports `detect_platform`, `extract_username`, `retry_sync`, `retry_async`, `RateLimiter`, `save_cookies`, `load_cookies`, `session_exists`.

### `app/utils/date_parser.py` (142 lines)
- **Purpose**: Converts relative/partial date strings (`2h`, `Yesterday`, `June 14`) into `YYYY-MM-DD`, and `is_recent_post()` checks if date is `<= 4` days old (or returns `True` when empty/unparseable).
- **Issues**: `is_recent_post` returns `True` for future dates (`delta.days <= 4` without `>= 0` lower bound) and returns `True` on parse errors or missing dates. `parse_relative_date` returns `""` on failure (contradicting docstring line 21: *"returns the trimmed original string"*).

### `app/utils/platform_detector.py` (72 lines)
- **Purpose**: `detect_platform(url)` and `extract_username(url, platform)`.
- **Issues**: Regexes lack host anchoring (`^https?://`), allowing URLs like `https://evil.com/instagram.com/` to match `"instagram"` (SSRF vector).

### `app/utils/proxy_manager.py` (87 lines)
- **Purpose**: Singleton `ProxyManager` loading 302 IPs from `proxy/proxies_live1.txt`, generating 604 `http://` & `socks5://` entries + 3 hardcoded priority proxies, rotating round-robin.
- **Issues**: Never health-checks or removes dead proxies; blindly duplicates every IP:Port into both `http://` and `socks5://`.

### `app/utils/retry.py` (155 lines)
- **Purpose**: `RateLimiter`, `AsyncRateLimiter`, `retry_sync`, `retry_async`.
- **Status**: **Unused dead code** (not called by any scraper or module, only re-exported by `app/utils/__init__.py`).

### `app/utils/session_manager.py` (119 lines)
- **Purpose**: Saves/loads `<platform>_session.json` and manages round-robin persistent browser profile paths (`sessions/profiles/<platform>/<name>`).
- **Issues**: `_last_profile_index` is in-memory non-thread-safe global state.

---

## 7. Frontend, Config, Build & Auxiliary Scripts

- **`static/index.html`** (1,190 lines): Single-page dashboard. Contains XSS risk via unescaped `innerHTML` rendering of results/brand/filename, hidden `max_posts` fields hardcoded to `1`, and a static `"Telegram Connected"` badge.
- **`run_project.sh`** (126 lines): Linux all-in-one setup + process launcher (`run.py`, `run_telegram_bot.py`, `ngrok http 8000`). Uses `fuser -k 8000/tcp` and `pkill -f`.
- **`check_sessions.sh`** (6 lines) & **`login_helper.sh`** (13 lines): Convenience wrappers around `./venv/bin/python`.
- **`Dockerfile`** (71 lines): Python 3.12-slim container. Contains `COPY .env* ./` (secret leak into image) and `--workers 2` (breaks in-memory `active_runs` polling).
- **`build.bat`** (72 lines), **`ZDCURLCollector.spec`** (91 lines), **`installer.iss`** (34 lines): Windows packaging toolchain. Out of sync (`.env.example` and `setup.bat` do not exist; `ZDCURLCollector.spec` includes `webview`; `installer.iss` passes `--install-browsers` to `run.py` binary which ignores flags).
- **`package.json`** (15 lines): Unused Node manifest (`@playwright/test`, `@types/node`) with no JS test files.
- **`sessions/*.py` & `scratch/*.py` / `scratch/*.sh`**: 22 ad-hoc debugging/testing scripts. Several contain hardcoded paths (`/home/bittu/...`, `/home/b1t3x0p/ZeroDayCops/...`) and hardcoded secrets (`sessions/find_fast_tg_proxy.py`, `scratch/test_apify.py`, `scratch/test_apify_fb.py`).
- **Duplicate / Archived State**:
  - `sessions/profiles/FBBBACKUPP PRIOFILESS/` contains `acc_1..acc_7`, `default`, and `facebook_session.json`, while `sessions/profiles/facebook/` is empty.
  - `.123env` is an older backup `.env` file.
  - `output/links.txt` and `output/links1.txt` are old output artifacts alongside dated `<DDmonth><type><N>.txt` files.
