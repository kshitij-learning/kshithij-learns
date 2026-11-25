# B06 review

Baseline: `docs/ARCHITECTURE_BASELINE.md` v0.11. Brick definition: §15.5, Milestone 1.
Exit criterion: **the cost of the B04/B05 smoke calls explained by the API**; test: API totals against raw `llm_calls` sums (§15.9).

**Result: met on the fake provider; the live run is blocked by Google billing.**

- **Exactness: met.** The integration tests run the B04/B05 smoke traffic through the real gateway into Postgres: live calls, a cache hit, a retry after a 503, a budget stop and three embeddings. Every API figure (calls, cost, each token type, thinking, failed and retry spend, cache hits and savings) equals the raw `llm_calls` SQL sums exactly. Every grouping adds up to the summary. `demo.txt` shows the same in the built image.
- **Live: blocked** (`live.txt`). The live version of the exit test (a real Flash-Lite smoke, its cache hit and a real embedding, explained by the API) is written and ready. But every online Vertex call has returned the billing 403 since about 07:00 UTC, including 15 retries over 30 minutes. The same tiers had passed an hour earlier. This is Google billing eligibility, not our code.

Offline: 391 tests pass (49 new), coverage 99% overall and 99–100% in `src/kshitij/explain/`; ruff and mypy --strict are clean. No new dependencies.

## What was built

| Part | File | Behaviour |
|---|---|---|
| Migration 0009 | `db/sql/0009_decisions_and_estimates.sql` | `decision_log` per §9.2, with the nine kinds checked, `actor` as `system`, `model` or `user:<id>`, and `confidence` between 0 and 1. A trigger refuses UPDATE, DELETE and TRUNCATE. `cost_estimates` holds doc 17's per-unit figures plus S3's chatbot figure, with each estimate's entity type and task prefix. Reversible |
| Decision writing | `llm/ledger.py` `Decision`, `record_decision` | One append per decision; later bricks call it |
| Gateway decisions | `llm/gateway.py` | A `budget_stop` for every refusal (cap, limit, spent, estimate; the record's entity, or the refusal's ledger row) and a `model_route` on a fallback or an open-breaker refusal. Ordinary calls write none |
| Cost queries | `explain/costs.py` | Summary, groups over 12 whitelisted dimensions (largest spend first, paged), entity call lists (paged), and estimate vs actual (cost per distinct entity of the estimate's type, counting only tasks with its prefix) |
| Decisions and explain | `explain/decisions.py` | A filtered list, newest first, with a cursor. Explain walks `inputs_ref` back at most 10 steps, following a cycle once, marking the result `truncated` beyond that and reporting unreadable references; it adds each entity's calls and cost |
| API | `explain/api.py` | The six endpoints. Cost is for ops and admin, per student for admin only; decisions are for ops, admin and faculty. Bad windows, cursors and references return `invalid_query` 422 |
| Windows | `explain/window.py` | UTC calendar days, default the last 30 days, at most 366 |

## Tests

- **Aggregations per dimension:** all 11 open dimensions add up to the summary and are ordered by spend; the pages cover every group exactly once; a service filter and an empty window come back as zero.
- **Estimate vs actual:** five layer calls over three concepts give the actual per node and the ratio to the $0.21 estimate. An embedding of the same concept is *not* counted (wrong prefix). Estimates with no data say "no data yet".
- **Explain chain:** card → misconception → concept, with a cycle back to the card followed once, an unreadable reference reported, cost from the concept's real calls, truncation after 10 steps, and unrelated decisions left out.
- **Decision log:** update, delete and truncate are refused; the database checks the kind, actor and confidence.
- **Gateway decisions:** budget stops with and without an entity, fallback, refusal, and no decision for an ordinary call.
- **HTTP:** the role matrix (faculty may read decisions, not cost; per student is admin only) and every bad-query problem.

## What was not built, and why

- The Ops Console views (B44) and MCP tools (B33) sit on these endpoints.
- Card provenance content arrives when cards are compiled (B25); B06 provides the mechanism.
- Decisions for batch submissions and cache creation that meet an open breaker: those paths raise and are recorded as `llm_calls` rows; they get decision rows when their first callers (B16, B32) need them.

## Deviations from the baseline

- `inputs_ref` is a list (`text[]`), not a single reference: a decision can rest on several things (a card on a misconception and an option). Recorded in v0.11.
- `GET /v1/cost/estimates` is added to §12 (v0.11).
- **The live exit run is blocked** (see Result). The owner accepted B06 on the exact offline match on 25 Nov 2026 ("Yes, commit and PR"); it's recorded in the v0.11 row of §16.

## Dependencies added

None.

## Open questions

1. **Billing (owner action, urgent):** online calls worked around 06:00 UTC and have been refused since about 07:00. Google is treating the billing account as ineligible again. Someone with access to account `…7BFF36` should open its Overview and Payments pages and look for a trial status, a payment problem or a pending verification. If nothing shows, raise a Google Cloud billing support case quoting the error text. Every later brick with a live exit (B10 onwards) depends on this.
2. Doc 17's estimates are on post-introductory rates; the actuals use today's (introductory) prices, so early ratios will read low until 1 Jan 2027.

## If it fails, check

A figure that looks wrong: compare it with the raw `SELECT ... FROM llm_calls` for the same window (UTC days), since every figure is a plain sum. An explain chain that stops early: look at `truncated` and `unreadable_refs`, then the `inputs_ref` of the last decision found.

## The decision I need from you

Either accept B06 on the exact offline match (the live run then reruns unchanged once billing is fixed), or wait for a live pass before the PR.
