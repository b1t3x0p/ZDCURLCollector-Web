# ZDCURLCollector — Render Single-Service Deployment Guide

**Architecture:** One Render Web Service (`render.yaml` · Docker runtime · `--workers 1` · `numInstances: 1`)

---

## 1. Repository & Git Pre-Flight (**REQUIRES MY ACTION**)

Current check showed this workspace has **no `.git` directory** yet (no Git stash exists; all Phase 5 and Phase 5.1 edits are in the workspace files directly).

Before connecting Render:
```bash
# Inside project root:
git init
git status --short
```
Verify `.gitignore` excludes all sensitive/local items before your first commit:
- `.env`, `.env.*`, `.123env` (keep `.env.example`)
- `sessions/`, `data/`, `output/`, `logs/`, `debug_screenshots/`, `backups/`, `*.log`, `ngrok`, `venv/`
- Do **not** commit `fastapi.log`, `telegram_bot.log`, `data/sent_posts.json`, or `sessions/`.

Then create a private GitHub repository and push your branch.

---

## 2. Connecting GitHub to Render (Single Web Service)

1. Log in to Render -> **New -> Web Service** (or **New -> Blueprint** using `render.yaml`).
2. Connect your private GitHub repository (**do not use Vercel or any second frontend host**).
3. Verify Render detects:
   - **Runtime:** `Docker` (`./Dockerfile`)
   - **Health Check Path:** `/health`
   - **Instances:** `1` (`--workers 1` required because in-memory sessions, CSRF tokens, rate limits, and `active_runs` live in process memory).
4. Render injects `PORT` dynamically at runtime (commonly `10000`); `Dockerfile` binds `0.0.0.0:${PORT:-8000}` automatically.

---

## 3. Environment Variables Required in Render (**REQUIRES MY ACTION**)

Configure these in **Render Dashboard -> Service -> Environment** (never commit values to Git or `render.yaml`):

| Variable | Required | Value / Guidance | Status |
|---|---|---|---|
| `ACCESS_PASSWORD` | **YES** | Strong unique shared password for dashboard `/login` users | **REQUIRES MY ACTION** |
| `API_AUTH_TOKEN` | **YES** | Strong random secret for server-to-server headless callers (never exposed to browser JS) | **REQUIRES MY ACTION** |
| `COOKIE_SECURE` | **YES** | `true` (enforces `Secure` flag over Render HTTPS) | Pre-set in `render.yaml` |
| `TELEGRAM_BOT_TOKEN` | **YES** | Newly rotated `@BotFather` token (do **not** reuse prior exposed token) | **REQUIRES MY ACTION** |
| `TELEGRAM_CHANNEL_ID` | **YES** | Numeric Telegram channel ID (`-100...`) | **REQUIRES MY ACTION** |
| `TELEGRAM_ADMIN_USER_ID` | Recommended | Numeric Telegram admin user ID | Optional |
| `APIFY_TOKEN` | **YES** | Newly rotated Apify API token for Facebook scraping | **REQUIRES MY ACTION** |
| `ALLOWED_ORIGINS` | Recommended | Exact Render URL e.g. `https://your-service.onrender.com` (`RENDER_EXTERNAL_URL` is also auto-included) | Recommended |
| `ENABLE_SCHEDULER` | Optional | `false` by default; set `true` only with 1 instance & rotated tokens | Pre-set `false` in `render.yaml` |
| `ENABLE_TELEGRAM_POLLING` | Optional | `false` by default; must **never** exceed 1 instance (`409 Conflict` if duplicated) | Pre-set `false` in `render.yaml` |

---

## 4. Data Persistence Audit & Free-Tier Alternatives (**BLOCKED on Render Free**)

| Data / Path | Purpose | Render Free Behavior | Free (`₹0`) Compatible Options |
|---|---|---|---|
| `data/sent_posts.json` (`DEDUP_PATH`) | Deduplicates sent posts across scrapes | **Wiped on every restart/deploy** on Render Free (no Persistent Disk on Free plan) | 1. **External free KV store** (e.g., Upstash Redis Free tier via HTTP REST or Turso/Supabase PostgreSQL free tier) to persist sent URLs.<br>2. Low-tech fallback: download `/output/*.txt` manually per batch. |
| `sessions/` (`SESSIONS_DIR`) | Playwright login cookies/profiles (Instagram, Facebook, LinkedIn) | **Wiped on restart/deploy**; also excluded from Docker build via `.dockerignore` | Keep `sessions/` out of Git/image. For cloud scraping without paid Render Disk (`$0.25/GB`), rely on YouTube (`yt-dlp`), Pinterest (no login needed), Apify (`APIFY_TOKEN` free monthly credits), or add Upstash/encrypted secret store at startup if approved later. |
| `output/` & `logs/` | Generated `.txt` batch reports & `.log` files | Ephemeral on container restart | Download `.txt` report immediately after job completion in dashboard; rely on Render Live Logs (`stdout`/`stderr`) for runtime diagnostics. |
| `_SESSIONS` / `active_runs` | Logged-in user sessions, CSRF tokens, job status | Reset on container restart/spin-down | Users simply re-sign in at `/login` after a Render cold start or deploy. |

> **Honest Free-Tier Limitation:** Without a paid Render Disk (or external persistent database), **cross-restart filesystem persistence cannot be achieved natively on Render Free** (`₹0`), and Free Web Services spin down after ~15 minutes of inactivity and are limited to 512 MB RAM (sufficient for `MAX_CONCURRENT_BROWSERS=1` with `--disable-dev-shm-usage`, though heavy Instagram/LinkedIn Playwright sessions can approach memory limits).

---

## 5. UptimeRobot Setup (Monitoring Only)

1. After Render deploy yields `https://<your-service>.onrender.com`:
2. Add UptimeRobot monitor:
   - **Monitor Type:** `HTTP(s)`
   - **URL:** `https://<your-service>.onrender.com/health`
   - **Interval:** `5` minutes
   - **Method:** `GET` (expected `200 OK`, no auth required)
3. **Limitation:** UptimeRobot does **not** guarantee uninterrupted availability or prevent every Render restart, memory OOM recycle, or platform free-tier maintenance window.

---

## 6. Post-Deploy External Verification Steps (**NOT TESTED Until Deployed**)

Once you deploy and obtain `https://<your-service>.onrender.com`, test externally before announcing readiness:
1. `curl -i https://<your-service>.onrender.com/health` -> expect `200 OK`
2. Open `https://<your-service>.onrender.com/` in incognito -> expect `303` redirect to `/login`
3. Verify invalid password -> `401`, valid password -> dashboard loads with `HttpOnly; Secure; SameSite=Lax` cookie
4. Verify unauthenticated `POST /api/scrape-and-post` -> `401`
5. Click `Logout` -> redirects to `/login` and invalidates session
