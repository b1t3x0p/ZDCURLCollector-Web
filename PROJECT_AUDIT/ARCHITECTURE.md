# Architecture Documentation — ZDCURLCollector

## 1. High-Level Architecture

ZDCURLCollector uses a **modular monolith** architecture written in Python (`app/`), combining three execution modes over a shared scraping, deduplication, and Telegram delivery core:

1. **Web UI + REST API Server (`run.py` -> `app/main.py`)**: Serves the single-page dashboard (`static/index.html`), static reports (`output/`), direct synchronous-style REST scraping (`POST /recent-posts`), background batch scraping (`POST /api/scrape-and-post`, `POST /api/upload-and-post`), status polling (`GET /api/status/{run_id}`), and Chrome Extension link ingestion (`POST /api/extension/submit`).
2. **Scheduled Telegram Bot (`run_telegram_bot.py`)**: Runs `APScheduler` (`AsyncIOScheduler`) periodically executing `app/telegram_bot/scheduler.py:run_scrape_cycle()` against `config/profiles.json`, alongside `python-telegram-bot` polling for `/start` commands.
3. **CLI Brand Batch Runner (`scrape_brands_one_by_one.py`)**: Reads `links.txt` directly, reuses `parse_txt_file` and `scrape_single_url` from `app/telegram_bot/ui_api.py`, and posts grouped brand summaries to Telegram.

*(Note: A legacy root `main.py` exists as an outdated standalone FastAPI app without static files or `ui_api`.)*

## 2. Complete Architecture Diagram

```mermaid
flowchart TB
    subgraph Clients["Clients & Triggers"]
        UI["Web UI (static/index.html)"]
        EXT["Chrome Extension (External)"]
        CLI["CLI Runner (scrape_brands_one_by_one.py)"]
        CRON["APScheduler Cron (run_telegram_bot.py)"]
        API_CLIENT["Direct API Caller"]
        NGROK["ngrok Tunnel (:8000)"]
    end

    subgraph FastAPI["FastAPI Application (app/main.py)"]
        MAIN_EP["/health, /recent-posts, /, /static, /output"]
        UI_API["ui_api.py (/api/scrape-and-post, /api/upload-and-post, /api/status, /api/extension/submit)"]
        RUN_STORE["In-Memory active_runs dict"]
    end

    subgraph Core["Routing & Platform Scrapers (app/scrapers/)"]
        DETECTOR["platform_detector.py"]
        ROUTER["router.py (scrape_profile)"]
        YT["youtube.py (yt-dlp via ThreadPool)"]
        IG["instagram.py (Playwright)"]
        FB["facebook.py (Apify Primary -> Playwright Fallback)"]
        LI["linkedin.py (Playwright)"]
        PIN["pinterest.py (Playwright)"]
        PW_BASE["playwright_base.py (Stealth, Asset Blocker, Retries)"]
    end

    subgraph Infra["Support Managers & Storage"]
        SESS["session_manager.py (sessions/*.json & profiles/)"]
        PROXY["proxy_manager.py (proxy/proxies_live1.txt)"]
        DATE["date_parser.py (YYYY-MM-DD & 4-day recency)"]
        DEDUP["dedup.py (data/sent_posts.json)"]
        OUT["output/*.txt & logs/YYYY-MM-DD/*.log"]
    end

    subgraph Telegram["Telegram Gateway (app/telegram_bot/bot.py)"]
        BOT["Message Formatter & Sender"]
        LOG_HDL["TelegramAlertHandler (Root Logger)"]
        TG_PROXY["Proxy Failover (proxy/working_tg_proxies.txt)"]
    end

    subgraph External["External Services"]
        EXT_YT["YouTube"]
        EXT_IG["Instagram"]
        EXT_FB["Facebook"]
        EXT_LI["LinkedIn"]
        EXT_PIN["Pinterest"]
        EXT_APIFY["Apify Cloud API"]
        EXT_TG["Telegram Bot API"]
    end

    NGROK --> MAIN_EP
    UI -->|"POST /api/* & Poll /api/status"| UI_API
    API_CLIENT -->|"POST /recent-posts"| MAIN_EP
    EXT -->|"POST /api/extension/submit"| UI_API

    UI_API --> RUN_STORE
    UI_API --> DETECTOR
    UI_API --> ROUTER
    MAIN_EP --> DETECTOR
    MAIN_EP --> ROUTER
    CLI --> UI_API
    CRON -->|"config/profiles.json"| DETECTOR
    CRON --> ROUTER

    ROUTER -->|"run_in_executor"| YT
    ROUTER --> IG
    ROUTER --> FB
    ROUTER --> LI
    ROUTER --> PIN

    IG --> PW_BASE
    FB -->|"HTTPX POST"| EXT_APIFY
    FB -->|"Fallback"| PW_BASE
    LI --> PW_BASE
    PIN --> PW_BASE

    PW_BASE --> SESS
    PW_BASE --> PROXY
    YT --> EXT_YT
    PW_BASE --> EXT_IG
    PW_BASE --> EXT_FB
    PW_BASE --> EXT_LI
    PW_BASE --> EXT_PIN

    UI_API --> DATE
    UI_API --> DEDUP
    UI_API --> OUT
    UI_API --> BOT
    CLI --> DATE
    CLI --> DEDUP
    CLI --> OUT
    CLI --> BOT
    CRON --> DEDUP
    CRON --> BOT

    LOG_HDL -->|"WARNING/ERROR/CRITICAL"| BOT
    BOT -->|"Direct first, then proxies"| TG_PROXY
    TG_PROXY --> EXT_TG
    BOT --> EXT_TG
```

