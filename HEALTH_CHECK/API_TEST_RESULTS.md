# Web Dashboard & API Test Results — ZDCURLCollector

Executed via FastAPI `TestClient(app.main.app)` inside an isolated temporary directory with `scrape_profile`, `send_brand_message`, `setup_telegram_log_handler`, and `asyncio.sleep` mocked.

---

## 1. Endpoint Test Results

| Test Name | Type | Expected Result | Actual Result | Status | File & Line |
|---|---|---|---|---|---|
| **`GET /` & `GET /health`** | Mocked ASGI | `200` HTML (`static/index.html`) and `200` JSON `status: "ok"` | `/ -> 200`, `/health -> 200` with `supported_platforms` list | **PASS** | `app/main.py:104-121` |
| **CORS Preflight (`OPTIONS /health`)** | Mocked ASGI | Inspect CORS policy headers | Returned `Access-Control-Allow-Origin: https://evil.example` and `Access-Control-Allow-Credentials: true` | **PASS (Functionally)** / **FAIL (Security)** | `app/main.py:83-89` |
| **`POST /recent-posts` Validation & Routing** | Mocked ASGI | `200` on valid URL, `400` on unsupported platform, `422` on invalid body (`max_posts=99` / bad URL) | `valid=200, bad_plat=400, invalid=422` | **PASS** | `app/main.py:124-191` |
| **`POST /api/scrape-and-post` & `GET /api/status/{run_id}`** | Mocked ASGI | Queues background task, transitions `running` -> `completed`, sets `total_new_posts=1` & `output_file` | `post=200`, `status=completed`, `sent=1`, `out=02decembermanual1.txt` | **PASS** | `app/telegram_bot/ui_api.py:339-488` |
| **`POST /api/upload-and-post` & Error Codes** | Mocked ASGI | `200` + `completed` for valid `.txt`; `400` for `.csv`; `404` for unknown `run_id` | `upload=200/completed`, `bad_ext=400`, `unknown_run=404` | **PASS** | `app/telegram_bot/ui_api.py:491-671` |
| **`background_upload_and_post` Unhandled Exception Handling** | Mocked Async | `active_runs[run_id]["status"]` transitions to `"failed"` on exception | Status remained `"running"` forever because `background_upload_and_post` has no `try/except` block | **FAIL** | `app/telegram_bot/ui_api.py:491-619` |
| **`POST /api/extension/submit`** | Mocked ASGI | First call marks 2 URLs as new; second call returns 1 duplicate & 1 new | `ext1_new=['.../EXT1/', '.../EXT2/']`, `ext2_dup=['.../EXT1/']` | **PASS** | `app/telegram_bot/ui_api.py:682-708` |
| **Live Uvicorn Startup via `./venv/bin/python run.py`** | Live | Server listens on `:8000` | `Permission denied` (exit 126) because `venv/bin/python` is 0 bytes | **FAIL / BLOCKED** | `run.py`, `venv/bin/python` |

---

## 2. Frontend <-> Backend Contract Check (`static/index.html` vs `ui_api.py`)

- **Endpoints Called by UI**:
  - `POST /api/scrape-and-post` (`{brand_name, urls, max_posts}`) -> matches `ManualScrapeRequest` (`ui_api.py:57-60`).
  - `POST /api/upload-and-post` (`FormData` with `file`, `max_posts`) -> matches `upload_and_post` (`ui_api.py:621-626`).
  - `GET /api/status/{run_id}` -> matches `get_run_status` (`ui_api.py:47-52`).
  - `GET /output/{filename}` -> matches `StaticFiles(directory="output")` (`app/main.py:101`).
- **Contract Issues Observed**:
  1. Both UI JS (`static/index.html:973,1032`) and backend (`ui_api.py:341,493`) hardcode `max_posts = 1`.
  2. UI status badge (`static/index.html:657-660`) always shows `"Telegram Connected"` statically without checking `/health` or Telegram token status.
  3. Under `Dockerfile:71` (`--workers 2`), `active_runs` is not shared across workers, breaking `GET /api/status/{run_id}` polling.
