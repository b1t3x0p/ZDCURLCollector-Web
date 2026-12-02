# ZDCURLCollector — Remaining Blockers & Operator Action Checklist

**Date:** 2026-12-02

Every code, authentication, CSRF, public-scraping limit, single-service Render configuration, and Docker verification item has been implemented and tested cleanly. The following items are classified by exact operational status before public production cutover:

---

## 1. REQUIRES MY ACTION (Operator Prerequisites Before Deploy)

1. **Initialize Git & Push to Private GitHub Repo**
   - This workspace currently has **no `.git` directory** (`git status`: `not a git repository`). No code is in a `git stash`; all Phase 5 & 5.1 edits reside directly in the workspace files.
   - Verify `.gitignore` excludes `.env`, `.env.*`, `.123env`, `sessions/`, `data/`, `output/`, `logs/`, `backups/`, `*.log`, `ngrok`, `venv/`, then `git init`, commit vetted code, and push to a private GitHub repository.
2. **Rotate Previously Exposed Credentials**
   - Per Phase 4 / 4.5 audit findings, historical pre-Phase-3 log files (`telegram_bot.log`, `fastapi.log`, `logs/2026-06-25/25junemanual1.log`) contain old `TELEGRAM_BOT_TOKEN` and `APIFY_TOKEN` values.
   - Rotate `TELEGRAM_BOT_TOKEN` via `@BotFather` and `APIFY_TOKEN` (plus any secondary Apify tokens) in Apify Console **before** configuring Render Environment Variables.
3. **Configure Required Render Environment Variables (Never Commit Secrets)**
   - `ACCESS_PASSWORD` (currently unset in local `.env`)
   - `API_AUTH_TOKEN` (currently unset in local `.env`)
   - `COOKIE_SECURE=true` (configured in `render.yaml`)
   - `TELEGRAM_BOT_TOKEN` (rotated)
   - `TELEGRAM_CHANNEL_ID`
   - `APIFY_TOKEN` (rotated)
4. **Approve & Perform Render Deployment + Live Verification**
   - Connect GitHub repo to Render Web Service (`render.yaml` / Docker), deploy, configure 5-minute UptimeRobot monitor on `/health`, and run external smoke tests on the live HTTPS URL.

---

## 2. BLOCKED ON FREE TIER (Architectural Limitations on Render ₹0 Plan)

1. **Ephemeral Local Filesystem on Render Free**
   - Render Free Web Services do not provide Persistent Disks and wipe container writes to `data/sent_posts.json`, `sessions/`, `output/`, and `logs/` on restart/redeploy.
   - Cross-run deduplication (`data/sent_posts.json`) resets on restart unless paired later with an external free persistence tier (e.g., Upstash Redis / Turso / Supabase free tier), which was **not** silently introduced here.
2. **In-Memory Session Store & Single-Instance Constraint (`--workers 1`)**
   - Authenticated sessions (`_SESSIONS`), CSRF tokens, lockout counters, and `active_runs` reside in memory for `--workers 1` / `numInstances: 1`. Restarts clear active sessions (requiring re-login at `/login`), and scaling horizontally is unsupported without Redis.
3. **Free-Tier Sleep & 512 MB RAM Ceiling**
   - Render Free instances spin down when idle and provide ~512 MB RAM; Playwright Chromium concurrency is capped at `MAX_CONCURRENT_BROWSERS=1` to protect RAM, and UptimeRobot checks every 5 minutes do **not** guarantee zero restarts or 100% uptime.

---

## 3. NOT TESTED LIVE (Requires Operator Network / Approval)

- Live external scraping (YouTube/Instagram/Facebook/LinkedIn/Pinterest) from Render cloud IPs.
- Live Telegram channel delivery (held to avoid sending real Telegram messages without approval).
- Live external HTTPS tests against `https://YOUR-SERVICE.onrender.com` (login, API auth, `/health`, UptimeRobot).

---

## 4. FIXED / VERIFIED Summary
- Single-service FastAPI + Login (`/login`) + Protected Dashboard (`/`) + Protected APIs (`/api/*`, `/recent-posts`) + Protected Reports (`/output/*`) + Public `GET/HEAD /health`.
- Shared-password salted `scrypt` verification, `HttpOnly`+`Secure`+`SameSite=Lax` cookies, CSRF protection (`X-CSRF-Token` + `Origin`), session fixation & expiry protection, brute-force `429` lockout.
- Public scraping bounds (`25 URLs/job`, `2 MB` upload, `2` concurrent jobs, `1` concurrent Chromium browser, `15/60s` per-IP throttle, duplicate job block `409`, timeouts, error redaction, session job/output isolation `403`, synchronous SSRF check).
- `Dockerfile` hardened (`appuser`, `PORT`, `pip check` clean, no leaked secrets, Chromium `131.0.6778.33`, `HEALTHCHECK` healthy, `docker stop` graceful exit `0`) + `render.yaml` + **38/38 pytest passing** (`data/sent_posts.json` SHA256 intact).
