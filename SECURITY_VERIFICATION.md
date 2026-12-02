# ZDCURLCollector — Security Verification Report

**Date:** 2026-12-02  
**Scope:** Authentication, CSRF, public scraping abuse controls, SSRF, secret isolation, and container hardening.

---

## Security Control Matrix

| Security Control | Classification | Implementation & Verification |
|---|---|---|
| Shared password from `ACCESS_PASSWORD` env var | **VERIFIED** | Read exclusively from `os.getenv("ACCESS_PASSWORD", "")`; never hardcoded in Python, JS, HTML, `Dockerfile`, or Git. |
| Salted `scrypt` password hashing + constant-time compare | **FIXED & VERIFIED** | `hashlib.scrypt(n=16384, r=8, p=1, dklen=32)` with random 16-byte salt + `hmac.compare_digest()`. |
| Fail-closed login when `ACCESS_PASSWORD` unset | **VERIFIED** | `POST /api/auth/login` returns `HTTP 503`; tested in `test_unset_access_password_fails_closed`. |
| Server-side session security & expiration | **FIXED & VERIFIED** | 32-byte `secrets.token_urlsafe`, 12h TTL (`SESSION_TTL_SECONDS=43200`), capped at 500 sessions; verified expiration invalidation & post-logout replay rejection (`401`). |
| Session fixation protection | **FIXED & VERIFIED** | `login()` explicitly invalidates any pre-existing `zdc_session` cookie before issuing a new session ID. |
| `HttpOnly`, `Secure`, `SameSite=Lax` cookies | **VERIFIED** | Tested over HTTPS proxy (`X-Forwarded-Proto: https`) in both pytest and live Docker container (`COOKIE_SECURE=true`). |
| CSRF protection on state-changing requests | **FIXED & VERIFIED** | `verify_csrf()` validates `X-CSRF-Token` matching `_SessionRecord.csrf_token` + checks `Origin`/`Referer` on cookie sessions (including `POST /api/auth/logout`); blocks forged/missing tokens with `HTTP 403`. |
| Login brute-force rate limiting & lockout | **VERIFIED** | 5 failures within 300s lock out per IP for 300s (`HTTP 429` + `Retry-After`), blocking even valid passwords from the locked IP during cooldown. |
| Public endpoint separation | **VERIFIED** | Only `/health`, `/login`, `/static/login.html`, `/api/auth/login`, `/api/auth/logout` are reachable pre-auth; `/`, `/static/*`, `/output/*`, `/recent-posts`, and `/api/*` reject unauthenticated calls. |
| Per-IP scrape throttling & job concurrency limits | **FIXED & VERIFIED** | Sliding-window rate limit (`15 req / 60s`), `MAX_CONCURRENT_JOBS=2`, `MAX_CONCURRENT_BROWSERS=1` semaphore, duplicate active job block (`409`), upload cap (`2 MB`), URL cap (`25 URLs/job`). |
| SSRF / URL allowlist validation | **FIXED & VERIFIED** | Strictly allows official hosts (`instagram.com`, `youtube.com`, `youtu.be`, `facebook.com`, `linkedin.com`, `pinterest.*`, `pin.it`) and enforces `detect_platform()` synchronously across `/recent-posts`, `/api/scrape-and-post`, `/api/upload-and-post`, and `/api/extension/submit`. |
| Job ownership & output report isolation | **FIXED & VERIFIED** | Sessions receive derived `owner_id` (`sha256(sid)[:16]`); different sessions are blocked (`HTTP 403`) from inspecting another user's `/api/status/{run_id}` or downloading `/output/{filename}`. |
| No frontend secrets / no debug leakage | **VERIFIED** | `static/index.html` and `static/login.html` contain zero references to `API_AUTH_TOKEN` or `ACCESS_PASSWORD`; `sanitize_error_message()` redacts proxy `user:pass@`, Apify, and Telegram tokens from error strings; security headers (`X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`) active. |
| Container secret & non-root isolation | **VERIFIED** | `.dockerignore` blocks `.env`, `sessions/`, `data/`, `logs/`, `backups/`; live container scan showed `[]` env/log files and `whoami=appuser`. |
| Prior exposed credential rotation | **REQUIRES MY ACTION** | `TELEGRAM_BOT_TOKEN` and `APIFY_TOKEN` from pre-Phase-3 logs must be rotated in Render/local `.env` before live exposure. |
