"""
Instagram Scraper using Playwright
- Uses saved session cookies (login helper must be run first)
- Scrapes public profile/page posts
- Handles infinite scroll to load more posts incrementally to bypass virtualization
"""

import logging
import os
import re
from typing import Optional
from urllib.parse import urlparse

from playwright.async_api import Page

from app.models.schemas import PostItem, ScrapeResponse
from app.scrapers.playwright_base import run_playwright_scrape, save_debug_screenshot
from app.utils.apify_client import get_apify_tokens, run_apify_actor_dataset
from app.utils.platform_detector import is_valid_platform_post_url
from app.utils.security import sanitize_error_message

logger = logging.getLogger(__name__)


def shortcode_to_id(shortcode: str) -> int:
    """
    Decode an Instagram shortcode back into its numeric Media ID.
    Instagram shortcodes are base64url-encoded values of the Media ID.
    The Media ID is a Snowflake ID containing the creation timestamp in its higher bits.
    """
    alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_'
    media_id = 0
    try:
        for char in shortcode:
            media_id = media_id * 64 + alphabet.index(char)
        return media_id
    except ValueError:
        return 0


def shortcode_to_timestamp(shortcode: str) -> float:
    """Extract creation timestamp from Instagram shortcode using its Media ID."""
    media_id = shortcode_to_id(shortcode)
    if not media_id:
        return 0.0
    instagram_epoch = 1314220021721
    timestamp_ms = (media_id >> 23) + instagram_epoch
    return timestamp_ms / 1000.0


