"""
Centralized Global Configuration & Integration Inventory Layer.
Single authoritative source for reading runtime environment settings,
credential presence, scraping limits, and sanitized integration metadata.
Never logs, prints, or returns secret values.
"""

import base64
import gzip
import os
import re
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

# Load local .env if present outside pytest (never overrides Render env vars or pytest fixtures)
if not os.getenv("PYTEST_CURRENT_TEST"):
    load_dotenv(override=False)

_NUMBERED_APIFY_RE = re.compile(r"^APIFY_TOKEN_(\d+)$")


def get_env_str(key: str, default: str = "") -> str:
    return os.getenv(key, default).strip()


def get_env_int(key: str, default: int, min_value: int = 0) -> int:
    raw = os.getenv(key, "").strip()
    if not raw:
        return default
    try:
        return max(min_value, int(raw))
    except ValueError:
        return default


def get_env_bool(key: str, default: bool = False) -> bool:
    raw = os.getenv(key, "").strip().lower()
    if not raw:
        return default
    return raw in ("1", "true", "yes", "on")


def get_apify_tokens(*preferred_env_keys: str) -> list[str]:
    """
    Collect unique non-empty Apify tokens across:
      1. Caller-preferred env vars (e.g. APIFY_LINKEDIN_TOKEN, APIFY_INSTAGRAM_TOKEN)
      2. Comma-separated APIFY_TOKENS
      3. APIFY_TOKEN, numerically ordered APIFY_TOKEN_<N> (2, 3, 4, ...), and APIFY_TOKEN_BACKUP
    """
    tokens: list[str] = []
    seen: set[str] = set()

    def _add(val: str) -> None:
        cleaned = (val or "").strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            tokens.append(cleaned)

    for key in preferred_env_keys:
        _add(os.getenv(key, ""))

    raw_pool = os.getenv("APIFY_TOKENS", "")
    if raw_pool:
        for part in raw_pool.split(","):
            _add(part)

    _add(os.getenv("APIFY_TOKEN", ""))

    numbered_keys: list[tuple[int, str]] = []
    for k in os.environ:
        m = _NUMBERED_APIFY_RE.match(k)
        if m:
            numbered_keys.append((int(m.group(1)), k))
    for _, key in sorted(numbered_keys):
        _add(os.getenv(key, ""))

    _add(os.getenv("APIFY_TOKEN_BACKUP", ""))
    return tokens


def get_apify_token_var_names() -> list[str]:
    """Return configured Apify env var names (never token values)."""
    names: list[str] = []
    candidates = ["APIFY_TOKEN"]
    numbered = []
    for k in os.environ:
        m = _NUMBERED_APIFY_RE.match(k)
        if m:
            numbered.append((int(m.group(1)), k))
    candidates.extend(k for _, k in sorted(numbered))
    candidates.extend(["APIFY_TOKEN_BACKUP", "APIFY_TOKENS", "APIFY_LINKEDIN_TOKEN", "APIFY_INSTAGRAM_TOKEN"])
    for key in candidates:
        if get_env_str(key) and key not in names:
            names.append(key)
    return names


def get_telegram_config() -> dict[str, str]:
    return {
        "bot_token": get_env_str("TELEGRAM_BOT_TOKEN"),
        "channel_id": get_env_str("TELEGRAM_CHANNEL_ID"),
        "admin_user_id": get_env_str("TELEGRAM_ADMIN_USER_ID"),
    }


def get_proxy_config() -> dict[str, Any]:
    live_file = Path("proxy/proxies_live1.txt")
    tg_file = Path("proxy/working_tg_proxies.txt")
    return {
        "proxy_server": get_env_str("PROXY_SERVER"),
        "username": get_env_str("PLAYWRIGHT_PROXY_USERNAME") or get_env_str("PROXY_USERNAME"),
        "password": get_env_str("PLAYWRIGHT_PROXY_PASSWORD") or get_env_str("PROXY_PASSWORD"),
        "has_proxy_list": live_file.exists(),
        "has_tg_proxy_list": tg_file.exists(),
    }


