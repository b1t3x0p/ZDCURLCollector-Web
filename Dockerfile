# ──────────────────────────────────────────────────────────────────
# Social Media Scraper API - Dockerfile
# Python 3.12 + Playwright Chromium + yt-dlp (Non-Root Hardened)
# ──────────────────────────────────────────────────────────────────

FROM python:3.12-slim-bookworm

# ── Base tools for healthcheck and TLS ───────────────────────────
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# ── App & non-root user setup ────────────────────────────────────
WORKDIR /app

RUN groupadd --system --gid 1000 appuser && \
    useradd --system --uid 1000 --gid appuser --create-home --home-dir /home/appuser appuser

# Install pinned Python dependencies reproducibly
COPY requirements.lock.txt .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r requirements.lock.txt

# Install Playwright Chromium & ALL required OS system deps (incl. libxfixes3)
# into a shared location readable by non-root appuser
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
RUN playwright install-deps chromium && \
    playwright install chromium && \
    chmod -R a+rX /ms-playwright && \
    rm -rf /var/lib/apt/lists/*

# ── Copy application source (never copy .env secrets into image) ──
COPY app/ ./app/
COPY static/ ./static/
COPY run.py .

# ── Runtime dirs with non-root ownership ─────────────────────────
RUN mkdir -p /app/sessions /app/data /app/output /app/logs /app/config /app/debug_screenshots && \
    chown -R appuser:appuser /app

# ── Environment variables (override at runtime) ───────────────
ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1
ENV SESSIONS_DIR=/app/sessions
ENV DEBUG_SCREENSHOTS=false

USER appuser

# Expose default API port (Render supplies PORT at runtime)
EXPOSE 8000

# ── Healthcheck ───────────────────────────────────────────────
HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
    CMD sh -c 'curl -f "http://localhost:${PORT:-8000}/health" || exit 1'

# ── Run the API (1 worker required while active_runs & auth sessions are in-memory) ──
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --timeout-graceful-shutdown 15"]
