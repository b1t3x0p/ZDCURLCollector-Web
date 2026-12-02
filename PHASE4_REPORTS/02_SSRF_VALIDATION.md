# Phase 4.3 — SSRF & Input Validation Report

- **Module Under Test**: `app/utils/platform_detector.py` (`detect_platform`)
- **Total Inputs Tested**: `25` harmless test cases (no requests sent to internal/private targets).

---

## Test Results

| Category | Test URL | Expected | Actual | Result |
|---|---|---|---|---|
| Valid HTTPS IG | `https://www.instagram.com/abhivadan.store/` | `instagram` | `instagram` | **PASS** |
| Valid HTTP IG | `http://www.instagram.com/abhivadan.store/` | `instagram` | `instagram` | **PASS** |
| Valid YT handle | `https://www.youtube.com/@TRENDSOFINDIAPVTLTD` | `youtube` | `youtube` | **PASS** |
| Valid `youtu.be` | `https://youtu.be/dQw4w9WgXcQ` | `youtube` | `youtube` | **PASS** |
| Valid FB | `https://www.facebook.com/trendsofindiapvtltd` | `facebook` | `facebook` | **PASS** |
| Valid `mbasic` FB | `https://mbasic.facebook.com/trendsofindiapvtltd` | `facebook` | `facebook` | **PASS** |
| Valid LinkedIn (`in.`) | `https://in.linkedin.com/company/mahavir-nx` | `linkedin` | `linkedin` | **PASS** |
| Valid Pinterest (`za.`) | `https://za.pinterest.com/mahavir_nx/` | `pinterest` | `pinterest` | **PASS** |
| `file://` scheme | `file:///etc/passwd?instagram.com` | `None` | `None` | **PASS** |
| `javascript:` scheme | `javascript:alert(1)//instagram.com` | `None` | `None` | **PASS** |
| `ftp://` scheme | `ftp://instagram.com/user` | `None` | `None` | **PASS** |
| Embedded `user:pass@` | `https://user:pass@instagram.com/user/` | `None` | `None` | **PASS** |
| `localhost` | `http://localhost:8000/instagram.com/` | `None` | `None` | **PASS** |
| Loopback IPv4 | `http://127.0.0.1:8080/?instagram.com/` | `None` | `None` | **PASS** |
| Private IPv4 `10.x` | `http://10.0.0.1/youtube.com/@x` | `None` | `None` | **PASS** |
| Private IPv4 `192.168.x` | `http://192.168.1.1/facebook.com/x` | `None` | `None` | **PASS** |
| Link-local metadata IP | `http://169.254.169.254/latest/meta-data/#youtube.com` | `None` | `None` | **PASS** |
| IPv6 loopback | `http://[::1]:8000/instagram.com/` | `None` | `None` | **PASS** |
| IPv6 private (`fc00`) | `http://[fc00::1]/instagram.com/` | `None` | `None` | **PASS** |
| Deceptive domain | `https://instagram.com.attacker.example/user/` | `None` | `None` | **PASS** |
| Platform in query only | `https://evil.example/?next=https://www.instagram.com/user/` | `None` | `None` | **PASS** |
| Platform in path only | `https://evil.example/www.linkedin.com/in/user/` | `None` | `None` | **PASS** |
| Malformed URL | `http://[invalid-ipv6/instagram.com` | `None` | `None` | **PASS** |
| Empty string | `""` | `None` | `None` | **PASS** |
| Non-standard port on valid host | `https://www.instagram.com:8443/user/` | `instagram` | `instagram` | **PASS (Note)** |

> **Observation**: `detect_platform` validates `parsed.hostname` strictly (blocking all non-allowlisted hosts, private/loopback/link-local IPs, credentials, and non-HTTP schemes). Explicit non-80/443 ports on allowlisted external hostnames (`:8443`) are accepted because `parsed.port` is not restricted; this cannot reach internal hosts, though restricting `parsed.port in (None, 80, 443)` is a minor future hardening option.
