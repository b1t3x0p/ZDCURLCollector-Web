"""
Authentication, session fixation/expiration, CSRF protection, rate limiting,
job & output isolation, upload/concurrency caps, UptimeRobot /health,
and Render deployment verification tests.
"""

import asyncio
import sys
import time
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


@pytest.fixture
def auth_env(tmp_path, monkeypatch):
    from app.telegram_bot import dedup as dedup_mod
    from app.telegram_bot import ui_api as ui_mod
    from app.utils import security as sec_mod

    monkeypatch.chdir(tmp_path)
    (tmp_path / "static").mkdir(exist_ok=True)
    for asset_name in ("index.html", "login.html"):
        (tmp_path / "static" / asset_name).write_text(
            (PROJECT_ROOT / "static" / asset_name).read_text(encoding="utf-8"),
            encoding="utf-8",
        )
    (tmp_path / "output").mkdir(exist_ok=True)
    (tmp_path / "data").mkdir(exist_ok=True)
    (tmp_path / "logs").mkdir(exist_ok=True)
    (tmp_path / "output" / "historical_admin_only.txt").write_text("Historical admin file\n", encoding="utf-8")

    monkeypatch.setattr(dedup_mod, "DEDUP_PATH", tmp_path / "data" / "sent_posts.json")
    monkeypatch.setattr(ui_mod, "active_runs", {})
    ui_mod.clear_runtime_job_state()
    sec_mod.clear_all_auth_state()

    monkeypatch.setenv("ACCESS_PASSWORD", "BenchSharedPass!2026")
    monkeypatch.setenv("API_AUTH_TOKEN", "AdminOnlyToken-ShouldNeverLeak")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "0000000000:TEST_TOKEN_DO_NOT_USE")
    monkeypatch.setenv("TELEGRAM_CHANNEL_ID", "-1009999999999")
    monkeypatch.delenv("COOKIE_SECURE", raising=False)

    yield tmp_path
    ui_mod.clear_runtime_job_state()
    sec_mod.clear_all_auth_state()


def test_unauthenticated_dashboard_redirects_and_static_protected(auth_env):
    from app import main as app_main

    client = TestClient(app_main.app)

    r_root = client.get("/", follow_redirects=False)
    assert r_root.status_code == 303
    assert r_root.headers.get("location") == "/login"

    r_login = client.get("/login")
    assert r_login.status_code == 200
    assert "ZDC URL Collector — Sign In" in r_login.text
    assert r_login.headers.get("x-frame-options") == "DENY"
    assert r_login.headers.get("x-content-type-options") == "nosniff"
    assert r_login.headers.get("cache-control") == "no-store"

    r_static_idx = client.get("/static/index.html")
    assert r_static_idx.status_code == 401


def test_unset_access_password_fails_closed(auth_env, monkeypatch):
    from app import main as app_main

    monkeypatch.delenv("ACCESS_PASSWORD", raising=False)
    client = TestClient(app_main.app)

    r = client.post("/api/auth/login", json={"password": "anything"})
    assert r.status_code == 503
    assert not r.is_redirect
    assert "zdc_session" not in r.cookies


