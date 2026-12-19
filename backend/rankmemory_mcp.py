"""Universal cross-platform RankMemory MCP server for Claude Desktop, Cursor, and Band AI Desktop."""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
from pathlib import Path
import sys

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from dotenv import load_dotenv

from services import quick_flow  # noqa: E402


def _default_api() -> str:
    return os.environ.get("RANKMEMORY_API_URL", "http://127.0.0.1:8000").rstrip("/")


class QuickBridge:
    """Calls the running RankMemory FastAPI server when up, or quick_flow locally in-process."""

    def __init__(self, api_url: str | None = None) -> None:
        self.api_url = (api_url or _default_api()).rstrip("/")

    async def _post(self, path: str, body: dict | None = None) -> dict | None:
        try:
            async with httpx.AsyncClient(trust_env=False, timeout=45.0) as client:
                resp = await client.post(f"{self.api_url}{path}", json=body)
                data = resp.json()
        except httpx.RequestError:
            return None
        if resp.status_code >= 400:
            msg = data.get("error") or data.get("error_code") or f"HTTP {resp.status_code}"
            raise ValueError(str(msg))
        return data

    async def _get(self, path: str, params: dict | None = None) -> dict | None:
        try:
            async with httpx.AsyncClient(trust_env=False, timeout=20.0) as client:
                resp = await client.get(f"{self.api_url}{path}", params=params)
                data = resp.json()
        except httpx.RequestError:
            return None
        if resp.status_code >= 400:
            msg = data.get("error") or data.get("error_code") or f"HTTP {resp.status_code}"
            raise ValueError(str(msg))
        return data

    @staticmethod
    def _validate_url(url: str) -> str:
        cleaned = (url or "").strip()
        if not cleaned or len(cleaned) > 500:
            raise ValueError("URL must be between 1 and 500 characters.")
        return cleaned

    async def scan(self, url: str) -> dict:
        cleaned = self._validate_url(url)
        remote = await self._post("/api/v1/quick/scan", {"url": cleaned})
        if remote is not None:
            return remote
        res = await asyncio.to_thread(self._scan_sync, cleaned)
        return res

    @staticmethod
    def _scan_sync(cleaned: str) -> dict:
        res = asyncio.run(quick_flow.scan_target(cleaned))
        res.pop("_html", None)
        res.pop("_robots_ok", None)
        res.pop("_sitemap_ok", None)
        res.pop("_robots_txt", None)
        res.pop("_llms_txt", None)
        res["history"] = quick_flow.get_history()
        return res

    async def fix_pack(self, url: str) -> dict:
        cleaned = self._validate_url(url)
        remote = await self._post("/api/v1/quick/fix-pack", {"url": cleaned})
        if remote is not None:
            return remote
        return await asyncio.to_thread(lambda: asyncio.run(quick_flow.generate_fix_pack(cleaned)))

    async def reset_demo(self) -> dict:
        remote = await self._post("/api/v1/quick/demo-site/reset")
        if remote is not None:
            return remote
        def _reset() -> dict:
            html_text = quick_flow.reset_demo_html()
            ev = quick_flow.evaluate_html_checks(html_text, quick_flow.DEMO_URL, robots_ok=True, sitemap_ok=False)
            return {"status": "reset", "url": quick_flow.DEMO_URL, "score": ev["score"], "failing_count": ev["failing_count"]}
        return await asyncio.to_thread(_reset)

    async def recall(self, domain: str) -> dict:
        return await asyncio.to_thread(quick_flow.recall_hindsight_for_domain, domain)

    async def history(self, domain: str | None = None) -> dict:
        params = {"domain": domain} if domain else None
        remote = await self._get("/api/v1/quick/history", params=params)
        if remote is not None:
            return remote
        return {"events": await asyncio.to_thread(quick_flow.get_history, domain)}