def get_scraping_limits() -> dict[str, int]:
    return {
        "max_upload_bytes": get_env_int("MAX_UPLOAD_BYTES", 2 * 1024 * 1024, 1024),
        "max_urls_per_job": get_env_int("MAX_URLS_PER_JOB", 500, 1),
        "max_concurrent_jobs": get_env_int("MAX_CONCURRENT_JOBS", 2, 1),
        "max_concurrent_browsers": get_env_int("MAX_CONCURRENT_BROWSERS", 1, 1),
        "scrape_url_timeout_seconds": get_env_int("SCRAPE_URL_TIMEOUT_SECONDS", 120, 5),
        "job_timeout_seconds": get_env_int("JOB_TIMEOUT_SECONDS", 10800, 10),
        "scrape_rate_limit_max": get_env_int("SCRAPE_RATE_LIMIT_MAX", 15, 1),
        "scrape_rate_limit_window": get_env_int("SCRAPE_RATE_LIMIT_WINDOW", 60, 1),
    }


def get_smtp_config() -> dict[str, Any]:
    """Return email delivery configuration (SMTP or HTTPS webhook/Resend; never logs secrets)."""
    host = get_env_str("SMTP_HOST", "smtp.gmail.com")
    username = get_env_str("SMTP_USERNAME")
    raw_password = os.getenv("SMTP_PASSWORD", "")
    # Gmail App Passwords are often copied with spaces ("xxxx xxxx xxxx xxxx").
    password = "".join(raw_password.split()) if "gmail" in host.lower() else raw_password.strip()
    sender = get_env_str("SMTP_FROM") or username
    raw_to = get_env_str("EMAIL_TO") or username
    recipients = [addr.strip() for addr in raw_to.split(",") if addr.strip()]
    webhook_url = get_env_str("MAIL_WEBHOOK_URL")
    webhook_secret = get_env_str("MAIL_WEBHOOK_SECRET")
    resend_api_key = get_env_str("RESEND_API_KEY")
    smtp_ok = bool(host and username and password and recipients)
    https_ok = bool(recipients and (webhook_url or resend_api_key))
    return {
        "host": host,
        "port": get_env_int("SMTP_PORT", 587, 1),
        "username": username,
        "password": password,
        "from_addr": sender,
        "recipients": recipients,
        "webhook_url": webhook_url,
        "webhook_secret": webhook_secret,
        "resend_api_key": resend_api_key,
        "configured": smtp_ok or https_ok,
        "has_https_relay": bool(webhook_url or resend_api_key),
    }


def get_daily_links_text() -> tuple[str, str]:
    """
    Locate daily brand/platform links text from persisted override, local AllPlatFormLinks.txt,
    or LINKS_FILE_B64 cloud environment variable (supports raw or gzipped base64).
    Returns (content_text, source_label).
    """
    override_path = Path(get_env_str("DAILY_LINKS_PATH", "./data/daily_links.txt"))
    local_master = Path("AllPlatFormLinks.txt")
    for candidate, label in ((override_path, "daily_links_file"), (local_master, "AllPlatFormLinks.txt")):
        if candidate.is_file():
            text = candidate.read_text(encoding="utf-8", errors="ignore")
            if text.strip():
                return text, label

    raw_b64 = get_env_str("LINKS_FILE_B64")
    if raw_b64:
        try:
            raw_bytes = base64.b64decode(raw_b64.encode("ascii"), validate=True)
            if raw_bytes.startswith(b"\x1f\x8b"):
                raw_bytes = gzip.decompress(raw_bytes)
            text = raw_bytes.decode("utf-8", errors="ignore")
            if text.strip():
                return text, "LINKS_FILE_B64"
        except Exception:
            return "", "LINKS_FILE_B64_INVALID"
    return "", "missing"


