"""Unit tests for deterministic scoring, demo site live apply, external simulated Fix Pack zip, and exp-002 guard."""
import io
import json
import unittest
from unittest.mock import patch
import zipfile

from fastapi.testclient import TestClient

import api
from services import quick_flow


class QuickFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        quick_flow.reset_demo_html()
        if quick_flow.HISTORY_FILE.exists():
            quick_flow.HISTORY_FILE.unlink()
        self.client = TestClient(api.app)

    def tearDown(self) -> None:
        quick_flow.reset_demo_html()
        if quick_flow.HISTORY_FILE.exists():
            quick_flow.HISTORY_FILE.unlink()

    def test_demo_site_starts_at_41_and_jumps_to_88_with_exp002_block(self) -> None:
        with patch.object(
            quick_flow,
            "recall_hindsight_for_domain",
            return_value={
                "bank_id": "rm-v2-test-demo",
                "hindsight_live": True,
                "error": None,
                "recalled_memories": [{"experiment_id": "exp-002", "outcome": "negative", "text": "keyword stuffing dropped rank"}],
                "blocked_tactics": [{"tactic": "keyword_repetition", "experiment_id": "exp-002", "outcome": "negative", "reason": "Blocked via exp-002"}],
            },
        ), patch.object(quick_flow, "_record_fix_to_hindsight", return_value=True):
            scan_resp = self.client.post("/api/v1/quick/scan", json={"url": "https://demo.rankmemory.local"})
            self.assertEqual(scan_resp.status_code, 200)
            scan = scan_resp.json()
            self.assertEqual(scan["score"], 41)
            self.assertEqual(scan["failing_count"], 5)
            self.assertEqual(scan["mode"], "live")
            self.assertEqual(scan["memory"]["blocked_tactics"][0]["experiment_id"], "exp-002")

            pack_resp = self.client.post("/api/v1/quick/fix-pack", json={"url": "https://demo.rankmemory.local"})
            self.assertEqual(pack_resp.status_code, 200)
            pack = pack_resp.json()
            self.assertEqual(pack["score_before"], 41)
            self.assertEqual(pack["score_after"], 88)
            self.assertEqual(pack["mode"], "live")

            rescan = self.client.post("/api/v1/quick/scan", json={"url": "https://demo.rankmemory.local"}).json()
            self.assertEqual(rescan["score"], 88)

            zip_resp = self.client.get(pack["download_url"])
            self.assertEqual(zip_resp.status_code, 200)
            with zipfile.ZipFile(io.BytesIO(zip_resp.content)) as zf:
                names = set(zf.namelist())
                self.assertTrue({"index.patched.html", "CHANGES.md", "rescan-report.json"} <= names)
                changes_md = zf.read("CHANGES.md").decode("utf-8")
                self.assertIn("exp-002", changes_md)
                report_json = json.loads(zf.read("rescan-report.json"))
                self.assertEqual(report_json["score_after"], 88)

    def test_external_site_simulated_and_never_fails_silently_on_fetch_error(self) -> None:
        with patch.object(
            quick_flow,
            "_ssrf_safe_fetch_html",
            side_effect=RuntimeError("Simulated 403 challenge"),
        ), patch.object(
            quick_flow,
            "analyzer_audit",
            side_effect=RuntimeError("Blocked"),
        ), patch.object(
            quick_flow,
            "recall_hindsight_for_domain",
            return_value={
                "bank_id": "rm-v2-test-ext",
                "hindsight_live": False,
                "error": None,
                "recalled_memories": [],
                "blocked_tactics": [{"tactic": "keyword_repetition", "experiment_id": "exp-002", "outcome": "negative", "reason": "Blocked"}],
            },
        ), patch.object(quick_flow, "_record_fix_to_hindsight", return_value=False):
            scan = self.client.post("/api/v1/quick/scan", json={"url": "https://example.com"}).json()
            self.assertEqual(scan["mode"], "simulated")
            self.assertIn("Simulated 403 challenge", scan["fetch_notice"])

            pack = self.client.post("/api/v1/quick/fix-pack", json={"url": "https://example.com"}).json()
            self.assertEqual(pack["mode"], "simulated")
            self.assertIn("Simulated on staging copy", pack["disclaimer"])
            self.assertGreater(pack["score_after"], pack["score_before"])
            self.assertEqual(len(pack["history"]), 1)
            self.assertEqual(pack["history"][0]["domain"], "example.com")


if __name__ == "__main__":
    unittest.main()
