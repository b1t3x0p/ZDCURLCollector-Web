# Phase 4.4 — Deduplication & Data Integrity Report

- **Module**: `app/telegram_bot/dedup.py` (`data/sent_posts.json` untouched; tested in isolated `tempfile.TemporaryDirectory()`).

---

## Verification Results

| # | Check | Expected | Observed | Status |
|---|---|---|---|---|
| 1 | Record new post | `is_new()` returns `True`, `mark_sent()` persists URL | `is_new=True` -> recorded | **PASS** |
| 2 | Reject duplicate (normalized) | `https://instagram.com/p/A1?utm_source=x` matches `https://www.instagram.com/p/A1/` | `is_new=False` | **PASS** |
| 3 | Cross-process persistence | Separate `./venv/bin/python` subprocess sees prior URL and records new URL | Subprocess saw `A1` as duplicate and persisted `B2` | **PASS** |
| 4 | Atomic file writes | Temp files `.sent_posts_*.tmp` cleaned up, valid JSON | `0` leftover `.tmp` files, JSON parsed cleanly | **PASS** |
| 5 | Concurrent thread safety | 6 threads × 15 writes (`90` + `2` = `92` entries) without loss or corruption | `count=92`, `0` thread exceptions | **PASS** |
| 6 | `prune_old(days=30)` | Removes `35d` old entry; keeps fresh and empty-`sent_at` entries | `removed=1`; `OLD` -> `is_new=True`, `NEW`/`NOTS` -> `is_new=False` | **PASS** |
| 7 | Normal runs preserve cache | `scheduler.run_scrape_cycle()` & `ui_api.background_scrape_and_post()` keep `sent_posts.json` | Verified in `tests/test_regression_suite.py::test_persistent_dedup_across_scheduler_and_ui` | **PASS** |
| 8 | Explicit cache clear | `clear_sent_posts_cache()` removes file only when explicitly invoked | Returned `True` and unlinked temp file | **PASS** |
| — | Production `data/sent_posts.json` integrity | Unmodified during all Phase 4 tests | SHA256 `fc5467c618328695a65f48bac50a4fc3a5bc8f8a4f4107441d162bf6651f3a8b` unchanged | **PASS** |
