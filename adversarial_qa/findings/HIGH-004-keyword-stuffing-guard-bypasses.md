# HIGH-004 — Keyword-Stuffing Guard Bypassed by 2-Letter Terms & Homoglyphs

- **Severity:** High
- **Certainty:** `[Certain]`
- **Component:** [`backend/services/quick_flow.py`](../../backend/services/quick_flow.py) (`_avoid_keyword_stuffing`)

## Reproduction Steps
Run `quick_flow._avoid_keyword_stuffing()` on:
- `"ai ai ai ai ai ai ai ai tools guide"`
- `"b\u0435st b\u0435st best \u0430pp app app cloud"` (Cyrillic U+0435 / U+0430)

## Expected Result
Both repeated 2-letter SEO keywords (`ai`) and confusable homoglyph repetitions should trigger `blocked_by_guard: true`.

## Actual Result
Observed in `part2_3_out.json`:
- `two_char_loop`: `"blocked_by_guard": false` (regex `[a-z0-9]{3,}` ignores all 2-character terms).
- `cyrillic_homoglyph`: `"blocked_by_guard": false` (non-ASCII characters stripped before frequency count).
- Synonyms (`"fast quick rapid speedy swift"`) also pass (`"blocked_by_guard": false`).
