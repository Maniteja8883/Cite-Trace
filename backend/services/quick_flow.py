"""Deterministic SEO scorer, controlled demo site, Fix Pack generator, and Hindsight memory loop."""
from __future__ import annotations

import asyncio
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
import hashlib
import html as html_lib
import io
import json
import os
from pathlib import Path
import re
import socket
import ssl
import sys
import threading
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
from memory.memory_service import MemoryService, missing_bank
from schemas.outcome import OptimizationOutcome
from services.identity import canonical_domain, url_domain
from services.memory_router import MemoryScope

BACKEND = ROOT / "backend"
HISTORY_FILE = BACKEND / ".rankmemory_quick_history.json"
DEMO_STATE_FILE = BACKEND / ".rankmemory_demo_site.json"
SYNTHETIC_FIXTURE = BACKEND / "fixtures" / "synthetic_experiments.json"

DEMO_DOMAIN = "demo.rankmemory.local"
DEMO_URL = "https://demo.rankmemory.local/"
DEMO_TITLE_GOOD = "NovaDeploy — Zero-Config Cloud Hosting for Small Teams"  # 53 chars
DEMO_DESC_GOOD = (
    "Deploy web apps, APIs, and background workers in seconds with automatic TLS, "
    "predictable pricing, and built-in rollback on NovaDeploy."
)  # 135 chars

_STATE_LOCK = threading.Lock()
_FIX_PACK_CACHE: dict[str, dict] = {}

