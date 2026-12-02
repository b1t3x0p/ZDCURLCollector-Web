"""
Automatically detect social media platform from URL with strict host allowlisting.
"""

import ipaddress
import re
from typing import Optional
from urllib.parse import urlparse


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

    # Validate path requirements for YouTube & LinkedIn while still allowing root/handle paths
    path = parsed.path or "/"
    if any(re.match(pat, hostname) for pat in PLATFORM_HOST_PATTERNS["youtube"]):
        if hostname == "youtu.be":
            return "youtube"
        if re.match(r"^/(?:@|c/|channel/|user/|[^/]+/?$|shorts|videos)", path, re.IGNORECASE) or path == "/":
            return "youtube"

    for platform, host_patterns in PLATFORM_HOST_PATTERNS.items():
        if platform == "youtube":
            continue
        for pat in host_patterns:
            if re.match(pat, hostname, re.IGNORECASE):
                return platform

    return None


def extract_username(url: str, platform: str) -> Optional[str]:
    """
    Try to extract username/handle from profile URL.
    """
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
    Verify a scraped post URL is well-formed HTTP(S), has no embedded credentials,
    includes a non-root path, and matches expected_platform when provided.
    """
    if not url or not isinstance(url, str):
        return False
    candidate = url.strip()
    if not (candidate.startswith("https://") or candidate.startswith("http://")):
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
