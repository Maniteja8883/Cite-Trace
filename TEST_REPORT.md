# RankMemory QA & SEO Verification Report

**Branch:** `qa/verification-fixes` (branched from `main` at `ef64a83c898157fd6cd964c45732c92284fcb2bf`)  
**Runtime:** Python `3.11.15`, Node `v22.23.1`, FastAPI (`127.0.0.1:8000`) + Colocated Analyzer (`127.0.0.1:8001`), Universal MCP (`backend/rankmemory_mcp.py`)  
**Verification Window:** `2026-12-18T19:51:06Z` – `2026-12-18T20:04:03Z`  
**Independent Reference Checker:** Stdlib `html.parser.HTMLParser` + `httpx` (zero imports from `services.quick_flow` or `BeautifulSoup`)

---

## 1. Summary

| Phase | Scope | Result | Notes |
| :--- | :--- | :--- | :--- |
| **Phase 0** | Setup, baseline, `.env`, reference checker | **PASS** | Server healthy (`audit_mode: real`, `preview_mode: groq`); `MIGRATION_DATABASE_URL` & `DATABASE_CA_FILE` absent (using `DATABASE_CA_PEM`) |
| **Phase 1** | Scorer accuracy on 3 real public URLs | **PASS** | `0` rule mismatches across 33 rule evaluations (11 rules × 3 sites); 100% deterministic |
| **Phase 2** | Fix validity, HTML parseability, canonical HTTP 200 | **PASS** | All patched HTML valid; canonicals return HTTP `200`; zero hallucinated claims after Iteration 1–2 fixes |
| **Phase 3** | Fix effectiveness & regression check | **PASS** | `0` delta gap vs reference checker across all 3 sites; `0` regressions |
| **Phase 4** | Live demo site (`demo.rankmemory.local`) | **PASS** | Live HTML mutated (`41 -> 88`); verified by independent re-fetch; zero hardcoded scores |
| **Phase 5** | External simulated path & `.zip` Fix Pack | **PASS** | Labeled `SIMULATED`; `.zip` contains `index.patched.html`, `CHANGES.md`, `rescan-report.json` matching diff |
| **Phase 6** | Hindsight memory, negative seed & isolation | **PASS** | Per-domain banks isolated (`site_b_leaks_memory: false`); negative outcome blocks `keyword_repetition`; `demo` blocks `exp-002` |
| **Phase 7** | Universal MCP contract (stdio JSON-RPC) | **PASS** | All 5 tools listed; valid output matches UI (`70/100`); all 4 invalid inputs return `isError: true` |
| **Phase 8** | Robustness (invalid URLs, unreachable, 404/500/malformed/Latin-1/3MB) | **PASS** | No crashes, no hangs (>30s), structured errors or labeled fallbacks on all 10 cases |

- **Total Recursive Iterations:** 2 fix iterations after initial QA baseline (`qa_run_output.json` → `qa_pass_1.json` → `qa_final_1.json` & `qa_final_2.json`).
- **Consecutive Clean Passes:** **2 consecutive full passes** (`qa_final_1.json` and `qa_final_2.json`) with **0 CRITICAL** and **0 HIGH** failures.
- **Final Determinism Result:** **IDENTICAL** scores on repeated live scans and repeated evaluations of saved baseline HTML (`70`, `63`, `78` / `66` without sitemap).

---

## 2. Score Accuracy Table (Pass 1 & Pass 2 Identical)

| Page Type | URL | Agent Score | Ref Score | Delta | Mismatched Rules | Determinism (Repeat) |
| :--- | :--- | :---: | :---: | :---: | :--- | :--- |
| Corporate Homepage | `https://www.bms.com/in` | `70` | `70` | `0` | None (`0/11`) | `70 == 70` (PASS) |
| Documentation Page | `https://docs.python.org/3/library/json.html` | `63` | `63` | `0` | None (`0/11`) | `63 == 63` (PASS) |
| JS-Rendered SPA | `https://excalidraw.com` | `78` | `78` | `0` | None (`0/11`) | `78 == 78` (PASS) |

