"""Regression tests for pre-deploy QA fixes (CRIT-001, HIGH-001..004, MED-001..003)."""
import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import api
from services import quick_flow


class SecurityAndAccuracyRegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(api.app)

    def test_crit001_outcomes_blocked_in_production_for_external_domains(self) -> None:
        with patch.dict(os.environ, {"RM_ENV": "production", "RM_AUDIT_TOKEN": "topsecret"}):
            res = self.client.post(
                "/api/v1/quick/outcomes",
                json={
                    "url": "https://example.com/",
                    "tactic": "poisoned tactic",
                    "score_before": 90,
                    "score_after": 10,
                    "evidence": "fake",
                },
            )
            self.assertEqual(res.status_code, 403)

    def test_high004_keyword_stuffing_blocks_two_char_and_cyrillic_homoglyphs(self) -> None:
        self.assertFalse(quick_flow._avoid_keyword_stuffing("ai ai ai ai tools guide"))
        self.assertFalse(quick_flow._avoid_keyword_stuffing("b\u0435st b\u0435st best cloud guide"))
        self.assertTrue(quick_flow._avoid_keyword_stuffing("Fast cloud billing for in and to teams"))

    def test_med001_rejects_relative_canonical_and_second_meta_robots_noindex(self) -> None:
        rel_html = "<html lang='en'><head><link rel='canonical' href='relative/path'></head><body><h1>One</h1></body></html>"
        ev = quick_flow.evaluate_html_checks(rel_html, "https://example.com/")
        canon_chk = next(c for c in ev["checks"] if c["id"] == "canonical_url")
        self.assertFalse(canon_chk["passed"])

        multi_robots = (
            "<html lang='en'><head>"
            "<meta name='robots' content='index, follow'>"
            "<meta name='robots' content='noindex'>"
            "</head><body><h1>One</h1></body></html>"
        )
        ev2 = quick_flow.evaluate_html_checks(multi_robots, "https://example.com/")
        rob_chk = next(c for c in ev2["checks"] if c["id"] == "robots_presence")
        self.assertFalse(rob_chk["passed"])

    def test_high003_decode_clean_handles_partial_utf8_at_boundary(self) -> None:
        raw = ("abc" + "🚀").encode("utf-8")[:5]  # cuts in middle of 4-byte emoji
        decoded = quick_flow._decode_clean(raw, "utf-8", truncated=True)
        self.assertEqual(decoded, "abc")
        self.assertNotIn("\ufffd", decoded)


if __name__ == "__main__":
    unittest.main()
