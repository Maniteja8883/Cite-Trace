# Adversarial QA Audit Report — RankMemory

**Target Commit / State:** Local workspace prior to pre-deploy bugfixes (`backend/services/quick_flow.py`, `backend/rankmemory_mcp.py`, `backend/api.py`, `backend/memory/`, `Dockerfile`, `frontend/`)  
**Execution Date:** `2026-12-19`  
**Note:** Stored under `adversarial_qa/test_report.md` (macOS APFS is case-insensitive, avoiding collision with existing root `TEST_REPORT.md`). All scripts live in `adversarial_qa/test_scripts/` and were run cleanly without modifying application source code.

---

## Severity Counts

| Severity | Count | Key Finding IDs |
| :--- | :---: | :--- |
| **Critical** | **2** | `CRIT-001`, `CRIT-002` |
| **High** | **4** | `HIGH-001`, `HIGH-002`, `HIGH-003`, `HIGH-004` |
| **Medium** | **3** | `MED-001`, `MED-002`, `MED-003` |
| **Low** | **1** | `LOW-001` |
| **Total** | **10** | — |

---

## Top 10 Findings (Ordered by Severity)

1. **`CRIT-001` (`[Certain]`) — Unauthenticated Cross-Domain Memory Poisoning:** `POST /api/v1/quick/outcomes` allows any anonymous internet caller to inject negative outcomes and prompt-like text into any target domain's Hindsight bank (`HTTP 200`, `hindsight_synced: true`). Cross-domain bank isolation still holds (`clean-b.example` was unaffected).
2. **`CRIT-002` (`[Certain]`) — Docker Build Fails Production Startup & Missing Built UI:** `backend/requirements.txt` omits `mcp==1.30.0` (imported unconditionally by `api.py`), and `Dockerfile` never builds or copies `frontend/dist/`, leaving `GET /` returning JSON `api_only`.
3. **`HIGH-001` (`[Likely]`) — SSRF Redirect & Pinned Resolver:** `_ssrf_safe_fetch_html()` pins `_SafeResolver` to the initial host's DNS answers and uses `allow_redirects=True`, validating `final_host` only after redirects execute. Single-hop loopback/private IPs and non-HTTP schemes returned `HTTP 400`.
4. **`HIGH-002` (`[Certain]`) — Non-HTML Binary Responses Scored as Normal Pages:** `https://httpbin.org/image/png` (`15/100`), `dummy.pdf` (`15/100`), and `/json` (`15/100`) were decoded via `errors="replace"` with `fetch_notice: null` because `Content-Type` is never checked.
5. **`HIGH-003` (`[Certain]`) — Silent 2 MB HTML Truncation:** Truncating a 2.5 MB page at 2 MB caused `<img src='beyond2mb.png'>` (missing `alt`) to flip `image_alt_text` falsely from `FAIL` (`1.5 MB`) to `PASS` (`2 MB`) with no warning notice, plus trailing `\ufffd` mid-emoji.
6. **`HIGH-004` (`[Certain]`) — Keyword-Stuffing Guard Bypasses:** `_avoid_keyword_stuffing()` checks only ASCII `[a-z0-9]{3,}`, letting 2-letter loops (`"ai ai ai..."`) and Cyrillic homoglyphs (`"b\u0435st"`) pass untouched.
7. **`MED-001` (`[Certain]`) — Relative Canonical & Duplicate `meta[name=robots]`:** Relative `href="relative/path"` passes `canonical_url`; a second `<meta name="robots" content="noindex">` is ignored if preceded by `"index, follow"`.
8. **`MED-002` (`[Certain]`) — Author/Organization Name Overwritten With Full Title & Minor Description Embellishment:** `apply_seo_patches()` writes 58-character title sentences into `<meta name="author">` and `Organization.name`, and Groq added minor ungrounded benefit clauses (`"streamline billing and receive payments faster"`).
9. **`MED-003` (`[Certain]`) — Positive Record False Block & Async Event-Loop Warning:** Custom records with `outcome="positive"` lacking `fix-` prefix still trigger `blocked_tactics` on words like `"declined"`, and synchronous recall on an active loop logs `coroutine 'Hindsight.arecall' was never awaited`.
10. **`LOW-001` (`[Certain]`) — 404/500 Fallback Scoring, Extra MCP Args, Standalone `test_audits`:** Empty `404`/`500` responses score `25/100`; MCP ignores extra undefined fields (`isError: false`); standalone `tests/test_audits.py` fails 2 preview tests without full test harness config.

---

## Coverage & Pass Highlights (Observed `[Certain]`)
- **Scorer Accuracy (`part1_seo_accuracy.py`):** `0` mismatches against independent stdlib `HTMLParser` across all `19` boundary HTML cases and all `12` live URLs (`www.bms.com/in` = `70`, `docs.python.org` = `63`, `excalidraw.com` = `78`, `berkshirehathaway.com` = `15`, `paulgraham.com` = `17`, `example.com` = `26`), plus `5/5` identical deterministic runs on malformed HTML.
- **Prompt Injection & JSON-LD (`part2_3_fixpack_citations.py`):** Ignored hidden `display:none`, `<noscript>`, HTML comments, and body injection instructions (`obeyed_pwned: false`); produced parseable JSON-LD; kept live citation status `"unavailable"` when `TAVILY_API_KEY` is unset.
- **Memory Forgery & Security (`part4_5_6_memory_security_limits.py`):** `MemoryService._fact()` rejected forged `domain`, `synthetic` in `live`, and `environment` mismatches; all `11` single-hop SSRF vectors returned `400`; `25/25` concurrent history writes persisted without loss; `10,500`-element `4,000`-depth DOM parsed in `0.076s`; `0` API keys or credentials leaked in responses.

---

## Verdict: Fit for Public Use?
**NO — Do not expose publicly on Render until `CRIT-001`, `CRIT-002`, `HIGH-001`, and `HIGH-002` are fixed.**  
In its current state, the Render container will fail to start or omit the React frontend (`CRIT-002`), anonymous callers can poison Hindsight banks via `/api/v1/quick/outcomes` (`CRIT-001`), binary PNG/PDF responses are graded like HTML (`HIGH-002`), and multi-hop redirects rely on post-fetch IP validation (`HIGH-001`). Once those Critical/High findings are patched and verified, the core scorer and Hindsight isolation layer are ready for controlled public hosting.
