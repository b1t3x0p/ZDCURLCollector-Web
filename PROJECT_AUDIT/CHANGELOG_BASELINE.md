# Changelog Baseline — ZDCURLCollector

> **Note**: No `.git` directory exists in `/home/b1t3x0p/Desktop/ZDCURLCOLEECTORFINAL`. This baseline establishes the exact audited state of the project prior to any future refactoring, bug fixes, or feature additions.

## Baseline Snapshot

- **Audit Date**: 2026-12-02
- **Workspace**: `/home/b1t3x0p/Desktop/ZDCURLCOLEECTORFINAL`
- **Declared Application Version**: `1.0.0` (`app/__init__.py`, `app/main.py`, `package.json`, `installer.iss`)
- **Latest Runtime Artifact Timestamps Observed**:
  - Output reports: `output/29junefile1.txt` (June 29)
  - Deduplication store: `data/sent_posts.json` (19 entries, latest `sent_at`: `2026-06-30T04:40:34`)
  - Server logs: `fastapi.log` (110 KB, Jun 30), `telegram_bot.log` (26 KB, Jun 30)
  - `.env` modified timestamp: `Dec 1 09:47`

## Documented Baseline State

### Active Entry Points
- `run.py` -> `app/main.py` (FastAPI + UI + `/api/*`)
- `run_telegram_bot.py` -> `app/telegram_bot/scheduler.py` (APScheduler + `/start` command handler)
- `scrape_brands_one_by_one.py` -> CLI batch scraper for `links.txt`
- `run_project.sh` -> Linux wrapper starting `run.py`, `run_telegram_bot.py`, and `./ngrok http 8000`

### Scraper Implementations at Baseline
- **YouTube** (`app/scrapers/youtube.py`): `yt-dlp` Shorts-only scraper.
- **Instagram** (`app/scrapers/instagram.py`): Playwright scraper using persistent profiles (`acc_2..acc_5`, `default`, `godfather_bittu`) + shortcode timestamp decoding.
- **Facebook** (`app/scrapers/facebook.py`): Apify primary (`apify~facebook-posts-scraper`) + Playwright desktop fallback (`www.facebook.com`). Persistent `sessions/profiles/facebook/` is empty; backup profiles sit in `sessions/profiles/FBBBACKUPP PRIOFILESS/`.
- **LinkedIn** (`app/scrapers/linkedin.py`): Playwright scraper using `sessions/profiles/linkedin/default` + 3 extraction strategies + clipboard spy.
- **Pinterest** (`app/scrapers/pinterest.py`): Playwright scraper using `sessions/profiles/pinterest/default` + 4 fallback strategies.

### Known Baseline Defects Requiring Remediation
1. Hardcoded API/Bot tokens in `app/scrapers/facebook.py`, `scratch/test_apify*.py`, and `sessions/find_fast_tg_proxy.py`.
2. Plaintext `TELEGRAM_BOT_TOKEN` exposed in `httpx` INFO logs (`telegram_bot.log`, `fastapi.log`, `logs/`).
3. Unauthenticated public endpoints exposed via `ngrok` + permissive CORS + SSRF via unanchored platform regexes + DOM XSS in `static/index.html`.
4. `Dockerfile` `COPY .env* ./` and `--workers 2` breaking `active_runs`.
5. `clear_sent_posts_cache()` erasing `data/sent_posts.json` on every scheduled/manual/CLI run.
6. Hardcoded `max_posts = 1` in `ui_api.py` and `static/index.html`.
7. `background_upload_and_post` missing `try/except/finally` and run logging.
8. Broken `venv/bin/python*` binaries in workspace.
9. Unused `.env` variables (`APIFY_TOKEN_BACKUP`, `APIFY_TOKEN_2`, `APIFY_LINKEDIN_TOKEN`) and dead code (`main.py`, `app/utils/retry.py`, `package.json`).
