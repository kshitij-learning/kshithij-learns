# B07 review

Baseline: `docs/ARCHITECTURE_BASELINE.md` v0.12. Brick definition: §15.5, Milestone 1.
Exit criterion: **a dummy 3-step DAG runs, blocks and resumes correctly.**

**Result: met.** `demo.txt` shows it on the real engine and Postgres in the built image, using the dummy `a → b → c` pipeline over three nodes in two topic groups:

1. **Runs:** over HTTP, the manifest is locked, the run is started (a repeated `Idempotency-Key` returns the same run) and it succeeds, nine steps, one attempt each.
2. **Blocks:** `dummy_b` on K2 comes back `staged`, so `dummy_c` on K2 is `blocked`. The run goes `blocked`, a `gate_block` decision records "dummy_c needs approved: dummy_b@node:K2", and group g2 never starts.
3. **Resumes:** the faculty approval is recorded, the run is resumed and it succeeds, with K3 running only after group g1 finished.
4. **Budget hold:** a budget refusal holds the run; resuming with a $1 cap finishes it.
5. **Redelivery:** a finished step's task arriving again changes nothing (no handler call).

No live Vertex call is involved, so Google billing doesn't affect this brick.

Offline: 431 tests pass (40 new), 99% coverage overall and 98–100% in `src/kshitij/orchestrator/`; ruff and mypy --strict are clean.

## What was built

| Part | File | Behaviour |
|---|---|---|
| Migration 0010 | `db/sql/0010_orchestrator.sql` | `node_manifest` (chapter, topic group, position), `manifest_locks`, `layer_status` (node or subject × layer), `pipeline_runs`, `pipeline_steps` with §7.4's unique key `(run_id, step, entity_id, prompt_version)`, a lease and a generation, `idempotency_keys`, and the `worker` role. Reversible |
| Pipelines as data | `orchestrator/pipelines.toml`, `dag.py` | The two-pass layer DAG (D4) and the dummy DAG. Unknown prerequisites, cycles, unknown queues and scopes are refused at startup. Subject-wide steps are barriers, each its own stage |
| Engine | `orchestrator/engine.py` | Plans every step when the run starts. `advance` queues the ready steps of the first unfinished stage and topic group (vertical batching). `execute` claims a step in one UPDATE, checks the gate (raising, with a `gate_block` decision), runs the handler and records the layer state. Budget refusals become `budget_hold`; retryable errors are retried with backoff 3 times; anything else fails the step and the run. `pause` and `resume` (resume re-checks the gate, releases holds with an optional new cap, gives failed steps fresh attempts and requeues under a new generation) |
| Queues | `orchestrator/queues.py` | `LocalQueue` (in the background, or `drain()` for tests; drops a reused task name like Cloud Tasks). `CloudTasksQueue`: an HTTP task to the worker endpoint with an OIDC token, the W3C trace context, a delay as `schedule_time`, and a duplicate name dropped quietly |
| Manifest | `orchestrator/manifest.py` | Add nodes (refused once the subject is locked), lock (idempotent; needs nodes), list (paged, with lock info), layers per node, and `set_layer`, the one write path (B41's review actions will use it) |
| Idempotency | `orchestrator/idempotency_store.py` | The Postgres store for B03's `Idempotency`: first write wins, expired keys are replaced |
| API | `orchestrator/api.py` | `POST /v1/runs` (with `Idempotency-Key`), `GET /v1/runs/{id}` (state, counts, the steps that need attention), `pause` and `resume`, `POST /v1/steps/{id}/execute` (worker role), and the three manifest endpoints. New codes: `invalid_run` 422, `run_conflict` 409, `idempotency_conflict` 409, `manifest_conflict` 409 |
| Settings | `kernel/config.py` | `queue_provider` (`local` or `cloud_tasks`), `tasks_location`, `worker_url`, `tasks_service_account`. Staging and prod must use Cloud Tasks, and Cloud Tasks needs a worker URL and a service account |

## Tests

- **Gate blocks on a missing prerequisite:** a staged layer blocks the next step, writes a `gate_block` decision with the missing layer, and holds back the next topic group. A subject-wide step waits for every node and names the one that's missing.
- **Two-pass order:** on the real layer DAG, every L9.core comes before the single vocab lock, which comes before every L5. L6L7 and L8 both come before backlinks, then compile and publish.
- **Redelivery idempotency:** a finished step re-executed does nothing; two deliveries at once run the handler once; an expired lease is reclaimed; a reused task name is dropped; nothing is duplicated (9 rows stay 9).
- **Pause, resume, budget hold:** a paused run runs nothing and resume requeues it; a budget hold keeps the attempt and resumes with a new cap; retryable failures are retried 3 times and then fail the run, and resume gives fresh attempts; a permanent error fails at once with its reason; pause and resume are refused from the wrong states.
- **Starting runs:** an unknown pipeline, a missing handler, an unlocked manifest or an empty chapter is refused.
- **Manifest and idempotency:** a locked manifest takes no new nodes; locking twice keeps the first lock; paging, layers and unknown nodes; the Postgres store's first-write-wins and expiry.
- **HTTP:** the whole flow from lock to success; the `Idempotency-Key` replay and conflict; worker-only execute; the role and error matrix.
- **Cloud Tasks payload:** task name, URL, OIDC audience, trace header, schedule time, duplicate handling.

## Found and fixed while building

1. **A resumed step could be silently dropped.** A step put back to pending reused its old task name, and the queue (like Cloud Tasks) dropped it as a duplicate, so the run stalled. Every requeue on resume now bumps the step's generation. The budget-hold and retry tests caught it.
2. **Two subject-wide steps at the same level got the same stage number.** The index was computed while the list was growing; the DAG test caught it.

## What was not built, and why

- Live Cloud Tasks and Google-signed worker tokens: at B09, with Cloud Run and the queues (decision 1).
- Real step handlers and the build loop: B18 onwards. `pipelines.toml` already holds the layer DAG they will run.
- Faculty review actions: B41, through `Manifest.set_layer`.

## Deviations from the baseline

- `engine.py` is 468 lines, over the 300-line guideline (§15.4). The claim, gate, outcome and operator paths share one state machine and its SQL. Splitting them would spread the state transitions across files, which makes them harder to audit; each function stays under the 40-line guideline except `create_run` (planning) and `advance`.
- `POST /v1/manifest/lock` is admin only (v0.12).

## Dependencies added

- `google-cloud-tasks>=2.26.0`: Google's official Cloud Tasks client, used only by `CloudTasksQueue` and imported lazily.

## Open questions

1. When B41 lands, should a faculty approval resume blocked runs automatically? For now resume is explicit (decision 4).
2. Google billing is still refusing online calls (B06 open question 1). B07 doesn't need it, but B10 onwards does.

## If it fails, check

`GET /v1/runs/{id}`, then its `attention` list (blocked, held and failed steps with `last_error`). Then `pipeline_steps` for the run (state, attempts, `lease_until`, `not_before`), and `decision_log` where kind is `gate_block` for what was missing. A step stuck in `queued` while the run is `running` means its task was lost: `resume` requeues it under a new name.

## The decision I need from you

Approve B07 by merging the PR once CI passes. Next is **B08, the review service** (generic review queue, approve, edit or reject with audit and stats). Its brief comes first.