def test_invalid_and_valid_login_cookie_attributes_fixation_expiry_and_logout(auth_env):
    from app import main as app_main
    from app.utils import security as sec_mod

    # Simulate Render HTTPS reverse proxy (HTTPS client + X-Forwarded-Proto: https)
    client = TestClient(app_main.app, base_url="https://testserver")

    # Pre-planted cookie to verify session fixation prevention
    stale_sid = sec_mod.create_session("198.51.100.10")
    client.cookies.set("zdc_session", stale_sid)

    r_bad = client.post(
        "/api/auth/login",
        json={"password": "wrong-password"},
        headers={"X-Forwarded-Proto": "https", "X-Forwarded-For": "198.51.100.10"},
    )
    assert r_bad.status_code == 401
    assert "zdc_session" not in r_bad.cookies

    r_ok = client.post(
        "/api/auth/login",
        json={"password": "BenchSharedPass!2026"},
        headers={"X-Forwarded-Proto": "https", "X-Forwarded-For": "198.51.100.10"},
    )
    assert r_ok.status_code == 200
    assert r_ok.json() == {"status": "authenticated"}

    set_cookie = r_ok.headers.get("set-cookie", "")
    assert "zdc_session=" in set_cookie
    lower_cookie = set_cookie.lower()
    assert "httponly" in lower_cookie
    assert "samesite=lax" in lower_cookie
    assert "secure" in lower_cookie

    saved_cookie = r_ok.cookies.get("zdc_session")
    csrf_token = r_ok.cookies.get("zdc_csrf")
    assert saved_cookie
    assert csrf_token
    # Old stale session must be invalidated (no fixation)
    assert saved_cookie != stale_sid
    assert sec_mod.get_valid_session(stale_sid) is None

    # Authenticated dashboard, static index, and /api/auth/check succeed
    assert client.get("/", follow_redirects=False).status_code == 200
    assert client.get("/static/index.html").status_code == 200
    r_chk = client.get("/api/auth/check")
    assert r_chk.status_code == 200
    assert r_chk.json()["csrf_token"] == csrf_token

    # Shared-password browser session cannot read arbitrary orphaned/admin output files
    assert client.get("/output/historical_admin_only.txt").status_code == 403
    # Admin API token CAN read output files
    assert (
        TestClient(app_main.app)
        .get("/output/historical_admin_only.txt", headers={"X-API-Key": "AdminOnlyToken-ShouldNeverLeak"})
        .status_code
        == 200
    )

    # Authenticated visitor on /login redirects to /
    r_login_redir = client.get("/login", follow_redirects=False)
    assert r_login_redir.status_code == 303
    assert r_login_redir.headers.get("location") == "/"

    # Logout without CSRF fails (403); logout WITH CSRF invalidates session immediately
    assert client.post("/api/auth/logout").status_code == 403
    r_logout = client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf_token})
    assert r_logout.status_code == 200
    assert client.get("/api/auth/check").status_code == 401
    assert client.get("/", follow_redirects=False).status_code == 303

    # Replaying old session cookie explicitly fails after logout
    replay_client = TestClient(
        app_main.app,
        base_url="https://testserver",
        cookies={"zdc_session": saved_cookie},
    )
    assert replay_client.get("/api/auth/check").status_code == 401
    assert replay_client.post("/recent-posts", json={"url": "https://www.youtube.com/@x"}).status_code == 401

    # Session expiration check
    r_login2 = client.post("/api/auth/login", json={"password": "BenchSharedPass!2026"})
    assert r_login2.status_code == 200
    sid2 = r_login2.cookies.get("zdc_session")
    rec2 = sec_mod.get_valid_session(sid2)
    assert rec2 is not None
    rec2.expires_at = time.time() - 1
    assert client.get("/api/auth/check").status_code == 401


def test_csrf_protection_enforced_for_cookie_sessions_only(auth_env):
    from app import main as app_main

    client = TestClient(app_main.app)
    r_login = client.post("/api/auth/login", json={"password": "BenchSharedPass!2026"})
    assert r_login.status_code == 200
    csrf_tok = r_login.cookies["zdc_csrf"]

    # Missing X-CSRF-Token -> 403
    r_no_csrf = client.post(
        "/api/scrape-and-post",
        json={"brand_name": "B", "urls": ["https://www.youtube.com/@x"], "max_posts": 1},
    )
    assert r_no_csrf.status_code == 403

    # Wrong X-CSRF-Token -> 403
    r_bad_csrf = client.post(
        "/api/scrape-and-post",
        json={"brand_name": "B", "urls": ["https://www.youtube.com/@x"], "max_posts": 1},
        headers={"X-CSRF-Token": "forged-token"},
    )
    assert r_bad_csrf.status_code == 403

    # Evil Origin even with valid CSRF token -> 403
    r_evil_origin = client.post(
        "/api/scrape-and-post",
        json={"brand_name": "B", "urls": ["https://www.youtube.com/@x"], "max_posts": 1},
        headers={"X-CSRF-Token": csrf_tok, "Origin": "https://evil.example"},
    )
    assert r_evil_origin.status_code == 403

    # Stateless API_AUTH_TOKEN header does not require CSRF cookie/header
    r_api = TestClient(app_main.app).post(
        "/api/extension/submit",
        json={
            "profile_url": "https://www.youtube.com/@x",
            "platform": "youtube",
            "urls": ["https://www.youtube.com/shorts/123"],
        },
        headers={"Authorization": "Bearer AdminOnlyToken-ShouldNeverLeak"},
    )
    assert r_api.status_code == 200


