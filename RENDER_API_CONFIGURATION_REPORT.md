# Render API Configuration & Proposed Sync Plan

**Live Target:** `https://zdcurlcollector-kgb3.onrender.com`  
**Service Config File:** `render.yaml` (`Docker`, `--workers 1`, `numInstances: 1`, `healthCheckPath: /health`, Free `₹0` compute)

---

## 1. Read-Only Observation Status
- **Live HTTP Endpoint (`GET https://zdcurlcollector-kgb3.onrender.com/health`):** **VERIFIED** (`HTTP 200 OK`, `{"status":"ok","message":"Social Scraper API is running"}`).
- **Live Login Endpoint (`GET https://zdcurlcollector-kgb3.onrender.com/login`):** **VERIFIED** (`HTTP 200 OK`, `text/html`).
- **Authenticated Render REST API (`api.render.com/v1`):** **NOT_TESTED / REQUIRES_APPROVAL** — `RENDER_API_KEY` is intentionally **not** stored in `.env` or command history (the key shared in chat must be rotated rather than passed via CLI tool commands).

---

## 2. Proposed Safe Render Service Configuration (Awaiting Operator Approval)

Before triggering a remote deploy of the updated local commit:
1. **GitHub Push (`b1t3x0p/ZDCURLCollector-Web`, branch `main`):** push centralized `config.py`, `health.py`, `platform_detector.py`, `apify_client.py` (supporting `APIFY_TOKEN_2..N`), `ui_api.py`, `index.html`, tests, and reports (excluding `.env`, `sessions/`, `AllPlatFormLinks.txt`).
2. **Environment Variable Sync on Existing Service (`zdcurlcollector-kgb3`):**
   - Preserve existing `ACCESS_PASSWORD`, `API_AUTH_TOKEN`, `COOKIE_SECURE=true`, `TELEGRAM_*`.
   - Ensure `MAX_CONCURRENT_BROWSERS=1`, `MAX_CONCURRENT_JOBS=2`, `MAX_URLS_PER_JOB=25`, `ENABLE_SCHEDULER=false`, `ENABLE_TELEGRAM_POLLING=false`.
   - Set newly rotated Apify tokens across `APIFY_TOKEN`, `APIFY_TOKEN_2`, `APIFY_TOKEN_3`, `APIFY_TOKEN_4`, `APIFY_TOKEN_BACKUP`, `APIFY_LINKEDIN_TOKEN`.
   - Add `LINKEDIN_LI_AT` (or `LINKEDIN_SESSION_B64`) so LinkedIn passes `/authwall` on Render Free (where `sessions/` is empty).
   - Set **Health Check Path** to `/health` under **Settings -> Health & Alerts**.
3. **Post-Deploy Verification Plan:** Test `/health`, `/login`, authenticated `/api/integrations/health?live=true`, and run one smoke test confirming all 5 platforms on the Render domain.
