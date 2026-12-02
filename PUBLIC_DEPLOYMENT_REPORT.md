# ZDCURLCollector — Public Deployment Report

**Date:** 2026-12-02  
**Status:** Ready for controlled Render deployment once operator sets required runtime environment variables (`ACCESS_PASSWORD`, rotated API/bot credentials, persistent disk configuration).

---

## 1. Summary of Implemented Changes

| Component | File | Purpose |
|---|---|---|
| Auth & Session Core | `app/utils/security.py` | Salted `scrypt` verification of `ACCESS_PASSWORD`, constant-time `hmac.compare_digest`, in-memory server-side sessions (`zdc_session`), per-IP rate limiting & lockout, HTTPS detection, `require_api_auth` dependency |
| Login UI | `static/login.html` | Dark glassmorphic login page served at `GET /login`; submits `{password}` to `POST /api/auth/login` |
| Protected Dashboard UI | `static/index.html` | Removed `API_AUTH_TOKEN` / `#auth-bar` / `sessionStorage` token UI; added `🚪 Logout` button (`POST /api/auth/logout`) and cookie-backed `apiFetch()` redirecting to `/login` on `401` |
| API & Routing Gatekeeper | `app/main.py` | Public `GET/HEAD /health`; `GET /login`; `POST /api/auth/login`; `POST /api/auth/logout`; protected `GET /` (`303` -> `/login`); protected `GET /static/{asset_name}` (`401` except `login.html`); protected `GET /output/{filename}` and `POST /recent-posts` |
| Dynamic Port Binding | `run.py`, `Dockerfile` | Honors `PORT` env var (`${PORT:-8000}`), binds `0.0.0.0`, keeps `--workers 1`, preserves Playwright Chromium (`131.0.6778.33`) and non-root `appuser` |
| Env Documentation | `.env.example` | Documents `ACCESS_PASSWORD`, `COOKIE_SECURE`, `PORT`, `SESSION_TTL_SECONDS`, `LOGIN_MAX_ATTEMPTS`, `LOGIN_LOCKOUT_SECONDS`, and warns never to expose `API_AUTH_TOKEN` to browser JS |
| Automated Verification | `tests/test_auth_deployment.py`, `tests/test_regression_suite.py` | Expanded suite from 26 to 34 tests covering auth gating, cookie flags, lockout, logout invalidation, `/health`, and regression paths |

---

## 2. UptimeRobot Compatibility

- **Endpoint:** `GET /health` and `HEAD /health` (`app/main.py`)
- **Behavior:** Returns `HTTP 200` immediately with `{"status": "ok", "message": "Social Scraper API is running"}`.
- **Safety & Isolation:** Does not launch Playwright/Chromium, does not invoke any scraper, does not read/modify `data/sent_posts.json` or `sessions/`, and does not expose credentials or configuration flags.
- **Note on Uptime:** Periodic HTTP checks (5-minute interval) help detect downtime and keep lightweight services responsive when active, but **UptimeRobot does not guarantee uninterrupted uptime** (platform sleep policies, container restarts, memory pressure, and maintenance events on Render free/starter plans can still recycle the service).

---

## 3. Verification Results Observed

### A. Python Bytecode & Test Suite
- `python -m compileall -q app tests run.py` → exit code `0`
- `./venv/bin/pytest -v` → **34 passed, 0 failed** (`1.60s`), covering:
  - `tests/test_auth_deployment.py` (7 tests)
  - `tests/test_regression_suite.py` (27 tests including parametrized SSRF/URL validation cases)

### B. Docker Container Verification (Render `PORT` Simulation)
Built from `Dockerfile` (`python:3.12-slim-bookworm`, `requirements.lock.txt`, `PLAYWRIGHT_BROWSERS_PATH=/ms-playwright`, `USER appuser`) and run with `-e PORT=10000 -e ACCESS_PASSWORD=<test> -p 127.0.0.1:8017:10000`:
- Container user (`whoami`): `appuser`
- Container Playwright Chromium launch: `131.0.6778.33` (`✅ Playwright Chromium is available`)
- Uvicorn bind: `http://0.0.0.0:10000`
- Container `HEALTHCHECK`: `healthy` (`GET /health` `200 OK`)
- Live HTTP checks inside container:
  - `GET /health` -> `200`
  - `GET /` (unauthenticated, no redirect follow) -> `303` -> `/login`
  - `GET /api/auth/check` (unauthenticated) -> `401`
  - `POST /api/auth/login` (wrong password) -> `401`
  - `POST /api/auth/login` (valid password) -> `200`, `Set-Cookie` contains `HttpOnly`
  - `GET /api/auth/check` (authenticated cookie) -> `200`
  - `POST /api/auth/logout` -> `200`
  - `GET /api/auth/check` (post-logout) -> `401`
- Temporary container & image (`zdcurl_render_ctr`, `zdcurl_render_test`) were removed after verification.

### C. Production Data Integrity
- `data/sent_posts.json` SHA256 remained unchanged before and after all changes and tests:
  `fc5467c618328695a65f48bac50a4fc3a5bc8f8a4f4107441d162bf6651f3a8b`
