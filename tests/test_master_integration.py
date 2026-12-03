"""
Tests for centralized config, numbered Apify token pool, canonical URL normalization,
non-destructive integration health checks, and dashboard status telemetry.
"""

import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


@pytest.fixture
def master_env(tmp_path, monkeypatch):
    from app.telegram_bot import dedup as dedup_mod
    from app.telegram_bot import ui_api as ui_mod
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
    health_mod.clear_health_telemetry()

    monkeypatch.setenv("ACCESS_PASSWORD", "MasterBenchPass!2026")
    monkeypatch.setenv("API_AUTH_TOKEN", "MasterAdminSecret-999")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "0000000000:TEST_SECRET_TG_TOKEN")
    monkeypatch.setenv("TELEGRAM_CHANNEL_ID", "-1009999999999")
    for k in (
        "APIFY_TOKEN",
        "APIFY_TOKEN_2",
        "APIFY_TOKEN_3",
        "APIFY_TOKEN_4",
        "APIFY_TOKEN_BACKUP",
        "APIFY_TOKENS",
        "APIFY_LINKEDIN_TOKEN",
        "APIFY_INSTAGRAM_TOKEN",
    ):
        monkeypatch.delenv(k, raising=False)

    yield tmp_path
    ui_mod.clear_runtime_job_state()
    sec_mod.clear_all_auth_state()
    health_mod.clear_health_telemetry()


def test_centralized_config_numbered_apify_tokens_and_secret_free_inventory(master_env, monkeypatch):
    from app.utils import config as cfg_mod

    monkeypatch.setenv("APIFY_TOKEN", "tok_primary_secret")
    monkeypatch.setenv("APIFY_TOKEN_2", "tok_two_secret")
    monkeypatch.setenv("APIFY_TOKEN_4", "tok_four_secret")
    monkeypatch.setenv("APIFY_TOKEN_BACKUP", "tok_backup_secret")
    monkeypatch.setenv("APIFY_LINKEDIN_TOKEN", "tok_li_secret")

    tokens = cfg_mod.get_apify_tokens("APIFY_LINKEDIN_TOKEN")
    assert tokens == [
        "tok_li_secret",
        "tok_primary_secret",
        "tok_two_secret",
        "tok_four_secret",
        "tok_backup_secret",
    ]

    inv = cfg_mod.get_integration_inventory()
    serialized = str(inv)
    assert "tok_primary_secret" not in serialized
    assert "TEST_SECRET_TG_TOKEN" not in serialized
    assert "MasterBenchPass" not in serialized
    assert "MasterAdminSecret" not in serialized
    assert inv["apify"]["token_count"] == 4
    assert "APIFY_TOKEN_4" in inv["apify"]["present_vars"]


def test_url_normalization_strips_trackers_preserves_meaningful_keys_and_rejects_malformed():
    from app.utils.platform_detector import normalize_post_url

    assert (
        normalize_post_url("http://instagram.com/reels/DaDXJOljZCl/?igsh=TRACKER#frag", "instagram")
        == "https://www.instagram.com/reel/DaDXJOljZCl/"
    )
    assert (
        normalize_post_url("https://in.pinterest.com/pin/683843524715495243/?mt=login&utm_source=x", "pinterest")
        == "https://www.pinterest.com/pin/683843524715495243/"
    )
    assert (
        normalize_post_url("http://m.facebook.com/permalink.php?story_fbid=11&id=22&fbclid=XYZ", "facebook")
        == "https://www.facebook.com/permalink.php?story_fbid=11&id=22"
    )
    assert (
        normalize_post_url("https://m.youtube.com/watch?v=abc123&t=42s&si=TRACK", "youtube")
        == "https://www.youtube.com/watch?v=abc123&t=42s"
    )
    assert (
        normalize_post_url("https://in.linkedin.com/feed/update/urn:li:activity:7477126191892733952/?trk=abc", "linkedin")
        == "https://www.linkedin.com/feed/update/urn:li:activity:7477126191892733952/"
    )

    assert normalize_post_url("https://www.instagram.com/p/%ZZinvalid/", "instagram") is None
    assert normalize_post_url("https://www.instagram.com/reel/abc/", "facebook") is None
    assert normalize_post_url("http://127.0.0.1:8000/p/123", "instagram") is None
    assert normalize_post_url("https://www.instagram.com/", "instagram") is None


