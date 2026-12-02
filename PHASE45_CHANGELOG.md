# Phase 4.5 Final Remediation Changelog — ZDCURLCollector

- **Date**: `2026-12-02`
- **Scope**: Targeted fixes for all remaining verified issues identified in Phase 4 (`PHASE4_REPORTS/` & `PRODUCTION_READINESS_REPORT.md`).

---

## Modified & Added Files

1. **`Dockerfile`**
   - Changed base image from `python:3.12-slim` (Debian Trixie, unsupported by Playwright `1.49.0`) to `python:3.12-slim-bookworm` (officially supported Debian 12).
   - Added `ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright`, installed Playwright OS dependencies via `playwright install-deps chromium` (including `libxfixes3`), installed Chromium via `playwright install chromium`, and granted read/execute access (`chmod -R a+rX /ms-playwright`).
   - Switched container dependency installation to `requirements.lock.txt`.
   - Added dedicated non-root user `appuser` (`uid=1000`, `gid=1000`), set ownership (`chown -R appuser:appuser /app`) on `/app` and writable runtime directories (`/app/sessions`, `/app/data`, `/app/output`, `/app/logs`, `/app/config`, `/app/debug_screenshots`), and switched execution to `USER appuser`.
   - Preserved `HEALTHCHECK` (`curl -f http://localhost:8000/health || exit 1`) and single-worker `CMD` (`--workers 1`).

2. **`requirements.lock.txt`** *(new)*
   - Pinned all `35` exact tested runtime packages from `./venv` (preserving `requirements.txt` untouched).

3. **`pytest.ini`** *(new)*
   - Configured `testpaths = tests` and `norecursedirs = backups sessions venv venv_new .git output logs data debug_screenshots scratch` so `./venv/bin/pytest -q` collects only `tests/`.

4. **`app/telegram_bot/ui_api.py`**
   - Added explicit `except asyncio.CancelledError:` handlers in both `background_scrape_and_post` and `background_upload_and_post` to transition `active_runs[run_id]["status"]` to `"cancelled"` (`error = "Job was cancelled"`) before `finally: teardown_run_logging(handler)` and re-raising `CancelledError`.

5. **`static/index.html`**
   - Updated `pollStatus()` to stop polling and display status when `data.status === 'cancelled'` in addition to `'failed'`.

6. **`tests/test_regression_suite.py`**
   - Expanded `test_docker_and_ignore_files` to assert `playwright install-deps chromium`, `PLAYWRIGHT_BROWSERS_PATH=/ms-playwright`, `USER appuser`, and `requirements.lock.txt`.
   - Added `test_background_job_cancellation_sets_cancelled_status` covering `asyncio.CancelledError` in both `background_scrape_and_post` and `background_upload_and_post`.
