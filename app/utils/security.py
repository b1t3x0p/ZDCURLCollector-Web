"""
Shared-password authentication, server-side sessions, CSRF protection,
login and scrape rate limiting, error sanitization, and API authorization helpers.
"""

import hashlib
import hmac
import logging
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlparse

from fastapi import HTTPException, Request

logger = logging.getLogger(__name__)

SESSION_COOKIE_NAME = "zdc_session"
CSRF_COOKIE_NAME = "zdc_csrf"
ADMIN_OWNER_ID = "admin_api_token"
SESSION_TTL_SECONDS = int(os.getenv("SESSION_TTL_SECONDS", "43200"))  # 12 hours
MAX_SESSIONS = 500

LOGIN_MAX_ATTEMPTS = int(os.getenv("LOGIN_MAX_ATTEMPTS", "5"))
LOGIN_WINDOW_SECONDS = int(os.getenv("LOGIN_WINDOW_SECONDS", "300"))   # 5 minutes
LOGIN_LOCKOUT_SECONDS = int(os.getenv("LOGIN_LOCKOUT_SECONDS", "300"))  # 5 minutes

SCRAPE_RATE_LIMIT_MAX = int(os.getenv("SCRAPE_RATE_LIMIT_MAX", "15"))
SCRAPE_RATE_LIMIT_WINDOW = int(os.getenv("SCRAPE_RATE_LIMIT_WINDOW", "60"))

_SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}
_LOCK = threading.Lock()

_CREDENTIAL_URL_RE = re.compile(r"(https?|socks5|socks4)://[^/\s:@]+:[^/\s@]+@", re.IGNORECASE)
_APIFY_TOKEN_RE = re.compile(r"apify_api_[A-Za-z0-9]{8,}")
_TG_BOT_TOKEN_RE = re.compile(r"\b\d{7,12}:AA[A-Za-z0-9_-]{16,}\b")
_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-+/=]{8,}", re.IGNORECASE)


@dataclass
class _SessionRecord:
    session_id: str
    created_at: float
    expires_at: float
    client_ip: str
    csrf_token: str
    owner_id: str


# Server-side session store
_SESSIONS: dict[str, _SessionRecord] = {}

# Per-IP failed login tracking: ip -> {"failures": [timestamps], "locked_until": float}
_LOGIN_ATTEMPTS: dict[str, dict] = {}

# Per-IP sliding-window scrape request timestamps: ip -> [timestamps]
_SCRAPE_REQUESTS: dict[str, list[float]] = {}

# Process-local salt and scrypt digest cache for ACCESS_PASSWORD
_HASH_SALT = secrets.token_bytes(16)
_CACHED_RAW_MARKER: Optional[str] = None
_CACHED_PW_HASH: Optional[bytes] = None


def _derive_password_hash(password: str) -> bytes:
    return hashlib.scrypt(
        password.encode("utf-8"),
        salt=_HASH_SALT,
        n=16384,
        r=8,
        p=1,
        dklen=32,
    )


def _get_configured_password_hash() -> Optional[bytes]:
    """Read ACCESS_PASSWORD from environment and return its salted scrypt digest."""
    global _CACHED_RAW_MARKER, _CACHED_PW_HASH
    raw = os.getenv("ACCESS_PASSWORD", "")
    if not raw:
        return None
    with _LOCK:
        marker = hashlib.sha256(_HASH_SALT + raw.encode("utf-8")).hexdigest()
        if _CACHED_RAW_MARKER != marker or _CACHED_PW_HASH is None:
            _CACHED_PW_HASH = _derive_password_hash(raw)
            _CACHED_RAW_MARKER = marker
        return _CACHED_PW_HASH


def is_access_password_configured() -> bool:
    return bool(os.getenv("ACCESS_PASSWORD", ""))


def verify_access_password(candidate: str) -> bool:
    """Verify candidate password against hashed ACCESS_PASSWORD in constant time."""
    if not candidate:
        return False
    expected_hash = _get_configured_password_hash()
    if expected_hash is None:
        return False
    candidate_hash = _derive_password_hash(candidate)
    return hmac.compare_digest(candidate_hash, expected_hash)


