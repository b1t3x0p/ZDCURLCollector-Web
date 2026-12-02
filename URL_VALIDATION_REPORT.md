# Centralized URL Validation & Normalization Report

**Authoritative Module:** `app/utils/platform_detector.py`

---

## Rules Enforced Across All Platforms (**FIXED & VERIFIED**)
1. **Strict Scheme & Host Allowlist (`detect_platform`):** Permits `http`/`https` only on official platform hostnames; rejects `javascript:`, `file:`, embedded `user:pass@`, IP literals, `localhost`, and malformed percent-encoding (`%ZZ`).
2. **Post-Scrape Platform Match (`is_valid_platform_post_url`):** Ensures every extracted URL belongs to the requested platform (rejecting unrelated external links, ad redirects, and root `/` paths).
3. **Canonical Normalization (`normalize_post_url`):**
   - Upgrades `http://` -> `https://` and strips `#fragments`.
   - Strips tracking query parameters (`utm_*`, `fbclid`, `igshid`, `igsh`, `mt`, `trk`, `si`, `feature`).
   - Preserves platform-meaningful query keys (`v`, `list`, `t` on YouTube; `fbid`, `story_fbid`, `id`, `v`, `set`, `multi_permalinks` on Facebook).
   - Canonicalizes hosts & paths:
     - **Instagram:** `https://www.instagram.com/(p|reel)/<shortcode>/` (normalizing `/reels/` -> `/reel/`)
     - **Pinterest:** `https://www.pinterest.com/pin/<id>/` (normalizing `in.` / country hosts -> `www.`)
     - **LinkedIn:** `https://www.linkedin.com/...` (normalizing `in.` -> `www.`)
     - **Facebook:** `https://www.facebook.com/...` (normalizing `m.`/`mbasic.` -> `www.`)
     - **YouTube:** `https://www.youtube.com/shorts/<id>` or `/watch?v=<id>`
4. **Dashboard Clickability & XSS Safety (`static/index.html`):** Links verified by `isSafeHttpUrl()` render as `<a href=... target="_blank" rel="noopener noreferrer">` using safe DOM APIs (`textContent` / `createElement`, zero `innerHTML`).
5. **Known Limitation:** LinkedIn dropdown descriptive link resolution works when authenticated UI DOM exposes the copy button; otherwise falls back cleanly to verified canonical `https://www.linkedin.com/feed/update/urn:li:(activity|ugcPost|share):<id>/` without guessing unverified URLs.
