"""
API routes for the Web UI — manual URL input and file upload.
Scrapes profiles and sends grouped results to Telegram.
"""

import asyncio
import hashlib
import io
import json
import logging
import os
import random
import re
import secrets
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from app.scrapers.router import scrape_profile
from app.telegram_bot.bot import send_brand_message
from app.telegram_bot.dedup import is_new, mark_sent
from app.utils.config import (
    get_daily_links_text,
    get_env_bool,
    get_env_int,
    get_scraping_limits,
    get_smtp_config,
    get_telegram_config,
)
from app.utils.date_parser import is_recent_post
from app.utils.emailer import build_daily_report_email_bodies, send_daily_report_email
from app.utils.health import record_platform_run_stats, run_integration_health_checks
from app.utils.platform_detector import detect_platform, is_valid_platform_post_url, normalize_post_url
from app.utils.security import (
    ADMIN_OWNER_ID,
    enforce_scrape_rate_limit,
    get_authenticated_session,
    require_api_auth,
    sanitize_error_message,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["telegram"], dependencies=[Depends(require_api_auth)])

active_runs: dict[str, dict] = {}
ACTIVE_TASKS: dict[str, asyncio.Task] = {}
OUTPUT_OWNERS: dict[str, str] = {}
_RUN_LOCK = threading.Lock()

_DEFAULT_LIMITS = get_scraping_limits()
MAX_UPLOAD_BYTES = _DEFAULT_LIMITS["max_upload_bytes"]
MAX_URLS_PER_JOB = _DEFAULT_LIMITS["max_urls_per_job"]
MAX_CONCURRENT_JOBS = _DEFAULT_LIMITS["max_concurrent_jobs"]
SCRAPE_URL_TIMEOUT_SECONDS = _DEFAULT_LIMITS["scrape_url_timeout_seconds"]
JOB_TIMEOUT_SECONDS = _DEFAULT_LIMITS["job_timeout_seconds"]
RUN_RETENTION_SECONDS = int(os.getenv("RUN_RETENTION_SECONDS", "14400"))


def clear_runtime_job_state() -> None:
    """Reset runtime job tracking structures cleanly (for tests/startup)."""
    with _RUN_LOCK:
        active_runs.clear()
        ACTIVE_TASKS.clear()
        OUTPUT_OWNERS.clear()


def cleanup_abandoned_runs() -> None:
    """Mark stale running jobs as failed and evict expired finished job records."""
    now = time.monotonic()
    with _RUN_LOCK:
        for run_id, run in list(active_runs.items()):
            updated_at = run.get("_updated_at", now)
            if run.get("status") == "running" and (now - updated_at) > JOB_TIMEOUT_SECONDS:
                run["status"] = "failed"
                run["error"] = "Job timed out or was abandoned"
                run["_updated_at"] = now
                task = ACTIVE_TASKS.get(run_id)
                if task and not task.done():
                    task.cancel()

        for run_id, run in list(active_runs.items()):
            if run.get("status") in ("completed", "failed", "cancelled"):
                if (now - run.get("_updated_at", now)) > RUN_RETENTION_SECONDS:
                    active_runs.pop(run_id, None)


def is_output_accessible(filename: str, owner_id: str) -> bool:
    """Restrict generated output files to the session owner or admin API token."""
    if owner_id == ADMIN_OWNER_ID:
        return True
    return OUTPUT_OWNERS.get(filename) == owner_id


async def shutdown_background_runs() -> None:
    """Cancel any in-flight background scrape tasks on server shutdown."""
    tasks = list(ACTIVE_TASKS.values())
    for task in tasks:
        if not task.done():
            task.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
    ACTIVE_TASKS.clear()


def _job_fingerprint(payload: object) -> str:
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _count_running_jobs() -> int:
    cleanup_abandoned_runs()
    return sum(1 for r in active_runs.values() if r.get("status") == "running")


def _has_duplicate_running_job(fingerprint: str) -> bool:
    if not fingerprint:
        return False
    return any(
        r.get("status") == "running" and r.get("_fingerprint") == fingerprint
        for r in active_runs.values()
    )


def add_active_run(
    run_id: str,
    total_urls: int,
    owner_id: str = ADMIN_OWNER_ID,
    fingerprint: str = "",
):
    cleanup_abandoned_runs()
    now = time.monotonic()
    # Bounded active_runs store: evict finished runs first to avoid losing active jobs
    if len(active_runs) >= 50:
        finished_keys = [
            k for k, v in active_runs.items()
            if v.get("status") in ("completed", "failed", "cancelled")
        ]
        for k in finished_keys[:15]:
            active_runs.pop(k, None)
        if len(active_runs) >= 100:
            for k in list(active_runs.keys())[:10]:
                active_runs.pop(k, None)

    active_runs[run_id] = {
        "status": "running",
        "state": "running",
        "progress": 0,
        "total": total_urls,
        "total_new_posts": 0,
        "results": [],
        "brand_results": {},
        "brands_processed": 0,
        "total_brands": 0,
        "output_file": None,
        "error": None,
        "_owner_id": owner_id,
        "_fingerprint": fingerprint,
        "_created_at": now,
        "_updated_at": now,
    }


