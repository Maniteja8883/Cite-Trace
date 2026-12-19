"""Adversarial QA Part 1: Deterministic SEO + AI Citation Scorer Accuracy, Boundaries & Truncation."""
import asyncio
from html.parser import HTMLParser
import json
import os
import pathlib
import re
import sys
import time
from urllib.parse import urljoin, urlsplit

BACKEND = pathlib.Path(__file__).resolve().parents[2] / "backend"
sys.path.insert(0, str(BACKEND))
from dotenv import load_dotenv
load_dotenv(BACKEND / ".env", override=False)

from services import quick_flow  # noqa: E402


class RefHtmlParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_title = False
        self.in_h1 = False
        self.in_ld = False
        self.titles = []
        self.current_title = []
        self.h1s = []
        self.current_h1 = []
        self.html_lang = ""
        self.metas = []
        self.canonicals = []
        self.imgs = []
        self.ld_blocks = []
        self.current_ld = []

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        d = {k.lower(): (v or "") for k, v in attrs}
        if t == "html" and not self.html_lang:
            self.html_lang = d.get("lang", "").strip()
        elif t == "title":
            self.in_title = True
            self.current_title = []
        elif t == "h1":
            self.in_h1 = True
            self.current_h1 = []
        elif t == "meta":
            self.metas.append(d)
        elif t == "link":
            rels = d.get("rel", "").lower().split()
            if "canonical" in rels:
                self.canonicals.append(d.get("href", "").strip())
        elif t == "img":
            self.imgs.append(d)
        elif t == "script" and d.get("type", "").lower().strip() == "application/ld+json":
            self.in_ld = True
            self.current_ld = []

    def handle_endtag(self, tag):
        t = tag.lower()
        if t == "title" and self.in_title:
            self.in_title = False
            self.titles.append(" ".join("".join(self.current_title).split()))
        elif t == "h1" and self.in_h1:
            self.in_h1 = False
            val = " ".join("".join(self.current_h1).split())
            if val:
                self.h1s.append(val)
        elif t == "script" and self.in_ld:
            self.in_ld = False
            self.ld_blocks.append("".join(self.current_ld).strip())

    def handle_data(self, data):
        if self.in_title:
            self.current_title.append(data)
        if self.in_h1:
            self.current_h1.append(data)
        if self.in_ld:
            self.current_ld.append(data)


def ref_evaluate(html_text: str, *, robots_ok=True, sitemap_ok=False) -> dict[str, bool]:
    p = RefHtmlParser()
    p.feed(html_text)
    p.close()

    def m(attr, val):
        for tag in p.metas:
            if tag.get(attr, "").lower() == val.lower() and tag.get("content", "").strip():
                return tag["content"].strip()
        return ""

    title = p.titles[0] if p.titles else ""
    desc = m("name", "description")
    og_t = m("property", "og:title")
    og_d = m("property", "og:description")
    tw = m("name", "twitter:card") or m("property", "twitter:card") or m("name", "twitter:title") or m("property", "twitter:title")

    imgs_visible = [
        i for i in p.imgs
        if "display:none" not in i.get("style", "").replace(" ", "").lower()
        and not (i.get("width") == "1" and i.get("height") == "1")
    ]
    missing_alt = sum(1 for i in imgs_visible if not i.get("alt", "").strip())

    has_ld = False
    for blk in p.ld_blocks:
        try:
            doc = json.loads(blk.removeprefix("<!--").removesuffix("-->"))
            stack = [doc]
            while stack:
                n = stack.pop()
                if isinstance(n, list):
                    stack.extend(n)
                elif isinstance(n, dict):
                    if "@type" in n or "@context" in n:
                        has_ld = True
                    stack.extend(n.values())
        except Exception:
            pass

    meta_robots = m("name", "robots").lower()
    return {
        "meta_description": 70 <= len(desc) <= 165,
        "title_length": 50 <= len(title) <= 60,
        "json_ld_schema": has_ld,
        "image_alt_text": missing_alt == 0,
        "sitemap_presence": bool(sitemap_ok),
        "single_h1": len(p.h1s) == 1,
        "og_twitter_tags": bool(og_t and og_d and tw),
        "canonical_url": bool(p.canonicals and p.canonicals[0]),
        "mobile_viewport": bool(m("name", "viewport")),
        "html_lang": bool(p.html_lang),
        "robots_presence": bool(robots_ok and "noindex" not in meta_robots),
    }