def test_direct_api_endpoints_cannot_bypass_auth(auth_env):
    from app import main as app_main

    client = TestClient(app_main.app)

    assert client.get("/api/auth/check").status_code == 401
    assert client.get("/api/status/run_123").status_code == 401
    assert client.post("/recent-posts", json={"url": "https://www.youtube.com/@x"}).status_code == 401
    assert client.post(
        "/api/scrape-and-post",
        json={"brand_name": "B", "urls": ["https://www.youtube.com/@x"], "max_posts": 1},
    ).status_code == 401
    assert client.post(
        "/api/upload-and-post",
        files={"file": ("b.txt", b"https://www.youtube.com/@x\n", "text/plain")},
    ).status_code == 401
    assert client.post(
        "/api/extension/submit",
        json={"profile_url": "https://www.youtube.com/@x", "platform": "youtube", "urls": ["https://www.youtube.com/shorts/1"]},
    ).status_code == 401
    assert client.get("/output/historical_admin_only.txt").status_code == 401


def test_login_rate_limiting_and_lockout(auth_env):
    from app import main as app_main
    from app.utils import security as sec_mod

    client = TestClient(app_main.app)
    attacker_headers = {"X-Forwarded-For": "203.0.113.77"}
    other_headers = {"X-Forwarded-For": "203.0.113.88"}

    for attempt in range(sec_mod.LOGIN_MAX_ATTEMPTS - 1):
        r = client.post("/api/auth/login", json={"password": "bad"}, headers=attacker_headers)
        assert r.status_code == 401, f"Attempt {attempt + 1} should return 401"

    r_lock = client.post("/api/auth/login", json={"password": "bad"}, headers=attacker_headers)
    assert r_lock.status_code == 429
    assert int(r_lock.headers.get("retry-after", "0")) >= 1

    r_blocked_valid = client.post(
        "/api/auth/login",
        json={"password": "BenchSharedPass!2026"},
        headers=attacker_headers,
    )
    assert r_blocked_valid.status_code == 429

    r_other = client.post(
        "/api/auth/login",
        json={"password": "BenchSharedPass!2026"},
        headers=other_headers,
    )
    assert r_other.status_code == 200


