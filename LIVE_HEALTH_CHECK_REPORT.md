# Non-Destructive Live Integration Health Check Report

**Executed Timestamp:** `2026-12-02 11:03:33 UTC`  
**Method:** `run_integration_health_checks(live=True)` loading local `.env` (strictly read-only; zero Telegram messages posted, zero scraped posts mutated, zero tokens printed).

---

## Observed Live Check Results

| Integration | Status | Auth Status | Verified Response / Detail |
|---|---|---|---|
| **Telegram Bot API** | **CONNECTED** | `valid` | `Bot @sanghviscrapper_bot verified via read-only getMe` (`2026-12-02 11:03:31 UTC`) |
| **Apify Pool (`.env`)** | **CONNECTED** | `valid` | `3/3 Apify token(s) active` via `GET https://api.apify.com/v2/users/me` (`2026-12-02 11:03:33 UTC`) |
| **Dashboard Auth (`.env` local)** | **DISCONNECTED** (`MISSING` locally) | `missing` | Missing `ACCESS_PASSWORD` & `API_AUTH_TOKEN` in local `.env` (expected; configured in Render) |
| **Render API** | **REQUIRES_APPROVAL** (`MISSING` locally) | `not_verified` | `RENDER_API_KEY` not saved locally; live public `GET https://zdcurlcollector-kgb3.onrender.com/health` returned `HTTP 200 OK` |
| **Proxy Configuration** | **VERIFIED** | N/A | Local proxy lists `proxy/proxies_live1.txt` and `proxy/working_tg_proxies.txt` present |
| **Instagram** | **NOT_TESTED** (live post-repair) | Session present locally | Local `sessionid` valid until `2027-06-22` + Apify fallback wired; Render cloud cookies optional |
| **Facebook** | **NOT_TESTED** (live post-repair) | Apify primary active | Apify primary (`3/3` tokens verified) + Playwright fallback |
| **YouTube** | **NOT_TESTED** (live post-repair) | Public `yt-dlp` | Requires no auth |
| **Pinterest** | **NOT_TESTED** (live post-repair) | Local session + RSS | RSS pre-flight + tightened Playwright + optional `PINTEREST_SESS` |
| **LinkedIn** | **NOT_TESTED** (live post-repair) | Local `li_at` + Apify | Local `li_at` valid until `2027-06-22`; cloud requires `LINKEDIN_LI_AT` / `LINKEDIN_SESSION_B64` / `APIFY_LINKEDIN_TOKEN` in Render |

## Docker Container Health Verification
- Tested built Docker image on `PORT=10000` with `COOKIE_SECURE=true`, dummy `APIFY_TOKEN` + `APIFY_TOKEN_2`:
  - `whoami`: `appuser`
  - `pip check`: `No broken requirements found.`
  - `GET /api/integrations/health` (unauthenticated -> `401`; authenticated -> `200`, `apify.total_tokens == 2`, zero secret leakage)
  - Chromium launch: `131.0.6778.33`
  - `docker stop -t 10`: exit code `0`
