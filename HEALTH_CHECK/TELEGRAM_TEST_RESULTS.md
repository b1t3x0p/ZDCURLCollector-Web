# Telegram & Scheduler Test Results — ZDCURLCollector

> **Strict Rule 4 Compliance**: All Telegram tests used mocked `Bot` / `HTTPXRequest` / `send_admin_message` senders. Zero real messages were sent to the production channel or admin user.

---

## 1. Telegram Pipeline Tests (Mocked)

| Test Name | Type | Expected Result | Actual Result | Status | File & Line |
|---|---|---|---|---|---|
| **Telegram Env Config Availability** | Config Check | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHANNEL_ID`, `TELEGRAM_ADMIN_USER_ID` set | All 3 env vars present in `.env` (`all_set=True`) | **PASS** | `.env`, `app/telegram_bot/bot.py:51-68` |
| **Message Formatting & Chunk Splitting** | Unit | Grouped brand header, post URL, failed platform line, and `<=4000` char chunks | `msg_lines=6, chunks=2` (all chunks `<=4000` chars) | **PASS** | `app/telegram_bot/bot.py:89-138,414-426` |
| **Inactive 4-Day Warning Formatting (CLI Contract)** | Integration | Render warning line when `ScrapeResponse.message='no_recent_posts'` | Returned `""` (skips platform and message if `posts` is empty) | **FAIL** | `app/telegram_bot/bot.py:117-136`, `scrape_brands_one_by_one.py:129-151` |
| **Direct-to-Proxy Failover & Alert Re-entrancy** | Mocked | Try direct once, then succeed on first proxy (`[None, proxy]`) | Succeeded via `socks5://84.47.150.125:1080`, **BUT** `attempts` was `[None, proxy, None, proxy]` because `logger.warning` at `bot.py:166` triggered `TelegramAlertHandler` -> `send_admin_message` -> second `_send_message_with_fallback` call! | **FAIL (Re-entrancy Bug)** | `app/telegram_bot/bot.py:141-208,473-495` |
| **`TelegramAlertHandler` Level & Keyword Filtering** | Mocked | Ignores generic `WARNING`; forwards keyword `WARNING` and `ERROR` | Captured exactly 2 alerts (ignored non-keyword warning) | **PASS** | `app/telegram_bot/bot.py:429-495` |
| **Live Telegram Bot Send / Polling** | Live | Verify real API connectivity | Not executed per Strict Rule 4 (no real Telegram messages) | **NOT TESTED** | `run_telegram_bot.py:90-96` |

---

## 2. Scheduler & Automation Tests (Mocked)

| Test Name | Type | Expected Result | Actual Result | Status | File & Line |
|---|---|---|---|---|---|
| **`AsyncIOScheduler` Startup, Job Registration & Shutdown** | Mocked | Registers `scrape_cycle` with `max_instances=1` and shuts down cleanly (`wait=False`) | `registered_and_shutdown_ok=True` | **PASS** | `run_telegram_bot.py:98-151` |
| **`run_scrape_cycle()` Cross-Run Dedup Behavior** | Mocked | Repeated cycle retains prior `sent_posts.json` history | Prior sent URL wiped by `clear_sent_posts_cache()` on cycle entry | **FAIL** | `app/telegram_bot/scheduler.py:92` |
| **Bot Polling Proxy Support** | Static Audit | `ApplicationBuilder` uses proxy failover if direct Telegram is blocked | `run_telegram_bot.py:90` uses direct connection only (no proxy fallback) | **FAIL (Design Gap)** | `run_telegram_bot.py:90` |
| **Production Scheduler Execution** | Live | Multi-interval production daemon | Not started per Phase 7 / Strict Rule 4 | **NOT TESTED** | `run_telegram_bot.py` |