def test_public_scraping_limits_isolation_ssrf_and_duplicates(auth_env, monkeypatch):
    from app import main as app_main
    from app.models.schemas import PostItem, ScrapeResponse
    from app.telegram_bot import ui_api as ui_mod
    from app.utils import security as sec_mod

    monkeypatch.setattr(ui_mod, "MAX_URLS_PER_JOB", 2)
    monkeypatch.setattr(ui_mod, "MAX_UPLOAD_BYTES", 256)
    monkeypatch.setattr(ui_mod, "MAX_CONCURRENT_JOBS", 1)

    c_a = TestClient(app_main.app)
    r_a = c_a.post("/api/auth/login", json={"password": "BenchSharedPass!2026"}, headers={"X-Forwarded-For": "198.51.100.1"})
    csrf_a = {"X-CSRF-Token": r_a.cookies["zdc_csrf"], "X-Forwarded-For": "198.51.100.1"}

    c_b = TestClient(app_main.app)
    r_b = c_b.post("/api/auth/login", json={"password": "BenchSharedPass!2026"}, headers={"X-Forwarded-For": "198.51.100.2"})
    assert r_b.status_code == 200

    # 1. URL count limit (> MAX_URLS_PER_JOB)
    r_too_many = c_a.post(
        "/api/scrape-and-post",
        json={
            "brand_name": "B",
            "urls": [
                "https://www.youtube.com/@a",
                "https://www.youtube.com/@b",
                "https://www.youtube.com/@c",
            ],
            "max_posts": 1,
        },
        headers=csrf_a,
    )
    assert r_too_many.status_code == 400

    # 2. SSRF URL blocked synchronously on upload & extension
    r_ssrf_ext = c_a.post(
        "/api/extension/submit",
        json={
            "profile_url": "http://169.254.169.254/latest/meta-data/",
            "platform": "youtube",
            "urls": ["https://www.youtube.com/shorts/1"],
        },
        headers=csrf_a,
    )
    assert r_ssrf_ext.status_code == 400

    r_ssrf_upload = c_a.post(
        "/api/upload-and-post",
        files={"file": ("bad.txt", b"Brand:\nhttp://127.0.0.1:8000/instagram.com/\n", "text/plain")},
        headers=csrf_a,
    )
    assert r_ssrf_upload.status_code == 400

    # 3. Upload size cap (> MAX_UPLOAD_BYTES)
    oversized = b"Brand:\nhttps://www.youtube.com/@x\n" * 20
    r_big = c_a.post(
        "/api/upload-and-post",
        files={"file": ("big.txt", oversized, "text/plain")},
        headers=csrf_a,
    )
    assert r_big.status_code == 413

    # 4. Duplicate & concurrent job blocking
    fp = ui_mod._job_fingerprint({"brand": "b", "urls": ["https://www.youtube.com/@x"], "max": 1})
    ui_mod.add_active_run("existing_run_1", 1, owner_id="other_owner", fingerprint=fp)

    r_dup = c_a.post(
        "/api/scrape-and-post",
        json={"brand_name": "B", "urls": ["https://www.youtube.com/@x"], "max_posts": 1},
        headers=csrf_a,
    )
    assert r_dup.status_code in (409, 429)

    ui_mod.clear_runtime_job_state()

    # 5. Job ownership & output report isolation between User A and User B
    async def mock_scrape(url, platform, max_posts=1):
        return ScrapeResponse(
            platform=platform,
            profile_url=url,
            posts_found=1,
            posts=[PostItem(post_url="https://www.youtube.com/shorts/own1", platform="youtube")],
        )

    with patch.object(ui_mod, "scrape_profile", side_effect=mock_scrape), \
         patch.object(ui_mod, "send_brand_message", new=AsyncMock(return_value=True)), \
         patch("asyncio.sleep", new=AsyncMock()):
        r_run = c_a.post(
            "/api/scrape-and-post",
            json={"brand_name": "OwnerA", "urls": ["https://www.youtube.com/@ownera"], "max_posts": 1},
            headers=csrf_a,
        )
        assert r_run.status_code == 200
        run_id = r_run.json()["run_id"]

    # Owner A reads status & output successfully
    st_a = c_a.get(f"/api/status/{run_id}")
    assert st_a.status_code == 200
    out_file = st_a.json()["output_file"]
    assert c_a.get(f"/output/{out_file}").status_code == 200

    # Different session Owner B is denied access to Owner A's job status and output file
    assert c_b.get(f"/api/status/{run_id}").status_code == 403
    assert c_b.get(f"/output/{out_file}").status_code == 403

    # 6. Per-IP scrape rate limiting
    monkeypatch.setattr(sec_mod, "SCRAPE_RATE_LIMIT_MAX", 2)
    ext_payload = {
        "profile_url": "https://www.youtube.com/@x",
        "platform": "youtube",
        "urls": ["https://www.youtube.com/shorts/1"],
    }
    rl_headers = {"X-CSRF-Token": r_b.cookies["zdc_csrf"], "X-Forwarded-For": "198.51.100.99"}
    assert c_b.post("/api/extension/submit", json=ext_payload, headers=rl_headers).status_code == 200
    assert c_b.post("/api/extension/submit", json=ext_payload, headers=rl_headers).status_code == 200
    r_throttled = c_b.post("/api/extension/submit", json=ext_payload, headers=rl_headers)
    assert r_throttled.status_code == 429
    assert int(r_throttled.headers.get("retry-after", "0")) >= 1


