"""
Pinterest Scraper
- Strategy 0: Fast public RSS / HTML pre-flight (no Chromium RAM on Render Free)
- Strategy 1: Playwright Chromium fallback (with disk or PINTEREST_SESS / PINTEREST_SESSION_B64 cookies)
- Canonicalizes pin URLs to https://www.pinterest.com/pin/<id>/ without fabricating IDs
"""

import email.utils
import html as html_lib
import logging
import re
import xml.etree.ElementTree as ET
from datetime import timezone
from typing import Optional
from urllib.parse import urlparse

import httpx
from playwright.async_api import Page

from app.models.schemas import PostItem, ScrapeResponse
from app.scrapers.playwright_base import run_playwright_scrape, save_debug_screenshot
from app.utils.platform_detector import detect_platform, is_valid_platform_post_url
from app.utils.security import sanitize_error_message

logger = logging.getLogger(__name__)

_HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}


def normalize_pinterest_url(url: str) -> str:
    """Normalize a Pinterest profile URL to have a trailing slash and www subdomain."""
    url = url.strip().rstrip("/")
    url = re.sub(
        r"https?://(?!www\.)[a-z]{2,3}\.pinterest\.",
        "https://www.pinterest.",
        url,
    )
    if "/pin/" in url:
        return url
    return url + "/"


def canonicalize_pin_url(raw_url: str) -> Optional[str]:
    """Extract numeric pin ID from a Pinterest URL and return canonical https://www.pinterest.com/pin/<id>/."""
    if not raw_url:
        return None
    cleaned = raw_url.strip()
    if cleaned.startswith(("http://", "https://")) and detect_platform(cleaned) != "pinterest":
        return None
    m = re.search(r"/pin/(\d{5,})", cleaned)
    if not m:
        return None
    candidate = f"https://www.pinterest.com/pin/{m.group(1)}/"
    return candidate if is_valid_platform_post_url(candidate, "pinterest") else None


def _build_created_url(profile_url: str) -> str:
    """Build a direct URL to the /_created/ tab of a Pinterest profile."""
    parsed = urlparse(profile_url)
    path = parsed.path.rstrip("/")
    path = re.sub(r"/_(saved|created)$", "", path)
    return f"https://www.pinterest.com{path}/_created/"


def _extract_username_from_url(url: str) -> str:
    """Extract the Pinterest username from a profile URL."""
    parsed = urlparse(url)
    parts = [p for p in parsed.path.split("/") if p and not p.startswith("_")]
    return parts[0] if parts else ""


def _build_rss_candidates(profile_url: str) -> list[str]:
    parsed = urlparse(normalize_pinterest_url(profile_url))
    parts = [p for p in parsed.path.split("/") if p and not p.startswith("_")]
    candidates: list[str] = []
    if len(parts) >= 2:
        candidates.append(f"https://www.pinterest.com/{parts[0]}/{parts[1]}.rss")
    if len(parts) >= 1:
        candidates.append(f"https://www.pinterest.com/{parts[0]}/feed.rss")
    return list(dict.fromkeys(candidates))


def _parse_rss_feed(xml_bytes: bytes, max_posts: int) -> list[PostItem]:
    """Parse Pinterest RSS XML safely (rejecting DTD/ENTITY declarations)."""
    if not xml_bytes or len(xml_bytes) > 2_000_000:
        return []
    upper_head = xml_bytes[:4096].upper()
    if b"<!ENTITY" in upper_head or b"<!DOCTYPE" in upper_head:
        return []

    root = ET.fromstring(xml_bytes)
    items = root.findall(".//item")
    posts: list[PostItem] = []
    seen: set[str] = set()

    for item in items:
        if len(posts) >= max_posts:
            break
        link_el = item.find("link")
        raw_link = (link_el.text or "").strip() if link_el is not None else ""
        pin_url = canonicalize_pin_url(raw_link)
        if not pin_url or pin_url in seen:
            continue
        seen.add(pin_url)

        title_el = item.find("title")
        desc_el = item.find("description")
        raw_title = (title_el.text or "").strip() if title_el is not None else ""
        raw_desc = (desc_el.text or "").strip() if desc_el is not None else ""

        thumb = None
        if raw_desc:
            img_match = re.search(r'<img[^>]+src=["\']([^"\']+)["\']', raw_desc, re.IGNORECASE)
            if img_match:
                thumb = html_lib.unescape(img_match.group(1))

        clean_desc = re.sub(r"<[^>]+>", " ", html_lib.unescape(raw_desc)).strip()
        caption = raw_title or clean_desc or None
        if caption:
            caption = " ".join(caption.split())[:300]

        pub_el = item.find("pubDate")
        posted_at = None
        if pub_el is not None and pub_el.text:
            try:
                dt = email.utils.parsedate_to_datetime(pub_el.text.strip())
                if dt.tzinfo is not None:
                    dt = dt.astimezone(timezone.utc)
                posted_at = dt.strftime("%Y-%m-%dT%H:%M:%S")
            except Exception:
                posted_at = None

        posts.append(
            PostItem(
                post_url=pin_url,
                caption=caption,
                thumbnail_url=thumb,
                posted_at=posted_at,
                likes=None,
                platform="pinterest",
                type="post",
            )
        )

    return posts


