"""
Social Media Post Scraper - FastAPI Application
Supports: Instagram, YouTube, Facebook, LinkedIn, Pinterest
"""

import asyncio
import logging
import os
import re
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from app.models.schemas import ErrorResponse, ScrapeRequest, ScrapeResponse
from app.scrapers.router import scrape_profile
from app.telegram_bot.bot import setup_telegram_log_handler
from app.utils.platform_detector import detect_platform
from app.utils.security import (
    CSRF_COOKIE_NAME,
    SESSION_COOKIE_NAME,
    SESSION_TTL_SECONDS,
    check_login_rate_limit,
    create_session,
    enforce_scrape_rate_limit,
    get_allowed_origins,
    get_authenticated_session,
    get_client_ip,
    get_valid_session,
    invalidate_session,
    is_access_password_configured,
    is_authenticated_request,
    is_request_https,
    record_login_failure,
    require_api_auth,
    reset_login_failures,
    sanitize_error_message,
    verify_access_password,
    verify_csrf,
)

# Load .env file if present (skip inside pytest so test fixtures control os.environ)
if not os.getenv("PYTEST_CURRENT_TEST"):
    load_dotenv(override=False)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

setup_telegram_log_handler()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application startup/shutdown events."""
    logger.info("🚀 Social Scraper API starting up...")

    sessions_dir = Path(os.getenv("SESSIONS_DIR", "./sessions"))
    sessions_dir.mkdir(parents=True, exist_ok=True)

    from app.utils.session_manager import has_persistent_profiles, session_exists
    for platform in ["instagram", "facebook", "linkedin", "pinterest"]:
        emoji = {"instagram": "📷", "facebook": "📘", "linkedin": "💼", "pinterest": "📌"}[platform]
        has_profiles = has_persistent_profiles(platform)
        has_json = session_exists(platform)
        if has_profiles or has_json:
            mode = "persistent profile(s)" if has_profiles else "session JSON"
            logger.info(f"{emoji} {platform.capitalize()} auth ready ({mode})")
        else:
            if platform == "pinterest":
                logger.info(f"{emoji} Pinterest does not require login (optional)")
            else:
                logger.warning(
                    f"⚠️  No {platform.capitalize()} session cookies/profiles found. "
                    f"Run: python -m app.tools.login_helper {platform}"
                )

    if not is_access_password_configured():
        logger.warning("⚠️  ACCESS_PASSWORD is not set — dashboard login will remain locked until configured.")

    try:
        from playwright.async_api import async_playwright
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(headless=True, args=["--no-sandbox"])
            await browser.close()
            logger.info("✅ Playwright Chromium is available")
    except Exception as e:
        logger.warning(
            f"⚠️  Playwright Chromium not available: {e}. "
            "Facebook/LinkedIn/Pinterest/Instagram scrapers may fail. "
            "Run: playwright install chromium"
        )

    scheduler = None
    tg_app = None
    if os.getenv("ENABLE_SCHEDULER", "false").strip().lower() == "true":
        if os.getenv("TELEGRAM_BOT_TOKEN", "").strip() and os.getenv("TELEGRAM_CHANNEL_ID", "").strip():
            try:
                from apscheduler.schedulers.asyncio import AsyncIOScheduler
                from app.telegram_bot.scheduler import run_scrape_cycle

                interval_minutes = max(5, int(os.getenv("SCRAPE_INTERVAL_MINUTES", "30")))
                scheduler = AsyncIOScheduler()
                scheduler.add_job(
                    run_scrape_cycle,
                    trigger="interval",
                    minutes=interval_minutes,
                    id="scrape_cycle_single_service",
                    max_instances=1,
                    coalesce=True,
                )
                scheduler.start()
                logger.info(f"⏰ Embedded scheduler started (every {interval_minutes}m, max_instances=1)")
            except Exception as e:
                logger.warning(f"⚠️ Could not start embedded scheduler: {sanitize_error_message(str(e))}")
        else:
            logger.warning("⚠️ ENABLE_SCHEDULER=true skipped: TELEGRAM_BOT_TOKEN/TELEGRAM_CHANNEL_ID missing")

    if os.getenv("ENABLE_TELEGRAM_POLLING", "false").strip().lower() == "true":
        token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
        if token:
            try:
                from telegram import Update
                from telegram.ext import CommandHandler, ContextTypes
                from run_telegram_bot import _build_polling_application

                async def _start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
                    if update.message:
                        await update.message.reply_text("🛡️ ZDC URL Collector service is online.")

                tg_app = await _build_polling_application(token)
                tg_app.add_handler(CommandHandler("start", _start_cmd))
                await tg_app.start()
                await tg_app.updater.start_polling(
                    allowed_updates=["message"],
                    drop_pending_updates=True,
                )
                logger.info("🤖 Embedded Telegram command polling started (single-worker mode)")
            except Exception as e:
                logger.warning(f"⚠️ Embedded Telegram polling disabled: {sanitize_error_message(str(e))}")
                tg_app = None

    yield
    logger.info("🛑 Social Scraper API shutting down gracefully...")

    if scheduler is not None:
        try:
            scheduler.shutdown(wait=False)
        except Exception:
            pass

    if tg_app is not None:
        try:
            await tg_app.updater.stop()
            await tg_app.stop()
            await tg_app.shutdown()
        except Exception:
            pass

    from app.telegram_bot.ui_api import shutdown_background_runs
    await shutdown_background_runs()
    logger.info("👋 Graceful shutdown complete")


app = FastAPI(
    title="Social Media Post Scraper",
    description=(
        "Scrape latest posts from Instagram, YouTube, Facebook, LinkedIn, Pinterest. "
        "Returns real post URLs with captions/titles — no fake data."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_allowed_origins(),
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-API-Key", "X-CSRF-Token"],
)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    if request.url.path.startswith("/api/") or request.url.path == "/login":
        response.headers.setdefault("Cache-Control", "no-store")
    return response


# ── Telegram UI API routes (all protected by require_api_auth) ──
from app.telegram_bot.ui_api import is_output_accessible, SCRAPE_URL_TIMEOUT_SECONDS
from app.telegram_bot.ui_api import router as telegram_router
app.include_router(telegram_router)

os.makedirs("static", exist_ok=True)
os.makedirs("output", exist_ok=True)

_SAFE_OUTPUT_NAME = re.compile(r"^[A-Za-z0-9_.-]+\.txt$")


class LoginRequest(BaseModel):
    password: str = Field(..., min_length=1, max_length=256)


# ── Public Health & Auth Endpoints ─────────────────────────────

@app.api_route("/health", methods=["GET", "HEAD"])
async def health_check():
    """Public UptimeRobot-compatible health check (no browser launch, no DB write, no secrets)."""
    return {"status": "ok", "message": "Social Scraper API is running"}


@app.get("/login", include_in_schema=False)
async def serve_login(request: Request):
    """Serve login page, or redirect to dashboard if already authenticated."""
    if is_authenticated_request(request):
        return RedirectResponse(url="/", status_code=303)
    return FileResponse("static/login.html")


@app.post("/api/auth/login")
async def login(payload: LoginRequest, request: Request, response: Response):
    """Verify shared ACCESS_PASSWORD, apply rate-limiting/lockout, and issue HttpOnly session cookie."""
    client_ip = get_client_ip(request)
    lock_remaining = check_login_rate_limit(client_ip)
    if lock_remaining is not None:
        raise HTTPException(
            status_code=429,
            detail=f"Too many failed login attempts. Try again in {lock_remaining} seconds.",
            headers={"Retry-After": str(lock_remaining)},
        )

    if not is_access_password_configured():
        raise HTTPException(status_code=503, detail="Server access password is not configured")

    if not verify_access_password(payload.password):
        lockout = record_login_failure(client_ip)
        if lockout is not None:
            raise HTTPException(
                status_code=429,
                detail=f"Too many failed login attempts. Locked for {lockout} seconds.",
                headers={"Retry-After": str(lockout)},
            )
        raise HTTPException(status_code=401, detail="Invalid access password")

    reset_login_failures(client_ip)
    # Prevent session fixation by invalidating any prior cookie before issuing a new ID
    old_sid = request.cookies.get(SESSION_COOKIE_NAME)
    if old_sid:
        invalidate_session(old_sid)

    sid = create_session(client_ip)
    session_rec = get_valid_session(sid)
    use_secure = is_request_https(request)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=sid,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        secure=use_secure,
        samesite="lax",
        path="/",
    )
    if session_rec is not None:
        response.set_cookie(
            key=CSRF_COOKIE_NAME,
            value=session_rec.csrf_token,
            max_age=SESSION_TTL_SECONDS,
            httponly=False,
            secure=use_secure,
            samesite="lax",
            path="/",
        )
    return {"status": "authenticated"}


@app.post("/api/auth/logout")
async def logout(request: Request, response: Response):
    """Invalidate server-side session (with CSRF protection when active) and clear cookies."""
    active_session = get_authenticated_session(request)
    if active_session is not None:
        verify_csrf(request, active_session)

    sid = request.cookies.get(SESSION_COOKIE_NAME)
    invalidate_session(sid)
    use_secure = is_request_https(request)
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/", secure=use_secure, samesite="lax")
    response.delete_cookie(key=CSRF_COOKIE_NAME, path="/", secure=use_secure, samesite="lax")
    return {"status": "logged_out"}


# ── Protected Dashboard & Output Endpoints ─────────────────────

@app.get("/", include_in_schema=False)
async def serve_ui(request: Request):
    """Serve the protected dashboard UI; redirect unauthenticated visitors to /login."""
    if not is_authenticated_request(request):
        return RedirectResponse(url="/login", status_code=303)
    return FileResponse("static/index.html")


@app.get("/static/{asset_name}", include_in_schema=False)
async def serve_static_protected(asset_name: str, request: Request):
    """Serve static assets only to authenticated sessions (login.html is served at /login)."""
    if asset_name == "login.html":
        return FileResponse("static/login.html")
    if not is_authenticated_request(request):
        raise HTTPException(status_code=401, detail="Authentication required")
    static_root = Path("static").resolve()
    target = (static_root / asset_name).resolve()
    if target.parent != static_root or not target.is_file():
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(target)


@app.get("/output/{filename}", include_in_schema=False)
async def get_output_report(filename: str, owner_id: str = Depends(require_api_auth)):
    """Serve generated output reports safely with auth, ownership check, and traversal protection."""
    if not _SAFE_OUTPUT_NAME.match(filename):
        raise HTTPException(status_code=400, detail="Invalid report filename")
    output_root = Path("output").resolve()
    target = (output_root / filename).resolve()
    if target.parent != output_root or not target.is_file():
        raise HTTPException(status_code=404, detail="Report not found")
    if not is_output_accessible(filename, owner_id):
        raise HTTPException(status_code=403, detail="Not authorized to access this report")
    return FileResponse(target, media_type="text/plain; charset=utf-8", filename=filename)


@app.post(
    "/recent-posts",
    response_model=ScrapeResponse,
    dependencies=[Depends(require_api_auth)],
    summary="Get latest posts from a social media profile",
    responses={
        400: {"model": ErrorResponse, "description": "Bad request — invalid URL or unsupported platform"},
        401: {"model": ErrorResponse, "description": "Unauthorized"},
        403: {"model": ErrorResponse, "description": "CSRF / Forbidden"},
        422: {"model": ErrorResponse, "description": "Validation error"},
        429: {"model": ErrorResponse, "description": "Rate limit exceeded"},
        500: {"model": ErrorResponse, "description": "Scraper error"},
    },
)
async def recent_posts(scrape_req: ScrapeRequest, request: Request):
    """Scrape the latest posts from a social media profile URL."""
    enforce_scrape_rate_limit(request)
    url = str(scrape_req.url).strip()
    logger.info(f"📥 Scrape request received for: {url}")

    platform = detect_platform(url)
    if not platform:
        raise HTTPException(
            status_code=400,
            detail={
                "error": "Unsupported platform",
                "url": url,
                "message": (
                    f"Could not detect valid platform from URL: {url}. "
                    f"Supported: instagram, youtube, facebook, linkedin, pinterest"
                ),
            },
        )

    logger.info(f"🔍 Detected platform: {platform.upper()}")

    try:
        result = await asyncio.wait_for(
            scrape_profile(url=url, platform=platform, max_posts=scrape_req.max_posts),
            timeout=SCRAPE_URL_TIMEOUT_SECONDS,
        )
        return result
    except asyncio.TimeoutError:
        raise HTTPException(status_code=504, detail={"error": "Timeout", "detail": "Scrape request timed out"})
    except ValueError as e:
        raise HTTPException(status_code=400, detail={"error": "Bad request", "detail": sanitize_error_message(str(e))})
    except RuntimeError:
        raise HTTPException(status_code=500, detail={"error": "Scraper error", "detail": "Scraping failed"})
    except Exception as e:
        logger.exception(f"Unexpected error scraping {url}: {sanitize_error_message(str(e))}")
        raise HTTPException(
            status_code=500,
            detail={"error": "Unexpected error", "detail": "Internal scraper failure"},
        )


@app.exception_handler(Exception)
async def global_exception_handler(request, exc):
    logger.exception(f"Unhandled exception: {exc}")
    return JSONResponse(
        status_code=500,
        content={"error": "Internal server error", "detail": "An unexpected error occurred"},
    )
