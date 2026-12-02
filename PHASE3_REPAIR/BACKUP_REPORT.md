# Phase 3 Backup Report — ZDCURLCollector

- **Backup Timestamp**: `2026-12-02 12:07:00 +05:30`
- **Backup Location**: `backups/pre_phase3_20261202_120700/` (permissions `drwx------` / `0700`, `.env` & `.123env` `0600`)
- **Total Files Backed Up**: `150` files

## Preserved Assets Verified
- `app/` — `diff -r` exited `0` (exact match)
- `static/` — `diff -r` exited `0` (exact match)
- `config/` — `diff -r` exited `0` (exact match)
- `data/sent_posts.json` — SHA256 `fc5467c618328695a65f48bac50a4fc3a5bc8f8a4f4107441d162bf6651f3a8b` (exact match)
- `proxy/` — `diff -r` exited `0` (exact match)
- `output/`, `logs/`, `links.txt`, `sessions/*.json`, `sessions/*.py`, root `*.py`, `*.sh`, `*.bat`, `*.spec`, `*.iss`, `Dockerfile`, `requirements.txt`, `package.json`, `.env`, `.123env` — copied with `cp -a`.
- `sessions/profiles/` (2.7 GB, including `FBBBACKUPP PRIOFILESS/`, `instagram/`, `linkedin/`, `pinterest/`) and `venv/` (234 MB) — left untouched in place prior to Phase 3 environment verification.
