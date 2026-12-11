"""
Non-Destructive Integration Health Checks & Per-Platform Telemetry Tracker.
Reports explicit operational states:
  CONNECTED, DISCONNECTED, AUTHENTICATION_FAILED, RUNNING, SUCCEEDED, FAILED, NOT_TESTED
Never exposes secrets or sends test posts/messages during health checks.
"""

import threading
import time
from datetime import datetime, timezone
from typing import Any, Optional

import httpx

from app.utils.config import get_apify_tokens, get_integration_inventory, get_telegram_config
from app.utils.security import sanitize_error_message

_TELEMETRY_LOCK = threading.Lock()

_PLATFORM_STATS: dict[str, dict[str, Any]] = {
    plat: {
        "status": "NOT_TESTED",
        "last_run_at": None,
        "last_error": None,
        "collected_count": 0,
        "published_count": 0,
        "failed_count": 0,
    }
    for plat in ("instagram", "facebook", "youtube", "pinterest", "linkedin")
}

_LIVE_CACHE: dict[str, dict[str, Any]] = {}


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def clear_health_telemetry() -> None:
    """Reset runtime telemetry counters cleanly (for tests)."""
    with _TELEMETRY_LOCK:
        _LIVE_CACHE.clear()
        for plat in _PLATFORM_STATS:
            _PLATFORM_STATS[plat] = {
                "status": "NOT_TESTED",
                "last_run_at": None,
                "last_error": None,
                "collected_count": 0,
                "published_count": 0,
                "failed_count": 0,
            }


def record_platform_run_stats(
    platform: str,
    status: str,
    collected: int = 0,
    published: int = 0,
    failed: int = 0,
    error: Optional[str] = None,
) -> None:
    """Update thread-safe telemetry after a platform scrape/publish attempt."""
    plat = (platform or "").lower()
    if plat not in _PLATFORM_STATS:
        return
    with _TELEMETRY_LOCK:
        entry = _PLATFORM_STATS[plat]
        entry["status"] = status
        entry["last_run_at"] = _now_iso()
        entry["last_error"] = sanitize_error_message(error) if error else None
        entry["collected_count"] += max(0, int(collected))
        entry["published_count"] += max(0, int(published))
        entry["failed_count"] += max(0, int(failed))


async def _probe_telegram_readonly() -> dict[str, Any]:
    tg = get_telegram_config()
    if not tg["bot_token"] or not tg["channel_id"]:
        return {
            "status": "DISCONNECTED",
            "auth_status": "missing",
            "detail": "TELEGRAM_BOT_TOKEN or TELEGRAM_CHANNEL_ID not configured",
            "checked_at": _now_iso(),
        }
    try:
        from telegram import Bot
        from telegram.request import HTTPXRequest

        request = HTTPXRequest(connect_timeout=10.0, read_timeout=15.0)
        async with Bot(token=tg["bot_token"], request=request) as bot:
            me = await bot.get_me()
        return {
            "status": "CONNECTED",
            "auth_status": "valid",
            "detail": f"Bot @{me.username} verified via read-only getMe",
            "checked_at": _now_iso(),
        }
    except Exception as e:
        safe = sanitize_error_message(str(e))
        lower = safe.lower()
        if "unauthorized" in lower or "401" in lower or "invalid token" in lower:
            status = "AUTHENTICATION_FAILED"
            auth = "invalid"
        else:
            status = "DISCONNECTED"
            auth = "not_verified"
        return {
            "status": status,
            "auth_status": auth,
            "detail": safe,
            "checked_at": _now_iso(),
        }


