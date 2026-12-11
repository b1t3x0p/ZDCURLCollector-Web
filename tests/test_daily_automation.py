import asyncio
import base64
import gzip
from email import message_from_bytes
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def daily_env(tmp_path, monkeypatch):
    monkeypatch.setenv("ACCESS_PASSWORD", "DailyBenchPass!2026")
    monkeypatch.setenv("API_AUTH_TOKEN", "DailyBearerToken!2026")
    monkeypatch.setenv("COOKIE_SECURE", "false")
    monkeypatch.setenv("ENABLE_SCHEDULER", "false")
    monkeypatch.setenv("ENABLE_TELEGRAM_POLLING", "false")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123456:DAILY_FAKE_BOT")
    monkeypatch.setenv("TELEGRAM_CHANNEL_ID", "-100999888777")
    monkeypatch.setenv("DEDUP_PATH", str(tmp_path / "sent_posts.json"))
    monkeypatch.setenv("DAILY_LINKS_PATH", str(tmp_path / "missing_daily_links.txt"))
    monkeypatch.setenv("SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USERNAME", "sender@example.com")
    monkeypatch.setenv("SMTP_PASSWORD", "abcd efgh ijkl mnop")
    monkeypatch.setenv("EMAIL_TO", "dest@example.com")
    monkeypatch.chdir(tmp_path)

    from app.telegram_bot import dedup as dedup_mod
    from app.telegram_bot import ui_api as ui_mod
    from app.utils import health as health_mod
    from app.utils import security as sec_mod

    dedup_mod.DEDUP_PATH = tmp_path / "sent_posts.json"
    sec_mod.clear_all_auth_state()
    ui_mod.clear_runtime_job_state()
    health_mod.clear_health_telemetry()
    return tmp_path


def test_smtp_config_and_daily_links_b64_decoding(daily_env, monkeypatch):
    from app.utils.config import get_daily_links_text, get_smtp_config

    cfg = get_smtp_config()
    assert cfg["configured"] is True
    assert cfg["password"] == "abcdefghijklmnop"
    assert cfg["recipients"] == ["dest@example.com"]

    raw_txt = "BrandOne:\nhttps://www.youtube.com/@brandone\n"
    raw_b64 = base64.b64encode(raw_txt.encode("utf-8")).decode("ascii")
    monkeypatch.setenv("LINKS_FILE_B64", raw_b64)
    txt, src = get_daily_links_text()
    assert src == "LINKS_FILE_B64"
    assert "https://www.youtube.com/@brandone" in txt

    gz_b64 = base64.b64encode(gzip.compress(raw_txt.encode("utf-8"))).decode("ascii")
    monkeypatch.setenv("LINKS_FILE_B64", gz_b64)
    txt_gz, src_gz = get_daily_links_text()
    assert src_gz == "LINKS_FILE_B64"
    assert "https://www.youtube.com/@brandone" in txt_gz


def test_emailer_sends_starttls_and_attaches_report(daily_env, monkeypatch):
    from app.utils import emailer

    report_file = daily_env / "daily_out.txt"
    report_file.write_text("BrandOne\n\nYoutube:\nhttps://www.youtube.com/shorts/abc123\n", encoding="utf-8")

    sent_payloads = []

    class FakeSMTP:
        def __init__(self, host, port, timeout=30):
            self.host = host
            self.port = port
            self.tls_called = False
            self.logged_in = None

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def ehlo(self):
            pass

        def starttls(self, context=None):
            self.tls_called = True

        def login(self, user, password):
            self.logged_in = (user, password)

        def send_message(self, msg):
            sent_payloads.append((self.tls_called, self.logged_in, msg.as_bytes()))

    monkeypatch.setattr(emailer.smtplib, "SMTP", FakeSMTP)

    text_body, html_body = emailer.build_daily_report_email_bodies(
        brand_results={
            "BrandOne": [
                {
                    "platform": "youtube",
                    "status": "success",
                    "posts_sent": 1,
                    "posts": [{"post_url": "https://www.youtube.com/shorts/abc123"}],
                }
            ]
        },
        brands_processed=1,
        total_sent=1,
        total_urls=1,
        report_filename=report_file.name,
    )
    ok, detail = asyncio.run(
        emailer.send_daily_report_email(
            subject="Daily Test",
            text_body=text_body,
            html_body=html_body,
            attachment_path=report_file,
        )
    )
    assert ok is True
    assert "dest@example.com" in detail
    assert "abcdefghijklmnop" not in detail
    assert len(sent_payloads) == 1
    tls_ok, creds, raw_bytes = sent_payloads[0]
    assert tls_ok is True
    assert creds == ("sender@example.com", "abcdefghijklmnop")

    parsed = message_from_bytes(raw_bytes)
    assert parsed["Subject"] == "Daily Test"
    attachments = [part for part in parsed.walk() if part.get_filename() == "daily_out.txt"]
    assert len(attachments) == 1
    assert "https://www.youtube.com/shorts/abc123" in attachments[0].get_payload(decode=True).decode("utf-8")


