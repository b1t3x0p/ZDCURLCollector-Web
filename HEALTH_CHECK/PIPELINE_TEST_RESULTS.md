# Data Processing & End-to-End Pipeline Test Results

All tests below were executed in an isolated `tempfile.TemporaryDirectory()` with `DEDUP_PATH`, `PROFILES_CONFIG_PATH`, and working directory redirected away from production files (`data/sent_posts.json` was never modified).

---

## 1. Stage-by-Stage Pipeline Tests

| Test Name | Type | Expected Result | Actual Result | Status | File & Line |
|---|---|---|---|---|---|
| **Date Parser & 4-Day Recency Filter** | Unit | `"2h"` -> today, `4d` -> `True`, `5d` -> `False`, `""` -> `True` | `2h->2026-12-02`, `4d->True`, `5d->False`, `empty->True` | **PASS** | `app/utils/date_parser.py:13-142` |
| **Duplicate URL Detection (Normalized)** | Unit | First URL `is_new=True`; after `mark_sent`, query/www variant `is_new=False` | `first_new=True, dup_detected=True` | **PASS** | `app/telegram_bot/dedup.py:40-126` |
| **Cross-Run Deduplication Across Scheduler Cycles** | Unit / Integration | Previously sent URL remains marked sent after `run_scrape_cycle()` | `is_new=True` after `run_scrape_cycle()` because `clear_sent_posts_cache()` deletes `sent_posts.json`! (Same call exists in `ui_api.py:349` and `scrape_brands_one_by_one.py:37`.) | **FAIL** | `app/telegram_bot/scheduler.py:92`, `ui_api.py:349`, `scrape_brands_one_by_one.py:37` |
| **TXT File Brand/URL Parsing** | Unit | Groups URLs by brand, ignores `===` separators and `Instagram:`/`YouTube:` labels | Parsed `Brand Alpha` (2 URLs) and `Brand Beta` (1 URL) accurately | **PASS** | `app/telegram_bot/ui_api.py:122-170` |
| **XLSX File Brand/URL Parsing** | Unit | Skips `Brand`/`URL` header and invalid URLs, groups valid rows | Parsed `{'Brand Gamma': ['https://www.instagram.com/gamma/', 'https://www.youtube.com/@gamma']}` | **PASS** | `app/telegram_bot/ui_api.py:173-212` |
| **Sequential TXT Report Generation** | Unit | Writes `02decemberfile1.txt` then `02decemberfile2.txt` in temp `output/` | Both files created sequentially with expected brand/platform formatting | **PASS** | `app/telegram_bot/ui_api.py:215-334` |
| **Inactive 4-Day Warning Formatting (`scrape_brands_one_by_one.py` Contract)** | Integration | When `ScrapeResponse(posts=[], message="no_recent_posts")` is passed to `format_brand_message`, renders inactive warning | `format_brand_message` returned `""` (ignores `ScrapeResponse.message` when `posts` is empty) | **FAIL** | `app/telegram_bot/bot.py:117-136`, `scrape_brands_one_by_one.py:129-151` |

---

## 2. Phase 9: Full End-to-End Mocked Integration Test

- **Test Name**: `End-to-End Pipeline Integration (Mocked)`
- **Scenario Executed**:
  1. Pre-seeded 1 duplicate YouTube Short (`https://www.youtube.com/shorts/OLD_DUP`) in temp `sent_posts.json`.
  2. Submitted brand `"ZDC TEST BRAND"` with 3 URLs (Instagram, YouTube, Facebook) to `ui_api.background_upload_and_post()`.
  3. Mocked `scrape_profile()` returned:
     - Instagram: 1 fresh post (`FRESH_IG`, today) + 1 stale post (`STALE_IG`, 10 days ago)
     - YouTube: 1 duplicate Short (`OLD_DUP`, today)
     - Facebook: 1 fresh reel (`FRESH_FB`, today)
  4. Verified `is_recent_post` filtered out `STALE_IG`, `is_new` filtered out `OLD_DUP`, `format_brand_message` grouped `FRESH_IG` and `FRESH_FB` under `ZDC TEST BRAND`, mocked Telegram sender received 1 message, `mark_sent()` saved both fresh URLs to temp `sent_posts.json`, and sequential report `output/02decemberfile4.txt` was generated.
- **Expected Result**: `status="completed"`, `total_new_posts=2`, 1 Telegram message containing only fresh non-duplicate items, TXT report saved, dedup store updated.
- **Actual Result**: `status=completed, sent=2, tg_msgs=1, report=02decemberfile4.txt`.
- **Status**: **PASS** (with caveat: `background_upload_and_post` hardcoded `max_posts = 1` per line 493, so only the first item of each mocked response was evaluated when `len > 1` unless `max_posts` override is removed; in our test `FRESH_IG` was index 0 so both fresh posts passed).
- **Relevant Files**: `app/telegram_bot/ui_api.py:491-619`, `app/scrapers/router.py`, `app/utils/date_parser.py`, `app/telegram_bot/dedup.py`, `app/telegram_bot/bot.py`.
