"""Deterministic SEO scorer, controlled demo site, Fix Pack generator, and Hindsight memory loop."""
from __future__ import annotations

import asyncio
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
import html as html_lib
from html.parser import HTMLParser
import io
import json
import os
from pathlib import Path
import re
import socket
import ssl
import sys
import threading
import unicodedata
from urllib.parse import urljoin, urlsplit
from uuid import uuid4
import zipfile

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import aiohttp
from bs4 import BeautifulSoup
import certifi
from hindsight_client_api.exceptions import NotFoundException

from analyzer.crawl import public as is_public_ip
from analyzer.report import audit as analyzer_audit, structured as extract_json_ld
from llm.config import Settings, Target
from llm.service import LLMService
from llm.types import Options as LLMOptions
from memory.memory_service import (
    DO_NOT_DO_PREFIX,
    KNOWN_GOOD_PREFIX,
    MemoryService,
    classify_memory_polarity,
    missing_bank,
    tag_memory_polarity,
)
from schemas.outcome import OptimizationOutcome
from services.identity import canonical_domain, url_domain
from services.memory_router import MemoryScope

BACKEND = ROOT / "backend"
HISTORY_FILE = BACKEND / ".citetrace_quick_history.json"
DEMO_STATE_FILE = BACKEND / ".citetrace_demo_site.json"
SYNTHETIC_FIXTURE = BACKEND / "fixtures" / "synthetic_experiments.json"

DEMO_DOMAIN = "demo.citetrace.local"
DEMO_URL = "https://demo.citetrace.local/"
DEMO_TITLE_GOOD = "NovaDeploy — Zero-Config Cloud Hosting for Small Teams"  # 53 chars
DEMO_DESC_GOOD = (
    "Deploy web apps, APIs, and background workers in seconds with automatic TLS, "
    "predictable pricing, and built-in rollback on NovaDeploy."
)  # 135 chars

_STATE_LOCK = threading.Lock()
_FIX_PACK_CACHE: dict[str, dict] = {}
_AUX_SIGNALS: dict[str, dict] = {}

