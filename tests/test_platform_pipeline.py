"""
Regression & pipeline reliability tests for Pinterest, LinkedIn, Instagram, Facebook,
YouTube, canonical URL validation, partial success, retry safety, and dashboard rendering.
All external HTTP/Playwright/Telegram calls are mocked.
"""

import asyncio
import base64
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


@pytest.fixture
def pipeline_env(tmp_path, monkeypatch):
    from app.telegram_bot import dedup as dedup_mod
    from app.telegram_bot import ui_api as ui_mod
    from app.utils import apify_client as _apify_mod  # ensure imported before delenv
    from app.utils import config as _cfg_mod
    from app.utils import health as health_mod
    from app.utils import security as sec_mod
    from app.utils import session_manager as sm_mod

    monkeypatch.chdir(tmp_path)
    (tmp_path / "static").mkdir(exist_ok=True)
    for asset in ("index.html", "login.html"):
        (tmp_path / "static" / asset).write_text(
            (PROJECT_ROOT / "static" / asset).read_text(encoding="utf-8"),
            encoding="utf-8",
        )
    (tmp_path / "output").mkdir(exist_ok=True)
    (tmp_path / "data").mkdir(exist_ok=True)
    (tmp_path / "logs").mkdir(exist_ok=True)
    (tmp_path / "sessions").mkdir(exist_ok=True)

    monkeypatch.setattr(dedup_mod, "DEDUP_PATH", tmp_path / "data" / "sent_posts.json")
    monkeypatch.setattr(sm_mod, "SESSIONS_DIR", tmp_path / "sessions")
    monkeypatch.setattr(sm_mod, "PROFILES_DIR", tmp_path / "sessions" / "profiles")
    monkeypatch.setattr(ui_mod, "active_runs", {})
    ui_mod.clear_runtime_job_state()
    sec_mod.clear_all_auth_state()

    monkeypatch.setenv("ACCESS_PASSWORD", "PipelineTestPass!123")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "0000000000:TEST_TOKEN_DO_NOT_USE")
    monkeypatch.setenv("TELEGRAM_CHANNEL_ID", "-1009999999999")
    for k in (
        "LINKEDIN_LI_AT",
        "LINKEDIN_JSESSIONID",
        "LINKEDIN_SESSION_B64",
        "PINTEREST_SESS",
        "PINTEREST_SESSION_B64",
        "INSTAGRAM_SESSIONID",
    ):
        monkeypatch.delenv(k, raising=False)
    for k in list(os.environ):
        if k.startswith("APIFY_"):
            monkeypatch.delenv(k, raising=False)

    yield tmp_path
    ui_mod.clear_runtime_job_state()
    sec_mod.clear_all_auth_state()


def test_cloud_env_session_injection_and_xxe_guard(pipeline_env, monkeypatch):
    from app.scrapers import pinterest as pin_mod
    from app.utils import session_manager as sm_mod

    assert sm_mod.load_session("linkedin") is None
    monkeypatch.setenv("LINKEDIN_LI_AT", "env_li_at_cookie_value")
    monkeypatch.setenv("LINKEDIN_JSESSIONID", "ajax:12345")
    assert sm_mod.session_exists("linkedin")
    cookies = sm_mod.load_cookies("linkedin")
    assert len(cookies) == 2
    assert {c["name"] for c in cookies} == {"li_at", "JSESSIONID"}
    assert all(c["sameSite"] in ("Strict", "Lax", "None") for c in cookies)

    payload_b64 = base64.b64encode(
        json.dumps([{"name": "_pinterest_sess", "value": "p_val"}]).encode()
    ).decode()
    monkeypatch.setenv("PINTEREST_SESSION_B64", payload_b64)
    p_cookies = sm_mod.load_cookies("pinterest")
    assert len(p_cookies) == 1
    assert p_cookies[0]["domain"] == ".pinterest.com"

    # Reject XML containing <!ENTITY / <!DOCTYPE
    xxe_payload = b'<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe "bad">]><rss></rss>'
    assert pin_mod._parse_rss_feed(xxe_payload, 5) == []