BOUNDARY_HTMLS = {
    "empty": "",
    "whitespace_only": "   \n\t   ",
    "no_head_no_title": "<html><body><h1>Only Heading</h1><p>Body copy</p></body></html>",
    "empty_head": "<html lang='en'><head></head><body><h1>Hello</h1></body></html>",
    "dup_titles_second_bad": "<html lang='en'><head><title>" + ("A" * 55) + "</title><title>Short</title></head><body><h1>One</h1></body></html>",
    "title_50_exact": "<html lang='en'><head><title>" + ("T" * 50) + "</title></head><body><h1>H</h1></body></html>",
    "title_60_exact": "<html lang='en'><head><title>" + ("T" * 60) + "</title></head><body><h1>H</h1></body></html>",
    "title_61_exact": "<html lang='en'><head><title>" + ("T" * 61) + "</title></head><body><h1>H</h1></body></html>",
    "desc_69": "<html lang='en'><head><meta name='description' content='" + ("D" * 69) + "'></head><body><h1>H</h1></body></html>",
    "desc_70": "<html lang='en'><head><meta name='description' content='" + ("D" * 70) + "'></head><body><h1>H</h1></body></html>",
    "desc_165": "<html lang='en'><head><meta name='description' content='" + ("D" * 165) + "'></head><body><h1>H</h1></body></html>",
    "desc_166": "<html lang='en'><head><meta name='description' content='" + ("D" * 166) + "'></head><body><h1>H</h1></body></html>",
    "multi_h1_empty_h1": "<html><body><h1></h1><h1>First</h1><h1>Second</h1></body></html>",
    "relative_canonical_bad": "<html lang='en'><head><link rel='canonical' href='relative/path'></head><body><h1>H</h1></body></html>",
    "malformed_unclosed": "<html lang=en><head><title>" + ("M" * 55) + "<body><h1>Hi<img src=a.png><script type='application/ld+json'>{bad json}</script>",
    "duplicate_meta_robots_conflict": "<html lang='en'><head><meta name='robots' content='index, follow'><meta name='robots' content='noindex'></head><body><h1>H</h1></body></html>",
    "non_html_pdf": "%PDF-1.7\n1 0 obj\n<< /Type /Catalog >>\nendobj",
    "non_html_json": '{"status":"ok","items":[1,2,3]}',
    "svg_or_img_bytes": "\x89PNG\r\n\x1a\n...",
}

# Synthetic >1.5MB and >2MB pages
BIG_1_5MB = "<html lang='en'><head><title>" + ("B" * 55) + "</title></head><body><h1>Big</h1>" + ("<p>word </p>" * 180000) + "<img src='late.png'></body></html>"
BIG_2_5MB_LATE_IMG = "<html lang='en'><head><title>" + ("B" * 55) + "</title></head><body><h1>Huge</h1>" + ("<p>word </p>" * 300000) + "<img src='beyond2mb.png'></body></html>"

LIVE_URLS = [
    "https://www.bms.com/in",
    "https://docs.python.org/3/library/json.html",
    "https://excalidraw.com",
    "https://berkshirehathaway.com/",
    "https://paulgraham.com/",
    "https://example.com/",
    "https://httpbin.org/status/404",
    "https://httpbin.org/status/500",
    "https://httpbin.org/redirect/3",
    "https://httpbin.org/json",
    "https://httpbin.org/image/png",
    "https://www.w3.org/WAI/ER/tests/xhtml/testfiles/resources/pdf/dummy.pdf",
]


