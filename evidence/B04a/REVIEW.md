# B04a review

Baseline: `docs/ARCHITECTURE_BASELINE.md` v0.8. Brick definition: §15.5, Milestone 1.
Exit criterion: **first live Vertex call on the paid path; model names and region confirmed.**

**Result: met for Flash-Lite, accepted by the owner on 25 Nov 2026 for now.** A live `gemini-3.5-flash-lite` call on the `global` endpoint went through the full gateway into a real Postgres ledger: status `ok`, finish `STOP`, 84 input and 6 output tokens, 2.2 s, **$0.0000402** (`live.txt`). On 25 Nov one run also passed the Flash (`reason`) tier. Every other live call, Argon (`author`) included, got Google's 403 "eligible paid billing account". That's a billing-account problem, not a code one: the project is linked to billing and billing is enabled. The owner decided to go ahead on the Flash-Lite pass. The live test for all three tiers reruns once billing is fixed, at the latest as part of B04b's live exit.

Offline: 245 tests pass (79 new), 99% coverage overall, 99.6% in `src/kshitij/llm/`; ruff and mypy --strict are clean. `demo.txt` is a real run in the built image: priced call, cache hit, problem+json error, student refused, and the ledger rows.

## What was built

| Part | File | Behaviour |
|---|---|---|
| Routing | `llm/routing.toml`, `routing.py` | Tier → model, thinking level, concurrency and output cap. `reason` → `gemini-3.8-flash`; `fill` and `chat` → `gemini-3.5-flash-lite` (thinking low); `author` → `gemini-4-argon`. A bad or incomplete table refuses to start |
| Gateway | `llm/gateway.py` | Result cache → budget check → retry(bulkhead(breaker(timeout(provider)))) → finish-reason and schema check. One ledger row per attempt, carrying the trace id. Breaker per model and endpoint; when it's open, falls back to the configured fallback endpoint if one is set (none in dev, per D2) |
| Budget guard | `gateway.py`, `ledger.py` | Daily cap per service (`KSHITIJ_LLM_DAILY_CAP_USD`, default $25) and optional cap per run, both checked **before** the call from today's ledger spend (UTC) |
| Ledger | `db/sql/0006_llm_ledger.sql`, `ledger.py` | `model_prices` (dated, global vs regional, seeded with the v0.8 verified rates including the 30 Nov and 31 Dec changes), `prompt_versions`, `llm_calls`, `llm_results`. Cost = uncached input + cached input at the cache rate + (output + thinking) at the output rate. An unpriced model is never called |
| Result cache | `llm_results` | Keyed on prompt hash, rendered input, model and schema; a hit costs $0 and is still logged as a `cache_hit` row. Failures aren't cached |
| Prompt registry | `llm/prompts.py`, `prompts/<task>/<version>.md` | Prompts render with exactly their variables; each version is registered with its SHA-256, and editing a registered version is refused (a new version is required) |
| Vertex provider | `llm/vertex.py` | `google-genai` on Vertex AI with ADC; JSON schema output, thinking level, output cap; 429/5xx/network errors are retryable, other 4xx aren't; blocked prompts map to `BLOCKED` |
| Fake provider | `llm/fake.py` | Deterministic, free; the default outside staging and prod (`KSHITIJ_LLM_PROVIDER=fake`). Staging and prod refuse to start with it |
| API | `llm/api.py` | `POST /v1/llm/generate` for `ops`/`admin` only. Each gateway error has a stable problem+json code: 402 `budget_exceeded`, 422 `invalid_prompt` / `model_blocked`, 502 `output_truncated` / `schema_invalid` / `model_error`, 503 `model_unavailable` (with `Retry-After`) / `model_busy`, 504 `model_timeout`, 500 `unpriced_model` |

## Tests

- **Routing table:** the shipped table equals the baseline; bad tables are refused.
- **Cost maths across a price change:** seeded rates on both sides of 30 Nov (Argon) and 31 Dec (Flash), global and regional; cached-token and thinking-token billing; no price, no call.
- **Budget stop:** the daily cap stops the call before it's made; a run cap stops only that run; yesterday's spend doesn't count.
- **Breaker fallback:** an open breaker falls back to the other endpoint, or is raised when there is none.
- **Finish-reason handling:** blocked output is raised and never retried; truncation is reported; output that breaks the schema is marked and raised.
- **Retry:** 429/5xx/timeouts are retried and every attempt is a row; client errors aren't retried.
- **Result cache:** a repeat is free; different inputs or tiers miss; failures aren't cached.
- **Prompts:** changing a registered version is refused; path-unsafe names are refused.
- **Integration:** real Postgres for prices, budgets, cache and the endpoint (ops allowed, student 403, problem codes).
- **Live (`-m live`, on demand only, $0.50 cap):** each tier against real Vertex, checked through the ledger row.

## Found and fixed while building

1. **Migrations broke on a `%` in a SQL comment.** SQLAlchemy passed an empty parameter tuple, so psycopg treated `%` as a placeholder. `run_sql` now runs each file on the driver connection with no parameters.
2. **`us-central1` serves none of the three models (404)**, which led to the owner's D2 decision: `global` for all tiers (v0.8).

## What was not built, and why

- Batch API and explicit context caching: that's B04b (v0.8 split).
- Metrics dashboards for breaker state and spend: telemetry spans and ledger rows are in place; the Ops Console is B44, and the cost API is B06.
- Live runs for `reason` and `author` are still pending billing eligibility (see Result).

## Deviations from the baseline

- **Exit criterion met on one tier.** The owner approved this on 25 Nov 2026 ("if its passing with flash-lite lets test and go ahead for now"); it's recorded in the v0.8 row of §16. Nothing in the code or design differs from v0.8.

## Dependencies added

- `google-genai>=3.6.1`: Google's supported SDK for Gemini on Vertex AI (async, ADC, JSON schema output, thinking config). It's needed for the live path and is imported only when `llm_provider=vertex`.

## Open questions

1. **Billing eligibility (owner action):** someone with access to billing account `…7BFF36` should confirm it's a full paid account with no pending verification or payment issue. Until then, live calls get a 403 most of the time.
2. The breaker and retry values are still the §7.1 defaults; B04b or B16 can tune them once real error rates exist.
3. The Starlette `httpx2` warning carries over (B02 item 2).

## If it fails, check

The `llm_calls` row for the call: `status`, `finish_reason`, `error`, `trace_id`. A 403 mentioning billing is a Google billing problem; a 404 means the model isn't on that endpoint; `budget_stop` means the daily or run cap. To check credentials, run `gcloud auth application-default print-access-token` and confirm the impersonated SA has `roles/aiplatform.user`.

## The decision I need from you

Approve B04a by merging the PR once CI passes. Next is **B04b** (Batch API and context caching), and its live exit will also rerun the three-tier live test. Its brief comes first.