def _public_run_view(run: dict) -> dict:
    return {k: v for k, v in run.items() if not k.startswith("_")}


@router.get("/auth/check")
async def auth_check(request: Request):
    """Verify caller authentication, CSRF token for UI session, and Telegram config presence."""
    session = get_authenticated_session(request)
    tg = get_telegram_config()
    return {
        "authenticated": True,
        "csrf_token": session.csrf_token if session else "",
        "telegram_configured": bool(tg["bot_token"] and tg["channel_id"]),
    }


@router.get("/integrations/health")
async def integrations_health(live: bool = False):
    """Return secret-free integration status and platform telemetry (non-destructive live checks optional)."""
    return await run_integration_health_checks(live=live)


@router.get("/status/{run_id}")
async def get_run_status(run_id: str, owner_id: str = Depends(require_api_auth)):
    """Retrieve real-time progress and results of an owned background scrape run."""
    cleanup_abandoned_runs()
    if run_id not in active_runs:
        raise HTTPException(status_code=404, detail="Scraping run not found")
    run = active_runs[run_id]
    run_owner = run.get("_owner_id", ADMIN_OWNER_ID)
    if owner_id != ADMIN_OWNER_ID and run_owner != owner_id:
        raise HTTPException(status_code=403, detail="Not authorized to view this scraping run")
    return _public_run_view(run)


# ── Request / Response Models ─────────────────────────────────

class ManualScrapeRequest(BaseModel):
    brand_name: str = Field(default="Manual Scrape", max_length=200)
    urls: list[str] = Field(..., min_length=1, max_length=100)
    max_posts: int = Field(default=1, ge=1, le=50)


# ── Helpers ───────────────────────────────────────────────────

async def scrape_single_url(url: str, max_posts: int) -> dict:
    """Scrape a single URL and return result dict without multiplicative Playwright retries."""
    url = url.strip()
    platform = detect_platform(url)
    if not platform:
        return {
            "url": url,
            "platform": "unknown",
            "status": "error",
            "error": f"Could not detect valid platform from URL: {url}",
            "posts": [],
            "posts_sent": 0,
        }

    # Playwright scrapers already retry internally via run_playwright_scrape;
    # avoid multiplying 5 * 6 = 30 browser launches.
    max_attempts = 2 if platform == "youtube" else 1
    last_error = ""
    for attempt in range(1, max_attempts + 1):
        try:
            logger.info(f"🔄 Scraping {platform.upper()} (Attempt {attempt}/{max_attempts}): {url}")
            result = await asyncio.wait_for(
                scrape_profile(url=url, platform=platform, max_posts=max_posts),
                timeout=SCRAPE_URL_TIMEOUT_SECONDS,
            )
            return {
                "url": url,
                "source_url": url,
                "platform": platform,
                "status": "success",
                "status_detail": "scraped",
                "message": result.message,
                "posts_found": result.posts_found,
                "posts": [p.model_dump() for p in result.posts],
                "posts_sent": 0,
                "scrape_response": result,
            }
        except asyncio.TimeoutError:
            last_error = f"Scrape timed out after {SCRAPE_URL_TIMEOUT_SECONDS}s"
            logger.warning(f"⚠️ Scrape attempt {attempt}/{max_attempts} timed out for {url}")
            if attempt < max_attempts:
                await asyncio.sleep(2)
        except ValueError as ve:
            logger.error(f"❌ Scrape failed immediately (ValueError) for {url}: {ve}")
            return {
                "url": url,
                "platform": platform,
                "status": "error",
                "error": sanitize_error_message(str(ve)),
                "posts": [],
                "posts_sent": 0,
            }
        except Exception as e:
            last_error = sanitize_error_message(str(e))
            logger.warning(f"⚠️ Scrape attempt {attempt}/{max_attempts} failed for {url}: {last_error}")
            if attempt < max_attempts:
                await asyncio.sleep(3)

    return {
        "url": url,
        "platform": platform,
        "status": "error",
        "error": sanitize_error_message(last_error),
        "posts": [],
        "posts_sent": 0,
    }


def parse_txt_file(content: str) -> dict[str, list[str]]:
    """
    Parse a TXT file into {brand_name: [urls]}.
    Non-URL lines are treated as brand headers (supporting leading # and trailing :),
    while platform labels (e.g. Instagram:) and separators (e.g. ===) are ignored.
    Returns only brands with at least one URL.
    """
    brands: dict[str, list[str]] = {}
    current_brand = "Default"

    platform_labels = {
        "instagram", "youtube", "facebook", "pinterest", "linkedin",
        "tiktok", "twitter", "x", "snapchat", "threads",
        "insta", "yt", "fb", "pin", "li",
    }

    for line in content.strip().split("\n"):
        line = line.strip()
        if not line:
            continue

        if line.startswith("http://") or line.startswith("https://"):
            if current_brand not in brands:
                brands[current_brand] = []
            brands[current_brand].append(line)
            continue

        if re.match(r"^[=\-_*]{3,}$", line):
            continue

        clean_label = line.rstrip(":").strip().lower()
        if clean_label in platform_labels:
            continue

        brand_name = line.lstrip("#").rstrip(":").strip()
        if brand_name:
            current_brand = brand_name
            if current_brand not in brands:
                brands[current_brand] = []

    return {brand: urls for brand, urls in brands.items() if urls}


