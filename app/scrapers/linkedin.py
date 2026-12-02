"""
LinkedIn Scraper
- Tier 1: Playwright Chromium with disk session or LINKEDIN_LI_AT / LINKEDIN_SESSION_B64 env cookies
- Tier 2: Apify fallback via APIFY_LINKEDIN_TOKEN / APIFY_TOKEN when authwall or missing session blocks Playwright
- Tier 3: Public company page guest HTML scan (best-effort)
- Normalizes and validates every post URL without fabricating post URLs
"""

import logging
import os
import re
from typing import Optional
from urllib.parse import urlparse

import httpx
from playwright.async_api import Page

from app.models.schemas import PostItem, ScrapeResponse
from app.scrapers.playwright_base import run_playwright_scrape, save_debug_screenshot
from app.utils.date_parser import parse_relative_date
from app.utils.platform_detector import is_valid_platform_post_url
from app.utils.security import sanitize_error_message
from app.utils.session_manager import has_persistent_profiles, session_exists

logger = logging.getLogger(__name__)

_HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}


def _get_linkedin_posts_url(profile_url: str) -> str:
    """Build the correct posts feed URL for both personal and company pages."""
    url = profile_url.strip().rstrip("/")
    url = re.sub(
        r"https?://(?!www\.)[a-z]{2,3}\.linkedin\.com",
        "https://www.linkedin.com",
        url,
    )

    if "/company/" in url:
        match = re.search(r"(https://(?:www\.)?linkedin\.com/company/[^/?#]+)", url)
        base = match.group(1).rstrip("/") if match else url
        return f"{base}/posts/?feedView=all"

    if "/in/" in url:
        match = re.search(r"(https://(?:www\.)?linkedin\.com/in/[^/?#]+)", url)
        base = match.group(1).rstrip("/") if match else url
        return f"{base}/recent-activity/all/"

    if "/school/" in url:
        match = re.search(r"(https://(?:www\.)?linkedin\.com/school/[^/?#]+)", url)
        base = match.group(1).rstrip("/") if match else url
        return f"{base}/posts/?feedView=all"

    return url.rstrip("/") + "/posts/?feedView=all"


def _urn_to_url(urn: str) -> Optional[str]:
    """Convert a LinkedIn URN string to a canonical post URL."""
    for kind in ("activity", "ugcPost", "share"):
        m = re.search(rf"urn:li:{kind}:(\d+)", urn or "")
        if m:
            return f"https://www.linkedin.com/feed/update/urn:li:{kind}:{m.group(1)}/"
    return None


def _canonicalize_linkedin_url(raw_url: str) -> Optional[str]:
    """Strip tracking parameters and verify valid canonical LinkedIn post URL."""
    if not raw_url or not isinstance(raw_url, str):
        return None
    cleaned = raw_url.strip().split("?")[0].split("#")[0].rstrip("/")
    if not cleaned:
        return None
    cleaned = re.sub(
        r"^https?://(?:[a-z]{2,3}\.)?linkedin\.com",
        "https://www.linkedin.com",
        cleaned,
        flags=re.IGNORECASE,
    )
    if "/feed/update/" in cleaned and not cleaned.endswith("/"):
        cleaned += "/"
    if not is_valid_platform_post_url(cleaned, "linkedin"):
        return None
    parsed = urlparse(cleaned)
    if not any(seg in parsed.path for seg in ("/posts/", "/feed/update/", "/pulse/")):
        return None
    return cleaned


def _extract_linkedin_sequence_id(url: str) -> int:
    """Extract the numeric sequence ID from a LinkedIn post URL."""
    m = re.search(r"(?:activity|ugcPost|share)[:\-](\d+)", url)
    if m:
        return int(m.group(1))
    digits = re.findall(r"\d+", url)
    return int(digits[-1]) if digits else 0


