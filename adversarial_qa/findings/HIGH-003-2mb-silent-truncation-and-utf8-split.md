# HIGH-003 — Silent 2 MB Response Truncation & Multi-Byte UTF-8 Cut

- **Severity:** High
- **Certainty:** `[Certain]`
- **Component:** [`backend/services/quick_flow.py`](../../backend/services/quick_flow.py) (`_read_bounded`, `_ssrf_safe_fetch_html`)

## Reproduction Steps
1. Construct a 2.5 MB HTML document where `<img src='beyond2mb.png'>` (missing `alt`) appears past byte `2,097,152`.
2. Truncate at `_read_bounded(resp, 2 * 1024 * 1024)` and run `evaluate_html_checks`.

## Expected Result
When an HTML page exceeds the 2 MB read cap, `scan_target()` should surface a clear `fetch_notice` warning (`Truncated at 2 MB...`) so downstream scores and memory do not assert missing tags were absent, and avoid emitting `\ufffd` mid-character.

## Actual Result
Observed in `part1_out.json`:
- At `1.5 MB`: `image_alt_text` failed (`0/1 images have alt`).
- Truncated at `2 MB`: `image_alt_text` flipped falsely to `passed: true` (`"0 images (none missing alt)"`) with no truncation flag returned, and byte-slicing across `"🚀"` at byte `2,097,152` produced trailing `\ufffd` (`truncated_mid_char_at_2mb: true`). *(Note: 32 KB streaming chunks reassembled intact before final slicing: `rocket_preserved: true`.)*