def parse_xlsx_file(file_bytes: bytes) -> dict[str, list[str]]:
    """
    Parse an XLSX file into {brand_name: [urls]}.
    Expected columns: Brand, URL (or first two columns).
    """
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
    ws = wb.active

    brands: dict[str, list[str]] = {}
    try:
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            return brands

        start = 0
        first_row = rows[0]
        if first_row and isinstance(first_row[0], str):
            if first_row[0].strip().lower() in ("brand", "name", "label", "company"):
                start = 1

        for row in rows[start:]:
            if len(row) < 2:
                continue

            brand = str(row[0]).strip() if row[0] else "Default"
            url = str(row[1]).strip() if row[1] else ""

            if not url or not (url.startswith("http://") or url.startswith("https://")):
                continue

            if brand not in brands:
                brands[brand] = []
            brands[brand].append(url)
    finally:
        wb.close()

    return brands


def _get_next_output_filename(prefix: str = "file") -> str:
    """
    Generate date-wise sequential output filenames.
    For file uploads: 16junefile1.txt, ...
    For manual scrapes: 16junemanual1.txt, ...
    """
    output_dir = Path("output")
    output_dir.mkdir(parents=True, exist_ok=True)

    now = datetime.now()
    date_prefix = f"{now.strftime('%d')}{now.strftime('%B').lower()}"

    pattern = re.compile(rf"^{re.escape(date_prefix)}{re.escape(prefix)}(\d+)\.txt$", re.IGNORECASE)
    max_seq = 0
    if output_dir.exists():
        for f in output_dir.iterdir():
            m = pattern.match(f.name)
            if m:
                max_seq = max(max_seq, int(m.group(1)))

    next_seq = max_seq + 1
    return f"{date_prefix}{prefix}{next_seq}.txt"


def setup_run_logging(prefix: str):
    out_filename = _get_next_output_filename(prefix)
    log_filename = out_filename.replace(".txt", ".log")

    date_str = datetime.now().strftime("%Y-%m-%d")
    log_dir = Path("logs") / date_str
    log_dir.mkdir(parents=True, exist_ok=True)

    log_file = log_dir / log_filename

    handler = logging.FileHandler(log_file, encoding="utf-8")
    formatter = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    handler.setFormatter(formatter)
    handler.setLevel(logging.INFO)

    logging.getLogger().addHandler(handler)
    return handler, log_file, out_filename


def teardown_run_logging(handler):
    if handler:
        try:
            logging.getLogger().removeHandler(handler)
        except Exception:
            pass
        try:
            handler.close()
        except Exception:
            pass


