# Security Audit — ZDCURLCollector

> **Review Scope**: Defensive static source code and configuration audit. No credentials or tokens are reproduced below; all findings cite exact file paths and line numbers.

## Severity Summary

| Severity | Count | Key Themes |
|---|---|---|
| **Critical** | 4 | Hardcoded credentials in source, plaintext Telegram token logging, unauthenticated public endpoints (exposed via ngrok), SSRF via unanchored URL regex |
| **High** | 4 | Secrets baked into Docker image, stored/DOM XSS in Web UI, wildcard CORS + `allow_credentials=True`, unauthenticated exposure of `/output` & session/cookie storage hygiene |
| **Medium** | 4 | Unbounded file upload / DoS on scrape queue, Apify token in query URL, JS template string interpolation in Pinterest scraper, path/env misconfigurations |
| **Low** | 2 | Cookie prefix disclosure in CLI tools, `allow_methods=["*"]` / error detail leakage |

---

## Detailed Findings

### [CRITICAL-1] Hardcoded Credentials in Source Code
- **Evidence**:
  - `app/scrapers/facebook.py:183`: Hardcodes a fallback Apify API token literal (`apify_token = os.getenv("APIFY_TOKEN", "").strip() or "<REDACTED>"`).
  - `scratch/test_apify_fb.py:6` and `scratch/test_apify.py:7`: Hardcode the same Apify API token literal.
  - `sessions/find_fast_tg_proxy.py:7`: Hardcodes `BOT_TOKEN = "<REDACTED>"` for Telegram Bot API testing.
- **Impact**: Anyone with read access to the repository or packaged PyInstaller build (`app/` is bundled in `ZDCURLCollector.spec:12`) can extract active Apify and Telegram Bot credentials.
- **Remediation**: Remove all hardcoded token strings immediately, require environment variables (`APIFY_TOKEN`, `TELEGRAM_BOT_TOKEN`), and rotate both exposed tokens.

### [CRITICAL-2] Plaintext Telegram Bot Token Logged to Disk
- **Evidence**:
  - `logs/2026-06-25/25junemanual1.log:40` and `telegram_bot.log`: `httpx` logs every request at `INFO` level, recording the full URL `https://api.telegram.org/bot<REDACTED>/getMe` and `/getUpdates` in plaintext!
  - `app/main.py:24` and `run_telegram_bot.py:23` configure root logger at `INFO` without suppressing `httpx` or `httpcore` logger verbosity.
- **Impact**: Every log file (`telegram_bot.log`, `fastapi.log`, `logs/YYYY-MM-DD/*.log`) leaks the live `TELEGRAM_BOT_TOKEN`.
- **Remediation**: Set `logging.getLogger("httpx").setLevel(logging.WARNING)` (and `httpcore` to `WARNING`) at startup, and purge/rotate existing log files and the bot token.

### [CRITICAL-3] Zero Authentication on Publicly Exposed API & Output Files
- **Evidence**:
  - `app/main.py`: No authentication middleware, API key check, or session auth on `/`, `/recent-posts`, `/api/scrape-and-post`, `/api/upload-and-post`, `/api/status/{run_id}`, `/api/extension/submit`, or `/output/*`.
  - `run_project.sh:119`: Exposes port `8000` directly to the public internet via `ngrok http 8000`.
