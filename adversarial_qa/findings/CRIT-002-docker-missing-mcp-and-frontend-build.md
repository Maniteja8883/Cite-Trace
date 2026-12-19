# CRIT-002 — Production Container Build Missing `mcp` Package & Built Frontend

- **Severity:** Critical
- **Certainty:** `[Certain]`
- **Component:** [`Dockerfile`](../../Dockerfile), [`backend/requirements.txt`](../../backend/requirements.txt), [`backend/api.py`](../../backend/api.py)

## Reproduction Steps
1. Inspect `Dockerfile` lines 11–20 and `backend/requirements.txt`.
2. Trace `backend/start.py` -> `uvicorn api:app` importing `from rankmemory_mcp import create_server`.

## Expected Result
Building `Dockerfile` cleanly installs all runtime dependencies (including `mcp==1.30.0` imported by `api.py`) and builds/copies `frontend/dist/` so Render serves the React application and `/mcp` HTTP endpoint.

## Actual Result
1. `backend/requirements.txt` omits `mcp==1.30.0` (which only exists in `backend/requirements-mcp.txt`). `Dockerfile` runs `pip install -r backend/requirements.txt -r analyzer/requirements.txt`, guaranteeing `ModuleNotFoundError: No module named 'mcp'` at startup on Render.
2. `Dockerfile` only copies legacy `frontend/preview.html`, `frontend/preview.js`, `frontend/learning.json`, and `frontend/learning-initial.json`. It neither builds nor copies `frontend/dist/`, so `GET /` falls back to JSON `{"status": "api_only", "message": "Run vite build in frontend/ to generate dist/."}`.