def create_server(
    bridge: QuickBridge | None = None,
    *,
    streamable_http_path: str = "/",
    stateless_http: bool = False,
) -> FastMCP:
    adapter = bridge or QuickBridge()
    allowed_hosts = ["127.0.0.1:*", "localhost:*", "[::1]:*", "rankmemory-api.onrender.com", "*.onrender.com", "testserver"]
    render_host = (os.environ.get("RENDER_EXTERNAL_HOSTNAME") or "").strip()
    if render_host and render_host not in allowed_hosts:
        allowed_hosts.append(render_host)
    extra_hosts = os.environ.get("RANKMEMORY_MCP_ALLOWED_HOSTS", "")
    for item in extra_hosts.split(","):
        cleaned = item.strip()
        if cleaned and cleaned not in allowed_hosts:
            allowed_hosts.append(cleaned)
    transport_sec = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=allowed_hosts,
    )
    app = FastMCP(
        "RankMemory",
        streamable_http_path=streamable_http_path,
        stateless_http=stateless_http,
        transport_security=transport_sec,
    )
    read_hint = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=True)
    write_hint = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=True)

    @app.tool(annotations=read_hint)
    async def scan_url(url: str = "https://demo.rankmemory.local") -> str:
        """Scan any public HTTPS URL (or 'https://demo.rankmemory.local') with deterministic SEO checks and Hindsight recall."""
        data = await adapter.scan(url)
        compact = {
            "url": data.get("url"),
            "domain": data.get("domain"),
            "mode": data.get("mode"),
            "score": data.get("score"),
            "max_score": data.get("max_score"),
            "failing_count": data.get("failing_count"),
            "ai_citation_score": data.get("ai_citation_score"),
            "ai_citation_failing_checks": [c for c in data.get("ai_citation_checks", []) if not c.get("passed")],
            "ai_citation_visibility": data.get("ai_citation_visibility"),
            "fetch_notice": data.get("fetch_notice"),
            "failing_checks": [c for c in data.get("checks", []) if not c.get("passed")],
            "blocked_tactics": (data.get("memory") or {}).get("blocked_tactics", []),
            "hindsight_live": (data.get("memory") or {}).get("hindsight_live"),
        }
        return json.dumps(compact, indent=2)

    @app.tool(annotations=write_hint)
    async def generate_fix_pack(url: str = "https://demo.rankmemory.local") -> str:
        """Generate a Hindsight-guarded Fix Pack (applies live on demo site; simulated staging copy + zip on external sites)."""
        data = await adapter.fix_pack(url)
        compact = {
            "fix_pack_id": data.get("fix_pack_id"),
            "url": data.get("url"),
            "mode": data.get("mode"),
            "disclaimer": data.get("disclaimer"),
            "score_before": data.get("score_before"),
            "score_after": data.get("score_after"),
            "score_delta": data.get("score_delta"),
            "ai_citation_score_before": data.get("ai_citation_score_before"),
            "ai_citation_score_after": data.get("ai_citation_score_after"),
            "ai_citation_score_delta": data.get("ai_citation_score_delta"),
            "blocked_tactics": data.get("blocked_tactics"),
            "changes": data.get("changes"),
            "download_url": data.get("download_url"),
            "hindsight_synced": data.get("hindsight_synced"),
        }
        return json.dumps(compact, indent=2)

    @app.tool(annotations=read_hint)
    async def recall_seo_memory(domain: str = "demo.rankmemory.local") -> str:
        """Recall past optimization experiments and blocked tactics (e.g., exp-002 keyword stuffing) from Hindsight."""
        data = await adapter.recall(domain)
        return json.dumps(data, indent=2)

    @app.tool(annotations=read_hint)
    async def get_fix_history(domain: str | None = None) -> str:
        """List logged SEO optimization events with score_before, score_after, mode, and timestamp."""
        data = await adapter.history(domain)
        return json.dumps(data, indent=2)

    @app.tool(annotations=write_hint)
    async def reset_demo_site() -> str:
        """Reset the owned NovaDeploy demo site back to its initial 41/100 score with 5 planted SEO faults."""
        data = await adapter.reset_demo()
        return json.dumps(data, indent=2)

    return app


def main() -> None:
    logging.disable(logging.CRITICAL)
    load_dotenv(BACKEND_DIR / ".env", override=False)
    parser = argparse.ArgumentParser(description="Universal RankMemory MCP Server")
    parser.add_argument("--api", default=_default_api(), help="Running RankMemory API base URL")
    parser.add_argument(
        "--transport",
        choices=("stdio", "streamable-http", "sse"),
        default="stdio",
        help="MCP transport mode",
    )
    parser.add_argument("--host", default="127.0.0.1", help="HTTP/SSE bind host")
    parser.add_argument("--port", type=int, default=8001, help="HTTP/SSE bind port")
    args = parser.parse_args()
    srv = create_server(QuickBridge(args.api))
    if args.transport != "stdio":
        srv.settings.host = args.host
        srv.settings.port = args.port
    srv.run(transport=args.transport)


if __name__ == "__main__":
    main()
