# MED-001 — Relative Canonical Paths & Conflicting `meta[name=robots]` Accepted

- **Severity:** Medium
- **Certainty:** `[Certain]`
- **Component:** [`backend/services/quick_flow.py`](../../backend/services/quick_flow.py) (`evaluate_html_checks`)

## Reproduction Steps
1. Evaluate `<html lang='en'><head><link rel='canonical' href='relative/path'></head><body><h1>H</h1></body></html>`.
2. Evaluate `<html lang='en'><head><meta name='robots' content='index, follow'><meta name='robots' content='noindex'></head><body><h1>H</h1></body></html>`.

## Expected Result
- `canonical_url` should require an absolute `http(s)://` URL.
- `robots_presence` should fail if *any* `<meta name="robots">` tag declares `noindex`.

## Actual Result
Observed in `part1_out.json`:
- `relative_canonical_bad`: `canonical_passed: true` (`observed: "relative/path"`).
- `duplicate_meta_robots_conflict`: `robots_passed: true` (`observed: "Indexable (robots allow + no noindex)"`), because `head.find("meta", ...)` only inspects the first matching `<meta>` tag.