def test_abandoned_job_cleanup_and_error_sanitization(auth_env, monkeypatch):
    from app.telegram_bot import ui_api as ui_mod
    from app.utils import security as sec_mod

    ui_mod.add_active_run("stale_run", 1)
    ui_mod.active_runs["stale_run"]["_updated_at"] = time.monotonic() - (ui_mod.JOB_TIMEOUT_SECONDS + 5)
    ui_mod.cleanup_abandoned_runs()
    assert ui_mod.active_runs["stale_run"]["status"] == "failed"

    monkeypatch.setenv("APIFY_TOKEN", "apify_api_SecretValue12345")
    scrubbed = sec_mod.sanitize_error_message(
        "Failed via http://myuser:mypass@1.2.3.4:8080 with apify_api_SecretValue12345 "
        "and bot 123456789:AAHabcdef_ghijklmnop123456"
    )
    assert "mypass" not in scrubbed
    assert "SecretValue12345" not in scrubbed
    assert "AAHabcdef" not in scrubbed
    assert "[REDACTED]" in scrubbed


def test_graceful_shutdown_cancels_active_tasks():
    from app.telegram_bot import ui_api as ui_mod

    ui_mod.clear_runtime_job_state()

    async def exercise():
        async def sleeper():
            await asyncio.sleep(30)

        t = asyncio.create_task(sleeper())
        ui_mod.ACTIVE_TASKS["run_shutdown"] = t
        await asyncio.sleep(0.02)
        await ui_mod.shutdown_background_runs()
        assert t.cancelled() or t.done()
        assert len(ui_mod.ACTIVE_TASKS) == 0

    asyncio.run(exercise())


def test_uptimerobot_health_public_fast_and_non_intrusive(auth_env):
    from app import main as app_main
    from app.scrapers import router as scraper_router

    client = TestClient(app_main.app)

    with patch.object(scraper_router, "scrape_profile", side_effect=AssertionError("Must not scrape")):
        r_get = client.get("/health")
        r_head = client.head("/health")

    assert r_get.status_code == 200
    assert r_head.status_code == 200
    body = r_get.json()
    assert body["status"] == "ok"
    assert "telegram_configured" not in body
    assert "auth_required" not in body
    assert "AdminOnlyToken" not in r_get.text
    assert "BenchSharedPass" not in r_get.text


def test_no_secrets_exposed_in_static_or_auth_responses(auth_env):
    from app import main as app_main

    login_html = (PROJECT_ROOT / "static" / "login.html").read_text(encoding="utf-8")
    index_html = (PROJECT_ROOT / "static" / "index.html").read_text(encoding="utf-8")
    for doc in (login_html, index_html):
        assert "API_AUTH_TOKEN" not in doc
        assert "ACCESS_PASSWORD" not in doc
        assert "zdc_api_token" not in doc
        assert "BenchSharedPass" not in doc

    client = TestClient(app_main.app)
    r_login = client.post("/api/auth/login", json={"password": "BenchSharedPass!2026"})
    assert "AdminOnlyToken" not in r_login.text
    assert "BenchSharedPass" not in r_login.text

    r_check = client.get("/api/auth/check")
    assert r_check.status_code == 200
    assert "AdminOnlyToken" not in r_check.text
    assert "BenchSharedPass" not in r_check.text
