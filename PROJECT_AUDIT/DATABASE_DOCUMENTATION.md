# Database & Storage Documentation — ZDCURLCollector

ZDCURLCollector does **not** use a SQL or NoSQL database engine (no SQLite, PostgreSQL, MongoDB, or Redis). All persistence relies on local JSON, plain-text, and Chromium profile files on disk.

---

## 1. Deduplication Store (`data/sent_posts.json`)

Managed by `app/telegram_bot/dedup.py`.

### Schema
```json
{
  "history": [
    {
      "url": "https://www.youtube.com/shorts/a4NBYM_yl5U",
      "sent_at": "2026-06-30T04:21:55.542989+00:00"
    }
  ]
}
```
- **Backward Compatibility in `_load()`**: Also parses legacy list format `["url1", ...]` and legacy dict format `{"url1": <unix_timestamp>}`.
- **Retention Cap**: `mark_sent()` slices `data["history"]` to the last `500` entries (`[-500:]`).
- **URL Normalization (`normalize_url`)**: Lowercases scheme and netloc, strips `www.` and trailing `/`, strips query parameters for all platforms **except** `facebook.com` (preserves `?fbid=` / `?set=`).

### Lifecycle & Behavioral Anomaly
- `clear_sent_posts_cache()` unlinks `data/sent_posts.json` before every run in:
  - `app/telegram_bot/scheduler.py:92` (`run_scrape_cycle`)
  - `app/telegram_bot/ui_api.py:349` (`background_scrape_and_post`)
  - `scrape_brands_one_by_one.py:37` (`run_one_by_one`)
- `background_upload_and_post()` and `/api/extension/submit` do **not** call `clear_sent_posts_cache()`, so `data/sent_posts.json` currently persists entries from file uploads (observed: 19 entries from `2026-06-30`).
- **Concurrency**: No file lock (`fcntl` or `asyncio.Lock`). Concurrent writes from FastAPI background tasks and `run_telegram_bot.py` can race and overwrite updates.

---

## 2. Scheduled Profiles Config (`config/profiles.json`)

Read by `app/telegram_bot/scheduler.py:load_profiles()`.

### Schema
```json
{
  "profiles": [
    {
      "url": "https://www.youtube.com/@TRENDSOFINDIAPVTLTD",
      "max_posts": 1,
      "label": "Trends of India YT"
    }
  ]
}
```

---

## 3. CLI Batch Input (`links.txt`)

Read by `scrape_brands_one_by_one.py` and parsed by `app/telegram_bot/ui_api.py:parse_txt_file()`.
- Lines starting with `http://` or `https://` are added to the current brand.
- Separator lines (`===`, `---`, `___`, `***`) and known platform labels (`instagram`, `youtube`, `facebook`, `linkedin`, `pinterest`, etc.) are skipped.
- Other non-empty lines set `current_brand` (stripping leading `#` and trailing `:`).
- Currently contains 5 brands (`MAHAVIR NX`, `TRENDS OF INDIA`, `OCEAN KIDSWEAR`, `NAMAH ETHNIC`, `SANGHVI INFOTECH`) and 24 URLs.

---

## 4. Session & Persistent Browser Storage (`sessions/`)

Managed by `app/utils/session_manager.py`, `app/tools/login_helper.py`, and `app/tools/import_cookies.py`.

1. **Flat JSON Cookie Sessions (`sessions/<platform>_session.json`)**:
   - Current schema: `{"user_agent": "<str|null>", "cookies": [PlaywrightCookieDict...]}`.
   - Legacy schema (supported by `load_session()`): flat `list[dict]`.
   - Observed on disk:
     - `sessions/instagram_session.json` (`dict`, 10 cookies, `user_agent` set)
     - `sessions/linkedin_session.json` (`dict`, 23 cookies, `user_agent` set)
     - `sessions/pinterest_session.json` (`list`, 7 cookies, no `user_agent`)
     - `sessions/facebook_session.json` is **missing** (a copy sits inside `sessions/profiles/FBBBACKUPP PRIOFILESS/facebook_session.json`).
2. **Persistent Chromium User Data Directories (`sessions/profiles/<platform>/<profile_name>/`)**:
   - Contain full Chromium SQLite databases (`Cookies`, `Local State`, `first_party_sets.db`, caches).
   - Observed on disk:
     - `instagram`: `acc_2`, `acc_3`, `acc_4`, `acc_5`, `default`, `godfather_bittu`
     - `linkedin`: `default`
     - `pinterest`: `default`
     - `facebook`: **empty** (profiles `acc_1..acc_7`, `default` moved to `sessions/profiles/FBBBACKUPP PRIOFILESS/`).
   - **Precedence**: `playwright_base.py:275` checks `has_persistent_profiles(platform)` first; if any subdirectory exists under `sessions/profiles/<platform>/`, it launches `launch_persistent_context` and **ignores** `<platform>_session.json`.

---

## 5. Proxy Lists (`proxy/`)

- `proxy/proxies_live1.txt`: 302 `IP:Port` lines parsed by `ProxyManager.load_proxies()`.
- `proxy/working_tg_proxies.txt`: 7 full proxy URLs (`http://...`, `socks5://...`) read by `bot.py:_send_message_with_fallback()`.

---

## 6. Output Reports & Logs (`output/`, `logs/`, root `.log`)

- **`output/<DDmonth><file|manual><seq>.txt`**: Sequential plain-text summaries (e.g., `29junefile1.txt`, `25junemanual1.txt`). Served publicly at `/output/<filename>`.
- **`logs/YYYY-MM-DD/<DDmonth><file|manual><seq>.log`**: Attached per run by `setup_run_logging()` (used by `background_scrape_and_post` and `scrape_brands_one_by_one.py`, omitted by `background_upload_and_post`).
- **`fastapi.log` (110 KB) & `telegram_bot.log` (26 KB)**: stdout/stderr redirects created by `run_project.sh`.
- **In-Memory Job State (`ui_api.py:active_runs`)**: Ephemeral dict storing up to 50–60 run status payloads; lost on restart and unshared across processes.
