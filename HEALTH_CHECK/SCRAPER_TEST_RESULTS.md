# Scraper Pipeline Test Results — ZDCURLCollector

> **Note**: Mocked tests were run in an isolated temporary directory with `playwright.async_api` stubbed (because host Python 3.14 cannot load Python 3.13 `greenlet._greenlet` and Playwright Chromium is not installed). Live tests are clearly separated below.

---

## 1. Cross-Platform Routing & Detection

| Test Name | Type | Expected Result | Actual Result | Status | File & Line |
|---|---|---|---|---|---|
| **Platform URL Detection (Valid & Unknown)** | Unit / Mocked | Maps IG, YT, FB, LI, Pinterest; returns `None` for `example.com` | `all_matched=True` across all 6 test cases | **PASS** | `app/utils/platform_detector.py:37-49` |
| **Platform Detector Host-Anchoring (SSRF)** | Security / Unit | `http://127.0.0.1:8080/?instagram.com/` should return `None` | Returned `'instagram'` because regex lacks `^https?://` host anchoring | **FAIL** | `app/utils/platform_detector.py:9-49` |
| **Playwright Base Lifecycle & Cleanup** | Mocked | Calls `page.close()`, `context.close()`, `browser.close()` in `finally` | `page.close=1, ctx.close=1, browser.close=1`; returned `['ok']` | **PASS** | `app/scrapers/playwright_base.py:398-413` |

---

## 2. Platform-by-Platform Scraper Tests (Mocked vs. Live)

### A. YouTube (`app/scrapers/youtube.py`)
| Test Name | Type | Expected Result | Actual Result | Status | File & Line |
|---|---|---|---|---|---|
| **URL Normalization & Mocked `yt-dlp` Extraction** | Mocked | Normalizes `@MahavirNX` -> `/shorts` and returns `PostItem(type='reel')` | `norm=https://www.youtube.com/@MahavirNX/shorts`, `posts=1`, `url=https://www.youtube.com/shorts/abc123XYZ` | **PASS** | `app/scrapers/youtube.py:19-162` |
| **Live YouTube Scrape (`@TRENDSOFINDIAPVTLTD`)** | Live (Read-only) | Returns 1 recent Short via `yt-dlp` | Failed in `0.12s` with `RuntimeError`: `[SSL: CERTIFICATE_VERIFY_FAILED] unable to get local issuer certificate` (sandbox proxy `SSL_CERT_FILE=/tmp/proxy_cert_3056040817.pem`) | **BLOCKED** | `app/scrapers/youtube.py:71-153` |

### B. Instagram (`app/scrapers/instagram.py`)
| Test Name | Type | Expected Result | Actual Result | Status | File & Line |
|---|---|---|---|---|---|
| **Shortcode Timestamp Decoding & Mocked Page Extraction** | Mocked | Decodes `DaLFhrXFfDE` timestamp and sorts newest first | `ts=1782743453`, `posts=2`, top=`https://www.instagram.com/reel/DaLFhrXFfDE/` | **PASS** | `app/scrapers/instagram.py:20-198` |
| **Live Instagram Scrape** | Live | Launch Playwright Chromium with profile and scrape public page | Cannot run: `greenlet._greenlet` missing for Python 3.14 & `~/.cache/ms-playwright` missing | **BLOCKED** | `app/scrapers/playwright_base.py:245-281` |

### C. Facebook (`app/scrapers/facebook.py`)
| Test Name | Type | Expected Result | Actual Result | Status | File & Line |
|---|---|---|---|---|---|
| **Apify Primary Scraper (Mocked `httpx.AsyncClient`)** | Mocked | Posts dataset request to Apify and returns `PostItem` | `posts=1`, `url=https://www.facebook.com/trendsofindiapvtltd/posts/pfbid0123` | **PASS** | `app/scrapers/facebook.py:176-224` |
| **Playwright Fallback Permalink URL Integrity** | Mocked | Preserve `?story_fbid=999&id=111` on `permalink.php` URLs | Returned `'https://www.facebook.com/permalink.php'` (query params stripped by `abs_url.split("?")[0]`) | **FAIL** | `app/scrapers/facebook.py:122` |
| **Live Facebook Scrape (Apify / Playwright)** | Live | Test Apify or Playwright fallback | Not executed against live Apify quota / Playwright env blocked (`sessions/profiles/facebook/` empty) | **NOT TESTED** | `app/scrapers/facebook.py:183-245` |

### D. LinkedIn (`app/scrapers/linkedin.py`)
| Test Name | Type | Expected Result | Actual Result | Status | File & Line |
|---|---|---|---|---|---|
| **URL Normalization & Mocked 3-Strategy Extraction** | Mocked | Normalizes `in.linkedin.com` -> `www.linkedin.com`, adds `/posts/?feedView=all` or `/recent-activity/all/`, extracts URN post | `posts=1`, `url=https://www.linkedin.com/feed/update/urn:li:activity:7477126191892733952/` | **PASS** | `app/scrapers/linkedin.py:24-415` |
| **Live LinkedIn Scrape** | Live | Launch Playwright Chromium with `linkedin` profile/cookies | Blocked by broken `venv` & missing Playwright Chromium binary | **BLOCKED** | `app/scrapers/playwright_base.py:245-281` |

### E. Pinterest (`app/scrapers/pinterest.py`)
| Test Name | Type | Expected Result | Actual Result | Status | File & Line |
|---|---|---|---|---|---|
| **Subdomain Normalization, `/_created/` Builder & Mocked Extraction** | Mocked | Normalizes `za.pinterest.com` -> `www.pinterest.com`, builds `/_created/`, extracts `PostItem` | `posts=1`, `url=https://in.pinterest.com/pin/683843524715510811/` | **PASS** | `app/scrapers/pinterest.py:23-390` |
| **Live Pinterest Scrape** | Live | Launch Playwright Chromium and scrape public board | Blocked by broken `venv` & missing Playwright Chromium binary | **BLOCKED** | `app/scrapers/playwright_base.py:245-281` |
