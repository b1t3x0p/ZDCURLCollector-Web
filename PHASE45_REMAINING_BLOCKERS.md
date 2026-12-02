# Phase 4.5 Remaining Blockers & Operator Prerequisites

All code, test-config, lockfile, job-cancellation, and Docker/non-root hardening issues identified in Phase 4 have been **remediated and verified**. The following external / operator-owned items remain before full live production sign-off:

1. **Historical Credential Rotation & Log Purge (Operator Action Required)**
   - **Affected Files**: `telegram_bot.log` (134 bot token hits, 1 Apify hit), `fastapi.log` (20 bot token hits, 4 Apify hits), `logs/2026-06-25/25junemanual1.log` (12 bot token hits).
   - **Action Needed**: Rotate `TELEGRAM_BOT_TOKEN` and `APIFY_TOKEN` in `.env`, then authorize archiving/deleting those pre-Phase 3 log files.

2. **Set `API_AUTH_TOKEN` Before Public Exposure**
   - `.env` currently leaves `API_AUTH_TOKEN` unset (external/`X-Forwarded-For` requests are blocked with `401` by design). Set a strong random `API_AUTH_TOKEN` in `.env` before running `ngrok` or exposing behind a reverse proxy.

3. **Live External Integration Verification (Blocked by Sandbox & Stop Conditions)**
   - **YouTube**: Live `yt-dlp` check was blocked by the host sandbox SSL proxy (`[SSL: CERTIFICATE_VERIFY_FAILED]`); verify on the target production network.
   - **Instagram / LinkedIn / Facebook / Pinterest**: Live scraping using `sessions/profiles/` was not executed per Phase 4/4.5 rules (private session protection). Run `./check_sessions.sh` and perform an operator-approved live smoke test (`./login_helper.sh facebook` if local Facebook Playwright fallback is needed, since `sessions/profiles/facebook/` is empty while backups sit in `sessions/profiles/FBBBACKUPP PRIOFILESS/`).
   - **Telegram Delivery**: Real channel/admin delivery was not executed to avoid spamming live Telegram chats; verify with an operator-approved `run_telegram_bot.py --once` test after token rotation.
