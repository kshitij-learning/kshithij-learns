# B18 review

Baseline: `docs/ARCHITECTURE_BASELINE.md` v0.25. Brick definition: §6.2 (Pattern B), §9.2, §15.5, Milestone 4.

**Exit criterion:** a dummy contract runs through the loop on the fake provider, with one forced repair and one escalation.

**Tests must cover:**
- loop termination;
- the repair prompt carries the validator errors;
- escalation at most once;
- human-queue routing;
- ledger and decision rows per attempt.

**Result: met.** `demo.txt` runs the built image locally on the fake model, with no cloud account and no spend:

1. **`item-1`, the exit:**
   - **Attempt 1, generate on `fill`:** broke both rules (`title_present`, `summary_sentence`).
   - **Attempt 2, repair on `fill`:** fixed the title only.
   - **Attempt 3, escalate on `author` (Gemini 4 Argon):** passed.
   - **Result:** staged for review.
2. **`item-1` again:** `skipped`, with no model call, because it is waiting for review.
3. **`stubborn-1`:** three failed attempts, then **the human queue**.
   - **Flags:** the item carries the two failures.
   - **Approve:** refused (422, with both failures named).
   - **Edit:** faculty wrote it by hand, and the edit passes the same checks.
4. **Faculty running a build:** refused (403). Running is for ops and admin.
5. **The rows left behind:**
   - **Ledger:** six `llm_calls` rows, three per item (generate, repair, escalate), each tagged with its entity.
   - **Decisions:** a `validator_reject` row per broken rule, with the rule, attempt and step; one `model_route` row per escalation; the faculty `review` decision.
   - **Review items:** one item per entity.
   - **Costs:** the fake model's tokens at list prices; nothing was spent.

**Offline:**
- **Python:** 673 tests pass (18 new). ruff and mypy --strict are clean.
- **Web:** the generated client is updated (additive only); tsc is clean.

## What was built

| Part | Where | Behaviour |
|---|---|---|
| **Contract** | `src/kshitij/build/contract.py` | **What it names:** a build step's prompt and version, tier, response schema, context reader (a database query, never a conversation), rules, escalation tier (default `author`) and review kind.<br>**`check()`:** runs the schema, then every rule, and returns `Violation(rule, field, message)`.<br>**`kind()`:** the review kind, which checks a faculty edit with the same rules. |
| **Loop** | `build/loop.py` | **The sequence:** generate, check, repair once, escalate once, then stage the result or route it to the human queue. At most three model calls.<br>**Failed checks:** a schema mismatch, withheld output and truncation each count as one.<br>**Not human work:** budget stops and outages propagate.<br>**Re-runs:** an entity already waiting for review is skipped.<br>**Telemetry:** each run is a `build.run` span carrying the attempts, repair, escalation, status and cost. |
| **Repair prompt** | `llm/prompts/build_repair/v1.md` | The numbered failures, the original request and the previous answer. |
| **Pipeline adapter** | `build/pipeline.py` | **What it does:** `step_handler(contract, loop)` turns a contract into a B07 step handler.<br>**The review item:** takes the step's layer, scope and entity, so approval sets the layer `approved`.<br>**The step:** reports `staged` either way. |
| **API** | `build/api.py`, `main.py` | **Routes:** `GET /v1/build/contracts` and `POST /v1/build/{contract}/run`, ops and admin only.<br>**Replays:** an Idempotency-Key replay returns the first run's trace.<br>**Errors:** gateway failures map to the existing codes (402 budget, 503 breaker, …). |
| **Dummy contract** | `build/dummy.py`, `llm/fake.py` | **Registered:** in dev and staging only.<br>**Its replies on the fake model:** the first answer breaks both rules; the repair fixes one; the escalation passes; a "stubborn" entity never passes. |
| **Gateway** | `llm/gateway.py`, `llm/types.py` | A failed call's exception now carries its ledger `call_id`, so a decision row can cite the call. |
| **Review queue** | `review/queue.py` | `pending(kind, entity_type, entity_id)`, for the skip. |

## Tests

