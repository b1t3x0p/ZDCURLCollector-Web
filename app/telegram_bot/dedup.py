import json
import logging
import os
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows fallback
    fcntl = None

logger = logging.getLogger(__name__)
DEDUP_PATH = Path(os.getenv("DEDUP_PATH", "data/sent_posts.json"))
_DEDUP_LOCK = threading.Lock()


def _acquire_file_lock(lock_file_path: Path):
    """Acquire an advisory POSIX file lock when available."""
    lock_file_path.parent.mkdir(parents=True, exist_ok=True)
    f = open(lock_file_path, "a+")
    if fcntl is not None:
        fcntl.flock(f.fileno(), fcntl.LOCK_EX)
    return f


def _release_file_lock(f):
    if f is None:
        return
    try:
        if fcntl is not None:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
    finally:
        f.close()


def _load_unlocked() -> dict:
    if not DEDUP_PATH.exists():
        return {"history": []}
    try:
        with open(DEDUP_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        # Support both old format (list) and new format (dict)
        if isinstance(data, list):
            return {"history": [{"url": u, "sent_at": ""} for u in data]}
        # Support old dict format mapping URL to timestamp (e.g. {"url": ts})
        if isinstance(data, dict) and "history" not in data:
            history = []
            for u, ts in data.items():
                try:
                    dt_str = datetime.fromtimestamp(ts, timezone.utc).isoformat()
                except Exception:
                    dt_str = ""
                history.append({"url": u, "sent_at": dt_str})
            return {"history": history}
        if isinstance(data, dict) and isinstance(data.get("history"), list):
            return data
        return {"history": []}
    except Exception as e:
        logger.warning(f"Failed to load dedup store {DEDUP_PATH}: {e}")
        return {"history": []}


def _load() -> dict:
    with _DEDUP_LOCK:
        lock_f = _acquire_file_lock(DEDUP_PATH.with_suffix(".lock"))
        try:
            return _load_unlocked()
        finally:
            _release_file_lock(lock_f)


def _save_unlocked(data: dict):
    DEDUP_PATH.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(
        dir=str(DEDUP_PATH.parent),
        prefix=".sent_posts_",
        suffix=".tmp",
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp_name, DEDUP_PATH)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def _save(data: dict):
    with _DEDUP_LOCK:
        lock_f = _acquire_file_lock(DEDUP_PATH.with_suffix(".lock"))
        try:
            _save_unlocked(data)
        finally:
            _release_file_lock(lock_f)


def normalize_url(url: str) -> str:
    """Normalize URLs for comparison (lowercase domains, strip trailing slashes, remove non-FB query params)."""
    if not url:
        return ""
    url = url.strip()
    if url.endswith("/"):
        url = url[:-1]
    try:
        from urllib.parse import urlparse, urlunparse
        parsed = urlparse(url)
        netloc = parsed.netloc.lower()
        if netloc.startswith("www."):
            netloc = netloc[4:]
        scheme = parsed.scheme.lower()
        path = parsed.path
        if path.endswith("/"):
            path = path[:-1]

        # Keep query parameters ONLY for Facebook where fbid/story_fbid/set is required
        query = parsed.query
        if "facebook.com" not in netloc:
            query = ""

        return urlunparse((scheme, netloc, path, parsed.params, query, parsed.fragment))
    except Exception:
        return url.lower()


def was_sent_in_last_n_minutes(url: str, minutes: int = 2) -> bool:
    """
    Returns True ONLY if this URL was sent in the last N minutes.
    """
    data = _load()
    now = datetime.now(timezone.utc)
    norm_url = normalize_url(url)
    for entry in data.get("history", []):
        if normalize_url(entry.get("url")) == norm_url:
            sent_at_str = entry.get("sent_at", "")
            if not sent_at_str:
                continue
            try:
                sent_at = datetime.fromisoformat(sent_at_str)
                if sent_at.tzinfo is None:
                    sent_at = sent_at.replace(tzinfo=timezone.utc)
                diff_minutes = (now - sent_at).total_seconds() / 60
                if diff_minutes < minutes:
                    return True
            except Exception:
                continue
    return False


def mark_sent(url: str):
    """Record that this URL was sent right now (thread- and process-safe)."""
    with _DEDUP_LOCK:
        lock_f = _acquire_file_lock(DEDUP_PATH.with_suffix(".lock"))
        try:
            data = _load_unlocked()
            now_iso = datetime.now(timezone.utc).isoformat()
            norm_url = normalize_url(url)

            for entry in data["history"]:
                if normalize_url(entry.get("url")) == norm_url:
                    entry["sent_at"] = now_iso
                    _save_unlocked(data)
                    return

            data["history"].append({"url": url, "sent_at": now_iso})

            # Keep only last 500 entries to prevent file bloat
            if len(data["history"]) > 500:
                data["history"] = data["history"][-500:]

            _save_unlocked(data)
        finally:
            _release_file_lock(lock_f)


def is_new(url: str) -> bool:
    """
    Returns True if URL has NOT been sent before.
    Performs a persistent history lookup matching normalized URLs.
    """
    data = _load()
    norm_url = normalize_url(url)
    for entry in data.get("history", []):
        if normalize_url(entry.get("url")) == norm_url:
            logger.info(f"[DEDUP] Skipping (already sent previously): {url}")
            return False
    return True


def prune_old_entries(days: int = 30) -> int:
    """Remove entries older than `days` days from sent_posts.json. Returns removed count."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    with _DEDUP_LOCK:
        lock_f = _acquire_file_lock(DEDUP_PATH.with_suffix(".lock"))
        try:
            data = _load_unlocked()
            original = data.get("history", [])
            kept = []
            removed = 0
            for entry in original:
                sent_at_str = entry.get("sent_at", "")
                if not sent_at_str:
                    kept.append(entry)
                    continue
                try:
                    dt = datetime.fromisoformat(sent_at_str)
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    if dt >= cutoff:
                        kept.append(entry)
                    else:
                        removed += 1
                except Exception:
                    kept.append(entry)
            if removed > 0:
                data["history"] = kept
                _save_unlocked(data)
            return removed
        finally:
            _release_file_lock(lock_f)


def clear_sent_posts_cache() -> bool:
    """Delete the sent posts database explicitly (manual/reset use only)."""
    with _DEDUP_LOCK:
        lock_f = _acquire_file_lock(DEDUP_PATH.with_suffix(".lock"))
        try:
            if DEDUP_PATH.exists():
                DEDUP_PATH.unlink()
                logger.info("🗑️ Cleared sent posts cache (data/sent_posts.json).")
                return True
            return False
        except Exception as e:
            logger.error(f"⚠️ Failed to clear sent posts cache: {e}")
            return False
        finally:
            _release_file_lock(lock_f)


class DedupTracker:
    def __init__(self, store_path=None):
        pass

    def is_new(self, url: str) -> bool:
        return is_new(url)

    def mark_sent(self, url: str):
        mark_sent(url)

    def mark_sent_batch(self, urls: list[str]):
        for url in urls:
            mark_sent(url)

    def prune_old(self, days: int = 30) -> int:
        return prune_old_entries(days=days)

    def clear(self):
        clear_sent_posts_cache()

    def count(self) -> int:
        data = _load()
        return len(data.get("history", []))
