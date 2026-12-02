"""
Centralized URL validation and canonical normalization across all supported platforms.
"""

import ipaddress
import re
from typing import Optional
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse


# Strict hostname regexes (matched ONLY against parsed.hostname, never path/query)
PLATFORM_HOST_PATTERNS = {
    "instagram": [
        r"^(?:www\.|m\.)?instagram\.com$",
        r"^instagr\.am$",
    ],
    "youtube": [
        r"^(?:www\.|m\.)?youtube\.com$",
        r"^youtu\.be$",
    ],
    "facebook": [
        r"^(?:www\.|m\.|mbasic\.)?facebook\.com$",
        r"^(?:www\.)?fb\.com$",
        r"^(?:www\.)?fb\.watch$",
    ],
    "linkedin": [
        r"^(?:[a-z]{2,3}\.)?linkedin\.com$",
    ],
    "pinterest": [
        r"^(?:[a-z]{2,3}\.)?pinterest\.(?:com|[a-z]{2,3})$",
        r"^pin\.it$",
    ],
}

_MEANINGFUL_QUERY_KEYS = {
    "youtube": {"v", "list", "t"},
    "facebook": {"fbid", "story_fbid", "id", "v", "set", "multi_permalinks"},
    "instagram": set(),
    "linkedin": set(),
    "pinterest": set(),
}

_MALFORMED_PCT_RE = re.compile(r"%(?![0-9A-Fa-f]{2})")


def _is_ip_literal(host: str) -> bool:
    """Return True if host is an IPv4 or IPv6 literal."""
    try:
        ipaddress.ip_address(host.strip("[]"))
        return True
    except ValueError:
        return False


def detect_platform(url: str) -> Optional[str]:
    """
    Detect platform from URL string using strict scheme and hostname validation.
    Returns platform name (lowercase) or None if unrecognized/unsafe.
    """
    if not url or not isinstance(url, str):
        return None

    candidate = url.strip()
    if _MALFORMED_PCT_RE.search(candidate):
        return None

    # Add https:// if user omitted scheme, only if it doesn't contain spaces/scheme
    if "://" not in candidate and not candidate.startswith("//"):
        candidate = f"https://{candidate}"

    try:
        parsed = urlparse(candidate)
    except Exception:
        return None

    if parsed.scheme.lower() not in ("http", "https"):
        return None

    if parsed.username or parsed.password:
        return None

    hostname = (parsed.hostname or "").lower().rstrip(".")
    if not hostname or _is_ip_literal(hostname) or hostname == "localhost":
        return None

    path = parsed.path or "/"
    if any(re.match(pat, hostname) for pat in PLATFORM_HOST_PATTERNS["youtube"]):
        if hostname == "youtu.be":
            return "youtube"
        if re.match(r"^/(?:@|c/|channel/|user/|[^/]+/?$|shorts|videos|live)", path, re.IGNORECASE) or path == "/":
            return "youtube"

    for platform, host_patterns in PLATFORM_HOST_PATTERNS.items():
        if platform == "youtube":
            continue
        for pat in host_patterns:
            if re.match(pat, hostname, re.IGNORECASE):
                return platform

    return None


def extract_username(url: str, platform: str) -> Optional[str]:
    """Try to extract username/handle from profile URL."""
    url = url.strip().rstrip("/")
    patterns = {
        "instagram": r"instagram\.com/([^/?#]+)",
        "youtube": r"youtube\.com/(?:@|c/|channel/|user/)?([^/?#]+)",
        "facebook": r"facebook\.com/([^/?#]+)",
        "linkedin": r"linkedin\.com/(?:in|company|school)/([^/?#]+)",
        "pinterest": r"pinterest\.(?:com|[a-z]{2,3})/([^/?#]+)",
    }
    pattern = patterns.get(platform)
    if pattern:
        match = re.search(pattern, url, re.IGNORECASE)
        if match:
            return match.group(1).lstrip("@")
    return None


def is_valid_platform_post_url(url: str, expected_platform: Optional[str] = None) -> bool:
    """
    Verify a scraped post URL is well-formed HTTP(S), has no malformed encoding,
    has no embedded credentials, includes a non-root path, and matches expected_platform.
    """
    if not url or not isinstance(url, str):
        return False
    candidate = url.strip()
    if not (candidate.startswith("https://") or candidate.startswith("http://")):
        return False
    if _MALFORMED_PCT_RE.search(candidate):
        return False
    try:
        parsed = urlparse(candidate)
    except Exception:
        return False
    if not parsed.path or parsed.path == "/":
        return False
    detected = detect_platform(candidate)
    if not detected:
        return False
    if expected_platform and detected != expected_platform.lower():
        return False
    return True


def normalize_post_url(url: str, expected_platform: Optional[str] = None) -> Optional[str]:
    """
    Validate and canonically normalize a collected post URL:
    - Upgrades to https://
    - Validates host/platform match & rejects SSRF / malformed percent-encoding
    - Strips fragments and tracking params while retaining platform-meaningful query keys
    """
    if not is_valid_platform_post_url(url, expected_platform=expected_platform):
        return None

    platform = expected_platform.lower() if expected_platform else detect_platform(url)
    if not platform:
        return None

    parsed = urlparse(url.strip())
    scheme = "https"
    host = (parsed.hostname or "").lower()
    path = parsed.path

    if platform == "instagram":
        m = re.search(r"/(p|reel|reels)/([A-Za-z0-9_-]+)", path)
        if not m:
            return None
        kind = "reel" if m.group(1) in ("reel", "reels") else "p"
        return f"https://www.instagram.com/{kind}/{m.group(2)}/"

    if platform == "pinterest":
        m = re.search(r"/pin/(\d{5,})", path)
        if not m:
            return None
        return f"https://www.pinterest.com/pin/{m.group(1)}/"

    if platform == "linkedin":
        host = "www.linkedin.com"
        clean_path = path.rstrip("/")
        if "/feed/update/" in clean_path:
            clean_path += "/"
        return f"https://{host}{clean_path}"

    allowed_keys = _MEANINGFUL_QUERY_KEYS.get(platform, set())
    kept_params = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if k in allowed_keys
    ]
    clean_query = urlencode(kept_params) if kept_params else ""

    if platform == "facebook" and host in ("m.facebook.com", "mbasic.facebook.com"):
        host = "www.facebook.com"
    elif platform == "youtube" and host in ("m.youtube.com", "youtube.com"):
        host = "www.youtube.com"

    return urlunparse((scheme, host, path, "", clean_query, ""))
