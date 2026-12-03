import asyncio
import importlib
import io
import json
import logging
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import openpyxl
import pytest
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


@pytest.fixture
def isolated_env(tmp_path, monkeypatch):
    """Isolate working directory, dedup store, config, and env vars per test."""
    from app.telegram_bot import dedup as dedup_mod
    from app.telegram_bot import scheduler as sched_mod
    from app.telegram_bot import ui_api as ui_mod
    from app.utils import security as sec_mod

    monkeypatch.chdir(tmp_path)
    (tmp_path / "static").mkdir(exist_ok=True)
    for asset_name in ("index.html", "login.html"):
        src = PROJECT_ROOT / "static" / asset_name
        if src.exists():
            (tmp_path / "static" / asset_name).write_text(
                src.read_text(encoding="utf-8"),
                encoding="utf-8",
            )
    (tmp_path / "output").mkdir(exist_ok=True)
    (tmp_path / "logs").mkdir(exist_ok=True)
    (tmp_path / "data").mkdir(exist_ok=True)
    (tmp_path / "config").mkdir(exist_ok=True)

    monkeypatch.setattr(dedup_mod, "DEDUP_PATH", tmp_path / "data" / "sent_posts.json")
    monkeypatch.setattr(sched_mod, "PROFILES_CONFIG_PATH", tmp_path / "config" / "profiles.json")
    monkeypatch.setattr(ui_mod, "active_runs", {})
    ui_mod.clear_runtime_job_state()
    sec_mod.clear_all_auth_state()

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "0000000000:TEST_TOKEN_DO_NOT_USE")
    monkeypatch.setenv("TELEGRAM_CHANNEL_ID", "-1009999999999")
    monkeypatch.setenv("TELEGRAM_ADMIN_USER_ID", "123456789")
    monkeypatch.setenv("ACCESS_PASSWORD", "test-shared-pass-987")
    monkeypatch.delenv("API_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("COOKIE_SECURE", raising=False)

    yield tmp_path
    ui_mod.clear_runtime_job_state()
    sec_mod.clear_all_auth_state()


# ── 1. Environment, Imports & Playwright ─────────────────────────────────────

def test_imports_and_detect_channel_no_side_effect():
    import app.main
    import main
    import run_telegram_bot
    import scrape_brands_one_by_one
    import app.tools.detect_channel  # Must NOT run polling at import time!

    assert main.app is app.main.app


def test_playwright_chromium_launches():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox"])
        assert browser.version
        browser.close()


# ── 2. Security: SSRF, Auth, CORS, Hardcoded Secrets, Token Logging, XSS ────

@pytest.mark.parametrize("bad_url", [
    "http://127.0.0.1:8080/?instagram.com/",
    "http://localhost:8000/instagram.com/",
    "http://169.254.169.254/latest/meta-data/#youtube.com",
    "https://evil.com/instagram.com/user/",
    "https://user:pass@instagram.com/user/",
    "file:///etc/passwd?instagram.com",
    "javascript:alert(1)//instagram.com",
])
def test_ssrf_url_rejection(bad_url):
    from app.utils.platform_detector import detect_platform
    assert detect_platform(bad_url) is None


@pytest.mark.parametrize("good_url,expected", [
    ("https://www.instagram.com/abhivadan.store/", "instagram"),
    ("https://www.youtube.com/@TRENDSOFINDIAPVTLTD", "youtube"),
    ("https://youtu.be/abc123", "youtube"),
    ("https://www.facebook.com/trendsofindiapvtltd", "facebook"),
    ("https://in.linkedin.com/company/mahavir-nx", "linkedin"),
    ("https://za.pinterest.com/mahavir_nx/", "pinterest"),
])
def test_valid_platform_urls(good_url, expected):
    from app.utils.platform_detector import detect_platform
    assert detect_platform(good_url) == expected


def test_no_hardcoded_tokens_in_source():
    for rel in [
        "app/scrapers/facebook.py",
        "scratch/test_apify.py",
        "scratch/test_apify_fb.py",
        "sessions/find_fast_tg_proxy.py",
    ]:
        content = (PROJECT_ROOT / rel).read_text(encoding="utf-8")
        assert "apify_api_" not in content
        assert "AAGvQv0" not in content


def test_httpx_logger_silenced_and_alert_no_recursion():
    from app.telegram_bot import bot as bot_mod

    bot_mod.setup_telegram_log_handler()
    assert logging.getLogger("httpx").level >= logging.WARNING
    assert logging.getLogger("httpcore").level >= logging.WARNING

    calls = []

    async def fake_admin(msg):
        calls.append(msg)

    handler = bot_mod.TelegramAlertHandler()
    with patch.object(bot_mod, "send_admin_message", side_effect=fake_admin):
        async def run_emit():
            # Record from bot module must be ignored (no recursion)
            r_bot = logging.LogRecord("app.telegram_bot.bot", logging.ERROR, "bot.py", 1, "boom", (), None)
            # Record from httpx must be ignored
            r_httpx = logging.LogRecord("httpx", logging.ERROR, "h.py", 1, "url", (), None)
            # Legit scraper error should trigger once (cooldown deduplicates repeat)
            r_scr = logging.LogRecord("app.scrapers.instagram", logging.ERROR, "ig.py", 1, "login failed", (), None)
            handler.emit(r_bot)
            handler.emit(r_httpx)
            handler.emit(r_scr)
            handler.emit(r_scr)  # deduplicated within cooldown
            await asyncio.sleep(0.05)

        asyncio.run(run_emit())

    assert len(calls) == 1


def test_api_auth_cors_and_path_traversal(isolated_env, monkeypatch):
    from app import main as app_main

    client = TestClient(app_main.app)

    # 1. Fail-closed by default: even localhost requires login session or API token
    assert client.get("/api/auth/check").status_code == 401
    assert client.get("/api/auth/check", headers={"X-Forwarded-For": "203.0.113.5"}).status_code == 401

    # 2. Shared password login yields valid session cookie
    r_login = client.post("/api/auth/login", json={"password": "test-shared-pass-987"})
    assert r_login.status_code == 200
    assert client.get("/api/auth/check").status_code == 200

    # 3. Optional administrative API_AUTH_TOKEN works cleanly on headless requests
    monkeypatch.setenv("API_AUTH_TOKEN", "secret-test-key")
    anon_client = TestClient(app_main.app)
    assert anon_client.get("/api/auth/check").status_code == 401
    assert anon_client.get("/api/auth/check", headers={"X-API-Key": "wrong"}).status_code == 401
    assert anon_client.get("/api/auth/check", headers={"Authorization": "Bearer secret-test-key"}).status_code == 200
    assert anon_client.post("/recent-posts", json={"url": "https://www.youtube.com/@x"}).status_code == 401

    # 4. Output traversal blocked
    assert anon_client.get("/output/..%2F.env", headers={"X-API-Key": "secret-test-key"}).status_code in (400, 404)

    # 5. CORS does NOT echo evil origin
    r_cors = anon_client.options(
        "/health",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert r_cors.headers.get("access-control-allow-origin") is None


def test_static_ui_hardened():
    html = (PROJECT_ROOT / "static" / "index.html").read_text(encoding="utf-8")
    assert "card.innerHTML" not in html
    assert "section.innerHTML" not in html
    assert "reportDiv.innerHTML" not in html
    assert "isSafeHttpUrl" in html
    assert 'id="max-posts-manual"' not in html
    assert 'id="max-posts-upload"' not in html
    assert "Max posts per profile" not in html
    assert "API_AUTH_TOKEN" not in html
    assert "zdc_api_token" not in html
    assert "logoutSession" in html
    assert "getCsrfToken" in html
    assert "X-CSRF-Token" in html

    login_html = (PROJECT_ROOT / "static" / "login.html").read_text(encoding="utf-8")
    assert "Yeh sab kuchh" in login_html
    assert "https://www.linkedin.com/in/b1t3x0p/" in login_html
    assert "@b1t3x0p" in login_html


def test_docker_and_ignore_files():
    dockerfile = (PROJECT_ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY .env" not in dockerfile
    assert "--workers 1" in dockerfile
    assert "--timeout-graceful-shutdown" in dockerfile
    assert "PORT:-8000" in dockerfile
    assert "playwright install-deps chromium" in dockerfile
    assert "PLAYWRIGHT_BROWSERS_PATH=/ms-playwright" in dockerfile
    assert "USER appuser" in dockerfile
    assert "requirements.lock.txt" in dockerfile
    dockerignore = (PROJECT_ROOT / ".dockerignore").read_text(encoding="utf-8")
    assert ".env" in dockerignore
    assert "sessions/" in dockerignore
    render_yaml = (PROJECT_ROOT / "render.yaml").read_text(encoding="utf-8")
    assert "runtime: docker" in render_yaml
    assert "healthCheckPath: /health" in render_yaml
    assert "numInstances: 1" in render_yaml


# ── 3. Scrapers, Facebook Permalinks & Proxy Manager ─────────────────────────

def test_facebook_apify_bearer_and_permalink_preservation(monkeypatch):
    from app.scrapers import facebook as fb_mod

    # 1. Fallback permalink preserves story_fbid/id/fbid while stripping trackers
    cleaned = fb_mod._clean_facebook_url("/permalink.php?story_fbid=12345&id=67890&__cft__[0]=TRACK")
    assert cleaned == "https://www.facebook.com/permalink.php?story_fbid=12345&id=67890"

    cleaned_photo = fb_mod._clean_facebook_url("/photo/?fbid=999&set=a.111&mibextid=XYZ")
    assert cleaned_photo == "https://www.facebook.com/photo/?fbid=999&set=a.111"

    # 2. Apify primary uses Authorization Bearer header instead of ?token= URL param
    monkeypatch.setenv("APIFY_TOKEN", "apify_test_secret")
    captured = {}

    class FakeResp:
        status_code = 200
        def json(self):
            return [{"url": "https://www.facebook.com/p/1", "text": "Hi", "time": "2h"}]

    class FakeClient:
        async def __aenter__(self):
            return self
        async def __aexit__(self, *a):
            pass
        async def post(self, url, json=None, headers=None):
            captured["url"] = url
            captured["headers"] = headers
            return FakeResp()

    with patch("httpx.AsyncClient", return_value=FakeClient()):
        res = asyncio.run(fb_mod.scrape_facebook("https://www.facebook.com/test", max_posts=1))

    assert "token=" not in captured["url"]
    assert captured["headers"] == {"Authorization": "Bearer apify_test_secret"}
    assert res.posts_found == 1


def test_youtube_shorts_with_videos_fallback():
    from app.scrapers import youtube as yt_mod

    fake_ydl = MagicMock()
    # First call (/shorts) returns empty entries, second call (/videos) returns a video
    fake_ydl.__enter__.return_value.extract_info.side_effect = [
        {"entries": []},
        {"entries": [{"id": "vid123", "title": "Regular Video", "upload_date": "20261201"}]},
    ]
    with patch.object(yt_mod.yt_dlp, "YoutubeDL", return_value=fake_ydl):
        res = yt_mod.scrape_youtube("https://www.youtube.com/@SomeChannel", max_posts=1)

    assert res.posts_found == 1
    assert res.posts[0].post_url == "https://www.youtube.com/watch?v=vid123"
    assert res.posts[0].type == "post"


def test_proxy_manager_dedup_and_thread_safety():
    from app.utils.proxy_manager import ProxyManager

    pm = ProxyManager()
    proxies = pm.get_all_proxies()
    assert len(proxies) == len(set(proxies))
    assert len(proxies) >= 604

    seen = []
    lock = threading.Lock()

    def worker():
        for _ in range(20):
            p = pm.get_proxy()
            with lock:
                seen.append(p)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(seen) == 80
    assert all(seen)


# ── 4. Persistent Cross-Run Dedup, max_posts, Jobs, Scheduler & E2E ──────────

def test_persistent_dedup_across_scheduler_and_ui(isolated_env):
    from app.models.schemas import PostItem, ScrapeResponse
    from app.telegram_bot import dedup as dedup_mod
    from app.telegram_bot import scheduler as sched_mod
    from app.telegram_bot import ui_api as ui_mod

    # Pre-seed an entry and an expired (>30d) entry
    old_iso = (datetime.now(timezone.utc) - timedelta(days=45)).isoformat()
    fresh_iso = datetime.now(timezone.utc).isoformat()
    dedup_mod._save({
        "history": [
            {"url": "https://www.instagram.com/p/KEEP_ME/", "sent_at": fresh_iso},
            {"url": "https://www.instagram.com/p/PRUNE_ME/", "sent_at": old_iso},
        ]
    })

    # Run scheduler cycle -> must NOT delete KEEP_ME, and must prune PRUNE_ME (>30d)
    (isolated_env / "config" / "profiles.json").write_text(json.dumps({"profiles": []}))
    asyncio.run(sched_mod.run_scrape_cycle())

    assert dedup_mod.is_new("https://www.instagram.com/p/KEEP_ME/") is False
    assert dedup_mod.is_new("https://www.instagram.com/p/PRUNE_ME/") is True

    # Run background_scrape_and_post -> must NOT delete KEEP_ME either
    ui_mod.add_active_run("run_dedup_1", 1)
    mock_sr = ScrapeResponse(
        platform="instagram",
        profile_url="https://www.instagram.com/x/",
        posts_found=2,
        posts=[
            PostItem(post_url="https://www.instagram.com/p/KEEP_ME/", posted_at=fresh_iso, platform="instagram"),
            PostItem(post_url="https://www.instagram.com/p/BRAND_NEW/", posted_at=fresh_iso, platform="instagram"),
        ],
    )
    with patch.object(ui_mod, "scrape_profile", new=AsyncMock(return_value=mock_sr)), \
         patch.object(ui_mod, "send_brand_message", new=AsyncMock(return_value=True)), \
         patch("asyncio.sleep", new=AsyncMock()):
        asyncio.run(ui_mod.background_scrape_and_post("run_dedup_1", "B", ["https://www.instagram.com/x/"], max_posts=2))

    # Verify max_posts=2 was passed (not overwritten to 1!) and KEEP_ME remained skipped
    assert ui_mod.active_runs["run_dedup_1"]["status"] == "completed"
    assert ui_mod.active_runs["run_dedup_1"]["total_new_posts"] == 1
    assert dedup_mod.is_new("https://www.instagram.com/p/BRAND_NEW/") is False


def test_max_posts_propagated_and_upload_error_handling(isolated_env):
    from app import main as app_main
    from app.models.schemas import PostItem, ScrapeResponse
    from app.telegram_bot import ui_api as ui_mod

    observed_max_posts = []

    async def fake_scrape(url, platform, max_posts=20):
        observed_max_posts.append(max_posts)
        return ScrapeResponse(
            platform=platform,
            profile_url=url,
            posts_found=2,
            posts=[
                PostItem(post_url=f"https://www.youtube.com/shorts/p1", platform="youtube"),
                PostItem(post_url=f"https://www.youtube.com/shorts/p2", platform="youtube"),
            ],
        )

    client = TestClient(app_main.app)
    r_login = client.post("/api/auth/login", json={"password": "test-shared-pass-987"})
    assert r_login.status_code == 200
    csrf_headers = {"X-CSRF-Token": r_login.cookies["zdc_csrf"]}
    with patch.object(ui_mod, "scrape_profile", side_effect=fake_scrape), \
         patch.object(ui_mod, "send_brand_message", new=AsyncMock(return_value=True)), \
         patch("asyncio.sleep", new=AsyncMock()):
        r1 = client.post(
            "/api/scrape-and-post",
            json={
                "brand_name": "B1",
                "urls": ["https://www.youtube.com/@b1"],
                "max_posts": 7,
            },
            headers=csrf_headers,
        )
        assert r1.status_code == 200
        st1 = client.get(f"/api/status/{r1.json()['run_id']}").json()
        assert st1["status"] == "completed"
        assert st1["total_new_posts"] == 2

        r2 = client.post(
            "/api/upload-and-post",
            files={"file": ("b.txt", b"B2:\nhttps://www.youtube.com/@b2\n", "text/plain")},
            data={"max_posts": "4"},
            headers=csrf_headers,
        )
        assert r2.status_code == 200
        st2 = client.get(f"/api/status/{r2.json()['run_id']}").json()
        assert st2["status"] == "completed"

    assert observed_max_posts == [7, 4]

    # Verify upload failure marks run as "failed" cleanly (never hangs in "running")
    ui_mod.add_active_run("run_fail_upload", 1)
    with patch.object(ui_mod, "scrape_single_url", new=AsyncMock(side_effect=RuntimeError("disk full"))):
        asyncio.run(ui_mod.background_upload_and_post("run_fail_upload", {"B": ["https://www.youtube.com/@x"]}, 2))
    assert ui_mod.active_runs["run_fail_upload"]["status"] == "failed"
    assert "disk full" in ui_mod.active_runs["run_fail_upload"]["error"]


def test_brand_message_no_recent_posts_and_e2e_xlsx(isolated_env):
    from app import main as app_main
    from app.models.schemas import PostItem, ScrapeResponse
    from app.telegram_bot import bot as bot_mod
    from app.telegram_bot import ui_api as ui_mod

    msg = bot_mod.format_brand_message(
        "Brand X",
        [ScrapeResponse(platform="youtube", profile_url="u", posts_found=0, posts=[], message="no_recent_posts")],
    )
    assert "Not posted from last 4 days" in msg

    # Build real XLSX upload and test full E2E
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Brand", "URL"])
    ws.append(["Nike", "https://www.instagram.com/nike/"])
    ws.append(["Nike", "https://www.youtube.com/@nike"])
    buf = io.BytesIO()
    wb.save(buf)

    today_str = datetime.now(timezone.utc).date().isoformat()
    sent_msgs = []

    async def mock_send_brand(brand_name, results, channel_id=None, failed_platforms=None):
        sent_msgs.append(bot_mod.format_brand_message(brand_name, results, failed_platforms))
        return True

    async def mock_scrape(url, platform, max_posts=1):
        post_url = (
            "https://www.youtube.com/shorts/short1"
            if platform == "youtube"
            else f"https://www.{platform}.com/p/post1/"
        )
        return ScrapeResponse(
            platform=platform,
            profile_url=url,
            posts_found=1,
            posts=[PostItem(post_url=post_url, posted_at=today_str, platform=platform)],
        )

    client = TestClient(app_main.app)
    r_login = client.post("/api/auth/login", json={"password": "test-shared-pass-987"})
    assert r_login.status_code == 200
    csrf_headers = {"X-CSRF-Token": r_login.cookies["zdc_csrf"]}
    with patch.object(ui_mod, "scrape_profile", side_effect=mock_scrape), \
         patch.object(ui_mod, "send_brand_message", side_effect=mock_send_brand), \
         patch("asyncio.sleep", new=AsyncMock()):
        r = client.post(
            "/api/upload-and-post",
            files={"file": ("brands.xlsx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            data={"max_posts": "1"},
            headers=csrf_headers,
        )
        assert r.status_code == 200
        run_id = r.json()["run_id"]
        st = client.get(f"/api/status/{run_id}").json()

    assert st["status"] == "completed"
    assert st["total_new_posts"] == 2
    assert len(sent_msgs) == 1
    assert "NIKE" in sent_msgs[0]

    # Fetch generated report via API
    r_report = client.get(f"/output/{st['output_file']}")
    assert r_report.status_code == 200
    assert "Nike" in r_report.text


def test_background_job_cancellation_sets_cancelled_status(isolated_env):
    from app.telegram_bot import ui_api as ui_mod

    async def slow_scrape(*args, **kwargs):
        await asyncio.sleep(5)

    async def run_both():
        ui_mod.add_active_run("cancel_manual", 1)
        with patch.object(ui_mod, "scrape_single_url", side_effect=slow_scrape):
            t1 = asyncio.create_task(
                ui_mod.background_scrape_and_post("cancel_manual", "B", ["https://www.youtube.com/@x"], 1)
            )
            await asyncio.sleep(0.05)
            t1.cancel()
            with pytest.raises(asyncio.CancelledError):
                await t1

        ui_mod.add_active_run("cancel_upload", 1)
        with patch.object(ui_mod, "scrape_single_url", side_effect=slow_scrape):
            t2 = asyncio.create_task(
                ui_mod.background_upload_and_post("cancel_upload", {"B": ["https://www.youtube.com/@x"]}, 1)
            )
            await asyncio.sleep(0.05)
            t2.cancel()
            with pytest.raises(asyncio.CancelledError):
                await t2

    asyncio.run(run_both())
    assert ui_mod.active_runs["cancel_manual"]["status"] == "cancelled"
    assert ui_mod.active_runs["cancel_manual"]["error"] == "Job was cancelled"
    assert ui_mod.active_runs["cancel_upload"]["status"] == "cancelled"
    assert ui_mod.active_runs["cancel_upload"]["error"] == "Job was cancelled"

