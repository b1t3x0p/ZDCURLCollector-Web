"""
Playwright Session/Cookie Manager
Saves and loads browser cookies for Facebook, LinkedIn, Pinterest
"""

import base64
import json
import logging
import os
import threading
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

SESSIONS_DIR = Path(os.getenv("SESSIONS_DIR", "./sessions"))

_COOKIE_DOMAINS = {
    "linkedin": ".linkedin.com",
    "instagram": ".instagram.com",
    "pinterest": ".pinterest.com",
    "facebook": ".facebook.com",
}


def _normalize_cookies(cookies: list[dict], platform: str) -> list[dict]:
    """Ensure cookies conform to Playwright add_cookies() schema."""
    default_domain = _COOKIE_DOMAINS.get(platform, f".{platform}.com")
    normalized: list[dict] = []
    for c in cookies:
        if not isinstance(c, dict) or not c.get("name") or c.get("value") is None:
            continue
        raw_ss = str(c.get("sameSite") or ("None" if platform == "linkedin" else "Lax")).lower()
        same_site = {"strict": "Strict", "lax": "Lax", "none": "None"}.get(raw_ss, "Lax")
        domain = str(c.get("domain") or default_domain)
        if not domain.startswith(".") and not domain.startswith("http"):
            if domain.count(".") == 1:
                domain = "." + domain
        cookie_obj = {
            "name": str(c["name"]),
            "value": str(c["value"]),
            "domain": domain,
            "path": str(c.get("path") or "/"),
            "httpOnly": bool(c.get("httpOnly", False)),
            "secure": bool(c.get("secure", True)),
            "sameSite": same_site,
        }
        if c.get("expires") not in (None, -1):
            try:
                cookie_obj["expires"] = float(c["expires"])
            except (TypeError, ValueError):
                pass
        normalized.append(cookie_obj)
    return normalized


def _load_env_session(platform: str) -> Optional[dict]:
    """Load optional cloud session JSON/cookies from environment variables without disk writes."""
    b64_key = f"{platform.upper()}_SESSION_B64"
    raw_b64 = os.getenv(b64_key, "").strip()
    if raw_b64:
        try:
            decoded = base64.b64decode(raw_b64).decode("utf-8")
            parsed = json.loads(decoded)
            if isinstance(parsed, dict) and isinstance(parsed.get("cookies"), list):
                return {
                    "cookies": _normalize_cookies(parsed["cookies"], platform),
                    "user_agent": parsed.get("user_agent"),
                }
            if isinstance(parsed, list):
                return {"cookies": _normalize_cookies(parsed, platform), "user_agent": None}
        except Exception as e:
            logger.warning(f"⚠️ Invalid {b64_key} payload (ignored): {type(e).__name__}")

    if platform == "linkedin":
        li_at = os.getenv("LINKEDIN_LI_AT", "").strip()
        if li_at:
            cookies = [{
                "name": "li_at",
                "value": li_at,
                "domain": ".linkedin.com",
                "path": "/",
                "httpOnly": True,
                "secure": True,
                "sameSite": "None",
            }]
            jsid = os.getenv("LINKEDIN_JSESSIONID", "").strip()
            if jsid:
                cookies.append({
                    "name": "JSESSIONID",
                    "value": jsid,
                    "domain": ".linkedin.com",
                    "path": "/",
                    "httpOnly": False,
                    "secure": True,
                    "sameSite": "None",
                })
            return {"cookies": cookies, "user_agent": None}

    elif platform == "instagram":
        sid = os.getenv("INSTAGRAM_SESSIONID", "").strip()
        if sid:
            return {
                "cookies": [{
                    "name": "sessionid",
                    "value": sid,
                    "domain": ".instagram.com",
                    "path": "/",
                    "httpOnly": True,
                    "secure": True,
                    "sameSite": "Lax",
                }],
                "user_agent": None,
            }

    elif platform == "pinterest":
        psess = os.getenv("PINTEREST_SESS", "").strip()
        if psess:
            return {
                "cookies": [{
                    "name": "_pinterest_sess",
                    "value": psess,
                    "domain": ".pinterest.com",
                    "path": "/",
                    "httpOnly": True,
                    "secure": True,
                    "sameSite": "Lax",
                }],
                "user_agent": None,
            }

    elif platform == "facebook":
        c_user = os.getenv("FACEBOOK_C_USER", "").strip()
        xs = os.getenv("FACEBOOK_XS", "").strip()
        if c_user and xs:
            return {
                "cookies": [
                    {
                        "name": "c_user",
                        "value": c_user,
                        "domain": ".facebook.com",
                        "path": "/",
                        "httpOnly": False,
                        "secure": True,
                        "sameSite": "None",
                    },
                    {
                        "name": "xs",
                        "value": xs,
                        "domain": ".facebook.com",
                        "path": "/",
                        "httpOnly": True,
                        "secure": True,
                        "sameSite": "None",
                    },
                ],
                "user_agent": None,
            }

    return None