## 3. Component Communication

- **Frontend <-> Backend**: `static/index.html` communicates with `app/telegram_bot/ui_api.py` via `fetch()` JSON/multipart `POST` calls (`/api/scrape-and-post`, `/api/upload-and-post`), then polls `GET /api/status/{run_id}` every 3 seconds until `status` becomes `"completed"` or `"failed"`. Completed reports are fetched as plain text from `/output/<filename>`.
- **API -> Background Workers**: Both UI endpoints immediately return `run_id` and register work via FastAPI `BackgroundTasks` (`background_scrape_and_post` and `background_upload_and_post`), updating the process-local `active_runs` dictionary.
- **Router -> Scrapers**: `app/scrapers/router.py:scrape_profile()` dispatches asynchronously to Playwright scrapers (`await scraper_fn(url, max_posts)`) and offloads synchronous `scrape_youtube` to `asyncio.get_event_loop().run_in_executor(None, ...)`.
- **Logging -> Telegram**: `setup_telegram_log_handler()` attaches `TelegramAlertHandler` to Python's root logger. Any `ERROR`/`CRITICAL` record—or `WARNING` record matching login/session/failure keywords—triggers `send_admin_message()`.

## 4. Backend Architecture

- **FastAPI App (`app/main.py`)**:
  - Uses `@asynccontextmanager lifespan` to ensure `./sessions` exists, log cookie availability for Instagram/Facebook/LinkedIn/Pinterest, and perform a startup Playwright Chromium headless launch check.
  - Registers `CORSMiddleware` (wildcard `*`), mounts `/static` and `/output`, includes `ui_api.router` under `/api`, and exposes `/`, `/health`, and `/recent-posts`.
- **Data Validation (`app/models/schemas.py`)**:
  - `ScrapeRequest` (`url: HttpUrl`, `max_posts: int` default 20, 1..50).
  - `PostItem` (`post_url`, `caption`, `thumbnail_url`, `posted_at`, `likes`, `platform`, `type`).
  - `ScrapeResponse` (`platform`, `profile_url`, `posts_found`, `posts`, `scrape_status`, `message`).
  - `ErrorResponse` (`error`, `detail`).

## 5. Frontend Architecture

- **Single-File Dashboard (`static/index.html`)**: 1,190 lines of self-contained HTML, CSS (dark glassmorphism theme using Google Fonts `Inter`), and vanilla JavaScript.
- **Two Tabs**:
  1. **Manual Input**: Brand name text input + multi-line URL textarea (`max-posts-manual` input is hidden via `style="display: none;"`, and JS hardcodes `const maxPosts = 1`).
  2. **File Upload**: Drag-and-drop / file picker for `.txt`, `.xlsx`, `.xls` (`max-posts-upload` is also hidden and hardcoded to `1`).
- **Progress & Reports**: Estimates remaining time at `32s` per remaining URL, renders per-platform/per-brand cards, and embeds a report preview box with Download (`/output/<filename>`) and Copy (`navigator.clipboard.writeText`) buttons.

## 6. Database and Storage Architecture

