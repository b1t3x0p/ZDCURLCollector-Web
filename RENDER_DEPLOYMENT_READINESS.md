# ZDCURLCollector — Single-Service Render Deployment Readiness

**Date:** 2026-12-02  
**Target Host:** Render (One Web Service · Docker Runtime)  
**Architecture:** Single FastAPI + Uvicorn (`--workers 1`) service serving Login (`GET /login`), Dashboard (`GET /`), REST APIs (`/api/*`, `/recent-posts`), Static Assets (`/static/*`), Playwright Chromium (`131.0.6778.33`), Background Scrape Jobs, Optional Embedded Scheduler (`ENABLE_SCHEDULER`), and Optional Telegram Command Polling (`ENABLE_TELEGRAM_POLLING`) under one Render HTTPS domain (`https://YOUR-SERVICE.onrender.com`).

---

## Classification Summary

| Area | Status | Evidence / Details |
|---|---|---|
| Single-service FastAPI + frontend architecture | **VERIFIED** | `GET /login`, `GET /`, `/api/*`, `/recent-posts`, `/static/*`, `/output/*`, and `GET`/`HEAD /health` all run in `app.main:app`. |
| Shared-password auth, CSRF, session fixation, expiry & lockout | **FIXED & VERIFIED** | Implemented in `app/utils/security.py` & `app/main.py` (salted `scrypt`, `hmac.compare_digest`, `HttpOnly`+`Secure`+`SameSite=Lax`, double-submit + Origin CSRF `403`, fixation reset on login, 5-attempt lockout `429`, immediate logout invalidation). |
| Public scraping abuse protections | **FIXED & VERIFIED** | Implemented in `app/telegram_bot/ui_api.py` & `app/scrapers/playwright_base.py`: `MAX_URLS_PER_JOB=25`, `MAX_UPLOAD_BYTES=2MB`, `MAX_CONCURRENT_JOBS=2`, `MAX_CONCURRENT_BROWSERS=1`, per-IP rate limit `15/60s`, URL & job timeouts (`120s`/`900s`), duplicate job guard (`409`), abandoned job cleanup, synchronous SSRF validation, error redaction, session job/output isolation (`403`). |
| Docker container (`PORT`, `0.0.0.0`, `appuser`, Chromium, graceful stop) | **FIXED & VERIFIED** | Verified with `PORT=10000`, `whoami=appuser`, `pip check` clean, no `.env`/sessions leaked into image, Chromium `131.0.6778.33`, `HEALTHCHECK` healthy, `docker stop` exit code `0`. |
| Automated test suite (`pytest` + `compileall`) | **VERIFIED** | `38 passed, 0 failed` (`./venv/bin/pytest -v`), `compileall` exit code `0`. |
| Production `data/sent_posts.json` preservation | **VERIFIED** | SHA256 unchanged: `fc5467c618328695a65f48bac50a4fc3a5bc8f8a4f4107441d162bf6651f3a8b`. |
| Git repository & push to GitHub | **REQUIRES MY ACTION** | Workspace currently has **no `.git` directory** (`git status`: `not a git repository`). No git stash exists; Phase 5/5.1 code changes live directly in working files and must be `git init`ed and pushed by operator after review. |
| Render Free ephemeral filesystem (`data/sent_posts.json`, `sessions/`) | **BLOCKED (Free Tier Limitation)** | Render Free Web Services wipe local disk changes on every restart/redeploy and do not support Persistent Disks. Free compatible alternatives documented in `RENDER_DEPLOYMENT_GUIDE.md`. |
| Required production secrets in `.env` / Render | **REQUIRES MY ACTION** | `ACCESS_PASSWORD` & `API_AUTH_TOKEN` are unset locally; `TELEGRAM_BOT_TOKEN` & `APIFY_TOKEN` from earlier pre-Phase-3 logs require rotation before live deploy. |
| Live external Render HTTPS URL test & UptimeRobot ping | **NOT TESTED** | Pending operator GitHub push, secret entry in Render Dashboard, and live deployment approval. |