async def _extract_linkedin_post_urls(page, max_posts: int) -> list[dict]:
    """Multi-strategy LinkedIn post URL extractor."""
    collected = []

    try:
        urns_and_urls = await page.evaluate("""
            () => {
                const results = [];
                const selectors = [
                    '[data-urn*="activity"]',
                    '[data-urn*="ugcPost"]',
                    '[data-urn*="share"]',
                    'article[data-id]',
                    '.feed-shared-update-v2[data-urn]',
                    '.occludable-update[data-urn]',
                ];
                const seen = new Set();
                for (const sel of selectors) {
                    const els = document.querySelectorAll(sel);
                    for (const el of els) {
                        const urn = el.getAttribute('data-urn') || el.getAttribute('data-id');
                        if (urn && !seen.has(urn)) {
                            seen.add(urn);
                            let postUrl = '';
                            const links = Array.from(el.querySelectorAll('a[href]'));
                            for (const a of links) {
                                const href = a.href || '';
                                if (href.includes('/posts/') || href.includes('/feed/update/urn:li:')) {
                                    postUrl = href;
                                    break;
                                }
                            }
                            const subDesc = el.querySelector('.feed-shared-actor__sub-description, [class*="sub-description"]');
                            let timeText = '';
                            if (subDesc) {
                                const hiddenSpan = subDesc.querySelector('.visually-hidden');
                                timeText = hiddenSpan ? hiddenSpan.innerText : subDesc.innerText;
                            }
                            results.push({ urn, postUrl, timeText });
                        }
                    }
                }
                return results;
            }
        """)

        for item in urns_and_urls:
            if len(collected) >= max_posts:
                break
            candidate = _canonicalize_linkedin_url(item.get("postUrl") or "") or _urn_to_url(item.get("urn", ""))
            if candidate:
                time_txt = item.get("timeText", "")
                posted_at = parse_relative_date(time_txt) if time_txt else None
                collected.append({"url": candidate, "posted_at": posted_at})

        if collected:
            return collected
    except Exception as e:
        logger.error(f"[LinkedIn] Strategy 1 failed: {e}")

    try:
        links = await page.evaluate("() => [...document.querySelectorAll('a[href]')].map(a => a.href)")
        seen = set()
        for link in links:
            if len(collected) >= max_posts:
                break
            canon = _canonicalize_linkedin_url(link)
            if canon and canon not in seen:
                seen.add(canon)
                collected.append({"url": canon, "posted_at": None})
        if collected:
            return collected
    except Exception as e:
        logger.error(f"[LinkedIn] Strategy 2 failed: {e}")

    try:
        content = await page.content()
        urns_found = re.findall(r"urn:li:(?:activity|ugcPost|share):\d+", content)
        seen = set()
        for urn in urns_found:
            if len(collected) >= max_posts:
                break
            if urn not in seen:
                seen.add(urn)
                canon = _urn_to_url(urn)
                if canon:
                    collected.append({"url": canon, "posted_at": None})
        if collected:
            return collected
    except Exception as e:
        logger.error(f"[LinkedIn] Strategy 3 failed: {e}")

    return collected


