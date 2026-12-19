# HIGH-002 — Binary & Non-HTML Payloads (PNG, PDF, JSON) Scored as Normal Webpages

- **Severity:** High
- **Certainty:** `[Certain]`
- **Component:** [`backend/services/quick_flow.py`](../../backend/services/quick_flow.py) (`_ssrf_safe_fetch_html`, `scan_target`)

## Reproduction Steps
1. Call `scan_target("https://httpbin.org/image/png")` or `scan_target("https://www.w3.org/WAI/ER/tests/xhtml/testfiles/resources/pdf/dummy.pdf")` or `scan_target("https://httpbin.org/json")`.

## Expected Result
Non-HTML `Content-Type` headers (`image/png`, `application/pdf`, `application/json`) should be rejected or clearly flagged as non-HTML content rather than scored as a web page.

## Actual Result
Observed in `part1_out.json`:
- `https://httpbin.org/image/png` -> `seo_score: 15, ai_score: 20, fetch_notice: null`
- `https://www.w3.org/WAI/ER/tests/xhtml/testfiles/resources/pdf/dummy.pdf` -> `seo_score: 15, ai_score: 20, fetch_notice: null`
- `https://httpbin.org/json` -> `seo_score: 15, ai_score: 20`
Raw binary PNG/PDF bytes were decoded with `errors="replace"` and fed directly into `BeautifulSoup`.