- **Loop (unit, fake model, in-memory ledger):**
  - **The exit:** three attempts with the right tiers and models; the escalated output is staged; three ledger rows for the entity; three `validator_reject` decisions (rule, attempt, step, call id) and one `model_route` (fill → author); the run's cost equals the ledger's.
  - **The repair prompt:** contains the numbered failures, the previous answer and the original request, with the same schema.
  - **The human queue:** escalation at most once, with exactly three calls. The last attempt's output is staged with every failure flagged at attempt 3.
  - **No escalation tier:** two calls, then the human queue.
  - **First answer good:** one call, no decisions.
  - **Bad output:**
    - Output that isn't JSON fails the `schema` rule and cites the failed call; the repair stages.
    - Unreadable output reaches faculty as `raw_output`.
    - Withheld and truncated output count as failed checks.
  - **Budget stop:** propagates, with no call, no draft, and only the gateway's `budget_stop` decision.
  - **Re-runs and checks:** a second run is skipped with no calls. The contract's checks are the same as the review kind's.
  - **Pipeline adapter:** the step's layer, scope and run id reach the item and the ledger.
  - **The span:** carries its attributes.
- **API (integration, real database):**
  - **The exit through HTTP:** `llm_calls`, `decision_log` and `review_items` rows exactly as above.
  - **The human queue in the review API:** approve is refused, a bad edit is refused, a good edit succeeds.
  - **Idempotency-Key:** a replay returns the same trace with three calls, not six; another body is a 409.
  - **Roles and refusals:** faculty 403, no token 401, an unknown contract 404, a missing subject 422.
  - **Budget cap:** returns 402 with nothing staged.
  - **Prod:** registers no contract and no dummy review kind.

## Found and fixed while building

1. **A name clash in the API schema:** my `RunIn`/`RunOut` models collided with the orchestrator's, and FastAPI renamed both pairs in `openapi.json`. That would have broken the generated client's names for `/v1/runs`. They are `BuildRunIn`/`BuildRunOut`, and the OpenAPI change is purely additive.
2. **pytest never ran the new tests in the full suite:** pytest skips any directory named `build` by default, so `tests/build/` was invisible to the evidence run (655 tests, the same as B41). Renamed to `tests/build_loop/`. The suite now collects 673.
3. **The failed call couldn't be cited:** the gateway's schema and blocked errors didn't say which ledger row they came from. They now carry `call_id`, so every `validator_reject` decision points at its call.

## What was not built, and why

- **Real contracts:** from B10 (concept graph), B12 (transcription) and B20 onward (layers).
- **The batch path (Batch API at 50%):** B16 runs the corpus through it.
- **A screen for runs:** the Ops Console (B44). The run endpoint and the Studio cover B18.
- **A per-contract repair prompt:** supported through `repair_task`, but none is needed yet.

## Deviations from the baseline

None beyond v0.25. §12 gains the `build` row.

## Dependencies added

None.

## After merge (dev)

1. **Deploy:** the CI deploy ships the API image. There is no migration and no infrastructure change.
2. **Smoke:** the CI deploy smoke and e2e run as usual. The build loop makes **no live model calls** unless you ask for one. A live run of the dummy contract in dev would cost about $0.002 (two Flash-Lite calls and one Argon call).

## Open questions

None.

## If it fails, check

**`POST /v1/build/{contract}/run` returns 404:** the contract isn't registered. The dummy contract exists only in dev and staging; real ones arrive with their bricks.

**Everything goes to the human queue:** the `validator_reject` rows say which rule failed, on which field, at which attempt. Read them with `GET /v1/decisions?kind=validator_reject`.

**A re-run returns `skipped`:** the entity is waiting for review. Decide it in the Studio first.

**402 or 503 from a run:** a budget cap or an open breaker. These are not human work; the run can be retried once the cap or the model allows.

## The decision I need from you

Approve B18 by merging the PR once CI passes.

After that, Milestone 4 needs your inputs:
- **For B11 (paper intake) and B12 (transcription):** the five April 2026 NTA PDFs.
- **For B13:** one real answer key and its source (D7).
- **For B10 (the concept graph, which runs on this loop):**
  - the JEE 2026 syllabus, the CBSE syllabus and the NCERT tables of contents;
  - which chapter is the pilot;
  - a faculty reviewer.
