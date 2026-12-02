# Phase 4.2 — API Security Acceptance Report

- **Tested Server**: Live `./venv/bin/uvicorn app.main:app` bound to `127.0.0.1:8013` (no `API_AUTH_TOKEN`) and `127.0.0.1:8014` (ephemeral test `API_AUTH_TOKEN`, redacted).

---

## 1. Authentication & Authorization Matrix

| Case | Scenario | Endpoint | Expected | Observed Status | Result |
|---|---|---|---|---|---|
| **Public Health** | `API_AUTH_TOKEN` unset | `GET /health` | `200` (`auth_required: false`) | `200` (`auth_required: false`) | **PASS** |
| **Public Health** | `API_AUTH_TOKEN` set | `GET /health` | `200` (`auth_required: true`) | `200` (`auth_required: true`) | **PASS** |
| **Dashboard HTML** | `API_AUTH_TOKEN` set | `GET /` | `200` | `200` | **PASS** |
| **A (No Creds, Token Unset)** | Local loopback | `GET /api/auth/check` | `200` | `200` | **PASS** |
| **E (Forwarded, Token Unset)** | `X-Forwarded-For: 203.0.113.5` | `GET /api/auth/check`, `POST /recent-posts`, `GET /output/29junefile1.txt` | `401` | `401`, `401`, `401` | **PASS** |
| **A (No Creds, Token Set)** | Missing auth | `GET /api/auth/check`, `POST /recent-posts`, `GET /output/29junefile1.txt`, `POST /api/extension/submit` | `401` | `401`, `401`, `401`, `401` | **PASS** |
| **B (Invalid Creds)** | Wrong `Bearer` / `X-API-Key` | `GET /api/auth/check` | `401` | `401`, `401` | **PASS** |
| **C (Valid Bearer)** | `Authorization: Bearer <redacted>` | `GET /api/auth/check` | `200` | `200` | **PASS** |
| **D (Valid X-API-Key)** | `X-API-Key: <redacted>` | `GET /api/auth/check`, `GET /output/29junefile1.txt` | `200` | `200`, `200` | **PASS** |
| **E (Forwarded + Valid Key)** | `X-Forwarded-For` + `X-API-Key` | `GET /api/auth/check` | `200` | `200` | **PASS** |
| **F (Malformed Auth)** | `Basic ...`, `Bearer`, `Token abc` | `GET /api/auth/check` | `401` | `401`, `401`, `401` | **PASS** |

---

## 2. Path Traversal, CORS & Error Hygiene

| Case | Test Input | Expected | Observed | Result |
|---|---|---|---|---|
| **G (Path Traversal)** | `GET /output/..%2F.env`, `/output/..%2Fapp%2Fmain.py` | Rejected (`400`/`404`) | `404`, `404` | **PASS** |
| **G (Non-`.txt` Output File)** | `GET /output/secret.json` | Rejected (`400`) | `400` | **PASS** |
| **H (Disallowed CORS Origin)** | `OPTIONS /health`, `Origin: https://evil.example` | No `Access-Control-Allow-Origin` | `400`, `ACAO=None` | **PASS** |
| **I (Allowed CORS Origin)** | `OPTIONS /health`, `Origin: http://localhost:8000` | `ACAO=http://localhost:8000`, `ACAC=None` | `200`, `ACAO=http://localhost:8000`, `ACAC=None` | **PASS** |
| **SSRF on `/recent-posts`** | `POST /recent-posts` (`http://127.0.0.1:8014/?instagram.com/`) | Rejected (`400`) without internal request | `400` (`Unsupported platform`) | **PASS** |

## 3. Operational Security Note
- Live `.env` currently does **not** set `API_AUTH_TOKEN`. While loopback-only enforcement blocks `X-Forwarded-For` traffic by default, `API_AUTH_TOKEN` **must** be configured in `.env` before exposing the service behind `ngrok` or a reverse proxy.
