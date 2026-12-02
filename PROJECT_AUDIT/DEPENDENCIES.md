# Dependencies — ZDCURLCollector

## 1. Python Dependencies (`requirements.txt` vs. Installed `venv`)

Verified from `requirements.txt` and `venv/lib/python3.13/site-packages/*.dist-info` (note: `venv` Python binary is currently broken/0-byte, so versions below come from `.dist-info` metadata).

| Package | `requirements.txt` Spec | Installed Version (`venv`) | Purpose in Project | Status |
|---|---|---|---|---|
| `fastapi` | `==0.115.5` | `0.115.5` | Web API framework (`app/main.py`, `ui_api.py`) | Active |
| `uvicorn[standard]` | `==0.32.1` | `0.32.1` | ASGI server (`run.py`, `Dockerfile`) | Active |
| `pydantic` | `==2.10.3` | `2.10.3` | Request/response schemas (`schemas.py`, `ui_api.py`) | Active |
| `yt-dlp` | `>=2024.11.18` | `2026.6.9` | YouTube Shorts metadata scraping (`youtube.py`) | Active |
| `playwright` | `==1.49.0` | `1.49.0` | Headless/headed Chromium automation | Active |
| `httpx` | `==0.27.2` | `0.27.2` | Apify API POST (`facebook.py`), proxy tests | Active |
| `aiofiles` | `==24.1.0` | `24.1.0` | Listed in requirements (FastAPI `StaticFiles` / async file support) | Indirect / Unused directly |
| `python-telegram-bot[socks]` | `>=21.0` | `22.8` | Telegram Bot API + SOCKS5/HTTP proxy support (`bot.py`, `run_telegram_bot.py`, `detect_channel.py`) | Active |
| `APScheduler` | `>=3.10` | `3.11.2` | `AsyncIOScheduler` interval job (`run_telegram_bot.py`) | Active |
| `python-dotenv` | `==1.0.1` | `1.0.1` | `.env` loading across entry points and tools | Active |
| `tenacity` | `==9.0.0` | `9.0.0` | Imported only by unused `app/utils/retry.py` | Unused at runtime |
| `openpyxl` | `>=3.1` | `3.1.5` | `.xlsx` upload parsing (`ui_api.py:parse_xlsx_file`) | Active |
| `python-multipart` | `>=0.0.6` | `0.0.32` | FastAPI `UploadFile` / `Form` parsing (`/api/upload-and-post`) | Active |

### Transitive Packages Present in `venv`
`annotated-types 0.7.0`, `anyio 4.14.0`, `certifi 2026.6.17`, `click 8.4.1`, `et_xmlfile 2.0.0`, `greenlet 3.1.1`, `h11 0.16.0`, `httpcore 1.0.9`, `httptools 0.8.0`, `idna 3.18`, `pip 26.1.2`, `pydantic_core 2.27.1`, `pyee 12.0.0`, `PyYAML 6.0.3`, `sniffio 1.3.1`, `socksio 1.0.0`, `starlette 0.41.3`, `typing_extensions 4.15.0`, `tzlocal 5.4.3`, `uvloop 0.22.1`, `watchfiles 1.2.0`, `websockets 16.0`.

### Missing / Unlisted Dependencies Referenced in Packaging
- `pywebview` (`webview`): Referenced in `ZDCURLCollector.spec:56` (`hiddenimports`), **not** listed in `requirements.txt` or installed in `venv`.
- `pyinstaller`: Required by `build.bat`, not in `requirements.txt`.

---

## 2. Node.js Dependencies (`package.json`)

| Package | Version | Section | Usage |
|---|---|---|---|
| `@playwright/test` | `^1.61.0` | `devDependencies` | Not used — no JS/TS source or test files exist |
| `@types/node` | `^25.9.3` | `devDependencies` | Not used |

---

## 3. System, External & Binary Dependencies

- **Chromium Browser**: Installed via `playwright install chromium` (Docker & `run_project.sh`), plus Linux shared libraries (`libnss3`, `libatk1.0-0`, `libgbm1`, etc., listed in `Dockerfile:9-35`).
- **`ngrok`**: Bundled local Linux binary (`./ngrok`, 31 MB) used by `run_project.sh` to tunnel port `8000`.
- **External SaaS / Network Services**:
  - **Apify** (`api.apify.com`) — Facebook primary scraper (`apify~facebook-posts-scraper`).
  - **Telegram Bot API** (`api.telegram.org`) — Channel posting, admin alerts, `/start` polling.
  - **Google Fonts** (`fonts.googleapis.com`) — `Inter` font loaded by `static/index.html:9`.
  - **Social Media Platforms** — Instagram, YouTube, Facebook, LinkedIn, Pinterest.
- **Environment Variables Required (`.env`)**:
  - `TELEGRAM_BOT_TOKEN`
  - `TELEGRAM_CHANNEL_ID`
  - `TELEGRAM_ADMIN_USER_ID`
  - `SCRAPE_INTERVAL_MINUTES` (default `30`)
  - `SESSIONS_DIR` (default `./sessions`)
  - `DEBUG_SCREENSHOTS` (default `false`)
  - `APIFY_TOKEN` (optional in `.env` today only because of insecure hardcoded fallback in `facebook.py`; `APIFY_TOKEN_BACKUP`, `APIFY_TOKEN_2`, `APIFY_LINKEDIN_TOKEN` exist in `.env` but are **not referenced anywhere in Python source**)
  - Optional (checked in code, absent in `.env`): `RELOAD`, `PROXY_SERVER`, `PLAYWRIGHT_PROXY_USERNAME` / `PROXY_USERNAME`, `PLAYWRIGHT_PROXY_PASSWORD` / `PROXY_PASSWORD`.
