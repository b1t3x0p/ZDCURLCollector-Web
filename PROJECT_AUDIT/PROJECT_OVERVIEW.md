# Project Overview — ZDCURLCollector (`ZDCURLCOLEECTORFINAL`)

> **Audit Basis**: Verified directly against source files in `/home/b1t3x0p/Desktop/ZDCURLCOLEECTORFINAL`. Assumptions or unknowns are explicitly labeled.

## 1. What This Project Actually Does

**ZDCURLCollector** (also branded internally as **ZDC Zero Day Cops** in `run_telegram_bot.py` and `ZDCURLCOLEECTOR` in `app/__init__.py`) is a multi-platform social media post/reel URL collector and Telegram notification/reporting system.

Given one or more social media profile URLs across five supported platforms (**Instagram**, **YouTube**, **Facebook**, **LinkedIn**, **Pinterest**), the system:
1. Detects the platform from each URL (`app/utils/platform_detector.py`).
2. Scrapes the latest posts/reels/videos/pins using platform-specific scrapers (`app/scrapers/`):
   - **YouTube**: `yt-dlp` (extracts Shorts only via `/shorts` URL normalization).
   - **Instagram**: Playwright headless Chromium with persistent profiles or cookie sessions, plus shortcode Snowflake ID timestamp decoding.
   - **Facebook**: Primary cloud scraping via **Apify** (`apify~facebook-posts-scraper`), with local Playwright desktop (`www.facebook.com`) fallback.
   - **LinkedIn**: Playwright headless Chromium with persistent profiles or cookie sessions and URN/DOM/clipboard URL resolution.
   - **Pinterest**: Playwright headless Chromium targeting `/_created/` (with profile/board/HTML fallbacks).
3. Filters scraped items by recency (within the last 4 days via `app/utils/date_parser.py:is_recent_post`) and deduplicates against `data/sent_posts.json` (`app/telegram_bot/dedup.py`) in Web UI and CLI workflows.
4. Formats and dispatches notifications to a configured Telegram channel (grouped by brand or per-post) and system alerts to a Telegram admin user (`app/telegram_bot/bot.py`), using direct HTTPX connections with proxy failover.
5. Writes sequential plain-text audit reports to `output/` (e.g., `29junefile1.txt`) and per-run logs to `logs/YYYY-MM-DD/`.

## 2. Why It Was Created

Based on `links.txt`, `output/*.txt`, `static/index.html`, and `run_telegram_bot.py` docstrings/comments:
- Designed for **brand/client social media monitoring** (e.g., `MAHAVIR NX`, `TRENDS OF INDIA`, `OCEAN KIDSWEAR`, `NAMAH ETHNIC`, `SANGHVI INFOTECH`) by **ZDC (Zero Day Cops)**.
- Built to automate daily/periodic collection of each brand's latest post URL across all five social platforms (specifically targeting 1 latest post per profile in the Web UI and CLI batch runner, and supporting larger brand lists like 74 profiles in ~45 minutes per comment in `app/telegram_bot/ui_api.py:573`) and deliver consolidated brand-level links into a Telegram channel for operators.

## 3. Major Features

| Feature | Implementation | Status (Verified) |
|---|---|---|
| **Web Dashboard & Background Jobs** | `static/index.html` + `app/main.py` + `app/telegram_bot/ui_api.py` | Working (with `max_posts` hardcoded to `1` in UI & backend) |
| **Manual & File Upload Batch Scraping** | `POST /api/scrape-and-post`, `POST /api/upload-and-post` (`.txt`, `.xlsx`) | Working (`upload` lacks error recovery & run log file) |
| **Direct Single-Profile REST API** | `POST /recent-posts`, `GET /health` in `app/main.py` | Working |
| **Chrome Extension Receiver** | `POST /api/extension/submit` in `app/telegram_bot/ui_api.py` | Implemented (no Chrome extension source exists in this repo) |
| **Scheduled Telegram Bot** | `run_telegram_bot.py` + `app/telegram_bot/scheduler.py` | Implemented (uses `config/profiles.json`, `/start` command polling) |
| **CLI Brand-by-Brand Runner** | `scrape_brands_one_by_one.py` reading `links.txt` | Working (some message-formatting mismatch with `bot.py`) |
| **Session & Profile Tooling** | `app/tools/login_helper.py`, `check_sessions.py`, `import_cookies.py`, `detect_channel.py`, `audit_profiles.py` | Working (Windows/Linux interactive login + cookie audit) |
| **Proxy Rotation & Failover** | `app/utils/proxy_manager.py` (Playwright) + `bot.py` (Telegram) | Implemented (`proxies_live1.txt` & `working_tg_proxies.txt`) |
| **Telegram System Log Alerting** | `TelegramAlertHandler` in `app/telegram_bot/bot.py` | Active (sends `WARNING` keyword matches & `ERROR`/`CRITICAL` to admin) |
| **Windows Packaging / Docker** | `build.bat`, `ZDCURLCollector.spec`, `installer.iss`, `Dockerfile` | Partially broken / out of sync with codebase |

## 4. Technology Stack Summary

- **Language / Runtime**: Python 3.13 (observed in `venv/lib/python3.13/`), HTML5/CSS3/Vanilla JS (`static/index.html`). (`package.json` lists `@playwright/test` and `@types/node` as `devDependencies`, though no JS/TS source files exist.)
- **Web Framework**: FastAPI `0.115.5`, Uvicorn `0.32.1`, Pydantic `2.10.3`.
- **Scraping & Automation**: Playwright `1.49.0` (Chromium), `yt-dlp` (`>=2024.11.18`), `httpx` `0.27.2` (Apify REST calls & Telegram transport).
- **Messaging & Scheduling**: `python-telegram-bot[socks]` (`>=21.0`, installed `22.8`), `APScheduler` (`>=3.10`, installed `3.11.2`).
- **File & Config Handling**: `openpyxl`, `python-dotenv`, `python-multipart`, `aiofiles`, `tenacity` (installed, unused).
- **Tunneling / Deployment**: Local `ngrok` binary (`./ngrok`, 31 MB), `run_project.sh`, `Dockerfile` (Python 3.12-slim), PyInstaller + Inno Setup (`ZDCURLCollector.spec`, `build.bat`, `installer.iss`).

## 5. Knowns vs. Unknowns

- **Verified**: All Python, HTML/JS, shell, batch, config, and packaging files in the workspace were read and analyzed.
- **Unknown / External**:
  - Whether the external Chrome Extension that calls `POST /api/extension/submit` lives in a separate repository (not present here).
  - Live validity of cookies inside `sessions/profiles/instagram/*`, `sessions/profiles/linkedin/default`, `sessions/profiles/pinterest/default`, `sessions/*.json`, and `sessions/profiles/FBBBACKUPP PRIOFILESS/` (cannot be verified without launching external platform requests, which was not done per audit rules).
  - Live status of the 302 proxies in `proxy/proxies_live1.txt`, 7 proxies in `proxy/working_tg_proxies.txt`, Apify account quota, and Telegram bot/channel tokens.
