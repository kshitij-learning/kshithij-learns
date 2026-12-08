# B20 review: L1 core factsheet

**Scope.** This is the first brick of Milestone 5. It writes one L1 core factsheet per locked concept, using the B18 build loop. Faculty review each factsheet in the Studio.

**Sources:**
- `docs/ARCHITECTURE_BASELINE.md` v0.34, which records the decisions below;
- §15.5 (B20) and C6;
- doc 06, *Layer L1: Core Factsheet*.

**Your answers (8 Dec):**
- The pilot chapter is chosen after the mapping run.
- Bricks are built one at a time.
- Counts come from SQL, not from the model.
- The old bank's files and their approval status are wanted for B23.

## The demo

`demo.txt` runs the built image locally with the fake model, so no live call is made. It uses a small Mathematics chapter loaded by SQL with three concepts. One of them has an approved past-paper question mapped to it.

| Step | What happened |
|---|---|
| Generate before the lock | 409 `not_locked`: L1 is built only on a locked manifest. |
| Generate for the chapter | Three concepts staged as `layer_l1` items, one call each. The two concepts without a mapped question are flagged `no_evidence`. |
| The item | Faculty see the concept's path, its syllabus line, and the past question with its options and the correct one marked, beside the draft. |
| An edit that breaks a rule | 422: `traps: two traps say the same thing (traps_distinct)`. |
| Approve two, reject one | Each approved factsheet is written with `evidence` counted in SQL: 1 Section A MCQ for the log concept, 0 for the range concept. The L1 layer state is approved, approved and rejected. |
| Read one back | `GET /v1/layers/L1/{id}` returns the state, the factsheet, the evidence now and the evidence at approval. |
| Run again | The two approved concepts are skipped with no call. The rejected one is rebuilt. |
| Refused | A faculty account trying to generate gets 403; an unknown node gets 404. |
| Students | They see 0 factsheets: the concepts are approved, not published. |

**Offline checks** (`pytest.txt`, `lint.txt`): 817 tests pass, 15 of them new, at 97.0% coverage overall (`l1.py` 100%, `builder.py` and `api.py` 97%). ruff and mypy --strict are clean. The OpenAPI change is additive only (`openapi.diff`). The web client is regenerated and tsc is clean.

**New tests:**
- **10 unit tests** in `tests/layers/test_l1_rules.py`: one per rule, plus the schema bounds and the question block.
- **4 database tests** in `tests/layers/test_l1_api.py`. They cover:
  - build, stage, approve and reject, and re-runs (with `regenerate`);
  - faculty edits checked by the same rules;
  - a factsheet that never passes going to faculty after generate, repair and escalate;
  - the gate and roles, and row-level security for students.
- **One smoke command test.**

## What was built

| Part | Where | Behaviour |
|---|---|---|
| **Contract (C6)** | `layers/l1.py` | **Written by the model:** definitions; formulae with ids F1.., or `no_formulae_reason` when there are none; the solution path as a flat list of steps S1.., each naming its parent; and 2–4 execution slips (`traps`).<br>**Not written by the model:** counts. |
| **Rules** | `layers/l1.py` | The concept named; formulae or a reason, not both; well-formed unique ids; one tree rooted at the first step, every parent earlier (so no cycle); every formula used and every use a formula; `wrong_branches` empty until the B25 back-link; distinct traps; balanced LaTeX in every text. |
| **Context** | `layers/builder.py` | The concept's path, cited syllabus lines and phrasings.<br>Up to 12 approved, non-fixture past-paper questions mapped to it, with options and the correct answer marked. Draft questions are never sent. |
| **Runner** | `layers/builder.py` | **Gate:** the manifest must be locked, and only manifest concepts under the scope node are built.<br>**Concurrency:** 4 concepts at a time on the B18 loop. Reason tier (3.8 Flash), escalating to Argon.<br>**Staging:** one item per concept, deciding its L1 `layer_status`.<br>**Re-runs:** a concept waiting for review is skipped. An approved concept is skipped unless `regenerate` is set; while its rebuild waits for review, the approved factsheet stays. |
| **Approval** | `layers/builder.py` | Writes `concept_factsheets`: the content, `evidence` (questions as primary or supporting only, MCQ or numeric, by section, and sessions from the L2 rows), the prompt version, the item, and who approved it and when. |
| **API** | `layers/api.py` | `POST /v1/layers/L1/generate {scope_id, run_cap_usd?, regenerate?}` (ops, admin).<br>`GET /v1/layers/L1/{concept_id}` (faculty, ops, admin). |
| **Migration 0022** | `db/sql/0022_*` | **New columns on `concept_factsheets`:** `no_formulae_reason`, `traps`, `evidence`, `prompt_version`, `item_id`, `approved_by`, `approved_at`, `updated_at`.<br>**Checks:** formulae is an array; an approved row names who and when.<br>**Row-level security:** students read an approved factsheet only for a concept they can see.<br>**Down migration:** tested. |
| **Smoke command** | `ops/smoke.py` | `kshitij-smoke layer L1 SCOPE_ID [CAP]`: a line per concept, then totals. It is safe to run again. |
| **Prompt** | `llm/prompts/layer_l1/v1.md` | Doc 06's prompt, reconciled to the contract. It tells the model not to state counts. |

## What was not built, and why

- **`freq` (HIGH/MEDIUM/LOW) and the section label.** These are L2 (B21), from SQL counts. B20 stores the raw counts only.
- **Wrong-branch links.** They need approved L5 misconceptions; that's the back-link pass in B25.
- **The Batch API.** A pilot chapter is about 15–25 calls, so batch is worth it only if D3b chooses a full rebuild.
- **A Studio view made for factsheets.** The generic draft form and raw JSON from B41 show it. A dedicated view can follow if reviewers find the JSON hard to read.

## Deviations from the baseline and doc 06

1. **Doc 06's `jee_evidence`, `freq` and `section` are not model fields.** Counts come from SQL (S1; your choice 3).
2. **The solution tree is a flat list of steps with parent ids, not nested JSON.** A recursive response schema is a risk on Vertex, and the flat form is checked as easily.
3. **A concept with no formula carries a reason** rather than failing. Otherwise a definitional concept could never pass, even after a faculty edit.

## Live exit (after merge, and after the Mathematics lock and mapping)

`kshitij-smoke layer L1 <pilot chapter id> 2`. Doc 06 estimates about $0.03 per concept, so about $0.50–1 for a chapter. I'll quote it before running, as I'll do for the pilot-chapter choice.

## If it fails, check

- **409 `not_locked`:** the subject has no `manifest_locks` row. Lock the graph first (see the runbook).
- **422 `no_concepts`:** the node has no locked concept under it. Check `node_manifest`.
- **Every concept is flagged `no_evidence`:** the mapping run hasn't happened, or its questions aren't approved.
- **A concept lands as `human`:** the reason lists the broken rules. Faculty fix it with **Edit**, which is checked by the same rules.

## The decision I need from you

Review and merge this PR. It also carries the review runbook, `docs/REVIEW_RUNBOOK.md`.
