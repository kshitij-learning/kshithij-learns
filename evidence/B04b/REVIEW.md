# B04b review

Baseline: `docs/ARCHITECTURE_BASELINE.md` v0.9. Brick definition: §15.5, Milestone 1.
Exit criterion: **a live batch round trip and a cache hit, each costed in the ledger.**

**Result: the batch half is met; the cache half is blocked by Google billing.**

- **Live batch: passed** (`live.txt`). A two-item `gemini-3.5-flash-lite` job on `global` went queued → running → succeeded in about 7 minutes. It went through `gs://kshitij-dev-llm-batch/batches/<id>/input.jsonl` and `.../output/prediction-model-…/predictions.jsonl`. Both answers were correct (5 and 7) and were matched back by their labels. The two items are costed at the **batch** price rows: **$0.0000452** in total.
- **Live cache hit: blocked.** The cache test, like the three B04a tiers rerun in the same session, got Google's 403 "eligible paid billing account". So the **Batch API accepts this billing account and the live (online) endpoint does not**. The cause is on the billing account (most likely a trial that hasn't been upgraded), not in our code. The cache path is fully tested against the fake provider and the adapter fakes, and the live test is ready to run as is.

Offline: 306 tests pass (61 new); coverage is 99% overall and 100% for `batch.py`, `gateway.py` and `api.py`. ruff and mypy --strict are clean. `demo.txt` is a real run in the built image: a two-item job polled to completion at batch rates, the reservation released, and a repeat served from the result cache at $0.

## What was built

| Part | File | Behaviour |
|---|---|---|
| Migration 0007 | `db/sql/0007_llm_batch_cache.sql` | Batch price rows (50% of live for all three models, both endpoint classes, with the 1 Dec and 1 Jan changes); `cache_storage_per_mtok_hour` ($1 for 3.8 Flash and 3.5 Flash-Lite, NULL for Argon); `llm_batches`, `llm_batch_items`, `llm_context_caches`; `llm_calls.batch_id`; new statuses `cache_create` and `cache_extend`. Reversible |
| Batch jobs | `llm/batch.py` | `submit` renders each item and answers result-cache hits at once without sending them. It reserves the worst case of the rest, then sends the job through the model's breaker. `refresh` polls once and, the first time the job is finished, collects every item, checks it against the schema, and writes a costed row at batch rates plus a result-cache entry. Errors and missing results are resubmitted once as a child job. If the provider refuses the submission, the reservation is released |
| Budget | `gateway.check_budget`, `ledger.spent` | Open batch reservations count against the daily and run caps; a job or cache whose worst case would cross a cap is refused before anything is sent, and the refusal is a `budget_stop` row |
| Context caches | `gateway.create_cache / extend_cache / delete_cache`, `Call(cache=…)` | Tokens are counted first (free). Under 4,096 tokens, a model without a storage price (Argon) or a TTL under 60 s is refused. Creating a cache bills the write at the input rate plus storage for the whole TTL; extending bills only the added time. A call that continues a cache sends its name and is billed at the cached rate; the result-cache key includes the cache's content hash. Expired or other-model caches are refused |
| Vertex adapter | `llm/vertex.py` | Batch: writes JSONL to the bucket (each request labelled `kshitij_item`), creates the job, maps all 12 Vertex job states to ours, and reads every `.jsonl` file under the job's output. Results are matched by label, then by prompt text, never by order. A failed line's `status` becomes a classified error. Caches: create, update and delete; `count_tokens`. `google-cloud-storage` loads only when batch is used |
| Fake provider | `llm/fake.py` | Plays jobs (running for N polls, then any final state, optionally dropping results) and caches (cached tokens billed as Vertex reports them), so tests and local runs stay free |
| API | `llm/api.py` | `POST /v1/llm/batches` (202) and `GET /v1/llm/batches/{id}`, ops and admin only, with new codes `invalid_batch` 422, `not_found` 404, `caching_unsupported` / `cache_too_small` 422 and `cache_unavailable` 409 |
| Cloud | bucket `kshitij-dev-llm-batch` | `asia-south1`, uniform access, public access prevented, soft delete off, delete after 30 days; `roles/storage.objectAdmin` on the bucket for the app SA and the Vertex AI service agent (created through the Service Usage API, since it didn't exist yet) |

## Tests

- **Batch state machine:** queued → running → succeeded with exact batch-rate costs; each bad ending (failed, expired, cancelled, partially succeeded) still collects what came back; collected jobs aren't polled again.
- **Partial-failure resubmission:** a 503 and a dropped result are resubmitted once as a child; whatever still fails stays `error` with its reason, and there is never a grandchild. A 400, schema-invalid, blocked or truncated output isn't resubmitted. A resubmission the budget refuses leaves the items `error` and records why.
- **Reservations:** held while the job is open; counted against the day and the run; a job that would cross the cap is never sent; released on collection or when submission fails.
- **Cache create and expire:** the write and storage costs are exact; Argon, too-small caches and too-short TTLs are refused; expired and other-model caches are refused; extending bills only the added time; deleting marks the row.
- **Cached-token cost maths:** fresh tokens at the input rate, cached tokens at 10% of it, output at the output rate.
- **Adapter:** the batch line format, label and text matching, error classification, job-state mapping, the output-file walk (non-JSONL files ignored), and errors for no bucket, no output location or an incomplete cache.
- **Integration:** Postgres for seeded batch and storage prices, cache rows and the HTTP endpoints (ops allowed, student 403, 404, 422s).

## What was not built, and why

- Scheduled polling: that's Cloud Scheduler, in B07 or B09 (decision 5). Until then a job advances when someone calls `GET /v1/llm/batches/{id}`.
- BigQuery as a batch source (decision 1).
- No HTTP endpoints for caches: they're used in process, and the tutor (B32) is the first caller.
- Merging a child job's results into the parent's view: the parent marks items `resubmitted` and names the child, and the caller (B07) reads both.

## Deviations from the baseline

- **The exit criterion is half met** (batch yes, cache hit blocked by the 403). The owner accepted this on 25 Nov 2026 ("Yes, commit and PR"); it's recorded in the v0.9 row of §16.

## Dependencies added

- `google-cloud-storage>=3.17.2`: Google's client for uploading batch inputs and reading results. Vertex batch can't take requests inline. It's imported only when a batch job runs.

## Open questions

1. **Billing (owner action, still open):** the Batch API now works on this account but the online endpoint returns 403. That points to the billing account's eligibility for online access to the newer models. Someone with access to account `…7BFF36` should check for an "Activate full account" button or any pending verification.
2. 4,096 tokens is Google's minimum for Gemini 3 and 4 models. The 3.8 Flash page lists 6,144 for *implicit* caching only; the live test will confirm the explicit minimum once billing works.
3. The Starlette `httpx2` warning carries over (B02 item 2).

## If it fails, check

- **Batches:** `llm_batches` for the job's `state`, `error` and `reserved_usd`; then `llm_batch_items` for each item's `status` and `error`; then the `llm_calls` rows with that `batch_id`. The raw files are under `gs://kshitij-dev-llm-batch/batches/<batch_id>/` for 30 days.
- **Caches:** `llm_context_caches` and its `cache_create` row. A 400 on create usually means the content is too small; a 403 mentioning billing is the open question above.

## The decision I need from you

Accept B04b on the live batch round trip, with the live cache hit deferred until billing is fixed (it reruns with the B04a tiers), and merge the PR once CI passes. Next is **B05, the embedding service**, which needs the online endpoint, so billing has to be fixed before B05 can pass its live exit.