async def _probe_apify_readonly() -> dict[str, Any]:
    tokens = get_apify_tokens()
    if not tokens:
        return {
            "status": "DISCONNECTED",
            "auth_status": "missing",
            "valid_tokens": 0,
            "total_tokens": 0,
            "detail": "No Apify tokens configured",
            "checked_at": _now_iso(),
        }

    valid = 0
    invalid = 0
    last_err = ""
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            for token in tokens:
                try:
                    resp = await client.get(
                        "https://api.apify.com/v2/users/me",
                        headers={"Authorization": f"Bearer {token}"},
                    )
                    if resp.status_code == 200:
                        valid += 1
                    elif resp.status_code in (401, 403):
                        invalid += 1
                        last_err = f"HTTP {resp.status_code} invalid/unauthorized token"
                    else:
                        last_err = f"HTTP {resp.status_code}"
                except Exception as req_err:
                    last_err = sanitize_error_message(str(req_err))
    except Exception as outer_err:
        last_err = sanitize_error_message(str(outer_err))

    if valid > 0:
        return {
            "status": "CONNECTED",
            "auth_status": "valid",
            "valid_tokens": valid,
            "total_tokens": len(tokens),
            "detail": f"{valid}/{len(tokens)} Apify token(s) active",
            "checked_at": _now_iso(),
        }
    if invalid == len(tokens):
        return {
            "status": "AUTHENTICATION_FAILED",
            "auth_status": "invalid",
            "valid_tokens": 0,
            "total_tokens": len(tokens),
            "detail": last_err or "All configured Apify tokens rejected",
            "checked_at": _now_iso(),
        }
    return {
        "status": "DISCONNECTED",
        "auth_status": "not_verified",
        "valid_tokens": 0,
        "total_tokens": len(tokens),
        "detail": last_err or "Apify connection check failed",
        "checked_at": _now_iso(),
    }


async def run_integration_health_checks(live: bool = False) -> dict[str, Any]:
    """
    Build a secret-free status snapshot for all integrations and platforms.
    If live=True, runs read-only non-destructive checks against Telegram getMe and Apify /users/me.
    """
    inventory = get_integration_inventory()

    if live:
        tg_probe = await _probe_telegram_readonly()
        apify_probe = await _probe_apify_readonly()
        with _TELEMETRY_LOCK:
            _LIVE_CACHE["telegram"] = tg_probe
            _LIVE_CACHE["apify"] = apify_probe

    with _TELEMETRY_LOCK:
        tg_cached = dict(_LIVE_CACHE.get("telegram") or {})
        apify_cached = dict(_LIVE_CACHE.get("apify") or {})
        platform_stats = {k: dict(v) for k, v in _PLATFORM_STATS.items()}

    if not tg_cached:
        tg_ok = inventory["telegram"]["configured"]
        tg_cached = {
            "status": "NOT_TESTED" if tg_ok else "DISCONNECTED",
            "auth_status": "not_verified" if tg_ok else "missing",
            "detail": "Configured (run live check to verify)" if tg_ok else "Missing Telegram config",
            "checked_at": None,
        }

    if not apify_cached:
        apify_cnt = inventory["apify"]["token_count"]
        apify_cached = {
            "status": "NOT_TESTED" if apify_cnt > 0 else "DISCONNECTED",
            "auth_status": "not_verified" if apify_cnt > 0 else "missing",
            "valid_tokens": 0,
            "total_tokens": apify_cnt,
            "detail": f"{apify_cnt} token(s) configured (run live check)" if apify_cnt else "No Apify tokens configured",
            "checked_at": None,
        }

    platforms: dict[str, dict[str, Any]] = {}
    for plat, stats in platform_stats.items():
        inv = inventory[plat]
        auth_ok = inv.get("configured", False)
        run_status = stats["status"]
        if run_status == "NOT_TESTED" and not auth_ok:
            run_status = "DISCONNECTED"
        platforms[plat] = {
            "configured": auth_ok,
            "has_session_or_cookie": inv.get("has_disk_or_env_session", False),
            "status": run_status,
            "last_run_at": stats["last_run_at"],
            "last_error": stats["last_error"],
            "collected_count": stats["collected_count"],
            "published_count": stats["published_count"],
            "failed_count": stats["failed_count"],
        }

    return {
        "checked_at": _now_iso(),
        "live_checked": live,
        "auth": {
            "configured": inventory["auth"]["configured"],
            "missing_vars": inventory["auth"]["missing_vars"],
            "status": "CONNECTED" if inventory["auth"]["configured"] else "DISCONNECTED",
        },
        "telegram": tg_cached,
        "apify": apify_cached,
        "render": {
            "configured": inventory["render"]["configured"],
            "missing_vars": inventory["render"]["missing_vars"],
        },
        "proxy": inventory["proxy"],
        "smtp": {
            "configured": inventory["smtp"]["configured"],
            "has_https_relay": inventory["smtp"].get("has_https_relay", False),
            "status": "CONNECTED" if inventory["smtp"]["configured"] else "DISCONNECTED",
            "missing_vars": inventory["smtp"]["missing_vars"],
        },
        "daily_automation": inventory["daily_automation"],
        "platforms": platforms,
    }
