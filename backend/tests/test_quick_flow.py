"""Unit tests for deterministic scoring, demo site live apply, Fix Pack polarity/guard, and byte-offset diffing."""
import asyncio
import difflib
import io
import json
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
import zipfile

from fastapi.testclient import TestClient
from hindsight_client import RecallResponse, RecallResult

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
            scan_resp = self.client.post("/api/v1/quick/scan", json={"url": "https://demo.citetrace.local"})
            self.assertEqual(scan_resp.status_code, 200)
            scan = scan_resp.json()
            self.assertEqual(scan["score"], 41)
            self.assertEqual(scan["failing_count"], 5)
            self.assertEqual(scan["mode"], "live")
            self.assertEqual(scan["memory"]["blocked_tactics"][0]["experiment_id"], "exp-002")

            pack_resp = self.client.post("/api/v1/quick/fix-pack", json={"url": "https://demo.citetrace.local"})
            self.assertEqual(pack_resp.status_code, 200)
            pack = pack_resp.json()
            self.assertEqual(pack["score_before"], 41)
            self.assertEqual(pack["score_after"], 88)
            self.assertEqual(pack["mode"], "live")

            rescan = self.client.post("/api/v1/quick/scan", json={"url": "https://demo.citetrace.local"}).json()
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


class MemoryPolarityAndDiffTests(unittest.TestCase):
    def setUp(self) -> None:
        if quick_flow.HISTORY_FILE.exists():
            quick_flow.HISTORY_FILE.unlink()
        self.client = TestClient(api.app)

    def tearDown(self) -> None:
        if quick_flow.HISTORY_FILE.exists():
            quick_flow.HISTORY_FILE.unlink()

    def test_negative_outcome_keeps_do_not_do_prefix_to_prompt_and_exp002_sorts_first(self) -> None:
        facts = [
            RecallResult(
                id="n1",
                text="Scanned navigation links cleanly",
                tags=["audit_observation", "synthetic"],
                metadata={"domain": "acme.example", "environment": "test"},
            ),
            RecallResult(
                id="n2",
                text="Generic negative outcome: stuffed keywords lowered score 70 to 52",
                tags=["optimization_outcome", "synthetic"],
                metadata={"domain": "acme.example", "experiment_id": "exp-009", "outcome": "negative", "environment": "test"},
            ),
            RecallResult(
                id="p1",
                text="Applied SEO Fix Pack successfully",
                tags=["optimization_outcome", "synthetic"],
                metadata={"domain": "acme.example", "experiment_id": "fix-deadbeef", "outcome": "positive", "environment": "test"},
            ),
            RecallResult(
                id="n0",
                text="exp-002: keyword repetition dropped ranking 18 to 25",
                tags=["optimization_outcome", "synthetic"],
                metadata={"domain": "acme.example", "experiment_id": "exp-002", "outcome": "negative", "environment": "test"},
            ),
        ]
        mock_client = MagicMock()
        mock_client.recall.return_value = RecallResponse(results=facts)
        with patch("memory.memory_service.get_hindsight_client", return_value=mock_client):
            mem = quick_flow.recall_hindsight_for_domain("acme.example")

        # exp-002 sorts first; all outcomes carry DO_NOT_DO / KNOWN_GOOD prefixes; neutral observations excluded from prompt.
        self.assertEqual(mem["blocked_tactics"][0]["experiment_id"], "exp-002")
        self.assertTrue(mem["recalled_memories"][0]["text"].startswith("DO_NOT_DO (failed before): "))
        self.assertTrue(any(p.startswith("KNOWN_GOOD: ") for p in mem["prompt_memories"]))
        self.assertFalse(any("navigation links" in p for p in mem["prompt_memories"]))
        for line in mem["prompt_memories"]:
            self.assertTrue(
                line.startswith("DO_NOT_DO (failed before): ") or line.startswith("KNOWN_GOOD: "),
                line,
            )

        captured_calls: list[tuple[str, dict]] = []

        async def _fake_generate(system, payload, **_kwargs):
            captured_calls.append((system, payload))
            return SimpleNamespace(
                parsed={
                    "title": "Acme Engineering Platform — Fast Reliable Cloud Tooling",
                    "meta_description": (
                        "Acme builds reliable developer workflows and cloud infrastructure tooling "
                        "for engineering teams operating production web apps."
                    ),
                },
                target=SimpleNamespace(provider="groq", model="openai/gpt-oss-120b"),
            )

        mock_llm = MagicMock()
        mock_llm.__aenter__ = AsyncMock(return_value=mock_llm)
        mock_llm.__aexit__ = AsyncMock(return_value=False)
        mock_llm.generate = AsyncMock(side_effect=_fake_generate)

        sample_html = "<html><head><title>Short</title></head><body><h1>Acme Cloud</h1><p>Developer tooling.</p></body></html>"
        with patch.object(quick_flow, "LLMService", return_value=mock_llm):
            asyncio.run(quick_flow._craft_seo_copy("acme.example", sample_html, {"title": "Short", "h1": ["Acme Cloud"]}, memory=mem))

        self.assertEqual(len(captured_calls), 1)
        sent_system, sent_payload = captured_calls[0]
        self.assertIn("DO_NOT_DO (failed before): exp-002", sent_system)
        self.assertIn("DO_NOT_DO (failed before): exp-002", "\n".join(sent_payload["hindsight_memories"]))
        self.assertFalse(any("navigation links" in m for m in sent_payload["hindsight_memories"]))

    def test_positive_log_mentioning_blocked_keyword_repetition_does_not_block(self) -> None:
        pos_facts = [
            RecallResult(
                id="fix-log-1",
                text="SEO Fix Pack applied (exp-002 safeguard: Blocked keyword_repetition; SEO score increase 70 -> 100)",
                tags=["optimization_outcome", "synthetic"],
                metadata={
                    "domain": "clean-pos.example",
                    "experiment_id": "fix-778899aa",
                    "outcome": "positive",
                    "environment": "test",
                },
            ),
            RecallResult(
                id="fix-log-2",
                text="fix-00112233 deterministic rescan score 63 -> 100. Memory note: Blocked keyword_repetition",
                tags=["optimization_outcome", "synthetic"],
                metadata={"domain": "clean-pos.example", "environment": "test"},
            ),
        ]
        mock_client = MagicMock()
        mock_client.recall.return_value = RecallResponse(results=pos_facts)
        with patch("memory.memory_service.get_hindsight_client", return_value=mock_client):
            mem = quick_flow.recall_hindsight_for_domain("clean-pos.example")

        self.assertEqual(mem["blocked_tactics"], [])
        self.assertEqual(len(mem["prompt_memories"]), 2)
        self.assertTrue(all(line.startswith("KNOWN_GOOD: ") for line in mem["prompt_memories"]))

    def test_generated_fix_with_blocked_tactic_regenerates_once_then_fails_loudly(self) -> None:
        mem = {
            "bank_id": "citetrace-test-blocked",
            "hindsight_live": True,
            "error": None,
            "recalled_memories": [
                {
                    "experiment_id": "exp-002",
                    "outcome": "negative",
                    "polarity": "negative",
                    "text": "DO_NOT_DO (failed before): exp-002 keyword repetition dropped position 18 to 25",
                }
            ],
            "prompt_memories": [
                "DO_NOT_DO (failed before): exp-002 keyword repetition dropped position 18 to 25",
            ],
            "blocked_tactics": [
                {
                    "tactic": "keyword_repetition",
                    "experiment_id": "exp-002",
                    "outcome": "negative",
                    "reason": "DO_NOT_DO (failed before): exp-002 keyword repetition dropped position 18 to 25",
                }
            ],
        }
        sample_html = "<html><head><title>Short</title></head><body><h1>Acme</h1><p>Reliable tooling platform.</p></body></html>"

        # Case 1: Model repeats keyword on attempt 1 -> regenerates once with blocked tactic -> passes on attempt 2.
        calls_1: list[tuple[str, dict]] = []

        async def _bad_then_good(system, payload, **_kwargs):
            calls_1.append((system, payload))
            if len(calls_1) == 1:
                return SimpleNamespace(
                    parsed={
                        "title": "Acme Cloud Cloud Cloud Platform Hosting Guide",
                        "meta_description": "Acme provides fast reliable tooling for web deployment pipelines across teams.",
                    },
                    target=SimpleNamespace(provider="groq", model="openai/gpt-oss-120b"),
                )
            return SimpleNamespace(
                parsed={
                    "title": "Acme Engineering Platform — Reliable Web Deployment Tools",
                    "meta_description": "Acme provides reliable tooling for web deployment pipelines across engineering teams.",
                },
                target=SimpleNamespace(provider="groq", model="openai/gpt-oss-120b"),
            )

        mock_llm_1 = MagicMock()
        mock_llm_1.__aenter__ = AsyncMock(return_value=mock_llm_1)
        mock_llm_1.__aexit__ = AsyncMock(return_value=False)
        mock_llm_1.generate = AsyncMock(side_effect=_bad_then_good)
        with patch.object(quick_flow, "LLMService", return_value=mock_llm_1):
            t, d, _ = asyncio.run(
                quick_flow._craft_seo_copy("acme.example", sample_html, {"title": "Short", "h1": ["Acme"]}, memory=mem)
            )
        self.assertEqual(len(calls_1), 2)
        self.assertIn("keyword_repetition", calls_1[1][0])
        self.assertEqual(t, "Acme Engineering Platform — Reliable Web Deployment Tools")
        self.assertTrue(quick_flow._avoid_keyword_stuffing(d))

        # Case 2: Both attempts violate blocked tactic -> fails loudly (HTTP 422 via API, no silent ship).
        async def _always_stuffed(system, payload, **_kwargs):
            return SimpleNamespace(
                parsed={
                    "title": "Cloud Cloud Cloud Cloud Cloud Deployment Guide",
                    "meta_description": "Cloud cloud cloud deployment guide for engineering teams.",
                },
                target=SimpleNamespace(provider="groq", model="openai/gpt-oss-120b"),
            )

        mock_llm_2 = MagicMock()
        mock_llm_2.__aenter__ = AsyncMock(return_value=mock_llm_2)
        mock_llm_2.__aexit__ = AsyncMock(return_value=False)
        mock_llm_2.generate = AsyncMock(side_effect=_always_stuffed)
        with (
            patch.object(quick_flow, "_ssrf_safe_fetch_html", return_value=(sample_html, 200, None, "https://acme.example/", True, True)),
            patch.object(quick_flow, "analyzer_audit", return_value=None),
            patch.object(quick_flow, "recall_hindsight_for_domain", return_value=mem),
            patch.object(quick_flow, "LLMService", return_value=mock_llm_2),
        ):
            res = self.client.post("/api/v1/quick/fix-pack", json={"url": "https://acme.example/"})
        self.assertEqual(res.status_code, 422)
        body = res.json()
        self.assertEqual(body["error_code"], "blocked_tactic_violation")
        self.assertIn("keyword_repetition", body["error"])

    def test_byte_offset_patching_keeps_untouched_html_identical_and_minimizes_diff(self) -> None:
        filler = "\n".join(
            f"    <div class='row' data-idx='{i}'><span class='lbl'>Feature &amp; Metric #{i}</span></div>"
            for i in range(1, 1500)
        )
        sample_html = (
            "<!DOCTYPE html>\n"
            "<html lang='en'>\n"
            "<head>\n"
            "  <meta charset='utf-8'/>\n"
            "  <meta name='viewport' content='width=device-width, initial-scale=1'/>\n"
            "  <link rel='canonical' href='https://sample.example/'/>\n"
            "  <meta property='og:title' content='Sample Corp Official Overview — Verified Engineering Platform'/>\n"
            "  <meta property='og:description' content='Sample Corp offers developer APIs, documentation, and cloud telemetry for teams.'/>\n"
            "  <meta name='twitter:card' content='summary_large_image'/>\n"
            "  <meta name='author' content='Sample Corp'/>\n"
            "  <meta property='og:site_name' content='Sample Corp'/>\n"
            "  <meta name='robots' content='index, follow'/>\n"
            '  <script type="application/ld+json">{"@context":"https://schema.org","@type":"WebSite","name":"Sample Corp","url":"https://sample.example/"}</script>\n'
            "  <title>Short</title>\n"
            "</head>\n"
            "<body>\n"
            "  <main>\n"
            "    <h1>Sample Corp Developer Telemetry &amp; Cloud APIs</h1>\n"
            "    <img src='https://sample.example/assets/architecture-diagram.png'/>\n"
            f"{filler}\n"
            "  </main>\n"
            "</body>\n"
            "</html>\n"
        )
        sample_3_fixes = sample_html.replace(
            '  <script type="application/ld+json">{"@context":"https://schema.org","@type":"WebSite","name":"Sample Corp","url":"https://sample.example/"}</script>\n',
            "",
        ).replace(
            "  <meta name='robots' content='index, follow'/>\n",
            "  <meta name='description' content='Sample Corp provides developer APIs, structured metrics, and reliable engineering telemetry for production teams.'/>\n  <meta name='robots' content='index, follow'/>\n",
        )
        eval_3 = quick_flow.evaluate_html_checks(
            sample_3_fixes, "https://sample.example/", robots_ok=True, sitemap_ok=True
        )
        self.assertEqual([c["id"] for c in eval_3["checks"] if not c["passed"]], ["title_length", "json_ld_schema", "image_alt_text"])

        patched_html, changes = quick_flow.apply_seo_patches(
            sample_3_fixes,
            "https://sample.example/",
            "sample.example",
            new_title="Sample Corp Official Overview — Cloud Telemetry Platform",
            new_desc="Sample Corp provides developer APIs, structured metrics, and reliable engineering telemetry for production teams.",
            checks_before=eval_3["checks"],
        )
        self.assertEqual(len(changes), 3)

        diff_lines = [
            line
            for line in difflib.unified_diff(sample_3_fixes.splitlines(), patched_html.splitlines(), n=0)
            if line[:1] in ("+", "-") and not line.startswith(("+++", "---"))
        ]
        # 3 tag fixes (1 replaced title + 1 added json-ld + 1 replaced img) must produce ~5 diff lines, not thousands.
        self.assertLessEqual(len(diff_lines), 8, f"Unexpectedly large diff ({len(diff_lines)} lines): {diff_lines}")
        # Untouched filler body stays byte-identical (still single-quoted attributes!).
        self.assertIn("<div class='row' data-idx='1499'><span class='lbl'>Feature &amp; Metric #1499</span></div>", patched_html)

        after_eval = quick_flow.evaluate_html_checks(
            patched_html, "https://sample.example/", robots_ok=True, sitemap_ok=True
        )
        self.assertEqual(after_eval["score"], 100)
        self.assertEqual(after_eval["failing_count"], 0)


if __name__ == "__main__":
    unittest.main()
