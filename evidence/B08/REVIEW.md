# B08 review

Baseline: `docs/ARCHITECTURE_BASELINE.md` v0.13. Brick definition: §15.5, Milestone 1.
Exit criterion: **approve/edit/reject through the API.**

**Result: met.** `demo.txt` shows it in the built image against the real Postgres:

1. **Queued:** three dummy drafts (K1, K2, K3) enter through `ReviewQueue.submit`, as B18's build loop will submit them. Each layer goes `staged`.
2. **Approve:** an ops user is refused (403, "Requires one of: faculty"). The faculty user approves K1, a repeated `Idempotency-Key` replays the result, and a second approve gets 409 "already approved".
3. **Edit:** an edit that fails the kind's validator is refused (422). The real edit is accepted and its audit row holds the JSON Patch `replace /text`.
4. **Reject:** K3 is rejected with a reason and the reason code `factually_wrong`, one of the eight fixed codes.
5. **Everything is recorded:** the layer states are K1 and K2 `approved`, K3 `rejected`. There are three `review` decisions (`user:demo-faculty`, the reason on K3, `inputs_ref` naming the item). The stats show rates of 0.333 each, one rejection under `factually_wrong`, and three actions in one active hour. An UPDATE on `review_actions` is refused by the trigger, and `student_api_role` has no SELECT on `review_items` (`f`).

No live Vertex call is involved, so Google billing doesn't affect this brick.

Offline: 460 tests pass (29 new), 99% coverage overall and 99–100% in `src/kshitij/review/`; ruff and mypy --strict are clean.

## What was built

| Part | File | Behaviour |
|---|---|---|
| Migration 0011 | `db/sql/0011_review.sql` | `review_items`: kind, subject, optional layer and scope, concept, entity, draft, source reference, flags, final payload, state, version, who submitted, who decided and when. CHECKs tie the columns together: a layer has a scope, a decided item has a decider, and an approved or edited item has a final payload. One pending item per kind and entity. `review_actions`: append-only (UPDATE, DELETE and TRUNCATE are refused by triggers), unique per item and version, an edit must carry a diff, and a reject must carry a reason and one of the eight fixed reason codes. Nothing is granted to `student_api_role`. Reversible |
| Queue | `review/queue.py` | `submit` (stages the layer); `act`, which locks the item, checks state and version, then in one transaction writes the item, the audit row, `layer_status`, the `review` decision and the kind's `apply` hook; `get`; `items` (filters, oldest first, cursor) |
| Kinds | `review/model.py` | `ReviewKind(name, validate, apply)`; one `dummy` kind. Real kinds come with their bricks |
| Edit diff | `review/patch.py` | RFC 6902 JSON Patch from the draft to the edit, key by key and index by index; JSON Pointer escaping; `true` is not `1` |
| Stats | `review/stats.py` | Per kind, subject and layer: counts by state, the oldest and median pending age, approve, edit and reject rates, and rejections per reason code. Per reviewer over a window: actions, and actions per active hour (§15.8's approvals per hour) |
| API | `review/api.py` | The five endpoints in §12, plus `GET /v1/review/items/{id}` with the action history. Actions are faculty only and reads are faculty, ops and admin. New codes: `invalid_review` 422 and `review_conflict` 409 |
| Shared writes | `llm/ledger.py`, `orchestrator/manifest.py` | `insert_decision(conn, …)` and `write_layer(conn, …)` take the caller's connection, so they commit with the review action. `record_decision` and `Manifest.set_layer` now call them |

## Tests

- **Role rules:** ops, admin, worker and student each get 403 on all three actions; worker and student get 403 on reads, and no token gets 401.
- **State machine:** approve, edit and reject each end the item once. Any action on a decided item gives 409. A stale version gives 409. A reject without a reason or without a listed code, an edit without a payload or with no change, and an edit or approve that fails the validator (a flagged draft) each give 422. An unknown item gives 404, and an unregistered kind gives 409.
- **Races:** an approve and a reject sent at once produce exactly one action and one decision. A repeated `Idempotency-Key` replays the result, and the same key with a different body gives 409.
- **Edit diff:** ten cases (nested objects, arrays that grow and shrink, escaped keys, type changes, a whole-document replace), each checked to replay to the edited payload.
- **One transaction:** an `apply` hook that fails rolls back the item, the audit row, the layer state and the decision.
- **Audit protection:** UPDATE, DELETE and TRUNCATE on `review_actions` are refused.
- **Staged content invisible to the runtime role:** a login in `student_api_role` gets "permission denied" on both tables.
- **Listing and stats:** filters, paging, and a seeded set with aged items and two reviewers checks counts, ages, rates and actions per active hour. The window bounds throughput, not the queue snapshot.

## Decisions taken in the brief (baseline v0.13)

1. An edit approves; the diff is kept.
2. Only faculty act.
3. The two-person rule is deferred to B23.
4. Approval doesn't resume blocked runs.
5. Fixed reject codes, decided after the first review of this brick: `factually_wrong`, `off_syllabus`, `wrong_concept`, `source_mismatch`, `duplicate`, `unclear_wording`, `incomplete`, `other`. A reason is still required. The API refuses any other code and so does the table's CHECK, so adding a code is a migration and a baseline change.

## What was not built, and why

- Bulk actions, keyboard flow, source-beside-draft: B41 (Studio UI).
- Real review kinds: graph nodes at B10, layers from B20, each registering its validator and `apply` hook.
- Two-person rule for L5: B23 (decision 3).
- An HTTP endpoint to create items: none by design; producers submit in code.

## Deviations from the baseline

- `GET /v1/review/items/{id}` is added to the §12 catalogue (v0.13), for B41's record view.

## Dependencies added

None.

## Open questions

1. Google billing is still flapping (B06 open question 1). B08 doesn't need it; B10 onwards does.

## If it fails, check

`review_actions` for the item (who, which version, the diff or reason), then the caller's roles in `user_roles`. A 409 means the item was already decided or was acted on from a stale view: reload it with `GET /v1/review/items/{id}`. If a layer stayed `staged` after an action, look for an error from the kind's `apply` hook, which rolls the whole action back.

## The decision I need from you

Approve B08 by merging the PR once CI passes. Next is **B09, the deploy skeleton**: Terraform for `dev`, CI/CD, exporters and first dashboards, with the services live in `dev` and traces visible. It also carries the live Cloud Tasks check deferred from B07. Its brief comes first.
