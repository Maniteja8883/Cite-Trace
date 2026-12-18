"""Stdio MCP handshake and tool tests for the universal cross-platform RankMemory MCP server."""
import json
from pathlib import Path
import sys
import unittest

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class UniversalMcpTests(unittest.IsolatedAsyncioTestCase):
    async def test_stdio_handshake_lists_five_tools_and_runs_demo_scan(self) -> None:
        mcp_script = Path(__file__).resolve().parents[1] / "rankmemory_mcp.py"
        params = StdioServerParameters(
            command=sys.executable,
            args=[str(mcp_script), "--api", "http://127.0.0.1:59999"],
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as client:
                init = await client.initialize()
                self.assertEqual(init.serverInfo.name, "RankMemory")
                listing = await client.list_tools()
                names = {t.name for t in listing.tools}
                self.assertEqual(
                    names,
                    {"scan_url", "generate_fix_pack", "recall_seo_memory", "get_fix_history", "reset_demo_site"},
                )
                reset_res = await client.call_tool("reset_demo_site", {})
                reset_data = json.loads(reset_res.content[0].text)
                self.assertEqual(reset_data["score"], 41)

                scan_res = await client.call_tool("scan_url", {"url": "https://demo.rankmemory.local"})
                scan_data = json.loads(scan_res.content[0].text)
                self.assertEqual(scan_data["score"], 41)
                self.assertEqual(scan_data["blocked_tactics"][0]["experiment_id"], "exp-002")

                for bad_url in ("", "not a url :::", "https://example.com/" + "a" * 600):
                    err_res = await client.call_tool("scan_url", {"url": bad_url})
                    self.assertTrue(getattr(err_res, "isError", False))


if __name__ == "__main__":
    unittest.main()
