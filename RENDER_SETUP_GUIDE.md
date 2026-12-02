# ZDCURLCollector — Render Deployment & UptimeRobot Setup Guide

**Target Runtime:** Docker (`Dockerfile` · `python:3.12-slim-bookworm` · Playwright Chromium `131.0.6778.33` · non-root `appuser` · `--workers 1`)

---

## 1. Local Filesystem Persistence Dependencies

ZDCURLCollector reads/writes state on the local filesystem. Inspecting `app/` confirms the following paths:

| Path | Role | Risk on Ephemeral Render Container | Mitigation |
|---|---|---|---|
| `data/sent_posts.json` (`DEDUP_PATH`) | Persistent cross-run post deduplication cache (`app/telegram_bot/dedup.py`) | **Lost on redeploy/restart**, causing duplicate posts to be re-sent | Mount a Render Persistent Disk and store/symlink or locate stateful dirs there |
| `sessions/` (`SESSIONS_DIR`) | Authenticated Playwright cookies/profiles (`instagram`, `facebook`, `linkedin`, `pinterest`) | **Lost on redeploy/restart** unless persisted; scrapers fall back or fail auth | Mount persistent disk & point `SESSIONS_DIR` to persistent path (e.g., `/var/data/sessions`), and seed via secure copy/SSH |
| `config/profiles.json` | Scheduled profile configuration (`app/telegram_bot/scheduler.py`) | Ephemeral changes lost on restart if not in image/disk | Store in persistent disk or track non-secret config cleanly |
| `output/` | Generated scrape reports (`*.txt`) & job logs (`*.log`) | Report downloads vanish after container recycle | Store on persistent disk if long-term report retention is needed |
| `logs/` | Rotating/runtime logs | Diagnostic history reset on restart | Forward stdout/stderr to Render Logs + optionally mount persistent volume |

> **Important:** Render Free Web Services do not support Persistent Disks. To preserve `data/sent_posts.json` and `sessions/` across deploys without silently losing deduplication state or social login sessions, use a Render plan with a Persistent Disk (or configure `SESSIONS_DIR` / external backup sync before production cutover).

---

## 2. Render Service Setup (Docker)

1. Push the vetted repository to a private Git repository (**confirm `.env`, `sessions/`, `data/`, `logs/`, and `backups/` remain excluded via `.gitignore`**).
2. In Render Dashboard: **New -> Web Service -> Connect repository**.
3. **Environment / Runtime:** Select **Docker** (uses root `Dockerfile`).
4. **Instance & Disk:**
   - Choose at least a plan with sufficient RAM for headless Chromium (Starter / 512MB+ recommended; monitor memory under Chromium scraping loads).
   - Attach a **Persistent Disk** (e.g. mount path `/var/data`, 1 GB+) if preserving `data/sent_posts.json`, `sessions/`, and `output/`.
   - **Scale / Instances:** Keep **1 instance** and `--workers 1` (already enforced in `Dockerfile`) because login sessions, lockout counters, and `active_runs` are stored in process memory.
5. **Health Check Path:** Set Render's Health Check Path to `/health`.
6. **PORT Binding:** Render automatically injects `PORT` (typically `10000`). `Dockerfile` binds `uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1` cleanly.

---

## 3. Required Render Environment Variables

Configure these in **Render -> Service -> Environment** (never commit values to Git):

| Variable | Required | Value / Guidance |
|---|---|---|
| `ACCESS_PASSWORD` | **YES** | Strong unique shared password for `/login` users |
| `COOKIE_SECURE` | **YES** | `true` (ensures `Secure` flag on `zdc_session` over Render HTTPS) |
| `ALLOWED_ORIGINS` | **YES** | Exact public Render URL, e.g. `https://your-service.onrender.com` |
| `TELEGRAM_BOT_TOKEN` | **YES** | Rotated BotFather token (rotate prior exposed token first!) |
| `TELEGRAM_CHANNEL_ID` | **YES** | Target Telegram channel ID (`-100...`) |
| `TELEGRAM_ADMIN_USER_ID` | Recommended | Numeric Telegram admin user ID |
| `APIFY_TOKEN` | Recommended | Rotated Apify API token for Facebook scraping (rotate prior exposed token first!) |
| `SESSIONS_DIR` | Recommended | `./sessions` or persistent disk path e.g. `/var/data/sessions` |
| `SCRAPE_INTERVAL_MINUTES` | Optional | Scheduler interval in minutes (default `30`) |
| `API_AUTH_TOKEN` | Optional | Strong random secret for server-to-server headless API scripts only (do not share with browser users) |
| `SESSION_TTL_SECONDS` | Optional | Session lifetime in seconds (default `43200`) |
| `LOGIN_MAX_ATTEMPTS` | Optional | Failed attempts before lockout (default `5`) |
| `LOGIN_LOCKOUT_SECONDS` | Optional | Lockout duration in seconds (default `300`) |

---

## 4. UptimeRobot Setup (5-Minute HTTP Monitoring)

1. Log in to UptimeRobot -> **Add New Monitor**.
2. **Monitor Type:** `HTTP(s)`.
3. **Friendly Name:** `ZDCURLCollector Production`.
4. **URL (or IP):** `https://<your-render-service>.onrender.com/health`.
5. **Monitoring Interval:** `5` minutes.
6. **HTTP Method:** `GET` (or `HEAD`; both are supported on `/health`).
7. **Keyword Check (optional):** Check response contains `"status":"ok"` or `"ok"`.
8. **Expected Status Code:** `200`.

### Availability Disclaimer
UptimeRobot pinging `/health` every 5 minutes provides outage alerting and periodic HTTP traffic, **but it does not guarantee uninterrupted uptime**:
- Render free-tier services still enforce usage/sleep/restart limits and zero-downtime is not guaranteed on single-instance hobby tiers.
- Heavy Playwright scraping spikes or upstream container recycles can still restart the process (which also clears in-memory auth sessions and active background run state).
