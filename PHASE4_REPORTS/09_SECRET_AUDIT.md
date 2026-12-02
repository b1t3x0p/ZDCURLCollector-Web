# Phase 4.10 — Safe Static Secret Audit Report

> **Strict Rule 5 & 12 Compliance**: Zero matched secret values are printed or included in this report.

---

## 1. Source Code, Scripts & Templates Scan

Scanned: `app/**/*.py`, `static/*.html`, `tests/**/*.py`, root `*.py`, `*.sh`, `*.bat`, `Dockerfile`, `*.spec`, `*.iss`, `.env.example`, `sessions/*.py`, `scratch/*.py`, `scratch/*.sh`.

| File Path | Line | Category | Severity | Classification | Notes |
|---|---|---|---|---|---|
| `app/**/*.py` | — | Hardcoded tokens / passwords / keys | — | **0 findings** | Clean (`facebook.py` uses `os.getenv("APIFY_TOKEN")` + Bearer header; `bot.py` uses `os.getenv("TELEGRAM_BOT_TOKEN")`) |
| `static/*.html` | — | Hardcoded tokens | — | **0 findings** | Uses `sessionStorage` only |
| `sessions/find_fast_tg_proxy.py` | — | Hardcoded tokens | — | **0 findings** | Loads `TELEGRAM_BOT_TOKEN` via `os.getenv` |
| `scratch/test_apify.py` | 16 | `token=` in URL pattern | Low (Pattern Match) | Variable interpolation (`?token={token}` from `os.getenv("APIFY_TOKEN")`) | Not a hardcoded secret; passes token in query param in scratch script |
| `scratch/test_apify_fb.py` | 15 | `token=` in URL pattern | Low (Pattern Match) | Variable interpolation (`?token={token}` from `os.getenv("APIFY_TOKEN")`) | Not a hardcoded secret; passes token in query param in scratch script |

---

## 2. Historical Runtime Logs & Runtime Credential Files (Preserved per Stop Conditions)

> Per Phase 4 Stop Conditions ("Do not delete logs or historical data", "Do not rotate credentials"), existing logs and session files were **not** deleted or modified.

| File / Path | Findings | Severity | Status / Action Needed |
|---|---|---|---|
| `telegram_bot.log` | `134` historical Telegram bot token URL hits + `1` Apify token hit (from pre-Phase 3 `httpx` INFO logging, dated Jun 30) | **CRITICAL (Historical Exposure)** | Operator must **rotate** `TELEGRAM_BOT_TOKEN` & `APIFY_TOKEN` and archive/purge pre-Phase 3 log files. |
| `fastapi.log` | `20` historical Telegram bot token URL hits + `4` Apify token hits (from pre-Phase 3 runs, dated Jun 30) | **CRITICAL (Historical Exposure)** | Same as above. (Phase 3 silenced `httpx`/`httpcore` loggers to `WARNING` for new runs.) |
| `logs/2026-06-25/25junemanual1.log` | `12` historical Telegram bot token URL hits (pre-Phase 3) | **CRITICAL (Historical Exposure)** | Same as above. |
| `logs/2026-06-24/24junefile1.log`, `24junefile2.log` | `0` token hits | — | Clean. |
| `.env`, `.123env`, `sessions/*.json`, `sessions/profiles/` | Expected local secret/cookie stores | Info | Excluded from `.gitignore` and `.dockerignore`; ensure `.env` and `sessions/` retain restricted local permissions (`0600`/`0700`). |
| Git History | Not applicable | Info | No `.git` repository present in workspace. |
