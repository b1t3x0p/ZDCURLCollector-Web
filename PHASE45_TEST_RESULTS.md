# Phase 4.5 Verification Test Results — ZDCURLCollector

- **Date**: `2026-12-02`
- **Production Data Integrity**: `data/sent_posts.json` SHA256 (`fc5467c618328695a65f48bac50a4fc3a5bc8f8a4f4107441d162bf6651f3a8b`) verified unchanged against `backups/pre_phase3_20261202_120700/data/sent_posts.json`.

---

## Verification Matrix

| Check | Command / Target | Observed Result | Status |
|---|---|---|---|
| **Full Pytest Suite (via `pytest.ini`)** | `./venv/bin/pytest -q` | `27 passed, 1 warning in 1.36s` (exit `0`) | **PASS** |
| **Regression Suite Explicit** | `./venv/bin/pytest -q tests/test_regression_suite.py` | `27 passed, 1 warning in 1.02s` (exit `0`) | **PASS** |
| **Bytecode Compilation** | `./venv/bin/python -m compileall -q app tests` | `COMPILEALL_OK` (exit `0`) | **PASS** |
| **Clean Temp Venv Lockfile Install** | `uv venv /tmp/zdcurl_lock_verify` + `requirements.lock.txt` | Installed `35` packages in `213ms`, `LOCKFILE_CLEAN_VENV_OK`, temp venv deleted | **PASS** |
| **Hardened Docker Build** | `docker build -t zdcurl_phase45_test .` | `16/16 FINISHED` on `python:3.12-slim-bookworm` with `playwright install-deps chromium` | **PASS** |
| **Non-Root User & Writable Dirs** | `docker run --rm zdcurl_phase45_test sh -c 'whoami && id ...'` | `appuser` (`uid=1000 gid=1000`); `/app/output`, `/app/logs`, `/app/data` writable | **PASS** |
| **Chromium Launch Inside Docker** | `sync_playwright().chromium.launch(headless=True)` inside container as `appuser` | `CONTAINER_CHROMIUM_OK: 131.0.6778.33`; lifespan logged `✅ Playwright Chromium is available` | **PASS** |
| **Container Startup & `/health`** | `GET http://127.0.0.1:8016/health` + `docker exec ... curl -sf http://localhost:8000/health` | `200 OK` (`auth_required: true`) | **PASS** |
| **Container Auth Enforcement** | `GET /api/auth/check` without and with `X-API-Key` | Unauthenticated -> `401`; valid `X-API-Key` -> `200` | **PASS** |
| **Container Cleanup** | `docker rm -f` + `docker rmi zdcurl_phase45_test` | Temporary container & image removed cleanly | **PASS** |
