# Phase 4.5 Final Remediation Report — ZDCURLCollector

## 1. Docker Playwright & Container Hardening (Items 1 & 4)
- **Root Cause Fixed**: In Phase 4.9, `python:3.12-slim` resolved to Debian Trixie, which omitted `libxfixes3` and was rejected by `playwright install-deps chromium` (`1.49.0`), while the container ran as `root`.
- **Fix Applied**: Switched `Dockerfile` to `python:3.12-slim-bookworm`, set `PLAYWRIGHT_BROWSERS_PATH=/ms-playwright`, installed OS deps with `playwright install-deps chromium`, installed Chromium, created non-root `appuser` (`uid=1000`, `gid=1000`), chowned `/app` writable dirs (`sessions`, `data`, `output`, `logs`, `config`, `debug_screenshots`), and switched to `USER appuser` while preserving `HEALTHCHECK` and `--workers 1`.
- **Verification**: Rebuilt image (`16/16` steps), verified `whoami` (`appuser`), verified writable directories, launched headless Chromium `131.0.6778.33` as `appuser`, verified `/health` (`200`) and auth (`401`/`200`), and cleaned up the temporary container and image.

## 2. API Security (Item 2)
- Verified `.env.example` documents `API_AUTH_TOKEN` and `ALLOWED_ORIGINS`.
- Verified `app/utils/security.py` blocks external / `X-Forwarded-For` requests with `401` when `API_AUTH_TOKEN` is unset, and requires matching `Bearer` or `X-API-Key` when set.
- No production tokens were generated, printed, or committed. Live `.env` keeps `API_AUTH_TOKEN` unset so external exposure stays blocked until the operator sets a real token.

## 3. Historical Credential Exposure (Item 3)
Per Phase 4.5 rules, historical logs were **not** deleted or rewritten automatically. Exact affected files (all from pre-Phase 3 runs; no token values printed):
- `telegram_bot.log`: `134` Telegram Bot API URL token hits, `1` Apify token hit
- `fastapi.log`: `20` Telegram Bot API URL token hits, `4` Apify token hits
- `logs/2026-06-25/25junemanual1.log`: `12` Telegram Bot API URL token hits, `0` Apify token hits
*(Note: `logs/2026-06-24/24junefile1.log` and `24junefile2.log` have `0` token hits.)*

**Required Operator Action**: Rotate `TELEGRAM_BOT_TOKEN` and `APIFY_TOKEN` in `.env`, then explicitly approve archiving/purging `telegram_bot.log`, `fastapi.log`, and `logs/2026-06-25/25junemanual1.log`.

## 4. Dependency Reproducibility (Item 5)
- Exported exact tested runtime versions (`35` packages) to `requirements.lock.txt` without upgrading dependencies.
- Installed `requirements.lock.txt` into a clean temporary venv (`/tmp/zdcurl_lock_verify`), verified core imports (`LOCKFILE_CLEAN_VENV_OK`), and deleted the temporary venv.

## 5. Test Configuration (Item 6)
- Added `pytest.ini` (`testpaths = tests`, excluding `backups`, `sessions`, `venv`, etc.).
- `./venv/bin/pytest -q` (with no path argument) now collects only `tests/` and passes `27/27`.

## 6. Background Job Cancellation (Item 7)
- Handled `asyncio.CancelledError` explicitly in both `background_scrape_and_post` and `background_upload_and_post` (`app/telegram_bot/ui_api.py`), transitioning status to `"cancelled"` (`error = "Job was cancelled"`), tearing down run logging, and re-raising `CancelledError`.
- Updated `static/index.html` polling handler to recognize `'cancelled'`.
- Added regression coverage in `tests/test_regression_suite.py`.