There is **no relational or NoSQL database**. All state is stored on the local filesystem:
- `data/sent_posts.json`: JSON deduplication history (`{"history": [{"url": "...", "sent_at": "..."}]}`), capped at the last 500 entries.
- `config/profiles.json`: JSON array of scheduled monitoring profiles.
- `links.txt`: Plain-text brand/URL batch input file used by `scrape_brands_one_by_one.py`.
- `sessions/<platform>_session.json`: Cookie JSON + `user_agent` per platform.
- `sessions/profiles/<platform>/<profile_name>/`: Full Chromium persistent user data directories.
- `output/*.txt`: Sequential daily run summaries (`<DDmonth><file|manual><seq>.txt`).
- `logs/YYYY-MM-DD/*.log`, `fastapi.log`, `telegram_bot.log`: Runtime log files.

## 7. External APIs and Integrations

| Service | Integration Mechanism | Auth / Config | Notes |
|---|---|---|---|
| **Apify** | `httpx.AsyncClient` POST to `https://api.apify.com/v2/acts/apify~facebook-posts-scraper/run-sync-get-dataset-items` | `APIFY_TOKEN` env var (with hardcoded fallback in `facebook.py`) | Primary scraper for Facebook (`timeout=180.0`) |
| **Telegram Bot API** | `python-telegram-bot` (`Bot`, `ApplicationBuilder`) over `HTTPXRequest` | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHANNEL_ID`, `TELEGRAM_ADMIN_USER_ID` | Posts channel updates, admin alerts, `/start` command |
| **YouTube** | `yt-dlp` library (`extract_flat=False`) | Public (no auth) | Appends `/shorts` to channel URLs |
| **Instagram / Facebook / LinkedIn / Pinterest** | Playwright Chromium (`async_playwright`) | Saved cookies / persistent Chromium profiles (`sessions/`) | Facebook is fallback-only; Pinterest works without auth |
| **ngrok** | External CLI binary (`./ngrok http 8000`) | Local ngrok config (outside repo) | Invoked by `run_project.sh` |

## 8. Proxy Implementation

1. **Scraper Proxy Manager (`app/utils/proxy_manager.py`)**:
   - Singleton `ProxyManager` parses `IP:Port` regex matches from `proxy/proxies_live1.txt` (302 unique entries -> 604 `http://` and `socks5://` URLs).
   - Prepends 3 hardcoded priority proxies (`http://84.47.150.125:1080`, `socks5://84.47.150.125:1080`, `http://4.221.164.109:443`), shuffles the rest, and rotates via `get_next_proxy()`. Falls back to `PROXY_SERVER` env var if file is empty/missing.
   - `app/scrapers/playwright_base.py` applies `PLATFORM_PROXY_STRATEGY`:
     - `never`: `facebook`, `linkedin`, `youtube` (always direct).
     - `proxy_first`: `instagram`, `pinterest` (attempts `1..N-1` use rotating proxy + optional `PLAYWRIGHT_PROXY_USERNAME`/`PROXY_USERNAME`, final attempt falls back to direct).
2. **Telegram Proxy Failover (`app/telegram_bot/bot.py:_send_message_with_fallback`)**:
   - Always tries **direct** first (`connect_timeout=4.0`, `read_timeout=15.0`).
   - On failure/timeout, loads proxies from `proxy/working_tg_proxies.txt` merged with 7 hardcoded proxy URLs and tries each sequentially (`connect_timeout=6.0`, `read_timeout=15.0`).
   - **Limitation**: `run_telegram_bot.py` command polling (`ApplicationBuilder`) and `detect_channel_id()` do **not** use proxy failover.

## 9. Automation and Background Workers

- **FastAPI `BackgroundTasks`** (`ui_api.py`): Runs `background_scrape_and_post` and `background_upload_and_post` sequentially inside the FastAPI event loop (each URL scraped one-by-one with randomized sleep delays: 4–8s between manual URLs, 10–18s between upload URLs, 15–30s between brands).
- **APScheduler (`AsyncIOScheduler`)** (`run_telegram_bot.py` + `scheduler.py`): Runs `run_scrape_cycle()` immediately at startup and then every `SCRAPE_INTERVAL_MINUTES` (default 30) with `max_instances=1` and 60–120s randomized delays between profiles.
- **Process Supervision (`run_project.sh`)**: Launches `run.py` and `run_telegram_bot.py` as background shell jobs and `ngrok` in the foreground, trapping `SIGINT`/`SIGTERM` to kill child jobs.
