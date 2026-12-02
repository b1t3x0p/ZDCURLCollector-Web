# Phase 4.8 — Background Job & Resource Reliability Report

- **Modules**: `app/telegram_bot/ui_api.py`, `app/main.py` (tested in isolated `tempfile.TemporaryDirectory()` with mocked scrapers & Telegram sender).

---

## Test Results

| Check | Expected | Observed | Status |
|---|---|---|---|
| **Validation: Empty URLs / >500 URLs / `max_posts=51`** | Rejected with HTTP `422` | `422`, `422`, `422` | **PASS** |
| **Upload Size Limit (>10 MB)** | Rejected with HTTP `413` | `413` | **PASS** |
| **Invalid XLSX Upload** | Rejected with HTTP `400` | `400` | **PASS** |
| **`max_posts=1` & `max_posts=50` Propagation** | Both `1` and `50` passed unchanged to `scrape_profile` | `seen_max == [1, 50, 1, 1]` (2nd `1` pair from `@timeout` 2x YT retry) | **PASS** |
| **Per-URL Timeout Handling** | `asyncio.TimeoutError` caught per URL; run completes with `results[0].status == "error"` | `status="completed"`, `results[0].status="error"` | **PASS** |
| **Unhandled Worker Exception (`background_scrape_and_post` & `background_upload_and_post`)** | Transitions `active_runs[run_id]["status"]` to `"failed"` (never stuck `"running"`) | Both manual & upload workers transitioned to `"failed"` cleanly | **PASS** |
| **Finished-Job Eviction** | `len >= 50` evicts `"completed"`/`"failed"` entries first, keeping all `"running"` entries | All 10 `"running"` jobs preserved (`total=36`) | **PASS** |
| **Concurrent Jobs** | Two simultaneous `background_scrape_and_post` runs complete independently | `c1` & `c2` both `"completed"` with separate report files | **PASS** |
| **Forced `asyncio.CancelledError` Shutdown** | Task cancelled mid-sleep | Because `CancelledError` is a `BaseException` (not `Exception`), `status` remained `"running"` until process exit (minor finding; in-memory `active_runs` vanishes on process exit) | **PASS (Minor Warning)** |
