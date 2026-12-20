"""Zero-login quick scan, Fix Pack generation, demo site, and history endpoints."""
from __future__ import annotations

import asyncio

from pathlib import Path
import os
import re
import secrets
import sys

from fastapi import APIRouter, Header, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from services import quick_flow

router = APIRouter(tags=["quick"])


class UrlInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    url: str = Field(min_length=1, max_length=500)


@router.get("/api/v1/quick/mcp-config")
def mcp_config(request: Request):
    backend_dir = Path(__file__).resolve().parents[1]
    script_path = str(backend_dir / "citetrace_mcp.py")
    mac_py = str(backend_dir / ".venv" / "bin" / "python")
    win_py = str(backend_dir / ".venv" / "Scripts" / "python.exe").replace("/", "\\")
    win_script = script_path.replace("/", "\\")
    is_win = sys.platform == "win32"
    active_cmd = win_py if is_win else mac_py
    active_script = win_script if is_win else script_path
    base_origin = str(request.base_url).rstrip("/")
    fwd_proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if fwd_proto == "https" and base_origin.startswith("http://"):
        base_origin = "https://" + base_origin[len("http://"):]
    api_target = base_origin if base_origin else "http://127.0.0.1:8000"
    universal = {
        "mcpServers": {
            "citetrace": {
                "command": active_cmd,
                "args": [active_script, "--api", api_target],
            }
        }
    }
    return {
        "server_name": "citetrace",
        "http_mcp_url": f"{api_target}/mcp",
        "tools": [
            "scan_url",
            "generate_fix_pack",
            "recall_seo_memory",
            "get_fix_history",
            "reset_demo_site",
        ],
        "universal_config": universal,
        "macos_config": {
            "mcpServers": {
                "citetrace": {
                    "command": mac_py,
                    "args": [script_path, "--api", api_target],
                }
            }
        },
        "windows_config": {
            "mcpServers": {
                "citetrace": {
                    "command": win_py,
                    "args": [win_script, "--api", api_target],
                }
            }
        },
    }


@router.get("/demo-site", response_class=HTMLResponse, include_in_schema=False)
def serve_demo_site():
    return HTMLResponse(quick_flow.get_demo_html(), headers={"Cache-Control": "no-store"})


@router.get("/demo-site/sitemap.xml", include_in_schema=False)
def serve_demo_sitemap():
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        "  <url><loc>https://demo.citetrace.local/</loc></url>\n"
        "</urlset>\n"
    )
    return Response(content=xml, media_type="application/xml")


@router.post("/api/v1/quick/demo-site/reset")
def reset_demo_site():
    html_text = quick_flow.reset_demo_html()
    evaluated = quick_flow.evaluate_html_checks(html_text, quick_flow.DEMO_URL, robots_ok=True, sitemap_ok=False)
    return {
        "status": "reset",
        "url": quick_flow.DEMO_URL,
        "score": evaluated["score"],
        "failing_count": evaluated["failing_count"],
    }


@router.post("/api/v1/quick/seed-hindsight")
async def seed_hindsight():
    return await asyncio.to_thread(quick_flow.ensure_hindsight_seeded)


@router.post("/api/v1/quick/scan")
async def quick_scan(body: UrlInput):
    try:
        result = await quick_flow.scan_target(body.url)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    result.pop("_html", None)
    result.pop("_robots_ok", None)
    result.pop("_sitemap_ok", None)
    result.pop("_robots_txt", None)
    result.pop("_llms_txt", None)
    result["history"] = quick_flow.get_history()
    return result


@router.post("/api/v1/quick/fix-pack")
async def quick_fix_pack(body: UrlInput):
    try:
        return await quick_flow.generate_fix_pack(body.url)
    except quick_flow.BlockedTacticViolationError as exc:
        return JSONResponse({"error": str(exc), "error_code": "blocked_tactic_violation"}, status_code=422)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)


@router.get("/api/v1/quick/fix-packs/{pack_id}.zip")
def download_fix_pack(pack_id: str):
    built = quick_flow.build_fix_pack_zip(pack_id)
    if built is None:
        return JSONResponse({"error": "Fix pack not found"}, status_code=404)
    payload, filename = built
    return Response(
        content=payload,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/api/v1/quick/history")
def quick_history(domain: str | None = None):
    return {"events": quick_flow.get_history(domain)}


class OutcomeInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    url: str = Field(min_length=1, max_length=500)
    tactic: str = Field(min_length=1, max_length=120)
    score_before: int = Field(ge=0, le=100)
    score_after: int = Field(ge=0, le=100)
    evidence: str = Field(min_length=1, max_length=300)


@router.post("/api/v1/quick/outcomes")
async def record_outcome(
    body: OutcomeInput,
    x_citetrace_admin: str | None = Header(default=None),
):
    is_dev = os.getenv("RM_ENV") == "development"
    expected_token = (os.getenv("RM_AUDIT_TOKEN") or "").strip()
    has_admin = bool(expected_token and x_citetrace_admin and secrets.compare_digest(x_citetrace_admin, expected_token))
    if not is_dev and not has_admin and not quick_flow.is_demo_target(body.url):
        return JSONResponse(
            {"error": "Admin authentication is required to record outcomes for external production domains."},
            status_code=403,
        )
    clean_tactic = re.sub(r"[\r\n\x00]+", " ", body.tactic).strip()
    clean_evidence = re.sub(r"[\r\n\x00]+", " ", body.evidence).strip()
    try:
        return await asyncio.to_thread(
            quick_flow.record_negative_outcome,
            body.url,
            clean_tactic,
            body.score_before,
            body.score_after,
            clean_evidence,
        )
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