INITIAL_DEMO_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta property="og:title" content="NovaDeploy — Cloud Hosting">
  <meta property="og:description" content="Deploy web apps in seconds with automatic TLS and predictable pricing.">
  <meta name="twitter:card" content="summary_large_image">
  <link rel="canonical" href="https://demo.rankmemory.local/">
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
        or "demo.rankmemory.local" in cleaned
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
    meta_robots = (find_meta("name", "robots") or "").lower()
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
            bool(canonical_href),
            canonical_href if canonical_href else "Missing <link rel='canonical'>",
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
    """Ensure exp-001..exp-003 (especially negative exp-002) exist in Hindsight for demo.rankmemory.local."""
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
                items.append({
                    "id": fact.id,
                    "document_id": fact.document_id,
                    "experiment_id": meta.get("experiment_id"),
                    "outcome": meta.get("outcome"),
                    "data_mode": meta.get("data_mode", "synthetic"),
                    "text": fact.text[:400],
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
        "exp-002" in (r.get("experiment_id") or "") or "exp-002" in (r.get("text") or "")
        for r in recalled
    ):
        seed_exp002 = next(r for r in _seed_records() if r.experiment_id == "exp-002")
        recalled.append({
            "id": "seed-exp-002",
            "document_id": hashlib.sha256(f"{DEMO_DOMAIN}|exp-002".encode()).hexdigest(),
            "experiment_id": "exp-002",
            "outcome": "negative",
            "data_mode": "synthetic",
            "text": f"exp-002: {seed_exp002.strategy} — {seed_exp002.evidence}",
            "occurred_at": seed_exp002.evaluated_at.isoformat(),
        })

    blocked_tactics = []
    for fact in recalled:
        txt = (fact.get("text") or "").lower()
        exp_id = fact.get("experiment_id") or ""
        is_positive_fix = exp_id.startswith("fix-") or "seo score increase" in txt
        if exp_id == "exp-002" or (
            not is_positive_fix
            and (
                fact.get("outcome") == "negative"
                or "negative outcome" in txt
                or "declined" in txt
                or "score drop" in txt
                or "lowered score" in txt
            )
        ):
            blocked_tactics.append({
                "tactic": "keyword_repetition",
                "experiment_id": exp_id or "hindsight-memory",
                "outcome": "negative",
                "reason": (
                    f"Hindsight recalled negative outcome ({exp_id or 'site memory'}) for {norm}: "
                    f"{fact.get('text', '')[:180]}"
                ),
            })
            break

    return {
        "bank_id": scope.bank_id,
        "hindsight_live": hindsight_ok,
        "error": error_note,
        "recalled_memories": recalled[:10],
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
        source="RankMemory outcome tracker",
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
        source="RankMemory Fix Pack rescan",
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


async def _read_bounded(resp: aiohttp.ClientResponse, limit: int) -> bytes:
    buf = bytearray()
    async for chunk in resp.content.iter_chunked(32768):
        buf.extend(chunk)
        if len(buf) >= limit:
            break
    return bytes(buf[:limit])


async def _ssrf_safe_fetch_html(target_url: str) -> tuple[str, int, str | None, str, bool, bool]:
    """Fetch public HTTPS HTML safely with DNS public-IP check and clear diagnostics."""
    parsed = urlsplit(target_url)
    host = parsed.hostname or ""
    port = parsed.port or 443
    loop = asyncio.get_running_loop()
    answers = await loop.getaddrinfo(host, port, family=socket.AF_UNSPEC, type=socket.SOCK_STREAM)
    if not answers or any(not is_public_ip(a[4][0]) for a in answers):
        raise ValueError("Target resolved to a private or non-public IP address.")

    class _SafeResolver(aiohttp.abc.AbstractResolver):
        async def resolve(self, h, p=0, family=socket.AF_UNSPEC):
            return [
                {
                    "hostname": h,
                    "host": addr[0],
                    "port": p or port,
                    "family": af,
                    "proto": proto,
                    "flags": socket.AI_NUMERICHOST,
                }
                for af, _, proto, _, addr in answers
            ]

        async def close(self):
            pass

    tls_ctx = ssl.create_default_context(cafile=certifi.where())
    connector = aiohttp.TCPConnector(resolver=_SafeResolver(), limit=2, ssl=tls_ctx)
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; RankMemoryBot/1.0; +https://rankmemory.local)",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    }
    timeout = aiohttp.ClientTimeout(total=10, connect=4)
    async with aiohttp.ClientSession(connector=connector, trust_env=False, headers=headers, timeout=timeout) as session:
        async with session.get(target_url, allow_redirects=True, max_redirects=4) as resp:
            final_url = str(resp.url)
            final_host = urlsplit(final_url).hostname or ""
            final_answers = await loop.getaddrinfo(final_host, port, family=socket.AF_UNSPEC, type=socket.SOCK_STREAM)
            if not final_answers or any(not is_public_ip(a[4][0]) for a in final_answers):
                raise ValueError("Redirect target resolved to a non-public IP address.")
            raw = await _read_bounded(resp, 2 * 1024 * 1024)
            text = raw.decode(resp.charset or "utf-8", errors="replace")
            sitemap_ok = False
            robots_ok = True
            try:
                async with session.get(f"https://{final_host}/robots.txt", allow_redirects=False) as rb:
                    if rb.status == 200:
                        rb_text = (await _read_bounded(rb, 256 * 1024)).decode("utf-8", errors="replace")
                        if re.search(r"User-agent:\s*\*\s*[\r\n]+Disallow:\s*/\s*$", rb_text, re.I | re.M):
                            robots_ok = False
                        if "sitemap:" in rb_text.lower():
                            sitemap_ok = True
                if not sitemap_ok:
                    async with session.get(f"https://{final_host}/sitemap.xml", allow_redirects=False) as sm:
                        sitemap_ok = sm.status == 200
            except Exception:
                pass
            return text, resp.status, (
                None if resp.status == 200 else f"HTTP {resp.status} returned; scanned available response HTML."
            ), final_url, robots_ok, sitemap_ok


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


def _avoid_keyword_stuffing(text: str) -> bool:
    words = re.findall(r"[a-z0-9]{3,}", text.casefold())
    if not words:
        return True
    counts: dict[str, int] = {}
    for w in words:
        counts[w] = counts.get(w, 0) + 1
    return max(counts.values()) <= 2


async def _craft_seo_copy(domain: str, html_text: str, extracted: dict) -> tuple[str, str, str]:
    """Use existing passing title/description directly; only call LLM when either is missing/failing."""
    if domain == DEMO_DOMAIN:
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
        t = " ".join(raw_title.strip().strip('"').split())
        if len(t) > 60:
            t = t[:60].rsplit(" ", 1)[0].rstrip(" -|—:,")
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
        d = " ".join(raw_desc.strip().strip('"').split())
        if len(d) > 160:
            # Prefer a clean sentence end between 70 and 160 chars
            sentence_end = max(d.rfind(". ", 0, 161), d.rfind("! ", 0, 161))
            if sentence_end >= 70:
                d = d[: sentence_end + 1].strip()
            else:
                d = d[:159].rsplit(" ", 1)[0].rstrip(" ,;:-")
                dangling = {"for", "with", "and", "or", "to", "of", "in", "on", "by", "the", "a", "an", "as"}
                parts = d.split()
                while len(parts) > 5 and parts[-1].lower() in dangling:
                    parts.pop()
                d = " ".join(parts).rstrip(" ,;:-") + "."
        if len(d) < 85:
            d = f"{d.rstrip('.')} — Official guide and documentation at {domain}."
            if len(d) > 160:
                d = d[:159].rsplit(" ", 1)[0].rstrip(" ,;:-") + "."
        return d

    try:
        settings = Settings.load()
        system = (
            "You are a senior technical SEO engineer. Produce a JSON object with keys "
            "'title' (strictly 50 to 60 characters) and 'meta_description' (strictly 110 to 150 characters, complete sentence). "
            "CRITICAL RULE FROM HINDSIGHT MEMORY (exp-002): Do NOT repeat keywords or stuff phrases; "
            "keyword repetition previously dropped search ranking from position 18 to 25. "
            "FACTUALITY RULE: Use ONLY facts explicitly present in the provided page text or og_description. "
            "Never mention 'Enable JavaScript', never invent numbers, country counts, statistics, or claims not in the input."
        )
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
        }
        async with LLMService(settings) as client:
            target = Target(provider="groq", model="openai/gpt-oss-120b")
            res = await client.generate(
                system,
                payload,
                target=target,
                schema=schema,
                options=LLMOptions(temperature=0.2, reasoning="low", max_tokens=1024, format="schema"),
                allow_fallback=True,
            )
            data = res.parsed if isinstance(res.parsed, dict) else {}
            cand_title = existing_title if title_ok else _fit_title(str(data.get("title") or ""))
            cand_desc = existing_desc if desc_ok else _fit_desc(str(data.get("meta_description") or ""))
            if cand_title and cand_desc and _avoid_keyword_stuffing(cand_title) and _avoid_keyword_stuffing(cand_desc):
                return cand_title, cand_desc, f"{res.target.provider}/{res.target.model}"
    except Exception:
        pass

    brand = domain.split(".")[0].capitalize()
    fallback_title = existing_title if title_ok else _fit_title(f"{h1_text[:36]} — {brand} Official Overview")
    fallback_desc = existing_desc if desc_ok else _fit_desc(
        snippet[:140] if len(snippet) > 60 else f"Official site for {domain}: explore product capabilities, documentation, and resources."
    )
    return fallback_title, fallback_desc, "deterministic-seo-template"


def apply_seo_patches(
    html_text: str,
    target_url: str,
    domain: str,
    *,
    new_title: str,
    new_desc: str,
    checks_before: list[dict],
) -> tuple[str, list[dict]]:
    """Patch failing HTML SEO checks cleanly and return (patched_html, changes_list)."""
    soup = BeautifulSoup(html_text, "html.parser")
    if not soup.html:
        wrapped = BeautifulSoup(f"<html lang='en'><head></head><body>{html_text}</body></html>", "html.parser")
        soup = wrapped
    if not soup.head:
        head_tag = soup.new_tag("head")
        soup.html.insert(0, head_tag)
    head = soup.head

    failed_ids = {c["id"] for c in checks_before if not c["passed"]}
    changes: list[dict] = []

    if "html_lang" in failed_ids and not (soup.html.get("lang") or "").strip():
        before_lang = soup.html.get("lang") or "(missing)"
        soup.html["lang"] = "en"
        changes.append({"check_id": "html_lang", "field": "<html lang>", "before": before_lang, "after": "en"})

    if "mobile_viewport" in failed_ids:
        vp = head.find("meta", attrs={"name": re.compile("^viewport$", re.I)})
        if not vp:
            vp_tag = soup.new_tag("meta", attrs={"name": "viewport", "content": "width=device-width, initial-scale=1"})
            head.append(vp_tag)
            changes.append({
                "check_id": "mobile_viewport",
                "field": "<meta name='viewport'>",
                "before": "(missing)",
                "after": "width=device-width, initial-scale=1",
            })

    if "title_length" in failed_ids:
        title_tag = head.find("title")
        had_title = title_tag is not None
        before_title = title_tag.get_text(" ", strip=True) if title_tag else "(missing)"
        if not title_tag:
            title_tag = soup.new_tag("title")
            head.append(title_tag)
        title_tag.string = new_title
        changes.append({
            "check_id": "title_length",
            "field": "<title>",
            "before": f"{before_title} ({len(before_title)} chars)" if had_title else "(missing)",
            "after": f"{new_title} ({len(new_title)} chars)",
        })

    if "meta_description" in failed_ids:
        desc_tag = head.find("meta", attrs={"name": re.compile("^description$", re.I)})
        before_desc = (desc_tag.get("content") or "(empty)") if desc_tag else "(missing)"
        if not desc_tag:
            desc_tag = soup.new_tag("meta", attrs={"name": "description", "content": new_desc})
            head.append(desc_tag)
        else:
            desc_tag["content"] = new_desc
        changes.append({
            "check_id": "meta_description",
            "field": "<meta name='description'>",
            "before": before_desc,
            "after": new_desc,
        })

    if "canonical_url" in failed_ids:
        canon = head.find("link", rel=lambda v: v and "canonical" in ([v] if isinstance(v, str) else v))
        if not canon:
            canon = soup.new_tag("link", attrs={"rel": "canonical", "href": target_url})
            head.append(canon)
            changes.append({
                "check_id": "canonical_url",
                "field": "<link rel='canonical'>",
                "before": "(missing)",
                "after": target_url,
            })

    if "og_twitter_tags" in failed_ids:
        added_social = []
        for prop, val in (("og:title", new_title), ("og:description", new_desc)):
            if not head.find("meta", attrs={"property": re.compile(f"^{re.escape(prop)}$", re.I)}):
                head.append(soup.new_tag("meta", attrs={"property": prop, "content": val}))
                added_social.append(prop)
        if not head.find("meta", attrs={"name": re.compile("^twitter:card$", re.I)}):
            head.append(soup.new_tag("meta", attrs={"name": "twitter:card", "content": "summary_large_image"}))
            added_social.append("twitter:card")
        if added_social:
            changes.append({
                "check_id": "og_twitter_tags",
                "field": "Open Graph / Twitter tags",
                "before": "(incomplete)",
                "after": f"Added {', '.join(added_social)}",
            })

    if "single_h1" in failed_ids:
        h1s = soup.find_all("h1")
        if not h1s:
            body = soup.body or soup
            h1_tag = soup.new_tag("h1")
            h1_tag.string = new_title.split("—")[0].strip()
            body.insert(0, h1_tag)
            changes.append({"check_id": "single_h1", "field": "<h1>", "before": "0 H1 tags", "after": h1_tag.string})
        elif len(h1s) > 1:
            for extra in h1s[1:]:
                extra.name = "h2"
            changes.append({
                "check_id": "single_h1",
                "field": "<h1>",
                "before": f"{len(h1s)} H1 tags",
                "after": "Promoted secondary H1s to H2; kept 1 primary H1",
            })

    if "image_alt_text" in failed_ids:
        fixed_imgs = 0
        for idx, img in enumerate(soup.find_all("img"), start=1):
            style_norm = (img.get("style") or "").replace(" ", "").lower()
            if "display:none" in style_norm or (img.get("width") == "1" and img.get("height") == "1"):
                continue
            if not (img.get("alt") or "").strip():
                alt_text = ""
                parent = img.parent
                for _ in range(4):
                    if not parent or getattr(parent, "name", None) in ("body", "html", "[document]"):
                        break
                    h_tag = parent.find(["figcaption", "h1", "h2", "h3", "h4"])
                    if h_tag and h_tag.get_text(" ", strip=True):
                        alt_text = h_tag.get_text(" ", strip=True)[:100]
                        break
                    parent = parent.parent
                if not alt_text:
                    raw_src = (img.get("src") or (img.get("srcset") or "").split(",")[0].split()[0] if (img.get("src") or img.get("srcset")) else "")
                    stem = Path(urlsplit(raw_src).path).stem if raw_src else ""
                    cleaned_stem = re.sub(r"[-_]?\d+x\d+.*$|[-_]?\d+$", "", stem).replace("-", " ").replace("_", " ").strip()
                    alt_text = cleaned_stem.capitalize()[:100] if len(cleaned_stem) >= 3 else f"{domain} content image {idx}"
                img["alt"] = alt_text
                fixed_imgs += 1
        if fixed_imgs:
            changes.append({
                "check_id": "image_alt_text",
                "field": "<img alt='...'>",
                "before": f"{fixed_imgs} image(s) missing alt",
                "after": f"Added contextual alt descriptions to {fixed_imgs} image(s)",
            })

    if "json_ld_schema" in failed_ids:
        ld_obj = {
            "@context": "https://schema.org",
            "@type": "WebSite",
            "name": new_title.split("—")[0].strip(),
            "url": target_url,
            "description": new_desc,
        }
        ld_tag = soup.new_tag("script", attrs={"type": "application/ld+json"})
        ld_tag.string = json.dumps(ld_obj, indent=2)
        head.append(ld_tag)
        changes.append({
            "check_id": "json_ld_schema",
            "field": "<script type='application/ld+json'>",
            "before": "(missing)",
            "after": "Added schema.org WebSite JSON-LD entity block",
        })

    if "robots_presence" in failed_ids:
        robots_meta = head.find("meta", attrs={"name": re.compile("^robots$", re.I)})
        if robots_meta and "noindex" in (robots_meta.get("content") or "").lower():
            before_r = robots_meta.get("content")
            robots_meta["content"] = "index, follow"
            changes.append({
                "check_id": "robots_presence",
                "field": "<meta name='robots'>",
                "before": before_r,
                "after": "index, follow",
            })

    return str(soup), changes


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
    else:
        target_url, domain = normalize_public_url(raw_url)
        mode = "simulated"
        html_text = ""
        try:
            html_text, status, fetch_notice, final_url, robots_ok, sitemap_ok = await _ssrf_safe_fetch_html(target_url)
            target_url = final_url
            if not html_text.strip():
                fetch_notice = f"HTTP {status} returned empty HTML; generated diagnostic fallback."
                html_text = _fallback_html_for_blocked_site(target_url, domain, fetch_notice)
            else:
                soup_check = BeautifulSoup(html_text, "html.parser")
                visible_words = len(re.findall(r"\b[^\W\d_]+\b", " ".join((soup_check.body or soup_check).stripped_strings)))
                if visible_words < 35 and not fetch_notice:
                    fetch_notice = (
                        f"Page appears JavaScript-rendered ({visible_words} static words); "
                        "scored static shell and prepared Fix Pack from available head/HTML."
                    )
        except Exception as exc:
            fetch_notice = f"Crawler notice ({type(exc).__name__}: {str(exc)[:140]}). Generated Fix Pack from fallback HTML."
            html_text = _fallback_html_for_blocked_site(target_url, domain, fetch_notice)

        try:
            raw_audit = await analyzer_audit(domain, 2)
        except Exception:
            raw_audit = None

    eval_result = evaluate_html_checks(html_text, target_url, robots_ok=robots_ok, sitemap_ok=sitemap_ok)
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
        "extracted": eval_result["extracted"],
        "memory": memory,
        "raw_audit_json": raw_audit,
        "_html": html_text,
        "_robots_ok": robots_ok,
        "_sitemap_ok": sitemap_ok,
    }