def test_pinterest_rss_success_and_login_failure(pipeline_env):
    from app.scrapers import pinterest as pin_mod

    rss_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel>
      <item>
        <title>Summer Kurtis</title>
        <link>https://in.pinterest.com/pin/683843524715495243/?mt=login</link>
        <description>&lt;img src="https://i.pinimg.com/236x/ab.jpg"&gt;&lt;p&gt;Cotton set&lt;/p&gt;</description>
        <pubDate>Tue, 02 Dec 2026 08:00:00 +0000</pubDate>
      </item>
      <item>
        <title>Bad External Link</title>
        <link>https://evil.example/pin/123456</link>
      </item>
    </channel></rss>"""

    class FakeResp:
        status_code = 200
        url = "https://www.pinterest.com/mahavir_nx/feed.rss"
        content = rss_xml

    class FakeClient:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url):
            return FakeResp()

    with patch.object(pin_mod.httpx, "AsyncClient", FakeClient):
        res = asyncio.run(pin_mod.scrape_pinterest("https://in.pinterest.com/mahavir_nx/", max_posts=5))

    assert res.platform == "pinterest"
    assert res.posts_found == 1
    assert res.posts[0].post_url == "https://www.pinterest.com/pin/683843524715495243/"
    assert res.posts[0].caption == "Summer Kurtis"
    assert res.posts[0].posted_at == "2026-12-02T08:00:00"

    # Failure case: RSS empty and Playwright raises login redirect ValueError
    with patch.object(pin_mod, "_fetch_pinterest_http_fallback", new=AsyncMock(return_value=[])), \
         patch.object(
             pin_mod,
             "run_playwright_scrape",
             new=AsyncMock(side_effect=ValueError("Pinterest redirected to login page.")),
         ):
        with pytest.raises(ValueError, match="login page"):
            asyncio.run(pin_mod.scrape_pinterest("https://www.pinterest.com/mahavir_nx/", max_posts=1))


def test_linkedin_apify_fallback_and_authwall_failure(pipeline_env, monkeypatch):
    from app.scrapers import linkedin as li_mod
    from app.utils import apify_client as apify_mod

    monkeypatch.setenv("APIFY_LINKEDIN_TOKEN", "apify_api_fake_li_token_12345")

    class FakeResp:
        status_code = 200

        def json(self):
            return [
                {
                    "linkedinUrl": "https://in.linkedin.com/posts/mahavir-nx_collection-activity-7477126191892733952-AbCd?utm_source=share",
                    "postedAt": "2026-12-01T10:00:00Z",
                    "text": "New launch",
                },
                {
                    "linkedinUrl": "https://evil.example/posts/fake",
                    "postedAt": "2026-12-01T10:00:00Z",
                },
            ]

    class FakeClient:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None, headers=None):
            assert headers["Authorization"] == "Bearer apify_api_fake_li_token_12345"
            return FakeResp()

    with patch.object(apify_mod.httpx, "AsyncClient", FakeClient):
        res = asyncio.run(li_mod.scrape_linkedin("https://in.linkedin.com/company/mahavir-nx", max_posts=5))

    assert res.platform == "linkedin"
    assert res.posts_found == 1
    assert res.posts[0].post_url == "https://www.linkedin.com/posts/mahavir-nx_collection-activity-7477126191892733952-AbCd"

    # Without session and without Apify token, fails loudly with clear env hint
    monkeypatch.delenv("APIFY_LINKEDIN_TOKEN", raising=False)
    with patch.object(li_mod, "_scrape_linkedin_public_html", new=AsyncMock(return_value=[])), \
         patch.object(li_mod, "run_playwright_scrape", new=AsyncMock(side_effect=ValueError("LinkedIn redirected to authwall/login"))):
        with pytest.raises(ValueError, match="LINKEDIN_LI_AT"):
            asyncio.run(li_mod.scrape_linkedin("https://www.linkedin.com/company/mahavir-nx", max_posts=1))


def test_apify_multi_token_failover_on_402_429(pipeline_env, monkeypatch):
    from app.utils import apify_client as apify_mod

    monkeypatch.setenv("APIFY_TOKEN", "apify_api_tok_one")
    monkeypatch.setenv("APIFY_TOKEN_2", "apify_api_tok_two")
    monkeypatch.setenv("APIFY_TOKEN_3", "apify_api_tok_three")

    seen_auths = []

    class FakeResp:
        def __init__(self, code, data):
            self.status_code = code
            self._data = data

        def json(self):
            return self._data

    class FakeClient:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None, headers=None):
            auth = headers["Authorization"]
            seen_auths.append(auth)
            if auth.endswith("tok_one"):
                return FakeResp(402, [])
            if auth.endswith("tok_two"):
                return FakeResp(429, [])
            return FakeResp(200, [{"url": "https://www.facebook.com/reel/555/"}])

    with patch.object(apify_mod.httpx, "AsyncClient", FakeClient):
        items = asyncio.run(apify_mod.run_apify_actor_dataset("apify~facebook-posts-scraper", {"resultsLimit": 1}))

    assert len(items) == 1
    assert seen_auths == [
        "Bearer apify_api_tok_one",
        "Bearer apify_api_tok_two",
        "Bearer apify_api_tok_three",
    ]


def test_canonical_url_validation():
    from app.utils.platform_detector import is_valid_platform_post_url

    assert is_valid_platform_post_url("https://www.instagram.com/reel/DaDXJOljZCl/", "instagram")
    assert not is_valid_platform_post_url("https://www.facebook.com/reel/12345/", "instagram")
    assert not is_valid_platform_post_url("https://www.instagram.com/", "instagram")
    assert is_valid_platform_post_url("https://www.youtube.com/shorts/Af2V07QL2PI", "youtube")
    assert is_valid_platform_post_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "youtube")
    assert is_valid_platform_post_url("https://www.pinterest.com/pin/683843524715495243/", "pinterest")
    assert not is_valid_platform_post_url("javascript:alert(1)//pinterest.com/pin/123", "pinterest")


def test_partial_success_youtube_no_new_and_telegram_failure_retry_safety(pipeline_env):
    from app import main as app_main
    from app.models.schemas import PostItem, ScrapeResponse
    from app.telegram_bot import dedup as dedup_mod
    from app.telegram_bot import ui_api as ui_mod

    today_str = datetime.now(timezone.utc).date().isoformat()
    old_str = (datetime.now(timezone.utc).date() - timedelta(days=12)).isoformat()

    async def mixed_scrape(url, platform, max_posts=1):
        if platform == "instagram":
            return ScrapeResponse(
                platform="instagram",
                profile_url=url,
                posts_found=1,
                posts=[PostItem(post_url="https://www.instagram.com/reel/IG123/", posted_at=today_str, platform="instagram")],
            )
        if platform == "facebook":
            return ScrapeResponse(
                platform="facebook",
                profile_url=url,
                posts_found=1,
                posts=[PostItem(post_url="https://www.facebook.com/reel/99999/", posted_at=today_str, platform="facebook")],
            )
        if platform == "youtube":
            # Older than 4 days -> honest no_recent_posts
            return ScrapeResponse(
                platform="youtube",
                profile_url=url,
                posts_found=1,
                posts=[PostItem(post_url="https://www.youtube.com/shorts/OLD123", posted_at=old_str, platform="youtube")],
            )
        if platform == "pinterest":
            raise RuntimeError("Scrape timed out after 120s")
        raise ValueError("LinkedIn redirected to authwall/login — configure LINKEDIN_LI_AT")

    client = TestClient(app_main.app)
    r_login = client.post("/api/auth/login", json={"password": "PipelineTestPass!123"})
    csrf = {"X-CSRF-Token": r_login.cookies["zdc_csrf"]}

    payload = {
        "brand_name": "MixedBrand",
        "urls": [
            "https://www.instagram.com/mahavir_nx",
            "https://www.facebook.com/Mahavirnxofficialpage",
            "https://www.youtube.com/@MahavirNX",
            "https://www.pinterest.com/mahavir_nx/",
            "https://www.linkedin.com/company/mahavir-nx",
        ],
        "max_posts": 1,
    }

    # 1. Simulate Telegram delivery failure FIRST -> must NOT return "1 sent" or mark sent!
    with patch.object(ui_mod, "scrape_profile", side_effect=mixed_scrape), \
         patch.object(ui_mod, "send_brand_message", new=AsyncMock(return_value=False)), \
         patch("asyncio.sleep", new=AsyncMock()):
        r_fail_tg = client.post("/api/scrape-and-post", json=payload, headers=csrf)
        assert r_fail_tg.status_code == 200
        st_fail = client.get(f"/api/status/{r_fail_tg.json()['run_id']}").json()

    assert st_fail["total_new_posts"] == 0
    by_plat_fail = {row["platform"]: row for row in st_fail["results"]}
    assert by_plat_fail["instagram"]["status"] == "error"
    assert by_plat_fail["instagram"]["posts_sent"] == 0
    assert by_plat_fail["instagram"]["status_detail"] == "telegram_send_failed"
    assert dedup_mod.is_new("https://www.instagram.com/reel/IG123/")

    # 2. Retry succeeds -> partial success marks only IG & FB sent, YT no_recent_posts, Pin/LI errors with reason
    with patch.object(ui_mod, "scrape_profile", side_effect=mixed_scrape), \
         patch.object(ui_mod, "send_brand_message", new=AsyncMock(return_value=True)), \
         patch("asyncio.sleep", new=AsyncMock()):
        r_ok = client.post("/api/scrape-and-post", json=payload, headers=csrf)
        assert r_ok.status_code == 200
        st_ok = client.get(f"/api/status/{r_ok.json()['run_id']}").json()

    assert st_ok["status"] == "completed"
    assert st_ok["state"] == "succeeded"
    assert st_ok["total_new_posts"] == 2
    by_plat = {row["platform"]: row for row in st_ok["results"]}

    assert by_plat["instagram"]["status"] == "success"
    assert by_plat["instagram"]["posts_sent"] == 1
    assert by_plat["facebook"]["status"] == "success"
    assert by_plat["facebook"]["posts_sent"] == 1
    assert by_plat["instagram"]["posts"][0]["post_url"] != by_plat["facebook"]["posts"][0]["post_url"]

    assert by_plat["youtube"]["status"] == "success"
    assert by_plat["youtube"]["posts_sent"] == 0
    assert by_plat["youtube"]["status_detail"] == "no_recent_posts"

    assert by_plat["pinterest"]["status"] == "error"
    assert "timed out" in by_plat["pinterest"]["error"].lower()
    assert by_plat["linkedin"]["status"] == "error"
    assert "authwall" in by_plat["linkedin"]["error"].lower()

    assert not dedup_mod.is_new("https://www.instagram.com/reel/IG123/")
    assert not dedup_mod.is_new("https://www.facebook.com/reel/99999/")


def test_dashboard_clickable_links_and_error_rendering():
    html = (PROJECT_ROOT / "static" / "index.html").read_text(encoding="utf-8")
    assert "a.target = '_blank';" in html
    assert "a.rel = 'noopener noreferrer';" in html
    assert "isSafeHttpUrl(p.post_url)" in html
    assert "result-error" in html
    assert "No new posts found" in html


def test_instagram_apify_uses_username_payload_and_direct_first(pipeline_env, monkeypatch):
    from app.scrapers import instagram as ig_mod
    from app.scrapers import playwright_base as pw_base

    assert pw_base.PLATFORM_PROXY_STRATEGY["instagram"] == "direct_first"
    assert ig_mod._extract_instagram_username("https://www.instagram.com/mfsethnicltd/") == "mfsethnicltd"
    assert ig_mod._extract_instagram_username("https://www.instagram.com/p/DgcxcT_jq54/") == ""

    monkeypatch.setenv("APIFY_TOKEN", "apify_api_fake_ig_token_12345")
    captured = {}

    async def fake_run(actor_id, payload, preferred_env_keys=(), timeout_seconds=90.0):
        captured["actor_id"] = actor_id
        captured["payload"] = payload
        return [
            {
                "url": "https://www.instagram.com/p/DgcxcT_jq54/",
                "shortCode": "DgcxcT_jq54",
                "timestamp": "2026-12-02T14:30:05.000Z",
                "caption": "Ethnic collection",
            }
        ]

    with patch.object(ig_mod, "run_apify_actor_dataset", new=fake_run), \
         patch.object(ig_mod, "run_playwright_scrape", new=AsyncMock(side_effect=RuntimeError("slow proxy"))):
        res = asyncio.run(ig_mod.scrape_instagram("https://www.instagram.com/mfsethnicltd/", max_posts=5))

    assert captured["payload"] == {"username": ["mfsethnicltd"], "resultsLimit": 5}
    assert res.posts_found == 1
    assert res.posts[0].post_url == "https://www.instagram.com/p/DgcxcT_jq54/"