def sanitize_error_message(msg: str, max_len: int = 240) -> str:
    """Scrub URL credentials, API tokens, and runtime secrets before exposing errors."""
    if not msg:
        return "Request failed"
    cleaned = str(msg)
    cleaned = _CREDENTIAL_URL_RE.sub(r"\1://[REDACTED]@", cleaned)
    cleaned = _APIFY_TOKEN_RE.sub("[REDACTED_APIFY_TOKEN]", cleaned)
    cleaned = _TG_BOT_TOKEN_RE.sub("[REDACTED_TELEGRAM_TOKEN]", cleaned)
    cleaned = _BEARER_RE.sub(r"\1[REDACTED]", cleaned)
    for env_key in ("ACCESS_PASSWORD", "API_AUTH_TOKEN", "APIFY_TOKEN", "TELEGRAM_BOT_TOKEN", "PROXY_PASSWORD", "PLAYWRIGHT_PROXY_PASSWORD"):
        secret_val = os.getenv(env_key, "").strip()
        if secret_val and len(secret_val) >= 4 and secret_val in cleaned:
            cleaned = cleaned.replace(secret_val, f"[REDACTED_{env_key}]")
    cleaned = " ".join(cleaned.split())
    if len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 3] + "..."
    return cleaned


def get_client_ip(request: Request) -> str:
    """Extract client IP, respecting proxy X-Forwarded-For when behind Render."""
    xff = request.headers.get("x-forwarded-for", "").strip()
    if xff:
        return xff.split(",")[0].strip() or "unknown"
    return request.client.host if request.client else "unknown"


def check_login_rate_limit(client_ip: str) -> Optional[int]:
    """Return remaining lockout seconds if client_ip is currently locked out, else None."""
    now = time.monotonic()
    with _LOCK:
        entry = _LOGIN_ATTEMPTS.get(client_ip)
        if not entry:
            return None
        locked_until = entry.get("locked_until", 0.0)
        if locked_until > now:
            return max(1, int(locked_until - now))
        cutoff = now - LOGIN_WINDOW_SECONDS
        entry["failures"] = [ts for ts in entry.get("failures", []) if ts >= cutoff]
        if not entry["failures"] and locked_until <= now:
            _LOGIN_ATTEMPTS.pop(client_ip, None)
        return None


def record_login_failure(client_ip: str) -> Optional[int]:
    """
    Record a failed login attempt for client_ip.
    Returns lockout seconds if threshold is reached, else None.
    """
    now = time.monotonic()
    cutoff = now - LOGIN_WINDOW_SECONDS
    with _LOCK:
        entry = _LOGIN_ATTEMPTS.setdefault(client_ip, {"failures": [], "locked_until": 0.0})
        failures = [ts for ts in entry["failures"] if ts >= cutoff]
        failures.append(now)
        entry["failures"] = failures
        if len(failures) >= LOGIN_MAX_ATTEMPTS:
            entry["locked_until"] = now + LOGIN_LOCKOUT_SECONDS
            entry["failures"] = []
            return LOGIN_LOCKOUT_SECONDS
        return None


def reset_login_failures(client_ip: str) -> None:
    with _LOCK:
        _LOGIN_ATTEMPTS.pop(client_ip, None)


def enforce_scrape_rate_limit(request: Request) -> None:
    """Enforce per-IP sliding-window throttling on public scraping endpoints."""
    client_ip = get_client_ip(request)
    now = time.monotonic()
    cutoff = now - SCRAPE_RATE_LIMIT_WINDOW
    with _LOCK:
        timestamps = [ts for ts in _SCRAPE_REQUESTS.get(client_ip, []) if ts >= cutoff]
        if len(timestamps) >= SCRAPE_RATE_LIMIT_MAX:
            oldest = timestamps[0]
            retry_after = max(1, int(SCRAPE_RATE_LIMIT_WINDOW - (now - oldest)))
            raise HTTPException(
                status_code=429,
                detail=f"Rate limit exceeded for scraping requests. Retry in {retry_after}s.",
                headers={"Retry-After": str(retry_after)},
            )
        timestamps.append(now)
        if len(_SCRAPE_REQUESTS) > 500:
            stale = [ip for ip, vals in _SCRAPE_REQUESTS.items() if not vals or vals[-1] < cutoff]
            for ip in stale:
                _SCRAPE_REQUESTS.pop(ip, None)
        _SCRAPE_REQUESTS[client_ip] = timestamps


def clear_all_auth_state() -> None:
    """Test helper to reset in-memory sessions, login attempts, and scrape rate-limit state."""
    with _LOCK:
        _SESSIONS.clear()
        _LOGIN_ATTEMPTS.clear()
        _SCRAPE_REQUESTS.clear()


def create_session(client_ip: str) -> str:
    """Create a cryptographically random server-side session and return its ID."""
    now = time.time()
    sid = secrets.token_urlsafe(32)
    csrf_token = secrets.token_urlsafe(24)
    owner_id = hashlib.sha256(sid.encode("utf-8")).hexdigest()[:16]
    with _LOCK:
        expired = [k for k, v in _SESSIONS.items() if v.expires_at <= now]
        for k in expired:
            _SESSIONS.pop(k, None)
        if len(_SESSIONS) >= MAX_SESSIONS:
            oldest_key = min(_SESSIONS, key=lambda k: _SESSIONS[k].created_at)
            _SESSIONS.pop(oldest_key, None)
        _SESSIONS[sid] = _SessionRecord(
            session_id=sid,
            created_at=now,
            expires_at=now + SESSION_TTL_SECONDS,
            client_ip=client_ip,
            csrf_token=csrf_token,
            owner_id=owner_id,
        )
    return sid


