# Folder Structure — ZDCURLCollector

Tree generated excluding `.git`, `.venv`, `venv`, `node_modules`, `__pycache__`, and deep Chromium internal cache files inside `sessions/profiles/*/*/`.

```text
ZDCURLCOLEECTORFINAL/
├── .123env                         # Alternate/backup environment config (6 keys, no Apify tokens)
├── .env                            # Active environment config (10 keys: Telegram, Apify, sessions, interval)
├── Dockerfile                      # Python 3.12-slim container image with Playwright Chromium + 2 Uvicorn workers
├── PROJECT.md                      # Existing architectural/clone documentation (partially outdated vs. current code)
├── README.md                       # Quick start guide referencing run_project.sh, check_sessions.sh, login_helper.sh
├── ZDCURLCollector.spec            # PyInstaller Windows build specification (entry: run.py)
├── audit_profiles.py               # Standalone script auditing persistent IG & FB profiles for auth cookies
├── build.bat                       # Windows batch script wrapping PyInstaller + runtime directory setup
├── check_sessions.sh               # Shell wrapper -> ./venv/bin/python -m app.tools.check_sessions
├── diagnose.py                     # Multi-phase CLI diagnostic suite (platform detection, cookies, dedup, live scrapers)
├── fastapi.log                     # Runtime log output from FastAPI server (110 KB)
├── hook-playwright.py              # PyInstaller hook collecting Playwright data files and submodules
├── installer.iss                   # Inno Setup Windows installer script for dist/ZDCURLCollector
├── links.txt                       # Input brand/URL list (5 brands, 24 URLs) used by scrape_brands_one_by_one.py
├── login_helper.sh                 # Shell wrapper -> ./venv/bin/python -m app.tools.login_helper
├── main.py                         # Legacy/stale root FastAPI app (superseded by app/main.py)
├── ngrok                           # Local ngrok Linux binary (31 MB)
├── package.json                    # Minimal Node manifest with @playwright/test & @types/node devDependencies
├── requirements.txt                # Python dependencies manifest
├── run.py                          # Primary FastAPI/Uvicorn entry point (port 8000)
├── run_project.sh                  # All-in-one Linux runner (venv check, pip install, FastAPI + Bot + ngrok)
├── run_telegram_bot.py             # Standalone Telegram Bot + APScheduler entry point
├── scrape_brands_one_by_one.py     # CLI batch scraper reading links.txt and posting grouped brand messages
├── telegram_bot.log                # Runtime log output from Telegram bot runner (26 KB)
│
├── app/                            # Main Python application package
│   ├── __init__.py                 # Package metadata (__version__ = "1.0.0")
│   ├── main.py                     # FastAPI app factory, lifespan checks, static/output mounts, /health, /recent-posts
│   ├── models/
│   │   ├── __init__.py             # Exports ScrapeRequest, ScrapeResponse, PostItem, ErrorResponse
│   │   └── schemas.py              # Pydantic v2 request/response models
│   ├── scrapers/
│   │   ├── __init__.py             # Exports scrape_profile
│   │   ├── facebook.py             # Facebook scraper (Apify primary + Playwright desktop fallback)
│   │   ├── instagram.py            # Instagram Playwright scraper + shortcode timestamp decoder
│   │   ├── linkedin.py             # LinkedIn Playwright scraper (3 strategies + clipboard spy)
│   │   ├── pinterest.py            # Pinterest Playwright scraper (/_created/, profile, board, HTML fallbacks)
│   │   ├── playwright_base.py      # Shared Playwright lifecycle, stealth, mouse/scroll, proxy strategy, retries
│   │   ├── router.py               # Platform-to-scraper dispatcher (sync ThreadPool vs async)
│   │   └── youtube.py              # Synchronous YouTube Shorts scraper via yt-dlp
│   ├── telegram_bot/
│   │   ├── __init__.py             # Package docstring
│   │   ├── bot.py                  # Telegram Bot client, message formatters, proxy fallback, TelegramAlertHandler
│   │   ├── dedup.py                # File-backed URL deduplication (data/sent_posts.json)
│   │   ├── scheduler.py            # APScheduler job logic reading config/profiles.json
│   │   └── ui_api.py               # FastAPI /api router, TXT/XLSX parsers, background runners, report writer
│   ├── tools/
│   │   ├── __init__.py             # Marker
│   │   ├── check_sessions.py       # Audits session JSON files and persistent profiles
│   │   ├── detect_channel.py       # Interactive CLI polling updates to auto-write TELEGRAM_CHANNEL_ID to .env
│   │   ├── import_cookies.py       # Imports JSON or raw HTTP Cookie strings into sessions/<platform>_session.json
│   │   └── login_helper.py         # Launches visible Chromium for manual login into persistent profiles
│   └── utils/
│       ├── __init__.py             # Exports platform_detector, retry, and legacy session_manager wrappers
│       ├── date_parser.py          # Relative/absolute date string parser -> YYYY-MM-DD & 4-day recency check
│       ├── platform_detector.py    # Regex platform detection & username extraction
│       ├── proxy_manager.py        # Singleton rotating proxy loader from proxy/proxies_live1.txt
│       ├── retry.py                # RateLimiter, AsyncRateLimiter, retry_sync, retry_async (currently unused)
│       └── session_manager.py      # Session JSON & persistent Chromium profile directory manager
│
├── config/
│   └── profiles.json               # Scheduled scraper profile list (2 profiles currently configured)
│
├── data/
│   └── sent_posts.json             # Persistent dedup history JSON (19 entries as of 2026-06-30)
│
├── logs/                           # Date-organized manual/file run logs
│   ├── 2026-06-24/
│   │   ├── 24junefile1.log
│   │   └── 24junefile2.log
│   └── 2026-06-25/
│       └── 25junemanual1.log
│
├── output/                         # Generated text reports (29 .txt files from June 16–29)
│   ├── 16junefile1.txt .. 29junefile1.txt
│   └── links.txt, links1.txt
│
├── proxy/
│   ├── proxies_live1.txt           # 302 IP:Port proxy entries for Playwright scraping
│   └── working_tg_proxies.txt      # 7 verified HTTP/SOCKS5 proxies for Telegram API failover
│
├── scratch/                        # Ad-hoc diagnostic, testing scripts, and debug HTML/PNG artifacts
│   ├── check_duplicate_fb_accounts.py
│   ├── check_sessions.py
│   ├── diag_mahavir.py
│   ├── dump_mbasic.py
│   ├── mahavir_after_dismiss.png
│   ├── mahavir_loaded.png
│   ├── mbasic_after_bypass.png
│   ├── mbasic_page.html
│   ├── mbasic_screenshot.png
│   ├── monotmt_loaded.png
│   ├── start_servers.sh
│   ├── take_screenshot.py
│   ├── test_all_profiles.py
│   ├── test_apify.py
│   ├── test_apify_fb.py
│   ├── test_date_parser_recency.py
│   ├── test_facebook.py
│   ├── test_fb_dom_details.py
│   ├── test_fb_mahavir_real.py
│   ├── test_telegram_admin.py
│   └── test_upload.txt
│
├── sessions/                       # Saved session cookies, persistent Chromium profiles, and debug helpers
│   ├── facebook_debug.py
│   ├── find_fast_tg_proxy.py
│   ├── instagram_session.json      # 10 cookies + user_agent
│   ├── linkedin_session.json       # 23 cookies + user_agent
│   ├── pinterest_board_pins.py
│   ├── pinterest_boards.py
│   ├── pinterest_screenshot.py
│   ├── pinterest_session.json      # Legacy list of 7 cookies
│   ├── print_fb_links.py
│   ├── test_proxies.py
│   ├── test_tg_with_proxy.py
│   └── profiles/
│       ├── FBBBACKUPP PRIOFILESS/  # Archived FB persistent profiles (acc_1..acc_7, default) + facebook_session.json
│       ├── facebook/               # Empty directory (no active FB persistent profiles)
│       ├── instagram/              # Active persistent profiles: acc_2, acc_3, acc_4, acc_5, default, godfather_bittu
│       ├── linkedin/               # Active persistent profile: default
│       └── pinterest/              # Active persistent profile: default
│
└── static/
    └── index.html                  # Complete Web UI dashboard (HTML/CSS/JS)
```