async def _fetch_pinterest_http_fallback(url: str, max_posts: int) -> list[PostItem]:
    """
    Fast HTTP pre-flight for Pinterest public RSS feeds (e.g. /<user>/feed.rss).
    Avoids Playwright cold-start timeouts when public RSS data is available.
    """
    rss_urls = _build_rss_candidates(url)
    if not rss_urls:
        return []

    async with httpx.AsyncClient(timeout=12.0, follow_redirects=True, headers=_HTTP_HEADERS) as client:
        for rss_url in rss_urls:
            try:
                resp = await client.get(rss_url)
                if resp.status_code != 200 or "/login" in str(resp.url).lower():
                    continue
                if b"<rss" not in resp.content[:512].lower() and b"<feed" not in resp.content[:512].lower():
                    continue
                posts = _parse_rss_feed(resp.content, max_posts)
                if posts:
                    logger.info(f"✅ [Pinterest RSS] Extracted {len(posts)} pin(s) via {rss_url}")
                    return posts
            except Exception as e:
                logger.debug(f"Pinterest RSS check failed for {rss_url}: {type(e).__name__}")
    return []


async def _dismiss_login_modal(page: Page) -> None:
    """Try to dismiss Pinterest's login modal if present."""
    try:
        login_modal = await page.query_selector(
            '[data-test-id="sidebarLogin"], [id="loginDialog"], [data-test-id="login-modal"]'
        )
        if login_modal:
            close_btn = await page.query_selector(
                '[data-test-id="closeup-close-button"], button[aria-label="Close"]'
            )
            if close_btn:
                await close_btn.click()
                await page.wait_for_timeout(600)
            else:
                await page.keyboard.press("Escape")
                await page.wait_for_timeout(400)
            logger.info("Dismissed Pinterest login modal")
    except Exception:
        pass


def _is_login_redirect(current_url: str) -> bool:
    lower = (current_url or "").lower()
    return "/login" in lower or "/_/_/login" in lower or "accounts.google.com" in lower


async def _extract_pins_from_page(page: Page) -> list[dict]:
    """Extract pin data from the current page DOM, filtering out board covers, profile headers, and suggested pins."""
    try:
        return await page.evaluate("""
            () => {
                const pins = [];
                const seenHrefs = new Set();
                const links = document.querySelectorAll('a[href*="/pin/"]');

                for (const link of links) {
                    const href = link.href;
                    if (!href || !href.includes('/pin/')) continue;

                    const pinMatch = href.match(/\\/pin\\/(\\d+)/);
                    if (!pinMatch) continue;
                    const pinId = pinMatch[1];
                    if (seenHrefs.has(pinId)) continue;

                    const isBoardCover = link.closest(
                        '[data-test-id="board-cover"], ' +
                        '[data-test-id="board-card"], ' +
                        '[data-test-id="boardCard"], ' +
                        '[class*="boardCover"], ' +
                        '[class*="BoardCover"], ' +
                        '[class*="board-cover"], ' +
                        '[class*="boardRepTitle"], ' +
                        '[class*="BoardRep"]'
                    );
                    if (isBoardCover) continue;

                    const isProfileHeader = link.closest(
                        '[data-test-id="profile-header"], ' +
                        '[data-test-id="profileHeader"], ' +
                        '[class*="profileHeader"], ' +
                        '[class*="ProfileHeader"], ' +
                        '[class*="userProfileHeader"], ' +
                        'header'
                    );
                    if (isProfileHeader) continue;

                    const isSuggested = link.closest(
                        '[data-test-id="related-pins"], ' +
                        '[data-test-id="moreLikeThis"], ' +
                        '[class*="RelatedPins"], ' +
                        '[class*="relatedPins"]'
                    );
                    if (isSuggested) continue;

                    const rect = link.getBoundingClientRect();
                    if (rect.width > 0 && rect.width < 50) continue;
                    if (rect.height > 0 && rect.height < 50) continue;

                    const isNav = link.closest('nav, [role="navigation"], [data-test-id="sidebar"]');
                    if (isNav) continue;

                    seenHrefs.add(pinId);

                    const img = link.querySelector('img');
                    const thumbnail = img ? (img.src || img.dataset.src) : null;
                    const caption = img ? img.alt : null;
                    const text = link.innerText || '';
                    const hasDuration = !!text.match(/\\d+:\\d+/);
                    const isVideoSrc = thumbnail ? (thumbnail.includes('/videos/') || thumbnail.includes('video')) : false;

                    pins.push({
                        url: href,
                        thumbnail: thumbnail,
                        caption: caption,
                        is_video: hasDuration || isVideoSrc
                    });
                }
                return pins;
            }
        """)
    except Exception as e:
        logger.warning(f"Pin extraction error: {e}")
        return []


