# B31 review

Baseline: `docs/ARCHITECTURE_BASELINE.md` v0.17. Brick definition: §15.5, Milestone 2.
Exit criterion: **the trajectory example reproduced**, with the update maths tested on fixed inputs, no flip on a single answer, and the split rules.

**Result: met, on the numbers you approved** (decision 1). The source document with Aditi's trajectory is not in the pack, so the trajectory is the one in the brief. `demo.txt` runs the built image against a real Postgres, with the fixture loaded and pinned.

1. **The trajectory, step by step**, for a wrong answer, a wrong probe, then five right answers. All seven steps match the expected values (0 mismatches).

   | Step | α | β | Gap probability | Confirmed |
   |---|---|---|---|---|
   | Wrong answer FIX_Q01 B (misconception) | 2 | 1 | 0.667 | no |
   | Probe answered A (key B) | 3 | 1 | 0.75 | **yes** |
   | Right answer FIX_Q02 | 3 | 2 | 0.60 | yes |
   | Right answer FIX_Q03 | 3 | 3 | 0.50 | yes |
   | Right answer FIX_Q04 | 3 | 4 | 0.429 | yes |
   | Right answer FIX_Q05 | 3 | 5 | 0.375 | yes (first reading ≤ 0.40) |
   | Right answer FIX_Q06 | 3 | 6 | 0.333 | **no** (second reading in a row) |

   `GET /v1/me/gaps` returns the same seven steps as evidence rows, each with its event, weight, and the gap before and after.
2. **Every event:**
   - **Slip:** a slip (FIX_Q01 D) leaves Beta(1, 1) unchanged but counts as an attempt.
   - **Concept fallback:** an unmapped option (FIX_Q02 D) adds 0.5 to α.
   - **Right probe:** the fallback card's probe answered right adds 1 to β.
3. **Both split rules,** using demo-only links set in `demo.sh`:
   - **Cross-concept:** a misconception linked to two concepts updates each at half weight (1.5, 1).
   - **Supporting concept:** a misconception linked only to Log properties updates that concept alone. The question's own concept gets no row.
4. **Chapter test:** three answers in an open test leave the profile empty. Finishing applies them once. Finishing again changes nothing.
5. **Probe refusals:**
   - **Second answer:** a second probe answer to the same card gets 409 `already_answered`.
   - **Another student:** student B probing A's answer gets 404.
6. **The database keeps students apart:** as `student_api_role` in psql:
   - **What each sees:** A sees 1 gap row, 7 evidence rows and 1 probe answer; B sees only their own (1, 3, 1).
   - **Writes:** an `UPDATE` on another student's gap rows changes 0 rows.
7. **Latency, with the gap update on the answer path:**
   - **Run:** the B30 load test re-run with 20 students for 2 minutes, at 183 requests a second with 0 errors.
   - **Answers:** now any option, right or wrong; 6,902 evidence rows were written across every event type.

| Endpoint | Requests | Server p50 | **Server p95** | Server p99 | Client p95 | Budget (§4.2) | B30 p95 |
|---|---|---|---|---|---|---|---|
| `GET /v1/practice/next` | 12,620 | 3.4 ms | **11.1 ms** | 20.1 ms | 15.3 ms | 100 ms | 12.4 ms |
| `POST /v1/answers` | 6,326 | 7.7 ms | **21.3 ms** | 38.0 ms | 25.8 ms | 150 ms | 20.2 ms |
| `GET /v1/reports/{id}` | 2,103 | 3.3 ms | **10.7 ms** | 20.9 ms | 14.6 ms | 100 ms | 12.8 ms |

These figures are from a laptop (Colima, a single uvicorn process, Postgres in a container), as in B30.

**Offline:** 597 tests pass (34 new since B30) at 99.0% coverage. ruff and mypy --strict are clean. No LLM call is involved.

## What was built

| Part | File | Behaviour |
|---|---|---|
| Migration 0015 | `db/sql/0015_gaps.sql` | **Gap profiles:** α and β default to 1 and must be positive. A new `clear_streak` column supports the two-in-a-row clearing rule. Students may update their own row (promised at v0.6).<br>**`probe_answers`:** one per answer.<br>**`gap_evidence`:** every change to a profile, append-only for the runtime.<br>**Access:** both new tables have row-level security; the role may read `misconception_concept_links`. Reversible |
| Gap model | `practice/gaps.py` | Pure arithmetic for decision 1: the step per event, confirm at 0.70 with ≥ 2 observations, clear after 2 readings ≤ 0.40 in a row, and the split rules of doc 15 §5.1a |
| Gap store | `practice/gap_store.py` | Applies changes under `SELECT … FOR UPDATE` in concept order, so updates cannot deadlock. Writes one evidence row per change and reads the profile with each concept's latest evidence |
| Answer path | `practice/api.py`, `practice/chapter_tests.py` | **Practice answer:** updates the profile in its own transaction.<br>**Chapter test:** answers update it once, at finish (decision 4) |
| Probes and profile | `practice/gap_api.py`, `practice/models.py` | **`POST /v1/probes/{id}/answer`:** marked against the key the card carries. Idempotency-Key required; one answer per card; refused while the test is open.<br>**`GET /v1/me/gaps`:** gap probability, α, β, observations, flag, attempts and latest evidence. Filter by `concept_id`; `evidence` sets how many rows (0–50) |
| Links cache | `practice/content.py` | A misconception's concepts are cached per content version, like questions |
| Smoke | `ops/smoke.py` | Where a wrong answer's card has a probe, the smoke test answers it and checks that `/v1/me/gaps` shows it as the latest evidence |
| Load test | `tools/loadtest.py` | Answers pick any option, so wrong answers and their updates are in the mix |
| Unload | `content/fixture.py` | Fixture unload also removes evidence and probe answers on fixture content |

