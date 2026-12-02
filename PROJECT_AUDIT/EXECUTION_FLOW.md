# Execution Flow — ZDCURLCollector

## 1. Entry Points Overview

| Entry Point | How Launched | Target Subsystem |
|---|---|---|
| `run.py` | `python run.py` or `run_project.sh` | Starts Uvicorn serving `app.main:app` on `0.0.0.0:8000` |
| `run_telegram_bot.py` | `python run_telegram_bot.py [--once \| --detect-channel]` or `run_project.sh` | Starts APScheduler + Telegram bot command polling (or one-shot run) |
| `scrape_brands_one_by_one.py` | `python scrape_brands_one_by_one.py` | CLI batch scrape of `links.txt` with Telegram posting & report output |
| `main.py` | *Unreferenced legacy entry point* | Minimal FastAPI app (`/health`, `/recent-posts` only) — NOT started by `run.py` |

---

## 2. Startup & Initialization Flows

### A. Web Server (`run.py` -> `app/main.py`)
1. `run.py` calls `load_dotenv()` to populate environment variables from `.env`, reads `RELOAD` (default `"false"`), and starts `uvicorn.run("app.main:app", host="0.0.0.0", port=8000, ...)`.
2. Importing `app.main`:
   - Calls `load_dotenv()` and `logging.basicConfig(level=logging.INFO, ...)`.
   - Calls `setup_telegram_log_handler()` (`app/telegram_bot/bot.py`), attaching `TelegramAlertHandler` to the root logger if `TELEGRAM_ADMIN_USER_ID` is non-empty.
   - Instantiates `FastAPI(..., lifespan=lifespan)`, adds `CORSMiddleware`, includes `app.telegram_bot.ui_api.router` (`/api/*`), creates `output/` if missing, mounts `/static` and `/output`, and binds `GET /`, `GET /health`, `POST /recent-posts`.
3. `lifespan` startup executes:
   - Ensures `SESSIONS_DIR` (default `./sessions`) exists.
   - Calls `session_exists(platform)` for `instagram`, `facebook`, `linkedin`, `pinterest` (checks `<platform>_session.json`, logging warnings if missing; does not check persistent `profiles/` directories).
   - Launches headless Playwright Chromium briefly and closes it to verify browser availability.
4. Shutdown logs `"🛑 Social Scraper API shutting down..."` when `lifespan` exits.

### B. Scheduled Telegram Bot (`run_telegram_bot.py`)
1. Calls `load_dotenv()`, configures `logging.basicConfig`, and registers `setup_telegram_log_handler()`.
2. `main()` parses `--once` and `--detect-channel`:
   - `--detect-channel`: calls `detect_channel_id()` in `bot.py` (`bot.get_me()` + sends instructions to `TELEGRAM_ADMIN_USER_ID`), prints instructions, exits.
   - `--once`: calls `app/telegram_bot/scheduler.py:run_scrape_cycle()` once and exits.
   - Default (`run_scheduled()`):
     1. Validates `TELEGRAM_CHANNEL_ID` (exits with code `1` if missing).
     2. Builds `python-telegram-bot` `Application` with `TELEGRAM_BOT_TOKEN`, registers `/start` `CommandHandler`, calls `initialize()`, `start()`, and `updater.start_polling(allowed_updates=["message"])`. *(Note: does NOT use proxy fallback.)*
     3. Creates `AsyncIOScheduler` and registers `run_scrape_cycle` every `SCRAPE_INTERVAL_MINUTES` (default `30`, `max_instances=1`).
     4. Calls `send_admin_message(...)` notifying startup, runs `await run_scrape_cycle()` immediately, then calls `scheduler.start()`.
     5. Registers `SIGINT`/`SIGTERM` handlers setting `stop_event`. On signal, stops scheduler (`wait=False`), stops `updater`, `application`, and shuts down.

---

## 3. Data Collection, Processing, and Storage Flow

### Flow 1: Web UI Manual / Upload Scrape (`static/index.html` -> `ui_api.py`)
```text
Browser (static/index.html)
  │
  ├─► POST /api/scrape-and-post (ManualScrapeRequest)
  │     └─ add_active_run(run_id, len(urls))
  │     └─ BackgroundTasks -> background_scrape_and_post()
  │          ├─ Forces max_posts = 1
  │          ├─ setup_run_logging("manual") -> logs/YYYY-MM-DD/<DDmonth>manual<N>.log
  │          ├─ clear_sent_posts_cache()  [deletes data/sent_posts.json!]
  │          └─ For each URL:
  │               ├─ scrape_single_url(url, 1) -> retries up to 5x (except ValueError)
  │               │    └─ detect_platform(url) -> scrape_profile(url, platform, 1)
  │               ├─ is_recent_post(p.posted_at)  [4-day filter]
  │               ├─ Records ALL recent posts to all_scraped_by_platform
  │               ├─ is_new(p.post_url) against data/sent_posts.json
  │               ├─ Updates active_runs[run_id]["progress"] & ["results"]
  │               └─ Sleeps 4–8 seconds
  │          ├─ send_brand_message(...) -> Telegram channel (direct -> proxy fallback)
  │          ├─ If Telegram send succeeds: mark_sent(post_url) in data/sent_posts.json
  │          ├─ save_shared_posts_to_output(..., is_manual=True) -> output/<DDmonth>manual<N>.txt
  │          ├─ active_runs[run_id]["status"] = "completed", ["output_file"] = out_filename
  │          └─ finally: teardown_run_logging(handler)
  │
  └─► POST /api/upload-and-post (UploadFile .txt/.xlsx)
        └─ parse_txt_file() or parse_xlsx_file() -> {brand: [urls]}
        └─ add_active_run(run_id, total_urls)
        └─ BackgroundTasks -> background_upload_and_post()
             ├─ Forces max_posts = 1
             ├─ NOTE: Does NOT call setup_run_logging(), clear_sent_posts_cache(), or try/finally!
             ├─ Loops brands -> loops URLs (10–18s sleep between URLs, 15–30s between brands)
             ├─ Sends grouped brand message & calls mark_sent()
             └─ Writes output/<DDmonth>file<N>.txt & sets status="completed"

Browser polls GET /api/status/{run_id} every 3s -> renders cards -> fetches GET /output/<output_file>.
```