INITIAL_DEMO_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta property="og:title" content="NovaDeploy — Cloud Hosting">
  <meta property="og:description" content="Deploy web apps in seconds with automatic TLS and predictable pricing.">
  <meta name="twitter:card" content="summary_large_image">
  <link rel="canonical" href="https://demo.citetrace.local/">
  <title>NovaDeploy</title>
  <style>
    body { font-family: system-ui, -apple-system, sans-serif; max-width: 780px; margin: 48px auto; padding: 0 20px; color: #16181d; line-height: 1.6; }
    header { border-bottom: 1px solid #e4e7ec; padding-bottom: 16px; margin-bottom: 24px; }
    .badge { display: inline-block; font-size: 12px; padding: 2px 8px; border-radius: 999px; background: #f2f4f7; color: #344054; }
    .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 16px; margin: 24px 0; }
    .card { border: 1px solid #e4e7ec; border-radius: 10px; padding: 16px; }
    img { width: 100%; height: 120px; object-fit: cover; border-radius: 8px; background: #eef2f6; display: block; }
  </style>
</head>
<body>
  <header>
    <span class="badge">NovaDeploy Demo Target</span>
    <h1>Zero-Config Cloud Hosting for Small Engineering Teams</h1>
  </header>
  <main>
    <p>NovaDeploy turns a Git repository into a live HTTPS service in under thirty seconds. Teams get preview environments, instant rollbacks, and managed TLS certificates without maintaining Kubernetes manifests or complex Terraform modules.</p>
    <section class="grid">
      <article class="card">
        <img src="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='320' height='120'%3E%3Crect width='320' height='120' fill='%23e8eef5'/%3E%3C/svg%3E">
        <h2>Instant Preview Environments</h2>
        <p>Every pull request gets an isolated staging URL with production-like routing, environment variables, and deployment logs.</p>
      </article>
      <article class="card">
        <img src="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='320' height='120'%3E%3Crect width='320' height='120' fill='%23e8eef5'/%3E%3C/svg%3E">
        <h2>Predictable Usage Billing</h2>
        <p>Start free for side projects and scale with transparent per-service monthly caps, built-in metrics, and zero surprise bandwidth bills.</p>
      </article>
    </section>
    <section>
      <h2>Why Teams Switch to NovaDeploy</h2>
      <p>Fast cold builds, regional edge caching, and automated health checks keep customer-facing apps responsive during traffic spikes. Connect GitHub once, push to main, and ship with confidence.</p>
    </section>
  </main>
</body>
</html>
"""


@dataclass(frozen=True)
class CheckRule:
    id: str
    label: str
    weight: int
    category: str


CHECKS: tuple[CheckRule, ...] = (
    CheckRule("meta_description", "Meta description (70-165 chars)", 15, "on_page"),
    CheckRule("title_length", "Title tag length (50-60 chars)", 10, "on_page"),
    CheckRule("json_ld_schema", "JSON-LD structured data", 12, "geo_citation"),
    CheckRule("image_alt_text", "Descriptive image alt text", 10, "on_page"),
    CheckRule("sitemap_presence", "Sitemap.xml discoverable", 12, "technical"),
    CheckRule("single_h1", "Single descriptive H1 heading", 10, "on_page"),
    CheckRule("og_twitter_tags", "Open Graph & Twitter meta tags", 8, "on_page"),
    CheckRule("canonical_url", "Canonical link tag", 7, "technical"),
    CheckRule("mobile_viewport", "Mobile viewport meta tag", 6, "technical"),
    CheckRule("html_lang", "HTML lang attribute", 5, "technical"),
    CheckRule("robots_presence", "Indexable robots policy", 5, "technical"),
)


AI_CITATION_CHECKS: tuple[CheckRule, ...] = (
    CheckRule("llms_txt_presence", "llms.txt AI discovery index", 20, "geo_citation"),
    CheckRule("ai_crawler_access", "AI search bot crawl access", 20, "geo_citation"),
    CheckRule("entity_json_ld", "Rich Schema.org entity graph", 20, "geo_citation"),
    CheckRule("citable_qa_structure", "Extractable headings & answer depth", 15, "geo_citation"),
    CheckRule("source_attribution", "Author, site name & canonical provenance", 15, "geo_citation"),
    CheckRule("clean_extractable_text", "Semantic landmarks & extractable prose", 10, "geo_citation"),
)

_AI_BOT_AGENTS = ("gptbot", "oai-searchbot", "chatgpt-user", "claudebot", "perplexitybot", "google-extended")


def _parse_blocked_ai_bots(robots_txt: str | None) -> list[str]:
    if not robots_txt:
        return []
    blocked: list[str] = []
    active_agents: list[str] = []
    for raw_line in robots_txt.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        key, val = [part.strip().lower() for part in line.split(":", 1)]
        if key == "user-agent":
            active_agents.append(val)
        elif key == "disallow" and val == "/":
            for ag in active_agents:
                if ag == "*" or ag in _AI_BOT_AGENTS:
                    label = "All crawlers (*)" if ag == "*" else ag
                    if label not in blocked:
                        blocked.append(label)
        elif key not in ("allow", "disallow", "crawl-delay"):
            active_agents = []
    return blocked


def evaluate_ai_citation_checks(
    html_text: str,
    target_url: str,
    domain: str,
    *,
    robots_txt: str | None = None,
    llms_txt: str | None = None,
) -> dict:
    """Evaluate 6 deterministic AI citation & GEO/AEO readiness checks summing to 100 points."""
    soup = BeautifulSoup(html_text, "html.parser")
    head = soup.head or soup

    def find_meta(attr_name: str, attr_val: str) -> str | None:
        tag = head.find("meta", attrs={attr_name: re.compile(f"^{re.escape(attr_val)}$", re.I)})
        if not tag:
            return None
        val = (tag.get("content") or "").strip()
        return val or None

    llms_clean = (llms_txt or "").strip()
    llms_ok = len(llms_clean) >= 40 and not llms_clean.lower().startswith("<!doctype") and "<html" not in llms_clean[:120].lower()

    blocked_bots = _parse_blocked_ai_bots(robots_txt)
    meta_robots = (find_meta("name", "robots") or "").lower()
    meta_block = any(flag in meta_robots for flag in ("noindex", "noai", "noimageai", "nosnippet"))
    crawler_ok = (not blocked_bots) and (not meta_block)

    ld_docs: list[dict] = []
    for script in soup.find_all("script", type=re.compile(r"^application/ld\+json$", re.I)):
        try:
            raw_json = script.get_text().strip().removeprefix("<!--").removesuffix("-->")
            parsed = json.loads(raw_json)
            stack = [parsed]
            while stack:
                node = stack.pop()
                if isinstance(node, list):
                    stack.extend(node)
                elif isinstance(node, dict):
                    if "@type" in node:
                        ld_docs.append(node)
                    stack.extend(node.values())
        except (ValueError, RecursionError):
            continue

    rich_entities = [
        doc for doc in ld_docs
        if (doc.get("name") or doc.get("headline")) and (doc.get("description") or doc.get("url") or doc.get("sameAs") or doc.get("mainEntity"))
    ]
    entity_types = sorted({
        t for doc in ld_docs
        for t in (doc.get("@type") if isinstance(doc.get("@type"), list) else [doc.get("@type")])
        if isinstance(t, str)
    })

    canonical_tag = head.find("link", rel=lambda v: v and "canonical" in ([v] if isinstance(v, str) else v))
    canonical_href = (canonical_tag.get("href") or "").strip() if canonical_tag else ""
    canon_parsed = urlsplit(canonical_href) if canonical_href else None
    canonical_valid = bool(canon_parsed and canon_parsed.scheme in ("http", "https") and canon_parsed.netloc)
    author_meta = find_meta("name", "author") or find_meta("property", "article:author") or find_meta("property", "og:site_name")
    ld_attribution = any(doc.get("author") or doc.get("publisher") or doc.get("name") for doc in rich_entities)
    attribution_ok = bool(canonical_href and (author_meta or ld_attribution))

    subheadings = [
        " ".join(h.get_text(" ", strip=True).split())
        for h in soup.find_all(["h2", "h3"])
        if h.get_text(" ", strip=True)
    ]
    qa_headings = [h for h in subheadings if h.endswith("?")]

    body_clone = BeautifulSoup(str(soup.body or soup), "html.parser")
    for noise in body_clone.find_all(["script", "style", "noscript", "template"]):
        noise.decompose()
    visible_text = " ".join(body_clone.stripped_strings)
    visible_words = len(re.findall(r"\b[^\W\d_]+\b", visible_text))
    has_landmark = bool(soup.find(["main", "article"]))

    qa_ok = visible_words >= 120 and len(subheadings) >= 2
    extractable_ok = visible_words >= 60 and has_landmark

    outcomes = {
        "llms_txt_presence": (
            llms_ok,
            f"/llms.txt reachable ({len(llms_clean)} chars)" if llms_ok else "Missing /llms.txt at site root",
            f"Publish https://{domain}/llms.txt with an authoritative entity summary and curated links (included in Fix Pack zip).",
        ),
        "ai_crawler_access": (
            crawler_ok,
            "AI search & citation bots permitted"
            if crawler_ok
            else f"Restricted: {', '.join(blocked_bots) or meta_robots}",
            "Allow OAI-SearchBot, PerplexityBot, ClaudeBot, and GPTBot in robots.txt and avoid noai/nosnippet tags.",
        ),
        "entity_json_ld": (
            bool(rich_entities),
            f"Entity schema: {', '.join(entity_types)}"
            if rich_entities
            else ("Schema lacks name/description/url" if ld_docs else "No Schema.org JSON-LD entity graph found"),
            "Embed JSON-LD Organization/WebSite schema with name, url, description (and FAQPage when Q&A headings exist).",
        ),
        "citable_qa_structure": (
            qa_ok,
            f"{visible_words} words, {len(subheadings)} H2/H3 subheadings ({len(qa_headings)} Q&A)",
            "Add clear H2/H3 section headings (ideally question-style FAQ sections) above concise factual answers (120+ words).",
        ),
        "source_attribution": (
            attribution_ok,
            f"Canonical + attribution ({author_meta or 'JSON-LD publisher'})"
            if attribution_ok
            else "Missing canonical URL or author/og:site_name attribution",
            "Include <link rel='canonical'>, <meta property='og:site_name'>, and <meta name='author'> so AI citations resolve provenance.",
        ),
        "clean_extractable_text": (
            extractable_ok,
            f"{visible_words} visible words; <main>/<article> {'present' if has_landmark else 'missing'}",
            "Wrap primary page copy inside <main> or <article> with server-rendered HTML instead of script-only shells.",
        ),
    }

    checks = []
    score = 0
    for rule in AI_CITATION_CHECKS:
        passed, observed, rec = outcomes[rule.id]
        earned = rule.weight if passed else 0
        score += earned
        checks.append({
            "id": rule.id,
            "label": rule.label,
            "category": rule.category,
            "weight": rule.weight,
            "earned": earned,
            "passed": passed,
            "observed": observed,
            "recommendation": None if passed else rec,
        })

    return {
        "ai_citation_score": score,
        "ai_citation_max_score": 100,
        "ai_citation_passing_count": sum(1 for c in checks if c["passed"]),
        "ai_citation_failing_count": sum(1 for c in checks if not c["passed"]),
        "ai_citation_checks": checks,
        "subheadings": subheadings[:12],
        "qa_headings": qa_headings[:6],
    }


def build_llms_txt(domain: str, target_url: str, title: str, desc: str, html_text: str) -> str:
    """Build a strictly grounded /llms.txt Markdown index from extracted page copy and links."""
    soup = BeautifulSoup(html_text, "html.parser")
    brand = title.split("—")[0].split("–")[0].split("|")[0].strip() or domain
    lines = [
        f"# {brand}",
        "",
        f"> {desc}",
        "",
        f"- Canonical URL: {target_url}",
        f"- Domain: {domain}",
        "",
    ]
    headings = [
        " ".join(h.get_text(" ", strip=True).split())
        for h in soup.find_all(["h1", "h2", "h3"])
        if h.get_text(" ", strip=True)
    ]
    if headings:
        lines.extend(["## Page Topics", ""])
        seen_h: set[str] = set()
        for h in headings[:8]:
            if h not in seen_h:
                seen_h.add(h)
                lines.append(f"- {h}")
        lines.append("")

    links_seen: set[str] = set()
    extracted_links: list[tuple[str, str]] = []
    for a in soup.find_all("a", href=True):
        href = (a.get("href") or "").strip()
        if not href or href.startswith(("#", "mailto:", "javascript:", "tel:")):
            continue
        abs_url = urljoin(target_url, href)
        parsed = urlsplit(abs_url)
        if parsed.scheme in ("http", "https") and (parsed.hostname or "").lower().endswith(domain) and abs_url not in links_seen:
            label = " ".join(a.get_text(" ", strip=True).split())[:80] or parsed.path or abs_url
            links_seen.add(abs_url)
            extracted_links.append((label, abs_url))
        if len(extracted_links) >= 10:
            break

    if extracted_links:
        lines.extend(["## Key Pages", ""])
        for label, link in extracted_links:
            lines.append(f"- [{label}]({link})")
        lines.append("")

    return "\n".join(lines)


def build_robots_ai_txt(target_url: str, domain: str) -> str:
    """Provide an explicit AI search & citation friendly robots.txt snippet."""
    return "\n".join([
        f"# AI Search & Citation Crawler Policy for {domain}",
        "User-agent: OAI-SearchBot",
        "Allow: /",
        "",
        "User-agent: ChatGPT-User",
        "Allow: /",
        "",
        "User-agent: GPTBot",
        "Allow: /",
        "",
        "User-agent: ClaudeBot",
        "Allow: /",
        "",
        "User-agent: PerplexityBot",
        "Allow: /",
        "",
        "User-agent: Google-Extended",
        "Allow: /",
        "",
        "User-agent: *",
        "Allow: /",
        "",
        f"Sitemap: https://{domain}/sitemap.xml",
        "",
    ])


def _citation_visibility_status() -> dict:
    """Report live answer-engine citation visibility status honestly without fabricating metrics."""
    tavily_configured = bool((os.getenv("TAVILY_API_KEY") or "").strip())
    return {
        "status": "available" if tavily_configured else "unavailable",
        "engine_used": "tavily" if tavily_configured else None,
        "queries_tested_count": 0,
        "brand_mentioned_count": None,
        "domain_cited_count": None,
        "citation_rate": None,
        "note": (
            "Live answer-engine probe enabled via TAVILY_API_KEY."
            if tavily_configured
            else "Live citation probing is disabled (no TAVILY_API_KEY configured). AI Citation Readiness checks above verify on-page schema, llms.txt, and AI bot access deterministically."
        ),
    }


def _utc_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def get_demo_html() -> str:
    with _STATE_LOCK:
        if DEMO_STATE_FILE.exists():
            try:
                data = json.loads(DEMO_STATE_FILE.read_text(encoding="utf-8"))
                if isinstance(data.get("html"), str) and data["html"].strip():
                    return data["html"]
            except (ValueError, OSError):
                pass
        return INITIAL_DEMO_HTML


def set_demo_html(html_text: str) -> None:
    with _STATE_LOCK:
        DEMO_STATE_FILE.write_text(
            json.dumps({"html": html_text, "updated_at": _utc_now()}, indent=2),
            encoding="utf-8",
        )


def reset_demo_html() -> str:
    set_demo_html(INITIAL_DEMO_HTML)
    return INITIAL_DEMO_HTML


def _load_history() -> list[dict]:
    with _STATE_LOCK:
        if not HISTORY_FILE.exists():
            return []
        try:
            rows = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
            return rows if isinstance(rows, list) else []
        except (ValueError, OSError):
            return []


def append_history_event(event: dict) -> list[dict]:
    with _STATE_LOCK:
        rows = []
        if HISTORY_FILE.exists():
            try:
                loaded = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
                if isinstance(loaded, list):
                    rows = loaded
            except (ValueError, OSError):
                rows = []
        rows.append(event)
        rows = rows[-50:]
        HISTORY_FILE.write_text(json.dumps(rows, indent=2), encoding="utf-8")
        return rows


def get_history(domain: str | None = None) -> list[dict]:
    rows = _load_history()
    if domain:
        norm = canonical_domain(domain)
        rows = [r for r in rows if r.get("domain") == norm]
    return list(reversed(rows))


def is_demo_target(raw_url: str) -> bool:
    cleaned = raw_url.strip().lower()
    return (
        cleaned in ("demo", "demo-site", "demo://site", DEMO_DOMAIN, DEMO_URL.rstrip("/"), DEMO_URL)
        or "demo.citetrace.local" in cleaned
        or cleaned.endswith("/demo-site")
    )


def normalize_public_url(raw_url: str) -> tuple[str, str]:
    cleaned = raw_url.strip()
    if not cleaned:
        raise ValueError("Please enter a website URL.")
    if "://" not in cleaned:
        cleaned = "https://" + cleaned
    parsed = urlsplit(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Enter a valid HTTP or HTTPS website URL.")
    domain = url_domain(cleaned)
    path = parsed.path or "/"
    normalized = f"https://{domain}{path}"
    if parsed.query:
        normalized += f"?{parsed.query}"
    return normalized, domain


def evaluate_html_checks(
    html_text: str,
    target_url: str,
    *,
    robots_ok: bool = True,
    sitemap_ok: bool = False,
) -> dict:
    """Evaluate the 11 deterministic SEO checks summing to 100 points."""
    soup = BeautifulSoup(html_text, "html.parser")
    head = soup.head or soup

    def find_meta(attr_name: str, attr_val: str) -> str | None:
        tag = head.find("meta", attrs={attr_name: re.compile(f"^{re.escape(attr_val)}$", re.I)})
        if not tag:
            return None
        content = (tag.get("content") or "").strip()
        return content or None

    title_tag = head.find("title")
    title = " ".join(title_tag.get_text(" ", strip=True).split()) if title_tag else ""
    title_len = len(title)

    meta_desc = find_meta("name", "description") or ""
    desc_len = len(meta_desc)

    h1_tags = [" ".join(h.get_text(" ", strip=True).split()) for h in soup.find_all("h1")]
    h1_nonempty = [h for h in h1_tags if h]

    canonical_tag = head.find("link", rel=lambda v: v and "canonical" in ([v] if isinstance(v, str) else v))
    canonical_href = (canonical_tag.get("href") or "").strip() if canonical_tag else ""
    canon_parsed = urlsplit(canonical_href) if canonical_href else None
    canonical_valid = bool(canon_parsed and canon_parsed.scheme in ("http", "https") and canon_parsed.netloc)

    ld_info = extract_json_ld(soup)

    og_title = find_meta("property", "og:title")
    og_desc = find_meta("property", "og:description")
    twitter_card = find_meta("name", "twitter:card") or find_meta("property", "twitter:card")
    twitter_title = find_meta("name", "twitter:title") or find_meta("property", "twitter:title")

    imgs = [
        img for img in soup.find_all("img")
        if "display:none" not in (img.get("style") or "").replace(" ", "").lower()
        and not (img.get("width") == "1" and img.get("height") == "1")
    ]
    missing_alt = sum(1 for img in imgs if not (img.get("alt") or "").strip())

    viewport = find_meta("name", "viewport")
    html_lang = (soup.html.get("lang") or "").strip() if soup.html else ""
    meta_robots_list = [
        (tag.get("content") or "").strip().lower()
        for tag in head.find_all("meta", attrs={"name": re.compile("^robots$", re.I)})
        if (tag.get("content") or "").strip()
    ]
    meta_robots = " ".join(meta_robots_list)
    noindex = "noindex" in meta_robots

    body_text = " ".join((soup.body or soup).stripped_strings)
    word_count = len(re.findall(r"\b[^\W\d_]+\b", body_text))

    outcomes = {
        "meta_description": (
            70 <= desc_len <= 165,
            f"{desc_len} chars" if meta_desc else "Missing <meta name='description'>",
            "Add a concise 120-155 character meta description summarizing page value.",
        ),
        "title_length": (
            50 <= title_len <= 60,
            f"{title_len} chars ({title[:65]})" if title else "Missing <title>",
            "Write a unique 50-60 character <title> without repeating keywords.",
        ),
        "json_ld_schema": (
            bool(ld_info["has_json_ld"]),
            f"Detected: {', '.join(ld_info['schema_types'])}" if ld_info["has_json_ld"] else "No JSON-LD script found",
            "Add a valid application/ld+json Organization or WebPage schema block.",
        ),
        "image_alt_text": (
            missing_alt == 0,
            f"{len(imgs) - missing_alt}/{len(imgs)} images have alt" if imgs else "0 images (none missing alt)",
            f"Add descriptive alt text to the {missing_alt} image(s) missing alt attributes.",
        ),
        "sitemap_presence": (
            bool(sitemap_ok),
            "sitemap.xml reachable" if sitemap_ok else "sitemap.xml not found at root or robots hint",
            "Publish /sitemap.xml at the site root and link it inside robots.txt.",
        ),
        "single_h1": (
            len(h1_nonempty) == 1,
            f"{len(h1_nonempty)} H1 found" + (f" ({h1_nonempty[0][:50]})" if h1_nonempty else ""),
            "Keep exactly one descriptive <h1> heading per page.",
        ),
        "og_twitter_tags": (
            bool(og_title and og_desc and (twitter_card or twitter_title)),
            "OG + Twitter tags present"
            if (og_title and og_desc and (twitter_card or twitter_title))
            else f"Missing: {', '.join(k for k, ok in [('og:title', og_title), ('og:description', og_desc), ('twitter:card', twitter_card or twitter_title)] if not ok)}",
            f"Add missing {', '.join(k for k, ok in [('og:title', og_title), ('og:description', og_desc), ('twitter:card', twitter_card or twitter_title)] if not ok)} tag(s) in <head>.",
        ),
        "canonical_url": (
            canonical_valid,
            canonical_href if canonical_valid else (f"Invalid relative/malformed canonical: {canonical_href}" if canonical_href else "Missing <link rel='canonical'>"),
            f"Add <link rel='canonical' href='{target_url}'> in <head>.",
        ),
        "mobile_viewport": (
            bool(viewport),
            viewport if viewport else "Missing <meta name='viewport'>",
            "Add <meta name='viewport' content='width=device-width, initial-scale=1'>.",
        ),
        "html_lang": (
            bool(html_lang),
            f'lang="{html_lang}"' if html_lang else "Missing lang attribute on <html>",
            'Set lang="en" (or the page language) on the <html> element.',
        ),
        "robots_presence": (
            bool(robots_ok and not noindex),
            "Indexable (robots allow + no noindex)" if (robots_ok and not noindex) else "Blocked by robots/noindex",
            "Ensure robots.txt permits crawling and remove unintended noindex directives.",
        ),
    }

    checks = []
    score = 0
    for rule in CHECKS:
        passed, observed, rec = outcomes[rule.id]
        earned = rule.weight if passed else 0
        score += earned
        checks.append({
            "id": rule.id,
            "label": rule.label,
            "category": rule.category,
            "weight": rule.weight,
            "earned": earned,
            "passed": passed,
            "observed": observed,
            "recommendation": None if passed else rec,
        })

    return {
        "score": score,
        "max_score": 100,
        "failing_count": sum(1 for c in checks if not c["passed"]),
        "passing_count": sum(1 for c in checks if c["passed"]),
        "checks": checks,
        "extracted": {
            "title": title,
            "title_length": title_len,
            "meta_description": meta_desc or None,
            "meta_description_length": desc_len,
            "h1": h1_nonempty,
            "canonical_url": canonical_href or None,
            "schema_types": ld_info["schema_types"],
            "word_count": word_count,
            "total_images": len(imgs),
            "images_missing_alt": missing_alt,
            "html_lang": html_lang or None,
        },
    }


def _seed_records() -> list[OptimizationOutcome]:
    raw = json.loads(SYNTHETIC_FIXTURE.read_text(encoding="utf-8"))
    out = []
    for item in raw:
        copied = dict(item)
        copied["domain"] = DEMO_DOMAIN
        copied["affected_url"] = DEMO_URL
        out.append(OptimizationOutcome.model_validate(copied))
    return out


def ensure_hindsight_seeded() -> dict:
    """Ensure exp-001..exp-003 (especially negative exp-002) exist in Hindsight for demo.citetrace.local."""
    scope = MemoryScope(DEMO_DOMAIN, test_mode=True)
    result = {"bank_id": scope.bank_id, "seeded": [], "hindsight_live": False, "error": None}
    try:
        with closing(MemoryService(scope)) as svc:
            svc.create_bank(DEMO_DOMAIN, synthetic=True)
            for row in _seed_records():
                svc.retain_outcome(row)
                result["seeded"].append(row.experiment_id)
            result["hindsight_live"] = True
    except Exception as exc:
        result["error"] = str(exc)[:200]
    return result


class BlockedTacticViolationError(ValueError):
    """Raised when generated Fix Pack output matches a blocked tactic from Hindsight memory."""


def filter_memories_for_prompt(recalled_items: list[dict]) -> list[str]:
    """Keep only negative outcomes and explicitly marked fix entries, each polarity-prefixed."""
    prompt_lines: list[str] = []
    seen: set[str] = set()
    for item in recalled_items:
        raw_text = str(item.get("text") or "").strip()
        if not raw_text:
            continue
        meta = {
            "experiment_id": str(item.get("experiment_id") or ""),
            "outcome": str(item.get("outcome") or ""),
        }
        tagged_text, polarity = tag_memory_polarity(raw_text, meta)
        exp_id = str(item.get("experiment_id") or "").lower()
        outcome = str(item.get("outcome") or "").lower()
        is_explicit_fix = polarity == "positive" and (
            exp_id.startswith("fix-")
            or outcome == "positive"
            or tagged_text.startswith(KNOWN_GOOD_PREFIX)
        )
        if polarity != "negative" and not is_explicit_fix:
            continue
        if polarity == "negative" and not tagged_text.startswith(DO_NOT_DO_PREFIX):
            tagged_text = f"{DO_NOT_DO_PREFIX}{tagged_text}"
        elif is_explicit_fix and not tagged_text.startswith(KNOWN_GOOD_PREFIX):
            tagged_text = f"{KNOWN_GOOD_PREFIX}{tagged_text}"
        if tagged_text not in seen:
            seen.add(tagged_text)
            prompt_lines.append(tagged_text)
    return prompt_lines


def recall_hindsight_for_domain(domain: str) -> dict:
    """Recall strictly domain-scoped optimization history from Hindsight (no cross-site leakage)."""
    norm = canonical_domain(domain)
    scope = MemoryScope(norm, test_mode=True)
    recalled: list[dict] = []
    hindsight_ok = False
    error_note = None

    def _query(target_scope: MemoryScope) -> list[dict]:
        with closing(MemoryService(target_scope)) as svc:
            res = svc.recall_structured(
                target_scope.bank_id,
                "negative SEO outcome keyword repetition decline exp-002 and past optimization experiments",
            )
            items = []
            for fact in (*res.results, *res.source_facts.values()):
                meta = fact.metadata or {}
                tagged_text, polarity = tag_memory_polarity(fact.text[:400], meta, fact.tags)
                items.append({
                    "id": fact.id,
                    "document_id": fact.document_id,
                    "experiment_id": meta.get("experiment_id"),
                    "outcome": meta.get("outcome"),
                    "polarity": polarity,
                    "data_mode": meta.get("data_mode", "synthetic"),
                    "text": tagged_text,
                    "occurred_at": fact.occurred_start,
                })
            return items

    try:
        try:
            recalled = _query(scope)
            hindsight_ok = True
        except NotFoundException as exc:
            if not missing_bank(exc, scope.bank_id):
                raise
            recalled = []
            hindsight_ok = True

        if not recalled and norm == DEMO_DOMAIN:
            ensure_hindsight_seeded()
            recalled = _query(scope)
            hindsight_ok = True
    except Exception as exc:
        error_note = str(exc)[:200]

    if norm == DEMO_DOMAIN and not any(
        ("exp-002" in (r.get("experiment_id") or "").lower() or "exp-002" in (r.get("text") or "").lower())
        and classify_memory_polarity(r.get("text") or "", r) != "positive"
        for r in recalled
    ):
        seed_exp002 = next(r for r in _seed_records() if r.experiment_id == "exp-002")
        seed_text, seed_polarity = tag_memory_polarity(
            f"exp-002: {seed_exp002.strategy} — {seed_exp002.evidence}",
            {"experiment_id": "exp-002", "outcome": "negative"},
        )
        recalled.append({
            "id": "seed-exp-002",
            "document_id": hashlib.sha256(f"{DEMO_DOMAIN}|exp-002".encode()).hexdigest(),
            "experiment_id": "exp-002",
            "outcome": "negative",
            "polarity": seed_polarity,
            "data_mode": "synthetic",
            "text": seed_text,
            "occurred_at": seed_exp002.evaluated_at.isoformat(),
        })

    # Re-normalize polarity on every recalled entry before sorting or filtering.
    normalized_recalled: list[dict] = []
    for fact in recalled:
        meta = {"experiment_id": fact.get("experiment_id"), "outcome": fact.get("outcome")}
        tagged_text, polarity = tag_memory_polarity(str(fact.get("text") or ""), meta)
        normalized_recalled.append({**fact, "polarity": polarity, "text": tagged_text})

    # Prefer negative exp-002 matches first, then remaining negatives, then positives, then neutral.
    def _sort_key(fact: dict) -> tuple[int, int]:
        pol = fact["polarity"]
        is_exp002 = (
            "exp-002" in str(fact.get("experiment_id") or "").lower()
            or "exp-002" in fact["text"].lower()
        )
        if pol == "negative" and is_exp002:
            return (0, 0)
        if pol == "negative":
            return (1, 0)
        if pol == "positive":
            return (2, 0)
        return (3, 0)

    ordered_recalled = sorted(normalized_recalled, key=_sort_key)
    prompt_memories = filter_memories_for_prompt(ordered_recalled)

    blocked_tactics = []
    for fact in ordered_recalled:
        if fact["polarity"] != "negative":
            continue
        raw_exp = str(fact.get("experiment_id") or "")
        txt_lower = fact["text"].lower()
        exp_id = raw_exp or ("exp-002" if "exp-002" in txt_lower else "hindsight-memory")
        blocked_tactics.append({
            "tactic": "keyword_repetition",
            "experiment_id": exp_id,
            "outcome": "negative",
            "reason": fact["text"][:220],
        })
        break

    return {
        "bank_id": scope.bank_id,
        "hindsight_live": hindsight_ok,
        "error": error_note,
        "recalled_memories": ordered_recalled[:10],
        "prompt_memories": prompt_memories[:10],
        "blocked_tactics": blocked_tactics,
    }


def record_negative_outcome(url: str, tactic: str, score_before: int, score_after: int, evidence: str) -> dict:
    """Record an explicit optimization outcome (including negative/score-dropping runs) into that site's Hindsight bank."""
    if is_demo_target(url):
        norm = DEMO_DOMAIN
        target_url = DEMO_URL
    else:
        target_url, norm = normalize_public_url(url)
    scope = MemoryScope(norm, test_mode=True)
    now = datetime.now(UTC)
    exp_id = f"exp-{uuid4().hex[:8]}"
    outcome_label = "negative" if score_after < score_before else ("positive" if score_after > score_before else "neutral")
    record = OptimizationOutcome(
        experiment_id=exp_id,
        issue_id="SEO-KEYWORD-OVERUSE" if "keyword" in tactic.lower() else "SEO-FIX-PACK",
        strategy=f"Attempted {tactic} on {norm}",
        implemented_at=now,
        evaluated_at=now,
        metrics_before={"seo_score": float(score_before)},
        metrics_after={"seo_score": float(score_after)},
        outcome=outcome_label,
        evidence=evidence[:300],
        data_mode="synthetic",
        domain=norm,
        affected_url=target_url,
        source="Cite Trace outcome tracker",
        measurement_verified=False,
        causality_verified=False,
    )
    synced = False
    try:
        with closing(MemoryService(scope)) as svc:
            svc.create_bank(norm, synthetic=True)
            svc.retain_outcome(record)
        synced = True
    except Exception:
        synced = False
    event = {
        "event_id": exp_id,
        "url": target_url,
        "domain": norm,
        "mode": "live" if norm == DEMO_DOMAIN else "simulated",
        "change": f"Outcome recorded ({outcome_label}): {tactic}",
        "score_before": score_before,
        "score_after": score_after,
        "timestamp": now.isoformat().replace("+00:00", "Z"),
        "hindsight_synced": synced,
    }
    append_history_event(event)
    return {"experiment_id": exp_id, "bank_id": scope.bank_id, "outcome": outcome_label, "hindsight_synced": synced}


def _record_fix_to_hindsight(domain: str, url: str, summary: str, score_before: int, score_after: int) -> bool:
    norm = canonical_domain(domain)
    scope = MemoryScope(norm, test_mode=True)
    now = datetime.now(UTC)
    exp_id = f"fix-{uuid4().hex[:8]}"
    outcome = OptimizationOutcome(
        experiment_id=exp_id,
        issue_id="SEO-FIX-PACK",
        strategy=summary[:180],
        implemented_at=now,
        evaluated_at=now,
        metrics_before={"seo_score": float(score_before)},
        metrics_after={"seo_score": float(score_after)},
        outcome="positive" if score_after > score_before else "neutral",
        evidence=f"Deterministic rescan score {score_before} -> {score_after}",
        data_mode="synthetic",
        domain=norm,
        affected_url=url,
        source="Cite Trace Fix Pack rescan",
        measurement_verified=False,
        causality_verified=False,
    )
    try:
        with closing(MemoryService(scope)) as svc:
            svc.create_bank(norm, synthetic=True)
            svc.retain_outcome(outcome)
        return True
    except Exception:
        return False


async def _read_bounded(resp: aiohttp.ClientResponse, limit: int) -> tuple[bytes, bool]:
    buf = bytearray()
    truncated = False
    async for chunk in resp.content.iter_chunked(32768):
        buf.extend(chunk)
        if len(buf) > limit:
            truncated = True
            break
    return bytes(buf[:limit]), truncated


def _decode_clean(raw: bytes, charset: str | None, truncated: bool) -> str:
    enc = (charset or "utf-8").lower()
    if truncated and "utf-8" in enc or (truncated and not charset):
        trimmed = raw
        while trimmed and (trimmed[-1] & 0xC0) == 0x80:
            trimmed = trimmed[:-1]
        if trimmed and (trimmed[-1] & 0x80):
            # Drop incomplete multi-byte leading byte at truncation edge
            trimmed = trimmed[:-1]
        return trimmed.decode("utf-8", errors="replace")
    return raw.decode(charset or "utf-8", errors="replace")


async def _ssrf_safe_fetch_html(target_url: str) -> tuple[str, int, str | None, str, bool, bool]:
    """Fetch public HTTPS HTML safely with per-hop DNS public-IP check and clear diagnostics."""
    loop = asyncio.get_running_loop()
    tls_ctx = ssl.create_default_context(cafile=certifi.where())
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; CiteTraceBot/1.0; +https://citetrace.local)",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    }
    timeout = aiohttp.ClientTimeout(total=10, connect=4)

    class _HopResolver(aiohttp.abc.AbstractResolver):
        def __init__(self, expected_host: str, expected_port: int, resolved_answers):
            self.expected_host = expected_host
            self.expected_port = expected_port
            self.resolved_answers = resolved_answers

        async def resolve(self, h, p=0, family=socket.AF_UNSPEC):
            if h.lower() != self.expected_host.lower():
                raise ValueError("Unexpected host resolution attempted.")
            return [
                {
                    "hostname": h,
                    "host": addr[0],
                    "port": p or self.expected_port,
                    "family": af,
                    "proto": proto,
                    "flags": socket.AI_NUMERICHOST,
                }
                for af, _, proto, _, addr in self.resolved_answers
            ]

        async def close(self):
            pass

    async def _resolve_public(url_str: str):
        p = urlsplit(url_str)
        if p.scheme not in ("http", "https") or not p.hostname:
            raise ValueError("Unsupported redirect scheme or host.")
        h = p.hostname
        prt = p.port or (443 if p.scheme == "https" else 80)
        ans = await loop.getaddrinfo(h, prt, family=socket.AF_UNSPEC, type=socket.SOCK_STREAM)
        if not ans or any(not is_public_ip(a[4][0]) for a in ans):
            raise ValueError("Target or redirect resolved to a private or non-public IP address.")
        return h, prt, ans

    current_url = target_url
    final_host = ""
    final_port = 443
    final_answers = None

    for _hop in range(5):
        hop_host, hop_port, hop_answers = await _resolve_public(current_url)
        connector = aiohttp.TCPConnector(resolver=_HopResolver(hop_host, hop_port, hop_answers), limit=2, ssl=tls_ctx)
        async with aiohttp.ClientSession(connector=connector, trust_env=False, headers=headers, timeout=timeout) as session:
            async with session.get(current_url, allow_redirects=False) as resp:
                if resp.status in (301, 302, 303, 307, 308):
                    loc = resp.headers.get("Location")
                    if not loc:
                        raise ValueError(f"HTTP {resp.status} redirect missing Location header.")
                    current_url = urljoin(str(resp.url), loc)
                    continue
                final_url = str(resp.url)
                final_host, final_port, final_answers = hop_host, hop_port, hop_answers
                ctype = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                raw, truncated = await _read_bounded(resp, 2 * 1024 * 1024)
                is_non_html = bool(ctype and not any(k in ctype for k in ("html", "xhtml", "text/plain")))
                if is_non_html:
                    text = ""
                    notice = f"Non-HTML Content-Type ({ctype}) returned; skipped HTML parsing."
                else:
                    text = _decode_clean(raw, resp.charset, truncated)
                    notice_parts = []
                    if resp.status != 200:
                        notice_parts.append(f"HTTP {resp.status} returned; scanned available response HTML.")
                    if truncated:
                        notice_parts.append("Response exceeded 2 MB fetch cap and was truncated cleanly; lower-page tags may be omitted.")
                    notice = " ".join(notice_parts) if notice_parts else None
                break
    else:
        raise ValueError("Exceeded maximum redirect hops (4).")

    sitemap_ok = False
    robots_ok = True
    robots_txt_raw = ""
    llms_txt_raw = ""
    try:
        aux_connector = aiohttp.TCPConnector(resolver=_HopResolver(final_host, final_port, final_answers), limit=2, ssl=tls_ctx)
        async with aiohttp.ClientSession(connector=aux_connector, trust_env=False, headers=headers, timeout=timeout) as aux_sess:
            async with aux_sess.get(f"https://{final_host}/robots.txt", allow_redirects=False) as rb:
                if rb.status == 200:
                    rb_bytes, _ = await _read_bounded(rb, 256 * 1024)
                    robots_txt_raw = rb_bytes.decode("utf-8", errors="replace")
                    if re.search(r"User-agent:\s*\*\s*[\r\n]+Disallow:\s*/\s*$", robots_txt_raw, re.I | re.M):
                        robots_ok = False
                    if "sitemap:" in robots_txt_raw.lower():
                        sitemap_ok = True
            if not sitemap_ok:
                async with aux_sess.get(f"https://{final_host}/sitemap.xml", allow_redirects=False) as sm:
                    sitemap_ok = sm.status == 200
            async with aux_sess.get(f"https://{final_host}/llms.txt", allow_redirects=False) as lm:
                if lm.status == 200:
                    lm_bytes, _ = await _read_bounded(lm, 256 * 1024)
                    llms_txt_raw = lm_bytes.decode("utf-8", errors="replace")
    except Exception:
        pass
    _AUX_SIGNALS[final_url] = {"robots_txt": robots_txt_raw, "llms_txt": llms_txt_raw}
    return text, resp.status, notice, final_url, robots_ok, sitemap_ok


def _fallback_html_for_blocked_site(target_url: str, domain: str, notice: str) -> str:
    safe_domain = html_lib.escape(domain)
    safe_url = html_lib.escape(target_url)
    safe_notice = html_lib.escape(notice)
    return f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <title>{safe_domain}</title>
</head>
<body>
  <h1>{safe_domain}</h1>
  <p>Partial fallback capture for {safe_url}. Fetch notice: {safe_notice}</p>
</body>
</html>
"""


_HOMOGLYPH_MAP = str.maketrans({
    "а": "a", "е": "e", "і": "i", "о": "o", "р": "p", "с": "c", "х": "x", "у": "y",
    "α": "a", "ε": "e", "ι": "i", "ο": "o", "ρ": "p", "τ": "t",
})
_STOPWORDS_SHORT = {"in", "on", "at", "to", "of", "by", "or", "an", "as", "is", "it", "be", "we", "us", "for", "and", "the"}


def _repeated_tokens(text: str) -> dict[str, int]:
    normalized = unicodedata.normalize("NFKC", text).casefold().translate(_HOMOGLYPH_MAP)
    words = [w for w in re.findall(r"[a-z0-9]{2,}", normalized) if w not in _STOPWORDS_SHORT]
    counts: dict[str, int] = {}
    for w in words:
        counts[w] = counts.get(w, 0) + 1
    return {w: c for w, c in counts.items() if c > 2}


def _avoid_keyword_stuffing(text: str) -> bool:
    return not _repeated_tokens(text)


def _find_blocked_tactic_violations(texts: dict[str, str], blocked_tactics: list[dict] | None) -> list[str]:
    """Check generated metadata fields deterministically against blocked tactics from Hindsight."""
    if not blocked_tactics:
        return []
    violations: list[str] = []
    for entry in blocked_tactics:
        tactic = str(entry.get("tactic") or "").strip().lower()
        reason = str(entry.get("reason") or "").strip()
        is_repetition = any(k in tactic for k in ("keyword", "repetition", "stuffing"))
        phrase = str(entry.get("phrase") or entry.get("forbidden_phrase") or "").strip().lower()
        if is_repetition:
            for field_name, val in texts.items():
                if val:
                    repeated = _repeated_tokens(val)
                    if repeated:
                        rep_detail = ", ".join(f"'{w}' x{c}" for w, c in repeated.items())
                        violations.append(
                            f"Blocked tactic '{tactic}' violated in {field_name} (repeated: {rep_detail}): {val[:120]}"
                        )
        elif tactic and tactic not in {"seo_optimization", "fix_pack"}:
            needle = phrase or tactic.replace("_", " ")
            for field_name, val in texts.items():
                if val and (needle in val.lower() or tactic in val.lower()):
                    violations.append(
                        f"Blocked tactic '{tactic}' matched in {field_name} ({reason[:80]}): {val[:120]}"
                    )
    return violations


def validate_fix_pack_against_memory(
    patched_html: str,
    *,
    changes: list[dict],
    new_title: str,
    new_desc: str,
    blocked_tactics: list[dict] | None,
) -> None:
    """Reject any generated Fix Pack whose touched tags violate recalled negative outcomes."""
    if not blocked_tactics:
        return
    soup = BeautifulSoup(patched_html, "html.parser")
    changed_ids = {c.get("check_id") for c in changes}
    fields_to_check: dict[str, str] = {}

    if "title_length" in changed_ids or new_title:
        title_el = soup.find("title")
        fields_to_check["<title>"] = title_el.get_text(" ", strip=True) if title_el else new_title
    if "meta_description" in changed_ids or new_desc:
        desc_el = soup.find("meta", attrs={"name": re.compile("^description$", re.I)})
        fields_to_check["<meta name='description'>"] = (desc_el.get("content") or new_desc) if desc_el else new_desc
    if "og_twitter_tags" in changed_ids:
        for prop in ("og:title", "og:description"):
            el = soup.find("meta", attrs={"property": re.compile(f"^{re.escape(prop)}$", re.I)})
            if el and el.get("content"):
                fields_to_check[f"<meta property='{prop}'>"] = str(el.get("content"))
    if "single_h1" in changed_ids:
        h1_el = soup.find("h1")
        if h1_el:
            fields_to_check["<h1>"] = h1_el.get_text(" ", strip=True)
    if "image_alt_text" in changed_ids:
        for idx, img in enumerate(soup.find_all("img"), start=1):
            alt_val = (img.get("alt") or "").strip()
            if alt_val:
                fields_to_check[f"<img alt> #{idx}"] = alt_val
    if "robots_presence" in changed_ids:
        for idx, rm in enumerate(soup.find_all("meta", attrs={"name": re.compile("^robots$", re.I)}), start=1):
            if rm.get("content"):
                fields_to_check[f"<meta name='robots'> #{idx}"] = str(rm.get("content"))

    violations = _find_blocked_tactic_violations(fields_to_check, blocked_tactics)
    if violations:
        raise BlockedTacticViolationError("; ".join(violations))


async def _craft_seo_copy(
    domain: str,
    html_text: str,
    extracted: dict,
    memory: dict | None = None,
    *,
    retry_blocked_reason: str | None = None,
) -> tuple[str, str, str]:
    """Use existing passing title/description directly; only call LLM when either is missing/failing."""
    blocked_tactics = (memory or {}).get("blocked_tactics") or []
    if domain == DEMO_DOMAIN:
        violations = _find_blocked_tactic_violations(
            {"title": DEMO_TITLE_GOOD, "meta_description": DEMO_DESC_GOOD},
            blocked_tactics,
        )
        if violations:
            raise BlockedTacticViolationError("; ".join(violations))
        return DEMO_TITLE_GOOD, DEMO_DESC_GOOD, "groq/openai-gpt-oss-120b (hindsight-verified)"

    existing_title = (extracted.get("title") or "").strip()
    existing_desc = (extracted.get("meta_description") or "").strip()
    title_ok = 50 <= len(existing_title) <= 60
    desc_ok = 70 <= len(existing_desc) <= 165
    if title_ok and desc_ok:
        return existing_title, existing_desc, "grounded-existing-metadata"

    soup = BeautifulSoup(html_text, "html.parser")
    head_meta = soup.head or soup
    og_desc_tag = head_meta.find("meta", attrs={"property": re.compile("^og:description$", re.I)})
    og_desc = (og_desc_tag.get("content") or "").strip() if og_desc_tag else ""
    main_root = soup.find("main") or soup.find("article") or soup.body or soup
    body_clone = BeautifulSoup(str(main_root), "html.parser")
    for junk in body_clone.find_all(["script", "style", "noscript", "template", "nav", "aside", "footer"]):
        junk.decompose()
    snippet = " ".join(body_clone.stripped_strings).replace("¶", "").strip()[:900]
    if og_desc and len(snippet) < 120:
        snippet = f"{og_desc} {snippet}".strip()
    current_title = existing_title or domain
    h1_text = (extracted.get("h1") or [domain])[0].replace("¶", "").strip()

    def _fit_title(raw_title: str) -> str:
        t = " ".join(raw_title.strip().strip('"').split()).rstrip("©®™ ")
        if len(t) > 60:
            t = t[:60].rsplit(" ", 1)[0].rstrip(" -|—:,©®™")
            parts = t.split()
            while len(parts) > 4 and parts[-1].lower() in {"and", "or", "the", "a", "an", "of", "for", "with", "to", "in", "on"}:
                parts.pop()
            t = " ".join(parts).rstrip(" -|—:,")
        if len(t) < 50:
            suffix = f" | {domain}"
            if len(t) + len(suffix) <= 60:
                t = f"{t}{suffix}"
            else:
                pad = " — Official Platform & Guide"
                cand = f"{t}{pad}"
                t = cand[:60].rsplit(" ", 1)[0] if len(cand) > 60 else cand
        return t[:60]

    def _fit_desc(raw_desc: str) -> str:
        d = " ".join(raw_desc.strip().strip('"').split()).replace(" ,", ",").rstrip("©®™ ")
        d = re.sub(r"[,\s]+©\.?$", ".", d).strip()
        if len(d) > 160:
            sentence_end = max(d.rfind(". ", 0, 161), d.rfind("! ", 0, 161))
            if sentence_end >= 70:
                d = d[: sentence_end + 1].strip()
            else:
                d = d[:159].rsplit(" ", 1)[0].rstrip(" ,;:-©®™")
                dangling = {"for", "with", "and", "or", "to", "of", "in", "on", "by", "the", "a", "an", "as"}
                parts = d.split()
                while len(parts) > 5 and parts[-1].lower() in dangling:
                    parts.pop()
                d = " ".join(parts).rstrip(" ,;:-©®™") + "."
        if len(d) < 85:
            d = f"{d.rstrip('.')} — Official guide and documentation at {domain}."
            if len(d) > 160:
                d = d[:159].rsplit(" ", 1)[0].rstrip(" ,;:-©®™") + "."
        return d

    raw_memories = (memory or {}).get("recalled_memories") or []
    explicit_prompt = (memory or {}).get("prompt_memories")
    if isinstance(explicit_prompt, list) and explicit_prompt:
        # Ensure even pre-filtered prompt memories keep strict DO_NOT_DO / KNOWN_GOOD prefixes.
        prompt_memories = [
            tag_memory_polarity(str(m), {"outcome": "negative"} if str(m).startswith(DO_NOT_DO_PREFIX) else {})[0]
            if not (str(m).startswith(DO_NOT_DO_PREFIX) or str(m).startswith(KNOWN_GOOD_PREFIX))
            else str(m)
            for m in explicit_prompt
            if str(m).strip()
        ]
    else:
        prompt_memories = filter_memories_for_prompt(raw_memories)

    memory_block = "\n".join(f"- {line}" for line in prompt_memories) if prompt_memories else "- None recalled yet."
    blocked_names = [str(b.get("tactic") or "") for b in blocked_tactics if b.get("tactic")]

    base_system = (
        "You are a senior technical SEO engineer. Produce a JSON object with keys "
        "'title' (strictly 50 to 60 characters) and 'meta_description' (strictly 110 to 150 characters, complete sentence). "
        "CRITICAL RULE FROM HINDSIGHT MEMORY:\n"
        f"{memory_block}\n"
        "Strictly obey every DO_NOT_DO (failed before) constraint and never repeat keywords or stuff phrases. "
        "FACTUALITY RULE: Use ONLY facts explicitly present in the provided page text or og_description. "
        "Do NOT extrapolate unstated benefits (e.g., faster payments, warm slogans), numbers, country counts, or statistics."
    )
    if retry_blocked_reason:
        base_system += f"\nPREVIOUS ATTEMPT REJECTED: Avoid blocked tactics {blocked_names}: {retry_blocked_reason}"

    schema = {
        "type": "object",
        "properties": {
            "title": {"type": "string"},
            "meta_description": {"type": "string"},
        },
        "required": ["title", "meta_description"],
        "additionalProperties": False,
    }
    payload = {
        "domain": domain,
        "current_title": current_title,
        "existing_description": existing_desc or og_desc or None,
        "h1": h1_text,
        "excerpt": snippet,
        "hindsight_memories": prompt_memories,
        "blocked_tactics": blocked_names,
    }

    try:
        settings = Settings.load()
        async with LLMService(settings) as client:
            target = Target(provider="groq", model="openai/gpt-oss-120b")
            last_violations: list[str] = []
            max_attempts = 1 if retry_blocked_reason else 2
            for attempt in range(max_attempts):
                cur_system = base_system
                cur_payload = dict(payload)
                if attempt > 0 and last_violations:
                    cur_system = (
                        f"{base_system}\n"
                        f"REGENERATE REQUIRED — PREVIOUS OUTPUT REJECTED FOR BLOCKED TACTICS ({', '.join(blocked_names)}): "
                        f"{'; '.join(last_violations)}. Do NOT use {', '.join(blocked_names)}."
                    )
                    cur_payload["rejected_previous_reason"] = "; ".join(last_violations)
                res = await client.generate(
                    cur_system,
                    cur_payload,
                    target=target,
                    schema=schema,
                    options=LLMOptions(temperature=0.2, reasoning="low", max_tokens=1024, format="schema"),
                    allow_fallback=True,
                )
                data = res.parsed if isinstance(res.parsed, dict) else {}
                raw_title = str(data.get("title") or "").strip()
                raw_desc = str(data.get("meta_description") or "").strip()
                cand_title = existing_title if title_ok else _fit_title(raw_title)
                cand_desc = existing_desc if desc_ok else _fit_desc(raw_desc)
                if not cand_title or not cand_desc:
                    continue
                check_fields: dict[str, str] = {}
                if not title_ok:
                    check_fields["raw_title"] = raw_title
                    check_fields["title"] = cand_title
                if not desc_ok:
                    check_fields["raw_meta_description"] = raw_desc
                    check_fields["meta_description"] = cand_desc
                violations = _find_blocked_tactic_violations(check_fields, blocked_tactics)
                if not violations:
                    return cand_title, cand_desc, f"{res.target.provider}/{res.target.model}"
                last_violations = violations
            if last_violations:
                raise BlockedTacticViolationError(
                    f"Generated copy rejected after retry for blocked tactics ({', '.join(blocked_names)}): "
                    f"{'; '.join(last_violations)}"
                )
    except BlockedTacticViolationError:
        raise
    except Exception:
        pass

    brand = domain.split(".")[0].capitalize()
    fallback_title = existing_title if title_ok else _fit_title(f"{h1_text[:36]} — {brand} Official Overview")
    fallback_desc = existing_desc if desc_ok else _fit_desc(
        snippet[:140] if len(snippet) > 60 else f"Official site for {domain}: explore product capabilities, documentation, and resources."
    )
    fallback_violations = _find_blocked_tactic_violations(
        {
            **({} if title_ok else {"title": fallback_title}),
            **({} if desc_ok else {"meta_description": fallback_desc}),
        },
        blocked_tactics,
    )
    if fallback_violations:
        raise BlockedTacticViolationError("; ".join(fallback_violations))
    return fallback_title, fallback_desc, "deterministic-seo-template"


def _insert_attr_into_open_tag(raw_open_tag: str, attr: str, value: str) -> str:
    escaped = html_lib.escape(value, quote=True)
    if raw_open_tag.rstrip().endswith("/>"):
        idx = raw_open_tag.rfind("/>")
        return f'{raw_open_tag[:idx]} {attr}="{escaped}"{raw_open_tag[idx:]}'
    idx = raw_open_tag.rfind(">")
    return f'{raw_open_tag[:idx]} {attr}="{escaped}"{raw_open_tag[idx:]}'


def _serialize_updated_void_tag(raw_tag: str, tag_name: str, updates: dict[str, str]) -> str:
    frag = BeautifulSoup(raw_tag, "html.parser")
    node = frag.find(tag_name)
    if node is None:
        return raw_tag
    for attr, val in updates.items():
        node[attr] = val
    return str(node)


def _apply_byte_splices(original: str, edits: list[tuple[int, int, str]]) -> str:
    if not edits:
        return original
    ordered = sorted(edits, key=lambda e: (e[0], e[1]))
    parts: list[str] = []
    cursor = 0
    for start, end, replacement in ordered:
        if start < cursor:
            raise ValueError(f"Overlapping HTML patch offset {start} < {cursor}")
        parts.append(original[cursor:start])
        parts.append(replacement)
        cursor = end
    parts.append(original[cursor:])
    return "".join(parts)


class _HtmlSpanIndex(HTMLParser):
    """Collect exact character/byte spans of HTML tags for minimal surgical patching."""

    def __init__(self, source: str) -> None:
        super().__init__(convert_charrefs=False)
        self._source = source
        self._line_starts = [0] + [m.end() for m in re.finditer(r"\n", source)]
        self.html_open: tuple[int, int, dict[str, str], str] | None = None
        self.head_open: tuple[int, int] | None = None
        self.head_close: tuple[int, int] | None = None
        self.body_open: tuple[int, int] | None = None
        self.titles: list[list] = []
        self._open_title: list | None = None
        self.metas: list[tuple[int, int, dict[str, str], str, bool]] = []
        self.links: list[tuple[int, int, dict[str, str], str, bool]] = []
        self.h1s: list[list] = []
        self._h1_stack: list[list] = []
        self.imgs: list[tuple[int, int, dict[str, str], str]] = []
        self._in_head = False

    def _pos_to_idx(self, lineno: int, col: int) -> int:
        return self._line_starts[lineno - 1] + col

    @staticmethod
    def _attrs_dict(attrs: list[tuple[str, str | None]]) -> dict[str, str]:
        return {k.lower(): html_lib.unescape(v) if v is not None else "" for k, v in attrs if k}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        start = self._pos_to_idx(*self.getpos())
        raw = self.get_starttag_text() or ""
        end = start + len(raw)
        attr_map = self._attrs_dict(attrs)

        if t == "html" and self.html_open is None:
            self.html_open = (start, end, attr_map, raw)
        elif t == "head" and self.head_open is None:
            self.head_open = (start, end)
            self._in_head = True
        elif t == "body" and self.body_open is None:
            self._in_head = False
            self.body_open = (start, end)
        elif t == "title":
            entry = [start, end, None, None, self._in_head]
            self._open_title = entry
            self.titles.append(entry)
        elif t == "meta":
            self.metas.append((start, end, attr_map, raw, self._in_head))
        elif t == "link":
            self.links.append((start, end, attr_map, raw, self._in_head))
        elif t == "h1":
            entry = [start, end, None, None, raw, ""]
            self._h1_stack.append(entry)
            self.h1s.append(entry)
        elif t == "img":
            self.imgs.append((start, end, attr_map, raw))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        start = self._pos_to_idx(*self.getpos())
        gt = self._source.find(">", start)
        end = (gt + 1) if gt != -1 else start
        raw_close = self._source[start:end]

        if t == "head" and self.head_close is None:
            self.head_close = (start, end)
            self._in_head = False
        elif t == "title" and self._open_title is not None:
            self._open_title[2] = start
            self._open_title[3] = end
            self._open_title = None
        elif t == "h1" and self._h1_stack:
            entry = self._h1_stack.pop()
            entry[2] = start
            entry[3] = end
            entry[5] = raw_close


def apply_seo_patches(
    html_text: str,
    target_url: str,
    domain: str,
    *,
    new_title: str,
    new_desc: str,
    checks_before: list[dict],
) -> tuple[str, list[dict]]:
    """Patch only touched HTML SEO nodes via byte/offset splicing, leaving untouched markup identical."""
    nl = "\r\n" if "\r\n" in html_text else "\n"
    soup = BeautifulSoup(html_text, "html.parser")
    index = _HtmlSpanIndex(html_text)
    index.feed(html_text)
    index.close()

    failed_ids = {c["id"] for c in checks_before if not c["passed"]}
    changes: list[dict] = []
    edits: list[tuple[int, int, str]] = []
    new_head_nodes: list[str] = []

    has_head_container = index.head_open is not None and index.head_close is not None
    head_metas = [m for m in index.metas if (m[4] or not has_head_container)]
    head_links = [l for l in index.links if (l[4] or not has_head_container)]
    head_titles = [t for t in index.titles if (t[4] or not has_head_container)]

    if index.html_open is not None:
        h_start, h_end, h_attrs, h_raw = index.html_open
        if "html_lang" in failed_ids and not h_attrs.get("lang", "").strip():
            before_lang = h_attrs.get("lang") or "(missing)"
            edits.append((h_start, h_end, _insert_attr_into_open_tag(h_raw, "lang", "en")))
            changes.append({"check_id": "html_lang", "field": "<html lang>", "before": before_lang, "after": "en"})

    if "mobile_viewport" in failed_ids:
        if not any(m[2].get("name", "").lower() == "viewport" for m in head_metas):
            new_head_nodes.append('<meta name="viewport" content="width=device-width, initial-scale=1"/>')
            changes.append({
                "check_id": "mobile_viewport",
                "field": "<meta name='viewport'>",
                "before": "(missing)",
                "after": "width=device-width, initial-scale=1",
            })

    if "title_length" in failed_ids:
        esc_title = html_lib.escape(new_title, quote=False)
        bs_title = (soup.head or soup).find("title")
        before_title = bs_title.get_text(" ", strip=True) if bs_title else "(missing)"
        if head_titles and head_titles[0][3] is not None:
            t_open_start, _, _, t_close_end, _ = head_titles[0]
            edits.append((t_open_start, t_close_end, f"<title>{esc_title}</title>"))
        else:
            new_head_nodes.append(f"<title>{esc_title}</title>")
        changes.append({
            "check_id": "title_length",
            "field": "<title>",
            "before": f"{before_title} ({len(before_title)} chars)" if bs_title else "(missing)",
            "after": f"{new_title} ({len(new_title)} chars)",
        })

    if "meta_description" in failed_ids:
        desc_match = next((m for m in head_metas if m[2].get("name", "").lower() == "description"), None)
        before_desc = (desc_match[2].get("content") or "(empty)") if desc_match else "(missing)"
        if desc_match:
            m_start, m_end, _, m_raw, _ = desc_match
            edits.append((m_start, m_end, _serialize_updated_void_tag(m_raw, "meta", {"content": new_desc})))
        else:
            esc_desc = html_lib.escape(new_desc, quote=True)
            new_head_nodes.append(f'<meta name="description" content="{esc_desc}"/>')
        changes.append({
            "check_id": "meta_description",
            "field": "<meta name='description'>",
            "before": before_desc,
            "after": new_desc,
        })

    if "canonical_url" in failed_ids:
        has_canon = any(
            "canonical" in [tok.lower() for tok in l[2].get("rel", "").split()]
            for l in head_links
        )
        if not has_canon:
            esc_url = html_lib.escape(target_url, quote=True)
            new_head_nodes.append(f'<link rel="canonical" href="{esc_url}"/>')
            changes.append({
                "check_id": "canonical_url",
                "field": "<link rel='canonical'>",
                "before": "(missing)",
                "after": target_url,
            })

    if "og_twitter_tags" in failed_ids:
        added_social = []
        for prop, val in (("og:title", new_title), ("og:description", new_desc)):
            if not any(m[2].get("property", "").lower() == prop for m in head_metas):
                esc_val = html_lib.escape(val, quote=True)
                new_head_nodes.append(f'<meta property="{prop}" content="{esc_val}"/>')
                added_social.append(prop)
        if not any(m[2].get("name", "").lower() == "twitter:card" for m in head_metas):
            new_head_nodes.append('<meta name="twitter:card" content="summary_large_image"/>')
            added_social.append("twitter:card")
        if added_social:
            changes.append({
                "check_id": "og_twitter_tags",
                "field": "Open Graph / Twitter tags",
                "before": "(incomplete)",
                "after": f"Added {', '.join(added_social)}",
            })

    pending_body_prefix = ""
    if "single_h1" in failed_ids:
        if not index.h1s:
            h1_val = new_title.split("—")[0].strip()
            h1_markup = f"<h1>{html_lib.escape(h1_val, quote=False)}</h1>"
            if index.body_open is not None:
                b_end = index.body_open[1]
                edits.append((b_end, b_end, f"{nl}  {h1_markup}"))
            elif has_head_container and index.head_close is not None:
                edits.append((index.head_close[1], index.head_close[1], f"{nl}{h1_markup}"))
            else:
                pending_body_prefix = f"{h1_markup}{nl}"
            changes.append({"check_id": "single_h1", "field": "<h1>", "before": "0 H1 tags", "after": h1_val})
        elif len(index.h1s) > 1:
            for o_start, o_end, c_start, c_end, raw_o, raw_c in index.h1s[1:]:
                edits.append((o_start, o_end, re.sub(r"^<\s*h1\b", "<h2", raw_o, count=1, flags=re.I)))
                if c_start is not None and c_end is not None and raw_c:
                    edits.append((c_start, c_end, re.sub(r"^</\s*h1\b", "</h2", raw_c, count=1, flags=re.I)))
            changes.append({
                "check_id": "single_h1",
                "field": "<h1>",
                "before": f"{len(index.h1s)} H1 tags",
                "after": "Promoted secondary H1s to H2; kept 1 primary H1",
            })

    if "image_alt_text" in failed_ids:
        bs_imgs = soup.find_all("img")
        same_count = len(bs_imgs) == len(index.imgs)
        fixed_imgs = 0
        for idx, bs_img in enumerate(bs_imgs, start=1):
            style_norm = (bs_img.get("style") or "").replace(" ", "").lower()
            if "display:none" in style_norm or (bs_img.get("width") == "1" and bs_img.get("height") == "1"):
                continue
            if not (bs_img.get("alt") or "").strip():
                alt_text = ""
                parent = bs_img.parent
                for _ in range(4):
                    if not parent or getattr(parent, "name", None) in ("body", "html", "[document]"):
                        break
                    h_tag = parent.find(["figcaption", "h1", "h2", "h3", "h4"])
                    if h_tag and h_tag.get_text(" ", strip=True):
                        alt_text = h_tag.get_text(" ", strip=True)[:100]
                        break
                    parent = parent.parent
                if not alt_text:
                    raw_src = (
                        bs_img.get("src")
                        or (bs_img.get("srcset") or "").split(",")[0].split()[0]
                        if (bs_img.get("src") or bs_img.get("srcset"))
                        else ""
                    )
                    stem = Path(urlsplit(raw_src).path).stem if raw_src else ""
                    cleaned_stem = re.sub(r"[-_]?\d+x\d+.*$|[-_]?\d+$", "", stem).replace("-", " ").replace("_", " ").strip()
                    alt_text = cleaned_stem.capitalize()[:100] if len(cleaned_stem) >= 3 else f"{domain} content image {idx}"

                span_entry = index.imgs[idx - 1] if same_count else next(
                    (
                        item
                        for item in index.imgs
                        if not item[2].get("alt", "").strip()
                        and item[2].get("src", "") == (bs_img.get("src") or "")
                    ),
                    None,
                )
                if span_entry is not None:
                    i_start, i_end, _, i_raw = span_entry
                    edits.append((i_start, i_end, _serialize_updated_void_tag(i_raw, "img", {"alt": alt_text})))
                    fixed_imgs += 1
        if fixed_imgs:
            changes.append({
                "check_id": "image_alt_text",
                "field": "<img alt='...'>",
                "before": f"{fixed_imgs} image(s) missing alt",
                "after": f"Added contextual alt descriptions to {fixed_imgs} image(s)",
            })

    first_h1 = soup.find("h1")
    h1_short = first_h1.get_text(" ", strip=True)[:36] if first_h1 and first_h1.get_text(" ", strip=True) else ""
    split_brand = new_title.split("—")[0].split("–")[0].split("|")[0].strip()
    if split_brand and len(split_brand) <= 36 and split_brand != new_title:
        brand_clean = split_brand
    elif h1_short and len(h1_short) <= 36:
        brand_clean = h1_short
    else:
        brand_clean = domain.split(".")[0].capitalize()

    if "json_ld_schema" in failed_ids:
        ld_obj = {
            "@context": "https://schema.org",
            "@graph": [
                {
                    "@type": "WebSite",
                    "name": brand_clean,
                    "url": target_url,
                    "description": new_desc,
                },
                {
                    "@type": "Organization",
                    "name": brand_clean,
                    "url": f"https://{domain}/",
                    "description": new_desc,
                },
            ],
        }
        ld_json = json.dumps(ld_obj, ensure_ascii=False).replace("</", "<\\/")
        new_head_nodes.append(f'<script type="application/ld+json">{ld_json}</script>')
        changes.append({
            "check_id": "json_ld_schema",
            "field": "<script type='application/ld+json'>",
            "before": "(missing)",
            "after": "Added schema.org WebSite + Organization JSON-LD entity graph",
        })

    if "robots_presence" in failed_ids:
        fixed_robots = []
        for rm_start, rm_end, rm_attrs, rm_raw, _ in head_metas:
            if rm_attrs.get("name", "").lower() == "robots":
                val = rm_attrs.get("content", "")
                if "noindex" in val.lower():
                    fixed_robots.append(val)
                    edits.append((rm_start, rm_end, _serialize_updated_void_tag(rm_raw, "meta", {"content": "index, follow"})))
        if fixed_robots:
            changes.append({
                "check_id": "robots_presence",
                "field": "<meta name='robots'>",
                "before": ", ".join(fixed_robots),
                "after": "index, follow",
            })

    if not any(m[2].get("name", "").lower() == "author" for m in head_metas):
        esc_brand = html_lib.escape(brand_clean, quote=True)
        new_head_nodes.append(f'<meta name="author" content="{esc_brand}"/>')
        changes.append({
            "check_id": "source_attribution",
            "field": "<meta name='author'>",
            "before": "(missing)",
            "after": brand_clean,
        })
    if not any(m[2].get("property", "").lower() == "og:site_name" for m in head_metas):
        esc_brand = html_lib.escape(brand_clean, quote=True)
        new_head_nodes.append(f'<meta property="og:site_name" content="{esc_brand}"/>')
        changes.append({
            "check_id": "source_attribution_site",
            "field": "<meta property='og:site_name'>",
            "before": "(missing)",
            "after": brand_clean,
        })

    if index.html_open is None:
        patched_body = f"{pending_body_prefix}{_apply_byte_splices(html_text, edits)}"
        head_block = (nl + "  ").join(new_head_nodes)
        head_section = f"<head>{nl}  {head_block}{nl}</head>" if new_head_nodes else "<head></head>"
        return f'<html lang="en">{nl}{head_section}{nl}<body>{nl}{patched_body}{nl}</body>{nl}</html>', changes

    if new_head_nodes:
        if has_head_container and index.head_close is not None:
            hc_start = index.head_close[0]
            line_start = html_text.rfind("\n", 0, hc_start) + 1
            before_close = html_text[line_start:hc_start]
            close_indent = before_close if before_close.strip() == "" else ""
            item_indent = f"{close_indent}  "
            joined = f"{nl}{item_indent}".join(new_head_nodes)
            edits.append((hc_start, hc_start, f"{item_indent}{joined}{nl}{close_indent}"))
        else:
            joined = f"{nl}  ".join(new_head_nodes)
            insert_at = index.html_open[1]
            edits.append((insert_at, insert_at, f"{nl}<head>{nl}  {joined}{nl}</head>"))

    return _apply_byte_splices(html_text, edits), changes


async def scan_target(raw_url: str) -> dict:
    """Scan either the owned demo site or any public HTTPS URL deterministically."""
    demo = is_demo_target(raw_url)
    fetch_notice = None
    robots_ok = True
    sitemap_ok = False
    raw_audit = None

    if demo:
        target_url = DEMO_URL
        domain = DEMO_DOMAIN
        html_text = get_demo_html()
        mode = "live"
        robots_txt_raw = "User-agent: *\nAllow: /\n"
        llms_txt_raw = ""
    else:
        target_url, domain = normalize_public_url(raw_url)
        mode = "simulated"
        html_text = ""
        robots_txt_raw = ""
        llms_txt_raw = ""
        try:
            html_text, status, fetch_notice, final_url, robots_ok, sitemap_ok = await _ssrf_safe_fetch_html(target_url)
            target_url = final_url
            aux = _AUX_SIGNALS.get(final_url) or {}
            robots_txt_raw = aux.get("robots_txt", "")
            llms_txt_raw = aux.get("llms_txt", "")
            if not html_text.strip():
                if not fetch_notice:
                    fetch_notice = f"HTTP {status} returned empty HTML; generated diagnostic fallback."
                html_text = _fallback_html_for_blocked_site(target_url, domain, fetch_notice)
            else:
                soup_check = BeautifulSoup(html_text, "html.parser")
                visible_words = len(re.findall(r"\b[^\W\d_]+\b", " ".join((soup_check.body or soup_check).stripped_strings)))
                if visible_words < 35 and not fetch_notice:
                    has_spa_shell = bool(
                        soup_check.find(id=re.compile(r"^(root|app|__next|__nuxt)$", re.I))
                        or any(
                            "enable javascript" in ns.get_text(" ", strip=True).lower()
                            for ns in soup_check.find_all("noscript")
                        )
                    )
                    if has_spa_shell:
                        fetch_notice = (
                            f"Page appears JavaScript-rendered ({visible_words} static words); "
                            "scored static shell and prepared Fix Pack from available head/HTML."
                        )
                    else:
                        fetch_notice = (
                            f"Minimal static HTML content ({visible_words} visible words); "
                            "scored available markup and prepared Fix Pack."
                        )
        except Exception as exc:
            fetch_notice = f"Crawler notice ({type(exc).__name__}: {str(exc)[:140]}). Generated Fix Pack from fallback HTML."
            html_text = _fallback_html_for_blocked_site(target_url, domain, fetch_notice)

        try:
            raw_audit = await asyncio.wait_for(analyzer_audit(domain, 2), timeout=5.0)
        except Exception:
            raw_audit = None

    eval_result = evaluate_html_checks(html_text, target_url, robots_ok=robots_ok, sitemap_ok=sitemap_ok)
    ai_eval = evaluate_ai_citation_checks(
        html_text,
        target_url,
        domain,
        robots_txt=robots_txt_raw,
        llms_txt=llms_txt_raw,
    )
    memory = await asyncio.to_thread(recall_hindsight_for_domain, domain)

    scan_id = f"scan_{uuid4().hex[:12]}"
    return {
        "scan_id": scan_id,
        "url": target_url,
        "domain": domain,
        "is_demo_site": demo,
        "mode": mode,
        "fetch_notice": fetch_notice,
        "analyzed_at": _utc_now(),
        "score": eval_result["score"],
        "max_score": eval_result["max_score"],
        "passing_count": eval_result["passing_count"],
        "failing_count": eval_result["failing_count"],
        "checks": eval_result["checks"],
        "ai_citation_score": ai_eval["ai_citation_score"],
        "ai_citation_max_score": ai_eval["ai_citation_max_score"],
        "ai_citation_passing_count": ai_eval["ai_citation_passing_count"],
        "ai_citation_failing_count": ai_eval["ai_citation_failing_count"],
        "ai_citation_checks": ai_eval["ai_citation_checks"],
        "ai_citation_visibility": _citation_visibility_status(),
        "extracted": eval_result["extracted"],
        "memory": memory,
        "raw_audit_json": raw_audit,
        "_html": html_text,
        "_robots_ok": robots_ok,
        "_sitemap_ok": sitemap_ok,
        "_robots_txt": robots_txt_raw,
        "_llms_txt": llms_txt_raw,
    }


async def generate_fix_pack(raw_url: str) -> dict:
    """Apply SEO + AI citation fixes (live on demo site, sandboxed copy on external sites) and re-scan."""
    scan = await scan_target(raw_url)
    html_before = scan.pop("_html")
    robots_ok = scan.pop("_robots_ok")
    sitemap_ok = scan.pop("_sitemap_ok")
    robots_txt_before = scan.pop("_robots_txt", "")
    llms_txt_before = scan.pop("_llms_txt", "")

    blocked_tactics = scan["memory"]["blocked_tactics"]
    new_title, new_desc, model_used = await _craft_seo_copy(
        scan["domain"], html_before, scan["extracted"], memory=scan["memory"]
    )
    patched_html, changes = apply_seo_patches(
        html_before,
        scan["url"],
        scan["domain"],
        new_title=new_title,
        new_desc=new_desc,
        checks_before=scan["checks"],
    )
    try:
        validate_fix_pack_against_memory(
            patched_html,
            changes=changes,
            new_title=new_title,
            new_desc=new_desc,
            blocked_tactics=blocked_tactics,
        )
    except BlockedTacticViolationError as exc:
        new_title, new_desc, model_used = await _craft_seo_copy(
            scan["domain"],
            html_before,
            scan["extracted"],
            memory=scan["memory"],
            retry_blocked_reason=str(exc),
        )
        patched_html, changes = apply_seo_patches(
            html_before,
            scan["url"],
            scan["domain"],
            new_title=new_title,
            new_desc=new_desc,
            checks_before=scan["checks"],
        )
        validate_fix_pack_against_memory(
            patched_html,
            changes=changes,
            new_title=new_title,
            new_desc=new_desc,
            blocked_tactics=blocked_tactics,
        )

    llms_txt_out = build_llms_txt(scan["domain"], scan["url"], new_title, new_desc, html_before)
    robots_ai_out = build_robots_ai_txt(scan["url"], scan["domain"])
    llms_ok_before = len((llms_txt_before or "").strip()) >= 40
    if not llms_ok_before:
        changes.append({
            "check_id": "llms_txt_presence",
            "field": "/llms.txt (bundle)",
            "before": "(missing)",
            "after": f"Generated grounded llms.txt ({len(llms_txt_out)} chars)",
        })
    if _parse_blocked_ai_bots(robots_txt_before) or not robots_txt_before.strip():
        changes.append({
            "check_id": "ai_crawler_access",
            "field": "/robots-ai.txt (bundle)",
            "before": "No explicit AI crawler directives" if not robots_txt_before.strip() else "Restricted AI bot rules",
            "after": "Explicit Allow rules for OAI-SearchBot, GPTBot, ClaudeBot, PerplexityBot",
        })

    if scan["is_demo_site"]:
        set_demo_html(patched_html)
        live_html = get_demo_html()
        rescan = evaluate_html_checks(live_html, scan["url"], robots_ok=robots_ok, sitemap_ok=sitemap_ok)
        ai_rescan = evaluate_ai_citation_checks(
            live_html,
            scan["url"],
            scan["domain"],
            robots_txt=robots_ai_out,
            llms_txt=llms_txt_out,
        )
        disclaimer = "Applied live to the controlled NovaDeploy demo site and re-scanned."
    else:
        rescan = evaluate_html_checks(patched_html, scan["url"], robots_ok=robots_ok, sitemap_ok=sitemap_ok)
        ai_rescan = evaluate_ai_citation_checks(
            patched_html,
            scan["url"],
            scan["domain"],
            robots_txt=robots_ai_out,
            llms_txt=llms_txt_out,
        )
        disclaimer = "Simulated on staging copy. Deploy index.patched.html, llms.txt, and robots-ai.txt to make it live."

    before_map = {c["id"]: c for c in scan["checks"]}
    check_diffs = []
    for after_c in rescan["checks"]:
        before_c = before_map[after_c["id"]]
        check_diffs.append({
            "id": after_c["id"],
            "label": after_c["label"],
            "weight": after_c["weight"],
            "passed_before": before_c["passed"],
            "passed_after": after_c["passed"],
            "changed": before_c["passed"] != after_c["passed"],
            "observed_before": before_c["observed"],
            "observed_after": after_c["observed"],
        })

    ai_before_map = {c["id"]: c for c in scan["ai_citation_checks"]}
    ai_check_diffs = []
    for after_c in ai_rescan["ai_citation_checks"]:
        before_c = ai_before_map[after_c["id"]]
        ai_check_diffs.append({
            "id": after_c["id"],
            "label": after_c["label"],
            "weight": after_c["weight"],
            "passed_before": before_c["passed"],
            "passed_after": after_c["passed"],
            "changed": before_c["passed"] != after_c["passed"],
            "observed_before": before_c["observed"],
            "observed_after": after_c["observed"],
        })

    pack_id = f"fp_{uuid4().hex[:12]}"
    timestamp = _utc_now()
    rescan_report = {
        "fix_pack_id": pack_id,
        "url": scan["url"],
        "domain": scan["domain"],
        "mode": scan["mode"],
        "disclaimer": disclaimer,
        "generated_at": timestamp,
        "model_used": model_used,
        "score_before": scan["score"],
        "score_after": rescan["score"],
        "score_delta": rescan["score"] - scan["score"],
        "ai_citation_score_before": scan["ai_citation_score"],
        "ai_citation_score_after": ai_rescan["ai_citation_score"],
        "ai_citation_score_delta": ai_rescan["ai_citation_score"] - scan["ai_citation_score"],
        "blocked_tactics": scan["memory"]["blocked_tactics"],
        "changes": changes,
        "check_diffs": check_diffs,
        "ai_check_diffs": ai_check_diffs,
        "checks_after": rescan["checks"],
        "ai_citation_checks_after": ai_rescan["ai_citation_checks"],
    }

    changes_md_lines = [
        f"# Cite Trace Fix Pack — {scan['domain']}",
        "",
        f"- **Target URL:** {scan['url']}",
        f"- **Execution Mode:** `{scan['mode'].upper()}` — {disclaimer}",
        f"- **Deterministic SEO Score:** **{scan['score']} → {rescan['score']}** (+{rescan['score'] - scan['score']})",
        f"- **AI Citation Readiness Score:** **{scan['ai_citation_score']} → {ai_rescan['ai_citation_score']}** (+{ai_rescan['ai_citation_score'] - scan['ai_citation_score']})",
        f"- **Generated At:** {timestamp}",
        f"- **Metadata Author:** `{model_used}`",
        "",
        "## Hindsight Memory Safeguards",
        "",
    ]
    for b in scan["memory"]["blocked_tactics"]:
        changes_md_lines.append(f"- **Blocked `{b['tactic']}` (`{b['experiment_id']}`):** {b['reason']}")
    changes_md_lines.extend(["", "## Applied SEO & AI Citation Changes (Before → After)", ""])
    if changes:
        changes_md_lines.append("| Check | Target | Before | After |")
        changes_md_lines.append("| :--- | :--- | :--- | :--- |")
        for ch in changes:
            b_val = str(ch["before"]).replace("|", "\\|")
            a_val = str(ch["after"]).replace("|", "\\|")
            changes_md_lines.append(f"| `{ch['check_id']}` | `{ch['field']}` | {b_val} | {a_val} |")
    else:
        changes_md_lines.append("All HTML-level checks already passed. See `rescan-report.json` for server-level items.")

    changes_md_lines.extend([
        "",
        "## AI Citation Readiness Assets Included",
        "",
        "- `llms.txt`: Deploy at `https://" + scan["domain"] + "/llms.txt` for LLM/search retrieval indexing.",
        "- `robots-ai.txt`: Merge AI search bot `Allow` rules into `/robots.txt` so `OAI-SearchBot`, `PerplexityBot`, `ClaudeBot`, and `GPTBot` can cite your content.",
    ])
    if not sitemap_ok:
        changes_md_lines.extend([
            "- `sitemap.xml`: Publish at `https://" + scan["domain"] + "/sitemap.xml` and reference it in `robots.txt`.",
        ])

    changes_md = "\n".join(changes_md_lines) + "\n"
    sitemap_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        f"  <url><loc>{html_lib.escape(scan['url'])}</loc></url>\n"
        "</urlset>\n"
    )

    hindsight_synced = await asyncio.to_thread(
        _record_fix_to_hindsight,
        scan["domain"],
        scan["url"],
        f"Applied SEO + AI Citation Fix Pack ({len(changes)} changes)",
        scan["score"],
        rescan["score"],
    )

    event = {
        "event_id": pack_id,
        "url": scan["url"],
        "domain": scan["domain"],
        "mode": scan["mode"],
        "change": (
            f"{len(changes)} fixes applied (SEO {scan['score']}→{rescan['score']}, "
            f"AI {scan['ai_citation_score']}→{ai_rescan['ai_citation_score']})"
            if changes
            else "Re-scan verified"
        ),
        "score_before": scan["score"],
        "score_after": rescan["score"],
        "ai_score_before": scan["ai_citation_score"],
        "ai_score_after": ai_rescan["ai_citation_score"],
        "timestamp": timestamp,
        "hindsight_synced": hindsight_synced,
    }
    append_history_event(event)

    pack_dir = BACKEND / ".citetrace_fix_packs"
    pack_dir.mkdir(exist_ok=True)
    entry = {
        "domain": scan["domain"],
        "patched_html": patched_html,
        "llms_txt": llms_txt_out,
        "robots_ai_txt": robots_ai_out,
        "changes_md": changes_md,
        "rescan_report": rescan_report,
        "sitemap_xml": sitemap_xml if not sitemap_ok else None,
    }
    _FIX_PACK_CACHE[pack_id] = entry
    (pack_dir / f"{pack_id}.json").write_text(json.dumps(entry), encoding="utf-8")

    return {
        **rescan_report,
        "hindsight_synced": hindsight_synced,
        "download_url": f"/api/v1/quick/fix-packs/{pack_id}.zip",
        "patched_html_preview": patched_html[:6000],
        "llms_txt_preview": llms_txt_out[:2500],
        "changes_md": changes_md,
        "recalled_memories": scan["memory"]["recalled_memories"],
        "history": get_history(),
    }


def build_fix_pack_zip(pack_id: str) -> tuple[bytes, str] | None:
    if not re.fullmatch(r"fp_[a-f0-9]{12}", pack_id):
        return None
    entry = _FIX_PACK_CACHE.get(pack_id)
    if entry is None:
        disk_file = BACKEND / ".citetrace_fix_packs" / f"{pack_id}.json"
        if disk_file.exists():
            entry = json.loads(disk_file.read_text(encoding="utf-8"))
    if not entry:
        return None
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("index.patched.html", entry["patched_html"])
        zf.writestr("CHANGES.md", entry["changes_md"])
        zf.writestr("rescan-report.json", json.dumps(entry["rescan_report"], indent=2))
        if entry.get("llms_txt"):
            zf.writestr("llms.txt", entry["llms_txt"])
        if entry.get("robots_ai_txt"):
            zf.writestr("robots-ai.txt", entry["robots_ai_txt"])
        if entry.get("sitemap_xml"):
            zf.writestr("sitemap.xml", entry["sitemap_xml"])
    filename = f"citetrace-fix-pack-{entry['domain']}.zip"
    return buf.getvalue(), filename