- **Impact**: Any external actor discovering the ngrok URL can trigger unlimited scraping jobs (consuming Apify credits and risking bans on the operator's authenticated Instagram/LinkedIn/Facebook accounts), inject fake links into `data/sent_posts.json` via `/api/extension/submit`, spam the configured Telegram channel, and download generated `/output/*.txt` reports.
- **Remediation**: Add authentication (Bearer token / HTTP Basic / reverse-proxy auth or ngrok OAuth/IP restriction) before exposing the service outside localhost.

### [CRITICAL-4] Server-Side Request Forgery (SSRF) via Unanchored URL Regexes
- **Evidence**:
  - `app/utils/platform_detector.py:9-49`: `PLATFORM_PATTERNS` uses `re.search()` without anchoring the scheme+hostname (`^https?://`). For example, `r"(?:https?://)?(?:www\.)?instagram\.com/"` matches `http://127.0.0.1:8080/?instagram.com/` or `http://169.254.169.254/latest/meta-data/#instagram.com/`.
  - `app/main.py:156` (`/recent-posts`), `app/telegram_bot/ui_api.py:68` (`/api/scrape-and-post`, `/api/upload-and-post`) pass the user-supplied URL directly to Playwright (`page.goto(url)`), `yt-dlp`, or Apify.
- **Impact**: An attacker can force the server's headless Chromium browser (or `yt-dlp`) to access internal services, `localhost` ports, or cloud metadata endpoints (note `playwright_base.py` only blocks App Store schemes, not private IP ranges or `file://` / `http://127.0.0.1`).
- **Remediation**: Parse URLs with `urllib.parse.urlparse`, enforce `scheme in ("http", "https")`, strictly match `parsed.hostname` against an exact allowlist of platform domains, and block private/loopback/link-local IP resolution.

### [HIGH-1] Secrets Baked Into Docker Image
- **Evidence**: `Dockerfile:52` runs `COPY .env* ./`.
- **Impact**: Copies `.env` (containing `TELEGRAM_BOT_TOKEN`, `APIFY_TOKEN`, etc.) and `.123env` directly into image layers. Anyone who pulls or inspects the image has full credentials.
- **Remediation**: Remove `COPY .env* ./` from `Dockerfile`, add `.env*` and `sessions/` to `.dockerignore`, and inject secrets only at runtime via `--env-file` or orchestrator secrets.

### [HIGH-2] Stored / DOM XSS in Web UI (`static/index.html`)
- **Evidence**:
  - `static/index.html:1093-1102` (`renderResults`): Interpolates `r.platform` and `p.post_url` directly into `card.innerHTML` (`<a href="${p.post_url}">`).
  - `static/index.html:1115` (`renderBrandResults`): Interpolates `brand` from uploaded TXT/XLSX files directly into `section.innerHTML`.
  - `static/index.html:1129-1142` (`displayReport`): Interpolates `filename` into `innerHTML` and an inline `onclick` attribute.
- **Impact**: Crafted brand names in uploaded `.txt`/`.xlsx` files or malicious `post_url` values (`javascript:...` or HTML tags) execute arbitrary JavaScript in the operator's browser.
- **Remediation**: Construct DOM nodes with `document.createElement` and `.textContent`, and validate `post_url` schemes (`https://` or `http://`) before assigning `href`.

### [HIGH-3] Insecure CORS Configuration (`allow_origins=["*"]` + `allow_credentials=True`)
- **Evidence**: `app/main.py:83-89` (and `main.py:41-47`).
- **Impact**: Allows arbitrary third-party websites in a user's browser to invoke scraping/Telegram endpoints (`POST /api/scrape-and-post`, `POST /recent-posts`) if the user has the app open locally (`localhost:8000`) or via ngrok. Note also that `allow_origins=["*"]` with `allow_credentials=True` violates the CORS spec if cookies/auth headers are later introduced.
- **Remediation**: Restrict `allow_origins` to explicit trusted origins and set `allow_credentials=False` unless origin-specific credentials are required.

### [HIGH-4] Plaintext Session & Cookie Storage (`sessions/`)
- **Evidence**: `sessions/*.json` and `sessions/profiles/*` contain live authenticated browser cookies (`sessionid`, `li_at`, etc.) with default filesystem permissions (`0644`/`0755`). `Dockerfile:55` and `run_project.sh` do not restrict permissions, and `sessions/` sits alongside debug scripts.
- **Impact**: Any local process or backup exposure grants full takeover of the linked Instagram/LinkedIn/Facebook accounts.

### [MEDIUM-1] Unbounded Memory / Request DoS Vectors
- **Evidence**:
  - `app/telegram_bot/ui_api.py:636`: `file_bytes = await file.read()` reads uploaded `.txt`/`.xlsx` files completely into RAM with no size limit. `openpyxl.load_workbook` on untrusted `.xlsx` is susceptible to XML/ZIP bomb resource exhaustion.
  - `app/telegram_bot/ui_api.py:57-60`: `ManualScrapeRequest.urls` has no max length and `max_posts` has no `ge`/`le` bounds (unlike `ScrapeRequest` in `schemas.py`).
- **Remediation**: Enforce max upload size (e.g., 5 MB), cap `urls` list length, and validate `max_posts` bounds in `ManualScrapeRequest`.

### [MEDIUM-2] Apify Token Passed in Query String
- **Evidence**: `app/scrapers/facebook.py:187` constructs `...?token={apify_token}`.
- **Impact**: Query parameters are commonly logged in HTTP client errors, proxies, and tracebacks (e.g., `httpx` errors or Apify exceptions).
- **Remediation**: Pass `Authorization: Bearer <token>` header instead of a URL query parameter.

### [MEDIUM-3] Unescaped JS String Template Injection in Pinterest Scraper
- **Evidence**: `app/scrapers/pinterest.py:117-120` injects `board_username` directly inside a double-quoted JS string literal passed to `page.evaluate(...)`.
- **Impact**: Unusual characters (`"`, `\`, newline) in a URL path segment break JS evaluation or inject JS inside the browser context.
- **Remediation**: Pass `board_username` as an argument to `page.evaluate("(username) => { ... }", board_username)`.

### [MEDIUM-4] Error Detail & Traceback Disclosure
- **Evidence**: `app/main.py:184-200` returns raw `str(exc)` in JSON `500` responses (`global_exception_handler` and `recent_posts`), and `ui_api.py:106` stores raw `str(e)` in `active_runs[run_id]["error"]`, which can expose internal file paths, proxy URLs, or third-party error payloads to callers.

### [LOW-1] Partial Secret Printing in Audit Tools
- **Evidence**: `app/tools/check_sessions.py:77` and `audit_profiles.py:49` print the first 10–15 characters of sensitive auth cookies (`sessionid`, `c_user`, `xs`, `li_at`, `_pinterest_sess`) to stdout.

### [LOW-2] Dependency Risk Check
- Note: `venv` Python binary is broken/0-byte in the current workspace, so `pip-audit` was not run. Based on `venv/lib/python3.13/site-packages/*.dist-info`, packages are recent (`fastapi==0.115.5`, `starlette==0.41.3`, `pydantic==2.10.3`, `playwright==1.49.0`, `httpx==0.27.2`, `python-telegram-bot==22.8`, `yt-dlp==2026.6.9`). However, `requirements.txt` pins only 7 packages while leaving `yt-dlp`, `python-telegram-bot`, `APScheduler`, `openpyxl`, and `python-multipart` unpinned (`>=`), risking breaking or unreviewed transitive upgrades.
