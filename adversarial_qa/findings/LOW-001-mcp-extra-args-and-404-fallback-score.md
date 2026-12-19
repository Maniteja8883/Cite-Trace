# LOW-001 — HTTP 404/500 Fallback Scoring, Extra MCP Tool Args Accepted, and Standalone `test_audits` Failure

- **Severity:** Low
- **Certainty:** `[Certain]`
- **Component:** [`backend/services/quick_flow.py`](../../backend/services/quick_flow.py), [`backend/rankmemory_mcp.py`](../../backend/rankmemory_mcp.py), [`backend/tests/test_audits.py`](../../backend/tests/test_audits.py)

## Evidence
1. Empty `404` / `500` responses (`https://httpbin.org/status/404`, `/500`) generate fallback HTML containing `<title>` + `<h1>`, scoring `seo_score: 25, ai_score: 20` instead of `0` with explicit status failure (`part1_out.json`).
2. `FastMCP.call_tool("recall_seo_memory", {"domain": "example.com", "extra_field": 123})` returns `isError: false` (`part4_5_6_out.json`).
3. Running `PYTHONPATH=. .venv/bin/python -m unittest tests/test_audits.py` standalone returned `2` preview failures (`test_preview_authorization`, `test_preview_comparison`: `503 recall_failed`).
4. Capability limits verified: `quick_flow` evaluates static HTML cleanly in `0.076s` at `10,500` elements / `4,000` depth and counts Arabic RTL words (`8`), **but** cannot measure hydrated SPAs (only 10 static words on `excalidraw.com`), Core Web Vitals, backlinks, or live answer-engine citation rates (absent `TAVILY_API_KEY`, returned honestly as `"unavailable"`).