def get_session_path(platform: str) -> Path:
    SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
    return SESSIONS_DIR / f"{platform}_session.json"


def save_session(platform: str, cookies: list[dict], user_agent: Optional[str] = None) -> bool:
    """Save Playwright cookies and user agent to disk."""
    try:
        path = get_session_path(platform)
        data = {
            "user_agent": user_agent,
            "cookies": cookies,
        }
        with open(path, "w") as f:
            json.dump(data, f, indent=2)
        logger.info(f"✅ Saved session for {platform} (cookies: {len(cookies)}, UA: {user_agent})")
        return True
    except Exception as e:
        logger.error(f"Failed to save session for {platform}: {e}")
        return False


def load_session(platform: str) -> Optional[dict]:
    """Load Playwright session (disk file first, then cloud environment variable fallback)."""
    path = get_session_path(platform)
    if path.exists():
        try:
            with open(path) as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
            elif isinstance(data, list):
                return {"cookies": data, "user_agent": None}
        except Exception as e:
            logger.error(f"Failed to load session for {platform}: {e}")

    return _load_env_session(platform)


def save_cookies(platform: str, cookies: list[dict]) -> bool:
    """Legacy wrapper to save Playwright cookies to disk."""
    return save_session(platform, cookies)


def load_cookies(platform: str) -> Optional[list[dict]]:
    """Legacy wrapper to load Playwright cookies from disk."""
    session = load_session(platform)
    return session["cookies"] if session else None


def session_exists(platform: str) -> bool:
    return get_session_path(platform).exists() or (_load_env_session(platform) is not None)


# ── Persistent Profile Management ──────────────────────────────

PROFILES_DIR = SESSIONS_DIR / "profiles"
_last_profile_index = {}
_PROFILE_LOCK = threading.Lock()


def get_profile_path(platform: str, profile_name: str) -> Path:
    """Get the absolute path for a persistent browser profile directory."""
    path = PROFILES_DIR / platform / profile_name
    path.mkdir(parents=True, exist_ok=True)
    return path.resolve()


def list_profiles(platform: str) -> list[str]:
    """List all available profile names for a platform."""
    platform_dir = PROFILES_DIR / platform
    if not platform_dir.exists():
        return []
    return [d.name for d in platform_dir.iterdir() if d.is_dir()]


def get_next_profile(platform: str) -> Optional[str]:
    """Get the next profile name to use (round-robin) or None if no profiles exist."""
    profiles = list_profiles(platform)
    if not profiles:
        return None

    profiles.sort()

    with _PROFILE_LOCK:
        if platform not in _last_profile_index:
            _last_profile_index[platform] = 0
        else:
            _last_profile_index[platform] = (_last_profile_index[platform] + 1) % len(profiles)

        idx = _last_profile_index[platform]
        if idx >= len(profiles):
            idx = 0
            _last_profile_index[platform] = 0

        return profiles[idx]


def has_persistent_profiles(platform: str) -> bool:
    """Check if any persistent browser profiles exist for the platform."""
    return len(list_profiles(platform)) > 0