### Flow 2: Direct API (`POST /recent-posts` in `app/main.py`)
1. FastAPI validates `ScrapeRequest` (`url: HttpUrl`, `max_posts: 1..50`).
2. `detect_platform(url)` identifies platform; returns HTTP `400` if `None`.
3. Calls `await scrape_profile(url, platform, max_posts)` directly within the request handler (no background task, no recency filter, no dedup, no Telegram send, no file output).
4. Maps `ValueError` -> HTTP `400`, `RuntimeError` / `Exception` -> HTTP `500`, otherwise returns `ScrapeResponse`.

### Flow 3: Scheduled Bot Cycle (`app/telegram_bot/scheduler.py:run_scrape_cycle`)
1. Calls `clear_sent_posts_cache()` (deletes `data/sent_posts.json`).
2. Loads `config/profiles.json`.
3. For each profile: calls `scrape_profile(url, platform, max_posts)`, checks `tracker.is_new(post.post_url)` (no `is_recent_post` filter!), calls `send_post_to_channel(post)` (sends each post individually rather than grouped by brand), calls `tracker.mark_sent(post.post_url)`, sleeps `1.5s` between posts and `60–120s` between profiles.
4. If `total_new > 0`, sends summary to admin via `send_admin_message()`.

### Flow 4: Scraper Execution (`app/scrapers/router.py` -> Platform Scrapers)
1. **YouTube**: `router.py` runs `scrape_youtube(url, max_posts)` in default `ThreadPoolExecutor`. `_normalize_youtube_url` rewrites URL to `/shorts`. `yt_dlp.YoutubeDL` extracts metadata (`extract_flat: False`), maps `upload_date` `YYYYMMDD` -> `YYYY-MM-DDT00:00:00`, returns `ScrapeResponse`.
2. **Facebook**: `scrape_facebook` first sends `POST` to Apify (`apify~facebook-posts-scraper`) with `timeout=180.0`. If Apify raises any exception (non-200/201, timeout, network error), logs warning and falls back to `run_playwright_scrape("facebook", _scrape_fb_page)`.
3. **Instagram / LinkedIn / Pinterest / Facebook-Fallback**: All invoke `run_playwright_scrape(platform, scrape_fn)` in `app/scrapers/playwright_base.py`:
   - Determines `actual_retries = max(3, len(list_profiles(platform)))`.
   - On each attempt: chooses UA (saved session UA or rotated), decides proxy via `_should_use_proxy`, launches either `launch_persistent_context` (round-robin profile via `get_next_profile`) or `chromium.launch` + `create_stealth_context` (loads `<platform>_session.json` cookies).
   - Registers `page.route("**/*", block_heavy_assets)` to block App Store/deep links, fonts, media, images (except Pinterest), and stylesheets (except Pinterest and Facebook).
   - Executes `scrape_fn(page)`, captures debug screenshot on error if `DEBUG_SCREENSHOTS=true`, closes page/context/browser in `finally`, and sleeps backoff before retrying (`ValueError` aborts immediately unless `len(list_profiles(platform)) > 1`).

## 4. Error Handling & Shutdown

- **Per-URL retries**: In UI/CLI flows (`ui_api.py:scrape_single_url`), each URL is retried up to `5` times, and inside Playwright (`playwright_base.py`), each attempt already retries `max(3, num_profiles)` times — meaning up to `5 * 6 = 30` Playwright launches for a single failing Instagram URL!
- **Exception -> Telegram Alerts**: `TelegramAlertHandler` intercepts `WARNING` (matching keyword list) and all `ERROR`/`CRITICAL` logs across all modules and dispatches them asynchronously to `TELEGRAM_ADMIN_USER_ID`.
- **Shutdown**:
  - `app/main.py`: Uvicorn handles `SIGINT`/`SIGTERM`, runs `lifespan` cleanup; in-flight `BackgroundTasks` may be interrupted.
  - `run_telegram_bot.py`: `SIGINT`/`SIGTERM` sets `stop_event`, calls `scheduler.shutdown(wait=False)`, stops Telegram updater & application cleanly.
  - `run_project.sh`: Traps `SIGINT`/`SIGTERM` and runs `jobs -p | xargs -r kill`.
