<p align="center">
  <img src="./docs/assets/rankmemory-logo.svg" alt="RankMemory stacked-layer logo" width="88">
</p>

# RankMemory

**SEO & AI-citation intelligence that remembers past experiments per site so fixes avoid past ranking drops.**

Most SEO checkers run stateless one-shot audits and suggest the same tactics repeatedly—even ones that previously hurt a site's performance. RankMemory pairs a deterministic 100-point HTML/technical scorer with **Vectorize Hindsight** site-scoped memory and an open **MCP server** so both the web dashboard and any AI assistant learn from prior optimization outcomes.

## Why RankMemory

- **Deterministic, auditable scoring:** Evaluates 11 weighted HTML and technical SEO checks (title length 50–60 chars, meta description, single H1 heading, canonical, JSON-LD, Open Graph/Twitter tags, image `alt` text, `<html lang>`, mobile viewport, `robots.txt`, and `sitemap.xml`).
- **Hindsight site memory (`exp-002` guard):** Stores optimization outcomes per domain and blocks tactics with negative history (such as keyword repetition) rather than repeating them.
- **Safe Fix Packs (`LIVE` vs. `SIMULATED`):** External sites are never modified directly—RankMemory patches a staging copy, re-scans it (`SIMULATED`), and exports a `.zip` containing `index.patched.html`, `CHANGES.md`, and `rescan-report.json`. Controlled demo targets (`https://demo.rankmemory.local`) support live patching and reset.
- **Universal MCP server:** Standard stdio MCP server ([rankmemory_mcp.py](./backend/rankmemory_mcp.py)) exposing 5 tools (`scan_url`, `generate_fix_pack`, `recall_seo_memory`, `get_fix_history`, `reset_demo_site`) for Claude Desktop, Cursor, and Band AI Desktop.

## Quick start

**Requirements:** Python 3.11+, Node.js 22+, `uv` (or `pip`), and API keys in `backend/.env` (see [backend/.env.example](./backend/.env.example)).

```bash
git clone https://github.com/Maniteja8883/RankMemory.git
cd RankMemory

uv venv backend/.venv --python 3.11
uv pip install --python backend/.venv/bin/python -r backend/requirements-mcp.txt -r analyzer/requirements.txt
cp backend/.env.example backend/.env   # add HINDSIGHT_*, GROQ_API_KEY, and DB settings

npm --prefix frontend ci
npm --prefix frontend run build
./run.sh
```

Then open `http://127.0.0.1:8000` in your browser.

<details>
<summary>Connect an AI assistant via MCP (Claude Desktop, Cursor, Band AI Desktop)</summary>

Add this entry to your MCP client config (or copy the OS-specific snippet from **Connect MCP** in the web UI):

```json
{
  "mcpServers": {
    "rankmemory": {
      "command": "/path/to/RankMemory/backend/.venv/bin/python",
      "args": [
        "/path/to/RankMemory/backend/rankmemory_mcp.py",
        "--api",
        "http://127.0.0.1:8000"
      ]
    }
  }
}
```

</details>

## How it works

```mermaid
flowchart LR
  U["Web UI or MCP Client"] --> API["FastAPI (backend/api.py)"]
  API --> C["SSRF-Safe Fetch & Scorer"]
  API <--> H["Vectorize Hindsight (Per-Site Banks)"]
  API --> L["Groq / NVIDIA Metadata Copy"]
  API --> Z["Fix Pack (.zip) + Re-Scan"]
```

1. **Scan:** Fetches public HTTPS HTML safely (or `/demo-site` when targeting `demo.rankmemory.local`), runs the 11 deterministic checks, and recalls prior outcomes from that domain's Hindsight bank.
2. **Generate Fix Pack:** Reuses existing valid `<title>` / `<meta name="description">` when passing, drafts missing metadata via Groq (`openai/gpt-oss-120b`, NVIDIA fallback) while respecting blocked tactics, patches the HTML, and re-scores the result.
3. **Record & Learn:** Logs `{url, change, score_before, score_after, timestamp}` locally and to Hindsight.

## Project structure

```text
analyzer/       SSRF-safe crawler and v1.1.1 website intelligence scorer
backend/        FastAPI app, Hindsight memory service, LLM clients, Quick Flow, and MCP servers
frontend/       React + Vite + TypeScript minimal Scan UI, History chart, and Comparison Lab
docs/           Phase implementation and verification reports
TEST_REPORT.md  Independent QA verification results (Phases 0–8)
run.sh          Single-command local launcher (analyzer + backend + built UI)
```

## Verification & limitations

- **Test suite:** 152 backend unit tests (`backend/.venv/bin/python -B -m unittest discover`), TypeScript typecheck, Vite build, and 6 frontend DOM/accessibility checks pass. See [TEST_REPORT.md](./TEST_REPORT.md) for the independent QA verification across `www.bms.com/in`, `docs.python.org`, and `excalidraw.com`.
- **Known limits:** JavaScript-heavy SPAs are scored on their static HTML shell (disclosed in `fetch_notice` without headless rendering), `BeautifulSoup` re-serialization can widen HTML diffs on large pages, and live third-party CMS deployment is intentionally out of scope.

## Contributing

Run the backend and frontend checks before opening a pull request, and never commit `.env` files or credentials. See [AGENTS.md](./AGENTS.md) for repository conventions.

## License

No license file is currently included. Contact the repository owner before redistributing or deploying commercially.