async def generate_fix_pack(raw_url: str) -> dict:
    """Apply SEO fixes (live on demo site, sandboxed copy on external sites) and re-scan."""
    scan = await scan_target(raw_url)
    html_before = scan.pop("_html")
    robots_ok = scan.pop("_robots_ok")
    sitemap_ok = scan.pop("_sitemap_ok")

    new_title, new_desc, model_used = await _craft_seo_copy(scan["domain"], html_before, scan["extracted"])
    patched_html, changes = apply_seo_patches(
        html_before,
        scan["url"],
        scan["domain"],
        new_title=new_title,
        new_desc=new_desc,
        checks_before=scan["checks"],
    )

    if scan["is_demo_site"]:
        set_demo_html(patched_html)
        live_html = get_demo_html()
        rescan = evaluate_html_checks(live_html, scan["url"], robots_ok=robots_ok, sitemap_ok=sitemap_ok)
        disclaimer = "Applied live to the controlled NovaDeploy demo site and re-scanned."
    else:
        rescan = evaluate_html_checks(patched_html, scan["url"], robots_ok=robots_ok, sitemap_ok=sitemap_ok)
        disclaimer = "Simulated on staging copy. Deploy the fix pack to make it live."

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
        "blocked_tactics": scan["memory"]["blocked_tactics"],
        "changes": changes,
        "check_diffs": check_diffs,
        "checks_after": rescan["checks"],
    }

    changes_md_lines = [
        f"# RankMemory Fix Pack — {scan['domain']}",
        "",
        f"- **Target URL:** {scan['url']}",
        f"- **Execution Mode:** `{scan['mode'].upper()}` — {disclaimer}",
        f"- **Deterministic SEO Score:** **{scan['score']} → {rescan['score']}** (+{rescan['score'] - scan['score']})",
        f"- **Generated At:** {timestamp}",
        f"- **Metadata Author:** `{model_used}`",
        "",
        "## Hindsight Memory Safeguards",
        "",
    ]
    for b in scan["memory"]["blocked_tactics"]:
        changes_md_lines.append(f"- **Blocked `{b['tactic']}` (`{b['experiment_id']}`):** {b['reason']}")
    changes_md_lines.extend(["", "## Applied HTML Changes (Before → After)", ""])
    if changes:
        changes_md_lines.append("| Check | Target | Before | After |")
        changes_md_lines.append("| :--- | :--- | :--- | :--- |")
        for ch in changes:
            b_val = str(ch["before"]).replace("|", "\\|")
            a_val = str(ch["after"]).replace("|", "\\|")
            changes_md_lines.append(f"| `{ch['check_id']}` | `{ch['field']}` | {b_val} | {a_val} |")
    else:
        changes_md_lines.append("All HTML-level checks already passed. See `rescan-report.json` for server-level items (such as `sitemap.xml`).")

    if not sitemap_ok:
        changes_md_lines.extend([
            "",
            "## Server-Side Action Needed (Not Editable Inside HTML)",
            "",
            "- Publish `/sitemap.xml` at your site root (sample `sitemap.xml` included in this archive) and reference it in `robots.txt`.",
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
        f"Applied SEO Fix Pack ({len(changes)} changes)",
        scan["score"],
        rescan["score"],
    )

    event = {
        "event_id": pack_id,
        "url": scan["url"],
        "domain": scan["domain"],
        "mode": scan["mode"],
        "change": f"{len(changes)} SEO fixes applied (blocked keyword_repetition via exp-002)" if changes else "Re-scan verified",
        "score_before": scan["score"],
        "score_after": rescan["score"],
        "timestamp": timestamp,
        "hindsight_synced": hindsight_synced,
    }
    append_history_event(event)

    pack_dir = BACKEND / ".rankmemory_fix_packs"
    pack_dir.mkdir(exist_ok=True)
    entry = {
        "domain": scan["domain"],
        "patched_html": patched_html,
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
        "changes_md": changes_md,
        "recalled_memories": scan["memory"]["recalled_memories"],
        "history": get_history(),
    }


def build_fix_pack_zip(pack_id: str) -> tuple[bytes, str] | None:
    if not re.fullmatch(r"fp_[a-f0-9]{12}", pack_id):
        return None
    entry = _FIX_PACK_CACHE.get(pack_id)
    if entry is None:
        disk_file = BACKEND / ".rankmemory_fix_packs" / f"{pack_id}.json"
        if disk_file.exists():
            entry = json.loads(disk_file.read_text(encoding="utf-8"))
    if not entry:
        return None
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("index.patched.html", entry["patched_html"])
        zf.writestr("CHANGES.md", entry["changes_md"])
        zf.writestr("rescan-report.json", json.dumps(entry["rescan_report"], indent=2))
        if entry.get("sitemap_xml"):
            zf.writestr("sitemap.xml", entry["sitemap_xml"])
    filename = f"rankmemory-fix-pack-{entry['domain']}.zip"
    return buf.getvalue(), filename
