# HIGH-001 — SSRF Cross-Host Resolver & Post-Redirect Check in `_ssrf_safe_fetch_html`

- **Severity:** High
- **Certainty:** `[Likely]` (code inspection of `backend/services/quick_flow.py` lines 584–645; direct single-hop private IP probes returned HTTP `400`)
- **Component:** [`backend/services/quick_flow.py`](../../backend/services/quick_flow.py) (`_ssrf_safe_fetch_html`)

## Code Evidence
- `_SafeResolver.resolve(self, h, p=0, family=socket.AF_UNSPEC)` ignores `h` and returns `answers` resolved for the **initial** URL hostname.
- `session.get(target_url, allow_redirects=True, max_redirects=4)` allows `aiohttp` to follow redirects automatically *before* `final_answers = await loop.getaddrinfo(final_host, ...)` checks `is_public_ip()`.

## Expected Result
Every HTTP redirect hop (`301`/`302`/`307`/`308`) should resolve the hop's own hostname independently, verify `is_public_ip()` **before** issuing the request, and pin the TCP connection for that specific hop only.

## Actual Result
Multi-hop redirects can either fail spuriously (connecting to the initial host's IP with a new `Host` header) or rely on post-fetch IP validation instead of pre-hop blocking. All 11 direct single-hop SSRF vectors (`127.0.0.1`, `10.0.0.1`, `169.254.169.254`, `[::1]`, `localhost`, `file://`, `gopher://`, `ftp://`, `2130706433`, `0x7f000001`) were blocked with HTTP `400` by `normalize_public_url()` / `url_domain()`.
