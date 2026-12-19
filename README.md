<p align="center">
  <img src="./docs/assets/rankmemory-logo.svg" alt="RankMemory stacked-layer logo" width="88">
</p>

# RankMemory

**SEO & AI-citation intelligence that remembers past experiments per site so fixes avoid past ranking drops.**

**Live Web App:** `https://rankmemory-api.onrender.com` · **Live `/demo-site` Target:** `https://rankmemory-api.onrender.com/demo-site` · **Streamable HTTP MCP:** `https://rankmemory-api.onrender.com/mcp`  
*(Free-tier Render service may take ~30–50 seconds to wake after 15 minutes idle.)*

Most SEO checkers run stateless one-shot audits and suggest the same tactics repeatedly—even ones that previously hurt visibility. RankMemory pairs a deterministic 100-point SEO & 100-point AI Citation Readiness scorer with **Vectorize Hindsight** site-scoped memory and a dual-transport **MCP server** (`stdio` + Streamable HTTP) so browsers and AI assistants learn from prior optimization outcomes.

## Why RankMemory

- **Dual deterministic scoring (SEO + AI Citations):** Evaluates **11 on-page/technical SEO checks** alongside **6 AI Citation Readiness (GEO/AEO) checks** (`/llms.txt`, AI search bot access for `OAI-SearchBot`/`GPTBot`/`ClaudeBot`/`PerplexityBot`, Schema.org entity graph, Q&A extractability, author/site provenance, and semantic landmarks).
- **Hindsight site memory (`exp-002` guard):** Stores optimization outcomes per canonical domain in SHA-256 banks and blocks tactics with negative history (such as keyword repetition) rather than repeating them.
- **Side-by-side Fix Packs (`LIVE` vs. `SIMULATED`):** External domains are never modified remotely—RankMemory generates a sandbox copy and exports `index.patched.html`, grounded `llms.txt`, `robots-ai.txt`, `CHANGES.md`, and `rescan-report.json` in a `.zip`. Owned targets (`/demo-site` / `demo.rankmemory.local`) support live patching and real-time re-fetch verification.
- **Universal MCP server (`stdio` + HTTP `/mcp`):** Works locally in Claude Desktop, Cursor, and Band AI Desktop, and over HTTPS (`/mcp`) in web chatbots (`ChatGPT` Developer Connectors, `Claude.ai` Custom Connectors).

## Connect AI Agents via MCP

### Copy-Paste Prompt for Any AI Agent

Give this prompt to Claude, ChatGPT, or Cursor once connected so it knows how to connect and run audits properly:

```text
Connect to the RankMemory MCP server at https://rankmemory-api.onrender.com/mcp (or the local stdio tools scan_url, generate_fix_pack, recall_seo_memory, get_fix_history).
First call scan_url on my target website URL to inspect both the deterministic SEO score (0-100), AI Citation Readiness score (0-100), and any blocked_tactics recalled from Hindsight memory.
Never propose any blocked tactic (such as keyword_repetition from exp-002). Summarize what is holding the site back, then call generate_fix_pack to produce grounded HTML tags, llms.txt, and robots-ai.txt improvements and report the exact before -> after score deltas.
```

### Client Setup

1. **Web Chatbots (`ChatGPT`, `Claude.ai` Connectors):** Add remote Streamable HTTP MCP URL `https://rankmemory-api.onrender.com/mcp` (or `http://127.0.0.1:8000/mcp` behind HTTPS when self-hosting).
2. **Claude Desktop / Cursor / Band AI Desktop (pointing directly at the hosted backend, no local backend needed):**

```json
{
  "mcpServers": {
    "rankmemory": {
      "command": "/path/to/RankMemory/backend/.venv/bin/python",
      "args": [
        "/path/to/RankMemory/backend/rankmemory_mcp.py",
        "--api",
        "https://rankmemory-api.onrender.com"
      ]
    }
  }
}
```

## Quick Start (Self-Hosting Locally)

**Requirements:** Python 3.11+, Node.js 22+, `uv` (or `pip`), and API keys in `backend/.env` (see [backend/.env.example](./backend/.env.example)).

```bash
git clone https://github.com/Maniteja8883/RankMemory.git
cd RankMemory

uv venv backend/.venv --python 3.11
uv pip install --python backend/.venv/bin/python -r backend/requirements.txt -r analyzer/requirements.txt
cp backend/.env.example backend/.env   # add HINDSIGHT_*, GROQ_API_KEY, and DB settings

npm --prefix frontend ci
npm --prefix frontend run build
./run.sh
```

Then open `http://127.0.0.1:8000` in your browser.

## How It Works

```mermaid
flowchart LR
  U["Web UI or MCP Client (stdio / /mcp)"] --> API["FastAPI (backend/api.py)"]
  API --> C["Per-Hop SSRF-Safe Fetch & Scorers (SEO + AI Citations)"]
  API <--> H["Vectorize Hindsight (SHA-256 Per-Site Banks)"]
  API --> L["Groq / NVIDIA Grounded Metadata"]
  API --> Z["Fix Pack (.zip: HTML, llms.txt, robots-ai.txt) + Re-Scan"]
```

## Project Structure

```text
analyzer/        SSRF-safe crawler and v1.1.1 website intelligence scorer
backend/         FastAPI app, /mcp HTTP + stdio server, Hindsight memory service, Quick Flow
frontend/        React + Vite + TypeScript 2-column Audit & Fix Pack UI and History view
adversarial_qa/  6-part adversarial QA scripts, findings, and severity report
docs/            Phase implementation and deployment guides
TEST_REPORT.md   Independent QA verification results (Phases 0–8)
run.sh           Single-command local launcher (analyzer + backend + built UI)
```

## Verification & Limitations

- **Test suite:** Automated quick-flow, universal MCP, deployment, and regression suites pass (`backend/.venv/bin/python -B -m unittest tests/test_deployment.py tests/test_quick_flow.py tests/test_rankmemory_mcp.py tests/test_security_and_fixes.py`), alongside TypeScript compilation, Vite build, and 6 DOM/accessibility tests. See [TEST_REPORT.md](./TEST_REPORT.md) and [adversarial_qa/test_report.md](./adversarial_qa/test_report.md).
- **Known limits:** JavaScript-heavy SPAs are scored on static server HTML without headless rendering, live web-search citation probing reports `"unavailable"` when `TAVILY_API_KEY` is unset rather than fabricating citation rates, and `BeautifulSoup` re-serialization can widen HTML diffs on large sites.

## License

No license file is currently included. Contact the repository owner before redistributing or deploying commercially.
