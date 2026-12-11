"""
SMTP Email Delivery Utility for ZDCURLCollector Daily Batch Reports.
Uses TLS/STARTTLS with credentials sourced strictly from app.utils.config.get_smtp_config().
Never logs SMTP passwords or raw secret values.
"""

import asyncio
import base64
import html
import logging
import smtplib
import ssl
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Optional

import httpx

from app.utils.config import get_smtp_config
from app.utils.security import sanitize_error_message

logger = logging.getLogger(__name__)


def build_daily_report_email_bodies(
    brand_results: dict[str, list[dict[str, Any]]],
    brands_processed: int,
    total_sent: int,
    total_urls: int,
    report_filename: str,
) -> tuple[str, str]:
    """Build plain-text and HTML summary bodies for the daily batch run."""
    run_date = datetime.now().strftime("%Y-%m-%d %H:%M")
    total_brands = len(brand_results)

    plain_lines = [
        f"ZDCURLCollector Daily Report — {run_date}",
        f"Brands with new posts: {brands_processed}/{total_brands}",
        f"Total URLs checked: {total_urls}",
        f"New posts collected/sent: {total_sent}",
        f"Attached report file: {report_filename}",
        "",
    ]

    html_sections = [
        "<html><body style='font-family:Arial,sans-serif;color:#0f172a;background:#f8fafc;padding:20px;'>",
        "<div style='max-width:720px;margin:0 auto;background:#ffffff;border:1px solid #e2e8f0;border-radius:12px;padding:20px;'>",
        f"<h2 style='margin-top:0;color:#0f172a;'>ZDCURLCollector Daily Report</h2>",
        f"<p style='color:#475569;margin-bottom:16px;'>Run finished: <b>{html.escape(run_date)}</b> · "
        f"Brands updated: <b>{brands_processed}/{total_brands}</b> · "
        f"New posts: <b>{total_sent}</b> · URLs checked: <b>{total_urls}</b></p>",
    ]

    for brand, rows in brand_results.items():
        plain_lines.append(f"=== {brand} ===")
        html_sections.append(
            f"<h3 style='margin:16px 0 6px;border-bottom:1px solid #e2e8f0;padding-bottom:4px;'>{html.escape(brand)}</h3><ul style='margin:6px 0 12px;padding-left:18px;'>"
        )
        for row in rows:
            plat = str(row.get("platform", "unknown")).upper()
            status = row.get("status")
            detail = row.get("status_detail", "")
            posts = row.get("posts") or []
            if status == "success" and posts:
                urls = [str(p.get("post_url", "")) for p in posts if p.get("post_url")]
                plain_lines.append(f"  [{plat}] {len(urls)} new: " + ", ".join(urls))
                links_html = "<br>".join(
                    f"<a href='{html.escape(u, quote=True)}'>{html.escape(u)}</a>" for u in urls
                )
                html_sections.append(f"<li><b>{html.escape(plat)}</b> ({len(urls)}):<br>{links_html}</li>")
            elif status == "success":
                msg = str(row.get("message") or detail or "No new posts found")
                plain_lines.append(f"  [{plat}] {msg}")
                html_sections.append(f"<li><b>{html.escape(plat)}</b>: {html.escape(msg)}</li>")
            else:
                err = sanitize_error_message(str(row.get("error") or "Failed"))
                plain_lines.append(f"  [{plat}] Failed ({err})")
                html_sections.append(
                    f"<li style='color:#b91c1c;'><b>{html.escape(plat)}</b>: Failed ({html.escape(err)})</li>"
                )
        plain_lines.append("")
        html_sections.append("</ul>")

    html_sections.append(
        f"<p style='font-size:12px;color:#64748b;margin-top:20px;'>Attached file: <code>{html.escape(report_filename)}</code></p>"
        "</div></body></html>"
    )
    return "\n".join(plain_lines), "".join(html_sections)