async def _scrape_instagram_page(page: Page, url: str, max_posts: int) -> list[PostItem]:
    """Core scraping logic for an Instagram profile."""
    seen_urls: set = set()
    temp_posts: list[PostItem] = []

    logger.info(f"🌐 Navigating to Instagram: {url}")
    await page.goto(url, wait_until="domcontentloaded", timeout=40000)
    await page.wait_for_timeout(3000)

    # Check if redirected to login page
    current_url = page.url
    if "accounts/login" in current_url or "two_factor" in current_url:
        raise ValueError(
            "Instagram redirected to login page. "
            "Your session cookies may be expired or missing. Re-run: python -m app.tools.login_helper instagram"
        )

    # Wait for post elements to render (Instagram is heavily client-side rendered)
    try:
        logger.info("⏳ Waiting for post selectors to appear...")
        await page.wait_for_selector('a[href*="/p/"], a[href*="/reel/"], a[href*="/reels/"]', timeout=10000)
        logger.info("✅ Post selectors appeared.")
    except Exception as e:
        logger.warning(f"⚠️ Timeout waiting for post links: {e}. Profile might be empty or loading slowly.")
        raise RuntimeError(f"Timeout waiting for Instagram post links to appear: {e}")

    await save_debug_screenshot(page, "instagram_loaded")

    # We scroll and collect incrementally to avoid losing posts to DOM virtualization
    scroll_count = max(3, max_posts // 3)
    logger.info(f"⚡ Starting incremental scroll-and-collect loop ({scroll_count} scrolls)...")

    for scroll in range(scroll_count + 1):
        extracted_items = await page.evaluate("""
            () => {
                const elements = Array.from(document.querySelectorAll('main a[href*="/p/"], main a[href*="/reel/"], main a[href*="/reels/"]'));
                return elements.map(el => {
                    const img = el.querySelector('img');
                    return {
                        href: el.href,
                        alt: img ? img.getAttribute('alt') : null,
                        src: img ? img.getAttribute('src') : null
                    };
                });
            }
        """)

        # Parse and collect newly discovered items
        for item in extracted_items:
            url_path = item.get("href")
            if not url_path:
                continue

            # Normalize URL to standard format (e.g. https://www.instagram.com/p/SHORTCODE/)
            match = re.search(r'/(p|reel)/([A-Za-z0-9_-]+)', url_path)
            if not match:
                # Fallback for /reels/shortcode
                match = re.search(r'/reels/([A-Za-z0-9_-]+)', url_path)
                if not match:
                    continue
                post_type = "reel"
                shortcode = match.group(1)
            else:
                post_type = match.group(1)
                shortcode = match.group(2)

            # Normalize p to post for schemas
            normalized_type = "post" if post_type == "p" else "reel"
            clean_url = f"https://www.instagram.com/{post_type}/{shortcode}/"

            if not is_valid_platform_post_url(clean_url, "instagram"):
                continue

            if clean_url in seen_urls:
                continue

            seen_urls.add(clean_url)
            seen_urls.add(url_path)

            caption = item.get("alt")
            thumbnail_url = item.get("src")

            posted_at = None
            try:
                from datetime import datetime, timezone
                ts = shortcode_to_timestamp(shortcode)
                if ts > 0:
                    dt = datetime.fromtimestamp(ts, tz=timezone.utc)
                    posted_at = dt.strftime('%Y-%m-%d %H:%M UTC')
            except Exception:
                pass

            temp_posts.append(PostItem(
                post_url=clean_url,
                caption=caption if caption else None,
                thumbnail_url=thumbnail_url if thumbnail_url else None,
                posted_at=posted_at,
                likes=None,
                platform="instagram",
                type=normalized_type,
            ))
            logger.info(f"  ✓ Found Instagram item: {clean_url} (Type: {normalized_type})")

        # Scroll down incrementally
        if scroll < scroll_count:
            await page.evaluate("window.scrollBy(0, window.innerHeight * 1.5)")
            await page.wait_for_timeout(2500)

    await save_debug_screenshot(page, "instagram_scrolled")

    if not temp_posts:
        raise RuntimeError("No Instagram posts found (profile might be restricted or empty)")

    # Sort all extracted items chronologically by Media ID (newest first)
    def get_sort_key(post_item: PostItem) -> int:
        parts = post_item.post_url.rstrip('/').split('/')
        shortcode_val = parts[-1]
        return shortcode_to_id(shortcode_val)

    logger.info(f"Total extracted {len(temp_posts)} items. Sorting chronologically.")
    temp_posts.sort(key=get_sort_key, reverse=True)

    # Slice the sorted results to the user's requested amount
    posts = temp_posts[:max_posts]
    for p in posts:
        logger.info(f"  ✓ Selected Instagram post: {p.post_url} (Type: {p.type})")

    return posts


def _extract_instagram_username(url: str) -> str:
    """Extract Instagram handle from a profile URL, returning '' for post/reel/explore URLs."""
    parsed = urlparse(url.strip())
    parts = [p for p in parsed.path.split("/") if p]
    if not parts:
        return ""
    reserved = {"p", "reel", "reels", "stories", "explore", "accounts", "tv", "direct"}
    first = parts[0].lstrip("@")
    return "" if first.lower() in reserved else first


async def _scrape_instagram_apify(url: str, max_posts: int) -> list[PostItem]:
    """Optional Apify Instagram Post Scraper fallback when Playwright hits cloud login/rate walls."""
    if not get_apify_tokens("APIFY_INSTAGRAM_TOKEN"):
        return []

    actor_id = os.getenv("APIFY_INSTAGRAM_ACTOR", "apify~instagram-post-scraper").strip()
    username = _extract_instagram_username(url)
    payload = (
        {"username": [username], "resultsLimit": max_posts}
        if username
        else {"directUrls": [url], "resultsLimit": max_posts}
    )
    data = await run_apify_actor_dataset(
        actor_id=actor_id,
        payload=payload,
        preferred_env_keys=("APIFY_INSTAGRAM_TOKEN",),
        timeout_seconds=90.0,
    )
    posts: list[PostItem] = []
    seen: set[str] = set()
    for item in data:
        if not isinstance(item, dict):
            continue
        raw_url = str(item.get("url") or item.get("shortCode") or "")
        if raw_url and not raw_url.startswith("http"):
            raw_url = f"https://www.instagram.com/p/{raw_url.strip('/')}/"
        match = re.search(r"/(p|reel|reels)/([A-Za-z0-9_-]+)", raw_url)
        if not match:
            continue
        kind = "reel" if match.group(1) in ("reel", "reels") else "p"
        canon = f"https://www.instagram.com/{kind}/{match.group(2)}/"
        if canon in seen or not is_valid_platform_post_url(canon, "instagram"):
            continue
        seen.add(canon)
        ts = str(item.get("timestamp") or "")
        posts.append(
            PostItem(
                post_url=canon,
                caption=(str(item.get("caption") or "")[:300].strip() or None),
                thumbnail_url=item.get("displayUrl") or None,
                posted_at=ts[:19] if ts else None,
                platform="instagram",
                type="reel" if kind == "reel" else "post",
            )
        )
        if len(posts) >= max_posts:
            break
    return posts


async def scrape_instagram(url: str, max_posts: int = 20) -> ScrapeResponse:
    """Scrape latest posts from an Instagram profile URL (Playwright primary, Apify token pool fallback)."""
    posts: list[PostItem] = []
    error_msg: Optional[str] = None

    retries = 2 if get_apify_tokens("APIFY_INSTAGRAM_TOKEN") else 3
    try:
        posts = await run_playwright_scrape(
            platform="instagram",
            scrape_fn=lambda page: _scrape_instagram_page(page, url, max_posts),
            max_retries=retries,
        )
    except Exception as e:
        safe_err = sanitize_error_message(str(e))
        logger.warning(f"⚠️ Instagram Playwright attempt failed ({safe_err}); checking Apify fallback...")
        try:
            posts = await _scrape_instagram_apify(url, max_posts)
        except Exception as apify_err:
            logger.warning(f"⚠️ Instagram Apify fallback failed: {sanitize_error_message(str(apify_err))}")
        if not posts:
            if isinstance(e, ValueError):
                raise
            raise RuntimeError(f"Instagram scraping failed: {safe_err}")

    return ScrapeResponse(
        platform="instagram",
        profile_url=url,
        posts_found=len(posts),
        posts=posts,
        scrape_status="success" if not error_msg else "partial",
        message=error_msg,
    )