## Tests

- **Arithmetic (unit):**
  - **Steps and weights:** each event's step, and weights scaling it, with out-of-range weights refused.
  - **Trajectory:** the full sequence, step by step.
  - **No flip on one answer:** no single event confirms from the prior, or from a high mean with too little evidence. No single right answer clears a confirmed gap.
  - **Streak and slips:** a reading above 0.40 resets the clearing streak; a slip moves nothing.
  - **Split:** all five split cases.
- **Through the API:**
  - **Trajectory:** with its seven evidence rows. The probe row names its probe answer, and both rows name the original answer.
  - **Events:** slip, fallback (an unmapped option and a numeric answer), a right probe, and a fallback card's probe.
- **Probe checks:**
  - **No probe to answer:** a right answer or a slip has none (404), and neither does an unknown probe (404).
  - **Wrong caller or input:** another student's answer gets 404, label `E` and a missing key 422.
  - **Repeats:** the same key replays and writes one row; a second answer gets 409; the same key with another body gets 409.
  - **Open test:** an answer in an open test gets 409 `test_not_finished`.
- **Split in the database:**
  - **Cross-concept:** a misconception on two concepts gives (1.5, 1) to each.
  - **Supporting concept:** relinked to another concept, only that concept moves, and it confirms after the probe.
- **Chapter test:** the profile is untouched until finish; finishing twice writes 3 evidence rows, not 6; a finished test's card can be probed.
- **Gaps endpoint:**
  - **Order and filters:** most likely gap first; `concept_id` and `evidence=0` filter.
  - **Access:** B sees nothing of A's; faculty get 403, no token 401.
- **Isolation, enforced by the database:**
  - **Visibility:** as `student_api_role`, B counts 0 of A's gap rows, evidence and probe answers.
  - **Writes:** B's update of A's row changes nothing; B cannot write evidence in A's name.
  - **Append-only:** A cannot delete evidence.
- **Smoke:** probe and gaps run against the real app. The check fails if a right probe is marked wrong, if no gap moves, or if the probe is not the latest evidence.
- **Migrations:** 0015 is reversible and re-applies to the same schema: six tables with row-level security and fourteen policies.
- **Unload:** removes gap rows, evidence and probe answers.

## Found and fixed while building

None beyond the plan.

## What was not built, and why

These are listed in the brief and v0.17 (7):
- **Response-time weighting** (fast-wrong moves more): it needs expected-time benchmarks, which do not exist yet.
- **Remediation scheduling and flip cards:** after the MVP loop.
- **Recovery analytics** and `student_paper_attempts`.
- **`GET /v1/me/progress`:** mastery tiers are a pedagogy decision; B42 shows progress.
- **Prerequisite-based priors (`prior_tier`, `blocking_weight`):** they need real concept edges (B10). Every concept starts at Beta(1, 1).
- **`student_answers.probe_answer_correct`** (doc 15) is left unused. The runtime has no `UPDATE` on answers, so probe answers live in `probe_answers`, joined by `answer_id`.

## Deviations from the baseline

- **§11 `student_misconception_evidence` is replaced by `gap_evidence`** (v0.17). Per-misconception counts are a join to the answer's `misconception_shown`.
- **The update numbers are yours, not the missing document's** (M4, decision 1). If that document turns up, the numbers live in `gaps.py` and the trajectory in its unit test and `walkthrough.py`.
- **Chapter-test answers update the profile at finish, not as they are given** (decision 4), so the profile cannot reveal marks during a test.

## Dependencies added

None.

## After merge (dev)

The CI deploy runs migration 0015. The fixture stays loaded and pinned, so the smoke job now also answers a probe and checks `/v1/me/gaps`. Nothing else needs doing by hand.

## Open questions

None.

## If it fails, check

**A gap does not move:**
- **Read the evidence:** `GET /v1/me/gaps?concept_id=…&evidence=20`.
- **Slip:** an `execution_slip` row moves nothing, by design.
- **Missing row:** no row at all means the answer's misconception is linked to another concept. Check `misconception_concept_links`.

**A probe answer gets 404:**
- **Card:** the answer must be wrong and its card must carry that probe. Slip cards have none.
- **Owner:** the answer must be the student's own.

**409 `test_not_finished` on a probe:** finish the chapter test first.

**A permission error on the answer path:**
- **Grants:** 0015 grants `UPDATE` on the profile's counting columns and `INSERT` on evidence and probe answers to `student_api_role`.
- **Diagnose:** run the statement after `SET ROLE student_api_role` with `app.current_student_id` set.

**Answer submit slows:** a gap update takes one row lock per concept, so contention can only come from one student submitting answers concurrently. Compare `Server-Timing` on `POST /v1/answers` with the B30 figures above.

## The decision I need from you

Approve B31 by merging the PR once CI passes. After the deploy I'll run the dev smoke job, which now covers the probe and the gap profile, and report the result.

Next is **B40, web shell**: the last brick before the student app (B42) can show this loop. Its brief comes first.