def _pins_to_posts(
    pins: list[dict],
    seen_urls: set,
    current_posts: list[PostItem],
    max_posts: int,
) -> list[PostItem]:
    """Convert raw pin dicts to canonical PostItem objects, deduplicating."""
    new_posts: list[PostItem] = []

    for pin in pins:
        if len(current_posts) + len(new_posts) >= max_posts:
            break

        url = pin.get("url", "")
        clean_url = canonicalize_pin_url(url)
        if not clean_url:
            continue

        if clean_url in seen_urls or url in seen_urls:
            continue

        seen_urls.add(url)
        seen_urls.add(clean_url)

        caption = pin.get("caption")
        if caption and (caption.lower() == "pin image" or len(caption) < 3):
            caption = None

        thumbnail = pin.get("thumbnail")
        if thumbnail and ("placeholder" in thumbnail or "icon" in thumbnail.lower()):
            thumbnail = None

        is_video = pin.get("is_video", False)
        post_type = "reel" if is_video else "post"

        new_posts.append(
            PostItem(
                post_url=clean_url,
                caption=caption,
                thumbnail_url=thumbnail,
                posted_at=None,
                likes=None,
                platform="pinterest",
                type=post_type,
            )
        )
        logger.debug(f"  ✓ Pinterest pin: {clean_url}")

    return new_posts