async def _scrape_linkedin_page(page: Page, url: str, max_posts: int) -> list[PostItem]:
    posts: list[PostItem] = []
    posts_url = _get_linkedin_posts_url(url)
    logger.info(f"LinkedIn target URL: {posts_url}")

    await page.add_init_script("""
        window.__copiedText = "";
        navigator.clipboard.writeText = async (text) => {
            window.__copiedText = text;
            return Promise.resolve();
        };
    """)

    await page.goto(posts_url, wait_until="domcontentloaded", timeout=35000)
    try:
        await page.wait_for_selector("main, [role='main'], .scaffold-layout__main", timeout=10000)
    except Exception:
        pass
    await page.wait_for_timeout(3000)

    for i in range(4):
        current_url = page.url
        if "/login" not in current_url and "/authwall" not in current_url and "/checkpoint" not in current_url:
            break
        logger.info(f"⏳ Waiting for LinkedIn auth check ({i + 1}/4): {current_url}")
        await page.wait_for_timeout(1000)

    current_url = page.url
    if any(gate in current_url for gate in ("/login", "/authwall", "/checkpoint")):
        raise ValueError(
            "LinkedIn redirected to authwall/login — configure LINKEDIN_LI_AT or LINKEDIN_SESSION_B64"
        )

    if current_url.startswith("chrome-error://") or current_url == "about:blank":
        raise RuntimeError(f"LinkedIn failed to load ({current_url})")

    await save_debug_screenshot(page, "linkedin_loaded")

    collected_posts = []
    seen = set()
    for _scroll in range(4):
        await page.evaluate("window.scrollTo(0, (document.body || document.documentElement).scrollHeight)")
        await page.wait_for_timeout(1800)

        new_items = await _extract_linkedin_post_urls(page, max_posts * 3)
        for item in new_items:
            u = item["url"]
            if u not in seen:
                seen.add(u)
                collected_posts.append(item)
        if len(collected_posts) >= max_posts:
            break

    await save_debug_screenshot(page, "linkedin_scrolled")
    collected_posts.sort(key=lambda x: _extract_linkedin_sequence_id(x["url"]), reverse=True)

    if not collected_posts:
        title = await page.title()
        await save_debug_screenshot(page, "linkedin_zero_posts")
        raise RuntimeError(
            f"LinkedIn: 0 posts extracted on {posts_url} (page title: '{title[:60]}')"
        )

    resolved_posts = []
    for item in collected_posts[:max_posts]:
        u = item["url"]
        posted_at = item["posted_at"]
        if "/posts/" in u and "activity-" in u:
            resolved_posts.append({"url": u, "posted_at": posted_at})
            continue

        seq_id = _extract_linkedin_sequence_id(u)
        desc_url = None
        if seq_id:
            try:
                container = await page.query_selector(f'[data-urn*="{seq_id}"], [data-id*="{seq_id}"]')
                if container:
                    trigger = await container.query_selector(
                        "button.feed-shared-control-menu__trigger, button[aria-label*='control menu'], button[aria-label*='more options']"
                    )
                    if trigger:
                        await trigger.click()
                        await page.wait_for_timeout(600)
                        copy_btn = await page.query_selector(
                            ".option-share-via, li.option-share-via div[role='button'], "
                            ".feed-shared-control-menu__dropdown-item:has-text('Copy link to post')"
                        )
                        if copy_btn:
                            await copy_btn.click()
                            await page.wait_for_timeout(600)
                            copied = await page.evaluate("window.__copiedText")
                            desc_url = _canonicalize_linkedin_url(copied or "")
                        if not desc_url:
                            await trigger.click()
            except Exception as e:
                logger.debug(f"Failed to resolve descriptive LinkedIn link for {seq_id}: {e}")

        resolved_posts.append({"url": desc_url or u, "posted_at": posted_at})

    for item in resolved_posts:
        if is_valid_platform_post_url(item["url"], "linkedin"):
            posts.append(
                PostItem(
                    post_url=item["url"],
                    caption=None,
                    thumbnail_url=None,
                    posted_at=item["posted_at"],
                    likes=None,
                    platform="linkedin",
                    type="post",
                )
            )

    if posts:
        logger.info(f"LinkedIn: found {len(posts)} posts. Latest: {posts[0].post_url}")
    return posts


async def _scrape_linkedin_apify(url: str, max_posts: int) -> list[PostItem]:
    """Fallback LinkedIn scraping via Apify when APIFY_LINKEDIN_TOKEN / APIFY_TOKEN is set."""
    token = os.getenv("APIFY_LINKEDIN_TOKEN", "").strip() or os.getenv("APIFY_TOKEN", "").strip()
    if not token:
        return []

    actor_id = os.getenv("APIFY_LINKEDIN_ACTOR", "harvestapi~linkedin-company-posts").strip()
    apify_url = f"https://api.apify.com/v2/acts/{actor_id}/run-sync-get-dataset-items"
    payload = {
        "targetUrls": [url],
        "urls": [url],
        "maxPosts": max_posts,
        "resultsLimit": max_posts,
    }

    logger.info(f"🚀 [Apify] Running LinkedIn Scraper ({actor_id}) for: {url}")
    async with httpx.AsyncClient(timeout=90.0) as client:
        response = await client.post(
            apify_url,
            json=payload,
            headers={"Authorization": f"Bearer {token}"},
        )
        if response.status_code not in (200, 201):
            raise RuntimeError(f"Apify LinkedIn returned status {response.status_code}")

        data = response.json()
        if not isinstance(data, list):
            return []

        posts: list[PostItem] = []
        seen: set[str] = set()
        for item in data:
            if not isinstance(item, dict):
                continue
            raw_url = (
                item.get("linkedinUrl")
                or item.get("postUrl")
                or item.get("shareUrl")
                or item.get("url")
                or _urn_to_url(str(item.get("urn") or ""))
                or ""
            )
            post_url = _canonicalize_linkedin_url(raw_url)
            if not post_url or post_url in seen:
                continue
            seen.add(post_url)

            caption = item.get("text") or item.get("commentary") or item.get("content") or ""
            raw_date = str(item.get("postedAt") or item.get("postedDate") or item.get("time") or "")
            parsed_date = ""
            if raw_date:
                iso_match = re.match(r"(\d{4}-\d{2}-\d{2})", raw_date)
                parsed_date = iso_match.group(1) if iso_match else parse_relative_date(raw_date)

            posts.append(
                PostItem(
                    post_url=post_url,
                    caption=str(caption)[:300].strip() or None,
                    posted_at=parsed_date or None,
                    platform="linkedin",
                    type="post",
                )
            )
            if len(posts) >= max_posts:
                break

        logger.info(f"✅ [Apify] LinkedIn extracted {len(posts)} post(s)")
        return posts