def get_valid_session(session_id: Optional[str]) -> Optional[_SessionRecord]:
    if not session_id:
        return None
    now = time.time()
    with _LOCK:
        rec = _SESSIONS.get(session_id)
        if not rec:
            return None
        if rec.expires_at <= now:
            _SESSIONS.pop(session_id, None)
            return None
        return rec


def invalidate_session(session_id: Optional[str]) -> None:
    if not session_id:
        return
    with _LOCK:
        _SESSIONS.pop(session_id, None)


def is_request_https(request: Request) -> bool:
    if os.getenv("COOKIE_SECURE", "").strip().lower() == "true":
        return True
    if request.url.scheme.lower() == "https":
        return True
    xfp = request.headers.get("x-forwarded-proto", "").strip().lower()
    return xfp == "https"


def get_allowed_origins() -> list[str]:
    raw = os.getenv("ALLOWED_ORIGINS", "").strip()
    origins = [o.strip().rstrip("/") for o in raw.split(",") if o.strip()] if raw else [
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    ]
    render_url = os.getenv("RENDER_EXTERNAL_URL", "").strip().rstrip("/")
    if render_url and render_url not in origins:
        origins.append(render_url)
    return origins


def _extract_token(request: Request) -> str:
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    api_key = request.headers.get("x-api-key", "").strip()
    if api_key:
        return api_key
    return ""


def _is_valid_api_token(request: Request) -> bool:
    expected_api_token = os.getenv("API_AUTH_TOKEN", "").strip()
    if not expected_api_token:
        return False
    provided = _extract_token(request)
    return bool(provided and hmac.compare_digest(provided, expected_api_token))


def _is_same_origin(request: Request, header_origin: str) -> bool:
    cleaned = header_origin.strip().rstrip("/")
    if not cleaned:
        return False
    if cleaned in get_allowed_origins():
        return True
    parsed_origin = urlparse(cleaned)
    origin_host = parsed_origin.netloc.lower()
    req_host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc or "").split(",")[0].strip().lower()
    if not origin_host or not req_host:
        return False
    expected_scheme = "https" if (request.url.scheme.lower() == "https" or request.headers.get("x-forwarded-proto", "").strip().lower() == "https") else "http"
    return origin_host == req_host and parsed_origin.scheme.lower() == expected_scheme


def verify_csrf(request: Request, session: _SessionRecord) -> None:
    """Enforce same-origin & session-bound CSRF token on state-changing cookie requests."""
    if request.method.upper() in _SAFE_METHODS:
        return

    origin = request.headers.get("origin", "").strip()
    if origin and not _is_same_origin(request, origin):
        raise HTTPException(status_code=403, detail="Cross-origin request blocked")

    referer = request.headers.get("referer", "").strip()
    if not origin and referer:
        parsed_ref = urlparse(referer)
        ref_origin = f"{parsed_ref.scheme}://{parsed_ref.netloc}" if parsed_ref.scheme and parsed_ref.netloc else ""
        if ref_origin and not _is_same_origin(request, ref_origin):
            raise HTTPException(status_code=403, detail="Cross-origin referer blocked")

    header_token = request.headers.get("x-csrf-token", "").strip()
    if not header_token or not hmac.compare_digest(header_token, session.csrf_token):
        raise HTTPException(status_code=403, detail="Invalid or missing CSRF token")


def get_authenticated_session(request: Request) -> Optional[_SessionRecord]:
    sid = request.cookies.get(SESSION_COOKIE_NAME)
    return get_valid_session(sid)


def is_authenticated_request(request: Request) -> bool:
    """Return True if request carries a valid server-side session cookie or valid API_AUTH_TOKEN."""
    if get_authenticated_session(request) is not None:
        return True
    return _is_valid_api_token(request)


async def require_api_auth(request: Request) -> str:
    """
    Enforce authentication & CSRF protection on protected endpoints.
    Returns caller owner_id ('admin_api_token' for API token callers, or session owner_id).
    """
    if _is_valid_api_token(request):
        return ADMIN_OWNER_ID

    session = get_authenticated_session(request)
    if session is None:
        raise HTTPException(status_code=401, detail="Authentication required")

    verify_csrf(request, session)
    return session.owner_id
