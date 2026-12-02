# Phase 4.9 — Docker & Deployment Audit Report

- **Docker Engine Tested**: Docker `28.5.2+dfsg4` (`docker build -t zdcurl_phase4_test .` + temporary container bound to `127.0.0.1:8015:8000`, cleaned up afterward).

---

## Audit & Live Container Test Results

| Check | Expected | Observed | Status |
|---|---|---|---|
| **Build Context Hygiene (`.dockerignore`)** | `.env`, `.123env`, `sessions/`, `backups/`, `venv/`, `logs/`, `output/` excluded | Build context size `940.41kB`; `/app` inside image had `app/`, `static/`, `run.py`, `requirements.txt` and empty runtime dirs (`/app/sessions`, `/app/data`) with **no `.env` or secrets** | **PASS** |
| **Worker Count (`Dockerfile:70`)** | `--workers 1` for in-memory `active_runs` | `CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]` | **PASS** |
| **Image Build (`docker build`)** | Builds cleanly on `python:3.12-slim` | Built in `329.2s` (`FINISHED`) | **PASS** |
| **Container Startup & Auth** | Starts Uvicorn, `/health` `200`, auth enforces `401`/`200` | `CONTAINER /health: 200`, `no-auth /api/auth/check: 401`, `valid-auth: 200` | **PASS** |
| **Container `HEALTHCHECK`** | `curl -f http://localhost:8000/health` passes | `docker exec ... curl -sf http://localhost:8000/health` returned `200` JSON | **PASS** |
| **Playwright Chromium Inside Container** | Chromium launches cleanly inside container | **FAIL**: Container lifespan logged Playwright missing `libxfixes3` (`apt-get install libxfixes3` / `playwright install-deps chromium` needed in `Dockerfile`) | **FAIL (Docker Only)** |
| **Non-Root Container User** | Runs as non-root user where practical | `whoami` returned `root` (no `USER` directive in `Dockerfile`) | **WARN** |
| **Dependency Reproducibility (`requirements.txt`)** | All dependencies pinned | 7 packages pinned (`==`), 6 use `>=` (`yt-dlp`, `python-telegram-bot`, `APScheduler`, `openpyxl`, `python-multipart`) | **WARN** |
| **Cleanup** | Temporary container and image removed | Container stopped/removed; `zdcurl_phase4_test` image deleted | **PASS** |