def save_shared_posts_to_output(
    shared_by_brand: dict[str, dict[str, list[str]]],
    is_manual: bool = False,
    out_filename: Optional[str] = None,
) -> str:
    """Save the scraped posts to output/<date><type><seq>.txt."""
    output_dir = Path("output")
    output_dir.mkdir(parents=True, exist_ok=True)

    if not out_filename:
        prefix = "manual" if is_manual else "file"
        out_filename = _get_next_output_filename(prefix)
    out_file = output_dir / out_filename

    content_lines = []

    if not shared_by_brand:
        content_lines.append(f"# No new posts shared on {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
    else:
        for brand_name, platforms in shared_by_brand.items():
            if content_lines:
                content_lines.append("\n" + "=" * 48 + "\n")
            content_lines.append(brand_name + "\n")

            for platform_name, urls in platforms.items():
                content_lines.append(f"\n{platform_name.capitalize()}:\n")
                if not urls:
                    content_lines.append("⚠️ No new posts found\n")
                else:
                    for url in urls:
                        content_lines.append(url + "\n")

    file_content = "".join(content_lines)
    with open(out_file, "w", encoding="utf-8") as f:
        f.write(file_content)

    logger.info(f"📝 Output saved to: {out_file}")
    return str(out_file)


async def _process_brand_urls(
    run_id: str,
    brand_name: str,
    urls: list[str],
    max_posts: int,
    progress_offset: int,
    inter_url_sleep_range: tuple[int, int],
) -> tuple[list[dict], list, dict[str, list[str]]]:
    """Shared brand URL processing loop used by both manual and upload background tasks."""
    results = []
    all_scrape_responses = []
    all_scraped_by_platform: dict[str, list[str]] = {}

    for url in urls:
        plat = detect_platform(url)
        if plat:
            all_scraped_by_platform[plat] = []

    for idx, url in enumerate(urls, 1):
        result = await scrape_single_url(url, max_posts)
        result.setdefault("source_url", url)

        if result["status"] == "success" and "scrape_response" in result:
            scrape_resp = result.pop("scrape_response")
            platform = scrape_resp.platform
            if platform not in all_scraped_by_platform:
                all_scraped_by_platform[platform] = []

            valid_posts = []
            for p in (scrape_resp.posts or []):
                canon_url = normalize_post_url(p.post_url, platform)
                if canon_url:
                    p.post_url = canon_url
                    valid_posts.append(p)

            if valid_posts:
                recent_posts = [p for p in valid_posts if is_recent_post(p.posted_at)]
                scrape_resp.posts = recent_posts

                for p in scrape_resp.posts:
                    date_suffix = ""
                    if p.posted_at:
                        date_str = p.posted_at.split(" ")[0].split("T")[0]
                        date_suffix = f" ({date_str})"
                    all_scraped_by_platform[platform].append(f"{p.post_url}{date_suffix}")

                new_posts = [p for p in scrape_resp.posts if is_new(p.post_url)]
                if new_posts:
                    scrape_resp.posts = new_posts
                    all_scrape_responses.append(scrape_resp)
                    result["posts_sent"] = 0  # Confirmed only after Telegram delivery succeeds
                    result["status_detail"] = "pending_send"
                    result["posts"] = [p.model_dump() for p in new_posts]
                elif not recent_posts:
                    result["posts_sent"] = 0
                    result["posts"] = []
                    result["status_detail"] = "no_recent_posts"
                    result["message"] = "No recent posts found (older than 4 days)"
                    record_platform_run_stats(platform, status="SUCCEEDED", collected=len(valid_posts), published=0)
                else:
                    result["posts_sent"] = 0
                    result["posts"] = []
                    result["status_detail"] = "already_sent"
                    result["message"] = "Latest posts were already sent previously"
                    record_platform_run_stats(platform, status="SUCCEEDED", collected=len(valid_posts), published=0)
            else:
                result["posts_sent"] = 0
                result["posts"] = []
                result["status_detail"] = "no_posts_found"
                result["message"] = "No posts found on profile"
                record_platform_run_stats(platform, status="SUCCEEDED", collected=0, published=0)
        else:
            result.pop("scrape_response", None)
            result["posts_sent"] = 0
            result["status_detail"] = "scrape_failed"
            platform = result.get("platform", "unknown")
            if platform != "unknown":
                record_platform_run_stats(
                    platform,
                    status="FAILED",
                    failed=1,
                    error=result.get("error") or "Scrape failed",
                )
                if platform not in all_scraped_by_platform:
                    all_scraped_by_platform[platform] = []
                all_scraped_by_platform[platform].append(f"❌ Failed ({result.get('error', 'error')[:80]})")

        results.append(result)
        active_runs[run_id]["progress"] = progress_offset + idx
        active_runs[run_id]["_updated_at"] = time.monotonic()

        if idx < len(urls):
            delay_sec = random.randint(*inter_url_sleep_range)
            logger.info(f"⏳ Human simulation: sleeping for {delay_sec}s before next URL...")
            await asyncio.sleep(delay_sec)

    return results, all_scrape_responses, all_scraped_by_platform


async def _deliver_brand_results(
    brand_name: str,
    results: list[dict],
    all_scrape_responses: list,
    channel_id: str,
    failed_platforms: list[str],
) -> tuple[int, bool]:
    """
    Send grouped brand post URLs to Telegram, mark sent only upon confirmed delivery,
    and update each pending platform result honestly without false positives.
    """
    if not all_scrape_responses:
        return 0, True

    success = await send_brand_message(
        brand_name=brand_name,
        results=all_scrape_responses,
        channel_id=channel_id,
        failed_platforms=failed_platforms,
    )

    pending_rows = [r for r in results if r.get("status_detail") == "pending_send"]
    if not success:
        for r in pending_rows:
            r["status"] = "error"
            r["status_detail"] = "telegram_send_failed"
            r["posts_sent"] = 0
            r["error"] = "Telegram channel delivery failed — posts kept unsent for safe retry"
            record_platform_run_stats(
                r.get("platform", ""),
                status="FAILED",
                collected=len(r.get("posts") or []),
                failed=len(r.get("posts") or []) or 1,
                error=r["error"],
            )
        return 0, False

    sent_total = 0
    for resp in all_scrape_responses:
        for post in resp.posts:
            mark_sent(post.post_url)
            sent_total += 1
    for r in pending_rows:
        cnt = len(r.get("posts") or [])
        r["posts_sent"] = cnt
        r["status_detail"] = "sent"
        r["message"] = f"{cnt} post(s) sent to Telegram"
        record_platform_run_stats(
            r.get("platform", ""),
            status="SUCCEEDED",
            collected=cnt,
            published=cnt,
        )
    return sent_total, True


# ── API Endpoints & Background Workers ────────────────────────

def _record_output_ownership(run_id: str, out_filename: str) -> None:
    owner_id = active_runs.get(run_id, {}).get("_owner_id", ADMIN_OWNER_ID)
    with _RUN_LOCK:
        if len(OUTPUT_OWNERS) >= 500:
            first_key = next(iter(OUTPUT_OWNERS))
            OUTPUT_OWNERS.pop(first_key, None)
        OUTPUT_OWNERS[out_filename] = owner_id


async def _run_tracked_job(run_id: str, coro) -> None:
    """Register live task for shutdown cancellation and enforce overall JOB_TIMEOUT_SECONDS."""
    task = asyncio.current_task()
    if task is not None:
        ACTIVE_TASKS[run_id] = task
    try:
        await asyncio.wait_for(coro, timeout=JOB_TIMEOUT_SECONDS)
    except asyncio.TimeoutError:
        logger.error(f"⏱️ Background run {run_id} exceeded {JOB_TIMEOUT_SECONDS}s limit")
        if run_id in active_runs:
            active_runs[run_id]["status"] = "failed"
            active_runs[run_id]["error"] = f"Job timed out after {JOB_TIMEOUT_SECONDS}s"
            active_runs[run_id]["_updated_at"] = time.monotonic()
    finally:
        ACTIVE_TASKS.pop(run_id, None)


def _validate_urls_or_400(urls: list[str]) -> list[str]:
    """Validate and normalize URLs against strict platform allowlist (SSRF guard)."""
    cleaned = [u.strip() for u in urls if u and u.strip()]
    if not cleaned:
        raise HTTPException(status_code=400, detail="At least one valid URL is required")
    if len(cleaned) > MAX_URLS_PER_JOB:
        raise HTTPException(
            status_code=400,
            detail=f"Maximum {MAX_URLS_PER_JOB} URLs allowed per job",
        )
    for u in cleaned:
        if not detect_platform(u):
            raise HTTPException(
                status_code=400,
                detail="Unsupported or unsafe URL detected",
            )
    return cleaned


async def background_scrape_and_post(run_id: str, brand_name: str, urls: list[str], max_posts: int):
    """Background task to run manual scrape and post results to Telegram."""
    max_posts = max(1, min(50, int(max_posts)))
    channel_id = os.getenv("TELEGRAM_CHANNEL_ID", "").strip()
    if not channel_id:
        active_runs[run_id]["status"] = "failed"
        active_runs[run_id]["error"] = "TELEGRAM_CHANNEL_ID not configured"
        active_runs[run_id]["_updated_at"] = time.monotonic()
        return

    handler, log_file, out_filename = setup_run_logging("manual")
    logger.info(
        f"📥 [BG RUN {run_id}] Manual scrape started: brand='{brand_name}', "
        f"{len(urls)} URLs, max_posts={max_posts}. Logging to {log_file}"
    )

    try:
        results, all_scrape_responses, all_scraped_by_platform = await _process_brand_urls(
            run_id=run_id,
            brand_name=brand_name,
            urls=urls,
            max_posts=max_posts,
            progress_offset=0,
            inter_url_sleep_range=(4, 8),
        )
        active_runs[run_id]["results"] = results

        failed_platforms = [
            r["platform"] for r in results
            if r.get("status") == "error" and r.get("platform", "unknown") != "unknown"
        ]

        total_sent, _delivered = await _deliver_brand_results(
            brand_name=brand_name,
            results=results,
            all_scrape_responses=all_scrape_responses,
            channel_id=channel_id,
            failed_platforms=failed_platforms,
        )

        shared_by_brand = {brand_name: all_scraped_by_platform} if all_scraped_by_platform else {}
        out_filepath = save_shared_posts_to_output(shared_by_brand, is_manual=True, out_filename=out_filename)
        out_name = Path(out_filepath).name
        _record_output_ownership(run_id, out_name)

        active_runs[run_id]["status"] = "completed"
        active_runs[run_id]["state"] = "succeeded"
        active_runs[run_id]["total_new_posts"] = total_sent
        active_runs[run_id]["output_file"] = out_name
        active_runs[run_id]["_updated_at"] = time.monotonic()
    except asyncio.CancelledError:
        logger.warning(f"🛑 Background run {run_id} was cancelled.")
        active_runs[run_id]["status"] = "cancelled"
        active_runs[run_id]["state"] = "cancelled"
        active_runs[run_id]["error"] = "Job was cancelled"
        active_runs[run_id]["_updated_at"] = time.monotonic()
        raise
    except Exception as e:
        logger.exception(f"Exception in background run {run_id}: {e}")
        active_runs[run_id]["status"] = "failed"
        active_runs[run_id]["state"] = "failed"
        active_runs[run_id]["error"] = sanitize_error_message(str(e))
        active_runs[run_id]["_updated_at"] = time.monotonic()
    finally:
        teardown_run_logging(handler)


@router.post("/scrape-and-post")
async def scrape_and_post(
    payload: ManualScrapeRequest,
    request: Request,
    background_tasks: BackgroundTasks,
    owner_id: str = Depends(require_api_auth),
):
    """
    Queue manual scrape URLs entered in the UI to run as a background task.
    Enforces URL allowlist, job/IP limits, and duplicate submission prevention.
    """
    enforce_scrape_rate_limit(request)

    channel_id = os.getenv("TELEGRAM_CHANNEL_ID", "").strip()
    if not channel_id:
        raise HTTPException(status_code=500, detail="TELEGRAM_CHANNEL_ID not configured")

    cleaned_urls = _validate_urls_or_400(payload.urls)
    if _count_running_jobs() >= MAX_CONCURRENT_JOBS:
        raise HTTPException(
            status_code=429,
            detail=f"Maximum concurrent jobs ({MAX_CONCURRENT_JOBS}) already running. Try again shortly.",
        )

    brand_name = payload.brand_name.strip() or "Manual Scrape"
    fingerprint = _job_fingerprint({"brand": brand_name.lower(), "urls": sorted(cleaned_urls), "max": payload.max_posts})
    if _has_duplicate_running_job(fingerprint):
        raise HTTPException(
            status_code=409,
            detail="An identical scrape job is already running",
        )

    run_id = f"run_manual_{secrets.token_hex(8)}"
    add_active_run(run_id, len(cleaned_urls), owner_id=owner_id, fingerprint=fingerprint)

    background_tasks.add_task(
        _run_tracked_job,
        run_id,
        background_scrape_and_post(
            run_id,
            brand_name,
            cleaned_urls,
            payload.max_posts,
        ),
    )

    return {
        "status": "running",
        "run_id": run_id,
        "message": "Scraping task started in the background.",
    }


async def background_upload_and_post(
    run_id: str,
    brands: dict[str, list[str]],
    max_posts: int,
    send_email: bool = False,
    send_telegram: bool = True,
):
    """Background task to run file upload scrape, post to Telegram, and optionally email the output report."""
    max_posts = max(1, min(50, int(max_posts)))
    channel_id = os.getenv("TELEGRAM_CHANNEL_ID", "").strip()
    if send_telegram and not channel_id:
        active_runs[run_id]["status"] = "failed"
        active_runs[run_id]["error"] = "TELEGRAM_CHANNEL_ID not configured"
        active_runs[run_id]["_updated_at"] = time.monotonic()
        return

    handler, log_file, out_filename = setup_run_logging("file")
    logger.info(
        f"📥 [BG RUN {run_id}] File upload: {len(brands)} brands, max_posts={max_posts}, "
        f"send_telegram={send_telegram}, send_email={send_email}. Logging to {log_file}"
    )

    brand_results = {}
    total_sent = 0
    brands_processed = 0
    shared_by_brand = {}
    processed_count = 0
    pending_mark_urls: list[str] = []

    try:
        brand_items = list(brands.items())
        for b_idx, (brand_name, urls) in enumerate(brand_items):
            logger.info(f"🏷️  Processing brand: {brand_name} ({len(urls)} URLs)")
            results, all_scrape_responses, all_scraped_by_platform = await _process_brand_urls(
                run_id=run_id,
                brand_name=brand_name,
                urls=urls,
                max_posts=max_posts,
                progress_offset=processed_count,
                inter_url_sleep_range=(10, 18),
            )
            processed_count += len(urls)
            brand_results[brand_name] = results
            active_runs[run_id]["brand_results"] = brand_results

            failed_platforms = [
                r["platform"] for r in results
                if r.get("status") == "error" and r.get("platform", "unknown") != "unknown"
            ]

            if send_telegram:
                sent_count, delivered = await _deliver_brand_results(
                    brand_name=brand_name,
                    results=results,
                    all_scrape_responses=all_scrape_responses,
                    channel_id=channel_id,
                    failed_platforms=failed_platforms,
                )
                if all_scrape_responses and delivered:
                    brands_processed += 1
                    total_sent += sent_count
            else:
                brand_new = 0
                for resp in all_scrape_responses:
                    for post in resp.posts:
                        pending_mark_urls.append(post.post_url)
                        brand_new += 1
                for r in results:
                    if r.get("status_detail") == "pending_send":
                        cnt = len(r.get("posts") or [])
                        r["posts_sent"] = cnt
                        r["status_detail"] = "collected_for_email"
                        r["message"] = f"{cnt} post(s) included in email report"
                if all_scrape_responses:
                    brands_processed += 1
                    total_sent += brand_new

            if all_scraped_by_platform:
                shared_by_brand[brand_name] = all_scraped_by_platform

            if b_idx < len(brand_items) - 1:
                brand_delay = random.randint(15, 30)
                logger.info(f"⏳ Human simulation: sleeping for {brand_delay}s before next brand...")
                await asyncio.sleep(brand_delay)

        out_filepath = save_shared_posts_to_output(shared_by_brand, is_manual=False, out_filename=out_filename)
        out_name = Path(out_filepath).name
        _record_output_ownership(run_id, out_name)

        if send_email:
            total_urls = sum(len(v) for v in brands.values())
            subject = (
                f"ZDCURLCollector Daily Report — {datetime.now().strftime('%Y-%m-%d')} "
                f"({total_sent} new posts)"
            )
            text_body, html_body = build_daily_report_email_bodies(
                brand_results=brand_results,
                brands_processed=brands_processed,
                total_sent=total_sent,
                total_urls=total_urls,
                report_filename=out_name,
            )
            email_ok, email_detail = await send_daily_report_email(
                subject=subject,
                text_body=text_body,
                html_body=html_body,
                attachment_path=Path(out_filepath),
            )
            active_runs[run_id]["email_sent"] = email_ok
            active_runs[run_id]["email_detail"] = email_detail
            if not send_telegram and email_ok:
                for u in pending_mark_urls:
                    mark_sent(u)
            if not email_ok:
                logger.error(f"❌ Daily report email delivery failed: {email_detail}")

        active_runs[run_id]["status"] = "completed"
        active_runs[run_id]["state"] = "succeeded"
        active_runs[run_id]["brands_processed"] = brands_processed
        active_runs[run_id]["total_new_posts"] = total_sent
        active_runs[run_id]["output_file"] = out_name
        active_runs[run_id]["_updated_at"] = time.monotonic()
    except asyncio.CancelledError:
        logger.warning(f"🛑 Background upload run {run_id} was cancelled.")
        active_runs[run_id]["status"] = "cancelled"
        active_runs[run_id]["state"] = "cancelled"
        active_runs[run_id]["error"] = "Job was cancelled"
        active_runs[run_id]["_updated_at"] = time.monotonic()
        raise
    except Exception as e:
        logger.exception(f"Exception in background upload run {run_id}: {e}")
        active_runs[run_id]["status"] = "failed"
        active_runs[run_id]["state"] = "failed"
        active_runs[run_id]["error"] = sanitize_error_message(str(e))
        active_runs[run_id]["_updated_at"] = time.monotonic()
    finally:
        teardown_run_logging(handler)


@router.post("/upload-and-post")
async def upload_and_post(
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    max_posts: int = Form(1, ge=1, le=50),
    owner_id: str = Depends(require_api_auth),
):
    """
    Upload a TXT or XLSX file with brand URLs, parse it, and queue scraping in the background.
    Enforces upload size limit, per-job URL cap, SSRF URL allowlist, and concurrency limit.
    """
    enforce_scrape_rate_limit(request)

    channel_id = os.getenv("TELEGRAM_CHANNEL_ID", "").strip()
    if not channel_id:
        raise HTTPException(status_code=500, detail="TELEGRAM_CHANNEL_ID not configured")

    filename = (file.filename or "").lower()
    if not (filename.endswith(".txt") or filename.endswith((".xlsx", ".xls"))):
        raise HTTPException(status_code=400, detail="Unsupported file type. Use .txt or .xlsx")

    file_bytes = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(file_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Uploaded file exceeds {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit",
        )

    if filename.endswith(".txt"):
        content = file_bytes.decode("utf-8", errors="ignore")
        brands = parse_txt_file(content)
    else:
        try:
            brands = parse_xlsx_file(file_bytes)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Invalid XLSX file: {sanitize_error_message(str(e))}")

    if not brands:
        raise HTTPException(status_code=400, detail="No valid URLs found in the file")

    all_urls = [u for urls in brands.values() for u in urls]
    _validate_urls_or_400(all_urls)
    total_urls = len(all_urls)

    if _count_running_jobs() >= MAX_CONCURRENT_JOBS:
        raise HTTPException(
            status_code=429,
            detail=f"Maximum concurrent jobs ({MAX_CONCURRENT_JOBS}) already running. Try again shortly.",
        )

    fingerprint = _job_fingerprint(
        {
            "brands": {k: sorted(v) for k, v in brands.items()},
            "max": max_posts,
        }
    )
    if _has_duplicate_running_job(fingerprint):
        raise HTTPException(
            status_code=409,
            detail="An identical upload scrape job is already running",
        )

    logger.info(f"📁 File upload: {len(brands)} brand(s), {total_urls} URLs, max_posts={max_posts}")

    run_id = f"run_upload_{secrets.token_hex(8)}"
    add_active_run(run_id, total_urls, owner_id=owner_id, fingerprint=fingerprint)
    active_runs[run_id]["total_brands"] = len(brands)

    background_tasks.add_task(
        _run_tracked_job,
        run_id,
        background_upload_and_post(
            run_id,
            brands,
            max_posts,
        ),
    )

    return {
        "status": "running",
        "run_id": run_id,
        "message": "File processing and scraping started in the background.",
    }


# ── Chrome Extension Integrations ──────────────────────────────

class ExtensionSubmitRequest(BaseModel):
    profile_url: str
    platform: str
    urls: list[str] = Field(..., max_length=100)


@router.post("/extension/submit")
async def extension_submit(payload: ExtensionSubmitRequest, request: Request):
    """
    Receive scraped post URLs from the Chrome Extension helper.
    Checks SSRF allowlist, per-job limit, and deduplication.
    """
    enforce_scrape_rate_limit(request)
    if not detect_platform(payload.profile_url):
        raise HTTPException(status_code=400, detail="Unsupported or unsafe profile_url")
    cleaned_urls = _validate_urls_or_400(payload.urls) if payload.urls else []

    logger.info(f"🔌 Received extension links for {payload.profile_url} ({len(cleaned_urls)} links)")

    new_urls = []
    duplicate_urls = []

    for url in cleaned_urls:
        if is_new(url):
            new_urls.append(url)
            mark_sent(url)
        else:
            duplicate_urls.append(url)

    logger.info(f"✨ Processed {payload.profile_url}: {len(new_urls)} new, {len(duplicate_urls)} duplicate(s)")
    return {
        "status": "ok",
        "new_urls": new_urls,
        "duplicate_urls": duplicate_urls,
        "total_count": len(cleaned_urls),
    }


# ── Scheduled Daily Master File + SMTP Email Automation ────────

@router.post("/cron/daily-run")
async def trigger_daily_run(
    request: Request,
    background_tasks: BackgroundTasks,
    max_brands: Optional[int] = None,
    send_email: bool = True,
    send_telegram: Optional[bool] = None,
    owner_id: str = Depends(require_api_auth),
):
    """
    Run the configured master brand/links file and email the generated report file over SMTP.
    Optional max_brands limits the run to the first N brands; send_email=false skips server-side SMTP
    when an external runner (e.g. GitHub Actions) fetches /output/{file} and sends email itself.
    """
    enforce_scrape_rate_limit(request)

    if send_email:
        smtp_cfg = get_smtp_config()
        if not smtp_cfg["configured"]:
            raise HTTPException(
                status_code=500,
                detail="SMTP email settings not configured (SMTP_USERNAME, SMTP_PASSWORD, EMAIL_TO)",
            )

    if send_telegram is None:
        send_telegram = get_env_bool("DAILY_EMAIL_SEND_TELEGRAM", True)
    if send_telegram and not os.getenv("TELEGRAM_CHANNEL_ID", "").strip():
        send_telegram = False

    content, source_label = get_daily_links_text()
    if not content:
        raise HTTPException(
            status_code=404,
            detail="No daily links file configured (set LINKS_FILE_B64 or upload daily links)",
        )

    brands = parse_txt_file(content)
    if not brands:
        raise HTTPException(status_code=400, detail="No valid URLs found in daily links source")

    if max_brands is not None:
        if max_brands < 1:
            raise HTTPException(status_code=400, detail="max_brands must be >= 1")
        brands = dict(list(brands.items())[:max_brands])

    all_urls = [u for urls in brands.values() for u in urls]
    _validate_urls_or_400(all_urls)
    total_urls = len(all_urls)
    max_posts = max(1, min(50, get_env_int("DAILY_RUN_MAX_POSTS", 1, 1)))

    if _count_running_jobs() >= MAX_CONCURRENT_JOBS:
        raise HTTPException(
            status_code=429,
            detail=f"Maximum concurrent jobs ({MAX_CONCURRENT_JOBS}) already running. Try again shortly.",
        )

    fingerprint = _job_fingerprint(
        {
            "cron_daily": True,
            "brands": {k: sorted(v) for k, v in brands.items()},
            "max": max_posts,
        }
    )
    if _has_duplicate_running_job(fingerprint):
        raise HTTPException(
            status_code=409,
            detail="Daily batch scrape is already running",
        )

    run_id = f"run_daily_{secrets.token_hex(8)}"
    add_active_run(run_id, total_urls, owner_id=owner_id, fingerprint=fingerprint)
    active_runs[run_id]["total_brands"] = len(brands)
    active_runs[run_id]["links_source"] = source_label
    active_runs[run_id]["email_sent"] = None

    logger.info(
        f"⏰ [DAILY CRON {run_id}] Queued {len(brands)} brand(s), {total_urls} URLs from {source_label} "
        f"(send_email={send_email}, send_telegram={send_telegram})"
    )

    background_tasks.add_task(
        _run_tracked_job,
        run_id,
        background_upload_and_post(
            run_id,
            brands,
            max_posts,
            send_email=send_email,
            send_telegram=send_telegram,
        ),
    )

    return {
        "status": "running",
        "run_id": run_id,
        "brands": len(brands),
        "total_urls": total_urls,
        "links_source": source_label,
        "message": "Daily scheduled scrape + email report started in the background.",
    }


@router.post("/cron/test-email")
async def trigger_test_email(
    request: Request,
    owner_id: str = Depends(require_api_auth),
):
    """Explicit admin-triggered SMTP connectivity test email."""
    enforce_scrape_rate_limit(request)
    ok, detail = await send_daily_report_email(
        subject="ZDCURLCollector — SMTP Test Notification",
        text_body="Your ZDCURLCollector daily SMTP email configuration is active and verified.",
        html_body="<p>Your <b>ZDCURLCollector</b> daily SMTP email configuration is active and verified.</p>",
    )
    if not ok:
        raise HTTPException(status_code=500, detail=detail)
    return {"status": "ok", "detail": detail}