async def main():
    report = {"boundary_mismatches": [], "boundary_findings": [], "determinism": [], "live_scans": [], "utf8_chunk_split": None}

    for name, html_text in BOUNDARY_HTMLS.items():
        agent = quick_flow.evaluate_html_checks(html_text, f"https://test.local/{name}")
        ref = ref_evaluate(html_text)
        mismatches = []
        for c in agent["checks"]:
            if c["passed"] != ref[c["id"]]:
                mismatches.append({"rule": c["id"], "agent": c["passed"], "ref": ref[c["id"]], "obs": c["observed"]})
        if mismatches:
            report["boundary_mismatches"].append({"case": name, "mismatches": mismatches})
        if name == "duplicate_meta_robots_conflict":
            # Observe if second meta[name=robots] content='noindex' was ignored
            r_chk = next(c for c in agent["checks"] if c["id"] == "robots_presence")
            report["boundary_findings"].append({"case": name, "robots_passed": r_chk["passed"], "observed": r_chk["observed"]})
        if name == "relative_canonical_bad":
            c_chk = next(c for c in agent["checks"] if c["id"] == "canonical_url")
            report["boundary_findings"].append({"case": name, "canonical_passed": c_chk["passed"], "observed": c_chk["observed"]})

    # Determinism across 5 runs
    baseline = json.dumps(quick_flow.evaluate_html_checks(BOUNDARY_HTMLS["malformed_unclosed"], "https://det.local"), sort_keys=True)
    det_ok = all(
        json.dumps(quick_flow.evaluate_html_checks(BOUNDARY_HTMLS["malformed_unclosed"], "https://det.local"), sort_keys=True) == baseline
        for _ in range(5)
    )
    report["determinism"].append({"case": "malformed_unclosed_5_runs", "identical": det_ok})

    # Size & 2MB truncation test
    ev_15 = quick_flow.evaluate_html_checks(BIG_1_5MB, "https://big.local")
    img_15 = next(c for c in ev_15["checks"] if c["id"] == "image_alt_text")
    # Simulate 2MB read truncation on BIG_2_5MB_LATE_IMG
    trunc_2mb = BIG_2_5MB_LATE_IMG.encode("utf-8")[: 2 * 1024 * 1024].decode("utf-8", errors="replace")
    ev_25 = quick_flow.evaluate_html_checks(trunc_2mb, "https://big.local")
    img_25 = next(c for c in ev_25["checks"] if c["id"] == "image_alt_text")
    report["boundary_findings"].append({
        "case": "2mb_truncation_hides_late_img_missing_alt",
        "size_1_5mb_img_alt_passed": img_15["passed"],
        "size_1_5mb_obs": img_15["observed"],
        "truncated_2mb_img_alt_passed": img_25["passed"],
        "truncated_2mb_obs": img_25["observed"],
    })

    # Multi-byte UTF-8 split at chunk boundary (32768 bytes)
    prefix = "a" * 32766
    split_bytes = f"<html lang='en'><head><title>{prefix}</title></head></html>".encode("utf-8")
    utf8_prefix = ("a" * 32766 + "🚀" + "X" * 50).encode("utf-8")
    c1, c2 = utf8_prefix[:32768], utf8_prefix[32768:]
    dec_join = b"".join([c1, c2]).decode("utf-8", errors="replace")
    report["utf8_chunk_split"] = {
        "rocket_preserved": "🚀" in dec_join,
        "truncated_mid_char_at_2mb": ("a" * 10 + "🚀").encode("utf-8")[:12].decode("utf-8", errors="replace").endswith("\ufffd"),
    }

    # Live URLs (bounded per-URL timeout so unresponsive external hosts do not block the suite)
    for url in LIVE_URLS:
        t0 = time.monotonic()
        try:
            sc = await asyncio.wait_for(quick_flow.scan_target(url), timeout=12.0)
            ref = ref_evaluate(sc["_html"], robots_ok=sc["_robots_ok"], sitemap_ok=sc["_sitemap_ok"])
            mismatches = [
                {"rule": c["id"], "agent": c["passed"], "ref": ref[c["id"]], "obs": c["observed"]}
                for c in sc["checks"] if c["passed"] != ref[c["id"]]
            ]
            report["live_scans"].append({
                "url": url,
                "final_url": sc["url"],
                "elapsed_s": round(time.monotonic() - t0, 2),
                "seo_score": sc["score"],
                "ai_score": sc["ai_citation_score"],
                "fetch_notice": sc["fetch_notice"],
                "mismatches": mismatches,
            })
        except Exception as exc:
            report["live_scans"].append({"url": url, "elapsed_s": round(time.monotonic() - t0, 2), "error": f"{type(exc).__name__}: {exc}"})

    print(json.dumps(report, indent=2))


asyncio.run(main())