*Note on `excalidraw.com`:* Disclosed transparently via `fetch_notice`: `"Page appears JavaScript-rendered (10 static words); scored static shell and prepared Fix Pack from available head/HTML."`

---

## 3. Fix Verification Table (Consecutive Final Pass 2)

| Fix Pack Target | Targeted Failing Rules | Ref Before → After | Agent Reported Delta | Delta Gap | Regressions | Verdict |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| `https://www.bms.com/in` | `og_twitter_tags`, `image_alt_text`, `json_ld_schema` | `70 → 100` (`+30`) | `+30` | `0` | `0` | **REAL** |
| `https://docs.python.org/3/library/json.html` | `title_length`, `meta_description`, `json_ld_schema` | `63 → 100` (`+37`) | `+37` | `0` | `0` | **REAL** |
| `https://excalidraw.com` | `title_length`, `json_ld_schema` | `78 → 100` (`+22`) | `+22` | `0` | `0` | **REAL** |

**Evidence Highlights (from `qa_final_2.json`):**
- `https://www.bms.com/in` reused the exact official `<title>` (`Bristol Myers Squibb - Global Biopharmaceutical Company`, 55 chars) and `<meta name="description">` (`Learn more about Bristol Myers Squibb and our mission to discover, develop and deliver innovative medicines to patients with serious diseases.`, 142 chars) via `grounded-existing-metadata`, added `og:description`, grounded 7 `<img>` `alt` attributes from card headings/filenames, and added valid `WebSite` JSON-LD.
- `https://docs.python.org/3/library/json.html` tightened `<title>` (`61 → 52` chars: `json — JSON encoder and decoder – Python 3.15.3 docs`), rewrote `<meta name="description">` via `groq/openai/gpt-oss-120b` (`The json module implements the JSON format defined by RFC 7159 and ECMA‑404, offering a lightweight data interchange format inspired by JavaScript syntax.`), and added JSON-LD.
- `https://excalidraw.com` updated `<title>` (`21 → 52` chars: `Excalidraw – Collaborative Whiteboard for Hand‑Drawn`) without pulling `<noscript>` `"Enable JavaScript"` text, and added JSON-LD.

---

## 4. Live Demo Result (`https://demo.rankmemory.local` / `/demo-site`)

- **Before Fix Pack:**
  - Independent fetch of `GET /demo-site` scored **`41/100`** (`Agent: 41`).
  - Failing checks verified in served HTML: `meta_description`, `title_length` (`"NovaDeploy"`, 10 chars), `json_ld_schema`, `image_alt_text` (2 images missing `alt`), `sitemap_presence`.
- **After Fix Pack (`mode: "live"`):**
  - Fresh re-fetch of `GET /demo-site` (confirmed `demo_before_html != demo_after_html`) scored **`88/100`** (`Agent: 88`).
  - 4 HTML-level checks flipped `FAIL → PASS`; `sitemap_presence` (`12` pts) honestly remained `FAIL` because static HTML patching does not deploy `/sitemap.xml` on the server (an accompanying `sitemap.xml` is included in the `.zip`).
- **Hardcoded Score Audit:** Searched `backend/services/quick_flow.py` and `frontend/src/Quick*.tsx`; zero hardcoded score outputs found. All scores are computed by `evaluate_html_checks()`.

---

## 5. Failures List (Found, Evidence & Status)