async def _scrape_pinterest_page(page: Page, url: str, max_posts: int) -> list[PostItem]:
    """Core Pinterest Playwright scraping logic with bounded timeouts and login-gate detection."""
    posts: list[PostItem] = []
    seen_urls: set[str] = set()

    created_url = _build_created_url(url)
    logger.info(f"🌐 Navigating directly to Pinterest Created tab: {created_url}")
    await page.goto(created_url, wait_until="domcontentloaded", timeout=25000)
    await page.wait_for_timeout(2500)

    if _is_login_redirect(page.url):
        raise ValueError(
            "Pinterest redirected to login page. Configure PINTEREST_SESS or PINTEREST_SESSION_B64."
        )

    await _dismiss_login_modal(page)
    await save_debug_screenshot(page, "pinterest_created_direct")

    try:
        await page.wait_for_selector('a[href*="/pin/"]', timeout=6000)
    except Exception:
        logger.info("No pin links immediately visible on /_created/ tab")

    pins = await _extract_pins_from_page(page)
    logger.info(f"📋 Found {len(pins)} pins on /_created/ URL")

    # Strategy B: Base profile URL & Created tab click
    if not pins:
        logger.info(f"🌐 Created tab empty, trying base profile: {url}")
        await page.goto(url, wait_until="domcontentloaded", timeout=25000)
        await page.wait_for_timeout(2500)
        if _is_login_redirect(page.url):
            raise ValueError(
                "Pinterest redirected to login page. Configure PINTEREST_SESS or PINTEREST_SESSION_B64."
            )
        await _dismiss_login_modal(page)

        try:
            created_tab = await page.query_selector(
                'a[href*="/_created"], [data-test-id="created-tab"]'
            )
            if created_tab:
                await created_tab.click()
                await page.wait_for_timeout(2500)
                try:
                    await page.wait_for_selector('a[href*="/pin/"]', timeout=5000)
                except Exception:
                    pass
            pins = await _extract_pins_from_page(page)
        except Exception as e:
            logger.debug(f"Created tab click failed: {e}")

    # Strategy C: First public board fallback
    if not pins:
        username = _extract_username_from_url(url)
        if username:
            board_links = await page.evaluate("""
                (boardUsername) => {
                    const links = Array.from(document.querySelectorAll('a[href]'));
                    const uname = (boardUsername || "").toLowerCase();
                    const boards = [];
                    for (let a of links) {
                        const href = a.href;
                        if (!href) continue;
                        try {
                            const urlObj = new URL(href);
                            const pathParts = urlObj.pathname.split('/').filter(Boolean);
                            if (pathParts.length === 2 && pathParts[0].toLowerCase() === uname) {
                                const bName = pathParts[1].toLowerCase();
                                if (!["_created", "_saved", "_pins", "_boards", "feedback", "pins", "saved", "created"].includes(bName)) {
                                    boards.push(href);
                                }
                            }
                        } catch (e) {}
                    }
                    return boards;
                }
            """, username)
            if board_links:
                first_board = board_links[0]
                logger.info(f"📋 Found {len(board_links)} boards. Trying first board: {first_board}")
                await page.goto(first_board, wait_until="domcontentloaded", timeout=25000)
                await page.wait_for_timeout(2500)
                if not _is_login_redirect(page.url):
                    await _dismiss_login_modal(page)
                    pins = await _extract_pins_from_page(page)

    # Strategy D: Embedded JSON / HTML fallback
    if not pins:
        try:
            content = await page.content()
            pin_ids = re.findall(r"https://(?:[a-z0-9-]+\.)?pinterest\.[a-z.]+/pin/(\d{5,})", content)
            pin_ids += re.findall(r'\\?/pin\\?/(\d{5,})', content)
            for pid in dict.fromkeys(pin_ids):
                if len(pins) >= max_posts:
                    break
                pins.append({
                    "url": f"https://www.pinterest.com/pin/{pid}/",
                    "thumbnail": None,
                    "caption": None,
                    "is_video": False,
                })
            if pins:
                logger.info(f"📋 Embedded HTML fallback found {len(pins)} pin URL(s)")
        except Exception as e:
            logger.debug(f"Pinterest HTML fallback failed: {e}")

    # Scroll cleanly up to target count
    scroll_rounds = max(2, min(5, (max_posts + 3) // 4))
    last_count = 0
    for scroll_i in range(scroll_rounds):
        new_posts = _pins_to_posts(pins, seen_urls, posts, max_posts)
        posts.extend(new_posts)
        if len(posts) >= max_posts:
            break
        if len(posts) == last_count and scroll_i >= 1:
            break
        last_count = len(posts)
        await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        await page.wait_for_timeout(1800)
        pins = await _extract_pins_from_page(page)

    await save_debug_screenshot(page, "pinterest_done")
    return posts[:max_posts]


async def scrape_pinterest(url: str, max_posts: int = 20) -> ScrapeResponse:
    """Scrape latest pins from a Pinterest public board or profile."""
    url = normalize_pinterest_url(url)
    posts: list[PostItem] = []
    error_msg: Optional[str] = None

    # Tier 1: Fast HTTP RSS feed pre-flight
    try:
        posts = await _fetch_pinterest_http_fallback(url, max_posts)
    except Exception as rss_err:
        logger.debug(f"Pinterest RSS pre-flight skipped: {rss_err}")

    # Tier 2: Playwright browser fallback if RSS returned no pins
    if not posts:
        try:
            posts = await run_playwright_scrape(
                platform="pinterest",
                scrape_fn=lambda page: _scrape_pinterest_page(page, url, max_posts),
                max_retries=2,
            )
        except ValueError:
            raise
        except Exception as e:
            safe_err = sanitize_error_message(str(e))
            logger.exception(f"Pinterest scraping failed: {safe_err}")
            if not posts:
                raise RuntimeError(f"Pinterest scraping failed: {safe_err}")
            error_msg = safe_err

    return ScrapeResponse(
        platform="pinterest",
        profile_url=url,
        posts_found=len(posts),
        posts=posts,
        scrape_status="success" if not error_msg else "partial",
        message=error_msg or ("no_posts_found" if not posts else None),
    )