def get_integration_inventory() -> dict[str, dict[str, Any]]:
    """
    Build a complete secret-free configuration inventory across all integrations.
    Returns only variable names, booleans, and status categories—never values.
    """
    from app.utils.session_manager import has_persistent_profiles, session_exists

    tg = get_telegram_config()
    apify_vars = get_apify_token_var_names()
    proxy = get_proxy_config()

    inventory: dict[str, dict[str, Any]] = {
        "auth": {
            "configured": bool(get_env_str("ACCESS_PASSWORD")),
            "present_vars": [
                k for k in ("ACCESS_PASSWORD", "API_AUTH_TOKEN", "COOKIE_SECURE") if get_env_str(k)
            ],
            "missing_vars": [
                k for k in ("ACCESS_PASSWORD", "API_AUTH_TOKEN") if not get_env_str(k)
            ],
        },
        "telegram": {
            "configured": bool(tg["bot_token"] and tg["channel_id"]),
            "present_vars": [
                k
                for k, val in (
                    ("TELEGRAM_BOT_TOKEN", tg["bot_token"]),
                    ("TELEGRAM_CHANNEL_ID", tg["channel_id"]),
                    ("TELEGRAM_ADMIN_USER_ID", tg["admin_user_id"]),
                )
                if val
            ],
            "missing_vars": [
                k
                for k, val in (
                    ("TELEGRAM_BOT_TOKEN", tg["bot_token"]),
                    ("TELEGRAM_CHANNEL_ID", tg["channel_id"]),
                )
                if not val
            ],
        },
        "apify": {
            "configured": len(apify_vars) > 0,
            "present_vars": apify_vars,
            "token_count": len(get_apify_tokens()),
            "missing_vars": [] if apify_vars else ["APIFY_TOKEN"],
        },
        "instagram": {
            "configured": session_exists("instagram") or has_persistent_profiles("instagram") or bool(apify_vars),
            "has_disk_or_env_session": session_exists("instagram") or has_persistent_profiles("instagram"),
            "has_apify_fallback": len(apify_vars) > 0,
        },
        "facebook": {
            "configured": len(apify_vars) > 0 or session_exists("facebook") or has_persistent_profiles("facebook"),
            "has_apify_primary": len(apify_vars) > 0,
            "has_disk_or_env_session": session_exists("facebook") or has_persistent_profiles("facebook"),
        },
        "linkedin": {
            "configured": session_exists("linkedin") or has_persistent_profiles("linkedin") or len(apify_vars) > 0,
            "has_disk_or_env_session": session_exists("linkedin") or has_persistent_profiles("linkedin"),
            "has_apify_fallback": len(apify_vars) > 0,
        },
        "pinterest": {
            "configured": True,  # Public RSS + Playwright supported without mandatory credentials
            "has_disk_or_env_session": session_exists("pinterest") or has_persistent_profiles("pinterest"),
        },
        "youtube": {
            "configured": True,  # yt-dlp public channel scraping requires no API key
        },
        "proxy": {
            "configured": bool(proxy["proxy_server"] or proxy["has_proxy_list"] or proxy["has_tg_proxy_list"]),
            "has_env_proxy": bool(proxy["proxy_server"]),
            "has_proxy_auth": bool(proxy["username"] and proxy["password"]),
            "has_proxy_list": proxy["has_proxy_list"],
            "has_tg_proxy_list": proxy["has_tg_proxy_list"],
        },
        "render": {
            "configured": bool(get_env_str("RENDER_API_KEY") or get_env_str("RENDER_EXTERNAL_URL")),
            "present_vars": [
                k for k in ("RENDER_API_KEY", "RENDER_EXTERNAL_URL", "PORT") if get_env_str(k)
            ],
            "missing_vars": [] if get_env_str("RENDER_API_KEY") else ["RENDER_API_KEY"],
        },
        "smtp": {
            "configured": bool(get_smtp_config()["configured"]),
            "has_https_relay": bool(get_smtp_config()["has_https_relay"]),
            "present_vars": [
                k
                for k in (
                    "SMTP_HOST",
                    "SMTP_PORT",
                    "SMTP_USERNAME",
                    "SMTP_PASSWORD",
                    "EMAIL_TO",
                    "MAIL_WEBHOOK_URL",
                    "RESEND_API_KEY",
                )
                if get_env_str(k)
            ],
            "missing_vars": [
                k for k in ("SMTP_USERNAME", "SMTP_PASSWORD") if not get_env_str(k)
            ]
            if not get_smtp_config()["has_https_relay"]
            else [],
        },
        "daily_automation": {
            "configured": bool(get_daily_links_text()[0]) and bool(get_smtp_config()["configured"]),
            "links_source": get_daily_links_text()[1],
            "send_telegram": get_env_bool("DAILY_EMAIL_SEND_TELEGRAM", True),
        },
    }
    return inventory
