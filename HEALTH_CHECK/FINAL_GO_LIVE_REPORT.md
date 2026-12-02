# Final Go-Live Report — ZDCURLCollector Phase 2 Health Check

## Final Verdict

**NOT READY — CRITICAL PIPELINE FAILURE** *(with application core **CONDITIONALLY READY — FIX REQUIRED** once environment is repaired)*

### Why This Verdict Was Issued
1. **The runtime environment cannot execute the project out-of-the-box right now**:
   - `venv/bin/python` and `venv/bin/python3.13` are `0` bytes (`Permission denied`, exit `126`), and `venv/bin/python3` is a broken symlink.
   - Host Python (`3.14.7`) lacks `playwright`, `aiofiles`, `python-telegram-bot`, `apscheduler`, and `openpyxl`, and cannot load Python 3.13 compiled `.so` extensions (`greenlet._greenlet`) from `venv/lib/python3.13/site-packages`.
   - Playwright's Chromium binary (`~/.cache/ms-playwright`) is not installed.
   - Active Facebook sessions/profiles (`sessions/profiles/facebook/`, `sessions/facebook_session.json`) are missing.
2. **Critical Logic & Security Blockers Exist in Source Code**:
   - Cross-run deduplication is wiped before every scheduled, manual UI, and CLI run (`clear_sent_posts_cache()`).
   - Hardcoded Apify & Telegram tokens exist in source/scratch files, and `httpx` logs `TELEGRAM_BOT_TOKEN` in plaintext to disk logs.
   - Public `ngrok` exposure has zero authentication, unanchored platform regexes allow SSRF, and `static/index.html` has DOM XSS.
   - `background_upload_and_post` crashes leave UI jobs stuck in `"running"` forever, and `Dockerfile --workers 2` breaks `/api/status/{run_id}` polling.

---

## Summary of Test Coverage & Outcomes

| Phase | Scope | Executed | Passed | Failed | Blocked / Not Tested |
|---|---|---|---|---|---|
| **Phase 1** | Environment, `venv`, deps, Playwright, `.env`, dirs | Yes | 3 | 4 | 0 |
| **Phase 2** | Source syntax (`ast.parse` 35 files) & module imports | Yes | 1 (syntax) | 15 (imports blocked by `greenlet._greenlet`) | 1 (`detect_channel.py` top-level `asyncio.run`) |
| **Phase 3** | 5 Platform Scrapers (Mocked + Read-only Live YT) | Yes | 7 (mocked) | 2 (SSRF regex, FB query strip) | 5 Live (1 YT SSL proxy error, 3 Playwright env blocked, 1 FB not run) |
| **Phase 4** | Date filter, Dedup, TXT/XLSX parsing, Reports | Yes | 5 | 1 (scheduler wipes dedup) | 0 |
| **Phase 5** | Telegram config, formatting, proxy failover, AlertHandler | Yes (Mocked) | 3 | 2 (CLI inactive msg, AlertHandler recursion) | 1 Live (Rule 4: no real TG msgs) |
| **Phase 6** | FastAPI endpoints (`TestClient` with mocked scrapers/TG) | Yes (Mocked) | 6 | 1 (`upload` unhandled exception) | 1 Live (`venv` broken) |
| **Phase 7** | APScheduler startup, job registration, shutdown | Yes (Mocked) | 1 | 0 | 1 Live production daemon |
| **Phase 8** | ProxyManager & `sessions/` inventory | Yes | 2 | 1 (missing FB sessions) | 1 Live proxy/cookie check |
| **Phase 9** | Full E2E Mocked Integration | Yes (Mocked) | 1 | 0 | 0 |
| **Phase 10** | Performance, concurrency, locking, retry multiplication | Static + Timing | — | Multiple findings documented in `BUGS_FOUND.md` | — |

---

## Exact Blockers Preventing the Next Development Phase

1. **Corrupted `venv/` + Missing Playwright Chromium**: Recreate `venv` with a single Python version (`3.12`/`3.13`), reinstall `requirements.txt`, and install Playwright Chromium.
2. **Active Credential Exposure**: Rotate leaked `TELEGRAM_BOT_TOKEN` and `APIFY_TOKEN`, remove hardcoded tokens, suppress `httpx` INFO logging, and remove `COPY .env* ./` from `Dockerfile`.
3. **Broken Deduplication**: Stop calling `clear_sent_posts_cache()` on every scheduled/manual/CLI run.
4. **Missing Facebook Sessions & Broken Fallback URLs**: Restore Facebook profiles/cookies and stop stripping `?story_fbid=` / `?fbid=` query parameters in `app/scrapers/facebook.py:122`.
5. **Upload Job Crash Hang & Docker Multi-Worker Bug**: Wrap `background_upload_and_post` in `try/except/finally` and set `--workers 1` in `Dockerfile` (or externalize `active_runs`).
6. **Public API Security Gaps**: Add API auth, fix SSRF regex anchoring in `platform_detector.py`, fix DOM XSS in `static/index.html`, and restrict CORS.