async def _scrape_linkedin_public_html(url: str, max_posts: int) -> list[PostItem]:
    """Best-effort HTTP check on public LinkedIn pages before declaring total authwall failure."""
    parsed = urlparse(url.strip())
    if "/company/" not in parsed.path and "/school/" not in parsed.path:
        return []
    target = f"https://www.linkedin.com{parsed.path.rstrip('/')}/"
    async with httpx.AsyncClient(timeout=12.0, follow_redirects=True, headers=_HTTP_HEADERS) as client:
        resp = await client.get(target)
        final_url = str(resp.url).lower()
        if resp.status_code != 200 or any(g in final_url for g in ("/authwall", "/login", "/checkpoint")):
            return []
        urns = re.findall(r"urn:li:(?:activity|ugcPost|share):\d+", resp.text)
        posts: list[PostItem] = []
        seen: set[str] = set()
        for urn in urns:
            post_url = _urn_to_url(urn)
            if post_url and post_url not in seen and is_valid_platform_post_url(post_url, "linkedin"):
                seen.add(post_url)
                posts.append(PostItem(post_url=post_url, platform="linkedin", type="post"))
                if len(posts) >= max_posts:
                    break
        return posts


async def scrape_linkedin(url: str, max_posts: int = 20) -> ScrapeResponse:
    """Scrape latest posts from a LinkedIn profile or company page with cloud fallbacks."""
    posts: list[PostItem] = []
    errors: list[str] = []
    has_session = has_persistent_profiles("linkedin") or session_exists("linkedin")

    # Tier 1: Playwright authenticated session (if session/cookies configured locally or via env)
    if has_session:
        try:
            posts = await run_playwright_scrape(
                platform="linkedin",
                scrape_fn=lambda page: _scrape_linkedin_page(page, url, max_posts),
                max_retries=2,
            )
        except Exception as e:
            errors.append(sanitize_error_message(str(e)))
            logger.warning(f"⚠️ LinkedIn Playwright attempt failed: {errors[-1]}")

    # Tier 2: Apify fallback if session missing or Playwright blocked
    if not posts:
        try:
            posts = await _scrape_linkedin_apify(url, max_posts)
        except Exception as e:
            errors.append(sanitize_error_message(str(e)))
            logger.warning(f"⚠️ LinkedIn Apify fallback failed: {errors[-1]}")

    # Tier 3: Public guest company page HTML fallback + unauthenticated Playwright check
    if not posts:
        try:
            posts = await _scrape_linkedin_public_html(url, max_posts)
        except Exception as e:
            errors.append(sanitize_error_message(str(e)))

    if not posts and not has_session:
        try:
            posts = await run_playwright_scrape(
                platform="linkedin",
                scrape_fn=lambda page: _scrape_linkedin_page(page, url, max_posts),
                max_retries=1,
            )
        except Exception as e:
            errors.append(sanitize_error_message(str(e)))

    if not posts:
        if not has_session:
            raise ValueError(
                "LinkedIn requires session cookies on cloud hosts (authwall blocked): "
                "set LINKEDIN_LI_AT or LINKEDIN_SESSION_B64 (or APIFY_LINKEDIN_TOKEN) in Render Environment Variables."
            )
        raise RuntimeError(
            f"LinkedIn scraping failed: {errors[-1] if errors else 'no posts retrieved'}"
        )

    return ScrapeResponse(
        platform="linkedin",
        profile_url=url,
        posts_found=len(posts),
        posts=posts,
        scrape_status="success",
        message=None,
    )
