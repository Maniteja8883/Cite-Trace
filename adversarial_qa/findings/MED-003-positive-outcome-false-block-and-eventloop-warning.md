# MED-003 — Positive Hindsight Records Without `fix-` Prefix Trigger False Negative Guard & Async Warning

- **Severity:** Medium
- **Certainty:** `[Certain]`
- **Component:** [`backend/services/quick_flow.py`](../../backend/services/quick_flow.py) (`recall_hindsight_for_domain`)

## Reproduction Steps
1. Pass recalled items `{ "experiment_id": "custom-pos-1", "outcome": "positive", "text": "Avoided past declined keyword_repetition; score rose 40->90" }` through `recall_hindsight_for_domain()` filtering.
2. Call synchronous `quick_flow.recall_hindsight_for_domain("clean-b.example")` directly from an active `asyncio` coroutine (`part4_5_6_memory_security_limits.py`).

## Expected Result
Records explicitly labeled `"outcome": "positive"` must never populate `blocked_tactics`, and calling recall should not emit an unawaited coroutine warning.

## Actual Result
Observed in `part4_5_6_out.json`:
- `falsely_triggered_blocked_tactics: ["custom-pos-1", "custom-pos-2"]` because `is_positive_fix` only checks `exp_id.startswith("fix-") or "seo score increase" in txt` rather than `fact.get("outcome") == "positive"`.
- Direct call on active asyncio loop logged: `RuntimeWarning: coroutine 'Hindsight.arecall' was never awaited`.
- Note also `bank_id` hashes `www.example.com` and `example.com` separately (`rankmemory-test-80fc0fb9266db7b8` vs `rankmemory-test-a379a6f6eeafb9a5`), and `example.com` has 10 historical records already stored in the shared cloud Hindsight test bank.