def _send_smtp_sync(
    subject: str,
    text_body: str,
    html_body: Optional[str] = None,
    attachment_path: Optional[Path] = None,
) -> tuple[bool, str]:
    cfg = get_smtp_config()
    if not cfg["configured"]:
        return False, "SMTP credentials not configured (SMTP_USERNAME/SMTP_PASSWORD/EMAIL_TO required)"

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = cfg["from_addr"]
    msg["To"] = ", ".join(cfg["recipients"])
    msg.set_content(text_body)
    if html_body:
        msg.add_alternative(html_body, subtype="html")

    if attachment_path and attachment_path.is_file():
        data = attachment_path.read_bytes()
        msg.add_attachment(
            data,
            maintype="text",
            subtype="plain",
            filename=attachment_path.name,
        )

    ctx = ssl.create_default_context()
    try:
        if cfg["port"] == 465:
            with smtplib.SMTP_SSL(cfg["host"], cfg["port"], timeout=10, context=ctx) as server:
                server.login(cfg["username"], cfg["password"])
                server.send_message(msg)
        else:
            with smtplib.SMTP(cfg["host"], cfg["port"], timeout=10) as server:
                server.ehlo()
                server.starttls(context=ctx)
                server.ehlo()
                server.login(cfg["username"], cfg["password"])
                server.send_message(msg)
        logger.info(f"📧 Daily report email sent to {', '.join(cfg['recipients'])}")
        return True, f"Email sent to {', '.join(cfg['recipients'])}"
    except Exception as e:
        safe_err = sanitize_error_message(str(e))
        if "unreachable" in safe_err.lower() or "timed out" in safe_err.lower():
            safe_err = f"{safe_err} (note: some cloud free tiers like Render Free block outbound SMTP ports 465/587; GitHub Actions cron relays email via HTTPS)"
        logger.error(f"❌ SMTP send failed: {safe_err}")
        return False, safe_err


async def _send_via_webhook(
    cfg: dict[str, Any],
    subject: str,
    text_body: str,
    html_body: Optional[str],
    attachment_path: Optional[Path],
) -> tuple[bool, str]:
    payload: dict[str, Any] = {
        "to": ", ".join(cfg["recipients"]),
        "subject": subject,
        "text": text_body,
        "html": html_body or "",
    }
    if cfg.get("webhook_secret"):
        payload["secret"] = cfg["webhook_secret"]
    if attachment_path and attachment_path.is_file():
        payload["attachment_name"] = attachment_path.name
        payload["attachment_b64"] = base64.b64encode(attachment_path.read_bytes()).decode("ascii")

    try:
        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            resp = await client.post(cfg["webhook_url"], json=payload)
        if resp.status_code < 400:
            logger.info(f"📧 Daily report relayed via HTTPS webhook to {payload['to']}")
            return True, f"Email relayed via HTTPS webhook to {payload['to']}"
        return False, sanitize_error_message(f"Webhook returned HTTP {resp.status_code}")
    except Exception as e:
        return False, sanitize_error_message(str(e))


async def _send_via_resend(
    cfg: dict[str, Any],
    subject: str,
    text_body: str,
    html_body: Optional[str],
    attachment_path: Optional[Path],
) -> tuple[bool, str]:
    from_addr = cfg["from_addr"] or "ZDCURLCollector <onboarding@resend.dev>"
    if from_addr.endswith("@gmail.com"):
        from_addr = "ZDCURLCollector <onboarding@resend.dev>"
    payload: dict[str, Any] = {
        "from": from_addr,
        "to": cfg["recipients"],
        "subject": subject,
        "text": text_body,
    }
    if html_body:
        payload["html"] = html_body
    if attachment_path and attachment_path.is_file():
        payload["attachments"] = [
            {
                "filename": attachment_path.name,
                "content": base64.b64encode(attachment_path.read_bytes()).decode("ascii"),
            }
        ]
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {cfg['resend_api_key']}"},
                json=payload,
            )
        if resp.status_code < 400:
            return True, f"Email sent via Resend to {', '.join(cfg['recipients'])}"
        return False, sanitize_error_message(f"Resend returned HTTP {resp.status_code}: {resp.text[:160]}")
    except Exception as e:
        return False, sanitize_error_message(str(e))


async def send_daily_report_email(
    subject: str,
    text_body: str,
    html_body: Optional[str] = None,
    attachment_path: Optional[Path] = None,
) -> tuple[bool, str]:
    """Send an email report preferring HTTPS relays (cloud-safe on Render/Actions) then direct SMTP."""
    cfg = get_smtp_config()
    if cfg.get("webhook_url"):
        return await _send_via_webhook(cfg, subject, text_body, html_body, attachment_path)
    if cfg.get("resend_api_key"):
        return await _send_via_resend(cfg, subject, text_body, html_body, attachment_path)
    return await asyncio.to_thread(_send_smtp_sync, subject, text_body, html_body, attachment_path)