| # | Severity | Phase | Finding & Evidence | Status |
| :--- | :--- | :--- | :--- | :--- |
| 1 | **HIGH** | Phase 7 | `rankmemory_mcp.py` returned all-`null` JSON (`{"url": null, "score": null}`) with `isError: false` on empty/malformed/oversized URLs when API returned HTTP 400/422. | **FIXED** (Iteration 1: added `_validate_url` + status `>= 400` raise in `QuickBridge`; verified `isError: true` on all 4 invalid calls in Passes 1 & 2) |
| 2 | **HIGH** | Phase 6 | `recall_hindsight_for_domain()` fell back to `demo.rankmemory.local`'s bank for any unseeded domain, leaking `exp-001..exp-003` across unrelated sites. | **FIXED** (Iteration 1: removed cross-site fallback; added `/api/v1/quick/outcomes`; verified `site_b_leaks_memory: false` across Passes 1 & 2) |
| 3 | **HIGH** | Phase 2 | On `docs.python.org`, `_fit_desc()` truncated mid-phrase (`"...with support for."`); on `excalidraw.com`, `<noscript>` leaked `"Enable JavaScript Now"` into `<title>`. | **FIXED** (Iteration 1–2: stripped `<noscript>`/`<nav>`/`<aside>`/`<footer>`, added `og:description` context, improved sentence-boundary trimming) |
| 4 | **HIGH** | Phase 6 | Positive Fix Pack runs (`70 -> 100`) on `www.bms.com` matched `"keyword_repetition"` in strategy text and falsely surfaced as a `"negative outcome"` (`fix-c44e64c3`). Later, `"positive" in txt` suppressed `exp-002` on `demo.rankmemory.local`. | **FIXED** (Iteration 2: separated positive `fix-*` records from negative outcome matching and queried Hindsight specifically for negative outcomes; verified `demo_blocks_exp002: true` and `www.bms.com` `blocked_tactics: []`) |
| 5 | **MEDIUM** | Phase 2 | `BeautifulSoup(html, "html.parser")` re-serialization produces large whitespace/quote diffs (`2,976` lines on `bms.com`, `549` lines on `docs.python.org`) even when only 3 elements changed. | **OPEN** (Output HTML parses cleanly with 0 regressions, but surgical head-only patching would make diffs cleaner) |
| 6 | **LOW** | Phase 2 | In Pass 1, `docs.python.org` hit `deterministic-seo-template` once (Pass 2 used `groq/openai/gpt-oss-120b`), and the Sphinx `<div class="related">` breadcrumb entered the fallback snippet (`"Navigation index modules..."`). | **OPEN** (Cosmetic fallback quality; primary Groq path succeeded on Pass 2) |

---

## 6. Untestable Items

- **Live Supabase Alembic Migrations (`MIGRATION_DATABASE_URL`):** Unset in runtime `.env` by security design; live Postgres schema migrations were not executed (offline Alembic upgrade/downgrade tested cleanly on SQLite in `tests/test_state.py`).
- **Band AI Desktop & Cursor GUI Hosting:** Neither desktop app binary was installed under `/Applications` on this Mac during verification (`Claude.app` was present). Full MCP protocol handshake (`initialize`, `list_tools`, `call_tool`) was verified directly via `mcp.client.stdio`.
- **AI Citation Tracking (`TAVILY_API_KEY`) & PageSpeed (`PAGESPEED_API_KEY`):** Not configured in `.env.example` / `.env` and intentionally excluded from the hackathon demo scope.

---

## 7. Verdict

**Safe to demo: YES (with standard operational caveats).** Across two consecutive independent verification passes after fixes, RankMemory achieved `0` scoring mismatches against an independent `HTMLParser` + `httpx` reference checker (`www.bms.com/in` = 70, `docs.python.org/3/library/json.html` = 63, `excalidraw.com` = 78), `0` delta gaps and `0` regressions on Fix Pack re-scans, verified live HTML mutation on the controlled demo site (`41 → 88`), strict per-domain Hindsight memory isolation with working `exp-002` negative-outcome blocking, structured error handling across all 10 robustness cases, and a passing 152-test backend suite + frontend build. **Top three risks going into the live demo:** (1) transient Groq latency or schema rejection falling back to `deterministic-seo-template` (whose Sphinx-style breadcrumb extraction is rough on doc sites without `<main>`), (2) `BeautifulSoup` re-serializing unrelated whitespace/attributes in downloaded `index.patched.html` files on large enterprise sites, and (3) JavaScript-heavy SPAs (like `excalidraw.com`) only being scored on their static HTML shell without headless Chromium rendering.
