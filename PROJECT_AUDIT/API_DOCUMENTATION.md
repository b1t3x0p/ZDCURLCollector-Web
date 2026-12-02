# API Documentation — ZDCURLCollector

All HTTP routes are served by `app/main.py` (with `/api/*` mounted from `app/telegram_bot/ui_api.py`).
Base URL (local): `http://localhost:8000` (exposed publicly on `ngrok` when launched via `run_project.sh`).
**Authentication**: None (all endpoints are open and unauthenticated).

---

## 1. Web UI & Static Endpoints (`app/main.py`)

### `GET /`
- **Description**: Serves the single-page Web Dashboard.
- **Response**: `text/html` (`static/index.html`).

### `GET /static/{path}`
- **Description**: Serves static frontend assets mounted from `./static`.

### `GET /output/{filename}`
- **Description**: Serves generated plain-text scrape reports mounted from `./output`.
- **Used by**: Frontend `displayReport()` (`Download` link and `fetch()` preview).

### `GET /health`
- **Description**: Health check endpoint (also used by `Dockerfile` `HEALTHCHECK`).
- **Response (`200 OK`)**:
```json
{
  "status": "ok",
  "message": "Social Scraper API is running",
  "supported_platforms": ["instagram", "youtube", "facebook", "linkedin", "pinterest"]
}
```

---

## 2. Direct Scraping Endpoint (`app/main.py`)

### `POST /recent-posts`
- **Description**: Synchronously-awaited single-profile scrape (does not filter by 4-day recency, does not deduplicate, does not post to Telegram).
- **Request Body (`ScrapeRequest`)**:
```json
{
  "url": "https://www.instagram.com/abhivadan.store/",
  "max_posts": 20
}
```
  - `url`: `HttpUrl` (required)
  - `max_posts`: `int`, `1 <= max_posts <= 50` (default `20`)
- **Success Response (`200 OK`, `ScrapeResponse`)**:
```json
{
  "platform": "instagram",
  "profile_url": "https://www.instagram.com/abhivadan.store/",
  "posts_found": 1,
  "posts": [
    {
      "post_url": "https://www.instagram.com/p/ABC123/",
      "caption": "...",
      "thumbnail_url": "https://...",
      "posted_at": "2026-06-30 04:27 UTC",
      "likes": null,
      "platform": "instagram",
      "type": "post"
    }
  ],
  "scrape_status": "success",
  "message": null
}
```
- **Error Responses**:
  - `400 Bad Request`: Unrecognized platform URL or `ValueError` (e.g., expired session cookies / login redirect).
  - `422 Unprocessable Entity`: Pydantic validation failure.
  - `500 Internal Server Error`: `RuntimeError` or unhandled scraper failure.

---

## 3. Web UI & Batch Endpoints (`app/telegram_bot/ui_api.py`, prefix `/api`)

### `POST /api/scrape-and-post`
- **Description**: Queues a background scrape for a manually entered list of URLs under a single brand name, filters posts by 4-day recency and dedup (`data/sent_posts.json`), sends a grouped Telegram brand message, and saves an `output/<DDmonth>manual<N>.txt` report.
- **Request Body (`ManualScrapeRequest`)**:
```json
{
  "brand_name": "Manual Scrape",
  "urls": [
    "https://www.instagram.com/username/",
    "https://www.youtube.com/@channelname"
  ],
  "max_posts": 1
}
```
  - *Implementation Note*: `background_scrape_and_post` overwrites `max_posts = 1` regardless of the value sent.
- **Response (`200 OK`)**:
```json
{
  "status": "running",
  "run_id": "run_manual_1782793353",
  "message": "Scraping task started in the background."
}
```
- **Side Effects**:
  - Creates log file `logs/YYYY-MM-DD/<DDmonth>manual<N>.log`.
  - Calls `clear_sent_posts_cache()` (deletes `data/sent_posts.json`).

### `POST /api/upload-and-post`
- **Description**: Accepts a `.txt` or `.xlsx`/`.xls` file containing brand-grouped URLs, parses it, and queues a background batch scrape.
- **Request (`multipart/form-data`)**:
  - `file`: `UploadFile` (`.txt`, `.xlsx`, or `.xls`)
  - `max_posts`: `int` Form field (default `1`; overwritten to `1` in `background_upload_and_post`)
- **Response (`200 OK`)**:
```json
{
  "status": "running",
  "run_id": "run_upload_1782793353",
  "message": "File processing and scraping started in the background."
}
```
- **Error Responses**:
  - `400 Bad Request`: Unsupported file extension or no valid `http://`/`https://` URLs found.
  - `500 Internal Server Error`: `TELEGRAM_CHANNEL_ID` not configured in environment.

### `GET /api/status/{run_id}`
- **Description**: Polls in-memory `active_runs[run_id]` for progress and final results.
- **Path Parameter**: `run_id` (`str`, e.g., `run_manual_...` or `run_upload_...`).
- **Response (`200 OK`)**:
```json
{
  "status": "running | completed | failed",
  "progress": 3,
  "total": 5,
  "total_new_posts": 2,
  "results": [],
  "brand_results": {},
  "brands_processed": 1,
  "total_brands": 1,
  "output_file": "29junefile1.txt",
  "error": null
}
```
- **Error Response**: `404 Not Found` (`"Scraping run not found"`) — also occurs if `run_id` was evicted (>50 runs) or if running with multiple Uvicorn workers (`Dockerfile` `--workers 2`).

### `POST /api/extension/submit`
- **Description**: Endpoint intended for a Chrome Extension helper to submit scraped post URLs for deduplication.
- **Request Body (`ExtensionSubmitRequest`)**:
```json
{
  "profile_url": "https://www.instagram.com/example/",
  "platform": "instagram",
  "urls": ["https://www.instagram.com/p/XYZ/"]
}
```
- **Response (`200 OK`)**:
```json
{
  "status": "ok",
  "new_urls": ["https://www.instagram.com/p/XYZ/"],
  "duplicate_urls": [],
  "total_count": 1
}
```
- **Side Effects**: Marks all `new_urls` as sent in `data/sent_posts.json` via `mark_sent()`. Does **not** send anything to Telegram.

---

## 4. Telegram Bot Commands (`run_telegram_bot.py`)

- **`/start`**: Replies with HTML welcome banner describing ZDC (Zero Day Cops) Collector. (Only available while `run_telegram_bot.py` is running in scheduled mode.)