def test_integrations_health_endpoint_auth_and_live_readonly_probes(master_env, monkeypatch):
    from app import main as app_main
    from app.utils import health as health_mod

    client = TestClient(app_main.app)

    # Unauthenticated access blocked
    assert client.get("/api/integrations/health").status_code == 401

    assert client.post("/api/auth/login", json={"password": "MasterBenchPass!2026"}).status_code == 200

    # Snapshot without live probing reports NOT_TESTED cleanly
    snap = client.get("/api/integrations/health?live=false")
    assert snap.status_code == 200
    body = snap.json()
    assert body["live_checked"] is False
    assert body["telegram"]["status"] == "NOT_TESTED"
    assert body["platforms"]["pinterest"]["status"] == "NOT_TESTED"

    # Mock non-destructive live checks
    monkeypatch.setenv("APIFY_TOKEN", "apify_api_live_test_1")

    with patch.object(
        health_mod,
        "_probe_telegram_readonly",
        new=AsyncMock(return_value={"status": "CONNECTED", "auth_status": "valid", "detail": "Bot @zdc verified", "checked_at": "now"}),
    ), patch.object(
        health_mod,
        "_probe_apify_readonly",
        new=AsyncMock(return_value={"status": "AUTHENTICATION_FAILED", "auth_status": "invalid", "valid_tokens": 0, "total_tokens": 1, "detail": "HTTP 401", "checked_at": "now"}),
    ):
        live_resp = client.get("/api/integrations/health?live=true")

    assert live_resp.status_code == 200
    live_data = live_resp.json()
    assert live_data["live_checked"] is True
    assert live_data["telegram"]["status"] == "CONNECTED"
    assert live_data["apify"]["status"] == "AUTHENTICATION_FAILED"
    assert "TEST_SECRET_TG_TOKEN" not in live_resp.text
    assert "apify_api_live_test_1" not in live_resp.text


def test_platform_telemetry_recorded_across_scrape_and_delivery(master_env):
    from app import main as app_main
    from app.models.schemas import PostItem, ScrapeResponse
    from app.telegram_bot import ui_api as ui_mod

    async def fake_scrape(url, platform, max_posts=1):
        if platform == "youtube":
            return ScrapeResponse(
                platform="youtube",
                profile_url=url,
                posts_found=1,
                posts=[PostItem(post_url="https://www.youtube.com/shorts/yt_ok?si=TRACK", platform="youtube")],
            )
        raise RuntimeError("Pinterest timeout")

    client = TestClient(app_main.app)
    r_login = client.post("/api/auth/login", json={"password": "MasterBenchPass!2026"})
    csrf = {"X-CSRF-Token": r_login.cookies["zdc_csrf"]}

    with patch.object(ui_mod, "scrape_profile", side_effect=fake_scrape), \
         patch.object(ui_mod, "send_brand_message", new=AsyncMock(return_value=True)), \
         patch("asyncio.sleep", new=AsyncMock()):
        res = client.post(
            "/api/scrape-and-post",
            json={
                "brand_name": "TelemetryBrand",
                "urls": [
                    "https://www.youtube.com/@TelemetryBrand",
                    "https://www.pinterest.com/TelemetryBrand/",
                ],
                "max_posts": 1,
            },
            headers=csrf,
        )
    assert res.status_code == 200

    health_data = client.get("/api/integrations/health").json()
    assert health_data["platforms"]["youtube"]["status"] == "SUCCEEDED"
    assert health_data["platforms"]["youtube"]["published_count"] == 1
    assert health_data["platforms"]["pinterest"]["status"] == "FAILED"
    assert health_data["platforms"]["pinterest"]["failed_count"] == 1


def test_dashboard_health_panel_states_present():
    html = (PROJECT_ROOT / "static" / "index.html").read_text(encoding="utf-8")
    assert "/api/integrations/health" in html
    assert "CONNECTED" in html
    assert "SUCCEEDED" in html
    assert "AUTHENTICATION_FAILED" in html
    assert "DISCONNECTED" in html
    assert "API_AUTH_TOKEN" not in html
    assert "ACCESS_PASSWORD" not in html


def test_large_batch_200_url_upload_limit(master_env):
    from app import main as app_main
    from app.models.schemas import ScrapeResponse
    from app.telegram_bot import ui_api as ui_mod
    from app.utils.config import get_scraping_limits

    limits = get_scraping_limits()
    assert limits["max_urls_per_job"] >= 200
    assert limits["job_timeout_seconds"] >= 10800

    client = TestClient(app_main.app)
    r_login = client.post("/api/auth/login", json={"password": "MasterBenchPass!2026"})
    csrf = {"X-CSRF-Token": r_login.cookies["zdc_csrf"]}

    lines = ["BatchBrand:\n"] + [f"https://www.youtube.com/@brand{i}\n" for i in range(200)]
    payload_bytes = "".join(lines).encode("utf-8")

    with patch.object(
        ui_mod,
        "scrape_profile",
        new=AsyncMock(return_value=ScrapeResponse(platform="youtube", profile_url="https://www.youtube.com/@brand0", posts_found=0, posts=[])),
    ), patch("asyncio.sleep", new=AsyncMock()):
        res = client.post(
            "/api/upload-and-post",
            files={"file": ("AllPlatFormLinks.txt", payload_bytes, "text/plain")},
            headers=csrf,
        )
    assert res.status_code == 200
    assert res.json().get("run_id")
