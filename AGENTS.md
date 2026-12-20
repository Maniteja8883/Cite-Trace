# Cite Trace navigation

For Sprint 1 and later work, query the existing local Graphify graph before broad repository searches. From the repository root in PowerShell:

```powershell
$graphify = "$HOME\.local\bin\graphify.exe"
& $graphify query "Application ingest MemoryScope" --budget 1500
```

Use task-specific symbols and keep queries within 1,500 tokens where practical. Read only relevant source files, verify graph findings against actual code and reuse existing implementations. Avoid redundant exploration, verbose reports and unnecessary model calls. The graph excludes documentation and JSON. Check relevant contracts directly. If Graphify is unavailable or incomplete, continue with targeted source searches.

After implementation and at sprint end, refresh from the root with `& $graphify extract . --code-only --no-dedup`. Reassign the executable path in a fresh shell. Preserve .graphifyignore exclusions for credentials, environments and generated dependencies. Keep graphify-out local. Do not enable semantic extraction, MCP or hooks.

## Build, Runtime & Hosting Invariants

- **Frontend builds on macOS (`:` in path):** Do not rely on `npm run build` when the parent path contains `:`. Run inside `frontend/`:
  `./node_modules/.bin/tsc --noEmit && ./node_modules/.bin/vite build && node interaction.test.mjs`
  Always rebuild `frontend/dist/` after editing `frontend/src/` or rebranding assets, and check compiled `dist/` for stale brand strings before committing.
- **Backend & colocated analyzer:** Always launch via `./run.sh` or `python -B start.py` from `backend/` (setting `PYTHONPATH` cleanly) so the colocated analyzer boots on `127.0.0.1:8001` before `api:app`. Keep `load_dotenv(..., override=False)` inside `backend/citetrace_mcp.py` `main()` rather than module import scope so `tests/test_deployment.py` stays isolated.
- **Supabase & Render continuity:** Do not rename internal PostgreSQL schema `rankmemory`, runtime role `rankmemory_app` (`backend/state/database.py` / Alembic migrations), or `"rankmemory-api.onrender.com"` in `citetrace_mcp.py` `allowed_hosts` unless deliberately provisioning a fresh Render service and database migration together.
- **Daemon cleanup:** After verifying remote production endpoints, stop local `./run.sh` background daemons cleanly unless the user asks to keep a local server running.
