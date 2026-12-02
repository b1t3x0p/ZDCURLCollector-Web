# ZDCURLCollector — Authentication Security Report

**Date:** 2026-12-02  
**Auth Model:** Fail-closed shared-password server-side session authentication (`ACCESS_PASSWORD`) + optional headless administrative API token (`API_AUTH_TOKEN`).

---

## 1. Password Handling & Cryptographic Verification

- **Source of Truth:** `ACCESS_PASSWORD` is read solely from `os.getenv("ACCESS_PASSWORD", "")` inside `app/utils/security.py`. No password exists in Python, HTML, JavaScript, `Dockerfile`, or Git-tracked config.
- **Salted Key Derivation:** Passwords are hashed using `hashlib.scrypt(n=16384, r=8, p=1, dklen=32)` with a process-local 16-byte cryptographic random salt (`secrets.token_bytes(16)`), cached against a SHA-256 `(salt + password)` marker.
- **Constant-Time Verification:** Candidate passwords are scrypt-derived and compared via `hmac.compare_digest()`.
- **Fail-Closed Startup / Login Behavior:** If `ACCESS_PASSWORD` is unset or empty, `POST /api/auth/login` returns `HTTP 503` and the dashboard/API remain locked.

---

## 2. Session & Cookie Security

- **Opaque Server-Side Session Store:** `_SESSIONS` stores `secrets.token_urlsafe(32)` IDs mapped to `_SessionRecord` (`created_at`, `expires_at`, `client_ip`) capped at `MAX_SESSIONS = 500` with automatic eviction of expired sessions and default TTL `SESSION_TTL_SECONDS = 43200` (12h).
- **Cookie Attributes (`Set-Cookie: zdc_session=...`):**
  - `HttpOnly` (`True`) — prevents `document.cookie` JavaScript access.
  - `SameSite=Lax` — mitigates cross-site CSRF on state-changing requests.
  - `Secure` (`True` when `COOKIE_SECURE=true`, `request.url.scheme == "https"`, or `X-Forwarded-Proto: https`) — enforced over HTTPS on Render.
- **Immediate Logout Invalidation:** `POST /api/auth/logout` deletes `zdc_session` from server-side `_SESSIONS` under lock and clears the browser cookie, rejecting any subsequent replay of the old cookie with `401`/`303`.

---

## 3. Brute-Force Protection & Rate Limiting

- Per-IP tracking (`get_client_ip(request)` honors the first IP in `X-Forwarded-For` behind Render's proxy).
- Default threshold: `LOGIN_MAX_ATTEMPTS = 5` failures inside `LOGIN_WINDOW_SECONDS = 300` triggers a `LOGIN_LOCKOUT_SECONDS = 300` lockout.
- Locked clients receive `HTTP 429` with a `Retry-After` header even if they subsequently send the valid password during the lockout window.

---

## 4. Access Control & Secret Isolation

| Route | Auth Requirement | Unauthenticated Behavior |
|---|---|---|
| `GET` / `HEAD /health` | Public | `200` minimal status JSON (no config or secrets) |
| `GET /login`, `GET /static/login.html` | Public | `200` login page (redirects `303 -> /` if already logged in) |
| `POST /api/auth/login` | Public (rate-limited) | `401` / `429` / `503` |
| `POST /api/auth/logout` | Public | Clears cookie / invalidates session |
| `GET /` | Required | `303` redirect to `/login` |
| `GET /static/{asset_name}` | Required (`index.html`, etc.) | `401 Unauthorized` |
| `/output/{filename}` | Required | `401 Unauthorized` |
| `POST /recent-posts` | Required | `401 Unauthorized` |
| `/api/auth/check`, `/api/status/{run_id}`, `/api/scrape-and-post`, `/api/upload-and-post`, `/api/extension/submit` | Required | `401 Unauthorized` |

- **No Browser Exposure of Secrets:** `static/index.html` and `static/login.html` contain zero references to `API_AUTH_TOKEN`, `zdc_api_token`, or `ACCESS_PASSWORD`. Users authenticate exclusively with the shared password; `API_AUTH_TOKEN` remains server-side for trusted automated clients only.
- **Single-Worker Requirement:** Because `_SESSIONS`, `_LOGIN_ATTEMPTS`, and `active_runs` reside in process memory, `Dockerfile` enforces `--workers 1`.