def test_cron_daily_run_endpoint_and_email_report(daily_env, monkeypatch):
    from app import main as app_main
    from app.models.schemas import PostItem, ScrapeResponse
    from app.telegram_bot import dedup as dedup_mod
    from app.telegram_bot import ui_api as ui_mod

    raw_txt = "BrandOne:\nhttps://www.youtube.com/@brandone\n"
    monkeypatch.setenv("LINKS_FILE_B64", base64.b64encode(raw_txt.encode("utf-8")).decode("ascii"))

    client = TestClient(app_main.app)

    # Unauthenticated call must fail
    assert client.post("/api/cron/daily-run").status_code == 401

    emailed = []

    async def fake_email(subject, text_body, html_body=None, attachment_path=None):
        emailed.append((subject, attachment_path, attachment_path.read_text(encoding="utf-8") if attachment_path else ""))
        return True, "Email sent to dest@example.com"

    async def fake_scrape(url, platform, max_posts=1):
        return ScrapeResponse(
            platform=platform,
            profile_url=url,
            posts_found=1,
            posts=[PostItem(post_url="https://www.youtube.com/shorts/daily1", platform=platform)],
        )

    headers = {"Authorization": "Bearer DailyBearerToken!2026"}
    with patch.object(ui_mod, "scrape_profile", side_effect=fake_scrape), \
         patch.object(ui_mod, "send_brand_message", new=AsyncMock(return_value=True)), \
         patch.object(ui_mod, "send_daily_report_email", side_effect=fake_email), \
         patch("asyncio.sleep", new=AsyncMock()):
        resp = client.post("/api/cron/daily-run", headers=headers)
        assert resp.status_code == 200
        body = resp.json()
        assert body["brands"] == 1
        assert body["total_urls"] == 1
        run_id = body["run_id"]
        st = client.get(f"/api/status/{run_id}", headers=headers).json()

    assert st["status"] == "completed"
    assert st["total_new_posts"] == 1
    assert st["email_sent"] is True
    assert len(emailed) == 1
    assert emailed[0][1] is not None and emailed[0][1].exists()
    assert "https://www.youtube.com/shorts/daily1" in emailed[0][2]
    assert not dedup_mod.is_new("https://www.youtube.com/shorts/daily1")


def test_cron_daily_run_max_brands_slices_cleanly(daily_env, monkeypatch):
    from app import main as app_main
    from app.models.schemas import ScrapeResponse
    from app.telegram_bot import ui_api as ui_mod

    raw_txt = (
        "BrandOne:\nhttps://www.youtube.com/@brandone\n\n"
        "BrandTwo:\nhttps://www.youtube.com/@brandtwo\n"
    )
    monkeypatch.setenv("LINKS_FILE_B64", base64.b64encode(raw_txt.encode("utf-8")).decode("ascii"))
    client = TestClient(app_main.app)
    headers = {"Authorization": "Bearer DailyBearerToken!2026"}

    with patch.object(
        ui_mod,
        "scrape_profile",
        new=AsyncMock(return_value=ScrapeResponse(platform="youtube", profile_url="https://www.youtube.com/@brandone", posts_found=0, posts=[])),
    ), patch.object(
        ui_mod,
        "send_daily_report_email",
        new=AsyncMock(return_value=(True, "Email sent to dest@example.com")),
    ), patch("asyncio.sleep", new=AsyncMock()):
        resp = client.post("/api/cron/daily-run?max_brands=1&send_email=false", headers=headers)
        assert resp.status_code == 200
        body = resp.json()
        assert body["brands"] == 1
        assert body["total_urls"] == 1


def test_https_webhook_email_relay_attaches_report(daily_env, monkeypatch):
    from app.utils import emailer

    monkeypatch.setenv("MAIL_WEBHOOK_URL", "https://script.google.com/macros/s/fake/exec")
    monkeypatch.setenv("MAIL_WEBHOOK_SECRET", "hook_sec_123")
    report_file = daily_env / "relay_out.txt"
    report_file.write_text("BrandOne\nhttps://www.youtube.com/shorts/abc123\n", encoding="utf-8")

    posted = []

    class FakeResp:
        status_code = 200
        text = '{"ok":true}'

    class FakeClient:
        def __init__(self, *a, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def post(self, url, json=None, headers=None):
            posted.append((url, json))
            return FakeResp()

    with patch.object(emailer.httpx, "AsyncClient", FakeClient):
        ok, detail = asyncio.run(
            emailer.send_daily_report_email(
                subject="Webhook Test",
                text_body="Summary text",
                html_body="<p>Summary</p>",
                attachment_path=report_file,
            )
        )

    assert ok is True
    assert "HTTPS webhook" in detail
    assert len(posted) == 1
    assert posted[0][0] == "https://script.google.com/macros/s/fake/exec"
    assert posted[0][1]["secret"] == "hook_sec_123"
    assert posted[0][1]["attachment_name"] == "relay_out.txt"
    assert base64.b64decode(posted[0][1]["attachment_b64"]).decode("utf-8").startswith("BrandOne")
