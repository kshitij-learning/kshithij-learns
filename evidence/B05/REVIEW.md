# B05 review

Baseline: `docs/ARCHITECTURE_BASELINE.md` v0.10. Brick definition: §15.5, Milestone 1.
Exit criterion: **live smoke; M3 verified against Google docs.**

**Result: M3 is met; the live smoke through our service is not yet.** See `live.txt`.

- **M3: verified twice.** Google's Gemini embeddings guide says non-3072 outputs of `gemini-embedding-001` must be normalised by the caller. A live 768-d vector from Vertex came back with a squared length of 0.3285, not 1. The service normalises every vector and checks its size; the demo shows stored vectors at length exactly 1.
- **The model is live in our project, but only on direct calls.** A direct SDK call returned 768-d vectors in `asia-south1`, `us-central1` and `europe-west4`, and a **404 on `global`**. That 404 changed decision 2; you chose `asia-south1`.
- **Live smoke through the service: blocked.** After the region change, the embeddings live test got Google's billing 403 on every run, including 10 retries over 15 minutes. The same 403 flaps across every model and region: `us-central1` passed one minute and failed the next, and generation on `global` did the same. It's the billing roll-out, not our code. The test is ready to rerun unchanged.
- **Billing is mostly fixed:** in this session, all three B04a tiers passed live for the first time (3.8 Flash $0.00043, 3.5 Flash-Lite $0.00005, 4 Argon $0.00066), and so did **B04b's cache hit** (19,521 tokens cached; the hit billed 19,521 cached tokens, $0.00064). Those two earlier deferred exits are now met.

Offline: 342 tests pass (36 new), 99% coverage overall (`embeddings.py` 100%, `vectors.py` 98%, `embeddings_api.py` 97%), ruff and mypy --strict are clean. `demo.txt` runs every endpoint in the built image.

## What was built

| Part | File | Behaviour |
|---|---|---|
| Migration 0008 | `db/sql/0008_embeddings.sql` | On `concept_nodes` and `questions`: `embedding_model`, `embedding_dim`, `embedding_task`, `embedding_text_sha256`, `embedded_at`, with a check that a vector and its full stamp exist together. Also an HNSW cosine index on `concept_nodes.embedding`, embedding prices (global and regional $0.15, batch $0.12), and a nullable `llm_calls.prompt_version`. Reversible |
| Embedding route | `llm/routing.toml` `[embedding]` | `gemini-embedding-001`, `asia-south1`, 768-d, 16 at a time |
| Service | `llm/embeddings.py` | One text per call. Result cache keyed on model, size, task type, title and text (a repeat is a $0 `cache_hit` row) → budget → retry (2, on 429/5xx/timeouts) → bulkhead → own breaker → 10 s timeout → size check and L2 normalisation (a zero or non-finite vector is refused) → ledger row (`task='embed'`, `tier='embed'`, no prompt version) priced per token. Empty text, and a title without `RETRIEVAL_DOCUMENT`, are refused before any call. `embed_many` is all or nothing and raises the first failure as itself |
| Vector store | `llm/vectors.py` | Concepts: `RETRIEVAL_DOCUMENT` of `"<subject>: <path from subject>"`, titled with the name. Questions: `SEMANTIC_SIMILARITY` of the text. Backfill embeds only rows whose stamp differs (missing, other model or size, changed text), up to 2,000 per call, in one transaction. Concept search embeds the query as `RETRIEVAL_QUERY`. Question search works by text or by a stored question (excluded from its own results). Search reads only current-model vectors, orders by cosine with id as the tie-break, takes up to 50 results, and can filter by subject or level |
| Vertex adapter | `llm/vertex.py` | `embed_content` with task type, output size, title and `auto_truncate=False`; an empty result is an error |
| Fake provider | `llm/fake.py` | Deterministic, deliberately non-unit vectors from a hash of the task type and text; scriptable |
| API | `llm/embeddings_api.py` | `POST /v1/embeddings` (up to 100 texts), `POST /v1/embeddings/backfill`, `POST /v1/search/concepts`, `POST /v1/search/questions`, ops and admin only. New codes: `invalid_embedding` 422, `not_found` 404, `not_embedded` 409 |
| Money in responses | `kernel/models.py` `Usd` | Plain decimals in JSON (`0.0000006`, `0`), never `6.0E-7` or `0E-8` |

## Tests

- **Dimension enforced:** wrong sizes (3072 for 768, 1 for 2) are refused, billed and not retried; the shipped route is 768-d.
- **Normalisation:** vectors come out at unit length; zero and infinite vectors are refused; stored vectors are length 1 in Postgres (`embedding <#> embedding = -1`).
- **Search ordering:** with steered vectors, the right concept comes first, similarities descend, ties go by id, and the subject and level filters work. A question isn't its own neighbour. Vectors from another model are never compared.
- **Metadata stamp:** every backfilled row carries model, size, task and hash, and the database refuses a vector without its stamp. Renamed text or a changed model makes a row stale; unchanged rows are skipped; a restamped row with unchanged text comes from the result cache at no cost.
- **All or nothing:** one failed text writes no vectors at all.
- **Cost and resilience:** per-token cost, repeat calls served free from the cache, a 429 retried, a 400 not retried, timeouts retried and then raised, and the budget stop.
- **HTTP:** the happy path for all four endpoints; student 403; 422 for both or neither of `query`/`question_id`; 404, 409 and `invalid_embedding`.

## What was not built, and why

- Vertex batch embedding: it's only offered in US and EU regions and saves $0.03 per 1M tokens (decision 3).
- Dedupe thresholds (B14) and concept-mapping signals (B13): B05 provides the vectors and the search.
- `gemini-embedding-2`: not adopted without a decision; its vectors can't be mixed with ours.

## Deviations from the baseline

- **D2 for embeddings:** called in `asia-south1`, not `global`, because Google returns 404 there. This is your decision, recorded in v0.10.
- **One endpoint added to §12:** `POST /v1/embeddings/backfill` (decision 4, recorded in v0.10).
- **The exit is half met** (M3 yes; the live smoke through the service is blocked by the billing roll-out). The owner accepted this on 25 Nov 2026 ("Yes, commit and PR"); it's recorded in the v0.10 row of §16.

## Dependencies added

None.

## Open questions

1. **Billing roll-out:** online calls now succeed intermittently across all models and regions. If it doesn't settle within a day, Vishwa should check the billing account for a pending verification.
2. **The regional embedding price** is assumed equal to the published global rate ($0.15 per 1M); check it against the first invoice.
3. HNSW with a subject or level filter can return fewer than *k* results on a very large table (pgvector filters after the index scan). The concept and question tables are small; revisit at B16 if search misses show up.

## If it fails, check

`llm_calls WHERE task = 'embed'` for the call's `status`, `location` and cost. Then the row's `embedding_model`, `embedding_dim` and `embedding_text_sha256` (a mismatch means the backfill will redo it). A 404 means the model isn't on that endpoint; a 403 mentioning billing is open question 1.

## The decision I need from you

Either accept B05 on M3 plus the direct live embed, with the service's live smoke deferred until the billing roll-out settles (it reruns as is), or wait for a passing run before the PR.
