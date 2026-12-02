# Environment Report — ZDCURLCollector

## 1. Python & Virtual Environment Checks

| Test Name | Expected Result | Actual Result | Status | Evidence / File & Line |
|---|---|---|---|---|
| **Project `venv` Python Executable** | `./venv/bin/python` runs Python 3.13 | `Permission denied` (exit code 126); `venv/bin/python` and `venv/bin/python3.13` are `0` bytes; `venv/bin/python3` is a broken symlink to `/home/b1t3x0p/Downloads/le-jsurl/usr/bin/python3` | **FAIL** | `venv/bin/python`, `venv/bin/python3`, `venv/pyvenv.cfg` (`version = 3.13.2`, `command = /usr/bin/python3 -m venv /home/bittu/Desktop/ZDCURLCOLEECTORFINAL/venv`) |
| **`./check_sessions.sh` Invocation** | Executes `app.tools.check_sessions` | `./check_sessions.sh: line 6: ./venv/bin/python: Permission denied` (exit 126) | **FAIL** | `check_sessions.sh:6` |
| **`./venv/bin/python run.py` Invocation** | Starts Uvicorn server | `bash: line 2: ./venv/bin/python: Permission denied` (exit 126) | **FAIL** | `run.py` |
| **System Python Version** | Python 3.11+ available | `/usr/bin/python3` is `Python 3.14.7` (also `~/.local/share/uv/python/cpython-3.12.14-linux-x86_64-gnu/bin/python3.12` exists; `~/.local/bin/python3.13` fails with `ModuleNotFoundError: No module named 'encodings'`) | **PARTIAL / INFO** | Host `/usr/bin/python3`, `~/.local/bin/python3.13` |

---

## 2. Dependency Availability

### A. Installed in `venv/lib/python3.13/site-packages` (Metadata Check)
All `requirements.txt` packages have `.dist-info` directories in `venv/lib/python3.13/site-packages/`:
- `fastapi-0.115.5`, `uvicorn-0.32.1`, `pydantic-2.10.3`, `yt_dlp-2026.6.9`, `playwright-1.49.0`, `httpx-0.27.2`, `aiofiles-24.1.0`, `python_telegram_bot-22.8`, `apscheduler-3.11.2`, `python_dotenv-1.0.1`, `tenacity-9.0.0`, `openpyxl-3.1.5`, `python_multipart-0.0.32`.
- **However**, C-extension wheels (`pydantic_core`, `greenlet._greenlet`) are compiled for Python 3.13 (`cpython-313-x86_64-linux-gnu.so`) and cannot load in host Python 3.14.

### B. Host System Python (`Python 3.14.7`) Import Check

| Test Name | Expected Result | Actual Result | Status | Evidence |
|---|---|---|---|---|
| **FastAPI & Uvicorn (System Python 3.14)** | Importable | `fastapi (0.140.0)`, `uvicorn (0.51.0)`, `pydantic (2.13.4)` imported | **PASS** | `/usr/bin/python3` |
| **`yt-dlp`, `httpx`, `dotenv`, `tenacity`, `multipart` (System Python 3.14)** | Importable | All 5 imported natively | **PASS** | `/usr/bin/python3` |
| **`playwright` (System Python 3.14)** | Importable | `ModuleNotFoundError: No module named 'playwright'` (and appending `venv` site-packages fails on `greenlet._greenlet` C extension) | **FAIL** | `/usr/bin/python3` + `venv/lib/python3.13/site-packages/greenlet/` |
| **`aiofiles`, `telegram`, `apscheduler`, `openpyxl` (System Python 3.14)** | Importable | Missing from Python 3.14 system packages; importable only when appending `venv/lib/python3.13/site-packages` to `sys.path` | **FAIL (Native)** / **PASS (Mixed Path)** | `/usr/bin/python3` |

---

## 3. Playwright & Browser Availability

| Test Name | Expected Result | Actual Result | Status | Evidence |
|---|---|---|---|---|
| **Playwright Chromium Cache** | `~/.cache/ms-playwright` contains Chromium binary | `ls: cannot access '/home/b1t3x0p/.cache/ms-playwright': No such file or directory` (`~/.cache/ms-playwright-go/1.50.1` & `1.57.0` exist but are empty) | **FAIL** | `~/.cache/ms-playwright` |
| **System Chromium / Chrome Binaries** | Info check | `/usr/bin/chromium` (`Chromium 150.0.7871.181`) and `/usr/bin/google-chrome` (`Google Chrome 152.0.7977.75`) exist system-wide (not wired into `playwright_base.py`) | **INFO** | `/usr/bin/chromium`, `/usr/bin/google-chrome` |

---

## 4. Environment Variables & Directory Permissions

| Test Name | Expected Result | Actual Result | Status | Evidence (Values Redacted) |
|---|---|---|---|---|
| **`.env` Keys Presence** | Required tokens and IDs present | `.env` exists with all 10 keys populated (`SESSIONS_DIR`, `DEBUG_SCREENSHOTS`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_ADMIN_USER_ID`, `TELEGRAM_CHANNEL_ID`, `SCRAPE_INTERVAL_MINUTES`, `APIFY_TOKEN`, `APIFY_TOKEN_BACKUP`, `APIFY_TOKEN_2`, `APIFY_LINKEDIN_TOKEN`) | **PASS** | `.env` |
| **Required Directories & Permissions** | `app`, `config`, `data`, `logs`, `output`, `proxy`, `sessions`, `static` exist and are writable by `b1t3x0p` | All 8 directories exist with `drwxrwxr-x` or `drwxr-xr-x` owned by `b1t3x0p` | **PASS** | `ls -ld . app config data logs output proxy sessions static` |
| **Source Code Syntax (35 Python files)** | Zero `SyntaxError`s via `ast.parse` | 35/35 `.py` files parsed cleanly | **PASS** | All `*.py` and `app/**/*.py` |
